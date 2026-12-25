"""The fetch from urlausnir.is: what counts as a whole ruling, resuming, and the key's secrecy."""
import json
import logging

import httpx
import pytest

from scripts import fetch_urlausnir as fu

KEY = "not-the-real-key"


def _api(monkeypatch, handler):
    monkeypatch.setattr(fu, "DELAY", 0.0)
    monkeypatch.setattr(fu.time, "sleep", lambda s: None)
    api = fu.Api(KEY)
    api.http = httpx.Client(transport=httpx.MockTransport(handler))
    return api


def _text(text):
    return httpx.Response(200, json={"færsla": {"texti_urlausnar": text}})


@pytest.mark.parametrize("first, last, whole", [(1, 1, True), (0, 1, False), (1, 0, False), (None, None, False)])
def test_whole_only_when_neither_end_shares_a_page(first, last, whole):
    assert fu.is_whole({"bls_einfari_fremsta": first, "bls_einfari_seinasta": last}) is whole


def test_texts_are_fetched_once_and_empty_answers_remembered(monkeypatch, tmp_path):
    asked = []

    def handler(request):
        asked.append(request.url.path)
        return _text("Ár 1950, föstudaginn 3. febrúar." if "/11/" in request.url.path else " \n")

    wanted = [(409, 11), (409, 12)]
    fu.fetch_texts(_api(monkeypatch, handler), tmp_path, wanted)
    fu.fetch_texts(_api(monkeypatch, handler), tmp_path, wanted)
    assert len(asked) == 2 and asked[0] == f"/api/urlausnartexti/11/key/{KEY}"
    assert json.loads((tmp_path / "409/11.json").read_text())["færsla"]["texti_urlausnar"].startswith("Ár 1950")
    assert (tmp_path / "409/empty.txt").read_text() == "12\n"


@pytest.mark.parametrize("status", [401, 403, 429])
def test_refusal_stops_at_once(monkeypatch, status):
    asked = []
    api = _api(monkeypatch, lambda r: asked.append(1) or httpx.Response(status))
    with pytest.raises(SystemExit, match=str(status)):
        api.get("urlausnartexti/1", with_key=True)
    assert len(asked) == 1


def test_the_key_reaches_neither_log_nor_error(monkeypatch, caplog):
    def handler(request):
        raise httpx.ConnectError(f"could not reach {request.url}", request=request)

    caplog.set_level(logging.WARNING)
    with pytest.raises(SystemExit) as e:
        _api(monkeypatch, handler).get("urlausnartexti/1", with_key=True)
    assert caplog.records and KEY not in caplog.text and KEY not in str(e.value)
    assert e.value.__cause__ is None and e.value.__context__ is None


def test_only_one_fetch_at_a_time(tmp_path):
    with fu.only_one(tmp_path):
        with pytest.raises(SystemExit, match="already"):
            with fu.only_one(tmp_path):
                pass
    with fu.only_one(tmp_path):          # free again
        pass


def test_sync_fetches_only_what_is_missing_from_before_2017(monkeypatch, tmp_path):
    from scripts import sync_urlausnir as su

    def row(ident, number):
        no, year = number.split("/")
        return {"merkimidi_id": ident, "dagsetning": f"{year}-05-05", "malsnr": [number],
                "vefid2": f"Nefnd-{year}-{int(no.rpartition('-')[2]):03d}"}

    lists = {7611: [row(1, "4/1999"), row(2, "5/1999"), row(3, "1/2017")], 51563: [row(4, "8/2001"), row(5, "2/2020")],
             390343: [row(6, "65/2019"), row(7, "1/2020")],
             390346: [row(8, "L-7/2011")], 390345: [row(9, "M-6/2025")], 635: [row(10, "C-912/15")]}
    smaller = (316, 20344, 353398, 385496, 402921, 403031, 581)
    lists |= {body: [row(11, "1/2005")] if body == 316 else [row(12, "2/2005")] for body in smaller}
    for body in smaller[1:]:
        (tmp_path / str(body)).mkdir()
        (tmp_path / str(body) / "12.json").write_text("{}")
    (tmp_path / "7611").mkdir()
    (tmp_path / "7611/1.json").write_text("{}")
    asked = []

    def handler(request):
        asked.append(request.url.path.replace(KEY, "KEY"))
        listed = [rows for body, rows in lists.items() if f"urlausnalisti/{body}/" in request.url.path]
        return httpx.Response(200, json={"listi": listed[0]}) if listed else _text("Mál nr. 5/1999")

    su.fetch(_api(monkeypatch, handler), tmp_path)
    assert sorted(asked) == sorted([f"/api/urlausnalisti/{body}/" for body in (390343, 390345, 390346, 51563, 635, 7611, *smaller)] + [
        f"/api/urlausnartexti/{i}/key/KEY" for i in (10, 11, 2, 4, 6, 8, 9)])
