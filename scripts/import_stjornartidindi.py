"""Import the acts of Stjórnartíðindi, section A, from the scanned volumes: every act as it was first printed.

Input: the volumes in Lausnir_Data/Urlausnir/Stjórnartíðindi/A-deild (read only), which carry a text layer. The
parsing is in engine/processors/stjornartidindi.py; volumes that scripts/read_stjornartidindi.py has read again are
taken from its cache instead of the text layer, and stjornartidindi_corrections.json puts right what neither read. The collection begins in 1930, with three older acts that rulings
still cite (OLDER). Budgets and notices about sessions of
parliament and the absence of the head of state are left out. An act that cannot be found in its volume is not
imported but listed in cache/stjornartidindi/skipped-*.json. Rerunning updates the same documents.

    uv run --env-file .env python scripts/import_stjornartidindi.py --years 1987 --dry-run
    uv run --env-file .env python scripts/import_stjornartidindi.py --years 1905,1919,1922,1930-2000

Afterwards: backfill_fts_is.py, backfill_passages.py and backfill_cited_provisions.py, each with --source stjornartidindi_a.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sys
import uuid
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent))

from sqlalchemy import case, func, null as sa_null, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

import engine.database.connection as _db_conn
from engine.config.sources import get_config
from engine.database.connection import init_db
from engine.database.models import Document, Source
from engine.processors import stjornartidindi as st
from engine.processors.renderer import unique_verdict_filename, verdict_filename, write_markdown
from engine.processors.validator import validate
from read_domasafn import data_dir
from read_stjornartidindi import layer_words, page_words, words_file

log = logging.getLogger(__name__)

SOURCE = "stjornartidindi_a"
FOLDER = "Stjórnartíðindi/A-deild"
FIRST_YEAR = 1930
# Repealed acts from before that which rulings still cite: prescription, boundaries of land, sale of goods.
OLDER = {1905: {14}, 1919: {41}, 1922: {39}}
# What the scanner got wrong and was checked against the picture of the page: "59/1932" → date, title, `at`, the printed
# page and height where an act begins whose heading was missed altogether, or `no_such_act`, a number the index was misread to give. What was read is kept in raw_api_data["as_read"].
CORRECTIONS: dict[str, dict] = json.loads(Path(__file__).with_name("stjornartidindi_corrections.json").read_text(encoding="utf-8"))
_COLUMNS = ("id", "source_id", "external_id", "url", "raw_api_data", "case_number", "document_date", "court", "verdict_type", "instance_tier",
            "summary", "body_text", "provisions", "text_status", "page_start", "page_end", "page_offsets", "validation_errors", "verdict_filename")


def years_of(said: str) -> set[int]:
    """"1987", "1930-2000" or a list of such."""
    years: set[int] = set()
    for part in said.split(","):
        first, _, last = part.partition("-")
        years |= set(range(int(first), int(last or first) + 1))
    return years


def volumes(folder: str = FOLDER) -> dict[int, list[Path]]:
    """The scanned volumes of each year up to 2000; later years come from the gazette's own website."""
    out: dict[int, list[Path]] = {}
    for path in sorted((data_dir() / "Urlausnir" / folder).glob("*.pdf")):
        m = re.search(r"\b(1[89]\d\d|2000)\b", path.stem)
        if m:
            out.setdefault(int(m[1]), []).append(path)
    return out


def without_false(entries: dict[int, st.Entry], year: int, corrections: dict[str, dict] | None = None) -> dict[int, st.Entry]:
    known = CORRECTIONS if corrections is None else corrections
    return {nr: e for nr, e in entries.items() if not known.get(f"{nr}/{year}", {}).get("no_such_act")}


def read_year(year: int, paths: list[Path], corrections: dict[str, dict] | None = None, *,
              both_tables: bool = False, tidy: Callable[[list[st.Act], dict[int, st.Sheet]], object] | None = None) -> tuple[list[tuple[st.Act, st.Reading]], dict[int, tuple[str, int]]]:
    """Every act of a year, and for each printed page the file and the place in it. Section B (read_bdeild.py) has
    corrections of its own, and where Tesseract has read the volume again it takes the table of contents from both
    readings; section A was corrected by hand against Tesseract's reading alone. `tidy` moves lines between the
    documents before they are read."""
    known = CORRECTIONS if corrections is None else corrections
    pages: dict[int, st.Sheet] = {}
    where: dict[int, tuple[str, int]] = {}
    entries: dict[int, st.Entry] = {}
    tables: list[tuple[Path, list[list[tuple]], int]] = []
    for path in paths:
        words = page_words(path)
        sheets = [st.lay_out(w) for w in words]
        numbers = st.number_sheets(sheets)
        for i, n in enumerate(numbers):
            if n and n not in pages:
                pages[n], where[n] = sheets[i], (path.name, i)
        tables.append((path, words, min(next((i for i, n in enumerate(numbers) if n), 0), 60)))
    top = max(pages, default=0)                 # of all the parts: the table in the first covers the others
    for path, words, first in tables:
        table = st.read_index(words[2:first])
        if both_tables and words_file(path).exists():
            table = st.agree(st.within(table, top), st.within(st.read_index(layer_words(path, range(2, first))), top))
        for e in table:
            entries.setdefault(e.nr, e)
    by_hand = {int(name.split("/")[0]): tuple(c["at"]) for name, c in known.items() if name.endswith(f"/{year}") and "at" in c}
    acts = st.cut(pages, sorted(without_false(entries, year, known).values(), key=lambda e: e.nr), fill=True, by_hand=by_hand)
    if tidy:
        tidy(acts, pages)
    return [(a, st.read_act(a, year)) for a in sorted(acts, key=lambda a: a.entry.nr)], where


def _read(job: tuple[int, list[Path]]) -> tuple[list, dict]:
    return read_year(*job)


def scan_of(act: st.Act, where: dict[int, tuple[str, int]], folder: str = FOLDER) -> list[dict]:
    """The act's pages in the scanned volume, for the reader (engine/processors/stored_pdf.py)."""
    out: list[dict] = []
    for page in sorted({line.page for line in act.lines}):
        name, i = where[page]
        if out and out[-1]["file"].endswith("/" + name) and out[-1]["last"] == i - 1:
            out[-1]["last"] = i
        else:
            out.append({"file": f"{folder}/{name}", "first": i, "last": i})
    return out


def why_not(act: st.Act, reading: st.Reading, year: int) -> str | None:
    """Why an act does not go in, or None."""
    if year < FIRST_YEAR and act.entry.nr not in OLDER.get(year, ()):
        return f"before {FIRST_YEAR}"
    if st.left_out(reading.title) or st.left_out(act.entry.title):
        return "left out"
    if not act.lines:
        return "not found in the volume"
    if reading.date is None:
        return "no date"
    if len(reading.body) < 40:
        return "no text"
    return None


def corrected(reading: st.Reading, by_hand: dict | None) -> st.Reading:
    if not by_hand or not {"date", "title"} & set(by_hand):
        return reading
    title = by_hand.get("title", reading.title)
    when = date.fromisoformat(by_hand["date"]) if "date" in by_hand else reading.date
    return replace(reading, title=title, kind=st.kind_of(title), date=when)


def build_document(act: st.Act, reading: st.Reading, year: int, where: dict[int, tuple[str, int]], *, source_id: uuid.UUID,
                   was: st.Reading | None = None) -> Document:
    config = get_config(SOURCE)
    e = act.entry
    doc = Document(
        id=uuid.uuid4(), source_id=source_id, external_id=f"a-{year}-{e.nr:03d}", url=None,
        raw_api_data={"origin": "Stjórnartíðindi, A-deild, skannað bindi", "index": {"nr": e.nr, "day": e.day, "month": e.month, "title": e.title, "first": e.first, "last": e.last},
                      "preamble": reading.preamble, "problems": reading.problems, "scan": scan_of(act, where)},
        case_number=f"{e.nr}/{year}", document_date=reading.date, court=config.abbreviation, verdict_type=reading.kind,
        instance_tier=config.instance_tier, summary=reading.title, body_text=reading.body, provisions=reading.provisions or None,
        text_status="original", page_start=act.lines[0].page, page_end=act.lines[-1].page, page_offsets=reading.page_offsets or None,
    )
    was = was or reading
    if as_read := {k: str(v) for k, v, now in (("date", was.date, reading.date), ("title", was.title, reading.title)) if v != now}:
        doc.raw_api_data["as_read"] = as_read
    doc.validation_errors = [*validate(doc, config), *({"field": "text", "message": p} for p in reading.problems)] or None
    return doc


def _v(value: Any) -> Any:
    return sa_null() if value is None else value


async def ensure_source(session) -> uuid.UUID:
    found = (await session.execute(select(Source.id).where(Source.short_name == SOURCE))).scalar_one_or_none()
    if found:
        return found
    row = Source(short_name=SOURCE, display_name=get_config(SOURCE).display_name, base_url="https://www.stjornartidindi.is")
    session.add(row)
    await session.commit()
    return row.id


async def _upsert(session, doc: Document) -> None:
    stmt = pg_insert(Document).values(**{c: _v(getattr(doc, c)) for c in _COLUMNS})
    changed = {c: stmt.excluded[c] for c in _COLUMNS if c not in ("id", "source_id", "external_id")}
    # Passages carry page numbers, and their staleness check only sees the text; the word list follows the text.
    changed["passage_hash"] = case((Document.page_offsets.is_distinct_from(stmt.excluded.page_offsets), None), else_=Document.passage_hash)
    changed["fts_is"] = case((Document.body_text.is_distinct_from(stmt.excluded.body_text) | Document.summary.is_distinct_from(stmt.excluded.summary), None),
                             else_=Document.fts_is)
    changed["updated_at"] = func.now()
    await session.execute(stmt.on_conflict_do_update(constraint="uq_doc_source_external", set_=changed))


async def run(years: str, *, dry_run: bool, workers: int) -> None:
    config = get_config(SOURCE)
    todo = [(year, paths) for year, paths in sorted(volumes().items()) if year in years_of(years)]
    source_id, named = uuid.uuid4(), {}
    if not dry_run:
        await init_db()
        async with _db_conn.AsyncSessionLocal() as session:
            source_id = await ensure_source(session)
            named = dict((await session.execute(select(Document.external_id, Document.verdict_filename).where(
                Document.source_id == source_id, Document.verdict_filename.isnot(None)))).all())
    taken = set(named.values())
    kinds, out, flags, skipped = Counter(), Counter(), Counter(), []
    with ProcessPoolExecutor(workers) as pool:
        for (year, _), (acts, where) in zip(todo, pool.map(_read, todo)):
            n = 0
            docs = []
            for act, read in acts:
                reading = corrected(read, CORRECTIONS.get(f"{act.entry.nr}/{year}"))
                why = why_not(act, reading, year)
                if why:
                    out[why] += 1
                    if why not in ("left out", f"before {FIRST_YEAR}"):
                        skipped.append({"act": f"{act.entry.nr}/{year}", "title": reading.title or act.entry.title, "why": why, "problems": reading.problems})
                    continue
                docs.append(build_document(act, reading, year, where, source_id=source_id, was=read))
            for doc in docs:
                kinds[doc.verdict_type] += 1
                flags.update(re.sub(r"[0-9]+", "N", f"{e['field']}: {e['message'][:60]}") for e in doc.validation_errors or [])
            if not dry_run:
                async with _db_conn.AsyncSessionLocal() as session:
                    for doc in docs:
                        doc.verdict_filename = named.get(doc.external_id) or unique_verdict_filename(verdict_filename(doc, config), taken)
                        taken.add(doc.verdict_filename)
                        try:
                            async with session.begin_nested():
                                await _upsert(session, doc)
                        except Exception as exc:          # one act must not stop a year, but it must be seen
                            skipped.append({"act": doc.case_number, "title": doc.summary, "why": f"database: {str(exc)[:200]}", "problems": []})
                            continue
                        write_markdown(doc, config, vf=doc.verdict_filename)
                        n += 1
                    await session.commit()
            log.info("%d: %d acts%s", year, len(docs), "" if dry_run else f", {n} written")
    log.info("%s; %s%s", dict(kinds.most_common()), dict(out), " (dry run, nothing written)" if dry_run else "")
    for flag, n in flags.most_common(14):
        log.info("   %5d  %s", n, flag)
    for x in skipped:
        log.info("   skipped %s %s: %s", x["act"], x["title"][:80], x["why"])
    if not dry_run:
        folder = data_dir() / "cache" / "stjornartidindi"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"skipped-{years}.json").write_text(json.dumps(skipped, ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--years", required=True, help="1987, 1930-2000 or a list of such")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    asyncio.run(run(args.years, dry_run=args.dry_run, workers=args.workers))


if __name__ == "__main__":
    main()
