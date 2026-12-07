"""FOLLOW-UPS THAT POINT BACK ("that drawing", "the second one", W18 f).

`chat.resolve_followup` carries the person's earlier QUESTIONS into a new one. It cannot say what "the second one" is: that is an item
of the earlier ANSWER (a page picture shown, a numbered source). This module reads only the STRUCTURED items of the previous answer
(`page_pictures`, `sources`: document id, page, shown name - never answer text, and nothing is sent anywhere) and resolves a reference
to one of them:

  * "the second one", "the 2nd drawing", "the last one": that item of the previous answer's list;
  * "that drawing", "this page", "that standard": the previous answer's only item, or its first when there are several, and the
    assumption is STATED ("Taking 'that drawing' as <name>, page 4 (the first one shown)");
  * a reference with nothing to point at, or an item that does not exist: ONE short clarifying line, no search.

The previous answer is read only when the caller may still read every document it cites (`chat.last_answer` withholds it otherwise,
and then the line says there is no earlier item). The resolved document narrows this turn's search, never widens it
(`understood["document_id"]`, an intersection with the caller's grants in `chat._document_answer`). It is NEVER an explicit selection
for Claude: nothing extra goes to the Claude lane because of a reference.
"""

from __future__ import annotations

import re

ORDINALS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5, "5th": 5,
            "former": 1, "last": -1, "latter": -1}
_THING = r"(?:one|drawing|page|sheet|figure|sketch|diagram|document|standard|contract|specification|spec|datasheet|source|result|item)"
_ORD = re.compile(rf"\b(?:the\s+)?(first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th|last|former|latter)\s+{_THING}\b", re.IGNORECASE)
_DEMO = re.compile(rf"\b(?:that|this|the\s+same)\s+({_THING})\b", re.IGNORECASE)


#: "that/this <noun>" naming a whole paper: with no earlier list it is not clearly a reference, so it is never answered with a question.
GENERIC_NOUNS = frozenset({"document", "standard", "contract", "specification", "spec", "datasheet", "source", "result", "item"})


def mentions(question: str) -> tuple[int | None, str | None, str | None] | None:
    """(ordinal, thing, the words) when the question points back at an earlier item, else None. The ordinal is 1-based, -1 for the
    last, None for "that/this X"."""
    q = question or ""
    m = _ORD.search(q)
    if m:
        return ORDINALS[m.group(1).lower()], None, re.sub(r"^the\s+", "", m.group(0).strip(), flags=re.IGNORECASE)
    m = _DEMO.search(q)
    if m:
        return None, m.group(1).lower(), m.group(0).strip()
    return None


def items(previous: dict | None) -> list[dict]:
    """The earlier answer's items, in the order it showed them: the page pictures when it showed any, else its source chips (one per
    document and page). Each {document_id, page, name}. Only structured fields; never text."""
    if not previous:
        return []
    payload = previous.get("payload") or {}
    shown = previous.get("page_pictures") or payload.get("page_pictures") or []
    chips = previous.get("sources") or payload.get("sources") or []
    out: list[dict] = []
    seen: set[tuple[str, int | None]] = set()
    for src, name_key, page_key in ((shown, "name", "page"), (chips, "display_name", "page")):
        for s in src:
            if not isinstance(s, dict) or not s.get("document_id"):
                continue
            key = (str(s["document_id"]), s.get(page_key))
            if key in seen:
                continue
            seen.add(key)
            out.append({"document_id": str(s["document_id"]), "page": s.get(page_key), "name": str(s.get(name_key) or s["document_id"]),
                        **({"picture": True} if src is shown else {})})
        if out:
            break
    return out


def _where(item: dict) -> str:
    return f"{item['name']}, page {item['page']}" if item.get("page") else str(item["name"])


def resolve(question: str, previous: dict | None, *, allowed: frozenset[str]) -> dict | None:
    """None when the question points back at nothing. Else {"words", "clarify": line} or {"words", "item", "assumption": line}."""
    got = mentions(question)
    if got is None:
        return None
    ordinal, thing, words = got
    listed = items(previous)
    if not listed and ordinal is None and thing in GENERIC_NOUNS:
        return None  # "this document" with nothing earlier to point at is the open document's, or a plain question: left to the usual flow
    if not listed:
        return {"words": words, "clarify": f"I am not sure what \"{words}\" points at, because there is no earlier list of documents or pages "
                                           "in this chat to point back to. Please name the document or drawing."}
    readable = [i for i in listed if i["document_id"] in allowed]
    if not readable:
        return {"words": words, "clarify": "What you are pointing back at is not open to you any more. Please name the document or drawing."}
    if ordinal is not None:
        index = len(readable) - 1 if ordinal == -1 else ordinal - 1
        if not 0 <= index < len(readable):
            return {"words": words, "clarify": f"The earlier answer showed {len(readable)} item{'s' if len(readable) != 1 else ''}, "
                                               f"so there is no \"{words}\". Which one do you mean?"}
        return {"words": words, "item": readable[index], "assumption": f"Taking \"{words}\" as {_where(readable[index])} (item {index + 1} of the earlier answer)."}
    if len(readable) == 1:
        return {"words": words, "item": readable[0], "assumption": f"Taking \"{words}\" as {_where(readable[0])}."}
    first = readable[0]
    return {"words": words, "item": first,
            "assumption": f"Taking \"{words}\" as the first of {len(readable)} items shown earlier: {_where(first)}. "
                          "Say \"the second one\" (or name it) if you meant another."}
