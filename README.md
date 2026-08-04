# VerifyAI | AI & Coding Agent Verification Harness

VerifyAI is a verification harness for testing, auditing, and evaluating responses from AI assistants and coding agents. It runs responses through a configurable battery of quality, safety, and faithfulness checks — and includes a multi-model evaluation suite, LLM-as-a-Judge with custom rubrics, RAG verification, adversarial red-teaming, and a native CLI for CI/CD integration.

---

## Features at a Glance

| Capability | Description |
|---|---|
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
# or
pip install -r requirements.txt && pip install click pyyaml
```

### Commands

```bash
verifyai init                                         # scaffold test_suite.yaml
verifyai run --config test_suite.yaml --fail-under 85 # run suite, exit 1 on failure
verifyai run -c suite.yaml --output json              # machine-readable for CI
verifyai report --server http://localhost:8000         # print server stats
verifyai redteam --prompt "You are a..." --fail-under 80  # standalone red-team
```

### Exit Code Logic

The CLI exits non-zero if **any** of:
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
│   ├── main.py                      # ~60-line app factory (mounts 9 routers)
│   ├── schemas.py                   # All Pydantic request models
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
├── verifyai/cli/
│   ├── main.py                      # Click CLI (init, run, report, redteam)
│   └── config.py                    # YAML config schema + loader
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
pip install -r requirements.txt
```

> **Note:** `sentence-transformers` pulls in `torch` (~120 MB). ML models are loaded once on first use and cached for the server lifetime.

### 3. Environment variables

```bash
# Required for persistent API key encryption
export VERIFYAI_SECRET_KEY="<fernet-key>"   # generate: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

# Optional: cloud model evaluation
export OPENAI_API_KEY="sk-..."
export ANTHROPIC_API_KEY="sk-ant-..."
export GEMINI_API_KEY="..."

# Optional: ARQ job queue (defaults to in-process asyncio without Redis)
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
PYTHONPATH=. pytest tests/ -v
```

---

## Security Notes

- API keys are encrypted at rest using [Fernet](https://cryptography.io/en/latest/fernet/) symmetric encryption.
- Set `VERIFYAI_SECRET_KEY` to persist encrypted keys across restarts.
- Code blocks are executed inside a RestrictedPython sandbox with a 3-second thread timeout — no filesystem or network access.
- The red-team engine runs probes through the safety pipeline locally; no adversarial content is sent to external APIs.
