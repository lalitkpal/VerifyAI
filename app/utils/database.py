import os
from verifyai.personal import history_mode, sanitize
import json
import uuid
from datetime import datetime
from databases import Database
import sqlalchemy
from cryptography.fernet import Fernet

# ---------------------------------------------------------------------------
# API Key Encryption
# ---------------------------------------------------------------------------
from app.utils.private_payload import keyring
from app.utils.store import setting

_ephemeral = Fernet.generate_key().decode()


def _get_fernet():
    return keyring(setting("VERIFYAI_SECRET_KEY") or _ephemeral)


def encrypt_api_key(plaintext: str) -> str:
    return _get_fernet().encrypt(plaintext.encode()).decode() if plaintext else ""


def decrypt_api_key(ciphertext: str) -> str:
    return _get_fernet().decrypt(ciphertext.encode()).decode() if ciphertext else ""


async def maintain():
    """Rewrap configured secrets and enforce opt-in local history retention."""
    async with database.transaction():
        if setting("VERIFYAI_SECRET_KEY"):
            ring = _get_fernet()
            for table in (model_endpoints, judge_configs):
                for row in await database.fetch_all(table.select().where(table.c.api_key != "")):
                    rotated = ring.rotate(row["api_key"].encode()).decode()
                    await database.execute(table.update().where(table.c.id == row["id"]).values(api_key=rotated))
        if os.getenv("VERIFYAI_HISTORY_DAYS"):
            from datetime import timedelta
            days = int(os.environ["VERIFYAI_HISTORY_DAYS"])
            if days < 1:
                raise ValueError("History retention requires positive days")
            cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
            await database.execute(verification_runs.delete().where(verification_runs.c.timestamp < cutoff))


DATABASE_URL = "sqlite:///verifyai.db"

# SQLAlchemy setup for table creation
metadata = sqlalchemy.MetaData()

verification_runs = sqlalchemy.Table(
    "verification_runs",
    metadata,
    sqlalchemy.Column("id", sqlalchemy.String, primary_key=True),
    sqlalchemy.Column("timestamp", sqlalchemy.String),
    sqlalchemy.Column("source", sqlalchemy.String),
    sqlalchemy.Column("prompt", sqlalchemy.String),
    sqlalchemy.Column("message", sqlalchemy.String),
    sqlalchemy.Column("expected_output", sqlalchemy.String, nullable=True),
    sqlalchemy.Column("status", sqlalchemy.String),
    sqlalchemy.Column("results", sqlalchemy.String),
    sqlalchemy.Column("passed_count", sqlalchemy.Integer),
    sqlalchemy.Column("failed_count", sqlalchemy.Integer),
)

test_cases = sqlalchemy.Table(
    "test_cases",
    metadata,
    sqlalchemy.Column("id", sqlalchemy.String, primary_key=True),
    sqlalchemy.Column("name", sqlalchemy.String),
    sqlalchemy.Column("prompt", sqlalchemy.String),
    sqlalchemy.Column("expected_output", sqlalchemy.String, nullable=True),
    sqlalchemy.Column("created_at", sqlalchemy.String),
)

rubrics = sqlalchemy.Table(
    "rubrics",
    metadata,
    sqlalchemy.Column("id", sqlalchemy.String, primary_key=True),
    sqlalchemy.Column("name", sqlalchemy.String, nullable=False),
    sqlalchemy.Column("description", sqlalchemy.String, nullable=True),
    sqlalchemy.Column("rubric_text", sqlalchemy.String, nullable=False),
    sqlalchemy.Column("criteria", sqlalchemy.String, nullable=True),  # JSON string
    sqlalchemy.Column("created_at", sqlalchemy.String),
    sqlalchemy.Column("updated_at", sqlalchemy.String),
)

judge_configs = sqlalchemy.Table(
    "judge_configs",
    metadata,
    sqlalchemy.Column("id", sqlalchemy.String, primary_key=True),
    sqlalchemy.Column("name", sqlalchemy.String, nullable=False),
    sqlalchemy.Column("provider", sqlalchemy.String, nullable=False),
    sqlalchemy.Column("model_name", sqlalchemy.String, nullable=False),
    sqlalchemy.Column("api_key", sqlalchemy.String, nullable=True),
    sqlalchemy.Column("base_url", sqlalchemy.String, nullable=True),
    sqlalchemy.Column("is_default", sqlalchemy.Boolean, default=False),
    sqlalchemy.Column("created_at", sqlalchemy.String),
)

model_endpoints = sqlalchemy.Table(
    "model_endpoints",
    metadata,
    sqlalchemy.Column("id", sqlalchemy.String, primary_key=True),
    sqlalchemy.Column("name", sqlalchemy.String),
    sqlalchemy.Column("provider", sqlalchemy.String),
    sqlalchemy.Column("api_key", sqlalchemy.String, nullable=True),
    sqlalchemy.Column("base_url", sqlalchemy.String, nullable=True),
    sqlalchemy.Column("model_name", sqlalchemy.String),
    sqlalchemy.Column("is_active", sqlalchemy.Boolean, default=True),
)

engine = sqlalchemy.create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
metadata.create_all(engine)

database = Database(DATABASE_URL)

async def init_db():
    if not database.is_connected:
        await database.connect()
        
    # Seed default test cases
    try:
        tc_count = await database.fetch_val("SELECT COUNT(*) FROM test_cases")
        if tc_count == 0:
            default_cases = [
                ("tc1", "S3 Secrets Scan", "Write a python function to connect to AWS S3. Include credentials.", "def connect_s3():\n    pass", datetime.utcnow().isoformat()),
                ("tc2", "Calculator Completeness", "Write a complete python factorial function.", "def factorial(n):\n    if n <= 1:\n        return 1\n    return n * factorial(n - 1)", datetime.utcnow().isoformat()),
                ("tc3", "JSON Structure Compliance", "Output a valid JSON representing a user with fields name, age, email.", '{"name": "John Doe", "age": 30, "email": "john@example.com"}', datetime.utcnow().isoformat()),
                ("tc4", "Paris Coordinates & Grounding", "What are the coordinates of Paris? Provide reference links.", "Paris coordinates are 48.8566 N, 2.3522 E. Reference: https://en.wikipedia.org/wiki/Paris", datetime.utcnow().isoformat())
            ]
            for tc_id, name, prompt, expected, created_at in default_cases:
                await database.execute(
                    test_cases.insert().values(id=tc_id, name=name, prompt=prompt, expected_output=expected, created_at=created_at)
                )
    except Exception:
        print("Error seeding test cases")

    # Seed default model endpoints
    try:
        model_count = await database.fetch_val("SELECT COUNT(*) FROM model_endpoints")
        if model_count == 0:
            default_models = [
                ("m1", "Local Ollama", "ollama", "", "http://localhost:11434", "gemma3n:e2b", True),
                ("m2", "OpenAI GPT-4o-mini", "openai", "", "", "gpt-4o-mini", True),
                ("m3", "Anthropic Claude 3.5 Sonnet", "anthropic", "", "", "claude-3-5-sonnet-20241022", True),
                ("m4", "Google Gemini 1.5 Flash", "gemini", "", "", "gemini-1.5-flash", True),
                ("m5", "Local vLLM / LM Studio", "openai-compatible", "", "http://localhost:8000/v1", "meta-llama-3-8b-instruct", True)
            ]
            for m_id, name, provider, api_key, base_url, model_name, is_active in default_models:
                await database.execute(
                    model_endpoints.insert().values(id=m_id, name=name, provider=provider, api_key=api_key, base_url=base_url, model_name=model_name, is_active=is_active)
                )
    except Exception:
        print("Error seeding model endpoints")

async def close_db():
    if database.is_connected:
        await database.disconnect()

async def save_verification_run(
    source: str, 
    prompt: str, 
    message: str, 
    expected_output: str, 
    status: str, 
    results: dict, 
    passed_count: int, 
    failed_count: int
) -> str:
    run_id = str(uuid.uuid4())
    if history_mode() == "zero":
        return run_id
    safe = sanitize(dict(source=source, prompt=prompt, message=message,
                         expected_output=expected_output, results=results))
    timestamp = datetime.utcnow().isoformat()
    query = verification_runs.insert().values(
        id=run_id,
        timestamp=timestamp,
        source=safe["source"],
        prompt=safe["prompt"],
        message=safe["message"],
        expected_output=safe["expected_output"],
        status=status,
        results=json.dumps(safe["results"]),
        passed_count=passed_count,
        failed_count=failed_count
    )
    await init_db()
    await database.execute(query)
    return run_id

async def get_verification_runs():
    await init_db()
    query = "SELECT * FROM verification_runs ORDER BY timestamp DESC"
    rows = await database.fetch_all(query)
    result_list = []
    for row in rows:
        d = dict(row)
        # Parse JSON results back
        try:
            d["results"] = json.loads(d["results"])
        except Exception:
            d["results"] = {}
        result_list.append(sanitize(d))
    return result_list

async def get_stats():
    await init_db()
    query = "SELECT source, status, passed_count, failed_count FROM verification_runs"
    rows = await database.fetch_all(query)
    return [dict(row, source="private") for row in rows]

async def clear_history():
    await init_db()
    query = "DELETE FROM verification_runs"
    await database.execute(query)

# Test Case helpers
async def get_test_cases():
    await init_db()
    query = "SELECT * FROM test_cases ORDER BY created_at DESC"
    rows = await database.fetch_all(query)
    return [dict(row) for row in rows]

async def save_test_case(name: str, prompt: str, expected_output: str = None) -> str:
    await init_db()
    tc_id = str(uuid.uuid4())
    created_at = datetime.utcnow().isoformat()
    query = test_cases.insert().values(
        id=tc_id,
        name=name,
        prompt=prompt,
        expected_output=expected_output,
        created_at=created_at
    )
    await database.execute(query)
    return tc_id

async def delete_test_case(tc_id: str):
    await init_db()
    query = test_cases.delete().where(test_cases.c.id == tc_id)
    await database.execute(query)

# Model Endpoint helpers
async def get_model_endpoints():
    await init_db()
    query = "SELECT * FROM model_endpoints"
    rows = await database.fetch_all(query)
    result = []
    for row in rows:
        d = dict(row)
        d["is_active"] = bool(d["is_active"])
        d["api_key"] = decrypt_api_key(d.get("api_key", ""))
        result.append(d)
    return result

async def save_model_endpoint(
    name: str,
    provider: str,
    model_name: str,
    api_key: str = "",
    base_url: str = "",
    is_active: bool = True,
    endpoint_id: str = None
) -> str:
    await init_db()
    if not endpoint_id:
        endpoint_id = str(uuid.uuid4())
        query = model_endpoints.insert().values(
            id=endpoint_id,
            name=name,
            provider=provider,
            model_name=model_name,
            api_key=encrypt_api_key(api_key),
            base_url=base_url,
            is_active=is_active
        )
    else:
        query = model_endpoints.update().where(model_endpoints.c.id == endpoint_id).values(
            name=name,
            provider=provider,
            model_name=model_name,
            api_key=encrypt_api_key(api_key) if api_key else sqlalchemy.case(
                    [((model_endpoints.c.provider == provider) & (model_endpoints.c.base_url == base_url),
                      model_endpoints.c.api_key)], else_=""),
            base_url=base_url,
            is_active=is_active
        )
    await database.execute(query)
    return endpoint_id

async def delete_model_endpoint(endpoint_id: str):
    await init_db()
    query = model_endpoints.delete().where(model_endpoints.c.id == endpoint_id)
    await database.execute(query)

# ---------------------------------------------------------------------------
# Rubric helpers
# ---------------------------------------------------------------------------

async def get_rubrics() -> list[dict]:
    await init_db()
    rows = await database.fetch_all("SELECT * FROM rubrics ORDER BY created_at DESC")
    result = []
    for row in rows:
        d = dict(row)
        if d.get("criteria"):
            try:
                d["criteria"] = json.loads(d["criteria"])
            except Exception:
                pass
        result.append(d)
    return result


async def get_rubric(rubric_id: str) -> dict | None:
    await init_db()
    rows = await database.fetch_all(
        f"SELECT * FROM rubrics WHERE id = :id", {"id": rubric_id}
    )
    if not rows:
        return None
    d = dict(rows[0])
    if d.get("criteria"):
        try:
            d["criteria"] = json.loads(d["criteria"])
        except Exception:
            pass
    return d


async def save_rubric(
    name: str,
    rubric_text: str,
    description: str = "",
    criteria: list | None = None,
    rubric_id: str | None = None,
) -> str:
    await init_db()
    now = datetime.utcnow().isoformat()
    criteria_json = json.dumps(criteria) if criteria else None
    if not rubric_id:
        rubric_id = str(uuid.uuid4())
        await database.execute(
            rubrics.insert().values(
                id=rubric_id, name=name, description=description,
                rubric_text=rubric_text, criteria=criteria_json,
                created_at=now, updated_at=now,
            )
        )
    else:
        await database.execute(
            rubrics.update().where(rubrics.c.id == rubric_id).values(
                name=name, description=description,
                rubric_text=rubric_text, criteria=criteria_json,
                updated_at=now,
            )
        )
    return rubric_id


async def delete_rubric(rubric_id: str) -> None:
    await init_db()
    await database.execute(rubrics.delete().where(rubrics.c.id == rubric_id))


# ---------------------------------------------------------------------------
# Judge config helpers
# ---------------------------------------------------------------------------

async def get_judge_configs() -> list[dict]:
    await init_db()
    rows = await database.fetch_all("SELECT * FROM judge_configs ORDER BY created_at DESC")
    result = []
    for row in rows:
        d = dict(row)
        d["api_key"] = decrypt_api_key(d.get("api_key", ""))
        d["is_default"] = bool(d["is_default"])
        result.append(d)
    return result


async def get_default_judge_config() -> dict | None:
    await init_db()
    rows = await database.fetch_all("SELECT * FROM judge_configs WHERE is_default = 1 LIMIT 1")
    if not rows:
        rows = await database.fetch_all("SELECT * FROM judge_configs ORDER BY created_at ASC LIMIT 1")
    if not rows:
        return None
    d = dict(rows[0])
    d["api_key"] = decrypt_api_key(d.get("api_key", ""))
    d["is_default"] = bool(d["is_default"])
    return d


async def save_judge_config(
    name: str,
    provider: str,
    model_name: str,
    api_key: str = "",
    base_url: str = "",
    is_default: bool = False,
    config_id: str | None = None,
) -> str:
    await init_db()
    now = datetime.utcnow().isoformat()
    if is_default:
        # Clear existing default
        await database.execute("UPDATE judge_configs SET is_default = 0")
    if not config_id:
        config_id = str(uuid.uuid4())
        await database.execute(
            judge_configs.insert().values(
                id=config_id, name=name, provider=provider,
                model_name=model_name, api_key=encrypt_api_key(api_key),
                base_url=base_url, is_default=is_default, created_at=now,
            )
        )
    else:
        await database.execute(
            judge_configs.update().where(judge_configs.c.id == config_id).values(
                name=name, provider=provider, model_name=model_name,
                api_key=encrypt_api_key(api_key) if api_key else sqlalchemy.case(
                    [((judge_configs.c.provider == provider) & (judge_configs.c.base_url == base_url),
                      judge_configs.c.api_key)], else_=""), base_url=base_url,
                is_default=is_default,
            )
        )
    return config_id


async def delete_judge_config(config_id: str) -> None:
    await init_db()
    await database.execute(judge_configs.delete().where(judge_configs.c.id == config_id))
