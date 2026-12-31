import asyncio
import json

import httpx
import pytest

from app.agents import writer
from app.sources.models import Paper


def make_paper(title: str, source: str, abstract: str = "An abstract.") -> Paper:
    return Paper(
        title=title,
        authors=["Ada Lovelace", "Grace Hopper"],
        year=2024,
        abstract=abstract,
        link="https://example.org/p",
        source=source,
    )


PAPERS = [
    make_paper("AI in diagnosis", "arxiv", "Long abstract " * 100),
    make_paper("Ethics of clinical AI", "semantic_scholar"),
]


def test_user_prompt_numbers_papers_and_cuts_long_abstracts():
    prompt = writer.build_user_prompt("AI in healthcare", PAPERS)
    assert "Topic: AI in healthcare" in prompt
    assert "[1] AI in diagnosis (Ada Lovelace, Grace Hopper, 2024, arxiv)" in prompt
    assert "[2] Ethics of clinical AI (Ada Lovelace, Grace Hopper, 2024, semantic_scholar)" in prompt
    assert len(prompt) < 2 * writer.MAX_ABSTRACT_CHARS + 500


def test_write_with_groq_returns_markdown_and_model():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = request.read().decode()
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "  ## Overview\nA short brief.  "}}]},
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await writer.write_with_groq(
                "AI in healthcare", PAPERS, api_key="test-key", client=client
            )

    text, model = asyncio.run(run())

    assert text == "## Overview\nA short brief."
    assert model == "openai/gpt-oss-120b"
    assert captured["auth"] == "Bearer test-key"
    body = json.loads(captured["body"])
    assert body["model"] == "openai/gpt-oss-120b"
    assert "AI in diagnosis" in body["messages"][1]["content"]


@pytest.mark.parametrize(
    ("status", "expected"),
    [(401, "API key"), (429, "rate limited"), (500, "HTTP 500")],
)
def test_write_with_groq_gives_clear_errors(status, expected):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": "nope"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await writer.write_with_groq("AI", PAPERS, api_key="test-key", client=client)

    with pytest.raises(writer.GroqError, match=expected):
        asyncio.run(run())


def test_write_with_groq_rejects_empty_answer():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "   "}}]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await writer.write_with_groq("AI", PAPERS, api_key="test-key", client=client)

    with pytest.raises(writer.GroqError, match="empty"):
        asyncio.run(run())


def test_normalize_citations_turns_wide_and_list_citations_into_square_marks():
    assert writer.normalize_citations("Phases matter 【1】 and 【2】.") == "Phases matter [1] and [2]."
    assert writer.normalize_citations("Both agree [1, 2]; also [3;4].") == "Both agree [1][2]; also [3][4]."
    assert writer.normalize_citations("Plain [1][2] stays.") == "Plain [1][2] stays."


def test_write_with_groq_returns_square_citations_only():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "## Key findings\n- AI phases grow 【1】 and 【2】."}}]},
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await writer.write_with_groq("AI", PAPERS, api_key="test-key", client=client)

    text, _ = asyncio.run(run())

    assert "【" not in text
    assert "[1] and [2]" in text


def test_write_with_groq_refuses_empty_paper_list():
    async def run():
        await writer.write_with_groq("AI", [], api_key="test-key")

    with pytest.raises(writer.GroqError, match="No papers"):
        asyncio.run(run())


def test_local_summary_counts_sources_and_lists_papers():
    text = writer.local_summary("AI in healthcare", PAPERS)
    assert "2 unique papers" in text
    assert "1 from arXiv, 1 from Semantic Scholar" in text
    assert "[1] AI in diagnosis (2024, arXiv)" in text
    assert "[2] Ethics of clinical AI (2024, Semantic Scholar)" in text


def test_local_summary_handles_no_papers():
    text = writer.local_summary("quantum banana", [])
    assert text.startswith("## Executive summary")
    assert "No papers were found" in text
    assert "quantum banana" in text


def test_user_prompt_and_local_summary_include_focus_areas():
    prompt = writer.build_user_prompt("AI in healthcare", PAPERS, ["cost", "safety"])
    assert "Focus areas: cost, safety" in prompt
    assert writer.focus_text(["  cost  ", "safety", ""]) == "cost, safety"

    text = writer.local_summary("AI in healthcare", PAPERS, ["cost"])
    for heading in (
        "## Executive summary",
        "## Key research findings",
        "## Benefits, challenges and future opportunities",
        "## Conclusions",
        "## References",
    ):
        assert heading in text
    assert "Focus areas: cost" in text
    assert "2 unique papers" in text


def test_references_section_lists_papers_with_links_once():
    text = writer.append_references_section("## Executive summary\nText [1].", PAPERS)
    assert "## References" in text
    assert (
        "- [1] Ada Lovelace, Grace Hopper (2024). AI in diagnosis. arXiv. https://example.org/p"
        in text
    )
    assert "- [2] Ada Lovelace, Grace Hopper (2024). Ethics of clinical AI. Semantic Scholar." in text
    again = writer.append_references_section(text, PAPERS)
    assert again.count("## References") == 1
