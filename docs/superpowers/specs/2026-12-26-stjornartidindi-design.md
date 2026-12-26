# Stjórnartíðindi, A-deild: lög eins og þau voru birt

> **Breytt 26.12.2026:** árin frá 1930 til dagsins í dag fara inn, og að auki 14/1905, 41/1919 og 39/1922, sem dómar vitna enn í. Notandinn ákvað að sleppa öðru frá 1874–1929, því fá gildandi lög eru svo gömul og þau eru öll í lagasafninu.

Samþykkt af notanda 26.12.2026. Kóði: `engine/processors/stjornartidindi.py` (hrein föll) og `scripts/import_stjornartidindi.py` fyrir bindin; `stjornartidindi_web.py` og `import_stjornartidindi_web.py` fyrir árin frá 2001.

## Hvers vegna

Lagasafnið geymir gildandi lög (930, þar af 13 brottfallin). Um 55.700 skjöl vitna í lög sem við eigum ekki, þar af um 40.800 í lög frá 1874–2000; mest í umferðarlög nr. 50/1987 (5.145 skjöl) og lög um meðferð opinberra mála nr. 19/1991 (4.873).

## Hvað fer inn

- **1930–2000**, og þrenn eldri lög, úr bindum notandans, `Lausnir_Data/Urlausnir/Stjórnartíðindi/A-deild` (aðeins lesið).
- **Frá 2001** úr `api.stjornartidindi.is` (3.895 skjöl), einn á sekúndu, og svo vikulega. Sjá `docs/stjornartidindi-adgangur.md`.
- **Sleppt:** fjárlögum og fjáraukalögum, dönskum þýðingum (til 1918), tilkynningum um þingsetningu, þingrof og fjarveru forseta eða konungs.

## Leiðir sem voru skoðaðar

1. **Hver lög sérstakt skjal** — valið: uppfletting eftir númeri, dómar tengjast lögunum, efnisyfirlit bindanna sýnir hvað vantar.
2. Aðeins lög sem vitnað er í — nánast sama vinna, eyður eftir.
3. Heil bindi eins og `eldri_logfraedirit` — fljótlegast, en hvorki uppfletting né tengingar.

## Högun

- Ein heimild, `stjornartidindi_a`, skammstöfun „Stjtíð. A“: „Stjtíð. A 50/1987 30. mars 1987 – Lög“. `document_date` er dagsetning laganna.
- `text_status = 'original'` („Frumtexti: breytingar hafa ekki verið færðar inn“). `in_force` er NULL: bindin segja ekki hvað gildir. Slík skjöl birtast ekki í venjulegri leit nema beðið sé um það, eins og brottfallnar reglugerðir, en finnast eftir númeri.
- Greinar og málsgreinar fara í `provisions` með sama kóða og reglugerðirnar (`reglugerd_parser.build`).

## Skurður

1. **Efnisyfirlit í tímaröð** (fremst í bindi): númer, dagsetning, heiti, blaðsíður.
2. **Spássía og síðuhaus** endurtaka númer og dagsetningu laganna á hverri síðu og við upphaf nýrra laga.
3. Lögin ná frá upphafi sínu að upphafi næstu laga. Þegar yfirlit og síða segja ekki það sama er það skráð með skjalinu, ekki giskað þegjandi.

## Þrep

1. Prufa úr 1905, 1955 og 1987 sem notandinn sér. **Ekkert í gagnagrunninn fyrir samþykki.**
2. Öll bindin sem fara inn, mæling á því hve mörg lög úr efnisyfirlitunum nást.
3. Innflutningur, efnisgreinar, tenging tilvitnana við lögin.
4. Árin frá 2001 og vikuleg uppfærsla (`sync_stjornartidindi.py`).

Síðar: reglugerðir úr B-deild til 2000, milliríkjasamningar úr C-deild. Ekki: gjaldskrár og samþykktir (ákvörðun notanda 19.11.2026).
