import json
from pathlib import Path

import pytest
from click.testing import CliRunner
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers.trajectory import router
from verifyai.cli.main import cli

examples = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def data():
    return {"policy": json.loads((examples / "benchmark-policy.json").read_text()),
            "runs": json.loads((examples / "runs.json").read_text())}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("VERIFYAI_BENCHMARK_DB", str(tmp_path / "reports.db"))
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


url = "/trajectory/history"


def save(client, data, suite="tickets"):
    response = client.post(url, params={"suite": suite}, json=data)
    assert response.status_code == 201
    return response.json()["id"]


def test_saved_comparison_and_redaction(client, data, tmp_path):
    data["runs"][0]["calls"][0]["arguments"]["private"] = "never-store"
    first = save(client, data)
    data["runs"][0].update(latency_ms=400, cost_microusd=2000, after={})
    second = save(client, data)
    latest = client.get(url + "?limit=1").json()[0]
    assert latest["id"] == second and "runs" not in latest
    assert client.get(url + "?offset=1").json()[0]["id"] == first
    report = client.get(f"{url}/{second}?baseline={first}").json()
    assert report["comparison"]["regressions"] == [
        "pass_rate", "mean_cost_microusd", "p95_latency_ms"]
    assert report["comparison"]["changes"]["pass_rate"]["delta"] == -.5
    assert report["runs"][0]["trace"][1] == {
        "agent": "planner", "tool": "handoff", "status": "success"}
    assert b"never-store" not in (tmp_path / "reports.db").read_bytes()


def test_incompatible_baselines(client, data):
    first = save(client, data)
    other = save(client, data, "different")
    data["policy"]["max_calls"] += 1
    changed = save(client, data)
    for key in (first, other, changed):
        assert client.get(f"{url}/{first}?baseline={key}").status_code == 422
    assert client.get(f"{url}/missing").status_code == 404


def test_offline_gate(data):
    args = ["benchmark", "--policy", str(examples / "benchmark-policy.json"),
            "--baseline", str(examples / "baseline.json"), "-"]
    runner = CliRunner()
    for latency, code in [(200, 0), (401, 1)]:
        data["runs"][0]["latency_ms"] = latency
        result = runner.invoke(cli, args, input=json.dumps(data["runs"]))
        assert result.exit_code == code, result.output
        report = json.loads(result.output)
        assert report["passed"] == 2
        assert report["comparison"]["regressions"] == (["p95_latency_ms"] if code else [])
