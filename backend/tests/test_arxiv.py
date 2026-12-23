import asyncio
import time
from pathlib import Path

import httpx
import pytest

from app.core import http as core_http
from app.sources import arxiv

FIXTURE = Path(__file__).parent / "fixtures" / "arxiv_sample.xml"
EMPTY_FEED = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<feed xmlns="http://www.w3.org/2005/Atom"><title>arXiv</title></feed>'
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def make_limiter() -> tuple[arxiv.RateLimiter, FakeClock]:
    clock = FakeClock()
    limiter = arxiv.RateLimiter(
        min_interval=arxiv.MIN_INTERVAL_SECONDS, clock=clock.monotonic, sleep=clock.sleep
    )
    return limiter, clock


def make_client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def sample_handler(captured: dict | None = None):
    xml_text = FIXTURE.read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if captured is not None:
            captured.update(dict(request.url.params))
        return httpx.Response(200, text=xml_text, headers={"content-type": "application/atom+xml"})

    return handler


def fake_sleep(recorded: list[float]):
    async def sleep(seconds: float) -> None:
        recorded.append(seconds)

    return sleep


def test_search_returns_papers_from_sample_response():
    captured: dict = {}
    limiter, _ = make_limiter()

    async def run():
        async with make_client(sample_handler(captured)) as client:
            return await arxiv.search("Impact of AI on healthcare", 8, client=client, limiter=limiter)

    papers = asyncio.run(run())

    assert len(papers) == 2

    first = papers[0]
    assert first.title == "Artificial Intelligence in Healthcare: A Review of Clinical Applications"
    assert first.authors == ["Ada Lovelace", "Grace Hopper"]
    assert first.year == 2024
    assert first.abstract == (
        "Artificial intelligence is changing diagnosis and care delivery. "
        "We review clinical applications and open challenges."
    )
    assert first.link == "http://arxiv.org/abs/2401.00001v1"
    assert first.source == "arxiv"
    assert first.pdf_url == "https://arxiv.org/pdf/2401.00001"

    second = papers[1]
    assert second.title == "Ethics of Machine Learning in Medicine"
    assert second.authors == ["Alan Turing"]
    assert second.year == 2023
    assert second.link == "http://arxiv.org/abs/2312.00002v2"
    assert second.pdf_url == "https://arxiv.org/pdf/2312.00002"

    assert captured["search_query"] == "all:impact AND all:ai AND all:healthcare"
    assert captured["max_results"] == "8"


def test_search_returns_empty_list_when_there_are_no_results():
    limiter, _ = make_limiter()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=EMPTY_FEED)

    async def run():
        async with make_client(handler) as client:
            return await arxiv.search("quantum banana", client=client, limiter=limiter)

    assert asyncio.run(run()) == []


def test_search_caps_large_max_results():
    captured: dict = {}
    limiter, _ = make_limiter()

    async def run():
        async with make_client(sample_handler(captured)) as client:
            await arxiv.search("AI in healthcare", 1000, client=client, limiter=limiter)

    asyncio.run(run())
    assert captured["max_results"] == str(arxiv.MAX_RESULTS)


@pytest.mark.parametrize(
    "body",
    [
        "<html><body>Service Unavailable</body></html>",
        "<not-a-feed/>",
        "",
    ],
)
def test_bad_response_raises_clear_error(body):
    limiter, _ = make_limiter()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=body)

    async def run():
        async with make_client(handler) as client:
            await arxiv.search("AI in healthcare", client=client, limiter=limiter)

    with pytest.raises(arxiv.ArxivError):
        asyncio.run(run())


def test_rate_limit_retries_then_succeeds(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(core_http, "sleep", fake_sleep(sleeps))
    xml_text = FIXTURE.read_text(encoding="utf-8")
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, text="Too Many Requests")
        return httpx.Response(200, text=xml_text)

    limiter, clock = make_limiter()

    async def run():
        async with make_client(handler) as client:
            return await arxiv.search("AI in healthcare", 8, client=client, limiter=limiter)

    papers = asyncio.run(run())

    assert len(papers) == 2
    assert len(calls) == 2
    assert sleeps == [core_http.BASE_DELAY_SECONDS]
    assert clock.slept == [3.0]  # the limiter still spaced the retry 3 seconds apart


def test_server_error_after_retries_raises_clear_error(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(core_http, "sleep", fake_sleep(sleeps))
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(503, text="Service Unavailable")

    limiter, _ = make_limiter()

    async def run():
        async with make_client(handler) as client:
            await arxiv.search("AI in healthcare", client=client, limiter=limiter)

    with pytest.raises(arxiv.ArxivError, match="503"):
        asyncio.run(run())

    assert len(calls) == core_http.MAX_RETRIES + 1
    assert sleeps == [4.0, 8.0, 16.0]


def test_client_error_is_not_retried():
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(404, text="Not Found")

    limiter, _ = make_limiter()

    async def run():
        async with make_client(handler) as client:
            await arxiv.search("AI in healthcare", client=client, limiter=limiter)

    with pytest.raises(arxiv.ArxivError, match="404"):
        asyncio.run(run())

    assert len(calls) == 1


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
            await arxiv.search("AI in healthcare", client=client, limiter=limiter)

    with pytest.raises(arxiv.ArxivError, match="ReadTimeout"):
        asyncio.run(run())

    assert len(calls) == core_http.MAX_RETRIES + 1
    assert sleeps == [4.0, 8.0, 16.0]


def test_default_client_has_20_second_timeout():
    client = arxiv.get_client()
    try:
        assert client.timeout.connect == 20.0
        assert client.timeout.read == 20.0
    finally:
        asyncio.run(arxiv.close_client())


def test_limiter_waits_three_seconds_between_requests():
    clock = FakeClock()
    limiter = arxiv.RateLimiter(min_interval=3.0, clock=clock.monotonic, sleep=clock.sleep)

    async def run():
        await limiter.acquire()  # first call: no wait
        await limiter.acquire()  # second call: waits the full 3 seconds
        clock.now += 1.0         # simulate 1 second of other work
        await limiter.acquire()  # third call: waits the remaining 2 seconds

    asyncio.run(run())

    assert clock.slept == [3.0, 2.0]
    assert clock.now == 6.0


def test_limiter_serialises_concurrent_callers():
    clock = FakeClock()
    limiter = arxiv.RateLimiter(min_interval=3.0, clock=clock.monotonic, sleep=clock.sleep)

    async def run():
        await asyncio.gather(limiter.acquire(), limiter.acquire(), limiter.acquire())

    asyncio.run(run())

    assert clock.slept == [3.0, 3.0]
    assert clock.now == 6.0


def test_limiter_wait_does_not_block_the_event_loop():
    async def run():
        limiter = arxiv.RateLimiter(min_interval=0.05, clock=time.monotonic, sleep=asyncio.sleep)
        await limiter.acquire()
        ticks = 0

        async def ticker():
            nonlocal ticks
            for _ in range(8):
                await asyncio.sleep(0.01)
                ticks += 1

        task = asyncio.create_task(ticker())
        await limiter.acquire()
        ticks_when_acquired = ticks
        await task
        return ticks_when_acquired

    # If the wait blocked the loop, other tasks could not run and this would be 0.
    assert asyncio.run(run()) >= 2


def test_build_query_drops_stop_words():
    assert arxiv.build_query("The impact of AI on healthcare") == (
        "all:impact AND all:ai AND all:healthcare"
    )
    assert arxiv.build_query("  of the  ") == 'all:"of the"'


def test_build_query_drops_request_words_and_fixes_common_typos():
    assert arxiv.build_query(
        "provide me a reserch paper on increasing development of AI and thier phase"
    ) == "all:increasing AND all:development AND all:ai AND all:phase"
    assert arxiv.build_query("Please show me a summary about quantum error correction") == (
        "all:quantum AND all:error AND all:correction"
    )


def test_search_tries_looser_query_when_strict_query_finds_nothing():
    xml_text = FIXTURE.read_text(encoding="utf-8")
    queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        query = dict(request.url.params)["search_query"]
        queries.append(query)
        if " OR " in query:
            return httpx.Response(200, text=xml_text)
        return httpx.Response(200, text=EMPTY_FEED)

    limiter, _ = make_limiter()

    async def run():
        async with make_client(handler) as client:
            return await arxiv.search(
                "increasing development of AI phase", 5, client=client, limiter=limiter
            )

    papers = asyncio.run(run())

    assert len(papers) == 2
    assert queries == [
        "all:increasing AND all:development AND all:ai AND all:phase",
        "all:increasing OR all:development OR all:ai OR all:phase",
    ]


def test_search_does_not_try_looser_query_for_two_words():
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, text=EMPTY_FEED)

    limiter, _ = make_limiter()

    async def run():
        async with make_client(handler) as client:
            return await arxiv.search("quantum banana", client=client, limiter=limiter)

    assert asyncio.run(run()) == []
    assert len(calls) == 1


def test_build_query_handles_quotes_and_symbols():
    assert arxiv.build_query('AI: "diagnosis" & ethics (2024)') == (
        "all:ai AND all:diagnosis AND all:ethics AND all:2024"
    )
    assert arxiv.build_query("!! ?? --") == 'all:"!! ?? --"'
    with pytest.raises(ValueError):
        arxiv.build_query('"""')
