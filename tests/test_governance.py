import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from app.agent_service import app
from app.utils import benchmark_history as history
from app.utils.recovery import backup
from verifyai.cli.main import cli
from verifyai.evidence import verify
from verifyai.governance import Assessment, catalog, evaluate, measure_artifact

sample = Path(__file__).parents[1] / "examples/governance.json"


@pytest.fixture
def case():
    return Assessment.parse_raw(sample.read_text())


def test_frameworks(case):
    report = evaluate(case)
    assert report["gate"] == "manual_review"
    assert {"dora", "rbi", "gdpr"} <= set(report["suggestions"])
    case.frameworks = list(catalog())
    assert evaluate(case)["gate"] == "insufficient_evidence"
    case.evidence["logging"].status = "failed"
    assert evaluate(case)["gate"] == "failed"


@pytest.mark.parametrize("status", ["partial", "failed", "manual_review", "not_applicable",
                                    "insufficient_evidence"])
def test_mapping(case, status):
    case.frameworks = ["cert_in"]
    case.evidence["incident_response"] = case.evidence["logging"]
    case.evidence["logging"].status = status
    assert evaluate(case)["controls"][0]["status"] == status


@pytest.mark.parametrize("field,value", [("version", "2"), ("origin", "other"),
    ("digest", "0"*64), ("license", "restricted"), ("vulnerabilities", ["CVE-1234"])])
def test_inventory(case, field, value):
    setattr(case.observed["model"], field, value)
    assert evaluate(case)["gate"] == "failed"


def test_missing_and_unknown(case):
    case.observed["model"].vulnerabilities = None
    assert evaluate(case)["gate"] == "insufficient_evidence"
    case.observed["extra"] = case.observed.pop("model")
    assert all(r["status"] == "failed" for r in evaluate(case)["inventory"])
    assert measure_artifact(sample) == hashlib.sha256(sample.read_bytes()).hexdigest()


def test_fairness(case):
    case.min_pairs = 20
    assert evaluate(case)["gate"] == "insufficient_evidence"
    case.decisions[0].accepted = False
    assert evaluate(case)["decisions"]["changed"] == 1
    case.decisions[0].facts = "different"
    assert evaluate(case)["decisions"]["incomplete"] == 1
    case.decisions[0].appeal = False
    case.decisions[1].reasons = []
    assert len(evaluate(case)["decisions"]["findings"]) == 2


def test_gap(case):
    case.decisions[0].correct = False
    assert evaluate(case)["gate"] == "failed"
    case.max_gap_percent = 100
    assert evaluate(case)["decisions"]["status"] == "passed"


def test_custom_pack_and_signature(tmp_path):
    data = json.loads(sample.read_text())
    data["frameworks"] = ["local"]
    source = tmp_path/"input"
    source.write_text(json.dumps(data))
    pack = tmp_path/"pack"
    pack.write_text('framework: local\nversion: "1"\nkind: policy\ncontrols:\n'
                    '  - {id: release, tests: [inventory, decisions], manual: false}')
    key = tmp_path/"key"
    key.write_text("k"*32)
    runner = CliRunner()
    args = ["governance", str(source), "--key-file", str(key)]
    result = runner.invoke(cli, args + ["--pack", str(pack)])
    assert result.exit_code == 0, result.output
    source.write_text(result.output)
    assert runner.invoke(cli, args + ["--verify"]).exit_code == 0
    source.write_text(result.output.replace("passed", "failed"))
    assert runner.invoke(cli, args + ["--verify"]).exit_code == 1
    assert runner.invoke(cli, ["governance", str(sample)]).exit_code == 3


def test_backup_migration(tmp_path, monkeypatch):
    source, target = tmp_path/"source", tmp_path/"copy"
    monkeypatch.setenv("VERIFYAI_BENCHMARK_DB", str(source))
    with history.connection() as db:
        history.audit(db, "test", "record")
    backup(source, target)
    with pytest.raises(FileExistsError):
        backup(source, target)
    with sqlite3.connect(target) as restored:
        assert restored.execute("SELECT COUNT(*) FROM audit").fetchone()[0] == 1
        assert restored.execute("SELECT version FROM schema_versions").fetchone()[0] == 1
    with sqlite3.connect(source) as db:
        db.execute("INSERT INTO schema_versions VALUES (2)")
    with pytest.raises(RuntimeError):
        with history.connection():
            pass


def test_api(tmp_path, monkeypatch):
    accounts = tmp_path / "accounts"
    accounts.write_text(json.dumps({hashlib.sha256(role.encode()).hexdigest():
        dict(role=role, actor=role, tenant="demo") for role in ("operator", "viewer", "auditor")}))
    monkeypatch.setenv("VERIFYAI_ACCOUNTS", str(accounts))
    monkeypatch.setenv("VERIFYAI_DATA", str(tmp_path))
    monkeypatch.setenv("VERIFYAI_EVIDENCE_KEY", "k"*32)
    client = TestClient(app)
    path = "/api/governance/assess"
    assert client.get("/governance").status_code == 200
    for role in ("operator", "auditor", "viewer"):
        response = client.post(path, json=json.loads(sample.read_text()),
                               headers={"Authorization": "Bearer "+role})
        if role == "viewer":
            assert response.status_code == 403
        else:
            assert verify(response.json(), "k"*32)
            assert response.json()["report"]["tenant"] == "demo"
    monkeypatch.setenv("VERIFYAI_RPM", "1")
    assert client.get("/governance").status_code == 429
