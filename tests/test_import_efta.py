import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from engine.config.sources import get_config
from import_efta import build_document, case_number, file_url, concerns_iceland, keywords, parties, pick_document, verdict_type

_CASE = {
    "id": "c-wp-10644", "ref": "E-7/25", "status": "Decided", "type": "Advisory Opinion",
    "parties": "Ólafur Þór Jónsson and others v The National Energy Authority of Iceland (Orkustofnun)",
    "source": "Iceland", "subjectMatter": ["Environment"],
    "keywords": "Water Framework Directive 2000/60/EC – Status of a groundwater body",
    "description": "<p>Request for an Advisory Opinion &ndash; Héraðsdómur Reykjavíkur</p>",
    "judgmentDate": "2025-12-16", "documents": ["d0", "d1", "d2"], "diary": [{"x": 1}],
}
_DL = {
    "d0": {"id": "d0", "docType": "Request for an Advisory Opinion", "language": "Icelandic", "file": "u0"},
    "d1": {"id": "d1", "docType": "Judgment", "language": "English", "file": "u1", "date": "2025-12-16"},
    "d2": {"id": "d2", "docType": "Judgment", "language": "Icelandic", "file": "u2", "date": ""},
}


def test_icelandic_judgment_preferred_over_english():
    assert pick_document(_CASE, _DL)["id"] == "d2"
    assert pick_document(_CASE, {k: v for k, v in _DL.items() if k != "d2"})["id"] == "d1"


def test_order_used_when_no_judgment_and_none_when_no_file():
    dl = {"o": {"id": "o", "docType": "Order of the Court", "language": "English", "file": "u"}}
    case = {**_CASE, "documents": ["o"]}
    assert pick_document(case, dl)["id"] == "o"
    assert verdict_type(case, dl["o"]) == "Úrskurður"
    assert pick_document({**_CASE, "documents": []}, dl) is None


def test_verdict_type_by_procedure():
    assert verdict_type(_CASE, _DL["d2"]) == "Ráðgefandi álit"
    assert verdict_type({**_CASE, "type": "Direct Action"}, _DL["d2"]) == "Dómur"


def test_concerns_iceland():
    assert concerns_iceland(_CASE)
    assert concerns_iceland({"source": "", "parties": "EFTA Surveillance Authority v Iceland"})
    assert not concerns_iceland({"source": "Norway", "parties": "A v Staten"})


def test_parties_and_keywords():
    assert parties(_CASE) == ([{"name": "Ólafur Þór Jónsson and others"}],
                              [{"name": "The National Energy Authority of Iceland (Orkustofnun)"}])
    assert parties({"parties": "Criminal Proceedings Against A"}) == (
        [{"name": "Criminal Proceedings Against A"}], None)
    assert keywords(_CASE) == ["Environment", "Water Framework Directive 2000/60/EC",
                               "Status of a groundwater body"]


def test_build_document():
    cfg = get_config("efta_domstollinn")
    doc = build_document(_CASE, _DL["d2"], "Dómur EFTA-dómstólsins " * 20, uuid.uuid4(), cfg,
                         list(_DL.values()))
    assert doc.case_number == "E-7/25"
    assert doc.document_date == date(2025, 12, 16)
    assert doc.lang == "is"
    assert doc.court == "EFTAd."
    assert doc.verdict_type == "Ráðgefandi álit"
    assert doc.summary == "Request for an Advisory Opinion – Héraðsdómur Reykjavíkur"
    assert "diary" not in doc.raw_api_data["case"]
    assert doc.url == "https://eftacourt.int/cases/c-wp-10644"
    assert not [e for e in (doc.validation_errors or []) if e["field"] != "keywords"]


def test_file_url_rewrites_backend_host():
    d = {"file": "https://efta_back.on-forge.com/storage/imports/1d14b.pdf", "title": "7/25 Judgment (IS)"}
    assert file_url(d) == "https://eftacourt.int/files/1d14b.pdf/7-25%20Judgment%20%28IS%29.pdf"
    d2 = {"file": "https://api.eftacourt.int/storage/uploads/abc.pdf", "title": "x"}
    assert file_url(d2) == d2["file"]


def test_joined_case_number():
    assert case_number("Joined Cases E-8/15 and E-9/15") == "E-8/15 og E-9/15"
    assert case_number("E-7/25") == "E-7/25"


def test_joined_case_number_drops_comma_before_and():
    from scripts.import_efta import case_number
    assert case_number("Joined Cases E-5/04, E-6/04, and E-7/04") == "E-5/04, E-6/04 og E-7/04"
