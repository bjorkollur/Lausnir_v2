"""Parse Icelandic regulations (reglugerðir) into structured Document data.

Five sources, one output shape (see scripts/fetch_reglugerdir.py for where they live):
  api.reglugerd.is       consolidated text: <h2 class="chapter__title">, <h3 class="article__title">
  api.stjornartidindi.is the text as published in B-deild; newer adverts use the same
                         classes, older ones are Word HTML with one word per line
  www.reglugerd.is       old Eplica site, the published text; either the same classes or
                         Word HTML with centred headings ("I. KAFLI", "1. gr.") in a <div>
                         or <p>, lines separated by <br>
  official B-deild PDF   last resort for regulations no site has text for; the
                         layout (indent, centring) gives paragraphs and headings
  printed volumes        to 2000, for what no website has: already read into the same
                         shape by scripts/read_bdeild.py

The first four are reduced to a flat list of blocks (chapter, article, para, heading,
appendix, sig), which become `provisions` in the lagasafn shape
({num, suffix, text, sub: [{num, text}]}, plus title/chapter/provisional) and a
`body_text` with "N. gr. M. mgr." prefixes, so passages, the law panel and
/api/provision can treat a regulation like a statute.
"""
from __future__ import annotations

import html as html_lib
import re
from datetime import date
from typing import Any

from bs4 import BeautifulSoup, NavigableString, Tag

# ── Names and numbers ──────────────────────────────────────────────────────────


_NAME_RE = re.compile(r"^\s*0*(\d+)([A-Za-z]*)\s*[/-]\s*(\d{4})\s*$")


def _name_parts(name: str) -> tuple[int, str, str]:
    """'0540/2020' → (540, '', '2020'); '162V/1998' (appendices published as their own
    number) → (162, 'V', '1998')."""
    m = _NAME_RE.match(name)
    if not m:
        raise ValueError(f"Not a regulation number: {name!r}")
    return int(m.group(1)), m.group(2), m.group(3)


def case_number(name: str) -> str:
    """'0540/2020' or '0540-2020' → '540/2020'."""
    nr, suffix, year = _name_parts(name)
    return f"{nr}{suffix}/{year}"


def external_id(name: str) -> str:
    """'540/2020' → '0540-2020' (api.reglugerd.is's own zero-padded form)."""
    nr, suffix, year = _name_parts(name)
    return f"{nr:04d}{suffix}-{year}"


def sort_key(name: str) -> tuple[int, int, str]:
    nr, suffix, year = _name_parts(name)
    return int(year), nr, suffix


def _date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


_WS = re.compile(r"\s+")


def _text(el: Tag | NavigableString | str) -> str:
    raw = el if isinstance(el, str) else el.get_text(" ")
    raw = html_lib.unescape(raw).replace("­", "").replace("\xa0", " ")
    return re.sub(r"\s+([.,;:)])", r"\1", _WS.sub(" ", raw)).strip()


_MONTHS = ("janúar", "febrúar", "mars", "apríl", "maí", "júní", "júlí", "ágúst", "september", "október", "nóvember", "desember")


def made_up_date(recorded: date | None, signed: date | None, body_text: str) -> bool:
    """reglugerd.is has 30 June, or one of the first days of July, where it does not know the date of an old regulation;
    many are then dated before they were signed. Others carry the day the record was changed (2010, 2012) or no year at
    all (0008). The date stands when the regulation itself names it, and in July also when it can be the day of
    publication."""
    if recorded is None or signed is None or recorded == signed:
        return False
    days = (recorded - signed).days
    unknown = (6, 30) <= (recorded.month, recorded.day) <= (7, 11)
    if days < -366 or (days < 0 and (recorded.month, recorded.day) == (6, 30)):
        return True
    if not unknown and days <= 366:
        return False
    if re.search(rf"\b{recorded.day}\.\s*{_MONTHS[recorded.month - 1]}\s+{recorded.year}\b", body_text):
        return False
    return days > 366 or (recorded.month, recorded.day) == (6, 30) or not 0 <= days <= 31


def date_stands(recorded: date | None, published: date, *texts: str) -> bool:
    """From 2001 Stjórnartíðindi say what day a regulation was published. reglugerd.is dates most of them that day or
    the day after, but gives thousands the day somebody changed the record (26 February 2010, on 259 of them). Its date
    stands when it is one of those two, or when the regulation itself names it."""
    if recorded is None:
        return False
    if (recorded - published).days in (0, 1):
        return True
    no_year = r"|(?!\s*\d{4})" if 0 < (recorded - published).days < 366 else ""       # "1. ágúst nk."
    named = re.compile(rf"(?<!\d){recorded.day}\.\s*{_MONTHS[recorded.month - 1]}\b(?:\s+{recorded.year}\b{no_year})", re.IGNORECASE)
    return any(named.search(text) for text in texts)


def gazette_text(body: dict | None) -> str:
    """The words of an advert from api.stjornartidindi.is, without the markup."""
    html = (((body or {}).get("advert") or {}).get("document") or {}).get("html") or ""
    return _WS.sub(" ", html_lib.unescape(re.sub(r"<[^>]+>", " ", html)).replace("\xad", ""))


def clean_title(title: str) -> str:
    """'REGLUGERÐ um úðabrúsa.' → 'Reglugerð um úðabrúsa.' (Stjórnartíðindi set the
    type word in capitals)."""
    title = _WS.sub(" ", title).strip()
    m = re.match(r"^([A-ZÁÐÉÍÓÚÝÞÆÖ]{2,})(\s.*)?$", title)
    if m:
        title = m.group(1).capitalize() + (m.group(2) or "")
    return title


# ── HTML → blocks ──────────────────────────────────────────────────────────────

_CHAPTER_RE = re.compile(r"^\[?([IVXLCDM]+)\.\s*KAFLI\b", re.IGNORECASE)
# "1. gr.", "1. gr. a", "[12. gr. b.]", "1. gr. Gildissvið." (title on the same line)
_ARTICLE_RE = re.compile(r"^\[?(\d+)\.\s*gr\.(?:\s*([a-z])(?=[.\s\]]|$))?\.?\]?\s*(.*)$")
_PROVISIONAL_RE = re.compile(r"^\[?Ákvæði til bráðabirgða", re.IGNORECASE)
# "Velferðarráðuneytinu, 28. febrúar 2012." — the dateline that opens the signature
_DATELINE_RE = re.compile(r",\s*\d{1,2}\.\s*[a-záéíóúýþæö]+\s+\d{4}\.?$", re.IGNORECASE)
_SIG_MISC_RE = re.compile(r"^(B deild - Útgáfudagur|F\.\s*h\.\s*r\.)", re.IGNORECASE)
_APPENDIX_RE = re.compile(
    r"^\[?(?:[IVXLC]+\.\s*|\d+\.\s*)?(VIÐAUKI|Viðauki|VIÐAUKAR|Viðaukar|FYLGISKJAL|Fylgiskjal|FYLGISKJÖL|Fylgiskjöl)\b")
_SIG_CLASSES = ("signature", "additional_member", "FHUndirskr", "Dags")
_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_DOUBLE_BR_RE = re.compile(r"(?:<br\s*/?>\s*){2,}", re.IGNORECASE)
# Only as text right after a tag, never an attribute inside one.
_TAG_TAIL_RE = re.compile(r"(?<=>)(\s*)[a-z-]+=(?:'|&#39;)[^<>'&]*(?:'|&#39;)\s*&gt;")


def _align(el: Tag) -> str | None:
    a = (el.get("align") or "").lower()
    if a:
        return a
    m = re.search(r"text-align:\s*(\w+)", el.get("style") or "")
    return m.group(1).lower() if m else None


def _classes(el: Tag) -> str:
    return " ".join(el.get("class") or [])


def _is_sig(el: Tag) -> bool:
    return any(c in _classes(el) for c in _SIG_CLASSES)


def _iter_elements(root: Tag):
    """Yield block-level elements in document order, descending into wrapper divs.
    A centred div is a heading group in the old Word HTML and is yielded whole."""
    for child in root.children:
        if not isinstance(child, Tag):
            if isinstance(child, NavigableString) and _text(child):
                yield child
            continue
        wrapper = child.name in ("div", "section", "span", "tbody", "font", "center")
        if wrapper and not _is_sig(child) and not (child.name == "div" and _align(child) in ("center", "right")):
            yield from _iter_elements(child)
        else:
            yield child


def _split_br(el: Tag, every: bool) -> list[str]:
    """Text pieces of `el` split at <br>: at every one (heading groups) or only at a
    blank line (two or more in a row, the old Word HTML's paragraph break)."""
    pieces = (_BR_RE if every else _DOUBLE_BR_RE).split(el.decode_contents())
    return [t for t in (_text(BeautifulSoup(x, "html.parser")) for x in pieces) if t]


def _list_text(el: Tag) -> str:
    if el.name in ("ol", "ul"):
        items = []
        kind = (el.get("type") or "1") if el.name == "ol" else None
        for i, li in enumerate(el.find_all("li", recursive=False), 1):
            if kind == "a":
                marker = f"{chr(96 + i)}." if i <= 26 else f"{i}."
            elif kind is not None:
                marker = f"{i}."
            else:
                marker = "–"
            t = _text(li)
            if t:
                items.append(f"{marker} {t}")
        return "\n".join(items)
    if el.name == "table":
        rows = []
        for tr in el.find_all("tr"):
            cells = [_text(td) for td in tr.find_all(["td", "th"])]
            if any(cells):
                rows.append(" ".join(c for c in cells if c))
        return "\n".join(rows)
    return _text(el)


def _article_block(label: str, title: str, provisional: bool) -> dict[str, Any]:
    label = label.strip().rstrip(":")
    m = _ARTICLE_RE.match(label)
    if m and not provisional:
        return {"kind": "article", "num": int(m.group(1)),
                "suffix": (m.group(2) or "").lower() or None,
                "title": title or m.group(3).strip()}
    # "Ákvæði til bráðabirgða." or "Ákvæði til bráðabirgða. I."
    return {"kind": "article", "num": None, "suffix": None, "title": title,
            "label": label or "Ákvæði til bráðabirgða", "provisional": True}


class _Lines:
    """Classifies text lines into blocks, remembering what came just before."""

    def __init__(self) -> None:
        self.blocks: list[dict[str, Any]] = []
        self.in_signature = False
        self.in_appendix = False
        self.awaiting_title: dict | None = None   # chapter/article whose title line may follow

    def add(self, block: dict) -> None:
        self.blocks.append(block)
        self.in_signature = self.in_appendix = False
        self.awaiting_title = block if block["kind"] in ("chapter", "article") and not block["title"] else None

    def para(self, text: str, attach: bool = False) -> None:
        """Lists and tables continue the paragraph that introduces them."""
        self.awaiting_title = None
        last = self.blocks[-1] if self.blocks else None
        if attach and last and last["kind"] in ("para", "appendix"):
            last["text"] += "\n" + text
        else:
            self.blocks.append({"kind": "appendix" if self.in_appendix else "para", "text": text})

    def sig(self, text: str) -> None:
        self.blocks.append({"kind": "sig", "text": text})
        self.in_signature = True

    def line(self, t: str, centred: bool) -> None:
        short = len(t) < 80
        if not self.in_appendix and short:
            if _CHAPTER_RE.match(t):
                self.add({"kind": "chapter", "label": t, "title": ""})
                return
            if _PROVISIONAL_RE.match(t) and (centred or len(t) < 40):
                self.add(_article_block(t, "", provisional=True))
                return
            m = _ARTICLE_RE.match(t)
            # An uncentred "1. gr. reglugerðarinnar orðist svo:" opens an amending
            # paragraph; only a bare label or a capitalised title is a heading.
            if m and (centred or not m.group(3) or (len(t) < 60 and m.group(3)[:1].isupper())):
                self.add(_article_block(t, "", provisional=False))
                return
        if centred and short and self.awaiting_title is not None:
            self.awaiting_title["title"] = t
            self.awaiting_title = None
            return
        self.awaiting_title = None
        if centred and _APPENDIX_RE.match(t):
            self.blocks.append({"kind": "appendix", "text": t})
            self.in_signature, self.in_appendix = False, True
            return
        if not self.in_appendix and short and (_DATELINE_RE.search(t) or _SIG_MISC_RE.match(t)):
            self.sig(t)
            return
        if self.in_signature and short:
            self.sig(t)
            return
        self.in_signature = False
        if centred and short and not self.in_appendix:
            self.blocks.append({"kind": "heading", "text": t})
            return
        self.para(t)


def html_blocks(fragment: str) -> list[dict[str, Any]]:
    """Flat list of blocks: {'kind': 'chapter'|'article'|'para'|'heading'|'appendix'|'sig'}."""
    soup = BeautifulSoup(fragment, "html.parser")
    lines = _Lines()
    for el in _iter_elements(soup):
        if isinstance(el, NavigableString):
            lines.line(_text(el), centred=False)
            continue
        cls = _classes(el)
        if el.name in ("script", "style", "hr", "br", "img"):
            continue
        if el.name == "h2" and "chapter__title" in cls:
            name_el = el.find("em", class_="chapter__name")
            name = _text(name_el) if name_el else ""
            if name_el:
                name_el.extract()
            lines.add({"kind": "chapter", "label": _text(el), "title": name})
            continue
        if el.name == "h3" and "article__title" in cls:
            name_el = el.find("em", class_="article__name")
            title = _text(name_el) if name_el else ""
            if name_el:
                name_el.extract()
            lines.add(_article_block(_text(el), title, provisional="--provisional" in cls))
            continue
        if _is_sig(el):
            t = _text(el)
            if t:
                lines.sig(t)
            continue
        if el.name in ("ol", "ul", "table", "dl", "pre", "blockquote"):
            t = _list_text(el)
            if t:
                lines.para(t, attach=True)
            continue
        centred = _align(el) in ("center", "right") or el.name in ("h1", "h2", "h3", "h4", "h5", "h6")
        if el.name in ("p", "div", "h1", "h2", "h3", "h4", "h5", "h6"):
            for t in _split_br(el, every=centred):
                lines.line(t, centred=centred)
            continue
        t = _text(el)
        if t:
            lines.line(t, centred=False)
    return lines.blocks


def flat_text(blocks: list[dict]) -> str:
    out = []
    for b in blocks:
        if b["kind"] in ("chapter", "article"):
            label = b.get("label") or (f"{b['num']}. gr." if b.get("num") else "")
            out.append(" ".join(x for x in (label, b.get("title")) if x))
        else:
            out.append(b["text"])
    return "\n\n".join(x for x in out if x)


# ── Blocks → provisions + body_text ───────────────────────────────────────────


def _gr_label(p: dict) -> str:
    if p.get("num") is None:
        return p.get("label") or "Ákvæði til bráðabirgða"
    label = f"{p['num']}. gr."
    if p.get("suffix"):
        label += f" {p['suffix']}."
    return label


def build(blocks: list[dict], appendixes: list[dict] | None = None) -> tuple[list[dict], str]:
    """Returns (provisions, body_text). Headings inside an article open its next
    paragraph; appendix text and the signature go after the articles."""
    provisions: list[dict] = []
    preamble: list[str] = []
    signature: list[str] = []
    appendix: list[str] = []
    chapter: str | None = None
    current: dict | None = None
    heading: str | None = None
    for b in blocks:
        kind = b["kind"]
        if kind == "chapter":
            chapter = " ".join(x for x in (b["label"], b["title"]) if x)
            current = None
        elif kind == "article":
            current = {"num": b["num"]}
            if b.get("suffix"):
                current["suffix"] = b["suffix"]
            if b.get("provisional"):
                current["provisional"] = True
            if b["num"] is None and b.get("label"):
                current["label"] = b["label"]
            if b.get("title"):
                current["title"] = b["title"]
            if chapter:
                current["chapter"] = chapter
            current["sub"] = []
            provisions.append(current)
            heading = None
        elif kind == "sig":
            signature.append(b["text"])
        elif kind == "appendix":
            appendix.append(b["text"])
            current = None
        elif current is None:
            preamble.append(b["text"])
        elif kind == "heading":
            heading = f"{heading}\n{b['text']}" if heading else b["text"]
        else:
            text = f"{heading}\n{b['text']}" if heading else b["text"]
            heading = None
            current["sub"].append({"num": len(current["sub"]) + 1, "text": text})

    for p in provisions:
        p["text"] = " ".join(s["text"] for s in p["sub"])
        if not p["sub"]:
            del p["sub"]

    parts: list[str] = []
    if preamble:
        parts.append("\n\n".join(preamble))
    last_chapter = None
    for p in provisions:
        if p.get("chapter") and p["chapter"] != last_chapter:
            parts.append(p["chapter"])
            last_chapter = p["chapter"]
        label = _gr_label(p)
        head = f"{label} {p['title']}" if p.get("title") else label
        if p.get("sub"):
            lines = [head] if p.get("title") else []
            lines += [f"{label} {s['num']}. mgr.\n{s['text']}" for s in p["sub"]]
            parts.append("\n".join(lines))
        else:
            parts.append(head)
    if signature:
        parts.append("\n".join(signature))
    if appendix:
        parts.append("\n\n".join(appendix))
    for a in appendixes or []:
        a_text = flat_text(html_blocks(a.get("text") or ""))
        parts.append(f"{a.get('title') or 'Viðauki'}\n{a_text}".strip())
    body = "\n\n".join(x for x in parts if x).strip()
    return provisions, re.sub(r"\n{3,}", "\n\n", body)


# ── Consolidation status ──────────────────────────────────────────────────────


def consolidation(history: list[dict] | None) -> tuple[str, list[str]]:
    """From api.reglugerd.is `history`: ('unamended'|'consolidated'|'pending', pending names)."""
    amends = [h for h in (history or []) if h.get("effect") == "amend"]
    if not amends:
        return "unamended", []
    pending = [case_number(h["name"]) for h in amends if h.get("status") == "pending"]
    return ("pending" if pending else "consolidated"), pending


def verdict_type(reg_type: str | None, title: str) -> str:
    if reg_type == "amending":
        return "Breytingarreglugerð"
    if reg_type == "base":
        return "Reglugerð"
    t = title.lower()
    return "Breytingarreglugerð" if re.search(r"\bum (\(\d+\.\) )?breyting(u|ar)? á\b", t) else "Reglugerð"


# ── The three sources ─────────────────────────────────────────────────────────


def parse_api(body: dict) -> dict[str, Any] | None:
    """api.reglugerd.is /regulation/{nr}/current. None if it only redirects."""
    if "redirectUrl" in body or not body.get("text"):
        return None
    provisions, body_text = build(html_blocks(body["text"]), body.get("appendixes"))
    status, pending = consolidation(body.get("history"))
    return {
        "origin": "reglugerd_api",
        "title": clean_title(body.get("title") or ""),
        "reg_type": body.get("type"),
        "effective_date": _date(body.get("effectiveDate")),
        "published_date": _date(body.get("publishedDate")),
        "signature_date": _date(body.get("signatureDate")),
        "repealed": bool(body.get("repealed")),
        "ministry": (body.get("ministry") or {}).get("name"),
        "law_chapters": [c.get("name") for c in body.get("lawChapters") or [] if c.get("name")],
        "provisions": provisions,
        "body_text": body_text,
        "text_status": status,
        "pending_amendments": pending,
        "pdf_url": body.get("originalDoc"),
    }


def parse_stjt(body: dict) -> dict[str, Any] | None:
    """api.stjornartidindi.is /adverts/{uuid}: the text as published."""
    advert = body.get("advert") or body
    doc = advert.get("document") or {}
    if len(re.sub(r"<[^>]+>|\s+", "", doc.get("html") or "")) < 200:
        return None   # older adverts: only the "B deild - Útgáfud.: …" line, text in the PDF
    provisions, body_text = build(html_blocks(doc["html"]))
    return {
        "origin": "stjt",
        "title": clean_title(advert.get("title") or ""),
        "reg_type": None,
        "effective_date": None,
        "published_date": _date(advert.get("publicationDate")),
        "signature_date": _date(advert.get("signatureDate")),
        "repealed": None,
        "ministry": (advert.get("involvedParty") or {}).get("title"),
        "law_chapters": [],
        "provisions": provisions,
        "body_text": body_text,
        "text_status": None,
        "pending_amendments": [],
        "pdf_url": doc.get("pdfUrl"),
    }


_RINFO_HEADS = {
    "breytingareglugerðir": "amended_by", "breytingareglugerð": "amended_by",
    "felld brott með": "repealed_by", "stofnreglugerð": "base", "stofnreglugerðir": "base",
}


def parse_printed(record: dict) -> dict[str, Any] | None:
    """A regulation read out of the scanned volumes of Stjórnartíðindi (scripts/read_bdeild.py): as first printed."""
    if not (record.get("body") or "").strip():
        return None
    return {
        "origin": "bdeild",
        "title": record["title"],
        "reg_type": None,
        "effective_date": None,
        "published_date": None,
        "signature_date": _date(record["date"]),
        "repealed": None,
        "ministry": None,
        "law_chapters": [],
        "provisions": record["provisions"],
        "body_text": record["body"],
        "text_status": "original",
        "pending_amendments": [],
        "pdf_url": None,
    }


def parse_eplica(page: str) -> dict[str, Any] | None:
    """Old www.reglugerd.is page (a 200 response, not the 302 to island.is)."""
    soup = BeautifulSoup(page, "html.parser")
    h1 = soup.find("h1")
    if h1 is None:
        return None
    repealed = "Brottfallin" in _text(h1)
    small = h1.find("small")
    if small:
        small.extract()
    title = _text(h1)

    meta: dict[str, list[str]] = {}
    pdf_url = None
    rinfo = soup.find("div", class_="rinfo")
    if rinfo:
        for h3 in rinfo.find_all("h3"):
            key = _RINFO_HEADS.get(_text(h3).rstrip(":").lower())
            ul = h3.find_next_sibling("ul")
            if key and ul:
                for s in ul.find_all("span", class_="nr"):
                    nr = _text(s)
                    if "/" not in nr:
                        continue
                    try:
                        meta.setdefault(key, []).append(case_number(nr))
                    except ValueError:
                        # Old-site appendix parts such as "365/1998V2": no regulation
                        # of their own in the catalog, kept as printed.
                        meta.setdefault("unparsed", []).append(nr)
        for a in rinfo.find_all("a", href=True):
            if a["href"].startswith("https://adverts.stjornartidindi.is/"):
                pdf_url = a["href"]

    # The text runs from the end of the rinfo box to the print buttons.
    container = rinfo.parent if rinfo else h1.parent
    parts, started = [], rinfo is None
    for child in container.children:
        if child is rinfo:
            started = True
            continue
        if not started or child is h1:
            continue
        if isinstance(child, Tag) and "buttons" in _classes(child):
            break
        parts.append(str(child))
    # Some pages carry the tail of a truncated tag as text: "yle='text-align:center'>".
    provisions, body_text = build(html_blocks(_TAG_TAIL_RE.sub(r"\1", "".join(parts))))
    return {
        "origin": "eplica",
        "title": clean_title(title),
        "reg_type": "amending" if meta.get("base") else None,
        "effective_date": None,
        "published_date": None,
        "signature_date": None,
        "repealed": repealed,
        "ministry": None,
        "law_chapters": [],
        "provisions": provisions,
        "body_text": body_text,
        "text_status": None,
        "pending_amendments": [],
        "pdf_url": pdf_url,
        "eplica_meta": meta,
    }


# ── Official PDF (adverts.stjornartidindi.is) ──────────────────────────────────
# Two layouts: from 2005 one advert per file with "Nr. 602 ... 23. júní 2005" on top of
# each page; before that, pages cut from the printed issue, with a running header,
# margins that alternate between odd and even pages, and neighbouring adverts at the
# start or end. Every advert opens with a large heading (REGLUGERÐ, AUGLÝSING, ...)
# just under its "Nr. 575" label.
_DOC_HEADING_RE = re.compile(r"^(REGLUGERÐ|REGLUR|AUGLÝSING|GJALDSKRÁ|SAMÞYKKT)\b")
_PDF_HEAD_RE = re.compile(r"^(Nr\.\s*\d+\w*\b.*|\d{1,2}\.\s+\w+\s+\d{4}|\d{1,5})$")
_PDF_DATE = r"\d{1,2}\.\s+\w+\s+\d{4}"
_PDF_NR_RE = re.compile(rf"^(?:{_PDF_DATE}\s+)?Nr\.\s*(\d+\w*)(?:\s+{_PDF_DATE})?$")
_PDF_FOOT_RE = re.compile(r"^(Stjórnartíðindi B\b.*Útgáfudagur|Gutenberg$)")
_PDF_TOP = 125          # page headers sit above this
_HEADING_SIZE = 13.0    # advert headings are ~16 pt, text ~10.5 pt


def _join_wrapped(text: str, nxt: str) -> str:
    """Join a wrapped line: 'eftir-' + 'farandi' -> 'eftirfarandi', 'Austur-' + 'Atlantshafs'
    keeps its hyphen, otherwise a space."""
    if re.search(r"\w-$", text):
        return text[:-1] + nxt if nxt[:1].islower() else text + nxt
    return f"{text} {nxt}"


def _pdf_rows(path) -> list[dict]:
    """Physical lines of every page, page headers and footers dropped, with page-relative
    geometry: {'page', 'x0', 'x1', 'left', 'right', 'size', 'text', 'nr'}."""
    import fitz
    rows: list[dict] = []
    with fitz.open(path) as doc:
        for pn, page in enumerate(doc):
            by_y: dict[int, list] = {}
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    t = "".join(sp["text"] for sp in line["spans"]).strip()
                    if not t:
                        continue
                    x0, y0, x1, _ = line["bbox"]
                    size = max(sp["size"] for sp in line["spans"])
                    by_y.setdefault(round(y0 / 3), []).append((x0, x1, t, size, y0))
            page_rows = []
            for key in sorted(by_y):
                parts = sorted(by_y[key])
                text = "  ".join(p[2] for p in parts)
                y0 = min(p[4] for p in parts)
                nr = _PDF_NR_RE.match(text)
                if _PDF_FOOT_RE.match(text):
                    continue
                if y0 < _PDF_TOP and _PDF_HEAD_RE.match(re.sub(r"\s+", " ", text)):
                    # The "Nr. 575" label of an advert that starts on this page is kept as
                    # a marker; running headers are dropped.
                    if not nr:
                        continue
                page_rows.append({"page": pn, "x0": parts[0][0], "x1": parts[-1][1], "text": text,
                                  "size": max(p[3] for p in parts), "nr": nr.group(1) if nr else None})
            body = [r for r in page_rows if not r["nr"]]
            left = min((r["x0"] for r in body), default=0)
            right = max((r["x1"] for r in body), default=0)
            for r in page_rows:
                r["left"], r["right"] = left, right
            rows += page_rows
    return rows


def _own_advert(rows: list[dict], number: str | None) -> list[dict]:
    """The rows of the advert numbered `number` (the first one if none is labelled so)."""
    starts = [i for i, r in enumerate(rows) if r["size"] > _HEADING_SIZE and _DOC_HEADING_RE.match(r["text"])]
    if not starts:
        return [r for r in rows if not r["nr"]]
    segments = []
    for k, i in enumerate(starts):
        label = next((rows[j]["nr"] for j in range(i - 1, max(i - 4, -1), -1) if rows[j]["nr"]), None)
        end = starts[k + 1] if k + 1 < len(starts) else len(rows)
        segments.append((label, rows[i:end]))
    chosen = next((seg for label, seg in segments if number and label and label.lstrip("0") == number.lstrip("0")),
                  segments[0][1])
    # Drop the next advert's label at the end of the segment.
    return [r for r in chosen if not r["nr"]]


def pdf_lines(path, number: str | None = None) -> list[tuple[str, bool]]:
    """Logical lines (text, centred) of one advert in a native-text B-deild PDF.
    A line at paragraph indent opens a paragraph; flush-left and hanging lines continue
    the paragraph above if its last line ran to the right margin; centred lines stand alone."""
    rows = _own_advert(_pdf_rows(path), number)
    indents = [round(r["x0"] - r["left"]) for r in rows if 10 <= r["x0"] - r["left"] <= 30]
    para_indent = max(set(indents), key=indents.count) if indents else 20
    out: list[list] = []
    prev_full = False
    for r in rows:
        indent = r["x0"] - r["left"]
        centre = (r["left"] + r["right"]) / 2
        centred = indent > 40 and (abs((r["x0"] + r["x1"]) / 2 - centre) < 30 or r["right"] - r["x1"] < 3)
        full = r["right"] - r["x1"] < 12
        if centred:
            out.append([r["text"], True])
            prev_full = False
            continue
        if out and prev_full and not out[-1][1] and abs(indent - para_indent) > 3:
            out[-1][0] = _join_wrapped(out[-1][0], r["text"])
        else:
            out.append([r["text"], False])
        prev_full = full
    return [(t, c) for t, c in out]


def parse_pdf(path, number: str | None = None) -> dict[str, Any] | None:
    """The text of regulation `number` ('602') in an official B-deild PDF. None if the
    file has no text layer."""
    lines = pdf_lines(path, number)
    # Drop the document heading ("REGLUGERÐ") and the centred title under it.
    if lines and _DOC_HEADING_RE.match(lines[0][0]):
        lines = lines[1:]
        while lines and lines[0][1] and not _ARTICLE_RE.match(lines[0][0]) and not _CHAPTER_RE.match(lines[0][0]):
            lines = lines[1:]
    if len("".join(t for t, _ in lines)) < 50:
        return None
    blocks = _Lines()
    for t, centred in lines:
        blocks.line(t, centred=centred)
    provisions, body_text = build(blocks.blocks)
    return {
        "origin": "pdf",
        "title": "",
        "reg_type": None,
        "effective_date": None,
        "published_date": None,
        "signature_date": None,
        "repealed": None,
        "ministry": None,
        "law_chapters": [],
        "provisions": provisions,
        "body_text": body_text,
        "text_status": None,
        "pending_amendments": [],
        "pdf_url": None,
    }
