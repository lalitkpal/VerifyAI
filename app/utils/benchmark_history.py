"""Local benchmark reports. Store only selected trace metadata."""
import json
import os
import sqlite3
from contextvars import ContextVar
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from uuid import uuid4


tenant_db = ContextVar("tenant_db", default=None)
principal = ContextVar("principal", default="local")


@contextmanager
def connection():
    path = tenant_db.get() or os.getenv("VERIFYAI_BENCHMARK_DB", "verifyai-benchmarks.db")
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS benchmarks (
            id TEXT PRIMARY KEY, suite TEXT NOT NULL, created TEXT NOT NULL,
            summary TEXT NOT NULL, runs TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS audit (
            created TEXT, actor TEXT, action TEXT, target TEXT)""")
        yield db


def audit(db, action, target):
    db.execute("INSERT INTO audit VALUES (?,?,?,?)",
               (datetime.now(timezone.utc).isoformat(), principal.get(), action, target))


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
        db.execute("INSERT INTO benchmarks VALUES (?, ?, ?, ?, ?)",
                   (key, suite, created, json.dumps(summary), json.dumps(runs)))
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
