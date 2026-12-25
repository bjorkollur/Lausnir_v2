"""Alþingi's preparatory works: catalogue, PDF layout, metadata and links."""
from collections import Counter
from datetime import date
from types import SimpleNamespace

import fitz
import pytest

from engine.config.sources import get_config
from engine.processors.althingi_links import althingi_edges, both_ways
from engine.processors.althingi_parser import (
    Row, _despace, _glyph_fonts, _join, _mark_notes, _page_pieces, _structure, _unreadable_fonts, amended_acts, match_act, parse_case, parse_skjal_case, parse_thingskjal,
)
from engine.processors.renderer import _thingskjal_body, to_markdown, to_urlausn, verdict_filename
from scripts.fetch_althingi import (
    Skjal, bill_cases, case_documents, is_final, kind, names_a_case, parse_skjol, wanted,
)
from scripts.import_althingi import adopted_document, summary_text

SKJOL = """
<?xml version="1.0" encoding="UTF-8"?>
<þingskjöl>
<þingskjal skjalsnúmer='622' þingnúmer='148'><útbýting>2018-03-22 20:26</útbýting>
<skjalategund>frumvarp</skjalategund><uppprentun>2</uppprentun>
<slóð><pdf>http://www.althingi.is/altext/pdf/148/s/0622.pdf</pdf></slóð></þingskjal>
<þingskjal skjalsnúmer='623' þingnúmer='148'><útbýting>2018-03-22</útbýting>
<skjalategund>svar</skjalategund><slóð></slóð></þingskjal>
<þingskjal skjalsnúmer='1241' þingnúmer='148'><útbýting>2018-06-22</útbýting>
<skjalategund>nefndarálit</skjalategund><slóð></slóð></þingskjal>
</þingskjöl>""".encode()

MAL = """
<?xml version="1.0" encoding="UTF-8"?>
<þingmál><mál málsnúmer='432' þingnúmer='153'><málsheiti>skattar og gjöld</málsheiti>
<efnisgreining>kaupréttur o.fl.</efnisgreining><málstegund málstegund='l'><heiti>Frumvarp til laga</heiti></málstegund>
<staðamáls>Samþykkt sem lög frá Alþingi.</staðamáls></mál>
<breytingaráLögum><lögTilBreytinga ár='1988' númer='050'></lögTilBreytinga></breytingaráLögum>
<efnisflokkar><yfirflokkur id='3'><heiti>Hagstjórn</heiti><efnisflokkur id='8'><heiti>Skattar og tollar</heiti></efnisflokkur></yfirflokkur></efnisflokkar>
<þingskjöl><þingskjal skjalsnúmer='502'><útbýting>2022-11-15 14:42</útbýting><skjalategund>stjórnarfrumvarp</skjalategund></þingskjal>
<þingskjal skjalsnúmer='1857'><útbýting>2023-05-24 17:49</útbýting><skjalategund>lög í heild</skjalategund></þingskjal></þingskjöl>
<atkvæðagreiðslur><atkvæðagreiðsla><þingskjal skjalsnúmer='999'></þingskjal></atkvæðagreiðsla></atkvæðagreiðslur></þingmál>""".encode()


# ── Catalogue ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("t,expected", [
    ("stjórnarfrumvarp", "Frumvarp"), ("frumvarp nefndar", "Frumvarp"), ("frv. til. stjórnarsk.", "Frumvarp"),
    ("frumvarp eftir 2. umræðu", None), ("nál. með brtt.", "Nefndarálit"), ("frhnál. með frávt.", "Nefndarálit"),
    ("framhaldsnefndarálit", "Nefndarálit"), ("breytingartillaga", None), ("lög í heild", None), ("þáltill.", None),
])
def test_kind(t, expected):
    assert kind(t) == expected


def test_catalogue_leaves_out_other_types_and_what_robots_disallows():
    docs = parse_skjol(SKJOL)
    assert len(docs) == 3
    assert wanted(docs) == [Skjal(148, 622, "2018-03-22", "frumvarp",
                                  "https://www.althingi.is/altext/pdf/148/s/0622.pdf", 2)]
    assert docs[0].external_id == "148-0622"


def test_case_file():
    c = parse_case(MAL)
    assert (c.lthing, c.nr, c.title, c.subtitle, c.kind) == (153, 432, "skattar og gjöld", "kaupréttur o.fl.", "l")
    assert c.became_law and c.amends == ["50/1988"] and c.subjects == ["Skattar og tollar"]
    assert adopted_document(c) == (date(2023, 5, 24), 1857)
    assert case_documents(MAL) == {502, 1857}            # not the one named under a vote
    assert is_final(MAL)
    s = Skjal(153, 502, "2022-11-15", "stjórnarfrumvarp", None)
    assert summary_text("Frumvarp til laga um skatta.", s, c, "36/2023") == (
        "Frumvarp til laga um skatta. 432. mál á 153. löggjafarþingi: skattar og gjöld (kaupréttur o.fl.). "
        "Samþykkt sem lög nr. 36/2023.")


def test_damaged_act_number_is_left_out():
    c = parse_case(MAL.replace("<lögTilBreytinga ".encode(), "<lögTilBreytinga ár='1998' númer='.00'/><lögTilBreytinga ".encode()))
    assert c.amends == ["50/1988"] and c.amends_damaged and not parse_case(MAL).amends_damaged


def test_case_list_and_document_file():
    lst = "<málaskrá><mál málsnúmer='1'><málstegund málstegund='l'/></mál><mál málsnúmer='2'><málstegund málstegund='a'/></mál></málaskrá>"
    assert bill_cases(lst.encode()) == [1]
    own = "<þingskjal><þingskjal skjalsnúmer='5'/><málalisti><mál málsnúmer='12'><málsheiti>áætlun</málsheiti></mál></málalisti></þingskjal>"
    assert parse_skjal_case(own.encode()) == (12, "áætlun")


# ── Text ───────────────────────────────────────────────────────────────────────

def _pdf(lines: list[tuple]) -> bytes:
    """lines: (x, y, text[, font[, size]]) on an A4 page."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    for x, y, t, *rest in lines:
        page.insert_text((x, y), t, fontname=rest[0] if rest else "tiro", fontsize=rest[1] if len(rest) > 1 else 10.6,
                         encoding=fitz.TEXT_ENCODING_LATIN)
    return doc.tobytes()


FULL = "Hér er heil lína af texta sem nær alla leið út að hægri spássíu síðunnar og fyllir a"
_MIDDLE = 235.0            # FULL is 340 pt wide in the test font


def _centre(y, t, font="tiro", size=10.6):
    return (_MIDDLE - fitz.get_text_length(t, fontname=font, fontsize=size) / 2, y, t, font, size)


def test_layout_gives_paragraphs_headings_lists_and_whole_words():
    pdf = _pdf([
        (65, 60, "148. löggjafarþing 2018.", "tibo"), (65, 73, "Þingskjal 622 - 438. mál."),
        _centre(110, "Frumvarp til laga", "tibo", 16), _centre(130, "um breytingu á lögum um virðisaukaskatt, nr. 50/1988.", "tibo"),
        _centre(160, "1. gr."), _centre(172, "Gildissvið.", "tiit"),
        (78, 185, FULL), (65, 197, FULL + "-"), (65, 209, "skatts og meira."),
        (78, 221, "Við bætist:"), (70, 233, "a. fyrri liður,"), (70, 245, "b. seinni liður."),
        _centre(270, "Um 1. gr."), (78, 285, FULL), *((65, 297 + 12 * i, FULL) for i in range(6)), (65, 380, "Lokaorð."),
    ])
    p = parse_thingskjal(pdf)
    assert p.case_nr == 438 and not p.scanned
    assert p.title == "Frumvarp til laga um breytingu á lögum um virðisaukaskatt, nr. 50/1988."
    blocks = p.text.split("\n\n")
    assert f"## {p.title}" in blocks
    assert "## 1. gr. Gildissvið." in blocks and "## Um 1. gr." in blocks
    assert f"{FULL} {FULL}skatts og meira." in blocks
    assert "Við bætist:\na. fyrri liður,\nb. seinni liður." in blocks


def test_figures_keep_their_columns_but_signatures_do_not():
    table = [(65, 60 + 12 * i, FULL) for i in range(6)]
    for i, (a, b, c) in enumerate([("Liður", "2017", "2018"), ("Tekjur", "10", "1.200"), ("Gjöld", "7", "900")]):
        table += [(65, 150 + 12 * i, a), (250, 150 + 12 * i, b), (350, 150 + 12 * i, c)]
    text = parse_thingskjal(_pdf(table)).text
    assert "```\nLiður" in text and "1.200" in text
    names = [(65, 60 + 12 * i, FULL) for i in range(6)] + [(65, 150, "Jón Jónsson,"), (300, 150, "Anna Önnudóttir.")]
    assert "```" not in parse_thingskjal(_pdf(names)).text


def test_letter_spaced_heading_and_compound_hyphen():
    assert _despace("G r e i n a r g e r ð .") == "Greinargerð."
    assert _despace("A t h u g a s e m d i r  v i ð  l a g a f r u m v a r p  þ e t t a .") == "Athugasemdir við lagafrumvarp þetta."
    assert _despace("a og b eru í 1. gr.") == "a og b eru í 1. gr."
    assert _join(["EES-samn-", "ingsins"]) == "EES-samningsins"
    assert _join(["ríkis-", "og sveitarfélaga"]) == "ríkis- og sveitarfélaga"


def test_amended_acts_come_from_title_and_headings_before_the_notes():
    title = "Frumvarp til laga um breytingu á lögum nr. 38 15. maí 1990, um stjórn fiskveiða, sbr. lög nr. 1/1995."
    text = "## I. KAFLI Lög um útlendinga, nr. 96/2002.\n\nSamkvæmt lögum nr. 5/2000.\n\n## Greinargerð.\n\n## Um lög nr. 7/2001."
    assert amended_acts(title, text) == ["38/1990", "96/2002"]


# ── The act a bill became ──────────────────────────────────────────────────────

ACTS = [("102/2007", date(2007, 6, 6), "LÖG um breytingu á lögum um þingsköp Alþingis, nr. 55/1991, með síðari breytingum."),
        ("108/2007", date(2007, 6, 27), "LÖG um verðbréfaviðskipti."), ("9/2012", date(2012, 2, 1), "LÖG um verðbréfaviðskipti.")]


def test_match_act():
    assert match_act("Frumvarp til laga um verðbréfaviðskipti.", date(2007, 6, 13), ACTS) == "108/2007"
    assert match_act("Frumvarp til laga um breytingu á lögum um þingsköp Alþingis, nr. 55/1991 (nefndir).",
                     date(2007, 6, 5), ACTS) == "102/2007"
    budget = [("1/2027", date(2027, 1, 2), "FJÁRLÖG fyrir árið 2027.")]
    assert match_act("Frumvarp til fjárlaga fyrir árið 2027", date(2026, 12, 22), budget) == "1/2027"
    epidemic = [("40/2026", date(2026, 5, 20), "SÓTTVARNALÖG.")]
    assert match_act("Frumvarp til sóttvarnalaga.", date(2026, 5, 12), epidemic) == "40/2026"
    assert match_act("Frumvarp til laga um kauphallir.", date(2007, 6, 13), ACTS) is None
    twice = ACTS + [("109/2007", date(2007, 6, 28), "LÖG um verðbréfaviðskipti.")]
    assert match_act("Frumvarp til laga um verðbréfaviðskipti.", date(2007, 6, 13), twice) is None
    tax = [("1/2010", date(2010, 3, 1), "LÖG um breytingu á lögum um tekjuskatt, nr. 90/2003 (kyrrsetning eigna)."),
           ("2/2010", date(2010, 3, 5), "LÖG um breytingu á lögum um tekjuskatt, nr. 90/2003 (barnabætur).")]
    assert match_act("Frumvarp til laga um breytingu á lögum um tekjuskatt, nr. 90/2003 (barnabætur).",
                     date(2010, 3, 1), tax) == "2/2010"


def test_links():
    docs = [dict(id="b", verdict_type="Frumvarp", lthing=134, case_nr=7, act="108/2007", amends=["108/2007", "55/1991", "1/1900"]),
            dict(id="n", verdict_type="Nefndarálit", lthing=134, case_nr=7, act="108/2007", amends=[]),
            dict(id="x", verdict_type="Nefndarálit", lthing=135, case_nr=7, act=None, amends=None)]
    edges = althingi_edges(docs, {"108/2007": "L108", "55/1991": "L55"})
    assert edges == {("b", "L108", "enacted_as"), ("b", "L55", "proposes_change"), ("n", "b", "opinion_on")}
    assert ("L108", "b", "enacted_from") in both_ways(edges)


# ── Citation and markdown ──────────────────────────────────────────────────────

def test_citation_and_markdown():
    cfg = get_config("logskyringargogn")
    doc = SimpleNamespace(url="https://www.althingi.is/altext/148/s/0622.html", case_number="622/148", court="Þskj.",
                          verdict_type="Frumvarp", document_date=date(2018, 3, 22), keywords=["Skattar og tollar"],
                          summary="Reifun.", body_text="## Frumvarp til laga um x.\n\nTexti.", lower_body_text=None,
                          plaintiffs=None, defendants=None, external_id="148-0622", provisions=None)
    assert to_urlausn(doc, cfg) == "Þskj. 622/148 22. mars 2018 – Frumvarp"
    assert verdict_filename(doc, cfg) == "Thskj_622-148_22-03-2018"
    md = to_markdown(doc, cfg)
    assert "# Frumvarp, þskj. 622/148\n" in md and md.count("## Frumvarp til laga") == 1


def test_markdown_does_not_turn_articles_into_list_items():
    body = "3. gr. laganna orðast svo:\na. fyrri,\nb. seinni.\n\n1. Fyrsti liður.\n\n```\n3. x   1\n4. y   2\n```"
    assert _thingskjal_body(body) == (
        "3\\. gr. laganna orðast svo:  \na. fyrri,  \nb. seinni.\n\n1. Fyrsti liður.\n\n```\n3. x   1\n4. y   2\n```")


def _rows(*lines, size=10.6):
    """Rows of one page with margins 65–456: (x0, x1, text, **changes)."""
    out = []
    for i, (x0, x1, text, *rest) in enumerate(lines):
        r = Row([(x0, x1, text)], 100 + 12.0 * i, 0, size, False, False, 65.0, 456.0)
        for k, v in (rest[0] if rest else {}).items():
            setattr(r, k, v)
        out.append(r)
    return out


def _text(rows):
    return _structure(rows, 10.6, Counter())[0]


def test_word_broken_between_lines_stays_whole_whatever_the_indent_or_typeface():
    assert _text(_rows((86, 456, "Mikilvægir innviðir í skilningi laga um öryggi mikilvægra inn-"),
                       (72, 424, "viða sem jafnframt teljast til aðila."))).endswith("mikilvægra innviða sem jafnframt teljast til aðila.")
    assert _text(_rows((78, 456, "Minni hlutinn leggur til að málinu verði vísað til ríkis-"),
                       (65, 131, "stjórnarinnar.", {"bold": True}))) == (
        "Minni hlutinn leggur til að málinu verði vísað til ríkisstjórnarinnar.")
    assert _text(_rows((78, 456, "Umsókn skal afgreidd skv. 1. og 2."), (78, 200, "mgr. 7. gr. laganna."))) == (
        "Umsókn skal afgreidd skv. 1. og 2. mgr. 7. gr. laganna.")


def test_paragraph_after_a_list_is_not_part_of_the_last_item():
    assert _text(_rows((71.5, 330, "3. Að fjalla um innviði."), (71.5, 330, "4. Að fjalla um fyrirmæli."),
                       (79.4, 456, "Ráðherranefnd skal hittast tvisvar á ári til að ræða málefni"),
                       (65, 275, "almannavarna."))) == (
        "3. Að fjalla um innviði.\n4. Að fjalla um fyrirmæli.\n\n"
        "Ráðherranefnd skal hittast tvisvar á ári til að ræða málefni almannavarna.")


def test_footnote_waits_until_the_paragraph_above_it_ends():
    rows = _rows((78, 456, "Þetta er umhugsunarverð þróun.¹ Og"), (65, 70, "1", {"size": 6.4}),
                 (65, 300, "Sjá álit í máli nr. 9722/2018.", {"size": 9.0}),
                 (65, 300, "þegar öllu er á botninn hvolft.", {"page": 1, "top": 60.0}))
    _mark_notes(rows[:3], 10.6)
    assert _text(rows) == ("Þetta er umhugsunarverð þróun.¹ Og þegar öllu er á botninn hvolft.\n\n"
                           "¹ Sjá álit í máli nr. 9722/2018.")


def test_bracketed_note_mark_of_eu_acts():
    rows = _rows((65, 256, "Rafeyrir er peningalegt verðmæti (¹) sem raf-", {"right": 256.0}),
                 (65, 200, "(¹) Stjtíð. EB C 317, bls. 7.", {"size": 8.0}),
                 (268, 400, "eyrisstofnun gefur út.", {"left": 268.0, "part": 2, "top": 80.0}))
    _mark_notes(rows[:2], 10.6)
    assert _text(rows) == ("Rafeyrir er peningalegt verðmæti (¹) sem rafeyrisstofnun gefur út.\n\n"
                           "(¹) Stjtíð. EB C 317, bls. 7.")


def test_glyph_numbers_are_read_as_letters_and_control_characters_dropped():
    def page(*spans):
        return {"blocks": [{"lines": [{"dir": (1.0, 0.0), "spans": [
            {"text": t, "font": f, "size": 10.6, "flags": 4, "bbox": (65, 90, 400, 101), "origin": (65, 100)}
            for f, t in spans]}]}]}
    p = page(("TNR", "O|JJMDIDUìLQJ\x03\x03èLQJVNMDO"), ("Other", "\x00Húsnæðisstuðningur og fleira"))
    assert _glyph_fonts([p]) == {"TNR"}
    assert [x.text for x in _page_pieces(p, {"TNR"})] == ["löggjafarþing  ðingskjal", "Húsnæðisstuðningur og fleira"]


def test_font_without_a_character_table_is_left_out():
    def page(*spans):
        return {"blocks": [{"lines": [{"dir": (1.0, 0.0), "spans": [
            {"text": t, "font": f, "size": 10.6, "flags": 4, "bbox": (65, 90, 400, 101), "origin": (65, 100)}
            for f, t in spans]}]}]}
    broken = "\x02\x10\x11\x03\x06\x1e\x0b\x1b\x12\x07\x03&!'\"\x0c\x04\x07\x06\x1e"
    p = page(("TNR", broken), ("TNR", "&\"!%$ #')("), ("Arial", "Frumvarp til\x00 lokafjárlaga"))
    assert _unreadable_fonts(p, set()) == {"TNR"}
    assert _unreadable_fonts(p, {"TNR"}) == set()                    # glyph numbers can be read
    assert [x.text for x in _page_pieces(p)] == ["Frumvarp til lokafjárlaga"]


def test_columns_are_read_one_after_the_other():
    left = "Dálkurinn til vinstri er línu nr. {:02d} í þessu"
    right = "Texti til hægri handar er lína nr. {:02d} í öðru"
    lines = [(65, 60, FULL), (65, 72, "Hér lýkur inngangi.")]
    lines += [(125, 110 + 11 * i, left.format(i), "tiro", 9) for i in range(12)]
    lines += [(305, 113.5 + 11 * i, right.format(i), "tiro", 9) for i in range(12)]        # not level with the left
    lines += [(294, 113.5 + 11 * 4, "4)", "tiro", 9)]
    text = parse_thingskjal(_pdf(lines)).text
    assert "nr. 00 í þessu Dálkurinn til vinstri er línu nr. 01" in text
    assert "nr. 10 í öðru Texti til hægri handar er lína nr. 11" in text
    assert " 4) Texti til hægri handar er lína nr. 04" in text
    assert text.index("Hér lýkur") < text.index("nr. 11 í þessu") < text.index("nr. 00 í öðru")


def test_a_few_lines_in_columns_follow_the_page_before():
    left, right = "Dálkurinn til vinstri er línu nr. {:02d} í þessu", "Texti til hægri handar er lína nr. {:02d} í öðru"
    doc = fitz.open()
    for n in (12, 3):
        page = doc.new_page(width=595, height=842)
        for i in range(n):
            for x, t in ((125, left), (305, right)):
                page.insert_text((x, 110 + 11 * i), t.format(i), fontname="tiro", fontsize=9, encoding=fitz.TEXT_ENCODING_LATIN)
    text = parse_thingskjal(doc.tobytes()).text
    assert text.count("nr. 00 í þessu Dálkurinn til vinstri er línu nr. 01") == 2


def test_a_table_with_uneven_line_ends_is_not_read_as_columns():
    cells = ["Endurbætur á þjóðhagsreikningum", "Frekari þróun á fyrirtækjaskrá ríkis", "Innleiðing á samræmdum gögnum"]
    lines = [(65, 60 + 12 * i, cells[i % 3] + " x" * (i % 5)) for i in range(12)]
    lines += [(310, 60 + 12 * i, "Hagstofa Íslands og ráðuneytið") for i in range(12)]
    text = parse_thingskjal(_pdf(lines)).text
    assert "Endurbætur á þjóðhagsreikningum Hagstofa Íslands og ráðuneytið" in " ".join(text.split())


def test_sideways_page_is_read_upright():
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((290, 50), "5", fontname="tiro", fontsize=10.6)
    for i, row in enumerate((("Sveitarfélag", "2004", "2005"), ("Snæfellsbær", "13,03%", "12,99%"), ("Dalabyggð", "13,00%", "12,80%"))):
        for y, cell in zip((780, 500, 400), row):
            page.insert_text((100 + 14 * i, y), cell, fontname="tiro", fontsize=9, rotate=90, encoding=fitz.TEXT_ENCODING_LATIN)
    text = parse_thingskjal(doc.tobytes()).text
    assert [ln.split() for ln in text.split("```")[1].strip().split("\n")] == [
        ["Sveitarfélag", "2004", "2005"], ["Snæfellsbær", "13,03%", "12,99%"], ["Dalabyggð", "13,00%", "12,80%"]]


def test_role_goes_with_the_name_it_is_printed_under():
    names = [(65, 60 + 12 * i, FULL) for i in range(6)] + [
        (65, 150, "Jón Jónsson,"), (200, 150, "Anna Önnudóttir,"), (330, 150, "Páll Pálsson."),
        (80, 162, "form."), (225, 162, "frsm.")]
    assert "Jón Jónsson, form. Anna Önnudóttir, frsm. Páll Pálsson." in parse_thingskjal(_pdf(names)).text


def test_reference_broken_between_lines_does_not_start_a_paragraph():
    assert _text(_rows((78, 456, "Ákvæðið er samhljóða 2. mgr."), (65, 300, "10. gr. gildandi laga."))) == (
        "Ákvæðið er samhljóða 2. mgr. 10. gr. gildandi laga.")
    assert _text(_rows((65, 456, "1. Reglugerð sem birt er í EES-viðbæti nr."), (65, 300, "20 frá 26. mars 2020."))) == (
        "1. Reglugerð sem birt er í EES-viðbæti nr. 20 frá 26. mars 2020.")
    # a new paragraph is indented
    assert _text(_rows((65, 456, "Um þetta vísast til 2. mgr."), (78, 300, "10. gr. laganna fellur brott."))).count("\n\n") == 1


def test_text_beside_a_label_runs_on_below_it():
    rows = _rows((65, 456, ""), (159, 456, "mikið svæðið er. Lægri gjaldskrá er fyrir dreifingu á orku til"), (159, 246, "hitunar húsa."))
    rows[0].cells = [(65, 120, "Verðjöfnun:"), (159, 456, "Hver rafveita jafnar verði óháð því hve umfangs-")]
    assert _text(rows) == ("Verðjöfnun: Hver rafveita jafnar verði óháð því hve umfangsmikið svæðið er. "
                           "Lægri gjaldskrá er fyrir dreifingu á orku til hitunar húsa.")


def test_running_head_of_the_budget_is_left_out():
    doc = fitz.open()
    for i in range(2):
        page = doc.new_page(width=595, height=842)
        if i:
            for x, t in ((65, "296"), (220, "Þingskjal 1"), (330, "Málefnasvið 06")):
                page.insert_text((x, 80), t, fontname="tiro", fontsize=10.6, encoding=fitz.TEXT_ENCODING_LATIN)
        for k in range(8):
            page.insert_text((65, 110 + 12 * k), FULL, fontname="tiro", fontsize=10.6, encoding=fitz.TEXT_ENCODING_LATIN)
    assert "Þingskjal" not in parse_thingskjal(doc.tobytes()).text


def test_empty_answers_are_not_taken_for_a_case_list():
    assert not names_a_case('<?xml version="1.0" encoding="UTF-8"?>\n<málaskrá>\n</málaskrá>'.encode())
    assert not names_a_case("<þingskjal><málalisti></málalisti></þingskjal>".encode())
    assert names_a_case("<málaskrá><mál málsnúmer='1'/></málaskrá>".encode())
