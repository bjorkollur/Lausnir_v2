"""Fetch Alþingi's preparatory works (bills with explanatory notes, committee opinions)
to disk: the RAW layer of the `logskyringargogn` source. Nothing here touches the database;
import_althingi.py parses what this writes.

Alþingi's robots.txt asks for 5 s between requests and points automated clients to its XML
service, which has the metadata; the text itself is in the PDFs. The HTML pages sit behind
a bot challenge and are not used. Run at most ONE process at a time.
Every step is resumable: a file already on disk is not fetched again.

Layout under {RAW_DIR}/logskyringargogn/ ({lt} = parliament, {nr} = document number):
  catalog/skjol/{lt}.xml      every document of a parliament (type, date, PDF address)
  catalog/mal/{lt}.xml        every case of a parliament
  mal/{lt}-{case}.xml         one bill: title, outcome, acts it amends, subjects, documents
  log/{lt}-{nr}.pdf           the adopted text of a bill whose act number the importer could
                              not find (catalog/act_unknown.json): it has the final title
  skjal/{lt}-{nr}.xml         metadata of a document no fetched bill lists
                              (opinions on resolutions: their case number and title)
  {lt}-{nr}.pdf               the document; {lt}-{nr} (nr with 4 digits) is the external_id
  catalog/lagasafn.zip        the consolidated acts, whose pages link to their bills
  catalog/pdf.jsonl           what was fetched, with the reprint number at the time
  errors/fetch.jsonl          failed requests, tried again on the next run

Usage:
    uv run python scripts/fetch_althingi.py                       # 1999 to date, newest first
    uv run python scripts/fetch_althingi.py --lthing 148 149
    uv run python scripts/fetch_althingi.py --adopted    # after an import, see log/ above
    uv run python scripts/fetch_althingi.py --current    # weekly: the newest parliament on
                                  # disk and any newer one, with new lists, unfinished bills
                                  # again, reprinted documents, and the lagasafn archive
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.config.sources import RAW_DIR  # noqa: E402

ROOT = Path(RAW_DIR) / "logskyringargogn"
CATALOG = ROOT / "catalog"
XML = "https://www.althingi.is/altext/xml"
LAGASAFN_ZIP = "https://www.althingi.is/lagasafn/zip/nuna/allt.zip"
DELAY = 5.0
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; Lausnir/2.0; +https://lausnir.is)"}
MAX_CONSECUTIVE_FAILURES = 5

FIRST_LTHING, LAST_LTHING = 123, 158
FIRST_DATE = "1999-01-01"
# robots.txt disallows these two documents by name.
DISALLOWED = {(148, 1241), (148, 1288)}
# The PDF that Alþingi serves under these numbers is another document: a question to a
# minister that was also numbered 23, a copy of 139/1273 and a copy of 151/454.
WRONG_PDF = {(139, 23), (139, 1263), (151, 456)}

log = logging.getLogger("fetch_althingi")


# ── Catalogue (pure) ───────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Skjal:
    lthing: int
    nr: int
    date: str            # 'YYYY-MM-DD' or ''
    type: str            # skjalategund as Alþingi writes it
    pdf: str | None
    reprint: int = 0

    @property
    def external_id(self) -> str:
        return f"{self.lthing}-{self.nr:04d}"


def kind(skjalategund: str) -> str | None:
    """'Frumvarp' or 'Nefndarálit' for the types this source holds, else None.
    A bill as it stands after the second reading has no explanatory notes and is left out."""
    t = skjalategund.strip().lower()
    if "eftir 2. umr" in t:
        return None
    if "frumvarp" in t or t.startswith("frv."):
        return "Frumvarp"
    if t.startswith(("nál.", "frhnál.", "nefndarálit", "framhaldsnefndarálit")):
        return "Nefndarálit"
    return None


def parse_skjol(xml: bytes) -> list[Skjal]:
    out = []
    for el in ET.fromstring(xml.strip()).iter("þingskjal"):
        pdf = (el.findtext("slóð/pdf") or "").strip().replace("http://", "https://") or None
        out.append(Skjal(int(el.get("þingnúmer")), int(el.get("skjalsnúmer")),
                         (el.findtext("útbýting") or "").strip()[:10],
                         (el.findtext("skjalategund") or "").strip(), pdf,
                         int(el.findtext("uppprentun") or 0)))
    return out


def wanted(skjol: list[Skjal]) -> list[Skjal]:
    return [s for s in skjol if kind(s.type) and s.date >= FIRST_DATE
            and (s.lthing, s.nr) not in DISALLOWED | WRONG_PDF]


def bill_cases(xml: bytes) -> list[int]:
    """Case numbers of the bills in a parliament's case list."""
    out = []
    for el in ET.fromstring(xml.strip()).iter("mál"):
        teg = el.find("málstegund")
        if teg is not None and teg.get("málstegund") == "l":
            out.append(int(el.get("málsnúmer")))
    return out


def case_documents(xml: bytes) -> set[int]:
    """Document numbers a case file lists (its own, not those named under its votes)."""
    root = ET.fromstring(xml.strip())
    return {int(s.get("skjalsnúmer")) for s in root.findall("þingskjöl/þingskjal")}


_FINAL_RX = re.compile(r"Samþykkt|Ekki útrætt|afturköllu|kallað aftur|dregið til baka|fellt|"
                       r"vísað til ríkisstjórnar|vísað frá", re.I)


def is_final(xml: bytes) -> bool:
    return bool(_FINAL_RX.search(ET.fromstring(xml.strip()).findtext("mál/staðamáls") or ""))


# ── HTTP and disk ──────────────────────────────────────────────────────────────

class Host:
    """One client, with a fixed pause after every request."""

    def __init__(self) -> None:
        self.client = httpx.Client(headers=HEADERS, timeout=90.0, follow_redirects=True)
        self.failures = 0

    def get(self, url: str, key: str, magic: bytes) -> bytes | None:
        """The body, or None (logged) after three tries. A refusal (401, 403, 429) is not
        tried again; several failures in a row stop the run."""
        detail = ""
        for attempt in range(3):
            try:
                r = self.client.get(url)
            except httpx.HTTPError as e:
                detail = type(e).__name__
                time.sleep(DELAY + 30 * (attempt + 1))
                continue
            time.sleep(DELAY)
            if r.status_code == 200 and r.content.lstrip()[:len(magic)] == magic:
                self.failures = 0
                return r.content
            detail = f"HTTP {r.status_code} {r.headers.get('content-type', '')}"
            if r.status_code == 404:
                self.failures = 0
                break
            if r.status_code in (401, 403, 429) or r.status_code == 200:
                break
            time.sleep(60 * (attempt + 1))
        log.warning("%s: %s (%s)", key, detail, url)
        path = ROOT / "errors" / "fetch.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"key": key, "url": url, "detail": detail,
                                "at": time.strftime("%Y-%m-%dT%H:%M:%S")}, ensure_ascii=False) + "\n")
        if "404" not in detail:
            self.failures += 1
            if self.failures >= MAX_CONSECUTIVE_FAILURES:
                sys.exit(f"{MAX_CONSECUTIVE_FAILURES} requests in a row failed; stopping (last: {detail})")
        return None


def names_a_case(xml: bytes) -> bool:
    """False for the empty but well-formed answers Alþingi's XML service gives while it is
    down (24.12.2026, 04:01-04:22). They are never kept, so a later run asks again."""
    return next(ET.fromstring(xml.strip()).iter("mál"), None) is not None


def case_list(host: Host, lt: int, url: str) -> bytes | None:
    """The case list, waiting out an outage of up to an hour."""
    for wait in (600, 600, 1200, 1200, 0):
        data = host.get(url, f"mal {lt}", b"<?xml")
        if data is None or names_a_case(data):
            return data
        log.warning("%d: empty case list, trying again in %d min", lt, wait // 60)
        time.sleep(wait)
    return None


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(path)


def _reprints() -> dict[str, int]:
    path = CATALOG / "pdf.jsonl"
    if not path.exists():
        return {}
    rows = (json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip())
    return {r["key"]: r["reprint"] for r in rows}


def fetch_lthing(host: Host, lt: int, refresh: bool) -> None:
    lists = {}
    for name, url in (("skjol", f"{XML}/thingskjol/?lthing={lt}"), ("mal", f"{XML}/thingmalalisti/?lthing={lt}")):
        path = CATALOG / name / f"{lt}.xml"
        if refresh or not path.exists() or (name == "mal" and not names_a_case(path.read_bytes())):
            data = case_list(host, lt, url) if name == "mal" else host.get(url, f"{name} {lt}", b"<?xml")
            if data is None:
                log.warning("%d: no list, skipped", lt)
                return
            write_atomic(path, data)
        lists[name] = path.read_bytes()
    docs = wanted(parse_skjol(lists["skjol"]))
    cases = bill_cases(lists["mal"])

    covered: set[int] = set()
    new = 0
    for c in cases:
        path = ROOT / "mal" / f"{lt}-{c}.xml"
        if not path.exists() or (refresh and not is_final(path.read_bytes())):
            data = host.get(f"{XML}/thingmalalisti/thingmal/?lthing={lt}&malnr={c}", f"mal {lt}-{c}", b"<?xml")
            if data is not None:
                write_atomic(path, data)
                new += 1
        if path.exists():
            covered |= case_documents(path.read_bytes())
    log.info("%d: %d bills (%d fetched), %d documents wanted", lt, len(cases), new, len(docs))

    reprints = _reprints()
    pdfs = metas = missing = empty = 0
    for s in docs:
        if s.nr not in covered:
            path = ROOT / "skjal" / f"{s.external_id}.xml"
            if not path.exists() or not names_a_case(path.read_bytes()):
                data = host.get(f"{XML}/thingskjol/thingskjal/?lthing={lt}&skjalnr={s.nr}",
                                f"skjal {s.external_id}", b"<?xml")
                empty += data is not None and not names_a_case(data)
                if data is not None and names_a_case(data):
                    write_atomic(path, data)
                    metas += 1
        if not s.pdf:
            missing += 1
            continue
        path = ROOT / f"{s.external_id}.pdf"
        if path.exists() and reprints.get(s.external_id, s.reprint) == s.reprint:
            continue
        data = host.get(s.pdf, f"pdf {s.external_id}", b"%PDF")
        if data is None:
            continue
        write_atomic(path, data)
        with open(CATALOG / "pdf.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"key": s.external_id, "reprint": s.reprint,
                                "at": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n")
        pdfs += 1
        if pdfs % 100 == 0:
            log.info("%d: %d PDFs fetched", lt, pdfs)
    log.info("%d done: %d PDFs and %d metadata files fetched, %d documents have no PDF, "
             "%d empty answers", lt, pdfs, metas, missing, empty)


def fetch_adopted(host: Host) -> None:
    """The adopted texts the importer asked for."""
    path = CATALOG / "act_unknown.json"
    todo = [k for k in (json.loads(path.read_text()) if path.exists() else []) if not (ROOT / "log" / f"{k}.pdf").exists()]
    log.info("%d adopted texts to fetch", len(todo))
    for key in todo:
        lt, nr = key.split("-")
        data = host.get(f"https://www.althingi.is/altext/pdf/{lt}/s/{nr}.pdf", f"log {key}", b"%PDF")
        if data is not None:
            write_atomic(ROOT / "log" / f"{key}.pdf", data)


def fetch_current(host: Host) -> list[int]:
    """The newest parliament on disk, and those opened since."""
    data = host.get(LAGASAFN_ZIP, "lagasafn", b"PK")
    if data is not None:
        write_atomic(CATALOG / "lagasafn.zip", data)
    newest = max(int(p.stem) for p in (CATALOG / "skjol").glob("*.xml"))
    done = []
    while True:
        lt = newest + len(done)
        if done:
            data = host.get(f"{XML}/thingskjol/?lthing={lt}", f"skjol {lt}", b"<?xml")
            if data is None or not parse_skjol(data):
                return done
        fetch_lthing(host, lt, refresh=True)
        done.append(lt)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    p = argparse.ArgumentParser()
    p.add_argument("--lthing", type=int, nargs="+", help="Parliaments, in this order (default: all of phase one, newest first)")
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--adopted", action="store_true", help="Adopted texts of bills whose act is unknown")
    p.add_argument("--current", action="store_true", help="The sitting parliament (weekly update)")
    a = p.parse_args()
    h = Host()
    if a.adopted:
        fetch_adopted(h)
        sys.exit(0)
    if a.current:
        fetch_current(h)
        sys.exit(0)
    for n in a.lthing or range(LAST_LTHING, FIRST_LTHING - 1, -1):
        fetch_lthing(h, n, a.refresh)
