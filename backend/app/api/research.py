"""Research endpoints: run a search, list history, read, delete or ask about one."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from app.agents import crew, qa, writer
from app.core import config
from app.core.store import STORE
from app.sources import arxiv, huggingface, openalex
from app.sources import semantic_scholar as s2
from app.sources.dedup import deduplicate
from app.sources.models import Paper
from app.validation.matrix import summarize_validation, validate_papers

router = APIRouter(prefix="/api/research", tags=["research"])

SOURCE_LABELS = writer.SOURCE_LABELS


MAX_FOCUS_AREAS = 8
MAX_FOCUS_CHARS = 80
_STOP_WORDS = frozenset(
    {"and", "the", "for", "with", "from", "about", "into", "that", "this", "are", "how"}
)


class ResearchRequest(BaseModel):
    topic: str = Field(min_length=2, max_length=300)
    max_results: int = Field(default=8, ge=1, le=40)
    focus_areas: list[str] = Field(default_factory=list, max_length=MAX_FOCUS_AREAS)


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
    focus_areas: list[str] = Field(default_factory=list)


class ResearchSummary(BaseModel):
    id: str
    topic: str
    created_at: datetime
    paper_count: int
    llm_used: bool
    focus_areas: list[str] = Field(default_factory=list)


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)


class AskResponse(BaseModel):
    answer: str
    model: str
    citations: list[int]


def _interleave(lists: list[list[Paper]]) -> list[Paper]:
    """Mix papers from each source in turn so no single source fills the page."""
    merged: list[Paper] = []
    longest = max((len(items) for items in lists), default=0)
    for index in range(longest):
        for items in lists:
            if index < len(items):
                merged.append(items[index])
    return merged


def clean_focus_areas(items: list[str]) -> list[str]:
    """Trim, shorten and dedupe the focus areas, and keep at most eight."""
    cleaned: list[str] = []
    for item in items:
        text = " ".join(str(item).split())[:MAX_FOCUS_CHARS].strip()
        if text and text.lower() not in {area.lower() for area in cleaned}:
            cleaned.append(text)
        if len(cleaned) >= MAX_FOCUS_AREAS:
            break
    return cleaned


def prioritize_by_focus(papers: list[Paper], focus_areas: list[str]) -> list[Paper]:
    """Put papers that mention the focus areas first. Keeps the original order on ties."""
    terms = [
        word
        for area in focus_areas
        for word in re.findall(r"[a-z0-9]+", area.lower())
        if len(word) >= 3 and word not in _STOP_WORDS
    ]
    if not terms:
        return papers
    wanted = set(terms)

    def score(paper: Paper) -> int:
        text = f"{paper.title} {paper.abstract}".lower()
        return sum(1 for term in wanted if term in text)

    return sorted(papers, key=score, reverse=True)


def _short_error(exc: BaseException) -> str:
    text = " ".join(str(exc).split())
    return (text[:160] or type(exc).__name__)


async def collect_papers(
    topic: str, max_results: int, focus_areas: list[str] | None = None
) -> tuple[list[Paper], list[str]]:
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

    merged = prioritize_by_focus(deduplicate(_interleave(lists)), focus_areas or [])
    papers = validate_papers(merged[:max_results])
    counts = summarize_validation(papers)
    if counts["not_authorised"]:
        notes.append(
            f"Source check: {counts['not_authorised']} paper(s) not authorised. "
            "Open the paper card to see the failed checks."
        )
    return papers, notes


async def build_brief(
    topic: str,
    papers: list[Paper],
    notes: list[str],
    focus_areas: list[str] | None = None,
) -> tuple[str, bool, str | None, str | None]:
    """Return (report markdown, llm_used, llm_model, agent_stack)."""
    focus = focus_areas or []
    if not papers:
        # Without papers there is nothing to cite, so skip the AI writers.
        return writer.local_summary(topic, papers, focus), False, None, None

    if config.groq_configured():
        if crew.crewai_available() and crew.langchain_available():
            try:
                text, model = await crew.write_with_crew(topic, papers, focus_areas=focus)
                return writer.finish_report(text, papers), True, model, crew.AGENT_STACK
            except Exception as exc:  # fall back to the direct writer
                notes.append(
                    f"Multi-agent brief failed ({_short_error(exc)}). "
                    "Trying the direct AI writer."
                )
        try:
            text, model = await writer.write_with_groq(topic, papers, focus_areas=focus)
            return writer.finish_report(text, papers), True, model, "Direct Groq"
        except writer.GroqError as exc:
            notes.append(f"AI brief failed ({exc}). Showing the automatic summary instead.")

    return writer.finish_report(writer.local_summary(topic, papers, focus), papers), False, None, None


@router.post("", response_model=ResearchRecord)
async def create_research(payload: ResearchRequest) -> ResearchRecord:
    topic = " ".join(payload.topic.split())
    focus_areas = clean_focus_areas(payload.focus_areas)
    papers, notes = await collect_papers(topic, payload.max_results, focus_areas)

    report, llm_used, llm_model, agent_stack = await build_brief(
        topic, papers, notes, focus_areas
    )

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
        focus_areas=focus_areas,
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
            focus_areas=item.get("focus_areas", []),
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


@router.post("/{research_id}/ask", response_model=AskResponse)
async def ask_research(research_id: str, payload: AskRequest) -> AskResponse:
    """Answer a question about the papers of one saved search."""
    item = STORE.get(research_id)
    if item is None:
        raise HTTPException(
            status_code=404,
            detail="Research not found. It may have expired on server restart.",
        )
    record = ResearchRecord(**item)
    if not record.papers:
        raise HTTPException(
            status_code=400, detail="This search found no papers to ask about."
        )
    if not config.groq_configured():
        raise HTTPException(
            status_code=503,
            detail="Ask needs an AI key. Add GROQ_API_KEY to backend/.env.",
        )

    question = " ".join(payload.question.split())
    try:
        answer, model = await qa.answer_question(question, record.papers)
    except qa.QAError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    citations = sorted({int(number) for number in re.findall(r"\[(\d+)\]", answer)})
    return AskResponse(answer=answer, model=model, citations=citations)
