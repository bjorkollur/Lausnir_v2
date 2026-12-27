"""Read regulations and rules out of the scanned volumes of Stjórnartíðindi, section B, to 2000.

Input: the volumes in Lausnir_Data/Urlausnir/Stjórnartíðindi/B-deild (read only). Output: one JSON file for each
regulation in {RAW_DIR}/reglugerdir/bdeild/, which scripts/import_reglugerdir.py takes into the regulation collection:
as the text of those no website has, and for the date and the printed pages of the others. Tariffs, by-laws, notices,
charters of funds and accounts are left out. A regulation whose number reglugerd.is has under another name is not
written, for a wrong number is worse than a gap; it is listed in cache/stjornartidindi/skipped-b-*.json with whatever else
could not be read. Nothing is written to the database here.

    uv run --env-file .env python scripts/read_bdeild.py --years 1962 --dry-run
    uv run --env-file .env python scripts/read_bdeild.py --years 1930-2000
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent))

from engine.processors import stjornartidindi_b as b
from engine.processors.reglugerd_parser import external_id
from import_stjornartidindi import read_year, scan_of, volumes, years_of
from read_domasafn import data_dir

log = logging.getLogger(__name__)

FOLDER = "Stjórnartíðindi/B-deild"
# As stjornartidindi_corrections.json: "81/1962" → date, title, `at` or `no_such_act`, checked against the picture of the page.
CORRECTIONS = Path(__file__).with_name("bdeild_corrections.json")


def records_dir() -> Path:
    return data_dir() / "raw" / "reglugerdir" / "bdeild"


def read_records(year: int, paths: list[Path], corrections: dict[str, dict], catalog: dict[str, str | None]) -> tuple[list[dict], list[dict], int]:
    """(records, what could not be used, number of documents of other kinds) of one year."""
    records, skipped, other = [], [], 0
    unlisted: list[dict] = []
    false = {int(k.split("/")[0]) for k, c in corrections.items() if k.endswith(f"/{year}") and c.get("no_such_act")}

    def tidy(acts, pages) -> None:
        b.drop(acts, false)
        unlisted.extend(b.tidy(acts, pages, false))

    acts, where = read_year(year, paths, corrections, both_tables=True, tidy=tidy)
    skipped += [{"number": f"?/{year}", "title": x["title"], "why": "not in the table of contents", "problems": [f"after nr. {x['after']}, p. {x['page']}, margin {x['margin']}"]} for x in unlisted]
    for act, reading in acts:
        number = f"{act.entry.nr}/{year}"
        by_hand = corrections.get(number, {})
        reading.date = b.date_of(act, reading.date, year)
        why = b.why_not(act, reading)
        if why == "not a regulation" and "title" not in by_hand:
            other += 1
            if b.regulation_kind(catalog.get(number) or ""):
                skipped.append({"number": number, "title": reading.title or act.entry.title, "why": "the catalogue has a regulation with this number", "catalog": catalog[number]})
            continue
        if why and not (why == "no date" and "date" in by_hand) and why != "not a regulation":
            skipped.append({"number": number, "title": reading.title or act.entry.title, "why": why, "problems": reading.problems})
            continue
        if reading.date is None:
            reading.date = act_date(by_hand)
        r = b.record(act, reading, year, scan_of(act, where, FOLDER))
        put_right = {k: by_hand[k] for k in ("title", "date") if k in by_hand}
        if put_right:
            r["as_read"] = {k: r[k] for k in put_right}
            r |= put_right
            r |= {"kind": b.regulation_kind(r["title"]), "amends": b.amended(r["title"])}
        if not put_right.get("title") and not b.same_name(r["title"], catalog.get(number)):
            skipped.append({"number": number, "title": r["title"], "why": "the catalogue has another name for this number", "catalog": catalog[number]})
            continue
        records.append(r)
    return records, skipped, other


def act_date(by_hand: dict):
    from datetime import date
    return date.fromisoformat(by_hand["date"])


def _read(job: tuple) -> tuple[list[dict], list[dict], int]:
    return read_records(*job)


def run(years: set[int], *, catalog: dict[str, str | None], corrections: dict[str, dict], workers: int = 6, dry_run: bool = False) -> dict:
    jobs = [(year, paths, {k: v for k, v in corrections.items() if k.endswith(f"/{year}")}, {k: v for k, v in catalog.items() if k.endswith(f"/{year}")})
            for year, paths in sorted(volumes(FOLDER).items()) if year in years]
    kinds, skipped, written = Counter(), [], 0
    folder = records_dir()
    if not dry_run:
        folder.mkdir(parents=True, exist_ok=True)

    def take(year: int, result: tuple) -> None:
        nonlocal written
        records, missed, other = result
        kinds.update(r["kind"] for r in records)
        skipped.extend(missed)
        if not dry_run:
            for old in folder.glob(f"*-{year}.json"):
                if old.stem not in {external_id(r["number"]) for r in records}:
                    old.unlink()                    # written by an earlier run under a number since put right
            for r in records:
                (folder / f"{external_id(r['number'])}.json").write_text(json.dumps(r, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
                written += 1
        log.info("%d: %d regulations, %d other documents, %d not used", year, len(records), other, len(missed))

    if workers == 1:
        for job in jobs:
            take(job[0], _read(job))
    else:
        with ProcessPoolExecutor(workers) as pool:
            for job, result in zip(jobs, pool.map(_read, jobs)):
                take(job[0], result)
    return {"written": written, "kinds": kinds, "skipped": skipped}


def catalog_names() -> dict[str, str | None]:
    from import_reglugerdir import load_catalog
    return {number: row.get("title") for number, row in load_catalog()[0].items()}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--years", required=True, help="1987, 1930-2000 or a list of such")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    corrections = json.loads(CORRECTIONS.read_text(encoding="utf-8")) if CORRECTIONS.exists() else {}
    out = run(years_of(args.years), catalog=catalog_names(), corrections=corrections, workers=args.workers, dry_run=args.dry_run)
    log.info("%s; %d written%s", dict(out["kinds"]), out["written"], " (dry run)" if args.dry_run else "")
    for why, n in Counter(x["why"] for x in out["skipped"]).most_common():
        log.info("   %5d  %s", n, why)
    for x in out["skipped"]:
        log.info("   skipped %s %s: %s%s", x["number"], x["title"][:80], x["why"], f" ({x['catalog'][:80]})" if x.get("catalog") else "")
    if not args.dry_run:
        report = data_dir() / "cache" / "stjornartidindi" / f"skipped-b-{args.years}.json"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(out["skipped"], ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
