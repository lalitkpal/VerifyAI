"""SQLite queue for processes sharing a local data volume."""
import time
from uuid import uuid4

from app.utils import benchmark_history as history
from app.utils.private_payload import seal, unseal
from verifyai.benchmark import Benchmark, benchmark


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS tasks (
        id TEXT PRIMARY KEY, suite TEXT, actor TEXT, payload TEXT, status TEXT,
        claim TEXT, expires REAL, report TEXT, attempts INTEGER DEFAULT 0)""")


def enqueue(suite, request):
    key = uuid4().hex
    with history.connection() as db:
        initialize(db)
        db.execute("""INSERT INTO tasks(id,suite,actor,payload,status)
                      VALUES (?,?,?,?,'queued')""",
                   (key, suite, history.principal.get(), seal(request.json())))
        history.audit(db, "job.queued", key)
    return key


def status(key):
    with history.connection() as db:
        initialize(db)
        row = db.execute("SELECT id,status,report,attempts FROM tasks WHERE id=?", (key,)).fetchone()
        return dict(row) if row else None


def process_one():
    claim = uuid4().hex
    now = time.time()
    with history.connection() as db:
        initialize(db)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT * FROM tasks WHERE status='queued' OR
                            (status='running' AND expires < ?) ORDER BY rowid LIMIT 1""",
                         (now,)).fetchone()
        if row is None:
            return False
        key = row["id"]
        db.execute("""UPDATE tasks SET status='running',claim=?,expires=?,attempts=attempts+1
                      WHERE id=?""", (claim, now+600, key))
    actor = history.principal.set(row["actor"])
    try:
        if row["attempts"] >= 3:
            raise ValueError("Lease retry limit exceeded")
        request = Benchmark.parse_raw(unseal(row["payload"]))
        history.save(row["suite"], benchmark(request), request, job=(key, claim))
    except Exception:
        with history.connection() as db:
            if db.execute("""UPDATE tasks SET status='failed',payload=NULL
                             WHERE id=? AND claim=? AND status='running'""", (key, claim)).rowcount:
                history.audit(db, "job.failed", key)
    finally:
        history.principal.reset(actor)
    return True
