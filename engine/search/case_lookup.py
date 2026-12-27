"""Looking a case up by its number.

The lemmatiser keeps letters only, so a keyword search drops every digit: before
2025-12-25 „527/2024“ listed the whole database and „C-311/18“ searched for the
letter „c“. ``parse_case_query`` decides whether a search string names a case, and
the ``*_sql`` functions find the case itself and the documents that mention it.

Pure: no database access here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from engine.config.sources import SOURCE_REGISTRY
from engine.processors.citation_resolver import norm_case_number
from engine.processors.citations import COURT_WORDS, MONTHS

MAX_NUMBERS = 10
# documents.court of statutes in force, of regulations, and of acts as first printed (Stjórnartíðindi)
STATUTES, REGULATIONS, ORIGINALS = "Alþingi", "Rg.", "Stjtíð. A"
LONG_TEXT_BYTES = 25_000        # stored size of a text that may hold more than 16,383 words

_HYPHENS = "-\u2010\u2011\u2013"               # '-', hyphen, non-breaking hyphen, en dash
_NUMBER = re.compile(
    rf"(?<![\w/.{_HYPHENS}])(?:(?P<letter>[A-ZÁÐÉÍÓÚÝÞÆÖ]{{1,3}})\s?[{_HYPHENS}]\s?)?(?P<n>\d{{1,8}}[A-Z]?)\s?/\s?(?P<y>\d{{1,4}})(?![\w/])", re.I)
# What an EU case number may end on ("C-101/07 P"), and "o.fl." after the first of many joined cases.
_AFTER_NUMBER = re.compile(r"(?<=\d)\s+(?:P|PPU|RENV|REV|DEP|R|o\.\s?fl\.?)(?!\w)")
# A number without a slash: "2018-119", "KNU15010002", "F-001-22".
_LOOSE_NUMBER = re.compile(r"(?=.*\d)(?:\w+(?:-\w+)+|[^\W\d_]+\d+|\d{6,})")
_DATE = re.compile(rf"(?:dags\.?\s*)?(\d{{1,2}})\.\s*({'|'.join(MONTHS)})\s+(\d{{4}})", re.I)
# Where in a ruling, or in a printed volume; says nothing about which case.
_PLACE = re.compile(r"(?:\b(?:19|20)\d\d,?\s*)?\bbls\.?\s*\d+(?:\s*[-–]\s*\d+)?|(?:\d+\.\s*[-–]\s*)?\d+\.\s*mgr\b\.?"
                    r"|\bmgr\.?\s*\d+(?:\s*[-–]\s*\d+)?|\bhluti\s+\d+", re.I)
# "– Dómur" and "– Frumvarp" at the end of a citation that has a date.
_KIND = re.compile(r"\s[-–—]\s[^\d–—]{3,40}$")
_WORD = re.compile(r"[^\s,;:()\[\]„“”\"–—]+")
_FILLER = frozenset("""mál máli máls málið málinu málsins málum mála nr no númer í og and af frá dags sbr
    dómur dómi dóms dóminn dóminum dómnum dómsins úrskurður úrskurði úrskurðar úrskurðurinn álit áliti álits álitið
    ákvörðun ákvörðunar ákvörðunin case cases joined judgment order opinion the of in""".split())

# How people name a court or an institution, besides the abbreviations of the source registry.
# The last line has older abbreviations that still stand in documents.court.
_NAMES: list[tuple[str, str]] = [
    *COURT_WORDS.items(),
    (r"EFTA(?:[- ]?dómstól\w*)?", "EFTAd."),
    (r"Evrópudómstól\w*|Dómstól\w*\s+Evrópusambandsins|ESB[- ]dómstól\w*|CJEU|ECJ", "ESBd."),
    (r"Mannréttindadómstól\w*(?:\s+Evrópu)?|ECHR", "MDE"),
    (r"umboðsma(?:ður|nn\w*)(?:\s+Alþingis)?|SUA", "UA"),
    (r"Stj(?:órnar|\.\s?)tíð(?:indi|inda|indum)?\.?\s*A(?:[- ]?deild)?", ORIGINALS),
    (r"l(?:ög|aga|ögum|ögin)", STATUTES),
    (r"reglugerð\w*|regl(?:ur|um|na)", REGULATIONS),
    *((re.escape(a[:-1]) + r"\.?", a) for a in ("PFS.", "Samkr.", "Áfr. hásk.", "Ú.Sr.")),
]


def _court_patterns() -> list[tuple[re.Pattern[str], str]]:
    """Longest abbreviation first. „URVEL“ is read as „ÚRVEL“; some rows are even filed so."""
    short = {a for a in COURT_WORDS.values()}
    short |= {c.abbreviation for n, c in SOURCE_REGISTRY.items()
              if c.abbreviation and not c.case_number_is_title and not n.startswith("lagasafn")}
    pairs = [(r"\s*".join(re.escape(w.rstrip(".")) + r"\.?" for w in a.split()), a) for a in sorted(short, key=len, reverse=True)]
    return [(re.compile(rf"(?<!\w)(?:{re.sub('^Ú', '[ÚU]', p)})(?!\w|-\d)", re.I), court) for p, court in [*pairs, *_NAMES]]


_COURTS = _court_patterns()
_CITED_COURTS = tuple(COURT_WORDS.values())     # the courts whose rulings the citations table knows


@dataclass(frozen=True)
class CaseQuery:
    numbers: tuple[str, ...]        # "C-311/18", "527/2024": no leading zeros, capital letter
    court: str | None = None        # start of documents.court; "Hérd." means any district court
    day: date | None = None         # from a pasted citation
    rest: str = ""                  # the words left to search for; "" when only a case was named
    must_exist: bool = False        # a number without a slash is a case number only if some case has it

    @property
    def _any_number(self) -> str:
        one = []
        for number in self.numbers:
            if self.must_exist:
                one.append(re.escape(number))
                continue
            letter, _, rest = number.rpartition("-")
            n, y = rest.split("/")
            one.append((rf"{letter}[{_HYPHENS}]" if letter else "") + rf"0*{n} ?/ ?{y}")
        return "(" + "|".join(one) + ")"

    @property
    def text_pattern(self) -> str:
        """PostgreSQL regular expression for any of the numbers, whole, anywhere in a text."""
        return "(^|[^0-9[:alpha:]/-])" + self._any_number + "($|[^0-9])"

    @property
    def pattern(self) -> str:
        """The same for documents.case_number, which may hold several numbers („C-1/90 og C-176/90“)."""
        return f"^{self._any_number}$" if self.must_exist else self.text_pattern

    @property
    def snippet_pattern(self) -> str:
        """For Python, and matching the number alone, so that a snippet marks nothing else."""
        return rf"(?<![\w/-]){self._any_number}(?!\d)"


def _court_in(text: str) -> tuple[str | None, str]:
    for rx, court in _COURTS:
        if m := rx.search(text):
            return court, text[:m.start()] + " " + text[m.end():]
    return None, text


def _day_in(text: str) -> tuple[date | None, str]:
    m = _DATE.search(text)
    if not m:
        return None, text
    try:
        day = date(int(m[3]), MONTHS[m[2].lower()], int(m[1]))
    except ValueError:
        return None, text
    return day, text[:m.start()] + " " + text[m.end():]


def parse_case_query(q: str) -> CaseQuery | None:
    """The case a search string names, or None when it is an ordinary search.

    A bare number („50/1993“) counts only when nothing else is searched for: among
    other words it is as likely to be a statute. A number with a letter („C-311/18“)
    or a named court („Hrd. 50/1993“) counts among other words too; they come back in
    ``rest``.
    """
    text = _PLACE.sub(" ", " ".join((q or "").split()))
    day, text = _day_in(text)
    if day:
        text = _KIND.sub(" ", text)
    text = _AFTER_NUMBER.sub(" ", text)
    found = list(_NUMBER.finditer(text))
    text = _NUMBER.sub(" ", text)
    court, text = _court_in(text)
    words = [w for w in (w.strip(".-/") for w in _WORD.findall(text)) if w and w.lower() not in _FILLER]

    if not found:
        if len(words) == 1 and _LOOSE_NUMBER.fullmatch(words[0]):
            return CaseQuery(numbers=(words[0],), court=court, day=day, must_exist=True)
        return None
    if words and not (any(m["letter"] for m in found) or (court and court not in (STATUTES, REGULATIONS))):
        return None
    numbers = [norm_case_number((f"{m['letter']}-" if m["letter"] else "") + f"{m['n']}/{m['y']}") for m in found]
    return CaseQuery(numbers=tuple(dict.fromkeys(numbers))[:MAX_NUMBERS], court=court, day=day, rest=" ".join(words))


def case_sql(case: CaseQuery, params: dict[str, Any]) -> str:
    """WHERE fragment over alias ``d``: this document *is* the case. Adds its bind values to ``params``.

    Theses, books and journal articles keep a title in case_number, which may name a
    statute; they have no instance_tier, and neither do the statutes themselves.
    Joined cases with a shortened number („C-10/97 o.fl.“) keep all of them in raw_api_data.
    """
    params["case_pat"], params["case_numbers"] = case.pattern, list(case.numbers)
    sql = ("(d.case_number ~* :case_pat OR (d.case_number LIKE '%o.fl.%' AND "
           "jsonb_exists_any(d.raw_api_data->'case_numbers', CAST(:case_numbers AS text[])))) "
           f"AND (d.instance_tier IS NOT NULL OR d.court = '{STATUTES}')")
    if case.court:
        # The source too: Fjarskiptastofa („FST.“) has older rulings filed under „PFS.“.
        params["case_court"] = case.court + "%"
        # „lög nr. 50/1987“ is an act, whether it is still in force or only in the printed gazette.
        params["case_sources"] = [n for n, c in SOURCE_REGISTRY.items()
                                  if c.abbreviation == case.court or (case.court == STATUTES and c.abbreviation == ORIGINALS)]
        sql += (" AND (d.court LIKE :case_court OR d.source_id IN "
                "(SELECT id FROM sources WHERE short_name = ANY(CAST(:case_sources AS text[]))))")
    return sql


def _mention_sql(case: CaseQuery, params: dict[str, Any]) -> str:
    """A SELECT of the ids of documents that mention the case.

    With a court the citations table knows, it is asked: „Hrd. 37/1993“ is not the
    statute 37/1993, which 18,651 documents mention.

    Otherwise ``documents.fts`` is asked; it keeps digits, unlike ``fts_is``. The parser
    splits "C-311/18" into 'c' '-311' '/18', so the parts must also stand together. But
    a tsvector stops counting positions after 16,383 words, so in a long document the
    phrase can be missed (90 of 360 for C-189/02); there the text itself is read. The
    ``|| ''`` keeps the planner from choosing ix_doc_body_trgm for that, which is 50
    times slower. lower_body_text is not in ``fts``.
    """
    params["case_numbers"] = list(case.numbers)
    if case.court and any(court.startswith(case.court) for court in _CITED_COURTS):
        params["case_court"] = case.court + "%"
        return ("SELECT c.from_doc_id FROM citations c "
                "WHERE c.target_case_number = ANY(:case_numbers) AND c.target_court LIKE :case_court")
    written = []
    for number in case.numbers:
        written.append(number)
        if "/" in number and "-" in number:
            written.append(number.replace("-", "\u2011"))       # EUR-Lex writes a non-breaking hyphen
    for i, number in enumerate(written):
        params[f"case_n{i}"] = number
    parts = " || ".join(f"plainto_tsquery('simple', :case_n{i})" for i in range(len(written)))
    phrase = " || ".join(f"phraseto_tsquery('simple', :case_n{i})" for i in range(len(written)))
    if len(written) == len(case.numbers) and not case.must_exist:       # "527/2024" is one word to the parser
        return f"SELECT d.id FROM documents d WHERE d.fts @@ ({parts})"
    params["case_in_text"] = case.text_pattern
    return (f"SELECT d.id FROM documents d WHERE d.fts @@ ({parts}) AND (d.fts @@ ({phrase}) "
            f"OR (pg_column_size(d.body_text) > {LONG_TEXT_BYTES} AND (d.body_text || '') ~* :case_in_text))")


def found_sql(case: CaseQuery, params: dict[str, Any]) -> str:
    """WHERE fragment over alias ``d``: the case itself, or a document that mentions it.

    A UNION, not an OR: each half then uses its own index.
    """
    return f"d.id IN (SELECT d.id FROM documents d WHERE {case_sql(case, params)} UNION {_mention_sql(case, params)})"


def order_sql(case: CaseQuery, sort: str, params: dict[str, Any]) -> str:
    """ORDER BY over the columns ``matched_ids`` in queries.py selects.

    By relevance the case comes first, then those that mention it, newest first. When
    several have the number: the ruling of the day given; a statute; the highest court;
    the act as first printed; then the source that has given the number to the fewest documents, because some
    committees' numbers were misread from the statute they apply (95/2000 is on 413
    parental-leave rulings).
    """
    if sort == "newest":
        return "document_date DESC NULLS LAST, id"
    if sort == "oldest":
        return "document_date ASC NULLS LAST, id"
    keys = ["is_case DESC"]
    if case.day:
        params["case_day"] = case.day
        keys.append("(is_case AND document_date = :case_day) DESC NULLS LAST")
    keys += [f"(is_case AND court = '{STATUTES}') DESC NULLS LAST",
             "CASE WHEN is_case AND instance_tier >= 2 THEN instance_tier ELSE 0 END DESC",
             f"(is_case AND court = '{ORIGINALS}') DESC NULLS LAST",
             "same_number ASC NULLS LAST", "CASE WHEN is_case THEN instance_tier END DESC NULLS LAST",
             "CASE WHEN is_case THEN length(case_number) END", "document_date DESC NULLS LAST", "id"]
    return ", ".join(keys)
