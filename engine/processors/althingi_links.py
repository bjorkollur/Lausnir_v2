"""Links between Alþingi's preparatory works and the acts they explain.

Stored in `document_links` in both directions, as the regulation links are, so that a
document's own links are the rows where it is `from_doc_id`:

    enacted_as    / enacted_from     bill -> the act it became
    proposes_change / change_proposed_by   bill -> an act in lagasafn it was to amend
    opinion_on    / has_opinion      committee opinion -> the bill it is about

Everything comes from Alþingi's own case files (raw_api_data.case, raw_api_data.act).
"""
from __future__ import annotations

from collections import defaultdict
from typing import Iterable

ALTHINGI_RELATIONS = ("enacted_as", "enacted_from", "proposes_change", "change_proposed_by",
                      "opinion_on", "has_opinion")
INVERSE = {
    "enacted_as": "enacted_from",
    "proposes_change": "change_proposed_by",
    "opinion_on": "has_opinion",
}


def althingi_edges(docs: Iterable[dict], acts: dict[str, str]) -> set[tuple[str, str, str]]:
    """(from id, to id, relation), one direction. `docs`: id, verdict_type, lthing, case_nr,
    act, amends. `acts`: act number -> id of the act in lagasafn. An act that is not in
    lagasafn (an amending act is not) gives no edge."""
    docs = list(docs)
    bills: dict[tuple[int, int], list[str]] = defaultdict(list)
    for d in docs:
        if d["verdict_type"] == "Frumvarp" and d["case_nr"] is not None:
            bills[(d["lthing"], d["case_nr"])].append(d["id"])
    edges: set[tuple[str, str, str]] = set()
    for d in docs:
        if d["verdict_type"] == "Frumvarp":
            if d["act"] in acts:
                edges.add((d["id"], acts[d["act"]], "enacted_as"))
            for nr in d["amends"] or []:
                if nr in acts and nr != d["act"]:
                    edges.add((d["id"], acts[nr], "proposes_change"))
        elif d["case_nr"] is not None:
            for bill in bills.get((d["lthing"], d["case_nr"]), []):
                edges.add((d["id"], bill, "opinion_on"))
    return edges


def both_ways(edges: set[tuple[str, str, str]]) -> set[tuple[str, str, str]]:
    return edges | {(b, a, INVERSE[r]) for a, b, r in edges}
