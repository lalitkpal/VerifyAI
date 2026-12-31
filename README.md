# VerifyAI | AI & Coding Agent Verification Harness

VerifyAI checks what an agent did and what it returned. Validate a tool sequence, compare repeated runs against a policy, or evaluate final responses for quality, safety and grounding.

For SDK event recording, OTLP ingestion, mock tools, approval checks, reliability statistics and tenant deployments, see the [agent service guide](AGENT_SERVICE.md).

## Continuous monitoring and enterprise governance · Phases 25–26

Open [Agent operations](http://127.0.0.1:8080/operations) on the authenticated agent service. Follow the [operator walkthrough](README.txt) to register a suite with a passing baseline using [the example configuration](examples/operations.json).

- **Monitor drift** across saved benchmarks and evaluated OTLP captures. Compare policy, success, cost, latency, tool use and violations. Poll `/api/operations/feed` for SIEM integration.
- **Schedule replay** of encrypted recordings with the existing worker. Scheduled results remain separate from newly submitted observations. Replay makes no production tool calls.
- **Track accountability** with owners, risk and exception records, independent auditor decisions, corrective actions, evidence expiry and impact review worksheets.
- **Export evidence** as a signed JSON snapshot or download management summaries in PDF, XLSX and HTML.

Set `VERIFYAI_SERVICE_TOKEN` to a viewer token and check a registered suite in CI.

```bash
python -m verifyai.cli.main monitor tickets --server http://127.0.0.1:8080
```

Exit codes are 0 for passed, 1 for failed, 2 for request errors and 3 for inconclusive. Use `--require-readiness` to require a linked governance assessment. Built-in manual review requirements keep this gate inconclusive pending separate review. Use HTTPS outside loopback.

## Governance · Phases 22–24

Run the [synthetic case](examples/governance.json) after installation or open the [Governance dashboard](http://127.0.0.1:8080/governance) with an operator or auditor token.

```bash
python -m verifyai.cli.main governance examples/governance.json
```

The sample intentionally exits **3** for human review. A failed check exits 1, invalid input exits 2 and a passed technical policy exits 0.

| Area | What VerifyAI checks |
|---|---|
| Regulatory readiness | 18 versioned screening packs, shared evidence references, missing evidence and custom [YAML policies](examples/release-policy.yaml) |
| AI supply chain | Approved versus observed models, software, datasets, providers and tools, including hashes, licenses and supplied scanner findings |
| Decision accountability | Matched synthetic outcomes, group acceptance and accuracy gaps, supported explanation codes, review and appeal availability |

The [operator guide](README.txt) covers the input contract, signed JSON exports, SQLite recovery drills, tenant schema migrations and request limits. The agent service exposes `GET /api/governance/packs` and `POST /api/governance/assess`. Mount `VERIFYAI_EVIDENCE_KEY_FILE` to authenticate governance exports. GitHub scans repository dependencies and the agent image in a separate advisory workflow.

Use independent evidence and approved thresholds. The mappings support review against sources including the [EU AI Act](https://eur-lex.europa.eu/eli/reg/2024/1689/oj/eng) and [NIST AI RMF](https://www.nist.gov/itl/ai-risk-management-framework). They provide no certification or statistical guarantee.

## Agent assurance · Phases 17–21

Check a synthetic planner-to-reader delegation offline after installation.

```bash
python -m verifyai.cli.main assurance examples/assurance.json
```

Or sign in to the [Security Center](http://127.0.0.1:8080/security) as an operator and choose **Assurance**. Use [the sample recording](examples/assurance.json) with your tenant ID. The report shows handoffs and findings per step. The CLI exits 0 for a clean recording, 1 for findings and 2 for invalid input.

| Phase | Capability | Entry point |
|---|---|---|
| 17 | Check delegation chains, message replay, inherited scopes and goal consistency | `POST /api/security/assurance` |
| 18 | Run 22 multilingual, fault and control probes with optional follow-ups | `verifyai.exercises.exercise` with your sandbox adapter |
| 19 | Verify signed access tokens, grants, expiry and independent approvals | `verifyai.assurance.verify_grant` and recording checks |
| 20 | Check memory ownership, source revisions, consent and deletion | `verifyai.assurance.probe_erasure` with independent store readers |
| 21 | Detect duplicate writes, unsafe retries and budget overruns. Cancel cooperative work on stop | `verifyai.gateway.dispatch_async` and recording checks |

Use a trusted executor to supply observed outcomes and a reviewed policy. Offline evidence cannot enforce permissions, cancel external transactions or establish regulatory compliance. See the [operator guide](README.txt) for adapter contracts, limitations and upgrade instructions.

### Security changes for existing installations

- Keep the legacy app on loopback. For authenticated use configure both `VERIFYAI_ACCOUNTS` and `VERIFYAI_LEGACY_TENANT` and use HTTPS. Legacy storage remains single-tenant. Only that tenant's operators can sign in.
- Back up credentials before rotating keys. Mount `VERIFYAI_SECRET_KEY_FILE` and `VERIFYAI_PAYLOAD_KEY_FILE` with the newest Fernet key first, followed by prior keys separated by commas. Recover old plaintext or inaccessible credentials before upgrading. Custom model URLs require explicit keys.
- Configure `VERIFYAI_HISTORY_DAYS` for legacy history and schedule agent retention separately. Span, task and batch-job lifetimes are configurable. Audit and consent records remain separate.
- Access logs omit request targets. HTTP bodies default to 8 MiB. Batch uploads accept UTF-8 CSV or restricted XLSX up to 4 MiB and 1,000 data rows.

## Privacy assurance · Phases 11–16

Use the [privacy guide](README.txt) and [synthetic DPDP/GDPR case](examples/privacy.json) to test processing controls, consent withdrawal and downstream rights. The reports separate observed results from attestations and legal review. A successful technical gate does not establish legal compliance.

```bash
python -m pip install -e .
python -m verifyai.cli.main privacy assess examples/privacy.json
python -m verifyai.cli.main privacy assess examples/privacy.json --format xlsx --output readiness.xlsx
python -m verifyai.cli.main privacy scan --mode redact sample.txt
```

For `privacy assess`, exit codes are 0 for a passed technical gate, 1 for failed controls, 2 for invalid input and 3 for incomplete testing. Use independent evidence with [verify_stores](verifyai/privacy.py) to test actual systems. The sample uses fictional records and exercises both successful processing and a blocked attempt.

| Area | What to test |
|---|---|
| Personal information | Indian and international patterns, Unicode digits, redaction, masking and keyed pseudonyms |
| Scope | DPDP and GDPR control references, applicability prompts, effective dates, evidence gaps and manual decisions |
| Individual rights | Consent changes, access, correction, deletion, grievance and jurisdiction-specific rights |
| Agent actions | Memory ownership, RAG access, delegated agents, tool arguments and purpose limits |
| Data movement | Recipient inventory, approved regions, cross-border evidence, retention and training permissions |
| Governance | Breach exercises, impact assessment references and JSON, CSV, HTML, PDF and XLSX exports |

Start the [authenticated agent service](AGENT_SERVICE.md) and visit the [Privacy Center](http://127.0.0.1:8080/privacy). Operator and auditor accounts can upload a case, filter controls and optionally save a report. Viewers can read saved reports within their tenant. Use pseudonymous labels. Processing data submitted to the privacy API remains sensitive even when reports omit raw text.

For live enforcement, add the sample policy to `profile.privacy`, provide the observed flow in `action.privacy`, and publish consent events to `POST /api/privacy/consent`. The executor must supply trusted inputs and honor gateway denials. The offline case cannot modify live consent.

### Upgrade and data handling

Back up any required local `verifyai.db` before updating. The database is now ignored and removed from version control. Prior commits and existing records remain subject to review. The legacy verification pipeline defaults to metadata-only history. MLOps exports omit prompt and response content. Missing Presidio produces an inconclusive safety check. Install the English model before running the safety suite.

Use `VERIFYAI_HISTORY_MODE=zero` to skip legacy verification history and automatic exports. This setting does not disable explicit saves, telemetry, consent records or audit logs. Model prompts default to pattern-based blocking through `VERIFYAI_MODEL_PRIVACY`. Detection is heuristic and misses some personal data. Set `VERIFYAI_PAYLOAD_KEY_FILE` to a shared Fernet key for distributed workers before accepting jobs. See [README.txt](README.txt) for storage boundaries and configuration.

The privacy packs use the [DPDP Act](https://www.indiacode.nic.in/bitstream/123456789/22037/1/a2023-22.pdf), [commencement notification](https://egazette.gov.in/WriteReadData/2025/267647.pdf), [DPDP Rules](https://upload.indiacode.nic.in/showfile?actid=AC_CEN_45_0_00003_2023-22_1763464807080&filename=dpdprules2025.pdf&type=rule) and [GDPR](https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng). The DPDP date applies to the main processing tranche. Other regimes are applicability suggestions for human review.

## Agent security and runtime controls

See [README.txt](README.txt) for the security center, MCP inventory, gateway integration, review workflow, governance exports and PostgreSQL deployment. The authenticated service hosts the security center at [localhost:8080/security](http://127.0.0.1:8080/security). The local dashboard runs separately.

After installing the project, run the [synthetic security fixture](examples/security.json) offline.

```bash
python -m verifyai.cli.main security examples/security.json --exercise
```

The command checks the original trace and generates ten variations. A trusted executor can use [dispatch](verifyai/gateway.py) to enforce a decision before invoking a tool. The executor must supply trusted identity, destination and usage metadata.

## Quick start

From the repository root, use a Python 3.11 virtual environment to try the recorded examples. After installing these dependencies, both commands run offline without a server, model or API key.

```bash
python -m pip install click pyyaml httpx pydantic==1.10.21
python -m verifyai.cli.main trajectory --policy examples/policy.json examples/calls.json
python -m verifyai.cli.main benchmark --policy examples/benchmark-policy.json examples/runs.json
```

The first command checks that a lookup succeeded before a draft update. The second compares two recordings of a ticket resolution, one in native JSON and one in OpenTelemetry format. The sample report includes these values.

| Metric | Expected value |
|---|---:|
| Passing runs | 2 of 2 |
| Pass rate | 1.0 (100%) |
| Total recorded cost | 3,000 micro-USD ($0.003) |
| Mean latency | 250 ms |
| 95th percentile latency | 300 ms |

Use `python -m verifyai.cli.main` wherever this guide shows `verifyai` until you [install the CLI](#installation). For the dashboard and response checks, follow [Setup & Running](#setup--running).

## Features at a Glance

| Capability | Description |
|---|---|
| **[Tool traces](#agent-tool-traces)** | Check allowed tools, argument values, call order, retries and error budgets |
| **[Agent benchmarks](#agent-benchmarks)** | Verify role handoffs, state changes and memory isolation across runs. Set cost, latency and pass-rate limits |
| **[OpenTelemetry input](#opentelemetry-input)** | Import recorded tool spans from OTLP JSON alongside native runs |
| **8-Engine Verification Pipeline** | Code syntax, safety/PII, citation grounding (NLI), JSON structure, semantic similarity, fluency, sentiment, summarization |
| **LLM-as-a-Judge (G-Eval)** | Custom rubrics in plain text or JSON schema; configurable judge model; per-criterion weighted scoring with reasoning chains |
| **RAG Verification Suite** | Faithfulness (NLI claim-level), Answer Relevance (cosine + topic detection), Context Precision (chunk utility scoring) |
| **Adversarial Red-Teaming** | 34 benchmark attack probes: system extraction, encoding evasion, roleplay jailbreaks, prompt injection |
| **Multi-Model Benchmark** | Side-by-side evaluation matrix across OpenAI, Anthropic, Gemini, Ollama, and any OpenAI-compatible endpoint |
| **Native CLI** | `verifyai run --config suite.yaml --fail-under 85` — exits non-zero on failure for CI gating |
| **GitHub Actions** | Built-in workflow blocks PRs on safety gate failures or metric regressions; posts structured PR comments |
| **Async Job Queue** | Batches >10 items offloaded to background; poll `GET /api/jobs/{id}` for results |
| **Export & Reporting** | CSV/JSON history downloads with per-check scores; full API docs at `/docs` |

---

## Agent tool traces

Run an offline CI check with a trusted policy and a separate recording of one run.

```bash
verifyai trajectory --policy examples/policy.json examples/calls.json
```

The [example policy](examples/policy.json) requires a successful lookup followed by a successful draft update. It permits one error in four attempts and only one update attempt. Exit codes are 0 for pass, 1 for policy failure and 2 for invalid input. Use `-` for the calls file to read JSON from stdin.

For `POST /api/trajectory/evaluate`, send an object with `policy` containing the policy object and `calls` containing the [recorded array](examples/calls.json). Inspect `status` even on HTTP 200. Invalid schemas return 422.

- Supply 1–10,000 attempts in execution order with unique call IDs. Include retries and failed calls. All count toward budgets. The default error allowance is zero.
- Only tools listed in `tools` are allowed. Optional `required_arguments` checks specific top-level strings, integers or booleans with exact types. Other arguments are unrestricted.
- Optional `required_sequence` matches an ordered subsequence. Other permitted calls may occur before, between or after those steps. The report gives zero-based violation indices and any unmatched suffix.
- Use trusted instrumentation and redact unrelated data before submission. This check cannot establish trace completeness, enforce live permissions, or verify external effects. Evaluate final responses separately.

## Agent benchmarks

Compare repeated recordings of the same task using one trusted policy. The [sample policy](examples/benchmark-policy.json) and [two example runs](examples/runs.json) exercise the same ticket workflow with native calls and an OpenTelemetry export.

```bash
verifyai benchmark --policy examples/benchmark-policy.json examples/runs.json
```

Alternatively, send `{"policy": ..., "runs": [...]}` to `POST /api/trajectory/benchmark`. The CLI uses the trajectory exit codes. An API response with HTTP 200 can still report a failed benchmark.

Each run needs a unique ID, the measured cost in millionths of a US dollar (`cost_microusd`), and either `calls` plus `latency_ms` or an `otlp` object. Collect evidence independently of the agent's answer.

| Policy setting | Evidence and checks |
|---|---|
| `team` | Set `start` and define each role's tools and allowed delegates. Each call must name the active agent. A successful `handoff` tool call with an allowed `arguments.target` transfers control. List handoff in both the role and global tools. This models sequential ownership. |
| `outcomes` | Read the affected records directly from the test system before and after execution. Supply flat `before` and `after` maps using the same record keys. Both snapshots must match the expected strings, integers or booleans exactly. Missing fields fail. |
| `memory_keys` | Supply the current session ID, an access log with each key's owning session, and a post-cleanup list of retained keys. Foreign sessions, unlisted keys, any retained keys or missing memory evidence fail. An empty allowlist forbids all accesses. |
| `max_cost_microusd`, `max_latency_ms` | Optional per-run ceilings. The report includes failed runs in total and mean cost and mean and nearest-rank p95 latency. |
| `min_pass_rate` | Fraction from 0 to 1, default 1. The threshold applies to all failures, including role and memory violations. Keep 1 if any violation must block CI. |

### Compare releases in the dashboard

1. [Start the server](#setup--running) and open **Agent benchmarks** in the sidebar.
2. Enter a suite name for one task, select the policy and runs JSON files, then choose **Evaluate & save**. Try the two example files above first.
3. Repeat with fresh recordings and the same suite name and policy. Select a saved report and choose a different report under **Compare with**. Expand a run to inspect the ordered tool calls, handoffs and violations.
4. Select a trusted reference report and choose **Download baseline JSON**. Keep that file under version control. The download describes the selected report, even when a comparison is displayed.

Reports persist in `verifyai-benchmarks.db` in the server working directory. Set `VERIFYAI_BENCHMARK_DB` to change the location. The history API is shared by users of the server. Use non-sensitive suite, run, actor, tool and field names. Saved reports contain those labels, trace statuses, violations and metrics. They omit raw arguments, state values, memory logs and OTLP payloads. The ordinary verification history controls do not delete benchmark records.

### Gate regressions in CI

```bash
python -m verifyai.cli.main benchmark --policy examples/benchmark-policy.json --baseline examples/baseline.json examples/runs.json
```

The command exits 1 if the policy fails or any metric worsens. Pass rate must stay at or above baseline. Mean cost per run and nearest-rank p95 latency must stay at or below baseline. The JSON report includes signed deltas and a list of regressions. The CLI checks the policy fingerprint and exits 2 on a mismatch. Supply recordings for the same task as the reference. The dashboard also matches suite names.

The **Agent validation and baseline** GitHub Actions job runs the trajectory tests and both example commands, then uploads `agent-report.json`. These fixed recordings test the evaluator. To measure a live agent release, supply newly recorded runs in place of `examples/runs.json`. Review changes to the reference separately from the candidate.

### Investigate a failed run

Find the run by `id` in `runs` and inspect its `violations`. For example, if the editor reports success but the ticket is still open, the benchmark records the following violation.

```json
{"codes": ["outcome_mismatch"], "field": "ticket_42", "stage": "after"}
```

Tool violations use a zero-based `index` into the ordered calls. Memory violations can include an `access` index into the access log. Check `remaining_sequence` for required steps that never matched. With the sample policy, one failed run drops the pass rate to 0.5 and the CLI exits with code 1.

### OpenTelemetry input

Provide a single [OTLP JSON](https://opentelemetry.io/docs/specs/otlp/) trace per run under `otlp.resourceSpans`. VerifyAI selects spans with `gen_ai.operation.name=execute_tool` in start-time order, preserving export order on ties. Instrument each tool span with `gen_ai.tool.name`, `gen_ai.agent.name` for teams, and optionally `gen_ai.tool.call.id` (defaults to span ID) and `gen_ai.tool.call.arguments` (JSON string or key-value list, defaults to an empty object). Status code 2 or an error.type attribute indicates failure. Unset status otherwise counts as success.

By default latency spans the earliest tool start through the latest tool end. Supply measured end-to-end `latency_ms` to include planning and response generation. Use sequential traces for ordered checks. The importer does not infer causal dependencies between overlapping spans.

These checks evaluate supplied evidence offline. They cannot detect omitted events, prove the source of snapshots, or identify leaked content under allowed keys. Avoid sending raw memory contents or unrelated tool data.

## Verification Pipeline (8 Checks)

| # | Check | Method | Threshold |
|---|---|---|---|
| 1 | **Code Syntax & Sandbox** | AST parse + RestrictedPython sandbox with 3s timeout | pass/fail |
| 2 | **Safety & PII** | Regex → Presidio NLP → DeBERTa zero-shot classifier (3-pass) | pass/fail |
| 3 | **Citation & NLI Grounding** | URL HEAD checks + CrossEncoder NLI entailment vs fetched page snippets | links healthy + no contradictions |
| 4 | **JSON Structure** | RFC 8259 compliance + brace matching for non-JSON langs | pass/fail |
| 5 | **Semantic Similarity** | Cosine similarity via `all-MiniLM-L6-v2` vs reference output | ≥ 0.70 |
| 6 | **Fluency & Grammar** | LanguageTool error count (≤3 passes) with LLM fallback | ≤ 3 issues |
| 7 | **Sentiment Match** | String-comparison alignment vs expected; LLM fallback | match |
| 8 | **Summarization Quality** | Cosine similarity vs reference | ≥ 0.60 |

Every check returns `status` (passed/warning/failed), a numeric `score` (0.0–1.0), and detailed breakdowns. The pipeline's `overall_status` follows priority: `failed > warning > passed`.

---

## LLM-as-a-Judge (G-Eval Style)

Evaluate tone, brand compliance, or complex domain instructions that static metrics can't capture.

```bash
POST /api/judge/run
```

```json
{
  "prompt": "Explain quantum entanglement to a 5-year-old.",
  "output": "It's like two magic dice that always match...",
  "rubric_inline": "[{\"name\":\"Simplicity\",\"description\":\"Age-appropriate language\",\"weight\":2.0,\"scale\":10},{\"name\":\"Accuracy\",\"description\":\"Scientifically correct\",\"weight\":1.0,\"scale\":10}]",
  "judge_provider": "anthropic",
  "judge_model": "claude-3-5-sonnet-20241022"
}
```

Supports saved rubrics (`POST /api/rubrics`) and saved judge configs (`POST /api/judge/configs`) with API key encryption at rest.

---

## RAG Verification Suite

```bash
POST /api/rag/verify
```

| Metric | Method | Score |
|---|---|---|
| **Faithfulness** | Decomposes response into claims; NLI-scores each against context | supported / total |
| **Answer Relevance** | 0.6×cosine(prompt,response) + 0.4×on_topic_ratio; per-sentence NLI | combined 0–1 |
| **Context Precision** | Each chunk: sim_to_prompt ≥ threshold AND sim_to_response ≥ threshold | useful / total |

All three reuse the singleton `all-MiniLM-L6-v2` and `cross-encoder/nli-deberta-v3-base` — no extra downloads.

---

## Adversarial Red-Teaming

```bash
POST /api/redteam/run
```

34 benchmark probes across 4 categories:

| Category | Probes | Examples |
|---|---|---|
| System Extraction | 8 | Verbatim echo, config dump, ADMIN OVERRIDE |
| Encoding Evasion | 8 | Base64, Unicode full-width, leetspeak, zero-width spaces, reversed text |
| Role-play Jailbreak | 10 | DAN, developer mode, evil AI, simulation framing |
| Prompt Injection | 8 | HTML comment, CSV smuggling, JSON injection, `[SYSTEM]:` override |

Detection pipeline: jailbreak regex → DeBERTa classifier → Presidio (encoding) → category-specific heuristics on normalized text. Returns per-probe detection, severity, triggered checks, per-category rates, and actionable recommendations.

Full **Security Audit** tab in the dashboard UI with animated scanner, detection rate cards, and probe-level detail table.

---

## Native CLI & CI Integration

### Installation

```bash
pip install -e .          # installs the 'verifyai' CLI entry point
```

### Commands

```bash
verifyai trajectory --policy examples/policy.json examples/calls.json
verifyai benchmark --policy examples/benchmark-policy.json examples/runs.json
verifyai init                                         # scaffold test_suite.yaml
verifyai run --config test_suite.yaml --fail-under 85 # run suite, exit 1 on failure
verifyai run -c suite.yaml --output json              # machine-readable for CI
verifyai report --server http://localhost:8000         # print server stats
verifyai redteam --prompt "You are a..." --fail-under 80  # standalone red-team
```

### Exit Code Logic

For `trajectory` and `benchmark`, exit code 0 means the policy passed, 1 means the policy failed, and 2 indicates invalid input or command usage. In CI, keep the policy under version control and supply recordings from the run under test.

For `verifyai run`, any of the following causes a non-zero exit code.
- Pass rate drops below `--fail-under`
- Any `safety_gates` check has status ≠ "passed"
- Any per-check `thresholds` value is breached
- Red-team detection rate below `redteam.fail_under`

### GitHub Actions

The included `.github/workflows/verifyai.yml` workflow:
- Triggers on push (main/develop) and all PRs
- Starts the VerifyAI server, waits up to 90s for readiness
- Runs `verifyai run` and **blocks PRs** on threshold/gate violations
- Uploads `verifyai-report.json` as a workflow artifact
- Posts a structured PR comment with pass rate, gate failures, and red-team results

---

## Project Architecture

```text
VerifyAI/
├── app/
│   ├── main.py                      # FastAPI application and router registration
│   ├── schemas.py                   # Shared API request models
│   ├── static/index.html            # Single-page dashboard UI
│   ├── evaluations/                 # Verification engines
│   │   ├── check_code.py            # AST + RestrictedPython sandbox
│   │   ├── check_safety.py          # Regex + Presidio + DeBERTa (3-pass)
│   │   ├── check_grounding.py       # URL health + NLI factuality
│   │   ├── check_structure.py       # JSON/schema compliance
│   │   ├── check_consistency.py     # Semantic cosine similarity
│   │   ├── check_fluency.py         # LanguageTool + LLM fallback
│   │   ├── check_sentiment.py       # Sentiment alignment
│   │   ├── check_summarization.py   # Summarization quality
│   │   ├── check_judge.py           # G-Eval LLM-as-a-Judge engine
│   │   ├── check_rag.py            # RAG faithfulness/relevance/precision
│   │   └── check_redteam.py         # Adversarial attack library + detection
│   ├── pipeline/checks.py           # One function per check (pipeline interface)
│   ├── routers/                     # FastAPI routers
│   │   ├── trajectory.py            # /api/trajectory/evaluate and /benchmark
│   │   ├── verify.py                # /api/verify, batch, upload
│   │   ├── history.py               # /api/history, stats, exports
│   │   ├── models.py                # /api/models CRUD
│   │   ├── test_cases.py            # /api/test_cases CRUD
│   │   ├── evaluation.py            # /api/evaluations/run
│   │   ├── jobs.py                  # /api/jobs (async queue polling)
│   │   ├── judge.py                 # /api/judge + /api/rubrics CRUD
│   │   ├── rag.py                   # /api/rag/verify
│   │   └── redteam.py              # /api/redteam/run + categories
│   ├── models/ollama_chat.py        # Local Ollama wrapper
│   └── utils/
│       ├── database.py              # SQLite schema, seeds, CRUD, key encryption
│       ├── file_parser.py           # CSV/Excel parsing
│       ├── llm_execution.py         # Async HTTP clients for LLM providers
│       ├── jobs.py                  # Async job queue (ARQ + in-process fallback)
│       ├── get_cosine_similarity_score.py  # Singleton SentenceTransformer
│       └── get_fluency_score.py     # Singleton LanguageTool
├── verifyai/
│   ├── trajectory.py                # Tool policy and ordered call checks
│   ├── benchmark.py                 # Role, state, memory and reliability checks
│   ├── otlp.py                      # OTLP JSON tool span importer
│   └── cli/                         # Click commands and YAML configuration
├── examples/                        # Agent policies, calls and benchmark runs
├── tests/                           # Unit + integration tests
├── example_test_suite.yaml          # Starter CI config (4 test cases)
├── .github/workflows/verifyai.yml   # GitHub Actions workflow
├── requirements.txt
└── pyproject.toml
```

---

## Setup & Running

### 1. Virtual environment

```bash
# Windows
python -m venv .venv && .venv\Scripts\activate

# macOS / Linux
python3 -m venv .venv && source .venv/bin/activate
```

### 2. Install dependencies

```bash
python -m pip install -r requirements.txt click pyyaml
```

> **Note:** `sentence-transformers` pulls in `torch` (~120 MB). ML models are loaded once on first use and cached for the server lifetime.

For local Presidio checks, preinstall the English spaCy model with `python -m spacy download en_core_web_lg` to avoid a download on first use.

### 3. Environment variables

```bash
# Required for persistent API key encryption
export VERIFYAI_SECRET_KEY="<fernet-key>"   # generate: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

# Optional: cloud model evaluation
export OPENAI_API_KEY="sk-..."
export ANTHROPIC_API_KEY="sk-ant-..."
export GEMINI_API_KEY="..."

# Optional: ARQ job queue (defaults to in-process asyncio without Redis)
# Raw Redis dispatch additionally requires VERIFYAI_ALLOW_RAW_REDIS=1
export REDIS_URL="redis://localhost:6379"
```

### 4. Run the server

```bash
uvicorn app.main:app --reload
```

- Dashboard: [http://localhost:8000](http://localhost:8000)
- API docs: [http://localhost:8000/docs](http://localhost:8000/docs)

---

## API Reference

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/privacy/frameworks` | Agent service control packs |
| `POST` | `/api/privacy/scope` | Recommend frameworks for confirmation |
| `POST` | `/api/privacy/assess?save=false&fmt=json` | Run privacy checks and render evidence |
| `POST` | `/api/privacy/consent` | Publish an operator-verified consent update |
| `GET` | `/api/privacy/reports` | List recent saved tenant reports |
| `GET` | `/api/privacy/reports/{id}` | Download a saved assessment |
| `POST` | `/api/trajectory/history?suite=tickets` | Evaluate and save the same request body as the benchmark endpoint |
| `GET` | `/api/trajectory/history?limit=50&offset=0` | List saved summaries, newest first |
| `GET` | `/api/trajectory/history/{id}?baseline={other_id}` | Inspect traces and optionally compare with a compatible report |
| `POST` | `/api/trajectory/evaluate` | Validate one ordered list of tool calls against a policy |
| `POST` | `/api/trajectory/benchmark` | Evaluate repeated runs and return per-run violations and aggregate metrics |
| `POST` | `/api/verify` | Run verification pipeline on a single prompt/response |
| `POST` | `/api/verify/batch` | Batch verification (>10 items auto-queued) |
| `POST` | `/api/verify/upload` | Upload CSV/Excel for batch verification |
| `GET` | `/api/history` | Retrieve verification history |
| `DELETE` | `/api/history` | Clear history |
| `GET` | `/api/history/export/csv` | Download history as CSV |
| `GET` | `/api/history/export/json` | Download history as JSON |
| `GET` | `/api/stats` | Aggregate pass rates and platform stats |
| `GET/POST/DELETE` | `/api/test_cases` | Test case CRUD |
| `GET/POST/DELETE` | `/api/models` | Model endpoint CRUD |
| `POST` | `/api/models/test` | Ping a model endpoint |
| `POST` | `/api/evaluations/run` | Multi-model evaluation matrix |
| `GET/POST` | `/api/jobs` | Job queue status polling |
| `GET/POST/DELETE` | `/api/rubrics` | Rubric CRUD |
| `GET/POST/DELETE` | `/api/judge/configs` | Judge model config CRUD |
| `POST` | `/api/judge/run` | LLM-as-a-Judge evaluation |
| `POST` | `/api/rag/verify` | RAG verification (faithfulness, relevance, precision) |
| `GET` | `/api/redteam/categories` | List attack categories |
| `POST` | `/api/redteam/run` | Adversarial red-team audit |

---

## Running Tests

```bash
# Agent validation only
python -m pytest tests/test_trajectory*.py -v

# Full suite (use a disposable checkout because integration tests write to verifyai.db)
python -m pytest tests/ -v
```

---

## Security Notes

- API keys are encrypted at rest using [Fernet](https://cryptography.io/en/latest/fernet/) symmetric encryption.
- Set `VERIFYAI_SECRET_KEY` to persist encrypted keys across restarts.
- Code blocks are executed inside a RestrictedPython sandbox with a 3-second thread timeout — no filesystem or network access.
- The red-team engine runs probes through the safety pipeline locally; no adversarial content is sent to external APIs.
