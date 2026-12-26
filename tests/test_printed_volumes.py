"""Rulings from printed volumes: how they are cited, rendered, anchored and found by page."""
from __future__ import annotations

import datetime as dt
import uuid

import pytest

from engine.config.sources import get_config
from engine.database.models import Document
from engine.processors.citation_resolver import CitationIndex, resolve
from engine.processors.citations import extract_citations
from engine.processors.renderer import to_markdown, to_urlausn
from engine.search.passage_index import build_passage_rows

HRD, FELD = get_config("haestirettur"), get_config("felagsdomur")


def _doc(**over):
    base = dict(court="Hrd.", case_number="176/1962", document_date=dt.date(1964, 1, 10), verdict_type="Dómur",
                volume=1964, page_start=10, page_end=19)
    return Document(**{**base, **over})


# ── citation form ────────────────────────────────────────────────────────────

def test_a_printed_ruling_is_cited_by_year_and_page():
    assert to_urlausn(_doc(), HRD) == "Hrd. 1964, bls. 10 (nr. 176/1962)"
    assert to_urlausn(_doc(court="Féld.", case_number="5/1991", volume=1991, page_start=398), FELD) == "Féld. 1991, bls. 398 (nr. 5/1991)"


def test_a_printed_ruling_without_a_case_number_is_cited_by_page_alone():
    assert to_urlausn(_doc(case_number=None, volume=1936, page_start=564), HRD) == "Hrd. 1936, bls. 564"


def test_other_rulings_are_cited_as_before():
    assert to_urlausn(_doc(volume=None, page_start=None, page_end=None, case_number="25/2020",
                           document_date=dt.date(2020, 5, 5)), HRD) == "Hrd. 25/2020 5. maí 2020 – Dómur"


# ── reading view ─────────────────────────────────────────────────────────────

BODY = "Fyrsta málsgrein nær yfir á næstu síðu.\n\n## Dómsorð:\n\nSýkn."
LOWER = "## Dómur bæjarþings Akureyrar 4. júní 1962.\n\nMálið er höfðað hér."
OFFSETS = [{"char": 0, "printed": 10}, {"char": 26, "printed": 11},
           {"char": 0, "printed": 11, "layer": "lower_body"}, {"char": LOWER.index("höfðað"), "printed": 12, "layer": "lower_body"}]


def test_page_marks_do_not_break_the_paragraph_and_keep_to_their_own_layer():
    md = to_markdown(_doc(body_text=BODY, lower_body_text=LOWER, page_offsets=OFFSETS), HRD)
    assert "Fyrsta málsgrein nær yfir <!-- bls. 11 -->á næstu síðu." in md
    assert "Málið er <!-- bls. 12 -->höfðað hér." in md
    assert md.count("<!-- bls. 11 -->") == 2 and md.count("<!-- bls. 12 -->") == 1
    assert "\n## Dómur bæjarþings Akureyrar 4. júní 1962." in md


# ── passages ─────────────────────────────────────────────────────────────────

def test_passages_of_both_layers_know_their_pages():
    rows = build_passage_rows(None, BODY, LOWER, page_offsets=OFFSETS)
    pages = [(r["layer"], r["page_from"], r["page_to"]) for r in rows]
    assert pages[0] == ("body", 10, 11)
    assert pages[-1] == ("lower_body", 11, 12)


def test_offsets_without_a_layer_say_nothing_about_the_lower_text():
    rows = build_passage_rows(None, BODY, LOWER, page_offsets=OFFSETS[:2])
    assert (rows[-1]["layer"], rows[-1]["page_from"]) == ("lower_body", None)


# ── finding a ruling by page ─────────────────────────────────────────────────

def _cites(text):
    return [(c.target_court, c.raw_text) for c in extract_citations(text, doc_date=dt.date(2005, 1, 1)) if c.form == "reporter"]


@pytest.mark.parametrize("text, court, raw", [
    ("Sjá Hrd. 1972:920 um þetta.", "Hrd.", "Hrd. 1972:920"),
    ("sbr. hrd. 1995, bls. 2342.", "Hrd.", "hrd. 1995, bls. 2342"),
    ("(Hrd. 1989 bls. 1330)", "Hrd.", "Hrd. 1989 bls. 1330"),
    ("sbr. Hrd. 1996/1523.", "Hrd.", "Hrd. 1996/1523"),
    ("dómur H.1936:133 og fleira", "Hrd.", "H.1936:133"),
    ("sbr. H. 1997, 52 um þetta", "Hrd.", "H. 1997, 52"),
    ("í dómi Hæstaréttar í dómasafni 1994, bls. 2149, segir", "Hrd.", "dómasafni 1994, bls. 2149"),
    ("sem birtur er í dómasafni réttarins 1996 á bls. 786.", "Hrd.", "dómasafni réttarins 1996 á bls. 786"),
    ("dómi Hæstaréttar frá árinu 1993, bls. 1527", "Hrd.", "Hæstaréttar frá árinu 1993, bls. 1527"),
    ("dómur Hæstaréttar 10. apríl 1997, bls. 1162", "Hrd.", "Hæstaréttar 10. apríl 1997, bls. 1162"),
    ("dómi Hæstaréttar í máli nr. 3/1993 í dómasafni réttarins 1994, bls. 2514", "Hrd.", "dómasafni réttarins 1994, bls. 2514"),
    ("dómi Hæstaréttar 1978:1247", "Hrd.", "Hæstaréttar 1978:1247"),
    ("dómi Félagsdóms frá 4. júní 1992 (Fd. IX:506)", "Féld.", "Fd. IX:506"),
    ("sbr. Fd.XI:350", "Féld.", "Fd.XI:350"),
    ("í dómi Félagsdóms 1991, bls. 398", "Féld.", "Félagsdóms 1991, bls. 398"),
])
def test_page_citations_are_recognised(text, court, raw):
    assert _cites(text) == [(court, raw)]


def test_a_row_of_page_citations_is_read_to_the_end():
    assert [r for _, r in _cites("sbr. H 1993:2230, 1994:748 og 1995:1175 um sönnun")] == ["H 1993:2230", "1994:748", "1995:1175"]


@pytest.mark.parametrize("text", [
    "dóma Hæstaréttar í málum nr. 57/1999, 58/1999 og 60/1999",
    "sjá Þór Vilhjálmsson, Réttarfar, Reykjavík 1984, bls. 45",
    "Hrd. 700/2017",
    "dómi Hæstaréttar frá 1996. Alþingistíðindi 1997, bls. 300",
    "samkvæmt Hæstarétti árið 1995, 12 dögum síðar",
])
def test_other_numbers_are_not_page_citations(text):
    assert _cites(text) == []


U = [uuid.UUID(int=i) for i in range(1, 10)]
IDX = CitationIndex([
    (U[1], "Hrd.", "176/1962", dt.date(1964, 1, 10), "Dómur", 1964, 10, 19, ["176/1962"]),
    (U[2], "Hrd.", "50/1963", dt.date(1964, 1, 13), "Dómur", 1964, 19, 25, ["50/1963"]),
    (U[3], "Hrd.", "51/1963", dt.date(1964, 1, 20), "Dómur", 1964, 30, 30, ["51/1963"]),
    (U[4], "Hrd.", "52/1963", dt.date(1964, 1, 20), "Dómur", 1964, 30, 31, ["52/1963"]),
    (U[5], "Féld.", "2/1994", dt.date(1994, 12, 9), "Dómur", 1994, 282, 290, ["2/1994"]),
    (U[6], "Hrd.", None, dt.date(1936, 12, 18), "Dómur", 1936, 564, 567, None),
    (U[7], "Hrd.", "169/1985", dt.date(1986, 2, 28), "Dómur", 1986, 471, 498, ["169/1985", "170/1985", "252/1985"]),
    (U[8], "Hrd.", "700/2017", dt.date(2017, 11, 8), "Dómur"),
])


def _resolve(text, day=dt.date(2005, 1, 1)):
    (raw,) = extract_citations(text, doc_date=day)
    r = resolve(raw, index=IDX, from_doc_id=uuid.UUID(int=99), from_date=day)
    return r.status, r.to_doc_id, r.method, r.confidence


def test_a_page_where_one_ruling_begins_is_that_ruling():
    assert _resolve("Hrd. 1964, bls. 10") == ("resolved", U[1], "page_first", 1.0)
    assert _resolve("Hrd. 1964, bls. 19") == ("resolved", U[2], "page_first", 1.0)
    assert _resolve("Hrd. 1936, bls. 564") == ("resolved", U[6], "page_first", 1.0)


def test_a_page_inside_a_ruling_is_that_ruling_with_less_confidence():
    assert _resolve("Hrd. 1964, bls. 15") == ("resolved", U[1], "page_inside", 0.7)


def test_a_page_where_two_rulings_begin_is_ambiguous_and_an_unknown_page_stays_unlinked():
    assert _resolve("Hrd. 1964, bls. 30")[0] == "ambiguous"
    assert _resolve("Hrd. 1964, bls. 900")[0] == "pre_coverage"


def test_a_ruling_is_never_cited_before_it_was_given():
    assert _resolve("Hrd. 1964, bls. 10", dt.date(1950, 1, 1))[0] == "pre_coverage"


def test_labour_court_volumes_are_cited_by_roman_number():
    assert _resolve("Fd. X:282") == ("resolved", U[5], "page_first", 1.0)
    assert _resolve("Fd. IX:282")[0] == "pre_coverage"


def test_every_number_of_joined_cases_leads_to_the_ruling():
    assert _resolve("dómi Hæstaréttar í máli nr. 252/1985")[:2] == ("resolved", U[7])


def test_an_old_case_number_that_is_not_there_is_unresolved():
    assert _resolve("dómi Hæstaréttar í máli nr. 999/1970")[0] == "unresolved"
    assert _resolve("dómi Hæstaréttar í máli nr. 12/1915")[0] == "pre_coverage"


# ── sections and numbering ───────────────────────────────────────────────────

@pytest.mark.parametrize("heading", ["Því dæmist rétt vera:", "Því dæmist rjett vera:", "Þvi dæmist rétt vera", "Því úrskurðast:"])
def test_the_old_wording_of_the_operative_part_is_the_operative_part(heading):
    rows = build_passage_rows(None, f"Rökstuðningur dómsins.\n\n## {heading}\n\nDóminum skal óraskað.", None)
    assert [r["section_kind"] for r in rows] == ["annad", "domsord"]
    md = to_markdown(_doc(body_text=f"Rökstuðningur.\n\n## {heading}\n\nSýkn."), HRD)
    assert f"<!-- VERDICT -->\n## {heading}" in md


def test_the_phrase_in_running_text_is_no_heading():
    assert "VERDICT" not in to_markdown(_doc(body_text="Því dæmist rétt vera að sýkna stefnda."), HRD)


def test_a_numbered_list_in_a_printed_ruling_is_not_paragraph_numbering():
    body = "1. Fyrsti liður kröfugerðar.\n\n2. Annar liður kröfugerðar."
    (row,) = build_passage_rows(None, body, None, page_offsets=[{"char": 0, "printed": 296}])
    assert (row["para_from"], row["para_to"], row["page_from"]) == (None, None, 296)
    (row,) = build_passage_rows(None, body, None)
    assert (row["para_from"], row["para_to"]) == (1, 2)


# ── lists of citations ───────────────────────────────────────────────────────

def test_a_printed_ruling_is_cited_by_page_in_the_citation_lists_too():
    from engine.search.queries import _citation_ref
    row = {"other_id": U[1], "other_source": "haestirettur", "other_court": "Hrd.", "other_case": "176/1962", "other_date": dt.date(1964, 1, 13),
           "other_verdict": "Dómur", "other_volume": 1964, "other_page": 10, "passage_id": None, "layer": "body",
           "raw_text": "Hrd. 1964, bls. 10", "confidence": 1.0, "also_appeal": False}
    assert _citation_ref(row, None, None)["urlausn"] == "Hrd. 1964, bls. 10 (nr. 176/1962)"
