"""Incremental sync of Lagasafn Alþingis.

Checks Last-Modified header of ZIP. If unchanged → exits immediately.
If changed → downloads ZIP, MD5-hashes each HTML file, compares with
stored raw_api_data["md5"]. Re-imports only changed files.

The laws in force are those in Alþingi's number index (lagas.nr.html); the chapter
indexes only decide the chapter. A new law not yet in any chapter goes to lagasafn_00
and is moved to its chapter source by a later sync.

Laws that drop out of the number index have been repealed. They are kept, with
documents.in_force = false (alembic 0006), because older rulings cite them; a law that
comes back into the index gets in_force = true again. Alþingi updates the index only with a
new edition, a few times a year; REPEALED_AHEAD names the laws an act has repealed meanwhile.

Part of update_all.py, which refreshes fts_is, passages and citations afterwards. Exits 1 if a
law could not be read or too many laws seem repealed; the same edition is then tried again.

Usage:
    uv run python scripts/sync_lagasafn.py
    uv run python scripts/sync_lagasafn.py --force   # ignore Last-Modified check
    uv run python scripts/sync_lagasafn.py --zip-file /tmp/lagasafn.zip --force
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
from engine.config.sources import SOURCE_REGISTRY
from engine.database.connection import init_db
from engine.database.models import Document, Source
from engine.processors.lagasafn_parser import UNCHAPTERED, build_law_map, misfiled, parse_law_html

ZIP_URL = "https://www.althingi.is/lagasafn/zip/nuna/allt.zip"
LAST_MODIFIED_FILE = Path("/tmp/lagasafn_last_modified.txt")
# A truncated or broken ZIP must not mark the whole lagasafn repealed: refuse to mark
# more than this share of the laws in force in one run (a session repeals a handful).
REPEAL_MAX_FRACTION = 0.05
# Laws the number index still lists although a published act has repealed them: {external_id: the act}.
# An entry has no effect once Alþingi has dropped the law from the index, and can then be removed.
REPEALED_AHEAD: dict[str, str] = {
    "1999132": "112/2026",                              # vitamál
    "2014050": "9/2026",                                # framkvæmdarvald ríkisins í héraði
    "1992036": "85/2026", "2018030": "85/2026",         # Fiskistofa, Matvælastofnun
    "2003003": "54/2026", "2021026": "54/2026",         # vísindarannsóknir, Tækniþróunarsjóður
    "1998155": "121/2026",                              # Söfnunarsjóður lífeyrisréttinda
}

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
log = logging.getLogger(__name__)


async def get_stored_md5s(session) -> dict[str, tuple[str, str, str | None, bool | None, date | None]]:
    """Returns {external_id: (md5, source_id, case_number, in_force, document_date)} for all lagasafn documents."""
    rows = (await session.execute(
        select(Document.external_id, Document.raw_api_data, Document.source_id, Document.case_number,
               Document.in_force, Document.document_date)
        .join(Source, Source.id == Document.source_id)
        .where(Source.short_name.like("lagasafn_%"))
    )).all()
    return {
        ext_id: (raw.get("md5", ""), str(src_id), case_number, in_force, day)
        for ext_id, raw, src_id, case_number, in_force, day in rows
        if raw
    }


def in_force_changes(
    stored: dict[str, bool | None], in_index: set[str], ahead: dict[str, str],
) -> tuple[list[str], list[str]]:
    """(laws to mark repealed, laws to mark back in force), from {external_id: in_force} and the number index."""
    in_force = in_index - ahead.keys()
    return (sorted(e for e, v in stored.items() if v is not False and e not in in_force),
            sorted(e for e, v in stored.items() if v is False and e in in_force))


_LAGASAFN_DOCS = """
    SELECT d.id FROM documents d JOIN sources s ON s.id = d.source_id
    WHERE s.short_name LIKE 'lagasafn_%' AND d.external_id = ANY(:ext_ids)
"""


async def set_in_force(session, ext_ids: list[str], value: bool) -> int:
    """Mark lagasafn laws repealed (False) or back in force (True). Text is kept."""
    result = await session.execute(text(f"UPDATE documents SET in_force = :v WHERE id IN ({_LAGASAFN_DOCS})"),
                                   {"v": value, "ext_ids": ext_ids})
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


async def refile(session, source_id: str, parsed: dict) -> None:
    """Metadata-only update for a law whose HTML is unchanged but whose case_number or
    date the parser now reads differently (e.g. older headers without "nr.")."""
    existing = (await session.execute(
        select(Document).where(
            Document.source_id == source_id,
            Document.external_id == parsed["external_id"],
        )
    )).scalar_one()
    existing.document_date = parsed["document_date"]
    if existing.case_number != parsed["case_number"]:
        existing.case_number = parsed["case_number"]
        existing.fts_is = None      # case_number is part of the lemmatized index text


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
    in_force = parsed["external_id"] not in REPEALED_AHEAD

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
            in_force=in_force,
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
        existing.in_force = in_force
        # Null out fts_is so backfill re-indexes it
        existing.fts_is = None


async def main(
    force: bool = False, zip_file: str | None = None, dry_run: bool = False,
) -> int:
    """Returns the exit code."""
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
            return 0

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
    # parsed so that parser fixes to case_number and date reach rows imported earlier, and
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
            stored_md5, stored_source_id, stored_case_number, _, stored_date = stored.get(
                ext_id, ("", "", None, None, None))
            if md5 != stored_md5:
                changed.append(fname)
                continue
            target = f"lagasafn_{law_map[fname]:02d}"
            if source_name.get(stored_source_id) != target:
                moved.append((ext_id, stored_source_id, target))
            parsed = parse_law_html(raw_bytes, fname)
            if misfiled(parsed, stored_case_number, stored_date):
                renumbered.append((fname, parsed))

    new = [f for f in changed if f.removesuffix('.html') not in stored]
    log.info(
        f"Changed laws: {len(changed)} / {len(law_names)} ({len(new)} new); "
        f"case_number or date fixes: {len(renumbered)}; chapter moves: {len(moved)}"
    )
    for ext_id, from_sid, to_sn in moved:
        log.info(f"  move {ext_id}: {source_name.get(from_sid)} → {to_sn}")

    # Laws stored as in force but absent from the number index have been repealed.
    in_force_now = [e for e, v in stored.items() if v[3] is not False]
    repealed, reinstated = in_force_changes(
        {e: v[3] for e, v in stored.items()}, {n.removesuffix('.html') for n in law_names}, REPEALED_AHEAD)
    if repealed:
        log.info(f"{len(repealed)} laws no longer in force: {', '.join(repealed[:20])}")
    if reinstated:
        log.info(f"{len(reinstated)} repealed laws back in force: {', '.join(reinstated[:20])}")
    refused = len(repealed) > REPEAL_MAX_FRACTION * max(len(in_force_now), 1)
    if refused:
        log.error(
            f"Refusing to mark {len(repealed)} of {len(in_force_now)} laws repealed "
            f"(> {REPEAL_MAX_FRACTION:.0%}); is the ZIP complete?"
        )
        repealed = []
    if dry_run:
        log.info("Dry run: nothing written.")
        return 0

    if repealed or reinstated:
        async with _db.AsyncSessionLocal() as session:
            n_off = await set_in_force(session, repealed, False) if repealed else 0
            n_on = await set_in_force(session, reinstated, True) if reinstated else 0
            await session.commit()
        log.info(f"in_force: {n_off} marked repealed, {n_on} back in force.")

    if renumbered:
        async with _db.AsyncSessionLocal() as session:
            for fname, parsed in renumbered:
                source_id = stored[parsed["external_id"]][1]
                await refile(session, source_id, parsed)
            await session.commit()
        log.info(f"Fixed case_number or date on {len(renumbered)} laws.")
    if moved:
        async with _db.AsyncSessionLocal() as session:
            for ext_id, from_sid, to_sn in moved:
                await move_law(session, ext_id, from_sid, source_map[to_sn])
            await session.commit()
        log.info(f"Moved {len(moved)} laws to another chapter.")

    if not changed:
        if zip_last_modified and not refused:
            LAST_MODIFIED_FILE.write_text(zip_last_modified)
        log.info("No content changes. Done.")
        if renumbered or moved:
            log.info("Run 'uv run python scripts/backfill_fts_is.py' to update FTS index.")
        return 1 if refused else 0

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

    failed = len(changed) - updated
    if zip_last_modified and not failed and not refused:
        LAST_MODIFIED_FILE.write_text(zip_last_modified)
    log.info(f"Sync complete. {updated} laws updated, {failed} failed.")
    log.info(
        "Run 'uv run python scripts/backfill_passages.py' (new/changed laws) and "
        "'uv run python scripts/backfill_fts_is.py' to update the search indexes."
    )
    return 1 if failed or refused else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="Ignore Last-Modified check")
    parser.add_argument("--zip-file", default=None, help="Use local ZIP file instead of downloading")
    parser.add_argument("--dry-run", action="store_true", help="Report what would change; write nothing")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(force=args.force, zip_file=args.zip_file, dry_run=args.dry_run)))
