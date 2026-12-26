"""GET /api/provision against the real database: the law in force first, the act as first printed when it is all we have."""
import os

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from engine.api.app import get_provision

pytestmark = pytest.mark.skipif(not os.environ.get("DATABASE_URL"), reason="needs the database")


async def _get(**kw):
    eng = create_async_engine(os.environ["DATABASE_URL"])
    try:
        async with AsyncSession(eng) as session:
            return await get_provision(**{"gr_suffix": None, "mgr": None, **kw}, session=session)
    finally:
        await eng.dispose()


async def test_a_law_in_force_is_read_from_the_statute_book():
    got = await _get(law="91/1991", gr=1)
    assert got["original"] is False and got["text"]


async def test_a_law_no_longer_in_force_is_read_as_first_printed_and_says_so():
    got = await _get(law="50/1987", gr=1)
    assert got["original"] is True and got["law_name"] == "Umferðarlög" and got["text"].startswith("Ákvæði laga þessara gilda")
    sub = await _get(law="50/1987", gr=1, mgr=1)
    assert sub["original"] is True and sub["text"] in got["text"]


async def test_an_unknown_law_is_still_not_found():
    with pytest.raises(HTTPException) as e:
        await _get(law="999/1987", gr=1)
    assert e.value.status_code == 404
