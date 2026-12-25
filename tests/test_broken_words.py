"""Words a PDF broke with a stray space are put together again, and nothing else is touched."""
import pytest

from engine.processors.broken_words import mend


@pytest.mark.parametrize("broken, whole", [
    ("hann ha fi ekið bifreið sinni", "hann hafi ekið bifreið sinni"),
    ("Tilkynnin g M þykir ekki skipta máli", "Tilkynning M þykir ekki skipta máli"),
    ("ekki er sýnt fram á va nrækslu af hálfu K", "ekki er sýnt fram á vanrækslu af hálfu K"),
    ("Með tjónstilkynningu ti l V", "Með tjónstilkynningu til V"),
    ("að skemmta s ér með vinnufélögum", "að skemmta sér með vinnufélögum"),
    ("um kl. þr jú um nóttina", "um kl. þrjú um nóttina"),
    ("við a ðstæður sem þessar", "við aðstæður sem þessar"),               # not "viða ðstæður"
    ("ábyrgðartryggin gu hjá félaginu.", "ábyrgðartryggingu hjá félaginu."),
    ("Kröfum sóknaraði la, M, er hafnað", "Kröfum sóknaraðila, M, er hafnað"),
    ("svohljóðandi ú r s k u r ð u r :", "svohljóðandi úrskurður :"),
    ("Ú r s k u r ð a r o r ð:", "Úrskurðarorð:"),
    ("Mál nr. 177/199 9", "Mál nr. 177/1999"),
    ("Mál nr.  165/1 999", "Mál nr.  165/1999"),
    ("umferðarslyss þ. 31.1 0.1995.", "umferðarslyss þ. 31.10.1995."),
    ("á Djúpvegi þann 17.8.1 998.", "á Djúpvegi þann 17.8.1998."),
    ("gegn fjármálafyri r tæki n u F", "gegn fjármálafyrirtækinu F"),
    ("sb r. 2. m gr. 5. g r. laga", "sbr. 2. mgr. 5. gr. laga"),
])
def test_broken_words_are_joined(broken, whole):
    assert mend(broken)[0] == whole
    assert mend(broken)[1] >= 1


@pytest.mark.parametrize("text", [
    "M á ekki rétt á bótum úr ábyrgðartryggingu K hjá V.",
    "M ók bifreið sinni og B er ökumaður, en V á í viðræðum við A um bætur.",
    "sbr. 2. mgr. 124. gr. l. nr. 30/2004 og skv. 3. tölul. sömu gr.",
    "Rúnar Guðmundsson hdl.   Valgeir Pálsson hrl.",
    "1. Málskot móttekið þ. 8.1.1999. 2. Bréf dags. 13.10. og 7.12. 1998",
    "ágreiningur um after the event legal expenses insurance",
    "Fyrirliggjandi gögn upplýsaum aðdraganda máls þessa.",                # two known halves glued is not our error
    "kl. 16 30 metra frá, 5 000 kr. og 1 000 000 kr.",
    "Limited hafi verið óeðlilega lengi að og Milan skyldi vera raunverulegt",   # any scrap + "-legur" is no word
    "við a.m.k. tvö tilvik, þar m.a. það sem greinir í lið a. hér að framan",
    "12.\n\n1 234",                                                         # no words at all
    "lína endar á ha\nfi í næstu línu",                                    # never across a line break
    "með 1,33 g af kókaíni, 2 l af vökva og 50 g af próteini, 3 m á breidd",    # a unit of measure is not half a word
    "fjallið er 835 m á hæð, 1736 m á hæð, 2,5 m á milli, 9,8 m á sekúndu, 25 m áður en og 1 m inni á vegi",
])
def test_whole_text_is_left_alone(text):
    assert mend(text) == (text, 0)


def test_the_words_are_counted():
    assert mend("hann ha fi ekið og se m fyrr greinir") == ("hann hafi ekið og sem fyrr greinir", 2)


def test_a_letter_after_a_number_is_a_unit_only_before_a_whole_word():
    assert mend("hinn 5 m aí og 7 j úní")[0] == "hinn 5 maí og 7 júní"


@pytest.mark.parametrize("broken, whole", [
    ("Árið 1736 g af amtmaður út", "Árið 1736 gaf amtmaður út"),                  # a year is not a weight
    ("hinn 1. maí 1999 g erði hann", "hinn 1. maí 1999 gerði hann"),
    ("frá 1840 m á sjá og sinna 563 m á segja", "frá 1840 má sjá og sinna 563 má segja"),
    ("1 l ítra af mjólk og 30 l ítrum", "1 lítra af mjólk og 30 lítrum"),         # "ítra" is a word too
])
def test_a_number_does_not_make_a_unit_of_every_letter(broken, whole):
    assert mend(broken)[0] == whole
