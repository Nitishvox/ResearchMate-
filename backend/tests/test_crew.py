import asyncio

import pytest

from app.agents import crew, writer
from app.core import config
from app.sources.models import Paper
from app.validation.matrix import validate_papers


def make_papers() -> list[Paper]:
    papers = [
        Paper(
            title="Authorised paper on AI",
            authors=["Ada Lovelace"],
            year=2024,
            abstract="A long enough abstract about AI and research methods.",
            link="https://arxiv.org/abs/2401.00001",
            source="arxiv",
            arxiv_id="2401.00001",
        ),
        Paper(
            title="Paper with no persistent ID",
            authors=["Alan Turing"],
            year=2023,
            abstract="A long enough abstract about methods and results.",
            link="https://example.org/noid",
            source="arxiv",
        ),
        Paper(
            title="Paper with a bad link and DOI",
            authors=["Grace Hopper"],
            year=2023,
            abstract="A long enough abstract about something else entirely.",
            link="not-a-link",
            source="arxiv",
            arxiv_id="2301.00002",
            doi="not-a-doi",
        ),
    ]
    return validate_papers(papers)


def test_agent_stack_status_is_reported():
    status = crew.stack_status()
    assert set(status) == {"crewai_available", "langchain_available"}
    assert all(isinstance(value, bool) for value in status.values())


def test_paper_table_numbers_papers_and_shows_source_check():
    papers = make_papers()
    table = crew.build_paper_table(papers)

    assert "[1] Authorised paper on AI (Ada Lovelace, 2024, arxiv)" in table
    assert "[2] Paper with no persistent ID (Alan Turing, 2023, arxiv)" in table
    assert "Source check: Authorised" in table
    assert "Source check: Partial" in table
    assert "Source check: Not authorised" in table
    assert "(failed: Link is valid, DOI format)" in table
    assert "arXiv: 2401.00001" in table

    summary = crew.validation_summary_text(papers)
    assert "3 papers checked: 1 authorised, 1 partial, 1 not authorised." in summary
    assert "[3] Not authorised" in summary


def test_sanitize_brief_removes_blocked_and_out_of_range_citations():
    papers = make_papers()

    text = crew.sanitize_brief(
        "Finding [1][2] and [3] and [9] and 【2】.", papers
    )

    assert "【" not in text
    assert "[1][2]" in text
    assert "[3]" not in text  # paper 3 is not authorised
    assert "[9]" not in text  # out of range
    assert text.count("[2]") == 2

    assert crew.citation_issues("See [1], [3] and [9].", papers) == {
        "out_of_range": [9],
        "not_authorised": [3],
    }


def test_write_with_crew_runs_both_stages_and_sanitizes_the_answer():
    papers = make_papers()
    calls: dict = {}

    async def fake_crew_runner(**kwargs):
        calls["crew"] = kwargs
        return "## Executive summary\nDraft about AI [1][2][3][9]."

    async def fake_editor_runner(**kwargs):
        calls["editor"] = kwargs
        return "## Executive summary\nEdited brief about AI [1] and [3] and [9]."

    text, model = asyncio.run(
        crew.write_with_crew(
            "AI in research",
            papers,
            focus_areas=["ethics"],
            api_key="test-key",
            crew_runner=fake_crew_runner,
            editor_runner=fake_editor_runner,
        )
    )

    assert model == config.groq_model()
    assert "Edited brief" in text
    assert "[1]" in text
    assert "[3]" not in text
    assert "[9]" not in text
    assert "## Executive summary" in text

    assert calls["crew"]["api_key"] == "test-key"
    assert calls["crew"]["papers"] == papers
    assert calls["crew"]["focus_areas"] == ["ethics"]
    assert calls["editor"]["draft"].startswith("## Executive summary")
    assert calls["editor"]["focus_areas"] == ["ethics"]
    assert calls["editor"]["model"] == config.groq_model()


def test_write_with_crew_keeps_draft_when_editor_drops_the_overview():
    papers = make_papers()

    async def fake_crew_runner(**kwargs):
        return "## Executive summary\nDraft about AI [1].\n\n## Key research findings\n- A point [1]."

    async def bad_editor(**kwargs):
        return "Sorry, here is a rewrite without headings [1]."

    text, _ = asyncio.run(
        crew.write_with_crew(
            "AI", papers, api_key="test-key",
            crew_runner=fake_crew_runner, editor_runner=bad_editor,
        )
    )

    assert "Draft about AI [1]" in text


def test_write_with_crew_rejects_empty_inputs():
    papers = make_papers()

    async def empty_crew_runner(**kwargs):
        return "   "

    async def fake_editor(**kwargs):
        return "## Executive summary\nNever used."

    with pytest.raises(crew.CrewError, match="empty draft"):
        asyncio.run(
            crew.write_with_crew(
                "AI", papers, api_key="test-key",
                crew_runner=empty_crew_runner, editor_runner=fake_editor,
            )
        )

    with pytest.raises(writer.GroqError, match="No papers"):
        asyncio.run(crew.write_with_crew("AI", [], api_key="test-key"))
