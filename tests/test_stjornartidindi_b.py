"""Regulations out of the printed volumes of Stjórnartíðindi, section B: which documents they are, what they are called,
and how they join the regulation collection."""
import json
from datetime import date

import pytest

from engine.processors import stjornartidindi as st
from engine.processors import stjornartidindi_b as b
from engine.processors.domasafn import Line


# ── what is left of the page around the text ─────────────────────────────────

def page(*rows: tuple[float, float, str]) -> list[tuple]:
    """Words of a page: (left edge, height, text) for every line."""
    return [(x + 6 * len(" ".join(text.split()[:k])) + 6 * (k > 0), y, x + 6 * len(" ".join(text.split()[:k + 1])) + 6 * (k > 0), y + 9, w)
            for x, y, text in rows for k, w in enumerate(text.split())]


BODY = [(80, 200 + 12 * i, "Ákvæði þetta tekur til allra skipa sem hér eru gerð út") for i in range(12)]


@pytest.mark.parametrize("mark", ["STJÓRNARTÍÐINDI B 40 — 1989", "STJÓRNAR TÍÐINDI B 29 — 1979", "STJÓRNARTÍÐINDI B2 — 1972", "Stjórnartíðindi 1952, B. 8. 373",
                                  "B 21 STJÓRNARTÍÐINDI B 7 — 1980", "Stjornartidindi 1945, B. 13. 340", "STJÓRNARTÍÐINDI B 18 —"])
def test_the_printers_mark_of_section_b_is_not_text(mark):
    assert [line[4] for line in st.lay_out(page((120, 62, mark), *BODY)).lines] == [text for _, _, text in BODY]


def test_a_sentence_that_names_section_b_is_text():
    said = "Stjórnartíðindi B, nr. 45/1990, skulu gilda um þetta"
    assert said in [line[4] for line in st.lay_out(page((80, 180, said), *BODY)).lines]


def _two_acts(between: str) -> list[st.Act]:
    rows = [(200, 80, "REGLUGERÐ"), (150, 95, "um orlof húsmæðra."), *[(80, 120 + 12 * i, "Orlof skal veita öllum þeim sem hér eru nefndir") for i in range(8)],
            (170, 240, "Félagsmálaráðuneytið, 14. mars 1989."), (200, 255, "Jóhanna Sigurðardóttir."), (82, 299, between),
            (200, 320, "AUGLÝSING"), (150, 335, "um starfsleyfi fyrir sorpeyðingu."), *[(80, 360 + 12 * i, "Starfsleyfi þetta gildir fyrir eyðingu á sorpi") for i in range(8)]]
    entries = [st.Entry(143, 14, 3, "Reglugerð um orlof húsmæðra", 278, 278), st.Entry(144, 14, 3, "Auglýsing um starfsleyfi fyrir sorpeyðingu", 278, 278)]
    return st.cut({278: st.lay_out(page(*rows))}, entries)


@pytest.mark.parametrize("between", ["144 14. mars 1989", "Nr. 144.", "14. mars. Nr. 144.", "144. . 14. mars 1989.", "14. mårs 1989. 278 Nr. 144.", "Nr. ö4. 80 5. mars 1974."])
def test_the_number_and_date_above_the_next_document_are_not_the_end_of_the_one_before(between):
    first = _two_acts(between)[0]
    assert first.lines[-1].text == "Jóhanna Sigurðardóttir."


@pytest.mark.parametrize("end", ["Gildir til 31. mars 1990.", "12 kg 14 kr. 16 kr.", "Magnús Magnússon."])
def test_the_last_line_of_the_text_stays(end):
    assert _two_acts(end)[0].lines[-1].text == end


# ── which documents are regulations ──────────────────────────────────────────

@pytest.mark.parametrize("title, kind", [
    ("Reglugerð um aðstöðugjald", "Reglugerð"),
    ("Hafnarreglugerð fyrir Reykjavíkurhöfn", "Reglugerð"),
    ("Fjallskilareglugerð fyrir Mýrasýslu", "Reglugerð"),
    ("Mengunarvarnareglugerð", "Reglugerð"),
    ("Hleðslumerkjareglugerð", "Reglugerð"),
    ("Reglugerð um niðurfellingu reglugerðar nr. 322/1993 um útvíkkun á vernd", "Reglugerð"),
    ("Reglugerð um breyting á reglugerð nr. 85 18. febrúar 1986", "Breytingarreglugerð"),
    ("Reglugerð um (3.) breytingu á reglugerð um ávana- og fíkniefni nr. 16/1986", "Breytingarreglugerð"),
    ("Reglugerð um viðauka við reglugerð nr. 130 23. sept. 1947", "Breytingarreglugerð"),
    ("Reglugerð um breytingu á hafnarreglugerð fyrir Hafnarfjarðarkaupstað", "Breytingarreglugerð"),
    ("Viðauki við reglugerð um barnavernd í Reykjavík", "Breytingarreglugerð"),
    ("Breyting á reglugerð um gatnagerðargjöld", "Breytingarreglugerð"),
    ("Reglur um húsnæði vinnustaða", "Reglur"),
    ("Starfsreglur stjórnar Atvinnuleysistryggingasjóðs", "Reglur"),
    ("Almennar reglur um kirkjugarða", "Reglur"),
    ("Reglur um breytingu á reglum um smíði og búnað íslenskra skipa", "Reglur"),
    # misread
    ("Reglnserð um raforkuvirki", "Reglugerð"), ("Beglngerð um búfjártryggingar", "Reglugerð"), ("eglugerð um fasteignaskatt", "Reglugerð"),
    ("Reglugerd um breyling å reglugerd nr. 32 27. april 1938", "Breytingarreglugerð"), ("Regiur um lán", "Reglur"), ("Reglugerðum veiðar í atvinnuskyni", "Reglugerð"),
    # something else
    ("Auglýsing um breytingu á reglugerð Hitaveitu Eyra", None), ("Gjaldskrá og reglur fyrir símaþjónustu", None), ("Samþykkt um sorphirðu hjá Dalvíkurbæ", None),
    ("Skipulagsskrá fyrir Minningarsjóð Guðrúnar Teitsdóttur", None), ("Lögreglusamþykkt fyrir Akureyrarkaupstað", None), ("Lögreglusjóður Reykjavíkur", None),
    ("Bréf um reglur um raffangaprófun", None), ("", None),
    # tariffs under another name: about 900 of them, changed by a regulation as prices rose
    ("Reglugerð um breytingu á gjaldskrá fyrir hafnarsjóð Borgarness", None), ("Reglugerð um gjaldskrá fyrir hafnarsjóð Siglufjarðar", None),
    ("Reglugerð um (2.) breytingu á gjaldskrá hafnarinnar í Þorlákshöfn", None), ("Reglugerð um hækkun á gjaldskrá Hitaveitu Reykjavíkur", None),
    ("Reglugerð um breytingu á sjaldskrá fyrir hafnarsjóð Hofsóskauptúns, nr. 194", None), ("Reglugerð nm brevtinsu á gjaldskrá fyrir hafnarsjóð Búðakauptúns", None),
    ("Reglugerð um breytingu á x fyrir hafnarsjóð Landshafnarinnar", None), ("Reglugerð um breytingu á g rá fyrir hafnarsjóð Hafnarfjarðar", None),
    ("Reglugerð um breytingu á oial skrá fyrir hefn ar iolufjarðarkaupstaðar", None), ("Reglugerð um breytingu á reglugerð um gjaldskrá fyrir hafnir nr. 107/1996", "Breytingarreglugerð"),
    ("Reglugerð um breytingu á reglugerð fyrir hafnarsjóð Akureyrar", "Breytingarreglugerð"),
    ("Reglugerð um breytingu å gjaldskrå fyrir hafnarsjóð Reyðarfjarðar", None), ("Reglugerð um tannlækningar og gjaldskrá", "Reglugerð"),
    ("Reglugerð breyting á reglugerð nr. 75 22. maí 1939", "Breytingarreglugerð"),
])
def test_what_is_a_regulation(title, kind):
    assert b.regulation_kind(title) == kind


@pytest.mark.parametrize("heading, index, title", [
    ("Reglnserð um raforkuvirki", "Reglugerð um raforkuvirki", "Reglugerð um raforkuvirki"),
    ("Reglugerðum veiðar í atvinnuskyni", "Reglugerð um veiðar í atvinnuskyni", "Reglugerð um veiðar í atvinnuskyni"),
    ("Sigurbjörg Sæmundsdóttir. REGLUGERÐ um breytingu á reglugerð nr. 511/1996", "Reglugerð um breytingu á reglugerð nr. 511/1996",
     "Reglugerð um breytingu á reglugerð nr. 511/1996"),                                       # the end of the act before
    ("na Dø fyrir bændaskólana að Hólum og Hvanneyri", "Reglugerð fyrir bændaskólana að Hólum og Hvanneyri", "Reglugerð fyrir bændaskólana að Hólum og Hvanneyri"),
    ("Hafnarrec fyrir Akureyrar! Í KAFLI Höfnin", "Hafnarreglugerð fyrir Akureyrarhöfn", "Hafnarreglugerð fyrir Akureyrarhöfn"),
    ("Hafnarreglugerð fyrir Sauðárkrókshö KAFLI Höfnin og stjórn hennar", "Hafnarreglugerð fyrir Sauðárkrókshöfn", "Hafnarreglugerð fyrir Sauðárkrókshöfn"),
    ("Auglýsing um ábyrgðartryggingu ökutækja", "Reglugerð um ábyrgðartryggingu ökutækja", "Auglýsing um ábyrgðartryggingu ökutækja"),   # the heading says what it is
    ("Reglugerð um hávaða", "Reglugerð um hávaða „dd", "Reglugerð um hávaða"),
    ("Reglugerð breyting á reglugerð nr. 75 22. maí 1939", "Reglugerð um breyting á reglugerð nr. 75 22. maí 1939", "Reglugerð um breyting á reglugerð nr. 75 22. maí 1939"),
    ("Nr. 407 REGLUGERÐ 22. september 1986 um breyting á reglugerð nr. 261/1983", "Reglugerð um breyting á reglugerð nr. 261/1983", "Reglugerð um breyting á reglugerð nr. 261/1983"),
])
def test_the_name_of_a_regulation(heading, index, title):
    assert b.name_of(heading, index) == title


def test_a_tariff_with_rules_stays_a_tariff_though_its_first_word_is_misread():
    assert b.regulation_kind(b.name_of("s5JALDSKRA OG REGLUR fyrir símaþjónustu", "Gjaldskrá og reglur fyrir símaþjónustu")) is None


@pytest.mark.parametrize("title, base", [
    ("Reglugerð um breyting á reglugerð nr. 112/1955, um iðnskóla", "112/1955"),
    ("Reglugerð um breyting á reglugerð nr. 57, 11. júlí 1923, um sóttvarnir", "57/1923"),
    ("Reglugerð um breytingu á reglugerð um takmörkun leigubifreiða nr. 356 11. september 1985", "356/1985"),
    ("Reglugerð um viðauka við reglugerð nr. 130 23. sept. 1947, um iðnfræðslu", "130/1947"),
    ("Reglugerð um breyting á reglugerð nr. 310/1987, um breytingu á reglugerð nr. 486/1982", "310/1987"),
    ("Reglugerð um breyting á reglugerð samkvæmt lögum nr. 88/1991, um aukatekjur", None),
    ("Reglugerð um aðstöðugjald", None), ("Reglugerð um niðurfellingu reglugerðar nr. 322/1993", None),
])
def test_which_regulation_is_amended(title, base):
    assert b.amended(title) == base


# ── the record on disk ───────────────────────────────────────────────────────

def _reading(**kw) -> tuple[st.Act, st.Reading]:
    act = st.Act(st.Entry(81, 21, 6, "Reglugerð um aðstöðugjald", 174, 179), [st.Line(174, 80, 100, 400, 9, "a"), st.Line(179, 80, 100, 400, 9, "b")])
    sub = [{"num": 1, "text": "Heimilt er sveitarstjórnum að innheimta aðstöðugjald í sveitarsjóð."}]
    return act, st.Reading(**({"title": "Reglugerð um aðstöðugjald", "kind": "Reglugerð", "date": date(1962, 6, 21), "provisions": [{"num": 1, "text": sub[0]["text"], "sub": sub}],
                               "body": "1. gr. 1. mgr.\n" + sub[0]["text"], "preamble": None, "page_offsets": [{"page": 174, "offset": 0, "field": "body"}], "problems": []} | kw))


SCAN = [{"file": "Stjórnartíðindi/B-deild/Stjórnartíðindi 1962 - B-deild.pdf", "first": 195, "last": 200}]


def test_a_record_holds_what_the_collection_needs():
    r = b.record(*_reading(), 1962, SCAN)
    assert (r["number"], r["kind"], r["date"], r["amends"]) == ("81/1962", "Reglugerð", "1962-06-21", None)
    assert (r["page_start"], r["page_end"], r["scan"]) == (174, 179, SCAN) and r["provisions"][0]["num"] == 1
    assert json.loads(json.dumps(r, ensure_ascii=False)) == r


@pytest.mark.parametrize("kw, why", [
    ({"title": "Gjaldskrá fyrir Rafveitu Vestmannaeyja"}, "not a regulation"), ({"date": None}, "no date"), ({"body": "1. gr."}, "no text"), ({}, None),
])
def test_what_does_not_go_in(kw, why):
    act, reading = _reading(**kw)
    if "title" in kw:
        act.entry = act.entry._replace(title=kw["title"])
    assert b.why_not(act, reading) == why


def test_a_document_that_was_not_found_does_not_go_in():
    act, reading = _reading()
    act.lines = []
    assert b.why_not(act, reading) == "not found in the volume"


@pytest.mark.parametrize("read, known, same", [
    ("Reglugerð um aðstöðugjald", "Reglugerð um aðstöðugjald.", True),
    ("Reglugerð um fasteignaskatt í Andakílshreppi, Borgarfjarðarsýslu", "Reglugerð um skipun hjálparliðs almannavarna.", False),
    ("Reglugerð um framtal og skil á virðisaukaskatti", "Reglugerð nr. 529/1989, um framtal og skil á virðisaukaskatti", True),
    ("Reglugerð um breytingu á reglugerð nr. 16/1986 um ávana- og fíkniefni", "Reglugerð um (4.) breytingu á reglugerð um ávana- og fíkniefni nr. 16/1986, sbr. rg. nr. 6/1987", True),
    ("Reglugerð um sundnám", "Reglugerð um hundahald", False), ("Reglugerð um sundnám", None, True),
])
def test_the_official_catalogue_checks_the_number(read, known, same):
    assert b.same_name(read, known) is same


# ── where one document ends and the next begins ──────────────────────────────

def _act(nr, title, *rows, first=None, last=None):
    """Lines as (page, text), 12 points apart from the top of each page."""
    lines, y = [], {}
    for page, text in rows:
        y[page] = y.get(page, 60) + 12
        lines.append(Line(page, 100, y[page], 400, 9, text))
    return st.Act(st.Entry(nr, None, None, title, first, last), lines, {p: (100, 490) for p in y})


def _text(act):
    return [x.text for x in act.lines]


SIGNED = [(324, "Fjármálaráðuneytið, 31. desember 1935."), (324, "Eysteinn Jónsson."), (324, "Torfi Jóhannsson.")]


@pytest.mark.parametrize("signature", [("Samgöngumálaráðuneytið, 20. janúar 1964.", "Emil Jónsson."), ("Í félagsmálaráðuneytinu, 21. júní 1972.",), ("Reykjavík, 21. júlí 1997.", "Brynjólfur Sandholt yfirdýralæknir.")])
def test_a_short_signature_in_the_middle_of_the_last_lines_stays(signature):
    act = _act(4, "Reglugerð um eitt", (324, "REGLUGERÐ"), (324, "um eitt."), (324, "1. gr."), (324, "Reglugerð þessi, sem sett er samkvæmt lögum nr. 29 23. apríl 1946, öðlast þegar gildi."))
    act.lines[2:4] = [act.lines[2]._replace(x0=280, x1=310), act.lines[3]._replace(x1=440)]
    act.lines += [Line(324, 180, 200 + 12 * i, 410, 9, t) for i, t in enumerate(signature)]
    assert st.read_act(act, 1964).body.endswith("öðlast þegar gildi.\n\n" + "\n".join(signature))


def test_accounts_printed_after_a_regulation_are_not_part_of_it():
    act = _act(124, "Reglugerð um breyting á reglugerð", (324, "REGLUGERÐ"), (324, "um breyting"), (324, "1. gr."), *SIGNED,
               (324, "REIKNINGUR"), (324, "yfir tekjur og gjöld Prestsekknasjóðs"), (325, "Tekjur:"), (460, "H.f. Gler."), first=324, last=324)
    act.problems.append("nær til bls. 460, yfirlitið segir 324")
    b.tidy([act])
    assert _text(act)[-1] == "Torfi Jóhannsson." and act.problems == [] and set(act.columns) == {324}


@pytest.mark.parametrize("next_lines", [
    ("Né. 61. 136", "VERÐLAGSSKRÁ", "sem gildir fyrir"), ("17", "Útkomið í A-deild Stjórnartíðindanna", "Forsetabréf um"), ("B52", "Staðfesting forsetans á skipulagsskrá fyrir", "Minningarsjóð"),
    ("487", "Utkomid i A-deild Stjérnartidindanna 1945.", "Lög um"), ("VISITALA", "framfærslukostnadar i Reykjavik 1959."), ("Nr 61.", "HEIÐURSMERKI FÁLKAORÐUNNAR"),
    ("Nr. 61.", "KANADASJÓÐUR", "til styrktar íslenzkum námsmönnum."), ("orðuritari.", "EINKALEYFI", "Hinn 26. febrúar"), ("KANADASJÓÐUR", "til styrktar íslenzkum námsmönnum."),
    ("21. febrúar. Nr. 11.", "Staðfesting forsetans á skipulagsskrá", "x"), ("VERZLUNARBANKI ÍSLANDS HF.", "Rekstrarreikningur ársins 1961.", "Gjöld"), ("502", "REIKNINGUR", "Lífeyrissjóðs bænda"),
    ("REIKNINGUR Nr. i", "Grænlandssjóðs fyrir árið 1988.", "Tekjur"), ("Nr. 413", "REIKNINGUR", "Gullbrúðkaupssjóðs"), ("AUGLÝSING", "staðfesting dóms- og kirkjumálaráðuneytisins", "x"),
])
def test_what_may_follow_the_signature_without_being_listed(next_lines):
    act = _act(60, "Reglugerð um gjöld", (324, "REGLUGERÐ"), (324, "1. gr."), *SIGNED, *[(324, x) for x in next_lines], first=324, last=324)
    b.tidy([act])
    assert _text(act)[-1] == "Torfi Jóhannsson."


@pytest.mark.parametrize("next_lines", [("VIÐAUKI I.", "Portlandsement"), ("Fylgiskjal.", "REIKNINGUR"), ("Reglur þessar staðfestast hér með.", "Viðskiptaráðuneytið, 24. febrúar 1989."), ("Efnisyfirlit", "Heiti: Bls."),
                                        ("Nr. 1.", "Umsókn um leyfi"), ("Vísitala skal reiknuð.", "x")])
def test_an_annex_stays(next_lines):
    act = _act(47, "Reglugerð um vörugjöld", (324, "REGLUGERÐ"), (324, "1. gr."), *SIGNED, *[(324, x) for x in next_lines], (330, "Sementsgjall"), first=324, last=330)
    before = _text(act)
    b.tidy([act])
    assert _text(act) == before


def test_what_lies_beyond_the_listed_pages_goes_when_the_signature_stands_within_them():
    act = _act(655, "Reglugerð um gerð og búnað ökutækja", (324, "REGLUGERÐ"), *SIGNED, (325, "Efnisyfirlit"), (326, "Bestifiskur sf."), (350, "Betri búnaður sf."), first=324, last=325)
    b.tidy([act])
    assert _text(act)[-1] == "Efnisyfirlit"


def test_back_matter_goes_from_a_regulation_that_was_first_taken_for_part_of_the_one_before():
    """Nr. 655/1989 was found inside nr. 654 and got the last pages of the volume with it."""
    one = _act(654, "Reglugerð um breyting á mjólkurreglugerð", (323, "REGLUGERÐ"), (323, "um breyting á mjólkurreglugerð"), (323, "1. gr."), first=323, last=323)
    two = _act(655, "Reglugerð um gerð og búnað ökutækja", (323, "um gerð og búnað ökutækja"), (323, "1. gr."), *SIGNED,
               (325, "Efnisyfirlit"), (326, "Bestifiskur sf."), (350, "Betri búnaður sf."), first=323, last=325)
    one.lines += [Line(323, 100, 200 + 12 * i, 400, 9, t) for i, t in enumerate(("Fjármálaráðuneytið, 31. desember 1935.", "Eysteinn Jónsson.", "REGLUGERÐ", "um gerð og búnað ökutækja"))]
    two.lines = [x._replace(y=x.y + 200) if x.page == 323 else x for x in two.lines]
    b.tidy([one, two])
    assert _text(two)[0] == "REGLUGERÐ" and _text(two)[-1] == "Efnisyfirlit"


DUTIES = [f"{i}. Að hafa umsjón með lið {i}" for i in range(1, 12)]


@pytest.mark.parametrize("before, page, after, kept", [
    ([], 326, ("ALÞINGISMENN", "kosnir í júní 1959."), False),
    ([], 326, ("Verðlagsskrá", "sem gildir fyrir"), False),
    ([], 326, ("Fylgiskjal", "1. Nýtt merki"), True),                                # nr. 106/1968
    (DUTIES, 326, ("5. Að hafa eftirlit", "með lögum."), True),      # nr. 177/1958
    (DUTIES, 326, ("REIKNINGUR", "Bjargráðasjóðs."), False),
    (DUTIES, 326, ("II. KAFLI", "með lögum."), True),
    (DUTIES, 328, ("a. Sjúkratryggðir almennt",), False),              # nr. 236/1999 after two empty pages
])
def test_beyond_the_listed_pages_only_what_does_not_continue_the_regulation_goes(before, page, after, kept):
    act = _act(1, "Reglugerð um eitt", (324, "REGLUGERÐ"), (324, "1. gr."), *SIGNED, *[(325, x) for x in before], *[(page, x) for x in after], (331, "endir"), first=324, last=325)
    b.tidy([act])
    assert (_text(act)[-1] == "endir") == kept and len(act.lines) == 5 + len(before) + (len(after) + 1) * kept


def test_a_number_line_over_the_heading_does_not_hide_the_regulation():
    """Nr. 421/1992: its number stood on a line of its own under the signature of nr. 420, and nothing beside the heading."""
    acts = [_act(381, "Reglugerð um eitt", (324, "REGLUGERÐ"), (324, "um eitt."), *SIGNED, (324, "Nr. 382."), (324, "3. marz 1947."), (324, "REGLUGERÐ"), (324, "um flugrekstur."), (324, "1. gr."), *SIGNED),
            _act(383, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    assert b.tidy(acts) == [] and _numbers(acts) == {381: "um eitt.", 382: "um flugrekstur.", 383: "fyrir hunda"}


def test_a_regulation_behind_other_matter_takes_its_number_from_a_notice_that_stands_elsewhere():
    """Nr. 53/1947: the table of contents gave its number to a notice."""
    acts = [_act(380, "Auglýsing um gjald", (320, "AUGLÝSING"), (320, "um gjald")),
            _act(381, "Reglugerð um eitt", (324, "REGLUGERÐ"), (324, "um eitt."), *SIGNED, (324, "REIKNINGUR"), (325, "REGLUGERÐ"), (325, "um flugrekstur."), (325, "1. gr."), *[(325, x) for _, x in SIGNED]),
            _act(383, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    acts[0].entry = acts[0].entry._replace(nr=382)
    assert b.tidy(acts, {320: _sheet((72, 380)), 325: _sheet((72, 382))}) == []
    assert _numbers(acts) == {380: "um gjald", 381: "um eitt.", 382: "um flugrekstur.", 383: "fyrir hunda"}


@pytest.mark.parametrize("between", [("Utkomid i A-deild Stjérnartidindanna 1947.", "Lög um eitt"), ("Nr. 382.", "3. marz 1947."), ("REIKNINGUR", "Prestsekknasjóðs", "Tekjur:", "kr. 4275.00")])
def test_a_regulation_after_other_matter_is_still_found(between):
    acts = [_act(381, "Reglugerð um eitt", (324, "REGLUGERÐ"), (324, "um eitt."), *SIGNED, *[(324, x) for x in between], (325, "REGLUGERÐ"), (325, "um flugrekstur."), (325, "1. gr."), *[(325, x) for _, x in SIGNED]),
            _act(382, "Reglugerð um flugrekstur"), _act(383, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    assert b.tidy(acts) == [] and _numbers(acts) == {381: "um eitt.", 382: "um flugrekstur.", 383: "fyrir hunda"} and _text(acts[0])[-1] == "Torfi Jóhannsson."


def test_a_misread_last_page_does_not_cut_a_regulation_before_its_signature():
    act = _act(97, "Hafnarreglugerð fyrir Þingeyrarkauptún", (322, "HAFNARREGLUGERÐ"), (323, "20. gr."), *SIGNED, first=322, last=322)
    act.problems.append("nær til bls. 324, yfirlitið segir 322")
    b.tidy([act])
    assert _text(act)[-1] == "Torfi Jóhannsson." and len(act.lines) == 5


def test_the_heading_left_with_the_document_before_goes_to_its_own():
    one = _act(35, "Auglýsing um innflutning á trjáplöntum", (116, "AUGLÝSING"), (116, "um innflutning"), (116, "Vigfús Einarsson."), (116, "REGLUGERÐ"))
    two = _act(36, "Reglugerð á breyting á reglugerð 14. júní 1933", (116, "um breyting á reglugerð 14. júní 1933 um raforkuvirki."), (116, "1. gr."))
    two.lines = [x._replace(y=x.y + 48) for x in two.lines]
    b.tidy([two, one])
    assert _text(one)[-1] == "Vigfús Einarsson." and _text(two)[0] == "REGLUGERÐ"


def test_a_beginning_found_too_late_is_put_right():
    one = _act(380, "Reglugerð um breyting á reglugerð nr. 166/1985", (711, "REGLUGERÐ"), *[(711, x) for _, x in SIGNED], (712, "712"), (712, "REGLUGERÐ"), (712, "um flugrekstur."), (712, "EFNISYFIRLIT"), (713, "Fjarskiptatæki"))
    two = _act(381, "Reglugerð umflugrekstur", (719, "REGLUGERÐ"), (719, "um flugrekstur."), (719, "1. gr."))
    b.tidy([one, two])
    assert _text(one)[-1] == "Torfi Jóhannsson." and _text(two)[:3] == ["REGLUGERÐ", "um flugrekstur.", "EFNISYFIRLIT"] and set(two.columns) == {712, 713, 719}


def _hidden(nr, title, *, page=712, heading="REGLUGERÐ", name="um flugrekstur.") -> st.Act:
    """A document with another one, which the table of contents has lost, after its signature."""
    return _act(nr, title, (711, "REGLUGERÐ"), (711, "um eitt."), *[(711, x) for _, x in SIGNED], (page, heading), (page, name), (page, "1. gr."), *[(page, x) for _, x in SIGNED])


def _sheet(*marks, dates=()) -> st.Sheet:
    return st.Sheet([], list(marks), [], dates=list(dates))


def _numbers(acts) -> dict[int, str]:
    return {a.entry.nr: _text(a)[1] for a in acts if a.lines}


def test_a_regulation_nobody_lists_is_told_of():
    acts = [_hidden(380, "Reglugerð um eitt"), _act(381, "Gjaldskrá fyrir hundahald", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    assert b.tidy(acts) == [{"after": 380, "page": 712, "title": "REGLUGERÐ um flugrekstur.", "margin": None}]
    assert _numbers(acts) == {380: "um eitt.", 381: "fyrir hunda"} and _text(acts[0])[-1] == "Torfi Jóhannsson."


def test_a_regulation_nobody_lists_gets_the_one_number_that_is_free_there():
    acts = [_hidden(380, "Reglugerð um eitt"), _act(382, "Gjaldskrá fyrir hundahald", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    assert b.tidy(acts) == []
    assert _numbers(acts) == {380: "um eitt.", 381: "um flugrekstur.", 382: "fyrir hunda"}
    assert acts[-1].entry.title == "Reglugerð um flugrekstur" and acts[-1].problems == ["númerið sést ekki, sett 381 eftir röðinni"]


def test_the_margin_says_which_of_the_free_numbers_it_is():
    acts = [_hidden(380, "Reglugerð um eitt"), _act(385, "Gjaldskrá fyrir hundahald", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    y = next(x.y for x in acts[0].lines if x.page == 712)
    assert b.tidy(acts, {712: _sheet((y + 4, 383), dates=[(y + 14, 7, 9)])}) == []
    assert _numbers(acts) == {380: "um eitt.", 383: "um flugrekstur.", 385: "fyrir hunda"} and acts[-1].noted == (7, 9) and acts[-1].problems == []


def test_a_listed_regulation_that_was_not_found_gets_its_text():
    lost = _act(392, "Reglugerð um flugrekstur")
    lost.problems.append("upphaf laganna fannst ekki (yfirlitið segir bls. 71)")
    acts = [_hidden(380, "Reglugerð um eitt"), lost, _act(385, "Gjaldskrá fyrir hundahald", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    assert b.tidy(acts) == []
    assert _numbers(acts) == {380: "um eitt.", 392: "um flugrekstur.", 385: "fyrir hunda"} and lost.problems == ["númerið er ekki í röð: milli 380 og 385"]


def test_the_document_before_had_taken_the_number_of_the_one_nobody_listed():
    acts = [_act(378, "Gjaldskrá", (700, "GJALDSKRÁ"), (700, "fyrir vatn")), _hidden(380, "Reglugerð um flugrekstur"), _act(381, "Gjaldskrá fyrir hundahald", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    y = next(x.y for x in acts[1].lines if x.page == 712)
    assert b.tidy(acts, {712: _sheet((y, 380))}) == []
    assert _numbers(acts) == {378: "fyrir vatn", 379: "um eitt.", 380: "um flugrekstur.", 381: "fyrir hunda"}
    assert next(a for a in acts if a.entry.nr == 379).entry.title == "Reglugerð um eitt"        # not the table's, which is that of nr. 380


def test_two_nobody_lists_get_the_two_numbers_that_are_free():
    one = _hidden(380, "Reglugerð um eitt")
    one.lines += [x._replace(page=713) for x in _hidden(0, "", name="um loftferðir.").lines if x.page == 712]
    acts = [one, _act(383, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    assert b.tidy(acts) == []
    assert _numbers(acts) == {380: "um eitt.", 381: "um flugrekstur.", 382: "um loftferðir.", 383: "fyrir hunda"}


def test_the_number_the_document_before_gets_must_be_certain():
    """Both 378 and 379 are free: without a number in its own margin nobody knows which it is."""
    acts = [_act(377, "Gjaldskrá", (700, "GJALDSKRÁ"), (700, "fyrir vatn")), _hidden(380, "Reglugerð um flugrekstur"), _act(381, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    y, own = (next(x.y for x in acts[1].lines if x.page == p) for p in (712, 711))
    assert [x["margin"] for x in b.tidy(acts, {712: _sheet((y, 380))})] == [380]
    acts = [acts[0], _hidden(380, "Reglugerð um flugrekstur"), acts[2]]
    assert b.tidy(acts, {711: _sheet((own, 378)), 712: _sheet((y, 380))}) == []
    assert _numbers(acts) == {377: "fyrir vatn", 378: "um eitt.", 380: "um flugrekstur.", 381: "fyrir hunda"}


def _charter(*after) -> st.Act:
    """A charter of a fund, which ends with names alone, and then a regulation."""
    return _act(172, "Skipulagsskrá fyrir minningarsjóð", (711, "SKIPULAGSSKRÁ"), (711, "fyrir minningarsjóð."), (711, "1. gr."), (711, "Alfreð Gíslason."),
                (711, "REGLUGERÐ"), *[(711, x) for x in after], (711, "1. gr."))


def test_a_regulation_begins_where_the_margin_has_the_next_free_number():
    acts = [_charter("um holræsi."), _act(175, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    y = next(x.y for x in acts[0].lines if x.text == "REGLUGERÐ")
    assert b.tidy(acts, {711: _sheet((y, 173))}) == []
    assert _numbers(acts) == {172: "fyrir minningarsjóð.", 173: "um holræsi.", 175: "fyrir hunda"} and _text(acts[0])[-1] == "Alfreð Gíslason."


def test_a_regulation_begins_where_the_name_of_one_that_was_not_found_stands():
    lost = _act(173, "Reglugerð um holræsi og holræsagjöld")
    acts = [_charter("7. nn", "um holræsi og holræsagjöld."), lost, _act(174, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    assert b.tidy(acts) == []
    assert _text(lost)[:3] == ["REGLUGERÐ", "7. nn", "um holræsi og holræsagjöld."] and _text(acts[0])[-1] == "Alfreð Gíslason."


@pytest.mark.parametrize("marks", [(), (172,), (415,)])
def test_a_heading_inside_a_document_with_no_number_of_its_own_is_part_of_it(marks):
    acts = [_charter("um úthlutun."), _act(175, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    y, whole = next(x.y for x in acts[0].lines if x.text == "REGLUGERÐ"), _text(acts[0])
    assert b.tidy(acts, {711: _sheet(*[(y, m) for m in marks])}) == [] and _text(acts[0]) == whole


def test_a_tariff_nobody_lists_is_not_reported():
    acts = [_hidden(380, "Reglugerð um eitt", name="um breytingu á gjaldskrá fyrir hafnarsjóð Hríseyjar."), _act(381, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    assert b.tidy(acts) == []


def test_a_listed_document_whose_name_is_illegible_gets_the_text_that_stands_in_its_place():
    lost = _act(381, "Regl")
    lost.problems.append("upphaf laganna fannst ekki")
    acts = [_hidden(380, "Reglugerð um eitt"), lost, _act(382, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    assert b.tidy(acts) == []
    assert _numbers(acts) == {380: "um eitt.", 381: "um flugrekstur.", 382: "fyrir hunda"} and len(acts) == 3
    assert lost.entry.title == "Reglugerð um flugrekstur" and lost.problems == ["númerið sést ekki, sett 381 eftir röðinni"]


@pytest.mark.parametrize("before, number", [([], 385), (["Ákvæði 2. gr. gilda.", "Torfi Jóhannsson."], None)])
def test_the_running_head_names_what_begins_at_the_top_of_the_page(before, number):
    one = _hidden(380, "Reglugerð um eitt")
    acts = [one, _act(389, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    sheet = _sheet((24, 385))
    sheet.lines = [[100, 40, 400, 9, x] for x in before] + [[*x[1:]] for x in one.lines if x.page == 712]
    left = b.tidy(acts, {712: sheet})
    assert (left == []) == (number is not None) and (385 in _numbers(acts)) == (number is not None)


def test_the_last_regulation_of_the_year_gets_the_number_in_the_margin():
    acts = [_hidden(380, "Reglugerð um eitt")]
    y = next(x.y for x in acts[0].lines if x.page == 712)
    assert b.tidy(acts, {712: _sheet((y, 381))}) == [] and _numbers(acts) == {380: "um eitt.", 381: "um flugrekstur."}


def test_a_mention_of_a_regulation_is_not_its_beginning():
    """Nr. 438 was taken to begin where nr. 407 repeals an older regulation of the same name."""
    one = _act(407, "Reglugerð um brottfellingu", (700, "REGLUGERÐ"), (700, "um brottfellingu."), (700, "1. gr."), (700, "Eftirtaldar falla úr gildi:"))
    wrong = _act(438, "Reglugerð um flugrekstur", (701, "Reglugerð nr. 362/1994, um flugrekstur."), (701, "2. gr."), *[(701, x) for _, x in SIGNED])
    acts = [one, wrong, _hidden(437, "Reglugerð um eitt"), _act(439, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    assert b.tidy(acts) == []
    assert _text(one)[-5:] == ["Reglugerð nr. 362/1994, um flugrekstur.", "2. gr.", *[x for _, x in SIGNED]] and set(one.columns) == {700, 701}
    assert _text(wrong)[:2] == ["REGLUGERÐ", "um flugrekstur."] and wrong.entry.nr == 438


def test_a_document_in_the_wrong_place_gives_up_the_number_the_margin_has_here():
    def acts(title, first):
        return [_act(358, "Gjaldskrá", (660, "GJALDSKRÁ"), (660, "fyrir vatn")), _act(369, title, (664, first), (664, "um stjórn bæjarmála.")), _act(360, "Gjaldskrá", (670, "GJALDSKRÁ"), (670, "fyrir ljós")),
                _hidden(368, "Reglugerð um eitt"), _act(370, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    tariff, regulation, unknown = acts("Samþykkt um stjórn", "SAMÞYKKT"), acts("Reglugerð um stjórn", "REGLUGERÐ"), acts("Reglugerð um stjórn", "REGLUGERÐ")
    y = next(x.y for x in tariff[3].lines if x.page == 712)
    here, there = {712: _sheet((y, 369))}, {664: _sheet((72, 359))}
    assert b.tidy(tariff, here) == [] and _numbers(tariff)[369] == "um flugrekstur." and _numbers(tariff)[359] == "um stjórn bæjarmála."
    assert b.tidy(regulation, here | there) == []
    assert (_numbers(regulation)[359], _numbers(regulation)[369]) == ("um stjórn bæjarmála.", "um flugrekstur.")
    assert b.tidy(unknown, here) == [] and _numbers(unknown) == _numbers(regulation)        # 359 is the one number free there


def test_the_running_heads_of_the_next_pages_name_a_regulation_whose_own_number_is_illegible():
    one = _hidden(380, "Reglugerð um eitt")
    one.lines[-3:-3] = [Line(713, 100, 72, 400, 9, "2. gr.")]
    acts = [one, _act(389, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    assert b.tidy(acts, {712: _sheet((30, 380)), 713: _sheet((30, 384), (400, 389))}) == []
    assert _numbers(acts)[384] == "um flugrekstur." and acts[-1].problems == []


def test_another_document_with_that_number_is_not_the_listed_regulation():
    act, reading = _act(72, "Reglur um reikningsskil", (122, "AUGLYSING"), (122, "um breytingu á gjaldskrá fyrir Vatnsveitu.")), st.Reading("Reglur um reikningsskil", "Reglur", date(1987, 1, 1), [], "x" * 60)
    assert b.why_not(act, reading) == "another document stands there"
    act.lines[0] = act.lines[0]._replace(text="REGLUR")
    assert b.why_not(act, reading) is None


@pytest.mark.parametrize("heading", ["11. febrúar 1986 REGLUGERÐ Nr. 383", "Nr. 383 REGLUR 12. febrúar 1987", "IS. desember 1991 REGLUGERÐ Nr. 383"])
def test_a_heading_with_the_number_in_the_same_line(heading):
    acts = [_hidden(380, "Reglugerð um eitt", heading=heading), _act(389, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    assert b.tidy(acts) == [] and _numbers(acts)[383] == "um flugrekstur." and acts[-1].problems == []


def test_the_next_page_belongs_to_the_regulation_that_has_not_ended():
    """The scanner missed the number of nr. 381, and its second page was taken for its beginning."""
    one = _hidden(380, "Reglugerð um eitt")
    one.lines = one.lines[:-len(SIGNED)]
    rest = _act(381, "38.19.31 19.08.03", (713, "2. gr."), (713, "Skammtur er tilgreint magn."), *[(713, x) for _, x in SIGNED])
    acts = [one, rest, _act(382, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    assert b.tidy(acts) == [] and _numbers(acts) == {380: "um eitt.", 381: "um flugrekstur.", 382: "fyrir hunda"}
    assert "Skammtur er tilgreint magn." in _text(rest) and rest.entry.title == "Reglugerð um flugrekstur"


def test_a_number_that_was_misread_goes_and_its_text_stays_with_the_document_before():
    one, false = _act(297, "Reglugerð um öryggi", (486, "REGLUGERÐ"), (486, "6. gr.")), _act(298, "Reglugerð fyrir Keflavíkurflugvöll", (487, "Reglugerð nr. 117 fellur niður."), *[(487, x) for _, x in SIGNED])
    acts = [one, false]
    b.drop(acts, {298, 299})
    assert acts == [one] and _text(one) == ["REGLUGERÐ", "6. gr.", "Reglugerð nr. 117 fellur niður.", *[x for _, x in SIGNED]] and set(one.columns) == {486, 487}


def _short(nr, page, name="Auglýsing um lögtak") -> st.Act:
    return _act(nr, name, (page, name.split()[0].upper()), (page, " ".join(name.split()[1:])), *[(page, x) for _, x in SIGNED])


def test_a_number_misread_in_the_table_is_put_right_by_its_place():
    """Nr. 51/1944 is "40" in the table: it stands between nr. 50 and nr. 52, and no other number is free there."""
    acts = [_short(49, 1), _short(50, 2), _short(40, 3, "Reglugerð um varnir"), _short(52, 4), _short(53, 5)]
    b.put_in_order(acts, {})
    assert [a.entry.nr for a in acts] == [49, 50, 51, 52, 53]
    assert acts[2].problems == ["númerið las 40 í yfirlitinu, sett 51 eftir röðinni"] and acts[1].problems == []


def test_the_margin_settles_a_misread_number_where_more_than_one_is_free():
    acts = [_short(230, 1), _short(934, 2), _short(235, 3), _short(236, 4)]
    b.put_in_order(acts, {2: _sheet((72, 234))})
    assert [a.entry.nr for a in acts] == [230, 234, 235, 236] and acts[1].problems == []


def test_a_misread_number_stays_where_nothing_settles_it():
    acts = [_short(230, 1), _short(934, 2), _short(235, 3), _short(236, 4)]
    b.put_in_order(acts, {})
    assert [a.entry.nr for a in acts] == [230, 934, 235, 236] and acts[1].problems == ["númerið er ekki í röð: milli 230 og 235"]


def test_a_number_is_not_taken_from_a_regulation_that_was_not_found():
    acts = [_short(230, 1), _short(934, 2), _short(232, 3), _short(236, 4), st.Act(st.Entry(231, None, None, "Reglugerð um annað", None, None), [], {})]
    b.put_in_order(acts, {})
    assert [a.entry.nr for a in acts] == [230, 934, 232, 236, 231]


def test_a_number_is_given_to_the_document_the_table_names_by_it():
    lost = st.Act(st.Entry(234, None, None, "Reglur um breyting á reglum fyrir veðdeild", None, None), [], {}, ["upphaf laganna fannst ekki"])
    acts = [_short(230, 1), _short(934, 2, "Reglur um breyting á reglum fyrir veðdeild"), _short(235, 3), _short(236, 4), lost]
    b.put_in_order(acts, {2: _sheet((72, 234))})
    assert [a.entry.nr for a in acts] == [230, 234, 235, 236]


def test_a_number_the_margin_has_between_its_neighbours_outweighs_the_table():
    """Nr. 53/1947 is "52" in the table. The head of the next page alone does not count: another document may begin there."""
    long = _act(52, "Reglugerð um holræsi", (2, "REGLUGERÐ"), (2, "um holræsi"), (3, "2. gr."), *[(3, x) for _, x in SIGNED])
    acts = [_short(51, 1), long, _short(54, 4)]
    b.put_in_order(acts, {3: _sheet((30, 53))})
    assert [a.entry.nr for a in acts] == [51, 52, 54]
    b.put_in_order(acts, {2: _sheet((72, 53))})
    assert [a.entry.nr for a in acts] == [51, 53, 54]


@pytest.mark.parametrize("table, printed, title", [
    # A row in the table read against the wrong number: the heading says what the text is.
    ("Gjaldskrá fyrir Keflavíkurflugvöll", ["REGLUGERÐ", "um dagvistarheimili fyrir börn."], "Reglugerð um dagvistarheimili fyrir börn"),
    ("Reglugerð fyrir Sundhöll Ísafjarðar", ["REGLUGERÐ", "um mat á hraðfrystum fiski til útflutnings."], "Reglugerð um mat á hraðfrystum fiski til útflutnings"),
    # A row that broke off.
    ("Hafnarreglugerð fyrir", ["HAFNARREGLUGERÐ", "fyrir Krossavíkurhöfn í Neshreppi utan Ennis."], "Hafnarreglugerð fyrir Krossavíkurhöfn í Neshreppi utan Ennis"),
    # The table is right: its name stands, and is not made longer by what follows the heading.
    ("Hleðslumerkjareglugerð", ["HLEÐSLUMERKJAREGLUGERÐ", "Samkvæmt 2. gr. laga nr. 38 30. júní 1942, um breyting á lögum nr. 80/1938."], "Hleðslumerkjareglugerð"),
    ("Reglugerð um bann við togveiðum út af Hvalbak", ["REGLUGERÐ", "um hann viö togveiöum ít af Hvalhak."], "Reglugerð um bann við togveiðum út af Hvalbak"),
    # Ink spots beside the name, and the number and date of the margin.
    ("Reglugerð um gerð og búnað", ["REGLUGERÐ", ". FVA", "um gerð og búnað almenningsbifreiða á fólksflutningaleiðum."], "Reglugerð um gerð og búnað almenningsbifreiða á fólksflutningaleiðum"),
    # A heading too badly read to take anything from.
    ("Reglugerð um úthlutun styrkja", ["REGLUGERÐ", "xk vlm hroo grk."], "Reglugerð um úthlutun styrkja"),
    # Not a regulation heading: the table decides.
    ("Reglugerð um eitt", ["GJALDSKRÁ", "Hitaveitu Blönduóss."], "Reglugerð um eitt")])
def test_the_name_is_the_one_printed_over_the_text(table, printed, title):
    act = _act(149, table, *[(232, x) for x in [*printed, "1. gr.", "Heimilt er að setja reglur."]], *[(232, x) for _, x in SIGNED])
    b.name_by_heading(act)
    assert act.entry.title == title


def test_a_regulation_whose_number_does_not_fit_its_place_is_not_used():
    act = _short(934, 2, "Reglugerð um eitt")
    act.problems.append("númerið er ekki í röð: milli 230 og 235")
    assert b.why_not(act, st.read_act(act, 1974)) == "the number does not fit its place"


def test_a_page_that_is_blank_in_the_scan_is_noted():
    act = _act(129, "Reglugerð um mælitæki", (317, "REGLUGERÐ"), (317, "um mælitæki."), (319, "2. gr."), (321, "3. gr."), *[(321, x) for _, x in SIGNED])
    pages = {p: _sheet() for p in range(317, 322)}
    for p in (317, 319, 321):
        pages[p].lines.append([100, 60, 400, 9, "texti"])
    b.tidy([act], pages)
    assert act.problems == ["bls. 318, 320 eru auðar í skannanum"]


def test_a_number_in_use_is_never_given_twice():
    acts = [_act(379, "Gjaldskrá", (700, "GJALDSKRÁ"), (700, "fyrir vatn")), _hidden(380, "Reglugerð um flugrekstur"), _act(381, "Gjaldskrá", (719, "GJALDSKRÁ"), (719, "fyrir hunda"))]
    y = next(x.y for x in acts[1].lines if x.page == 712)
    assert b.tidy(acts, {712: _sheet((y, 380))}) == [{"after": 380, "page": 712, "title": "REGLUGERÐ um flugrekstur.", "margin": 380}]
    assert set(_numbers(acts)) == {379, 380, 381}


def test_a_document_cut_too_late_gets_its_beginning_by_the_number_in_the_margin():
    acts = [_hidden(437, "Reglugerð um eitt", name="fyrir Akraneshöfn."), _act(438, "Norðurgarðs í Lambhúsasundi", (719, "Norðurgarðs í"), (719, "Lambhúsasundi"))]
    y = next(x.y for x in acts[0].lines if x.page == 712)
    assert b.tidy(acts, {712: _sheet((y, 438))}) == []
    assert _numbers(acts) == {437: "um eitt.", 438: "fyrir Akraneshöfn."} and _text(acts[1])[-1] == "Lambhúsasundi" and acts[1].entry.title == "Reglugerð fyrir Akraneshöfn"


@pytest.mark.parametrize("heading, index, name", [
    ("Reglugerð PS um framkvæmd tollgæzlu", "Reglugerð um framkvæmd tollgæzlu", "Reglugerð um framkvæmd tollgæzlu"),
    ("11. febrúar 1986 REGLUGERÐ Nr. 71 um auglýsingar í útvarpi", "", "Reglugerð um auglýsingar í útvarpi"),
    ("Nr. 72 REGLUR 12. febrúar 1987 um reikningsskil", "", "Reglur um reikningsskil"),
    ("Reglugerð um hækkun bóta almannatrygginga. li. SF", "", "Reglugerð um hækkun bóta almannatrygginga"),
    ("Reglugerð um breyting á reglugerð nr. 162/1949, um þjóðleikhús. áli", "", "Reglugerð um breyting á reglugerð nr. 162/1949, um þjóðleikhús"),
    ("Reglugerð um happdrætti, sbr. reglugerð nr. 36 10. febrúar 1972. ál", "", "Reglugerð um happdrætti, sbr. reglugerð nr. 36 10. febrúar 1972"),
    ("Reglugerð um innflutnings- og gjaldeyrisleyfi. \"eP", "", "Reglugerð um innflutnings- og gjaldeyrisleyfi"),
    ("Reglugerð um kaup á bifreiðum o. fl", "", "Reglugerð um kaup á bifreiðum o. fl"),
    ("Reglugerð um starfsemi. II", "", "Reglugerð um starfsemi. II"),
    ("Reglugerð um breyting á lögum, 37. gr. 4. mgr", "", "Reglugerð um breyting á lögum, 37. gr. 4. mgr"),
    ("477 HAFNARREGLUGERÐ 6. desember 1985 fyrir Reyðarfjarðarhöfn", "", "Hafnarreglugerð fyrir Reyðarfjarðarhöfn"),
    ("Reglugerð 7. nn r um breyting á reglugerð um gjaldeyrisverzlun", "Reglugerdå um breyting á reglugerð um gjaldeyrisverzlun", "Reglugerð um breyting á reglugerð um gjaldeyrisverzlun"),
    ("Reglugerð PS um framkvæmd tollgæzlu", "Reglugerð tollgælu. um framkvæmd 2", "Reglugerð um framkvæmd tollgæzlu"),
    ("Reglugerð a um breyting á reglugerð 14. júní 1933", "Reglugerð á breyting á reglugerð 14. júní 1933", "Reglugerð um breyting á reglugerð 14. júní 1933"),
    ("Reglur Í apríl um flokkun og merking á ull", "Reglur um flokkun og merking á ull", "Reglur um flokkun og merking á ull"),
    ("Reglugerð 2. febrúar 1935 um mjólk", "Reglugerð um mjólk", "Reglugerð 2. febrúar 1935 um mjólk"),
    ("Reglugerð fyrir Seðlabanka um lán", "Reglugerð um lán", "Reglugerð fyrir Seðlabanka um lán"),
])
def test_specks_between_the_first_word_and_the_rest_of_the_name(heading, index, name):
    assert b.name_of(heading, index) == name


def test_a_long_heading_does_not_take_long():
    """A pattern that may match nothing, repeated, tries every way to divide the rest of the line."""
    import time
    start = time.perf_counter()
    b.name_of("Reglugerð um breyting á reglugerð nr. 162/1949, um þjóðleikhús. " + "a b c d e f g h i j k l m n o p q r s t u v x y z " * 6 + "skrifstofuhald", "")
    assert time.perf_counter() - start < 1


@pytest.mark.parametrize("line, number", [
    ("477 HAFNARREGLUGERÐ 6. desember 1985", 477),
    ("6. desember 1985 HAFNARREGLUGERÐ Nr. 477", 477),
    ("Nr. 72 REGLUR 12. febrúar 1987", 72),
])
def test_number_and_date_on_the_line_of_the_heading(line, number):
    assert b._HEADING.fullmatch(line) and b._margin(st.Line(1, 60, 200, 440, 9, line), {})[0] == number


@pytest.mark.parametrize("line", ["Nr. 477 reglugerð 6. desember 1985", "sbr. 477 reglugerð 6. desember 1985", "12 REGLUGERÐIR 6. desember 1985"])
def test_a_line_that_mentions_a_regulation_is_no_heading(line):
    assert not b._HEADING.fullmatch(line)


@pytest.mark.parametrize("listed, noted, signature, when", [
    ((1935, 9, 1), (13, 9), "Atvinnu- og samgöngumálaráðuneytið, 13. september 1935.", (1935, 9, 13)),     # two against the table of contents
    ((1989, 1, 21), (21, 1), "Fjármálaráðuneytið, 27. janúar 1989.", (1989, 1, 21)),
    ((1968, 8, 23), (23, 8), "Félagsmálaráðuneytinu, 93. ágúst 1968.", (1968, 8, 23)),
    ((1996, 6, 1), (7, 6), "Umhverfisráðuneytinu, 7. júní 1996.", (1996, 6, 7)),
    (None, None, "Umhverfisráðuneytinu, 7. júní 1996.", (1996, 6, 7)),
    ((1935, 3, 15), None, "Atvinnu- og samgöngumálaráðuneytið, 15. marz 1935.", (1935, 3, 15)),
    ((1935, 3, 15), (15, 3), "", (1935, 3, 15)),
])
def test_the_date_two_of_three_places_agree_on(listed, noted, signature, when):
    act = _act(1, "Reglugerð um eitt", (1, "REGLUGERÐ"), (1, "um eitt"), (1, "1. gr."), (1, signature), (1, "Emil Jónsson."))
    act.noted = noted
    assert b.date_of(act, date(*listed) if listed else None, when[0]) == date(*when)


# ── from the volumes to the records ──────────────────────────────────────────

def _volume(path, *pages: list[tuple[float, float, str]]) -> None:
    import fitz
    pdf = fitz.open()
    for rows in pages:
        p = pdf.new_page(width=504, height=672)
        for x, y, text in rows:
            p.insert_text((x, y), text, fontsize=9, fontname="tiro", encoding=fitz.TEXT_ENCODING_LATIN)
    pdf.save(path)


@pytest.fixture
def lausnir_data(tmp_path, monkeypatch):
    import sys
    from scripts import import_reglugerdir as imp, read_bdeild as rb
    folder = tmp_path / "Urlausnir" / "Stjórnartíðindi" / "B-deild"
    folder.mkdir(parents=True)
    index = [(60, 60, "Nr."), (100, 60, "Dagsetning"), (230, 60, "Fyrirsögn"), (400, 60, "Blaðsíðutal"),
             (60, 80, "1"), (90, 80, "2. jan."), (150, 80, "Reglugerð um aðstöðugjald ............."), (420, 80, "1"),
             (60, 95, "2"), (90, 95, "2. jan."), (150, 95, "Gjaldskrá fyrir Hitaveitu Dalvíkur ............."), (420, 95, "2"),
             (60, 110, "3"), (90, 110, "2. jan."), (150, 110, "Reglur um lyfjabúðir ............."), (420, 110, "3")]
    for n in range(4, 13):
        index += [(60, 65 + 15 * n, str(n)), (90, 65 + 15 * n, "2. jan."), (150, 65 + 15 * n, f"Auglýsing um lögtak í hreppi {n} ............."), (420, 65 + 15 * n, str(n))]

    def document(nr, page, day, heading, name, office):
        return [(60, 40, f"Nr. {nr}"), (240, 40, str(page)), (360, 40, f"{day}. janúar 1962"), (210, 80, heading), (170, 95, name), (240, 120, "1. gr."),
                *[(70, 140 + 12 * i, "Heimilt er sveitarstjórnum að innheimta gjald þetta hjá öllum þeim, sem hér eru nefndir") for i in range(12)],
                (180, 320, f"{office}, {day}. janúar 1962."), (220, 340, "Gunnar Thoroddsen.")]
    _volume(folder / "Stjórnartíðindi 1962 - B-deild_útg1.0-OCR.pdf", [(100, 100, "Stjórnartíðindi 1962")], [(100, 100, "B-deild")], index,
            document(1, 1, 2, "REGLUGERÐ", "um aðstöðugjald.", "Félagsmálaráðuneytið"), document(2, 2, 2, "GJALDSKRÁ", "fyrir Hitaveitu Dalvíkur.", "Iðnaðarráðuneytið"),
            document(3, 3, 2, "REGLUR", "um lyfjabúðir.", "Heilbrigðisráðuneytið"),
            *[document(n, n, 2, "AUGLÝSING", f"um lögtak í hreppi {n}.", "Fjármálaráðuneytið") for n in range(4, 13)])
    # The scripts import each other by their bare names, so those are the modules to point at the made-up volume.
    for module in (rb, sys.modules["import_stjornartidindi"], sys.modules["read_stjornartidindi"]):
        monkeypatch.setattr(module, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(imp, "ROOT", tmp_path / "raw" / "reglugerdir")
    monkeypatch.setattr(imp, "CATALOG", tmp_path / "raw" / "reglugerdir" / "catalog")
    return tmp_path


def _records(root) -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (root / "raw" / "reglugerdir" / "bdeild").glob("*.json")}


def test_regulations_and_rules_are_written_and_nothing_else(lausnir_data):
    from scripts import read_bdeild as rb
    out = rb.run({1962}, catalog={}, corrections={}, workers=1)
    records = _records(lausnir_data)
    assert set(records) == {"0001-1962", "0003-1962"} and out["written"] == 2
    one = records["0001-1962"]
    assert (one["title"], one["kind"], one["date"]) == ("Reglugerð um aðstöðugjald", "Reglugerð", "1962-01-02")
    assert one["body"].startswith("1. gr. 1. mgr.\nHeimilt er sveitarstjórnum") and one["scan"][0]["file"].startswith("Stjórnartíðindi/B-deild/")
    assert one["scan"][0]["first"] == one["scan"][0]["last"] == 3


def test_a_name_the_catalogue_does_not_have_for_that_number_is_not_trusted(lausnir_data):
    from scripts import read_bdeild as rb
    out = rb.run({1962}, catalog={"1/1962": "Reglugerð um hundahald í Reykjavík.", "3/1962": "Reglur um lyfjabúðir."}, corrections={}, workers=1)
    assert set(_records(lausnir_data)) == {"0003-1962"}
    assert [(x["number"], x["why"]) for x in out["skipped"]] == [("1/1962", "the catalogue has another name for this number")]


def test_what_was_put_right_by_hand_counts(lausnir_data):
    from scripts import read_bdeild as rb
    rb.run({1962}, catalog={}, corrections={"1/1962": {"date": "1962-01-12", "title": "Reglugerð um aðstöðugjöld"}, "3/1962": {"no_such_act": True}}, workers=1)
    records = _records(lausnir_data)
    assert set(records) == {"0001-1962"}
    assert (records["0001-1962"]["title"], records["0001-1962"]["date"]) == ("Reglugerð um aðstöðugjöld", "1962-01-12")
    assert records["0001-1962"]["as_read"] == {"title": "Reglugerð um aðstöðugjald", "date": "1962-01-02"}


def test_the_table_in_the_first_part_covers_the_second(tmp_path, monkeypatch):
    """1984–1988 are in two parts with one table of contents, in the first. Its page numbers run past the end of that part."""
    import sys
    from scripts import read_bdeild  # noqa: F401 — puts the scripts on the path
    im, rd = sys.modules["import_stjornartidindi"], sys.modules["read_stjornartidindi"]
    monkeypatch.setattr(rd, "data_dir", lambda: tmp_path)
    index = [(60, 60, "Nr."), (100, 60, "Dagsetning"), (230, 60, "Fyrirsögn"), (400, 60, "Blaðsíðutal")]
    for n in range(1, 13):
        index += [(60, 65 + 15 * n, str(n)), (90, 65 + 15 * n, "2. jan."), (150, 65 + 15 * n, f"Auglýsing um lögtak í hreppi {n} ............."), (420, 65 + 15 * n, str(n))]
    page = lambda n: [(60, 40, f"Nr. {n}"), (240, 40, str(n)), (360, 40, "2. janúar 1984"), (210, 80, "AUGLÝSING"), (170, 95, f"um lögtak í hreppi {n}."),
                      *[(70, 140 + 12 * i, "Lögtak má fara fram hjá öllum þeim, sem hér eru nefndir á ábyrgð sveitarstjórnar") for i in range(12)]]
    parts = [tmp_path / f"Stjórnartíðindi 1984 - B-deild - {k}. hluti.pdf" for k in (1, 2)]
    _volume(parts[0], [(100, 100, "Stjórnartíðindi 1984")], [(100, 100, "B-deild")], index, *map(page, range(1, 7)))
    _volume(parts[1], *map(page, range(7, 13)))
    for part in parts:
        rd.save(part, rd.layer_words(part))
    acts, _ = im.read_year(1984, parts, {}, both_tables=True)
    assert {a.entry.nr: a.entry.first for a, _ in acts} == {n: n for n in range(1, 13)}


def test_a_dry_run_writes_nothing(lausnir_data):
    from scripts import read_bdeild as rb
    assert rb.run({1962}, catalog={}, corrections={}, workers=1, dry_run=True)["written"] == 0 and _records(lausnir_data) == {}


# ── into the regulation collection ───────────────────────────────────────────

RECORD = {"number": "81/1962", "title": "Reglugerð um aðstöðugjald", "kind": "Reglugerð", "date": "1962-06-21", "amends": None,
          "body": "1. gr. 1. mgr.\nHeimilt er sveitarstjórnum að innheimta aðstöðugjald í sveitarsjóð.", "preamble": None,
          "provisions": [{"num": 1, "text": "Heimilt er sveitarstjórnum að innheimta aðstöðugjald í sveitarsjóð.", "sub": []}],
          "page_start": 174, "page_end": 179, "page_offsets": [{"page": 174, "offset": 0, "field": "body"}], "scan": SCAN, "index": {"nr": 81}, "problems": ["grein 4 fannst ekki"]}


@pytest.fixture
def collection(tmp_path, monkeypatch):
    from scripts import import_reglugerdir as imp
    monkeypatch.setattr(imp, "ROOT", tmp_path)
    for d in ("api", "stjt", "eplica", "bdeild"):
        (tmp_path / d).mkdir()

    def put(folder: str, name: str, content) -> None:
        (tmp_path / folder / name).write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    imp.put = put
    yield imp
    del imp.put


def test_a_regulation_only_the_volume_has(collection):
    collection.put("bdeild", "0081-1962.json", RECORD)
    rows = {}
    rows |= collection.printed_rows(rows)
    d = collection.assemble("81/1962", rows["81/1962"], False, set())
    assert (d["court"], d["verdict_type"], d["summary"], str(d["document_date"])) == ("Rg.", "Reglugerð", "Reglugerð um aðstöðugjald", "1962-06-21")
    assert d["in_force"] is None and d["text_status"] == "original"            # nothing says whether it is in force, nor what changed it
    assert (d["page_start"], d["page_end"], d["url"]) == (174, 179, None) and d["page_offsets"] == RECORD["page_offsets"]
    assert d["raw_api_data"]["origin"] == "bdeild" and d["raw_api_data"]["scan"] == SCAN
    assert d["validation_errors"] == [{"field": "text", "message": "grein 4 fannst ekki"}]


def test_a_regulation_the_catalogue_names_but_has_no_text_of(collection):
    collection.put("bdeild", "0081-1962.json", RECORD | {"title": "Reglugerð um aðstöðugjald „.."})
    collection.put("api", "0081-1962.json", {"name": "0081/1962", "redirectUrl": "https://www.reglugerd.is/x", "originalDoc": None})
    row = {"name": "0081/1962", "title": "Reglugerð um aðstöðugjald.", "type": "base", "effectiveDate": "1962-06-30", "publishedDate": "1962-06-30"}
    assert collection.printed_rows({"81/1962": row}) == {}
    d = collection.assemble("81/1962", row, False, set())
    assert d["in_force"] is False and d["summary"] == "Reglugerð um aðstöðugjald." and str(d["document_date"]) == "1962-06-21"
    assert collection.assemble("81/1962", row, True, set())["in_force"] is True


def test_rules_are_named_so(collection):
    collection.put("bdeild", "0581-1995.json", RECORD | {"number": "581/1995", "title": "Reglur um húsnæði vinnustaða", "kind": "Reglur", "date": "1995-11-08"})
    d = collection.assemble("581/1995", collection.printed_rows({})["581/1995"], False, set())
    assert d["verdict_type"] == "Reglur"


_OLD_SITE = """<html><body><h1>Reglugerð um meðferð lyfja.</h1><div class="rinfo"></div><h3 class="article__title">1. gr.</h3><p>Lyf skal geyma þar sem börn ná ekki til og
gæta þess að þau séu ávallt vel merkt.</p><h3 class="article__title">2. gr.</h3><p>Reglugerð þessi öðlast gildi %s.</p><p>Heilbrigðisráðuneytið, 11. nóvember 1989.</p></body></html>"""


def _old_site(collection, takes_effect: str, recorded: str, printed: str | None = None) -> dict:
    collection.put("api", "0500-1989.json", {"name": "0500/1989", "redirectUrl": "https://www.reglugerd.is/x", "originalDoc": None})
    collection.put("eplica", "0500-1989.html", _OLD_SITE % takes_effect)
    collection.put("eplica", "0500-1989.meta.json", {"status": 200})
    if printed:
        collection.put("bdeild", "0500-1989.json", RECORD | {"number": "500/1989", "title": "Reglugerð um meðferð lyfja", "date": printed})
    return collection.assemble("500/1989", {"name": "0500/1989", "effectiveDate": recorded, "publishedDate": recorded}, False, set())


def test_a_text_the_website_has_stays_but_gets_the_printed_pages(collection):
    d = _old_site(collection, "þegar í stað", "1989-11-20", "1989-11-11")
    assert d["raw_api_data"]["origin"] == "eplica" and "börn ná ekki til" in d["body_text"] and d["text_status"] == "unamended"
    assert d["raw_api_data"]["scan"] == SCAN and d["page_start"] is None and str(d["document_date"]) == "1989-11-20"


@pytest.mark.parametrize("takes_effect, recorded, printed, when", [
    ("þegar í stað", "1989-06-30", "1989-11-11", "1989-11-11"),            # 30 June stands where reglugerd.is does not know the date
    ("þegar í stað", "1989-06-30", None, "1989-06-30"),                    # its volume has not been read
    ("þegar í stað", "1989-07-08", "1989-11-11", "1989-11-11"),            # and so do the first days of July
    ("30. júní 1990", "1990-06-30", "1989-11-11", "1990-06-30"),           # here the regulation says so itself
    ("þegar í stað", "1989-12-01", "1989-11-11", "1989-12-01"),            # published in December
    ("þegar í stað", "2010-05-02", "1989-11-11", "1989-11-11"),            # the day somebody changed the record
    ("þegar í stað", "0008-12-21", "1989-11-11", "1989-11-11"),            # no year at all
])
def test_a_made_up_date_gives_way_to_the_day_it_was_signed(collection, takes_effect, recorded, printed, when):
    assert str(_old_site(collection, takes_effect, recorded, printed)["document_date"]) == when


@pytest.mark.parametrize("recorded, signed, text, made_up", [
    (date(1995, 6, 30), date(1995, 6, 7), "öðlast þegar gildi", True), (date(1995, 6, 30), date(1995, 6, 30), "", False), (date(1995, 7, 8), date(1995, 6, 20), "", False),
    (date(1995, 7, 8), date(1995, 8, 31), "öðlast gildi 1. september 1995", True), (date(1996, 7, 1), date(1996, 2, 12), "gildir frá 1. júlí 1996", False),
    (date(1996, 7, 1), date(1996, 2, 12), "gildir frá 1. janúar 1996", True), (date(1964, 7, 6), date(1964, 7, 7), "", True), (date(1995, 6, 30), None, "", False),
    (date(1999, 2, 1), date(1998, 12, 11), "öðlast gildi 1. febrúar 1999", False), (date(1990, 1, 1), date(1989, 9, 13), "", False),
    (date(2016, 4, 13), date(1933, 10, 23), "", True), (date(8, 12, 21), date(2000, 1, 31), "", True), (date(1990, 5, 31), date(1999, 3, 26), "", True),      # 103/1933, 64/2000, 214/1999
    (date(1994, 1, 1), date(1994, 5, 31), "", False),                                                            # 310/1994 reaches back to New Year
    (date(1952, 6, 30), date(1952, 9, 16), "fjárhagsárið endar 30. júní 1952", True),                             # 180/1952: it cannot be of that day, whatever it says
])
def test_which_dates_are_made_up(recorded, signed, text, made_up):
    from engine.processors.reglugerd_parser import made_up_date
    assert made_up_date(recorded, signed, text) is made_up


def test_a_made_up_day_of_signature_gives_way_too(collection):
    """521/1998 was signed on 2 September; api.reglugerd.is says 8 July."""
    collection.put("api", "0081-1962.json", {"name": "0081/1962", "title": "Reglugerð um lyf", "text": "<p>1. gr.</p><p>Reglugerð þessi öðlast þegar gildi.</p>", "effectiveDate": "1962-06-30", "signatureDate": "1962-07-08", "publishedDate": "1962-06-30"})
    collection.put("bdeild", "0081-1962.json", RECORD | {"date": "1962-09-02"})
    d = collection.assemble("81/1962", {"name": "0081/1962", "title": "Reglugerð um lyf"}, True, set())
    assert str(d["document_date"]) == d["raw_api_data"]["signature_date"] == "1962-09-02"


def test_an_amendment_in_print_is_known_to_the_regulation_it_changes(collection):
    collection.put("bdeild", "0081-1962.json", RECORD)
    collection.put("bdeild", "0099-1963.json", RECORD | {"number": "99/1963", "title": "Reglugerð um breyting á reglugerð nr. 81/1962 um aðstöðugjald", "amends": "81/1962"})
    collection.put("bdeild", "0100-1963.json", RECORD | {"number": "100/1963", "title": "Reglugerð um breyting á reglugerð nr. 81/1962 um hundahald", "amends": "81/1962"})     # a misread number
    collection.put("bdeild", "0101-1963.json", RECORD | {"number": "101/1963", "title": "Reglugerð um breyting á reglugerð nr. 81/1962", "amends": "81/1962"})
    assert collection.amendment_index()["81/1962"] == {"99/1963", "101/1963"}


def test_rules_have_a_place_in_the_scope_tree_and_are_found_by_number():
    from engine.config.source_groups import validate_catalog
    from engine.config.sources import get_config
    from engine.search.case_lookup import parse_case_query
    validate_catalog()
    assert "Reglur" in get_config("reglugerdir").verdict_types_allowed
    for said in ("reglur nr. 581/1995", "reglna nr. 581/1995", "reglum nr. 581/1995"):
        q = parse_case_query(said)
        assert (q.court, q.rest) == ("Rg.", "")
