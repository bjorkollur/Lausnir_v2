"""Read every page of the older law books with Tesseract: one JSON file per book in Lausnir_Data/cache/eldri_rit/.

The scans (Lausnir_Data/Urlausnir/Eldri Lögfræðirit, read only) carry a text layer that is good in some books and
useless in others. Each page is stored in both readings; scripts/import_eldri_rit.py takes the better one.
Books that are already read are skipped.

    uv run --env-file .env python scripts/read_eldri_rit.py [--only "Einar Arnórsson"] [--workers 8]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import unicodedata
from concurrent.futures import Executor, Future, ProcessPoolExecutor
from functools import partial
from pathlib import Path

import fitz

sys.path.insert(0, str(Path(__file__).parent.parent))

import engine.config.sources as sources_config
from engine.processors.eldri_rit import (
    POOR, best_model, confidence, gothic_model, is_cover, language, layer_lines, models_to_try, ocr_lines,
)

DPI = 300
SAMPLE = 3                             # pages that decide a book's model
RETRY = 75                             # a page below this confidence is tried with the other models
RETRY_MODELS = ("isl", "isl+dan", "deu", "frk")


def data_dir() -> Path:
    return Path(sources_config.RAW_DIR).parent


def books_dir() -> Path:
    return data_dir() / "Urlausnir" / "Eldri Lögfræðirit"


def cache_dir() -> Path:
    return data_dir() / "cache" / "eldri_rit"


def cache_file(out: Path, pdf: Path) -> Path:
    """Some titles are longer than a file name may be, so the file is named by a hash of the PDF's name."""
    return out / f"{hashlib.md5(unicodedata.normalize('NFC', pdf.name).encode()).hexdigest()}.json"


def tesseract(png: bytes, model: str) -> list[dict]:
    run = subprocess.run(["tesseract", "-", "-", "-l", model, "--psm", "3", "tsv"], input=png, capture_output=True,
                         check=True, timeout=180, env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    return ocr_lines(run.stdout.decode("utf-8", "replace"), scale=DPI / 72)


def _png(pdf: Path, index: int) -> bytes:
    with fitz.open(pdf) as doc:
        return doc[index].get_pixmap(dpi=DPI, colorspace=fitz.csGRAY).tobytes("png")


def _text(lines: list[dict]) -> str:
    return " ".join(ln["text"] for ln in lines)


def read_page(pdf: Path, index: int, model: str) -> tuple[list[dict], str]:
    png = _png(pdf, index)
    best, used = tesseract(png, model), model
    if len(_text(best)) > 100 and confidence(best) < RETRY:
        for other in RETRY_MODELS:
            lines = tesseract(png, other) if other != model else best
            if other == "frk" and confidence(lines) > confidence(best) and gothic_model(_text(lines)) != "frk":
                other = gothic_model(_text(lines))
                lines = tesseract(png, other)
            if confidence(lines) > confidence(best):
                best, used = lines, other
    return best, used


def pick_model(pdf: Path) -> tuple[str, list[int]]:
    """(the book's model, the pages to read)."""
    with fitz.open(pdf) as doc:
        texts = [page.get_text() for page in doc]
    pages = [i for i, t in enumerate(texts) if not is_cover(t)]
    full = [i for i in pages if len(texts[i]) > 300] or pages
    sample = [full[len(full) * k // (SAMPLE + 1)] for k in range(1, SAMPLE + 1)]
    pngs = [_png(pdf, i) for i in dict.fromkeys(sample)]
    read = {"isl": [tesseract(p, "isl") for p in pngs]}
    isl = sum(map(confidence, read["isl"])) / len(pngs)
    for m in models_to_try(language("\n".join(texts[i] for i in pages)), isl=isl):
        read[m] = [tesseract(p, m) for p in pngs]
    model = best_model({m: [confidence(x) for x in xs] for m, xs in read.items()})
    if model == "frk":
        model = gothic_model(" ".join(map(_text, read["frk"])))
    return model, pages


def _layer(pdf: Path) -> list[list[dict]]:
    with fitz.open(pdf) as doc:
        return [layer_lines(page.get_text("words")) for page in doc]


def _save(out: Path, pdf: Path, data: dict) -> None:
    path = cache_file(out, pdf)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.rename(path)


class _Inline(Executor):
    def submit(self, fn, /, *args, **kwargs):
        done: Future = Future()
        done.set_result(fn(*args, **kwargs))
        return done


def read_books(pdfs: list[Path], out: Path, *, workers: int) -> None:
    out.mkdir(parents=True, exist_ok=True)
    todo = [p for p in pdfs if not cache_file(out, p).exists()]
    print(f"{len(todo)} books to read", flush=True)
    # Processes, not threads: MuPDF is not thread-safe. One book at a time keeps the order given.
    with ProcessPoolExecutor(workers) if workers > 1 else _Inline() as pool:
        picked = [pool.submit(pick_model, p) for p in todo[:4]]
        for n, pdf in enumerate(todo):
            if n + 4 < len(todo):
                picked.append(pool.submit(pick_model, todo[n + 4]))
            layer = pool.submit(_layer, pdf)
            model, pages = picked[n].result()
            read = list(pool.map(partial(read_page, pdf, model=model), pages))
            lines = layer.result()
            _save(out, pdf, {"file": unicodedata.normalize("NFC", pdf.name), "model": model, "pages": [
                {"index": i, "model": used, "ocr": ocr, "layer": lines[i]} for i, (ocr, used) in zip(pages, read)]})
            poor = sum(confidence(ocr) < POOR for ocr, _ in read)
            print(f"{n + 1}/{len(todo)} {model:20} {len(pages):4d} pages, {poor:3d} poor  {pdf.name[:90]}", flush=True)
    print("ALL DONE", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="+", default=[""], help="books whose file name begins with one of these, read in this order")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    fitz.TOOLS.mupdf_display_errors(False)
    pdfs = sorted(books_dir().glob("*.pdf"))
    chosen = [p for start in args.only for p in pdfs if unicodedata.normalize("NFC", p.name).startswith(unicodedata.normalize("NFC", start))]
    read_books(list(dict.fromkeys(chosen)), cache_dir(), workers=args.workers)


if __name__ == "__main__":
    main()
