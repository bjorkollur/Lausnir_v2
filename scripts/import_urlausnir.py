"""Import rulings from urlausnir.is. Icelandic committees: insurance 1999–2016, finance 2001–2016, consumer complaints 2006–2019
(opinions of kærunefnd lausafjár- og þjónustukaupa, which became kærunefnd vöru- og þjónustukaupa at the start of
2020) and student loans from 2000 on (málskotsnefnd LÍN and its successor, one source). And the judgments of the
Court of Justice of the European Union from 1954 on, in English (read by engine/processors/cjeu.py); a text filed
there under a case it is not about is left out.

Input: raw/urlausnir/{body}/listi.json and {id}.json, fetched by sync_urlausnir.py (scripts/fetch_urlausnir.py).
The committees' own sites begin where this script stops (import_nefndir.py with the cases of 2017,
import_kaeruna_voruthjonusta.py with those of 2020), so the two never hold the same case; the student loan cases
and the EU judgments come only from here. Rerunning updates the same documents.

Most texts come from PDFs whose words are often broken by stray spaces; engine/processors/broken_words.py mends
them. The student loan rulings come from web pages and need no mending. The text as it was fetched stays on disk.

    uv run --env-file .env python scripts/import_urlausnir.py --dry-run
    uv run --env-file .env python scripts/import_urlausnir.py --source urnefnd_fjarmal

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
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import func, null as sa_null, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

import engine.database.connection as _db_conn
from engine.config.sources import SourceConfig, get_config
from engine.database.connection import init_db
from engine.database.models import Document
from engine.processors.broken_words import mend
from engine.processors.cjeu import read_ruling
from engine.processors.renderer import unique_verdict_filename, verdict_filename, write_markdown
from engine.processors.validator import validate
from scripts.import_nefndir import FJA_HEAD_RX, VAT_HEAD_RX, _ensure_source, fja_summary, reykjavik_date, vat_conclusion

log = logging.getLogger(__name__)


class Bodies(NamedTuple):
    numbers: tuple[int, ...]            # the bodies' numbers at urlausnir.is
    last_year: int | None = None        # the last case year taken from there, when another importer carries on


BODIES = {
    "urnefnd_vatrygg": Bodies((7611,), 2016),
    "urnefnd_fjarmal": Bodies((51563,), 2016),
    "kaeruna_voruthjonusta": Bodies((390343,), 2019),
    "malskotsnefnd_namsmanna": Bodies((390346, 390345)),
    "esb_domstollinn": Bodies((635,)),
}
_FILES_NAMED_BY_NUMBER = {"urnefnd_vatrygg", "urnefnd_fjarmal"}

_MONTHS = ["janúar", "febrúar", "mars", "apríl", "maí", "júní", "júlí", "ágúst", "september", "október", "nóvember", "desember"]
_DATE = r"(\d{1,2})\.\s?(?:(\d{1,2})\.\s?(\d{4})|(" + "|".join(_MONTHS) + r")\s+(\d{4}))"
_ARRIVED = re.compile(r"[Mm]álskot\w*,?\s+(?:er\s+)?(?:móttekið|barst|dags)[^\d\n]{0,12}" + _DATE
                      + r"|[Mm]álið\s+barst[^.]{0,120}?" + _DATE)

_TITLE = re.compile(r"ÚRSKURÐARNEFND(?:Í|UM)[A-ZÁÉÍÓÚÝÐÞÆÖ]+\d*")                 # the running title, spaces removed
_RULE = re.compile(r"[_\s]*_{3}[_\s]*")
_VAT_START = re.compile(r"^Mál(?:[ \t]+nr)?\b\.?[ \t]*\d+[ \t]*\.?/", re.M)
_SCRAP = 500                                                                        # a next heading without its ruling

_CAP = "A-ZÁÉÍÓÚÝÞÆÖ"
_COMPANY = r"(?:\w*trygginga?r?f[ée]lag|Tryggingamiðstöðin)"
_EVIDENCE = re.compile(r"(?:^|(?<=\s))Gögn[.:]?\w?[ \t]*$|^(?:1[.)]\s*)?Málskot,?\s", re.M)
_PARTY = re.compile(rf"(?:og\s+)?(?:\(?[{_CAP}](?:[-\s]?\d)?\)?(?=\s*$|\s*[,&(]|\s*v/|\s+(?:og|v\.|v|vegna|h\.?f|ehf)(?![\w]))"
                    rf"|{_COMPANY}|\W*v/|\W*v\.\s|\W*vegna\b|gegn\b)|og$|.*\bf\.\s?h\.|.*\([{_CAP}]\d?\)")
_SURE_PARTY = re.compile(rf"og$|(?:og\s+)?{_COMPANY}|[{_CAP}]$")
_REOPENED = re.compile(r"endurupp(?:taka|tekið)", re.I)
_INSURANCE = re.compile(r"\b(\w{3,}trygging)(?:ar|u|arinnar|unni)?\b(?:(?=\s+(\w+)))?", re.I)
_INSURED = {"ökumanns": "ökumanns", "sjómanna": "sjómanna", "launþega": "launþega", "vinnuveitanda": "vinnuveitanda",
            "verktaka": "verktaka", "húseiganda": "húseiganda", "byggingarstjóra": "byggingarstjóra", "fasteignasala": "fasteignasala",
            "lögmanns": "lögmanna", "lögmanna": "lögmanna", "sveitarfélags": "sveitarfélags", "sveitarfélagsins": "sveitarfélags",
            "atvinnureksturs": "atvinnureksturs", "atvinnurekstrar": "atvinnureksturs",
            **dict.fromkeys(["bifreiðar", "bifreiðarinnar", "bifreiða", "bifreiðanna", "ökutækis", "ökutækisins", "ökutækja"], "ökutækis")}
_MISSPELT = {"Ábyrgðatrygging": "Ábyrgðartrygging", "Ábygðartrygging": "Ábyrgðartrygging", "Húseigandatrygging": "Húseigendatrygging",
             "Heimilstrygging": "Heimilistrygging"}
_TITLE_IN_LINE = re.compile(r"[ \t]+ÚRSKURÐARNEFND(?:\s+UM(?:\s+VIÐSKIPTI(?:\s+VIÐ(?:\s+FJÁRMÁLAFYRIRTÆKI(?:[ \t]+\d{1,3}\b)?)?)?)?)?")

_OPINION_HEAD = re.compile(r"\bM\s?[-–]\s?(\d+[a-z]?)\s?/\s?(\d{4})\b")
_OPINION_SENTENCE = re.compile(r"\bálit\s+í\s+máli\w*\s+(?:nr\.?\s*)?(?:M\s?[-–]\s?)?(\d+[a-z]?)\s?/\s?(\d{4})\b")
_OPINION_FILE = re.compile(r"\b0*(\d+[a-z]?)\s*-\s*(\d{4})\b")
_REOPENED_OPINION = re.compile(r"\s*(?:\d\s*\n\s*)?M\W?\d[^\n]*\bEndurupptaka\b")
_FIRST_SECTION = re.compile(r"^I\.?\n(.*?)^II\.?$", re.M | re.S)
_ASKED = re.compile(r".{0,220}?\bum álit\w* (?:kærunefndar\w*|nefndarinnar)(?: lausafjár- og þjónustukaupa?)?,? (?=(?:vegna|varðandi)\b)")
_OPERATIVE = re.compile(r"^\W*Álitsorð\W*$", re.M)
_NAME = rf"[{_CAP}][\w.]*(?:[ \t]+[{_CAP}][\w.]*)+"
_SIGNED = re.compile(rf"^[ \t]*{_NAME}(?:,?[ \t]+(?:hrl|hdl|formaður))*[.,]?[ \t]*$", re.M)
_COMMITTEE = re.compile(r"\b" + " ?".join("lausafjár") + r" *-(\s*)og(\s+)" + " ?".join("þjónustukaup") + r"(?: ?(a))?\b")
_IDENTITY_NUMBER = re.compile(r"\b\d{6}\s?-?\s?\d{4}\b")
_LONGEST_SUBJECT = 600

_WEEKDAYS = ["mánudag", "þriðjudag", "miðvikudag", "fimmtudag", "föstudag", "laugardag", "sunnudag"]
_LOAN_DAY = re.compile(r"\b(" + "|".join(_WEEKDAYS) + r")\w*,? (?:þann )?\d{1,2}\.? (?:" + "|".join(_MONTHS) + r")\b", re.I)
_FULL_DATE = re.compile(r"\b(\d{1,2})\. ?(" + "|".join(_MONTHS) + r") (\d{4})\b")
_LOAN_TITLE = re.compile(r"\W*[LM]\s?-\s?\d+/\d{4}\s*[-–]?\s*")
_LOAN_WORDS = r"(?:Úrskurður|Kæruefni|Málsatvik|Málavextir|Málsmeðferð|Sjónarmið|Niðurstaða|Úrskurðarorð)"
_LOAN_HEADING = re.compile(rf"{_LOAN_WORDS}(?: [^.]{{1,60}}?)?:?|{_LOAN_WORDS}\.|Bókun um frávísun máls\.?", re.I)
_LOAN_SUBJECTS = ["Undanþágur frá afborgun", "Endurgreiðsla námslána", "Ábyrgðarmenn", "Umsóknarfrestur og útborgun", "Lánshæfi",
                  "Skilyrði lánveitingar", "Námsframvinda", "Námslengd", "Námslok", "Útreikningur námslána", "Búsetuskilyrði",
                  "Niðurfelling ábyrgðar", "Skólagjöld", "Ofgreidd lán", "Leiðrétting námslána", "Framfærsla"]
_SAME_SUBJECT = {"undanþága frá afborgun": "Undanþágur frá afborgun", "undarþágur frá afborgun": "Undanþágur frá afborgun"}
_NO_SUBJECT = re.compile(r"(?:Málinu|Synjun|Beiðni|Höfnun|Vegna|Úrskurður|Afturköllun)\b", re.I)


# ── Number and date ───────────────────────────────────────────────────────────

def _filed(row: dict) -> str | None:
    """The number in the name of the ruling's file: '…-2013-213' is 213/2013."""
    m = re.search(r"-(\d{4})-(\d+)", row["vefid2"])
    return f"{int(m[2])}/{m[1]}" if m else None


def _marked_reopened(row: dict) -> bool:
    return bool(_REOPENED.search(row["vefid2"] + " " + (row.get("adgreiningarheiti") or "")))


def case_number(row: dict, rows: list[dict]) -> tuple[str | None, str | None]:
    """(number, the number as printed when that is not the one used).

    The printed number is wrong when it is unreadable, or when it belongs to another ruling and the file is
    named otherwise. A reopened case has two rulings under one number."""
    printed, filed = (row.get("malsnr") or [""])[0], _filed(row)
    clash = any(r is not row and printed in r["malsnr"] and not _marked_reopened(r) for r in rows)
    if filed and filed != printed and (clash or not re.fullmatch(r"\d+/\d{4}", printed)):
        return filed, printed
    return printed or None, None


def _printed_number(text: str) -> str | None:
    """The number an opinion gives itself, when its heading and its opening sentence agree."""
    head, sentence = _OPINION_HEAD.search(text, 0, 700), _OPINION_SENTENCE.search(text, 0, 700)
    return f"{head[1]}/{head[2]}" if head and sentence and head.groups() == sentence.groups() else None


def opinion_number(row: dict, rows: list[dict], text: str) -> tuple[str, str | None]:
    """(number, the number as printed when that is not the one used).

    The list is right and the print has the wrong year, unless the list has another opinion under the same
    number or the file is named as the print says."""
    listed, printed = row["malsnr"][0], _printed_number(text)
    file = _OPINION_FILE.search(unquote((row.get("pdf_slod") or "").rpartition("/")[2]))
    if printed and printed != listed and (len(rows) > 1 or file and f"{file[1]}/{file[2]}" == printed):
        return f"M-{printed}", None
    return f"M-{listed}", printed if printed != listed else None


def published_twice(rows: list[dict], texts: dict[int, str]) -> set[int]:
    """Opinions published under a second, wrong number: they carry the number of another one of the same day."""
    listed = {(r["malsnr"][0], r["dagsetning"]) for r in rows}
    return {r["merkimidi_id"] for r in rows
            if (printed := _printed_number(texts.get(r["merkimidi_id"], ""))) and printed != r["malsnr"][0]
            and (printed, r["dagsetning"]) in listed}


def loan_number(row: dict) -> str:
    """'L-07/2011' is L-7/2011; the committees write it both ways."""
    return re.sub(r"-0+(?=\d)", "-", row["malsnr"][0])


def listed_twice(rows: list[dict]) -> set[int]:
    """Student loan rulings listed again as 'L-08/2018': the same number and the same day."""
    kept: dict[tuple[str, str], dict] = {}
    for r in sorted(rows, key=lambda r: r["malsnr"][0] != loan_number(r)):
        kept.setdefault((loan_number(r), r["dagsetning"]), r)
    return {r["merkimidi_id"] for r in rows} - {r["merkimidi_id"] for r in kept.values()}


def loan_date(row: dict, text: str) -> tuple[date, str | None]:
    """(date, what is wrong with it).

    Rulings from January and February sometimes carry last year's number. The date is moved by a year when the
    weekday fits only then and the text names two or more dates in between; otherwise the listed date stands."""
    text, listed = " ".join(text.split()), date.fromisoformat(row["dagsetning"])
    weekday = _LOAN_DAY.search(text, 0, 1200)
    if not weekday or _WEEKDAYS[listed.weekday()] == weekday[1].lower():
        return listed, None
    named = set()
    for day, month, year in _FULL_DATE.findall(text):
        try:
            named.add(date(int(year), _MONTHS.index(month) + 1, int(day)))
        except ValueError:
            continue
    try:
        next_year = listed.replace(year=listed.year + 1)
    except ValueError:                                                              # 29 February
        return listed, None
    between = sorted(d for d in named if listed < d <= next_year)
    if len(between) < 2:
        return listed, None
    if _WEEKDAYS[next_year.weekday()] == weekday[1].lower():
        return next_year, None
    first = between[0]
    return listed, f"Dagsetning ({listed}) er á undan atvikum sem textinn nefnir ({first.day}.{first.month}.{first.year})"


def is_reopened(row: dict, text: str) -> bool:
    evidence = _EVIDENCE.search(text, 0, 3000)
    head = text[:evidence.start()] if evidence else text[:600]
    return _marked_reopened(row) or bool(re.search(r"^[^\n]{0,40}\bendurupp(?:taka|tekið)", head, re.I | re.M))


def wanted(rows: list[dict], source: str) -> list[dict]:
    last = BODIES[source].last_year
    if last is None:
        return rows
    named = source in _FILES_NAMED_BY_NUMBER
    return [r for r in rows if int((named and _filed(r) or r["malsnr"][0]).rpartition("/")[2]) <= last]


def _arrived(text: str) -> date | None:
    m = _ARRIVED.search(text)
    if not m:
        return None
    day, month, year, name, named_year = [g for g in (m.groups()[:5], m.groups()[5:]) if g[0]][0]
    try:
        return date(int(year or named_year), int(month) if month else _MONTHS.index(name) + 1, int(day))
    except ValueError:
        return None


def decision_date(row: dict, text: str) -> tuple[date, str | None]:
    """(date, what is wrong with it). The listed date stands unless the case had not arrived by then."""
    listed, arrived, signed = date.fromisoformat(row["dagsetning"]), _arrived(text), reykjavik_date(text[-2500:])
    if not arrived or listed >= arrived:
        return listed, None
    if signed and signed >= arrived:
        return signed, None
    return listed, f"Dagsetning ({listed}) er á undan því að málskot barst ({arrived.day}.{arrived.month}.{arrived.year})"


# ── Text ──────────────────────────────────────────────────────────────────────

def _loan_text(raw: str) -> str:
    """A web page saved as wrapped lines: an indented line begins a paragraph, and the headings are known."""
    paragraphs: list[list[str]] = [[]]
    for line in raw.replace("\xa0", " ").replace("\r", "").split("\n"):
        if not line.strip() or re.match(r" {3,}\S", line):
            paragraphs.append([])
        paragraphs[-1].append(line)
    joined = [" ".join(" ".join(p).split()) for p in paragraphs]
    return "\n\n".join(f"## {p}" if _LOAN_HEADING.fullmatch(p) else p for p in joined if p)


def ruling_text(raw: str, source: str) -> tuple[str, int]:
    """(text from its heading on, without page furniture, words mended)."""
    if source == "malskotsnefnd_namsmanna":
        return _loan_text(raw), 0
    lines = [re.sub(r"[ \t]+$", "", x).lstrip() for x in raw.replace("\xa0", " ").replace("\r", "").split("\n")]
    text, mended = mend("\n".join(lines))
    text = text.replace("erf undur", "er fundur")
    text = "\n".join(x for x in text.split("\n")
                     if not (_TITLE.fullmatch(re.sub(r"\s", "", x)) or _RULE.fullmatch(x) or re.fullmatch(r"\d{1,4}", x)
                             or "Sími" in x and "Fax" in x))
    if source == "kaeruna_voruthjonusta":
        text = _COMMITTEE.sub(lambda m: f"lausafjár-{m[1] or ' '}og{m[2]}þjónustukaup{m[3] or ''}", text)
        return re.sub(r"\n{3,}", "\n\n", text).strip(), mended
    head_rx = VAT_HEAD_RX if source == "urnefnd_vatrygg" else FJA_HEAD_RX
    start = _VAT_START.search(text) if source == "urnefnd_vatrygg" else None
    text = _TITLE_IN_LINE.sub("", text[start.start():] if start else text.lstrip())
    for m in head_rx.finditer(text, 1):
        if len(text) - m.start() < _SCRAP:
            text = text[:m.start()]
            break
        log.warning("a second heading inside the text: %r", m[0])
    return re.sub(r"\n{3,}", "\n\n", text).strip(), mended


def read_header(text: str) -> tuple[list[str], str | None]:
    """(insurances, what the case is about) from the lines above 'Gögn.' in an insurance ruling."""
    evidence = _EVIDENCE.search(text, 0, 3000)
    if not evidence:
        return [], None
    lines = [x.strip() for x in text[:evidence.start()].split("\n")[1:] if x.strip() and not re.match(r"\W*Endurupp", x, re.I)]
    sure = [i for i, x in enumerate(lines) if _SURE_PARTY.match(x)]
    at = sure[-1] + 1 if sure else 0
    while at < len(lines) and (_PARTY.match(lines[at]) or at and lines[at][0].islower()):
        at += 1
    insurances = []
    for m in _INSURANCE.finditer(" ".join(lines[:at])):
        if not m[1].lower().startswith("vátrygging"):
            kind = m[1].capitalize()
            name = " ".join(filter(None, [_MISSPELT.get(kind, kind), _INSURED.get((m[2] or "").lower())]))
            if name not in insurances:
                insurances.append(name)
    subject = " ".join(" ".join(lines[at:]).split())
    return insurances, subject if len(re.findall(r"\w", subject)) >= 8 else None


def opinion_summary(text: str) -> str | None:
    """What was asked for and what the committee answered, in the opinion's own words."""
    parts = []
    if first := _FIRST_SECTION.search(text):
        lines = first[1].strip().split("\n")
        if len(lines) > 1 and len(lines[0]) < 60 and not lines[0].rstrip().endswith((".", ",")):
            lines = lines[1:]                                                       # the section's heading
        subject = re.sub(r" +([.,])(?=\s|$)", r"\1", " ".join(" ".join(lines).split()))
        subject = _ASKED.sub("", subject, count=1) if _ASKED.match(subject) else subject
        if len(subject) > _LONGEST_SUBJECT:
            ends = [m.end() for m in re.finditer(rf"(?<!\bnr)(?<!\bkr)\.(?= [{_CAP}„])", subject[:_LONGEST_SUBJECT + 2])]
            subject = subject[:ends[-1]] if ends else subject[:_LONGEST_SUBJECT].rpartition(" ")[0] + " …"
        if subject and not _IDENTITY_NUMBER.search(subject):
            parts.append(subject[0].upper() + subject[1:])
    if headings := list(_OPERATIVE.finditer(text)):
        signed = _SIGNED.search(text, headings[-1].end())
        operative = " ".join(text[headings[-1].end():signed.start() if signed else headings[-1].end() + 1500].split())
        if operative and not _IDENTITY_NUMBER.search(operative):
            parts.append("Álitsorð: " + re.sub(r" +([.,])(?=\s|$)", r"\1", operative))
    return " ".join(parts)[:1500] or None


def loan_subject(title: str) -> tuple[str | None, str]:
    """(keyword, subject) from 'L-7/2011 - Námslengd - beiðni um undanþágu'."""
    rest = _LOAN_TITLE.sub("", title, count=1).strip()
    known = next((s for s in _LOAN_SUBJECTS if rest.casefold().startswith(s.casefold())), None)
    if known and re.match(rf"\s+[{_CAP}]", rest[len(known):]):                       # the dash is missing
        detail = rest[len(known):].strip()
        rest = f"{known} – {detail[0].lower()}{detail[1:]}"
    head = re.split(r"\s+[-–]\s*", rest, maxsplit=1)[0].rstrip(".")
    keyword = known or next((s for k, s in _SAME_SUBJECT.items() if rest.casefold().startswith(k)), None)
    if keyword is None and len(head.split()) <= 4 and not _NO_SUBJECT.match(head):
        keyword = head
    subject = re.sub(r"\s+[-–]\s*", " – ", rest)
    return keyword and keyword[0].upper() + keyword[1:], subject[0].upper() + subject[1:].rstrip(".") + "."


def loan_summary(text: str, subject: str) -> str:
    """The subject and the operative part."""
    operative = re.split(r"^## Úrskurðarorð\W*$", text, flags=re.M | re.I)
    tail = " ".join(operative[-1].split()) if len(operative) > 1 else ""
    if _IDENTITY_NUMBER.search(tail):
        tail = ""
    return f"{subject} Úrskurðarorð: {tail}"[:1500] if tail else subject


# ── Document ──────────────────────────────────────────────────────────────────

def eu_case_number(numbers: list[str]) -> str:
    """Joined cases as the EFTA Court's are written here: 'C-6/90 og C-9/90'; more than three by the first."""
    if len(numbers) > 3:
        return f"{numbers[0]} o.fl."
    return " og ".join(filter(None, [", ".join(numbers[:-1]), numbers[-1]]))


def build_eu_judgment(row: dict, answer: dict, *, source_id: uuid.UUID, config: SourceConfig) -> Document | None:
    """The document, or None when the text is not the ruling it is filed under."""
    listed = date.fromisoformat(row["dagsetning"])
    ruling = read_ruling(answer["texti_urlausnar"], row["malsnr"], listed, row.get("vefid"))
    if ruling is None:
        return None
    raw: dict[str, Any] = {"origin": "urlausnir.is", "listi": row, "texti_md5": answer.get("texti_urlausnar_md5"), "ecli": row.get("vefid"),
                           "case_numbers": ruling.numbers}
    if ruling.report:
        raw["report"] = ruling.report
    if ruling.summary_only:
        raw["summary_only"] = True
    if ruling.operative_missing:
        raw["operative_missing"] = True
    if ruling.day != listed:
        raw["date_listed"] = row["dagsetning"]
    summary = ruling.operative
    if summary and len(summary) > 1500:
        summary = summary[:1498].rpartition(" ")[0] + " …"
    doc = Document(
        id=uuid.uuid4(), source_id=source_id, external_id=f"urlausnir-{row['merkimidi_id']}", url=row.get("html_slod") or row.get("pdf_slod"),
        raw_api_data=raw, case_number=eu_case_number(ruling.numbers), document_date=ruling.day, court=config.abbreviation,
        verdict_type=ruling.kind, instance_tier=config.instance_tier,
        plaintiffs=[{"name": n} for n in ruling.applicants] or None, defendants=[{"name": n} for n in ruling.defendants] or None,
        keywords=ruling.keywords or None, summary=summary, body_text=ruling.body, lower_body_text=None, lang=config.lang_default,
    )
    errors = validate(doc, config)
    if ruling.operative_missing:
        errors = [*errors, {"field": "summary", "message": "The operative part is missing from the source text"}]
    doc.validation_errors = errors or None
    return doc


def build_document(row: dict, answer: dict, same_number: list[dict], *, source_id: uuid.UUID, config: SourceConfig) -> Document | None:
    if config.short_name == "esb_domstollinn":
        return build_eu_judgment(row, answer, source_id=source_id, config=config)
    text, mended = ruling_text(answer["texti_urlausnar"], config.short_name)
    if config.short_name == "kaeruna_voruthjonusta":
        number, printed = opinion_number(row, same_number, text)
        day, problem, reopened = date.fromisoformat(row["dagsetning"]), None, bool(_REOPENED_OPINION.match(text))
        keywords, summary, verdict_type = [], opinion_summary(text), "Álit"
    elif config.short_name == "malskotsnefnd_namsmanna":
        number, printed, title = loan_number(row), None, text.partition("\n")[0]
        (day, problem), reopened = loan_date(row, text), "endurupp" in title.casefold()
        keyword, subject = loan_subject(title)
        keywords, summary, verdict_type = [keyword] if keyword else [], loan_summary(text, subject), row["tegund"].capitalize()
    else:
        number, printed = case_number(row, same_number)
        day, problem = decision_date(row, text)
        reopened, verdict_type = is_reopened(row, text), config.verdict_type_default
    if config.short_name == "urnefnd_vatrygg":
        keywords, subject = read_header(text)
        if subject and subject[-1] not in ".?!":
            subject += "."
        summary = " ".join(filter(None, [subject, vat_conclusion(text)]))[:1500] or None
    elif config.short_name == "urnefnd_fjarmal":
        keywords, summary = [], fja_summary(text)
    raw: dict[str, Any] = {"origin": "urlausnir.is", "listi": row, "texti_md5": answer.get("texti_urlausnar_md5"), "mended_words": mended}
    if keywords:
        raw["insurance"] = keywords[0]
    if len(row["malsnr"]) > 1:
        raw["case_numbers"] = row["malsnr"]
    if printed is not None:
        raw["case_number_printed"] = printed
    if day.isoformat() != row["dagsetning"]:
        raw["date_printed"] = row["dagsetning"]
    if reopened:
        raw["reopened"] = True
        keywords = [*keywords, "Endurupptaka"]
    doc = Document(
        id=uuid.uuid4(), source_id=source_id, external_id=f"urlausnir-{row['merkimidi_id']}", url=row.get("pdf_slod") or row.get("html_slod"),
        raw_api_data=raw, case_number=number, document_date=day, court=config.abbreviation,
        verdict_type=verdict_type, instance_tier=config.instance_tier,
        plaintiffs=None, defendants=None, keywords=keywords or None, summary=summary, body_text=text or None, lower_body_text=None,
    )
    errors = validate(doc, config)
    if problem:
        errors = [e for e in errors if e["field"] != "document_date"] + [{"field": "document_date", "message": problem}]
    doc.validation_errors = errors or None
    return doc


def _build(job: tuple[str, uuid.UUID, list[tuple[dict, Path, list[dict]]]]) -> list[dict | str]:
    """The columns of some documents, or the number of a case whose text is about something else (runs in a worker process)."""
    source, source_id, some = job
    out = []
    for row, file, same_number in some:
        # A row's identity is lost on the way to the worker; put the row itself back among its namesakes.
        same = [row if r["merkimidi_id"] == row["merkimidi_id"] else r for r in same_number]
        answer = json.loads(file.read_text(encoding="utf-8"))["færsla"]
        doc = build_document(row, answer, same, source_id=source_id, config=get_config(source))
        out.append({c: getattr(doc, c) for c in _COLUMNS} if doc else f"{row['malsnr'][0]} ({row['dagsetning']})")
    return out


_COLUMNS = ("id", "source_id", "external_id", "url", "raw_api_data", "case_number", "document_date", "court", "verdict_type",
            "instance_tier", "plaintiffs", "defendants", "keywords", "summary", "body_text", "lower_body_text", "lang", "validation_errors")


def upsert_statement(doc: Document):
    """Insert or update; a document that has not changed is not rewritten."""
    columns = (*_COLUMNS, "verdict_filename")
    stmt = pg_insert(Document).values(**{c: sa_null() if getattr(doc, c) is None else getattr(doc, c) for c in columns})
    changed = {c: stmt.excluded[c] for c in columns if c not in ("id", "source_id", "external_id")}
    differs = or_(*(getattr(Document, c).is_distinct_from(new) for c, new in changed.items()))
    return stmt.on_conflict_do_update(constraint="uq_doc_source_external", set_=changed | {"updated_at": func.now()}, where=differs)


def spread(rows: list[dict], sample: int | None) -> list[dict]:
    """`sample` rulings at even intervals from the oldest to the newest, for a trial."""
    if sample is None or sample >= len(rows):
        return rows
    ordered = sorted(rows, key=lambda r: r["dagsetning"])
    return [ordered[i * len(ordered) // sample] for i in range(sample)]


async def run(source: str, *, dry_run: bool, workers: int, sample: int | None = None) -> None:
    config, bodies = get_config(source), BODIES[source]
    rows, files = [], {}
    for body in bodies.numbers:
        folder = Path(os.environ["DATA_DIR"]) / "raw" / "urlausnir" / str(body)
        listed = wanted(json.loads((folder / "listi.json").read_text(encoding="utf-8"))["listi"], source)
        rows += listed
        files |= {r["merkimidi_id"]: f for r in listed if (f := folder / f"{r['merkimidi_id']}.json").exists()}
    log.info("%s: %d rulings%s, %d with text", source, len(rows), f" up to {bodies.last_year}" if bodies.last_year else "", len(files))
    here, twice = [r for r in rows if r["merkimidi_id"] in files], set()
    if source == "kaeruna_voruthjonusta":
        heads = {i: json.loads(f.read_text(encoding="utf-8"))["færsla"]["texti_urlausnar"][:1500] for i, f in files.items()}
        twice = published_twice(here, heads)
    elif source == "malskotsnefnd_namsmanna":
        twice = listed_twice(here)
    if twice:
        log.info("%s: %d left out, the same ruling under a second number: %s", source, len(twice),
                 ", ".join(r["malsnr"][0] for r in here if r["merkimidi_id"] in twice))
        rows, here = [r for r in rows if r["merkimidi_id"] not in twice], [r for r in here if r["merkimidi_id"] not in twice]
    by_number = defaultdict(list)
    for r in rows:
        for n in r["malsnr"]:
            by_number[n].append(r)

    async with _db_conn.AsyncSessionLocal() as session:
        source_id = await _ensure_source(session, config)
        if not dry_run:
            await session.commit()
        known = (await session.execute(select(Document.external_id, Document.verdict_filename, Document.case_number)
                                       .where(Document.source_id == source_id))).all()
    named = {e: vf for e, vf, _ in known if vf}
    taken = set(named.values())
    elsewhere = {n for e, _, n in known if not e.startswith("urlausnir-")}

    jobs = [(r, files[r["merkimidi_id"]], by_number[(r["malsnr"] or [""])[0]]) for r in spread(here, sample)]
    flags, refused, done, written = Counter(), [], 0, 0
    with ProcessPoolExecutor(workers) as pool:
        for built in pool.map(_build, [(source, source_id, jobs[i:i + 100]) for i in range(0, len(jobs), 100)]):
            async with _db_conn.AsyncSessionLocal() as session:
                for columns in built:
                    if isinstance(columns, str):
                        refused.append(columns)
                        continue
                    doc = Document(**columns)
                    if doc.case_number in elsewhere:
                        log.warning("%s is already here from the committee's own site; left out", doc.case_number)
                        continue
                    flags.update(f"{e['field']}: {re.sub(r'[0-9]+', 'N', e['message'])}" for e in doc.validation_errors or [])
                    done += 1
                    if dry_run:
                        continue
                    doc.verdict_filename = named.get(doc.external_id) or unique_verdict_filename(verdict_filename(doc, config).replace(".", ""), taken)
                    taken.add(doc.verdict_filename)
                    if (await session.execute(upsert_statement(doc))).rowcount:
                        written += 1
                        write_markdown(doc, config, vf=doc.verdict_filename)
                await session.commit()
    log.info("%s: %d rulings, %s", source, done, "nothing written (dry run)" if dry_run else f"{written} new or changed")
    if refused:
        log.info("%s: %d left out, the text is about something else: %s", source, len(refused), ", ".join(refused))
    for flag, n in flags.most_common(12):
        log.info("   %5d  %s", n, flag)


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=sorted(BODIES), help="one committee only")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--sample", type=int, help="a trial: only so many rulings, spread evenly over the years")
    ap.add_argument("--workers", type=int, default=5)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    await init_db()
    for source in [args.source] if args.source else sorted(BODIES):
        await run(source, dry_run=args.dry_run, workers=args.workers, sample=args.sample)


if __name__ == "__main__":
    asyncio.run(main())
