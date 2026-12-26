"""DB-backed check for relaxed keyword search (M8, final review of
feat/relaxed-search). Skipped without DATABASE_URL. Runs inside a transaction
that is rolled back — same pattern as tests/test_passage_index_db.py."""
import os
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from engine.search import relaxation
from engine.search.queries import facet_counts, search_documents

pytestmark = pytest.mark.skipif(not os.environ.get("DATABASE_URL"), reason="needs DATABASE_URL")


async def _conn():
    eng = create_async_engine(os.environ["DATABASE_URL"])
    conn = await eng.connect()
    await conn.begin()
    return eng, conn


async def test_relaxed_keyword_search_on_real_data():
    """A rare four-lemma legal-jargon query, chosen to have a strict (all-
    lemmas) match count below RELAX_BELOW on the real corpus, scoped to
    domstolar. Proves end to end: relaxation actually fires against live data,
    the returned page is ordered tier-first (non-decreasing match_tier), and
    both documented bounds hold — total never exceeds what the candidate cap
    can reach, and strict_total is (by definition of why relaxation fired)
    below RELAX_BELOW."""
    eng, conn = await _conn()
    try:
        res = await search_documents(
            conn, q="tómlæti verklaun byggingarframkvæmdir gjaldþrot",
            scope=["domstolar"], page_size=20)
        assert res.relaxed is True
        tiers = [r["match_tier"] for r in res.results]
        assert tiers == sorted(tiers), f"match_tier must be non-decreasing across the page: {tiers}"
        assert res.total <= res.strict_total + relaxation.RELAX_CAND_LIMIT
        assert res.strict_total <= relaxation.RELAX_BELOW
    finally:
        await conn.rollback()
        await eng.dispose()


@pytest.mark.parametrize("search", [search_documents, facet_counts])
@pytest.mark.parametrize("options, scans", [({"q": "dómur krafa"}, "off"), ({"q": "tómlæti verklaun", "mode": "proximity"}, "off"),
                                            ({"q": "zqxjkwv", "mode": "regex"}, "on"), ({"q": "zqxjkwv", "mode": "exact"}, "on")])
async def test_a_word_search_never_reads_every_document(search, options, scans):
    """The planner does not know that reading a document's word list from disk is dear, and chose to read all of them
    (8 GB, 18 s) for a common word. The setting lasts for the transaction only."""
    eng, conn = await _conn()
    try:
        await search(conn, **options)
        assert (await conn.execute(text("SHOW enable_seqscan"))).scalar_one() == scans
        await conn.rollback()
        assert (await conn.execute(text("SHOW enable_seqscan"))).scalar_one() == "on"
    finally:
        await conn.rollback()
        await eng.dispose()


@pytest.mark.parametrize("options, bitmaps", [({"mode": "prefix", "scope": ["reglugerdir"]}, "off"), ({"mode": "regex", "scope": ["landsrettur"]}, "off"),
                                              ({"mode": "prefix"}, "on"), ({"mode": "prefix", "scope": ["domstolar", "reglugerdir", "esb_domstollinn", "logskyringargogn"]}, "on"),
                                              ({"mode": "prefix", "scope": ["reglugerdir"], "provision": "4. gr. laga nr. 71/2008"}, "on")])
async def test_a_pattern_is_looked_for_in_the_documents_of_a_narrow_scope(options, bitmaps):
    """The planner went through every document in the database that might hold the pattern (4 s), and only then looked
    at the source, where reading the 13,725 regulations takes 0.1 s."""
    eng, conn = await _conn()
    try:
        await search_documents(conn, q="zqxjkwv", **options)
        assert (await conn.execute(text("SHOW enable_bitmapscan"))).scalar_one() == bitmaps
        await conn.rollback()
        assert (await conn.execute(text("SHOW enable_bitmapscan"))).scalar_one() == "on"
    finally:
        await conn.rollback()
        await eng.dispose()
