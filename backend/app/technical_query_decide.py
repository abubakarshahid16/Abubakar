"""DECIDE FIRST, THEN WRITE (marks of the clean test, 23 Dec 2026: 24 replies to queries never used before).

One request asked the Claude app to read the sources, decide, and write a complete and short letter under every rule at once. Its letters left
open what the sources decide because one paper was not held, left the cost open where there was no conflict, read a standard that does not
describe a design as forbidding it, and ran to three times the length of COMPANY's own replies. More rules did not change that. So it is two
small tasks now:
  1. DECIDE, from the sources: which papers are written for this item, is there a conflict, whose duty is it, then the cost, then the answer to
     each request. In that order, because each one rests on the one before. No letter is written here.
  2. WRITE, from those decisions only (no source again): the short letter. What is not a decision, a condition of one or a thing the contractor
     has to do was never handed over as a point of the letter: it is a note for the engineer.
Code checks that the letter holds every decision, by its source, and nothing that was not decided; a point left out goes back once, then stands as a first note.
Every check of a reply runs after this as before, the look whether each rule fits this case included. When a step fails, the reply is written the
old way. Same app, same send gate, no other engine, USD 0. Nothing of a query is logged but counts.
Way back: TECHNICAL_QUERY_DECIDE_FIRST_ENABLED=false.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable

log = logging.getLogger(__name__)

#: The words the letter may have, told to the writer: for one request, and for each further one with its own answer.
ONE_REQUEST, NEXT_REQUEST = 90, 40
#: How far over it a letter may be before it goes back once.
SLACK = 30
#: Opens the first note on a decision the letter does not hold after its second try.
LEFT_OUT = "Look at this first, it was decided but the letter does not say it: "

_POINTS = {"type": "array", "items": {"type": "string"}}
SHEET = {
    "type": "object", "required": ["papers", "conflict", "duty", "cost", "requests", "notes"],
    "properties": {
        "papers": {"type": "array", "items": {"type": "object", "required": ["paper", "written_for", "fits"], "properties": {
            "paper": {"type": "string"}, "written_for": {"type": "string"}, "fits": {"type": "string", "enum": ["whole", "part", "not"]},
            "which_clauses": {"type": "string"}}}},
        "conflict": {"type": "object", "required": ["asked", "answer", "text"], "properties": {
            "asked": {"type": "boolean"}, "answer": {"type": "string", "enum": ["none", "real", "either_way"]}, "text": {"type": "string"}}},
        "duty": {"type": "object", "required": ["whose", "text"], "properties": {
            "whose": {"type": "string", "enum": ["contractor", "company", "both", "no_duty_asked"]}, "text": {"type": "string"}}},
        "cost": {"type": "object", "required": ["needed", "answer", "text"], "properties": {
            "needed": {"type": "boolean"}, "answer": {"type": "string", "enum": ["no_impact", "contractor", "company", "depends"]}, "text": {"type": "string"}}},
        "requests": {"type": "array", "items": {"type": "object", "required": ["asks", "stance", "decision", "conditions", "to_do"], "properties": {
            "asks": {"type": "string"},
            "stance": {"type": "string", "enum": ["confirmed", "confirmed_with_condition", "not_yet_confirmed", "not_accepted", "information_only"]},
            "decision": {"type": "string"}, "conditions": _POINTS, "to_do": _POINTS, "to_submit": _POINTS}}},
        "not_there": _POINTS,
        "notes": _POINTS,
    },
}  # fmt: skip
SHEET_KEYS = frozenset({"requests", "conflict"})

DECIDE = (
    "You are COMPANY's senior engineer. A contractor sent COMPANY a query. You DECIDE it from the numbered sources; a colleague writes the letter from your "
    "decisions afterwards and sees nothing else. Return the JSON object only. Fill it in the order of its fields, because each rests on the one before.\n"
    "\nHOW A SENTENCE IS PROVED: every `text`, `decision`, `conditions`, `to_do` and `not_there` entry that states something from a document ends with its mark, "
    '[S3 "the shortest exact words of that source that prove it"]: three words or more, copied exactly, with their "not", "only" or "unless". Never invent words, a '
    "clause or a value. Write each sentence in plain words, at most 22, complete without the words in its mark.\n"
    "\n1. `papers`: each contract paper, standard or design paper the query names or your decision uses. `written_for`: what its own scope says it is for (place, service, kind of "
    "equipment, design). `fits`: whole, part or not, for THIS item. A standard that does not describe the chosen design does not forbid it: then the clauses that can be met for "
    "this design apply (`which_clauses`), the others are not for it, and no waiver is needed. Only words that prohibit something prohibit it.\n"
    "2. `conflict`: `asked` is true when the contractor reports a conflict or asks which paper to follow. `none`: both papers can be met together. One "
    "that is silent, more detailed or only stricter does not conflict: meeting the stricter one meets both. `real`: meeting one makes it impossible to meet the other, and you cite both. "
    "`either_way`: only when nobody can tell from the sources and the query whether they differ AND the answer to the contractor is the same in both cases; then `text` gives that answer. "
    "`text`: one sentence that says it plainly ('There is no conflict: ...') with the reason.\n"
    "A PAPER YOU WERE NOT GIVEN is no reason to leave the answer open. What the contractor reports of it is taken as reported: begin with 'According to the contractor', decide on "
    "that, and put one note that the engineer compares the paper itself. Never say in your own words what such a paper holds. That a paper was not seen is never the reason for a decision.\n"
    "3. `duty`: who has to choose, design, calculate, check or supply what is asked about under the contract, and the clause that says so. A gap, a missing value or a choice inside the contractor's own "
    "design is the contractor's to settle, not a question back to COMPANY.\n"
    "4. `cost`: `needed` is true for every conflict query and whenever cost, time, a change, a deviation or a waiver is raised. Decide it LAST and from the steps above. No conflict, or the "
    "contractor's own duty, or a requirement the contract already holds: no impact, at the contractor's cost, with the clause. The date of a notice or a change order comes in ONLY when there is a real conflict "
    "AND the paper that governs asks for more than the contract already did. `depends` only then.\n"
    "5. `requests`: one entry for each thing asked, once, in the contractor's order; requests that one decision answers are one entry. Background, titles and headings of the form are no request. "
    "`decision`: COMPANY's answer first, as COMPANY says it (it is accepted, not accepted, confirmed, or what applies), in one sentence with the one reason that decides it. When an earlier COMPANY answer in the sources decides it, "
    "name it. When the contract sets a route or a plan for such a request, or a paper that already gives what is asked, that is the answer. "
    "`not_yet_confirmed` is ONLY for a proposal whose impact cannot be judged without data the contractor holds, or when two answers are possible and no rule of the contract picks one; the decision then says what holds until then.\n"
    "`conditions`: only limits that stand in the clause that decides, or values the contractor has to meet for this item. Everything a general reader would add for safety (another review, "
    "another party's approval, a waiver route, a procedure for deviations, repeated duties) is NOT a condition unless the deciding clause demands it for this case or the contractor asks to deviate. "
    "`to_do`: at most three things the contractor does next because of this decision, each naming its paper. `to_submit`: only what the decision cannot be made without.\n"
    "6. `not_there`: a clause or paper the contractor cites that a code check or a source shows is not in the paper named, one sentence for each ('... is not found in the contract documents held'). Nothing you only did not see.\n"
    "7. `notes`: for COMPANY's engineer, never sent: papers to compare, second reasons, sources that differ, what you were unsure of. One short line each.\n"
    "\nUSE A RULE ONLY FOR ITS OWN CASE: a rule for the stricter design paper does not decide where a standard is the stricter one; a rule for one place or service is not used at another.\n"
    "BEFORE YOU ANSWER read every source that speaks of this item once more: does one of them decide a request you left open, or say the opposite?\n\n"
)

WRITE = (
    "You are COMPANY's senior engineer. You write COMPANY's letter to a contractor from decisions that are already taken. Return the JSON object only.\n"
    "- Say every decision, condition, duty that is asked about, cost position and thing to do that is listed, once. Change none and add nothing: no reason, no advice, no further condition.\n"
    "- `evaluation`: FIRST the answer to the request, or in a conflict query whether there is a conflict; then the one reason. One paragraph for each different answer, at most two sentences each. "
    "`resolution`: what the contractor does next, one to four short lines, and never the evaluation again. `position`: the cost and schedule position in one sentence, or null when none is listed as needed. "
    "`information_required`: only what is listed to submit. `basis`: the one to five deciding papers with their clause and mark. `next_step`: null. `notes`: the notes, as listed.\n"
    "- `stances`: one entry for every evaluation paragraph, the stance that is listed for that answer and the numbers of its marks.\n"
    "- Each sentence keeps the mark of the decision it comes from, copied character for character, before its full stop. No other quotation in the letter.\n"
    "- For a busy manager: everyday words, no sentence over 22 words, no semicolons. COMPANY in the third person. Never write how the sources were searched. Never say anything twice."
)


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    return [s for v in value for s in _strings(v)] if isinstance(value, list) else []


def points(sheet: dict) -> list[str]:
    """What the letter has to say: every sentence decided for the contractor, the notes and the reading of the papers left aside."""
    out: list[str] = []
    for part, key, off in (("conflict", "asked", False), ("cost", "needed", False)):
        value = sheet.get(part)
        if isinstance(value, dict) and value.get(key) is not off and str(value.get("text") or "").strip():
            out.append(str(value["text"]).strip())
    for r in sheet.get("requests") or []:
        if isinstance(r, dict):
            out += [s.strip() for key in ("decision", "conditions", "to_do", "to_submit") for s in _strings(r.get(key))]
    return list(dict.fromkeys([*out, *(s.strip() for s in _strings(sheet.get("not_there")))]))


def _numbers(text: str) -> set[int]:
    from .technical_query_second_look import _MARK

    return {int(m.group(1)) for m in _MARK.finditer(text)}


def missing(sheet: dict, letter: dict) -> list[str]:
    """The points of the sheet the letter does not hold: none of a point's sources is cited in it, or a value of the point is not there."""
    from .technical_query_second_look import letter_lines, values

    lines = letter_lines(letter)
    cited, there = _numbers(" ".join(lines)), values(" ".join(lines))
    return [p for p in points(sheet) if (_numbers(p) and not _numbers(p) & cited) or values(p) - there]


def added(sheet: dict, letter: dict) -> list[str]:
    """The sentences of the letter with a source or a value that no decision has."""
    from .technical_query_second_look import _sentences, letter_lines, values

    whole = " ".join(_strings(sheet))
    known, there = _numbers(whole), values(whole)
    return [s for s in _sentences(letter_lines(letter)) if _numbers(s) - known or values(s) - there]


def most_words(sheet: dict) -> int:
    n = sum(1 for r in sheet.get("requests") or [] if isinstance(r, dict))
    return ONE_REQUEST + NEXT_REQUEST * max(0, min(n, 8) - 1)


def written(question: str, prompt: str, ask: Callable[..., str], finding: str = "") -> str | None:
    """The reply's object, decided first and written from the decisions, as text; None when a step gave nothing that can be used (the reply is then
    written the old way). `prompt`: the reply's whole request with its sources; `finding`: what a check found in an earlier reply."""
    from . import errors
    from .aim_review.prompts import parse_json
    from .answer import _PROPOSAL_RULE
    from .technical_query_reply_format import KEYS, SCHEMA
    from .technical_query_second_look import _texts, letter_lines, marks_inside, words

    try:
        sheet = parse_json(ask(DECIDE + _PROPOSAL_RULE, prompt + finding, SHEET) or "", SHEET_KEYS)
        if not isinstance(sheet, dict) or not any(isinstance(r, dict) and str(r.get("decision") or "").strip() for r in sheet.get("requests") or []):
            log.warning("technical query decide first: no decision was given, the reply is written the old way")
            return None
        most = most_words(sheet)
        listed = {k: v for k, v in sheet.items() if k != "papers"}
        if isinstance(sheet.get("duty"), dict) and sheet["duty"].get("whose") == "no_duty_asked":
            listed.pop("duty")
        request = f"THE QUERY:\n{question.strip()}\n\nTHE DECISIONS:\n{json.dumps(listed, ensure_ascii=False)}\n\nThe letter (evaluation, resolution, position, information_required) has at most {most} words."
        letter, left, more, refusal = None, [], [], ""
        for _attempt in range(2):
            got = parse_json(ask(WRITE, request + refusal, SCHEMA) or "", KEYS)
            if not isinstance(got, dict) or not _texts(got, "evaluation"):
                refusal = "\n\nYour last answer was not the JSON object asked for."
                continue
            letter = marks_inside(got)
            left, more = missing(sheet, letter), added(sheet, letter)
            long = words(letter_lines(letter)) > most + SLACK
            if not (left or more or long):
                break
            refusal = (f"\n\nYOUR LAST LETTER:\n{json.dumps(letter, ensure_ascii=False)}\n\nIt was not used. Return it again with only this set right:"
                       + ("\nNot said in it, with its mark and value:" + "".join(f"\n- {p}" for p in left) if left else "")
                       + ("\nNot decided, leave out what no decision says:" + "".join(f"\n- {p}" for p in more) if more else "")
                       + (f"\nIt is too long: at most {most} words." if long else ""))
        if letter is None:
            return None
        notes = list(dict.fromkeys([*(LEFT_OUT + p for p in left), *_texts(letter, "notes"), *_strings(sheet.get("notes"))]))
        log.warning("technical query decide first: %d request(s), %d point(s), letter %d of %d words, %d left out, %d added", len(sheet["requests"]), len(points(sheet)),
                    words(letter_lines(letter)), most, len(left), len(more))  # fmt: skip
        return json.dumps({**letter, "notes": notes}, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001 - the reply is written the old way; the kind of failure is logged
        return errors.fell_back("technical_query_decide: the reply was not decided first; it is written the old way", exc, None)
