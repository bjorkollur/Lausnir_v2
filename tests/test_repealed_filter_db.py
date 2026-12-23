"""Repealed statutes and regulations are kept but left out of search unless asked
for (docs/reglugerdir-aaetlun.md). DB-backed; skipped without DATABASE_URL."""
import os

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from engine.search.queries import facet_counts, search_documents

pytestmark = pytest.mark.skipif(not os.environ.get("DATABASE_URL"), reason="needs DATABASE_URL")


async def _with_conn(fn):
    eng = create_async_engine(os.environ["DATABASE_URL"])
    try:
        async with eng.connect() as conn:
            return await fn(conn)
    finally:
        await eng.dispose()


@pytest.mark.parametrize("q, mode", [("fiskeldi", "keyword"), ("", "keyword"), ("fiskeld", "prefix")])
async def test_search_leaves_out_repealed_unless_asked(q, mode):
    async def run(conn):
        kw = dict(q=q, mode=mode, scope=["reglugerdir"], page_size=100, sort="newest")
        default = await search_documents(conn, **kw)
        everything = await search_documents(conn, include_repealed=True, **kw)
        return default, everything

    default, everything = await _with_conn(run)
    assert default.results and all(r["in_force"] is not False for r in default.results)
    assert everything.total > default.total
    assert any(r["in_force"] is False for r in everything.results) or everything.total > 100


async def test_rulings_are_never_repealed():
    async def run(conn):
        kw = dict(q="fiskeldi", scope=["domstolar"], page_size=5)
        return (await search_documents(conn, **kw)).total, (await search_documents(conn, include_repealed=True, **kw)).total

    default, everything = await _with_conn(run)
    assert default == everything > 0


async def test_facets_follow_the_same_rule():
    async def run(conn):
        a, _ = await facet_counts(conn, q="fiskeldi")
        b, _ = await facet_counts(conn, q="fiskeldi", include_repealed=True)
        return a, b

    default, everything = await _with_conn(run)
    assert everything["reglugerdir"] > default.get("reglugerdir", 0)
