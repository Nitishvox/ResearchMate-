from app.sources.models import Paper
from app.validation.matrix import (
    build_matrix,
    failed_labels,
    summarize_validation,
    validate_papers,
)


def paper(**overrides) -> Paper:
    data = dict(
        title="Artificial Intelligence in Healthcare: A Review",
        authors=["Ada Lovelace", "Grace Hopper"],
        year=2024,
        abstract="A long enough abstract about AI in healthcare and clinical care.",
        link="https://arxiv.org/abs/2401.00001",
        source="arxiv",
        arxiv_id="2401.00001",
        doi=None,
    )
    data.update(overrides)
    return Paper(**data)


def check_by_id(matrix, check_id):
    return next(check for check in matrix.checks if check.id == check_id)


def test_complete_arxiv_paper_is_authorised_and_basics_are_extracted():
    matrix = build_matrix(paper())

    assert matrix.status == "authorised"
    assert matrix.label == "Authorised"
    assert matrix.score == 1.0
    assert matrix.passed == matrix.total
    assert all(check.passed is True for check in matrix.checks if check.passed is not None)
    assert check_by_id(matrix, "doi").passed is None

    basics = matrix.basics
    assert basics.title == "Artificial Intelligence in Healthcare: A Review"
    assert basics.first_author == "Ada Lovelace"
    assert basics.author_count == 2
    assert basics.year == 2024
    assert basics.source == "arxiv"
    assert basics.arxiv_id == "2401.00001"
    assert basics.doi is None
    assert basics.has_abstract is True


def test_doi_link_and_year_are_checked_for_openalex_papers():
    matrix = build_matrix(
        paper(
            source="openalex",
            arxiv_id="2305.06983",
            year=2023,
            doi="https://doi.org/10.18653/v1/2023.emnlp-main.495",
            link="https://doi.org/10.18653/v1/2023.emnlp-main.495",
            venue="EMNLP",
            cited_by_count=42,
        )
    )

    assert matrix.status == "authorised"
    assert matrix.basics.doi == "10.18653/v1/2023.emnlp-main.495"
    assert matrix.basics.venue == "EMNLP"
    assert matrix.basics.cited_by_count == 42
    assert check_by_id(matrix, "doi").passed is True
    assert check_by_id(matrix, "year_matches_id").passed is True


def test_paper_without_persistent_id_is_partial():
    matrix = build_matrix(paper(arxiv_id=None, link="https://example.org/p"))

    assert matrix.status == "partial"
    assert matrix.label == "Partial"
    assert check_by_id(matrix, "persistent_id").passed is False
    assert check_by_id(matrix, "doi").passed is None
    assert check_by_id(matrix, "arxiv_id").passed is None
    assert check_by_id(matrix, "year_matches_id").passed is None
    assert matrix.total == 6  # three not-applicable checks are not counted


def test_missing_authors_or_implausible_year_is_partial():
    no_authors = build_matrix(paper(authors=[]))
    assert no_authors.status == "partial"
    assert check_by_id(no_authors, "authors").passed is False

    old_year = build_matrix(paper(year=1800, arxiv_id=None))
    assert old_year.status == "partial"
    assert check_by_id(old_year, "year").passed is False


def test_bad_link_is_not_authorised():
    for link in ("not a link", "ftp://arxiv.org/abs/2401.00001", "http://localhost/paper"):
        matrix = build_matrix(paper(link=link))
        assert matrix.status == "not_authorised", link
        assert check_by_id(matrix, "link").passed is False


def test_unknown_source_is_not_authorised():
    matrix = build_matrix(paper(source="blog"))
    assert matrix.status == "not_authorised"
    assert check_by_id(matrix, "trusted_source").passed is False


def test_invalid_doi_or_arxiv_id_is_not_authorised():
    bad_doi = build_matrix(paper(doi="12345/not-a-doi"))
    assert bad_doi.status == "not_authorised"
    assert check_by_id(bad_doi, "doi").passed is False

    bad_arxiv = build_matrix(paper(arxiv_id="not-an-id"))
    assert bad_arxiv.status == "not_authorised"
    assert check_by_id(bad_arxiv, "arxiv_id").passed is False


def test_year_that_does_not_match_the_arxiv_id_is_not_authorised():
    matrix = build_matrix(paper(year=2020, arxiv_id="2401.00001"))
    assert matrix.status == "not_authorised"
    check = check_by_id(matrix, "year_matches_id")
    assert check.passed is False
    assert "2024" in check.detail


def test_placeholder_title_is_not_authorised():
    matrix = build_matrix(paper(title="Untitled"))
    assert matrix.status == "not_authorised"
    assert check_by_id(matrix, "title").passed is False


def test_validate_papers_attaches_the_matrix_and_summary_counts():
    good = paper()
    partial = paper(title="A valid title with no ID at all", arxiv_id=None, link="https://example.org/p")
    bad = paper(title="A valid title with a bad link", link="not-a-link")

    result = validate_papers([good, partial, bad])

    assert [item.validation.status for item in result] == ["authorised", "partial", "not_authorised"]
    assert result[0].validation is not None
    assert summarize_validation(result) == {
        "authorised": 1,
        "partial": 1,
        "not_authorised": 1,
    }
    assert failed_labels(result[2]) == ["Link is valid"]
