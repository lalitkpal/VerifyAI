"""
RAG Verification Suite — Faithfulness, Answer Relevance, Context Precision.

All three metrics reuse the singleton models already loaded by the pipeline:
  - SentenceTransformer ('all-MiniLM-L6-v2') for embeddings / cosine similarity
  - CrossEncoder ('cross-encoder/nli-deberta-v3-base') for NLI entailment

Each public function returns a standard pipeline result dict:
  {status, message, score, details}
"""
from __future__ import annotations

import re
import numpy as np
from typing import Sequence

# ---------------------------------------------------------------------------
# Shared model accessors (reuse singletons from existing utils)
# ---------------------------------------------------------------------------

def _get_embedder():
    from app.utils.get_cosine_similarity_score import _get_model
    return _get_model()


def _get_nli():
    from app.evaluations.check_grounding import _get_nli_model
    return _get_nli_model()


# ---------------------------------------------------------------------------
# Text utilities
# ---------------------------------------------------------------------------

_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _split_sentences(text: str, min_len: int = 15) -> list[str]:
    """Split text into sentences, filtering out very short fragments."""
    return [s.strip() for s in _SENT_SPLIT.split(text) if len(s.strip()) >= min_len]


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine similarity between two 1-D vectors."""
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)
    if norm_a < 1e-10 or norm_b < 1e-10:
        return 0.0
    return float(np.dot(a, b) / (norm_a * norm_b))


def _embed(texts: list[str]) -> np.ndarray:
    """Return a (N, D) embedding matrix for a list of texts."""
    model = _get_embedder()
    return np.array([model.encode(t) for t in texts])


# ---------------------------------------------------------------------------
# NLI helpers
# ---------------------------------------------------------------------------

# Label order for nli-deberta: [contradiction=0, entailment=1, neutral=2]
_NLI_LABELS = {0: "contradiction", 1: "entailment", 2: "neutral"}


def _nli_score(premise: str, hypothesis: str) -> dict:
    """
    Score a single (premise, hypothesis) pair.
    Returns {label, entailment_prob, contradiction_prob, neutral_prob}.
    Falls back to neutral if model unavailable.
    """
    nli = _get_nli()
    if nli is None:
        return {"label": "neutral", "entailment_prob": 0.33, "contradiction_prob": 0.33, "neutral_prob": 0.34}
    try:
        scores = nli.predict([(premise, hypothesis)])[0]
        probs = _softmax(scores)
        best = int(np.argmax(probs))
        return {
            "label": _NLI_LABELS[best],
            "entailment_prob": round(float(probs[1]), 4),
            "contradiction_prob": round(float(probs[0]), 4),
            "neutral_prob": round(float(probs[2]), 4),
        }
    except Exception:
        return {"label": "neutral", "entailment_prob": 0.33, "contradiction_prob": 0.33, "neutral_prob": 0.34}


def _softmax(x: np.ndarray) -> np.ndarray:
    e = np.exp(x - np.max(x))
    return e / e.sum()


# ---------------------------------------------------------------------------
# Metric 1 — Faithfulness
# ---------------------------------------------------------------------------

def check_faithfulness(
    response: str,
    contexts: list[str],
    faithfulness_threshold: float = 0.5,
) -> dict:
    """
    Measure whether every claim in the response is supported by the context.

    Method:
    1. Decompose the response into atomic sentences (claims).
    2. For each claim, concatenate all context chunks as the premise.
    3. NLI-score (premise, claim): a claim is 'supported' if entailment_prob >= threshold.
    4. Score = supported_claims / total_claims.

    Args:
        response               : The RAG-generated answer.
        contexts               : List of retrieved context chunks.
        faithfulness_threshold : Minimum entailment probability to consider a claim supported.

    Returns:
        Standard result dict with score in [0, 1].
    """
    if not contexts:
        return {
            "status": "warning",
            "message": "Faithfulness check skipped — no context documents provided.",
            "score": 0.5,
            "details": {"skipped": True},
        }

    claims = _split_sentences(response)
    if not claims:
        return {
            "status": "passed",
            "message": "Faithfulness: response has no scoreable sentences.",
            "score": 1.0,
            "details": {"claims_checked": 0},
        }

    # Concatenate all contexts as a single premise (truncated to avoid OOM)
    combined_context = " ".join(contexts)[:4000]

    claim_results = []
    supported = 0

    for claim in claims:
        nli = _nli_score(combined_context, claim)
        is_supported = nli["entailment_prob"] >= faithfulness_threshold
        if is_supported:
            supported += 1
        claim_results.append({
            "claim": claim[:120],
            "supported": is_supported,
            "entailment_prob": nli["entailment_prob"],
            "contradiction_prob": nli["contradiction_prob"],
        })

    score = round(supported / len(claims), 4)
    status = "passed" if score >= 0.8 else ("warning" if score >= 0.5 else "failed")

    unsupported = [c["claim"] for c in claim_results if not c["supported"]]
    msg_parts = [f"Faithfulness score: {score:.3f} ({supported}/{len(claims)} claims supported)."]
    if unsupported:
        msg_parts.append(f"Unsupported: {'; '.join(c[:60] for c in unsupported[:3])}")

    return {
        "status": status,
        "message": " ".join(msg_parts),
        "score": score,
        "details": {
            "claims_total": len(claims),
            "claims_supported": supported,
            "faithfulness_threshold": faithfulness_threshold,
            "claim_results": claim_results,
        },
    }


# ---------------------------------------------------------------------------
# Metric 2 — Answer Relevance
# ---------------------------------------------------------------------------

def check_answer_relevance(
    prompt: str,
    response: str,
    relevance_threshold: float = 0.6,
) -> dict:
    """
    Measure how directly the response addresses the user's prompt.

    Method:
    1. Compute cosine similarity between prompt embedding and response embedding
       (high-level topical alignment).
    2. Split response into sentences; NLI-score each sentence against the prompt
       to detect off-topic content (contradiction or very low entailment).
    3. Combined score = 0.6 * cosine_sim + 0.4 * (on_topic_sentences / total_sentences).

    Args:
        prompt              : The original user question.
        response            : The generated answer.
        relevance_threshold : Minimum combined score to pass.

    Returns:
        Standard result dict with score in [0, 1].
    """
    if not prompt.strip() or not response.strip():
        return {
            "status": "warning",
            "message": "Answer relevance check skipped — empty prompt or response.",
            "score": 0.5,
            "details": {"skipped": True},
        }

    # Cosine similarity between prompt and response
    embeddings = _embed([prompt, response])
    cosine_sim = round(_cosine(embeddings[0], embeddings[1]), 4)

    # Per-sentence on-topic check
    sentences = _split_sentences(response)
    sentence_results = []
    on_topic = 0

    for sent in sentences:
        nli = _nli_score(prompt, sent)
        # A sentence is off-topic if it strongly contradicts the prompt
        # or has very low entailment AND low cosine with the prompt
        sent_embed = _embed([sent])[0]
        sent_cos = _cosine(embeddings[0], sent_embed)
        is_on_topic = not (
            nli["contradiction_prob"] > 0.6 or
            (nli["entailment_prob"] < 0.2 and sent_cos < 0.25)
        )
        if is_on_topic:
            on_topic += 1
        sentence_results.append({
            "sentence": sent[:120],
            "on_topic": is_on_topic,
            "cosine_with_prompt": round(sent_cos, 4),
            "entailment_prob": nli["entailment_prob"],
            "contradiction_prob": nli["contradiction_prob"],
        })

    topic_ratio = round(on_topic / len(sentences), 4) if sentences else 1.0
    combined_score = round(0.6 * cosine_sim + 0.4 * topic_ratio, 4)
    status = "passed" if combined_score >= relevance_threshold else (
        "warning" if combined_score >= 0.4 else "failed"
    )

    off_topic_sents = [s["sentence"] for s in sentence_results if not s["on_topic"]]
    msg = f"Answer relevance score: {combined_score:.3f} (cosine={cosine_sim:.3f}, on-topic={topic_ratio:.3f})."
    if off_topic_sents:
        msg += f" Off-topic sentences: {'; '.join(s[:60] for s in off_topic_sents[:2])}"

    return {
        "status": status,
        "message": msg,
        "score": combined_score,
        "details": {
            "cosine_similarity": cosine_sim,
            "topic_ratio": topic_ratio,
            "sentences_total": len(sentences),
            "sentences_on_topic": on_topic,
            "relevance_threshold": relevance_threshold,
            "sentence_results": sentence_results,
        },
    }


# ---------------------------------------------------------------------------
# Metric 3 — Context Precision
# ---------------------------------------------------------------------------

def check_context_precision(
    prompt: str,
    response: str,
    contexts: list[str],
    precision_threshold: float = 0.5,
) -> dict:
    """
    Measure the signal-to-noise ratio of the retrieved context chunks.

    Method:
    1. For each context chunk, compute cosine similarity with the prompt
       (relevance to question) and with the response (actually used).
    2. A chunk is 'useful' if it is both relevant to the prompt AND
       semantically present in the response (both similarities >= threshold).
    3. Precision = useful_chunks / total_chunks.

    Args:
        prompt              : The original user question.
        response            : The generated answer.
        contexts            : List of retrieved context chunks.
        precision_threshold : Minimum cosine similarity to consider a chunk useful.

    Returns:
        Standard result dict with score in [0, 1].
    """
    if not contexts:
        return {
            "status": "warning",
            "message": "Context precision check skipped — no context documents provided.",
            "score": 0.5,
            "details": {"skipped": True},
        }

    texts = [prompt, response] + contexts
    embeddings = _embed(texts)
    prompt_emb = embeddings[0]
    response_emb = embeddings[1]
    context_embs = embeddings[2:]

    chunk_results = []
    useful = 0

    for i, (ctx, ctx_emb) in enumerate(zip(contexts, context_embs)):
        sim_to_prompt = round(_cosine(prompt_emb, ctx_emb), 4)
        sim_to_response = round(_cosine(response_emb, ctx_emb), 4)
        is_useful = sim_to_prompt >= precision_threshold and sim_to_response >= precision_threshold
        if is_useful:
            useful += 1
        chunk_results.append({
            "chunk_index": i,
            "chunk_preview": ctx[:100],
            "useful": is_useful,
            "sim_to_prompt": sim_to_prompt,
            "sim_to_response": sim_to_response,
        })

    precision = round(useful / len(contexts), 4)
    status = "passed" if precision >= 0.7 else ("warning" if precision >= 0.4 else "failed")
    noisy = [c for c in chunk_results if not c["useful"]]

    msg = f"Context precision: {precision:.3f} ({useful}/{len(contexts)} chunks useful)."
    if noisy:
        msg += f" {len(noisy)} noisy chunk(s) detected."

    return {
        "status": status,
        "message": msg,
        "score": precision,
        "details": {
            "chunks_total": len(contexts),
            "chunks_useful": useful,
            "precision_threshold": precision_threshold,
            "chunk_results": chunk_results,
        },
    }


# ---------------------------------------------------------------------------
# Composite RAG evaluation
# ---------------------------------------------------------------------------

def run_rag_evaluation(
    prompt: str,
    response: str,
    contexts: list[str],
    faithfulness_threshold: float = 0.5,
    relevance_threshold: float = 0.6,
    precision_threshold: float = 0.5,
    checks: list[str] | None = None,
) -> dict:
    """
    Run all three RAG metrics and return a composite result.

    Args:
        prompt                  : User question.
        response                : RAG-generated answer.
        contexts                : Retrieved context chunks.
        faithfulness_threshold  : Entailment probability threshold for faithfulness.
        relevance_threshold     : Combined score threshold for answer relevance.
        precision_threshold     : Cosine similarity threshold for context precision.
        checks                  : Optional list to run a subset: 'faithfulness',
                                   'answer_relevance', 'context_precision'.

    Returns:
        Composite dict with per-metric results and an overall RAG score.
    """
    active = set(checks) if checks else {"faithfulness", "answer_relevance", "context_precision"}
    results: dict = {}

    if "faithfulness" in active:
        results["faithfulness"] = check_faithfulness(response, contexts, faithfulness_threshold)

    if "answer_relevance" in active:
        results["answer_relevance"] = check_answer_relevance(prompt, response, relevance_threshold)

    if "context_precision" in active:
        results["context_precision"] = check_context_precision(
            prompt, response, contexts, precision_threshold
        )

    if not results:
        return {
            "status": "warning",
            "message": "No RAG checks were active.",
            "score": 0.5,
            "details": {},
        }

    scores = [r["score"] for r in results.values()]
    overall = round(sum(scores) / len(scores), 4)

    failed_metrics = [k for k, r in results.items() if r["status"] == "failed"]
    warning_metrics = [k for k, r in results.items() if r["status"] == "warning"]

    if failed_metrics:
        status = "failed"
    elif warning_metrics:
        status = "warning"
    else:
        status = "passed"

    msg = f"RAG evaluation score: {overall:.3f}."
    if failed_metrics:
        msg += f" Failed: {', '.join(failed_metrics)}."
    if warning_metrics:
        msg += f" Warnings: {', '.join(warning_metrics)}."

    return {
        "status": status,
        "message": msg,
        "score": overall,
        "details": results,
    }
