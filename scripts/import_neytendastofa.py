"""Import Neytendastofa decisions and Áfrýjunarnefnd neytendamála rulings.

Both are published on neytendastofa.is as PDF files linked from HTML tables:

- ``neytendastofa``: one listing page per year (``/akvardanir/akvardanir-YYYY/``,
  1994 onwards; 2008 is spelt ``akvardandir-2008`` and 2005 is split into two
  sub-pages). Decisions up to mid-2005 were taken by *samkeppnisráð*, which
  handled consumer matters before Neytendastofa was founded; they get
  ``court = "Samkr."`` so their urlausn names the body that issued them.
- ``afryjunarnefnd_neytendamala``: a single listing page. The appellant is read
  from the title ("Kæra X á ákvörðun Neytendastofu …") and the appealed
  decision's number, when given, is kept in ``raw_api_data.appealed_decision``.

The original PDF is stored under ``RAW_DIR/{short_name}/{verdict_filename}.pdf``.
Both sources live on the same host, so they run one after the other with
``_REQUEST_DELAY`` between every request.

Usage (cwd must be the main checkout — checkpoints are cwd-relative):
    uv run python scripts/import_neytendastofa.py                       # both sources
    uv run python scripts/import_neytendastofa.py --source neytendastofa --limit 5
    uv run python scripts/import_neytendastofa.py --new-only            # latest two years + new rulings
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import time
import uuid
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import func, null as sa_null, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

import engine.database.connection as _db_conn
from engine.config.sources import SourceConfig, get_config
from engine.database.connection import init_db
from engine.database.models import Document, Source
from engine.processors.pdf_parser import docling_ocr_pdf, parse_pdf
from engine.processors.renderer import unique_verdict_filename, verdict_filename, write_markdown
from engine.processors.validator import validate

log = logging.getLogger(__name__)

_BASE_URL = "https://neytendastofa.is"
_HUB_URL = f"{_BASE_URL}/akvardanir/"
_APPEALS_URL = f"{_BASE_URL}/akvardanir/urskurdir-afryjunarnefndar-neyte/"
_REQUEST_DELAY = 1.5
_MIN_TEXT = 200          # below this the PDF is a scan: OCR it (Docling + Tesseract isl)
_CHECKPOINT_DIR = Path("checkpoints")
_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; Lausnir/2.0; +https://lausnir.is)"}

SOURCES = ("neytendastofa", "afryjunarnefnd_neytendamala")
_SAMKR = "Samkr."
# Neytendastofa took over consumer protection from samkeppnisráð on 1 July 2005.
_NS_START = date(2005, 7, 1)

_MONTHS = {
    "janúar": 1, "febrúar": 2, "mars": 3, "apríl": 4, "maí": 5, "júní": 6,
    "júlí": 7, "ágúst": 8, "september": 9, "október": 10, "nóvember": 11, "desember": 12,
}
# '29. apríl. 2020' (stray dot after the month) occurs in signatures
_DATE = r"(\d{1,2})\.\s*(janúar|febrúar|mars|apríl|maí|júní|júlí|ágúst|september|október|nóvember|desember)\.?\s+(\d{4})"
_DATE_RX = re.compile(_DATE, re.I)
_NS_SIGN_RX = re.compile(r"Neytendastof[au]\w*,?\s+" + _DATE, re.I)
_ANM_HEARD_RX = re.compile(r"Þann\s+" + _DATE + r"\s+(?:er|var)\s+tekið\s+fyrir", re.I)
_SAMKR_RX = re.compile(r"fund\w*\s+samkeppnisráðs", re.I)
_YEAR_PAGE_RX = re.compile(r"/akvardanir/akvarda\w*-\d{4}/")
# 'Kæra X á ákvörðun …', 'Kærur X og Y á ákvörðunum …', 'Kæra X vegna …', 'Kæra X 6. júlí 2007 …'
# 'á' alone does not end the name ('Kæra Toyota á Íslandi hf. á ákvörðun …').
_APPELLANT_RX = re.compile(
    r"^(Kær(?:a|ur))\s+(?!á\s)(.+?)\s+(?:á\s+(?:\S+\s+)?ákvörð|á\s+grundvelli\s|vegna\s|\d{1,2}\.\s)",
    re.I)
# At most 80 characters between 'ákvörðun Neytendastofu' and 'nr.', none of them
# opening a statute reference: '… brotið gegn 2. mgr. 9. gr. laga nr. 57/2005' is not it.
_APPEALED_RX = re.compile(
    r"ákvörð\w*\s+Neytendastofu\b(?:(?!\b(?:lög|laga|reglu|reglna|gr\.))[\s\S]){0,80}?\bnr\.\s*(\d{1,3}/\d{4})",
    re.I)


# ── HTTP ───────────────────────────────────────────────────────────────────────

class _Client:
    """httpx client that waits ``_REQUEST_DELAY`` between requests."""

    def __init__(self) -> None:
        self._c = httpx.Client(headers=_HEADERS, follow_redirects=True, timeout=60)
        self._last = 0.0

    def get(self, url: str) -> httpx.Response:
        wait = self._last + _REQUEST_DELAY - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            return self._c.get(url)
        finally:
            self._last = time.monotonic()

    def close(self) -> None:
        self._c.close()


# ── Listing ────────────────────────────────────────────────────────────────────

def _parse_rows(html: str, page_url: str) -> list[dict]:
    """Rows of a listing table: number, title and PDF link."""
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for tr in soup.select("tr"):
        tds = tr.find_all("td")
        if len(tds) < 2:
            continue
        nr = tds[0].get_text(" ", strip=True)
        a = tr.find("a", href=True)
        if not a or not re.match(r"\d", nr):
            continue                      # header row ('Nr.' / 'Heiti')
        href = urljoin(page_url, a["href"])
        rows.append({"nr": nr, "title": tds[1].get_text(" ", strip=True),
                     "pdf_url": href, "page": page_url})
    return rows


def _year_pages(client: _Client) -> list[str]:
    r = client.get(_HUB_URL)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    pages = {urljoin(_BASE_URL, a["href"]) for a in soup.find_all("a", href=True)
             if _YEAR_PAGE_RX.search(a["href"])}
    return sorted(pages, key=lambda u: re.search(r"(\d{4})", u).group(1), reverse=True)


def list_rows(client: _Client, short_name: str, new_only: bool) -> list[dict]:
    if short_name == "afryjunarnefnd_neytendamala":
        r = client.get(_APPEALS_URL)
        r.raise_for_status()
        rows = _parse_rows(r.text, _APPEALS_URL)
    else:
        pages = _year_pages(client)
        if new_only:
            pages = pages[:2]
        rows, todo, seen_pages = [], list(pages), set()
        while todo:
            page = todo.pop(0)
            if page in seen_pages:
                continue
            seen_pages.add(page)
            r = client.get(page)
            r.raise_for_status()
            rows.extend(_parse_rows(r.text, page))
            # 2005 is split into sub-pages under the year page.
            prefix = urlparse(page).path
            for a in BeautifulSoup(r.text, "html.parser").find_all("a", href=True):
                sub = urljoin(page, a["href"])
                if urlparse(sub).path.startswith(prefix) and urlparse(sub).path != prefix:
                    todo.append(sub.split("#")[0])
    # The 2005 year page repeats its sub-pages' rows; one row per PDF.
    out, seen = [], set()
    for row in rows:
        if not row["pdf_url"].lower().endswith(".pdf"):
            log.warning("No PDF link for %s (%s): %s", row["nr"], row["title"][:60], row["pdf_url"])
            continue
        key = external_id(row)
        if key not in seen:
            seen.add(key)
            out.append(row)
    return out


def external_id(row: dict) -> str:
    """Stable id: the PDF path under /library/Files/ (numbers repeat across series)."""
    path = unquote(urlparse(row["pdf_url"]).path)
    return path.split("/library/Files/", 1)[-1]


# ── Extraction ─────────────────────────────────────────────────────────────────

def normalise_case_number(nr: str) -> str:
    """'05/2025' → '5/2025'; '20/2012 og 22/2012' → '20/2012 og 22/2012'."""
    return re.sub(r"\b0+(\d)", r"\1", nr.strip())


def _to_date(m: re.Match) -> date | None:
    try:
        return date(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1)))
    except (KeyError, ValueError):
        return None


def _plausible(d: date | None, case_year: int | None) -> bool:
    if d is None:
        return False
    if case_year is None:
        return 1990 <= d.year <= date.today().year + 1
    return case_year - 1 <= d.year <= case_year + 2 and d <= date.today()


def find_date(text: str, short_name: str, case_year: int | None) -> date | None:
    """Decision date, from the most specific marker to the least."""
    candidates: list[date | None] = []
    if short_name == "afryjunarnefnd_neytendamala":
        candidates += [_to_date(m) for m in _ANM_HEARD_RX.finditer(text[:3000])]
    else:
        candidates += [_to_date(m) for m in reversed(list(_NS_SIGN_RX.finditer(text)))]
        # samkeppnisráð: 'Mánudagurinn 26. október 1998 kl. 10:00' heads the page.
        candidates += [_to_date(m) for m in _DATE_RX.finditer(text[:300])]
    candidates += [_to_date(m) for m in reversed(list(_DATE_RX.finditer(text[-800:])))]
    candidates += [_to_date(m) for m in _DATE_RX.finditer(text[:1500])]
    for d in candidates:
        if _plausible(d, case_year):
            return d
    return None


def _case_year(case_number: str) -> int | None:
    m = re.search(r"/(\d{4})\b", case_number)
    return int(m.group(1)) if m else None


def is_samkeppnisrad(row: dict, text: str, doc_date: date | None) -> bool:
    """2005 is the only year with both bodies; its sub-pages say which is which."""
    if "---samkeppnisrad" in row["page"]:
        return True
    if "---neytendastofa" in row["page"]:
        return False
    if _SAMKR_RX.search(text[:600]):
        return True
    return doc_date is not None and doc_date < _NS_START


def appellants(title: str) -> list[str]:
    """Appellants named in the title; 'Kærur' (plural) joins several with 'og'."""
    m = _APPELLANT_RX.search(title.strip())
    if not m:
        return []
    names = m.group(2)
    parts = re.split(r"\s+og\s+|,\s+", names) if m.group(1).lower() == "kærur" else [names]
    return [n.strip(" ,") for n in parts if n.strip(" ,")]   # keep the dot of 'ehf.' / 'ohf.'


def appealed_decision(title: str, text: str) -> str | None:
    for s in (title, text[:1500]):
        m = _APPEALED_RX.search(s)
        if m:
            return normalise_case_number(m.group(1))
    return None


def build_document(row: dict, text: str | None, source_id: uuid.UUID,
                   config: SourceConfig) -> Document:
    case_number = normalise_case_number(row["nr"])
    body = text or ""
    doc_date = find_date(body, config.short_name, _case_year(case_number)) if body else None
    raw: dict[str, Any] = {
        "nr": row["nr"], "title": row["title"], "pdf_url": row["pdf_url"],
        "listing_url": row["page"],
    }
    court = config.abbreviation
    plaintiffs = defendants = None
    if config.short_name == "neytendastofa":
        if is_samkeppnisrad(row, body, doc_date):
            court = _SAMKR
            raw["issuer"] = "samkeppnisráð"
        else:
            raw["issuer"] = "Neytendastofa"
    else:
        names = appellants(row["title"])
        if names:
            plaintiffs = [{"name": n} for n in names]
            defendants = [{"name": "Neytendastofa"}]
        appealed = appealed_decision(row["title"], body)
        if appealed:
            raw["appealed_decision"] = appealed
    doc = Document(
        id=uuid.uuid4(),
        source_id=source_id,
        external_id=external_id(row),
        url=row["pdf_url"],
        raw_api_data=raw,
        case_number=case_number,
        document_date=doc_date,
        court=court,
        verdict_type=config.verdict_type_default,
        instance_tier=config.instance_tier,
        plaintiffs=plaintiffs,
        defendants=defendants,
        keywords=None,
        summary=row["title"] or None,
        body_text=text or None,
        lower_body_text=None,
    )
    doc.validation_errors = validate(doc, config) or None
    return doc


_IMAGE_TAG_RX = re.compile(r"[ \t]*<!--\s*image\s*-->[ \t]*\n?")


def clean_text(text: str) -> str:
    """Docling marks every picture with '<!-- image -->'; they are not text."""
    return _IMAGE_TAG_RX.sub("", text).strip()


def pdf_text(pdf: bytes, label: str) -> tuple[str | None, bool]:
    """(text, ocr_used)."""
    text = parse_pdf(pdf) or ""
    if len(text.strip()) >= _MIN_TEXT:
        return text, False
    log.info("no text layer, OCR: %s", label)
    ocr = clean_text(docling_ocr_pdf(pdf) or "")
    return (ocr or text or None), bool(ocr)


# ── DB helpers ─────────────────────────────────────────────────────────────────

def _checkpoint_file(short_name: str) -> Path:
    return _CHECKPOINT_DIR / f"{short_name}.json"


def _load_checkpoint(short_name: str) -> set[str]:
    f = _checkpoint_file(short_name)
    return set(json.loads(f.read_text()).get("imported_ids", [])) if f.exists() else set()


def _save_checkpoint(short_name: str, ids: set[str]) -> None:
    _CHECKPOINT_DIR.mkdir(exist_ok=True)
    _checkpoint_file(short_name).write_text(
        json.dumps({"imported_ids": sorted(ids), "count": len(ids)}, ensure_ascii=False, indent=1))


async def _ensure_source(session: AsyncSession, config: SourceConfig) -> uuid.UUID:
    src = (await session.execute(
        select(Source).where(Source.short_name == config.short_name))).scalar_one_or_none()
    if src is not None:
        return src.id
    src_id = uuid.uuid4()
    session.add(Source(id=src_id, short_name=config.short_name,
                       display_name=config.display_name, base_url=_BASE_URL))
    await session.flush()
    return src_id


def _v(val: Any) -> Any:
    return sa_null() if val is None else val


async def _upsert(session: AsyncSession, doc: Document) -> None:
    cols = ("url", "raw_api_data", "case_number", "document_date", "court", "verdict_type",
            "instance_tier", "plaintiffs", "defendants", "keywords", "summary", "body_text",
            "lower_body_text", "validation_errors")
    values = {"id": doc.id, "source_id": doc.source_id, "external_id": doc.external_id,
              **{c: _v(getattr(doc, c)) for c in cols}}
    update_cols = {c: values[c] for c in cols}
    update_cols["updated_at"] = func.now()
    await session.execute(
        pg_insert(Document).values(**values)
        .on_conflict_do_update(constraint="uq_doc_source_external", set_=update_cols))


# ── Main ───────────────────────────────────────────────────────────────────────

async def import_source(client: _Client, short_name: str, *, limit: int | None,
                        new_only: bool) -> None:
    config = get_config(short_name)
    imported = _load_checkpoint(short_name)
    rows = list_rows(client, short_name, new_only)
    todo = [r for r in rows if external_id(r) not in imported]
    if limit is not None:
        todo = todo[:limit]
    log.info("%s: %d listed, %d to import", short_name, len(rows), len(todo))
    if not todo:
        return

    async with _db_conn.AsyncSessionLocal() as session:
        source_id = await _ensure_source(session, config)
        await session.commit()
        taken = set((await session.execute(
            select(Document.verdict_filename).where(
                Document.source_id == source_id, Document.verdict_filename.isnot(None))
        )).scalars().all())

    ok = warn = fail = 0
    for i, row in enumerate(todo, 1):
        label = f"{row['nr']} ({external_id(row)})"
        try:
            r = client.get(row["pdf_url"])
            if r.status_code == 404:
                log.warning("PDF 404 %s: %s", label, row["pdf_url"])
                fail += 1
                continue
            r.raise_for_status()
            pdf = r.content
            text, ocr = pdf_text(pdf, label)
            doc = build_document(row, text, source_id, config)
            if ocr:
                doc.raw_api_data["ocr"] = "docling-tesseract-isl"

            vf = unique_verdict_filename(verdict_filename(doc, config), taken)
            taken.add(vf)
            doc.verdict_filename = vf
            pdf_path = config.pdf_path(vf)
            pdf_path.parent.mkdir(parents=True, exist_ok=True)
            pdf_path.write_bytes(pdf)

            async with _db_conn.AsyncSessionLocal() as session:
                await _upsert(session, doc)
                await session.execute(
                    update(Document)
                    .where(Document.source_id == source_id, Document.external_id == doc.external_id)
                    .values(verdict_filename=vf))
                await session.commit()
            try:
                write_markdown(doc, config, vf=vf)
            except Exception as exc:  # rendering is derivable; never lose the import over it
                log.warning("write_markdown failed %s: %s", label, exc)

            imported.add(doc.external_id)
            _save_checkpoint(short_name, imported)
            errs = [e["field"] for e in (doc.validation_errors or []) if e["field"] != "keywords"]
            if errs:
                warn += 1
                log.warning("[%d/%d] WARN %s %s: %s", i, len(todo), doc.court, label, errs)
            else:
                ok += 1
                log.info("[%d/%d] OK   %s %s %s", i, len(todo), doc.court, doc.case_number,
                         doc.document_date)
        except Exception as exc:
            fail += 1
            log.error("[%d/%d] FAIL %s: %s", i, len(todo), label, exc, exc_info=True)
    log.info("%s done: %d ok, %d with warnings, %d failed", short_name, ok, warn, fail)


async def ocr_missing(short_name: str) -> None:
    """Re-read stored PDFs of rows without text (scans), OCR them, rebuild the row."""
    config = get_config(short_name)
    async with _db_conn.AsyncSessionLocal() as session:
        rows = (await session.execute(
            select(Document).join(Source, Source.id == Document.source_id)
            .where(Source.short_name == short_name,
                   (Document.body_text.is_(None)) | (func.length(Document.body_text) < _MIN_TEXT))
        )).scalars().all()
    log.info("%s: %d rows without text", short_name, len(rows))
    for d in rows:
        path = config.pdf_path(d.verdict_filename)
        if not path.exists():
            log.warning("no stored PDF for %s: %s", d.external_id, path)
            continue
        raw = d.raw_api_data
        row = {"nr": raw["nr"], "title": raw["title"], "pdf_url": raw["pdf_url"], "page": raw["listing_url"]}
        text, ocr = pdf_text(path.read_bytes(), d.external_id)
        new = build_document(row, text, d.source_id, config)
        if ocr:
            new.raw_api_data["ocr"] = "docling-tesseract-isl"
        new.verdict_filename = d.verdict_filename      # keep the file name the PDF is stored under
        async with _db_conn.AsyncSessionLocal() as session:
            await _upsert(session, new)
            await session.commit()
        try:
            write_markdown(new, config, vf=new.verdict_filename)
        except Exception as exc:
            log.warning("write_markdown failed %s: %s", d.external_id, exc)
        log.info("OCR %s %s: %d chars, date %s", new.court, new.case_number,
                 len(new.body_text or ""), new.document_date)


async def rebuild(short_name: str) -> None:
    """Re-derive every row from its stored raw data and text: no network, no OCR.

    For extraction or validation changes. The verdict_filename (and so the
    stored PDF and markdown name) is kept even if the date changes.
    """
    config = get_config(short_name)
    async with _db_conn.AsyncSessionLocal() as session:
        rows = (await session.execute(
            select(Document).join(Source, Source.id == Document.source_id)
            .where(Source.short_name == short_name))).scalars().all()
    changed = 0
    for d in rows:
        raw = d.raw_api_data
        row = {"nr": raw["nr"], "title": raw["title"], "pdf_url": raw["pdf_url"], "page": raw["listing_url"]}
        new = build_document(row, clean_text(d.body_text) if d.body_text else None, d.source_id, config)
        if raw.get("ocr") or "<!-- image -->" in (d.body_text or ""):   # only Docling writes the tag
            new.raw_api_data["ocr"] = raw.get("ocr") or "docling-tesseract-isl"
        new.verdict_filename = d.verdict_filename
        if (new.document_date, new.court, new.validation_errors, new.body_text) != (
                d.document_date, d.court, d.validation_errors, d.body_text):
            changed += 1
            async with _db_conn.AsyncSessionLocal() as session:
                await _upsert(session, new)
                await session.commit()
            try:
                write_markdown(new, config, vf=new.verdict_filename)
            except Exception as exc:
                log.warning("write_markdown failed %s: %s", d.external_id, exc)
    log.info("%s: rebuilt %d rows, %d changed", short_name, len(rows), changed)


async def main(sources: list[str], limit: int | None, new_only: bool, ocr: bool = False,
               rebuild_rows: bool = False) -> None:
    await init_db()
    if rebuild_rows:
        for s in sources:
            await rebuild(s)
        return
    if ocr:
        for s in sources:
            await ocr_missing(s)
        return
    client = _Client()
    try:
        for s in sources:
            await import_source(client, s, limit=limit, new_only=new_only)
    finally:
        client.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
    p = argparse.ArgumentParser()
    p.add_argument("--source", choices=SOURCES, action="append",
                   help="Repeatable; default: both")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--new-only", action="store_true",
                   help="Neytendastofa: only the two newest year pages. Known PDFs are always skipped.")
    p.add_argument("--ocr-missing", action="store_true",
                   help="OCR stored PDFs of rows that have no text; no network")
    p.add_argument("--rebuild", action="store_true",
                   help="Re-derive all rows from stored raw data and text; no network")
    a = p.parse_args()
    asyncio.run(main(a.source or list(SOURCES), a.limit, a.new_only, a.ocr_missing, a.rebuild))
