"""
Export router — MLOps observability integration.

GET  /api/export/config — view current export backend configuration
POST /api/export/push   — manually push a past verification run to configured backends
POST /api/export/test   — send a test payload to verify backend connectivity
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional

from app.utils import database
from app.utils.exporters import ExportConfig, export_run, _build_export_payload

router = APIRouter()


class ExportPushRequest(BaseModel):
    run_id: str


class ExportTestRequest(BaseModel):
    backend: Optional[str] = None  # otlp | langsmith | webhook (or None for all)


@router.get("/export/config")
async def get_export_config():
    """Return the current export backend configuration (secrets masked)."""
    return ExportConfig.summary()


@router.post("/export/push")
async def push_run(req: ExportPushRequest):
    """
    Manually push a past verification run to all configured export backends.

    Useful for backfilling observability platforms with historical data.
    """
    runs = await database.get_verification_runs()
    run = next((r for r in runs if r.get("id") == req.run_id), None)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run '{req.run_id}' not found.")

    results = await export_run(run)
    return {
        "status": "success",
        "run_id": req.run_id,
        "export_results": results,
    }


@router.post("/export/test")
async def test_export(req: ExportTestRequest):
    """
    Send a synthetic test payload to verify export backend connectivity.

    Returns per-backend status (success/error/skipped).
    """
    test_run = {
        "id": "test-run-000",
        "timestamp": "2025-01-01T00:00:00",
        "source": "VerifyAI Export Test",
        "status": "passed",
        "prompt": "This is a connectivity test from VerifyAI.",
        "message": "Test response payload.",
        "expected_output": "",
        "results": {
            "safety_check": {"status": "passed", "score": 1.0, "message": "Test passed."},
        },
        "summary": {"passed": 1, "failed": 0, "warning": 0},
    }

    results = await export_run(test_run)

    if req.backend:
        results = [r for r in results if r.get("backend") == req.backend]

    all_ok = all(r.get("status") in ("success", "skipped") for r in results)
    return {
        "status": "success" if all_ok else "partial_failure",
        "export_results": results,
    }
