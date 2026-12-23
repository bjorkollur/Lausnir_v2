import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from engine.config.sources import get_config
from import_mde import ATTRIBUTION, build_document, case_number, group_rulings, keywords, parties

_ENG = {"itemid": "001-206350", "appno": "26374/18", "doctype": "HEJUD", "kpdate": "2020-12-01T00:00:00",
        "docname": "CASE OF GUÐMUNDUR ANDRI ÁSTRÁÐSSON v. ICELAND",
        "conclusion": "Violation of Article 6 - Right to a fair trial;Article 41 - Just satisfaction"}
_ENG_2019 = {**_ENG, "itemid": "001-191701", "kpdate": "2019-03-12T00:00:00"}
_ICE = {"itemid": "001-213671", "appno": "26374/18", "doctype": "HJUDICE", "kpdate": "2020-12-01T00:00:00",
        "docname": "CASE OF GUÐMUNDUR ANDRI ÁSTRÁÐSSON v. ICELAND - [Icelandic Translation] by the Institute"}
_ICE_SUMMARY = {"itemid": "001-154416", "appno": "23276/04", "doctype": "HDECICE", "kpdate": "2006-03-14T00:00:00",
                "docname": "HUSSEIN v. ALBANIA AND OTHERS - [Icelandic Translation] summary by the Institute"}
_ENG_DEC = {"itemid": "001-72000", "appno": "23276/04", "doctype": "HEDEC", "kpdate": "2006-03-14T00:00:00",
            "docname": "HUSSEIN v. ALBANIA AND OTHERS"}
_FRENCH = {**_ENG, "itemid": "001-206351", "doctype": "HFJUD"}


def test_translation_attached_to_original_with_same_date_only():
    gs = group_rulings([_ENG, _ENG_2019, _ICE, _FRENCH])
    by_id = {g["english"]["itemid"]: g for g in gs}
    assert set(by_id) == {"001-206350", "001-191701"}          # French version not a ruling of its own
    assert by_id["001-206350"]["icelandic"]["itemid"] == "001-213671"
    assert by_id["001-191701"]["icelandic"] is None            # 2019 chamber judgment ≠ 2020 GC


def test_icelandic_summary_is_not_the_body():
    (g,) = group_rulings([_ENG_DEC, _ICE_SUMMARY])
    assert g["icelandic"] is None
    assert g["icelandic_summary"]["itemid"] == "001-154416"
    assert g["kind"] == "Ákvörðun"


def test_parties_keywords_case_number():
    assert parties(_ENG["docname"]) == ([{"name": "Guðmundur Andri Ástráðsson"}], [{"name": "Iceland"}])
    assert parties(_ICE_SUMMARY["docname"]) == ([{"name": "Hussein"}], [{"name": "Albania And Others"}])
    assert keywords(_ENG) == ["Violation of Article 6 - Right to a fair trial", "Article 41 - Just satisfaction"]
    assert case_number({"appno": "68273/14;68271/14"}) == "68273/14; 68271/14"


def test_build_document_uses_icelandic_text_and_attribution():
    (g, _) = sorted(group_rulings([_ENG, _ENG_2019, _ICE]), key=lambda g: g["english"]["itemid"], reverse=True)
    d = build_document(g, "MÁLIÐ GUÐMUNDUR ANDRI ÁSTRÁÐSSON gegn ÍSLANDI " * 10, None, uuid.uuid4(),
                       get_config("mde"))
    assert d.lang == "is"
    assert d.external_id == "001-206350"
    assert d.url.endswith("001-213671")
    assert d.document_date == date(2020, 12, 1)
    assert d.verdict_type == "Dómur"
    assert d.body_text.endswith(ATTRIBUTION)
    assert d.raw_api_data["copyright"] == "© ECHR-CEDH"
    # application numbers are not Icelandic case numbers: no shape/year complaints
    assert not [e for e in (d.validation_errors or []) if e["field"] in ("case_number", "document_date")]


def test_missing_originals_lists_only_unmatched_icelandic_texts():
    from scripts.import_mde import missing_originals
    items = [
        {"itemid": "1", "doctype": "HEJUD", "appno": "1/20", "kpdate": "2024-01-02T00:00:00"},
        {"itemid": "2", "doctype": "HJUDICE", "appno": "1/20", "kpdate": "2024-01-02T00:00:00"},
        {"itemid": "3", "doctype": "HJUDICE", "appno": "2/20;3/20", "kpdate": "2024-01-02T00:00:00"},
        {"itemid": "4", "doctype": "HJUDICE", "appno": "1/20", "kpdate": "2025-01-02T00:00:00"},
    ]
    assert missing_originals(items) == ["1/20", "2/20"]


def test_new_icelandic_summaries_are_dropped_but_imported_ones_kept():
    from scripts.import_mde import _state, drop_new_summaries
    def group(i):
        return {"english": {"itemid": i}, "icelandic": None, "icelandic_summary": {"itemid": "s" + i}}
    groups = [group("1"), group("2"), group("3")]
    done = {"1": "-|s1", "2": "-|-"}
    drop_new_summaries(groups, done)
    assert [_state(g) for g in groups] == ["-|s1", "-|-", "-|-"]


def test_long_joined_case_gets_short_filename_and_keeps_all_numbers():
    from types import SimpleNamespace
    from datetime import date
    from engine.config.sources import get_config
    from scripts.import_mde import filename_stem
    nos = "; ".join(f"{n}/10" for n in range(10000, 10060))
    doc = SimpleNamespace(case_number=nos, court="MDE", verdict_type="Dómur", external_id="x",
                          document_date=date(2012, 1, 10))
    assert filename_stem(doc, get_config("mde")) == "MDE_10000-10_ofl_D_10-01-2012"
    assert doc.case_number == nos


def test_case_number_from_text_only_when_hudoc_has_none():
    from scripts.import_mde import case_number
    body = "AS TO THE ADMISSIBILITY OF Application No. 20826/94 by U.M.D."
    assert case_number({"appno": ""}, body) == "20826/94"
    assert case_number({"appno": "1/20;2/20"}, body) == "1/20; 2/20"
    many = case_number({"appno": ";".join(f"{n}/10" for n in range(1, 301))})
    assert many.startswith("1/10; 2/10") and many.endswith("100/10; o.fl. (alls 300)")
