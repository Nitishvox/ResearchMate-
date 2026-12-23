"""Multi-agent brief writer: CrewAI agents plus a LangChain citation editor.

Flow:
1. CrewAI agent "Source quality reviewer" reads the validation matrix and
   says which papers are safe to cite.
2. CrewAI agent "Research brief writer" writes the cited brief.
3. A LangChain chain (ChatPromptTemplate | ChatGroq | StrOutputParser) edits
   the draft and fixes citations.
4. Plain Python removes citations to papers that are not authorised and
   appends the deterministic "Source check" section.

The source searching, deduplication, numbering and validation stay in plain
Python. These agents only read, judge and write.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import re
from collections.abc import Awaitable, Callable
from typing import Any

from app.agents import writer
from app.core import config
from app.sources.models import Paper
from app.validation.matrix import summarize_validation

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
AGENT_STACK = "CrewAI + LangChain"
CREW_TIMEOUT_SECONDS = 90.0
EDITOR_TIMEOUT_SECONDS = 60.0
MAX_BRIEF_CHARS = 6000

# Keep third-party tracing off before CrewAI and LangChain are imported.
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
os.environ.setdefault("CREWAI_DISABLE_VIEW", "true")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("LANGSMITH_TRACING", "false")
os.environ.setdefault("LANGCHAIN_TRACING_V2", "false")

_CITE_RE = re.compile(r" *\[(\d+)\]")


class CrewError(Exception):
    """Raised when the multi-agent writer gives no usable brief."""


def _installed(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def crewai_available() -> bool:
    return _installed("crewai")


def langchain_available() -> bool:
    return _installed("langchain_groq") and _installed("langchain_core")


def stack_status() -> dict[str, bool]:
    return {"crewai_available": crewai_available(), "langchain_available": langchain_available()}


def _source_name(paper: Paper) -> str:
    return writer.SOURCE_LABELS.get(paper.source, paper.source)


def build_paper_table(papers: list[Paper]) -> str:
    """Build the numbered paper list that the agents read.

    The header line is the same shape as the one the direct writer uses, so
    tests and prompts stay consistent. The validation matrix comes next.
    """
    lines: list[str] = []
    for index, paper in enumerate(papers, start=1):
        authors = ", ".join(paper.authors[:3])
        if len(paper.authors) > 3:
            authors += " et al."
        year = str(paper.year) if paper.year else "year unknown"
        venue = f", {paper.venue}" if paper.venue else ""
        lines.append(
            f"[{index}] {paper.title} "
            f"({authors or 'authors unknown'}, {year}, {paper.source})"
        )
        validation = paper.validation
        if validation is not None:
            failed = [check.label for check in validation.checks if check.passed is False]
            detail = f" (failed: {', '.join(failed)})" if failed else ""
            lines.append(
                f"Source check: {validation.label} "
                f"({validation.passed}/{validation.total} checks){detail}"
            )
            basics = validation.basics
            bits = [
                f"venue: {basics.venue}" if basics.venue else "",
                f"DOI: {basics.doi}" if basics.doi else "",
                f"arXiv: {basics.arxiv_id}" if basics.arxiv_id else "",
                f"citations: {basics.cited_by_count}" if basics.cited_by_count is not None else "",
            ]
            bits = [bit for bit in bits if bit]
            if bits:
                lines.append("Basics: " + " | ".join(bits))
        abstract = writer._shorten(paper.abstract, writer.MAX_ABSTRACT_CHARS)
        if abstract:
            lines.append(f"Abstract: {abstract}")
        lines.append("")
    return "\n".join(lines).strip()


def validation_summary_text(papers: list[Paper]) -> str:
    """Short plain-text summary of the validation matrix for the agents."""
    counts = summarize_validation(papers)
    lines = [
        f"{len(papers)} papers checked: {counts['authorised']} authorised, "
        f"{counts['partial']} partial, {counts['not_authorised']} not authorised."
    ]
    for index, paper in enumerate(papers, start=1):
        if paper.validation is None or paper.validation.status == "authorised":
            continue
        failed = [check.label for check in paper.validation.checks if check.passed is False]
        reason = f" - failed: {', '.join(failed)}" if failed else ""
        lines.append(f"[{index}] {paper.validation.label}{reason}")
    return "\n".join(lines)


def allowed_citations(papers: list[Paper]) -> set[int]:
    """Paper numbers the brief may cite: every paper except not-authorised ones."""
    return {
        index
        for index, paper in enumerate(papers, start=1)
        if not (paper.validation is not None and paper.validation.status == "not_authorised")
    }


def citation_issues(text: str, papers: list[Paper]) -> dict[str, list[int]]:
    """Find citation numbers that are out of range or point to blocked papers."""
    allowed = allowed_citations(papers)
    total = len(papers)
    cited = [int(number) for number in re.findall(r"\[(\d+)\]", text)]
    return {
        "out_of_range": sorted({n for n in cited if n < 1 or n > total}),
        "not_authorised": sorted({n for n in cited if 1 <= n <= total and n not in allowed}),
    }


def sanitize_brief(text: str, papers: list[Paper]) -> str:
    """Keep valid square-bracket citations only.

    Removes citation numbers that are out of range or point to a paper that
    is not authorised. Turns wide and list citations into [n] first.
    """
    text = writer.normalize_citations(text)
    allowed = allowed_citations(papers)

    def replace(match: re.Match[str]) -> str:
        number = int(match.group(1))
        return match.group(0) if number in allowed else ""

    text = _CITE_RE.sub(replace, text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r" +([.,;:])", r"\1", text)
    return text.strip()


def _build_crew(topic: str, papers: list[Paper], api_key: str, model: str) -> Any:
    from crewai import Agent, Crew, LLM, Process, Task

    llm = LLM(
        model=f"openai/{model}",
        base_url=GROQ_BASE_URL,
        api_key=api_key,
        temperature=0.2,
        max_tokens=1400,
    )

    reviewer = Agent(
        role="Source quality reviewer",
        goal="Read the validation matrix and say which papers are authorised to cite.",
        backstory=(
            "You audit paper metadata for a research assistant. You trust the "
            "plain-Python validation matrix. You never invent papers or checks."
        ),
        llm=llm,
        verbose=False,
        allow_delegation=False,
        max_iter=1,
    )
    brief_writer = Agent(
        role="Research brief writer",
        goal="Write a short cited brief that uses authorised papers as evidence.",
        backstory=(
            "You write clear, simple research briefs. Every claim carries a "
            "square-bracket citation from the numbered paper list."
        ),
        llm=llm,
        verbose=False,
        allow_delegation=False,
        max_iter=1,
    )

    review_task = Task(
        description=(
            "Topic: {topic}\n\n"
            "Validation summary:\n{validation_summary}\n\n"
            "Papers:\n{paper_table}\n\n"
            "List each paper number and its status (authorised, partial or not authorised). "
            "For partial or not authorised papers, name the failed check in one short phrase. "
            "Do not write a brief."
        ),
        expected_output=(
            "A short list: [number] status - reason (reasons only for partial or "
            "not authorised papers)."
        ),
        agent=reviewer,
    )

    write_task = Task(
        description=(
            writer.SYSTEM_PROMPT
            + "\n\nTopic: {topic}\n\n"
            "Validation summary:\n{validation_summary}\n\n"
            "Papers:\n{paper_table}\n\n"
            "Follow the reviewer notes above. Use square-bracket citations only, "
            "like [1] or [2][5]. Do not cite a paper that is not authorised."
        ),
        expected_output=(
            "A Markdown brief with the sections Overview, Key findings, Themes, "
            "Gaps and next steps, using [n] citations only."
        ),
        agent=brief_writer,
        context=[review_task],
    )

    return Crew(
        agents=[reviewer, brief_writer],
        tasks=[review_task, write_task],
        process=Process.sequential,
        verbose=False,
    )


async def _default_crew_runner(
    *, topic: str, papers: list[Paper], api_key: str, model: str
) -> str:
    crew = _build_crew(topic, papers, api_key, model)
    result = await asyncio.wait_for(
        crew.kickoff_async(
            inputs={
                "topic": topic,
                "validation_summary": validation_summary_text(papers),
                "paper_table": build_paper_table(papers),
            }
        ),
        timeout=CREW_TIMEOUT_SECONDS,
    )
    tasks_output = getattr(result, "tasks_output", None)
    if isinstance(tasks_output, (list, tuple)) and tasks_output:
        raw = getattr(tasks_output[-1], "raw", None)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    raw = getattr(result, "raw", None) or str(result)
    return str(raw).strip()


EDITOR_SYSTEM_PROMPT = """You are the citation editor of a research assistant. You get a Markdown brief written from a numbered paper list.
Rewrite the brief so it is correct and clean:
- Keep these four headings in order: ## Overview, ## Key findings, ## Themes, ## Gaps and next steps.
- Keep every citation in square brackets, like [1] or [2][5]. Never use wide brackets like that or round brackets.
- Use only citation numbers from 1 to the number given below.
- Remove any citation to a paper the reviewer marked not authorised.
- Do not add facts, numbers, authors or citations that are not in the draft.
- Keep the brief under 350 words. Use simple English.
- Return only the corrected Markdown brief. No preamble, no paper list, no Source check section."""

EDITOR_HUMAN_PROMPT = """Topic: {topic}

Allowed citation numbers: 1 to {paper_count}.
Do not cite these paper numbers (not authorised): {blocked}.

Validation summary:
{validation_summary}

Draft:
{draft}"""


async def _default_editor_runner(
    *, draft: str, topic: str, papers: list[Paper], api_key: str, model: str
) -> str:
    from langchain_core.output_parsers import StrOutputParser
    from langchain_core.prompts import ChatPromptTemplate
    from langchain_groq import ChatGroq

    llm = ChatGroq(model=model, api_key=api_key, temperature=0.1)
    prompt = ChatPromptTemplate.from_messages(
        [("system", EDITOR_SYSTEM_PROMPT), ("human", EDITOR_HUMAN_PROMPT)]
    )
    chain = prompt | llm | StrOutputParser()
    blocked_numbers = sorted(set(range(1, len(papers) + 1)) - allowed_citations(papers))
    blocked = ", ".join(str(number) for number in blocked_numbers) or "none"
    text = await asyncio.wait_for(
        chain.ainvoke(
            {
                "topic": topic,
                "paper_count": len(papers),
                "blocked": blocked,
                "validation_summary": validation_summary_text(papers),
                "draft": draft,
            }
        ),
        timeout=EDITOR_TIMEOUT_SECONDS,
    )
    return str(text).strip()


CrewRunner = Callable[..., Awaitable[str]]
EditorRunner = Callable[..., Awaitable[str]]


async def write_with_crew(
    topic: str,
    papers: list[Paper],
    *,
    api_key: str | None = None,
    model: str | None = None,
    crew_runner: CrewRunner | None = None,
    editor_runner: EditorRunner | None = None,
) -> tuple[str, str]:
    """Run the CrewAI agents and the LangChain editor. Returns (markdown, model)."""
    if not papers:
        raise writer.GroqError("No papers to write about")
    key = (api_key or config.groq_api_key()).strip()
    if not key:
        raise writer.GroqError(f"{config.GROQ_API_KEY_ENV} is not set")
    if crew_runner is None and not crewai_available():
        raise CrewError("CrewAI is not installed")
    if editor_runner is None and not langchain_available():
        raise CrewError("LangChain is not installed")
    chosen_model = model or config.groq_model()

    run_crew = crew_runner or _default_crew_runner
    run_editor = editor_runner or _default_editor_runner

    draft = str(await run_crew(topic=topic, papers=papers, api_key=key, model=chosen_model)).strip()
    if not draft:
        raise CrewError("The CrewAI agents returned an empty draft")

    edited = str(
        await run_editor(draft=draft, topic=topic, papers=papers, api_key=key, model=chosen_model)
    ).strip()
    if not edited:
        edited = draft
    # A broken editor answer must not lose the sections the writer produced.
    if "## Overview" not in edited and "## Overview" in draft:
        edited = draft

    text = sanitize_brief(edited, papers)
    if "## Overview" not in text:
        text = sanitize_brief(draft, papers)
    if not text:
        raise CrewError("The multi-agent writer returned an empty brief")
    return text[:MAX_BRIEF_CHARS], chosen_model
