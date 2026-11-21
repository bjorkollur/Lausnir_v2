"""Fetch the Icelandic regulation collection (reglugerðasafn) to disk: the RAW layer.

Nothing here touches the database; import_reglugerdir.py parses what this writes.
Every step is resumable: a file already on disk is never fetched again.

Sources and the delay between requests on each host:
  api.reglugerd.is          5 s   (condition of the operator's permission, 2026-11)
  www.reglugerd.is          5.5 s (robots.txt Crawl-delay: 5)
  api.stjornartidindi.is    1 s   (no robots.txt)
  adverts.stjornartidindi.is 1 s  (S3 bucket of the official B-deild PDFs)
Run at most one process per host. The steps for different hosts may run side by side.

Layout under {RAW_DIR}/reglugerdir/:
  catalog/newest.jsonl         every regulation (api.reglugerd.is /regulations/newest)
  catalog/current.json         regulations in force (/regulations/all/current/minimal)
  catalog/stjt.jsonl           every B-deild REGLUGERÐ advert since 2001 (Stjórnartíðindi)
  api/{0540-2020}.json         /regulation/{nr}/current: consolidated text or a redirectUrl
  stjt/{0540-2020}.json        /adverts/{uuid}: the text as published
  eplica/{0540-2020}.html      old reglugerd.is page (only where neither API has text)
  eplica/{0540-2020}.meta.json status / redirect target of that request
  {0540-2020}.pdf              official PDF from Stjórnartíðindi
  errors/{step}.jsonl          failed requests, retried on the next run

Usage:
    uv run python scripts/fetch_reglugerdir.py catalog      # ~490 requests, ~45 min
    uv run python scripts/fetch_reglugerdir.py api          # ~14.700 requests, ~21 h
    uv run python scripts/fetch_reglugerdir.py stjt         # ~11.200 requests, ~3,5 h
    uv run python scripts/fetch_reglugerdir.py eplica       # after api + stjt
    uv run python scripts/fetch_reglugerdir.py pdf          # after api + stjt
    uv run python scripts/fetch_reglugerdir.py status       # counts, no requests
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import httpx

from engine.config.sources import RAW_DIR

REG_API = "https://api.reglugerd.is/api/v1"
STJT_API = "https://api.stjornartidindi.is/api/v1"
EPLICA = "https://www.reglugerd.is/reglugerdir/allar/nr"

ROOT = Path(RAW_DIR) / "reglugerdir"
CATALOG = ROOT / "catalog"
HEADERS = {
    "User-Agent": "Lausnir/2.0 (+https://lausnir.is; reglugerdasafn)",
    "Accept": "application/json, text/html, application/pdf, */*",
}
MAX_CONSECUTIVE_FAILURES = 10
MAX_EMPTY_PAGES = 5

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("fetch_reglugerdir")
logging.getLogger("httpx").setLevel(logging.WARNING)


from engine.processors.reglugerd_parser import external_id as ext_id, sort_key  # noqa: E402


class Host:
    """One HTTP client per host, with a fixed pause after every request."""

    def __init__(self, delay: float):
        self.delay = delay
        self.client = httpx.Client(headers=HEADERS, timeout=60.0, follow_redirects=False)
        self.failures = 0

    def get(self, url: str) -> httpx.Response | None:
        """GET with retries on network errors, 429 and 5xx. None after three failed tries.
        api.reglugerd.is answers 500 {"error": ...} for a version that does not exist;
        that is a real answer, not a failure, and is returned as is."""
        for attempt in range(3):
            try:
                resp = self.client.get(url)
            except httpx.HTTPError as e:
                log.warning(f"{type(e).__name__} on {url} (attempt {attempt + 1})")
                time.sleep(self.delay + 30 * (attempt + 1))
                continue
            time.sleep(self.delay)
            if resp.status_code == 429 or (resp.status_code >= 500 and '"error"' not in resp.text[:200]):
                log.warning(f"HTTP {resp.status_code} on {url} (attempt {attempt + 1})")
                time.sleep(60 * (attempt + 1))
                continue
            self.failures = 0
            return resp
        self.failures += 1
        if self.failures >= MAX_CONSECUTIVE_FAILURES:
            sys.exit(f"{MAX_CONSECUTIVE_FAILURES} requests in a row failed; stopping (host down or blocking?)")
        return None


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(path)


def log_error(step: str, key: str, detail: str) -> None:
    path = ROOT / "errors" / f"{step}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"key": key, "detail": detail, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# ── catalog ────────────────────────────────────────────────────────────────────
def step_catalog() -> None:
    host = Host(5.0)
    resp = host.get(f"{REG_API}/regulations/all/current/minimal")
    if resp is None or resp.status_code != 200:
        sys.exit("Could not fetch the list of regulations in force")
    write_atomic(CATALOG / "current.json", resp.content)
    log.info(f"In force: {len(resp.json())}")

    out = CATALOG / "newest.jsonl"
    rows = read_jsonl(out)
    done_pages = {r["_page"] for r in rows}
    seen = {r["name"] for r in rows}
    first = host.get(f"{REG_API}/regulations/newest?page=1")
    total_items, total_pages = first.json()["totalItems"], first.json()["totalPages"]
    log.info(f"newest: {total_items} regulations on {total_pages} pages; {len(done_pages)} pages done")
    if not (CATALOG / "newest.complete").exists():
        for page in range(1, total_pages + 1):
            if page in done_pages:
                continue
            resp = first if page == 1 else host.get(f"{REG_API}/regulations/newest?page={page}")
            if resp is None or resp.status_code != 200:
                log_error("catalog", f"page {page}", str(resp and resp.status_code))
                continue
            data = resp.json()["data"]
            # A search-backed listing may stop paging at 10.000 hits and repeat its last
            # page; a page of nothing new means the rest must come from the year search.
            if data and all(item["name"] in seen for item in data):
                log.info(f"newest: page {page} repeats known regulations; listing window ends here")
                break
            with open(out, "a", encoding="utf-8") as f:
                for item in data:
                    f.write(json.dumps({**item, "_page": page}, ensure_ascii=False) + "\n")
                    seen.add(item["name"])
            if page % 25 == 0:
                log.info(f"newest: page {page}/{total_pages}")
        (CATALOG / "newest.complete").write_text(time.strftime("%Y-%m-%d"))

    # Fill the gap from the year search (name, title, publishedDate only).
    out_years = CATALOG / "search_years.jsonl"
    if len(seen) < total_items and not (CATALOG / "search_years.complete").exists():
        done_years = {r["_year"] for r in read_jsonl(out_years)}
        years = host.get(f"{REG_API}/years").json()
        for year in years:
            if year in done_years:
                continue
            page, items = 1, []
            while True:
                resp = host.get(f"{REG_API}/search?year={year}&iA=true&iR=true&page={page}")
                if resp is None or resp.status_code != 200:
                    sys.exit(f"catalog: year search failed for {year} page {page}; rerun to resume")
                body = resp.json()
                items += body["data"]
                if page >= body["totalPages"]:
                    break
                page += 1
            with open(out_years, "a", encoding="utf-8") as f:
                for item in items:
                    f.write(json.dumps({**item, "_year": year}, ensure_ascii=False) + "\n")
            log.info(f"catalog: year {year}: {body['totalItems']}")
        (CATALOG / "search_years.complete").write_text(time.strftime("%Y-%m-%d"))
    names = seen | {r["name"] for r in read_jsonl(out_years)}
    log.info(f"Catalog: {len(names)} distinct regulations (API reports {total_items})")


def catalog_order() -> list[str]:
    """Every regulation, in-force base regulations first, then in-force amending ones,
    then repealed; newest first within each group."""
    current = {r["name"] for r in json.loads((CATALOG / "current.json").read_text())}
    rows = {r["name"]: r for r in read_jsonl(CATALOG / "search_years.jsonl")}
    rows.update({r["name"]: r for r in read_jsonl(CATALOG / "newest.jsonl")})
    for name in current - rows.keys():
        rows[name] = {"name": name, "type": "base"}

    def key(name: str) -> tuple:
        r = rows[name]
        group = (0 if r.get("type") == "base" else 1) if name in current else 2
        year, nr, _ = sort_key(name)
        return group, -year, -nr

    return sorted(rows, key=key)


# ── api.reglugerd.is ───────────────────────────────────────────────────────────
def step_api(limit: int | None) -> None:
    host = Host(5.0)
    names = [n for n in catalog_order() if not (ROOT / "api" / f"{ext_id(n)}.json").exists()]
    if limit:
        names = names[:limit]
    log.info(f"api: {len(names)} to fetch (~{len(names) * 5.3 / 3600:.1f} h)")
    for i, name in enumerate(names, 1):
        e = ext_id(name)
        resp = host.get(f"{REG_API}/regulation/{e}/current")
        if resp is None or resp.status_code not in (200, 500):
            log_error("api", name, str(resp and resp.status_code))
        else:
            write_atomic(ROOT / "api" / f"{e}.json", resp.content)
        if i % 100 == 0:
            log.info(f"api: {i}/{len(names)}")


# ── api.stjornartidindi.is ────────────────────────────────────────────────────
def step_stjt(limit: int | None) -> None:
    host = Host(1.0)
    out = CATALOG / "stjt.jsonl"
    if not (CATALOG / "stjt.complete").exists():
        # The listing serves at most 10.000 hits (page 100 at pageSize 100) and then
        # repeats its last page with hasNextPage still true, so list one year at a time
        # (well under 2.000 regulations a year) and stop at the computed page count.
        done_years = {r["_year"] for r in read_jsonl(out)}
        for year in range(2001, int(time.strftime("%Y")) + 1):
            if year in done_years:
                continue
            page, items = 1, []
            while True:
                resp = host.get(
                    f"{STJT_API}/adverts-lean?department=b-deild&type=b-deild-reglugerd"
                    f"&year={year}&pageSize=100&page={page}&sortBy=publicationDate&direction=asc"
                )
                if resp is None or resp.status_code != 200:
                    sys.exit(f"stjt: listing failed for {year} page {page}; rerun to resume")
                body = resp.json()
                items += body["adverts"]
                if page >= body["paging"]["totalPages"]:
                    break
                page += 1
            total = body["paging"]["totalItems"]
            if total > 10_000 or len({a["id"] for a in items}) != total:
                sys.exit(f"stjt: {year} listed {len({a['id'] for a in items})} of {total}; stopping")
            with open(out, "a", encoding="utf-8") as f:
                for item in items:
                    f.write(json.dumps({**item, "_year": year}, ensure_ascii=False) + "\n")
            log.info(f"stjt listing: {year}: {total}")
        (CATALOG / "stjt.complete").write_text(time.strftime("%Y-%m-%d"))

    adverts = read_jsonl(out)
    todo = []
    for a in adverts:
        pn = a.get("publicationNumber") or {}
        full = pn.get("full") if isinstance(pn, dict) else pn
        if not full or "/" not in str(full):
            log_error("stjt", a["id"], f"no publication number: {a.get('title', '')[:80]}")
            continue
        path = ROOT / "stjt" / f"{ext_id(str(full))}.json"
        if not path.exists():
            todo.append((a["id"], path))
    if limit:
        todo = todo[:limit]
    log.info(f"stjt: {len(adverts)} adverts listed, {len(todo)} to fetch (~{len(todo) * 1.2 / 3600:.1f} h)")
    for i, (uuid, path) in enumerate(todo, 1):
        resp = host.get(f"{STJT_API}/adverts/{uuid}")
        if resp is None or resp.status_code != 200:
            log_error("stjt", uuid, str(resp and resp.status_code))
        else:
            write_atomic(path, resp.content)
        if i % 250 == 0:
            log.info(f"stjt: {i}/{len(todo)}")


# ── www.reglugerd.is (old Eplica site) ─────────────────────────────────────────
_DOC_RE = re.compile(r'href="(/media/[^"]+\.(?:doc|docx|pdf))"', re.IGNORECASE)


def _has_text(path: Path, key: str) -> bool:
    if not path.exists():
        return False
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return False
    if key == "api":
        return "redirectUrl" not in body and bool(body.get("text"))
    # Older Stjórnartíðindi adverts carry only the "B deild - Útgáfud.: …" line in
    # their HTML; the text itself is in the PDF.
    html = ((body.get("advert") or {}).get("document") or {}).get("html") or ""
    return len(re.sub(r"<[^>]+>|\s+", "", html)) >= 200


_EXTERNALID_RE = re.compile(rb'class="externalid[^"]*"[^>]*>\s*([^<]+?)\s*<')
EPLICA_KNOWN_GOOD = "0122-2004"


def _is_page_of(html: bytes, e: str) -> bool:
    """True if an old-site page is the page of regulation `e` (its number is printed)."""
    m = _EXTERNALID_RE.search(html)
    if not m:
        return False
    try:
        return ext_id(m.group(1).decode("utf-8", errors="replace")) == e
    except ValueError:
        return False


def step_eplica(limit: int | None) -> None:
    """Old-site pages for regulations neither API has text for. Run after api and stjt."""
    host = Host(5.5)
    todo = []
    for name in catalog_order():
        e = ext_id(name)
        api_path = ROOT / "api" / f"{e}.json"
        if not api_path.exists():
            continue                                  # api step has not reached it yet
        if _has_text(api_path, "api") or _has_text(ROOT / "stjt" / f"{e}.json", "stjt"):
            continue
        if (ROOT / "eplica" / f"{e}.meta.json").exists():
            continue
        todo.append(e)
    if limit:
        todo = todo[:limit]
    log.info(f"eplica: {len(todo)} to fetch (~{len(todo) * 5.8 / 3600:.1f} h)")
    empty_run = 0
    for i, e in enumerate(todo, 1):
        resp = host.get(f"{EPLICA}/{e}")
        if resp is None:
            log_error("eplica", e, "no response")
            continue
        # When its backend is struggling the site answers 200 with the bare page frame
        # or with its "Nýlegar reglugerðir" list. A page is only stored when it names
        # the regulation asked for; otherwise it is logged and a later run tries again.
        # A few pages are empty even when the site is well, so a run of empty pages
        # stops the fetch only if a page known to have text comes back empty too.
        if resp.status_code == 200 and not _is_page_of(resp.content, e):
            log_error("eplica", e, "empty or wrong page")
            empty_run += 1
            if empty_run >= MAX_EMPTY_PAGES:
                check = host.get(f"{EPLICA}/{EPLICA_KNOWN_GOOD}")
                if check is None or not _is_page_of(check.content, EPLICA_KNOWN_GOOD):
                    sys.exit(f"{MAX_EMPTY_PAGES} empty pages in a row and {EPLICA_KNOWN_GOOD} "
                             "is empty too; stopping (site backend down?)")
                empty_run = 0
            continue
        empty_run = 0
        meta = {"status": resp.status_code, "location": resp.headers.get("location")}
        if resp.status_code == 200:
            html = resp.content
            write_atomic(ROOT / "eplica" / f"{e}.html", html)
            attachments = []
            for href in sorted(set(_DOC_RE.findall(html.decode("utf-8", errors="replace")))):
                att = host.get(f"https://www.reglugerd.is{href}")
                if att is not None and att.status_code == 200:
                    dest = ROOT / "eplica" / "media" / href.rsplit("/", 1)[-1]
                    write_atomic(dest, att.content)
                    attachments.append({"href": href, "file": dest.name})
            meta["attachments"] = attachments
        write_atomic(ROOT / "eplica" / f"{e}.meta.json", json.dumps(meta).encode())
        if i % 100 == 0:
            log.info(f"eplica: {i}/{len(todo)}")


# ── Official PDFs (adverts.stjornartidindi.is) ────────────────────────────────
_PDF_RE = re.compile(r'https://adverts\.stjornartidindi\.is/[^"\s]+\.pdf')


def pdf_url(e: str) -> str | None:
    for path in (ROOT / "api" / f"{e}.json", ROOT / "stjt" / f"{e}.json"):
        if path.exists():
            try:
                body = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                continue
            url = body.get("originalDoc") or ((body.get("advert") or {}).get("document") or {}).get("pdfUrl")
            if url and url.startswith("https://adverts.stjornartidindi.is/"):
                return url
    html = ROOT / "eplica" / f"{e}.html"
    if html.exists():
        m = _PDF_RE.search(html.read_text(encoding="utf-8", errors="replace"))
        if m:
            return m.group(0)
    return None


def step_pdf(limit: int | None) -> None:
    host = Host(1.0)
    todo = []
    for name in catalog_order():
        e = ext_id(name)
        if (ROOT / f"{e}.pdf").exists():
            continue
        url = pdf_url(e)
        if url:
            todo.append((e, url))
    if limit:
        todo = todo[:limit]
    log.info(f"pdf: {len(todo)} to fetch (~{len(todo) * 1.4 / 3600:.1f} h)")
    for i, (e, url) in enumerate(todo, 1):
        resp = host.get(url)
        if resp is None or resp.status_code != 200 or not resp.content.startswith(b"%PDF"):
            log_error("pdf", e, f"{url} {resp and resp.status_code}")
        else:
            write_atomic(ROOT / f"{e}.pdf", resp.content)
        if i % 250 == 0:
            log.info(f"pdf: {i}/{len(todo)}")


def step_status() -> None:
    n_catalog = len({r["name"] for r in read_jsonl(CATALOG / "newest.jsonl")}
                    | {r["name"] for r in read_jsonl(CATALOG / "search_years.jsonl")})
    n_current = len(json.loads((CATALOG / "current.json").read_text())) if (CATALOG / "current.json").exists() else 0
    api = list((ROOT / "api").glob("*.json")) if (ROOT / "api").exists() else []
    api_text = sum(1 for p in api if _has_text(p, "api"))
    print(f"catalog      {n_catalog} regulations ({n_current} in force)")
    print(f"api          {len(api)} fetched, {api_text} with text, {len(api) - api_text} redirect/none")
    print(f"stjt listed  {len(read_jsonl(CATALOG / 'stjt.jsonl'))}")
    print(f"stjt         {len(list((ROOT / 'stjt').glob('*.json'))) if (ROOT / 'stjt').exists() else 0} fetched")
    print(f"eplica       {len(list((ROOT / 'eplica').glob('*.meta.json'))) if (ROOT / 'eplica').exists() else 0} fetched")
    print(f"pdf          {len(list(ROOT.glob('*.pdf')))}")
    for p in sorted((ROOT / "errors").glob("*.jsonl")) if (ROOT / "errors").exists() else []:
        print(f"errors       {p.stem}: {len(read_jsonl(p))}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["catalog", "api", "stjt", "eplica", "pdf", "status"])
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()
    CATALOG.mkdir(parents=True, exist_ok=True)
    if args.step == "catalog":
        step_catalog()
    elif args.step == "api":
        step_api(args.limit)
    elif args.step == "stjt":
        step_stjt(args.limit)
    elif args.step == "eplica":
        step_eplica(args.limit)
    elif args.step == "pdf":
        step_pdf(args.limit)
    else:
        step_status()
