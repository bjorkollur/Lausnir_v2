"""Acts cut out of the printed volumes of Stjórnartíðindi, section A.

The fixtures are the words of real pages with their positions, as the scans' text layer has them."""
import json
import re
from datetime import date
from pathlib import Path

import pytest

from engine.processors import stjornartidindi as st

FIXTURES = Path(__file__).parent / "fixtures" / "stjornartidindi"


def words(year: int, *pages: int) -> list[list]:
    volume = json.loads((FIXTURES / f"{year}.json").read_text(encoding="utf-8"))
    return [volume[str(p)] for p in pages]


def entry(nr, title, first, last=None, day=1, month=1):
    return st.Entry(nr, day, month, title, first, last or first)


# ── the printed table of contents ────────────────────────────────────────────

def test_the_index_gives_number_date_title_and_pages():
    entries = st.read_index(words(1955, 3))
    assert [e.nr for e in entries] == [11, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 13, 14, 15, 16, 17, 18, 19]
    by_nr = {e.nr: e for e in entries}
    assert by_nr[3] == st.Entry(3, 6, 3, "Lög um skógrækt", 2, 7)
    assert by_nr[4].title == "Lög um breyting á lögum nr. 116 30. des. 1943, um ættaróðal og erfðaábúð"
    assert (by_nr[4].first, by_nr[4].last) == (7, 8) and (by_nr[8].first, by_nr[8].last) == (18, 18)


def test_same_date_in_the_index_is_the_date_above():
    by_nr = {e.nr: e for e in st.read_index(words(1955, 3))}
    assert (by_nr[5].day, by_nr[5].month) == (14, 3) == (by_nr[4].day, by_nr[4].month)


def test_the_index_of_a_modern_volume():
    by_nr = {e.nr: e for e in st.read_index(words(1987, 4))}
    assert (by_nr[25].title, by_nr[25].first, by_nr[25].last) == ("Vaxtalög", 39, 42)
    assert (by_nr[22].day, by_nr[22].month, by_nr[22].first) == (25, 3, 37)


def test_the_index_of_an_old_volume():
    by_nr = {e.nr: e for e in st.read_index(words(1905, 4))}
    assert set(range(2, 26)) <= set(by_nr)
    assert (by_nr[14].day, by_nr[14].month, by_nr[14].first, by_nr[14].last) == (20, 10, 132, 143)
    assert (by_nr[23].first, by_nr[23].last) == (168, 169)


# ── a page: text on one side, margin notes on the other ──────────────────────

def test_margin_notes_are_kept_out_of_the_text():
    sheet = st.lay_out(words(1955, 34)[0])
    text = [line[4] for line in sheet.lines]
    assert "4. gr." in text and any(t.startswith("Lög þessi öðlast þegar gildi. Jafnframt") for t in text)
    assert not any("marz Lög" in t or t.startswith("8 L") for t in text)
    assert [nr for _, nr in sheet.marks] == [7, 8]


def test_margin_notes_on_the_right_hand_side():
    sheet = st.lay_out(words(1955, 33)[0])
    assert any(line[4].endswith("ekki fæðingarstyrk.") for line in sheet.lines)
    assert [nr for _, nr in sheet.marks] == [6, 7]


def test_a_running_head_names_the_act_and_is_not_text():
    sheet = st.lay_out(words(1987, 66)[0])
    assert [nr for _, nr in sheet.marks] == [27, 28]
    assert not any("mars 1987" in line[4] and "Nr." in line[4] for line in sheet.lines)


# ── cutting ──────────────────────────────────────────────────────────────────

def sheets(year, *pages):
    return [st.lay_out(w) for w in words(year, *pages)]


def text_of(act):
    return " ".join(line.text for line in act.lines)


def test_two_acts_on_a_page_are_kept_apart():
    entries = [entry(6, "Auglýsing um viðbótarsamning við milliríkjasamninginn", 15, 17), entry(7, "Lög um breyting á lögum nr. 25/1946, um landshöfn í Keflavíkur- og Njarðvíkurhreppum", 17, 18),
               entry(8, "Lög um breyting á lögum nr. 29 23. apríl 1946, um hafnargerðir og lendingarbætur", 18)]
    acts = {a.entry.nr: a for a in st.cut(dict(zip((17, 18), sheets(1955, 33, 34))), entries)}
    assert text_of(acts[7]).startswith("LÖG um breyting á lögum nr. 25/1946")
    assert "Hafnarreglugerð" not in text_of(acts[7]) and "Lónkots" not in text_of(acts[7])
    assert "Jafnframt eru úr gildi numin lög nr. 55" in text_of(acts[7])
    assert text_of(acts[8]).startswith("LÖG um breyting á lögum nr. 29 23. apríl 1946")
    assert not acts[7].problems and not acts[8].problems


def test_an_act_that_cannot_be_found_says_so():
    acts = st.cut(dict(zip((17, 18), sheets(1955, 33, 34))), [entry(9, "Lög um Brunabótafélag Íslands", 18)])
    assert acts[0].lines == [] and acts[0].problems


def test_the_danish_text_on_the_facing_page_is_left_out():
    pages = dict(zip((132, 133, 134), sheets(1905, 144, 145, 146)))
    act = st.cut(pages, [entry(14, "Lög um fyrning skulda og annara kröfurjettinda", 132, 143)])[0]
    assert "Þessar kröfur fyrnast á 4 árum" in text_of(act)
    assert "Forældelse" not in text_of(act) and "Fordring" not in text_of(act)


# ── reading one act ──────────────────────────────────────────────────────────

def test_an_amending_act_is_read_into_articles():
    e = entry(8, "Lög um breyting á lögum nr. 29 23. apríl 1946, um hafnargerðir og lendingarbætur", 18, day=22, month=3)
    act = st.read_act(st.cut({18: sheets(1955, 34)[0]}, [e])[0], 1955)
    assert act.title == "Lög um breyting á lögum nr. 29 23. apríl 1946, um hafnargerðir og lendingarbætur"
    assert act.date == date(1955, 3, 22) and act.kind == "Breytingalög"
    assert [p["num"] for p in act.provisions] == [1, 2]
    assert act.provisions[0]["text"].startswith("2. gr. laganna breytist þannig:\na. Á eftir 46. tölulið")
    assert act.provisions[1]["text"] == "Lög þessi öðlast þegar gildi."
    assert "Gjört í Reykjavík, 22. marz 1955." in act.body and "gjörir kunnugt" not in act.body


def test_chapters_titles_and_paragraphs():
    act = st.read_act(st.cut({100: sheets(1987, 120)[0]}, [entry(50, "Umferðarlög", 100, 130, 30, 3)])[0], 1987)
    assert act.title == "Umferðarlög" and act.kind == "Lög"
    first, second = act.provisions[:2]
    assert (first["num"], first["title"], first["chapter"]) == (1, "Gildissvið.", "I. GILDISSVIÐ O.FL.")
    assert [s["text"][:24] for s in first["sub"]] == ["Ákvæði laga þessara gild", "Þar sem vegur er fyrir s", "Ákvæði laganna gilda ein"]
    assert second["title"] == "Skilgreiningar."


def test_an_article_continues_over_the_page():
    pages = dict(zip((132, 133, 134), sheets(1905, 144, 145, 146)))
    act = st.read_act(st.cut(pages, [entry(14, "Lög um fyrning skulda og annara kröfurjettinda", 132, 143, 20, 10)])[0], 1905)
    assert act.title == "Lög um fyrning skulda og annara kröfurjettinda"
    assert act.provisions[0]["sub"][0]["text"].endswith("fellur úr gildi fyrir fyrning.")
    assert [o["printed"] for o in act.page_offsets] == [132, 134]


@pytest.mark.parametrize("title, kind", [
    ("Lög um skógrækt", "Lög"), ("Umferðarlög", "Lög"), ("Lög um breyting á lögum nr. 1/1950", "Breytingalög"),
    ("Lög um viðauka við lög nr. 1/1950", "Breytingalög"), ("Bráðabirgðalög um breyting á lögum nr. 2/1960", "Bráðabirgðalög"),
    ("Forsetaúrskurður um skipting starfa ráðherra", "Forsetaúrskurður"), ("Auglýsing um liti íslenska fánans", "Auglýsing"),
    ("Tilskipun um að vernd sú", "Tilskipun"), ("Lög um afnám laga nr. 49 20. apríl 1963", "Lög"),
])
def test_kinds(title, kind):
    assert st.kind_of(title) == kind


@pytest.mark.parametrize("title, left_out", [
    ("Fjárlög fyrir árið 1955", True), ("Fjáraukalög fyrir árið 1952", True), ("Forsetabréf um að Alþingi skuli koma saman til framhaldsfunda", True),
    ("Auglýsing um meðferð forsetavalds í fjarveru forseta Íslands", True), ("Konungleg auglýsing um að konungur sje kominn heim aptur og tekinn við ríkisstjórn", True),
    ("Lög um samþykkt á ríkisreikningnum fyrir árið 1952", False), ("Forsetaúrskurður um fánadaga og fánatíma", False), ("Lög um fjárreiður ríkisins", False),
])
def test_budgets_and_notices_of_absence_are_left_out(title, left_out):
    assert st.left_out(title) is left_out


# ── what poor scans do ───────────────────────────────────────────────────────

def line(text, x0=250.0, x1=270.0, page=10, y=100.0):
    return st.Line(page, x0, y, x1, 9.0, text)


def articles(*texts):
    """An act of centred article numbers, each followed by a line of text."""
    lines = [line("LÖG", 240, 275), line("um próf.", 230, 290)]
    for t in texts:
        lines += [line(t), line("Hér stendur ein lína af texta sem nær yfir alla síðuna.", 80, 450)]
    act = st.Act(entry(1, "Lög um próf", 10), lines, {10: (60.0, 455.0)})
    return st.read_act(act, 1955)


def test_misread_article_numbers_follow_the_order():
    act = articles("1. gr.", "2. gr.", "3. gr.", "á. gr.", "ð. gr.", "6. er.", "1. gr.", "gr.", "Y. gr. i")
    assert [p["num"] for p in act.provisions] == [1, 2, 3, 4, 5, 6, 7, 8, 9]
    assert act.problems == []


def test_a_missing_article_is_reported():
    act = articles("1. gr.", "2. gr.", "4. gr.")
    assert [p["num"] for p in act.provisions] == [1, 2, 4]
    assert act.problems == ["grein 3 fannst ekki"]


def test_a_notice_without_articles_gets_its_heading():
    sheet = st.lay_out(words(1955, 150)[0])
    e = entry(67, "Auglýsing um breyting á forsetaúrskurði frá 11. september 1953, um skipun og skipting starfa ráðherra o. fl", 134)
    act = st.read_act(st.cut({134: sheet}, [e])[0], 1955)
    assert act.title.startswith("Auglýsing um breyting á forsetaúrskurði") and len(act.title) < 160
    assert not act.problems and act.body and not act.body.startswith("AUGL")


def test_an_act_on_another_page_than_the_index_says_is_found():
    pages = dict(zip((17, 18), sheets(1955, 33, 34)))
    seven = entry(7, "Lög um breyting á lögum nr. 25/1946, um landshöfn í Keflavíkur- og Njarðvíkurhreppum", 17, 18)
    act = {a.entry.nr: a for a in st.cut(pages, [seven, entry(8, "Lög um breyting á lögum nr. 29 23. apríl 1946, um hafnargerðir og lendingarbætur", 1840)])}[8]
    assert text_of(act).startswith("LÖG um breyting á lögum nr. 29")


def test_an_act_the_index_lost_is_found_by_its_number_in_the_margin():
    pages = dict(zip((17, 18), sheets(1955, 33, 34)))
    acts = {a.entry.nr: a for a in st.cut(pages, [entry(7, "Lög um breyting á lögum nr. 25/1946, um landshöfn í Keflavíkur- og Njarðvíkurhreppum", 17, 18)], fill=True)}
    assert text_of(acts[8]).startswith("LÖG um breyting á lögum nr. 29")
    assert acts[8].entry.title == "Lög um breyting á lögum nr. 29 23. apríl 1946, um hafnargerðir og lendingarbætur"
    assert (acts[8].entry.day, acts[8].entry.month) == (22, 3)


def test_the_running_head_of_a_right_hand_page():
    sheet = st.lay_out(json.loads((FIXTURES / "1987.json").read_text(encoding="utf-8"))["b21"])
    assert [nr for _, nr in sheet.marks] == [92, 93, 94]                # and two short acts further down
    assert sheet.lines[0][4].startswith("17. gr")


def test_danish_tables_of_contents_are_skipped():
    assert st.read_index(words(1905, 5)) == []


@pytest.mark.parametrize("printed, title", [
    (["L Ö G", "um próf."], "Lög um próf"), (["N Ha L 6 g", "um próf."], "Lög um próf"), (["Lög um próf. ForseTr ÍsLanDs"], "Lög um próf"),
    (["Lög um próf.", "V jer Christian hinn N íundi, af guðs náð"], "Lög um próf"), (["PRÓFLÖG."], "Próflög"),
])
def test_headings(printed, title):
    lines = [line(t) for t in printed] + [line("1. gr."), line("Texti.", 80, 450)]
    index = "Próflög" if "PRÓF" in printed[0] else "Lög um próf"
    act = st.read_act(st.Act(entry(1, index, 10), lines, {10: (60.0, 455.0)}), 1905)
    assert act.title == title and not act.problems


# ── the order of articles ────────────────────────────────────────────────────

@pytest.mark.parametrize("read, meant", [
    ([1, 2, 3], [1, 2, 3]),
    ([1, 2, None, 4], [1, 2, 3, 4]),
    ([1, 2, 1, 3, 4], [1, 2, None, 3, 4]),                  # a new wording quoted in an amending act
    ([1, None, 2, 3, 4], [1, None, 2, 3, 4]),               # a speck that looks like "gr."
    ([1, 2, 3, 8, 9, 10], [1, 2, 3, 8, 9, 10]),             # a page of the scan is unreadable
    ([1, 2, 3, 4, 5, 6, 1, 8], [1, 2, 3, 4, 5, 6, 7, 8]),   # 1 for 7
    ([28, 29, 30, 81, 32], [28, 29, 30, 31, 32]),           # 8 for 3
    ([None, 2, 3], [1, 2, 3]),
])
def test_article_numbers_are_settled_by_the_whole_order(read, meant):
    assert st.settle(read) == meant


# ── what whole volumes showed ────────────────────────────────────────────────

def test_a_date_inside_a_title_does_not_start_an_entry():
    found = {e.nr: e for e in st.read_index(words(1987, 3))}
    assert found[10].title == "Lög um breyting á lögum um fasteigna- og skipasölu, nr. 34 5. maí 1986"
    assert (found[10].day, found[10].month, found[10].first) == (26, 2, 22)
    assert found[13].title.startswith("Lög um umboðsmann Alþingis")
    assert 5 not in found or found[5].title != "1986"


def test_page_numbers_after_a_dotted_line_need_no_column():
    row = [(20, 100, 30, 108, "50"), (35, 100, 45, 108, "30."), (47, 100, 70, 108, "mars"), (75, 100, 140, 108, "Umferðarlög"),
           (142, 100, 300, 108, "................"), (302, 100, 340, 108, "100—130")]
    head = [(20, 80, 30, 88, "Nr."), (35, 80, 70, 88, "Dagsetning"), (75, 80, 120, 88, "Fyrirsögn"), (310, 80, 350, 88, "Blaðsíðutal")]
    assert st.read_index([head + row]) == [entry(50, "Umferðarlög", 100, 130, 30, 3)]


def test_loose_word_spacing_is_not_two_columns():
    text = [line[4] for line in sheets(1955, 33)[0].lines]
    assert any(re.search(r"^um breyting á lögum nr. \d+", t) for t in text)
    rows = [[(20, y, 200, y + 8, "Orð"), (205, y, 236, y + 8, "og"), (246 + 8 * (y % 7), y, 300, y + 8, "bil"), (302, y, 440, y + 8, "áfram")] for y in range(100, 220, 12)]
    assert [line[4] for line in st.lay_out([w for r in rows for w in r]).lines] == ["Orð og bil áfram"] * 10


def test_numbers_of_list_items_are_not_margin_notes():
    text = [line[4] for line in sheets(1905, 146)[0].lines]
    assert any(re.match(r"\W*1\W* Kröfur", t) for t in text) and any(re.match(r"\W*5\W* .*Kröfur samkvæmt|\W*3\W* Kröfur", t) for t in text)


def test_a_treaty_in_two_columns_is_read_column_by_column():
    text = " ".join(line[4] for line in sheets(1955, 151)[0].lines)
    assert "Ríkisstjórn Íslands og ríkisstjórn Sví- þjóðar hafa ákveðið að gera með sér sér- stakan samning" in text


@pytest.mark.parametrize("read, meant", [
    ([49, 50, 1, 52, 53], [49, 50, 51, 52, 53]), ([85, 86, 87, 86, 89], [85, 86, 87, 88, 89]), ([73, 74, 78, 76, 77], [73, 74, 75, 76, 77]),
])
def test_one_misread_number_inside_a_long_act(read, meant):
    before = list(range(1, read[0]))
    assert st.settle(before + read) == before + meant


def test_an_article_heading_the_scanner_dropped_is_placed_by_the_gap_it_left():
    sheet = dict(zip((132, 134), sheets(1905, 144, 146)))
    e = entry(14, "Lög um fyrning skulda og annara kröfurjettinda", 132, 134, 20, 10)
    act = st.read_act(st.cut(sheet, [e])[0], 1905)
    by = {p["num"]: p for p in act.provisions}
    assert [p["num"] for p in act.provisions] == [1, 2, 3, 4, 5]
    assert by[2]["text"].startswith("Þessar kröfur fyrnast á 20 árum") and by[3]["text"].startswith("Þessar kröfur fyrnast á 4 árum")
    assert act.problems == ["greinarnúmer 2–3 ólæsileg, sett eftir bili á síðunni"]


def test_a_missing_article_without_a_gap_stays_missing():
    act = articles("1. gr.", "2. gr.", "4. gr.")
    assert act.problems == ["grein 3 fannst ekki"]


def test_gaps_near_the_middle_of_loose_lines_are_not_a_gutter():
    text = [line[4] for line in sheets(1955, 43)[0].lines]
    assert "um breyting á lögum nr. 44 19. júní 1933, um stofnun happdrættis fyrir Ísland." in text


def test_a_page_range_that_starts_left_of_its_column():
    head = [(20, 80, 30, 88, "Nr."), (35, 80, 70, 88, "Dagsetning"), (75, 80, 120, 88, "Fyrirsögn"), (310, 80, 350, 88, "Blaðsíðutal")]
    row = [(20, 100, 30, 108, "97"), (35, 100, 45, 108, "31."), (47, 100, 70, 108, "des."), (75, 100, 90, 108, "Lög"), (92, 100, 100, 108, "um"),
           (102, 100, 140, 108, "vörugjald"), (142, 100, 280, 108, "................"), (284, 100, 306, 108, "1030—"), (310, 100, 330, 108, "1033")]
    assert st.read_index([head + row]) == [entry(97, "Lög um vörugjald", 1030, 1033, 31, 12)]


def test_a_number_misread_in_the_index_yields_to_the_page_itself():
    pages = dict(zip((17, 18), sheets(1955, 33, 34)))
    seven = "Lög um breyting á lögum nr. 25/1946, um landshöfn í Keflavíkur- og Njarðvíkurhreppum"
    eight = "Lög um breyting á lögum nr. 29 23. apríl 1946, um hafnargerðir og lendingarbætur"
    acts = st.cut(pages, [entry(7, seven, 17, 18), entry(3, eight, 18)])
    assert [(a.entry.nr, a.problems[:1]) for a in acts] == [(7, []), (8, ["yfirlitið segir nr. 3, síðan sjálf nr. 8"])]
    acts = st.cut(pages, [entry(7, seven, 17, 18), entry(3, eight, 18), entry(8, eight, 18)])        # listed twice, once misread
    assert [(a.entry.nr, a.problems) for a in acts] == [(7, []), (8, [])]


def test_page_numbers_are_carried_back_to_the_first_page():
    blank = st.Sheet([], [], [])
    def page(n):
        return st.Sheet([[80, 80, 440, 9, "Hér stendur texti."]], [], [[250, 30, 260, 9, str(n)]])
    assert st.number_sheets([blank, blank, blank, blank, page(3), page(4), page(5), page(6), page(7)]) == [None, None, 1, 2, 3, 4, 5, 6, 7]
    assert st.number_sheets([blank, page(691), page(692), page(693), page(694), page(695)]) == [690, 691, 692, 693, 694, 695]


# ── paragraphs, lists and definitions ────────────────────────────────────────

def article_of(*rows):
    """One article: its lines as (left edge, right edge, text) on a page whose text runs from 60 to 455."""
    lines = [line("LÖG", 240, 275), line("um próf.", 230, 290), line("1. gr.")]
    lines += [line(t, x0, x1, y=120 + 11 * i) for i, (x0, x1, t) in enumerate(rows)]
    act = st.read_act(st.Act(entry(1, "Lög um próf", 10), lines, {10: (60.0, 455.0)}), 1987)
    return [s["text"] for s in act.provisions[0]["sub"]]


def test_a_new_paragraph_after_a_list():
    assert article_of((80, 300, "Umsókn skal fylgja:"), (80, 454, "a. Vottorð um að umsækjandi hafi lokið því prófi sem krafist"), (92, 200, "er í lögum þessum."),
                      (80, 250, "b. Sakavottorð."), (80, 454, "Ráðherra getur sett nánari reglur um þau gögn sem fylgja"), (60, 120, "skulu umsókn.")) == [
        "Umsókn skal fylgja:\na. Vottorð um að umsækjandi hafi lokið því prófi sem krafist er í lögum þessum.\nb. Sakavottorð.",
        "Ráðherra getur sett nánari reglur um þau gögn sem fylgja skulu umsókn."]


def test_definitions_keep_their_words():
    assert article_of((80, 130, "Akbraut:"), (80, 330, "Sá hluti vegar, sem ætlaður er fyrir umferð ökutækja."), (80, 125, "Akrein:"),
                      (80, 454, "Hver og ein af samhliða reinum, sem akbraut er skipt í að endilöngu með merkjum eða er"), (60, 220, "nægilega breið fyrir umferð bifreiða.")) == [
        "Akbraut: Sá hluti vegar, sem ætlaður er fyrir umferð ökutækja.",
        "Akrein: Hver og ein af samhliða reinum, sem akbraut er skipt í að endilöngu með merkjum eða er nægilega breið fyrir umferð bifreiða."]


def test_a_paragraph_inside_a_list_item_stays_there():
    assert article_of((96, 300, "Þessar kröfur fyrnast:"), (66, 454, "1. Krafa á hendur banka um endurgjald á fje, er lagt hefur verið í"), (80, 200, "sjóðinn til geymslu."),
                      (90, 454, "Banki telst hver sá, sem samkvæmt tilkynningu til skránna rekur"), (80, 140, "bankaatvinnu."), (66, 250, "2. Krafa um lífeyri.")) == [
        "Þessar kröfur fyrnast:\n1. Krafa á hendur banka um endurgjald á fje, er lagt hefur verið í sjóðinn til geymslu. "
        "Banki telst hver sá, sem samkvæmt tilkynningu til skránna rekur bankaatvinnu.\n2. Krafa um lífeyri."]


def test_the_title_repeated_at_the_foot_of_a_page_is_not_text():
    pages = dict(zip((132, 134), sheets(1905, 144, 146)))
    act = st.read_act(st.cut(pages, [entry(14, "Lög um fyrning skulda og annara kröfurjettinda", 132, 134, 20, 10)])[0], 1905)
    assert "Lög 20. október" not in act.body


def test_a_running_head_with_a_misread_number():
    head = [(22, 30, 60, 38, "30."), (62, 30, 90, 38, "mars"), (92, 30, 120, 38, "1987"), (200, 30, 220, 38, "131"), (380, 30, 395, 38, "Nr."), (397, 30, 412, 38, "S1")]
    text = [(22, y, 412, y + 9, "Orð") for y in range(60, 100, 11)]
    sheet = st.lay_out(head + text)
    assert [line[4] for line in sheet.lines] == ["Orð"] * 4
    assert [nr for _, nr in sheet.marks] == [51]


@pytest.mark.parametrize("printed, index, title", [
    (["Lög", "bændaskóla."], "Lög um bændaskóla", "Lög um bændaskóla"),
    (["Log", "um hefð."], "Lög um hefð", "Lög um hefð"),
    (["L þó og", "un þingsköp handa Alþingi."], "L þó og un þingsköp handa Alþingi", "Lög um þingsköp handa Alþingi"),
    (["Sn", "Fjárlög", "fyrir árin 1906 og 1907."], "Fjárlög fyrir árin 1906 og 1907", "Fjárlög fyrir árin 1906 og 1907"),
])
def test_ornate_headings_are_mended(printed, index, title):
    lines = [line(t) for t in printed] + [line("Vjer Christian hinn Níundi, af guðs náð"), line("1. gr."), line("Texti.", 80, 450)]
    assert st.read_act(st.Act(entry(1, index, 10), lines, {10: (60.0, 455.0)}), 1905).title == title


def test_a_number_marked_nr_needs_no_day_below_it():
    text = [w for y in range(60, 220, 11) for w in ((70, y, 200, y + 9, "Hér"), (204, y, 300, y + 9, "standa"), (304, y, 455, y + 9, "orð"))]
    assert st.lay_out([(42, 92, 56, 100, "Nr."), (58, 92, 64, 100, "43."), (44, 117, 64, 125, "nóvbr."), *text]).marks == [(96.0, 43)]
    assert st.lay_out([(42, 92, 56, 100, "20."), (44, 102, 64, 110, "október."), *text]).marks == []


def test_an_act_the_index_lost_is_found_by_its_name_at_the_foot():
    rows = [[232, 84.0, 290, 14, "Sr Fátækralög."], [70, 110.0, 455, 9, "Vjer Christian hinn Níundi, af guðs náð Danmerkur konungur,"], [250, 130.0, 270, 9, "1. gr."],
            [100, 142.0, 455, 9, "Sjerhver maður er skyldur til að framfæra sjálfan sig og börn sín."]]
    acts = st.cut({264: st.Sheet(rows, [(653.0, 44)], [], 70.0, 455.0)}, [entry(50, "Lög um atvinnu við siglingar", 334)], fill=True)
    assert [(a.entry.nr, a.entry.title, a.entry.first) for a in acts if a.lines] == [(44, "Fátækralög", 264)]


def test_a_new_heading_quoted_by_an_amending_act_belongs_to_that_article():
    lines = [line("LÖG", 240, 275), line("um próf.", 230, 290), line("1. gr.", y=110), line("Fyrirsögn VI. kafla laganna orðist svo:", 80, 260, y=121),
             line("Um skilorðsbundna frestun ákæru.", 190, 330, y=132), line("2. gr.", y=150), line("56. gr. laganna orðist svo:", 80, 200, y=161)]
    act = st.read_act(st.Act(entry(1, "Lög um próf", 10), lines, {10: (60.0, 455.0)}), 1955)
    assert [(p["num"], p.get("title")) for p in act.provisions] == [(1, None), (2, None)]
    assert act.provisions[0]["text"] == "Fyrirsögn VI. kafla laganna orðist svo:\nUm skilorðsbundna frestun ákæru."


# ── the volumes 1945–2000: numbers and dotted lines the scanner misread in the index ─────────────────────

def index(*rows):
    """A table of contents from (number, date, title, pages) as printed; a long title may take two lines."""
    out = [(20, 80, 30, 88, "Nr."), (45, 80, 85, 88, "Dagsetning"), (100, 80, 150, 88, "Fyrirsögn"), (400, 80, 450, 88, "Blaðsíðutal")]
    y = 100
    for number, when, title, pages in rows:
        x = 100
        out += [(20, y, 32, y + 8, number)] + [(45 + 20 * i, y, 60 + 20 * i, y + 8, w) for i, w in enumerate(when.split())]
        for word in [*title.split(), *([] if "..." in title or "eee" in title else ["............"])]:
            out.append((x, y, x + 4 * len(word), y + 8, word))
            x += 4 * len(word) + 3
        out.append((410, y, 440, y + 8, pages))
        y += 12
    return out


def numbers(*rows):
    return {e.title: e.nr for e in st.read_index([index(*rows)])}


def test_a_number_read_twice_belongs_to_the_act_in_its_place():
    found = numbers(("70", "20. maí", "Lög um tékka", "150-151"), ("71", "20. maí", "Lög um heilsugæslu", "152-153"), ("72", "20. maí", "Lög um fjarskipti", "154"),
                    ("73", "21. maí", "Lög um póst", "155"), ("74", "21. maí", "Lög um vegi", "156"), ("75", "23. maí", "Lög um brunavarnir", "181-191"),
                    ("76", "23. maí", "Lög um hlutafélag um Flugstöð", "191-193"), ("71", "23. maí", "Lög um persónuvernd", "193-207"), ("78", "23. maí", "Lög um vernd", "207-222"))
    assert found["Lög um heilsugæslu"] == 71 and found["Lög um persónuvernd"] == 77


def test_the_index_says_when_it_set_a_number_right():
    rows = [(str(n), "20. maí", f"Lög um efni{'abcdefghi'[n - 70] * 6}", str(n + 100)) for n in range(70, 79)]
    rows[7] = ("71", *rows[7][1:])
    by_nr = {e.nr: e for e in st.read_index([index(*rows)])}
    assert by_nr[77].read == 71 and by_nr[71].read is None
    acts = {a.entry.nr: a for a in st.cut({}, list(by_nr.values()))}
    assert acts[77].problems[0] == "númerið las 71 í yfirlitinu, sett 77 eftir röðinni"


def test_numbers_the_scanner_garbled_are_set_by_their_place():
    by_nr = {e.nr: e for e in st.read_index(words(1999, 5, 6))}
    assert by_nr[77].title == "Stjórnskipunarlög um breytingu á stjórnarskrá lýðveldisins Íslands, nr. 33/1944, með síðari breytingum"
    assert (by_nr[77].day, by_nr[77].month, by_nr[77].first) == (24, 6, 181)
    assert by_nr[78].title.startswith("Auglýsing um að forseti Íslands sé kominn heim") and by_nr[78].day == 12
    assert by_nr[76].title == "Auglýsing um meðferð forsetavalds í fjarveru forseta Íslands"


def test_a_number_far_above_the_others_is_a_misreading():
    rows = [(str(n), "20. maí", f"Lög um efni{'abcdefghijklmno'[n - 10] * 6}", str(n + 100)) for n in range(10, 25)]
    rows[7] = ("137", *rows[7][1:])
    assert sorted(numbers(*rows).values()) == list(range(10, 25))


def test_a_later_table_that_repeats_the_acts_adds_none():
    first = [(str(n), "20. maí", f"Lög um efni{'abcdefghij'[n] * 6}", str(n + 100)) for n in range(1, 10)]
    again = [first[4], first[1], (("9"), *first[6][1:]), first[0], first[7]]                # by subject; 7 misread as 9
    assert numbers(*first, *again) == {t: int(n) for n, _, t, _ in first}


def test_acts_of_the_same_day_and_name_are_told_apart_by_their_pages():
    rows = [("1", "3. maí", "Lög um tékka", "5"), ("2", "27. des.", "Lög um breyting á lögum nr. 75/1981", "208-209"),
            ("3", "27. des.", "Lög um breyting á lögum nr. 75/1981", "209-210"), ("4", "28. des.", "Lög um vegi", "211")]
    assert [e.nr for e in st.read_index([index(*rows)])] == [1, 2, 3, 4]


@pytest.mark.parametrize("printed, title", [
    ("Húsaleigulög .dcedceeeceeeeeereeeeereneecenearenrenenneneenenrern", "Húsaleigulög"), ("Lög um vörumerki.ddddsssceesseesrsernsrernreersre", "Lög um vörumerki"),
    ("Sveitarstjórnarlög ddddeeeeeesreeenesrenrenrenrenearrrenennarrn", "Sveitarstjórnarlög"), ("Lög um undanrennu ..........0eeeeaueeeeennreeeannrreennnnnn", "Lög um undanrennu"),
])
def test_dotted_lines_read_as_letters(printed, title):
    e = st.read_index([index(("44", "2. júní", "Lög um tékka", "171"), ("45", "3. júní", printed, "173-196"))])[1]
    assert (e.title, e.first, e.last) == (title, 173, 196)


def test_an_act_is_found_though_the_acts_around_it_were_misplaced():
    """Acts are not always printed in the order of their numbers: a clear heading counts wherever it stands."""
    pages = dict(zip((17, 18), sheets(1955, 33, 34)))
    pages[40] = pages.pop(17)
    seven = entry(7, "Lög um breyting á lögum nr. 25/1946, um landshöfn í Keflavíkur- og Njarðvíkurhreppum", None)
    eight = entry(8, "Lög um breyting á lögum nr. 29 23. apríl 1946, um hafnargerðir og lendingarbætur", 18)
    acts = {a.entry.nr: a for a in st.cut(pages, [seven, eight])}
    assert text_of(acts[7]).startswith("LÖG um breyting á lögum nr. 25/1946") and acts[7].lines[0].page == 40


def test_a_date_missing_from_the_index_is_read_beside_the_act():
    pages = dict(zip((17, 18), sheets(1955, 33, 34)))
    eight = "Lög um breyting á lögum nr. 29 23. apríl 1946, um hafnargerðir og lendingarbætur"
    act = st.cut(pages, [entry(8, eight, 18, day=None, month=3)])[0]
    assert st.read_act(act, 1955).date == date(1955, 3, 22)


def test_notices_of_one_day_that_differ_in_a_word_are_separate_acts():
    treaty = "Auglýsing um framlengingu viðskiptasamnings milli Íslands og"
    rows = [("59", "20. ágúst", "Lög um tékka", "200"), ("60", "24. ágúst", f"{treaty} Póllands", "202"), ("61", "24. ágúst", f"{treaty} Hollands", "202"),
            ("62", "24. ágúst", f"{treaty} Finnlands", "202"), ("63", "30. ágúst", "Lög um vegi", "203")]
    assert list(numbers(*rows, rows[2], rows[0], rows[1]).values()) == [59, 60, 61, 62, 63]


def test_a_date_of_another_act_at_the_start_of_a_line_does_not_begin_an_entry():
    title = [("44", "2. maí", "Lög um breyting á lögum um spilliefni, nr.", "")]
    page = index(*title) + [(20, 112, 32, 120, "52"), (45, 112, 60, 120, "29."), (65, 112, 80, 120, "maí"), (100, 112, 125, 120, "1989,"), (130, 112, 150, 120, "sbr."),
                            (155, 112, 170, 120, "lög"), (175, 112, 240, 120, "............"), (410, 112, 440, 120, "62")]
    assert [e.nr for e in st.read_index([page])] == [44]


def test_an_unreadable_number_is_taken_from_the_later_table():
    rows = [(str(n), "20. maí", f"Lög um efni{'abcdefghij'[n] * 6}", str(n + 100)) for n in range(1, 10)]
    garbled = [*rows[:5], ("ól", *rows[5][1:]), *rows[6:]]
    assert numbers(*garbled, rows[5], rows[1]) == {t: int(n) for n, _, t, _ in rows}


def test_an_act_only_the_later_table_has_keeps_its_number():
    rows = [(str(n), "20. maí", f"Lög um efni{'abcdefghij'[n] * 6}", str(n + 100)) for n in range(1, 10)]
    assert numbers(*rows[:4], *rows[5:], rows[2], rows[0], rows[4], rows[1]) == {t: int(n) for n, _, t, _ in rows}


# ── the pages themselves say where acts begin and what number they have ──────

def printed(*acts, start=100):
    """Pages with one act each: (number in the running head, heading lines, number of pages)."""
    pages, p = {}, start
    for nr, heading, n in acts:
        for k in range(n):
            rows = [[230, 70 + 12 * i, 300, 9, t] for i, t in enumerate([*heading, "FORSETI ÍSLANDS", "gjörir kunnugt: Alþingi hefur fallist á lög þessi."] if k == 0 else [])]
            rows += [[70, 200 + 12 * i, 455, 9, f"Hér stendur texti laganna um efni þeirra og framkvæmd, lína {i}."] for i in range(8)]
            pages[p] = st.Sheet(rows, [(28.0, nr)] if nr else [], [], 70.0, 455.0)
            p += 1
    return pages


def found(acts):
    return {a.entry.nr: (a.entry.title, a.lines[0].page, a.lines[-1].page) for a in acts if a.lines}


def test_an_act_the_index_lost_is_found_by_its_heading_and_the_running_heads():
    pages = printed((70, ["LÖG", "um lántöku."], 1), (71, ["LÖG", "um verðtryggingu fjárskuldbindinga."], 3), (72, ["GJALDÞROTALÖG."], 2))
    acts = st.cut(pages, [entry(70, "Lög um lántöku", 100), entry(72, "Gjaldþrotalög", 104, 105)], fill=True)
    assert found(acts) == {70: ("Lög um lántöku", 100, 100), 71: ("Lög um verðtryggingu fjárskuldbindinga", 101, 103), 72: ("Gjaldþrotalög", 104, 105)}


def test_the_running_heads_outrank_numbers_that_shifted_in_the_index():
    pages = printed((54, ["LÖG", "um norrænan iðnþróunarsjóð."], 1), (55, ["LÖG", "um breyting á lögum um Fiskveiðasjóð."], 1), (56, ["LÖG", "um heilbrigðisþjónustu."], 4))
    acts = st.cut(pages, [entry(55, "Lög um norrænan iðnþróunarsjóð", 100), entry(56, "Lög um breyting á lögum um Fiskveiðasjóð", 101), entry(54, "Lög um heilbrigðisþjónustu", 102)], fill=True)
    assert {nr: t[1] for nr, t in found(acts).items()} == {54: 100, 55: 101, 56: 102}
    assert {a.entry.nr: a.problems for a in acts}[56][0] == "yfirlitið segir nr. 54, síðan sjálf nr. 56"


def test_a_misread_running_head_does_not_change_the_number():
    pages = printed((33, ["LÖG", "um tékka."], 1), (34, ["LÖG", "um vegi."], 1), (3, ["LÖG", "um póst."], 1), (86, ["LÖG", "um síma."], 3), (37, ["LÖG", "um skip."], 1))
    entries = [entry(33 + i, f"Lög um {t}", 100 + i + 2 * (i > 3)) for i, t in enumerate(("tékka", "vegi", "póst", "síma", "skip"))]
    assert {nr: t[1] for nr, t in found(st.cut(pages, entries, fill=True)).items()} == {33: 100, 34: 101, 35: 102, 36: 103, 37: 106}


def test_an_act_on_the_wrong_page_in_the_index_goes_where_its_running_heads_are():
    pages = printed((85, ["LÖG", "um framkvæmd samnings um alþjóðaverslun."], 2), (105, ["LÖG", "um breyting á lögum um virðisaukaskatt."], 1), (106, ["LÖG", "um mat á umhverfisáhrifum."], 5))
    acts = st.cut(pages, [entry(85, "Lög um framkvæmd samnings um alþjóðaverslun", None), entry(105, "Lög um breyting á lögum um virðisaukaskatt", 102), entry(106, "Lög um mat á umhverfisáhrifum", 100)], fill=True)
    assert {nr: t[1:] for nr, t in found(acts).items()} == {85: (100, 101), 105: (102, 102), 106: (103, 107)}


def test_a_running_head_that_begins_with_the_date():
    row = [(60, 300, 72, 309, "29."), (75, 300, 95, 309, "apríl"), (98, 300, 120, 309, "1967."), (250, 300, 252, 309, "."), (420, 300, 435, 309, "Nr."), (438, 300, 450, 309, "43.")]
    body = [(60 + 52 * k, 330 + 12 * i, 108 + 52 * k, 339 + 12 * i, w) for i in range(12) for k, w in enumerate("Ákvæði þetta tekur til allra skipa sem hér".split())]
    sheet = st.lay_out(row + body)
    assert [nr for _, nr in sheet.marks] == [43] and not any("1967" in line[4] for line in sheet.lines)
    assert [d[1:] for d in sheet.dates] == [(29, 4)]


def test_the_clearest_heading_near_the_page_the_index_gives_counts():
    pages = printed((46, ["LÖG", "um tékka."], 1), (47, ["LOG", "um Útflutningslánasjóð."], 2))
    pages[102].lines.insert(0, [70, 60, 455, 9, "um Útflutningslánasjóð og starfsemi hans"])
    acts = st.cut(pages, [entry(46, "Lög um tékka", 100), entry(47, "Lög um Útflutningslánasjóð", 102)], fill=True)
    assert found(acts)[47][1:] == (101, 102)


def test_specks_above_a_heading_are_not_its_beginning():
    pages = printed((27, ["Á", "LOG", "um breyting á lögum um Aflatryggingasjóð."], 1))
    act = st.cut(pages, [entry(27, "Lög um breyting á lögum um Aflatryggingasjóð", 100)], fill=True)[0]
    assert text_of(act).startswith("LOG um breyting")


def test_an_act_without_a_readable_number_gets_the_only_one_free_between_its_neighbours():
    pages = printed((2, ["LÖG", "um tékka."], 1), (None, ["FORSETABRÉF", "um kosningar."], 1), (4, ["LÖG", "um vegi."], 1), (None, ["LÖG", "um síma."], 1), (7, ["LÖG", "um póst."], 1))
    acts = {a.entry.nr: a for a in st.cut(pages, [entry(2, "Lög um tékka", 100), entry(4, "Lög um vegi", 102), entry(7, "Lög um póst", 104)], fill=True)}
    assert acts[3].entry.title == "Forsetabréf um kosningar" and acts[3].problems == ["númerið sést ekki, sett 3 eftir röðinni"]
    assert sorted(acts) == [2, 3, 4, 7]             # 5 or 6? not guessed


def notice(*rows, marks):
    """One page with several short notices: (height, text) for every line."""
    return st.Sheet([[230 if len(t) < 60 else 70, y, 300 if len(t) < 60 else 455, 9, t] for y, t in rows], marks, [], 70.0, 455.0)


def test_an_act_whose_heading_was_missed_does_not_give_its_pages_to_the_act_before():
    pages = printed((91, ["LÖG", "um skipulag ferðamála."], 1))
    for p in range(101, 105):
        pages[p] = notice(*([(70, "AUGLÝSING"), (84, "um breyting á viðauka I.")] if p == 101 else []), *[(200 + 12 * i, f"Samkvæmt heimild í lögum hefur ráðuneytið ákveðið breytingar á gjöldum {i}.") for i in range(6)], marks=[(28, 92)])
    acts = st.cut(pages, [entry(91, "Lög um skipulag ferðamála", 100), entry(92, "Auglýsing um tollskrá og aðflutningsgjöld", 300)], fill=True)
    assert {nr: t[1:] for nr, t in found(acts).items()} == {91: (100, 100), 92: (101, 104)}


def test_two_notices_with_one_name_on_a_page_get_one_place_each():
    home = "um að forseti Íslands sé kominn heim og tekinn við störfum."
    page = notice((52, "AUGLÝSING"), (73, "um fjarveru forseta Íslands."), (141, "Forsætisráðuneytið, 7. október 1991."), (215, "AUG YST C"), (232, home),
                  (282, "Forsætisráðuneytið, 20. október 1991."), (358, "AUGLÝSING"), (378, "um fjarveru forseta Íslands."), (446, "Forsætisráðuneytið, 7. nóvember 1991."),
                  (519, "AUGLÝSING"), (538, home), (589, "Forsætisráðuneytið, 12. nóvember 1991."), marks=[(26, 68), (352, 70), (512, 71)])
    names = {68: "Auglýsing um fjarveru forseta Íslands", 69: "Auglýsing " + home[:-1], 70: "Auglýsing um fjarveru forseta Íslands", 71: "Auglýsing " + home[:-1]}
    acts = st.cut({365: page}, [entry(nr, t, 365) for nr, t in names.items()], fill=True)
    assert {a.entry.nr: a.lines[-1].text.split(", ")[1] for a in acts} == {68: "7. október 1991.", 69: "20. október 1991.", 70: "7. nóvember 1991.", 71: "12. nóvember 1991."}


def test_a_garbled_heading_is_found_by_the_number_above_it():
    page = notice((60, "LÖG"), (80, "um upptöku sjávarafla."), *[(100 + 12 * i, f"Hér stendur texti laganna um efni þeirra og framkvæmd á öllu landinu, {i}.") for i in range(8)],
                  (344, "e"), (362, "um brevtins á n eftirlaun til"), *[(424 + 12 * i, f"Forseti Íslands gjörir kunnugt: texti síðari laganna um allt annað efni {i}.") for i in range(6)],
                  marks=[(29, 32), (330, 33)])
    acts = {a.entry.nr: a for a in st.cut({75: page}, [entry(32, "Lög um upptöku sjávarafla", 75), entry(33, "Lög um breyting á lögum nr. 63/1971, um eftirlaun til aldraðra félaga", 75)], fill=True)}
    assert "eftirlaun" in text_of(acts[33]) and "eftirlaun" not in text_of(acts[32])
    assert st.read_act(acts[33], 1976).title.startswith("Lög um breyting á lögum nr. 63/1971")


@pytest.mark.parametrize("index, margin, signed, when", [
    ((3, 12), (31, 12), "Gjört í Reykjavík, 31. desember 1986.", (1986, 12, 31)),           # the index misread
    ((3, 12), (31, 12), "Gjört í Reykjavík, 3. desember 1986.", (1986, 12, 3)),             # the margin misread
    ((None, 5), None, "Gjört að Bessastöðum 20. maí 1986.", (1986, 5, 20)),                 # no day in the index
    ((19, 5), None, "Gjört í Reykjavík, 12. maí 1986.", (1986, 5, 12)),                     # one against one: the act itself
    ((27, 5), (21, 5), "Gjört á Bessastöðum, 27. maí 1986.", (1986, 5, 27)),
    ((9, 9), (19, 9), "Utanríkisráðuneytið, hinn 19. september 1986.", (1986, 9, 19)),
    ((30, 11), None, "Í menntamálaráðuneytinu, 30. september 1986.", (1986, 9, 30)),
    ((None, None), None, "Ritað í Reykjavík, 9. janúar 1986.", (1986, 1, 9)),
    ((18, 5), (5, 3), "Gjört 5. mars 1986.", (1986, 3, 5)),
    ((None, 9), None, "Gjört í Reykjavík, S. september 1986.", (1986, 9, 5)),               # the scanner's S is a 5
    ((None, 5), None, "Gjört í Reykjavík 81. maí 1986.", (1986, 5, 31)),
    ((12, 5), None, "Gjört í Genf 3. júní 1986.", (1986, 5, 12)),                           # a treaty's own date is not the act's
    ((3, 12), (3, 12), "Gjört í Reykjavík, dese ber 1986.", (1986, 12, 3)),
    ((30, 12), (30, 12), "Gjört í Reykjavík, 30. desember 1985.", (1985, 12, 30)),          # printed in the volume of the next year
    ((18, 1), (13, 1), "Gjört á Amalíuborg, 13. janúar 1986.", (1986, 1, 13)),              # the king signed where he was
    ((18, 1), (13, 1), "Gjörl á Ghrístiansborgarhöll, 13. janúar 1986.", (1986, 1, 13)),
    ((18, 6), None, "Gefid å SorgenfrihGll, 13. júní 1986.", (1986, 6, 13)),
    ((18, 6), None, "Gjört á Marselisborg, 13. júní 1986.", (1986, 6, 13)),
    ((18, 4), None, "Ríkisstjórn Íslands, 10. apríl 1986.", (1986, 4, 10)),
])
def test_the_date_is_what_two_of_three_places_say(index, margin, signed, when):
    lines = [line("LÖG"), line("um próf."), line("1. gr."), line("Lög þessi öðlast þegar gildi.", 80, 300), line(signed)]
    act = st.Act(entry(1, "Lög um próf", 10, day=index[0], month=index[1]), lines, {10: (60.0, 455.0)}, noted=margin)
    assert st.read_act(act, 1986).date == date(*when)


def test_the_printers_marks_are_not_text():
    body = [(60 + 52 * k, 100 + 12 * i, 108 + 52 * k, 109 + 12 * i, w) for i in range(12) for k, w in enumerate("Ákvæði þetta tekur til allra skipa sem hér".split())]
    foot = [(60 + 45 * k, 632, 100 + 45 * k, 641, w) for k, w in enumerate("Stjórnartíðindi A 20, nr. 111—118. Útgáfudagur 23. september 1998.".split())]
    sheet_mark = [(200 + 60 * k, 645, 255 + 60 * k, 654, w) for k, w in enumerate("STJÓRNARTÍÐINDI A 12 — 1995".split())]
    assert len(st.lay_out(body + foot + sheet_mark).lines) == 12


def test_the_margin_date_follows_the_act():
    pages = dict(zip((17, 18), sheets(1955, 33, 34)))
    act = st.cut(pages, [entry(8, "Lög um breyting á lögum nr. 29 23. apríl 1946, um hafnargerðir og lendingarbætur", 18, day=2, month=3)])[0]
    assert act.noted == (22, 3)


def test_the_margin_date_counts_though_the_number_beside_it_is_misread():
    pages = dict(zip((17, 18), sheets(1955, 33, 34)))
    pages[18].marks[:] = [(y, 3) for y, _ in pages[18].marks]
    act = st.cut(pages, [entry(8, "Lög um breyting á lögum nr. 29 23. apríl 1946, um hafnargerðir og lendingarbætur", 18, day=2, month=3)])[0]
    assert act.entry.nr == 8 and act.noted == (22, 3)


@pytest.mark.parametrize("misread", [738, 20])
def test_one_misread_number_beside_the_heading_does_not_split_a_long_act(misread):
    pages = printed((73, ["LÖG", "um tekjustofna sveitarfélaga."], 9), (74, ["LÖG", "um póst."], 1))
    pages[100].marks[:] = [(28.0, misread)]
    acts = st.cut(pages, [entry(73, "Lög um tekjustofna sveitarfélaga", 100), entry(74, "Lög um póst", 109)], fill=True)
    assert {nr: t[1:] for nr, t in found(acts).items()} == {73: (100, 108), 74: (109, 109)}


@pytest.mark.parametrize("heading", ["BRÅDABIRGDALOG", "LÖG bå"])
def test_a_heading_the_scanner_garbled_a_little_is_still_a_heading(heading):
    pages = printed((53, ["LÖG", "um tékka."], 1), (None, [heading, "um eignir setuliðsins."], 1), (55, ["LÖG", "um póst."], 1))
    pages[101].lines[0][2] += 130 * (" " in heading)            # the speck far out to the right
    acts = {a.entry.nr: a for a in st.cut(pages, [entry(53, "Lög um tékka", 100), entry(55, "Lög um póst", 102)], fill=True)}
    assert acts[54].lines[0].page == 101


def test_the_budget_after_the_last_act_of_the_year_is_an_act_of_its_own():
    pages = printed((100, ["LÖG", "um lífeyrissjóð bænda."], 1), (101, ["FJÁRLÖG", "fyrir árið 1983."], 9))
    pages[100].marks.clear()
    pages[101].marks.clear()
    for row in pages[101].lines:
        row[0] -= 60 if row[4] == "FJÁRLÖG" else 0          # set off the middle
    acts = st.cut(pages, [entry(100, "Lög um lífeyrissjóð bænda", 100)], fill=True)
    assert {a.entry.nr: (a.lines[0].page, a.lines[-1].page) for a in acts} == {100: (100, 100), 101: (101, 109)}


def test_the_beginning_is_the_heading_not_a_line_below_it():
    pages = printed((33, ["LÖG", "8 . ts An er", "um heimild fyrir ríkisstjórnina til að kaupa jörðina Stóru-Borg."], 1))
    act = st.cut(pages, [entry(33, "Lög um heimild fyrir ríkisstjórnina til að kaupa jörðina Stóru-Borg", 100)], fill=True)[0]
    assert act.lines[0].text == "LÖG"


def test_a_place_can_be_given_by_hand():
    pages = printed((88, ["LÖG", "um lyf."], 1))
    acts = {a.entry.nr: a for a in st.cut(pages, [entry(88, "Lög um lyf", 100), entry(89, "Lög um raforku", 100)], fill=True, by_hand={89: (100, 230)})}
    assert acts[88].lines[-1].text.endswith("lína 2.") and acts[89].lines[0].text.endswith("lína 3.") and acts[89].problems == []


@pytest.mark.parametrize("text", ["Stjórnartíðindi 1956, A. 13.", "Stjórnartíðindi 1947, A. 2. 4", "Stjórnartíðindi 1930, A. 2. 13", "Stjórnartíðindi 1938, Á. 2. öð", "Stjórnartíðindi 1941, ÁA. $. 219", "Stjórnartíðindi 1961, A. 17. 287", "Stjórnartíðindi 1940, A. 4 307", "Reykjavík. Ríkisprentsmiðjan Gutenberg.", "A 14", "A.21"])
def test_sheet_marks_are_not_text(text):
    body = [(60 + 52 * k, 100 + 12 * i, 108 + 52 * k, 109 + 12 * i, w) for i in range(12) for k, w in enumerate("Ákvæði þetta tekur til allra skipa sem hér".split())]
    y = 160 + 446 * (not text.startswith("Stj"))
    mark = [(150 + 60 * k, y + 4, 205 + 60 * k, y + 13, w) for k, w in enumerate(text.split())]
    assert not any(line[4] == text for line in st.lay_out([w for w in body if text[:3] != "Stj" or w[1] != 160] + mark).lines)


@pytest.mark.parametrize("read, title", [
    ("Sóttvarnalög ..dddddeeeeeeseesesesneerenrnrenrsnraesnenntrennanenrenrnenrn", "Sóttvarnalög"),
    ("Áfengislög 0000. n nenna", "Áfengislög"),
    ("Lögreglulög ddddd", "Lögreglulög"),
    ("Lög um sjóvarnir dddde.eeaceaeeneeneeneereernenneeseennesnerasen", "Lög um sjóvarnir"),
    ("Lög um . , .. SA um breyting á hafnarlögum fyrir Keflavík, nr. 23 26. febr. 1943", "Lög um breyting á hafnarlögum fyrir Keflavík, nr. 23 26. febr. 1943"),
    ("Lög um . Lá . * .. . . um heimild fyrir ríkisstjórnina", "Lög um heimild fyrir ríkisstjórnina"),
    ("Lög um áframhaldandi gildi samninga með tilkomu evrunnar lrereennerrean 149-150 renn rerneerneernrenneern ee", "Lög um áframhaldandi gildi samninga með tilkomu evrunnar"),
    ("Lög um ráðstafanir gegn umhverfismengun af völdum einnota umbúða", "Lög um ráðstafanir gegn umhverfismengun af völdum einnota umbúða"),
    ("Lög um greiðslu uppbótar á styrktarfé og eftirlaun", "Lög um greiðslu uppbótar á styrktarfé og eftirlaun"),
    ("Lög um breyting á lögum um kosningar til Alþingis, sbr. lög um kjördæmi", "Lög um breyting á lögum um kosningar til Alþingis, sbr. lög um kjördæmi"),
])
def test_leader_dots_and_specks_do_not_stay_in_a_title(read, title):
    assert st._mend(read) == title


def test_ornaments_between_the_lines_of_a_heading_are_not_part_of_the_title():
    lines = [line("LÖG", 240, 275), line(". La .. Le sr Le . . La", 200, 300), line("um breyting á lögum nr. 91 19. júní 1933, um innflutningsbann.", 100, 400), line("1. gr.")]
    act = st.Act(entry(1, "Lög um breyting á lögum nr. 91 19. júní 1933, um innflutningsbann", 10), lines, {10: (60.0, 455.0)})
    assert st.read_act(act, 1948).title == "Lög um breyting á lögum nr. 91 19. júní 1933, um innflutningsbann"


def test_an_act_with_a_wrong_number_in_the_index_is_not_split_where_its_own_number_appears():
    pages = printed((47, ["LÖG", "um síldarniðursuðuverksmiðju."], 1), (48, ["LÖG", "um gagnfræðanám."], 9))
    pages[101].marks.clear()
    acts = st.cut(pages, [entry(1, "Lög um gagnfræðanám", 101), entry(47, "Lög um síldarniðursuðuverksmiðju", 100)], fill=True)
    assert {nr: t[1:] for nr, t in found(acts).items()} == {47: (100, 100), 48: (101, 109)}


@pytest.mark.parametrize("title, kind", [
    ("Tög um grunnskóla", "Lög"), ("Lös um breyting á lögum nr. 36/1978, um stimpilgjald", "Breytingalög"), ("Þög um breyting á umferðarlögum, nr. 40", "Breytingalög"),
    ("Hafnarloög fyrir Hrísey", "Lög"), ("Vegaloóg", "Lög"), ("Skipulags- OG BYGGINGARLÖG", "Lög"), ("Samábyrgð Íslands á fiskiskipum", "Annað"),
    ("Brådabirgdalådg um breyting á lögum nr. 48/1946, um gagnfræðanám", "Bráðabirgðalög"), ("Bráðabirgðalös um launajöfnunarbætur", "Bráðabirgðalög"),
    ("Anglýsing um staðfesting forseta Íslands á breytingu á reglugerð", "Auglýsing"), ("Auglýsins um breytingu á þingsályktun", "Auglýsing"),
    ("Anslýsins nm staðfesting", "Auglýsing"), ("Forsetabrét um orðu", "Forsetabréf"), ("Forselaúrskurður um sendiráð", "Forsetaúrskurður"),
    ("Úrskurður handhafa valds forseta Íslands um sendiráð", "Forsetaúrskurður"), ("Þingsályktun um störf umboðsmanns", "Þingsályktun"),
    ("Samþykkt fyrir Iðnaðarbanka Íslands h.f", "Samþykkt"), ("Fyrirmæli um sparisjóðsdeild", "Annað"),
    ("20. september 1985 BRÁÐABIRGÐALÖG Nr. 89 um breyting á lögum nr. 120 31. desember 1976", "Bráðabirgðalög"),
])
def test_the_kind_of_an_act_survives_a_misread_letter(title, kind):
    assert st.kind_of(title) == kind


@pytest.mark.parametrize("title", [
    "Fjárlögfyrirárið 1987", "F járiög fyrir árið 1938", "F já aukalög fyrir ið 1931", "Ráðuneytisbréf um setning Alþingis", "É 45 FJÅRAUKALOG fyrir árið 1945", "Forsetabréf um þinglausnir", "Forsetabref um binglausnir", "Forsetabréf um þinglausmir",
    "Bréf handhafa valds forseta Íslands um þinglausnir", "Bréf HANDHAFA VALDS FORSETA ÍSLANDS um setningu Alþingis", "Bréf HANDHAFA VALDS FORSETA ISLANDS um setningu Albingis",
    "Bref handhafa valds forseta Íslands um að reglulegt Alþingi 1965 skuli koma saman til fundar", "Bréf HANDHAFA VALDS FORSETA ÍSLANDS um frestun á fundum Alþingis",
    "Anglýsing um meðferð forsetavalds í fjarveru forseta Íslands", "Anslýsins nm að forseti Íslands sé kominn heim og tekinn við stjórnarstörfum",
    "Forseta BREF um frestun á fundum Alþingis", "31. maí 1991 FORSETABRÉF Nr. 58 um frestun á fundum Alþingis", "Forsetabréf um almennar kosningar til Alþingis 1974",
    "Forsetabrét um almennar kosningar til Alpingis", "Forsetabréf um kosningar til Alþingis", "Forsetahréf um að Alþingi skuli koma saman til fundar",
])
def test_budgets_and_notices_about_parliament_and_absence_are_left_out(title):
    assert st.left_out(title)


@pytest.mark.parametrize("title", [
    "Konungleg auglýsing um að konungur sé kominn heiin aftur og tekinn við ríkisstjórn", "Konungsbréf um þinguppsögn", "Konungsbréf um setning Albingis", "Konungsbréf um þinguyppsögn",
    "Opið bréf sem stefnir saman Alþingi til reglulegs fundar", "Konungsbréf um framlengingu á fundartíma Alþingis", "Opið bréf um að Alþingi, sem nú er, skuli rofið", "Opið bréf um nýjar kosningar til Alþingis",
    "Opið bréf um að hans konunglega tign Haraldur, Íslands prinz og Danmerkur, sé settur ríkisstjóri", "Ríkisstjórabréf, er stefnir Alþingi saman til reglulegs fundar", "Ríkisstjórabréf um þinglausnir",
    "Konungleg auglýsing um skipun ríkisstjóra í fjarveru konungs",
])
def test_the_kings_notices_about_parliament_and_absence_are_left_out(title):
    assert st.left_out(title)


@pytest.mark.parametrize("title", [
    "Lög um kosningar til Alþingis", "Forsetabréf um starfsháttu orðunefndar", "Forsetaúrskurður um skipun og skipting starfa ráðherra o. fl",
    "Lög um þingsköp Alþingis", "Lög um þingfararkaup alþingismanna", "Lánsfjárlög fyrir árið 1987", "Auglýsing um staðfesting forseta Íslands á reglugerð fyrir Háskóla Íslands",
    "Auglýsing um frestun gildistöku auglýsingar nr. 82 frá 3. september 1965 varðandi samvinnu",
    "Auglýsing um aðild Íslands að samkomulagi um að leysa ríkisborgara undan því að hafa í höndum vegabréf og dvalarleyfi þegar komið er til heimalands",
    "Lög um breyting á lögum um kosningar til Alþingis, nr. 52/1959", "Lög um samkomudag reglulegs Alþingis 1946", "Lyfjalög", "Auglýsing um kosning ríkisstjóra",
    "Ríkisstjórabréf um breytingu á konungsbréfi 3. júlí 1921, um stofnun hinnar íslenzku fálkaorðu",
])
def test_other_acts_are_kept(title):
    assert not st.left_out(title)


@pytest.mark.parametrize("read, title", [
    ("Tög um grunnskóla", "Lög um grunnskóla"), ("Hafnarloög fyrir Hrísey", "Hafnarlög fyrir Hrísey"), ("Vegaloóg", "Vegalög"),
    ("Bráðabirgðalös um launajöfnunarbætur", "Bráðabirgðalög um launajöfnunarbætur"), ("Brådabirgdaldg um breyting", "Bráðabirgðalög um breyting"),
    ("Anglýsing um staðfesting", "Auglýsing um staðfesting"), ("Forselaúrskurður um sendiráð", "Forsetaúrskurður um sendiráð"),
    ("Orkuloo\u0308g", "Orkulög"), ("Sjómannalog", "Sjómannalög"), ("3ráðabirgðalög um verð", "Bráðabirgðalög um verð"),
    ("Lögumbreytingálögum um tekjuskatt", "Lög um breyting á lögum um tekjuskatt"),
    ("Lögumbreytingálög um breytingu á lögum nr. 19", "Lög um breyting á lögum nr. 19"), ("Bráðabirgalög um verð", "Bráðabirgðalög um verð"),
    ("Reglugjörð um vita", "Reglugjörð um vita"), ("Reglur um próf", "Reglur um próf"), ("Umferðarlög", "Umferðarlög"),
    ("20. september 1985 BRÁÐABIRGÐALÖG Nr. 89 um breyting á lögum", "Bráðabirgðalög um breyting á lögum"),
    ("Stjórnartíðindi 1961, A. 11. 231 BRÅDABIRGDALOG um heimild", "Bráðabirgðalög um heimild"),
])
def test_the_first_word_of_a_title_is_put_right(read, title):
    assert st._mend(read) == title


def test_an_act_that_says_it_was_passed_is_a_law_though_the_heading_is_lost():
    lines = [line("Samábyrgð Íslands á fiskiskipum."), line("Forseti ÍSLANDS"), line("gjörir kunnugt: Alþingi hefur fallist á lög þessi og ég staðfest þau með samþykki mínu:"), line("1. gr."), line("Texti.")]
    act = st.Act(entry(37, "Samábyrgð Íslands á fiskiskipum", 10), lines, {10: (60.0, 455.0)})
    assert (st.read_act(act, 1978).kind, st.read_act(act, 1978).title) == ("Lög", "Lög um Samábyrgð Íslands á fiskiskipum")


def test_words_in_capitals_in_a_heading_are_not_kept_so():
    act = st.Act(entry(73, "Skipulags- og byggingarlög", 10), [line("SKIPULAGS- OG BYGGINGARLÖG"), line("Forseti ÍSLANDS"), line("1. gr."), line("Texti.")], {10: (60.0, 455.0)})
    assert st.read_act(act, 1997).title == "Skipulags- og byggingarlög"


def whole(*lines_, title="Lög um próf"):
    lines = [line("LÖG", 240, 275), line("um próf.", 230, 290), line("Forseti ÍSLANDS", 80, 200),
             line("gjörir kunnugt: Alþingi hefur fallist á lög þessi og ég staðfest þau með samþykki mínu:", 80, 450)]
    for t in lines_:
        lines.append(line(t, 240, 275) if len(t) < 25 else line(t, 80, 300))
    return st.read_act(st.Act(entry(1, title, 10), lines, {10: (60.0, 455.0)}), 1981)


def test_numbered_provisional_clauses_stay_after_the_articles():
    act = whole("1. gr.", "Lög þessi öðlast þegar gildi og svo framvegis.", "Ákvæði til bráðabirgða.", "I.", "Á árinu 1979 skal framkvæma endurmat á eignum.", "II.", "Ákvæði 2. gr. gilda ekki fyrr en árið eftir það.")
    assert [(p.get("num"), p.get("label"), p["text"][:12]) for p in act.provisions] == [
        (1, None, "Lög þessi öð"), (None, "Ákvæði til bráðabirgða I.", "Á árinu 1979"), (None, "Ákvæði til bráðabirgða II.", "Ákvæði 2. gr")]
    assert act.body.startswith("1. gr.") and act.body.index("endurmat") > act.body.index("öðlast")


def test_a_chapter_without_articles_keeps_its_text_and_its_place():
    act = whole("1. gr.", "Tollur skal greiddur eftir skrá þeirri sem hér fer á eftir.", "II. KAFLI", "Kjöt og ætir hlutar af dýrum, fryst eða kælt.", "III. KAFLI", "2. gr.", "Lög þessi öðlast þegar gildi og svo framvegis.")
    assert act.body.index("Tollur skal") < act.body.index("II. KAFLI") < act.body.index("Kjöt og") < act.body.index("III. KAFLI") < act.body.index("öðlast")


def test_the_reasons_for_a_provisional_act_are_in_the_text_whole():
    reasons = ["Forseti ÍSLANDS gjörir kunnugt: Sjávarútvegsráðherra hefur tjáð mér, að brýna nauðsyn beri til", *[f"þess að setja lög um flutninga á síld af fjarlægum miðum í sumar, og að félög {i}" for i in range(12)],
               "enda hafa lýst sig samþykka þessum tillögum. Fyrir því eru hér með sett bráðabirgðalög:"]
    lines = [line("BRÁÐABIRGÐALÖG", 220, 295), line("um síld.", 230, 290), *[line(t, 60, 450) for t in reasons], line("1. gr."), line("Ríkisstjórninni er heimilt að taka lán.", 80, 300)]
    act = st.read_act(st.Act(entry(60, "Bráðabirgðalög um síld", 10), lines, {10: (60.0, 455.0)}), 1968)
    assert act.body.startswith("Forseti ÍSLANDS gjörir kunnugt: Sjávarútvegsráðherra") and act.body.index("sett bráðabirgðalög") < act.body.index("1. gr.")
    assert act.preamble is None


KING = [("Vér Christian hinn Tíundi, af guðs náð konungur Íslands og Danmerkur,", 90, 450), ("Vinda og Gauta, hertogi í Slésvík, Holtsetalandi, Stórmæri, Þéttmerski,", 90, 450),
        ("Láenborg og Aldinborg,", 180, 330)]


def royal(*after, title="Lög um próf", printed=("LÖG", "um próf.")):
    lines = [line(t, 220, 295) for t in printed] + [line(*x) for x in KING] + [line(t, 80, 450) if len(t) > 25 else line(t, 240, 275) for t in after]
    return st.read_act(st.Act(entry(1, title, 10), lines, {10: (60.0, 455.0)}), 1932)


@pytest.mark.parametrize("first", ["Vér Christian hinn Tíundi, af guðs náð konungur Íslands og Danmerkur,", "Vér Christian hinn Tíundi, af", "Vér Ghristian hinn Tíundi, af", "V ér Christjan hinn Tíundi, af suðs",
                                   "Vjer Christian hinn Tiundi, af guðs náð konungur Íslands og"])
def test_the_titles_of_the_king_are_not_part_of_the_acts_name(first):
    lines = [line("LÖG", 220, 295), line("um lántöku fyrir ríkissjóð", 200, 315), line(first, 90, 450), *[line(*x) for x in KING[1:]], line("1. gr."), line("Texti laganna er ekki langur.", 80, 300)]
    act = st.read_act(st.Act(entry(3, "Lög um lántöku fyrir ríkissjóð", 10), lines, {10: (60.0, 455.0)}), 1930)
    assert act.title == "Lög um lántöku fyrir ríkissjóð"
    assert act.preamble.startswith("V") and act.body.startswith("1. gr.")


def test_an_act_the_king_confirmed_opens_with_its_first_article():
    act = royal("Gjörum kunnugt: Alþingi hefir fallizt á lög þessi og Vér staðfest þau með", "samþykki Voru:", "1. gr.", "Ríkisstjórninni er heimilt að taka lán.")
    assert act.title == "Lög um próf" and act.body.startswith("1. gr.") and act.preamble.endswith("samþykki Voru:")


def test_the_reasons_for_a_provisional_act_of_the_king_are_in_the_text():
    reasons = ["Gjörum kunnugt: Atvinnumálaráðherra vor hefir þegnsamlega tjáð Oss, að brýna", *[f"nauðsyn beri til þess að setja lög um flutninga á síld í sumar, og að félög {i}" for i in range(6)], "Fyrir því bjóðum Vér og skipum á þessa leið:"]
    act = royal(*reasons, "1. gr.", "Ríkisstjórninni er heimilt að taka lán.")
    assert "brýna nauðsyn" in act.body.replace("\n", " ") and act.body.index("Fyrir því bjóðum") < act.body.index("1. gr.")
    assert act.preamble is None


def test_the_ordinary_enacting_words_are_kept_out_of_the_text():
    act = whole("1. gr.", "Lög þessi öðlast þegar gildi og svo framvegis.")
    assert act.body.startswith("1. gr.") and "kunnugt" in act.preamble


@pytest.mark.parametrize("heading, index, title", [
    ("Auglýsing um vidskiptasamning milli fslands og Spånar", "Auglýsing um viðskiptasamning milli Íslands og Spánar", "Auglýsing um viðskiptasamning milli Íslands og Spánar"),
    ("Lög um heyvrnar- og talmeinastöð Íslands", "Lög um heyrnar- og talmeinastöð Íslands", "Lög um heyrnar- og talmeinastöð Íslands"),
    ("Lög um Iðnlánasjóð", "óg vm oO Tðnlánasjóð 0", "Lög um Iðnlánasjóð"),                                              # a poor index does no harm
    ("Lög um nåv. um tilkynningar aðsetursskipta", "Lög um tilkynningar aðsetursskipta", "Lög um tilkynningar aðsetursskipta"),
    ("Auglýsing . . . 17. 7 + 4, , 20. il um viðskiptasamning við Tékka", "Auglýsing um viðskiptasamning við Tékka", "Auglýsing um viðskiptasamning við Tékka"),
    ("Lög um bå „ MAT um heimild fyrir ríkissjóð til að kaupa eignir", None, "Lög um heimild fyrir ríkissjóð til að kaupa eignir"),
    ("Stjórmarskipunarlög um breyting á stjórnarskrá", "Stjórnarskipunarlög um breyting á stjórnarskrá", "Stjórnarskipunarlög um breyting á stjórnarskrá"),
    ("Lög um breyting á lögum nr. 80 5. juni 1947 og nr. 6 27. april 1962 og 3. mai 1950", None, "Lög um breyting á lögum nr. 80 5. júní 1947 og nr. 6 27. apríl 1962 og 3. maí 1950"),
    ("Lög um breyting á lögum nr. 19 12. febr. 1940", "Lög um breyting á lögum nr. 19 12. feb. 1940", "Lög um breyting á lögum nr. 19 12. febr. 1940"),
    ("Auglýsing um varnarsamning milli Íslands og Noregs", "Auglýsing varnarsamning milli Íslands og Noregs", "Auglýsing um varnarsamning milli Íslands og Noregs"),
    ("Auglýsing um aðild að Alþjóðaframfarastofnuninni (IDA)", "Auglýsing um aðild að Alþjóðaframfarastofnuninni (IÐA)", "Auglýsing um aðild að Alþjóðaframfarastofnuninni (IDA)"),
    ("Auglýsing um samþykkt á starfsreglum Nordurlandaráds", "Auglýsing um samþykkt á starfsreglum Norðurlanda", "Auglýsing um samþykkt á starfsreglum Nordurlandaráds"),
    ("Lög um viðauka við låg nr. 15 1948", "Lög um viðauka", "Lög um viðauka við lög nr. 15 1948"),
    ("Auglýsing me am aðild Íslands að samningi", "Auglýsing um aðild Íslands að samningi", "Auglýsing um aðild Íslands að samningi"),
    ("Lög um lax og silung um allt land", "Lög um lax og silung um allt land", "Lög um lax og silung um allt land"),
])
def test_a_misread_word_in_the_heading_is_taken_from_the_index(heading, index, title):
    lines = [line(heading, 90, 440), line("1. gr."), line("Texti laganna er ekki langur.", 80, 300)]
    act = st.Act(entry(1, index or heading, 10), lines, {10: (60.0, 455.0)})
    assert st.read_act(act, 1955).title == title


@pytest.mark.parametrize("read, text", [
    ("Lög um samþykkt å ríkisreikningnum fyrir árið frå 1945", "Lög um samþykkt á ríkisreikningnum fyrir árið frá 1945"),
    ("Ákvæði laganna nå til allra skipa å þessu svæði", "Ákvæði laganna ná til allra skipa á þessu svæði"),
    ("Ved anvendelsen af denne overenskomst på de områder så langt", "Ved anvendelsen af denne overenskomst på de områder så langt"),
    ("Regeringarna i Danmark och Sverige har beslutat att återkalla", "Regeringarna i Danmark och Sverige har beslutat att återkalla"),
    ("Hér stendur ekkert slíkt", "Hér stendur ekkert slíkt"),
])
def test_a_danish_letter_in_an_icelandic_line_is_a_misreading(read, text):
    assert st._no_ring(read) == text


def test_the_text_of_an_act_has_no_danish_letters():
    act = whole("1. gr.", "Lögin nå til allra skipa å þessu svæði og öðlast gildi.")
    assert "ná til allra skipa á þessu" in act.body


# ── two readings of one page ─────────────────────────────────────────────────

def row(y, text, x=80.0, step=30.0):
    return [(x + step * i, y - 5, x + step * i + 25, y + 5, w) for i, w in enumerate(text.split())]


def read_words(ws):
    return [" ".join(w[4] for w in sorted(r)) for r in sorted(st.chain(ws), key=lambda r: r[0][1])]


def test_an_article_heading_only_the_text_layer_has_is_put_in_its_place():
    ocr = row(100, "Texti fyrri greinar endar hér.") + row(160, "Texti seinni greinar byrjar hér.")
    layer = row(101, "Texli fyrri greinar cndar hjer.") + row(130, "4. gr.", x=220) + row(161, "Texli seinni greinar.")
    assert read_words(st.with_headings(ocr, layer)) == ["Texti fyrri greinar endar hér.", "4. gr.", "Texti seinni greinar byrjar hér."]


def test_a_garbled_heading_gives_way_to_a_readable_one():
    ocr = row(100, "Texti fyrri greinar endar hér.") + row(130, "=: øm", x=220) + row(160, "Texti seinni greinar.")
    layer = row(131, "4. gr.", x=220)
    assert read_words(st.with_headings(ocr, layer))[1] == "4. gr."


def test_a_heading_both_have_and_text_stay_as_they_are():
    ocr = row(130, "5. gr.", x=220) + row(160, "samkvæmt ákvæðum þeim sem hér segir")
    layer = row(130, "3. gr.", x=220) + row(160, "2. gr.", x=100)
    assert read_words(st.with_headings(ocr, layer)) == ["5. gr.", "samkvæmt ákvæðum þeim sem hér segir"]


# ── one act as the gazette's website cuts it out of the volume (from 2001) ───

def clipping(*pages, mark=()):
    return [st.Sheet([[x, y, 595 - x, 11, t] for y, x, t in lines], list(marks), [], 100, 495) for lines, marks in zip(pages, mark)]


def test_a_clipping_gives_only_its_own_act():
    sheets = clipping(
        [(60, 100, "Lög þessi öðlast þegar gildi og taka til allra skóla landsins."), (80, 240, "Gjört á Bessastöðum, 1. mars 2001."),
         (120, 278, "LÖG"), (135, 200, "um próf í skólum."), (150, 100, "FORSETI ÍSLANDS gjörir kunnugt: Alþingi hefur fallist á lög þessi:"),
         (170, 285, "1. gr."), (185, 100, "Próf skal halda einu sinni á ári hverju í öllum skólum landsins.")],
        [(60, 100, "Lög þessi öðlast þegar gildi og taka til allra skóla landsins."), (80, 240, "Gjört á Bessastöðum, 2. mars 2001."),
         (120, 270, "AUGLÝSING"), (135, 200, "um próf í skólum.")],
        mark=([(117, 14)], [(30, 14), (117, 15)]))
    act = st.clip(sheets, st.Entry(14, 2, 3, "LÖG um próf í skólum.", 1, 2))
    assert [line.text for line in act.lines][0] == "LÖG" and act.lines[-1].text == "Gjört á Bessastöðum, 2. mars 2001."
    assert {line.page for line in act.lines} == {1, 2} and act.columns[1] == (100, 495)


def test_a_heading_inside_the_act_does_not_end_it():
    sheets = clipping([(60, 278, "LÖG"), (75, 200, "um próf í skólum."), (90, 285, "1. gr."), (120, 270, "AUGLÝSING"), (135, 200, "Fylgiskjal með lögunum.")],
                      mark=([(57, 14)],))
    assert len(st.clip(sheets, st.Entry(14, 2, 3, "LÖG um próf í skólum.", 1, 1)).lines) == 5


def test_the_right_act_is_taken_of_two_on_one_page():
    sheets = clipping([(60, 278, "LÖG"), (75, 200, "um skipulag."), (90, 100, "FORSETI ÍSLANDS gjörir kunnugt:"), (105, 100, "Lög þessi öðlast þegar gildi."),
                       (160, 278, "LÖG"), (175, 200, "um próf í skólum."), (190, 100, "FORSETI ÍSLANDS gjörir kunnugt:"), (205, 100, "Próf skal halda.")],
                      mark=([(30, 13), (157, 14)],))
    assert [line.text for line in st.clip(sheets, st.Entry(14, 2, 3, "LÖG um próf í skólum.", 1, 1)).lines][1:] == \
        ["um próf í skólum.", "FORSETI ÍSLANDS gjörir kunnugt:", "Próf skal halda."]


def test_a_running_head_on_the_next_page_does_not_beat_a_heading_that_can_be_read():
    """2/1935: the index gives a wrong page, the margin number beside the heading is unread, and page 7 has "2" at the top."""
    def page(lines, marks):
        return st.Sheet([[x, y, 500 - x, 11, t] for y, x, t in lines], marks, [], 90, 410)
    pages = {
        5: page([(90, 230, "LÖG"), (110, 180, "um meðferð mjólkur."), (150, 95, "Vér Christian hinn Tíundi, af guðs náð"), (553, 134, "Gjört á Amalíuborg, 7. janúar 1935.")], [(72, 1)]),
        6: page([(96, 230, "LÖG"), (113, 100, "um til þess greiða fyrir sláturfj ver"), (156, 90, "Vér Christian hinn Tíundi, af guðs náð"), (237, 235, "1. gr."),
                 (250, 111, "Til þess að greiða fyrir innanlandsverzlun skipar ráðherra nefnd.")], []),
        7: page([(82, 90, "félög fyrir, og ekki falla undir ákvæði þessarar greinar."), (250, 111, "Nefndin ákveður verðlag á kjöti.")], [(70, 2)]),
        8: page([(83, 90, "Skylt er öllum að láta skýrslur í té."), (300, 230, "LÖG"), (320, 180, "um verkamannabústaði."), (350, 95, "Vér Christian hinn Tíundi, af guðs náð")], [(70, 2), (301, 3)])}
    entries = [st.Entry(1, 7, 1, "Lög um meðferð mjólkur", 5, 5), st.Entry(2, 9, 1, "Lög ráðstafanir um viðskiptum með afurðir og ákveða verðlag á þeim", 68, 68),
               st.Entry(3, 9, 1, "Lög um verkamannabústaði", 8, 8)]
    acts = {a.entry.nr: a for a in st.cut(pages, entries, fill=True)}
    assert (acts[2].lines[0].page, acts[2].lines[0].text) == (6, "LÖG") and acts[1].lines[-1].page == 5


def _sheet(lines, marks=()):
    return st.Sheet([[x, y, 500 - x, 11, t] for y, x, t in lines], list(marks), [], 90, 410)


ROYAL = "Vér Christian hinn Tíundi, af guðs náð"


def test_the_closing_words_of_an_act_are_not_the_heading_of_the_next():
    """7/1935: "Lög þessi öðlast þegar gildi." stands under the running head of the page where the act ends."""
    pages = {35: _sheet([(90, 90, "Skylt er að greiða skatt."), (339, 125, "Gjört á Amalíuborg, 9. janúar 1935.")], [(76, 6)]),
             36: _sheet([(98, 230, "LÖG"), (118, 200, "um fiskimatsstjóra."), (147, 98, ROYAL), (239, 235, "1. gr."), (251, 120, "Ráðherra skipar matsstjóra.")]),
             37: _sheet([(78, 230, "4. gr."), (82, 90, "Lög þessi öðlast þegar gildi."), (124, 128, "Gjört á Amalíuborg, 9. janúar 1935."), (249, 230, "LÖG"), (270, 200, "um póst og síma."), (294, 98, ROYAL)], [(70, 7), (250, 8)])}
    entries = [st.Entry(7, 9, 1, "Lög um fiskimatssljóra. „8637 ss. d. Lög um sljórn og starfrækslu póst- símamála og", 37, 39), st.Entry(8, 9, 1, "Lög um póst og síma", 37, 40)]
    acts = {a.entry.nr: a for a in st.cut(pages, entries, fill=True)}
    assert (acts[7].lines[0].page, acts[7].lines[0].text) == (36, "LÖG")
    assert (acts[8].lines[0].page, acts[8].lines[0].text) == (37, "LÖG")


def test_a_title_the_index_has_lost_does_not_claim_the_first_act_it_meets():
    """28/1935 is only "Lög um 2" in the index as read, which is how every act begins."""
    pages = {6: _sheet([(96, 230, "LÖG"), (113, 100, "um ráðstafanir vegna viðskipta."), (156, 90, ROYAL), (237, 235, "1. gr.")]),
             7: _sheet([(82, 90, "félög fyrir, og ekki falla undir ákvæði greinarinnar.")], [(70, 2)]),
             74: _sheet([(120, 90, "Skylt er að greiða skatt."), (210, 199, "Gjört á Amalíuborg, 9. janúar 1935."), (352, 230, "LÖG"), (372, 100, "um bráðabirgðabreyting nokkurra laga."), (398, 90, ROYAL)], [(69, 28)])}
    entries = [st.Entry(2, 9, 1, "Lög um ráðslafanir vegna viðskipla", 68, 68), st.Entry(28, 9, 1, "Lög um 2", None, None)]
    acts = {a.entry.nr: a for a in st.cut(pages, entries, fill=True)}
    assert acts[2].lines[0].page == 6 and (acts[28].lines[0].page, acts[28].lines[0].text) == (74, "LÖG")


@pytest.mark.parametrize("read, meant", [
    ("Lög um breyting á lögum nr. 58 S. sept. 1931, um einkasölu ríkisins á tóbaki", "Lög um breyting á lögum nr. 58 8. sept. 1931, um einkasölu ríkisins á tóbaki"),
    ("Lög um um náttúrurannsóknir", "Lög um náttúrurannsóknir"),
    ("Lög um atvinnu við siglingar á Íslenzkum skipum", "Lög um atvinnu við siglingar á íslenzkum skipum"),
    ("Lög um heimild til að taka á leigu húsnæði Í sveitum", "Lög um heimild til að taka á leigu húsnæði í sveitum"),
    ("Auglýsing um breyting á viðauka Í við tollalög nr. 55 30. mars 1987", "Auglýsing um breyting á viðauka I við tollalög nr. 55 30. mars 1987"),
    ("Auglýsing um lán til Íslenzka ríkisins", "Auglýsing um lán til íslenzka ríkisins"),
    ("Lög um breyting á 1. nr. 50 1927, um gjald af innlendum tollvörum", "Lög um breyting á l. nr. 50 1927, um gjald af innlendum tollvörum"),
    ("Lög um breyting á 1. gr. laga nr. 50 1927", "Lög um breyting á 1. gr. laga nr. 50 1927"),
])
def test_misreadings_that_recur_in_titles_are_put_right(read, meant):
    assert st._put_right(read) == meant


@pytest.mark.parametrize("line", ["Vér Christan hinn Tíundi, af guðs náð", "Vér Christien hinn Tíundi", "Vér Cbristjan hinn Tíundi", "Vér Christtan hinn Tíundi"])
def test_the_king_is_known_however_his_name_is_read(line):
    assert st._PREAMBLE.search(line)


@pytest.mark.parametrize("title", ["Auglýsing um að forseti Íslands sé kominn úr utanför og hafi aftur tekið við stjórnarstörfum", "Auglýsing um að forseti Íslands hafi tekið við stjórnarstörfum á ný"])
def test_the_return_of_the_head_of_state_is_left_out(title):
    assert st.left_out(title)


def test_the_constitution_is_a_law():
    assert st.kind_of("Stjórnarskrá lýðveldisins Íslands") == "Lög" and st.kind_of("Stjórnarskipunarlög um breyting á stjórnarskrá") == "Breytingalög"


def test_a_sentence_that_names_the_gazette_is_text():
    body = [(100 + 40 * k, y, 135 + 40 * k, y + 10, w) for y in range(100, 500, 14) for k, w in enumerate("hér eru orð í venjulegum texta".split())]
    line = [(100 + 40 * k, 520, 135 + 40 * k, 530, w) for k, w in enumerate("Stjórnartíðindi 1961, A-deild, bls. 231, skulu gilda".split())]
    assert "A-deild" in st.lay_out(body + line).lines[-1][4]


def test_a_place_given_by_hand_is_taken_from_the_act_that_was_put_there():
    """Nr. 360/1997 is a statement of accounts; the table of contents gave it the name, and so the place, of nr. 361."""
    pages = {76: _sheet([(91, 230, "LÖG"), (110, 100, "um lyf."), (144, 90, ROYAL), (446, 125, "Gjört á Sorgenfríhöll, 11. júní 1938.")]),
             77: _sheet([(84, 230, "LÖG"), (110, 100, "um raforku."), (144, 90, ROYAL), (446, 125, "Gjört á Sorgenfríhöll, 11. júní 1938.")])}
    entries = [entry(88, "Lög um lyf", 76), entry(89, "Lög um raforku", 77)]
    acts = {a.entry.nr: a for a in st.cut(pages, entries, by_hand={90: (77, 80)})}
    assert acts[88].lines and acts[90].lines[0].text == "LÖG" and not acts[89].lines


def test_an_act_the_index_has_lost_can_be_placed_by_hand():
    """50/1938 is neither in the index as read nor numbered in the margin: it was the end of 49/1938."""
    pages = {76: _sheet([(91, 230, "LÖG"), (110, 100, "um sérleyfi til vinnslu."), (144, 90, ROYAL), (446, 125, "Gjört á Sorgenfríhöll, 11. júní 1938.")]),
             77: _sheet([(84, 230, "LÖG"), (92, 200, "i"), (123, 90, ROYAL), (263, 125, "Gjört á Sorgenfríhöll, 11. júní 1938.")])}
    acts = {a.entry.nr: a for a in st.cut(pages, [st.Entry(49, 11, 6, "Lög um sérleyfi til vinnslu", 76, 76)], by_hand={50: (77, 80)})}
    assert acts[49].lines[-1].page == 76 and acts[50].lines[0].text == "LÖG" and acts[50].entry.first == 77


def test_the_word_above_belongs_to_the_act_whose_number_was_found_in_the_margin():
    """50/1937: "LÖG" was first given to no. 49, whose title in the index runs on into no. 50."""
    pages = {85: _sheet([(237, 230, "LÖG"), (259, 200, "um friðun hreindýra."), (280, 90, ROYAL), (528, 125, "Gjört á Amalíuborg, 5. júlí 1937.")], [(58, 48), (238, 49)]),
             86: _sheet([(84, 230, "LÖG"), (102, 380, "."), (106, 100, "um breyting á 10. gr. tilskipunar um fjárforráð ómyndugra á Íslandi,"), (119, 200, "18. febr. 1847."), (138, 90, ROYAL)], [(85, 50)])}
    entries = [st.Entry(49, 5, 7, "Lög um friðun hreindýra 0 S. d. Lög um breyting á 10. gr. tilskipunar um fjárforráð ómyndugra á Íslandi, 18. febr. 1847", 86, 86), st.Entry(50, 5, 7, "Lög um breyting á 10. gr. tilskipunar um fjárforráð ómyndugra á Íslandi, 18. febr. 1847", 86, 86)]
    acts = {a.entry.nr: a for a in st.cut(pages, entries, fill=True)}
    assert acts[50].lines[0].text == "LÖG" and acts[49].lines[-1].page == 85


def _read(*lines, title="Lög um próf", year=1941):
    return st.read_act(st.Act(st.Entry(5, 7, 5, title, 10, 10), [st.Line(10, *((235, 100 + 14 * i, 270) if len(t) <= 12 else (150, 100 + 14 * i, 360) if t.startswith(("Breyting á lögum", "með síðari")) else (60, 100 + 14 * i, 450)), 9, t) for i, t in enumerate(lines)], columns={10: (60, 450)}), year)


@pytest.mark.parametrize("who", ["RíKrssTjóri ÍsLanDs", "BíKisstjórr ÍstanDs", "AfKisstJÓrI ÍSLANDS", "JíKIssTjÓRI ÍsLanDs", "Rímrsstjórr ÍsLanDs", "RíKisstzóri Ístanns", "Ráðuneyti Íslands, handhafi konungsvalds,"])
def test_enacting_words_of_the_war_years_are_no_part_of_the_act(who):
    r = _read("LÖG", "um próf.", who, "gjörir kunugt: Alþingi hefur fallizt á lög þessi og ég staðfest þau með sam-", "þykki mínu:", "1. gr.", "Próf skulu haldin á hverju vori.")
    assert r.body == "1. gr. 1. mgr.\nPróf skulu haldin á hverju vori." and "kunugt" in r.preamble and r.title == "Lög um próf"


def test_specks_between_the_title_and_the_enacting_words_go():
    r = _read("LÖG", "um próf.", ", “ . . “ lá EA . N - FA Fa", "Vér Christian hinn Tíundi, af guðs náð konungur Íslands og Danmerkur,", "Vinda og Gauta, hertogi í Slésvík,", "Gjörum kunnugt: Alþingi hefir fallizt á lög þessi og Vér staðfest þau:", "1. gr.", "Próf skulu haldin á hverju vori.")
    assert r.body == "1. gr. 1. mgr.\nPróf skulu haldin á hverju vori."


def test_the_reasons_for_a_provisional_act_stay_but_not_the_kings_titles():
    why = "Gjörum kunnugt: Atvinnumálaráðherra Vor hefir þegnlega tjáð Oss, að brýna nauðsyn beri til að halda próf þegar á þessu sumri vegna þess hve margir nemendur " \
          "voru frá námi síðastliðinn vetur, og að ekki sé unnt að bíða þess að Alþingi komi saman, svo sem ráðherra hefir nánar gert grein fyrir í tillögum sínum. Fyrir því viljum Vér:"
    r = _read("BRÁÐABIRGÐALÖG", "um próf.", "Vér Christian hinn Tíundi, af guðs náð konungur Íslands og Danmerkur,", "Vinda og Gauta, hertogi í Slésvík, Holtsetalandi,", "Láenborg og Aldinborg,", why, "1. gr.", "Próf skulu haldin.", title="Bráðabirgðalög um próf")
    assert r.body.startswith("Gjörum kunnugt: Atvinnumálaráðherra Vor") and "Tíundi" not in r.body and "Próf skulu haldin." in r.body


def test_the_index_does_not_rename_an_act_whose_heading_can_be_read():
    """45/1988 is a notice that a regulation has been changed; the index lists the regulation."""
    title = "Auglýsing um staðfesting handhafa valds forseta Íslands á breytingu á reglugerð"
    assert st._as_title(["AUGLÝSING", "um staðfesting handhafa valds forseta Íslands á breytingu á reglugerð"], "Reglugerð um breyting á reglugerð nr. 78/1979") == title


@pytest.mark.parametrize("words", ["Gjörum kunnngt:", "Giörum kunnugt:", "fjörum kunnugt:", "Gjörum kun n ugt:", "Gjörum kunnugl:"])
def test_the_kings_titles_go_however_the_last_line_is_read(words):
    r = _read("LÖG", "um próf.", "Vér Christian hinn Tíundi, af guðs náð konungur Íslands og Danmerkur,", "Vinda og Gauta, hertogi í Slésvík, Holtsetalandi, Stórmæri, Þéttmerski,", "Láenborg og Aldinborg,",
              f"{words} Alþingi hefir fallizt á lög þessi og Vér staðfest þau með samþykki Voru:", "1. gr.", "Próf skulu haldin á hverju vori.")
    assert r.body == "1. gr. 1. mgr.\nPróf skulu haldin á hverju vori."


def test_the_name_of_an_article_that_stands_below_its_number():
    r = _read("LÖG", "um próf.", "1. gr.", "Gildissvið.", "Lög þessi taka til allra prófa í skólum landsins.", "2. gr.", "Próf skulu haldin á hverju vori.", year=1993)
    assert r.body == "1. gr. Gildissvið.\n1. gr. 1. mgr.\nLög þessi taka til allra prófa í skólum landsins.\n\n2. gr. 1. mgr.\nPróf skulu haldin á hverju vori."


def test_a_clipping_that_begins_with_another_act():
    """27/2001: the page before the act came along, with the heading of the act before."""
    sheets = clipping([(60, 278, "LÖG"), (75, 200, "um framkvæmd samnings um bann."), (90, 100, "FORSETI ÍSLANDS gjörir kunnugt:")],
                      [(60, 100, "Lög þessi öðlast þegar gildi og taka til allra skóla landsins."), (120, 278, "LÖG"), (135, 200, "um próf í skólum."), (150, 100, "FORSETI ÍSLANDS gjörir kunnugt:")], mark=([], []))
    assert [line.text for line in st.clip(sheets, st.Entry(27, None, None, "LÖG um próf í skólum.", 1, 2)).lines][:2] == ["LÖG", "um próf í skólum."]


def test_a_clipping_with_the_heading_to_one_side():
    """138/2001: the lines on the page are so few and short that its middle is not where the heading is."""
    sheets = [st.Sheet([[238, 84, 355, 10, "Ólafur Ragnar Grímsson."], [279, 216, 315, 16, "LÖG"], [195, 235, 398, 11, "um próf í skólum."], [99, 302, 481, 11, "gjörir kunnugt: Alþingi hefur"]], [], [], 99, 373)]
    assert st.clip(sheets, st.Entry(138, None, None, "LÖG um próf í skólum.", 1, 1)).lines[0].text == "LÖG"


def test_a_clipping_without_the_act():
    """The website has the budget under number 158/2002."""
    sheets = clipping([(60, 270, "FJÁRLÖG"), (75, 200, "fyrir árið 2002."), (90, 100, "FORSETI ÍSLANDS gjörir kunnugt:")], mark=([],))
    assert st.clip(sheets, st.Entry(158, None, None, "LÖG um veitingu ríkisborgararéttar.", 1, 1)).lines == []


@pytest.mark.parametrize("mark", ["STJÓRNARTÍÐI NDI A 25 – 2001", "STJÓRNARTÍ Ð I ND I A 3 – 2001", "STJÓRNARTÍÐI NDI A 20", "Gutenberg", "Stjórnartíðindi A 25, nr. 158. Útgáfudagur 16. janúar 2002."])
def test_the_printers_marks_of_the_last_printed_years(mark):
    words = [(100 + 60 * i, 100 + 14 * k, 150 + 60 * i, 110 + 14 * k, w) for k in range(5) for i, w in enumerate("Próf skulu haldin á hverju vori".split())]
    words += [(100 + 40 * i, 620, 135 + 40 * i, 630, w) for i, w in enumerate(mark.split())]
    assert len(st.lay_out(words).lines) == 5


def test_a_chapter_with_two_headings():
    r = _read("LÖG", "um próf.", "I. KAFLI", "Menntamál.", "Breyting á lögum nr. 74/1938, um próf,", "með síðari breytingum.", "1. gr.", "Próf skulu haldin á hverju vori.", year=1993)
    assert r.body == "I. KAFLI Menntamál. Breyting á lögum nr. 74/1938, um próf, með síðari breytingum.\n\n1. gr. 1. mgr.\nPróf skulu haldin á hverju vori."


def test_the_head_of_a_table_is_not_the_name_of_an_article():
    r = _read("LÖG", "um próf.", "1. gr.", "Árin", "Próf skulu haldin á hverju vori.", year=1937)
    assert r.body == "1. gr. 1. mgr.\nÁrin\nPróf skulu haldin á hverju vori."


# ── two readings of one table of contents ────────────────────────────────────

def _e(nr, day, month, title, first=None, last=None):
    return st.Entry(nr, day, month, title, first, last or first)


def _by_number(entries):
    return {e.nr: (e.title, e.first) for e in entries}


def test_what_one_reading_of_the_table_lost_the_other_has():
    a = [_e(37, 16, 4, "Reglugerð um vélgæzlupróf á íslenzkum mótorskipum", 116), _e(39, 16, 4, "Reglugerð um sölu áfengis til iðnaðar o. fl", 129)]
    b = [_e(38, 16, 4, "Reglugerð um sölu áfe ngis til lækninga", 120), _e(39, 16, 4, "Reglugerd um sålu åfengis til idnadar o. fl", 129)]
    assert _by_number(st.agree(a, b)) == {37: ("Reglugerð um vélgæzlupróf á íslenzkum mótorskipum", 116), 38: ("Reglugerð um sölu áfe ngis til lækninga", 120),
                                          39: ("Reglugerð um sölu áfengis til iðnaðar o. fl", 129)}


def test_an_act_under_two_numbers_gets_the_one_no_other_act_claims():
    a = [_e(1, 12, 7, "Auglýsing um breyting á gjaldskrá frá 21. nóv. 1931", 210), _e(34, 11, 4, "Auglýsing um og sölu á innflutning trjáplöntum", 115),
         _e(81, 24, 7, "Samþykkt fyrir Veiði- og fiskræktarfélagið Víðidalsá", 212)]
    b = [_e(1, 11, 1, "Samþykkt um forkaupsrétt Siglufjarðarkaupstaðar", 2), _e(34, 10, 4, "Hafnarreglugerð fyrir Hnífsdalsverzlunarstað", 112),
         _e(35, 11, 4, "Auglýsing um innflutning og sölu á trjáplöntum", 115), _e(81, 12, 7, "Auglýsing um breyting á gjaldskrá frá 21. nóv. 1931", 210),
         _e(84, 24, 7, "Samþykkt fyrir Veiði- og fiskræktarfélagið Víðidalsá", 212)]
    got = _by_number(st.agree(a, b))
    assert {n: t.split()[0] + " " + str(p) for n, (t, p) in got.items()} == {1: "Samþykkt 2", 34: "Hafnarreglugerð 112", 35: "Auglýsing 115", 81: "Auglýsing 210", 84: "Samþykkt 212"}


def test_the_page_that_fits_between_its_neighbours_is_taken():
    a = [_e(3, 15, 1, "Reglugerð um kosningu af hálfu útvarpsnotenda", 12, 19), _e(5, 30, 1, "Reglugerð um framkvæmd tollgæzlu", 2226), _e(9, 22, 1, "Reglugerð um innlenda tollvörugerð", 42, 44)]
    b = [_e(3, 15, 1, "Reglugerð um kosningu af hálfu útvarpsnotenda", 12, 19), _e(5, 30, 1, "Reglugerd um framkvæmd tollgæzlu", 22, 96), _e(9, 22, 1, "Reglugerð um innlenda tollvörugerð", 42, 44)]
    assert _by_number(st.agree(a, b))[5] == ("Reglugerð um framkvæmd tollgæzlu", 22)
    assert _by_number(st.agree(b, a))[5][1] == 22


def test_a_page_only_one_reading_has_is_taken():
    """Nr. 427/1984: one reading left the page numbers in the name. A page misread further up does not count against it."""
    a = [_e(420, 1, 9, "Auglýsing um umferð", 1670), _e(427, 28, 12, "Reglur um orlof kennara 682—684", None), _e(432, 5, 11, "Reglugerð um skuldbreytingu", 693)]
    b = [_e(420, 1, 9, "Auglýsing um umferð", 1670), _e(427, 28, 12, "Reglur um orlof kennara", 682), _e(432, 5, 11, "Reglugerð um skuldbreytingu", 693)]
    assert _by_number(st.agree(a, b))[427] == _by_number(st.agree(b, a))[427] == ("Reglur um orlof kennara", 682)


def test_two_acts_of_one_day_with_like_names_stay_two():
    a = [_e(93, 10, 9, "Samþykkt fyrir Vatnsveitufélag Selfoss", 249), _e(94, 10, 9, "Gjaldskrá um vatnsskatt í Vatnsveitufélagi Selfoss", 254)]
    b = [_e(93, 10, 9, "Samþykkt fyrir Vatnsveitufélag Selfoss", 249), _e(95, 10, 9, "Reglugerð fyrir vatnsveitu Ólafsfjarðarkauptúns", 255), _e(96, 10, 9, "Gjaldskrá vatnsveitu Ólafsfjarðarkauptúns", 257)]
    assert sorted(_by_number(st.agree(a, b))) == [93, 94, 95, 96]


def test_one_reading_alone_is_left_as_it_is():
    a = [_e(1, 11, 1, "Reglugerð um eitt", 1), _e(2, 12, 1, "Reglugerð um tvennt", 2)]
    assert st.agree(a, []) == a and st.agree(a, a) == a


def test_page_numbers_the_volume_does_not_have_are_two_run_together():
    read = [_e(7, 11, 1, "Reglugerð um gjaldeyrisverzlun", 3032), _e(121, 7, 12, "Hafnarreglugerð", 312322), _e(9, 22, 1, "Reglugerð um tollvörugerð", 4944), _e(96, 10, 9, "Gjaldskrá", 257, 9258),
            _e(8, 15, 1, "Reglugerð um mjólk", 32, 41), _e(500, 1, 12, "Reglugerð um eitt", 1011, 1012)]
    got = {e.nr: (e.first, e.last) for e in st.within(read, 485)}
    assert got == {7: (30, 32), 121: (312, 322), 9: (None, None), 96: (257, 257), 8: (32, 41), 500: (10, 11)}
    assert st.within(read[-1:], 1400) == read[-1:]
