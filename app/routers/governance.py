from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request

from app.utils import benchmark_history as history
from app.utils.store import setting
from verifyai.evidence import sign
from verifyai.governance import Assessment, catalog, evaluate
from verifyai.security import digest

router = APIRouter(prefix="/api/governance")


@router.get("/packs")
def packs():
    return catalog()


@router.post("/assess")
def assess(case: Assessment, request: Request):
    account = request.state.account
    if account.role not in ("operator", "auditor"):
        raise HTTPException(403, "Operator or auditor required")
    if case.packs:
        raise HTTPException(422, "Custom packs are local CLI only")
    try:
        report = evaluate(case)
    except ValueError:
        raise HTTPException(422, "Invalid framework selection") from None
    report.update(tenant=account.tenant, created=datetime.now(timezone.utc).isoformat(),
                  input_digest=digest(case.dict()))
    key = setting("VERIFYAI_EVIDENCE_KEY")
    if key and len(key.encode()) < 32:
        raise HTTPException(503, "Invalid evidence signing configuration")
    with history.connection() as db:
        history.audit(db, "governance.assessed", digest(report))
    return sign(report, key) if key else {"report": report, "signature": None}
