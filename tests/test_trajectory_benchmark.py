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


class BenchmarkTest(unittest.TestCase):
    def setUp(self):
        self.policy = json.loads((examples / "benchmark-policy.json").read_text())
        self.runs = json.loads((examples / "runs.json").read_text())
        self.native, self.otel = self.runs
        self.spans = self.otel["otlp"]["resourceSpans"][0]["scopeSpans"][0]["spans"]

    def report(self, status=200):
        response = TestClient(app).post("/api/trajectory/benchmark", json={
            "policy": self.policy, "runs": self.runs})
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def codes(self):
        return [v["codes"][0] for v in self.report()["runs"][0]["violations"]]

    def test_aggregate(self):
        self.spans.reverse()
        report = self.report()
        self.assertEqual(report["passed"], 2)
        self.assertEqual(report["mean_latency_ms"], 250)
        self.assertEqual(report["p95_latency_ms"], 300)
        self.assertEqual(report["total_cost_microusd"], 3000)

    def test_handoff(self):
        self.native["calls"][1]["arguments"]["target"] = "planner"
        self.assertEqual(self.codes(), ["invalid_handoff", "role_violation"])
        self.native["calls"][1].update(arguments={"target": "editor"}, status="error")
        self.assertIn("role_violation", self.codes())

    def test_state(self):
        self.native["before"] = {}
        self.native["after"]["ticket_42"] = "private"
        self.assertEqual(self.codes(), ["outcome_mismatch"] * 2)
        self.assertNotIn("private", json.dumps(self.report()))

    def test_memory(self):
        memory = self.native["memory"]
        memory["accesses"][0].update(session="second", key="other")
        memory["retained_keys"] = ["ticket"]
        self.assertEqual(self.codes(), ["cross_session_access", "memory_key_forbidden",
                                        "memory_retained"])
        del self.native["memory"]
        self.assertEqual(self.codes(), ["missing_memory_evidence"])

    def test_threshold(self):
        self.native.update(cost_microusd=5001, latency_ms=501)
        self.assertEqual(self.codes(), ["cost_microusd_exceeded", "latency_ms_exceeded"])
        self.assertEqual(self.report()["status"], "failed")
        self.policy["min_pass_rate"] = .5
        self.assertEqual(self.report()["status"], "passed")

    def test_otlp_error(self):
        self.spans[1]["status"] = {"code": 2}
        report = self.report()
        self.assertEqual(report["runs"][1]["errors"], 1)
        self.assertEqual(report["pass_rate"], .5)

    def test_invalid_traces(self):
        self.spans[0]["traceId"] = "2" * 32
        self.report(422)
        self.spans.clear()
        self.report(422)

    def test_cli(self):
        for expected in [0, 1, 2]:
            result = CliRunner().invoke(cli, ["benchmark", "--policy",
                str(examples / "benchmark-policy.json"), "-"], input=json.dumps(self.runs))
            self.assertEqual(result.exit_code, expected, result.output)
            self.native["after"] = {}
            if expected == 1:
                self.native["id"] = self.otel["id"]
