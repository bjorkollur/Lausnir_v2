# 09 — Gildrur og staða

← [Wiki-forsíða](README.md)

Þekktar gildrur, ósamræmi og ólokið verk. Staðfest 28.07.2026.

## Gildrur í gögnum og kóða

### `case_number` er EKKI einkvæmt
Notaðu `.scalars().all()`, **ekki** `scalar_one_or_none()`, þegar þú spyrð eftir málsnúmeri. Sama málsnúmer kemur fyrir í mörgum dómstólum og árum.

### `fts_is` uppfærist ekki sjálfkrafa
Ólíkt `fts` (sem er `GENERATED ALWAYS`) er `fts_is` venjulegur dálkur sem krefst `backfill_fts_is.py`. Nýtt skjal án þess finnst **ekki** í venjulegri leit. Sjá [05-leit](05-leit.md).

### `passage_hash` er ekki trigger
Ólíkt `fts`/`fts_is` er `passages`-taflan aldrei uppfærð sjálfkrafa við skrift á `documents`. `documents.passage_hash` geymir `md5()` af textalögunum eins og þau voru við síðustu `passages`-smíð; NULL eða misræmi þýðir úreltar/vantandi efnisgreinar fyrir það skjal. `scripts/backfill_passages.py` (keyrt sjálfkrafa af `update_all.py` sem `passages_refresh`-þrepið) ber saman og endursmíðar aðeins það sem er úrelt. Nýtt skjal án þessa finnst **ekki** í `keyword`/`proximity` leit — sama gildruflokkur og `fts_is`.

### `documents.fts_is` og `passages` verða að vera endurbyggð saman
`rebuild_passages()` (kallað af `backfill_passages.py`) endurnýjar `documents.fts_is` úr sömu lemmum og `passages`-röðunum, í sömu færslu — það er eina leiðin sem `fts_is` uppfærist eftir að skjal er endurunnið. `backfill_fts_is.py` fyllir aðeins `NULL`-gildi og lagar því **ekki** skjal sem átti `fts_is` fyrir en fékk nýjan `body_text` seinna (t.d. eftir endur-extraction). Þangað til `rebuild_passages()` keyrir á því skjali er `passages` p rétt en forsían `d.fts_is @@ tsq` í efnisgreinaleitinni (sjá F3, [05-leit](05-leit.md)) getur útilokað skjalið úr `keyword`/`proximity`-leit þótt efnisgreinarnar sjálfar passi.

### Eftir fulla `backfill_passages.py --all` þarf viðhald á vísum
Full endurbygging eyðir og setur inn allar 1,78 M `passages`-raðir og endurskrifar hvert `documents.fts_is` — GIN-vísarnir blása út við það (`ix_passage_fts_is` 661 → 1164 MB, `ix_doc_fts_is` 333 → 441 MB, mælt 27.09.2026). Keyrðu strax á eftir:

```sql
VACUUM (ANALYZE, VERBOSE) passages;
VACUUM (ANALYZE, VERBOSE) documents;
REINDEX INDEX CONCURRENTLY ix_passage_fts_is;   -- 1164 → 522 MB, ~1:43
REINDEX INDEX CONCURRENTLY ix_doc_fts_is;       -- 441 → 228 MB, ~0:38
```

Annars hægist verulega á leitinni þangað til það er gert — bæði vísarnir tvöfaldast í lestri (diskurinn er á USB, svo kaldir lestrar ráða) og `ANALYZE` eitt og sér lagar það ekki. Athugaðu að `VACUUM ANALYZE`/`REINDEX` lagar **ekki** `plan_cache_mode`-gildruna; þau eru sjálfstæð vandamál.

### `plan_cache_mode`: almennt plan drepur efnisgreinaleitina
asyncpg keyrir allt um prepared statements, svo PostgreSQL skiptir hverri setningu yfir í **almennt plan** (generic plan) eftir 5. keyrslu á tengingu. Fyrir efnisgreinaleitina er það hörmung: `tsquery`-ið kemur úr bindibreytu (`plainto_tsquery('simple', $1)`), svo almennt plan hefur engar upplýsingar um valkvæmni — hvert þrep er áætlað á ~1 röð og áætlarinn velur að endurskanna `ix_passage_fts_is` GIN-vísinn **einu sinni fyrir hvert frambjóðendaskjal** (2000 lykkjur × ~550 þús. TID) í stað eins GIN-skanns hash-joinaðs við `cand`. Mælt á g017 (492-spurninga gullmengið, 27.09.2026): 25 ms í keyrslum 1–5, **9.745 ms** frá keyrslu 6. Sama fyrirspurn í `psql` með bókstöflum er alltaf hröð, svo gildran sést ekki nema hún sé keyrð oftar en 5× í sömu tengingu.

Vörnin er `plan_cache_mode = force_custom_plan`, sett í `connect_args` í `engine/database/connection.py`. Endurplönun kostar ~0,5–7 ms á setningu, hverfandi í samanburði. Ef sú stilling er fjarlægð (eða ný `create_async_engine`-kallstöð bætist við án hennar) kemur regressjónin aftur og lítur út eins og I/O-vandamál þótt hún sé 100% CPU (`pg_stat_activity.wait_event` er NULL í öllum sýnum).

**Raðlestur er bannaður í orðaleit** (`_use_the_index()` í `engine/search/queries.py`, frá 25.12.2026). Áætlunargerð Postgres veit ekki að orðalisti skjals (`fts_is`) er geymdur sér. Fyrir algengt orð valdi hún því að lesa orðalista allra skjala: 8,3 GB, en 0,2–0,3 GB gegnum GIN-vísinn fyrir sömu raðir (0,9–7,5 sek. á móti 19–35 ms þegar gögnin eru í minni). Ein leit tók 18,6 sek. af diski. `SET LOCAL enable_seqscan = off` gildir aðeins út færsluna. Reglulegar segðir og flettingar án leitarorða eru undanskildar. Leit að orðum sem hafa ekki verið lesin nýlega getur enn tekið 4–7 sek., því efnisgreinarnar koma þá af ytri diskinum. Meira vinnsluminni (`shared_buffers`, nú 4 GB) lagaði þetta **ekki**; það var fyrsta tilgátan og hún reyndist röng þegar mælt var.

### `OFFSET 0` í efnisgreinaleitinni má ekki hverfa
`_lateral_hits_sql` flettir upp efnisgreinum hvers frambjóðendaskjals með `ix_passage_doc` og ber orðin saman á eftir. Undirfyrirspurnin endar á `OFFSET 0` svo áætlarinn geti ekki sett orðaskilyrðið inn í vísaskönnunina. Án þess valdi hann `BitmapAnd` með `ix_passage_fts_is` og skannaði allan orðavísinn **einu sinni fyrir hvert skjal**, af því að hann áætlaði 20 efnisgreinar þar sem þær voru 2.897. Það gerðist 25.12.2026 þegar Evrópudómarnir (598 þús. efnisgreinar) komu inn: „skaðabætur galli fasteign“ fór úr 0,5 sek. í 4,5 sek. (1.936 skannanir × 2,2 ms). Eftir lagfæringuna eru niðurstöður þær sömu og hraðinn eins og áður. Hvorki `VACUUM ANALYZE`, `REINDEX` né hærra `SET STATISTICS` á `fts_is` leysti þetta.

Mældu leitarhraðann eftir hvern stóran innflutning; áætlun sem var góð getur snúist við án þess að kóðinn breytist.

### Orðrétt leit án afmörkunar er á mörkum tímamarka
`mode=exact` á málsnúmeri án `scope` („L-7/2011“) les um 32.000 skjöl (öll sem hafa orðin „L“, „7“ og „2011“), þar af 6.500 Evrópudóma, og tekur um 10 sek. á setningu þegar vélin er upptekin; mörkin eru `REGEX_TIMEOUT_MS` = 10 sek. Með `scope` tekur sama leit innan við 0,1 sek. Venjuleg leit (`mode=keyword`) flettir málsnúmerum upp beint á innan við 0,5 sek. í nær öllum tilvikum; notaðu hana.

### `validation_errors` geymir tvenns konar „ekkert"
19.554 raðir hafa JSON-gildið `null` (skalar) og 25.546 hafa raunverulegan fylkjalista. SQL sem gerir ráð fyrir fylki springur:

```sql
-- ✗ ERROR: cannot extract elements from a scalar
select jsonb_array_elements(validation_errors) from documents
where validation_errors is not null;

-- ✓ verður að verja sig
... where jsonb_typeof(validation_errors) = 'array'
```

### Facets telja alltaf strangt — þær slaka aldrei (breytt 28.09.2026 eftir lokayfirferð, I2)
`facet_counts()` gerði áður sína eigin `should_relax()`-ákvörðun, óháð sjálfri leitinni (sem gat gert facets og leit ósammála um hvort slakað væri — sjá söguna hér að neðan). Það er fjarlægt: `facet_counts()` síar núna alltaf með ströngu fyrirspurninni (`to_tsquery('simple', :q_strict)`), sama hvað strangi fjöldinn er, og gerir enga strangi-talningu til að ákveða neitt — ein gagnagrunnsaðgerð færri á hverja `keyword`-leit. Ástæðan er notandaupplifun, ekki afköst: hliðarspjaldið á að sýna dreifingu skjala sem innihalda **öll** leitarorðin (sömu tölu og `strict_total` í niðurstöðuhausnum), meðan listinn sjálfur að auki sýnir slökuðu (þrep 1/2) treffin sem eru fáanleg. Að láta hliðarspjaldið telja víðustu fyrirspurnina (eins og gamla `should_relax()`-ákvörðunin gerði þegar hún slakaði) skilaði tugum þúsunda þar við hliðina á lista með ≤ `RELAX_CAND_LIMIT` niðurstöðum — ruglandi, ekki gagnlegt. Sjá [05-leit](05-leit.md) „Facets telja alltaf strangt".

*Saga (úrelt hegðun, fyrir 28.09.2026):* Áður tóku `facet_counts()` og sjálf leitin `should_relax()`-ákvörðunina hvor í sínu lagi, með sínum eigin síum. Facets slepptu `scope` en leitin notaði það, svo strangi fjöldinn gat lent sitt hvorum megin við `RELAX_BELOW` fyrir hvora hlið, og facets gátu því slakað (eða ekki) óháð leitinni sjálfri. Sú hegðun er ekki lengur til staðar — facets slaka aldrei framar.

### Slökuð leit: víðasta fyrirspurnin getur verið dýr — en er núna bundin af þaki og LATERAL
Þrep 2 (`a | b | c`) getur passað við tugþúsundir skjala þegar eitt orðanna er algengt en er samt AND-að við sjaldgæft orð í ströngu fyrirspurninni (t.d. „krafa" + sjaldgæft sérnafn). Fyrsta útfærslan (fyrir 2026-09-28) reiknaði `hits_and`/`hits_or` sem `JOIN cand … GROUP BY` yfir alla `passages`-töfluna, sem áætlaðist sem Bitmap Heap Scan fyrir *allt* OR-mengið — mælt 43,6 s fyrir `hits` eitt og sér á `krafa dómur skaðabót` (cand_limit 2000), p95 8,7 s í fyrsta `--relax-sweep`. Lagfært með per-frambjóðanda `CROSS JOIN LATERAL` samantekt (`_lateral_hits_sql`, gengur um `ix_passage_doc` einu sinni fyrir hvern frambjóðanda í stað bitmap-skanns yfir allt safnið) og eigin, lægra þaki `RELAX_CAND_LIMIT = 300` (óslökuð leit heldur `PASSAGE_CANDIDATE_DOCS = 2000`). Eftir það: `hits`-þrepið á sömu fyrirspurn ~0,6–1,1 s, p95 í `--relax-sweep` við K=10 **707 ms** (var 8.660 ms). Full mæling (cap 300 vs. 1000, K=0..50) í „Niðurstöður mælinga" í `docs/superpowers/plans/2026-09-28-relaxed-keyword-search.md` og í `.superpowers/sdd/2026-09-28-relaxed-keyword-search/task-2c-report.md`. `RELAX_BELOW = 10` og `RELAX_CAND_LIMIT = 300` eru núverandi föst gildi (28.09.2026), valin af notanda út frá þeirri mælingu.

### Óslökuð `keyword`-leit með algengum lemmum var hæg — lagað 2026-09-28 (perf/strict-lateral)
Sami galli og hrjáði slökuðu leiðina (`JOIN cand … GROUP BY` yfir alla `passages`-töfluna, sjá gildruna hér að ofan) var áfram í óslökuðu leiðinni þar til seinna sama dag. `krafa dómur skaðabót` (strangt treff 10.502 skjöl, langt yfir `RELAX_BELOW = 10` svo engin slökun kviknar) fékk Seq Scan yfir alla `passages`-töfluna (1,78 M raðir, 743 þúsund þeirra passa) fyrir `hits_or` — **31,5 s** fyrir það þrep eitt, 19,4 s / 5,2 s kalt/heitt gegnum `search_documents`. Nú nota báðir hamir sama `CROSS JOIN LATERAL`-formið (`_lateral_hits_sql`) og GROUP BY-formið er horfið úr `build_hits_sql`. Mælt eftir breytingu: 0,86 s / 0,45 s á sömu fyrirspurn, 2,1 s → 0,34 s á `dómur utan kröfugerðar`, sjaldgæf orð óbreytt (4 ms), efstu 5 niðurstöður nákvæmlega þær sömu á öllum átta prófunarfyrirspurnunum. Gullsett (n=492) fyrir/eftir í `docs/superpowers/specs/2026-09-28-relaxed-keyword-search-design.md` („Framhald / þekkt takmörk“, liður (a)).

### `cand` verður að vera `MATERIALIZED` — annars raðskannar áætlunargerðin `documents` og aftoastar 5 GB
Fannst við LATERAL-flutninginn hér að ofan. Þegar óslakaða `cand`-CTE-in er innfelld undir LATERAL-lykkjuna getur áætlunargerðin valið **Parallel Seq Scan á `documents`** í stað `ix_doc_fts_is`. Aðaltafla `documents` er aðeins 121 MB (15 þúsund síður) svo skannið kostar lítið á pappír, en `d.fts_is @@ …` sían aftoastar `fts_is` fyrir allar 93 þúsund raðirnar og TOAST-taflan er 5 GB — kostnaður sem áætlunargerðin reiknar ekki með. Mælt á `gæsluvarðhald` án scope: 10,5 s kalt (594 þúsund síður lesnar) á móti 136 ms með `cand AS MATERIALIZED (…)`. MATERIALIZED kemur í veg fyrir innfellinguna undir lykkjuna svo CTE-in er kostnaðarmetin sér; fyrir valkvæma stranga fyrirspurn vinnur GIN-bitmap þá. Það er **ekki** trygging: fyrir óvalkvæma stranga fyrirspurn (`krafa dómur`, ~48 þúsund skjöl) velur áætlunargerðin samt raðskann inni í CTE-inni (8,1 s kalt / 0,4 s heitt), og með heitt skyndiminni getur raðskannið jafnvel verið hraðara en bitmap-leiðin (`gæsluvarðhald` heitt: 338 ms á móti 899 ms). Ákvörðunin snýst um versta tilvikið, ekki meðaltalið. Ef raðskann sést í áætlun þýðir það því ekki að MATERIALIZED hafi dottið út. (`t0`/`t1` í `_relaxed_cand_sql` eru MATERIALIZED af annarri ástæðu — sjá docstring þess.) Prófið `test_hits_sql_unrelaxed_uses_materialized_cand_and_lateral_hits` festir hvort tveggja; ekki fjarlægja `MATERIALIZED` þótt það líti út fyrir að vera óþarft.

### `keyword`-leit nær aðeins yfir efstu 2000 frambjóðendaskjölin
`passage_search.PASSAGE_CANDIDATE_DOCS = 2000` takmarkar hversu mörg skjöl Stig 1 (`ts_rank` á `documents.fts_is`) skilar áfram í efnisgreinaleitina. Fyrir venjulegar fyrirspurnir er þetta ósýnilegt — færri en 2000 skjöl passa hvort eð er. En fyrir mjög algeng stök orð sem passa í fleiri en 2000 skjöl nær síðufletting umfram það aldrei niðurstöðum, þótt fleiri skjöl séu til sem innihalda orðið. Sjá [05-leit](05-leit.md).

### Regex verður að vera á berum dálki
`coalesce(body_text, '')` eyðileggur trigram-vísinn og þvingar seq-scan yfir 1,7 GB. Skjalfest í `REGEX_COLUMNS` í `queries.py`.

### `<N>` í PostgreSQL FTS er NÁKVÆMLEGA N, ekki „innan N"
Þess vegna byggir `proximity`-hamurinn tvíátta sameiningu fyrir hvert bil 1..N. Sjá [05-leit](05-leit.md).

### `lower_body_text = None` er rétt fyrir Landsrétt
Landsréttardómar sem fella ekki inn texta héraðsdóms eiga að hafa NULL þarna — það er ekki villa.

### Landsréttar-PDF: leitað að `"Bold"`, ekki `"BoldMT"`
Til að ná bæði eldri (`Times New Roman,Bold`) og nýrri (`TimesNewRomanPS-BoldMT`) leturheitum. Skáletruð afbrigði eru útilokuð með `"Ital"` athugun í `_heading_marker()`.

### `_correct_date_if_wrong()` er ekki blanket-override
Það hnekkir API-dagsetningunni **aðeins** þegar texti skjalsins sjálfs sýnir aðra dagsetningu.

### Þriðjungur ritgerða hefur engan texta — og það er rétt
1.484 af 4.311 `logfraediritgerdir` hafa `body_text IS NULL`. Af þeim eru **1.480 læstar** (`raw_api_data->>'locked' = 'true'`) hjá Skemman, oft með `embargo_until` dagsetningu. Þetta er aðgangsstefna útgefandans, ekki bilun í innflutningi — ekki „laga" með endurinnflutningi.

Aðeins **4** eru ólæstar en textalausar; þær eru raunverulegar eyður:
`a889d477`, `8f01a48c`, `6c8bb094`, `05de5a01`.

Athugið að `locked` er geymt sem strengurinn `"true"`/`"false"` í `raw_api_data`, ekki JSON-boolean.

### Sami dómur tvisvar: nýtt GUID býr til nýja röð (hreinsað 29.09.2026)
island.is endurbirtir dóm undir nýju GUID-i. Upsertið keyrir á `(source_id, external_id)`, svo nýja GUID-ið verður **ný röð** — sami dómstóll, sama málsnúmer, sami dagur, sama tegund, og í 9 af 10 tilvikum bætaeins meginmál. Tvær raðir á einn dóm tvítelja í flokkunartrénu og í `cited_by_count`.

`scripts/dedupe_documents.py` eyddi tíu slíkum (átta Landsréttar, tveir héraðsdóma; sjá [docs/snapshots/README.md](../snapshots/README.md)). Reglan er **yngsti innflutningurinn heldur sér**, og hún er mæld: könnun á öllum 20 GUID-um gegn `https://island.is/_next/data/{buildId}/domar/{id}.json` gaf eldri röðina dauða (404) og yngri lifandi í öllum fimm pörunum sem heimildin gat skorið úr. Fyrir hin fimm birtir island.is báða. **Athugið að `/domar/{id}` (án `_next/data`) skilar 404 fyrir lifandi dóma líka** — sú slóð er ekki nothæf til könnunar.

**Lykillinn `(court, case_number, document_date, verdict_type)` gildir EKKI almennt.** Sama fyrirspurn án heimildarsíu finnur 618 „tvítekin" mál og 912 raðir þvert á allar heimildir — og þau eru að stórum hluta raunveruleg, ólík skjöl:
- `heilbrigdi_raduneyti 008/2020` eru **fjórir ólíkir úrskurðir** undir sama málsnúmeri, þrír með sama dagsetningu og sama `verdict_filename`, en 4.192 / 4.935 / 5.348 bæti af ólíkum texta.
- `hugverkastofa` dagsetur allt `01-01-<ár>`, svo dagsetningin afmarkar ekkert.

Lykillinn velur því aðeins frambjóðendur; það sem sker úr er **líkindi á stöðluðum texta** (`--min-similarity`, sjálfgefið 0,995). Sjálfgefið afmarkast skriftan við dómstólaheimildirnar þrjár (`DEFAULT_SOURCES`); `--all-sources` nær yfir allar, og þar sem líkindaþröskuldurinn ver umfangið skilar hún sömu röðum og upptalning heimildanna. Keyrslan 30.09.2026 eyddi **130 röðum í 18 heimildum** utan dómstólanna — þar birtir heimildin sjálf sama úrskurð tvisvar (tvö `newsid` á stjornarradid.is, `-1`-slóð hjá hugverk.is). Greining, líkindabönd og afrit: [docs/snapshots/README.md](../snapshots/README.md).

**Eyðing tekur afleidd gögn með sér.** `passages`, `citations` og `document_links` eru öll `ON DELETE CASCADE` (`citations.to_doc_id` er `SET NULL`). Eftirlifandinn bar sín eigin afrit af öllu nema tveimur `leyfisbeidni_um`-tengingum, svo `link_malskotsbeidnir.py` verður að keyra á eftir — hún er sjálfsömul (`ON CONFLICT DO NOTHING`).

### `case_type` er ekki `verdict_type` — og hann var aldrei skrifaður við innflutning (lagað 29.09.2026)
Tvær ólíkar víddir sem er auðvelt að blanda: `verdict_type` er **hvað dómstóllinn kvað upp** (dómur eða úrskurður), `case_type` er **hvernig málið kom til hans** (kært eða áfrýjað) og hvers kyns það er (einkamál eða sakamál). Þær eru sjálfstæðar:

- **Landsréttur kveður upp úrskurð í kærumálum** — öll 3.719 kærumál hans eru úrskurðir (100 %). En 122 **áfrýjuð** mál eru líka úrskurðir (frávísun, ómerking, hæfi dómara), svo `verdict_type` er ekki kærumálamerki.
- **Hæstiréttur dæmir kærumál.** Ekkert af 12.216 Hæstaréttarskjölum kallar sig úrskurð: öll sem bera fyrirsögn segja „Dómur Hæstaréttar" og öll sem bera sitt eigið úrslitaorð segja „Dómsorð" — kærumál og áfrýjuð mál, fyrir og eftir 2018. Gamla `verdict_type`-villan hér að neðan var því óvart orðin kærumálaskynjari með 82 % nákvæmni, og það er sú vídd sem menn lásu úr henni.

**Lekinn:** `case_type` var eini dálkurinn sem extractorinn framleiðir en `_upsert_doc` í öllum þremur dómstólainnflutningsskriftunum sleppti. Hann hafði því aldrei verið skrifaður við innflutning — aðeins af einskiptis-`backfill_case_type.py`, síðast 18.–22. júní 2026. 328 skjöl sem komu inn eftir það voru óflokkuð. `tests/test_import_upsert_parity.py` ber nú dálkasett extractorsins saman við upsertið hjá öllum þremur svo næsti nýi dálkur hverfi ekki þegjandi líka.

**Innflutningur má fylla `case_type` en aldrei skrifa yfir hann.** Upsertið notar `coalesce(documents.case_type, excluded.case_type)`, því gildið í grunninum kemur frá dómstólnum en gildi extractorsins er ágiskun (`_infer_hrd_lrd_case_type`, ~97 % hjá Hæstarétti og ~70 % hjá Landsrétti). Ástæðan er alvarlegri en nákvæmnin: **island.is flokkar Hæstaréttardóma aðeins frá 5. janúar 2016**, svo fyrir ~10.000 eldri raðir er gildið í grunninum síðasta eintakið sem til er. Sjá [docs/snapshots/README.md](../snapshots/README.md) fyrir afritið og tölurnar.

**Röðin skiptir máli: heimildin fyrst, ágiskun á eftir.** Innflutningurinn skilar `case_type = NULL` fyrir Hæstarétt og Landsrétt af ásettu ráði. Skrifaði hann ágiskun væri röðin ekki lengur NULL og `--missing-only` slepti henni — dómstóllinn fengi aldrei orðið. Héraðsdómstólar eru undantekningin: þar **er** forskeyti málsnúmersins svar dómstólsins, svo það er fyllt við innflutning. `tests/test_import_upsert_parity.py` festir þetta.

**Varaleiðin** (`_infer_hrd_lrd_case_type`) tekur við þeim fáu málum sem heimildin flokkar í **enga** tegund — þrjú Landsréttarmál 29.09.2026 (592/2026, 562/2026, 564/2019). Hún keyrir aðeins í `--missing-only`, **eftir** að síuflettingin hefur fengið sitt, aldrei við innflutning. Leiðin kemur úr lykilorðinu „Kærumál" (99,98 % rétt hjá Hæstarétti, 99,66 % hjá Landsrétti), tegundin úr stefnanda og hún er dómstólasértæk. Heild: **97,22 % hjá Hæstarétti og 98,89 % hjá Landsrétti** (mælt gegn 18.515 gildum frá heimildinni).

Dómstólasértæknin er ekki smekksatriði — hún er mæld. Sama sækjandaheiti flokkast ekki eins:

| Stefnandi | Hæstiréttur (saka/einka) | Landsréttur (saka/einka) |
|---|---|---|
| Ákæruvaldið | 2.336 / 0 | 1.239 / 1 |
| Héraðssaksóknari | 37 / 0 | 110 / 0 |
| Lögreglustjórinn á … | **321 / 983** | **1.671 / 3** |
| Ríkislögreglustjóri | 0 / 99 | (fá) |
| Sérstakur saksóknari | 0 / 30 | (fá) |
| Ríkissaksóknari | 3 / 20 | 50 / 0 |

Hjá Hæstarétti flokkar island.is lögreglustýrt kærumál (gæsluvarðhald o.þ.h.) sem **einkamál** í langflestum tilvikum, hjá Landsrétti sem **sakamál**. Reglan telur því aðeins tvö heiti hjá Hæstarétti en öll hjá Landsrétti; víkkun fyrir bæði lyfti Landsrétti í 99,4 % en felldi Hæstarétt í 87,7 %. Það sem eftir stendur af skekkjunni (337 skjöl hjá Hæstarétti) er nánast allt þessi eini flokkur. **Samræmi við geymdu gildin gildir hér framar „réttri" lögfræði** — dálkurinn verður að vera einn taxonómía, ekki tvær.

**Ágiskun er ekki merkt sérstaklega** (enginn upprunadálkur, ákvörðun notanda 29.09.2026). Leiðréttingarleiðin er því **full keyrsla** á `backfill_case_type.py` (án `--missing-only`): hún skrifar það sem heimildin segir núna og snertir ekkert sem heimildin hefur ekkert svar við — þar á meðal Hæstaréttarraðirnar fyrir 2016.

**Tvær gildrur í fyrirspurninni sjálfri:** dómstólslykillinn er `Landsrettur` **án broddstafa** (`Landsréttur` skilar `total: 0` án villu) en `Hæstiréttur` **með** þeim (`Haestirettur` skilar 0). Og skjölin bera ekkert tegundarsvið — `caseType`, `caseTypes`, `caseCategories`, `caseCategory`, `type`, `category` er öllum hafnað á `WebVerdictItem`, og skemaskoðun er lokuð, svo eina leiðin er `caseTypes`-sían á listanum.

### `verdict_type` má aldrei lesa úr tilvísun í annan úrskurð (lagað 29.09.2026)
Gamla reglan í `extractor.py::_detect_verdict_type` skilaði `'Úrskurður'` ef `Úrskurðarorð|úrskurðar` stóð **hvar sem er** í meginmálinu. Hvert einasta kærumál nefnir „úrskurð héraðsdóms" — þann sem kærður var — svo **5.368 Hæstaréttardómar, 151 Landsréttarmál og 1.071 héraðsdómur** voru skráðir sem úrskurðir. Hæstiréttur átti eftir það enga úrskurði í grunninum: heimildin birtir aðeins dóma (líka í kærumálum, fyrir og eftir 2018).

Nýja reglan les það sem skjalið segir um **sjálft sig**, í þessari röð:
1. Eigin fyrirsögn með dómstólsheiti — `Dómur Hæstaréttar`, `Úrskurður Landsréttar`. Fyrsta treffið vinnur: ~98 Hæstaréttarsíður bera dóminn og EFTA-álitsúrskurðinn í sömu skrá, og dómurinn er aðalskjalið.
2. Stök fyrirsögn (`## ÚRSKURÐUR`) — **aðeins** heimildir sem fella ekki undirréttartexta inn í `body_text`.
3. Lokaformúlan („kveður upp dóm **þennan**", „Úrskurð**inn** kveður upp …"). Ábendingarfornafnið/greinirinn er það sem bindur formúluna við þetta skjal: „Tjónanefndin kvað upp úrskurð" er annars aðila úrskurður. Síðasta treffið vinnur — formúlan lokar skjalinu.
4. Fyrsta dómsorðs-/úrskurðarorðsfyrirsögn.
5. „tekið til dóms/úrskurðar", „dómtekið".

**Tvær gildrur sem bitu:**
- `has_lower_court`-heimildir (Hæstiréttur, Landsréttur) fá aðeins þrep 1 og 4. Þegar `_split_lower_court` missir skiptinguna (t.d. `ÚrskurðurHéraðsdóms` án bils) hangir úrskurður héraðsdóms aftan í `body_text` með sinni eigin fyrirsögn, lokaformúlu og „tekið til úrskurðar" — Hrd. 411/2000 og 412/2000 urðu að úrskurðum af þeim sökum í fyrstu útgáfu reglunnar. Aðeins **fyrsta** úrskurðarorðið er örugglega okkar.
- Fyrirsagnir gamalla dóma eru bókstafaglesnar (`Ú r s k u r ð a r o r ð`) og lifa það af úr PDF-inum; `_spaced()` leyfir bil milli allra bókstafa.

43 héraðsdómar segja tvennt jafn afdráttarlaust (t.d. „kveður upp úrskurð þennan" undir fyrirsögninni `## DÓMSORÐ`). Fallið skilar `None` fyrir þá og `scripts/backfill_verdict_type.py` lætur röðina ósnerta — ekkert giskað, sbr. tilvitnanaleysarann.

90 skjöl standa eftir sem óþekkt: 43 héraðsdómar með mótsögn, 31 héraðsdómur án nokkurs merkis, 12 með tómt meginmál (7 héraðsdómar, 5 Hæstiréttur) og 4 Hæstaréttarskjöl án úrskurðar-/dómsorðs. Skriftan er lyklunarlaus og sjálfsömul, svo listinn er endurgeranlegur hvenær sem er: `uv run python scripts/backfill_verdict_type.py --dry-run --report /tmp/vt.csv` — raðir merktar `óþekkt`.

### `verdict_type` dregur skráarnafnið og `fts_is` með sér
`verdict_filename` ber kóðann `_D_`/`_U_` (`renderer._VERDICT_CODE`) og `.md`-hausinn segir „# Úrskurður Landsréttar – 184/2022", svo lagfærð tegund þýðir endurnefnd `.md`+`.pdf`, endurgerð markdown, færð `raw_api_data->>'pdf_path'`-vísun og `passage_hash = NULL` svo `backfill_passages.py` endurbyggi `documents.fts_is` (verdict_type er í strúktúr-forskeytinu, sjá `passage_index.py`). `backfill_verdict_type.py` gerir allt fjögur í sömu færslu.

**Skrá sem enga röð á bak við sig er jafn frátekin og röð.** Landsréttur ber ~6.000 munaðarlausar `.md`/`.pdf` frá endurinnflutningi þar sem `unique_verdict_filename` taldi skjalið sitt eigið nafn frátekið og gaf öllum `_2`-viðskeyti. Endurnefning á slíkt nafn eyðir eina afritinu, svo skriftan tekur bæði DB-nöfn **og** skráarnöfn á disknum í `taken`-mengið.

### Héraðsdómur birtir ekki alla dóma
~30% „no-candidate" hlutfall í `hrd_herd` tengingum er væntanlegt, ekki bilun.

### MCP: stdout er samskiptarásin
`engine/mcp` er stdio MCP-þjónn (sjá [10-mcp](10-mcp.md)) — stdout er lokað fyrir prótókollinn, ekki fyrir venjulegt `print`/log. Allt log verður að fara á stderr (`logging.basicConfig(stream=sys.stderr)` í `server.py`, sett upp áður en `engine` er flutt inn). `tests/test_mcp_server.py::test_import_writes_nothing_to_stdout` staðfestir að sjálft `import engine.mcp.server` sé þögult á stdout — bætist einhvern tímann `print()`-kall eða óvart-stillt logger með `StreamHandler(sys.stdout)` inn í `engine`, brotnar prótókollið þögult hjá viðskiptavininum.

### Lesaðgangshlutverk + `Base.metadata.create_all`
`engine/database/connection.py::init_db` keyrir sjálfgefið `Base.metadata.create_all` við ræsingu — nauðsynlegt fyrir API-ið og skriptur, en `lausnir_ro` má ekki `CREATE`. MCP-þjónninn kallar því `init_db(url=DATABASE_URL_READONLY, create_tables=False)` (`engine/mcp/server.py::_lifespan`). Ef `create_tables` gleymist (t.d. ný kallstöð sem afritar gamla `init_db()`-kallið) mistekst ræsingin á fyrstu `CREATE TABLE` með réttindavillu — augljóst í log, en villuboðin benda á `CREATE`, ekki á orsökina (`create_tables=True` með read-only hlutverki).

### `npx tsc --noEmit` í `frontend/` athugar EKKERT
Rót-`tsconfig.json` er `{"files": [], "references": [...]}`. Án `-b` þýðir það **núll skrár**:

```bash
npx tsc --noEmit          # ✗ þögult, athugar 0 skrár — alltaf „hreint"
npx tsc -b                # ✓ raunveruleg athugun (það sem npm run build keyrir)
npx tsc -b --force        # ✓ hunsar tsbuildinfo skyndiminnið
```

Staðfest 28.07.2026 með `--listFiles`: `--noEmit` snerti enga skrá úr `src/`. Þetta faldi bæði fyrirliggjandi villu í `SourceTree.tsx` (sem braut `npm run build`) og rangar prófsniðmátsgerðir. **Notaðu alltaf `tsc -b`.**

### Ósniðmátuð prófsniðmát reka frá API-inu
`const doc = {...}` án `: DocumentDetail` þýðir að TypeScript ber það aldrei saman við raunverulegt svarform. Sniðmátið í `DocPanel.test.tsx` er nú sniðmátað viljandi — nýtt svæði í `DocumentDetail` brýtur þá prófin strax í stað þess að læðast fram hjá.

### Auður lestur er ekki alltaf tómt `content`
`content = doc.markdown ?? doc.body_text ?? ""`. API-ið býr til lýsigagna-`markdown` (titil, dagsetningu, slóð) jafnvel fyrir skjöl **án nokkurs texta**, svo `content` er aldrei tómt. Til að greina „enginn texti" verður að skoða `doc.body_text` beint. Þetta olli raunverulegri villu sem einingapróf náði ekki (sniðmátið hafði `markdown: null`, sem gerist aldrei í raun) — vafraprófun fann hana.

### JSX strengir vinna ekki `\n`
`text="## Titill\n\nMál"` í JSX gefur bókstaflegt bakstrik-n (char 92,110), ekki línuskil (char 10). Verður að vera `text={"## Titill\n\nMál"}`. Þetta olli röngum prófum sem voru „lagfærð" með því að slaka á fullyrðingum áður en rót fannst.

## Tilvitnanir milli dóma — átta gildrur

Kóðinn er í `engine/processors/citations.py` (útdráttur) og `citation_resolver.py` (leysing); hönnunin er skjölluð í `docs/superpowers/specs/2026-09-29-citations-design.md`.

### Lög verða að vera merkt ÁÐUR en málsnúmer eru lesin
`"laga nr. 91/1991"` inniheldur tölustafaform sem lítur út eins og málsnúmer. Ef lagatilvísanir eru ekki merktar og útilokaðar fyrst (`_LAW_RX`, §5.1) les útdrátturinn `91/1991` sem tilvitnun í dóm. Sama gildir um reglugerðir, auglýsingar og samþykktir (`reglugerð\w*`, `auglýsing\w*`, `samþykkt\w*` + `nr. NNNN/ÁÁÁÁ`).

### Dómstólsorðið verður að standa í sömu setningu og innan 120 stafa
`WINDOW = 120` í `citations.py` er hörð fjarlægðartakmörkun aftur á bak frá málsnúmerinu, og leitin fer aldrei yfir setningarmörk (`_sentence_start`). Fyrsta útgáfan notaði 220 stafi, sem var of vítt — úrskurður óbyggðanefndar sem nefndur var langt á undan í sömu efnisgrein rataði ranglega á Hæstarétt. Einnig: standi annar úrskurðaraðili (nefnd, sýslumaður, ráðuneyti, stjórnvald o.fl. — `_OTHER_BODY_RX`) **nær** númerinu en dómstólsorðið, vinnur sá aðili og engin tilvitnun er skráð.

### Afstæð ár — „sama ár" tekur næsta STAKA ártal, aldrei ártal falið inni í öðru númeri
„8. nóvember 2017 … 18. nóvember sama ár" á að leysast á 2017. En `\b` eitt og sér er ekki nóg: það passar líka við ártalið inni í `nr. 91/1991` eða `2020-2021`. `_YEAR_RX` í `citations.py` krefst þess að ártalið standi **stakt** — hvorki tölustafur né `/` né `-` má standa við hliðina á því (`(?<![\d/\-])(1[89]\d\d|20\d\d)(?![\d/\-])`). Án þessa leysti „laga nr. 91/1991 … 18. nóvember sama ár" á 1991 og tilvitnunin mistókst að leysast á rétt skjal. `sl.`/`síðastliðinn` er annað afstætt form: það notar `doc_date` (skjalsins eigin dagsetning), ekki næsta ártal í setningunni.

### Hæstaréttarnúmer með forskeyttum núllum (`055/2001`) verða að staðlast fyrir samanburð
Gagnagrunnurinn geymir sum Hæstaréttarmálsnúmer með forskeyttum núllum (`055/2001`) og fjögur með stöku bili (`243 /2002`), en texti dóma vitnar alltaf í þau án núllanna (`55/2001`). `norm_case_number()` í `citation_resolver.py` fjarlægir bil, hástafar bókstafi og fellir forskeytt núll úr tölulega hlutanum á undan `/` — beitt á **báðar** hliðar (bæði þegar vísirinn er byggður úr `documents.case_number` og þegar númer eru lesin úr texta), svo þau bera alltaf saman rétt.

### `court_window`-tengingar Landsréttar við héraðsdóm eru ágiskanir
Þegar hvorki málsnúmer né dagsetning héraðsdómsins finnst í texta Landsréttar velur `link_appeals.py --mode lrd_herd` þann dóm sama héraðsdómstóls innan 14 daga sem líkist mest. Mælt 25.12.2026 (`appealed_from`): 2.915 af 5.447 tengingum eru svona. Aðeins ein nefnir málsnúmer héraðsdómsins, 683 benda á héraðsdóm sem er **yngri** en úrlausn Landsréttar og langir dómar safna að sér óskyldum málum (S-1075/2023 er tengdur 31 máli). Öryggistalan greinir ekki rangt frá réttu, því tímavillurnar dreifast á öll bil. Það gerir textinn: hve mikill hluti af fimm orða runum héraðsdómsins sem er prentaður í úrlausninni finnst í dómnum sem tengt er á. Af ágiskununum eiga 2.841 undir 10% sameiginlegt og 21 yfir 80%. Með `casenum` eiga 1.359 af 1.608 yfir 80% en 153 undir 10%, og með `court_date` 169 af 924 undir 10%; þær eru óskoðaðar. Notandinn ákvað 25.12.2026 að geyma þetta og sannreyna ágiskanirnar síðar; engu hefur verið eytt. Ekki byggja á `court_window` í úrvinnslu.

### Landsréttarnúmer eru endurnýtt milli úrskurðar og dóms — leyst með dagsetningu/dómsorði, aldrei giskað
Sama málsnúmer getur átt bæði úrskurð og síðar dóm í Landsrétti (og víðar). Sé fleiri en einn frambjóðandi eftir stöðlun númers, þrengir leysarinn með dagsetningu í setningunni (`target_date`, ef til) og annars með orðinu á undan dómstólsorðinu (`Dómur`/`Úrskurður`/`Ákvörðun` → `target_verdict`). Standi fleiri en einn frambjóðandi eftir **allar** þrengingar → `status='ambiguous'`, aldrei valið af handahófi. Tæmi dagsetningarþrengingin frambjóðendahópinn alveg → `status='unresolved'` — leysarinn fellur **aldrei** aftur á ódagsetta frambjóðendur eftir að hafa reynt dagsetningu.

### Héraðsdómsnúmer eru ekki einkvæm milli héraða
Sama málsnúmersform (`E-1234/2020`) getur átt sitt skjal í hverju héraði. Sé staður ekki nefndur í texta (`Hérd.` án viðskeytis) leitar vísirinn yfir **öll** héruð (`court LIKE 'Hérd. %'`) og fleiri en eitt tréff → `ambiguous`; sé staður nefndur (`Hérd. Rvk.` o.s.frv., átta möguleg gildi) leysist það venjulega ótvírætt.

### `F-` er Félagsdómur, og bara-tölu-form Félagsdómsnúmera þurfa sérstaka fallleið
Félagsdómur skipti um málsnúmeraform 2010: `13/2001` fyrir þann tíma, `F-9/2019` eftir — en dómstexti vitnar áfram í bara-tölu-formið óháð ártali (`„í máli nr. 5/2012"`). Forskeytið `F-` **ræður alltaf** Félagsdómi, sama hvaða dómstólsorð stendur við hliðina (§5.3: forskeyti vinnur gegn orði). Vísirinn (`CitationIndex.candidates()`) reynir því, fyrir `target_court == 'Féld.'` með bara-tölu-formi, **báða** lyklana — bara-töluna og `F-`-forskeytta útgáfuna — og sameinar niðurstöðurnar; annars myndi bara-lykillinn missa af öllum Félagsdómsmálum eftir 2010. Mæling: þessi fallleið ein og sér bætti þekju um **+0,87 hlutfallsstig** í deterministic A/B-mælingu.

### Blaðsíðutilvitnanir: bindið ræður, ekki málsnúmerið (24.12.2026)
„Hrd. 1972:920“, „dómasafni réttarins 1996 á bls. 786“, „Hæstaréttar 10. apríl 1997, bls. 1162“ og „Fd. X:282“ finnast í `_reporter_citations()` og leysast á (dómstóll, ártal bindis, blaðsíða). Hefjist nákvæmlega ein úrlausn á síðunni er það hún (1,0); annars sú eina sem nær yfir síðuna (0,7); tvær sem hefjast á sömu síðu → `ambiguous`. Bindi Félagsdóms eru númeruð með rómverskum tölum (`FELD_VOLUMES`). Síður í Hæstaréttardómum frá 1999 leysast ekki: þær úrlausnir komu af vef réttarins án blaðsíðutals (um 490 tilvitnanir, `pre_coverage`).

## Áfrýjunarbrúnir: þriðji ritarinn með ranga stefnu (lagað 01.10.2026)
Reglan er sú sama og í `DocumentLink`: lægra dómstig → hærra ber `appealed_to`, hærra → lægra ber `appealed_from`. `check_link_orientation.py` staðfestir hana yfir alla töfluna. Lagfæringin 26.09.2026 (751a5d1) lagaði `link_appeals.py` og `backfill_hrd_lrd_links.py` en missti af þriðja ritaranum, `_link_via_resolution_link` í `scripts/import_haestirettur.py`, sem skrifaði Hrd → neðra dómstig sem `appealed_to`. Fjögur tilvik sem skriptan fann 29.09. og voru skráð hér sem „eldri, óskyld" voru því ekki leifar heldur **tvö pör úr Hæstaréttarinnflutningi 23.09.** (Hrd. 26/2026 ↔ Lrd. 388/2026 og Hrd. 50/2025 ↔ Hérd. Rvk. E-6483/2024), og hver nýr innflutningur hefði bætt við fleirum.

Ritarinn er lagaður og festur með `test_resolution_link_edges_follow_the_tier_invariant`. Röðunum fjórum (`6fdb5df6…`, `0f000e17…`, `19e5c3d5…`, `45b51474…`) var víxlað í einni færslu; `check_link_orientation.py` skilar núlli á öllum fjórum athugunum. Afturköllun er sama víxlun.

## Ósamræmi í skjölum

Yfirfarið 01.10.2026. Atriðin sem töflan taldi áður upp um CLAUDE.md (`scripts/supervised.sh`, `Renderer.rebuild_all()`, `backfill_render.py`, `migrate_v1.py`, ófullkomin skemalýsing) hurfu þegar CLAUDE.md var stytt og vísar nú á þetta wiki. `engine/collectors/` er ekki lengur til. `sources_catalogue.md` var uppfærð úr grunninum sama dag (92.896 skjöl, 109 heimildir). Tvær heimildir sem voru í `sources`-töflunni en ekki í `engine/config/sources.py` voru lagðar niður sama dag: `innvidara` (12 orðréttar tvítekningar á `innvida`, eytt) og `atvinnuvegar_ra` (2 úrskurðir menningar- og viðskiptaráðuneytisins með lögnúmer sem málsnúmer, fluttir í `vidskiptamal` sem `URVM-2023-11-30`/`URVM-2023-12-20`). Sjá [docs/snapshots/README.md](../snapshots/README.md).

| Atriði | Staða |
|---|---|
| `sources_catalogue.md` → *Athugasemdir*-dálkurinn | Fjöldi og tímabil eru úr grunninum, en tölur inni í athugasemdunum (t.d. „2.807 opin“ hjá ritgerðum) eru frá júní 2026. |

## PDF-skrár bera ekki sama nafn hjá öllum heimildum (lagað 01.10.2026)

Dómstólar (héraðsdómstólar, Landsréttur, Endurupptökudómur) geyma PDF undir `verdict_filename`, bækur undir `external_id` (ISBN) og flestar ritgerðir undir `thesis_stem()`-nafninu frá innflutningi, sem er eldra en núverandi `verdict_filename` þeirra. `has_pdf` og `/api/document/{id}/pdf` leituðu aðeins eftir `external_id` og fundu því **enga** PDF fyrir 30.704 dómsskjöl og ~2.800 ritgerðir sem eiga skrá á diski — lesandinn bauð ekki upp á PDF-sýn fyrir þau. Allir lesendur nota nú `engine.processors.stored_pdf.find_stored_pdf()`, sem reynir nöfnin þrjú í þessari röð. Hæstiréttur á engar PDF-skrár (`raw/haestirettur/` er tóm, dómarnir koma sem HTML).

Úrlausnir úr prentuðu dómasöfnunum eiga enga eigin PDF-skrá: `cut_scan()` klippir síðurnar úr bindinu (`raw_api_data.scan`) þegar beðið er um þær.

## Prentuðu dómasöfnin — gildrur (24.12.2026)

- **Blaðsíðutölur eru oft mislesnar** í textalagi skannanna. `number_pages()` velur númeraröð alls bindisins í einu; ein og ein tala ræður engu.
- **Auðar síður aftast í einu bindi og ónúmeruð fyrsta síða þess næsta** keppa um sama númer. `Page.rank` ræður: síða sem ber sitt eigið númer vinnur, efnisyfirlit milli binda tapa.
- **Númer í efnisskránni eru stundum röng og stundum prentvillur bókarinnar.** Prentið ræður þegar ártal skrárinnar er yngra en dómurinn (20/1983 → 20/1953); prentvillur bókarinnar standa (36/1929 dæmt 1925).
- **Tvær stuttar úrlausnir geta átt sama númer og sama dag.** `dedupe_documents.py` sleppir því röðum með `volume`.
- **HTML-athugasemdir (`<!-- bls. 11 -->`) birtast sem texti í react-markdown.** `showPageMarks()` breytir þeim í „[bls. 11]“ og fjarlægir hinar.

## Stjórnartíðindi, A-deild — gildrur (26.12.2026)

- **Númerin í yfirlitinu eru oft mislesin** (77/2000 las „71“). Röðin leiðréttir þau og það er skráð í `problems`; ein tala ræður engu.
- **Dagsetning í lagasafninu er gildistökudagur laganna**, ekki undirritunardagur: lesin úr línunni „Tóku gildi …“ (`lagasafn_parser._took_effect`). Neðanmálsgrein um væntanlega breytingu getur staðið á undan henni; til 26.12.2026 var dagurinn stundum tekinn þaðan (hegningarlögin fengu 1.4.2027). Endurútgefin lög fá dag endurútgáfunnar, og undirritunardagurinn er notaður þegar gildistöku er ekki getið. Undirskriftin ræður hér, svo yfirlitið, svo spássían. Lög frá desember geta staðið í bindi næsta árs.
- **Sum bindi voru ljóslesin eins og þau væru dönsk** („å“ fyrir „á“). `_no_ring` lagar íslenskar línur en lætur danskar og sænskar standa. Bindin 1948, 1955–1956, 1958 og 1961 eru lökust: 88–92% orða þekkjast í BÍN, annars 93–99%.
- **Texti sem tilheyrir engri grein lendir fremst í `reglugerd_parser.build`.** `_in_place` gefur tölusettum ákvæðum til bráðabirgða og köflum án greina því eigin fyrirsögn, annars færist textinn fram fyrir 1. gr.
- **Röksemdir bráðabirgðalaga eru hluti textans**, en staðfestingarorðin í venjulegum lögum fara í `raw_api_data.preamble`. Lengdin sker úr (250 stafir).
- **Keyrið backfill-skriftur ekki samtímis á sömu heimild.** Þær skrifa í sömu raðir og Postgres stöðvar aðra þeirra (deadlock); skjalið verður þá án efnisgreina þar til keyrt er aftur.
- **Vefur Stjórnartíðinda geymir röng PDF-skjöl við 158/2002 og 152/2004** (fjárlög með sama númeri árið áður). `read_pdf` skilar þá `None` og lögin eru ekki flutt inn.
- **Dagsetningu í texta vefsins og skráðum undirritunardegi ber stundum ekki saman**, og hvorugt er alltaf rétt (72/2012, 32/2020). Hausinn í PDF-skjalinu sker úr.
- **PDF-skjöl 2001–2003 hafa sum engin bil milli orða** heldur aðeins glufu. `words_of` skilur orðin að þar sem glufan er meiri en 0,115 af leturstærð.
- **88/1981 vantar:** hluti bls. 298 er ekki í skönnuninni.

## Stjórnartíðindi, B-deild — gildrur (26.12.2026)

- **Reikningar og verðlagsskrár standa ekki í yfirlitinu** og lentu í texta reglugerðarinnar á undan (nr. 124/1935 náði yfir 137 síður). `stjornartidindi_b.tidy` sker við undirskriftina.
- **30. júní er ekki dagsetning.** reglugerd.is setur 30. júní eða fyrstu daga júlí þar sem dagsetning er óþekkt (um 1.350 reglugerðir til 2000), og sums staðar daginn sem færslunni var breytt (2010, 2012) eða árið 0008. Leiðrétt aðeins þar sem bindið hefur verið lesið (`made_up_date`).
- **Dagsetning reglugerd.is er oft dagurinn sem færslunni var breytt.** 2.349 reglugerðir frá 2001 og síðar báru slíkan dag, t.d. 279 þeirra 26.2.2010 og 106 þeirra 7.4.2015. Leiðrétt 27.12.2026 (`date_stands`): dagurinn stendur ef hann er birtingardagur í Stjórnartíðindum, dagurinn eftir, eða reglugerðin nefnir hann sjálf (líka í upphaflega textanum, þótt gildistöku hafi verið breytt síðar). Annars gildir birtingardagurinn. Tvær undantekningar eru í `READ_BY_HAND` í `import_reglugerdir.py`.
- **Númer getur lent einu of hátt** þegar númerið við fyrirsögnina les ekki og næsta síða byrjar á skjali sem vantar í yfirlitið. Lagað í `scripts/bdeild_corrections.json`; lesarinn sjálfur er óbreyttur, svo ný bindi þarf að bera við síðurnar.
- **Reglugerð getur falist í skjalinu á undan** þegar lína hennar í yfirlitinu les ekki. Leitað var að fyrirsögnunum REGLUGERÐ og REGLUR inni í öðrum skjölum.
- **Bindið 1982, 2. hluti, vantar** (um 100 reglugerðir, þar á meðal 486/1982 og 578/1982).
- **Reglugerð um Stjórnarráð Íslands nr. 96/1969 og reglugerðir Háskólans eru í A-deild.**

## Smærri aðilar frá urlausnir.is — gildrur (25.12.2026)

- **Tollstjóri: mánuðurinn í listanum er alltaf janúar** (227 af 227). Rétta dagsetningin stendur á síðunni sjálfri, undir titlinum.
- **Ríkistollanefnd:** 129 af 135 úrskurðum bera hvergi dagsetningu. Reiturinn er tómur og villa skráð; málsnúmerið segir til um árið.
- **Nefnd um eftirlit með lögreglu:** 11 ákvarðanir enda í miðjum texta í heimildinni og eru merktar.
- **Dagsetning ráðuneytisúrskurðar getur verið birtingardagurinn** (4/2013 er skráður 3.7.2018).
- **Þrír úrskurðir úrskurðarnefndar fjarskipta- og póstmála** (1, 3 og 7/2024) eru ljóslesnir án íslenskra stafa og voru ekki fluttir inn.

## Systurmál eru ekki tvítekningar (25.12.2026)

Tveir starfsmenn í mál við sama vinnuveitanda, tveir sakborningar í sama gæsluvarðhaldsmáli: textarnir geta verið 97–99% eins og kveðnir upp sama dag, en þetta eru tvær úrlausnir. Samanburður á texta einum saman sleppti 27 slíkum áður en það uppgötvaðist. Málsnúmerið þarf líka að vera það sama (`twin()` í `import_island_missing.py`). Þar sem númer vantar þarf að lesa muninn, orð fyrir orð.

## Málsnúmer yfir 1000 litu út eins og ártöl (lagað 25.12.2026)

`1009/2026` fékk athugasemdina „Dagsetning (2026) er 1017 árum seinna en stofnunarár (1009)“. Nú ræður sá helmingur númersins sem getur verið ártal og er nær dagsetningunni. Eldri skjöl halda röngu athugasemdinni (um 540 í níu heimildum) þar til þau eru flutt inn aftur.

## `link_appeals.py --mode all` fækkar tengingum Hæstaréttar (mælt 25.12.2026)

Skriftan eyðir tengingum dómstólaparsins áður en hún býr þær til aftur, líka þeim sem `backfill_hrd_lrd_links.py` gerði eftir beinum hlekk dómstólsins. Hæstiréttur → Landsréttur færi úr 368 í 84 og Hæstiréttur → héraðsdómur úr 6.611 í 6.367. Keyrið á þurru (`--dry-run`) og berið saman við fjöldann í `document_links` fyrst. Örugg röð eftir innflutning dóma: `link_appeals.py --mode lrd_herd`, síðan `backfill_hrd_lrd_links.py` (sem eyðir engu).

Hafi Hæstiréttur vísað máli heim bendir hlekkur dómstólsins (`resolutionLink`) síðar á **nýja** dóm Landsréttar. Slíkum hlekkjum er sleppt (`could_be_appealed`), 18 af 291 þann 25.12.2026.

## Eldri lögfræðirit — gildrur (25.12.2026)

- **PyMuPDF þolir ekki þræði.** Tveir þræðir geta fengið mynd af rangri síðu án villu. `read_eldri_rit.py` notar því sjálfstæð ferli.
- **Öryggi Tesseract segir hvort líkanið er rétt, ekki hvort orðin eru rétt.** Rétt erlent líkan bætir 3–6 stigum við, gotneskt 20–40. Blettur á síðu getur fengið yfir 90, svo tákn án bókstafa eru felld burt óháð öryggi (`_noise`).
- **Stuttar síður segja ekkert um gæði lesturs.** Titilsíða með tíu orðum getur fallið röngum megin; `MIN_WORDS` (40) ver hana.
- **Íslenskt gotneskt letur** (Acta yfirréttarins) skilar aðeins um helmingi orða réttum: f/s og d/ð ruglast. Leit í þeim ritum er gloppótt.
- **Blaðsíðutal getur byrjað upp á nýtt í sama riti** (Dómasafn 1873–1874: 1874 byrjar á bls. 1), svo sama akkeri getur átt við tvær síður.
- **Eldri stafsetning** („rjettur“, „eptir“) er óbreytt í textanum og finnst ekki með nútímarithætti. Það á líka við um eldri dóma Hæstaréttar.

## Tvíteknar renderer-skrár — eytt 01.10.2026

`engine/database/renderer.py` (197 línur) var eldra eintak af RENDER-lags rökfræðinni sem engin skrá flutti inn (staðfest 28.07. og aftur 01.10.2026). Henni var eytt; `engine/processors/renderer.py` er eina eintakið.

## Verkfæri sem voru metin og hafnað fyrir PDF-fótnótur

### `firecrawl/anydoc` — metið 11.08.2026
Rust-bókasafn, engin ML-módel, engir API-lyklar, **23× hraðara** en okkar þáttari (1,2 s á móti 28 s fyrir 682 síður). Prófað á 4 ritgerðum og 2 bókum.

**Skilar núll neðanmálsgreinum úr PDF** — í öllum sex skjölunum. Ástæðan er kerfisleg: anydoc styður neðanmálsgreinar fyrir **skrifstofuskjöl** (DOCX, ODT, EPUB) þar sem þær eru merkingarleg bygging í skránni. Í PDF eru þær eingöngu sjónrænar og það les þær sem venjulegan texta:

```
1Alþt. 2011-2012, A-deild, þskj. 328 – 290 mál. 2Samanber lög nr. 61/2012 ...
```

`anydoc --help` staðfestir að **engar PDF-stillingar eru til** — aðeins `-o`, `-f`, `-h`, `-V`. Ekkert til að stilla. Skjalfest takmörkun: skannaðar PDF-skrár þarfnast OCR sem það gerir ekki.

**Þar sem það er betra:** raunveruleg töflugreining (475 töflulínur í safnriti þar sem við skilum 0 — sumar ósviknar, aðrar ranglega greindar titilsíður) og hraði. **Vert að muna ef DOCX/EPUB-heimild bætist við** — þar væri það líklega besti kosturinn.

⚠️ Talning ein og sér var villandi við matið: fyrsta samanburðurinn sýndi anydoc með fleiri fyrirsagnir og töflur, en skoðun úttaksins leiddi í ljós að „töflurnar“ voru ranglega greint tveggja dálka umbrot með meginmáli klemmdu í reiti. **Skoðaðu úttakið, ekki bara tölurnar.**

## `pdfString` fjarlægt úr `raw_api_data` — 27.09.2026

Fjórar heimildir (heradsdomstolar, haestirettur, landsrettur, endurupptokudomur) geymdu PDF-skjalið **tvisvar**: einu sinni sem skrá á diski (`Lausnir_Data/raw/{short_name}/{verdict_filename}.pdf`, sjá athugasemdina í töflunni hér að ofan um `pdf_path`) og aftur sem base64-streng í `raw_api_data->>'pdfString'`. Það tvítekna afrit var ~56 GB af ~76 GB `documents`-töflunni (heradsdomstolar eitt og sér 53 GB / 24.282 skjöl).

`scripts/migrate_pdfstring_to_disk.py` fjarlægði tvítekninguna, en aðeins eftir að hafa sannreynt sha256 samsvörun milli JSON-strengsins og skráarinnar á diski fyrir hverja línu. Niðurstaðan er ein af:

- **Diskskrá vantaði** → skrifuð atomically úr JSON-bætunum fyrst, svo `pdfString` fjarlægt.
- **Diskskrá er til og er byte-eins** → `pdfString` fjarlægt.
- **Diskskrá er til en er ólík** → **ekkert breytt**, línan skráð og skilin eftir með `pdfString` óhreyft.

Í staðinn fyrir `pdfString` er nú:

```json
{"pdf_sha256": "<sha256 hex>", "pdf_path": "raw/heradsdomstolar/HerdRvk_E-4047-2018_D_27-11-2020.pdf"}
```

`pdf_path` er afstætt við `DATA_DIR` (ekki `RAW_DIR`), svo það er stöðugt óháð því hvar diskurinn er tengdur. `pdf_sha256` er sha256 af skránni sjálfri (staðfest jöfn JSON-bætunum fyrir flutning) og má nota til að greina spillingu í framtíðinni án þess að lesa allt skjalið aftur í JSON.

**`pdf_sha256`/`pdf_path` eru `null` þegar heimildin skilaði aldrei PDF-skjali.** Innflutningsskriftur hafa alltaf varið PDF-ritun með `if pdf_b64:`, svo tómur `pdfString` hefur alltaf þýtt „ekkert PDF til fyrir þetta skjal" — aldrei „0-bæta skrá". Fyrsta útgáfa `migrate_pdfstring_to_disk.py` meðhöndlaði þetta rangt: hún skrifaði 0-bæta `.pdf`-skrá á disk og geymdi `pdf_sha256` sem sha256 af tómum streng (`e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`) plús samsvarandi `pdf_path` — nákvæmlega eins og fyrir skjöl sem raunverulega vantaði skrá fyrir. Það var lagfært 27.09.2026: tómur `pdfString` (eða streng sem afkóðast í núll bæti — hvítrými, stakt `data:...;base64,` forskeyti) fær núna útkomuna `{"pdf_sha256": null, "pdf_path": null}` og engin skrá er skrifuð. Sama lagfæring bætti við `fsync` fyrir `os.replace` og endurlestri-og-sannprófun (`WRITE_VERIFY_FAILED`) eftir hverja ritun áður en JSON er uppfært.

Um 11.800 skjöl höfðu þegar keyrt gegnum gömlu, gölluðu útgáfuna þegar keyrslan var stöðvuð (mest haestirettur). `scripts/remediate_pdfstring_empty.py` hreinsaði þau upp í tveimur umferðum, keyrt einu sinni 27.09.2026: umferð 1 fann línur með `pdf_sha256` = tóma-streng-hassið og eyddi samsvarandi 0-bæta skrá (aðeins ef hún var 0 bæti og breytt sama dag) og núllstillti `pdf_sha256`/`pdf_path`; umferð 2 skannaði diskinn eftir 0-bæta skrám sem umferð 1 fann ekki (skjöl þar sem `UPDATE`-inn hafði verið afturkallaður þegar keyrslan var drepin, svo `pdfString` var enn í JSON-inu) og paraði þær aftur við skjal með `short_name` + `verdict_filename`/`external_id`. Skriptan eyðir aldrei öðru en þessum nákvæmlega skilgreindu 0-bæta gripum.

**Aftur keyrt 26.12.2026 að ósk notandans:** 1.312 dómar Landsréttar og héraðsdómstólanna, sem höfðu bæst við eftir 27.09.2026, báru enn `pdfString` (0,47 GB), því innflutningsskrifturnar skrifa hann alltaf. Öll PDF voru byte-eins á diski og önnur gögn raðanna óbreytt. Frá sama degi keyrir `update_all.py` skriftuna sem síðasta skref (`pdf_cleanup`), að ósk notandans. Sé dómur fluttur inn með einstakri innflutningsskriftu ber hann `pdfString` og vantar `pdf_sha256` þar til skriftan er keyrð; hana þarf til að þekkja nýja úrlausn undir gömlu auðkenni.

**Þetta er eina breytingin sem gerð er á `raw_api_data` eftir að það hefur verið skrifað** — RAW-lagið er annars ósnertanlegt (sjá CLAUDE.md). Breytingin er stýrð, sannreynd byte-fyrir-byte áður en nokkru er eytt úr JSON, og skráð hér til að hún sé ekki misskilin sem brot á RAW-reglunni síðar.

**Taflan minnkar ekki á diski af sjálfu sér.** `UPDATE ... raw_api_data = ...` skilur eftir „dead tuples" — Postgres endurnýtir það pláss innan `documents` en gefur það ekki aftur til stýrikerfisins. Til að taflan taki raunverulega minna pláss á diskinum þarf `VACUUM FULL documents;` (eða samsvarandi, t.d. `pg_repack`) — sem `migrate_pdfstring_to_disk.py` **keyrir ekki sjálft** (læsir töflunni og þarf laust pláss í kringum stærð eftirlifandi töflu, u.þ.b. 20 GB). Sú ákvörðun er hjá þeim sem stýrir keyrslunni, ekki hluti af þessari skriptu.

## Innviðir

### Engin gagnagrunnsafritun
Meðvituð ákvörðun (sjá [08-þróun](08-throun.md)) — endurheimt með endurinnflutningi.

### Import-loggar
`update_all.py` skrifar loggana í `$DATA_DIR/logs/update/{heimild}.log` (sjálfgefið `/Volumes/RuleOfLaw/Lausnir_Data/logs/update/`), ekki lengur í `/tmp/lausnir_update/` sem hreinsaðist við endurræsingu (breytt 01.10.2026). Hver keyrsla skrifar yfir log fyrri keyrslu fyrir sömu heimild.

## Samantektir nefndir.is: óþekkt fyrirsögn felur úrskurð

Ein PDF-skrá á ári geymir alla úrskurði nefndarinnar og `import_nefndir.py` skiptir henni á fyrirsögnum. Fyrirsögn sem er skrifuð öðruvísi („Mál nr. 200//2020“, „Mál nr. 37/2017 - ENDANLEGUR ÚRSKURÐUR“, „Ár 2018, dags. 14. desember 2018, er fundur …“) skildi úrskurðinn eftir **inni í þeim næsta á undan, án viðvörunar**: hann fannst ekki undir eigin númeri og fyrri úrskurðurinn fékk dagsetningu hans. Þannig vantaði 18 úrskurði til 25.12.2026 (5 í vátryggingamálum, 13 um fjármálafyrirtæki). Þeir fundust við að bera textann saman við urlausnir.is. Eyður í númeraröðinni sanna ekkert einar sér, því nefndin sleppir númerum afturkallaðra mála.

Breytt skipting nær aðeins til skráa sem eru lesnar aftur: `--new-only` sleppir þeim sem eru í checkpoint, svo keyra þarf `import_nefndir.py` án þess.

## Tímarit — gildrur (innflutningur 2026-10-03 til 10-10)

### Skráarnöfn á disknum eru NFD
macOS skilar öllum 1.663 nöfnum í sundurliðuðu formi („ð“ og „ó“ sem tvö tákn). Samanburður við NFC-strengi úr Excel, leitir.is eða yfirferðarskrám bregst þögult. **Allt sem er lesið af diski (skráar- og möppunöfn) er stöðlað í NFC áður en það er borið saman eða geymt**; `source_filename` í `raw_api_data` er NFC.

### Árgangur er ekki ár
Árgangsnúmer fylgja ekki árinu: Úlfljótur 1947 = 1. árg. en 1959 = 12. árg. (eitt ár féll úr eftir 1957, 1951 vantar); Lögfræðingur 1. árg. 2006, 2. árg. 2008. `volume_base_year` í `SourceConfig` er **aðeins til vara** og greinin er þá merkt til yfirferðar. Heimildaröð: skrá (Excel/leitir.is) → efnisyfirlit → prentaður haus → skráarnafn → varagildi.

### Úlfljótur: möppuár 1952–57 eru einu ári of snemma
Greiningin notar prentað ár, ekki möppuárið.

### leitir.is krefst URL-kóðunar
Primo-API-ið (`/primaws/rest/pub/pnxs`) skilar HTTP 400 ef bil og íslenskir stafir í fyrirspurn eru ekki URL-kóðaðir. Svörin eru í skyndiminni `Lausnir_Data/cache/timarit/leitir/`.

### Gæði textalags: BÍN-hlutfall og OCR-bönd
Textalag PDF-skránna er ójafnt (miðgildi stafa á síðu: TL 1951–70 um 800, TL frá 1990 um 2.000; Lögmannablaðið 1990–99 479; Úlfljótur 1947–2009 um 2.900). BÍN-hlutfall (`ExtractedText.bin_ratio`) var mælt sem vísbending um slæmt textalag, en í tilraunakeyrslunni voru lág hlutföll **enskar greinar**, ekki slæmur texti. Notandi valdi því `OCR_BIN_RATIO_THRESHOLD = None`: engin sjálfvirk endur-OCR. Þegar texti er skemmdur sést það á lágu öryggi greinar (titill finnst ekki á síðunni) og hún fer í yfirferð. 14 af 43 `review`-heftum höfðu enga grein af því að textalagið vantaði alveg (skönnuð hefti); þau voru lesin með OCR-yfirlagi (sjá „hefti í review“ hér að neðan).

### Blaðsíðukort og varaleið þess
Prentuð tala er aðeins lesin á hluta síðna (50–60% hjá TL og S&S, 10–20% hjá Úlfljóti og Lögmannablaðinu). `printed = pdf_index + k` er fundið línulega; síður sem víkja fá gildi úr sambandinu. Sé `page_map_quality` undir `PAGE_MAP_MIN_QUALITY` (0,5) fer heftið í yfirferð. Prentaðar blaðsíður sem **endurræsa** (TL-árgangar þar sem hvert hefti byrjar á bls. 1 í sumum árum; TL 1973/1993) rugla kortið. **Greinin ræður**: prentað efnisyfirlit getur haft rangar blaðsíður (TL 2016–2020) og þá gildir blaðsíðan sem greinin sjálf ber. Vanti tölu á upphafssíðu er hún lesin af síðunni, úr korti heftisins, eða sett af notanda (`user`); að öðru leyti er talið áfram frá fyrri síðu. Prentun sem sleppir tölu (S&S 2008: 5, 7, 8 …) er skráð í `raw_api_data.page_note`.

### Bundnir TL-árgangar: hefti er lesið af kápu
Í sumum árum bundinna árganga endurræsir blaðsíðutalið í hverju hefti og efnisyfirlit árgangsins nefnir ekki hefti. `import_timarit.py hefti` les prentað hefti af kápum (365 greinar í 15 árgöngum), og `external_id` notar það.

### Eitt PDF getur geymt tvo árganga
TL 1971_1972.pdf (376 síður) er 21. árg. 1971 og 22. árg. 1972, hvort með sitt blaðsíðutal. `SPLIT_FILES` í `engine/timarit/config.py` lýsir síðugluggunum (`pdf_window`); `discover` býr til eina yfirferðarskrá á hluta og `analyze` les aðeins síður hlutans.

### Breytt `external_id` krefst `import --prune` — og nýrra UUID
Greinin er einkvæm á `(source_id, external_id)`. Þegar blaðsíða, hefti eða árgangur greinar breytist breytist `external_id`, og importerinn getur ekki haldið UUID: `--prune` eyðir gömlu röðinni (og skrám) og býr til nýja. Tilvísanir í gamla UUID (t.d. vistuð leit) brotna.

### Vísir `uq_journal_issue` og próf
`uq_journal_issue` (expression-vísir á `(source_id, year, coalesce(volume,-1), coalesce(issue,''))`) er til í lifandi grunni frá 2026-10-09. Gagnagrunnspróf verða að nota **árekstralaus auðkenni** (árgangur 960) svo þau rekist ekki á raunveruleg hefti.

### `analyze` í bakgrunni tekur meira en 30 mínútur á bundnum TL-árgöngum
Keyrðu það **eina heimild í einu**, ekki allar í einu.

### Mállíkanaröðin þarf að vera svöruð í lotunni
Án API-lykils (`ANTHROPIC_API_KEY`) bíða efnisyfirlit og vafaatriði í röð (`scripts/timarit_llm_queue.py`) þar til Claude Code-lotan svarar þeim; engin þögul varaleið. 37 efnisyfirlit voru svöruð þannig í magnkeyrslunni.

### MCP `get_document` og löng grein: `max_chars ≤ 40.000`
Tímaritsgrein getur verið tugir síðna. `get_document` skilar aldrei meira en 40.000 stöfum í `text` (`text_truncated: true`) — lestu langar greinar með `get_passages` (raðað, með `bls.`-akkerum) eða `passage_context`, og vitnaðu í `urlausn` + `anchor`.

### Greinar eru ekki enn í `citations`
`build_citations` nær aðeins yfir `COURT_SOURCES`. Greinar vitna því hvorki í dóma í `citations`/`document_links` né eru taldar sem vitnandi skjöl (eftirfylgni).

### NUL-bæti í textalagi stöðvar innflutning heftis
Skemmt textalag getur borið U+0000 (Lögrétta 2004/1, pdf-síða 25); Postgres hafnar því (`CharacterNotInRepertoireError`) og heftið fær stöðuna `failed` í yfirlitsskránni. `extract_article` strípar það nú í `page_filter` (áður en blaðsíðuoffset eru reiknuð, svo akkerin haldast). Mistókst heftið þegar: setja `status: approved`, `error: null`, keyra `import --source X --issue Y` aftur.

### TL árgangsrit (1973/1993/1996): blaðsíðutal endurræst, tvítekin auðkenni, fléttaðar greinar
Árgangurinn er ein PDF-skrá með efnisyfirliti árgangsins fremst og innra efnisyfirliti við hvert hefti; TL 1973 endurræsir númeringu í hverju hefti (bls. 1 kemur fjórum sinnum fyrir), 1993 að hluta, 1996 byrjar 4. hefti á prentaðri bls. 139. `external_id` ber hefti, og stuttar fréttir sem deila upphafsblaðsíðu fá `-2`-viðskeyti (`assign_external_ids`). Grein getur aðeins haft eitt samfellt pdf-bil: í 1973 2. hefti liggur „Frá dómstólunum“ (bls. 41–44) inni í bili „Viðurlög við skattlagabrotum“ (bls. 29–59) og textinn er því í báðum skjölunum (ákvörðun notanda 10.10.2026). Auglýsingasíður lögmanna eru utan greina.

### Úlfljótur 1995/1996: skrár eru síðubil, grein sem byrjar í miðri síðu
Úlfljóts-skrárnar (`598.pdf`, `255.pdf` …) eru ein á hverja línu í efnisyfirlitstöflunni og ná frá upphafssíðu greinarinnar að síðunni þar sem næsta grein byrjar; sú síða er aðeins í seinni skránni. Þar er efst lok fyrri greinar (hlaupandi haus og setning sem byrjar í miðju) og nýja greinin byrjar neðar. Á yfirlitsskrám er þetta leyst með tveimur reitum á greininni: `extra_pages: [[skrá, frá, til]]` (fyrsta síðan í næstu skrá, `null` = eigin skrá) og `start_at: "titill"` (innflutningur sleppir því sem er ofan við hann á fyrstu síðu; samanburður á bókstöfum og tölustöfum, svo „T ilurð“ og OCR-villur þola sig ekki — veldu merki án þeirra orða). Hali fyrri greinar er heil síða (eins og deildar síður í TL 1973). Töflulínur án skráar (1996: bls. 87, 96–98, 450) verða ekki greinar. Reitirnir eru aðeins skrifaðir í skrár sem nota þá.

### Prentuð blaðsíðutal sleppa tveimur blaðsíðum (2002/1 bls. 98–99)
`numbers_from_start` tekur stökk upp á 2 (ein blaðsíða vantar) og, nýtt, stökk upp á 3 (tvær vantar) þegar næsta síða les einu hærra og blaðsíðukort greinarinnar er ekki á móti. Annars telur það áfram í röð og blaðsíðuakkeri verða tveimur númerum á eftir út greinina.

### Tvídálka síður: línur dálkanna renna saman
`pdfplumber` raðar orðum eftir hæð, svo á tvídálka síðu renna línur dálkanna saman. Um 1 % síðna í Úlfljótssafninu eru tvídálka (málstofur 1995/1996, 2002/1, 2003/3 o.fl.). `extract_article(split_columns=True)` (kveikt fyrir heimildir í `config.SPLIT_COLUMNS_SOURCES`, nú Úlfljótur) les slíka síðu í röð skráarinnar (PyMuPDF, dálk fyrir dálk) án fyrirsagna- og neðanmálsmerkinga á þeirri síðu. Greining: ekkert orð megin yfir miðju nema ≤ 8 % (tilvitnun eða fyrirsögn), 30 % orða hvorum megin. Þegar innflutt hefti hafa tvídálka síður (t.d. 2003/3) eru þær brenglaðar þar til `import --reimport`.

### Lögrétta: greinar númeraðar hver fyrir sig, PDF getur verið með afrit
Lögrétta 2005 númerar greinar með bókstaf í flipa og eigin blaðsíðutali (F 3–53, G 5–18) en framhaldsgrein getur borið árgangstal (169–196) — ekki villa. Lögrétta 2005/2 inniheldur grein Þorgeirs tvisvar (pdf-síður 51–101 afrit af 0–50); fyrra eintakið er notað, athugasemd í yfirlitsskránni. Auglýsingasíður eru felldar úr PDF-um (Lögrétta 2007/3: bls. 267–268 vantar, kortið stekkur 205 → 206 → 208).

## Tímarit — ólokið (10.10.2026)

- **0 hefti í `review`** (öll 43 flutt inn 10.–12.10.2026). Síðustu 14 (skannanir: LMBL 1995–97, Lögrétta 2006/2, 2015/1, 2016/2, 2020/1, 2023/1, TL 2007/1) fengu OCR og greinalista:
  - **OCR-yfirlag:** skannaðar skrár eru lesnar með `tesseract isl` (300 dpi) og vistaðar á sömu hlutfallslegu slóð í `Lausnir_Data/ocr_timarit/`; skjalasafnið `dropfolder_timarit/` er óbreytt. `import_timarit._archive_file()` les OCR-afritið ef það er til, og `_is_ocr_copy` kveikir á `flow_order` (PyMuPDF-lestrarröð, því pdfplumber blandar dálkum saman í OCR-texta) og fellir burt blaðsíðutal og hlaupandi haus („Lögmannablaðið“) efst/neðst (`_drop_running_lines`).
  - **Lögmannablaðið** er skannað sem opnur (kápa + opnur); opnur eru klofnar í staka blaðsíðu fyrir OCR og prentuð síða = PDF-vísir + 1. Auglýsingar og smáfréttir eru ekki greinar; grein á miðri síðu notar `start_at`, fyrri greinin fær alla síðuna. OCR-textalag blaðsíðna með töflu/mynd í miðjum dálkum getur verið rangraðað (t.d. 1997/1 bls. 8).
  - **Sannprófun á titlum:** greinalistar voru bornir saman við leitir.is (Lögrétta heitir þar „Tímarit Lögréttu“) og fyrirsagnir á hverri síðu (stærsta letur í textalagi). Það fann 1 rangan titil (undirkafla í stað greinar), 9 greinar sem vantaði og 14 höfunda; leitir.is sjálft hefur stundum rangar blaðsíður (1997/2) og blaðsíður í Lögréttu 2016/2 eru 2 lægri en prentaðar tölur — prentuð síða ræður.
  - Lögrétta 2015/1: tvö afrit af tveimur greinum í PDF (aðeins fyrra flutt), bls. 16–19 og 265 vantar; 2006/2: blaðsíðutöl áætluð úr efnisyfirliti greinanna (±1–2).
- **Greinar sem vitnandi skjöl** — útvíkka `build_citations` yfir `JOURNAL_SOURCES`.
- **MDE-efni** (`mde_is` fyrir íslenskar reifanir, `mde` fyrir enskar heilar úrlausnir) — frestað að ósk notanda; sér forskrift síðar.
- **Nákvæmni:** samþykkisúttekt 92/101 (strangt) og 94/101 (vantandi undirtitill talinn réttur), um 93% — 98% markið náðist ekki; notandi samþykkti 10.10.2026. Villur dreifðar (yfirskrift á undan titli, stafsetning, myndatextahöfundur, stytt undirtitill).

## Ólokið verk

### 1. PDF-útdráttur fyrir bækur
**Staða:** rannsókn kláruð, engin innleiðing.

Bækur eru tvenns konar og þurfa ólíkar pípur:
- **Native-text** (engin heilsíðumynd) — texti er réttur, vantar aðeins markdown-strúktúr → Docling í venjulegum ham
- **Skönnuð** (heilsíðumynd á hverri síðu) — textalagið er skemmt (rómverskar tölur, efnisyfirlit) → Docling `--force-ocr`

Greiningaraðferð: `page.images` þekja í pdfplumber, ~5 síður í sýni. Af 3 bókum í dag eru 2 native-text og 1 skönnuð.

Full úttekt: `docs/logfraedibaekur-pdf-extraction-investigation.md`.

### 2. ~~Bókahaus í `DocPanel.tsx`~~ — LOKIÐ 28.07.2026
Leyst með `case_number_is_title` svæðinu í `/api/document`. Á við bæði bækur og ritgerðir. Sjá [07-framendi](07-framendi.md).

### 3. Merkingarleit (embeddings)
`embedding vector(3072)` dálkurinn er til og `pgvector` uppsett, en 0 skjöl eru fyllt og engin vektorleit er útfærð. Kerfisvítt verk (öll 92.908 skjölin), ekki bókasértækt. Matið 27.09.2026 leggur til vektora á efnisgreinar og `summary` (`halfvec(1024)`, HNSW, RRF með `fts_is`) frekar en á heilt `body_text`.

### 4. Smærri atriði úr READINESS_PLAYBOOK
- ~~Ákveða hvort `mcp-postgres` MCP-þjónninn eigi að hafa read-only aðgang í stað fulls read/write~~ Leyst 2026-09-29: `lausnir_ro` + `engine/mcp` (sjá [10-mcp](10-mcp.md)).
- ~~Íhuga varanlegri geymslu import-logga~~ Leyst 2026-10-01: `$DATA_DIR/logs/update/`.

## Öryggisákvarðanir sem standa

Þrjár þriðju aðila OCR-greinar voru metnar og **hafnað**, óháð því hvaða útdráttartól verður fyrir valinu:

| Módel | Ástæða |
|---|---|
| `baidu/Unlimited-OCR` | Krefst NVIDIA CUDA (hardkóðað `.cuda()`), enginn GPU á þessari vél |
| `sabafallah/Unlimited-OCR-Universal` | Óstaðfestur einstaklingsútgefandi, krefst `trust_remote_code=True` (keyrsla á handahófskenndum kóða) |
| `AutomatosX/AX-Unlimited-OCR-3B-MoE-MLX-MXFP8` | Óstaðfestur útgefandi, mælir með óendurskoðuðum þýddum C++ keyrsluham frá sama aðila |
