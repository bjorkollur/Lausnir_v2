"""Parse Icelandic regulations (reglugerðir) into structured Document data.

Three sources, one output shape (see scripts/fetch_reglugerdir.py for where they live):
  api.reglugerd.is       consolidated text: <h2 class="chapter__title">, <h3 class="article__title">
  api.stjornartidindi.is the text as published in B-deild; newer adverts use the same
                         classes, older ones are Word HTML with one word per line
  www.reglugerd.is       old Eplica site, the published text; either the same classes or
                         Word HTML with centred headings ("I. KAFLI", "1. gr.") in a <div>
                         or <p>, lines separated by <br>

All three are reduced to a flat list of blocks (chapter, article, para, heading,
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
