"""Build regulation links in document_links (see engine/processors/reglugerd_links.py).

Rebuilds every amends/amended_by, repeals/repealed_by and authorized_by/authorizes
row that touches a regulation, so it can be rerun after each import. An edge whose
other end is not in the database (a regulation no source has text for, an act not
in lagasafn) is counted and skipped.

Usage:
    uv run python scripts/link_reglugerdir.py --dry-run
    uv run python scripts/link_reglugerdir.py
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from engine.database.connection import _get_db_url
from engine.processors.reglugerd_links import (
    REGULATION_RELATIONS,
    authority_acts,
    both_ways,
    regulation_edges,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("link_reglugerdir")


async def main(dry_run: bool) -> None:
    engine = create_async_engine(_get_db_url())
    async with engine.connect() as conn:
        regs = (await conn.execute(text("""
            SELECT d.id, d.case_number, d.body_text,
                   jsonb_build_object(
                     'api', jsonb_build_object('history', d.raw_api_data->'api'->'history',
                                               'effects', d.raw_api_data->'api'->'effects'),
                     'eplica', jsonb_build_object('rinfo', d.raw_api_data->'eplica'->'rinfo'),
                     'amended_by', d.raw_api_data->'amended_by') AS raw
            FROM documents d JOIN sources s ON s.id = d.source_id
            WHERE s.short_name = 'reglugerdir'
        """))).mappings().all()
        # A law number can appear in more than one lagasafn edition; the one in force wins.
        acts: dict[str, str] = {}
        for r in (await conn.execute(text("""
            SELECT d.id, d.case_number FROM documents d JOIN sources s ON s.id = d.source_id
            WHERE s.short_name LIKE 'lagasafn\\_%' AND d.case_number IS NOT NULL
            ORDER BY d.in_force NULLS FIRST
        """))).mappings():
            acts[r["case_number"]] = str(r["id"])

    reg_ids = {r["case_number"]: str(r["id"]) for r in regs}
    stats: collections.Counter = collections.Counter()
    reg_edges: set[tuple[str, str, str]] = set()
    act_edges: set[tuple[str, str, str]] = set()
    for r in regs:
        reg_edges |= regulation_edges(r["case_number"], r["raw"] or {})
        for act in authority_acts(r["body_text"]):
            act_edges.add((r["case_number"], act, "authorized_by"))

    rows: set[tuple[str, str, str, str]] = set()
    for a, b, rel in reg_edges:
        if a in reg_ids and b in reg_ids:
            stats[f"{rel}"] += 1
            for x, y, rr in both_ways({(reg_ids[a], reg_ids[b], rel)}):
                rows.add((x, y, rr, "source"))
        else:
            stats[f"{rel}: other end not in db"] += 1
    for a, act, rel in act_edges:
        if act in acts:
            stats[rel] += 1
            for x, y, rr in both_ways({(reg_ids[a], acts[act], rel)}):
                rows.add((x, y, rr, "text"))
        else:
            stats[f"{rel}: act not in lagasafn"] += 1
    with_authority = len({a for a, act, _ in act_edges if act in acts})
    for k, v in sorted(stats.items()):
        log.info(f"  {k:36} {v}")
    log.info(f"Regulations with a known act: {with_authority} of {len(regs)}; rows to write: {len(rows)}")
    if dry_run:
        log.info("Dry run: nothing written.")
        return

    reg_id_list = list(reg_ids.values())
    async with engine.begin() as conn:
        deleted = (await conn.execute(text("""
            DELETE FROM document_links
            WHERE relation = ANY(:rels) AND (from_doc_id = ANY(CAST(:ids AS uuid[])) OR to_doc_id = ANY(CAST(:ids AS uuid[])))
        """), {"rels": list(REGULATION_RELATIONS), "ids": reg_id_list})).rowcount
        batch = [{"f": f, "t": t, "r": rel, "m": m} for f, t, rel, m in rows]
        for i in range(0, len(batch), 2000):
            await conn.execute(text("""
                INSERT INTO document_links (id, from_doc_id, to_doc_id, relation, confidence, method)
                VALUES (gen_random_uuid(), CAST(:f AS uuid), CAST(:t AS uuid), :r, 1.0, :m)
                ON CONFLICT (from_doc_id, to_doc_id, relation) DO NOTHING
            """), batch[i:i + 2000])
    log.info(f"Done: deleted {deleted}, inserted {len(rows)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    asyncio.run(main(ap.parse_args().dry_run))
