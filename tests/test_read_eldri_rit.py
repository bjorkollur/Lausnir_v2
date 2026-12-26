"""scripts/read_eldri_rit.py: which files are read, and a whole book with a stand-in for Tesseract."""
import json
import sys
from pathlib import Path

import fitz
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import read_eldri_rit as reader  # noqa: E402


@pytest.fixture
def book(tmp_path):
    pdf = tmp_path / "Jón Prófunarson - Um próf (1901)_útg1.0-OCR.pdf"
    with fitz.open() as doc:
        for text in ("Útgáfa 1.0 af rafræna skjalinu", "Fyrsta síða", "Önnur síða"):
            doc.new_page().insert_text((72, 72), text)
        doc.save(pdf)
    return pdf


def test_a_book_is_read_page_by_page_without_its_cover(book, tmp_path, monkeypatch):
    monkeypatch.setattr(reader, "tesseract", lambda png, model: [{"par": [1, 1], "conf": 90, "box": [1, 1, 2, 2], "text": f"lesið með {model}"}])
    out = tmp_path / "cache"
    reader.read_books([book], out, workers=1)
    (made,) = out.glob("*.json")
    data = json.loads(made.read_text(encoding="utf-8"))
    assert data["file"] == "Jón Prófunarson - Um próf (1901)_útg1.0-OCR.pdf"
    assert data["model"] == "isl"
    assert [p["index"] for p in data["pages"]] == [1, 2]
    assert data["pages"][0]["ocr"][0]["text"] == "lesið með isl"
    assert data["pages"][0]["layer"][0]["text"] == "Fyrsta síða"


def test_a_book_that_is_read_is_not_read_again(book, tmp_path, monkeypatch):
    out = tmp_path / "cache"
    out.mkdir()
    reader.cache_file(out, book).write_text("{}", encoding="utf-8")
    monkeypatch.setattr(reader, "tesseract", lambda *a: pytest.fail("read again"))
    reader.read_books([book], out, workers=1)


def test_a_poor_page_is_tried_with_other_models(book, tmp_path, monkeypatch):
    def fake(png, model):
        good = model == "frk"
        return [{"par": [1, 1], "conf": 90 if good else 40, "box": [1, 1, 2, 2], "text": "das ist nicht die Stadt und der König " * 5}]
    monkeypatch.setattr(reader, "tesseract", fake)
    lines, model = reader.read_page(book, 1, "isl")
    assert model == "frk" and lines[0]["conf"] == 90
