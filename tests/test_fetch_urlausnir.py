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
