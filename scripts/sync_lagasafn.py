"""Incremental sync of Lagasafn Alþingis.

Checks Last-Modified header of ZIP. If unchanged → exits immediately.
If changed → downloads ZIP, MD5-hashes each HTML file, compares with
stored raw_api_data["md5"]. Re-imports only changed files.

The laws in force are those in Alþingi's number index (lagas.nr.html); the chapter
indexes only decide the chapter. A new law not yet in any chapter goes to lagasafn_00
and is moved to its chapter source by a later sync.

Laws that have dropped out of the number index (repealed) are reported; --prune deletes them
after writing a JSONL snapshot of the rows and their passages to
{DATA_DIR}/snapshots/lagasafn_prune_<date>/.

Usage:
    uv run python scripts/sync_lagasafn.py
    uv run python scripts/sync_lagasafn.py --force   # ignore Last-Modified check
    uv run python scripts/sync_lagasafn.py --zip-file /tmp/lagasafn.zip --force
    uv run python scripts/sync_lagasafn.py --force --prune   # also delete repealed laws
    uv run python scripts/sync_lagasafn.py --force --dry-run # report only, write nothing
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import logging
import sys
import zipfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import httpx
from sqlalchemy import select, text

import engine.database.connection as _db
from engine.config.sources import RAW_DIR, SOURCE_REGISTRY
from engine.database.connection import init_db
from engine.database.models import Document, Source
from engine.processors.lagasafn_parser import UNCHAPTERED, build_law_map, parse_law_html

ZIP_URL = "https://www.althingi.is/lagasafn/zip/nuna/allt.zip"
LAST_MODIFIED_FILE = Path("/tmp/lagasafn_last_modified.txt")
SNAPSHOT_DIR = Path(RAW_DIR).parent / "snapshots"
# A truncated or broken ZIP must not wipe the lagasafn: refuse to prune more than this
# share of the stored laws in one run (a normal session repeals a handful).
PRUNE_MAX_FRACTION = 0.05

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
log = logging.getLogger(__name__)


async def get_stored_md5s(session) -> dict[str, tuple[str, str, str | None]]:
    """Returns {external_id: (md5, source_id, case_number)} for all lagasafn documents."""
    rows = (await session.execute(
        select(Document.external_id, Document.raw_api_data, Document.source_id, Document.case_number)
        .join(Source, Source.id == Document.source_id)
        .where(Source.short_name.like("lagasafn_%"))
    )).all()
    return {
        ext_id: (raw.get("md5", ""), str(src_id), case_number)
        for ext_id, raw, src_id, case_number in rows
        if raw
    }


_LAGASAFN_DOCS = """
    SELECT d.id FROM documents d JOIN sources s ON s.id = d.source_id
    WHERE s.short_name LIKE 'lagasafn_%' AND d.external_id = ANY(:ext_ids)
"""


async def prune_removed(session, ext_ids: list[str]) -> int:
    """Snapshot, then delete lagasafn documents no longer in the ZIP. Passages,
    document_links and outgoing citations cascade; incoming citations are set NULL."""
    out_dir = SNAPSHOT_DIR / f"lagasafn_prune_{date.today().isoformat()}"
    out_dir.mkdir(parents=True, exist_ok=True)
    params = {"ext_ids": ext_ids}
    for name, sql in (
        ("documents", f"SELECT row_to_json(d)::text FROM documents d WHERE d.id IN ({_LAGASAFN_DOCS})"),
        ("passages", f"SELECT row_to_json(p)::text FROM passages p WHERE p.document_id IN ({_LAGASAFN_DOCS})"),
    ):
        rows = (await session.execute(text(sql), params)).scalars().all()
        with open(out_dir / f"{name}.jsonl", "a", encoding="utf-8") as f:
            f.writelines(r + "\n" for r in rows)
    result = await session.execute(text(f"DELETE FROM documents WHERE id IN ({_LAGASAFN_DOCS})"), params)
    log.info(f"Snapshot written to {out_dir}")
    return result.rowcount


async def ensure_sources(session) -> dict[str, str]:
    """Returns {short_name: source_id} for every lagasafn source in SOURCE_REGISTRY,
    creating missing rows (lagasafn_00 on first use)."""
    rows = dict((await session.execute(
        select(Source.short_name, Source.id).where(Source.short_name.like("lagasafn_%"))
    )).all())
    for short_name, cfg in SOURCE_REGISTRY.items():
        if short_name.startswith("lagasafn_") and short_name not in rows:
            src = Source(short_name=short_name, display_name=cfg.display_name, base_url=ZIP_URL)
            session.add(src)
            await session.flush()
            rows[short_name] = src.id
            log.info(f"Created source: {short_name}")
    await session.commit()
    return {sn: str(sid) for sn, sid in rows.items()}


async def move_law(session, ext_id: str, from_source_id: str, to_source_id: str) -> None:
    """Re-file an unchanged law under another chapter source (e.g. lagasafn_00 → its
    chapter once Alþingi assigns one). Passages and citations follow the document id."""
    await session.execute(
        text("UPDATE documents SET source_id = :to WHERE source_id = :from AND external_id = :ext"),
        {"to": to_source_id, "from": from_source_id, "ext": ext_id},
    )


async def fix_case_number(session, source_id: str, parsed: dict) -> None:
    """Metadata-only update for a law whose HTML is unchanged but whose case_number
    the parser now reads differently (e.g. older headers without "nr.")."""
    existing = (await session.execute(
        select(Document).where(
            Document.source_id == source_id,
            Document.external_id == parsed["external_id"],
        )
    )).scalar_one()
    existing.case_number = parsed["case_number"]
    if existing.document_date is None:
        existing.document_date = parsed["document_date"]
    # case_number is part of the lemmatized index text
    existing.fts_is = None


async def sync_law(
    session, parsed: dict, source_id: str, zip_last_modified: str,
    stored_source_id: str | None = None,
) -> None:
    """Insert or update one law under source_id. stored_source_id is where the law is
    filed now, if it exists; a different source_id moves it to that chapter."""
    existing = (await session.execute(
        select(Document).where(
            Document.source_id == (stored_source_id or source_id),
            Document.external_id == parsed["external_id"],
        )
    )).scalar_one_or_none()

    raw = {
        "md5": parsed["md5"],
        "zip_last_modified": zip_last_modified,
        "law_name": parsed["law_name"],
    }

    if existing is None:
        # New law (added since last sync)
        doc = Document(
            source_id=source_id,
            external_id=parsed["external_id"],
            url=f"https://www.althingi.is/lagasafn/html/nuna/{parsed['external_id']}.html",
            raw_api_data=raw,
            case_number=parsed["case_number"],
            document_date=parsed["document_date"],
            court=parsed["court"],
            verdict_type=parsed["verdict_type"],
            body_text=parsed["body_text"],
            provisions=parsed["provisions"],
            summary=parsed["law_name"],
        )
        session.add(doc)
    else:
        existing.source_id = source_id
        existing.raw_api_data = raw
        existing.case_number = parsed["case_number"]
        existing.document_date = parsed["document_date"]
        existing.verdict_type = parsed["verdict_type"]
        existing.body_text = parsed["body_text"]
        existing.provisions = parsed["provisions"]
        existing.summary = parsed["law_name"]
        # Null out fts_is so backfill re-indexes it
        existing.fts_is = None


async def main(
    force: bool = False, zip_file: str | None = None, prune: bool = False, dry_run: bool = False,
) -> None:
    await init_db()

    # 1. Check Last-Modified header (skip if using local file)
    zip_last_modified = ""
    if not zip_file:
        headers = {"User-Agent": "Mozilla/5.0 (compatible; Lausnir/2.0; +https://lausnir.is)"}
        async with httpx.AsyncClient(timeout=30, headers=headers) as client:
            resp = await client.head(ZIP_URL)
            zip_last_modified = resp.headers.get("last-modified", "")

        stored_lm = LAST_MODIFIED_FILE.read_text().strip() if LAST_MODIFIED_FILE.exists() else ""

        if not force and zip_last_modified and zip_last_modified == stored_lm:
            log.info(f"ZIP unchanged (Last-Modified: {zip_last_modified}). Nothing to do.")
            return

        log.info(f"ZIP updated: {stored_lm!r} → {zip_last_modified!r}. Downloading …")

        # 2. Download ZIP
        async with httpx.AsyncClient(timeout=120, headers=headers, follow_redirects=True) as client:
            resp = await client.get(ZIP_URL)
            resp.raise_for_status()
            zip_bytes = resp.content
    else:
        log.info(f"Using local ZIP file: {zip_file}")
        zip_bytes = Path(zip_file).read_bytes()

    # 3. Laws in force → chapter (0 = not yet in a chapter)
    law_map = build_law_map(zip_bytes)
    unchaptered = [f for f, k in law_map.items() if k == UNCHAPTERED]
    if unchaptered:
        log.info(f"{len(unchaptered)} laws in force not yet in a chapter → lagasafn_00: {', '.join(unchaptered)}")

    # 4. Load stored MD5s and the source rows
    async with _db.AsyncSessionLocal() as session:
        stored = await get_stored_md5s(session)
        if dry_run:
            source_map = {sn: str(sid) for sn, sid in (await session.execute(
                select(Source.short_name, Source.id).where(Source.short_name.like("lagasafn_%"))
            )).all()}
        else:
            source_map = await ensure_sources(session)
    source_name = {sid: sn for sn, sid in source_map.items()}

    # 5. Compute MD5 for every HTML file and find changes. Unchanged files are still
    # parsed so that parser fixes to case_number reach rows imported earlier, and
    # checked for a chapter change.
    changed: list[str] = []
    renumbered: list[tuple[str, dict]] = []
    moved: list[tuple[str, str, str]] = []   # (external_id, from source_id, to short_name)
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        law_names = [n for n in zf.namelist() if n in law_map]
        for fname in law_names:
            raw_bytes = zf.read(fname)
            md5 = hashlib.md5(raw_bytes).hexdigest()
            ext_id = fname.removesuffix('.html')
            stored_md5, stored_source_id, stored_case_number = stored.get(ext_id, ("", "", None))
            if md5 != stored_md5:
                changed.append(fname)
                continue
            target = f"lagasafn_{law_map[fname]:02d}"
            if source_name.get(stored_source_id) != target:
                moved.append((ext_id, stored_source_id, target))
            parsed = parse_law_html(raw_bytes, fname)
            if parsed["case_number"] != stored_case_number:
                renumbered.append((fname, parsed))

    new = [f for f in changed if f.removesuffix('.html') not in stored]
    log.info(
        f"Changed laws: {len(changed)} / {len(law_names)} ({len(new)} new); "
        f"case_number fixes: {len(renumbered)}; chapter moves: {len(moved)}"
    )
    for ext_id, from_sid, to_sn in moved:
        log.info(f"  move {ext_id}: {source_name.get(from_sid)} → {to_sn}")

    # Laws stored in the DB but no longer in force (absent from the number index).
    removed = sorted(set(stored) - {n.removesuffix('.html') for n in law_names})
    if removed:
        log.info(f"{len(removed)} laws no longer in force: {', '.join(removed[:20])}")
        if not prune:
            log.warning("Repealed laws are still in the DB; rerun with --prune to delete them.")
        elif len(removed) > PRUNE_MAX_FRACTION * len(stored):
            log.error(
                f"Refusing to prune {len(removed)} of {len(stored)} laws "
                f"(> {PRUNE_MAX_FRACTION:.0%}); is the ZIP complete?"
            )
        elif dry_run:
            log.info(f"Would prune {len(removed)} laws.")
        else:
            async with _db.AsyncSessionLocal() as session:
                deleted = await prune_removed(session, removed)
                await session.commit()
            log.info(f"Pruned {deleted} repealed laws.")
    if dry_run:
        log.info("Dry run: nothing written.")
        return

    if renumbered:
        async with _db.AsyncSessionLocal() as session:
            for fname, parsed in renumbered:
                source_id = stored[parsed["external_id"]][1]
                await fix_case_number(session, source_id, parsed)
            await session.commit()
        log.info(f"Fixed case_number on {len(renumbered)} laws.")
    if moved:
        async with _db.AsyncSessionLocal() as session:
            for ext_id, from_sid, to_sn in moved:
                await move_law(session, ext_id, from_sid, source_map[to_sn])
            await session.commit()
        log.info(f"Moved {len(moved)} laws to another chapter.")

    if not changed:
        if zip_last_modified:
            LAST_MODIFIED_FILE.write_text(zip_last_modified)
        log.info("No content changes. Done.")
        if renumbered or moved:
            log.info("Run 'uv run python scripts/backfill_fts_is.py' to update FTS index.")
        return

    # 6. Re-process changed files
    updated = 0
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        async with _db.AsyncSessionLocal() as session:
            for i, fname in enumerate(changed, 1):
                short_name = f"lagasafn_{law_map[fname]:02d}"
                source_id = source_map[short_name]
                stored_source_id = stored.get(fname.removesuffix('.html'), ("", None))[1]
                try:
                    raw_bytes = zf.read(fname)
                    parsed = parse_law_html(raw_bytes, fname)
                    await sync_law(session, parsed, source_id, zip_last_modified, stored_source_id)
                    updated += 1
                except Exception as e:
                    log.error(f"Error syncing {fname}: {e}")

                if i % 50 == 0:
                    await session.commit()

            await session.commit()

    if zip_last_modified:
        LAST_MODIFIED_FILE.write_text(zip_last_modified)
    log.info(f"Sync complete. {updated} laws updated.")
    log.info(
        "Run 'uv run python scripts/backfill_passages.py' (new/changed laws) and "
        "'uv run python scripts/backfill_fts_is.py' to update the search indexes."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="Ignore Last-Modified check")
    parser.add_argument("--zip-file", default=None, help="Use local ZIP file instead of downloading")
    parser.add_argument("--prune", action="store_true", help="Delete laws no longer in the ZIP (repealed), after a JSONL snapshot")
    parser.add_argument("--dry-run", action="store_true", help="Report what would change; write nothing")
    args = parser.parse_args()
    asyncio.run(main(force=args.force, zip_file=args.zip_file, prune=args.prune, dry_run=args.dry_run))
