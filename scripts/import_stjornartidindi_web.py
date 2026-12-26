"""Import the acts of Stjórnartíðindi, section A, from 2001 on, from what scripts/fetch_stjornartidindi.py has fetched.

The text is the website's; where it has none (2001–2005) the act is read out of its PDF. An act goes under the same
number and in the same form as those from the scanned volumes (scripts/import_stjornartidindi.py). One whose PDF turns
out to be that of another act is not imported but listed in the log. Only new and changed acts are written.

    uv run --env-file .env python scripts/import_stjornartidindi_web.py --dry-run
    uv run --env-file .env python scripts/import_stjornartidindi_web.py [--years 2025-2026]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sys
import uuid
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent))

from sqlalchemy import select

import engine.database.connection as _db_conn
from engine.config.sources import get_config
from engine.database.connection import init_db
from engine.database.models import Document
from engine.processors import stjornartidindi as st, stjornartidindi_web as web
from engine.processors.renderer import unique_verdict_filename, verdict_filename, write_markdown
from engine.processors.validator import validate
from fetch_stjornartidindi import external_id, folder
from import_stjornartidindi import SOURCE, _upsert, ensure_source, years_of

log = logging.getLogger(__name__)


def read_act(path: Path) -> tuple[dict, st.Reading | None, str]:
    """The advert as fetched, the act, and where its text comes from."""
    advert = json.loads(path.read_text(encoding="utf-8"))["advert"]
    pdf = path.with_suffix(".pdf")
    if web.has_text(advert):
        return advert, web.read(advert, pdf), "vefur"
    return advert, web.read_pdf(advert, pdf) if pdf.exists() else None, "PDF"


def why_not(advert: dict, reading: st.Reading | None) -> str | None:
    if st.left_out(advert["title"]):
        return "left out"
    if reading is None:
        return "no text, or the PDF of another act"
    if reading.date is None:
        return "no date"
    return None if len(reading.body) >= 40 else "no text"


def build_document(advert: dict, reading: st.Reading, text_from: str, *, source_id: uuid.UUID) -> Document:
    config = get_config(SOURCE)
    number = advert["publicationNumber"]
    doc = Document(
        id=uuid.uuid4(), source_id=source_id, external_id=external_id(advert), url=(advert.get("document") or {}).get("pdfUrl"),
        raw_api_data={"origin": "api.stjornartidindi.is", "advert": advert, "text_from": text_from, "preamble": reading.preamble, "problems": reading.problems},
        case_number=f"{number['number']}/{number['year']}", document_date=reading.date, court=config.abbreviation, verdict_type=reading.kind,
        instance_tier=config.instance_tier, summary=reading.title, body_text=reading.body, provisions=reading.provisions or None, text_status="original",
    )
    doc.validation_errors = [*validate(doc, config), *({"field": "text", "message": p} for p in reading.problems)] or None
    return doc


def _same(old, doc: Document) -> bool:
    return all(getattr(old, c) == getattr(doc, c) for c in ("raw_api_data", "document_date", "verdict_type", "summary", "body_text", "provisions", "url"))


async def run(years: str, *, dry_run: bool, workers: int) -> int:
    """Returns how many acts were written."""
    config = get_config(SOURCE)
    paths = [p for p in sorted(folder().glob("a-*.json")) if int(p.name[2:6]) in years_of(years)]
    kinds, out, flags, written = Counter(), Counter(), Counter(), 0
    source_id, stored = uuid.uuid4(), {}
    if not dry_run:
        await init_db()
        async with _db_conn.AsyncSessionLocal() as session:
            source_id = await ensure_source(session)
            columns = (Document.external_id, Document.raw_api_data, Document.document_date, Document.verdict_type, Document.summary, Document.body_text,
                       Document.provisions, Document.url, Document.verdict_filename)
            stored = {row.external_id: row for row in await session.execute(select(*columns).where(Document.source_id == source_id))}
    taken = {row.verdict_filename for row in stored.values() if row.verdict_filename}
    docs = []
    with ProcessPoolExecutor(workers) as pool:
        for advert, reading, text_from in pool.map(read_act, paths, chunksize=8):
            if why := why_not(advert, reading):
                out[why] += 1
                if why != "left out":
                    log.info("   skipped %s %s: %s", advert["publicationNumber"]["full"], advert["title"][:80], why)
                continue
            doc = build_document(advert, reading, text_from, source_id=source_id)
            kinds[doc.verdict_type] += 1
            flags.update(re.sub(r"[0-9]+", "N", f"{e['field']}: {e['message'][:60]}") for e in doc.validation_errors or [])
            docs.append(doc)
    if not dry_run:
        async with _db_conn.AsyncSessionLocal() as session:
            for doc in docs:
                old = stored.get(doc.external_id)
                if old and _same(old, doc):
                    continue
                doc.verdict_filename = (old and old.verdict_filename) or unique_verdict_filename(verdict_filename(doc, config), taken)
                taken.add(doc.verdict_filename)
                await _upsert(session, doc)
                write_markdown(doc, config, vf=doc.verdict_filename)
                written += 1
            await session.commit()
    log.info("%d acts%s: %s; %s", len(docs), " (dry run, nothing written)" if dry_run else f", {written} new or changed", dict(kinds.most_common()), dict(out))
    for flag, n in flags.most_common(12):
        log.info("   %5d  %s", n, flag)
    return written


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--years", default="2001-2100", help="2025, 2001-2010 or a list of such")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    asyncio.run(run(args.years, dry_run=args.dry_run, workers=args.workers))


if __name__ == "__main__":
    main()
