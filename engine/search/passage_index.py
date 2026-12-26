"""Build and persist passages for one document (spec 2026-09-27-passages-design.md).

Pure parts (rows, hash, anchor) are testable without a DB. rebuild_passages()
deletes + inserts a document's passages and sets documents.passage_hash in the
caller's transaction.
"""
from __future__ import annotations

import hashlib
import re
import uuid
from typing import Any

from sqlalchemy import text

from engine.processors.lemmatizer import lemmatize_text
from engine.processors.segmenter import segment
from engine.timarit.lang import detect_lang

LAYERS = ("summary", "body", "lower_body")

PASSAGE_HASH_SQL = (
    "md5(coalesce(d.summary,'') || E'\\x1f' || coalesce(d.body_text,'') "
    "|| E'\\x1f' || coalesce(d.lower_body_text,''))"
)
STALE_WHERE = "d.passage_hash IS DISTINCT FROM " + PASSAGE_HASH_SQL


def passage_hash(summary: str | None, body: str | None, lower: str | None) -> str:
    blob = f"{summary or ''}\x1f{body or ''}\x1f{lower or ''}"
    return hashlib.md5(blob.encode("utf-8")).hexdigest()


def pages_for_span(page_offsets: list[dict] | None, char_start: int, char_end: int
                   ) -> tuple[int | None, int | None]:
    """Printed page range covering [char_start, char_end). Pages whose printed
    number is unknown are skipped; if none of the covered pages has one → (None, None)."""
    if not page_offsets:
        return None, None
    starts = sorted(page_offsets, key=lambda p: p["char"])
    covered: list[int] = []
    for i, p in enumerate(starts):
        p_start = p["char"]
        p_end = starts[i + 1]["char"] if i + 1 < len(starts) else float("inf")
        if p_end <= char_start or p_start >= char_end:
            continue
        if p.get("printed") is not None:
            covered.append(int(p["printed"]))
    if not covered:
        return None, None
    return min(covered), max(covered)


def passage_anchor(layer: str, para_from: int | None, para_to: int | None,
                   section_path: str | None, ordinal: int,
                   page_from: int | None = None, page_to: int | None = None) -> str:
    """Human-readable citation label. Derived, never stored (RENDER layer).
    Order: paragraph number (rulings) → printed page (journals, books) → section → hluti N."""
    if layer == "summary":
        return "Reifun"
    if para_from is not None and para_to is not None:
        return f"{para_from}. mgr." if para_from == para_to else f"{para_from}.–{para_to}. mgr."
    if page_from is not None:
        if page_to is None or page_to == page_from:
            return f"bls. {page_from}"
        return f"bls. {page_from}–{page_to}"
    if section_path:
        return section_path
    return f"hluti {ordinal + 1}"


def build_passage_rows(summary: str | None, body: str | None,
                       lower: str | None, *,
                       page_offsets: list[dict] | None = None) -> list[dict[str, Any]]:
    """Segment all three layers into insert-ready rows (without lemmas).

    page_offsets (documents.page_offsets) maps characters to printed pages. An entry
    counts in body_text unless it names another layer (rulings from printed volumes
    also have them for the lower court's text); a layer without any gets NULLs."""
    rows: list[dict[str, Any]] = []
    by_layer: dict[str, list[dict]] = {}
    for p in page_offsets or []:
        by_layer.setdefault(p.get("layer", "body"), []).append(p)
    for layer, src in zip(LAYERS, (summary, body, lower)):
        if not src or not src.strip():
            continue
        for p in segment(src):
            # Offset integrity is the contract every consumer relies on. A violation
            # is a segmenter bug: fail this document loudly rather than store bad rows.
            if src[p.char_start:p.char_end] != p.text:
                raise ValueError(f"offset mismatch in layer {layer!r} at ordinal {len(rows)}")
            page_from, page_to = pages_for_span(by_layer.get(layer), p.char_start, p.char_end)
            # A text with printed pages is cited by page; "1." and "2." in it are items of a list.
            numbered = layer != "summary" and page_from is None
            rows.append({
                "ordinal": len(rows),
                "layer": layer,
                "section_path": p.section_path,
                "section_kind": "reifun" if layer == "summary" else p.section_kind,
                "para_from": p.para_from if numbered else None,
                "para_to": p.para_to if numbered else None,
                "char_start": p.char_start,
                "char_end": p.char_end,
                "text": p.text,
                "word_count": p.word_count,
                "page_from": page_from,
                "page_to": page_to,
            })
    return rows


_LATIN_WORD_RE = re.compile(r"\w+", re.UNICODE)


def lemmatize_rows(rows: list[dict[str, Any]], lang: str = "is") -> list[dict[str, Any]]:
    """CPU-bound; safe to run in a worker process. Returns new dicts with 'lemmas'.

    BÍN only for Icelandic — on English text it 'lemmatises' real words into
    noise. Other languages keep their lowercased tokens so keyword search still
    matches literally. `lang` is the language of the body: a foreign ruling can
    carry an Icelandic summary (MDE), so the summary layer is judged by its text."""
    bin_layers: set[str] = set()
    if lang != "is":
        summary = " ".join(r["text"] for r in rows if r.get("layer") == "summary")
        if summary and detect_lang(summary, lang) == "is":
            bin_layers = {"summary"}
    return [{**r, "lemmas": lemmatize_text(r["text"]) if lang == "is" or r.get("layer") in bin_layers
             else " ".join(t.lower() for t in _LATIN_WORD_RE.findall(r["text"]))} for r in rows]


_INSERT_SQL = text("""
    INSERT INTO passages (id, document_id, ordinal, layer, section_path, section_kind,
                          para_from, para_to, char_start, char_end, text, word_count,
                          page_from, page_to, fts_is)
    VALUES (gen_random_uuid(), :doc_id, :ordinal, :layer, :section_path, :section_kind,
            :para_from, :para_to, :char_start, :char_end, :text, :word_count,
            :page_from, :page_to, to_tsvector('simple', :lemmas))
""")


async def rebuild_passages(conn, doc_id: uuid.UUID | str, *,
                           rows_with_lemmas: list[dict[str, Any]] | None = None) -> int:
    """Delete + insert this document's passages, set passage_hash, and refresh
    documents.fts_is from the same lemmas (F3: keeps the two indexes in sync —
    fts_is is the candidate prefilter for passage search, so it must never be
    staler than the passages it gates).

    Runs in the caller's transaction (no commit here). If rows_with_lemmas is
    None, the document's text is read and lemmatised in-process.
    Returns the number of passages written.
    """
    did = uuid.UUID(str(doc_id))
    row = (await conn.execute(text("""
        SELECT d.summary, d.body_text, d.lower_body_text,
               d.case_number, d.court, d.verdict_type, d.lang, d.page_offsets
        FROM documents d WHERE d.id = :id
    """), {"id": did})).first()
    if row is None:
        raise ValueError(f"document {did} not found")
    summary, body, lower, case_number, court, verdict_type, lang, page_offsets = row
    if rows_with_lemmas is None:
        rows_with_lemmas = lemmatize_rows(
            build_passage_rows(summary, body, lower, page_offsets=page_offsets), lang=lang or "is")
    else:
        # Callers that built rows before the page columns existed omit the keys.
        rows_with_lemmas = [{"page_from": None, "page_to": None, **r} for r in rows_with_lemmas]

    await conn.execute(text("DELETE FROM passages WHERE document_id = :id"), {"id": did})
    if rows_with_lemmas:
        await conn.execute(_INSERT_SQL, [{**r, "doc_id": did} for r in rows_with_lemmas])

    # fts_is = structured tokens (as backfill_fts_is.py._build_fts_text builds them)
    # + the concatenation of all passage lemmas in ordinal order. The passages cover
    # summary/body/lower_body contiguously, so this equals the old whole-text
    # lemmatisation up to boundary tokens.
    structured = " ".join(filter(None, [case_number, court, verdict_type]))
    lemmas_joined = " ".join(
        r["lemmas"] for r in sorted(rows_with_lemmas, key=lambda r: r["ordinal"]) if r.get("lemmas"))
    fts_text = f"{structured} {lemmas_joined}".strip()

    await conn.execute(text("""
        UPDATE documents SET passage_hash = :h, fts_is = to_tsvector('simple', :fts_text)
        WHERE id = :id
    """), {"h": passage_hash(summary, body, lower), "fts_text": fts_text, "id": did})
    return len(rows_with_lemmas)
