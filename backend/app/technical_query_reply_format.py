"""A TECHNICAL QUERY REPLY FROM THE CONNECTED CLAUDE APP, AS NAMED FIELDS (#2294 review B, 16 Dec 2026).

The app answers in its own way: often a sentence before ("I have drafted the reply below."), the answer, and a line after ("Let me
know if you want changes."). Read as free text, those words reached the reply and its Word file; read as free text with a fence, a
reply in that form was refused as "evidence insufficient". Guessing which lines are chatter is never done.

At the source instead: on the app lane a query reply is ASKED for as ONE JSON object with named fields (`SCHEMA`), the answer is
decoded by the lane's own reader (`aim_review.prompts.parse_json`, the one every review step uses: the fenced block when there is
one, else the first object holding the step's keys), and ONLY the fields are taken. Code then writes the reply's headings and puts
COMPANY's position (when there is one) into the reply under the
resolution (`assemble`; owner, 16 Dec 2026). Text outside the object never reaches the draft. An answer with no such
object is a format failure (`Unreadable`), said as `WORDS`; it is never blamed on the evidence.

THE FRAME (`technical_query_direction`, 16 Dec 2026): a contractor's TQ / CFC to COMPANY is written under "Company evaluation /
Resolution / instruction / Basis" as before; another party's interface query under "Interface reply / Next steps / Basis". In both,
the information the asking party must give before a proposal can be judged (`information_required`) is a numbered list under
"Information required from <party>" (`info_heading`).

Only the app lane uses this. The Claude API and the local model (both behind the way-back switch) keep their free-text reply.
"""

from __future__ import annotations

import json
import re

#: Said when the app's answer holds no reply object (the person presses again; the line waits and tries again).
WORDS = "The Claude app's answer could not be read; press again."

#: The fields, each as the reply rules ask for its content (citations such as [S1] and exact quotes inside the strings).
SCHEMA = {
    "type": "object",
    "required": ["evaluation", "resolution", "basis"],
    "properties": {
        "evaluation": {"type": "array", "items": {"type": "string"},
                       "description": "The Company evaluation, one paragraph per DIFFERENT answer (one paragraph for all the "
                                      "items one answer settles, naming them: 'Items 1 to 3, 5 and 6 \u2013 ...'): its heading sentence "
                                      "('<subject> \u2013 <standing>.'), COMPANY's position in one sentence, then the one "
                                      "clause that decides it. What the contractor shall do stands in "
                                      "the resolution only. A 'Numbers compared: ...' line is an item of its own. Usually 40 to 80 words in all when "
                                      "one decision answers the query; every condition, limit and responsibility stays."},
        "resolution": {"type": "array", "items": {"type": "string"},
                       "description": "Resolution / instruction: what the contractor shall do next, one to four short lines, each action once, with every "
                                      "limit it has, never the evaluation said again "
                                      "(an interface reply: the next steps between the two parties, never an instruction to our "
                                      "own contractor about the other party's proposal)."},
        "next_step": {"type": ["string", "null"],
                      "description": "The 'Next step: ...' line, only for a step that neither the resolution nor the information list "
                                     "already asks for; else null."},
        "basis": {"type": "array", "items": {"type": "string"},
                  "description": "Basis: the one to five sources that decide the reply, most important first, each with its "
                                 "citation: the document and the clause only, no explanation and no reason "
                                 "said again; never a source that only gives background."},
        "position": {"type": ["object", "null"],
                     "properties": {"proposal": {"type": "string"}, "basis": {"type": "string"}},
                     "description": "Always for a conflict query (CFC), whose form asks for the cost and schedule impact, unless "
                                    "the reply above already states it; otherwise only when the contractor raises a concession, "
                                    "deviation, waiver, extra cost or time, or a change: COMPANY's position on it as one or two sentences of the reply (code puts them IN the "
                                    "reply, under the resolution) and the clause it rests on with its citation; else null."},
        "information_required": {"type": "array", "items": {"type": "string"},
                                 "description": "The information the ASKING PARTY must give before a proposal, deviation or "
                                                "relocation can be judged: one request per item, each a question or a request "
                                                "for a document or value (never a verdict), from what the query's own "
                                                "attachments show and general engineering knowledge; [] when nothing is needed. At most three, "
                                                "and only what the decision cannot be made without."},
        "notes": {"type": "array", "items": {"type": "string"},
                  "description": "Notes for COMPANY's own engineer, never sent to the contractor: whatever helps the engineer check the reply but the "
                                 "contractor does not need to act on: further clauses that agree, background, second reasons, what was not seen "
                                 "or not found, earlier replies that point the same way, a difference between two copies of one document that COMPANY itself holds. One short line each with its citation; [] when none. "
                                 "Never a decision, a condition, a limit or an instruction: those stand in the reply."},
        "stances": {"type": "array",
                    "items": {"type": "object", "required": ["paragraph", "stance", "sources"],
                              "properties": {"paragraph": {"type": "integer", "description": "1-based index into evaluation."},
                                             "stance": {"type": "string", "enum": None},
                                             "sources": {"type": "array", "items": {"type": "integer"},
                                                         "description": "The n of each [Sn] the stance rests on, as cited IN "
                                                                        "that paragraph; [] when none."}}},
                    "description": "One entry for EVERY evaluation paragraph (a 'Numbers compared' line excepted): the stance it "
                                   "takes on that item and the sources it rests on. confirmed / confirmed_with_condition only "
                                   "with a cited source that allows it."},
    },
}
#: The stance each answered item takes (#2306 review A, round 2: a word list over the AI's wording leaks every round, so the AI SAYS
#: its stance per item and code holds a confirmation that rests on no cited source).
STANCES = ("confirmed", "confirmed_with_condition", "not_yet_confirmed", "not_accepted", "information_only")
ACCEPTING = frozenset({"confirmed", "confirmed_with_condition"})
#: How accepting each stance is (higher: more), to settle two stances given for one paragraph.
_RANK = {"not_accepted": 0, "not_yet_confirmed": 1, "information_only": 2, "confirmed_with_condition": 3, "confirmed": 4}
SCHEMA["properties"]["stances"]["items"]["properties"]["stance"]["enum"] = list(STANCES)
SCHEMA["required"].append("stances")
#: The keys the reader looks for (the original three: an answer without `stances` is still read, and its items are held).
KEYS = frozenset({"evaluation", "resolution", "basis"})

#: Told to the app with the schema: the content rules stay the reply rules above; code writes the headings and marker lines.
INSTRUCTION = (
    "\n\nREPLY FIELDS: give the reply as the JSON object below, nothing else. Write each field's content exactly as the rules above "
    "ask (its citations, exact quotes and 'AI recommendation, to be checked:' openings included), but do NOT write the bold "
    "headings yourself: code adds them from the fields, and keeps every citation and check beside the letter, not in it. "
    "In `stances`, give EVERY evaluation paragraph its stance (confirmed, confirmed_with_condition, not_yet_confirmed, not_accepted "
    "or information_only) and the [Sn] it rests on: a confirmation with no cited source is held for the engineer."
)
#: HOW EACH ITEM READS (owner, 17 Dec 2026: "hard to read for a manager and not senior-engineer writing"). Told to the app with the
#: fields; the [Sn] citation, quote and stance rules above are unchanged. The letter view puts an item's heading sentence on its own
#: line (`technical_query_letter.item_heading`) and labels a quote that stops short (`technical_query_letter.quote_cut_short`).
WRITING = (
    "\n\nHOW LONG: as COMPANY's own signed replies, one to five sentences for the whole request when one decision answers it. Write "
    "one paragraph for all the items one answer settles ('Items 1 to 3 \u2013 not accepted.', with its [Sn] citation), never the same "
    "answer item by item. ITEM NUMBERS ARE THE CONTRACTOR'S OWN: name each item by the number its form gives it, as the query's own material "
    "shows. The query text you are given is put together by code: it can hold one request twice, cut short or under another number, or a "
    "field name or a sub-line of the form as an item. Answer each request once, and where the numbers differ the form's count. When the "
    "form numbers nothing, name each item by its subject, without a number. Group items only when the same decision AND the same source settle every one of them. In an interface reply, "
    "name every item number and its standing.\n"
    "COMPLETE FIRST, THEN SHORT. The reply is complete when it has: (1) for every request, COMPANY's decision; in a conflict query, the "
    "words 'There is no conflict' or 'There is a conflict' and between which documents (when a compared document or the reported difference "
    "was not seen: still the contract's rule that decides the point in either case, and only the fact itself left open, with what to submit), and where there is "
    "none, never a request to submit, report, pursue or resolve one, nothing about when or whether it was reported in time, and still the plain cost and schedule position; (2) every condition and limit on the decision; "
    "(3) whether the contractor's understanding is right, and when it is not, what the scope really covers in full (every stream, area, "
    "item or list the contract names, never only the one asked about); (4) who does what, for each thing asked about: whose responsibility the selection, the definition, the design, the check or "
    "the validation is under the contract, and what the contractor has to verify again itself (when the contract leaves a choice, such as a material or a type, to an assessment by the contractor or the licensor that is not in hand, neither accept nor refuse it: say who assesses what and ask for that assessment), and the contract's own route or plan for it, by name; "
    "and every document among the sources that already gives what is asked for (a list, a summary, a datasheet), by its number and what it gives, and which of its own documents the contractor has to revise, when a source says so; (5) the cost and schedule position; "
    "(6) any cited clause that is not found, any document the query or the deciding clause names that the look-through or a code check "
    "SAYS is not held (by its number, and who shall follow or submit it), and what is still needed. Never say yourself that a document or "
    "an answer is not held or not found: you see only a part of what is held. Never write that the contract states no pressure, temperature or other value before you have looked for it, by its unit, in every source you were given. Check these six before you answer. Then go once through EVERY source you were given that speaks of the thing asked about: a requirement, a limit, an earlier COMPANY answer or an assessment in it that decides, limits or conditions a request belongs in the reply, with its number; leave out only what changes nothing for the contractor. When the source of an answer gives several values, one for each "
    "kind of equipment or condition, every one that bears on the request stands in the letter with its equipment or condition, never only one of them. "
    "When an answer COMPANY gave to a bidder decides a request, its number stands beside that decision in the letter. What you add this way goes INTO the sentence it limits, or into ONE short sentence for all of it: never a sentence for each source. An answer COMPANY gave about ONE named item does not change its general answer for every other item: use it outside that item only when it says so. Say 'not accepted' only of something the contractor proposes or claims and COMPANY refuses: when COMPANY only tells the contractor what to do, give the instruction. Never promise that COMPANY will issue a document, a list or data unless a source says so: name the one that already exists. Then move everything else into `notes`: "
    "background, second reasons, clauses that only agree, what was not seen or not found when no decision hangs on it. Say nothing twice. COMPANY's signed replies are 20 to 130 words; "
    "aim for that, and go over it only when the six points need it. THE SHAPE: the evaluation has at most TWO sentences for each different decision, the resolution at most FOUR short lines, the information list at most THREE. What does not fit is either joined to the sentence it limits or is a note: `notes` is read by COMPANY's engineer beside the letter, so nothing useful is lost there, and the letter stays what the contractor must know. Before you answer, read each sentence of the letter and ask: would the contractor do anything differently without it? If not, it is a note. A decision, a condition, a limit, a value to be met, a document to be used or revised is never only in a note. The resolution never says the evaluation again, and `position` is "
    "null when the evaluation or resolution already states the cost and schedule position. Ask only for information the decision cannot "
    "be made without.\n"
    "\nHOW EACH EVALUATION PARAGRAPH READS (a senior engineer's letter a manager understands at the first "
    "reading):\n"
    "- Write for a busy manager who is not a specialist: everyday words, the decision and the main reason. "
    "Name a tag, line or drawing number only when the contractor needs it to act. Never explain how the sources were searched.\n"
    "- When there is only ONE decision, write no heading sentence: start with the decision itself. When requests need different "
    "decisions, open each item with its heading sentence: '<subject in a few words> \u2013 <standing in one to four words>.' (for example "
    "'Free height \u2013 not accepted.'), carrying the same [Sn] citation as the position it states.\n"
    "- Then the answer first: ONE sentence stating COMPANY's position.\n"
    "- Then at most one supporting sentence, resting on the ONE clause that decides the point with its [Sn] citation: a second only for a "
    "second condition. A clause that only agrees is a note.\n"
    "- SAY EACH THING ONCE, IN ITS OWN PLACE: the decision, its conditions and its reason in the evaluation; the next steps in the "
    "resolution, not in the evaluation too; a document or value needed BEFORE the decision can be made in the information list, not in the "
    "resolution or the next step too. A condition always stays in the sentence of the decision it limits ('accepted, provided that ...'), also "
    "when it is an action. Nothing is left out by this: every action, limit and request still stands in its place.\n"
    "- EACH SENTENCE SAYS IT ALL WITHOUT ITS QUOTE: put the clause's requirement, with its value and every condition or exception, in the "
    "sentence itself, in plain words that keep the clause's own key words, and quote in its [Sn] citation only the shortest exact words that "
    "prove it: at least three words, whole phrases, always with the clause's own 'shall', 'not', 'no', 'only', 'unless' or 'except' and with "
    "the condition or exception when it has one. Keep the clause's own direction: 'shall not be used unless COMPANY approves', never turned into 'may be used when COMPANY "
    "approves'. A sentence that states two requirements carries a quote for each. The reader then reads each thing once, not once in your words and again in the clause's.\n"
    "- In the [Sn] citation of a heading sentence quote only the few words that decide it (at least three), with their value or condition.\n"
    "- Items that need no decision ('noted', 'for information') share ONE sentence that names them.\n"
    "- No sentence longer than 22 words. No semicolons: write two sentences instead (the 'Numbers compared' line keeps its own "
    "form).\n"
    "- QUOTES IN THE SENTENCE ITSELF: only when the exact wording is what is in dispute: the operative words, introduced with a "
    "colon (Clause 5.3 states: \"...\"). Never stop a quote in the middle of a phrase or on a word such as 'the', 'of', 'to' or "
    "'before'. Prefer a paraphrase with the clause number to a long quote. A heading sentence has no quote but the one inside its "
    "[Sn] citation."
)
#: Two whole replies in the wanted length, on invented matters: they show the FORM only (scores of 22 Dec 2026: the rules above alone gave
#: letters of 230 to 800 words). Neither names a route or a position that a real query asks for; both pass the checks of a reply
#: (`tests/test_tq_reply_examples.py`).
EXAMPLE_REPLIES: tuple[dict, ...] = (
    {
        "evaluation": [
            'COMPANY does not accept the shorter stair width, because every stair shall be at least 900 mm wide [S2 "every stair shall be '
            'at least 900 mm wide"]. The layout of the stairs is by the contractor [S4 "the layout of stairs is by CONTRACTOR"].'
        ],
        "resolution": ['Revise the stair drawing to at least 900 mm and submit it for review [S2 "every stair shall be at least 900 mm wide"].'],
        "next_step": None,
        "basis": ['Building Specification, clause 4.1 [S2 "every stair shall be at least 900 mm wide"]',
                  'Contract, clause 12.3 [S4 "the layout of stairs is by CONTRACTOR"]'],
        "position": {"proposal": 'Corrections of drawings are at the contractor\'s own cost and time, with no impact to COMPANY '
                                 '[S5 "corrections of drawings are at CONTRACTOR cost and time"].',
                     "basis": 'Contract, clause 20.1 [S5 "corrections of drawings are at CONTRACTOR cost and time"]'},
        "information_required": [],
        "stances": [{"paragraph": 1, "stance": "not_accepted", "sources": [2, 4]}],
    },
    {
        "evaluation": [
            'Items 1 and 2 \u2013 accepted [S1 "wall and door colours shall follow table 3"]. The proposed wall and door colours follow table 3 '
            'of the Painting Specification [S1 "wall and door colours shall follow table 3"].',
            'Item 3 \u2013 not yet confirmed [S1 "the roof colour is given in Sheet PX-7"]. The roof colour is given in Sheet PX-7 '
            '[S1 "the roof colour is given in Sheet PX-7"]. The proposal does not include that sheet.',
        ],
        "resolution": ["Proceed with the wall and door colours as proposed."],
        "next_step": None,
        "basis": ['Painting Specification, section 6 [S1 "wall and door colours shall follow table 3"]'],
        "position": None,
        "notes": ['The door sizes are not part of this request and were not compared.'],
        "information_required": ["Submit the named sheet with the proposed roof colour."],
        "stances": [{"paragraph": 1, "stance": "confirmed", "sources": [1]}, {"paragraph": 2, "stance": "not_yet_confirmed", "sources": [1]}],
    },
)  # fmt: skip
#: Told for a contractor's query only: an interface reply never rules, instructs or states a cost position as these do (`answer._call_model`).
EXAMPLES = (
    "\n\nTWO EXAMPLES OF THE FORM (invented matters and clauses; copy their length and plainness, never their content or position):\n"
    + "\n".join(json.dumps(example, ensure_ascii=False) for example in EXAMPLE_REPLIES)
)
INSTRUCTION += WRITING


def instruction(direction: dict | None) -> str:
    """What the app is told with the fields; the examples only for a contractor's query."""
    from . import technical_query_direction as D

    return INSTRUCTION if D.is_interface(direction) else INSTRUCTION + EXAMPLES


class Unreadable(Exception):
    """The app's answer holds no reply object with the named fields."""


#: A list mark the app may have written itself ("1.", "2)", "- "): code numbers the list. Bounded, anchored.
_LIST_PREFIX = re.compile(r"^[ \t]{0,8}(?:[-*•][ \t]{1,8}|\(?\d{1,3}[.)][ \t]{1,8})")

#: The same for a note, however many marks it opens with ("- - Clause 4 agrees").
_NOTE_PREFIX = re.compile(r"^(?:[-*•–—]{1,3}[ \t]{1,8}){0,4}(?:\(?\d{1,3}[.)][ \t]{1,8})?")

#: The headings of each frame (`technical_query_direction`): COMPANY's ruling on its contractor's query, or the receiving side's reply
#: to another party's interface query (no "instruction": the other party is not our contractor).
HEADINGS = {
    "contractor": ("**Company evaluation**", "**Resolution / instruction**", "**Basis**"),
    "interface": ("**Interface reply**", "**Next steps**", "**Basis**"),
}


#: The last section of the stored reply: for COMPANY's engineer, never in the letter, the contractor's form or an e-mail.
NOTES_HEADING = "**Notes for the engineer (not sent)**"


_NOTES_LINE = re.compile(r"^[ \t>#*_\-\u2022]{0,12}Notes for the engineer[ \t*_:.]{0,8}(?:\([^()]{0,40}\)[ \t\r*_:.]{0,8})?$", re.IGNORECASE)
_NOTE = re.compile(r"^[ \t]{0,8}(?:[-*\u2022][ \t]|\(Evidence for this part)")


def notes_span(lines: list[str]) -> tuple[int, int]:
    """(first, after the last) line of the notes section of a stored reply, however its heading was edited; (n, n) when there is none. It
    is the heading and the bullets under it: a paragraph an engineer adds after them belongs to the letter."""
    first = next((i for i, line in enumerate(lines) if _NOTES_LINE.match(line)), len(lines))
    end = first
    for i in range(first + 1, len(lines)):
        if _NOTE.match(lines[i]):
            end = i
        elif lines[i].strip():
            break
    return first, min(end + 1, len(lines)) if first < len(lines) else first


#: Said once under the notes, in place of the same label on each of them (17 of a reply's 26 labels stood there, count of 23 Dec 2026).
NOTES_ARE_THE_AIS = "- The AI's own remarks to check: a note that names no source has none."


def plain_notes(answer: str) -> str:
    """The reply with "no source given" said once for its notes, never on each: a note is not sent, and proves nothing to the contractor. The letter and
    every other label (a false quote, a decision not proven) stay as they are."""
    from .answer import QUERY_NO_SOURCE_LABEL

    lines = answer.split("\n")
    first, end = notes_span(lines)
    notes = lines[first:end]
    if not any(QUERY_NO_SOURCE_LABEL in x for x in notes):
        return answer
    plain = [x.replace(f" {QUERY_NO_SOURCE_LABEL}", "").replace(QUERY_NO_SOURCE_LABEL, "") for x in notes]
    plain = [x for x, was in zip(plain, notes, strict=True) if x == was or x.strip(" \t\r-*\u2022")]  # a note that was only the label
    return "\n".join([*lines[:first], *plain, *([] if NOTES_ARE_THE_AIS in notes else [NOTES_ARE_THE_AIS]), *lines[end:]])


def letter_part(answer: str | None) -> str:
    """A stored reply without the notes for COMPANY's engineer: what the contractor is told, and nothing else."""
    lines = str(answer or "").replace("\r", "").split("\n")
    first, end = notes_span(lines)
    return str(answer or "") if first == end else "\n".join([*lines[:first], *lines[end:]]).strip()


def info_heading(party: str) -> str:
    """The heading of the information-required list (`technical_query_direction.INFO_HEAD` finds it)."""
    return f"**Information required from {party}**"


def _lines(value) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [_whole_quotes(str(v).strip()) for v in value if isinstance(v, (str, int, float)) and str(v).strip()]


#: A source mark whose quoted words hold quotation marks themselves: the first inner one ended the quote, the mark was not read as one, and its
#: words were printed behind the sentence (scored on 23 Dec 2026).
_QUOTING_MARK = re.compile(r"(\[[ \t]{0,3}S\d{1,3}[ \t]{0,3}[:,]?[ \t]{0,3}[\"\u201c])([^\[\]\n]{1,900})([\"\u201d][ \t]{0,3}\])")
_BRACKETED = re.compile(r"\[[^\[\]\n]{0,80}\]")
_BRACKET_IN_MARK = re.compile(r"(\[[ \t]{0,3}S\d{1,3}[ \t]{0,3}[:,]?[ \t]{0,3}[\"\u201c])((?:[^\[\]\n\"\u201c\u201d]{0,900}\[(?!S\d)[^\[\]\n]{0,80}\]){1,6}[^\[\]\n\"\u201c\u201d]{0,900})([\"\u201d][ \t]{0,3}\])")
_TWO_QUOTES = re.compile(r"[\"\u201d][ \t]{0,3}(?:[,;&/]|and|or|\.{3}|\u2026)[ \t]{0,3}[\"\u201c]")


def _whole_quotes(text: str) -> str:
    from .model_evidence import INNER_QUOTE

    def whole(m: re.Match) -> str:
        inside = m.group(2)
        return m.group(0) if _TWO_QUOTES.search(inside) else m.group(1) + re.sub("[\"\u201c\u201d]", INNER_QUOTE, inside) + m.group(3)

    if "[" not in text:
        return text
    # square brackets inside the quoted words ("at 90 [194] degrees") cut the mark in the middle: they are left out as a gap (23 Dec 2026)
    text = _BRACKET_IN_MARK.sub(lambda m: m.group(1) + _BRACKETED.sub("\u2026", m.group(2)) + m.group(3), text)
    return _QUOTING_MARK.sub(whole, text)


_CITE = re.compile(r"\[S(\d{1,3})\b")
_ITEM_PREFIX = re.compile(r"^[ \t>\-•]{0,8}(?:\(?\d{1,3}[.)][ \t]{1,4})?")
_NUMBERS_LINE = re.compile(r"^[ \t>*_\-•]{0,8}Numbers compared:", re.IGNORECASE)
#: A request or question to the asking party (an interface reply may ask without a source): ends with "?", opens with a request word,
#: or says something "is requested / is required". Anchored or bounded; read once on any run.
_REQUEST = re.compile(
    r"\?[ \t*_)\]]{0,8}$|^[ \t>*\-•\d.)]{0,12}(?:please|kindly|provide|submit|send|share|advise|clarify|confirm[ \t]{1,3}whether)\b"
    r"|\b(?:is|are)[ \t]{1,3}(?:requested|required)\b",
    re.IGNORECASE,
)


def stances_of(obj: dict) -> dict[int, dict]:
    """{evaluation paragraph number (1-based): {"stance", "sources"}} from the answer's `stances`; an entry with an unknown stance or
    paragraph is left out (its paragraph then has no stance: held as a confirmation with no source)."""
    out: dict[int, dict] = {}
    for entry in obj.get("stances") or [] if isinstance(obj.get("stances"), list) else []:
        if not isinstance(entry, dict):
            continue
        stance = str(entry.get("stance") or "").strip().lower()
        try:
            n = int(entry.get("paragraph"))
        except (TypeError, ValueError):
            continue
        if stance not in STANCES or n < 1:
            continue
        sources = {int(s) for s in entry.get("sources") or [] if isinstance(s, int) or (isinstance(s, str) and s.strip().isdigit())}
        # two stances for one paragraph: the MOST accepting one applies, never the last one written (#2306 review A, round 3)
        if n in out and _RANK[out[n]["stance"]] >= _RANK[stance]:
            continue
        out[n] = {"stance": stance, "sources": sources}
    return out


#: A section line with no stance of its own (interface frame): held by the interface rule alone.
_INFO_ONLY = {"stance": "information_only", "sources": set()}


def held_paragraph(para: str, stance: dict | None, interface: bool) -> str:
    """The paragraph with the position label added after each sentence code HOLDS (the words never change):
      * a stance of confirmed / confirmed_with_condition, or NO stance: each sentence that does not ITSELF cite one of the sources
        the stance names (judged per sentence: a sibling sentence's citation never covers it; a sentence that does faces the quote
        check like any other);
      * in the interface frame, also every sentence with no citation that is not a request or a question.
    Code cannot judge whether a cited clause actually ALLOWS the change (a real quote from a clause that does not allow it still
    counts as support): that rests on the prompt and the engineer."""
    from .answer import (
        QUERY_POSITION_LABEL,
        _segments,
        _with_query_label,
        structure_line,
    )
    from .technical_query_letter import heading_accepts

    if _NUMBERS_LINE.match(para):
        return para
    rests_on = (stance or {}).get("sources") or set()
    accepting = stance is None or stance["stance"] in ACCEPTING
    lines = []
    for whole in para.split("\n"):
        prefix = _ITEM_PREFIX.match(whole).group(0)  # "2. " stays the line's number, never a sentence of its own
        line = whole[len(prefix):]
        pieces = [prefix.rstrip()] if prefix.strip() else []
        for seg in _segments(line) if line.strip() else [line]:
            words = bool(re.search(r"\w", seg)) and not structure_line(seg)
            cites = {int(n) for n in _CITE.findall(seg)}
            hold = words and ((accepting and not cites & rests_on) or (interface and not cites and not _REQUEST.search(seg))
                              # an item heading that ACCEPTS ("<subject> - accepted.") states a position: with no citation it is
                              # held whatever stance the item was given (the most accepting reading wins; #2310 review A)
                              or (not cites and heading_accepts(seg)))
            pieces.append(_with_query_label(seg, QUERY_POSITION_LABEL) if hold else seg)
        lines.append(" ".join(p for p in pieces if p))
    return "\n".join(lines)


def _bullet(line: str) -> str:
    return line if line.lstrip().startswith(("- ", "* ", "• ")) else f"- {line}"


_SOURCE_MARKS = re.compile(r"[ \t]{0,3}\[S\d{1,3}[^\[\]\n]{0,1200}\]")


def _each_once(basis: list[str]) -> list[str]:
    """The Basis with each source named once: a second line that names the same source with another quote gives its mark to the first (label count of
    23 Dec 2026: with the quotes not printed, four letters named one clause twice). No mark and no word is lost."""
    out: dict[str, str] = {}
    for line in basis:
        name = " ".join(_SOURCE_MARKS.sub(" ", line).split()).strip(" .;").casefold()
        first = out.get(name) if name else None
        if first is None:
            out[name or line] = line
            continue
        new = [m.group(0).strip() for m in _SOURCE_MARKS.finditer(line) if m.group(0).strip() not in first]
        new = [m for m in new if '"' in m or "\u201c" in m or f"{m[:-1]} " not in first]  # a bare mark of a source already marked there adds nothing
        if new:
            end = "." if first.rstrip().endswith(".") else ""
            out[name] = f"{first.rstrip().rstrip('.') if end else first.rstrip()} {' '.join(new)}{end}"
    return list(out.values())


def assemble(text: str, direction: dict | None = None) -> str:
    """The reply written from the fields of the app's answer object, under the headings of the query's frame (`direction`, from
    `technical_query_direction`; None: the contractor frame). The information the asking party must give is a numbered list under
    its own heading (the clean letter shows it as such). Raises `Unreadable` when there is no object, or it has no evaluation."""
    from . import technical_query_direction as D
    from .aim_review.prompts import parse_json
    from .technical_query_cost import open_beside

    obj = parse_json(text or "", KEYS)
    if not isinstance(obj, dict):
        raise Unreadable("no reply object")
    evaluation = _lines(obj.get("evaluation"))
    if not evaluation:
        raise Unreadable("no evaluation")
    interface = D.is_interface(direction)
    head_eval, head_res, head_basis = HEADINGS["interface" if interface else "contractor"]
    # each item's stance, as the AI states it: a confirmation (or no stance) resting on no cited source is HELD (`held_paragraph`)
    stances = stances_of(obj)
    evaluation = [held_paragraph(para, stances.get(n), interface) for n, para in enumerate(evaluation, start=1)]
    out = [head_eval, *(p for para in evaluation for p in (para, ""))]
    # COMPANY's position on cost, schedule or a concession is part of the REPLY, under the resolution (owner, 16 Dec 2026: it appeared
    # only beside the reply as a proposal); what it rests on joins the basis. Code never writes it: these are the AI's own sentences,
    # checked like every other sentence (an unsourced one is labelled and highlighted, `technical_query_letter`)
    position = obj.get("position")
    proposal, why = ([], [])
    if isinstance(position, dict):
        proposal, why = _lines(position.get("proposal")), _lines(position.get("basis"))
    resolution = _lines(obj.get("resolution"))
    step = _lines(obj.get("next_step"))
    if interface:  # an interface reply: every uncited statement of EVERY section is held, not only the evaluation (#2306 review A r3)
        resolution, step, proposal = ([held_paragraph(x, _INFO_ONLY, True) for x in part] for part in (resolution, step, proposal))
    if resolution or step or proposal:
        out += [head_res, *(_bullet(r) for r in resolution), *proposal]
        out = open_beside(out)
        out += [s if s.lower().startswith("next step:") else f"Next step: {s}" for s in step]
        out.append("")
    # the information the asking party must give before its proposal can be judged: requests, never verdicts; numbered by code
    info = [i for i in (_LIST_PREFIX.sub("", line, count=1).strip() for line in _lines(obj.get("information_required"))) if i]
    if info:
        out += [info_heading(D.party_words(direction) if interface else "the contractor"),
                *(f"{n}. {i}" for n, i in enumerate(info, start=1)), ""]
    basis = _lines(obj.get("basis")) + ([w[len("basis:"):].strip() if w.lower().startswith("basis:") else w for w in why] if proposal else [])
    basis = _each_once(basis)
    if basis:
        out += [head_basis, *(_bullet(b) for b in basis), ""]
    notes = [_NOTE_PREFIX.sub("", " ".join(x.split()), count=1) for x in _lines(obj.get("notes"))]
    if interface:
        notes = [held_paragraph(x, _INFO_ONLY, True) for x in notes]
    if notes:  # checked like every sentence, shown to the engineer beside the letter, never in it (`technical_query_letter.split`)
        out += [NOTES_HEADING, *(_bullet(x) for x in notes), ""]
    return "\n".join(out).strip()
