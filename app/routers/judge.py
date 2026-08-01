"""
Judge router — LLM-as-a-Judge with custom rubrics (G-Eval style).

Endpoints:
  Rubrics:
    GET    /api/rubrics              list all rubrics
    POST   /api/rubrics              create or update a rubric
    GET    /api/rubrics/{id}         get a rubric by id
    DELETE /api/rubrics/{id}         delete a rubric

  Judge configs:
    GET    /api/judge/configs        list all judge model configs
    POST   /api/judge/configs        create or update a judge config
    DELETE /api/judge/configs/{id}   delete a judge config

  Evaluation:
    POST   /api/judge/run            run a judge evaluation
"""
from fastapi import APIRouter, HTTPException

from app.schemas import JudgeConfigRequest, JudgeRunRequest, RubricRequest
from app.utils import database
from app.evaluations.check_judge import run_judge, _normalise_rubric

router = APIRouter()


# ---------------------------------------------------------------------------
# Rubric CRUD
# ---------------------------------------------------------------------------

@router.get("/rubrics")
async def list_rubrics():
    return await database.get_rubrics()


@router.post("/rubrics")
async def save_rubric(req: RubricRequest):
    criteria_dicts = (
        [c.dict() for c in req.criteria] if req.criteria else None
    )
    rubric_id = await database.save_rubric(
        name=req.name,
        rubric_text=req.rubric_text,
        description=req.description or "",
        criteria=criteria_dicts,
        rubric_id=req.id,
    )
    return {"status": "success", "id": rubric_id}


@router.get("/rubrics/{rubric_id}")
async def get_rubric(rubric_id: str):
    rubric = await database.get_rubric(rubric_id)
    if rubric is None:
        raise HTTPException(status_code=404, detail=f"Rubric '{rubric_id}' not found.")
    return rubric


@router.delete("/rubrics/{rubric_id}")
async def delete_rubric(rubric_id: str):
    await database.delete_rubric(rubric_id)
    return {"status": "success"}


# ---------------------------------------------------------------------------
# Judge config CRUD
# ---------------------------------------------------------------------------

@router.get("/judge/configs")
async def list_judge_configs():
    configs = await database.get_judge_configs()
    # Mask API keys — return only last 4 chars
    for c in configs:
        key = c.get("api_key", "")
        c["api_key"] = f"****{key[-4:]}" if len(key) > 4 else ("****" if key else "")
    return configs


@router.post("/judge/configs")
async def save_judge_config(req: JudgeConfigRequest):
    config_id = await database.save_judge_config(
        name=req.name,
        provider=req.provider,
        model_name=req.model_name,
        api_key=req.api_key or "",
        base_url=req.base_url or "",
        is_default=req.is_default if req.is_default is not None else False,
        config_id=req.id,
    )
    return {"status": "success", "id": config_id}


@router.delete("/judge/configs/{config_id}")
async def delete_judge_config(config_id: str):
    await database.delete_judge_config(config_id)
    return {"status": "success"}


# ---------------------------------------------------------------------------
# Judge run
# ---------------------------------------------------------------------------

@router.post("/judge/run")
async def run_judge_evaluation(req: JudgeRunRequest):
    """
    Run an LLM-as-a-Judge evaluation.

    Rubric resolution (in priority order):
      1. rubric_inline  — rubric text supplied directly in the request
      2. rubric_id      — load a saved rubric from the database

    Judge model resolution (in priority order):
      1. judge_provider + judge_model supplied inline in the request
      2. judge_config_id — load a saved judge config from the database
      3. default judge config (is_default=True or first created)
    """
    # Resolve rubric
    if req.rubric_inline:
        rubric = req.rubric_inline
    elif req.rubric_id:
        saved = await database.get_rubric(req.rubric_id)
        if saved is None:
            raise HTTPException(status_code=404, detail=f"Rubric '{req.rubric_id}' not found.")
        rubric = saved.get("criteria") or saved["rubric_text"]
    else:
        raise HTTPException(
            status_code=422,
            detail="Provide either rubric_id or rubric_inline.",
        )

    # Resolve judge model config
    provider = req.judge_provider
    model = req.judge_model
    api_key = req.judge_api_key or ""
    base_url = req.judge_base_url or ""

    if not (provider and model):
        # Load from saved config
        if req.judge_config_id:
            cfg = await database.get_judge_configs()
            cfg_map = {c["id"]: c for c in cfg}
            config = cfg_map.get(req.judge_config_id)
            if config is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Judge config '{req.judge_config_id}' not found.",
                )
        else:
            config = await database.get_default_judge_config()

        if config is None:
            raise HTTPException(
                status_code=422,
                detail=(
                    "No judge model configured. Supply judge_provider + judge_model inline, "
                    "or create a judge config via POST /api/judge/configs."
                ),
            )
        provider = config["provider"]
        model = config["model_name"]
        api_key = config.get("api_key", "")
        base_url = config.get("base_url", "")

    result = await run_judge(
        prompt=req.prompt,
        output=req.output,
        rubric=rubric,
        judge_provider=provider,
        judge_model=model,
        judge_api_key=api_key,
        judge_base_url=base_url,
    )

    # Attach resolved rubric metadata to the response
    result["judge_model"] = model
    result["judge_provider"] = provider
    if req.rubric_id:
        result["rubric_id"] = req.rubric_id

    return result
