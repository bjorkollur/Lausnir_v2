"""Links between regulations, and from a regulation to the acts it is made under.

Edges are oriented the way the text reads, and stored in `document_links` in both
directions (as the appeal links are), so a document's own links are always the rows
where it is `from_doc_id`:

    amends       / amended_by    amending regulation -> the regulation it amends
    repeals      / repealed_by   repealing regulation -> the one it repealed
    authorized_by / authorizes   regulation -> the act it is made under

Amendments and repeals come from what the sources state (api.reglugerd.is `history`
and `effects`, the old site's rinfo box); the act a regulation is made under comes
from its own text ("Reglugerð þessi er sett með stoð í 6. gr. laga nr. 71/2008").
"""
from __future__ import annotations

import re
from typing import Iterable

from engine.processors.provision_extractor import _kind_at
from engine.processors.reglugerd_parser import case_number

REGULATION_RELATIONS = ("amends", "amended_by", "repeals", "repealed_by", "authorized_by", "authorizes")
INVERSE = {
    "amends": "amended_by", "amended_by": "amends",
    "repeals": "repealed_by", "repealed_by": "repeals",
    "authorized_by": "authorizes", "authorizes": "authorized_by",
}


def _name(value: str | None) -> str | None:
    try:
        return case_number(value) if value else None
    except ValueError:      # old-site appendix parts such as "365/1998V2"
        return None


def regulation_edges(name: str, raw: dict) -> set[tuple[str, str, str]]:
    """(from, to, relation) with relation 'amends' or 'repeals', from one regulation's
    raw_api_data. `name` is its case number ('540/2020')."""
    edges: set[tuple[str, str, str]] = set()

    def add(src: str | None, dst: str | None, rel: str) -> None:
        if src and dst and src != dst:
            edges.add((src, dst, rel))

    api = raw.get("api") if isinstance(raw.get("api"), dict) else {}
    for h in api.get("history") or []:          # what was done to this one
        if h.get("effect") in ("amend", "repeal"):
            add(_name(h.get("name")), name, h["effect"] + "s")
    for e in api.get("effects") or []:          # what this one did to others
        if e.get("effect") in ("amend", "repeal"):
            add(name, _name(e.get("name")), e["effect"] + "s")
    rinfo = (raw.get("eplica") or {}).get("rinfo") or {}
    for other in rinfo.get("amended_by") or []:
        add(_name(other), name, "amends")
    for other in rinfo.get("base") or []:
        add(name, _name(other), "amends")
    for other in rinfo.get("repealed_by") or []:
        add(_name(other), name, "repeals")
    for other in raw.get("amended_by") or []:
        add(_name(other), name, "amends")
    return edges


# "Reglugerð þessi er sett með stoð í 6. gr. laga nr. 71/2008, ..."
_AUTHORITY_RE = re.compile(
    r"\b(?:Reglugerð\w*|Reglur|Gjaldskrá\w*|Samþykkt\w*)\s+(?:þessi|þessar)\b[^\n]{0,160}?"
    r"\b(?:með\s+stoð\s+í|samkvæmt\s+heimild\s+í|með\s+heimild(?:\s+í)?|á\s+grundvelli|"
    r"samkvæmt|skv\.|með\s+vísan\s+til|í\s+samræmi\s+við)",
    re.IGNORECASE | re.UNICODE,
)
_AUTHORITY_END_RE = re.compile(r"\böðlast\b|\btekur\s+(?:þegar\s+)?gildi|\bJafnframt\b|\bFrá\s+sama\s+tíma|\n",
                               re.IGNORECASE)
_MONTHS = r"(?:janúar|febrúar|mars|apríl|maí|júní|júlí|ágúst|september|október|nóvember|desember)"
# "nr. 71/2008", or the older "nr. 18 22. apríl 1959" / "nr. 58 frá 29. apríl 1967"
_ACT_NUMBER_RE = re.compile(
    rf"(?P<nr>\d+)/(?P<year>\d{{4}})\b|nr\.\s*(?P<nr2>\d+),?\s+(?:frá\s+)?\d{{1,2}}\.\s+{_MONTHS}\s+(?P<year2>\d{{4}})",
    re.IGNORECASE,
)
_ACT_WORD_RE = re.compile(r"l[öa]g", re.IGNORECASE)


def authority_acts(body_text: str | None) -> list[str]:
    """Act numbers ('71/2008') named in a regulation's statement of its legal basis."""
    acts: list[str] = []
    text = body_text or ""
    for m in _AUTHORITY_RE.finditer(text):
        stop = _AUTHORITY_END_RE.search(text, m.end())
        end = min(stop.start() if stop else len(text), m.end() + 400)
        prev = m.start()
        for n in _ACT_NUMBER_RE.finditer(text, m.end(), end):
            number = f"{n['nr']}/{n['year']}" if n["nr"] else f"{n['nr2']}/{n['year2']}"
            if _kind_at(text, n.start(), prev) == "law" and _ACT_WORD_RE.search(text, max(prev, n.start() - 150), n.start()):
                if number not in acts:
                    acts.append(number)
            prev = n.end()
    return acts


def both_ways(edges: Iterable[tuple[str, str, str]]) -> set[tuple[str, str, str]]:
    """Each edge plus its inverse."""
    out = set()
    for a, b, rel in edges:
        out.add((a, b, rel))
        out.add((b, a, INVERSE[rel]))
    return out
