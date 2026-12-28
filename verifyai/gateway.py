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
    response = client.post(path, params={"approval": approval}, json=proposal.dict())
    response.raise_for_status()
    decision = response.json()
    if decision.get("decision") != "allow":
        raise DecisionRequired(decision)
    return executor(proposal)
