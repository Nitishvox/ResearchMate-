"""Semantic Scholar source connector.

Uses the official Academic Graph API only. The API key is read from the
SEMANTIC_SCHOLAR_API_KEY environment variable and is never written in code.
All callers in the app share one limiter (1 request per second) and one HTTP
connection.
"""

from __future__ import annotations

import os

import httpx

from app.core.http import get_with_retries
from app.core.limiter import RateLimiter
from app.sources.models import Paper

API_URL = "https://api.semanticscholar.org/graph/v1/paper/search"
API_KEY_ENV = "SEMANTIC_SCHOLAR_API_KEY"
MIN_INTERVAL_SECONDS = 1.0
TIMEOUT_SECONDS = 20.0
MAX_RESULTS = 40
FIELDS = "title,authors,year,abstract,url,paperId,externalIds,openAccessPdf"
_PAPER_URL = "https://www.semanticscholar.org/paper/"


class SemanticScholarError(Exception):
    """Raised when Semantic Scholar gives no usable response."""


def _clean(value: object) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def get_api_key() -> str:
    """Read the API key from the environment."""
    key = os.environ.get(API_KEY_ENV, "").strip()
    if not key:
        raise SemanticScholarError(
            f"{API_KEY_ENV} is not set. Add your Semantic Scholar API key to the environment."
        )
    return key


def parse_response(payload: object) -> list[Paper]:
    """Parse a Semantic Scholar search response into papers.

    Missing abstract, year or authors become "", None or []. A paper without a
    title or a link is skipped. Raises SemanticScholarError for a bad payload.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise SemanticScholarError("Semantic Scholar API returned an unexpected response")

    papers: list[Paper] = []
    for item in payload["data"]:
        if not isinstance(item, dict):
            continue
        title = _clean(item.get("title"))
        paper_id = _clean(item.get("paperId"))
        link = _clean(item.get("url")) or (f"{_PAPER_URL}{paper_id}" if paper_id else "")
        if not title or not link:
            continue

        authors: list[str] = []
        raw_authors = item.get("authors")
        if isinstance(raw_authors, list):
            for author in raw_authors:
                if isinstance(author, dict):
                    name = _clean(author.get("name"))
                    if name:
                        authors.append(name)

        year = item.get("year")
        if isinstance(year, bool) or not isinstance(year, int):
            year = None

        doi = ""
        arxiv_id = ""
        external = item.get("externalIds")
        if isinstance(external, dict):
            doi = _clean(external.get("DOI"))
            arxiv_id = _clean(external.get("ArXiv"))

        pdf_url = ""
        open_pdf = item.get("openAccessPdf")
        if isinstance(open_pdf, dict):
            pdf_url = _clean(open_pdf.get("url"))
        if arxiv_id:
            # arXiv PDFs can be embedded in the reader; publisher PDFs often cannot.
            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}"

        papers.append(
            Paper(
                title=title,
                authors=authors,
                year=year,
                abstract=_clean(item.get("abstract")),
                link=link,
                source="semantic_scholar",
                doi=doi or None,
                arxiv_id=arxiv_id or None,
                pdf_url=pdf_url or None,
            )
        )
    return papers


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
    client: httpx.AsyncClient | None = None,
    limiter: RateLimiter | None = None,
    api_key: str | None = None,
) -> list[Paper]:
    """Search Semantic Scholar for a topic. Returns an empty list when nothing matches."""
    if not topic.strip():
        raise ValueError("topic must not be empty")
    if max_results < 1:
        raise ValueError("max_results must be at least 1")
    max_results = min(max_results, MAX_RESULTS)

    key = api_key.strip() if api_key else get_api_key()
    params = {"query": topic.strip(), "limit": max_results, "fields": FIELDS}
    try:
        response = await get_with_retries(
            client or get_client(),
            API_URL,
            params=params,
            limiter=limiter or SHARED_LIMITER,
            headers={"x-api-key": key},
        )
    except httpx.HTTPError as exc:
        raise SemanticScholarError(
            f"Semantic Scholar API request failed ({type(exc).__name__})"
        ) from exc

    if response.status_code == 429:
        raise SemanticScholarError(
            "Semantic Scholar API is rate limited (HTTP 429). Try again later."
        )
    if response.status_code != 200:
        raise SemanticScholarError(
            f"Semantic Scholar API returned HTTP {response.status_code}"
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise SemanticScholarError("Semantic Scholar API returned invalid JSON") from exc
    return parse_response(payload)
