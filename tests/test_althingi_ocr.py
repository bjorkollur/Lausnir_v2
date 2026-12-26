"""OCR of scanned annexes: which pages, which reading, and how the text joins the document."""
import json

import fitz
import pytest

from engine.config.sources import get_config
from engine.processors import althingi_ocr as ocr
from engine.processors.althingi_ocr import Line, lines_from_tsv, ocr_section, page_text, read_page, scanned_pages
from engine.processors.althingi_parser import Parsed
from scripts import import_althingi as ia
from scripts.fetch_althingi import Skjal

HEAD = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"


def _tsv(*words):
    """(block, paragraph, line, confidence, word)"""
    return HEAD + "".join(f"5\t1\t{b}\t{p}\t{ln}\t1\t0\t0\t9\t9\t{c}\t{w}\n" for b, p, ln, c, w in words)


def test_only_pages_that_are_a_picture_without_text_count_as_scanned():
    pix = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 60, 80), False)
    pix.clear_with(200)
    doc = fitz.open()
    for picture, text in ((None, "Nefndarálit"), ("whole", ""), ("whole", "Texti " * 40), ("small", "")):
        page = doc.new_page(width=595, height=842)
        if picture:
            page.insert_image(page.rect if picture == "whole" else fitz.Rect(50, 50, 150, 190), pixmap=pix)
        page.insert_textbox(fitz.Rect(50, 300, 550, 800), text, fontsize=9)
    assert scanned_pages(doc) == [2]


def test_words_become_lines_with_their_mean_confidence_by_letter():
    got = lines_from_tsv(_tsv((1, 1, 1, 90, "Alþingi"), (1, 1, 1, 60, "nr."), (1, 1, 2, 95, "Erindi"), (2, 1, 1, -1, " ")))
    assert got == [Line((1, 1), 81, "Alþingi nr."), Line((1, 1), 95, "Erindi")]


def test_lines_join_into_paragraphs_and_unsure_ones_are_dropped():
    lines = [Line((1, 1), 95, "Aðildarríkin skulu veita flóttamönn-"), Line((1, 1), 93, "um sömu réttindi."),
             Line((2, 1), 22, "Tegel <2 Joon 1"), Line((3, 1), 91, "5. gr.")]
    assert page_text(lines) == "Aðildarríkin skulu veita flóttamönnum sömu réttindi.\n\n5. gr."


@pytest.mark.parametrize("good, expected", [(("isl", 0), [("isl", 0)]),
                                            (("isl", 180), [("isl", 0), ("isl", 90), ("isl", 180), ("isl", 270)])])
def test_a_page_that_reads_badly_is_turned(monkeypatch, good, expected):
    asked = []

    def run(page, lang, turn):
        asked.append((lang, turn))
        return [Line((1, 1), 92 if (lang, turn) == good else 20, "Umsögn um frumvarp til laga og greinargerð með því")]

    monkeypatch.setattr(ocr, "_tesseract", run)
    assert read_page(None)[0].conf == 92
    assert asked == expected


def test_an_english_page_is_read_again_as_english(monkeypatch):
    def run(page, lang, turn):
        return [Line((1, 1), 90, f"{lang}: the parties to the present Convention and of the Protocol")]

    monkeypatch.setattr(ocr, "_tesseract", run)
    assert read_page(None)[0].text.startswith("eng:")


def test_a_page_with_icelandic_beside_english_is_read_as_both(monkeypatch):
    """Treaties are printed in two columns. Read as English alone, the Icelandic loses ð, þ and æ."""
    text = "Aðildarríki skal eigi og er til sem um The State Party and the Council of the Organisation in its report to the"
    monkeypatch.setattr(ocr, "_tesseract", lambda page, lang, turn: [Line((1, 1), 95, f"{lang}: {text}")])
    assert read_page(None)[0].text.startswith("isl+eng:")


def test_section_names_the_pages_and_says_it_was_read_by_machine():
    assert ocr_section({"6": "Umsögn A.", "7": "Umsögn B."}) == (
        "\n\n## Skannaðar síður, ljóslesnar í tölvu\n\n### Bls. 6\n\nUmsögn A.\n\n### Bls. 7\n\nUmsögn B.")
    assert ocr_section({}) == ""


def test_import_adds_the_scanned_text_and_notices_when_it_arrives(monkeypatch, tmp_path):
    monkeypatch.setattr(ia, "ROOT", tmp_path)
    monkeypatch.setattr(ia, "OCR", tmp_path / "ocr")
    (tmp_path / "136-0570.pdf").write_bytes(b"%PDF")
    s = Skjal(136, 570, "2009-02-19", "nefndarálit", "https://www.althingi.is/altext/pdf/136/s/0570.pdf", 0)

    def build():
        sha = ia._sha(s, None, None)
        return ia.build_document(s, Parsed("Álitið sjálft.", 7, "Nefndarálit", None), None, None, None, sha, None,
                                 get_config("logskyringargogn"))

    before = build()
    (tmp_path / "ocr").mkdir()
    (tmp_path / "ocr/136-0570.json").write_text(json.dumps({"7": "Umsögn, sbr. breytingu á lögum nr. 36/2001."}))
    after = build()
    assert before.body_text == "Álitið sjálft." and "ocr_pages" not in before.raw_api_data
    assert after.body_text.startswith("Álitið sjálft.\n\n## Skannaðar síður") and after.raw_api_data["ocr_pages"] == [7]
    assert before.raw_api_data["sha"] != after.raw_api_data["sha"]
