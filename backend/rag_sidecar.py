"""
Internal Python RAG Sidecar (127.0.0.1:8001)
Wraps untouched `backend/rag/` (ChromaDB + RoBERTa Emotion + Pattern Analyzer + Assessor)
for the Rust Axum backend.
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from pydantic import BaseModel
from typing import List, Optional, Any, Dict

from rag.knowledge.builder import ensure_knowledge_base_built
from rag.knowledge.retriever import retrieve_context, is_knowledge_base_ready
from rag.brain.emotion_detector import preload_models, detect_emotion, detect_emotion_heuristic
from rag.brain.pattern_analyzer import analyze_patterns, _absolutism_score
from rag.brain.analyst import should_skip_assessor, assess_turn


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_knowledge_base_built()
    preload_models()
    yield


app = FastAPI(title="Mythri Internal RAG Sidecar", lifespan=lifespan)


class RetrieveRequest(BaseModel):
    query: str
    n_results: int = 3


class EmotionRequest(BaseModel):
    text: str


class PatternRequest(BaseModel):
    text: str
    history: List[str] = []


class AssessRequest(BaseModel):
    session_id: str
    message: str
    history: List[Dict[str, Any]] = []
    emotion: str = "neutral"


@app.get("/health")
async def health():
    return {"status": "ok", "rag_ready": is_knowledge_base_ready()}


@app.post("/internal/rag/retrieve")
async def internal_retrieve(req: RetrieveRequest):
    ctx = retrieve_context(req.query, n_results=req.n_results)
    return {"context": ctx or ""}


@app.post("/internal/brain/emotion")
async def internal_emotion(req: EmotionRequest):
    try:
        res = await detect_emotion(req.text)
    except Exception:
        res = detect_emotion_heuristic(req.text)
    return {
        "primary_emotion": getattr(res, "primary_emotion", "neutral"),
        "confidence": float(getattr(res, "confidence", 0.0)),
        "all_emotions": getattr(res, "all_emotions", {}),
        "is_heuristic": bool(getattr(res, "is_heuristic", False)),
    }


@app.post("/internal/brain/patterns")
async def internal_patterns(req: PatternRequest):
    sig = analyze_patterns(req.text, req.history)
    return {
        "prompt_block": sig.to_prompt_block() if hasattr(sig, "to_prompt_block") else str(sig),
        "absolutism_score": float(_absolutism_score(req.text)),
    }


@app.post("/internal/brain/assess")
async def internal_assess(req: AssessRequest):
    if should_skip_assessor(req.message):
        return {"skipped": True}
    res = await assess_turn(req.session_id, req.message, req.history, req.emotion)
    return {"skipped": False, "assessment": res}
