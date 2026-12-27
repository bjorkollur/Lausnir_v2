"""Repealed statutes and regulations are kept but left out of search unless asked
for (docs/reglugerdir-aaetlun.md). DB-backed; skipped without DATABASE_URL."""
import os

import pytest
from sqlalchemy import text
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


# ── Acts as first printed (stjornartidindi_a) ────────────────────────────────

async def test_an_ordinary_search_leaves_out_acts_as_first_printed():
    async def run(conn):
        kw = dict(q="umferðarlög ökuskírteini", page_size=100)
        return await search_documents(conn, **kw), await search_documents(conn, include_repealed=True, **kw)

    default, everything = await _with_conn(run)
    assert default.results and all(r["source"] != "stjornartidindi_a" for r in default.results)
    assert everything.total > default.total


@pytest.mark.parametrize("scope", ["stjornartidindi_a", "stjornartidindi_a_log"])
async def test_choosing_the_source_shows_them(scope):
    res = await _with_conn(lambda conn: search_documents(conn, q="ökuskírteini", scope=[scope], page_size=100))
    assert "50/1987" in {r["case_number"] for r in res.results} and {r["source"] for r in res.results} == {"stjornartidindi_a"}


@pytest.mark.parametrize("q", ["lög nr. 50/1987", "Stjtíð. A 50/1987", "50/1987"])
async def test_an_act_is_found_by_its_number_though_it_is_only_in_print(q):
    res = await _with_conn(lambda conn: search_documents(conn, q=q, page_size=100))
    printed = [r for r in res.results if r["source"] == "stjornartidindi_a"]
    assert [(r["case_number"], r["case_match"], r["text_status"]) for r in printed] == [("50/1987", True, "original")]


async def test_a_law_in_force_comes_before_the_same_law_as_printed():
    res = await _with_conn(lambda conn: search_documents(conn, q="lög nr. 91/1991", page_size=10))
    assert [r["source"].startswith("lagasafn") for r in res.results[:2]] == [True, False] and res.results[1]["source"] == "stjornartidindi_a"


async def test_regulations_in_force_with_their_first_text_are_still_shown():
    """Those from the printed volumes that nothing says the standing of (in_force NULL) wait until they are asked for."""
    async def run(conn):
        found = await search_documents(conn, q="", scope=["reglugerdir"], page_size=1)
        everything = await search_documents(conn, q="", scope=["reglugerdir"], page_size=1, include_repealed=True)
        n = (await conn.execute(text("SELECT count(*) FILTER (WHERE d.in_force), count(*) FILTER (WHERE d.in_force AND d.text_status = 'original'), count(*) "
                                     "FROM documents d JOIN sources s ON s.id = d.source_id WHERE s.short_name = 'reglugerdir'"))).one()
        return found.total, everything.total, n

    shown, with_older, (in_force, first_text, stored) = await _with_conn(run)
    assert first_text > 0
    assert (shown, with_older) == (in_force, stored)


async def test_the_sidebar_says_how_many_acts_choosing_the_source_would_show():
    async def run(conn):
        counts, _ = await facet_counts(conn, q="ökuskírteini")
        return counts["stjornartidindi_a"], (await search_documents(conn, q="ökuskírteini", scope=["stjornartidindi_a"])).strict_total

    counted, shown = await _with_conn(run)
    assert counted == shown > 0
