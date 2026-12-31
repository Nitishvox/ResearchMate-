import asyncio

import httpx
from fastapi.testclient import TestClient

from app.agents import qa
from app.api import research as research_api
from app.core import config
from app.core.store import MemoryStore, SQLiteStore
from app.main import app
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
            title="Paper with a bad link",
            authors=["Grace Hopper"],
            year=2023,
            abstract="A long enough abstract about something else entirely.",
            link="not-a-link",
            source="arxiv",
            arxiv_id="2301.00002",
        ),
    ]
    return validate_papers(papers)


def test_sqlite_store_keeps_records_newest_first(tmp_path):
    store = SQLiteStore(tmp_path / "research.db", max_records=2)
    store.add("a", {"id": "a", "created_at": "2026-01-01T00:00:00Z", "topic": "first"})
    store.add("b", {"id": "b", "created_at": "2026-01-02T00:00:00Z", "topic": "second"})
    store.add("c", {"id": "c", "created_at": "2026-01-03T00:00:00Z", "topic": "third"})

    assert store.get("a") is None
    assert [item["id"] for item in store.list()] == ["c", "b"]
    assert store.get("b")["topic"] == "second"

    reopened = SQLiteStore(tmp_path / "research.db", max_records=2)
    assert [item["id"] for item in reopened.list()] == ["c", "b"]
    assert reopened.delete("b") is True
    assert reopened.delete("b") is False


def test_qa_removes_citations_to_blocked_and_unknown_papers(monkeypatch):
    papers = make_papers()
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.read().decode("utf-8")
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "AI helps [1], [2] and [9]."}}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    text, model = asyncio.run(
        qa.answer_question(
            "What helps?",
            papers,
            api_key="test-key",
            model="openai/gpt-oss-120b",
            client=client,
        )
    )
    asyncio.run(client.aclose())

    assert text == "AI helps [1], and."
    assert "[2]" not in text and "[9]" not in text
    assert model == "openai/gpt-oss-120b"
    assert "What helps?" in captured["body"]
    assert "Paper with a bad link" in captured["body"]


def test_ask_endpoint_returns_answer_and_citations(monkeypatch):
    store = MemoryStore()
    monkeypatch.setattr(research_api, "STORE", store)
    monkeypatch.setattr(config, "groq_configured", lambda: True)

    async def fake_answer(question, papers, **kwargs):
        return f"Answer to {question} [1].", "openai/gpt-oss-120b"

    monkeypatch.setattr(qa, "answer_question", fake_answer)

    record = research_api.ResearchRecord(
        id="abc123",
        topic="AI in healthcare",
        created_at=research_api.datetime.now(research_api.timezone.utc),
        papers=make_papers(),
        report="## Overview\nBrief [1].",
        llm_used=True,
        llm_model="openai/gpt-oss-120b",
        agent_stack="Direct Groq",
        notes=[],
    )
    store.add(record.id, record.model_dump(mode="json"))

    with TestClient(app) as client:
        response = client.post(
            "/api/research/abc123/ask", json={"question": "What helps?"}
        )
        assert response.status_code == 200
        body = response.json()
        assert body["answer"] == "Answer to What helps? [1]."
        assert body["model"] == "openai/gpt-oss-120b"
        assert body["citations"] == [1]

        assert client.post("/api/research/nope/ask", json={"question": "Hi"}).status_code == 404
        assert (
            client.post("/api/research/abc123/ask", json={"question": "x"}).status_code
            == 422
        )


def test_ask_endpoint_needs_groq_key(monkeypatch):
    store = MemoryStore()
    monkeypatch.setattr(research_api, "STORE", store)
    monkeypatch.setattr(config, "groq_configured", lambda: False)

    record = research_api.ResearchRecord(
        id="nokey",
        topic="AI in healthcare",
        created_at=research_api.datetime.now(research_api.timezone.utc),
        papers=make_papers(),
        report="## Overview\nBrief [1].",
        llm_used=False,
        llm_model=None,
        notes=[],
    )
    store.add(record.id, record.model_dump(mode="json"))

    with TestClient(app) as client:
        response = client.post(
            "/api/research/nokey/ask", json={"question": "What helps?"}
        )
        assert response.status_code == 503
        assert "GROQ_API_KEY" in response.json()["detail"]
