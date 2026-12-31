"""Tenant scoped monitoring. Writes share the benchmark transaction."""
import json
import time
from uuid import uuid4

from verifyai.monitor import Agent, drift, metrics


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS registry (
        suite TEXT PRIMARY KEY, config TEXT, baseline TEXT, last_seen REAL,
        replay TEXT, interval_seconds INTEGER, due REAL)""")
    # PostgreSQL adds a BIGSERIAL rowid in the tenant adapter.
    import sqlite3
    sequence = "rowid INTEGER PRIMARY KEY AUTOINCREMENT," if isinstance(db, sqlite3.Connection) else ""
    db.execute(f"""CREATE TABLE IF NOT EXISTS observations (
        {sequence} id TEXT UNIQUE, suite TEXT, created REAL, replay INTEGER, details TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS readiness (
        suite TEXT PRIMARY KEY, created REAL, result TEXT, reference TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS observed_suite ON observations(suite,replay,created)")
    db.execute("""CREATE TABLE IF NOT EXISTS cases (
        id TEXT PRIMARY KEY, suite TEXT, creator TEXT, details TEXT, review TEXT)""")


def observe(db, suite, key, summary, runs, replay):
    from app.utils.benchmark_history import audit
    initialize(db)
    row = db.execute("SELECT * FROM registry WHERE suite=?", (suite,)).fetchone()
    if not row:
        return
    agent = Agent.parse_raw(row["config"])
    current = metrics(summary, runs)
    findings = drift(agent, json.loads(row["baseline"]), current)
    details = dict(replay=replay, config=row["config"], model=agent.model,
                   baseline=agent.baseline, metrics=current, findings=findings)
    now = time.time()
    db.execute("INSERT INTO observations(id,suite,created,replay,details) VALUES(?,?,?,?,?)",
               (key, suite, now, int(replay), json.dumps(details)))
    if not replay:
        db.execute("UPDATE registry SET last_seen=? WHERE suite=?", (now, suite))
    if findings:
        audit(db, "monitor.alert", key)


def schedule_due():
    from app.utils import benchmark_history as history, agent_tasks
    from app.utils.private_payload import unseal
    from verifyai.benchmark import Benchmark
    with history.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        initialize(db)
        agent_tasks.initialize(db)
        now = time.time()
        for row in db.execute("SELECT * FROM registry WHERE due<=? LIMIT 20", (now,)).fetchall():
            suite = row["suite"]
            db.execute("UPDATE registry SET due=? WHERE suite=?", (now+row["interval_seconds"], suite))
            if db.execute("SELECT id FROM tasks WHERE suite=? AND status IN ('queued','running')",
                          (suite,)).fetchone():
                continue
            try:
                Benchmark.parse_raw(unseal(row["replay"]))
            except Exception:
                history.audit(db, "monitor.replay_error", suite)
                continue
            key = uuid4().hex
            db.execute("""INSERT INTO tasks(id,suite,actor,payload,status)
                       VALUES (?,?,?,?,'queued')""", (key, suite, "scheduler", row["replay"]))
            history.audit(db, "monitor.queued", key)
