from fastapi.testclient import TestClient

from app.agents import crew, writer
from app.core import config
from app.main import app
from app.sources import arxiv, huggingface, openalex
from app.sources.models import Paper


def make_paper(
    title: str,
    source: str = "arxiv",
    doi: str | None = None,
    arxiv_id: str = "2401.00001",
) -> Paper:
    return Paper(
        title=title,
        authors=["Ada Lovelace"],
        year=2024,
        abstract="An abstract.",
        link=f"https://arxiv.org/abs/{arxiv_id}",
        source=source,
        doi=doi,
        arxiv_id=arxiv_id,
    )


async def fake_arxiv_search(topic: str, max_results: int = 8, **kwargs):
    return [
        make_paper("AI in diagnosis", doi="10.1000/abc", arxiv_id="2401.00001"),
        make_paper("Ethics of clinical AI", arxiv_id="2401.00002"),
    ]


async def empty_search(*args, **kwargs):
    return []


def patch_extra_sources(monkeypatch) -> None:
    monkeypatch.setattr(openalex, "search", empty_search)
    monkeypatch.setattr(huggingface, "search", empty_search)


def test_research_flow_without_external_calls(monkeypatch):
    monkeypatch.setattr(arxiv, "search", fake_arxiv_search)
    patch_extra_sources(monkeypatch)
    monkeypatch.setattr(config, "semantic_scholar_configured", lambda: False)
    monkeypatch.setattr(config, "groq_configured", lambda: False)

    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["status"] == "ok"
        assert health["groq_model"] == "openai/gpt-oss-120b"
        assert health["openalex_enabled"] is True
        assert health["huggingface_enabled"] is True
        assert health["agent_stack"] == "CrewAI + LangChain"
        assert isinstance(health["crewai_available"], bool)
        assert isinstance(health["langchain_available"], bool)

        response = client.post(
            "/api/research", json={"topic": "  AI in   healthcare ", "max_results": 8}
        )
        assert response.status_code == 200
        record = response.json()

        assert record["id"]
        assert record["topic"] == "AI in healthcare"
        assert len(record["papers"]) == 2
        assert record["llm_used"] is False
        assert record["llm_model"] is None
        assert record["agent_stack"] is None
        assert "Semantic Scholar is off" in " ".join(record["notes"])
        assert "2 unique papers" in record["report"]
        assert "## Source check" in record["report"]
        assert "2 authorised" in record["report"]

        # The validation matrix is attached to every returned paper.
        first = record["papers"][0]
        assert first["validation"]["status"] == "authorised"
        assert first["validation"]["basics"]["doi"] == "10.1000/abc"
        assert first["validation"]["basics"]["year"] == 2024
        assert len(first["validation"]["checks"]) == 9

        listed = client.get("/api/research").json()
        assert any(item["id"] == record["id"] and item["paper_count"] == 2 for item in listed)

        fetched = client.get(f"/api/research/{record['id']}")
        assert fetched.status_code == 200
        assert fetched.json()["topic"] == "AI in healthcare"

        assert client.delete(f"/api/research/{record['id']}").status_code == 204
        assert client.get(f"/api/research/{record['id']}").status_code == 404


def test_empty_result_skips_ai_writers(monkeypatch):
    async def empty_arxiv_search(topic: str, max_results: int = 8, **kwargs):
        return []

    def fail_if_called(*args, **kwargs):
        raise AssertionError("No AI writer must run when there are no papers")

    monkeypatch.setattr(arxiv, "search", empty_arxiv_search)
    patch_extra_sources(monkeypatch)
    monkeypatch.setattr(config, "semantic_scholar_configured", lambda: False)
    monkeypatch.setattr(config, "groq_configured", lambda: True)
    monkeypatch.setattr(writer, "write_with_groq", fail_if_called)
    monkeypatch.setattr(crew, "write_with_crew", fail_if_called)

    with TestClient(app) as client:
        response = client.post("/api/research", json={"topic": "quantum banana", "max_results": 8})
        assert response.status_code == 200
        record = response.json()

        assert record["papers"] == []
        assert record["llm_used"] is False
        assert record["llm_model"] is None
        assert record["agent_stack"] is None
        assert "No papers were found" in record["report"]
        assert "provide" not in record["report"].lower()
        assert client.delete(f"/api/research/{record['id']}").status_code == 204


def test_research_uses_crewai_and_langchain_when_available(monkeypatch):
    async def fake_write_with_crew(topic, papers, **kwargs):
        return "## Executive summary\nAI helps doctors [1][2].", "openai/gpt-oss-120b"

    def fail_if_called(*args, **kwargs):
        raise AssertionError("The direct writer must not run when the crew succeeds")

    monkeypatch.setattr(arxiv, "search", fake_arxiv_search)
    patch_extra_sources(monkeypatch)
    monkeypatch.setattr(config, "semantic_scholar_configured", lambda: False)
    monkeypatch.setattr(config, "groq_configured", lambda: True)
    monkeypatch.setattr(crew, "crewai_available", lambda: True)
    monkeypatch.setattr(crew, "langchain_available", lambda: True)
    monkeypatch.setattr(crew, "write_with_crew", fake_write_with_crew)
    monkeypatch.setattr(writer, "write_with_groq", fail_if_called)

    with TestClient(app) as client:
        response = client.post("/api/research", json={"topic": "AI in healthcare", "max_results": 8})
        assert response.status_code == 200
        record = response.json()

        assert record["llm_used"] is True
        assert record["llm_model"] == "openai/gpt-oss-120b"
        assert record["agent_stack"] == "CrewAI + LangChain"
        assert record["report"].startswith("## Executive summary\nAI helps doctors [1][2].")
        assert "## Source check" in record["report"]
        assert "## References" in record["report"]
        assert "https://arxiv.org/abs/2401.00001" in record["report"]
        assert record["notes"] and "Semantic Scholar is off" in record["notes"][0]
        assert client.delete(f"/api/research/{record['id']}").status_code == 204


def test_crew_failure_falls_back_to_the_direct_writer(monkeypatch):
    async def failing_crew(topic, papers, **kwargs):
        raise crew.CrewError("CrewAI timeout")

    async def fake_write_with_groq(topic, papers, **kwargs):
        return "## Executive summary\nDirect brief [1].", "openai/gpt-oss-120b"

    monkeypatch.setattr(arxiv, "search", fake_arxiv_search)
    patch_extra_sources(monkeypatch)
    monkeypatch.setattr(config, "semantic_scholar_configured", lambda: False)
    monkeypatch.setattr(config, "groq_configured", lambda: True)
    monkeypatch.setattr(crew, "crewai_available", lambda: True)
    monkeypatch.setattr(crew, "langchain_available", lambda: True)
    monkeypatch.setattr(crew, "write_with_crew", failing_crew)
    monkeypatch.setattr(writer, "write_with_groq", fake_write_with_groq)

    with TestClient(app) as client:
        response = client.post("/api/research", json={"topic": "AI in healthcare", "max_results": 8})
        assert response.status_code == 200
        record = response.json()

        assert record["llm_used"] is True
        assert record["llm_model"] == "openai/gpt-oss-120b"
        assert record["agent_stack"] == "Direct Groq"
        assert any("Multi-agent brief failed" in note for note in record["notes"])
        assert "Direct brief [1]" in record["report"]
        assert "## Source check" in record["report"]
        assert "## References" in record["report"]
        assert client.delete(f"/api/research/{record['id']}").status_code == 204


def test_source_failure_is_reported_and_other_sources_continue(monkeypatch):
    async def failing_openalex(*args, **kwargs):
        raise openalex.OpenAlexError("HTTP 403 daily budget used")

    monkeypatch.setattr(arxiv, "search", fake_arxiv_search)
    monkeypatch.setattr(openalex, "search", failing_openalex)
    monkeypatch.setattr(huggingface, "search", empty_search)
    monkeypatch.setattr(config, "semantic_scholar_configured", lambda: False)
    monkeypatch.setattr(config, "groq_configured", lambda: False)

    with TestClient(app) as client:
        response = client.post("/api/research", json={"topic": "AI in healthcare", "max_results": 8})
        assert response.status_code == 200
        record = response.json()

        assert len(record["papers"]) == 2
        assert "OpenAlex search failed: HTTP 403 daily budget used" in record["notes"]
        assert client.delete(f"/api/research/{record['id']}").status_code == 204


def test_focus_areas_shape_the_search_and_the_report(monkeypatch):
    monkeypatch.setattr(arxiv, "search", fake_arxiv_search)
    patch_extra_sources(monkeypatch)
    monkeypatch.setattr(config, "semantic_scholar_configured", lambda: False)
    monkeypatch.setattr(config, "groq_configured", lambda: False)

    with TestClient(app) as client:
        response = client.post(
            "/api/research",
            json={
                "topic": "AI in healthcare",
                "max_results": 1,
                "focus_areas": [" ethics ", "", "Ethics"],
            },
        )
        assert response.status_code == 200
        record = response.json()

        assert record["focus_areas"] == ["ethics"]
        assert [paper["title"] for paper in record["papers"]] == ["Ethics of clinical AI"]

        report = record["report"]
        for heading in (
            "## Executive summary",
            "## Key research findings",
            "## Benefits, challenges and future opportunities",
            "## Conclusions",
            "## References",
            "## Source check",
        ):
            assert heading in report
        assert "Focus areas: ethics" in report
        assert "https://arxiv.org/abs/2401.00002" in report
        assert "1 unique papers" in report
        assert client.delete(f"/api/research/{record['id']}").status_code == 204


def test_research_rejects_too_many_focus_areas(monkeypatch):
    monkeypatch.setattr(config, "semantic_scholar_configured", lambda: False)

    with TestClient(app) as client:
        response = client.post(
            "/api/research",
            json={"topic": "AI", "focus_areas": [f"area {index}" for index in range(9)]},
        )
        assert response.status_code == 422


def test_research_validates_input(monkeypatch):
    monkeypatch.setattr(config, "semantic_scholar_configured", lambda: False)

    with TestClient(app) as client:
        assert client.post("/api/research", json={"topic": "a"}).status_code == 422
        assert (
            client.post("/api/research", json={"topic": "AI", "max_results": 41}).status_code
            == 422
        )
