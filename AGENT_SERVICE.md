# Agent workflows and deployment

The local dashboard runs under `app.main`. Use it for development with trusted data. For shared environments, the separate `app.agent_service` entry point exposes agent APIs only. See [the operator guide](docs/OPERATIONS.txt) for the security center, gateway, roles, retention and deployment options. It does not serve the legacy dashboard, model credentials or local verification database.

## Replay a scenario

From the repository root with the [CLI dependencies](README.md#quick-start) installed, run

```sh
python -m verifyai.cli.main simulate examples/scenario.json
python -m verifyai.cli.main benchmark --policy examples/benchmark-policy.json --k 2 examples/runs.json
```

The [scenario](examples/scenario.json) looks up and resolves a ticket. Its mocks consume exact JSON argument matches in order per tool. Unknown, mismatched or unused invocations raise input errors. Failed invocations consume time and cost but leave state unchanged. The simulator assigns zero-based string call IDs, applies fixture changes to local state and evaluates the final state against the policy. Submit the same file to `POST /api/trajectory/simulate` for a JSON report.

For an agent test, instantiate `MockTools(scenario.mocks, scenario.initial)` from [verifyai.scenario](verifyai/scenario.py) and register wrappers that call `tools.invoke(name, arguments, agent)`. The result includes status and response. Inspect `tools.calls`, `tools.state`, `tools.cost` and `tools.elapsed` after the run. The built-in replay follows scripted steps and makes no external calls. It does not run an LLM.

## Record SDK events

Each run can provide `framework` and `events` instead of `calls`. Include the run ID, duration, cost and required evidence as usual. Use one recorder per run. Example for a LangGraph stream with tool events enabled

```python
from verifyai.adapters import Recorder

async def record_tools(graph, inputs):
    recorder = Recorder("langgraph")
    async for event in graph.astream_events(inputs, version="v2"):
        if event["event"] in {"on_tool_start", "on_tool_end", "on_tool_error"}:
            recorder.record(event)
    return recorder.calls()
```

| Framework | Input to record |
|---|---|
| `langgraph` | Tool starts with run_id, name and data.input, paired with tool ends or errors. Supply object arguments. The agent defaults to metadata.langgraph_node. |
| `crewai` | Tool usage finished or error events with type, id, tool_name, tool_args and optional agent_role. Use JSON objects or JSON-encoded objects for arguments. |
| `autogen` | ToolCallRequestEvent and matching ToolCallExecutionEvent messages. Request source identifies the agent. |
| `openai` | Completed function spans from the Agents SDK with id and span_data containing type, name and input. Feed these from a span-end callback. |

Pass serialized dictionaries, Pydantic events with model_dump, or OpenAI spans with export. Use `record(event, agent="editor")` when the event omits role metadata. The adapters only translate the specified event shapes. They do not subscribe to SDKs automatically or infer handoffs from arbitrary agent messages. Keep the agent name consistent with team roles. See [event fixtures](tests/test_trajectory_platform.py) for complete examples.

## Reliability and workflow checks

Set the top-level benchmark field `k`, CLI option `--k`, or dashboard group size to an integer between 1 and the run count. The default is 1.

- `pass_at_k` estimates the chance of at least one success and `pass_all_k` estimates all successes in k draws without replacement from the sample.
- `wilson_95` is the 95% Wilson interval for single-run pass probability. Use comparable independent attempts. Repeated copies of a recording do not establish reliability.
- `modal_trace_fraction` measures how often the most common sequence of agent, tool and status appears. It ignores arguments and final answers.

Optional `policy.controls` and run-level `evidence` work with the CLI and both APIs. The [example](examples/scenario.json) shows their placement.

| Controls | Required evidence |
|---|---|
| approval_tools and reviewers | One approved decision per protected call ID from a listed reviewer different from the acting agent. before_index is the zero-based position of the next call when approval was recorded. A late, missing, duplicated or denied decision fails. |
| require_completion | state must be completed. Running, cancelled, blocked or missing state fails. |
| max_checkpoint_gap_ms | Ordered elapsed checkpoints_ms with no gap above the limit, including start and finish. Supply end-to-end latency for long-running workflows. |
| forbid_delegation_cycles | Requires team. Any successful return to an earlier role fails. Leave off for workflows that intentionally hand back control. |
| consensus_topics | For every listed topic, provide decisions with agent, topic and choice. At least two distinct agents must agree and no choices may conflict. |

These are checks on submitted evidence. Use an independent recorder for approval identities and timing. They do not pause execution for a reviewer, prove approval authenticity or establish the cause of a stalled run.

## Run the isolated service

Create bootstrap accounts in a private interactive terminal. Store tokens in your secret manager when displayed. The command creates a new accounts.json containing token digests and refuses to overwrite an existing file.

```sh
python -m verifyai.provision team_a
docker compose up --build -d --scale worker=2
```

The Compose API listens on loopback port 8080. The worker processes share a local SQLite volume with the API. For a local process deployment, install the packages listed in the Dockerfile. Set `VERIFYAI_ACCOUNTS` to the absolute accounts file path and `VERIFYAI_DATA` to the same private directory for all processes. Run `python -m uvicorn app.agent_service:app --port 8080` and, in another terminal, `python -m app.agent_service`.

Send a bearer token in the Authorization header on every request. Each account has one actor, one lowercase tenant slug and one role. The server selects the database from the account. There is no client-selected tenant. Generate additional accounts with `--file` and merge their digest entries into the mounted file. Assign individual actor labels before sharing access. Remove old entries to revoke credentials. Keep the file readable by container UID 10001 and restrict write access to administrators. Recreate containers after replacing the bind-mounted file.

| Role | Access |
|---|---|
| viewer | Read saved reports, job status and evidence exports |
| operator | Viewer access plus evaluations, simulations, history writes, trace ingestion and job submissions |
| auditor | Viewer access plus audit listing, security reports, review decisions, incident resolution and session stops |
| agent | Request authorization for actions in sessions assigned to the actor |
| collector | Submit OTLP tool spans only |

### Capture live spans

Configure an exporter or collector for OTLP/HTTP JSON with a bearer header at `POST /v1/traces`. Binary protobuf and compressed payloads are unsupported. The receiver groups execute_tool spans by trace ID across batches, deduplicates span IDs and uses the [tool attributes](docs/VERIFICATION.md#opentelemetry-input). It ignores unrelated spans. After export has flushed, evaluate a trace with `POST /api/captures/{traceId}/evaluate?suite=tickets` and a JSON body containing `policy` and `run`. The run supplies id, cost_microusd and any other evidence. Omit calls and otlp. The server calculates tool duration unless latency_ms is supplied. A successful evaluation creates a history report. Re-evaluating creates another report.

New tool attempts and queued benchmark inputs are encrypted. Use a shared VERIFYAI_PAYLOAD_KEY_FILE on every host. Set VERIFYAI_TRACE_MODE=metadata to discard arguments. See [privacy configuration](docs/OPERATIONS.txt). It removes spans older than 24 hours on the next ingestion or lookup. Redact unrelated sensitive attributes before export. The receiver cannot determine whether a trace is complete.

### Queue, audit and export

Submit a [benchmark body](docs/VERIFICATION.md#agent-benchmarks) to `POST /api/tasks?suite=tickets`. Poll `GET /api/tasks/{id}` for queued, running, completed or failed. On completion, use the report ID in `GET /api/evidence/{report}` for a JSON download containing the tenant, policy fingerprint, results, tool trace, recorded review metadata and report audit entries. `GET /api/audit?limit=100&offset=0` lists report saves, exports, trace receipts, queue submissions and failures. Audit sealing is optional. Configure it before writing the first audit row.

Workers claim jobs for ten minutes. A crashed worker's lease can be reclaimed up to three total execution attempts. Only the current claimant can commit the result. Terminal jobs clear the queued payload. Failed evaluations still create a completed job with a failed policy status. Inspect both statuses.

The default SQLite deployment supports multiple worker processes on one host. Use a private volume and backups, TLS termination and request size limits before exposing the service. PostgreSQL and external bearer token validation are optional. Schedule retention separately and protect data at rest. The Docker CI smoke test uses an isolated Compose project and disposable accounts.
