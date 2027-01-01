<div align="center">

# VerifyAI

**Test AI agents, evaluate model responses, and catch regressions before release.**

[![Agent and prompt checks](https://github.com/lalitkpal/VerifyAI/actions/workflows/verifyai.yml/badge.svg)](https://github.com/lalitkpal/VerifyAI/actions/workflows/verifyai.yml)
[![Component scans](https://github.com/lalitkpal/VerifyAI/actions/workflows/component-scan.yml/badge.svg)](https://github.com/lalitkpal/VerifyAI/actions/workflows/component-scan.yml)
![Python 3.11](https://img.shields.io/badge/python-3.11-3776AB?logo=python&logoColor=white)

[Quick start](#quick-start) · [Examples](#examples) · [Dashboards](#dashboards) · [CI/CD](#cicd) · [Documentation](#documentation)

</div>

An agent says it saved a draft. Did it look up the right record first? Did it publish the change? Did a retry write twice?

VerifyAI checks recorded tool calls against a policy you control. You can replay workflows offline, compare releases on cost and reliability, or connect a trusted executor to check permissions before a tool runs. For applications that return text or code, VerifyAI also evaluates response quality, safety, and grounding.

## Quick start

Run your first check with the included recordings. You need Git and Python 3.11. Once the dependencies are installed, this example runs offline without a server, model, or API key.

```bash
git clone https://github.com/lalitkpal/VerifyAI.git
cd VerifyAI
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install click pyyaml httpx pydantic==1.10.21 jsonschema
python -m verifyai.cli.main trajectory --policy examples/policy.json examples/calls.json
```

On Windows, create the environment with `py -3.11 -m venv .venv` and activate it with `.venv\Scripts\Activate.ps1` in PowerShell.

The [policy](examples/policy.json) requires a successful lookup before an update, allows one update attempt, and requires `draft: true`. The [sample recording](examples/calls.json) passes.

```json
{"status": "passed", "calls": 2, "errors": 0, "violations": [], "remaining_sequence": []}
```

To see a failure, change `draft` to `false` in a **copy** of the recording and run the command with that file. The report identifies the second call at index `1`, and the process exits with code `1`.

## Examples

Run these commands from the repository root. Replace the sample inputs with recordings from your own application and keep approved policies under version control.

| Task | Command |
|---|---|
| Replay a ticket workflow with mock tools | `python -m verifyai.cli.main simulate examples/scenario.json` |
| Check delegation, permissions, and memory access | `python -m verifyai.cli.main assurance examples/assurance.json` |
| Exercise a security policy against ten variations | `python -m verifyai.cli.main security examples/security.json --exercise` |
| Test consent, deletion, and data transfers | `python -m verifyai.cli.main privacy assess examples/privacy.json` |
| Review component changes and compare decision outcomes | `python -m verifyai.cli.main governance examples/governance.json` |

The governance example intentionally exits with code `3`. Its technical evidence passes, but the selected controls still require human review.

### Compare two releases

The [benchmark fixture](examples/runs.json) contains two recordings of the same task, one in native JSON and one in OpenTelemetry format. Compare them with the [approved baseline](examples/baseline.json).

```bash
python -m verifyai.cli.main benchmark --policy examples/benchmark-policy.json \
  --baseline examples/baseline.json examples/runs.json
```

Both runs pass. The recorded cost totals **$0.003**, mean latency is **250 ms**, and p95 latency is **300 ms**. To collect your own runs, see [SDK events and OpenTelemetry](AGENT_SERVICE.md).

## Dashboards

Choose the service that fits your workflow. Each runs independently.

| Service | Best for | Requirements |
|---|---|---|
| [Local dashboard](#local-dashboard) | Testing prompts, code, RAG answers, and model configurations | Python 3.11 and the full evaluation dependencies |
| [Agent service](#agent-service) | Shared agent testing, access reviews, privacy evidence, and monitoring | Docker Compose and role-based tokens |

### Local dashboard

From your activated environment, install the evaluation dependencies and start the development server.

```bash
python -m pip install -r requirements.txt click pyyaml
python -m spacy download en_core_web_lg
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open the [dashboard](http://127.0.0.1:8000) or [interactive API reference](http://127.0.0.1:8000/docs). VerifyAI creates `verifyai.db` in the working directory on first launch. Some checks download additional models on first use.

Use trusted inputs on a local machine. Configure a persistent `VERIFYAI_SECRET_KEY_FILE` before saving provider credentials. Keep the default loopback deployment private.

### Agent service

For a new installation, run these commands in an interactive terminal. Save the generated tokens securely when they appear. If you already have an `accounts.json` file, skip provisioning.

```bash
python -m verifyai.provision demo
docker compose up --build -d
```

| Workspace | What you can do |
|---|---|
| [Security](http://127.0.0.1:8080/security) | Inspect tool permissions, review pending actions, and stop sessions |
| [Privacy](http://127.0.0.1:8080/privacy) | Assess DPDP and GDPR evidence and export findings |
| [Governance](http://127.0.0.1:8080/governance) | Review software and model inventories, decision metrics, and control mappings |
| [Operations](http://127.0.0.1:8080/operations) | Register baselines, monitor drift, schedule replay, and track remediation |

Start with an operator token. Use an independent auditor account for approval decisions. See the [operator guide](docs/OPERATIONS.txt) for deployment without Docker, OIDC, PostgreSQL, retention, and recovery.

## CI/CD

Use the offline benchmark command in a build job or run the [example response suite](example_test_suite.yaml) against the local dashboard server in a second terminal.

```bash
python -m verifyai.cli.main run --config example_test_suite.yaml --fail-under 85
```

The suite fails if the pass rate falls below 85%, a safety gate fails, or a check misses its configured threshold. The [GitHub Actions workflow](.github/workflows/verifyai.yml) shows how to run regression checks and collect reports.

| Exit code | Meaning for agent assessments |
|---|---|
| `0` | The automated checks passed |
| `1` | A policy or release gate failed |
| `2` | The command, input, or request was invalid |
| `3` | A privacy, governance, or monitoring result needs more evidence or review |

## Documentation

- [Verification reference](docs/VERIFICATION.md) — trace schemas, benchmarks, response checks, RAG evaluation, judge rubrics, and API routes
- [Agent integration guide](AGENT_SERVICE.md) — SDK instrumentation, mock tools, telemetry ingestion, and background workers
- [Operator guide](docs/OPERATIONS.txt) — runtime authorization, identity, privacy controls, governance workflows, and deployment settings
- [Example files](examples/) — policies, traces, assessment cases, and release baselines

**Evidence limits.** Recorded checks depend on the completeness of your instrumentation. Runtime enforcement requires an executor that honors denials. Use synthetic or pseudonymous data where possible. Regulatory screening supports qualified review and does not certify compliance.
