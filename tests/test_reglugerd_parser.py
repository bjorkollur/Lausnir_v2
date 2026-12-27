"""Tests for the regulation parser (api.reglugerd.is, Stjórnartíðindi, old reglugerd.is)."""
import json
from datetime import date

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


def _pdf(tmp_path, lines):
    """A one-page B-deild style PDF from (x, y, text, mode) lines. The text area is
    90.5-487.5 pt: mode 'c' centres on 289 ('H' too, set large like an advert heading),
    'r' ends at 487.5, 'f' (a justified line) runs from x to 487.5, 'l' starts at x."""
    import fitz
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    for x, y, text, mode in lines:
        size = 16.0 if mode == "H" else 10.5
        w = fitz.get_text_length(text, fontsize=size)
        if mode == "f":
            size *= (487.5 - x) / w
        elif mode in ("c", "H"):
            x = 289 - w / 2
        elif mode == "r":
            x = 487.5 - w
        page.insert_text((x, y), text, fontsize=size)
    path = tmp_path / "r.pdf"
    doc.save(path)
    return path


def test_pdf_articles_paragraphs_and_hyphenation(tmp_path):
    from engine.processors.reglugerd_parser import parse_pdf
    path = _pdf(tmp_path, [
        (90.5, 55, "Nr. 602", "l"), (431.6, 55, "23. júní 2005", "l"),
        (0, 130, "REGLUGERÐ", "H"),
        (0, 150, "um skilyrði undanþágu frá greiðslu olíugjalds.", "c"),
        (0, 175, "1. gr.", "c"),
        (110.3, 190, "Sala á olíu er undanþegin gjaldskyldu olíugjalds í eftir-", "f"),
        (90.5, 202, "farandi tilvikum, sem nánar er kveðið á um í reglugerð Austur-", "f"),
        (90.5, 214, "Atlantshafs.", "l"),
        (110.3, 226, "Litaða olíu má ekki nota í öðrum tilvikum.", "l"),
        (0, 250, "2. gr.", "c"),
        (0, 262, "Gildistaka.", "c"),
        (110.3, 276, "Reglugerð þessi öðlast gildi 1. júlí 2005.", "l"),
        (0, 300, "Fjármálaráðuneytinu, 23. júní 2005.", "c"),
        (0, 312, "Vala R. Þorsteinsdóttir.", "r"),
    ])
    r = parse_pdf(path)
    assert r["origin"] == "pdf"
    p1, p2 = r["provisions"]
    assert p1["num"] == 1 and len(p1["sub"]) == 2
    assert p1["sub"][0]["text"] == ("Sala á olíu er undanþegin gjaldskyldu olíugjalds í eftirfarandi tilvikum, "
                                    "sem nánar er kveðið á um í reglugerð Austur-Atlantshafs.")
    assert p2["title"] == "Gildistaka."
    assert "Nr. 602" not in r["body_text"] and "REGLUGERÐ" not in r["body_text"]
    assert "olíugjalds." not in r["body_text"].split("1. gr.")[0]   # title is not preamble
    assert r["body_text"].rstrip().endswith("Fjármálaráðuneytinu, 23. júní 2005.\nVala R. Þorsteinsdóttir.")


def test_pdf_without_text_is_none(tmp_path):
    from engine.processors.reglugerd_parser import parse_pdf
    assert parse_pdf(_pdf(tmp_path, [])) is None


def test_pdf_takes_own_advert_and_joins_hanging_list_items(tmp_path):
    from engine.processors.reglugerd_parser import parse_pdf
    path = _pdf(tmp_path, [
        (90.5, 140, "Nr. 575", "l"),
        (0, 160, "REGLUGERÐ", "H"),
        (0, 175, "1. gr.", "c"),
        (110.3, 190, "Undanþegið er í eftirfarandi tilvikum:", "l"),
        (110.3, 202, "1. til nota á ökutæki sem ætluð eru til sérstakra nota og falla", "f"),
        (119.0, 214, "undir vörulið 8705,", "l"),
        (110.3, 226, "2. til nota á skip.", "l"),
        (0, 250, "Ráðuneytinu, 13. júlí 2001.", "c"),
        (90.5, 300, "Nr. 576  13. júlí 2001", "l"),
        (0, 320, "AUGLÝSING", "H"),
        (110.3, 340, "Breyting á aðalskipulagi Hafnarfjarðar.", "l"),
    ])
    r = parse_pdf(path, "575")
    assert [s["text"] for s in r["provisions"][0]["sub"]] == [
        "Undanþegið er í eftirfarandi tilvikum:",
        "1. til nota á ökutæki sem ætluð eru til sérstakra nota og falla undir vörulið 8705,",
        "2. til nota á skip."]
    assert "Hafnarfjarðar" not in r["body_text"] and "Nr. 576" not in r["body_text"]


def test_assemble_falls_back_to_pdf(tmp_path, monkeypatch):
    import scripts.import_reglugerdir as imp
    monkeypatch.setattr(imp, "ROOT", tmp_path)
    for d in ("api", "stjt", "eplica"):
        (tmp_path / d).mkdir()
    url = "https://adverts.stjornartidindi.is/B_nr_675_2001.pdf"
    (tmp_path / "api" / "0675-2001.json").write_text(json.dumps(
        {"name": "0675/2001", "redirectUrl": "https://www.reglugerd.is/x", "originalDoc": url}), encoding="utf-8")
    _pdf(tmp_path, [
        (0, 130, "REGLUGERÐ", "H"), (0, 150, "um breytingu á reglugerð nr. 456/1994.", "c"),
        (0, 175, "1. gr.", "c"),
        (110.3, 190, "Felld er úr gildi reglugerð nr. 662/2000 um breytingu á reglugerð nr. 456/1994.", "l"),
    ]).rename(tmp_path / "0675-2001.pdf")
    d = imp.assemble("675/2001", {"name": "0675/2001", "title": "Reglugerð um breytingu á reglugerð nr. 456/1994."},
                     False, set())
    assert d["raw_api_data"]["origin"] == "pdf" and d["url"] == url
    assert d["provisions"][0]["num"] == 1 and d["text_status"] == "unamended"
    assert d["summary"] == "Reglugerð um breytingu á reglugerð nr. 456/1994."


def test_stjt_lag_rows_takes_only_what_is_newer_than_the_api():
    import scripts.import_reglugerdir as imp
    rows = {"1107/2026": {"name": "1107/2026", "publishedDate": "2026-10-20"},
            "1/2001": {"name": "1/2001", "publishedDate": "2001-01-05"}}

    def advert(full, day, title="REGLUGERÐ um x."):
        return {"publicationNumber": {"full": full}, "publicationDate": f"{day}T15:47:31.137Z", "title": title}

    lag = imp.stjt_lag_rows(rows, [
        advert("1312/2026", "2026-11-30"),
        advert("1107/2026", "2026-11-30"),     # known to the API: not replaced
        advert("1100/2026", "2026-10-20"),     # same day as the newest the API lists: API's call
        advert("5/2002", "2002-02-01"),        # old, unknown to the API: left out as before
        advert(None, "2026-11-30"),
    ])
    assert list(lag) == ["1312/2026"]
    assert lag["1312/2026"]["_stjt_only"] and lag["1312/2026"]["publishedDate"] == "2026-11-30"
    assert imp.stjt_lag_rows({}, [advert("1312/2026", "2026-11-30")]) == {}


def test_assemble_stjt_only_needs_no_api_answer(tmp_path, monkeypatch):
    import scripts.import_reglugerdir as imp
    monkeypatch.setattr(imp, "ROOT", tmp_path)
    for d in ("api", "stjt", "eplica"):
        (tmp_path / d).mkdir()
    words = " ".join(["Reglugerð þessi gildir um úðabrúsa sem ætlaðir eru til notkunar."] * 5)
    html = '<h3 class="article__title">\n1.\ngr.\n</h3>\n<p>\n' + words + "\n</p>"
    (tmp_path / "stjt" / "1312-2026.json").write_text(json.dumps({"advert": {
        "title": "REGLUGERÐ um úðabrúsa.", "publicationDate": "2026-11-30T15:47:50.927Z",
        "document": {"html": html, "pdfUrl": "https://adverts.stjornartidindi.is/B_nr_1312_2026.pdf"}}}),
        encoding="utf-8")
    row = {"name": "1312/2026", "publishedDate": "2026-11-30", "_stjt_only": True}
    d = imp.assemble("1312/2026", row, True, set())
    assert d["raw_api_data"]["origin"] == "stjt" and d["in_force"] is True
    assert d["text_status"] == "unamended" and d["document_date"].isoformat() == "2026-11-30"
    assert imp.assemble("1312/2026", {"name": "1312/2026"}, True, set()) is None   # API's call otherwise


def test_regulation_markdown_reads_as_chapters_articles_and_paragraphs():
    from types import SimpleNamespace
    from engine.config.sources import SOURCE_REGISTRY
    from engine.processors.renderer import to_markdown

    provisions = [
        {"num": 1, "title": "Gildissvið.", "chapter": "I. KAFLI Almennt.",
         "sub": [{"num": 1, "text": "Fyrsta mgr."}, {"num": 2, "text": "Önnur mgr."}]},
        {"num": 2, "sub": [{"num": 1, "text": "Eftirtaldar gerðir:"}, {"num": 2, "text": "1. Gerð."}]},
    ]
    body = ("I. KAFLI Almennt.\n\n1. gr. Gildissvið.\n1. gr. 1. mgr.\nFyrsta mgr.\n1. gr. 2. mgr.\nÖnnur mgr.\n\n"
            "2. gr. 1. mgr.\nEftirtaldar gerðir:\n2. gr. 2. mgr.\n1. Gerð.")
    doc = SimpleNamespace(url="https://island.is/reglugerdir/nr/0540-2020", case_number="540/2020",
                          verdict_type="Reglugerð", court="Rg.", document_date=None, keywords=["Fiskeldi o.fl."],
                          summary="Reglugerð um fiskeldi.", body_text=body, provisions=provisions,
                          plaintiffs=[], defendants=[], lower_body_text=None)
    md = to_markdown(doc, SOURCE_REGISTRY["reglugerdir"])
    assert "# Reglugerð nr. 540/2020\n" in md and "Reglugerð Rg." not in md
    assert md.endswith(
        "## I. KAFLI Almennt.\n\n### 1. gr. Gildissvið.\n\nFyrsta mgr.\n\nÖnnur mgr.\n\n"
        "### 2. gr.\n\nEftirtaldar gerðir:\n\n1\\. Gerð.\n")
    assert "mgr.\n" not in md.split("### Reifun")[1].replace("Fyrsta mgr.", "").replace("Önnur mgr.", "")


@pytest.mark.parametrize("recorded, published, text, stands", [
    ("2005-09-28", "2005-09-28", "öðlast þegar gildi", True),                       # the day of publication
    ("2005-09-29", "2005-09-28", "öðlast þegar gildi", True),                       # and the day after
    ("2008-11-20", "2005-09-28", "öðlast þegar gildi", False),                      # 868/2005: the day somebody changed the record
    ("2009-02-19", "2009-01-30", "öðlast þegar gildi", False),                      # 96/2009: the same, soon after publication
    ("2005-02-02", "2005-08-19", "öðlast gildi 1. september 2005", False),          # 778/2005: before it was signed
    ("2025-09-01", "2024-03-26", "öðlast gildi 1. september 2025", True),           # 383/2024: the regulation says so
    ("2020-01-01", "2020-01-30", "skal gilda frá og með 1. janúar 2020 um", True),  # 63/2020: reaches back
    ("2024-08-01", "2024-07-24", "tekur gildi 1. ágúst nk. Jafnframt", True),       # 895/2024
    ("2024-08-01", "2024-07-24", "tekur gildi 1. ágúst næstkomandi.", True),
    ("2021-05-10", "2021-05-07", "tekur gildi frá og með 10. maí og gildir til", True),  # 511/2021
    ("2021-05-10", "2021-05-07", "Fyrir tímabilið 10. maí 2019 til", False),
    ("2008-08-01", "2005-07-12", "tekur gildi 1. ágúst nk.", False),                # that was August 2005
    ("2009-01-11", "2009-02-20", "öðlaðist gildi 11. janúar 2008", False),          # another year
    ("2009-01-01", "2009-02-20", "öðlaðist gildi 11. janúar 2009", False),          # another day
    (None, "2009-02-20", "öðlast þegar gildi", False),
])
def test_a_date_stands_when_it_is_the_day_of_publication_or_the_regulation_names_it(recorded, published, text, stands):
    from engine.processors.reglugerd_parser import date_stands
    assert date_stands(recorded and date.fromisoformat(recorded), date.fromisoformat(published), text) is stands


@pytest.fixture
def regulation(tmp_path, monkeypatch):
    """A regulation of 2005 as the import finds it: the record of reglugerd.is, and what Stjórnartíðindi published."""
    import scripts.import_reglugerdir as imp
    monkeypatch.setattr(imp, "ROOT", tmp_path)

    def build(recorded, published, *, name="868/2005", takes_effect="öðlast þegar gildi", printed_so=None, in_catalog=None):
        for folder in ("api", "stjt"):
            (tmp_path / folder).mkdir(exist_ok=True)
        e = external_id(name)
        text = "<p>1. gr.</p><p>Greiðslumark mjólkur skiptist eftir lögbýlum. Reglugerð þessi %s.</p>"
        (tmp_path / "api" / f"{e}.json").write_text(json.dumps(
            {"name": name, "title": "Reglugerð um greiðslumark", "text": text % takes_effect,
             "effectiveDate": recorded, "publishedDate": recorded, "signatureDate": "2005-09-26"}), encoding="utf-8")
        if published:
            (tmp_path / "stjt" / f"{e}.json").write_text(json.dumps({"advert": {
                "title": "REGLUGERÐ um greiðslumark", "publicationDate": f"{published}T00:00:00.000Z", "signatureDate": "2005-09-26T00:00:00.000Z",
                "document": {"html": text % printed_so if printed_so else "<p>B deild - Útgáfud.: 28. september 2005</p>"}}}), encoding="utf-8")
        row = {"name": name, "effectiveDate": recorded, "publishedDate": recorded} | ({"_stjt_published": in_catalog} if in_catalog else {})
        return str(imp.assemble(name, row, False, set())["document_date"])
    return build


def test_a_wrong_date_gives_way_to_the_day_of_publication(regulation):
    assert regulation("2008-11-20", "2005-09-28") == "2005-09-28"          # the gazette holds the text as a PDF only
    assert regulation("2005-09-29", "2005-09-28") == "2005-09-29"
    assert regulation("2006-01-01", "2005-09-28", takes_effect="öðlast gildi 1. janúar 2006") == "2006-01-01"


def test_the_date_first_published_counts_when_the_text_was_changed_since(regulation):
    """480/2025 was to take effect on 1 May 2026; an amendment moved that to 1 November."""
    assert regulation("2006-05-01", "2005-09-28", takes_effect="öðlast gildi 1. nóvember 2006", printed_so="öðlast gildi 1.&nbsp;maí 2006") == "2006-05-01"


def test_the_day_of_publication_can_come_from_the_catalogue(regulation):
    """Harbour regulations are a type of their own in Stjórnartíðindi, so their adverts were never fetched."""
    assert regulation("2008-10-29", None, name="634/2005", in_catalog="2005-07-11") == "2005-07-11"
    assert regulation("2008-10-29", None, name="634/2005") == "2008-10-29"          # nothing to go by


def test_dates_read_by_hand_stand(regulation):
    assert regulation("2008-05-30", "2007-11-29", name="1127/2007", takes_effect="öðlast gildi þegar 6 mánuðir eru liðnir frá birtingu hennar") == "2008-05-30"


def test_load_catalog_adds_the_days_of_publication(tmp_path, monkeypatch):
    import scripts.import_reglugerdir as imp
    monkeypatch.setattr(imp, "CATALOG", tmp_path)
    (tmp_path / "newest.jsonl").write_text('{"name": "0634/2005"}\n{"name": "0868/2005"}\n', encoding="utf-8")
    (tmp_path / "stjt_days.json").write_text(json.dumps({"634/2005": {"publicationDate": "2005-07-11T00:00:00.000Z"}, "1/2004": {"publicationDate": "2004-01-05T00:00:00.000Z"}, "868/2005": None}), encoding="utf-8")
    rows, _ = imp.load_catalog()
    assert rows["634/2005"]["_stjt_published"] == "2005-07-11" and "_stjt_published" not in rows["868/2005"] and "1/2004" not in rows
