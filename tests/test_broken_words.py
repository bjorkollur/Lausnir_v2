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
    "lína endar á ha\nfi í næstu línu",                                    # never across a line break
])
def test_whole_text_is_left_alone(text):
    assert mend(text) == (text, 0)


def test_the_words_are_counted():
    assert mend("hann ha fi ekið og se m fyrr greinir") == ("hann hafi ekið og sem fyrr greinir", 2)
