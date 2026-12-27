# Stjórnartíðindi, B-deild: reglugerðir og reglur 1930–2000

Samþykkt af notanda 26.12.2026: fyrst þrír árgangar til prufu (1935, 1962 og 1989) og síðan öll árin 1930–2000.

## Hvers vegna

Reglugerðasafnið nær til þess sem reglugerd.is hefur á textaformi. Frá 1930–2000 vantar um 7.300 reglugerðir; dómar og úrskurðir vitna í um 700 þeirra. Bindin eru í möppu notandans, `Lausnir_Data/Urlausnir/Stjórnartíðindi/B-deild` (aðeins lesin).

## Hvað fer inn

- Reglugerðir, breytingarreglugerðir og reglur, í heimildina `reglugerdir` með skammstöfuninni „Rg.“.
- **Sleppt:** gjaldskrám, samþykktum, auglýsingum, skipulagsskrám og reikningum. Reglugerð sem aðeins breytir gjaldskrá („Reglugerð um breytingu á gjaldskrá fyrir hafnarsjóð …“, um 900 frá 1975–1984) telst gjaldskrá.
- Það sem við eigum þegar heldur sínum texta, en fær skannaðar síður bindisins (`raw["scan"]`) og rétta dagsetningu ef sú gamla var tilbúin.

## Leiðir sem voru skoðaðar

1. **Í reglugerðasafnið** — valið: eitt númer, eitt skjal; tengslin við lög og aðrar reglugerðir verða til af sjálfu sér.
2. Sérstök heimild eins og A-deildin („Stjtíð. B“) — sama reglugerð gæti þá verið til tvisvar.

## Högun

- `scripts/read_bdeild.py` les bindin og skrifar eina JSON-skrá á reglugerð í `raw/reglugerdir/bdeild/`. `scripts/import_reglugerdir.py` les þær með öðru hrágagni, svo vikulega uppfærslan heldur þeim.
- `text_status = 'original'`. `in_force` er NULL þegar reglugerd.is þekkir ekki reglugerðina; annars ræður listinn yfir gildandi reglugerðir. Þær með NULL eru faldar í venjulegri leit eins og A-deildin en finnast eftir númeri.
- **Númerið er borið við skrá reglugerd.is.** Beri reglugerðin þar annað heiti er hún ekki skrifuð, heldur talin upp í `cache/stjornartidindi/skipped-b-*.json`. Leiðréttingar í höndum fara í `scripts/bdeild_corrections.json`.

## Lesturinn

- Þar sem Tesseract hefur lesið bindið (1930–1944) er efnisyfirlitið tekið úr báðum lestrunum (`agree`), því hvor tapar línum sem hinn hefur.
- **`tidy`:** ársreikningar, verðlagsskrár og listar yfir útkomin lög standa ekki í yfirlitinu og lentu í texta reglugerðarinnar á undan. Skorið er við undirskriftina þegar slíkt tekur við; viðaukar og fylgiskjöl haldast. Fyrirsögn sem lenti hjá skjalinu á undan fer til síns skjals.
- **Dagsetningin** stendur á þremur stöðum: í yfirliti, á spássíu og við undirskrift. Séu tveir þeir síðari sammála gegn yfirlitinu ráða þeir.

## Rangar dagsetningar

reglugerd.is setur 30. júní, eða einhvern fyrstu daga júlí, þar sem dagsetning er óþekkt. Um 160 reglugerðir bera auk þess daginn sem færslunni var breytt (2010, 2012) eða ekkert ártal (0008). Þetta víkur fyrir undirskriftardeginum (`made_up_date`), nema reglugerðin nefni daginn sjálf. Sama gildir um undirritunardag API-sins þegar hann er tilbúinn (521/1998). Þetta gildir aðeins þar sem bindið hefur verið lesið. Fyrri dagsetningar eru í `Lausnir_Data/snapshots/reglugerdir_fyrir_bdeild_2026-12-26.csv`.

## Númerin

Lesarinn setur stundum númeri of hátt á skjal: þegar númerið við fyrirsögnina les ekki og næsta síða byrjar á skjali sem vantar í yfirlitið, tekur hann númerið úr haus næstu síðu. Öll númer voru því borin við síðurnar 26.12.2026: 8.191 stemmdi við númerið á spássíunni, 986 voru lesin aftur í hærri upplausn og hin borin við mynd af síðunni. Rétt númer og staður standa í `scripts/bdeild_corrections.json` (`at`, og `title` þar sem heiti yfirlitsins átti við annað skjal).

Þar sem síðan sjálf er með prentvillu ræður röðin í bindinu: 309/1973, 193/1969, 65/1985, 294/1964 og 115/1968.

## Það sem vantar

- **Bindið 1982, 2. hluti:** um 100 reglugerðir.
- Auðar síður í skönnuninni: 444–446/1981, 235–236/1999 og hluti 129/1994.
- Reglugerðir sem eru prentaðar inni í auglýsingu teljast til hennar, t.d. 83/1934, 112/1954, 415/1975 og 251/1999.
- „310 A/1980“ um bensíngjald: númerið rúmast ekki í kerfinu.
- Töflur sem eru prentaðar á hlið í EES-viðaukum lesast illa.
