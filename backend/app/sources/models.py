"""Models shared by the source connectors and the validation matrix."""

from __future__ import annotations

from pydantic import BaseModel


class PaperBasics(BaseModel):
    """The basic facts extracted from a paper record."""

    title: str
    first_author: str | None = None
    author_count: int = 0
    year: int | None = None
    venue: str | None = None
    source: str
    doi: str | None = None
    arxiv_id: str | None = None
    link: str
    has_abstract: bool = False
    cited_by_count: int | None = None


class ValidationCheck(BaseModel):
    """One cell of the validation matrix. passed=None means not applicable."""

    id: str
    label: str
    passed: bool | None
    detail: str


class ValidationMatrix(BaseModel):
    """Result of the validation matrix for one paper."""

    status: str  # "authorised", "partial" or "not_authorised"
    label: str
    summary: str
    score: float  # 0.0 to 1.0 over the checks that apply
    passed: int
    total: int
    checks: list[ValidationCheck]
    basics: PaperBasics


class Paper(BaseModel):
    title: str
    authors: list[str]
    year: int | None
    abstract: str
    link: str
    source: str  # "arxiv", "openalex", "huggingface", "semantic_scholar" or "pmc"
    doi: str | None = None
    arxiv_id: str | None = None
    pdf_url: str | None = None
    venue: str | None = None
    cited_by_count: int | None = None
    validation: ValidationMatrix | None = None
