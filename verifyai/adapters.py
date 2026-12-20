"""Normalize exported tool events. Neither imports nor invokes agent SDKs."""
import json
from typing import Literal

Framework = Literal["langgraph", "crewai", "autogen", "openai"]


def normalize(framework: Framework, events: list):
    calls = []
    pending = {}

    def begin(key, tool, args, actor):
        if isinstance(args, str):
            args = json.loads(args)
        if not key or key in pending:
            raise ValueError("Duplicate or missing tool identifier")
        pending[key] = dict(call_id=key, agent=actor, tool=tool, arguments=args)
        calls.append(pending[key])

    def finish(key, failed):
        pending.pop(key)["status"] = "error" if failed else "success"

    try:
        for event in events:
            actor = event.get("agent")
            kind = event.get("event", event.get("type"))
            if framework == "openai":
                data = event["span_data"]
                if data["type"] == "function":
                    begin(event["id"], data["name"], data["input"], actor)
                    finish(event["id"], bool(event.get("error")))
            elif framework == "langgraph":
                if kind == "on_tool_start":
                    begin(event["run_id"], event["name"], event["data"]["input"],
                          actor or (event.get("metadata") or {}).get("langgraph_node"))
                elif kind in ("on_tool_end", "on_tool_error"):
                    output = event.get("data", {}).get("output")
                    finish(event["run_id"], kind == "on_tool_error" or
                           isinstance(output, dict) and output.get("status") == "error")
            elif framework == "crewai":
                if kind in ("tool_usage_finished", "tool_usage_error"):
                    begin(event.get("tool_call_id") or event["id"], event["tool_name"],
                          event["tool_args"], event.get("agent_role") or actor)
                    finish(calls[-1]["call_id"], kind == "tool_usage_error" or bool(event.get("error")))
            elif framework == "autogen":
                if kind == "ToolCallRequestEvent":
                    for item in event["content"]:
                        begin(item["id"], item["name"], item["arguments"], event["source"])
                elif kind == "ToolCallExecutionEvent":
                    for item in event["content"]:
                        finish(item["call_id"], item.get("is_error", False))
        if pending or not calls:
            raise ValueError
    except (KeyError, ValueError, AttributeError, TypeError):
        raise ValueError("Expected complete tool events for the selected framework") from None
    return calls


class Recorder:
    """One recorder per run. Accept SDK objects or their serialized events."""
    def __init__(self, framework: Framework):
        self.framework = framework
        self.events = []

    def record(self, event, *, agent=None):
        if self.framework == "openai" and hasattr(event, "export"):
            event = event.export()
        elif hasattr(event, "model_dump"):
            event = event.model_dump(mode="json")
        event = dict(event)
        if agent:
            event["agent"] = agent
        if self.framework == "langgraph" and event.get("event") == "on_tool_end":
            output = event.get("data", {}).get("output")
            if hasattr(output, "status"):
                event["data"] = {"output": {"status": output.status}}
        self.events.append(event)

    def calls(self):
        return normalize(self.framework, self.events)
