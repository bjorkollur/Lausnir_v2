# Stjórnartíðindi: aðgangur að gögnum

Kannað 19.11.2026. Ekkert hefur verið flutt inn. Þetta eru leiðbeiningar ef við viljum síðar sækja annað en reglugerðir úr Stjórnartíðindum, t.d. gjaldskrár, samþykktir sveitarfélaga, reglur, auglýsingar eða breytingalög. Reglugerðirnar sjálfar eru í [reglugerdir-aaetlun.md](reglugerdir-aaetlun.md).

## Í stuttu máli

- **API:** `https://api.stjornartidindi.is/api/v1/` er opið JSON-API án auðkenningar. Það er bakendi island.is/stjornartidindi.
- **OpenAPI-lýsing:** `https://api.stjornartidindi.is/swagger-json`
- **robots.txt:** ekkert, hvorki á api.stjornartidindi.is (404) né á adverts.stjornartidindi.is, sem er S3-geymsla. Ólíkt api.reglugerd.is er því ekkert bann. Sækja samt hóflega, um 1 beiðni á sekúndu, með notandaauðkenni sem auðkennir Lausnir.
- **Tímabil:** frá 2001. Fyrir 2001 eru aðeins stakar auglýsingar (48 árið 2000, 0 árið 1990). Eldri Stjórnartíðindi eru ekki í API-inu og það hefur ekki verið kannað hvar þau fást.
- **Umfang:** 40.148 auglýsingar. Skiptingin er A-deild 3.876, B-deild 35.293 og C-deild 979, um 1.200–1.800 á ári í B-deild.

## Deildirnar

| Deild | Efni | Gagnsemi fyrir Lausnir |
|---|---|---|
| **A-deild** | Lög eins og þau voru birt, þar á meðal **breytingalög** og fjárlög | Lagasafnið geymir aðeins gildandi samsteypu. Í A-deild eru breytingalögin sjálf, og þau sýna lagasöguna, t.d. hvaða lög breyttu ákvæði og hvenær |
| **B-deild** | Stjórnvaldsfyrirmæli: reglugerðir, reglur, gjaldskrár, samþykktir, auglýsingar o.fl. (43 tegundir) | Reglugerðirnar eru í reglugerðaáætluninni. Hitt er það sem gæti komið síðar |
| **C-deild** | Milliríkjasamningar (auglýsingar um gildistöku samninga) | Fjölþjóðasamningar og tvíhliða samningar |

B-deildartegundir (`type`-slug) sem líklegast skipta máli: `b-deild-reglugerd`, `b-deild-reglur`, `b-deild-gjaldskra`, `b-deild-samthykkt-samthykkt`, `b-deild-logreglusamthykkt`, `b-deild-byggingarreglugerd`, `b-deild-hafnarreglugerd`, `b-deild-skipulagsreglugerd`, `b-deild-starfsreglur`, `b-deild-verklagsreglur`, `b-deild-uthlutunarreglur`, `b-deild-sidareglur` og `b-deild-auglysing-auglysing`. Fullan lista gefur `/advert-types/types?department=b-deild&pageSize=100`.

## Endapunktar

| Endapunktur | Til hvers |
|---|---|
| `GET /adverts-lean?department=b-deild&year=2024&type=b-deild-gjaldskra&page=1&pageSize=100` | Upptalning: auðkenni, heiti, deild, tegund, flokkar og útgefandi. Síur: `search`, `department`, `year`, `type`, `mainType`, `category`, `involvedParty`, `dateFrom`, `dateTo`, `sortBy`, `direction`. `paging.totalItems` gefur fjöldann |
| `GET /adverts?...` | Sama og fyrri liður, með fleiri reitum |
| `GET /adverts/{uuid}` | Auglýsingin í heild (sjá reiti hér að neðan) |
| `GET /pdf/{uuid}` | PDF auglýsingarinnar |
| `GET /departments`, `/categories`, `/maincategories`, `/institutions` | Uppflettilistar: deildir, málaflokkar, útgefendur (sveitarfélög, ráðuneyti, stofnanir) |
| `GET /advert-types/types`, `/advert-types/main-types` | Tegundir auglýsinga |
| `GET /issues?departmentId=&year=&month=` | Útgefin tölublöð |
| `GET /regulations/appendices?publicationNumber=` | Viðaukar reglugerða |
| `GET /rss/{a-deild\|b-deild\|c-deild}` | RSS-straumur nýjustu auglýsinga. Hentar fyrir sync |

Auðkenni auglýsingar er UUID, ekki númer. Uppfletting eftir númeri fer því í gegnum `search` eða síur. Vefslóð á island.is er `https://island.is/stjornartidindi/nr/{uuid}`.

## Reitir í `/adverts/{uuid}`

| Reitur | Dæmi og athugasemdir |
|---|---|
| `title`, `subject` | „REGLUGERÐ um breytingu á reglugerð nr. 989/2016 um skipsbúnað.“ |
| `department`, `type` | `b-deild`, `b-deild-reglugerd` |
| `publicationNumber` | `{"full": "1225/2026", "number": 1225, "year": 2026}`. Númerið er sameiginlegt fyrir allar tegundir innan deildar á árinu |
| `signatureDate`, `publicationDate` | ISO-tímastimplar |
| `status` | „Útgefin“ |
| `categories` | Málaflokkar, t.d. „Siglingar - skip“ |
| `involvedParty`, `additionalParties` | Útgefandi, t.d. ráðuneyti eða sveitarfélag, með kennitölu |
| `document.html` | Textinn sem HTML. Nýlegar auglýsingar nota `article__title`-klasa eins og api.reglugerd.is. **Eldri textar hafa línubil á milli hvers orðs** (`<p>\nBæjarstjórn\nGrundarfjarðar\ner…`), svo það þarf að staðla bil áður en textinn er notaður |
| `document.pdfUrl` | `https://adverts.stjornartidindi.is/{A\|B\|C}_nr_{nr}_{ár}.pdf`, þar sem árið er **útgáfuárið** (151/2003 er `A_nr_151_2004.pdf`): lesið slóðina, ekki búa hana til. Sama slóðamynstur og `originalDoc` í api.reglugerd.is |
| `document.isLegacy` | Merkir eldri auglýsingar. Allar sem prófaðar voru (2005, 2015, 2023) höfðu `false` og HTML-texta |
| `attachments`, `corrections`, `additions` | Fylgiskjöl, leiðréttingar og viðbætur |

## Ef við förum í þetta

- **Ein heimild á hverja tegund, eða ein heimild fyrir B-deild með tegund í `verdict_type`.** Síðari kosturinn er líklega betri, eins og með reglugerðir.
- **Hrágögn:** JSON í `raw_api_data`, PDF á disk í `Lausnir_Data/raw/{heimild}/{deild}_nr_{nr}_{ár}.pdf`.
- **Ekki eru allar auglýsingar varanlegt efni.** Margar B-deildarauglýsingar eru um deiliskipulag, félagsslit eða heiðursmerki. Það þarf að velja tegundir, ekki taka allt.
- **Samsteypa:** Stjórnartíðindi birta texta eins og hann var birtur. Breytingar eru ekki færðar inn. Fyrir gjaldskrár og samþykktir sem breytast oft þarf að tengja breytingaauglýsingar við upphaflega texta (`amends`), á sama hátt og fyrir reglugerðir.
- **A-deild fyrir lagasögu:** breytingalög mætti tengja við lög í lagasafni með `amends`, og vísanir lagasafnsins („L. 9/2016, 3. gr.“) mætti leysa upp í breytingalögin sjálf.
- **Áætlaður tími:** 40.000 auglýsingar við 1/s eru um 11 klst. fyrir JSON, og svipað fyrir PDF ef þær eru sóttar líka.
