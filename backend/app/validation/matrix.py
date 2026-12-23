"""Validation matrix: plain-Python checks that tell if a paper record is trustworthy.

Every paper gets the same matrix of checks. Each check passes, fails or does
not apply. No model is used here: the matrix only compares the paper record
with fixed rules (URL shape, DOI and arXiv ID formats, year, trusted source).

Status:
- authorised: every applicable check passed.
- partial: no critical check failed, but a basic detail is missing.
- not_authorised: a critical check failed (bad title, bad link, bad ID, year
  mismatch or an unknown source).
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urlparse

from app.sources.models import Paper, PaperBasics, ValidationCheck, ValidationMatrix

TRUSTED_SOURCES = frozenset(
    {"arxiv", "openalex", "semantic_scholar", "huggingface", "pmc"}
)
SOURCE_NAMES = {
    "arxiv": "arXiv",
    "openalex": "OpenAlex",
    "semantic_scholar": "Semantic Scholar",
    "huggingface": "Hugging Face",
    "pmc": "PubMed Central",
}
# A failed critical check means the record is not authorised.
CRITICAL_IDS = frozenset(
    {"title", "link", "trusted_source", "doi", "arxiv_id", "year_matches_id"}
)
STATUS_ORDER = ("authorised", "partial", "not_authorised")
STATUS_LABELS = {
    "authorised": "Authorised",
    "partial": "Partial",
    "not_authorised": "Not authorised",
}
STATUS_SUMMARIES = {
    "authorised": "Every check passed. The basics match a trusted index.",
    "partial": "No critical check failed, but some basics are missing. Check the details.",
    "not_authorised": "A critical check failed. Do not trust this record without a manual check.",
}

_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
_DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
_ARXIV_NEW_RE = re.compile(r"^(\d{2})(\d{2})\.\d{4,5}(?:v\d+)?$")
_ARXIV_OLD_RE = re.compile(r"^[a-z][a-z-]*(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?$")
_ARXIV_LINK_RE = re.compile(
    r"^https?://(?:www\.)?arxiv\.org/(?:abs|pdf)/", re.IGNORECASE
)
_VERSION_RE = re.compile(r"v\d+$", re.IGNORECASE)
_WORD_RE = re.compile(r"[A-Za-z0-9]+")
_PLACEHOLDER_TITLES = ("untitled", "lorem ipsum", "no title", "tbd")


def clean_doi(value: str | None) -> str:
    """Remove a doi.org URL or 'doi:' prefix and return the DOI itself."""
    text = value.strip() if isinstance(value, str) else ""
    return _DOI_PREFIX_RE.sub("", text).strip()


def clean_arxiv_id(value: str | None) -> str:
    """Return an arXiv ID without a URL, .pdf suffix or version number."""
    text = value.strip() if isinstance(value, str) else ""
    text = _ARXIV_LINK_RE.sub("", text)
    if text.lower().endswith(".pdf"):
        text = text[:-4]
    return _VERSION_RE.sub("", text).strip()


def _check(
    check_id: str, label: str, passed: bool | None, detail: str
) -> ValidationCheck:
    return ValidationCheck(id=check_id, label=label, passed=passed, detail=detail)


def _arxiv_year(arxiv_id: str) -> int | None:
    """Read the year from a modern arXiv ID such as 2401.00001 (YYMM.NNNNN)."""
    match = _ARXIV_NEW_RE.match(arxiv_id)
    if not match:
        return None
    yy = int(match.group(1))
    return 2000 + yy if yy < 90 else 1900 + yy


def _valid_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def build_matrix(paper: Paper) -> ValidationMatrix:
    """Check one paper and extract its basics. Plain Python, no model."""
    now_year = datetime.now(timezone.utc).year

    title = " ".join((paper.title or "").split())
    title_words = _WORD_RE.findall(title)
    title_ok = (
        len(title) >= 8
        and len(title_words) >= 2
        and not any(word in title.lower() for word in _PLACEHOLDER_TITLES)
    )

    authors = [
        " ".join(author.split())
        for author in (paper.authors or [])
        if isinstance(author, str)
        and len(" ".join(author.split())) >= 2
        and author.strip().lower() not in {"unknown", "anonymous", "n/a"}
    ]
    authors_ok = len(authors) >= 1

    year_ok = _valid_int(paper.year) and 1900 <= paper.year <= now_year + 1

    doi = clean_doi(paper.doi)
    arxiv_id = clean_arxiv_id(paper.arxiv_id)

    link = paper.link.strip() if isinstance(paper.link, str) else ""
    parsed = urlparse(link)
    host = (parsed.hostname or "").lower()
    host_ok = (
        bool(host)
        and "." in host
        and host != "localhost"
        and not re.fullmatch(r"[\d.]+", host)
    )
    link_ok = parsed.scheme in {"http", "https"} and host_ok

    trusted_ok = paper.source in TRUSTED_SOURCES

    doi_valid: bool | None = bool(_DOI_RE.match(doi)) if doi else None
    arxiv_valid: bool | None = (
        bool(_ARXIV_NEW_RE.match(arxiv_id) or _ARXIV_OLD_RE.match(arxiv_id))
        if arxiv_id
        else None
    )

    expected_year = _arxiv_year(arxiv_id) if arxiv_valid else None
    if arxiv_valid and expected_year is not None and _valid_int(paper.year):
        year_matches: bool | None = abs(paper.year - expected_year) <= 1
    else:
        year_matches = None

    has_id = bool(doi_valid) or bool(arxiv_valid)

    if doi_valid is None:
        doi_detail = "No DOI given."
    elif doi_valid:
        doi_detail = f"DOI {doi} has a valid format."
    else:
        doi_detail = f"DOI {doi!r} is not valid."

    if arxiv_valid is None:
        arxiv_detail = "No arXiv ID given."
    elif arxiv_valid:
        arxiv_detail = f"arXiv ID {arxiv_id} has a valid format."
    else:
        arxiv_detail = f"arXiv ID {arxiv_id!r} is not valid."

    if year_matches is None:
        year_match_detail = "No arXiv ID with a readable year to compare."
    elif year_matches:
        year_match_detail = f"Year {paper.year} matches arXiv ID {arxiv_id}."
    else:
        year_match_detail = (
            f"Year {paper.year} does not match arXiv ID {arxiv_id} "
            f"(expected about {expected_year})."
        )

    checks = [
        _check(
            "title",
            "Title present",
            title_ok,
            "The title is present." if title_ok else "The title is missing, too short or a placeholder.",
        ),
        _check(
            "authors",
            "Authors listed",
            authors_ok,
            f"{len(authors)} author(s) listed." if authors_ok else "No valid author is listed.",
        ),
        _check(
            "year",
            "Year is plausible",
            year_ok,
            f"Year {paper.year} is in the allowed range." if year_ok else f"Year {paper.year!r} is missing or outside 1900-{now_year + 1}.",
        ),
        _check(
            "link",
            "Link is valid",
            link_ok,
            f"Link points to {host}." if link_ok else "The link is not a valid public http(s) address.",
        ),
        _check(
            "trusted_source",
            "Trusted index",
            trusted_ok,
            f"Data came from {SOURCE_NAMES.get(paper.source, paper.source)}." if trusted_ok else f"Unknown source: {paper.source!r}.",
        ),
        _check("doi", "DOI format", doi_valid, doi_detail),
        _check("arxiv_id", "arXiv ID format", arxiv_valid, arxiv_detail),
        _check("year_matches_id", "Year matches arXiv ID", year_matches, year_match_detail),
        _check(
            "persistent_id",
            "DOI or arXiv ID present",
            has_id,
            "The paper has a persistent ID." if has_id else "No valid DOI or arXiv ID, so the record cannot be confirmed from its ID.",
        ),
    ]

    if any(check.passed is False and check.id in CRITICAL_IDS for check in checks):
        status = "not_authorised"
    elif any(check.passed is False for check in checks):
        status = "partial"
    else:
        status = "authorised"

    applicable = [check for check in checks if check.passed is not None]
    passed_count = sum(1 for check in applicable if check.passed)
    score = round(passed_count / len(applicable), 2) if applicable else 0.0

    basics = PaperBasics(
        title=title,
        first_author=authors[0] if authors else None,
        author_count=len(authors),
        year=paper.year if _valid_int(paper.year) else None,
        venue=(paper.venue or "").strip() or None,
        source=paper.source,
        doi=doi or None,
        arxiv_id=arxiv_id or None,
        link=link,
        has_abstract=len((paper.abstract or "").strip()) >= 40,
        cited_by_count=paper.cited_by_count if _valid_int(paper.cited_by_count) else None,
    )

    return ValidationMatrix(
        status=status,
        label=STATUS_LABELS[status],
        summary=STATUS_SUMMARIES[status],
        score=score,
        passed=passed_count,
        total=len(applicable),
        checks=checks,
        basics=basics,
    )


def matrix_for(paper: Paper) -> ValidationMatrix:
    """Return the paper's matrix, or build it now when the paper has none."""
    return paper.validation or build_matrix(paper)


def validate_papers(papers: list[Paper]) -> list[Paper]:
    """Return copies of the papers with the validation matrix attached."""
    return [
        paper.model_copy(update={"validation": build_matrix(paper)})
        for paper in papers
    ]


def failed_labels(paper: Paper) -> list[str]:
    """Labels of the checks that failed for this paper."""
    return [check.label for check in matrix_for(paper).checks if check.passed is False]


def summarize_validation(papers: list[Paper]) -> dict[str, int]:
    """Count papers by validation status."""
    counts = {status: 0 for status in STATUS_ORDER}
    for paper in papers:
        counts[matrix_for(paper).status] += 1
    return counts
