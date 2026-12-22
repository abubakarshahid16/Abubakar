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
                                      "('<subject> \u2013 <standing>.'), COMPANY's position in one sentence, at most two "
                                      "supporting sentences each citing one clause, then the contractor's action in one "
                                      "sentence. A 'Numbers compared: ...' line is an item of its own."},
        "resolution": {"type": "array", "items": {"type": "string"},
                       "description": "Resolution / instruction: what the contractor shall do next, one to four short lines, never the "
                                      "evaluation said again "
                                      "(an interface reply: the next steps between the two parties, never an instruction to our "
                                      "own contractor about the other party's proposal)."},
        "next_step": {"type": ["string", "null"],
                      "description": "The 'Next step: ...' line when a value or document is missing, else null."},
        "basis": {"type": "array", "items": {"type": "string"},
                  "description": "Basis: the one to five sources that decide the reply, most important first, each with its "
                                 "citation; never a source that only gives background."},
        "position": {"type": ["object", "null"],
                     "properties": {"proposal": {"type": "string"}, "basis": {"type": "string"}},
                     "description": "Only when the contractor raises a concession, deviation, waiver, extra cost or time, or a "
                                    "change: COMPANY's position on it as one or two sentences of the reply (code puts them IN the "
                                    "reply, under the resolution) and the clause it rests on with its citation; else null."},
        "information_required": {"type": "array", "items": {"type": "string"},
                                 "description": "The information the ASKING PARTY must give before a proposal, deviation or "
                                                "relocation can be judged: one request per item, each a question or a request "
                                                "for a document or value (never a verdict), from what the query's own "
                                                "attachments show and general engineering knowledge; [] when nothing is needed."},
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
    "answer item by item. Group items only when the same decision AND the same source settle every one of them. In an interface reply, "
    "name every item number and its standing.\n"
    "AIM FOR: one or two evaluation paragraphs, and evaluation and resolution together under 90 words (about 150 when several "
    "requests need different decisions). The resolution never says the evaluation again, and `position` is null when the evaluation "
    "or resolution already states the cost and schedule position. Ask only for information the decision cannot be made without. Before "
    "you answer, take out background the reader does not need. These aims never leave out a request's answer, whether there is a "
    "conflict, a needed cost position, a clause that is not found, or information the decision needs.\n"
    "\nHOW EACH EVALUATION PARAGRAPH READS (a senior engineer's letter a manager understands at the first "
    "reading):\n"
    "- Write for a busy manager who is not a specialist: everyday words, the decision, the main reason, and what the contractor must "
    "do. Name a tag, line or drawing number only when the contractor needs it to act. Never explain how the sources were searched.\n"
    "- When there is only ONE decision, write no heading sentence: start with the decision itself. When requests need different "
    "decisions, open each item with its heading sentence: '<subject in a few words> \u2013 <standing in one to four words>.' (for example "
    "'Free height \u2013 not accepted.'), carrying the same [Sn] citation as the position it states.\n"
    "- Then the answer first: ONE sentence stating COMPANY's position.\n"
    "- Then at most two supporting sentences, each resting on ONE clause with its [Sn] citation. Do not recite every clause "
    "found: name only the ones that decide the point.\n"
    "- End with ONE sentence saying what the contractor shall do.\n"
    "- No sentence longer than 22 words. No semicolons: write two sentences instead (the 'Numbers compared' line keeps its own "
    "form).\n"
    "- QUOTES: quote a whole clause or the exact operative words only (the requirement itself, with its value), introduced with a "
    "colon (Clause 5.3 states: \"...\"). Never stop a quote in the middle of a phrase or on a word such as 'the', 'of', 'to' or "
    "'before'. Prefer a paraphrase with the clause number to a long quote. Never put a quote in a heading "
    "sentence."
)
INSTRUCTION += WRITING


#: THE SHORTENING STEP (owner, 22 Dec 2026: "I can't understand anything because it is too long"). Told to write under 90 words, the app
#: still wrote 600 on a real CFC with the right decision in it. So code COUNTS the words, and a reply over the limit goes back once to be
#: shortened: the reply alone, no new source. Code keeps the shorter one only when it brings no new source, figure or quote.
MAX_WORDS = 130
MAX_INFO = 4
SHORTEN = (
    "\n\nSHORTEN THE REPLY ABOVE. It is {n} words long and its reader is a busy manager who will read ten lines. Give the same reply "
    "fields again, with `evaluation` and `resolution` together at most 100 words (at most 150 when more than two requests need different "
    "decisions).\n"
    "- Keep every decision exactly as it is: whether there is a conflict, each different decision, who acts, the cost and schedule "
    "position, and a cited clause that is not found. A condition on a decision stays with it.\n"
    "- Give each decision ONE reason and ONE clause. Put requests with the same decision in one paragraph.\n"
    "- Take out background, second reasons, what other documents also say, and anything the resolution repeats.\n"
    "- `resolution`: at most three short lines. `position` is null when the cost position is already in the reply. `basis`: at most "
    "three sources. `information_required`: at most four, only what the decision cannot be made without.\n"
    "- In `stances`, give each new paragraph the stance of the paragraphs it covers and list them in `covers`. Never merge paragraphs with "
    "different stances, and cover every paragraph of the reply above.\n"
    "- Everyday words and whole sentences that read well without their quotes.\n"
    "- Bring in NO new fact, clause, figure, source or quote: copy the [Sn] citations and their quotes from the reply above."
)
_MARK = re.compile(r"\[S\d{1,3}[^\]\n]{0,1200}\]")
_FIGURE = re.compile(r"\d+(?:[.,]\d+)*")
_QUOTED = re.compile(r"\[S(\d{1,3})[^\]\"\u201c\n]{0,6}[\"\u201c]([^\"\u201d\]\n]{1,1200})")


def _fields(text: str) -> dict | None:
    from .aim_review.prompts import parse_json

    obj = parse_json(text or "", KEYS)
    return obj if isinstance(obj, dict) and _lines(obj.get("evaluation")) else None


def _reply_text(obj: dict) -> str:
    position = obj.get("position") if isinstance(obj.get("position"), dict) else {}
    parts = [obj.get("evaluation"), obj.get("resolution"), obj.get("next_step"), position.get("proposal"), position.get("basis"),
             obj.get("information_required"), obj.get("basis")]  # fmt: skip
    return "\n".join(line for part in parts for line in _lines(part))


def words(obj: dict) -> int:
    """The words a reader reads of the evaluation and the resolution (no source marks, no "Numbers compared" line)."""
    lines = [*_lines(obj.get("evaluation")), *_lines(obj.get("resolution")), *_lines((obj.get("position") or {}).get("proposal")
             if isinstance(obj.get("position"), dict) else None)]  # fmt: skip
    return sum(len(re.findall(r"\w[\w'/-]*", _MARK.sub(" ", x))) for x in lines if not _NUMBERS_LINE.match(x))


def shorten_prompt(text: str) -> str | None:
    """What the app is asked when its reply is too long, or None (short enough, or no reply object: `assemble` says so)."""
    obj = _fields(text)
    if obj is None or (words(obj) <= MAX_WORDS and len(_lines(obj.get("information_required"))) <= MAX_INFO):
        return None
    return "THE REPLY:\n" + json.dumps(obj, ensure_ascii=False) + SHORTEN.format(n=words(obj))


#: The shortening step's own answer shape: each new paragraph says which paragraphs of the reply above it covers.
SHORT_SCHEMA = json.loads(json.dumps(SCHEMA))
_SHORT_STANCE = SHORT_SCHEMA["properties"]["stances"]["items"]
_SHORT_STANCE["required"].append("covers")
_SHORT_STANCE["properties"]["covers"] = {
    "type": "array", "items": {"type": "integer"},
    "description": "The numbers (from 1) of the evaluation paragraphs of the reply above that this paragraph covers. Every one of them is "
                   "covered by a paragraph with the SAME stance.",
}  # fmt: skip
_CONDITION = re.compile(
    r"\b(?:if|unless|only|provided|subject to|on condition|until|before|after|except|prior to|within|once|when)\b", re.IGNORECASE)  # fmt: skip
_NOT_FOUND = re.compile(r"\bnot (?:found|held|in the contract)\b|\bdoes not exist\b", re.IGNORECASE)
_COST = re.compile(r"\b(?:cost|costs|schedule|time extension|expense)\b", re.IGNORECASE)
_CONFLICT = re.compile(r"\bconflicts?\b", re.IGNORECASE)
_NO_CONFLICT = re.compile(r"\b(?:no|not a|not an actual|not a real|does not|do not|is not in|never)\s+(?:\w+\s+)?conflicts?\b", re.IGNORECASE)


def _covers(obj: dict) -> dict[int, set[int]]:
    """{paragraph of the shorter reply: the paragraphs of the first one it says it covers}."""
    out: dict[int, set[int]] = {}
    for entry in obj.get("stances") or [] if isinstance(obj.get("stances"), list) else []:
        if isinstance(entry, dict) and isinstance(entry.get("paragraph"), int):
            out.setdefault(entry["paragraph"], set()).update(n for n in entry.get("covers") or [] if isinstance(n, int))
    return out


def why_not_shorter(first: str, second: str) -> str | None:
    """Why the shortened reply is not used (a fixed word, for the log), or None when it is one: readable, shorter, no source, figure or
    quote the first does not have, every paragraph of the first covered by one of the SAME stance, and its conditions, a clause not
    found, the cost position, the word on conflict and the information asked still there. When unsure, the first reply stands."""
    a, b = _fields(first), _fields(second)
    if a is None or b is None:
        return "unreadable"
    if words(b) >= words(a):
        return "not_shorter"
    before, after = _reply_text(a), _reply_text(b)
    if not set(_CITE.findall(after)) <= set(_CITE.findall(before)):
        return "new_source"
    if not set(_FIGURE.findall(_MARK.sub(" ", after))) <= set(_FIGURE.findall(before)):
        return "new_figure"
    flat = " ".join(before.split())
    if any(" ".join(q.split()) not in flat for _n, q in _QUOTED.findall(after)):
        return "new_quote"
    old, new, covers = _lines(a.get("evaluation")), _lines(b.get("evaluation")), _covers(b)
    old_stance, new_stance = stances_of(a), stances_of(b)
    rest = " ".join(_MARK.sub(" ", x) for x in _lines(b.get("resolution")) + _lines(b.get("next_step")))
    for n, para in enumerate(old, start=1):
        if _NUMBERS_LINE.match(para):
            if para not in new:
                return "numbers_line"
            continue
        by = [m for m, covered in covers.items() if n in covered and 1 <= m <= len(new)]
        stance = (old_stance.get(n) or {}).get("stance")
        if not by or stance is None or any((new_stance.get(m) or {}).get("stance") != stance for m in by):
            return "stance"
        plain = _MARK.sub(" ", para)
        kept = " ".join(_MARK.sub(" ", new[m - 1]) for m in by) + " " + rest
        if (stance == "confirmed_with_condition" or _CONDITION.search(plain)) and not _CONDITION.search(kept):
            return "condition"
    said, says = _MARK.sub(" ", before), _MARK.sub(" ", after)
    for word, pattern in (("not_found", _NOT_FOUND), ("cost", _COST), ("conflict", _CONFLICT), ("no_conflict", _NO_CONFLICT)):
        if pattern.search(said) and not pattern.search(says):
            return word
    if _lines(a.get("information_required")) and not _lines(b.get("information_required")) and any(
            s["stance"] == "not_yet_confirmed" for s in old_stance.values()):  # fmt: skip
        return "information"
    return None


def shorter(first: str, second: str) -> str:
    return first if why_not_shorter(first, second) else second


class Unreadable(Exception):
    """The app's answer holds no reply object with the named fields."""


#: A list mark the app may have written itself ("1.", "2)", "- "): code numbers the list. Bounded, anchored.
_LIST_PREFIX = re.compile(r"^[ \t]{0,8}(?:[-*•][ \t]{1,8}|\(?\d{1,3}[.)][ \t]{1,8})")

#: The headings of each frame (`technical_query_direction`): COMPANY's ruling on its contractor's query, or the receiving side's reply
#: to another party's interface query (no "instruction": the other party is not our contractor).
HEADINGS = {
    "contractor": ("**Company evaluation**", "**Resolution / instruction**", "**Basis**"),
    "interface": ("**Interface reply**", "**Next steps**", "**Basis**"),
}


def info_heading(party: str) -> str:
    """The heading of the information-required list (`technical_query_direction.INFO_HEAD` finds it)."""
    return f"**Information required from {party}**"


def _lines(value) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if isinstance(v, (str, int, float)) and str(v).strip()]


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


def assemble(text: str, direction: dict | None = None) -> str:
    """The reply written from the fields of the app's answer object, under the headings of the query's frame (`direction`, from
    `technical_query_direction`; None: the contractor frame). The information the asking party must give is a numbered list under
    its own heading (the clean letter shows it as such). Raises `Unreadable` when there is no object, or it has no evaluation."""
    from . import technical_query_direction as D
    from .aim_review.prompts import parse_json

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
        out += [s if s.lower().startswith("next step:") else f"Next step: {s}" for s in step]
        out.append("")
    # the information the asking party must give before its proposal can be judged: requests, never verdicts; numbered by code
    info = [i for i in (_LIST_PREFIX.sub("", line, count=1).strip() for line in _lines(obj.get("information_required"))) if i]
    if info:
        out += [info_heading(D.party_words(direction) if interface else "the contractor"),
                *(f"{n}. {i}" for n, i in enumerate(info, start=1)), ""]
    basis = _lines(obj.get("basis")) + ([w[len("basis:"):].strip() if w.lower().startswith("basis:") else w for w in why] if proposal else [])
    if basis:
        out += [head_basis, *(_bullet(b) for b in basis), ""]
    return "\n".join(out).strip()
