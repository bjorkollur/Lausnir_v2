"""Build the links of the `logskyringargogn` source (see engine/processors/althingi_links.py).

Rebuilds every such link, so it can be rerun after each import.

Usage:
    uv run python scripts/link_althingi.py [--dry-run]
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

from engine.database.connection import _get_db_url  # noqa: E402
from engine.processors.althingi_links import ALTHINGI_RELATIONS, althingi_edges, both_ways  # noqa: E402

log = logging.getLogger("link_althingi")


async def main(dry_run: bool) -> None:
    engine = create_async_engine(_get_db_url())
    async with engine.begin() as conn:
        docs = [dict(r) for r in (await conn.execute(text("""
            SELECT d.id::text AS id, d.verdict_type, (d.raw_api_data->>'lthing')::int AS lthing,
                   (d.raw_api_data->'case'->>'nr')::int AS case_nr, d.raw_api_data->>'act' AS act,
                   d.raw_api_data->'amends' AS amends
            FROM documents d JOIN sources s ON s.id = d.source_id
            WHERE s.short_name = 'logskyringargogn'"""))).mappings()]
        # A number can occur in more than one chapter; the text in force wins.
        acts = {r.case_number: r.id for r in await conn.execute(text("""
            SELECT d.id::text AS id, d.case_number FROM documents d JOIN sources s ON s.id = d.source_id
            WHERE s.short_name LIKE 'lagasafn\\_%' AND d.case_number IS NOT NULL
            ORDER BY d.in_force NULLS FIRST"""))}
        edges = althingi_edges(docs, acts)
        log.info("%d documents, %d acts, links: %s", len(docs), len(acts), dict(Counter(r for *_, r in edges)))
        if dry_run:
            return
        await conn.execute(text("DELETE FROM document_links WHERE relation = ANY(:r)"),
                           {"r": list(ALTHINGI_RELATIONS)})
        rows = [{"f": a, "t": b, "r": r} for a, b, r in sorted(both_ways(edges))]
        for i in range(0, len(rows), 2000):
            await conn.execute(text("""
                INSERT INTO document_links (id, from_doc_id, to_doc_id, relation, confidence, method)
                VALUES (gen_random_uuid(), CAST(:f AS uuid), CAST(:t AS uuid), :r, 1.0, 'source')
                ON CONFLICT (from_doc_id, to_doc_id, relation) DO NOTHING"""), rows[i:i + 2000])
    log.info("Written: %d rows", len(rows))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    asyncio.run(main(ap.parse_args().dry_run))
