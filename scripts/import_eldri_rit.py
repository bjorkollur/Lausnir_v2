"""Import the older law books that scripts/read_eldri_rit.py has read (source eldri_logfraedirit, „Eldri rit.“).

Authors, title and year come from the file names, the text from the better of two readings of every page. The scans in
Lausnir_Data/Urlausnir/Eldri Lögfræðirit belong to the user and are only read: each is copied to
raw/eldri_logfraedirit/{external_id}.pdf. Rerunning updates the same documents.

    uv run --env-file .env python scripts/import_eldri_rit.py --dry-run
    uv run --env-file .env python scripts/import_eldri_rit.py --only "Einar Arnórsson" "Dómasafn"

Passages are built at the end.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import shutil
import sys
import unicodedata
import uuid
from datetime import date
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent))

from sqlalchemy import case, func, null as sa_null, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

import engine.database.connection as _db_conn
from engine.config.sources import get_config
from engine.database.connection import init_db
from engine.database.models import Document, Source
from engine.processors.eldri_rit import build_text, confidence, language, parse_name
from engine.processors.renderer import unique_verdict_filename, write_markdown
from engine.processors.validator import validate
from read_eldri_rit import books_dir, cache_dir

log = logging.getLogger(__name__)
CONFIG = get_config("eldri_logfraedirit")


def choose(names: list[str], only: list[str]) -> list[str]:
    starts = tuple(unicodedata.normalize("NFC", o) for o in only)
    return [n for n in names if not starts or unicodedata.normalize("NFC", n).startswith(starts)]


def build_document(read: dict, source_id: uuid.UUID) -> Document:
    work = parse_name(read["file"])
    text, offsets, used = build_text(read["pages"])
    doc = Document(
        id=uuid.uuid4(), source_id=source_id, external_id=work.external_id, url=None,
        raw_api_data={"origin": "Skannað rit af urlausnir.is", "file": read["file"], "version": work.version, "pages": [
            {"pdf": p["index"] + 1, "reading": u, "model": p["model"], "conf": round(confidence(p["ocr"]))}
            for p, u in zip(read["pages"], used)]},
        case_number=work.title, document_date=date(work.year, 1, 1) if work.year else None, court=CONFIG.abbreviation,
        verdict_type=CONFIG.verdict_type_default, plaintiffs=[{"name": a, "lawyer": None} for a in work.authors] or None,
        body_text=text or None, page_offsets=offsets if any(o["printed"] for o in offsets) else None, lang=language(text),
    )
    doc.validation_errors = validate(doc, CONFIG) or None
    return doc


def copy_scan(original: Path, target: Path) -> None:
    if target.exists() and target.stat().st_size == original.stat().st_size:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    shutil.copyfile(original, part)
    part.rename(target)


def _v(value: Any) -> Any:
    return sa_null() if value is None else value


_COLUMNS = ("id", "source_id", "external_id", "url", "raw_api_data", "case_number", "document_date", "court", "verdict_type",
            "plaintiffs", "body_text", "page_offsets", "lang", "validation_errors", "verdict_filename")


async def _upsert(session, doc: Document) -> None:
    stmt = pg_insert(Document).values(**{c: _v(getattr(doc, c)) for c in _COLUMNS})
    changed = {c: stmt.excluded[c] for c in _COLUMNS if c not in ("id", "source_id", "external_id")}
    # Passages carry page numbers and words of one language, and their staleness check only sees the text.
    stale = or_(Document.page_offsets.is_distinct_from(stmt.excluded.page_offsets), Document.lang.is_distinct_from(stmt.excluded.lang))
    changed["passage_hash"] = case((stale, None), else_=Document.passage_hash)
    changed["updated_at"] = func.now()
    await session.execute(stmt.on_conflict_do_update(constraint="uq_doc_source_external", set_=changed))


async def _source_id(session) -> uuid.UUID:
    found = (await session.execute(select(Source.id).where(Source.short_name == CONFIG.short_name))).scalar_one_or_none()
    if found is None:
        found = uuid.uuid4()
        session.add(Source(id=found, short_name=CONFIG.short_name, display_name=CONFIG.display_name))
        await session.commit()
    return found


async def run(only: list[str], *, dry_run: bool) -> int:
    books = {b["file"]: b for b in (json.loads(p.read_text(encoding="utf-8")) for p in sorted(cache_dir().glob("*.json")))}
    originals = {unicodedata.normalize("NFC", p.name): p for p in books_dir().glob("*.pdf")}
    chosen = choose(sorted(books), only)
    if dry_run:
        source_id, taken, named = uuid.uuid4(), set(), {}
    else:
        async with _db_conn.AsyncSessionLocal() as session:
            source_id = await _source_id(session)
            named = dict((await session.execute(select(Document.external_id, Document.verdict_filename).where(
                Document.source_id == source_id, Document.verdict_filename.isnot(None)))).all())
        taken = set(named.values())
    for name in chosen:
        doc = build_document(books[name], source_id)
        pages = doc.raw_api_data["pages"]
        log.info("%s [%s] %d pages, %d characters, %d from the text layer, %s%s", doc.external_id, doc.lang, len(pages), len(doc.body_text or ""),
                 sum(p["reading"] == "layer" for p in pages), "page numbers" if doc.page_offsets else "NO page numbers",
                 f", {doc.validation_errors}" if doc.validation_errors else "")
        if dry_run:
            continue
        doc.verdict_filename = named.get(doc.external_id) or unique_verdict_filename(doc.external_id, taken)
        taken.add(doc.verdict_filename)
        copy_scan(originals[name], CONFIG.pdf_path(doc.external_id))
        async with _db_conn.AsyncSessionLocal() as session:
            await _upsert(session, doc)
            await session.commit()
        write_markdown(doc, CONFIG, vf=doc.verdict_filename)
    log.info("%d books%s", len(chosen), " (dry run, nothing written)" if dry_run else " imported")
    return len(chosen)


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="+", default=[], help="books whose file name begins with one of these")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    await init_db()
    if await run(args.only, dry_run=args.dry_run) and not args.dry_run:
        from scripts.backfill_passages import backfill
        await backfill(source=CONFIG.short_name, limit=None, all_docs=False, workers=4)


if __name__ == "__main__":
    asyncio.run(main())
