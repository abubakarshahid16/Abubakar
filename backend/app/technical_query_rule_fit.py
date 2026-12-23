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

#: A letter with none of these, and no standard named, rests on no such rule: nothing is asked. Wide on purpose: it costs one question to the app.
_RESTS_ON_A_RULE = re.compile(
    r"\b(?:precedence|priority|prevail\w*|govern\w*|stringent|strict(?:er|est)|onerous|demanding|supersed\w*|offshore|onshore|rank\w*|change order|compensation|costs?|"
    r"schedule impact|extension of time|contract price|waiver|appl(?:y|ies|icable)|compl(?:y|ies|iance))\b", re.IGNORECASE)  # fmt: skip
#: A sentence that surely decides by a rule which chooses: the app must have listed at least one decision then.
_CHOOSES = re.compile(r"\b(?:precedence|prevail\w*|most (?:stringent|onerous)|takes? priority)\b", re.IGNORECASE)
#: The passages in which a paper says what it is for.
_SCOPE = re.compile(r"\b(?:scope|applies|apply|applicable|applicability|excludes?|excluded|does not cover|covers|in case of conflict|precedence|days)\b", re.IGNORECASE)
_BLOCK = re.compile(r"^\[S(\d{1,3})\] \(", re.MULTILINE)
MAX_SOURCE_CHARS, MAX_SCOPE_BLOCKS = 60_000, 12
#: Opens the note on a decision whose rule was not shown to fit; it holds approval until the engineer has looked and takes it out.
NOT_SHOWN = "Check first that this rule fits this equipment, place and case, it was not shown: "
NOT_RUN = "The check that each contract rule fits this case did not finish. Look at the rules this letter uses."

SYSTEM = (
    "You are the checking engineer. A colleague wrote COMPANY's letter to a contractor. Every quotation in it is true. You check ONE thing: is each rule used "
    "for the case it is WRITTEN FOR? Return the object only.\n"
    "`decisions`: one entry for each sentence of the LETTER that decides something by a rule which chooses or limits: an order of precedence, a most stringent "
    "requirement, a cost, time or compensation rule, or a standard or clause that is written for one place, service, material or kind of equipment. No entry "
    "for any other sentence.\n"
    "- `n`: the number of that sentence in the letter.\n"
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
    "properties": {"decisions": {"type": "array", "items": {"type": "object", "required": ["n", "rule_words", "case_words", "fits", "why"], "properties": {
        "n": {"type": "integer"}, "rule_words": {"type": "string"}, "case_words": {"type": "string"},
        "fits": {"type": "string", "enum": ["yes", "no", "not_shown"]}, "why": {"type": "string"}}}}},
}  # fmt: skip


def _paper(block: str) -> str:
    """The paper a source block is from: its opening line up to the page, or up to the first comma where no page is given."""
    head = block.split("(", 1)[-1].split("\n", 1)[0]
    return re.split(r"[,;] pages?\b", head, maxsplit=1)[0].strip().casefold() if re.search(r"[,;] pages?\b", head) else head.split(",", 1)[0].strip().casefold()


def _short(text: object, most: int) -> str:
    """One line of a note: no source marks (half a mark reads as damage), and a cut is seen."""
    line = " ".join(re.sub(r"\[S\d{1,3}[^\]]*\]?", "", str(text or "")).split())
    return line if len(line) <= most else line[: most - 4].rsplit(" ", 1)[0] + " ..."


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
    from .standard_ids import cited_standards
    from .technical_query_reply_format import KEYS
    from .technical_query_second_look import _marks, _plain, _sentences, letter_lines

    obj = parse_json(text or "", KEYS)
    if not isinstance(obj, dict):
        return None
    letter = _sentences([line for line in letter_lines(obj) if not line.lower().startswith("numbers compared")])
    if not any(_RESTS_ON_A_RULE.search(_plain(s)) or cited_standards(_plain(s)) for s in letter):
        return None
    sources = sources_for(prompt, {n for n, _words in _marks(obj)})
    asked = f"THE QUERY:\n{question.strip()}\n\nTHE SOURCES:\n{sources}\n\nTHE LETTER:\n" + "\n".join(f"{n}. {s}" for n, s in enumerate(letter, 1))
    answer = parse_json(ask(SYSTEM, asked, SCHEMA) or "", frozenset({"decisions"}))
    if not isinstance(answer, dict) or not isinstance(answer.get("decisions"), list):
        raise ValueError("the rule check gave no object")
    wrong, unshown = [], []
    for d in answer["decisions"]:
        d = d if isinstance(d, dict) else {}
        n = d.get("n")
        said = _plain(letter[n - 1]) if isinstance(n, int) and not isinstance(n, bool) and 0 < n <= len(letter) else ""
        words = [str(d.get(k) or "") for k in ("rule_words", "case_words")]
        shown = claim_quote_verified(words[0], sources) and claim_quote_verified(words[1], f"{question}\n{sources}") and words[0].split() != words[1].split()
        line = f"{_short(said, 300) or 'a decision of this letter'} ({_short(d.get('why'), 240) or 'no reason given'})"
        if d.get("fits") == "no" and shown and said:
            wrong.append(line)
        elif not (d.get("fits") == "yes" and shown and said):
            unshown.append(line)  # also a finding on a sentence that is not there: said, never dropped
    if not answer["decisions"]:
        unshown = [f"{_short(_plain(s), 300)} (the check named no rule for it)" for s in letter if _CHOOSES.search(_plain(s))]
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
    wrong: list[str] = []  # stands as found until the letter written again has been looked at: a failure in between never loses it
    try:
        found = look(text, question, prompt, ask)
        if found is None:
            return text
        wrong = found[0]
        if wrong and (new := again([*wrong, *_unproven(text)])) is not None:
            text = new
            found = look(text, question, prompt, ask) or ([], [])
            wrong = found[0]
    except Exception as exc:  # noqa: BLE001 - the reply stands, and says that this check did not finish; the kind of failure is logged
        return errors.fell_back("technical_query_rule_fit: the rule check did not finish; the reply stands", exc, _noted(text, [*(UNPROVEN + w for w in dict.fromkeys(wrong)), NOT_RUN]))
    return _noted(text, [*(UNPROVEN + w for w in dict.fromkeys(wrong)), *(NOT_SHOWN + u for u in dict.fromkeys(found[1]))])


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
