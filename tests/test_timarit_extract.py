import fitz
import pytest

from engine.timarit.extract import (
    bin_known_ratio, dehyphenate, extract_article, has_text_layer, strip_running_lines,
)


def _pdf(pages):
    doc = fitz.open()
    for t in pages:
        doc.new_page().insert_text((72, 72), t, fontsize=11)
    return doc.tobytes()


# has_text_layer wants a page of >= 50 characters, so fixtures that must count as
# "has a text layer" carry a filler sentence after their first line.
_FILLER = " Hún fjallar um gildi samninga og efndir þeirra."


def test_strip_running_lines_removes_repeated_headers_and_page_numbers():
    pages = [f"Tímarit lögfræðinga\nEfni {i}.\n{i + 6}" for i in range(6)]
    out = strip_running_lines(pages)
    assert all("Tímarit lögfræðinga" not in p for p in out)
    assert all(not p.splitlines()[-1].strip().isdigit() for p in out)
    assert out[2].strip() == "Efni 2."


def test_strip_running_lines_keeps_lines_that_appear_rarely():
    pages = ["Sérstök fyrirsögn\nEfni.", "Önnur\nEfni.", "Þriðja\nEfni.", "Fjórða\nEfni."]
    assert strip_running_lines(pages)[0].startswith("Sérstök fyrirsögn")


def test_strip_running_lines_never_treats_a_whole_short_page_as_edge():
    # Digit folding makes "Efni 0." ... "Efni 5." one shape; on a three-line page
    # the middle line is body text, not a running head.
    pages = [f"Haus\nEfni {i}.\n{i + 6}" for i in range(6)]
    assert strip_running_lines(pages)[3] == "Efni 3."


def test_strip_running_lines_handles_blank_lines_and_a_second_header_line():
    pages = [f"Tímarit\nHöfundur\n\nKafli {i} fjallar um samninga.\nMeira texti {chr(97 + i)}.\nLokaorð {chr(65 + i)}.\n{i + 40}\n" for i in range(5)]
    out = strip_running_lines(pages)
    assert all("Tímarit" not in p and "Höfundur" not in p for p in out)
    assert all(not p.strip().splitlines()[-1].isdigit() for p in out)
    assert all("Kafli" in p for p in out)


def test_strip_running_lines_leaves_short_documents_alone():
    pages = ["Haus\nA.\n1", "Haus\nB.\n2"]
    assert strip_running_lines(pages) == pages


def test_dehyphenate_joins_lowercase_continuations_only():
    assert dehyphenate("breyting-\nar á lögum") == "breytingar á lögum"
    assert dehyphenate("Reykjavíkur-\nBorg") == "Reykjavíkur-\nBorg"        # capital: a real hyphenated name
    assert dehyphenate("nr. 42-\n2000") == "nr. 42-\n2000"


# R18: one rule set shared with the cross-page join (pdf_parser.resolve_hyphen_break).
@pytest.mark.parametrize("raw, expected", [
    # (a) conjunction continuation: suspended hyphen, keep it, one space
    ("ríkis-\nog sveitarfélaga", "ríkis- og sveitarfélaga"),
    ("lög-\neða reglugerða", "lög- eða reglugerða"),
    ("inn-\nog útflutningur", "inn- og útflutningur"),
    ("hvorki sveitar-\nné ríki", "hvorki sveitar- né ríki"),
    ("bóka-\nauk blaða", "bóka- auk blaða"),
    ("Hann sagði -\nog fór.", "Hann sagði - og fór."),       # a dash, not a word break
    # (b) acronym or digit before the hyphen: real hyphen, join without the newline
    ("EFTA-\ndómstóllinn", "EFTA-dómstóllinn"),
    ("EES-\nsamningurinn", "EES-samningurinn"),
    ("ÍSAL-\nsamningurinn", "ÍSAL-samningurinn"),
    ("3ja-\nmanna nefnd", "3ja-manna nefnd"),
    ("10-\nára", "10-ára"),
    ("nr. 42-\nmanna", "nr. 42-manna"),
    # (c) letter before the hyphen, lowercase continuation: drop the hyphen
    ("breyting-\nar á lögum", "breytingar á lögum"),
    ("Reykjavíkur-\nborg", "Reykjavíkurborg"),
    # (d) everything else is left alone
    ("Reykjavíkur-\nBorg", "Reykjavíkur-\nBorg"),
    ("nr. 42-\n2000", "nr. 42-\n2000"),
    ("Hann sagði -\nfór heim", "Hann sagði -\nfór heim"),
    ("kafla)-\nmanna", "kafla)-\nmanna"),
    ("EFTA-\nDómstóllinn", "EFTA-\nDómstóllinn"),
    ("sagði-\n\nNý málsgrein", "sagði-\n\nNý málsgrein"),
    ("lög-\nogni", "lögogni"),                              # "ogni" is not the word "og"
])
def test_dehyphenate_rules(raw, expected):
    assert dehyphenate(raw) == expected


def test_dehyphenate_is_linear_on_long_unbroken_runs():
    run = "a" * 200_000
    assert dehyphenate(run + "-\nb og c") == run + "b og c"


def test_dehyphenate_handles_several_breaks_in_one_text():
    raw = "ríkis-\nog sveitar-\nfélaga, EES-\nsamningurinn og breyting-\nar"
    assert dehyphenate(raw) == "ríkis- og sveitarfélaga, EES-samningurinn og breytingar"


def test_bin_ratio_separates_icelandic_from_noise():
    assert bin_known_ratio("dómstóll kvað upp úrskurð í málinu") > 0.8
    assert bin_known_ratio("T^/Teginreglur xq zzv fjkl") < 0.5


def test_has_text_layer():
    assert has_text_layer(["Texti sem er lengri en fimmtíu stafir á þessari síðu, vel og lengi."])
    assert not has_text_layer(["", "  ", "ab"])


def test_extract_article_builds_page_offsets_with_printed_numbers():
    pdf = _pdf([f"7\nFyrsta síða greinar.{_FILLER}", "8\nÖnnur síða greinar.", "9\nÞriðja síða."])
    ex = extract_article(pdf, source="timarit_logfraedinga", footnotes=False)
    assert ex.ocr_source == "embedded"
    assert [p["printed"] for p in ex.page_offsets] == [7, 8, 9]
    assert ex.body[ex.page_offsets[1]["char"]:].startswith("Önnur síða")
    assert "7\n" not in ex.body          # page numbers stripped as running lines


def test_extract_article_falls_back_to_ocr_when_no_text_layer():
    pdf = _pdf(["", "", ""])
    ex = extract_article(pdf, source="default", footnotes=False, ocr=lambda b: "OCR texti síðu.")
    assert ex.ocr_source == "tesseract-isl" and ex.body == "OCR texti síðu."
    assert ex.page_offsets == []       # OCR output carries no page boundaries


_NOISE = "xq zzv fjkl qwrt zzz qqq xxx vbn mnb kjh gfd sdf wer"


def test_extract_article_reocrs_below_bin_threshold():
    pdf = _pdf([_NOISE, "zzz qqq xxx"])
    ex = extract_article(pdf, source="default", footnotes=False, ocr=lambda b: "góður texti", ocr_bin_threshold=0.5)
    assert ex.ocr_source == "tesseract-isl" and ex.body == "góður texti"
    assert ex.page_offsets == []


def test_extract_article_keeps_embedded_text_when_reocr_yields_nothing():
    pdf = _pdf([_NOISE, "zzz qqq xxx"])
    ex = extract_article(pdf, source="default", footnotes=False, ocr=lambda b: None, ocr_bin_threshold=0.5)
    assert ex.ocr_source == "embedded" and "fjkl" in ex.body and ex.page_offsets


def test_extract_article_does_not_reocr_good_text_or_without_a_threshold():
    pdf = _pdf(["Dómstóllinn kvað upp úrskurð í málinu og vísaði kröfunni frá dómi."])
    calls = []

    def ocr(b):
        calls.append(1)
        return "annað"

    assert extract_article(pdf, source="default", footnotes=False, ocr=ocr, ocr_bin_threshold=0.5).ocr_source == "embedded"
    noisy = _pdf([_NOISE])
    assert extract_article(noisy, source="default", footnotes=False, ocr=ocr).ocr_source == "embedded"
    assert calls == []


def test_printed_start_gives_a_short_article_its_page_numbers():
    # Two pages cannot fit a page map (3 agreeing pages needed), but the importer
    # knows where the article starts in the issue (ruling R17).
    pdf = _pdf([f"Fyrri síða greinar.{_FILLER}", f"Seinni síða greinar.{_FILLER}"])
    assert [p["printed"] for p in extract_article(pdf, source="default", footnotes=False).page_offsets] == [None, None]
    ex = extract_article(pdf, source="default", footnotes=False, printed_start=7)
    assert [p["printed"] for p in ex.page_offsets] == [7, 8]
    assert [p["pdf_page"] for p in ex.page_offsets] == [0, 1]


def test_printed_start_skips_pages_that_contributed_no_text():
    pdf = _pdf([f"Fyrsta.{_FILLER}", "", f"Þriðja.{_FILLER}"])
    ex = extract_article(pdf, source="default", footnotes=False, printed_start=20)
    assert [(p["pdf_page"], p["printed"]) for p in ex.page_offsets] == [(0, 20), (2, 22)]


def test_printed_start_overrides_the_article_local_page_map():
    pdf = _pdf([f"7\nFyrsta síða greinar.{_FILLER}", "8\nÖnnur síða greinar.", "9\nÞriðja síða."])
    ex = extract_article(pdf, source="timarit_logfraedinga", footnotes=False, printed_start=100)
    assert [p["printed"] for p in ex.page_offsets] == [100, 101, 102]


def test_extract_article_keeps_suspended_hyphen_across_a_page_break_end_to_end():
    pdf = _pdf(["Um skyldur ríkis-", f"og sveitarfélaga.{_FILLER}"])
    ex = extract_article(pdf, source="default", footnotes=False)
    assert "ríkis- og sveitarfélaga." in ex.body and "ríkisog" not in ex.body
    assert ex.body[ex.page_offsets[1]["char"]:].startswith("og sveitarfélaga.")


@pytest.mark.parametrize("ocr", [None, lambda b: None, lambda b: "  "])
def test_no_text_layer_and_no_ocr_result_is_labelled_none(ocr):
    ex = extract_article(_pdf(["", "", ""]), source="default", footnotes=False, ocr=ocr)
    assert ex.ocr_source == "none" and ex.body == "" and ex.page_offsets == [] and ex.bin_ratio == 0.0


_WRAPPED = "Dómur EFTA-\ndómstólsins og breyting-\nar á lögum um ríkis-\nog sveitarfélaga."


@pytest.mark.parametrize("footnotes", [False, True])
def test_extract_article_resolves_wrapped_hyphens_in_both_modes(footnotes):
    # Every journal source has footnotes on; the rules must hold there too.
    ex = extract_article(_pdf([_WRAPPED]), source="default", footnotes=footnotes)
    assert "EFTA-dómstólsins" in ex.body
    assert "breytingar á lögum" in ex.body
    assert "ríkis- og sveitarfélaga." in ex.body
    assert "EFTA- " not in ex.body and "breyting- " not in ex.body


def test_extract_article_footnote_mode_keeps_a_capitalised_continuation_apart():
    ex = extract_article(_pdf([f"Um Reykjavíkur-\nBorg og nágrenni.{_FILLER}"]), source="default", footnotes=True)
    assert "Reykjavíkur- Borg" in ex.body


# --- Task 22f fix round 1: printed numbers counted from printed_start follow the print -------------------------------

import json
from pathlib import Path

from engine.timarit.pagemap import numbers_from_start

_VOL04 = json.loads((Path(__file__).parent / "fixtures" / "timarit" / "ss_2008_vol04_edges.json").read_text(encoding="utf-8"))
# The edge lines (first and last three) of every page of three real Stjórnmál og stjórnsýsla 2008 (Vol04) article files:
# all that read_page_numbers and build_page_map look at.


def test_a_printed_number_skipped_after_the_first_page_is_followed():
    """S&S 2008-4-1-5: page 0 prints 5, then 7, 8, … 31 (6 is not printed). Counting from 5 put every later anchor one
    below the print. Page 1's first line is a footnote mark "1"; the article-local map (offset +6) gives 7."""
    got, note = numbers_from_start(_VOL04["5-32_The_position_of_the_political_parties_be.pdf"], "stjornmal_stjornsysla", 5)
    assert got == [5] + list(range(7, 32))
    assert note == "prentað blaðsíðutal sleppir bls. 6 (talið frá bls. 5)"


def test_a_skip_is_followed_from_the_numbers_read_when_there_is_no_article_map():
    """S&S 2008-4-2-133: 133, 135, 136, … 157. The number stands above the running footer "Stjórnmál og stjórnsýsla
    veftímarit (fræðigreinar)"; no map was fitted before, so the anchors were 133, 134, 135, …"""
    got, note = numbers_from_start(_VOL04["133-158_Icelandic_Security_Identity.pdf"], "stjornmal_stjornsysla", 133)
    assert got == [133] + list(range(135, 158))
    assert note == "prentað blaðsíðutal sleppir bls. 134 (talið frá bls. 133)"


def test_an_article_numbered_without_a_gap_keeps_its_count():
    """S&S 2008-4-2-159 (same volume): a blank page 2 and footnote numbers on some pages; print runs 159–180."""
    got, note = numbers_from_start(_VOL04["159-180_Statutes_of_Limitation_for_Sexual_Offens.pdf"], "stjornmal_stjornsysla", 159)
    assert got == list(range(159, 181)) and note is None


@pytest.mark.parametrize("pages, expected", [
    (["5", "6", "7", "8"], [5, 6, 7, 8]),
    (["5", "", "", ""], [5, 6, 7, 8]),                      # nothing read: counted
    (["5", "8", "", ""], [5, 6, 7, 8]),                     # a jump of 3 not confirmed by the next page: no page number
    (["5", "8", "9", "10"], [5, 8, 9, 10]),                 # two values not printed, confirmed by the next page (Úlfljótur 2002/1)
    (["5", "9", "10", "11"], [5, 6, 7, 8]),                 # a jump of 4 is never a page number
    (["5", "7", "", ""], [5, 6, 7, 8]),                     # +2 not confirmed by the next page or a map: counted
    (["5", "7", "8", "9"], [5, 7, 8, 9]),                   # +2 confirmed by the next page
    (["5", "4", "", ""], [5, 6, 7, 8]),                     # backwards: counted
])
def test_numbers_read_must_step_by_one_or_a_confirmed_two(pages, expected):
    assert numbers_from_start(pages, "default", 5)[0] == expected


def test_a_skipped_print_number_reaches_the_page_offsets_and_the_note():
    pdf = _pdf([f"Fyrsta síða greinar.{_FILLER}\n5", f"Önnur síða.{_FILLER}\n7", f"Þriðja síða.{_FILLER}\n8",
                f"Fjórða síða.{_FILLER}\n9"])
    ex = extract_article(pdf, source="default", footnotes=False, printed_start=5)
    assert [p["printed"] for p in ex.page_offsets] == [5, 7, 8, 9]
    assert ex.page_note == "prentað blaðsíðutal sleppir bls. 6 (talið frá bls. 5)"
    assert extract_article(pdf, source="default", footnotes=False).page_note is None


def test_extract_article_drops_nul_characters_and_keeps_page_offsets(monkeypatch):
    # A damaged text layer can carry U+0000, which Postgres rejects; the offsets of later pages must still match.
    import engine.timarit.extract as ex
    real = ex.parse_pdf_pages

    def with_nul(content, *, footnotes=False, page_filter=None, **kw):
        return real(content, footnotes=footnotes, **kw,
                    page_filter=lambda pages: page_filter([p.replace("Fyrsta", "Fyr\x00sta") for p in pages]))

    monkeypatch.setattr(ex, "parse_pdf_pages", with_nul)
    pdf = _pdf([f"Fyrsta síða fjallar um samninga.{_FILLER}", f"Önnur síða heldur áfram.{_FILLER}"])
    out = extract_article(pdf, source="timarit_logfraedinga", footnotes=False)
    assert "\x00" not in out.body
    assert "Fyrsta síða" in out.body
    assert out.page_offsets[1]["char"] == out.body.index("Önnur")


def test_start_at_drops_the_text_before_the_article_on_its_first_page_and_keeps_page_offsets():
    # Úlfljótur 1995/1996: an article starts in the middle of a page; the top of the page is the end of the previous one.
    pdf = _pdf([f"Lok fyrri greinar fjallar um samninga.\nSEINNI GREIN\nUpphaf seinni greinar.{_FILLER}",
                f"Önnur síða heldur áfram.{_FILLER}"])
    plain = extract_article(pdf, source="ulfljotur", footnotes=False)
    cut = extract_article(pdf, source="ulfljotur", footnotes=False, start_at="Seinni grein")
    assert "Lok fyrri greinar" in plain.body and "Lok fyrri greinar" not in cut.body
    assert cut.body.startswith("SEINNI GREIN") and "Upphaf seinni greinar" in cut.body
    assert cut.page_offsets[0]["char"] == 0
    assert cut.page_offsets[1]["char"] == cut.body.index("Önnur síða")


def test_start_at_that_is_not_on_the_first_page_is_an_error():
    pdf = _pdf([f"Fyrsta síða.{_FILLER}", f"SEINNI GREIN byrjar hér.{_FILLER}"])
    with pytest.raises(ValueError, match="start_at"):
        extract_article(pdf, source="ulfljotur", footnotes=False, start_at="SEINNI GREIN")


def _two_column_pdf(header="Rökstólar", footer="74 Úlfljótur"):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((250, 40), header, fontsize=9)
    for x, side in ((72, "Vinstri"), (330, "Hægri")):          # typeset column by column: the PDF draws one, then the other
        for n in range(1, 25):
            page.insert_text((x, 80 + n * 14), f"{side} línan {n} heldur áfram", fontsize=9)
    page.insert_text((260, 800), footer, fontsize=9)
    return doc.tobytes()


def test_split_columns_reads_the_left_column_before_the_right_and_keeps_header_and_footer():
    pdf = _two_column_pdf()
    mixed = extract_article(pdf, source="ulfljotur", footnotes=False).body
    assert "Vinstri línan 1 heldur áfram Hægri línan 1" in mixed.replace("\n", " ")        # the columns run into each other
    cols = extract_article(pdf, source="ulfljotur", footnotes=False, split_columns=True).body
    flat = " ".join(cols.split())
    assert flat.index("Vinstri línan 24") < flat.index("Hægri línan 1 ")
    assert "Vinstri línan 1 heldur áfram Vinstri línan 2" in flat
    assert flat.startswith("Rökstólar") and flat.endswith("74 Úlfljótur")


def test_split_columns_leaves_a_one_column_page_alone():
    pdf = _pdf([" ".join(f"Línan {n} er í einum dálki og nær yfir miðju síðunnar eins og venjulegur texti gerir." for n in range(1, 4))])
    a = extract_article(pdf, source="ulfljotur", footnotes=False).body
    b = extract_article(pdf, source="ulfljotur", footnotes=False, split_columns=True).body
    assert a == b


def test_start_at_matches_a_heading_set_with_a_spaced_drop_cap():
    pdf = _pdf([f"Lok fyrri greinar.\nT ilurð reglna um slysatryggingu\nUpphaf greinarinnar.{_FILLER}"])
    cut = extract_article(pdf, source="ulfljotur", footnotes=False, start_at="Tilurð reglna um slysatryggingu")
    assert cut.body.startswith("T ilurð reglna") and "Lok fyrri greinar" not in cut.body
