"""Compare aggregate observations without retaining tool arguments."""
from collections import Counter
from datetime import date
from typing import List, Literal, Optional

from pydantic import Field, conint, constr

from verifyai.privacy import Code
from verifyai.trajectory import Schema


Identifier = constr(strict=True, regex=r"^[0-9a-f]{32}\Z")


class Agent(Schema):
    suite: Code
    owner: Code
    model: Code
    frameworks: List[Code] = Field(..., min_items=1)
    baseline: Identifier
    max_drop_points: conint(strict=True, ge=0, le=100) = 0
    max_growth_percent: conint(strict=True, ge=0, le=10000) = 20
    stale_hours: conint(strict=True, ge=1, le=8760) = 24


class Item(Schema):
    suite: Code
    kind: Literal["risk", "exception", "corrective_action", "impact", "dpia", "evidence"]
    owner: Code
    severity: Literal["low", "medium", "high", "critical"]
    reference: Code
    due: date
    parent: Optional[Identifier] = None


class Review(Schema):
    decision: Literal["accepted", "rejected", "closed"]
    reference: Code


def metrics(summary, runs):
    tools = Counter(call["tool"] for run in runs for call in run["trace"])
    return dict(policy=summary["policy_id"], success=summary["pass_rate"],
                cost=summary["mean_cost_microusd"], latency=summary["p95_latency_ms"],
                tools={key: count / len(runs) for key, count in tools.items()},
                violations=sum(len(run.get("violations", [])) for run in runs) / len(runs),
                status=summary["status"], samples=len(runs))


def drift(agent, baseline, current):
    findings = []
    if baseline["policy"] != current["policy"]:
        findings.append("policy_changed")
    if current["status"] != "passed":
        findings.append("benchmark_failed")
    if round(100 * (baseline["success"] - current["success"]), 8) > agent.max_drop_points:
        findings.append("success_drop")
    for metric in ("cost", "latency", "violations"):
        if current[metric] * 100 > baseline[metric] * (100 + agent.max_growth_percent):
            findings.append(metric + "_growth")
    for tool, rate in current["tools"].items():
        if tool not in baseline["tools"]:
            findings.append("new_tool")
        elif rate * 100 > baseline["tools"][tool] * (100 + agent.max_growth_percent):
            findings.append("tool_growth")
    return sorted(set(findings))
