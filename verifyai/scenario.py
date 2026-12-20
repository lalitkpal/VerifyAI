"""In-memory scripted tools for agent tests, with no outbound I/O."""
from typing import Dict, List, Literal, Optional
from pydantic import Field

from verifyai.benchmark import AgentCall, Benchmark, BenchmarkPolicy, Evidence, Run, benchmark
from verifyai.trajectory import Limit, Name, Scalar, Schema


class Stub(Schema):
    arguments: dict
    response: dict = Field(default_factory=dict)
    status: Literal["success", "error"] = "success"
    changes: Dict[Name, Scalar] = Field(default_factory=dict)
    cost_microusd: Limit = 0
    latency_ms: Limit = 0


class Step(Schema):
    tool: Name
    arguments: dict
    agent: Optional[Name] = None


class Scenario(Schema):
    policy: BenchmarkPolicy
    initial: Dict[Name, Scalar] = Field(default_factory=dict)
    mocks: Dict[Name, List[Stub]]
    steps: List[Step] = Field(..., min_items=1, max_items=10000)
    evidence: Optional[Evidence] = None


class MockTools:
    """Each call consumes the next stub for its tool. Unexpected requests fail."""
    def __init__(self, mocks, initial):
        self.remaining = {key: iter(stubs) for key, stubs in mocks.items()}
        self.state = dict(initial)
        self.calls = []
        self.cost = self.elapsed = 0

    def invoke(self, tool, arguments, agent=None):
        import json
        stub = next(self.remaining.get(tool, iter(())), None)
        if stub is None or json.dumps(arguments, sort_keys=True) != json.dumps(stub.arguments, sort_keys=True):
            raise ValueError(f"Unexpected invocation at step {len(self.calls)}")
        self.calls.append(AgentCall(call_id=str(len(self.calls)), tool=tool, agent=agent,
                                    arguments=arguments, status=stub.status))
        self.cost += stub.cost_microusd
        self.elapsed += stub.latency_ms
        if stub.status == "success":
            self.state.update(stub.changes)
        return {"status": stub.status, "response": stub.response.copy()}


def simulate(scenario: Scenario):
    tools = MockTools(scenario.mocks, scenario.initial)
    for step in scenario.steps:
        tools.invoke(**step.dict())
    if any(next(queue, None) is not None for queue in tools.remaining.values()):
        raise ValueError("Unused mock invocations")
    run = Run(id="simulation", calls=tools.calls, before=scenario.initial, after=tools.state,
              cost_microusd=tools.cost, latency_ms=tools.elapsed, evidence=scenario.evidence)
    return benchmark(Benchmark(policy=scenario.policy, runs=[run]))
