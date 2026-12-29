"""Collect only execute_tool spans. Keep arguments temporarily for policy checks."""
import json
import os
from app.utils.private_payload import seal, unseal
import re
import time

from app.utils import benchmark_history as history
from verifyai.otlp import attributes, import_trace


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS spans (
        trace TEXT, span TEXT, start INTEGER, finish INTEGER, received REAL, attempt TEXT,
        PRIMARY KEY(trace,span))""")
    db.execute("DELETE FROM spans WHERE received < ?", (time.time()-max(1, int(os.getenv("VERIFYAI_SPAN_SECONDS", "86400"))),))


def ingest(payload):
    rows = []
    for resource in payload["resourceSpans"]:
        for scope in resource.get("scopeSpans", []):
            for span in scope.get("spans", []):
                attrs = attributes(span.get("attributes", []))
                if attrs.get("gen_ai.operation.name") != "execute_tool":
                    continue
                trace, sid = span["traceId"].lower(), span["spanId"].lower()
                if not re.fullmatch("[0-9a-f]{32}", trace) or not re.fullmatch("[0-9a-f]{16}", sid):
                    raise ValueError
                calls, _ = import_trace({"resourceSpans": [{"scopeSpans": [{"spans": [span]}]}]})
                if os.getenv("VERIFYAI_TRACE_MODE") == "metadata":
                    calls[0]["arguments"] = {}
                rows.append((trace, sid, int(span["startTimeUnixNano"]), int(span["endTimeUnixNano"]),
                             time.time(), seal(json.dumps(calls[0], allow_nan=False))))
    with history.connection() as db:
        initialize(db)
        db.executemany("INSERT INTO spans(trace,span,start,finish,received,attempt) VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING", rows)
        for trace in {row[0] for row in rows}:
            history.audit(db, "trace.received", trace)


def load(trace):
    with history.connection() as db:
        initialize(db)
        rows = db.execute("SELECT * FROM spans WHERE trace=? ORDER BY start,rowid LIMIT 10001",
                          (trace,)).fetchall()
    if not rows:
        raise LookupError
    return [json.loads(unseal(row["attempt"])) for row in rows], (max(r["finish"] for r in rows)-rows[0]["start"])/1e6
