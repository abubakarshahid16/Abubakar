"""THE PLANS, PROCEDURES AND REGISTERS THE CONTRACT ITSELF NAMES, for the look-through of a query (scores of 22 Dec 2026: told to find "the
route" for a kind of request, the Claude app chose a believable one it knew the words for, and never searched the plan the contract
names, because the query does not use its name).

Read by code from the held contract documents the person may read: every name ending in a word of `_KINDS` ("... Plan", "... Procedure"),
with how often it stands there and the sentence that says most about using it (a duty word, the contractor). No name, clause or
contract wording is written in this file: whatever the held contract names is listed, or nothing is. The list is context for the app
(never a source: it reads the clause before it names it); its documents are declared with the request. Local reading only; nothing is
stored or logged.
"""

from __future__ import annotations

import re

_KINDS = "Plan|Procedure|Register|Programme|Program|List|Manual|Matrix|Protocol"
#: "Quality Management Plan", "Register of Deviations": one to six capitalised words, joined by small words. Bounded.
_NAME = re.compile(
    r"\b(?P<name>(?:[A-Z][A-Za-z/&-]{1,24}[ ](?:(?:and|of|for|the|&)[ ]){0,2}){1,6}(?:"
    + _KINDS
    + r"|"
    + _KINDS.upper()
    + r"))(?:s|S)?\b"
)
_LEAD = re.compile(
    r"^(?:(?:the|this|that|each|any|all|a|an|its|such|company|contractor|see|refer|to|per|and|of|for|in|section|clause)[ ])+",
    re.IGNORECASE,
)
_DUTY = re.compile(
    r"\b(?:shall|must|in accordance with|as per|through|submit|request|responsible)\b",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<=[.;:])\s+(?=[A-Z(\d])")
#: A drawing, never a way of working.
_DRAWINGS = re.compile(
    r"\b(?:plot|floor|key|site|roof|layout|ground)[ ]plans?$", re.IGNORECASE
)
MAX_NAMES, WORDS_CHARS = 60, 220

HEAD = (
    "PLANS, PROCEDURES AND REGISTERS THE CONTRACT ITSELF NAMES (listed by code from the contract, in the most documents first; context, never a "
    "source). The ROUTE for this kind of request is often one of them, under a name the query does not use. Go through the whole list, "
    "decide which ones could govern a request of this kind, and read their clause (search the name) before you name the route:"
)


def _clean(name: str) -> str:
    return _LEAD.sub("", " ".join(name.split()))


def key(words: str) -> str:
    """One spelling for comparing: "Inspection & Test Plan" is "Inspection and Test Plan"."""
    return " ".join(words.casefold().replace("&", " and ").split())


def governs(name: str) -> bool:
    """A listed name that can be a way of handling a request; a list, a manual or a programme (often a project's own title) is none."""
    return name.casefold().endswith(("plan", "procedure", "register", "matrix", "protocol"))


def named(contracts: list[str]) -> list[dict]:
    """[{"name", "count", "document_id", "document", "page", "words"}], at most `MAX_NAMES`: those named in the
    most documents first (one long document alone can name a paper many times)."""
    from .db import connect

    if not contracts:
        return []
    marks = ",".join("?" for _ in contracts)
    with connect() as conn:
        rows = conn.execute(
            f"SELECT document_id, filename, page_start, text FROM chunks WHERE retrievable=1 AND document_id IN ({marks}) ORDER BY document_id, ordinal",
            contracts,
        ).fetchall()
    found: dict[str, dict] = {}
    for row in rows:
        for sentence in _SENTENCE.split(" ".join(str(row["text"]).split())):
            for match in _NAME.finditer(sentence):
                name = _clean(match.group("name"))
                if " " not in name or _DRAWINGS.search(name):
                    continue
                entry = found.setdefault(
                    key(name),
                    {"name": name, "count": 0, "files": set(), "says": -1},
                )
                entry["count"] += 1
                entry["files"].add(row["document_id"])
                at = match.start()
                near = sentence[
                    max(0, at - WORDS_CHARS // 2) : at + len(name) + WORDS_CHARS // 2
                ]
                says = len({w.casefold() for w in _DUTY.findall(near)}) + (
                    "contractor" in near.casefold()
                )
                if says > entry["says"]:
                    entry.update(
                        says=says,
                        document_id=row["document_id"],
                        document=row["filename"],
                        page=row["page_start"],
                        words=near.strip(),
                    )
                    entry["name"] = name if not name.isupper() else entry["name"]
    return sorted(
        found.values(), key=lambda e: (-len(e["files"]), -e["count"], e["name"])
    )[:MAX_NAMES]


def text(entries: list[dict]) -> str:
    """Told to the app; "" when the contract names none."""
    if not entries:
        return ""
    lines = [
        f"- {e['name']} (named {e['count']} time{'s' if e['count'] != 1 else ''}; {e['document']}, page {e['page']}): ... {e['words']} ..."
        for e in entries
    ]
    return "\n".join([HEAD, *lines])
