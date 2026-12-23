import asyncio
from datetime import datetime, timezone

import httpx
import pytest

from app.core import http as core_http
from app.core.limiter import RateLimiter
from app.sources import huggingface as hf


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
    limiter = RateLimiter(min_interval=hf.MIN_INTERVAL_SECONDS, clock=clock.monotonic, sleep=clock.sleep)
    return limiter, clock


def make_client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def entry(paper_id, title, summary, upvotes, keywords=None, authors=None, published="2026-12-14T00:00:00.000Z"):
    return {
        "paper": {
            "id": paper_id,
            "title": title,
            "summary": summary,
            "upvotes": upvotes,
            "ai_keywords": keywords or [],
            "authors": [{"name": name} for name in (authors or ["Ada Lovelace"])],
            "publishedAt": published,
        },
        "publishedAt": published,
        "title": title,
    }


SAMPLE = [
    entry("2612.11111", "Fast Cooking Recipes", "A recipe for banana bread.", 999),
    entry("2612.22222", "Planning for AI Agents", "Planning and agents for AI systems.", 200, keywords=["planning"]),
    entry("2612.33333", "AI in Medicine", "Medical AI for doctors.", 100),
    entry(
        "2612.22573",
        "Planning Agents with AI Models",
        "We study planning for AI agents. &amp; more.",
        50,
        keywords=["planning", "agents"],
        authors=["Yao Zhang", "Shijie Lian"],
    ),
    {"paper": {"id": "2612.44444", "title": "  ", "summary": "Broken entry"}},
    {"paper": {"id": "old-id", "title": "A paper with a non arXiv id", "summary": "Text.", "upvotes": 5}},
]


def test_parse_response_extracts_paper_basics():
    papers = hf.parse_response(SAMPLE)

    assert len(papers) == 5  # the entry without a title is skipped

    paper = next(item for item in papers if item.arxiv_id == "2612.22573")
    assert paper.title == "Planning Agents with AI Models"
    assert paper.authors == ["Yao Zhang", "Shijie Lian"]
    assert paper.year == 2026
    assert paper.abstract == "We study planning for AI agents. & more."
    assert paper.link == "https://huggingface.co/papers/2612.22573"
    assert paper.pdf_url == "https://arxiv.org/pdf/2612.22573"
    assert paper.source == "huggingface"
    assert paper.venue == "Hugging Face Daily Papers"

    other = next(item for item in papers if item.title == "A paper with a non arXiv id")
    assert other.arxiv_id is None
    assert other.pdf_url is None
    assert other.link == "https://huggingface.co/papers/old-id"


def test_match_score_uses_whole_words_and_small_stems():
    assert hf.match_score(["ai"], "AI in medicine") == 1
    assert hf.match_score(["ai"], "training data") == 0
    assert hf.match_score(["phase"], "The phases of AI") == 1
    assert hf.match_score(["increasing"], "Increased results") == 1
    assert hf.match_score(["development"], "A development paper") == 1


def test_search_filters_the_month_by_topic_and_ranks_results():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return httpx.Response(200, json=SAMPLE)

    limiter, _ = make_limiter()

    async def run():
        async with make_client(handler) as client:
            return await hf.search(
                "planning for AI agents", 8, month="2026-12", client=client, limiter=limiter
            )

    papers = asyncio.run(run())

    assert captured["month"] == "2026-12"
    assert captured["limit"] == str(hf.MONTH_LIMIT)
    # "AI in Medicine" matches only one word, so it is left out.
    # Both planning papers match all three words; the one with more upvotes is first.
    assert [paper.arxiv_id for paper in papers] == ["2612.22222", "2612.22573"]


def test_single_word_topic_needs_only_one_match():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=SAMPLE)

    limiter, _ = make_limiter()

    async def run():
        async with make_client(handler) as client:
            return await hf.search("banana", 8, month="2026-12", client=client, limiter=limiter)

    papers = asyncio.run(run())
    assert [paper.title for paper in papers] == ["Fast Cooking Recipes"]


def test_search_returns_empty_list_when_nothing_matches():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=SAMPLE)

    limiter, _ = make_limiter()

    async def run():
        async with make_client(handler) as client:
            return await hf.search("quantum banana", 8, month="2026-12", client=client, limiter=limiter)

    assert asyncio.run(run()) == []


def test_search_uses_the_current_month_by_default(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(hf, "current_month", lambda: "2026-12")
    monkeypatch.delenv("HF_PAPERS_MONTH", raising=False)

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return httpx.Response(200, json=[])

    limiter, _ = make_limiter()

    async def run():
        async with make_client(handler) as client:
            return await hf.search("AI", 8, client=client, limiter=limiter)

    assert asyncio.run(run()) == []
    assert captured["month"] == "2026-12"


def test_current_month_formats_utc_date():
    assert hf.current_month(datetime(2026, 12, 23, tzinfo=timezone.utc)) == "2026-12"


def test_bad_month_is_rejected():
    with pytest.raises(ValueError, match="YYYY-MM"):
        asyncio.run(hf.search("AI", 8, month="December 2026"))


@pytest.mark.parametrize(
    ("make_response", "expected"),
    [
        (lambda request: httpx.Response(200, json={"error": "Too big"}), "error"),
        (lambda request: httpx.Response(200, text="<html>not json</html>"), "invalid JSON"),
        (lambda request: httpx.Response(200, json={"papers": []}), "unexpected"),
        (lambda request: httpx.Response(500, text="boom"), "HTTP 500"),
    ],
)
def test_bad_response_raises_clear_error(monkeypatch, make_response, expected):
    async def no_wait(seconds: float) -> None:
        return None

    monkeypatch.setattr(core_http, "sleep", no_wait)
    limiter, _ = make_limiter()

    def handler(request: httpx.Request) -> httpx.Response:
        return make_response(request)

    async def run():
        async with make_client(handler) as client:
            await hf.search("AI", 5, month="2026-12", client=client, limiter=limiter)

    with pytest.raises(hf.HuggingFaceError, match=expected):
        asyncio.run(run())
