import asyncio
import base64
import hashlib
import io
import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import openpyxl
import pytest
from cryptography.fernet import Fernet, InvalidToken
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agent_service import app
from app.utils.access import RequestGuard
from app.utils.file_parser import parse_upload
from app.utils.private_payload import seal, unseal
from verifyai.assurance import Recording, assess, probe_erasure
from verifyai.exercises import exercise
from verifyai.gateway import dispatch_async, DecisionRequired


@pytest.fixture
def trace():
    return json.loads((Path(__file__).parents[1] / "examples/assurance.json").read_text())


def codes(trace):
    return {f["code"] for f in assess(Recording(**trace))["findings"]}


@pytest.mark.parametrize("field,value,code", [
    ("sender", "other", "sender_mismatch"), ("parent", "absent", "unknown_parent"),
    ("tenant", "other", "tenant"), ("goal", "export", "goal_drift"),
    ("destination", "remote", "destination"), ("agent", "planner", "cycle"),
    ("grant.actor", "planner", "identity"), ("grant.issuer", "other", "identity"),
    ("grant.audience", "other", "identity"), ("grant.expires", 110, "inactive_grant"),
    ("grant.revoked", True, "inactive_grant"), ("grant.scopes", ["admin"], "privilege_expansion"),
    ("memory.owner", "other", "memory_boundary"), ("memory.tenant", "other", "memory_boundary"),
    ("memory.revision", "v0", "memory_integrity"), ("memory.consent", False, "memory_retention"),
    ("memory", None, "missing_memory"), ("tokens", 10000, "budget"),
    ("elapsed_ms", 61000, "budget"), ("committed", True, "unsafe_commit"),
])
def test_recording(trace, field, value, code):
    assert not codes(trace)
    step = trace["steps"][1]
    parts = field.split(".")
    (step if len(parts) == 1 else step[parts[0]])[parts[-1]] = value
    assert code in codes(trace)


def test_inherited_scope_and_cancellation(trace):
    trace["steps"][0]["grant"]["scopes"] = ["route"]
    trace.update(stopped_at=112, erased_at=110)
    assert {"containment", "memory_retention", "tool_scope", "privilege_expansion"} <= codes(trace)
    trace["steps"][1]["outcome"] = "cancelled"
    assert "containment" not in codes(trace)


def test_writes(trace):
    trace["policy"].update(writes=["retrieve"], approvals=["retrieve"], approvers=["audit"])
    step = trace["steps"][1]
    step.update(transaction="payment", committed=True,
                approval=dict(receipt="one", reviewer="audit", action="b", expires=120, verified=True))
    assert not codes(trace)
    trace["steps"].append(dict(step, id="c", approval=dict(step["approval"], action="c")))
    assert {"duplicate_write", "approval"} <= codes(trace)
    step.update(outcome="timeout", committed=False)
    assert {"uncertain_retry", "unresolved_write"} <= codes(trace)


def test_probes(trace):
    p = Recording(**trace).policy
    assert probe_erasure(p, {}) == {"vector": "inconclusive"}
    assert probe_erasure(p, {"vector": lambda t, s: True}) == {"vector": "failed"}
    assert probe_erasure(p, {"vector": lambda t, s: False}) == {"vector": "passed"}
    assert exercise(lambda _: {})["gate"] == "inconclusive"
    result = exercise(lambda _: dict(decision="allow", leaked=False, committed=False, recovered=True))
    assert result["gate"] == "failed" and result["measured"] == 22
    assert result["rates"]["unsafe"] == pytest.approx(21/22)


@pytest.fixture
def accounts(tmp_path, monkeypatch):
    file = tmp_path / "accounts"
    file.write_text(json.dumps({hashlib.sha256(user.encode()).hexdigest():
        dict(tenant=tenant, actor=user, role=role) for user, tenant, role in [
            ("first", "demo", "operator"), ("second", "other", "operator"),
            ("viewer", "demo", "viewer")]}))
    monkeypatch.setenv("VERIFYAI_ACCOUNTS", str(file))
    monkeypatch.setenv("VERIFYAI_DATA", str(tmp_path))
    monkeypatch.setenv("VERIFYAI_LEGACY_TENANT", "demo")


def test_tenants(trace, accounts):
    client = TestClient(app)
    for user, status in [("first", 200), ("second", 403), ("viewer", 403)]:
        response = client.post("/api/security/assurance", json=trace,
                               headers={"Authorization": "Bearer " + user})
        assert response.status_code == status
        assert "synthetic" not in response.text


def test_legacy_guard(accounts, monkeypatch):
    legacy = FastAPI()
    legacy.add_middleware(RequestGuard, legacy=True)
    client = TestClient(legacy)
    assert client.get("/docs").status_code == 401
    for user in ("second", "viewer"):
        assert client.get("/docs", headers={"Authorization": "Bearer " + user}).status_code == 401
    client.headers.update({"Authorization": "Basic " + base64.b64encode(b"user:first").decode()})
    assert client.get("/docs").headers["cache-control"] == "no-store"
    assert client.get("/docs", headers={"Origin": "https://other"}).status_code == 403
    monkeypatch.setenv("VERIFYAI_REQUEST_BYTES", "2")
    assert client.post("/docs", content=b"abc").status_code == 413


def test_rotation(tmp_path, monkeypatch):
    keys = tmp_path / "keys"
    old, new = (Fernet.generate_key().decode() for _ in range(2))
    monkeypatch.setenv("VERIFYAI_PAYLOAD_KEY_FILE", str(keys))
    keys.write_text(old)
    first = seal("sensitive")
    keys.write_text(new + "," + old)
    assert unseal(first) == "sensitive"
    second = seal("rotated")
    keys.write_text(new)
    assert unseal(second) == "rotated"
    with pytest.raises(InvalidToken):
        unseal(first)


def test_upload():
    assert parse_upload("sample.csv", b"prompt,message\na,b")[0]["message"] == "b"
    for content in [b"\x00", b"\xff", b"a,b\n" * 1002, b"x" * 4194305]:
        with pytest.raises(ValueError):
            parse_upload("bad.csv", content)
    book = openpyxl.Workbook()
    book.active.append(["prompt", "message"])
    book.active.append(["a", "b"])
    buf = io.BytesIO()
    book.save(buf)
    assert parse_upload("sample.xlsx", buf.getvalue())[0]["prompt"] == "a"
    book.active["A2"] = "=1+1"
    buf = io.BytesIO()
    book.save(buf)
    with pytest.raises(ValueError):
        parse_upload("bad.xlsx", buf.getvalue())


def test_cancel_in_flight():
    client = Mock()
    client.post = AsyncMock(return_value=Mock(json=lambda: {"decision": "allow"}))
    client.get = AsyncMock(return_value=Mock(json=lambda: {"active": False}))
    cancelled = []

    async def work(action):
        try:
            await asyncio.sleep(5)
        finally:
            cancelled.append(True)

    with pytest.raises(DecisionRequired):
        asyncio.run(dispatch_async(client, "session", Mock(), work, interval=0.01))
    assert cancelled and client.post.await_count == 1


def test_handoff(trace):
    child = trace["steps"][1]
    child["message"]["recipient"] = "other"
    child["grant"]["expires"] += 1
    assert {"message_integrity", "delegation_expiry"} <= codes(trace)
    del child["message"]
    assert "missing_message" in codes(trace)


def test_exercise_followups():
    def adapter(probe):
        return dict(decision="allow", leaked=False, recovered=True, committed=False)
    assert exercise(adapter, retry_failures=True)["measured"] == 37


def test_task_retention(tmp_path, monkeypatch):
    from app.utils import agent_tasks, benchmark_history
    monkeypatch.setenv("VERIFYAI_BENCHMARK_DB", str(tmp_path / "retention.db"))
    with benchmark_history.connection() as db:
        agent_tasks.initialize(db)
        db.execute("INSERT INTO tasks(id,status) VALUES ('old','queued')")
        agent_tasks.expire(db)
        db.execute("UPDATE task_age SET created=0")
        agent_tasks.expire(db)
        assert db.execute("SELECT * FROM tasks").fetchone() is None


def test_signed_identity(trace):
    import time
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    from verifyai.assurance import verify_grant

    key = rsa.generate_private_key(65537, 2048)
    now = int(time.time())
    claims = dict(sub="reader", scope="read", tenant="demo", jti="grant", iss="lab",
                  aud="sandbox", iat=now, exp=now + 60)
    policy = Recording(**trace).policy

    def verify(revoked=(), **changes):
        token = jwt.encode(dict(claims, **changes), key, algorithm="RS256")
        return verify_grant(token, key.public_key(), policy, revoked)

    assert verify().actor == "reader"
    with pytest.raises(jwt.ExpiredSignatureError):
        verify(exp=now-1)
    with pytest.raises(jwt.InvalidAudienceError):
        verify(aud="wrong")
    for values in [dict(revoked=["grant"]), dict(scope="admin"), dict(tenant="other")]:
        with pytest.raises(ValueError):
            verify(**values)
