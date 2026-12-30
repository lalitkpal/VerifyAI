from unittest.mock import AsyncMock

import pytest

from app.evaluations import check_safety
from app.utils import database, exporters


def test_skipped_presidio_inconclusive(monkeypatch):
    monkeypatch.setattr(check_safety, "_get_presidio_analyzer", lambda: None)
    monkeypatch.setattr(check_safety, "verify_safety_content", lambda _: {"status":"passed"})
    monkeypatch.setattr(check_safety, "verify_safety_deberta", lambda _: {"status":"passed"})
    result = check_safety.run_safety_verifications("", "OK")
    assert result["status"] == "inconclusive"
    assert "Presidio" in result["message"]


@pytest.mark.asyncio
async def test_no_raw_history_or_exports(monkeypatch):
    sample = "private@example.invalid"
    data = dict(prompt=sample, source=sample, message=sample, expected_output=sample,
                status="passed", passed_count=1, failed_count=0,
                results={"test":{"status":"passed", "message":sample, "details":sample}})
    assert sample not in str(exporters._build_export_payload(data))
    monkeypatch.setattr(database, "init_db", AsyncMock())
    execute = AsyncMock()
    monkeypatch.setattr(database.database, "execute", execute)
    monkeypatch.setenv("VERIFYAI_HISTORY_MODE", "metadata")
    await database.save_verification_run(**data)
    assert sample not in str(execute.call_args.args[0].compile().params)
    monkeypatch.setenv("VERIFYAI_HISTORY_MODE", "zero")
    await database.save_verification_run(**data)
    assert execute.call_count == 1


@pytest.mark.asyncio
async def test_model_rotation_and_retention(monkeypatch, tmp_path):
    from cryptography.fernet import Fernet
    from app.routers.models import get_models
    url = "sqlite:///" + str(tmp_path / "legacy.db")
    engine = database.sqlalchemy.create_engine(url)
    database.metadata.create_all(engine)
    local = database.Database(url)
    monkeypatch.setattr(database, "database", local)
    old, new = (Fernet.generate_key().decode() for _ in range(2))
    monkeypatch.setenv("VERIFYAI_SECRET_KEY", old)
    monkeypatch.delenv("VERIFYAI_SECRET_KEY_FILE", raising=False)
    async with local:
        key = await database.save_model_endpoint("demo", "mock", "test", "sensitive", "local")
        assert "sensitive" not in str(await get_models())
        await database.save_model_endpoint("demo", "mock", "test", "", "local", endpoint_id=key)
        await local.execute("INSERT INTO verification_runs(id,timestamp) VALUES ('past','2000-01-01')")
        monkeypatch.setenv("VERIFYAI_HISTORY_DAYS", "1")
        monkeypatch.setenv("VERIFYAI_SECRET_KEY", new + "," + old)
        await database.maintain()
        monkeypatch.setenv("VERIFYAI_SECRET_KEY", new)
        assert not await local.fetch_all("SELECT * FROM verification_runs")
        assert (await database.get_model_endpoints())[-1]["api_key"] == "sensitive"
        await database.save_model_endpoint("demo", "mock", "test", "", "other", endpoint_id=key)
        assert not (await database.get_model_endpoints())[-1]["api_key"]
    engine.dispose()


@pytest.mark.asyncio
async def test_custom_endpoints_do_not_inherit_provider_secrets(monkeypatch):
    from app.utils.llm_execution import execute_llm_prompt
    from unittest.mock import patch, Mock
    monkeypatch.setenv("OPENAI_API_KEY", "private")
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as post:
        post.return_value = Mock(json=lambda: {"choices": [{"message": {"content": "ok"}}]})
        await execute_llm_prompt("custom", "local", base_url="https://demo.invalid", prompt="hello")
        assert "Authorization" not in post.call_args.kwargs["headers"]
        with pytest.raises(ValueError):
            await execute_llm_prompt("openai", "local", base_url="https://demo.invalid", prompt="hello")
        assert post.await_count == 1
