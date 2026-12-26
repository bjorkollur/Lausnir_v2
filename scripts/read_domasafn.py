"""Every line of the printed volumes with its position: one JSON file per volume in Lausnir_Data/cache/domasafn/.

The scans of Hæstaréttardómar and Félagsdómur (Lausnir_Data/Urlausnir/Domstolar, read only) carry a text layer;
a volume without one is read with Tesseract. scripts/import_domasafn.py builds the rulings from these files.
Volumes that are already read are skipped.

    uv run --env-file .env python scripts/read_domasafn.py [--workers 5]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import unicodedata
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import fitz

sys.path.insert(0, str(Path(__file__).parent.parent))

import engine.config.sources as sources_config
from engine.processors.domasafn import to_lines

FOLDERS = ("Haestirettur_1920-2002", "Félagsdómur")
OCR_DPI = 300


def data_dir() -> Path:
    return Path(sources_config.RAW_DIR).parent


def cache_dir() -> Path:
    return data_dir() / "cache" / "domasafn"


def ocr_words(path: Path, index: int) -> list[tuple]:
    """The words of a scanned page as Tesseract reads them, in the form of fitz's get_text("words")."""
    scale = OCR_DPI / 72
    with fitz.open(path) as pdf:
        png = pdf[index].get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY).tobytes("png")
    tsv = subprocess.run(["tesseract", "-", "-", "-l", "isl", "--psm", "4", "--dpi", str(OCR_DPI), "tsv"], input=png, capture_output=True, check=True,
                         env={**os.environ, "OMP_THREAD_LIMIT": "1"}).stdout.decode()
    words = []
    for row in tsv.splitlines()[1:]:
        c = row.split("\t")
        if len(c) > 11 and c[0] == "5" and c[11].strip() and float(c[10]) >= 0:
            x, y, w, h = map(int, c[6:10])
            words.append((x / scale, y / scale, (x + w) / scale, (y + h) / scale, c[11]))
    return words


def ocr_page(job: tuple[Path, int]) -> list:
    return to_lines(ocr_words(*job))


def text_layer(path: Path) -> list[list]:
    return [to_lines(page.get_text("words")) for page in fitz.open(path)]


def _save(path: Path, pages: list[list], *, ocr: bool) -> None:
    name = unicodedata.normalize("NFC", path.stem)
    out = cache_dir() / f"{name}.json"
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps({"file": name, "ocr": ocr, "pages": pages}, ensure_ascii=False), encoding="utf-8")
    tmp.rename(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workers", type=int, default=5)
    args = ap.parse_args()
    fitz.TOOLS.mupdf_display_errors(False)
    cache_dir().mkdir(parents=True, exist_ok=True)
    todo = [p for f in FOLDERS for p in sorted((data_dir() / "Urlausnir" / "Domstolar" / f).glob("*.pdf"))
            if "Registur" not in p.name and not (cache_dir() / f"{unicodedata.normalize('NFC', p.stem)}.json").exists()]
    print(f"{len(todo)} volumes to read")
    with ProcessPoolExecutor(args.workers) as pool:
        for path, pages in zip(todo, pool.map(text_layer, todo)):
            if sum(map(len, pages)) >= len(pages):
                _save(path, pages, ocr=False)
                print(path.name, len(pages), "pages", flush=True)
                continue
            _save(path, list(pool.map(ocr_page, [(path, i) for i in range(len(pages))], chunksize=4)), ocr=True)
            print(path.name, len(pages), "pages, read with Tesseract", flush=True)


if __name__ == "__main__":
    main()
