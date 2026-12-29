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
