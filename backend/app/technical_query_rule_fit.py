"""DOES THE RULE FIT THIS CASE? A right quotation never proves a right decision (owner's review, 23 Dec 2026: a letter used the contract's rule for a
stricter design paper where a standard was the stricter one, and named an offshore standard for an onshore item; every quote was true).

The connected Claude app is asked once, as a task of its own, about the decisions of a finished letter that rest on a rule which chooses or limits: an
order of precedence, "the most stringent", a cost or time rule with its condition, a standard for one place, service or kind of equipment. For each it
copies the words that show what the rule is written for and that this case is such a case. Code checks that both are really in the sources or in the
query: without them the rule is NOT SHOWN to fit, whatever the app says.
  * the words show another case: the reply is written once more from its sources with that said; when it still stands, it holds approval;
    a reply that was decided first (`technical_query_decide`) is never written again: what was found is the note that holds approval;
  * a decision that shows no source, whose rule fits: the rule's own copied words become its source (the letter's words do not change; the quote check
    reads them like every other quotation);
  * not shown: the letter stands, and a note holds approval until the engineer has looked.
Same app, same send gate as the reply, no other engine, USD 0. Nothing of a letter is logged but counts.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable

log = logging.getLogger(__name__)

#: A letter with none of these, and no standard named, rests on no such rule: nothing is asked. Wide on purpose: it costs one question to the app.
_RESTS_ON_A_RULE = re.compile(
    r"\b(?:precedence|priority|prevail\w*|govern\w*|stringent|strict(?:er|est)|onerous|demanding|supersed\w*|offshore|onshore|rank\w*|change order|compensation|costs?|"
    r"schedule impact|extension of time|contract price|waiver|appl(?:y|ies|icable)|compl(?:y|ies|iance))\b", re.IGNORECASE)  # fmt: skip
#: A sentence that surely decides by a rule which chooses: the app must have listed at least one decision then, and a "yes" needs the words that show the case.
_CHOOSES = re.compile(
    r"\b(?:precedence|priority|prevail\w*|govern\w*|supersed\w*|rank(?:s|ed|ing)?|overrid\w*|overrul\w*|stringent|onerous|demanding|strict(?:er|est)|"
    r"(?:higher|highest|tighter|tightest)[ ](?:requirement|standard|limit|value)|controls(?=[ ](?:over|here|in this)\b|\s*[.,;]|\s*$)|comes?[ ](?:first|before))\b", re.IGNORECASE)  # fmt: skip
#: The rules for the stricter paper: not shown to fit, the letter is better without them, and is written once more.
_STRICTEST = re.compile(r"\b(?:stringent|onerous|demanding|strict(?:er|est)|overrid\w*)\b", re.IGNORECASE)
#: Two papers are said to agree: without the text of both nobody can say so.
_AGREES = re.compile(r"\b(?:no (?:real )?conflict|(?:do|does) not conflict|(?<!not )(?<!not yet )confirmed|(?<!not )consistent|(?<!not )in line with|complies)\b", re.IGNORECASE)
#: Told to the writer only, never in a note.
NOT_HELD = " Look for the text of that paper in all your sources and in the query's attachments; when it is there, compare it and cite it. When it is not, do not say that it agrees or is confirmed, and never say in your own words what it holds or leaves out: say what the contract or the standard requires, begin what the contractor reports of that paper with \"According to the contractor\", and say that the paper is still to be checked against it. When the contractor reports only that it leaves a requirement out, that is no conflict: keep the decision, said that way."
LEAVE_OUT = " Leave this rule out, or say on what it depends, unless a source shows that it is written for this case."
#: The passages in which a paper says what it is for.
_SCOPE = re.compile(r"\b(?:scope|applies|apply|applicable|applicability|excludes?|excluded|does not cover|covers|in case of conflict|precedence|days)\b", re.IGNORECASE)
#: The only decisions a rule's words may be put behind as their source: which paper governs, and that there is no conflict. The WHOLE sentence must be made of
#: these words, so nothing else can ride along ("... and COMPANY has no objection"): an acceptance, a cost or a time never gets a source this way.
_NAMES = (r"(?:(?:the|this|these|both|all|two|of|in|and|or|with|between|contract|company|design|feed|project|scope|work|standards?|specifications?|procedures?|papers?|documents?|"
          r"requirements?|schedules?|attachments?|appendix|annex|clauses?|sub-?clauses?|sections?|paragraphs?|tables?|rev(?:ision)?\.?|(?>[a-z]{0,6}-?[a-z]{0,3}-?\d[\w./-]{0,20})|[A-Z])[ ,]{1,2}){1,24}")
_WHICH_GOVERNS = re.compile(
    rf"[\W\d]*(?:there is no (?:real )?conflict (?:between {_NAMES}|with {_NAMES})?|{_NAMES}(?:do not|does not) conflict |"
    rf"{_NAMES}(?:governs?|prevails?|takes? (?:precedence|priority)) (?:over {_NAMES}|(?:for|in) this (?:case|item|equipment) )?)", re.IGNORECASE)  # fmt: skip
#: A conditional sentence with one of these still needs the words that show this case.
_OTHER_DECISION = re.compile(
    r"\b(?:accept\w*|agree\w*|approv\w*|permit\w*|allow\w*|proceed\w*|waiv\w*|reject\w*|costs?|pay\w*|price\w*|charg\w*|expense\w*|compensat\w*|reimburs\w*|chang\w*|"
    r"variation\w*|days?|delay\w*|extension\w*|schedule impact|propos\w*|deviat\w*|objection\w*|claim\w*|entitle\w*|consent\w*|grant\w*|may|can|ok|okay)\b", re.IGNORECASE)  # fmt: skip
#: A sentence that states its own condition decides nothing for a case in which the condition is not met.
_CONDITION = re.compile(r"\b(?:if|where|when|unless|provided that|to the extent|in case of any|for any conflict)\b[ ]\w", re.IGNORECASE)
_BLOCK = re.compile(r"^\[S(\d{1,3})\] \(", re.MULTILINE)
MAX_SOURCE_CHARS, MAX_SCOPE_BLOCKS = 60_000, 12
#: Opens the note on a decision whose rule was not shown to fit; it holds approval until the engineer has looked and takes it out.
NOT_SHOWN = "Check first that this rule fits this equipment, place and case, it was not shown: "
NOT_RUN = "The check that each contract rule fits this case did not finish. Look at the rules this letter uses."

SYSTEM = (
    "You are the checking engineer. A colleague wrote COMPANY's letter to a contractor. Every quotation in it is true. You check ONE thing: is each rule used "
    "for the case it is WRITTEN FOR? Return the object only.\n"
    "`decisions`: one entry for each sentence of the LETTER that decides something by a rule which chooses or limits: an order of precedence, a most stringent "
    "requirement, a cost, time or compensation rule, or a standard or clause that is written for one place, service, material or kind of equipment; and one for each "
    "sentence without a source mark that gives COMPANY's decision (confirmed, not accepted, no conflict, which paper governs): its rule is the source passage "
    "that decides it. No entry for any other sentence.\n"
    "- `n`: the number of that sentence in the letter.\n"
    "- `rule_words`: the words of a SOURCE that say which case the rule is for (its scope, its condition, which papers it ranks), copied exactly, four words or more.\n"
    "- `case_words`: the words of the QUERY or of a SOURCE that show what this case is (which equipment, where, which paper is the stricter one, whether the "
    "condition is met), copied exactly, four words or more. Empty when nothing given shows it.\n"
    "- `fits`: yes when those words show that this case is one the rule is written for and its conditions are met; no when they show another case (a rule "
    "for a stricter design paper used where the standard is the stricter one; a standard for one place used at another; a rule for a notice given in time "
    "used for a late one); not_shown when what is given does not show it, for example a date nobody gives.\n"
    "- `why`: at most 25 words: what the rule is for, and what this case is.\n"
    "- `missing`: only for not_shown: the one fact that is missing, at most 12 words, in the SAME words for every sentence that waits for the same fact; else empty. `paper`: only when that fact stands in a paper that is not among the SOURCES: its name and number; else empty.\n"
    "A rule whose own words hold an exception or a condition (\"except as\", \"unless\") fits only when what is given shows what the exception points to and that this case is "
    "not in it: look for it among ALL the sources. When they do not show it, it is not_shown, and `missing` is what the exception points to.\n"
    "A sentence that says two papers agree or do not conflict, or that a paper is confirmed or complies, needs the words of BOTH papers. What the query says "
    "about a paper is not that paper's text: when the paper's own words stand neither among the SOURCES nor as attached text in the QUERY, it is not_shown, and `missing` is the text of that paper.\n"
    "A sentence that itself says what the outcome depends on (\"if the notice was given in time ...\", \"where the standard gives no rule ...\") is yes, with that "
    "condition as `case_words`. The title of a project alone never shows where an item stands: that is not_shown, never no. The contract's own "
    "scope of work does show that the items in it are inside that scope. A sentence that only "
    "reports what a data sheet or the query says decides nothing: no entry. A decision that also names another rule which does "
    "fit is still no when the rule it rests on first does not."
)
SCHEMA = {
    "type": "object", "required": ["decisions"],
    "properties": {"decisions": {"type": "array", "items": {"type": "object", "required": ["n", "rule_words", "case_words", "fits", "why", "missing"], "properties": {
        "n": {"type": "integer"}, "rule_words": {"type": "string"}, "case_words": {"type": "string"},
        "fits": {"type": "string", "enum": ["yes", "no", "not_shown"]}, "why": {"type": "string"}, "missing": {"type": "string"}, "paper": {"type": "string"}}}}},
}  # fmt: skip
#: Asked in the same request for a letter written from decisions, which has no other comparison with its sources (`technical_query_decide`).
PROVED = (
    "\n`unproven`: one entry for each sentence of the LETTER that gives a decision on something the query asks while the words of its source mark CONTRADICT it, or are "
    "about another item, area or stage, or its reason is only that a paper was not seen. A source that supports the decision in general is NOT unproven. "
    "`n`: its number; `why`: at most 25 words. With nothing to say, an empty list."
)
WITH_PROVED = {"type": "object", "required": ["decisions", "unproven"], "properties": {**SCHEMA["properties"], "unproven": {
    "type": "array", "items": {"type": "object", "required": ["n", "why"], "properties": {"n": {"type": "integer"}, "why": {"type": "string"}}}}}}  # fmt: skip


def for_notes(told: str) -> str:
    """What was found, without the words that are for the writer only."""
    return told.replace(LEAVE_OUT, "").replace(NOT_HELD, "")


def _conditional(said: str) -> bool:
    """The sentence says itself for which case it holds. "... governs, unless COMPANY says otherwise" states no case."""
    return bool(_CONDITION.search(re.sub(r"\bunless\b", " ", said, flags=re.IGNORECASE)))


def _paper(block: str) -> str:
    """The paper a source block is from: its opening line up to the page, or up to the first comma where no page is given."""
    head = block.split("(", 1)[-1].split("\n", 1)[0]
    return re.split(r"[,;] pages?\b", head, maxsplit=1)[0].strip().casefold() if re.search(r"[,;] pages?\b", head) else head.split(",", 1)[0].strip().casefold()


def _short(text: object, most: int) -> str:
    """One line of a note: no source marks (half a mark reads as damage), and a cut is seen."""
    line = " ".join(re.sub(r"\[S\d{1,3}[^\]]*\]?", "", str(text or "")).split())
    return line if len(line) <= most else line[: most - 4].rsplit(" ", 1)[0] + " ..."


def blocks_of(prompt: str) -> dict[int, str]:
    """{source number: its whole block} of a reply's request."""
    starts = [(int(m.group(1)), m.start()) for m in _BLOCK.finditer(prompt)]
    end = prompt.rfind("\n\nQuestion: ")
    end = end if end > 0 else len(prompt)
    return {n: prompt[at : (starts[k + 1][1] if k + 1 < len(starts) else end)].strip() for k, (n, at) in enumerate(starts)}


def sources_for(prompt: str, cited: set[int], named: str = "") -> str:
    """The cited sources of the reply's own request, whole, those of a standard the letter names (`named`) without citing it, the places where those same papers
    say what they are for, and then every other source as far as there is room: the exception that turns a decision often stands in a clause nobody cited."""
    blocks = blocks_of(prompt)
    cited = cited & blocks.keys() or set(blocks)  # a letter that shows no source: all of them, as far as there is room
    from .standard_ids import cited_standards, same_standard

    ids = cited_standards(named)
    uncited = [n for n, b in blocks.items() if n not in cited and any(same_standard(i, h) for i in ids for h in cited_standards(b.split("\n", 1)[0].replace("_", " ")))][:MAX_SCOPE_BLOCKS] if ids else []
    papers = {_paper(blocks[n]) for n in {*cited, *uncited}}
    scope = [n for n, b in blocks.items() if n not in cited and n not in uncited and _paper(b) in papers and _SCOPE.search(b)][:MAX_SCOPE_BLOCKS]
    out, room = [], MAX_SOURCE_CHARS
    first = [*(n for n in blocks if n in cited), *uncited, *scope]
    for n in [*first, *(n for n in blocks if n not in first)]:
        if len(blocks[n]) > room:
            continue
        out.append(blocks[n])
        room -= len(blocks[n])
    return "\n\n".join(out)


def _papers(text: str) -> set[str]:
    """The documents' own numbers in a text: letters and digits, never a clause or a value; also of a series the reader of standards does not know."""
    from .technical_query_second_look import numbers, values

    return {c for c in numbers(text) - values(text) if re.search(r"[A-Z]", c)}


def _rests(letter: list[str]) -> bool:
    """A sentence of the letter may decide by a rule which chooses or limits, or names a standard or any other numbered paper (23 Dec 2026: a letter that named
    only papers with a letter behind their number was not looked at, and did not say so)."""
    from .standard_ids import cited_standards
    from .technical_query_second_look import _plain

    return any(_RESTS_ON_A_RULE.search(_plain(s)) or _CHOOSES.search(_plain(s)) or cited_standards(_plain(s)) or _papers(_plain(s)) for s in letter)


def not_looked_at(text: str) -> str:
    """A whole reply that takes the place of a looked-at one without a look of its own (the one correction of its quotes): when it rests on such
    a rule it says so, and is held like a check that did not finish (review of 23 Dec 2026: the note of the first reply was lost with it)."""
    from .aim_review.prompts import parse_json
    from .config import settings
    from .technical_query_reply_format import KEYS
    from .technical_query_second_look import _sentences, letter_lines

    obj = parse_json(text or "", KEYS)
    if not settings.technical_query_rule_fit_enabled or not isinstance(obj, dict) or not _rests(_sentences(letter_lines(obj))):
        return text
    return _noted(text, [NOT_RUN])


def _sentence(letter: list[str], n: object) -> str:
    """The sentence of the letter with this number, as the contractor reads it; empty when there is none."""
    from .technical_query_second_look import _plain

    m = re.fullmatch(r"\s*(\d{1,4})(?:\.0)?\s*", str(n))
    return _plain(letter[int(m.group(1)) - 1]) if m and 0 < int(m.group(1)) <= len(letter) else ""


def _same_fact(one: str, other: str) -> bool:
    """Two missing facts in slightly different words are one ("the date of the notice", "date the notice was given"): one remark for each fact."""
    a, b = ({w for w in re.findall(r"[a-z0-9][a-z0-9.-]+", t) if len(w) > 3 or any(c.isdigit() for c in w)} for t in (one, other))
    return one == other or (bool(a and b) and 3 * len(a & b) >= 2 * min(len(a), len(b)) and len(a & b) >= 2 and {w for w in a if re.search(r"\d", w)} == {w for w in b if re.search(r"\d", w)})


def _reported(said: str, missing: str, letter: list[str]) -> bool:
    """The judged sentence itself, or one that names the paper that is missing, says that it rests on the contractor's report."""
    from .standard_ids import cited_standards, same_standard
    from .technical_query_second_look import _plain

    ids, codes = cited_standards(missing), _papers(missing)
    names = [s for s in map(_plain, letter) if codes & _papers(s) or any(same_standard(i, c) for i in ids for c in cited_standards(s))]
    return any("according to the contractor" in s.casefold() for s in [said, *names])


def _remarks(unshown: list[str]) -> list[str]:
    """The engineer's notes on what was not shown: they hold approval, but not where the only thing missing is a paper that is not held."""
    from .technical_query_complete import PAPER_NOT_HELD

    return [u if u.startswith(PAPER_NOT_HELD) else NOT_SHOWN + u for u in dict.fromkeys(unshown)]


def look(text: str, question: str, prompt: str, ask: Callable[..., str], unproven: list[str] | None = None) -> tuple[list[str], list[str], dict[str, tuple[int, str]], list[str]] | None:
    """(the decisions whose rule is for another case, those whose rule was not shown to fit), each with its reason, and the source and words of the rule
    for each fitting decision that shows none, and what the writer is told of a choosing rule (precedence, most stringent) not shown to fit; None when nothing
    was asked. `unproven`: a list to fill, in the same one request, with the decisions whose own source does not prove them."""
    from .aim_review.prompts import parse_json
    from .config import settings
    from .model_evidence import claim_quote_verified
    from .technical_query_complete import PAPER_NOT_HELD, truly_not_held
    from .technical_query_reply_format import KEYS
    from .technical_query_second_look import _marks, _plain, _sentences, letter_lines

    obj = parse_json(text or "", KEYS)
    if not isinstance(obj, dict):
        return None
    letter = _sentences([line for line in letter_lines(obj) if not line.lower().startswith("numbers compared")])
    if not _rests(letter):
        return None
    sources = sources_for(prompt, {n for n, _words in _marks(obj)}, " ".join(map(_plain, letter)))
    asked = f"THE QUERY:\n{question.strip()}\n\nTHE SOURCES:\n{sources}\n\nTHE LETTER:\n" + "\n".join(f"{n}. {s}" for n, s in enumerate(letter, 1))
    answer = parse_json(ask(*((SYSTEM, asked, SCHEMA) if unproven is None else (SYSTEM + PROVED, asked, WITH_PROVED))) or "", frozenset({"decisions"}))
    if not isinstance(answer, dict) or not isinstance(answer.get("decisions"), list):
        raise ValueError("the rule check gave no object")
    if unproven is not None:
        if not isinstance(answer.get("unproven"), list):
            raise ValueError("the rule check did not say which decisions are not proven")
        for u in answer["unproven"]:
            u = u if isinstance(u, dict) else {}
            unproven.append(f"{_short(_sentence(letter, u.get('n')), 300) or 'a decision of this letter'} ({_short(u.get('why'), 240) or 'no reason given'})")
    wrong, proofs, loose = [], {}, []
    looked_for: dict[str, bool] = {}  # {a paper the check misses: code found that it is truly not held}
    unshown: dict[str, list[str]] = {}  # one note for each missing fact, however many sentences wait for it
    blocks = [(int(m.group(1)), part) for part in re.split(r"\n\n(?=\[S\d{1,3}\] \()", sources) if (m := _BLOCK.match(part))]
    for d in answer["decisions"]:
        d = d if isinstance(d, dict) else {}
        said = _sentence(letter, d.get("n"))
        n = int(float(str(d.get("n")))) if said else 0
        words = [str(d.get(k) or "") for k in ("rule_words", "case_words")]
        case = claim_quote_verified(words[1], f"{question}\n{sources}") and words[0].split() != words[1].split()
        shown = claim_quote_verified(words[0], sources) and (case or (d.get("fits") == "yes" and (not _CHOOSES.search(said) or (_conditional(said) and not _OTHER_DECISION.search(said)))))
        line = f"{_short(said, 300) or 'a decision of this letter'} ({_short(d.get('why'), 240) or 'no reason given'})"
        if d.get("fits") == "no" and shown and said:
            wrong.append(line)
        elif not (d.get("fits") == "yes" and shown and said):
            fact = _short(d.get("missing"), 120).casefold() or line
            paper = _short(d.get("paper"), 120) if said and d.get("fits") == "not_shown" else ""
            if paper and paper not in looked_for:
                looked_for[paper] = settings.technical_query_decide_first_enabled and truly_not_held(paper)  # goes live with the deciding engine
            fact = PAPER_NOT_HELD + paper if looked_for.get(paper) else fact
            unshown.setdefault(fact if looked_for.get(paper) else next((known for known in unshown if not known.startswith(PAPER_NOT_HELD) and _same_fact(known, fact)), fact), []).append(line)  # also a finding on a sentence that is not there: said, never dropped
            if _AGREES.search(said) and re.search(r"\btext\b", str(d.get("missing") or ""), re.IGNORECASE):
                if _reported(said, str(d.get("missing")), letter):
                    continue  # the letter says already whose report it rests on: noted for the engineer, nothing to write again
                loose.append(line + NOT_HELD + (LEAVE_OUT if _STRICTEST.search(said) else ""))
            elif _STRICTEST.search(said):
                loose.append(line + LEAVE_OUT)
        elif case and _WHICH_GOVERNS.fullmatch(said.replace("*", "").rstrip(" .") + " ") and not re.search(r"\[[ \t]{0,3}S\d", letter[n - 1]) and not re.search(r"[\[\]\"\u201c\u201d\n]", words[0]):
            at = [number for number, block in blocks if claim_quote_verified(words[0], block)]
            if at:
                proofs[letter[n - 1]] = (at[0], " ".join(words[0].split()))
    listed = {str(d.get("n")).strip().split(".")[0] for d in answer["decisions"] if isinstance(d, dict)}
    left = [_plain(s) for n, s in enumerate(letter, 1) if str(n) not in listed and _CHOOSES.search(_plain(s)) and not _conditional(_plain(s))]
    if left:  # the app passed over a sentence that says which paper wins: said in one note, never silent
        unshown["left out"] = [f"{_short(s, 300)} (the check named no rule for it)" for s in left]
    log.warning("technical query rule check: %d decision(s) by a rule, %d for another case, %d not shown", len(answer["decisions"]), len(wrong), sum(map(len, unshown.values())))
    return wrong, [(f"{fact}. It would show: " if fact.startswith(PAPER_NOT_HELD) else "") + " / ".join(dict.fromkeys(lines)) for fact, lines in unshown.items()], proofs, loose


def _with_proofs(text: str, proofs: dict[str, tuple[int, str]]) -> str:
    """The reply with the source of its rule put behind each decision that showed none, before its full stop; no word of the letter changes."""
    from .aim_review.prompts import parse_json
    from .technical_query_reply_format import KEYS
    from .technical_query_second_look import NOT_PRINTED

    obj = parse_json(text or "", KEYS)
    if not proofs or not isinstance(obj, dict):
        return text

    def put(value):
        if isinstance(value, list):
            return [put(v) for v in value]
        if isinstance(value, dict):
            return {k: put(v) for k, v in value.items()}
        if isinstance(value, str):
            for sentence, (n, words) in proofs.items():
                body = sentence.rstrip()
                bare = body.rstrip(".!?*")
                whole = [m for m in re.finditer(re.escape(body) + r"(?=\s|$)", value) if re.search(r"(?:^[\s>*#\-]*(?:\d{1,2}[.)])?[\s*]*|[.!?:;)*][\s*]+)$", value[: m.start()][-12:])]
                if len(whole) == 1 and bare:
                    value = value[: whole[0].start()] + f'{bare} [S{n}{NOT_PRINTED}"{words}"]{body[len(bare):]}' + value[whole[0].end() :]
        return value

    return json.dumps({k: put(v) if k not in ("notes", "basis") else v for k, v in obj.items()}, ensure_ascii=False)


def checked(text: str, question: str, prompt: str, ask: Callable[..., str], again: Callable[[list[str]], str | None]) -> str:
    """The reply's object as it may stand: written once more when a rule was used for another case (`again`: the new object, looked at like the first, or
    None), and with a first note on each decision still not shown. The first reply stands when the step itself fails, and a note says so."""
    from . import errors
    from .config import settings
    from .technical_query_second_look import UNPROVEN

    if not settings.technical_query_rule_fit_enabled:
        return text
    wrong: list[str] = []
    unshown: list[str] = []  # both stand as found until the letter written again has been looked at: a failure in between never loses it

    def held() -> list[str]:
        return [*(UNPROVEN + w for w in dict.fromkeys(wrong)), *_remarks(unshown)]

    try:
        found = look(text, question, prompt, ask)
        if found is None:
            return text
        wrong, unshown = found[0], found[1]
        if (wrong or found[3]) and (new := again([*wrong, *found[3], *_unproven(text)])) is not None:
            text = new
            found = look(text, question, prompt, ask) or ([], [], {}, [])
            wrong, unshown = found[0], found[1]
    except Exception as exc:  # noqa: BLE001 - the reply stands, and says that this check did not finish; the kind of failure is logged
        return errors.fell_back("technical_query_rule_fit: the rule check did not finish; the reply stands", exc, _noted(text, [*held(), NOT_RUN]))
    return _noted(_with_proofs(text, found[2]), held())


#: The kinds of rule a sentence may decide by; the words of one kind say the same, so a decision may be said with another of them. The first two choose a
#: paper. A change order, a claim or more time is never the same as the plain cost position, which every conflict query has.
_KINDS = tuple(re.compile(rf"\b(?:{words})\b", re.IGNORECASE) for words in (
    r"precedence|priority|prevail\w*|govern\w*|supersed\w*|rank(?:s|ed|ing)?|overrid\w*|overrul\w*|controls|comes?[ ](?:first|before)|instead of|in place of",
    r"stringent|onerous|demanding|strict(?:er|est)|(?:higher|highest|tighter|tightest)[ ](?:requirement|standard|limit|value)",
    r"costs?|contract price|charges?|expense", r"schedule impact", r"change orders?|variations?|variation orders?", r"compensat\w*|claim\w*|entitle\w*|reimburs\w*|pay(?:s|ing|ment)?|company['\u2019]?s? (?:expense|cost|account)",
    r"extension of time|(?:extra|more|additional) time|time for completion|completion date|extend(?:s|ed)?", r"waivers?|waived?", r"offshore", r"onshore", r"later|latest|newer|newest"))  # fmt: skip


def _undecided(text: str, decisions: str) -> list[str]:
    """The sentences of the letter that bring in a rule the looked-at decisions do not have: a kind of rule or a standard none of them names, or a rule that chooses
    a paper which no single decision states, or states the other way round. The look read the decisions, so nobody has looked at these."""
    from .aim_review.prompts import parse_json
    from .standard_ids import cited_standards, same_standard
    from .technical_query_reply_format import KEYS
    from .technical_query_second_look import (
        _plain,
        _plain_words,
        _sentences,
        letter_lines,
    )

    def of(source: str) -> list[str]:
        obj = parse_json(source or "", KEYS)
        return [_plain(s) for s in _sentences(letter_lines(obj))] if isinstance(obj, dict) else []

    def kinds(said: str) -> set[int]:
        return {n for n, kind in enumerate(_KINDS) if kind.search(said)}

    def content(said: str) -> set[str]:
        return {w for w in _plain_words(said).split() if len(w) > 3 or any(c.isdigit() for c in w)}

    def sides(said: str) -> tuple[set[str], set[str]]:
        m = _KINDS[0].search(said)
        return (content(said[: m.start()]), content(said[m.end() :])) if m else (set(), set())

    def states(decision: str, said: str) -> bool:
        words, (first, _), (won, lost) = content(said), sides(said), sides(decision)
        return kinds(said) & {0, 1} <= kinds(decision) and 2 * len(words & content(decision)) >= len(words) and len(first & (lost - won)) <= len(first & (won - lost))

    decided = of(decisions)
    known, names = kinds(" \n ".join(decided)), cited_standards(" \n ".join(decided))
    return [s for s in dict.fromkeys(of(text)) if kinds(s) - known or any(not any(same_standard(str(c), str(n)) for n in names) for c in cited_standards(s))
            or (kinds(s) & {0, 1} and not any(states(d, s) for d in decided))]  # fmt: skip


def beside(decisions: str, question: str, prompt: str, ask: Callable[..., str]) -> Callable[[str], str]:
    """The same look for a reply that is decided first, begun on its decisions while the letter is written from them (the two waited for each other, up to
    two minutes a reply: trials of 23 Dec 2026). What it gives puts the findings into the letter as notes that hold approval; it never raises and never has
    anything written again. A sentence of the letter
    with a rule the decisions do not have was not looked at, and is held for that (`_undecided`)."""
    import contextvars
    import threading

    from . import errors
    from .config import settings
    from .technical_query_second_look import UNPROVEN

    if not settings.technical_query_rule_fit_enabled:
        return lambda text: text
    doubted: list[str] = []
    got: dict = {}

    def run() -> None:
        try:
            got["found"] = look(decisions, question, prompt, ask, doubted)
        except Exception as exc:  # noqa: BLE001 - told, counted and logged by `finish`, in the reply's own thread
            got["failed"] = exc

    looking = threading.Thread(target=contextvars.copy_context().run, args=(run,), name="tq-rule-check", daemon=True)  # a stop of the app never waits for it
    looking.start()

    def finish(text: str) -> str:
        looking.join()  # the request in it has its own time limit
        try:
            if "failed" in got:
                raise got["failed"]
            found = got["found"]
            if found is None:
                return not_looked_at(text)
            wrong, unshown, proofs = found[0], found[1], found[2]
            new = [f"{_short(s, 300)} (this rule is in the letter, not in the decisions that were checked)" for s in _undecided(text, decisions)]
            return _noted(_with_proofs(text, proofs), [*(UNPROVEN + w for w in dict.fromkeys([*wrong, *doubted])), *_remarks([*unshown, *new])])
        except Exception as exc:  # noqa: BLE001 - as in `checked`: the letter stands and says that this check did not finish
            log.warning("technical query rule check beside the letter: not finished, %d finding(s) kept", len(doubted))
            return errors.fell_back("technical_query_rule_fit: the rule check did not finish; the reply stands", exc, _noted(text, [*(UNPROVEN + w for w in dict.fromkeys(doubted)), NOT_RUN]))

    return finish


def _unproven(text: str) -> list[str]:
    """What the look before this one already held in this reply: the writer is told of it too."""
    from .aim_review.prompts import parse_json
    from .technical_query_reply_format import KEYS
    from .technical_query_second_look import UNPROVEN, _texts

    obj = parse_json(text or "", KEYS)
    return [n[len(UNPROVEN) :] for n in _texts(obj, "notes") if n.startswith(UNPROVEN)] if isinstance(obj, dict) else []


def _noted(text: str, notes: list[str]) -> str:
    from .aim_review.prompts import parse_json
    from .technical_query_reply_format import KEYS
    from .technical_query_second_look import _texts

    obj = parse_json(text or "", KEYS)
    if not notes or not isinstance(obj, dict):
        return text
    return json.dumps({**obj, "notes": [*notes, *_texts(obj, "notes")]}, ensure_ascii=False)
