"""island.is is asked for one page at a time, two seconds apart."""
import asyncio

import scripts.backfill_case_type as b


def test_every_page_waits_its_turn(monkeypatch):
    done = []

    async def sleep(seconds):
        done.append(seconds)

    class Client:
        async def post(self, *a, **k):
            done.append("asked")

            class R:
                raise_for_status = staticmethod(lambda: None)
                json = staticmethod(lambda: {"data": {"webVerdicts": {"total": 0, "items": []}}})
            return R()
    monkeypatch.setattr(b.asyncio, "sleep", sleep)
    asyncio.run(b._fetch_page(Client(), "Landsrettur", "Kært sakamál", 1))
    assert done == [2.0, "asked"]
