import asyncio
import json
from pathlib import Path

import httpx
import pytest

from app.core import http as core_http
from app.core.limiter import RateLimiter
from app.sources import semantic_scholar as s2

FIXTURE = Path(__file__).parent / "fixtures" / "s2_sample.json"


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
    limiter = RateLimiter(min_interval=1.0, clock=clock.monotonic, sleep=clock.sleep)
    return limiter, clock


def make_client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def sample_handler(captured: dict | None = None):
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def handler(request: httpx.Request) -> httpx.Response:
        if captured is not None:
            captured["api_key"] = request.headers.get("x-api-key")
            captured.update(dict(request.url.params))
        return httpx.Response(200, json=payload)

    return handler


def fake_sleep(recorded: list[float]):
    async def sleep(seconds: float) -> None:
        recorded.append(seconds)

    return sleep


def test_search_parses_sample_response(monkeypatch):
    monkeypatch.setenv("SEMANTIC_SCHOLAR_API_KEY", "test-key")
    captured: dict = {}
    limiter, _ = make_limiter()

    async def run():
        async with make_client(sample_handler(captured)) as client:
            return await s2.search("Impact of AI on healthcare", 1000, client=client, limiter=limiter)

    papers = asyncio.run(run())

    assert len(papers) == 3

    first = papers[0]
    assert first.title == "Artificial Intelligence in Healthcare: A Review"
    assert first.authors == ["Ada Lovelace", "Grace Hopper"]
    assert first.year == 2024
    assert first.abstract == "We review AI applications in diagnosis and care delivery."
    assert first.link == "https://www.semanticscholar.org/paper/abc123"
    assert first.source == "semantic_scholar"

    # Null abstract, year, authors and url.
    second = papers[1]
    assert second.title == "Ethics of Clinical Machine Learning"
    assert second.authors == []
    assert second.year is None
    assert second.abstract == ""
    assert second.link == "https://www.semanticscholar.org/paper/def456"

    # Missing keys entirely.
    third = papers[2]
    assert third.title == "Diagnosis with Deep Learning"
    assert third.authors == []
    assert third.year is None
    assert third.abstract == ""
    assert third.link == "https://www.semanticscholar.org/paper/ghi789"

    assert captured["api_key"] == "test-key"
    assert captured["query"] == "Impact of AI on healthcare"
    assert captured["limit"] == str(s2.MAX_RESULTS)
    assert "abstract" in captured["fields"]


def test_search_returns_empty_list_when_there_are_no_results():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"total": 0, "offset": 0, "data": []})

    limiter, _ = make_limiter()

    async def run():
        async with make_client(handler) as client:
            return await s2.search("quantum banana", client=client, limiter=limiter, api_key="test-key")

    assert asyncio.run(run()) == []


def test_missing_api_key_raises_clear_error(monkeypatch):
    monkeypatch.delenv("SEMANTIC_SCHOLAR_API_KEY", raising=False)
    with pytest.raises(s2.SemanticScholarError, match="SEMANTIC_SCHOLAR_API_KEY"):
        asyncio.run(s2.search("AI in healthcare"))


@pytest.mark.parametrize(
    "make_response",
    [
        lambda request: httpx.Response(200, json={"message": "unexpected shape"}),
        lambda request: httpx.Response(200, text="<html>not json</html>"),
        lambda request: httpx.Response(403, json={"message": "Forbidden"}),
    ],
)
def test_bad_response_raises_clear_error(make_response):
    limiter, _ = make_limiter()

    def handler(request: httpx.Request) -> httpx.Response:
        return make_response(request)

    async def run():
        async with make_client(handler) as client:
            await s2.search("AI in healthcare", client=client, limiter=limiter, api_key="test-key")

    with pytest.raises(s2.SemanticScholarError):
        asyncio.run(run())


def test_rate_limit_retries_then_succeeds(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(core_http, "sleep", fake_sleep(sleeps))
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, json={"message": "Too Many Requests"})
        return httpx.Response(200, json=payload)

    limiter, clock = make_limiter()

    async def run():
        async with make_client(handler) as client:
            return await s2.search("AI in healthcare", client=client, limiter=limiter, api_key="test-key")

    papers = asyncio.run(run())

    assert len(papers) == 3
    assert len(calls) == 2
    assert sleeps == [core_http.BASE_DELAY_SECONDS]
    assert clock.slept == [1.0]  # the limiter still spaced the retry 1 second apart


def test_rate_limit_after_retries_raises_clear_error(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(core_http, "sleep", fake_sleep(sleeps))
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, json={"message": "Too Many Requests"})

    limiter, _ = make_limiter()

    async def run():
        async with make_client(handler) as client:
            await s2.search("AI in healthcare", client=client, limiter=limiter, api_key="test-key")

    with pytest.raises(s2.SemanticScholarError, match="429"):
        asyncio.run(run())

    assert len(calls) == core_http.MAX_RETRIES + 1
    assert sleeps == [4.0, 8.0, 16.0]


def test_timeout_raises_clear_error_after_retries(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(core_http, "sleep", fake_sleep(sleeps))
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ReadTimeout("timed out", request=request)

    limiter, _ = make_limiter()

    async def run():
        async with make_client(handler) as client:
            await s2.search("AI in healthcare", client=client, limiter=limiter, api_key="test-key")

    with pytest.raises(s2.SemanticScholarError, match="ReadTimeout"):
        asyncio.run(run())

    assert len(calls) == core_http.MAX_RETRIES + 1
    assert sleeps == [4.0, 8.0, 16.0]


def test_shared_limiter_allows_one_request_per_second(monkeypatch):
    monkeypatch.setenv("SEMANTIC_SCHOLAR_API_KEY", "test-key")
    calls: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, json={"total": 0, "offset": 0, "data": []})

    limiter, clock = make_limiter()

    async def run():
        async with make_client(handler) as client:
            await asyncio.gather(
                s2.search("topic one", client=client, limiter=limiter),
                s2.search("topic two", client=client, limiter=limiter),
                s2.search("topic three", client=client, limiter=limiter),
            )

    asyncio.run(run())

    assert len(calls) == 3
    assert clock.slept == [1.0, 1.0]
