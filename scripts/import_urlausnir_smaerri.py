"""Import rulings of the smaller bodies from urlausnir.is: those we have no other source for, and what our own sources lack.

Input: raw/urlausnir/{body}/listi.json and {id}.json (scripts/fetch_urlausnir.py). engine/processors/smaerri_nefndir.py
reads them. Where we have the source already, a ruling is compared with every document in it, whatever the date (the
dates of the list are not always right), and one that is here is left out. Rerunning updates the same documents.

    uv run --env-file .env python scripts/import_urlausnir_smaerri.py --dry-run
    uv run --env-file .env python scripts/import_urlausnir_smaerri.py --only tollstjori rikistollanefnd

Afterwards: backfill_passages.py, then build_citations.py --all (update_all.py --only urlausnir does it all).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import sys
import uuid
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, NamedTuple

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import select

import engine.database.connection as _db_conn
from engine.config.sources import get_config
from engine.database.connection import init_db
from engine.database.models import Document, Source
from engine.processors.renderer import unique_verdict_filename, verdict_filename, write_markdown
from engine.processors.smaerri_nefndir import READERS, ministry_source, synthetic_number
from engine.processors.validator import validate
from scripts.import_urlausnir import _COLUMNS, _ensure_source, upsert_statement

log = logging.getLogger(__name__)


class Target(NamedTuple):
    reader: str
    source: str | None = None                 # None: the ministry's page says which
    compare: bool = False                     # the source has rulings from elsewhere
    prefix: str | None = None                 # names rulings without a number


_MINISTRY = Target("raduneyti", compare=True)
BODIES = {
    316: Target("tollstjori", "tollstjori"),
    385496: Target("rikistollanefnd", "rikistollanefnd"),
    353398: Target("nefnd_eftirlit_logreglu", "nefnd_eftirlit_logreglu"),
    20344: Target("obyggdanefnd", "obyggdanefnd"),
    581: Target("nefnd_domarastorf", "nefnd_domarastorf"),
    403031: Target("endurskodendarad", "endurskodendarad", prefix="ESR"),
    402921: Target("reikningsskilanefnd", "reikningsskilanefnd"),
    613: Target("efta", "efta_domstollinn", compare=True),
    402821: Target("enf", "enf", compare=True),
    338824: Target("raduneyti", "kaeruna_utlend", compare=True),
    20799: _MINISTRY, 9149: _MINISTRY, 399305: _MINISTRY, 418185: _MINISTRY, 9404: _MINISTRY,
}
_MINISTRY_SOURCES = ("sjavarutv", "matvael_land", "ferdathjod", "innvida", "stjornsyslu_kaerur", "vidskiptamal")
_PREFIXES = {"vidskiptamal": "URVM"}
_GUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
# Nearly word for word like a ruling we have, but on another party, boat or fine: compared by hand on 25.12.2026.
SISTERS = {397900, 398740, 399351, 399356, 399583}
_SCRAP = 100                                  # characters; a page that holds only its date


def source_of(target: Target, row: dict, text: str) -> str | None:
    return target.source or ministry_source(row, text)


def source_in_file(target: Target, row: dict, file: Path) -> str | None:
    return target.source or source_of(target, row, json.loads(file.read_text(encoding="utf-8"))["færsla"].get("texti_urlausnar") or "")


def build_document(target: Target, row: dict, answer: dict, *, source_id: uuid.UUID, taken: set[str]) -> Document | None:
    """The document, or None when there is no text or nothing says where it belongs."""
    raw_text = answer.get("texti_urlausnar") or ""
    source = source_of(target, row, raw_text)
    if len(raw_text.strip()) < _SCRAP or source is None:
        return None
    config, ruling = get_config(source), READERS[target.reader](row, raw_text)
    raw: dict[str, Any] = {"origin": "urlausnir.is", "listi": row, "texti_md5": answer.get("texti_urlausnar_md5"), **ruling.extra}
    number, prefix = ruling.number, target.prefix or _PREFIXES.get(source)
    if number is None and prefix and ruling.day:
        number, raw["case_number_ours"] = synthetic_number(prefix, ruling.day, taken), True
    own = row.get("vefid2") or ""
    doc = Document(
        id=uuid.uuid4(), source_id=source_id, external_id=own if _GUID.fullmatch(own) else f"urlausnir-{row['merkimidi_id']}",
        url=row.get("html_slod") or row.get("pdf_slod"), raw_api_data=raw, case_number=number, document_date=ruling.day, court=config.abbreviation,
        verdict_type=ruling.kind, instance_tier=config.instance_tier, plaintiffs=None, defendants=None, keywords=ruling.keywords or None,
        summary=ruling.summary, body_text=ruling.text or None, lower_body_text=None, lang=config.lang_default,
    )
    errors = validate(doc, config)
    if ruling.problem:
        errors = [e for e in errors if e["field"] != "document_date"] + [{"field": "document_date", "message": ruling.problem}]
    if ruling.incomplete:
        errors = [*errors, {"field": "body_text", "message": ruling.incomplete}]
    doc.validation_errors = errors or None
    return doc


def shingles(text: str | None) -> set[int]:
    w = re.findall(r"\w+", (text or "").lower())
    return {hash(x) for x in zip(w, w[1:], w[2:], w[3:], strict=False)}


def twin(new: set[int], here: dict[str, set[int]]) -> str | None:
    """The document that holds the same text."""
    for name, old in here.items():
        shorter = min(len(new), len(old))
        if shorter >= 20 and len(new & old) >= 0.8 * shorter:
            return name
    return None


def _build(job: tuple[int, uuid.UUID, dict, str]) -> dict | None:
    """The columns of one document (runs in a worker process)."""
    body, source_id, row, file = job
    answer = json.loads(Path(file).read_text(encoding="utf-8"))["færsla"]
    doc = build_document(BODIES[body], row, answer, source_id=source_id, taken=set())
    return {c: getattr(doc, c) for c in _COLUMNS} if doc else None


async def run(only: list[str], *, dry_run: bool, workers: int = 4) -> None:
    jobs, unplaced, root = [], [], Path(os.environ["DATA_DIR"]) / "raw" / "urlausnir"
    ids: dict[str, uuid.UUID] = {}
    known: dict[str, dict[str, str]] = {}
    here: dict[str, dict[str, set[int]]] = {}
    async with _db_conn.AsyncSessionLocal() as session:
        for body, target in BODIES.items():
            if not (listed := root / str(body) / "listi.json").exists():
                continue
            for row in json.loads(listed.read_text(encoding="utf-8"))["listi"]:
                file = root / str(body) / f"{row['merkimidi_id']}.json"
                if not file.exists():
                    continue
                source = source_in_file(target, row, file)
                if source is None:
                    unplaced.append((row, file))
                if source is None or only and source not in only:
                    continue
                if source not in ids:
                    ids[source] = await _ensure_source(session, get_config(source))
                    rows = (await session.execute(select(Document.external_id, Document.verdict_filename).where(Document.source_id == ids[source]))).all()
                    known[source] = {e: vf for e, vf in rows}
                jobs.append((source, target, (body, ids[source], row, str(file))))
        for source in {s for s, t, _ in jobs if t.compare}:
            # The ministries' rulings are compared across all of them: the same ruling may be filed under another subject.
            for name in _MINISTRY_SOURCES if source in _MINISTRY_SOURCES else (source,):
                if name not in here:
                    here[name] = {e: shingles(t) for e, t in (await session.execute(
                        select(Document.external_id, Document.body_text).join(Source, Source.id == Document.source_id).where(Source.short_name == name))).all()
                        if not e.startswith("urlausnir-")}
        if not dry_run:
            await session.commit()
    for row, file in unplaced:
        words = shingles(json.loads(file.read_text(encoding="utf-8"))["færsla"].get("texti_urlausnar"))
        if not any(twin(words, docs) for docs in here.values()):
            log.warning("nothing says where %s (%s) belongs: %s", row["merkimidi_id"], row["dagsetning"], row.get("html_slod"))

    mine = {j[2]["vefid2"] for *_, j in jobs if _GUID.fullmatch(j[2].get("vefid2") or "")}
    taken: dict[str, set[str]] = {s: {vf for vf in k.values() if vf} for s, k in known.items()}
    numbers: set[str] = set()
    count: dict[str, Counter] = {}
    flags: Counter = Counter()
    with ProcessPoolExecutor(workers) as pool:
        for (source, target, job), columns in zip(jobs, pool.map(_build, [j for *_, j in jobs], chunksize=4), strict=True):
            tally, config = count.setdefault(source, Counter()), get_config(source)
            if columns is None:
                tally["no text"] += 1
                continue
            doc = Document(**columns)
            if doc.raw_api_data.get("case_number_ours"):                                 # numbered here, where all are seen
                doc.case_number = synthetic_number(target.prefix or _PREFIXES[source], doc.document_date, numbers)
            if target.compare and job[2]["merkimidi_id"] not in SISTERS:
                words = shingles(doc.body_text)
                old = next((t for name in (_MINISTRY_SOURCES if source in _MINISTRY_SOURCES else (source,))
                            if (t := twin(words, {e: w for e, w in here[name].items() if e != doc.external_id}))), None)
                if old and not (old in mine and doc.external_id in known[source]):
                    tally["already here"] += 1
                    continue
            tally["imported"] += 1
            flags.update(f"{source} {e['field']}: {re.sub(r'[0-9]+', 'N', e['message'])}" for e in doc.validation_errors or [] if e["field"] != "keywords")
            if dry_run:
                continue
            doc.verdict_filename = known[source].get(doc.external_id) or unique_verdict_filename(verdict_filename(doc, config).replace(".", ""), taken[source])
            taken[source].add(doc.verdict_filename)
            async with _db_conn.AsyncSessionLocal() as session:
                changed = (await session.execute(upsert_statement(doc))).rowcount
                await session.commit()
            if changed:
                tally["new or changed"] += 1
                write_markdown(doc, config, vf=doc.verdict_filename)
    for source, tally in count.items():
        log.info("%-26s %s%s", source, dict(tally), " (dry run, nothing written)" if dry_run else "")
    for flag, n in flags.most_common(20):
        log.info("   %5d  %s", n, flag)


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="+", default=[], help="these sources only")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    await init_db()
    await run(args.only, dry_run=args.dry_run, workers=args.workers)


if __name__ == "__main__":
    asyncio.run(main())
