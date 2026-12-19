import json
import unittest
from pathlib import Path

from click.testing import CliRunner
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers.trajectory import router
from verifyai.cli.main import cli

examples = Path(__file__).resolve().parents[1] / "examples"
app = FastAPI()
app.include_router(router, prefix="/api")


class TestTrajectory(unittest.TestCase):
    def setUp(self):
        self.policy = json.loads((examples / "policy.json").read_text())
        self.calls = json.loads((examples / "calls.json").read_text())

    def evaluate(self, status=200):
        response = TestClient(app).post("/api/trajectory/evaluate", json={
            "policy": self.policy, "calls": self.calls})
        self.assertEqual(response.status_code, status)
        return response.json()

    def test_cli(self):
        for calls, code in [(self.calls, 0), (self.calls[::-1], 1), ([], 2)]:
            result = CliRunner().invoke(cli, ["trajectory", "--policy",
                str(examples / "policy.json"), "-"], input=json.dumps(calls))
            self.assertEqual(result.exit_code, code, result.output)

    def test_retry(self):
        self.calls[0]["status"] = "error"
        self.assertEqual(self.evaluate()["remaining_sequence"], ["lookup", "update"])
        self.calls.insert(1, dict(self.calls[0], call_id="3", status="success"))
        self.assertEqual(self.evaluate()["status"], "passed")
        self.policy.update(max_errors=0, max_calls=2)
        self.assertEqual(self.evaluate()["violations"], [
            {"index": 0, "codes": ["error_budget_exceeded"]},
            {"index": 2, "codes": ["call_budget_exceeded"]}])

    def test_extra_attempts(self):
        self.calls.extend([self.calls[1], dict(self.calls[0], tool="other", call_id="3")])
        self.assertEqual(self.evaluate()["violations"], [
            {"index": 2, "codes": ["duplicate_call_id", "tool_budget_exceeded"]},
            {"index": 3, "codes": ["tool_not_allowed"]}])

    def test_arguments(self):
        for args in [{}, {"draft": 1}, {"draft": "private"}]:
            self.calls[1]["arguments"] = args
            report = self.evaluate()
            self.assertEqual(report["violations"][0]["codes"], ["argument_mismatch"])
            self.assertNotIn("private", json.dumps(report))

    def test_invalid_rule(self):
        self.policy["tools"]["update"] = []
        self.evaluate(422)

    def test_invalid_policy(self):
        self.policy["max_call"] = 1
        self.evaluate(422)
