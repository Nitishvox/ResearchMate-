import asyncio
from pathlib import Path

import httpx

from app.sources import arxiv

FIXTURE = Path(__file__).parent / "fixtures" / "arxiv_sample.xml"


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def make_client(captured_params: dict | None = None) -> httpx.AsyncClient:
    xml_text = FIXTURE.read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if captured_params is not None:
            captured_params.update(dict(request.url.params))
        return httpx.Response(200, text=xml_text, headers={"content-type": "application/atom+xml"})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_search_returns_papers_from_sample_response():
    captured: dict = {}
    clock = FakeClock()
    limiter = arxiv.RateLimiter(clock=clock.monotonic, sleep=clock.sleep)

    async def run():
        async with make_client(captured) as client:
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

    second = papers[1]
    assert second.title == "Ethics of Machine Learning in Medicine"
    assert second.authors == ["Alan Turing"]
    assert second.year == 2023
    assert second.link == "http://arxiv.org/abs/2312.00002v2"

    assert captured["search_query"] == "all:impact AND all:ai AND all:healthcare"
    assert captured["max_results"] == "8"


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


def test_build_query_drops_stop_words():
    assert arxiv.build_query("The impact of AI on healthcare") == (
        "all:impact AND all:ai AND all:healthcare"
    )
    assert arxiv.build_query("  of the  ") == 'all:"of the"'
