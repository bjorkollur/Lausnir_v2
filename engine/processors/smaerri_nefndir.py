"""Read rulings of the smaller bodies as urlausnir.is gives them: number, date, kind, summary and clean text.

Each body writes in its own way, so each has its own reader in READERS. A reader takes the row of the list and the raw
text and returns a Ruling. What nobody states is left empty with the reason in `problem`; nothing is guessed.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from typing import Any, NamedTuple
from urllib.parse import unquote

from engine.processors.broken_words import mend

MONTHS = ["janúar", "febrúar", "mars", "apríl", "maí", "júní", "júlí", "ágúst", "september", "október", "nóvember", "desember"]
_DATE = r"(\d{1,2})\.\s*(?:(\d{1,2})\.\s*(\d{4})|(" + "|".join(MONTHS) + r")\s+(\d{4}))"
_MONTH_YEAR = re.compile(r"\b(" + "|".join(rf"{m[:3]}(?:{m[3:]}|\.)" if m[3:] else m for m in MONTHS) + r")\s+(\d{4})[^\w\n]*$", re.I | re.M)
_LONGEST_SUMMARY = 1500


class Ruling(NamedTuple):
    number: str | None
    day: date | None
    kind: str
    summary: str | None
    text: str
    problem: str | None = None                                         # what is wrong with the date
    extra: dict[str, Any] = {}
    keywords: list[str] = []
    incomplete: str | None = None                                      # what the text lacks


# ── Common parts ──────────────────────────────────────────────────────────────

_NAMED = (r"(?:Reifun|Kæra|Kæruefni|Málsatvik(?: og málsmeðferð)?|Málavextir|Málsmeðferð|Málsástæður[^.]{0,60}|Sjónarmið[^.]{0,60}|Lagarök|Forsaga"
          r"|Forsendur(?: nefndarinnar)?(?: og niðurstaða)?|Rökstuðningur|Niðurst(?:aða|öður)[^.]{0,40}|Úrskurðarorð|ÚRSKURÐ(?:UR|ARORÐ)?|Álitsorð|Ákvörðunarorð|Stjórnsýslukæra)")
_HEADING = re.compile(rf"(?:[IVX]+\.?\s*|\d{{1,2}}\.\s*)?{_NAMED}\s*[:.]?|[IVX]+\.?", re.I)
_SPACED = re.compile(r"(?<!\w)[A-ZÁÉÍÓÚÝÞÆÖÐ](?:\s+[A-ZÁÉÍÓÚÝÞÆÖÐ]){4,}(?!\w)")


def _day(m: re.Match | None) -> date | None:
    if not m:
        return None
    day, month, year, name, named_year = m.groups()[-5:]
    try:
        return date(int(year or named_year), int(month) if month else MONTHS.index(name.lower()) + 1, int(day))
    except ValueError:
        return None


def _listed(row: dict) -> date | None:
    value = row.get("dagsetning")
    return date.fromisoformat(value) if value and value != "None" else None


def _number(row: dict) -> str | None:
    return " og ".join(row.get("akvordunarnr") or row.get("malsnr") or []) or None


def _kind(row: dict) -> str:
    return row["tegund"].split()[0].capitalize()


def _closed_up(text: str) -> str:
    """'Ú R S K U R Ð U R' as one word."""
    return _SPACED.sub(lambda m: re.sub(r"\s", "", m[0]), text)


def _sentence(text: str) -> str:
    text = " ".join(text.split()).strip(" .–-")
    return f"{text}." if text else ""


def _cut(text: str) -> str | None:
    if len(text) > _LONGEST_SUMMARY:
        text = text[:_LONGEST_SUMMARY - 2].rpartition(" ")[0] + " …"
    return text or None


def web(raw: str) -> list[str]:
    """The paragraphs of a web page saved as wrapped lines."""
    raw = raw.replace("\xa0", " ").replace("\r", "")
    out = [_closed_up(" ".join(p.split())) for p in re.split(r"\n\s*\n", raw)]
    return [p for p in out if re.search(r"\w", p) and p != "Til baka"]


def _marked(paragraphs: list[str]) -> str:
    return "\n\n".join(f"## {p}" if _HEADING.fullmatch(p) else p for p in paragraphs)


def pdf(raw: str) -> str:
    """The text of a PDF, broken words mended, page numbers gone and headings on lines of their own marked."""
    lines = [re.sub(r"[ \t]+", " ", x).strip() for x in raw.replace("\xa0", " ").replace("\r", "").split("\n")]
    text = _closed_up(mend("\n".join(x for x in lines if not re.fullmatch(r"-?\s*\d{1,4}\s*-?|_{3,}", x)))[0])
    text = "\n".join(f"\n## {x}\n" if x and _HEADING.fullmatch(x) and not re.fullmatch(r"[IVX]", x) else x for x in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _section(text: str, heading: str, last: bool = True) -> str:
    """What stands under a marked heading, up to the next one or the place and date."""
    found = list(re.finditer(rf"^## (?:[IVX\d]+\.?\s*)?{heading}\W*\n(.*?)(?=^## |^\W*Reykjav[ií]k,?\s*\d|\Z)", text, re.M | re.S | re.I))
    return " ".join(found[-1 if last else 0][1].split()) if found else ""


# ── One reader for each body ──────────────────────────────────────────────────

def _tollstjori(row: dict, raw: str) -> Ruling:
    """skatturinn.is. The month in the list is always January; the date stands on the page, below the title."""
    ps = [p for p in web(raw) if p != "Úrskurðir tollgæslustjóra"]
    if ps and re.match(r"Úrskurður\b[^.]{0,8}\.?\s*\d+/\d{4}", ps[0]):
        ps = ps[1:]
    at = next((i for i, p in enumerate(ps[:6]) if re.fullmatch(_DATE, p)), None)
    title, day = " ".join(ps[:at]) if at else "", _day(re.fullmatch(_DATE, ps[at])) if at is not None else None
    if at is not None:
        ps = [title, *ps[at + 1:]] if title else ps[at + 1:]
    text = _marked(ps)
    summary = _cut(" ".join(filter(None, [_sentence(title), _section(text, "Reifun", last=False)])))
    return Ruling(_number(row), day, "Úrskurður", summary, text, None if day else "Dagsetning kemur hvergi fram í úrskurðinum")


def _rikistollanefnd(row: dict, raw: str) -> Ruling:
    text = pdf(raw)
    head, tail = text[:400], text[-600:]
    place = r"Reykjavík,?\s*(?:þann\s+)?"
    day = _listed(row) or _day(re.search(place + _DATE, head, re.I)) or _day(re.search(place + _DATE, tail, re.I))
    top = re.split(r"(?:^|\n)\s*(?:Með\b|Kært er\b.{0,40}\bmeð|Hinn\b|Þann\b|Lög nr\.)", text, maxsplit=1)[0]
    top = re.sub(r"(?:Reykjavík,?\s*)?" + _DATE, "", re.sub(r"Úrskurður\s*(?:nr\.?)?\s*\d+/\d{4}\s*\.?", "", top, count=1, flags=re.I), count=1)
    topics = [m[1].strip(" .") for m in re.finditer(r"^•\s*(\S.{2,60}?)\s*$", top, re.M)]
    top = re.sub(r"^•.*$", "", top, flags=re.M)
    subject = re.sub(r"^\W*(?:##\s*)?(?:Kærandi:.{1,60}?)?Kæruefni\s*:?\s*", "", " ".join(top.split()))
    summary = _cut(_sentence(re.sub(r"^\W+", "", subject))) if 10 < len(subject) < 1200 else None
    return Ruling(_number(row), day, "Úrskurður", summary, text, None if day else "Dagsetning kemur hvergi fram í úrskurðinum", keywords=topics)


_LETTERHEAD = re.compile(r"^(?:NEFND UM EFTIRLIT MEÐ LÖGREGLU|.*\b10\d Reykjavík|Sími\b.*|Netfang\b.*|Tilv\.?:?.*)$", re.M)


_SAYS_SOMETHING = re.compile(r"\b(?:tilefni|aðhafast|nefnd\w*|telur|vísað|vísa[rst]*|sen[dt]\w*|bein\w+|er|eru|var|verð\w+)\b", re.I)


def unscribbled(conclusion: str) -> str:
    """The conclusion without what the scanner made of the signatures and blacked-out names after it."""
    whole = re.match(r"(.*\bvegna erindis?)\b(?!\.)(.*)$", conclusion, re.S)
    if whole and not _SAYS_SOMETHING.search(whole[2]):
        return whole[1] + "."
    parts = re.split(r"(?<=[a-záéíóúýþæöð]{3}\.)\s+", conclusion)
    while len(parts) > 1 and not _SAYS_SOMETHING.search(parts[-1]):
        parts.pop()
    return " ".join(parts)


def _logreglueftirlit(row: dict, raw: str) -> Ruling:
    text, reference = pdf(raw), re.search(r"^Tilv\.?:?\s*(\S+)\s*$", raw, re.M)
    start = re.search(r"^Ákvörðun nr\.", text, re.M)
    text = re.sub(r"\n{3,}", "\n\n", _LETTERHEAD.sub("", text[start.start():] if start else text)).strip()
    conclusion = _section(text, "Niðurstaða")
    return Ruling(_number(row), _listed(row), _kind(row), _cut(unscribbled(f"Niðurstaða: {conclusion}")) if conclusion else None, text,
                  extra={"reference": reference[1]} if reference else {},
                  incomplete=None if conclusion else "Niðurstaða nefndarinnar er ekki í textanum")


_LEADERS = re.compile(r"\s*(?:\.\s?){4,}\s*")
_NUMBERED = re.compile(r"(\d{1,2}\.(?:\d{1,2}\.?)*)\s+([A-ZÁÉÍÓÚÝÞÆÖÐ].{2,140})")


def _obyggdanefnd(row: dict, raw: str) -> Ruling:
    lines = _LEADERS.sub(lambda m: " … " if "\n" not in m[0] else m[0], pdf(raw)).split("\n")
    contents = {re.sub(r"\W", "", m[1] + m[2]).lower() for x in lines if (m := re.match(_NUMBERED.pattern + r"\s…\s\d+$", x))}
    lines = [f"\n## {x}\n" if _NUMBERED.fullmatch(x) and re.sub(r"\W", "", x).lower() in contents else x for x in lines]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    name = row.get("vefid2") or ""
    if "-Bókun" in name:
        head = re.match(r"(?:## )?(Bókun .{5,500}?)(?=\n\s*(?:\n|\())", text, re.S)
    else:
        head = re.search(r"\bmál\s+nr\.?[^\n]*\n\s*((?![\s\d])[^\d\n].{2,400}?)\n\s*" + _DATE, text[:3000], re.S | re.I)
    area = _sentence(re.sub(r"^#+ ", "", head[1], flags=re.M)) if head else None
    area = area and area[0].upper() + area[1:]
    annex = re.search(r"-Viðauki(\d?)$", name)
    number = _number(row)
    if annex:
        number = f"{number} (viðauki{f' {annex[1]}' if annex[1] else ''})"
    return Ruling(number, _listed(row), "Bókun" if "-Bókun" in name else "Úrskurður", area, text)


def _domarastorf(row: dict, raw: str) -> Ruling:
    ps = web(raw)
    text = _marked(ps)
    about = next((p for p in ps[:5] if p.startswith("Kvörtun ") and len(p) < 200), "")
    conclusion = _section(text, "Niðurstaða")
    conclusion = re.split(r"(?<=\.) (?=(?:[A-ZÁÉÍÓÚÝÞÆÖ][\w.]*,? ?){2,}$)", conclusion)[0]
    summary = " ".join(filter(None, [_sentence(about), conclusion and f"Niðurstaða: {conclusion}"]))
    if not summary and ps and ps[0].startswith("Ákvörðun um "):
        summary = _sentence(ps[0])
    elif not summary and len(text) < 2500:                             # a few lines: what was complained of and decided
        rest = [p for p in ps if not re.match(r"Mál (?:nr\.? ?)?\d|Afgrei(?:tt|dd)\b|\d{1,2}\. \w+ \d{4}|Nefndina skipuðu", p)]
        summary = " ".join(rest)
    return Ruling(_number(row), _listed(row), _kind(row), _cut(summary), text)


def _endurskodendarad(row: dict, raw: str) -> Ruling:
    text = pdf(raw)
    start = re.search(r"^\W*Reykjavík,? \d", text[:600], re.M)
    text = text[start.start():].strip() if start else re.sub(r"^(?:Endurskoðendaráð\s*)+", "", text)
    subject = re.search(r"^Efni:\s*(.{5,400}?)(?=\n\s*\n|\n(?:Endurskoðendaráð|Með|Vísað|Hinn|Þann|Í|Vegna|Samkvæmt|Ráðið|Ráðinu)\b)", text, re.M | re.S)
    if not subject:
        subject = re.search(r"^((?:Rökstutt álit|Ákvörðun|Áminning)\b.{5,300}?)(?=\n\s*\n|\n(?:Upphaf|Með|Hinn|Þann)\b)", text, re.M | re.S)
    return Ruling(_number(row), _listed(row), _kind(row), _cut(_sentence(subject[1])) if subject else None, text)


def _reikningsskil(row: dict, raw: str) -> Ruling:
    text, day, problem = pdf(raw), _listed(row), None
    month = _MONTH_YEAR.search(text[:600])
    if day is None and month:
        at = next(i for i, m in enumerate(MONTHS) if m.startswith(month[1].lower().rstrip(".")))
        day, problem = date(int(month[2]), at + 1, 1), f"Aðeins mánuður er tilgreindur í álitinu ({MONTHS[at]} {month[2]})"
    elif day is None:
        problem = "Dagsetning kemur hvergi fram í álitinu"
    rest = re.sub(r"^\s*Reikningsskila- og upplýsinganefnd\s+Álit \d+/\d+\s*$", "", text[month.end():], count=1, flags=re.M) if month else ""
    subject = re.search(r"\s*(?!## )(\S.{4,300}?)(?=\n\s*\n)", rest, re.S) if month else re.search(r"^(Álit um .{5,300}?)(?=\n\s*\n)", text, re.M | re.S)
    one_line = re.match(r"Reikningsskila- og upplýsinganefnd(?: sveitarfélaga)?\s+(\S.{5,300}?)\.?\s+Álit í máli nr", " ".join(text[:600].split()))
    subject = one_line or subject
    return Ruling(_number(row), day, "Álit", _cut(_sentence(subject[1])) if subject else None, text, problem)


def _raduneyti(row: dict, raw: str) -> Ruling:
    text = _marked(web(raw))
    number, day = _number(row), _listed(row)
    if day and number and (m := re.fullmatch(r"\d+/(\d{4})", number)) and day.year - int(m[1]) > 2:
        day = None                                                     # the day it was put on the web
    operative = _section(text, "Úrskurðarorð")
    summary = " ".join(filter(None, [_sentence(row.get("adgreiningarheiti") or ""), operative and f"Úrskurðarorð: {operative}"]))
    return Ruling(number, day, _kind(row), _cut(summary), text, None if day else "Dagsetning kemur hvergi fram í úrskurðinum")


def _efta(row: dict, raw: str) -> Ruling:
    lines = [re.sub(r"[ \t]+", " ", x).strip() for x in raw.replace("\r", "").split("\n")]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(x for x in lines if not re.fullmatch(r"[-–]?\s*\d{1,3}\s*[-–]?", x)))
    text = text[m.start():] if (m := re.search(r"ORDER\s?OF\s?THE", text)) else text.strip()
    subject = re.search(r"\n\(([^()]{8,400})\)\s*\n", text[:1200])
    return Ruling(_number(row), _listed(row), "Úrskurður", _cut(_sentence(subject[1])) if subject else None, text.strip())


def _enf(row: dict, raw: str) -> Ruling:
    text = pdf(raw)
    start = re.search(r"^\W*Reykjavík, \d", text[:600], re.M)
    text = text[start.start():].strip() if start else text
    subject = re.search(r"^Efni:\s*(.{5,400}?)\(?Mál nr\.", text, re.M | re.S)
    return Ruling(_number(row), _listed(row), _kind(row), _cut(_sentence(subject[1])) if subject else None, text)


READERS: dict[str, Callable[[dict, str], Ruling]] = {
    "tollstjori": _tollstjori, "rikistollanefnd": _rikistollanefnd, "nefnd_eftirlit_logreglu": _logreglueftirlit, "obyggdanefnd": _obyggdanefnd,
    "nefnd_domarastorf": _domarastorf, "endurskodendarad": _endurskodendarad, "reikningsskilanefnd": _reikningsskil,
    "raduneyti": _raduneyti, "efta": _efta, "enf": _enf,
}


# ── Where a ministry's ruling belongs, and names for rulings without a number ─

_CATEGORIES = {"sjávarútveg": "sjavarutv", "matvæli": "matvael_land", "ferðaþjónusta": "ferdathjod", "samgöngu": "innvida", "málefnasvið": "innvida",
               "Stjórnsýslukærur": "stjornsyslu_kaerur"}


def ministry_source(row: dict, text: str) -> str | None:
    """The source the ministry's own page files the ruling under; where the page names none, two subjects are known by their law."""
    category = unquote(row.get("html_slod") or "").rpartition("cname=")[2]
    for word, source in _CATEGORIES.items():
        if word in category:
            return source
    if re.search(r"ársreikningaskrá", text, re.I):
        return "vidskiptamal"
    return "ferdathjod" if re.search(r"\b85/2007\b", text) else None                # restaurants, lodging and entertainment


def synthetic_number(prefix: str, day: date, taken: set[str]) -> str:
    """'ESR-2016-04-13', then '-b', '-c' for more on the same day."""
    base = f"{prefix}-{day.isoformat()}"
    name = next(n for n in [base, *(f"{base}-{c}" for c in "bcdefghijklmnopqrstuvwxyz")] if n not in taken)
    taken.add(name)
    return name
