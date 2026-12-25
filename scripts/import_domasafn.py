"""Import the rulings of the printed volumes: Hæstaréttardómar 1920–1998 and Félagsdómur 1939–1999.

Input: the volumes' lines (scripts/read_domasafn.py) and the list of rulings from urlausnir.is
(raw/urlausnir/{409,949}/listi.json), which says on which pages each ruling stands. Later rulings come from the
courts' own websites and are left out here. A ruling that cannot be cut cleanly out of its volume is not imported
but listed in cache/domasafn/skipped-{source}.json. Rerunning updates the same documents.

    uv run --env-file .env python scripts/import_domasafn.py --source haestirettur --years 1964 --dry-run
    uv run --env-file .env python scripts/import_domasafn.py                                  # everything

Afterwards: backfill_passages.py, build_citations.py --all, build_citations.py --relink-unresolved.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sys
import uuid
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent))

from sqlalchemy import case, func, null as sa_null, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

import engine.database.connection as _db_conn
from engine.config.sources import SourceConfig, get_config
from engine.database.connection import init_db
from engine.database.models import Document, Source
from engine.processors import domasafn
from engine.processors.renderer import unique_verdict_filename, verdict_filename, write_markdown
from engine.processors.validator import validate
from read_domasafn import cache_dir, data_dir

log = logging.getLogger(__name__)

# source → (number in the list of urlausnir.is, volume name, folder, the court's own website takes over here)
VOLUMES = {
    "haestirettur": ("409", "Hæstaréttardómar", "Haestirettur_1920-2002", "1999-01-01"),
    "felagsdomur": ("949", "Félagsdómur", "Félagsdómur", "2000-01-01"),
}
_TYPES = {"dómur": "Dómur", "úrskurður": "Úrskurður", "ákvörðun": "Ákvörðun"}
# The prosecuting authority as a party, through a century of names and the scanner's misreadings.
_PROSECUTION = re.compile(r"^\W*(?:\d\W+)?(?:[ÁA]\s?k[æa]ruvald|R\w{0,4}t+v[íi]s|Valdstj[óo]rn|R[íi]kissaks[óo]kn)", re.I)
_APPEAL_BY_KAERA = re.compile(r"^.{0,60}?\bM[áa]li?\s+þ\w+\s+.{0,80}?me[ðd]\s+k[æa]ru|\bMe[ðd]\s+k[æa]ru\b|\bs[óo]knara[ðd]ili\b", re.I | re.S)


def wanted(rows: list[dict], config: SourceConfig) -> list[dict]:
    end = VOLUMES[config.short_name][3]
    return [x for x in rows if x.get("bls_fremsta") and x.get("bls_seinasta") and x.get("dagsetning") and x["dagsetning"] < end]


def _numbers_as_printed(ruling: domasafn.Ruling) -> list[str]:
    """Joined cases in the order they are printed; the list has them sorted as text.

    A number from a year after the ruling is an error in the list when the print says otherwise."""
    numbers = list(ruling.row.get("malsnr") or [])
    head = " ".join(x.text for x in ruling.lines[:8])
    given = int(ruling.row["dagsetning"][:4])
    for i, n in enumerate(numbers):
        no, _, year = n.partition("/")
        printed = re.search(rf"(?<!\d){re.escape(no)}/(\d{{4}})(?!\d)", head)
        if year.isdigit() and int(year) > given and printed and int(printed[1]) <= given:
            numbers[i] = f"{no}/{printed[1]}"

    def place(number: str) -> int:
        m = re.search(rf"(?<!\d){re.escape(number)}(?!\d)", head)
        return m.start() if m else len(head)

    return sorted(numbers, key=place)


def _case_type(reading: domasafn.Reading, config: SourceConfig) -> str | None:
    """The classification island.is gives newer rulings, read from the print: it says "Kærumál" and who prosecutes."""
    if config.short_name != "haestirettur":
        return None
    kaera = any("kærumál" in k.lower() for k in reading.keywords or []) or _APPEAL_BY_KAERA.search((reading.body or "")[:500])
    prosecuted = any(_PROSECUTION.match(p["name"]) for p in reading.plaintiffs or [])
    return f"{'Kært' if kaera else 'Áfrýjað'} {'sakamál' if prosecuted else 'einkamál'}"


def _scan(ruling: domasafn.Ruling, folder: str) -> list[dict]:
    def path(name: str) -> str:
        return f"Domstolar/{folder}/{name}.pdf"

    if ruling.first is None or ruling.last is None:
        return []
    (a, i), (b, j) = ruling.first, ruling.last
    if a == b:
        return [{"file": path(a), "first": i, "last": j}]
    return [{"file": path(a), "first": i, "last": None}, {"file": path(b), "first": 0, "last": j}]


def build_document(ruling: domasafn.Ruling, reading: domasafn.Reading, *, source_id: uuid.UUID, config: SourceConfig) -> Document:
    body_id, _, folder, _ = VOLUMES[config.short_name]
    row, numbers = ruling.row, _numbers_as_printed(ruling)
    volume, page = map(int, row["bls_fremsta"].split(":"))
    doc = Document(
        id=uuid.uuid4(), source_id=source_id, external_id=f"domasafn-{body_id}-{ruling.id}", url=None,
        raw_api_data={"origin": "Prentað dómasafn, skannað; efnisskrá: urlausnir.is", "listi": row, "case_numbers": numbers,
                      "heading": reading.heading, "scan": _scan(ruling, folder)},
        case_number=numbers[0] if numbers else None, document_date=date.fromisoformat(row["dagsetning"]),
        court=config.abbreviation, verdict_type=_TYPES.get(row.get("tegund") or "", config.verdict_type_default),
        instance_tier=config.instance_tier, case_type=_case_type(reading, config),
        plaintiffs=reading.plaintiffs, defendants=reading.defendants, keywords=reading.keywords, summary=reading.summary,
        body_text=reading.body, lower_body_text=reading.lower,
        volume=volume, page_start=page, page_end=int(row["bls_seinasta"]), page_offsets=reading.page_offsets or None,
    )
    doc.validation_errors = validate(doc, config) or None
    return doc


def _years(name: str) -> tuple[int, int]:
    m = re.search(r"(\d{4})(?:-(\d{4}))?", name)
    return int(m[1]), int(m[2] or m[1])


def _read(job: tuple[str, tuple[int, int], list[Path], list[dict]]) -> list[tuple[domasafn.Ruling, domasafn.Reading]]:
    """The rulings of one year or volume (runs in a worker process)."""
    source, _, paths, rows = job
    pages = domasafn.printed_pages([json.loads(p.read_text(encoding="utf-8")) for p in paths])
    return [(r, domasafn.read_ruling(r.lines, has_lower=get_config(source).has_lower_court)) for r in domasafn.cut_rulings(pages, rows)]


def jobs(config: SourceConfig, years: tuple[int, int] | None) -> list[tuple]:
    body_id, name, _, _ = VOLUMES[config.short_name]
    rows = wanted(json.loads((data_dir() / "raw" / "urlausnir" / body_id / "listi.json").read_text(encoding="utf-8"))["listi"], config)
    volumes: dict[tuple[int, int], list[Path]] = defaultdict(list)
    for p in sorted(cache_dir().glob(f"{name} *.json")):
        volumes[_years(p.stem)].append(p)
    out = []
    for span, paths in sorted(volumes.items()):
        mine = [x for x in rows if span[0] <= int(x["bls_fremsta"][:4]) <= span[1]]
        if mine and (years is None or span[0] <= years[1] and years[0] <= span[1]):
            out.append((config.short_name, span, paths, mine))
    return out


def _v(value: Any) -> Any:
    return sa_null() if value is None else value


_COLUMNS = ("id", "source_id", "external_id", "url", "raw_api_data", "case_number", "document_date", "court", "verdict_type", "instance_tier",
            "case_type", "plaintiffs", "defendants", "keywords", "summary", "body_text", "lower_body_text", "volume", "page_start",
            "page_end", "page_offsets", "validation_errors", "verdict_filename")


async def _upsert(session, doc: Document) -> None:
    stmt = pg_insert(Document).values(**{c: _v(getattr(doc, c)) for c in _COLUMNS})
    changed = {c: stmt.excluded[c] for c in _COLUMNS if c not in ("id", "source_id", "external_id")}
    # Passages carry page numbers, and their staleness check only sees the text.
    changed["passage_hash"] = case((Document.page_offsets.is_distinct_from(stmt.excluded.page_offsets), None), else_=Document.passage_hash)
    changed["updated_at"] = func.now()
    await session.execute(stmt.on_conflict_do_update(constraint="uq_doc_source_external", set_=changed))


async def run(source: str, years: tuple[int, int] | None, *, dry_run: bool, workers: int) -> None:
    config = get_config(source)
    todo = jobs(config, years)
    async with _db_conn.AsyncSessionLocal() as session:
        source_id = (await session.execute(select(Source.id).where(Source.short_name == source))).scalar_one()
        named = dict((await session.execute(select(Document.external_id, Document.verdict_filename).where(
            Document.source_id == source_id, Document.verdict_filename.isnot(None)))).all())
    taken = set(named.values())
    skipped, seen, flags = [], Counter(), Counter()
    with ProcessPoolExecutor(workers) as pool:
        for (_, span, _, _), rulings in zip(todo, pool.map(_read, todo)):
            async with _db_conn.AsyncSessionLocal() as session:
                for ruling, reading in rulings:
                    if ruling.problems or not reading.body:
                        skipped.append({**ruling.row, "problems": ruling.problems or ["no text"]})
                        continue
                    doc = build_document(ruling, reading, source_id=source_id, config=config)
                    seen[doc.verdict_type] += 1
                    flags.update(f"{e['field']}: {re.sub(r'[0-9]+', 'N', e['message'])}" for e in doc.validation_errors or [])
                    if dry_run:
                        continue
                    doc.verdict_filename = named.get(doc.external_id) or unique_verdict_filename(verdict_filename(doc, config), taken)
                    taken.add(doc.verdict_filename)
                    await _upsert(session, doc)
                    write_markdown(doc, config, vf=doc.verdict_filename)
                await session.commit()
            log.info("%s %s: %d rulings", source, "-".join(map(str, sorted(set(span)))), len(rulings))
    log.info("%s: %s, %d skipped%s", source, dict(seen), len(skipped), " (dry run, nothing written)" if dry_run else "")
    for flag, n in flags.most_common(12):
        log.info("   %5d  %s", n, flag)
    for x in skipped:
        log.info("   skipped %s %s %s: %s", x["bls_fremsta"], x.get("malsnr"), x["dagsetning"], ", ".join(x["problems"]))
    if not dry_run and years is None:
        (cache_dir() / f"skipped-{source}.json").write_text(json.dumps(skipped, ensure_ascii=False, indent=1), encoding="utf-8")


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=sorted(VOLUMES), help="one court only")
    ap.add_argument("--years", help="1964 or 1964-1966 (the whole volume where one covers several years)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=5)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    await init_db()
    for source in [args.source] if args.source else sorted(VOLUMES, reverse=True):
        await run(source, _years(args.years) if args.years else None, dry_run=args.dry_run, workers=args.workers)


if __name__ == "__main__":
    asyncio.run(main())
