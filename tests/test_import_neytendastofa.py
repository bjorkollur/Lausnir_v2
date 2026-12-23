import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from engine.config.sources import get_config
from import_neytendastofa import (
    _parse_rows,
    appealed_decision,
    appellants,
    build_document,
    clean_text,
    external_id,
    find_date,
    is_samkeppnisrad,
    normalise_case_number,
)

_YEAR_PAGE = "https://neytendastofa.is/akvardanir/akvardanir-2026/"
_BODY_FILLER = "Málavextir. " * 30


def _row(nr="23/2026", title="Sala Kids Coolshop á leikfangaspilakassa", page=_YEAR_PAGE,
         pdf="https://neytendastofa.is/library/Files/Neytendarettarsvid/akvardanir/%c3%81kv2026_23.pdf"):
    return {"nr": nr, "title": title, "pdf_url": pdf, "page": page}


def test_listing_rows_skip_header_and_resolve_links():
    html = """<table><tr><td>Nr.</td><td>Heiti</td></tr>
    <tr><td>23/2026</td><td>Sala Kids Coolshop</td><td><a href="/library/Files/x/a.pdf">Nánar</a></td></tr>
    </table>"""
    rows = _parse_rows(html, _YEAR_PAGE)
    assert rows == [{"nr": "23/2026", "title": "Sala Kids Coolshop",
                     "pdf_url": "https://neytendastofa.is/library/Files/x/a.pdf", "page": _YEAR_PAGE}]


def test_external_id_is_decoded_pdf_path():
    assert external_id(_row()) == "Neytendarettarsvid/akvardanir/Ákv2026_23.pdf"


def test_case_number_drops_leading_zeros_only():
    assert normalise_case_number("05/2025") == "5/2025"
    assert normalise_case_number("20/2012 og 22/2012") == "20/2012 og 22/2012"
    assert normalise_case_number("12A/2009") == "12A/2009"
    assert normalise_case_number("10/2011") == "10/2011"


def test_date_from_neytendastofa_signature_not_from_body():
    text = ("Ákvörðun nr. 23/2026\n1. Mál þetta hófst með bréfi, dags. 19. nóvember 2026, …\n"
            + _BODY_FILLER + "Neytendastofa, 16. desember 2026\nÞórunn Anna Árnadóttir")
    assert find_date(text, "neytendastofa", 2026) == date(2026, 12, 16)


def test_date_from_samkeppnisrad_meeting_header():
    text = "Mánudagurinn 26. október 1998 kl. 10:00\n116. fundur samkeppnisráðs\n" + _BODY_FILLER
    assert find_date(text, "neytendastofa", 1998) == date(1998, 10, 26)


def test_appeal_date_is_the_hearing_date():
    text = ("ÚRSKURÐUR\nMÁL NR. 5/2025\n1. Þann 1. mars 2026 er tekið fyrir mál … frá 8. júlí 2025 …\n"
            "2. Með kæru, dags. 31. júlí 2025, …")
    assert find_date(text, "afryjunarnefnd_neytendamala", 2025) == date(2026, 3, 1)


def test_implausible_year_is_skipped():
    # A date citing an old law must not become the decision date.
    text = "lög nr. 57/2005 frá 1. júní 2005\n" + _BODY_FILLER + "Neytendastofa, 3. maí 2020"
    assert find_date(text, "neytendastofa", 2020) == date(2020, 5, 3)


def test_samkeppnisrad_detection():
    page_05 = "https://neytendastofa.is/akvardanir/akvardanir-2005/akvardanir-2005---"
    assert is_samkeppnisrad(_row(page=page_05 + "samkeppnisrad/"), "", date(2005, 6, 22))
    assert not is_samkeppnisrad(_row(page=page_05 + "neytendastofa/"), "", date(2005, 11, 8))
    assert is_samkeppnisrad(_row(), "Mánudagur\n243. fundur samkeppnisráðs", None)
    assert is_samkeppnisrad(_row(), "Ákvörðun nr. 3/1999", date(1999, 3, 1))
    assert not is_samkeppnisrad(_row(), "Ákvörðun nr. 68/2011", date(2011, 11, 18))


def test_appellant_and_appealed_decision_from_title():
    t = "Kæra Isavia ohf. á ákvörðun Neytendastofu 8. júlí 2025 í máli nr. 25/2025."
    assert appellants(t) == ["Isavia ohf."]
    assert appealed_decision(t, "") == "25/2025"
    assert appellants("Kæra Sýnar hf. á ákvörðun Neytendastofu frá 15. maí 2023 í máli nr. 17/2023") == ["Sýnar hf."]
    assert appellants("Kæra Skakkaturns ehf. á ákvörðun Neytendastofu nr. 66/2011") == ["Skakkaturns ehf."]
    assert appellants("Kærur Kredia ehf. og Smálána ehf. á ákvörðunum Neytendastofu nr. 16/2016") == ["Kredia ehf.", "Smálána ehf."]
    assert appellants("Kæra Eðalvara ehf. vegna bréfs Neytendastofu, dags. 12. apríl 2012") == ["Eðalvara ehf."]
    assert appellants("Kæra Góu-Lindu sælgætisgerðar ehf. 6. júlí 2007 nr. 14/2007") == ["Góu-Lindu sælgætisgerðar ehf."]
    assert appellants("Kæra Toyota á Íslandi hf. á ákvörðun Neytendastofu nr. 9/2018") == ["Toyota á Íslandi hf."]
    assert appellants("Kæra á ákvörðun Neytendastofu 29. janúar 2015.") == []
    assert appealed_decision("Kæra Skakkaturns ehf. á ákvörðun Neytendastofu nr. 66/2011", "") == "66/2011"
    assert appellants("Úrskurður um eitthvað annað") == []


def test_build_appeal_document_parties_and_raw():
    cfg = get_config("afryjunarnefnd_neytendamala")
    row = _row(nr="05/2025",
               title="Kæra Isavia ohf. á ákvörðun Neytendastofu 8. júlí 2025 í máli nr. 25/2025.",
               page="https://neytendastofa.is/akvardanir/urskurdir-afryjunarnefndar-neyte/",
               pdf="https://neytendastofa.is/library/Files/Neytendarettarsvid/urskurdir/%c3%9arskur%c3%b0ur2025-05.pdf")
    text = "ÚRSKURÐUR\nMÁL NR. 5/2025\nÞann 1. mars 2026 er tekið fyrir mál\n" + _BODY_FILLER
    doc = build_document(row, text, uuid.uuid4(), cfg)
    assert doc.case_number == "5/2025"
    assert doc.court == "ÁNM."
    assert doc.document_date == date(2026, 3, 1)
    assert doc.plaintiffs == [{"name": "Isavia ohf."}]
    assert doc.defendants == [{"name": "Neytendastofa"}]
    assert doc.raw_api_data["appealed_decision"] == "25/2025"
    assert doc.verdict_type == "Úrskurður"


def test_build_samkeppnisrad_decision_gets_samkr_court():
    cfg = get_config("neytendastofa")
    row = _row(nr="38/1998", title="Staðfesting á bráðabirgðaákvörðun",
               page="https://neytendastofa.is/akvardanir/akvardanir-1998/")
    text = "Mánudagurinn 26. október 1998 kl. 10:00\n116. fundur samkeppnisráðs\n" + _BODY_FILLER
    doc = build_document(row, text, uuid.uuid4(), cfg)
    assert doc.court == "Samkr."
    assert doc.raw_api_data["issuer"] == "samkeppnisráð"
    assert doc.plaintiffs is None
    assert doc.summary == "Staðfesting á bráðabirgðaákvörðun"
    # 'Samkr.' is an accepted alias of the source abbreviation (court_aliases)
    assert not [e for e in (doc.validation_errors or []) if e["field"] == "court"]


def test_appealed_decision_ignores_statute_numbers():
    title = "Kæra Snjalltækja ehf. á ákvörðun Neytendastofu frá 18. júní 2025"
    text = ("kært þá ákvörðun Neytendastofu að fyrirtækið hafi brotið gegn 1. mgr. 8. gr. "
            "laga nr. 57/2005 um eftirlit með viðskiptaháttum")
    assert appealed_decision(title, text) is None
    text2 = "Kæra á ákvörðun Neytendastofu frá 18. júní 2025 í máli nr. 21/2025."
    assert appealed_decision(title, text2) == "21/2025"


def test_signature_with_dot_after_month_and_image_tags():
    text = "Ákvörðun nr. 15/2020\n" + _BODY_FILLER + "Neytendastofa, 29. apríl. 2020\n<!-- image -->\nFylgiskjal"
    assert find_date(text, "neytendastofa", 2020) == date(2020, 4, 29)
    assert clean_text("a\n<!-- image -->\n b <!-- image -->") == "a\n b"
