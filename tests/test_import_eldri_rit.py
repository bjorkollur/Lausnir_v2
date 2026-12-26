"""scripts/import_eldri_rit.py: a book as it was read → a document."""
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import import_eldri_rit as importer  # noqa: E402

SOURCE = uuid.uuid4()


def _read(name, text, n=6):
    pages = [{"index": i, "model": "isl", "layer": [], "ocr": [
        {"par": [1, 1], "conf": 95, "box": [200, 50, 220, 60], "text": str(i)},
        {"par": [1, 2], "conf": 91, "box": [72, 80, 400, 90], "text": f"{text[i % len(text)]}."}]} for i in range(1, n + 1)]
    return {"file": name, "model": "isl", "pages": pages}


def test_a_book_becomes_a_document():
    said = ["Lögin gilda um alla menn og það er ekki vikið frá því", "Dómari skal gæta að því sem er rétt og við á", "Það er regla að við samning sé staðið"]
    doc = importer.build_document(_read("Jón Prófunarson - Um próf (1901)_útg1.0-OCR.pdf", said), SOURCE)
    assert (doc.external_id, doc.case_number, doc.court, doc.verdict_type) == ("jon-profunarson-um-prof-1901", "Um próf", "Eldri rit.", "Bók")
    assert doc.plaintiffs == [{"name": "Jón Prófunarson", "lawyer": None}]
    assert (str(doc.document_date), doc.lang, doc.instance_tier) == ("1901-01-01", "is", None)
    assert [p["printed"] for p in doc.page_offsets] == [1, 2, 3, 4, 5, 6]
    assert doc.raw_api_data["file"] == "Jón Prófunarson - Um próf (1901)_útg1.0-OCR.pdf"
    assert doc.raw_api_data["version"] == "1.0"
    assert doc.raw_api_data["pages"][0] == {"pdf": 2, "reading": "ocr", "model": "isl", "conf": 91}


def test_the_language_of_a_foreign_book():
    said = ["Das ist nicht mit dem Gesetz vereinbar und der König", "Die Stadt und das Land sind nicht mit der Verfassung",
            "Der Vertrag und die Gesetze sind auch von dem Althing"]
    assert importer.build_document(_read("Konrad von Maurer - Graagaas (1878)_útg1.0-OCR.pdf", said), SOURCE).lang == "de"


def test_the_scan_is_copied_and_never_moved(tmp_path, monkeypatch):
    original = tmp_path / "mappa" / "Rit (1901)_útg1.0-OCR.pdf"
    original.parent.mkdir()
    original.write_bytes(b"%PDF scan")
    target = tmp_path / "raw" / "rit-1901.pdf"
    importer.copy_scan(original, target)
    assert original.read_bytes() == target.read_bytes() == b"%PDF scan"


def test_a_copy_that_is_there_already_is_left_alone(tmp_path):
    original, target = tmp_path / "a.pdf", tmp_path / "raw" / "b.pdf"
    original.write_bytes(b"%PDF")
    importer.copy_scan(original, target)
    before = target.stat().st_mtime_ns
    importer.copy_scan(original, target)
    assert target.stat().st_mtime_ns == before


@pytest.mark.parametrize("only, chosen", [(["Jón"], ["Jón A - B (1901)_útg1.0-OCR.pdf"]), ([], ["Jón A - B (1901)_útg1.0-OCR.pdf", "Lög (1902)_útg1.0-OCR.pdf"])])
def test_books_are_chosen_by_the_beginning_of_the_name(only, chosen):
    assert importer.choose(["Jón A - B (1901)_útg1.0-OCR.pdf", "Lög (1902)_útg1.0-OCR.pdf"], only) == chosen
