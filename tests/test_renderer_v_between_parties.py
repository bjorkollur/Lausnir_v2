"""'v' between the parties of an English ruling is not the Roman numeral V."""
from engine.processors.renderer import _ensure_h2_headings


def test_v_between_parties_is_not_a_heading():
    text = "Alfa Ltd,\n\nv\n\nBeta Council,\n\nv.\n\nGamma"
    assert _ensure_h2_headings(text) == text


def test_roman_numerals_still_become_headings():
    out = _ensure_h2_headings("Texti.\n\nV.\n\nTexti.\n\niv\n\nTexti.")
    assert [line for line in out.split("\n") if line.startswith("##")] == ["## V", "## iv"]
