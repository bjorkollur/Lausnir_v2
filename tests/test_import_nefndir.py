import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from import_nefndir import split_fjarmal, split_vatrygg, vat_keywords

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
