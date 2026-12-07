"""THE ORDER OF PRECEDENCE DECIDES (lead-4, 26 Nov 2026; the u6 miss list: "a precedence order compared but not decided"; since the
owner's corrective action 2 of 2 Dec 2026 behind its own way-back switch AIM_CONTRACT_PRECEDENCE_ENABLED, ON, or AIM_U13_ENABLED).

A contract states the order in which its parts prevail (a numbered list after a line with the word "precedence",
`contract_checks.precedence_list`). The general review's judge may write that two ranked parts conflict ("Schedule C's 30 days
conflict with Schedule A's 45 days") and stop there: compared, not decided. Only a sentence with a conflict word (conflict,
contradict, inconsistent, discrepancy) that names exactly the two parts counts. The contract itself decides it, so code adds one
sentence to such a comment, from the paper's own list: "The order of precedence (page P) ranks Schedule A above Schedule C, so
Schedule A governs where they differ." The comment stays a Question for the engineer (the parts should still agree).

And a comment that states a ranking the list contradicts ("Schedule C prevails over Schedule A" when the list ranks A first) gets
the list's own correction (`contract_checks.guard_ranking`, the old engine's tested guard, used here unchanged).

A conflict the contract does NOT resolve is disclosed, never left silent (owner, 2 Dec 2026: "Disclose unresolved conflicts"): a
comment that says two labelled parts conflict, where the paper states no order of precedence, or its list does not rank one of
them, gets one plain sentence saying so ("... so the contract does not resolve this conflict: the engineer decides."). A part of
another kind than the list's (an Appendix where the list ranks Schedules) may sit inside a ranked part: code says it could not tell
where it stands, never that it is unranked.

A comment naming one part, three, or none, or one that already says which part prevails, is left as it is. Contract papers only;
code reads the paper's own words; no model, no write."""

from __future__ import annotations

import re

from .. import contract_checks as CC

#: The judge's words for two parts that do not agree: a conflict, a contradiction, an inconsistency or a discrepancy only. "different",
#: "differs" and "whereas" also describe parts that simply cover different things ("Schedule A and Schedule C cover different scopes"),
#: so they never count (review of #2090, 2 Dec 2026). Both parts must be named in the SAME sentence as the word.
_CONFLICT = re.compile(
    r"\b(?:conflict\w*|contradict\w*|inconsisten\w*|discrepan\w*)\b", re.I
)
#: A comment that already says which part prevails: never added to.
_DECIDED = re.compile(
    r"\b(?:prevails?|governs?|takes? precedence|order of precedence|ranks? (?:above|below|higher|lower|first|ahead))\b",
    re.I,
)


#: The sentences that disclose a conflict the contract does not resolve.
NO_LIST = (
    "This paper states no order of precedence, so this conflict is not resolved here: the engineer decides, by the contract's order of "
    "precedence where another part of the contract states one."
)
NOT_RANKED = "The order of precedence (page {page}) does not rank {parts}, so the contract does not resolve this conflict: the engineer decides."
#: A part of another kind than the list's (an Appendix when the list ranks Schedules): it may sit inside a ranked part, so code never
#: claims it is unranked.
NOT_PLACED = "Code could not tell where {parts} stands in the order of precedence (page {page}): the engineer decides."


def _conflict_sentence(text: str):
    """(the sentence, the two labelled parts it names) of the first sentence of the comment that says two parts conflict and names
    exactly two parts; None when there is none, or when the comment already says which part prevails."""
    if _DECIDED.search(text):
        return None
    for sentence in CC.sentences(text):
        if not _CONFLICT.search(sentence):
            continue
        named = list(
            dict.fromkeys((w.lower(), lab) for w, lab, _at in CC.labels(sentence))
        )
        if len(named) == 2:
            return sentence, named
    return None


def _unresolved(named: list, ranks: list, rank_of: dict) -> str | None:
    """The disclosure for two conflicting parts the paper's list does not decide; None when both are ranked."""
    if len(ranks) < 2:
        return NO_LIST
    missing = [k for k in named if k not in rank_of]
    if not missing:
        return None
    kinds = {k[0] for _r, k, _p in ranks}
    page = ranks[0][2]
    other = [k for k in missing if k[0] not in kinds]
    if other:
        return NOT_PLACED.format(
            page=page, parts=" or ".join(CC._name((k, None)) for k in other)
        )
    return NOT_RANKED.format(
        page=page, parts=" or ".join(CC._name((k, None)) for k in missing)
    )


def decide(lines: list[dict], pages: dict[int, str]) -> int:
    """Each AI line's comment completed by the paper's order of precedence, in place, or told plainly that the contract does not
    resolve its conflict. Returns how many comments were completed."""
    ranks = CC.precedence_list(sorted(pages.items()))
    rank_of = {k: (r, p) for r, k, p in ranks}
    done = 0
    for line in lines:
        text = " ".join(str(line.get("comment") or "").split())
        if not text:
            continue
        wrong = CC.guard_ranking(text, ranks) if len(ranks) >= 2 else None
        if wrong:  # the comment's own ranking contradicts the list: the list's correction is added
            said = wrong.replace(
                "the list on page", "the order of precedence on page", 1
            )
            _add(line, text, f"Note: {said[0].upper()}{said[1:]}.")
            done += 1
            continue
        found = _conflict_sentence(text)
        if found is None:
            continue
        _sentence, named = found
        said = _unresolved(named, ranks, rank_of)
        if said is None:
            hi, lo = sorted(named, key=lambda k: rank_of[k][0])
            top, low = CC._name((hi, None)), CC._name((lo, None))
            said = f"The order of precedence (page {rank_of[hi][1]}) ranks {top} above {low}, so {top} governs where they differ."
        _add(line, text, said)
        done += 1
    return done


def _add(line: dict, text: str, said: str) -> None:
    """Code's precedence sentence after the AI's comment; AI-first (`updates.ai_first`): the comment stays the AI's own, unchanged,
    and the sentence goes to the line's code note as a flag for the checking engineer (`fail_words.PRECEDENCE_FLAG`, team note)."""
    from .fail_words import PRECEDENCE_FLAG
    from .updates import ai_first

    if not ai_first():
        line["comment"] = f"{text} {said}"
        return
    key = "code_note" if "code_note" in line and "code" not in line else "code"
    flag = f"{PRECEDENCE_FLAG}: {said.replace(';', ',')}"
    line[key] = "; ".join(x for x in (str(line.get(key) or ""), flag) if x)
