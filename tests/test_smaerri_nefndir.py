"""Reading rulings of the smaller bodies from urlausnir.is. All names and numbers are invented."""
from datetime import date

import pytest

from engine.processors.smaerri_nefndir import READERS, ministry_source, synthetic_number, web


def _read(body, raw, **row):
    base = {"merkimidi_id": 1, "dagsetning": "2005-01-28", "malsnr": ["8/2005"], "tegund": "úrskurður"}
    return READERS[body](base | row, raw)


# ── web pages ──

def test_a_web_page_becomes_paragraphs_without_its_furniture():
    raw = "\n\n   I.\n  \n\n   Með bréfi fór A, fram á endurgreiðslu\naðflutningsgjalda.\n\n   Ú R S\nK U\nR Ð U R\n\n    Til baka\n  \n"
    assert web(raw) == ["I.", "Með bréfi fór A, fram á endurgreiðslu aðflutningsgjalda.", "ÚRSKURÐUR"]


# ── Tollstjóri ──

TOLL = """


  Úrskurðir tollgæslustjóra
 

   Úrskurður nr. 8/2005
  

   Endurgreiðsla vegna gallaðrar vöru
  

    28.7.2005
   

   Reifun
  

    A kærði synjun. Fallist var á kröfuna.
   

   Málsatvik
  

   Með bréfi fór A fram á endurgreiðslu, sbr. 3. gr. reglugerðar nr. 760/2000.

    Til baka
"""


def test_customs_the_date_on_the_page_stands_not_the_listed_one():
    r = _read("tollstjori", TOLL)
    assert (r.number, r.day, r.kind, r.problem) == ("8/2005", date(2005, 7, 28), "Úrskurður", None)
    assert r.summary == "Endurgreiðsla vegna gallaðrar vöru. A kærði synjun. Fallist var á kröfuna."
    assert r.text.startswith("Endurgreiðsla vegna gallaðrar vöru\n\n## Reifun\n\nA kærði") and "Til baka" not in r.text and "tollgæslustjóra" not in r.text


def test_customs_without_an_abstract_the_title_is_the_summary():
    r = _read("tollstjori", TOLL.replace("   Reifun\n", "").replace("    A kærði synjun. Fallist var á kröfuna.\n", ""))
    assert r.summary == "Endurgreiðsla vegna gallaðrar vöru."


# ── Ríkistollanefnd ──

RTN = """
 
Úrskurður nr. 8/2012  
 
Endurupptaka úrskurðar nr. 8/2010. Ríkistollanefnd felldi úrskurðinn úr gildi og 
fellst á kröfu kæranda.  
 
Með bréfi mótteknu 15. ágúst s.l. fer L., fyrir hönd A. fram á að nefndin taki upp úrskurð 
frá 30. desember 2010. 
1 
 
Ríkistollanefnd kveður upp svofelldan 
Ú R S K U R Ð 
Hinn kærði úrskurður er felldur úr gildi. 
"""


@pytest.mark.parametrize("listed", [None, "None"])
def test_the_customs_board_a_date_nobody_states_is_not_invented(listed):
    r = _read("rikistollanefnd", RTN, dagsetning=listed, malsnr=["8/2012"])
    assert r.number == "8/2012" and r.day is None and r.problem == "Dagsetning kemur hvergi fram í úrskurðinum"
    assert r.summary.startswith("Endurupptaka úrskurðar nr. 8/2010.") and r.summary.endswith("kröfu kæranda.")
    assert "\n1\n" not in r.text and "ÚRSKURÐ" in r.text


def test_the_customs_board_a_date_beside_the_place_is_the_ruling_s():
    r = _read("rikistollanefnd", "\n1 \n\nReykjavík 14. október 2013 \n\nÚrskurður nr. 1/2012. \n\nKæruefni: Kærður er úrskurður. \n\nMeð bréfi kærði A.", dagsetning=None, malsnr=["1/2012"])
    assert r.day == date(2013, 10, 14) and r.problem is None and r.summary == "Kærður er úrskurður."


# ── Nefnd um eftirlit með lögreglu ──

NEL = """
NEFND UM EFTIRLIT MEÐ LÖGREGLU 
Borgartún 29, 105 Reykjavík  
Sími: 545 8800. Bréfasími: 545 8051 
Netfang: nel@nel.is 
Tilv.: 22090003 
 
1 
 
Ákvörðun nr. 30/2024  
Þann 24. maí 2024 kom nefnd um eftirlit með lögreglu saman til fundar og tók eftirfarandi 
ákvörðun nr. 30/2024. 
 
Málsatvik  
Nefndinni barst erindi frá A. 
 
Niðurstaða 
 
Ekki er tilefni til að aðhafast frekar vegna erindisins. 
 
Reykjavík, 24. maí 2024  
 
Jóna Jónsdóttir  
formaður  
"""


def test_police_oversight_the_letterhead_goes_and_the_conclusion_is_the_summary():
    r = _read("nefnd_eftirlit_logreglu", NEL, dagsetning="2024-05-24", malsnr=None, akvordunarnr=["30/2024"], tegund="ákvörðun")
    assert (r.number, r.day, r.kind) == ("30/2024", date(2024, 5, 24), "Ákvörðun")
    assert r.summary == "Niðurstaða: Ekki er tilefni til að aðhafast frekar vegna erindisins."
    assert r.text.startswith("Ákvörðun nr. 30/2024") and "Sími" not in r.text and "## Málsatvik" in r.text and "## Niðurstaða" in r.text
    assert r.extra == {"reference": "22090003"}


# ── Óbyggðanefnd ──

OBN = """
ÚRSKURÐUR
ÓBYGGÐANEFNDAR
Mál nr. 2/2003
Efrisveit ásamt Fremriafrétti 
10. desember 2004


EFNISYFIRLIT
1. ÚRLAUSNAREFNI, SKIPAN OG AÐILD . . . . . . . . . . . . . . . . 149
2. MÁLSMEÐFERÐ  . . . . . . . . . . . . . . . . . . . . . . . . . . 149

1. ÚRLAUSNAREFNI, SKIPAN OG AÐILD
Föstudaginn 10. desember 2004 er tekið fyrir mál nr. 2/2003.
"""


def test_the_wasteland_commission_the_area_is_the_subject():
    r = _read("obyggdanefnd", OBN, dagsetning="2004-12-10", malsnr=["2/2003"], vefid2="Óbyggðanefnd-2-2003")
    assert (r.number, r.day, r.kind, r.summary) == ("2/2003", date(2004, 12, 10), "Úrskurður", "Efrisveit ásamt Fremriafrétti.")
    assert "1. ÚRLAUSNAREFNI, SKIPAN OG AÐILD … 149" in r.text
    assert "\n\n## 1. ÚRLAUSNAREFNI, SKIPAN OG AÐILD\n\nFöstudaginn" in r.text


@pytest.mark.parametrize(("ident", "kind", "part"), [("Óbyggðanefnd-1-2014-Viðauki2", "Úrskurður", "Viðauki 2"), ("Óbyggðanefnd-3-2020-Viðauki", "Úrskurður", "Viðauki"),
                                                     ("Óbyggðanefnd-5-2003-Bókun", "Bókun", None), ("Óbyggðanefnd-1-2023-Málsmeðferð", "Úrskurður", None)])
def test_the_wasteland_commission_annexes_and_minutes(ident, kind, part):
    r = _read("obyggdanefnd", OBN, vefid2=ident, malsnr=["1/2014"])
    assert r.kind == kind and r.number == ("1/2014 (viðauki 2)" if part == "Viðauki 2" else "1/2014 (viðauki)" if part else "1/2014")


def test_the_wasteland_commission_joined_cases():
    assert _read("obyggdanefnd", OBN, malsnr=["3/2004", "4/2004"], vefid2="Óbyggðanefnd-3og4-2004").number == "3/2004 og 4/2004"


# ── Nefnd um dómarastörf ──

def test_the_committee_on_judges():
    raw = "\n  Álit nefndar um dómarastörf 12. maí 2011\n\n  í máli nr. 1/2011\n\n  Kvörtun A lögmanns\n\n  IV\n \n   Niðurstaða\n\n  Kvörtun A er vísað frá.\n\n  Jóna Jónsdóttir\n\n"
    r = _read("nefnd_domarastorf", raw, dagsetning="2011-05-12", malsnr=["1/2011"], tegund="álit")
    assert (r.number, r.kind, r.summary) == ("1/2011", "Álit", "Kvörtun A lögmanns. Niðurstaða: Kvörtun A er vísað frá.")


def test_the_committee_on_judges_a_short_decision():
    raw = "\n    Mál nr. 2/2025\n   \n    Afgreitt\n   \n    15. janúar 2025.\n\n   Nefndina skipuðu A formaður, B og C.\n  \n\n   Kvörtun féll ekki undir valdsvið. Erindinu var vísað frá.\n"
    r = _read("nefnd_domarastorf", raw, dagsetning="2025-01-15", malsnr=["2/2025"], tegund="ákvörðun")
    assert r.summary == "Kvörtun féll ekki undir valdsvið. Erindinu var vísað frá."


# ── Endurskoðendaráð ──

def test_the_auditors_council_has_no_numbers():
    raw = "\nEndurskoðendaráð \n____________ \nEndurskoðendaráð \nBorgartúni 26 \n105 Reykjavík \n\nReykjavík, 15. janúar 2021. \n\nEfni: Ákvörðun um veitingu áminningar og niðurfellingu löggildingar  til \nendurskoðunarstarfa, skv. 2. mgr. 48. gr. laga nr. 94/2019 \nEndurskoðendaráð vísar til bréfs ráðsins. "
    r = _read("endurskodendarad", raw, dagsetning="2021-01-15", malsnr=None, tegund="ákvörðun")
    assert r.number is None and r.kind == "Ákvörðun"
    assert r.summary == "Ákvörðun um veitingu áminningar og niðurfellingu löggildingar til endurskoðunarstarfa, skv. 2. mgr. 48. gr. laga nr. 94/2019."
    assert r.text.startswith("Reykjavík, 15. janúar 2021.")


def test_a_ruling_without_a_number_is_named_by_its_date():
    taken = set()
    assert [synthetic_number("ESR", date(2016, 4, 13), taken) for _ in range(3)] == ["ESR-2016-04-13", "ESR-2016-04-13-b", "ESR-2016-04-13-c"]


# ── Reikningsskila- og upplýsinganefnd ──

def test_the_accounting_committee_states_only_the_month():
    r = _read("reikningsskilanefnd", "\nReikningsskila- og upplýsinganefnd \n\nÁlit 2/2012  \nÁgúst  2012  \n\nSamþykkt viðauka við \nfjárhagsáætlun sveitarfélaga \n\no-O-o \n\nForsaga ", dagsetning=None, malsnr=None, akvordunarnr=["2/2012"], tegund="álit")
    assert (r.number, r.day, r.kind, r.summary) == ("2/2012", date(2012, 8, 1), "Álit", "Samþykkt viðauka við fjárhagsáætlun sveitarfélaga.")
    assert r.problem == "Aðeins mánuður er tilgreindur í álitinu (ágúst 2012)"


# ── ministries ──

def test_a_ministry_ruling_goes_where_its_address_says():
    url = "https://www.stjornarradid.is/gogn/urskurdir-og-alit-/stakur-urskurdur/?newsid=x&cname=Úrskurðir%20um%20sjávarútveg%20og%20fiskeldi"
    assert ministry_source({"html_slod": url}, "") == "sjavarutv"
    assert ministry_source({"html_slod": url.split("cname")[0] + "cname=Úrskurðir%20á%20málefnasviði%20sveitarfélaga"}, "") == "innvida"
    assert ministry_source({"html_slod": url.split("cname")[0] + "cname="}, "ákvörðunar ársreikningaskrár") == "vidskiptamal"
    assert ministry_source({"html_slod": url.split("cname")[0] + "cname="}, "sbr. 12. gr. laga nr.\n85/2007 um veitingastaði") == "ferdathjod"
    assert ministry_source({"html_slod": url.split("cname")[0] + "cname="}, "um eitthvað annað") is None


def test_the_day_a_ruling_was_put_on_the_web_is_not_its_date():
    r = _read("raduneyti", "\n Ráðuneytið hefur kveðið upp svohljóðandi:\n\n Úrskurðarorð\n\n Staðfest.\n", dagsetning="2018-07-03", malsnr=["4/2013"])
    assert r.day is None and r.problem == "Dagsetning kemur hvergi fram í úrskurðinum"


def test_a_ministry_ruling():
    raw = "\n   Stjórnsýslukæra\n\n Ráðuneytið vísar til kæru A.\n\n  Úrskurðarorð\n\n   Ákvörðun Fiskistofu er staðfest.\n\n"
    r = _read("raduneyti", raw, dagsetning="2013-01-08", malsnr=None, adgreiningarheiti="A ehf., kærir ákvörðun Fiskistofu")
    assert (r.number, r.day) == (None, date(2013, 1, 8))
    assert r.summary == "A ehf., kærir ákvörðun Fiskistofu. Úrskurðarorð: Ákvörðun Fiskistofu er staðfest."
    assert r.text.startswith("## Stjórnsýslukæra\n\nRáðuneytið")


# ── EFTA orders ──

def test_an_order_of_the_efta_court():
    raw = "\n1- ORDER OF THE PRESIDENT \n11 September 2018 \n \n(Denial of request for accelerated \nprocedure) \n \nIn Case E-2/18, \nREQUEST to the Court \n2 \n \nLuxembourg, 11 September 2018. "
    r = _read("efta", raw, dagsetning="2018-09-11", malsnr=["E-2/18"], tegund="fyrirmæli forseta")
    assert (r.number, r.day, r.summary) == ("E-2/18", date(2018, 9, 11), "Denial of request for accelerated procedure.")
    assert r.text.startswith("ORDER OF THE PRESIDENT")


# ── What the first run over the real texts showed ──

def test_the_customs_board_marks_its_topics():
    r = _read("rikistollanefnd", "\nÚrskurður nr. 8/2002. \n\n•      Endurákvörðun \n• Tollverð \n\nKærður er úrskurður tollstjóra. Nefndin staðfesti hann. \n\nLög nr. 55/1987: 13. tl. 6. gr.\n\nMeð bréfi kærði A.", malsnr=["8/2002"], dagsetning=None)
    assert r.keywords == ["Endurákvörðun", "Tollverð"] and r.summary == "Kærður er úrskurður tollstjóra. Nefndin staðfesti hann."


def test_police_oversight_a_text_that_breaks_off_is_flagged():
    r = _read("nefnd_eftirlit_logreglu", NEL.split("Niðurstaða")[0], dagsetning="2024-05-24", malsnr=None, akvordunarnr=["30/2024"], tegund="ákvörðun")
    assert r.summary is None and r.incomplete == "Niðurstaða nefndarinnar er ekki í textanum"
    assert _read("nefnd_eftirlit_logreglu", NEL, dagsetning="2024-05-24", malsnr=None, akvordunarnr=["30/2024"]).incomplete is None


def test_the_wasteland_commission_older_headings_and_minutes():
    old = OBN.replace("Mál nr. 2/2003\nEfrisveit ásamt Fremriafrétti", "mál nr. 1/2000\nfyrrum Efrisveit\nog efstu jarðir")
    assert _read("obyggdanefnd", old, malsnr=["1/2000"]).summary == "Fyrrum Efrisveit og efstu jarðir."
    raw = "Bókun óbyggðanefndar um breytt úrskurðarorð (að því er varðar Fjall)\ní máli nr. 5/2003, Efrisveit,\nvið endurupptöku málsins 6. september 2005.\n\nÚrskurðarorðin verða svohljóðandi:"
    assert _read("obyggdanefnd", raw, vefid2="Óbyggðanefnd-5-2003-Bókun", malsnr=["5/2003"]).summary == (
        "Bókun óbyggðanefndar um breytt úrskurðarorð (að því er varðar Fjall) í máli nr. 5/2003, Efrisveit, við endurupptöku málsins 6. september 2005.")
    assert _read("obyggdanefnd", "ÚRSKURÐUR\nÓBYGGÐANEFNDAR\nMál nr. S-1/2011\n20. júní 2014\n", malsnr=["S-1/2011"]).summary is None


@pytest.mark.parametrize(("raw", "day", "subject"), [
    ("\nReikningsskila- og upplýsinganefnd sveitarfélaga\n\nÁlit 1/2007\nNóv. 2007\nEignarhlutur sveitarfélaga í\nLánasjóði ohf.\n\nForsaga", date(2007, 11, 1), "Eignarhlutur sveitarfélaga í Lánasjóði ohf."),
    ("\nReikningsskila- og upplýsinganefnd sveitarfélaga Reikningsskil samstæðu X. Álit í máli nr. 1/2020 Október 2020\n\nI. Málavextir\n\nB", date(2020, 10, 1), "Reikningsskil samstæðu X.")])
def test_the_accounting_committee_other_covers(raw, day, subject):
    r = _read("reikningsskilanefnd", raw, dagsetning=None, malsnr=None, akvordunarnr=["1/2007"], tegund="álit")
    assert (r.day, r.summary) == (day, subject)


def test_the_committee_on_judges_a_complaint_not_taken_up():
    raw = "\n Ákvörðun um að kvörtun verði ekki tekin til meðferðar\n\n Mál nr. 5/2014\n\n Álitsbeiðandi A.\n\n Nefnd um dómarastörf hefur fjallað um kvörtun þína.\n"
    assert _read("nefnd_domarastorf", raw, malsnr=["5/2014"]).summary == "Ákvörðun um að kvörtun verði ekki tekin til meðferðar."


def test_the_auditors_council_the_subject_ends_where_the_letter_begins():
    raw = "Reykjavík, 3. desember 2019.\n\nEfni: Rökstutt álit um áminningu samkvæmt 2. mgr. 17. gr. laga nr.\n79/2008 um endurskoðendur\nVegna athugasemda sem ráðið gerði við störf yðar."
    assert _read("endurskodendarad", raw, malsnr=None, tegund="álit").summary == "Rökstutt álit um áminningu samkvæmt 2. mgr. 17. gr. laga nr. 79/2008 um endurskoðendur."


def test_leftovers_of_headers_and_signatures():
    r = _read("rikistollanefnd", "\nÚRSKURÐUR NR. 6/2011 \n\nKærandi: Ö \n\nKæruefni: Kærður er úrskurður um EUR 1 skírteini. \n\nMeð bréfi kærði A.", dagsetning=None, malsnr=["6/2011"])
    assert r.summary == "Kærður er úrskurður um EUR 1 skírteini."
    r = _read("nefnd_eftirlit_logreglu", NEL.replace("Reykjavík, 24. maí 2024", "Reykjavik,24. maí 2024 Þ ð FÁ"), akvordunarnr=["30/2024"])
    assert r.summary == "Niðurstaða: Ekki er tilefni til að aðhafast frekar vegna erindisins."
    r = _read("nefnd_domarastorf", "\n Mál nr. 5/2024\n\n Afgreitt 19. apríl 2024.\n\n Kvartað var yfir starfsháttum. Erindinu var vísað frá.\n")
    assert r.summary == "Kvartað var yfir starfsháttum. Erindinu var vísað frá."
    r = _read("reikningsskilanefnd", "\nReikningsskila- og upplýsinganefnd\nÁlit 1/2018\nMars 2018\n\nReikningsskila- og upplýsinganefnd Álit 1/2018\n\nMeðferð byggðasamlaga\n\nForsaga", dagsetning=None, akvordunarnr=["1/2018"])
    assert r.summary == "Meðferð byggðasamlaga."


def test_the_estate_agents_committee():
    raw = "\nEftirlitsnefnd fasteignasala \nHöfðabakki 9 • 110 Reykjavík \nReykjavík, 5. janúar 2021. \n\nEfni: Afgreiðsla í tengslum við sölu á fasteign að [X] Mál nr. K-\n010-20. \nA. Inngangur. \nÍ 4. mgr."
    r = _read("enf", raw, dagsetning="2021-01-05", malsnr=["K-010-20"], tegund="álit")
    assert (r.number, r.kind, r.summary) == ("K-010-20", "Álit", "Afgreiðsla í tengslum við sölu á fasteign að [X].") and r.text.startswith("Reykjavík, 5. janúar 2021.")


def test_scribbles_after_a_scanned_conclusion_are_not_part_of_it():
    from engine.processors.smaerri_nefndir import unscribbled
    end = "Niðurstaða: Nefnd um eftirlit með lögreglu telur ekki tilefni til að aðhafast frekar vegna erindis"
    for scribble in ("", " E——", " |", " aði", " formaður , p VERð Jón Jónsson Anna I. Önnudóttir"):
        assert unscribbled(end + scribble) == end + "."
    sent = "Niðurstaða: Erindið er sent embættinu til þóknanlegrar meðferðar."
    assert unscribbled(sent + " hnndhna Jón Jónsson Anna 1. Önnudóttir") == sent
    for whole in (sent, end + ". Nefndin telur tilefni til að senda erindi A áfram.", end + " A. Málinu er vísað frá.", "Niðurstaða: Vísað er til 35. gr. a lögreglulaga.",
                  "Niðurstaða: Kvörtuninni er vísað frá. Ekki tilefni til að aðhafast frekar vegna erindisins."):
        assert unscribbled(whole) == whole
