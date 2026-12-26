"""Import the district court rulings that island.is has taken down, from the text urlausnir.is kept of them.

import_island_missing.py writes the identifiers island.is no longer knows in cache/island/gone.txt. The user decided on
25.12.2026 that these are to be fetched from urlausnir.is. Only the text is there: no keywords, no summary, no PDF, and
for some rulings nothing at all. A ruling that was replaced by a new version (names struck out) is left out when the
new version is here, and of two versions the later one is taken. The document has the identifier it had on island.is, so
that it is not imported twice should it be published again, and says in `validation_errors` that it was taken down.

    uv run --env-file .env python scripts/fetch_urlausnir.py --wanted file      # "body id" pairs, see fetch_urlausnir.py
    uv run --env-file .env python scripts/import_withdrawn_rulings.py --dry-run

Afterwards: backfill_passages.py --source heradsdomstolar, then build_citations.py --all and link_appeals.py.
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
from datetime import date
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import select

import engine.database.connection as _db_conn
from engine.config.sources import get_config
from engine.database.connection import init_db
from engine.database.models import Document, Source
from engine.processors.broken_words import _is_word, mend
from engine.processors.court_names import graphql_to_abbreviation
from engine.processors.extractor import _heradsdomur_case_type
from engine.processors.renderer import unique_verdict_filename, verdict_filename, write_markdown
from engine.processors.smaerri_nefndir import MONTHS, web
from engine.processors.validator import validate
from scripts.import_island_missing import wanted
from scripts.import_urlausnir import upsert_statement
from scripts.import_urlausnir_smaerri import shingles

log = logging.getLogger(__name__)

SOURCE = "heradsdomstolar"
COURTS = {33306: "Héraðsdómur Reykjavíkur", 33307: "Héraðsdómur Vesturlands", 33308: "Héraðsdómur Vestfjarða", 33309: "Héraðsdómur Norðurlands vestra",
          33310: "Héraðsdómur Norðurlands eystra", 33311: "Héraðsdómur Austurlands", 33312: "Héraðsdómur Suðurlands", 33313: "Héraðsdómur Reykjaness"}
TAKEN_DOWN = "Dómurinn er ekki lengur birtur á island.is; textinn er frá urlausnir.is"

_UPPER = "A-ZÁÉÍÓÚÝÞÆÖ"
_MONTH = "|".join(MONTHS)
_DAY = re.compile(rf"(?P<day>\d{{1,2}})\. ?(?P<month>{_MONTH})\s+(?P<year>\d{{4}})|Ár(?:ið)?\s+(?P<y>\d{{4}}),?\s+(?:\w+\s+)?(?P<d>\d{{1,2}})\.?\s+(?P<m>{_MONTH})", re.I)
_HEARD = re.compile(rf"dómteki\w+[^.\d]{{0,60}}(\d{{1,2}}\. ?(?:{_MONTH}))", re.I)
_CASE = re.compile(r"\bmál(?:i)? nr\.\s*[A-Z]\s*-\s*\d+\s*/\s*\d{4}\s*:?\s*", re.I)
_BODY = re.compile(r"\b(?:Dómur|Úrskurður|DÓMUR|ÚRSKURÐUR)\b:?(?:\s+Héraðsdóms\s+\w+(?:\s\w+)?\s+\d+\. ?\w+\s+\d{4})?\s+(?=\S)|(?=\b(?:1\.? )?(?:Mál (?:þetta|ið)|Málið|Þetta mál)\b)")
_LABELLED = re.compile(r"Ákærandi:\s*(.+?)\s*Ákærð[aiu]:\s*(.+?)\s*Dómari:.+?(?=\bÁr \d{4})", re.S)
_ORDER = re.compile(r"\s*(?:(?<=\s)\d{1,3}\s+)?\b(D ?ó ?m ?s ?o ?r ?ð|Ú ?r ?s ?k ?u ?r ?ð ?a ?r ?o ?r ?ð)\s*(?::\s*|(?=\n\n|$))|(?:\d{1,3}\s+)?\b(?-i:(DÓMSORÐ|ÚRSKURÐARORÐ)\s+(?=[A-ZÁÉÍÓÚÝÞÆÖ]))", re.I)
_SECTION = re.compile(r"[IVX]{1,5}\.?|\d{1,2}(?:\.\d{1,2})*\.? (?:Niðurstaða|Málsatvik|Málavextir)")


class Read(NamedTuple):
    day: date | None
    plaintiffs: list[dict] | None
    defendants: list[dict] | None
    text: str


def _without_page_numbers(raw: str) -> str:
    """Page numbers stand alone among wide spaces, one higher each time, a page apart."""
    page, last, cut = None, 0, []
    for m in re.finditer(r"(?<=\s\s)(\d{1,3})(?=\s\s)", raw):
        if (int(m[1]) in (1, 2) if page is None else int(m[1]) == page + 1) and m.start() - last >= 900:
            page, last = int(m[1]), m.start()
            cut.append(m.span())
    for a, b in reversed(cut):
        raw = raw[:a] + raw[b:]
    return raw


def _repair(text: str) -> str:
    """Spaces the text layer of the PDF put into words, numbers and punctuation, and the boxes it lost."""
    text = "\n\n".join(mend(" ".join(p.split()))[0] for p in text.split("\n\n"))
    text = re.sub(r"\b([A-Z]) ?- ?(\d+) ?/ ?(\d) ?(\d) ?(\d) ?(\d)\b", r"\1-\2/\3\4\5\6", text)
    text = re.sub(r"\( +", "(", re.sub(r" +([),.;:](?!\.))", r"\1", text))
    text = re.sub(r",(?=[,.](?:\s|$))", ", […]", text)
    text = re.sub(rf"(?<!\d)([1-3]) (\d)\.(?= ?(?:{_MONTH}))", r"\1\2.", text)
    text = re.sub(rf"((?:{_MONTH}) )([12]) ?(\d) ?(\d) ?(\d)(?!\d)", r"\1\2\3\4\5", text)
    text = re.sub(r"(?<![\d.,])\d{1,3}(?:\. ?\d ?\d ?\d)+(?= krón| kr\.)", lambda m: m[0].replace(" ", ""), text)
    text = re.sub(r"(\w{2,}) - (?=(?:og|eða) )", r"\1- ", text)
    return re.sub(r"(\w{3,}) - ([a-záéíóúýðþæö]{3,})", lambda m: m[1] + m[2] if _is_word(m[1].lower() + m[2]) else m[0], text)


def read(raw: str) -> Read:
    raw = raw.replace("\xa0", " ").replace("\r", "")
    if raw.strip().count("\n") > 20:                                       # a web page; otherwise a PDF on one line
        text = "\n\n".join(web(raw))
    else:
        bare = re.search(rf"\s1\s+[{_UPPER}]", raw[:1200])                 # the paragraphs have bare numbers, like the pages
        text = raw.strip() if bare else _without_page_numbers(raw.strip())
        text = _repair(re.sub(rf"(?:(?<=\d\d\d\d\.)|(?<!\d\.)(?<=[.:;“])) {{3,}}(?=[{_UPPER}\d„])", "\n\n", text))
    if m := _LABELLED.search(text, 0, 3000):
        sides, start = [m[1], m[2]], m.end()
    else:
        case, against = _CASE.search(text, 0, 1500), re.search(r"\bgegn\b", text[:3000])
        body = _BODY.search(text, against.end(), 4000) if against else None
        sides = [text[case.end() if case else 0:against.start()], text[against.end():body.start()]] if body else []
        start = body.end() if body else 0
    day = _DAY.search(text, 0, min(start or 600, 600))
    names = [" ".join(re.split(r"_{3,}", s)[0].split()).strip(" :") for s in sides]
    text = _ORDER.sub(lambda m: f"\n\n## {(m[1] or m[2]).replace(' ', '').capitalize()}:\n\n", text[start:])
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    return Read(date(int(day["year"] or day["y"]), MONTHS.index((day["month"] or day["m"]).lower()) + 1, int(day["day"] or day["d"])) if day else None,
                *([[{"name": n, "lawyer": None}] if n else None for n in names] or [None, None]),
                "\n\n".join(f"## {p}" if _SECTION.fullmatch(p) else p for p in paragraphs))


def is_ruling(raw: str) -> bool:
    """Not one of the forms the courts tried out ('### Hér hefst texti úrlausnarinnar', 'Bara prufa')."""
    return "###" not in raw and bool(re.search(r"\w", raw))


def latest(rows: list[tuple[dict, str]]) -> list[tuple[dict, str]]:
    """The latest version of each ruling: the same case, pronounced on the same day."""
    newest: dict[tuple, tuple[dict, str]] = {}
    for row, raw in sorted(rows, key=lambda x: x[0]["dagsetning"]):
        newest[row["malsnr"][0], read(raw).day or row["dagsetning"]] = (row, raw)
    order = {id(row): i for i, (row, _) in enumerate(rows)}
    return sorted(newest.values(), key=lambda x: order[id(x[0])])


def already_here(ruling: Read, same_number: list[tuple[date | None, str | None]]) -> bool:
    """Whether one of the documents with this case number is this ruling: the same day, or all but the same text.

    A case sent back and judged again can have all but the same text too; then it was heard on another day."""
    new, heard = shingles(ruling.text), _HEARD.search(ruling.text)
    for day, text in same_number:
        old, then = shingles(text), _HEARD.search(text or "")
        if ruling.day and day == ruling.day:
            return True
        if heard and then and heard[1] != then[1]:
            continue
        if old and len(new & old) >= 0.93 * min(len(new), len(old)):
            return True
    return False


def build_document(body: int, row: dict, answer: dict, *, source_id: uuid.UUID) -> Document | None:
    if not is_ruling(answer["texti_urlausnar"]):
        return None
    config, ruling, number = get_config(SOURCE), read(answer["texti_urlausnar"]), row["malsnr"][0]
    doc = Document(
        id=uuid.uuid4(), source_id=source_id, external_id=wanted([row], set())[0], url=row["html_slod"],
        raw_api_data={"origin": "urlausnir.is", "listi": row, "texti_md5": answer.get("texti_urlausnar_md5")},
        case_number=number, document_date=ruling.day or date.fromisoformat(row["dagsetning"]), court=graphql_to_abbreviation(COURTS[body]),
        verdict_type=row["tegund"].capitalize(), instance_tier=config.instance_tier, case_type=_heradsdomur_case_type(number),
        plaintiffs=ruling.plaintiffs, defendants=ruling.defendants, keywords=None, summary=None, body_text=ruling.text, lower_body_text=None,
    )
    doc.validation_errors = [*validate(doc, config), {"field": "url", "message": TAKEN_DOWN}]
    return doc


async def run(*, dry_run: bool) -> None:
    data, config = Path(os.environ["DATA_DIR"]), get_config(SOURCE)
    gone = set((data / "cache/island/gone.txt").read_text().split())
    found, silent = [], 0
    for body in COURTS:
        for row in json.loads((data / f"raw/urlausnir/{body}/listi.json").read_text(encoding="utf-8"))["listi"]:
            if gone.isdisjoint(wanted([row], set())):
                continue
            file = data / f"raw/urlausnir/{body}/{row['merkimidi_id']}.json"
            if not file.exists():
                silent += 1
                continue
            answer = json.loads(file.read_text(encoding="utf-8"))["færsla"]
            if is_ruling(answer["texti_urlausnar"]):
                found.append((body, row, answer))
            else:
                log.info("%s %s is a form, not a ruling", row["malsnr"], row["dagsetning"])
    kept = {id(row) for row, _ in latest([(row, a["texti_urlausnar"]) for _, row, a in found])}
    async with _db_conn.AsyncSessionLocal() as session:
        source_id = (await session.execute(select(Source.id).where(Source.short_name == SOURCE))).scalar_one()
        names = dict((await session.execute(select(Document.external_id, Document.verdict_filename).where(Document.source_id == source_id))).all())
        taken, imported = {v for v in names.values() if v}, 0
        for body, row, answer in found:
            doc = build_document(body, row, answer, source_id=source_id)
            same = (await session.execute(select(Document.document_date, Document.body_text).where(
                Document.source_id == source_id, Document.case_number == doc.case_number, Document.external_id != doc.external_id))).all()
            skip = "a later version is taken" if id(row) not in kept else "already here" if already_here(read(answer["texti_urlausnar"]), same) else None
            log.info("%-12s %s %-16s %s %7d  %s | %s | %s", doc.case_number, doc.document_date, doc.court, doc.verdict_type, len(doc.body_text or ""), skip or "",
                     (doc.plaintiffs or [{}])[0].get("name"), (doc.defendants or [{}])[0].get("name"))
            if skip:
                continue
            imported += 1
            if dry_run:
                continue
            doc.verdict_filename = names.get(doc.external_id) or unique_verdict_filename(verdict_filename(doc, config), taken)
            taken.add(doc.verdict_filename)
            await session.execute(upsert_statement(doc))
            write_markdown(doc, config, vf=doc.verdict_filename)
        await session.commit()
    log.info("%d taken down: %d without text at urlausnir.is, %d with it, %d imported%s", len(gone), silent, len(found), imported, " (dry run, nothing written)" if dry_run else "")


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    await init_db()
    await run(dry_run=args.dry_run)


if __name__ == "__main__":
    asyncio.run(main())
