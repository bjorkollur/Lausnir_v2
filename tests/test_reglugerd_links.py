"""Links between regulations and to the acts they are made under."""
from engine.processors.reglugerd_links import authority_acts, both_ways, regulation_edges


def test_edges_from_api_history_effects_and_old_site():
    raw = {
        "api": {"history": [{"name": "0034/2020", "effect": "amend"}, {"name": "1010/2022", "effect": "repeal"}],
                "effects": [{"name": "0033/1995", "effect": "repeal"}, {"name": "0001/2019", "effect": "amend"}]},
        "eplica": {"rinfo": {"amended_by": ["264/1993"], "base": ["214/1973"], "repealed_by": ["491/1996"],
                             "unparsed": ["365/1998V2"]}},
        "amended_by": ["34/2020"],
    }
    assert regulation_edges("1227/2019", raw) == {
        ("34/2020", "1227/2019", "amends"),
        ("1010/2022", "1227/2019", "repeals"),
        ("1227/2019", "33/1995", "repeals"),
        ("1227/2019", "1/2019", "amends"),
        ("264/1993", "1227/2019", "amends"),
        ("1227/2019", "214/1973", "amends"),
        ("491/1996", "1227/2019", "repeals"),
    }


def test_both_ways_adds_inverse():
    assert both_ways({("34/2020", "1227/2019", "amends")}) == {
        ("34/2020", "1227/2019", "amends"), ("1227/2019", "34/2020", "amended_by")}


def test_authority_acts():
    assert authority_acts("8. gr.\nReglugerð þessi er sett með stoð í 6. gr. laga nr. 71/2008, "
                          "sbr. reglugerð nr. 540/2020, og öðlast gildi 1. júlí.") == ["71/2008"]
    assert authority_acts("Reglugerð þessi, sem sett er samkvæmt lögum nr. 18 22. apríl 1959, "
                          "með síðari breytingum, öðlast gildi 1. janúar 2006.") == ["18/1959"]
    assert authority_acts("Reglugerð þessi sem samþykkt er af bæjarstjórn er hér með staðfest samkvæmt "
                          "orkulögum nr. 58 frá 29. apríl 1967 til að öðlast gildi.") == ["58/1967"]
    assert authority_acts("Reglugerð þessi, sem sett er með heimild 47. gr. laga um húsnæðismál, nr. 44/1998, "
                          "tekur þegar gildi.") == ["44/1998"]
    assert authority_acts("Reglugerð þessi er sett með stoð í lögum nr. 22/1994 og lögum nr. 96/1997.") == [
        "22/1994", "96/1997"]


def test_authority_ignores_eu_acts_and_other_sentences():
    assert authority_acts("Reglugerð þessi er sett til innleiðingar á reglugerð (ESB) nr. 2018/848.") == []
    assert authority_acts("Brot gegn reglugerð þessari varða viðurlögum samkvæmt lögum nr. 79/1997.") == []
