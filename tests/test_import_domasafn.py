"""Rulings from the printed volumes → documents (scripts/import_domasafn.py), and their scanned pages as a PDF."""
from __future__ import annotations

import datetime as dt
import sys
import uuid
from pathlib import Path

import fitz
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import engine.config.sources as sources_config
import import_domasafn as imp
from engine.config.sources import get_config
from engine.processors.domasafn import Line, Reading, Ruling
from engine.processors.stored_pdf import cut_scan, has_scan

HRD, FELD = get_config("haestirettur"), get_config("felagsdomur")
SRC = uuid.UUID(int=1)


def _ruling(*texts, **row):
    base = {"merkimidi_id": 31470, "dagsetning": "1964-01-10", "malsnr": ["176/1962"], "bls_fremsta": "1964:10", "bls_seinasta": "19",
            "tegund": "dómur", "pdf_slod": "https://example.org/x"}
    lines = [Line(10, 20, 20 + 12 * i, 300, 10, t) for i, t in enumerate(texts)]
    return Ruling(31470, {**base, **row}, lines, [], ("Hæstaréttardómar 1964", 12), ("Hæstaréttardómar 1964", 21))


def _reading(**over):
    base = dict(body="Mál þetta er höfðað.\n\n" + "Texti dómsins. " * 20 + "\n\n## Dómsorð:\n\nSýkn.", lower="## Dómur bæjarþings.\n\nMálið.",
                plaintiffs=[{"name": "Jón Jónsson", "lawyer": None}], defendants=[{"name": "Páli Pálssyni", "lawyer": None}],
                keywords=["Skaðabætur"], page_offsets=[{"char": 0, "printed": 10}], heading="Dómur Hæstaréttar.")
    return Reading(**{**base, **over})


def _doc(ruling=None, reading=None, config=HRD):
    return imp.build_document(ruling or _ruling(), reading or _reading(), source_id=SRC, config=config)


def test_the_document_carries_the_list_and_the_place_in_print():
    d = _doc()
    assert (d.external_id, d.case_number, d.document_date, d.court, d.verdict_type) == (
        "domasafn-409-31470", "176/1962", dt.date(1964, 1, 10), "Hrd.", "Dómur")
    assert (d.volume, d.page_start, d.page_end, d.instance_tier, d.url) == (1964, 10, 19, 3, None)
    assert d.page_offsets == [{"char": 0, "printed": 10}]
    assert d.raw_api_data["listi"]["merkimidi_id"] == 31470
    assert d.raw_api_data["case_numbers"] == ["176/1962"]
    assert d.raw_api_data["scan"] == [{"file": "Domstolar/Haestirettur_1920-2002/Hæstaréttardómar 1964.pdf", "first": 12, "last": 21}]
    assert not d.validation_errors


def test_a_ruling_across_two_volumes_names_both():
    r = _ruling()
    r.last = ("Hæstaréttardómar 1964 - 2. bindi", 1)
    assert [(x["first"], x["last"]) for x in _doc(r).raw_api_data["scan"]] == [(12, None), (0, 1)]


def test_the_first_printed_number_of_joined_cases_is_the_case_number():
    r = _ruling("Miðvikudaginn 25. maí 1927.", "Nr. 8/1927 og 16/1927. A gegn B", malsnr=["16/1927", "8/1927"])
    d = _doc(r)
    assert d.case_number == "8/1927" and d.raw_api_data["case_numbers"] == ["8/1927", "16/1927"]


def test_an_impossible_year_in_the_list_gives_way_to_the_print():
    r = _ruling("Miðvikudaginn 29. apríl 1953.", "Nr. 20/1953. A", dagsetning="1953-04-29", malsnr=["20/1983"])
    assert _doc(r).case_number == "20/1953"
    r = _ruling("Miðvikudaginn 21. okt. 1925.", "Nr. 36/1929. A", dagsetning="1925-10-21", malsnr=["36/1929"])
    assert _doc(r).case_number == "36/1929"             # misprinted in the book itself


def test_a_ruling_without_a_number_keeps_none():
    d = _doc(_ruling(malsnr=None))
    assert d.case_number is None and d.raw_api_data["case_numbers"] == []
    assert {"field": "case_number", "message": "Missing"} in d.validation_errors


def test_the_type_comes_from_the_list():
    assert _doc(_ruling(tegund="úrskurður")).verdict_type == "Úrskurður"
    d = _doc(_ruling(tegund="ákvörðun"))
    assert d.verdict_type == "Ákvörðun" and not d.validation_errors


@pytest.mark.parametrize("plaintiff, keywords, body, case_type", [
    ("Rjettvísin", None, "Texti", "Áfrýjað sakamál"),
    ("Valdstjórnin", None, "Texti", "Áfrýjað sakamál"),
    ("Á kæruvaldið", ["Kærumál"], "Texti", "Kært sakamál"),
    ("Jón Jónsson", ["Kærumál"], "Texti", "Kært einkamál"),
    ("Jón Jónsson", None, "Með kæru, dags. 4. des. f. á., er hingað barst 22. s. m., kærir sóknaraðili", "Kært einkamál"),
    ("Jón Jónsson", None, "Mál þetta er höfðað", "Áfrýjað einkamál"),
    (None, None, "Mál þetta er höfðað", "Áfrýjað einkamál"),
])
def test_the_kind_of_case_is_read_from_the_print(plaintiff, keywords, body, case_type):
    who = [{"name": plaintiff, "lawyer": None}] if plaintiff else None
    assert _doc(reading=_reading(plaintiffs=who, keywords=keywords, body=body)).case_type == case_type


def test_the_labour_court_has_no_kind_of_case():
    r = _ruling()
    r.first = r.last = ("Félagsdómur 1939-1942_útg1.0.1-OCR", 30)
    d = _doc(r, config=FELD)
    assert (d.external_id, d.court, d.case_type) == ("domasafn-949-31470", "Féld.", None)
    assert d.raw_api_data["scan"][0]["file"] == "Domstolar/Félagsdómur/Félagsdómur 1939-1942_útg1.0.1-OCR.pdf"


def test_only_rulings_from_before_the_courts_own_website_are_taken():
    rows = [{"merkimidi_id": i, "dagsetning": day, "bls_fremsta": p, "bls_seinasta": "2"} for i, day, p in
            ((1, "1998-12-17", "1998:1"), (2, "1999-01-14", "1999:1"), (3, None, "1950:1"), (4, "1950-01-01", None))]
    assert [x["merkimidi_id"] for x in imp.wanted(rows, HRD)] == [1]


# ── the scanned pages ────────────────────────────────────────────────────────

@pytest.fixture
def volume(tmp_path, monkeypatch):
    monkeypatch.setattr(sources_config, "RAW_DIR", str(tmp_path / "raw"))
    p = tmp_path / "Urlausnir" / "Domstolar" / "V" / "Hæstaréttardómar 1964.pdf"
    p.parent.mkdir(parents=True)
    d = fitz.open()
    for i in range(6):
        d.new_page().insert_text((72, 72), f"page {i}")
    d.save(p)
    return "Domstolar/V/Hæstaréttardómar 1964.pdf"


def _texts(data):
    return [p.get_text().strip() for p in fitz.open("pdf", data)]


def test_the_rulings_own_pages_are_cut_out_of_the_volume(volume):
    raw = {"scan": [{"file": volume, "first": 2, "last": 3}]}
    assert has_scan(raw) and _texts(cut_scan(raw)) == ["page 2", "page 3"]


def test_pages_out_of_two_volumes_are_joined(volume):
    assert _texts(cut_scan({"scan": [{"file": volume, "first": 5, "last": None}, {"file": volume, "first": 0, "last": 1}]})) == ["page 5", "page 0", "page 1"]


def test_no_scan_or_a_file_outside_the_folder_gives_nothing(volume):
    for raw in ({}, {"scan": []}, {"scan": [{"file": "Domstolar/V/other.pdf", "first": 0, "last": 0}]},
                {"scan": [{"file": "../raw/x.pdf", "first": 0, "last": 0}]}):
        assert not has_scan(raw) and cut_scan(raw) is None
