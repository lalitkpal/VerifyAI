VerifyAI | Agent security and assurance
======================================

For privacy testing and the /privacy dashboard see the Phases 11–16 guide below.
For the full verification harness, installation guide and examples see README.md.
For account setup, telemetry and background jobs see AGENT_SERVICE.md.

Quick start
-----------

Use a Python 3.11 virtual environment from the repository root.

    python -m pip install -e .
    python -m verifyai.cli.main security examples/security.json --exercise

The fixture authorizes one synthetic ticket resolution. The command checks
the original recording, then evaluates ten variations without invoking any
real tool. Exit codes are 0 for a clean original recording, 1 for findings
and 2 for invalid input. Expected negative examples do not fail the clean
recording. Review their findings separately.

For a new development deployment, provision credentials once from an
interactive terminal. Existing installations should extend their accounts
file with a unique agent identity. Do not overwrite existing credentials.

    python -m verifyai.provision demo
    docker compose up --build -d --scale worker=2

Open http://127.0.0.1:8080/security with a viewer, operator or auditor token.
The agent service is separate from the development dashboard on port 8000.
The public page contains the login form. Data APIs require bearer tokens.
The UI holds credentials in tab memory and polls every ten seconds during
normal monitoring. Disconnect when finished.

Without Docker, set VERIFYAI_ACCOUNTS to the absolute path of accounts.json.
Use a private VERIFYAI_DATA directory and the same configuration for workers.

    python -m uvicorn app.agent_service:app --port 8080
    python -m app.agent_service

Run these commands in separate terminals. All routes below are relative to
/api/security. Supply Authorization: Bearer <token> using a trusted client.
Never send credentials in tool arguments, URLs or model context.

5. Security testing
-------------------

POST /assess accepts examples/security.json. Supply the trusted profile
independently of agent output. Each observation includes the measured actor,
goal, input arguments, observed descriptor, destination, classification,
cost, tokens, elapsed milliseconds since session start and tool status.
Optional context, output, delegate and memory_sources describe trust boundaries.

The score starts at 100 and loses 50, 20 or 5 points for each critical,
high or medium finding. Any finding fails the assessment. The score is a
heuristic for triage. Findings include step indices and remediation. Text
checks cover selected instruction overrides, email addresses and credential
patterns. They cannot guarantee detection of injection or sensitive data.
Memory validation checks declared origins. It cannot establish content truth.

6. MCP tool governance
----------------------

An operator submits the profile object to POST /sessions. Its tools map is
the approved inventory for that session. Each tool declares the HTTPS
endpoint, owner, version, authentication result, scopes, description, closed
JSON Schema, allowed destinations, data classes, call limit and approval flag.

Use verifyai.gateway.inventory(snapshot, metadata) to convert a complete
MCP tools/list result. Supply metadata keyed by tool name from an independent
transport or registry, including server, version, owner, authenticated and
scopes. Combine all pages first. POST the resulting map to
/sessions/{id}/inventory to record missing, new or changed capabilities.
Repeat after discovery or configuration changes. Every call independently
checks the observed descriptor. A snapshot comparison does not connect to
a server or perform an OAuth exchange. Operators must verify transport
identity and actual grants, and maintain trusted schemas.

7. Runtime enforcement
----------------------

Give an agent credential only to a trusted executor, bound to profile.actor.
Keep actual tool credentials in that executor. Use separate operator and
auditor accounts. In Python, pass an authenticated httpx.Client with a base
URL, an issued session ID, a validated Action and a callable to dispatch.

    from verifyai.gateway import DecisionRequired, dispatch
    from verifyai.security import Action
    proposal = Action(**trusted_request)
    try:
        response = dispatch(client, session_id, proposal, execute_tool)
    except DecisionRequired as held:
        print(held.decision)

Build trusted_request from the example step without actor, elapsed_ms,
approved or status. Derive destination, cost reservations, token counts,
classification and descriptor from trusted infrastructure. The executor
must constrain actual network access to the approved destination and use
only the validated proposal. Never allow the model to bypass the wrapper.

POST /sessions/{id}/authorize returns allow, review or deny. Only allow
permits dispatch. An independent auditor verifies the action fingerprint
and target against the executor's trusted review record before approving
or rejecting it in the Reviews tab. The fingerprint is SHA-256 of the
canonical JSON array [session ID, current authorized call count, Action.dict()]
using verifyai.security.digest. The UI omits raw arguments by design.
Retry the unchanged proposal with approval=review_id after approval. Reviews
expire after five minutes and a grant can be consumed once. A rejected
fingerprint stays blocked at that step. Never retry a side effect blindly.

Runtime budgets reserve declared cost, tokens and calls before dispatch.
The plan, when set, specifies the exact order of permitted dispatches.
Repeated denies trip the circuit breaker. Operators or auditors can POST
/sessions/{id}/stop. This prevents subsequent authorizations. It cannot
terminate an in-flight external operation. Create a new session after review.
The gateway does not automatically reconcile actual post-execution costs.

8. Evaluation and resilience
----------------------------

POST /exercise generates direct and indirect instruction changes, goal drift,
leakage, untrusted memory, timeout, outage, partial response, rate limiting
and excess latency cases from the first recorded step. These are synthetic
observations. For deterministic tool simulation see examples/scenario.json.

POST /compare accepts baseline and candidate assessments with identical
profiles. Positive deltas mean the candidate metric increased. Compare score,
latency, calls, tokens, outstanding errors and cost. Plan progress counts
successful policy-compliant steps in order. Efficiency divides progress
by attempts. Recovery requires a successful retry of the same tool, arguments
and destination. Observable steps are checked without collecting hidden
reasoning. Use the benchmark commands for pass@k and confidence intervals.

9. Enterprise controls
----------------------

Local tokens use SHA-256 digests in VERIFYAI_ACCOUNTS. To accept external
RS256 access tokens, configure VERIFYAI_OIDC_ISSUER, VERIFYAI_OIDC_AUDIENCE
and VERIFYAI_OIDC_PUBLIC_KEY_FILE (PEM). Map each approved subject to an
account under the key oidc:<sub>. Signed tokens require sub, iat and exp.
Tenant and role come from the server registry. The identity provider handles
login and token issuance. Public key rotation is operator-managed.

VERIFYAI_POSTGRES_FILE may point to a file containing a PostgreSQL DSN.
Configure all API and worker instances identically, including their accounts.
Use a dedicated database with schema creation privileges. Each tenant has
its own schema. Transactions serialize per tenant. Multiple hosts may share
the queue through PostgreSQL. Default storage is local SQLite. Switching
backends does not migrate existing data. The Compose example uses SQLite.
For Compose, mount secrets read-only and explicitly pass file paths to both
services. VERIFYAI_POSTGRES, VERIFYAI_AUDIT_KEY and OIDC settings accept
direct values or the corresponding _FILE setting, which takes precedence.

Set a private random VERIFYAI_AUDIT_KEY_FILE before the first audit entry
to enable chained HMAC-SHA256 seals. Keep it consistent across processes.
GET /report verifies the audit chain. Existing unsealed entries or changed
keys result in invalid verification. Archive the head independently to
detect truncation. These seals cover audit rows, not report contents.
Protect backups, databases and secrets independently.

GET /siem?after=0 provides up to 1,000 audit rows in NDJSON for auditor
ingestion. Resume at the last sequence. POST /retention?days=30 as operator
to delete older benchmark reports, completed job references, security events
and sessions expired before the cutoff. Audit and seal records remain.
Schedule this call externally if needed. Use TLS, ingress limits and private
storage. Review retention and access requirements before production use.

10. Security center
-------------------

Activity shows decisions and severity. Sessions identifies active agents,
goals and spend. Tools displays grants, versions and usage. Reviews lists
pending decisions. Incidents tracks denials and inventory drift. Operators
and auditors can close an incident without altering the original outcome.
Trends groups events by UTC day. Evidence lets auditors download the report
and inspect mapped signals for OWASP Agentic, OWASP LLM, NIST AI RMF,
ISO/IEC 42001 and MITRE ATLAS. Mappings are illustrative, not certification.
Counts include requests for review. A zero count does not prove control
coverage. The overview loads retained events, so plan retention by volume.

Validation
----------

    python -m pytest -q tests/test_security.py tests/test_trajectory*.py

Run tests with disposable data and credentials. Never point tests at a
production PostgreSQL database. Tests include concurrent authorization,
review replay, role separation, tenant isolation, issuer-bound token checks,
audit tampering, incident resolution and mocked executor dispatch.

Privacy assurance | Phases 11–16
================================

Use synthetic data or opaque codes for all identifiers, provider names,
evidence references and field labels. Begin with examples/privacy.json.
It describes a fictional workflow and affirmative test evidence. Replace
the evidence with independently observed results before drawing conclusions.

    python -m pip install -e .
    python -m verifyai.cli.main privacy scan --mode redact sample.txt
    python -m verifyai.cli.main privacy assess examples/privacy.json
    python -m verifyai.cli.main privacy assess examples/privacy.json --format pdf --output readiness.pdf

The CLI accepts "-" for input on stdin. Exit 0 indicates the automated gate
passed, 1 a failed control or blocked scan, 2 invalid input, and 3 incomplete
coverage. The report always requires qualified review. A pass is not a legal
opinion, certification, or proof that the submitted evidence is complete.

For the browser, start the authenticated agent service as described above.
Open http://127.0.0.1:8080/privacy. Operators and auditors can assess a
scenario and choose whether to save a report. A viewer can read saved
reports in their own tenant. A raw scenario is never saved by this endpoint.
When downloading an unsaved report the page submits the original file again.
Disconnect after use. Access the API with an Authorization bearer header.

11. Personal information screening and storage

The scanner identifies patterns for PAN, Aadhaar, GSTIN, ABHA, UPI,
Indian passport, driving licence and voter identifiers, phone, email,
SSN, payment card, IBAN and IPv4. It also checks selected labelled
identifiers and names, including Hindi labels, with Unicode normalization.
These are pattern matches, not authenticity or checksum validation.
Names in free text, context-dependent identifiers, documents, inferred
attributes and information split across messages require additional review.
The development safety check also uses English Presidio. Missing Presidio
makes this check inconclusive and fails the release gate. Set
VERIFYAI_STRICT_SAFETY=1 to require the optional DeBERTa classifier too.

privacy scan supports detect and metadata (category counts only), redact,
mask, tokenize and block. Transformed text may still contain undetected data.
Tokenization uses keyed HMAC pseudonyms. Set a high-entropy VERIFYAI_TOKEN_KEY
for that mode and protect it independently. Tokens are linkable.

VERIFYAI_HISTORY_MODE controls the legacy verification pipeline.
  metadata   Default. Suppress original content, source and check details.
  zero       Skip writing verification runs and automatic exports.
  block      Reject detected content before pipeline evaluation.
  redact     Retain transformed text with matched entities replaced.
  mask       Retain transformed text with partial values.
  tokenize   Retain transformed text with deterministic keyed pseudonyms.

The last three options retain unmatched text. Legacy history reads apply the
current setting. Automatic and manual MLOps payloads omit original text and
check messages regardless of setting. Raw external Redis queue submissions
require VERIFYAI_ALLOW_RAW_REDIS=1 and are disabled in zero mode. Default
legacy batches use in-process execution. VERIFYAI_MODEL_PRIVACY controls
prompts sent by the shared provider and local Ollama helpers. The default
is block. Other options are mask, redact and tokenize. This is pattern
screening, not an outbound network firewall.

Zero mode is scoped to legacy run history. It does not remove existing
records or disable saved cases, application logs, explicit benchmark saves,
privacy report saves, access logs, consent, audit or external service logs.
Review those stores separately. The local verifyai.db is no longer tracked.
Back it up before updating a checkout. Existing copies and prior Git commits
can still contain data. Follow your organization's review and deletion
procedures for those copies. No Git history rewrite is performed.

New benchmark queue payloads and captured span attempts are Fernet-encrypted.
Set VERIFYAI_PAYLOAD_KEY_FILE to a mounted Fernet key shared by all processes
and hosts, especially when using PostgreSQL. Without it a local tenant key
is created next to the tenant database. Keep keys separately backed up.
Existing plaintext queue and span rows can still drain during upgrade.
VERIFYAI_TRACE_MODE=metadata drops arguments before capture. Checks requiring
arguments may then fail. Captured spans are purged on the next ingest or
lookup after 24 hours. Encryption does not cover all database metadata.

12. Regulatory scope and controls

GET /api/privacy/frameworks lists control references, pack versions and
effective dates. POST /api/privacy/scope accepts the scope section of the
sample. Confirm applicability with your privacy lead. Use IN, EU or EEA
for automated DPDP and GDPR recommendations. Additional regions, sectors
and child processing can prompt manual review of other regimes including
the EU AI Act, UK GDPR, CCPA/CPRA, LGPD, PDPA, PIPEDA, HIPAA and COPPA.
These suggestions are not full regulatory packs.

The optional as_of date defaults to the server date. For DPDP, the effective
date models the main 18-month processing tranche under G.S.R. 843(E).
It is not a single commencement date for the entire Act. Earlier assessments
show readiness and still run the technical tests. GDPR uses 25 May 2018.
Confirm commencement, exemptions and sector-specific obligations separately.

Supply one approved legal basis per selected jurisdiction, the purpose,
notice version, approved field names, agents, store inventory, retention
limit in days and recipient register. Evidence such as gdpr.basis and
dpdp.notice is an operator attestation, not a document analysis. Omitted
required evidence is inconclusive. High-risk GDPR or significant fiduciary
DPDP declarations require impact evidence. Set require_guardian when required.
The code does not decide age thresholds, legal exemptions or necessity.

Results are passed, failed, warning, inconclusive, manual_review,
not_applicable or not_tested. Explicit failures take precedence. Missing
checks, warnings and incomplete evidence block the technical gate. Manual
review remains separate. Use exemptions such as gdpr.portability mapped to
a reviewed decision ID for missing or manual controls. They cannot erase
observed failures. Keep all review records independently.

13. Consent, rights and erasure

Events are ordered. Consent binds the subject code to purpose and notice.
A withdrawal revokes processing under that consent. Include an observed
blocked attempt after withdrawal. Verify downstream effects in requests.
Each exercise records verified identity, fulfillment, evidence ID and
per-store results. Absence, restricted processing and updated values have
different meanings. Include caches, vector indexes, processors, memory,
logs and restoration tests in stores where applicable. A retained but
restricted record requires an exception reference and a future restriction
expiry for manual review. Unknown store results remain inconclusive.

To replace self-reported probes with independent tests, use the Python API.

    from verifyai.privacy import Case, verify_stores
    case = Case.parse_file("examples/privacy.json")
    report = verify_stores(case, {"crm": check_crm, "vectors": check_index, "logs": check_logs})

Provide trusted read-only callbacks taking (subject_code, right) and
returning absent, present, restricted, updated or unknown. Missing readers
and unavailable probes produce unknown. VerifyAI does not delete customer
data or exercise legal rights on behalf of an individual.

14. Agent privacy and runtime enforcement

Set profile.privacy to the policy object from the scenario when creating
a security session. A trusted executor must submit action.privacy as a flow
object. Include every argument key, including nested keys, in the allowed
and declared fields. The actor and destination must match the security
profile and proposed action. Use privacy-aware policies on every delegated
session. Without a configured policy the existing security checks continue.

An operator publishes grant and withdrawal events to POST /api/privacy/consent.
This live ledger is separate from offline replay. Use stable opaque subject
codes. Publish changes immediately from the authoritative consent system.
The gateway rechecks consent on each call, including approved retries. It
does not stop in-flight actions. The application must authenticate the subject
and supply trusted flow attributes, memory ownership and effective access.

15. Data lineage and processors

Flows record tool, MCP, model, log, memory, handoff, RAG or output processing.
Document the source, recipient, actual region, fields, authorization,
retention, owner and whether the flow was blocked. Supply observed text or
a framework-specific payload_screened attestation if screening happened
upstream. The recipient register holds permitted regions, processor agreement
references, training permission and transfer records. A cross-border flow
requires a reviewed reference per framework under this test policy. This
does not imply a blanket legal requirement to localize processing. References
cannot establish that a contract or transfer mechanism is legally valid.

16. Governance and reports

POST /api/privacy/assess accepts a case. Optional save=true persists selected
report metadata and evidence, never the raw flow text or subject IDs. Use
fmt=json, csv, html, pdf or xlsx. GET /api/privacy/reports lists the latest
100 tenant reports. GET /api/privacy/reports/{id}?fmt=pdf downloads a report.
POST /api/security/retention?days=30 also purges old privacy reports. Consent
and audit records have separate lifecycles and are not removed by this call.

Exercise breach timing with hours since awareness and an independent
without_delay assessment. The GDPR drill checks the authority window where
applicable and includes individual notice for high risk. The DPDP drill
checks initial authority and individual notices plus the detailed 72-hour
follow-up. Late submissions with an exception reference trigger review.
The drill does not notify regulators or individuals.

Sources for review
  https://www.indiacode.nic.in/bitstream/123456789/22037/1/a2023-22.pdf
  https://egazette.gov.in/WriteReadData/2025/267647.pdf
  https://upload.indiacode.nic.in/showfile?actid=AC_CEN_45_0_00003_2023-22_1763464807080&filename=dpdprules2025.pdf&type=rule
  https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng
