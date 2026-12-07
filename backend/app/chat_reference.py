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
_ORDW = r"(?:first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th|last|former|latter)"
_ORD = re.compile(rf"\b(?:the\s+)?({_ORDW})\s+{_THING}\b", re.IGNORECASE)
_DEMO = re.compile(rf"\b(?:that|this|the\s+same)\s+({_THING})\b", re.IGNORECASE)
_VERBS = r"(?:show|open|see|view|display|bring\s+up|go\s+to|look\s+at)"
#: A BARE pointer: the whole message is the pointer (with a verb of showing, "again", "please"): "show me the second one", "that drawing",
#: "the last one", "open the first source". Only a bare pointer with nothing earlier to point at is ever answered with a question.
_BARE = re.compile(rf"^\s*(?:(?:and|now|ok|okay|please)\s+)*(?:{_VERBS}\s+(?:me\s+)?)?"
                   rf"(?:(?:the\s+)?{_ORDW}\s+{_THING}|(?:that|this|the\s+same)\s+{_THING})(?:\s*,?\s+(?:again|please))*\s*[?.!]*\s*$", re.IGNORECASE)
#: What makes a message NOT a reference back: the pointer is followed by "of/in/from ..." (it names the thing it is about), or the question
#: names a document, tag, number or clause itself, or compares, or holds more than one ordinal, or is long.
_OF_AFTER = re.compile(rf"\b(?:(?:the\s+)?{_ORDW}|that|this|the\s+same)\s+{_THING}\s+(?:of|in|from)\b", re.IGNORECASE)
_NAMES_SOMETHING = re.compile(r"\b[A-Z][A-Z0-9]*-[A-Z0-9-]*\d|\b(?:API|ASME|ISO|SAES|NACE|IEC|ANSI|ASTM)\b|\b(?:clauses?|sections?|pages?|sheets?|figures?|tables?)\s+\d"
                              r"|\b\d+\.\d+|\bP&IDs?\b")  # case-sensitive: tags and standards are written in capitals
_COMPARES = re.compile(r"\b(?:compare|versus|vs\.?|difference|differences|against|contrast)\b", re.IGNORECASE)
_ORDS = re.compile(rf"\b{_ORDW}\b", re.IGNORECASE)
MAX_WORDS = 14


#: "that/this <noun>" naming a whole paper: with no earlier list it is not clearly a reference, so it is never answered with a question.
GENERIC_NOUNS = frozenset({"document", "standard", "contract", "specification", "spec", "datasheet", "source", "result", "item"})
#: The nouns of a bare "that X" that mean something SHOWN (a picture): with nothing earlier, asked about once.
_SHOWN = frozenset({"drawing", "page", "figure", "sketch", "diagram", "sheet", "one"})


def mentions(question: str) -> tuple[int | None, str | None, str | None] | None:
    """(ordinal, thing, the words) when the question points back at an earlier item, else None. The ordinal is 1-based, -1 for the
    last, None for "that/this X". NOT a reference: a pointer followed by "of/in/from ...", a question naming a document, tag, number
    or clause, a comparison, two ordinals, or a long message (those go through the normal flow)."""
    q = question or ""
    if (len(q.split()) > MAX_WORDS or _OF_AFTER.search(q) or _NAMES_SOMETHING.search(q) or _COMPARES.search(q)
            or len(_ORDS.findall(q)) > 1):
        return None
    if _BARE.match(q) is None:
        return None  # only a message that is nothing but the pointer is a reference back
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


def cited_items(previous: dict | None) -> list[dict]:
    """The pages the earlier answer's TEXT cited (its source chips), in the order it cited them. Each {document_id, page, name}."""
    if not previous:
        return []
    chips = previous.get("sources") or (previous.get("payload") or {}).get("sources") or []
    out, seen = [], set()
    for s in chips:
        if isinstance(s, dict) and s.get("cited") and s.get("document_id") and s.get("page") and (str(s["document_id"]), s["page"]) not in seen:
            seen.add((str(s["document_id"]), s["page"]))
            out.append({"document_id": str(s["document_id"]), "page": s["page"], "name": str(s.get("display_name") or s["document_id"])})
    return out


def resolve(question: str, previous: dict | None, *, allowed: frozenset[str]) -> dict | None:
    """None when the question points back at nothing. Else {"words", "clarify": line} or {"words", "item", "assumption": line}."""
    got = mentions(question)
    if got is None:
        return None
    ordinal, thing, words = got
    listed = items(previous)
    if not listed:
        # nothing earlier to point at: a BARE pointer to something shown ("show me the second one", "that drawing") is asked about once;
        # anything else ("explain that drawing", "this page is blank", "the second figure") goes through the normal flow
        bare = _BARE.match(question or "") is not None
        shown = (ordinal is not None and (words or "").lower().endswith("one")) or thing in _SHOWN or (
            ordinal is not None and re.match(rf"^\s*{_VERBS}\b", question or "", re.IGNORECASE) is not None)
        if not (bare and shown) or thing in GENERIC_NOUNS:
            return None
        return {"words": words, "clarify": f"I am not sure what \"{words}\" points at, because there is no earlier list of documents or pages "
                                           "in this chat to point back to. Which document do you mean? Please name it or the drawing."}
    readable = [i for i in listed if i["document_id"] in allowed]
    if not readable:
        return {"words": words, "clarify": "What you are pointing back at is not open to you any more. Please name the document or drawing."}
    if ordinal is not None:
        index = len(readable) - 1 if ordinal == -1 else ordinal - 1
        if not 0 <= index < len(readable):
            return {"words": words, "clarify": f"The earlier answer showed {len(readable)} item{'s' if len(readable) != 1 else ''}, "
                                               f"so there is no \"{words}\". Which one do you mean?"}
        return {"words": words, "item": readable[index], "assumption": f"Taking \"{words}\" as {_where(readable[index])} (item {index + 1} of the earlier answer)."}
    if thing in _SHOWN:  # "that drawing", "that page": the first page the earlier answer's TEXT cited, never the order the pictures were shown
        for c in cited_items(previous):
            if c["document_id"] in allowed:
                return {"words": words, "item": {**c, "picture": True},
                        "assumption": f"Taking \"{words}\" as {_where(c)}, the first page the earlier answer cited."}
        return {"words": words, "clarify": "The earlier answer did not cite a page, so I do not know which one you mean. Which page do you mean?"}
    if len(readable) == 1:
        return {"words": words, "item": readable[0], "assumption": f"Taking \"{words}\" as {_where(readable[0])}."}
    first = readable[0]
    return {"words": words, "item": first,
            "assumption": f"Taking \"{words}\" as the first of {len(readable)} items shown earlier: {_where(first)}. "
                          "Say \"the second one\" (or name it) if you meant another."}
