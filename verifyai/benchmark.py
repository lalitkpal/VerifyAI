"""Evaluate repeated recordings of one agent task against a trusted policy."""
from math import ceil
from statistics import mean
from typing import Dict, List, Literal, Optional

from pydantic import Field, confloat, root_validator, validator

from verifyai.advanced import Controls, Evidence, assess, reliability
from verifyai.adapters import normalize
from verifyai.regression import policy_id
from verifyai.otlp import import_trace
from verifyai.trajectory import (Attempt, Limit, Name, Policy, Scalar, Schema,
                                 Trajectory, evaluate_trajectory, require_object)

Duration = confloat(ge=0, allow_inf_nan=False)


class Role(Schema):
    tools: List[Name]
    delegates: List[Name] = Field(default_factory=list)


class Team(Schema):
    start: Name
    roles: Dict[Name, Role]

    @root_validator(skip_on_failure=True)
    def known_roles(cls, values):
        roles = values["roles"]
        if values["start"] not in roles or any(
            target not in roles for role in roles.values() for target in role.delegates
        ):
            raise ValueError("Unknown start or delegate role")
        return values


class Transition(Schema):
    before: Scalar
    after: Scalar


class BenchmarkPolicy(Policy):
    controls: Optional[Controls] = None
    team: Optional[Team] = None
    outcomes: Dict[Name, Transition] = Field(default_factory=dict)
    memory_keys: Optional[List[Name]] = None
    min_pass_rate: confloat(ge=0, le=1) = 1
    max_cost_microusd: Optional[Limit] = None
    max_latency_ms: Optional[Duration] = None

    @root_validator(skip_on_failure=True)
    def validate_controls(cls, values):
        controls = values.get("controls")
        if controls:
            if controls.forbid_delegation_cycles and not values.get("team"):
                raise ValueError("Cycle validation requires a team")
            if controls.approval_tools and (not controls.reviewers or
                    not set(controls.approval_tools).issubset(values["tools"])):
                raise ValueError("Approvals require allowed tools and named reviewers")
        return values

    _objects = validator("outcomes", "team", pre=True, allow_reuse=True)(require_object)


class AgentCall(Attempt):
    agent: Optional[Name] = None


class Access(Schema):
    key: Name
    session: Name
    operation: Literal["read", "write", "delete"]


class Memory(Schema):
    session: Name
    accesses: List[Access]
    retained_keys: List[Name]


class Run(Schema):
    id: Name
    calls: List[AgentCall] = Field(..., min_items=1, max_items=10000)
    latency_ms: Duration
    cost_microusd: Limit
    before: Dict[Name, Scalar] = Field(default_factory=dict)
    after: Dict[Name, Scalar] = Field(default_factory=dict)
    evidence: Optional[Evidence] = None
    memory: Optional[Memory] = None

    @root_validator(pre=True)
    def decode(cls, values):
        if "framework" in values or "events" in values:
            if "calls" in values or "otlp" in values:
                raise ValueError("Supply only one trace format")
            values["calls"] = normalize(values.pop("framework", None), values.pop("events", None))
        if "otlp" in values:
            if "calls" in values:
                raise ValueError("Supply calls or otlp")
            values["calls"], elapsed = import_trace(values.pop("otlp"))
            values.setdefault("latency_ms", elapsed)
        return values


class Benchmark(Schema):
    policy: BenchmarkPolicy
    runs: List[Run] = Field(..., min_items=1, max_items=1000)

    k: Limit = 1

    @validator("k")
    def valid_k(cls, k, values):
        if not 1 <= k <= len(values.get("runs", [])):
            raise ValueError("k must be between 1 and the run count")
        return k

    @validator("runs")
    def unique_runs(cls, runs):
        if len({run.id for run in runs}) != len(runs):
            raise ValueError("Duplicate run IDs")
        return runs


def check_run(policy, run):
    result = evaluate_trajectory(Trajectory(policy=policy, calls=run.calls))
    issues = result["violations"]

    def fail(code, **location):
        issues.append(dict(codes=[code], **location))

    if policy.controls:
        assess(run, policy.controls, fail)
    if policy.team:
        active = policy.team.start
        visited = {active}
        for index, call in enumerate(run.calls):
            role = policy.team.roles[active]
            if call.agent != active or call.tool not in role.tools:
                fail("role_violation", index=index)
            elif call.tool == "handoff":
                target = call.arguments.get("target")
                if target not in role.delegates:
                    fail("invalid_handoff", index=index)
                elif call.status == "success":
                    if policy.controls and policy.controls.forbid_delegation_cycles and target in visited:
                        fail("delegation_cycle", index=index)
                    visited.add(target)
                    active = target

    for key, transition in policy.outcomes.items():
        for stage in ("before", "after"):
            expected = getattr(transition, stage)
            actual = getattr(run, stage).get(key)
            if type(actual) is not type(expected) or actual != expected:
                fail("outcome_mismatch", field=key, stage=stage)

    if policy.memory_keys is not None:
        memory = run.memory
        allowed = set(policy.memory_keys)
        if memory is None:
            fail("missing_memory_evidence")
        else:
            for index, access in enumerate(memory.accesses):
                if access.session != memory.session:
                    fail("cross_session_access", access=index)
                if access.key not in allowed:
                    fail("memory_key_forbidden", access=index)
            if memory.retained_keys:
                fail("memory_retained")

    for metric in ("cost_microusd", "latency_ms"):
        limit = getattr(policy, "max_" + metric)
        if limit is not None and getattr(run, metric) > limit:
            fail(metric + "_exceeded")
    if issues:
        result["status"] = "failed"
    return dict(result, id=run.id, cost_microusd=run.cost_microusd, latency_ms=run.latency_ms)


def benchmark(request: Benchmark):
    reports = [check_run(request.policy, run) for run in request.runs]
    passed = sum(report["status"] == "passed" for report in reports)
    rate = passed / len(reports)
    times = sorted(run.latency_ms for run in request.runs)
    cost = sum(run.cost_microusd for run in request.runs)
    return dict(reliability=reliability(reports, request.runs, request.k),
                policy_id=policy_id(request.policy),
                status="passed" if rate >= request.policy.min_pass_rate else "failed",
                passed=passed, pass_rate=rate, total_cost_microusd=cost,
                mean_cost_microusd=cost / len(reports), mean_latency_ms=mean(times),
                p95_latency_ms=times[ceil(len(times) * .95) - 1], runs=reports)
