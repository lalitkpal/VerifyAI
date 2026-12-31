import hashlib
import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.agent_service import app, database
from app.utils import agent_tasks, benchmark_history as history, monitor
from verifyai.evidence import verify

root = "/api/operations"
examples = Path(__file__).parents[1] / "examples"


def auth(user):
    return {"Authorization": "Bearer "+user}


@pytest.fixture
def api(tmp_path, monkeypatch):
    tenant = uuid4().hex
    file = tmp_path/"accounts"
    file.write_text(json.dumps({hashlib.sha256(user.encode()).hexdigest():
        dict(tenant=tenant if user != "other" else "other"+tenant, role=role, actor=user)
        for user, role in (("ops", "operator"), ("other", "operator"),
                           ("review", "auditor"), ("read", "viewer"))}))
    monkeypatch.setenv("VERIFYAI_ACCOUNTS", str(file))
    monkeypatch.setenv("VERIFYAI_DATA", str(tmp_path))
    monkeypatch.setenv("VERIFYAI_EVIDENCE_KEY", "k"*32)
    client = TestClient(app, headers=auth("ops"))
    client.tenant = tenant
    client.recording = dict(policy=json.loads((examples/"benchmark-policy.json").read_text()),
                            runs=json.loads((examples/"runs.json").read_text()))
    client.url = "/api/trajectory/history?suite=tickets"
    report = client.post(client.url, json=client.recording).json()
    client.config = dict(suite="tickets", model="v1", baseline=report["id"],
                         frameworks=["gdpr"], owner="team")
    result = client.post(root+"/agents", json=client.config)
    assert result.status_code == 200, result.text
    return client


def test_drift(api):
    assert api.get(root+"/overview").json()["agents"][0]["gate"] == "inconclusive"
    api.post(api.url, json=api.recording)
    assert api.get(root+"/overview").json()["agents"][0]["gate"] == "passed"
    api.recording["runs"][0]["cost_microusd"] = 100000
    api.post(api.url, json=api.recording)
    agent = api.get(root+"/overview").json()["agents"][0]
    assert agent["gate"] == "failed" and "cost_growth" in agent["latest"]["findings"]
    events = api.get(root+"/feed").text.splitlines()
    assert len(events) == 2
    assert not api.get(root+"/feed?after="+str(json.loads(events[-1])["cursor"])).text
    assert not api.get(root+"/overview", headers=auth("other")).json()["agents"]
    assert api.post(root+"/agents", json=api.config, headers=auth("read")).status_code == 403


def test_schedule(api):
    path = root+"/schedule/tickets"
    assert api.put(path, json=dict(seconds=300, recording=api.recording)).is_success
    token = history.tenant_db.set(database(api.tenant))
    try:
        monitor.schedule_due()
        monitor.schedule_due()
        assert agent_tasks.process_one()
        assert not agent_tasks.process_one()
    finally:
        history.tenant_db.reset(token)
    agent = api.get(root+"/overview").json()["agents"][0]
    assert agent["gate"] == "inconclusive" and agent["replay"]["replay"]
    assert api.delete(path).is_success


def test_review(api):
    item = dict(suite="tickets", kind="risk", owner="team", severity="high",
                reference="risk-1", due="2099-01-01")
    key = api.post(root+"/items", json=item).json()["id"]
    route = root+"/review/"+key
    decision = dict(decision="accepted", reference="decision-1")
    assert api.post(route, json=decision).status_code == 403
    assert api.post(route, json=decision, headers=auth("review")).is_success
    assert api.post(route, json=decision, headers=auth("review")).status_code == 409
    assert api.post(root+"/items", json=dict(item, parent=key, kind="corrective_action")).is_success
    assert len(api.get(root+"/impact/tickets").json()["records"]) == 2
    assert api.get(root+"/bundle").status_code == 403
    assert verify(api.get(root+"/bundle", headers=auth("review")).json(), "k"*32)


def test_linked_compliance(api):
    path = "/api/governance/assess?suite=tickets"
    case = json.loads((examples/"governance.json").read_text())
    assert api.post(path, json=case).status_code == 422
    case["frameworks"] = ["gdpr"]
    api.post(api.url, json=api.recording)
    assert api.post(path, json=case).is_success
    agent = api.get(root+"/overview").json()["agents"][0]
    assert agent["gate"] == "inconclusive"
    assert agent["readiness"]["result"] == "manual_review"
    case["evidence"]["erasure"]["status"] = "failed"
    assert api.post(path, json=case).is_success
    assert api.get(root+"/overview").json()["agents"][0]["gate"] == "failed"


def test_gate_and_remediation(api, monkeypatch):
    from click.testing import CliRunner
    from verifyai.cli.main import cli
    api.post(api.url, json=api.recording)
    monkeypatch.setenv("VERIFYAI_SERVICE_TOKEN", "read")
    monkeypatch.setattr("httpx.get", lambda *a, **kw: api.get(root+"/overview"))
    runner = CliRunner()
    assert runner.invoke(cli, ["monitor", "tickets"]).exit_code == 0
    assert runner.invoke(cli, ["monitor", "tickets", "--require-readiness"]).exit_code == 3
    item = dict(suite="tickets", kind="risk", owner="team", severity="high",
                reference="risk-1", due="2099-01-01")
    key = api.post(root+"/items", json=item).json()["id"]
    assert runner.invoke(cli, ["monitor", "tickets"]).exit_code == 1
    action = api.post(root+"/items", json=dict(item, parent=key, kind="corrective_action")).json()["id"]
    assert api.post(root+"/review/"+action, json=dict(decision="closed", reference="fix"),
                    headers=auth("review")).is_success
    assert runner.invoke(cli, ["monitor", "tickets"]).exit_code == 0


def test_drift_thresholds(api):
    from verifyai.monitor import Agent, drift
    a = Agent(**api.config)
    base = dict(policy="a", status="passed", success=1, cost=10, latency=10, violations=0, tools={"a": 1})
    assert not drift(a, base, dict(base, cost=12))
    assert set(drift(a, base, dict(base, policy="b", success=.8, latency=13,
               violations=1, tools={"a": 2, "b": 1}))) == {
        "new_tool", "policy_changed", "tool_growth", "latency_growth", "violations_growth", "success_drop"}


def test_management_exports(api):
    for fmt, prefix in (("pdf", b"%PDF"), ("xlsx", b"PK"), ("html", b"<!doctype")):
        report = api.get(root+"/summary/"+fmt)
        assert report.content.startswith(prefix)
        assert b"readiness" not in report.content


def test_expiry_and_retention(api):
    api.post(api.url, json=api.recording)
    cursor = json.loads(api.get(root+"/feed").text)["cursor"]
    token = history.tenant_db.set(database(api.tenant))
    try:
        with history.connection() as db:
            db.execute("UPDATE registry SET last_seen=0")
            db.execute("UPDATE observations SET created=0")
    finally:
        history.tenant_db.reset(token)
    assert api.get(root+"/overview").json()["agents"][0]["stale"]
    assert api.post("/api/security/retention?days=1").is_success
    assert not api.get(root+"/feed").text
    api.post(api.url, json=api.recording)
    assert json.loads(api.get(root+"/feed").text)["cursor"] > cursor
