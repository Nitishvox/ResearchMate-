"""OpenAlex source connector.

Uses the official OpenAlex Works API only (no crawling). No key is needed.
OPENALEX_API_KEY and OPENALEX_MAILTO are sent when they are set. All callers
share one limiter and one HTTP connection. Run one Uvicorn worker so the
limiter is shared.
"""

from __future__ import annotations

import re

import httpx

from app.core import config
from app.core.http import get_with_retries
from app.core.limiter import RateLimiter
from app.sources.models import Paper

API_URL = "https://api.openalex.org/works"
MIN_INTERVAL_SECONDS = 0.2  # 5 requests per second, below the OpenAlex limit of 10
TIMEOUT_SECONDS = 20.0
MAX_RESULTS = 40
SELECT_FIELDS = (
    "id,doi,title,publication_year,authorships,primary_location,"
    "abstract_inverted_index,cited_by_count,type,ids"
)
USER_AGENT = "ResearchMate/0.1 (academic research assistant)"

_ARXIV_LINK_RE = re.compile(
    r"^https?://(?:www\.)?arxiv\.org/(?:abs|pdf)/", re.IGNORECASE
)
_VERSION_RE = re.compile(r"v\d+$", re.IGNORECASE)


class OpenAlexError(Exception):
    """Raised when OpenAlex gives no usable response."""


def _clean(value: object) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _int_or_none(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _strip_doi(value: object) -> str:
    """Turn 'https://doi.org/10.x/y' or 'doi:10.x/y' into '10.x/y'."""
    text = _clean(value)
    lower = text.lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "doi:"):
        if lower.startswith(prefix):
            return text[len(prefix):].strip()
    return text


def _arxiv_id(ids: object) -> str:
    if not isinstance(ids, dict):
        return ""
    value = _clean(ids.get("arxiv"))
    if not value:
        return ""
    value = _ARXIV_LINK_RE.sub("", value)
    if value.lower().endswith(".pdf"):
        value = value[:-4]
    return _VERSION_RE.sub("", value).strip()


def _abstract(inverted: object) -> str:
    """Rebuild the abstract text from OpenAlex's inverted word index."""
    if not isinstance(inverted, dict):
        return ""
    placed: list[tuple[int, str]] = []
    for word, positions in inverted.items():
        if not isinstance(word, str) or not isinstance(positions, list):
            continue
        for pos in positions:
            if isinstance(pos, int) and not isinstance(pos, bool) and pos >= 0:
                placed.append((pos, word))
    placed.sort(key=lambda item: item[0])
    return " ".join(word for _, word in placed)


def parse_response(payload: object) -> list[Paper]:
    """Parse an OpenAlex works response into papers.

    Missing abstract, authors or year become "", [] or None. A paper without a
    title or a link is skipped. Raises OpenAlexError for a bad payload.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise OpenAlexError("OpenAlex API returned an unexpected response")

    papers: list[Paper] = []
    for item in payload["results"]:
        if not isinstance(item, dict):
            continue
        title = _clean(item.get("title"))
        if not title:
            continue

        doi = _strip_doi(item.get("doi"))
        arxiv_id = _arxiv_id(item.get("ids"))

        authors: list[str] = []
        authorships = item.get("authorships")
        if isinstance(authorships, list):
            for authorship in authorships:
                if not isinstance(authorship, dict):
                    continue
                author = authorship.get("author")
                if isinstance(author, dict):
                    name = _clean(author.get("display_name"))
                    if name:
                        authors.append(name)

        location = item.get("primary_location")
        if not isinstance(location, dict):
            location = {}
        link = _clean(location.get("landing_page_url"))
        if not link and doi:
            link = f"https://doi.org/{doi}"
        if not link:
            link = _clean(item.get("id"))
        if not link:
            continue

        # Prefer the arXiv PDF when it exists: arXiv allows embedding, while
        # many publisher PDF links refuse to load inside a frame.
        pdf_url = f"https://arxiv.org/pdf/{arxiv_id}" if arxiv_id else _clean(location.get("pdf_url"))
        if pdf_url and not pdf_url.lower().startswith(("http://", "https://")):
            pdf_url = ""

        source_info = location.get("source")
        venue = _clean(source_info.get("display_name")) if isinstance(source_info, dict) else ""

        papers.append(
            Paper(
                title=title,
                authors=authors,
                year=_int_or_none(item.get("publication_year")),
                abstract=_abstract(item.get("abstract_inverted_index")),
                link=link,
                source="openalex",
                doi=doi or None,
                arxiv_id=arxiv_id or None,
                pdf_url=pdf_url or None,
                venue=venue or None,
                cited_by_count=_int_or_none(item.get("cited_by_count")),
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


async def search(
    topic: str,
    max_results: int = 8,
    *,
    client: httpx.AsyncClient | None = None,
    limiter: RateLimiter | None = None,
    api_key: str | None = None,
    mailto: str | None = None,
) -> list[Paper]:
    """Search OpenAlex for a topic. Returns an empty list when nothing matches."""
    if not topic.strip():
        raise ValueError("topic must not be empty")
    if max_results < 1:
        raise ValueError("max_results must be at least 1")
    max_results = min(max_results, MAX_RESULTS)

    params: dict[str, str | int] = {
        "search": topic.strip(),
        "per_page": max_results,
        "select": SELECT_FIELDS,
    }
    key = api_key if api_key is not None else config.openalex_api_key()
    if key:
        params["api_key"] = key
    email = mailto if mailto is not None else config.openalex_mailto()
    if email:
        params["mailto"] = email

    try:
        response = await get_with_retries(
            client or get_client(),
            API_URL,
            params=params,
            limiter=limiter or SHARED_LIMITER,
            headers={"User-Agent": USER_AGENT},
            max_retries=1,  # anonymous OpenAlex can stay busy for a while; do not stall the search
        )
    except httpx.HTTPError as exc:
        raise OpenAlexError(
            f"OpenAlex API request failed ({type(exc).__name__})"
        ) from exc

    if response.status_code in (401, 403):
        raise OpenAlexError(
            f"OpenAlex refused the request (HTTP {response.status_code}). "
            "Add a free OPENALEX_API_KEY to backend/.env and try again."
        )
    if response.status_code == 429:
        raise OpenAlexError(
            "OpenAlex is rate limited for anonymous use (HTTP 429). "
            "Try again in a minute, or add a free OPENALEX_API_KEY to backend/.env."
        )
    if response.status_code != 200:
        raise OpenAlexError(f"OpenAlex API returned HTTP {response.status_code}")

    try:
        payload = response.json()
    except ValueError as exc:
        raise OpenAlexError("OpenAlex API returned invalid JSON") from exc
    return parse_response(payload)
