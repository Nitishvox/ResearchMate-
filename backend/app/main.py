"""FastAPI app for ResearchMate.

Run from the backend folder with one worker:
    python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agents import crew
from app.api.research import router as research_router
from app.core import config
from app.sources import arxiv, huggingface, openalex
from app.sources import semantic_scholar as s2

FRONTEND_ORIGINS = [
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:4173",
    "http://localhost:4173",
]
# Deployed frontends: Vercel production and preview URLs (*.vercel.app).
FRONTEND_ORIGIN_REGEX = r"https://[a-z0-9-]+\.vercel\.app"


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await arxiv.close_client()
    await openalex.close_client()
    await huggingface.close_client()
    await s2.close_client()


app = FastAPI(title="ResearchMate API", version="0.3.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=FRONTEND_ORIGINS + config.frontend_origins(),
    allow_origin_regex=FRONTEND_ORIGIN_REGEX,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(research_router)


@app.get("/api/health")
async def health() -> dict:
    return {
        "status": "ok",
        "groq_configured": config.groq_configured(),
        "ask_enabled": config.groq_configured(),
        "groq_model": config.groq_model(),
        "semantic_scholar_configured": config.semantic_scholar_configured(),
        "openalex_enabled": True,
        "huggingface_enabled": True,
        "hf_month": huggingface.current_month(),
        "agent_stack": crew.AGENT_STACK,
        **crew.stack_status(),
    }
