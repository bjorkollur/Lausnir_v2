"""Import Alþingi's preparatory works from the RAW files on disk into `logskyringargogn`:
bills with their explanatory notes, and committee opinions.

Reads what scripts/fetch_althingi.py and scripts/fetch_a_deild.py wrote. Nothing is
downloaded, so it can be rerun at will, also while a fetch is under way: it takes the
documents that are there. A document whose files and parser are unchanged is skipped.

Which act a bill became is taken from, best first:
  1. lagasafn: each act links to its case at Alþingi (catalog/lagasafn.zip)
  2. Stjórnartíðindi: the act published under the bill's title after it was adopted

Usage (then link_althingi.py, backfill_passages.py --source logskyringargogn):
    uv run python scripts/import_althingi.py --dry-run
    uv run python scripts/import_althingi.py [--lthing 148 149] [--force]
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import re
import sys
import uuid
import zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import func, null as sa_null, select  # noqa: E402
from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402

import engine.database.connection as _db_conn  # noqa: E402
from engine.config.sources import get_config  # noqa: E402
from engine.database.connection import init_db  # noqa: E402
from engine.database.models import Document, Source  # noqa: E402
from engine.processors.althingi_ocr import ocr_section  # noqa: E402
from engine.processors.althingi_parser import (  # noqa: E402
    Case, Parsed, amended_acts, match_act, parse_case, parse_skjal_case, parse_thingskjal,
)
from engine.processors.pdf_parser import docling_ocr_pdf  # noqa: E402
from engine.processors.renderer import unique_verdict_filename, verdict_filename, write_markdown  # noqa: E402
from engine.processors.validator import validate  # noqa: E402
from scripts.fetch_althingi import CATALOG, ROOT, Skjal, kind, parse_skjol, wanted, write_atomic  # noqa: E402
from scripts.ocr_althingi import OCR  # noqa: E402

SHORT_NAME = "logskyringargogn"
PARSER_VERSION = 6            # raise it after a parser change, so that every document is read again
WORKERS = 6
_SITE = "https://www.althingi.is"

log = logging.getLogger("import_althingi")


# ── What the files say ─────────────────────────────────────────────────────────

_FERILL_RX = re.compile(r"ferill/\?ltg=(\d+)&(?:amp;)?mnr=(\d+)")


def acts_by_case(zip_path: Path) -> dict[tuple[int, int], str]:
    """{(parliament, case): '26/2023'} from the 'Ferill málsins á Alþingi' link under each
    act's number. Only the link before the act's own text counts: a later one belongs to
    an amendment."""
    out: dict[tuple[int, int], str] = {}
    if not zip_path.exists():
        return out
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            m = re.fullmatch(r"(?:.*/)?(\d{4})(\d{3})[a-z]?\.html", name)
            if not m:
                continue
            head = z.read(name).decode("latin-1")[:6000].split("Tóku gildi")[0]
            links = _FERILL_RX.findall(head)
            if links:
                key = (int(links[0][0]), int(links[0][1]))
                out.setdefault(key, f"{int(m.group(2))}/{m.group(1)}")
    return out


def published_acts(folder: Path) -> list[tuple[str, date, str]]:
    """(number, publication date, title) of every act in Stjórnartíðindi's A section."""
    out = []
    for path in sorted(folder.glob("*.json")):
        for a in json.loads(path.read_text(encoding="utf-8")):
            title = a.get("title") or ""
            full = (a.get("publicationNumber") or {}).get("full")
            if full and re.match(r"(?!BRÁÐABIRGÐALÖG)\w*LÖG\b", title):
                out.append((full, date.fromisoformat(a["publicationDate"][:10]), title))
    return out


def adopted_document(case: Case) -> tuple[date, int] | None:
    """(date, number) of the document with the act's final text."""
    laws = [(d["date"], nr) for nr, d in case.documents.items()
            if (d["type"] or "").startswith("lög") and d["date"]]
    return (date.fromisoformat(max(laws)[0]), max(laws)[1]) if laws else None


def find_act(case: Case, title: str | None, published: list[tuple[str, date, str]]) -> tuple[str | None, str | None]:
    """(act number, None) by the bill's title or, if the title was changed on the way, by
    that of the adopted text; else (None, key of the adopted text to fetch)."""
    adopted = adopted_document(case)
    if adopted is None:
        return None, None
    day, nr = adopted
    act = match_act(title, day, published)
    if act or day < date(2001, 1, 1):
        return act, None
    path = ROOT / "log" / f"{case.lthing}-{nr:04d}.pdf"
    if path.exists():
        return match_act(parse_thingskjal(path.read_bytes()).title, day, published), None
    return None, f"{case.lthing}-{nr:04d}"


def summary_text(title: str | None, s: Skjal, case: Case | None, act: str | None) -> str | None:
    parts = []
    if title:
        parts.append(title.rstrip(".") + ".")
    if case and case.title:
        sub = f" ({case.subtitle})" if case.subtitle else ""
        parts.append(f"{case.nr}. mál á {s.lthing}. löggjafarþingi: {case.title.rstrip('.')}{sub}.")
    if act:
        parts.append(f"Samþykkt sem lög nr. {act}.")
    elif case and case.status and case.kind == "l":
        parts.append(case.status.rstrip(".") + ".")
    return " ".join(parts) or None


# ── Building ───────────────────────────────────────────────────────────────────

def _parse_file(path: str) -> Parsed:
    """Runs in a worker process."""
    return parse_thingskjal(Path(path).read_bytes())


def _ocr_file(s: Skjal) -> bytes:
    """What ocr_althingi.py read from the document's scanned pages; empty if there are none."""
    path = OCR / f"{s.external_id}.json"
    return path.read_bytes() if path.exists() else b""


def build_document(s: Skjal, parsed: Parsed, case: Case | None, act: str | None,
                   act_from: str | None, sha: str, source_id: uuid.UUID, config) -> Document:
    doc_type = kind(s.type)
    scanned = json.loads(_ocr_file(s) or b"{}")
    amends = list(case.amends) if case else []
    if doc_type == "Frumvarp" and (not amends or case.amends_damaged):
        amends += [n for n in amended_acts(parsed.title, parsed.text) if n not in amends]
    raw: dict[str, Any] = {
        "lthing": s.lthing, "skjalnr": s.nr, "skjalategund": s.type, "date": s.date,
        "reprint": s.reprint, "pdf_url": s.pdf, "pages": parsed.pages, "title": parsed.title,
        "case": None if case is None else {
            "nr": case.nr, "title": case.title, "subtitle": case.subtitle, "kind": case.kind,
            "status": case.status, "subjects": case.subjects,
            "documents": {str(k): v for k, v in case.documents.items()}},
        "amends": amends, "act": act, "act_from": act_from, "sha": sha,
    }
    if scanned:
        raw["ocr_pages"] = [int(n) for n in scanned]
    doc = Document(
        id=uuid.uuid4(), source_id=source_id, external_id=s.external_id,
        url=f"{_SITE}/altext/{s.lthing}/s/{s.nr:04d}.html", raw_api_data=raw,
        case_number=f"{s.nr}/{s.lthing}",
        document_date=date.fromisoformat(s.date) if s.date else None,
        court=config.abbreviation, verdict_type=doc_type, instance_tier=config.instance_tier,
        plaintiffs=None, defendants=None, keywords=(case.subjects if case else None) or None,
        summary=summary_text(parsed.title, s, case, act), body_text=(parsed.text + ocr_section(scanned)) or None,
        lower_body_text=None,
    )
    errors = validate(doc, config)
    if case and parsed.case_nr is not None and parsed.case_nr != case.nr:
        errors.append({"field": "case", "message": f"Mál {parsed.case_nr} í skjalinu, {case.nr} í málaskrá"})
    doc.validation_errors = errors or None
    return doc


def load_lthing(lt: int) -> tuple[list[Skjal], dict[int, Case]]:
    """The wanted documents of a parliament whose PDF is on disk, and the case of each."""
    path = CATALOG / "skjol" / f"{lt}.xml"
    docs = [s for s in wanted(parse_skjol(path.read_bytes())) if (ROOT / f"{s.external_id}.pdf").exists()]
    by_doc: dict[int, Case] = {}
    for p in (ROOT / "mal").glob(f"{lt}-*.xml"):
        case = parse_case(p.read_bytes())
        for nr in case.documents:
            by_doc[nr] = case
    for s in docs:
        if s.nr not in by_doc:
            p = ROOT / "skjal" / f"{s.external_id}.xml"
            found = parse_skjal_case(p.read_bytes()) if p.exists() else None
            if found:
                by_doc[s.nr] = Case(lt, found[0], found[1])
    return docs, by_doc


def _sha(s: Skjal, case: Case | None, act: str | None) -> str:
    h = hashlib.md5((ROOT / f"{s.external_id}.pdf").read_bytes() + _ocr_file(s))
    h.update(json.dumps([PARSER_VERSION, s.type, s.date, s.pdf, act, case and [
        case.nr, case.title, case.subtitle, case.status, case.amends, case.subjects,
        sorted(case.documents)]], ensure_ascii=False).encode())
    return h.hexdigest()


# ── DB ─────────────────────────────────────────────────────────────────────────

_COLS = ("url", "raw_api_data", "case_number", "document_date", "court", "verdict_type", "instance_tier",
         "plaintiffs", "defendants", "keywords", "summary", "body_text", "lower_body_text",
         "validation_errors", "verdict_filename")


async def _ensure_source(session, config) -> uuid.UUID:
    src = (await session.execute(select(Source).where(Source.short_name == config.short_name))).scalar_one_or_none()
    if src is None:
        src = Source(id=uuid.uuid4(), short_name=config.short_name, display_name=config.display_name, base_url=_SITE)
        session.add(src)
        await session.flush()
    return src.id


async def _upsert(session, doc: Document) -> None:
    cols = {c: sa_null() if getattr(doc, c) is None else getattr(doc, c) for c in _COLS}
    await session.execute(
        pg_insert(Document).values(id=doc.id, source_id=doc.source_id, external_id=doc.external_id, **cols)
        .on_conflict_do_update(constraint="uq_doc_source_external", set_={**cols, "updated_at": func.now()}))


# ── Main ───────────────────────────────────────────────────────────────────────

async def main(lthings: list[int] | None, dry_run: bool, force: bool, limit: int | None) -> None:
    config = get_config(SHORT_NAME)
    in_code = acts_by_case(CATALOG / "lagasafn.zip")
    published = published_acts(CATALOG / "a_deild")
    log.info("%d acts in lagasafn name their case, %d acts in Stjórnartíðindi", len(in_code), len(published))

    source_id = uuid.uuid4()
    known: dict[str, tuple[str | None, str | None]] = {}
    taken: set[str] = set()
    if not dry_run:
        await init_db()
        async with _db_conn.AsyncSessionLocal() as session:
            source_id = await _ensure_source(session, config)
            await session.commit()
            for ext, vf, sha in (await session.execute(
                    select(Document.external_id, Document.verdict_filename, Document.raw_api_data["sha"].astext)
                    .where(Document.source_id == source_id))).all():
                known[ext] = (vf, sha)
                taken.add(vf)

    stats: Counter = Counter()
    unknown: list[str] = []
    lts = lthings or sorted((int(p.stem) for p in (CATALOG / "skjol").glob("*.xml")), reverse=True)
    with ProcessPoolExecutor(WORKERS) as pool:
        for lt in lts:
            docs, by_doc = load_lthing(lt)
            if not docs:
                continue
            todo, acts = [], {}
            # The act is a property of the case, matched by the bill's printed title, so
            # bills are read before the opinions on them.
            docs.sort(key=lambda s: (kind(s.type) != "Frumvarp", s.nr))
            if limit:
                docs = docs[:limit]
            parsed = dict(zip([s.nr for s in docs],
                              pool.map(_parse_file, [str(ROOT / f"{s.external_id}.pdf") for s in docs], chunksize=4)))
            for s in docs:
                case = by_doc.get(s.nr)
                if case and case.became_law and case.nr not in acts and kind(s.type) == "Frumvarp":
                    act = in_code.get((lt, case.nr))
                    origin = "lagasafn" if act else None
                    if not act:
                        act, key = find_act(case, parsed[s.nr].title, published)
                        origin = "stjornartidindi" if act else None
                        if key:
                            unknown.append(key)
                    if act:
                        acts[case.nr] = (act, origin)
            for s in docs:
                case = by_doc.get(s.nr)
                act, origin = acts.get(case.nr, (None, None)) if case else (None, None)
                todo.append((s, case, act, origin))

            c: Counter = Counter()
            async with _db_conn.AsyncSessionLocal() if not dry_run else _Null() as session:
                for s, case, act, origin in todo:
                    c[kind(s.type)] += 1
                    c["became law"] += bool(case and case.became_law and kind(s.type) == "Frumvarp")
                    c[f"act from {origin}"] += bool(origin and kind(s.type) == "Frumvarp")
                    c["no case"] += case is None
                    sha = _sha(s, case, act)
                    vf, old = known.get(s.external_id, (None, None))
                    if old == sha and not force:
                        c["unchanged"] += 1
                        continue
                    p = parsed[s.nr]
                    if p.scanned and not dry_run:
                        ocr = docling_ocr_pdf((ROOT / f"{s.external_id}.pdf").read_bytes())
                        if ocr and len(ocr) > len(p.text):
                            p.text = re.sub(r"[ \t]*<!--\s*image\s*-->[ \t]*\n?", "", ocr).strip()
                            c["ocr"] += 1
                    doc = build_document(s, p, case, act, origin, sha, source_id, config)
                    bad = [e for e in doc.validation_errors or [] if e["field"] != "keywords"]
                    if bad or p.title is None or p.scanned:
                        c["to check"] += 1
                        log.warning("CHECK %s %s: %s%s%s", s.external_id, s.type, [e["message"] for e in bad],
                                    " no title" if p.title is None else "", " scanned" if p.scanned else "")
                    if dry_run:
                        continue
                    if not vf:
                        vf = unique_verdict_filename(verdict_filename(doc, config), taken)
                        taken.add(vf)
                    doc.verdict_filename = vf
                    await _upsert(session, doc)
                    write_markdown(doc, config, vf=vf)
                    c["written"] += 1
                    if c["written"] % 50 == 0:
                        await session.commit()
                if not dry_run:
                    await session.commit()
            stats += c
            log.info("%d: %s", lt, dict(c))
    log.info("Total: %s", dict(stats))
    if unknown:
        write_atomic(CATALOG / "act_unknown.json", json.dumps(unknown).encode())
        log.info("%d passed bills without an act number: fetch_althingi.py --adopted, then import again", len(unknown))


class _Null:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *a):
        return False


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    ap = argparse.ArgumentParser()
    ap.add_argument("--lthing", type=int, nargs="+")
    ap.add_argument("--dry-run", action="store_true", help="Parse and count; write nothing")
    ap.add_argument("--force", action="store_true", help="Also documents that have not changed")
    ap.add_argument("--limit", type=int, help="Documents per parliament (trial runs)")
    a = ap.parse_args()
    asyncio.run(main(a.lthing, a.dry_run, a.force, a.limit))
