"""Court rulings the weekly update passed by, fetched from island.is one by one."""
import asyncio
import json
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import import_island_missing as im  # noqa: E402


def _row(i, slod="https://island.is/domar/g-{}"):
    return {"merkimidi_id": i, "vefid2": f"g-{i}", "html_slod": slod.format(i), "dagsetning": "2026-05-04", "malsnr": [f"{i}/2026"]}


def test_only_rulings_on_island_is_that_we_do_not_have_are_wanted():
    rows = [_row(1), _row(2), _row(3, "https://www.heradsdomstolar.is/domar/{}"), {"merkimidi_id": 4}]
    assert im.wanted(rows, known={"g-1"}) == ["g-2"]


def test_the_identifier_is_the_one_in_the_address():
    row = _row(5) | {"vefid2": "something-else"}
    assert im.wanted([row], known=set()) == ["g-5"]


def test_an_address_from_before_the_move_holds_the_same_identifier():
    old = "https://heradsdomstolar.is/domar/domur/?id=005A5EBB-6e2c-47af-9a6c-6241d6de068f"
    older = "https://landsrettur.is/domar-og-urskurdir/domur-urskurdur/?id=105a5ebb-6e2c-47af-9a6c-6241d6de068f"
    assert im.wanted([_row(6, old), _row(7, older)], known={"g-105a5ebb-6e2c-47af-9a6c-6241d6de068f"}) == ["g-005a5ebb-6e2c-47af-9a6c-6241d6de068f"]


def test_an_answer_gives_the_same_fields_as_the_list_of_rulings():
    detail = {"__typename": "x", "title": "A\n gegn \nB", "court": "Landsréttur", "caseNumber": "1/2026", "verdictDate": "2026-05-04T00:00:00.000Z",
              "keywords": ["Kærumál"], "presentings": "Reifun", "pdfString": "JVBE", "richText": None, "resolutionLink": None}
    assert im.list_item("g-9", detail) == {"id": "g-9", "title": "A\n gegn \nB", "court": "Landsréttur", "caseNumber": "1/2026",
                                           "verdictDate": "2026-05-04T00:00:00.000Z", "keywords": ["Kærumál"], "presentings": "Reifun"}


def test_a_ruling_published_again_under_another_identifier_is_recognised():
    text = " ".join(f"orðabók{i}" for i in range(400))
    assert im.same_ruling(text, text.replace("orðabók7 ", "orðabok7 "))
    assert not im.same_ruling(text, " ".join(f"annað{i}" if i % 5 == 0 else f"orðabók{i}" for i in range(400)))
    assert not im.same_ruling("", "")


def test_sister_cases_with_the_same_text_are_two_rulings():
    text = " ".join(f"orðabók{i}" for i in range(400))
    here = [("533/2026", "g-1", text), ("480/2026", "g-2", text), (None, "g-3", text)]
    assert im.twin(("534/2026", text), here) is None
    assert im.twin(("480/2026", text), here) == ("480/2026", "g-2", text)
    assert im.twin(("480/2026", "allt annað mál"), here) is None


def test_we_say_who_we_are():
    assert "Lausnir/2.0" in im.HEADERS["User-Agent"] and "Chrome" not in im.HEADERS["User-Agent"]


class _Island:
    """Answers like island.is; `gone` have been taken down."""
    def __init__(self, gone=()):
        self.asked, self.gone = [], set(gone)

    async def get(self, url):
        self.asked.append(url)
        i = url.rsplit("/", 1)[1].removesuffix(".json")

        class R:
            status_code = 404 if i in self.gone else 200
            text = '..."buildId":"b1"...'
            def json(self):
                return {"pageProps": {"pageProps": {"pageProps": {"componentProps": {"item": {"title": i, "pdfString": "JVBE"}}}}}}
        return R()


def test_each_ruling_is_fetched_once_and_kept(tmp_path):
    island = _Island(gone={"g-2"})
    got = asyncio.run(im.fetch(island, ["g-1", "g-2"], tmp_path, delay=0))
    assert got == {"fetched": 1, "gone": 1}
    assert json.loads((tmp_path / "g-1.json").read_text())["title"] == "g-1" and not (tmp_path / "g-2.json").exists()
    again = _Island()
    asyncio.run(im.fetch(again, ["g-1", "g-2"], tmp_path, delay=0))      # neither the one we have nor the one that is gone
    assert again.asked == []


def test_a_refusal_stops_the_run(tmp_path):
    class Refuses(_Island):
        async def get(self, url):
            r = await super().get(url)
            r.status_code = 403 if ".json" in url else 200
            return r
    with pytest.raises(RuntimeError, match="403"):
        asyncio.run(im.fetch(Refuses(), ["g-1", "g-2"], tmp_path, delay=0))


def test_a_busy_server_is_given_time(tmp_path):
    class Busy(_Island):
        async def get(self, url):
            r = await super().get(url)
            r.status_code = 503 if ".json" in url and len(self.asked) < 4 else 200
            return r
    island = Busy()
    assert asyncio.run(im.fetch(island, ["g-1"], tmp_path, delay=0, pauses=(0, 0, 0)))["fetched"] == 1
    with pytest.raises(RuntimeError, match="503"):
        asyncio.run(im.fetch(Busy(), ["g-2"], tmp_path, delay=0, pauses=(0,)))


# ── The court's own list, twelve months back (the weekly update) ─────────────

def _pages(*pages, total=None):
    """The list of rulings, newest first; remembers which pages were asked for."""
    asked = []

    async def page(client, n):
        asked.append(n)
        items = [{"id": i, "verdictDate": d} for i, d in pages[n - 1]] if n <= len(pages) else []
        return {"total": total or 10 * len(pages), "items": items}
    return page, asked


def _listed(page, since="2025-12-25"):
    return list(asyncio.run(im.listed(None, page, date.fromisoformat(since), delay=0)))


def test_the_list_is_read_past_pages_we_know_until_the_day_asked_for():
    page, asked = _pages([("a", "2026-12-20T00:00:00Z")], [("b", "2026-01-02T00:00:00Z")], [("c", "2025-12-25T00:00:00Z"), ("d", "2025-12-24T00:00:00Z")], [("e", "2025-12-01T00:00:00Z")])
    assert _listed(page) == ["a", "b", "c"]
    assert asked == [1, 2, 3]


def test_the_list_ends_with_its_last_page():
    page, asked = _pages([("a", "2026-12-20")], [("b", "2026-12-19")])
    assert _listed(page) == ["a", "b"] and asked == [1, 2]


def test_a_ruling_without_a_date_or_moved_to_the_next_page_is_listed_once():
    page, _ = _pages([("a", "2026-12-20"), ("b", None)], [("b", None), ("c", "2025-01-01")])
    assert _listed(page) == ["a", "b"]


def test_an_empty_list_is_an_error_and_not_a_court_without_rulings():
    with pytest.raises(RuntimeError, match="empty"):
        _listed(_pages([], total=0)[0])


def test_a_listed_ruling_that_is_not_found_is_asked_for_again_next_time(tmp_path):
    # island.is answers 404 to everything while a new version of the site is put up.
    done = asyncio.run(im.fetch(_Island(gone={"a"}), ["a"], tmp_path, delay=0, listed=True))
    assert done == {"fetched": 0, "gone": 1} and not (tmp_path / "gone.txt").exists()


def test_a_listed_ruling_is_asked_for_though_it_was_once_gone(tmp_path):
    (tmp_path / "gone.txt").write_text("a\n")
    assert asyncio.run(im.fetch(_Island(), ["a"], tmp_path, delay=0, listed=True))["fetched"] == 1


def test_the_list_gives_the_day_of_each_ruling():
    page, _ = _pages([("a", "2026-12-20T00:00:00Z"), ("b", None)])
    assert asyncio.run(im.listed(None, page, date(2025, 12, 25), delay=0)) == {"a": "2026-12-20", "b": ""}


# island.is puts a later ruling of a case under the identifier of the earlier one.

def test_a_known_identifier_with_a_new_day_on_the_list_is_a_later_ruling():
    here = {"a": (date(2026, 4, 30), "2026-04-30T00:00:00.000Z"), "b": (date(2026, 4, 30), "2026-04-30T00:00:00.000Z")}
    assert im.reissued({"a": "2026-09-09", "b": "2026-04-30", "c": "2026-09-09", "d": ""}, here) == ["a"]


def test_a_day_we_corrected_ourselves_is_no_later_ruling():
    # The list says 23 November as it did when we fetched it; the ruling itself says the 20th.
    assert im.reissued({"a": "2026-11-23"}, {"a": (date(2026, 11, 20), "2026-11-23T00:00:00.000Z")}) == []
    assert im.reissued({"a": "2026-11-20"}, {"a": (date(2026, 11, 20), "2026-11-23T00:00:00.000Z")}) == []


def test_without_the_day_it_was_fetched_with_the_ruling_is_left_alone():
    assert im.reissued({"a": "2026-11-23"}, {"a": (date(2026, 11, 20), None)}) == []


def test_the_stored_answer_of_the_earlier_ruling_is_kept_and_the_new_one_fetched(tmp_path):
    (tmp_path / "a.json").write_text('{"verdictDate": "2026-04-30T00:00:00.000Z", "caseNumber": "1/2026"}')
    im.set_aside(tmp_path, "a", "2026-09-09")
    assert not (tmp_path / "a.json").exists() and "1/2026" in (tmp_path / "a~2026-04-30.json").read_text()


def test_a_stored_answer_of_the_day_on_the_list_is_used_again(tmp_path):
    (tmp_path / "a.json").write_text('{"verdictDate": "2026-09-09T00:00:00.000Z"}')
    im.set_aside(tmp_path, "a", "2026-09-09")
    im.set_aside(tmp_path, "b", "2026-09-09")
    assert (tmp_path / "a.json").exists()
