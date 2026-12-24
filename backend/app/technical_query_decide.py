"""DECIDE FIRST, THEN WRITE (marks of the clean test, 23 Dec 2026: 24 replies to queries never used before).

One request asked the Claude app to read the sources, decide, and write a complete and short letter under every rule at once. Its letters left
open what the sources decide because one paper was not held, left the cost open where there was no conflict, read a standard that does not
describe a design as forbidding it, and ran to three times the length of COMPANY's own replies. More rules did not change that. So it is two
small tasks now:
  1. DECIDE, from the sources: which papers are written for this item, is there a conflict, whose duty is it, then the cost, then the answer to
     each request. In that order, because each one rests on the one before. No letter is written here.
  2. WRITE, from those decisions only (no source again): the short letter. What is not a decision, a condition of one or a thing the contractor
     has to do was never handed over as a point of the letter: it is a note for the engineer.
Every decision, condition and thing to do has an id. The writer names for each id the sentences that carry it and what they answer; code checks that they
really stand in the letter, with the id's own quotation and values, and that the answer and the stance are the decided ones. What is not right goes back
once, then stands as a first note; a decision, a condition or a cost position that is gone or turned round holds approval (`HELD`).
Every check of a reply runs after this as before, the look whether each rule fits this case included. When a step fails, the reply is written the
old way; when the app did not answer in time it is not, because that would only wait again. Same app, same send gate, no other engine, USD 0. Nothing of a query is logged but counts.
Way back: TECHNICAL_QUERY_DECIDE_FIRST_ENABLED=false.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from typing import NamedTuple

from . import technical_query_cost

log = logging.getLogger(__name__)

#: The words the letter may have, told to the writer: for one request, and for each further one with its own answer.
ONE_REQUEST, NEXT_REQUEST = 90, 40
#: A letter this many times as long goes back once for that alone (one more request is about a minute); one a little too long is used as it is.
FAR_TOO_LONG = 1.5
#: Open the first notes after the second try: a thing to do that is not said; a sentence nobody decided; and a decision, a condition or the cost
#: position that is not said as decided, which holds approval until the engineer has looked (`technical_query_auto.approval_reasons`).
LEFT_OUT = "Look at this first, it was decided but the letter does not say it: "
BACKGROUND = "Taken as background, so the letter does not answer it: "
FURTHER = "Not in the letter, because this decision does not need it: "
ADDED = "Look at this first, the letter says it but it was not decided: "
HELD = "Check this decision first, the letter does not say it as it was decided: "

#: Two findings on the decisions themselves; both hold approval.
NOT_DECIDED = "Check this first, this request of the contractor was not decided: "
EXCEPTION_OPEN = "Check this first, a clause this answer rests on has an exception that was not settled: "
EXCEPTION_APPLIES = "An exception of a clause applies here, see that the answer keeps to it: "
MISSED = "\n\nYOUR LAST ANSWER LEFT OUT these items of the query. Return the whole object again, with every item number in the `items` of one entry:\n"

_POINTS = {"type": "array", "items": {"type": "string"}}
#: What a listed thing to do really is: only the first is an instruction of this letter, and the second once (`needed_things`). Asked only "needed for this
#: decision, or a general duty?" the app called 23 of 25 needed; an engineer needed 5 (23 Dec 2026).
DO, OWN_CHOICE, AGAIN = "a_change_or_step_this_answer_starts", "only_if_they_still_want_otherwise", "says_a_decision_condition_or_request_for_data_again"
_KINDS = (DO, OWN_CHOICE, AGAIN, "a_reason_a_right_or_a_rule", "their_duty_without_this_query")
_THINGS = {"type": "array", "items": {"type": "object", "required": ["text", "is"], "properties": {
    "text": {"type": "string"}, "is": {"type": "string", "enum": list(_KINDS)}}}}  # fmt: skip
SHEET = {
    "type": "object", "required": ["papers", "conflict", "duty", "cost", "exceptions", "requests", "notes"],
    "properties": {
        "papers": {"type": "array", "items": {"type": "object", "required": ["paper", "written_for", "fits"], "properties": {
            "paper": {"type": "string"}, "written_for": {"type": "string"}, "fits": {"type": "string", "enum": ["whole", "part", "not"]},
            "which_clauses": {"type": "string"}}}},
        "conflict": {"type": "object", "required": ["asked", "answer", "text"], "properties": {
            "asked": {"type": "boolean"}, "answer": {"type": "string", "enum": ["none", "real", "either_way"]}, "text": {"type": "string"}}},
        "duty": {"type": "object", "required": ["whose", "text"], "properties": {
            "whose": {"type": "string", "enum": ["contractor", "company", "both", "no_duty_asked"]}, "text": {"type": "string"}}},
        "cost": {"type": "object", "required": ["needed", "answer", "text"], "properties": {
            "needed": {"type": "boolean"}, "answer": {"type": "string", "enum": ["no_impact", "contractor", "company", "depends"]}, "text": {"type": "string"},
            "entitlement": {"type": "string"}, "notice": {"type": "string"}}},
        "exceptions": {"type": "array", "items": {"type": "object", "required": ["clause", "words", "here"], "properties": {
            "clause": {"type": "string"}, "words": {"type": "string"}, "here": {"type": "string", "enum": ["does_not_change_it", "applies", "paper_not_held", "open"]}, "paper": {"type": "string"}, "text": {"type": "string"}}}},
        "requests": {"type": "array", "items": {"type": "object", "required": ["items", "asks", "kind", "stance", "decision", "their_reasons", "conditions", "to_do"], "properties": {
            "items": {"type": "array", "items": {"type": "integer"}}, "asks": {"type": "string"}, "kind": {"type": "string", "enum": ["asks_company", "background"]},
            "stance": {"type": "string", "enum": ["confirmed", "confirmed_with_condition", "not_yet_confirmed", "not_accepted", "information_only"]},
            "decision": {"type": "string"}, "their_reasons": _POINTS, "conditions": _POINTS, "to_do": _THINGS, "to_submit": _POINTS}}},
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
    "Two papers of the same contract or design package that give different values are no `real` conflict when a rule of the contract itself settles such a difference "
    "(its order of precedence, the stricter requirement, what the price already holds): then the answer is `none`, `text` names the paper that applies and that rule, each item is decided by it and "
    "not left open, and unless a source says otherwise it is work the contractor already has. Asking another party which value it meant is never the decision, at most one thing to do. "
    "`either_way`: only when nobody can tell from the sources and the query whether they differ, the answer to the contractor is the same in both cases, AND no rule of the contract settles such a difference; then `text` gives that answer. "
    "Values or requirements that the contractor reports as different are taken as different: apply the contract's rule to them, never `either_way`. "
    "`text`: one sentence that says it plainly ('There is no conflict: ...') with the reason.\n"
    "A PAPER YOU WERE NOT GIVEN is no reason to leave the answer open. What the contractor reports of it is taken as reported: begin with 'According to the contractor', decide on "
    "that, and put one note that the engineer compares the paper itself. Never say in your own words what such a paper holds. That a paper was not seen is never the reason for a decision.\n"
    "3. `duty`: who has to choose, design, calculate, check or supply what is asked about under the contract, and the clause that says so. A gap, a missing value or a choice inside the contractor's own "
    "design is the contractor's to settle, not a question back to COMPANY.\n"
    "4. `cost`: `needed` is true for every conflict query and whenever cost, time, a change, a deviation or a waiver is raised. Never conclude it from the technical decision: that a "
    "paper governs, that there is no conflict or that the contractor designs it does not say who bears the cost: a clause does. Tell first which case this is. "
    "First: is the design paper's value here a requirement, or does the contract say that this kind of paper (a plot plan, a layout, a routing, a typical detail) is for reference, indicative or for the contractor to verify and develop? "
    "(a) The contractor's own design work: such a value, a place, a layout or a detail that the contract's papers call indicative, approximate or incomplete or leave to its detailed design, or a check or completion of the earlier "
    "design. Bringing it to the standard that already applies is that work, also when the standard asks for more: it is no conflict of requirements, so the clause on conflicts and its notice do not start. Nothing new is required, and the contract's clause on checking, completing or developing that design decides the cost. "
    "(b) A real difference where another paper asks for more than a requirement of the design package, or something new from COMPANY: the clause on "
    "that case decides, with its notice, and when it could give a change order the answer is `depends`. `text` or `entitlement` names the case and the fact that shows it; not sure which: `depends`. A claim that another event may bring later is no reason for `depends`. An "
    "answer to a bidder on cost counts only for its own item. The contract's own clause on conflicts, on the stricter requirement or on changes often says it: read it to its end, with each of its cases. `no_impact`, `contractor` or `company` ONLY when contract words that speak of cost, price or time "
    "decide it for this very case; `text` says it for this case, with the fact that puts it there, and ends with those words in its mark; it speaks of time only when they do. Otherwise `depends`. `entitlement`: the clause that could give a change order or that excludes one here, with its mark. `notice`: the "
    "clause on when it must be notified and what is known of this query's date, with its mark. Leave them empty when no source says it.\n"
    "`exceptions`: before you decide the requests, go through each clause your decisions rest on: when its words hold an exception, a condition or a pointer to another clause or paper (\"except as\", "
    "\"unless\", \"as required by\"), one entry. `words`: those words with their mark. Find among ALL sources what they point to. `here`: does_not_change_it or applies, and `text` says why with its mark; "
    "paper_not_held when it stands in a paper that is not among the sources: `paper` is its name and number, and you decide on what is held. open ONLY when it could turn this decision round "
    "and no source shows what it means: then no decision may rest on that clause alone.\n"
    "5. `requests`: one entry for each thing asked, once, in the contractor's order; requests that one decision answers are one entry. `items`: the numbers of the query's items it answers, by the list THE ITEMS OF THE QUERY at the end; every item stands in one entry, empty only for a query without numbers. `kind`: `background` for a listed line that only tells facts or is a title or heading of the form, also when it has a number; it gets no decision. A numbered line that names a thing (an equipment, a package, a value) which the query as a whole wants confirmed or settled asks for it too: `asks_company`; so does one you are not sure of. Only the contractor's own form and words ask for something: a remark in a mail of COMPANY's own people (the query's number, a list, who handles it) is `background`. "
    "`decision`: COMPANY's answer first, as COMPANY says it (it is accepted, not accepted, confirmed, or what applies), in one sentence with the one reason that decides it. Asked whether something is required, accepted or applies, it says yes, no, or yes when a named condition is met, with what the "
    "contract and its design papers already say of this very item; who has to find it out is never the answer, only a thing to do. When an earlier COMPANY answer in the sources decides it, "
    "name it. When the contract sets a route or a plan for such a request, or a paper that already gives what is asked, that is the answer. "
    "`not_yet_confirmed` is ONLY for a proposal whose impact cannot be judged without data the contractor holds, or when two answers are possible and no rule of the contract picks one; the decision then says what holds until then.\n"
    "A request to use something else or something lighter than the contract or its design papers require is decided by them: `not_accepted`, the requirement stays, and the route the contract itself gives for a deviation is the contractor's own choice. "
    "`their_reasons`: for each reason, clause or note the contractor gives for its view that the decision does not follow, one sentence that answers that very reason, with its mark. Say what is true in it first (the standard does list it), then why the decision stands. Empty when the decision follows them all. "
    "`conditions`: only limits that stand in the clause that decides, or values the contractor has to meet for this item. Everything a general reader would add for safety (another review, "
    "another party's approval, a waiver route, a procedure for deviations, repeated duties) is NOT a condition unless the deciding clause demands it for this case or the contractor asks to deviate. "
    "`to_do`: each thing the contractor has to do to carry out this decision, naming its paper, however many; at least what the decision asks it to follow, change or submit. When something is not accepted, the first one is what it keeps instead (\"Keep ... as ... requires\"). When the answer is that the contractor finds, chooses or gets something itself, say from whom or where, and what it does with it. `is` says what each one really is, taken strictly: would a contractor who only reads the answer and its conditions still need to be told this step? If not, it is not the first kind. What answers the request itself (who gives the data, by which procedure or plan it is got) is always the first kind, also when the contract asks it anyway. `to_submit`: only the data that this decision still waits for, the fewest that settle it, each once in the whole object; nothing when it is decided.\n"
    "6. `not_there`: a clause or paper the contractor cites that a code check or a source shows is not in the paper named, one sentence for each ('... is not found in the contract documents held'). Nothing you only did not see.\n"
    "7. `notes`: for COMPANY's engineer, never sent: papers to compare, second reasons, sources that differ, what you were unsure of. One short line each.\n"
    "\nUSE A RULE ONLY FOR ITS OWN CASE: a rule for the stricter design paper does not decide where a standard is the stricter one; a rule for one place or service is not used at another; a note under a table speaks of that table only. A source that leaves this very item out (\"except the ...\", \"excluding ...\") is no reason for a decision on it. Write \"stricter\" only when both requirements are before you, else that the requirement stays.\n"
    "BEFORE YOU ANSWER read every source that speaks of this item once more: does one of them decide a request you left open, or say the opposite?\n\n"
)

WRITE = (
    "You are COMPANY's senior engineer. You write COMPANY's letter to a contractor from decisions that are already taken. Return the JSON object only.\n"
    "- Say every decision, condition, duty that is asked about, cost position and thing to do that is listed, once. Change none and add nothing: no reason, no advice, no further condition.\n"
    "- `evaluation`: FIRST the answer to the request, or in a conflict query whether there is a conflict; then the one reason. One paragraph for each different answer, at most two sentences each and one more for each of `their_reasons`. "
    "When the query has more than one item, a paragraph opens with \"Item 2: \" by the numbers in `items`, never by another count. "
    "`resolution`: what the contractor does next, one short line for each thing to do, and never the evaluation again. `position`: the cost and schedule position, one sentence in `proposal` and its clause with its mark in `basis`; null when no cost is listed. "
    "`information_required`: only what is listed to submit. `basis`: the one to five deciding papers: `paper`, its name and clause, and `source`, the number of the mark that proves it. `next_step`: null. `notes`: the notes, as listed.\n"
    "- `stances`: one entry for every evaluation paragraph, the stance that is listed for that answer and the numbers of its marks.\n"
    "- `carried`: one entry for every `id` in the decisions: `sentences`, the sentences of your letter that say it, copied whole, and `answer`, what they answer to that conflict, cost "
    "or request; `point` for every other id.\n"
    "- Each sentence keeps the mark of the decision it comes from, copied character for character, before its full stop. No other quotation in the letter.\n"
    "- For a busy manager: everyday words, no sentence over 22 words, no semicolons. COMPANY in the third person. Never write how the sources were searched, or that a paper or an earlier reply is still to be confirmed: that is a note. Never say anything twice."
)


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    return [s for v in value for s in _strings(v)] if isinstance(value, list) else []


def _asked(sheet: dict) -> list[dict]:
    """The requests that ask COMPANY for something; all of them when none is said to."""
    every = [r for r in sheet.get("requests") or [] if isinstance(r, dict)]
    return [r for r in every if r.get("kind") != "background"] or every


class Point(NamedTuple):
    """One thing the letter has to say. `answer`: the decided one, None when it is no decision; `holds`: without it the letter decides something else."""

    id: str
    text: str
    answer: str | None = None
    holds: bool = False


#: To the engineer: what the app put, and the clauses it found on entitlement and notice.
COST_WAS = "Cost and schedule, for the engineer to decide (who bears it, and whether notice was given in time): "
COST_CONDITION = "The contract clause on this cost has a condition or an exception beside the words used, check that it does not apply: "
COST_BY_CLAUSE = "The letter takes the cost position from the contract clause it names: confirm that this case is the one the clause means. On entitlement and notice: "
_CLAIM = re.compile(r"\b(?:change[ ]orders?|variation[ ]orders?|(?:cost|time|financial|money|monetary)[ ]compensation|compensation[ ](?:claims?|events?|for[ ](?:cost|time|delay))|(?:cost|schedule)[ ](?:or[ ](?:cost|schedule)[ ])?claims?)\b", re.IGNORECASE)


COST_BESIDE = "Decided on the cost too, and not in the letter: "
TIME_LEFT_OPEN = "The schedule position is not decided by this reply."


def _alone(cost: dict, sheet: dict, prompt: str) -> tuple[str, str, list[str]] | None:
    """(the cost position, its clause's words, what was put beside it) when a clause decides it (`_by_clause`), or None. Each sentence is judged by itself (practice round of 24 Dec 2026: a
    reason in a second sentence had made a position fall that its clause proves). The letter gets the sentences that a clause decides; a time position with no words on time of its own is
    left open in a sentence of its own; any other position no clause decides, or a condition beside it, leaves all of it open."""
    from .answer import split_outside_marks
    from .technical_query_reply_checks import _SENTENCE, _join_stranded

    whole = " ".join(_strings(cost.get("text")))
    if _rests_on_open(whole, sheet):
        return None
    said, clause, beside, time_open = [], None, [], False
    for piece in _join_stranded(split_outside_marks(_SENTENCE, whole)):
        words = _unmarked_words(piece)
        if found := _by_clause({**cost, "text": piece}, sheet, prompt):
            said, clause = [*said, piece], clause or found
        elif technical_query_cost.limits(words) or technical_query_cost.moves_time(words):
            return None
        elif not technical_query_cost.states(piece):
            beside.append(piece)
        elif technical_query_cost.of_time_only(words) and not technical_query_cost.against(str(cost.get("answer")), words):
            beside, time_open = [*beside, piece], True
        else:
            return None
    time_open = time_open and not any(technical_query_cost.of_time(_unmarked_words(s)) for s in said)
    return (" ".join([*said, *([TIME_LEFT_OPEN] if time_open else [])]), clause, beside) if clause else None


def _rests_on_open(said: str, sheet: dict) -> bool:
    """The words name a clause with an exception that nobody settled."""
    numbers = {c for e in sheet.get("exceptions") or [] if isinstance(e, dict) and e.get("here") == "open" for c in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){1,5}\b", str(e.get("clause") or ""))}
    return bool(numbers & set(re.findall(r"\b\d{1,3}(?:\.\d{1,3}){1,5}\b", _unmarked_words(said))))


def _by_clause(cost: dict, sheet: dict, prompt: str) -> str | None:
    """The clause's own sentence and the one after it, when the cost position ends on words of a contract source that decide who bears it
    (`technical_query_cost.clause_decides`), those words stand in it, and no exception of that source is still open; else None."""
    from .technical_query_complete import sentences_of
    from .technical_query_reply_checks import split_unsourced_cost
    from .technical_query_rule_fit import blocks_of
    from .technical_query_second_look import _MARK, _plain_words

    said, blocks = " ".join(_strings(cost.get("text"))), blocks_of(prompt)
    rest, held = split_unsourced_cost(said)
    if held is None or rest.strip():  # all of it is what the hold on a cost position sees, read the way that hold reads it
        return None
    unsettled = {n for e in sheet.get("exceptions") or [] if isinstance(e, dict) and e.get("here") == "open" for n, _q in _proofs(" ".join(_strings([e.get("words"), e.get("text"), e.get("clause")])))}
    for m in list(_MARK.finditer(said))[:12]:
        head, _, body = blocks.get(int(m.group(1)), "").partition("\n")
        quote = _plain_words(m.group(2))
        if "; contract requirement" not in head.casefold() or int(m.group(1)) in unsettled or not quote.strip():
            continue
        there = sentences_of(body)
        at = next((k for k, s in enumerate(there) if quote in _plain_words(s)), None)
        by_words = technical_query_cost.clause_decides(cost.get("answer"), said, m.group(2)) and not technical_query_cost.names_the_duty(m.group(2))
        if not by_words and not (at is not None and technical_query_cost.duty_decides(cost.get("answer"), said, m.group(2), there[at], there[at - 1] if at else "")):
            continue
        if at is not None:  # the clause's own sentence may hold the "not" that the quoted words left out
            return None if technical_query_cost.turned(str(cost.get("answer")), there[at]) else " ".join(there[at : at + 2])
        if quote in _plain_words(body):
            return " ".join(body.split())[:600]
    return None


def settled(sheet: dict, prompt: str = "") -> dict:
    """The sheet without a cost or schedule position that no clause decides (`_by_clause`; one that a clause decides is proposed in the letter, held until a person
    confirms it, and the notes give what was found on entitlement and notice): what was put ("no impact" because a stricter standard governs, "the contractor bears it", also with contract
    words on a price beside it) stands in the notes for the engineer, with the clauses found on entitlement and notice, and the letter says `COST_OPEN`."""
    conflict, cost = (v if isinstance(v := sheet.get(k), dict) else {} for k in ("conflict", "cost"))
    if not cost and (loose := " ".join(_strings(sheet.get("cost")))):
        cost = {"text": loose}
    was, before = cost.get("answer"), str(cost.get("text") or "").strip()
    found = " ".join(t for k in ("entitlement", "notice") for t in _strings(cost.get(k)))
    if conflict.get("asked") is not True and cost.get("needed") is not True and was in (None, "no_impact") and not (before or found):
        return sheet
    before = "" if technical_query_cost.is_open(before) else before
    note = COST_WAS + (" ".join(filter(None, [before, found])) or "nothing was found on it")
    if alone := _alone(cost, sheet, prompt):
        text, clause, beside = alone
        limit = f"{COST_CONDITION}{clause}" if technical_query_cost.CONDITION.search(clause) else None
        return {**sheet, "cost": {**cost, "text": text, "needed": True, "by_clause": True},
                "notes": [*([limit] if limit else []), COST_BY_CLAUSE + (found or "nothing was found on them"), *([COST_BESIDE + " ".join(beside)] if beside else []), *_strings(sheet.get("notes"))]}  # fmt: skip
    cost = {**cost, "needed": True, "answer": "depends", "text": technical_query_cost.COST_OPEN + "."}
    return {**sheet, "cost": cost, "notes": [note, *_strings(sheet.get("notes"))]}


NOT_YET = "This is not yet confirmed, because the clause that speaks of it has an exception that is not settled"
WAIT = "Do not carry out what is asked here until COMPANY has decided it."
WAS_REFUSED = "Decide this before approval. The app refused it, but an exception of that clause is not settled, so the letter leaves it open. It had put: "


def kept_open(sheet: dict) -> dict:
    """A refusal that rests on a clause with an exception nobody settled (`exceptions`, `here`: open) is not said as one: the letter says that it is not yet
    confirmed, and what the app had put stands in the notes (23 Dec 2026: a thing was refused although the clause itself allowed it where another one asks for it)."""
    exceptions = [e for e in sheet.get("exceptions") or [] if isinstance(e, dict) and e.get("here") == "open"] if isinstance(sheet.get("exceptions"), list) else []
    sources = {n for e in exceptions for n, _q in _proofs(" ".join(_strings([e.get("words"), e.get("text"), e.get("clause")])))}
    clauses = {c for e in exceptions for c in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){1,5}\b", str(e.get("clause") or ""))}
    if not (sources or clauses):
        return sheet

    def rests(text: object) -> bool:
        said = str(text or "")
        return bool({n for n, _q in _proofs(said)} & sources or set(re.findall(r"\b\d{1,3}(?:\.\d{1,3}){1,5}\b", _unmarked_words(said))) & clauses)

    from .technical_query_second_look import _MARK

    aside: list[str] = []
    asked: list = []
    for r in sheet.get("requests") or []:
        if not isinstance(r, dict) or r.get("stance") != "not_accepted" or not rests(r.get("decision")):
            asked.append(r)
            continue
        mark = next((m.group(0) for m in _MARK.finditer(str(r["decision"]))), "")
        said = {k: _strings(r.get(k)) for k in ("their_reasons", "conditions")}
        things = r.get("to_do") if isinstance(r.get("to_do"), list) else [r.get("to_do")]
        steps = [t for d in things for t in _strings(d.get("text") if isinstance(d, dict) else d)]
        aside.append(WAS_REFUSED + " ".join([str(r["decision"]), *(t for v in said.values() for t in v if rests(t)), *steps]))
        asked.append({**r, "stance": "not_yet_confirmed", "decision": f"{NOT_YET} {mark}".strip() + ".", "to_do": [{"text": WAIT, "is": DO}],
                         **{k: [t for t in v if not rests(t)] for k, v in said.items()}})  # fmt: skip
    if not aside:
        return sheet
    out = {**sheet, "requests": asked}
    conflict = sheet.get("conflict")
    if isinstance(conflict, dict) and rests(conflict.get("text")):
        aside.append(WAS_REFUSED + str(conflict["text"]))
        out["conflict"] = {**conflict, "answer": "either_way", "text": "COMPANY has not yet confirmed whether there is a conflict."}
    return {**out, "notes": [*aside, *_strings(sheet.get("notes"))]}


#: To handle "the conflict" as one: with the decision that there is none, the letter would say both.
_HANDLES_IT = re.compile(r"^\W*(?:(?:CONTRACTOR|the contractor)[ ](?:shall|must|has to)[ ])?(?:record|report|register|log|list|raise|notify|refer|resolve|settle|close|treat)\b(?:[ ][\w/-]+){0,3}?[ ](?:this|the)[ ](?:\w+[ ])?(?:conflict|discrepancy)\b(?![ ]of[ ]interest)", re.IGNORECASE)
NO_SUCH = "Not in the letter, because it says there is no conflict: "
ASIDE = "Not in the letter, because cost and claims are reviewed separately: "


def _unmarked_words(text: str) -> str:
    """The words without the marks and their quotations: what a source says there is not what the letter says."""
    from .technical_query_second_look import _MARK

    return " ".join(_MARK.sub(" ", text).split())


def without_claims(sheet: dict) -> dict:
    """In a conflict query without a conflict, a thing to do or to submit that handles the conflict as one contradicts the decision, and without impact one about
    a change order or a claim contradicts the cost position (`COST_OPEN` too: a letter never asks for a claim): it stands in the notes, whole (marks of 23 Dec 2026). Decisions and conditions are never touched."""
    conflict, cost = (v if isinstance(v := sheet.get(k), dict) else {} for k in ("conflict", "cost"))
    none = conflict.get("asked") is True and conflict.get("answer") == "none"
    claims = (cost.get("by_clause") is True and cost.get("answer") != "company") or technical_query_cost.COST_OPEN in str(cost.get("text") or "") or (none and cost.get("answer") == "no_impact")
    if not (none or claims):
        return sheet
    aside: list[str] = []

    def rest(things: list[str]) -> list[str]:
        out = []
        for t in things:
            words = _unmarked_words(t)
            head = ASIDE if claims and _CLAIM.search(words) else NO_SUCH if none and _HANDLES_IT.search(words) else None
            aside.append(head + t) if head else out.append(t)
        return out

    requests = [{**r, **{key: rest(_strings(r.get(key))) for key in ("to_do", "to_submit")}} if isinstance(r, dict) else r for r in sheet.get("requests") or []]
    return {**sheet, "requests": requests, "notes": [*_strings(sheet.get("notes")), *aside]} if aside else sheet


_KEEP = re.compile(r"\W*(?:(?:the )?contractor (?:shall|must|is to|has to|to)\s+)?(?:keep|retain|maintain|leave)\b", re.IGNORECASE)


def needed_things(sheet: dict) -> dict:
    """The sheet with, for each request, only the things to do that its decision needs, however many; every other one stands in the notes, whole (marks of the
    trials, 23 Dec 2026: the letters listed every procedure that touches the subject). The way to ask for a deviation is said once in a letter, and only where
    something was not accepted. One of no known kind stays, and so does one that says a condition again when the answer would else tell the contractor nothing to
    do (23 Dec 2026: "keep it on the drawing and the line list" was gone, and only the way to ask for a deviation was left). Where something was refused, what the
    contractor keeps is the first thing to do."""
    general: list[str] = []
    way_told = False

    def needed(things: object, refused: bool) -> list[str]:
        nonlocal way_told
        out, first = [], []
        things = things if isinstance(things, list) else [things]
        kinds = [thing.get("is") if isinstance(thing, dict) else None for thing in things]
        starts = any(kind == DO or (kind not in _KINDS and _strings(thing)) for kind, thing in zip(kinds, things, strict=True))
        for kind, thing in zip(kinds, things, strict=True):
            said = _strings({k: v for k, v in thing.items() if k != "is"} if isinstance(thing, dict) else thing)
            keep = kind == AGAIN and refused and bool(_KEEP.match(" ".join(said)))
            stays = kind not in _KINDS or kind == DO or keep or (kind == AGAIN and not starts) or (kind == OWN_CHOICE and refused and not way_told)
            way_told = way_told or (stays and kind == OWN_CHOICE)
            (out if stays else general).extend(said)
            first.extend(said if keep else [])
        return [*first, *(thing for thing in out if thing not in first)]

    requests = [{**r, "to_do": needed(r.get("to_do"), r.get("stance") == "not_accepted")} if isinstance(r, dict) else r for r in sheet.get("requests") or []]
    return {**sheet, "requests": requests, "notes": [*_strings(sheet.get("notes")), *(FURTHER + thing for thing in general)]}


def _proof_only(letter: dict) -> dict:
    """The letter with the words of its marks kept as proof, never printed: each sentence was asked to be complete without them, and a badly read scan stood in a
    letter as a quotation (23 Dec 2026). They stay printed where the sentence lacks a figure or a condition of theirs, or is no sentence without them."""
    from . import answer_sections as AS
    from .technical_query_letter import _bearing_word_missing, _leans
    from .technical_query_second_look import _LETTER, _MARK, NOT_PRINTED, _sentences

    def sentence(said: str) -> str:
        def proof(m: re.Match) -> str:
            before, quote = said[: m.start()], m.group(2).strip(" \t:,\"\u201c\u201d")
            rest = set(re.findall(r"\d[\d.,/]*", _MARK.sub(" ", said)))
            if not quote or AS._in_grammar(before) or _leans(before) or _bearing_word_missing(quote, said) or set(re.findall(r"\d[\d.,/]*", quote)) - rest:
                return m.group(0)
            return f"[S{m.group(1)}{NOT_PRINTED}\"{quote}\"]"

        return _MARK.sub(proof, said)

    def text(value: object) -> object:
        if isinstance(value, list):
            return [text(v) for v in value]
        if isinstance(value, dict):
            return {k: text(v) for k, v in value.items()}
        if isinstance(value, str):
            for said in _sentences([value]):
                value = value.replace(said, sentence(said), 1)
        return value

    return {**letter, **{k: text(letter[k]) for k in (*_LETTER, "position") if k in letter}}


_NOT = re.compile(r"\b(?:not|no|never|neither|nor|without|unless|except)\b", re.IGNORECASE)


def with_known_marks(sheet: dict, prompt: str, question: str) -> dict:
    """Each decided sentence with the mark of its figure too, where the same decisions already prove that figure with another mark (23 Dec 2026: most "not
    confirmed" labels stood on a true value whose sentence cited only the rule that decides, while the sentence before it cited the value). No word changes,
    nothing is searched: the figure has to stand in that mark's own quotation, the name of a paper in its source, and the source has to speak of the same thing: the
    same number of days or millimetres of something else is no proof. The reply's figure check judges, unchanged."""
    from .answer import _without_printed_names, ground_numbers, polarity_conflict
    from .technical_query_complete import sentences_of
    from .technical_query_rule_fit import blocks_of
    from .technical_query_second_look import _MARK, _plain_words
    from .technical_query_source_fit import _terms

    blocks = blocks_of(prompt)
    last = max(blocks, default=0)
    texts = _strings({k: v for k, v in sheet.items() if k != "notes"})
    known = list(dict.fromkeys((int(m.group(1)), m.group(0)) for text in texts for m in _MARK.finditer(text) if int(m.group(1)) in blocks))

    def clean(text: str, quoted: tuple[int, str] | None = None) -> bool:
        """No figure of the sentence is missing from what it cites; of the added mark only the quotation counts, with its source's head line."""
        cited = [int(m.group(1)) for m in _MARK.finditer(text)]
        rows = [{"text": blocks.get(n, ""), "filename": blocks.get(n, "").split("\n", 1)[0]} for n in range(1, last + 1)]
        plain = _MARK.sub(lambda m: f"[S{m.group(1)}]", text)
        if quoted:
            n, mark = quoted
            plain = _without_printed_names(plain, [rows[k - 1] for k in [*cited, n] if 1 <= k <= last], question)
            rows[n - 1] = {**rows[n - 1], "text": mark}
            return not ground_numbers(f"{plain.rstrip(' .')} [S{n}].", rows)[1]
        return not ground_numbers(plain, rows)[1] or not ground_numbers(_without_printed_names(plain, [rows[k - 1] for k in cited if 1 <= k <= last], question), rows)[1]

    def same_subject(value: str, n: int, mark: str) -> bool:
        """Half of the words that name the subject of the sentence stand in the quoted sentence of the source, and neither says "not" where the other does not."""
        said = " ".join(_MARK.sub(" ", value).split())
        quote = _plain_words(_MARK.fullmatch(mark).group(2))
        there = " ".join(s for s in sentences_of(blocks[n]) if quote and quote in _plain_words(s)) or mark
        about = {w[:6] for w in _terms(said) if not re.search(r"\d", w)}
        carried = " ".join(_MARK.sub(" ", t) for t in texts if mark in t)  # a table's cell names no subject: the decided sentence that rests on it does
        theirs = {w[:6] for w in _terms(f"{there} {carried} {blocks[n].splitlines()[0]}")}
        return bool(about) and 2 * len(about & theirs) >= len(about) and bool(_NOT.search(said)) == bool(_NOT.search(there)) and polarity_conflict(said, there) is None

    def proved(value: object) -> object:
        if isinstance(value, dict):
            return {k: proved(v) for k, v in value.items()}
        if isinstance(value, list):
            return [proved(v) for v in value]
        if not isinstance(value, str) or not re.search(r"\d", _MARK.sub("", value)) or not _MARK.search(value) or clean(value):
            return value
        has = {int(m.group(1)) for m in _MARK.finditer(value)}
        mark = next((mark for n, mark in known if n not in has and same_subject(value, n, mark) and clean(value, (n, mark))), None)
        if mark is None:
            return value
        body = value.rstrip()
        stop = body[-1] if body[-1:] in ".;!?" else ""
        return f"{body[: len(body) - len(stop)].rstrip()} {mark}{stop}"

    keys = {"decision", "their_reasons", "conditions", "to_do", "to_submit"}
    return {**sheet, **{k: {**sheet[k], "text": proved(sheet[k].get("text"))} for k in ("conflict", "duty", "cost") if isinstance(sheet.get(k), dict) and sheet[k].get("text")},
            "requests": [{**r, **{k: proved(r[k]) for k in keys & r.keys()}} if isinstance(r, dict) else r for r in sheet.get("requests") or []]}


def not_decided(sheet: dict, question: str) -> list[str]:
    """The query's own numbered items that stand in no entry of the decisions, not even as background: nothing asked is ever lost on the way."""
    from .technical_query_items import items_of

    has = {n for r in sheet.get("requests") or [] if isinstance(r, dict) for n in (r.get("items") if isinstance(r.get("items"), list) else [])}
    return [f"{n}. {text}" for n, text in enumerate(items_of(question), start=1) if n not in has]


def _unmarked(text: object) -> str:
    """The words, with a source mark's own quotation as plain words."""
    from .technical_query_second_look import _MARK

    return _MARK.sub(lambda m: '"' + m.group(2).strip(' :"\u201c\u201d') + '"', str(text or ""))


def open_exceptions(sheet: dict, prompt: str) -> list[str]:
    """The exceptions of the clauses the decisions quote that nobody settled: said to be open, or in the quoted sentence of the source and passed over."""
    from .technical_query_complete import EXCEPTION, points_elsewhere, sentences_of, truly_not_held
    from .technical_query_rule_fit import _short, blocks_of
    from .technical_query_second_look import _plain_words

    told = [e for e in sheet.get("exceptions") or [] if isinstance(e, dict)]
    out = [f"{_short(e.get('clause'), 120)}: {_short(_unmarked(e.get('words')), 240)}" for e in told if e.get("here") not in ("does_not_change_it", "applies") and not (e.get("here") == "paper_not_held" and truly_not_held(e.get("paper")))]
    looked_at = [(n, q) for e in told for n, q in _proofs(str(e.get("words") or ""))]
    plain = [w for e in told if not _proofs(str(e.get("words") or "")) and len((w := _plain_words(str(e.get("words") or ""))).split()) > 2]
    blocks = blocks_of(prompt)
    rests_on = _strings([sheet.get("conflict"), sheet.get("duty"), [[r.get("decision"), r.get("conditions")] for r in _asked(sheet)]])
    for n, quote in dict.fromkeys(p for text in rests_on for p in _proofs(text)):
        for sentence in sentences_of(blocks.get(n, "")):
            said = _plain_words(sentence)
            found = EXCEPTION.search(sentence) if quote and quote in said else None
            if found and points_elsewhere(found.group(0)) and not any(n == m and (q in said or said in q) for m, q in looked_at) and not any(w in said for w in plain):
                out.append(_short(sentence, 300))
    return list(dict.fromkeys(out))


def numbered(sheet: dict) -> tuple[dict, list[Point]]:
    """(the decisions as the writer gets them, each with its id; the same as points). A decision without a sentence is never dropped: its answer stands for it."""
    points: list[Point] = []

    def put(ident: str, text: object, name: str = "", answer: object = None, holds: bool = False) -> str:
        said = str(text or "").strip() or (f"{name}: {str(answer).replace('_', ' ')}." if answer else f"{name}: not decided.")
        points.append(Point(ident, said, str(answer or "") if name else None, holds))
        return said

    conflict, duty, cost = (v if isinstance(v := sheet.get(k), dict) else {} for k in ("conflict", "duty", "cost"))
    listed: dict = {}
    if conflict and (conflict.get("asked") is not False or conflict.get("answer") not in (None, "none")):  # one nobody asked about, but found, is told
        listed["conflict"] = {"id": "C", "answer": conflict.get("answer"), "text": put("C", conflict.get("text"), "Conflict", conflict.get("answer"), True)}
    if str(duty.get("text") or "").strip() and duty.get("whose") != "no_duty_asked":
        listed["duty"] = {"id": "D", "whose": duty.get("whose"), "text": put("D", duty["text"])}
    if ((cost and (cost.get("needed") is not False or cost.get("answer") not in (None, "no_impact"))) or conflict.get("asked") is True):  # a conflict query always has its cost position
        listed["cost"] = {"id": "K", "answer": cost.get("answer"), "text": put("K", cost.get("text"), "Cost and schedule position", cost.get("answer"), True)}
    listed["requests"] = []
    for n, r in enumerate(_asked(sheet), start=1):
        entry = {"id": f"R{n}", "items": r.get("items") or [], "asks": r.get("asks"), "stance": r.get("stance"),
                 "decision": put(f"R{n}", r.get("decision"), str(r.get("asks") or "Request"), r.get("stance"), True)}  # fmt: skip
        for key, letter in (("their_reasons", "A"), ("conditions", "C"), ("to_do", "T"), ("to_submit", "S")):
            entry[key] = [{"id": f"R{n}.{letter}{k}", "text": put(f"R{n}.{letter}{k}", text, holds=key == "conditions")} for k, text in enumerate(_strings(r.get(key)), start=1)]
        listed["requests"].append(entry)
    listed["not_there"] = [{"id": f"N{k}", "text": put(f"N{k}", text)} for k, text in enumerate(_strings(sheet.get("not_there")), start=1)]
    return {**listed, "notes": _strings(sheet.get("notes"))}, points


def as_letter(points: list[Point]) -> str:
    """The decisions in the reply's own fields: what the rule check reads while the letter is being written."""

    def of(*kinds: str) -> list[str]:
        return [p.text for p in points if any(f".{kind}" in p.id for kind in kinds)]

    cost = next((p.text for p in points if p.id == "K"), "")
    rest = [p.text for p in points if p.id != "K" and p.text not in {*of("T", "S")}]
    return json.dumps({"evaluation": rest, "resolution": of("T"), "information_required": of("S"), "position": {"proposal": cost, "basis": ""} if cost else None}, ensure_ascii=False)


def _proofs(text: str) -> list[tuple[int, str]]:
    from .technical_query_second_look import _MARK, _WORD

    return [(int(m.group(1)), " ".join(_WORD.findall(m.group(2).casefold()))) for m in _MARK.finditer(text)]


def _carriers(letter: dict, carried: object) -> dict[str, tuple[list[str], str]]:
    """{id: (the sentences of the letter that the writer named for it and that really stand there, the answer it says they give)}."""
    from .technical_query_second_look import _plain_words, _sentences, letter_lines

    lines = [_plain_words(line) for line in letter_lines(letter)]
    sentences = [(s, _plain_words(s)) for s in _sentences(letter_lines(letter))]
    out: dict[str, tuple[list[str], str]] = {}
    for entry in carried if isinstance(carried, list) else []:
        if not isinstance(entry, dict):
            continue
        at: list[str] = []
        for told in map(_plain_words, _strings(entry.get("sentences"))):
            if told.strip() and any(told in line for line in lines):
                at += [s for s, said in sentences if said in told or (told in said and len(told.split()) > 3)]
        out[str(entry.get("id") or "").strip()] = (list(dict.fromkeys(at)), str(entry.get("answer") or ""))
    return out


#: The words that limit or turn round a sentence, and those that say when it holds: closed lists of English, not of any query. Each kind is looked for by
#: itself: "only after the test" that became "after the test" has lost its "only".
_LIMITS = tuple(frozenset(words.split()) for words in ("only unless except not no never cannot without until", "until before prior after once provided if when where subject"))


#: The same limit said the other way: "not less than", "not below", "at or above" are "at least"; "shall not exceed" is "at most".
_AT_LEAST = re.compile(r"\b(?:(?:no|not|never)[ ](?:be[ ])?(?:less|lower|smaller|shorter|thinner|earlier|below|under)(?:[ ]than)?|at[ ]least|at[ ]or[ ]above|(?:a[ ])?minimum(?:[ ]of)?)\b", re.IGNORECASE)
_AT_MOST = re.compile(r"\b(?:(?:no|not|never)[ ](?:be[ ])?(?:more|higher|greater|larger|longer|thicker|later|above|over)(?:[ ]than)?|(?:not|never)[ ]exceed(?:ing)?|at[ ]most|at[ ]or[ ]below|(?:a[ ])?maximum(?:[ ]of)?)\b", re.IGNORECASE)


def _loses_a_limit(point: str, letter: str) -> bool:
    from .technical_query_second_look import _plain_words

    def read(text: str) -> tuple[set[str], set[str]]:
        said = _plain_words(text)
        sides = {name for name, side in (("least", _AT_LEAST), ("most", _AT_MOST)) if side.search(said)}
        return set(_AT_MOST.sub(" ", _AT_LEAST.sub(" ", said)).split()), sides

    (decided, limits), (said, given) = read(point), read(letter)
    return bool(limits - given) or any(kind & decided and not kind & said for kind in _LIMITS)


def _says(point: Point, sentences: list[str], others: list[Point]) -> bool:
    """The sentences hold the point: one of its quotations, all its values, and, where they are named for other points too, a word only this one has."""
    from .technical_query_second_look import _plain_words, values

    whole = " ".join(sentences)
    if not sentences or values(point.text) - values(whole):
        return False
    own = _proofs(point.text)
    if own and not any(n == m and (quote in q or (q and q in quote)) for n, quote in own for m, q in _proofs(whole)):
        return False
    if point.holds and point.answer is None and _loses_a_limit(point.text, whole):
        return False  # the "only", "unless" or "not" of a condition is gone; a decision is compared by its answer
    if own and not any(quote == q for _n, quote in own for o in others for _m, q in _proofs(o.text)):
        return True  # its own quotation is in the sentence, and no other point of that sentence has it: said, in whatever words
    alone = {w for w in _plain_words(point.text).split() if len(w) > 3} - {w for o in others if o.text != point.text for w in _plain_words(o.text).split()}
    return not alone or bool(alone & set(_plain_words(whole).split()))


def compared(points: list[Point], letter: dict, carried: object) -> tuple[list[Point], list[Point]]:
    """(the points the letter does not say, the decisions it says another way). A decision is said the same way when the answer the writer gives for its sentences,
    the stance of the paragraph they stand in and their own "not" are those of the sheet."""
    from .answer import polarity_conflict
    from .technical_query_reply_format import stances_of
    from .technical_query_second_look import _plain, _sentences, _texts

    at, stances = _carriers(letter, carried), stances_of(letter)
    paragraphs = {n: set(_sentences([p])) for n, p in enumerate(_texts(letter, "evaluation"), start=1)}
    left, turned, used = [], [], set()
    for p in points:
        sentences, answer = at.get(p.id, ([], ""))
        if p.id == "K" and sentences and isinstance(letter.get("position"), dict):  # its mark may stand in the position's own basis
            sentences = [*sentences, *_texts(letter["position"], "basis")]
        same = [o for o in points if o.id != p.id and set(at.get(o.id, ([], ""))[0]) & set(sentences)]
        if not _says(p, sentences, same):
            left.append(p)
            continue
        here = {n for n, said in paragraphs.items() if said & set(sentences)}
        used |= here
        if p.answer is None:
            if (p.holds or ".A" in p.id) and polarity_conflict(_plain(" ".join(sentences)), _plain(p.text)):
                turned.append(p)
            continue
        stands = {stances[n]["stance"] if n in stances else "" for n in here} if p.id.startswith("R") else set()
        if answer != p.answer or stands - {p.answer} or polarity_conflict(_plain(" ".join(sentences)), _plain(p.text)):
            turned.append(p)
    known = {p.answer for p in points if p.id.startswith("R")}
    if any(n not in used and s["stance"] not in known for n, s in stances.items() if n in paragraphs):  # a paragraph nobody decided, with a stance nobody took
        turned += [p for p in points if p.id.startswith("R") and p not in left and p not in turned]
    return left, turned


def added(sheet: dict, letter: dict) -> list[str]:
    """The sentences of the letter with a source or a value that no decision has, and a cost position nobody decided or no contract words on cost prove."""
    from .technical_query_second_look import _sentences, _texts, letter_lines, values

    whole = " ".join(_strings({k: v for k, v in sheet.items() if k != "notes"}))  # a note is for the engineer, never decided for the letter
    known, there = {n for n, _q in _proofs(whole)}, values(whole)
    position = letter.get("position")
    cost = _texts(position, "proposal") if isinstance(position, dict) and not any(p.id == "K" for p in numbered(sheet)[1]) else []
    decided = any(technical_query_cost.states(s) for s in _sentences([whole]))  # the decisions hold a cost position: the letter's own check marks it when it is not proved
    return list(dict.fromkeys([*(s for s in _sentences(letter_lines(letter))
                                 if {n for n, _q in _proofs(s)} - known or values(s) - there or (not decided and technical_query_cost.unproved(s))), *cost]))


def most_words(sheet: dict) -> int:
    return ONE_REQUEST + NEXT_REQUEST * max(0, min(len(_asked(sheet)), 8) - 1)


def _letter_schema() -> dict:
    """The reply's own fields, and for each id the sentences that carry it."""
    from .technical_query_reply_format import SCHEMA, STANCES

    answers = [*STANCES, *(a for part in ("conflict", "cost") for a in SHEET["properties"][part]["properties"]["answer"]["enum"]), "point"]
    carried = {"type": "array", "items": {"type": "object", "required": ["id", "sentences", "answer"], "properties": {
        "id": {"type": "string"}, "sentences": _POINTS, "answer": {"type": "string", "enum": answers}}}}  # fmt: skip
    basis = {"type": "array", "items": {"type": "object", "required": ["paper", "source"], "properties": {"paper": {"type": "string"}, "source": {"type": "integer"}}}}
    return {**SCHEMA, "required": [*SCHEMA["required"], "carried"], "properties": {**SCHEMA["properties"], "basis": basis, "carried": carried}}


def _with_basis(letter: dict, points: list[Point]) -> dict:
    """Each deciding paper with the mark of the decision it proves, put there by code: written by hand it was often left out, and the line then stood as
    not confirmed (proof run, 23 Dec 2026)."""
    from .technical_query_second_look import _MARK

    marks: dict[int, str] = {}
    for p in points:
        for m in _MARK.finditer(p.text):
            marks.setdefault(int(m.group(1)), m.group(0))
    out = []
    for line in letter.get("basis") if isinstance(letter.get("basis"), list) else _strings(letter.get("basis")):
        if isinstance(line, dict):
            paper, source = str(line.get("paper") or "").strip(), line.get("source")
            mark = marks.get(source) if isinstance(source, int) else None
            line = paper if not mark or _MARK.search(paper) else f"{paper.rstrip(' .')} {mark}"
        if str(line).strip():
            out.append(str(line))
    return {**letter, "basis": out}


def _with_position(letter: dict) -> dict:
    """The cost position as the reply's object, also when it came as a plain sentence or under another name: it is never dropped."""
    position = letter.get("position")
    if isinstance(position, dict) and _strings(position.get("proposal")):
        return letter
    said = _strings({k: v for k, v in position.items() if k != "basis"} if isinstance(position, dict) else position)
    basis = " ".join(_strings(position.get("basis"))) if isinstance(position, dict) else ""
    return {**letter, "position": {"proposal": " ".join(said), "basis": basis} if said else None}


def _filled(done: _Try, carried: object) -> _Try:
    """The letter with each small point it did not say, in the decided words: a clause that is not there, a thing to do or to submit, an answer to the
    contractor's own reason. It takes the place of a sentence that was meant to say only this one, else it is added in its own field. A decision, a condition and
    the cost position are never put in by code. (23 Dec 2026: 7 of 11 letters were written a second time, up to 77 s, for one or two such points.)"""
    from .technical_query_second_look import _texts, marks_inside

    small = [p for p in done.left if re.match(r"N|R\d+\.[TSA]\d", p.id)]
    if not small:
        return done
    at = _carriers(done.letter, carried)
    small = [p._replace(text=p.text if re.search(r"[.!?]\**\s*(?:\[[^\]\n]*\]\s*)*$", p.text) else p.text.rstrip(" ;:,") + ".") for p in small]
    fields = {name: _texts(done.letter, name) for name in ("evaluation", "resolution", "information_required")}
    said = []
    for p in small:
        mine = at.get(p.id, ([], ""))[0]
        if any(set(mine) & set(sentences) for ident, (sentences, _a) in at.items() if ident != p.id):
            continue  # its sentence says another point too: only the writer can part them
        place = next(((name, n) for name, lines in fields.items() for n, line in enumerate(lines) if len(mine) == 1 and line.count(mine[0]) == 1), None)
        if mine and place is None:
            continue
        said.append(p)
        if place:
            name, n = place
            label = re.match(r"\W{0,3}Items?[ ][^:]{1,40}:[ ]", mine[0])  # which item it answers stays in front
            fields[name][n] = fields[name][n].replace(mine[0], (label.group(0) if label else "") + p.text)
        elif ".T" in p.id or ".S" in p.id:
            fields["resolution" if ".T" in p.id else "information_required"].append(p.text)
        else:  # beside the answer to its request, else at the end of the evaluation
            decided = at.get(p.id.split(".")[0], ([], ""))[0]
            n = next((n for n, line in enumerate(fields["evaluation"]) if any(d in line for d in decided)), -1)
            fields["evaluation"][n] = f"{fields['evaluation'][n]} {p.text}"
    ids = {p.id for p in said}
    return done._replace(letter=marks_inside({**done.letter, **{k: v for k, v in fields.items() if v}}), left=[p for p in done.left if p.id not in ids])


class _Try(NamedTuple):
    letter: dict
    left: list[Point]
    turned: list[Point]
    more: list[str]
    long: bool

    def faults(self) -> tuple[int, int, bool]:
        """How far it is from the decisions; a duty that is not said is noted, what is small is added by code (`_filled`), and neither alone
        costs one more request (7 letters were written again on 23 Dec 2026, one for a real loss)."""
        return sum(p.holds for p in self.left) + len(self.turned), sum(p.id[0] not in "DN" for p in self.left) + len(self.more), self.long

    def told(self, most: int) -> str:
        def part(head: str, lines: list[str]) -> str:
            return head + "".join(f"\n- {line}" for line in lines) if lines else ""

        return (f"\n\nYOUR LAST LETTER:\n{json.dumps(self.letter, ensure_ascii=False)}\n\nIt was not used. Return it again with only this set right:"
                + part("\nNot said in the sentences you named for it, with its mark and value:", [f"{p.id}: {p.text}" for p in self.left])
                + part("\nSaid another way than it was decided (its words, its answer or the stance of its paragraph):", [f"{p.id}: {p.answer}: {p.text}" for p in self.turned])
                + part("\nNot decided, leave out what no decision says:", self.more)
                + (f"\nIt is too long: at most {most} words." if self.long else ""))

    def notes(self) -> list[str]:
        from .technical_query_second_look import (
            UNPROVEN,
            _nothing_proven,
            _sentences,
            letter_lines,
            proves_nothing,
        )

        return [*(HELD + p.text for p in [*self.turned, *self.left] if p.holds),
                *(UNPROVEN + s for s in _nothing_proven(s for s in _sentences(letter_lines(self.letter)) if proves_nothing(s))),
                *(LEFT_OUT + p.text for p in self.left if not p.holds), *(ADDED + s for s in self.more)]  # fmt: skip


def _with_decided_cost(sheet: dict, letter: dict, carried: object) -> tuple[dict, object, list[str]]:
    """(the letter, its `carried`, what speaks of the cost apart from it). A cost position taken from a clause stands in the letter as it was decided, put by code
    before anything is compared: the hold on it knows this one sentence, a rewording could slip past it (two reviews, 24 Dec 2026), and another decision that the
    writer had put into the sentence it replaces is then seen to be missing."""
    cost = sheet.get("cost")
    if not isinstance(cost, dict) or not cost.get("by_clause"):
        return letter, carried, []
    own = [s for s in _carriers(letter, carried).get("K", ([], ""))[0]]
    put = letter["position"] if isinstance(letter.get("position"), dict) else {}
    letter = {**letter, "position": {"proposal": cost["text"], "basis": put.get("basis") or ""}}
    others = [c for c in carried if not (isinstance(c, dict) and c.get("id") == "K")] if isinstance(carried, list) else []
    elsewhere = {s for found, _answer in _carriers(letter, others).values() for s in found}  # decided under another id: not the cost's to report
    still = _carriers(letter, [{"id": "K", "sentences": own, "answer": cost.get("answer")}]).get("K", ([], ""))[0]
    return letter, [*others, {"id": "K", "sentences": [cost["text"]], "answer": cost.get("answer")}], [s for s in still if s != cost["text"] and s not in elsewhere and not technical_query_cost.states(s)]


def _letter(sheet: dict, points: list[Point], request: str, most: int, ask: Callable[..., str]) -> _Try | None:
    """The letter, sent back once with what code found; the better of the two. A second try that fails leaves the first one."""
    from .aim_review.prompts import parse_json
    from .technical_query_reply_format import KEYS
    from .technical_query_second_look import _texts, letter_lines, marks_inside, words

    best, refusal, schema = None, "", _letter_schema()
    for _attempt in range(2):
        try:
            got = parse_json(ask(WRITE, request + refusal, schema) or "", KEYS)
        except Exception as exc:
            if best is None:
                raise
            log.warning("technical query decide first: the second try did not finish (%s), the first letter is used", type(exc).__name__)
            break
        if not isinstance(got, dict) or not _texts(got, "evaluation"):
            refusal = refusal or "\n\nYour last answer was not the JSON object asked for."
            continue
        letter = marks_inside(_with_basis(_with_position({k: v for k, v in got.items() if k != "carried"}), points))
        letter, carried, apart = _with_decided_cost(sheet, letter, got.get("carried"))
        now = _filled(_Try(letter, *compared(points, letter, carried), [*added(sheet, letter), *apart], words(letter_lines(letter)) > most * FAR_TOO_LONG), carried)
        best = now if best is None or now.faults() <= best.faults() else best
        if not any(now.faults()):
            break
        refusal = now.told(most)
    return best


def written(question: str, prompt: str, ask: Callable[..., str], beside: Callable[[str], Callable[[str], str]] | None = None) -> str | None:
    """The reply's object, decided first and written from the decisions, as text; None when a step gave nothing that can be used (the reply is then
    written the old way). An app that did not answer in time is raised: the old way would only wait for it again. `prompt`: the reply's whole request
    with its sources. `beside`: begins the rule check on the decisions and gives what puts its findings into the letter."""
    from . import errors
    from .aim_review.prompts import parse_json
    from .answer import _PROPOSAL_RULE
    from .claude_host import HostTimeout
    from .technical_query_complete import PAPER_NOT_HELD, truly_not_held
    from .technical_query_items import items_of
    from .technical_query_second_look import _texts, letter_lines, words

    try:
        items = items_of(question)
        if items:  # the count that `items` and the check on it both use
            prompt += "\n\nTHE ITEMS OF THE QUERY, by the numbers for `items`:\n" + "\n".join(f"{n}. {text}" for n, text in enumerate(items, start=1))
        sheet = parse_json(ask(DECIDE + _PROPOSAL_RULE, prompt, SHEET) or "", SHEET_KEYS)
        if isinstance(sheet, dict) and (missed := not_decided(sheet, question)):  # once more, for a request no entry answers
            try:
                again = parse_json(ask(DECIDE + _PROPOSAL_RULE, prompt + MISSED + "\n".join(missed), SHEET) or "", SHEET_KEYS)
            except Exception as exc:  # noqa: BLE001 - logged by its kind (`errors.fell_back`): the first decisions stand, and what they miss holds approval
                again = errors.fell_back("technical_query_decide: the second try of the decisions did not finish; the first stands", exc, None)
            if isinstance(again, dict) and len(not_decided(again, question)) < len(missed):
                sheet = again
        if not isinstance(sheet, dict) or not any(isinstance(r, dict) and str(r.get("decision") or "").strip() for r in _asked(sheet)):
            log.warning("technical query decide first: no decision was given, the reply is written the old way")
            return None
        missing = [PAPER_NOT_HELD + str(e["paper"]).strip() for e in sheet.get("exceptions") or [] if isinstance(e, dict) and e.get("here") == "paper_not_held" and truly_not_held(e.get("paper"))]
        unsettled = [*(NOT_DECIDED + r for r in not_decided(sheet, question)), *(EXCEPTION_OPEN + e for e in open_exceptions(sheet, prompt))]
        sheet = with_known_marks(without_claims(needed_things(settled(kept_open(sheet), prompt))), prompt, question)
        listed, points = numbered(sheet)
        # never less room than the decisions themselves take: "say all of it" and "too long" had every letter written twice (23 Dec 2026)
        most = max(most_words(sheet), words([p.text for p in points]))
        request = f"THE QUERY:\n{question.strip()}\n\nTHE DECISIONS:\n{json.dumps(listed, ensure_ascii=False)}\n\nThe letter (evaluation, resolution, position, information_required) has at most {most} words."
        finish = beside(as_letter(points)) if beside else None
        done = _letter(sheet, points, request, most, ask)
        if done is None:
            return None
        asked = _asked(sheet)
        told = [BACKGROUND + str(r.get("asks") or "").strip() for r in sheet.get("requests") or [] if isinstance(r, dict) and r not in asked]
        applies = [EXCEPTION_APPLIES + str(e.get("text") or "").strip() for e in sheet.get("exceptions") or [] if isinstance(e, dict) and e.get("here") == "applies" and str(e.get("text") or "").strip()]
        notes = list(dict.fromkeys([*unsettled, *done.notes(), *_texts(done.letter, "notes"), *listed["notes"], *applies, *missing, *told]))
        log.warning("technical query decide first: %d request(s), %d point(s), letter %d of %d words, %d left out, %d turned, %d added", len(listed["requests"]), len(points),
                    words(letter_lines(done.letter)), most, len(done.left), len(done.turned), len(done.more))  # fmt: skip
        text = json.dumps({**_proof_only(done.letter), "notes": notes}, ensure_ascii=False)
        return finish(text) if finish else text
    except (HostTimeout, TimeoutError):
        raise
    except Exception as exc:  # noqa: BLE001 - the reply is written the old way; the kind of failure is logged
        return errors.fell_back("technical_query_decide: the reply was not decided first; it is written the old way", exc, None)
