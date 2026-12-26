"""Fetch the acts of Stjórnartíðindi, section A, from 2001 on: the text (JSON) and the official PDF.

api.stjornartidindi.is and adverts.stjornartidindi.is have no robots.txt; we wait 1 s after every request and run one
process against each. The list of acts is that of scripts/fetch_a_deild.py, brought up to date first. Budgets and
notices about parliament and the absence of the president are passed over (stjornartidindi.left_out).

The address of the PDF is in the text's JSON, so fetch the text first.

Files: {RAW_DIR}/stjornartidindi_a/a-2015-112.json and .pdf. What is on disk is not fetched again.

    uv run --env-file .env python scripts/fetch_stjornartidindi.py text [--limit N]
    uv run --env-file .env python scripts/fetch_stjornartidindi.py pdf  [--limit N]
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Iterable, Iterator

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.config.sources import RAW_DIR
from engine.processors.stjornartidindi import left_out

log = logging.getLogger("fetch_stjornartidindi")

API = "https://api.stjornartidindi.is/api/v1"
PDFS = "https://adverts.stjornartidindi.is/"


def folder() -> Path:
    return Path(RAW_DIR) / "stjornartidindi_a"


def external_id(advert: dict) -> str | None:
    number = advert.get("publicationNumber") or {}
    return f"a-{number['year']}-{number['number']:03d}" if number.get("number") and number.get("year") else None


def missing(listed: Iterable[dict], folder: Path, suffix: str) -> Iterator[tuple[dict, Path]]:
    """The listed acts we want whose file is not on disk yet."""
    for advert in listed:
        name = external_id(advert)
        if name and not left_out(advert["title"]) and not (path := folder / f"{name}{suffix}").exists():
            yield advert, path


def pdf_url(path: Path) -> str | None:
    """Where the act's PDF is, by its JSON. The name is not to be guessed: it goes by the year of publication, and some are odd."""
    text = path.with_suffix(".json")
    if not text.exists():
        return None
    url = (json.loads(text.read_text(encoding="utf-8"))["advert"].get("document") or {}).get("pdfUrl") or ""
    return url if url.startswith(PDFS) else None


def listed() -> list[dict]:
    from scripts.fetch_a_deild import OUT

    return [a for path in sorted(OUT.glob("*.json")) for a in json.loads(path.read_text(encoding="utf-8"))]


def fetch(kind: str, limit: int | None) -> int:
    """Returns how many files could not be fetched."""
    from scripts.fetch_reglugerdir import Host, write_atomic

    host, failed = Host(1.0), 0
    todo = list(missing(listed(), folder(), f".{'json' if kind == 'text' else 'pdf'}"))[:limit]
    log.info("%s: %d to fetch", kind, len(todo))
    for i, (advert, path) in enumerate(todo, 1):
        url = f"{API}/adverts/{advert['id']}" if kind == "text" else pdf_url(path)
        if url is None:
            continue
        resp = host.get(url)
        good = resp is not None and resp.status_code == 200 and (kind == "text" or resp.content.startswith(b"%PDF"))
        if good:
            write_atomic(path, resp.content)
        else:
            failed += 1
            log.warning("%s: %s", url, resp.status_code if resp is not None else "no answer")
        if i % 250 == 0:
            log.info("%s: %d/%d", kind, i, len(todo))
    log.info("%s: %d fetched, %d failed", kind, len(todo) - failed, failed)
    return failed


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=("text", "pdf"))
    ap.add_argument("--limit", type=int)
    args = ap.parse_args()
    if args.kind == "text":
        from scripts import fetch_a_deild

        fetch_a_deild.main()
    fetch(args.kind, args.limit)


if __name__ == "__main__":
    main()
