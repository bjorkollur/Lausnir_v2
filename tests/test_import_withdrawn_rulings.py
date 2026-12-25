"""District court rulings that island.is has taken down, read from the text of urlausnir.is. All names are invented."""
import uuid
from datetime import date

import pytest

from scripts.import_withdrawn_rulings import already_here, build_document, latest, read

ROW = {"merkimidi_id": 1, "dagsetning": "2026-04-16", "malsnr": ["S-646/2026"], "tegund": "dómur", "vefid": "ec88ea5a-5c8e-4baa-a93f-26f7939efc85",
       "html_slod": "https://heradsdomstolar.is/domar/domur/?id=EC88EA5A-5c8e-4baa-a93f-26f7939efc85"}
PDF = """
 Héraðsdómur Reykjaness       Dómur   2 4 . apríl 202 6     Mál nr.  S - 646/2026 :     Lögreglustjórinn á Suðurnesjum   ( Anna Prófunardóttir aðstoðarsaksóknari )   g egn   Jón i   Prófunars yni   ( Björn Dæmi lögmaður )     Dómur     1.   Mál þetta var þingfest 31. mars 2026 og dómtekið 10. apríl sl., með 1,33 g af efni ,  höfðað  17.  f ebrúar 202 5 .     2.   Ákærði er sýkn .    3   Sakarkostnaður , 1. 238 . 76 0 krónur, greiðist úr ríkissjóði.    7     Dómso r ð:   Ákærði, Jón Prófunarson,  er sýkn.      Anna Dómari
"""
WEB = """


   D Ó M U R



 Héraðsdóms Reykjavíkur 30. mars 2006 í máli nr.
S-871/2005:



 Ákæruvaldið


 (Anna Prófunardóttir saksóknari)


 gegn


 Jóni Prófunarsyni


 (Björn Dæmi hrl.)


 og Gunnu Prófunardóttur


 (Björn Dæmi hrl.)



 Mál þetta, sem dómtekið var
í dag, er höfðað með ákæru.


 Ákærðu neita sök.


 D ó m s o r ð:


 Ákærðu eru sýkn.
"""


def test_a_text_without_lines_is_read():
    r = read(PDF)
    assert r.day == date(2026, 4, 24)
    assert r.plaintiffs == [{"name": "Lögreglustjórinn á Suðurnesjum (Anna Prófunardóttir aðstoðarsaksóknari)", "lawyer": None}]
    assert r.defendants == [{"name": "Jóni Prófunarsyni (Björn Dæmi lögmaður)", "lawyer": None}]
    assert r.text == ("1. Mál þetta var þingfest 31. mars 2026 og dómtekið 10. apríl sl., með 1,33 g af efni, höfðað 17. febrúar 2025.\n\n"
                      "2. Ákærði er sýkn.\n\n3 Sakarkostnaður, 1.238.760 krónur, greiðist úr ríkissjóði.\n\n"
                      "## Dómsorð:\n\nÁkærði, Jón Prófunarson, er sýkn.\n\nAnna Dómari")


def test_a_web_page_is_read():
    r = read(WEB)
    assert r.day == date(2006, 3, 30)
    assert r.plaintiffs[0]["name"] == "Ákæruvaldið (Anna Prófunardóttir saksóknari)"
    assert r.defendants[0]["name"] == "Jóni Prófunarsyni (Björn Dæmi hrl.) og Gunnu Prófunardóttur (Björn Dæmi hrl.)"
    assert r.text == "Mál þetta, sem dómtekið var í dag, er höfðað með ákæru.\n\nÁkærðu neita sök.\n\n## Dómsorð:\n\nÁkærðu eru sýkn."


def test_the_document_has_the_identifier_of_island_is_and_says_it_was_taken_down():
    doc = build_document(33313, ROW, {"texti_urlausnar": PDF.replace("Ákærði er sýkn .", "Ákærði er sýkn . " + "Þetta er texti dómsins. " * 20)}, source_id=uuid.uuid4())
    assert (doc.external_id, doc.case_number, doc.court) == ("g-ec88ea5a-5c8e-4baa-a93f-26f7939efc85", "S-646/2026", "Hérd. Reykn.")
    assert (doc.document_date, doc.verdict_type, doc.instance_tier, doc.case_type) == (date(2026, 4, 24), "Dómur", 1, "Sakamál")
    assert doc.raw_api_data["origin"] == "urlausnir.is" and doc.raw_api_data["listi"] == ROW
    assert any(e["field"] == "url" and "island.is" in e["message"] for e in doc.validation_errors)


@pytest.mark.parametrize("raw", ["D Ó M U R\n\n(### Dagsetning úrlausnar, t.d. 9. maí 2002)\n\nBara prufa", " \n "])
def test_a_form_the_court_was_trying_out_is_not_a_ruling(raw):
    assert build_document(33306, ROW, {"texti_urlausnar": raw}, source_id=uuid.uuid4()) is None


def test_what_the_court_struck_out_is_shown_as_struck_out():
    # The box is lost in the text of the PDF and leaves two commas; island.is has "af B, […], og C, […], gegn".
    r = read(PDF.replace("Ákærði er sýkn .", "höfðað af B , , og C ,  , gegn D, .   Næsta málsgrein."))
    assert "höfðað af B, […], og C, […], gegn D, […].\n\nNæsta málsgrein." in r.text


def test_page_numbers_go_and_paragraph_numbers_stay():
    page = "Hér er löng setning um málið. " * 60
    r = read(PDF.replace("Ákærði er sýkn .", f"{page}  2   {page} 3.  Ný grein.  {page}   3   {page}"))
    assert " 2 Hér" not in r.text and " 3 Hér" not in r.text and "3. Ný grein." in r.text


def test_a_word_divided_at_the_end_of_a_line_is_whole():
    r = read(PDF.replace("Ákærði er sýkn .", "Krafist er dráttar - vaxta og ávana - og fíkniefna, krafan - sem fyrr - stendur."))
    assert "dráttarvaxta og ávana- og fíkniefna, krafan - sem fyrr - stendur." in r.text


def test_only_the_latest_version_of_a_ruling_is_taken():
    old, new = {**ROW, "merkimidi_id": 2, "dagsetning": "2014-05-23"}, {**ROW, "merkimidi_id": 3, "dagsetning": "2025-10-30"}
    other_day = PDF.replace("2 4 . apríl", "2 5 . apríl")
    assert [r["merkimidi_id"] for r, _ in latest([(old, PDF), (new, PDF), (ROW, other_day)])] == [3, 1]


def test_a_ruling_that_is_here_under_another_identifier_is_recognised():
    r = read(PDF.replace("Ákærði er sýkn .", " ".join(f"Atvik númer {i} er rakið hér." for i in range(60))))
    assert already_here(r, [(date(2026, 4, 24), "allt annar texti")])                       # the same case, the same day
    assert already_here(r, [(date(2026, 12, 24), r.text.replace("Jón Prófunarson", "X"))])     # published again without the name
    assert not already_here(r, [(date(2025, 4, 24), "Mál þetta, sem fyrst var dæmt ári áður og síðan vísað heim, " * 9)])


def test_the_day_is_that_of_the_heading_and_not_of_the_hearing():
    old = " Ár 2014, föstudaginn 23 maí, er á dómþingi Héraðsdóms Reykjaness kveðinn upp í máli nr. S-69/2014:   Ákæruvaldið   gegn   Jóni Prófunarsyni    Mál þetta, sem dómtekið var 20. janúar 2014, er höfðað."
    assert read(old).day == date(2014, 5, 23)
    assert read(old.replace("Ár 2014, föstudaginn 23 maí, er", "Er")).day is None


def test_a_case_judged_again_with_nearly_the_same_words_is_another_ruling():
    body = " ".join(f"Atvik númer {i} er rakið hér." for i in range(90))
    again = read(PDF.replace("2 4 . apríl 202 6", "5. janúar 202 6").replace("Ákærði er sýkn .", body))
    first = read(PDF.replace("10. apríl sl.", "30. júní 2025").replace("Ákærði er sýkn .", body))
    assert not already_here(again, [(date(2025, 7, 4), first.text)])


@pytest.mark.parametrize("heading", ["D ó m s o r ð", "DÓMSORÐ", "Dómsorð"])
def test_the_operative_part_is_found_without_a_colon(heading):
    assert "\n\n## Dómsorð:\n\nÁkærðu eru sýkn." in read(WEB.replace("D ó m s o r ð:", heading)).text
    assert "\n\n## Dómsorð:\n\nÁkærði, Jón" in read(PDF.replace("Dómso r ð:", "DÓMSORÐ")).text


def test_a_heading_that_names_the_court_again_is_no_part_of_the_text():
    r = read(PDF.replace("lögmaður )     Dómur ", "lögmaður )  ________  Anna Dómari  2  Dómur  Héraðsdóms Reykjaness 24. apríl 2026 "))
    assert r.text.startswith("1. Mál þetta") and r.defendants[0]["name"] == "Jóni Prófunarsyni (Björn Dæmi lögmaður)"


def test_a_mention_of_the_operative_part_is_not_a_heading():
    assert "eins og dómsorð héraðsdóms Reykjavíkur ber með sér." in read(PDF.replace("Ákærði er sýkn .", "Þetta er eins og dómsorð héraðsdóms Reykjavíkur ber með sér.")).text
