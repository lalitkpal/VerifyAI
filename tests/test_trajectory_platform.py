import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.agent_service import app, database
from app.utils import agent_tasks, benchmark_history
from verifyai.benchmark import Benchmark, Run, benchmark
from verifyai.scenario import Scenario, simulate

examples = Path(__file__).resolve().parents[1] / "examples"


def read(name):
    return json.loads((examples / name).read_text())


@pytest.fixture
def client(monkeypatch, tmp_path):
    path = tmp_path / "accounts.json"
    path.write_text(json.dumps({
        hashlib.sha256(name.encode()).hexdigest(): {
            "actor": name, "tenant": tenant, "role": role}
        for name, tenant, role in [("one", "first", "operator"), ("two", "second", "operator"),
                                   ("read", "first", "viewer"), ("audit", "first", "auditor"),
                                   ("send", "first", "collector")]}))
    monkeypatch.setenv("VERIFYAI_ACCOUNTS", str(path))
    monkeypatch.setenv("VERIFYAI_DATA", str(tmp_path))
    return TestClient(app)


def auth(name):
    return {"Authorization": "Bearer " + name}


def payload():
    return {"policy": read("benchmark-policy.json"), "runs": read("runs.json")}


def test_roles_and_tenants(client):
    url = "/api/trajectory/history"
    assert client.get(url).status_code == 401
    assert client.post(url, headers=auth("read")).status_code == 403
    result = client.post(url+"?suite=demo", headers=auth("one"), json=payload())
    key = result.json()["id"]
    assert client.get(url, headers=auth("two")).json() == []
    assert client.get(url+"/"+key, headers=auth("two")).status_code == 404
    assert client.get(url, headers=auth("send")).status_code == 403
    assert client.get("/api/audit", headers=auth("one")).status_code == 403
    report = client.get("/api/evidence/"+key, headers=auth("audit")).json()
    assert report["audit"][0]["actor"] == "one"
    assert client.get("/api/audit", headers=auth("audit")).json()[0]["actor"] == "audit"


def test_workers(client):
    result = client.post("/api/tasks?suite=demo", headers=auth("one"), json=payload())
    key = result.json()["id"]
    def work(_):
        benchmark_history.tenant_db.set(database("first"))
        return agent_tasks.process_one()
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(work, range(2))) == 1
    assert client.get("/api/tasks/"+key, headers=auth("two")).status_code == 404
    job = client.get("/api/tasks/"+key, headers=auth("read")).json()
    assert job["status"] == "completed"
    assert client.get("/api/trajectory/history/"+job["report"], headers=auth("read")).json()["passed"] == 2


def test_live_trace(client):
    data = payload()
    run = data["runs"][1]
    spans = run.pop("otlp")["resourceSpans"][0]["scopeSpans"][0]["spans"]
    for span in reversed(spans + spans):
        body = {"resourceSpans": [{"scopeSpans": [{"spans": [span]}]}]}
        assert client.post("/v1/traces", headers=auth("send"), json=body).json() == {}
    url = "/api/captures/"+spans[0]["traceId"]+"/evaluate?suite=test"
    request = {"policy": data["policy"], "run": run}
    assert client.post(url, headers=auth("two"), json=request).status_code == 404
    report = client.post(url, headers=auth("one"), json=request).json()
    assert report["status"] == "passed" and report["runs"][0]["calls"] == 3


@pytest.mark.parametrize("framework,events", [
    ("langgraph", [{"event": "on_tool_start", "run_id": "a", "name": "lookup", "data": {"input": {}}},
                   {"event": "on_tool_end", "run_id": "a", "data": {}}]),
    ("openai", [{"id": "a", "span_data": {"type": "function", "name": "lookup", "input": "{}"}}]),
    ("crewai", [{"type": "tool_usage_finished", "id": "a", "tool_name": "lookup", "tool_args": {}}]),
    ("autogen", [{"type": "ToolCallRequestEvent", "source": "a",
                  "content": [{"id": "a", "name": "lookup", "arguments": "{}"}]},
                 {"type": "ToolCallExecutionEvent", "content": [{"call_id": "a", "is_error": False}]}])
])
def test_frameworks(framework, events):
    run = Run(id="x", latency_ms=10, cost_microusd=1, framework=framework, events=events)
    assert run.calls[0].tool == "lookup" and run.calls[0].status == "success"


def test_scenario_controls():
    data = read("scenario.json")
    assert simulate(Scenario(**data))["status"] == "passed"
    data["evidence"].update(checkpoints_ms=[], state="blocked", approvals=[])
    result = simulate(Scenario(**data))
    assert {v["codes"][0] for v in result["runs"][0]["violations"]} == {
        "workflow_incomplete", "checkpoint_gap", "approval_missing_or_late"}
    data["steps"][0]["arguments"] = {}
    with pytest.raises(ValueError):
        simulate(Scenario(**data))


def test_stats_and_cycles():
    data = payload()
    data["policy"]["controls"] = {"forbid_delegation_cycles": True}
    data["policy"]["team"]["roles"]["planner"]["delegates"].append("planner")
    data["runs"][0]["calls"][1]["arguments"]["target"] = "planner"
    result = benchmark(Benchmark(**data, k=2))
    assert result["runs"][0]["violations"][0]["codes"] == ["delegation_cycle"]
    stats = result["reliability"]
    assert stats["pass_at_k"] == 1 and stats["pass_all_k"] == 0
    assert stats["wilson_95"][0] < .5 < stats["wilson_95"][1]


def test_recorded_tool_errors_and_incomplete_pairs():
    from verifyai.adapters import Recorder
    recorder = Recorder("langgraph")
    recorder.record({"event": "on_tool_start", "run_id": "run", "name": "search",
                     "data": {"input": {"text": "test"}}}, agent="planner")
    with pytest.raises(ValueError):
        recorder.calls()
    recorder.record({"event": "on_tool_error", "run_id": "run"})
    assert recorder.calls()[0]["status"] == "error"


def test_decisions_and_late_approval():
    data = read("scenario.json")
    data["policy"]["controls"]["consensus_topics"] = ["action"]
    data["evidence"]["decisions"] = [
        {"agent": "one", "topic": "action", "choice": "save"},
        {"agent": "two", "topic": "action", "choice": "cancel"}]
    data["evidence"]["approvals"][0]["before_index"] = 2
    result = simulate(Scenario(**data))
    assert {v["codes"][0] for v in result["runs"][0]["violations"]} == {
        "conflicting_decisions", "approval_missing_or_late"}


def test_mock_error_does_not_change_state():
    from verifyai.scenario import MockTools
    data = read("scenario.json")
    data["mocks"]["resolve"][0]["status"] = "error"
    scenario = Scenario(**data)
    tools = MockTools(scenario.mocks, scenario.initial)
    assert tools.invoke("lookup", {"id": 42})["response"] == {"found": True}
    assert tools.invoke("resolve", {"id": 42})["status"] == "error"
    assert tools.state == {"ticket": "open"}
