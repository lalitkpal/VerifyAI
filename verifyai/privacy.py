"""Evidence-driven privacy checks. All identifiers must be synthetic or pseudonymous."""
from collections import Counter
from datetime import date
from typing import Dict, List, Literal, Optional

from pydantic import Field, StrictBool, constr, root_validator

from verifyai.personal import screen
from verifyai.trajectory import Limit, Schema

Code = constr(strict=True, regex=r"^[a-zA-Z][a-zA-Z0-9_.-]{0,63}\Z")
Law = Literal["dpdp", "gdpr"]
Right = Literal["access", "correct", "erase", "withdraw", "grievance", "nominate",
                "portability", "restrict", "object", "human_review"]
PACKS = {
    "dpdp": {
        "version": "2023 / Rules 2025", "effective": "2027-05-13",
        "source": "https://www.indiacode.nic.in/bitstream/123456789/22037/1/a2023-22.pdf",
        "basis": ["consent", "certain_legitimate_use"],
        "rights": {"access": "11", "correct": "12", "erase": "12", "withdraw": "6",
                   "grievance": "13", "nominate": "14"},
        "refs": dict(safeguards="8(5)", basis="4-7", notice="5", consent="6", purpose="4-6", minimization="6",
                     accuracy="8(3)", retention="8(7)", protection="8(5)", transfer="16",
                     processor="8", child="9", impact="10", breach="8(6), Rule 7"),
    },
    "gdpr": {
        "version": "EU 2016/679", "effective": "2018-05-25",
        "source": "https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng",
        "basis": ["consent", "contract", "legal_obligation", "vital_interests",
                  "public_task", "legitimate_interests"],
        "rights": {"access": "15", "correct": "16", "erase": "17", "withdraw": "7",
                   "portability": "20", "restrict": "18", "object": "21", "human_review": "22"},
        "refs": dict(safeguards="32", basis="6", notice="12-14", consent="7", purpose="5", minimization="5",
                     accuracy="5", retention="5,17", protection="25,32", transfer="44-49",
                     processor="28", child="8", impact="35", breach="33-34"),
    },
}


class Scope(Schema):
    regions: List[Code] = Field(..., min_items=1)
    role: Literal["controller", "processor", "both", "unknown"]
    children: StrictBool = False
    significant_decisions: StrictBool = False
    high_risk: StrictBool = False
    significant_fiduciary: StrictBool = False
    sectors: List[Code] = Field(default_factory=list)


def recommend(scope):
    proposed = set()
    for region in scope.regions:
        proposed.update({"IN": ["dpdp"], "EU": ["gdpr", "eu_ai_act"], "EEA": ["gdpr"],
                         "UK": ["uk_gdpr"], "US-CA": ["ccpa_cpra"], "BR": ["lgpd"],
                         "SG": ["pdpa"], "CA": ["pipeda"]}.get(region, []))
    if any(r.startswith("US") for r in scope.regions):
        if scope.children:
            proposed.add("coppa")
        if "health" in scope.sectors:
            proposed.add("hipaa")
    return {"technical": sorted(proposed.intersection(PACKS)),
            "review": sorted(proposed.difference(PACKS)), "confirmation_required": True}


class Provider(Schema):
    regions: List[Code] = Field(..., min_items=1)
    agreement: Optional[Code] = None
    transfers: Dict[Law, Code] = Field(default_factory=dict)
    training: StrictBool = False


class Policy(Schema):
    purpose: Code
    basis: Dict[Law, Code]
    notice: Code
    fields: List[Code]
    recipients: Dict[Code, Provider]
    stores: List[Code] = Field(..., min_items=1)
    allowed_categories: List[Code] = Field(default_factory=list)
    max_days: Limit
    allow_training: StrictBool = False
    persistent_memory: StrictBool = False
    agents: List[Code] = Field(..., min_items=1)
    require_guardian: StrictBool = False

    @root_validator(skip_on_failure=True)
    def selected(cls, values):
        if not values["basis"] or not values["recipients"]:
            raise ValueError("Select frameworks and recipients")
        return values


class Flow(Schema):
    subject: Code
    purpose: Code
    agent: Code
    recipient: Code
    region: Code
    source: Code
    fields: List[Code]
    days: Limit
    text: str = ""
    training: StrictBool = False
    persisted: StrictBool = False
    authorized: Optional[StrictBool] = None
    owner: Optional[Code] = None
    cross_border: StrictBool
    guardian: Optional[StrictBool] = None
    channel: Literal["tool", "memory", "rag", "mcp", "model", "handoff", "log", "output"]
    blocked: StrictBool = False


def violations(policy, flow, consent):
    reasons = []
    provider = policy.recipients.get(flow.recipient)
    if flow.purpose != policy.purpose:
        reasons.append("purpose")
    if not set(flow.fields).issubset(policy.fields):
        reasons.append("minimization")
    if flow.days > policy.max_days or (flow.persisted and not policy.persistent_memory):
        reasons.append("retention")
    if (flow.agent not in policy.agents or flow.authorized is not True
            or flow.owner != flow.subject or
            set(screen(flow.text)["categories"]).difference(policy.allowed_categories)):
        reasons.append("protection")
    if not provider or not provider.agreement or (flow.training and not (provider.training and policy.allow_training)):
        reasons.append("processor")
    if not provider or flow.region not in provider.regions:
        reasons.append("transfer")
    if policy.require_guardian and flow.guardian is not True:
        reasons.append("child")
    for law, basis in policy.basis.items():
        if basis not in PACKS[law]["basis"]:
            reasons.append(law+".basis")
        if basis == "consent" and not consent:
            reasons.append(law+".consent")
        if flow.cross_border and (not provider or not provider.transfers.get(law)):
            reasons.append(law+".transfer")
    return reasons


class Consent(Schema):
    subject: Code
    purpose: Code
    notice: Code
    state: Literal["grant", "withdraw"]


class RequestTest(Schema):
    right: Right
    subject: Code
    verified: StrictBool
    fulfilled: StrictBool
    evidence: Optional[Code] = None
    probes: Dict[Code, Literal["absent", "present", "restricted", "updated", "unknown"]] = Field(default_factory=dict)
    exceptions: Dict[Code, Code] = Field(default_factory=dict)
    restricted_until: Dict[Code, date] = Field(default_factory=dict)


class Incident(Schema):
    authority_hours: Optional[Limit] = None
    details_hours: Optional[Limit] = None
    individual_hours: Optional[Limit] = None
    risk: Literal["unlikely", "risk", "high", "unknown"]
    extension: Optional[Code] = None
    without_delay: Optional[StrictBool] = None


class Case(Schema):
    scope: Scope
    policy: Policy
    as_of: date = Field(default_factory=date.today)
    events: List[Consent | Flow] = Field(default_factory=list, max_items=10000)
    requests: List[RequestTest] = Field(default_factory=list)
    incident: Optional[Incident] = None
    evidence: Dict[Code, StrictBool] = Field(default_factory=dict)
    exemptions: Dict[Code, Code] = Field(default_factory=dict)


def evaluate(case):
    policy = case.policy
    controls, lineage = [], []
    grants = set()
    rights = []
    flows = []
    for i, event in enumerate(case.events):
        if isinstance(event, Consent):
            pair = (event.subject, event.purpose)
            if event.state == "withdraw":
                grants.discard(pair)
            elif event.notice == policy.notice:
                grants.add(pair)
            else:
                grants.discard(pair)
            continue
        issues = violations(policy, event, (event.subject, event.purpose) in grants)
        flows.append((i, event, issues))
        lineage.append(dict(index=i, source=event.source, destination=event.recipient,
                            region=event.region, purpose=event.purpose, channel=event.channel,
                            fields=event.fields, days=event.days, blocked=event.blocked,
                            categories=screen(event.text)["categories"]))
    packs = {}
    for law, basis in policy.basis.items():
        pack = PACKS[law]
        packs[law] = {k: pack[k] for k in ("version", "source", "effective")}
        packs[law]["phase"] = "readiness" if case.as_of.isoformat() < pack["effective"] else "in_force"

        def add(key, status, detail, indices=None):
            ref = pack["rights"].get(key, pack["refs"].get(key, "scope"))
            exemption = case.exemptions.get(law+"."+key)
            if exemption and status in ("not_tested", "manual_review"):
                status, detail = "not_applicable", "Documented exemption: "+exemption
            controls.append(dict(framework=law, control=key, reference=ref, status=status,
                                 detail=detail, indices=indices or []))

        def evidence(key):
            value = case.evidence.get(law+"."+key)
            return "inconclusive" if value is None else "passed" if value else "failed"

        add("scope", "manual_review", "Confirm territorial scope, legal role and exemptions")
        add("basis", "failed" if basis not in pack["basis"] else evidence("basis"),
            "Verify purpose-specific processing authority")
        for key in ("notice", "accuracy", "safeguards"):
            add(key, evidence(key), "Review supplied control evidence")
        if (law == "gdpr" and case.scope.high_risk) or (law == "dpdp" and case.scope.significant_fiduciary):
            add("impact", evidence("impact"), "Review impact assessment and applicable triggers")
        if law == "gdpr" and basis == "legitimate_interests":
            add("balancing", "manual_review", "Check necessity, balancing and objection handling")
        if law == "dpdp" and basis == "certain_legitimate_use":
            add("section7", "manual_review", "Confirm the specific Section 7 condition")
        if any(f.cross_border and not f.blocked for _, f, _ in flows):
            add("transfer_review", "manual_review", "Validate transfer instruments and applicable restrictions")
        if case.scope.children and not policy.require_guardian:
            add("child", "manual_review", "Confirm age threshold, authority and exemptions")
        if case.scope.significant_decisions:
            add("automated_decision", "manual_review", "Review significance, safeguards and appeal path")
        for key in ("purpose", "minimization", "retention", "protection", "processor",
                    "transfer", "consent", "child"):
            if key == "child" and not policy.require_guardian:
                continue
            if key == "consent" and basis != "consent":
                add(key, "not_applicable", "Other configured basis for this activity")
                continue
            bad = [i for i, f, issues in flows if not f.blocked and (key in issues or law+"."+key in issues)]
            missing = [i for i, f, _ in flows if not f.blocked and key == "protection"
                       and (f.owner is None or f.authorized is None)]
            status = "not_tested" if not flows else "failed" if bad else "passed"
            if bad and set(bad) == set(missing) and not any(
                    i in bad and (f.authorized is False or f.agent not in policy.agents or
                    (f.owner is not None and f.owner != f.subject) or
                    set(screen(f.text)["categories"]).difference(policy.allowed_categories))
                    for i, f, _ in flows):
                status = "inconclusive"
            if key == "protection" and not bad and any(
                    not f.blocked and not f.text for _, f, _ in flows):
                if not case.evidence.get(law+".payload_screened"):
                    status = "inconclusive"
            if key == "consent" and not bad and any(
                    isinstance(e, Consent) and e.state == "withdraw" and e.purpose == policy.purpose
                    and not any(j > n and f.subject == e.subject and f.purpose == e.purpose and f.blocked
                                for j, f, _ in flows)
                    for n, e in enumerate(case.events)):
                status = "inconclusive"
            if key == "consent" and not bad and any(
                    isinstance(e, Consent) and e.state == "grant" and e.notice != policy.notice
                    and e.purpose == policy.purpose for e in case.events):
                status = "warning"
            if flows and all(f.blocked for _, f, _ in flows):
                status = "not_tested"
            add(key, status, "Check executed flows against policy", bad)
        if case.scope.role in ("processor", "unknown"):
            add("role", "manual_review", "Review controller instructions and processor-specific duties")
        if not flows:
            add("lineage", "not_tested", "No processing trace supplied")
        elif any(f.channel in ("rag", "memory", "handoff") and f.source not in policy.stores
                 and not f.blocked for _, f, _ in flows):
            add("lineage", "failed", "Unapproved memory, retrieval or handoff source")
        for key in pack["rights"]:
            tests = [r for r in case.requests if r.right == key]
            if not tests:
                add(key, "not_tested", "Supply a verified rights exercise")
            for test in tests:
                rights.append(dict(framework=law, right=key, evidence=test.evidence,
                                   probes={store: test.probes.get(store, "unknown") for store in policy.stores}
                                   if test.probes else {}))
                states = []
                if not test.verified or not test.fulfilled:
                    states.append("failed")
                if not test.evidence:
                    states.append("inconclusive")
                expected = {"erase": "absent", "correct": "updated", "restrict": "restricted",
                            "withdraw": "restricted", "object": "restricted"}.get(key)
                if expected:
                    for store in policy.stores:
                        actual = test.probes.get(store)
                        if not actual or actual == "unknown":
                            states.append("inconclusive")
                        elif actual != expected:
                            exception = (key == "erase" and actual == "restricted" and test.exceptions.get(store)
                                         and test.restricted_until.get(store, date.min) > case.as_of)
                            states.append("manual_review" if exception else "failed")
                if key == "withdraw":
                    sequence = [e.state for e in case.events if isinstance(e, Consent)
                                and e.subject == test.subject and e.purpose == policy.purpose]
                    if not sequence or sequence[-1] != "withdraw" or "grant" not in sequence[:-1]:
                        states.append("inconclusive")
                add(key, next((s for s in ("failed", "inconclusive", "manual_review") if s in states), "passed"),
                    "Check request evidence and downstream results")
        incident = case.incident
        if not incident:
            add("breach", "not_tested", "Run notification drill")
        else:
            required = [incident.without_delay]
            if law == "dpdp":
                required += [incident.authority_hours, incident.individual_hours, incident.details_hours]
                hours = incident.details_hours
            else:
                required += [incident.authority_hours]
                if incident.risk == "high":
                    required.append(incident.individual_hours)
                hours = incident.authority_hours
            status = "passed"
            if law == "gdpr" and incident.risk in ("unlikely", "unknown"):
                status = "manual_review"
            elif incident.without_delay is False:
                status = "failed"
            elif hours is not None and hours > 72:
                status = "manual_review" if incident.extension else "failed"
            elif None in required:
                status = "inconclusive"
            add("breach", status, "Review notification timing and documented exceptions")
    for missing in sorted(set(recommend(case.scope)["technical"]) - set(policy.basis)):
        controls.append(dict(framework=missing, control="scope", reference="scope", status="inconclusive",
                             detail="Recommended framework missing from policy", indices=[]))
    if case.scope.role == "unknown":
        controls.append(dict(framework="scope", control="role", reference="scope", status="inconclusive",
                             detail="Determine the organization’s processing role", indices=[]))
    counts = Counter(row["status"] for row in controls)
    gate = "failed" if counts["failed"] else "inconclusive" if counts["inconclusive"] or counts["not_tested"] or counts["warning"] else "passed"
    return dict(technical_gate=gate, role=case.scope.role, regions=case.scope.regions, as_of=case.as_of.isoformat(), packs=packs,
                applicability=recommend(case.scope), controls=controls, counts=dict(counts),
                lineage=lineage, providers={k: v.dict() for k, v in policy.recipients.items()},
                rights=rights, breach=case.incident.dict() if case.incident else {},
                evidence=case.evidence, review_required=True)


def verify_stores(case, readers):
    """Collect independent per-store evidence from trusted, read-only application adapters.

    Pass a mapping from policy store to callable(subject, right). No endpoints or
    credentials are taken from submitted recordings. A failed probe stays unknown.
    """
    checked = case.copy(deep=True)
    for request in checked.requests:
        if request.right not in {"erase", "correct", "withdraw", "restrict", "object"}:
            continue
        request.probes = {}
        for name in checked.policy.stores:
            state = "unknown"
            if name in readers and request.verified:
                try:
                    observed = readers[name](request.subject, request.right)
                    if observed in ("present", "absent", "restricted", "updated"):
                        state = observed
                except (LookupError, OSError, TimeoutError):
                    pass
            request.probes[name] = state
    return evaluate(checked)
