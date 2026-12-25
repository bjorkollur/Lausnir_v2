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


# ── Opinions of the consumer complaints committee ─────────────────────────────

_KVTH = "kaeruna_voruthjonusta"


def _opinion(heading="M-46/2011. Álit 9. nóvember 2011", sentence="M-46/2011", subject=None, operative="Kröfum álitsbeiðanda, X, er hafnað. "):
    subject = subject or """ Hinn 20. apríl sl. bað X , hér eftir nefnd álitsbeiðandi, um álit kærunefndar lausafjár - og
þjónustukaupa vegna galla sem hún segir hafa verið á lampa sem hún keypti af Y, hinn 20. júní 2010.
Álitsbeiðandi krefst þess að kaupunum verði rift. """
    return f""" 1
{heading}

Álit kærunefndar lausafjár- og þjónustukaupa
 Hinn 9. nóvember 2011 gaf kærunefnd lausafjár - og þjónustukaupa svohljóðandi álit í
málinu nr. {sentence}:
I
Álitaefni og kröfugerð
{subject}

II
Málsmeðferð kærunefndarinnar
{_FILLER}
 2
VI
Álitsorð
{operative}


_____________________________________
Jóna Jónsdóttir
formaður

______________________________                 ______________________________
             Jón J.K. Jónsson             Anna Önnudóttir
"""


def _opinion_row(number, day="2011-11-09", file=None, **more):
    return {"merkimidi_id": more.pop("ident", 1), "dagsetning": day, "malsnr": [number], "tegund": "álit",
            "vefid2": f"Kærunefndlausafjárogþjónustukaupa-{file or 1257}",
            "pdf_slod": f"https://example.is/{file}.pdf" if file else "https://example.is/getfile.aspx?itemid=1257", **more}


def test_opinion_number_is_the_listed_one_when_only_the_print_is_wrong():
    row = _opinion_row("32/2014", file="%c3%81lit%20032-2014")
    assert iu.opinion_number(row, [row], _opinion("M-32/2013 Álit", "M-32/2013")) == ("M-32/2014", "32/2013")


def test_opinion_number_is_the_listed_one_when_the_print_disagrees_with_itself():
    row = _opinion_row("95/2011")
    assert iu.opinion_number(row, [row], _opinion("M-95/2011. Álit", "M-95/2012")) == ("M-95/2011", None)


def test_opinion_number_is_the_printed_one_when_two_rulings_are_listed_under_one():
    row, other = _opinion_row("6/2008"), _opinion_row("6/2008", ident=2)
    assert iu.opinion_number(row, [row, other], _opinion("M-6/2009. Álit", "6/2009")) == ("M-6/2009", None)
    assert iu.opinion_number(other, [row, other], _opinion("M-6/2008 Álit", "M-6/2008")) == ("M-6/2008", None)


def test_opinion_number_is_the_printed_one_when_the_file_is_named_so_too():
    row = _opinion_row("84/2018", file="%c3%81lit%20084-2017")
    assert iu.opinion_number(row, [row], _opinion("M-84/2017. Álit", "M-84/2017")) == ("M-84/2017", None)


def test_opinion_number_with_a_letter():
    row = _opinion_row("97a/2016")
    assert iu.opinion_number(row, [row], _opinion("M-97a/2016. Álit", "M-97a/2016")) == ("M-97a/2016", None)


def test_the_same_opinion_published_under_two_numbers_is_taken_once():
    right, wrong = _opinion_row("2/2015", ident=1), _opinion_row("1/2015", ident=2)
    year_typo, older = _opinion_row("5/2015", ident=3), _opinion_row("5/2014", "2014-10-02", ident=4)
    texts = {1: _opinion("M-2/2015 Álit", "M-2/2015"), 2: _opinion("M-2/2015 Álit", "M-2/2015"),
             3: _opinion("M-5/2014 Álit", "M-5/2014"), 4: _opinion("M-5/2014 Álit", "M-5/2014")}
    rows = [right, wrong, year_typo, older]
    assert iu.published_twice(rows, texts) == {2}


def test_opinion_document():
    doc = _doc(_opinion(), _opinion_row("46/2011"), _KVTH)
    assert (doc.case_number, doc.document_date, doc.verdict_type, doc.court) == ("M-46/2011", date(2011, 11, 9), "Álit", "KVÞ.")
    assert doc.body_text.startswith("M-46/2011. Álit 9. nóvember 2011\n")
    assert "gaf kærunefnd lausafjár- og þjónustukaupa svohljóðandi" in doc.body_text
    assert "___" not in doc.body_text and "Anna Önnudóttir" in doc.body_text
    assert doc.summary == ("Vegna galla sem hún segir hafa verið á lampa sem hún keypti af Y, hinn 20. júní 2010. Álitsbeiðandi "
                           "krefst þess að kaupunum verði rift. Álitsorð: Kröfum álitsbeiðanda, X, er hafnað.")
    assert doc.keywords is None and [e["field"] for e in doc.validation_errors] == ["keywords"]


def test_opinion_in_a_reopened_case():
    doc = _doc(_opinion("M-46/2011 Álit 9. nóvember 2011 – Endurupptaka á M-4/2010"), _opinion_row("46/2011"), _KVTH)
    assert doc.keywords == ["Endurupptaka"] and doc.raw_api_data["reopened"] is True


def test_opinion_summary_without_the_usual_opening_or_operative_part():
    text = _opinion(subject="Hinn 3. maí 2011 barst nefndinni erindi X. Deilt er um reikning.").replace("Álitsorð", "Annað")
    assert iu.opinion_summary(iu.ruling_text(text, _KVTH)[0]) == "Hinn 3. maí 2011 barst nefndinni erindi X. Deilt er um reikning."


def test_opinion_summary_is_cut_at_a_sentence():
    text = _opinion(subject="Hinn 3. maí 2011 barst erindi X. " + "Kaupandi segir vöruna ekki standast lýsingu seljanda. " * 30)
    subject = iu.opinion_summary(iu.ruling_text(text, _KVTH)[0]).partition(" Álitsorð:")[0]
    assert len(subject) <= 600 and subject.endswith("lýsingu seljanda.")


def test_opinion_summary_never_carries_an_identity_number():
    text = _opinion(subject="Hinn 3. maí 2011 barst erindi Jónu Jónsdóttur, kt. 010101 -0000, Aðalgötu 1. Deilt er um reikning.")
    assert iu.opinion_summary(iu.ruling_text(text, _KVTH)[0]) == "Álitsorð: Kröfum álitsbeiðanda, X, er hafnað."


def test_a_signature_with_the_chair_on_the_same_line_ends_the_operative_part():
    text = _opinion().replace("Jóna Jónsdóttir\nformaður", "Jóna Jónsdóttir formaður")
    assert iu.opinion_summary(iu.ruling_text(text, _KVTH)[0]).endswith("Kröfum álitsbeiðanda, X, er hafnað.")


@pytest.mark.parametrize("printed", ["lau safjár - og þjónustukaupa", "lausafjár -og þjónustu kaupa", "la usafjár- og\nþjónustukaupa"])
def test_the_committees_own_name_is_made_whole(printed):
    text = iu.ruling_text(_opinion().replace("lausafjár - og\nþjónustukaupa", printed), _KVTH)[0]
    assert "um álit kærunefndar lausafjár- og þjónustukaupa vegna" in " ".join(text.split())


# ── Rulings on student loans ──────────────────────────────────────────────────

_LOANS = "malskotsnefnd_namsmanna"


def _loan_ruling(title="L-07/2011 - Námslengd - beiðni um undanþágu", opened="Ár 2012, miðvikudaginn 18. janúar", more=""):
    return f"""
    {title}
     Úrskurður
     {opened}, kvað málskotsnefnd Lánasjóðs
íslenskra námsmanna upp svohljóðandi úrskurð í málinu nr. L-7/2011.
     Kæruefni
     Með kæru dagsettri 4. nóvember 2011 kærði kærandi ákvörðun
stjórnar. Skuldað er in solidum á
grundvelli skuldabréfs. {more}
     Málsatvik og ágreiningsefni
     Kærandi sótti um lán.
     Sjónarmið kæranda
     Kærandi vísar til veikinda.
     Niðurstaða
     Niðurstaða stjórnar var rétt.
     Úrskurðarorð
     Hinn kærði úrskurður frá 1. október 2011 í máli kæranda er
staðfestur.

"""


def _loan_row(number, day="2012-01-18", ident=1, **more):
    return {"merkimidi_id": ident, "dagsetning": day, "malsnr": [number], "tegund": "úrskurður", "html_slod": "https://example.is/u/1",
            "vefid2": "MálskotsnefndMenntasjóðsNámsmanna-52e63ef2-4824-4969-9012-08da5a89e826", **more}


def test_loan_ruling_document():
    doc = _doc(_loan_ruling(), _loan_row("L-07/2011"), _LOANS)
    assert (doc.case_number, doc.document_date, doc.verdict_type, doc.court) == ("L-7/2011", date(2012, 1, 18), "Úrskurður", "MSKN.")
    assert doc.url == "https://example.is/u/1"
    assert doc.keywords == ["Námslengd"]
    assert doc.summary == ("Námslengd – beiðni um undanþágu. Úrskurðarorð: Hinn kærði úrskurður frá 1. október 2011 í máli kæranda "
                           "er staðfestur.")
    paragraphs = doc.body_text.split("\n\n")
    assert paragraphs[:2] == ["L-07/2011 - Námslengd - beiðni um undanþágu", "## Úrskurður"]
    assert "## Málsatvik og ágreiningsefni" in paragraphs and "## Úrskurðarorð" in paragraphs
    assert "Niðurstaða stjórnar var rétt." in paragraphs                            # a sentence, not a heading
    assert "in solidum á grundvelli skuldabréfs." in doc.body_text                  # words are left alone, lines joined
    assert doc.raw_api_data["mended_words"] == 0 and doc.validation_errors is None


def test_loan_minutes():
    doc = _doc("    M-4/2024 - Niðurfelling ábyrgðar\n      Bókun um frávísun máls.\n     " + "Kærandi sendi kæru til nefndarinnar. " * 12,
               _loan_row("M-4/2024", "2024-03-22", tegund="bókun"), _LOANS)
    assert (doc.verdict_type, doc.keywords, doc.summary) == ("Bókun", ["Niðurfelling ábyrgðar"], "Niðurfelling ábyrgðar.")


@pytest.mark.parametrize("title, keyword, subject", [
    ("L-1/2010 - Umsóknarfrestur og útborgun Beiðni um frest", "Umsóknarfrestur og útborgun", "Umsóknarfrestur og útborgun – beiðni um frest."),
    ("L-1/2010 - undanþágur frá afborgun – synjun", "Undanþágur frá afborgun", "Undanþágur frá afborgun – synjun."),
    ("M-1/2023 - Undanþága frá afborgun námsláns", "Undanþágur frá afborgun", "Undanþága frá afborgun námsláns."),
    ("M-1/2023 - Synjun á framfærsluláni.", None, "Synjun á framfærsluláni."),
    ("M-1/2023 - Tekjutengd afborgun", "Tekjutengd afborgun", "Tekjutengd afborgun."),
    ("M-1/2023 - Málinu vísað frá", None, "Málinu vísað frá."),
])
def test_loan_subject(title, keyword, subject):
    assert iu.loan_subject(title) == (keyword, subject)


def test_loan_date_with_last_years_number_is_moved_when_the_weekday_and_the_text_agree():
    text = _loan_ruling(opened="Ár 2011, miðvikudaginn 18. janúar", more="Umsögn barst 2. desember 2011 og svar 9. desember 2011.")
    assert iu.loan_date(_loan_row("L-07/2011", "2011-01-18"), text) == (date(2012, 1, 18), None)
    doc = _doc(text, _loan_row("L-07/2011", "2011-01-18"), _LOANS)
    assert doc.document_date == date(2012, 1, 18) and doc.raw_api_data["date_printed"] == "2011-01-18" and doc.validation_errors is None


def test_loan_date_stands_when_only_the_weekday_is_wrong():
    assert iu.loan_date(_loan_row("L-07/2011", "2012-01-18"), _loan_ruling(opened="Ár 2012, fimmtudaginn 18. janúar")) == (date(2012, 1, 18), None)


def test_loan_date_stands_when_the_text_names_later_deadlines():
    text = _loan_ruling(more="Frestur er til 1. mars 2012 og 1. september 2012.")
    assert iu.loan_date(_loan_row("L-07/2011"), text) == (date(2012, 1, 18), None)


def test_loan_date_that_cannot_be_right_is_kept_and_reported():
    text = _loan_ruling(opened="Ár 2011, föstudaginn 18. janúar", more="Umsögn barst 2. desember 2011.")
    day, problem = iu.loan_date(_loan_row("L-07/2011", "2011-01-18"), text)
    assert day == date(2011, 1, 18) and "1.10.2011" in problem


def test_a_ruling_listed_twice_is_taken_once():
    rows = [_loan_row("L-08/2018", "2019-09-18", 1), _loan_row("L-8/2018", "2019-09-18", 2), _loan_row("L-8/2019", "2019-09-18", 3),
            _loan_row("L-08/2018", "2020-01-08", 4)]
    assert iu.listed_twice(rows) == {1}


def test_loan_cases_have_no_last_year_and_file_names_are_not_numbers():
    rows = [_loan_row("L-07/2011"), _loan_row("M-6/2025", "2026-10-06")]
    assert iu.wanted(rows, _LOANS) == rows


def test_student_loans_are_one_source_with_two_bodies():
    assert iu.BODIES[_LOANS].numbers == (390346, 390345)
