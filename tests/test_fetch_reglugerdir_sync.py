"""The weekly sync's choice of what to ask api.reglugerd.is again, and how it keeps
the answers it replaces."""
import json
import time

from scripts import fetch_reglugerdir as f
from scripts import sync_reglugerdir as s

NOW = time.mktime((2026, 11, 30, 12, 0, 0, 0, 0, -1))
DAY = 86400


def _api(tmp_path, name, body):
    path = tmp_path / f"{f.ext_id(name)}.json"
    path.write_text(json.dumps(body))
    return path


def test_effect_targets_reads_amends_and_repeals():
    body = {"effects": [
        {"name": "0401/2012", "effect": "repeal"},
        {"name": "0626/2015", "effect": "amend"},
        {"name": "0001/2000", "effect": "other"},
        {"name": "365/1998V2", "effect": "amend"},     # old-site appendix part: skipped
    ]}
    assert f.effect_targets(body) == {"401/2012", "626/2015"}


def test_refetch_candidates(tmp_path):
    _api(tmp_path, "1/2020", {"text": "<p>x</p>", "history": []})          # consolidated: no
    _api(tmp_path, "2/2020", {"text": "<p>x</p>",
                              "history": [{"name": "9/2026", "status": "pending", "effect": "amend"}]})
    _api(tmp_path, "5/2026", {"redirectUrl": "https://www.reglugerd.is/x"})  # new, no text: every week
    old = [f"{n}/1999" for n in range(1, 41)]                                 # no text: one week in four
    for name in old:
        _api(tmp_path, name, {"redirectUrl": "https://www.reglugerd.is/x"})
    current = {"1/2020", "2/2020", "5/2026", "6/2026", *old}                  # 6/2026 not fetched yet
    rows = {"5/2026": {"publishedDate": "2026-11-20"}}

    weeks = [f.refetch_candidates(current, rows, tmp_path, NOW + w * 7 * DAY) for w in range(4)]
    for picked in weeks:
        assert picked[:2] == ["2/2020", "5/2026"]
        assert "1/2020" not in picked and "6/2026" not in picked
    rotated = [set(p[2:]) for p in weeks]
    assert set().union(*rotated) == set(old)                                  # all within four weeks
    assert sum(len(r) for r in rotated) == len(old)                           # each exactly once
    assert max(len(r) for r in rotated) < 20                                  # spread, not bunched
    assert f.refetch_candidates(current, rows, tmp_path, NOW + 4 * 7 * DAY) == weeks[0]


def test_store_api_keeps_the_answer_it_replaces(tmp_path):
    path = tmp_path / "0540-2020.json"
    assert f.store_api(path, b'{"text": "a"}', "2026-11-30") is True
    assert not (tmp_path / "history").exists()

    assert f.store_api(path, b'{ "text":"a" }', "2026-11-30") is False     # same JSON
    assert not (tmp_path / "history").exists()

    assert f.store_api(path, b'{"text": "b"}', "2026-12-07") is True
    assert json.loads(path.read_text()) == {"text": "b"}
    assert json.loads((tmp_path / "history" / "0540-2020.2026-12-07.json").read_text()) == {"text": "a"}


def test_sync_runs_fetch_import_link_and_provisions_in_order():
    names = [cmd[0].rsplit("/", 1)[-1] for cmd in s.steps(None)]
    assert names == ["fetch_reglugerdir.py", "import_reglugerdir.py", "link_reglugerdir.py",
                     "backfill_cited_provisions.py"]
    assert s.steps(20)[0][1:] == ["sync", "--limit", "20"]


def test_update_all_runs_the_regulation_sync():
    from scripts.update_all import _DEDICATED_SCRIPTS
    assert _DEDICATED_SCRIPTS["reglugerdir"] == "sync_reglugerdir.py"


class _Gazette:
    """api.stjornartidindi.is: the search also returns adverts that only mention the number."""
    ADVERTS = {"634/2005": [{"id": "b", "publicationNumber": {"full": "700/2005"}, "publicationDate": "2005-08-01T00:00:00.000Z", "title": "AUGLÝSING"},
                            {"id": "a", "publicationNumber": {"full": "634/2005"}, "publicationDate": "2005-07-11T00:00:00.000Z", "title": "HAFNARREGLUGERÐ", "type": {"title": "HAFNARREGLUGERÐ"}, "involvedParty": {}}]}

    def __init__(self):
        self.asked = []

    def get(self, url):
        import httpx
        name = url.split("search=")[1].split("&")[0]
        self.asked.append(name)
        return httpx.Response(200, json={"adverts": self.ADVERTS.get(name, []), "paging": {}})


def test_the_day_of_publication_is_looked_up_for_what_the_listing_lacks(tmp_path, monkeypatch):
    monkeypatch.setattr(f, "ROOT", tmp_path)
    monkeypatch.setattr(f, "CATALOG", tmp_path / "catalog")
    (tmp_path / "catalog").mkdir()
    (tmp_path / "stjt").mkdir()
    (tmp_path / "stjt" / "0868-2005.json").write_text("{}")
    host = _Gazette()
    names = ["634/2005", "868/2005", "5/1999", "9/2006"]            # fetched already; before the gazette went online; unknown to it
    f.fetch_stjt_days(host, names)
    assert host.asked == ["634/2005", "9/2006"]
    days = json.loads((tmp_path / "catalog" / "stjt_days.json").read_text())
    assert days == {"634/2005": {"id": "a", "title": "HAFNARREGLUGERÐ", "publicationDate": "2005-07-11T00:00:00.000Z"}, "9/2006": None}
    f.fetch_stjt_days(host, names)
    assert host.asked == ["634/2005", "9/2006"]                     # asked once
