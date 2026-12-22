"""arXiv source connector.

Uses the public arXiv API only (no crawling). All callers in the app share one
RateLimiter and one HTTP connection, so arXiv sees at most one request every
3 seconds.
"""

from __future__ import annotations

import asyncio
import re
import time
import xml.etree.ElementTree as ET

import httpx
from pydantic import BaseModel

API_URL = "https://export.arxiv.org/api/query"
MIN_INTERVAL_SECONDS = 3.0
USER_AGENT = "ResearchMate/0.1 (academic research assistant)"

_ATOM = {
    "a": "http://www.w3.org/2005/Atom",
}

_STOP_WORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how",
        "in", "is", "it", "of", "on", "or", "the", "to", "what", "with",
    }
)


class ArxivPaper(BaseModel):
    title: str
    authors: list[str]
    year: int | None
    abstract: str
    link: str


def _clean(text: str | None) -> str:
    """Collapse the newlines and extra spaces that arXiv puts in text fields."""
    return " ".join((text or "").split())


def build_query(topic: str) -> str:
    """Turn a free-text topic into an arXiv API search query."""
    words = re.findall(r"[A-Za-z0-9]+", topic.lower())
    terms = [w for w in words if w not in _STOP_WORDS]
    if not terms:
        return f'all:"{_clean(topic)}"'
    # Remove duplicates but keep the original order.
    unique = list(dict.fromkeys(terms))
    return " AND ".join(f"all:{term}" for term in unique)


class RateLimiter:
    """Shared limiter: every caller waits until the interval has passed."""

    def __init__(
        self,
        min_interval: float = MIN_INTERVAL_SECONDS,
        clock=time.monotonic,
        sleep=asyncio.sleep,
    ) -> None:
        self._min_interval = min_interval
        self._clock = clock
        self._sleep = sleep
        self._lock = asyncio.Lock()
        self._last_request: float | None = None

    async def acquire(self) -> None:
        async with self._lock:
            if self._last_request is not None:
                wait = self._min_interval - (self._clock() - self._last_request)
                if wait > 0:
                    await self._sleep(wait)
            self._last_request = self._clock()


# One limiter and one client for the whole app.
SHARED_LIMITER = RateLimiter()
_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    """Return the shared client, limited to one connection."""
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0),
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


def parse_feed(xml_text: str) -> list[ArxivPaper]:
    """Parse an arXiv Atom response into papers."""
    root = ET.fromstring(xml_text)
    papers: list[ArxivPaper] = []
    for entry in root.findall("a:entry", _ATOM):
        authors = [
            _clean(name.text)
            for name in entry.findall("a:author/a:name", _ATOM)
            if _clean(name.text)
        ]

        published = _clean(entry.findtext("a:published", default="", namespaces=_ATOM))
        year = int(published[:4]) if published[:4].isdigit() else None

        link = ""
        for link_el in entry.findall("a:link", _ATOM):
            if link_el.get("rel") == "alternate":
                link = link_el.get("href", "").strip()
                break
        if not link:
            link = _clean(entry.findtext("a:id", default="", namespaces=_ATOM))

        papers.append(
            ArxivPaper(
                title=_clean(entry.findtext("a:title", default="", namespaces=_ATOM)),
                authors=authors,
                year=year,
                abstract=_clean(entry.findtext("a:summary", default="", namespaces=_ATOM)),
                link=link,
            )
        )
    return papers


async def search(
    topic: str,
    max_results: int = 8,
    *,
    client: httpx.AsyncClient | None = None,
    limiter: RateLimiter | None = None,
) -> list[ArxivPaper]:
    """Search arXiv for a topic and return papers with title, authors, year, abstract and link."""
    if not topic.strip():
        raise ValueError("topic must not be empty")
    if max_results < 1:
        raise ValueError("max_results must be at least 1")

    params = {
        "search_query": build_query(topic),
        "start": 0,
        "max_results": max_results,
        "sortBy": "relevance",
        "sortOrder": "descending",
    }
    await (limiter or SHARED_LIMITER).acquire()
    response = await (client or get_client()).get(API_URL, params=params)
    response.raise_for_status()
    return parse_feed(response.text)
