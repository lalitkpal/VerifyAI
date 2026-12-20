"""Statistics and optional evidence for recorded, long-running workflows."""
from collections import Counter
from math import comb, sqrt
from statistics import NormalDist
from typing import List, Literal

from pydantic import Field, conint

from verifyai.trajectory import Limit, Name, Schema


class Controls(Schema):
    approval_tools: List[Name] = Field(default_factory=list)
    reviewers: List[Name] = Field(default_factory=list)
    max_checkpoint_gap_ms: conint(strict=True, gt=0) = None
    require_completion: bool = False
    forbid_delegation_cycles: bool = False
    consensus_topics: List[Name] = Field(default_factory=list)


class Decision(Schema):
    agent: Name
    topic: Name
    choice: Name


class Approval(Schema):
    call_id: Name
    reviewer: Name
    decision: Literal["approved", "denied"]
    before_index: Limit


class Evidence(Schema):
    decisions: List[Decision] = Field(default_factory=list)
    approvals: List[Approval] = Field(default_factory=list)
    checkpoints_ms: List[Limit] = Field(default_factory=list)
    state: Literal["completed", "running", "blocked", "cancelled"] = None


def assess(run, controls, fail):
    evidence = run.evidence or Evidence()
    for topic in controls.consensus_topics:
        votes = [vote for vote in evidence.decisions if vote.topic == topic]
        if len({v.agent for v in votes}) < 2:
            fail("insufficient_decisions", field=topic)
        if len({v.choice for v in votes}) > 1:
            fail("conflicting_decisions", field=topic)
    decisions = {}
    for approval in evidence.approvals:
        if approval.call_id in decisions:
            fail("ambiguous_approval")
        decisions[approval.call_id] = approval
    for i, call in enumerate(run.calls):
        if call.tool in controls.approval_tools:
            decision = decisions.get(call.call_id)
            if not decision or decision.decision != "approved" or decision.before_index > i:
                fail("approval_missing_or_late", index=i)
            elif decision.reviewer not in controls.reviewers or decision.reviewer == call.agent:
                fail("unauthorized_reviewer", index=i)
    if controls.require_completion and evidence.state != "completed":
        fail("workflow_incomplete")
    if controls.max_checkpoint_gap_ms:
        times = [0, *evidence.checkpoints_ms, run.latency_ms]
        for start, end in zip(times, times[1:]):
            if end < start:
                fail("invalid_checkpoint_order")
                break
            if end - start > controls.max_checkpoint_gap_ms:
                fail("checkpoint_gap")
                break


def reliability(runs, recordings, k):
    n = len(runs)
    successes = sum(r["status"] == "passed" for r in runs)
    p = successes / n
    z = NormalDist().inv_cdf(.975)
    center = p + z*z/(2*n)
    radius = z * sqrt(p*(1-p)/n + z*z/(4*n*n))
    scale = 1 + z*z/n
    # Unbiased estimates over k distinct draws from the recorded sample.
    total = comb(n, k)
    signatures = Counter(tuple((c.agent, c.tool, c.status) for c in r.calls)
                         for r in recordings)
    return dict(k=k, samples=n, modal_trace_fraction=max(signatures.values())/n, pass_at_k=(total-comb(n-successes, k))/total,
                pass_all_k=comb(successes, k)/total,
                wilson_95=[max(0, (center-radius)/scale), min(1, (center+radius)/scale)])
