import hashlib
import json
from pathlib import Path
from uuid import uuid4

import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from app.agent_service import app, database
from app.utils import benchmark_history as store, collector, agent_tasks
from verifyai.benchmark import Benchmark
from verifyai.cli.main import cli
from verifyai.personal import screen, sanitize
from verifyai.privacy import Case, evaluate
from verifyai.privacy_report import render

fixtures = Path(__file__).resolve().parents[1] / "examples"


def read(name):
    return json.loads((fixtures / (name + ".json")).read_text())


@pytest.fixture
def data():
    return read("privacy")


@pytest.fixture
def api(monkeypatch, tmp_path):
    tenant = uuid4().hex
    path = tmp_path / "accounts.json"
    path.write_text(json.dumps({
        hashlib.sha256(key.encode()).hexdigest(): {
            "tenant": tenant if key != "other" else "b"+tenant, "actor": key,
            "role": key if key != "other" else "operator"}
        for key in ["agent", "operator", "viewer", "auditor", "other"]}))
    monkeypatch.setenv("VERIFYAI_DATA", str(tmp_path))
    monkeypatch.setenv("VERIFYAI_ACCOUNTS", str(path))
    client = TestClient(app)
    client.tenant = tenant
    return client


def auth(role="operator"):
    return {"Authorization": "Bearer "+role}


@pytest.mark.parametrize("text,category", [
    ("ABCDE1234F", "pan"), ("२३४५ ६७८९ ०१२३", "aadhaar"), ("example@upi", "upi"),
    ("123-45-6789", "ssn"), ("person@example.invalid", "email"),
    ("नाम: परीक्षण", "labelled"), ("IN1234567890123456", "iban"),
    ("AB1234567890123", "licence_in"), ("22-3333-4444-5555", "abha"),
])
def test_personal(text, category):
    for mode in ["redact", "mask", "tokenize", "block", "metadata"]:
        result = screen(text, mode, b"test")
        assert category in result["categories"]
        assert text not in str(result)
        assert result["blocked"] == (mode == "block")


def test_privacy_defaults(monkeypatch):
    monkeypatch.delenv("VERIFYAI_HISTORY_MODE", raising=False)
    run = dict(source="private", prompt="private", message="private", expected_output="private",
               results={"safety": {"details": "private", "message": "private", "status": "passed"}})
    assert "private" not in str(sanitize(run))


def test_consent(data):
    case = Case(**data)
    assert evaluate(case)["technical_gate"] == "passed"
    case.events[-1].blocked = False
    result = evaluate(case)
    assert result["technical_gate"] == "failed"
    assert [r["indices"] for r in result["controls"] if r["control"] == "consent"] == [[3], [3]]
    case.policy.basis["gdpr"] = "contract"
    assert next(r for r in evaluate(case)["controls"] if r["control"] == "consent"
                and r["framework"] == "gdpr")["status"] == "not_applicable"


def test_erasure_and_breach(data):
    case = Case(**data)
    erase = next(r for r in case.requests if r.right == "erase")
    del erase.probes["vectors"]
    assert evaluate(case)["technical_gate"] == "inconclusive"
    erase.probes["vectors"] = "present"
    assert evaluate(case)["technical_gate"] == "failed"
    erase.probes["vectors"] = "absent"
    case.incident.details_hours = 80
    assert [r["framework"] for r in evaluate(case)["controls"] if r["status"] == "failed"] == ["dpdp"]


def test_flows_and_redaction(data):
    data["events"][1].update(text="private@example.invalid", fields=["secret"], region="XX",
                             days=90, owner="another", training=True, purpose="marketing")
    report = evaluate(Case(**data))
    assert {"minimization", "purpose", "protection", "retention", "processor", "transfer"}.issubset(
        {r["control"] for r in report["controls"] if r["status"] == "failed"})
    for fmt, signature in dict(csv=b"VerifyAI", json=b"{", html=b"<!doctype", pdf=b"%PDF", xlsx=b"PK").items():
        content = render(report, fmt)
        assert content.startswith(signature)
        assert b"private@example.invalid" not in content and b"subject-1" not in content


def test_report_scope(api, data):
    endpoint = "/api/privacy/assess?save=true"
    assert api.post(endpoint, json=data, headers=auth("viewer")).status_code == 403
    report = api.post(endpoint, json=data, headers=auth()).json()
    url = "/api/privacy/reports/"+report["id"]
    assert api.get(url, headers=auth("other")).status_code == 404
    assert api.get(url, headers=auth("auditor")).json() == report
    assert api.get(url+"?fmt=pdf", headers=auth()).content.startswith(b"%PDF")


def test_runtime_withdrawal(api, data):
    security = read("security")
    profile = security["profile"]
    profile.update(privacy=data["policy"], plan=[])
    profile["tools"]["resolve"]["approval"] = False
    sid = api.post("/api/security/sessions", json=profile, headers=auth()).json()["id"]
    action = {k: v for k,v in security["steps"][0].items() if k not in ("actor","elapsed_ms","status","approved")}
    action["privacy"] = data["events"][1]
    def authorize():
        return api.post("/api/security/sessions/"+sid+"/authorize", json=action, headers=auth("agent")).json()
    assert authorize()["decision"] == "deny"
    grant = data["events"][0]
    assert api.post("/api/privacy/consent", json=grant, headers=auth("agent")).status_code == 403
    assert api.post("/api/privacy/consent", json=grant, headers=auth()).is_success
    assert authorize()["decision"] == "allow"
    assert api.post("/api/privacy/consent", json=data["events"][2], headers=auth()).is_success
    denied = authorize()
    assert denied["decision"] == "deny" and "privacy.gdpr.consent" in denied["reasons"]


def test_encrypted_capture_and_task(api, monkeypatch):
    token = store.tenant_db.set(database(api.tenant))
    try:
        runs = read("runs")
        payload = runs[1]["otlp"]
        collector.ingest(payload)
        key = agent_tasks.enqueue("demo", Benchmark(policy=read("benchmark-policy"), runs=runs))
        with store.connection() as db:
            raw = db.execute("SELECT payload FROM tasks WHERE id=?", (key,)).fetchone()["payload"]
            assert "ticket_42" not in raw
            assert all("editor" not in row["attempt"] for row in db.execute("SELECT attempt FROM spans"))
        assert agent_tasks.process_one()
        assert agent_tasks.status(key)["status"] == "completed"
    finally:
        store.tenant_db.reset(token)


def test_cli(data):
    for outcome in [0,3,1]:
        result = CliRunner().invoke(cli, ["privacy","assess","-"], input=json.dumps(data))
        assert result.exit_code == outcome, result.output
        data["evidence"] = {}
        if outcome == 3:
            data["events"][1]["days"] = 300


def test_missing_scope_and_exemptions(data):
    data["policy"]["basis"].pop("dpdp")
    assert evaluate(Case(**data))["technical_gate"] == "inconclusive"
    data["events"][1]["days"] = 500
    data["exemptions"] = {"gdpr.retention": "reviewed"}
    assert evaluate(Case(**data))["technical_gate"] == "failed"


def test_approved_transfer_and_memory(data):
    data["policy"]["recipients"]["support"]["transfers"].pop("gdpr")
    data["events"][1].update(channel="rag", source="unknown")
    result = evaluate(Case(**data))
    assert {r["control"] for r in result["controls"] if r["status"]=="failed"} == {"transfer","lineage"}


def test_outgoing_and_missing_evidence(monkeypatch, data):
    from verifyai.personal import outgoing
    monkeypatch.setenv("VERIFYAI_MODEL_PRIVACY", "block")
    with pytest.raises(ValueError):
        outgoing("send to test@example.invalid")
    monkeypatch.setenv("VERIFYAI_MODEL_PRIVACY", "redact")
    assert outgoing("send to test@example.invalid") == "send to [EMAIL]"
    data["events"][1].pop("text")
    assert evaluate(Case(**data))["technical_gate"] == "inconclusive"


def test_independent_probes_replace_self_reported_success(data):
    from verifyai.privacy import verify_stores
    case = Case(**data)
    assert verify_stores(case, {})["technical_gate"] == "inconclusive"
    def probe(subject, right):
        assert subject == "subject-1"
        return "present" if right == "erase" else "unknown"
    report = verify_stores(case, {"vectors": probe})
    assert report["technical_gate"] == "failed"
    assert evaluate(case)["technical_gate"] == "passed"
