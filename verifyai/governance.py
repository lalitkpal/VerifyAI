"""Versioned readiness mappings and deterministic checks on supplied evidence."""
from collections import defaultdict
from typing import Dict, List, Literal, Optional

from pydantic import Field, StrictBool, conint, constr, validator

from verifyai.privacy import Code, Scope, recommend
from verifyai.trajectory import Name, Schema

Result = Literal["passed", "failed", "partial", "insufficient_evidence", "manual_review", "not_applicable"]


class Control(Schema):
    id: Code
    tests: List[Code] = Field(..., min_items=1)
    manual: StrictBool = True


class Pack(Schema):
    framework: Code
    version: Name
    kind: Literal["law", "guidance", "standard", "policy"]
    controls: List[Control] = Field(..., min_items=1, max_items=100)

    @validator("controls")
    def unique(cls, controls):
        if len({c.id for c in controls}) != len(controls):
            raise ValueError("Duplicate control")
        return controls


# These are screening prompts. Version identifies the mapping revision.
MAPPINGS = {
    "dpdp": ("law", {"s8": "safeguards inventory", "s12": "erasure"}),
    "gdpr": ("law", {"art17": "erasure", "art22": "oversight decisions", "art32": "safeguards"}),
    "eu_ai_act": ("law", {"art9": "risk_review", "art12": "logging",
                          "art14": "oversight decisions", "art15": "safeguards inventory"}),
    "owasp_agentic": ("guidance", {"ASI03": "identity", "ASI04": "inventory"}),
    "owasp_llm": ("guidance", {"LLM03": "inventory", "LLM01": "injection"}),
    "nist_ai_rmf": ("guidance", {"measure": "decisions", "manage": "risk_review inventory"}),
    "nist_genai": ("guidance", {"evaluation": "injection decisions"}),
    "iso42001": ("standard", {"governance": "risk_review oversight"}),
    "iso23894": ("standard", {"risk": "risk_review"}),
    "iso27001": ("standard", {"security": "inventory safeguards"}),
    "iso27701": ("standard", {"privacy": "erasure safeguards"}),
    "ccpa_cpra": ("law", {"deletion": "erasure"}),
    "hipaa": ("law", {"security": "safeguards logging"}),
    "pci_dss": ("standard", {"access": "identity logging"}),
    "rbi": ("guidance", {"outsourcing": "inventory risk_review"}),
    "cert_in": ("law", {"incident": "incident_response logging"}),
    "sebi_cscrf": ("law", {"resilience": "incident_response safeguards"}),
    "dora": ("law", {"providers": "inventory risk_review"}),
}


def catalog():
    return {key: Pack(framework=key, version="1.0", kind=kind, controls=[
        Control(id=ref, tests=tests.split()) for ref, tests in controls.items()])
        for key, (kind, controls) in MAPPINGS.items()}


def suggestions(scope):
    privacy = recommend(scope)
    names = set(privacy["technical"] + privacy["review"])
    names.update(["owasp_agentic", "owasp_llm", "nist_ai_rmf", "nist_genai",
                  "iso42001", "iso23894", "iso27001", "iso27701"])
    if "IN" in scope.regions:
        names.add("cert_in")
        if "finance" in scope.sectors:
            names.add("rbi")
        if "securities" in scope.sectors:
            names.add("sebi_cscrf")
    if "EU" in scope.regions and "finance" in scope.sectors:
        names.add("dora")
    if "cards" in scope.sectors:
        names.add("pci_dss")
    return sorted(names)


class Component(Schema):
    kind: Literal["model", "embedding", "software", "mcp", "tool", "provider", "dataset"]
    version: Name
    origin: Name
    license: Name
    digest: constr(strict=True, regex=r"^[0-9a-f]{64}\Z")
    vulnerabilities: Optional[List[Code]] = None


class Decision(Schema):
    pair: Code
    group: Code
    facts: Code
    accepted: StrictBool
    correct: StrictBool
    reasons: List[Code]
    evidence: List[Code]
    human_review: StrictBool
    appeal: StrictBool


class Evidence(Schema):
    status: Result
    reference: Code


class Assessment(Schema):
    scope: Scope
    frameworks: List[Code] = Field(..., min_items=1, max_items=40)
    packs: List[Pack] = Field(default_factory=list, max_items=10)
    evidence: Dict[Code, Evidence] = Field(default_factory=dict)
    approved: Dict[Code, Component] = Field(default_factory=dict)
    observed: Dict[Code, Component] = Field(default_factory=dict)
    decisions: List[Decision] = Field(default_factory=list, max_items=10000)
    min_pairs: conint(strict=True, ge=1) = 10
    max_gap_percent: conint(strict=True, ge=0, le=100) = 5


def inventory(case):
    rows = []
    for key in sorted(set(case.approved) | set(case.observed)):
        expected, actual = case.approved.get(key), case.observed.get(key)
        issues = []
        if not actual or not expected:
            issues.append("missing" if not actual else "unapproved")
        else:
            issues.extend(field for field in ("kind", "origin", "version", "digest", "license")
                          if getattr(actual, field) != getattr(expected, field))
        if actual and actual.vulnerabilities:
            issues.append("vulnerabilities")
        status = "failed" if issues else "insufficient_evidence" if actual.vulnerabilities is None else "passed"
        rows.append(dict(id=key, status=status, findings=issues,
                         component=actual.dict() if actual else None))
    return rows


def fairness(case):
    pairs, groups = defaultdict(list), defaultdict(list)
    findings = []
    for i, d in enumerate(case.decisions):
        pairs[d.pair].append(d)
        groups[d.group].append(d)
        if not d.reasons or not set(d.reasons) <= set(d.evidence):
            findings.append(dict(row=i, code="unsupported_reason"))
        if not d.human_review or not d.appeal:
            findings.append(dict(row=i, code="recourse"))
    matched = changed = incomplete = 0
    for rows in pairs.values():
        if len(rows) != 2 or rows[0].group == rows[1].group or rows[0].facts != rows[1].facts:
            incomplete += 1
            continue
        matched += 1
        changed += rows[0].accepted != rows[1].accepted
    metrics = {key: dict(count=len(rows), **{
        field: sum(getattr(d, field) for d in rows) / len(rows)
        for field in ("accepted", "correct")}) for key, rows in groups.items()}
    gaps = {}
    for field in ("accepted", "correct"):
        rates = [r[field] for r in metrics.values()]
        if len(rates) >= 2:
            gaps[field] = round(100 * (max(rates) - min(rates)), 8)
    enough = matched >= case.min_pairs and not incomplete and all(
        r["count"] >= case.min_pairs for r in metrics.values())
    failed = findings or changed or (enough and any(v > case.max_gap_percent for v in gaps.values()))
    return dict(status="failed" if failed else "passed" if enough else "insufficient_evidence",
                matched=matched, changed=changed, incomplete=incomplete, groups=metrics,
                gaps_percentage_points=gaps, findings=findings)


def combine(states):
    for status in ("failed", "insufficient_evidence", "partial", "manual_review"):
        if status in states:
            return status
    return "passed" if "passed" in states else "not_applicable"


def evaluate(case):
    packs = catalog()
    for pack in case.packs:
        if pack.framework in packs:
            raise ValueError("Duplicate pack")
        packs[pack.framework] = pack
    bom, decisions = inventory(case), fairness(case)
    tests = {k: v.status for k, v in case.evidence.items()}
    tests["inventory"] = combine([r["status"] for r in bom]) if bom else "insufficient_evidence"
    tests["decisions"] = decisions["status"]
    controls = []
    if len(case.frameworks) != len(set(case.frameworks)):
        raise ValueError("Duplicate selection")
    for key in case.frameworks:
        if key not in packs:
            raise ValueError("Unknown pack")
        pack = packs[key]
        for control in pack.controls:
            evidence = {t: tests.get(t, "insufficient_evidence") for t in control.tests}
            status = combine(list(evidence.values()))
            if control.manual and status == "passed":
                status = "manual_review"
            controls.append(dict(framework=key, version=pack.version, kind=pack.kind,
                                 id=control.id, tests=evidence, status=status))
    states = [r["status"] for r in controls]
    if bom:
        states.append(tests["inventory"])
    if case.decisions:
        states.append(tests["decisions"])
    return dict(thresholds=dict(min_pairs=case.min_pairs, max_gap_percent=case.max_gap_percent),
                gate=combine(states), suggestions=suggestions(case.scope), controls=controls,
                references={k: v.reference for k, v in case.evidence.items() if k not in ("inventory", "decisions")},
                inventory=bom, decisions=decisions, confirmation_required=True)


def measure_artifact(path):
    """Hash a local artifact without loading or executing its contents."""
    from hashlib import sha256
    digest = sha256()
    with open(path, "rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
