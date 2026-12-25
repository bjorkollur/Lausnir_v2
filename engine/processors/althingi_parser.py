"""Text and metadata of Alþingi's parliamentary documents (þingskjöl): bills with their
explanatory notes, and committee opinions. See scripts/fetch_althingi.py for the files.

The PDFs are typeset the same way since 1999: justified text with an indented first line,
hanging lists, centred "3. gr." headings, bold and italic headings on lines of their own.
The layout is therefore read from line positions, so that the stored text has real
paragraphs, whole words (no line-end hyphens) and "##" headings the segmenter can cite
("Um 3. gr.").

Pure functions: no DB, no network.
"""
from __future__ import annotations

import re
import statistics
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from engine.processors.pdf_parser import resolve_hyphen_break

# ── Lines ──────────────────────────────────────────────────────────────────────

_BOLD, _ITALIC = 16, 2                # PyMuPDF span flags
_SAME_ROW = 3.0                       # pt; pieces of one printed line
_CELL_GAP = 14.0                      # pt; a wider gap inside a line separates table cells
_INDENT = (6.0, 24.0)                 # pt; first line of a paragraph, from the left margin
_CENTRE_TOLERANCE = 9.0


@dataclass
class Row:
    """One printed line."""
    cells: list[tuple[float, float, str]]     # (x0, x1, text), left to right
    top: float
    page: int
    size: float
    bold: bool
    italic: bool
    left: float = 0.0                         # text margins of the page it is on
    right: float = 0.0
    note: bool = False                        # belongs to a footnote at the foot of the page
    part: int = 0                             # 0 full measure, 1 left column, 2 right column, 3 printed sideways

    @property
    def x0(self) -> float:
        return self.cells[0][0]

    @property
    def x1(self) -> float:
        return self.cells[-1][1]

    @property
    def text(self) -> str:
        return " ".join(c[2] for c in self.cells)

    @property
    def is_table(self) -> bool:
        return len(self.cells) > 1

    @property
    def centred(self) -> bool:
        mid = (self.left + self.right) / 2
        off = abs((self.x0 + self.x1) / 2 - mid)
        inset = min(self.x0 - self.left, self.right - self.x1)
        return off <= _CENTRE_TOLERANCE and inset > 12 or off <= 2.5 and inset > 6


_MARKER_RX = re.compile(r"^(?:\d{1,3}\.|\d{1,3}\)|[a-záðéíóúýþæö]\.|[a-z]\)|[ivx]{1,5}\.|[–•·▪—-])$")


_SPACED_RX = re.compile(r"(?:[^\W\d_] ){3,}[^\W\d_](?: ?[.:])?")
_RUN_TOGETHER = [(re.compile(a), b) for a, b in (
    (r"[Aa]thugasemdir\s?við", "Athugasemdir við "), (r"við\s*lagafrumvarp", "við lagafrumvarp"),
    (r"lagafrumvarpþetta", "lagafrumvarp þetta"), (r"við\s*einstakar", "við einstakar "),
    (r"einstakar\s*greinar", "einstakar greinar "), (r"greinar\s*frumvarpsins", "greinar frumvarpsins"))]


def _despace(raw: str) -> str:
    """One space between words, and letter-spaced headings ('G r e i n a r g e r ð .')
    closed up. Words inside such a heading are two or more spaces apart, or not marked."""
    t = raw.strip()
    if _SPACED_RX.search(t) and sum(len(w) == 1 for w in t.split()) >= 0.8 * len(t.split()):
        words = re.split(r"\s{2,}", t)
        t = " ".join(w.replace(" ", "") for w in words)
        for rx, fix in _RUN_TOGETHER:
            t = rx.sub(fix, t)
    t = re.sub(r"(?:\s?\.){4,}", " … ", t)          # dot leaders
    return " ".join(t.split())


@dataclass
class _Piece:
    x0: float
    x1: float
    base: float                 # baseline
    text: str
    size: float
    bold: bool
    italic: bool


_SUP = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
# WordPerfect set the bar of a fraction as an apostrophe in its maths font.
_FRACTION_FONTS = ("WP-Math",)


_CONTROL_RX = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")      # Postgres refuses NUL


# Glyph numbers of Microsoft's core fonts (Times New Roman, Arial). A PDF made without a
# character table gives these instead of letters: 'l' is 79 ('O') and a space is 3.
_GLYPHS = {n: chr(n + 29) for n in range(3, 98)} | {32: " "} | dict(zip(
    (16, 98, 99, 101, 103, 104, 105, 106, 108, 110, 111, 112, 113, 115, 116, 120, 121, 124, 126, 129, 130, 131,
     133, 134, 135, 137, 141, 144, 145, 147, 151, 160, 161, 169, 170, 171, 177, 178, 179, 180, 181, 182, 188, 195,
     196, 197, 200, 203, 207, 210, 231, 232, 233, 234, 235, 236, 238, 239, 240, 241, 242, 243, 244, 257),
    "-ÄÅÉÖÜáàäåçéèëíñóöúü†°£§•ß´ÆØ±µæø«»…–—“”‘’€‚„‰ÁÍÓÚÐðÝýÞþ×¹²³½¼¾·", strict=True))


def _glyph_fonts(pages: list[dict]) -> set[str]:
    """The fonts whose text came out as glyph numbers: every tenth or so 'letter' is 3."""
    chars, spaces = Counter(), Counter()
    for page in pages:
        for block in page["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    chars[span["font"]] += len(span["text"])
                    spaces[span["font"]] += span["text"].count("\x03")
    return {f for f, n in spaces.items() if n > 0.04 * chars[f]}


def _unreadable_fonts(page: dict, glyph_fonts: set[str]) -> set[str]:
    """The fonts of a page that come without a character table and are numbered in no known
    order. Their 'text' is noise, half of it control characters."""
    chars, control = Counter(), Counter()
    for block in page["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                chars[span["font"]] += len(span["text"].replace(" ", ""))
                control[span["font"]] += len(_CONTROL_RX.findall(span["text"]))
    return {f for f, n in control.items() if n > 0.1 * chars[f]} - glyph_fonts


def _sideways(page: dict) -> int:
    """1 or -1 when most of the page is printed sideways (wide tables), read from the left
    or from the right edge; 0 otherwise."""
    chars = Counter()
    for block in page["blocks"]:
        for line in block.get("lines", []):
            down = line["dir"][1]
            chars[0 if abs(down) < 0.9 else 1 if down < 0 else -1] += sum(len(s["text"].strip()) for s in line["spans"])
    way = max((1, -1), key=lambda w: chars[w])
    return way if chars[way] > 0.5 * sum(chars.values()) else 0


def _page_pieces(page: dict, glyph_fonts: set[str] = frozenset(), sideways: int = 0) -> list[_Piece]:
    """The page's upright text or, given `sideways`, the text printed that way with its
    positions turned upright."""
    out = []
    unreadable = _unreadable_fonts(page, glyph_fonts)
    for block in page["blocks"]:
        for line in block.get("lines", []):
            down = line["dir"][1]
            if abs(down) > 0.1 if not sideways else down * sideways > -0.9:
                continue                             # margin notes and chart labels are left out
            for span in line["spans"]:               # table cells can be spans of one line
                text = span["text"]
                if span["font"] in unreadable:
                    continue
                if span["font"] in glyph_fonts:
                    text = text.translate(_GLYPHS)
                text = _CONTROL_RX.sub("", text)
                if not text.strip():
                    continue
                if span["font"].startswith(_FRACTION_FONTS) and text.strip() in "'´’":
                    text = "⁄"
                flags, font = span["flags"], span["font"]
                (x0, y0, x1, y1), (ox, base) = span["bbox"], span["origin"]
                if sideways > 0:
                    x0, x1, base = page["height"] - y1, page["height"] - y0, ox
                elif sideways < 0:
                    x0, x1, base = y0, y1, page["width"] - ox
                out.append(_Piece(x0, x1, base, text, span["size"],
                                  bool(flags & _BOLD or "Bold" in font),
                                  bool(flags & _ITALIC or "Italic" in font)))
    return out


def _group_rows(pieces: list[_Piece]) -> list[list[_Piece]]:
    """Pieces that share a baseline. Small raised or lowered figures (footnote marks,
    exponents, fractions) join the full-size line they stand on."""
    if not pieces:
        return []
    page_size = Counter()
    for p in pieces:
        page_size[round(p.size, 1)] += len(p.text)
    normal = page_size.most_common(1)[0][0]

    def small(p: _Piece) -> bool:
        return p.size < 0.75 * normal and bool(re.fullmatch(r"\s*[\d⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3}\)?\s*", p.text))

    groups: list[list[_Piece]] = []
    for p in sorted((p for p in pieces if not small(p)), key=lambda p: (p.base, p.x0)):
        if groups and p.base - groups[-1][0].base <= _SAME_ROW:
            groups[-1].append(p)
        else:
            groups.append([p])
    for p in (p for p in pieces if small(p)):
        near = [g for g in groups if -0.25 * g[0].size <= g[0].base - p.base <= 0.65 * g[0].size
                and any(q.x0 - 4 <= p.x0 <= q.x1 + 12 for q in g)]
        if near:
            g = min(near, key=lambda g: abs(g[0].base - p.base - 2))
            if g[0].base - p.base > 1.0:             # raised
                p.text = p.text.translate(_SUP)
            g.append(p)
        else:
            groups.append([p])
    groups.sort(key=lambda g: g[0].base)
    return groups


def _tidy(text: str) -> str:
    """'²⁄3' (raised figure, bar, low figure) back to '2/3'."""
    back = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
    return re.sub(r"([⁰¹²³⁴⁵⁶⁷⁸⁹]+)\s?⁄\s?(\d+)", lambda m: f"{m.group(1).translate(back)}/{m.group(2)}", text)


def _gutter(groups: list[list[_Piece]], width: float) -> float | None:
    """The middle of the gap between two columns of running text (EU acts printed as annexes,
    current and amended law side by side), or None. Tables also have gaps, but figures, short
    words or uneven line ends beside them; the columns are justified."""
    lines = []
    for g in groups:
        parts: list[list] = []
        for p in sorted(g, key=lambda p: p.x0):
            if parts and p.x0 - parts[-1][1] < 7:
                parts[-1][1] = max(parts[-1][1], p.x1)
                parts[-1][2] += p.text
            else:
                parts.append([p.x0, p.x1, p.text])
        lines.append(parts)

    # Columns whose lines are not level with each other: count long pieces ending just left
    # of the gap and beginning just right of it.
    long = [p for ps in lines for p in ps if len(p[2]) >= 24 and sum(ch.isalpha() for ch in p[2]) > 0.65 * len(p[2])]
    level = {x: min(sum(x - 24 < p[1] <= x for p in long), sum(x <= p[0] < x + 24 for p in long))
             for x in range(int(0.42 * width), int(0.58 * width))}
    best = max(level.values(), default=0)

    def edge(x: float) -> float | None:
        """Just right of the left column's even line ends, or None when they are uneven.
        ('13)' may hang a little left of the right column.)"""
        ends = Counter(round(p[1]) for p in long if p[1] <= x + 1)
        k = max(ends, key=lambda k: ends[k] + ends[k + 1], default=None)
        return k + 4 if k and ends[k] + ends[k + 1] >= 0.4 * sum(ends.values()) else None

    if best >= 10 and (x := edge(min(x for x, n in level.items() if n == best))):
        return x

    gaps = Counter(x for ps in lines for a, b in zip(ps, ps[1:])
                   for x in range(int(a[1]) + 1, int(b[0]) + 1) if 0.4 * width < x < 0.6 * width)
    if not gaps or max(gaps.values()) < 6:
        return None
    x = statistics.median(k for k, n in gaps.items() if n == max(gaps.values()))
    pairs = []
    for ps in lines:
        left, right = [p for p in ps if p[1] <= x + 1], [p for p in ps if p[0] >= x - 1]
        if left and right and len(left) + len(right) == len(ps):
            pairs.append((left, right))
    if len(pairs) < 6:
        return None
    lengths = []
    for side in zip(*pairs):
        text = "".join(p[2] for ps in side for p in ps)
        if (statistics.median(len(ps) for ps in side) > 1
                or sum(ch.isalpha() for ch in text) < 0.65 * len(re.sub(r"\s", "", text))):
            return None
        lengths.append(statistics.median(sum(len(p[2]) for p in ps) for ps in side))
    return edge(x) if min(lengths) >= 24 and max(lengths) <= 1.8 * min(lengths) else None


def _gutters(pages: list[list[list[_Piece]]], widths: list[float]) -> list[float | None]:
    """Per page. A page where the columns are only a few lines long takes the gap of the page
    before or after it, if its lines keep to it."""
    found = [_gutter(g, w) for g, w in zip(pages, widths)]
    out = list(found)
    for i, groups in enumerate(pages):
        for x in (found[j] for j in (i - 1, i + 1) if 0 <= j < len(found) and found[j]):
            if out[i] is None:
                rows = [(min(p.x0 for p in side), max(p.x1 for p in side)) for g in groups
                        for side in ([p for p in g if p.x0 < x], [p for p in g if p.x0 >= x]) if side]
                if (sum(x - 6 <= b <= x for _, b in rows) >= 2
                        and sum(x <= a < x + 32 and b > x + 100 for a, b in rows) >= 2):
                    out[i] = x
    return out


def _page_rows(page: dict, number: int, glyph_fonts: set[str], groups: list[list[_Piece]], x: float | None) -> list[Row]:
    """`page`: what PyMuPDF's get_text("dict") returns, `groups` its lines, `x` the gap between
    its columns. The rows come in reading order: down the left column before the right one,
    between lines that go across both."""
    if x is None:
        rows = _rows(groups, number)
    else:
        rows, left, right = [], [], []

        def columns() -> None:
            rows.extend(_rows(_group_rows(left), number, 1) + _rows(_group_rows(right), number, 2))
            left.clear(), right.clear()

        for g in groups:
            if any(p.x0 < x - 2 and p.x1 > x + 2 for p in g):
                columns()
                rows.extend(_rows([g], number))
            else:
                left.extend(p for p in g if p.x0 < x)
                right.extend(p for p in g if p.x0 >= x)
        columns()
    if way := _sideways(page):
        rows += _rows(_group_rows(_page_pieces(page, glyph_fonts, way)), number, 3)
    return rows


def _rows(groups: list[list[_Piece]], number: int, part: int = 0) -> list[Row]:
    rows = []
    for g in groups:
        g.sort(key=lambda p: p.x0)
        cells: list[list] = []
        for p in g:
            if cells:
                gap = p.x0 - cells[-1][1]
                if gap < _CELL_GAP or _MARKER_RX.match(cells[-1][2].strip()):
                    cells[-1][2] += ("" if gap < 1.0 or cells[-1][2].endswith(" ") else " ") + p.text
                    cells[-1][1] = max(cells[-1][1], p.x1)
                    continue
            cells.append([p.x0, p.x1, p.text])
        clean = [(a, b, _tidy(_despace(t))) for a, b, t in cells]
        sizes, bold, italic = Counter(), 0, 0
        for p in g:
            n = len(p.text.strip())
            sizes[round(p.size, 1)] += n
            bold += n * p.bold
            italic += n * p.italic
        total = sum(sizes.values())
        rows.append(Row(clean, g[0].base, number, sizes.most_common(1)[0][0],
                        bold >= 0.9 * total, italic >= 0.9 * total, part=part))
    return rows


def _join_roles(rows: list[Row]) -> list[Row]:
    """Signatures side by side: 'form., frsm.' printed under a name goes with that name."""
    out: list[Row] = []
    for r in rows:
        above = out[-1] if out else None
        if above and above.is_table and above.page == r.page and 0 < r.top - above.top < 1.7 * r.size:
            under = [min(range(len(above.cells)), key=lambda i: abs(sum(above.cells[i][:2]) - x0 - x1))
                     for x0, x1, _ in r.cells]
            if all(t[0].islower() and above.cells[i][2].endswith(",")
                   and abs(sum(above.cells[i][:2]) - x0 - x1) < 50 for i, (x0, x1, t) in zip(under, r.cells)):
                for i, (_, _, t) in zip(under, r.cells):
                    a, b, name = above.cells[i]
                    above.cells[i] = (a, b, f"{name} {t}")
                continue
        out.append(r)
    return out


def _set_margins(pages: list[list[Row]]) -> None:
    """The text margins, from the lines that fill the measure; per page, since some
    issues mirror left and right pages. A page with no running text uses the document's."""
    def margins(rows: list[Row]) -> tuple[float, float] | None:
        full = [r for r in rows if not r.is_table and len(r.text) > 60]
        if len(full) < 5:
            return None
        left = Counter(round(r.x0) for r in full).most_common(1)[0][0]
        right = Counter(round(r.x1) for r in full).most_common(1)[0][0]
        return float(left), float(right)

    def own_margins(rows: list[Row]) -> tuple[float, float]:
        """Of a column: the outermost positions that several lines share."""
        few = max(2, 0.05 * len(rows))
        x0, x1 = Counter(round(r.x0) for r in rows), Counter(round(r.x1) for r in rows)
        return (float(min((x for x in x0 if x0[x] + x0[x + 1] >= few), default=min(x0))),
                float(max((x for x in x1 if x1[x] + x1[x - 1] >= few), default=max(x1))))

    everything = pages
    pages = [[r for r in p if not r.part] for p in everything]
    for p in everything:
        for part in {r.part for r in p if r.part}:
            rows = [r for r in p if r.part == part]
            left, right = own_margins(rows)
            for r in rows:
                r.left, r.right = left, right
    whole = margins([r for p in pages for r in p])
    if whole is None:
        rows = [r for p in pages for r in p]
        whole = (min((r.x0 for r in rows), default=0.0), max((r.x1 for r in rows), default=0.0))
    for p in pages:
        left, right = margins(p) or whole
        # A page that is mostly a list has its commonest line start at the list's indent,
        # so the document's margin holds wherever a page's lines reach it.
        if (sum(abs(r.x0 - whole[0]) < 1.5 for r in p) >= 2 or abs(right - whole[1]) < 1.5
                or abs(left - whole[0]) > 30 or abs(right - whole[1]) > 30):
            left, right = whole
        for r in p:
            r.left, r.right = left, right


# ── Structure ──────────────────────────────────────────────────────────────────

_GR = r"(?:\d{1,3}|[IVX]+)\.\s?gr\.(?:\s?[a-z]\.?(?=\s|$))?"
_ARTICLE_RX = re.compile(rf"^{_GR}(?:\s*\([^)]*\))?\.?$")
_CHAPTER_RX = re.compile(r"^(?:[IVXL]+\.?|[A-ZÁÐÉÍÓÚÝÞÆÖ]\.?|\d+\.)\s*(?:KAFLI|kafli|HLUTI|hluti|ÞÁTTUR|þáttur)\b.{0,80}$")
_ABOUT_RX = re.compile(r"^Um\s+(?:\d|[IVXL]+\.|[a-z][-–]|ákvæði til bráðabirgða|fylgiskj|viðauk|einstak)[^.]*(?:\.[^.]*){0,4}$")
_NAMED_RX = re.compile(
    r"^(?:Greinargerð|Athugasemdir? við|Almennar athugasemdir|Ákvæði til bráðabirgða|"
    r"Fylgiskjal|Viðauki|VIÐAUKI|FYLGISKJAL|Inngangur|Prentað upp)\b.{0,140}$")
# '3. mgr. 5. gr. laganna orðast svo' and '1. janúar 2027 …' open a sentence, not a list item
_NOT_ITEM = (r"(?!\d{1,3}\.\s(?:(?:og|eða|til)\s\d|(?:efnis)?mgr\b|gr\b|málsl|tölul|kafl|umr|þm\b|janúar|febrúar|mars|"
             r"apríl|maí|júní|júlí|ágúst|september|október|nóvember|desember))(?![a-z]\.\s(?:og|eða)\s\d)")
_LIST_RX = re.compile(rf"^{_NOT_ITEM}" r"(?:\d{1,3}\.|\d{1,3}\)|[a-záðéíóúýþæö]\.|[a-z]\)|[ivx]{1,5}\.|[–•·▪—])\s+\S")
_MASTHEAD_RX = re.compile(r"^(?:Þingskjal|Þskj\.)\s*\d+")
# '296  Þingskjal 1  Málefnasvið 06' at the head of every page of the budget
_RUNNING_HEAD_RX = re.compile(r"^(?:(?:\d{1,4}|Málefnasvið \d+) )*Þingskjal \d+(?: (?:\d{1,4}|Málefnasvið \d+))*$")
_SMALL_WORDS_END = re.compile(r"[,;–-]$|\b(?:og|eða|um|í|á|að|til|við|frá|með|fyrir|sem|af|nr\.)$")


_LOWER_RX = re.compile(r"^[a-záðéíóúýþæö]")
_NOTE_RX = re.compile(r"^(?:\([⁰¹²³⁴⁵⁶⁷⁸⁹*]{1,3}\)|(?:[\d⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3}|\*{1,3})(?=\s|$|[A-ZÁÐÉÍÓÚÝÞÆÖ]))\s*")


# 'nr.' / '20 frá 26. mars', '1. mgr.' / '10. gr. laganna': the sentence goes on
_OPEN_END_RX = re.compile(r"\b(?:nr|skv|sbr|bls|dags|þ\.e|m\.a|a\.m\.k|þ\.m\.t)\.$")
_REF_END_RX = re.compile(r"(?:\b(?:mgr|málsl|tölul|gr|stafl)\.|[,–]|\b(?:og|eða|í|við|á|að|með|til|frá|af|um))$")
_REF_RX = re.compile(r"^\d{1,3}\.(?:\s?[–-]\s?\d{1,3}\.)?\s(?:(?:og|eða|til)\s\d{1,3}\.\s)?(?:(?:efnis)?mgr|gr|málsl|tölul)\b")


def _runs_on(prev: Row, r: Row, body_size: float) -> bool:
    """Whether `r` is certain to continue the sentence `prev` broke off: it opens with a
    small letter and `prev` ends inside a word, or fills the measure without a full stop.
    Holds whatever the indent and the typeface say."""
    if r.is_table or r.page > prev.page + 1:
        return False
    if r.page == prev.page and r.top - prev.top > 1.75 * max(r.size, body_size):
        return False
    if (prev.x1 >= prev.right - 15 and r.x0 - r.left < prev.x0 - prev.left + 3 and not prev.is_table
            and (_OPEN_END_RX.search(prev.text) and re.match(r"[\dA-ZÁÐÉÍÓÚÝÞÆÖ(]", r.text)
                 or _REF_END_RX.search(prev.text) and _REF_RX.match(r.text))):
        return True
    if not _LOWER_RX.match(r.text) or _LIST_RX.match(r.text):
        return False
    return bool(re.search(r"[a-záðéíóúýþæö]-$", prev.text)
                or prev.x1 >= prev.right - 15 and not re.search(r"[.:;!?]$", prev.text)
                # 'skv. 1. og 2.' / 'mgr. 7. gr.': a full stop that ends no sentence
                or prev.x1 >= prev.right - 5 and prev.text.endswith("."))


def _mark_notes(rows: list[Row], body_size: float) -> None:
    """Footnotes: the small type that ends a page, from a line opening with a note mark."""
    k = len(rows)
    while k and rows[k - 1].size <= body_size - 1 and not rows[k - 1].is_table:
        k -= 1
    while k < len(rows) and not _NOTE_RX.match(rows[k].text):
        k += 1
    if k and not rows[k - 1].is_table:                # under a table they are its own notes
        for r in rows[k:]:
            r.note = True


def _starts_section(t: str) -> bool:
    return bool(_ARTICLE_RX.match(t) or _CHAPTER_RX.match(t) or _ABOUT_RX.match(t) or _NAMED_RX.match(t))


def _is_heading(r: Row, prev: Row | None, body_size: float) -> bool:
    if r.is_table or len(r.text) > 200 or not re.search(r"[A-Za-zÁÐÉÍÓÚÝÞÆÖáðéíóúýþæö]", r.text):
        return False
    if _MASTHEAD_RX.match(r.text) or re.match(r"\d+\. löggjafarþing", r.text):
        return False
    if r.centred:
        return r.bold or r.italic or r.size > body_size + 1.5 or _starts_section(r.text)
    if r.bold:
        return True
    if _LIST_RX.match(r.text) and r.x0 > r.left + 1.5:
        return False
    # An italic line is a sub-heading only when it stands alone, not when it is the
    # start or the middle of an italic sentence.
    ended = prev is None or prev.x1 < prev.right - 15 or prev.text.endswith((".", ":"))
    return r.italic and ended and r.x1 < r.right - 15 and r.x0 <= r.left + _INDENT[1]


def _join(parts: list[str]) -> str:
    out = parts[0]
    for nxt in parts[1:]:
        fix = resolve_hyphen_break(out, nxt) if out.endswith("-") else None
        # 'EES-samn-' + 'ingsins': the acronym rule is about the part right before the break
        if fix == (True, "") and re.search(r"\w-[a-záðéíóúýþæö]{2,}-$", out):
            fix = (False, "")
        if fix is None:
            out += ("" if out.endswith("/") else " ") + nxt
        else:
            keep, sep = fix
            out = (out if keep else out[:-1]) + sep + nxt
    return out


def _table_block(rows: list[Row]) -> str:
    """A run of table lines as preformatted text: cells keep their printed column."""
    figures = sum(any(re.search(r"\d", c[2]) for c in r.cells) for r in rows)
    if len(rows) < 3 or figures < 0.25 * len(rows):
        # signatures, parallel headings: no columns worth keeping
        return "\n".join(r.text for r in rows)
    left = min(r.x0 for r in rows)
    width = max(max((c[1] - c[0]) / max(len(c[2]), 1) for c in r.cells) for r in rows)
    unit = min(max(width, 3.5), 5.5)
    out = []
    for r in rows:
        line = ""
        for x0, x1, text in r.cells:
            # numbers are set flush right, so place every cell but the first by its end
            col = round((x0 - left) / unit) if not line else round((x1 - left) / unit) - len(text)
            line = line.ljust(max(col, len(line) + 2 if line else 0)) + text
        out.append(line.rstrip())
    return "```\n" + "\n".join(out) + "\n```"


@dataclass
class Parsed:
    text: str
    pages: int
    title: str | None                 # 'Frumvarp til laga um …' as printed
    case_nr: int | None               # '438. mál' in the masthead
    scanned: bool = False
    stats: Counter = field(default_factory=Counter)


def parse_thingskjal(pdf: bytes) -> Parsed:
    import fitz
    doc = fitz.open(stream=pdf, filetype="pdf")
    pages = []
    dicts = [page.get_text("dict") for page in doc]
    glyph_fonts = _glyph_fonts(dicts)
    groups = [_group_rows(_page_pieces(page, glyph_fonts)) for page in dicts]
    gutters = _gutters(groups, [page["width"] for page in dicts])
    for i, page in enumerate(dicts):
        rows = _page_rows(page, i, glyph_fonts, groups[i], gutters[i])
        # the page number stands alone at the head (or the foot) of the page
        while i and rows and (rows[0].top < 75 and re.fullmatch(r"[–-]?\s*\d{1,4}\s*[–-]?", rows[0].text)
                              or rows[0].top < 110 and _RUNNING_HEAD_RX.match(rows[0].text)):
            rows = rows[1:]
        if i and rows and re.fullmatch(r"\d{1,4}", rows[-1].text) and rows[-1].top > page["height"] - 75:
            rows = rows[:-1]
        pages.append(_join_roles(rows))
    _set_margins(pages)
    rows = [r for p in pages for r in p]
    chars = sum(len(r.text) for r in rows)
    parsed = Parsed("", len(pages), None, None, scanned=chars < 60 * len(pages))
    if not rows:
        return parsed
    sizes = Counter()
    for r in rows:
        sizes[r.size] += len(r.text)
    body_size = sizes.most_common(1)[0][0]
    for p in pages:
        for part in {r.part for r in p}:
            col = [r for r in p if r.part == part]
            # an annex set in smaller type throughout is no footnote
            normal = sum(r.size > body_size - 1 for r in col) >= 0.1 * len(col)
            _mark_notes(col, body_size if normal else Counter(r.size for r in col).most_common(1)[0][0])
    parsed.text, parsed.title = _structure(rows, body_size, parsed.stats)
    head = " ".join(r.text for r in rows[:6])
    m = re.search(r"(?:Þingskjal|Þskj\.)\s*\d+\s*[—–-]+\s*(\d+)\.\s*mál", head)
    parsed.case_nr = int(m.group(1)) if m else None
    return parsed


def _structure(rows: list[Row], body_size: float, stats: Counter) -> tuple[str, str | None]:
    blocks: list[str] = []            # finished blocks; list items glue to the block before
    para: list[str] = []
    para_is_item = False
    heading: list[str] = []
    heading_rows: list[Row] = []
    table: list[Row] = []
    title: str | None = None
    glue_items = False                # the last block is text a list may continue
    notes: list[list[str]] = []       # footnotes waiting for the paragraph to end

    def end_para() -> None:
        nonlocal glue_items
        close_para()
        for n in notes:
            text = _join(n)
            mark = _NOTE_RX.match(text)
            blocks.append(mark.group(0).strip().translate(_SUP) + " " + text[mark.end():] if mark else text)
            glue_items = False
        notes.clear()

    def close_para() -> None:
        nonlocal para, glue_items, title
        if para:
            text = _join(para)
            # 'Frumvarp til laga' / 'um brottfall laga nr. 20/2006 …' set as two paragraphs
            if (title is not None and len(blocks) and blocks[-1] == f"## {title}" and len(blocks) <= 6
                    and re.match(r"(?:um|til|við|á|sbr\.)\s", text) and len(text) < 600):
                title = f"{title} {text}"
                blocks[-1] = f"## {title}"
                para = []
                return
            if para_is_item and glue_items and blocks:
                blocks[-1] += "\n" + text
            else:
                blocks.append(text)
            glue_items = True
            stats["paragraphs"] += 1
        para = []

    def end_heading() -> None:
        nonlocal heading, heading_rows, title, glue_items
        if heading:
            text = _join(heading)
            # the title's own second line, set apart from 'Frumvarp til laga'
            if title is not None and blocks and blocks[-1] == f"## {title}" and re.match(r"um\s", text):
                title = f"{title} {text}"
                blocks[-1] = f"## {title}"
                heading, heading_rows = [], []
                return
            if title is None and re.match(r"(?:Frumvarp|Sérstakt frumvarp|Nefndarálit|Framhaldsnefndarálit|Breytingartill|Álit|Lög|Fjárlög|Fjáraukalög|Stjórnarskipunarlög)\b", text):
                title = text
            level = "###" if all(r.italic and not r.centred for r in heading_rows) else "##"
            blocks.append(f"{level} {text}")
            glue_items = False
            stats["headings"] += 1
        heading, heading_rows = [], []

    def end_table() -> None:
        nonlocal table, glue_items
        if table:
            blocks.append(_table_block(table))
            glue_items = False
            stats["table rows"] += len(table)
        table = []

    prev: Row | None = None
    for r in rows:
        t = r.text
        if r.note:                    # the paragraph above may go on overleaf
            if _NOTE_RX.match(t) or not notes:
                notes.append([t])
            else:
                notes[-1].append(t)
            continue
        if para and prev is not None and _runs_on(prev, r, body_size):
            para.append(t)
            prev = r
            continue
        if table and prev is not None and not r.is_table and r.page == prev.page:
            # 'Verðjöfnun:   Hver rafveita jafnar verði …': the text beside a label runs on below
            a, b, text = table[-1].cells[-1]
            if (abs(r.x0 - a) < 2 and len(text) > 30 and prev.x1 >= prev.right - 15
                    and 0 < r.top - prev.top < 1.75 * r.size):
                table[-1].cells[-1] = (a, b, _join([text, t]))
                prev = r
                continue
        if r.is_table and not (_MASTHEAD_RX.match(t) or "löggjafarþing" in t[:40]):
            end_para(); end_heading()
            table.append(r)
            prev = r
            continue
        end_table()
        if _is_heading(r, prev, body_size):
            end_para()
            # A heading goes on with the next line ("1. gr." + "Gildissvið.") unless that
            # line opens a section of its own or stands clearly apart.
            if heading:
                above = heading_rows[-1]
                gap = r.top - above.top if (r.page, r.part) == (above.page, above.part) else 99
                same_kind = r.centred == heading_rows[-1].centred
                goes_on = gap <= 1.6 * r.size and bool(
                    _SMALL_WORDS_END.search(heading[-1])
                    or _LOWER_RX.match(t) and not _LIST_RX.match(t) and not re.search(r"[.:;!?]$", heading[-1]))
                if not goes_on and (
                        not same_kind or _starts_section(t) or gap > 3.2 * r.size or len(heading) >= 6
                                or (not r.centred and heading[-1].endswith((".", ":")))):
                    end_heading()
            heading.append(t)
            heading_rows.append(r)
            prev = r
            continue
        end_heading()
        indent = r.x0 - r.left
        new = (
            prev is None or not para
            or _LIST_RX.match(t) and (prev.x1 < prev.right - 12 or prev.text.endswith((".", ":", ";", ",", "og", "eða")))
            and (indent > 1.5 or para_is_item)
            or (_INDENT[0] <= indent <= _INDENT[1] and not para_is_item and not r.centred)
            or (para_is_item and indent < 1.5 and not (
                prev.x1 >= prev.right - 12 and not re.search(r"[.:;,!?]$", prev.text)))   # item not set hanging
            or (para_is_item and 11 < indent < 16 and prev.x1 < prev.right - 12)
            or (r.centred or prev.centred) and not (
                r.centred and prev.centred and _SMALL_WORDS_END.search(prev.text))
            or (r.page == prev.page and r.top - prev.top > 1.75 * max(r.size, body_size))
        )
        if new:
            end_para()
            para_is_item = bool(_LIST_RX.match(t))
        para.append(t)
        prev = r
    end_para(); end_heading(); end_table()
    return "\n\n".join(b for b in blocks if b.strip()).strip(), title


# ── Metadata (Alþingi's XML) ───────────────────────────────────────────────────

@dataclass
class Case:
    lthing: int
    nr: int
    title: str
    subtitle: str | None = None
    kind: str | None = None           # 'l' bill, 'a' resolution …
    status: str | None = None
    amends: list[str] = field(default_factory=list)       # ['50/1988', …]
    amends_damaged: bool = False                          # some numbers were unreadable
    subjects: list[str] = field(default_factory=list)
    documents: dict[int, dict] = field(default_factory=dict)

    @property
    def became_law(self) -> bool:
        return (self.status or "").startswith("Samþykkt sem lög")


def _t(el, path: str) -> str | None:
    v = el.findtext(path)
    return " ".join(v.split()) or None if v else None


def parse_case(xml: bytes) -> Case:
    root = ET.fromstring(xml.strip())
    mal = root.find("mál")
    teg = mal.find("málstegund")
    c = Case(int(mal.get("þingnúmer")), int(mal.get("málsnúmer")), _t(mal, "málsheiti") or "",
             _t(mal, "efnisgreining"), teg.get("málstegund") if teg is not None else None,
             _t(mal, "staðamáls"))
    for a in root.iter("lögTilBreytinga"):
        if a.get("númer") and a.get("ár"):
            if not (a.get("númer").isdigit() and a.get("ár").isdigit()):
                c.amends_damaged = True                  # '.00' of 1998: the first digit is lost
                continue
            n = f"{int(a.get('númer'))}/{a.get('ár')}"
            if n not in c.amends:
                c.amends.append(n)
    for s in root.iter("efnisflokkur"):
        name = _t(s, "heiti")
        if name and name not in c.subjects:
            c.subjects.append(name)
    for d in root.findall("þingskjöl/þingskjal"):
        c.documents[int(d.get("skjalsnúmer"))] = {
            "type": _t(d, "skjalategund"), "date": (_t(d, "útbýting") or "")[:10] or None}
    return c


def parse_skjal_case(xml: bytes) -> tuple[int, str] | None:
    """(case number, case title) from a document's own metadata file."""
    m = ET.fromstring(xml.strip()).find("málalisti/mál")
    return (int(m.get("málsnúmer")), _t(m, "málsheiti") or "") if m is not None else None


_ACT_NR_RX = re.compile(r"\bnr\.\s*(\d{1,3})(?:/|,?\s+(?:frá\s+)?\d{1,2}\.\s*[a-záéíóúýþæö]+\s+)((?:18|19|20)\d{2})\b")
_NOTES_RX = re.compile(r"(?:Greinargerð|Athugasemdir)\b", re.I)


def amended_acts(title: str | None, text: str) -> list[str]:
    """Numbers of the acts a bill amends or repeals, as its title and the chapter headings
    before the explanatory notes name them. For the cases where Alþingi lists none."""
    out: list[str] = []
    for line in [title or "", *(ln for ln in text.split("\n") if ln.startswith("#"))]:
        if _NOTES_RX.match(line.lstrip("# ")):
            break
        for m in _ACT_NR_RX.finditer(re.split(r",?\s*sbr\.", line)[0]):
            nr = f"{int(m.group(1))}/{m.group(2)}"
            if nr not in out:
                out.append(nr)
    return out


# ── Which act a bill became ────────────────────────────────────────────────────

def _norm_title(s: str, subtitle: bool = False) -> str:
    """'LÖG um breytingu á lögum nr. 38 15. maí 1990, um stjórn fiskveiða …' reduced to the
    words both the bill and the published act carry. The subtitle in parentheses is often
    changed on the way, so it is left out unless asked for."""
    s = re.sub(r"^(?:frumvarp til\s+)?(?:laga|lög)\b", "", s.lower().strip())
    s = re.sub(r"^frumvarp til\s+", "", s)
    s = re.sub(r"^(\w+)laga\b", r"\1lög", s)               # 'sóttvarnalaga' / 'SÓTTVARNALÖG'
    if not subtitle:
        s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r",?\s*með (?:síðari|áorðnum) breytingum", " ", s)
    return " ".join(re.findall(r"[a-záðéíóúýþæö0-9]+", s))


def match_act(title: str | None, adopted: date | None, acts: list[tuple[str, date, str]]) -> str | None:
    """The number of the act published under the bill's title within ten weeks of its
    adoption, or None when no title matches or the choice between several is not clear."""
    if not title or not adopted:
        return None
    near = [(nr, t) for nr, d, t in acts if -3 <= (d - adopted).days <= 70]
    want = _norm_title(title)
    exact = {nr: t for nr, t in near if _norm_title(t) == want}
    if len(exact) > 1:                      # two acts amending the same one: only the subtitle differs
        full = _norm_title(title, subtitle=True)
        exact = {nr: t for nr, t in exact.items() if _norm_title(t, subtitle=True) == full}
        return next(iter(exact)) if len(exact) == 1 else None
    if exact:
        return next(iter(exact))
    words = set(want.split())
    close = []
    for nr, t in near:
        w = set(_norm_title(t).split())
        if len(words) >= 6 and len(words & w) / len(words | w) >= 0.85:
            close.append(nr)
    return close[0] if len(close) == 1 else None
