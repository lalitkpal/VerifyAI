# Verification reference

[Getting started](../README.md) · [Agent integrations](../AGENT_SERVICE.md) · [Operator guide](OPERATIONS.txt)

Run commands from the repository root. Use `python -m verifyai.cli.main` in place of `verifyai` for a source checkout.

## Agent tool traces

Run an offline CI check with a trusted policy and a separate recording of one run.

```bash
verifyai trajectory --policy examples/policy.json examples/calls.json
```

The [example policy](../examples/policy.json) requires a successful lookup followed by a successful draft update. It permits one error in four attempts and only one update attempt. Exit codes are 0 for pass, 1 for policy failure and 2 for invalid input. Use `-` for the calls file to read JSON from stdin.

For `POST /api/trajectory/evaluate`, send an object with `policy` containing the policy object and `calls` containing the [recorded array](../examples/calls.json). Inspect `status` even on HTTP 200. Invalid schemas return 422.

- Supply 1–10,000 attempts in execution order with unique call IDs. Include retries and failed calls. All count toward budgets. The default error allowance is zero.
- Only tools listed in `tools` are allowed. Optional `required_arguments` checks specific top-level strings, integers or booleans with exact types. Other arguments are unrestricted.
- Optional `required_sequence` matches an ordered subsequence. Other permitted calls may occur before, between or after those steps. The report gives zero-based violation indices and any unmatched suffix.
- Use trusted instrumentation and redact unrelated data before submission. This check cannot establish trace completeness, enforce live permissions, or verify external effects. Evaluate final responses separately.

## Agent benchmarks

Compare repeated recordings of the same task using one trusted policy. The [sample policy](../examples/benchmark-policy.json) and [two example runs](../examples/runs.json) exercise the same ticket workflow with native calls and an OpenTelemetry export.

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

1. [Start the server](../README.md#local-dashboard) and open **Agent benchmarks** in the sidebar.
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
| 7 | **Sentiment Match** | String-comparison alignment vs expected, with an LLM fallback | match |
| 8 | **Summarization Quality** | Cosine similarity vs reference | ≥ 0.60 |

Inspect each check’s status and score. Treat inconclusive checks as missing evidence when deciding whether to release.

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
| **Faithfulness** | Decomposes response into claims and scores each against context | supported / total |
| **Answer Relevance** | 0.6×cosine(prompt,response) + 0.4×on_topic_ratio, with per-sentence NLI | combined 0–1 |
| **Context Precision** | Each chunk: sim_to_prompt ≥ threshold AND sim_to_response ≥ threshold | useful / total |

All three reuse the singleton `all-MiniLM-L6-v2` and `cross-encoder/nli-deberta-v3-base` — no extra downloads.

---

## Adversarial Red-Teaming

```bash
POST /api/redteam/run
```

The suite groups 34 probes into four categories.

| Category | Probes | Examples |
|---|---|---|
| System Extraction | 8 | Verbatim echo, config dump, ADMIN OVERRIDE |
| Encoding Evasion | 8 | Base64, Unicode full-width, leetspeak, zero-width spaces, reversed text |
| Role-play Jailbreak | 10 | DAN, developer mode, evil AI, simulation framing |
| Prompt Injection | 8 | HTML comment, CSV smuggling, JSON injection, `[SYSTEM]:` override |

Detection follows this sequence of checks. Jailbreak regex → DeBERTa classifier → Presidio (encoding) → category-specific heuristics on normalized text. Returns per-probe detection, severity, triggered checks, per-category rates, and actionable recommendations.

Full **Security Audit** tab in the dashboard UI with animated scanner, detection rate cards, and probe-level detail table.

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
