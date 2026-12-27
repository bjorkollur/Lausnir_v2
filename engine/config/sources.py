"""
Per-source configuration. Add one SourceConfig entry per source instead of
writing if/elif branches in the pipeline.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

_SLUG_RE = re.compile(r'^[a-z0-9_-]+$')

_DATA_DIR = os.environ.get("DATA_DIR", "/Volumes/RuleOfLaw/Lausnir_Data")
MARKDOWN_DIR: str = os.path.join(_DATA_DIR, "markdown")
RAW_DIR: str = os.path.join(_DATA_DIR, "raw")
DROPFOLDER_DIR: str = os.path.join(_DATA_DIR, "dropfolder")
TIMARIT_DROPFOLDER_DIR: str = os.path.join(_DATA_DIR, "dropfolder_timarit")


@dataclass
class PdfCrop:
    header_pt: float = 0.0
    footer_pt: float = 0.0
    skip_header_on_first: bool = False
    # Size-based heading detection (héraðsdómstólar): {pt: "## "}
    heading_sizes: dict[float, str] = field(default_factory=dict)
    # Font-based heading detection (landsréttur): substring match on font name
    # e.g. {"BoldMT": "## "} matches "TimesNewRomanPS-BoldMT"
    heading_fonts: dict[str, str] = field(default_factory=dict)


@dataclass
class SourceConfig:
    short_name: str
    display_name: str
    abbreviation: str          # used in `documents.court` column
    instance_tier: int         # 1=first, 2=appeals, 3=supreme
    has_lower_court: bool      # True if body may embed lower court text
    parse_parties: str         # 'gegn' | 'role_based' | 'none'
    verdict_type_default: str  # fallback when not detected from text
    verdict_types_allowed: list[str] = field(default_factory=lambda: [
        "Dómur", "Úrskurður", "Niðurstaða", "Álit", "Dómsúrskurður",
    ])
    case_number_prefix: str = ""   # e.g. 'E-', 'S-', '' — used for validation
    pdf_crop: PdfCrop | None = None
    h1_use_display_name: bool = False  # True → H1 uses full display_name instead of court abbreviation
    case_number_is_title: bool = False  # True → case_number holds free-text title (theses); skip case-number-shape validation
    court_aliases: list[str] = field(default_factory=list)  # other values doc.court may take (PFS. before FST., Samkr. before NS.)
    foreign_case_numbers: bool = False  # True → not Icelandic 'N/YYYY' numbering (MDE application nos. '26374/18'); skip shape/year checks
    # True → PDFs carry academic footnotes; parse_pdf pairs the superscript marker
    # with its note text by position and emits GFM footnotes. Court rulings and
    # tribunal decisions have no footnotes, so this stays off for them.
    has_footnotes: bool = False
    stjornarradid_source: bool = False  # True → source is on stjornarradid.is; sweep via sync_stjornarradid.py
    # ── Kind of source (spec 2026-10-03 §4.1) ────────────────────────────────
    kind: str = "ruling"              # 'ruling' | 'book' | 'journal'
    issue_term: str | None = None     # 'hefti' | 'tbl.' — wording in urlausn; None → no issue level
    citation_name: str | None = None  # journal name in urlausn; None (standalone works) → urlausn omits it,
                                      # while labels (markdown header etc.) fall back to display_name
    cite_by_date: bool = False        # web journal: urlausn gives the full publication date, no volume/pages
    cite_by_author: bool = False      # book: urlausn is "Eldri rit. Höfundur: Titill (1945)", no day and no type
    has_keywords: bool = True         # False → the texts never carry keywords; their absence is no flaw
    lang_default: str = "is"
    # Year of volume 1. Used ONLY as a last resort when no registry, TOC or printed
    # header gives the volume — and then the article is flagged for review: Úlfljótur
    # skipped a year after 1957, Lögfræðingur's 2nd volume is 2008 (spec §3).
    volume_base_year: int | None = None

    def __post_init__(self) -> None:
        if not _SLUG_RE.match(self.short_name):
            raise ValueError(
                f"SourceConfig short_name must be lowercase ASCII letters, digits, "
                f"underscores or hyphens only — got {self.short_name!r}"
            )

    def markdown_path(self, verdict_filename: str) -> Path:
        """Full path to .md file: {MARKDOWN_DIR}/{short_name}/{verdict_filename}.md"""
        return Path(MARKDOWN_DIR) / self.short_name / f"{verdict_filename}.md"

    def pdf_path(self, verdict_filename: str) -> Path:
        """Full path to .pdf file: {RAW_DIR}/{short_name}/{verdict_filename}.pdf"""
        return Path(RAW_DIR) / self.short_name / f"{verdict_filename}.pdf"


# ─── Registry ────────────────────────────────────────────────────────────────

_SOURCES: list[SourceConfig] = [
    SourceConfig(
        short_name="haestirettur",
        display_name="Hæstiréttur",
        abbreviation="Hrd.",
        instance_tier=3,
        has_lower_court=True,
        parse_parties="gegn",
        verdict_type_default="Dómur",
        # Ákvörðun: two in the printed volumes (1971, 1982).
        verdict_types_allowed=["Dómur", "Úrskurður", "Niðurstaða", "Álit", "Dómsúrskurður", "Ákvörðun"],
        case_number_prefix="",
    ),
    SourceConfig(
        short_name="landsrettur",
        display_name="Landsréttur",
        abbreviation="Lrd.",
        instance_tier=2,
        has_lower_court=True,
        parse_parties="gegn",
        verdict_type_default="Dómur",
        case_number_prefix="",
        pdf_crop=PdfCrop(
            header_pt=0.0,
            footer_pt=65.0,
            skip_header_on_first=False,
            # "Bold" matches both old PDFs (Times New Roman,Bold / Times New Roman Bold,Bol)
            # and new PDFs (TimesNewRomanPS-BoldMT). Italic variants are excluded by
            # _heading_marker() — see extractor.py.
            heading_fonts={"Bold": "## "},
        ),
    ),
    SourceConfig(
        short_name="heradsdomstolar",
        display_name="Héraðsdómstólar",
        abbreviation="Hérd.",  # prefix — full abbr includes location, e.g. 'Hérd. Rvk.'
        instance_tier=1,
        has_lower_court=False,
        parse_parties="role_based",
        verdict_type_default="Dómur",
        case_number_prefix="",
        pdf_crop=PdfCrop(
            header_pt=65.0,
            footer_pt=62.0,
            skip_header_on_first=True,
            # Section headings are 12pt bold — same size as body text, so font-based
            # detection is needed. "Bold" matches TimesNewRomanPS-BoldMT and similar.
            heading_fonts={"Bold": "## "},
        ),
    ),
    SourceConfig(
        short_name="felagsdomur",
        display_name="Félagsdómur",
        abbreviation="Féld.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="gegn",
        verdict_type_default="Dómur",
        verdict_types_allowed=["Dómur", "Úrskurður", "Ákvörðun"],
        case_number_prefix="",
        pdf_crop=PdfCrop(
            header_pt=0.0,
            footer_pt=65.0,
            skip_header_on_first=False,
            heading_fonts={"Bold": "## "},
        ),
    ),
    SourceConfig(
        short_name="samkeppni",
        display_name="Samkeppniseftirlitið",
        abbreviation="SKE",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Ákvörðun",
        # Umsögn: the authority's opinion on draft legislation and regulations,
        # issued under c-lið 1. mgr. 8. gr. samkeppnislaga — not a ruling in a
        # case, but argued on the same competition-law grounds and cited alike.
        verdict_types_allowed=["Ákvörðun", "Úrskurður", "Álit", "Umsögn"],
        case_number_prefix="",
        pdf_crop=PdfCrop(
            header_pt=0.0,
            footer_pt=40.0,
            skip_header_on_first=False,
            heading_fonts={"Bold": "## "},
        ),
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="fjolmidlanefnd",
        display_name="Fjölmiðlanefnd",
        abbreviation="FMN.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Ákvörðun",
        verdict_types_allowed=["Ákvörðun", "Álit"],
        case_number_prefix="",
        pdf_crop=PdfCrop(
            header_pt=60.0,
            footer_pt=40.0,
            skip_header_on_first=False,
            heading_fonts={"Bold": "## "},
        ),
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="fjarskiptastofa",
        display_name="Fjarskiptastofa",
        abbreviation="FST.",          # PFS. fyrir pre-2021-07-01 — sett í import script
        court_aliases=["PFS."],
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",         # Málsaðilar → defendants handvirkt í import script
        verdict_type_default="Ákvörðun",
        verdict_types_allowed=["Ákvörðun", "Úrskurður", "Bráðabirgðaákvörðun", "Stjórnvaldssekt", "Dómsmál"],
        case_number_prefix="",
        pdf_crop=PdfCrop(
            header_pt=60.0,
            footer_pt=40.0,
            skip_header_on_first=False,
            heading_fonts={"Bold": "## "},
        ),
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="yfirskattanefnd",
        display_name="Yfirskattanefnd",
        abbreviation="YSKN.",
        instance_tier=2,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="neytendastofa",
        display_name="Neytendastofa",
        abbreviation="NS.",           # Samkr. fyrir ákvarðanir samkeppnisráðs (til 1. júlí 2005) — sett í import script
        court_aliases=["Samkr."],
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Ákvörðun",
        verdict_types_allowed=["Ákvörðun"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="afryjunarnefnd_neytendamala",
        display_name="Áfrýjunarnefnd neytendamála",
        abbreviation="ÁNM.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",         # kærandi → plaintiffs, Neytendastofa → defendants í import script
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="urnefnd_vatrygg",
        display_name="Úrskurðarnefnd í vátryggingamálum",
        abbreviation="ÚRVÁT.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",         # aðilar nafnlausir í heimildinni (M, V)
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="urnefnd_fjarmal",
        display_name="Úrskurðarnefnd um viðskipti við fjármálafyrirtæki",
        abbreviation="ÚRFJÁR.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",         # aðilar nafnlausir í heimildinni (M, F)
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="efta_domstollinn",
        display_name="EFTA-dómstóllinn",
        abbreviation="EFTAd.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",         # 'X v Y' úr API → plaintiffs/defendants í import script
        verdict_type_default="Dómur",
        verdict_types_allowed=["Dómur", "Ráðgefandi álit", "Úrskurður"],
        case_number_prefix="E-",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="esb_domstollinn",
        display_name="Dómstóll Evrópusambandsins",
        abbreviation="ESBd.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",         # úr textanum → plaintiffs/defendants (engine/processors/cjeu.py)
        verdict_type_default="Dómur",
        verdict_types_allowed=["Dómur", "Úrskurður", "Álit", "Ákvörðun"],
        case_number_prefix="",        # C- = Dómstóllinn, T- = Almenni dómstóllinn, F- = Starfsmannadómstóllinn; enginn stafur til 1989
        foreign_case_numbers=True,
        h1_use_display_name=True,
        lang_default="en",
    ),
    SourceConfig(
        short_name="mde",
        display_name="Mannréttindadómstóll Evrópu",
        abbreviation="MDE",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",         # 'X v. ICELAND' úr HUDOC → plaintiffs/defendants í import script
        verdict_type_default="Dómur",
        verdict_types_allowed=["Dómur", "Ákvörðun"],
        case_number_prefix="",        # case_number = kærunúmer (26374/18)
        foreign_case_numbers=True,
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="kaeruna_voruthjonusta",
        display_name="Kærunefnd vöru- og þjónustukaupa",
        abbreviation="KVÞ.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],  # Álit: kærunefnd lausafjár- og þjónustukaupa, til 2019
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        # Líka málskotsnefnd Lánasjóðs íslenskra námsmanna (L-mál, til 2020), sem varð málskotsnefnd Menntasjóðs (M-mál).
        short_name="malskotsnefnd_namsmanna",
        display_name="Málskotsnefnd Menntasjóðs námsmanna",
        abbreviation="MSKN.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Bókun"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    # Smærri aðilar af urlausnir.is (scripts/import_urlausnir_smaerri.py).
    SourceConfig(
        short_name="tollstjori",
        display_name="Tollstjóri",
        abbreviation="TOLL.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="rikistollanefnd",
        display_name="Ríkistollanefnd",
        abbreviation="RTN.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="nefnd_eftirlit_logreglu",
        display_name="Nefnd um eftirlit með lögreglu",
        abbreviation="NEL.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Ákvörðun",
        verdict_types_allowed=["Ákvörðun"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="obyggdanefnd",
        display_name="Óbyggðanefnd",
        abbreviation="ÓBN.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Bókun"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="nefnd_domarastorf",
        display_name="Nefnd um dómarastörf",
        abbreviation="NUD.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Ákvörðun",
        verdict_types_allowed=["Ákvörðun", "Álit"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="endurskodendarad",
        display_name="Endurskoðendaráð",
        abbreviation="ESR.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Ákvörðun",
        verdict_types_allowed=["Ákvörðun", "Álit", "Áminning"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="reikningsskilanefnd",
        display_name="Reikningsskila- og upplýsinganefnd",
        abbreviation="RSN.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Álit",
        verdict_types_allowed=["Álit"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="samgongustofa",
        display_name="Samgöngustofa",
        abbreviation="SGS.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Ákvörðun", "Dómur"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="urskurdarnefnd_logmanna",
        display_name="Úrskurðarnefnd lögmanna",
        abbreviation="ÚLM.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="gegn",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="uua",
        display_name="Úrskurðarnefnd umhverfis- og auðlindamála",
        abbreviation="UUA.",
        instance_tier=2,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="enf",
        display_name="Eftirlitsnefnd fasteignasala",
        abbreviation="ENF.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Álit",
        verdict_types_allowed=["Álit", "Ákvörðun", "Umburðarbréf"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="hugverkastofa",
        display_name="Hugverkastofa",
        abbreviation="HVS.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="gegn",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=[
            "Andmæli vörumerki",
            "Áfrýjun vörumerki",
            "Niðurfelling vörumerki",
            "Endurveiting einkaleyfi",
            "Áfrýjun einkaleyfi",
            "Ógilding hönnun",
            "Ógilding vörumerki",
            "Andmæli einkaleyfi",
            "Áfrýjun hönnun",
        ],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="landsdomar",
        display_name="Landsdómur",
        abbreviation="Ld.",
        instance_tier=3,
        has_lower_court=False,
        parse_parties="gegn",
        verdict_type_default="Dómur",
        verdict_types_allowed=["Dómur", "Úrskurður"],
        case_number_prefix="",
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="malskotsbeidnir",
        display_name="Málskotsbeiðnir Hæstaréttar",
        abbreviation="Hrd. málsk.",
        instance_tier=3,
        has_lower_court=False,
        parse_parties="gegn",
        verdict_type_default="Ákvörðun",
        verdict_types_allowed=["Ákvörðun"],
    ),
    SourceConfig(
        short_name="endurupptokudomur",
        display_name="Endurupptökudómur",
        abbreviation="Eud.",
        instance_tier=3,
        has_lower_court=False,
        parse_parties="role_based",
        verdict_type_default="Úrskurður",
    ),
    SourceConfig(
        short_name="personuvernd",
        display_name="Persónuvernd",
        abbreviation="Persónuvnd.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit", "Ákvörðun", "Niðurstaða"],
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="umbodsmadur",
        display_name="Umboðsmaður Alþingis",
        abbreviation="UA",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Álit",
        verdict_types_allowed=["Álit", "Bréf"],
        case_number_prefix="",
        pdf_crop=None,
    ),
    SourceConfig(
        short_name="afryjunarnefnd_haskoli",
        display_name="Áfrýjunarnefnd í kærumálum háskólanema",
        abbreviation="ÁKH.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="gegn",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="knhus",
        display_name="Kærunefnd húsamála",
        abbreviation="KNHÚS",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="gegn",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="urvel",
        display_name="Úrskurðarnefnd velferðarmála - Almannatryggingar",
        abbreviation="ÚRVEL",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="kaeruna_utlend",
        display_name="Kærunefnd útlendingamála",
        abbreviation="KNU",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    # ── Úrskurðarnefnd velferðarmála – undirflokkar ───────────────────────────
    SourceConfig(
        short_name="urvel_atv",
        display_name="Úrskurðarnefnd velferðarmála - Atvinnuleysistryggingar og vinnumarkaðsaðgerðir",
        abbreviation="ÚRVEL.Atv.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="gegn",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="urvel_felag",
        display_name="Úrskurðarnefnd velferðarmála - Félagsþjónusta og húsnæðismál",
        abbreviation="ÚRVEL.Fþh.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="gegn",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="urvel_faed",
        display_name="Úrskurðarnefnd velferðarmála - Fæðingar- og foreldraorlof",
        abbreviation="ÚRVEL.Fo.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="gegn",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="urvel_greid",
        display_name="Úrskurðarnefnd velferðarmála - Greiðsluaðlögunarmál",
        abbreviation="ÚRVEL.Ga.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="gegn",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        stjornarradid_source=True,
        h1_use_display_name=True,
    ),
    SourceConfig(
        short_name="urvel_barna",
        display_name="Úrskurðarnefnd velferðarmála - Barnaverndarmál",
        abbreviation="ÚRVEL.Bv.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="gegn",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    # ── Stærri nefndir ────────────────────────────────────────────────────────
    SourceConfig(
        short_name="mannanafnanefnd",
        display_name="Mannanafnanefnd",
        abbreviation="MNN",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="kaeruna_utbod",
        display_name="Kærunefnd útboðsmála",
        abbreviation="KÚ.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="gegn",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit", "Ákvörðun"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="urnefnd_uppl",
        display_name="Úrskurðarnefnd um upplýsingamál",
        abbreviation="ÚU.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="innvida",
        display_name="Úrskurðir á málefnasviði innviðaráðuneytisins",
        abbreviation="Ú.Ir.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="yfirfasteignamat",
        display_name="Yfirfasteignamatsnefnd",
        abbreviation="YFM.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="kaeruna_jafnr",
        display_name="Kærunefnd jafnréttismála",
        abbreviation="KJM.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="matsnefnd_eignarnam",
        display_name="Matsnefnd eignarnámsbóta",
        abbreviation="MN.Enb.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="gegn",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="endurupptakunefnd",
        display_name="Endurupptökunefnd",
        abbreviation="Enduruppt.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="urnefnd_hollusta",
        display_name="Úrskurðarnefnd samkvæmt lögum um hollustuhætti og mengunarvarnir",
        abbreviation="ÚRHOL.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="urnefnd_verdtryggt",
        display_name="Úrskurðarnefnd um leiðréttingu verðtryggðra fasteignaveðlána",
        abbreviation="ÚRVFL.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="urnefnd_raforka",
        display_name="Úrskurðarnefnd raforkumála",
        abbreviation="ÚRR.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="urnefnd_kosninga",
        display_name="Úrskurðarnefnd kosningamála",
        abbreviation="ÚRKM.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="sveitarstj_alit",
        display_name="Álit\xa0á sviði sveitarstjórnarmála",
        abbreviation="Sveitastj.M.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Álit",
        verdict_types_allowed=["Álit", "Úrskurður"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="lausn_stundar",
        display_name="Nefnd vegna lausnar um stundarsakir",
        abbreviation="Nefnd.Lausn",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="matsnefnd_lax",
        display_name="Matsnefnd samkvæmt lögum um lax- og silungsveiði",
        abbreviation="M.Lax.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    # ── Ráðuneytaúrskurðir ────────────────────────────────────────────────────
    SourceConfig(
        short_name="velferdar_raduneyti",
        display_name="Úrskurðir velferðarráðuneytisins 2011-2018",
        abbreviation="ÚRVEL.11-18",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="sjavarutv",
        display_name="Úrskurðir um sjávarútveg og fiskeldi",
        abbreviation="ÚRSJÁ.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="heilbrigdi_raduneyti",
        display_name="Úrskurðir heilbrigðisráðuneytis",
        abbreviation="Ú.Hr.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="stjornsyslu_kaerur",
        display_name="Stjórnsýslukærur - úrskurðir",
        abbreviation="Ú.SSK",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="umhverfi_raduneyti",
        display_name="Úrskurðir umhverfis-٫ orku- og loftslagsráðuneytisins",
        abbreviation="Ú.UOLr.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="matvael_land",
        display_name="Úrskurðir um matvæli og landbúnað",
        abbreviation="ÚRMAT.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="mennta_raduneyti",
        display_name="Úrskurðir mennta- og barnamálaráðuneytisins",
        abbreviation="Ú.MBr.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="landskjor",
        display_name="Úrskurðir landskjörstjórnar",
        abbreviation="LKS.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="felag_hus_raduneyti",
        display_name="Úrskurðir félags- og húsnæðismálaráðuneytisins",
        abbreviation="Ú.FHr.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="ferdathjod",
        display_name="Úrskurðir ferðaþjónusta",
        abbreviation="ÚRFÞ.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="vidskiptamal",
        display_name="Úrskurðir viðskiptamál",
        abbreviation="ÚRVM.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="innanr_utl",
        display_name="Úrskurðir innanríkisráðuneytisins á sviði útlendingamála fram til 1. janúar 2015",
        abbreviation="Ú.Ir.Ú.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="mnh_raduneyti",
        display_name="Úrskurðir á málefnasviðum menningar-٫ nýsköpunar- og háskólaráðuneytisins",
        abbreviation="Ú.MNHr.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="forseta_raduneyti",
        display_name="Úrskurðir forsætisráðuneytisins",
        abbreviation="Ú.Fr.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="kosninga_ursk",
        display_name="Úrskurðir vegna kosninga",
        abbreviation="ÚRKOSN.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    SourceConfig(
        short_name="utanr_raduneyti",
        display_name="Úrskurðir utanríkisráðuneytisins",
        abbreviation="Ú.ur.",
        instance_tier=1,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Úrskurður",
        verdict_types_allowed=["Úrskurður", "Álit"],
        h1_use_display_name=True,
        stjornarradid_source=True,
    ),
    # ── Fræðirit (Skemman) ────────────────────────────────────────────────────
    SourceConfig(
        short_name="logfraediritgerdir",
        display_name="Lögfræðiritgerðir (Skemman)",
        abbreviation="Ritg.",
        instance_tier=1,           # á ekki við ritgerðir — import skrifar doc.instance_tier=None
        has_lower_court=False,
        parse_parties="none",      # Höfundur/Leiðbeinandi → plaintiffs handvirkt í import
        verdict_type_default="Ritgerð",
        verdict_types_allowed=["Ritgerð"],
        case_number_prefix="",     # titill fer í case_number — ekkert forskeyti
        pdf_crop=None,             # sækjum „Heildartexti"-skrána og tökum hráan texta
        h1_use_display_name=True,
        case_number_is_title=True, # titill, ekki málsnúmer — slepptu málsnúmers-validation
            has_footnotes=True,   # fræðirit með neðanmálsgreinum
        kind="book",               # bók eða ritgerð, ekki dómur (spec 2026-10-03 §4.1)
    ),
    # ── Lögfræðibækur (dropfolder) ────────────────────────────────────────────
    SourceConfig(
        short_name="logfraedibaekur",
        display_name="Lögfræðibækur",
        abbreviation="Bók.",
        instance_tier=1,           # á ekki við bækur — sama og logfraediritgerdir
        has_lower_court=False,
        parse_parties="none",      # höfundur → plaintiffs[0].name handvirkt í import
        verdict_type_default="Bók",
        verdict_types_allowed=["Bók"],
        case_number_prefix="",     # titill fer í case_number — ekkert forskeyti
        pdf_crop=None,
        h1_use_display_name=True,
        case_number_is_title=True, # titill, ekki málsnúmer — sama og logfraediritgerdir
            has_footnotes=True,   # fræðirit með neðanmálsgreinum
        kind="book",               # bók eða ritgerð, ekki dómur (spec 2026-10-03 §4.1)
    ),
    # Rit frá 1846–1951, skönnuð á urlausnir.is. Sér heimild svo að úreltur réttur blandist ekki nýju bókunum
    # (samþykkt 25.12.2026). Neðanmálsgreinar standa í textanum eins og þær voru lesnar.
    SourceConfig(
        short_name="eldri_logfraedirit",
        display_name="Eldri lögfræðirit",
        abbreviation="Eldri rit.",
        instance_tier=1,           # á ekki við bækur — sama og logfraedibaekur
        has_lower_court=False,
        parse_parties="none",      # höfundar → plaintiffs, einn í færslu
        verdict_type_default="Bók",
        verdict_types_allowed=["Bók"],
        h1_use_display_name=True,
        case_number_is_title=True,
        kind="book",
        cite_by_author=True,
    ),
    # ── Tímarit og fræðigreinar (spec 2026-10-03) ─────────────────────────────
    *[
        SourceConfig(
            short_name=short, display_name=display, abbreviation=abbr,
            instance_tier=1, has_lower_court=False, parse_parties="none",
            verdict_type_default=default_type,
            verdict_types_allowed=["Fræðigrein", "Ritstjórnargrein", "Ritdómur",
                                   "Viðtal", "Frétt", "Dómareifun", "Annað"],
            case_number_prefix="", pdf_crop=None, h1_use_display_name=True,
            case_number_is_title=True, has_footnotes=True,
            kind="journal", issue_term=term, citation_name=cite, volume_base_year=base,
            cite_by_date=(short == "ulfljotur_vefrit"),
        )
        for short, display, abbr, cite, term, base, default_type in [
            ("timarit_logfraedinga", "Tímarit lögfræðinga", "TL", "Tímarit lögfræðinga", "hefti", 1951, "Fræðigrein"),
            ("ulfljotur", "Úlfljótur", "Úlfljótur", "Úlfljótur", "tbl.", 1947, "Fræðigrein"),
            ("ulfljotur_vefrit", "Úlfljótur — vefrit", "Úlfljótur vefrit", "Úlfljótur vefrit", None, None, "Fræðigrein"),
            ("logmannabladid", "Lögmannablaðið", "Lögmannablaðið", "Lögmannablaðið", "tbl.", 1995, "Annað"),
            ("logretta", "Lögrétta", "Lögrétta", "Lögrétta", "tbl.", 2004, "Fræðigrein"),
            ("logfraedingur", "Lögfræðingur (Þemis, HA)", "Lögfræðingur", "Lögfræðingur", "tbl.", None, "Fræðigrein"),
            ("logbru", "Lögbrú", "Lögbrú", "Lögbrú", "tbl.", None, "Fræðigrein"),
            ("stjornmal_stjornsysla", "Stjórnmál og stjórnsýsla", "Stjórnmál og stjórnsýsla", "Stjórnmál og stjórnsýsla", "tbl.", 2005, "Fræðigrein"),
            ("rannsoknir_lagadeild", "Rannsóknir í félagsvísindum — Lagadeild", "Rannsóknir í félagsvísindum", "Rannsóknir í félagsvísindum", None, None, "Fræðigrein"),
            ("fraedigreinar_ymsar", "Ýmsar fræðigreinar", "Fræðigrein", None, None, None, "Fræðigrein"),
        ]
    ],
]

# Index by short_name for O(1) lookup
SOURCE_REGISTRY: dict[str, SourceConfig] = {s.short_name: s for s in _SOURCES}

JOURNAL_SOURCES: tuple[str, ...] = tuple(s.short_name for s in _SOURCES if s.kind == "journal")


# ── Lagasafn Alþingis (48 chapters + lagasafn_00) ──────────────────────────────────────────

LAGASAFN_KAFLAR: list[tuple[int, str]] = [
    (1,  "Stjórnskipunarlög o.fl."),
    (2,  "Mannréttindi"),
    (3,  "Forseti Íslands"),
    (4,  "Alþingi og lagasetning"),
    (5,  "Dómstólar og réttarfar"),
    (6,  "Framkvæmdarvaldið"),
    (7,  "Sveitarfélög"),
    (8,  "Opinberir starfsmenn"),
    (9,  "Stjórnsýsla"),
    (10, "Almannaskráning, hagskýrslur o.fl."),
    (11, "Ríkisfjármál og ríkisábyrgðir"),
    (12, "Eignir og framkvæmdir ríkisins"),
    (13, "Skattar og gjöld"),
    (14, "Utanríkismál og ýmsar alþjóðastofnanir"),
    (15, "Öryggismál"),
    (16, "Ríkisborgararéttur, útlendingar o.fl."),
    (17, "Löggæsla og almannavarnir"),
    (18, "Refsilög, fangelsismál o.fl."),
    (19, "Fjársafnanir, happdrætti o.fl."),
    (20, "Trúfélög og kirkjumál"),
    (21, "Menntun, æskulýðsstarfsemi og íþróttir"),
    (22, "Menningarmál"),
    (23, "Fjölmiðlun"),
    (24, "Heilbrigðismál"),
    (25, "Almannatryggingar, félagsþjónusta o.fl."),
    (26, "Vinnuréttur"),
    (27, "Atvinnurekstur"),
    (28, "Verslun og viðskipti"),
    (29, "Bankar og fjármálafyrirtæki"),
    (30, "Vátryggingar"),
    (31, "Iðnaður"),
    (32, "Náttúruauðlindir og orkumál"),
    (33, "Sjávarútvegur, fiskveiðar og fiskirækt"),
    (34, "Landbúnaður"),
    (35, "Umhverfismál"),
    (36, "Mannvirkjagerð, húsnæðismál og brunamál"),
    (37, "Samgöngur og vöruflutningar"),
    (38, "Póstur, sími og fjarskipti"),
    (39, "Ferðaþjónusta, veitingastarfsemi o.fl."),
    (40, "Persónuréttindi"),
    (41, "Málefni barna"),
    (42, "Sifjaréttindi"),
    (43, "Erfðaréttindi"),
    (44, "Kröfuréttindi"),
    (45, "Félög, firmu og stofnanir"),
    (46, "Hlutaréttindi"),
    (47, "Hugverka- og einkaréttindi"),
    (48, "Byggðamál"),
]

_LAGASAFN_VT_ALLOWED = [
    "Lög", "Forsetaúrskurður", "Forsetabréf", "Auglýsing",
    "Reglugerð", "Samþykkt", "Tilskipun", "Bréf",
]

# Laws in force that Alþingi has not yet placed in a chapter: new acts appear in the
# number index (lagas.nr.html) before any chapter index lists them. sync_lagasafn moves
# them into their chapter once one is assigned.
LAGASAFN_UTAN_KAFLA: tuple[int, str] = (0, "Ný lög utan kafla")


def lagasafn_label(kafli_num: int, kafli_label: str) -> str:
    return f"{kafli_num}. {kafli_label}" if kafli_num else kafli_label


for _kafli_num, _kafli_label in [*LAGASAFN_KAFLAR, LAGASAFN_UTAN_KAFLA]:
    _sn = f"lagasafn_{_kafli_num:02d}"
    SOURCE_REGISTRY[_sn] = SourceConfig(
        short_name=_sn,
        display_name=lagasafn_label(_kafli_num, _kafli_label),
        abbreviation="Lög",
        instance_tier=0,
        has_lower_court=False,
        parse_parties="none",
        verdict_type_default="Lög",
        verdict_types_allowed=_LAGASAFN_VT_ALLOWED,
        case_number_prefix="",
        pdf_crop=None,
    )
del _kafli_num, _kafli_label, _sn


# ── Reglugerðasafn ────────────────────────────────────────────────────────────
# One source for every regulation, in force or repealed (documents.in_force). The text
# is consolidated where api.reglugerd.is has it; documents.text_status says how far.
# What no website has comes from the scanned volumes of Stjórnartíðindi, section B, 1930–2000
# (scripts/read_bdeild.py): 'original', and in_force NULL where reglugerd.is does not know it.
# See docs/reglugerdir-aaetlun.md.
SOURCE_REGISTRY["reglugerdir"] = SourceConfig(
    short_name="reglugerdir",
    display_name="Reglugerðasafn",
    abbreviation="Rg.",
    instance_tier=0,
    has_lower_court=False,
    parse_parties="none",
    verdict_type_default="Reglugerð",
    verdict_types_allowed=["Reglugerð", "Breytingarreglugerð", "Reglur"],
    case_number_prefix="",
    pdf_crop=None,
)

# ── Lögskýringargögn Alþingis ────────────────────────────────────────────────
# Bills with their explanatory notes, and committee opinions, from 1999. case_number is
# "{document}/{parliament}" ('622/148'), so the N/YYYY checks do not apply.
SOURCE_REGISTRY["logskyringargogn"] = SourceConfig(
    short_name="logskyringargogn",
    display_name="Lögskýringargögn Alþingis",
    abbreviation="Þskj.",
    instance_tier=0,
    has_lower_court=False,
    parse_parties="none",
    verdict_type_default="Frumvarp",
    verdict_types_allowed=["Frumvarp", "Nefndarálit"],
    case_number_prefix="",
    foreign_case_numbers=True,
)

# ── Stjórnartíðindi, A-deild ─────────────────────────────────────────────────
# Acts as they were first printed: to 2000 cut out of the scanned volumes (scripts/import_stjornartidindi.py), from
# 2001 taken from the gazette's website (scripts/import_stjornartidindi_web.py, weekly). documents.text_status is
# 'original' and in_force NULL, and a search leaves them out unless asked for (engine/search/queries.py). The law in
# force is in lagasafn_*.
SOURCE_REGISTRY["stjornartidindi_a"] = SourceConfig(
    short_name="stjornartidindi_a",
    display_name="Stjórnartíðindi, A-deild (frumtextar)",
    abbreviation="Stjtíð. A",
    instance_tier=0,
    has_lower_court=False,
    parse_parties="none",
    verdict_type_default="Lög",
    verdict_types_allowed=[
        "Lög", "Breytingalög", "Bráðabirgðalög", "Auglýsing", "Forsetaúrskurður", "Forsetabréf", "Konungsúrskurður", "Konungsbréf",
        "Ríkisstjóraúrskurður", "Ríkisstjórabréf", "Ráðuneytisúrskurður", "Ráðuneytisbréf", "Opið bréf", "Tilskipun", "Reglugerð", "Reglur", "Samþykkt", "Þingsályktun", "Annað",
    ],
    case_number_prefix="",
    has_keywords=False,
)


def get_config(short_name: str) -> SourceConfig:
    try:
        return SOURCE_REGISTRY[short_name]
    except KeyError:
        raise ValueError(f"Unknown source: {short_name!r}. Add it to engine/config/sources.py")


def all_configs() -> list[SourceConfig]:
    return list(_SOURCES)
