"""Import rulings of Landsréttur and the district courts that the weekly update has passed by.

The weekly update reads the newest pages of island.is and stops at the first page it knows, so a ruling published late
under an older date stays out. urlausnir.is lists them: raw/urlausnir/{body}/listi.json (scripts/fetch_urlausnir.py)
gives the address on island.is, and the ruling itself is fetched from there, with its parties, keywords and PDF, under
the same identifier as the weekly update uses. Rerunning fetches nothing twice.

    uv run --env-file .env python scripts/import_island_missing.py --source landsrettur --dry-run
    uv run --env-file .env python scripts/import_island_missing.py --source heradsdomstolar

Answers are kept in cache/island/{id}.json. Afterwards: backfill_passages.py --source ..., then build_citations.py --all.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import logging
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import select, update

import engine.database.connection as _db_conn
from engine.config.sources import get_config
from engine.database.connection import init_db
from engine.database.models import Document, Source

log = logging.getLogger(__name__)

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; Lausnir/2.0; +https://lausnir.is)"}
DELAY = 2.0
PAUSES = (30, 60, 180)                 # seconds to wait when the server is busy
BODIES = {"landsrettur": [3416], "heradsdomstolar": list(range(33306, 33314))}
FIELDS = ("title", "court", "caseNumber", "verdictDate", "keywords", "presentings")
_ADDRESS = re.compile(r"^https?://(?:www\.)?island\.is/domar/([\w-]+)$")
# The courts' own sites, before the move to island.is: the same identifier without the "g-".
_OLD_ADDRESS = re.compile(r"^https?://(?:www\.)?(?:heradsdomstolar|landsrettur)\.is/.*\bid=([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})", re.I)


def _data_dir() -> Path:
    return Path(os.environ["DATA_DIR"])


def wanted(rows: list[dict], known: set[str]) -> list[str]:
    """The identifiers on island.is of the listed rulings that we do not have."""
    ids = []
    for address in (r.get("html_slod") or "" for r in rows):
        if m := _ADDRESS.match(address):
            ids.append(m[1])
        elif m := _OLD_ADDRESS.match(address):
            ids.append(f"g-{m[1].lower()}")
    return [i for i in dict.fromkeys(ids) if i not in known]


def list_item(ident: str, detail: dict) -> dict[str, Any]:
    """What the list of rulings would have said about this one."""
    return {"id": ident, **{f: detail.get(f) for f in FIELDS}}


def same_ruling(a: str | None, b: str | None) -> bool:
    """The same text under another identifier: nearly every word, counted, is shared."""
    x, y = (Counter(re.findall(r"\w+", (t or "").lower())) for t in (a, b))
    return bool(x and y) and (x & y).total() >= 0.97 * max(x.total(), y.total())


def twin(new: tuple[str | None, str | None], here: list) -> Any | None:
    """The document (number, identifier, text) that is this same ruling. Sister cases share the text, not the number."""
    number, text = new
    return next((d for d in here if d[0] == number and same_ruling(d[2], text)), None)


async def fetch(client: Any, ids: list[str], cache: Path, *, delay: float = DELAY, pauses: tuple[float, ...] = PAUSES) -> dict[str, int]:
    """One ruling at a time. One that has been taken down is skipped, a busy server is given time, a refusal stops the run."""
    gone = cache / "gone.txt"                                  # delete it to ask for these again
    known_gone = set(gone.read_text().split()) if gone.exists() else set()
    todo = [i for i in ids if i not in known_gone and not (cache / f"{i}.json").exists()]
    done = {"fetched": 0, "gone": 0}
    if not todo:
        return done
    cache.mkdir(parents=True, exist_ok=True)
    m = re.search(r'"buildId":"([^"]+)"', (await client.get("https://island.is/domar")).text)
    if not m:
        raise RuntimeError("island.is/domar has no buildId")
    for n, ident in enumerate(todo, 1):
        await asyncio.sleep(delay)
        url = f"https://island.is/_next/data/{m.group(1)}/domar/{ident}.json"
        r = await client.get(url)
        for pause in pauses:
            if r.status_code not in (500, 502, 503, 504):
                break
            log.info("island.is answered %d; waiting %s s", r.status_code, pause)
            await asyncio.sleep(pause)
            r = await client.get(url)
        if r.status_code == 404:
            log.info("%s is no longer on island.is", ident)
            done["gone"] += 1
            with gone.open("a", encoding="utf-8") as f:
                f.write(f"{ident}\n")
            continue
        if r.status_code != 200:
            raise RuntimeError(f"island.is answered {r.status_code} for {ident}")
        item = r.json()["pageProps"]["pageProps"]["pageProps"]["componentProps"]["item"]
        part = cache / f"{ident}.part"
        part.write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")
        part.rename(cache / f"{ident}.json")
        done["fetched"] += 1
        if n % 50 == 0:
            log.info("%d/%d fetched", n, len(todo))
    return done


async def run(source: str, *, dry_run: bool) -> None:
    importer = importlib.import_module(f"scripts.import_{source}")
    config, cache = get_config(source), _data_dir() / "cache" / "island"
    async with _db_conn.AsyncSessionLocal() as session:
        source_id = (await session.execute(select(Source.id).where(Source.short_name == source))).scalar_one()
        known = dict((await session.execute(select(Document.external_id, Document.verdict_filename).where(Document.source_id == source_id))).all())
    rows = [r for b in BODIES[source] if (p := _data_dir() / "raw/urlausnir" / str(b) / "listi.json").exists()
            for r in json.loads(p.read_text(encoding="utf-8"))["listi"]]
    ids = wanted(rows, set(known))
    log.info("%s: %d listed, %d not here", source, len(rows), len(ids))
    async with httpx.AsyncClient(headers=HEADERS, timeout=60.0) as client:
        log.info("%s", await fetch(client, ids, cache))
    taken, count = {v for v in known.values() if v}, Counter()
    for ident in ids:
        if not (path := cache / f"{ident}.json").exists():
            continue
        detail = json.loads(path.read_text(encoding="utf-8"))
        doc = importer._build_document(list_item(ident, detail), detail, source_id, config)
        async with _db_conn.AsyncSessionLocal() as session:
            same_day = (await session.execute(select(Document.case_number, Document.external_id, Document.body_text).where(
                Document.source_id == source_id, Document.document_date == doc.document_date, Document.external_id != ident))).all()
            if old := twin((doc.case_number, doc.body_text), same_day):
                log.info("%s %s is already here as %s", doc.case_number, ident, old.external_id)
                count["already here"] += 1
                continue
            count["imported"] += 1
            count["with validation errors"] += bool(doc.validation_errors)
            if doc.validation_errors:
                log.info("%s %s: %s", doc.case_number, ident, doc.validation_errors)
            if dry_run:
                continue
            await importer._upsert_doc(session, doc)
            if vf := importer._render_and_save(doc, config, taken):
                await session.execute(update(Document).where(Document.source_id == source_id, Document.external_id == ident).values(verdict_filename=vf))
            await session.commit()
    log.info("%s: %s%s", source, dict(count), " (dry run, nothing written)" if dry_run else "")


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=sorted(BODIES), required=True)
    ap.add_argument("--dry-run", action="store_true", help="fetch and read, but write nothing to the database")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    await init_db()
    await run(args.source, dry_run=args.dry_run)


if __name__ == "__main__":
    asyncio.run(main())
