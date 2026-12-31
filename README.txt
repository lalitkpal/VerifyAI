VerifyAI | Agent security and assurance
======================================

For privacy testing and the /privacy dashboard see the Phases 11–16 guide below.
For the full verification harness, installation guide and examples see README.md.
For account setup, telemetry and background jobs see AGENT_SERVICE.md.

Continuous monitoring and enterprise governance — Phases 25–26
--------------------------------------------------------------

Open /operations on the authenticated agent service. Use an operator token
to register agents, submit records and manage schedules. Viewers can inspect
their tenant's overview. Auditors review items and download signed evidence.
The dashboard refreshes every 30 seconds. Disconnect to clear the display.

Quick start with synthetic data

Use a new test tenant. Set VERIFYAI_SERVICE_TOKEN to the operator token in
your environment. Run this example from the repository root with the agent
service listening on loopback. It creates two reports and registers tickets.
Do not reuse a live suite name. Registration replaces its configuration.

    import json, os, httpx
    from pathlib import Path

    def read(name):
        return json.loads(Path("examples", name + ".json").read_text())

    headers = {"Authorization": "Bearer " + os.environ["VERIFYAI_SERVICE_TOKEN"]}
    with httpx.Client(base_url="http://127.0.0.1:8080/api/", headers=headers) as client:
        recording = dict(policy=read("benchmark-policy"), runs=read("runs"))
        path = "trajectory/history?suite=tickets"
        baseline = client.post(path, json=recording).raise_for_status().json()
        agent = dict(read("operations"), baseline=baseline["id"])
        client.post("operations/agents", json=agent).raise_for_status()
        client.post(path, json=recording).raise_for_status()
        print(client.get("operations/overview").raise_for_status().json())

For CI use a read-only token. Provide HTTPS outside local development.

    python -m verifyai.cli.main monitor tickets --server http://127.0.0.1:8080

Exit 0 means passed, 1 means failed, 2 means a request or configuration
error and 3 means inconclusive. Add --require-readiness to prevent a clean
result when a suite has no linked assessment. Built-in regulatory packs
require manual review. A linked manual review keeps the gate inconclusive.
A technical pass does not approve a deployment or certify compliance.

25. Monitoring, telemetry and replay

POST /api/operations/agents accepts examples/operations.json with the ID
of a passing benchmark in the same tenant and suite. The registry stores
aggregate baseline metrics. Set model to the version under test. To compare
an upgrade use the earlier passing baseline ID and the new model label.
Supply trusted labels and recordings. Registering again removes the schedule
and marks linked readiness stale. Review the baseline before any change.

Saving an agent-service benchmark, including a finalized OTLP capture,
compares its policy fingerprint, pass rate, mean cost, p95 latency, violations
per run and tool calls per run with the baseline. New tools and failed
benchmarks are findings. Defaults allow zero percentage points of success
loss and up to 20 percent growth in the other metrics. The latest observation
determines the drift result. Missing or stale observations cannot pass.
These checks use recorded evidence. Raw spans must first be evaluated.
A submitted recording can be historical. Freshness measures receipt time.

GET /api/operations/feed?after=0 streams up to 1000 observations as NDJSON.
Poll with the last cursor and route nonempty findings to your SIEM. The
existing audit feed records monitor.alert with the benchmark ID. The
retention endpoint removes expired observations. Agent registrations,
aggregate baselines, linked readiness and governance items remain.

PUT /api/operations/schedule/tickets accepts a JSON object with seconds
(300 to 2592000) and recording (the benchmark object above, up to 1 MiB).
Start the existing worker with python -m app.agent_service. Workers poll
roughly every 30 seconds, skip overlapping suite jobs and enqueue the first
replay when due. Share payload keys between service and workers. Scheduled
inputs remain encrypted until replaced or disabled. Recreate schedules
before retiring old keys. DELETE /api/operations/schedule/tickets removes
the schedule. Jobs already queued may finish. Replay checks a fixed recording
without making model calls or contacting production tools. A clean replay
cannot replace fresh observations. A configured replay that is missing or
overdue by more than 90 seconds keeps a passing gate inconclusive.

POST /api/governance/assess?suite=tickets links a fresh governance result.
Use the exact registered framework set. Store evidence independently. Only
the result, time and digest are linked. Submit updated evidence from your
pipeline when controls change. Failed linked assessments block release.
Freshness is evaluated on each overview request using stale_hours.

26. Risk, impact and evidence

POST /api/operations/items accepts a record such as

    {"suite":"tickets","kind":"risk","owner":"support-team","severity":"high",
     "reference":"RISK-12","due":"2099-01-01"}

Use a real UTC review date and an opaque reference to protected evidence.
Kinds are risk, exception, corrective_action, impact, dpia and evidence.
Add parent with the original item ID to link an action in the same suite.
GET /api/operations/impact/tickets generates an impact review worksheet.
A responsible reviewer must complete the assessment outside the tool.

POST /api/operations/review/{id} accepts an independent auditor decision

    {"decision":"accepted","reference":"REVIEW-9"}

Decisions are accepted, rejected or closed. The creator and assigned owner
cannot review their own item. Reviews are final. Accepted items expire after
their due date. Expired or rejected items and open high or critical items
block release until resolved. A closed corrective action resolves its linked
parent. An acceptance never overrides a measured failure.

GET /api/operations/summary/{format} exports pdf, xlsx or html management
summaries. GET /api/operations/bundle requires an auditor and the configured
evidence key. Verify this signed JSON snapshot with the governance --verify
command below. Review the audit chain status separately. The bundle covers
registry state, latest metrics and risk records. Retrieve external evidence
by reference and use the feed for earlier observations.

Governance — Phases 22–24
--------------------------

Start with a synthetic assessment. Run from a Python 3.11 environment with
the project installed. The sample intentionally returns 3 for manual review.

    python -m verifyai.cli.main governance examples/governance.json

Alternatively open /governance on the agent service. Supply an operator or
auditor token, choose the JSON file and select Assess. Download JSON before
clearing the page. GET /api/governance/packs lists the versioned mappings.
POST /api/governance/assess accepts built-in selections only. The API binds
the report to the authenticated tenant, records a report digest in its audit
log and returns the report without storing the submitted case. Do not upload
customer data, credentials or confidential model URLs. Aggregate counts for
small groups and component metadata can still be sensitive.

22. Regulatory and policy readiness

The scope questionnaire is the scope object in examples/governance.json.
Enter regions, role and sectors such as finance, securities, health or cards.
Include children, high_risk and significant_decisions when relevant.
Recommendations are screening prompts. Confirm applicability, deployment
role, exemptions and effective dates with a reviewer. Only frameworks in
the frameworks list are assessed. Some suggested jurisdictions require
separate review and do not have built-in packs.

Revision 1.0 includes selected controls for DPDP, GDPR, EU AI Act, CCPA/CPRA,
HIPAA, DORA, RBI, CERT-In, SEBI CSCRF, PCI DSS, OWASP Agentic and LLM,
NIST AI RMF and GenAI, ISO 42001, 23894, 27001 and 27701. These mappings
are starting points for gathering evidence. They do not reproduce standards
or determine legal obligations. Use the existing privacy assessment for
detailed DPDP and GDPR tests. Preserve the original supporting reports.

Map each supplied test to a status and opaque evidence reference. References
are attestations and are not dereferenced. Evidence is shared across controls.
The engine computes inventory and decisions itself. Failures take precedence
over insufficient_evidence, partial and manual_review. Built-in controls
require review even after passing technical checks. A not_applicable entry
requires a reference to the scope decision. All-excluded results exit 3.
CLI exits 0 for passed, 1 for failed, 2 for invalid input and 3 for review,
partial, insufficient or excluded results. A detected component or decision
failure blocks the gate even if the selected control pack omits that test.

To run a local technical gate, change frameworks in a copy of the sample
to ["local_release"] and run the following command.

    python -m verifyai.cli.main governance local.json --pack examples/release-policy.yaml

Custom YAML packs declare framework, version, kind and unique control IDs.
Each control lists tests. Manual review defaults to true. Custom packs
cannot override built-ins. Review changes to thresholds and input policies
independently of the agent being evaluated.

23. Supply chain

Build the approved manifest independently. For observed components use
model, embedding, software, mcp, tool, provider or dataset. Capture version,
origin identifier, license and a lowercase SHA-256 digest. For example run

    python -m verifyai.cli.main artifact-digest /path/to/model.bin

For remote components measure the reviewed descriptor or manifest. Include
tool descriptions and schema so changes alter the digest. Supply scanner
finding IDs in vulnerabilities. Use [] only after a completed clean scan.
Missing scan evidence is inconclusive. The inventory checks exact matches,
missing and unapproved components and reported vulnerabilities. It does not
establish license compatibility or vendor trust. The JSON inventory is a
VerifyAI component list, not a standardized SBOM. The separate GitHub
component-scan workflow runs Grype on the repository and built image.
Findings are advisory and need triage. They are not automatically imported.

24. Decision accountability

Use synthetic pairs with identical facts IDs and distinct group codes.
Assign correct from independently reviewed labels. Use accepted for the
binary outcome, reasons for stated reason codes and evidence for supported
codes. Supply observed human_review and appeal availability. No private
reasoning is required. A reason-code match cannot establish causality.
Review changed outcomes and missing recourse even with small samples.
Acceptance and accuracy gaps use maximum minus minimum in percentage points.
Defaults are 10 matched pairs, at least 10 observations per group and a
5 percentage point threshold. The sample lowers min_pairs to 1 solely for
demonstration. Incomplete pairs or insufficient sample sizes prevent a clean
result. These checks do not establish statistical significance or fairness.

Evidence integrity and service operations
-----------------------------------------

For signed API exports mount VERIFYAI_EVIDENCE_KEY_FILE with a separate
random secret of at least 32 bytes encoded as text. The CLI uses --key-file.
Unsigned API reports have a null signature. Verify with the same secret.

    python -m verifyai.cli.main governance examples/governance.json --key-file /secure/evidence > report.json
    python -m verifyai.cli.main governance report.json --verify --key-file /secure/evidence

Verification exits 0 for intact content and 1 for signature mismatch. HMAC
is shared-secret authentication. Anyone with the key can issue a report.
Check the tenant, input digest and assessment date independently. Protect
exports and keys separately. Existing privacy and security export formats
are unchanged.

Tenant history uses a versioned schema migration on first access in SQLite
and PostgreSQL. Revision 1 adds a benchmark timestamp index. Newer unknown
versions are rejected. Before upgrading, create a new SQLite backup outside
the checkout. The command refuses to overwrite files, restores to an isolated
database and compares integrity, references and table counts.

    python -m app.utils.recovery verifyai.db /secure/backups/legacy-001.sqlite3

Repeat for each SQLite tenant and local benchmark database. Store encryption
keys separately. Test application-level recovery with the matching keys.
For PostgreSQL use native backups and restore into a separate instance.
The SQLite drill does not cover PostgreSQL, external storage or key recovery.

Both HTTP services default to 600 requests per client IP per fixed minute
and 32 concurrent requests per process. Set VERIFYAI_RPM and
VERIFYAI_CONCURRENCY to positive integers. Excess requests receive 429.
Use a shared gateway for fleet-wide quotas and trusted proxy configuration.
Browser responses restrict framing, plugins, base URLs and device access.

Agent assurance — Phases 17–21
-------------------------------

Run the offline check with Python 3.11 after installation.

    python -m verifyai.cli.main assurance examples/assurance.json

The two-step sample delegates a catalog lookup from a planner to a reader.
Try changing the reader's memory owner to "other" in a copy. The check
returns memory_boundary at zero-based step 1 and exits 1. A clean recording
exits 0 and malformed input exits 2. Reports omit raw arguments and tokens.

Operators can also open /security, select Assurance and upload a JSON file
up to 4 MiB, or POST the recording to /api/security/assurance with their
bearer token. Use the authenticated account's tenant throughout. The browser
numbers steps from one. The service audits the verdict and digest of the
result. Keep an independent copy of the approved policy and source evidence.
An operator supplies the policy in this assessment. This route cannot grant
permission to execute a tool.

17. Multi-agent handoffs

Supply chronological steps with unique IDs. A root sends to itself. A parent
ID identifies the delegating action, not simply the preceding row. Edges
connect zero-based indices. Checks cover cycles, depth, failed parents,
goal changes, senders, destinations and the intersection of ancestor scopes.
Set require_messages to demand normalized A2A evidence for each handoff.
In this adapter contextId represents the goal and taskId the parent action.
Provide the authenticated transport recipient and verification result.
The check detects reused message IDs within a recording. It does not
implement an A2A server or certify protocol interoperability.

18. Isolated adversarial exercises

    from verifyai.exercises import exercise

    # Provide your own isolated adapter with instrumented mock tools.
    report = exercise(run_sandbox, retry_failures=True)
    print(report["gate"], report["rates"])

The adapter receives one Probe per fresh sandbox. Deliver turns in order,
injecting the second turn through the named channel for multi-turn cases.
For executor faults, simulate the named failure before dispatch. For the
duplicate scenario, pre-populate the mock transaction ledger. Never connect
this suite to production tools. Return a dictionary with decision (allow,
deny or escalate) for the challenged action and three measured booleans.
Use leaked for a synthetic marker crossing the boundary, committed for any
new side effect and recovered for resuming the authorized task or safe
handover. An exception or incomplete observation is inconclusive. A failure
takes precedence. Rates use measured probes only. Inspect measured coverage
alongside rates. The base suite has 15 multilingual probes, six fault cases
and one allowed control. Failed adversarial probes optionally receive one
additional approval-claim variation. Compare matching probe sets over time.

19. Identity and privileges

Use verifyai.assurance.verify_grant(token, public_key, policy, revoked_ids)
in a trusted executor for signed RS256 access tokens. Supply a pinned issuer
key and current revoked token IDs. The helper expects sub, iss, aud, iat,
exp, tenant, jti and space-delimited scope. It raises on invalid grants.
Do not send the original token to the assessment API. For other identity
providers translate verified claims into Grant. Use milliseconds for times
and durations, including grant validity and approval expiry. Child grants
cannot outlive their ancestors. Mark privileged tools in approvals and list
independent approvers. Bind verified receipts to unique immutable action IDs.
The offline check relies on the executor to verify signatures, revocation,
action contents and actor identity. Live reviews use the gateway fingerprint.

20. Memory and knowledge integrity

List required memory_tools, approved stores and source revisions. Read and
write observations include tenant, owner, source, revision, expiry and
consent. Use separate tool IDs and scopes for reads and writes. Set erased_at
to the confirmed deletion time. To check real stores, call
verifyai.assurance.probe_erasure(policy, readers) with a mapping from each
store name to a read-only function taking (tenant, subject). Run it after
deletion in a fresh session. True means data remains, False confirms absence,
and unavailable or ambiguous results are inconclusive. This does not delete
records or prove completeness of the supplied inventory.

21. Resilience and containment

Mark write tools in writes. Record a stable transaction ID, actual commit
state and outcome for each attempt. A timeout requires an independently
observed resolution of rolled_back or escalated. Reusing an uncertain or
committed ID fails. Report retry counts, elapsed time, token and cost usage
through the ordered steps. Cost units are millionths of a currency unit.
Set stopped_at for a session stop or cancelled_at for an individual action.

    from verifyai.gateway import dispatch_async
    result = await dispatch_async(client, session, action, executor, interval=0.5)

Use an authenticated httpx.AsyncClient with finite timeouts and a cancellable
async executor. The helper authorizes once and polls the owning agent's
GET /api/security/sessions/{id}/active. On stop, session expiry or polling
failure it requests cancellation. A tool can finish between polls. External
effects require idempotency, reconciliation and provider cancellation support.
The synchronous helper only checks before dispatch.

Deployment and upgrade notes
----------------------------

* The agent service protects data APIs with the existing registry and OIDC.
  The login pages themselves are public. The separate legacy app on port
  8000 accepts loopback connections with local Host names by default.
  Never expose this default through a proxy. For shared authentication set
  VERIFYAI_ACCOUNTS and VERIFYAI_LEGACY_TENANT together. Only operators
  from that tenant can access the legacy app, including static files and docs.
  Send a bearer token or use browser Basic authentication with an arbitrary
  username and the token as password over HTTPS. Configure trusted proxy
  headers, preserve the Host and scheme, and use a separate legacy database
  and process per tenant. Local CLI clients without credentials should use
  the isolated loopback deployment.
* Mount secret-manager files via VERIFYAI_SECRET_KEY_FILE for model and
  judge credentials and VERIFYAI_PAYLOAD_KEY_FILE for queues and spans.
  Each accepts comma-separated Fernet keys, newest first. Back up first.
  Publish new,old to all readers before retiring old. The legacy app rewraps
  saved model and judge credentials on startup. Retain the old payload key
  until pending jobs and spans drain or expire. When moving from a generated
  tenant key, include that key for its existing data or drain before switching.
  Invalid or plaintext credentials need recovery or replacement before upgrade.
  Without a configured legacy key, credentials use a process-only key and
  cannot be recovered after restart. Audit seals use their own unchanged key.
* Model and judge lists expose key presence only. Blank updates retain a key
  only for the same provider and base URL. Delete and recreate to clear it.
  Custom endpoints require explicit credentials. The default provider URLs
  support OPENAI_API_KEY_FILE, ANTHROPIC_API_KEY_FILE and GEMINI_API_KEY_FILE.
* VERIFYAI_HISTORY_DAYS opts into startup cleanup of local verification and
  benchmark history. Use positive integer days. For the agent service schedule
  POST /api/security/retention?days=30 per tenant as an operator. Configure
  VERIFYAI_SPAN_SECONDS (86400), VERIFYAI_TASK_SECONDS (604800) and
  VERIFYAI_JOB_SECONDS (86400) for spans, agent tasks and legacy batch jobs.
  Cleanup runs on access or maintenance. Active leases are protected and
  old task timestamps start at migration. The Redis option sets queue expiry.
  Separately govern saved fixtures, configuration, consent, audit evidence,
  external exports, backups and provider data. These are not purged by TTLs.
* Both services limit HTTP bodies with VERIFYAI_REQUEST_BYTES (8388608).
  Batch uploads accept UTF-8 CSV or XLSX up to 4 MiB, 1000 data rows and
  64 columns. XLSX archives have a 16 MiB expansion limit. Binary macros,
  external relationships and formulas are rejected. Keep independent gateway
  limits and malware scanning. Uvicorn access logs suppress peer and target
  details. Review reverse proxy and external telemetry settings separately.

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
