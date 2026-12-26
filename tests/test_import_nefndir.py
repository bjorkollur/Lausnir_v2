import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from import_nefndir import split_fjarmal, split_vatrygg, vat_conclusion, vat_keywords

_FILLER = "Málsatvik. " + "M varð fyrir tjóni og krefst bóta. " * 20

_VAT_NEW = f"""Mál nr. 1/2025
Nafn málskotsaðila (M)
Nafn varnaraðila (V)
Heiti vátryggingar: Slysatrygging sjómanna.
Heiti vátryggingartaka: X
Slysahugtak vátryggingaréttar. Skyndilegur utanaðkomandi atburður.
Gögn.
1. Málskot móttekið 6. janúar 2025.
{_FILLER}
Niðurstaða.
M á ekki rétt á bótum úr slysatryggingu sjómanna hjá V.
Reykjavík, 11. mars 2025.
rafræn undirskrift
ÚRSKURÐARNEFND Í VÁTRYGGINGAMÁLUM
4
Mál nr. 2/2025
Nafn málskotsaðila (M)
Nafn varnaraðila (V)
Vinnuveitandi: A
Skaðabótaábyrgð. Vinnuslys.
Gögn.
{_FILLER}
Niðurstaða.
M á rétt á bótum.
Reykjavik 25 júní 2025
"""

_VAT_2017 = f"""Mál nr. 2/2017
M
og
vátryggingafélagið V v/ ábyrgðartryggingar vinnuveitanda.
Ágreiningur um bótaskyldu er píanóleikari féll fram af sviði.
Gögn.
{_FILLER}
Niðurstaða.
M á ekki rétt á bótum.
Reykjavík 21.2 2017.
"""

_FJA = f"""ÚRSKURÐARNEFND UM VIÐSKIPTI VIÐ FJÁRMÁLAFYRIRTÆKI
Ár 2026, fimmtudaginn 5. mars, er fundur haldinn í úrskurðarnefnd um viðskipti við
fjármálafyrirtæki.
Fyrir er tekið mál nr. 1/2025:
M
gegn
F
og kveðinn upp svohljóðandi
úrskurður:
{_FILLER}
Ú r s k u r ð a r o r ð:
Kröfu sóknaraðila, M, á hendur varnaraðila, F, er hafnað.
Reykjavík, 5. mars 2026.
Ár 2021, 28. október, er fundur haldinn í úrskurðarnefnd um viðskipti við
Fyrir er tekin endurupptaka máls nr. 5/2021:
{_FILLER}
Úrskurðarorð:
Endurupptöku er hafnað.
"""


def test_vatrygg_split_new_format():
    rs = split_vatrygg(_VAT_NEW, 2025)
    assert [r.case_number for r in rs] == ["1/2025", "2/2025"]
    assert [r.external_id for r in rs] == ["2025:1/2025", "2025:2/2025"]
    first, second = rs
    assert first.document_date == date(2025, 3, 11)
    assert first.keywords == ["Slysatrygging sjómanna", "Slysahugtak vátryggingaréttar",
                              "Skyndilegur utanaðkomandi atburður"]
    assert first.raw == {"insurance": "Slysatrygging sjómanna"}
    assert first.summary == "M á ekki rétt á bótum úr slysatryggingu sjómanna hjá V."
    assert "ÚRSKURÐARNEFND Í VÁTRYGGINGAMÁLUM" not in first.text
    assert not first.text.rstrip().endswith("4")
    assert second.keywords == ["Skaðabótaábyrgð", "Vinnuslys"]     # 'Vinnuveitandi: A' dropped
    assert second.document_date == date(2025, 6, 25)                # 'Reykjavik 25 júní'


def test_vatrygg_split_2017_format_and_numeric_date():
    (r,) = split_vatrygg(_VAT_2017, 2017)
    assert r.document_date == date(2017, 2, 21)
    assert r.keywords == []
    assert r.summary == "Ágreiningur um bótaskyldu er píanóleikari féll fram af sviði."


def test_repeated_heading_gets_distinct_external_id():
    rs = split_vatrygg(_VAT_2017 + _VAT_2017, 2017)
    assert [r.external_id for r in rs] == ["2017:2/2017", "2017:2/2017#2"]


def test_fjarmal_split_meeting_date_operative_part_and_reopening():
    rs = split_fjarmal(_FJA, 2025)
    assert [r.case_number for r in rs] == ["1/2025", "5/2021"]
    assert rs[0].document_date == date(2026, 3, 5)
    assert rs[0].summary == "Kröfu sóknaraðila, M, á hendur varnaraðila, F, er hafnað."
    assert rs[1].document_date == date(2021, 10, 28)                 # no weekday in heading
    assert rs[1].raw == {"reopened": True}
    assert rs[1].summary == "Endurupptöku er hafnað."


def test_keyword_block_without_keywords():
    assert vat_keywords("Mál nr. 3/2024\nNafn málskotsaðila (M)\nNafn varnaraðila (V)\n") == ([], None, None)


def test_gogn_on_the_keyword_line():
    text = ("Mál nr. 1/2026\nNafn málskotsaðila (M)\nNafn varnaraðila (V)\n"
            "Heiti vátryggingar: Ábyrgðartrygging atvinnureksturs.\nNafn vátryggingartaka (X)\n"
            "Skaðabótaábyrgð. Sönnun. Gögn.\n1. Málskot móttekið 5. janúar 2026.\n" + _FILLER
            + "\nNiðurstaða.\nM á ekki rétt.\nReykjavík, 26. maí 2026.\n")
    (r,) = split_vatrygg(text, 2026)
    assert r.keywords == ["Ábyrgðartrygging atvinnureksturs", "Skaðabótaábyrgð", "Sönnun"]


# ── Headings the committees wrote differently (16 rulings were swallowed by the one before, found 25.12.2026) ──

def _vat(heading: str) -> str:
    return f"{heading}\nM og\nV v/ ökutækjatryggingar.\nGögn.\n{_FILLER}\nNiðurstaða.\nM á rétt á bótum.\nReykjavík 8. september 2020.\n"


@pytest.mark.parametrize("heading, number, note", [
    ("Mál nr. 200//2020", "200/2020", None),
    ("Mál nr. 200/2020 - ENDANLEGUR ÚRSKURÐUR", "200/2020", "ENDANLEGUR ÚRSKURÐUR"),
    ("Mál nr. 200/2020 – leiðrétt orðalag í niðurstöðu", "200/2020", "leiðrétt orðalag í niðurstöðu"),
])
def test_vatrygg_heading_variants_start_a_ruling(heading, number, note):
    rulings = split_vatrygg(_vat("Mál nr. 199/2020") + _vat(heading) + _vat("Mál nr. 201/2020"), 2020)
    assert [r.case_number for r in rulings] == ["199/2020", number, "201/2020"]
    assert rulings[1].external_id == f"2020:{number}"
    assert rulings[1].raw.get("heading_note") == note


def test_vatrygg_missing_number_is_read_from_its_place_in_the_row():
    rulings = split_vatrygg(_vat("Mál nr. 269/2018") + _vat("Mál nr. /2018") + _vat("Mál nr. 271/2018"), 2018)
    assert [r.case_number for r in rulings] == ["269/2018", "270/2018", "271/2018"]
    assert rulings[1].raw["number_inferred"] is True and "number_inferred" not in rulings[0].raw


def test_vatrygg_missing_number_is_not_guessed_when_the_next_one_is_taken():
    rulings = split_vatrygg(_vat("Mál nr. 269/2018") + _vat("Mál nr. /2018") + _vat("Mál nr. 270/2018"), 2018)
    assert [r.case_number for r in rulings] == ["269/2018", "270/2018"]


def test_vatrygg_a_case_mentioned_in_the_text_is_not_a_heading():
    text = _vat("Mál nr. 193/2012").replace("Niðurstaða.", "Mál nr. 193 og 194/2012 eru vegna sama tjónsatviks.\nNiðurstaða.")
    assert len(split_vatrygg(text, 2012)) == 1


@pytest.mark.parametrize("opening, day", [
    ("Ár 2024, þriðjudaginn 16. júlí 2024, er fundur haldinn í", date(2024, 7, 16)),
    ("Ár 2020, föstudaginn, 22. maí, er rafrænn fundur haldinn í", date(2020, 5, 22)),
    ("Ár 2026, fimmtudaginn 4. júní. 2026, er fundur haldinn í", date(2026, 6, 4)),
    ("Ár 2018, dags. 14. desember 2018, er fundur haldinn í", date(2018, 12, 14)),
    ("Árið 2026, fimmtudaginn daginn 29. janúar 2026 er fundur haldinn í", date(2026, 1, 29)),
    ("Ár 2018, 11. janúar 2019, er fundur haldinn í", date(2019, 1, 11)),
    ("Ár 2020, 22, maí, er fundur haldinn rafrænt í", date(2020, 5, 22)),
    ("Ár 2011, föstudaginn 25. maí , er fundur haldinn í", date(2011, 5, 25)),
])
def test_fjarmal_opening_variants_start_a_ruling(opening, day):
    year = day.year - 1
    one = _FJA[:_FJA.index("Ár 2021, 28. október")]
    first = one.replace("nr. 1/2025", f"nr. 1/{year}").replace("Ár 2026", f"Ár {year}")
    second = one.replace("nr. 1/2025", f"nr. 2/{year}").replace("Ár 2026, fimmtudaginn 5. mars, er fundur haldinn í", opening)
    assert opening in second
    rulings = split_fjarmal(first + second, year)
    assert [r.case_number for r in rulings] == [f"1/{year}", f"2/{year}"]
    assert rulings[1].document_date == day


def test_a_full_stop_after_reykjavik_still_ends_the_ruling():
    (r,) = split_vatrygg(_VAT_2017.replace("Reykjavík 21.2 2017.", "Reykjavík. 21.2.2017.\nJóna Jónsdóttir hdl."), 2017)
    assert r.document_date == date(2017, 2, 21)
    assert vat_conclusion(r.text) == "M á ekki rétt á bótum."
