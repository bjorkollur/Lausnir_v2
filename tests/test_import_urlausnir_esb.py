"""EU court rulings from urlausnir.is as documents. All cases are invented."""
import uuid
from datetime import date

from sqlalchemy.dialects import postgresql

from engine.config.sources import get_config
from engine.processors.renderer import to_urlausn
from scripts import import_urlausnir as iu
from tests.test_cjeu import _NEW, _OLD, _PUBLISHED_AS_SUMMARY, _WITH_SUMMARY

_SOURCE = "esb_domstollinn"


def _row(number, day, ecli="ECLI:EU:C:2016:912", **more):
    return {"merkimidi_id": 7, "malsnr": [number], "dagsetning": day, "tegund": "úrskurður", "tungumal": "enska", "vefid": ecli,
            "html_slod": "https://curia.example/7", **more}


def _doc(text, row):
    return iu.build_document(row, {"texti_urlausnar": text, "texti_urlausnar_md5": "abc"}, [row],
                             source_id=uuid.uuid4(), config=get_config(_SOURCE))


def test_a_judgment_becomes_an_english_document_cited_like_the_efta_court():
    doc = _doc(_NEW, _row("C-912/15 P", "2016-11-08"))
    assert to_urlausn(doc, get_config(_SOURCE)) == "ESBd. C-912/15 P og C-913/15 P 8. nóvember 2016 – Dómur"
    assert (doc.external_id, doc.url, doc.lang, doc.court) == ("urlausnir-7", "https://curia.example/7", "en", "ESBd.")
    assert doc.plaintiffs == [{"name": "Alfa GmbH"}] and doc.defendants == [{"name": "Office for Lemons (OFL)"}, {"name": "Beta Inc."}]
    assert doc.keywords == ["Appeal", "EU trade mark", "Article 60"]
    assert doc.summary == "1. Dismisses the appeal; 2. Orders Alfa GmbH to pay the costs."
    assert doc.validation_errors is None
    assert doc.raw_api_data["ecli"] == "ECLI:EU:C:2016:912" and doc.raw_api_data["case_numbers"] == ["C-912/15 P", "C-913/15 P"]
    assert "date_listed" not in doc.raw_api_data and "summary_only" not in doc.raw_api_data


def test_what_the_list_had_wrong_and_the_report_are_kept():
    doc = _doc(_OLD, _row("912/79", "1980-04-16", "ECLI:EU:C:1980:99"))
    assert doc.document_date == date(1980, 4, 5) and doc.raw_api_data["date_listed"] == "1980-04-16"
    assert doc.raw_api_data["report"] == "European Court reports 1980 Page 01549"
    assert _doc(_PUBLISHED_AS_SUMMARY, _row("T-912/09", "2011-09-09", "ECLI:EU:T:2011:9")).raw_api_data["summary_only"] is True


def test_a_text_about_something_else_gives_no_document():
    assert _doc(_NEW, _row("T-73/21", "2021-11-10", "ECLI:EU:T:2021:1")) is None


def test_many_joined_cases_are_cited_by_the_first():
    assert iu.eu_case_number(["C-46/93"]) == "C-46/93"
    assert iu.eu_case_number(["C-1/93", "C-2/93", "C-3/93"]) == "C-1/93, C-2/93 og C-3/93"
    assert iu.eu_case_number(["C-1/93", "C-2/93", "C-3/93", "C-4/93"]) == "C-1/93 o.fl."


def test_a_long_operative_part_is_cut_between_words():
    text = _NEW.replace("Dismisses the appeal;", "Declares " + "that lemons are yellow and " * 90 + "sour;")
    summary = _doc(text, _row("C-912/15 P", "2016-11-08")).summary
    assert len(summary) <= 1500 and summary.endswith((" …")) and summary.split()[-2] in {"that", "lemons", "are", "yellow", "and"}


def test_rerunning_does_not_rewrite_what_has_not_changed():
    doc = _doc(_NEW, _row("C-912/15 P", "2016-11-08"))
    doc.verdict_filename = "x"
    sql = str(iu.upsert_statement(doc).compile(dialect=postgresql.dialect()))
    assert "documents.body_text IS DISTINCT FROM excluded.body_text" in sql
    assert "documents.id IS DISTINCT" not in sql and "updated_at IS DISTINCT" not in sql


def test_a_sample_is_spread_evenly_over_the_years():
    rows = [{"merkimidi_id": y, "dagsetning": f"{y}-01-01"} for y in reversed(range(1954, 2026))]
    years = [r["merkimidi_id"] for r in iu.spread(rows, 8)]
    assert len(years) == 8 and years[0] == 1954 and years == sorted(years) and max(b - a for a, b in zip(years, years[1:])) == 9
    assert iu.spread(rows, None) == rows and len(iu.spread(rows, 500)) == len(rows)


def test_a_judgment_whose_decision_is_not_in_the_text_is_flagged():
    head, _, _ = _WITH_SUMMARY.partition("1.      Dismisses the action;")
    doc = _doc(head + "Gamma\n\nDelta\n\nDelivered in open court in Luxembourg on 25 June 2010.", _row("T-912/08", "2010-06-25", "ECLI:EU:T:2010:9"))
    assert doc.summary is None and doc.raw_api_data["operative_missing"] is True
    assert [e["field"] for e in doc.validation_errors] == ["summary"]
    assert "operative_missing" not in _doc(_NEW, _row("C-912/15 P", "2016-11-08")).raw_api_data
