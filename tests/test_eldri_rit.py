"""Older law books: file names → bibliographic data, two readings → one text with printed page numbers."""
import pytest

from engine.processors.eldri_rit import build_text, confirmed_words, parse_name, printed_numbers


def _ln(text, *, par=(1, 1), y=100.0, x0=72.0, x1=420.0, conf=90):
    return {"par": list(par), "conf": conf, "box": [x0, y, x1, y + 10], "text": text}


def _page(ocr, layer=(), index=1):
    return {"index": index, "model": "isl", "ocr": list(ocr), "layer": list(layer)}


# ── file names ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name, authors, title, year", [
    ("Einar Arnórsson - Réttarsaga Alþingis (1945)_útg1.0-OCR.pdf", ["Einar Arnórsson"], "Réttarsaga Alþingis", 1945),
    ("Almenn hegningarlög (1939)_útg1.0-OCR.pdf", [], "Almenn hegningarlög", 1939),
    ("Sóttvarnabók I - Sóttvarnir gegn útlöndum (1936)_útg1.0-OCR.pdf", [], "Sóttvarnabók I – Sóttvarnir gegn útlöndum", 1936),
    ("Einar Arnórsson - Lög Íslands, öll þau, er nú gilda - I. bindi (1914-1919)_útg1.0-OCR.pdf", ["Einar Arnórsson"],
     "Lög Íslands, öll þau, er nú gilda – I. bindi", 1919),
    ("Lárus H. Bjarnason, Kristján Ólafur Þorgrímsson, og Tryggvi Gunnarsson - Nefndarálit (1904)_útg1.1-OCR.pdf",
     ["Lárus H. Bjarnason", "Kristján Ólafur Þorgrímsson", "Tryggvi Gunnarsson"], "Nefndarálit", 1904),
    ("Magnús Stephensen og L. E. Sveinbjörnsson - Lögfræðisleg formálabók (1886)_útg1.0-OCR.pdf",
     ["Magnús Stephensen", "L. E. Sveinbjörnsson"], "Lögfræðisleg formálabók", 1886),
    ("Jón Kjartansson (tók saman) - Íslenskur ríkisborgari (1921)_útg1.0-OCR.pdf", ["Jón Kjartansson"], "Íslenskur ríkisborgari", 1921),
    ("Dansk-isländska förbundstraktaten_útg1.0-OCR.pdf", [], "Dansk-isländska förbundstraktaten", None),
])
def test_a_file_name_gives_authors_title_and_year(name, authors, title, year):
    got = parse_name(name)
    assert (got.authors, got.title, got.year) == (authors, title, year)


def test_the_id_is_readable_and_tells_editions_apart():
    a = parse_name("Einar Arnórsson - Kyrrsetning og lögbann (1925)_útg1.0-OCR.pdf")
    b = parse_name("Einar Arnórsson - Kyrrsetning og lögbann (1937)_útg1.0-OCR.pdf")
    assert a.external_id == "einar-arnorsson-kyrrsetning-og-logbann-1925"
    assert b.external_id == "einar-arnorsson-kyrrsetning-og-logbann-1937"


def test_a_new_version_of_the_scan_is_the_same_book():
    a = parse_name("Einar Arnórsson - Þjóðréttarsamband Íslands og Danmerkur (1923)_útg1.0-OCR.pdf")
    b = parse_name("Einar Arnórsson - Þjóðréttarsamband Íslands og Danmerkur (1923)_útg1.1-OCR.pdf")
    assert a.external_id == b.external_id and b.version == "1.1"


def test_foreign_letters_in_an_id():
    assert parse_name("Konrad von Maurer - Über das Verhältniß (1873)_útg1.0-OCR.pdf").external_id == "konrad-von-maurer-uber-das-verhaltniss-1873"


def test_long_titles_that_begin_alike_get_different_ids():
    long = "Álitsskjal um skattamál Íslands, samið af nefnd þeirri, sem skipuð var samkvæmt konungsúrskurði 29. dag október "
    a, b = parse_name(f"{long}A (1877)_útg1.0-OCR.pdf"), parse_name(f"{long}B (1877)_útg1.0-OCR.pdf")
    assert a.external_id != b.external_id and len(a.external_id) <= 100


# ── printed page numbers ─────────────────────────────────────────────────────

def test_numbers_at_the_foot_of_the_page_are_found():
    pages = [[_ln("Texti síðunnar byrjar hér", y=80), _ln("og endar hér", y=500), _ln(str(n), y=560)] for n in range(3, 13)]
    assert printed_numbers(pages) == list(range(3, 13))


def test_a_misread_number_follows_its_neighbours():
    pages = [[_ln(f"— {n if n != 7 else '1'} —", y=60), _ln("Texti", y=80)] for n in range(3, 13)]
    assert printed_numbers(pages) == list(range(3, 13))


def test_a_book_without_numbers_gets_none():
    assert printed_numbers([[_ln("Texti án talna", y=80)]] * 10) == [None] * 10


def test_a_number_only_the_text_layer_read_counts_as_well():
    ocr = [[_ln("|" if n % 2 else str(n), y=60), _ln("Texti", y=80)] for n in range(3, 13)]
    layer = [[_ln(f"— {n} —" if n % 2 else "*", y=60), _ln("Texti", y=80)] for n in range(3, 13)]
    assert printed_numbers(ocr, layer) == list(range(3, 13))


# ── which reading ────────────────────────────────────────────────────────────

def test_words_both_readings_agree_on_are_confirmed():
    page = _page([_ln("Það er réttur")], [_ln("Pað er réttur")])
    assert confirmed_words([page]) == {"er", "réttur"}


def test_the_new_reading_stands_unless_the_text_layer_is_clearly_better():
    good, bad, other = ("lögin gilda um alla menn " * 10, "lögxn gxlda xm axla mxnn " * 10, "lcgin gikla urn aila rnenn " * 10)
    elsewhere = _page([_ln(good)], [_ln(good)])
    text, _, used = build_text([elsewhere, _page([_ln(bad)], [_ln(good)]), _page([_ln(good)], [_ln(other)])])
    assert used == ["ocr", "layer", "ocr"]
    assert "lögxn" not in text


def test_a_title_page_has_too_few_words_to_judge_by():
    elsewhere = _page([_ln("samið um rétt")], [_ln("samið um rétt")])
    title = _page([_ln("ÍSLENSKUR SJÓRJETTUR SAMIÐ")], [_ln("ÍSLBNSKUR SAMIÐ UM RÉTT")])
    assert build_text([elsewhere, title])[2] == ["ocr", "ocr"]


# ── the text ─────────────────────────────────────────────────────────────────

def test_lines_are_joined_into_paragraphs_and_hyphens_closed():
    page = _page([_ln("Dómari skal kveða upp úr-", y=80), _ln("skurð sinn.", y=92), _ln("Ný málsgrein.", par=(1, 2), y=110)])
    assert build_text([page])[0] == "Dómari skal kveða upp úrskurð sinn.\n\nNý málsgrein."


def test_gothic_hyphens_and_the_long_s_are_written_as_today():
    page = _page([_ln("das iſt die Verſamm=", y=80), _ln("lung", y=92)])
    assert build_text([page])[0] == "das ist die Versammlung"


def test_a_sentence_that_runs_over_a_page_stays_whole_and_the_page_is_marked():
    said = ["Kaupandi greiðir verðið", "þegar varan er afhent.", "Seljandi ber áhættu", "uns kaupandi sækir hlutinn.",
            "Vanefndir varða bótum", "eftir almennum reglum.", "Riftun er heimil", "sé dráttur verulegur."]
    pages = [_page([_ln(str(n), y=50), _ln(t, par=(1, 2), y=80)], index=n) for n, t in enumerate(said, 1)]
    text, offsets, _ = build_text(pages)
    assert text.startswith("Kaupandi greiðir verðið þegar varan er afhent.\n\nSeljandi ber")
    assert [o["printed"] for o in offsets] == list(range(1, 9))
    assert [text[o["char"]:].split()[0] for o in offsets[:3]] == ["Kaupandi", "þegar", "Seljandi"]
    assert offsets[0]["pdf"] == 2


def test_a_word_divided_between_pages_is_closed():
    pages = [_page([_ln("Hann var dóm-", y=80)], index=1), _page([_ln("ari þar.", y=80)], index=2)]
    assert build_text(pages)[0] == "Hann var dómari þar."


def test_running_heads_are_left_out_also_when_misread():
    heads = ["Yfirréttardómr 16. júní 1873.", "Yfirréttardómr 2. maí 1874.", "Yfirréttardómr 9. júní 1873.", "Yiriéttardómr 1. júní 1873."]
    pages = [_page([_ln(f"{10 + i} {h}", y=50), _ln(f"Meginmál númer {i}.", par=(1, 2), y=80)], index=i) for i, h in enumerate(heads)]
    text = build_text(pages)[0]
    assert "dómr" not in text and "Meginmál númer 3." in text


def test_specks_read_as_letters_are_dropped_but_faint_text_is_kept():
    page = _page([_ln("T—S.", conf=0, y=60), _ln("fj", conf=35, y=70, par=(1, 2)), _ln("Búnsen etatsráðs", conf=40, y=80, par=(1, 3))])
    assert build_text([page])[0] == "Búnsen etatsráðs"


def test_dot_leaders_in_a_table_of_contents_are_shortened():
    page = _page([_ln("Inngangur ............................ 3", y=80), _ln("Aðild . . . . . . . . . 12", y=92, par=(1, 2))])
    assert build_text([page])[0] == "Inngangur … 3\n\nAðild … 12"


def test_specks_among_the_lines_are_dropped_whatever_their_certainty():
    lines = ["\\", '?**"', "Í | | ts | NN", "Dómari skal", "gæta að", "því."]
    page = _page([_ln(t, y=60 + 12 * i, conf=91, par=(1, 1 + min(i, 3))) for i, t in enumerate(lines)])
    assert build_text([page])[0] == "Dómari skal gæta að því."


def test_the_stamp_of_the_library_is_not_text():
    page = _page([_ln("LANDSBOKASAFN", y=60, x0=200, x1=300), _ln("CÓSBÓKASAFN (F ð", y=70, par=(1, 2)), _ln("Bók þessi er í Landsbókasafni.", y=80, par=(1, 3))])
    assert build_text([page])[0] == "Bók þessi er í Landsbókasafni."


def test_a_centred_chapter_title_becomes_a_heading():
    body = [_ln("Löng lína sem nær yfir alla síðuna og segir til um breidd hennar.", par=(1, 3 + i), y=120 + 12 * i, x0=72, x1=420) for i in range(4)]
    page = _page([_ln("II. KAFLI.", par=(1, 1), y=80, x0=210, x1=280), _ln("Um aðild.", par=(1, 2), y=95, x0=215, x1=275), *body])
    text = build_text([page])[0]
    assert text.startswith("## II. KAFLI.\n\n")
    assert "## Löng" not in text


def test_a_short_line_at_the_margin_is_not_a_heading():
    body = [_ln("Löng lína sem nær yfir alla síðuna og segir til um breidd hennar.", par=(1, 3 + i), y=120 + 12 * i) for i in range(4)]
    assert "##" not in build_text([_page([_ln("I. DEILD.", y=80, x0=72, x1=130), *body])])[0]


def test_blank_pages_give_nothing():
    assert build_text([_page([]), _page([_ln("Eini textinn.")], index=2)])[0] == "Eini textinn."
