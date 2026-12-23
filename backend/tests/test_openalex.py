import asyncio

import httpx
import pytest

from app.core import http as core_http
from app.core.limiter import RateLimiter
from app.sources import openalex as oa


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def make_limiter() -> tuple[RateLimiter, FakeClock]:
    clock = FakeClock()
    limiter = RateLimiter(min_interval=oa.MIN_INTERVAL_SECONDS, clock=clock.monotonic, sleep=clock.sleep)
    return limiter, clock


def make_client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def fake_sleep(recorded: list[float]):
    async def sleep(seconds: float) -> None:
        recorded.append(seconds)

    return sleep


SAMPLE = {
    "meta": {"count": 3},
    "results": [
        {
            "id": "https://openalex.org/W1",
            "doi": "https://doi.org/10.18653/v1/2023.emnlp-main.495",
            "title": "Active Retrieval Augmented Generation",
            "publication_year": 2023,
            "authorships": [
                {"author": {"display_name": "Zhengbao Jiang"}},
                {"author": {"display_name": "Frank F. Xu"}},
            ],
            "primary_location": {
                "landing_page_url": "https://doi.org/10.18653/v1/2023.emnlp-main.495",
                "pdf_url": "https://aclanthology.org/2023.emnlp-main.495.pdf",
                "source": {"display_name": "EMNLP"},
            },
            "abstract_inverted_index": {
                "Active": [0],
                "retrieval": [1],
                "works": [2, 4],
                "well": [3],
            },
            "cited_by_count": 42,
            "type": "article",
            "ids": {"arxiv": "https://arxiv.org/abs/2305.06983v2"},
        },
        {
            "id": "https://openalex.org/W2",
            "doi": None,
            "title": "A paper with almost nothing",
            "publication_year": None,
            "authorships": None,
            "primary_location": None,
            "abstract_inverted_index": None,
            "cited_by_count": None,
            "ids": None,
        },
        {
            "id": "https://openalex.org/W3",
            "doi": "https://doi.org/10.1000/abc",
            "title": "   ",
            "publication_year": 2020,
            "authorships": [],
            "primary_location": {},
            "ids": {},
        },
    ],
}


def test_parse_response_extracts_basics_and_rebuilds_the_abstract():
    papers = oa.parse_response(SAMPLE)

    assert len(papers) == 2  # the entry without a title is skipped

    first = papers[0]
    assert first.title == "Active Retrieval Augmented Generation"
    assert first.authors == ["Zhengbao Jiang", "Frank F. Xu"]
    assert first.year == 2023
    assert first.abstract == "Active retrieval works well works"
    assert first.link == "https://doi.org/10.18653/v1/2023.emnlp-main.495"
    assert first.source == "openalex"
    assert first.doi == "10.18653/v1/2023.emnlp-main.495"
    assert first.arxiv_id == "2305.06983"
    # The arXiv PDF is preferred because arXiv allows embedding.
    assert first.pdf_url == "https://arxiv.org/pdf/2305.06983"
    assert first.venue == "EMNLP"
    assert first.cited_by_count == 42

    second = papers[1]
    assert second.title == "A paper with almost nothing"
    assert second.authors == []
    assert second.year is None
    assert second.abstract == ""
    assert second.link == "https://openalex.org/W2"  # falls back to the OpenAlex page
    assert second.doi is None
    assert second.arxiv_id is None
    assert second.pdf_url is None
    assert second.venue is None
    assert second.cited_by_count is None


def test_search_sends_query_select_and_optional_key_and_mailto():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["host"] = request.url.host
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={"results": []})

    limiter, _ = make_limiter()

    async def run():
        async with make_client(handler) as client:
            return await oa.search(
                "Agentic AI", 8, client=client, limiter=limiter,
                api_key="test-key", mailto="me@example.com",
            )

    assert asyncio.run(run()) == []
    assert captured["host"] == "api.openalex.org"
    assert captured["search"] == "Agentic AI"
    assert captured["per_page"] == "8"
    assert "abstract_inverted_index" in captured["select"]
    assert captured["api_key"] == "test-key"
    assert captured["mailto"] == "me@example.com"


def test_search_omits_key_and_mailto_when_not_configured(monkeypatch):
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={"results": []})

    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    monkeypatch.delenv("OPENALEX_MAILTO", raising=False)
    limiter, _ = make_limiter()

    async def run():
        async with make_client(handler) as client:
            await oa.search("AI", 5, client=client, limiter=limiter)

    asyncio.run(run())
    assert "api_key" not in captured
    assert "mailto" not in captured


@pytest.mark.parametrize(
    ("make_response", "expected"),
    [
        (lambda request: httpx.Response(200, json={"message": "nope"}), "unexpected"),
        (lambda request: httpx.Response(200, text="<html>not json</html>"), "invalid JSON"),
        (lambda request: httpx.Response(403, json={"error": "budget"}), "OPENALEX_API_KEY"),
        (lambda request: httpx.Response(500, json={"error": "boom"}), "HTTP 500"),
    ],
)
def test_bad_response_raises_clear_error(monkeypatch, make_response, expected):
    sleeps: list[float] = []
    monkeypatch.setattr(core_http, "sleep", fake_sleep(sleeps))
    limiter, _ = make_limiter()

    def handler(request: httpx.Request) -> httpx.Response:
        return make_response(request)

    async def run():
        async with make_client(handler) as client:
            await oa.search("AI", 5, client=client, limiter=limiter, api_key="k")

    with pytest.raises(oa.OpenAlexError, match=expected):
        asyncio.run(run())


def test_rate_limit_retries_then_succeeds(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(core_http, "sleep", fake_sleep(sleeps))
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, text="Too Many Requests")
        return httpx.Response(200, json={"results": []})

    limiter, clock = make_limiter()

    async def run():
        async with make_client(handler) as client:
            return await oa.search("AI", 5, client=client, limiter=limiter, api_key="k")

    assert asyncio.run(run()) == []
    assert len(calls) == 2
    assert sleeps == [core_http.BASE_DELAY_SECONDS]
    assert clock.slept == [oa.MIN_INTERVAL_SECONDS]
