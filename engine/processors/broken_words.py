"""Mend words that a PDF's text layer broke with a stray space: "va nrækslu", "Tilkynnin g", "/199 9".

A broken word cannot be found by searching for it. The Icelandic word list (BÍN) is the judge: neighbours are
joined only when that turns something that is not a word into a word. Two halves that are words on their own
("skaða bætur") are left apart, and so is everything that BÍN does not know when joined.
"""
from __future__ import annotations

import re
from functools import lru_cache

from islenska import Bin

# add_legur would accept any scrap in front of "-legur", add_negation any adjective after "ó".
_compounds = Bin(add_negation=False, add_legur=False)
_listed = Bin(add_negation=False, add_legur=False, add_compounds=False)

_WORD = re.compile(r"[A-Za-zÁÉÍÓÚÝÐÞÆÖáéíóúýðþæö]+")
# BÍN lists letters, interjections and rarities that in a broken text are nearly always fragments ("ha fi",
# "va r"), so words of one or two letters count only when they are in this list.
_SHORT = frozenset("á í ó æ að af al án ás át áð ál ár bú bý bæ dó ef ei el en er ég fá fé fæ ís já jú kú lá má ná né nú ný "
                   "of og ok óx ól ók ós ró sá sé sú sí tá té um úr út vé ýr þá þó þú æð öl ör öx".split())
_ABBREVIATIONS = frozenset("bls ca cm dags ehf fl fskj gr hdl hf hrl kg kl klst km kr lögfr lögm m2 málsl mgr mm mr nr nk ohf os "
                           "sbr sf skv sl smnl ss st svo tl tölul ufl vsl þe þús".split())
_SPACED = re.compile(r"(?<!\w)[^\W\d_](?: {1,2}[^\W\d_]){4,}(?!\w)")
_INITIALS = re.compile(r"[^\W\d_]\.[^\W\d_]")                                                    # a.m.k., m.a.
_MOST_PARTS = 6
# A unit after a number ("1,33 g af", "835 m á hæð") is not half a word ("gaf", "má"). It is known by what follows it.
_MEASURED = re.compile(r"m á (?:hæð|breidd|lengd|dýpt|sek|klst|klukku|kant|hvor|hver|milli|eftir|undan)")
_AFTER_UNIT = re.compile(r"[glm] (?:af|að|er|en|og|um|úr|með|við|frá|til|eða|sem|inni|áður|undir|yfir)\b")

_NUMBERS = [
    re.compile(r"(?<=/)((?:19|20)\d|[12]|19|20) (\d{1,3})(?!\d)"),                        # 177/199 9, 165/1 999
    re.compile(r"(?<=\d\.)((?:19|20)\d|[12]|19|20) (\d{1,3})(?!\d)"),                     # 17.8.1 998
]
_MONTH = re.compile(r"(?<!\d)(\d{1,2}\.1) ([0-2]\.(?:19|20)\d\d)(?!\d)")                 # 31.1 0.1995


@lru_cache(200_000)
def _is_word(w: str) -> bool:
    if len(w) == 1 and w.isupper() or w.isupper() and len(w) > 1:       # M, V: the parties; and headings
        return True
    low = w.lower()
    if low in _ABBREVIATIONS:
        return True
    if len(w) <= 2:
        return low in _SHORT
    return _is_listed(w) or _is_compound(w)


@lru_cache(200_000)
def _is_listed(w: str) -> bool:
    return bool(_listed.lookup(w)[1])


@lru_cache(200_000)
def _is_compound(w: str) -> bool:
    """Two listed words put together. BÍN will also build words out of scraps ("ó-knar-aðili")."""
    entries = _compounds.lookup(w)[1]
    parts = entries[0].ord.split("-") if entries else []
    return len(parts) == 2 and min(map(len, parts)) >= 4


def _join_cost(parts: list[str]) -> float | None:
    if len(parts) == 1:
        return 0.0 if _is_word(parts[0]) else 1.0
    if any(p != p.lower() for p in parts[1:]):
        return None
    whole, cost = "".join(parts), 0.1 * (len(parts) - 1)
    if whole.lower() in _SHORT | _ABBREVIATIONS:
        return cost
    if len(whole) < 3:
        return None
    if _is_listed(whole):
        return cost
    return cost + 0.3 if _is_compound(whole) else None


def _best(words: list[str]) -> list[int]:
    """How many of `words` go into each word of the text, at the least cost."""
    best: list[tuple[float, list[int]]] = [(0.0, [])]
    for end in range(1, len(words) + 1):
        options = []
        for size in range(1, min(_MOST_PARTS, end) + 1):
            cost = _join_cost(words[end - size:end])
            if cost is not None:
                before = best[end - size]
                options.append((before[0] + cost, before[1] + [size]))
        best.append(min(options, key=lambda o: o[0]))
    return best[-1][1]


def _is_unit(line: str, at: int) -> bool:
    number = re.search(r"(?<![\d.,])[\d.,]*\d $", line[max(0, at - 12):at])
    if not number:
        return False
    if _MEASURED.match(line, at) or "," in number[0] and re.match(r"[glm] (?:á|í)\b", line[at:at + 4]):
        return True
    return bool(_AFTER_UNIT.match(line, at)) and not re.fullmatch(r"(?:1\d|20)\d\d ", number[0])                    # a year


def _runs(line: str) -> list[list[re.Match]]:
    """Neighbouring words with one space between them and nothing else."""
    runs: list[list[re.Match]] = []
    for m in _WORD.finditer(line):
        before, after = line[m.start() - 1:m.start()], line[m.end():m.end() + 1]
        if before and before in ".-–/'\xad0123456789" or after and after in "-–/'\xad0123456789" or _INITIALS.match(line, m.start()):
            runs.append([])
        elif m[0] in ("g", "l", "m") and _is_unit(line, m.start()):
            runs.append([])
        elif runs and runs[-1] and line[runs[-1][-1].end():m.start()] == " ":
            if len(m[0]) == 1 and after == "." and _is_word(runs[-1][-1][0]):       # "í lið a.", "sömu laga r."
                runs.append([])
            else:
                runs[-1].append(m)
        else:
            runs.append([m])
    return [r for r in runs if len(r) > 1]


def _mend_line(line: str) -> tuple[str, int]:
    n = 0

    def spaced(m: re.Match) -> str:
        nonlocal n
        whole = m[0].replace(" ", "")
        if not _is_listed(whole):
            return m[0]
        n += 1
        return whole

    line = _SPACED.sub(spaced, line)
    for rx in (*_NUMBERS, _MONTH):
        def number(m: re.Match) -> str:
            nonlocal n
            if rx is not _MONTH and len(m[1] + m[2]) != 4:
                return m[0]
            n += 1
            return m[1] + m[2]
        line = rx.sub(number, line)

    gaps = []
    for run in _runs(line):
        words = [m[0] for m in run]
        if all(map(_is_word, words)):
            continue
        at = 0
        for size in _best(words):
            gaps += [m.end() for m in run[at:at + size - 1]]
            n += size > 1
            at += size
    for g in reversed(gaps):
        line = line[:g] + line[g + 1:]
    return line, n


def mend(text: str) -> tuple[str, int]:
    """The text with its broken words whole, and how many they were."""
    lines = [_mend_line(x) for x in text.split("\n")]
    return "\n".join(x for x, _ in lines), sum(n for _, n in lines)
