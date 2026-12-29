"""
Job queue abstraction for large batch verification runs.

When Redis is available (REDIS_URL env var set), jobs are dispatched to ARQ
workers. When Redis is absent, an in-process asyncio-based fallback is used so
the app works in dev/local environments without a Redis dependency.
"""
import asyncio
from verifyai.personal import history_mode, sanitize
import os
import uuid
from datetime import datetime
from typing import Any

# ---------------------------------------------------------------------------
# In-process job store (fallback when Redis is unavailable)
# ---------------------------------------------------------------------------

_jobs: dict[str, dict] = {}   # job_id -> job record


def _new_job(job_type: str, payload: dict) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "type": job_type,
        "status": "queued",
        "created_at": datetime.utcnow().isoformat(),
        "completed_at": None,
        "result": None,
        "error": None,
        "payload": payload,
    }


def expire_jobs():
    from datetime import timedelta
    cutoff = (datetime.utcnow() - timedelta(seconds=max(1, int(
        os.getenv("VERIFYAI_JOB_SECONDS", "86400"))))).isoformat()
    for key, job in list(_jobs.items()):
        if job.get("completed_at") and job["completed_at"] < cutoff:
            _jobs.pop(key, None)


async def get_job(job_id: str) -> dict | None:
    expire_jobs()
    return _jobs.get(job_id)


async def list_jobs() -> list[dict]:
    expire_jobs()
    return sorted(_jobs.values(), key=lambda j: j["created_at"], reverse=True)


# ---------------------------------------------------------------------------
# Batch job execution
# ---------------------------------------------------------------------------

async def _execute_batch_job(job_id: str, items: list[dict], model_description: str, checks: list | None):
    """Run the batch pipeline items and store results against the job_id."""
    from app.schemas import VerifyRequest
    from app.routers.verify import _run_pipeline

    _jobs[job_id]["status"] = "in_progress"
    try:
        async def process(item: dict):
            return await _run_pipeline(VerifyRequest(
                source=model_description,
                prompt=item.get("prompt", ""),
                message=item.get("message", ""),
                expected_output=item.get("expected_output") or "",
                checks=item.get("checks") or checks,
            ))

        run_results = await asyncio.gather(*[process(i) for i in items])
        passed = sum(1 for r in run_results if r["status"] == "passed")
        _jobs[job_id].update({
            "status": "completed",
            "completed_at": datetime.utcnow().isoformat(),
            "result": {
                "status": "success",
                "passed_runs": passed,
                "failed_runs": len(run_results) - passed,
                "total_runs": len(run_results),
                "results": [sanitize(r) for r in run_results],
            },
        })
    except Exception as exc:
        _jobs[job_id].update({
            "status": "failed",
            "completed_at": datetime.utcnow().isoformat(),
            "error": type(exc).__name__,
        })


async def enqueue_batch_job(items: list[dict], model_description: str, checks: list | None) -> str:
    """
    Enqueue a batch verification job.

    Returns the job_id immediately. The caller should poll GET /api/jobs/{job_id}
    for status and results.

    Falls back to in-process asyncio background task when Redis is unavailable.
    """
    expire_jobs()
    job = _new_job("batch_verify", {"item_count": len(items)})
    job_id = job["id"]
    _jobs[job_id] = job

    redis_url = os.environ.get("REDIS_URL", "")
    if redis_url and os.getenv("VERIFYAI_ALLOW_RAW_REDIS") == "1" and history_mode() != "zero":
        try:
            from arq import create_pool
            from arq.connections import RedisSettings
            pool = await create_pool(RedisSettings.from_dsn(redis_url))
            await pool.enqueue_job(
                "run_batch_verify",
                job_id, items, model_description, checks,
                _job_id=job_id, _expires=max(1, int(os.getenv("VERIFYAI_JOB_SECONDS", "86400"))),
            )
            return job_id
        except Exception:
            pass   # Redis unavailable — fall through to in-process

    # In-process fallback: run as a background asyncio task
    asyncio.create_task(_execute_batch_job(job_id, items, model_description, checks))
    return job_id


# ---------------------------------------------------------------------------
# ARQ worker functions (used when Redis IS available)
# ---------------------------------------------------------------------------

async def run_batch_verify(ctx: dict, job_id: str, items: list, model_description: str, checks: list | None):
    """ARQ worker entrypoint — mirrors _execute_batch_job."""
    await _execute_batch_job(job_id, items, model_description, checks)


class WorkerSettings:
    keep_result = 0
    functions = [run_batch_verify]
    redis_settings_from_env = True
