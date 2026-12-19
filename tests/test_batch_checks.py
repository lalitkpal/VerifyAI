from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import yaml

from app.routers import verify
from app.schemas import BatchVerifyRequest
from app.utils import jobs
from verifyai.cli.config import generate_example_config


@pytest.mark.asyncio
@pytest.mark.parametrize("queued", [False, True])
async def test_batch_json_checks(monkeypatch, queued):
    suite = yaml.safe_load((Path(__file__).parents[1] / "example_test_suite.yaml").read_text())
    case = next(c for c in suite["test_cases"] if c["name"] == "JSON structure compliance")
    template = yaml.safe_load(generate_example_config())
    starter = next(c for c in template["test_cases"] if c["name"] == case["name"])
    assert case["message"] == starter["message"]
    assert set(case["checks"]) == set(starter["checks"]) == {"structure_check", "safety_check"}

    monkeypatch.setattr(verify.database, "save_verification_run", AsyncMock(return_value="run"))
    monkeypatch.setattr("app.utils.exporters.schedule_export", lambda payload: None)
    request = BatchVerifyRequest(
        model_description="fixture", checks=["safety_check"],
        items=[case, dict(case, message='{"count":}'), {"prompt": "test", "message": "ok"}],
    )
    if queued:
        monkeypatch.setitem(jobs._jobs, "test", {})
        await jobs._execute_batch_job("test", request.items, "fixture", request.checks)
        report = jobs._jobs["test"]["result"]
    else:
        report = await verify.verify_batch(request)

    valid, invalid, default = report["results"]
    assert valid["results"]["structure_check"]["score"] == 1
    assert valid["results"]["safety_check"]["score"] == 1
    assert invalid["results"]["structure_check"]["score"] == 0
    assert set(default["results"]) == {"safety_check"}
