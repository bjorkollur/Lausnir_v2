"""Rulings before 2017 from urlausnir.is: number, date, text and heading. All names and cases are invented."""
import uuid
from datetime import date

import pytest

from engine.config.sources import get_config
from scripts import import_urlausnir as iu

_FILLER = "Málsatvik.\n" + "M varð fyrir tjóni og krefst bóta úr tryggingunni.\n" * 12

_VAT = f"""
ÚRSKURÐARNEFND Í VÁTRYGGINGAMÁLUM \xa0
Fjármálaeftirlitið · Suðurlandsbraut 32 · 108 Reykjavík · Sími: 525 2700 · Fax: 525 2727
________________________________________________________________
___
Mál nr. 61/2009

M
og
vátryggingafélagið X v/ ábyrgðartryggingar eiganda sundlaugar.


Stúlka slasaðist í rennibraut í sundlaug.

Gögn.
1. Málskot, móttekið 5.2.2009, ásamt fylgigögnum.
{_FILLER}ÚRSKURÐARNEFND Í VÁTRYGGINGAMÁLUM  2
Álit.
Ekki er sýnt fram á va nrækslu.
Niðurstaða.
M á ekki rétt á bó tum.

Reykjavík 10.3.2009.

___________________________
Jóna Jónsdóttir hdl.
___________________________ _____________ _____________
Jón Jónsson hrl.
"""

_FJA = f"""ÚRSKURÐARNEFND UM VIÐSKIPTI VIÐ FJÁRMÁLAFYRIRTÆKI
139
Ár 2012, föstudaginn 2. mars, erf undur haldinn í úrskurðarnefnd um
viðskipti við fjármálafyrirtæki.
Fyrir er tekið endurupptaka mál nr. 29/2011:
M
gegn
F
og kveðinn upp svohljóðandi
ú r s k u r ð u r :
I.
Málsmeðferð.
Málið barst úrskurðarnefndinni 6. janúar 2012 með kvörtun.
{_FILLER}Ú r s k u r ð a r o r ð:
Kröfum sóknaraðila, M, á hendur varnaraðila, F, er hafnað.
Reykjavík, 2. mars 2012.
Jóna Jónsdóttir


Ár 2011, miðvikudaginn 30. nóvember, er fundur haldinn í úrskurðarnefnd um
viðskipti við fjármálafyrirtæki.
"""


def _row(number, day, tail=None, **more):
    no, year = number.split("/")
    return {"merkimidi_id": 7, "dagsetning": day, "malsnr": [number], "tegund": "úrskurður",
            "vefid2": tail or f"Nefnd-{year}-{int(no):03d}", "pdf_slod": "https://example.org/x.pdf", **more}


# ── number ────────────────────────────────────────────────────────────────────

def test_the_number_is_the_one_listed():
    row = _row("120/1999", "1999-06-08", "Nefnd-1999-126")
    assert iu.case_number(row, [row]) == ("120/1999", None)


def test_a_number_that_belongs_to_another_ruling_gives_way_to_the_file_name():
    first, second = _row("213/2012", "2012-06-19"), _row("213/2012", "2013-06-25", "Nefnd-2013-213")
    assert iu.case_number(second, [first, second]) == ("213/2013", "213/2012")
    assert iu.case_number(first, [first, second]) == ("213/2012", None)


def test_a_reopened_case_keeps_its_number():
    first, again = _row("115/2009", "2009-04-20"), _row("115/2009", "2009-05-05", "Nefnd-2009-115-endurupptaka")
    assert iu.case_number(again, [first, again]) == ("115/2009", None)
    assert iu.is_reopened(again, "") and not iu.is_reopened(first, "")


def test_an_unreadable_number_is_taken_from_the_file_name():
    row = _row("270/2018", "2018-10-30") | {"malsnr": ["/2018"]}
    assert iu.case_number(row, [row]) == ("270/2018", "/2018")


def test_only_cases_from_before_the_committees_own_site_begins():
    rows = [_row("433/2016", "2017-02-07"), _row("1/2017", "2017-02-07"), _row("4/1999", "1999-02-10")]
    assert [r["malsnr"][0] for r in iu.wanted(rows, "urnefnd_vatrygg")] == ["433/2016", "4/1999"]


# ── date ──────────────────────────────────────────────────────────────────────

def test_the_listed_date_stands():
    assert iu.decision_date(_row("61/2009", "2009-03-10"), _VAT) == (date(2009, 3, 10), None)


def test_a_listed_date_before_the_case_arrived_gives_way_to_the_signature():
    assert iu.decision_date(_row("29/2011", "2011-03-02"), _FJA.split("Ár 2011")[0]) == (date(2012, 3, 2), None)


def test_a_date_that_cannot_be_right_is_kept_and_reported():
    text = _VAT.replace("5.2.2009", "25.11.2009")
    day, problem = iu.decision_date(_row("61/2009", "2009-03-10"), text)
    assert day == date(2009, 3, 10) and "25.11.2009" in problem


# ── text ──────────────────────────────────────────────────────────────────────

def test_the_text_starts_at_the_heading_without_page_furniture():
    text, mended = iu.ruling_text(_VAT, "urnefnd_vatrygg")
    assert text.startswith("Mál nr. 61/2009\n")
    assert text.endswith("Jón Jónsson hrl.")
    assert "ÚRSKURÐARNEFND" not in text and "Fjármálaeftirlitið" not in text and "_" not in text
    assert "vanrækslu" in text and "bótum" in text and mended == 2
    assert "\n\n\n" not in text


def test_the_heading_of_the_next_ruling_is_cut_off_the_end():
    text, _ = iu.ruling_text(_FJA, "urnefnd_fjarmal")
    assert text.startswith("Ár 2012, föstudaginn 2. mars, er fundur haldinn")
    assert text.endswith("Jóna Jónsdóttir")
    vat, _ = iu.ruling_text(_VAT + "Mál nr. 62/2009\nM og\n", "urnefnd_vatrygg")
    assert vat.endswith("Jón Jónsson hrl.")


def test_a_running_title_inside_a_line_is_removed():
    raw = _FJA.replace("Málsatvik.\n", "Málsatvik.\nHann bað um það á árinu 2009 ÚRSKURÐARNEFND UM VIÐSKIPTI VIÐ\nFJÁRMÁLAFYRIRTÆKI 3\nog fékk.\n")
    assert "á árinu 2009\nog fékk." in iu.ruling_text(raw, "urnefnd_fjarmal")[0]


@pytest.mark.parametrize("heading", ["Mál nr. 129./2005.", "Mál 65/2012", "Mál nr. 207/2009 (áður 44/2007)",
                                     "Mál nr. 172/2009. Endurupptaka", "Mál nr. 347/201"])
def test_odd_headings_start_the_text(heading):
    text, _ = iu.ruling_text(_VAT.replace("Mál nr. 61/2009", heading), "urnefnd_vatrygg")
    assert text.startswith(heading)


# ── heading: insurance and subject ────────────────────────────────────────────

@pytest.mark.parametrize("header, insurance, subject", [
    ("M\nog\nvátryggingafélagið X v/ ábyrgðartryggingar eiganda sundlaugar.\n\nStúlka slasaðist í rennibraut.",
     ["Ábyrgðartrygging"], "Stúlka slasaðist í rennibraut."),
    ("M og\nVátryggingafélagið V v. slysatryggingar sjómanna\nSjómaður hlaut slynk á öxl þ. 23.1.2011.",
     ["Slysatrygging sjómanna"], "Sjómaður hlaut slynk á öxl þ. 23.1.2011."),
    ("M\nog\nV (vátryggingafélag)\n. v/sumarhúsatryggingar\nVatnstjón 28.01. 2011.",
     ["Sumarhúsatrygging"], "Vatnstjón 28.01. 2011."),
    ("M\nog\nvátryggingafélagið X v/ ábyrgðartryggingar bifreiðarinnar A\nog\nvátryggingafélagið Y v/ ábyrgðartryggingar "
     "bifreiðarinnar B.\n\nÁrekstur á móts við hús nr. 22 þann 13.5.2013.",
     ["Ábyrgðartrygging ökutækis"], "Árekstur á móts við hús nr. 22 þann 13.5.2013."),
    ("M og\nX ehf. f.h. vátryggingafélagsins V  v. leiguverndartryggingar H\n\nÁgreiningur um greiðslu úr\nleiguverndartryggingu.",
     ["Leiguverndartrygging"], "Ágreiningur um greiðslu úr leiguverndartryggingu."),
    ("M\nog V vegna málskostnaðartryggingar fjölskyldutryggingar.\n\nÁgreiningur um gildissvið.",
     ["Málskostnaðartrygging", "Fjölskyldutrygging"], "Ágreiningur um gildissvið."),
    ("M og\nV vegna\nmálskostnaðartryggingar (After-the-event legal expences)\nKrafa um greiðslu málskostnaðar.",
     ["Málskostnaðartrygging"], "Krafa um greiðslu málskostnaðar."),
    ("M\nog\nVátryggingafélagið X v/A\nog\nVátryggingafélagið X v/ B\nM slasaðist við árekstur á Suðurlandsvegi.",
     [], "M slasaðist við árekstur á Suðurlandsvegi."),
    ("Endurupptaka\nM\nog\nVátryggingafélagið Vátryggingar hf. v/ kaskótryggingar\nÁkeyrsla.", ["Kaskótrygging"], "Ákeyrsla."),
    ("M\nog\nV", [], None),
    ("M\nog\nVátryggingarfélagið V v/ húseigandatryggingar\nTilraun til innbrots.", ["Húseigendatrygging"], "Tilraun til innbrots."),
    ("(M)  og\nVátryggingafélag (V-1) v.  (A) og\nVátryggingfélagið (V-2) v.  (B)\n\nFjöldaárekstur 16 bifreiða.", [], "Fjöldaárekstur 16 bifreiða."),
])
def test_header(header, insurance, subject):
    assert iu.read_header(f"Mál nr. 1/2010\n{header}\nGögn.\n1. Málskot móttekið 1.1.2010.\n") == (insurance, subject)


@pytest.mark.parametrize("evidence", ["Gögn:\nMálskot, móttekið 1.1.2010.", "Gögn.S\n1.  Málskot móttekið", "1. Málskot, móttekið 1.1.2010."])
def test_header_ends_where_the_evidence_begins(evidence):
    header = "Mál nr. 1/2010\nM\nog\nvátryggingafélagið V v/ líftryggingar.\nÁgreiningur um bótaskyldu.\n"
    assert iu.read_header(header + evidence + "\n") == (["Líftrygging"], "Ágreiningur um bótaskyldu.")


# ── the document ──────────────────────────────────────────────────────────────

def _doc(text, row, source):
    return iu.build_document(row, {"texti_urlausnar": text, "texti_urlausnar_md5": "abc"}, [row],
                             source_id=uuid.uuid4(), config=get_config(source))


def test_insurance_document():
    doc = _doc(_VAT, _row("61/2009", "2009-03-10"), "urnefnd_vatrygg")
    assert (doc.external_id, doc.case_number, doc.court, doc.verdict_type) == ("urlausnir-7", "61/2009", "ÚRVÁT.", "Úrskurður")
    assert doc.keywords == ["Ábyrgðartrygging"]
    assert doc.summary == "Stúlka slasaðist í rennibraut í sundlaug. M á ekki rétt á bótum."
    assert doc.url == "https://example.org/x.pdf"
    raw = doc.raw_api_data
    assert raw["origin"] == "urlausnir.is" and raw["texti_md5"] == "abc" and raw["mended_words"] == 2
    assert raw["listi"]["merkimidi_id"] == 7 and "reopened" not in raw
    assert doc.validation_errors is None


def test_finance_document_reopened():
    doc = _doc(_FJA, _row("29/2011", "2012-03-02", "Nefnd-2011-029-endurupptaka"), "urnefnd_fjarmal")
    assert doc.raw_api_data["reopened"] is True
    assert doc.keywords == ["Endurupptaka"]
    assert doc.summary == "Kröfum sóknaraðila, M, á hendur varnaraðila, F, er hafnað."


def test_corrected_number_and_impossible_date_are_on_record():
    row = _row("213/2012", "2009-01-02", "Nefnd-2009-213")
    doc = iu.build_document(row, {"texti_urlausnar": _VAT.replace("10.3.2009", "2.1.2009")}, [row, _row("213/2012", "2012-06-19") | {"merkimidi_id": 8}],
                            source_id=uuid.uuid4(), config=get_config("urnefnd_vatrygg"))
    assert doc.case_number == "213/2009" and doc.raw_api_data["case_number_printed"] == "213/2012"
    assert any(e["field"] == "document_date" and "málskot" in e["message"] for e in doc.validation_errors)
