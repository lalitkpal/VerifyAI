"""Deterministic checks on recorded tool attempts, in execution order."""
from collections import Counter
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, StrictBool, StrictInt, StrictStr, conint, constr, validator

Name = constr(strict=True, min_length=1, max_length=256, regex=r"^\S+\Z")
Limit = conint(strict=True, ge=0)
Scalar = Union[StrictBool, StrictInt, StrictStr]


def require_object(value):
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


class Schema(BaseModel):
    class Config:
        extra = "forbid"


class ToolRule(Schema):
    max_calls: Optional[Limit] = None
    required_arguments: Dict[Name, Scalar] = Field(default_factory=dict)


    _arguments_object = validator("required_arguments", pre=True, allow_reuse=True)(require_object)


class Policy(Schema):
    tools: Dict[Name, ToolRule]
    required_sequence: List[Name] = Field(default_factory=list)
    max_calls: Limit
    max_errors: Limit = 0

    @validator("tools", pre=True)
    def tool_objects(cls, value):
        for rule in require_object(value).values():
            require_object(rule)
        return value

    @validator("required_sequence")
    def allowed_steps(cls, steps, values):
        if any(step not in values.get("tools", {}) for step in steps):
            raise ValueError("Required steps must be allowed tools")
        return steps


class Attempt(Schema):
    call_id: Name
    tool: Name
    arguments: dict
    status: Literal["success", "error"]

    _arguments_object = validator("arguments", pre=True, allow_reuse=True)(require_object)


class Trajectory(Schema):
    policy: Policy
    calls: List[Attempt] = Field(..., min_items=1, max_items=10000)


def evaluate_trajectory(trace: Trajectory) -> dict:
    policy = trace.policy
    counts = Counter()
    seen = set()
    matched = errors = 0
    violations = []
    sequence = policy.required_sequence
    for index, call in enumerate(trace.calls):
        issues = []
        if call.call_id in seen:
            issues.append("duplicate_call_id")
        seen.add(call.call_id)
        counts[call.tool] += 1
        if index == policy.max_calls:
            issues.append("call_budget_exceeded")
        if call.status == "error":
            errors += 1
            if errors > policy.max_errors:
                issues.append("error_budget_exceeded")

        rule = policy.tools.get(call.tool)
        if rule is None:
            issues.append("tool_not_allowed")
        else:
            if rule.max_calls is not None and counts[call.tool] > rule.max_calls:
                issues.append("tool_budget_exceeded")
            for key, expected in rule.required_arguments.items():
                actual = call.arguments.get(key)
                if type(actual) is not type(expected) or actual != expected:
                    issues.append("argument_mismatch")
                    break

        if (not issues and call.status == "success" and matched < len(sequence)
                and call.tool == sequence[matched]):
            matched += 1
        if issues:
            violations.append({"index": index, "codes": issues})

    remaining = sequence[matched:]
    return {
        "status": "failed" if violations or remaining else "passed",
        "calls": len(trace.calls),
        "errors": errors,
        "violations": violations,
        "remaining_sequence": remaining,
    }
