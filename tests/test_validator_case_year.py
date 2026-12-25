"""The year in a case number."""
import uuid
from datetime import date

import pytest

from engine.config.sources import get_config
from engine.database.models import Document
from engine.processors.validator import validate


def _date_errors(source, number, day):
    doc = Document(id=uuid.uuid4(), case_number=number, document_date=day, verdict_type="Úrskurður", body_text="Orð " * 100, plaintiffs=["A"], defendants=["B"], keywords=["Kærumál"])
    return [e["message"] for e in validate(doc, get_config(source)) if e["field"] == "document_date"]


@pytest.mark.parametrize("number, day", [("1009/2026", date(2026, 5, 4)), ("1009/2025", date(2026, 5, 4)), ("1950/2024", date(2024, 5, 4)), ("2017/1453", date(2018, 5, 4)), ("2017/1953", date(2018, 5, 4))])
def test_a_high_number_is_not_taken_for_a_year(number, day):
    assert _date_errors("landsrettur", number, day) == []


@pytest.mark.parametrize("number, day", [("1009/2026", date(2025, 5, 4)), ("2017/1453", date(2016, 5, 4)), ("12/2010", date(2026, 5, 4)), ("12/1015", date(2015, 5, 4))])
def test_a_date_that_does_not_fit_the_year_is_flagged(number, day):
    assert len(_date_errors("landsrettur", number, day)) == 1
