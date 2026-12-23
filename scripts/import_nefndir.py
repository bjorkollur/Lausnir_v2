"""Import the two out-of-court committees hosted on nefndir.is.

- ``urnefnd_vatrygg``: Úrskurðarnefnd í vátryggingamálum (2017–)
- ``urnefnd_fjarmal``: Úrskurðarnefnd um viðskipti við fjármálafyrirtæki (2017–)

Neither publishes single rulings. Each year has one "Samantekt úrskurða" PDF
holding every ruling of that year in full; the file is replaced (new name)
when rulings are added. This script splits each file into rulings:

- vátryggingamál: every ruling starts with a line of its own, "Mál nr. 12/2025",
  and ends with "Reykjavík, 11. mars 2025." (older: "Reykjavík 7.2.2017").
- fjármál: every ruling starts with "Ár 2025, fimmtudaginn 5. mars, er fundur
  haldinn …" followed by "Fyrir er tekið mál nr. 1/2025:".

Parties are anonymised in the source (M, V, F), so no party fields are set.
``external_id`` is "{file year}:{case number}" (+ "#2" for a repeated heading
in the same file), so a later, renamed edition of a year's file updates the
same rows. The yearly PDFs are kept under ``RAW_DIR/{short_name}/samantekt/``.

Usage (cwd must be the main checkout — checkpoints are cwd-relative):
    uv run python scripts/import_nefndir.py
    uv run python scripts/import_nefndir.py --source urnefnd_fjarmal --limit 5
    uv run python scripts/import_nefndir.py --new-only     # only files not yet imported
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import func, null as sa_null, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

import engine.database.connection as _db_conn
from engine.config.sources import SourceConfig, get_config
from engine.database.connection import init_db
from engine.database.models import Document, Source
from engine.processors.pdf_parser import parse_pdf
from engine.processors.renderer import unique_verdict_filename, verdict_filename, write_markdown
from engine.processors.validator import validate

log = logging.getLogger(__name__)

_BASE_URL = "https://nefndir.is"
_PAGES_API = f"{_BASE_URL}/wp-json/wp/v2/pages"
_REQUEST_DELAY = 2.0
_CHECKPOINT_DIR = Path("checkpoints")
_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; Lausnir/2.0; +https://lausnir.is)"}

PAGE_SLUGS = {
    "urnefnd_vatrygg": "urskurdarnefnd-i-vatryggingamalum",
    "urnefnd_fjarmal": "urskurdarnefnd-um-vidskipti-vid-fjarmalafyrirtaeki",
}

_MONTHS = {
    "janúar": 1, "febrúar": 2, "mars": 3, "apríl": 4, "maí": 5, "júní": 6,
    "júlí": 7, "ágúst": 8, "september": 9, "október": 10, "nóvember": 11, "desember": 12,
}
_MONTH_ALT = "|".join(_MONTHS)

_SUMMARY_LINK_RX = re.compile(r'href="([^"]*samantekt[^"]*\.pdf)"', re.I)
_FILE_YEAR_RX = re.compile(r"urskurda-(\d{4})", re.I)

# vátryggingamál
_VAT_HEAD_RX = re.compile(r"^[ \t]*Mál[ \t]+nr\.?[ \t]*(\d{1,4})[ \t]*/[ \t]*(\d{4})[ \t]*\.?[ \t]*$", re.M)
_REYKJAVIK_RX = re.compile(
    # tolerates the source's typos: 'Reykjavik', '25 júní 2019', '8. maí. 2018'
    r"Reykjav[íi]k,?\s*(\d{1,2})\.?\s*(?:(\d{1,2})\.?\s*(\d{4})|(" + _MONTH_ALT + r")\.?\s+(\d{4}))", re.I)
# Usually a line of its own, sometimes the tail of the keyword line ('Sönnun. Gögn.').
_GOGN_RX = re.compile(r"(?:^|(?<=\s))Gögn\.?[ \t]*$", re.M)
_NIDURSTADA_RX = re.compile(r"^[ \t]*Niðurstaða\.?[ \t]*$", re.M)
_HEADER_LINE_RX = re.compile(
    r"^(?:Nafn\b|Heiti\b|Skráningar|Vátryggingartak|Vátryggður|Tjónþol|M$|M\s+og$|og$|gegn$|V\d?$|"
    r"vátryggingafélag|.*\((?:M|V\d?|A)\)\s*\.?$)", re.I)
_INSURANCE_RX = re.compile(r"^Heiti\s+vátryggingar\s*:\s*(.+?)\.?\s*$", re.M | re.I)

# fjármál
_FJA_HEAD_RX = re.compile(
    r"^[ \t]*Ár[ \t]+(\d{4}),?[ \t]+(?:\w+daginn,?[ \t]+)?(\d{1,2})\.[ \t]*(" + _MONTH_ALT
    + r"),?[ \t]+(?:er|var)[ \t]+fundur", re.M | re.I)
_FJA_NR_RX = re.compile(
    r"Fyrir\s+(?:er|var)\s+(?:tekið\s+mál|tekin\s+(?P<reopen>endurupptaka)\s+máls)\s+nr\.\s*(\d{1,4})\s*/\s*(\d{4})")
_URSKURDARORD_RX = re.compile(r"Ú\s*r\s*s\s*k\s*u\s*r\s*ð\s*a\s*r\s*o\s*r\s*ð\s*:?", re.I)


@dataclass
class Ruling:
    case_number: str
    external_id: str
    text: str
    document_date: date | None
    keywords: list[str] = field(default_factory=list)
    summary: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


# ── Splitting (pure) ───────────────────────────────────────────────────────────

def _reykjavik_date(text: str) -> date | None:
    """The signature date: the last 'Reykjavík, …' line of the ruling."""
    for m in reversed(list(_REYKJAVIK_RX.finditer(text))):
        try:
            if m.group(2):
                return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            return date(int(m.group(5)), _MONTHS[m.group(4).lower()], int(m.group(1)))
        except (KeyError, ValueError):
            continue
    return None


def _plausible(d: date | None, case_year: int) -> date | None:
    if d and case_year - 1 <= d.year <= case_year + 3 and d <= date.today():
        return d
    return None


def _clean(text: str) -> str:
    """Drop lone page numbers and the committee's running title."""
    lines = [ln for ln in text.splitlines()
             if not re.fullmatch(r"\s*\d{1,4}\s*", ln)
             and not re.fullmatch(r"\s*ÚRSKURÐARNEFND (?:Í|UM) [A-ZÁÉÍÓÚÝÞÆÖ\- ]+\s*", ln)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _segments(text: str, heads: list[re.Match]) -> list[str]:
    return [text[m.start():(heads[i + 1].start() if i + 1 < len(heads) else len(text))]
            for i, m in enumerate(heads)]


def _ids(file_year: int, case_numbers: list[str]) -> list[str]:
    seen: Counter[str] = Counter()
    out = []
    for cn in case_numbers:
        seen[cn] += 1
        out.append(f"{file_year}:{cn}" + (f"#{seen[cn]}" if seen[cn] > 1 else ""))
    return out


def vat_keywords(head_block: str) -> tuple[list[str], str | None, str | None]:
    """(keywords, summary line, insurance) from the lines between 'Mál nr.' and 'Gögn.'."""
    ins = _INSURANCE_RX.search(head_block)
    insurance = ins.group(1).strip() if ins else None
    rest = [ln.strip() for ln in head_block.splitlines()[1:] if ln.strip()]
    # 'Vinnuveitandi: A', 'Heiti vátryggingartaka: X' — labelled header fields, not keywords
    rest = [ln for ln in rest if not _HEADER_LINE_RX.match(ln) and ":" not in ln]
    joined = " ".join(rest).strip()
    if not joined:
        return ([insurance] if insurance else []), None, insurance
    if joined.lower().startswith("ágreiningur"):        # 2017–2018: a one-line abstract
        return ([insurance] if insurance else []), joined, insurance
    kws = [k.strip(" .") for k in re.split(r"\.\s+|\.$", joined) if k.strip(" .")]
    if insurance:
        kws = [insurance] + [k for k in kws if k != insurance]
    return kws, None, insurance


def split_vatrygg(text: str, file_year: int) -> list[Ruling]:
    heads = list(_VAT_HEAD_RX.finditer(text))
    segs = _segments(text, heads)
    cns = [f"{int(m.group(1))}/{m.group(2)}" for m in heads]
    out = []
    for m, seg, cn, ext in zip(heads, segs, cns, _ids(file_year, cns)):
        g = _GOGN_RX.search(seg, 0, 3000)
        kws, summary, insurance = vat_keywords(seg[:g.start()] if g else "")
        n = _NIDURSTADA_RX.search(seg)
        if n:
            end = _REYKJAVIK_RX.search(seg, n.end())
            concl = seg[n.end():end.start() if end else n.end() + 1500]
            concl = " ".join(concl.split())
            summary = summary or (concl[:1500] or None)
        raw = {"insurance": insurance} if insurance else {}
        out.append(Ruling(cn, ext, _clean(seg),
                          _plausible(_reykjavik_date(seg[-2500:]), int(m.group(2))),
                          kws, summary, raw))
    return out


def split_fjarmal(text: str, file_year: int) -> list[Ruling]:
    heads = list(_FJA_HEAD_RX.finditer(text))
    segs = _segments(text, heads)
    found = []
    for m, seg in zip(heads, segs):
        nr = _FJA_NR_RX.search(seg[:2000])
        if not nr:
            log.warning("fjármál %d: no case number after %r", file_year, seg[:80])
            continue
        found.append((m, seg, f"{int(nr.group(2))}/{nr.group(3)}", bool(nr.group("reopen"))))
    out = []
    for (m, seg, cn, reopened), ext in zip(found, _ids(file_year, [f[2] for f in found])):
        try:
            meeting = date(int(m.group(1)), _MONTHS[m.group(3).lower()], int(m.group(2)))
        except (KeyError, ValueError):
            meeting = None
        case_year = int(cn.split("/")[1])
        doc_date = _plausible(meeting, case_year) or _plausible(_reykjavik_date(seg[-2500:]), case_year)
        summary = None
        u = None
        for u in _URSKURDARORD_RX.finditer(seg):
            pass                                  # the last one is the operative part
        if u:
            end = _REYKJAVIK_RX.search(seg, u.end())
            summary = " ".join(seg[u.end():end.start() if end else u.end() + 1500].split())[:1500] or None
        out.append(Ruling(cn, ext, _clean(seg), doc_date, [], summary,
                          {"reopened": True} if reopened else {}))
    return out


SPLITTERS = {"urnefnd_vatrygg": split_vatrygg, "urnefnd_fjarmal": split_fjarmal}


# ── HTTP ───────────────────────────────────────────────────────────────────────

class _Client:
    def __init__(self) -> None:
        self._c = httpx.Client(headers=_HEADERS, follow_redirects=True, timeout=180)
        self._last = 0.0

    def get(self, url: str, **kw: Any) -> httpx.Response:
        wait = self._last + _REQUEST_DELAY - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            r = self._c.get(url, **kw)
            r.raise_for_status()
            return r
        finally:
            self._last = time.monotonic()

    def close(self) -> None:
        self._c.close()


def summary_files(client: _Client, short_name: str) -> list[tuple[int, str]]:
    """(year, url) of every yearly summary, newest first."""
    pages = client.get(_PAGES_API, params={"slug": PAGE_SLUGS[short_name], "_fields": "content"}).json()
    html = pages[0]["content"]["rendered"]
    out = {}
    for href in _SUMMARY_LINK_RX.findall(html):
        url = href if href.startswith("http") else _BASE_URL + href
        m = _FILE_YEAR_RX.search(url)
        if m:
            out.setdefault(int(m.group(1)), url)
    return sorted(out.items(), reverse=True)


# ── DB ─────────────────────────────────────────────────────────────────────────

def _checkpoint_file(short_name: str) -> Path:
    return _CHECKPOINT_DIR / f"{short_name}.json"


def _load_checkpoint(short_name: str) -> dict[str, int]:
    f = _checkpoint_file(short_name)
    return json.loads(f.read_text()).get("files", {}) if f.exists() else {}


def _save_checkpoint(short_name: str, files: dict[str, int]) -> None:
    _CHECKPOINT_DIR.mkdir(exist_ok=True)
    _checkpoint_file(short_name).write_text(
        json.dumps({"files": files, "count": sum(files.values())}, ensure_ascii=False, indent=1))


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


def build_document(r: Ruling, source_id: uuid.UUID, config: SourceConfig,
                   pdf_url: str, file_year: int) -> Document:
    doc = Document(
        id=uuid.uuid4(), source_id=source_id, external_id=r.external_id, url=pdf_url,
        raw_api_data={"pdf_url": pdf_url, "file_year": file_year, **r.raw},
        case_number=r.case_number, document_date=r.document_date, court=config.abbreviation,
        verdict_type=config.verdict_type_default, instance_tier=config.instance_tier,
        plaintiffs=None, defendants=None, keywords=r.keywords or None, summary=r.summary,
        body_text=r.text or None, lower_body_text=None,
    )
    doc.validation_errors = validate(doc, config) or None
    return doc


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
    done = _load_checkpoint(short_name)
    files = summary_files(client, short_name)
    log.info("%s: %d yearly files", short_name, len(files))

    async with _db_conn.AsyncSessionLocal() as session:
        source_id = await _ensure_source(session, config)
        await session.commit()
        rows = (await session.execute(
            select(Document.external_id, Document.verdict_filename)
            .where(Document.source_id == source_id))).all()
    existing_vf = {e: vf for e, vf in rows}
    taken = {vf for vf in existing_vf.values() if vf}

    total = 0
    for file_year, url in files:
        name = url.rsplit("/", 1)[-1]
        if new_only and name in done:
            continue
        raw_path = Path(config.pdf_path("x")).parent / "samantekt" / name
        if raw_path.exists():
            pdf = raw_path.read_bytes()
        else:
            pdf = client.get(url).content
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            raw_path.write_bytes(pdf)
        text = parse_pdf(pdf, header_pt=50, footer_pt=40) or ""
        rulings = SPLITTERS[short_name](text, file_year)
        if limit is not None:
            rulings = rulings[:max(0, limit - total)]
        warn = 0
        for r in rulings:
            doc = build_document(r, source_id, config, url, file_year)
            vf = existing_vf.get(doc.external_id)
            if not vf:
                vf = unique_verdict_filename(verdict_filename(doc, config), taken)
                taken.add(vf)
            doc.verdict_filename = vf
            async with _db_conn.AsyncSessionLocal() as session:
                await _upsert(session, doc)
                await session.execute(
                    update(Document).where(Document.source_id == source_id,
                                           Document.external_id == doc.external_id)
                    .values(verdict_filename=vf))
                await session.commit()
            try:
                write_markdown(doc, config, vf=vf)
            except Exception as exc:
                log.warning("write_markdown failed %s: %s", doc.external_id, exc)
            errs = [e["field"] for e in (doc.validation_errors or []) if e["field"] != "keywords"]
            if errs:
                warn += 1
                log.warning("WARN %s %s: %s", config.abbreviation, doc.external_id, errs)
        total += len(rulings)
        log.info("%s %s: %d rulings (%d with warnings)", short_name, name, len(rulings), warn)
        if limit is None:
            done[name] = len(rulings)
            _save_checkpoint(short_name, done)
        if limit is not None and total >= limit:
            break
    log.info("%s done: %d rulings", short_name, total)


async def main(sources: list[str], limit: int | None, new_only: bool) -> None:
    await init_db()
    client = _Client()
    try:
        for s in sources:
            await import_source(client, s, limit=limit, new_only=new_only)
    finally:
        client.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    p = argparse.ArgumentParser()
    p.add_argument("--source", choices=list(PAGE_SLUGS), action="append", help="Repeatable; default: both")
    p.add_argument("--limit", type=int, default=None, help="Rulings per source (trial runs; no checkpoint)")
    p.add_argument("--new-only", action="store_true", help="Skip yearly files already imported")
    a = p.parse_args()
    asyncio.run(main(a.source or list(PAGE_SLUGS), a.limit, a.new_only))
