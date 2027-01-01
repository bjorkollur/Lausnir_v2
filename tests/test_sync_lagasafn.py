"""The weekly sync of Lagasafn: which laws count as in force, and that a failed run is seen and tried again."""
import io
import zipfile
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

import scripts.sync_lagasafn as sl

INDEX = '<a href="1998155.html">155/1998</a> <a href="1999001.html">1/1999</a>'
LAW = ('<html><body><h2>Lög um próf</h2><p><strong>{y} nr. {n} 1. janúar</strong></p><hr><small><b>Tóku gildi 1. febrúar {y}.</b></small><hr>'
       '<img src="sk.jpg"> <b>1. gr.</b><br><img src="hk.jpg" id="G1M1"> Próf skal halda.<br></body></html>')
NEW = "Tue, 12 Jan 2027 12:00:00 GMT"


def test_a_law_that_leaves_the_index_is_repealed_and_one_that_returns_is_in_force_again():
    stored = {"1998155": True, "1999001": False, "2000002": None, "2001003": False}
    assert sl.in_force_changes(stored, {"1998155", "1999001"}, {}) == (["2000002"], ["1999001"])


def test_a_law_an_act_has_repealed_is_not_in_force_though_the_index_still_lists_it():
    ahead = {"1998155": "121/2026"}
    assert sl.in_force_changes({"1998155": True, "1999001": True}, {"1998155", "1999001"}, ahead) == (["1998155"], [])
    assert sl.in_force_changes({"1998155": False, "1999001": True}, {"1998155", "1999001"}, ahead) == ([], [])      # the next sync leaves it so


def test_the_seven_laws_repealed_by_new_year_2027():
    assert sl.REPEALED_AHEAD == {"1999132": "112/2026", "2014050": "9/2026", "1992036": "85/2026", "2018030": "85/2026",
                                 "2003003": "54/2026", "2021026": "54/2026", "1998155": "121/2026"}


class _Session:
    def __init__(self, existing=None):
        self.existing, self.added = existing, []

    async def execute(self, *a, **k):
        return SimpleNamespace(scalar_one_or_none=lambda: self.existing)

    def add(self, doc):
        self.added.append(doc)

    async def commit(self):
        pass


PARSED = {"external_id": "1998155", "md5": "x", "law_name": "Lög um próf", "case_number": "155/1998", "document_date": None, "court": "Alþingi",
          "verdict_type": "Lög", "body_text": "1. gr.", "provisions": []}


async def test_a_new_text_does_not_put_a_repealed_law_back_in_force():
    law = SimpleNamespace(in_force=False)
    await sl.sync_law(_Session(law), PARSED, "src", "")
    assert law.in_force is False and law.summary == "Lög um próf"
    other = SimpleNamespace(in_force=False)
    await sl.sync_law(_Session(other), {**PARSED, "external_id": "1999001"}, "src", "")
    assert other.in_force is True


@pytest.fixture
def run(monkeypatch, tmp_path):
    """main() against a small archive, with the network and the database replaced."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("lagas.nr.html", INDEX)
        z.writestr("1998155.html", LAW.format(y=1998, n=155).encode("iso-8859-1"))
        z.writestr("1999001.html", LAW.format(y=1999, n=1).encode("iso-8859-1"))

    class Client:
        def __init__(self, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def head(self, url): return SimpleNamespace(headers={"last-modified": NEW})
        async def get(self, url): return SimpleNamespace(content=buffer.getvalue(), raise_for_status=lambda: None)

    @asynccontextmanager
    async def session():
        yield _Session()

    async def nothing(*a, **k): return None
    async def sources(_): return {f"lagasafn_{n:02d}": str(n) for n in range(49)}
    marked = []
    async def mark(_, ids, value):
        marked.append((ids, value))
        return len(ids)

    async def go(stored, sync_law=nothing):
        async def md5s(_): return stored
        monkeypatch.setattr(sl, "get_stored_md5s", md5s)
        monkeypatch.setattr(sl, "sync_law", sync_law)
        return await sl.main()

    monkeypatch.setattr(sl.httpx, "AsyncClient", Client)
    monkeypatch.setattr(sl, "init_db", nothing)
    monkeypatch.setattr(sl, "ensure_sources", sources)
    monkeypatch.setattr(sl, "set_in_force", mark)
    monkeypatch.setattr(sl._db, "AsyncSessionLocal", session)
    monkeypatch.setattr(sl, "LAST_MODIFIED_FILE", tmp_path / "last_modified.txt")
    return SimpleNamespace(go=go, marked=marked, remembered=tmp_path / "last_modified.txt")


async def test_a_good_run_remembers_the_edition(run):
    assert await run.go({}) == 0
    assert run.remembered.read_text() == NEW


async def test_a_law_that_fails_makes_the_run_fail_and_the_edition_is_read_again_next_week(run):
    async def broken(*a, **k):
        raise ValueError("próf")
    assert await run.go({}, sync_law=broken) == 1
    assert not run.remembered.exists()


async def test_a_suspicious_number_of_repeals_makes_the_run_fail(run):
    stored = {f"19500{n:02d}": ("x", "1", None, True, None) for n in range(20)}
    assert await run.go(stored) == 1
    assert run.marked == [] and not run.remembered.exists()
