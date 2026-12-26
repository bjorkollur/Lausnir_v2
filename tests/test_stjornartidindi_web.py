"""Acts of Stjórnartíðindi, section A, as the gazette's website has them (from 2001)."""
from datetime import date

import fitz
import pytest

from engine.processors import stjornartidindi_web as web

KNOWN = "<p>FORSETI ÍSLANDS<br /><em>gjörir kunnugt:</em> Alþingi hefur fallist á lög þessi og ég staðfest þau með samþykki mínu:</p>"
SIGNED = """<p align="center"><em>Gjört á Bessastöðum, 19. desember 2005.</em></p><p align="center"><strong>Ólafur Ragnar Grímsson.</strong><br />(L. S.)</p>
<p align="right"><em>Björn Bjarnason.</em></p><p align="center"><strong>A deild - Útgáfud.: 29. desember 2005</strong></p>"""
SIGNATURE = "Gjört á Bessastöðum, 19. desember 2005.\nÓlafur Ragnar Grímsson.\n(L. S.)\nBjörn Bjarnason."


def advert(html, title="LÖG um próf.", number=5, year=2005, signed="2005-12-19T00:00:00.000Z"):
    return {"id": "x", "title": title, "publicationNumber": {"full": f"{number}/{year}", "number": number, "year": year}, "signatureDate": signed,
            "publicationDate": "2005-12-29T00:00:00.000Z", "document": {"html": html, "pdfUrl": f"https://adverts.stjornartidindi.is/A_nr_{number}_{year}.pdf"}}


def read(html, **kw):
    return web.read(advert(html, **kw))


def nums(r):
    return [(p["num"], p.get("title")) for p in r.provisions]


def test_articles_marked_as_such():
    r = read(KNOWN + '<h2 class="chapter__title">I. KAFLI <em class="chapter__name">Markmið.</em></h2><h3 class="article__title">1. gr. <em class="article__name">Gildissvið.</em></h3><p>Lög þessi gilda um próf.</p>'
             '<h3 class="article__title">2. gr.</h3><p>Próf skulu haldin.</p><p>Þau skulu vera skrifleg.</p>' + SIGNED)
    assert r.body == ("I. KAFLI Markmið.\n\n1. gr. Gildissvið.\n1. gr. 1. mgr.\nLög þessi gilda um próf.\n\n2. gr. 1. mgr.\nPróf skulu haldin.\n2. gr. 2. mgr.\nÞau skulu vera skrifleg.\n\n" + SIGNATURE)
    assert (r.title, r.kind, r.date) == ("Lög um próf", "Lög", date(2005, 12, 19)) and r.preamble.startswith("FORSETI ÍSLANDS gjörir kunnugt:") and r.problems == []


def test_articles_that_are_only_the_first_line_of_a_paragraph():
    r = read(KNOWN + "<p>I. KAFLI<br /><strong>Breyting á lögum um próf,<br />nr. 73/1952.</strong><br />1. gr.<br />6. gr. laganna orðast svo:<br />Próf skulu haldin.</p><p>2. gr.<br />Lög þessi öðlast þegar gildi.</p>" + SIGNED)
    assert r.body == ("I. KAFLI Breyting á lögum um próf, nr. 73/1952.\n\n1. gr. 1. mgr.\n6. gr. laganna orðast svo:\nPróf skulu haldin.\n\n2. gr. 1. mgr.\nLög þessi öðlast þegar gildi.\n\n" + SIGNATURE)


def test_the_titles_of_unmarked_articles_and_paragraphs_that_are_bare_text():
    r = read(f'<body>{KNOWN}<span><div align="center">I. KAFLI<br /><b>Almenn ákvæði.</b><br />1. gr.<br /><i>Sjálfstjórn.</i><br /></div><!-- Tab -->Landið skiptist í sveitarfélög.<br /><!-- Tab -->Þau eru lögaðilar.<br /><br />'
             f'<div align="center">2. gr.<br /><i>Yfirstjórn.</i><br /></div>Ráðuneyti fer með málefnin.</span>{SIGNED}</body>')
    assert nums(r) == [(1, "Sjálfstjórn."), (2, "Yfirstjórn.")]
    assert "1. gr. 1. mgr.\nLandið skiptist í sveitarfélög.\n1. gr. 2. mgr.\nÞau eru lögaðilar." in r.body and "WP" not in r.body and "Tab" not in r.body


def test_an_article_number_quoted_in_an_amendment_is_not_an_article():
    r = read(KNOWN + "<p>1. gr.<br />Á eftir 7. gr. laganna kemur ný grein, svohljóðandi:<br />8. gr.<br />Prófdómari skal vera einn.</p><p>2. gr.<br />Lög þessi öðlast þegar gildi.</p>" + SIGNED)
    assert nums(r) == [(1, None), (2, None)] and "Prófdómari" in r.provisions[0]["text"]


def test_lettered_articles():
    r = read(KNOWN + "<p>1. gr.<br />Próf.</p><p>1. gr. a.<br />Aukapróf.</p><p>2. gr.<br />Lok.</p>" + SIGNED)
    assert [(p["num"], p.get("suffix")) for p in r.provisions] == [(1, None), (1, "a"), (2, None)]


def test_clauses_follow_the_paragraph_that_introduces_them():
    r = read(KNOWN + '<h3 class="article__title">1. gr.</h3><p>Eftirfarandi breytingar verða á 2. gr. laganna:</p><p>a.</p><p>Orðin „próf“ falla brott.</p><p>b.</p><p>5. mgr. orðast svo:</p><p>Próf skulu haldin.</p>'
             '<h3 class="article__title">2. gr.</h3><p>Merking orða er þessi:</p><p>1. Próf: Könnun.</p><p>2. Prófdómari: Sá sem dæmir.</p><p>Ráðherra setur reglugerð.</p>' + SIGNED)
    assert [s["text"] for s in r.provisions[0]["sub"]] == ["Eftirfarandi breytingar verða á 2. gr. laganna:\na. Orðin „próf“ falla brott.\nb. 5. mgr. orðast svo:\nPróf skulu haldin."]
    assert [s["text"] for s in r.provisions[1]["sub"]] == ["Merking orða er þessi:\n1. Próf: Könnun.\n2. Prófdómari: Sá sem dæmir.", "Ráðherra setur reglugerð."]


def test_the_date_line_set_as_the_name_of_the_last_article():
    r = read(KNOWN + '<h3 class="article__title">1. gr. <em class="article__name">Gjört á Bessastöðum, 23. desember 2011.</em></h3> Lög þessi öðlast þegar gildi. <p align="center"><strong>Ólafur Ragnar Grímsson.</strong><br />(L. S.)</p>',
             signed="2011-12-23T00:00:00.000Z", year=2011)
    assert r.body == "1. gr. 1. mgr.\nLög þessi öðlast þegar gildi.\n\nGjört á Bessastöðum, 23. desember 2011.\nÓlafur Ragnar Grímsson.\n(L. S.)"


def test_three_who_hold_the_presidents_powers_sign():
    r = read("<p>um próf.</p><p>HANDHAFAR VALDS FORSETA ÍSLANDS<br />samkvæmt 8. gr. stjórnarskrárinnar<br />forsætisráðherra, forseti Alþingis og forseti Hæstaréttar,<br /><em>gjöra kunnugt:</em> Alþingi hefur fallist á lög þessi og vér staðfest þau með samþykki voru:</p>"
             '<h3 class="article__title">1. gr.</h3><p>Próf.</p><p align="center"><em>Gjört í Reykjavík, 7. september 2011.</em></p><table class="layout"><tr><td>Jóhanna Sigurðardóttir.</td><td align="center"><strong>Ásta R. Jóhannesdóttir.</strong><br />(L. S.)</td>'
             '<td align="right">Ingibjörg Benediktsdóttir.</td></tr></table><p align="right"><em>Katrín Júlíusdóttir.</em></p>')
    assert r.body == "1. gr. 1. mgr.\nPróf.\n\nGjört í Reykjavík, 7. september 2011.\nJóhanna Sigurðardóttir.\nÁsta R. Jóhannesdóttir.\n(L. S.)\nIngibjörg Benediktsdóttir.\nKatrín Júlíusdóttir."
    assert r.preamble.startswith("HANDHAFAR VALDS") and r.preamble.endswith("með samþykki voru:")


def test_reasons_for_a_provisional_act_stay():
    why = "Forsætisráðherra hefur tjáð mér að brýna nauðsyn beri til að heimila próf. " + "Nemendur bíða þess að próf verði haldin og því má ekki dragast að setja reglur um þau. " * 3
    r = read(f'<p>FORSETI ÍSLANDS<br /><em>gjörir kunnugt:</em> {why}</p><p>Fyrir því eru hér með sett bráðabirgðalög samkvæmt 28. gr. stjórnarskrárinnar þannig:</p><h3 class="article__title">1. gr.</h3><p>Próf.</p>' + SIGNED, title="BRÁÐABIRGÐALÖG um próf.")
    assert r.kind == "Bráðabirgðalög" and "brýna nauðsyn" in r.body and "Fyrir því eru hér með sett" in r.body


def test_provisional_clauses_and_appendixes_keep_their_place():
    r = read(KNOWN + '<h3 class="article__title">1. gr.</h3><p>Próf.</p><h3 class="article__title article__title--provisional">Ákvæði til bráðabirgða.</h3><p align="center">I.</p><p>Fyrsta árið er ekkert próf.</p><p align="center">II.</p><p>Annað árið er eitt.</p>'
             + SIGNED.replace("<p align=\"center\"><strong>A deild", "<p>Fylgiskjal.</p><p>Samningur um próf milli Íslands og Noregs.</p><p align=\"center\"><strong>A deild"))
    assert "Ákvæði til bráðabirgða I. 1. mgr.\nFyrsta árið er ekkert próf." in r.body and "Ákvæði til bráðabirgða II. 1. mgr.\nAnnað árið er eitt." in r.body
    assert r.body.endswith(SIGNATURE + "\n\nFylgiskjal.\n\nSamningur um próf milli Íslands og Noregs.")


def test_a_notice_without_articles():
    r = read('<p>Samkvæmt tillögu forsætisráðherra er störfum þannig skipt:</p><p><strong>Jóhanna</strong> fer með forsætisráðuneytið.<br /><strong>Össur</strong> fer með utanríkisráðuneytið.</p><p class="Dags" align="center"><em>Forsætisráðuneytinu, 31. desember 2010.</em></p><p>F. h. r.</p><p>Bolli Þór Bollason.</p>',
             title="ÚRSKURÐUR um breytingu á forsetaúrskurði nr. 184 frá 31. desember 2011, um skiptingu starfa ráðherra.")
    assert r.kind == "Forsetaúrskurður" and r.provisions == []
    assert r.body == "Samkvæmt tillögu forsætisráðherra er störfum þannig skipt:\n\nJóhanna fer með forsætisráðuneytið.\n\nÖssur fer með utanríkisráðuneytið.\n\nForsætisráðuneytinu, 31. desember 2010.\nF. h. r.\nBolli Þór Bollason."


@pytest.mark.parametrize("raw, title", [
    ("SAFNALÖG.", "Safnalög"), ("LÖG Lög um breytingu á lögum nr. 55/1996, um tæknifrjóvgun, með síðari breytingum.", "Lög um breytingu á lögum nr. 55/1996, um tæknifrjóvgun, með síðari breytingum"),
    ("LÖG um breytingu á lögum nr. 13/2001, um leit, rannsóknir\r\nog vinnslu kolvetnis.", "Lög um breytingu á lögum nr. 13/2001, um leit, rannsóknir og vinnslu kolvetnis"), ("LÖG um landamerki o.fl.", "Lög um landamerki o.fl.")])
def test_titles(raw, title):
    assert web.title_of(raw) == title


def test_no_text_on_the_website():
    assert web.read(advert("<p>A deild - Útgáfud.: 2. janúar 2001</p>")) is None


def test_a_missing_article_is_noted():
    r = read(KNOWN + '<h3 class="article__title">1. gr.</h3><p>Próf.</p><h3 class="article__title">3. gr.</h3><p>Lok.</p>' + SIGNED)
    assert r.problems == ["grein 2 fannst ekki"]


def test_an_article_whose_text_follows_its_number_in_the_same_line():
    r = read(KNOWN + '<p>1. gr. Við 3. mgr. 36. gr. laganna bætist nýr málsliður, svohljóðandi: Próf.</p><p>4. gr. laganna fellur brott.</p><p>2. gr.Stjórnsýsla.</p><p>Ráðherra sér um próf.</p><p align="center">3. gr.</p><p>Lok.</p>' + SIGNED)
    assert nums(r) == [(1, None), (2, "Stjórnsýsla."), (3, None)]
    assert r.provisions[0]["text"] == "Við 3. mgr. 36. gr. laganna bætist nýr málsliður, svohljóðandi: Próf. 4. gr. laganna fellur brott."


def test_the_websites_own_words_at_the_top_go():
    r = read("<p>Sé munur á uppsetningu texta hér að neðan og í PDF skjali gildir PDF skjalið.</p><p>95/2008</p><p>Nr. 95/2008</p><p align='center'>12. júní 2008</p><p>LÖG</p>" + KNOWN + '<h3 class="article__title">1. gr.</h3><p>Próf.</p>' + SIGNED)
    assert r.body.startswith("1. gr. 1. mgr.\nPróf.") and r.preamble.startswith("FORSETI")


@pytest.mark.parametrize("end, wanted", [
    ("<p>Gjört á Bessastöðum, 28. febrúar 2007. Ólafur Ragnar Grímsson.(L. S.)</p><p>Árni M. Mathiesen.</p>", "Gjört á Bessastöðum, 28. febrúar 2007. Ólafur Ragnar Grímsson.(L. S.)\nÁrni M. Mathiesen."),
    ("<p>Dómsmála- og mannréttindaráðuneytinu, 16. mars 2010.</p><p>Ragna Árnadóttir.</p>", "Dómsmála- og mannréttindaráðuneytinu, 16. mars 2010.\nRagna Árnadóttir."),
    ("<p><strong>Ólafur Ragnar Grímsson.</strong><br />(L. S.)</p><p><em>Katrín Júlíusdóttir.</em></p>", "Ólafur Ragnar Grímsson.\n(L. S.)\nKatrín Júlíusdóttir."),
    ("<p>Jóhanna Sigurðardóttir.</p><p>Ásta R. Jóhannesdóttir.</p><p>(L. S.)</p><p>Ingibjörg Benediktsdóttir.</p>", "Jóhanna Sigurðardóttir.\nÁsta R. Jóhannesdóttir.\n(L. S.)\nIngibjörg Benediktsdóttir."),
    ("<p>F. h. r.</p><p>Maríanna Jónasdóttir.</p>", "F. h. r.\nMaríanna Jónasdóttir.")])
def test_signatures_that_are_set_in_other_ways(end, wanted):
    r = read(KNOWN + '<h3 class="article__title">1. gr.</h3><p>Lög þessi öðlast þegar gildi.</p>' + end)
    assert r.body == "1. gr. 1. mgr.\nLög þessi öðlast þegar gildi.\n\n" + wanted


def test_a_chapter_named_in_an_amendment_is_not_a_chapter():
    r = read(KNOWN + "<p>1. gr.<br />I. kafli laganna, er hefur fyrirsögnina Próf, orðast svo:<br />a. (1. gr.)<br /><strong>Heiti.</strong><br />Sjóðurinn heitir Prófasjóður.</p><p>2. gr.<br />Lok.</p>" + SIGNED)
    assert r.provisions[0]["text"].startswith("I. kafli laganna, er hefur fyrirsögnina Próf, orðast svo:\na. (1. gr.)") and "Prófasjóður" in r.provisions[0]["text"]


def test_numbered_provisional_clauses_with_names():
    r = read(KNOWN + "<p>1. gr.<br />Próf.</p><p><strong>Ákvæði til bráðabirgða.</strong></p><p><strong>I.</strong><br /><strong>Fyrsta prófið.</strong><br />Það er munnlegt.</p><p><strong>II.</strong><br />Ekkert próf.</p>"
             "<p><strong>Gjört á Bessastöðum, 1. febrúar 2006. Ólafur Ragnar Grímsson.</strong><br />(L. S.)</p>")
    assert r.body == ("1. gr. 1. mgr.\nPróf.\n\nÁkvæði til bráðabirgða I. Fyrsta prófið.\nÁkvæði til bráðabirgða I. 1. mgr.\nÞað er munnlegt.\n\nÁkvæði til bráðabirgða II. 1. mgr.\nEkkert próf.\n\n"
                      "Gjört á Bessastöðum, 1. febrúar 2006. Ólafur Ragnar Grímsson.\n(L. S.)")


def test_the_date_printed_in_the_act_outranks_the_websites():
    r = read(KNOWN + '<h3 class="article__title">1. gr.</h3><p>Próf.</p>' + SIGNED, signed="2005-12-22T00:00:00.000Z")
    assert r.date == date(2005, 12, 19) and r.problems == ["dagsetning: 19.12.2005 í textanum, 22.12.2005 á vefnum"]


def test_a_misprinted_article_number_in_a_heading_and_dots_in_place_of_text():
    r = read(KNOWN + '<p>1. gr.</p><p>Próf.</p><p align="center">2. hr.</p><p><em>Lok.</em></p><p>Þau eru öll.</p><p>3. gr.</p><p>…</p><p>4. gr.</p><p>Gildi.</p>' + SIGNED)
    assert nums(r) == [(1, None), (2, "Lok."), (3, None), (4, None)] and r.provisions[2]["text"] == "…"


def test_text_set_as_the_name_of_an_article_that_has_no_other():
    r = read(KNOWN + '<h3 class="article__title">1. gr. <em class="article__name">Í stað orðsins „próf“ í 1. mgr. 4. gr. laganna kemur: könnun.</em></h3><h2 class="chapter__title">II. KAFLI <em class="chapter__name">Lok.</em></h2><h3 class="article__title">2. gr. <em class="article__name">Gildistaka.</em></h3><p>Lok.</p>' + SIGNED)
    assert nums(r) == [(1, None), (2, "Gildistaka.")] and r.provisions[0]["text"].startswith("Í stað orðsins")


@pytest.mark.parametrize("printed", ["19. desember 2004.", "19. júní 2005."])
def test_a_misprinted_year_or_month_does_not_move_an_act(printed):
    r = read(KNOWN + '<h3 class="article__title">1. gr.</h3><p>Próf.</p>' + SIGNED.replace("19. desember 2005.", printed), signed="2005-12-19T00:00:00.000Z")
    assert r.date == date(2005, 12, 19)


def test_an_article_whose_number_lost_its_full_stop():
    r = read(KNOWN + '<h3 class="article__title">1. gr.</h3><p>Próf.</p><p align="center">2 gr.</p><p>Þau skulu vera 3 gr. að þyngd.</p><h3 class="article__title">3. gr.</h3><p>Gildi.</p>' + SIGNED)
    assert nums(r) == [(1, None), (2, None), (3, None)] and r.problems == []


@pytest.mark.parametrize("heading, day", [("Nr. 5 22. desember 2005", 22), ("Nr. 5 19. desember 2005", 19), ("Nr. 5 21. desember 2005", 21), ("Nr. 6 22. desember 2005", 19), ("", 19)])
def test_the_heading_of_the_pdf_settles_which_date_is_right(tmp_path, heading, day):
    """2020/32: the text on the website says 15 April, the gazette itself 30 April; 2011/80: the website 16 June, the gazette 21 June."""
    path = pdf(tmp_path, [(100, 100, heading or "Lög"), (100, 200, "Gjört á Bessastöðum, 1. desember 2005.")])
    r = web.read(advert(KNOWN + '<h3 class="article__title">1. gr.</h3><p>Próf.</p>' + SIGNED, signed="2005-12-22T00:00:00.000Z"), path)
    assert r.date == date(2005, 12, day)
    assert r.problems == ["dagsetning: 19.12.2005 í textanum, 22.12.2005 á vefnum" + (f", {day}.12.2005 í PDF-skjalinu" if heading.startswith("Nr. 5") else "")]


SHORT = KNOWN + '<h3 class="article__title">1. gr.</h3><p>Samninginn, sem prentaður er sem fylgiskjal, má staðfesta.</p>' + SIGNED
ANNEX = [(100, 60, "Nr. 5 19. desember 2005"), (100, 200, "Fylgiskjal."), (200, 240, "Samningur um próf."), (100, 280, "Aðildarríkin, sem telja að halda beri próf á hverju ári í öllum skóla-"),
         (100, 292, "deildum landsins og að þau skuli vera skrifleg, hafa orðið ásátt um þetta:"), (100, 330, "1. gr."), (100, 370, "Hvert aðildarríki skal sjá til þess að prófin séu haldin á réttum tíma og í réttu húsi."),
         (100, 410, "Prófin skulu metin af þeim sem til þess eru bærir að lögum hvers aðildarríkis um sig."), (100, 640, "__________"), (100, 670, "Nr. 5"), (100, 700, "A-deild – Útgáfud.: 29. desember 2005")]
PRINTED = [(100, 60, "Nr. 5 19. desember 2005"), (100, 200, "Samninginn, sem prentaður er sem fylgiskjal, má staðfesta."), (200, 300, "Gjört á Bessastöðum, 19. desember 2005."), (200, 330, "Ólafur Ragnar Grímsson.")]


def test_an_annex_that_only_the_pdf_has_is_read_from_there(tmp_path):
    """Laws that give a convention force: the website ends with the signatures."""
    r = web.read(advert(SHORT), pdf(tmp_path, PRINTED, ANNEX))
    assert r.body.endswith("Björn Bjarnason.\n\nFylgiskjal.\nSamningur um próf.\nAðildarríkin, sem telja að halda beri próf á hverju ári í öllum skóladeildum landsins og að þau skuli vera skrifleg, "
                           "hafa orðið ásátt um þetta:\n1. gr.\nHvert aðildarríki skal sjá til þess að prófin séu haldin á réttum tíma og í réttu húsi.\n"
                           "Prófin skulu metin af þeim sem til þess eru bærir að lögum hvers aðildarríkis um sig.")
    assert nums(r) == [(1, None)] and r.problems == ["fylgiskjal er lesið úr PDF-skjalinu"]


def test_an_annex_the_website_has_is_not_taken_twice(tmp_path):
    html = SHORT + "".join(f"<p>{x[2]}</p>" for x in ANNEX[1:3]) + "<p>Aðildarríkin, sem telja að halda beri próf á hverju ári í öllum skóladeildum landsins og að þau skuli vera skrifleg, hafa orðið ásátt um þetta:</p>" + "".join(f"<p>{x[2]}</p>" for x in ANNEX[5:8])
    r = web.read(advert(html), pdf(tmp_path, PRINTED, ANNEX))
    assert r.body.count("Hvert aðildarríki skal") == 1 and r.problems == []


def test_an_annex_in_two_columns_is_only_noted(tmp_path):
    """The lines of the columns run together, so the words would be there but not the sentences."""
    column = [(x, y + dy, f"Orð {y} sem standa í dálki {i}.") for i, x in ((1, 100), (2, 310)) for y in range(300, 700, 50) for dy in (0, 11)]
    r = web.read(advert(SHORT), pdf(tmp_path, PRINTED, [*ANNEX[:3], *column]))
    assert r.body.endswith("Björn Bjarnason.") and r.problems == ["hluti textans er aðeins í PDF-skjalinu"]


# ── the years when the website has only the PDF (2001–2005) ──────────────────

def pdf(tmp_path, *pages):
    """Lines (x, y, text) on pages; a line with "|" for spaces is set as separate words close together."""
    doc = fitz.open()
    for page in pages:
        p = doc.new_page(width=595, height=842)
        for x, y, text in page:
            for word in text.split("|"):
                p.insert_text((x, y), word, fontsize=10, fontname="tiro")
                if "|" in text:
                    x = p.get_text("rawdict")["blocks"][-1]["lines"][-1]["spans"][-1]["chars"][-1]["bbox"][2] + 1.4
    doc.save(tmp_path / "a.pdf")
    return tmp_path / "a.pdf"


ACT = [(285, 140, "LÖG"), (240, 155, "um próf í skólum."), (100, 180, "FORSETI ÍSLANDS"), (100, 192, "gjörir kunnugt: Alþingi hefur fallist á lög þessi og ég staðfest þau með samþykki mínu:"), (285, 215, "1. gr."),
       (114, 228, "Próf|skulu|haldin|á|hverju|vori|í|öllum|skólum|landsins,|sbr. þó það sem segir í reglugerð ráðherra þar"), (100, 240, "um, og skulu úrlausnir geymdar í skólanum."), (285, 262, "2. gr."), (114, 275, "Lög þessi öðlast þegar gildi."),
       (230, 300, "Gjört á Bessastöðum, 12. mars 2002."), (240, 315, "Ólafur Ragnar Grímsson."), (420, 330, "Björn Bjarnason.")]


def test_words_set_so_tight_that_the_pdf_has_no_space_between_them(tmp_path):
    assert [w[4] for w in web.words_of(pdf(tmp_path, [(100, 200, "Próf|skulu|haldin,|sbr. lög")]))[0]] == ["Próf", "skulu", "haldin,", "sbr.", "lög"]


def test_an_act_from_its_pdf(tmp_path):
    a = advert("<p>A deild - Útgáfud.: 20. mars 2002</p>", title="LÖG um próf í skólum.", number=5, year=2002, signed="2002-03-12T00:00:00.000Z")
    r = web.read_pdf(a, pdf(tmp_path, ACT))
    assert (r.title, r.kind, r.date) == ("Lög um próf í skólum", "Lög", date(2002, 3, 12)) and r.problems == []
    assert r.body == ("1. gr. 1. mgr.\nPróf skulu haldin á hverju vori í öllum skólum landsins, sbr. þó það sem segir í reglugerð ráðherra þar um, og skulu úrlausnir geymdar í skólanum.\n\n"
                      "2. gr. 1. mgr.\nLög þessi öðlast þegar gildi.\n\nGjört á Bessastöðum, 12. mars 2002.\nÓlafur Ragnar Grímsson.\nBjörn Bjarnason.")
    assert r.preamble.startswith("FORSETI ÍSLANDS gjörir kunnugt:")


def test_the_pdf_of_another_act(tmp_path):
    a = advert("", title="LÖG um veitingu ríkisborgararéttar.", number=158, year=2002, signed="2002-12-20T00:00:00.000Z")
    assert web.read_pdf(a, pdf(tmp_path, [(270, 140, "FJÁRLÖG"), (250, 155, "fyrir árið 2002."), *ACT[2:]])) is None


def test_a_heading_set_twice_over_itself_counts_once(tmp_path):
    """In the spring of 2003 a second heading in larger type lies over the printed one."""
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((270, 180), "Lög", fontsize=30, fontname="tibo")
    p.insert_text((200, 210), "um próf í skólum.", fontsize=12, fontname="tibo")
    p.insert_text((280, 145), "LÖG", fontsize=16, fontname="tiro")
    p.insert_text((230, 164), "um próf í skólum.", fontsize=10.7, fontname="tibo")
    p.insert_text((100, 214), "samkvæmt 8. gr. stjórnarskrárinnar", fontsize=9.6, fontname="tiro")
    p.insert_text((400, 760), "Gutenberg", fontsize=8, fontname="tiro")
    doc.save(tmp_path / "a.pdf")
    assert " ".join(w[4] for w in web.words_of(tmp_path / "a.pdf")[0]) == "LÖG um próf í skólum. samkvæmt 8. gr. stjórnarskrárinnar"


@pytest.mark.parametrize("read_as, word", [("2\x013", "2/3"), ("250\x01C", "250°C"), ("360\x01", "360°"), ("37,8\x01C.", "37,8°C."), ("23.\x0125.", "23.–25."), ("\x01kjarnar", "kjarnar"), ("spuna\x01,", "spuna,"), ("orð", "orð")])
def test_signs_the_pdfs_have_lost(read_as, word):
    assert web.signs(read_as) == word


def test_lists_that_the_page_itself_numbers():
    r = read(KNOWN + '<h3 class="article__title">1. gr.</h3><p>Merking orða er sem hér segir:</p><ol><li><em>Próf:</em> Könnun, sbr. 2. tölul.</li><li><p><em>Prófdómari:</em>Sá sem uppfyllir eitt skilyrða:</p><ol type="a"><li>dæmir próf,</li><li>semur þau.</li></ol></li></ol>'
             '<p>Ráðherra setur reglugerð.</p><h3 class="article__title">2. gr.</h3><p>Eftirfarandi breytingar verða á lögunum:</p><ol type="a"><li value="3">C-liður orðast svo:<br />1. gr.</li><li>D-liður fellur brott.</li></ol><ol type="i"><li>Fyrst.</li><li>Svo.</li></ol>' + SIGNED)
    assert [s["text"] for s in r.provisions[0]["sub"]] == ["Merking orða er sem hér segir:\n1. Próf: Könnun, sbr. 2. tölul.\n2. Prófdómari: Sá sem uppfyllir eitt skilyrða:\na. dæmir próf,\nb. semur þau.", "Ráðherra setur reglugerð."]
    assert [s["text"] for s in r.provisions[1]["sub"]] == ["Eftirfarandi breytingar verða á lögunum:\nc. C-liður orðast svo:\n1. gr.\nd. D-liður fellur brott.\ni. Fyrst.\nii. Svo."]
    assert nums(r) == [(1, None), (2, None)]


def test_nothing_is_lost_that_stands_in_a_list_outside_its_items():
    r = read(KNOWN + '<h3 class="article__title">1. gr.</h3><p>Þetta breytist:</p><ol type="a"><li>Fyrst.</li><ol><li>Undir því.</li></ol><p>Laust mál.</p><li>Svo.</li></ol>' + SIGNED)
    assert r.provisions[0]["text"] == "Þetta breytist:\na. Fyrst.\n1. Undir því.\nLaust mál.\nb. Svo."
