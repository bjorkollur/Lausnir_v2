"""Older law books, 1840–1951: scans from urlausnir.is with a text layer of uneven quality.

    parse_name                a file name → authors, title, year, id
    ocr_lines, layer_lines    words with positions → lines (Tesseract's reading, the text layer that came along)
    language                  the language of a text, by its commonest words
    best_model                which Tesseract model reads a book best
    printed_numbers           the page number printed on every page
    build_text                both readings of all pages → one text, with the character where every page begins

Pure functions: no files, no database. scripts/read_eldri_rit.py reads the pages, scripts/import_eldri_rit.py
builds the documents.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from statistics import median
from typing import Iterable

from engine.processors.domasafn import number_pages
from engine.processors.pdf_parser import resolve_hyphen_break
from engine.processors.renderer import _slug

# Measured on 58 pages: on Icelandic pages every pair of models came out within 1.5 above "isl" alone, on pages in
# other languages the right model was 3–6 above it, and on Gothic type 20–40.
MODEL_MARGIN = 2.0
POOR = 80                              # mean confidence; typed manuscripts score 80–94, Gothic type read as Latin 40–62
_MODELS = {"da": ["dan"], "de": ["deu"], "la": ["lat"], "fr": ["fra"], "sv": ["swe"], "en": ["eng+lat"]}


# ── file names ───────────────────────────────────────────────────────────────

_NAME = re.compile(r"^(?P<work>.*?)(?: ?\((?P<from>\d{4})(?:-(?P<to>\d{4}))?\))?_útg(?P<version>[\d.]+)-OCR\.pdf$")
# What stands before the first dash is an author, except in these titles.
_TITLES = ("Helztu reglur um umgengni", "Menntamálanefndarálit", "Nýtt vasakver", "Ráðgjafinn á þingi", "Sambandslögin",
           "Skuldbindingarskjal", "Stjórnarskrárbreytingin", "Sóttvarnabók", "Um hvað er barist", "Vasakver")


_FOREIGN = str.maketrans({"ß": "ss", "ä": "a", "ü": "u", "å": "a", "ø": "o", "Ü": "U", "Ä": "A"})


@dataclass(frozen=True)
class Work:
    authors: list[str]
    title: str
    year: int | None                   # the last one, when a work came out over several years
    version: str                       # of the scan
    external_id: str


def parse_name(name: str) -> Work:
    name = unicodedata.normalize("NFC", name)
    m = _NAME.match(name)
    if not m:
        raise ValueError(f"not a name of this collection: {name!r}")
    first, dash, rest = m["work"].partition(" - ")
    by_author = dash and not first.startswith(_TITLES)
    authors = re.split(r",? og |, ", first.replace(" (tók saman)", "")) if by_author else []
    year = int(m["to"] or m["from"]) if m["from"] else None
    whole = f"{m['work']} {year or ''}"
    slug = _slug(whole.translate(_FOREIGN), 200)
    if len(slug) > 100:
        slug = f"{slug[:91].rstrip('-')}-{hashlib.md5(whole.encode()).hexdigest()[:8]}"
    return Work(authors, (rest if by_author else m["work"]).replace(" - ", " – "), year, m["version"], slug)


def is_cover(text: str) -> bool:
    """The page urlausnir.is puts in front of every scan."""
    return "af rafræna skjalinu" in text


# ── lines ────────────────────────────────────────────────────────────────────

def ocr_lines(tsv: str, *, scale: float) -> list[dict]:
    """Tesseract's TSV → lines in its reading order, positions in points."""
    rows: dict[tuple, list[tuple]] = {}
    for row in tsv.splitlines()[1:]:
        c = row.split("\t")
        if len(c) == 12 and c[0] == "5" and c[11].strip():
            x, y, w, h = map(int, c[6:10])
            rows.setdefault((int(c[2]), int(c[3]), int(c[4])), []).append((x, y, x + w, y + h, float(c[10]), c[11]))
    out = []
    for key, ws in rows.items():
        letters = sum(len(w[5]) for w in ws)
        box = min(w[0] for w in ws), min(w[1] for w in ws), max(w[2] for w in ws), max(w[3] for w in ws)
        out.append({"par": list(key[:2]), "conf": round(sum(w[4] * len(w[5]) for w in ws) / letters),
                    "box": [round(v / scale, 1) for v in box], "text": " ".join(w[5] for w in ws)})
    return out


def layer_lines(words: Iterable[tuple]) -> list[dict]:
    """PyMuPDF's words → lines of the same shape; a text layer says nothing about its certainty."""
    rows: dict[tuple, list[tuple]] = {}
    for w in words:
        rows.setdefault((w[5], w[6]), []).append(w)
    return [{"par": [block, 0], "conf": None,
             "box": [round(v, 1) for v in (min(w[0] for w in ws), min(w[1] for w in ws), max(w[2] for w in ws), max(w[3] for w in ws))],
             "text": " ".join(w[4] for w in ws)} for (block, _), ws in rows.items()]


def confidence(lines: list[dict]) -> float:
    letters = sum(len(ln["text"]) for ln in lines)
    return sum(ln["conf"] * len(ln["text"]) for ln in lines) / letters if letters else 0


# ── which model ──────────────────────────────────────────────────────────────

def best_model(tried: dict[str, list[float]]) -> str:
    """The model with the highest mean confidence on the sample pages; Icelandic unless another is clearly better."""
    mean = {m: sum(kept) / len(kept) for m, cs in tried.items() if (kept := [c for c in cs if c > 0])}
    if not mean:
        return "isl"
    top = max(mean, key=mean.get)
    return top if mean[top] >= mean.get("isl", 0) + MODEL_MARGIN else "isl"


def models_to_try(lang: str, *, isl: float) -> list[str]:
    """Besides "isl". Danish stands beside Icelandic in many Icelandic books; a page "isl" cannot read is Gothic or foreign."""
    models = ["isl+dan"] + _MODELS.get(lang, [])
    return models + [m for m in ("deu", "frk") if m not in models] if isl < POOR else models


def gothic_model(text: str) -> str:
    """`text` as "frk" read it. On Icelandic pages the pair knew 51% of the words, "frk" alone 39%."""
    plain = re.sub(r"\bad\b", "að", text.replace("ſ", "s"))
    return "isl+script/Fraktur" if language(plain) == "is" else "frk"


# ── language ─────────────────────────────────────────────────────────────────

# Common words that the others do not share ("og" and "til" are Danish as well as Icelandic).
_COMMON = {
    "is": "að er sem við ekki því það þess þessi hefir hefur eptir eftir á í",
    "da": "af det ikke paa ved efter som den er jeg har",
    "de": "und der die das nicht dem den von mit auch ist",
    "la": "est quod cum ut non et ad in",
    "fr": "la le les des du est que dans et",
    "sv": "och att av är icke som för det",
    "en": "the of and that to in was",
}
_COMMON_SETS = {k: set(v.split()) for k, v in _COMMON.items()}


def language(text: str) -> str:
    """Icelandic unless another language's common words are clearly more frequent."""
    words = [w.lower() for w in re.findall(r"[^\W\d_]+", text or "")]
    seen = {k: sum(w in s for w in words) for k, s in _COMMON_SETS.items()}
    top = max(seen, key=seen.get)
    return top if seen[top] > max(1.5 * seen["is"], 0.08 * len(words)) else "is"


# ── printed page numbers ─────────────────────────────────────────────────────

MIN_NUMBERED = 0.4                     # share of the pages that must say their number themselves


def _by_height(lines: list[dict]) -> list[dict]:
    return sorted(lines, key=lambda ln: ln["box"][1])


def _bare(text: str) -> str:
    """"— 57 —" → "57"."""
    return re.sub(r"^\W+|\W+$", "", text)


def printed_numbers(*readings: list[list[dict]]) -> list[int | None]:
    """The number printed on every page, at its head or its foot; None for all when too few pages carry one.

    Every reading of the pages is asked: Tesseract often misses a number that stands alone and the text layer has it."""
    pages = readings[0]
    best: tuple[int, list[int | None]] = (0, [None] * len(pages))
    for ends in (slice(0, 2), slice(-2, None)):
        said = [[[0, 0, 0, 0, _bare(ln["text"])] for p in page for ln in _by_height(p)[ends]] for page in zip(*readings)]
        numbers, sure = number_pages(said, top=2 * len(readings))
        best = max(best, (sum(sure), numbers), key=lambda b: b[0])
    return best[1] if best[0] >= MIN_NUMBERED * sum(map(bool, pages)) else [None] * len(pages)


# ── which reading ────────────────────────────────────────────────────────────

LAYER_MARGIN = 0.06                    # at 0.03 the text layer also won pages where it wrote "höfuö" and "sjélfur"
MIN_WORDS = 40                         # a title page has too few words to judge a reading by


def _words(lines: list[dict]) -> list[str]:
    return [w.lower() for ln in lines for w in re.findall(r"[^\W\d_]{2,}", ln["text"].replace("ſ", "s"))]


def confirmed_words(pages: list[dict]) -> set[str]:
    """Words both readings of the book contain. A misreading is seldom shared, so this needs no dictionary
    and works for any language and spelling; it agreed with BÍN on 620 of 656 pages."""
    return {w for p in pages for w in _words(p["ocr"])} & {w for p in pages for w in _words(p["layer"])}


def _share(lines: list[dict], confirmed: set[str]) -> float:
    words = _words(lines)
    return sum(w in confirmed for w in words) / len(words) if words else 0


def _better(page: dict, confirmed: set[str]) -> str:
    enough = len(_words(page["layer"])) >= max(MIN_WORDS, 0.7 * len(_words(page["ocr"])))
    return "layer" if enough and _share(page["layer"], confirmed) > _share(page["ocr"], confirmed) + LAYER_MARGIN else "ocr"


# ── the text ─────────────────────────────────────────────────────────────────

_NUMBER_LINE = re.compile(r"\W*[\dOoIl|SBZ]{1,4}\W*")
_CHAPTER = re.compile(r"\b(?:kafli|kapítuli|kapituli|þáttur|þáttr|hluti|bálkur|partur|Kapitel|Afsnit|Abschnitt)\b", re.I)
_SECTION = re.compile(r"\W{0,2}(?:§+ ?\d+|\d{1,3}\. ?gr|[IVXL]{1,6}\.(?!\w)|\d{1,2}\. ?§)")
_SENTENCE_ENDS = re.compile(r"[.!?:;][\W\d]*$")


_STAMP = re.compile(r"\W*\w{0,6}B[ÓO]KASAFN\b.{0,12}")            # LANDSBÓKASAFN, stamped on title pages


def _noise(ln: dict) -> bool:
    if _STAMP.fullmatch(ln["text"]):
        return True
    if not re.search(r"\w", ln["text"]) or (re.search(r"[|\\^~<>{}=*]", ln["text"]) and not re.search(r"[^\W\d_]{3}|\d", ln["text"])):
        return True
    letters = len(re.findall(r"[^\W\d_]", ln["text"]))
    return ln["conf"] is not None and (ln["conf"] < 30 or (ln["conf"] < 55 and letters < 4))


_MONTH = re.compile(r"\b(?:jan|feb|mar|apr|ma[íi]|j[úu]n|j[úu]l|[áa]g|sep|okt|n[óo]v|des)\w*", re.I)


def _head_key(text: str) -> str:
    """Letters only, and no month: "96 Yfirréttardómr 16. júní 1873." changes its date from page to page."""
    return re.sub(r"[\W\d_]+", "", _MONTH.sub("", text)).lower()


def _top_line(lines: list[dict]) -> dict | None:
    """The line where a running head would stand: the first one that is not just the page number."""
    return next((ln for ln in _by_height(lines)[:2] if not _NUMBER_LINE.fullmatch(ln["text"])), None)


def _running_heads(pages: list[list[dict]]) -> set[str]:
    """Top lines that come back on three pages or more, without their numbers."""
    seen = Counter(k for p in pages if (ln := _top_line(p)) and len(k := _head_key(ln["text"])) >= 4)
    return {k for k, n in seen.items() if n >= 3}


def _is_head(text: str, heads: set[str]) -> bool:
    key = _head_key(text)
    return key in heads or any(abs(len(h) - len(key)) <= 3 and SequenceMatcher(None, h, key).ratio() >= 0.8 for h in heads)


def _strip_ends(lines: list[dict], heads: set[str]) -> list[dict]:
    """Without the page number and the running head."""
    order = _by_height(lines)
    drop = {id(ln) for ln in order[:2] + order[-2:] if _NUMBER_LINE.fullmatch(ln["text"])}
    top = _top_line(lines)
    if top and len(_head_key(top["text"])) >= 4 and _is_head(top["text"], heads):
        drop.add(id(top))
    return [ln for ln in lines if id(ln) not in drop]


def _clean(text: str) -> str:
    text = re.sub(r"\s*(?:[.·…]\s?){4,}\s*", " … ", text)               # dot leaders
    # Gothic type divides words with "=".
    return re.sub(r"(?<=\w)[=¬⸗]$", "-", text.replace("ſ", "s").replace("ꝛ", "r").strip())


def _joined(before: str, after: str) -> tuple[str, str]:
    """(what `before` becomes, what goes between) when `after` continues it."""
    fix = resolve_hyphen_break(before, after) if before.endswith("-") else None
    if fix is None:
        return before, " "
    keep, between = fix
    return (before if keep else before[:-1]), between


def _is_heading(lines: list[dict], left: float, right: float) -> bool:
    """Short, in the middle of the page, and either numbered like a chapter or section or all in capitals."""
    text = " ".join(ln["text"] for ln in lines)
    letters = re.sub(r"[\W\d_]", "", text)
    if len(lines) > 2 or not 2 <= len(text) <= 90 or text.endswith((",", "-")) or right - left < 100:
        return False
    x0, x1 = min(ln["box"][0] for ln in lines), max(ln["box"][2] for ln in lines)
    inset = 0.08 * (right - left)
    centred = x0 - left > inset and right - x1 > inset and abs((x0 - left) - (right - x1)) < 0.25 * (right - left)
    return centred and bool(_CHAPTER.search(text) or _SECTION.match(text) or (len(letters) >= 5 and letters.isupper()))


def _paragraphs(lines: list[dict]) -> list[tuple[bool, str]]:
    """(is a heading, text) of every paragraph on a page, in reading order."""
    long = [ln for ln in lines if len(ln["text"]) > 40]
    left, right = (median(ln["box"][0] for ln in long), median(ln["box"][2] for ln in long)) if long else (0, 0)
    groups: dict[tuple, list[dict]] = {}
    for ln in lines:
        groups.setdefault(tuple(ln["par"]), []).append(ln)
    out = []
    for group in groups.values():
        text = ""
        for ln in group:
            part = _clean(ln["text"])
            before, between = _joined(text, part) if text else ("", "")
            text = before + between + part
        out.append((_is_heading(group, left, right), text))
    return [(h, t) for h, t in out if t]


def build_text(pages: list[dict]) -> tuple[str, list[dict], list[str]]:
    """(text, where every page begins in it, the reading used on every page).

    `pages` as scripts/read_eldri_rit.py stores them. A sentence that runs over a page break is not divided."""
    confirmed = confirmed_words(pages)
    used = [_better(p, confirmed) for p in pages]
    chosen = [[ln for ln in p[u] if not _noise(ln)] for p, u in zip(pages, used)]
    numbers, heads = printed_numbers([p["ocr"] for p in pages], [p["layer"] for p in pages]), _running_heads(chosen)
    text, offsets, open_end = "", [], False
    for page, lines, number in zip(pages, chosen, numbers):
        paragraphs = _paragraphs(_strip_ends(lines, heads))
        if not paragraphs:
            continue
        for i, (heading, part) in enumerate(paragraphs):
            between = "\n\n" if text else ""
            if i == 0 and open_end and not heading and part[0].islower():
                text, between = _joined(text, part)
            if i == 0:
                offsets.append({"pdf": page["index"] + 1, "char": len(text + between), "printed": number})
            text += between + ("## " if heading else "") + part
            open_end = not heading and not _SENTENCE_ENDS.search(part)
    return text, offsets, used
