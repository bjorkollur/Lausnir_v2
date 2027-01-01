# 04 — Innflutningur

← [Wiki-forsíða](README.md)

## Grunnform import-skriptu

Hver heimild hefur `scripts/import_{short_name}.py`. Formið er alltaf það sama:

```python
# 1. Sækja hrágögn (GraphQL / REST / HTML-skröpun / PDF)
raw = fetch_from_api(page=N)

# 2. Draga út skipulögð gildi með SourceConfig
fields = Extractor(config).extract(raw)

# 3. Staðfesta ÁÐUR en geymt er — villur skráðar, skjali aldrei hent
errors = validate(doc, config)
doc.validation_errors = errors or None

# 4. Upsert í DB (á uq_doc_source_external)
await session.execute(pg_insert(Document).values(...).on_conflict_do_update(...))

# 5. Skrifa .md (RENDER-lag — má alltaf endurgera)
write_markdown(doc, config, vf=verdict_filename)
```

## Skriptuflokkar (61 alls í `scripts/`)

| Forskeyti | Fjöldi | Hlutverk |
|---|---|---|
| `import_*` | 23 | Sækja og flytja inn eina heimild |
| `backfill_*` | 13 | Endurvinna skjöl sem þegar eru í DB |
| `migrate_*` | 5 | Skemabreytingar (`ALTER TABLE`) |
| `sync_*` | 2 | Samstilla lagasafn / stjornarradid |
| `setup_*` | 2 | Búa til vísa (trigram, provisions) |
| Annað | 16 | `update_all`, `link_appeals`, greiningartól |

### Mikilvægustu backfill-skripturnar

| Skripta | Hvað hún gerir | Hvenær þarf að keyra |
|---|---|---|
| `backfill_fts_is.py` | BÍN-lemmar `body_text` → `fts_is` | **Eftir hvern innflutning** — annars finnst skjalið ekki í leit |
| `backfill_passages.py --source X` | Sníður `passages` fyrir skjöl með úreltan/vantandi `passage_hash` | **Eftir hvern innflutning** — keyrt sjálfkrafa af `update_all.py` (`passages_refresh`) |
| `backfill_cited_provisions.py` | Finnur lagatilvísanir í texta | Eftir innflutning ef lagaákvæðaleit á að virka |
| `backfill_case_type.py --missing-only` | Fyllir `case_type` þar sem hann vantar: island.is-tegundasían fyrir Hæstarétt/Landsrétt, málsnúmersforskeyti fyrir héraðsdóma, og lykilorða-varaleið (`--no-fallback` slepptu henni) fyrir það sem heimildin flokkar í enga tegund. Skrifar **aldrei** yfir geymt gildi | **Eftir hvern innflutning** — keyrt sjálfkrafa af `update_all.py` sem skref 3 (`case_type_refresh`) |
| `backfill_render_all.py --source X` | Endurgerir allar `.md` skrár | Eftir breytingu á renderer |
| `backfill_verdict_type.py` | Les `verdict_type` upp á nýtt úr orðalagi skjalsins sjálfs (Hæstiréttur, Landsréttur, héraðsdómstólar) og lagfærir röðina: tegund, `verdict_filename`, endurnefnd `.md`/`.pdf`, `pdf_path`-vísun og `passage_hash = NULL` | Einu sinni (keyrt 29.09.2026, 6.590 skjöl). Aftur aðeins ef reglan í `_detect_verdict_type` breytist — `--dry-run` og `--report` fyrst |
| `backfill_book_metadata.py` | Sækir ISBN/útgefanda/höfunda aftur | Eftir 2026-07-27 skemabreytinguna |
| `link_appeals.py` | Byggir `document_links` áfrýjunarkeðjuna | Eftir innflutning á dómstólum |
| `build_citations.py --all` | Dregur út og leysir tilvitnanir milli dóma (`citations` + afleiddar `cites`-brýr) fyrir öll úrelt skjöl (`citation_hash` vantar/stemmir ekki) | **Eftir hvern innflutning á dómstólaheimildunum sjö** — keyrt sjálfkrafa af `update_all.py` sem skref 6 (`citations_refresh`), sjá „Keyrsluröð" hér að neðan |
| `migrate_pdfstring_to_disk.py` | Tekur `pdfString` úr `raw_api_data` þegar PDF á diski er sannreynt byte-eins og skráir `pdf_sha256` og `pdf_path` í staðinn | **Eftir hvern innflutning á dómstólum** — keyrt sjálfkrafa af `update_all.py` sem skref 7 (`pdf_cleanup`) |
| `build_citations.py --relink-unresolved` | Endurleysir `unresolved`/`ambiguous` raðir gegn uppfærðum vísi, **án** endurdráttar | Eftir að nýtt markskjal (sem eldri tilvitnun vísaði ranglega óleyst á) bætist í safnið — keyrt sjálfkrafa af `update_all.py` strax á eftir `--all` (`citations_relink`) |

## `update_all.py` — heildarkeyrsla

```bash
uv run python scripts/update_all.py                 # fullur endurinnflutningur
uv run python scripts/update_all.py --new-only      # aðeins ný skjöl (hratt)
uv run python scripts/update_all.py --only haestirettur landsrettur
uv run python scripts/update_all.py --skip logfraediritgerdir
uv run --env-file .env python scripts/update_all.py --only urlausnir   # aðeins handvirkt, sjá neðar
```

Keyrir hverja heimild í röð, loggar í `$DATA_DIR/logs/update/{heimild}.log` (var `/tmp/lausnir_update/` til 01.10.2026, sem hreinsaðist við endurræsingu). Á eftir heimildunum koma fimm eftirvinnsluskref: `case_type_refresh` (3), `fts_refresh` (4), `passages_refresh` (5), tilvitnanir (6 — `citations_refresh` + `citations_relink`) og `pdf_cleanup` (7). `--skip` tekur líka við `case_type`, `fts`, `passages`, `citations` og `pdf` til að sleppa þeim.

**`pdf_cleanup`** (frá 26.12.2026) keyrir `migrate_pdfstring_to_disk.py`: tekur PDF-bætin sem innflutningur dómstólanna skilur eftir í `raw_api_data`, þegar skráin á diski er sannreynd byte-eins, og skráir `pdf_sha256` í staðinn. Skrefið telst misheppnað og birtist í lokasamantektinni ef eitthvert skjal hélt sínu, t.d. af því að skráin á diski er önnur; þá deila líklega tveir dómar skráarheiti. Sjá [09-gildrur](09-gildrur.md).

**`--new-only`** virkar aðeins fyrir heimildir í `_NEW_ONLY_CAPABLE` (19 heimildir). Þær styðja allar að hætta um leið og þekkt skjal finnst — t.d. `umbodsmadur` byrjar á `max(id)+1` og hættir eftir 50 samfelld 404, `fjolmidlanefnd` les WP REST í dagsetningarröð og hættir við fyrsta þekkta færslu. Stjornarradid-heimildir sleppa þekktum skjölum sjálfgefið.

**Landsréttur og héraðsdómstólar lesa 12 mánuði aftur** (`_TWELVE_MONTHS_BACK`, frá 25.12.2026). Með `--new-only` keyra þeir `import_island_missing.py --source … --days 366` í stað þess að hætta við fyrstu þekktu síðu, því þeir birta dóma seint undir eldri dagsetningu. Um 95 síður hjá Landsrétti og 130 hjá héraðsdómstólunum, ein á tveggja sekúndna fresti. Heildarkeyrsla án `--new-only` notar áfram `import_landsrettur.py` og `import_heradsdomstolar.py`.

**Auðkenning:** allar tengingar kynna sig sem `USER_AGENT` úr `engine/processors/http_utils.py`, líka Playwright-vafrinn, og senda enga `Referer`-línu (frá 25.12.2026; áður sagðist `make_client()` vera Chrome). Hafni vefur því nafni hefur hann hafnað okkur, og þá á ekki að skipta um nafn. `tests/test_http_utils.py` gætir þess að engin ný tenging gleymist.

**Aðeins þegar beðið er um það:** heimildir í `_BY_NAME_ONLY` (nú `urlausnir`) keyra aldrei í heildarkeyrslu, hvorki fullri né `--new-only`, heldur eingöngu þegar þær eru nefndar með `--only` (ákvörðun notanda 25.12.2026).

## Checkpoints

`checkpoints/{heimild}.json` — 21 skrá. Geymir framvindu innflutnings svo hægt sé að halda áfram eftir hrun án þess að byrja upp á nýtt.

## Tilvitnanir milli dóma — `build_citations.py`

Byggir `citations` (tafla, spec `2026-09-29-citations-design.md`) og afleiddar `cites`-brýr í `document_links`. Hreinn útdráttur (`engine/processors/citations.py`) og leysari (`engine/processors/citation_resolver.py`) keyra án gagnagrunnstengingar; skriftan sjálf annast lestur/skrif og `multiprocessing.Pool` (sama mynstur og `backfill_passages.py` — útdráttur í vinnsluferlum, skrif í aðalferli).

**Keyrsluröð eftir innflutning:**

```
backfill_passages.py  →  build_citations.py --all  →  build_citations.py --relink-unresolved
```

`update_all.py` keyrir þetta **sjálfkrafa sem skref 6** (á eftir `passages_refresh`, skref 5): fyrst `build_citations.py --all` (`citations_refresh`), svo `build_citations.py --relink-unresolved` (`citations_relink`), hvort í sinni loggskrá undir `$DATA_DIR/logs/update/`. Eins og önnur skref stöðva þau ekki keyrsluna þótt þau mistakist — villan er logguð og birtist í lokasamantektinni. `--skip citations` sleppir báðum.

Ástæðan: `build_citations.py` les `summary`/`body_text`/`lower_body_text` beint af `documents`, ekki af `passages`, svo röðin er ekki um gagnaháð milli þeirra tveggja — en efnisgreinarnar verða að vera í lagi **áður** en tilvitnanir eru byggðar, því birtingarlagið (API/framendi/MCP) finnur `anchor` fyrir hverja tilvitnun með því að fletta `char_start` upp í `passages` (sjá `citations`-töfluna í [02-gagnagrunnur](02-gagnagrunnur.md), „Hvers vegna enginn `passage_id`"); úreltar efnisgreinar þar myndu birta ranga eða vantandi `anchor` fyrir annars réttar tilvitnanir. `--relink-unresolved` keyrir síðast og eingöngu gegn `unresolved`/`ambiguous` röðum, án nokkurs endurdráttar — gagnlegt eftir að nýtt skjal bætist í safnið sem eldri tilvitnun vísaði á en gat ekki leyst á sínum tíma.

**Staleness** virkar eins og `passage_hash`: `--all` (sjálfgefið) vinnur aðeins skjöl þar sem `documents.citation_hash` vantar eða stemmir ekki við núverandi `sha256(summary ‖ body_text ‖ lower_body_text)` (`STALE_WHERE` í `citation_build.py`); `--force` vinnur líka óúrelt skjöl.

**Valkostir** (`--help`):

| Valkostur | Þýðing |
|---|---|
| `--all` | Öll úrelt skjöl (`citation_hash` vantar/stemmir ekki) |
| `--force` | Með `--all`/`--source`: einnig óúrelt skjöl |
| `--source SHORT_NAME` | Takmarka við eina heimild |
| `--doc UUID` | Eitt tiltekið skjal |
| `--since YYYY-MM-DD` | Aðeins skjöl með `document_date` frá og með dagsetningunni |
| `--relink-unresolved` | Endurleysa `unresolved`/`ambiguous`/`pre_coverage` raðir án útdráttar |
| `--dry-run` | Draga út + leysa, prenta samantekt, skrifa ekkert |
| `--limit N` | Hámarksfjöldi skjala |
| `--workers N` | Fjöldi vinnsluferla, sjálfgefið `cpu_count() - 1` |

Keyrsla #2 (29.09.2026, eftir lagfæringar á útdrætti og leysara): 44.513 skjöl, 60.669 `citations`-raðir, 22.868 `cites`-brýr, 0 villur, 409 s með 8 vinnsluferlum. Full sundurliðun eftir stöðu/lagi/dómstólapörum: „Niðurstöður keyrslu" í `docs/superpowers/plans/2026-09-29-citations.md`.

## Sérstakar pípur

### Neðanmálsgreinar — aðeins fræðirit

`SourceConfig.has_footnotes=True` (aðeins `logfraediritgerdir` og `logfraedibaekur`). Dómar og úrskurðir hafa engar neðanmálsgreinar og snerta þetta ekki.

**Vandinn:** neðanmálsgrein er þrennt aðskilið á síðunni — yfirskrifað tákn í meginmáli, samsvarandi tala í neðanmálsblokkinni, og texti greinarinnar. `pdftotext` (sem ritgerðirnar notuðu) og `page.extract_text()` lesa blokkina **dálk fyrst**, svo tölurnar koma aðskildar frá textunum (`1\n2\n3\n4` og svo fjórar setningar). Pörunin er þá glötuð.

**Lausnin** (`parse_pdf(footnotes=True)`): endurbyggt út frá staðsetningu orða, svo hver tala helst á sömu línu og sinn texti.

| Merki | Gildi (dæmigert) |
|---|---|
| Meginmál | 10–11 pt |
| Neðanmálstexti | 9 pt, neðri helmingur síðu |
| Yfirskrifað tákn | 6–7 pt, ~3,6 pt ofan grunnlínu |
| Framhaldslína | inndregin (x0 > vinstri jaðar blokkar) |

Skilar GFM: `[^1]` í meginmáli, `[^1]: skýring` í lokin.

⚠️ **Línuhópun þarf vikmörk.** Yfirskrifað tákn situr ofan við grunnlínu, svo `round(top)` setur það á sína eigin línu og þá þekkist það ekki lengur. `_LINE_CLUSTER_TOLERANCE = 5.0` leysir þetta (línubil er 10–14 pt). Án þess fundust aðeins 13 af 28 táknum í prófskjali; með því 25 af 28.

Endurvinnsla: `scripts/backfill_footnotes.py --source X [--redo]`. Les PDF af diski (sækir ekkert aftur). Ritgerða-PDF bera enn nöfn frá því fyrir skráarnafnabreytingu, svo þau eru fundin með `thesis_stem()` — ekki `verdict_filename`.

### Fjórar gildrur sem kostuðu texta (allar leystar)

| Gildra | Afleiðing | Lausn |
|---|---|---|
| Yfirskrifað tákn situr ofan grunnlínu | `round(top)` setti það á eigin línu → þekktist ekki | `_LINE_CLUSTER_TOLERANCE = 5.0` |
| Blokkatilvitnanir eru **líka** í minna letri | Lagatilvitnanir og álit **eyddust** (4.728 stafir í einu skjali) | Neðanmálsblokk = samfelld runa **neðst** á síðu (`_footnote_block_start`), ekki „smátt letur í neðri helmingi“ |
| Línur sem tilheyra grein af fyrri síðu | Þeim var hent þegjandi → **12% textatap** í safnriti | `_parse_footnote_lines` skilar þeim sem „leftovers“ og þær fara aftur í meginmálið |
| Rangstærður texti | 1.263 setningar urðu að fyrirsögnum | Fyrirsögn er **1–2 línur** (`_heading_line_indexes`); lengdarmörk duga ekki |

### Safnrit: númering endurræsist

Afmælisrit og tímaritshefti númera hverja grein frá 1. Í einu 682 síðna safnriti voru **1.053 tilvísanir en aðeins 121 einstakt númer** (`[^3]` kom 21 sinni). Skjalsvíð `[^n]` tenging hefði sent lesandann á ranga grein í 20 af 21 tilviki.

`_numbering_restarts()` greinir þetta (hlutfall einstakra númera < 0,5). Þá eru greinarnar **dregnar út úr meginmálinu og settar í blokk undir hverri síðu** (`> 30. ...`) — þær slíta ekki setningar, en fá engar tenglar.

Ritgerðir eru einshöfundaverk og sleppa: af 400 könnuðum sýndu aðeins 8 (2%) einhverja endurtekningu, allar vægar.

### Öryggisvarnir

- `parse_pdf` fellur aftur í ótengda meðferð ef númering endurræsist
- `import_baekur.extract_text()` og `import_logfraediritgerdir.pdf_bytes_to_text()` hafna fótnótuumferð sem skilar <97% af venjulegum útdrætti
- `backfill_footnotes.py` sleppir skjali sem myndi styttast (`_MIN_LENGTH_RATIO = 0.97`) og skráir það sem `shrunk`

### PDF-heimildir (Hæstiréttur, Landsréttur, Héraðsdómstólar)

`processors/pdf_parser.py` með `pdfplumber`:
- `parse_pdf(bytes, crop)` — texti með fyrirsagnaskynjun (stærð eða letur skv. `PdfCrop`)
- Töfluskynjun: `_is_data_table()` → `_table_to_markdown()`
- `_collapse_spaced_letters()` lagar `S T E F N A` → `STEFNA`
- `docling_ocr_pdf(bytes, timeout)` — OCR-varaleið þegar textalag er tómt

### Prentuðu dómasöfnin — `import_domasafn.py` (24.12.2026)

Hæstaréttardómar 1920–1998 og Félagsdómur 1939–1999 koma úr skönnuðum bindum í `Lausnir_Data/Urlausnir/Domstolar/` (**aðeins lesin, aldrei breytt**) og efnisskrá urlausnir.is (`raw/urlausnir/{409,949}/listi.json`), sem segir á hvaða blaðsíðum hver úrlausn stendur. Yngri úrlausnir koma af vefjum dómstólanna og eru ekki teknar hér.

```
read_domasafn.py      línur og staðsetning þeirra í hverju bindi → cache/domasafn/*.json (Tesseract þar sem textalag vantar)
import_domasafn.py    bindi + efnisskrá → documents (--source, --years 1964, --dry-run)
backfill_passages.py --source haestirettur ; … felagsdomur
build_citations.py --all ; build_citations.py --relink-unresolved
backfill_cited_provisions.py --source haestirettur --missing-only ; … felagsdomur
```

Klippingin er í `engine/processors/domasafn.py` (hrein föll, prófuð): blaðsíðutöl → úrlausnir → haus, meginmál og dómur undirréttar. Úrlausn sem klippist ekki hreint er **ekki** flutt inn heldur skráð í `cache/domasafn/skipped-*.json`. Þar eru nú sex: þær eiga engan eigin texta í bindinu, aðeins neðanmálsgrein um samhljóða dóm (1927 bls. 508 og 1928 bls. 800).

Sérkenni raðanna: `external_id = domasafn-409-<id>`, `volume` = ártal bindis, `page_start`/`page_end`, `page_offsets` fyrir **bæði** lögin (`"layer": "lower_body"` á færslum undirréttardómsins) og `raw_api_data.scan` = bindi og síður. `case_numbers` geymir öll númer sameinaðra mála; `case_number` er það sem fyrst er prentað. `case_type` er lesið úr prentinu, því island.is flokkar þessa dóma ekki.

### Úrskurðir nefnda frá urlausnir.is — `import_urlausnir.py` (25.12.2026)

Úrskurðarnefnd í vátryggingamálum 1999–2016 og úrskurðarnefnd um viðskipti við fjármálafyrirtæki 2001–2016 koma frá urlausnir.is, yngri mál af nefndir.is (`import_nefndir.py`). Þaðan koma líka álit kærunefndar lausafjár- og þjónustukaupa 2006–2019 (sjá neðar); yngri mál koma af vef arftakans (`import_kaeruna_voruthjonusta.py`). **Mörkin eru ártal málsnúmersins** (`BODIES`), svo tvær heimildir geta aldrei átt sama málið. Málskotsnefnd námsmanna kemur eingöngu þaðan og hefur engin mörk. Keyrt handvirkt:

```
uv run --env-file .env python scripts/update_all.py --only urlausnir
```

`sync_urlausnir.py` sækir skrá hverrar nefndar og þá texta sem vantar á diskinn (2 sek. á milli beiðna), flytur inn, og `update_all.py` uppfærir leitina á eftir. Lásinn `raw/urlausnir/.lock` hindrar að tvær sóknir gangi í einu. Ný nefnd bætist við með einni línu í `BODIES` og eigin lestri á haus ef snið hennar er annað.

- **Slitin orð:** um 47.000 orð í textunum voru slitin af PDF-lesaranum („va nrækslu“, „199 9“). `engine/processors/broken_words.py` límir þau saman með BÍN sem dómar (mælieining á undan orði, „1,33 g af“, er ekki hálft orð): aðeins þegar brot sem er ekki orð verður að orði. Mælt 25.12.2026: um 91% nást, og 44 límingar í 375.000 orðum af heilum texta, flestar réttar. Fjöldinn er í `raw_api_data.mended_words`; upphaflegi textinn er óbreyttur á diski.
- **Málsnúmer:** prentað númer víkur fyrir númerinu í skráarheiti þegar annað mál á það (213/2012 → 213/2013, 392/2015 → 392/2014); prentaða númerið er í `case_number_printed`. Endurupptökur (`reopened`, lykilorðið „Endurupptaka“) halda númeri málsins, svo sama númer getur átt tvo úrskurði.
- **Dagsetning:** dagsetning skrárinnar gildir nema hún sé á undan því að málið barst og undirskriftin segi annað. Í 49 úrskurðum er ártalið rangt í frumritinu sjálfu (oftast fyrra ár í janúarúrskurðum); þar stendur dagsetningin óbreytt en `validation_errors` segir frá.
- **Reifun** er ágreiningslínan úr haus og niðurstaðan; lykilorð eru tegund vátryggingar.

**Kærunefnd lausafjár- og þjónustukaupa** (1.145 álit, 2006–2019) varð kærunefnd vöru- og þjónustukaupa í ársbyrjun 2020 og er því undir `kaeruna_voruthjonusta` (KVÞ.), með tegundina „Álit“ og forskeytið „M-“ eins og nefndin skrifaði það: „KVÞ. M-46/2011 9. nóvember 2011 – Álit“.

- **Sama álit undir tveimur númerum:** níu sinnum birti nefndin sama skjalið aftur undir röngu númeri (2/2015 líka sem 1/2015). `published_twice` sleppir þeim: álitið ber sjálft númer annars máls sem er á skrá sama dag. Álitin sem áttu að vera undir þeim númerum (70/2012, 1/2015, 85/2017, 57/2018, 37/2018, 45/2018, 80/2018, 99/2018 og 25/2019) eru því ekki til á urlausnir.is.
- **Málsnúmer:** skráin er rétt og prentið með rangt ártal, nema þegar skráin á tvö álit undir sama númeri eða skráarheitið styður prentið (6/2008 → 6/2009, 84/2018 → 84/2017).
- **Reifun** er það sem beðið var um (I. kafli) og álitsorðið, orðrétt. Kafla sem inniheldur kennitölu er sleppt í reifun.

**Málskotsnefnd Menntasjóðs námsmanna** (`malskotsnefnd_namsmanna`, MSKN., 499 mál frá 2000) tekur yfir tvo aðila á urlausnir.is: málskotsnefnd LÍN (390346, „L-mál“) og arftaka hennar (390345, „M-mál“ frá haustinu 2020). Enginn annar innflutningur sækir þau, svo ný mál koma aðeins með `--only urlausnir`.

- **Texti:** vefsíður, ekki PDF, svo orð eru ekki límd saman (`mended_words` = 0). Inndregin lína byrjar efnisgrein; kunnar fyrirsagnir verða `## `, og þannig þekkir leitin málsatvik, sjónarmið, niðurstöðu og úrskurðarorð.
- **Númer:** „L-07/2011“ og „L-7/2011“ er sama málið; geymt án núllsins. Fimm mál voru á skrá undir báðum myndum og eru tekin einu sinni (`listed_twice`).
- **Dagsetning:** ellefu úrskurðir bera ártal ársins á undan. `loan_date` færir þá um ár þegar vikudagurinn í textanum stemmir aðeins þannig **og** textinn nefnir tvær eða fleiri dagsetningar þar á milli; upphaflega dagsetningin er í `date_printed`. L-13/2009 er óleyst og merkt í `validation_errors`.
- **Lykilorð** er efnisflokkurinn í fyrirsögn úrskurðarins; 25 mál hafa engan.
- **Vantar:** sex mál eru á skránni án texta: L-45/2010, L-4/2011, L-29/2011, L-50/2012, L-15/2015 og L-7/2016.

### Dómstóll Evrópusambandsins — `import_urlausnir.py --source esb_domstollinn` (25.12.2026)

Dómar frá 1954 til dagsins í dag, allir á ensku (`lang = 'en'`), úr stofnun 635 á urlausnir.is. Ein heimild fyrir allt safnið; bókstafur málsnúmersins segir til um dómstólinn: C- er Dómstóllinn, T- Almenni dómstóllinn, F- Starfsmannadómstóllinn (2005–2016). Til 1989 var enginn bókstafur („95/78“). Tilvitnun: „ESBd. C-602/22 P 11. desember 2025 – Dómur“. Kemur aðeins með `--only urlausnir`, eins og annað þaðan.

`engine/processors/cjeu.py` les textana, sem eru vefsíður af EUR-Lex og Curia í fimm sniðum eftir tímabilum, og skilar þeim öllum í einu sniði: `## ` fyrirsagnir og hver málsgrein dómsins sem eigin blokk, „N. Texti“, svo leitin vitni í málsgrein.

- **Málsgreinanúmer:** aðeins númer dómsins sjálfs byrja blokk. Tilvitnuð ákvæði, upptalningar og dómsorð fylgja á eftir línuskilum innan blokkar, og númer í reifun eru skrifuð „1)“, svo þau verði ekki að röngum akkerum. `_best_chain` velur öruggustu hækkandi röðina og fylgir útdráttum sem hlaupa úr 12 í 57. Dómar frá því fyrir um 1970 hafa engin númer.
- **Rangur texti:** um tuttugu mál geyma texta um annað mál (T-73/21 geymir þýskan dóm frá 2018, T-54/02 yngri dóm í sama máli). Þeim er sleppt og þau talin upp í keyrslunni. Texti telst réttur þegar málsnúmerið er í upphafi hans eða dagsetning dómsins í honum.
- **Dagsetning:** dagsetning dómsins sjálfs gildir umfram skrána (`date_listed` geymir hina), nema ártalið í ECLI sýni að prentvillan sé í dómnum (`settle_day`).
- **Tegund** er lesin úr titlinum; skráin kallar nær alla dóma „úrskurð“.
- **Sameinuð mál:** öll númer eru í `raw_api_data.case_numbers`. Tvö eða þrjú eru í málsnúmerinu („C-6/90 og C-9/90“), fleiri verða „C-46/93 o.fl.“.
- **Reifun** er dómsorðið. **Lykilorð** eru efnisorð dómsins; flest mál frá því fyrir 1979 hafa engin.
- **Aðeins reifun birt:** um 1.650 dómar, flestir frá 2006–2012, voru aðeins birtir sem stutt reifun á ensku (`summary_only`). Þar vísa „see para. 95“ í heildartexta sem er ekki hér.
- **Dómsorðið vantar í 72 dóma**, flesta frá 2003 og vorinu 1996: texti urlausnir.is fer beint úr „hereby rules:“ í nöfn dómaranna. Þar er reifunin tóm, `raw_api_data.operative_missing` er satt og `validation_errors` segir frá. Dómsorðið er á EUR-Lex (`url`).
- **Slitnar setningar:** frá um 2012 stóðu skáletruð orð (nöfn dóma, latína) í eigin línu í frumtextanum. `_put_together` setur setninguna saman aftur, en liðir í upptalningu og nöfn dómara halda sínum línum. Myndir af vörumerkjum fylgja ekki textanum.
- **Sleppt úr textanum:** efnisyfirliti, tilkynningum, og skýrslu framsögumanns eða áliti aðallögsögumanns sem er prentað á undan dómnum.
- **Vantar:** 4.346 mál eru á skránni án texta, þar af 3.217 frá Almenna dómstólnum.

Prófun áður en öllu er hleypt af stað: `--sample 100` tekur dóma með jöfnu millibili yfir allt tímabilið. Endurkeyrsla skrifar aðeins það sem hefur breyst.

### Smærri aðilar frá urlausnir.is — `import_urlausnir_smaerri.py` (25.12.2026)

Sjö aðilar sem við eigum enga aðra heimild um (Tollstjóri, Ríkistollanefnd, nefnd um eftirlit með lögreglu, Óbyggðanefnd, nefnd um dómarastörf, Endurskoðendaráð, reikningsskila- og upplýsinganefnd) og það sem vantaði í heimildir sem fyrir voru (ráðuneytin, EFTA-dómstóllinn, eftirlitsnefnd fasteignasala, kærunefnd útlendingamála). Hver aðili hefur sinn lesara í `engine/processors/smaerri_nefndir.py`.

- **Systurmál:** fimm úrskurðir eru nær samhljóða úrskurði sem við áttum (annar bátur, annar aðili, önnur sekt) en þó aðrir úrskurðir. Þeir voru lesnir saman og eru taldir upp í `SISTERS`.
- **Samanburður:** úrlausn sem á heima í eldri heimild er borin saman við **allan** texta hennar (fjögurra orða runur, 80%), óháð dagsetningu, því dagsetningar í lista urlausnir.is eru ekki alltaf réttar. Úrskurðir ráðuneyta eru bornir saman þvert á allar ráðuneytaheimildirnar.
- **Hvert ráðuneytisúrskurður fer** ræðst af `cname` í slóðinni á stjornarradid.is. `external_id` er auðkenni ráðuneytisins sjálfs, svo venjulegi innflutningurinn hittir á sama skjal.
- Uppfærist með `update_all.py --only urlausnir`; aðeins aðilarnir sjö eru sóttir þar.

### Dómar sem vikulega uppfærslan missti af — `import_island_missing.py` (25.12.2026)

Vikulega uppfærslan las áður nýjustu síður island.is og hætti við fyrstu síðu sem hún þekkti. Úrskurður sem birtist seint með eldri dagsetningu varð því eftir: 442 frá Landsrétti og 337 frá héraðsdómstólunum. Listi urlausnir.is segir hverja vantar, en úrlausnin sjálf er sótt á island.is með sama auðkenni og vikulega uppfærslan notar, ein á tveggja sekúndna fresti og undir okkar eigin `User-Agent`. Auðkenni úrlausna sem dómstóllinn hefur tekið af vefnum (72 þann 25.12.2026) eru í `cache/island/gone.txt` og ekki er spurt um þær aftur nema skránni sé eytt. Með `--days` er listi dómstólsins sjálfs lesinn; úrlausn sem er á honum en svarar 404 fer **ekki** í þá skrá, því island.is svarar öllu með 404 á meðan ný útgáfa vefsins fer upp. Inn fóru 433 frá Landsrétti og 325 frá héraðsdómstólunum. Auðkennið í gömlu slóðunum á heradsdomstolar.is og landsrettur.is er það sama og á island.is, án `g-`.

**Ný úrlausn undir gömlu auðkenni:** island.is setur stundum nýja úrlausn Landsréttar undir auðkenni eldri úrlausnar í sama máli. Með `--days` er dagsetningin á listanum því borin saman við þá sem við höfum (`reissued`); sé hún önnur er úrlausnin sótt og sú eldri geymd sem `{auðkenni}~{dagsetning}` með tengingum sínum (`_archive_replaced_ruling`, PR #4). Dagsetning sem við höfum sjálf leiðrétt telst ekki breyting. Þegar ekki er víst að um aðra úrlausn sé að ræða (engin `pdf_sha256` eða sama PDF; öll 6.914 skjölin höfðu hana 26.12.2026 og `pdf_cleanup` í `update_all.py` skráir hana fyrir nýja dóma) er engu breytt og viðvörun skráð. Fimm af 860 úrlausnum síðustu 12 mánaða vantaði af þessum sökum 25.12.2026.

### Dómar sem eru horfnir af island.is — `import_withdrawn_rulings.py` (25.12.2026)

Af úrlausnunum 72 eru 39 til með texta hjá urlausnir.is, allar frá héraðsdómstólunum, og notandinn ákvað 25.12.2026 að sækja þær þangað. Inn fóru **34**. Hinar 33 (14 frá Landsrétti, 19 frá héraðsdómstólunum) eru þar aðeins á lista.

- **Sleppt:** tvær prufufærslur („Bara prufa“), tveir dómar sem eru hér undir öðru auðkenni og eldri útgáfa S-69/2014. Dómstóllinn birtir stundum dóm aftur með afmáðum nöfnum og tekur eldri útgáfuna niður; þá er sú yngri látin gilda.
- **Sami dómur eða nýr?** Sama málsnúmer og sami dagur, eða sama málsnúmer og nær sami texti, telst sami dómur, nema málið hafi verið dómtekið á öðrum degi. Mál sem er vísað heim getur fengið nær samhljóða dóm aftur (E-445/2024).
- `external_id` er auðkennið á island.is, svo dómurinn kemur ekki inn tvisvar verði hann birtur aftur. `validation_errors` segir að hann sé ekki lengur birtur þar. Lykilorð, reifun og PDF vantar.
- Textalag PDF-skjalsins slítur orð, tölur og ártöl („g egn“, „202 5“, „1. 238 . 76 0 krónur“) og týnir reitunum þar sem nöfn eru afmáð; `, ,` verður `, […],` eins og á island.is.

### Lagasafn

`sync_lagasafn.py` + `processors/lagasafn_parser.py`. Sækir ZIP af HTML frá Alþingi, þáttar í skipulögð ákvæði:
```json
provisions: [{num: 218, suffix: "a", text: "...", sub: [{num: 1, text: "..."}]}]
```
Hver kafli (1–48) er sín eigin „heimild" (`lagasafn_01` … `lagasafn_48`).

**Hvaða lög eru gildandi.** Listi Alþingis yfir lög eftir númeri (`lagas.nr.html`) ræður því hvaða lög eru gildandi. Kaflayfirlitin (`01.html`–`48.html`) ráða aðeins kaflanum (`build_law_map()`).
- Kaflayfirlitin tengja líka á sum brottfallin lög. Breytingalög geta t.d. vísað til brottfallinna grunnlaga (1966080 í 31. kafla), og stundum stendur gömul færsla eftir (2005132 í 38. kafla). Þess vegna dugar kaflakortið ekki eitt og sér.
- Ný lög birtast á númeralistanum áður en þau fá kafla. Þau fara í `lagasafn_00` („Ný lög utan kafla“). Sync færir þau sjálfkrafa í rétta kaflaheimild þegar Alþingi raðar þeim, líka ef HTML-skráin er óbreytt (`move_law`).
- Heimildarröðin `lagasafn_00` er stofnuð sjálfkrafa við fyrstu notkun (`ensure_sources`).
- 11.11.2026 bættust þannig við fjögur ný lög, 54/2026, 77/2026, 85/2026 og 76/2024, og tvö brottfallin lög, 80/1966 og 132/2005, voru felld brott. Eftir það eru 917 lög í gagnagrunninum, jafnmörg og á númeralistanum í útgáfu 158a.

**Lagnúmer (`case_number`).** Þetta er lesið úr hausnum: `2015  nr. 45  8. júlí` → `45/2015`. Eldri lög sleppa „nr.“ (`1993  37  30. apríl` → `37/1993`). Fyrsta `<strong>` er borðinn „Lagasafn.“, svo þáttarinn prófar allar þar til haus finnst.
- Forn lög hafa ekkert númer (`1687    15. apríl`) og fá `NULL`. Tala sem endar á punkti er dagur, ekki númer, og talan í skráarnafninu er innra auðkenni Alþingis.
- Skráarnafnið (`ááááNNN`) er aðeins notað ef enginn haus finnst.
- `sync_lagasafn.py` þáttar líka óbreyttar skrár og lagfærir `case_number` og `document_date` ef þáttarinn les þau öðruvísi en geymt er (`misfiled`). Breytist númerið er `fts_is` núllað og `backfill_fts_is.py` keyrt á eftir. Fyrir 4.11.2026 vantaði númer á 422 lög, þar á meðal stjórnsýslulög og stjórnarskrá.
- **Brottfallin lög.** Lög sem detta af númeralistanum eru merkt brottfallin (`in_force = false`) en ekki eytt, því eldri úrlausnir vitna í þau. Venjuleg leit sýnir þau ekki nema beðið sé um það (`include_repealed`). Komi lögin aftur á listann fá þau `in_force = true`.
  - Sync neitar að merkja lög brottfallin ef það á við um fleiri en 5% laganna, því þá er ZIP-skráin líklega ófullkomin.
  - Alþingi uppfærir listann aðeins með nýrri útgáfu, fáeinum sinnum á ári. Lög sem birt lög hafa fellt úr gildi í millitíðinni eru talin upp í `REPEALED_AHEAD` í `sync_lagasafn.py`, með númeri laganna sem felldu þau brott. **Þeim lista er haldið við í höndunum:** ekkert finnur slík lög sjálfkrafa. 1.1.2027 voru þau sjö: 132/1999, 50/2014, 36/1992, 30/2018, 3/2003, 26/2021 og 155/1998. Færsla má hverfa þegar lögin eru dottin af lista Alþingis.
  - 4.11.2026, áður en merkingin kom til, voru 11 lög felld brott handvirkt, t.d. 19/1997 og 88/2011. Afrit þeirra er í `snapshots/lagasafn_brottfallin_2026-11-04/`: `*.jsonl` er hrein JSONL, en `*.copytext` er upphaflega COPY-útgáfan, sem tvöfaldar bakstrik.
- **Vikuleg uppfærsla** (frá 1.1.2027): `update_all.py` keyrir `sync_lagasafn.py` á undan reglugerðum og lögskýringargögnum, sem tengjast lögunum. Óbreytt útgáfa er ekki sótt aftur. Mistakist að lesa einhver lög, eða neiti sync að merkja, telst skrefið misheppnað og sama útgáfa er reynd aftur í næstu viku.
- **Í höndunum:** `uv run --env-file .env python scripts/update_all.py --only lagasafn` uppfærir líka leitina. `sync_lagasafn.py --force --dry-run` segir aðeins hvað myndi breytast.
  - Úr möppu af HTML-skrám (t.d. niðurhalaðri útgáfu): þjappaðu fyrst í zip (`cd mappa && zip -qr /tmp/l.zip .`) og keyrðu með `--zip-file`.

### Reglugerðir

Söfnun og innflutningur eru aðskilin. `fetch_reglugerdir.py` skrifar aðeins á disk (`{RAW_DIR}/reglugerdir/`), og `import_reglugerdir.py` les allt af disknum í hvert sinn (~2 mín). Áætlunin og saga söfnunarinnar eru í `docs/reglugerdir-aaetlun.md`.

**Bil milli beiðna er skilyrði leyfisins:** api.reglugerd.is 5 s, www.reglugerd.is 5,5 s, Stjórnartíðindi 1 s. Aldrei fleiri en ein keyrsla á hvern hýsil í einu.

**Vikuleg samstilling:** `update_all.py --only reglugerdir` (eða í heildarkeyrslunni) keyrir `sync_reglugerdir.py`:
1. `fetch_reglugerdir.py sync`:
   - Listi gildandi reglugerða sóttur aftur. Sá fyrri er geymdur í `catalog/history/`. Ef nýi listinn er meira en 5% styttri er hætt, því það er brotið svar en ekki brottfall.
   - `/regulations/newest` lesið þar til tvær síður í röð hafa ekkert nýtt.
   - API-ið spurt um: nýjar reglugerðir; þær sem nýju reglugerðirnar breyta eða fella brott (`effects`); gildandi reglugerðir með ófærðar breytingar (`pending`); nýlegar (90 dagar) sem API-ið hefur ekki enn texta fyrir; og fjórðung hinna gildandi án API-texta (dreift eftir númeri, svo hver kemur aftur á fjögurra vikna fresti). Samtals ~550 beiðnir, ~50 mín.
   - Svar sem hefur breyst kemur í stað þess eldra, sem er geymt í `api/history/{id}.{dags}.json`.
   - Auglýsingar ársins í Stjórnartíðindum (í janúar líka fyrra árs) og PDF nýrra reglugerða.
   - Birtingardagur reglugerða sem upptalningin nær ekki til, í `catalog/stjt_days.json`. Hún tekur aðeins tegundina REGLUGERÐ, en hafnarreglugerðir eru sértegund og nokkrar voru birtar sem AUGLÝSING. Spurt er einu sinni um hvert númer.
2. `import_reglugerdir.py`: allar reglugerðir. Þær sem detta af gildandi listanum fá `in_force = false`.
   - **API-ið er á eftir Stjórnartíðindum.** Það hefur engu bætt við síðan 20.10.2026. Reglugerð sem Stjórnartíðindi birtu eftir nýjustu reglugerðina á skrá API-sins kemur inn með birtum texta og telst gildandi (`stjt_lag_rows`). Þegar API-ið nær henni tekur texti þess við. Tengsl slíkra reglugerða við aðrar reglugerðir (`amends`) koma ekki fyrr en þá, því þau eru lesin úr API-inu.
3. `link_reglugerdir.py`: tengslin (`amends`, `repeals`, `authorized_by`) byggð upp aftur.
4. `backfill_cited_provisions.py --source reglugerdir`.

Síðan sér `update_all.py` um `fts_is`, efnisgreinar og tilvitnanir eins og fyrir aðrar heimildir.

**Prentuðu bindin, B-deild 1930–2000** (aðeins í höndunum): `read_bdeild.py --years 1962` les bindin og skrifar eina skrá á reglugerð í `raw/reglugerdir/bdeild/`; `import_reglugerdir.py` tekur þær með, líka í vikulegu keyrslunni. Öll árin eru inni frá 26.12.2026: 9.856 reglugerðir og reglur, þar af 7.331 sem á texta hvergi annars staðar.
   - Bindin 1930–1944 þarf fyrst að lesa með Tesseract: `read_stjornartidindi.py --section B --years 1935`.
   - Það sem ekki var hægt að nota er í `cache/stjornartidindi/skipped-b-*.json`. Leiðréttingar fara í `scripts/bdeild_corrections.json`; skráin fyrir A-deild gildir ekki hér.
   - **`import_reglugerdir.py` eyðir engu.** Fái reglugerð annað númer í leiðréttingunum situr sú gamla eftir og þarf að fara í höndunum (128/1962 varð 123/1962).
   - Eftir innflutning: `backfill_fts_is.py`, `backfill_passages.py`, `backfill_cited_provisions.py` (allar með `--source reglugerdir`) og `link_reglugerdir.py`, ein í einu.
   - Hönnunin: `docs/superpowers/specs/2026-12-26-bdeild-reglugerdir-design.md`.

### Stjornarradid

`sync_stjornarradid.py` + `import_stjornarradid.py --source X [--cid N]`. Ein sameiginleg skripta fyrir ~17 ráðuneytis-/nefndarheimildir sem allar deila sama vefkerfi. Merktar með `stjornarradid_source=True` í `SourceConfig`.

### Lögfræðibækur — dropfolder

Eina heimildin **án ytra API**. Notandi hendir PDF í `{DATA_DIR}/dropfolder/`, svo:

```bash
uv run python scripts/import_baekur.py --dry-run   # prófa fyrst
uv run python scripts/import_baekur.py
```

Pípan:
1. `extract_text()` — `parse_pdf()` með 30 mín OCR-varaleið (bækur eru hundruð síðna)
2. `resolve_book_metadata()` — þrepaskipt: **ISBN úr texta** (með checksum-staðfestingu) → **OpenLibrary** → **leitir.is** (Primo VE) → **skráarnafn + regex** → **Claude API**
3. `build_document()` → `Extractor` → `validate` → upsert
4. Skrifar `.md`, færir PDF í `raw/logfraedibaekur/{external_id}.pdf`
5. Keyrir `backfill_fts_is` og `backfill_passages` sjálfkrafa í lokin

Kortlagning bókagilda (sjá [02-gagnagrunnur](02-gagnagrunnur.md)): titill → `case_number`, höfundar → `plaintiffs` (ein færsla per höfund), ISBN → `isbn`, útgefandi → `publisher`.

### Eldri lögfræðirit — `read_eldri_rit.py` og `import_eldri_rit.py` (25.12.2026)

194 skönnuð rit frá 1846–1951 af urlausnir.is (17.192 síður, CC0) í `Lausnir_Data/Urlausnir/Eldri Lögfræðirit`. Mappan er notandans og er **aðeins lesin**; skönnunin er afrituð í `raw/eldri_logfraedirit/{external_id}.pdf`. Sér heimild, `eldri_logfraedirit`, svo að úreltur réttur blandist ekki nýju bókunum. Tilvísun: „Eldri rit. Einar Arnórsson: Réttarsaga Alþingis (1945)“ með akkerinu „bls. 23“ (`SourceConfig.cite_by_author`).

```bash
uv run --env-file .env python scripts/read_eldri_rit.py --workers 5      # Tesseract → cache/eldri_rit/, sleppir lesnum ritum
uv run --env-file .env python scripts/import_eldri_rit.py --dry-run
uv run --env-file .env python scripts/import_eldri_rit.py --only "Einar Arnórsson"
```

1. **Lestur.** PDF-skjölin bera textalag, en það er lélegt í vélrituðum handritum og ónothæft í gotnesku letri. Hver síða er því lesin aftur og báðir lestrar geymdir. Tesseract-líkanið er valið fyrir hvert rit eftir öryggi á þremur síðum (`best_model`); síða undir 75 í öryggi er reynd með öðrum líkönum. Gotneskt letur: `frk` á þýsku og dönsku, `isl+script/Fraktur` á íslensku. Forsíðu urlausnir.is er sleppt (`is_cover`).
2. **Val á lestri** (`_better`). Mælikvarðinn er hlutfall orða sem báðir lestrar ritsins þekkja; hann þarf enga orðabók og dugar á öll tungumál. Nýi lesturinn gildir nema textalagið sé meira en 6 stigum betra, sem gerist helst á efnisyfirlitum. Valið er skráð fyrir hverja síðu í `raw_api_data.pages`.
3. **Texti** (`build_text`). Línur → málsgreinar, orðskiptingum lokað (líka „=“ í gotnesku letri), „ſ“ → „s“, síðuhausar og blaðsíðutöl tekin burt, miðjaðar kaflafyrirsagnir → „## “. Málsgrein sem nær yfir síðuskil er ekki klofin. Stafsetning er óbreytt.
4. **Blaðsíðutöl** (`printed_numbers`) eru ráðin af báðum lestrum saman, efst eða neðst á síðu, með sömu aðferð og í prentuðu dómasöfnunum. Rit þar sem færri en 40% síðna bera tölu fær engin.
5. **Lýsigögn** koma úr skráarheitinu: `Höfundur - Titill (ár)_útg1.0-OCR.pdf`. Það sem stendur á undan fyrsta striki er höfundur nema í titlunum í `_TITLES`. Ártalabil fær síðasta árið. `lang` er ráðið af textanum.

### Stjórnartíðindi, A-deild (26.12.2026)

Lög, bráðabirgðalög og auglýsingar frá 1930 til dagsins í dag **eins og þau birtust fyrst**, auk 14/1905, 41/1919 og 39/1922, sem dómar vitna enn í.

#### 1930–2000: `import_stjornartidindi.py`

Lesin úr skönnuðum bindum í `Lausnir_Data/Urlausnir/Stjórnartíðindi/A-deild` (mappa notandans, **aðeins lesin**). Hönnun: `docs/superpowers/specs/2026-12-26-stjornartidindi-design.md`. Lesarinn er `engine/processors/stjornartidindi.py`: hrein föll, engar skrár, enginn gagnagrunnur.

```bash
uv run --env-file .env python scripts/import_stjornartidindi.py --years 1905,1919,1922,1930-2000 --dry-run
uv run --env-file .env python scripts/import_stjornartidindi.py --years 1987
# svo hvert á eftir öðru, ALDREI samtímis (sjá gildrur):
uv run --env-file .env python scripts/backfill_fts_is.py --source stjornartidindi_a
uv run --env-file .env python scripts/backfill_passages.py --source stjornartidindi_a
uv run --env-file .env python scripts/backfill_cited_provisions.py --source stjornartidindi_a
```

1. **`read_index`** les efnisyfirlit bindisins: númer, dagsetning, heiti og blaðsíða hverra laga.
2. **`lay_out`** raðar orðum síðu í línur og les númerin á spássíu og í síðuhaus.
3. **`cut`** finnur upphaf hverra laga. Yfirlit, fyrirsögn, spássía og síðuhaus þurfa að koma heim og saman; það sem ber á milli er skráð í `problems`.
4. **`read_act`** skilar heiti, tegund, dagsetningu, greinum (`provisions`), texta og blaðsíðum. Heitið er lesið af lögunum sjálfum en mislesin orð lagfærð eftir yfirlitinu (`_with_index`).

- **Skjalið:** `case_number` „50/1987“, `external_id` `a-1987-050`, `text_status='original'`, `in_force` NULL (bindin segja ekki hvort lögin gilda), `raw_api_data.scan` vísar á síðurnar í bindinu svo að PDF-hnappurinn klippir þær út.
- **Undanskilið** (`left_out`): fjárlög og fjáraukalög, danskar þýðingar, og tilkynningar um setningu, frestun, rof og lausnir Alþingis, kosningar til þess og fjarveru forseta. Alls 695 færslur.
- **Það sem náðist ekki** er skráð í `Lausnir_Data/cache/stjornartidindi/skipped-{fyrsta}-{síðasta}.json`.
- **Árin 1874–1929 eru ekki tekin inn** (ákvörðun 26.12.2026), nema 14/1905, 41/1919 og 39/1922, sem dómar vitna enn í. Lögin frá þeim tíma sem enn gilda eru í lagasafninu.
- **Leiðréttingar** (`scripts/stjornartidindi_corrections.json`): dagsetningar, heiti og upphafsstaðir sem voru lesin rangt, hvert borið saman við myndina af síðunni. Það sem lesið var stendur í `raw_api_data.as_read`.
- **Endurlesin bindi:** `read_stjornartidindi.py` les bindi aftur með Tesseract og geymir orðin í `Lausnir_Data/cache/stjornartidindi/words/`; þau ganga fyrir textalaginu. Nú 1905, 1919, 1922 og 1930–1944.

#### Frá 2001: `fetch_stjornartidindi.py` og `import_stjornartidindi_web.py`

`api.stjornartidindi.is` (textinn, JSON) og `adverts.stjornartidindi.is` (PDF), 1 sek. milli fyrirspurna. Skrárnar eru í `raw/stjornartidindi_a/a-2015-107.json` og `.pdf`. Lesarinn er `engine/processors/stjornartidindi_web.py`.

```bash
uv run --env-file .env python scripts/update_all.py --only stjornartidindi_a     # það sem vikulega uppfærslan gerir
uv run --env-file .env python scripts/import_stjornartidindi_web.py --dry-run    # öll árin af diski, ekkert skrifað
```

- **2001 til hausts 2005 er enginn texti á vefnum**, aðeins PDF. Þau eru klippt og lesin eins og skönnuðu bindin (`clip`, `read_pdf`); heiti og dagsetning koma úr API-inu.
- **HTML-ið er merkt á þrjá vegu eftir árum**: greinar sem fyrirsagnir, greinar sem fyrsta lína í málsgrein, og hvort tveggja í sömu lögum. Allt er því lesið sem línur (`rows_of`) og númeraröðin sker úr um hvað er grein (`_articles`).
- **Töluliðir og stafliðir eru `<ol>`** í nýrri lögum: númerin eru ekki í textanum heldur setur vafrinn þau. `_markers` skrifar þau.
- **Fylgiskjöl eru stundum aðeins í PDF-skjalinu** (samningar og reglugerðir ESB sem lög veita gildi). `_annex` les þau þaðan og bætir þeim aftan við textann. Séu þau í tveimur dálkum er þeim sleppt og skráð í `problems`: „hluti textans er aðeins í PDF-skjalinu“.
- **Slóð PDF-skjals er lesin úr JSON-inu**, ekki giskað á hana: hún fer eftir útgáfuári (151/2003 er `A_nr_151_2004.pdf`).
- **Vikuleg uppfærsla:** `sync_stjornartidindi.py`, þetta ár og það síðasta; aðeins ný og breytt lög eru skrifuð.

### Tímarit og fræðigreinar — `import_timarit.py` (fjögur þrep)

Greinin er skjalið, en PDF-ið er oft heilt hefti eða árgangur, svo pípan er **fjögur þrep með yfirferðarskrá á milli** (hönnun `docs/superpowers/specs/2026-10-03-timarit-innflutningur-design.md`, áætlun `docs/superpowers/plans/2026-10-03-timarit-innflutningur.md`). Allt keyrt með `uv run --env-file .env python scripts/import_timarit.py <þrep> [--source X] [--issue ÁR[_ÁRG[_HEFTI]]] [--dry-run] [--workers N] [--limit N] [--prune] [--reimport]`:

1. **`discover`** — gengur um skjalasafn notanda (`Lausnir_Data/dropfolder_timarit/`, **aðeins lesið, aldrei skrifað**) og býr til eina yfirferðarskrá á hefti. Skráarnöfn eru NFD og eru stöðluð í NFC. PDF með tveimur árgöngum verður tvö hefti (`SPLIT_FILES`/`pdf_window`: TL 1971_1972.pdf → 21. árg. 1971 og 22. árg. 1972). Óparaðar skrár fara í `data/timarit/_unmatched.yaml`.
2. **`analyze`** — les PDF, byggir blaðsíðukort (prentuð tala á hverri síðu), finnur greinalistann (Excel-tafla Úlfljóts, leitir.is, efnisyfirlit heftisins, skráarnafn, fyrsta síða; mállíkan sem varaleið) og gefur hverri grein öryggi úr fjórum athugunum (`WEIGHTS`: titill á síðu 0,35, prentuð blaðsíða 0,30, höfundur á síðu 0,15, ytri skrá 0,20). Hvert gildi ber uppruna: `xlsx`, `leitir`, `toc`, `filename`, `page`, `llm`, `user`; `user` er aldrei yfirskrifað og `llm` setur þak 0,70 á öryggi. Hefti sem standast öryggismat verða `approved`, önnur `review`. Efnisyfirlitsgáttin (`tocgate.py`) vísar lista sem lesturinn hitti illa til mállíkansins. Í lotukeyrslu er biðröð fyrir mállíkanið (`scripts/timarit_llm_queue.py`); án API-lykils eru svörin skrifuð í Claude Code-lotunni (sjá [09-gildrur](09-gildrur.md)).
3. **Yfirferð** — notandi (eða staðfestingarlota) breytir YAML-skránni í `review`-hefti; staðfest hefti fær `approved`.
4. **`import`** — klýfur heftið í greinar (PDF-síður greinarinnar afritaðar óbreyttar með PyMuPDF), vistar heftið sjálft á RAW, skrifar `documents`-raðir (`external_id = {ár}-{árg}-{hefti}-{upphafsbls}`; vefrit `{dagsetning}-{slug}`), `page_offsets`, `.md` og efnisgreinar með blaðsíðuakkerum. Upsert á `(source_id, external_id)`.

Aukaskipanir: `status` (talning eftir stöðu), `hefti` (les prentað hefti af kápum TL-árganga). `--reimport` flytur inn hefti sem þegar eru innflutt þótt skráin sé óbreytt; `--prune` eyðir greinum sem skráin nefnir ekki lengur (og skrám þeirra).

**Hvar hlutirnir búa:**

| Hvað | Hvar |
|---|---|
| Yfirferðarskrár | `data/timarit/manifests/{heimild}/{ár}_{árg}_{hefti}.yaml` (`x` fyrir vantar) — **í git** |
| Listi óparaðra skráa | `data/timarit/_unmatched.yaml` — í git |
| Skjalasafn notanda | `Lausnir_Data/dropfolder_timarit/` — **read-only** |
| Skyndiminni (leitir.is, Claude) | `Lausnir_Data/cache/timarit/{leitir,llm}/` |
| Hefti á RAW | `Lausnir_Data/raw/{heimild}/hefti/{ár}_{árg}_{hefti}.pdf` |
| Greinar á RAW | `Lausnir_Data/raw/{heimild}/{verdict_filename}.pdf` |
| Stillanleg gildi | `engine/timarit/config.py` (hvert með athugasemd um valið og rökin) |

`verdict_filename` er `{dómstóll-án-punkta}_{árg}-{hefti}_{ár}_bls-{frá}-{til}` (t.d. `TL_60-1_2010_bls-7-47`; vantar eitthvað er það `x`; engar blaðsíður → `_{slug40}`).

**Stillingar sem notandi valdi** (Task 22, 2026-10-04, og Task 23, 2026-10-09): `APPROVE_THRESHOLD = 0.9` (≥ 0,9 gaf 31/31 réttar tilvitnanir í úttekt, ≥ 0,85 gaf 34/36), `OCR_BIN_RATIO_THRESHOLD = None` (aldrei endurlesa texta — lágt BÍN-hlutfall reyndist vera ensk grein, ekki slæmt textalag), `COVERAGE_MAX_GAP_PAGES = 6`, `PAGE_MAP_MIN_QUALITY = 0.5`, `TOC_MIN_TITLE_SHARE = 0.8`, `TOC_MAX_UNCLAIMED_PAGES = 20`, `TOC_MAX_UNCLAIMED_SHARE = 0.2`. Ártal vefritsgreina án dagsetningar kemur úr PDF-lýsigögnum (`date_precision: year`).

**Magnkeyrslan (Task 23, 2026-10-09/10):** 37 efnisyfirlit svöruð af Claude í lotunni; allar 4.672 greinar í `review` sannreyndar ein og ein (Sonnet-sannreynarar lásu texta upphafs- og endasíðna, ~4,6 þús. tákn á grein; 2.355 breytingatillögur í 43 hópum, 1.729 samþykktar, 109 tilkynningar felldar brott; 510 lágöryggisbreytingar yfirfarnar af Opus á síðunni: 469 beittar, 39 héldu gamla gildinu). Innflutt með `import --workers 8`, síðan `--prune`-endurinnflutningar eftir lagfæringar. Niðurstaða: **463 hefti flutt inn, 43 eftir í `review`**. Samþykkisúttekt (101 grein hvor, lagskipt eftir heimild, tilvitnun borin saman við prentaðar síður): 91/101, eftir 23f 92/101 strangt (94/101 ef vantandi undirtitill telst réttur). **98% markið í áætlun náðist ekki**; notandi samþykkti um 93% þann 10.10.2026. Skekkjurnar sem eftir standa eru dreifðar (yfirskrift á undan titli, stafsetning, myndatextahöfundur, stytt undirtitill). Nánar: „Niðurstöður keyrslu“ í áætluninni.

⚠️ Importerinn getur ekki haldið UUID þegar `external_id` breytist; `--prune` eyðir og býr til nýtt (sjá [09-gildrur](09-gildrur.md)).
