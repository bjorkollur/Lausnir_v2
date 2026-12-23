"""Import EFTA Court rulings (``efta_domstollinn``) from the court's JSON API.

api.eftacourt.int serves the whole case register (``/api/cases``) and every
published file (``/api/downloads``); a case lists its file ids. For each decided
case this script picks one ruling: the Judgment in Icelandic when the court
published one, otherwise in English; failing a judgment, an Order of the Court
or of the President. Advisory opinions become ``Ráðgefandi álit``.

Scope: every decided case. ``--iceland-only`` limits it to cases concerning
Iceland: Iceland as the referring state (``source``) or named among the parties. Joined cases whose ruling sits with the lead case have no file of
their own and are skipped (logged).

Usage (cwd must be the main checkout — checkpoints are cwd-relative):
    uv run python scripts/import_efta.py               # every decided case
    uv run python scripts/import_efta.py --limit 5
    uv run python scripts/import_efta.py --iceland-only
"""
from __future__ import annotations

import argparse
import asyncio
import html as _html
import json
import logging
import re
import time
import uuid
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote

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

SHORT_NAME = "efta_domstollinn"
_API = "https://api.eftacourt.int/api"
_SITE = "https://eftacourt.int"
_REQUEST_DELAY = 1.5
_CHECKPOINT_FILE = Path("checkpoints") / f"{SHORT_NAME}.json"
_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; Lausnir/2.0; +https://lausnir.is)"}

_DOC_PREFERENCE = ("Judgment", "Order of the Court", "Order of the President", "Decision")
_LANG_PREFERENCE = ("Icelandic", "English")
_LANG_CODE = {"Icelandic": "is", "English": "en", "Norwegian": "no", "German": "de"}
_PARTY_SPLIT_RX = re.compile(r"\s+v\.?\s+")


# ── Selection (pure) ───────────────────────────────────────────────────────────

def concerns_iceland(case: dict) -> bool:
    return case.get("source") == "Iceland" or "iceland" in (case.get("parties") or "").lower()


def pick_document(case: dict, downloads: dict[str, dict]) -> dict | None:
    docs = [downloads[i] for i in case.get("documents") or [] if i in downloads]
    for doc_type in _DOC_PREFERENCE:
        for lang in _LANG_PREFERENCE:
            for d in docs:
                if d.get("docType") == doc_type and d.get("language") == lang and d.get("file"):
                    return d
    return None


def verdict_type(case: dict, doc: dict) -> str:
    if doc["docType"].startswith("Order") or doc["docType"] == "Decision":
        return "Úrskurður"
    return "Ráðgefandi álit" if case.get("type") == "Advisory Opinion" else "Dómur"


def parties(case: dict) -> tuple[list[dict] | None, list[dict] | None]:
    text = (case.get("parties") or "").strip()
    parts = _PARTY_SPLIT_RX.split(text, maxsplit=1)
    if len(parts) != 2:
        return ([{"name": text}] if text else None), None
    return [{"name": parts[0].strip()}], [{"name": parts[1].strip()}]


def keywords(case: dict) -> list[str] | None:
    kws = [k.strip(" .") for k in re.split(r"\s+[–-]\s+", case.get("keywords") or "") if k.strip(" .")]
    subjects = [s for s in case.get("subjectMatter") or [] if s not in kws]
    return (subjects + kws) or None


def file_url(doc: dict) -> str:
    """Public URL of a file. The API's backend host (efta_back.on-forge.com) has a
    certificate that does not match its name; the site serves the same file at
    eftacourt.int/files/{name}/{label}.pdf, the form its own case pages link to."""
    url = doc["file"]
    if "on-forge.com" in url:
        name = url.rsplit("/", 1)[-1]
        label = re.sub(r"[^\w() -]+", "-", doc.get("title") or "document").strip()
        return f"{_SITE}/files/{name}/{quote(label)}.pdf"
    return url


def case_number(ref: str) -> str:
    """'Joined Cases E-8/15 and E-9/15' → 'E-8/15 og E-9/15'."""
    ref = re.sub(r"^\s*Joined\s+Cases\s+", "", ref or "", flags=re.I)
    return re.sub(r",?\s+and\s+", " og ", ref).strip()


def _iso(s: str | None) -> date | None:
    try:
        return date.fromisoformat(s[:10]) if s else None
    except ValueError:
        return None


def build_document(case: dict, doc: dict, text: str | None, source_id: uuid.UUID,
                   config: SourceConfig, available: list[dict]) -> Document:
    plaintiffs, defendants = parties(case)
    summary = BeautifulSoup(case.get("description") or "", "html.parser").get_text(" ", strip=True)
    raw = {
        "case": {k: v for k, v in case.items() if k not in ("diary", "documentsContent")},
        "document": {**doc, "public_url": file_url(doc)},
        "documents_available": [{k: d.get(k) for k in ("id", "title", "docType", "language", "file")}
                                for d in available],
    }
    out = Document(
        id=uuid.uuid4(), source_id=source_id, external_id=case["id"],
        url=f"{_SITE}/cases/{case['id']}", raw_api_data=raw,
        case_number=case_number(case["ref"]),
        document_date=_iso(case.get("judgmentDate")) or _iso(doc.get("date")),
        court=config.abbreviation, verdict_type=verdict_type(case, doc),
        instance_tier=config.instance_tier, plaintiffs=plaintiffs, defendants=defendants,
        keywords=keywords(case), summary=_html.unescape(summary) or None,
        body_text=text or None, lower_body_text=None,
    )
    out.lang = _LANG_CODE.get(doc.get("language"), "en")
    out.validation_errors = validate(out, config) or None
    return out


# ── HTTP / DB ──────────────────────────────────────────────────────────────────

class _Client:
    def __init__(self) -> None:
        self._c = httpx.Client(headers=_HEADERS, follow_redirects=True, timeout=120)
        self._last = 0.0

    def get(self, url: str) -> httpx.Response:
        wait = self._last + _REQUEST_DELAY - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            r = self._c.get(url)
            r.raise_for_status()
            return r
        finally:
            self._last = time.monotonic()


def _load_checkpoint() -> dict[str, str]:
    return json.loads(_CHECKPOINT_FILE.read_text()).get("imported", {}) if _CHECKPOINT_FILE.exists() else {}


def _save_checkpoint(done: dict[str, str]) -> None:
    _CHECKPOINT_FILE.parent.mkdir(exist_ok=True)
    _CHECKPOINT_FILE.write_text(json.dumps({"imported": done, "count": len(done)}, indent=1))


async def _ensure_source(session: AsyncSession, config: SourceConfig) -> uuid.UUID:
    src = (await session.execute(
        select(Source).where(Source.short_name == config.short_name))).scalar_one_or_none()
    if src is not None:
        return src.id
    src_id = uuid.uuid4()
    session.add(Source(id=src_id, short_name=config.short_name,
                       display_name=config.display_name, base_url=_SITE))
    await session.flush()
    return src_id


def _v(val: Any) -> Any:
    return sa_null() if val is None else val


async def _upsert(session: AsyncSession, doc: Document) -> None:
    cols = ("url", "raw_api_data", "case_number", "document_date", "court", "verdict_type",
            "instance_tier", "plaintiffs", "defendants", "keywords", "summary", "body_text",
            "lower_body_text", "validation_errors", "lang")
    values = {"id": doc.id, "source_id": doc.source_id, "external_id": doc.external_id,
              **{c: _v(getattr(doc, c)) for c in cols}}
    update_cols = {c: values[c] for c in cols}
    update_cols["updated_at"] = func.now()
    await session.execute(
        pg_insert(Document).values(**values)
        .on_conflict_do_update(constraint="uq_doc_source_external", set_=update_cols))


# ── Main ───────────────────────────────────────────────────────────────────────

async def main(limit: int | None, all_cases: bool, new_only: bool) -> None:
    config = get_config(SHORT_NAME)
    client = _Client()
    cases = client.get(f"{_API}/cases").json()
    downloads = {d["id"]: d for d in client.get(f"{_API}/downloads").json()}
    done = _load_checkpoint()

    todo = []
    for c in cases:
        if c.get("status") != "Decided" or not (all_cases or concerns_iceland(c)):
            continue
        doc = pick_document(c, downloads)
        if doc is None:
            log.info("skip %s: no ruling file (joined into %s)", c["ref"], c.get("joinedFrom") or "—")
            continue
        # A later Icelandic translation replaces an English text, so the key is
        # the chosen file, not just the case.
        if done.get(c["id"]) == doc["id"]:
            continue
        if new_only and c["id"] in done and doc["language"] != "Icelandic":
            continue
        todo.append((c, doc))
    if limit is not None:
        todo = todo[:limit]
    log.info("%d cases, %d to import", len(cases), len(todo))
    if not todo:
        return

    await init_db()
    async with _db_conn.AsyncSessionLocal() as session:
        source_id = await _ensure_source(session, config)
        await session.commit()
        rows = (await session.execute(select(Document.external_id, Document.verdict_filename)
                                      .where(Document.source_id == source_id))).all()
    existing_vf = {e: vf for e, vf in rows}
    taken = {vf for vf in existing_vf.values() if vf}

    ok = warn = fail = 0
    for i, (case, doc) in enumerate(todo, 1):
        try:
            pdf = client.get(file_url(doc)).content
            text = parse_pdf(pdf) or None
            ocr = text is None
            if ocr:                                    # a few old orders are scans
                text = docling_ocr_pdf(pdf, lang="isl" if doc["language"] == "Icelandic" else "eng")
                text = re.sub(r"[ \t]*<!--\s*image\s*-->[ \t]*\n?", "", text or "").strip() or None
            available = [downloads[x] for x in case.get("documents") or [] if x in downloads]
            d = build_document(case, doc, text, source_id, config, available)
            if ocr and text:
                d.raw_api_data["ocr"] = "docling-tesseract"
            vf = existing_vf.get(d.external_id) or unique_verdict_filename(verdict_filename(d, config), taken)
            taken.add(vf)
            d.verdict_filename = vf
            path = config.pdf_path(vf)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(pdf)
            async with _db_conn.AsyncSessionLocal() as session:
                await _upsert(session, d)
                await session.execute(update(Document).where(
                    Document.source_id == source_id, Document.external_id == d.external_id)
                    .values(verdict_filename=vf))
                await session.commit()
            try:
                write_markdown(d, config, vf=vf)
            except Exception as exc:
                log.warning("write_markdown failed %s: %s", case["ref"], exc)
            done[case["id"]] = doc["id"]
            _save_checkpoint(done)
            errs = [e["field"] for e in (d.validation_errors or []) if e["field"] != "keywords"]
            if errs:
                warn += 1
                log.warning("[%d/%d] WARN %s (%s): %s", i, len(todo), case["ref"], d.lang, errs)
            else:
                ok += 1
                log.info("[%d/%d] OK   %s %s %s %s", i, len(todo), case["ref"], d.verdict_type,
                         d.document_date, d.lang)
        except Exception as exc:
            fail += 1
            log.error("[%d/%d] FAIL %s: %s", i, len(todo), case["ref"], exc, exc_info=True)
    log.info("done: %d ok, %d with warnings, %d failed", ok, warn, fail)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    p = argparse.ArgumentParser()
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--iceland-only", action="store_true", help="Only cases concerning Iceland")
    p.add_argument("--new-only", action="store_true",
                   help="Skip known cases unless an Icelandic text has appeared")
    a = p.parse_args()
    asyncio.run(main(a.limit, not a.iceland_only, a.new_only))
