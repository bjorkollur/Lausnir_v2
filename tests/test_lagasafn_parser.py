"""Tests for lagasafn HTML parser."""
import hashlib
from datetime import date
from pathlib import Path
import io
import zipfile

import pytest

from engine.processors.lagasafn_parser import parse_law_html, build_chapter_map, build_law_map, misfiled

# Minimal law HTML fixture (iso-8859-1 encoded)
_STJORNARSKRA_EXCERPT = b"""
<!DOCTYPE html>
<html><head>
<title>1944  nr. 33  17. j\xfan\xed/ Stj\xf3rnarskr\xe1 l\xfd\xf0veldisins \xcdslands</title>
<meta http-equiv='Content-Type' content='text/html; charset=iso-8859-1'>
</head><body>
<h2> Stj\xf3rnarskr\xe1 l\xfd\xf0veldisins \xcdslands </h2>
<p style='text-align:center'><strong>1944  nr. 33  17. j\xfan\xed</strong></p>
<small><b>T\xf3k gildi 17. j\xfan\xed 1944.</b></small><hr>
<span id="G1"></span><IMG SRC="sk.jpg"> <b>1. gr.</b><br>
<IMG SRC="hk.jpg" id="G1M1"> \xcdsland er l\xfd\xf0veldi me\xf0 \xfeing bundinni stj\xf3rn.<br>
<span id="G2"></span><IMG SRC="sk.jpg"> <b>2. gr.</b><br>
<IMG SRC="hk.jpg" id="G2M1"> Al\xfeingi og forseti \xcdslands fara saman me\xf0 l\xf6ggjafarvaldi\xf0.<br>
</body></html>
""".strip()

def test_parse_basic_law():
    result = parse_law_html(_STJORNARSKRA_EXCERPT, "1944033.html")
    assert result["external_id"] == "1944033"
    assert result["case_number"] == "33/1944"
    assert result["court"] == "Alþingi"
    assert result["verdict_type"] == "Lög"
    assert result["document_date"] is not None
    assert result["document_date"].year == 1944

def test_case_number_without_nr():
    # Older laws in the live ZIP omit "nr." ("1993  37  30. apríl"), and the first
    # <strong> is the "Lagasafn." banner, not the law header.
    html = (
        b"<html><head><title>1993  37  30. apr\xedl/ Stj\xf3rns\xfdslul\xf6g</title></head><body>"
        b"<p><small><strong>Lagasafn.</strong>&nbsp;&nbsp;\xcdslensk l\xf6g 1. okt\xf3ber 2026."
        b"&nbsp;&nbsp;\xdatg\xe1fa 158a.</small></p>"
        b"<h2> Stj\xf3rns\xfdslul\xf6g </h2><p style='text-align:center'><strong>1993  37  30. apr\xedl</strong></p>"
        b"</body></html>"
    )
    result = parse_law_html(html, "1993037.html")
    assert result["case_number"] == "37/1993"
    assert result["document_date"].year == 1993


def test_unnumbered_act_has_no_case_number():
    # Pre-modern acts are identified by date; "15" here is the day, not a law number.
    html = (
        b"<html><head><title>1687    15. apr\xedl/ Norsku l\xf6g Kristj\xe1ns V.</title></head><body>"
        b"<h2>Norsku l\xf6g Kristj\xe1ns V.</h2><p><strong>1687    15. apr\xedl</strong></p></body></html>"
    )
    assert parse_law_html(html, "1687154.html")["case_number"] is None


def test_case_number_falls_back_to_filename():
    html = b"<html><head><title>Stj\xf3rnarskr\xe1</title></head><body><h2>Stj\xf3rnarskr\xe1</h2></body></html>"
    assert parse_law_html(html, "1944033.html")["case_number"] == "33/1944"
    # Variant files carry a suffix after the year+number stem.
    assert parse_law_html(html, "1985022.301.html")["case_number"] == "22/1985"


def test_parse_provisions():
    result = parse_law_html(_STJORNARSKRA_EXCERPT, "1944033.html")
    provs = result["provisions"]
    assert len(provs) == 2
    assert provs[0]["num"] == 1
    assert "lýðveldi" in provs[0]["text"]
    assert provs[1]["num"] == 2
    assert "Alþingi" in provs[1]["text"]

def test_body_text_has_article_prefix():
    result = parse_law_html(_STJORNARSKRA_EXCERPT, "1944033.html")
    bt = result["body_text"]
    assert "1. gr." in bt
    assert "2. gr." in bt
    assert "lýðveldi" in bt
    # No HTML tags in body_text
    assert "<" not in bt and ">" not in bt

def test_md5_present():
    result = parse_law_html(_STJORNARSKRA_EXCERPT, "1944033.html")
    expected = hashlib.md5(_STJORNARSKRA_EXCERPT).hexdigest()
    assert result["md5"] == expected

def test_provisions_have_sub_articles():
    """Each article in the fixture has one sub-article (G1M1, G2M1)."""
    result = parse_law_html(_STJORNARSKRA_EXCERPT, "1944033.html")
    provs = result["provisions"]
    # Both articles have sub-articles
    assert "sub" in provs[0]
    assert provs[0]["sub"][0]["num"] == 1
    assert "lýðveldi" in provs[0]["sub"][0]["text"]
    assert "sub" in provs[1]
    assert provs[1]["sub"][0]["num"] == 1
    assert "Alþingi" in provs[1]["sub"][0]["text"]


def test_body_text_includes_mgr_prefix():
    """body_text must prefix each sub-article with 'N. gr. M. mgr.'."""
    result = parse_law_html(_STJORNARSKRA_EXCERPT, "1944033.html")
    bt = result["body_text"]
    assert "1. gr. 1. mgr." in bt
    assert "2. gr. 1. mgr." in bt


_TWO_MGR_HTML = b"""<html><body>
<h2> L\xf6g um hegningar </h2>
<p><strong>1940  nr. 19  12. februar</strong></p>
<small><b>T\xf3k gildi 1. januar 1941.</b></small>
<span id="G218"></span><IMG SRC="sk.jpg"> <b>218. gr.</b><br>
<IMG SRC="hk.jpg" id="G218M1"> Hafi ma\xf0ur me\xf0 v\xedsvitandi l\xedkams\xe1r\xe1s valdi\xf0 \xf6\xf0rum manni tj\xf3ni.<br>
<IMG SRC="hk.jpg" id="G218M2"> N\xfa hl\xfdst st\xf3rfellt l\xedkams- e\xf0a heilsutj\xf3n af \xe1r\xe1s.<br>
<span id="G218A"></span><IMG SRC="sk.jpg"> <b>[218. gr. a.</b><br>
<IMG SRC="hk.jpg" id="G218AM1"> Hver sem me\xf0 l\xedkams\xe1r\xe1s veldur tj\xf3ni \xe1 l\xedkama stj\xf3rnvaldsins.<br>
<span id="G219"></span><IMG SRC="sk.jpg"> <b>219. gr.</b><br>
<IMG SRC="hk.jpg" id="G219M1"> N\xe6stu grein.<br>
</body></html>"""


def test_two_sub_articles():
    """Article with two sub-articles produces sub=[{num:1,...},{num:2,...}]."""
    result = parse_law_html(_TWO_MGR_HTML, "1940019.html")
    provs = result["provisions"]
    # 218, 218a, 219
    nums = [p["num"] for p in provs]
    assert 218 in nums
    p218 = next(p for p in provs if p["num"] == 218 and not p.get("suffix"))
    subs = p218["sub"]
    assert len(subs) == 2
    assert subs[0]["num"] == 1
    assert subs[1]["num"] == 2
    assert "líkamsárás" in subs[0]["text"]
    assert "stórfellt" in subs[1]["text"]


def test_letter_suffixed_article():
    """218. gr. a. (G218A span) is parsed as a separate provision with suffix='a'."""
    result = parse_law_html(_TWO_MGR_HTML, "1940019.html")
    provs = result["provisions"]
    p218a = next((p for p in provs if p["num"] == 218 and p.get("suffix") == "a"), None)
    assert p218a is not None, "218. gr. a. not found in provisions"
    assert "stjórnvaldsins" in p218a["text"] or "stjórnvaldsins" in p218a["text"]


def test_body_text_two_mgr_prefixed():
    result = parse_law_html(_TWO_MGR_HTML, "1940019.html")
    bt = result["body_text"]
    assert "218. gr. 1. mgr." in bt
    assert "218. gr. 2. mgr." in bt
    assert "218. gr. a." in bt
    assert "líkamsárás" in bt
    assert "stórfellt" in bt


def test_no_provisions_gives_raw_body():
    """A law with no greinar span IDs still gets body_text (the raw stripped text)."""
    html = b"""<html><body>
<h2> Gamalt log </h2><p><strong>1400  nr.   </strong></p>
<br>Texti laganna er h\xe9r.<br>
</body></html>"""
    result = parse_law_html(html, "1400000.html")
    assert result["body_text"].strip() != ""
    # provisions may be empty for ancient laws without span ids
    assert isinstance(result["provisions"], list)


def _zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, body in files.items():
            zf.writestr(name, body.encode("iso-8859-1"))
    return buf.getvalue()


def test_law_map_number_index_decides_what_is_in_force():
    zip_bytes = _zip({
        # Chapter 31 links a repealed base law (1966080) from an amending act.
        "31.html": '<a href="1969048.html">nr. 48</a> <a href="1966080.html">l. nr. 80/1966</a>',
        "lagas.nr.html": '<a href="2026077.html">2026 nr. 77</a> <a href="1969048.html">1969 nr. 48</a>',
        "1969048.html": "", "1966080.html": "", "2026077.html": "",
    })
    # A new law in force but in no chapter maps to 0 (lagasafn_00).
    assert build_law_map(zip_bytes) == {"1969048.html": 31, "2026077.html": 0}


def test_law_map_without_number_index_uses_chapters():
    zip_bytes = _zip({"05.html": '<a href="1991091.html">x</a>', "1991091.html": ""})
    assert build_law_map(zip_bytes) == {"1991091.html": 5}


def _law(header: str, *small: str, name: str = "Lög um próf") -> bytes:
    lines = "".join(f"<p><small>{s}</small></p>" for s in ("<strong>Lagasafn.</strong>&nbsp; Íslensk lög 1. október 2026. &nbsp;Útgáfa 158a.", *small))
    return f"<html><head><title>{header}/ {name}</title></head><body>{lines}<h2>{name}</h2><p><strong>{header}</strong></p></body></html>".encode("iso-8859-1", "xmlcharrefreplace")


@pytest.mark.parametrize("header, small, expected", [
    # a footnote on a coming amendment, or on the end of the law, stands before the line that tells when the law took effect
    ("1923  nr. 15  20. júní", ["1)Lögunum var breytt með l. 85/2026, 52. gr.; breytingin tekur gildi 1. janúar 2027.", "Tóku gildi 1. janúar 1924. <i>Breytt með:</i> L. 61/1932 (tóku gildi 1. jan. 1933)."], date(1924, 1, 1)),
    ("2011  nr. 160  23. desember", ["1)Lögin falla úr gildi 31. desember 2030 skv. 12. gr.", "Tóku gildi 1. janúar 2012."], date(2012, 1, 1)),
    ("1985  nr. 5  10. október", ["Tók gildi 18. júlí 1985."], date(1985, 7, 18)),
    ("2011  nr. 48  16. maí", ["1.–3. gr. tóku gildi 20. maí 2011 en að öðru leyti tóku lögin gildi 14. janúar 2013."], date(2011, 5, 20)),
    # reissued under a new number: the day that number took effect
    ("2006  nr. 3  17. janúar", ["Upphaflega l. 144/1994. Tóku gildi 1. janúar 1995. <i>Breytt með:</i> L. 37/1995 (tóku gildi 9. mars 1995). <i>Endurútgefin</i>, sbr. 50. gr. l. 45/2005, sem l. 3/2006. Tóku gildi 26. janúar 2006."], date(2006, 1, 26)),
    # the statute book corrects itself
    ("1991  nr. 34  25. mars", ["Tóku gildi 17. apríl 1990 (á að vera 17. apríl 1991). <i>Breytt með:</i> L. 90/1991 (tóku gildi 1. júlí 1992)."], date(1991, 4, 17)),
    # nothing said of when: the day of signing, not that of an amendment and not 1 January
    ("1885  nr. 29  16. desember", ["<i>Breytt með:</i> L. 31/1915 (tóku gildi 22. janúar 1916). L. 19/1931 (tóku gildi 1. júlí 1931)."], date(1885, 12, 16)),
    ("1687    15. apríl", ["<i>Breytt með:</i> L. 91/1991 (tóku gildi 1. júlí 1992)."], date(1687, 4, 15)),
    ("1993  37  30. apríl", [], date(1993, 4, 30)),
    ("1275", [], None),
])
def test_the_date_is_the_day_the_law_itself_took_effect(header, small, expected):
    assert parse_law_html(_law(header, *small), "x.html")["document_date"] == expected


def test_a_law_whose_number_or_date_the_parser_now_reads_differently_is_corrected():
    parsed = {"case_number": "15/1923", "document_date": date(1924, 1, 1)}
    assert not misfiled(parsed, "15/1923", date(1924, 1, 1))
    assert misfiled(parsed, "15/1923", date(2027, 1, 1)) and misfiled(parsed, None, date(1924, 1, 1))
