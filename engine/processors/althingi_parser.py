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


def _page_pieces(page) -> list[_Piece]:
    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            if abs(line["dir"][1]) > 0.1:            # rotated text (margin notes, charts)
                continue
            for span in line["spans"]:               # table cells can be spans of one line
                text = span["text"]
                if not text.strip():
                    continue
                if span["font"].startswith(_FRACTION_FONTS) and text.strip() in "'´’":
                    text = "⁄"
                flags, font = span["flags"], span["font"]
                out.append(_Piece(span["bbox"][0], span["bbox"][2], span["origin"][1], text, span["size"],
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
        return p.size < 0.75 * normal and bool(re.fullmatch(r"\s*\d{1,3}\)?\s*", p.text))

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


def _page_rows(page, number: int) -> list[Row]:
    rows = []
    for g in _group_rows(_page_pieces(page)):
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
                        bold >= 0.9 * total, italic >= 0.9 * total))
    return rows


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
_LIST_RX = re.compile(r"^(?:\d{1,3}\.|\d{1,3}\)|[a-záðéíóúýþæö]\.|[a-z]\)|[ivx]{1,5}\.|[–•·▪—])\s+\S")
_MASTHEAD_RX = re.compile(r"^(?:Þingskjal|Þskj\.)\s*\d+")
_SMALL_WORDS_END = re.compile(r"[,;–-]$|\b(?:og|eða|um|í|á|að|til|við|frá|með|fyrir|sem|af|nr\.)$")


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
    for i, page in enumerate(doc):
        rows = _page_rows(page, i)
        # the page number stands alone at the head (or the foot) of the page
        if i and rows and re.fullmatch(r"[–-]?\s*\d{1,4}\s*[–-]?", rows[0].text) and rows[0].top < 75:
            rows = rows[1:]
        if i and rows and re.fullmatch(r"\d{1,4}", rows[-1].text) and rows[-1].top > page.rect.height - 75:
            rows = rows[:-1]
        pages.append(rows)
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

    def end_para() -> None:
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
            if title is None and re.match(r"(?:Frumvarp|Nefndarálit|Framhaldsnefndarálit|Breytingartill|Álit|Lög|Fjárlög|Fjáraukalög|Stjórnarskipunarlög)\b", text):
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
                gap = r.top - heading_rows[-1].top if r.page == heading_rows[-1].page else 99
                same_kind = r.centred == heading_rows[-1].centred
                goes_on = gap <= 1.6 * r.size and bool(_SMALL_WORDS_END.search(heading[-1]))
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
            or (para_is_item and indent < 1.5)
            or (para_is_item and abs(indent - 12.8) < 1.5 and prev.x1 < prev.right - 12)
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
