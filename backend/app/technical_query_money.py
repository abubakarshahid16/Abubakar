"""WHERE A CONTRACTOR'S FORM SPEAKS OF MONEY, TIME OR SCOPE (owner, 25 Dec 2026: cost control in COMPANY's interest).

The stored question is short, and a claim often stands elsewhere on the form ("with cost impact", "to be agreed", "outside the scope"). Code
finds those words in the contractor's own part of each form and hands them over as they stand; whether they are a claim is for the reader to
judge. Only the question's OWN form is read: an earlier question's form, a letter of COMPANY's or a piece of the contract sent along is not the
contractor speaking here, and COMPANY's words on the form are taken out first (`technical_query_company_words`). A line printed on the forms
themselves is no contractor's word either: one that stands on many of them (`_many`) is left out."""

from __future__ import annotations

import re
from collections import Counter

from . import correspondence, technical_query_bundle, technical_query_files
from . import technical_query_company_words as W

MOST = 3
_SPEAKS = re.compile(
    r"(?i)\b(?:"
    r"(?:cost|price|schedule|time) impacts?|impact(?:s|ing|ed)?\b[^.]{0,40}\b(?:costs?|price|schedule|project|execution|completion)|impacts?\b[^.]{0,120}\b(?:to be|be) agreed"
    r"|(?:additional|extra|increased?) (?:costs?|time|works?)|cost[- ]savings?|savings? (?:in|of) (?:costs?|capex|time)"
    r"|(?:change|variation) (?:orders?|requests?)|(?:changes? (?:in|of|to) (?:the )?|out(?:side)?(?: of)? (?:the )?|beyond (?:the )?|not (?:in|part of|included in) (?:the )?|remov\w+ from (?:the )?)scope|scope change"
    r"|extension of time|(?:potential|possible|further|any|cause|avoid) delays?|delays? (?:to|in|of) (?:the )?(?:project|works?|schedule|completion)|reimburs\w+|compensation (?:for|of)"
    r")\b"
)  # fmt: skip


#: The form's own print, wherever a line breaks: its boxes "COST IMPACT Yes No N/A" (the tick is a mark the text does not hold) and its note on
#: what a query with an impact leads to.
_PRINT = re.compile(
    r"(?i)(?<!with )\b(?:schedule|cost|time)(?:\s*(?:/|and|&)\s*(?:schedule|cost|time))?\s+impact\s*[:?]?(?:[\s/|\u2610-\u2612\[\]()xX]*\b(?:yes|no|n/?a)\b)+(?!\W*(?:usd|us\s?\$|\$|\d+ (?:days?|weeks?|months?)|due|because|for\b))"
    r"|\b(?:note\s*\d*\s*:?\s*)?if this (?:tq|cfc|technical query|query|clarification)\s+results?\s+in\b[^.]{0,40}\bimpact\b(?:[^.]{0,400}?\bparties to the contract\b)?"
)


def _line(text: str) -> str:
    return " ".join(re.sub(r"\d+", "", text).lower().split())


def _many(forms: int) -> int:
    return max(4, forms // 10)


def _form(row: dict) -> list[str]:
    """The lines of the question's own form in the contractor's words: the pages that print its number, and those with a box for COMPANY's answer. Any
    other page was sent along with it. A file that only its name ties to the question can be an enclosure: nothing is read from it."""
    pages, own = W.contractors(row), row["ref_key"]
    files = [(name, at, [str(pages[n].get("text") or "") for n in at]) for name, at in W._files(pages)]
    out: list[str] = []
    for f in technical_query_files.own_forms(own, [(name, texts) for name, _at, texts in files]):
        texts = files[f][2]
        keys = [[key for key, _said in technical_query_bundle.own_numbers(t)] for t in texts]
        mine = [any(technical_query_files.same_number(k, own) for k in of) for of in keys]
        boxes = [not keys[n] and any(W.names_box(line) for line in t.splitlines()) for n, t in enumerate(texts)]
        out += [line for n, t in enumerate(texts if any(mine) else []) if mine[n] or boxes[n] for line in t.splitlines()]
    return out


def spoken(rows: list[dict]) -> tuple[dict[str, str], set[str]]:
    """({question id: the places on its form, in the contractor's words, parted by " ... "}; a question without such words is not in it,
    the questions on whose form COMPANY has written). `rows`: id, ref_key and attachment_context of every question the asking person may read."""
    forms = {r["id"]: _form(r) for r in rows}
    begun = {q for q, lines in forms.items() if any(said in n for n in lines for said in (W.LEFT_OUT, correspondence.REPLY_HIDDEN))}
    stands_on = Counter(k for lines in forms.values() for k in {_line(n) for n in lines} if k)
    many, out = _many(len(forms)), {}
    for q, lines in forms.items():
        text = " ".join(" ".join(n for n in lines if stands_on[_line(n)] < many).split())
        text = " ".join(_PRINT.sub(" ", text).split())
        places: list[str] = []
        end = 0
        for m in _SPEAKS.finditer(text):
            if m.start() < end:
                continue
            start = min(text.find(" ", m.start() - 90) + 1 or m.start(), m.start()) if m.start() - 90 > end else end
            end = len(text) if m.end() + 140 >= len(text) else text.rfind(" ", m.end(), m.end() + 140) if " " in text[m.end() : m.end() + 140] else m.end()
            places.append(text[start:end].strip())
        if places := list(dict.fromkeys(places))[:MOST]:
            out[q] = " ... ".join(places)
    return out, begun
