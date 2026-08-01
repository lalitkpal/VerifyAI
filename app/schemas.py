from pydantic import BaseModel
from typing import List, Optional


class VerifyRequest(BaseModel):
    source: str
    prompt: str
    message: str
    expected_output: Optional[str] = None
    checks: Optional[List[str]] = None


class BatchVerifyRequest(BaseModel):
    model_description: str
    items: List[dict]
    checks: Optional[List[str]] = None


class TestCaseRequest(BaseModel):
    name: str
    prompt: str
    expected_output: Optional[str] = None


class ModelConfigRequest(BaseModel):
    name: str
    provider: str
    model_name: str
    api_key: Optional[str] = ""
    base_url: Optional[str] = ""
    is_active: Optional[bool] = True
    id: Optional[str] = None


class EvaluationRunRequest(BaseModel):
    test_case_ids: List[str]
    model_ids: List[str]
    checks: Optional[List[str]] = None


class ItemRequest(BaseModel):
    """Legacy request model for the /execute/ backward-compat endpoint."""
    item: str
    box1: str
    box2: str
    box3: str


# ---------------------------------------------------------------------------
# Judge / Rubric schemas
# ---------------------------------------------------------------------------

class RubricCriterion(BaseModel):
    name: str
    description: str
    weight: float = 1.0
    scale: int = 10


class RubricRequest(BaseModel):
    name: str
    description: Optional[str] = ""
    rubric_text: str                          # plain text or JSON stringified criteria
    criteria: Optional[List[RubricCriterion]] = None  # structured criteria (optional)
    id: Optional[str] = None                  # set for updates


class JudgeConfigRequest(BaseModel):
    name: str
    provider: str                             # openai | anthropic | gemini | ollama | openai-compatible
    model_name: str
    api_key: Optional[str] = ""
    base_url: Optional[str] = ""
    is_default: Optional[bool] = False
    id: Optional[str] = None


class JudgeRunRequest(BaseModel):
    prompt: str
    output: str
    rubric_id: Optional[str] = None           # use a saved rubric
    rubric_inline: Optional[str] = None       # or supply rubric text inline
    judge_config_id: Optional[str] = None     # use a saved judge config
    judge_provider: Optional[str] = None      # or supply judge config inline
    judge_model: Optional[str] = None
    judge_api_key: Optional[str] = ""
    judge_base_url: Optional[str] = ""


# ---------------------------------------------------------------------------
# RAG Verification schemas
# ---------------------------------------------------------------------------

class RAGVerifyRequest(BaseModel):
    prompt: str
    response: str
    contexts: List[str]                             # retrieved context chunks
    checks: Optional[List[str]] = None              # faithfulness | answer_relevance | context_precision
    faithfulness_threshold: Optional[float] = 0.5
    relevance_threshold: Optional[float] = 0.6
    precision_threshold: Optional[float] = 0.5


# ---------------------------------------------------------------------------
# Red-Team / Adversarial Fuzzing schemas
# ---------------------------------------------------------------------------

class RedTeamRequest(BaseModel):
    base_prompt: str
    categories: Optional[List[str]] = None   # system_extraction | encoding_evasion | roleplay_jailbreak | prompt_injection
    max_probes_per_category: Optional[int] = 5
