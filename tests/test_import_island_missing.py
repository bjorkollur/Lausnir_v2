"""Court rulings the weekly update passed by, fetched from island.is one by one."""
import asyncio
import json
import sys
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
