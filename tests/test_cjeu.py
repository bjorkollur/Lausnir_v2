"""Rulings of the EU courts as urlausnir.is gives them. All parties, cases and numbers are invented."""
from datetime import date

import pytest

from engine.processors import cjeu
from engine.processors.segmenter import segment

# EUR-Lex, until about 2004: everything on a few long lines, under English headings.
_OLD = """Avis juridique important

|

61979J0912

Judgment of the Court of 5 April 1980.  -  Alfa SpA v Ministero Beta.  -  Reference for a preliminary ruling: Pretura di Gamma - Italy.  -  Free movement of goods - Lemons.  -  Case 912/79.  

European Court reports 1980 Page 01549 Greek special edition Page 00833 

Summary
Parties
Grounds
Decision on costs
Operative part

Keywords
++++1 . FREE MOVEMENT OF GOODS - LEMONS  ( EEC TREATY , ART . 30 )  

Summary
1 . THE TREATY PROHIBITS A LEMON TAX .  2 . THE COMMISSION IS NOT BOUND BY IT .  

Parties
IN CASE 912/79  REFERENCE TO THE COURT BY THE PRETURA DI GAMMA  BETWEEN  ALFA SPA  AND  MINISTERO BETA  

Grounds
1 BY ORDER OF 11 MAY 1979 THE PRETURA REFERRED TWO QUESTIONS ( OJ , L 128 , P . 14 ).   2 IN STATEMENTS LODGED ON 1 OCTOBER 1979 THE OPTICIEN' S UNION OBJECTED .  IT CLAIMED THAT 3 LEMONS WERE TOO FEW .   3 THE OBJECTION IS UNFOUNDED .  

Decision on costs
4 THE COSTS ARE NOT RECOVERABLE .  

Operative part
ON THOSE GROUNDS , THE COURT  HEREBY RULES :   1 . THE LEMON TAX IS PROHIBITED .  2 . THE REST IS DISMISSED ."""

# The same, some years later: the line breaks are gone.
_RUN_TOGETHER = """Avis juridique important

|

61998J0912

Judgment of the Court (Fifth Chamber) of 16 November 2000.  -  Alfa AB v Commission of the European Communities.  -  Appeal - Competition.  -  Case C-912/98 P.  

European Court reports 2000 Page I-09855 

Parties
Grounds
Operative part

Parties
In Case C-912/98 P,Alfa AB, established in Delta,appellant,

Grounds
1 By application lodged on 24 July 1998, Alfa AB brought an appeal under Article 49 of the Statute.Facts2 In the Decision of 3 May the Commission imposed fines on 19 producers.3 According to the judgment, the Decision followed complaints. Costs 4 The appellant must pay.

Operative part
On those grounds,THE COURT (Fifth Chamber)hereby:1. Dismisses the appeal;2. Orders Alfa AB to pay the costs."""

# Curia, 2003-2011: a summary first, then the judgment, long lines wrapped with an indent.
_WITH_SUMMARY = """Case T-912/08
Alfa GmbH & Co. KG
v
Office for Lemons (OFL)
(Community trade mark – Likelihood of confusion)
Summary of the Judgment
1.\xa0\xa0\xa0\xa0\xa0\xa0\xa0\xa0Community trade mark – Similarity of the marks
There is a likelihood of confusion between
         the two signs.
JUDGMENT OF THE GENERAL COURT (Second Chamber)
25\xa0June 2010\xa0(*)
(Community trade mark – Likelihood of confusion – Article 8(1)(b))
In Case T‑912/08,
Alfa GmbH & Co. KG, established in Delta (Germany), represented by A.\xa0Alpha, lawyer,
applicant,
v
Office for Lemons (OFL), represented by B.\xa0Beta, acting as Agent,
defendant,
ACTION brought against a decision of the Office,
THE GENERAL COURT (Second Chamber),
composed of C. Gamma, President,
gives the following
Judgment
\xa0Background to the dispute
1\xa0\xa0\xa0\xa0\xa0\xa0\xa0\xa0On 16 September the applicant applied for registration of a sign which
         is described below.
2\xa0\xa0\xa0\xa0\xa0\xa0\xa0\xa0Article 8 provides:
‘1.      Upon opposition the mark shall not be registered.
2.      Earlier marks means older marks.’
\xa0Law
3\xa0\xa0\xa0\xa0\xa0\xa0\xa0\xa0The action is unfounded.
\xa0Costs
4\xa0\xa0\xa0\xa0\xa0\xa0\xa0\xa0The applicant must pay.
On those grounds,
THE GENERAL COURT (Second Chamber)
hereby:
1.      Dismisses the action;
2.      Orders Alfa GmbH & Co. KG to pay the costs.
Gamma

Delta

Delivered in open court in Luxembourg on 25 June 2010.
[Signatures]
* Language of the case: German."""

# The newest: each number on its own line, and sometimes a table of contents at the end.
_NEW = """JUDGMENT OF THE COURT (Grand Chamber)
8\xa0November 2016\xa0(
*1
)
‛Appeal — EU trade mark — Article\xa060’
In Joined Cases C‑912/15 P and C‑913/15 P,
APPEALS under Article 56 of the Statute, brought on 3 February 2015,

Alfa GmbH, established in Delta (Germany), represented by A. Alpha, Rechtsanwalt,
appellant,
the other parties to the proceedings being:

Office for Lemons (OFL), represented by B. Beta, acting as Agent,
defendant at first instance,

Beta Inc., established in Seoul (South Korea),
party to the proceedings before the Board of Appeal,
THE COURT (Grand Chamber),
composed of C. Gamma, President,
gives the following

Judgment

Legal context




1


By its appeal, Alfa asks the Court to set aside the judgment.



2


Article 1 provides:
‘Lemons are:

(a)

yellow;

(b)

sour.’

Background to the dispute



3


The sign is the following:

LEMON



4


The appeal is dismissed.

On those grounds, the Court (Grand Chamber) hereby:

1.

Dismisses the appeal;

2.

Orders Alfa GmbH to pay the costs.

[Signatures]

Table of contents

Legal context

Background to the dispute

(
*1
)\tLanguage of the case: German."""

_PUBLISHED_AS_SUMMARY = """Judgment of the General Court (First Chamber) of 9 September 2011 – Alfa v OFL – Beta (LEMON)
(Case T-912/09)
Community trade mark – Opposition proceedings – Likelihood of confusion
1.                     Community trade mark – Similar marks (see para. 95)
2.                     Community trade mark – Genuine use (see paras 25-29)
Re:

ACTION against the decision of the Office.
Operative part
The Court:

1.

\tDismisses the action;

2.

\tOrders Alfa, Inc. to pay the costs."""

_SECTIONS_ONLY = """Parties

Grounds

Operative part



Parties
In Case C-912/03,
REFERENCE for a preliminary ruling under Article 234 EC from the Alpha Court, in the proceedings
Alfa Ltd,
v
Beta Council,
THE COURT (First Chamber),
gives the following
Judgment\x20

Grounds
1. This reference concerns the interpretation of Article 1.
Legal context
2. Article 1 provides:
‘1. Lemons shall be yellow.
2. They shall be sour.’
3. The answer is clear.

Operative part
On those grounds, the Court (First Chamber) hereby rules:
Article 1 must be interpreted as meaning that lemons are yellow."""


def _read(text, listed, day="2010-06-25"):
    return cjeu.read_ruling(text, listed, date.fromisoformat(day))


def _anchors(body):
    return [(p.section_path, p.para_from, p.para_to) for p in segment(body, target_words=1)]


# ── The oldest texts ──────────────────────────────────────────────────────────

def test_old_text_gives_type_date_parties_subject_and_report():
    r = _read(_OLD, ["912/79"], "1980-04-05")
    assert (r.kind, r.day, r.numbers, r.report) == ("Dómur", date(1980, 4, 5), ["912/79"], "European Court reports 1980 Page 01549")
    assert (r.applicants, r.defendants) == (["Alfa SpA"], ["Ministero Beta"])
    assert r.keywords == ["Free movement of goods", "Lemons"]


def test_old_text_has_headings_and_numbered_paragraphs_without_the_page_furniture():
    body = _read(_OLD, ["912/79"], "1980-04-05").body
    assert "Avis juridique" not in body and "61979J0912" not in body and "special edition" not in body
    assert [x for x in body.split("\n") if x.startswith("## ")] == [
        "## Keywords", "## Summary", "## Parties", "## Grounds", "## Decision on costs", "## Operative part"]
    assert "\n\n1. BY ORDER OF 11 MAY 1979 THE PRETURA REFERRED TWO QUESTIONS (OJ, L 128, P. 14).\n\n2. IN STATEMENTS" in body
    assert "THE OPTICIEN'S UNION OBJECTED.  \nIT CLAIMED THAT 3 LEMONS" in body
    assert "\n\n4. THE COSTS ARE NOT RECOVERABLE." in body


def test_only_the_grounds_are_cited_by_paragraph():
    anchors = _anchors(_read(_OLD, ["912/79"], "1980-04-05").body)
    assert [a for a in anchors if a[1]] == [("Grounds", 1, 1), ("Grounds", 2, 2), ("Grounds", 3, 3), ("Decision on costs", 4, 4)]


def test_paragraphs_that_ran_together_are_separated():
    r = _read(_RUN_TOGETHER, ["C-912/98 P"], "2000-11-16")
    assert "of the Statute.\n\n## Facts\n\n2. In the Decision of 3 May the Commission imposed fines on 19 producers.\n\n3. According" in r.body
    assert "followed complaints.\n\n## Costs\n\n4. The appellant must pay." in r.body
    assert "In Case C-912/98 P, Alfa AB, established in Delta, appellant," in r.body
    assert r.operative == "1. Dismisses the appeal; 2. Orders Alfa AB to pay the costs."


def test_sections_without_a_title_are_a_judgment_dated_by_the_list():
    r = _read(_SECTIONS_ONLY, ["C-912/03"], "2006-05-04")
    assert (r.kind, r.day, r.keywords) == ("Dómur", date(2006, 5, 4), [])
    assert (r.applicants, r.defendants) == (["Alfa Ltd"], ["Beta Council"])
    assert "\n\n## Legal context\n\n2. Article 1 provides:  \n‘1. Lemons shall be yellow.  \n2. They shall be sour.’\n\n3. The answer" in r.body
    assert r.operative == "Article 1 must be interpreted as meaning that lemons are yellow."


# ── Judgments from the court's own site ───────────────────────────────────────

def test_summary_first_then_the_judgment():
    r = _read(_WITH_SUMMARY, ["T-912/08"])
    assert r.body.startswith("## Summary of the Judgment\n\n1) Community trade mark – Similarity of the marks  \nThere is a likelihood")
    assert "confusion between the two signs.\n\n## Judgment\n\nJUDGMENT OF THE GENERAL COURT (Second Chamber)\n\n25 June 2010\n\n" in r.body
    assert (r.kind, r.day, r.applicants, r.defendants) == ("Dómur", date(2010, 6, 25), ["Alfa GmbH & Co. KG"], ["Office for Lemons (OFL)"])
    assert r.keywords == ["Community trade mark", "Likelihood of confusion", "Article 8(1)(b)"]


def test_quoted_provisions_stay_inside_their_paragraph():
    r = _read(_WITH_SUMMARY, ["T-912/08"])
    assert "2. Article 8 provides:  \n‘1. Upon opposition the mark shall not be registered.  \n2. Earlier marks means older marks.’\n\n## Law" in r.body
    assert [a for a in _anchors(r.body) if a[1]] == [
        ("Background to the dispute", 1, 1), ("Background to the dispute", 2, 2), ("Law", 3, 3), ("Costs", 4, 4)]


def test_operative_part_has_its_own_heading_and_becomes_the_summary():
    r = _read(_WITH_SUMMARY, ["T-912/08"])
    assert "4. The applicant must pay.\n\n## Operative part\n\nOn those grounds,  \nTHE GENERAL COURT (Second Chamber) hereby:" in r.body
    assert r.operative == "1. Dismisses the action; 2. Orders Alfa GmbH & Co. KG to pay the costs."
    assert r.body.rstrip().endswith("Language of the case: German.")


def test_numbers_on_their_own_lines():
    r = _read(_NEW, ["C-912/15 P"], "2016-11-08")
    assert "## Legal context\n\n1. By its appeal, Alfa asks the Court to set aside the judgment.\n\n2. Article 1 provides:  \n‘Lemons are:  \n(a) yellow;  \n(b) sour.’\n\n## Background to the dispute\n\n3. The sign" in r.body
    assert r.operative == "1. Dismisses the appeal; 2. Orders Alfa GmbH to pay the costs."


def test_a_sign_shown_in_the_text_is_not_a_heading():
    assert "3. The sign is the following:  \nLEMON\n\n4. The appeal" in _read(_NEW, ["C-912/15 P"], "2016-11-08").body


def test_table_of_contents_is_dropped():
    body = _read(_NEW, ["C-912/15 P"], "2016-11-08").body
    assert "Table of contents" not in body and body.count("Background to the dispute") == 1
    assert body.rstrip().endswith("[Signatures]  \nLanguage of the case: German.")


def test_joined_cases_and_the_parties_of_an_appeal():
    r = _read(_NEW, ["C-912/15 P"], "2016-11-08")
    assert r.numbers == ["C-912/15 P", "C-913/15 P"]
    assert (r.applicants, r.defendants) == (["Alfa GmbH"], ["Office for Lemons (OFL)", "Beta Inc."])
    assert r.keywords == ["Appeal", "EU trade mark", "Article 60"]


def test_judgment_published_as_a_summary_only():
    r = _read(_PUBLISHED_AS_SUMMARY, ["T-912/09"], "2011-09-09")
    assert (r.kind, r.day, r.summary_only) == ("Dómur", date(2011, 9, 9), True)
    assert (r.applicants, r.defendants) == (["Alfa"], ["OFL – Beta (LEMON)"])
    assert r.keywords == ["Community trade mark", "Opposition proceedings", "Likelihood of confusion"]
    assert r.operative == "1. Dismisses the action; 2. Orders Alfa, Inc. to pay the costs."
    assert not [a for a in _anchors(r.body) if a[1]]                                  # its numbers are not the judgment's paragraphs
    assert not _read(_NEW, ["C-912/15 P"], "2016-11-08").summary_only


# ── Kind, date and number ─────────────────────────────────────────────────────

@pytest.mark.parametrize("title,kind", [
    ("ORDER OF THE COURT (First Chamber)", "Úrskurður"), ("OPINION OF THE COURT (Full Court)", "Álit"),
    ("DECISION OF THE COURT (Reviewing Chamber)", "Ákvörðun"), ("RULING OF THE COURT", "Úrskurður")])
def test_kind_is_read_from_the_title(title, kind):
    assert _read(_NEW.replace("JUDGMENT OF THE COURT (Grand Chamber)", title), ["C-912/15 P"], "2016-11-08").kind == kind


def test_the_date_on_the_ruling_beats_the_list():
    assert _read(_NEW, ["C-912/15 P"], "2016-12-31").day == date(2016, 11, 8)


def test_report_for_the_hearing_is_left_out():
    r = _read("REPORT FOR THE HEARING\nin Case C-912/15 P (\n*1\n)\nI — Facts\n1.\n\nThe report.\n" + _NEW, ["C-912/15 P"], "2016-11-08")
    assert r.body.startswith("JUDGMENT OF THE COURT (Grand Chamber)") and "The report." not in r.body


@pytest.mark.parametrize("text,numbers", [
    ("In Joined Cases C-912/90 and C-913/90,\nAlfa", ["C-912/90", "C-913/90"]),
    ("In Joined Cases C-46/93, C-47/93 and C-48/93\nREFERENCES to", ["C-46/93", "C-47/93", "C-48/93"]),
    ("Joined cases 56 to 60-74.  ", ["56/74", "57/74", "58/74", "59/74", "60/74"]),
    ("Joined cases 9 and 12-60.", ["9/60", "12/60"]),
    ("In Joined Cases T-1/20 to T-3/20,", ["T-1/20", "T-2/20", "T-3/20"]),
    ("In Case C-912/90,", []),
])
def test_joined_case_numbers(text, numbers):
    assert cjeu.joined_numbers(text) == numbers


@pytest.mark.parametrize("listed,number", [
    ("C‑184/22", "C-184/22"), ("6-64", "6/64"), ("T-292/12 renv", "T-292/12 RENV"), ("C-403/85 RÃ©v.", "C-403/85 REV"),
    ("T-85/94 (122)", "T-85/94 (122)"), ("70/63 bis", "70/63 bis"), ("C-43/15 P", "C-43/15 P")])
def test_listed_number_is_written_one_way(listed, number):
    assert cjeu.clean_number(listed) == number


# ── Texts that are not the ruling ─────────────────────────────────────────────

def test_a_text_about_another_case_is_refused():
    assert _read(_NEW, ["T-73/21"], "2021-11-10") is None
    assert _read("Žalba koju je 26. prosinca 2023. podnijela Komisija\n(Predmet C-1/23)\n", ["T-739/16"], "2018-06-26") is None


def test_an_opinion_of_an_advocate_general_is_refused():
    assert _read("OPINION OF ADVOCATE GENERALALPHA delivered on 4 July 2002 (1)\nJoined Cases C-912/00 and C-913/00\n", ["C-912/00"], "2003-01-23") is None


def test_the_right_date_is_enough_when_the_number_is_misprinted():
    assert _read(_WITH_SUMMARY.replace("912/08", "921/08"), ["T-912/08"], "2010-06-25") is not None


@pytest.mark.parametrize("text", ["()", "", "(‘’)", "( )"])
def test_an_empty_subject_line_ends(text):
    import signal

    def give_up(*_):
        raise TimeoutError
    before = signal.signal(signal.SIGALRM, give_up)
    signal.alarm(2)
    try:
        assert cjeu._subjects(text) == []
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)


# ── Found by reading the whole collection ─────────────────────────────────────

def test_an_extract_keeps_its_paragraph_numbers():
    text = _NEW.replace("\n\n\n\n3\n\n\nThe sign", "\n\n…\n\n\n\n57\n\n\nThe sign").replace("\n\n\n\n4\n\n\nThe appeal", "\n\n\n\n58\n\n\nThe appeal is long.\n\n\n\n59\n\n\nThe appeal")
    body = _read(text, ["C-912/15 P"], "2016-11-08").body
    assert "\n\n57. The sign" in body and "\n\n58. The appeal is long." in body and "\n\n59. The appeal is dismissed." in body


def test_a_table_of_figures_does_not_break_the_numbering():
    body = _read(_NEW.replace("LEMON\n", "LEMON\n\n12\n\nyellow\n\n40\n\nsour\n"), ["C-912/15 P"], "2016-11-08").body
    assert [int(x.split(".")[0]) for x in body.split("\n\n") if x[:1].isdigit() and "November" not in x] == [1, 2, 3, 4]


def test_headings_with_a_colon_and_years_before_a_number():
    text = _RUN_TOGETHER.replace("2 In the Decision of 3 May the", "2 The substance was sold until 1991.3 In the Decision of 3 May the").replace(
        "producers.3 According", "producers. The first plea: breach of the Code 4 According").replace("Costs 4 The", "Costs 5 The")
    body = _read(text, ["C-912/98 P"], "2000-11-16").body
    assert "2. The substance was sold until 1991.\n\n3. In the Decision" in body
    assert "\n\n4. According to the judgment" in body and "\n\n5. The appellant must pay." in body


def test_operative_part_that_rules_as_follows():
    r = _read(_NEW.replace("On those grounds, the Court (Grand Chamber) hereby:\n\n1.\n\nDismisses the appeal;\n\n2.\n\nOrders Alfa GmbH to pay the costs.\n\n[Signatures]",
                           "On those grounds, the Court (Grand Chamber), rules as follows:\n\nArticle 1 does not preclude lemons.[Signatures]"), ["C-912/15 P"], "2016-11-08")
    assert r.operative == "Article 1 does not preclude lemons."


@pytest.mark.parametrize("line,applicants,defendants", [
    ("In Case C-912/03, REFERENCE from the Alpha Court, made by decision of 8 September 2003, in criminal proceedings against\n\nAnna Alfa,\n", [], ["Anna Alfa"]),
    ("In Case C-912/17 PPU,\nREQUEST, in the proceedings relating to the execution of a European arrest warrant issued against\n\nAnna Alfa,\n", [], ["Anna Alfa"]),
    ("In Joined Cases, C-912/23 and C-913/23,\nTWO REQUESTS from the Alpha Court, in the proceedings\n\nAlfa AB,\n\nBeta AB\n\nv\n\nGamma (C-912/23),\n", ["Alfa AB", "Beta AB"], ["Gamma"]),
    ("Case F-912/06\nAnna Alfa\nv\nLemon Foundation (LF)\n", ["Anna Alfa"], ["Lemon Foundation (LF)"]),
])
def test_other_ways_of_naming_the_parties(line, applicants, defendants):
    blocks = cjeu._blocks(cjeu._lines(line + "THE COURT (First Chamber),\ncomposed of G. Gamma, President"))
    assert cjeu._parties(blocks) == (applicants, defendants)


def test_dates_mentioned_in_the_opening_are_not_the_date():
    text = _NEW.replace("8\xa0November 2016\xa0(\n*1\n)", "[As rectified by order of 4 May 2017]\n8\xa0November 2016\xa0(\n*1\n)")
    assert _read(text, ["C-912/15 P"], "2016-11-08").day == date(2016, 11, 8)


def test_the_right_date_anywhere_is_enough_when_the_number_is_misprinted():
    text = "In Case 912/89\nREFERENCE to the Court by the Alpha Court, in the proceedings\nAlfa\nand\nBeta\nTHE COURT\ngives the following\nJudgment\nThe answer is clear.\nOn those grounds, THE COURT hereby rules: Yes.\nDelivered in open court in Luxembourg on 7 July 1981."
    assert _read(text, ["912/80"], "1981-07-07").kind == "Dómur"
    assert _read(text, ["912/80"], "1981-07-08") is None


@pytest.mark.parametrize("listed,printed,year,day", [
    ("2016-08-07", "2018-08-07", 2018, "2018-08-07"),        # the list has the wrong year
    ("2015-04-29", "2014-04-29", 2015, "2015-04-29"),        # the ruling has the wrong year
    ("2019-02-28", "2019-02-07", 2019, "2019-02-07"),        # the list has the wrong day
    ("2004-10-14", "2006-09-27", 2004, None),                # the text of a later ruling in the same case
    ("2009-12-17", "2009-06-24", 2009, None),
    ("2004-10-14", "2004-10-14", 2004, "2004-10-14"),
])
def test_two_dates_are_weighed_against_the_year_in_the_ecli(listed, printed, year, day):
    assert cjeu.settle_day(date.fromisoformat(listed), date.fromisoformat(printed), year) == (day and date.fromisoformat(day))


def test_the_first_decades_had_no_paragraph_numbers():
    grounds = "P . 459  BY ORDER OF 9 JULY 1968 THE COURT REFERRED TWO QUESTIONS .  THE COMMISSION SENT 27 LETTERS .  95 FARMERS ANSWERED .  THEY DISAGREE ."
    text = _OLD[:_OLD.rindex("\nGrounds\n")] + "\nGrounds\n" + grounds + "  \n\nDecision on costs\nTHE COSTS ARE NOT RECOVERABLE .  " + _OLD[_OLD.rindex("\n\nOperative part\n"):]
    body = _read(text, ["912/79"], "1980-04-05").body
    assert not [a for a in _anchors(body) if a[1]]
    assert "THE COMMISSION SENT 27 LETTERS.\n\n95 FARMERS ANSWERED." in body


def test_one_number_that_cannot_be_read_does_not_stop_the_rest():
    text = _OLD.replace("   2 IN STATEMENTS", "   Z IN STATEMENTS")
    assert [a[1] for a in _anchors(_read(text, ["912/79"], "1980-04-05").body) if a[1]] == [1, 3, 4]


def test_numbers_that_stand_against_the_words_around_them():
    text = _RUN_TOGETHER.replace("1 By application", "1By application").replace("Facts2 In", "Facts of the case2 In").replace(
        "producers.3 According", "producers. Breach of Regulation No 3950/92 3 According")
    body = _read(text, ["C-912/98 P"], "2000-11-16").body
    assert [a[1] for a in _anchors(body) if a[1]] == [1, 2, 3, 4] and "## Facts of the case\n" in body


@pytest.mark.parametrize("text,applicants,defendants", [
    ("In Case C-912/18,\nREQUEST from the Alpha Court, in the proceedings initiated by\n\nAnna Alfa\n\ninterested parties:\n\nBeta AB,\n", ["Anna Alfa"], []),
    ("In Joined Cases C-912/20 PPU and C-913/20 PPU,\nREQUESTS in proceedings relating to the execution of European arrest warrants issued in respect of\n\nL (C-912/20 PPU),\n", [], ["L"]),
    ("In Case C-912/00 P,\n\nAlfa AB, represented initially by A. Alpha and subsequently by B. Beta,\n\nappellant,\n\nAPPEAL against the judgment of 28 February 2002,\n\nthe other party to the proceedings being:\n\nBeta Council,\n\ndefendant at first instance,\n", ["Alfa AB"], ["Beta Council"]),
    ("In Case C-912/00 P,\n\nAlfa AB, residing at Delta,\n\nappellant,\n\nAPPEAL against the judgment of 28 February 2002,\n", ["Alfa AB"], []),
])
def test_parties_without_a_v_between_them(text, applicants, defendants):
    blocks = cjeu._blocks(cjeu._lines(text + "THE COURT (First Chamber),\ncomposed of G. Gamma, President"))
    assert cjeu._parties(blocks) == (applicants, defendants)


def test_subject_of_a_summary_under_a_title_in_capitals():
    text = """JUDGMENT OF THE CIVIL SERVICE TRIBUNAL
(Second Chamber)
3 April 2008
Case F-912/06
Anna Alfa
v
Lemon Foundation (LF)
(Civil service – Contract staff – Diploma)
Application: brought under Article 236 EC.
Held: The action is dismissed. The applicant is to bear the costs.
Summary
1.\xa0\xa0\xa0Officials – Diploma
"""
    r = _read(text, ["F-912/06"], "2008-04-03")
    assert r.keywords == ["Civil service", "Contract staff", "Diploma"] and r.summary_only and r.kind == "Dómur"
    assert (r.applicants, r.defendants) == (["Anna Alfa"], ["Lemon Foundation (LF)"])
    assert r.operative == "The action is dismissed. The applicant is to bear the costs."


@pytest.mark.parametrize("ending,operative", [
    ("The costs follow. On those grounds,\n\nTHE COURT (First Chamber)\n\nhereby:\n\n1.\n\nDismisses the appeal.\n\n[Signatures]", "1. Dismisses the appeal."),
    ("…\n\nTHE COURT (First Chamber)\n\nhereby:\n\n1.\n\nDismisses the appeal.\n\nGamma\n\nDelta\n", "1. Dismisses the appeal."),
    ("Consequently, the Court (Full Court) gives the following Opinion:\n\nThe agreement is not compatible with the Treaty.\n\n[Signatures]", "The agreement is not compatible with the Treaty."),
])
def test_other_ways_of_ending(ending, operative):
    start, end = _NEW.index("On those grounds, the Court (Grand Chamber) hereby:"), _NEW.index("Table of contents")
    r = _read(_NEW[:start] + ending + "\n\n" + _NEW[end:], ["C-912/15 P"], "2016-11-08")
    assert r.operative == operative and "## Operative part" in r.body


def test_a_title_with_the_date_right_against_it():
    text = _WITH_SUMMARY.replace("JUDGMENT OF THE GENERAL COURT (Second Chamber)\n25\xa0June", "JUDGMENT OF THE COURT25\xa0June")
    r = _read(text, ["T-912/08"])
    assert r.body.startswith("## Summary of the Judgment\n\n1)") and "## Judgment\n\nJUDGMENT OF THE COURT\n\n25 June 2010" in r.body


def test_a_summary_title_with_a_minus_for_a_dash():
    r = _read(_PUBLISHED_AS_SUMMARY.replace("2011 – Alfa", "2011 − Alfa"), ["T-912/09"], "2011-09-09")
    assert (r.applicants, r.keywords[0], r.summary_only) == (["Alfa"], "Community trade mark", True)


def test_a_number_before_the_first_paragraph_is_not_a_paragraph():
    text = _NEW.replace("gives the following\n\nJudgment", "1.\n\nAlfa GmbH, by A. Alpha,\n\ngives the following\n\nJudgment")
    assert [a[1] for a in _anchors(_read(text, ["C-912/15 P"], "2016-11-08").body) if a[1]] == [1, 2, 3, 4]


def test_figures_in_a_table_are_shown_as_they_were():
    body = _read(_NEW.replace("LEMON\n", "LEMON\n\n12\n\nyellow\n\n40\n\nsour\n"), ["C-912/15 P"], "2016-11-08").body
    assert "LEMON  \n12 yellow  \n40 sour\n" in body


def _without_decision(names):
    head, _, _ = _WITH_SUMMARY.partition("1.      Dismisses the action;")
    return _read(head.replace("hereby:", "hereby rules:") + names + "\n\nDelivered in open court in Luxembourg on 25 June 2010.\n[Signatures]", ["T-912/08"])


def test_a_judges_name_is_not_what_was_decided():
    for names in ("Rodríguez Iglesias\n\nKakouris", "Moitinho de Almeida\n\nEdward", "Ó Caoimh", "J.-P. Puissochet"):
        r = _without_decision(names)
        assert (r.operative, r.operative_missing) == (None, True), names


def test_a_short_decision_is_still_a_decision():
    for decision in ("Dismisses the action", "The appeal is dismissed", "Dismisses the application."):
        r = _without_decision(decision)
        assert (r.operative, r.operative_missing) == (decision, False)
    assert _read(_NEW, ["C-912/15 P"], "2016-11-08").operative_missing is False


# ── Words set in italics, each on a line of its own ───────────────────────────

def _flow(lines):
    return "  \n".join(b.text for b in cjeu._put_together([cjeu.Block(None, False, x) for x in lines]))


@pytest.mark.parametrize("lines,shown", [
    (["as is clear from the judgment of 29 September 1998,", "Canon", ", C-39/97, paragraph 17,"],
     "as is clear from the judgment of 29 September 1998, Canon, C-39/97, paragraph 17,"),
    (["judgment in", "Alfa", "v", "OFL – Beta (LEMON)", ", T-6/01, paragraph 30."], "judgment in Alfa v OFL – Beta (LEMON), T-6/01, paragraph 30."),
    (["had been forced to use a ‘", "bureau de passage", "’ (transit office)."], "had been forced to use a ‘bureau de passage’ (transit office)."),
    (["The concept of", "‘sale of goods", "’ referred to in Article 1"], "The concept of ‘sale of goods’ referred to in Article 1"),
    (["to audit the accounts", "de novo", "in order to verify", "ex post", "."], "to audit the accounts de novo in order to verify ex post."),
    (["(see", "Alfa", ", paragraph", "74 and the case-law cited)"], "(see Alfa, paragraph 74 and the case-law cited)"),
    (["First plea, alleging infringement of Article 7", "(1)(b) of the Regulation"], "First plea, alleging infringement of Article 7(1)(b) of the Regulation"),
    (["infringement of Article 4", "(1) and (2) of the Annex"], "infringement of Article 4(1) and (2) of the Annex"),
])
def test_a_sentence_broken_at_words_in_italics_is_put_together(lines, shown):
    assert _flow(lines) == shown


@pytest.mark.parametrize("lines", [
    ["claims that the Court should:", "– annul the decision; and", "– order the Office to pay the costs."],
    ["in accordance with that Regulation, or", "(b) under other legislation; or", "(c) in all other cases,", "2. in one of the hospitals"],
    ["Article 1 provides:", "‘Lemons shall be yellow.", "2. They shall be sour.’"],
    ["The sign is the following:", "LEMON", "12 yellow", "40 sour"],
    ["Article 7", "(1) Lemons shall be yellow."],
    ["Perception of the marks applied for", "General comments"],
    ["Alfa bears the costs.", "Gamma", "Delta", "Delivered in open court"],
])
def test_items_and_names_keep_their_own_lines(lines):
    assert _flow(lines) == "  \n".join(lines)


def test_broken_lines_are_put_together_in_paragraphs_and_in_the_operative_part():
    text = _NEW.replace("Alfa asks the Court to set aside the judgment.", "Alfa asks the Court to set aside the judgment in\n \n  Lemon\n \n , T\n \n ‑\n \n 912/13.")
    text = text.replace("Dismisses the appeal;", "Joins Cases C\n \n ‑\n \n 912/15 P and C\n \n ‑\n \n 913/15 P;")
    r = _read(text, ["C-912/15 P"], "2016-11-08")
    assert "\n\n1. By its appeal, Alfa asks the Court to set aside the judgment in Lemon, T-912/13.\n\n2. " in r.body
    assert r.operative == "1. Joins Cases C-912/15 P and C-913/15 P; 2. Orders Alfa GmbH to pay the costs."


# ── The operative part, however it begins ─────────────────────────────────────

def _summary_with(operative):
    return _PUBLISHED_AS_SUMMARY[:_PUBLISHED_AS_SUMMARY.index("Operative part")] + operative


@pytest.mark.parametrize("operative,decided", [
    ("Operative part\nBy failing to act, Alfa has failed to fulfil its obligations.\nAlfa is ordered to pay the costs.",
     "By failing to act, Alfa has failed to fulfil its obligations. Alfa is ordered to pay the costs."),
    ("Operative part:\nThe Court:\n\n1.\n\nDismisses the action;", "1. Dismisses the action;"),
    ("Operative part\nThe Court\n\n1.\n\nDismisses the action;", "1. Dismisses the action;"),
])
def test_operative_part_of_a_summary(operative, decided):
    r = _read(_summary_with(operative), ["T-912/09"], "2011-09-09")
    assert (r.operative, r.operative_missing) == (decided, False) and "\n\n## Operative part\n\n" in r.body


@pytest.mark.parametrize("ending,decided", [
    ("the Court (Grand Chamber) holds:\n\nArticle 1 covers lemons.", "Article 1 covers lemons."),
    ("the Court (Grand Chamber) rules: Article 1 covers lemons.", "Article 1 covers lemons."),
    ("THE COURT\n\nHEREBY DECLARES THIS CASE ADMISSIBLE AND\n\nRULES THAT LEMONS ARE YELLOW.", "THIS CASE ADMISSIBLE AND RULES THAT LEMONS ARE YELLOW."),
    ("the Court (Grand Chamber) hereby rules:\n\n‘Signature’ of an application is a concept of EU law.", "‘Signature’ of an application is a concept of EU law."),
])
def test_other_words_around_the_decision(ending, decided):
    text = _NEW[:_NEW.index("the Court (Grand Chamber) hereby:")] + ending + "\n\n[Signatures]\n"
    r = _read(text, ["C-912/15 P"], "2016-11-08")
    assert (r.operative, r.operative_missing) == (decided, False)


def test_a_judgment_too_short_to_have_numbers_has_an_operative_part():
    text = "JUDGMENT OF THE COURT (Second Chamber)\n24 January 1991\xa0(\n*1\n)\nIn Case C-912/89,\nREFERENCE to the Court\nTHE COURT (Second Chamber)\nin answer to the question, hereby rules:\n\n(1)\n\nLemons are yellow.\n\nLanguage of the case: French."
    r = _read(text, ["C-912/89"], "1991-01-24")
    assert r.operative == "1. Lemons are yellow." and "## Operative part" in r.body


def test_the_court_on_a_line_of_its_own_before_hereby():
    text = _OLD[:_OLD.rindex("\nOperative part\n")] + "\nOperative part\nON THOSE GROUNDS,  THE COURT  HEREBY :  1 . DISMISSES THE APPLICATION ;  2 . ORDERS ALFA TO PAY THE COSTS .  "
    assert _read(text, ["912/79"], "1980-04-05").operative == "1. DISMISSES THE APPLICATION; 2. ORDERS ALFA TO PAY THE COSTS."
