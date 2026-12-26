"""Parse Alþingi lagasafn HTML files into structured Document data."""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from datetime import date
from typing import Any

from bs4 import BeautifulSoup, Tag

# ── Verdict-type detection ─────────────────────────────────────────────────────
_VT_PREFIXES: list[tuple[str, str]] = [
    ("forsetaúrskurður", "Forsetaúrskurður"),
    ("forsetabréf",      "Forsetabréf"),
    ("auglýsing",        "Auglýsing"),
    ("reglugerð",        "Reglugerð"),
    ("samþykkt",         "Samþykkt"),
    ("tilskipun",        "Tilskipun"),
    ("bréf",             "Bréf"),
    ("lög",              "Lög"),
]

def _detect_verdict_type(title: str) -> str:
    t = title.strip().lower()
    for prefix, vt in _VT_PREFIXES:
        if t.startswith(prefix):
            return vt
    return "Lög"  # fallback

# ── Date parsing ───────────────────────────────────────────────────────────────
_MONTHS_IS: dict[str, int] = {
    "janúar": 1, "febrúar": 2, "mars": 3, "apríl": 4,
    "maí": 5, "júní": 6, "júlí": 7, "ágúst": 8,
    "september": 9, "október": 10, "nóvember": 11, "desember": 12,
}
_DATE_RE = re.compile(
    r'(\d{1,2})\.\s*(' + '|'.join(_MONTHS_IS) + r')\s+(\d{4})',
    re.IGNORECASE,
)

def _parse_date(text: str) -> date | None:
    m = _DATE_RE.search(text.lower())
    if not m:
        return None
    day, month_str, year = int(m.group(1)), m.group(2).lower(), int(m.group(3))
    return date(year, _MONTHS_IS[month_str], day)

# ── Case-number extraction ─────────────────────────────────────────────────────
# Header format: "2015  nr. 45  8. júlí" → "45/2015". Older laws omit "nr.":
# "1993  37  30. apríl" → "37/1993". The oldest acts have no number at all and are
# identified by date ("1687    15. apríl"), so a number followed by "." is a day, not a
# law number. Anchored at the start so banner text such as "Íslensk lög 1. október
# 2026" can never match.
_HEADER_RE = re.compile(r'^\s*(\d{4})\s+(?:(?:nr\.\s*)?(\d+)(?![\d.]))?', re.IGNORECASE)
# File stem: year + 3-digit number, optionally a variant suffix ("1985022.301").
_FILENAME_NR_RE = re.compile(r'^(\d{4})(\d{3})(?:\.\d+)?$')


def _parse_header(text: str) -> tuple[bool, str | None]:
    """Returns (is_law_header, case_number). case_number is None for unnumbered acts."""
    m = _HEADER_RE.search(text.replace('\xa0', ' '))
    if not m:
        return False, None
    year, nr = m.group(1), m.group(2)
    return True, (f"{int(nr)}/{year}" if nr else None)


def _parse_case_number(strong_text: str) -> str | None:
    return _parse_header(strong_text)[1]


def _case_number_from_filename(external_id: str) -> str | None:
    m = _FILENAME_NR_RE.match(external_id)
    if not m:
        return None
    return f"{int(m.group(2))}/{m.group(1)}"

# ── HTML stripping ─────────────────────────────────────────────────────────────
_IMG_RE = re.compile(r'<img[^>]*>', re.IGNORECASE)
_TAG_RE = re.compile(r'<[^>]+>')
_NBSP  = re.compile(r'&nbsp;|&#160;')
_AMP   = re.compile(r'&amp;')
_ELLIP = re.compile(r'&hellip;')
_WS    = re.compile(r'[ \t]{2,}')

def _strip_html(html_fragment: str) -> str:
    text = _IMG_RE.sub('', html_fragment)
    text = _TAG_RE.sub('', text)
    text = _NBSP.sub(' ', text)
    text = _AMP.sub('&', text)
    text = _ELLIP.sub('…', text)
    text = _WS.sub(' ', text)
    return text.strip()

# ── Article / provision extraction ────────────────────────────────────────────
# Matches span IDs for articles: G218 and G218A (letter-suffixed, uppercase)
_SPAN_GR_RE = re.compile(r'^G(\d+)([A-Z]?)$')
# Matches sub-article IMG IDs: G218M1, G218AM1, G218BM2 etc.
_IMG_MGR_RE = re.compile(r'^G\d+[A-Z]?M(\d+)$')


def _sibs_to_text(sibs: list) -> str:
    parts = []
    for s in sibs:
        t = _strip_html(str(s)) if isinstance(s, Tag) else str(s).strip()
        if t:
            parts.append(t)
    return _WS.sub(' ', ' '.join(parts)).strip()


def _gr_label(num: int, suffix: str | None, mgr: int | None = None) -> str:
    """Build a human-readable article label for body_text prefixes."""
    label = f"{num}. gr."
    if suffix:
        label += f" {suffix}."
    if mgr is not None:
        label += f" {mgr}. mgr."
    return label


def _extract_provisions(soup: BeautifulSoup) -> list[dict[str, Any]]:
    """Find <span id="GN[A-Z]?"> anchors. Returns provisions with optional sub-articles.

    Each provision: {"num": N, "suffix": "a"|None, "text": "...", "sub": [...]}
    Letter-suffixed articles (218. gr. a. → G218A) and their sub-articles are
    stored as separate provisions with suffix="a".
    """
    provisions: list[dict[str, Any]] = []

    for span in soup.find_all('span', id=_SPAN_GR_RE):
        m = _SPAN_GR_RE.match(span.get('id', ''))
        if not m:
            continue
        num = int(m.group(1))
        suffix: str | None = m.group(2).lower() or None  # "A"→"a", ""→None

        # Partition siblings into sub-article buckets: [(mgr_num | None, [sibs])]
        sub_groups: list[tuple[int | None, list]] = []
        cur_num: int | None = None
        cur_sibs: list = []
        has_subs = False

        for sib in span.next_siblings:
            if isinstance(sib, Tag):
                # Stop at any next G-span (with or without letter suffix)
                if sib.name == 'span' and _SPAN_GR_RE.match(sib.get('id', '')):
                    break
                # Skip bold article label e.g. "[218. gr. a."
                if sib.name == 'b' and re.match(r'^\[?\d+\.', sib.get_text(strip=True)):
                    continue
                if sib.name == 'img' and sib.get('id'):
                    mm = _IMG_MGR_RE.match(sib.get('id', ''))
                    if mm:
                        sub_groups.append((cur_num, cur_sibs))
                        cur_num = int(mm.group(1))
                        cur_sibs = []
                        has_subs = True
                        continue
            cur_sibs.append(sib)

        sub_groups.append((cur_num, cur_sibs))

        prov: dict[str, Any] = {"num": num}
        if suffix:
            prov["suffix"] = suffix

        if has_subs:
            subs = [
                {"num": sub_num, "text": _sibs_to_text(sb)}
                for sub_num, sb in sub_groups
                if sub_num is not None and _sibs_to_text(sb)
            ]
            if subs:
                prov["text"] = ' '.join(s['text'] for s in subs)
                prov["sub"] = subs
                provisions.append(prov)
        else:
            text = _sibs_to_text(sub_groups[0][1]) if sub_groups else ""
            if text:
                prov["text"] = text
                provisions.append(prov)

    return provisions

# ── The day the law took effect ───────────────────────────────────────────────
# "Tóku gildi 1. janúar 1924. Breytt með: L. 61/1932 (tóku gildi …)". A footnote on a coming amendment may stand before it.
_HISTORY_RE = re.compile(r'\s*(?:Upphaflega|(?:[\d.–,\s]+gr\.\s+)?(?:T[óo]ku?|Taka|Tekur)\s+gildi)', re.IGNORECASE)
_HEADER_DATE_RE = re.compile(r'\s*(\d{4})\b.*?\b(\d{1,2}\.\s*(?:' + '|'.join(_MONTHS_IS) + r'))\b', re.IGNORECASE | re.DOTALL)


def _took_effect(history: str, case_number: str | None) -> date | None:
    """The day the law took effect under its present number, or None when its history does not say."""
    history = ' '.join(history.split())
    if history.startswith('Upphaflega'):        # reissued: "Endurútgefin, sbr. …, sem l. 3/2006. Tóku gildi 26. janúar 2006."
        m = re.search(rf'sem l\. {re.escape(case_number or "-")}\. (T[óo]ku? gildi .*)', history)
        history = m[1] if m else ''
    own = re.split(r'Breytt með|Endurútgefin', history)[0]
    corrected = re.search(r'\(á að vera ([^)]*)\)', own)
    return (_parse_date(corrected[1]) if corrected else None) or _parse_date(own)


def _signed(header: str) -> date | None:
    """"1923  nr. 15  20. júní" → 20 June 1923."""
    m = _HEADER_DATE_RE.match(header.replace('\xa0', ' '))
    return _parse_date(f'{m[2]} {m[1]}') if m else None


def misfiled(parsed: dict[str, Any], case_number: str | None, document_date: date | None) -> bool:
    """A law is stored under another number or date than the parser now reads from the same text."""
    return (parsed["case_number"], parsed["document_date"]) != (case_number, document_date)


# ── Main parser ───────────────────────────────────────────────────────────────
def parse_law_html(html_bytes: bytes, filename: str) -> dict[str, Any]:
    """Parse one law HTML file. Returns a dict with all Document fields."""
    md5 = hashlib.md5(html_bytes).hexdigest()
    external_id = filename.removesuffix('.html')

    soup = BeautifulSoup(html_bytes, 'html.parser', from_encoding='iso-8859-1')

    # Law name from <h2>
    h2 = soup.find('h2')
    law_name = h2.get_text(strip=True) if h2 else external_id

    # Verdict type
    verdict_type = _detect_verdict_type(law_name)

    # Case number from the header <strong> or <title>; the first <strong> is often the
    # "Lagasafn." banner, so take the first one that looks like a law header. An
    # unnumbered act keeps None (its file-name number is an internal Alþingi id). Only
    # when no header exists at all do we fall back to the file name (ááááNNN).
    headers = [s.get_text() for s in soup.find_all('strong')]
    title = soup.find('title')
    if title:
        headers.append(title.get_text())
    found_header, case_number, signed = False, None, None
    for text in headers:
        found_header, case_number = _parse_header(text)
        if found_header:
            signed = _signed(text)
            break
    if not found_header:
        case_number = _case_number_from_filename(external_id)

    # The day the law took effect; the day it was signed when the statute book does not say
    history = next((s.get_text() for s in soup.find_all('small') if _HISTORY_RE.match(s.get_text())), '')
    document_date = _took_effect(history, case_number) or signed
    # Fallback: year from case_number
    if document_date is None and case_number:
        try:
            year = int(case_number.split('/')[1])
            document_date = date(year, 1, 1)
        except (IndexError, ValueError):
            pass

    # Provisions
    provisions = _extract_provisions(soup)

    # body_text: grein+suffix+mgr-aware so ts_headline snippets include full context
    if provisions:
        body_parts: list[str] = []
        for p in provisions:
            sfx = p.get("suffix")
            if p.get("sub"):
                for s in p["sub"]:
                    body_parts.append(_gr_label(p['num'], sfx, s['num']))
                    body_parts.append(s['text'])
                    body_parts.append('')
            else:
                body_parts.append(_gr_label(p['num'], sfx))
                body_parts.append(p['text'])
                body_parts.append('')
        body_text = '\n'.join(body_parts).strip()
    else:
        # No greinar found — use full stripped body text
        body = soup.find('body')
        body_text = _strip_html(str(body)) if body else _strip_html(soup.get_text())
        body_text = re.sub(r'\n{3,}', '\n\n', body_text).strip()

    return {
        "external_id": external_id,
        "law_name":    law_name,
        "case_number": case_number,
        "court":       "Alþingi",
        "verdict_type": verdict_type,
        "document_date": document_date,
        "body_text":   body_text,
        "provisions":  provisions,
        "md5":         md5,
    }


def build_chapter_map(zip_bytes: bytes) -> dict[str, int]:
    """Parse chapter index files inside ZIP. Returns {html_filename → kafli_num}."""
    result: dict[str, int] = {}
    href_re = re.compile(r'href=["\']([^"\']+\.html)["\']')
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for kafli_num in range(1, 49):
            idx_name = f"{kafli_num:02d}.html"
            if idx_name not in zf.namelist():
                continue
            raw = zf.read(idx_name).decode('iso-8859-1', errors='replace')
            for href in href_re.findall(raw):
                fname = href.split('/')[-1]
                if fname.endswith('.html') and fname not in (idx_name,):
                    result[fname] = kafli_num
    return result


# Alþingi's index of laws in force, by number. New acts appear here before any chapter
# index lists them.
NUMBER_INDEX = "lagas.nr.html"
UNCHAPTERED = 0


def build_law_map(zip_bytes: bytes) -> dict[str, int]:
    """Returns {html_filename → kafli_num} for the laws in force, 0 for unchaptered ones.

    The number index decides which laws are in force; the chapter indexes only supply
    the chapter. Chapter indexes also link some repealed laws (an amending act names its
    repealed base law, or a stale entry lingers), so they cannot decide on their own.
    Falls back to the chapter map if the ZIP has no number index.
    """
    chapters = build_chapter_map(zip_bytes)
    href_re = re.compile(r'href=["\']([^"\'/]+\.html)["\']')
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        if NUMBER_INDEX not in zf.namelist():
            return chapters
        raw = zf.read(NUMBER_INDEX).decode('iso-8859-1', errors='replace')
        in_zip = set(zf.namelist())
    current = {f for f in href_re.findall(raw) if f in in_zip}
    return {f: chapters.get(f, UNCHAPTERED) for f in sorted(current)}
