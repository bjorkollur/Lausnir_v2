"""Separating the district court's ruling from Landsréttur's. Names are invented."""
from engine.processors.extractor import _split_lower_court

LOWER = "Úrskurður Héraðsdóms Reykjaness, miðvikudaginn 25. júlí 2018\n\nLögreglustjórinn krefst varðhalds."
OWN = "Úrskurður Landsréttar\n\n1\n\nVarnaraðili skaut málinu til Landsréttar."


def test_the_courts_own_first_line_is_not_the_lower_ruling():
    own = "Úrskurður Landsréttar föstudaginn 27. júlí 2018. Mál nr. 621/2018:\n\nLykilorð Kærumál.\n\n" + OWN
    assert _split_lower_court(own + "\n\n" + LOWER) == (own, LOWER)


def test_a_ruling_without_a_lower_one_keeps_its_text():
    own = "Úrskurður Landsréttar föstudaginn 27. júlí 2018. Mál nr. 621/2018:\n\n" + OWN
    assert _split_lower_court(own) == (own, None)


def test_the_usual_case():
    assert _split_lower_court(OWN + "\n\n" + LOWER) == (OWN, LOWER)
