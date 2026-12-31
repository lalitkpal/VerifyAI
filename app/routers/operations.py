"""Tenant registry, alert stream, review workflow and evidence bundles."""
import json
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4
from typing import Literal
from verifyai.privacy_report import TYPES, render_table

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import conint

from app.utils import benchmark_history as history, monitor
from app.utils.private_payload import seal
from app.utils.store import setting
from verifyai.benchmark import Benchmark
from verifyai.evidence import sign
from verifyai.governance import catalog
from verifyai.monitor import Agent, Item, Review, metrics
from verifyai.privacy import Code
from verifyai.security import digest
from verifyai.trajectory import Schema

router = APIRouter(prefix="/api/operations")


@contextmanager
def transaction():
    with history.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        monitor.initialize(db)
        yield db


def registry(db, suite):
    row = db.execute("SELECT * FROM registry WHERE suite=?", (suite,)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown suite")
    return row


@router.post("/agents")
def register(agent: Agent):
    if set(agent.frameworks) - catalog().keys():
        raise HTTPException(422, "Unknown framework")
    with transaction() as db:
        row = db.execute("SELECT * FROM benchmarks WHERE id=? AND suite=?",
                         (agent.baseline, agent.suite)).fetchone()
        if not row:
            raise HTTPException(404, "Unknown suite baseline")
        base = metrics(json.loads(row["summary"]), json.loads(row["runs"]))
        if base["status"] != "passed":
            raise HTTPException(409, "Choose a passing baseline")
        db.execute("""INSERT INTO registry(suite,config,baseline,last_seen) VALUES(?,?,?,?)
            ON CONFLICT(suite) DO UPDATE SET config=excluded.config,baseline=excluded.baseline,
            replay=NULL,due=NULL,interval_seconds=NULL""",
                   (agent.suite, agent.json(), json.dumps(base), datetime.fromisoformat(row["created"]).timestamp()))
        current = db.execute("SELECT result FROM readiness WHERE suite=?", (agent.suite,)).fetchone()
        if current:
            db.execute("UPDATE readiness SET created=0 WHERE suite=?", (agent.suite,))
        history.audit(db, "registry.updated", digest(agent.dict()))
    return base


class Schedule(Schema):
    seconds: conint(strict=True, ge=300, le=2592000)
    recording: Benchmark


@router.put("/schedule/{suite}")
def schedule(suite: Code, body: Schedule):
    if len(body.recording.json().encode()) > 1048576:
        raise HTTPException(413, "Recording exceeds 1 MiB")
    with transaction() as db:
        registry(db, suite)
        db.execute("UPDATE registry SET replay=?,interval_seconds=?,due=? WHERE suite=?",
                   (seal(body.recording.json()), body.seconds, time.time(), suite))
        history.audit(db, "schedule.enabled", suite)
    return {"seconds": body.seconds}


@router.delete("/schedule/{suite}")
def disable(suite: Code):
    with transaction() as db:
        registry(db, suite)
        db.execute("UPDATE registry SET replay=NULL,interval_seconds=NULL,due=NULL WHERE suite=?", (suite,))
        history.audit(db, "schedule.disabled", suite)
    return {"enabled": False}


@router.post("/items")
def create(body: Item):
    if body.due < datetime.now(timezone.utc).date():
        raise HTTPException(422, "Past due date")
    with transaction() as db:
        registry(db, body.suite)
        if body.parent and not db.execute("SELECT id FROM cases WHERE suite=? AND id=?",
                                          (body.suite, body.parent)).fetchone():
            raise HTTPException(404, "Unknown parent")
        key = uuid4().hex
        db.execute("INSERT INTO cases(id,suite,creator,details) VALUES(?,?,?,?)",
                   (key, body.suite, history.principal.get(), body.json()))
        history.audit(db, "case.created", key)
    return {"id": key}


@router.post("/review/{key}")
def review(key: str, body: Review, request: Request):
    if request.state.account.role != "auditor":
        raise HTTPException(403, "Auditor required")
    with transaction() as db:
        row = db.execute("SELECT * FROM cases WHERE id=?", (key,)).fetchone()
        if not row:
            raise HTTPException(404, "Unknown item")
        item = Item.parse_raw(row["details"])
        actor = history.principal.get()
        if actor in (row["creator"], item.owner):
            raise HTTPException(403, "Independent review required")
        if row["review"] or (body.decision == "accepted" and item.due < datetime.now(timezone.utc).date()):
            raise HTTPException(409, "Already reviewed or expired")
        result = dict(body.dict(), reviewer=actor, created=time.time())
        db.execute("UPDATE cases SET review=? WHERE id=?", (json.dumps(result), key))
        history.audit(db, "case."+body.decision, key)
    return result


def observations(db, after):
    return [dict(json.loads(r["details"]), cursor=r["idx"], suite=r["suite"], id=r["id"],
                 created=r["created"]) for r in db.execute("""SELECT rowid AS idx,* FROM observations
                 WHERE rowid>? ORDER BY rowid LIMIT 1000""", (after,))]


@router.get("/feed")
def feed(after: int = Query(0, ge=0)):
    with transaction() as db:
        return Response("".join(json.dumps(x)+"\n" for x in observations(db, after)),
                        media_type="application/x-ndjson")


def snapshot(db):
    agents, items = [], []
    now = time.time()
    for row in db.execute("SELECT * FROM registry ORDER BY suite"):
        a = Agent.parse_raw(row["config"])
        def recent(channel):
            result = db.execute("""SELECT id,created,details FROM observations
                WHERE suite=? AND replay=? ORDER BY created DESC,rowid DESC LIMIT 1""",
                (a.suite, channel)).fetchone()
            return dict(json.loads(result["details"]), id=result["id"],
                        created=result["created"]) if result else None

        latest, replay = recent(0), recent(1)
        stale = now-row["last_seen"] > a.stale_hours*3600
        gate = "inconclusive" if stale or not latest or latest["config"] != row["config"] else (
            "failed" if latest["findings"] else "passed")
        if row["interval_seconds"]:
            if not replay or replay["config"] != row["config"] or (
                    now - replay["created"] > row["interval_seconds"] + 90):
                if gate == "passed":
                    gate = "inconclusive"
            elif replay["findings"]:
                gate = "failed"
        assessment = db.execute("SELECT * FROM readiness WHERE suite=?", (a.suite,)).fetchone()
        readiness = dict(assessment) if assessment else None
        if readiness:
            readiness["stale"] = now - readiness["created"] > a.stale_hours * 3600
            if readiness["result"] == "failed":
                gate = "failed"
            elif gate == "passed" and (readiness["stale"] or readiness["result"] != "passed"):
                gate = "inconclusive"
        agents.append(dict(a.dict(), readiness=readiness, last_seen=row["last_seen"], stale=stale, gate=gate,
                           baseline_metrics=json.loads(row["baseline"]), latest=latest,
                           replay=replay, interval=row["interval_seconds"]))
    for row in db.execute("SELECT * FROM cases ORDER BY rowid"):
        item = json.loads(row["details"])
        review = json.loads(row["review"]) if row["review"] else None
        state = review["decision"] if review else "open"
        if state in ("open", "accepted") and item["due"] < datetime.now(timezone.utc).date().isoformat():
            state = "expired"
        items.append(dict(item, id=row["id"], creator=row["creator"], review=review, state=state))
    resolved = {i["parent"] for i in items if i["kind"] == "corrective_action"
                and i["state"] == "closed" and i["parent"]}
    for agent in agents:
        outstanding = [i for i in items if i["suite"] == agent["suite"] and i["id"] not in resolved and
                       (i["state"] in ("expired", "rejected") or
                        (i["state"] == "open" and i["severity"] in ("high", "critical")))]
        agent["blocked_by"] = [i["id"] for i in outstanding]
        if outstanding:
            agent["gate"] = "failed"
    return dict(agents=agents, items=items, created=now)


@router.get("/overview")
def overview():
    with transaction() as db:
        return snapshot(db)


@router.get("/bundle")
def bundle(request: Request):
    if request.state.account.role != "auditor":
        raise HTTPException(403, "Auditor required")
    key = setting("VERIFYAI_EVIDENCE_KEY")
    if not key or len(key.encode()) < 32:
        raise HTTPException(503, "Evidence key required")
    with transaction() as db:
        report = snapshot(db)
        report.update(tenant=request.state.account.tenant, audit=history.verify_log(db))
        history.audit(db, "operations.export", digest(report))
        return sign(report, key)


@router.get("/impact/{suite}")
def impact(suite: Code):
    with transaction() as db:
        registry(db, suite)
        data = snapshot(db)
        return dict(agent=next(a for a in data["agents"] if a["suite"] == suite),
                    records=[r for r in data["items"] if r["suite"] == suite],
                    questions=["Who is affected and what decisions can the agent make?",
                               "What data is necessary and where is it retained?",
                               "What harms remain after controls and human intervention?",
                               "Who reviews incidents, appeals and residual risk?"], manual_review=True)


@router.get("/summary/{fmt}")
def summary(fmt: Literal["pdf", "xlsx", "html"]):
    with transaction() as db:
        data = snapshot(db)
    rows = [["VerifyAI operations", datetime.fromtimestamp(data["created"], timezone.utc).isoformat()],
            ["Suite", "Model", "Owner", "Gate", "Freshness", "Live findings"]]
    for a in data["agents"]:
        rows.append([a["suite"], a["model"], a["owner"], a["gate"],
                     "stale" if a["stale"] else "current",
                     ", ".join(a["latest"]["findings"]) if a["latest"] else "No observations"])
    rows.append(["Suite", "Kind", "Owner", "Severity", "Due", "State", "Reference"])
    rows.extend([i[k] for k in ("suite", "kind", "owner", "severity", "due", "state", "reference")]
                for i in data["items"])
    return Response(render_table(rows, fmt, "Agent operations"), media_type=TYPES[fmt],
                    headers={"Content-Disposition": f'attachment; filename="operations.{fmt}"'})
