# tests/test_import_timarit_import.py
"""Task 20: `import_timarit.py import`. A fake session (no DB) — the shape test_import_haestirettur uses — answers the
importer's queries by their SQL text; one test runs the whole import against the real schema inside a transaction that
is always rolled back. Fixtures are padded (R7/Task 9): every article page carries >= 50 characters, so it has a text
layer and docling OCR never runs; the one test without a text layer stubs the OCR callable."""
import argparse
import os
import uuid
from pathlib import Path

import fitz
import pytest
from sqlalchemy import exc as sa_exc, text
from sqlalchemy.ext.asyncio import create_async_engine

import engine.config.sources as sources_config
from engine.timarit.manifest import ArticleEntry, IssueManifest, load_manifest, manifest_sha256, save_manifest
from engine.timarit.splitter import sha256_bytes
from scripts import import_timarit as imp
from scripts.import_timarit import article_pdf_bytes, build_article_raw, import_manifest

_PAD = "Meginmál greinarinnar heldur áfram hér með nægum texta til að síðan hafi textalag."
SOURCE_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
ISSUE_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
DOC_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")
OTHER_ISSUE = uuid.UUID("44444444-4444-4444-4444-444444444444")


def _pdf(pages):
    d = fitz.open()
    for t in pages:
        page = d.new_page()
        if t:
            page.insert_text((72, 72), t, fontsize=11)
    return d.tobytes()


ISSUE = _pdf(["Kápa", "Efnisyfirlit",
              f"7\nJón Jónsson\nFyrsta greinin\nTexti fyrstu greinar sem er nógu langur.\n{_PAD}",
              f"8\nFramhald.\n{_PAD}",
              f"9\nAnna\nÖnnur\nTexti.\n{_PAD}"])


class _Res:
    def __init__(self, *, scalar=None, first=None, rows=()):
        self._scalar, self._first, self._rows = scalar, first, list(rows)

    def scalar_one_or_none(self):
        return self._scalar

    def scalar_one(self):
        return self._scalar

    def first(self):
        return self._first

    def all(self):
        return self._rows


class _Session:
    """Answers by SQL text and records every statement. `docs` are the source's stored documents as
    (external_id, journal_issue_id, verdict_filename)."""
    def __init__(self, *, issue_row=(ISSUE_ID, None), docs=()):
        self.statements = []
        self.committed = self.rolled_back = 0
        self.issue_row = issue_row
        self.docs = list(docs)

    async def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        self.statements.append((sql, params if params is not None else _bound(stmt)))
        if "FROM sources" in sql and "short_name" in sql:
            return _Res(scalar=SOURCE_ID)
        if "FROM journal_issues" in sql:
            return _Res(first=self.issue_row)
        if sql.startswith("INSERT INTO documents"):
            return _Res(scalar=DOC_ID)
        if sql.startswith("DELETE FROM documents"):       # --prune: what the WHERE clause would delete and return
            gone = [(eid, vf) for eid, jid, vf in self.docs
                    if jid == params["issue"] and eid in params["ids"]]
            self.docs = [d for d in self.docs if d[0] not in {eid for eid, _ in gone}]
            return _Res(rows=gone)
        if "FROM documents" in sql:
            return _Res(rows=self.docs)
        return _Res()

    async def flush(self):
        pass

    async def commit(self):
        self.committed += 1

    async def rollback(self):
        self.rolled_back += 1

    def upserts(self):
        return [(s, p) for s, p in self.statements if s.startswith("INSERT INTO documents")]

    def issue_updates(self):
        return [(s, p) for s, p in self.statements if s.startswith("UPDATE journal_issues")]


def _bound(stmt):
    """Bound values of a Core statement (the INSERT's column values), so tests can read what was upserted."""
    try:
        return stmt.compile().params
    except Exception:  # noqa: BLE001 — plain text() statements carry their params separately
        return None


@pytest.fixture
def raw_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(sources_config, "RAW_DIR", str(tmp_path / "raw"))
    monkeypatch.setattr(sources_config, "MARKDOWN_DIR", str(tmp_path / "markdown"))
    return tmp_path / "raw"


def _md_dir(raw_dir: Path) -> Path:
    return raw_dir.parent / "markdown"


def _manifest(tmp_path, name="2010_60_1.yaml", **over):
    p = tmp_path / "timarit_logfraedinga" / name
    base = dict(source="timarit_logfraedinga", year=2010, volume=60, issue="1",
                label="Tímarit lögfræðinga, 60. árg. 1. hefti (2010)", file="x/TL 2010_01.pdf",
                files=["x/TL 2010_01.pdf"], status="approved", pages=5)
    base.update(over)
    m = IssueManifest(**base)
    m.articles = [
        ArticleEntry(title="Fyrsta greinin", authors=["Jón Jónsson"], article_type="Fræðigrein", page_start=7, page_end=8,
                     pdf_pages=[2, 3], lang="is", provenance={"title": "toc"}, checks={"printed_page_match": True},
                     confidence=0.9),
        ArticleEntry(title="Önnur", authors=["Anna"], article_type="Fræðigrein", page_start=9, page_end=9, pdf_pages=[4, 4],
                     lang="is", checks={"printed_page_match": True}, confidence=0.9),
        ArticleEntry(title="Utan skjals", page_start=400, pdf_pages=None, confidence=0.1),
    ]
    save_manifest(m, p)
    return p, m


def _run(p, session, raw_dir, *, dry_run=False, read=lambda rel: ISSUE):
    return import_manifest(p, session=session, read_bytes=read, raw_dir=raw_dir, dry_run=dry_run, workers=1)


# --- the pieces ---------------------------------------------------------------------------------------------

def test_article_pdf_bytes_cuts_issue_or_reads_own_file():
    m = IssueManifest(source="timarit_logfraedinga", year=2010, volume=60, issue="1", label="L", file="issue.pdf")
    a = ArticleEntry(pdf_pages=[2, 3])
    assert fitz.open(stream=article_pdf_bytes(m, a, lambda rel: ISSUE), filetype="pdf").page_count == 2
    m2 = IssueManifest(source="ulfljotur", year=1947, volume=1, issue=None, label="L", file=None)
    own = _pdf([f"173\nTexti\n{_PAD}"])
    assert article_pdf_bytes(m2, ArticleEntry(source_file="173.pdf", pdf_pages=[0, 0]), lambda rel: own) == own
    with pytest.raises(ValueError):                         # neither an issue PDF nor a file of its own
        article_pdf_bytes(m2, ArticleEntry(pdf_pages=[0, 0]), lambda rel: own)


_SHARED = _pdf([f"3\nAlfa fyrri greinin\nrefur sjóbjörn sérhljóði\n{_PAD}", f"4\nAlfa framhald\nrefur sjóbjörn sérhljóði\n{_PAD}",
                f"5\nBeta síðari greinin\nsnæugla fjallalambið\n{_PAD}", f"6\nBeta framhald\nsnæugla fjallalambið\n{_PAD}"])


def _pages_of(data: bytes) -> list[str]:
    with fitz.open(stream=data, filetype="pdf") as d:
        return [p.get_text() for p in d]


def test_two_articles_sharing_an_own_file_each_get_only_their_pages():
    """Task 22e: an own file that holds more than one item (Úlfljótur 1957 187.pdf) is cut to pdf_pages."""
    m = IssueManifest(source="ulfljotur", year=1957, volume=11, issue=None, label="L", file=None)
    first = article_pdf_bytes(m, ArticleEntry(source_file="s.pdf", pdf_pages=[0, 1]), lambda rel: _SHARED)
    second = article_pdf_bytes(m, ArticleEntry(source_file="s.pdf", pdf_pages=[2, 3]), lambda rel: _SHARED)
    one, two = " ".join(_pages_of(first)), " ".join(_pages_of(second))
    assert len(_pages_of(first)) == 2 and len(_pages_of(second)) == 2
    assert "Alfa" in one and "sjóbjörn" in one and "Beta" not in one and "snæugla" not in one
    assert "Beta" in two and "snæugla" in two and "Alfa" not in two and "sjóbjörn" not in two


def test_pages_sharing_a_boundary_page_are_both_cut():
    m = IssueManifest(source="ulfljotur", year=1957, volume=11, issue=None, label="L", file=None)
    a = article_pdf_bytes(m, ArticleEntry(source_file="s.pdf", pdf_pages=[0, 2]), lambda rel: _SHARED)
    b = article_pdf_bytes(m, ArticleEntry(source_file="s.pdf", pdf_pages=[2, 3]), lambda rel: _SHARED)
    assert len(_pages_of(a)) == 3 and len(_pages_of(b)) == 2 and "Beta" in _pages_of(a)[2] and "Beta" in _pages_of(b)[0]


@pytest.mark.parametrize("pages", [None, [0, 3], [0, 9]])
def test_an_own_file_that_the_pages_cover_whole_is_copied_unchanged(pages):
    """pdf_pages None, [0, n-1] or running past the end: the bytes are the file's own (spec §4.5), sha256 equal."""
    m = IssueManifest(source="ulfljotur", year=1957, volume=11, issue=None, label="L", file=None)
    got = article_pdf_bytes(m, ArticleEntry(source_file="s.pdf", pdf_pages=pages), lambda rel: _SHARED)
    assert got == _SHARED and sha256_bytes(got) == sha256_bytes(_SHARED)


@pytest.mark.parametrize("pages", [[1, 3], [0, 2], [3, 3]])
def test_an_own_file_that_the_pages_do_not_cover_is_cut(pages):
    m = IssueManifest(source="ulfljotur", year=1957, volume=11, issue=None, label="L", file=None)
    got = article_pdf_bytes(m, ArticleEntry(source_file="s.pdf", pdf_pages=pages), lambda rel: _SHARED)
    assert got != _SHARED and len(_pages_of(got)) == pages[1] - pages[0] + 1


def test_a_page_range_outside_an_own_file_is_an_error():
    m = IssueManifest(source="ulfljotur", year=1957, volume=11, issue=None, label="L", file=None)
    with pytest.raises(ValueError):
        article_pdf_bytes(m, ArticleEntry(source_file="s.pdf", pdf_pages=[5, 6]), lambda rel: _SHARED)


def test_build_article_raw_matches_extractor_contract():
    from engine.timarit.extract import ExtractedText
    m = IssueManifest(source="timarit_logfraedinga", year=2010, volume=60, issue="1", label="L", file="x.pdf")
    a = ArticleEntry(title="T", authors=["A"], article_type="Fræðigrein", page_start=7, page_end=8, pdf_pages=[2, 3], lang="is",
                     provenance={"title": "toc"}, checks={"title_on_page": True}, confidence=0.9,
                     note="athugað af notanda", analysis_notes=["upphafsbls. staðfest"])
    raw = build_article_raw(m, a, ExtractedText("Texti", [{"char": 0, "pdf_page": 0, "printed": 7}], "embedded", 0.9), "x.pdf")
    for k in ("title", "authors", "article_type", "page_start", "page_end", "lang", "volume", "issue", "year", "date",
              "summary", "keywords", "pdf_text", "page_offsets", "source_filename", "pdf_pages", "provenance",
              "checks", "confidence", "leitir_record_id", "xlsx_row", "ocr_source", "date_precision"):
        assert k in raw, k
    assert raw["pdf_text"] == "Texti" and raw["year"] == 2010 and raw["date_precision"] == "year" and raw["ocr_source"] == "embedded"
    assert raw["note"] == "athugað af notanda" and raw["analysis_notes"] == ["upphafsbls. staðfest"]       # R33
    a.issue = "4"                                                                                          # R31
    assert build_article_raw(m, a, ExtractedText("T"), "x.pdf")["issue"] == "4"


@pytest.mark.parametrize("date, prov, precision", [
    ("2022-01-21", {"date": "page"}, "day"), ("2022-01-21", {}, "day"), ("2022-03-05", {"date": "user"}, "day"),
    ("2019-01-01", {"date": "user"}, "year"), ("2019-01-01", {"date": "page+user"}, "day"),     # R44
    ("2020-01-01", {"date": "pdf_metadata"}, "year"), (None, {}, "year")])
def test_build_article_raw_date_precision_is_day_only_for_a_date_that_was_printed(date, prov, precision):
    # Task 22d: a vefrit article with no printed date takes the year from the PDF's metadata (2020-01-01): "year"
    from engine.timarit.extract import ExtractedText
    m = IssueManifest(source="ulfljotur_vefrit", year=None, volume=None, issue=None, label="L", file=None)
    a = ArticleEntry(title="T", date=date, provenance=prov)
    raw = build_article_raw(m, a, ExtractedText("Texti"), "x.pdf")
    assert raw["date_precision"] == precision and raw["date"] == date


# --- Task 23e: two issues cut from one PDF that holds two volumes -----------------------------------------------

_TWO_VOLUMES = _pdf(["Kápa fyrra bindis", f"1\nGrein ársins 1971\nrefur sjóbjörn sérhljóði\n{_PAD}",
                     f"2\nrefur sjóbjörn sérhljóði\n{_PAD}", "Kápa síðara bindis",
                     f"1\nGrein ársins 1972\nsnæugla fjallalambið\n{_PAD}", f"2\nsnæugla fjallalambið\n{_PAD}"])


def _part(tmp_path, year, volume, window, pdf_pages):
    p = tmp_path / "timarit_logfraedinga" / f"{year}_x_x.yaml"
    m = IssueManifest(source="timarit_logfraedinga", year=year, volume=volume, issue=None,
                      label=f"Tímarit lögfræðinga, {volume}. árg. ({year})", file="x/TL 1971_1972.pdf",
                      files=["x/TL 1971_1972.pdf"], status="approved", pages=6, pdf_window=window,
                      sha256=sha256_bytes(_TWO_VOLUMES),
                      articles=[ArticleEntry(title=f"Grein ársins {year}", article_type="Fræðigrein", page_start=1,
                                             page_end=2, pdf_pages=pdf_pages, lang="is", provenance={"pages": "page"},
                                             checks={"printed_page_match": True}, confidence=0.9)])
    save_manifest(m, p)
    return p


async def test_the_two_parts_of_one_pdf_are_cut_from_their_own_pages_under_names_that_do_not_collide(tmp_path, raw_dir):
    """pdf_pages are pages of the whole file whatever the window (Task 23e): the cut and RAW work unchanged, and the
    parts' ids, file names and issue copies differ by year and volume."""
    read = lambda rel: _TWO_VOLUMES                                                             # noqa: E731
    s1 = _Session()
    assert (await _run(_part(tmp_path, 1971, 21, [0, 2], [1, 2]), s1, raw_dir, read=read))["imported"] == 1
    (_, row1), = s1.upserts()
    s2 = _Session(issue_row=(OTHER_ISSUE, None), docs=[(row1["external_id"], ISSUE_ID, row1["verdict_filename"])])
    counts = await _run(_part(tmp_path, 1972, 22, [3, 5], [4, 5]), s2, raw_dir, read=read)
    assert counts["imported"] == 1 and not counts.get("collision")
    (_, row2), = s2.upserts()
    assert (row1["external_id"], row2["external_id"]) == ("1971-21-x-1", "1972-22-x-1")
    assert (row1["verdict_filename"], row2["verdict_filename"]) == ("TL_21-x_1971_bls-1-2", "TL_22-x_1972_bls-1-2")
    one = _pages_of((raw_dir / "timarit_logfraedinga" / "TL_21-x_1971_bls-1-2.pdf").read_bytes())
    two = _pages_of((raw_dir / "timarit_logfraedinga" / "TL_22-x_1972_bls-1-2.pdf").read_bytes())
    assert len(one) == len(two) == 2 and "Grein ársins 1971" in one[0] and "sjóbjörn" in one[1]
    assert "Grein ársins 1972" in two[0] and "snæugla" in two[1]
    assert "snæugla" not in " ".join(one) and "sjóbjörn" not in " ".join(two)
    assert [o["printed"] for o in row2["page_offsets"]] == [1, 2]
    hefti = raw_dir / "timarit_logfraedinga" / "hefti"
    assert (hefti / "1971_21_x.pdf").read_bytes() == (hefti / "1972_22_x.pdf").read_bytes() == _TWO_VOLUMES


# --- import_manifest: the happy path ----------------------------------------------------------------------

async def test_import_writes_documents_pdfs_markdown_and_marks_imported(tmp_path, raw_dir):
    p, m = _manifest(tmp_path)
    session = _Session()
    counts = await _run(p, session, raw_dir)
    assert counts["imported"] == 2 and counts["skipped_no_pages"] == 1
    upserts = session.upserts()
    assert len(upserts) == 2 and all("journal_issue_id" in s and "page_offsets" in s and "volume" in s for s, _ in upserts)
    first = upserts[0][1]
    assert first["external_id"] == "2010-60-1-7" and first["journal_issue_id"] == ISSUE_ID and first["source_id"] == SOURCE_ID
    assert first["verdict_filename"] == "TL_60-1_2010_bls-7-8" and first["issue"] == "1" and first["volume"] == 60
    assert first["page_offsets"][0] == {"char": 0, "pdf_page": 0, "printed": 7}
    assert first["raw_api_data"]["source_filename"] == "x/TL 2010_01.pdf" and "pdf_text" not in first["raw_api_data"]
    assert (raw_dir / "timarit_logfraedinga" / "TL_60-1_2010_bls-7-8.pdf").exists()
    cut = fitz.open(raw_dir / "timarit_logfraedinga" / "TL_60-1_2010_bls-7-8.pdf")
    assert cut.page_count == 2 and "Fyrsta greinin" in cut[0].get_text()
    assert (raw_dir / "timarit_logfraedinga" / "hefti" / "2010_60_1.pdf").read_bytes() == ISSUE
    md = (_md_dir(raw_dir) / "timarit_logfraedinga" / "TL_60-1_2010_bls-7-8.md").read_text(encoding="utf-8")
    assert md.startswith("# Fyrsta greinin") and "<!-- bls. 7 -->" in md and "<!-- bls. 8 -->" in md
    out = load_manifest(p)
    assert out.status == "imported"
    assert any("ekki flutt inn" in n for n in out.articles[2].analysis_notes)            # the skipped article says why
    (sql, params), = session.issue_updates()
    assert "imported" in sql
    assert params["sha"] == manifest_sha256(p) and params["id"] == ISSUE_ID              # the saved file's hash
    assert params["fp"] == "raw/timarit_logfraedinga/hefti/2010_60_1.pdf"                 # relative to DATA_DIR
    assert params["s"] == sha256_bytes(ISSUE) and params["pc"] == 5


async def test_import_skips_imported_issue_with_unchanged_manifest(tmp_path, raw_dir):
    p, m = _manifest(tmp_path, status="imported")
    session = _Session(issue_row=(ISSUE_ID, manifest_sha256(p)))
    counts = await _run(p, session, raw_dir)
    assert counts == {"unchanged": 1} and not session.upserts() and not raw_dir.exists()


async def test_imported_issue_whose_manifest_changed_is_imported_again(tmp_path, raw_dir):
    p, m = _manifest(tmp_path, status="imported")
    session = _Session(issue_row=(ISSUE_ID, "an-older-version"))
    counts = await _run(p, session, raw_dir)
    assert counts["imported"] == 2 and len(session.upserts()) == 2


async def test_dry_run_writes_nothing(tmp_path, raw_dir, capsys):
    p, _ = _manifest(tmp_path)
    before = p.read_bytes()
    session = _Session()
    counts = await _run(p, session, raw_dir, dry_run=True)
    assert counts["imported"] == 2 and not raw_dir.exists() and not _md_dir(raw_dir).exists()
    assert not session.upserts() and not session.issue_updates() and session.committed == 0
    assert not [s for s, _ in session.statements if not s.startswith("SELECT")]          # reads only
    assert p.read_bytes() == before                                                       # manifest untouched
    out = capsys.readouterr().out
    assert "2010-60-1-7" in out and "TL_60-1_2010_bls-7-8" in out and "stafir" in out


# --- identity: duplicates in a manifest, collisions across manifests, file names ------------------------------

async def test_duplicate_ids_inside_a_manifest_become_two_documents(tmp_path, raw_dir):
    p, m = _manifest(tmp_path)
    m.articles[1].page_start = 7                       # same start page in the same issue: assign_external_ids → -2
    save_manifest(m, p)
    session = _Session()
    await _run(p, session, raw_dir)
    ids = [params["external_id"] for _, params in session.upserts()]
    assert ids == ["2010-60-1-7", "2010-60-1-7-2"]


async def test_cross_manifest_collision_is_not_overwritten(tmp_path, raw_dir):
    p, _ = _manifest(tmp_path)
    session = _Session(docs=[("2010-60-1-7", OTHER_ISSUE, "TL_60-1_2010_bls-7-8")])
    counts = await _run(p, session, raw_dir)
    assert counts["collision"] == 1 and counts["imported"] == 1
    assert [params["external_id"] for _, params in session.upserts()] == ["2010-60-1-9"]
    assert "auðkenni 2010-60-1-7 er þegar til í öðru hefti" in load_manifest(p).articles[0].analysis_notes
    assert not (raw_dir / "timarit_logfraedinga" / "TL_60-1_2010_bls-7-8.pdf").exists()   # the other issue's file stays


async def test_reimport_updates_own_rows_and_file_names_avoid_other_issues(tmp_path, raw_dir):
    p, _ = _manifest(tmp_path)
    session = _Session(docs=[("2010-60-1-7", ISSUE_ID, "TL_60-1_2010_bls-7-8"),      # this issue's own row: updated
                             ("1999-49-2-9", OTHER_ISSUE, "TL_60-1_2010_bls-9")])     # another issue holds this name
    counts = await _run(p, session, raw_dir)
    assert counts["imported"] == 2 and "collision" not in counts
    names = [params["verdict_filename"] for _, params in session.upserts()]
    assert names == ["TL_60-1_2010_bls-7-8", "TL_60-1_2010_bls-9_2"]


async def test_article_issue_is_carried_into_document_filename_and_citation(tmp_path, raw_dir):
    """R31: an Úlfljótur volume file (manifest issue None) whose article belongs to tbl. 4."""
    p = tmp_path / "ulfljotur" / "1947_1_x.yaml"
    m = IssueManifest(source="ulfljotur", year=1947, volume=1, issue=None, label="Úlfljótur, 1. árg. (1947)",
                      file="u/1947.pdf", files=["u/1947.pdf"], status="approved", pages=2)
    m.articles = [ArticleEntry(title="Um lögin", authors=["Ólafur Jóhannesson"], article_type="Fræðigrein", page_start=3,
                               page_end=4, issue="4", pdf_pages=[0, 1], checks={"printed_page_match": True}, confidence=0.9)]
    save_manifest(m, p)
    pdf = _pdf([f"3\nÓlafur Jóhannesson\nUm lögin\n{_PAD}", f"4\nFramhald.\n{_PAD}"])
    session = _Session()
    await _run(p, session, raw_dir, read=lambda rel: pdf)
    (_, params), = session.upserts()
    assert params["issue"] == "4" and params["external_id"] == "1947-1-4-3"
    assert params["verdict_filename"] == "Ulfljotur_1-4_1947_bls-3-4"
    md = (_md_dir(raw_dir) / "ulfljotur" / "Ulfljotur_1-4_1947_bls-3-4.md").read_text(encoding="utf-8")
    assert "Úlfljótur, 1. árg. 4. tbl. (1947), bls. 3–4" in md
    assert (raw_dir / "ulfljotur" / "hefti" / "1947_1_x.pdf").exists()


def _shared_manifest(tmp_path):
    """Two items in one own file (Úlfljótur 1957 187.pdf: an article and the item the user added after it)."""
    p = tmp_path / "ulfljotur" / "1957_11_x.yaml"
    m = IssueManifest(source="ulfljotur", year=1957, volume=11, issue=None, label="Úlfljótur, 11. árg. (1957)",
                      file=None, files=["u/187.pdf"], status="approved")
    m.articles = [
        ArticleEntry(title="Alfa fyrri greinin", authors=["Jón Jónsson"], article_type="Fræðigrein", page_start=3, page_end=4,
                     issue="1", pdf_pages=[0, 1], lang="is", source_file="u/187.pdf", checks={"printed_page_match": True},
                     confidence=0.9),
        ArticleEntry(title="Beta síðari greinin", authors=["Anna"], article_type="Fræðigrein", page_start=5, page_end=6,
                     issue="1", pdf_pages=[2, 3], lang="is", source_file="u/187.pdf", provenance={"pages": "user"},
                     checks={}, confidence=0.9),
    ]
    save_manifest(m, p)
    return p


async def test_items_sharing_an_own_file_are_imported_with_their_own_pages_only(tmp_path, raw_dir):
    """Task 22e: the RAW copy, the text and the page anchors of each item are those of its pdf_pages; the manifest
    still names the whole file as the source."""
    p = _shared_manifest(tmp_path)
    session = _Session()
    counts = await _run(p, session, raw_dir, read=lambda rel: _SHARED)
    assert counts["imported"] == 2
    (_, a), (_, b) = session.upserts()
    assert "Alfa" in a["body_text"] and "sjóbjörn" in a["body_text"] and "Beta" not in a["body_text"] and "snæugla" not in a["body_text"]
    assert "Beta" in b["body_text"] and "snæugla" in b["body_text"] and "Alfa" not in b["body_text"] and "sjóbjörn" not in b["body_text"]
    assert [o["pdf_page"] for o in a["page_offsets"]] == [0, 1] and [o["pdf_page"] for o in b["page_offsets"]] == [0, 1]
    assert [o["printed"] for o in a["page_offsets"]] == [3, 4]              # verified start: counted from page_start
    assert a["raw_api_data"]["source_filename"] == b["raw_api_data"]["source_filename"] == "u/187.pdf"
    assert a["raw_api_data"]["pdf_pages"] == [0, 1] and b["raw_api_data"]["pdf_pages"] == [2, 3]
    for params, mine, other in ((a, "Alfa", "Beta"), (b, "Beta", "Alfa")):
        pages = _pages_of((raw_dir / "ulfljotur" / f"{params['verdict_filename']}.pdf").read_bytes())
        assert len(pages) == 2 and all(mine in t for t in pages) and not any(other in t for t in pages)
        md = (_md_dir(raw_dir) / "ulfljotur" / f"{params['verdict_filename']}.md").read_text(encoding="utf-8")
        assert mine in md and other not in md


async def test_page_anchors_of_a_cut_own_file_count_from_the_cut_and_its_start_page(tmp_path, raw_dir):
    """A cut item whose start page was verified numbers its pages from its page_start, its pdf_page from the cut."""
    p = _shared_manifest(tmp_path)
    m = load_manifest(p)
    m.articles[1].checks = {"printed_page_match": True}
    save_manifest(m, p)
    session = _Session()
    await _run(p, session, raw_dir, read=lambda rel: _SHARED)
    (_, _), (_, b) = session.upserts()
    assert b["page_offsets"] == [{"char": 0, "pdf_page": 0, "printed": 5}, {"char": b["page_offsets"][1]["char"], "pdf_page": 1, "printed": 6}]
    md = (_md_dir(raw_dir) / "ulfljotur" / f"{b['verdict_filename']}.md").read_text(encoding="utf-8")
    assert "<!-- bls. 5 -->" in md and "<!-- bls. 6 -->" in md


async def test_the_dry_run_says_which_pages_of_the_file_each_item_gets(tmp_path, raw_dir, capsys):
    p = _shared_manifest(tmp_path)
    before = p.read_bytes()
    session = _Session()
    counts = await _run(p, session, raw_dir, dry_run=True, read=lambda rel: _SHARED)
    assert counts["imported"] == 2 and not raw_dir.exists() and p.read_bytes() == before and not session.upserts()
    lines = [ln for ln in capsys.readouterr().out.splitlines() if "stafir" in ln]
    assert len(lines) == 2
    assert "2 síður" in lines[0] and "úr 187.pdf, pdf-síður 1–2 af 4" in lines[0]
    assert "2 síður" in lines[1] and "úr 187.pdf, pdf-síður 3–4 af 4" in lines[1]


async def test_an_own_file_covered_whole_is_stored_unchanged(tmp_path, raw_dir, capsys):
    p = tmp_path / "ulfljotur" / "1947_1_x.yaml"
    m = IssueManifest(source="ulfljotur", year=1947, volume=1, issue=None, label="Úlfljótur, 1. árg. (1947)",
                      file=None, files=["u/173.pdf"], status="approved")
    m.articles = [ArticleEntry(title="Alfa fyrri greinin", authors=["Jón Jónsson"], article_type="Fræðigrein", page_start=3,
                               page_end=6, issue="1", pdf_pages=[0, 3], lang="is", source_file="u/173.pdf",
                               checks={"printed_page_match": True}, confidence=0.9)]
    save_manifest(m, p)
    session = _Session()
    await _run(p, session, raw_dir, dry_run=True, read=lambda rel: _SHARED)
    out = capsys.readouterr().out
    assert "4 síður" in out and "úr 173.pdf" not in out
    await _run(p, session, raw_dir, read=lambda rel: _SHARED)
    (_, params), = session.upserts()
    assert (raw_dir / "ulfljotur" / f"{params['verdict_filename']}.pdf").read_bytes() == _SHARED


# --- text ---------------------------------------------------------------------------------------------------

async def test_printed_start_is_passed_only_when_the_start_page_was_verified(tmp_path, raw_dir, monkeypatch):
    p, m = _manifest(tmp_path)
    m.articles[1].checks = {"printed_page_match": False}
    save_manifest(m, p)
    seen = []
    real = imp.extract_article

    def spy(pdf, **kw):
        seen.append(kw["printed_start"])
        assert kw["footnotes"] is True and kw["ocr_bin_threshold"] == imp.C.OCR_BIN_RATIO_THRESHOLD
        assert kw["ocr"] is imp._ocr
        return real(pdf, **kw)
    monkeypatch.setattr(imp, "extract_article", spy)
    await _run(p, _Session(), raw_dir)
    assert seen == [7, None]


@pytest.mark.parametrize("pages, check, start, expected", [
    ("page", False, 25, 25),            # R46: read from the printed page; the registry disagreed (R41 check False)
    ("user", None, 9, 9),               # R46: the user's number (added or corrected item, empty checks)
    ("page+user", None, 9, 9),
    ("filename+page", True, 12, 12),
    ("toc", False, 25, None),           # a registry number the page did not confirm
    ("leitir+toc", False, 25, None),
    ("filename", False, 4, None),
    (None, False, 25, None),
    ("xlsx", True, 41, 41),             # R17 (legacy): the registry number agrees with the printed one
    ("toc", True, 41, 41),
    ("page", False, None, None),        # no start page at all
    ("user", None, None, None),
])
def test_printed_start_of_follows_r17_and_r46(pages, check, start, expected):
    a = ArticleEntry(page_start=start, provenance={"pages": pages} if pages else {},
                     checks={} if check is None else {"printed_page_match": check})
    assert imp.printed_start_of(a) == expected


@pytest.mark.parametrize("prov, expected", [
    ({"page_start": "user"}, 23),                       # Lögrétta 2005 "Kröfugerð í málum gegn ríkinu" (2005-2-1-23)
    ({"page_start": "user", "pages": "toc"}, 23),       # the narrower key decides
    ({"page_start": "page+user", "pages": "llm"}, 23),
    ({"page_start": "toc", "pages": "page"}, None),
    ({"page_start": "llm"}, None),
])
def test_printed_start_of_reads_the_page_start_key_before_pages(prov, expected):
    """R46: provenance may name page_start alone (manifest._PROVENANCE_ALIASES; _carry_user_values honours it)."""
    a = ArticleEntry(page_start=23, provenance=prov, checks={"printed_page_match": False})
    assert imp.printed_start_of(a) == expected


async def test_page_read_and_user_start_pages_number_the_pages(tmp_path, raw_dir, monkeypatch):
    """R46: an article whose page_start was read from the page (the registry disagreed, so printed_page_match is False)
    and one the user added (provenance user, no checks) get printed page anchors from their page_start."""
    p, m = _manifest(tmp_path)
    m.articles[0].provenance, m.articles[0].checks = {"title": "toc", "pages": "page"}, {"printed_page_match": False}
    m.articles[1].provenance, m.articles[1].checks = {"pages": "user"}, {}
    save_manifest(m, p)
    seen = []
    real = imp.extract_article

    def spy(pdf, **kw):
        seen.append(kw["printed_start"])
        return real(pdf, **kw)
    monkeypatch.setattr(imp, "extract_article", spy)
    session = _Session()
    await _run(p, session, raw_dir)
    assert seen == [7, 9]
    (_, a), (_, b) = session.upserts()
    assert [o["printed"] for o in a["page_offsets"]] == [7, 8] and [o["printed"] for o in b["page_offsets"]] == [9]
    md = (_md_dir(raw_dir) / "timarit_logfraedinga" / "TL_60-1_2010_bls-9.md").read_text(encoding="utf-8")
    assert "<!-- bls. 9 -->" in md


async def test_an_item_the_user_added_to_a_shared_file_numbers_its_pages(tmp_path, raw_dir):
    """Task 22e's three user-added cut items (Juristforeningen 50 ára, Til laganema, Punktar frá Noregsferð) had no
    page anchors: a 2-page cut cannot be fitted by the article-local map. Their user page_start now numbers them."""
    p = _shared_manifest(tmp_path)
    session = _Session()
    await _run(p, session, raw_dir, read=lambda rel: _SHARED)
    (_, _), (_, b) = session.upserts()
    assert [o["printed"] for o in b["page_offsets"]] == [5, 6]


async def test_a_print_that_skips_a_number_is_noted_in_raw_api_data_not_in_the_manifest(tmp_path, raw_dir, capsys):
    """Task 22f fix round 1 (S&S 2008 Vol04): the page anchors follow the print, which skips a number after the first
    page; raw_api_data says so (page_note) and the dry run shows it. The manifest is not written for it."""
    p, m = _manifest(tmp_path)
    m.articles = [ArticleEntry(title="Fyrsta greinin", authors=["Jón Jónsson"], article_type="Fræðigrein", page_start=7,
                               page_end=11, pdf_pages=[0, 3], lang="is", provenance={"pages": "page"},
                               checks={"printed_page_match": False}, confidence=0.9)]
    save_manifest(m, p)
    skipping = _pdf([f"Fyrsta greinin\n{_PAD}\n7", f"Framhald.\n{_PAD}\n9", f"Meira.\n{_PAD}\n10", f"Lok.\n{_PAD}\n11"])
    await _run(p, _Session(), raw_dir, dry_run=True, read=lambda rel: skipping)
    assert "prentað blaðsíðutal sleppir bls. 8 (talið frá bls. 7)" in capsys.readouterr().out
    before_notes = list(load_manifest(p).articles[0].analysis_notes)
    session = _Session()
    await _run(p, session, raw_dir, read=lambda rel: skipping)
    (_, params), = session.upserts()
    assert [o["printed"] for o in params["page_offsets"]] == [7, 9, 10, 11]
    assert params["raw_api_data"]["page_note"] == "prentað blaðsíðutal sleppir bls. 8 (talið frá bls. 7)"
    md = (_md_dir(raw_dir) / "timarit_logfraedinga" / f"{params['verdict_filename']}.md").read_text(encoding="utf-8")
    assert "<!-- bls. 7 -->" in md and "<!-- bls. 9 -->" in md and "<!-- bls. 8 -->" not in md   # from page_offsets
    assert load_manifest(p).articles[0].analysis_notes == before_notes
    plain, _ = _manifest(tmp_path / "plain")
    session = _Session()
    await _run(plain, session, raw_dir)                                    # a print without a gap: no page_note
    assert all("page_note" not in prm["raw_api_data"] for _, prm in session.upserts())


async def test_an_article_without_text_is_not_imported(tmp_path, raw_dir, monkeypatch):
    """R19: no text layer and no OCR text → ocr_source "none" → the article fails, no empty document."""
    p, m = _manifest(tmp_path)
    issue = _pdf(["Kápa", "Efnisyfirlit", "", "", f"9\nAnna\nÖnnur\nTexti.\n{_PAD}"])   # article 1's pages are scans
    calls = []
    monkeypatch.setattr(imp, "_ocr", lambda b: calls.append(len(b)))                      # never the real docling
    counts = await _run(p, _Session(), raw_dir, read=lambda rel: issue)
    assert counts["no_text"] == 1 and counts["imported"] == 1 and len(calls) == 1
    assert "enginn texti — þarf OCR" in load_manifest(p).articles[0].analysis_notes


async def test_import_notes_are_replaced_on_the_next_import(tmp_path, raw_dir):
    p, m = _manifest(tmp_path)
    m.articles[0].analysis_notes = ["enginn texti — þarf OCR", "upphafsbls. staðfest"]
    save_manifest(m, p)
    await _run(p, _Session(), raw_dir)
    assert load_manifest(p).articles[0].analysis_notes == ["upphafsbls. staðfest"]


async def test_a_bad_page_range_fails_that_article_only(tmp_path, raw_dir):
    p, m = _manifest(tmp_path)
    m.articles[0].pdf_pages = [40, 41]                                                     # beyond the 5-page PDF
    save_manifest(m, p)
    counts = await _run(p, _Session(), raw_dir)
    assert counts["failed"] == 1 and counts["imported"] == 1
    assert any(n.startswith("innflutningur mistókst") for n in load_manifest(p).articles[0].analysis_notes)


async def test_an_issue_with_nothing_imported_fails(tmp_path, raw_dir, monkeypatch):
    p, m = _manifest(tmp_path)
    monkeypatch.setattr(imp, "_ocr", lambda b: None)
    blank = _pdf(["", "", "", "", ""])
    session = _Session()
    counts = await _run(p, session, raw_dir, read=lambda rel: blank)
    assert counts.get("imported", 0) == 0 and counts["no_text"] == 2
    out = load_manifest(p)
    assert out.status == "failed" and "engin grein" in out.error
    (sql, params), = session.issue_updates()
    assert "failed" in sql and params["error"] == out.error
    assert not (raw_dir / "timarit_logfraedinga" / "hefti").exists()


@pytest.mark.parametrize("dry_run", [False, True])
async def test_a_reimport_that_imports_nothing_keeps_the_issue_imported(tmp_path, raw_dir, monkeypatch, capsys, dry_run):
    """Task 22f fix round 1: the rows of the earlier import stay in the database, so the issue stays `imported` (a
    `failed` issue is never looked at again by import or --reimport); the error says what went wrong."""
    p, _ = _manifest(tmp_path, status="imported")
    before = p.read_bytes()
    monkeypatch.setattr(imp, "_ocr", lambda b: None)
    blank = _pdf(["", "", "", "", ""])
    session = _Session(issue_row=(ISSUE_ID, manifest_sha256(p)), docs=[("2010-60-1-7", ISSUE_ID, "TL_60-1_2010_bls-7-8"),
                                                                       ("2010-60-1-9", ISSUE_ID, "TL_60-1_2010_bls-9")])
    counts = await imp.import_manifest(p, session=session, read_bytes=lambda rel: blank, raw_dir=raw_dir,
                                       dry_run=dry_run, workers=1, reimport=True)
    assert counts.get("imported", 0) == 0 and counts["reimport_failed"] == 1 and "failed_issue" not in counts
    if dry_run:
        assert p.read_bytes() == before and not session.issue_updates()
        assert "heftið héldi stöðunni imported" in capsys.readouterr().out
        return
    out = load_manifest(p)
    assert out.status == "imported" and "engin grein" in out.error
    (sql, params), = session.issue_updates()
    assert "'failed'" not in sql and "status" not in sql and params["error"] == out.error
    assert "manifest_sha256" not in sql and "sha" not in params   # the stored hash stays (Task 23a): see below
    assert not raw_dir.exists()


async def test_a_reimport_that_raises_keeps_the_issue_imported(tmp_path, raw_dir, monkeypatch):
    good, _ = _repo(tmp_path, monkeypatch)
    m = load_manifest(good)
    m.status, m.file, m.files = "imported", "x/missing.pdf", ["x/missing.pdf"]
    save_manifest(m, good)
    session = _Ctx(issue_row=(ISSUE_ID, manifest_sha256(good)))
    counts, raised = await imp._import_one(good, session, _args(reimport=True), None)
    assert raised and counts == {"reimport_failed": 1}
    out = load_manifest(good)
    assert out.status == "imported" and out.error.startswith("innflutningur: FileNotFoundError")
    updates = [(sql, prm) for sql, prm in session.statements if sql.startswith("UPDATE journal_issues")]
    assert updates and all("'failed'" not in sql for sql, _ in updates) and updates[-1][1]["error"] == out.error
    assert all("manifest_sha256" not in sql for sql, _ in updates)


class _Tracking(_Session):
    """Keeps journal_issues.manifest_sha256 the way the UPDATEs set it, so that the next import sees what the last one
    recorded (the plain `_Session` keeps the row it was given)."""
    async def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        res = await super().execute(stmt, params)
        if sql.startswith("UPDATE journal_issues") and "manifest_sha256" in sql and params and params.get("sha"):
            self.issue_row = (self.issue_row[0], params["sha"])
        return res


_STORED = [("2010-60-1-7", ISSUE_ID, "TL_60-1_2010_bls-7-8"), ("2010-60-1-9", ISSUE_ID, "TL_60-1_2010_bls-9")]


async def test_a_failed_import_of_an_edited_manifest_is_retried_by_the_next_plain_import(tmp_path, raw_dir, monkeypatch):
    """Task 23a: the user edited an imported manifest and the plain import failed. The rows are still the old ones, so
    the stored manifest_sha256 must stay the old one: the next plain import then sees a manifest that differs from the
    stored version and tries again, instead of calling the issue `unchanged` (the edit would land only with --reimport)."""
    p, m = _manifest(tmp_path, status="imported")
    stored = manifest_sha256(p)                                    # what the earlier import recorded
    m.articles[0].title = "Fyrsta greinin, leiðrétt"               # the user's edit
    save_manifest(m, p)
    assert manifest_sha256(p) != stored
    monkeypatch.setattr(imp, "_ocr", lambda b: None)
    session = _Tracking(issue_row=(ISSUE_ID, stored), docs=_STORED)
    counts = await _run(p, session, raw_dir, read=lambda rel: _pdf(["", "", "", "", ""]))     # a plain import, no scan text
    assert counts["reimport_failed"] == 1 and counts.get("imported", 0) == 0
    out = load_manifest(p)
    assert out.status == "imported" and "engin grein" in out.error                           # the error is recorded
    (sql, params), = session.issue_updates()
    assert params["error"] == out.error and "manifest_sha256" not in sql
    assert session.issue_row[1] == stored                                                     # the old hash
    counts = await _run(p, session, raw_dir)                       # the next plain import (the scan is readable now)
    assert counts["imported"] == 2 and counts["reimported"] == 1 and "unchanged" not in counts
    assert load_manifest(p).error is None and session.issue_row[1] == manifest_sha256(p)     # success records the new hash


async def test_a_failed_reimport_of_an_unchanged_manifest_keeps_the_issue_imported_and_the_old_hash(tmp_path, raw_dir,
                                                                                                    monkeypatch):
    p, _ = _manifest(tmp_path, status="imported")
    stored = manifest_sha256(p)
    monkeypatch.setattr(imp, "_ocr", lambda b: None)
    session = _Tracking(issue_row=(ISSUE_ID, stored), docs=_STORED)
    counts = await imp.import_manifest(p, session=session, read_bytes=lambda rel: _pdf(["", "", "", "", ""]),
                                       raw_dir=raw_dir, dry_run=False, workers=1, reimport=True)
    assert counts["reimport_failed"] == 1 and "failed_issue" not in counts
    assert load_manifest(p).status == "imported" and session.issue_row[1] == stored
    (sql, params), = session.issue_updates()
    assert "manifest_sha256" not in sql and "'failed'" not in sql and "error" in params


async def test_an_edited_manifest_whose_import_raises_is_retried_by_the_next_plain_import(tmp_path, raw_dir, monkeypatch):
    good, _ = _repo(tmp_path, monkeypatch)
    m = load_manifest(good)
    m.status = "imported"
    save_manifest(m, good)
    stored = manifest_sha256(good)
    m.file, m.files = "x/missing.pdf", ["x/missing.pdf"]            # the edit: the import cannot read this file
    save_manifest(m, good)
    session = _Tracking(issue_row=(ISSUE_ID, stored), docs=_STORED)
    counts, raised = await imp._import_one(good, session, _args(), None)                     # a plain import
    assert raised and counts == {"reimport_failed": 1}
    assert load_manifest(good).status == "imported" and session.issue_row[1] == stored
    m = load_manifest(good)
    m.file, m.files = "x/TL 2010_01.pdf", ["x/TL 2010_01.pdf"]     # the user fixes it
    save_manifest(m, good)
    counts, raised = await imp._import_one(good, session, _args(), None)
    assert not raised and counts["imported"] == 2 and counts["reimported"] == 1 and "unchanged" not in counts


# --- Task 23a: status ---------------------------------------------------------------------------------------------

class _StatusSession:
    """Answers the three queries of `status` by their SQL text."""
    def __init__(self, groups=(), failed=(), imported_with_error=()):
        self.groups, self.failed, self.imported = list(groups), list(failed), list(imported_with_error)
        self.sql = []

    async def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        self.sql.append(sql)
        if "GROUP BY" in sql:
            return _Res(rows=self.groups)
        if "status = 'failed'" in sql:
            return _Res(rows=self.failed)
        if "status = 'imported'" in sql:
            return _Res(rows=self.imported)
        raise AssertionError(sql)


async def test_status_lists_errors_of_imported_issues_under_their_own_heading():
    session = _StatusSession(
        groups=[("logbru", "imported", 3), ("ulfljotur", "failed", 1)],
        failed=[("Úlfljótur 1947", "FileNotFoundError: x")],
        imported_with_error=[("Lögbrú 2013", "innflutningur: 1 grein ekki inn (enginn texti 1)")])
    lines = await imp._status_lines(session)
    assert "Innflutt hefti með villu" in "\n".join(lines)
    at = next(i for i, ln in enumerate(lines) if "Innflutt hefti með villu" in ln)
    assert lines[at + 1:] == ["  ! Lögbrú 2013: innflutningur: 1 grein ekki inn (enginn texti 1)"]
    assert "  ✗ Úlfljótur 1947: FileNotFoundError: x" in lines[:at]                  # the failed ones stay as they were
    assert any("status = 'imported'" in q and "error" in q for q in session.sql)


async def test_status_without_errors_on_imported_issues_has_no_such_heading():
    lines = await imp._status_lines(_StatusSession(groups=[("logbru", "imported", 3)]))
    assert lines == [f"{'logbru':28s} {'imported':9s} {3:5d}"]


# --- guards ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("over,key", [
    ({"status": "review"}, "not_approved"),
    ({"error": imp._CHANGED_AFTER_APPROVAL}, "source_changed"),
    ({"error": "frumskjal breyttist eftir samþykkt — yfirfarðu og greindu aftur; fleiri en eitt heftisskjal"},
     "source_changed"),
    ({"error": imp._DISCOVERY_ERROR + " fyrir sama hefti: a.pdf; b.pdf"}, "discovery_error"),
    ({"pages": None}, "not_analysed"),
])
async def test_guarded_manifests_are_not_imported(tmp_path, raw_dir, over, key):
    p, _ = _manifest(tmp_path, **over)
    before = p.read_bytes()
    session = _Session()
    assert await _run(p, session, raw_dir) == {key: 1}
    assert not session.upserts() and not raw_dir.exists() and p.read_bytes() == before


async def test_an_issue_pdf_that_changed_since_analysis_is_not_imported(tmp_path, raw_dir):
    p, _ = _manifest(tmp_path, sha256="0" * 64)
    session = _Session()
    assert await _run(p, session, raw_dir) == {"source_changed": 1}
    assert not session.upserts() and not raw_dir.exists()


# --- the upsert -------------------------------------------------------------------------------------------------

async def test_upsert_resets_passage_hash_and_returns_the_stored_id(tmp_path, raw_dir):
    from engine.database.models import Document
    session = _Session()
    doc = Document(id=uuid.uuid4(), source_id=SOURCE_ID, external_id="e", case_number="T", page_offsets=[], lang="is")
    assert await imp._upsert_doc(session, doc) == DOC_ID
    (sql, _), = session.upserts()
    assert "ON CONFLICT ON CONSTRAINT uq_doc_source_external" in sql
    set_clause = sql.split("DO UPDATE SET", 1)[1]
    assert "passage_hash" in set_clause and "page_offsets" in set_clause and "journal_issue_id" in set_clause
    assert "RETURNING documents.id" in sql


# --- workers ------------------------------------------------------------------------------------------------------

async def test_workers_run_in_a_process_pool(tmp_path, raw_dir):
    p, _ = _manifest(tmp_path)
    session = _Session()
    counts = await import_manifest(p, session=session, read_bytes=lambda rel: ISSUE, raw_dir=raw_dir, dry_run=False,
                                   workers=2)
    assert counts["imported"] == 2
    assert [params["external_id"] for _, params in session.upserts()] == ["2010-60-1-7", "2010-60-1-9"]   # article order


# --- cmd_import --------------------------------------------------------------------------------------------------

def _args(**kw):
    base = dict(source=None, issue=None, limit=None, dry_run=False, workers=1, command="import", prune=False,
                reimport=False)
    base.update(kw)
    return argparse.Namespace(**base)


def _repo(tmp_path, monkeypatch):
    drop, repo = tmp_path / "drop", tmp_path / "repo"
    (drop / "x").mkdir(parents=True)
    (drop / "x" / "TL 2010_01.pdf").write_bytes(ISSUE)
    monkeypatch.setattr(imp, "DROP", drop)
    monkeypatch.setattr(imp, "REPO", repo)
    root = repo / imp.C.MANIFEST_ROOT
    good, _ = _manifest(root)
    bad, _ = _manifest(root, "2010_60_2.yaml", issue="2", file="x/missing.pdf", files=["x/missing.pdf"])
    return good, bad


async def test_cmd_import_commits_per_manifest_and_isolates_a_failing_issue(tmp_path, raw_dir, monkeypatch, capsys):
    good, bad = _repo(tmp_path, monkeypatch)
    sessions = []

    class _Ctx(_Session):
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    async def init_db(*a, **k):
        pass

    async def dispose_db():
        pass
    monkeypatch.setattr(imp._db, "init_db", init_db)
    monkeypatch.setattr(imp._db, "dispose_db", dispose_db)
    monkeypatch.setattr(imp._db, "AsyncSessionLocal", lambda: sessions.append(_Ctx()) or sessions[-1])
    monkeypatch.setattr(sources_config, "RAW_DIR", str(raw_dir))
    await imp.cmd_import(_args())
    s, = sessions
    assert s.committed == 2 and s.rolled_back == 1                 # good: commit; bad: rollback, then its failure committed
    assert load_manifest(good).status == "imported"
    out = load_manifest(bad)
    assert out.status == "failed" and out.error.startswith("innflutningur: FileNotFoundError")
    failed = [params for sql, params in s.statements if sql.startswith("UPDATE journal_issues") and "failed" in sql]
    assert failed and failed[-1]["error"] == out.error
    assert "import:" in capsys.readouterr().out


async def test_cmd_import_dry_run_commits_nothing(tmp_path, raw_dir, monkeypatch, capsys):
    good, bad = _repo(tmp_path, monkeypatch)
    before = {q: q.read_bytes() for q in (good, bad)}
    sessions = []

    class _Ctx(_Session):
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    async def noop(*a, **k):
        pass
    monkeypatch.setattr(imp._db, "init_db", noop)
    monkeypatch.setattr(imp._db, "dispose_db", noop)
    monkeypatch.setattr(imp._db, "AsyncSessionLocal", lambda: sessions.append(_Ctx()) or sessions[-1])
    await imp.cmd_import(_args(dry_run=True))
    s, = sessions
    assert s.committed == 0 and not [q for q, _ in s.statements if not q.startswith("SELECT")]
    assert {q: q.read_bytes() for q in (good, bad)} == before and not raw_dir.exists()
    assert "Þurrkeyrsla" in capsys.readouterr().out


def test_limit_counts_manifests_import_would_act_on(tmp_path, monkeypatch):
    monkeypatch.setattr(imp, "REPO", tmp_path)
    root = tmp_path / imp.C.MANIFEST_ROOT
    for stem, status in (("2010_x_1", "review"), ("2010_x_2", "approved"), ("2010_x_3", "imported")):
        save_manifest(IssueManifest(source="timarit_logfraedinga", year=2010, volume=None, issue=stem[-1], label="L",
                                    status=status), root / "timarit_logfraedinga" / f"{stem}.yaml")
    assert [p.stem for p in imp._select_manifests(_args(limit=2))] == ["2010_x_2", "2010_x_3"]
    assert [p.stem for p in imp._select_manifests(_args(limit=2, command="analyze"))] == ["2010_x_1"]


# --- hardening: files after the database work, a durable partial signal, environment errors stop the run ----------

class _Ctx(_Session):
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _fake_db(monkeypatch, factory=_Ctx):
    sessions = []

    async def noop(*a, **k):
        pass
    monkeypatch.setattr(imp._db, "init_db", noop)
    monkeypatch.setattr(imp._db, "dispose_db", noop)
    monkeypatch.setattr(imp._db, "AsyncSessionLocal", lambda: sessions.append(factory()) or sessions[-1])
    return sessions


def _written(raw_dir):
    """Every file under RAW and MARKDOWN, relative to their common parent."""
    return sorted(str(q.relative_to(raw_dir.parent)) for d in (raw_dir, _md_dir(raw_dir)) if d.exists()
                  for q in d.rglob("*") if q.is_file())


@pytest.mark.parametrize("fail_on,after", [("INSERT INTO documents", 1), ("UPDATE journal_issues", 0)])
async def test_a_database_failure_inside_a_manifest_leaves_no_files(tmp_path, raw_dir, fail_on, after):
    p, _ = _manifest(tmp_path)

    class Failing(_Session):
        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            if sql.startswith(fail_on) and sum(s.startswith(fail_on) for s, _ in self.statements) == after:
                raise RuntimeError("duplicate key value violates unique constraint")
            return await super().execute(stmt, params)
    with pytest.raises(RuntimeError):
        await _run(p, Failing(), raw_dir)
    assert _written(raw_dir) == []


async def test_a_failed_commit_removes_the_manifests_files_and_restores_older_ones(tmp_path, raw_dir, monkeypatch):
    good, _ = _repo(tmp_path, monkeypatch)
    older = _md_dir(raw_dir) / "timarit_logfraedinga" / "TL_60-1_2010_bls-7-8.md"
    older.parent.mkdir(parents=True)
    older.write_text("eldri útgáfa", encoding="utf-8")

    class CommitFails(_Ctx):
        async def commit(self):
            self.committed += 1
            if self.committed == 1:
                raise RuntimeError("could not serialize access due to concurrent update")
    counts, raised = await imp._import_one(good, CommitFails(), _args(), None)
    assert raised and counts == {"failed_issue": 1}
    assert _written(raw_dir) == ["markdown/timarit_logfraedinga/TL_60-1_2010_bls-7-8.md"]
    assert older.read_text(encoding="utf-8") == "eldri útgáfa"
    assert load_manifest(good).status == "failed"


def test_import_summary_counts_what_did_not_reach_the_database():
    assert imp._import_summary({"imported": 3, "no_text": 1, "collision": 1, "skipped_no_pages": 2}, ["2010-60-1-5"]) == (
        "innflutningur: 2 greinar fluttar ekki inn (enginn texti 1, árekstur 1); úreltar færslur: 2010-60-1-5"
        " — sjá analysis_notes")
    assert imp._import_summary({"imported": 30, "failed": 21}, []) == (
        "innflutningur: 21 grein flutt ekki inn (villa 21) — sjá analysis_notes")
    assert imp._import_summary({"imported": 2, "skipped_no_pages": 1}, []) is None       # approved as such
    assert imp._import_summary({"imported": 2}, ["a", "b"]) == "innflutningur: úreltar færslur: a, b"
    assert imp._import_summary({"no_text": 2, "skipped_no_pages": 1}, []) == (
        "innflutningur: engin grein var flutt inn (enginn texti 2, engar síður 1) — sjá analysis_notes")


async def test_a_partial_import_says_so_in_error_and_a_clean_one_clears_it(tmp_path, raw_dir, capsys):
    p, m = _manifest(tmp_path, error="athugasemd greiningar")
    session = _Session(docs=[("2010-60-1-7", OTHER_ISSUE, "TL_60-1_2010_bls-7-8"),      # collision
                             ("2010-60-1-5", ISSUE_ID, "TL_60-1_2010_bls-5")])           # no longer in the manifest
    await _run(p, session, raw_dir)
    out = load_manifest(p)
    summary = "innflutningur: 1 grein flutt ekki inn (árekstur 1); úreltar færslur: 2010-60-1-5 — sjá analysis_notes"
    assert out.status == "imported" and out.error == "athugasemd greiningar | " + summary
    (_, params), = session.issue_updates()
    assert params["error"] == out.error
    session = _Session(docs=[("2010-60-1-7", OTHER_ISSUE, "TL_60-1_2010_bls-7-8")])
    await _run(p, session, raw_dir, dry_run=True)
    assert "→ innflutningur: 1 grein flutt ekki inn (árekstur 1) — sjá analysis_notes" in capsys.readouterr().out
    session = _Session()                                                                 # the collision resolved
    await _run(p, session, raw_dir)
    assert load_manifest(p).error == "athugasemd greiningar"
    assert session.issue_updates()[0][1]["error"] == "athugasemd greiningar"


async def test_raw_inside_the_archive_stops_the_run_before_anything(tmp_path, raw_dir, monkeypatch):
    good, bad = _repo(tmp_path, monkeypatch)
    before = {q: q.read_bytes() for q in (good, bad)}
    monkeypatch.setattr(sources_config, "RAW_DIR", str(tmp_path / "drop" / "raw"))

    async def no_db(*a, **k):
        raise AssertionError("no database work expected")
    monkeypatch.setattr(imp._db, "init_db", no_db)
    with pytest.raises(SystemExit, match="safninu"):
        await imp.cmd_import(_args())
    assert {q: q.read_bytes() for q in (good, bad)} == before
    with pytest.raises(SystemExit, match="safninu"):                 # import_manifest itself refuses it too
        await _run(good, _Session(), tmp_path / "drop" / "raw")


@pytest.mark.parametrize("error", [
    sa_exc.OperationalError("INSERT", {}, Exception("server closed the connection unexpectedly")),
    sa_exc.InterfaceError("INSERT", {}, Exception("connection is closed")),
    sa_exc.DBAPIError("INSERT", {}, Exception("connection was closed in the middle of operation"),
                      connection_invalidated=True),
    ConnectionResetError(54, "Connection reset by peer"),
])
async def test_a_lost_database_connection_stops_the_run_without_failing_manifests(tmp_path, raw_dir, monkeypatch,
                                                                                    capsys, error):
    good, bad = _repo(tmp_path, monkeypatch)
    before = {q: q.read_bytes() for q in (good, bad)}

    class Lost(_Ctx):
        async def execute(self, stmt, params=None):
            if str(stmt).startswith("INSERT INTO documents"):
                raise error
            return await super().execute(stmt, params)
    sessions = _fake_db(monkeypatch, Lost)
    with pytest.raises(SystemExit, match="gagnagrunn"):
        await imp.cmd_import(_args())
    assert {q: q.read_bytes() for q in (good, bad)} == before                     # no manifest marked failed
    assert not [s for s, _ in sessions[0].statements if s.startswith("UPDATE")]
    assert _written(raw_dir) == [] and "import:" in capsys.readouterr().out       # the summary is still printed


async def test_a_database_that_stops_answering_stops_the_run(tmp_path, raw_dir, monkeypatch):
    """A plain OSError says nothing by its type; the SELECT 1 that fails after it does."""
    good, bad = _repo(tmp_path, monkeypatch)
    before = {q: q.read_bytes() for q in (good, bad)}

    class Down(_Ctx):
        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            if sql.startswith("INSERT INTO documents") or sql == "SELECT 1":
                raise OSError("Multiple exceptions: [Errno 61] Connect call failed ('127.0.0.1', 5433)")
            return await super().execute(stmt, params)
    _fake_db(monkeypatch, Down)
    with pytest.raises(SystemExit, match="gagnagrunn"):
        await imp.cmd_import(_args())
    assert {q: q.read_bytes() for q in (good, bad)} == before


def _row_of_manifests(tmp_path, monkeypatch, pattern):
    """One manifest per letter of `pattern`, in order: g = its PDF exists, b = its PDF is missing."""
    drop, repo = tmp_path / "drop", tmp_path / "repo"
    (drop / "x").mkdir(parents=True)
    (drop / "x" / "TL 2010_01.pdf").write_bytes(ISSUE)
    monkeypatch.setattr(imp, "DROP", drop)
    monkeypatch.setattr(imp, "REPO", repo)
    paths = []
    for i, kind in enumerate(pattern, start=1):
        f = "x/TL 2010_01.pdf" if kind == "g" else f"x/missing_{i}.pdf"
        p, _ = _manifest(repo / imp.C.MANIFEST_ROOT, f"2010_60_{i:02d}.yaml", issue=f"{i:02d}", file=f, files=[f])
        paths.append(p)
    return paths


async def test_five_failed_issues_in_a_row_stop_the_run(tmp_path, raw_dir, monkeypatch, capsys):
    paths = _row_of_manifests(tmp_path, monkeypatch, "bbbbbb")
    _fake_db(monkeypatch)
    with pytest.raises(SystemExit, match="5 hefti í röð"):
        await imp.cmd_import(_args())
    assert [load_manifest(p).status for p in paths] == ["failed"] * 5 + ["approved"]
    assert "import: 5 af 6 hefti" in capsys.readouterr().out


async def test_a_success_resets_the_count_of_failures_in_a_row(tmp_path, raw_dir, monkeypatch):
    paths = _row_of_manifests(tmp_path, monkeypatch, "bbbbgbbbb")
    _fake_db(monkeypatch)
    await imp.cmd_import(_args())
    assert [load_manifest(p).status for p in paths] == ["failed"] * 4 + ["imported"] + ["failed"] * 4


# --- Task 20a: --prune and the lost commit reply ------------------------------------------------------------------

STALE = ("2010-60-1-5", ISSUE_ID, "TL_60-1_2010_bls-5")          # this issue's row; the manifest no longer has the id


def _touch(raw_dir: Path, vf: str) -> tuple[Path, Path]:
    """The derived files of a row (markdown and article PDF), as an earlier import left them."""
    md = _md_dir(raw_dir) / "timarit_logfraedinga" / f"{vf}.md"
    pdf = raw_dir / "timarit_logfraedinga" / f"{vf}.pdf"
    for q in (md, pdf):
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_bytes(b"old")
    return md, pdf


def _deletes(session):
    return [(s, p) for s, p in session.statements if s.startswith("DELETE FROM documents")]


async def _prune(p, session, raw_dir, *, dry_run=False, read=lambda rel: ISSUE):
    files = imp._FileLog()
    counts = await import_manifest(p, session=session, read_bytes=read, raw_dir=raw_dir, dry_run=dry_run, workers=1,
                                   prune=True, files=files)
    return counts, files


async def test_prune_deletes_only_this_issues_ids_the_manifest_no_longer_has(tmp_path, raw_dir):
    p, _ = _manifest(tmp_path)
    other = ("2010-60-2-3", OTHER_ISSUE, "TL_60-2_2010_bls-3")               # another issue's row
    session = _Session(docs=[("2010-60-1-7", ISSUE_ID, "TL_60-1_2010_bls-7-8"), STALE, other])
    stale_files, other_files = _touch(raw_dir, STALE[2]), _touch(raw_dir, other[2])
    counts, files = await _prune(p, session, raw_dir)
    assert counts["pruned"] == 1 and counts["imported"] == 2 and "orphaned" not in counts
    (sql, params), = _deletes(session)
    assert params["ids"] == ["2010-60-1-5"] and params["issue"] == ISSUE_ID and params["source"] == SOURCE_ID
    assert "journal_issue_id = :issue" in sql and "source_id = :source" in sql and "RETURNING" in sql
    kinds = [s.split()[0] for s, _ in session.statements]
    assert kinds.index("DELETE") > max(i for i, k in enumerate(kinds) if k == "INSERT")            # after the upserts
    assert all(q.exists() for q in stale_files + other_files)                  # files go only once the caller committed
    files.apply_removals()
    assert not any(q.exists() for q in stale_files) and all(q.exists() for q in other_files)
    out = load_manifest(p)
    assert out.error is None and session.issue_updates()[0][1]["error"] is None        # nothing stale is left to list


async def test_without_prune_nothing_is_deleted_and_the_stale_row_is_still_listed(tmp_path, raw_dir):
    p, _ = _manifest(tmp_path)
    session = _Session(docs=[STALE])
    counts = await _run(p, session, raw_dir)
    assert counts["orphaned"] == 1 and "pruned" not in counts and not _deletes(session)
    assert "úreltar færslur: 2010-60-1-5" in load_manifest(p).error


async def test_articles_that_failed_had_no_text_or_collided_are_not_pruned(tmp_path, raw_dir, monkeypatch):
    """Only ids absent from the manifest's article set go. Every id below is in the manifest, so its row stays."""
    p, m = _manifest(tmp_path)
    m.articles[0].pdf_pages = [40, 41]                                       # -7: cannot be cut → failed
    m.articles.append(ArticleEntry(title="Þriðja", page_start=8, page_end=8, pdf_pages=[3, 3], lang="is"))   # -8: fine
    m.articles.append(ArticleEntry(title="Fjórða", page_start=11, page_end=11, pdf_pages=[2, 2], lang="is"))  # -11: taken
    save_manifest(m, p)
    monkeypatch.setattr(imp, "_ocr", lambda b: None)
    issue = _pdf(["Kápa", "Efnisyfirlit", f"11\nFjórða\n{_PAD}", f"8\nÞriðja\n{_PAD}", ""])      # -9: a scan → no_text
    session = _Session(docs=[("2010-60-1-7", ISSUE_ID, "a"), ("2010-60-1-9", ISSUE_ID, "b"),
                             ("2010-60-1-400", ISSUE_ID, "c"),                       # no pdf_pages
                             ("2010-60-1-11", OTHER_ISSUE, "d"), STALE])
    counts, _ = await _prune(p, session, raw_dir, read=lambda rel: issue)
    assert (counts["failed"], counts["no_text"], counts["skipped_no_pages"], counts["collision"]) == (1, 1, 1, 1)
    assert counts["imported"] == 1 and counts["pruned"] == 1
    (_, params), = _deletes(session)
    assert params["ids"] == ["2010-60-1-5"]


async def test_nothing_is_pruned_from_an_issue_where_nothing_was_imported(tmp_path, raw_dir, monkeypatch):
    p, _ = _manifest(tmp_path)
    monkeypatch.setattr(imp, "_ocr", lambda b: None)
    session = _Session(docs=[STALE])
    counts, _ = await _prune(p, session, raw_dir, read=lambda rel: _pdf(["", "", "", "", ""]))
    assert not _deletes(session) and counts["orphaned"] == 1 and "pruned" not in counts
    out = load_manifest(p)
    assert out.status == "failed" and "2010-60-1-5" in out.error


async def test_dry_run_with_prune_lists_what_would_go_and_deletes_nothing(tmp_path, raw_dir, capsys):
    p, _ = _manifest(tmp_path)
    before = p.read_bytes()
    session = _Session(docs=[STALE])
    stale_files = _touch(raw_dir, STALE[2])
    counts, files = await _prune(p, session, raw_dir, dry_run=True)
    out = capsys.readouterr().out
    assert counts["pruned"] == 1 and "orphaned" not in counts
    assert "2010-60-1-5" in out and "yrði eytt" in out and "TL_60-1_2010_bls-5" in out
    assert not _deletes(session) and not [s for s, _ in session.statements if not s.startswith("SELECT")]
    files.apply_removals()
    assert all(q.exists() for q in stale_files) and p.read_bytes() == before


async def test_a_file_that_a_remaining_row_still_uses_is_kept(tmp_path, raw_dir):
    p, _ = _manifest(tmp_path)
    same_as_new = ("2010-60-1-5", ISSUE_ID, "TL_60-1_2010_bls-7-8")          # the name this run gives article -7
    shared = ("2010-60-1-6", ISSUE_ID, "TL_shared")
    held = ("1999-49-2-1", OTHER_ISSUE, "TL_shared")                          # another issue's row has it too
    lone = ("2010-60-1-4", ISSUE_ID, "TL_lone")
    session = _Session(docs=[same_as_new, shared, held, lone])
    kept = _touch(raw_dir, "TL_shared")
    gone = _touch(raw_dir, "TL_lone")
    counts, files = await _prune(p, session, raw_dir)
    assert counts["pruned"] == 3
    files.apply_removals()
    assert all(q.exists() for q in kept) and not any(q.exists() for q in gone)
    assert (raw_dir / "timarit_logfraedinga" / "TL_60-1_2010_bls-7-8.pdf").read_bytes().startswith(b"%PDF")  # the new file


async def test_pruned_files_are_removed_after_a_successful_commit_only(tmp_path, raw_dir, monkeypatch):
    good, _ = _repo(tmp_path, monkeypatch)
    seen = []

    class Committing(_Ctx):
        async def commit(self):
            seen.append([q.exists() for q in stale_files])                    # at commit time the files are still there
            await super().commit()
    stale_files = _touch(raw_dir, STALE[2])
    counts, raised = await imp._import_one(good, Committing(docs=[STALE]), _args(prune=True), None)
    assert not raised and counts["pruned"] == 1 and seen == [[True, True]]
    assert not any(q.exists() for q in stale_files)

    class CommitFails(_Ctx):
        async def commit(self):
            raise RuntimeError("could not serialize access due to concurrent update")
    stale_files = _touch(raw_dir, STALE[2])
    counts, raised = await imp._import_one(good, CommitFails(docs=[STALE]), _args(prune=True), None)
    assert raised and counts == {"reimport_failed": 1}                         # imported above: it stays imported
    assert all(q.exists() for q in stale_files)                                # the rows are back, so are their files
    assert load_manifest(good).status == "imported"


async def test_prune_reaches_an_issue_whose_manifest_has_not_changed(tmp_path, raw_dir):
    """The usual order: an import left the stale row behind and said so; the manifest has not changed since, so the
    issue counts as unchanged. `--prune` has to look at it anyway (and only because it has stale rows)."""
    p, _ = _manifest(tmp_path, status="imported")
    session = _Session(issue_row=(ISSUE_ID, manifest_sha256(p)), docs=[STALE])
    assert await _run(p, session, raw_dir) == {"unchanged": 1}
    session = _Session(issue_row=(ISSUE_ID, manifest_sha256(p)), docs=[STALE])
    counts, _ = await _prune(p, session, raw_dir)
    assert counts["pruned"] == 1 and counts["imported"] == 2
    session = _Session(issue_row=(ISSUE_ID, manifest_sha256(p)), docs=[("2010-60-1-7", ISSUE_ID, "x")])
    counts, _ = await _prune(p, session, raw_dir)
    assert counts == {"unchanged": 1} and not session.upserts()


def test_deferred_removals_are_forgotten_by_undo_and_never_reach_into_the_archive(tmp_path, monkeypatch):
    monkeypatch.setattr(imp, "DROP", tmp_path / "drop")
    mine, theirs = tmp_path / "raw" / "a.pdf", tmp_path / "drop" / "b.pdf"
    for q in (mine, theirs):
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_bytes(b"x")
    files = imp._FileLog()
    files.defer_removal(mine)
    files.undo()                                                       # the commit failed: nothing is to be deleted
    assert files.apply_removals() == 0 and mine.exists()
    files.defer_removal(theirs)
    files.defer_removal(tmp_path / "raw" / "missing.pdf")              # a file that is already gone is fine
    assert files.apply_removals() == 0 and theirs.exists()             # the archive is read only


def _main(monkeypatch, argv):
    seen = []

    async def spy(args):
        seen.append(args)
    monkeypatch.setattr(imp, "_setup_logging", lambda command: [])
    for name in ("cmd_import", "cmd_status", "cmd_discover", "cmd_analyze", "cmd_hefti"):
        monkeypatch.setattr(imp, name, spy)
    imp.main(argv)
    return seen[0]


def test_prune_is_an_import_option_and_ignored_with_a_warning_elsewhere(monkeypatch, capsys):
    assert _main(monkeypatch, ["import", "--prune"]).prune is True
    assert _main(monkeypatch, ["import"]).prune is False
    capsys.readouterr()
    args = _main(monkeypatch, ["status", "--prune"])
    assert args.prune is False and "--prune" in capsys.readouterr().err


async def test_the_run_summary_counts_pruned_and_hints_at_prune_otherwise(tmp_path, raw_dir, monkeypatch, capsys):
    good, bad = _repo(tmp_path, monkeypatch)
    _fake_db(monkeypatch, lambda: _Ctx(docs=[STALE]))
    await imp.cmd_import(_args(prune=True))
    out = capsys.readouterr().out
    assert "úreltum greinum eytt" in out and "1" in out and "--prune" not in out
    p, _ = _manifest(tmp_path / "again")
    monkeypatch.setattr(imp, "_select_manifests", lambda args: [p])
    _fake_db(monkeypatch, lambda: _Ctx(docs=[STALE]))
    await imp.cmd_import(_args())
    out = capsys.readouterr().out
    assert "eldri greinar ekki í skránni" in out and "--prune" in out


@pytest.mark.parametrize("failure", [ConnectionResetError(54, "Connection reset by peer"),
                                     sa_exc.InterfaceError("COMMIT", {}, Exception("connection is closed"))])
async def test_a_lost_commit_reply_keeps_the_files_and_stops_the_run(tmp_path, raw_dir, monkeypatch, failure):
    """The server may have committed before the reply was lost; the files are right if it did, and if it did not the
    next run re-imports over the same paths (the stored manifest_sha256 differs). Files to prune stay either way."""
    good, _ = _repo(tmp_path, monkeypatch)
    stale_files = _touch(raw_dir, STALE[2])

    class ReplyLost(_Ctx):
        async def commit(self):
            raise failure
    session = ReplyLost(docs=[STALE])
    with pytest.raises(imp._StopRun, match="gagnagrunn"):
        await imp._import_one(good, session, _args(prune=True), None)
    assert "markdown/timarit_logfraedinga/TL_60-1_2010_bls-7-8.md" in _written(raw_dir)
    assert "raw/timarit_logfraedinga/hefti/2010_60_1.pdf" in _written(raw_dir)
    assert all(q.exists() for q in stale_files)
    assert not [s for s, _ in session.statements if s.startswith("UPDATE") and "'failed'" in s]


async def test_a_commit_that_fails_with_the_database_down_keeps_the_files_too(tmp_path, raw_dir, monkeypatch):
    good, _ = _repo(tmp_path, monkeypatch)

    class Down(_Ctx):
        async def commit(self):
            raise OSError("Multiple exceptions: [Errno 61] Connect call failed ('127.0.0.1', 5433)")

        async def execute(self, stmt, params=None):
            if " ".join(str(stmt).split()) == "SELECT 1":
                raise OSError("Connect call failed")
            return await super().execute(stmt, params)
    with pytest.raises(imp._StopRun):
        await imp._import_one(good, Down(), _args(), None)
    assert len(_written(raw_dir)) == 5                       # two articles' markdown and PDF, and the issue PDF: all kept
    assert any(f.endswith("TL_60-1_2010_bls-7-8.md") for f in _written(raw_dir))


# --- Task 22f: --reimport -------------------------------------------------------------------------------------------

async def _reimport(p, session, raw_dir, *, dry_run=False, read=lambda rel: ISSUE):
    return await import_manifest(p, session=session, read_bytes=read, raw_dir=raw_dir, dry_run=dry_run, workers=1,
                                 reimport=True)


async def test_reimport_imports_an_imported_issue_whose_manifest_is_unchanged(tmp_path, raw_dir):
    """The pilot's manifests are unchanged since their import, so a plain import skips them; --reimport takes them as
    if approved: the same upsert by external_id (the rows are updated in place) and the same files overwritten."""
    p, _ = _manifest(tmp_path, status="imported")
    session = _Session(issue_row=(ISSUE_ID, manifest_sha256(p)),
                       docs=[("2010-60-1-7", ISSUE_ID, "TL_60-1_2010_bls-7-8"), ("2010-60-1-9", ISSUE_ID, "TL_60-1_2010_bls-9")])
    md, pdf = _touch(raw_dir, "TL_60-1_2010_bls-7-8")
    counts = await _reimport(p, session, raw_dir)
    assert counts["imported"] == 2 and counts["reimported"] == 1 and "orphaned" not in counts
    assert [params["external_id"] for _, params in session.upserts()] == ["2010-60-1-7", "2010-60-1-9"]
    assert [params["verdict_filename"] for _, params in session.upserts()] == ["TL_60-1_2010_bls-7-8", "TL_60-1_2010_bls-9"]
    assert md.read_bytes() != b"old" and pdf.read_bytes() != b"old"                     # the same files, overwritten
    assert load_manifest(p).status == "imported"
    (_, params), = session.issue_updates()
    assert params["sha"] == manifest_sha256(p)


async def test_reimport_dry_run_counts_and_writes_nothing(tmp_path, raw_dir, capsys):
    p, _ = _manifest(tmp_path, status="imported")
    before = p.read_bytes()
    session = _Session(issue_row=(ISSUE_ID, manifest_sha256(p)))
    counts = await _reimport(p, session, raw_dir, dry_run=True)
    assert counts["imported"] == 2 and counts["reimported"] == 1
    assert not [s for s, _ in session.statements if not s.startswith("SELECT")] and p.read_bytes() == before
    assert not raw_dir.exists() and "2010-60-1-7" in capsys.readouterr().out


@pytest.mark.parametrize("status", ["review", "pending", "failed"])
async def test_reimport_leaves_issues_that_are_not_approved_or_imported_alone(tmp_path, raw_dir, status):
    p, _ = _manifest(tmp_path, status=status)
    before = p.read_bytes()
    session = _Session(issue_row=(ISSUE_ID, manifest_sha256(p)))
    assert await _reimport(p, session, raw_dir) == {"not_approved": 1}
    assert not session.upserts() and not raw_dir.exists() and p.read_bytes() == before


async def test_an_approved_issue_is_imported_as_before_and_not_counted_as_reimported(tmp_path, raw_dir):
    p, _ = _manifest(tmp_path)
    counts = await _reimport(p, _Session(), raw_dir)
    assert counts["imported"] == 2 and "reimported" not in counts


async def test_reimport_still_respects_the_guards(tmp_path, raw_dir):
    p, _ = _manifest(tmp_path, status="imported", error=imp._CHANGED_AFTER_APPROVAL)
    assert await _reimport(p, _Session(issue_row=(ISSUE_ID, manifest_sha256(p))), raw_dir) == {"source_changed": 1}


async def test_cmd_import_reimport_respects_source_and_issue_and_prints_the_count(tmp_path, raw_dir, monkeypatch, capsys):
    drop, repo = tmp_path / "drop", tmp_path / "repo"
    (drop / "x").mkdir(parents=True)
    (drop / "x" / "TL 2010_01.pdf").write_bytes(ISSUE)
    monkeypatch.setattr(imp, "DROP", drop)
    monkeypatch.setattr(imp, "REPO", repo)
    root = repo / imp.C.MANIFEST_ROOT
    one, _ = _manifest(root, status="imported")
    two, _ = _manifest(root, "2010_60_2.yaml", issue="2", status="imported")
    review, _ = _manifest(root, "2010_60_3.yaml", issue="3", status="review")
    other = root / "logbru" / "2013_x_1.yaml"                       # another source's imported issue
    lb = load_manifest(one)
    lb.source, lb.year, lb.volume, lb.label = "logbru", 2013, None, "Lögbrú, 1. tbl. (2013)"
    save_manifest(lb, other)

    class Recorded(_Ctx):
        def __init__(self):
            super().__init__()
            self.issue_row = None

        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            if "FROM journal_issues" in sql:                    # every issue is recorded as imported, unchanged
                path = next(q for q in (one, two, review, other) if imp._manifest_rel(q) == params["p"])
                self.issue_row = (ISSUE_ID, manifest_sha256(path))
            return await super().execute(stmt, params)
    sessions = _fake_db(monkeypatch, Recorded)
    await imp.cmd_import(_args(dry_run=True, reimport=True, issue="2010_60_2"))
    out = capsys.readouterr().out
    line = next(ln for ln in out.splitlines() if "hefti flutt inn aftur" in ln)
    assert line.split()[-1] == "1" and "2010_60_2.yaml" in out and "2010-60-2-7" in out
    assert "2010_60_1.yaml" not in out and "2010_60_3.yaml" not in out
    await imp.cmd_import(_args(dry_run=True))                                      # without the flag: all unchanged
    out = capsys.readouterr().out
    assert "hefti flutt inn aftur" not in out and "hefti óbreytt" in out and "hefti ekki samþykkt" in out
    await imp.cmd_import(_args(dry_run=True, reimport=True, source="timarit_logfraedinga"))
    out = capsys.readouterr().out
    line = next(ln for ln in out.splitlines() if "hefti flutt inn aftur" in ln)
    assert line.split()[-1] == "2" and "hefti ekki samþykkt" in out                 # the review issue is left alone
    assert "2013_x_1.yaml" not in out
    await imp.cmd_import(_args(dry_run=True, reimport=True, source="logbru"))
    out = capsys.readouterr().out
    line = next(ln for ln in out.splitlines() if "hefti flutt inn aftur" in ln)
    assert line.split()[-1] == "1" and "2013_x_1.yaml" in out and "2010_60_" not in out
    await imp.cmd_import(_args(dry_run=True, reimport=True))
    out = capsys.readouterr().out
    assert next(ln for ln in out.splitlines() if "hefti flutt inn aftur" in ln).split()[-1] == "3"
    assert all(s.committed == 0 for s in sessions)


def test_reimport_is_an_import_option_and_ignored_with_a_warning_elsewhere(monkeypatch, capsys):
    assert _main(monkeypatch, ["import", "--reimport"]).reimport is True
    assert _main(monkeypatch, ["import"]).reimport is False
    capsys.readouterr()
    args = _main(monkeypatch, ["analyze", "--reimport", "--dry-run"])
    assert args.reimport is False and "--reimport" in capsys.readouterr().err


# --- Task 23a: renamed article files ------------------------------------------------------------------------------
# The manifest's article -7 has page_end 8 and so the file name TL_60-1_2010_bls-7-8. Its stored row still carries the
# name from before its page_end was corrected (S&S 2008: bls-33-62 → bls-33-63 in the pilot).

OLD_7 = "TL_60-1_2010_bls-7-9"
NEW_7 = "TL_60-1_2010_bls-7-8"
NINE = "TL_60-1_2010_bls-9"


def _after_correction(**kw):
    return _Session(issue_row=(ISSUE_ID, "an-older-version"),
                    docs=[("2010-60-1-7", ISSUE_ID, OLD_7), ("2010-60-1-9", ISSUE_ID, NINE)], **kw)


def _new_files(raw_dir: Path, vf: str = NEW_7) -> tuple[Path, Path]:
    return _md_dir(raw_dir) / "timarit_logfraedinga" / f"{vf}.md", raw_dir / "timarit_logfraedinga" / f"{vf}.pdf"


async def _edited(p, session, raw_dir, *, dry_run=False):
    files = imp._FileLog()
    counts = await import_manifest(p, session=session, read_bytes=lambda rel: ISSUE, raw_dir=raw_dir, dry_run=dry_run,
                                   workers=1, files=files)
    return counts, files


async def test_a_reimport_with_a_changed_page_end_removes_the_old_files_and_writes_the_new_ones(tmp_path, raw_dir):
    p, _ = _manifest(tmp_path, status="imported")
    session = _after_correction()
    old = _touch(raw_dir, OLD_7)
    kept = _touch(raw_dir, NINE)                                         # -9 has not changed: its files are overwritten
    counts, files = await _edited(p, session, raw_dir)
    assert counts["imported"] == 2 and counts["renamed"] == 1
    new_md, new_pdf = _new_files(raw_dir)
    assert new_md.read_text(encoding="utf-8").startswith("# Fyrsta greinin") and new_pdf.read_bytes().startswith(b"%PDF")
    assert [params["verdict_filename"] for _, params in session.upserts()] == [NEW_7, NINE]       # the row is renamed
    assert all(q.exists() for q in old)                                  # the old files go once the caller has committed
    assert files.apply_removals() == 2
    assert not any(q.exists() for q in old)
    assert new_md.exists() and new_pdf.exists() and all(q.exists() and q.read_bytes() != b"old" for q in kept)


async def test_a_dry_run_lists_the_old_files_it_would_remove_and_removes_nothing(tmp_path, raw_dir, capsys):
    p, _ = _manifest(tmp_path, status="imported")
    before = p.read_bytes()
    session = _after_correction()
    old = _touch(raw_dir, OLD_7)
    counts, files = await _edited(p, session, raw_dir, dry_run=True)
    out = capsys.readouterr().out
    removal, = [ln for ln in out.splitlines() if "yrði eytt" in ln]
    assert "2010-60-1-7" in removal and f"{OLD_7}.pdf" in removal and f"{OLD_7}.md" in removal and NEW_7 in removal
    assert counts["renamed"] == 1
    assert files.apply_removals() == 0 and all(q.exists() for q in old)
    assert not any(q.exists() for q in _new_files(raw_dir)) and not session.upserts() and p.read_bytes() == before


async def test_a_dry_run_says_nothing_about_old_files_that_are_not_there(tmp_path, raw_dir, capsys):
    p, _ = _manifest(tmp_path, status="imported")
    counts, _ = await _edited(p, _after_correction(), raw_dir, dry_run=True)       # the old files were deleted by hand
    assert "yrði eytt" not in capsys.readouterr().out and counts["renamed"] == 1


async def test_the_old_files_stay_when_the_commit_fails_and_go_after_it_succeeds(tmp_path, raw_dir, monkeypatch):
    good, _ = _repo(tmp_path, monkeypatch)
    seen = []

    class Committing(_Ctx):
        async def commit(self):
            seen.append([q.exists() for q in old])                     # at commit time the old files are still there
            await super().commit()
    old = _touch(raw_dir, OLD_7)
    session = Committing(docs=[("2010-60-1-7", ISSUE_ID, OLD_7)])
    counts, raised = await imp._import_one(good, session, _args(), None)
    assert not raised and counts["renamed"] == 1 and seen == [[True, True]]
    assert not any(q.exists() for q in old) and all(q.exists() for q in _new_files(raw_dir))

    class CommitFails(_Ctx):
        async def commit(self):
            raise RuntimeError("could not serialize access due to concurrent update")
    old = _touch(raw_dir, OLD_7)
    for q in _new_files(raw_dir):
        q.unlink()
    m = load_manifest(good)
    m.status = "approved"
    save_manifest(m, good)
    counts, raised = await imp._import_one(good, CommitFails(docs=[("2010-60-1-7", ISSUE_ID, OLD_7)]), _args(), None)
    assert raised
    assert all(q.exists() and q.read_bytes() == b"old" for q in old)   # the rows are back to the old name, so are the files
    assert not any(q.exists() for q in _new_files(raw_dir))            # and the new ones were undone


async def test_an_unchanged_name_leaves_the_files_and_a_row_without_a_name_has_none_to_remove(tmp_path, raw_dir):
    p, _ = _manifest(tmp_path, status="imported")
    session = _Session(issue_row=(ISSUE_ID, "an-older-version"), docs=[("2010-60-1-7", ISSUE_ID, NEW_7), ("2010-60-1-9", ISSUE_ID, None)])
    counts, files = await _edited(p, session, raw_dir)
    assert counts["imported"] == 2 and "renamed" not in counts and files.apply_removals() == 0


async def test_a_name_that_another_row_uses_or_takes_over_is_kept(tmp_path, raw_dir):
    """The old name of -7 is another issue's file (kept); the old name of -9 is the name -7 now takes (kept, and it is
    written anew); the old name of -7 below it is nobody's any more."""
    p, _ = _manifest(tmp_path, status="imported")
    session = _Session(issue_row=(ISSUE_ID, "an-older-version"),
                       docs=[("2010-60-1-7", ISSUE_ID, "TL_other"), ("1999-49-2-1", OTHER_ISSUE, "TL_other"),
                             ("2010-60-1-9", ISSUE_ID, NEW_7)])
    other = _touch(raw_dir, "TL_other")
    taken = _touch(raw_dir, NEW_7)
    counts, files = await _edited(p, session, raw_dir)
    assert counts["renamed"] == 2 and files.apply_removals() == 0
    assert all(q.exists() for q in other) and all(q.exists() and q.read_bytes() != b"old" for q in taken)
    # the swap: -7 and -9 exchange their names
    session = _Session(issue_row=(ISSUE_ID, "an-older-version"),
                       docs=[("2010-60-1-7", ISSUE_ID, NINE), ("2010-60-1-9", ISSUE_ID, NEW_7)])
    counts, files = await _edited(p, session, raw_dir)
    assert [params["verdict_filename"] for _, params in session.upserts()] == [NEW_7, NINE]
    assert files.apply_removals() == 0 and all(q.exists() for q in _new_files(raw_dir) + _new_files(raw_dir, NINE))


async def test_a_stored_name_that_is_not_a_plain_file_name_is_never_removed(tmp_path, raw_dir):
    p, _ = _manifest(tmp_path, status="imported")
    outside = raw_dir / "outside.pdf"
    outside.parent.mkdir(parents=True, exist_ok=True)
    outside.write_bytes(b"x")
    counts, files = await _edited(p, _Session(issue_row=(ISSUE_ID, "an-older-version"),
                                              docs=[("2010-60-1-7", ISSUE_ID, "../outside")]), raw_dir)
    assert files.apply_removals() == 0 and outside.exists()


async def test_the_run_summary_counts_the_renamed_files(tmp_path, raw_dir, monkeypatch, capsys):
    good, _ = _repo(tmp_path, monkeypatch)
    _fake_db(monkeypatch, lambda: _Ctx(docs=[("2010-60-1-7", ISSUE_ID, OLD_7)]))
    monkeypatch.setattr(sources_config, "RAW_DIR", str(raw_dir))
    await imp.cmd_import(_args(source="timarit_logfraedinga", issue="2010_60_1"))
    assert "greinar með nýtt skráarnafn" in capsys.readouterr().out


# --- the real schema (always rolled back) ------------------------------------------------------------------------
# Volume 960: the pilot import put the real TL 2010 1. hefti (2010-60-1-7 …) into the database, and these tests must not
# collide with stored rows.

needs_db = pytest.mark.skipif(not os.environ.get("DATABASE_URL"), reason="needs DATABASE_URL")


async def _test_ids_are_free(conn) -> None:
    """Fail loudly when the live database already holds what these tests create (they would collide with real rows, or
    real rows with them): documents 2010-960-* and a journal issue for TL 2010, 960. árg."""
    docs = (await conn.execute(text("SELECT count(*) FROM documents WHERE external_id LIKE '2010-960-%'"))).scalar_one()
    issues = (await conn.execute(text("SELECT count(*) FROM journal_issues WHERE year = 2010 AND volume = 960"))).scalar_one()
    if docs or issues:
        pytest.fail(f"the live database already has the test ids: {docs} documents 2010-960-*, {issues} journal issues "
                    "2010/960. The real-schema tests would collide with them; find out where they came from.")


class _ConnSession:
    """A rolled-back connection standing in for the session: commit and rollback are no-ops here."""
    def __init__(self, conn):
        self.conn = conn

    async def execute(self, *a, **k):
        return await self.conn.execute(*a, **k)

    async def commit(self):
        pass

    async def rollback(self):
        pass


@needs_db
async def test_import_against_the_real_schema(tmp_path, raw_dir):
    eng = create_async_engine(os.environ["DATABASE_URL"])
    conn = await eng.connect()
    try:
        await conn.begin()
        await _test_ids_are_free(conn)
        await conn.execute(text(
            "INSERT INTO sources (id, short_name, display_name) VALUES (gen_random_uuid(), 'timarit_logfraedinga', 'x') "
            "ON CONFLICT (short_name) DO NOTHING"))
        s = _ConnSession(conn)
        p, m = _manifest(tmp_path, volume=960)
        rel = imp._manifest_rel(p)
        await imp.upsert_issue_row(s, m, rel)
        counts = await _run(p, s, raw_dir)
        assert counts["imported"] == 2
        rows = (await conn.execute(text("""
            SELECT d.id, d.external_id, d.volume, d.issue, d.page_start, d.page_end, d.lang, d.page_offsets,
                   d.verdict_filename, d.passage_hash, ji.status, ji.manifest_sha256, ji.file_path
            FROM documents d JOIN journal_issues ji ON ji.id = d.journal_issue_id
            WHERE ji.manifest_path = :p ORDER BY d.external_id"""), {"p": rel})).all()
        assert [r.external_id for r in rows] == ["2010-960-1-7", "2010-960-1-9"]
        r = rows[0]
        assert (r.volume, r.issue, r.page_start, r.page_end, r.lang) == (960, "1", 7, 8, "is")
        assert r.page_offsets[0]["printed"] == 7 and r.verdict_filename == "TL_960-1_2010_bls-7-8"
        assert r.status == "imported" and r.manifest_sha256 == manifest_sha256(p)
        assert r.file_path == "raw/timarit_logfraedinga/hefti/2010_960_1.pdf"

        # re-import after an edit: the same rows are updated (same ids), passage_hash is reset so passages rebuild
        await conn.execute(text("UPDATE documents SET passage_hash = 'old' WHERE id = :id"), {"id": r.id})
        m2 = load_manifest(p)
        m2.articles[0].title = "Fyrsta greinin, leiðrétt"
        save_manifest(m2, p)
        await _run(p, s, raw_dir)
        again = (await conn.execute(text(
            "SELECT id, case_number, passage_hash FROM documents WHERE id = :id"), {"id": r.id})).one()
        assert again.case_number == "Fyrsta greinin, leiðrétt" and again.passage_hash is None

        # the same article id from another issue is a collision: the stored row is left alone (the other manifest is
        # issue 2 of the same volume whose articles name issue 1 as their own, R31, so their ids are this issue's)
        other = tmp_path / "other" / "timarit_logfraedinga" / "2010_960_2.yaml"
        m3 = load_manifest(p)
        m3.status, m3.issue = "approved", "2"
        for a in m3.articles:
            a.issue = "1"
        save_manifest(m3, other)
        await imp.upsert_issue_row(s, m3, imp._manifest_rel(other))
        counts = await _run(other, s, raw_dir)
        assert counts["collision"] == 2
        kept = (await conn.execute(text("SELECT case_number FROM documents WHERE id = :id"), {"id": r.id})).scalar()
        assert kept == "Fyrsta greinin, leiðrétt"
    finally:
        await conn.rollback()
        await conn.close()
        await eng.dispose()


@needs_db
async def test_prune_against_the_real_schema(tmp_path, raw_dir):
    """The DELETE is valid SQL for asyncpg, takes the rows of this issue and source only, and the FKs do the rest:
    passages, the row's own citations and its document_links go (ON DELETE CASCADE), a citation of another document
    that pointed at it is kept with to_doc_id NULL (ON DELETE SET NULL; build_citations re-resolves such rows)."""
    eng = create_async_engine(os.environ["DATABASE_URL"])
    conn = await eng.connect()

    async def one(sql, **params):
        return (await conn.execute(text(sql), params)).scalar_one()

    async def doc(source, issue, eid, vf):
        return await one("INSERT INTO documents (id, source_id, external_id, journal_issue_id, verdict_filename) "
                         "VALUES (gen_random_uuid(), :s, :e, :j, :v) RETURNING id", s=source, e=eid, j=issue, v=vf)

    async def passage(doc_id):
        await conn.execute(text(
            "INSERT INTO passages (id, document_id, ordinal, layer, section_kind, char_start, char_end, text, "
            "word_count, fts_is) VALUES (gen_random_uuid(), :d, 0, 'body', 'body', 0, 1, 'x', 1, to_tsvector('simple', 'x'))"),
            {"d": doc_id})

    async def citation(from_id, to_id, start):
        await conn.execute(text(
            "INSERT INTO citations (id, from_doc_id, layer, char_start, char_end, raw_text, target_court, status, to_doc_id) "
            "VALUES (gen_random_uuid(), :f, 'body', :c, :c + 1, 'x', 'x', 'resolved', :t)"), {"f": from_id, "t": to_id, "c": start})

    try:
        await conn.begin()
        await _test_ids_are_free(conn)
        for short in ("timarit_logfraedinga", "timarit_prune_other"):
            await conn.execute(text("INSERT INTO sources (id, short_name, display_name) VALUES (gen_random_uuid(), :n, 'x') "
                                    "ON CONFLICT (short_name) DO NOTHING"), {"n": short})
        s = _ConnSession(conn)
        p, m = _manifest(tmp_path, volume=960)
        rel = imp._manifest_rel(p)
        await imp.upsert_issue_row(s, m, rel)
        assert (await _run(p, s, raw_dir))["imported"] == 2
        src = await one("SELECT id FROM sources WHERE short_name = 'timarit_logfraedinga'")
        other_src = await one("SELECT id FROM sources WHERE short_name = 'timarit_prune_other'")
        issue = await one("SELECT id FROM journal_issues WHERE manifest_path = :p", p=rel)
        m2 = load_manifest(p)
        m2.issue = "2"
        other_p = tmp_path / "other" / "timarit_logfraedinga" / "2010_960_2.yaml"
        save_manifest(m2, other_p)
        await imp.upsert_issue_row(s, m2, imp._manifest_rel(other_p))
        issue2 = await one("SELECT id FROM journal_issues WHERE manifest_path = :p", p=imp._manifest_rel(other_p))

        kept = await one("SELECT id FROM documents WHERE source_id = :s AND external_id = '2010-960-1-7'", s=src)
        stale = await doc(src, issue, "2010-960-1-5", "TL_stale")
        other_issue = await doc(src, issue2, "2010-960-2-5", "TL_other_issue")            # same source, another issue
        other_source = await doc(other_src, issue, "2010-960-1-5", "TL_other_source")     # same id and issue, another source
        for d in (stale, other_issue, other_source):
            await passage(d)
        await citation(stale, kept, 10)                      # the stale row cites a kept one: goes with the row
        await citation(kept, stale, 20)                      # a kept row cites the stale one: stays, target cleared
        await citation(other_issue, stale, 30)
        for a, b in ((kept, stale), (stale, kept)):
            await conn.execute(text("INSERT INTO document_links (id, from_doc_id, to_doc_id, relation) "
                                    "VALUES (gen_random_uuid(), :a, :b, 'cites')"), {"a": a, "b": b})

        # the clause alone keeps a row out of reach: asked for with the wrong issue, or the wrong source, nothing goes
        assert await imp._prune_rows(s, src, issue2, ["2010-960-1-5"]) == []
        assert await imp._prune_rows(s, await one("SELECT gen_random_uuid()"), issue, ["2010-960-1-5"]) == []
        assert await one("SELECT count(*) FROM documents WHERE external_id = '2010-960-1-5'") == 2

        counts, files = await _prune(p, s, raw_dir)
        assert counts["pruned"] == 1 and counts["imported"] == 2 and "orphaned" not in counts
        assert await one("SELECT count(*) FROM documents WHERE id = :d", d=stale) == 0
        for table, col in (("passages", "document_id"), ("citations", "from_doc_id"), ("document_links", "from_doc_id"),
                           ("document_links", "to_doc_id")):
            assert await one(f"SELECT count(*) FROM {table} WHERE {col} = :d", d=stale) == 0, (table, col)
        rows = (await conn.execute(text("SELECT from_doc_id, to_doc_id FROM citations WHERE char_start IN (20, 30) "
                                        "ORDER BY char_start"))).all()
        assert [tuple(r) for r in rows] == [(kept, None), (other_issue, None)]          # kept, dangling for build_citations
        for d in (kept, other_issue, other_source):
            assert await one("SELECT count(*) FROM documents WHERE id = :d", d=d) == 1
        for d in (other_issue, other_source):
            assert await one("SELECT count(*) FROM passages WHERE document_id = :d", d=d) == 1
        assert await one("SELECT count(*) FROM documents WHERE journal_issue_id = :j", j=issue) == 3   # 2 articles + other source
        assert len(files._removals) == 2                                                  # TL_stale.md and TL_stale.pdf
    finally:
        await conn.rollback()
        await conn.close()
        await eng.dispose()


@needs_db
async def test_reimport_against_the_real_schema(tmp_path, raw_dir):
    """--reimport of an imported issue whose manifest is unchanged updates the same rows (same ids, no new rows, no
    orphans), sets passage_hash to NULL so backfill_passages.py rebuilds the passages (the importer itself leaves the
    old passages in place until then), and changes page_offsets where the anchors changed (R46)."""
    eng = create_async_engine(os.environ["DATABASE_URL"])
    conn = await eng.connect()

    async def one(sql, **params):
        return (await conn.execute(text(sql), params)).scalar_one()

    try:
        await conn.begin()
        await _test_ids_are_free(conn)
        await conn.execute(text(
            "INSERT INTO sources (id, short_name, display_name) VALUES (gen_random_uuid(), 'timarit_logfraedinga', 'x') "
            "ON CONFLICT (short_name) DO NOTHING"))
        s = _ConnSession(conn)
        p, m = _manifest(tmp_path, volume=960)
        m.articles[1].provenance, m.articles[1].checks = {"pages": "toc"}, {"printed_page_match": False}
        save_manifest(m, p)
        rel = imp._manifest_rel(p)
        await imp.upsert_issue_row(s, m, rel)
        assert (await _run(p, s, raw_dir))["imported"] == 2
        issue = await one("SELECT id FROM journal_issues WHERE manifest_path = :p", p=rel)
        before = {r.external_id: r.id for r in (await conn.execute(text(
            "SELECT id, external_id FROM documents WHERE journal_issue_id = :j"), {"j": issue})).all()}
        doc9 = before["2010-960-1-9"]
        assert (await one("SELECT page_offsets FROM documents WHERE id = :d", d=doc9))[0]["printed"] is None
        await conn.execute(text("UPDATE documents SET passage_hash = 'old' WHERE journal_issue_id = :j"), {"j": issue})
        await conn.execute(text(
            "INSERT INTO passages (id, document_id, ordinal, layer, section_kind, char_start, char_end, text, "
            "word_count, fts_is) VALUES (gen_random_uuid(), :d, 0, 'body', 'body', 0, 1, 'x', 1, to_tsvector('simple', 'x'))"),
            {"d": doc9})

        assert await _run(p, s, raw_dir) == {"unchanged": 1}                     # the manifest has not changed
        m = load_manifest(p)
        m.articles[1].provenance["pages"] = "user"                             # what the reviewer confirmed (R46)
        save_manifest(m, p)
        await conn.execute(text("UPDATE journal_issues SET manifest_sha256 = :s WHERE id = :j"),
                           {"s": manifest_sha256(p), "j": issue})              # as if imported with this manifest
        assert await _run(p, s, raw_dir) == {"unchanged": 1}
        counts = await _reimport(p, s, raw_dir)
        assert counts["imported"] == 2 and counts["reimported"] == 1 and "orphaned" not in counts
        after = {r.external_id: r.id for r in (await conn.execute(text(
            "SELECT id, external_id FROM documents WHERE journal_issue_id = :j"), {"j": issue})).all()}
        assert after == before                                                 # updated in place: same rows, same ids
        assert await one("SELECT count(*) FROM documents WHERE journal_issue_id = :j AND passage_hash IS NOT NULL",
                         j=issue) == 0
        assert (await one("SELECT page_offsets FROM documents WHERE id = :d", d=doc9))[0]["printed"] == 9
        assert await one("SELECT count(*) FROM passages WHERE document_id = :d", d=doc9) == 1   # until the backfill
        assert await one("SELECT status FROM journal_issues WHERE id = :j", j=issue) == "imported"
    finally:
        await conn.rollback()
        await conn.close()
        await eng.dispose()


@needs_db
async def test_status_queries_against_the_real_schema(tmp_path):
    """Only imported issues with a non-empty error are listed; failed ones as before. Rolled back."""
    eng = create_async_engine(os.environ["DATABASE_URL"])
    conn = await eng.connect()
    try:
        await conn.begin()
        await _test_ids_are_free(conn)
        await conn.execute(text(
            "INSERT INTO sources (id, short_name, display_name) VALUES (gen_random_uuid(), 'timarit_logfraedinga', 'x') "
            "ON CONFLICT (short_name) DO NOTHING"))
        for n, (status, error) in enumerate([("imported", "innflutningur: úreltar færslur: x"), ("imported", None),
                                             ("imported", ""), ("failed", "FileNotFoundError: y"),
                                             ("pending", "villa sem á ekki heima hér")]):
            await conn.execute(text(
                "INSERT INTO journal_issues (id, source_id, year, volume, issue, label, manifest_path, status, error) "
                "SELECT gen_random_uuid(), id, 2010, 960, :n, :label, :mp, :st, :err FROM sources "
                "WHERE short_name = 'timarit_logfraedinga'"),
                {"n": str(n), "label": f"Prófun 960-{n}", "mp": f"test/prof_960_{n}.yaml", "st": status, "err": error})
        lines = await imp._status_lines(_ConnSession(conn))
        text_ = "\n".join(lines)
        at = next(i for i, ln in enumerate(lines) if "Innflutt hefti með villu" in ln)
        assert "  ! Prófun 960-0: innflutningur: úreltar færslur: x" in lines[at + 1:]
        assert not any("Prófun 960-1" in ln or "Prófun 960-2" in ln or "Prófun 960-4" in ln for ln in lines)
        assert "  ✗ Prófun 960-3: FileNotFoundError: y" in lines[:at] and text_.count("Prófun 960-") == 2
    finally:
        await conn.rollback()
        await conn.close()
        await eng.dispose()


@needs_db
async def test_a_changed_page_end_renames_the_row_and_removes_the_old_files_against_the_real_schema(tmp_path, raw_dir):
    """The stored verdict_filename read from the real table is what decides: the same row id gets the new name and the
    old markdown and PDF go once the caller has committed (the pilot's S&S 2008 articles, bls-33-62 → bls-33-63)."""
    eng = create_async_engine(os.environ["DATABASE_URL"])
    conn = await eng.connect()

    async def one(sql, **params):
        return (await conn.execute(text(sql), params)).scalar_one()

    try:
        await conn.begin()
        await _test_ids_are_free(conn)
        await conn.execute(text(
            "INSERT INTO sources (id, short_name, display_name) VALUES (gen_random_uuid(), 'timarit_logfraedinga', 'x') "
            "ON CONFLICT (short_name) DO NOTHING"))
        s = _ConnSession(conn)
        p, m = _manifest(tmp_path, volume=960)
        rel = imp._manifest_rel(p)
        await imp.upsert_issue_row(s, m, rel)
        assert (await _run(p, s, raw_dir))["imported"] == 2
        first = await one("SELECT id FROM documents WHERE external_id = '2010-960-1-7'")
        assert await one("SELECT verdict_filename FROM documents WHERE id = :d", d=first) == "TL_960-1_2010_bls-7-8"
        old = _new_files(raw_dir, "TL_960-1_2010_bls-7-8")
        assert all(q.exists() for q in old)

        m = load_manifest(p)
        m.articles[0].page_end = 9                                       # the correction
        save_manifest(m, p)
        files = imp._FileLog()
        counts = await import_manifest(p, session=s, read_bytes=lambda r: ISSUE, raw_dir=raw_dir, dry_run=False,
                                       workers=1, files=files)
        assert counts["imported"] == 2 and counts["renamed"] == 1 and counts["reimported"] == 1
        assert await one("SELECT id FROM documents WHERE external_id = '2010-960-1-7'") == first
        assert await one("SELECT verdict_filename FROM documents WHERE id = :d", d=first) == "TL_960-1_2010_bls-7-9"
        assert all(q.exists() for q in old)                              # until the commit
        assert files.apply_removals() == 2
        assert not any(q.exists() for q in old) and all(q.exists() for q in _new_files(raw_dir, "TL_960-1_2010_bls-7-9"))
    finally:
        await conn.rollback()
        await conn.close()
        await eng.dispose()


async def test_the_live_db_precheck_fails_loudly_when_the_test_ids_exist():
    class Taken:
        async def execute(self, stmt, params=None):
            return _Res(scalar=2)
    with pytest.raises(pytest.fail.Exception, match="already has the test ids"):
        await _test_ids_are_free(Taken())


# --- hefti: the hefti of each article in a bound volume, applied to frozen manifests (Task 23f) ----------------------

def _pdf_at(pages):
    """Like _pdf, but a page may be [(text, y), ...] (a cover's issue line stands below the margin band)."""
    d = fitz.open()
    for t in pages:
        page = d.new_page()
        for text_, y in ([(t, 72)] if isinstance(t, str) else t):
            if text_:
                page.insert_text((72, y), text_, fontsize=11)
    return d.tobytes()


VOLUME = _pdf_at(["TÍMARIT LÖGFRÆÐINGA", [("1. HEFTI 30. ÁRGANGUR APRÍL 1980", 240)],
                  f"1\nJón Jónsson\nFyrsta greinin\n{_PAD}", f"2\nFramhald.\n{_PAD}",
                  [("2. HEFTI 30. ÁRGANGUR ÁGÚST 1980", 240)],
                  f"248\nAnna Pálsdóttir\nÖnnur greinin\n{_PAD}", f"249\nFramhald.\n{_PAD}",
                  f"250\nPáll Pálsson\nÞriðja greinin\n{_PAD}"])


def _volume_manifest(root: Path, **over):
    p = root / "timarit_logfraedinga" / "1980_x_x.yaml"
    base = dict(source="timarit_logfraedinga", year=1980, volume=30, issue=None,
                label="Tímarit lögfræðinga, 30. árg. (1980)", file="x/TL 1980.pdf", files=["x/TL 1980.pdf"],
                status="imported", pages=8, sha256=sha256_bytes(VOLUME),
                page_map={"offset": 1, "segments": [[2, 3, -1], [5, 7, 243]]})
    base.update(over)
    m = IssueManifest(**base)
    m.articles = [
        ArticleEntry(title="Fyrsta greinin", authors=["Jón Jónsson"], article_type="Fræðigrein", page_start=1, page_end=2,
                     pdf_pages=[2, 3], lang="is", provenance={"title": "toc"}, confidence=0.9),
        ArticleEntry(title="Önnur greinin", authors=["Anna Pálsdóttir"], article_type="Fræðigrein", page_start=248,
                     page_end=249, pdf_pages=[5, 6], lang="is", provenance={"title": "llm"}, confidence=0.7),
        ArticleEntry(title="Þriðja greinin", authors=["Páll Pálsson"], article_type="Fræðigrein", page_start=250,
                     page_end=250, issue="1", pdf_pages=[7, 7], lang="is", provenance={"issue": "leitir"}, confidence=0.9),
        ArticleEntry(title="Utan skjals", page_start=400, pdf_pages=None, confidence=0.1),
    ]
    save_manifest(m, p)
    return p, m


def test_hefti_gives_unset_articles_their_hefti_and_changes_nothing_else(tmp_path, capsys):
    p, before = _volume_manifest(tmp_path)
    counts = imp.hefti_manifest(p, read_bytes=lambda rel: VOLUME, dry_run=False)
    after = load_manifest(p)
    assert [(a.issue, a.provenance.get("issue")) for a in after.articles] == [
        ("1", "page"), ("2", "page"), ("1", "leitir"), (None, None)]   # a set hefti stays, even against the page
    assert after.articles[3].analysis_notes == ["hefti greinarinnar var ekki skráð: engar síður eru skráðar á hana (pdf_pages)"]
    assert counts == {"assigned": 2, "unset": 1, "disagree": 1, "changed": 1}
    # nothing else moved: the issue's fields and every other field of every article
    for a in after.articles:
        a.issue = None
        a.provenance.pop("issue", None)
        a.analysis_notes = []
    for a in before.articles:
        a.issue = None
        a.provenance.pop("issue", None)
    assert after == before
    out = capsys.readouterr().out
    assert "1. hefti: pdf-síða 2 (bls. 1)" in out and "2. hefti: pdf-síða 5 (bls. 248)" in out
    assert "bls. 248 → 2. hefti" in out and "skráð 1. hefti (leitir), síðurnar segja 2. hefti" in out


def test_hefti_dry_run_writes_nothing(tmp_path, capsys):
    p, _ = _volume_manifest(tmp_path)
    raw = p.read_bytes()
    counts = imp.hefti_manifest(p, read_bytes=lambda rel: VOLUME, dry_run=True)
    assert p.read_bytes() == raw and counts["assigned"] == 2 and "changed" not in counts
    assert "bls. 1 → 1. hefti" in capsys.readouterr().out


def test_hefti_run_twice_changes_nothing_the_second_time(tmp_path):
    p, _ = _volume_manifest(tmp_path)
    imp.hefti_manifest(p, read_bytes=lambda rel: VOLUME, dry_run=False)
    once = p.read_bytes()
    counts = imp.hefti_manifest(p, read_bytes=lambda rel: VOLUME, dry_run=False)
    assert p.read_bytes() == once and counts.get("assigned", 0) == 0 and "changed" not in counts


def test_hefti_leaves_a_volume_whose_pdf_changed_since_its_analysis(tmp_path):
    p, _ = _volume_manifest(tmp_path, sha256="0" * 64)
    raw = p.read_bytes()
    assert imp.hefti_manifest(p, read_bytes=lambda rel: VOLUME, dry_run=False) == {"source_changed": 1}
    assert p.read_bytes() == raw


async def test_cmd_hefti_takes_only_bound_volumes(tmp_path, monkeypatch, capsys):
    drop, repo = tmp_path / "drop", tmp_path / "repo"
    (drop / "x").mkdir(parents=True)
    (drop / "x" / "TL 1980.pdf").write_bytes(VOLUME)
    (drop / "x" / "TL 2010_01.pdf").write_bytes(ISSUE)
    monkeypatch.setattr(imp, "DROP", drop)
    monkeypatch.setattr(imp, "REPO", repo)
    root = repo / imp.C.MANIFEST_ROOT
    vol, _ = _volume_manifest(root)
    issue, _ = _manifest(root, "2010_60_1.yaml")
    issue_raw = issue.read_bytes()
    await imp.cmd_hefti(_args(command="hefti"))
    assert load_manifest(vol).articles[1].issue == "2" and issue.read_bytes() == issue_raw
    assert "hefti: 1 bindi" in capsys.readouterr().out


def test_hefti_is_a_command(monkeypatch):
    assert _main(monkeypatch, ["hefti", "--dry-run", "--source", "timarit_logfraedinga"]).command == "hefti"


async def test_an_article_given_its_hefti_is_imported_under_a_new_id_and_name_and_its_old_row_is_left_stale(tmp_path,
                                                                                                         raw_dir):
    """What a re-import does after `hefti` (Task 23f): the id and the file name carry the hefti now, so the upsert
    makes a new row; the row stored under the old id is no longer named by the manifest (counted orphaned; --prune
    deletes it). The citation names the hefti."""
    p, _ = _volume_manifest(tmp_path)
    imp.hefti_manifest(p, read_bytes=lambda rel: VOLUME, dry_run=False)
    old = [("1980-30-x-1", ISSUE_ID, "TL_30-x_1980_bls-1-2"), ("1980-30-x-248", ISSUE_ID, "TL_30-x_1980_bls-248-249"),
           ("1980-30-1-250", ISSUE_ID, "TL_30-1_1980_bls-250")]
    session = _Session(issue_row=(ISSUE_ID, "an older manifest"), docs=old)
    counts = await _run(p, session, raw_dir, read=lambda rel: VOLUME)
    ups = [(params["external_id"], params["verdict_filename"]) for _, params in session.upserts()]
    assert ups == [("1980-30-1-1", "TL_30-1_1980_bls-1-2"), ("1980-30-2-248", "TL_30-2_1980_bls-248-249"),
                   ("1980-30-1-250", "TL_30-1_1980_bls-250")]
    assert counts["orphaned"] == 2 and counts["reimported"] == 1
    md = (_md_dir(raw_dir) / "timarit_logfraedinga" / "TL_30-2_1980_bls-248-249.md").read_text(encoding="utf-8")
    assert "Tímarit lögfræðinga, 30. árg. 2. hefti (1980), bls. 248–249" in md


def test_article_pdf_bytes_appends_extra_pages_from_other_files_in_order():
    """Úlfljótur 1995/1996: the end of an article is on the first page of the next file."""
    m = IssueManifest(source="ulfljotur", year=1996, volume=49, issue=None, label="L", file=None)
    own = _pdf([f"74\nLogi byrjar\n{_PAD}"])
    nxt = _pdf([f"75\nLoki Loga og Hákon byrjar\n{_PAD}", f"76\nHákon heldur áfram\n{_PAD}"])
    files = {"310.pdf": own, "254.pdf": nxt}
    a = ArticleEntry(source_file="310.pdf", pdf_pages=[0, 0], extra_pages=[["254.pdf", 0, 0]])
    pages = _pages_of(article_pdf_bytes(m, a, files.__getitem__))
    assert len(pages) == 2 and "Logi byrjar" in pages[0] and "Loki Loga" in pages[1] and "Hákon heldur" not in " ".join(pages)
    # `None` means the article's own file (an out-of-order issue PDF, Úlfljótur 2002/1)
    b = ArticleEntry(source_file="254.pdf", pdf_pages=[1, 1], extra_pages=[[None, 0, 0]])
    pages = _pages_of(article_pdf_bytes(m, b, files.__getitem__))
    assert "Hákon heldur" in pages[0] and "Loki Loga" in pages[1]
    # an issue PDF works the same way
    m2 = IssueManifest(source="ulfljotur", year=2002, volume=55, issue="1", label="L", file="issue.pdf")
    c = ArticleEntry(pdf_pages=[0, 0], extra_pages=[[None, 1, 1]])
    assert len(_pages_of(article_pdf_bytes(m2, c, lambda rel: nxt))) == 2
