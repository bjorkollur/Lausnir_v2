"""List every act Stjórnartíðindi has published in its A section since 2001 (number, title,
dates; no text). import_althingi.py uses it to tell which bill became which act.

One list per year under {RAW_DIR}/logskyringargogn/catalog/a_deild/{year}.json, 1 s between
requests. A finished year is fetched once; the current year (and last year's list, until it
was fetched after that year ended) again on every run.

Usage: uv run python scripts/fetch_a_deild.py
"""
from __future__ import annotations

import json
import logging
import sys
import time
from datetime import date
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts.fetch_althingi import CATALOG, HEADERS, write_atomic  # noqa: E402

API = "https://api.stjornartidindi.is/api/v1/adverts-lean"
OUT = CATALOG / "a_deild"
log = logging.getLogger("fetch_a_deild")


def list_year(client: httpx.Client, year: int) -> list[dict]:
    page, items = 1, []
    while True:
        r = client.get(API, params={"department": "a-deild", "year": year, "page": page, "pageSize": 100,
                                    "sortBy": "publicationDate", "direction": "asc"})
        time.sleep(1.0)
        r.raise_for_status()
        body = r.json()
        items += body["adverts"]
        if page >= body["paging"]["totalPages"]:
            break
        page += 1
    if len({a["id"] for a in items}) != body["paging"]["totalItems"]:
        sys.exit(f"{year}: listed {len(items)} of {body['paging']['totalItems']}")
    return items


def main() -> None:
    this_year = date.today().year
    with httpx.Client(headers=HEADERS, timeout=60) as client:
        for year in range(2001, this_year + 1):
            path = OUT / f"{year}.json"
            if path.exists() and date.fromtimestamp(path.stat().st_mtime).year > year:
                continue
            items = list_year(client, year)
            write_atomic(path, json.dumps(items, ensure_ascii=False, indent=1).encode())
            log.info("%d: %d", year, len(items))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    main()
