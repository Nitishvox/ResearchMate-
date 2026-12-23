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
_ARXIV_NS = "http://arxiv.org/schemas/atom"
_ARXIV = {"arxiv": _ARXIV_NS}
_ARXIV_ID_RE = re.compile(r"v\d+$")

# Words that do not help an arXiv search: grammar words and request words such as
# "provide me a research paper about". They are dropped before the query is built.
_STOP_WORDS = frozenset(
    {
        "a", "about", "above", "across", "after", "again", "against", "all", "along",
        "also", "am", "among", "an", "and", "any", "are", "around", "article",
        "articles", "as", "at", "be", "been", "before", "being", "below", "between",
        "brief", "but", "by", "can", "concerning", "could", "current", "describe",
        "did", "do", "does", "down", "during", "each", "explain", "find", "for", "from",
        "further", "get", "give", "had", "has", "have", "he", "hello", "help", "her",
        "here", "hi", "his", "how", "i", "if", "in", "info", "information", "into",
        "is", "it", "its", "just", "know", "latest", "let", "like", "list", "may",
        "me", "might", "mine", "more", "most", "must", "my", "need", "new", "no",
        "nor", "not", "now", "of", "off", "on", "once", "only", "onto", "or",
        "other", "our", "out", "over", "own", "paper", "papers", "per", "please",
        "provide", "recent", "recently", "regarding", "related", "report", "research",
        "same", "shall", "she", "show", "so", "some", "such", "summary", "tell",
        "than", "thank", "thanks", "that", "the", "their", "them", "then", "there",
        "these", "they", "this", "those", "through", "to", "today", "too", "topic",
        "under", "upon", "us", "use", "used", "using", "versus", "very", "via", "vs",
        "want", "was", "we", "were", "what", "when", "where", "which", "who", "whom",
        "whose", "why", "will", "with", "within", "without", "would", "write", "you",
        "your",
    }
)

# Common spelling mistakes mapped to the right word before the stop-word check.
_TYPOS = {
    "adn": "and",
    "algoritm": "algorithm",
    "algoritms": "algorithms",
    "artifical": "artificial",
    "climat": "climate",
    "developement": "development",
    "educaton": "education",
    "enviroment": "environment",
    "goverment": "government",
    "heathcare": "healthcare",
    "helth": "health",
    "helthcare": "healthcare",
    "inteligence": "intelligence",
    "intelligance": "intelligence",
    "medecine": "medicine",
    "phisics": "physics",
    "quantom": "quantum",
    "reaserch": "research",
    "recieve": "receive",
    "reearch": "research",
    "reserch": "research",
    "teh": "the",
    "thier": "their",
}


class ArxivError(Exception):
    """Raised when the arXiv API gives no usable response."""


def _clean(text: str | None) -> str:
    """Collapse the newlines and extra spaces that arXiv puts in text fields."""
    return " ".join((text or "").split())


def _content_terms(topic: str) -> list[str]:
    """Return the useful search words of a topic, without duplicates."""
    words = re.findall(r"[A-Za-z0-9]+", topic.lower())
    fixed = [_TYPOS.get(w, w) for w in words]
    terms = [w for w in fixed if w not in _STOP_WORDS]
    # Remove duplicates but keep the original order.
    return list(dict.fromkeys(terms))


def content_terms(topic: str) -> list[str]:
    """Public name for the shared topic-word helper used by other sources."""
    return _content_terms(topic)


def build_query(topic: str) -> str:
    """Turn a free-text topic into an arXiv API search query.

    Only letters and digits from the topic reach the query, so quotes, colons
    and other symbols cannot break the query syntax. Request words such as
    "provide me a research paper about" are dropped.
    """
    terms = _content_terms(topic)
    if not terms:
        # No useful words: fall back to a quoted phrase, without quotes or backslashes.
        safe = _clean(re.sub(r'["\\]', " ", topic))
        if not safe:
            raise ValueError("topic must contain at least one word")
        return f'all:"{safe}"'
    return " AND ".join(f"all:{term}" for term in terms)


def build_relaxed_query(topic: str) -> str | None:
    """Return a looser query that accepts any of the topic words, or None.

    Used only when the strict query finds nothing. Needs at least three words,
    so the result stays related to the topic.
    """
    terms = _content_terms(topic)
    if len(terms) < 3:
        return None
    return " OR ".join(f"all:{term}" for term in terms)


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

        entry_id = _clean(entry.findtext("a:id", default="", namespaces=_ATOM))
        arxiv_id = _ARXIV_ID_RE.sub("", entry_id.rsplit("/", 1)[-1]) if entry_id else ""
        doi = _clean(entry.findtext("arxiv:doi", default="", namespaces=_ARXIV))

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
                doi=doi or None,
                arxiv_id=arxiv_id or None,
                # arXiv PDFs allow embedding, so the side-by-side reader can show them.
                pdf_url=f"https://arxiv.org/pdf/{arxiv_id}" if arxiv_id else None,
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

    queries = [build_query(topic)]
    relaxed = build_relaxed_query(topic)
    if relaxed and relaxed not in queries:
        queries.append(relaxed)

    http = client or get_client()
    papers: list[Paper] = []
    for query in queries:
        params = {
            "search_query": query,
            "start": 0,
            "max_results": max_results,
            "sortBy": "relevance",
            "sortOrder": "descending",
        }
        try:
            response = await get_with_retries(
                http,
                API_URL,
                params=params,
                limiter=limiter or SHARED_LIMITER,
            )
        except httpx.HTTPError as exc:
            raise ArxivError(f"arXiv API request failed ({type(exc).__name__})") from exc

        if response.status_code != 200:
            raise ArxivError(f"arXiv API returned HTTP {response.status_code}")
        papers = parse_feed(response.text)
        if papers:
            break
    return papers
