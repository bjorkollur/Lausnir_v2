"""Import the regulation collection (reglugerðasafn) from the RAW files on disk.

Reads what scripts/fetch_reglugerdir.py wrote under {RAW_DIR}/reglugerdir/ and upserts
one Document per regulation into the `reglugerdir` source. Nothing is downloaded here,
so the import can be rerun at will (e.g. after a parser fix).

Text, best first:
  1. api.reglugerd.is   consolidated (text_status from `history`: unamended /
                        consolidated / pending)
  2. Stjórnartíðindi    as published (text_status 'original' if amendments are known)
  3. www.reglugerd.is   as published, the old site (same rule)
  4. the official PDF   as published, for what none of the sites has text for
  5. the scanned volumes of Stjórnartíðindi to 2000, read by scripts/read_bdeild.py
                        (text_status 'original'; in_force NULL when reglugerd.is does
                        not know the regulation at all)
The volumes also give the printed pages of the others, and the day they were signed
where reglugerd.is has a made-up date. From 2001 a wrong date gives way to the day of
publication in Stjórnartíðindi.
A regulation none of them has text for yet is skipped and counted.

Usage:
    uv run python scripts/import_reglugerdir.py --dry-run      # counts only
    uv run python scripts/import_reglugerdir.py
    uv run python scripts/import_reglugerdir.py --only 0540-2020
Then: backfill_passages.py --source reglugerdir and backfill_fts_is.py --source reglugerdir
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import json
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import null as sa_null, select

import engine.database.connection as _db
from engine.config.sources import RAW_DIR, SOURCE_REGISTRY
from engine.database.connection import init_db
from engine.database.models import Document, Source
from engine.processors.reglugerd_parser import (
    case_number,
    date_stands,
    external_id,
    gazette_text,
    made_up_date,
    parse_api,
    parse_eplica,
    parse_pdf,
    parse_printed,
    parse_stjt,
    sort_key,
    verdict_type,
    _date,
)
from engine.processors.stjornartidindi_b import RULES, amends_this

SHORT_NAME = "reglugerdir"
ROOT = Path(RAW_DIR) / "reglugerdir"
CATALOG = ROOT / "catalog"

# Dates of reglugerd.is that are right although the text does not give them in so many words.
READ_BY_HAND = {
    "1127/2007",     # takes effect "þegar 6 mánuðir eru liðnir frá birtingu"
    "998/2006",      # signed in November 2006 "to take effect on 1 January 2006": a slip for 2007
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("import_reglugerdir")


def _read_json(path: Path) -> dict | list | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        log.warning(f"Unreadable JSON: {path}")
        return None


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_catalog() -> tuple[dict[str, dict], set[str]]:
    """({'540/2020': catalog row}, names in force). Rows from /regulations/newest win
    over the year search, which carries fewer fields."""
    rows: dict[str, dict] = {}
    for r in _read_jsonl(CATALOG / "search_years.jsonl"):
        rows[case_number(r["name"])] = r
    for r in _read_jsonl(CATALOG / "newest.jsonl"):
        rows[case_number(r["name"])] = r
    current = {case_number(r["name"]) for r in (_read_json(CATALOG / "current.json") or [])}
    for name in current - rows.keys():
        rows[name] = {"name": name}
    for name, advert in (_read_json(CATALOG / "stjt_days.json") or {}).items():
        if advert and name in rows:
            rows[name]["_stjt_published"] = advert["publicationDate"][:10]
    lag = stjt_lag_rows(rows, _read_jsonl(CATALOG / "stjt.jsonl"))
    rows.update(lag)
    current |= lag.keys()
    return rows, current


def stjt_lag_rows(rows: dict[str, dict], adverts: list[dict]) -> dict[str, dict]:
    """Regulations Stjórnartíðindi has published since the newest one api.reglugerd.is
    lists. The API lags the official gazette (in late 2026 by six weeks); until it
    catches up these are imported from the published text and taken to be in force,
    as nothing can have repealed them yet. Older adverts the API does not know are
    left out, as before: only the API can say whether they are still in force."""
    newest = max((r.get("publishedDate") or "" for r in rows.values()), default="")
    if not newest:
        return {}
    out: dict[str, dict] = {}
    for a in adverts:
        pn = a.get("publicationNumber") or {}
        full = pn.get("full") if isinstance(pn, dict) else pn
        published = (a.get("publicationDate") or "")[:10]
        if not full or published <= newest:
            continue
        try:
            name = case_number(str(full))
        except ValueError:
            continue
        if name not in rows:
            out[name] = {"name": name, "title": a.get("title"), "publishedDate": published, "_stjt_only": True}
    return out


def printed_records() -> list[dict]:
    """What scripts/read_bdeild.py read out of the scanned volumes."""
    return [r for path in sorted((ROOT / "bdeild").glob("*.json")) if (r := _read_json(path))]


def printed_rows(rows: dict[str, dict]) -> dict[str, dict]:
    """The regulations only the scanned volumes have: reglugerd.is does not name them."""
    return {r["number"]: {"name": r["number"], "title": r["title"], "_print_only": True} for r in printed_records() if r["number"] not in rows}


def amendment_index(titles: dict[str, str | None] | None = None) -> dict[str, set[str]]:
    """{'260/2012': {'307/2016', '383/2018'}}: who amends whom, from every API body's
    `history` and `effects`, the old site's 'Breytingareglugerðir' box, and the names of
    amending regulations in the scanned volumes. A number there can be misread, so it counts
    only when the regulation with that number is about the same thing; `titles` are the
    names reglugerd.is has."""
    index: dict[str, set[str]] = collections.defaultdict(set)
    for path in (ROOT / "api").glob("*.json") if (ROOT / "api").exists() else []:
        body = _read_json(path) or {}
        name = body.get("name")
        if not name or "redirectUrl" in body:
            continue
        for h in body.get("history") or []:
            if h.get("effect") == "amend" and h.get("name"):
                index[case_number(name)].add(case_number(h["name"]))
        for e in body.get("effects") or []:
            if e.get("effect") == "amend" and e.get("name"):
                index[case_number(e["name"])].add(case_number(name))
    for path in (ROOT / "eplica").glob("*.meta.json") if (ROOT / "eplica").exists() else []:
        html_path = path.with_name(path.name.replace(".meta.json", ".html"))
        if not html_path.exists():
            continue
        parsed = parse_eplica(html_path.read_text(encoding="utf-8", errors="replace"))
        if not parsed:
            continue
        name = case_number(path.name.replace(".meta.json", ""))
        for a in parsed["eplica_meta"].get("amended_by", []):
            index[name].add(a)
        for base in parsed["eplica_meta"].get("base", []):
            index[base].add(name)
    printed = printed_records()
    names = {r["number"]: r["title"] for r in printed} | {n: t for n, t in (titles or {}).items() if t}
    for r in printed:
        if r["amends"] and r["amends"] != r["number"] and amends_this(r["title"], names.get(r["amends"])):
            index[r["amends"]].add(r["number"])
    return index


def assemble(name: str, row: dict, in_force: bool, amended_by: set[str]) -> dict | None:
    """Everything the Document needs for one regulation, or None if no source has text."""
    e = external_id(name)
    api_body = _read_json(ROOT / "api" / f"{e}.json")
    stjt_body = _read_json(ROOT / "stjt" / f"{e}.json")
    eplica_meta = _read_json(ROOT / "eplica" / f"{e}.meta.json")
    eplica_html = ROOT / "eplica" / f"{e}.html"
    pdf_path = ROOT / f"{e}.pdf"
    printed = _read_json(ROOT / "bdeild" / f"{e}.json")

    if not isinstance(api_body, dict):
        if not (row.get("_stjt_only") or row.get("_print_only")):
            # Not fetched from api.reglugerd.is yet: it may hold consolidated text, and
            # only it says whether the published text is current, so wait for it.
            return None
        api_body = {}           # newer than anything the API lists (stjt_lag_rows)
    parsed = parse_api(api_body)
    if parsed is None and isinstance(stjt_body, dict):
        parsed = parse_stjt(stjt_body)
    if parsed is None and eplica_html.exists():
        parsed = parse_eplica(eplica_html.read_text(encoding="utf-8", errors="replace"))
    if parsed is None and pdf_path.exists():
        parsed = parse_pdf(pdf_path, name.split("/")[0])
    if parsed is None and isinstance(printed, dict):
        parsed = parse_printed(printed)
    if parsed is None or not parsed["body_text"].strip():
        return None

    stjt_meta = parse_stjt(stjt_body) if isinstance(stjt_body, dict) else None
    reg_type = parsed["reg_type"] or row.get("type")
    from_print = parsed["origin"] == "bdeild"
    title = (row.get("title") if from_print else None) or parsed["title"] or row.get("title") or ""      # reglugerd.is has no misread letters
    text_status, pending = parsed["text_status"], parsed["pending_amendments"]
    if text_status is None:   # published text, not consolidated
        text_status = "original" if amended_by else "unamended"
    doc_date = (
        parsed["effective_date"] or _date(row.get("effectiveDate"))
        or parsed["published_date"] or _date(row.get("publishedDate"))
        or (stjt_meta or {}).get("published_date") or parsed["signature_date"]
    )
    signed = parsed["signature_date"]
    if printed:
        when = _date(printed["date"])
        signed = when if signed is None or made_up_date(signed, when, parsed["body_text"]) else signed
        if made_up_date(doc_date, signed, parsed["body_text"]):
            doc_date = signed
    published = _date(((stjt_body or {}).get("advert") or {}).get("publicationDate") or row.get("_stjt_published"))
    if published and name not in READ_BY_HAND and not date_stands(doc_date, published, parsed["body_text"], gazette_text(stjt_body)):
        doc_date = published
    pdf_url = parsed["pdf_url"] or (stjt_meta or {}).get("pdf_url") or api_body.get("originalDoc")
    if parsed["origin"] == "eplica":
        url = f"https://www.reglugerd.is/reglugerdir/allar/nr/{e}"
    elif parsed["origin"] == "pdf" and pdf_url:
        url = pdf_url     # island.is only redirects to an old-site page with no text
    elif from_print:
        url = None        # no page anywhere holds the text
    else:
        url = f"https://island.is/reglugerdir/nr/{e}"
    ministry = parsed["ministry"] or (row.get("ministry") or {}).get("name") or (stjt_meta or {}).get("ministry")
    raw = {
        "origin": parsed["origin"],
        "catalog": row,
        "api": api_body,
        "stjt": stjt_body,
        "eplica": {**(eplica_meta or {}), **({"rinfo": parsed["eplica_meta"]} if parsed.get("eplica_meta") else {})} or None,
        "ministry": ministry,
        "law_chapters": parsed["law_chapters"],
        "effective_date": str(parsed["effective_date"] or row.get("effectiveDate") or "") or None,
        "published_date": str(parsed["published_date"] or row.get("publishedDate") or "") or None,
        "signature_date": str(signed or "") or None,
        "pdf_url": pdf_url,
        "amended_by": sorted(amended_by, key=sort_key),
    }
    if printed:
        raw["scan"] = printed["scan"]             # the printed pages, for the reader (engine/processors/stored_pdf.py)
        raw["printed"] = {k: printed.get(k) for k in ("title", "date", "index", "preamble", "problems", "as_read") if printed.get(k)}
    return {
        "external_id": e,
        "case_number": name,
        "url": url,
        "raw_api_data": raw,
        "court": "Rg.",
        "verdict_type": RULES if from_print and printed["kind"] == RULES else verdict_type(reg_type, title),
        "document_date": doc_date,
        "summary": title,
        "keywords": parsed["law_chapters"] or None,
        "body_text": parsed["body_text"],
        "provisions": parsed["provisions"],
        "in_force": None if row.get("_print_only") else in_force if parsed["repealed"] is not True else False,
        "text_status": text_status,
        "pending_amendments": pending or None,
        "instance_tier": 0,
        "page_start": printed["page_start"] if from_print else None,
        "page_end": printed["page_end"] if from_print else None,
        "page_offsets": (printed["page_offsets"] or None) if from_print else None,
        "validation_errors": [{"field": "text", "message": p} for p in printed["problems"]] or None if from_print else None,
    }


async def ensure_source(session) -> str:
    cfg = SOURCE_REGISTRY[SHORT_NAME]
    row = (await session.execute(select(Source).where(Source.short_name == SHORT_NAME))).scalar_one_or_none()
    if row is None:
        row = Source(short_name=SHORT_NAME, display_name=cfg.display_name, base_url="https://island.is/reglugerdir")
        session.add(row)
        await session.flush()
        log.info(f"Created source: {SHORT_NAME}")
    await session.commit()
    return str(row.id)


_FIELDS = ("url", "raw_api_data", "case_number", "court", "verdict_type", "document_date", "summary",
           "keywords", "body_text", "provisions", "in_force", "text_status", "pending_amendments",
           "instance_tier", "page_start", "page_end", "page_offsets", "validation_errors")


async def upsert(session, source_id: str, data: dict) -> str:
    existing = (await session.execute(
        select(Document).where(Document.source_id == source_id, Document.external_id == data["external_id"])
    )).scalar_one_or_none()
    if existing is None:
        session.add(Document(source_id=source_id, external_id=data["external_id"],
                             **{k: sa_null() if data[k] is None and k in ("page_offsets", "validation_errors") else data[k] for k in _FIELDS}))
        return "inserted"
    changed = any(getattr(existing, k) != data[k] for k in _FIELDS if k != "raw_api_data")
    if existing.page_offsets != data["page_offsets"]:
        existing.passage_hash = None      # passages carry page numbers; their staleness check only sees the text
    for k in _FIELDS:
        if getattr(existing, k) != data[k]:
            setattr(existing, k, sa_null() if data[k] is None and k in ("page_offsets", "validation_errors") else data[k])
    if changed:
        existing.fts_is = None   # backfill_fts_is re-indexes; passages follow passage_hash
    return "updated" if changed else "unchanged"


async def main(dry_run: bool, only: list[str] | None) -> None:
    rows, current = load_catalog()
    index = amendment_index({n: r.get("title") for n, r in rows.items()})
    rows |= printed_rows(rows)
    names = [case_number(n) for n in only] if only else sorted(rows, key=sort_key)
    log.info(f"Catalog: {len(rows)} regulations, {len(current)} in force; importing {len(names)}")

    stats: collections.Counter = collections.Counter()
    assembled = []
    for name in names:
        try:
            data = assemble(name, rows.get(name, {"name": name}), name in current, index.get(name, set()))
        except ValueError as exc:
            # One malformed page must not stop the whole import; it is counted and logged.
            log.warning(f"{name}: {exc}")
            stats["parse error"] += 1
            continue
        if data is None:
            stats["no text yet"] += 1
            continue
        stats[f"origin {data['raw_api_data']['origin']}"] += 1
        stats[f"status {data['text_status']}"] += 1
        stats["in force" if data["in_force"] else "repealed" if data["in_force"] is False else "not known whether in force"] += 1
        assembled.append(data)
    for k, v in sorted(stats.items()):
        log.info(f"  {k:24} {v}")
    if dry_run:
        log.info("Dry run: nothing written.")
        return

    await init_db()
    async with _db.AsyncSessionLocal() as session:
        source_id = await ensure_source(session)
        result: collections.Counter = collections.Counter()
        t0 = time.time()
        for i, data in enumerate(assembled, 1):
            result[await upsert(session, source_id, data)] += 1
            if i % 200 == 0:
                await session.commit()
                log.info(f"{i}/{len(assembled)} — {i / (time.time() - t0):.0f}/s")
        await session.commit()
    log.info(f"Done: {dict(result)}")
    log.info("Next: backfill_passages.py --source reglugerdir, backfill_fts_is.py --source reglugerdir")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", nargs="*", help="external ids or case numbers, e.g. 0540-2020")
    args = ap.parse_args()
    asyncio.run(main(args.dry_run, args.only))
