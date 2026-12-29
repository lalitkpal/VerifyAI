"""Executor-side integration. Keep credentials and trusted metadata outside agent prompts."""
from urllib.parse import quote

from verifyai.security import Action, Descriptor


def inventory(snapshot, metadata):
    """Combine MCP tools/list with trusted per-tool transport and identity facts."""
    result = snapshot.get("result", snapshot)
    if result.get("nextCursor"):
        raise ValueError("Combine all pages before comparing inventory")
    tools = {}
    for item in result["tools"]:
        name = item["name"]
        if name in tools:
            raise ValueError("Duplicate tool name")
        tools[name] = Descriptor(**metadata[name], inputSchema=item["inputSchema"],
                                 description=item.get("description", "")).dict()
    return tools


class DecisionRequired(PermissionError):
    def __init__(self, decision):
        self.decision = decision
        super().__init__("Tool dispatch withheld")


def dispatch(client, session, action: Action, executor, approval=""):
    """client is a pre-authenticated httpx.Client. Never retry a side effect here."""
    proposal = action.copy(deep=True)
    path = "/api/security/sessions/" + quote(session, safe="") + "/authorize"
    response = client.post(path, headers={"X-VerifyAI-Approval": approval}, json=proposal.dict())
    response.raise_for_status()
    decision = response.json()
    if decision.get("decision") != "allow":
        raise DecisionRequired(decision)
    return executor(proposal)


async def dispatch_async(client, session, action, executor, approval="", *, interval=0.5):
    """Authorize once, then cancel cooperative work on stop, expiry or lost contact."""
    import asyncio

    if interval <= 0:
        raise ValueError("A positive polling interval is required")
    proposal = action.copy(deep=True)
    path = "/api/security/sessions/" + quote(session, safe="")
    response = await client.post(path + "/authorize", headers={"X-VerifyAI-Approval": approval},
                                 json=proposal.dict())
    response.raise_for_status()
    decision = response.json()
    if decision.get("decision") != "allow":
        raise DecisionRequired(decision)
    task = asyncio.create_task(executor(proposal))
    try:
        while True:
            done, _ = await asyncio.wait([task], timeout=interval)
            if done:
                return task.result()
            response = await client.get(path + "/active")
            response.raise_for_status()
            if response.json().get("active") is not True:
                raise DecisionRequired({"decision": "deny", "reasons": ["inactive_session"]})
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
