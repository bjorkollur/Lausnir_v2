"""The source "Stjtíð. A": acts as they were first printed. They are not the law in force, so an ordinary search
leaves them out; they show when asked for: by the box for repealed texts, by choosing the source, or by their number."""
from datetime import date

import fitz
import pytest

from engine.config.source_groups import scope_includes, validate_catalog
from engine.config.sources import get_config
from engine.database.models import Document
from engine.processors.renderer import to_markdown, to_urlausn
from engine.processors.validator import validate
from engine.search.queries import NOT_ORIGINAL_SQL

CONFIG = get_config("stjornartidindi_a")


def act(**kw) -> Document:
    provisions = [{"num": 1, "sub": [{"num": 1, "text": "Ákvæði laga þessara gilda um umferð á vegum."}], "text": "Ákvæði laga þessara gilda um umferð á vegum."}]
    return Document(**({"case_number": "50/1987", "document_date": date(1987, 3, 30), "court": "Stjtíð. A", "verdict_type": "Lög", "instance_tier": 0,
                        "summary": "Umferðarlög", "body_text": "1. gr. 1. mgr.\nÁkvæði laga þessara gilda um umferð á vegum." + " Texti." * 40, "provisions": provisions,
                        "text_status": "original"} | kw))


def test_the_source_has_one_place_in_the_scope_tree():
    validate_catalog()


def test_an_act_is_cited_by_the_gazette_and_its_number():
    assert to_urlausn(act(), CONFIG) == "Stjtíð. A 50/1987 30. mars 1987 – Lög"


def test_an_act_is_headed_by_what_it_is_and_reads_article_by_article():
    text = to_markdown(act(), CONFIG)
    assert text.startswith("# Lög nr. 50/1987\n") and "### 1. gr.\n" in text and "1. mgr." not in text and "Umferðarlög" in text


def test_missing_keywords_are_no_flaw_in_an_act():
    assert validate(act(), CONFIG) == []


@pytest.mark.parametrize("scope, asked", [
    (None, False), ([], False), (["all"], False), (["lagasafn"], False), (["domstolar", "reglugerdir"], False),
    (["stjornartidindi_a"], True), (["domstolar", "stjornartidindi_a_log"], True), (["ekki til"], False),
])
def test_choosing_the_source_is_asking_for_it(scope, asked):
    assert scope_includes(scope, "stjornartidindi_a") is asked


def test_rulings_and_repealed_regulations_do_not_count_as_originals():
    # in_force is NULL for every ruling; NULL must not make the condition NULL
    assert "IS DISTINCT FROM 'original'" in NOT_ORIGINAL_SQL and "in_force IS NOT NULL" in NOT_ORIGINAL_SQL


# ── what the importer reads ──────────────────────────────────────────────────

def test_a_volume_read_again_counts_before_its_text_layer(tmp_path, monkeypatch):
    import fitz
    from scripts import read_stjornartidindi as rd

    monkeypatch.setattr(rd, "data_dir", lambda: tmp_path)
    volume = tmp_path / "Stjórnartíðindi 1931.pdf"
    with fitz.open() as pdf:
        pdf.new_page().insert_text((50, 50), "Lag")
        pdf.save(volume)
    assert [w[4] for w in rd.page_words(volume)[0]] == ["Lag"]
    rd.save(volume, [[(50.0, 40.0, 70.123, 50.0, "Lög")]])
    assert rd.page_words(volume) == [[(50.0, 40.0, 70.12, 50.0, "Lög")]]


@pytest.mark.parametrize("said, years", [("1987", {1987}), ("1930-1932", {1930, 1931, 1932}), ("1905,1919,1930-1931", {1905, 1919, 1930, 1931})])
def test_years_can_be_listed(said, years):
    from scripts.import_stjornartidindi import years_of

    assert years_of(said) == years


def test_of_the_years_before_1930_only_the_acts_still_cited_go_in():
    from engine.processors import stjornartidindi as st
    from scripts.import_stjornartidindi import why_not

    def read(nr):
        entry = st.Entry(nr, 1, 1, "Lög um próf", 10, 10)
        return st.Act(entry, [st.Line(10, 60, 100, 450, 9, "LÖG")]), st.Reading("Lög um próf", "Lög", date(1905, 10, 20), [], "Texti laganna er hér og nær yfir meira en eina línu.")

    assert why_not(*read(14), 1905) is None and why_not(*read(15), 1905) == "before 1930"
    assert why_not(*read(15), 1930) is None


# ── corrections by hand ──────────────────────────────────────────────────────

def _act(nr=59, title="Lög um br"):
    from engine.processors import stjornartidindi as st

    return st.Act(st.Entry(nr, 20, 6, title, 158, 158), [st.Line(158, 60, 100, 450, 9, "LÖG")]), \
        st.Reading(title, "Lög", date(1932, 6, 25), [], "Texti laganna er hér og nær yfir meira en eina línu.")


def test_what_was_checked_against_the_page_counts_before_what_was_read():
    """59/1932: 23 June in the margin and in every citation; the signature was read 25 June and the title was cut off."""
    from scripts.import_stjornartidindi import build_document, corrected

    act, read = _act()
    better = corrected(read, {"date": "1932-06-23", "title": "Lög um breyting á lögum nr. 81, 28. nóv. 1919, um sjúkrasamlög", "at": [158, 90]})
    assert (better.date, better.title, better.kind) == (date(1932, 6, 23), "Lög um breyting á lögum nr. 81, 28. nóv. 1919, um sjúkrasamlög", "Breytingalög")
    assert corrected(read, None) is read
    doc = build_document(act, better, 1932, {158: ("b.pdf", 3)}, source_id=None, was=read)
    assert doc.raw_api_data["as_read"] == {"date": "1932-06-25", "title": "Lög um br"}
    assert "as_read" not in build_document(act, read, 1932, {158: ("b.pdf", 3)}, source_id=None, was=read).raw_api_data


def test_every_correction_names_an_act_and_says_something_usable():
    from scripts.import_stjornartidindi import CORRECTIONS

    assert CORRECTIONS
    for name, c in CORRECTIONS.items():
        nr, year = map(int, name.split("/"))
        assert nr > 0 and 1905 <= year <= 2000 and c and set(c) <= {"at", "date", "title", "no_such_act"}, name
        if "date" in c:
            assert abs(date.fromisoformat(c["date"]).year - year) <= 1, name
        if "at" in c:
            page, height = c["at"]
            assert page > 0 and height >= 0, name


def test_headings_only_the_text_layer_has_are_kept_when_a_volume_is_read_again(tmp_path, monkeypatch):
    import fitz
    from scripts import read_stjornartidindi as rd

    monkeypatch.setattr(rd, "data_dir", lambda: tmp_path)
    volume = tmp_path / "Stjórnartíðindi 1931.pdf"
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((250, 130), "4. gr.")
        page.insert_text((60, 160), "Lag stendur her i textalagi skannans")
        pdf.save(volume)
    read = [(60.0 + 40 * i, 150.0, 95.0 + 40 * i, 161.0, w) for i, w in enumerate("Lög standa hér í lestri Tesseract".split())]
    rd.save(volume, rd.merged(volume, [read]))
    assert [w[4] for w in sorted(rd.page_words(volume)[0], key=lambda w: (w[1] > 140, w[0]))] == ["4.", "gr.", *"Lög standa hér í lestri Tesseract".split()]


def test_only_the_pages_the_scanner_read_badly_are_taken_from_tesseract(tmp_path, monkeypatch):
    """1984–1988: the text layer has holes on some pages and is good on the others, where Tesseract drops headings."""
    import fitz
    from scripts import read_stjornartidindi as rd

    monkeypatch.setattr(rd, "data_dir", lambda: tmp_path)
    good, holes, full = "REGLUGERÐ um skoðun skipa sem gildir þegar", "dgr skpa öru", "Reglugerð þessi er sett samkvæmt heimild í lögum"
    volume = tmp_path / "Stjórnartíðindi 1984.pdf"
    with fitz.open() as pdf:
        for text in (good, holes):
            pdf.new_page().insert_text((60, 160), text)
        pdf.save(volume)
    read = [[(60.0 + 40 * i, 150.0, 95.0 + 40 * i, 161.0, w) for i, w in enumerate(t.split())] for t in (good.partition(" ")[2], full)]
    rd.save(volume, read)
    rd.keep_better(volume)
    assert [" ".join(w[4] for w in page) for page in rd.page_words(volume)] == [good, full]


def test_a_number_the_index_made_up_can_be_struck_out(monkeypatch, tmp_path):
    """1937 ended at no. 77; the index of the volume was read "71" twice and the second became 78."""
    from engine.processors import stjornartidindi as st
    from scripts import import_stjornartidindi as im

    monkeypatch.setattr(im, "CORRECTIONS", {"78/1937": {"no_such_act": True}, "78/1936": {"date": "1936-06-23"}})
    entries = {nr: st.Entry(nr, 31, 12, f"Lög um próf {nr}", 171, 172) for nr in (71, 78)}
    assert list(im.without_false(entries, 1937)) == [71] and list(im.without_false(entries, 1936)) == [71, 78]


# ── acts from the website (from 2001) ────────────────────────────────────────

def test_an_act_from_the_website_goes_in_like_one_from_the_volumes(tmp_path):
    import json
    import uuid

    from scripts import import_stjornartidindi_web as iw

    html = ("<p>FORSETI ÍSLANDS<br />gjörir kunnugt: Alþingi hefur fallist á lög þessi og ég staðfest þau með samþykki mínu:</p><p>1. gr.<br />Próf skulu haldin á hverju vori í öllum skólum landsins.</p>"
            "<p>Gjört á Bessastöðum, 12. mars 2015.</p><p>Ólafur Ragnar Grímsson.</p>")
    advert = {"id": "x", "title": "LÖG um próf.", "signatureDate": "2015-03-12T00:00:00.000Z", "publicationNumber": {"number": 7, "year": 2015, "full": "7/2015"},
              "document": {"html": html, "pdfUrl": "https://adverts.stjornartidindi.is/A_nr_7_2015.pdf"}}
    path = tmp_path / "a-2015-007.json"
    path.write_text(json.dumps({"advert": advert}))
    advert, reading, text_from = iw.read_act(path)
    assert iw.why_not(advert, reading) is None and text_from == "vefur"
    doc = iw.build_document(advert, reading, text_from, source_id=uuid.uuid4())
    assert (doc.external_id, doc.case_number, doc.document_date, doc.verdict_type, doc.text_status) == ("a-2015-007", "7/2015", date(2015, 3, 12), "Lög", "original")
    assert doc.url.endswith("A_nr_7_2015.pdf") and doc.raw_api_data["advert"] == advert and doc.in_force is None
    assert iw._same(doc, iw.build_document(advert, reading, text_from, source_id=uuid.uuid4()))

    # the gazette's own heading settles it when the text and the website do not agree on the day
    path.write_text(json.dumps({"advert": {**advert, "signatureDate": "2015-03-20T00:00:00.000Z"}}))
    with fitz.open() as pdf:
        pdf.new_page().insert_text((100, 100), "Nr. 7 20. mars 2015", fontname="tiro")
        pdf.save(path.with_suffix(".pdf"))
    assert iw.read_act(path)[1].date == date(2015, 3, 20)
    path.with_suffix(".pdf").unlink()

    path.write_text(json.dumps({"advert": {**advert, "document": {"html": "", "pdfUrl": None}}}))
    assert iw.why_not(*iw.read_act(path)[:2]) == "no text, or the PDF of another act"
