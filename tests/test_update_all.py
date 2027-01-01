"""update_all.py logs must outlive a reboot: /tmp is wiped on restart, and the
logs are the only record of what an import run did."""
from pathlib import Path

import pytest

import engine.config.sources as sources_config


def test_logs_live_next_to_the_data_not_in_tmp():
    from scripts.update_all import _LOG_DIR
    assert _LOG_DIR == Path(sources_config.RAW_DIR).parent / "logs" / "update"
    assert not str(_LOG_DIR).startswith("/tmp")


def test_refuses_to_run_without_database_url(monkeypatch, tmp_path):
    """The database listens on 5433. A fallback URL without a port sent every
    import to 5432 — another Postgres, or none — instead of failing."""
    import scripts.update_all as ua

    calls = []
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(ua, "_LOG_DIR", tmp_path)
    monkeypatch.setattr(ua, "_run_script", lambda *a, **k: calls.append(a) or (True, 0.0))
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        ua.run_all()
    assert calls == []


# ── urlausnir.is runs only when it is asked for by name ──────────────────────

def _sources_run(monkeypatch, tmp_path, **options):
    import scripts.update_all as ua

    ran = []
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://localhost:1/none")
    monkeypatch.setattr(ua, "_LOG_DIR", tmp_path)
    monkeypatch.setattr(ua, "_run_script", lambda name, cmd, log: ran.append((name, Path(cmd[3]).name)) or (True, 0.0))
    ua.run_all(**options)
    return ran


@pytest.mark.parametrize("options", [{}, {"new_only": True}, {"skip": ["haestirettur"]}, {"only": ["nefndir"]}])
def test_the_regular_update_never_asks_urlausnir(monkeypatch, tmp_path, options):
    ran = _sources_run(monkeypatch, tmp_path, **options)
    assert "nefndir" in [n for n, _ in ran]
    assert "urlausnir" not in [n for n, _ in ran] and "sync_urlausnir.py" not in [s for _, s in ran]


def test_urlausnir_runs_when_named_and_the_search_is_refreshed_after_it(monkeypatch, tmp_path):
    ran = _sources_run(monkeypatch, tmp_path, only=["urlausnir"])
    assert ran[0] == ("urlausnir", "sync_urlausnir.py")
    assert [n for n, _ in ran[1:]] == ["case_type_refresh", "fts_refresh", "passages_refresh", "citations_refresh", "citations_relink",
                                     "pdf_cleanup"]


# ── The courts are read twelve months back, not to the first page we know ────

def _commands(monkeypatch, tmp_path, **options):
    import scripts.update_all as ua

    ran = {}
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://localhost:1/none")
    monkeypatch.setattr(ua, "_LOG_DIR", tmp_path)
    monkeypatch.setattr(ua, "_run_script", lambda name, cmd, log: ran.__setitem__(name, [Path(cmd[3]).name, *cmd[4:]]) or (True, 0.0))
    ua.run_all(**options)
    return ran


def test_the_weekly_update_reads_the_courts_twelve_months_back(monkeypatch, tmp_path):
    ran = _commands(monkeypatch, tmp_path, new_only=True)
    for court in ("landsrettur", "heradsdomstolar"):
        assert ran[court] == ["import_island_missing.py", "--source", court, "--days", "366"]
    assert ran["haestirettur"] == ["import_haestirettur.py", "--new-only"]


def test_the_full_update_still_imports_every_ruling_of_the_courts(monkeypatch, tmp_path):
    ran = _commands(monkeypatch, tmp_path, only=["landsrettur", "heradsdomstolar"])
    assert ran["landsrettur"] == ["import_landsrettur.py"] and ran["heradsdomstolar"] == ["import_heradsdomstolar.py"]


# ── The PDF an importer leaves in raw_api_data goes, once the disk has it ────

@pytest.mark.parametrize("options", [{}, {"new_only": True}, {"only": ["landsrettur"]}])
def test_the_pdf_bytes_are_cleared_from_the_database_last(monkeypatch, tmp_path, options):
    ran = _commands(monkeypatch, tmp_path, **options)
    assert list(ran)[-1] == "pdf_cleanup"
    assert ran["pdf_cleanup"] == ["migrate_pdfstring_to_disk.py"]


def test_the_pdf_cleanup_can_be_skipped(monkeypatch, tmp_path):
    ran = _commands(monkeypatch, tmp_path, only=["landsrettur"], skip=["pdf"])
    assert "pdf_cleanup" not in ran and "citations_relink" in ran


# ── Lagasafn is part of the regular update ───────────────────────────────────

@pytest.mark.parametrize("options", [{}, {"new_only": True}])
def test_lagasafn_is_synced_before_what_links_to_its_laws(monkeypatch, tmp_path, options):
    ran = _commands(monkeypatch, tmp_path, **options)
    assert ran["lagasafn"] == ["sync_lagasafn.py"]
    order = list(ran)
    assert order.index("lagasafn") < order.index("reglugerdir") < order.index("fts_refresh")
    assert order.index("lagasafn") < order.index("logskyringargogn")
