"""Read rulings of the Court of Justice of the European Union from the texts at urlausnir.is.

The texts are English web pages from EUR-Lex and Curia saved as plain text, in five layouts from 1954 to today.
They all become the same: '## ' headings, and each paragraph of the judgment as a block of its own, 'N. Text',
so that a search result can be cited by paragraph. Whatever belongs to a paragraph (quoted provisions, lists)
follows inside its block after a Markdown line break. Numbers that are not the judgment's own paragraphs (of
quoted provisions, the summary, the operative part) never begin a block and so are never cited as paragraphs.

Left out: notices, tables of contents, a report for the hearing or an Advocate General's opinion printed ahead
of the judgment. The text as it was fetched stays on disk.

Pure functions: no database and no files.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import NamedTuple

BREAK = "  \n"                                                    # a line break in Markdown that does not end the block

_KINDS = {"judgment": "Dómur", "order": "Úrskurður", "ruling": "Úrskurður", "opinion": "Álit", "decision": "Ákvörðun"}
_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
_DATE = r"(\d{1,2})\s?(" + "|".join(_MONTHS) + r"),?\s?(\d{4})"
_COURTS = r"(?:Court|General Court|Civil Service Tribunal|European Union Civil Service Tribunal|President|Vice-President|Full Court|Tribunal)"
_CAPITAL_TITLE = re.compile(rf"(?:JUDGMENT|ORDER|OPINION|DECISION|RULING) (?:OF|BY) THE {_COURTS.upper()}(?![A-Z])"
                            r"|(?<=\n)THE COURT \([\w ]+\)\n(?=\d{1,2} [A-Z][a-z]+ \d{4})")
_SENTENCE_TITLE = re.compile(rf"(?:Judgment|Order|Opinion|Decision|Ruling) of the (?:{_COURTS})\b[^\n]{{0,120}}?\bof {_DATE}")
_NOTICE = re.compile(r"\W*(?:Avis juridique important|Important legal notice)")
_SECTIONS = ("Keywords", "Summary", "Parties", "Subject of the case", "Grounds", "Decision on costs", "Operative part")
_NUMBERED_SECTIONS = {"Grounds", "Decision on costs"}
_ADVOCATE = re.compile(r"\W*(?:OPINION|VIEW) OF (?:MR |MRS |MS )?ADVOCATE GENERAL")
_FOOTNOTE_MARK = re.compile(r"(?<=\d{4})\s*\(\s*(?:\*\s*\d*|\d)\s*\)")
_LANGUAGE = re.compile(r"(?:\(\s*(?:\*\s*\d*|\d)\s*\)|\*[ \t]*\d*|(?<=\n)[ \t]*\d)\s*[–-]?\s*(?=Languages? of the cases?:)")
_OPERATIVE = re.compile(r"(?:On|For) th(?:ose|ese) (?:grounds|reasons)\b|THE COURT\b.*\bhereby\b", re.I)
_DECIDES = re.compile(r"\bhereby\b(?:\s+(?:rules?|holds?|orders?|declares?|decides?|gives the following \w+)\b)*(?:\s+as follows)?\s*:?\s*"
                      r"|\bgives the following opinion\s*:\s*|\b(?:rules|orders|declares|decides) as follows\s*:?\s*|\b(?:holds|rules)\s*:\s*|^(?:The Court|Held)\s*:\s*|(?-i:^The (?:General )?Court\s*$)", re.I)
_NOT_OPERATIVE = re.compile(r"\[Signatures?\]|^Signatures?\W*$|Delivered in open court|Languages? of the cases?|Done at|Table of contents", re.I)


_UNREADABLE = 3                                                   # so far on is the next number that can be read
_MISTAKEN_BY = timedelta(days=150)                                # a list date further off belongs to another ruling


class Block(NamedTuple):
    number: int | None
    dot: bool                                                     # '1.' rather than '1'
    text: str


@dataclass
class Ruling:
    kind: str
    day: date
    numbers: list[str]                                            # all the cases decided, the leading one first
    body: str
    applicants: list[str] = field(default_factory=list)
    defendants: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    operative: str | None = None
    report: str | None = None                                     # 'European Court reports 1980 Page 01549'
    summary_only: bool = False                                    # the court published a summary, not the whole text
    operative_missing: bool = False                               # the text goes from 'hereby rules:' straight to the judges' names


# ── Case numbers ──────────────────────────────────────────────────────────────

def clean_number(listed: str) -> str:
    """One way of writing a number: 'C‑184/22' is C-184/22, '6-64' is 6/64, 'renv' is RENV."""
    n = re.sub(r"[‐‑–]", "-", listed).strip()
    n = re.sub(r"R(?:Ã©|é)v\.?", "REV", n)
    n = re.sub(r"^(\d+)-(\d+)$", r"\1/\2", n)
    return re.sub(r" (renv|rev|intp?|oppo)\b", lambda m: m[0].upper(), n)


_JOINED = re.compile(r"\bJoined\s+Cases?\s+", re.I)
_NUMBER = re.compile(r"(?:([CTF])\s?-\s?)?(\d{1,4})(?:\s?[/-]\s?(\d{2})(?!\d))?((?: (?:P|PPU|RENV|REV|RX|DEP|INTP|bis)\b)*)")
_BETWEEN = re.compile(r"\s*(?:,\s*and\b|,|\band\b|\bto\b|&)\s*", re.I)


def joined_numbers(text: str) -> list[str]:
    """The numbers after 'Joined Cases', ranges written out: '56 to 60-74' is five cases."""
    start = _JOINED.search(text)
    if not start:
        return []
    found: list[list] = []                                        # [letter, number, year, suffix, 'to' before it]
    pos, to = start.end(), False
    text = re.sub(r"[‐‑]", "-", text[:pos + 6000])
    while m := _NUMBER.match(text, pos):
        found.append([m[1], int(m[2]), m[3], m[4], to])
        pos = m.end()
        gap = _BETWEEN.match(text, pos)
        if not gap:
            break
        pos, to = gap.end(), gap[0].strip().lower() == "to"
    for this, following in zip(reversed(found[:-1]), reversed(found[1:])):
        this[2] = this[2] or following[2]                         # '9 and 12-60': both are from 1960
    out: list[str] = []
    for i, (letter, number, year, suffix, to) in enumerate(found):
        if not year:
            continue
        first = found[i - 1][1] + 1 if to and i and 0 < number - found[i - 1][1] < 60 else number
        out += [f"{letter + '-' if letter else ''}{n}/{year}{suffix}" for n in range(first, number + 1)]
    return list(dict.fromkeys(out))


def _same_case(a: str, b: str) -> bool:
    def bare(n: str) -> str:
        return re.sub(r"^[CTF]-| .*$", "", n)
    return bare(a) == bare(b)


# ── Lines and blocks ──────────────────────────────────────────────────────────

def _tidy(raw: str) -> str:
    raw = re.sub(r"(?<=\S)\s*\n[^\S\n]*‑[^\S\n]*\n\s*", "-", raw)                        # 'T', '‑' and '82/03' on three lines
    text = re.sub(r"[‐‑]", "-", raw.replace("\r", "").replace("\ufeff", "").replace(" − ", " – "))
    text = re.sub(r"(?<=[)TL])(?=\d{1,2}[ \xa0](?:" + "|".join(_MONTHS) + r")\b)", "\n", text)     # '(Fourth Chamber)9 July 2003'
    text = re.sub(r"(?<=[.;]) +(?=On those grounds,?[ \xa0]*$)", "\n", text, flags=re.M)
    text = re.sub(r"\(\s+(\d{1,3})\s+\)", r"(\1)", _FOOTNOTE_MARK.sub("", text))             # a note's number on its own line
    return re.sub(r"(?<=[^\s\[])[ \t]*(\[?Signatures\]?\.?)[ \t]*$", r"\n\1", text, flags=re.M)


def _lines(text: str) -> list[str]:
    """The lines, with those that were wrapped (an indent of plain spaces right after text) put together."""
    out, after_text = [], False
    for line in text.split("\n"):
        blank = not line.replace("\xa0", " ").strip()
        if not blank and after_text and re.match(r" {6,}\S", line):
            out[-1] += " " + line.strip(" ")
        elif not blank:
            out.append(line)
        after_text = not blank
    return out


_WIDE = re.compile(r"\s*(\d{1,4})(\.?)(?: {2,}|\t+ *)(\S.*)", re.S)
_TIGHT = re.compile(r"\s*(\d{1,4})(\.) (?=[A-Z‘“'\"(\[])(\S.*)", re.S)
_ALONE = re.compile(r"\s*\(?(\d{1,4})(\.?)\)?\s*")
_MARK = re.compile(r"\s*(?:[—–-]|\(?[a-z]{1,4}\)|\([a-z0-9]{1,5}\))\s*")                    # '—', '(a)' or 'iii)' on a line of its own


def _squeeze(s: str) -> str:
    return " ".join(s.split())


def _blocks(lines: list[str]) -> list[Block]:
    out: list[Block] = []
    number, mark = None, ""
    for line in lines:
        line = line.replace("\xa0", " ")
        if (m := _ALONE.fullmatch(line)) and number is None and not mark:
            number = (int(m[1]), bool(m[2]))
            continue
        if _MARK.fullmatch(line) and not mark:
            mark = line.strip() + " "
            continue
        text = mark + _squeeze(line)
        mark = ""
        if number is not None:
            out.append(Block(*number, text))
            number = None
        elif m := _WIDE.fullmatch(line) or _TIGHT.fullmatch(line):
            out.append(Block(int(m[1]), bool(m[2]), _squeeze(m[3])))
        else:
            out.append(Block(None, False, text))
    if mark:
        out.append(Block(None, False, mark.strip()))
    return out


def _listed(blocks: list[Block]) -> str:
    """One block whose own numbers are written '1)', so that they are not taken for the judgment's paragraphs."""
    return BREAK.join(b.text if b.number is None else f"{b.number}) {b.text}" for b in blocks)


def _shown(b: Block) -> str:
    return b.text if b.number is None else f"{b.number}{'.' if b.dot else ''} {b.text}"


# ── The judgment's own paragraphs ─────────────────────────────────────────────

def _best_chain(found: list[tuple[int, float]], last: int, furthest: int = 10_000) -> list[int]:
    """Which of the numbers found, given as (number, how sure it is one), are paragraphs last+1, last+2 …

    The surest chain of rising numbers wins. A long leap costs two paragraphs' worth, so a number in a quotation, a
    table or a list is passed over, while an extract that skips from 12 to 57 is followed when it goes on from there.
    `furthest` is the longest leap allowed."""
    def leap(over: int) -> float:
        return 0 if over == 1 else 0.5 if over <= _UNREADABLE else 2

    best: dict[int, tuple[float, int, tuple | None]] = {}         # the number a chain ends at -> (score, its place, the link before)
    for at, (n, weight) in enumerate(found):
        if n <= last:
            continue
        options = [(weight - leap(n - last), at, None)] if n - last <= furthest else []
        if n - 1 in best:
            options.append((best[n - 1][0] + weight, at, best[n - 1]))
        options += [(link[0] + weight - leap(n - number), at, link) for number, link in best.items() if n - furthest <= number < n - 1]
        choice = max(options, key=lambda x: x[0], default=None)
        if choice and (n not in best or choice[0] > best[n][0]):
            best[n] = choice
    chain, link = [], max(best.values(), key=lambda x: x[0], default=None)
    while link:
        chain.append(link[1])
        link = link[2]
    return chain[::-1]


def _chain(blocks: list[Block], dot: bool, last: int = 0) -> list[int]:
    """Where the judgment's own paragraphs begin."""
    at = [i for i, b in enumerate(blocks) if b.number is not None and b.dot == dot]
    return [at[k] for k in _best_chain([(blocks[i].number, 1) for i in at], last)]


_ENDS = re.compile(r"[.;:,!?]['’”\"»)\]]*$|[…’”]$")
_FINISHED = re.compile(r"[.;!?…]['’”\"»)\]]*$|[’”]$|[.;!?]\s?\(\d+\)$|^(?:Judgment|Order|Opinion|Decision|Ruling)$")


def _could_be_heading(b: Block) -> bool:
    text = b.text
    return (b.number is None and 2 < len(text) < 300 and len(text.split()) <= 25 and not _ENDS.search(text)
            and bool(re.match(r"[A-Z(]|[a-z]\)", text)) and not re.match(r"\W*(?:Signatures?\b|Table of contents)", text))


def _split_headings(blocks: list[Block]) -> tuple[list[Block], list[str]]:
    """(what belongs to the paragraph, the headings that follow it)."""
    at = len(blocks)
    while at > 0 and _could_be_heading(blocks[at - 1]):
        at -= 1
    while at < len(blocks) and at > 0 and not _FINISHED.search(blocks[at - 1].text):
        at += 1                                                   # the sentence goes on: a sign or a table, not a heading
    return blocks[:at], [_shown(b) for b in blocks[at:]]


_ITEM = re.compile(r"(?:[–—─-]|\(?(?:\d{1,3}|[a-z]{1,4})\)|\d{1,4}\.) ")                    # '– ', '(a) ', 'iii) ' or '2. '
_GOES_ON = re.compile(r"(?!\.\.)[,.;:)\]’”](?=[ ,.;:)\]’”]|$)")                               # what can only follow the line before
_WAITS = re.compile(r"(?:^|[ (‘“])(?:of|the|as|in|to|and|or|by|an?|that|with|for|on|from|under|see|v|paragraphs?|Articles?|Cases?)(?<!applied for)(?<!provided for)(?<!referred to)(?<!relied on)$|[‘“(\[]$")
_STOPS = re.compile(r"[.;:!?]['’”\"»)\]]*$")
_NAME = re.compile(r"(?:(?:[^\W\d_a-zß-ÿ][\w.'’-]*|d[aeo]s?|van|von|der|den) ?)+")            # 'Moitinho de Almeida', 'J.-P. Puissochet'


def _put_together(blocks: list[Block]) -> list[Block]:
    """The blocks, with sentences whole again where words in italics ('Canon', 'de novo') were on a line of their own."""
    out: list[Block] = []
    for b, after in zip(blocks, [*(b.text for b in blocks[1:]), ""]):
        before = out[-1].text if out else ""
        subparagraph = re.search(r"\bArticles? \d+[a-z]?$", before) and re.match(r"\(\d+\)(?:\(| (?:and|or|to|of) )", b.text)
        on = bool(out) and b.number is None and bool(subparagraph or not _ITEM.match(b.text)) and bool(
            subparagraph or _GOES_ON.match(b.text) or _WAITS.search(before)
            or not _STOPS.search(before) and (b.text[:1].islower() and not _NAME.fullmatch(b.text) or _GOES_ON.match(after) or after == "v"))
        if on:
            space = "" if subparagraph or _GOES_ON.match(b.text) or before[-1:] in tuple("‘“([") else " "
            out[-1] = Block(out[-1].number, out[-1].dot, before + space + b.text)
        else:
            out.append(b)
    return out


def _numbered(blocks: list[Block], chain: list[int]) -> list[str]:
    out = []
    for i, end in zip(chain, [*chain[1:], len(blocks)]):
        whole = _put_together(blocks[i:end])
        own, headings = _split_headings(whole) if end < len(blocks) else (whole, [])
        if not own:
            own, headings = whole, []
        out.append(BREAK.join([f"{own[0].number}. {own[0].text}", *map(_shown, own[1:])]))
        out += [f"## {h}" for h in headings]
    return out


# ── EUR-Lex texts under English headings ──────────────────────────────────────

_NOT_BEFORE_NUMBER = re.compile(
    r"\b(?:Articles?|Arts?\.?|Nos?\.?|Cases?|Annex(?:es)?|Chapters?|Titles?|Parts?|Regulations?|Directives?|Decisions?|Sections?|Class(?:es)?"
    r"|Headings?|Questions?|Protocols?|paragraphs?|paras?\.?|points?|pages?|pp?\.|and|to|or|of|than|by|in|on|at|from|for|the|least|about|L|C|ECR|OJ|EUR|ECU"
    r"|DM|BEF|FF|that|with|these|those|all|its|their|which|when|where|was|were|are|is|has|have|had|be|been|only|after|before|between|other|following|last|first"
    r"|some|under|within|over|up|into|as|if|not|no|every|each|any)\s*$|[,/-]\s*$|\d\s*$", re.I)


def _mend(s: str) -> str:
    """Spaces as the old typists set them: 'ART . 30 )' and 'OPTICIEN' S', or none where a line ended."""
    s = re.sub(r"\++(?=\d|[A-Z])", "", s)
    s = re.sub(r"(?<=\S) +([.,;:])(?=\s|$)", r"\1", s)
    s = re.sub(r"\( +", "(", re.sub(r" +\)", ")", s))
    s = re.sub(r"(?<=\w)' s\b", "'s", re.sub(r"(?<=\w)' S\b", "'S", s))
    s = s.replace(" ° ", " – ")
    s = re.sub(r"(?<=[a-z]{3})\((?=[A-Z][A-Za-z]{2})", " (", s)
    s = re.sub(r"(?<=\)),?(?=(?:hereby|in answer)\b)", " ", s)
    return re.sub(r",(?=[A-Z]{3}|[A-Za-z][a-z]{2})", ", ", s)


_IN_TEXT = re.compile(r"(?:(?<![\w/,-])(?<!\d\.\d)|(?<=[a-z)]))(\d{1,4})(?: {1,3}(?=[A-ZÀ-Þ\"'`‘“(\[])|(?=[A-Z][A-Za-z]))(?!(?:" + "|".join(_MONTHS) + r")\b)")


def _sure(before: str) -> float:
    """How sure it is that a number begins a paragraph, from what stands before it."""
    if not before.strip() or before.endswith("  ") or re.search(r"[A-Za-z\"'’)][.;:?!][)\"'’]*\s?$", before):
        return 1
    if re.search(r"\d[.;]$|\d/\d+ +$", before):                     # 'until 1991.8 During', 'No 3950/92 8 The plea'
        return 0.4
    if before[-1] == " " and _NOT_BEFORE_NUMBER.search(before):
        return 0.1 if re.search(r"\b(?:Directive|Regulation|Decision) +$", before) else 0
    return 0.3 if before.upper() == before else 0.8                # after a heading: 'Facts2 In the Decision'


def _separate(line: str, last: int, numbered: bool) -> tuple[list[Block], int]:
    """One long line as blocks: at each paragraph number in turn, and wherever two spaces mark a line's end."""
    line = re.sub(r"(?<=[a-z]{3}[.;:])(?=[A-Z][a-z])|(?<=[.;:])(?=\d{1,2}\. [A-Z])", "  ", line)
    pieces: list[tuple[int | None, str]] = []
    pos, number = 0, None
    if numbered:
        found = [(m, w) for m in _IN_TEXT.finditer(line) if (w := _sure(line[max(0, m.start() - 24):m.start()]))]
        chain = _best_chain([(int(m[1]), w) for m, w in found], last, _UNREADABLE)
        for k in chain if last or len(chain) > 1 else []:         # a single number in the grounds is a quantity
            m = found[k][0]
            pieces.append((number, line[pos:m.start()]))
            pos, number = m.end(), int(m[1])
        last = number or last
    pieces.append((number, line[pos:]))
    out: list[Block] = []
    for at, (number, piece) in enumerate(pieces):
        parts = [p for p in re.split(r" {2,}(?![.,;:)])", _mend(piece)) if p.strip()]
        if parts and at < len(pieces) - 1 and (m := re.fullmatch(r"(.*[.;:?!)\"'’])\s*([A-Z][^.;:?!]{2,150})", parts[-1].strip(), re.S)):
            parts[-1:] = [m[1], m[2]]                             # 'of the Statute.Facts2 In': a heading before a number
        for k, part in enumerate(parts):
            out += _blocks([part]) if k or number is None else [Block(number, False, _squeeze(part))]
    return out, last


def _sectioned(text: str) -> list[tuple[str, list[str]]] | None:
    """[(heading, lines)] of a EUR-Lex text, the list of headings at its top left out."""
    heading = re.compile(r"^[ \t]*(" + "|".join(_SECTIONS) + r")[ \t]*$", re.M)
    marks = list(heading.finditer(text))
    out = []
    for m, end in zip(marks, [*(m.start() for m in marks[1:]), len(text)]):
        if lines := _lines(text[m.end():end]):
            out.append((m[1], lines))
    names = [name for name, _ in out]
    return out if "Operative part" in names and ("Parties" in names or "Grounds" in names) else None


def _read_sections(sections: list[tuple[str, list[str]]], eurlex_lines: bool) -> tuple[list[str], dict[str, list[Block]]]:
    """(the body's parts, the blocks of each section). The grounds and the decision on costs are numbered as one."""
    body, by_name, last = [], {}, 0
    for name, lines in sections:
        numbered, blocks = name in _NUMBERED_SECTIONS, []
        if eurlex_lines:
            for line in lines:
                more, reached = _separate(line.replace("\xa0", " "), last, numbered)
                blocks += more
                last = reached if numbered else last
            chain = [i for i, b in enumerate(blocks) if b.number is not None and not b.dot]
        else:
            blocks = _blocks(lines)
            chain = _chain(blocks, True, last) if numbered else []
            last = blocks[chain[-1]].number if chain else last
        by_name.setdefault(name, []).extend(blocks)
        body.append(f"## {name}")
        if numbered and chain:
            before, headings = _split_headings(blocks[:chain[0]])
            body += [_listed([b]) for b in before] + [f"## {h}" for h in headings] + _numbered(blocks, chain)
        elif numbered:                                            # the first decades had no numbers
            body += [_listed([b]) for b in blocks]
        else:
            body.append(_listed(blocks) if name in ("Keywords", "Summary") else BREAK.join(map(_shown, _put_together(blocks) if name == "Operative part" else blocks)))
    return body, by_name


# ── Judgments as the court's own site has them ────────────────────────────────

def _without_contents(blocks: list[Block]) -> list[Block]:
    at = next((i for i, b in enumerate(blocks) if re.fullmatch(r"Table of contents", b.text, re.I)), None)
    if at is None or at + 1 >= len(blocks):
        return blocks
    first = _shown(blocks[at + 1]).casefold()
    again = next((i for i in range(at + 2, len(blocks)) if _shown(blocks[i]).casefold() == first), None)
    if again is None:                                             # at the end: only the note on the language follows
        again = next((i for i in range(at + 1, len(blocks)) if "Language of the case" in blocks[i].text), len(blocks))
        if again - at > 600 or at < len(blocks) / 2:
            return blocks
    return blocks[:at] + blocks[again:]


def _operative_at(blocks: list[Block], start: int) -> int | None:
    after = [i for i in range(len(blocks) - 1, start - 1, -1) if blocks[i].number is None]
    for i in after:
        if _OPERATIVE.match(blocks[i].text) and not re.match(r"(?:On|For) th\w+ (?:grounds|reasons),? (?!the\b|THE\b|hereby)\w+ ", blocks[i].text):
            return i
    for i in after:                                               # nothing but the decision itself
        if re.match(r"hereby\b|in (?:answer|reply) to\b.*\bhereby\b", blocks[i].text) or re.search(r"gives the following opinion:$", blocks[i].text, re.I):
            return i - 1 if i > start and re.match(r"THE [A-Z ]+(?:\(|$)", blocks[i - 1].text) else i
    return None


def _read_judgment(blocks: list[Block], short: bool) -> tuple[list[str], list[Block]]:
    """(the body's parts, the blocks of the operative part)."""
    plain, dotted = _chain(blocks, False), _chain(blocks, True)
    chain = [] if short else plain if len(plain) >= 3 or len(plain) >= len(dotted) else dotted
    if short:
        at = next((i for i, b in enumerate(blocks) if re.fullmatch(r"Operative part:?|Held:?", b.text) or b.text.startswith("Held: ")), None)
        at = _operative_at(blocks, 0) if at is None else at
    else:
        at = _operative_at(blocks, chain[-1] + 1 if chain else 0)
        if at is not None:
            chain = [i for i in chain if i < at]
    main, operative = blocks[:at] if at is not None else blocks, blocks[at:] if at is not None else []
    if chain:
        before, headings = _split_headings(main[:chain[0]])
        body = [_listed([b]) for b in before] + [f"## {h}" for h in headings] + _numbered(main, chain)
    elif short:
        body = _short_body(main)
    else:
        body = [_listed([b]) for b in main]
    if operative:
        if short and re.fullmatch(r"Operative part:?", operative[0].text):
            operative = operative[1:]
        if operative:
            body += ["## Operative part", BREAK.join(re.sub(r"^\W+(?=Languages? of the case)", "", _shown(b)) for b in _put_together(operative))]
    return body, operative


def _short_body(blocks: list[Block]) -> list[str]:
    out: list[str] = []
    for b in blocks:
        if b.number is not None and out and not out[-1].startswith("## "):
            out[-1] += BREAK + _listed([b])                       # an item of the summary, not a paragraph of the judgment
        elif b.number is not None:
            out.append(_listed([b]))
        elif re.fullmatch(r"Re:?|Summary", b.text):
            out.append(f"## {b.text.rstrip(':')}")
        else:
            out.append(b.text)
    return out


# ── What the ruling says about itself ─────────────────────────────────────────

_ROLE = re.compile(r"\W*(?:the )?(?:appl?icants?|appellants?|defendants?|claimants?|respondents?|interveners?|third part\w+|plaintiffs?|part(?:y|ies)\b"
                   r"|other part\w+|represented by|assisted by|established|residing|having|interested part\w+|with an? address|acting as|supported by|and$|and others\W*$"
                   r"|in the (?:proceedings|case)|intervening|full text)", re.I)
_CUT = re.compile(r",? \(?(?:established (?:in|at)|residing (?:in|at)|represented (?:\w+ )?by|having its|with an? address|whose registered|acting (?:as|by)|assisted by"
                  r"|(?:a )?(?:former )?(?:official|member of|temporary|servant|agent) |formerly |a company|an association|a national of|domiciled|living in|of \d)", re.I)
_BEGINS_TEXT = re.compile(r"(?:ACTIONS?|APPEALS?|REQUESTS?|REFERENCES?|APPLICATIONS?|PROCEEDINGS|TWO |THREE )\b")
_COMPOSED = re.compile(r"(?:THE (?:COURT|GENERAL COURT|CIVIL|EUROPEAN UNION CIVIL|PRESIDENT|TRIBUNAL|VICE)|composed of|having regard|gives the following)")
_MOST_NAMES = 4


def _name(text: str) -> str | None:
    name = re.sub(r"\s*\(C-\d+/\d+[^)]*\)$", "", _CUT.split(text, maxsplit=1)[0].strip(" ,;:"))
    return name if 0 < len(name) < 250 and re.match(r"[\w‘“\"(]", name) and not name[0].islower() else None


def _names(blocks: list[Block]) -> list[str]:
    out: list[str] = []
    for b in blocks:
        if re.match(r"\W*(?:supported by|(?:the )?interven|and by\b|interested part)", b.text, re.I):
            break
        if not _ROLE.match(b.text) and not _BEGINS_TEXT.match(b.text) and (name := _name(b.text)) and name not in out:
            out.append(name)
    return out[:_MOST_NAMES] + ["and Others"] if len(out) > _MOST_NAMES else out


def _parties(blocks: list[Block]) -> tuple[list[str], list[str]]:
    """From the lines between 'In Case …' and the names of the judges."""
    opening = re.compile(r"(?:In )?(?:Joined )?Cases?,? (?:[CTF]\s?-\s?)?\d+[^\s,]*(?: (?:PPU|P|RENV|REV)\b)?(?:(?:,| and| to)*\s*(?:[CTF]\s?-\s?)?\d+/\d+(?: P\b)?)*[,.]*\s*", re.I)
    start = next((i for i, b in enumerate(blocks[:40]) if opening.match(b.text) and re.match(r"In |[^(]{0,60}$", b.text)), None)
    if start is None:
        return [], []
    end = next((i for i in range(start + 1, min(len(blocks), start + 400)) if _COMPOSED.match(blocks[i].text)), min(len(blocks), start + 60))
    head = [b for b in [Block(None, False, opening.sub("", blocks[start].text, count=1)), *blocks[start + 1:end]] if b.text]
    if v := next((i for i, b in enumerate(head) if re.fullmatch(r"\W*(?:v|versus|and)\W*", b.text, re.I) and i), None):
        first = next((i + 1 for i in range(v - 1, -1, -1) if _BEGINS_TEXT.match(head[i].text)), 0)
        stop = next((i for i in range(v + 1, len(head)) if re.match(r"\W*(?:defendants?|interven\w+|supported by|respondents?)\b", head[i].text, re.I)
                     or _BEGINS_TEXT.match(head[i].text) or head[i].text[:1] == "("), len(head))
        return _names(head[first:v]), _names(head[v + 1:stop])
    if other := next((i for i, b in enumerate(head) if re.match(r"the other part(?:y|ies) to the proceedings", b.text, re.I)), None):
        first = next((i + 1 for i in range(other - 1, -1, -1) if _BEGINS_TEXT.match(head[i].text)), 0)
        return _names(head[first:other]) or _names(head[:other]), _names(head[other + 1:])
    for i, b in enumerate(head):
        if m := re.search(r"\bproceedings (against|brought by|concerning|initiated by)\b\s*(.*)|\b(issued against|in respect of|application of|relating to|proceedings)$", b.text):
            names = [n] if m[2] and (n := _name(m[2])) else _names(head[i + 1:])
            return ([], names) if (m[1] or m[3]) in ("against", "issued against", "in respect of") else (names, [])
    role = next((i for i, b in enumerate(head) if re.match(r"\W*(?:applicants?|appellants?)\b", b.text)), 0)
    return _names(head[:role]), []


def _parties_in_title(names: str) -> tuple[list[str], list[str]]:
    parts = re.split(r"\s+v\.?\s+", names.strip(" .-–—"), maxsplit=1)
    if len(parts) == 2:
        return [parts[0].strip()], [parts[1].strip()]
    if m := re.match(r"Criminal proceedings against (.+)", names.strip(" .-–—")):
        return [], [m[1]]
    return ([names.strip(" .-–—")] if names.strip(" .-–—") else []), []


def _subjects(text: str, dash: str = r"\s*[—–]\s*|\s+-\s+") -> list[str]:
    inner = text.strip()
    while len(inner) > 1 and inner[0] in "(‘‛'«“" and inner[-1] in ")’'»”":
        inner = inner[1:-1].strip()
    out = [s.strip(" .‛‘") for s in re.split(dash, inner.lstrip("(‘‛«").strip())]
    return list(dict.fromkeys(s for s in out if 2 < len(s) < 250))[:25]


def _operative_text(blocks: list[Block]) -> str | None:
    """What was decided, without 'On those grounds …' before it and the signatures after it."""
    items: list[str] = []
    started = bool(blocks) and not any(_DECIDES.search(b.text) or _OPERATIVE.match(b.text) for b in blocks)     # a heading said it already
    for b in _put_together(blocks):
        text = b.text if b.number is None else f"{b.number}. {b.text}"
        if not started and b.number is None:
            if not (m := _DECIDES.search(text)):
                continue
            started, text = True, text[m.end():]
        started = True
        if _NOT_OPERATIVE.search(text[:60]):
            break
        if b.number is None and len(text.split()) <= 5 and not _ENDS.search(text) and (items or _NAME.fullmatch(text) and not text.isupper()):
            break                                                 # a judge's name
        if text:
            items.append(text)
    return " ".join(items) or None


def _printed_day(texts: list[str]) -> date | None:
    """From a line that is a date, or from a title: 'Judgment of the Court of 5 April 1979'."""
    for text in texts:
        if m := re.match(rf"(?:(?:Judgment|Order|Opinion|Decision|Ruling)\b.{{0,150}}?(?:\bof|,|\)) ?)?{_DATE}\b", text, re.S):
            try:
                return date(int(m[3]), _MONTHS.index(m[2]) + 1, int(m[1]))
            except ValueError:
                return None
    return None


def settle_day(listed: date, printed: date | None, ecli_year: int | None) -> date | None:
    """The ruling's date, or None when the text is another ruling in the same case.

    The date on the ruling beats the list, unless only its year is off and the ECLI has the year of the list."""
    if printed is None or printed == listed:
        return listed
    if ecli_year is not None and printed.year != ecli_year:
        return listed if (printed.day, printed.month) == (listed.day, listed.month) else None
    return printed if printed.year != listed.year or abs(printed - listed) <= _MISTAKEN_BY else None


def _numbers(front: str, listed: list[str]) -> list[str]:
    own = [clean_number(n) for n in listed]
    joined = joined_numbers(front)
    return joined if any(_same_case(own[0], n) for n in joined) and len(joined) >= len(own) else own


def _is_about(text: str, listed: list[str], printed: date | None, day: date) -> bool:
    """The text has the case's number at its beginning, or the ruling's date (some numbers are misprinted)."""
    if printed == day:
        return True
    m, flat = re.search(r"(\d+)/(\d+)", clean_number(listed[0])), " ".join(text.split())
    return bool(m and re.search(rf"(?<!\d){m[1]}\s?[/-]\s?(?:19|20)?{m[2]}(?!\d)", flat[:12000])
                or re.search(rf"(?<!\d){day.day} {_MONTHS[day.month - 1]} {day.year}\b", flat))


# ── A whole ruling ────────────────────────────────────────────────────────────

def read_ruling(raw: str, listed: list[str], day: date, ecli: str | None = None) -> Ruling | None:
    """The ruling, or None when the text is about something else than the case it is filed under."""
    text = _tidy(raw)
    r = _read_eurlex(text, listed, day) if (sections := _sectioned(text)) and not _CAPITAL_TITLE.search(text[:400]) else None
    if r is None and (not sections or _CAPITAL_TITLE.search(text) or _SENTENCE_TITLE.search(text[:3000])):
        r = _read_curia(text, listed, day)
    year = re.search(r":(\d{4}):\d+$", ecli or "")
    settled = r and settle_day(day, r.day, int(year[1]) if year else None)
    return replace(r, day=settled) if settled else None


def _read_eurlex(text: str, listed: list[str], day: date) -> Ruling | None:
    sections = _sectioned(text)
    top = text[:text.index(sections[0][0])] if sections else ""
    title = next((line for line in top.split("\n") if re.match(r"\s*(?:Judgment|Order|Opinion|Ruling|Decision)\b", line)), "")
    if not title and _SENTENCE_TITLE.search(text[:3000]) and not _NOTICE.match(text):
        return None                                               # a judgment published as a summary
    body, by_name = _read_sections(sections, eurlex_lines=bool(title) or bool(_NOTICE.match(text)))
    parts = [p.strip(" .") for p in re.split(r"\s{2,}-\s{2,}", title.replace("\xa0", " ").strip())]
    printed = _printed_day(parts[:1])
    if not _is_about(title + " " + text, listed, printed, day):
        return None
    if title:
        applicants, defendants = _parties_in_title(parts[1]) if len(parts) > 2 else ([], [])
        subjects = [s for p in parts[2:-1] if not re.match(r"References? for a preliminary ruling:", p) for s in _subjects(p)]
        front = parts[-1]
    else:
        (applicants, defendants), subjects = _parties(by_name.get("Parties", [])), []
        front = " ".join(b.text for b in by_name.get("Parties", [])[:3])
    report = re.search(r"European Court reports[^\n]{0,20}? (\d{4}) Page ([\w-]+)", top)
    kind = _KINDS[title.split()[0].lower()] if title else "Dómur"
    operative = by_name.get("Operative part", [])
    decided = _operative_text(operative)
    if not decided and not any(_DECIDES.search(b.text) for b in operative):
        decided = _squeeze(" ".join(map(_shown, operative))) or None
    return Ruling(kind, printed or day, _numbers(front, listed), "\n\n".join(body), applicants, defendants, subjects,
                  decided, f"European Court reports {report[1]} Page {report[2]}" if report else None,
                  operative_missing=bool(operative) and not decided)


def _read_curia(text: str, listed: list[str], day: date) -> Ruling | None:
    title = _CAPITAL_TITLE.search(text)
    ahead = ""
    if title:
        ahead, text = text[:title.start()], text[title.start():]
    elif _ADVOCATE.match(text):
        return None
    lead = re.search(r"^[ \t]*Summary of the (?:Judgment|Order)[ \t]*$", ahead, re.M)
    blocks = _without_contents(_blocks(_lines(_LANGUAGE.sub("", text))))
    if not blocks:
        return None
    texts = [b.text for b in blocks[:16]]
    printed = _printed_day(texts[:5])
    if not _is_about(ahead[:200] + text, listed, printed, day):
        return None
    word = re.match(r"\W*(judgment|order|opinion|decision|ruling)\b", texts[0], re.I)
    flat = _squeeze(text)
    short = "gives the following" not in flat and len(_chain(blocks, False)) < 3
    body, operative = _read_judgment(blocks, short)
    summary_only = short and (bool(_SENTENCE_TITLE.match(texts[0])) or "## Summary" in body or any(t.startswith("Held:") for t in (b.text for b in blocks)))
    if summary_only and (m := re.match(rf".*?{_DATE}\s*[–—-]\s*(.+)", texts[0])):
        applicants, defendants = _parties_in_title(re.sub(r"\s*\(Case.*$", "", m[4]))
        after = next((i for i, t in enumerate(texts) if re.search(r"\(?(?:Joined )?Cases? ", t)), 0)
        subjects = _subjects(texts[after + 1]) if after + 1 < len(texts) else []
    else:
        applicants, defendants = _parties(blocks)
        about = next((t for t in texts[1:] if t[:1] in "(‛‘«" and re.search(r"[—–-]", t)), "")
        subjects = _subjects(about)
    if lead:
        summary = _blocks(_lines(ahead[lead.end():]))
        body = ["## " + lead[0].strip(), _listed(summary), "## Judgment", *body] if summary else body
    return Ruling(_KINDS[word[1].lower()] if word else "Dómur", printed or day, _numbers(" ".join(b.text for b in blocks[:12]), listed),
                  "\n\n".join(body), applicants, defendants, subjects, decided := _operative_text(operative), None, summary_only,
                  operative_missing=bool(operative) and decided is None)
