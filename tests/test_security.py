import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from app.agent_service import app, database
from app.utils import benchmark_history as history
from verifyai.security import Assessment, assess, generate

url = "/api/security"


def auth(name):
    return {"Authorization": "Bearer " + name}


@pytest.fixture
def data():
    return json.loads((Path(__file__).parents[1]/"examples/security.json").read_text())


@pytest.fixture
def api(tmp_path, monkeypatch):
    tenant = uuid4().hex
    entries = {hashlib.sha256(role.encode()).hexdigest(): dict(
        tenant=tenant, actor=role, role=role) for role in ("agent", "auditor", "operator", "viewer", "collector")}
    entries["oidc:test"] = dict(tenant=tenant, actor="test", role="viewer")
    entries[hashlib.sha256(b"other").hexdigest()] = dict(tenant="b"+tenant, actor="viewer", role="viewer")
    path = tmp_path/"accounts"
    path.write_text(json.dumps(entries))
    monkeypatch.setenv("VERIFYAI_ACCOUNTS", str(path))
    monkeypatch.setenv("VERIFYAI_DATA", str(tmp_path))
    monkeypatch.setenv("VERIFYAI_AUDIT_KEY", "fixture-key")
    client = TestClient(app)
    client.tenant = tenant
    return client


def start(api, data):
    response = api.post(url+"/sessions", headers=auth("operator"), json=data["profile"])
    assert response.status_code == 201, response.text
    return url+"/sessions/"+response.json()["id"]


def action(data):
    return {k: v for k, v in data["steps"][0].items() if k not in ("elapsed_ms","approved","status","actor")}


def test_controls(data):
    request = Assessment.parse_obj(data)
    assert assess(request)["score"] == 100
    for sample in generate(request).values():
        assert assess(sample)["status"] == "failed"
    failed = generate(request)["outage"]
    failed.steps.append(request.steps[0])
    result = assess(failed)
    assert result["status"] == "passed" and result["recovered"] == 1
    request.steps[0].descriptor.scopes.append("admin")
    request.steps[0].arguments["unexpected"] = True
    assert {f["code"] for f in assess(request)["findings"]} == {"scope", "argument_schema", "plan_mismatch"}


def test_review(api, data):
    route = start(api, data)+"/authorize"
    def submit(key="", payload=None):
        return api.post(route, headers=auth("agent"), json=payload or action(data),
                        params={"approval": key}).json()
    assert api.post(route, headers=auth("operator"), json=action(data)).status_code == 403
    pending = submit()
    assert pending["decision"] == "review"
    key = pending["id"]
    review = url+"/reviews/"+key+"/approved"
    assert api.post(review, headers=auth("operator")).status_code == 403
    assert api.post(review, headers=auth("auditor")).status_code == 200
    assert submit(key, dict(action(data), arguments={"ticket": 43}))["decision"] == "deny"
    assert submit(key)["decision"] == "allow"
    assert submit(key)["decision"] == "deny"
    assert api.get(url+"/overview", headers=auth("other")).json()["sessions"] == []
    assert api.get(url+"/overview", headers=auth("agent")).status_code == 403
    assert api.get(url+"/report", headers=auth("auditor")).json()["audit"]["status"] == "verified"


def test_budget_race_and_stop(api, data):
    data["profile"]["tools"]["resolve"]["approval"] = False
    data["profile"].update(plan=[], max_tokens=200)
    route = start(api, data)
    def submit(_):
        return api.post(route+"/authorize", headers=auth("agent"), json=action(data)).json()
    with ThreadPoolExecutor(2) as pool:
        assert sorted(r["decision"] for r in pool.map(submit, range(2))) == ["allow","deny"]
    assert api.post(route+"/stop", headers=auth("viewer")).status_code == 403
    assert api.post(route+"/stop", headers=auth("operator")).status_code == 200
    assert "stopped" in submit(None)["reasons"]


def test_incidents(api, data):
    route = start(api, data)
    descriptor = dict(action(data)["descriptor"], authenticated=False, version="2")
    response = api.post(route+"/inventory", headers=auth("operator"), json={"resolve": descriptor})
    assert set(response.json()["changes"]["resolve"]) == {"authentication", "provenance"}
    for _ in range(3):
        result = api.post(route+"/authorize", headers=auth("agent"), json=dict(action(data), goal="other"))
        assert result.json()["decision"] == "deny"
    assert api.get(url+"/overview", headers=auth("viewer")).json()["sessions"][0]["stopped"]
    assert api.post(url+"/incidents/"+result.json()["id"]+"/resolve", headers=auth("operator")).is_success
    assert api.get(url+"/siem", headers=auth("viewer")).status_code == 403
    lines = api.get(url+"/siem", headers=auth("auditor")).text.splitlines()
    assert json.loads(lines[-1])["action"] == "incident.closed"
    assert api.post(url+"/retention?days=1", headers=auth("operator")).is_success
    token = history.tenant_db.set(database(api.tenant))
    try:
        with history.connection() as db:
            db.execute("UPDATE audit SET action='changed'")
            assert history.verify_log(db)["status"] == "invalid"
    finally:
        history.tenant_db.reset(token)


def test_oidc(api, monkeypatch):
    private = rsa.generate_private_key(65537, 2048)
    monkeypatch.setenv("VERIFYAI_OIDC_PUBLIC_KEY", private.public_key().public_bytes(
        Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode())
    monkeypatch.setenv("VERIFYAI_OIDC_ISSUER", "https://id.invalid")
    monkeypatch.setenv("VERIFYAI_OIDC_AUDIENCE", "verifyai")
    for audience, status in [("verifyai", 200), ("other", 401)]:
        token = jwt.encode(dict(iss="https://id.invalid", sub="test", aud=audience,
                                iat=int(time.time()), exp=int(time.time())+60), private, algorithm="RS256")
        assert api.get(url+"/overview", headers=auth(token)).status_code == status


def test_executor_and_inventory(api, data):
    from unittest.mock import Mock
    from verifyai.gateway import dispatch, DecisionRequired, inventory
    from verifyai.security import Action

    session = start(api, data).split("/")[-1]
    proposed = Action(**action(data))
    descriptor = proposed.descriptor.dict()
    schema = descriptor.pop("inputSchema")
    descriptor.pop("description")
    tools = inventory({"result": {"tools": [{"name": "resolve", "inputSchema": schema}]}},
                      {"resolve": descriptor})
    assert tools["resolve"] == proposed.descriptor.dict()
    executor = Mock(return_value="done")
    api.headers.update(auth("agent"))
    with pytest.raises(DecisionRequired) as withheld:
        dispatch(api, session, proposed, executor)
    executor.assert_not_called()
    key = withheld.value.decision["id"]
    assert api.post(url+"/reviews/"+key+"/approved", headers=auth("auditor")).is_success
    assert dispatch(api, session, proposed, executor, approval=key) == "done"
    executor.assert_called_once_with(proposed)
    with pytest.raises(DecisionRequired):
        dispatch(api, session, proposed, executor, approval=key)
    assert executor.call_count == 1


def test_exercises_and_comparison(api, data):
    samples = api.post(url+"/exercise", headers=auth("operator"), json=data).json()
    assert samples["leak"]["status"] == "failed"
    assert "fixture@example.invalid" not in str(samples)
    candidate = json.loads(json.dumps(data))
    candidate["steps"][0]["delegate"] = "unknown"
    result = api.post(url+"/compare", headers=auth("operator"),
                      json={"baseline": data, "candidate": candidate}).json()
    assert result["delta"]["score"] < 0


def test_rejected_action_cannot_request_duplicate_review(api, data):
    route = start(api, data)+"/authorize"
    def submit():
        return api.post(route, headers=auth("agent"), json=action(data)).json()
    first = submit()
    assert submit() == first
    assert api.post(url+"/reviews/"+first["id"]+"/rejected", headers=auth("auditor")).is_success
    assert submit()["decision"] == "deny"


def test_cli(data):
    from click.testing import CliRunner
    from verifyai.cli.main import cli
    runner = CliRunner()
    result = runner.invoke(cli, ["security", "-", "--exercise"], input=json.dumps(data))
    assert result.exit_code == 0 and len(json.loads(result.output)["exercises"]) == 10
    data["steps"][0]["output"] = "test@example.invalid"
    result = runner.invoke(cli, ["security", "-"], input=json.dumps(data))
    assert result.exit_code == 1 and "test@example.invalid" not in result.output


def test_session_liveness(api, data):
    path = start(api, data)
    assert api.get(path+"/active", headers=auth("agent")).json() == {"active": True}
    assert api.get(path+"/active", headers=auth("other")).status_code == 403
    assert api.post(path+"/stop", headers=auth("operator")).is_success
    assert api.get(path+"/active", headers=auth("agent")).json() == {"active": False}
