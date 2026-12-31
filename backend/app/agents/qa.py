"""Answer a question about the papers of one search.

Uses Groq through its OpenAI-compatible chat API. The answer must cite
papers with [n] marks. Citations to papers that are not authorised are
removed with plain Python before the answer is returned.
"""

from __future__ import annotations

import httpx

from app.agents import crew, writer
from app.core import config
from app.sources.models import Paper

TIMEOUT_SECONDS = 90.0
MAX_CONTEXT_ABSTRACT_CHARS = 500
MAX_ANSWER_CHARS = 4000

SYSTEM_PROMPT = """You answer questions about a numbered list of real papers.
Rules:
- Use only the given papers. Do not add facts from outside the list.
- Cite each claim with paper numbers in square brackets, like [1] or [2][5].
- Cite only numbers from the list. Never cite a paper marked not authorised.
- If the papers do not answer the question, say so in one sentence and name what is missing.
- Keep the answer under 180 words. Use simple English.
- Return only the answer. Do not add a title or a paper list."""


class QAError(Exception):
    """Raised when no usable answer comes back."""


def build_qa_prompt(question: str, papers: list[Paper]) -> str:
    """Turn the question and the numbered paper list into one user prompt."""
    lines = [f"Question: {question}", "", "Papers:"]
    for index, paper in enumerate(papers, start=1):
        authors = ", ".join(paper.authors[:3])
        if len(paper.authors) > 3:
            authors += " et al."
        year = str(paper.year) if paper.year else "year unknown"
        venue = f", {paper.venue}" if paper.venue else ""
        lines.append(
            f"[{index}] {paper.title} "
            f"({authors or 'authors unknown'}, {year}, {paper.source}{venue})"
        )
        if paper.validation is not None:
            lines.append(
                f"Source check: {paper.validation.label} "
                f"({paper.validation.passed}/{paper.validation.total} checks)"
            )
        abstract = writer._shorten(paper.abstract, MAX_CONTEXT_ABSTRACT_CHARS)
        if abstract:
            lines.append(f"Abstract: {abstract}")
        lines.append("")
    return "\n".join(lines).strip()


async def answer_question(
    question: str,
    papers: list[Paper],
    *,
    api_key: str | None = None,
    model: str | None = None,
    client: httpx.AsyncClient | None = None,
) -> tuple[str, str]:
    """Ask Groq about the papers. Returns (markdown answer, model name)."""
    if not papers:
        raise QAError("There are no papers to ask about")
    key = (api_key or config.groq_api_key()).strip()
    if not key:
        raise QAError(f"{config.GROQ_API_KEY_ENV} is not set")
    chosen_model = model or config.groq_model()

    payload = {
        "model": chosen_model,
        "temperature": 0.1,
        "max_tokens": 600,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_qa_prompt(question, papers)},
        ],
    }
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    own_client = client is None
    http = client or httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT_SECONDS))
    try:
        try:
            response = await http.post(writer.GROQ_URL, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise QAError(f"Groq request failed ({type(exc).__name__})") from exc
    finally:
        if own_client:
            await http.aclose()

    if response.status_code == 401:
        raise QAError("Groq rejected the API key (HTTP 401). Check GROQ_API_KEY.")
    if response.status_code == 429:
        raise QAError("Groq is rate limited (HTTP 429). Try again shortly.")
    if response.status_code != 200:
        raise QAError(f"Groq returned HTTP {response.status_code}")

    try:
        data = response.json()
        content = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise QAError("Groq returned an unexpected response") from exc

    text = content.strip() if isinstance(content, str) else ""
    if not text:
        raise QAError("Groq returned an empty answer")
    text = crew.sanitize_brief(writer.normalize_citations(text), papers)
    if not text:
        raise QAError("Groq returned an empty answer")
    return text[:MAX_ANSWER_CHARS], chosen_model
