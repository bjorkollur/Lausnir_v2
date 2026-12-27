"""Regulations out of the printed volumes of Stjórnartíðindi, section B (to 2000).

The volumes are cut with the code for section A (stjornartidindi.py). Section B also holds tariffs, by-laws, charters
of funds, notices, accounts and company registers; here is which of its documents are regulations or rules, what they
are called, which regulation they amend, and what is kept of each on disk. scripts/read_bdeild.py writes the records,
scripts/import_reglugerdir.py takes them into the regulation collection.
"""
from __future__ import annotations

import re
from bisect import bisect_left
from datetime import date
from difflib import SequenceMatcher
from typing import Any

from engine.processors.domasafn import Line
from engine.processors.provision_extractor import _kind_at
from engine.processors.stjornartidindi import Act, Entry, Reading, Sheet, _day, _is_word, _month, _opens, _plain, _title_from

REGULATION, AMENDING, RULES = "Reglugerð", "Breytingarreglugerð", "Reglur"

# The first word of what else is printed there; "Gjaldskrá og reglur" is a tariff, "Auglýsing um breytingu á reglugerð" a notice.
_OTHER = re.compile(r"(?:augl|aug?l?ysing|gjaldsk|skipulagss|samth|bref|til|erindisbr|ardskra|logreglu|stadfesting|tilkynning|skra)")
_LEADS = r"(?:almennar|nyjar|serstakar|akvordun)?"
_CHANGE = re.compile(r"(?:\bum|^\w*)\W*(?:\(?\d+\W{0,3})?\s?(?:brey[a-zíý]{2,}|við(?:auk[aái]|bót))\b", re.I)
_ON_REGULATION = re.compile(r"\b(?:á|á|å|a|við|vid)\s+\S*(?:regl[a-zýúð]*g[ea]r|reglum|reglu)", re.I)

# "Reglugerð um breytingu á gjaldskrá fyrir hafnarsjóð Borgarness" is a tariff.
_TARIFF = re.compile(r"^\w+\W+(?:(?:um|[nm]{2})\W+)?(?:\(?\d+\W{0,3})?\s?(?:\w+\s+(?:[áå]|við)\s+)?[gs][jií]aldskr"
                     r"|^\w+\W+[unm]{2}\s+b\w+\s+[áå]\s+(?!\w*regl)\S+(?:\s\S+)?\s+fyrir\s+h(?:afnarsj|efn)", re.I)       # "á gisldskrá fyrir hafnarsjóð"


def _like_regulation(word: str) -> str | None:
    """"reglugerd", "hafnarreglugerd", "reglnserd" → Reglugerð; "starfsreglur", "regiur" → Reglur."""
    near = []
    if word.endswith(("reglugerda", "reglugerdi")):         # "Reglugerdå"
        word = word[:-1]
    for ending, kind, enough in (("reglugerd", REGULATION, 0.66), ("reglur", RULES, 0.8)):
        end = word[-len(ending):]
        like = SequenceMatcher(None, end, ending, autojunk=False).ratio()
        if len(word) >= len(ending) - 1 and end[-1:] in "drt" and like >= enough:
            near.append((like, kind))
    return max(near)[1] if near else None


def regulation_kind(title: str) -> str | None:
    """What a document in section B is, if it is a regulation, an amendment to one, or rules; otherwise None."""
    title = _split_um(title)
    words = title.split()
    if not words:
        return None
    first = _plain(words[0])
    if re.match(r"(?:vidauk|breyting|vidbot)", first):
        return AMENDING if _ON_REGULATION.search(" ".join(words[:4])) and "reglum" not in _plain(" ".join(words[:4])) else None
    if first in ("almennar", "nyjar", "serstakar") and len(words) > 1:
        first = _plain(words[1])
    kind = None if _OTHER.match(first) or _TARIFF.match(title) else _like_regulation(first)
    if kind == REGULATION and (change := _CHANGE.search(title[:60])) and _ON_REGULATION.search(title[change.end():change.end() + 60]):
        return AMENDING
    return kind


# ── where one document ends and the next begins ──────────────────────────────

_SIGNED = re.compile(r"(?:r[áaå]\S{0,4}n\S{0,4}t\S*|Reykjav[íi]k|r[áa]ðherra\S*|Stj[óo]rnarr\S+)\W{1,6}(\S{1,3})\W{1,3}([^\W\d]{3,10})\W{1,3}\d{4}")
_HEADING = re.compile(r"\W{0,3}(?:[A-ZÁÐÉÍÓÚÝÞÆÖ]{3,24}\s?)?R\s?E\s?G\s?[LI]\s?U\s?(?:G\s?E\s?R\s?[ÐD]|R)\W{0,3}(?:\s\w{1,2}\W?)?"
                      r"|\W{0,3}(?:\w{1,2}\W{1,3}\w{3,9}\W+[12]\d{3}|(?:N[rt]\W{0,3})?\d{1,3})\W+(?:[A-ZÁÐÉÍÓÚÝÞÆÖ]{3,24})?(?:REGLUGER[ÐD]|REGLUR)\W+(?:N[rt]\W{0,3}\d{1,3}|\d{1,2}\W{1,3}\w{3,9}\W+[12]\d{3})\W*")
_OWN_NUMBER = re.compile(r"(?:\bN[rt]\W{0,3}|^\W{0,3})(\d{1,3})\b(?!\.)")          # "11. febrúar 1986 REGLUGERÐ Nr. 71"
# Accounts, price lists and lists of laws have no place in the table of contents, so they seem to belong to the document before.
_FOREIGN = re.compile(r"\W{0,3}(?:(?:ÁRS)?REIKNING(?:UR|AR)|VERÐLAGSSKRÁ|AUGL[ÝY]SING|GJALDSKR[ÁA]|SKIPULAGSSKR[ÁA]|SAMÞYKKT)\b"
                      r"|\W{0,3}(?:V[IÍ]SITALA|HEIÐURSMERKI|EINKALEYFI|ALÞINGISMENN|[A-ZÁÐÉÍÓÚÝÞÆÖ]{3,24}SJÓÐUR)\b|\W*[ÚU]tkomi[ðd] [íi] [AC]\W?deild|\W*Staðfesting (?:forsetans|konungs) á|\W*(?:Rekstrar|Efnahags)reikningur (?:ársins|árið|fyrir árið)")
_OTHER_HEADING = re.compile(r"\W{0,3}(?:AUGL[ÝY]SING|GJALDSKR[ÁA]|SKIPULAGSSKR[ÁA]|SAM[ÞP]YKKT|VERÐLAGSSKR[ÁA])\W{0,3}")
_ANNEX = re.compile(r"\W*(?:VIÐAUK|Viðauk|FYLGISKJ|Fylgiskj|EFNISYFIRLIT|Efnisyfirlit)")
_PERSON = re.compile(r"\W*(?:[A-ZÁÐÉÍÓÚÝÞÆÖ][\w.]*\W*|h\W*|r\W*){1,10}")


def _is_name(text: str) -> bool:
    """A line of signatures: "F. h. r.", "Eysteinn Jónsson.", "Jóhannes Nordal. Geir Hallgrímsson."."""
    return bool(_PERSON.fullmatch(text)) and not re.search(r"\d", text) and not re.search(r"[A-ZÁÐÉÍÓÚÝÞÆÖ]{3}", text)


def _alike(lines: list[Line], title: str) -> float:
    """How well the lines below a heading fit a title from the table of contents. Specks and bits of the margin do not count."""
    said, meant = _plain(" ".join(x.text for x in lines if re.search(r"[^\W\d]{3}|\bum\b", x.text))), _plain(title.partition(" ")[2])
    return SequenceMatcher(None, said[:len(meant) + 4], meant, autojunk=False).ratio() if meant else 0.0


def _keep(act: Act, lines: list[Line]) -> None:
    pages = {x.page for x in lines}
    act.lines, act.columns = lines, {p: edges for p, edges in act.columns.items() if p in pages}


def tidy(acts: list[Act], pages: dict[int, Sheet] | None = None, never: frozenset[int] | set[int] = frozenset()) -> list[dict[str, Any]]:
    """Give each document its own lines: a heading left at the end of the one before goes to the next, and what follows
    the signature without being an annex goes away. A regulation found there which the table of contents has lost gets
    its number from the margin or from its place among the others and joins `acts`; `never` are numbers no document has.
    Returns those left without one."""
    found: list[tuple[Act, Act, Act | None]] = []           # (the document before, what followed its signature, the next)
    _join_at_mentions(acts)
    there = sorted((a for a in acts if a.lines), key=lambda a: (a.lines[0].page, a.lines[0].y))
    for act, after in zip(there, [*there[1:], None]):
        if after and not _HEADING.fullmatch(after.lines[0].text):
            _give_heading(act, after)
        if after:
            _give_beginning(act, after)
        rest = _next_inside(act, act, after, acts, pages or {})
        while rest:
            found.append((act, rest, after))
            rest = _next_inside(rest, act, after, acts, pages or {})
    put_in_order(acts, pages or {})
    left = _give_numbers(found, acts, pages or {}, never)
    put_in_order(acts, pages or {})
    for act in acts:
        _end_at_last_page(act)              # one found inside another did not know its last page before
        name_by_heading(act)
        if act.lines and pages:
            blank = [p for p in range(act.lines[0].page, act.lines[-1].page) if p in pages and not pages[p].lines]
            if blank:
                act.problems.append(f"bls. {', '.join(map(str, blank))} {'er auð' if len(blank) == 1 else 'eru auðar'} í skannanum")
    return left


_AFTER_NAME = re.compile(r"[\s.,]*\b(?:Samkvæmt|Skv\b|Efnisyfirlit|Með (?:skírskotun|heimild)).*$", re.I)


def name_by_heading(act: Act) -> None:
    """The name printed over a regulation goes before the one in the table of contents where the two are not the same
    name, or the row in the table broke off: a row may have been read against the wrong number."""
    if not act.lines or not (_HEADING.fullmatch(act.lines[0].text) or regulation_kind(act.lines[0].text)):
        return
    printed, listed = _without_specks(_AFTER_NAME.sub("", _title_from(act.lines[:14], None)[0])), act.entry.title
    if not listed:                                      # nothing to compare the heading with
        act.entry = act.entry._replace(title=printed)
        return
    words = [w for w in re.findall(r"[^\W\d_]{3,}", printed)[1:] if w.lower() not in ("fyrir", "nr")]
    if not words or sum(map(_is_word, words)) < 0.7 * len(words) or regulation_kind(printed) is None:
        return
    if _alike(act.lines[1:8], listed) < 0.6 and SequenceMatcher(None, _plain(printed), _plain(listed), autojunk=False).ratio() < 0.6 \
            or len(_plain(listed)) < 0.6 * len(_plain(printed)):
        act.entry = act.entry._replace(title=printed)


_OUT_OF_ORDER = "númerið er ekki í röð"


def put_in_order(acts: list[Act], pages: dict[int, Sheet]) -> None:
    """The documents stand in the order of their numbers. One that does not has a number misread in the table of
    contents: the margin or the running head has the right one, or there are as many numbers free as documents. What
    nothing settles is marked. A number in the right order goes too where the margin has another that fits there."""
    there = sorted((a for a in acts if a.lines), key=lambda a: (a.lines[0].page, a.lines[0].y))
    rising = _longest_rising([a.entry.nr for a in there])
    empty = {a.entry.nr: a for a in acts if not a.lines}
    for act in there:
        act.problems[:] = [x for x in act.problems if not x.startswith(_OUT_OF_ORDER)]

    def between(i: int) -> tuple[int, int]:
        return max((there[j].entry.nr for j in rising if j < i), default=0), min((there[j].entry.nr for j in rising if j > i), default=10_000)

    def give(act: Act, nr: int, note: str | None = None) -> None:
        if nr in empty:
            acts.remove(empty.pop(nr))
        if note and nr != act.entry.nr:
            act.problems.append(note)
        act.entry = act.entry._replace(nr=nr)

    def is_free(nr: int, act: Act) -> bool:
        return nr not in empty or regulation_kind(empty[nr].entry.title) is None \
            or SequenceMatcher(None, _plain(empty[nr].entry.title), _plain(act.entry.title), autojunk=False).ratio() > 0.8

    for i in sorted(rising):
        lo, hi = between(i)
        margin = _margin(there[i].lines[0], pages)[0]
        if margin and margin != there[i].entry.nr and lo < margin < hi and is_free(margin, there[i]):
            give(there[i], margin)
    runs: dict[tuple[int, int], list[Act]] = {}
    for i, act in enumerate(there):
        if i not in rising:
            runs.setdefault(between(i), []).append(act)
    for (lo, hi), run in runs.items():
        room = list(range(lo + 1, hi))
        said = [next((n for n in (_margin(a.lines[0], pages)[0], _running_head(a, pages)) if n in room and is_free(n, a)), None) for a in run]
        for k, act in enumerate(run):
            if len(room) == len(run) and is_free(room[k], act):
                give(act, room[k], None if said[k] == room[k] else f"númerið las {act.entry.nr} í yfirlitinu, sett {room[k]} eftir röðinni")
            elif said[k] and said.count(said[k]) == 1:
                give(act, said[k])
            else:
                act.problems.append(f"{_OUT_OF_ORDER}: milli {lo} og {hi}")


def _longest_rising(numbers: list[int]) -> set[int]:
    """The places of the longest series of rising numbers."""
    tails: list[int] = []               # the place of the lowest number that ends a series of each length
    before: dict[int, int | None] = {}
    for i, n in enumerate(numbers):
        k = bisect_left(tails, n, key=lambda j: numbers[j])
        before[i] = tails[k - 1] if k else None
        tails[k:k + 1] = [i]
    out, i = set(), tails[-1] if tails else None
    while i is not None:
        out.add(i)
        i = before[i]
    return out


def drop(acts: list[Act], numbers: set[int]) -> None:
    """Take away documents that do not exist: a mention of another regulation, or a number that was misread. The text
    that stands there belongs to the document before."""
    there = sorted((a for a in acts if a.lines), key=lambda a: (a.lines[0].page, a.lines[0].y))
    for before, act in reversed(list(zip(there, there[1:]))):
        if act.entry.nr in numbers:
            before.lines, before.columns = before.lines + act.lines, before.columns | act.columns
    acts[:] = [a for a in acts if a.entry.nr not in numbers]


def _join_at_mentions(acts: list[Act]) -> None:
    """A regulation may have been taken to begin where another one names it, or an older one of the same name. If its
    heading stands elsewhere, the other gets its lines back and this one is looked for again."""
    there = sorted((a for a in acts if a.lines), key=lambda a: (a.lines[0].page, a.lines[0].y))
    headings = [a.lines[i + 1:i + 6] for a in there for i, x in enumerate(a.lines) if i and _HEADING.fullmatch(x.text)]
    for before, act in zip(there, there[1:]):
        if regulation_kind(act.entry.title) and not _HEADING.fullmatch(act.lines[0].text) and any(_alike(h, act.entry.title) >= 0.75 for h in headings):
            before.lines, before.columns = before.lines + act.lines, before.columns | act.columns
            act.lines, act.columns, act.noted = before.lines[:0], {}, None


def _next_inside(act: Act, before: Act, after: Act | None, acts: list[Act], pages: dict[int, Sheet]) -> Act | None:
    """The regulation that begins within the lines of another: after its signature, behind accounts or lists of laws
    that are cut off there, or in the middle of it."""
    lines = act.lines
    if rest := _end_at_signature(act):
        return rest
    if gone := lines[len(act.lines):]:
        other = Act(Entry(0, None, None, "", gone[0].page, None), list(gone), dict(act.columns))
        if rest := _begins_inside(other, before, after, acts, pages, at_once=True):
            return rest
    return _begins_inside(act, before, after, acts, pages)


def _begins_inside(act: Act, before: Act, after: Act | None, acts: list[Act], pages: dict[int, Sheet], *, at_once: bool = False) -> Act | None:
    """Cut a document in two where a regulation begins inside it: beside its heading stands a number that is free, or
    its name is that of a listed regulation whose place was not found. `at_once`: `act` is what was cut off, and its
    first line may be the heading."""
    known = {a.entry.nr for a in acts}
    lost = [a.entry.title for a in acts if not a.lines and regulation_kind(a.entry.title)]
    for i, line in enumerate(act.lines):
        if (i < 3 and not at_once) or not _HEADING.fullmatch(line.text):
            continue
        number = _margin(line, pages)[0]
        if (number and after and before.entry.nr < number < after.entry.nr and (at_once or number not in known)) or any(_alike(act.lines[i + 1:i + 6], t) >= 0.75 for t in lost):
            rest = Act(Entry(0, None, None, "", line.page, None), columns=dict(act.columns))
            _keep(rest, act.lines[i:])
            _keep(act, act.lines[:i])
            return rest
    return None


def _margin(first: Line, pages: dict[int, Sheet]) -> tuple[int | None, tuple[int, int] | None]:
    """The number and the date in the margin beside a document's first line, or the number in the running head above it
    where the page begins with the document."""
    sheet = pages.get(first.page)
    own = _OWN_NUMBER.search(first.text) if _HEADING.fullmatch(first.text) else None
    if own or sheet is None:
        return int(own[1]) if own else None, None
    line = next((i for i, x in enumerate(sheet.lines) if abs(x[1] - first.y) < 0.5), None)
    head = [nr for at, nr in sheet.marks[:1] if at < first.y and line is not None and _opens(sheet, line)]
    return (next((nr for at, nr in sheet.marks if abs(at - first.y) < 40), *(head or [None])),
            next(((d, m) for at, d, m in sheet.dates if abs(at - first.y) < 40), None))


def _running_head(act: Act, pages: dict[int, Sheet]) -> int | None:
    """The number at the top of the pages a document runs over after its first one, where they agree."""
    first = act.lines[0].page
    over = {nr for p in {x.page for x in act.lines} if p > first and p in pages for at, nr in pages[p].marks[:1] if at < 90}
    return over.pop() if len(over) == 1 else None


def _give_numbers(found: list[tuple[Act, Act, Act | None]], acts: list[Act], pages: dict[int, Sheet], never: frozenset[int] | set[int]) -> list[dict[str, Any]]:
    left = []
    by_order = "númerið sést ekki, sett {} eftir röðinni"
    for before, new, after in found:
        margin, new.noted = _margin(new.lines[0], pages)
        margin = margin or _running_head(new, pages)
        lost = max((a for a in acts if not a.lines and regulation_kind(a.entry.title)), key=lambda a: _alike(new.lines[1:6], a.entry.title), default=None)
        if lost and _alike(new.lines[1:6], lost.entry.title) >= 0.75:                      # listed, but its place was not found
            lost.lines, lost.columns, lost.noted = new.lines, new.columns, new.noted
            lost.problems = [p for p in lost.problems if not p.startswith("upphaf laganna")] + new.problems
            continue
        together = [x for b, x, _ in found if b is before]
        known = {a.entry.nr for a in acts} | never
        empty = {a.entry.nr: a for a in acts if not a.lines}
        others = {a.entry.nr for a in acts if a.lines and not any(a.lines is x.lines for x in together)} | never
        free = [n for n in range(before.entry.nr + 1, after.entry.nr if after else before.entry.nr + 10) if n not in others]
        headless = after and regulation_kind(after.lines[0].text) is None and not _OTHER_HEADING.fullmatch(after.lines[0].text)
        goes_on = after and after.lines[0].page == new.lines[-1].page + 1 and not any(_SIGNED.search(x.text) for x in new.lines)
        if headless and (margin == after.entry.nr or goes_on):
            after.lines, after.columns = new.lines + after.lines, new.columns | after.columns
            after.entry, after.noted = after.entry._replace(title="", first=new.lines[0].page), new.noted
            continue
        could = [n for n in free if n not in empty or not _OTHER.match(_plain(empty[n].entry.title))]       # a notice in the table is not a regulation
        nr = margin if margin in free else could[[x is new for x in together].index(True)] if after and len(could) == len(together) else None
        if nr in empty:
            there = empty[nr]
            there.lines, there.columns, there.noted, there.entry = new.lines, new.columns, new.noted, there.entry._replace(title="")
            there.problems = new.problems + ([] if nr == margin else [by_order.format(nr)])
            continue
        if nr is not None and nr not in known:
            new.entry = new.entry._replace(nr=nr)
            new.problems += [] if nr == margin else [by_order.format(nr)]
            acts.append(new)
            continue
        holder = next((a for a in acts if a.lines and a.entry.nr == margin), None)
        if holder and after and before.entry.nr < margin < after.entry.nr:         # it stands elsewhere in the volume
            own = _margin(holder.lines[0], pages)[0]
            if regulation_kind(name_of(" ".join(x.text for x in holder.lines[:2]), holder.entry.title)) is None:
                acts.remove(holder)
            elif own and own not in known:
                holder.entry = Entry(own, None, None, "", holder.lines[0].page, None)
            else:
                left.append((before, new, margin))
                continue
            new.entry = new.entry._replace(nr=margin)
            acts.append(new)
            continue
        n = before.entry.nr
        own = _margin(before.lines[0], pages)[0]
        moved = own if own and own < n and own not in known else n - 1 if n - 1 not in known and n - 2 in known else None
        if moved and (margin == n or _alike(new.lines[1:6], before.entry.title) >= 0.75):
            new.entry = before.entry                    # the table's title and number belong here
            before.entry = Entry(moved, None, None, "", before.lines[0].page, None)
            before.problems += [] if moved == own else [by_order.format(moved)]
            acts.append(new)
            continue
        left.append((before, new, margin))
    return [{"after": b.entry.nr, "page": x.lines[0].page, "title": " ".join(line.text for line in x.lines[:2]), "margin": m}
            for b, x, m in left if not _TARIFF.match(" ".join(line.text for line in x.lines[:2]))]


def _give(act: Act, after: Act, i: int) -> None:
    moved = act.lines[i:]
    after.columns = {x.page: act.columns[x.page] for x in moved if x.page in act.columns} | after.columns
    after.lines = moved + after.lines
    left = act.lines[:i]
    while left and re.fullmatch(r"\W*\d{1,4}\W*", left[-1].text):              # the number of the page the heading stands on
        left.pop()
    _keep(act, left)


def _give_heading(act: Act, after: Act) -> None:
    first = after.lines[0]
    i = next((i for i in range(len(act.lines) - 1, max(len(act.lines) - 3, 0), -1) if _HEADING.fullmatch(act.lines[i].text)), None)
    if i is not None and act.lines[i].page == first.page and 0 <= first.y - act.lines[i].y < 60:
        _give(act, after, i)


def _give_beginning(act: Act, after: Act) -> None:
    if regulation_kind(after.entry.title) is None:
        return
    for i in range(2, len(act.lines) - 1):
        if _HEADING.fullmatch(act.lines[i].text) and _alike(act.lines[i + 1:i + 6], after.entry.title) >= 0.75:
            return _give(act, after, i)


def _next_number(act: Act, text: str) -> bool:
    """"Nr. 130." on a line of its own after the signature of nr. 129: the next document, which nobody lists."""
    m = re.fullmatch(r"(?:\d{1,4})?\W{0,3}N[rt]\W{0,3}(\d{1,4})\W{0,3}", text)
    return bool(m) and act.entry.nr > 0 and 0 < int(m[1]) - act.entry.nr <= 3


def _end_at_signature(act: Act) -> Act | None:
    """Cut off what follows the signature; returns it if it begins a regulation."""
    signed = [i for i, x in enumerate(act.lines) if i > 0 and _SIGNED.search(x.text)]
    if not signed:
        return None
    rest = None
    over = [p for p in act.problems if p.startswith("nær til bls.")]
    end = None
    for i in signed:
        stop = next((k for k in range(i + 1, min(i + 10, len(act.lines))) if _FOREIGN.match(act.lines[k].text) or _HEADING.fullmatch(act.lines[k].text) or _next_number(act, act.lines[k].text)), None)
        if stop is None or any(_ANNEX.match(x.text) for x in act.lines[i + 1:stop]):
            continue
        end = next((k for k in range(i + 1, stop) if not _is_name(act.lines[k].text)), stop)
        if _next_number(act, act.lines[stop].text):             # its heading may stand right below
            stop = next((k for k in range(stop, min(stop + 4, len(act.lines))) if _HEADING.fullmatch(act.lines[k].text)), stop)
        if _HEADING.fullmatch(act.lines[stop].text):
            rest = Act(Entry(0, None, None, "", act.lines[stop].page, None))
            rest.columns = dict(act.columns)
            _keep(rest, act.lines[stop:])
        break
    if end is not None or (over and act.entry.last and act.lines[signed[-1]].page > act.entry.last and len(act.lines) - signed[-1] <= 6):
        act.problems = [p for p in act.problems if p not in over]           # the table's page number was misread, or the rest is gone
    if end is None:
        _end_at_last_page(act)
    else:
        _keep(act, act.lines[:end])
    return rest


def _end_at_last_page(act: Act) -> None:
    """What stands on pages beyond those the table of contents gives, and after the signature, is the back matter of the
    volume: decorations, trade marks, the register. Where the text goes on there, it is the table that is wrong."""
    last, reached = act.entry.last, act.lines[-1].page if act.lines else 0
    end = next((i for i, x in enumerate(act.lines) if last and x.page > last), None)
    signed = [i for i, x in enumerate(act.lines[:end]) if i and _SIGNED.search(x.text)]
    if end is None or not signed or not last < reached - 1:
        return
    head = act.lines[end:end + 2]
    ended = end - signed[-1] <= 5 and not any(_ANNEX.match(x.text) for x in head)
    other = any(_FOREIGN.match(x.text) or _next_number(act, x.text) for x in head) or head[0].page > last + 1      # or after empty pages
    if not ended and not other:
        return
    act.problems = [p for p in act.problems if not p.startswith("nær til bls.")]
    act.problems.append(f"bls. {act.lines[end].page}–{reached} aftan við undirskriftina sleppt")
    _keep(act, act.lines[:end])


# ── names ────────────────────────────────────────────────────────────────────

def _split_um(title: str) -> str:
    """"Reglugerðum veiðar" → "Reglugerð um veiðar": the space the scanner lost in tightly set lines."""
    return re.sub(r"^(\w*[Rr]egluger[ðd]|\w*[Rr]eglur|\w*REGLUGERÐ|REGLUR)\s?um(?=\s?\w)\s?", r"\1 um ", title.strip())


_CAPITALS = re.compile(r"(?<!OG )\b(?:[A-ZÁÐÉÍÓÚÝÞÆÖ]*REGLUGER[ÐD]|[A-ZÁÐÉÍÓÚÝÞÆÖ]*REGLUR)(?:\s+\d{1,2}\.\s\w+\s[12]\d{3}|\s+N[rt]\W{0,3}\d{1,3}\W?)?(?=\s+(?:um|fyrir)\b)")
_SPECKS = re.compile(r"^(\S*[Rr]egl\S+)\s+((?:(?!um\b|fyrir\b|nr\b)\S+\s+){1,3}?)(?=(?:um|fyrir)\b)")
_CHAPTER_WORDS = re.compile(r"\s*\b(?:[IVXÍl1]{1,4}\W{0,2}\s*)?KAFL[IÍ]\b.*$")


def _first_word_right(title: str) -> str:
    title = re.sub(r"^(\w+) (?=(?:\(\d+\.?\) )?(?:breyting|viðauk[aá])\w* (?:á|við) )", r"\1 um ", title)
    first, space, rest = title.partition(" ")
    plain = _plain(first)
    if plain.endswith("reglugerd"):
        return re.sub(r"(?i)reglugerd$", "reglugerð", first).capitalize() + space + rest
    if len(first) <= 11 and _like_regulation(plain) == REGULATION:
        return "Reglugerð" + space + rest
    if len(first) <= 7 and _like_regulation(plain) == RULES:
        return "Reglur" + space + rest
    return title


def _without_specks(heading: str, index: str = "") -> str:
    """Ink spots, or the date in the margin, between the first word and "um" or "fyrir", which the table does not have."""
    between = _SPECKS.match(heading)
    if between and all((len(w) <= 4 or _month(w)) and not re.search(r"\d{3}", w) and w not in index.split() for w in between[2].split()):
        return f"{between[1]} {heading[between.end():]}"
    return heading


def _without_tail(title: str) -> str:
    """Ink spots read as letters after the name: "… almannatrygginga. li. SF"."""
    cut = re.search(r"(?<=\w{4})\.(?:\s+[\"'|„]?[^\W\d]{1,3}[.,'\"]*|\s+['\"|„.,]+)+\s*$", title)
    return title if cut is None or re.fullmatch(r"\.\s+[IVX]+\W*", cut[0]) else title[:cut.start()]


def name_of(heading: str, index: str) -> str:
    """The name as the heading has it; the table of contents steps in where the heading cannot be read. A heading that
    clearly says the document is something else stands."""
    heading, index = (_split_um(s) for s in (heading, index))
    if regulation_kind(heading) is None and (capitals := _CAPITALS.search(heading)):
        heading = capitals[0].split()[0] + heading[capitals.end():]        # the signatures of the document before
    said, listed = regulation_kind(heading), regulation_kind(index)
    if listed and (clean := _without_specks(heading, index)) != heading:
        heading, said = clean, regulation_kind(clean)
    if listed and not said and not _OTHER.match(_plain(heading[:14])):
        return _first_word_right(index)
    if listed and _CHAPTER_WORDS.search(heading):               # no full stop between the name and the first chapter
        return _first_word_right(index)
    return _without_tail(_first_word_right(heading)) if said else heading


# "nr. 112/1955", "nr. 57, 11. júlí 1923", "nr. 130 23. sept. 1947", "nr. 85 frá 18. febrúar 1986"
_NUMBER = re.compile(r"\b(?P<nr>\d{1,4})\s?/\s?(?P<year>1[89]\d\d|2000)\b|\bnr\.?\s*(?P<nr2>\d{1,4})\.?,?\s+(?:frá\s+)?\d{1,2}\.\s*[^\W\d]{3,9}\.?\s+(?P<year2>1[89]\d\d|2000)\b", re.I)


def amended(title: str) -> str | None:
    """The regulation an amending one changes, "112/1955", when its name gives the number."""
    if regulation_kind(title) != AMENDING:
        return None
    before = 0
    for m in _NUMBER.finditer(title):
        if _kind_at(title, m.start(), before) == "rg":
            return f"{m['nr']}/{m['year']}" if m["nr"] else f"{m['nr2']}/{m['year2']}"
        before = m.end()
    return None


_GENERAL = re.compile(r"\b(?:\w*reglugerð\w*|reglur|reglum|reglna|breyting\w*|viðauk\w*|nr|um|á|við|og|í|fyrir|sbr|rg|með|síðari|frá|af|til|laga|lögum|"
                      r"janúar|febrúar|mar[sz]|apríl|maí|júní|júlí|ágúst|sept\w*|okt\w*|nóv\w*|des\w*)\b|[\d\W_]+", re.I)


def same_name(read: str, known: str | None) -> bool:
    """Whether the name read in the volume can be the one the official catalogue has for that number. Order and small
    words differ ("reglugerð nr. 16/1986 um lyf", "reglugerð um lyf nr. 16/1986")."""
    if not known:
        return True
    a, b = ([_plain(w)[:6] for w in _GENERAL.sub(" ", t).split() if len(_plain(w)) > 2] for t in (read, known))
    if not a or not b:
        return True
    found = sum(any(SequenceMatcher(None, x, y, autojunk=False).ratio() >= 0.75 for y in b) for x in a)
    back = sum(any(SequenceMatcher(None, x, y, autojunk=False).ratio() >= 0.75 for y in a) for x in b)
    return max(found / len(a), back / len(b)) >= 0.5


def amends_this(title: str, base_title: str | None) -> bool:
    """Whether an amending regulation can mean the one with this name: a misread number would point at another."""
    return base_title is not None and same_name(title, base_title)


# ── the record on disk ───────────────────────────────────────────────────────

def date_of(act: Act, listed: date | None, year: int) -> date | None:
    """The date stands in three places: in the table of contents, in the margin and by the signature. The table loses
    digits; where the other two agree against it, they are right."""
    signature = next((m for i, x in enumerate(act.lines) if i > 1 and (m := _SIGNED.search(x.text)) and _month(m[2])), None)
    signed = (_day(signature[1]), _month(signature[2])) if signature else None
    if signed and signed[0] and (listed is None or (signed == act.noted and signed != (listed.day, listed.month))):
        try:
            return date(year, signed[1], signed[0])
        except ValueError:
            pass
    return listed


def why_not(act: Act, reading: Reading) -> str | None:
    """Why a document does not go into the regulation collection, or None."""
    if regulation_kind(name_of(reading.title, act.entry.title)) is None:
        return "not a regulation"
    if not act.lines:
        return "not found in the volume"
    if _OTHER_HEADING.fullmatch(act.lines[0].text):
        return "another document stands there"
    if any(x.startswith(_OUT_OF_ORDER) for x in act.problems):
        return "the number does not fit its place"
    if reading.date is None:
        return "no date"
    return "no text" if len(reading.body) < 40 else None


def record(act: Act, reading: Reading, year: int, scan: list[dict]) -> dict[str, Any]:
    e = act.entry
    title = name_of(reading.title, e.title)
    return {
        "number": f"{e.nr}/{year}", "title": title, "kind": regulation_kind(title), "date": reading.date.isoformat(), "amends": amended(title),
        "body": reading.body, "provisions": reading.provisions, "preamble": reading.preamble,
        "page_start": act.lines[0].page, "page_end": act.lines[-1].page, "page_offsets": reading.page_offsets, "scan": scan,
        "index": {"nr": e.nr, "day": e.day, "month": e.month, "title": e.title, "first": e.first, "last": e.last}, "problems": reading.problems,
    }
