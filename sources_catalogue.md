# Sources Catalogue — Lausnir v2

Yfirlit yfir allar heimildir í gagnagrunni. Fjöldi skjala og tímabil uppfærð úr grunninum 1. október 2026; tölur í dálkinum *Athugasemdir* eru frá júní 2026 nema annað sé tekið fram.

**Heildartala skjala:** 92.896  
**Heimildir:** 109 í grunninum, allar með gögn — 61 í töflunum hér að neðan og 48 lagasafnskaflar. (`innvidara` og `atvinnuvegar_ra`, sem voru ekki skráðar í `engine/config/sources.py`, voru lagðar niður 01.10.2026 — sjá `docs/snapshots/README.md`.)

---

## 1. Dómstólar — island.is GraphQL

API: `https://island.is/api/graphql` + Next.js detail via `/_next/data/{build_id}/domar/{id}.json`

| short_name | Heiti | Skst. | Tier | Aðilar | Skjöl | Tímabil | Athugasemdir |
|---|---|---|---|---|---|---|---|
| `haestirettur` | Hæstiréttur | Hrd. | 3 | gegn | 26.080 | 1920–2026 | 1999–: richText + PDF fallback; 1920–1998: 13.850 úr prentuðu Hæstaréttardómum (`import_domasafn.py`) |
| `landsrettur` | Landsréttur | Lrd. | 2 | gegn | 6.914 | 2018–2026 | PDF-only; 433 sem vikulega uppfærslan missti af komu með `import_island_missing.py` 25.12.2026; validation_errors = missing keywords (eðlilegt) |
| `heradsdomstolar` | Héraðsdómstólar | Hérd. | 1 | role_based | 25.011 | 2002–2026 | PDF-only; 325 sem vikulega uppfærslan missti af komu með `import_island_missing.py` 25.12.2026; 34 sem eru horfnir af island.is eru frá urlausnir.is (`import_withdrawn_rulings.py`); court í skammstöfun inniheldur staðsetningu, t.d. `Hérd. Rvk.` |
| `endurupptokudomur` | Endurupptökudómur | Eud. | 3 | role_based | 103 | 2021–2026 | PDF-only (`pdfString`); lykilorð sjaldgæf |
| `malskotsbeidnir` | Málskotsbeiðnir Hæstaréttar | Hrd. málsk. | 3 | gegn | 1.297 | 2018–2026 | verdict_type: Ákvörðun; engin reifun |

---

## 2. Umboðsmaður Alþingis

API: `https://umbodsmadur.is` (sér scraper)

| short_name | Heiti | Skst. | Tier | Aðilar | Skjöl | Tímabil | Athugasemdir |
|---|---|---|---|---|---|---|---|
| `umbodsmadur` | Umboðsmaður Alþingis | UA | 1 | none | 5.430 | 1987–2026 | verdict_types: Álit, Bréf |

---

## 3. Kærunefndir — stjórnarráðið

API: `https://www.stjornarradid.is/gogn/urskurdir-og-alit-/`

| short_name | Heiti | Skst. | Aðilar | Skjöl | Tímabil | Athugasemdir |
|---|---|---|---|---|---|---|
| `kaeruna_utlend` | Kærunefnd útlendingamála | KNU | none | 5.222 | 2015–2026 | |
| `knhus` | Kærunefnd húsamála | KNHÚS | gegn | 2.016 | 1995–2026 | |
| `kaeruna_utbod` | Kærunefnd útboðsmála | KÚ. | gegn | 1.416 | 2001–2026 | |
| `kaeruna_jafnr` | Kærunefnd jafnréttismála | KJM. | none | 358 | 1991–2026 | |
| `afryjunarnefnd_haskoli` | Áfrýjunarnefnd í kærumálum háskólanema | ÁKH. | gegn | 25 | 2000–2025 | |

---

## 4. Úrskurðarnefndir — stjórnarráðið

| short_name | Heiti | Skst. | Aðilar | Skjöl | Tímabil | Athugasemdir |
|---|---|---|---|---|---|---|
| `urvel` | ÚRV velferðarmála – Almannatryggingar | ÚRVEL | none | 3.463 | 2001–2026 | |
| `urvel_atv` | ÚRV velferðarmála – Atvinnuleysistryggingar | ÚRVEL.Atv. | gegn | 1.932 | 2008–2026 | |
| `urvel_felag` | ÚRV velferðarmála – Félagsþjónusta og húsnæðismál | ÚRVEL.Fþh. | gegn | 1.016 | 2010–2026 | |
| `urvel_faed` | ÚRV velferðarmála – Fæðingar- og foreldraorlof | ÚRVEL.Fo. | gegn | 760 | 2001–2026 | Lokað 2013 |
| `urvel_greid` | ÚRV velferðarmála – Greiðsluaðlögunarmál | ÚRVEL.Ga. | gegn | 608 | 2011–2025 | Lokað 2016 |
| `urvel_barna` | ÚRV velferðarmála – Barnaverndarmál | ÚRVEL.Bv. | gegn | 381 | 2012–2026 | |
| `urnefnd_uppl` | Úrskurðarnefnd um upplýsingamál | ÚU. | none | 1.156 | 1997–2026 | |
| `urnefnd_hollusta` | ÚRN samkvæmt lögum um hollustuhætti og mengunarvarnir | ÚRHOL. | none | 92 | 2000–2014 | Lokað 2014 |
| `urnefnd_verdtryggt` | ÚRN um leiðréttingu verðtryggðra fasteignaveðlána | ÚRVFL. | none | 79 | 2015–2016 | Lokað 2016 |
| `urnefnd_raforka` | Úrskurðarnefnd raforkumála | ÚRR. | none | 24 | 2014–2026 | |
| `urnefnd_kosninga` | Úrskurðarnefnd kosningamála | ÚRKM. | none | 14 | 2022–2026 | |
| `mannanafnanefnd` | Mannanafnanefnd | MNN | none | 1.836 | 2001–2026 | |
| `yfirfasteignamat` | Yfirfasteignamatsnefnd | YFM. | none | 397 | 1975–2025 | 270/667 eru skannuð PDF — OCR þyrfti fyrir þau |
| `matsnefnd_eignarnam` | Matsnefnd eignarnámsbóta | MN.Enb. | gegn | 301 | 1977–2026 | |
| `matsnefnd_lax` | Matsnefnd samkvæmt lögum um lax- og silungsveiði | M.Lax. | none | 14 | 1996–2005 | Lokað 2005 |
| `endurupptakunefnd` | Endurupptökunefnd | Enduruppt. | none | 113 | 2013–2020 | Lokað 2020 — leysti af hólmi Endurupptökudómur |
| `yfirskattanefnd` | Yfirskattanefnd | YSKN. | none | 4.187 | 1992–2026 | HTML scrape; date aðeins 2016+; case_number alltaf úr listing |

---

## 5. Sérstakir dómstólar — stjórnarráðið

| short_name | Heiti | Skst. | Tier | Aðilar | Skjöl | Tímabil | Athugasemdir |
|---|---|---|---|---|---|---|---|
| `felagsdomur` | Félagsdómur | Féld. | 1 | gegn | 828 | 1939–2026 | 519 úr prentuðu safni 1939–1999 (`import_domasafn.py`); 106 söguleg frá stjornarradid.is (2000–2010); 198 frá felagsdomur.is (2010–2026) með F- forskeyti |
| `lausn_stundar` | Nefnd vegna lausnar um stundarsakir | Nefnd.Lausn | 1 | none | 27 | 2002–2019 | |
| `landsdomar` | Landsdómur | Ld. | 3 | gegn | 5 | 2011–2012 | HTML scrape; 4/5 PDF skönnuð→Docling OCR; engin mál síðan 2012 |

---

## 6. Ráðuneytaúrskurðir — stjórnarráðið

| short_name | Heiti | Skst. | Skjöl | Tímabil | Athugasemdir |
|---|---|---|---|---|---|
| `innvida` | Úrskurðir á málefnasviði innviðaráðuneytisins | Ú.Ir. | 814 | 1996–2026 | Söguleg, lokað 2012 |
| `velferdar_raduneyti` | Úrskurðir velferðarráðuneytisins 2011–2018 | ÚRVEL.11-18 | 236 | 2005–2018 | Söguleg, lokað 2018 |
| `sjavarutv` | Úrskurðir um sjávarútveg og fiskeldi | ÚRSJÁ. | 219 | 2001–2026 | |
| `heilbrigdi_raduneyti` | Úrskurðir heilbrigðisráðuneytis | Ú.Hr. | 172 | 2019–2026 | |
| `stjornsyslu_kaerur` | Stjórnsýslukærur – úrskurðir | Ú.SSK | 174 | 2005–2026 | |
| `umhverfi_raduneyti` | Úrskurðir umhverfis-, orku- og loftslagsráðuneytisins | Ú.UOLr. | 141 | 2000–2018 | Söguleg, lokað 2018 |
| `matvael_land` | Úrskurðir um matvæli og landbúnað | ÚRMAT. | 132 | 1999–2026 | |
| `mennta_raduneyti` | Úrskurðir mennta- og barnamálaráðuneytisins | Ú.MBr. | 112 | 1997–2024 | |
| `felag_hus_raduneyti` | Úrskurðir félags- og húsnæðismálaráðuneytisins | Ú.FHr. | 175 | 2018–2026 | |
| `sveitarstj_alit` | Álit á sviði sveitarstjórnarmála | Sveitastj.M. | 50 | 2012–2025 | verdict_type: Álit |
| `ferdathjod` | Úrskurðir ferðaþjónusta | ÚRFÞ. | 47 | 2013–2026 | |
| `mnh_raduneyti` | Úrskurðir menningar-, nýsköpunar- og háskólaráðuneytisins | Ú.MNHr. | 12 | 2017–2026 | |
| `innanr_utl` | Úrskurðir innanríkisráðuneytisins – útlendingamál (–2015) | Ú.Ir.Ú. | 12 | 2014 | Söguleg, lokað 2015; IRR-númer (t.d. IRR12030163) |
| `vidskiptamal` | Úrskurðir viðskiptamál | ÚRVM. | 22 | 2020–2025 | |
| `forseta_raduneyti` | Úrskurðir forsætisráðuneytisins | Ú.Fr. | 5 | 2013–2016 | Söguleg |
| `kosninga_ursk` | Úrskurðir vegna kosninga | ÚRKOSN. | 4 | 2012–2019 | |
| `utanr_raduneyti` | Úrskurðir utanríkisráðuneytisins | Ú.ur. | 1 | 2021 | |
| `landskjor` | Úrskurðir landskjörstjórnar | LKS. | 78 | 2024 | |

---

## 7. Sérstakir eftirlitsaðilar

| short_name | Heiti | Skst. | Tier | Aðilar | Skjöl | Tímabil | Athugasemdir |
|---|---|---|---|---|---|---|---|
| `samkeppni` | Samkeppniseftirlitið | SKE | 1 | none (plaintiffs=Fyrirtæki) | 1.845 | 1994–2026 | WP REST; 3 gerðir: Ákvörðun/Úrskurður/Álit; 10 pending samrunamál sleppt |
| `fjolmidlanefnd` | Fjölmiðlanefnd | FMN. | 1 | none | 83 | 2012–2026 | WP REST cat=6; summary=HTML, body_text=PDF; 2/81 án PDF (7/2016 404, 1/2018 skannað) |
| `fjarskiptastofa` | Fjarskiptastofa | FST. / PFS. | 1 | defendants | 731 | 1999–2026 | Blazor/Playwright scrape; FST. ≥2021-07-01, PFS. eldra; ÚRSK-PDF via Docling OCR (Tesseract/isl) |
| `samgongustofa` | Samgöngustofa | SGS. | 1 | none | 539 | 2015–2026 | Contentful rich-text síða; PDF-tenglar úr assets.ctfassets.net; dagsetning neðst í PDF |
| `kaeruna_voruthjonusta` | Kærunefnd vöru- og þjónustukaupa | KVÞ. | 1 | none | 1.781 | 2006–2026 | Álit kærunefndar lausafjár- og þjónustukaupa (forverans) til og með 2019 (1.145, „M-46/2011“) frá urlausnir.is: `import_urlausnir.py`. Úrskurðir frá 2020: POST /dashboard/odr/rulings — opið API án auðkenningar; keywords úr subject; dagsetning úr PDF |
| `malskotsnefnd_namsmanna` | Málskotsnefnd Menntasjóðs námsmanna | MSKN. | 1 | none | 499 | 2000–2026 | Líka málskotsnefnd LÍN (L-mál til 2020, síðan M-mál). Aðeins frá urlausnir.is: `import_urlausnir.py`, keyrt með `update_all.py --only urlausnir`. Lykilorð úr fyrirsögn; tegundir Úrskurður og Bókun |
| `tollstjori` | Tollstjóri | TOLL. | 1 | none | 227 | 2003–2019 | Úrskurðir í tollamálum. Aðeins frá urlausnir.is: `import_urlausnir_smaerri.py`, keyrt með `update_all.py --only urlausnir`. Mánuðurinn í lista urlausnir.is er rangur, dagsetningin er lesin af síðunni; 2/2005 eru tveir ólíkir úrskurðir |
| `rikistollanefnd` | Ríkistollanefnd | RTN. | 1 | none | 135 | 2002–2014 (úr málsnúmerum) | 129 úrskurðir án dagsetningar (stendur hvergi); númerið sýnir árið. Sama skrifta og `tollstjori` |
| `nefnd_eftirlit_logreglu` | Nefnd um eftirlit með lögreglu | NEL. | 1 | none | 164 | 2020–2024 | Ákvarðanir; skönnuðu ákvarðanirnar frá 2022 með afmáðum nöfnum, 11 enda í miðjum texta. Sama skrifta og `tollstjori` |
| `obyggdanefnd` | Óbyggðanefnd | ÓBN. | 1 | none | 96 | 2002–2025 | Úrskurðir, viðaukar („2/2022 (viðauki)“) og bókanir; allt að 2 milljónir stafa hver. Sama skrifta og `tollstjori` |
| `nefnd_domarastorf` | Nefnd um dómarastörf | NUD. | 1 | none | 72 | 2010–2026 | Ákvarðanir og álit. Sama skrifta og `tollstjori` |
| `endurskodendarad` | Endurskoðendaráð | ESR. | 1 | none | 28 | 2011–2022 | 26 af 28 án númers → `ESR-ÁÁÁÁ-MM-DD` (okkar númer, `raw_api_data.case_number_ours`). Sama skrifta og `tollstjori` |
| `reikningsskilanefnd` | Reikningsskila- og upplýsinganefnd | RSN. | 1 | none | 12 | 2007–2024 | Álit um reikningsskil sveitarfélaga; dagsetning er fyrsti dagur mánaðarins þar sem álitið nefnir aðeins mánuð (skráð). Sama skrifta og `tollstjori` |
| `urskurdarnefnd_logmanna` | Úrskurðarnefnd lögmanna | ÚLM. | 1 | gegn | 453 | 2006–2025 | HTML scrape; reifun milli ÚRSKURÐUR: og Málsatvik; aðilar nafnlægar (A, B lögmanni) |
| `uua` | Úrskurðarnefnd umhverfis- og auðlindamála | UUA. | 2 | none | 3.012 | 1998–2026 | HTML scrape; ein listing síða með öllum tenglum; keyword=staðarheiti úr H1; áður: úrskurðarnefnd skipulags- og byggingarmála |
| `enf` | Eftirlitsnefnd fasteignasala | ENF. | 1 | none | 131 | 2012–2026 | PDF-only; 3 tegundir: Álit (88), Ákvörðun (11), Umburðarbréf (26 skannað→Docling) |
| `hugverkastofa` | Hugverkastofa | HVS. | 1 | gegn | 1.086 | 1985–2026 | Umbraco Delivery API; öll PDF; 9 verdict_types (Andmæli/Áfrýjun/Niðurfelling vörumerki o.fl.); aðilar úr content-reit + PDF-fallback |
| `neytendastofa` | Neytendastofa | NS. / Samkr. | 1 | none | 1.157 | 1994–2026 | `import_neytendastofa.py`; ein HTML-tafla á ári (`/akvardanir/akvardanir-YYYY/`, 2008 stafsett `akvardandir`, 2005 í tveimur undirsíðum); öll PDF; ákvarðanir samkeppnisráðs í neytendamálum (til 1.7.2005, 160) fá `court="Samkr."`; skönnuð PDF → Docling OCR; 27/2015 með brotinn tengil á vefnum |
| `afryjunarnefnd_neytendamala` | Áfrýjunarnefnd neytendamála | ÁNM. | 1 | kærandi úr titli | 231 | 2006–2026 | Sama skrifta og `neytendastofa` (sami vefþjónn, aldrei samhliða); kærandi(r) í eignarfalli úr „Kæra X á ákvörðun…“, Neytendastofa sem gagnaðili; kærð ákvörðun í `raw_api_data.appealed_decision` |
| `urnefnd_vatrygg` | Úrskurðarnefnd í vátryggingamálum | ÚRVÁT. | 1 | none (M/V nafnlaus) | 7.665 | 1999–2026 | Mál til og með 2016 (3.855) frá urlausnir.is: `import_urlausnir.py`, `external_id` = „urlausnir-{merkimidi_id}“. Mál frá 2017: `import_nefndir.py`; nefndir.is birtir aðeins eina „Samantekt úrskurða“ á ári (WP REST `pages?slug=`); skipt á línunni „Mál nr. N/ÁÁÁÁ“; dags. úr „Reykjavík, …“; lykilorð = heiti vátryggingar + efnisorð milli hauss og „Gögn.“; `external_id` = „{ár skrár}:{málsnr.}“ |
| `urnefnd_fjarmal` | Úrskurðarnefnd um viðskipti við fjármálafyrirtæki | ÚRFJÁR. | 1 | none (M/F nafnlaus) | 1.039 | 2001–2026 | Mál til og með 2016 (858) frá urlausnir.is, eins og hér að ofan. Mál frá 2017: `import_nefndir.py`; skipt á „Ár ÁÁÁÁ, …daginn D. mánuður, er fundur haldinn“; málsnr. úr „Fyrir er tekið mál nr.“ (endurupptaka merkt `reopened`); summary = úrskurðarorð |

---

## 7b. Erlendir dómstólar

| `short_name` | Heiti | Skammst. | tier | parse_parties | Fjöldi | Tímabil | Athugasemdir |
|---|---|---|---|---|---|---|---|
| `efta_domstollinn` | EFTA-dómstóllinn | EFTAd. | 1 | „X v Y“ úr API | 460 | 1994–2026 | `import_efta.py`; opið JSON-API `api.eftacourt.int/api/cases` + `/api/downloads`; öll afgreidd mál (`--iceland-only` þrengir); sameinuð mál undir einni færslu; skönnuð PDF → OCR (`eng`); íslenskur dómur ef til (45, öll ráðgefandi álit), annars enskur (`lang`); skrár sóttar af `eftacourt.int/files/…` því skírteini bakendans passar ekki við nafnið |
| `esb_domstollinn` | Dómstóll Evrópusambandsins | ESBd. | 1 | „X v Y“ úr texta | 20.970 | 1954–2025 | Aðeins frá urlausnir.is og aðeins handvirkt: `import_urlausnir.py` + `engine/processors/cjeu.py`; C- Dómstóllinn, T- Almenni dómstóllinn, F- Starfsmannadómstóllinn; allt á ensku; `external_id` = `urlausnir-{id}`, ECLI í `raw_api_data`; 4.346 mál á skránni án texta; um 1.650 aðeins birt sem reifun |
| `mde` | Mannréttindadómstóll Evrópu | MDE | 1 | „X v. ICELAND“ | 5.631 | 1957–2026 | `import_mde.py`; HUDOC `app/query/results` (raðað á `itemid` — annars skarast síður) + `app/conversion/pdf/`; kjarni (`--scope core`): mál gegn Íslandi og hinum Norðurlöndunum, importance 1–2, yfirdeild og öll mál með íslenskum texta; hin ~57.000 ekki sótt (ákvörðun 22.12.2026); 47 heilar íslenskar þýðingar sem texti, annars enska; íslenskar samantektir í `summary` (841; flestar með fyrirvara Mannréttindastofnunar HÍ um birtingu eingöngu í HUDOC, sóttar til innri nota); mál sem HUDOC á aðeins á frönsku: 116 með samantekt eingöngu, 139 sleppt; skönnuð PDF → OCR (`eng`); © ECHR-CEDH í `raw_api_data.copyright` og aftast í texta; `foreign_case_numbers=True` (kærunúmer) |

## 8. Lögfræðiritgerðir

Gögn: `https://skemman.is` (DSpace OAI-PMH + HTML scrape)

| short_name | Heiti | Skst. | Tier | Aðilar | Skjöl | Tímabil | Athugasemdir |
|---|---|---|---|---|---|---|---|
| `logfraediritgerdir` | Lögfræðiritgerðir (Skemman) | Ritg. | 1 | none | 4.329 | 2006–2026 | 2.807 opin (PDF→poppler); 1.469 læst (body_text=NULL); plaintiffs=höfundur; case_number=titill; verdict_type=Ritgerð |

---

## 9. Persónuvernd

API: `https://island.is/api/graphql` — `getGenericListItems` (list) + `getGenericListItemBySlug` (detail)

| short_name | Heiti | Skst. | Tier | Aðilar | Skjöl | Tímabil | Athugasemdir |
|---|---|---|---|---|---|---|---|
| `personuvernd` | Persónuvernd | Persónuvnd. | 1 | none | 1.241 | 2001–2026 | 1.002/1.238 með case_number; 236 án (ráðgjöf, fréttir); keywords alltaf tóm |

---

## 10. Lögfræðibækur

Gögn: engin vefheimild — PDF sett í `{DATA_DIR}/dropfolder/` og flutt inn með `scripts/import_baekur.py`; lýsigögn (titill, höfundar, ISBN) úr `engine/processors/book_metadata.py`.

| short_name | Heiti | Skst. | Tier | Aðilar | Skjöl | Tímabil | Athugasemdir |
|---|---|---|---|---|---|---|---|
| `logfraedibaekur` | Lögfræðibækur | Bók. | 1 | none | 241 | 1987–2024 | external_id = ISBN og PDF geymt undir því; case_number = titill; skannaðar bækur fara í OCR (Docling) |
| `eldri_logfraedirit` | Eldri lögfræðirit | Eldri rit. | 1 | none | 194 | 1846–1951 | Skönnuð rit úr `Lausnir_Data/Urlausnir/Eldri Lögfræðirit/` (**aðeins lesin**): `read_eldri_rit.py` (Tesseract, tungumál valið á hvert rit) → `import_eldri_rit.py`; betri lesturinn valinn á hverri síðu; blaðsíðutöl prentuðu útgáfunnar; 168 á íslensku, 16 á þýsku, 8 á dönsku, auk frönsku og ensku/latínu; case_number = titill, plaintiffs = höfundur |

---

## 11. Tímarit og fræðigreinar

Gögn: engin vefheimild — PDF í skjalasafni notanda (`Lausnir_Data/dropfolder_timarit/`, aðeins lesið), flutt inn með `scripts/import_timarit.py` (discover → analyze → yfirferð → import); yfirferðarskrár í `data/timarit/manifests/`. Skjalið er **greinin**, ekki heftið. Flokkur í leit: `timarit`. Tölur úr grunninum 10. október 2026: **5.143 greinar**, 117.468 efnisgreinar, 463 hefti flutt inn og 43 í `review`. Sjá [wiki 04](docs/wiki/04-innflutningur.md) og [wiki 09](docs/wiki/09-gildrur.md).

| short_name | Heiti | Skst. | Tier | Aðilar | Skjöl | Tímabil | Hefti inn / yfirferð | Athugasemdir |
|---|---|---|---|---|---|---|---|---|
| `timarit_logfraedinga` | Tímarit lögfræðinga | TL | 1 | none | 1.672 | 1951–2025 | 161 / 9 | hefti 1951–70 og 2003–25, árgangsrit 1971–2002 (hefti lesið af kápum); 1971–72 í einu PDF → tveir árgangar |
| `logmannabladid` | Lögmannablaðið | Lögmannablaðið | 1 | none | 1.651 | 1998–2025 | 109 / 8 | fagblað: fréttir, viðtöl; tegund sjálfgefið `Annað`; 8 skrár án textalags (1995–97) |
| `ulfljotur` | Úlfljótur | Úlfljótur | 1 | none | 1.196 | 1947–2024 | 134 / 9 | greinalisti úr Excel-töflu (`_meta/Ulfljotur_efnisyfirlit.xlsx`); möppuár 1952–57 einu ári of snemma |
| `stjornmal_stjornsysla` | Stjórnmál og stjórnsýsla | Stjórnmál og stjórnsýsla | 1 | none | 282 | 2005–2025 | 18 / 4 | stök grein per PDF; 90 greinar á ensku (`lang=en`) |
| `logretta` | Lögrétta | Lögrétta | 1 | none | 133 | 2005–2019 | 21 / 13 | hefti; blaðsíðumerki „a 9“; flest hefti í yfirferð eftir að efnisyfirlit brást |
| `rannsoknir_lagadeild` | Rannsóknir í félagsvísindum — Lagadeild | Rannsóknir í félagsvísindum | 1 | none | 100 | 2003–2011 | 10 / 0 | ráðstefnurit, rómverskar tölur í árgangi |
| `logfraedingur` | Lögfræðingur (Þemis, HA) | Lögfræðingur | 1 | none | 56 | 2006–2012 | 6 / 0 | árgangur; 13 greinar á ensku |
| `ulfljotur_vefrit` | Úlfljótur — vefrit | Úlfljótur vefrit | 1 | none | 41 | 2017–2023 | 1 / 0 | engar prentaðar blaðsíður; `urlausn` með útgáfudegi; ár úr PDF-lýsigögnum þegar dagsetning vantar |
| `logbru` | Lögbrú | Lögbrú | 1 | none | 10 | 2013–2015 | 2 / 0 | hefti |
| `fraedigreinar_ymsar` | Ýmsar fræðigreinar | — | 1 | none | 2 | 2019 | 1 / 0 | skýrsla starfshóps og grein; `urlausn` án tímaritsheitis |

Aðrir hlutar skjalasafnsins eru **ekki** komnir inn: MDE Dómareifanir (63 skrár, frestað — `mde_is`/`mde`). Greinar eru ekki enn í `citations` (vitna ekki í dóma).

---

## 12. Lögskýringargögn Alþingis

PDF frá `www.althingi.is` (5 sek. milli beiðna) og XML-þjónusta fyrir lýsigögn. Sjá `docs/wiki/03-heimildir.md`.

| short_name | Heiti | Skst. | Tier | Aðilar | Skjöl | Tímabil | Athugasemdir |
|---|---|---|---|---|---|---|---|
| `logskyringargogn` | Lögskýringargögn Alþingis | Þskj. | 0 | none | 11.587 | 1999–2026 | 6.194 frumvörp með greinargerð, 5.393 nefndarálit; 123.–158. þing, göt á 123., 125. og 126. þingi |

---

## Lagasafn Alþingis

**Uppruni:** https://www.althingi.is/lagasafn/zip/nuna/allt.zip (ZIP, ISO-8859-1)
**Uppfærsla:** vikulega með `update_all.py`, sem keyrir `scripts/sync_lagasafn.py` (MD5-miðað, skoðar Last-Modified haus)
**Skjöl:** 915 lög, eitt per HTML-skrá í ZIP
**Greinar:** Geymdar í `provisions JSONB` dálki; `body_text` er sniðinn sem `"N. gr.\n{texti}"` per grein til grein-meðvitaðra snippets
**Grein-leit:** `GET /api/provision?law=33/1944&gr=1`

| short_name | display_name | Tier | Skjöl |
|---|---|---|---|
| lagasafn_01 | 1. Stjórnskipunarlög o.fl. | 0 | 12 |
| lagasafn_02 | 2. Mannréttindi | 0 | 17 |
| lagasafn_03 | 3. Forseti Íslands | 0 | 4 |
| lagasafn_04 | 4. Alþingi og lagasetning | 0 | 6 |
| lagasafn_05 | 5. Dómstólar og réttarfar | 0 | 28 |
| … (48 heimildir) | … | 0 | … |
| lagasafn_48 | 48. Byggðamál | 0 | 2 |

**Verdict types:** Lög, Forsetaúrskurður, Forsetabréf, Auglýsing, Reglugerð, Samþykkt, Tilskipun, Bréf

---

## Tæknileg yfirlit

### API-heimildir

| API | Heimildir | Athugasemdir |
|---|---|---|
| island.is GraphQL | haestirettur, landsrettur, heradsdomstolar, endurupptokudomur, malskotsbeidnir, personuvernd | richText, pdfString, eða Contentful rich text |
| umbodsmadur.is | umbodsmadur | Sér scraper |
| stjórnarráðið | ~40 heimildir | `Committee=` filter; disjoint API-hegðun þegar >200 mál |

### Þekkt vandamál

| Vandamál | Hefur áhrif á | Staða |
|---|---|---|
| Skannuð PDF (engin texti) | yfirfasteignamat (270/667 mál) | OCR óleyst |
| Disjoint API-hegðun | stjórnarráðið-heimildir með >200 mál | Leyst — sameining beggja sets |
| Missing keywords | Flestar heimildir | Eðlilegt — validation warning, ekki villa |
| felagsdomur validation_errors=100% | felagsdomur (106 mál) | Rannsaka — case_number og date kunna að vera NULL |
