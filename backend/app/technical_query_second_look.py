"""ONE SECOND LOOK AT A NEW REPLY BEFORE ITS CHECKS (owner, 23 Dec 2026: "too long, so much noise"; "the answer should be complete").

Scored on 23 Dec 2026: the first reply holds the right points, but its letter runs to 190 to 570 words, prints the sources' words inside
its sentences, and leaves points the contractor must act on in the engineer's notes. More rules in the first request did not change that.
So the Claude app is asked once more, with a SMALL task of its own: here is your reply, here is what code found in it, set it right. It gets
the query and its own reply only (no source again), so it can move, join and shorten, never add.

WHETHER THE SECOND TEXT IS USED. Code first (`refused`): the same decisions, no new source, quotation or value, not longer. Then the app
compares (`compared`), as a separate task: each sentence of the first letter that the second does not hold word for word is numbered, and for
each it says whether the shorter letter still says it, WHERE (code looks the words up), or whether it is changed or left out and needed. Word
rules in code did this before and refused 7 of 9 good letters (scored on 23 Dec 2026) while missing real losses. What fails goes back to the
writer with its own last text, so only that is set right; when no text passes, the first reply stands, whole. Whatever the second text does
not say word for word comes back as a note in the first reply's own words (`put_back`), so the engineer sees every change. When only some paragraphs of the short letter passed, those are used, each other one in its first words (`mixed`).
A DECISION ITS SOURCE DOES NOT PROVE (scored on 23 Dec 2026: one query got two opposite decisions in two runs, each with a real quotation that did
not say it) is not a matter of wording. The comparison says when the FIRST letter has such a fault; then the reply is written once more from its
sources with that finding (`again`), and when it is still not proven the letter may say that the point is not yet confirmed, never more.
Every check of a reply runs after this, unchanged. Way back: TECHNICAL_QUERY_SECOND_LOOK_ENABLED=false.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from collections.abc import Callable, Iterable

from .sentence_guard import NOT_AN_ABBREVIATION

log = logging.getLogger(__name__)

#: The most times the reply is sent back: from the second time on with what code refused.
TRIES = 3
#: The words a letter may have: for one decision, and for each further one.
FIRST_DECISION, NEXT_DECISION = 110, 45
#: How much longer than its limit a first letter must be before its length alone sends it back.
SLACK = 20
_LETTER = ("evaluation", "resolution", "next_step", "information_required")
_MARK = re.compile(r"\[[ \t]{0,3}S(\d{1,3})\b([^\[\]\n]{0,900})\]")
_WORD = re.compile(r"[^\W_]+(?:[-'’./][^\W_]+)*")
#: A value with its unit; a dotted clause number; a document's or an item's own number; a number of three digits or more.
_VALUE = re.compile(r"(?<![\w.\-])\d+(?:[.,]\d+)?[ \t]?(?:%|°[ \t]?[CF]|[a-zA-Zµ]{1,7}(?:[²³/][a-zA-Z²³\d]{0,4})?)(?![\w-])")
_UNITS = frozenset("% °c °f mm cm m km in inch inches ft m2 m² m³ m3 kg g t ton tons tonnes kn n nm mpa kpa pa bar barg bara psi psig psia ksi kv v a ma kva "
                   "mva kw mw w hz db dba ppm ppb s sec second seconds min mins minute minutes h hr hrs hour hours day days week weeks month months year years wday wdays rpm m/s l l/s mol wt%".split())  # fmt: skip
_CITED = re.compile(r"(?<![\w.\-])(?:\d+(?:\.\d+)+|\d{3,}|(?=[A-Z0-9-]*\d)[A-Z0-9]{1,24}(?:-[A-Z0-9]{1,24})+)(?![\w-])")
_DUTY = re.compile(r"\b(?:shall|must|should|required?|requires|responsib\w+|not[ \t]+(?:allowed|permitted|accepted|acceptable)|prohibited)\b", re.IGNORECASE)
_CONDITION = re.compile(r"\b(?:unless|except|provided|subject[ \t]+to|only|until|prior[ \t]+to|before|without|minimum|maximum|at[ \t]+least|not[ \t]+(?:less|more|exceed))\b", re.IGNORECASE)
_HEADING = re.compile(r"^[^.:]{1,90}[ \t][\u2013\u2014-][ \t][^.]{1,60}\.?$")

SYSTEM = (
    "You are COMPANY's senior engineer. You finish a reply to a contractor's query that you drafted yourself. The first reader is a busy manager who is "
    "not a specialist. You are given the query, the draft as a JSON object, and a list of what is wrong with the draft. Return the WHOLE object again, "
    "same fields, corrected. Return the object only.\n"
    "1. COMPLETE FIRST. Each note listed under NOTES: if the contractor has to do it, meet it, use it, avoid it or submit it, or if the decision rests on "
    "it, it belongs in the letter: join it to the sentence it limits, or give it one short sentence, and take it out of the notes. If it only agrees, "
    "explains or records a search, it stays a note.\n"
    "2. THEN SHORT. The letter (evaluation, resolution, next_step, information_required, position) has at most the number of words given. Say each thing "
    "once. A thing the contractor did not ask about, a second reason, a clause that only agrees, standing contract procedure nobody asked "
    "about (how to ask for a deviation, review stages, rights in case of delay): to the notes. A CONFLICT QUERY always keeps in the letter, each in one short "
    "sentence: whether there is a conflict; the contract's rule that decides it (which document governs, or the most stringent requirement); the cost "
    "and schedule position; and, when a clause or a document the contractor cites does not exist or does not say that, a remark that says so. When the "
    "contractor asks to change or deviate, one short sentence says how to submit it. What was not found or not seen takes ONE "
    "short sentence in all, and only when a decision hangs on it.\n"
    "3. YOUR OWN WORDS. Each sentence says the whole requirement itself, with its value and its condition, in plain everyday words. The words inside a "
    'source mark [S1 "..."] are proof for the engineer, never read by the contractor: a sentence must be complete without them. Write no other quotation. A '
    "sentence never says more than the words of its source: no wider item, area or duty. When a source leaves the point open, say it is open. A reason after \"as\" or \"because\" must be one that proves the statement. That a paper was not seen proves nothing: \"no conflict, as the drawing was not seen\" "
    "is wrong: that fact is then not yet confirmed, and the contract's rule that decides in either case still stands. No sentence opens with \"If so\" or \"In that case\". Name people "
    "and papers so that the contractor knows who or what is meant.\n"
    "4. SOURCE MARKS. Every sentence with a decision, a requirement, a value or a clause ends with the source mark that proves it, copied from the draft "
    "character for character. Use only marks that are in the draft. Never write a new quotation and never change one.\n"
    "5. CHANGE NOTHING ELSE. No decision, value, condition, exception, responsibility, document number or cost position changes, and nothing new is added. "
    "`stances` has one entry for every evaluation paragraph of your object, with the same decisions as the draft; for a paragraph the draft gives "
    "none, the one its words say (confirmed, confirmed_with_condition, not_yet_confirmed, not_accepted, information_only).\n"
    "6. No sentence longer than 22 words. No semicolons. Never explain how the sources were searched."
)


#: The comparison: a task of its own, never the writer's word for its own text.
COMPARE = (
    "You are the checking engineer. A colleague shortened COMPANY's letter to a contractor. You compare the SHORT letter with the FIRST letter. You are "
    "strict about meaning and do not care about wording: a decision that lost its condition may cost lives or money. The contractor never "
    'sees the words inside a source mark of the SHORT letter ([S1 "..."]): they are the proof, for you. Return the object only.\n'
    "`points`: one entry for EVERY numbered sentence of the first letter, with its number `n` and a `verdict`:\n"
    "- same: the short letter says all of it that matters, in any words, in one sentence or in several. `where`: a list of the words of the short letter that "
    "say it, each copied exactly from one sentence, without the heading before the colon and without '...': two places are two entries.\n"
    "- changed: the short letter speaks of the matter, but a decision, value, limit, condition, exception, deadline, item, \"not\", cost position or "
    "responsible party is lost, weaker, stronger or another one. `what`: what is lost or changed, in a few words. `where`: every place of the short letter that "
    "speaks of it, copied as above.\n"
    "- left_out: the short letter does not say it. `needed` is true when it is a decision or an answer on something the query asks, a thing the "
    "contractor must do, meet, avoid or submit for this query, a condition or a limit of a decision, or the cost and schedule position; in a conflict query "
    "also whether there is a conflict and the contract's rule that decides it; a remark that a clause or a document the contractor cites does not exist or "
    "does not say that; and, when the contractor asks to change or deviate, how to submit it. `needed` is "
    "false for a second reason, a clause that only agrees, what was not found, standing contract procedure the query did not ask about (how to "
    "deviate when nobody asks to, review stages, rights in case of delay), or what the short letter's own decision makes pointless.\n"
    "`against`: every sentence of the short letter that says something neither the first letter nor its notes say (a note moved into the letter is "
    "right, never a fault), that contradicts the first letter or another "
    "sentence of the short letter, that gives a decision without the condition it has elsewhere, whose \"it\", \"this\" or \"if so\" points at the wrong item or at nothing, "
    "that is not complete without the words of its source mark, or leaves out a condition, a limit or a value of them that the contractor has to meet, "
    "that says more than those words (a wider item, area or duty; an open point given as decided), that gives a reason which does not prove it, that names someone or something the contractor cannot "
    "know, or whose stance in brackets is not what the paragraph says. A paper that was not seen or not held is no reason for a decision (\"no conflict, as the "
    "drawing was not seen\" proves nothing). Copy the sentence and say `why` in a few words. `unproven`: true only when the sentence gives a decision on "
    "something the query asks (accepted or not, a conflict or none, which document or material applies, who pays), the FIRST letter gives the same decision, and "
    "the words of its source mark CONTRADICT it, or are about another item, area or stage than the decision, or its reason is only that a paper was not seen. "
    "A source that supports the decision in general is NOT unproven. A decision by a rule of the contract (order of precedence, most stringent requirement, a cost "
    "rule) is unproven when the letter, the query or the words of its mark show that the rule is for another case than this one. Else false. `in_first`: true when the FIRST letter says the same thing with the same fault, so the shortening did not make it (never when the sentence beside it was cut and carried the condition or the item). With nothing to say, an empty list."
)
COMPARED = {
    "type": "object", "required": ["points", "against"],
    "properties": {
        "points": {"type": "array", "items": {"type": "object", "required": ["n", "verdict"], "properties": {
            "n": {"type": "integer"}, "verdict": {"type": "string", "enum": ["same", "changed", "left_out"]}, "where": {"type": "array", "items": {"type": "string"}},
            "needed": {"type": "boolean"}, "what": {"type": "string"}}}},
        "against": {"type": "array", "items": {"type": "object", "required": ["sentence", "why", "unproven", "in_first"], "properties": {
            "sentence": {"type": "string"}, "why": {"type": "string"}, "unproven": {"type": "boolean"}, "in_first": {"type": "boolean"}}}},
    },
}  # fmt: skip


def _texts(obj: dict, *fields: str) -> list[str]:
    from .technical_query_reply_format import _lines

    return [line for name in fields for line in _lines(obj.get(name))]


def letter_lines(obj: dict) -> list[str]:
    """What the contractor reads: every field of the letter but the Basis (a list of sources)."""
    position = obj.get("position")
    return [*_texts(obj, *_LETTER), *(_texts(position, "proposal") if isinstance(position, dict) else [])]


#: A source mark written after the full stop of the sentence it proves ("The lid is accepted. [S1 "..."] Next.", "**Accepted.** [S1]").
_AFTER_STOP = re.compile(r"(?<!^\d)(?<!^\d\d)([.!?])" + NOT_AN_ABBREVIATION + r"(\*{0,3})[ \t]{1,4}(\[[ \t]{0,3}S\d{1,3}\b[^\[\]\n]{0,900}\](?:[ \t]{0,3}\[[ \t]{0,3}S\d{1,3}\b[^\[\]\n]{0,900}\]){0,7})"
                         r"(?=[ \t]*$|[ \t]+[^a-z\s.,;:)])")


def marks_inside(obj: dict) -> dict:
    """The reply with each source mark that stands after a full stop moved into the sentence before it. No word changes; without this the mark's
    words belong to no sentence, and the comparison never sees them (review of 23 Dec 2026)."""
    def line(text: str) -> str:
        return _AFTER_STOP.sub(r" \3\1\2", text)

    def lines(value):
        return [line(x) if isinstance(x, str) else x for x in value] if isinstance(value, list) else line(value) if isinstance(value, str) else value

    out = {**obj, **{name: lines(obj[name]) for name in (*_LETTER, "notes") if name in obj}}
    if isinstance(obj.get("position"), dict):
        out["position"] = {name: lines(value) for name, value in obj["position"].items()}
    return out


def _plain(text: str) -> str:
    return " ".join(_MARK.sub(" ", text).split())


def words(lines: list[str]) -> int:
    return sum(len(_WORD.findall(_plain(line))) for line in lines)


def limit(obj: dict) -> int:
    decisions = sum(1 for line in _texts(obj, "evaluation") if not line.lower().startswith("numbers compared"))
    return FIRST_DECISION + NEXT_DECISION * max(0, min(decisions, 6) - 1)


def values(text: str) -> set[str]:
    """Every value with a unit, written one way ("40 °C" and "40°C" are one)."""
    text = re.sub(r"\bcalendar[ \t]+(?=(?:day|week|month)s?\b)", "", _plain(text), flags=re.IGNORECASE)  # "180 calendar days" is "180 days"
    text = re.sub(r"\b(?:working|business)[ \t]+(?=days?\b)", "w", text, flags=re.IGNORECASE)  # another value than "180 days"
    found = (re.sub(r"\s", "", m.group(0)).lower() for m in _VALUE.finditer(re.sub(r"\b1[ \t]+in[ \t]+(?=\d)", "1:", text)))  # "1 in 50": a slope, no inch
    return {v for v in found if re.sub(r"^[\d.,]+", "", v) in _UNITS}


def numbers(text: str) -> set[str]:
    return {m.group(0).upper() for m in _CITED.finditer(_plain(text))} | values(text)


def _sentences(lines: list[str]) -> list[str]:
    from .answer import _segments

    return [s for line in lines for s in _segments(line) if re.search(r"\w", _MARK.sub("", s))]


def prints_its_quote(sentence: str) -> bool:
    """The letter would print the source's words in this sentence, because the sentence does not say them itself."""
    from .answer import _QUOTED_CITATION, _shown_citation
    from .technical_query_letter import letter_words

    if not _MARK.search(sentence) or _HEADING.match(_plain(sentence)):
        return False
    if any(_shown_citation(m, sentence).startswith("\u201c") for m in _QUOTED_CITATION.finditer(sentence)):
        return True
    return "\u201c" in letter_words(sentence)[0] and "\u201c" not in _MARK.sub("", sentence)


#: "No conflict is shown, as the drawings were not among the documents seen": not seeing a paper decides nothing. ("As the clause is not found in
#: the standard" is another matter: a clause that is not there can be the reason.)
_UNSEEN = re.compile(r"\bno[ \t]+conflict\b(?![ \t]+(?:is|can|has|was)[ \t]+(?:be[ \t]+)?(?:yet[ \t]+)?confirmed)[^.;]{0,120}\b(?:as|because|since|for)\b[^.;]{0,120}\b(?:papers?|documents?|drawings?|diagrams?|"
                     r"datasheets?|standards?|specifications?|procedures?|extracts?|pages?|files?|sheets?|attachments?|reports?|FEED|P&IDs?)\b[^.;]{0,60}\b(?:not|never)[ \t]+(?:yet[ \t]+)?(?:been[ \t]+)?"
                     r"(?:seen|among|held|available|provided(?![ \t]+for)|received|read)\b", re.IGNORECASE)  # fmt: skip


def proves_nothing(sentence: str) -> bool:
    return bool(_UNSEEN.search(_plain(sentence)))


def faults(obj: dict) -> dict[str, list[str]]:
    """What code finds in a reply's fields, by kind; empty when there is nothing to set right."""
    from .technical_query_letter import _needs_source

    lines = letter_lines(obj)
    sentences = _sentences([line for line in lines if not line.lower().startswith("numbers compared")])
    asked = set(_sentences(_texts(obj, "information_required")))
    letter = " ".join(lines)
    out = {
        "notes": [n for n in _texts(obj, "notes") if _DUTY.search(_plain(n)) or values(n) - values(letter) or _clause_not_there(n)],
        "quoted": [s for s in sentences if prints_its_quote(s)],
        "unsourced": [s for s in sentences if s not in asked and not _MARK.search(s) and _needs_source(s)],
        "unproven": [s for s in sentences if proves_nothing(s)],
        "length": [str(words(lines))] if words(lines) > limit(obj) + SLACK else [],
    }
    return {kind: found for kind, found in out.items() if found}


_SAID = {
    "notes": "NOTES to look at (rule 1):",
    "quoted": "SENTENCES that are not complete without the words of their source mark (rule 3):",
    "unsourced": "SENTENCES with no source mark (rule 4: give the mark of the draft that proves it, join it to the sentence that has one, or leave it out when "
                 "it is not needed; when no mark of the draft proves it, leave it as it is):",
    "kept": "THE LETTER ALWAYS SAYS, in short words, what each of these says about a conflict, the rule that decides it, the cost, or a clause the contractor names:",
    "unproven": "DECISIONS whose reason proves nothing (rule 3: a paper that was not seen decides nothing):",
}  # fmt: skip


def request(question: str, obj: dict, found: dict[str, list[str]], refusal: str | None, last: dict | None = None) -> str:
    """The second request: the query, the reply, what code found; and what was wrong with the last second text, to be set right in it."""
    found = {**found, "kept": [s for s in must_stay(question, obj, {}) if s not in found.get("unproven", [])]}
    said = [f"The letter has {words(letter_lines(obj))} words. It may have at most {limit(obj)} (rule 2)."]
    for kind, head in _SAID.items():
        if found.get(kind):
            said.append(head + "".join(f"\n- {line}" for line in found[kind][:20]))
    text = f"THE QUERY:\n{question.strip()}\n\nYOUR DRAFT:\n{json.dumps(obj, ensure_ascii=False)}\n\nWHAT IS WRONG WITH IT:\n" + "\n\n".join(said)
    if refusal and last:
        text += f"\n\nYOUR LAST CORRECTION:\n{json.dumps(last, ensure_ascii=False)}\n\nIt was not used: {refusal}\n\nReturn it again with only that set right."
    elif refusal:
        text += f"\n\nYour last correction was not used: {refusal} Correct the draft again without that."
    return text


def _marks(obj: dict, *, plain: bool = True) -> list[tuple[int, str]]:
    position = obj.get("position")
    lines = [*letter_lines(obj), *_texts(obj, "basis", "notes"), *(_texts(position, "basis") if isinstance(position, dict) else [])]
    return [(int(m.group(1)), " ".join(_WORD.findall(m.group(2).casefold())) if plain else m.group(2)) for line in lines for m in _MARK.finditer(line)]


def _decisions(obj: dict) -> set[str]:
    from .technical_query_reply_format import stances_of

    return {s["stance"] for s in stances_of(obj).values()} - {"information_only"}


def _open_points(obj: dict) -> int:
    from .technical_query_reply_format import stances_of

    return sum(1 for s in stances_of(obj).values() if s["stance"] == "not_yet_confirmed")


def _weighs(sentence: str) -> bool:
    """A note whose loss could matter: a value, a number, a duty, a condition, a "not", a cost, or a decision."""
    return bool(numbers(sentence) or any(p.search(_plain(sentence)) for p in (_DUTY, _CONDITION, _MATTERS)))


_MATTERS = re.compile(r"\b(?:if|when|where|whether|till|after|upon|once|within|during|exclud\w+|pending|not|no|never|nor|neither|none|cannot|costs?|pays?|paid|"
                      r"expense|schedule|delay|accept\w*|approv\w*|grant\w*|declin\w*|reject\w*|refus\w*|confirm\w*|agree\w*|conflicts?|waive\w*|allow\w*|"
                      r"permit\w*|correct|incorrect|prohibit\w*|forbid\w*|outside)\b", re.IGNORECASE)  # fmt: skip


#: Opens a note that holds a sentence of the first letter the shorter one does not say in the same words.
BEFORE = "Wording before the letter was shortened: "
_DASH = re.compile(r"^(?:[-*•–—]{1,3}[ \t]{1,8}){1,4}")
#: A letter of more sentences than this is not sent back (a runaway reply: the comparison would take long).
MAX_SENTENCES = 150


def refused(first: dict, second: dict, may_open: bool = False) -> str | None:
    """Why code does not take the second text, in words for the writer (the first five name the kind and hold no document text: the log), or
    None: then it is compared. `may_open`: a decision was found not proven, so a paragraph may now say it is not yet confirmed; never any other change."""
    from .technical_query_reply_format import stances_of

    paragraphs = _texts(second, "evaluation")
    if not paragraphs:
        return "it has no evaluation."
    if _unsaid(paragraphs, stances_of(second)):
        return "a paragraph of the evaluation has no stance."
    was, now = _decisions(first), _decisions(second)
    if may_open and "not_yet_confirmed" in now and now <= was | {"not_yet_confirmed"}:
        now = was
    if was != now and not (was <= now and _unsaid(_texts(first, "evaluation"), stances_of(first))):  # a draft that gave a paragraph no stance gets it here
        return "its decisions are not those of the draft."
    known: dict[int, list[str]] = {}
    for n, quote in _marks(first):
        known.setdefault(n, []).append(quote)
    for n, quote in _marks(second):
        if n not in known:
            return f"it names a source the draft does not name (S{n})."
        if quote and not any(f" {quote} " in f" {old} " for old in known[n]):
            return f"a quotation of S{n} is not one of the draft."
    before, after = letter_lines(first), letter_lines(second)
    given = " ".join([*before, *_texts(first, "notes", "basis"), *(q for _n, q in _marks(first, plain=False))])
    if values(" ".join(after)) - values(given):
        return "it gives a value the draft does not give."
    if words(after) > max(words(before), limit(first)) + SLACK:
        return "the letter became longer."
    return None


def _unsaid(paragraphs: list[str], stances: dict[int, dict]) -> bool:
    return any(n not in stances for n, p in enumerate(paragraphs, start=1) if not p.lower().startswith("numbers compared"))


def reworded(first: dict, second: dict) -> list[str]:
    """The sentences of the first letter that the second does not hold word for word (the same words twice are two answers), and each that
    printed the words of its source: the accepted letter prints none (`_not_printed`), so it reads otherwise even when it was left as it was."""
    left = Counter(_as_written(s) for s in _pieces(letter_lines(second)))
    out = []
    for sentence in _sentences(letter_lines(first)):
        if left[_as_written(sentence)] > 0 and not prints_its_quote(sentence):
            left[_as_written(sentence)] -= 1
        else:
            out.append(sentence)
    return out


def _bare(text: str) -> str:
    """The text as the contractor reads it: the words of a source mark only where a sentence is not complete without them, or where it stands alone."""
    return " ".join(" ".join((s if prints_its_quote(s) or _HEADING.match(_plain(s)) or not _plain(s).strip(" .*") else _MARK.sub(lambda m: f"[S{m.group(1)}]", s)).split()) for s in _pieces([text]))


def _letter(obj: dict, shown: Callable[[str], str]) -> str:
    from .technical_query_reply_format import stances_of

    stances = stances_of(obj)
    said = [f"Evaluation, paragraph {n} (stance: {stances[n]['stance'] if n in stances else 'none given'}): {shown(p)}"
            for n, p in enumerate(_texts(obj, "evaluation"), start=1)]  # fmt: skip
    for name, head in (("resolution", "Resolution"), ("next_step", "Next step"), ("information_required", "Information required")):
        said += [f"{head}: {shown(p)}" for p in _texts(obj, name)]
    position = obj.get("position")
    said += [f"Position: {shown(p)}" for p in (_texts(position, "proposal") if isinstance(position, dict) else [])]
    return "\n".join(said)


#: Our own heading of a line of the letter as the comparison reads it, copied with its words.
_LABEL = re.compile(r"^\s{0,3}(?:Evaluation, paragraph \d{1,3} \([^)]{1,60}\)|Resolution|Next step|Information required|Position): ")


#: Units of one kind: a source prints the same value in two of them.
_KINDS = tuple(frozenset(kind.split()) for kind in ("mpa kpa pa bar barg bara psi psig psia ksi", "°c °f", "mm cm m km in inch inches ft", "kg g t ton tons tonnes", "kn n"))


def _unit(value: str) -> str:
    return re.sub(r"^[\d.,]+", "", value)


def _kind(value: str) -> frozenset[str]:
    unit = _unit(value)
    return next((kind for kind in _KINDS if unit in kind), frozenset({unit}))


def _values_lost(sentence: str, given: set[str]) -> bool:
    """A value of a sentence of the first letter that the shorter one does not give. Of the values its source mark lent it, those of one unit of each kind are enough: a
    source prints the same value in two units (scored on 23 Dec 2026: two good letters were refused for a value in psi)."""
    own = values(sentence)
    lent = values(" ".join(m.group(2) for m in _MARK.finditer(sentence))) if prints_its_quote(sentence) else set()
    said = {_unit(v) for v in lent & given}
    return bool(own - given or {_kind(v) for v in lent} - {_kind(v) for v in [*(lent & given), *own]} or any(_unit(v) in said for v in lent - given))


def _plain_words(text: str) -> str:
    return f" {' '.join(_WORD.findall(_plain(text).casefold()))} "


#: What a letter never loses, whoever judges it (scored on 23 Dec 2026: the comparison called these "not needed", and they are what COMPANY
#: writes first): conflict or no conflict, the rule that decides, the cost.
_STAYS = (re.compile(r"\bconflicts?\b", re.IGNORECASE), re.compile(r"\b(?:govern\w*|precedence|prevail\w*|stringent|stricter|strictest)\b", re.IGNORECASE),
          re.compile(r"\bcosts?\b", re.IGNORECASE))  # fmt: skip
_CLAUSE = re.compile(r"(?<![\w.])\d{1,3}(?:\.\d{1,3}){1,5}(?!\w|[ \t]?(?:mm|cm|m|km|in|inch|kg|bar[ag]?|psi[ag]?|[kM]?Pa|kV|kW|MW|%|°)(?!\w))")


#: "Clause 9.7 is not found in the lid book": the contractor cites a clause that is not there, or not where they say.
_NOT_THERE = re.compile(r"\b(?:not[ \t]+(?:been[ \t]+)?(?:found|held|seen|exist|there|part|included|identified|located|in)|cannot[ \t]+be[ \t]+(?:found|identified|located)|no[ \t]+"
                        r"(?:such[ \t]+)?clause)\b", re.IGNORECASE)  # fmt: skip


def _clause_not_there(sentence: str) -> bool:
    plain = _plain(sentence)
    return bool(_CLAUSE.search(plain) and _NOT_THERE.search(plain))


def must_stay(question: str, first: dict, second: dict) -> list[str]:
    """The first sentence of the first letter on each of those, and on each clause the query names, when the second letter has no word on it."""
    from .standard_ids import cited_standards

    after, out = _plain(" ".join(letter_lines(second))), []
    sentences = _sentences(letter_lines(first))
    for stays in _STAYS:
        if not stays.search(after):
            out += [s for s in sentences if stays.search(_plain(s))][:1]
    absent = [c for s in sentences if _clause_not_there(s) for c in _CLAUSE.findall(_plain(s))]  # cited on the form, not always in the question
    for clause in dict.fromkeys([*_CLAUSE.findall(question), *absent]):
        if clause not in _CLAUSE.findall(after):
            out += [s for s in sentences if clause in _CLAUSE.findall(_plain(s))][:1]
    # which of two standards governs here, named in no other sentence (live, 23 Dec 2026: one letter said it only in the engineer notes)
    def names(text: str) -> set[str]:
        return {re.sub(r"[^a-z0-9]", "", n.casefold()) for n in cited_standards(text)}

    named = names(after)
    for s in sentences:
        if _STAYS[1].search(_plain(s)) and names(_plain(s)) - named:
            out.append(s)
            named |= names(_plain(s))
    return list(dict.fromkeys(out))


#: Between a source's number and its words: the sentence was judged complete without them, so the letter never prints them
#: (`answer._shown_citation`); they are checked in their source like every quotation, and the engineer sees the source beside the sentence.
NOT_PRINTED = " : "


def _not_printed(obj: dict) -> dict:
    """The accepted text with the words of each source mark of its letter kept as proof only; a Basis line's too when the letter has them."""
    from . import answer_sections as AS
    from .technical_query_letter import _leans

    # only the marks of the sentences the comparison was asked about. A heading's ("Lid - accepted [S1 "only when ..."]"), and one that stands
    # alone, keep their words: the usual rule prints them unless another sentence says them (`answer`)
    def key(m: re.Match) -> tuple[str, str]:
        return m.group(1), " ".join(_WORD.findall(m.group(2).casefold()))

    every = [key(m) for line in letter_lines(obj) for m in _MARK.finditer(line)]
    judged = [key(m) for s in _sentences(letter_lines(obj)) if not _HEADING.match(_plain(s)) for m in _MARK.finditer(s)]
    proofs = {mark for mark in judged if judged.count(mark) == every.count(mark)}

    def proof(m: re.Match) -> str:
        before = m.string[: m.start()]
        if AS._in_grammar(before) or _leans(before):  # "The lid width is [S1 "900 mm"]": its words are part of the sentence, and stay
            return m.group(0)
        words = m.group(2).lstrip(" \t:,")
        return f"[S{m.group(1)}{NOT_PRINTED}{words}]" if words and key(m) in proofs else m.group(0)

    def lines(value):
        return [_MARK.sub(proof, line) for line in value] if isinstance(value, list) else _MARK.sub(proof, value) if isinstance(value, str) else value

    out = {**obj, **{name: lines(obj.get(name)) for name in (*_LETTER, "basis") if name in obj}}
    if isinstance(obj.get("position"), dict):
        out["position"] = {name: lines(value) for name, value in obj["position"].items()}
    return out


def compared(question: str, first: dict, second: dict, ask: Callable[..., str], opened: Iterable[str] = (), unproven: list[str] | None = None,
             doubts: list[str] | None = None, trace: dict[str, list] | None = None) -> str | None:  # fmt: skip
    """What the shorter letter lost, changed or added, in words for the writer, or None. `opened`: decisions found not proven, which the shorter letter
    may leave open. `unproven` receives each decision of the first letter that the comparison finds not proven by its source or its reason. `doubts` receives
    each other fault the first letter has too: the first letter would not be better for it, so it is a note for the engineer and no refusal. The app compares; code holds it to an answer for
    every sentence, to words that stand in the shorter letter, and to every value of a sentence it calls the same."""
    from .aim_review.prompts import parse_json

    points = reworded(first, second)
    numbered = "\n".join(f"{n}. {_bare(s)}" for n, s in enumerate(points, start=1))
    prompt = (f"THE QUERY:\n{question.strip()}\n\nTHE FIRST LETTER:\n{_letter(first, _bare)}\n\nTHE SHORT LETTER:\n{_letter(second, str)}\n\n"
              f"NOTES OF THE FIRST REPLY (they may be moved into the letter):{_listed(_bare(n) for n in _texts(first, 'notes')) or ' none'}\n\n"
              f"THE NUMBERED SENTENCES of the first letter:\n{numbered or '(none)'}")  # fmt: skip
    if opened := list(opened):
        prompt += ("\n\nFOUND NOT PROVEN by their source: the short letter is RIGHT when it says that these points are not yet confirmed and what is still "
                   f"needed. Call such a sentence `same`, with `where` it says so:{_listed(opened)}")
    answer = parse_json(ask(COMPARE, prompt, COMPARED) or "", frozenset({"points"}))
    if not isinstance(answer, dict) or not isinstance(answer.get("points"), list) or not isinstance(answer.get("against"), list):
        raise ValueError("the comparison was not the object asked for")
    said: dict[int, list[dict]] = {}
    for p in answer["points"]:
        if isinstance(p, dict) and isinstance(p.get("n"), int):
            said.setdefault(p["n"], []).append(p)
    read = " ".join(letter_lines(second))
    after, given = _plain_words(read), values(read)
    needed = must_stay(question, first, second)
    changed, gone = [], [_bare(s) for s in needed]
    changed_at: list[list[str]] = []  # where the short letter says a failed sentence otherwise
    failed, said_at, dropped = list(needed), [], []  # for `mixed`: the first letter's sentences that failed, and where the others are said
    for n, sentence in enumerate(points, start=1):
        for p in said.get(n) or [{}]:
            verdict, where = p.get("verdict"), p.get("where") if isinstance(p.get("where"), list) else [p.get("where")]
            where = [w for w in (_plain_words(_LABEL.sub("", str(w or ""))) for part in where for w in re.split(r"\.{3}|\u2026", str(part or ""))) if w.strip()]
            if verdict == "left_out":
                if p.get("needed") is not False:
                    gone.append(_bare(sentence))
                    failed.append(sentence)
                else:
                    dropped.append(sentence)
            elif verdict != "same" or not where or any(w not in after for w in where) or _values_lost(sentence, given):
                what = str(p.get("what") or "").strip()
                changed.append(_bare(sentence) + (f" (lost or changed: {what[:200]})" if what else ""))
                failed.append(sentence)
                changed_at.append(where if where and all(w in after for w in where) else [])
            else:
                said_at.append((sentence, where))
    if unproven is not None:
        unproven += [f"{str(a.get('sentence') or '')[:300]} ({str(a.get('why') or '')[:200]})" for a in answer["against"] if isinstance(a, dict) and a.get("unproven") is True]
        unproven += _nothing_proven(s for s in _sentences(letter_lines(second)) if proves_nothing(s))
    faulty = [a for a in answer["against"] if not _in_first(a, first)]
    if doubts is not None:
        doubts += [f"{_plain(str(a.get('sentence') or ''))[:300]} ({str(a.get('why') or '')[:200]})" for a in answer["against"] if _in_first(a, first)]
    against = [f"{str(a.get('sentence') or '')[:300]} ({str(a.get('why') or '')[:200]})" if isinstance(a, dict) else str(a)[:300] for a in faulty]
    if trace is not None:
        wrong = [str(a.get("sentence") or "") if isinstance(a, dict) else str(a) for a in faulty]
        trace.update(failed=failed, said_at=said_at, dropped=[s for s in dropped if s not in failed], changed_at=changed_at, wrong=[*wrong, *(s for s in _sentences(letter_lines(second)) if proves_nothing(s))])
    out = []
    if changed:
        out.append("the short letter does not say these in full. Say each one whole, in short words, once:" + _listed(changed))
    if gone:
        out.append("these left the letter and are needed. Put each back in short words:" + _listed(gone))
    nothing = [_plain(s) for s in _sentences(letter_lines(second)) if proves_nothing(s)]
    if nothing:
        out.append("that a paper was not seen decides nothing. Say that the point is not yet confirmed and what is needed:" + _listed(nothing))
    if against:
        out.append("these sentences of the short letter are wrong. Set each right:" + _listed(against))
    return "\n".join(out) or None


def _in_first(found, first: dict) -> bool:
    """A fault the first letter has too, by the comparison's word; never an unproven decision. That the sentence stands in the first letter word for word is
    no proof: it may be wrong only because the sentence beside it was cut."""
    if not isinstance(found, dict) or found.get("in_first") is not True or found.get("unproven") is True:
        return False
    sentence = _as_written(_plain(_LABEL.sub("", str(found.get("sentence") or ""))))
    printed = [s for s in _sentences(letter_lines(first)) if _as_written(_plain(s)) == sentence]
    return bool(sentence) and not any(prints_its_quote(s) for s in printed)  # the first letter printed its source's words, the shorter does not: its own fault


def _units(obj: dict) -> dict[tuple[str, int], str]:
    """Each line of the letter by its field and place."""
    out = {(name, n): line for name in _LETTER for n, line in enumerate(_texts(obj, name), start=1)}
    position = obj.get("position")
    return out | {("position", n): line for n, line in enumerate(_texts(position, "proposal") if isinstance(position, dict) else [], start=1)}


#: The items a paragraph answers, in its heading: "Items 1 to 3, 5 and 6 - accepted".
_ITEMS = re.compile(r"^[\s*]{0,4}items?[ \t]{1,3}(\d{1,2}(?!\d)(?:[ \t]{0,3}(?:,|and|&|to|-|\u2013)[ \t]{0,3}(?:and[ \t]{1,3})?\d{1,2}(?![\w.])){0,12})", re.IGNORECASE)


def _items(line: str) -> set[int]:
    m = _ITEMS.match(_plain(line))
    said = re.sub(r"(\d+)\s*(?:to|-|\u2013)\s*(\d+)", lambda r: ",".join(map(str, range(int(r[1]), int(r[2]) + 1))) or r[1], m.group(1)) if m else ""
    return {int(n) for n in re.findall(r"\d+", said)}


def _by_items(old: dict, new: dict) -> tuple[dict, dict]:
    """The evaluation paragraphs of both letters that answer the same items, as one unit each; one that names none belongs to
    the one above it; those before the first item are one unit together."""
    none: tuple[set[int], list, list] = (set(), [], [])
    units: list[tuple[set[int], list, list]] = []
    for at, texts in ((1, old), (2, new)):
        last: set[int] = set()  # a paragraph that names no item goes on with the one above it
        for key in (k for k in texts if k[0] == "evaluation"):
            named = last = _items(texts[key]) or last
            if not named:
                none[at].append(key)
                continue
            same = [u for u in units if u[0] & named]
            joined = (named.union(*(u[0] for u in same)), [k for u in same for k in u[1]], [k for u in same for k in u[2]])
            joined[at].append(key)
            units = [*(u for u in units if u not in same), joined]
    units.insert(0, none)
    return tuple({k: ("evaluation", -n) for n, u in enumerate(units) for k in u[at]} for at in (1, 2))


def mixed(first: dict, second: dict, trace: dict[str, list]) -> dict | None:
    """No short letter passed whole: the short text of every paragraph the comparison found right, and the FIRST text, whole, of every paragraph it
    did not (scored on 23 Dec 2026: replies on several items went out 400 to 570 words long because one paragraph of the short letter failed). So
    each sentence of the first letter is there word for word, or was found said in a short paragraph that is used; no sentence found wrong is there.
    None when a fault has no place, or when nothing short is left. A field is taken paragraph by paragraph only when both texts have as many; the evaluation
    else by the items its paragraphs answer."""
    from .technical_query_reply_format import stances_of

    old, new = _units(first), _units(second)
    count = {name: (sum(k[0] == name for k in old), sum(k[0] == name for k in new)) for name in (*_LETTER, "position")}

    was_unit, now_unit = _by_items(old, new) if count["evaluation"][0] != count["evaluation"][1] else ({}, {})

    def unit(key: tuple[str, int], texts: dict) -> tuple[str, int]:
        if key[0] == "evaluation" and was_unit:
            return (was_unit if texts is old else now_unit)[key]
        return key if count[key[0]][0] == count[key[0]][1] and key[0] in ("evaluation", "resolution", "information_required") else (key[0], 0)

    def holding(texts: dict, words_: str) -> set[tuple[str, int]]:
        return {unit(k, texts) for k, line in texts.items() if words_.strip() and words_ in _plain_words(line)}

    whole: set[tuple[str, int]] = set()  # the units that keep their first text
    for sentence in trace.get("wrong") or []:
        at = holding(new, _plain_words(_LABEL.sub("", sentence)))
        if not at:
            return None
        whole |= at
    for sentence in trace.get("failed") or []:
        at = holding(old, _plain_words(sentence))
        if not at:
            return None
        whole |= at
    for places in trace.get("changed_at") or []:  # the short letter's own words on it go too, wherever they stand; not known where: nothing short is used
        at = [holding(new, w) for w in places]
        if not at or not all(at):
            return None
        whole |= set().union(*at)
    said = [*(trace.get("said_at") or [])]
    # a sentence the comparison found not needed by the contractor goes to the engineer's notes (`put_back`), as when the whole short letter is used: it
    # never brings its long paragraph back (measured on 23 Dec 2026: letters of 400 to 670 words)
    seen = {_as_written(s) for s in [*(trace.get("failed") or []), *(trace.get("dropped") or []), *(s for s, _w in said)]}
    said += [(s, [_plain_words(s)]) for s in _sentences(letter_lines(first)) if _as_written(s) not in seen]  # word for word in both letters
    said_at = [(holding(old, _plain_words(s)), [holding(new, w) for w in where]) for s, where in said]
    while True:  # a sentence said in a short paragraph that is not used takes its own first text back too
        more = {u for at, places in said_at if not at & whole and any(not place - whole for place in places) for u in at}
        if any(not at and any(not place - whole for place in places) for at, places in said_at):
            return None
        if not more - whole:
            break
        whole |= more
    short = {k for k in new if unit(k, new) not in whole}
    if not whole or not short or words([new[k] for k in short]) >= words([old[k] for k in old if unit(k, old) not in whole]):
        return None

    def used(name: str) -> list[tuple[bool, tuple[str, int]]]:
        """The lines of a field in order: (it is the first letter's, its place there). A paragraph the short letter dropped stands where the first had it."""
        before = [k for k in old if k[0] == name]
        order = list(dict.fromkeys(unit(k, new) for k in new if k[0] == name))
        last = None
        for u in dict.fromkeys(unit(k, old) for k in before):
            if u in whole and u not in order:
                order.insert(order.index(last) + 1 if last is not None else 0, u)
            last = u if u in order else last
        return [line for u in order for line in ([(True, k) for k in before if unit(k, old) == u] if u in whole else [(False, k) for k in new if k[0] == name and unit(k, new) == u])]

    given = _not_printed(second)
    shown = _units(given)

    def lines(name: str) -> list[str]:
        return [old[k] if of_first else shown[k] for of_first, k in used(name)]

    out = {**given, **{name: lines(name) for name in _LETTER}}
    out["next_step"] = " ".join(out["next_step"]) or None  # one sentence, not a list, in the reply's own form
    if ("position", 0) in whole:
        out["position"] = first.get("position")
    was, now = stances_of(first), stances_of(second)
    out["stances"] = [{"paragraph": n, "stance": s["stance"], "sources": sorted(s["sources"])} for n, (of_first, k) in enumerate(used("evaluation"), start=1)
                      if (s := (was if of_first else now).get(k[1]))]  # fmt: skip
    if _decisions(out) != _decisions(first):
        return None
    kept = {_as_written(s) for k, line in old.items() if unit(k, old) in whole for s in _pieces([line])}
    raw = {**out, **{name: [old[k] if of_first else new[k] for of_first, k in used(name)] for name in _LETTER},
           "basis": second.get("basis")}  # fmt: skip
    notes = [n for n in _texts(put_back(first, raw), "notes") if not (n.startswith(BEFORE) and _as_written(n[len(BEFORE):]) in kept)]
    return {**out, "notes": notes}


def _listed(lines: Iterable[str]) -> str:
    return "".join(f"\n- {line}" for line in dict.fromkeys(" ".join(line.split()) for line in lines))


def put_back(first: dict, second: dict) -> dict:
    """The second text, with every sentence of the first letter and its Basis, and every one of its notes that matters, that it does not have
    WORD FOR WORD, source mark and quoted words included (the letter prints them when the sentence does not say them), as a note in its own
    words: whatever the shortening took out or said otherwise, the engineer reads as it was (reviews of 23 Dec 2026: no rule on wording finds
    every lost condition, number or item, so the trace depends on none)."""
    notes = list(_texts(second, "notes"))
    left = Counter(_as_written(s) for s in _pieces([*_printed(second), *notes]))
    for sentence in _pieces(_printed(first)):  # every one: "Use 12 bolts." matters and has no duty word; the same words twice are two answers
        if left[_as_written(sentence)] > 0 and not prints_its_quote(sentence):
            left[_as_written(sentence)] -= 1
        else:
            notes.append(BEFORE + _DASH.sub("", sentence.strip()))
    kept = {_as_written(s) for s in _pieces([*_printed(second), *notes])}
    notes += [s.strip() for s in _pieces(_texts(first, "notes")) if _weighs(s) and _as_written(s) not in kept]
    return {**second, "notes": list(dict.fromkeys(notes))}


def _printed(obj: dict) -> list[str]:
    """Every line of the reply that is not a note. The reply prints a position's basis only under its proposal (`assemble`)."""
    position = obj.get("position")
    proposed = isinstance(position, dict) and _texts(position, "proposal")
    return [*letter_lines(obj), *_texts(obj, "basis"), *(_texts(position, "basis") if proposed else [])]


def _pieces(lines: list[str]) -> list[str]:
    """The sentences, also one that is only a source mark."""
    from .answer import _segments

    return [s for line in lines for s in _segments(line) if re.search(r"\w", s)]


def _as_written(sentence: str) -> str:
    return " ".join(sentence.split()).strip(" .;-")


#: For the reply written once more from its sources: what the comparison found in the first one.
AGAIN = (
    "\n\nA CHECKING ENGINEER READ YOUR FIRST REPLY TO THIS QUESTION AND FOUND DECISIONS WHOSE SOURCE SAYS SOMETHING ELSE:{said}\n"
    "Write the whole reply again from the sources above. For each of these points look in every source for the words that decide it. Decide "
    "by them and cite them; words that support the decision in general are enough. Only when no source bears on it, do not "
    "decide that fact: say that it is not yet confirmed and what is needed (stance not_yet_confirmed). STILL give the contract's rule that is written for this case, with its citation, when it decides "
    "what the contractor does either way: the order of precedence, an earlier COMPANY answer. Leave out a rule whose condition nobody says is met. "
    "BEGIN with COMPANY's answer to the request itself: yes, no, or yes for one part and no for the other, as the rule that is written for this case gives it. A fact "
    "that is still open is said after that answer and never takes its place; only when no source decides the request at all, say that first. "
    "Every other point is answered in full, as before."
)
#: Opens the note on a decision that stands in the letter although the comparison found it not proven: it holds approval until the decision is
#: corrected, or the engineer takes the note out (`technical_query_auto.approval_reasons`).
UNPROVEN = "Check this decision first, its source may not prove it: "
#: Opens the note on another sentence of the letter that the comparison doubts, in the first letter as in the shorter one.
DOUBT = "Look at this sentence, the check of the reply doubts it: "
#: Opens the note on a decision of the first answer that was decided again from the sources.
DECIDED_AGAIN = "Decided again from the sources, because the first answer to this was not proven: "


def better(text: str, question: str, ask: Callable[..., str], again: Callable[[str], str] | None = None, redone: Iterable[str] = ()) -> str:
    """The reply's object after the second look, as text; the first text when nothing is wrong with it, when no second text may be used, or
    when the step itself fails (said in the log by its kind). `ask(system, prompt, schema=None)`: the same Claude app, under the same send
    gate; no schema means the reply's own. `again(finding)`: the first request once more, its sources included, with what was found: asked once at
    most, when a decision of the reply is not proven. `redone`: `text` is that second reply, and this was found in the first one: it is always
    compared with its sources too, and a note says what was decided again."""
    from . import errors
    from .aim_review.prompts import parse_json
    from .config import settings
    from .technical_query_reply_format import KEYS

    if not settings.technical_query_second_look_enabled:
        return text
    read = parse_json(text or "", KEYS)
    if not isinstance(read, dict) or not _texts(read, "evaluation"):
        return text  # said by the reader of the reply (`Unreadable`)
    first = marks_inside(read)
    found = faults(first)
    redone = list(redone)
    if redone:
        read = {**read, "notes": [*(DECIDED_AGAIN + u for u in redone), *_texts(read, "notes")]}
        first = marks_inside(read)
        text = json.dumps(first, ensure_ascii=False)
    if len(_sentences(letter_lines(first))) > MAX_SENTENCES or not (found or redone):
        return _said_unproven(first, redone) if redone else text
    refusal, last = None, None
    nearest: tuple[dict, dict, list[str]] | None = None  # the last short text code let through, what the comparison found in it, its doubts
    judged = not redone  # a second reply whose decisions no comparison has read: what was found in the first one stands for it
    opened = _nothing_proven(found.get("unproven", []))  # the decisions found not proven: by code at once, else by the comparison

    def renewed() -> str | None:
        """The reply written once more from its sources with what was found, looked at in its turn; None when that is not possible (again)."""
        nonlocal again
        if not opened or again is None:
            return None
        log.warning("technical query second look: %d decision(s) not proven, the reply is written again from its sources", len(opened))
        new, again = _readable(again(AGAIN.format(said=_listed(opened)))), None
        return better(new, question, ask, redone=opened) if new is not None else None

    for attempt in range(1, TRIES + (0 if redone else 1)):  # the second reply took its own time already
        try:
            if (new := renewed()) is not None:
                return new
            if not found:  # a second reply with nothing for the writer to do: its decisions are still held against their sources
                compared(question, first, first, ask, unproven=opened)
                judged = True
                if not opened:
                    return text
                found = {"unproven": opened}
            second = parse_json(ask(SYSTEM, request(question, first, found, refusal, last)) or "", KEYS)
            unproven: list[str] = []
            doubts: list[str] = []
            if not isinstance(second, dict):
                refusal, last = "it was not the JSON object asked for.", None
            else:
                last = second = marks_inside(second)
                refusal = refused(first, second, bool(opened))
                if refusal is None:
                    trace: dict[str, list] = {}
                    refusal = compared(question, first, second, ask, opened, unproven, doubts, trace)
                    judged = True
                    nearest = (second, trace, doubts)
            if refusal is None:
                log.warning("technical query second look: used at try %d, letter %d to %d words, found %s", attempt, words(letter_lines(first)),
                         words(letter_lines(second)), {k: len(v) for k, v in found.items()})  # fmt: skip
                # said in the letter itself when the one point found was opened and its sentence is gone. Else each one found stands noted, also one that may be right now
                stands = tuple(_plain_words(s) for s in _sentences(letter_lines(second)))
                gone = len(opened) == 1 and _open_points(second) > _open_points(first) and not any(_plain_words(_LABEL.sub("", u)).startswith(stands) for u in opened)
                kept = [] if gone else opened
                used = _not_printed(put_back(first, second))
                return _said_unproven({**used, "notes": [*(DOUBT + d for d in dict.fromkeys(doubts)), *_texts(used, "notes")]}, kept)
            opened = list(dict.fromkeys([*opened, *unproven]))
            if (new := renewed()) is not None:
                return new
        except Exception as exc:  # noqa: BLE001 - the first reply stands, whole; the kind of failure is logged
            return errors.fell_back("technical_query_second_look: the second look did not finish; the first reply stands", exc, _said_unproven(first, opened or redone))
        if unproven:
            refusal += ("\nThe sources do not prove these decisions. Say of each that it is not yet confirmed and what is needed, with the stance not_yet_confirmed:"
                        + _listed(unproven))
        log.warning("technical query second look: try %d not used (%s)", attempt, _kinds(refusal))
    try:
        part = mixed(first, *nearest[:2]) if nearest is not None else None
        if part is not None and (gone := must_stay(question, first, part)):  # said only in a short paragraph that is not used: its own first words come back
            part = mixed(first, nearest[0], {**nearest[1], "failed": [*nearest[1]["failed"], *gone]})
            part = None if part is None or must_stay(question, first, part) else part
    except Exception as exc:  # noqa: BLE001 - the first reply stands, whole; the kind of failure is logged
        return errors.fell_back("technical_query_second_look: the short text was not used by paragraph; the first reply stands", exc, _said_unproven(first, opened))
    if part is not None:
        log.warning("technical query second look: the short text used for part of the letter, %d to %d words", words(letter_lines(first)), words(letter_lines(part)))
        return _said_unproven({**part, "notes": [*(DOUBT + d for d in dict.fromkeys(nearest[2])), *_texts(part, "notes")]}, opened)
    return _said_unproven(first, opened if judged else list(dict.fromkeys([*redone, *opened])))


def _kinds(refusal: str) -> str:
    """The kinds of a refusal with their counts, never a word of the reply: our own heads only, each with how many sentences it lists."""
    said: list[list] = []
    for line in refusal.splitlines():
        if line.startswith("- ") and said:
            said[-1][1] += 1
        elif line.strip():
            said.append([" ".join(line.split(":")[0].split(".")[0].split()[:12]), 0])
    return "; ".join(f"{head} ({n})" if n else head for head, n in said)


def once_more(again: Callable[[str], str], found: Iterable[str]) -> str | None:
    """The reply written once more from its sources with what was found in it, or None when it cannot be read."""
    return _readable(again(AGAIN.format(said=_listed(found))))


def _nothing_proven(sentences: Iterable[str]) -> list[str]:
    return [f"{_plain(s)} (that a paper was not seen decides nothing)" for s in sentences]


def _readable(text: str) -> str | None:
    from .aim_review.prompts import parse_json
    from .technical_query_reply_format import KEYS

    obj = parse_json(text or "", KEYS)
    return text if isinstance(obj, dict) and _texts(obj, "evaluation") else None


def _said_unproven(obj: dict, unproven: list[str]) -> str:
    """The reply that is used, with a first note on each decision found not proven: never silent about it."""
    notes = [*(UNPROVEN + u for u in dict.fromkeys(unproven)), *_texts(obj, "notes")]
    return json.dumps({**obj, "notes": notes} if unproven else obj, ensure_ascii=False)
