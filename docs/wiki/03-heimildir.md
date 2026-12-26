# 03 — Heimildir

← [Wiki-forsíða](README.md)

## `SourceConfig` — ein færsla per heimild

`engine/config/sources.py`. Meginreglan: **bættu við `SourceConfig` færslu í stað `if source_short_name == "X":` greina í pípunni.**

```python
@dataclass
class SourceConfig:
    short_name: str              # 'haestirettur' — lykill, aðeins a-z0-9_-
    display_name: str            # 'Hæstiréttur'
    abbreviation: str            # 'Hrd.' → fer í documents.court
    instance_tier: int           # 1=hérað, 2=Landsréttur, 3=Hæstiréttur
    has_lower_court: bool        # má meginmál innihalda texta lægra dómstigs?
    parse_parties: str           # 'gegn' | 'role_based' | 'none'
    verdict_type_default: str    # fallback ef ekki greint úr texta
    verdict_types_allowed: list[str]
    case_number_prefix: str      # t.d. 'E-', 'S-', '' — notað við staðfestingu
    pdf_crop: PdfCrop | None
    h1_use_display_name: bool    # H1 notar fullt heiti í stað skammstöfunar
    case_number_is_title: bool   # case_number geymir frjálsan titil (ritgerðir/bækur)
    stjornarradid_source: bool   # heimildin er á stjornarradid.is
    # Tegund heimildar (hönnun 2026-10-03):
    kind: str = "ruling"         # 'ruling' | 'book' | 'journal'
    issue_term: str | None       # 'hefti' | 'tbl.' — orðalag í urlausn; None = ekkert heftisstig
    citation_name: str | None    # heiti tímarits í urlausn (sjálfgefið display_name í haus)
    cite_by_date: bool           # vefrit: urlausn gefur útgáfudag, hvorki árgang né blaðsíður
    lang_default: str            # 'is'; enskar greinar fá lang='en' úr textanum
    volume_base_year: int | None # ár 1. árgangs — AÐEINS til vara, greinin þá merkt til yfirferðar
    has_keywords: bool = True    # False: heimildin ber aldrei lykilorð og það er ekki skráð sem villa
```

Hjálparföll: `cfg.markdown_path(vf)` → `{DATA_DIR}/markdown/{short_name}/{vf}.md`, `cfg.pdf_path(vf)` → `{DATA_DIR}/raw/{short_name}/{vf}.pdf`. Til að **finna** PDF skjals skal nota `engine.processors.stored_pdf.find_stored_pdf()` — heimildirnar nefna skrárnar ekki eins (`verdict_filename`, `external_id` eða `thesis_stem()`), sjá [09-gildrur](09-gildrur.md).

### `PdfCrop` — PDF-sértækar stillingar

```python
@dataclass
class PdfCrop:
    header_pt: float             # klippa af haus
    footer_pt: float             # klippa af fæti
    skip_header_on_first: bool
    heading_sizes: dict[float, str]   # stærðarbyggð fyrirsagnaskynjun {12.0: "## "}
    heading_fonts: dict[str, str]     # leturbyggð {"Bold": "## "}
```

Landsréttur og Héraðsdómstólar nota `heading_fonts={"Bold": "## "}` því fyrirsagnir eru sama stærð og meginmál — aðeins feitletrun aðgreinir þær.

## Flokkunartréð (leitarsvið)

`engine/config/source_groups.py`. Yfirflokkar sem spegla Fons Juris (sjötti, „Tímarit og fræðigreinar“, bættist við 2026-10-03; lykill `timarit`, notaður sem `scope`):

| Flokkur | Innihald |
|---|---|
| **Dómstólar** | Hæstiréttur (Dómar / Úrskurðir / Málskotsbeiðnir), Landsréttur (Dómar / Úrskurðir), Héraðsdómstólar, Landsdómur, Félagsdómur, Endurupptökudómur, EFTA-dómstóllinn, Dómstóll Evrópusambandsins, Mannréttindadómstóll Evrópu |
| **Stjórnsýsla o.fl.** | Fjarskiptastofa, Fjölmiðlanefnd, Persónuvernd, Samgöngustofa, Samkeppniseftirlitið, Umboðsmaður Alþingis, Hugverkastofa, Neytendastofa, Tollstjóri |
| **Nefndir o.fl.** | Allt annað — kærunefndir, úrskurðarnefndir, ráðuneytaúrskurðir, Óbyggðanefnd, Ríkistollanefnd, nefnd um eftirlit með lögreglu o.fl. |
| **Bækur og fræðiskrif** | `logfraediritgerdir` (Skemman), `logfraedibaekur`, `eldri_logfraedirit` (skönnuð rit frá 1846–1951, „Eldri rit.“) |
| **Tímarit og fræðigreinar** | tíu tímarita-/greinaheimildir (`kind="journal"`), sjá næsta kafla |
| **Lagasafn** | 48 kaflar Alþingis-lagasafnsins, auk `lagasafn_00` fyrir ný lög utan kafla |
| **Stjórnartíðindi, A-deild (frumtextar)** | `stjornartidindi_a`: Lög / Breytingalög / Bráðabirgðalög / Annað, frá 1930 (`Stjtíð. A 50/1987`), auk 14/1905, 41/1919 og 39/1922. Uppfært vikulega. Sést aðeins í leit þegar beðið er um það, sjá [05-leit](05-leit.md) |
| **Lögskýringargögn Alþingis** | `logskyringargogn`: Frumvörp / Nefndarálit (`Þskj. 622/148` = þingskjal 622 á 148. þingi), sjá neðar |

**Sjálfviðhaldandi:** „Nefndir" er skilgreint sem *allt sem er ekki í hinum flokkunum* — ný nefndarheimild lendir þar sjálfkrafa. `validate_catalog()` (prófað í `tests/test_source_groups.py`) tryggir að **hver heimild lendi í nákvæmlega einum flokki**.

**Hnútaform:** `{key, label, [sources], [verdict_types], [children]}`. Hnútur með `verdict_types` síar heimildina líka á tegund — þannig verður „Hæstiréttur – Dómar" að `source = haestirettur AND verdict_type = 'Dómur'`.

Eftir `verdict_type`-lagfæringuna 29.09.2026 (sjá [09-gildrur](09-gildrur.md)) er `haestirettur_urskurdir` **0** — heimildin birtir aðeins dóma, líka í kærumálum. Hnúturinn stendur enn sem scope-lykill í API-inu og telur 0 í flokkunartrénu.

`resolve_scope()` breytir lista af hnútalyklum í `ScopeFilter` með SQL-skilyrðum.

## Lögskýringargögn Alþingis

Frumvörp með greinargerð og nefndarálit frá 1999 (ákvörðun 23.12.2026). Þrjú skref, hvert endurkeyranlegt: `fetch_althingi.py` + `fetch_a_deild.py` (hrágögn á disk) → `import_althingi.py` (les aðeins af diski) → `link_althingi.py`. Vikuleg uppfærsla: `sync_althingi.py`.

- **Aðgangur:** `robots.txt` Alþingis biður um 5 sek. milli beiðna og vísar á XML-þjónustuna. Hún hefur lýsigögnin en ekki textann; hann er í PDF. HTML-síðurnar eru bak við vefvörn og eru ekki notaðar. Aldrei fleiri en ein sókn í einu.
- **Ekki tekið með:** frumvörp eftir 2. umræðu (engin greinargerð), breytingartillögur, þingsályktanir, fyrirspurnir og svör. Skjöl 148/1241 og 148/1288 eru undanskilin í `robots.txt`.
- **Texti:** `althingi_parser.py` les sniðið eftir staðsetningu lína í PDF-skjalinu; „Um 3. gr.“ verður fyrirsögn og þar með `anchor` efnisgreinar. Hækkið `PARSER_VERSION` í `import_althingi.py` eftir breytingu á þáttaranum.
- **Lagnúmer frumvarps** (`raw_api_data.act`): fyrst úr tenglinum „Ferill málsins á Alþingi“ í lagasafninu, annars eftir heiti og dagsetningu í A-deild Stjórnartíðinda (frá 2001).
- **Skannaðar síður** í fylgiskjölum: `ocr_althingi.py` les þær með Tesseract í `raw/logskyringargogn/ocr/`; `import_althingi.py` bætir textanum aftast í skjalið undir fyrirsögn sem segir að vél hafi lesið hann. Keyrt eftir sókn, svo innflutningur aftur. Milliríkjasamningar standa oft í tveimur dálkum, íslenska og enska: slíkar síður eru lesnar með báðum málum (`isl+eng`), annars tapast ð, þ og æ. Staðan 25.12.2026: 1.115 síður í 121 skjali, 20 þeirra án nothæfs texta.
- **Þekktar eyður:** fjárlagafrumvörp 2000, 2001 og 2002 (125-0001, 126-0001, 127-0001) eru skannaðar töflur og aðeins heitið er inni. PDF Alþingis fyrir 125-0859 og 125-1011 geymir aðeins síðustu síðuna. 139-0961 hefur að hluta ólesanlegt letur. Ekkert PDF er til fyrir 152 af 157 skjölum á 123. þingi, 219 á 126. þingi og 25 á 125. þingi.
- **Tengingar** (`document_links`): `enacted_as`, `proposes_change`, `opinion_on` og andhverfur þeirra. Lagasíðan sýnir frumvörpin undir „Lögskýringargögn“.

## Heimildaskrá — 20 stærstu

| Heimild | `short_name` | Skjöl |
|---|---|---|
| Héraðsdómstólar | `heradsdomstolar` | 25.011 |
| Hæstiréttur (13.850 úr prentuðu dómasafni 1920–1998) | `haestirettur` | 26.080 |
| Landsréttur | `landsrettur` | 6.914 |
| Umboðsmaður Alþingis | `umbodsmadur` | 5.325 |
| Kærunefnd útlendingamála | `kaeruna_utlend` | 4.450 |
| Lögfræðiritgerðir (Skemman) | `logfraediritgerdir` | 4.311 |
| Yfirskattanefnd | `yfirskattanefnd` | 4.170 |
| Úrskn. velferðarmála – Almannatr. | `urvel` | 3.405 |
| Úrskn. umhverfis- og auðlindamála | `uua` | 2.981 |
| Kærunefnd húsamála | `knhus` | 2.016 |
| Úrskn. velferðarmála – Atvinnuleysistr. | `urvel_atv` | 1.864 |
| Mannanafnanefnd | `mannanafnanefnd` | 1.803 |
| Samkeppniseftirlitið | `samkeppni` | 1.650 |
| Kærunefnd útboðsmála | `kaeruna_utbod` | 1.412 |
| Málskotsbeiðnir Hæstaréttar | `malskotsbeidnir` | 1.284 |
| Persónuvernd | `personuvernd` | 1.240 |
| Úrskn. um upplýsingamál | `urnefnd_uppl` | 1.152 |
| Hugverkastofa | `hugverkastofa` | 1.108 |
| Úrskn. velferðarmála – Félagsþjónusta | `urvel_felag` | 993 |
| Innviðaráðuneyti | `innvida` | 838 |

Fullan lista má sækja beint:
```bash
psql "postgresql://geiri@localhost/lausnir_v2" -c "
select s.short_name, s.display_name, count(d.id) docs
from sources s left join documents d on d.source_id = s.id
group by 1,2 order by docs desc;"
```

`sources_catalogue.md` í rót geymir ítarlegri lýsingu á API-um hverrar heimildar. Fjöldi skjala og tímabil voru uppfærð úr grunninum 01.10.2026 (92.896 skjöl / 109 heimildir); tölur inni í *Athugasemdir*-dálkinum eru eldri. Sjá [09-gildrur](09-gildrur.md).

## Að bæta við nýrri heimild

Gátlisti úr `CLAUDE.md`:

```
[ ] SourceConfig færsla í engine/config/sources.py
[ ] COURT_ABBR ef þarf (fyrir PDF-útdrátt á dómstólsheiti)
[ ] Extractor-fall í engine/processors/extractor.py + skráð í _EXTRACTORS
[ ] Import-skripta: scripts/import_{short_name}.py
[ ] Prófa 3 skjöl í DB: case_number, verdict_type, aðilar, body_text ekki tóm
[ ] Staðfesta að ≥90% skjala séu án validation_errors
[ ] sources_catalogue.md uppfært
```

Til er sérsniðið Claude-skill, `lausnir-new-source`, sem keyrir 7-fasa verkflæði með staðfestingu notanda í hverjum fasa.

## Tímarit og fræðigreinar — flokkurinn `timarit`

Tíu heimildir, allar með `kind="journal"`, `case_number_is_title=True` (titill greinarinnar í `case_number`), `has_footnotes=True`, `parse_parties="none"`, `instance_tier=1`. Höfundar eru í `plaintiffs` (eins og hjá bókum). Greinin er skjalið, líka þegar PDF-ið er heilt hefti — heftið er klofið. `verdict_type` er tegund greinar: `Fræðigrein`, `Ritstjórnargrein`, `Ritdómur`, `Viðtal`, `Frétt`, `Dómareifun`, `Annað` (sjálfgefið `Fræðigrein`, Lögmannablaðið `Annað`).

| `short_name` | Heiti í `urlausn` | `issue_term` | Árg. 1 (aðeins til vara) |
|---|---|---|---|
| `timarit_logfraedinga` | Tímarit lögfræðinga | hefti | 1951 |
| `ulfljotur` | Úlfljótur | tbl. | 1947 |
| `ulfljotur_vefrit` | Úlfljótur vefrit | — (`cite_by_date`) | — |
| `logmannabladid` | Lögmannablaðið | tbl. | 1995 |
| `logretta` | Lögrétta | tbl. | 2004 |
| `logfraedingur` | Lögfræðingur | tbl. | — |
| `logbru` | Lögbrú | tbl. | — |
| `stjornmal_stjornsysla` | Stjórnmál og stjórnsýsla | tbl. | 2005 |
| `rannsoknir_lagadeild` | Rannsóknir í félagsvísindum | — | — |
| `fraedigreinar_ymsar` | (ekkert — stök rit) | — | — |

`JOURNAL_SOURCES` í `engine/config/sources.py` er listinn; `source_groups.py` smíðar flokkinn úr honum og `validate_catalog()` heldur „nákvæmlega einn flokkur“. Heimildayfirlitið í framendanum (`CatalogPage`) felur flokkinn (`EXCLUDED_KEYS`), því tímarit eru hvorki dómar né úrskurðir — leitarsían `scope=timarit` geymir hann áfram.

Magn og tímabil hverrar heimildar: [`sources_catalogue.md`](../../sources_catalogue.md) kafli 11.
