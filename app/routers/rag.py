"""
RAG Verification router.

POST /api/rag/verify — run faithfulness, answer relevance, and context precision
                       checks on a RAG-generated response.
"""
from fastapi import APIRouter, HTTPException

from app.schemas import RAGVerifyRequest
from app.evaluations.check_rag import run_rag_evaluation

router = APIRouter()


@router.post("/rag/verify")
async def verify_rag(req: RAGVerifyRequest):
    """
    Evaluate a RAG-generated response across three dimensions:

    - **faithfulness**       : Are all claims in the response supported by the context?
    - **answer_relevance**   : Does the response directly address the prompt?
    - **context_precision**  : Are the retrieved context chunks signal-rich (low noise)?

    Request body:
      - prompt                 : The original user question
      - response               : The RAG-generated answer
      - contexts               : List of retrieved context chunk strings
      - checks                 : Optional subset of checks to run (default: all three)
      - faithfulness_threshold : Entailment probability threshold (default: 0.5)
      - relevance_threshold    : Combined relevance score threshold (default: 0.6)
      - precision_threshold    : Cosine similarity threshold for chunk utility (default: 0.5)
    """
    if not req.response.strip():
        raise HTTPException(status_code=422, detail="'response' must not be empty.")
    if not req.prompt.strip():
        raise HTTPException(status_code=422, detail="'prompt' must not be empty.")

    result = run_rag_evaluation(
        prompt=req.prompt,
        response=req.response,
        contexts=req.contexts,
        faithfulness_threshold=req.faithfulness_threshold or 0.5,
        relevance_threshold=req.relevance_threshold or 0.6,
        precision_threshold=req.precision_threshold or 0.5,
        checks=req.checks,
    )
    return result
