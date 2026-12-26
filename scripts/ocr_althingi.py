"""Read the scanned pages of Alþingi's documents with Tesseract (raw layer only).

    uv run --env-file .env python scripts/ocr_althingi.py [--lthing 136 135]

Writes {DATA_DIR}/raw/logskyringargogn/ocr/{lthing}-{nr}.json: page number → text.
import_althingi.py adds the text to the end of the document. Documents already read are
skipped, and so are the budget bills of 2000, 2001 and 2002, 1,460 pages of tables.
"""
import argparse
import json
import logging
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import fitz

from engine.processors.althingi_ocr import page_text, read_page, scanned_pages
from scripts.fetch_althingi import ROOT, write_atomic

OCR = ROOT / "ocr"
SKIP = {"125-0001", "126-0001", "127-0001",   # the budget bills of 2000-2002: 1,460 pages of tables
        "126-0156"}                           # one scan throughout: import_althingi.py reads it whole
WORKERS = 6

log = logging.getLogger("ocr_althingi")


def _find(path: str) -> tuple[str, list[int]]:
    with fitz.open(path) as doc:
        return path, scanned_pages(doc)


def _read(job: tuple[str, int]) -> tuple[str, int, str]:
    path, nr = job
    with fitz.open(path) as doc:
        return path, nr, page_text(read_page(doc[nr - 1]))


def _is_read(pdf: Path, out: Path) -> bool:
    """Also False when the PDF was reprinted after it was read."""
    done = out / f"{pdf.stem}.json"
    return done.exists() and done.stat().st_mtime >= pdf.stat().st_mtime


def main(lthings: list[int] | None, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    paths = [str(p) for p in sorted(ROOT.glob("*.pdf")) if p.stem not in SKIP
             and (not lthings or int(p.stem.split("-")[0]) in lthings) and not _is_read(p, out)]
    texts: dict[str, dict[int, str]] = defaultdict(dict)
    with ProcessPoolExecutor(WORKERS) as pool:
        jobs = [(path, n) for path, pages in pool.map(_find, paths, chunksize=16) for n in pages]
        log.info("%d documents looked at, %d scanned pages in %d", len(paths), len(jobs), len({p for p, _ in jobs}))
        for path, nr, text in pool.map(_read, jobs, chunksize=2):
            texts[path][nr] = text
    for path, pages in texts.items():
        read = {str(n): t for n, t in pages.items() if t}
        write_atomic(out / f"{Path(path).stem}.json", json.dumps(read, ensure_ascii=False).encode())
    log.info("ALL DONE: %d pages with text, %d without", sum(bool(t) for p in texts.values() for t in p.values()),
             sum(not t for p in texts.values() for t in p.values()))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    ap = argparse.ArgumentParser()
    ap.add_argument("--lthing", type=int, nargs="+")
    ap.add_argument("--out", type=Path, default=OCR, help="another folder, for trials")
    a = ap.parse_args()
    main(a.lthing, a.out)
