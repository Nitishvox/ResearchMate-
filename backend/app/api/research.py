"""Research endpoints: run a search, list history, read or delete one."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from app.agents import crew, writer
from app.core import config
from app.core.store import STORE
from app.sources import arxiv, huggingface, openalex
from app.sources import semantic_scholar as s2
from app.sources.dedup import deduplicate
from app.sources.models import Paper
from app.validation.matrix import summarize_validation, validate_papers

router = APIRouter(prefix="/api/research", tags=["research"])

SOURCE_LABELS = writer.SOURCE_LABELS


class ResearchRequest(BaseModel):
    topic: str = Field(min_length=2, max_length=300)
    max_results: int = Field(default=8, ge=1, le=40)


class ResearchRecord(BaseModel):
    id: str
    topic: str
    created_at: datetime
    papers: list[Paper]
    report: str
    llm_used: bool
    llm_model: str | None
    agent_stack: str | None = None
    notes: list[str]


class ResearchSummary(BaseModel):
    id: str
    topic: str
    created_at: datetime
    paper_count: int
    llm_used: bool


def _interleave(lists: list[list[Paper]]) -> list[Paper]:
    """Mix papers from each source in turn so no single source fills the page."""
    merged: list[Paper] = []
    longest = max((len(items) for items in lists), default=0)
    for index in range(longest):
        for items in lists:
            if index < len(items):
                merged.append(items[index])
    return merged


def _short_error(exc: BaseException) -> str:
    text = " ".join(str(exc).split())
    return (text[:160] or type(exc).__name__)


async def collect_papers(topic: str, max_results: int) -> tuple[list[Paper], list[str]]:
    """Query all sources at the same time, dedupe, validate and cap the list."""
    notes: list[str] = []
    jobs: list[tuple[str, type[Exception], object]] = [
        ("arXiv", arxiv.ArxivError, arxiv.search(topic, max_results)),
        ("OpenAlex", openalex.OpenAlexError, openalex.search(topic, max_results)),
        ("Hugging Face", huggingface.HuggingFaceError, huggingface.search(topic, max_results)),
    ]
    use_s2 = config.semantic_scholar_configured()
    if use_s2:
        jobs.append(
            ("Semantic Scholar", s2.SemanticScholarError, s2.search(topic, max_results))
        )

    results = await asyncio.gather(*(job[2] for job in jobs), return_exceptions=True)

    lists: list[list[Paper]] = []
    for (name, error_type, _), result in zip(jobs, results):
        if isinstance(result, BaseException):
            if isinstance(result, error_type):
                notes.append(f"{name} search failed: {result}")
            else:
                notes.append(f"{name} search failed.")
        else:
            lists.append(result)

    if not use_s2:
        notes.append(
            "Semantic Scholar is off: add SEMANTIC_SCHOLAR_API_KEY to search it too."
        )

    if not lists:
        raise HTTPException(status_code=502, detail="All sources failed. " + " ".join(notes))

    papers = validate_papers(deduplicate(_interleave(lists))[:max_results])
    counts = summarize_validation(papers)
    if counts["not_authorised"]:
        notes.append(
            f"Source check: {counts['not_authorised']} paper(s) not authorised. "
            "Open the paper card to see the failed checks."
        )
    return papers, notes


async def build_brief(
    topic: str, papers: list[Paper], notes: list[str]
) -> tuple[str, bool, str | None, str | None]:
    """Return (report markdown, llm_used, llm_model, agent_stack)."""
    if not papers:
        # Without papers there is nothing to cite, so skip the AI writers.
        return writer.local_summary(topic, papers), False, None, None

    if config.groq_configured():
        if crew.crewai_available() and crew.langchain_available():
            try:
                text, model = await crew.write_with_crew(topic, papers)
                return writer.append_validation_section(text, papers), True, model, crew.AGENT_STACK
            except Exception as exc:  # fall back to the direct writer
                notes.append(
                    f"Multi-agent brief failed ({_short_error(exc)}). "
                    "Trying the direct AI writer."
                )
        try:
            text, model = await writer.write_with_groq(topic, papers)
            return writer.append_validation_section(text, papers), True, model, "Direct Groq"
        except writer.GroqError as exc:
            notes.append(f"AI brief failed ({exc}). Showing the automatic summary instead.")

    return writer.local_summary(topic, papers), False, None, None


@router.post("", response_model=ResearchRecord)
async def create_research(payload: ResearchRequest) -> ResearchRecord:
    topic = " ".join(payload.topic.split())
    papers, notes = await collect_papers(topic, payload.max_results)

    report, llm_used, llm_model, agent_stack = await build_brief(topic, papers, notes)

    record = ResearchRecord(
        id=uuid4().hex[:12],
        topic=topic,
        created_at=datetime.now(timezone.utc),
        papers=papers,
        report=report,
        llm_used=llm_used,
        llm_model=llm_model,
        agent_stack=agent_stack,
        notes=notes,
    )
    STORE.add(record.id, record.model_dump(mode="json"))
    return record


@router.get("", response_model=list[ResearchSummary])
async def list_research() -> list[ResearchSummary]:
    return [
        ResearchSummary(
            id=item["id"],
            topic=item["topic"],
            created_at=item["created_at"],
            paper_count=len(item["papers"]),
            llm_used=item["llm_used"],
        )
        for item in STORE.list()
    ]


@router.get("/{research_id}", response_model=ResearchRecord)
async def get_research(research_id: str) -> ResearchRecord:
    item = STORE.get(research_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Research not found. It may have expired on server restart.")
    return ResearchRecord(**item)


@router.delete("/{research_id}", status_code=204)
async def delete_research(research_id: str) -> Response:
    if not STORE.delete(research_id):
        raise HTTPException(status_code=404, detail="Research not found.")
    return Response(status_code=204)
