"""What the manual update from urlausnir.is fetches."""
from scripts import import_urlausnir_smaerri, sync_urlausnir

ROW = {"merkimidi_id": "1", "malsnr": ["1/2001"], "dagsetning": "2001-01-01", "tegund": "úrskurður", "vefid": "a-1", "vefid2": "a-1"}


def test_bodies_with_no_other_source_are_kept_up_to_date(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(sync_urlausnir, "fetch_list", lambda api, root, body: asked.append(body) or [ROW])
    monkeypatch.setattr(sync_urlausnir, "fetch_texts", lambda api, root, wanted: None)
    sync_urlausnir.fetch(None, tmp_path)
    alone = {b for b, t in import_urlausnir_smaerri.BODIES.items() if not t.compare}
    assert alone <= set(asked) and 7611 in asked and len(alone) == 7
    assert 9149 not in asked                                   # the ministries' rulings come from the ministries' own site
