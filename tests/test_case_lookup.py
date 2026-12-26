"""Reading a search string that names a case, and the SQL that finds it."""
import re
from datetime import date

import pytest

from engine.search.case_lookup import case_sql, order_sql, parse_case_query


def _read(q):
    c = parse_case_query(q)
    return c and (list(c.numbers), c.court, c.rest)


@pytest.mark.parametrize("q, numbers, court", [
    ("527/2024", ["527/2024"], None),
    ("C-311/18", ["C-311/18"], None),
    ("c-311/18", ["C-311/18"], None),
    ("C\u2011311/18", ["C-311/18"], None),                                  # non-breaking hyphen, as EUR-Lex writes it
    ("C-101/07 P", ["C-101/07"], None),
    ("055/2001", ["55/2001"], None),
    ("243 /2002", ["243/2002"], None),
    ("173A/1979", ["173A/1979"], None),
    ("mál nr. 527/2024", ["527/2024"], None),
    ("í máli nr. E-15/2020", ["E-15/2020"], None),
    ("Hrd. 123/2020", ["123/2020"], "Hrd."),
    ("hrd 123/2020", ["123/2020"], "Hrd."),
    ("Hrd. nr. 123/2020", ["123/2020"], "Hrd."),
    ("dómur Hæstaréttar í máli nr. 123/2020", ["123/2020"], "Hrd."),
    ("Landsréttur 527/2024", ["527/2024"], "Lrd."),
    ("Hérd. Rvk. E-15/2020", ["E-15/2020"], "Hérd. Rvk."),
    ("Héraðsdómur Reykjavíkur E-15/2020", ["E-15/2020"], "Hérd. Rvk."),
    ("Hérd. E-15/2020", ["E-15/2020"], "Hérd."),
    ("ESBd. C-311/18", ["C-311/18"], "ESBd."),
    ("EFTAd. E-4/10", ["E-4/10"], "EFTAd."),
    ("álit umboðsmanns Alþingis nr. 11315/2021", ["11315/2021"], "UA"),
    ("ÚRVEL.Atv. 527/2024", ["527/2024"], "ÚRVEL.Atv."),
    ("lög nr. 37/1993", ["37/1993"], "Alþingi"),
    ("reglugerð nr. 527/2024", ["527/2024"], "Rg."),
    ("Stjtíð. A 50/1987", ["50/1987"], "Stjtíð. A"),
    ("Stjtíð. A, nr. 50/1987", ["50/1987"], "Stjtíð. A"),
    ("Stjórnartíðindi A-deild nr. 50/1987", ["50/1987"], "Stjtíð. A"),
    ("E-4/10, E-6/10 og E-7/10", ["E-4/10", "E-6/10", "E-7/10"], None),
    ("C-10/97 o.fl.", ["C-10/97"], None),
])
def test_a_search_that_is_only_a_case(q, numbers, court):
    assert _read(q) == (numbers, court, "")


@pytest.mark.parametrize("q, numbers, court, day", [
    ("Hrd. 243/2002 5. desember 2002 – Dómur", ["243/2002"], "Hrd.", date(2002, 12, 5)),
    ("ESBd. C-602/22 P 11. desember 2025 – Dómur", ["C-602/22"], "ESBd.", date(2025, 12, 11)),
    ("Hrd. 1964, bls. 10 (nr. 176/1962)", ["176/1962"], "Hrd.", None),
    ("Hrd. 123/2020, mgr. 14", ["123/2020"], "Hrd.", None),
    ("Lrd. 527/2024, 12.–14. mgr.", ["527/2024"], "Lrd.", None),
    ("Rg. 181/2012 28. febrúar 2012 – Reglugerð", ["181/2012"], "Rg.", date(2012, 2, 28)),
    ("Þskj. 330/138 30. nóvember 2009 – Frumvarp", ["330/138"], "Þskj.", date(2009, 11, 30)),
    ("PFS. 7/2013 13. júní 2013 – Ákvörðun", ["7/2013"], "PFS.", date(2013, 6, 13)),
    ("Samkr. 34/2003 19. september 2003 – Ákvörðun", ["34/2003"], "Samkr.", date(2003, 9, 19)),
    ("Áfr. hásk. 7/2021 22. apríl 2022 – Úrskurður", ["7/2021"], "Áfr. hásk.", date(2022, 4, 22)),
    ("Ú.Sr. 229/2026 22. apríl 2026 – Úrskurður", ["229/2026"], "Ú.Sr.", date(2026, 4, 22)),
    ("URVEL 790/2025 4. febrúar 2026 – Úrskurður", ["790/2025"], "ÚRVEL", date(2026, 2, 4)),
])
def test_a_whole_citation_pasted_in(q, numbers, court, day):
    c = parse_case_query(q)
    assert (list(c.numbers), c.court, c.day, c.rest) == (numbers, court, day, "")


@pytest.mark.parametrize("q, numbers, rest", [
    ("C-311/18 Schrems", ["C-311/18"], "Schrems"),
    ("Hrd. 37/1993 vanhæfi dómara", ["37/1993"], "vanhæfi dómara"),
])
def test_a_named_case_with_other_words_keeps_the_words(q, numbers, rest):
    c = parse_case_query(q)
    assert (list(c.numbers), c.rest) == (numbers, rest)


@pytest.mark.parametrize("q", [
    "", "skaðabætur galli fasteign", "218. gr. 19/1940", "2. mgr. 218. gr. laga nr. 19/1940",
    "bætur 50/1993",                                   # a bare number among words may be a statute
    "skaðabætur laga nr. 50/1993", "vanhæfi reglugerð 527/2024", "1996", "Hrd.", "Hæstiréttur", "covid 19", "3.5.2020", "1/2/2020",
])
def test_a_search_that_names_no_case(q):
    assert parse_case_query(q) is None


@pytest.mark.parametrize("q, token", [
    ("2018-119", "2018-119"), ("KNU15010002", "KNU15010002"), ("nr. F-001-22", "F-001-22"),
    ("VEL-2006-06-02-b", "VEL-2006-06-02-b"), ("URVM-2023-10-25", "URVM-2023-10-25"), ("2017121789", "2017121789"),
])
def test_a_number_without_a_slash_must_exist_to_count(q, token):
    c = parse_case_query(q)
    assert (list(c.numbers), c.must_exist, c.rest) == ([token], True, "")


def test_a_number_with_a_slash_counts_even_if_no_case_has_it():
    assert parse_case_query("527/2099").must_exist is False


@pytest.mark.parametrize("q, stored, same", [
    ("55/2001", "055/2001", True), ("243/2002", "243 /2002", True), ("C-176/90", "C-1/90 og C-176/90", True),
    ("C-1/90", "C-1/90 og C-176/90", True), ("27505/14", "10211/12; 27505/14", True), ("C-101/07 P", "C-101/07 P og C-110/07 P", True),
    ("15/2020", "E-15/2020", False), ("5/2001", "55/2001", False), ("1/57", "1/570", False), ("C-1/90", "EC-1/90", False),
    ("C-11/90", "C-111/90", False), ("2018-119", "2018-119", True), ("2018-119", "2018-1190", False),
])
def test_the_pattern_matches_the_whole_number(q, stored, same):
    pattern = parse_case_query(q).pattern.replace("[:alpha:]", "A-Za-zÁÐÉÍÓÚÝÞÆÖáðéíóúýþæö")
    assert bool(re.search(pattern, stored, re.IGNORECASE)) is same


def test_a_statute_is_looked_for_in_the_printed_gazette_too():
    params = {}
    sql = case_sql(parse_case_query("lög nr. 50/1987"), params)
    assert params["case_court"] == "Alþingi%" and "stjornartidindi_a" in params["case_sources"]
    params = {}
    case_sql(parse_case_query("Hrd. 50/1987"), params)
    assert params["case_sources"] == ["haestirettur"]


def test_the_act_as_printed_comes_after_the_law_in_force_and_the_high_courts():
    keys = order_sql(parse_case_query("50/1987"), "relevance", {})
    assert keys.index("Alþingi") < keys.index("instance_tier >= 2") < keys.index("Stjtíð. A") < keys.index("same_number")
