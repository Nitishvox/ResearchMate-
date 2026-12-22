"""The paper model shared by all source connectors."""

from __future__ import annotations

from pydantic import BaseModel


class Paper(BaseModel):
    title: str
    authors: list[str]
    year: int | None
    abstract: str
    link: str
    source: str  # "arxiv", "semantic_scholar" or "pmc"
