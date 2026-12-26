"""
Derives Layer 3 outputs (markdown, urlausn) purely from DB columns.
No database access — only takes a Document and SourceConfig.
These outputs are always re-generatable; never treat them as source of truth.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from engine.config.sources import SourceConfig
    from engine.database.models import Document

_MONTHS_IS = [
    "janúar", "febrúar", "mars", "apríl", "maí", "júní",
    "júlí", "ágúst", "september", "október", "nóvember", "desember",
]


def _date_str(dt) -> str:
    if not dt:
        return ""
    return f"{dt.day}. {_MONTHS_IS[dt.month - 1]} {dt.year}"


def _court_eignarfall(abbr: str) -> str:
    """Convert court abbreviation to eignarfall (genitive) for H1/H2 titles."""
    _MAP = {
        "Hrd.":            "Hæstaréttar",
        "Lrd.":            "Landsréttar",
        "Féld.":           "Félagsdóms",
        "Endurupptkd.":    "Endurupptökudóms",
        "Hrd. málsk.":     "Hæstaréttar",
        "Persónuvnd.":     "Persónuverndar",
        "UA":              "Umboðsmanns",
        "Hérd. Rvk.":      "Héraðsdóms Reykjavíkur",
        "Hérd. Reykn.":    "Héraðsdóms Reykjaness",
        "Hérd. Vestl.":    "Héraðsdóms Vesturlands",
        "Hérd. Vestfj.":   "Héraðsdóms Vestfjarða",
        "Hérd. Norðvest.": "Héraðsdóms Norðurlands vestra",
        "Hérd. Norðeyst.": "Héraðsdóms Norðurlands eystra",
        "Hérd. Austl.":    "Héraðsdóms Austurlands",
        "Hérd. Suðl.":     "Héraðsdóms Suðurlands",
    }
    return _MAP.get(abbr, abbr)


# ─── Niðurstöðumerkingar ─────────────────────────────────────────────────────
# HTML-athugasemd sem er ósýnileg í rendered markdown en auðfundin með leit.
# Sett inn rétt áður en niðurstöðukaflinn byrjar í body_text / lower_body_text.

VERDICT_MARKER = "<!-- VERDICT -->"
LOWER_COURT_VERDICT_MARKER = "<!-- LOWER COURT VERDICT -->"

from engine.processors.sections import (  # noqa: F401 — re-exported for existing callers
    _spaced, _spaced_eth, _VERDICT_SECTION_PATTERNS, _VERDICT_SECTION_PATTERNS_COMMITTEE,
)


# Matches "Dómsorð"/"Úrskurðarorð" when it appears mid-line so it can be moved
# to its own line before _DOMSORÐ_RE promotes it to ##.
# Two cases:
#   a) preceded by space/tab  (e.g. "...Hæstarétti. Dómsorð:\n\n")
#   b) preceded immediately by sentence-ending punctuation with no space
#      (e.g. "...kvað upp dóm þennan.Dómsorð:Stefndi…")
# The colon is REQUIRED (not optional) to avoid false-splitting sentence references
# like "...í dómsorðI greinir" where the inflected word follows a space.
_INLINE_DÓMSORÐ_RE = re.compile(
    r'(?<!\n)(?<!#)(?:[ \t]+|(?<=[.!?]))(?!#)(' + _spaced('Dómsorð') + r')(\s*:)',
    re.IGNORECASE,
)
_INLINE_ÚRSKURÐARORÐ_RE = re.compile(
    r'(?<!\n)(?<!#)(?:[ \t]+|(?<=[.!?]))(?!#)(' + _spaced('Úrskurðarorð') + r')(\s*:)',
    re.IGNORECASE,
)

# (?=[;:_.\s]|$) prevents promoting inflected forms like "Dómsorðar" or "Úrskurðarorðig"
# that may appear at line start in older richText docs (the inflection character is
# neither punctuation nor whitespace, so the lookahead fails).
# '_' is included so that the richText italic-colon artefact "Dómsorð_:_" is promoted
# here before _ITALIC_COLON_RE normalises "## Dómsorð_:_" → "## Dómsorð:".
_DOMSORÐ_RE = re.compile(
    r'^(?!#)' + _spaced('Dómsorð') + r'(\:?)(?=[;:_.\s]|$)',
    re.MULTILINE | re.IGNORECASE,
)
_ÚRSKURÐARORÐ_RE = re.compile(
    r'^(?!#)' + _spaced('Úrskurðarorð') + r'(\:?)(?=[;:_.\s]|$)',
    re.MULTILINE | re.IGNORECASE,
)
# A lower-case 'v' on its own stands between the parties of an English ruling.
_ROMAN_H2_RE = re.compile(
    r'^(?!#)(?-i:(?!v\.?[ \t]*$))((?=[MDCLXVI])M{0,4}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3}))\.?\s*$',
    re.MULTILINE | re.IGNORECASE,
)

# Promotes bold Roman-numeral section headings to ## (Fix B).
# Handles two forms that arise from HTML <strong> tag serialisation:
#   **I. Málsmeðferð kærunefndar.**  → single <strong> element
#   **IV.****Niðurstaða.**            → two adjacent <strong> elements
# Group 1 = numeral+dot (e.g. "IV."), group 2 = title text.
_BOLD_ROMAN_HEADING_RE = re.compile(
    r'^\*\*([IVX]+\.)'
    r'(?:\*\*\*\*|\s+)'
    r'([^*\n]{1,80}?)'
    r'\.*\*\*\s*$',
    re.MULTILINE,
)


_LOWER_COURT_H1_RE = re.compile(
    r'^(?!#)((?:Úrskurður|Dómur)\s+(?:Landsréttar|Héraðsdóms)\b[^\n]*)',
    re.MULTILINE | re.IGNORECASE,
)


def _ensure_lower_court_h1(text: str) -> str:
    """Make Dómur/Úrskurður Landsréttar/Héraðsdóms lines H1 in lower body."""
    return _LOWER_COURT_H1_RE.sub(r'# \1', text)


_LOWER_SUBHEADINGS_RE = re.compile(
    r'^(?!#)('
    r'Niðurstaða[n]?'
    r'|Niðurstöður'
    r'|Málsatvik(?:\s+og\s+sönnunarfærsla)?'
    r'|Málavextir'
    r'|Atvik\s+málsins'
    r'|Málsmeðferð\s+og\s+dómkröfur\s+aðila'
    r'|Málsatvik\s+og\s+dómkröfur\s+aðila'
    r'|Dómkröfur\s+aðila'
    r'|Kröfur\s+aðila'
    r'|Málsástæður\s+og\s+lagarök(?:\s+\w+)*'
    r'|Helstu\s+málsástæður\s+og\s+lagarök(?:\s+\w+)*'
    r'|Helstu\s+ágreiningsefni\s+og\s+yfirlit\s+málsatvika'
    r'|Málsástæður\s+(?:stefnanda|stefndu?|aðila)(?:\s+og\s+lagarök)?'
    r'|Forsendur(?:\s+og\s+niðurstaða|\s+dómsins|\s+úrskurðarins)?'
    r'|Lagarök(?:\s+\w+)*'
    r'|Rökstuðningur(?:\s+\w+)*'
    r'|Sératkvæði'
    r')(\s*:?)$',
    re.MULTILINE | re.IGNORECASE,
)


def _ensure_lower_subheadings(text: str) -> str:
    """Convert known Icelandic court subheadings to ## in lower court text."""
    return _LOWER_SUBHEADINGS_RE.sub(r'## \1\2', text)


_ITALIC_COLON_RE = re.compile(r'^(## (?:Dómsorð|Úrskurðarorð))_:_', re.MULTILINE)


def _ensure_h2_headings(text: str) -> str:
    """Upgrade Dómsorð/Úrskurðarorð and standalone Roman numerals to H2.

    Does NOT promote **IV. Title.** bold headings — that step is source-specific
    and handled separately via _promote_bold_roman_headings() for HTML-scraped
    committee sources (h1_use_display_name=True).  Court sources (Hrd./Lrd./
    héraðsdómar) use this function unmodified.
    """
    # First, move any mid-line occurrences onto their own line so the ^-anchored
    # patterns below can find them (rare in older richText docs).
    text = _INLINE_DÓMSORÐ_RE.sub(r'\n\n\1\2', text)
    text = _INLINE_ÚRSKURÐARORÐ_RE.sub(r'\n\n\1\2', text)
    text = _DOMSORÐ_RE.sub(r'## Dómsorð\1', text)
    text = _ÚRSKURÐARORÐ_RE.sub(r'## Úrskurðarorð\1', text)
    text = _ROMAN_H2_RE.sub(r'## \1', text)
    # Normalize richText italic-colon artifact: "## Dómsorð_:_" → "## Dómsorð:"
    text = _ITALIC_COLON_RE.sub(r'\1:', text)
    return text


def _promote_bold_roman_headings(text: str) -> str:
    """Promote **IV. Title.** (and **IV.****Title.**) bold headings to ##.

    Only called for HTML-scraped committee/ministry sources (h1_use_display_name=True)
    where section headings arrive as bold <strong> paragraphs.  Must NOT be applied
    to court sources where **I. Name** patterns are party names, not section headings.
    """
    return _BOLD_ROMAN_HEADING_RE.sub(
        lambda m: f"## {m.group(1)} {m.group(2).strip()}",
        text,
    )

# Passar við "Úrskurður" (með eða án bila á milli stafa, með eða án tvípunkts)
# sem stendur ein og sér á línu — með eða án heading-merkis.
# Notað til að greina þegar PDF notar "Úrskurður" í stað "Úrskurðarorð" sem fyrirsögn.
_LATE_ÚRSKURÐUR_RE = re.compile(
    r'^#{0,2}\s*[ÚúUu]\s*[rR]\s*[sS]\s*[kK]\s*[uU]\s*[rR]\s*[ðÐdD]\s*[uU]\s*[rR]\s*[.:]?\s*$',
    re.MULTILINE | re.IGNORECASE,
)


def _promote_late_urskurdur(text: str) -> str:
    """Ef lower court texti hefur enga niðurstöðufyrirsögn en 'Úrskurður' kemur
    fyrir stakt á línu í seinni hluta textans, er hann hækkaður í '## Úrskurðarorð:'.

    Varð til vegna PDF-a þar sem niðurstöðukaflinn er merktur 'Úrskurður' en
    ætti að vera 'Úrskurðarorð' (dæmi: Hrd. 22/2014).
    """
    if _VERDICT_SECTION_PATTERNS.search(text):
        return text
    matches = list(_LATE_ÚRSKURÐUR_RE.finditer(text))
    if not matches:
        return text
    last = matches[-1]
    # Aðeins ef línan er í síðustu 10 línum (línutal, ekki stafafjöldi)
    if text[last.end():].count('\n') > 10:
        return text
    return text[:last.start()] + '## Úrskurðarorð:' + text[last.end():]


# Passar við "Dómur" (með eða án bila, með eða án ##, með eða án tvípunkts)
# sem stendur ein og sér á línu. Notað þegar PDF notar "Dómur" sem niðurstöðufyrirsögn.
_LATE_DÓMUR_RE = re.compile(
    r'^#{0,2}\s*D\s*[óÓoO]\s*m\s*u\s*r\s*:?\s*$',
    re.MULTILINE | re.IGNORECASE,
)


def _promote_late_domur(text: str) -> str:
    """Ef '## Dómur:' kemur fyrir í síðustu 10 línum lower court texta
    og engin niðurstöðufyrirsögn er þegar til staðar, breytist það í '## Dómsorð:'.

    Varð til vegna Landsréttar-dóma þar sem héraðsdómari notar 'Dómur:' sem
    niðurstöðufyrirsögn (dæmi: Lrd. 191/2023).
    """
    if _VERDICT_SECTION_PATTERNS.search(text):
        return text
    matches = list(_LATE_DÓMUR_RE.finditer(text))
    if not matches:
        return text
    last = matches[-1]
    # Aðeins ef línan er í síðustu 10 línum
    if text[last.end():].count('\n') > 10:
        return text
    return text[:last.start()] + '## Dómsorð:' + text[last.end():]


# Passar við "ákvörðun" stakt á línu — notað í eldri sakamálum þar sem dómari
# tekur formlega ákvörðun (t.d. ferðabann) í stað hefðbundinnar Dómsorð-fyrirsagnar.
_LATE_ÁKVÖRÐUN_RE = re.compile(
    r'^#{0,2}\s*[áÁaA]\s*k\s*v\s*[öÖoO]\s*r\s*[ðÐdD]\s*u\s*n\s*:?\s*$',
    re.MULTILINE | re.IGNORECASE,
)


def _promote_late_akvordun(text: str) -> str:
    """Ef 'ákvörðun' kemur fyrir stakt á línu í síðustu 10 línum lower court texta
    og engin niðurstöðufyrirsögn er þegar til staðar, breytist það í '## Dómsorð:'.

    Varð til vegna eldri Hæstaréttar-mála þar sem dómari tekur formlega ákvörðun
    (t.d. ferðabann) með 'ákvörðun' sem fyrirsögn (dæmi: Hrd. 123/2001).
    """
    if _VERDICT_SECTION_PATTERNS.search(text):
        return text
    matches = list(_LATE_ÁKVÖRÐUN_RE.finditer(text))
    if not matches:
        return text
    last = matches[-1]
    if text[last.end():].count('\n') > 10:
        return text
    return text[:last.start()] + '## Dómsorð:' + text[last.end():]


def inject_verdict_marker(
    text: str,
    marker: str = VERDICT_MARKER,
    *,
    pattern: "re.Pattern[str] | None" = None,
) -> str:
    """
    Finnur niðurstöðukafla í texta og setur <!-- NIÐURSTÖÐUR --> rétt á undan.
    Ef ekkert mynstur finnst er textinn skilinn óbreyttur.

    ``pattern`` defaults to ``_VERDICT_SECTION_PATTERNS`` (court sources).
    Pass ``_VERDICT_SECTION_PATTERNS_COMMITTEE`` for committee/ministry sources
    where Niðurstaða is the operative conclusion rather than a reasoning section.
    """
    pat = pattern if pattern is not None else _VERDICT_SECTION_PATTERNS
    match = pat.search(text)
    if not match:
        return text

    pos = match.start()

    # Farðu aftur að upphafi línunnar (til að setja merkinguna á eigin línu)
    line_start = text.rfind("\n", 0, pos)
    if line_start == -1:
        line_start = 0
    else:
        line_start += 1  # eftir \n

    # Settu inn marker með tveimur línubilum umhverfis
    before = text[:line_start].rstrip("\n")
    after = text[line_start:]
    return f"{before}\n\n{marker}\n{after}"


def _bold_outside_parens(name: str) -> str:
    """Bold non-parenthetical segments; leave (...) as plain text."""
    segments = re.split(r'(\([^)]*\))', name)
    result = []
    for seg in segments:
        if seg.startswith("("):
            result.append(seg)
        else:
            s = seg.strip()
            if s:
                result.append(f"**{s}**")
    return " ".join(result)


def _format_parties(parties_json: list | None, config: "SourceConfig") -> str:
    if not parties_json:
        return ""
    parts = []
    for p in parties_json:
        name = re.sub(r"^og\b\s*", "", (p.get("name") or "").strip())
        if not name:
            continue
        lawyer = p.get("lawyer") or ""
        if lawyer and lawyer != name:
            s = f"**{name}** ({lawyer})"
        else:
            s = _bold_outside_parens(name)
        parts.append(s)
    return "\n".join(parts)


def _author_part(plaintiffs) -> str | None:
    """Authors are stored in ``plaintiffs``; cite one, two, or 'first o.fl.'."""
    names = [p.get("name") for p in (plaintiffs or []) if isinstance(p, dict) and p.get("name")]
    if not names:
        return None
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} og {names[1]}"
    return f"{names[0]} o.fl."


_CITABLE_ISSUE = re.compile(r"\d+(?:[-/]\d+)?")


def citable_issue(issue) -> bool:
    """An issue is cited ("3. tbl.", "3-4. tbl.", "1/2. tbl.") only when it is a number, a range of numbers or a
    double issue as leitir.is writes it (R35; verdict_filename turns "/" into "-"). Non-numeric keys
    from file names ("afmaelisrit", "power-and-democracy-in-iceland") identify an issue but are not printed in
    citations or labels (Task 17a, R32); verdict_filename and external_id keep them."""
    return issue is not None and bool(_CITABLE_ISSUE.fullmatch(str(issue)))


def issue_ordinal(issue) -> str:
    """'3' -> '3.', a double issue '3-4' or '1/2' -> '3.–4.' / '1.–2.' (en dash, a period after each number)."""
    return "–".join(f"{n}." for n in re.split(r"[-/]", str(issue)))


def journal_citation(doc: "Document", config: "SourceConfig") -> str:
    """'Höfundur: „Titill“ Tímarit, 60. árg. 1. hefti (2010), bls. 7–47' (spec §4.5).

    Parts whose value is NULL are omitted, and so is an issue that is not a number (citable_issue).
    The journal name is omitted when ``config.citation_name`` is None (standalone works, e.g. fraedigreinar_ymsar).
    Only sources with ``config.cite_by_date`` (web articles) cite by full date, or by the year alone when the row's
    ``raw_api_data.date_precision`` is "year" (no date was printed; document_date is then YYYY-01-01, Task 22d).
    """
    author = _author_part(doc.plaintiffs)
    title = f"„{(doc.case_number or '').strip()}“"
    head = f"{author}: {title}" if author else title
    name = config.citation_name
    if config.cite_by_date and doc.document_date:
        # Web articles cite by date of publication, without pages.
        label = f"{name}, " if name else ""
        raw = doc.raw_api_data if isinstance(doc.raw_api_data, dict) else {}
        when = str(doc.document_date.year) if raw.get("date_precision") == "year" else _date_str(doc.document_date)
        return f"{head} {label}{when}"
    bib: list[str] = []
    if doc.volume is not None:
        bib.append(f"{doc.volume}. árg.")
    if citable_issue(doc.issue) and config.issue_term:
        bib.append(f"{issue_ordinal(doc.issue)} {config.issue_term}")
    bib_s = " ".join(bib)
    label = f"{name}, {bib_s}" if name and bib_s else (name or bib_s)
    year = f"({doc.document_date.year})" if doc.document_date else ""
    seg = " ".join(x for x in (label, year) if x)
    tail: list[str] = [seg] if seg else []
    if doc.page_start is not None:
        if doc.page_end in (None, doc.page_start):
            tail.append(f"bls. {doc.page_start}")
        else:
            tail.append(f"bls. {doc.page_start}–{doc.page_end}")
    return f"{head} " + ", ".join(tail) if tail else head


def _with_page_markers(body: str, page_offsets) -> str:
    """Insert `<!-- bls. N -->` before the first character of every page that has a
    printed number. Derived (RENDER); offsets index body_text, not this string."""
    if not body or not page_offsets:
        return body.strip()
    out, last = [], 0
    for p in sorted(page_offsets, key=lambda p: p["char"]):
        c = min(max(int(p["char"]), 0), len(body))
        out.append(body[last:c])
        if p.get("printed") is not None:
            out.append(f"\n<!-- bls. {p['printed']} -->\n" if c > 0 else f"<!-- bls. {p['printed']} -->\n")
        last = c
    out.append(body[last:])
    return "".join(out).strip()


def _with_inline_page_marks(text: str, page_offsets, layer: str) -> str:
    """`<!-- bls. N -->` where each printed page begins. A page usually turns in the middle of a sentence,
    so the mark stands inside the paragraph; before a heading it gets a line of its own."""
    out, last = [], 0
    for p in sorted((p for p in page_offsets or [] if p.get("layer", "body") == layer), key=lambda p: p["char"]):
        c = min(max(int(p["char"]), 0), len(text))
        out.append(text[last:c])
        if p.get("printed") is not None:
            out.append(f"<!-- bls. {p['printed']} -->" + ("\n\n" if text[c:c + 1] == "#" else ""))
        last = c
    return "".join(out) + text[last:]


def _journal_markdown(doc: "Document", config: "SourceConfig") -> str:
    name = config.citation_name or config.display_name
    authors = ", ".join(p.get("name", "") for p in (doc.plaintiffs or []) if p.get("name"))
    lines = [f"# {doc.case_number or ''}"]
    if authors:
        lines.append(f"**{authors}**")
    lines.append(f"*{to_urlausn(doc, config)}*")
    lines.append(f"##### {name} · {doc.verdict_type or config.verdict_type_default}")
    if doc.keywords:
        lines.append(f"### Lykilorð\n{'. '.join(doc.keywords)}")
    if doc.summary:
        lines.append(f"### Ágrip\n{doc.summary}")
    header = "\n\n".join(lines) + "\n\n"
    body = _with_page_markers(doc.body_text or "", doc.page_offsets) if config.kind == "journal" else \
        _with_inline_page_marks(doc.body_text or "", doc.page_offsets, "body").strip()   # sentences run over the page breaks
    return header + "## Meginmál\n\n" + body + "\n"


_MGR_LABEL_RE = re.compile(r"^(?P<art>.+?) \d+\. mgr\.$")


def _regulation_body(body_text: str, provisions: list[dict] | None) -> str:
    """A regulation's body_text (reglugerd_parser.build) as markdown for reading.

    body_text labels every paragraph "1. gr. 2. mgr." on a line of its own, so a
    passage and a provision search can name it, and keeps one paragraph per line.
    Read as markdown, those lines ran together and "1. gr." opened an ordered list.
    Here chapters become ##, articles ###, the paragraph labels go, and every line
    is a paragraph of its own."""
    from engine.processors.reglugerd_parser import _gr_label

    provisions = provisions or []
    chapters = {p["chapter"] for p in provisions if p.get("chapter")}
    heads = {}
    for p in provisions:
        label = _gr_label(p)
        heads[label] = f"{label} {p['title']}" if p.get("title") else label
    out: list[str] = []
    current: str | None = None
    for line in body_text.split("\n"):
        line = line.strip()
        if not line:
            continue
        m = _MGR_LABEL_RE.match(line)
        if m and m["art"] in heads:
            if m["art"] != current:              # an article with no title line
                current = m["art"]
                out.append(f"### {heads[current]}")
            continue
        if line in chapters:
            out.append(f"## {line}")
            current = None
            continue
        art = next((lbl for lbl, head in heads.items() if line == head and lbl != current), None)
        if art:
            current = art
            out.append(f"### {line}")
            continue
        # A paragraph that happens to open with "1." or "a)" is text, not a list
        # the renderer may renumber.
        out.append(re.sub(r"^(\d+)\. ", r"\1\\. ", line))
    return "\n\n".join(out)


def _thingskjal_body(body: str) -> str:
    """A bill or committee opinion as markdown that reads as printed: '3. gr. laganna orðast
    svo' is not item 3 of a list, and the lines of a lettered list stay apart."""
    parts = re.split(r"(^```\n.*?^```$)", body, flags=re.M | re.S)
    for i in range(0, len(parts), 2):                    # odd parts are preformatted tables
        t = re.sub(r"(?m)^(\d{1,3})\.(?=\s+[a-záðéíóúýþæö])", r"\1\\.", parts[i])
        parts[i] = re.sub(r"(?<=[^\n])\n(?=[^\n])", "  \n", t)
    return "".join(parts)


def to_markdown(doc: "Document", config: "SourceConfig") -> str:
    """Build the full .md string from DB columns."""
    if config.kind == "journal" or config.cite_by_author:
        return _journal_markdown(doc, config)
    court_egnf = _court_eignarfall(doc.court or config.abbreviation)
    vt = doc.verdict_type or config.verdict_type_default
    case_nr = doc.case_number or ""

    # Header
    url_line = f"##### {doc.url}\n" if doc.url else ""
    if config.h1_use_display_name:
        title_line = (
            f"# {config.display_name} – {vt} – {case_nr}\n" if case_nr
            else f"# {config.display_name} – {vt}\n"
        )
    else:
        title_line = (
            f"# {vt} {court_egnf} – {case_nr}\n" if case_nr
            else f"# {vt} {court_egnf}\n"
        )
    date_line = f"## {_date_str(doc.document_date)}\n" if doc.document_date else ""

    parties_block = ""
    if config.parse_parties != "none" and (doc.plaintiffs or doc.defendants):
        plf = _format_parties(doc.plaintiffs, config)
        dfd = _format_parties(doc.defendants, config)
        if plf or dfd:
            parties_block = "### Aðilar\n"
            if plf and dfd:
                parties_block += f"{plf}\n\ngegn\n\n{dfd}\n"
            else:
                parties_block += f"{plf or dfd}\n"

    keywords_block = ""
    if doc.keywords:
        keywords_block = f"### Lykilorð\n{'. '.join(doc.keywords)}\n"

    reifun_block = ""
    if doc.summary:
        reifun_block = f"### Reifun\n{doc.summary}\n"

    header = (
        f"{url_line}{title_line}{date_line}\n"
        f"{parties_block}\n"
        f"{keywords_block}\n"
        f"{reifun_block}\n"
    )

    # Body — inject niðurstöðumerking í báðum textalögum
    # Committee sources (h1_use_display_name=True) use the extended pattern so
    # "## IV. Niðurstaða" is recognised as the verdict section.  Court sources
    # use the base pattern where Niðurstaða is a reasoning section, not the ruling.
    _verdict_pat = (
        _VERDICT_SECTION_PATTERNS_COMMITTEE
        if config.h1_use_display_name
        else _VERDICT_SECTION_PATTERNS
    )
    body_h2 = f"## {vt} {court_egnf}"
    if config.short_name in ("reglugerdir", "stjornartidindi_a"):
        # "Reglugerð Rg." heads nothing; the title is "Reglugerð nr. 540/2020".
        title_line = f"# {vt} nr. {case_nr}\n" if case_nr else f"# {vt}\n"
        header = f"{url_line}{title_line}{date_line}\n\n{keywords_block}\n{reifun_block}\n"
        body = _regulation_body(doc.body_text or "", doc.provisions) if (doc.body_text or "").strip() else ""
        return header + body + "\n"
    if config.short_name == "logskyringargogn":
        # The body opens with its own title ("## Frumvarp til laga um …").
        title_line = f"# {vt}, þskj. {case_nr}\n"
        header = f"{url_line}{title_line}{date_line}\n\n{keywords_block}\n{reifun_block}\n"
        return header + _thingskjal_body((doc.body_text or "").strip()) + "\n"
    if doc.body_text and doc.body_text.strip():
        body_text = _with_inline_page_marks(doc.body_text, getattr(doc, "page_offsets", None), "body").strip()
        if config.h1_use_display_name:
            body_text = _promote_bold_roman_headings(body_text)
        marked_body = inject_verdict_marker(_ensure_h2_headings(body_text), pattern=_verdict_pat)
        body = f"{body_h2}\n\n{marked_body}"
    else:
        body = ""

    # Lower court (appended if present)
    if doc.lower_body_text and doc.lower_body_text.strip():
        lower = _ensure_lower_court_h1(
            _ensure_lower_subheadings(
                _ensure_h2_headings(_with_inline_page_marks(doc.lower_body_text, getattr(doc, "page_offsets", None), "lower_body").strip())
            )
        )
        lower = _promote_late_urskurdur(lower)
        lower = _promote_late_domur(lower)
        lower = _promote_late_akvordun(lower)
        marked_lower = inject_verdict_marker(lower, LOWER_COURT_VERDICT_MARKER)
        body += f"\n\n<!-- lægra dómstig -->\n\n{marked_lower}"

    return header + body + "\n"


def to_urlausn(doc: "Document", config: "SourceConfig") -> str:
    """'Hrd. E-25/2020 5. maí 2020 – Dómur'"""
    if config.kind == "journal":
        return journal_citation(doc, config)
    abbr = doc.court or config.abbreviation
    if config.cite_by_author:
        author = _author_part(doc.plaintiffs)
        year = f" ({doc.document_date.year})" if doc.document_date else ""
        return f"{abbr} {f'{author}: ' if author else ''}{(doc.case_number or '').strip()}{year}"
    volume, page = getattr(doc, "volume", None), getattr(doc, "page_start", None)
    if config.kind == "ruling" and volume is not None and page is not None:
        # From a printed volume: "Hrd. 1964, bls. 10 (nr. 176/1962)".
        number = f" (nr. {doc.case_number})" if doc.case_number else ""
        return f"{abbr} {volume}, bls. {page}{number}"
    parts = [abbr]
    if doc.case_number:
        parts.append(doc.case_number)
    if doc.document_date:
        parts.append(_date_str(doc.document_date))
    vt = doc.verdict_type or config.verdict_type_default
    return f"{' '.join(parts)} – {vt}"


# "Um" rather than a single letter: "U" is Úrskurður. samkeppni numbers its
# umsagnir and its ákvarðanir in separate series that both restart at 1 each
# year, so without a distinct code their filenames collide.
_VERDICT_CODE = {"Dómur": "D", "Úrskurður": "U", "Álit": "A", "Bréf": "B", "Umsögn": "Um"}

_ICELAND_TO_ASCII = str.maketrans(
    "áéíóúýðöÁÉÍÓÚÝÐÖ",
    "aeiouydoAEIOUYDO",
)


def _ascii(s: str) -> str:
    """Transliterate Icelandic characters to ASCII. þ→th, æ→ae, rest 1-to-1."""
    return s.translate(_ICELAND_TO_ASCII).replace("þ", "th").replace("Þ", "Th").replace("æ", "ae").replace("Æ", "Ae")


_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slug(s: str, n: int = 40) -> str:
    return _SLUG_RE.sub("-", _ascii(s or "").lower()).strip("-")[:n].rstrip("-") or "x"


def verdict_filename(doc: "Document", config: "SourceConfig") -> str:
    """Return the canonical filename stem (no extension) for a document.

    Format: ``{court}_{case}_{D|U}_{DD-MM-YYYY}``

    Examples::

        Lrd_177-2024_D_06-03-2024    (Landsréttur 177/2024, dómur, 6. mars 2024)
        HerdRvk_E-100-2020_U_05-05-2020  (Héraðsdómur Reykjavíkur, úrskurður)

    Rules:
    - *court*: abbreviation from ``doc.court`` (or ``config.abbreviation``),
      periods and spaces removed, Icelandic chars transliterated to ASCII.
      ``'Hérd. Rvk.'`` → ``'HerdRvk'``, ``'Lrd.'`` → ``'Lrd'``.
    - *case*: ``doc.case_number`` with ``/`` → ``-`` and spaces → ``_``.
    - *verdict*: ``D`` for Dómur, ``U`` for Úrskurður, omitted if unknown.
    - *date*: ``document_date`` formatted as ``DD-MM-YYYY``.
      Omitted when no date is available.
    """
    abbr = doc.court or config.abbreviation
    court_part = _ascii(re.sub(r"[.\s]+", "", abbr))   # 'Hérd. Rvk.' → 'HerdRvk'
    if config.kind == "journal":
        # Multi-word names are CamelCased rather than just joined: 'Úlfljótur vefrit'
        # → 'UlfljoturVefrit' (plain space removal would give 'Ulfljoturvefrit').
        court_part = _ascii("".join(w[:1].upper() + w[1:] for w in abbr.replace(".", "").split()))
        vol = str(doc.volume) if doc.volume is not None else "x"
        iss = (doc.issue or "x").replace("/", "-").replace(" ", "")
        year = str(doc.document_date.year) if doc.document_date else "x"
        if doc.page_start is not None:
            pages = f"bls-{doc.page_start}" + (f"-{doc.page_end}" if doc.page_end not in (None, doc.page_start) else "")
        else:
            pages = _slug(doc.case_number or doc.external_id or "")
        return f"{court_part}_{vol}-{iss}_{year}_{pages}"
    case_part  = (doc.case_number or f"id{doc.external_id}").replace("/", "-").replace(" ", "_")
    verdict_code = _VERDICT_CODE.get(doc.verdict_type or "", "")
    verdict_part = f"_{verdict_code}" if verdict_code else ""
    if doc.document_date:
        d = doc.document_date
        date_part = f"_{d.day:02d}-{d.month:02d}-{d.year}"
    else:
        date_part = ""
    return f"{court_part}_{case_part}{verdict_part}{date_part}"


def unique_verdict_filename(base: str, taken: set[str]) -> str:
    """Return ``base`` if not in ``taken``, else ``base_2``, ``base_3``, …

    The caller is responsible for maintaining ``taken`` across the import run:
    load all existing ``verdict_filename`` values for the source at startup,
    then add each newly assigned name before moving to the next document.

    Example::

        taken = {"HerdRvk_E-100-2020_D_05-05-2020"}
        unique_verdict_filename("HerdRvk_E-100-2020_D_05-05-2020", taken)
        # → "HerdRvk_E-100-2020_D_05-05-2020_2"
    """
    if base not in taken:
        return base
    i = 2
    while f"{base}_{i}" in taken:
        i += 1
    return f"{base}_{i}"


def write_markdown(
    doc: "Document",
    config: "SourceConfig",
    vf: str | None = None,
) -> Path | None:
    """Write .md to disk and return the path, or None if body_text is absent.

    Pass a pre-computed ``vf`` (from ``unique_verdict_filename``) to avoid
    recomputing it and to ensure collision-safe filenames are used.
    """
    if not doc.body_text:
        return None
    if vf is None:
        vf = verdict_filename(doc, config)
    md_path = config.markdown_path(vf)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(to_markdown(doc, config), encoding="utf-8")
    return md_path
