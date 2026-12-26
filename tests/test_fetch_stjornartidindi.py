"""Which acts of the gazette's website (from 2001) are fetched."""
import json

from scripts.fetch_stjornartidindi import external_id, missing, pdf_url


def advert(nr, title, year=2015):
    return {"id": f"uuid-{nr}", "title": title, "publicationNumber": {"number": nr, "year": year, "full": f"{nr}/{year}"}}


def test_an_act_from_the_website_is_named_like_one_from_the_volumes():
    assert external_id(advert(7, "LÖG um próf.")) == "a-2015-007"


def test_budgets_notices_of_absence_and_acts_on_disk_are_not_fetched(tmp_path):
    (tmp_path / "a-2015-002.json").write_text("{}")
    listed = [advert(1, "FJÁRLÖG fyrir árið 2016."), advert(2, "LÖG um próf."), advert(3, "LÖG um breytingu á lögum um próf."), advert(4, "AUGLÝSING um frestun á fundum Alþingis.")]
    assert [(a["id"], p.name) for a, p in missing(listed, tmp_path, ".json")] == [("uuid-3", "a-2015-003.json")]


def test_an_act_without_a_number_is_passed_over(tmp_path):
    assert list(missing([{"id": "x", "title": "LÖG um próf.", "publicationNumber": None}], tmp_path, ".json")) == []


def test_the_pdf_is_fetched_from_the_address_the_act_itself_gives(tmp_path):
    """151/2003 came out in January 2004 and its PDF is named after that year; 45/2015 is under the name of another number."""
    (tmp_path / "a-2003-151.json").write_text(json.dumps({"advert": {"document": {"pdfUrl": "https://adverts.stjornartidindi.is/A_nr_151_2004.pdf"}}}))
    (tmp_path / "a-2015-007.json").write_text(json.dumps({"advert": {"document": {"pdfUrl": "https://annar.vefur.is/a.pdf"}}}))
    assert pdf_url(tmp_path / "a-2003-151.pdf") == "https://adverts.stjornartidindi.is/A_nr_151_2004.pdf"
    assert pdf_url(tmp_path / "a-2015-007.pdf") is None         # not the gazette's own host
    assert pdf_url(tmp_path / "a-2015-008.pdf") is None         # its text has not been fetched


def test_the_weekly_update_reads_this_year_and_the_last():
    """An act signed at the end of December comes out in January."""
    from datetime import date

    from scripts.sync_stjornartidindi import steps
    from scripts.update_all import _DEDICATED_SCRIPTS

    assert _DEDICATED_SCRIPTS["stjornartidindi_a"] == "sync_stjornartidindi.py"
    assert steps(date(2027, 1, 3)) == [["fetch_stjornartidindi.py", "text"], ["fetch_stjornartidindi.py", "pdf"], ["import_stjornartidindi_web.py", "--years", "2026-2027"],
                                       ["backfill_cited_provisions.py", "--source", "stjornartidindi_a"]]
