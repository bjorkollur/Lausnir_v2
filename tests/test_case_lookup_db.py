"""Searching for a case number against the real corpus. Skipped without DATABASE_URL.
Read-only; the transaction is rolled back — same pattern as test_relaxed_search_db.py."""
import os

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from engine.search.queries import facet_counts, search_documents

pytestmark = pytest.mark.skipif(not os.environ.get("DATABASE_URL"), reason="needs DATABASE_URL")


@pytest.fixture
async def conn():
    eng = create_async_engine(os.environ["DATABASE_URL"], connect_args={"server_settings": {"plan_cache_mode": "force_custom_plan"}})
    c = await eng.connect()
    await c.begin()
    yield c
    await c.rollback()
    await eng.dispose()


async def test_the_case_comes_first_and_then_those_that_mention_it(conn):
    res = await search_documents(conn, q="C-311/18", page_size=10)
    first, others = res.results[0], res.results[1:]
    assert (first["source"], first["case_number"], first["case_match"]) == ("esb_domstollinn", "C-311/18", True)
    assert first["passage_id"] and first["anchor"]
    assert 40 <= res.total <= 500
    assert not any(r["case_match"] for r in others)
    assert all("311/18" in r["snippet"] and r["passage_id"] for r in others), [r["snippet"][:80] for r in others]
    assert [r["document_date"] for r in others] == sorted((r["document_date"] for r in others), reverse=True)


async def test_an_icelandic_number_finds_every_case_that_has_it_courts_first(conn):
    res = await search_documents(conn, q="527/2024", page_size=20)
    cases = [r["source"] for r in res.results if r["case_match"]]
    assert cases[0] == "landsrettur" and {"urvel_atv", "reglugerdir"} <= set(cases)
    assert res.total < 100                                     # not the whole database


async def test_a_statute_comes_before_cases_with_the_same_number(conn):
    res = await search_documents(conn, q="37/1993", page_size=5)
    assert res.results[0]["source"].startswith("lagasafn")
    assert [r["source"] for r in res.results[1:3]] == ["haestirettur"] * 2


async def test_a_named_court_leaves_out_other_cases_and_the_statute(conn):
    res = await search_documents(conn, q="Hrd. 37/1993", page_size=20)
    assert res.results and all(r["court"] == "Hrd." for r in res.results if r["case_match"])
    assert res.total < 50                                      # 18,651 documents mention the statute


async def test_a_named_court_lists_the_rulings_that_cite_the_case(conn):
    number, citing = (await conn.execute(text("""
        SELECT target_case_number, count(DISTINCT from_doc_id) FROM citations
        WHERE target_court = 'Hrd.' AND target_case_number ~ '^[0-9]+/20[01][0-9]$'
        GROUP BY 1 ORDER BY 2 DESC LIMIT 1"""))).one()
    res = await search_documents(conn, q=f"Hrd. {number}", page_size=20)
    cases = sum(r["case_match"] for r in res.results)
    assert cases >= 1 and citing <= res.total <= citing + cases


async def test_a_number_nobody_has_finds_nothing(conn):
    assert (await search_documents(conn, q="527/2099")).total == 0


async def test_words_beside_a_named_case_are_searched_for_after_it(conn):
    plain = await search_documents(conn, q="Schrems", page_size=5)
    pages = [await search_documents(conn, q="C-311/18 Schrems", page=p, page_size=5) for p in (1, 2, 3)]
    assert pages[0].results[0]["case_number"] == "C-311/18"
    ids = [r["id"] for p in pages for r in p.results]
    assert len(ids) == len(set(ids)) and len({p.total for p in pages}) == 1
    assert pages[0].total in (plain.total, plain.total + 1)
    assert len(ids) == min(15, pages[0].total)


async def test_the_letter_of_an_unknown_case_is_not_a_word_to_search_for(conn):
    assert (await search_documents(conn, q="C-9999/99 Schrems")).total == (await search_documents(conn, q="Schrems")).total


async def test_both_spellings_of_the_welfare_committee_are_one(conn):
    number = (await conn.execute(text("SELECT min(case_number) FROM documents WHERE court = 'URVEL'"))).scalar()
    res = await search_documents(conn, q=f"ÚRVEL {number}")
    assert "URVEL" in [r["court"] for r in res.results if r["case_match"]]


async def test_a_number_without_a_slash(conn):
    res = await search_documents(conn, q="2018-119", page_size=5)
    assert (res.results[0]["source"], res.results[0]["case_number"]) == ("malskotsbeidnir", "2018-119")


async def test_scope_and_dates_still_apply(conn):
    res = await search_documents(conn, q="527/2024", scope=["landsrettur"])
    assert {r["source"] for r in res.results} == {"landsrettur"}


async def test_an_explicit_date_order_is_kept(conn):
    res = await search_documents(conn, q="C-311/18", sort="oldest", page_size=20)
    days = [r["document_date"] for r in res.results]
    assert days == sorted(days)


async def test_a_pasted_citation_puts_the_ruling_of_that_day_first(conn):
    number, day = (await conn.execute(text("""
        SELECT d.case_number, min(d.document_date) FROM documents d JOIN sources s ON s.id = d.source_id
        WHERE s.short_name = 'landsrettur' AND d.case_number ~ '^[1-9][0-9]*/20[0-9]{2}$'
        GROUP BY 1 HAVING count(DISTINCT d.document_date) = 2 ORDER BY 1 LIMIT 1"""))).one()
    months = "janúar febrúar mars apríl maí júní júlí ágúst september október nóvember desember".split()
    res = await search_documents(conn, q=f"Lrd. {number} {day.day}. {months[day.month - 1]} {day.year} – Dómur")
    assert res.results[0]["document_date"] == day.isoformat()


@pytest.mark.parametrize("q", ["C-311/18", "527/2024", "Hrd. 37/1993", "2018-119"])
async def test_the_sidebar_counts_the_same_documents(conn, q):
    by_source, _ = await facet_counts(conn, q=q)
    assert sum(by_source.values()) == (await search_documents(conn, q=q)).total


async def test_paging_goes_through_every_document_once(conn):
    first = await search_documents(conn, q="C-311/18", page_size=30)
    second = await search_documents(conn, q="C-311/18", page=2, page_size=30)
    ids = [r["id"] for r in [*first.results, *second.results]]
    assert len(ids) == len(set(ids)) == min(60, first.total)


@pytest.mark.parametrize("q, stored", [("C-22/97", "C-10/97 o.fl."), ("12/75", "10/75 o.fl."), ("C-10/97", "C-10/97 o.fl.")])
async def test_every_number_of_joined_cases_finds_them(conn, q, stored):
    res = await search_documents(conn, q=q, page_size=5)
    assert stored in [r["case_number"] for r in res.results if r["case_match"]]
