"""arXiv source connector.

Uses the public arXiv API only (no crawling). All callers in the app share one
RateLimiter and one HTTP connection, so arXiv sees at most one request every
3 seconds. Run one Uvicorn worker so the limiter is shared.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import httpx

from app.core.http import get_with_retries
from app.core.limiter import RateLimiter
from app.sources.models import Paper

API_URL = "https://export.arxiv.org/api/query"
MIN_INTERVAL_SECONDS = 3.0
TIMEOUT_SECONDS = 20.0
MAX_RESULTS = 40
USER_AGENT = "ResearchMate/0.1 (academic research assistant)"

_ATOM_NS = "http://www.w3.org/2005/Atom"
_ATOM = {"a": _ATOM_NS}

_STOP_WORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how",
        "in", "is", "it", "of", "on", "or", "the", "to", "what", "with",
    }
)


class ArxivError(Exception):
    """Raised when the arXiv API gives no usable response."""


def _clean(text: str | None) -> str:
    """Collapse the newlines and extra spaces that arXiv puts in text fields."""
    return " ".join((text or "").split())


def build_query(topic: str) -> str:
    """Turn a free-text topic into an arXiv API search query.

    Only letters and digits from the topic reach the query, so quotes, colons
    and other symbols cannot break the query syntax.
    """
    words = re.findall(r"[A-Za-z0-9]+", topic.lower())
    terms = [w for w in words if w not in _STOP_WORDS]
    if not terms:
        # No useful words: fall back to a quoted phrase, without quotes or backslashes.
        safe = _clean(re.sub(r'["\\]', " ", topic))
        if not safe:
            raise ValueError("topic must contain at least one word")
        return f'all:"{safe}"'
    # Remove duplicates but keep the original order.
    unique = list(dict.fromkeys(terms))
    return " AND ".join(f"all:{term}" for term in unique)


# One limiter and one client for the whole app.
SHARED_LIMITER = RateLimiter(min_interval=MIN_INTERVAL_SECONDS)
_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    """Return the shared client, limited to one connection."""
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(TIMEOUT_SECONDS),
            headers={"User-Agent": USER_AGENT},
            limits=httpx.Limits(max_connections=1, max_keepalive_connections=1),
        )
    return _client


async def close_client() -> None:
    """Close the shared client. Call this when the app shuts down."""
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None


def parse_feed(xml_text: str) -> list[Paper]:
    """Parse an arXiv Atom response into papers.

    Raises ArxivError if the text is not a valid Atom feed. Entries without a
    title or a link are skipped, so no incomplete paper is returned.
    """
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ArxivError("arXiv API returned a response that is not valid XML") from exc
    if root.tag != f"{{{_ATOM_NS}}}feed":
        raise ArxivError("arXiv API returned XML that is not an Atom feed")

    papers: list[Paper] = []
    for entry in root.findall("a:entry", _ATOM):
        title = _clean(entry.findtext("a:title", default="", namespaces=_ATOM))
        if not title:
            continue

        link = ""
        for link_el in entry.findall("a:link", _ATOM):
            if link_el.get("rel") == "alternate":
                link = link_el.get("href", "").strip()
                break
        if not link:
            link = _clean(entry.findtext("a:id", default="", namespaces=_ATOM))
        if not link:
            continue

        authors = [
            _clean(name.text)
            for name in entry.findall("a:author/a:name", _ATOM)
            if _clean(name.text)
        ]

        published = _clean(entry.findtext("a:published", default="", namespaces=_ATOM))
        year = int(published[:4]) if published[:4].isdigit() else None

        papers.append(
            Paper(
                title=title,
                authors=authors,
                year=year,
                abstract=_clean(entry.findtext("a:summary", default="", namespaces=_ATOM)),
                link=link,
                source="arxiv",
            )
        )
    return papers


async def search(
    topic: str,
    max_results: int = 8,
    *,
    client: httpx.AsyncClient | None = None,
    limiter: RateLimiter | None = None,
) -> list[Paper]:
    """Search arXiv for a topic. Returns an empty list when nothing matches."""
    if not topic.strip():
        raise ValueError("topic must not be empty")
    if max_results < 1:
        raise ValueError("max_results must be at least 1")
    max_results = min(max_results, MAX_RESULTS)

    params = {
        "search_query": build_query(topic),
        "start": 0,
        "max_results": max_results,
        "sortBy": "relevance",
        "sortOrder": "descending",
    }
    try:
        response = await get_with_retries(
            client or get_client(),
            API_URL,
            params=params,
            limiter=limiter or SHARED_LIMITER,
        )
    except httpx.HTTPError as exc:
        raise ArxivError(f"arXiv API request failed ({type(exc).__name__})") from exc

    if response.status_code != 200:
        raise ArxivError(f"arXiv API returned HTTP {response.status_code}")
    return parse_feed(response.text)
