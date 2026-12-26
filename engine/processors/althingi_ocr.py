"""Text of the scanned pages in Alþingi's documents, read with Tesseract.

Opinions of committee minorities often carry comments and letters as pictures of pages. The
text is kept apart from the printed text, at the end of the document under a heading that
says a machine read it.
"""
import os
import re
import subprocess
from collections import defaultdict
from dataclasses import dataclass

import fitz

from engine.processors.althingi_parser import _join

# Measured on 291 pages: 87% of the lines score 80 or more. Below 60 are stamps, handwriting,
# charts and pages that lie on their side.
MIN_LINE = 60
MIN_PAGE = 60
MIN_LETTERS = 40
MIN_BOTH = 4                           # common words of each language on a page printed in both

_ICELANDIC_RX = re.compile(r"\b(?:og|að|um|er|við|sem|til|ekki)\b")
_ENGLISH_RX = re.compile(r"\b(?:the|of|and|to|in|for)\b")


@dataclass
class Line:
    paragraph: tuple[int, int]
    conf: int                          # mean of the words, by length
    text: str


def scanned_pages(doc: fitz.Document) -> list[int]:
    """The numbers, from 1, of the pages that are a picture with next to no text of their own."""
    out = []
    for i, page in enumerate(doc, 1):
        if len(page.get_text().strip()) > 150:
            continue
        cover = max((abs(fitz.Rect(im["bbox"]) & page.rect) for im in page.get_image_info()), default=0)
        if cover > 0.4 * abs(page.rect):
            out.append(i)
    return out


def lines_from_tsv(tsv: str) -> list[Line]:
    words = defaultdict(list)
    for row in tsv.splitlines()[1:]:
        c = row.split("\t")
        if len(c) == 12 and c[0] == "5" and c[11].strip():
            words[int(c[2]), int(c[3]), int(c[4])].append((float(c[10]), c[11]))
    return [Line(k[:2], round(sum(p * len(w) for p, w in v) / sum(len(w) for _, w in v)), " ".join(w for _, w in v))
            for k, v in words.items()]


def _confidence(lines: list[Line]) -> float:
    return sum(ln.conf * len(ln.text) for ln in lines) / max(1, sum(len(ln.text) for ln in lines))


def _tesseract(page: fitz.Page, lang: str, turn: int) -> list[Line]:
    png = page.get_pixmap(matrix=fitz.Matrix(300 / 72, 300 / 72).prerotate(turn), colorspace=fitz.csGRAY).tobytes("png")
    run = subprocess.run(["tesseract", "-", "-", "-l", lang, "--psm", "3", "tsv"], input=png, capture_output=True,
                         check=True, timeout=120, env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    return lines_from_tsv(run.stdout.decode("utf-8", "replace"))


def read_page(page: fitz.Page) -> list[Line]:
    """The page's lines, read upright and in the language or languages it is printed in."""
    turn, best = 0, _tesseract(page, "isl", 0)
    if _confidence(best) < MIN_PAGE:
        for t in (90, 180, 270):
            lines = _tesseract(page, "isl", t)
            if _confidence(lines) > _confidence(best):
                turn, best = t, lines
    text = " ".join(ln.text for ln in best)
    english, icelandic = len(_ENGLISH_RX.findall(text)), len(_ICELANDIC_RX.findall(text))
    # Treaties stand in two columns, Icelandic beside English: read as English alone, the
    # Icelandic lost every ð, þ and æ (measured on 228 pages; both together lost 1%).
    if min(english, icelandic) >= MIN_BOTH:
        best = _tesseract(page, "isl+eng", turn)
    elif english > icelandic:
        best = _tesseract(page, "eng", turn)
    return best


def page_text(lines: list[Line]) -> str:
    """Paragraphs of the lines that were read with some certainty; '' when little is left."""
    paragraphs = defaultdict(list)
    for ln in lines:
        if ln.conf >= MIN_LINE:
            paragraphs[ln.paragraph].append(ln.text)
    text = "\n\n".join(_join(p) for p in paragraphs.values())
    return text if len(re.findall(r"[^\W\d_]", text)) >= MIN_LETTERS else ""


def ocr_section(pages: dict[str, str]) -> str:
    """What is added to the document's text: page number → text."""
    if not pages:
        return ""
    return "\n\n## Skannaðar síður, ljóslesnar í tölvu" + "".join(f"\n\n### Bls. {n}\n\n{t}" for n, t in pages.items())
