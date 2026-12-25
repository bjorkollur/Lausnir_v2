"""Rulings read out of the printed volumes (Hæstaréttardómar 1920–1998, Félagsdómur 1939–1999)."""
from __future__ import annotations

from engine.processors import domasafn as d


def L(x0, x1, text, page=10, y=None, h=10.0):
    L.y = (L.y + 12) if y is None else y
    return d.Line(page, x0, L.y, x1, h, text)


L.y = 0.0

NOISE = [[60, 40, 300, 10, "Texti á blaðsíðu"], [60, 52, 300, 10, "sem heldur áfram"]]


def _page(no):
    return [[170, 20, 190, 10, str(no)], *NOISE] if no else list(NOISE)


# ── lines ────────────────────────────────────────────────────────────────────

def test_words_on_a_slightly_turned_page_still_make_whole_lines():
    words = [(60 + 50 * i, 100 + 1.5 * i, 100 + 50 * i, 110 + 1.5 * i, w)
             for i, w in enumerate("Dómur bæjarþings Reykjavíkur frá 1962".split())]
    words += [(60, 114, 100, 124, "Næsta"), (110, 115.5, 150, 125.5, "lína")]
    assert [l[4] for l in d.to_lines(words)] == ["Dómur bæjarþings Reykjavíkur frá 1962", "Næsta lína"]


# ── printed page numbers ─────────────────────────────────────────────────────

def test_a_misread_page_number_follows_its_neighbours():
    pages = [_page(n) for n in (698, 699, 100, 701, 702, 703)]
    num, sure = d.number_pages(pages)
    assert num == [698, 699, 700, 701, 702, 703]
    assert sure == [True, True, False, True, True, True]


def test_pages_missing_from_the_scan_move_the_numbering_on():
    pages = [_page(n) for n in (1, 2, 3, 4, 5, 8, 9, 10, 11, 12)]
    assert d.number_pages(pages)[0] == [1, 2, 3, 4, 5, 8, 9, 10, 11, 12]


def test_the_printed_number_is_not_part_of_the_text():
    vol = {"file": "Hrd. 1964", "pages": [_page(n) for n in (1, 2, 3, 4, 5)]}
    got = d.printed_pages([vol])
    assert sorted(got) == [1, 2, 3, 4, 5]
    assert [l[4] for l in got[3].lines] == ["Texti á blaðsíðu", "sem heldur áfram"]
    assert (got[3].file, got[3].index) == ("Hrd. 1964", 2)


def test_the_first_page_of_the_next_volume_wins_over_blank_pages_at_the_end_of_the_last():
    first = {"file": "1. bindi", "pages": [_page(n) for n in (1, 2, 3, 4, 5)] + [[], []]}
    opening = [[60, 40, 300, 10, "Föstudaginn 4. maí 1984."], [60, 52, 300, 10, "Nr. 18/1984. Ákæruvaldið"]]
    second = {"file": "2. bindi", "pages": [[], opening] + [_page(n) for n in (7, 8, 9, 10, 11)]}
    got = d.printed_pages([first, second])
    assert (got[6].file, got[6].index) == ("2. bindi", 1)
    assert got[5].file == "1. bindi" and got[7].file == "2. bindi"


def test_a_blank_page_inside_a_volume_is_missing_rather_than_empty():
    vol = {"file": "x", "pages": [_page(1), _page(2), [], _page(4), _page(5), _page(6)]}
    assert sorted(d.printed_pages([vol])) == [1, 2, 4, 5, 6]


def test_a_garbled_page_number_is_dropped_too():
    pages = [_page(n) for n in (551, 552, 553, 554, 555, 556)]
    pages[2][0][4] = "öð3"
    assert [l[4] for l in d.printed_pages([{"file": "x", "pages": pages}])[553].lines] == ["Texti á blaðsíðu", "sem heldur áfram"]


def test_the_index_in_front_of_a_volume_is_not_a_page_of_rulings():
    first = {"file": "1. bindi", "pages": [_page(n) for n in (1, 2, 3, 4)] + [_page(None), _page(6)]}
    index = [[60, 40, 300, 10, "IV Nafnaskrá."], [60, 52, 300, 10, "Bls."]]
    second = {"file": "2. bindi", "pages": [index, index] + [_page(n) for n in (7, 8, 9, 10)]}
    assert d.printed_pages([first, second])[5].file == "1. bindi"


# ── cutting ──────────────────────────────────────────────────────────────────

def _row(id_, nr, day, p0, p1, own0=1, own1=1):
    return {"merkimidi_id": id_, "malsnr": [nr], "dagsetning": day, "bls_fremsta": f"1964:{p0}",
            "bls_seinasta": str(p1), "bls_einfari_fremsta": own0, "bls_einfari_seinasta": own1, "tegund": "dómur"}


def _pages(d_):
    return {n: d.Page("Hrd. 1964", n, [[60, 20 + 12 * i, 300, 10, t] for i, t in enumerate(ts)]) for n, ts in d_.items()}


def test_two_rulings_on_one_page_are_parted_at_the_date_line_of_the_second():
    pages = _pages({7: ["Föstudaginn 10. janúar 1964.", "Nr. 176/1962. Jón Jónsson", "gegn", "Páli Pálssyni.",
                        "Dómur Hæstaréttar.", "Málið er fellt niður.",
                        "Mánudaginn 13. janúar 1964.", "Nr. 3/1963. Ákæruvaldið", "gegn", "Pétri Péturssyni."],
                    8: ["Dómur Hæstaréttar.", "Ákærði er sýkn."]})
    a, b = d.cut_rulings(pages, [_row(1, "176/1962", "1964-01-10", 7, 7, 1, 0), _row(2, "3/1963", "1964-01-13", 7, 8, 0, 1)])
    assert (a.id, a.lines[-1].text, a.problems) == (1, "Málið er fellt niður.", [])
    assert (b.id, b.lines[0].text, b.lines[-1].text, b.problems) == (2, "Mánudaginn 13. janúar 1964.", "Ákærði er sýkn.", [])


def test_a_ruling_whose_number_was_misread_gets_the_unclaimed_heading():
    pages = _pages({7: ["Föstudaginn 10. janúar 1964.", "Nr. 176/1962. Jón Jónsson", "gegn", "Páli Pálssyni.", "Fellt niður.",
                        "Sama dag.", "Föstudaginn 10. janúar 1964.", "Nr. 8/19G3. Ákæruvaldið", "gegn", "Pétri Péturssyni."]})
    rows = [_row(1, "176/1962", "1964-01-10", 7, 7, 1, 0), _row(2, "3/1963", "1964-01-13", 7, 7, 0, 1)]
    a, b = d.cut_rulings(pages, rows)
    assert b.lines[0].text == "Föstudaginn 10. janúar 1964." and b.lines[1].text.startswith("Nr. 8/19G3")
    assert not b.problems


_DEFAULT = ["Föstudaginn 10. janúar 1964.", "{no}", "gegn", "Páli Pálssyni.", "Dómur Hæstaréttar.", "{text}"]


def _default(no, text):
    return [t.format(no=no, text=text) for t in _DEFAULT]


def test_the_ruling_that_runs_on_to_the_next_page_is_the_last_on_its_first_page():
    # Same day, same parties, both numbers misread: only the page numbers tell them apart.
    pages = _pages({7: _default("Nr. 18/1931. Jón Jónsson", "Fyrri.") + _default("Nr. 07/1954. Jón Jónsson", "Seinni."), 8: ["Framhald."]})
    rows = [_row(1, "57/1964", "1964-01-10", 7, 8, 0, 1), _row(2, "48/1964", "1964-01-10", 7, 7, 1, 0)]
    a, b = d.cut_rulings(pages, rows)
    assert (a.id, a.lines[-1].text) == (2, "Fyrri.") and (b.id, b.lines[-1].text) == (1, "Framhald.")
    assert not a.problems + b.problems


def test_a_number_printed_without_nr_is_recognised():
    pages = _pages({7: _default("43/1929. Jón Jónsson", "Fyrri.") + _default("87/1929. Jón Jónsson", "Seinni.")})
    rows = [_row(1, "87/1929", "1964-01-10", 7, 7), _row(2, "43/1929", "1964-01-10", 7, 7)]
    assert [(r.id, r.lines[-1].text) for r in d.cut_rulings(pages, rows)] == [(2, "Fyrri."), (1, "Seinni.")]


def test_two_rulings_printed_with_the_same_number_get_a_heading_each():
    pages = _pages({7: _default("Nr. 161/1955. Jón Jónsson", "Fyrri.") + _default("Nr. 161/1955. Ásbjörn Ásbjörnsson", "Seinni.")})
    rows = [_row(1, "161/1955", "1964-01-10", 7, 7), _row(2, "161/1955", "1964-01-10", 7, 7)]
    assert [r.lines[-1].text for r in d.cut_rulings(pages, rows)] == ["Fyrri.", "Seinni."]


def test_a_misread_weekday_still_begins_a_ruling():
    pages = _pages({7: ["Eldri dómur endar hér."] + ["Flnmludaginn 20. júni 1964.", "Nr. 5 1940. Jón Jónsson", "segn", "Páli Pálssyni."]})
    r, = d.cut_rulings(pages, [_row(1, "5/1940", "1964-06-20", 7, 7, 0, 1)])
    assert r.lines[0].text.startswith("Flnmludaginn") and not r.problems


def test_date_lines_as_the_scanner_wrote_them():
    for t in ("Fimmtudaginn $. júní 1997.", "Mánudagurinn 30. október 1972.", "Föstudaginn |. nóvember 1991.", "Laugardaginn “7. jan. 1928."):
        assert d._DATE_LINE.match(t), t
    assert not d._DATE_LINE.match("Föstudaginn eftir kom hann heim")


def test_an_extract_from_the_courts_register_begins_a_ruling_too():
    pages = _pages({7: _default("Nr. 1/1964. Jón Jónsson", "Fyrri.") + ["Miðvikudaginn 30. september 1964.",
                       "Ár 1964, miðvikudaginn 30. september komu hæstaréttardómar-", "arnir saman í dómhúsi Hæstaréttar."],
                    8: ["nr. 2/1964. Ákæruvaldið", "gegn", "Jóni."]})
    a, b = d.cut_rulings(pages, [_row(1, "1/1964", "1964-01-10", 7, 7), _row(2, "2/1964", "1964-09-30", 7, 8)])
    assert (a.problems, b.problems) == ([], []) and a.lines[-1].text == "Fyrri."
    assert b.lines[0].text.startswith("Miðvikudaginn 30.")


def test_a_heading_quoted_in_the_reasons_does_not_unseat_the_real_one():
    pages = _pages({7: _default("Nr. 1/1964. Jón Jónsson", "Fyrri.") + ["Mánudaginn 6. janúar 1964.", "Nr. 9/1960. Páll", "gegn", "Jóni."], 8: ["Lok."]})
    r, = d.cut_rulings(pages, [_row(1, "1/1964", "1964-01-10", 7, 8)])
    assert r.lines[1].text == "Nr. 1/1964. Jón Jónsson" and r.lines[-1].text == "Lok." and not r.problems


def test_a_ruling_ends_at_a_heading_that_the_list_does_not_know():
    pages = _pages({7: _default("Nr. 1/1964. Jón Jónsson", "Fyrri.") + _default("Nr. 2/1964. Ásbjörn Ásbjörnsson", "Seinni.")})
    r, = d.cut_rulings(pages, [_row(1, "1/1964", "1964-01-10", 7, 7, 1, 0)])
    assert r.lines[-1].text == "Fyrri." and not r.problems
    assert d.unlisted_headings(pages, [r]) == [(7, 6, "Nr. 2/1964. Ásbjörn Ásbjörnsson")]


def test_a_ruling_the_print_only_mentions_in_a_footnote_is_reported():
    pages = _pages({7: _default("Nr. 109/1927. Jón Jónsson", "Fellt niður. 1) S.d. var í málum nr. 112 og 113 uppkveðinn samhljóða dómur.")})
    a, b = d.cut_rulings(pages, [_row(1, "109/1927", "1964-01-10", 7, 7), _row(2, "112/1927", "1964-01-10", 7, 7)])
    assert (a.id, a.problems) == (1, []) and (b.id, b.problems) == (2, ["start"])


def test_a_page_missing_from_the_volume_is_reported():
    pages = _pages({7: ["Föstudaginn 10. janúar 1964.", "Nr. 176/1962. Jón Jónsson"]})
    assert d.cut_rulings(pages, [_row(1, "176/1962", "1964-01-10", 7, 8)])[0].problems == ["page 8"]


# ── reading one ruling ───────────────────────────────────────────────────────

def _ruling_1964():
    return [
        L(126, 273, "Föstudaginn 10. janúar 1964."),
        L(50, 285, "Nr. 176/1962. Jón Jónsson"),
        L(143, 290, "(Páll S. Pálsson hrl.)"),
        L(143, 161, "gegn"),
        L(127, 290, "Bæjarsjóði Akureyrar og gagnsök"),
        L(143, 290, "(Gunnar Þorsteinsson hrl.)."),
        L(50, 322, "Skaðabætur. Bifreiðar. 1. mgr. 264. gr. hegningarlaga. Sér-"),
        L(50, 122, "atkvæði."),
        L(148, 241, "Dómur Hæstaréttar."),
        L(61, 340, "Aðaláfrýjandi hefur skotið máli þessu til Hæstaréttar og gert þær kröf-"),
        L(50, 200, "ur, að hann verði sýknaður."),
        L(61, 340, "Gagnáfrýjandi krefst staðfestingar héraðsdóms og máls-"),
        L(28, 300, "kostnaðar úr hendi aðaláfrýjanda.", page=11),
        L(140, 200, "Dómsorð:", page=11),
        L(39, 300, "Héraðsdómur á að vera óraskaður.", page=11),
        L(60, 290, "Dómur bæjarþings Akureyrar 4. júní 1962.", page=11, h=8),
        L(39, 318, "Mál þetta, sem tekið var til dóms 1. júní, er höfðað fyrir bæjarþinginu", page=11, h=8),
        L(28, 200, "af Jóni Jónssyni.", page=11, h=8),
    ]


def test_header_gives_parties_with_lawyers_and_keywords():
    r = d.read_ruling(_ruling_1964())
    assert r.plaintiffs == [{"name": "Jón Jónsson", "lawyer": "Páll S. Pálsson hrl."}]
    assert r.defendants == [{"name": "Bæjarsjóði Akureyrar og gagnsök", "lawyer": "Gunnar Þorsteinsson hrl."}]
    assert r.keywords == ["Skaðabætur", "Bifreiðar", "1. mgr. 264. gr. hegningarlaga", "Sératkvæði"]
    assert r.summary is None


def test_body_starts_after_the_heading_and_ends_before_the_lower_courts_ruling():
    r = d.read_ruling(_ruling_1964())
    assert r.body == (
        "Aðaláfrýjandi hefur skotið máli þessu til Hæstaréttar og gert þær kröfur, að hann verði sýknaður.\n\n"
        "Gagnáfrýjandi krefst staðfestingar héraðsdóms og málskostnaðar úr hendi aðaláfrýjanda.\n\n"
        "## Dómsorð:\n\nHéraðsdómur á að vera óraskaður.")
    assert r.lower == ("## Dómur bæjarþings Akureyrar 4. júní 1962.\n\n"
                       "Mál þetta, sem tekið var til dóms 1. júní, er höfðað fyrir bæjarþinginu af Jóni Jónssyni.")


def test_page_offsets_point_at_the_first_character_from_each_page():
    r = d.read_ruling(_ruling_1964())
    first, second = [p for p in r.page_offsets if p.get("layer", "body") == "body"]
    assert first == {"char": 0, "printed": 10}
    assert second["printed"] == 11 and r.body[second["char"]:].startswith("kostnaðar úr hendi")
    assert [p for p in r.page_offsets if p.get("layer") == "lower_body"] == [{"char": 0, "printed": 11, "layer": "lower_body"}]


def test_gegn_misread_by_the_scanner_still_parts_the_two_sides():
    for word in ("Segn", "Begn", "egn", "gegn.", "8egn", "gcgn", "ségn", "g€égn", "8Segn", "sesn", "Scgn"):
        lines = [L(143, 161, word) if l.text == "gegn" else l for l in _ruling_1964()]
        r = d.read_ruling(lines)
        assert r.plaintiffs[0]["name"] == "Jón Jónsson", word
        assert r.defendants[0]["name"].startswith("Bæjarsjóði"), word


def test_the_1920s_order_puts_the_lower_courts_order_and_reasons_in_the_lower_text():
    r = d.read_ruling([
        L(87, 217, "Föstudaginn 18. mars 1921."),
        L(25, 270, "21/1920. Hallur Hallsson"),
        L(189, 237, "(L. Fjeldsted)"),
        L(202, 220, "gegn"),
        L(160, 264, "Sveini Sveinssyni"),
        L(187, 235, "(E. Claessen),"),
        L(26, 264, "viðvíkjandi greiðslu andvirðis fyrir 19 tn. af síld."),
        L(43, 278, "Dómur gestarjettar Eyjafjarðarsýslu og Ák-"),
        L(25, 282, "ureyrarkaupstaðar 29. desember 1919: Stefndur"),
        L(25, 282, "greiði stefnandanum 1618 kr."),
        L(143, 253, "Dómur hæstarjettar."),
        L(94, 324, "Eftir því sem fram er komið í máli þessu, verður að telja það sannað, að"),
        L(73, 200, "svo hafi verið."),
        L(126, 259, "Því dæmist rjett vera:"),
        L(94, 324, "Dóminum skal óraskað."),
        L(94, 324, "Forsendur hins áfrýjaða dóms hljóða svo:"),
        L(94, 324, "Mál þetta er höfðað fyrir gestarjettinum."),
    ])
    assert r.keywords is None
    assert r.summary == "Viðvíkjandi greiðslu andvirðis fyrir 19 tn. af síld."
    assert r.defendants == [{"name": "Sveini Sveinssyni", "lawyer": "E. Claessen"}]
    assert r.body.endswith("## Því dæmist rjett vera:\n\nDóminum skal óraskað.")
    assert r.lower.startswith("Dómur gestarjettar Eyjafjarðarsýslu og Ákureyrarkaupstaðar 29. desember 1919: Stefndur")
    assert "Forsendur hins áfrýjaða dóms hljóða svo:\n\nMál þetta er höfðað" in r.lower


def test_a_dissent_after_the_operative_part_stays_with_the_supreme_court():
    lines = _ruling_1964()
    lines[15:15] = [L(100, 250, "Sératkvæði", page=11), L(90, 260, "Hjartar Torfasonar.", page=11),
                    L(39, 300, "Ég er samþykkur niðurstöðu meiri hlutans.", page=11)]
    r = d.read_ruling(lines)
    assert "## Sératkvæði Hjartar Torfasonar.\n\nÉg er samþykkur niðurstöðu meiri hlutans." in r.body
    assert r.lower.startswith("## Dómur bæjarþings Akureyrar")


def test_a_lower_court_mentioned_in_the_reasons_does_not_end_the_body():
    lines = _ruling_1964()
    lines.insert(11, L(61, 290, "Dómur bæjarþings Akureyrar 4. júní 1962 er rangur."))
    assert "er rangur." in d.read_ruling(lines).body


def test_labour_court_judges_named_in_the_header_open_the_body():
    r = d.read_ruling([
        L(123, 282, "Fimmtudaginn 6. nóvember 1975."),
        L(57, 321, "Nr. 5/1975. Bandalag starfsmanna ríkis og bæja f. h."),
        L(123, 231, "Braga Guðmundssonar,"),
        L(123, 243, "Gissurar Geirssonar"),
        L(137, 292, "(Guðmundur Ingvi Sigurðsson hrl.)"),
        L(145, 162, "Segn"),
        L(123, 279, "Fjármálaráðherra f. h. ríkissjóðs"),
        L(134, 257, "(Gunnlaugur Claessen hdl.)."),
        L(124, 160, "Dómarar:", h=6), L(123, 331, "Guðmundur Jónsson, Sigurður Líndal og", h=6), L(123, 271, "Bjarni K. Bjarnason.", h=6),
        L(47, 330, "Trúnaðarmenn. Uppsögn trúnaðarmanns ekki talin brot á 11. gr. laga nr. 80/1938, þar sem"),
        L(47, 230, "útnefning gaf honum ekki lögvernd."),
        L(175, 206, "Dómur."),
        L(57, 336, "Mál þetta er höfðað fyrir Félagsdómi með stefnu."),
    ])
    assert r.plaintiffs == [{"name": "Bandalag starfsmanna ríkis og bæja f. h. Braga Guðmundssonar, Gissurar Geirssonar",
                             "lawyer": "Guðmundur Ingvi Sigurðsson hrl."}]
    assert r.defendants == [{"name": "Fjármálaráðherra f. h. ríkissjóðs", "lawyer": "Gunnlaugur Claessen hdl."}]
    assert r.body.startswith("Dómarar: Guðmundur Jónsson, Sigurður Líndal og Bjarni K. Bjarnason.\n\nMál þetta er höfðað")
    assert r.keywords == ["Trúnaðarmenn"]
    assert r.summary.startswith("Trúnaðarmenn. Uppsögn trúnaðarmanns ekki talin brot á 11. gr. laga nr. 80/1938")


def test_scanner_dust_is_dropped():
    lines = _ruling_1964()
    lines[10:10] = [L(107, 112, "js!", h=4.3), L(107, 112, ".", h=0.7), L(107, 112, "|")]
    assert d.read_ruling(lines).body.startswith("Aðaláfrýjandi hefur skotið máli þessu til Hæstaréttar og gert þær kröfur")


def _header(*lines, body=("Dómur Hæstaréttar.", "Málssókn þessi fellur niður.")):
    return [L(126, 273, "Mánudaginn 2. október 1972."), *lines, L(148, 241, body[0]), *[L(61, 340, t) for t in body[1:]]]


def test_a_keyword_line_is_not_taken_for_a_party():
    r = d.read_ruling(_header(L(50, 285, "Nr. 63/1972. Pétur Pétursson"), L(143, 161, "gegn"),
                              L(127, 290, "Guðrúnu Jónsdóttur."), L(61, 130, "Útivistardómur.")))
    assert r.defendants == [{"name": "Guðrúnu Jónsdóttur", "lawyer": None}]
    assert r.keywords == ["Útivistardómur"]


def test_substitute_judges_named_after_the_parties_open_the_body():
    r = d.read_ruling(_header(L(50, 285, "Nr. 162/1949. Ákæruvaldið (Guttormur Erlendsson)"), L(143, 161, "gegn"),
                              L(127, 290, "Ragnari Ragnarssyni"), L(140, 240, "(Ragnar Ólafsson)."),
                              L(160, 330, "Setudómarar próf. Ólafur Lárusson og"), L(160, 300, "próf. Ármann Snævarr."),
                              L(50, 200, "Maður leystur úr öryggisgæzlu.")))
    assert r.defendants == [{"name": "Ragnari Ragnarssyni", "lawyer": "Ragnar Ólafsson"}]
    assert r.body.startswith("Setudómarar próf. Ólafur Lárusson og próf. Ármann Snævarr.\n\nMálssókn")
    assert r.keywords == ["Maður leystur úr öryggisgæzlu"]


def test_party_names_set_on_a_line_each_are_parted_by_commas():
    r = d.read_ruling(_header(L(50, 285, "Nr. 274/1985. Auðbjörg Ingadóttir"), L(127, 200, "Garðar Ingason"),
                              L(127, 200, "Vatnsleysa sf."), L(127, 200, "og Þórunn Ingadóttir"), L(140, 240, "(Ingi Ingimundarson hrl.)"),
                              L(143, 161, "gegn"), L(127, 200, "Alþýðusambandi Íslands vegna"), L(127, 200, "Félags framreiðslumanna.")))
    assert r.plaintiffs == [{"name": "Auðbjörg Ingadóttir, Garðar Ingason, Vatnsleysa sf. og Þórunn Ingadóttir",
                             "lawyer": "Ingi Ingimundarson hrl."}]
    assert r.defendants[0]["name"] == "Alþýðusambandi Íslands vegna Félags framreiðslumanna"


def test_a_complaint_case_number_is_not_part_of_the_name():
    r = d.read_ruling(_header(L(50, 285, "Kærumálið nr. 14/1951."), L(127, 200, "Einar Einarsson"), L(143, 161, "gegn"),
                              L(127, 200, "Þorsteini Þorsteinssyni")))
    assert r.plaintiffs == [{"name": "Einar Einarsson", "lawyer": None}]


def test_a_party_without_counsel_or_pleading_the_case_in_person():
    r = d.read_ruling(_header(L(50, 285, "Nr. 40/1929. Garðar Garðarsson (Sjálfur)"), L(143, 161, "gegn"),
                              L(127, 200, "Helga Helgasyni"), L(140, 190, "(Enginn).")))
    assert r.plaintiffs == [{"name": "Garðar Garðarsson", "lawyer": "Sjálfur"}]
    assert r.defendants == [{"name": "Helga Helgasyni", "lawyer": None}]


def test_a_misread_heading_is_still_the_heading():
    for t in ("Dómur hæstariettar.", "A Dómur hæstaréttar.", "Dórhur Hæstaréttar.", "Dómur Hæstaréttar,"):
        r = d.read_ruling(_header(L(50, 285, "Nr. 1/1972. Jón Jónsson"), L(143, 161, "gegn"), L(127, 200, "Páli Pálssyni"),
                                  body=(t, "Málssókn þessi fellur niður.")))
        assert r.body == "Málssókn þessi fellur niður.", t


def test_a_ruling_printed_without_a_heading_starts_at_its_first_sentence():
    r = d.read_ruling([L(126, 273, "Fimmtudaginn 17. desember 1981."), L(50, 285, "Nr. 260/1981. Ákæruvaldið"), L(143, 161, "gegn"),
                       L(127, 200, "Páli Pálssyni."), L(50, 200, "Kærumál. Gæsluvarðhald."),
                       L(61, 340, "Mál þetta dæma hæstaréttardómararnir Logi Einarsson og"), L(50, 200, "Sigurgeir Jónsson.")])
    assert r.keywords == ["Kærumál", "Gæsluvarðhald"]
    assert r.body == "Mál þetta dæma hæstaréttardómararnir Logi Einarsson og Sigurgeir Jónsson."


def test_the_narrower_block_of_the_operative_part_is_not_broken_into_lines():
    lines = _ruling_1964()
    lines[14:15] = [L(60, 270, "Áfrýjendur, Garðar Garðarsson og Sveinn", page=11), L(50, 270, "Sveinsson, greiði in solidum stefnda", page=11),
                    L(50, 160, "60.000 krónur.", page=11)]
    lines += [L(28, 318, "breið lína í héraðsdómi, sem nær yfir alla síðuna", page=11, h=8) for _ in range(9)]
    assert r"Sveinn Sveinsson, greiði in solidum stefnda 60.000 krónur." in d.read_ruling(lines).body


def test_a_line_of_a_dissent_that_begins_with_the_word_domur_is_not_the_lower_courts_ruling():
    lines = _ruling_1964()
    lines[15:15] = [L(100, 250, "Sératkvæði Hjartar Torfasonar.", page=11), L(39, 300, "Ég tel, að hinn áfrýjaði", page=11),
                    L(28, 300, "dómur bæjarþings Akureyrar frá 1962 eigi að standa.", page=11)]
    r = d.read_ruling(lines)
    assert "eigi að standa." in r.body and r.lower.startswith("## Dómur bæjarþings Akureyrar 4. júní 1962.")


def test_a_court_without_a_lower_court_keeps_everything_in_the_body():
    r = d.read_ruling(_ruling_1964(), has_lower=False)
    assert r.lower is None and "Dómur bæjarþings Akureyrar 4. júní 1962." in r.body


def test_a_cut_that_does_not_begin_with_a_heading_is_reported():
    pages = _pages({7: ["Dæma ber ákærða til að greiða allan kostnað af áfrýjun.", "Dómsorð:", "Dómurinn er óraskaður."]})
    assert d.cut_rulings(pages, [_row(1, "176/1962", "1964-01-10", 7, 7)])[0].problems == ["start"]


# ── small misreadings ────────────────────────────────────────────────────────

def test_gegn_with_dust_before_it_or_letters_beyond_recognition_still_parts_the_sides():
    for word in ("li gegn", "BERA", "SESN"):
        r = d.read_ruling(_header(L(25, 270, "Nr. 56/1924. Gísli Gíslason"), L(202, 220, word), L(160, 264, "Sigurði Jónssyni.")))
        assert (r.plaintiffs[0]["name"], r.defendants[0]["name"]) == ("Gísli Gíslason", "Sigurði Jónssyni"), word


def test_gegn_on_the_line_of_the_case_number():
    r = d.read_ruling(_header(L(25, 220, "Kærumálið Steingrímur Arnarson"), L(25, 220, "nr. 6/1942. gegn"),
                              L(160, 264, "Sigfúsi Sigfússyni og"), L(160, 264, "Huldu Guðjónsdóttur.")))
    assert r.plaintiffs == [{"name": "Steingrímur Arnarson", "lawyer": None}]
    assert r.defendants == [{"name": "Sigfúsi Sigfússyni og Huldu Guðjónsdóttur", "lawyer": None}]


def test_keywords_are_not_split_after_an_abbreviation_and_scraps_are_dropped():
    assert d._keywords("Móðgandi atferli samkv. 219. gr. hegningarlaganna. Veð. F.")[0] == [
        "Móðgandi atferli samkv. 219. gr. hegningarlaganna", "Veð"]
    assert d._keywords("-Barnsfaðernismál. 0")[0] == ["Barnsfaðernismál"]


def test_keywords_get_their_accent_back():
    assert d._keywords("Omerking. ÓOlöglegar botnvörpuveiðar. Úmerkingardómur. Utburður. Olía. Umferðarlög")[0] == [
        "Ómerking", "Ólöglegar botnvörpuveiðar", "Ómerkingardómur", "Útburður", "Olía", "Umferðarlög"]
