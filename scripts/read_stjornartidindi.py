"""Read the scanned volumes of Stjórnartíðindi again with Tesseract.

The volumes carry a text layer, but Tesseract's Icelandic model reads the older ones much better: in 1930–1933 it finds
a fifth more articles. The words of every page and their positions go to cache/stjornartidindi/words/{volume}.json,
which scripts/import_stjornartidindi.py and scripts/read_bdeild.py take in place of the text layer. A volume already read is skipped.

    uv run --env-file .env python scripts/read_stjornartidindi.py --years 1930-1944 [--section B] [--where-better] [--workers 8]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent))

import fitz

from engine.processors import stjornartidindi as st
from read_domasafn import data_dir, ocr_words


def words_file(volume: Path) -> Path:
    return data_dir() / "cache" / "stjornartidindi" / "words" / f"{unicodedata.normalize('NFC', volume.stem)}.json"


def page_words(volume: Path) -> list[list[tuple]]:
    """The words of every page: as Tesseract read them where that has been done, otherwise the scan's text layer."""
    cached = words_file(volume)
    if cached.exists():
        return [[tuple(w) for w in page] for page in json.loads(cached.read_text(encoding="utf-8"))]
    return layer_words(volume)


def layer_words(volume: Path, pages: range | None = None) -> list[list[tuple]]:
    """The words of the scan's own text layer."""
    with fitz.open(volume) as pdf:
        return [[tuple(w[:5]) for w in pdf[i].get_text("words")] for i in (range(len(pdf)) if pages is None else pages)]


def merged(volume: Path, read: list[list[tuple]]) -> list[list[tuple]]:
    """Tesseract drops some headings of articles that stand alone in the line. The text layer often has them."""
    with fitz.open(volume) as pdf:
        return [st.with_headings(words, [tuple(w[:5]) for w in page.get_text("words")]) for words, page in zip(read, pdf, strict=True)]


def save(volume: Path, pages: list[list[tuple]]) -> None:
    out = words_file(volume)
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_suffix(".part")
    part.write_text(json.dumps([[[*(round(x, 2) for x in w[:4]), w[4]] for w in page] for page in pages], ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    part.replace(out)


def known_words(words: list[tuple]) -> int:
    """How many words of a page the dictionary has."""
    return sum(len(w[4]) > 3 and st._is_word(re.sub(r"\W", "", w[4])) for w in words)


def keep_better(volume: Path) -> int:
    """Take the text layer back on every page it reads as well as Tesseract, which drops some headings of documents.
    Returns the number of pages that stay with Tesseract."""
    read, layer = page_words(volume), layer_words(volume)
    better = [known_words(r) > 1.03 * known_words(w) + 1 for r, w in zip(read, layer, strict=True)]
    save(volume, [r if b else w for r, w, b in zip(read, layer, better)])
    return sum(better)


def _read(job: tuple[Path, int]) -> list[tuple]:
    return ocr_words(*job)


def main() -> None:
    from import_stjornartidindi import volumes, years_of

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--years", required=True, help="1987 or 1930-1944")
    ap.add_argument("--section", choices=["A", "B"], default="A")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--where-better", action="store_true", help="keep the text layer on pages it reads as well (1984–1988 of section B); also puts volumes right that were read before")
    args = ap.parse_args()
    wanted = years_of(args.years)
    with ProcessPoolExecutor(args.workers) as pool:
        for volume in (path for year, paths in sorted(volumes(f"Stjórnartíðindi/{args.section}-deild").items()) if year in wanted for path in paths):
            if not words_file(volume).exists():
                with fitz.open(volume) as pdf:
                    n = len(pdf)
                save(volume, merged(volume, list(pool.map(_read, [(volume, i) for i in range(n)], chunksize=4))))
                print(volume.name, n, "pages", flush=True)
            if args.where_better:
                print(volume.name, keep_better(volume), "pages from Tesseract", flush=True)


if __name__ == "__main__":
    main()
