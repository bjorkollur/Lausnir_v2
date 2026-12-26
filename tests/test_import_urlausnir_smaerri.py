"""Building documents of the smaller bodies from urlausnir.is. Names are invented."""
import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import import_urlausnir_smaerri as iu  # noqa: E402

from engine.config.source_groups import validate_catalog  # noqa: E402
from engine.config.sources import get_config  # noqa: E402
from engine.processors.renderer import to_urlausn  # noqa: E402

SOURCE = uuid.uuid4()
TEXT = "\n Úrskurður nr. 8/2005\n\n Endurgreiðsla vegna gallaðrar vöru\n\n 28.7.2005\n\n " + "Með bréfi fór A fram á endurgreiðslu. " * 12


def _row(**kw):
    return {"merkimidi_id": 77, "dagsetning": "2005-01-28", "malsnr": ["8/2005"], "tegund": "úrskurður", "html_slod": "https://skatturinn.is/x", "vefid2": "Tollstjóri-8-2005"} | kw


def test_every_target_is_a_source_with_its_abbreviation():
    names = {t.source for t in iu.BODIES.values() if t.source}
    assert {"tollstjori", "rikistollanefnd", "nefnd_eftirlit_logreglu", "obyggdanefnd", "nefnd_domarastorf", "endurskodendarad", "reikningsskilanefnd"} <= names
    assert [get_config(n).abbreviation for n in ("tollstjori", "rikistollanefnd", "nefnd_eftirlit_logreglu", "obyggdanefnd")] == ["TOLL.", "RTN.", "NEL.", "ÓBN."]
    validate_catalog()


def test_the_document_keeps_what_was_listed():
    doc = iu.build_document(iu.BODIES[316], _row(), {"texti_urlausnar": TEXT, "texti_urlausnar_md5": "abc"}, source_id=SOURCE, taken=set())
    assert (doc.external_id, doc.case_number, doc.document_date, doc.court) == ("urlausnir-77", "8/2005", date(2005, 7, 28), "TOLL.")
    assert doc.raw_api_data["listi"]["dagsetning"] == "2005-01-28" and doc.raw_api_data["texti_md5"] == "abc" and doc.url == "https://skatturinn.is/x"
    assert to_urlausn(doc, get_config("tollstjori")) == "TOLL. 8/2005 28. júlí 2005 – Úrskurður"


def test_a_ministry_ruling_keeps_the_ministry_s_own_identifier():
    url = "https://www.stjornarradid.is/gogn/urskurdir-og-alit-/stakur-urskurdur/?newsid=dc2af1d4-606b-11e8-942c-005056bc530c&cname=Úrskurðir%20um%20matvæli%20og%20landbúnað"
    row = _row(html_slod=url, vefid2="dc2af1d4-606b-11e8-942c-005056bc530c", malsnr=None)
    doc = iu.build_document(iu.BODIES[9149], row, {"texti_urlausnar": "\n Stjórnsýslukæra\n\n Kærð var ákvörðun. " * 20}, source_id=SOURCE, taken=set())
    assert doc.external_id == "dc2af1d4-606b-11e8-942c-005056bc530c" and doc.court == get_config("matvael_land").abbreviation and doc.case_number is None


def test_rulings_without_a_number_get_one_where_the_source_has_the_custom():
    taken = set()
    row = _row(malsnr=None, dagsetning="2016-04-13", tegund="áminning")
    docs = [iu.build_document(iu.BODIES[403031], row | {"merkimidi_id": n}, {"texti_urlausnar": "Reykjavík, 13. apríl 2016.\n\nEfni: Áminning\nMeð bréfi " + "x " * 200}, source_id=SOURCE, taken=taken) for n in (1, 2)]
    assert [d.case_number for d in docs] == ["ESR-2016-04-13", "ESR-2016-04-13-b"] and docs[0].verdict_type == "Áminning"
    assert docs[0].raw_api_data["case_number_ours"] is True


def test_what_is_missing_is_flagged():
    doc = iu.build_document(iu.BODIES[385496], _row(dagsetning=None), {"texti_urlausnar": "Úrskurður nr. 8/2005\n\nKærð er tollflokkun.\n\nMeð bréfi " + "x " * 200}, source_id=SOURCE, taken=set())
    assert doc.document_date is None and {"field": "document_date", "message": "Dagsetning kemur hvergi fram í úrskurðinum"} in doc.validation_errors
    assert sum(e["field"] == "document_date" for e in doc.validation_errors) == 1


def test_a_ruling_that_belongs_nowhere_is_named(tmp_path):
    row = _row(html_slod="https://www.stjornarradid.is/x?newsid=1&cname=")
    assert iu.build_document(iu.BODIES[9149], row, {"texti_urlausnar": "Um eitthvað allt annað. " * 20}, source_id=SOURCE, taken=set()) is None
    (tmp_path / "77.json").write_text('{"færsla": {"texti_urlausnar": "Um \\u00e1rsreikningaskr\\u00e1r"}}', encoding="utf-8")
    assert iu.source_in_file(iu.BODIES[9149], row, tmp_path / "77.json") == "vidskiptamal"


def test_an_empty_text_is_left_out():
    assert iu.build_document(iu.BODIES[316], _row(), {"texti_urlausnar": "26.4.2011"}, source_id=SOURCE, taken=set()) is None


def test_sister_rulings_read_and_found_distinct_are_kept():
    assert iu.SISTERS == {397900, 398740, 399351, 399356, 399583}


def test_a_ruling_already_here_is_recognised_by_its_text():
    words = [f"orð{i}" for i in range(300)]
    here = {"a": iu.shingles(" ".join(words)), "b": iu.shingles(" ".join(reversed(words)))}
    assert iu.twin(iu.shingles("Formáli " + " ".join(words[:280])), here) == "a"
    assert iu.twin(iu.shingles(" ".join(f"annað{i}" for i in range(300))), here) is None
    assert iu.twin(iu.shingles("stutt"), here) is None
