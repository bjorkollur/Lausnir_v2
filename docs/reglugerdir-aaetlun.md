# Reglugerðasafn í Lausnir: útfærsluáætlun

Drög 19.11.2026, uppfærð sama dag eftir svör við opnu spurningunum. Byggt á könnun á api.reglugerd.is, eldri vef reglugerd.is og Stjórnartíðindum (sjá líka [stjornartidindi-adgangur.md](stjornartidindi-adgangur.md)). Ekkert hefur verið sótt í magni. Beðið er svars við leyfisbeiðni, því robots.txt á api.reglugerd.is er `Disallow: /`.

## Markmið

1. Allar reglugerðir í reglugerðasafninu, bæði gildandi og brottfallnar, um 14.700 alls.
2. Sem flestar gildandi reglugerðir með **öllum breytingum færðum inn**.
3. Skýr merking á reglugerðum þar sem breytingar hafa ekki verið færðar inn (`pending`), og á þeim sem eru aðeins til sem frumtexti.
4. Hægt að vitna í reglugerðir úr dómum og úrskurðum, og fletta upp einstökum greinum eins og í lagasafni.

## Heimildirnar þrjár

| Heimild | Hvað fæst | Hömlur |
|---|---|---|
| **api.reglugerd.is** (sama og island.is/reglugerdir) | Skrá yfir allar reglugerðir. Uppfærður texti sem merkt HTML, viðaukar, ráðuneyti, lagakaflar, `history` (breytingar og staða þeirra), `effects`, texti á tilteknum degi (`/on/{dags}`) | robots.txt bannar. **Bíður leyfis** |
| **www.reglugerd.is** (eldri vefur, Eplica) | Reglugerðir sem hafa ekki verið fluttar yfir: **frumtexti** (breytingar ekki færðar inn) og lýsigögn í `rinfo`-reit (breytingareglugerðir, „Felld brott með“, stofnreglugerð, PDF eða .doc) | Crawl-delay 5 s. Yfirlitssíður skila 503, en stakar síður virka |
| **api.stjornartidindi.is** | Allar reglugerðir sem birtar voru **frá 2001** (11.078): frumtexti sem HTML eins og hann var birtur, lýsigögn og `pdfUrl`. Uppfletting eftir númeri | Engin robots.txt. Opið API |
| **adverts.stjornartidindi.is** | Opinber PDF-útgáfa B-deildar (`B_nr_540_2020.pdf`), birtur texti eins og hann gildir að lögum | Engin robots.txt (S3) |

api.reglugerd.is og eldri vefurinn **skipta reglugerðunum á milli sín**. Eldri vefurinn áframsendir (302) þær sem hafa verið fluttar á island.is, og API-ið skilar `redirectUrl` fyrir hinar. Í úrtaki fannst hver reglugerð á öðrum hvorum staðnum.

**Frumtexti frá um 2005 kemur úr Stjórnartíðindum, ekki af eldri vefnum.** Eldri vefurinn geymir líka aðeins frumtexta, svo Stjórnartíðindi gefa sama innihald, en með betri lýsigögnum og án 5 sekúndna biðar. Í ljós kom við söfnunina (20.11.2026) að **auglýsingar Stjórnartíðinda frá 2001–2004 hafa engan HTML-texta**, aðeins línuna „B deild - Útgáfud.: …“; textinn er þá bara í PDF. Frá 2005–2006 er textinn í HTML. Eldri vefurinn þarf því fyrir reglugerðir frá því fyrir ~2005 sem ekki eru í api.reglugerd.is.

## Staða textans: hve margar fá allar breytingar

Úrtak af 100 gildandi stofnreglugerðum úr API-inu:

| Staða | Hlutfall | Áætlað af 2.466 | Texti í Lausnir |
|---|---|---|---|
| Engar breytingar | 71% | ~1.750 | Upphaflegi textinn er gildandi texti |
| Allar breytingar færðar inn | 20% | ~490 | Uppfærður texti úr API |
| **Einhverjar breytingar ófærðar** (`pending`) | 7% | ~170 | Uppfærður texti úr API, **merktur** |
| Aðeins á eldri vef | 2% | ~50 | Frumtexti, **merktur** ef breytingar eru til |

**Um 91% gildandi stofnreglugerða fá því fullan uppfærðan texta beint úr API-inu.** Hinar eru merktar.

### `text_status`: nýr dálkur

| Gildi | Merking | Birting |
|---|---|---|
| `unamended` | Engin breytingareglugerð | Engin merking |
| `consolidated` | Allar breytingar í `history` hafa `status: published` | Engin merking |
| `pending` | Ein eða fleiri breytingar hafa `status: pending` | Borði: „Ekki er búið að færa allar breytingar inn: 504/2025, 1152/2025“, með hlekkjum á breytingareglugerðirnar sjálfar, sem eru líka í safninu |
| `original` | Frumtexti (úr Stjórnartíðindum eða af eldri vef), breytingar til en ekki færðar inn | Borði: „Frumtexti. Breytingar hafa ekki verið færðar inn: …“ |

Ófærðu breytingarnar eru vistaðar sem listi (`pending_amendments`), svo hægt sé að leita að og telja slíkar reglugerðir.

### Hvernig fjölgar uppfærðum reglugerðum með tímanum
- **Vikuleg sync** sækir aftur allar reglugerðir með `pending` eða `original`. Þegar opinbera uppfærslan nær þeim (`pending` → `published`, eða eldri vefurinn fer að áframsenda), skiptir Lausnir sjálfkrafa yfir í uppfærða textann og fjarlægir merkinguna.
- **Eigin uppfærsla Lausnir (síðari valkostur, ekki í fyrstu útgáfu):** fyrir `pending` mætti færa breytingarnar inn sjálfvirkt, með LLM og yfirlestri, og birta sem „Óopinber uppfærsla Lausnir“, aðskilið frá opinbera textanum. Ég mæli ekki með þessu í byrjun. Röng uppfærsla sem lítur út fyrir að vera gildandi texti er verri en skýr merking, og opinbera uppfærslan nær flestum innan fárra mánaða.

## Gagnalíkan

**Heimild.** Ein heimild, `reglugerdir` („Reglugerðasafn“, skammstöfun **`Rg.`**), sem nýr flokkur í heimildatrénu. Lagakaflar og ráðuneyti eru síur innan heimildarinnar, ekki sérstakar heimildir eins og í lagasafni, því ein reglugerð getur tilheyrt fleiri lagaköflum.

| Dálkur | Gildi |
|---|---|
| `external_id` | `0540-2020` |
| `case_number` | `540/2020` (án núlls fremst) |
| `court` | `Rg.` |
| `urlausn` | `Rg. 540/2020 3. júní 2020 – Reglugerð`, á sama sniði og lög („Alþingi 37/1993 1. janúar 1994 – Lög“). Í texta er vitnað til hennar sem „reglugerð nr. 540/2020“ |
| `summary` | Heiti: „Reglugerð um fiskeldi.“ |
| `verdict_type` | `Reglugerð` (stofnreglugerð) eða `Breytingarreglugerð` |
| `document_date` | Gildistaka (`effectiveDate`), eins og í lagasafni. Undirritunar- og birtingardagur eru í `raw_api_data` |
| `body_text` / `provisions` | Þáttað úr `chapter__title`/`article__title` (API) eða miðjusettum `<p>` (eldri vefur) á sama sniði og lög: `N. gr. M. mgr.` Viðaukar sem sérstakir hlutar. Lagaspjaldið og `/api/provision` virka þá óbreytt |
| `raw_api_data` | Allt JSON-svarið úr api.reglugerd.is, og/eða auglýsingin úr Stjórnartíðindum, eða lýsigögn úr `rinfo` af eldri vef. `origin: reglugerd_api \| stjt \| eplica` segir hvaðan textinn kemur |
| **nýtt** `in_force` | `true`/`false`. Brottfallnar reglugerðir eru **geymdar**, því eldri dómar vísa til þeirra. Sama regla verður tekin upp í lagasafni (sjá að neðan) |
| **nýtt** `text_status` | Sjá að ofan |
| **nýtt** `pending_amendments` | `["504/2025", "1152/2025"]` |

Hrágögn á disk: `Lausnir_Data/raw/reglugerdir/{external_id}.json` (api.reglugerd.is), `.stjt.json` (Stjórnartíðindi), `.html` (eldri vefur), `.pdf` (Stjórnartíðindi) og `.doc` (eldri viðhengi).

### Brottfallin lög í lagasafni (ákveðið 19.11.2026)
`in_force` gildir líka um lagasafnið:
- **`sync_lagasafn.py`:** lög sem detta af númeralistanum fá `in_force = false` í stað þess að vera eytt. `--prune` hverfur, eða verður aðeins notað til að eyða skjölum sem voru flutt inn fyrir mistök.
- **Endurheimt:** 13 lög sem voru felld brott 4. og 11.11.2026 eru endurheimt úr afritunum í `Lausnir_Data/snapshots/` (`lagasafn_brottfallin_2026-11-04/` og `lagasafn_prune_2026-11-11/`), merkt `in_force = false`.
- **Eldri brottfallin lög:** um 810 brottfallin lög hafa skrá í ZIP-skránni, en aðeins með brottfallstilvísun, ekki texta. Texti þeirra fengist úr eldri útgáfum lagasafnsins eða úr A-deild Stjórnartíðinda (frá 2001). Það er sér verkefni og ekki hluti af þessari áætlun.
- **Leit og lagaspjald:** gildandi lög eru sjálfgefin, og brottfallin lög eru sýnd með borða: „Felld úr gildi“.

**Tengingar** (`document_links`), nýjar `relation`-tegundir. **Bíða áfanga 5:** leitin og lesandinn telja í dag öll tengsl önnur en `cites` sem áfrýjunartengsl (`has_appeal_links`, „Tengd mál“), svo þau þurfa eigin meðferð þar fyrst. Upplýsingarnar eru í `raw_api_data` (`api.history`, `api.effects`, `amended_by`, `eplica.rinfo`).
- `amends`: breytingarreglugerð → stofnreglugerð (úr `history`, `effects` og `rinfo`)
- `repealed_by`: brottfallin → sú sem felldi hana brott
- `authorized_by`: reglugerð → lög sem hún er sett með stoð í („sett með heimild í 6. gr. laga nr. 68/2023“). Þá getur lagaspjaldið sýnt „Reglugerðir settar með stoð í lögunum“.

## Gagnaöflun (eftir að leyfi fæst)

Fyrst eru hrágögnin sótt og vistuð á disk. Síðan er þáttað og flutt inn sem sérstakt skref, sem má endurtaka án þess að sækja aftur.

| Skref | Fjöldi beiðna | Hraði | Tími |
|---|---|---|---|
| Skrá: `/years`, `/search?year=Y&iA=true&iR=true` síðuflett, `/regulations/all/current/minimal` | ~500 | 1/s | ~10 mín |
| Texti úr API: `/regulation/{nr}/current` | ~14.700 | 1/s | ~4 klst |
| Stjórnartíðindi: allar `b-deild-reglugerd` frá 2001, upptalning og síðan hver auglýsing | ~11.200 | 1/s | ~3 klst |
| Eldri vefur: reglugerðir frá því fyrir ~2005 sem api.reglugerd.is vísar frá | ~4.000–5.000 | 1 á 5,5 s | ~6–8 klst |
| PDF úr Stjórnartíðindum (`originalDoc` eða PDF-hlekkur á eldri vef) | ~11.000 | 1/s | ~3 klst, ~3 GB |

Öll söfnun heldur stöðu (checkpoint) og má halda áfram eftir rof. Notandaauðkenni auðkennir Lausnir.

**PDF.** Opinbera B-deildar-útgáfan er vistuð sem varanlegt hrágagn. PDF-skráin sem API-ið býr til er ekki vistuð, aðeins hlekkurinn (`pdfVersion`), því hún verður til úr textanum og breytist með hverri uppfærslu.

**Gildrur sem komu í ljós við söfnunina (20.11.2026):**
- Leitin í Stjórnartíðindum (`/adverts-lean`) skilar mest 10.000 færslum. Eftir síðu 100 (pageSize 100) endurtekur hún síðustu síðuna með `hasNextPage: true`. Upptalningin fer því ár fyrir ár og hættir við reiknaðan síðufjölda. `fetch_reglugerdir.py catalog` ver sig á sama hátt fyrir `/regulations/newest`: síða með engu nýju stöðvar upptalninguna og leit eftir árum fyllir í.
- api.reglugerd.is: leitin (`/search`) hefur fasta síðustærð 30.
- Postgres á ytri disknum missti aðgang að gagnaskránum sínum 13.11.2026 („Interrupted system call“) og var endurræstur 20.11.2026 með `pg_ctl stop -m fast`; launchd ræsti hann aftur.

## Tilvitnanir úr dómum og úrskurðum

- `provision_extractor` les nú „reglugerðar nr. 540/2020“ sem lagatilvísun (`law: "540/2020"`), og það rekst á við lög með sama númer. Bæta þarf við `kind: "rg"` í `cited_provisions` og keyra `backfill_cited_provisions.py` aftur.
- Lagatilvísanaglugginn í framendanum flettir þá upp í `reglugerdir` í stað lagasafns.
- **Texti á dómsdegi:** API-ið getur skilað reglugerð eins og hún var á tilteknum degi (`/on/{dags}`). Í fyrstu útgáfu birtist hlekkur, „Sjá texta eins og hann var 12. mars 2021“, á island.is. Síðar mætti vista sögulegar útgáfur þeirra reglugerða sem vitnað er til.
- Á mælikvarðanum „reglugerð nr. X/ÁÁÁÁ“ einum vísa 59% úrskurða kærunefndar útlendingamála og 64% hjá úrskurðarnefnd velferðarmála til reglugerðar (frá 2025), en 18% Hæstaréttardóma (frá 2024).

## Sync (vikulega)

Útfært 30.11.2026 (`fetch_reglugerdir.py sync` + `sync_reglugerdir.py`). Frávik frá drögunum hér að neðan: lið 3 er stýrt af `effects` nýrra reglugerða, því skráin yfir gildandi reglugerðir ber ekki `lastAmendDate`. Liður 4 er leystur með því að spyrja API-ið aftur um gildandi reglugerðir án texta, fjórðung þeirra í viku, í stað þess að spyrja eldri vefinn.


1. `/regulations/newest`, flett þar til komið er að þekktum reglugerðum: nýjar reglugerðir.
2. `/regulations/all/current/minimal` borið saman við `in_force`: nýbrottfallnar fá `in_force = false` (ekki eytt).
3. Sótt aftur: allar með `text_status` `pending` eða `original`, og þær sem hafa nýrri `lastAmendDate`.
4. Eldri vefur: athugað hvort reglugerð með `origin: eplica` er farin að áframsenda á island.is. Ef svo er, er skipt yfir í API-textann.
5. Síðan `backfill_passages.py`, `backfill_fts_is.py` og tilvitnanauppfærsla.

## Áfangar

| # | Áfangi | Þarf leyfi? |
|---|---|---|
| 0 | Þáttari, gagnalíkan og próf á þeim ~20 reglugerðum sem sóttar voru í könnuninni (úr báðum vefjum) | Nei |
| 1 | Gildandi stofnreglugerðir (2.466) úr API, ásamt `text_status`-merkingu, passages og leit | Já |
| 2 | Gildandi breytingareglugerðir. Þær sem vantar í api.reglugerd.is koma úr Stjórnartíðindum (frá 2001) eða af eldri vef | Já, fyrir upptalninguna |
| 3 | PDF úr Stjórnartíðindum | Nei (en eðlilegt að bíða) |
| 4 | Brottfallnar reglugerðir: frá 2001 úr Stjórnartíðindum, eldri af eldri vef | Já, fyrir upptalninguna úr API |
| 4b | `in_force` í lagasafni og endurheimt þeirra 13 brottföllnu laga. **Lokið 20.11.2026** | Nei |
| 5 | Tengingar (`amends`, `repealed_by`, `authorized_by`) og reglugerðatilvísanir í `cited_provisions`. **Lokið 26.11.2026**, sjá að neðan | Nei |
| 6a | Vikuleg sync. **Lokið 30.11.2026**: `scripts/sync_reglugerdir.py`, keyrð af `update_all.py`; sjá `docs/wiki/04-innflutningur.md` § Reglugerðir | Nei |
| 6b | Framendi (flokkur, síur, borðar) og uppfærsla á `lausnir-leit` í Úrvinnslu. **Lokið 2.12.2026**, sjá að neðan | Nei |

## Ákvarðanir (19.11.2026)

1. **Skammstöfun:** `Rg.`
2. **Brottfallin lög og reglugerðir eru geymd** með `in_force = false`, bæði í reglugerðasafni og lagasafni.
3. **Önnur stjórnvaldsfyrirmæli í B-deild** (gjaldskrár, samþykktir o.fl.) eru ekki hluti af þessu að sinni. Reglugerðir og reglur 1930–2000 úr prentuðu bindunum bætast við frá 26.12.2026, sjá `docs/superpowers/specs/2026-12-26-bdeild-reglugerdir-design.md`. Leiðbeiningar um aðgang eru í [stjornartidindi-adgangur.md](stjornartidindi-adgangur.md).
4. **Leyfi:** beðið eftir svari við beiðni um aðgang að api.reglugerd.is.

## Áfangi 5: útfærsla (26.11.2026)

- **Tengingar:** `scripts/link_reglugerdir.py` (rök í `engine/processors/reglugerd_links.py`) endurbyggir öll reglugerðatengsl eftir hvern innflutning. Hver tenging er vistuð í báðar áttir: `amends`/`amended_by`, `repeals`/`repealed_by` og `authorized_by`/`authorizes` (reglugerð → lög).
  - Breytingar og brottfall koma úr `history` og `effects` í API-inu og rinfo-reitnum á gamla vefnum.
  - Lagastoð kemur úr texta reglugerðarinnar („Reglugerð þessi er sett með stoð í … laga nr. X/ÁÁÁÁ“, einnig eldra sniðið „nr. 18 22. apríl 1959“).
  - Fyrsta keyrsla: 5.774 breytingar, 5.172 brottföll og 13.183 lagastoðir (9.744 reglugerðir), alls 48.258 raðir. 4.892 lagastoðir vísa á lög sem ekki eru í lagasafninu, aðallega brottfallin lög.
- **Áfrýjunartengsl:** `has_appeal_links` og „Tengd mál“ telja nú aðeins áfrýjunartengslin fjögur, ekki allt annað en `cites`. Reglugerðatengsl koma í `regulation_links` í `/api/document/:id` og birtast sem „Tengd fyrirmæli“. `/api/law/:id` skilar `regulations` („Reglugerðir settar með stoð í lögunum“).
- **Tilvísanir:** reglugerðatilvísun er vistuð sem `{"rg": "540/2020", "gr": 4, "mgr": 3}` í stað `{"law": …}`. Ekki var notað `kind: "rg"` eins og áætlað var, því JSONB-samanburðurinn (`@>`) í lagaákvæðasíunni gæti þá ekki útilokað reglugerðir frá leit að lögum með sama númeri.
  - Tegundin ræðst af síðasta lykilorði á undan númerinu.
  - ESB-gerðir („reglugerð (EB) nr. 261/2004“) haldast `law`, eins og áður.
  - Leitarsían skilur „4. gr. reglugerðar nr. 540/2020“ og „Rg. 540/2020“.
  - Í úrtaki 3.000 úrlausna fundust 9.341 reglugerðatilvísanir, og 91% þeirra vísa á reglugerð í safninu.

## Framendi og leit (áfangi 6b, 2.12.2026)

- **Leit:** brottfallin lög og reglugerðir (`in_force = false`) eru sjálfgefið undanskilin í `/api/search`, `/api/facets` og MCP-`search`. `include_repealed=true` tekur þau með; í vefnum er það gátreiturinn „Taka með brottfallin lög og reglugerðir“ undir „Gildi“ (`repealed=1` í slóð). Úrlausnir hafa `in_force = NULL` og síast aldrei.
- **Niðurstöðulisti:** merkið „brottfallin“ (rautt), „breytingar ófærðar“ eða „frumtexti“.
- **Lesandi:** borði ofan við texta (`DocStatus.tsx`): fallin úr gildi (með hlekk á reglugerðina sem felldi hana brott), ófærðar breytingar (`pending_amendments`, með hlekkjum, fyrstu 12 sýndar), frumtexti (breytingareglugerðir taldar upp). Lagasíðan sýnir sama borða fyrir brottfallin lög. Fyrirsögnin er „Reglugerð nr. 540/2020“, og hliðardálkurinn hefur hlekk á úrlausnir sem vísa í reglugerðina (`provision=Rg. 540/2020`).
- **Texti:** `renderer.to_markdown` hefur eigin framsetningu fyrir reglugerðir: kaflar `##`, greinar `###`, málsgreinamerkin („1. gr. 2. mgr.“) falin og hver lína sér málsgrein. Áður rann textinn saman og „1. gr.“ varð númeraður listi.
- **`lausnir-leit`** í Úrvinnslu lýsir reglugerðum, `text_status`, tengslum og `{"rg": …}`-tilvísunum. Þar kemur fram hvað virkar strax (SQL) og hvað bíður sameiningar (`scope=["reglugerdir"]`, `include_repealed`, `regulation_links`).
- **Ekki gert:** síur eftir lagakafla og ráðuneyti innan reglugerðasafnsins, og vistun eldri útgáfa reglugerða.
