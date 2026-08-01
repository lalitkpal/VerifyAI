"""
LLM-as-a-Judge engine (G-Eval style).

Accepts a prompt, model output, and a rubric (plain text or structured JSON
criteria) and calls a configurable judge model to return structured evaluation
results with per-criterion scores and reasoning chains.
"""
from __future__ import annotations

import json
import re
from typing import Any

# ---------------------------------------------------------------------------
# Rubric normalisation
# ---------------------------------------------------------------------------

def _normalise_rubric(rubric: str | dict | list) -> list[dict]:
    """
    Normalise a rubric into a list of criterion dicts:
        [{"name": str, "description": str, "weight": float, "scale": int}]

    Accepts:
    - Plain text  : treated as a single "Overall" criterion
    - JSON string : parsed and normalised
    - dict        : {"criteria": [...]} or a single criterion dict
    - list        : list of criterion dicts
    """
    if isinstance(rubric, str):
        # Try to parse as JSON first
        try:
            parsed = json.loads(rubric)
            return _normalise_rubric(parsed)
        except (json.JSONDecodeError, ValueError):
            # Plain-text rubric — wrap as a single criterion
            return [{"name": "Overall", "description": rubric.strip(), "weight": 1.0, "scale": 10}]

    if isinstance(rubric, dict):
        if "criteria" in rubric:
            return _normalise_rubric(rubric["criteria"])
        # Single criterion dict
        return [{
            "name": rubric.get("name", "Criterion"),
            "description": rubric.get("description", ""),
            "weight": float(rubric.get("weight", 1.0)),
            "scale": int(rubric.get("scale", 10)),
        }]

    if isinstance(rubric, list):
        return [{
            "name": c.get("name", f"Criterion {i+1}"),
            "description": c.get("description", ""),
            "weight": float(c.get("weight", 1.0)),
            "scale": int(c.get("scale", 10)),
        } for i, c in enumerate(rubric)]

    return [{"name": "Overall", "description": str(rubric), "weight": 1.0, "scale": 10}]


# ---------------------------------------------------------------------------
# Prompt builder
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """You are an expert evaluator assessing the quality of AI-generated responses.
You will be given an original prompt, the AI's response, and an evaluation rubric.
Your task is to score the response on each rubric criterion and provide clear reasoning.

IMPORTANT: You MUST respond with valid JSON only. No markdown, no prose outside the JSON object."""

_USER_TEMPLATE = """## Original Prompt
{prompt}

## AI Response to Evaluate
{output}

## Evaluation Rubric
{rubric_text}

## Scoring Instructions
For each criterion below, assign a score from 1 to {scale} where:
- 1 = completely fails the criterion
- {scale} = perfectly satisfies the criterion

Respond ONLY with a JSON object matching this exact schema:
{{
  "criteria_scores": [
    {{
      "name": "<criterion name>",
      "score": <integer 1-{scale}>,
      "reasoning": "<2-3 sentence explanation>"
    }}
  ],
  "overall_score": <float 0.0-1.0, weighted average normalised to [0,1]>,
  "summary": "<1-2 sentence overall assessment>",
  "recommendation": "<pass|warning|fail>"
}}

Criteria to score:
{criteria_list}"""


def _build_prompt(prompt: str, output: str, criteria: list[dict]) -> tuple[str, str]:
    """Return (system_prompt, user_prompt) for the judge model."""
    scale = criteria[0]["scale"] if criteria else 10

    rubric_lines = []
    for c in criteria:
        rubric_lines.append(f"**{c['name']}** (weight {c['weight']}, scale 1-{c['scale']}): {c['description']}")
    rubric_text = "\n".join(rubric_lines)

    criteria_json = json.dumps(
        [{"name": c["name"], "scale": c["scale"]} for c in criteria],
        indent=2,
    )

    user_prompt = _USER_TEMPLATE.format(
        prompt=prompt[:3000],
        output=output[:3000],
        rubric_text=rubric_text,
        scale=scale,
        criteria_list=criteria_json,
    )
    return _SYSTEM_PROMPT, user_prompt


# ---------------------------------------------------------------------------
# Response parser
# ---------------------------------------------------------------------------

def _extract_json(text: str) -> dict:
    """Extract the first JSON object from a model response string."""
    # Try direct parse first
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError:
        pass

    # Try to find JSON block in markdown fences
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        try:
            return json.loads(fence.group(1))
        except json.JSONDecodeError:
            pass

    # Try to extract the first {...} block
    brace = re.search(r"\{.*\}", text, re.DOTALL)
    if brace:
        try:
            return json.loads(brace.group(0))
        except json.JSONDecodeError:
            pass

    raise ValueError(f"Could not extract JSON from judge response: {text[:300]}")


def _parse_judge_response(raw: str, criteria: list[dict]) -> dict:
    """
    Parse and validate the judge model's raw response.
    Falls back to a degraded result if parsing fails.
    """
    try:
        data = _extract_json(raw)

        # Validate/repair criteria_scores
        scores = data.get("criteria_scores", [])
        score_map = {s.get("name", ""): s for s in scores}

        validated_scores = []
        weighted_sum = 0.0
        total_weight = sum(c["weight"] for c in criteria)

        for c in criteria:
            entry = score_map.get(c["name"], {})
            raw_score = float(entry.get("score", c["scale"] / 2))
            normalised = round(raw_score / c["scale"], 4)
            validated_scores.append({
                "name": c["name"],
                "score": raw_score,
                "normalised_score": normalised,
                "reasoning": entry.get("reasoning", "No reasoning provided."),
                "weight": c["weight"],
            })
            weighted_sum += normalised * c["weight"]

        overall = round(weighted_sum / total_weight, 4) if total_weight > 0 else 0.0
        data_overall = float(data.get("overall_score", overall))

        recommendation = str(data.get("recommendation", "")).lower()
        if recommendation not in ("pass", "warning", "fail"):
            recommendation = "pass" if overall >= 0.7 else ("warning" if overall >= 0.4 else "fail")

        return {
            "criteria_scores": validated_scores,
            "overall_score": data_overall,
            "computed_overall": overall,
            "summary": data.get("summary", ""),
            "recommendation": recommendation,
        }

    except Exception as exc:
        return {
            "criteria_scores": [],
            "overall_score": 0.0,
            "computed_overall": 0.0,
            "summary": f"Failed to parse judge response: {exc}",
            "recommendation": "warning",
            "parse_error": str(exc),
            "raw_response": raw[:500],
        }


# ---------------------------------------------------------------------------
# Judge engine
# ---------------------------------------------------------------------------

async def run_judge(
    prompt: str,
    output: str,
    rubric: str | dict | list,
    judge_provider: str,
    judge_model: str,
    judge_api_key: str = "",
    judge_base_url: str = "",
) -> dict:
    """
    Run the LLM-as-a-judge evaluation.

    Args:
        prompt         : The original user prompt sent to the model under test.
        output         : The model's response being evaluated.
        rubric         : Plain text, JSON string, dict, or list of criteria.
        judge_provider : Provider for the judge model (openai, anthropic, gemini,
                         ollama, openai-compatible).
        judge_model    : Model name for the judge (e.g. claude-3-5-sonnet-20241022).
        judge_api_key  : API key for the judge model provider.
        judge_base_url : Base URL override for the judge model provider.

    Returns:
        A result dict with: status, message, score, details (criteria_scores,
        overall_score, summary, recommendation, judge_model, rubric_name).
    """
    from app.utils.llm_execution import execute_llm_prompt

    criteria = _normalise_rubric(rubric)
    system_prompt, user_prompt = _build_prompt(prompt, output, criteria)

    # Inject system prompt into user message for providers that don't support
    # a separate system role through our current execute_llm_prompt abstraction
    combined_prompt = f"{system_prompt}\n\n{user_prompt}"

    try:
        raw_response = await execute_llm_prompt(
            provider=judge_provider,
            model_name=judge_model,
            api_key=judge_api_key,
            base_url=judge_base_url,
            prompt=combined_prompt,
        )
    except Exception as exc:
        return {
            "status": "warning",
            "message": f"Judge model unavailable: {exc}",
            "score": 0.5,
            "details": {
                "error": str(exc),
                "judge_model": judge_model,
                "judge_provider": judge_provider,
            },
        }

    parsed = _parse_judge_response(raw_response, criteria)
    recommendation = parsed["recommendation"]

    status_map = {"pass": "passed", "warning": "warning", "fail": "failed"}
    status = status_map.get(recommendation, "warning")

    overall = parsed["overall_score"]
    score = round(overall, 4)

    return {
        "status": status,
        "message": parsed.get("summary") or f"Judge score: {overall:.3f} ({recommendation})",
        "score": score,
        "details": {
            **parsed,
            "judge_model": judge_model,
            "judge_provider": judge_provider,
        },
    }
