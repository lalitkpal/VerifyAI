VerifyAI | Agent security and assurance
======================================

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
