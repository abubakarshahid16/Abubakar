"""THE CLAUSES A REPLY DECIDES BY, EACH WHOLE, FOR THE ENGINEER WHO APPROVES IT (28 Dec 2026).

Of 37 points a blind marking missed, 20 stood on a page that the AI had open and did not use, 11 of them in the very clause the letter names. More
text, more checkers and more thinking time did not bring them into the letter. A person who reads that clause to its end sees them. So the page shows
the clause around each source of the letter as it is printed, with the words the letter quotes marked.

The order: a clause comes first when the sentences that rest on it order, accept or refuse something, those of the instruction to the contractor
before the reasons. Code never says that a clause is followed, or that nothing else decides: it lays out, the person reads.

Reading only, on this computer; no AI, nothing is stored or logged. A paper that the person may not open is counted, never named."""

from __future__ import annotations

import re
from typing import Any

from . import technical_query_whole_clause as W

#: How many are shown at once; the others are one press away.
FIRST = 3
#: A sentence that orders, accepts, refuses or settles cost or time.
_DECIDES = re.compile(r"\b(?:shall|must|not|accept\w*|agree\w*|reject\w*|approv\w*|required|governs?|applies|cost|time|stays?|remains?)\b", re.IGNORECASE)
#: The most sentences named beside one clause, and characters of one.
_SENTENCES, _LONGEST = 4, 400


def _sections(letter: dict[str, Any]) -> dict[int, str]:
    """{number of a sentence: the heading it stands under, in small letters}."""
    out, now = {}, ""
    for pieces in letter.get("lines") or []:
        words = "".join(p["t"] for p in pieces).strip()
        if m := re.fullmatch(r"\*\*([^*\n]{1,80})\*\*:?", words):
            now = m.group(1).lower()
        out |= {p["n"]: now for p in pieces if p.get("n") is not None}
    return out


def marked(text: str, quotes: list[str]) -> list[dict[str, Any]]:
    """The text in pieces, those that the letter quotes with `used`; put together again they are the text. Spacing, signs and capitals aside, as `cut` finds a quote."""
    at, letters = [], []
    for n, c in enumerate(text):
        for x in W._squash(c):
            at.append(n)
            letters.append(x)
    plain, on = "".join(letters), [False] * len(text)
    for quote in quotes:
        wanted = W._squash(quote)
        found = plain.find(wanted) if len(wanted) >= 8 else -1
        while found >= 0:
            on[at[found] : at[found + len(wanted) - 1] + 1] = [True] * (at[found + len(wanted) - 1] + 1 - at[found])
            found = plain.find(wanted, found + len(wanted))
    out: list[dict[str, Any]] = []
    for n, c in enumerate(text):
        if out and out[-1]["used"] == on[n]:
            out[-1]["t"] += c
        else:
            out.append({"t": c, "used": on[n]})
    return out


def _page(value: Any) -> int | None:
    found = re.search(r"\d{1,5}", str(value or ""))
    return int(found.group(0)) if found and int(found.group(0)) > 0 else None


def clauses(conn, letter: dict[str, Any] | None, readable: frozenset[str]) -> dict[str, Any]:
    """{"clauses": the clauses the letter's sentences rest on, the deciding ones first, "first": how many to show at once, "closed": how many sources
    stand in papers that this person may not open}. A source whose words code does not find in the text (a drawing, a table) has no `pieces`: its page is opened instead."""
    sections = _sections(letter or {})
    found: dict[tuple, dict[str, Any]] = {}
    closed: set[tuple] = set()
    for entry in (letter or {}).get("evidence") or []:
        under = sections.get(entry.get("n"), "")
        for source in entry.get("sources") or [] if entry.get("in_letter") else []:
            doc, page, quote = source.get("document_id"), _page(source.get("page")), str(source.get("quote") or "").strip()
            if not doc or page is None:
                continue
            if doc not in readable:
                closed.add((doc, page, quote))
                continue
            whole = W.cut(W._pages(conn, doc, page), quote) if quote else None
            key = (doc, whole["page"], whole["clause"] or whole["text"][:80]) if whole else (doc, page, "", quote)
            if whole and key in found and W._squash(quote) not in W._squash(found[key]["text"]):  # another place of a clause too long to be shown whole
                key = (*key, page, quote)
            row = found.setdefault(key, {"document_id": doc, "document": source.get("document") or "", "page": page, "clause": whole["clause"] if whole else "", "text": whole["text"] if whole else "", "quotes": [], "sentences": [], "weight": 0})
            if quote and quote not in row["quotes"]:
                row["quotes"].append(quote)
            if under == "basis":  # the list of sources decides nothing by itself
                continue
            said = " ".join(str(entry.get("sentence") or "").replace("*", "").split())
            if said and said not in row["sentences"]:
                row["sentences"].append(said)
                row["weight"] += (3 if under.startswith("resolution") else 1) + (2 if _DECIDES.search(said) else 0)
    rows = sorted(found.values(), key=lambda r: -r["weight"])  # as in the letter where they weigh the same
    out = [{**{k: r[k] for k in ("document_id", "document", "page", "clause", "quotes")}, "sentences": [s if len(s) <= _LONGEST else s[:_LONGEST].rsplit(" ", 1)[0] + " \u2026" for s in r["sentences"][:_SENTENCES]],
            "more_sentences": max(0, len(r["sentences"]) - _SENTENCES), "pieces": marked(r["text"], r["quotes"]) if r["text"] else []} for r in rows]  # fmt: skip
    return {"clauses": out, "first": FIRST, "closed": len(closed)}
