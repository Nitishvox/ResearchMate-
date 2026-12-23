from app.sources.dedup import deduplicate, normalize_title
from app.sources.models import Paper


def paper(title: str, source: str = "arxiv", doi: str | None = None, arxiv_id: str | None = None) -> Paper:
    return Paper(
        title=title,
        authors=["A. Author"],
        year=2024,
        abstract="",
        link="https://example.org/p",
        source=source,
        doi=doi,
        arxiv_id=arxiv_id,
    )


def test_same_title_with_different_spacing_and_case_is_a_duplicate():
    papers = [
        paper("AI in Healthcare: A Review"),
        paper("ai in healthcare - a review", source="semantic_scholar"),
    ]
    assert len(deduplicate(papers)) == 1
    assert deduplicate(papers)[0].source == "arxiv"


def test_same_doi_is_a_duplicate_even_when_titles_differ():
    papers = [
        paper("Review of clinical AI", source="arxiv", doi="10.1000/ABC"),
        paper("A different title", source="semantic_scholar", doi="10.1000/abc"),
    ]
    assert len(deduplicate(papers)) == 1


def test_same_arxiv_id_is_a_duplicate_even_when_titles_differ():
    papers = [
        paper("Review of clinical AI", source="arxiv", arxiv_id="2401.00001"),
        paper("Another title", source="semantic_scholar", arxiv_id="2401.00001"),
    ]
    assert len(deduplicate(papers)) == 1


def test_different_papers_are_kept_in_order():
    papers = [
        paper("First paper"),
        paper("Second paper", source="semantic_scholar"),
        paper("Third paper", source="pmc"),
    ]
    result = deduplicate(papers)
    assert [p.title for p in result] == ["First paper", "Second paper", "Third paper"]


def test_normalize_title_keeps_only_letters_and_digits():
    assert normalize_title("  Deep-Learning: A Survey (2024)! ") == "deep learning a survey 2024"
