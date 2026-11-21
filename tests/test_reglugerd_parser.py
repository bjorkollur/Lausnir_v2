"""Tests for the regulation parser (api.reglugerd.is, Stjórnartíðindi, old reglugerd.is)."""
import json

import pytest

from engine.processors.reglugerd_parser import (
    case_number,
    clean_title,
    consolidation,
    external_id,
    parse_api,
    parse_eplica,
    parse_stjt,
    verdict_type,
)

# api.reglugerd.is: chapter/article classes, signature lines after the last article.
_API_TEXT = (
    '<h2 class="chapter__title"> I. KAFLI <em class="chapter__name">Gildissvið.</em> </h2>'
    '<h3 class="article__title"> 1. gr. <em class="article__name">Gildissvið.</em> </h3>'
    "<p> Reglugerð þessi nær til eldis. </p><p> Hún nær ekki til kræklingaræktar. </p>"
    "<p> Tekjur sjóðsins eru: </p><ol><li> Sektir. </li><li> Vextir. </li></ol>"
    '<h3 class="article__title"> 2. gr. a </h3><p> Viðbót. </p>'
    '<h3 class="article__title article__title--provisional"> Ákvæði til bráðabirgða. </h3>'
    "<p> Til 1. janúar 2027. </p>"
    '<p align="center"> <em>Matvælaráðuneytinu, 29. maí 2020.</em> </p>'
    '<p align="center"> <strong>Kristján Þór Júlíusson.</strong> </p>'
    '<p align="right"> <em>Iða Brá Benediktsdóttir.</em> </p>'
    '<p align="center"> <strong>B deild - Útgáfudagur: 2. júní 2020</strong> </p>'
)


def _api_body(**kw):
    body = {
        "type": "base", "name": "0540/2020", "title": "Reglugerð um fiskeldi.", "text": _API_TEXT,
        "appendixes": [{"title": "Viðauki I", "text": "<p align=\"center\"><strong>Dagbók.</strong></p><p>Skrá skal.</p>"}],
        "signatureDate": "2020-05-29", "publishedDate": "2020-06-02", "effectiveDate": "2020-06-03",
        "ministry": {"slug": "atvr", "name": "Matvælaráðuneyti"}, "repealed": False,
        "lawChapters": [{"name": "Fiskeldi", "slug": "33c"}],
        "history": [], "effects": [], "originalDoc": "https://adverts.stjornartidindi.is/B_nr_540_2020.pdf",
    }
    body.update(kw)
    return body


def test_names():
    assert case_number("0540/2020") == "540/2020"
    assert case_number("0540-2020") == "540/2020"
    assert external_id("540/2020") == "0540-2020"


def test_clean_title():
    assert clean_title("REGLUGERÐ um úðabrúsa.") == "Reglugerð um úðabrúsa."
    assert clean_title("Reglugerð um úðabrúsa.") == "Reglugerð um úðabrúsa."


def test_api_articles_and_paragraphs():
    r = parse_api(_api_body())
    provs = r["provisions"]
    assert [(p["num"], p.get("suffix")) for p in provs] == [(1, None), (2, "a"), (None, None)]
    p1 = provs[0]
    assert p1["title"] == "Gildissvið." and p1["chapter"] == "I. KAFLI Gildissvið."
    # the list continues the paragraph that introduces it
    assert [s["num"] for s in p1["sub"]] == [1, 2, 3]
    assert p1["sub"][2]["text"] == "Tekjur sjóðsins eru:\n1. Sektir.\n2. Vextir."
    assert provs[2]["provisional"] is True


def test_api_body_text_layout():
    bt = parse_api(_api_body())["body_text"]
    assert "1. gr. Gildissvið.\n1. gr. 1. mgr.\nReglugerð þessi nær til eldis." in bt
    assert "2. gr. a. 1. mgr.\nViðbót." in bt
    # the signature is kept but is not a paragraph of the last article
    assert "Ákvæði til bráðabirgða. 2. mgr." not in bt
    assert "Matvælaráðuneytinu, 29. maí 2020.\nKristján Þór Júlíusson." in bt
    assert bt.rstrip().endswith("Viðauki I\nDagbók.\n\nSkrá skal.")


def test_api_redirect_is_none():
    assert parse_api({"name": "1106/2026", "redirectUrl": "https://www.reglugerd.is/x"}) is None


@pytest.mark.parametrize("history, expected", [
    ([], ("unamended", [])),
    ([{"name": "0627/2020", "status": "published", "effect": "amend"}], ("consolidated", [])),
    ([{"name": "0627/2020", "status": "published", "effect": "amend"},
      {"name": "0504/2025", "status": "pending", "effect": "amend"}], ("pending", ["504/2025"])),
    ([{"name": "0966/2016", "status": "published", "effect": "repeal"}], ("unamended", [])),
])
def test_consolidation(history, expected):
    assert consolidation(history) == expected


def test_api_pending_flows_through():
    r = parse_api(_api_body(history=[{"name": "1152/2025", "status": "pending", "effect": "amend"}]))
    assert r["text_status"] == "pending" and r["pending_amendments"] == ["1152/2025"]


def test_amending_paragraph_is_not_an_article():
    text = ('<h3 class="article__title">1. gr.</h3>'
            "<p>1. gr. reglugerðarinnar orðist svo:</p><p>Nýr texti.</p>")
    provs = parse_api(_api_body(text=text, appendixes=[]))["provisions"]
    assert len(provs) == 1 and len(provs[0]["sub"]) == 2


def test_article_title_on_heading_line():
    text = '<h3 class="article__title">1. gr. Þvingunaraðgerðir.</h3><p>Texti.</p>'
    p = parse_api(_api_body(text=text, appendixes=[]))["provisions"][0]
    assert p["num"] == 1 and p["title"] == "Þvingunaraðgerðir." and not p.get("provisional")


@pytest.mark.parametrize("reg_type, title, expected", [
    ("base", "Reglugerð um fiskeldi.", "Reglugerð"),
    ("amending", "Reglugerð um x.", "Breytingarreglugerð"),
    (None, "Reglugerð um (66.) breytingu á reglugerð nr. 672/2008.", "Breytingarreglugerð"),
    (None, "Reglugerð um breyting á reglugerð nr. 50/1993.", "Breytingarreglugerð"),
    (None, "Reglugerð um úðabrúsa.", "Reglugerð"),
])
def test_verdict_type(reg_type, title, expected):
    assert verdict_type(reg_type, title) == expected


# Old reglugerd.is page, Word HTML: one centred div holds chapter, chapter name,
# article and article title; paragraphs inside <p> are split by a blank line.
_EPLICA = """<html><body><div class="wrap"><div>
<h1>Reglugerð um fólkslyftur. <small style="color:#929292;"> - Brottfallin</small></h1>
<div class="rinfo">
<h3>Felld brott með:</h3><ul><li><span class="nr">966/2016 </span><a href="#">R</a></li></ul>
<h3>Breytingareglugerð:</h3><ul><li class="brottf"><span class="nr">1003/2009 </span><a href="#">B</a></li></ul>
<ul class="files"><li class="pdf"><a href="https://adverts.stjornartidindi.is/B_nr_341_2003.pdf">PDF</a></li></ul>
</div>
<div align="center">
I. KAFLI<br />
 <strong>Gildissvið og markaðssetning.</strong><br />
 1. gr.<br />
 <em>Gildissvið.</em>
</div>
<p>Reglugerð þessi gildir um fólkslyftur.<br />
<br />
 Í reglugerð þessari merkir lyfta búnað:</p>
<table><tr><td>a.</td><td>fólk,</td></tr><tr><td>b.</td><td>vörur.</td></tr></table>
<p align="center">2. gr.</p>
<p align="center"><em>Markmið.</em></p>
<p align="justify">Markmiðið er öryggi.</p>
<p align="center"><em>Félagsmálaráðuneytinu, 8. maí 2003.</em></p>
<p align="center"><strong>Páll Pétursson.</strong></p>
<p align="center">I. VIÐAUKI</p>
<p align="center">Grunnkröfur.</p>
<p>1. Almennt.</p>
<div class="buttons">Prenta</div>
</div></div></body></html>"""


def test_eplica_word_html():
    r = parse_eplica(_EPLICA)
    assert r["title"] == "Reglugerð um fólkslyftur." and r["repealed"] is True
    assert r["eplica_meta"] == {"repealed_by": ["966/2016"], "amended_by": ["1003/2009"]}
    assert r["pdf_url"] == "https://adverts.stjornartidindi.is/B_nr_341_2003.pdf"
    provs = r["provisions"]
    assert [(p["num"], p.get("title")) for p in provs] == [(1, "Gildissvið."), (2, "Markmið.")]
    assert provs[0]["chapter"] == "I. KAFLI Gildissvið og markaðssetning."
    assert [s["text"] for s in provs[0]["sub"]] == [
        "Reglugerð þessi gildir um fólkslyftur.",
        "Í reglugerð þessari merkir lyfta búnað:\na. fólk,\nb. vörur.",
    ]
    bt = r["body_text"]
    assert "Félagsmálaráðuneytinu, 8. maí 2003.\nPáll Pétursson." in bt
    assert bt.endswith("I. VIÐAUKI\n\nGrunnkröfur.\n\n1. Almennt.")
    assert "Prenta" not in bt


def test_eplica_drops_truncated_tag_tail():
    page = _EPLICA.replace('<div align="center">\nI. KAFLI', "<div class=\"Section1\">\nyle=&#39;text-align:center&#39;&gt;I. KAFLI")
    r = parse_eplica(page)
    assert "yle=" not in r["body_text"] and "text-align" not in r["body_text"]
    assert r["provisions"][0]["num"] == 1


def test_eplica_keeps_appendix_parts_apart():
    page = _EPLICA.replace('<span class="nr">1003/2009 </span>',
                           '<span class="nr">365/1998V2 </span><a href="#">V</a></li><li><span class="nr">1003/2009 </span>')
    r = parse_eplica(page)
    assert r["eplica_meta"]["amended_by"] == ["1003/2009"]
    assert r["eplica_meta"]["unparsed"] == ["365/1998V2"]


def test_stjt_short_html_has_no_text():
    advert = {"advert": {"title": "REGLUGERÐ um x.", "document": {
        "html": '<p align="center">\n<strong>B\ndeild\n-\nÚtgáfud.:\n9.\njanúar\n2001</strong>\n</p>'}}}
    assert parse_stjt(advert) is None


def test_stjt_one_word_per_line():
    words = " ".join(["Reglugerð þessi gildir um úðabrúsa sem ætlaðir eru til notkunar."] * 5)
    html = '<h3 class="article__title">\n1.\ngr.\n</h3>\n<p>\n' + "\n".join(words.split()) + "\n</p>"
    advert = {"advert": {"title": "REGLUGERÐ um úðabrúsa.", "publicationDate": "2012-03-20T00:00:00.000Z",
                         "involvedParty": {"title": "Velferðarráðuneytið"},
                         "document": {"html": html, "pdfUrl": "https://adverts.stjornartidindi.is/B_nr_260_2012.pdf"}}}
    r = parse_stjt(advert)
    assert r["title"] == "Reglugerð um úðabrúsa."
    assert r["provisions"][0]["num"] == 1
    assert r["provisions"][0]["sub"][0]["text"].startswith("Reglugerð þessi gildir um úðabrúsa sem")
    assert r["published_date"].isoformat() == "2012-03-20"


def test_assemble_prefers_api_and_marks_original(tmp_path, monkeypatch):
    import scripts.import_reglugerdir as imp
    monkeypatch.setattr(imp, "ROOT", tmp_path)
    (tmp_path / "api").mkdir()
    (tmp_path / "eplica").mkdir()
    (tmp_path / "api" / "0540-2020.json").write_text(json.dumps(_api_body()), encoding="utf-8")
    d = imp.assemble("540/2020", {"name": "0540/2020", "type": "base"}, True, set())
    assert d["raw_api_data"]["origin"] == "reglugerd_api"
    assert d["court"] == "Rg." and d["case_number"] == "540/2020" and d["verdict_type"] == "Reglugerð"
    assert d["document_date"].isoformat() == "2020-06-03" and d["in_force"] is True
    assert d["text_status"] == "unamended" and d["keywords"] == ["Fiskeldi"]

    # Old-site text with a known amendment: published text, so 'original'.
    (tmp_path / "api" / "0341-2003.json").write_text(json.dumps(
        {"name": "0341/2003", "redirectUrl": "https://www.reglugerd.is/x", "originalDoc": None}), encoding="utf-8")
    (tmp_path / "eplica" / "0341-2003.html").write_text(_EPLICA, encoding="utf-8")
    (tmp_path / "eplica" / "0341-2003.meta.json").write_text('{"status": 200}', encoding="utf-8")
    d = imp.assemble("341/2003", {"name": "0341/2003", "type": "base", "effectiveDate": "2003-05-20"},
                     False, {"1003/2009"})
    assert d["raw_api_data"]["origin"] == "eplica" and d["text_status"] == "original"
    assert d["in_force"] is False and d["url"].startswith("https://www.reglugerd.is/")

    assert imp.assemble("1/2001", {"name": "0001/2001"}, False, set()) is None

    # Stjórnartíðindi text alone is not enough while api.reglugerd.is has not answered.
    (tmp_path / "stjt").mkdir()
    (tmp_path / "stjt" / "0260-2012.json").write_text(json.dumps({"advert": {
        "title": "REGLUGERÐ um úðabrúsa.", "document": {"html": "<p>" + "Texti reglugerðar. " * 30 + "</p>"}}}),
        encoding="utf-8")
    assert imp.assemble("260/2012", {"name": "0260/2012"}, True, set()) is None


def test_status_note():
    from engine.search.queries import status_note
    assert status_note(None, None, None) is None
    assert status_note(True, "consolidated", []) is None
    assert status_note(False, None, None) == "Fellt úr gildi: textinn er ekki gildandi réttur."
    assert status_note(True, "pending", ["504/2025", "1152/2025"]) == (
        "Ekki er búið að færa allar breytingar inn: 504/2025, 1152/2025.")
    assert status_note(True, "original", []) == "Frumtexti: breytingar hafa ekki verið færðar inn."


def test_mcp_search_result_flags_repealed_and_unconsolidated():
    from engine.mcp.shaping import compact_search_result
    base = {"id": "x", "urlausn": "Rg. 1/2020", "keywords": []}
    assert "in_force" not in compact_search_result({**base, "in_force": True, "text_status": "unamended"})
    r = compact_search_result({**base, "in_force": False, "text_status": "pending"})
    assert r["in_force"] is False and r["text_status"] == "pending"


def test_names_with_letter_suffix():
    # "Viðaukar 1-9 við reglugerð nr. 162/1998" is published as 162V/1998
    assert case_number("162V/1998") == "162V/1998"
    assert external_id("162V/1998") == "0162V-1998"
    from engine.processors.reglugerd_parser import sort_key
    assert sorted(["162V/1998", "162/1998", "5/1999"], key=sort_key) == ["162/1998", "162V/1998", "5/1999"]
