"""Deduplicate papers from different sources.

Two papers are the same when they share a DOI, or an arXiv ID, or a
normalised title. Plain Python only: no model decides this.
"""

from __future__ import annotations

from collections.abc import Iterable

from app.sources.models import Paper


def normalize_title(title: str) -> str:
    """Lowercase a title and keep only letters and digits."""
    return " ".join("".join(ch if ch.isalnum() else " " for ch in title.lower()).split())


def _clean_id(value: str | None) -> str:
    return value.strip().lower() if isinstance(value, str) else ""


def deduplicate(papers: Iterable[Paper]) -> list[Paper]:
    """Return papers without duplicates, keeping the first one seen."""
    seen_doi: set[str] = set()
    seen_arxiv: set[str] = set()
    seen_title: set[str] = set()
    unique: list[Paper] = []

    for paper in papers:
        doi = _clean_id(paper.doi)
        arxiv_id = _clean_id(paper.arxiv_id)
        title = normalize_title(paper.title)

        if (doi and doi in seen_doi) or (arxiv_id and arxiv_id in seen_arxiv):
            continue
        if title and title in seen_title:
            continue

        if doi:
            seen_doi.add(doi)
        if arxiv_id:
            seen_arxiv.add(arxiv_id)
        if title:
            seen_title.add(title)
        unique.append(paper)

    return unique
