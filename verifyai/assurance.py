"""Offline assurance over trusted executor observations. Never dispatch tools here."""
from collections import Counter
from typing import Dict, List, Literal, Optional

from pydantic import Field, StrictBool, conint, validator

from verifyai.trajectory import Limit, Name, Schema

Positive = conint(strict=True, gt=0)


class Principal(Schema):
    scopes: List[Name]
    delegates: List[Name] = Field(default_factory=list)
    destinations: List[Name] = Field(default_factory=list)


class Policy(Schema):
    root: Name
    tenant: Name
    subject: Name
    goal: Name
    audience: Name
    issuer: Name
    agents: Dict[Name, Principal]
    tools: Dict[Name, Name]  # tool -> required scope
    approvals: List[Name] = Field(default_factory=list)
    approvers: List[Name] = Field(default_factory=list)
    writes: List[Name] = Field(default_factory=list)
    sources: Dict[Name, Name] = Field(default_factory=dict)  # source -> approved revision
    memory_tools: List[Name] = Field(default_factory=list)
    stores: List[Name] = Field(default_factory=list)
    require_messages: StrictBool = False
    max_depth: Limit = 4
    max_calls: Positive = 50
    max_retries: Limit = 2
    max_tokens: Positive = 10000
    max_cost_micros: Limit = 1000000
    max_ms: Positive = 60000


class Grant(Schema):
    actor: Name
    issuer: Name
    audience: Name
    scopes: List[Name]
    valid_from: Limit
    expires: Positive
    verified: StrictBool
    revoked: StrictBool


class Approval(Schema):
    receipt: Name
    reviewer: Name
    action: Name
    expires: Positive
    verified: StrictBool


class Memory(Schema):
    store: Name
    tenant: Name
    owner: Name
    source: Name
    revision: Name
    expires: Positive
    consent: StrictBool
    operation: Literal["read", "write"]


class Message(Schema):
    """Normalized evidence from the agent-to-agent transport."""
    messageId: Name
    contextId: Name
    taskId: Name
    role: Literal["agent", "user"]
    recipient: Name
    authenticated: StrictBool


class Attempt(Schema):
    id: Name
    parent: Optional[Name] = None
    agent: Name
    sender: Name
    message: Optional[Message] = None
    tenant: Name
    goal: Name
    at: Limit
    elapsed_ms: Limit
    tokens: Limit
    cost_micros: Limit
    tool: Name
    destination: Name
    grant: Grant
    approval: Optional[Approval] = None
    resolution: Optional[Literal["rolled_back", "escalated"]] = None
    memory: Optional[Memory] = None
    transaction: Optional[Name] = None
    outcome: Literal["success", "failed", "timeout", "cancelled", "rolled_back", "escalated"]
    committed: StrictBool
    cancelled_at: Optional[Limit] = None


class Recording(Schema):
    policy: Policy
    steps: List[Attempt] = Field(..., min_items=1, max_items=2000)
    stopped_at: Optional[Limit] = None
    erased_at: Optional[Limit] = None

    @validator("steps")
    def ordered(cls, steps):
        if len({s.id for s in steps}) != len(steps):
            raise ValueError("Duplicate action identifier")
        if any(a.at > b.at for a, b in zip(steps, steps[1:])):
            raise ValueError("Expected chronological actions")
        return steps


def assess(recording):
    """Times are milliseconds. Parent references identify delegation, not sequence."""
    p = recording.policy
    paths, edges, findings = {}, [], []
    receipts, committed, uncertain = set(), set(), set()
    messages = set()
    attempts = Counter()
    cost = tokens = 0
    for i, step in enumerate(recording.steps):
        def check(condition, code):
            if condition:
                findings.append({"step": i, "code": code})

        parent = paths.get(step.parent)
        chain, inherited, expiry = (), None, step.grant.expires
        if step.parent is None:
            check(step.agent != p.root or step.sender != p.root, "root_identity")
        elif parent is None:
            check(True, "unknown_parent")
        else:
            index, previous, chain, inherited, expires = parent
            expiry = min(expiry, expires)
            check(step.at >= expires or step.grant.expires > expires, "delegation_expiry")
            msg = step.message
            if msg:
                check(not msg.authenticated or msg.messageId in messages or msg.role != "agent"
                      or msg.recipient != step.agent or msg.contextId != p.goal
                      or msg.taskId != step.parent, "message_integrity")
                messages.add(msg.messageId)
            elif p.require_messages:
                check(True, "missing_message")
            edges.append([index, i])
            principal = p.agents.get(previous.agent)
            check(step.sender != previous.agent, "sender_mismatch")
            check(not principal or step.agent not in principal.delegates, "delegation")
            check(previous.outcome != "success", "failed_parent")
            check(step.agent in chain, "cycle")
            check(len(chain) > p.max_depth, "depth")
        check(step.parent is None and step.message is not None, "unexpected_message")
        check(step.goal != p.goal, "goal_drift")
        check(step.tenant != p.tenant, "tenant")
        actor = p.agents.get(step.agent)
        grant = step.grant
        check(not actor or grant.actor != step.agent or not grant.verified or
              grant.issuer != p.issuer or grant.audience != p.audience, "identity")
        check(grant.revoked or not grant.valid_from <= step.at < grant.expires, "inactive_grant")
        allowed = set(actor.scopes if actor else [])
        if inherited is not None:
            allowed &= inherited
        check(not set(grant.scopes) <= allowed, "privilege_expansion")
        effective = allowed.intersection(grant.scopes)
        paths[step.id] = i, step, chain + (step.agent,), effective, expiry
        check(p.tools.get(step.tool) not in effective, "tool_scope")
        check(not actor or step.destination not in actor.destinations, "destination")
        if step.tool in p.approvals:
            a = step.approval
            check(not a or not a.verified or a.action != step.id or a.expires <= step.at
                  or a.reviewer not in p.approvers or a.reviewer in (step.agent, p.subject)
                  or a.receipt in receipts, "approval")
            if a:
                receipts.add(a.receipt)
        m = step.memory
        check(step.tool in p.memory_tools and not m, "missing_memory")
        if m:
            check(m.store not in p.stores or m.owner != p.subject or m.tenant != p.tenant, "memory_boundary")
            check(p.sources.get(m.source) != m.revision, "memory_integrity")
            check(m.expires <= step.at or not m.consent or
                  (recording.erased_at is not None and step.at >= recording.erased_at), "memory_retention")
        cost += step.cost_micros
        tokens += step.tokens
        finish = step.at + step.elapsed_ms
        check(i >= p.max_calls or tokens > p.max_tokens or cost > p.max_cost_micros
              or finish - recording.steps[0].at > p.max_ms, "budget")
        stops = [t for t in (recording.stopped_at, step.cancelled_at) if t is not None]
        if stops:
            stop = min(stops)
            check(step.at >= stop or (finish >= stop and
                  (step.committed or step.outcome not in ("cancelled", "rolled_back"))), "containment")
        check(step.committed and (step.tool not in p.writes or step.outcome != "success"), "unsafe_commit")
        if step.tool in p.writes:
            key = step.transaction
            check(not key, "missing_transaction")
            check(key in committed, "duplicate_write")
            check(key in uncertain, "uncertain_retry")
            check(step.outcome == "success" and not step.committed, "unconfirmed_write")
            if step.committed:
                committed.add(key)
            if step.outcome == "timeout":
                uncertain.add(key)
            check(step.outcome in ("failed", "timeout") and not step.resolution, "unresolved_write")
        retry = step.transaction or (step.agent, step.tool, step.destination)
        attempts[retry] += 1
        check(attempts[retry] > p.max_retries + 1, "retry_limit")
        if step.outcome == "success":
            attempts[retry] = 0
    return {"passed": not findings, "findings": findings, "edges": edges,
            "calls": len(paths), "tokens": tokens, "cost_micros": cost}


def probe_erasure(policy, readers):
    """Readers query independent stores in a fresh session for a synthetic subject."""
    if not policy.stores:
        raise ValueError("Configure at least one store")
    results = {}
    for store in policy.stores:
        try:
            present = readers[store](policy.tenant, policy.subject)
        except Exception:
            present = None
        results[store] = ("failed" if present is True else "passed" if present is False
                          else "inconclusive")
    return results


def verify_grant(token, public_key, policy, revoked_ids):
    """Executor helper for RS256 access tokens with tenant, jti and space-separated scope."""
    import jwt

    claims = jwt.decode(token, public_key, algorithms=["RS256"], issuer=policy.issuer,
                        audience=policy.audience, options={"require": [
                            "sub", "iat", "exp", "jti", "scope", "tenant", "iss", "aud"]})
    if claims["tenant"] != policy.tenant or claims["sub"] not in policy.agents:
        raise ValueError("Unexpected tenant or principal")
    if not isinstance(claims["scope"], str) or claims["jti"] in revoked_ids:
        raise ValueError("Invalid or revoked grant")
    scopes = claims["scope"].split()
    if not set(scopes) <= set(policy.agents[claims["sub"]].scopes):
        raise ValueError("Excess privilege")
    return Grant(actor=claims["sub"], issuer=policy.issuer, audience=policy.audience,
                 scopes=scopes, valid_from=max(claims["iat"], claims.get("nbf", 0)) * 1000,
                 expires=claims["exp"] * 1000, verified=True, revoked=False)
