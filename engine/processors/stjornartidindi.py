"""Acts out of the printed volumes of Stjórnartíðindi, section A (1874–2000): the law as it was published.

The volumes are scans with a text layer. Each opens with a table of contents in order of date, and every page
repeats the number and date of its act in the margin or in the running head. In four steps:

    read_index   the table of contents → number, date, title and pages of every act
    lay_out      one page's words → its text lines, and the act numbers the margin and the running head give
    cut          the lines of every act, also where several share a page; Danish pages (to 1918) are left out
    read_act     one act's lines → title, kind, articles, body, page offsets

Pure functions: no files, no database. scripts/import_stjornartidindi.py reads and writes.
What the index and the page do not agree on is written in `problems`; nothing is guessed silently.
See docs/superpowers/specs/2026-12-26-stjornartidindi-design.md.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher, get_close_matches
from typing import Iterable, NamedTuple

from islenska import Bin

from engine.processors.domasafn import Line, _join, _squash, chain, number_pages
from engine.processors.reglugerd_parser import build


class Entry(NamedTuple):
    nr: int
    day: int | None
    month: int | None
    title: str
    first: int | None       # printed pages
    last: int | None
    read: int | None = None     # the number the scanner read, where it cannot be right and `nr` was set by the act's place


@dataclass
class Sheet:
    lines: list[list]                   # [x0, y, x1, h, text], as domasafn.to_lines gives them
    marks: list[tuple[float, int]]      # (height, act number) from the margin and running heads, top to bottom
    head: list[list]                    # the lines at the top that carry the page number
    left: float = 0.0
    right: float = 0.0
    dates: list[tuple[float, int, int]] = field(default_factory=list)      # (height, day, month) from the same places


@dataclass
class Act:
    entry: Entry
    lines: list[Line] = field(default_factory=list)
    columns: dict[int, tuple[float, float]] = field(default_factory=dict)      # page → its text's left and right edge
    problems: list[str] = field(default_factory=list)
    noted: tuple[int, int] | None = None        # day and month in the margin or running head beside the heading


@dataclass
class Reading:
    title: str
    kind: str
    date: date | None
    provisions: list[dict]
    body: str
    preamble: str | None = None         # "Forseti Íslands gjörir kunnugt: …", kept out of the body
    page_offsets: list[dict] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


# ── words the scanner gives ──────────────────────────────────────────────────

_MONTHS = ("jan", "feb", "mar", "apr", "mai", "jun", "jul", "agu", "sep", "okt", "nov", "des")


def _plain(s: str) -> str:
    """Letters only, lower case, without accents: what survives a poor scan."""
    s = unicodedata.normalize("NFD", s.lower().replace("ð", "d").replace("þ", "th").replace("æ", "ae").replace("ø", "o"))
    return re.sub(r"[^a-z]", "", s)


def _month(word: str) -> int | None:
    w = _plain(word)
    if w in ("mai", "maf", "mal"):
        return 5
    return _MONTHS.index(w[:3]) + 1 if len(w) >= 3 and w[:3] in _MONTHS and len(w) <= 9 else None


_AS_DIGIT = str.maketrans("OoIl|", "00111")


def _number(word: str) -> int | None:
    w = re.sub(r"[^\w|]", "", word)
    if not w or not re.search(r"\d|^[Il|]+$", w):
        return None
    w = w.translate(_AS_DIGIT)
    return int(w) if w.isdigit() and len(w) <= 4 else None


# ── table of contents ────────────────────────────────────────────────────────

_SAME_DAY = re.compile(r"^[S5s]\W{0,2}\s?d\W?$")
_LEADER = re.compile(r"\s*(?:[.…·•]\s*){3,}.*$")
_TRAILING_NOISE = re.compile(r"[\s.…·|,_—–-]+$")
_KIND_WORDS = (r"(?:L[öoóåø0]g|Br[áa][ðd]abirg[ðd]al[öo]g|[A-ZÁÉÍÓÚÝÞÆÖ][a-záðéíóúýþæö]+l[öo]g|Fj[áa]r(?:auka)?l[öo]g|Tilskipun|Forseta\w+|Konung\w+|"
               r"Opi[ðdå]|Augl[ýy]sing|Reglu\w+|Stj[óo]rnar\w+|Erindisbr\w+|Brj?ef|Br[ée]f|Sam\w+|[ÚU]rskur[ðd]ur|R[áa][ðd]herra\w+)")


def _dots(word: str) -> str:
    """The dotted line before the page number is often read as letters: "ddddeeeeeesreeenes", "vörumerki.ddddsssceess"."""
    m = re.search(r"\W*[cdersnaulo0]{8,}$", word)
    return word[:m.start()] + " ......" if m and re.search(r"([cdesr])\1\1", m[0]) else word


def _split_row(row: list[tuple], page_column: float) -> tuple[list[tuple], list[tuple]]:
    """A row of the table → the words of number, date and title, and the words of the page column."""
    k = len(row)
    while k and row[k - 1][0] > page_column:
        k -= 1
    while 1 < k < len(row) and re.fullmatch(r"\W*\d{1,4}\s?[—–-]+", row[k - 1][4]):
        k -= 1
    if k == len(row):
        while k > 1 and re.fullmatch(r"\W*\d{1,4}(?:\W+\d{1,4})?\W*", row[k - 1][4]):
            k -= 1
        if not re.search(r"[.…]{3}", " ".join(w[4] for w in row[max(0, k - 3):k])):
            k = len(row)
    return row[:k], row[k:]


def _page_column(rows: list[list[tuple]]) -> float:
    """The left edge of the page column: its heading, or else where the lines that do not end in a page number stop."""
    for r in rows:
        if re.match(r"\W*Bla[ðd0]s", r[-1][4]):
            return r[-1][0] - 3
    ends = sorted(r[-1][2] for r in rows if len(r) > 4 and _plain(r[-1][4]))
    return ends[int(len(ends) * 0.8)] + 1 if len(ends) >= 3 else float("inf")


def read_index(pages: Iterable[list]) -> list[Entry]:
    """The table of contents, page by page. An entry's title may take several lines; its page numbers stand by
    the last one. Later tables (by subject) repeat the numbers, so the first mention of a number counts."""
    entries: list[dict] = []
    current: dict | None = None
    day_before: tuple[int | None, int | None] = (None, None)
    for words in pages:
        rows = sorted((sorted(r) for r in chain(words)), key=lambda r: sum(w[1] + w[3] for w in r) / len(r))
        if any(re.match(r"\W*(?:Sidetal|Indhold|Datum)", w[4]) for r in rows[:12] for w in r):
            continue            # the same table in Danish
        edge = _page_column(rows)
        for row in rows:
            if re.match(r"\W*(?:Bla[ðd0]s|Fyrirs)", row[-1][4]):
                continue
            row = [w for w in row if re.search(r"\w", w[4]) or re.search(r"[.…]{3}", w[4])]
            if not row:
                continue
            text, numbers = _split_row([(*w[:4], _dots(w[4])) for w in row], edge)
            tokens = [t for w in text for t in re.sub(r"(\d\.)(?=[a-záðéíóúýþæö])", r"\1 ", w[4]).split()]
            start = _entry_start(tokens, day_before)
            if start:
                nr, day, month, rest = start
                day_before = (day, month)
                current = {"nr": nr, "day": day, "month": month, "title": "", "pages": []}
                entries.append(current)
                tokens = rest
            if current is None or current["pages"]:
                continue
            title = " ".join(tokens)
            done = _LEADER.search(title)
            title = _TRAILING_NOISE.sub("", _LEADER.sub("", title)) if done else title
            current["title"] = _join(current["title"], title) if title else current["title"]
            current["pages"] = _pages(" ".join(w[4] for w in numbers))
    return _numbered([{**e, "title": title} for e in entries if (title := _clean_title(e["title"]))])


def _numbered(rows: list[dict]) -> list[Entry]:
    """Rows of the tables → one entry for each act. Later tables, by subject, repeat the acts. A number that two acts
    share, that is far above all others or that cannot be read was misread ("71" for 77, "718" for 78): the act gets
    the free number that its place in the table and the look of the digits point to."""
    acts: list[dict] = []
    repeated = 0
    best = end = 0                      # the first table ends where rows begin to repeat more often than not
    seen: set[int] = set()
    before = None
    for r in rows:
        follows = r["nr"] and before and r["nr"] == before + 1 and r["nr"] not in seen         # in step with the table: a new act
        twin = None if follows else next((a for a in acts if _same_act(a, r)), None)
        if twin:
            repeated += 1
            twin["readings"].append(r["nr"])
            twin["pages"] = twin["pages"] or r["pages"]
        else:
            acts.append({**r, "readings": [r["nr"]]})
        before = r["nr"]
        seen.add(r["nr"])
        if len(acts) - repeated > best:
            best, end = len(acts) - repeated, len(acts)
    for a in acts:
        a["nr"] = a["nr"] or next((n for n in a["readings"] if n), None)
    first = acts[:end]
    known = sorted({a["nr"] for a in acts if a["nr"]})
    while len(known) > 1 and known[-1] - known[-2] > 3 and known[-1] > len(acts):
        known.pop()
    top = known[-1] if known else 0
    wrong = {i for i, a in enumerate(first) if not a["nr"] or a["nr"] > top}

    def out_of_place(i: int, nr: int) -> float:
        """0 for the number that follows the act before it in the table (or precedes the one after), more with distance."""
        before = next(((first[k]["nr"], i - k) for k in range(i - 1, -1, -1) if k not in wrong), (0, i + 1))
        after = next(((first[k]["nr"], k - i) for k in range(i + 1, len(first)) if k not in wrong), before)
        if nr == before[0] + before[1]:
            return 0.0
        if before[0] < nr < after[0] or nr == after[0] - after[1]:
            return 0.1
        near = min(abs(nr - before[0]), abs(nr - after[0]))
        return 0.3 if near <= 3 else 0.6 if near <= 10 else 1.2

    for nr in known:
        same = [i for i, a in enumerate(first) if a["nr"] == nr and i not in wrong]
        if len(same) > 1:
            wrong |= set(same)
            wrong.discard(min(same, key=lambda i: (out_of_place(i, nr), i)))
    free = set(range(1, top + 2)) - {a["nr"] for i, a in enumerate(acts) if i not in wrong}
    choices = sorted((min(_unlike(read, nr) for read in first[i]["readings"]) + out_of_place(i, nr), i, nr) for i in wrong for nr in free)
    meant: dict[int, int] = {}
    for cost, i, nr in choices:
        if cost <= 1.3 and i not in meant and nr not in meant.values():
            meant[i] = nr
    out: dict[int, Entry] = {}
    for i, a in enumerate(acts):
        nr = meant.get(i) if i in wrong else a["nr"]
        if nr and nr not in out and nr <= top + 1:
            out[nr] = Entry(nr, a["day"], a["month"], a["title"], *(a["pages"] or [None, None]), a["nr"] if i in wrong else None)
    return list(out.values())


def within(entries: list[Entry], top: int) -> list[Entry]:
    """Page numbers above the volume's last are two numbers run together, "3032" for 30–32, or misread."""
    out = []
    for e in entries:
        first, last = e.first, e.last
        if first and first > top:
            digits = str(first)
            half = len(digits) // 2
            a, b = int(digits[:half]), int(digits[half:])
            first, last = (a, b) if len(digits) % 2 == 0 and a <= b <= top else (None, None)
        elif last and last > top:
            last = first
        out.append(e._replace(first=first, last=last))
    return out


def agree(a: list[Entry], b: list[Entry]) -> list[Entry]:
    """One table of contents out of two readings of it (Tesseract's and the scan's own text layer): each loses rows the
    other has, and each puts some acts under a wrong number. An act both have under one number keeps it; otherwise it
    gets the number no other act claims."""
    left = list(b)
    acts: list[tuple[Entry | None, Entry | None]] = []
    for x in a:
        likeness = {i: _ratio(_plain(x.title), _plain(y.title), 0.6) for i, y in enumerate(left)
                    if x.nr == y.nr or (x.day, x.month) == (y.day, y.month) or (x.first and x.first == y.first)}
        i = max(likeness, key=lambda i: (likeness[i], left[i].nr == x.nr), default=None)
        found = i is not None and likeness[i] >= (0.6 if left[i].nr == x.nr else 0.75)
        acts.append((x, left.pop(i) if found else None))
    acts += [(None, y) for y in left]
    out: dict[int, tuple[Entry | None, Entry | None]] = {x.nr: (x, y) for x, y in acts if x and y and x.nr == y.nr}
    waiting = [act for act in acts if act not in out.values()]
    while waiting:
        free = [[n for n in dict.fromkeys(e.nr for e in act if e) if n not in out] for act in waiting]
        claims = Counter(n for numbers in free for n in numbers)
        i = min((i for i, numbers in enumerate(free) if numbers), default=None,
                key=lambda i: (len(free[i]), min(claims[n] for n in free[i]), waiting[i][0] is None))
        if i is None:
            break               # what is left has no number of its own: a row read twice
        out[min(free[i], key=lambda n: claims[n])] = waiting.pop(i)
    settled = {n: x.first for n, (x, y) in out.items() if x and y and x.first and x.first == y.first}

    def fits(n: int, page: int | None) -> bool:
        before = max((p for m, p in settled.items() if m < n), default=0)
        after = min((p for m, p in settled.items() if m > n), default=10 ** 6)
        return page is not None and before <= page <= after

    entries = []
    for n, (x, y) in sorted(out.items()):
        best = x or y
        if x and y:
            pages = x if x.first and (x.first == y.first or not y.first or fits(n, x.first) or not fits(n, y.first)) else y
            title = min((x.title, y.title), key=lambda t: (sum(not _is_word(w) for w in re.findall(r"[^\W\d]{3,}", t)), bool(re.search(r"\d\W{1,3}\d+\W*$", t))))
            best = x._replace(title=title, first=pages.first, last=pages.last, day=x.day or y.day, month=x.month or y.month)
        entries.append(best._replace(nr=n))
    return entries


def _same_act(a: dict, b: dict) -> bool:
    if (a["day"], a["month"]) != (b["day"], b["month"]):
        return False
    alike = 0.8
    if a["nr"] != b["nr"]:
        if a["pages"] and b["pages"] and a["pages"][0] != b["pages"][0]:
            return False
        alike = 0.9 if a["pages"] and b["pages"] else 0.95
    x, y = _plain(a["title"]), _plain(b["title"])
    return x == y or _ratio(x, y, alike) >= alike


def _ratio(x: str, y: str, enough: float) -> float:
    """How alike two texts are, 0–1; 0 when a quick look shows that it is below `enough`."""
    m = SequenceMatcher(None, x, y, autojunk=False)
    return m.ratio() if m.real_quick_ratio() >= enough and m.quick_ratio() >= enough else 0.0


def _unlike(read: int | None, meant: int) -> float:
    """As _misread, also for a digit too many ("718" for 78) and for a number that could not be read."""
    if not read:
        return 1.0
    a, b = str(read), str(meant)
    if len(a) == len(b) and all(x == y or {x, y} in _CONFUSED for x, y in zip(a, b)):
        return 0.0 if a == b else 0.4
    return 0.9 if len(a) > len(b) and any(a[:i] + a[i + 1:] == b for i in range(len(a))) else _misread(read, meant)


def _entry_start(tokens: list[str], day_before: tuple[int | None, int | None]) -> tuple[int | None, int | None, int | None, list[str]] | None:
    """"4 14. marz Lög um …" and "5 S. d. Lög um …"; None for a continued title. The number is None when it cannot be
    read ("TI 24. júní Lög um …")."""
    tokens = [t for t in tokens if re.search(r"[\w.]", t) and t != "|"]
    nr = _number(tokens[0]) if tokens and len(tokens[0]) <= 4 else None
    rest = tokens[1:]
    if not nr and len(rest) > 2 and not re.match(r"\W*1[789]\d\d\b", rest[2]) and len(tokens[0]) <= 3 and (_number(rest[0]) or 99) <= 31 and _month(rest[1]) and re.match(r"\W*" + _KIND_WORDS + r"\b", " ".join(rest[2:4])):
        return None, _number(rest[0]), _month(rest[1]), rest[2:]
    if not nr or nr > 999:
        return None
    for k in (1, 2):
        if _SAME_DAY.match(" ".join(rest[:k])):
            return nr, *day_before, rest[k:]
    if any(re.match(r"\W*1[789]\d\d\b", t) for m, t in zip(rest[:2], rest[1:3]) if _month(m)):
        return None                                     # "… nr. 34 / 5. maí 1986", "nr. / 52 29. maí 1989": the title goes on
    if len(rest) > 1 and _month(rest[1]):
        day = _number(rest[0])
        return nr, day if day and day <= 31 else None, _month(rest[1]), rest[2:]
    if rest and _month(rest[0]):
        return nr, None, _month(rest[0]), rest[1:]
    if rest and re.match(r"\W*" + _KIND_WORDS, rest[0]):
        return nr, *day_before, rest
    return None


def _pages(text: str) -> list[int]:
    numbers = [n for n in (_number(x) for x in re.split(r"[^\w|]+", text)) if n]
    return [numbers[0], numbers[1] if len(numbers) > 1 and numbers[1] >= numbers[0] else numbers[0]] if numbers else []


def _clean_title(title: str) -> str:
    title = re.sub(r"^[^\wÁÐÉÍÓÚÝÞÆÖ]+", "", _squash(title))
    title = re.sub(r"^L[oóåø0]g\b", "Lög", title)
    title = re.sub(r"^((?:\w*[Ll]ög|Auglýsing|Forsetabréf|Forsetaúrskurður))(?:\s?um)(?=\s|[a-záðéíóúýþæö])\s?", r"\1 um ", title)
    return _TRAILING_NOISE.sub("", _FILLER.sub("", title))


# ── one page ─────────────────────────────────────────────────────────────────

_RUNNING_HEAD = re.compile(r"^\W*N[rt]\W{0,3}\s*([\dIlO|]{1,3})\b(.*)$")
_DATED_HEAD = re.compile(r"^\W*\d{1,2}\W+[^\W\d]{3,9}\W+[12]\d{3}\b.*?\bN[rt]\W{0,3}(\w{1,3})\W*$")      # "29. apríl 1967.    Nr. 43."
_SHEET_MARK = re.compile(r"^\W*Stj[óo]rnart[íi][ðd]indi\s+1[89]\d\d\W{1,3}[AÁ]{1,2}\W{0,3}(?:\w{1,3}\b)?\W{0,3}(?:\w{1,4}\b)?\W*$", re.I)
_SHEET_MARK_B = re.compile(r"^\W*(?:B\s?\d{1,3}\W+)?Stj[óo]rnar\s?t[íi][ðd]\s?indi\W+(?:1[89]\d\d\W{1,3})?B\W{0,3}\w{0,4}(?:\W{0,6}\d{1,4}){0,2}\W*$", re.I)      # "STJÓRNARTÍÐINDI B 40 — 1989", at the head of a page
_PRINTERS_MARK = re.compile(r"^\W*(?:A\W{0,2}\d{1,3}\W*|Stj[óo]rnart[íi][ðd]indi\b.{0,60}(?:[ÚU]tg[áa]fudagur|Prentsmi[ðd]j\w+|[12]\d{3}).{0,40}|(?:Reykjav[íi]k\W+)?R[íi]kisprentsmi[ðd]jan\b.*)$", re.I)
_SPACED_MARK = re.compile(r"\W*(?:STJ[ÓO]RNART[ÍI][ÐD]INDIA\d{1,2}(?:\W{1,2}[12]\d{3})?|Gutenberg)\W*")        # without its spaces: "STJÓRNARTÍ Ð I ND I A 3 – 2001"
_HEAD_WORDS = re.compile(r"^(?:N[rt]|S|d|A|B|\d{1,4}|STJ[ÓO]RNART[ÍI][ÐD]INDI)$")


def _is_note(word: str) -> bool:
    """Can stand in the margin: a number, "Nr.", a month, a year, "S. d."."""
    w = re.sub(r"\W", "", word)
    return not w or _month(word) is not None or _number(word) is not None or w in ("Nr", "Nt", "S", "d", "Sd")


def lay_out(words: list) -> Sheet:
    """The words of a page → text lines, without margin notes, running head and page number."""
    rows = [sorted(r) for r in chain(words)]
    body = [r for r in rows if sum(not _is_note(w[4]) for w in r) >= 3]
    lefts = sorted(next(w[0] for w in r if not _is_note(w[4])) for r in body)
    rights = sorted(max(w[2] for w in r if not _is_note(w[4])) for r in body)
    # The leftmost edge that several lines share: on a page of lists most lines are indented, but not all.
    left = next((x for i, x in enumerate(lefts) if i + 2 < len(lefts) and lefts[i + 2] - x < 5), lefts[0] if lefts else 0.0)
    right = rights[len(rights) * 4 // 5] if rights else 0.0
    text, notes = [], []
    for r in rows:
        k = 0
        while body and k < len(r) and r[k][2] < left - 2 and _is_note(r[k][4]):
            k += 1
        e = len(r)
        while body and e > k and r[e - 1][0] > right + 2 and _is_note(r[e - 1][4]):
            e -= 1
        notes += [r[:k], r[e:]]
        text.append(_undust(r[k:e]))
    lines = [line for line in _columns(text, left, right) if not (_SHEET_MARK.match(line[4]) or _SHEET_MARK_B.match(line[4]) or _SPACED_MARK.fullmatch(re.sub(r"\s", "", line[4])) or (line[1] > 560 and _PRINTERS_MARK.match(line[4])))]
    marks = _margin_marks(_as_lines(notes)) + _head_mark([w for r in rows for w in r if w[1] < 48])
    head, out = [], []
    for line in lines:
        m = _RUNNING_HEAD.match(line[4])
        rest = [w for w in re.split(r"[\s.]+", m[2]) if re.search(r"\w", w)] if m else []
        if m and all(_is_note(w) or len(w) < 2 for w in rest) and (len(rest) >= 2 or line[1] < 60):
            marks.append((line[1], int(m[1].translate(_AS_DIGIT))))
            head.append(line)
        elif (d := _DATED_HEAD.match(line[4])) and all(_is_note(w) or len(w) < 2 for w in re.findall(r"\w+", line[4])[:-1]):
            if _number(d[1]):
                marks.append((line[1], _number(d[1])))
            head.append(line)
        elif line[1] < 48 and re.search(r"\bN[rt]\b", line[4]) and any(_month(w) for w in line[4].split()):
            head.append(line)
        elif line[1] < 48 and all(_HEAD_WORDS.match(w) or _is_note(w) for w in re.findall(r"\w+", line[4])):
            head.append(line)
        elif m and line[1] > 560 and re.match(r"\W*" + _KIND_WORDS, m[2]):
            marks.append((line[1], int(m[1].translate(_AS_DIGIT))))      # the act's name repeated at the foot
            break
        else:
            out.append(line)
    top = [n for n in _as_lines(notes) if n[1] < 60]
    marks = sorted(marks)
    marks = [m for i, m in enumerate(marks) if i == 0 or m[1] != marks[i - 1][1]]
    return Sheet(out, marks, head + top, left, right, _dates(_as_lines(notes) + head))


def with_headings(words: list, layer: list) -> list:
    """The words of a page read again, with the article headings that only the scan's own text layer has: a short line
    in the middle, "4. gr.", is what a second reading loses most often."""
    read = [(sorted(r), sum(w[1] + w[3] for w in r) / 2 / len(r)) for r in chain(words)]
    lost: set[int] = set()
    found: list = []
    for r in map(sorted, chain(layer)):
        text, y = " ".join(w[4] for w in r), sum(w[1] + w[3] for w in r) / 2 / len(r)
        if not (_heads_article(text) and re.search(r"\d", text)):
            continue
        beside = [i for i, (_, at) in enumerate(read) if abs(at - y) < 7]
        if all(len(read[i][0]) <= 4 and read[i][0][0][0] > r[0][0] - 40 and read[i][0][-1][2] < r[-1][2] + 40
               and not _heads_article(" ".join(w[4] for w in read[i][0])) for i in beside):
            lost |= set(beside)
            found += r
    return [w for i, (r, _) in enumerate(read) if i not in lost for w in r] + found if found else words


def _undust(row: list[tuple]) -> list[tuple]:
    """Specks far out on a line ("j        14. gr.") are not part of it."""
    while len(row) > 1 and len(re.sub(r"\W", "", row[0][4])) < 2 and not re.search(r"\d", row[0][4]) and row[1][0] - row[0][2] > 40:
        row = row[1:]
    while len(row) > 1 and len(re.sub(r"\W", "", row[-1][4])) < 2 and not re.search(r"\d", row[-1][4]) and row[-1][0] - row[-2][2] > 40:
        row = row[:-1]
    return row


def _columns(rows: list[list[tuple]], left: float, right: float) -> list[list]:
    """Lines in reading order: a treaty printed in two languages side by side is read one column at a time."""
    rows = sorted((r for r in rows if r), key=lambda r: sum(w[1] + w[3] for w in r) / len(r))
    middle = (left + right) / 2

    def halves(r: list[tuple]) -> tuple[list[tuple], list[tuple]] | None:
        a, b = [w for w in r if (w[0] + w[2]) / 2 < middle], [w for w in r if (w[0] + w[2]) / 2 >= middle]
        if (a and a[-1][2] > middle + 12) or (b and b[0][0] < middle - 12) or (a and b and b[0][0] - a[-1][2] < 7):
            return None
        return a, b

    out: list[list] = []
    run: list[tuple[list[tuple], list[tuple]]] = []
    for r in [*rows, None]:
        cut_ = halves(r) if r else None
        if cut_:
            run.append(cut_)
            continue
        if _is_two_columns(run):
            out += _as_lines([a for a, _ in run]) + _as_lines([b for _, b in run])
        else:
            out += _as_lines([a + b for a, b in run])
        run = []
        if r:
            out += _as_lines([r])
    return out


def _is_two_columns(run: list[tuple[list[tuple], list[tuple]]]) -> bool:
    """Many lines with a gap in the middle are two columns only if the right half starts at the same place in most:
    loosely set text has gaps there too."""
    starts = [b[0][0] for a, b in run if len(a) > 1 and len(b) > 1]
    if len(starts) < 8:
        return False
    if max(sum(abs(x - y) < 4 for y in starts) for x in starts) < 0.45 * len(starts):
        return False
    gutter = max(starts, key=lambda x: sum(abs(x - y) < 4 for y in starts)) - 3
    crossed = sum(any(w[0] < gutter - 1 and w[2] > gutter + 1 for w in a + b) or bool(b and b[0][0] < gutter - 4) for a, b in run)
    return crossed <= 0.1 * len(run)


def _head_mark(words: list[tuple]) -> list[tuple[float, int]]:
    """The act number in a running head, on either side of the page: "Nr. 28  46  27. mars 1987", "27. mars 1987  691  Nr. 92"."""
    for n in words:
        if re.fullmatch(r"\W*N[rt]\W*", n[4]) and any(_month(w[4]) for w in words):
            near = [w[4].replace("S", "5") for w in words if 0 <= w[0] - n[2] < 14 and abs(w[1] - n[1]) < 5]
            if near and _number(near[0]):
                return [(n[1], _number(near[0]))]
    return []


def _as_lines(rows: list[list[tuple]]) -> list[list]:
    out = [[round(ws[0][0], 1), round(sum((w[1] + w[3]) / 2 for w in ws) / len(ws), 1), round(max(w[2] for w in ws), 1),
            round(sorted(w[3] - w[1] for w in ws)[len(ws) // 2], 1), " ".join(w[4] for w in ws)] for ws in rows if ws]
    return sorted(out, key=lambda line: line[1])


def _noted_date(sheet: Sheet, y: float) -> tuple[int | None, int | None]:
    """Day and month from the margin beside an act's number."""
    return next(((d, m) for at, d, m in sheet.dates if -6 <= at - y < 40), (None, None))


def _dates(notes: list[list]) -> list[tuple[float, int, int]]:
    words = [(n[1], w) for n in notes for w in n[4].split()]
    return [(y, _number(d), _month(m)) for (y, d), (y2, m) in zip(words, words[1:]) if _month(m) and _number(d) and _number(d) <= 31 and y2 - y < 20]


def _margin_marks(notes: list[list]) -> list[tuple[float, int]]:
    """An act number in the margin has the act's date below it: "8 / 22. marz", "Nr. 14. / 20. / október"."""
    out = []
    for i, note in enumerate(notes):
        m = re.match(r"^\W*(?:N[rt]\W*)?([\dIlO|]{1,3})\W*$", note[4])
        below = " ".join(n[4] for n in notes[i + 1:i + 4] if n[1] - note[1] < 40)
        if m and not re.match(r"\W*N", note[4]) and re.match(r"\W*[^\W\d]{3,}", below):
            continue                    # the day of the date, "20. / október"
        if m and _number(m[1]) and any(_month(w) for w in below.split()) and not (out and note[1] - out[-1][0] < 12):
            out.append((note[1], _number(m[1])))
    return out


_DANISH = re.compile(r"\b(?:af|paa|som|den|ved|skal|eller|ikke|være|efter|Lov|til|det|for|med|har)\b", re.I)
_ICELANDIC = re.compile(r"\b(?:af|á|sem|og|við|skal|eða|ekki|eigi|að|er|lög|laga|til|það|fyrir|með|hefur|um|í)\b", re.I)


def is_danish(sheet: Sheet) -> bool:
    text = " ".join(line[4] for line in sheet.lines)
    danish = len(_DANISH.findall(text)) + 3 * len(re.findall(r"\b(?:paa|ikke|eller|Autoriseret|Oversættelse)\b", text))
    icelandic = len(_ICELANDIC.findall(text)) + text.count("ð") + text.count("þ")
    return danish > 5 and danish > icelandic


def number_sheets(sheets: list[Sheet]) -> list[int | None]:
    """The printed page number of every page, carried back to page 1 (or to the start of a volume's second part);
    None before that, where the title page and the tables of contents are."""
    numbers, sure = number_pages([s.head + s.lines[:1] for s in sheets], top=4, every=True)
    known = next((i for i in range(len(sheets)) if sure[i] and sum(sure[i:i + 6]) >= min(4, len(sheets) - i)), None)
    if known is None or not numbers[known]:
        return [None] * len(sheets)
    one = known - numbers[known] + 1
    return [n if i >= known else i - one + 1 if i >= one else None for i, n in enumerate(numbers)]


# ── cutting ──────────────────────────────────────────────────────────────────

_TYPE_LINE = re.compile(r"^\W*(?!L[öo]g\s+þessi)(?:L\s?[ÖOóöo0]\s?G|" + _KIND_WORDS + r"|[A-ZÁÉÍÓÚÝÞÆÖ ]{6,}L[ÖO]G)\b")
_CAPITAL_HEADING = re.compile(r"\W{0,3}(?:L\s?[ÖOÓ0]O?\s?G|[A-ZÁÅÐÉÍÓÚÝÞÆÖØ]{4,}\s?L[ÖOÓ0]O?G|AUGL[ÝYÍI]SING|FORSETABR[ÉE]F|FORSETA[ÚU]RSKUR[ÐD]UR|TILSKIPUN)\W{0,3}(\s\w{1,2})?")


_ONLY_KIND = re.compile(r"(?:bradabirgda)?log(?:um)?.{0,2}|(?:auglysing|tilskipun)(?:um)?.{0,2}")


def _likeness(lines: list[list], i: int, title: str, enough: float = 0.0) -> float:
    """How well the lines from i on read like the title in the table of contents, 0–1."""
    want = _plain(title)
    if _ONLY_KIND.fullmatch(want):                  # the index as read has lost the rest: that is how they all begin
        return 0.0
    have = ""
    for line in lines[i:i + 8]:
        have += _plain(line[4])
        if len(have) >= len(want):
            break
    n = min(len(want), max(len(have), 12))
    return _ratio(want[:n], have[:n], enough) if want else 0.0


def _find_start(sheet: Sheet, entry: Entry, taken: Iterable[int] = ()) -> tuple[int, float] | None:
    """The line where the act begins, and how sure that is: its title there, and its number by it."""
    best = None
    for i, line in enumerate(sheet.lines):
        if i in taken or i - 1 in taken:            # another act's heading, "LÖG" and "um …"
            continue
        near = any(nr == entry.nr and abs(y - line[1]) < 30 for y, nr in sheet.marks)
        like = _likeness(sheet.lines, i, entry.title)
        kind = bool(_TYPE_LINE.match(line[4]))
        score = like + 0.3 * near + 0.15 * kind
        if (like >= 0.6 or (near and kind)) and (best is None or score > best[1] + 0.02):
            best = (i, score)
    if best and not _TYPE_LINE.match(sheet.lines[best[0]][4]):          # specks, or the end of the act before
        best = next(((i, best[1]) for i in range(best[0] + 1, min(best[0] + 3, len(sheet.lines))) if _CAPITAL_HEADING.fullmatch(sheet.lines[i][4])), best)
    return best


def _is_heading_of_next(text: str) -> bool:
    """The number and date set above the next act in the middle of a page, "144 14. mars 1989", "19. september. Nr. 155."."""
    words = [w for w in text.split() if re.search(r"\w", w)]
    dated, marked = any(_month(w) for w in words), any(re.fullmatch(r"\W*N[rt]\W*", w) or re.match(r"\W*Nr\W*\d", w) for w in words)
    strange = sum(not _is_note(w) and not re.fullmatch(r"\W*[ö\d]{1,3}\W*", w) for w in words)
    return bool(words) and ((dated and strange == 0 and len(words) > 3) or (marked and strange <= (len(words) > 4) and len(words) > 1))


def cut(pages: dict[int, Sheet], entries: list[Entry], *, fill: bool = False, by_hand: dict[int, tuple[int, float]] | None = None) -> list[Act]:
    """Every act's lines: from its own beginning to the beginning of the next act in the volume.

    An act that is not where the index says is looked for between its neighbours. With `fill`, acts the index has
    lost are found by the number in the margin or running head, up to the highest number the index has plus ten.
    `by_hand`: printed page and height where an act begins, for headings the scanner missed altogether."""
    order = sorted(n for n in pages if not is_danish(pages[n]))
    there = set(order)
    index = {e.nr: e for e in entries}
    starts: dict[int, tuple[int, int]] = {}             # act number → (printed page, line)
    problems: dict[int, list[str]] = {e.nr: [f"númerið las {e.read} í yfirlitinu, sett {e.nr} eftir röðinni"] if e.read else [] for e in entries}
    lost = []
    for e in entries:
        near = [p for p in ((e.first, e.first + 1, e.first - 1) if e.first else ()) if p in there]
        places = [(f[1] - 0.1 * (p != e.first), (p, f[0])) for p in near if (f := _find_start(pages[p], e))]
        best = max(places, key=lambda c: c[0], default=None)
        if best and best[1] in starts.values():     # two acts of one name: each has its own place, if there are two
            others = [(f[1] - 0.1 * (p != e.first), (p, f[0])) for p in near if (f := _find_start(pages[p], e, [i for q, i in starts.values() if q == p]))]
            best = max([c for c in others if c[0] > best[0] - 0.5 and c[0] >= 0.85], key=lambda c: c[0], default=best)
        if best:
            starts[e.nr] = best[1]
        else:
            lost.append(e)
    kinds = [(p, i) for p in order for i, line in enumerate(pages[p].lines) if _TYPE_LINE.match(line[4])] if lost else []
    for e in entries:                               # acts of one name near each other stand in the order of their numbers
        alike = [x.nr for x in entries if x.nr in starts and x.first and x.first == e.first and _plain(x.title) == _plain(e.title)]
        if len(alike) > 1:
            starts |= dict(zip(sorted(alike), sorted(starts[nr] for nr in alike)))
    clear = []
    for e in lost:
        for p, i in kinds:
            y = pages[p].lines[i][1]
            beside = 0.3 * any(nr == e.nr and abs(at - y) < 30 for at, nr in pages[p].marks)
            like = _likeness(pages[p].lines, i, e.title, 0.85 - beside)
            if like >= 0.85 - beside:
                clear.append((like + beside, e.nr, (p, i)))
    for _, nr, at in sorted(clear, key=lambda c: (-c[0], c[1:])):           # a heading that reads like the title counts wherever it stands
        if nr not in starts and at not in starts.values():
            starts[nr] = at
    capitals = headings_in_capitals(pages, order) if lost else []
    for e in lost:
        if e.nr in starts:
            continue
        low = max((starts[n] for n in starts if n < e.nr), default=(0, 0))
        high = min((starts[n] for n in starts if n > e.nr and starts[n] > low), default=(10 ** 6, 0))
        best = None
        for p in order:
            if low[0] <= p <= high[0] and (f := _find_start(pages[p], e)) and (p, f[0]) not in starts.values() and (best is None or f[1] > best[1]):
                best = ((p, f[0]), f[1])
        above = next(((p, i) for p in order for y, nr in pages[p].marks if nr == e.nr and y > 60 for i, line in enumerate(pages[p].lines) if line[1] >= y - 5), None)
        # A number at the head of a page may be that of an act which began on the page before.
        free = [at for at in capitals if low < at < high and at not in starts.values()]
        if above and not any(_CAPITAL_HEADING.fullmatch(x[4]) or _PREAMBLE.search(x[4]) for x in pages[above[0]].lines[above[1]:above[1] + 4]):
            free = [at for at in free if at < above][-1:]
        if best and best[1] >= 0.8:
            starts[e.nr] = best[0]
        elif len(free) == 1:
            starts[e.nr] = free[0]
        elif above and above not in starts.values():
            starts[e.nr] = above                    # the heading cannot be read, but the number above it can
        else:
            problems[e.nr].append("upphaf laganna fannst ekki" + (f" (yfirlitið segir bls. {e.first})" if e.first else ""))
    if fill:
        starts = _from_the_heading(pages, starts)
    there_too = [at for at in _other_beginnings(pages, order, starts) if at not in starts.values()] if fill else []
    entries, starts, problems = _numbered_by_the_page(pages, order, entries, starts, there_too, problems)
    if fill:
        starts = _from_the_heading(pages, starts)
        for e in _unlisted(pages, order, {e.nr for e in entries}, set(starts.values())):
            entries = [*entries, e[0]]
            starts[e[0].nr] = e[1]
            problems[e[0].nr] = []
    placed = {nr: (p, next(i for i, line in enumerate(pages[p].lines) if line[1] >= y)) for nr, (p, y) in (by_hand or {}).items()}
    starts = {nr: at for nr, at in starts.items() if at not in placed.values()} | placed       # whatever was put there does not belong there
    for nr, (p, _) in placed.items():
        problems[nr] = []
        if not any(e.nr == nr for e in entries):
            entries = [*entries, index.get(nr) or Entry(nr, *(_noted(nr, pages[p], starts[nr][1]) or (None, None)), "", p, None)]
    acts = []
    begin = sorted(starts.values())
    for e in entries:
        act = Act(e, problems=problems[e.nr])
        acts.append(act)
        if e.nr not in starts:
            continue
        page, line = starts[e.nr]
        act.noted = _noted(e.nr, pages[page], line)
        after = next((s for s in begin if s > (page, line)), (order[-1] + 1, 0))
        for p in order:
            if page <= p <= after[0]:
                stop = after[1] if p == after[0] else None
                got = pages[p].lines[line if p == page else 0:stop]
                act.lines += [Line(p, *x) for x in got]
                if got:
                    act.columns[p] = (pages[p].left, pages[p].right)
        while len(act.lines) > 2 and _is_heading_of_next(act.lines[-1].text):
            act.lines.pop()
        reached = act.lines[-1].page if act.lines else page
        if e.first == page and e.last and not e.last - 1 <= reached <= e.last + 1:
            act.problems.append(f"nær til bls. {reached}, yfirlitið segir {e.last}")
    return acts


def _from_the_heading(pages: dict[int, Sheet], starts: dict[int, tuple[int, int]]) -> dict[int, tuple[int, int]]:
    """A line or two below the heading may have been taken for the beginning: "um friðun" and not the "LÖG" above it."""
    out = dict(starts)
    for nr, (p, i) in starts.items():
        up = next((j for j in range(i - 1, max(i - 5, -1), -1) if _CAPITAL_HEADING.fullmatch(pages[p].lines[j][4])), None)
        if not _TYPE_LINE.match(pages[p].lines[i][4]) and up is not None and not any((p, j) in out.values() for j in range(up, i)):
            out[nr] = (p, up)
    return out


def clip(sheets: list[Sheet], entry: Entry) -> Act:
    """One act out of the pages the gazette's website has cut from the volume for it: on the first of them the act
    before may end, and on the last the next one begin."""
    said = {(p, i): _likeness(sheet.lines, i, entry.title) for p, sheet in enumerate(sheets, 1) for i, line in enumerate(sheet.lines) if _CAPITAL_HEADING.fullmatch(line[4])}
    places = {(p, i): alike for (p, i), alike in said.items()
              if alike > 0.8 or abs((sheets[p - 1].lines[i][0] + sheets[p - 1].lines[i][2]) / 2 - (sheets[p - 1].left + sheets[p - 1].right) / 2) < 25}
    middle = {(p, i) for p, i in places if abs((sheets[p - 1].lines[i][0] + sheets[p - 1].lines[i][2]) / 2 - (sheets[p - 1].left + sheets[p - 1].right) / 2) < 25}
    others = {(p, i) for p, i in middle for y, nr in sheets[p - 1].marks if nr != entry.nr and abs(y - sheets[p - 1].lines[i][1]) < 30}
    others |= {at for at in headings_in_capitals(dict(enumerate(sheets, 1)), list(range(1, len(sheets) + 1)))}
    start = max((at for at in places if at[0] == 1), key=places.get, default=(1, 0))
    if places.get(start, 0.0) < 0.6:                # not on the first page: further on, or not there at all
        better = max(places, key=places.get, default=start)
        if places.get(better, 0.0) >= 0.6:
            start = better
        elif start in others:
            return Act(entry)
    end = min((at for at in others if at > start), default=(len(sheets) + 1, 0))
    act = Act(entry)
    for p, sheet in enumerate(sheets, 1):
        got = sheet.lines[start[1] if p == start[0] else 0:end[1] if p == end[0] else None] if start[0] <= p <= end[0] else []
        act.lines += [Line(p, *x) for x in got]
        if got:
            act.columns[p] = (sheet.left, sheet.right)
    return act


def _noted(nr: int, sheet: Sheet, line: int) -> tuple[int, int] | None:
    """Day and month in the margin or running head beside the act's number."""
    y = sheet.lines[line][1]
    beside = next(((d, m) for at, n in sheet.marks if n == nr and abs(at - y) < 30 for d, m in [_noted_date(sheet, at)] if d and m), None)
    return beside or min(((abs(at - y), (d, m)) for at, d, m in sheet.dates if abs(at - y) < 32), default=(0, None))[1]


def _day(word: str) -> int | None:
    n = _number(word.replace("S", "5"))
    return n - 50 if n and 80 <= n <= 81 else n if n and n <= 31 else None         # there is no 81 May: 31


def _date_of(act: Act, year: int) -> date | None:
    """Two of three places decide: the signature, the index and the margin. One against one, the signature does: it is
    set in the type of the text, where the scanner errs least."""
    signed = next(((day, _month(m[2]), int(m[3])) for line in act.lines if (m := _SIGNED_ON.search(_squash(line.text))) and _month(m[2])
                   and (day := _day(m[1]))), None)
    index = (act.entry.day, act.entry.month) if act.entry.day and act.entry.month else None
    said = [d for d in (signed and signed[:2], index, act.noted) if d]
    for day, month in sorted(said, key=lambda d: -said.count(d)):           # sorted keeps the order of the places
        # the last acts of a year are at times printed in the next year's volume
        when = year - 1 if signed == (day, month, (year - 1) % 10) and month >= 11 else year
        try:
            return date(when, month, day)
        except ValueError:
            continue
    return None


def headings_in_capitals(pages: dict[int, Sheet], order: list[int]) -> list[tuple[int, int]]:
    """Where an act begins by the look of the page: "LÖG", "GJALDÞROTALÖG" on a line of its own in the middle, and
    then the enacting words."""
    out = []
    for p in order:
        sheet = pages[p]
        for i, line in enumerate(sheet.lines):
            m = _CAPITAL_HEADING.fullmatch(line[4])
            if m and (m[1] or i < 2 or abs((line[0] + line[2]) / 2 - (sheet.left + sheet.right) / 2) < 25) \
                    and any(_PREAMBLE.search(x[4]) for x in sheet.lines[i + 1:i + 6]):
                out.append((p, i))
    return out


def _other_beginnings(pages: dict[int, Sheet], order: list[int], starts: dict[int, tuple[int, int]]) -> list[tuple[int, int]]:
    """Places that look like the beginning of an act besides the known ones: a heading in capitals with the enacting
    words, a heading with a number above it, and a heading where the running heads turn to another number for good."""
    known, named = set(starts.values()), {at: nr for nr, at in starts.items()}
    found = {*headings_in_capitals(pages, order)}
    for p in order:
        for y, _ in pages[p].marks:
            at = next((i for i, line in enumerate(pages[p].lines) if y - 5 < line[1] < y + 30), None)
            if at is not None and y > 60 and _CAPITAL_HEADING.fullmatch(pages[p].lines[at][4]):
                found.add((p, at))
    places = sorted({*known, *found})
    for k, (page, line) in enumerate(places):
        end = places[k + 1] if k + 1 < len(places) else (10 ** 6, 0)
        heads = [(p, pages[p].marks[0][1]) for p in order if page < p < end[0] and pages[p].marks]
        beside = [nr for y, nr in pages[page].marks if abs(y - pages[page].lines[line][1]) < 30]
        own = beside[:1] or [nr for _, nr in pages[page].marks[:1] if _opens(pages[page], line)]
        own = (own or [nr for _, nr in heads[:1]]) + ([named[page, line]] if (page, line) in named else [])
        turn = next((i for i in range(len(heads)) if all(m != nr and (_unlike(m, nr) > 0.5 or len({m for _, m in heads[i:]}) < 2 < len(heads) - i - 1)
                                                         for _, m in heads[i:] for nr in own)), None) if own else None
        if turn is None:
            continue
        p = heads[turn][0]                          # or a page before it that has no number at the top
        p, at = next(((q, i) for q in order if (heads[turn - 1][0] if turn else page) < q <= p for i, x in enumerate(pages[q].lines[:4]) if _CAPITAL_HEADING.fullmatch(x[4])), (p, None))
        if at is None and len(heads) - turn > 4:    # a long act, whose heading cannot be read
            at = 0
        if at is not None:
            found.add((p, at))
    return sorted(found - known)


def _numbered_by_the_page(pages: dict[int, Sheet], order: list[int], entries: list[Entry], starts: dict[int, tuple[int, int]], more: list[tuple[int, int]],
                          problems: dict[int, list[str]]) -> tuple[list[Entry], dict[int, tuple[int, int]], dict[int, list[str]]]:
    """Which number belongs to the act that begins at each place. The index says one; the margins and running heads of
    the act's own pages say another where the index, or the head, was misread. The numbers are chosen for the whole
    volume at once, so that as much of this agrees as possible. `more`: places where an act begins that the index does
    not know; they count only if their pages name a number."""
    by_nr = {e.nr: e for e in entries}
    listed: dict[tuple[int, int], list[int]] = {at: [] for at in [*starts.values(), *more]}
    for nr, at in starts.items():
        listed[at].append(nr)
    places = sorted(listed)
    top = max(by_nr, default=0) + 10
    seen = {at: [nr for nr in found if nr <= top] for at, found in _heads(pages, order, places).items()}
    given: dict[tuple[int, int], int] = {}
    for _ in range(2):
        chances = {}
        for i, at in enumerate(places):
            chance = {}
            for nr in {*listed[at], *seen[at]}:
                chance[nr] = seen[at].count(nr) + (0.9 if nr in listed[at] and by_nr[nr].read is None else 0.5 if nr in listed[at] else 0)
                if nr in listed[at]:
                    chance[nr] += 0.6 * sum(m != nr and _unlike(m, nr) < 0.5 for m in seen[at])
                before, after = given.get(places[i - 1]) if i else 0, given.get(places[i + 1]) if i + 1 < len(places) else None
                if before is not None and before < nr and (after is None or nr < after):
                    chance[nr] += 0.7
            chances[at] = chance
        given = _best_choice(chances)
    by_order = _between(places, given)
    given |= by_order
    out, begin, notes = [], {}, {}
    used: set[int] = set()
    for at, nr in given.items():
        page, line = at
        lines = pages[page].lines
        names = [n for n in dict.fromkeys([nr, *listed[at]]) if n in by_nr]
        alike = {n: _likeness(lines, line, by_nr[n].title) for n in names}
        best = max(names, key=lambda n: alike[n], default=None)
        if best is not None and (alike[best] >= 0.6 or best in listed[at]):
            used.add(best)
            e = by_nr[best]
        else:
            title, _ = _title_from([Line(page, *x) for x in lines[line:line + 14]], None)
            y = next((y for y, m in pages[page].marks if m == nr and abs(y - lines[line][1]) < 30), lines[line][1])
            if not title:
                continue
            e = Entry(nr, *_noted_date(pages[page], y), title, page, None)
        notes[nr] = [*([f"númerið sést ekki, sett {nr} eftir röðinni"] if at in by_order else []),
                     *([f"yfirlitið segir nr. {e.nr}, síðan sjálf nr. {nr}"] if e.nr != nr and at not in by_order else []), *(problems.get(nr, []) if e.nr == nr else [])]
        begin[nr] = at
        out.append(e._replace(nr=nr))
    for e in entries:
        if e.nr not in begin and e.nr not in used and e.nr not in starts:
            out.append(e)
            notes[e.nr] = problems[e.nr]
    rank = {e.nr: i for i, e in enumerate(entries)}
    return sorted(out, key=lambda e: rank.get(e.nr, len(rank) + e.nr)), begin, notes


def _between(places: list[tuple[int, int]], given: dict[tuple[int, int], int]) -> dict[tuple[int, int], int]:
    """Numbers for places that name none: only where as many are free between the neighbours as there are places."""
    out: dict[tuple[int, int], int] = {}
    used = set(given.values())
    run: list[tuple[int, int]] = []
    before = 0
    for at in places:
        if at not in given:
            run.append(at)
            continue
        free = [n for n in range(before + 1, given[at]) if n not in used]
        if run and len(free) == len(run):
            out |= dict(zip(run, free))
        run, before = [], given[at]
    return out


def _opens(sheet: Sheet, line: int) -> bool:
    """The act is the first thing on its page: the running head is its own."""
    return sum(not _is_dust(x[4]) for x in sheet.lines[:line]) < 2


def _heads(pages: dict[int, Sheet], order: list[int], places: list[tuple[int, int]]) -> dict[tuple[int, int], list[int]]:
    """For each place where an act begins, the act numbers beside it and at the top of the pages it runs over."""
    out: dict[tuple[int, int], list[int]] = {}
    for k, (page, line) in enumerate(places):
        last, stop = places[k + 1] if k + 1 < len(places) else (10 ** 6, 0)
        marks, y = pages[page].marks, pages[page].lines[line][1]
        out[page, line] = [nr for at, nr in marks if abs(at - y) < 30][:1] or ([marks[0][1]] if marks and marks[0][0] < y and _opens(pages[page], line) else [])
        for p in order:
            if page < p < last:
                out[page, line] += [nr for _, nr in pages[p].marks][:1]
            elif p == last and p > page and not _opens(pages[p], stop):
                out[page, line] += [nr for at, nr in pages[p].marks if at < pages[p].lines[stop][1] - 5][:1]
    return out


def _best_choice(chances: dict[tuple[int, int], dict[int, float]]) -> dict[tuple[int, int], int]:
    """One number for each place, no number twice, with the highest sum. Places that compete are few at a time."""
    chosen: dict[tuple[int, int], int] = {}
    left = {at: c for at, c in chances.items() if c}
    while left:
        group, numbers = [next(iter(left))], set(left[next(iter(left))])
        grown = True
        while grown:
            more = [at for at, c in left.items() if at not in group and numbers & c.keys()]
            grown = bool(more)
            group += more
            numbers |= {nr for at in more for nr in left[at]}
        group.sort(key=lambda at: -max(left[at].values()))
        best: tuple[float, dict] = (-1.0, {})
        rest = [0.0]
        for at in reversed(group):
            rest.insert(0, rest[0] + max(left[at].values()))
        tries = 0

        def choose(i: int, total: float, taken: dict) -> None:
            nonlocal best, tries
            tries += 1
            if total + rest[i] <= best[0] + 1e-9 or tries > 20_000:
                return
            if i == len(group):
                best = (total, dict(taken))
                return
            for nr, value in sorted(left[group[i]].items(), key=lambda x: -x[1]):
                if nr not in taken:
                    taken[nr] = group[i]
                    choose(i + 1, total + value, taken)
                    del taken[nr]
            choose(i + 1, total, taken)

        choose(0, 0.0, {})
        chosen |= {at: nr for nr, at in best[1].items()}
        for at in group:
            del left[at]
    return chosen


def _unlisted(pages: dict[int, Sheet], order: list[int], known: set[int], taken: set[tuple[int, int]]) -> list[tuple[Entry, tuple[int, int]]]:
    out: dict[int, tuple[Entry, tuple[int, int]]] = {}
    top = max(known, default=0) + 10
    for p in order:
        sheet = pages[p]
        for y, nr in sheet.marks:
            if nr in known or nr in out or nr > top:
                continue
            at = next((i for i, line in enumerate(sheet.lines) if (abs(line[1] - y) < 30 or y > 560) and line[1] < y + 30 and _TYPE_LINE.match(_mend(line[4]))
                       and (p, i) not in taken and line[0] > sheet.left + 25), None)
            if at is None or (p, at) in taken:
                continue
            title, _ = _title_from([Line(p, *x) for x in sheet.lines[at:at + 14]], None)
            if title:
                out[nr] = (Entry(nr, *_noted_date(sheet, y), title, p, None), (p, at))
    return list(out.values())


# ── one act ──────────────────────────────────────────────────────────────────

_AMENDS = re.compile(r"\b(?:breyting\w*|vi[ðd]auk\w+)\s+(?:á|a|vi[ðd])\b", re.I)


_KIND_STARTS = (("bradabirgda", "Bráðabirgðalög"), ("forsetaurskurdur", "Forsetaúrskurður"), ("urskurdurhandhafavalds", "Forsetaúrskurður"),
                ("forsetabref", "Forsetabréf"), ("auglysing", "Auglýsing"), ("konunglegtilskipun", "Tilskipun"), ("konungleg", "Auglýsing"), ("konungsurskurdur", "Konungsúrskurður"),
                ("konungsbr", "Konungsbréf"), ("opidbr", "Opið bréf"), ("rikisstjorabr", "Ríkisstjórabréf"), ("rikisstjoraurskurdur", "Ríkisstjóraúrskurður"),
                ("raduneytisbr", "Ráðuneytisbréf"), ("raduneytisurskurdur", "Ráðuneytisúrskurður"), ("tilskipun", "Tilskipun"), ("reglugerd", "Reglugerð"), ("reglugj", "Reglugerð"),
                ("reglur", "Reglur"), ("stjornarskra", "Lög"), ("thingsalyktun", "Þingsályktun"), ("samthykkt", "Samþykkt"))
_FIRST_WORDS = {_plain(w): w for w in ("Auglýsing", "Bráðabirgðalög", "Forsetabréf", "Forsetaúrskurður", "Tilskipun", "Reglugerð", "Þingsályktun", "Fjárlög", "Fjáraukalög")}


def _known_kind(title: str) -> str | None:
    t = _plain(title)
    for start, kind in _KIND_STARTS:
        if t.startswith(start):
            return kind
    if re.match(r"(?:[\w-]+ og |almenn )?\w*l[öo]g\b", title, re.I):
        return "Breytingalög" if _AMENDS.search(title) else "Lög"
    return None


def _put_right(title: str) -> str:
    """The first word says what the act is, and is set in large type the scanner often misses by a letter:
    "Tög um grunnskóla", "Anglýsing", "Hafnarloög". A date, a number and the sheet's mark before it go."""
    title = re.sub(r"^\W*(?:Stj[óo]rnart[íi][ðd]indi\W+\d{4}\W+A\W+\d+\W+(?:\d+\W+)?|\d{1,2}\W+[^\W\d]{3,9}\W+[12]\d{3}\W+)(?=[^\W\d]{4,})", "", title)
    title = re.sub(r"^([^\W\d]{6,})\s+Nr\W{0,3}\d+\s+(?=um\b)", r"\1 ", title)
    title = re.sub(r"^L[öo]gum(breyting|vi[ðd]auk[ai])[áa]?(l[öo]g(?:um)?)?\b(?: um breyting\w* [áa] l[öo]gum\b)?", r"Lög um \1 á lögum", unicodedata.normalize("NFC", title))
    first, space, rest = title.partition(" ")
    if re.fullmatch(r"[TLÞFHÍ][öóøoåéæ][gsðq]", first, re.I) and rest.startswith("um "):
        first = "Lög"
    elif _plain(first) in _FIRST_WORDS:
        first = _FIRST_WORDS[_plain(first)]
    elif re.fullmatch(r"(?:b?radabirgdal|bradabir\w{0,3}al)\w{1,3}", _plain(first)):
        first = "Bráðabirgðalög"
    elif _known_kind(title) is None:
        if re.fullmatch(r"A\w{2,4}l[ýyí]sin\w", first):
            first = "Auglýsing"
        elif near := get_close_matches(_plain(first), _FIRST_WORDS, 1, 0.8):
            first = _FIRST_WORDS[near[0]]
    if len(first) > 5:
        first = re.sub(r"l(?:oö|oó|öo|öö|å|ó|o|ö)[gsd]g?$", "lög", first)
    for wrong, right in _RECURRING:
        rest = wrong.sub(right, rest)
    return first + space + rest


# What is misread again and again in the headings of 1930–1944: "S. sept.", "um um", "á Íslenzkum skipum", "á 1. nr. 50" (l. = lögum).
_RECURRING = [(re.compile(r"\bS(?=\. (?:" + "|".join(_MONTHS) + r"))"), "8"), (re.compile(r"\bum um\b"), "um"), (re.compile(r"(?<=[Vv]iðauka )Í(?= við\b)"), "I"),
              (re.compile(r"(?<=[\wáéíóúýþæöð,] )Í(?=slenzk[aiur]|\s)"), "í"), (re.compile(r"(?<=[áð] )1(?=\. nr\b)"), "l")]


def kind_of(title: str) -> str:
    return _known_kind(_put_right(title)) or "Annað"


_NOTICE = re.compile(r"^(?:forsetabref|bref|auglysing|konungsbr|konungleg|opidbr|opi\w+br|rikisstjorabr|raduneytisbr)")
# "þinglausnir" is read "binglausnir", "Alþingis" "Albingis" and "Alpingis".
_PARLIAMENT_OR_ABSENCE = re.compile(
    r"(?:th|b|p)ings?(?:laus|rof|setning|kosning|upps|uy|slit|frest)|(?:th|b|p)ingiskosning|landskjorinna|fundartima|setturrikisstj|"
    r"setningual|setningal|rofidal|kosningartilal|frestuna?(?:fundum)?al(?:th|b|p)ing|fundumal(?:th|b|p)ing|"
    r"al(?:th|b|p)ing\w*?(?:komasaman|saman|samenk|sett|fresta|slit|rofid|lenging|stefn|framhaldsfund)|stefnirsaman|"
    r"kom(?:inn|in|idh?)(?:heim|urutanfor)|fj(?:a|ae)rv(?:eru|ist)|rikisstjorns\w{1,5}falin|teki[nd]\w{0,3}vid")


def left_out(title: str) -> bool:
    """Budgets, and notices that Alþingi is called, elected or dissolved, or that the head of state is away."""
    t = _plain(_put_right(title))
    return bool(re.match(r"\w{0,2}fj(?:ar|a(?=auka))(?:auka)?[li]og", t) or (_NOTICE.match(t) and _PARLIAMENT_OR_ABSENCE.search(t)))


_PREAMBLE = re.compile(r"^\W*(?:fors\w{1,4}\s+[íi]s\w+|handhafar\s+valds|r[áa][ðd]uneyti\s+[íi]slands,?\s+handhafi|r[íi]kisstj[óo]ri|\w{3,6}ss\s?t\w{3,6}\s+[íi]s\w{3,6}\W*$|\w{3,6}st[zj]\w{3,5}\s+[íi]s\w{3,6}\W*$|v\s?j?[eé]r\s+(?:[cg]hrist[ij]an|kristj[áa]n|fri[ðd]rik)|j?er\s+christian|"
                       r"[gf][ij][öo]r\w*\s+kun\s?[nu]|[ée]g\s+hefi|jeg\s)|(?-i:\bF)ors\w{1,4}[ir1]\s+(?-i:[ÍI])s\w{3,6}\W*$|(?:\bV?\s?[ji]?\s?[eé]r\s+)?[cg][hb]rist\w{2,5}\s+hi\w+|gu[ðd]s\s+n", re.I)
# "7. gr.", also misread: "ð. gr.", "TA. gr.", "Í. er.", "4. gr. i", or the number lost altogether.
_ARTICLE = re.compile(r"^(?:\W{0,2}|[^\s]{1,3}\W{1,3}|\W?\w\s\w{1,2}\W{1,2})\s?(?:g?gr|gv|gt|g1|ger|grein|or gr|er)\W{0,3}(?:\s?[iíÍIj]\W{0,2})?$")
_CHAPTER = re.compile(r"^\W{0,2}(?:([IVXLl1]{1,7})\W{0,2}\s*(?:KAFL\w+|[Kk]afl\w+)?|(\d{1,2})\W{0,2}\s*(?:KAFL\w+|[Kk]afl\w+))\W*(.*)$")
_SIGNED = re.compile(r"^\W*(?:Gj[öoø]r[tl]|Gert|Gefi[ðd]|Gj[öo]r[ðd])\b.{0,60}\b1[789]\d\d|^\W*(?:Gj[öoø]r[tl]|Gefi[ðd])\s+[íiáaå]\s", re.I)
_PLACES = r"(?:Reykjav|Bessast|Sta[ðd]arst|Am[^\W\d]{2,4}b|Sorg|[CG]hr|Marsel|Fredensb|Skag|Esbj|[ÞB]ingv)\w*"        # where the head of state signs
_SIGNED_ON = re.compile(r"^\W*(?:(?:Gj[öoø]r[tlðd]|Gert|Gefi[ðd]|Rita[ðd])(?:\s+(?:[íiáaåd]|a[ðd])\s+" + _PLACES + r")?|(?:[íÍ]\s)?[^\W\d]*r[áa][ðd]uneyti\w*|"
                        r"(?:[íÍ]\s)?R[íi]kisstj[óo]rn\s+[ÍI]slands|(?:Reykjav[íi]k|Bessast\w+))\W{1,4}(?:hinn\s+)?([\dSIlO|]{1,2})\W{1,3}([^\W\d]{3,9})\W{1,3}1[89]\d(\d)\W*$", re.I)
_PROVISIONAL = re.compile(r"^\W*[ÁA]kv[æa][ðd]i\s+til\s+br[áa][ðd]abirg[ðd]a\W*$", re.I)
# "a. ", "2) ", but not "2. gr. laganna" or "1. janúar".
_TERM = re.compile(r"[^.;:\n]{2,40}:")      # "Akbraut:", a term whose definition follows in the next line
_ITEM = re.compile(r"^(?:\d{1,2}|[a-zá-ö]|[IVX]{1,4})[.)]\s(?!\W?(?:m?gr\b|m[áa]ls|t[öo]l|kafl|li[ðd]|jan|feb|mar[sz]|apr|ma[íi]\b|j[úu][nl]|[áa]g|sept|okt|n[óo]v|des))")


def _heads_article(text: str) -> bool:
    return bool(_ARTICLE.match(text)) and re.sub(r"\W", "", text) not in ("er", "gr", "gt")


def _is_dust(text: str) -> bool:
    return not re.search(r"\w{2}|\d", text) or bool(re.fullmatch(r"\W*\d{1,3}\W*", text))


def _title_from(lines: list[Line], index: str | None) -> tuple[str, int]:
    """The heading as printed ("LÖG / um skógrækt.") and the number of lines it takes. Where neither the enacting
    words nor a first article follow, it ends with the line whose full stop comes when all of the index title is read."""
    parts: list[str] = []
    want = len(_plain(index)) if index else 0
    for i, line in enumerate(lines[:16]):
        t = _squash(line.text)
        said = _PREAMBLE.search(t)
        if said and said.start() > 4 and i < 14:                    # "Vaxtalög. ForseTr ÍsLanDs" on one line
            return _as_title([*parts, t[:said.start()]], index), i + 1
        if said or _heads_article(t) or (i and _CHAPTER.match(t) and "KAFL" in t.upper()):
            return _as_title(parts, index), i
        if not _is_dust(t):
            parts.append(t)
        have = len(_plain("".join(parts)))
        if len(parts) > 1 and t.endswith(".") and not t.endswith(" nr.") and (have >= 0.85 * want if index else True):
            follows = _squash(lines[i + 1].text) if i + 1 < len(lines) else ""
            if not follows[:1].islower() and not _PREAMBLE.search(follows) and not _heads_article(follows):
                return _as_title(parts, index), i + 1
    return (_as_title(parts[:2], index), 2) if index is None and len(parts) > 1 else ("", 0)


_FILLER = re.compile(r"[\s.,]*(?:\b[cdenrsa0]{0,3}?([cdenrsa0])\1{2}\w*|\b(?=\w*e\w*e\w*e)[acdelnorsu]{10,}\b).*$", re.I)


def _mend(title: str) -> str:
    """Large ornate letters are read badly: "Log", "L þó og un þingsköp", a speck before "Fjárlög". The dotted line
    before the page number comes out as "dddeeeseen", ornaments between the lines as ". La .. Le"."""
    title = _FILLER.sub("", title)
    title = re.sub(r"^(\w+ um)\s(?=(?:\W*\w{1,3}\b){0,2}\s[„\"'*|.])(?:\W*\w{1,3}\b){1,5}\W*?\s+um\s", r"\1 ", title)
    title = re.sub(r"(?<=\d\. )(" + "|".join(_MONTH_NAMES) + r")\b", lambda m: _MONTH_NAMES[m[0]], title)
    title = re.sub(r"^(\w+ um) \.\s(?:[^\w\s]+\s*|\w{1,3}\b\W*?\s*){1,14}?\bum\s", r"\1 ", title)
    title = re.sub(r"^\W*L[oóåø0]g\b", "Lög", title)
    title = re.sub(r"^(?:\W*\w{1,3}\W+){1,2}(?=" + _KIND_WORDS + r"\b)", "", title)
    if not re.match(r"\W*" + _KIND_WORDS + r"\b", title):
        title = re.sub(r"^(?:\w{1,3}\W+){0,2}L\b.{0,8}?\bu[mn]\s", "Lög um ", title)
    return _put_right(title)


_MONTH_NAMES = {"mai": "maí", "april": "apríl", "juni": "júní", "juli": "júlí", "januar": "janúar", "februar": "febrúar", "oktober": "október", "november": "nóvember"}


_BIN = Bin()


def _is_word(word: str) -> bool:
    return word.isalpha() and len(word) > 2 and bool(_BIN.lookup(word)[1] or _BIN.lookup(word.lower())[1])


def _no_ring(text: str) -> str:
    """Some volumes were read as if they were Danish: "å" for "á". Lines that are Danish or Swedish stay."""
    if "å" not in text and "Å" not in text:
        return text
    better = text.replace("å", "á").replace("Å", "Á")
    words = re.findall(r"[^\W\d_]{3,}", better)
    return better if sum(map(_is_word, words)) >= 0.7 * len(words) else text


def _with_index(title: str, index: str) -> str:
    """The heading and the table of contents carry the same name, read from different print. A word no dictionary has
    is taken from the index when it has a near one that is a word, and specks before the name go when the index has none."""
    words, others = title.split(), index.split()
    out: list[str] = []
    for tag, a, b, c, d in SequenceMatcher(None, [_plain(w) or w for w in words], [_plain(w) or w for w in others], autojunk=False).get_opcodes():
        mine, theirs = words[a:b], others[c:d]
        if tag == "delete" and a <= 2 and not any(_is_word(re.sub(r"\W", "", w)) and len(w) > 4 for w in mine):
            if "um" in mine and words[b:b + 1] != ["um"]:       # it is the index that has lost its "um"
                out.append("um")
            continue
        if tag == "replace" and a <= 2 and theirs == ["um"] and all(len(w) < 4 for w in mine):
            mine = theirs
        if tag in ("replace", "equal") and len(mine) == len(theirs):
            for i, (m, t) in enumerate(zip(mine, theirs)):
                m_, t_ = re.sub(r"\W", "", m), re.sub(r"\W", "", t)
                if len(m_) > 2 and m_.isalpha() and not (m_.isupper() and len(m_) < 5) and abs(len(m_) - len(t_)) < 2 \
                        and not _is_word(m_) and _is_word(t_) and SequenceMatcher(None, _plain(m_), _plain(t_), autojunk=False).ratio() > 0.7:
                    mine[i] = m.replace(m_, t_)
        out += mine
    return " ".join(out)


def _as_title(parts: list[str], index: str | None) -> str:
    text = ""
    for p in parts:
        text = _join(text, p)
    text = re.sub(r"^\W*L\s?[ÖOÓ0o]\s?G\b", "Lög", text)
    kind = re.match(r"\w+", index or "")
    if kind and _plain(text[:len(kind[0]) + 1]) != _plain(kind[0]) and not re.match(r"AUGL[ÝY]SING\b", text) and (um := re.search(r"\bum\b", text[:30])) and re.search(r"^\w+\s+um\b", index):
        text = f"{kind[0]} {text[um.start():]}"                     # ornate letters: "N Ha L 6 g um ritsíma"
    text = _mend(text)
    if re.match(r"Lög\s+um\b", index or "") and re.match(r"Lög\s+(?!um\b)", text):
        text = _mend("Lög um " + text[3:].strip())                  # a small "um" between the two lines of the heading
    first, _, rest = text.partition(" ")
    if first.isupper() and len(first) > 3:
        first = first.capitalize()
        rest = re.sub(r"^(?:[A-ZÁÐÉÍÓÚÝÞÆÖ-]{2,}\b\s*)+", lambda m: m[0].lower(), rest)
    return re.sub(r"[\s.,]+$", "", _put_right(f"{first} {rest}".strip()))


def _is_foot(line: Line, title: str) -> bool:
    """"Nr. 14. Lög 20. október um fyrning skulda …": the act's name again at the foot of the page (before 1918)."""
    m = re.search(r"\b\w{2,20}\s+\d{1,2}\W{0,2}\s?(?:[jfmásond]\w+)\W?\s+(um\b.*)$", line.text, re.I)
    if line.y < 560 or not m:
        return False
    want, have = _plain(re.sub(r"^.*?\bum\b", "um", title)), _plain(m[1])
    return len(have) > 5 and SequenceMatcher(None, want[:len(have)], have, autojunk=False).ratio() > 0.75


def _lines_from(lines: list[Line], words: str) -> list[Line]:
    """The lines from the one that begins with these words; all of them if none does."""
    return lines[next((i for i, line in enumerate(lines) if re.match(r"\W*" + words, _squash(line.text), re.I)), 0):]


def read_act(act: Act, year: int) -> Reading:
    problems = list(act.problems)
    title, k = _title_from(act.lines, act.entry.title)
    alike = SequenceMatcher(None, _plain(title), _plain(act.entry.title), autojunk=False).ratio() if title else 0.0
    if alike < 0.6 or (alike < 0.8 and len(title) < 0.8 * len(act.entry.title)):
        if act.lines and alike < 0.6:
            problems.append(f"fyrirsögnin las ekki eins og yfirlitið: {title[:80]!r}")
        title = _mend(act.entry.title)
    elif title:
        title = _put_right(_with_index(title, act.entry.title))
    title = re.sub(r"\blág(?= nr\b)", "lög", _no_ring(title))
    lines = [line for line in act.lines[k:] if not _is_foot(line, act.entry.title)]
    preamble: list[str] = []
    if len(lines) > 1 and _PREAMBLE.search(_squash(lines[1].text)) and not re.search(r"[^\W\d_]{4}", lines[0].text):
        lines = lines[1:]                           # specks between the title and the enacting words
    all_lines = lines
    while lines:
        t = _squash(lines[0].text)
        if _ARTICLE.match(t) or (preamble and re.search(r"(?:samþ\w+|samb?ykki)\s+\S+\W*$|:\W*$", preamble[-1])) or len(preamble) > 9 \
                or not (preamble or _PREAMBLE.search(t)):
            break
        preamble.append(t)
        lines = lines[1:]
    said = " ".join(preamble)
    if re.search(r"hrist[ij]an\s", said[:20]):      # the king's titles, three lines of them, are no reasons
        said = re.sub(r"^.*?(?=[gf][ij][öo]r\w*\s+kun\s?[nu])", "", said, flags=re.I)
        all_lines = _lines_from(all_lines, r"[gf][ij][öo]r\w*\s+kun\s?[nu]")
    if len(said) > 250:                             # not only the enacting words, but the reasons for a provisional act
        preamble, lines = [], all_lines
    blocks, pages_at, more = _to_blocks(lines, act.columns)
    problems += more
    provisions, body = build(blocks)
    kind = kind_of(title)
    if kind == "Annað" and re.search(r"\bfalli\w+\s+[áa]\s+l[öo]g", " ".join(preamble)):          # the heading is lost, the enacting words are not
        title = "Lög um " + re.sub(r"^(?:\S{1,3}\s+)?um\s+", "", title)
        kind = kind_of(title)
    when = _date_of(act, year)
    if when is None:
        problems.append("dagsetning fannst ekki")
    return Reading(title, kind, when, provisions, body, " ".join(preamble) or None, _offsets(body, pages_at), problems)


def _to_blocks(lines: list[Line], columns: dict[int, tuple[float, float]]) -> tuple[list[dict], list[tuple[int, str]], list[str]]:
    """Lines → the blocks reglugerd_parser.build takes. Also the text each page opens with, and any problems."""
    blocks: list[dict] = []
    opens: list[tuple[int, str]] = []
    waiting: list[str] = []             # centred lines before an article's number: its title
    signed, page = False, None
    prev: Line | None = None

    def flush(text: bool = False) -> None:
        above = blocks[-1] if blocks else {}
        if text and waiting and above.get("num") and not above.get("title") and re.match(r"[^\W\d_]", waiting[0]) and re.search(r"[.?!)]$|.{12}[^:]$", waiting[-1]):
            above["title"] = " ".join(waiting)              # its name stands below the number
            waiting.clear()
        for h in waiting:
            blocks.append({"kind": "heading", "text": h})
        waiting.clear()

    number, guessed, problems = _article_numbers(lines, columns)
    indent = _indent(lines, columns, number)
    for at, line in enumerate(lines):
        t = _no_ring(_squash(line.text))
        left, right = columns.get(line.page, (line.x0, line.x1))
        first_clause = re.fullmatch(r"[Il1]\W{0,2}", t) and line.x0 > columns.get(line.page, (line.x0,))[0] + 25 and blocks and blocks[-1].get("provisional")
        if _is_dust(t) and not first_clause:
            continue
        if line.page != page:
            page = line.page
            opens.append((page, t))
        if at in guessed:
            flush()
            blocks.append({"kind": "article", "num": guessed[at]})
            prev = None
        centred = line.x0 > left + 25 and line.x1 < right - 25 and abs((line.x0 + line.x1) / 2 - (left + right) / 2) < 22
        if signed or _SIGNED.match(t):
            if not signed:
                flush()
            signed = True
            blocks.append({"kind": "sig", "text": t})
            continue
        if at in number:
            if waiting and waiting[0].startswith("Breyting") and blocks and blocks[-1]["kind"] == "chapter":      # what the chapter amends
                blocks[-1]["title"] = " ".join([blocks[-1]["title"], *waiting]).strip()
                waiting.clear()
            blocks.append({"kind": "article", "num": number[at], **({"title": " ".join(waiting)} if waiting else {})})
            waiting.clear()
            prev = None
            continue
        if _PROVISIONAL.match(t) and line.x0 > left + 15:
            flush()
            blocks.append({"kind": "article", "num": None, "provisional": True, "label": t})
            prev = None
            continue
        if first_clause:
            blocks.append({"kind": "chapter", "label": "I.", "title": ""})
            prev = None
            continue
        c = _CHAPTER.match(t)
        if centred and c and (c[3].isupper() or not c[3]):
            flush()
            blocks.append({"kind": "chapter", "label": re.sub(r"l", "I", t[:len(t) - len(c[3])]).strip(), "title": c[3]})
            prev = None
            continue
        if centred and blocks and blocks[-1]["kind"] == "chapter" and not blocks[-1]["title"]:
            blocks[-1]["title"] = t
            continue
        if centred and waiting and t[:1].islower() and not waiting[-1].endswith((".", ":")):
            waiting[-1] += " " + t                         # the heading goes on
            continue
        if centred and len(t) < 90 and not t[:1].islower() and (prev is None or prev.x1 < right - 12 or prev.text.rstrip().endswith((".", ":"))):
            if blocks and blocks[-1]["kind"] == "text" and blocks[-1]["text"].endswith("svo:") and not waiting:
                blocks[-1]["text"] += "\n" + t             # "Fyrirsögn VI. kafla laganna orðist svo:"
            else:
                waiting.append(t)
            continue
        flush(text=True)
        last = blocks[-1] if blocks and blocks[-1]["kind"] == "text" else None
        ended = prev is not None and (prev.x1 < right - 12 or prev.x0 < line.x0 - 5 or prev.page != line.page)
        begins = ended and not t[:1].islower() and (abs(line.x0 - left - indent) < 6 if indent else left + 9 < line.x0 < left + 45)
        listed = last is not None and "\n" in last["text"]
        if last is None or prev is None:
            blocks.append({"kind": "text", "text": t})
        elif _ITEM.match(t) and not _ITEM.match(last["text"]):
            last["text"] += "\n" + t
        elif begins and not _TERM.fullmatch(last["text"]) and (not listed or prev.text.rstrip().endswith((".", ";", ":", "?"))):
            blocks.append({"kind": "text", "text": t})
        else:
            head, _, tail = last["text"].rpartition("\n")
            last["text"] = (head + "\n" if head else "") + _join(tail, t)
        prev = line
    flush()
    return _in_place(_signature_last(blocks)), opens, problems


def _signature_last(blocks: list[dict]) -> list[dict]:
    """A ministry's name and date in the middle of the line at the very end, with one name under it or none, is not a
    heading, which build would drop when nothing follows it, but the signature."""
    end = len(blocks)
    while end and blocks[end - 1]["kind"] == "heading":
        end -= 1
    signed = next((i for i in range(end, len(blocks)) if _SIGNED_ON.match(blocks[i]["text"])), None)
    return blocks if signed is None else [*blocks[:signed], *({**b, "kind": "sig"} for b in blocks[signed:])]


def _in_place(blocks: list[dict]) -> list[dict]:
    """reglugerd_parser.build puts text that belongs to no article first. The numbered clauses after "Ákvæði til
    bráðabirgða", and the text of a chapter without articles, get a heading of their own instead, and so keep their place."""
    out: list[dict] = []
    provisional: str | None = None
    chapter: dict | None = None         # the last block was this chapter
    for b in blocks:
        if b["kind"] == "article":
            provisional = b["label"].strip(" .:") if b.get("provisional") else None
        elif b["kind"] == "chapter" and provisional and not b["title"]:
            if out[-1]["kind"] == "article":            # "Ákvæði til bráðabirgða" itself has no text
                out.pop()
            b = {"kind": "article", "num": None, "provisional": True, "label": f"{provisional} {b['label']}"}
        elif b["kind"] in ("text", "heading") and chapter:
            out[-1] = {"kind": "article", "num": None, "label": " ".join(x for x in (chapter["label"], chapter["title"]) if x)}
        chapter = b if b["kind"] == "chapter" else None
        out.append(b)
    return out


_CONFUSED = [set(p) for p in ("17", "59", "38", "06", "09", "56", "69", "41", "27", "89", "39", "14")]


def _misread(read: int, meant: int) -> float:
    """What it costs to say that a number was misread: little for the scanner's usual mistakes (1 for 7, 9 for 5,
    3 for 8), more for one other digit wrong or lost, most for another number altogether."""
    a, b = str(read), str(meant)
    if len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1:
        return 0.4 if all(x == y or {x, y} in _CONFUSED for x, y in zip(a, b)) else 0.9
    return 1.2 if len(a) < len(b) and (b.startswith(a) or b.endswith(a)) else 2.5


def settle(read: list[int | None]) -> list[int | None]:
    """The numbers of an act's articles from what was read off their headings (None: unreadable), or None for a
    heading that is no article of this act. The cheapest rising order wins: a number read as it should be costs
    nothing, a misreading a little, a missing article and a heading left out more."""
    top = max([n for n in read if n and n <= len(read) * 3 + 30], default=0) + len(read) + 1
    best = [0.0] + [float("inf")] * top             # best[v]: the cheapest so far with v the last number used
    back: list[list[tuple[int, bool]]] = []
    for n in read:
        now, step = [], []
        for v in range(top + 1):
            cost, came = best[v] + 1.5, (v, False)
            if v:
                fits = 0.0 if n == v else 0.6 if n is None else _misread(n, v)
                for u in range(max(0, v - 60), v):
                    c = best[u] + fits + _gap(v - u - 1)
                    if c < cost:
                        cost, came = c, (u, True)
            now.append(cost)
            step.append(came)
        best = now
        back.append(step)
    v = min(range(top + 1), key=best.__getitem__)
    out: list[int | None] = []
    for step in reversed(back):
        u, used = step[v]
        out.append(v if used else None)
        v = u
    return out[::-1]


def _gap(missing: int) -> float:
    return min(0.8 * missing, 2.4 + 0.02 * missing)


def _article_numbers(lines: list[Line], columns: dict[int, tuple[float, float]]) -> tuple[dict[int, int], dict[int, int], list[str]]:
    """Line index → article number, for the centred lines that head an article; the same for headings the scanner left out, by the line that follows; and any problems."""
    at, read = [], []
    for i, line in enumerate(lines):
        t = _squash(line.text)
        left, right = columns.get(line.page, (line.x0, line.x1))
        if _ARTICLE.match(t) and line.x0 > left + 25 and abs((line.x0 + line.x1) / 2 - (left + right) / 2) < 40:
            said = re.match(r"\W*([\dIlOoS|]+)\W*\s?g", t)
            at.append(i)
            read.append(_number(said[1].replace("S", "5")) if said else None)
    numbers = settle(read) if len(read) <= 400 else read
    number = {i: n for i, n in zip(at, numbers) if n}
    guessed = _by_gaps(lines, columns, number)
    got = {*number.values(), *guessed.values()}
    problems = []
    if gone := [n for n in range(1, max(got, default=0)) if n not in got]:
        problems.append(f"grein {_runs(gone)} fannst ekki" if len(gone) == 1 else f"greinar {_runs(gone)} fundust ekki")
    if guessed:
        problems.append(f"greinarnúmer {_runs(sorted(guessed.values()))} {'ólæsilegt, sett' if len(guessed) == 1 else 'ólæsileg, sett'} eftir bili á síðunni")
    return number, guessed, problems


def _runs(numbers: list[int]) -> str:
    runs: list[list[int]] = []
    for n in numbers:
        if runs and n == runs[-1][-1] + 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    return ", ".join(f"{g[0]}–{g[-1]}" if len(g) > 1 else str(g[0]) for g in runs)


def _by_gaps(lines: list[Line], columns: dict[int, tuple[float, float]], number: dict[int, int]) -> dict[int, int]:
    """Article headings the scanner left out: line index of the text that follows → number. Only where exactly as
    many gaps in the page stand between two articles as numbers are missing."""
    steps = sorted(b.y - a.y for a, b in zip(lines, lines[1:]) if a.page == b.page and 5 < b.y - a.y < 30)
    if not steps:
        return {}
    pitch = steps[len(steps) // 2]
    known = [(-1, 0), *sorted(number.items())]
    out: dict[int, int] = {}
    for (i, m), (j, n) in zip(known, known[1:]):
        missing = n - m - 1
        if not 0 < missing <= 6:
            continue
        wide, tops = [], []
        for k in range(i + 2, j):
            a, b = lines[k - 1], lines[k]
            left, right = columns.get(b.page, (b.x0, b.x1))
            if not left + 20 < b.x0 < left + 60 or not re.match(r"\W*[A-ZÁÐÉÍÓÚÝÞÆÖ]", b.text):
                continue
            if a.page != b.page:
                tops.append(k)
            elif b.y - a.y > 2.4 * pitch:
                wide.append(k)
        places = wide if len(wide) == missing else sorted(wide + tops) if len(wide) + len(tops) == missing else []
        out.update(zip(places, range(m + 1, n)))
    return out


def _indent(lines: list[Line], columns: dict[int, tuple[float, float]], number: dict[int, int]) -> float | None:
    """How far in a paragraph begins, from the first lines of the articles."""
    seen = sorted(lines[i + 1].x0 - columns.get(lines[i + 1].page, (0, 0))[0] for i in number if i + 1 < len(lines))
    seen = [x for x in seen if 9 < x < 45]
    return seen[len(seen) // 2] if seen else None


def _offsets(body: str, opens: list[tuple[int, str]]) -> list[dict]:
    """Where each printed page begins in the body, found by the words the page opens with."""
    out, at = [], 0
    for page, text in opens:
        pos = body.find(text[:25], at)
        if pos < 0:
            pos = body.find(re.sub(r"[-¬­]$", "", text)[:14], at)
        if pos >= 0:
            out.append({"char": pos, "printed": page})
            at = pos
        elif not out:
            out.append({"char": 0, "printed": page})
    return out
