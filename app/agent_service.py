"""Isolated agent API. No legacy dashboard, model credentials or shared history."""
import os
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, FileResponse
from app.routers.operations import router as operations_router
from app.utils.monitor import schedule_due
from app.routers.governance import router as governance_router
from app.routers.privacy import router as privacy_router
from app.routers.security import router as security_router
from app.utils.access import accounts, authenticate, RequestGuard
from pydantic import ValidationError

from app.routers.trajectory import load_report, router
from app.utils import agent_tasks, collector
from app.utils import benchmark_history as history
from verifyai.benchmark import Benchmark, BenchmarkPolicy, benchmark
from verifyai.trajectory import Name, Schema


class Capture(Schema):
    policy: BenchmarkPolicy
    run: dict


def database(tenant):
    root = Path(os.environ.get("VERIFYAI_DATA", "agent-data"))
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return str(root / (tenant + ".sqlite3"))


app = FastAPI(title="VerifyAI Agent Service", redirect_slashes=False)
app.add_middleware(RequestGuard)
app.include_router(router, prefix="/api")
app.include_router(security_router)
app.include_router(privacy_router)
app.include_router(governance_router)
app.include_router(operations_router)


@app.get("/operations", include_in_schema=False)
def operations():
    return FileResponse(Path(__file__).parent / "static" / "operations.html")


@app.get("/governance", include_in_schema=False)
def governance_center():
    return FileResponse(Path(__file__).parent / "static" / "governance.html")


@app.get("/privacy", include_in_schema=False)
def privacy_center():
    return FileResponse(Path(__file__).parent / "static" / "privacy.html",
                        headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})


@app.get("/security", include_in_schema=False)
def center():
    return FileResponse(Path(__file__).parent / "static" / "security.html",
                        headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})


@app.middleware("http")
async def authorize(request: Request, call_next):
    path = request.scope["path"].rstrip("/")
    if path in ("/security", "/privacy", "/governance", "/operations") and request.method == "GET":
        return await call_next(request)
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    account = authenticate(token)
    if not token or scheme.lower() != "bearer" or not account:
        return JSONResponse({"detail": "Authentication required"}, 401,
                            headers={"WWW-Authenticate": "Bearer"})
    if account.role == "agent":
        allowed = path.startswith("/api/security/sessions/") and (
            (request.method == "POST" and path.endswith("/authorize")) or
            (request.method == "GET" and path.endswith("/active")))
    elif path == "/v1/traces":
        allowed = account.role in ("collector", "operator")
    elif path in ("/api/governance/assess", "/api/privacy/assess", "/api/privacy/scope"):
        allowed = account.role in ("operator", "auditor")
    elif path.startswith("/api/operations/review/"):
        allowed = account.role == "auditor"
    elif path == "/api/audit":
        allowed = account.role == "auditor"
    elif path.startswith("/api/security/") and account.role == "auditor":
        allowed = request.method == "GET" or path.startswith(("/api/security/reviews/",
            "/api/security/incidents/")) or path.endswith("/stop")
    elif request.method == "GET":
        allowed = account.role != "collector"
    else:
        allowed = account.role == "operator"
    if not allowed:
        return JSONResponse({"detail": "Role not permitted"}, 403)
    scope = history.tenant_db.set(database(account.tenant))
    actor = history.principal.set(account.actor)
    request.state.account = account
    try:
        return await call_next(request)
    finally:
        history.tenant_db.reset(scope)
        history.principal.reset(actor)


@app.post("/v1/traces")
def collect(payload: dict):
    try:
        collector.ingest(payload)
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError, RecursionError):
        raise HTTPException(400, "Invalid OTLP JSON tool spans") from None
    return {}


@app.post("/api/captures/{trace}/evaluate", status_code=201)
def finalize(trace: str, body: Capture, suite: Name):
    try:
        calls, elapsed = collector.load(trace.lower())
        values = dict(body.run)
        values.setdefault("latency_ms", elapsed)
        request = Benchmark(policy=body.policy, runs=[dict(values, calls=calls)])
    except LookupError:
        raise HTTPException(404, "No collected tool spans") from None
    except ValidationError as exc:
        raise HTTPException(422, exc.errors()) from exc
    return history.save(suite, benchmark(request), request)


@app.post("/api/tasks", status_code=202)
def submit(request: Benchmark, suite: Name):
    return {"id": agent_tasks.enqueue(suite, request)}


@app.get("/api/tasks/{key}")
def poll(key: str):
    result = agent_tasks.status(key)
    if not result:
        raise HTTPException(404, "Unknown job")
    return result


@app.get("/api/audit")
def audit(request: Request, limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0)):
    if request.state.account.role != "auditor":
        raise HTTPException(403, "Auditor role required")
    with history.connection() as db:
        return [dict(row) for row in db.execute(
            "SELECT * FROM audit ORDER BY rowid DESC LIMIT ? OFFSET ?", (limit, offset))]


@app.get("/api/evidence/{key}")
def evidence(key: str, request: Request):
    report = load_report(key)
    with history.connection() as db:
        history.audit(db, "evidence.exported", report["id"])
        records = db.execute("SELECT * FROM audit WHERE target=? ORDER BY rowid", (key,))
        return JSONResponse({"version": 1, "tenant": request.state.account.tenant, "report": report, "audit": [dict(r) for r in records]},
                            headers={"Content-Disposition": f'attachment; filename="{report["id"]}.json"'})


def worker():
    next_poll = 0
    while True:
        poll = time.monotonic() >= next_poll
        if poll:
            next_poll = time.monotonic() + 30
        worked = False
        for tenant in sorted({a.tenant for a in accounts().values()}):
            history.tenant_db.set(database(tenant))
            if poll:
                schedule_due()
            worked |= agent_tasks.process_one()
        if not worked:
            time.sleep(1)


if __name__ == "__main__":
    worker()
