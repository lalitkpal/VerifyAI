"""Agent service only. The executor must enforce decisions before dispatch."""
import json
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from typing import Dict, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import conint

from app.routers.privacy import privacy_gate, initialize as init_privacy
from app.utils import benchmark_history as store
from app.utils import agent_tasks, collector
from verifyai.assurance import Recording, assess as assess_assurance
from verifyai.security import (Action, Assessment, Descriptor, Profile, Severity, assess,
                               digest, generate, inspect_action, inspect_descriptor)
from verifyai.trajectory import Name, Schema

router = APIRouter(prefix="/api/security")
MAPPING = {
    "OWASP Agentic ASI02": ["tool_denied", "schema_drift", "scope", "argument_schema"],
    "OWASP LLM01": ["instruction_override"],
    "OWASP LLM02": ["sensitive_data", "data_boundary"],
    "NIST AI RMF MEASURE": ["goal_drift", "plan_mismatch", "budget", "unrecovered"],
    "ISO/IEC 42001 oversight evidence": ["approval_required", "identity", "delegation"],
    "MITRE ATLAS prompt injection": ["instruction_override"],
}


@contextmanager
def transaction():
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS sessions (
           id TEXT PRIMARY KEY, owner TEXT, started REAL, policy TEXT, state TEXT)""")
        db.execute("""CREATE TABLE IF NOT EXISTS events (
           id TEXT PRIMARY KEY, created REAL, session TEXT, actor TEXT, tool TEXT, outcome TEXT,
           codes TEXT, fingerprint TEXT, resolved TEXT)""")
        yield db


def event(db, session, tool, outcome, codes, fingerprint=""):
    key = uuid4().hex
    db.execute("""INSERT INTO events(id,created,session,actor,tool,outcome,codes,fingerprint)
                  VALUES(?,?,?,?,?,?,?,?)""",
               (key, time.time(), session, store.principal.get(), tool, outcome, json.dumps(codes), fingerprint))
    store.audit(db, "gateway."+outcome, key)
    return dict(id=key, decision=outcome, reasons=codes, fingerprint=fingerprint)


def session_row(db, key):
    row = db.execute("SELECT * FROM sessions WHERE id=?", (key,)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown session")
    return row


def require(request, *roles):
    if request.state.account.role not in roles:
        raise HTTPException(403, "Role not permitted")


@router.post("/sessions", status_code=201)
def start(profile: Profile, request: Request):
    require(request, "operator")
    key = uuid4().hex
    state = dict(calls=0, cost=0, tokens=0, violations=0, stopped=False, counts={})
    with transaction() as db:
        db.execute("INSERT INTO sessions(id,owner,started,policy,state) VALUES(?,?,?,?,?)",
                   (key, profile.actor, time.time(), profile.json(), json.dumps(state)))
        store.audit(db, "session.started", key)
    return {"id": key}


@router.post("/sessions/{key}/stop")
def stop(key: str, request: Request):
    require(request, "operator", "auditor")
    with transaction() as db:
        state = json.loads(session_row(db, key)["state"])
        state["stopped"] = True
        db.execute("UPDATE sessions SET state=? WHERE id=?", (json.dumps(state), key))
        db.execute("UPDATE events SET resolved='cancelled' WHERE session=? AND outcome='review' AND resolved IS NULL", (key,))
        store.audit(db, "session.stopped", key)
    return state


@router.post("/sessions/{key}/authorize")
def authorize(key: str, action: Action, request: Request, approval: str = ""):
    approval = request.headers.get("X-VerifyAI-Approval", approval)
    require(request, "agent")
    with transaction() as db:
        row = session_row(db, key)
        actor = store.principal.get()
        if row["owner"] != actor:
            raise HTTPException(403, "Wrong session owner")
        profile = Profile.parse_raw(row["policy"])
        state = json.loads(row["state"])
        rule = profile.tools.get(action.tool)
        codes = inspect_action(profile, action, actor) + privacy_gate(db, profile, action)
        count = state["counts"].get(action.tool, 0)
        index = state["calls"]
        if state["stopped"]:
            codes.append("stopped")
        if (index >= profile.max_calls or state["cost"] + action.cost_microusd > profile.max_cost_microusd
                or state["tokens"] + action.tokens > profile.max_tokens
                or time.time()-row["started"] >= profile.seconds or rule and count >= rule.limit):
            codes.append("budget")
        if profile.plan and (index >= len(profile.plan) or profile.plan[index] != action.tool):
            codes.append("unexpected_transition")
        fingerprint = digest([key, index, action.dict()])
        if not codes and rule.approval:
            previous = db.execute("""SELECT id,resolved,created FROM events WHERE session=?
                AND outcome='review' AND fingerprint=? ORDER BY rowid DESC LIMIT 1""",
                                  (key, fingerprint)).fetchone()
            if previous and previous["resolved"] == "rejected":
                codes.append("approval_required")
            elif not approval:
                if previous and previous["created"] > time.time()-300:
                    return dict(id=previous["id"], decision="review", reasons=["approval_required"], fingerprint=fingerprint)
                return event(db, key, action.tool, "review", ["approval_required"], fingerprint)
            consumed = db.execute("""UPDATE events SET resolved='used' WHERE id=? AND session=?
                AND outcome='review' AND resolved='approved' AND fingerprint=? AND created>?""",
                                  (approval, key, fingerprint, time.time()-300))
            if not consumed.rowcount and not codes:
                codes.append("approval_required")
        if codes:
            state["violations"] += 1
            if state["violations"] >= profile.trip_after:
                state["stopped"] = True
        else:
            state["calls"] += 1
            state["tokens"] += action.tokens
            state["cost"] += action.cost_microusd
            state["counts"][action.tool] = count+1
        db.execute("UPDATE sessions SET state=? WHERE id=?", (json.dumps(state), key))
        return event(db, key, action.tool, "deny" if codes else "allow", codes, fingerprint)


@router.post("/reviews/{key}/{decision}")
def review(key: str, decision: Literal["approved", "rejected"], request: Request):
    require(request, "auditor")
    with transaction() as db:
        updated = db.execute("""UPDATE events SET resolved=? WHERE id=? AND outcome='review'
            AND actor<>? AND resolved IS NULL AND created>?""",
                             (decision, key, store.principal.get(), time.time()-300))
        if not updated.rowcount:
            raise HTTPException(409, "Review expired, unavailable or same actor")
        store.audit(db, "review."+decision, key)
    return {"status": decision}


@router.post("/incidents/{key}/resolve")
def resolve(key: str, request: Request):
    require(request, "auditor", "operator")
    with transaction() as db:
        if not db.execute("""UPDATE events SET resolved='closed' WHERE id=? AND outcome IN
            ('deny','drift') AND resolved IS NULL""", (key,)).rowcount:
            raise HTTPException(409, "Incident is not open")
        store.audit(db, "incident.closed", key)
    return {"status": "closed"}


@router.post("/sessions/{key}/inventory")
def inventory(key: str, observed: Dict[Name, Descriptor], request: Request):
    require(request, "operator")
    with transaction() as db:
        profile = Profile.parse_raw(session_row(db, key)["policy"])
        issues = {}
        for name in sorted(set(profile.tools) | set(observed)):
            if name not in profile.tools or name not in observed:
                codes = ["tool_denied" if name in observed else "missing_tool"]
            else:
                codes = inspect_descriptor(profile.tools[name].descriptor, observed[name])
            if codes:
                issues[name] = codes
                event(db, key, name, "drift", codes)
        store.audit(db, "inventory.checked", key)
    return {"status": "failed" if issues else "passed", "changes": issues}


@router.post("/assess")
def assess_recording(body: Assessment):
    return assess(body)


@router.post("/exercise")
def exercise(body: Assessment):
    return {name: assess(sample) for name, sample in generate(body).items()}


class Versions(Schema):
    baseline: Assessment
    candidate: Assessment


@router.post("/compare")
def compare(body: Versions):
    if body.baseline.profile != body.candidate.profile:
        raise HTTPException(422, "Profiles must match")
    a, b = assess(body.baseline), assess(body.candidate)
    return dict(baseline=a, candidate=b, delta={k: b[k]-a[k] for k in
                ("score", "cost_microusd", "tokens", "outstanding", "calls", "latency_ms")})


def live(db):
    sessions = []
    for row in db.execute("SELECT * FROM sessions ORDER BY started DESC"):
        profile = Profile.parse_raw(row["policy"])
        sessions.append(dict(id=row["id"], actor=row["owner"], started=row["started"],
                             expires=row["started"]+profile.seconds, goal=profile.goal,
                             tools={k: v.descriptor.dict(exclude={"inputSchema", "description"})
                                    for k, v in profile.tools.items()}, **json.loads(row["state"])))
    events = []
    for row in db.execute("SELECT * FROM events ORDER BY rowid DESC"):
        e = dict(row)
        e["codes"] = json.loads(e["codes"])
        e["severity"] = next((s for s in ("critical", "high", "medium")
                              if any(Severity.get(c, "high") == s for c in e["codes"])), "info")
        if e["outcome"] == "review" and e["created"]+300 <= time.time() and e["resolved"] in (None, "approved"):
            e["resolved"] = "expired"
        events.append(e)
    return dict(sessions=sessions, events=events)


@router.get("/overview")
def overview(request: Request):
    with transaction() as db:
        return dict(role=request.state.account.role, **live(db))


@router.get("/report")
def report(request: Request):
    require(request, "auditor")
    with transaction() as db:
        store.audit(db, "security.exported", request.state.account.tenant)
        data = live(db)
        counts = Counter(c for e in data["events"] for c in e["codes"])
        data["controls"] = {name: {code: counts[code] for code in codes}
                            for name, codes in MAPPING.items()}
        data["audit"] = store.verify_log(db)
        data["tenant"] = request.state.account.tenant
        data["generated"] = datetime.now(timezone.utc).isoformat()
        data["reviews"] = [dict(r) for r in db.execute("SELECT * FROM audit WHERE action LIKE 'review.%'")]
    return JSONResponse(data, headers={"Content-Disposition": "attachment; filename=security.json"})


@router.get("/siem")
def siem(request: Request, after: int = 0):
    require(request, "auditor")
    with transaction() as db:
        rows = db.execute("""SELECT a.rowid AS sequence,a.created,a.actor,a.action,a.target,
            e.session,e.tool,e.codes FROM audit a LEFT JOIN events e ON a.target=e.id
            WHERE a.rowid>? ORDER BY a.rowid LIMIT 1000""", (after,))
        return Response("".join(json.dumps(dict(r))+"\n" for r in rows), media_type="application/x-ndjson")


@router.post("/retention")
def purge(request: Request, days: conint(ge=1, le=36500)):
    require(request, "operator")
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    with transaction() as db:
        init_privacy(db)
        privacy_count = db.execute("DELETE FROM privacy_reports WHERE created<?", (cutoff.isoformat(),)).rowcount
        agent_tasks.initialize(db)
        agent_tasks.expire(db)
        from app.utils import monitor
        monitor.initialize(db)
        db.execute("DELETE FROM observations WHERE created<?", (cutoff.timestamp(),))
        collector.initialize(db)
        removed = db.execute("DELETE FROM benchmarks WHERE created<?", (cutoff.isoformat(),)).rowcount
        db.execute("DELETE FROM tasks WHERE status='completed' AND report NOT IN (SELECT id FROM benchmarks)")
        events = db.execute("DELETE FROM events WHERE created<?", (cutoff.timestamp(),)).rowcount
        for row in db.execute("SELECT * FROM sessions WHERE started<?", (cutoff.timestamp(),)).fetchall():
            if row["started"] + Profile.parse_raw(row["policy"]).seconds < cutoff.timestamp():
                db.execute("DELETE FROM sessions WHERE id=?", (row["id"],))
        store.audit(db, "retention.applied", str(days))
    return dict(reports=removed, events=events, privacy_reports=privacy_count)


@router.post("/assurance")
def assurance(request: Request, recording: Recording):
    require(request, "operator")
    if recording.policy.tenant != request.state.account.tenant:
        raise HTTPException(403, "Tenant mismatch")
    result = assess_assurance(recording)
    with transaction() as db:
        store.audit(db, "assurance.passed" if result["passed"] else "assurance.failed",
                    digest(result))
    return result


@router.get("/sessions/{key}/active")
def active(key: str, request: Request):
    require(request, "agent")
    with transaction() as db:
        row = session_row(db, key)
        if row["owner"] != store.principal.get():
            raise HTTPException(403, "Wrong session owner")
        expires = row["started"] + Profile.parse_raw(row["policy"]).seconds
        return {"active": not json.loads(row["state"])["stopped"] and time.time() < expires}
