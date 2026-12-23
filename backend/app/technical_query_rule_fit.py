"""DOES THE RULE FIT THIS CASE? A right quotation never proves a right decision (owner's review, 23 Dec 2026: a letter used the contract's rule for a
stricter design paper where a standard was the stricter one, and named an offshore standard for an onshore item; every quote was true).

The connected Claude app is asked once, as a task of its own, about the decisions of a finished letter that rest on a rule which chooses or limits: an
order of precedence, "the most stringent", a cost or time rule with its condition, a standard for one place, service or kind of equipment. For each it
copies the words that show what the rule is written for and that this case is such a case. Code checks that both are really in the sources or in the
query: without them the rule is NOT SHOWN to fit, whatever the app says.
  * the words show another case: the reply is written once more from its sources with that said; when it still stands, it holds approval;
  * not shown: the letter stands, and a note holds approval until the engineer has looked.
Same app, same send gate as the reply, no other engine, USD 0. Nothing of a letter is logged but counts.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable

log = logging.getLogger(__name__)

#: A letter with none of these rests on no such rule: nothing is asked.
_RESTS_ON_A_RULE = re.compile(
    r"\b(?:precedence|prevail\w*|govern\w*|stringent|strict(?:er|est)|supersed\w*|offshore|onshore|ranks?|ranked|ranking|change order|compensation|additional cost|no cost|cost impact|"
    r"cost or schedule|schedule impact|within the contract price|waiver)\b", re.IGNORECASE)  # fmt: skip
#: The passages in which a paper says what it is for.
_SCOPE = re.compile(r"\b(?:scope|applies|apply|applicable|applicability|excludes?|excluded|does not cover|covers|in case of conflict|precedence|days)\b", re.IGNORECASE)
_BLOCK = re.compile(r"^\[S(\d{1,3})\] \(", re.MULTILINE)
MAX_SOURCE_CHARS, MAX_SCOPE_BLOCKS = 60_000, 12
#: Opens the note on a decision whose rule was not shown to fit; it holds approval until the engineer has looked and takes it out.
NOT_SHOWN = "Check first that this rule fits this equipment, place and case, it was not shown: "
NOT_RUN = "The check that each contract rule fits this case did not run. Look at the rules this letter uses."

SYSTEM = (
    "You are the checking engineer. A colleague wrote COMPANY's letter to a contractor. Every quotation in it is true. You check ONE thing: is each rule used "
    "for the case it is WRITTEN FOR? Return the object only.\n"
    "`decisions`: one entry for each sentence of the LETTER that decides something by a rule which chooses or limits: an order of precedence, a most stringent "
    "requirement, a cost, time or compensation rule, or a standard or clause that is written for one place, service, material or kind of equipment. No entry "
    "for any other sentence.\n"
    "- `sentence`: copied exactly from the letter.\n"
    "- `rule_words`: the words of a SOURCE that say which case the rule is for (its scope, its condition, which papers it ranks), copied exactly, four words or more.\n"
    "- `case_words`: the words of the QUERY or of a SOURCE that show what this case is (which equipment, where, which paper is the stricter one, whether the "
    "condition is met), copied exactly, four words or more. Empty when nothing given shows it.\n"
    "- `fits`: yes when those words show that this case is one the rule is written for and its conditions are met; no when they show another case (a rule "
    "for a stricter design paper used where the standard is the stricter one; a standard for one place used at another; a rule for a notice given in time "
    "used for a late one); not_shown when what is given does not show it, for example a date nobody gives.\n"
    "- `why`: at most 25 words: what the rule is for, and what this case is.\n"
    "A sentence that itself says what the outcome depends on (\"if the notice was given in time ...\") fits. A decision that also names another rule which does "
    "fit is still no when the rule it rests on first does not."
)
SCHEMA = {
    "type": "object", "required": ["decisions"],
    "properties": {"decisions": {"type": "array", "items": {"type": "object", "required": ["sentence", "rule_words", "case_words", "fits", "why"], "properties": {
        "sentence": {"type": "string"}, "rule_words": {"type": "string"}, "case_words": {"type": "string"},
        "fits": {"type": "string", "enum": ["yes", "no", "not_shown"]}, "why": {"type": "string"}}}}},
}  # fmt: skip


def _paper(block: str) -> str:
    return block.split("(", 1)[-1].split(",", 1)[0].strip().casefold()


def sources_for(prompt: str, cited: set[int]) -> str:
    """The cited sources of the reply's own request, whole, and the places where those same papers say what they are for."""
    starts = [(int(m.group(1)), m.start()) for m in _BLOCK.finditer(prompt)]
    end = prompt.rfind("\n\nQuestion: ")
    end = end if end > 0 else len(prompt)
    blocks = {n: prompt[at : (starts[k + 1][1] if k + 1 < len(starts) else end)].strip() for k, (n, at) in enumerate(starts)}
    papers = {_paper(blocks[n]) for n in cited if n in blocks}
    scope = [n for n, b in blocks.items() if n not in cited and _paper(b) in papers and _SCOPE.search(b)][:MAX_SCOPE_BLOCKS]
    out, room = [], MAX_SOURCE_CHARS
    for n in [*(n for n in blocks if n in cited), *scope]:
        if len(blocks[n]) > room:
            continue
        out.append(blocks[n])
        room -= len(blocks[n])
    return "\n\n".join(out)


def look(text: str, question: str, prompt: str, ask: Callable[..., str]) -> tuple[list[str], list[str]] | None:
    """(the decisions whose rule is for another case, those whose rule was not shown to fit), each with its reason; None when nothing was asked."""
    from .aim_review.prompts import parse_json
    from .model_evidence import claim_quote_verified
    from .technical_query_reply_format import KEYS
    from .technical_query_second_look import _marks, _plain, _plain_words, _sentences, letter_lines

    obj = parse_json(text or "", KEYS)
    if not isinstance(obj, dict):
        return None
    letter = _sentences([line for line in letter_lines(obj) if not line.lower().startswith("numbers compared")])
    if not any(_RESTS_ON_A_RULE.search(_plain(s)) for s in letter):
        return None
    sources = sources_for(prompt, {n for n, _words in _marks(obj)})
    asked = f"THE QUERY:\n{question.strip()}\n\nTHE SOURCES:\n{sources}\n\nTHE LETTER:\n" + "\n".join(f"- {s}" for s in letter)
    answer = parse_json(ask(SYSTEM, asked, SCHEMA) or "", frozenset({"decisions"}))
    if not isinstance(answer, dict) or not isinstance(answer.get("decisions"), list):
        raise ValueError("the rule check gave no object")
    stands = [_plain_words(s) for s in letter]
    wrong, unshown = [], []
    for d in answer["decisions"]:
        said = _plain_words(str(d.get("sentence") or "").lstrip("- ")) if isinstance(d, dict) else " "
        if len(said.split()) < 3 or not any(said in s or s in said for s in stands):
            continue  # not a sentence of this letter
        rule = claim_quote_verified(str(d.get("rule_words") or ""), sources)
        case = claim_quote_verified(str(d.get("case_words") or ""), f"{question}\n{sources}")
        line = f"{_plain(str(d['sentence']))[:300]} ({' '.join(str(d.get('why') or '').split())[:240]})"
        if d.get("fits") == "no" and rule and case:
            wrong.append(line)
        elif not (d.get("fits") == "yes" and rule and case):
            unshown.append(line)
    log.warning("technical query rule check: %d decision(s) by a rule, %d for another case, %d not shown", len(answer["decisions"]), len(wrong), len(unshown))
    return wrong, unshown


def checked(text: str, question: str, prompt: str, ask: Callable[..., str], again: Callable[[list[str]], str | None]) -> str:
    """The reply's object as it may stand: written once more when a rule was used for another case (`again`: the new object, looked at like the first, or
    None), and with a first note on each decision still not shown. The first reply stands when the step itself fails, and a note says so."""
    from . import errors
    from .config import settings
    from .technical_query_second_look import UNPROVEN

    if not settings.technical_query_rule_fit_enabled:
        return text
    try:
        found = look(text, question, prompt, ask)
        if found is None:
            return text
        if found[0] and (new := again(found[0])) is not None:
            text = new
            found = look(text, question, prompt, ask) or ([], [])
    except Exception as exc:  # noqa: BLE001 - the reply stands, and says that this check did not run; the kind of failure is logged
        return errors.fell_back("technical_query_rule_fit: the rule check did not finish; the reply stands", exc, _noted(text, [NOT_RUN]))
    return _noted(text, [*(UNPROVEN + w for w in dict.fromkeys(found[0])), *(NOT_SHOWN + u for u in dict.fromkeys(found[1]))])


def _noted(text: str, notes: list[str]) -> str:
    from .aim_review.prompts import parse_json
    from .technical_query_reply_format import KEYS
    from .technical_query_second_look import _texts

    obj = parse_json(text or "", KEYS)
    if not notes or not isinstance(obj, dict):
        return text
    return json.dumps({**obj, "notes": [*notes, *_texts(obj, "notes")]}, ensure_ascii=False)
