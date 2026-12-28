"""Tenant-specific privacy controls for the authenticated agent service."""
import json
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response

from app.utils import benchmark_history as history
from verifyai.privacy import PACKS, Case, Scope, Consent, evaluate, recommend, violations
from verifyai.privacy_report import TYPES, render
from verifyai.security import digest

router = APIRouter(prefix="/api/privacy")


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS permissions (
        id TEXT PRIMARY KEY, notice TEXT, state TEXT, changed TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS privacy_reports (
        id TEXT PRIMARY KEY, created TEXT, report TEXT)""")


@router.get("/frameworks")
def frameworks():
    return PACKS


@router.post("/scope")
def scope(body: Scope):
    return recommend(body)


@router.post("/consent")
def consent(body: Consent, request: Request):
    if request.state.account.role != "operator":
        raise HTTPException(403, "Operator required")
    key = digest([body.subject, body.purpose])
    with history.connection() as db:
        initialize(db)
        db.execute("""INSERT INTO permissions(id,notice,state,changed) VALUES(?,?,?,?)
                      ON CONFLICT(id) DO UPDATE SET notice=excluded.notice,state=excluded.state,
                      changed=excluded.changed""",
                   (key, body.notice, body.state, datetime.now(timezone.utc).isoformat()))
        history.audit(db, "consent."+body.state, key)
    return {"state": body.state}


def privacy_gate(db, profile, action):
    policy, flow = profile.privacy, action.privacy
    if not policy and not flow:
        return []
    if not policy or not flow or flow.blocked:
        return ["privacy_context"]
    initialize(db)
    row = db.execute("SELECT * FROM permissions WHERE id=?",
                     (digest([flow.subject, policy.purpose]),)).fetchone()
    granted = row and row["state"] == "grant" and row["notice"] == policy.notice
    codes = violations(policy, flow, granted)
    if flow.agent != profile.actor or flow.recipient != action.destination:
        codes.append("identity")
    if action.delegate and action.delegate not in policy.agents:
        codes.append("delegation")
    if flow.channel in ("rag", "memory", "handoff") and flow.source not in policy.stores:
        codes.append("memory_source")
    if not set(action.memory_sources).issubset(policy.stores):
        codes.append("memory_source")

    def keys(value):
        if isinstance(value, dict):
            for name, item in value.items():
                yield name
                yield from keys(item)
        if isinstance(value, list):
            for item in value:
                yield from keys(item)

    if not set(keys(action.arguments)).issubset(flow.fields):
        codes.append("minimization")
    return ["privacy."+code for code in sorted(set(codes))]


def download(report, fmt):
    if fmt not in TYPES:
        raise HTTPException(422, "Unknown export format")
    return Response(render(report, fmt), media_type=TYPES[fmt], headers={
        "Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="privacy.{fmt}"'})


@router.post("/assess")
def assess(body: Case, request: Request, save: bool = False, fmt: str = "json"):
    if request.state.account.role not in ("operator", "auditor"):
        raise HTTPException(403, "Operator or auditor required")
    if fmt not in TYPES:
        raise HTTPException(422, "Unknown export format")
    report = evaluate(body)
    if save:
        key = uuid4().hex
        report["id"] = key
        with history.connection() as db:
            initialize(db)
            db.execute("INSERT INTO privacy_reports(id,created,report) VALUES(?,?,?)",
                       (key, datetime.now(timezone.utc).isoformat(), json.dumps(report)))
            history.audit(db, "privacy.saved", key)
    return download(report, fmt)


@router.get("/reports")
def reports():
    with history.connection() as db:
        initialize(db)
        return [{"id": r["id"], "created": r["created"], "gate": json.loads(r["report"])["technical_gate"]}
                for r in db.execute("SELECT * FROM privacy_reports ORDER BY rowid DESC LIMIT 100")]


@router.get("/reports/{key}")
def read_report(key: str, fmt: str = "json"):
    with history.connection() as db:
        initialize(db)
        row = db.execute("SELECT report FROM privacy_reports WHERE id=?", (key,)).fetchone()
        if not row:
            raise HTTPException(404, "Unknown report")
        history.audit(db, "privacy.exported", key)
        return download(json.loads(row["report"]), fmt)
