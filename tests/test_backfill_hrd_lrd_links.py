"""Links from a Supreme Court judgment to the ruling its own page points at."""
from datetime import date

from scripts.backfill_hrd_lrd_links import could_be_appealed


def test_a_later_ruling_is_not_the_one_appealed():
    # Sent back: the court's page now points at the new ruling of Landsréttur in the same case.
    assert not could_be_appealed(lower=date(2026, 6, 4), higher=date(2026, 3, 18))


def test_an_earlier_ruling_is():
    assert could_be_appealed(lower=date(2024, 2, 9), higher=date(2025, 1, 15))
    assert could_be_appealed(lower=date(2024, 2, 9), higher=date(2024, 2, 9))


def test_a_missing_date_does_not_stop_the_court_s_own_link():
    assert could_be_appealed(lower=None, higher=date(2024, 2, 9)) and could_be_appealed(lower=date(2024, 2, 9), higher=None)
