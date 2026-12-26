"""Rulings out of the printed volumes: Hæstaréttardómar 1920–1998 and Félagsdómur 1939–1999.

The volumes are scans with a text layer. A list from urlausnir.is says on which printed pages every ruling
begins and ends; this module does the rest, in four steps:

    to_lines        words with positions → lines
    number_pages    which printed number each scanned page carries (misread numbers follow their neighbours)
    cut_rulings     the lines of every ruling, also where two rulings share a page
    read_ruling     one ruling's lines → parties, keywords, body, lower court's text, page offsets

Pure functions: no files, no database. scripts/import_domasafn.py reads and writes.
A ruling that cannot be cut cleanly is returned with `problems`; nothing is dropped or guessed silently.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from itertools import permutations
from typing import Iterable, NamedTuple


class Line(NamedTuple):
    page: int       # printed page number
    x0: float
    y: float
    x1: float
    h: float
    text: str


@dataclass
class Page:
    file: str       # volume the page was read from
    index: int      # position in that file, from 0
    lines: list     # [x0, y, x1, h, text]
    rank: int = 3   # 3 the page says its number itself, 2 pages on both sides do, 1 only later ones, 0 only earlier ones


@dataclass
class Ruling:
    id: int
    row: dict
    lines: list[Line]
    problems: list[str]
    first: tuple[str, int] | None = None    # (volume, page index) of the first and last page
    last: tuple[str, int] | None = None


@dataclass
class Reading:
    body: str | None = None
    lower: str | None = None
    plaintiffs: list[dict] | None = None
    defendants: list[dict] | None = None
    keywords: list[str] | None = None
    summary: str | None = None
    page_offsets: list[dict] = field(default_factory=list)
    heading: str | None = None              # "Dómur Hæstaréttar." as printed


# ── lines ────────────────────────────────────────────────────────────────────

def chain(words: Iterable[tuple]) -> list[list[tuple]]:
    """(x0, y0, x1, y1, text) words → the words of each line, left to right.

    Words are chained from left to right, so a slightly turned page still gives whole lines."""
    lines: list[list[tuple]] = []
    for w in sorted(words, key=lambda w: w[0]):
        mid, h, best = (w[1] + w[3]) / 2, max(4, w[3] - w[1]), None
        for line in lines:
            q = line[-1]
            gap = abs((q[1] + q[3]) / 2 - mid)
            if gap < 0.45 * max(6, min(h, q[3] - q[1])) and w[0] > q[0] and w[0] > q[2] - 4 \
                    and (best is None or gap < best[0]):
                best = (gap, line)
        if best:
            best[1].append(w)
        else:
            lines.append([w])
    return lines


def to_lines(words: Iterable[tuple]) -> list[list]:
    """(x0, y0, x1, y1, text) words → [x0, y, x1, height, text] lines, top to bottom."""
    out = [[round(ws[0][0], 1), round(sum((w[1] + w[3]) / 2 for w in ws) / len(ws), 1),
            round(max(w[2] for w in ws), 1), round(sorted(w[3] - w[1] for w in ws)[len(ws) // 2], 1),
            " ".join(w[4] for w in ws)] for ws in chain(words)]
    return sorted(out, key=lambda line: line[1])


# ── printed page numbers ─────────────────────────────────────────────────────

# Letters the scanner writes for digits.
_DIGITS = str.maketrans("OoIl|SBZ", "00111582")
_ONLY_NUMBER = re.compile(r"\W*[\dOoIl|SBZ]{1,4}\W*")


def _offsets_said(lines: list, i: int, top: int = 2, every: bool = False) -> set[int]:
    """index − number for every number that stands at either end of the page's first two (`top`) lines,
    or anywhere in them (`every`)."""
    out = set()
    for line in lines[:top]:
        words = line[4].split()
        for w in words if every else words[:1] + words[-1:]:
            w = re.sub(r"[^\w]", "", w).translate(_DIGITS)
            if w.isdigit() and len(w) < 5:
                out.add(i - int(w))
    return out


def number_pages(pages: list[list], top: int = 2, every: bool = False) -> tuple[list[int | None], list[bool]]:
    """(printed number of every page, whether the page itself says so).

    The best path of offsets through the volume: a page that agrees counts one, a change of offset costs.
    The number may jump ahead (lost pages) but hardly back (700 read as 100), so stepping back costs most."""
    n = len(pages)
    said = [_offsets_said(pages[i], i, top, every) for i in range(n)]
    seen = Counter(o for s in said for o in s)
    offsets = [o for o, k in seen.items() if k >= 4]
    if not offsets:
        return [None] * n, [False] * n
    score, back = {o: 0.0 for o in offsets}, []
    for i in range(n):
        new, came = {}, {}
        for o in offsets:
            best, frm = max((score[q] - (0 if q == o else 3 if q - 8 <= o <= q + 3 else 12 if o < q else 25), q)
                            for q in offsets)
            came[o], new[o] = frm, best + (o in said[i])
        score = new
        back.append(came)
    o, path = max(score, key=score.get), [0] * n
    for i in range(n - 1, -1, -1):
        path[i], o = o, back[i][o]
    return [i - path[i] if i - path[i] > 0 else None for i in range(n)], [path[i] in said[i] for i in range(n)]


# Tables of contents and indexes stand between the volumes of a year with numbers of their own.
_INDEX = re.compile(r"^\W*(?:(?:D[óo]mur\s+)?B[il]s|(?:\w{1,8}\W+)?(?:Efnis|Nafna|Laga)skr[áa](?:\W+\w{1,8})?)\W*$", re.I)


def printed_pages(volumes: Iterable[dict]) -> dict[int, Page]:
    """Printed number → page, over all the volumes of one year ({"file", "pages"} as the cache holds them).

    A volume opens on a page without a number and may close on blank ones or an index, so where two volumes
    claim the same number the better founded claim wins, and the later volume when they are equal."""
    out: dict[int, Page] = {}
    for vol in volumes:
        numbers, sure = number_pages(vol["pages"])
        own = [i for i, ok in enumerate(sure) if ok]
        first, last = (own[0], own[-1]) if own else (0, -1)
        for i, n in enumerate(numbers):
            lines = vol["pages"][i]
            rank = 3 if sure[i] else 2 if first < i < last else 1 if i < first else 0
            if n is None or not lines or (rank < 3 and any(_INDEX.match(x[4]) for x in lines[:3])) or (n in out and out[n].rank > rank):
                continue
            if _ONLY_NUMBER.fullmatch(lines[0][4]) or re.fullmatch(r"\W*[\dOoIl|SBZöðÍ/]{2,4}\W*", lines[0][4]):
                lines = lines[1:]
            out[n] = Page(vol["file"], i, lines, rank)
    return out


# ── cutting ──────────────────────────────────────────────────────────────────

_MONTH = "jan feb mar apr ma[íi] j[úu]n j[úu]l [áa]g sept okt n[óo]v des".split()
# "Föstudaginn 10. janúar 1964." also when misread ("Flnmludaginn", "Föstudaginn |. nóvember").
_DATE_LINE = re.compile(rf"^\W*\w{{4,11}}dag\w{{0,6}}\b.{{1,8}}?(?:\d|[|$]|(?-i:[IlÍO])\W|{'|'.join(_MONTH)})", re.I)
_CASE_NO = re.compile(r"([\dOoIl|SB]{1,4})\s*[/1lí ]\s*((?:19|20|I9)\s?\d\s?\d)")
_CASE_LINE = re.compile(r"^\W*(?:N\w{0,2}\W+|\w*[Mm][áa]l\w*\s+[Nn]r\W+)?[\dOoIl|SBí]{1,4}\s*[/1lí ]\s*(?:[1I][\dOI]|20|1I9)\s?[\dOoIlSB]\s?[\dOoIlSB]\W*(?:[-—–]+\s*)?", re.I)
_OPENING = re.compile(r"N[a-z][.,]\s|K[æa]rum[áa]l|m[áa]li[ðd] nr|gegn|^\W*[ÁA]r 1[89]\d\d, .{10,40}h[æa]star")
# "gegn" stands alone on its line in small type and is often misread: Segn, 8egn, gcgn, g€égn, sesn.
_GEGN = re.compile(r"^\W*(?:\w{1,2}\W+)?(?:[\w€]{0,3}[eéèco€E][gqs]n|[a-z]?gn|gegu|[Ss]agn|BERA|SESN|[S8][EF][GSC]N)\W*$")


def _headings(lines: list) -> list[int]:
    """Lines where a ruling begins: a date line followed by a case number, or a case number followed by "gegn"."""
    out: list[int] = []
    for i, line in enumerate(lines):
        t = line[4].strip()
        if _DATE_LINE.match(t) and len(t) < 45:
            if any(_OPENING.search(x[4]) or _CASE_LINE.match(x[4]) or _GEGN.match(x[4].strip()) for x in lines[i + 1:i + 5]):
                out.append(i)
        elif _CASE_LINE.match(t) and not (out and i - out[-1] <= 4) and any(_GEGN.match(x[4].strip()) for x in lines[i + 1:i + 13]):
            above = lines[i - 1][4] if i else ""
            dated = len(above) < 45 and re.search(r"\b1[89]\s?\d\s?\d\W*$", above)
            out.append(i - 1 if dated else i)
    return out


def _fits(window: str, row: dict) -> float:
    """How well a heading matches a listed ruling: 2 for the case number, 1 for the date, 0.6 for a number one digit off."""
    score = 0.0
    said = [(a.translate(_DIGITS), b.replace(" ", "").translate(_DIGITS)) for a, b in _CASE_NO.findall(window)]
    for n in row.get("malsnr") or []:
        no, _, year = str(n).partition("/")
        for a, b in said:
            wrong = sum(x != y for x, y in zip(a + b, no + year)) if len(a + b) == len(no + year) else 9
            score = max(score, 2.0 if wrong == 0 else 0.6 if wrong == 1 else 0.0)
    _, m, day = row["dagsetning"].split("-")
    return score + bool(re.search(rf"\b{int(day)}\s*[.,]?\s*{_MONTH[int(m) - 1]}", window, re.I))


def _share_out(rows: list[tuple[int, dict, int]], lines: list, page: int) -> dict[int, int | None]:
    """Which heading on `page` belongs to which of the rulings that begin there ({position in rows: line})."""
    heads = _headings(lines)
    windows = [" ".join(x[4] for x in lines[h:h + 5]) for h in heads]
    slots: list[int | None] = [*range(len(heads)), *[None] * max(0, len(rows) - len(heads))]
    fit = [[_fits(w, row) for w in windows] for _, row, _ in rows]

    def value(choice: tuple) -> float:
        total = 0.0
        for k, h in enumerate(choice):
            if h is None:
                continue
            total += 0.1 + fit[k][h]
            if rows[k][2] > page and h != len(heads) - 1:
                total -= 1.5                        # it runs on to the next page, so it stands last on this one
            if int(rows[k][1].get("bls_einfari_fremsta") or 0) == 1 and h == 0:
                total += 0.05
        return total

    if len(rows) > 6 or len(slots) > 8:             # many short rulings: in order of appearance
        free, best = list(range(len(heads))), []
        for k in range(len(rows)):
            h = max(free, key=lambda h: (fit[k][h], -h), default=None)
            best.append(h)
            if h is not None:
                free.remove(h)
    else:
        best = max(permutations(slots, len(rows)), key=value)
    return {rows[k][0]: None if h is None or (not fit[k][h] and len(heads) != len(rows)) else heads[h]
            for k, h in enumerate(best)}


def cut_rulings(pages: dict[int, Page], rows: list[dict]) -> list[Ruling]:
    """The lines of every ruling in `rows` (urlausnir.is: bls_fremsta "1964:10", bls_seinasta "19", …).

    problems: "start" = no heading found for it, "end" = the next ruling on its last page has none,
    "page N" = page missing from the scan."""
    span = [(int(x["bls_fremsta"].split(":")[1]), int(x["bls_seinasta"])) for x in rows]
    at: dict[int, int | None] = {}
    for p in {a for a, _ in span}:
        here = [(k, rows[k], span[k][1]) for k in range(len(rows)) if span[k][0] == p]
        at.update(_share_out(here, pages[p].lines, p) if p in pages else {k: None for k, _, _ in here})
    order = sorted(range(len(rows)), key=lambda k: (span[k][0], 1e3 if at[k] is None else at[k]))
    lost = {span[k][0] for k in order if at[k] is None}
    out = []
    for k in order:
        (p0, p1), problems, lines = span[k], [], []
        if at[k] is None and p0 in pages:
            problems.append("start")
        for p in range(p0, p1 + 1):
            if p not in pages:
                problems.append(f"page {p}")
                continue
            ls = pages[p].lines
            a = (at[k] or 0) if p == p0 else 0
            z = next((h for h in _headings(ls) if h > a or p > p0), len(ls)) if p == p1 else len(ls)
            if p == p1 and z == len(ls) and p in lost and at[k] is not None \
                    and any(span[j][0] == p and at[j] is None and span[j][1] > p for j in order):
                problems.append("end")
            lines += [Line(p, *x) for x in ls[a:z]]
        here = [pages[p] for p in range(p0, p1 + 1) if p in pages]
        out.append(Ruling(rows[k]["merkimidi_id"], rows[k], lines, problems,
                          (here[0].file, here[0].index) if here else None,
                          (here[-1].file, here[-1].index) if here else None))
    return out


def unlisted_headings(pages: dict[int, Page], rulings: list[Ruling]) -> list[tuple[int, int, str]]:
    """(page, line, case line) of headings on the rulings' pages where no listed ruling begins."""
    begins = {(r.lines[0].page, r.lines[0].y) for r in rulings if r.lines}
    out = []
    for p in sorted({p for r in rulings for p in range(int(r.row["bls_fremsta"].split(":")[1]), int(r.row["bls_seinasta"]) + 1)}):
        ls = pages[p].lines if p in pages else []
        for h in _headings(ls):
            if (p, ls[h][1]) not in begins:
                no = next((x[4] for x in ls[h:h + 5] if _CASE_LINE.match(x[4])), ls[h][4])
                out.append((p, h, no))
    return out


# ── reading one ruling ───────────────────────────────────────────────────────

_RULING_WORD = r"(?:D[óo]mur|[ÚU]r?skur[ðd]ur|[ÁA]kv[öo]r[ðd]un)"
_TOP = re.compile(r"^\W*(?:\w\s+)?(?:\w{3,9}\s+(?:h[æa]\w*r[jí]?[éeiíó]?t\w*|f[ée]lagsd[óo]ms)|(?-i:D[óo]mur|[ÚU]r?skur[ðd]ur|[ÁA]kv[öo]r[ðd]un))\W*$", re.I)
# A ruling printed without its heading begins with one of the court's set phrases.
_FIRST_SENTENCE = re.compile(r"^\W*(?:M[áa]l\s+[þb]etta|M[áa]lss?[óo]kn\s+[þb]essi|[ÁA]fr[ýy]jandi|Me[ðd]\s+(?:k[æa]ru|stefnu)|[ÁA]r\s+1[89]\d\d)")
_ORDER = re.compile(
    r"^\W*(D\s?[óo6]\s?m\s?s?\s?o\s?r\s?[ðd]\W*$|[ÚU]\s?r\s?s\s?k\s?u\s?r\s?[ðd]\s?a\s?r\s?o\s?r\s?[ðd]\W*$|[ÁA]lykt\w*r?\s?or[ðd]\W*$"
    r"|(?:Því|Þvi|Pví|Pvi)\s+(?:d[æa]mist|[úu]rskur[ðd]ast).{0,25}$)", re.I)
_ROMAN = re.compile(r"^[IVXl]{1,5}\s?[.,]?$")
_DISSENT = re.compile(r"^\W*(S\s?[ée]\s?r\s?a\s?t\s?k\s?v|Sér\s?[áa]lit|Sératkv)", re.I)
_COURT_WORD = (r"(?:bæjar[þb]ing|sakad[óo]m|h[ée]ra[ðd]sd[óo]m|sj[óo]-?\s*og|sigl\w*d[óo]m|auka\w*|l[öo]greglur\w*|f[óo]geta\w*|skipta\w*"
               r"|uppbo[ðd]s\w*|gestar\w*|undirr\w*|landamerkja\w*|kjara\w*|verzlun\w*|verslun\w*|barnavern\w*|r[ée]ttar|\w*d[óo]ms\b|\w*r[ée]ttar\b"
               r"|\w*[þb]ings\b|s[ýy]sl\w*|b[æa]jarf\w*|yfir\w*|stj[óo]rnar|\w*nefndar\b|\w*d[óo]mara\b|\w*r[áa][ðd]s\b)")
_DATED = r"(?:\d{1,2}\s*[.,]?\s*(?:jan|feb|mar|apr|ma[íi]|j[úu]n|j[úu]l|[áa]g|sept|okt|n[óo]v|des)|\b1[89]\s?\d\s?\d\b)"
_LOWER_RULING = re.compile(rf"^\W*(?-i:(?=[A-ZÁÉÍÓÚÝÞÆÖ]))(?:{_RULING_WORD}|\w*gj?[öe]r[ðd]|[ÚU]tskrift|Endurrit|Afsal|[ÁA]skorun|\w*s[áa]tt|\w*[úu]rskur[ðd]ur|\w*d[óo]mur)\s+(?:\w+\s+){{0,3}}?{_COURT_WORD}", re.I)
_LOWER_REASONS = re.compile(
    r"^\W*(?:Forsendur|[ÁA]st[æa][ðd]ur|Atri[ðd]isor[ðd]|Ni[ðd]urlag|Ni[ðd]ursta[ðd]a)\s+(?:\w+\s+){0,2}?(?:hins|hinna|h[ée]ra[ðd]s|undirr|d[óo]ms\s+unn|\w*d[óo]msins|\w*r[ée]ttar)"
    r"|^\W*(?:Hinn|Hi[ðd])\s+(?:[áa]fr[ýy]ja[ðd]i|k[æa]r[ðd]i)\s+(?:d[óo]mur|[úu]rskur[ðd]ur)\s+(?:er\s+sv|hlj[óo][ðd]ar|er\s+[þb]annig)"
    r"|^\W*H[ée]ra[ðd]sd[óo]mur(?:inn)?,?\s+(?:sem|er)\s+(?:kve[ðd]inn|sv[óo]?hlj|upp)", re.I)
_BENCH = re.compile(r"^\W*(D[óo]marar\b|D[óo]minn\s+skip|D[óo]mendur|Varad[óo]mar|Setud[óo]mar|Varama[ðd])", re.I)
_SUBJECT = re.compile(r"^\W*(vi[ðd]v[íi]kjandi|[úu]t\s+af|um\s|til\s+(?:gr|sk|vi|st)|[úu]taf|fyrir\s|vegna\s)", re.I)
_WORDISH = re.compile(r"\w{3}|\d|\b[IVX]\b|\b[a-zá-ö]\)", re.I)


def _squash(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _join(a: str, b: str) -> str:
    """Two lines of one paragraph; a word broken over the line end is closed up."""
    if re.search(r"\w[-¬­]$", a) and b[:1].islower():
        return a[:-1] + b
    return f"{a} {b}" if a else b


def _is_dust(line: Line) -> bool:
    t = line.text.strip()
    return not re.search(r"\w", t) or (len(t) <= 3 and not re.search(r"\d|^[IVXl]+\W?$|^og$|^gr\.?$|^ar\.?$|^\w{2,3}[.,]$|^[a-zá-ö]{2,3}$", t, re.I))


_FULL_NAME = re.compile(r"(?:son|sen|d[óo]ttir|d[óo]ttur|syni|sonar|\b(?:h\W?f|s\W?f|ehf|slf|hf)\W?)$")
_LAWYER = re.compile(r"\b(?:h[rd]l|hrm|cand|l[öo]gm|saks|r[íi]kiss|vararík|s[ýy]slum|b[æa]jarf|fulltr|pr[óo]f|jur)|^sj[áa]lf\w*$"
                     r"|^[A-ZÞÁÉÍÓÚÝÖ]\w*\.? (?:[\w.]+ )*[A-ZÞÁÉÍÓÚÝÖ]\w+$", re.I)


def _parties(lines: list[Line]) -> list[dict] | None:
    """'Jón Jónsson / (Páll S. Pálsson hrl.)' → name and lawyer. A second lawyer opens a second entry."""
    text = ""
    for line in lines:
        t = _squash(line.text)
        if _FULL_NAME.search(text) and t[:1].isupper():
            text += ","                             # one name on each line
        text = _join(text, t)
    out: list[dict] = []
    pos = 0
    for m in re.finditer(r"[({\[]([^(){}\[\]]{3,120})[)}\]J]?\s*[.,;]?", text):
        inner = _squash(m.group(1)).strip(" ,;")
        nobody = re.fullmatch(r"[Ee]nginn\.?", inner)
        if not (nobody or _LAWYER.search(inner)):
            continue
        name = _clean_name(text[pos:m.start()])
        if name:
            out.append({"name": name, "lawyer": None if nobody else inner})
        elif out and not nobody:
            out[-1]["lawyer"] = ", ".join(x for x in (out[-1]["lawyer"], inner) if x)
        pos = m.end()
    rest = _clean_name(text[pos:])
    if rest and out and re.match(r"og gagns", rest, re.I):
        out[-1]["name"] += f" {rest}"
    elif rest:
        out.append({"name": rest, "lawyer": None})
    return out or None


def _clean_name(s: str) -> str:
    s = _squash(s).strip(" ,.;:—–-|„'")
    s = re.sub(r"^og\s+(?!gagns)|\s+og$|^og$", "", s)
    return s if re.search(r"\w", s) else ""


_KEYWORD_SPLIT = re.compile(r"(?<=\w{4}|\d{4}|...\)|\W(?:Ve[ðd]|[RL]án))(?<!samkv)[.]\s+(?=[A-ZÁÉÍÓÚÝÞÆÖÐ„]|\d+\.(?:,? (?:og )?\d+\.)* (?:tl|mgr|gr)\.|\W*\w?\W*$)")
# Capitals lose their accent in the scan: "Omerking", "Utivistardómur", "ÓOlöglegar".
_KEYWORD_ACCENT = [(re.compile(r"^(?:ÓO|O|Ú|Ö)(?=merking|l[öo]gle|l[öo]gm[æa]t|v[íi]g[ðd]|gilding|maksb)"), "Ó"),
                   (re.compile(r"^U(?=tivist|tsvar|tbur[ðd]|thlut|rskur[ðd]|tlend)"), "Ú"), (re.compile(r"^O(?=lvun)"), "Ö")]
KEYWORD_MAX = 60


def _keywords(text: str) -> tuple[list[str] | None, str | None]:
    """(keywords, summary). Short items are keywords; a headnote written in sentences is kept whole as the summary."""
    text = _squash(text)
    if not text:
        return None, None
    if _SUBJECT.match(text) or text[:1].islower():
        return None, text[:1].upper() + text[1:]
    items = [x.strip(" .,;:-–—'\"") for x in _KEYWORD_SPLIT.split(" " + text)]
    items = [x for x in items if len(x) > 2]
    for rx, right in _KEYWORD_ACCENT:
        items = [rx.sub(right, x) for x in items]
    short = [x for x in items if len(x) <= KEYWORD_MAX]
    return short or None, (text if len(short) < len(items) else None)


class _Text:
    """Paragraphs of one layer, remembering at which character each printed page begins."""

    def __init__(self) -> None:
        self.paras: list[str] = []
        self.starts: list[tuple[int, int, int]] = []     # (paragraph, char in it, printed page)
        self.page: int | None = None

    def _mark(self, at: int, page: int) -> None:
        if page != self.page:
            self.starts.append((len(self.paras) - 1, at, page))
            self.page = page

    def new(self, text: str, page: int, *, prefix: str = "") -> None:
        self.paras.append(prefix + text)
        self._mark(0, page)

    def more(self, text: str, page: int) -> None:
        old = self.paras[-1]
        self.paras[-1] = _join(old, text)
        self._mark(len(self.paras[-1]) - len(text), page)

    def render(self, layer: str) -> tuple[str | None, list[dict]]:
        at, pos = [], 0
        for p in self.paras:
            at.append(pos)
            pos += len(p) + 2
        extra = {} if layer == "body" else {"layer": layer}
        return ("\n\n".join(self.paras) or None,
                [{"char": at[i] + c, "printed": page, **extra} for i, c, page in self.starts])


def _set_paragraphs(lines: list[Line], out: _Text, *, small: bool = False) -> None:
    """Lines → paragraphs. An indented line starts one, so does the line after a short one; centred headings get ##."""
    by_page: dict[int, list[Line]] = {}
    for line in lines:
        by_page.setdefault(line.page, []).append(line)
    prev: tuple[Line, bool, float] | None = None        # line, was it centred, right edge of its page
    heading_open = False
    for page, ls in by_page.items():
        right = sorted(x.x1 for x in ls)[int(len(ls) * 0.6)]
        for k, line in enumerate(ls):
            near = sorted(q.x0 for q in ls[max(0, k - 6):k + 7])
            indent = line.x0 - near[len(near) // 4]
            t = _squash(line.text)
            centred = indent > 22 and line.x1 < right - 22
            if _ORDER.match(t) and (centred or indent > 5.5 or len(t) < 14):
                out.new(t, page, prefix="## ")
                heading_open = False
            elif centred and _ROMAN.match(t):
                out.new(t.replace("l", "I"), page, prefix="## ")
                heading_open = False
            elif _DISSENT.match(t) and len(t) < 60 and (centred or indent > 5.5):
                out.new(t, page, prefix="## ")
                heading_open = not t.endswith((".", ":"))
            elif heading_open and centred and len(t) < 60:
                out.more(t, page)
                heading_open = not t.endswith((".", ":"))
            elif (prev is None or prev[1] or not t[:1].islower() and (
                    centred or 5.5 < indent < 40
                    or (prev[0].page == page and prev[0].x1 < prev[2] - 25 and line.x1 > prev[0].x1 + 15)
                    or (len(out.paras[-1]) < 80 and out.paras[-1].endswith(":")))):
                out.new(t, page)
                heading_open = False
            else:
                out.more(t, page)
            prev = (line, centred and not t[:1].islower() or out.paras[-1].startswith("## "), right)


def _lower_start(lines: list[Line]) -> int | None:
    """Where the lower court's text begins after the court's own ruling."""
    orders = [i for i, x in enumerate(lines) if _ORDER.match(_squash(x.text))]
    first = orders[0] + 1 if orders else None
    for i, line in enumerate(lines):
        t = _squash(line.text)
        if _LOWER_REASONS.match(t) and (first is not None and i >= first):
            return i
        if _LOWER_RULING.match(t) and len(t) < 110:
            two = _squash(" ".join(x.text for x in lines[i:i + 2]))
            if not re.search(_DATED, two):
                continue
            before = _squash(lines[i - 1].text) if i else ""
            if first is not None and i >= first and (re.search(r"[.:!?\"“”'’)]\W*$", before) or _ORDER.match(before)
                                                     or line.x0 > lines[i - 1].x0 + 15):
                return i
            # Without an operative part only a heading standing by itself counts.
            if first is None and re.search(_DATED + r".{0,12}$", t) and t.endswith((".", ":")) and i > 1:
                return i
    return None


def _put_lower(lines: list[Line], out: _Text) -> None:
    """The lower court's text: its own heading as ##, then paragraphs."""
    if lines and _LOWER_RULING.match(_squash(lines[0].text)) and not _LOWER_REASONS.match(_squash(lines[0].text)):
        n = 1
        if not re.search(r"\b1[89]\d\d\W*$", _squash(lines[0].text)) and len(lines) > 1 and len(lines[1].text) < 60:
            n = 2
        head = ""
        for x in lines[:n]:
            head = _join(head, _squash(x.text))
        if len(head) < 150 and not head.endswith(","):
            out.new(head, lines[0].page, prefix="## ")
            lines = lines[n:]
    _set_paragraphs(lines, out)


def read_ruling(lines: list[Line], *, has_lower: bool = True) -> Reading:
    """Take one ruling apart. Everything printed ends up somewhere: header fields, body or lower court's text."""
    r = Reading()
    lines = [x for x in lines if not _is_dust(x)]
    is_lower = (lambda i, ls: bool(_LOWER_RULING.match(_squash(ls[i].text)) or _LOWER_REASONS.match(_squash(ls[i].text))
                                   or re.match(r"\W*(?:D[óo]mur|[ÚU]rskur[ðd])", ls[i].text)
                                   and re.search(_DATED, " ".join(x.text for x in ls[i:i + 2])))) if has_lower else (lambda i, ls: False)
    no = next((i for i, x in enumerate(lines[:8]) if _CASE_LINE.match(x.text)), None)
    if no is None:
        no = next((i + 1 for i, x in enumerate(lines[:4]) if _DATE_LINE.search(x.text)), 0)
    top = next((i for i, x in enumerate(lines) if i > no and _TOP.match(x.text) and len(x.text) < 45), None)
    start = top + 1 if top is not None else None    # first line of the ruling itself
    if top is None:
        start = top = next((i for i, x in enumerate(lines[:40]) if i > no and _FIRST_SENTENCE.match(x.text)), None)
        if start is None:
            start = top = no if no < len(lines) and not _CASE_LINE.match(lines[no].text) else min(no + 1, len(lines))
    else:
        r.heading = _squash(lines[top].text)
    head, main = lines[:top], lines[start:]
    while no + 1 < len(head) and _CASE_LINE.match(head[no + 1].text):
        no += 1                                     # joined cases: a number on a line of its own first
    margin = head[no].x0 if no < len(head) else 0.0
    party = list(head[no:])
    if party:
        party[0] = party[0]._replace(text=_CASE_LINE.sub("", party[0].text))
    if no and party and _GEGN.match(party[0].text.strip()):     # "Kærumálið Jón Jónsson / nr. 6/1942. gegn"
        name = re.sub(r"^\W*K[æa]rum[áa]l\w*\s+", "", head[no - 1].text)
        party.insert(0, head[no - 1]._replace(text=name))
    gegn = next((i for i, x in enumerate(party) if i and _GEGN.match(x.text.strip())), None)
    sides = party[gegn + 1:] if gegn is not None else party[1:]
    # Keywords stand at the left margin, the names well inside it.
    inside = margin + max(9.0, 0.4 * (sides[0].x0 - margin)) if sides else margin + 9
    k = 1 if sides and gegn is not None else 0
    while k < len(sides):
        t = sides[k].text
        if _BENCH.match(t) or is_lower(k, sides) or _SUBJECT.match(t) \
                or (sides[k].x0 <= inside and not re.match(r"\W{0,2}[({\[]", t)):
            break
        k += 1
    if gegn is not None:
        r.plaintiffs, r.defendants = _parties(party[:gegn]), _parties(sides[:k])
    elif party:
        r.plaintiffs = _parties(party[:1] + sides[:k])
        m = re.match(r"(.+?)\s+gegn\s+(.+)", r.plaintiffs[0]["name"]) if r.plaintiffs else None
        if m:
            r.plaintiffs, r.defendants = [{"name": m[1], "lawyer": None}], [{**r.plaintiffs[0], "name": m[2]}, *r.plaintiffs[1:]]
    rest = sides[k:]
    bench: list[Line] = []
    notes: list[Line] = []
    lower_first: list[Line] = []
    k = 0
    while k < len(rest):
        if is_lower(k, rest):
            lower_first = rest[k:]
            break
        if _BENCH.match(rest[k].text):
            bench.append(rest[k])
            k += 1
            while k < len(rest) and rest[k].x0 > margin + 25:
                bench.append(rest[k])
                k += 1
            continue
        notes.append(rest[k])
        k += 1
    text = ""
    for x in notes:
        text = _join(text, _squash(x.text))
    r.keywords, r.summary = _keywords(text)

    body, lower = _Text(), _Text()
    if bench:
        text = ""
        for x in bench:
            text = _join(text, _squash(x.text))
        body.new(text, bench[0].page)
    cut = _lower_start(main) if has_lower else None
    _set_paragraphs(main[:cut] if cut is not None else main, body)
    if lower_first:
        _set_paragraphs(lower_first, lower)
    if cut is not None:
        _put_lower(main[cut:], lower)
    r.body, offsets = body.render("body")
    r.lower, more = lower.render("lower_body")
    r.page_offsets = offsets + more
    return r
