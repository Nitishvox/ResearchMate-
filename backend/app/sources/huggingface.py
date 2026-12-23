"""Hugging Face papers source connector.

Uses the public Hugging Face daily papers API only (no crawling):
    https://huggingface.co/api/daily_papers?month=YYYY-MM&limit=100

The API returns up to 100 papers per month and has no topic filter, so the
plain Python code fetches the month list and keeps the papers whose title,
abstract or keywords match the topic words. No key is needed.
"""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone

import httpx

from app.core import config
from app.core.http import get_with_retries
from app.core.limiter import RateLimiter
from app.sources.arxiv import content_terms
from app.sources.models import Paper

API_URL = "https://huggingface.co/api/daily_papers"
MIN_INTERVAL_SECONDS = 1.0
TIMEOUT_SECONDS = 25.0
MAX_RESULTS = 40
MONTH_LIMIT = 100  # the API rejects a larger limit

_ARXIV_ID_RE = re.compile(r"^\d{4}\.\d{4,5}$")
_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_WORD_RE = re.compile(r"[a-z0-9]+")


class HuggingFaceError(Exception):
    """Raised when Hugging Face gives no usable response."""


def current_month(now: datetime | None = None) -> str:
    """Return the current UTC month as YYYY-MM."""
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m")


def _clean(value: object) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _stem(word: str) -> str:
    """Small suffix stripper so 'phases' matches 'phase' and 'increasing' matches 'increased'."""
    word = word.lower()
    if word.endswith("ies") and len(word) > 4:
        word = word[:-3] + "y"
    elif word.endswith("ing") and len(word) > 5:
        word = word[:-3]
    elif word.endswith("ed") and len(word) > 4:
        word = word[:-2]
    elif word.endswith("es") and len(word) > 4:
        word = word[:-2]
    elif word.endswith("s") and len(word) > 3 and not word.endswith("ss"):
        word = word[:-1]
    if len(word) > 3 and word.endswith("e"):
        word = word[:-1]
    return word


def match_score(terms: list[str], text: str) -> int:
    """Count how many topic words appear in text (whole words, after stemming)."""
    tokens = set(_WORD_RE.findall(text.lower()))
    token_stems = {_stem(token) for token in tokens}
    score = 0
    for term in terms:
        if term in tokens or _stem(term) in token_stems:
            score += 1
    return score


def _parse_items(payload: object) -> list[tuple[Paper, str, int]]:
    """Return (paper, searchable text, upvotes) for every usable item."""
    if not isinstance(payload, list):
        raise HuggingFaceError("Hugging Face API returned an unexpected response")

    items: list[tuple[Paper, str, int]] = []
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        paper_data = entry.get("paper")
        if not isinstance(paper_data, dict):
            paper_data = {}

        paper_id = _clean(paper_data.get("id"))
        title = html.unescape(_clean(paper_data.get("title") or entry.get("title")))
        if not paper_id or not title:
            continue

        summary = html.unescape(_clean(paper_data.get("summary") or entry.get("summary")))

        authors: list[str] = []
        raw_authors = paper_data.get("authors")
        if isinstance(raw_authors, list):
            for author in raw_authors:
                if isinstance(author, dict):
                    name = _clean(author.get("name"))
                    if name:
                        authors.append(name)

        published = _clean(paper_data.get("publishedAt") or entry.get("publishedAt"))
        year = int(published[:4]) if published[:4].isdigit() else None

        keywords: list[str] = []
        raw_keywords = paper_data.get("ai_keywords")
        if isinstance(raw_keywords, list):
            keywords = [_clean(word) for word in raw_keywords if _clean(word)]

        upvotes = paper_data.get("upvotes")
        if isinstance(upvotes, bool) or not isinstance(upvotes, int):
            upvotes = 0

        paper = Paper(
            title=title,
            authors=authors,
            year=year,
            abstract=summary,
            link=f"https://huggingface.co/papers/{paper_id}",
            source="huggingface",
            arxiv_id=paper_id if _ARXIV_ID_RE.match(paper_id) else None,
            pdf_url=f"https://arxiv.org/pdf/{paper_id}" if _ARXIV_ID_RE.match(paper_id) else None,
            venue="Hugging Face Daily Papers",
        )
        search_text = " ".join([title, summary, " ".join(keywords)])
        items.append((paper, search_text, upvotes))
    return items


def parse_response(payload: object) -> list[Paper]:
    """Parse a daily papers response into papers, without topic filtering."""
    return [paper for paper, _, _ in _parse_items(payload)]


# One limiter and one client for the whole app.
SHARED_LIMITER = RateLimiter(min_interval=MIN_INTERVAL_SECONDS)
_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    """Return the shared client, limited to one connection."""
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(TIMEOUT_SECONDS),
            limits=httpx.Limits(max_connections=1, max_keepalive_connections=1),
        )
    return _client


async def close_client() -> None:
    """Close the shared client. Call this when the app shuts down."""
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None


async def search(
    topic: str,
    max_results: int = 8,
    *,
    month: str | None = None,
    client: httpx.AsyncClient | None = None,
    limiter: RateLimiter | None = None,
) -> list[Paper]:
    """Search the Hugging Face paper list of one month for a topic.

    The list is filtered locally by topic words, then ranked by the number of
    matched words and by upvotes. Returns an empty list when nothing matches.
    """
    if not topic.strip():
        raise ValueError("topic must not be empty")
    if max_results < 1:
        raise ValueError("max_results must be at least 1")
    max_results = min(max_results, MAX_RESULTS)

    chosen_month = month or config.hf_papers_month() or current_month()
    if not _MONTH_RE.match(chosen_month):
        raise ValueError("month must look like YYYY-MM")

    terms = content_terms(topic)
    if not terms:
        return []

    params = {"month": chosen_month, "limit": MONTH_LIMIT}
    try:
        response = await get_with_retries(
            client or get_client(),
            API_URL,
            params=params,
            limiter=limiter or SHARED_LIMITER,
        )
    except httpx.HTTPError as exc:
        raise HuggingFaceError(
            f"Hugging Face API request failed ({type(exc).__name__})"
        ) from exc

    if response.status_code != 200:
        raise HuggingFaceError(
            f"Hugging Face API returned HTTP {response.status_code}"
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise HuggingFaceError("Hugging Face API returned invalid JSON") from exc
    if isinstance(payload, dict) and payload.get("error"):
        raise HuggingFaceError(f"Hugging Face API error: {payload['error']}")

    items = _parse_items(payload)
    required = 1 if len(terms) == 1 else 2
    scored: list[tuple[int, int, Paper]] = []
    for paper, text, upvotes in items:
        score = match_score(terms, text)
        if score >= required:
            scored.append((score, upvotes, paper))
    scored.sort(key=lambda item: (-item[0], -item[1]))
    return [paper for _, _, paper in scored[:max_results]]
