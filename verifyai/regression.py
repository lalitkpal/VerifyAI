"""Compare stable per-run metrics across benchmark reports."""
from hashlib import sha256

from pydantic import BaseModel, confloat, constr


class Baseline(BaseModel):
    policy_id: constr(regex=r"^[a-f0-9]{64}$")
    pass_rate: confloat(ge=0, le=1, allow_inf_nan=False)
    mean_cost_microusd: confloat(ge=0, allow_inf_nan=False)
    p95_latency_ms: confloat(ge=0, allow_inf_nan=False)


def policy_id(policy):
    return sha256(policy.json(sort_keys=True, exclude={"controls"} if policy.controls is None else set()).encode()).hexdigest()


def compare(report, baseline):
    if baseline.policy_id != report["policy_id"]:
        raise ValueError("Baseline and candidate must use the same policy")
    changes = {}
    regressions = []
    for metric in ("pass_rate", "mean_cost_microusd", "p95_latency_ms"):
        previous = getattr(baseline, metric)
        delta = report[metric] - previous
        changes[metric] = {"baseline": previous, "delta": delta}
        if (delta < 0 if metric == "pass_rate" else delta > 0):
            regressions.append(metric)
    return {"changes": changes, "regressions": regressions,
            "status": "failed" if regressions else "passed"}
