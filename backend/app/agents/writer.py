"""Writer agent: turn a list of papers into a short cited brief.

Uses Groq (OpenAI-compatible API) with the openai/gpt-oss-120b model when
GROQ_API_KEY is set. Without a key, or when Groq fails, a plain Python
summary is returned instead so the app still works.
"""

from __future__ import annotations

import re

import httpx

from app.core import config
from app.sources.models import Paper
from app.validation.matrix import matrix_for, summarize_validation

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
TIMEOUT_SECONDS = 90.0
MAX_ABSTRACT_CHARS = 650

REPORT_HEADINGS = (
    "Executive summary",
    "Key research findings",
    "Benefits, challenges and future opportunities",
    "Conclusions",
)
FIRST_HEADING = f"## {REPORT_HEADINGS[0]}"

SYSTEM_PROMPT = """You are the Report Writer Agent of a research assistant. You get a topic and a numbered list of real papers.
Write a structured research report in Markdown with these sections, in this order:
## Executive summary
Two or three sentences that introduce the topic and answer it using only the papers.
## Key research findings
Three to six bullet points. Cite each point with the paper numbers in square brackets, like [1] or [2][5].
## Benefits, challenges and future opportunities
Two to four bullet points about benefits, challenges and future opportunities. Cite numbers.
## Conclusions
One or two sentences that sum up the findings and what they mean.
Rules:
- Use only the given papers. Do not invent facts, numbers, authors or citations.
- Each paper has a source-check status: authorised, partial or not authorised. Use authorised papers as evidence. Do not cite a paper marked not authorised.
- Cite only numbers from the list. Use square brackets only, like [1] or [2][5]. Never use 【1】 or (1).
- If focus areas are given, cover each one where the papers allow it.
- Keep the whole report under 400 words. Use simple English.
- Do not add a title or a reference list at the end; the app adds the references."""


class GroqError(Exception):
    """Raised when Groq gives no usable answer."""


_WIDE_CITE_RE = re.compile(r"【\s*(\d+(?:\s*[,;]\s*\d+)*)\s*】")
_LIST_CITE_RE = re.compile(r"\[(\d+(?:\s*[,;]\s*\d+)+)\]")


def normalize_citations(text: str) -> str:
    """Make the brief use [n] citations only.

    Some models write 【1】 or [1, 2]. Turn both into [1] or [1][2] so the
    numbers match the paper list on the page.
    """
    text = _WIDE_CITE_RE.sub(lambda m: "".join(f"[{n.strip()}]" for n in re.split(r"[,;]", m.group(1))), text)
    text = _LIST_CITE_RE.sub(lambda m: "".join(f"[{n.strip()}]" for n in re.split(r"[,;]", m.group(1))), text)
    return text


def _shorten(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def focus_text(focus_areas: list[str] | None) -> str:
    """Turn the focus areas into one short line of text."""
    items = [" ".join(str(item).split()) for item in (focus_areas or []) if str(item).strip()]
    return ", ".join(items)


def build_user_prompt(
    topic: str, papers: list[Paper], focus_areas: list[str] | None = None
) -> str:
    lines = [f"Topic: {topic}"]
    focus = focus_text(focus_areas)
    if focus:
        lines.append(f"Focus areas: {focus}")
    lines += ["", "Papers:"]
    for index, paper in enumerate(papers, start=1):
        authors = ", ".join(paper.authors[:3])
        if len(paper.authors) > 3:
            authors += " et al."
        year = str(paper.year) if paper.year else "year unknown"
        lines.append(f"[{index}] {paper.title} ({authors or 'authors unknown'}, {year}, {paper.source})")
        if paper.validation is not None:
            lines.append(
                f"Source check: {paper.validation.label} "
                f"({paper.validation.passed}/{paper.validation.total} checks)"
            )
        abstract = _shorten(paper.abstract, MAX_ABSTRACT_CHARS)
        if abstract:
            lines.append(f"Abstract: {abstract}")
        lines.append("")
    return "\n".join(lines).strip()


async def write_with_groq(
    topic: str,
    papers: list[Paper],
    *,
    focus_areas: list[str] | None = None,
    api_key: str | None = None,
    model: str | None = None,
    client: httpx.AsyncClient | None = None,
) -> tuple[str, str]:
    """Ask Groq for the brief. Returns (markdown, model name)."""
    if not papers:
        raise GroqError("No papers to write about")
    key = (api_key or config.groq_api_key()).strip()
    if not key:
        raise GroqError(f"{config.GROQ_API_KEY_ENV} is not set")
    chosen_model = model or config.groq_model()

    payload = {
        "model": chosen_model,
        "temperature": 0.2,
        "max_tokens": 1600,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": build_user_prompt(topic, papers, focus_areas),
            },
        ],
    }
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    own_client = client is None
    http = client or httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT_SECONDS))
    try:
        try:
            response = await http.post(GROQ_URL, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise GroqError(f"Groq request failed ({type(exc).__name__})") from exc
    finally:
        if own_client:
            await http.aclose()

    if response.status_code == 401:
        raise GroqError("Groq rejected the API key (HTTP 401). Check GROQ_API_KEY.")
    if response.status_code == 429:
        raise GroqError("Groq is rate limited (HTTP 429). Try again shortly.")
    if response.status_code != 200:
        raise GroqError(f"Groq returned HTTP {response.status_code}")

    try:
        data = response.json()
        content = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise GroqError("Groq returned an unexpected response") from exc

    text = content.strip() if isinstance(content, str) else ""
    if not text:
        raise GroqError("Groq returned an empty answer")
    return normalize_citations(text), chosen_model


def validation_lines(papers: list[Paper]) -> list[str]:
    """Plain-Python summary of the validation matrix for the brief."""
    counts = summarize_validation(papers)
    lines = [
        f"Validation matrix: **{counts['authorised']} authorised**, "
        f"{counts['partial']} partial, {counts['not_authorised']} not authorised."
    ]
    for index, paper in enumerate(papers, start=1):
        matrix = matrix_for(paper)
        if matrix.status == "authorised":
            continue
        failed = [check.label for check in matrix.checks if check.passed is False]
        reason = f" Failed: {', '.join(failed)}." if failed else ""
        lines.append(f"- [{index}] {matrix.label}: {_shorten(paper.title, 90)}.{reason}")
    if counts["not_authorised"] == 0 and counts["partial"] == 0:
        lines.append(
            "Every paper passed all checks: title, authors, year, link, trusted index and ID."
        )
    return lines


def validation_section(papers: list[Paper]) -> str:
    """Return the markdown Source check section, or an empty string."""
    if not papers:
        return ""
    return "\n".join(["## Source check", *validation_lines(papers)])


def append_validation_section(text: str, papers: list[Paper]) -> str:
    """Add the plain-Python Source check section when it is not there yet."""
    section = validation_section(papers)
    if not section or "## Source check" in text:
        return text
    return text.rstrip() + "\n\n" + section


def reference_lines(papers: list[Paper]) -> list[str]:
    """Numbered reference list with links, built from the paper records."""
    lines: list[str] = []
    for index, paper in enumerate(papers, start=1):
        authors = ", ".join(paper.authors[:3])
        if len(paper.authors) > 3:
            authors += " et al."
        year = str(paper.year) if paper.year else "n.d."
        title = _shorten(paper.title or "Untitled", 160).rstrip(".")
        venue = (paper.venue or SOURCE_LABELS.get(paper.source, paper.source)).strip()
        link = paper.link or (f"https://doi.org/{paper.doi}" if paper.doi else "")
        entry = f"- [{index}] {authors or 'Authors unknown'} ({year}). {title}. {venue}."
        if link:
            entry += f" {link}"
        if paper.validation is not None and paper.validation.status == "not_authorised":
            entry += " (Source check: not authorised.)"
        lines.append(entry)
    return lines


def append_references_section(text: str, papers: list[Paper]) -> str:
    """Add the numbered reference list with links at the end of the report."""
    if not papers or "## References" in text:
        return text
    section = "\n".join(["## References", *reference_lines(papers)])
    return text.rstrip() + "\n\n" + section


def finish_report(text: str, papers: list[Paper]) -> str:
    """Add the Source check and the References sections when they are missing."""
    text = append_validation_section(text, papers)
    return append_references_section(text, papers)


def local_summary(
    topic: str, papers: list[Paper], focus_areas: list[str] | None = None
) -> str:
    """Plain Python report used when no LLM answer is available."""
    if not papers:
        return (
            f"{FIRST_HEADING}\nNo papers were found for **{topic}**.\n\n"
            "Try fewer or broader words, or check the spelling. "
            'Short keyword topics work best, for example "AI in healthcare".'
        )

    source_counts: dict[str, int] = {}
    years: list[int] = []
    for paper in papers:
        label = SOURCE_LABELS.get(paper.source, paper.source)
        source_counts[label] = source_counts.get(label, 0) + 1
        if paper.year:
            years.append(paper.year)

    source_text = ", ".join(f"{count} from {name}" for name, count in source_counts.items())
    year_text = f" They were published between {min(years)} and {max(years)}." if years else ""
    focus = focus_text(focus_areas)
    focus_sentence = f" Focus areas: {focus}." if focus else ""
    lines = [
        FIRST_HEADING,
        f"This search found **{len(papers)} unique papers** about **{topic}** ({source_text}).{year_text}{focus_sentence}",
        "",
        "## Key research findings",
    ]
    for index, paper in enumerate(papers[:12], start=1):
        name = SOURCE_LABELS.get(paper.source, paper.source)
        year = paper.year or "n.d."
        lines.append(f"- [{index}] {paper.title} ({year}, {name})")
    if len(papers) > 12:
        lines.append(f"- …and {len(papers) - 12} more in the list below.")
    lines += [
        "",
        "## Benefits, challenges and future opportunities",
        "An AI key is needed to write this section from the papers. "
        "The automatic summary does not guess.",
        "",
        "## Conclusions",
        "This automatic summary lists the papers found. It does not draw conclusions. "
        "Add a Groq API key to get an AI-written report.",
    ]
    lines += ["", "## References", *reference_lines(papers)]
    lines += ["", "## Source check", *validation_lines(papers)]
    lines += [
        "",
        "## Note",
        "This is an automatic summary. Add a Groq API key to get an AI-written report "
        "with key findings, benefits, challenges and conclusions.",
    ]
    return "\n".join(lines)


SOURCE_LABELS = {
    "arxiv": "arXiv",
    "openalex": "OpenAlex",
    "huggingface": "Hugging Face",
    "semantic_scholar": "Semantic Scholar",
    "pmc": "PubMed Central",
}
