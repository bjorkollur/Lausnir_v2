"""Locate the original PDF of a document on disk.

The importers did not agree on a filename, so a lookup by any single key misses
most of the corpus:

- court rulings (héraðsdómstólar, Landsréttur, Endurupptökudómur) are stored
  under ``verdict_filename``;
- books are stored under ``external_id`` (the ISBN);
- most theses are stored under the ``thesis_stem()`` name computed at import,
  which predates their current ``verdict_filename``.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import engine.config.sources as sources_config
from engine.config.sources import SourceConfig


def _exists(p: Path) -> bool:
    """Path.exists() that tolerates unusable names.

    Some verdict_filenames are long enough that the filesystem rejects the path
    outright (ENAMETOOLONG), which raises rather than returning False.
    """
    try:
        return p.exists()
    except OSError:
        return False


def find_stored_pdf(
    cfg: SourceConfig,
    *,
    verdict_filename: str | None,
    external_id: str | None,
    case_number: str | None = None,
    raw: dict[str, Any] | None = None,
) -> Path | None:
    """Return the path of the document's stored PDF, or None if there is none."""
    for key in (verdict_filename, external_id):
        if key:
            p = cfg.pdf_path(key)
            if _exists(p):
                return p
    if cfg.short_name == "logfraediritgerdir":
        # Imported lazily: only theses need it, and it pulls in the extractor.
        from engine.processors.thesis_names import thesis_stem
        raw = raw or {}
        p = cfg.pdf_path(thesis_stem(case_number or "", raw.get("author"), raw.get("degree")))
        if _exists(p):
            return p
    return None


def _scan_parts(raw: dict[str, Any] | None) -> list[tuple[Path, int, int | None]]:
    """(volume, first page, last page) of a ruling from a printed volume; [] when any part is not on disk.

    ``raw["scan"]`` names files below Lausnir_Data/Urlausnir/ (scripts/import_domasafn.py)."""
    root = (Path(sources_config.RAW_DIR).parent / "Urlausnir").resolve()
    parts = []
    for s in (raw or {}).get("scan") or []:
        path = (root / s["file"]).resolve()
        if not path.is_relative_to(root) or not _exists(path):
            return []
        parts.append((path, s["first"], s["last"]))
    return parts


def has_scan(raw: dict[str, Any] | None) -> bool:
    return bool(_scan_parts(raw))


def cut_scan(raw: dict[str, Any] | None) -> bytes | None:
    """The ruling's own pages out of the scanned volume (up to 300 MB), as a small PDF. None when there is no scan."""
    parts = _scan_parts(raw)
    if not parts:
        return None
    import fitz

    with fitz.open() as out:
        for path, first, last in parts:
            with fitz.open(path) as volume:
                out.insert_pdf(volume, from_page=first, to_page=-1 if last is None else last, links=False, annots=False)
        return out.tobytes(garbage=3)
