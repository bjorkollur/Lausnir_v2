"""The source „Eldri lögfræðirit“: where it is listed, how a book is cited and printed."""
import uuid
from datetime import date

from engine.config.source_groups import SCOPE_TREE
from engine.config.sources import get_config
from engine.database.models import Document
from engine.processors.renderer import to_markdown, to_urlausn
from engine.processors.validator import validate

CONFIG = get_config("eldri_logfraedirit")


def _doc(authors=("Einar Arnórsson",), year=1945, **kw):
    return Document(id=uuid.uuid4(), external_id="x", court="Eldri rit.", case_number="Réttarsaga Alþingis", verdict_type="Bók",
                    document_date=date(year, 1, 1) if year else None, plaintiffs=[{"name": a, "lawyer": None} for a in authors] or None,
                    **{"body_text": "Alþingi var stofnað. " * 20, **kw})


def test_it_is_a_source_of_books_beside_the_newer_ones():
    assert (CONFIG.display_name, CONFIG.abbreviation, CONFIG.kind, CONFIG.case_number_is_title) == ("Eldri lögfræðirit", "Eldri rit.", "book", True)
    books = next(c for c in SCOPE_TREE if c["key"] == "baekur")
    assert [leaf["key"] for leaf in books["children"]] == ["logfraediritgerdir", "logfraedibaekur", "eldri_logfraedirit"]


def test_a_book_is_cited_by_author_title_and_year():
    assert to_urlausn(_doc(), CONFIG) == "Eldri rit. Einar Arnórsson: Réttarsaga Alþingis (1945)"
    assert to_urlausn(_doc(authors=()), CONFIG) == "Eldri rit. Réttarsaga Alþingis (1945)"
    assert to_urlausn(_doc(authors=("A B", "C D"), year=None), CONFIG) == "Eldri rit. A B og C D: Réttarsaga Alþingis"


def test_newer_books_are_cited_as_before():
    newer = _doc()
    newer.court = "Bók."
    assert to_urlausn(newer, get_config("logfraedibaekur")) == "Bók. Réttarsaga Alþingis 1. janúar 1945 – Bók"


def test_the_page_opens_with_title_and_author_and_marks_the_printed_pages():
    text = "Kaupandi greiðir verðið þegar varan er afhent."
    md = to_markdown(_doc(body_text=text, page_offsets=[{"pdf": 2, "char": 0, "printed": 1}, {"pdf": 3, "char": 24, "printed": 2}]), CONFIG)
    assert md.startswith("# Réttarsaga Alþingis\n")
    assert "**Einar Arnórsson**" in md and "1. janúar" not in md
    assert "Kaupandi greiðir verðið <!-- bls. 2 -->þegar varan" in md


def test_books_from_the_nineteenth_century_are_not_an_error():
    assert validate(_doc(year=1846), CONFIG) == []


def test_a_missing_year_is_flagged_but_missing_keywords_are_not():
    assert validate(_doc(), CONFIG) == []
    assert [e["field"] for e in validate(_doc(year=None), CONFIG)] == ["document_date"]
