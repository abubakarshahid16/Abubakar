"""A QUERY REPLY IN TWO LAYERS: THE LETTER AND ITS EVIDENCE (owner, 16 Dec 2026: "TQ/CFC replies must read like a senior company
engineer's reply and be easy to read"; an independent score of the seven-query benchmark found 11 to 30 "to be checked" labels,
"AI recommendation" openings, evidence notes, code-comparison lines and source numbers in every reply, so none was sendable).

The stored draft (`query_drafts.answer`) is unchanged: it keeps every label the checks wrote, so approval holds, the Word file's
record and every existing check read exactly what they read before. This module READS it and returns two layers:

  * THE LETTER (`text`, `lines`): the AI's own words, sentence by sentence, with NO process words: no source numbers ([S1]), no
    check labels ("... - to be checked"), no "AI recommendation, to be checked:" opening, no "(Evidence for this part ...)" note and
    no "Numbers compared:" line. A quote that is part of a sentence keeps its words in quotation marks (a letter quotes a clause).
    Code never rewrites, adds or decides a word of it: it only takes process words out (REVIEW.md: code never asserts COMPANY's
    position; the AI writes it).
  * THE EVIDENCE (`evidence`), team only, one entry per sentence that states something, keyed by its number `n`: the sentence's
    class (rule 4: verified contract fact, verified standard requirement, earlier COMPANY reply, AI interpretation of a cited source,
    engineering knowledge, AI recommendation, calculated by code, unverified), its sources (number, document, page, exact quote) and
    every check label the stored reply carried for it, in full.

RULE 4 STILL HOLDS: a sentence whose claim failed a check (any label left on it: a quote not found, no source, not confirmed, a
difference code gets otherwise, a cost or schedule position with no source, an AI recommendation) is `flag`ged: the team view shows
it HIGHLIGHTED in the letter and marked in the evidence; it never disappears. A heading or a letter-head line carries an entry only
when the checks labelled it (a pure heading or address line is structure: `answer.structure_line`). A "Numbers compared:" line and a
part's evidence note are process lines: they leave the letter and are kept in full in the evidence, keyed to the sentence before them.
Text handling on this computer only; nothing is sent anywhere.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

#: The one line above every model-written letter (the model from the draft's own run record, `model_words`).
HEADER = "Draft by {who} — an engineer checks and signs before it is sent."

#: Rule 4's classes, as the evidence panel words them.
CLASS_WORDS = {
    "contract": "Verified contract fact",
    "standard": "Verified standard requirement",
    "earlier_reply": "Earlier COMPANY reply (to be confirmed as a ruling)",
    "interpretation": "AI interpretation of the cited source",
    "knowledge": "Engineering knowledge (no source)",
    "recommendation": "AI recommendation (engineer to confirm)",
    "code": "Difference worked out by code (its figures are as the AI wrote them)",
    "unverified": "Unverified, needs confirmation",
}

# A check label: a parenthesis holding one of the check phrases. Bounded runs and a single optional space before it: linear on any
# text (timed on 50,000 spaces, `tests/test_tq_clean_letter.py`).
_LABEL = re.compile(
    r"[ \t]?\((?=[^()\n]{0,300}\))[^()\n]{0,300}?(?:to be checked|needs confirmation|checked by code|worked out by code|"
    r"clause not checked|source not given to the AI)[^()\n]{0,300}?\)",
    re.IGNORECASE,
)
_RECOMMENDATION = re.compile(r"\bAI[ \t]++recommendation[ \t,]*+to[ \t]++be[ \t]++checked[ \t]*+:?[ \t]*+", re.IGNORECASE)
_NUMBERS_LINE = re.compile(r"^[ \t>*_\-•]{0,8}+Numbers compared:", re.IGNORECASE)
#: A marker TOKEN ("[[END PROPOSED POSITION]]"): only the token leaves the letter; any words beside it on its line stay and are classed
#: (#2301 review A: a sentence sharing a line with a marker was lost). A marker-ONLY line is `answer._MARKER_LINE`.
_MARKER_TOKEN = re.compile(r"[ \t]?\[\[[A-Z][A-Z ]{2,40}\]\][ \t]?")
_PART_COUNT = re.compile(r"(\d{1,3}) statements")
_LIST_PREFIX = re.compile(r"^[ \t]*+(?:[-*•][ \t]++|\d{1,3}[.)][ \t]++)?")
_WORD = re.compile(r"[^\W_]")
_FAILED = re.compile(r"does not match|not confirmed|not found|no source|not in the source|not given to the AI|not checked",
                     re.IGNORECASE)  # fmt: skip


def who(draft: dict[str, Any] | None) -> str | None:
    """"Claude (<model>)" / "the AI on this computer (<model>)" from the draft's own record; None for an engineer's own reply."""
    from . import model_words

    if not draft:
        return None
    model = str(draft.get("model") or "").strip()
    if draft.get("system") is False or not model:
        return None
    if "(through mcp" in model.lower():
        return f"Claude ({model_words.safe_name(model_words.app_model_name(model))})"
    if "claude" in model.lower():
        return f"Claude ({model_words.safe_name(model)})"
    return f"the AI on this computer ({model_words.safe_name(model)})"


#: A lead-in that only pointed at a citation mark ("as stated in [S1]", "see [S2]"): it goes with the mark. Never "from" or "per": in a
#: letter those are the AI's own words ("the data it designs from [S2]").
@lru_cache(maxsize=1)
def _lead_in() -> re.Pattern:
    from .answer_sections import _GONE

    return re.compile(
        r"(?:,[ \t]*+)?\b(?:as (?:stated|given|shown|set out|required|specified|defined) (?:in|by)|according to|in accordance with"
        r"|as per|refer to|see|cf\.?)[ \t]*+" + _GONE, re.IGNORECASE)


def _tidy(text: str) -> str:
    from . import answer_sections as AS

    text = _lead_in().sub(AS._GONE, text).replace(AS._GONE, "")
    text = AS._EMPTY_BRACKETS.sub("", text)
    text = AS._EMPTY_BOLD.sub("", text)
    text = AS._BOLD_TAIL.sub("**", text)
    text = AS._DOUBLE_SPACE.sub(" ", text)
    text = AS._SPACE_PUNCT.sub(r"\1", text)
    text = AS._REPEAT_SEP.sub(r"\1", text)
    text = AS._SEP_BEFORE_END.sub("", text)
    return AS._SPACE_PUNCT.sub(r"\1", AS._DOUBLE_SPACE.sub(" ", text)).rstrip()


def letter_words(segment: str) -> tuple[str, list[str], list[dict[str, Any]]]:
    """(the segment as the letter shows it, the check labels taken out of it, its citations {label, quote}). Only process words go."""
    from . import answer_sections as AS
    from .answer import _QUOTED_CITATION

    labels = [m.group(0).strip() for m in _LABEL.finditer(segment)]
    text = _LABEL.sub("", segment)
    if _RECOMMENDATION.search(text):
        labels.append("AI recommendation, to be checked")
        text = _RECOMMENDATION.sub("", text, count=1)
    cites: list[dict[str, Any]] = []

    def drop(m: re.Match) -> str:
        quote = " ".join((m.group(2) or "").split())
        cites.append({"label": f"S{m.group(1)}", "quote": quote or None})
        if quote and AS._in_grammar(text[: m.start()]):
            return f"“{quote}”"
        return AS._GONE

    text = _tidy(_QUOTED_CITATION.sub(drop, text))
    return text, labels, cites


def _class(cites: list[dict[str, Any]], rows: dict[str, dict[str, Any]], labels: list[str], recommended: bool,
           unverified_part: bool) -> str:  # fmt: skip
    from . import evidence_authority as EA

    if recommended:
        return "recommendation"
    if any(_FAILED.search(lab) for lab in labels) or (unverified_part and not cites):
        return "unverified"
    if not cites:
        return "knowledge"
    kinds = {(rows.get(c["label"]) or {}).get("authority") for c in cites if c.get("quote")}
    if EA.CONTRACT in kinds:
        return "contract"
    if EA.STANDARD in kinds:
        return "standard"
    if EA.COMPANY_APPROVED in kinds:
        return "earlier_reply"
    return "interpretation"


def _cost_unsourced(segment: str) -> bool:
    """A cost or schedule POSITION with no source of its own (`technical_query_reply_checks`): kept in the letter, highlighted."""
    from . import technical_query_reply_checks as RC
    from .technical_query_position import raises_cost

    bare = RC._QUOTED.sub(" ", segment)
    return bool(raises_cost(bare) and RC._COST_POSITION.search(bare) and not RC._LABEL.search(segment))


PART_WHY = "The part's evidence note could not be matched to its sentences: the whole part is marked."
COST_WHY = "A cost or schedule position with no source of its own: the engineer confirms it or adds its clause."


def split(draft: dict[str, Any] | None, evidence: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """The two layers of a draft (module text); None without a draft. `evidence`: the query's evidence rows as the page has them (their
    `authority`, document and page), read to class each cited sentence."""
    import json

    from .answer import _segments, structure_line
    from .technical_query_reply_checks import PART_LABEL_HEAD

    if not draft or not str(draft.get("answer") or "").strip():
        return None
    try:
        citations = [c for c in json.loads(draft.get("citations_json") or "[]") if isinstance(c, dict)]
    except (TypeError, ValueError):
        citations = []
    by_id = {e.get("id"): e for e in evidence or []}
    rows: dict[str, dict[str, Any]] = {}
    for c in citations:
        row = by_id.get(c.get("evidence_id")) or {}
        rows[str(c.get("label"))] = {
            "label": c.get("label"), "document_id": c.get("document_id"), "page": c.get("pages") or c.get("page"),
            "quote": c.get("exact_quote"), "authority": row.get("authority"), "authority_words": row.get("authority_words"),
            "document": row.get("source_name"), "source_kind": row.get("source_kind"), "locator": row.get("locator"),
        }  # fmt: skip
    from .answer import _MARKER_LINE

    lines_out: list[list[dict[str, Any]]] = []
    entries: list[dict[str, Any]] = []
    raw_lines = str(draft["answer"]).replace("\r", "").split("\n")
    # a part's evidence note stands at the END of its part: read ahead so the part's sentences are tied to it
    from .technical_query_reply_checks import _PART_START

    note_at: dict[int, int] = {}
    for i, line in enumerate(raw_lines):
        if line.strip().startswith(PART_LABEL_HEAD):
            j = i - 1  # the part: back to the line that opened it (`group_part_labels`' own part start), the note's line excluded
            while j > 0 and not _PART_START.match(raw_lines[j]) and not raw_lines[j].strip().startswith(PART_LABEL_HEAD):
                j -= 1
            if raw_lines[j].strip().startswith(PART_LABEL_HEAD):
                j += 1
            for m in range(max(j, 0), i):
                note_at[m] = i
    for i, line in enumerate(raw_lines):
        stripped = line.strip()
        if stripped.startswith(PART_LABEL_HEAD) or _MARKER_LINE.match(line):
            continue  # a process line (its words are on the entries of its part) or a marker-only line: never in the letter
        line = _MARKER_TOKEN.sub(" ", line).rstrip() if "[[" in line else line  # only the marker token goes; the words stay
        if _NUMBERS_LINE.match(line):
            labels = [m.group(0).strip() for m in _LABEL.finditer(line)]
            words = _LABEL.sub("", line).strip(" \t*_-\u2022>")
            failed = any(_FAILED.search(lab) for lab in labels)
            entries.append({"n": 0, "sentence": words, "class": "unverified" if failed else "code",
                            "class_words": CLASS_WORDS["unverified" if failed else "code"], "sources": [], "checks": labels,
                            "flag": failed, "in_letter": False, "line": i,
                            "why": "A check failed on this line: see the checks." if failed else None})  # fmt: skip
            continue
        pieces: list[dict[str, Any]] = []
        prefix = _LIST_PREFIX.match(line).group(0) if line.strip() else ""
        for k, segment in enumerate(_segments(line[len(prefix):]) if line.strip() else []):
            shown, labels, cites = letter_words(segment)
            if k == 0 and prefix:
                shown = prefix + shown.lstrip()
            if not _WORD.search(_LIST_PREFIX.sub("", shown.replace("*", ""))):
                continue  # only citation marks or a label were in it
            recommended = any(lab.startswith("AI recommendation") for lab in labels)
            cost = _cost_unsourced(segment)
            if not labels and not cost and structure_line(segment):
                pieces.append({"t": shown, "n": None, "flag": False})  # a pure heading or address line: structure
                continue
            cls = _class(cites, rows, labels, recommended, False)
            if cost and cls not in ("unverified", "recommendation"):
                cls = "unverified"
            flag = cls in ("unverified", "recommendation")
            why = (COST_WHY if cost else "An AI recommendation: the engineer confirms or changes it." if recommended
                   else "A check failed on this sentence: see the checks." if flag else None)  # fmt: skip
            entry = {"n": 0, "sentence": shown.strip(), "class": cls, "class_words": CLASS_WORDS[cls],
                     "sources": [rows.get(c["label"]) or {"label": c["label"], "quote": c.get("quote")} for c in cites],
                     "quotes": [c["quote"] for c in cites if c.get("quote")], "checks": list(labels), "flag": flag,
                     "in_letter": True, "why": why, "line": i, "cited": bool(cites)}  # fmt: skip
            entries.append(entry)
            pieces.append({"t": shown, "n": entry, "flag": flag})
        lines_out.append(pieces)
    # a part's evidence note: it rests on the part's statements with no source of their own; when their count matches the note's,
    # exactly those are marked; else the whole part is, and the panel says so (#2301 review B)
    for note_line in sorted(set(note_at.values())):
        note = raw_lines[note_line].strip()
        part = [e for e in entries if note_at.get(e["line"]) == note_line and e["in_letter"]]
        uncited = [e for e in part if not e["cited"] and e["class"] not in ("recommendation",)]
        count = _PART_COUNT.search(note)
        mapped = bool(count) and int(count.group(1)) == len(uncited)
        for e in uncited if mapped else part:
            e["checks"].append(note)
            if e["class"] not in ("unverified", "recommendation"):
                e["class"], e["class_words"] = "unverified", CLASS_WORDS["unverified"]
            e["flag"] = True
            e["why"] = e["why"] or ("A statement of a part whose note says it has no source of its own." if mapped else PART_WHY)
    # numbered in the letter's order, 1..k with no gap; the lines kept only in the panel (a numbers line) follow, each said after
    # the sentence it stands under (#2301 review B: superscripts never skip)
    k = 0
    before: dict[int, dict | None] = {}
    last_letter = None
    for e in entries:
        if e["in_letter"]:
            k += 1
            e["n"], last_letter = k, e
        else:
            before[id(e)] = last_letter
    for e in entries:
        if not e["in_letter"]:
            k += 1
            prior = before[id(e)]
            e["n"], e["after"] = k, prior["n"] if prior else None
    for pieces in lines_out:
        for p in pieces:
            if isinstance(p["n"], dict):
                p["flag"] = p["n"]["flag"]
                p["n"] = p["n"]["n"]
    for e in entries:
        e.pop("line", None)
        e.pop("cited", None)
    # blank runs folded to one paragraph break
    tidy: list[list[dict[str, Any]]] = []
    for pieces in lines_out:
        if not pieces and (not tidy or not tidy[-1]):
            continue
        tidy.append(pieces)
    while tidy and not tidy[-1]:
        tidy.pop()
    text = "\n".join(" ".join(p["t"].strip() if j else p["t"].rstrip() for j, p in enumerate(pieces)) for pieces in tidy)
    writer = who(draft)
    return {
        "header": HEADER.format(who=writer) if writer else None,
        "text": text,
        "lines": tidy,
        "evidence": entries,
        "flagged": sum(1 for e in entries if e["flag"]),
    }


def checks(marks: list[str] | None) -> list[str]:
    """The code checks beside a draft that belong in its evidence panel: the clause-existence lines (`technical_query_clause_exists`),
    the design-responsibility passages given (`technical_query_design_duty`) and the earlier replies used (`technical_query_rulings`)."""
    from .technical_query_clause_exists import MARK_START as CLAUSE_START
    from .technical_query_design_duty import MARK_START as DESIGN_START
    from .technical_query_rulings import MARK_START as RULING_START

    return [m for m in marks or [] if isinstance(m, str) and m.startswith((CLAUSE_START, DESIGN_START, RULING_START))]
