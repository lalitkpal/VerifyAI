"""Local benchmark reports. Store only selected trace metadata."""
import json
import os
import hashlib
import hmac
from pathlib import Path
from app.utils.recovery import migrate
from app.utils.store import postgres, setting
import sqlite3
from contextvars import ContextVar
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from uuid import uuid4


tenant_db = ContextVar("tenant_db", default=None)
principal = ContextVar("principal", default="local")


@contextmanager
def sqlite(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        yield db


@contextmanager
def connection():
    path = tenant_db.get() or os.getenv("VERIFYAI_BENCHMARK_DB", "verifyai-benchmarks.db")
    dsn = setting("VERIFYAI_POSTGRES") if tenant_db.get() else None
    with (postgres(dsn, path) if dsn else sqlite(path)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS benchmarks (
            id TEXT PRIMARY KEY, suite TEXT NOT NULL, created TEXT NOT NULL,
            summary TEXT NOT NULL, runs TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS audit (
            created TEXT, actor TEXT, action TEXT, target TEXT)""")
        db.execute("""CREATE TABLE IF NOT EXISTS seals (
            entry INTEGER PRIMARY KEY, signature TEXT NOT NULL)""")
        if not dsn:
            db.execute("BEGIN IMMEDIATE")
        migrate(db)
        if not dsn:
            db.commit()
        yield db


def signature(values, previous):
    key = setting("VERIFYAI_AUDIT_KEY")
    if not key:
        return None
    message = json.dumps([Path(tenant_db.get() or "local").name, previous, *values]).encode()
    return hmac.new(key.encode(), message, hashlib.sha256).hexdigest()


def audit(db, action, target):
    values = (datetime.now(timezone.utc).isoformat(), principal.get(), action, target)
    db.execute("INSERT INTO audit(created,actor,action,target) VALUES (?,?,?,?)", values)
    if setting("VERIFYAI_AUDIT_KEY"):
        last = db.execute("SELECT signature FROM seals ORDER BY entry DESC LIMIT 1").fetchone()
        seal = signature(values, last["signature"] if last else "")
        db.execute("INSERT INTO seals(entry,signature) SELECT max(rowid),? FROM audit", (seal,))


def verify_log(db):
    if not setting("VERIFYAI_AUDIT_KEY"):
        return {"status": "unconfigured"}
    previous = ""
    for row in db.execute("""SELECT a.rowid AS idx,a.*,s.signature FROM audit a
                            LEFT JOIN seals s ON s.entry=a.rowid ORDER BY a.rowid"""):
        values = [row[k] for k in ("created", "actor", "action", "target")]
        expected = signature(values, previous)
        if not hmac.compare_digest(expected, row["signature"] or ""):
            return {"status": "invalid", "entry": row["idx"]}
        previous = expected
    if db.execute("SELECT entry FROM seals WHERE entry NOT IN (SELECT rowid FROM audit)").fetchone():
        return {"status": "invalid"}
    return {"status": "verified", "head": previous}


def save(suite, report, request, job=None):
    runs = report["runs"]
    for run, recording in zip(runs, request.runs):
        run["trace"] = [call.dict(include={"agent", "tool", "status"})
                        for call in recording.calls]
        if recording.evidence:
            evidence = recording.evidence
            indices = {call.call_id: i for i, call in enumerate(recording.calls)}
            run["evidence"] = {
                "state": evidence.state,
                "checkpoints_ms": evidence.checkpoints_ms,
                "approvals": [dict(a.dict(exclude={"call_id"}), index=indices.get(a.call_id))
                              for a in evidence.approvals],
                "decision_count": len(evidence.decisions),
            }
    summary = {key: value for key, value in report.items() if key != "runs"}
    key = uuid4().hex
    created = datetime.now(timezone.utc).isoformat()
    with connection() as db:
        if job:
            updated = db.execute("""UPDATE tasks SET status='completed', payload=NULL, report=?
                                    WHERE id=? AND claim=? AND status='running'""", (key, *job))
            if not updated.rowcount:
                return
        audit(db, "report.saved", key)
        db.execute("INSERT INTO benchmarks(id,suite,created,summary,runs) VALUES (?, ?, ?, ?, ?)",
                   (key, suite, created, json.dumps(summary), json.dumps(runs)))
        if tenant_db.get():
            from app.utils.monitor import observe
            observe(db, suite, key, summary, runs, bool(job and principal.get() == "scheduler"))
    return dict(report, id=key, suite=suite, created=created)


def unpack(row):
    return dict(json.loads(row["summary"]), id=row["id"], suite=row["suite"],
                created=row["created"])


def recent(limit, offset):
    with connection() as db:
        return [unpack(row) for row in db.execute(
            "SELECT id,suite,created,summary FROM benchmarks ORDER BY rowid DESC LIMIT ? OFFSET ?",
            (limit, offset))]


def get(key):
    with connection() as db:
        row = db.execute("SELECT * FROM benchmarks WHERE id=?", (key,)).fetchone()
        if row is not None:
            return dict(unpack(row), runs=json.loads(row["runs"]))
