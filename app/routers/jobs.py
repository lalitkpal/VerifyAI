from fastapi import APIRouter
from app.utils.jobs import get_job, list_jobs

router = APIRouter()


@router.get("/jobs")
async def get_all_jobs():
    """List all batch jobs and their statuses."""
    return await list_jobs()


@router.get("/jobs/{job_id}")
async def get_job_status(job_id: str):
    """Poll the status of a specific batch job."""
    job = await get_job(job_id)
    if job is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
    return job
