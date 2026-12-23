"""Import European Court of Human Rights judgments and decisions (``mde``) from HUDOC.

One document per ruling (application number + judgment/decision + date). The
English original (HEJUD / HEDEC) is the anchor; when HUDOC holds a full
Icelandic translation (HJUDICE / HDECICE, mostly by the Human Rights Institute
of the University of Iceland) that text is the body and ``lang = 'is'``. An
Icelandic translation that is only a summary goes into ``summary`` while the
English text stays the body.

Scope (2026-12-22): ``iceland`` = respondent state Iceland. ``core`` (default) =
that plus key cases and importance level 1, the Grand Chamber, the other Nordic
states, and every ruling HUDOC has an Icelandic text for (nearly always a
summary). The rest of HUDOC (about 63,000 English rulings) is not offered:
that was considered and declined on 2026-12-22.

Licence: © ECHR-CEDH. Reproduction free of charge for information purposes
with the source acknowledged; Lausnir is internal and non-commercial. The
attribution is stored in ``raw_api_data.copyright`` and appended to the body.

Files come from HUDOC's PDF conversion endpoint, the only one that serves the
translations (the HTML endpoint returns 204 for them).

Usage (cwd must be the main checkout — checkpoints are cwd-relative):
    uv run python scripts/import_mde.py
    uv run python scripts/import_mde.py --scope iceland
    uv run python scripts/import_mde.py --dry-run       # list and count only
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import time
import uuid
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import func, null as sa_null, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

import engine.database.connection as _db_conn
from engine.config.sources import SourceConfig, get_config
from engine.database.connection import init_db
from engine.database.models import Document, Source
from engine.processors.pdf_parser import docling_ocr_pdf, parse_pdf
from engine.processors.renderer import unique_verdict_filename, verdict_filename, write_markdown
from engine.processors.validator import validate

log = logging.getLogger(__name__)

SHORT_NAME = "mde"
_HUDOC = "https://hudoc.echr.coe.int"
_QUERY_URL = f"{_HUDOC}/app/query/results"
_PDF_URL = f"{_HUDOC}/app/conversion/pdf/"
_REQUEST_DELAY = 2.0
_PAGE = 200
_CHECKPOINT_FILE = Path("checkpoints") / f"{SHORT_NAME}.json"
_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; Lausnir/2.0; +https://lausnir.is)"}
COPYRIGHT = "© ECHR-CEDH"
ATTRIBUTION = f"Heimild: HUDOC, Mannréttindadómstóll Evrópu ({COPYRIGHT})."

_SELECT = ("itemid,appno,docname,kpdate,languageisocode,doctype,importance,conclusion,"
           "article,respondent,ecli,originatingbody,isplaceholder")
_ENGLISH = {"HEJUD": "Dómur", "HEDEC": "Ákvörðun"}
_ICELANDIC = {"HJUDICE": "Dómur", "HDECICE": "Ákvörðun"}
_Q_ICELAND = '(contentsitename:ECHR) AND (respondent:"ISL")'
_Q_ENGLISH = '(contentsitename:ECHR) AND ((doctype:"HEJUD") OR (doctype:"HEDEC"))'
_Q_CORE = (_Q_ENGLISH + ' AND ((importance:"1") OR (importance:"2")'
           ' OR (documentcollectionid2:"GRANDCHAMBER") OR (respondent:"NOR")'
           ' OR (respondent:"SWE") OR (respondent:"DNK") OR (respondent:"FIN"))')
_Q_ICELANDIC_TEXT = '(contentsitename:ECHR) AND (languageisocode:"ICE")'
_APPNO_BATCH = 40
_MAX_APPNOS = 100       # the full list stays in raw_api_data
_MAX_STEM = 150        # file systems cap a name at 255 bytes
_APPNO_RX = re.compile(r"Application\s+no\.?\s*(\d{1,5}/\d{2})\b", re.I)
_IMAGE_TAG_RX = re.compile(r"[ \t]*<!--\s*image\s*-->[ \t]*\n?")
_CASE_OF_RX = re.compile(r"^\s*(?:CASE\s+OF\s+)?(.+?)\s+v\.?\s+(.+?)\s*(?:[-–]\s*\[.*)?$", re.I)


# ── Grouping (pure) ────────────────────────────────────────────────────────────

def _key(item: dict, kinds: dict[str, str]) -> tuple[str, str, str]:
    return (item.get("appno") or "", kinds[item["doctype"]], (item.get("kpdate") or "")[:10])


def is_summary(item: dict) -> bool:
    return "summary" in (item.get("docname") or "").lower()


def group_rulings(items: list[dict]) -> list[dict]:
    """[{'english': item, 'icelandic': item|None, 'icelandic_summary': item|None, 'kind': ...}]"""
    ice: dict[tuple, list[dict]] = defaultdict(list)
    for it in items:
        if it.get("doctype") in _ICELANDIC:
            ice[_key(it, _ICELANDIC)].append(it)
    out = []
    for it in items:
        if it.get("doctype") not in _ENGLISH:
            continue
        k = _key(it, _ENGLISH)
        trans = ice.get(k, [])
        full = [t for t in trans if not is_summary(t)]
        summ = [t for t in trans if is_summary(t)]
        out.append({"english": it, "icelandic": full[0] if full else None,
                    "icelandic_summary": summ[0] if summ else None, "kind": k[1]})
    return out


def drop_new_summaries(groups: list[dict], done: dict[str, str]) -> None:
    """Leave out Icelandic summaries of rulings not imported yet (rows already in keep theirs).

    Most carry the notice that the Human Rights Institute permitted republication
    "for the sole purpose of its inclusion in the Court's database HUDOC". The user
    saw the notice and decided on 2026-12-22 to collect them for internal use; the
    notice stays in the stored text. With --no-icelandic-summaries the checkpoint
    records '-', so a later run without the flag fetches them.
    """
    for g in groups:
        if g["icelandic_summary"] and done.get(g["english"]["itemid"], "|-").endswith("|-"):
            g["icelandic_summary"] = None


def missing_originals(items: list[dict]) -> list[str]:
    """First application number of each Icelandic text whose English ruling is not in items."""
    have = {_key(i, _ENGLISH) for i in items if i.get("doctype") in _ENGLISH}
    return sorted({(i.get("appno") or "").split(";")[0].strip() for i in items
                   if i.get("doctype") in _ICELANDIC and _key(i, _ICELANDIC) not in have} - {""})


def parties(docname: str) -> tuple[list[dict] | None, list[dict] | None]:
    m = _CASE_OF_RX.match(docname or "")
    if not m:
        return None, None
    return [{"name": m.group(1).strip().title()}], [{"name": m.group(2).strip().title()}]


def keywords(item: dict) -> list[str] | None:
    kws = [k.strip() for k in re.split(r";", item.get("conclusion") or "") if k.strip()]
    return kws or None


def case_number(item: dict, body: str | None = None) -> str:
    """Application number(s) from HUDOC; a few old rulings only state it in the text."""
    nos = [a.strip() for a in (item.get("appno") or "").split(";") if a.strip()]
    if not nos and (m := _APPNO_RX.search((body or "")[:3000])):
        nos = [m.group(1)]
    if len(nos) > _MAX_APPNOS:     # hundreds of joined applications overflow the case_number index
        nos = nos[:_MAX_APPNOS] + [f"o.fl. (alls {len(nos)})"]
    return "; ".join(nos)


def is_placeholder(item: dict) -> bool:
    """HUDOC lists an English record without any English text (the ruling is in French only)."""
    return str(item.get("isplaceholder")).lower() == "true"


def filename_stem(doc: Document, config: SourceConfig) -> str:
    """verdict_filename, but with only the first number when many applications were joined."""
    stem = verdict_filename(doc, config)
    if len(stem) <= _MAX_STEM:
        return stem
    full, first = doc.case_number, doc.case_number.split(";")[0]
    doc.case_number = f"{first} ofl"
    try:
        return verdict_filename(doc, config)
    finally:
        doc.case_number = full


def _iso(s: str | None) -> date | None:
    try:
        return date.fromisoformat(s[:10]) if s else None
    except ValueError:
        return None


def build_document(group: dict, body: str | None, summary: str | None, source_id: uuid.UUID,
                   config: SourceConfig) -> Document:
    eng, ice = group["english"], group["icelandic"]
    used = ice or eng
    plaintiffs, defendants = parties(eng.get("docname") or "")
    body_text = f"{body.rstrip()}\n\n{ATTRIBUTION}" if body else None
    doc = Document(
        id=uuid.uuid4(), source_id=source_id, external_id=eng["itemid"],
        url=f"{_HUDOC}/eng?i={used['itemid']}",
        raw_api_data={"english": eng, "icelandic": ice, "icelandic_summary": group["icelandic_summary"],
                      "copyright": COPYRIGHT},
        case_number=case_number(eng, body), document_date=_iso(eng.get("kpdate")),
        court=config.abbreviation, verdict_type=group["kind"], instance_tier=config.instance_tier,
        plaintiffs=plaintiffs, defendants=defendants, keywords=keywords(eng),
        summary=summary, body_text=body_text, lower_body_text=None,
    )
    if is_placeholder(eng):
        doc.raw_api_data["body_missing"] = "HUDOC has no English text (French only)"
    # Without a body the Icelandic summary is the only text of the row.
    doc.lang = "is" if ice or (summary and not body) else "en"
    doc.validation_errors = validate(doc, config) or None
    return doc


# ── HTTP / DB ──────────────────────────────────────────────────────────────────

class _Client:
    def __init__(self) -> None:
        self._c = httpx.Client(headers=_HEADERS, follow_redirects=True, timeout=180)
        self._last = 0.0

    def get(self, url: str, **kw: Any) -> httpx.Response:
        wait = self._last + _REQUEST_DELAY - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            r = self._c.get(url, **kw)
            r.raise_for_status()
            return r
        finally:
            self._last = time.monotonic()

    def query(self, q: str) -> list[dict]:
        items, start = [], 0
        while True:
            # Without a sort on a unique key the pages overlap and items go missing
            # (unsorted: 111 of 126 rulings; 'kpdate' ties: 577 of 582 items).
            d = self.get(_QUERY_URL, params={"query": q, "select": _SELECT, "sort": "itemid Ascending",
                                             "start": start, "length": _PAGE}).json()
            items += [r["columns"] for r in d["results"]]
            start += _PAGE
            if start >= d["resultcount"] or not d["results"]:
                ids = {i["itemid"] for i in items}
                if len(ids) != d["resultcount"]:
                    raise RuntimeError(f"HUDOC paging returned {len(ids)} of {d['resultcount']} items")
                return items

    def pdf_text(self, itemid: str) -> tuple[bytes, str | None]:
        r = self.get(_PDF_URL, params={"library": "ECHR", "id": itemid, "filename": f"{itemid}.pdf"})
        if "pdf" not in (r.headers.get("content-type") or ""):
            raise ValueError(f"{itemid}: not a PDF ({r.headers.get('content-type')})")
        return r.content, parse_pdf(r.content) or None


def collect(client: _Client, scope: str) -> list[dict]:
    """HUDOC items of the scope, unique by itemid."""
    found = {i["itemid"]: i for i in client.query(_Q_ICELAND)}
    if scope == "core":
        for q in (_Q_CORE, _Q_ICELANDIC_TEXT):
            found.update((i["itemid"], i) for i in client.query(q))
        appnos = missing_originals(list(found.values()))
        wanted = {_key(i, _ICELANDIC) for i in found.values() if i.get("doctype") in _ICELANDIC}
        for n in range(0, len(appnos), _APPNO_BATCH):
            ors = " OR ".join(f'(appno:"{a}")' for a in appnos[n:n + _APPNO_BATCH])
            # The same application can also have rulings nobody translated; keep the match only.
            found.update((i["itemid"], i) for i in client.query(f"{_Q_ENGLISH} AND ({ors})")
                         if _key(i, _ENGLISH) in wanted)
        left = missing_originals(list(found.values()))
        if left:
            log.warning("%d Icelandic texts without a matching English ruling: %s", len(left), ", ".join(left))
    return list(found.values())


def _load_checkpoint() -> dict[str, str]:
    return json.loads(_CHECKPOINT_FILE.read_text()).get("imported", {}) if _CHECKPOINT_FILE.exists() else {}


def _save_checkpoint(done: dict[str, str]) -> None:
    _CHECKPOINT_FILE.parent.mkdir(exist_ok=True)
    _CHECKPOINT_FILE.write_text(json.dumps({"imported": done, "count": len(done)}, indent=1))


async def _ensure_source(session: AsyncSession, config: SourceConfig) -> uuid.UUID:
    src = (await session.execute(
        select(Source).where(Source.short_name == config.short_name))).scalar_one_or_none()
    if src is not None:
        return src.id
    src_id = uuid.uuid4()
    session.add(Source(id=src_id, short_name=config.short_name,
                       display_name=config.display_name, base_url=_HUDOC))
    await session.flush()
    return src_id


def _v(val: Any) -> Any:
    return sa_null() if val is None else val


async def _upsert(session: AsyncSession, doc: Document) -> None:
    cols = ("url", "raw_api_data", "case_number", "document_date", "court", "verdict_type",
            "instance_tier", "plaintiffs", "defendants", "keywords", "summary", "body_text",
            "lower_body_text", "validation_errors", "lang")
    values = {"id": doc.id, "source_id": doc.source_id, "external_id": doc.external_id,
              **{c: _v(getattr(doc, c)) for c in cols}}
    update_cols = {c: values[c] for c in cols}
    update_cols["updated_at"] = func.now()
    await session.execute(
        pg_insert(Document).values(**values)
        .on_conflict_do_update(constraint="uq_doc_source_external", set_=update_cols))


def _state(group: dict) -> str:
    """Checkpoint value: changes when an Icelandic translation appears."""
    ice, summ = group["icelandic"], group["icelandic_summary"]
    return "|".join(x["itemid"] if x else "-" for x in (ice, summ))


# ── Main ───────────────────────────────────────────────────────────────────────

async def main(limit: int | None, scope: str = "core", dry_run: bool = False,
               icelandic_summaries: bool = True) -> None:
    config = get_config(SHORT_NAME)
    client = _Client()
    items = collect(client, scope)
    groups = group_rulings(items)
    done = _load_checkpoint()
    if not icelandic_summaries:
        drop_new_summaries(groups, done)
    empty = [g for g in groups if is_placeholder(g["english"])
             and not (g["icelandic"] or g["icelandic_summary"])]
    if empty:
        log.info("skipping %d rulings that HUDOC has in French only", len(empty))
    skip = {g["english"]["itemid"] for g in empty}
    todo = [g for g in groups if g["english"]["itemid"] not in skip
            and done.get(g["english"]["itemid"]) != _state(g)]
    todo.sort(key=lambda g: not (g["icelandic"] or g["icelandic_summary"]))   # Icelandic text first
    if limit is not None:
        todo = todo[:limit]
    log.info("%d HUDOC items, %d rulings, %d to import (%d with Icelandic text, %d with Icelandic summary)",
             len(items), len(groups), len(todo), sum(1 for g in todo if g["icelandic"]),
             sum(1 for g in todo if g["icelandic_summary"]))
    if dry_run or not todo:
        return

    await init_db()
    async with _db_conn.AsyncSessionLocal() as session:
        source_id = await _ensure_source(session, config)
        await session.commit()
        rows = (await session.execute(select(Document.external_id, Document.verdict_filename)
                                      .where(Document.source_id == source_id))).all()
    existing_vf = {e: vf for e, vf in rows}
    taken = {vf for vf in existing_vf.values() if vf}

    ok = warn = fail = 0
    for i, g in enumerate(todo, 1):
        eng = g["english"]
        try:
            used = g["icelandic"] or eng
            pdf, body, summary = None, None, None
            if not is_placeholder(used):
                pdf, body = client.pdf_text(used["itemid"])
                if body is None:                       # decisions from c. 1960 are scans
                    ocr = docling_ocr_pdf(pdf, lang="isl" if g["icelandic"] else "eng")
                    body = _IMAGE_TAG_RX.sub("", ocr or "").strip() or None
            if g["icelandic_summary"]:
                summary_pdf, summary = client.pdf_text(g["icelandic_summary"]["itemid"])
                pdf = pdf or summary_pdf
            d = build_document(g, body, summary, source_id, config)
            vf = existing_vf.get(d.external_id) or unique_verdict_filename(filename_stem(d, config), taken)
            taken.add(vf)
            d.verdict_filename = vf
            path = config.pdf_path(vf)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(pdf)
            async with _db_conn.AsyncSessionLocal() as session:
                await _upsert(session, d)
                await session.execute(update(Document).where(
                    Document.source_id == source_id, Document.external_id == d.external_id)
                    .values(verdict_filename=vf))
                await session.commit()
            try:
                write_markdown(d, config, vf=vf)
            except Exception as exc:
                log.warning("write_markdown failed %s: %s", eng["itemid"], exc)
            done[eng["itemid"]] = _state(g)
            _save_checkpoint(done)
            errs = [e["field"] for e in (d.validation_errors or []) if e["field"] != "keywords"]
            if errs:
                warn += 1
                log.warning("[%d/%d] WARN %s %s: %s", i, len(todo), eng["itemid"], d.case_number, errs)
            else:
                ok += 1
                log.info("[%d/%d] OK   %s %s %s %s", i, len(todo), d.case_number, d.verdict_type,
                         d.document_date, d.lang)
        except Exception as exc:
            fail += 1
            log.error("[%d/%d] FAIL %s: %s", i, len(todo), eng["itemid"], exc, exc_info=True)
    log.info("done: %d ok, %d with warnings, %d failed", ok, warn, fail)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    p = argparse.ArgumentParser()
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--scope", choices=("iceland", "core"), default="core")
    p.add_argument("--no-icelandic-summaries", action="store_true",
                   help="Leave out Icelandic summaries (rights notice: see drop_new_summaries)")
    p.add_argument("--dry-run", action="store_true", help="List and count; import nothing")
    p.add_argument("--new-only", action="store_true", help="Accepted for update_all; known rulings are always skipped")
    a = p.parse_args()
    asyncio.run(main(a.limit, a.scope, a.dry_run, not a.no_icelandic_summaries))
