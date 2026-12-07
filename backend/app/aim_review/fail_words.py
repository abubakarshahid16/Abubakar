"""The words of a failed check, from code's comparison only: the sentence a fail sends, every number read by code from the
verified quotes; and THE one decision "Not met, proven by code" (`proven_fail`)."""

from __future__ import annotations

from . import PROVISIONAL

#: The process note a paper-vs-paper comparison sentence carries (the AI chose the pairing). A card's "We ask" is read without it (the card's
#: own `proven` field says how the comment is proven); the stored comment and the team file's Comment cell keep it whole.
#: The words older runs wrote INTO the comment of a paper-vs-paper pairing; a run made now keeps them out of the text (owner, 19 Nov
#: 2026: internal AI wording is never comment text) and the team file says it (`PAIRED_TEAM_WORDS`). Kept to clean older runs.
PAIRED_NOTE = " (the AI paired these two values; code compared them)"
#: What the team file's note cell says of a paper-vs-paper pairing (never the contractor copy, never the comment).
PAIRED_TEAM_WORDS = (
    "The AI chose which two values of the paper to compare; code compared them."
)
#: The code-note words of such a pairing (`steps._paper_numbers`): the card reads them to set its team note.
PAIRED_MARK = "the AI chose which paper value is the limit"
#: What a failed check says of the stated figure, by the rule's operator.
_FAILS_AS = {
    "<=": ("is above", "limit"),
    "<": ("is not below", "limit"),
    ">=": ("is below", "minimum"),
    ">": ("is not above", "minimum"),
    "==": ("is not", "required value"),
    "!=": ("is", "excluded value"),
}


#: The words of a comparison code computed whose operator or limit is NOT a held rule book's verified words (an operator the AI
#: or the checklist gave, "==", or a limit read from the paper itself): a calculation, never a Pass or a Fail (lead rule, #2176
#: twelfth round, 7 Dec 2026).
AI_PAIRED_OPERATOR = "calculated by code, AI pairing/operator, to be checked"


def outcome(code_cmp) -> str:
    """What code's arithmetic gave ("pass", "fail", "cannot", ...); for a calculation (result "calculated") the comparison it
    computed (`compared`). Only for the WORDING of a sentence and for holding back a passed pairing: never a verdict."""
    if not isinstance(code_cmp, dict):
        return ""
    result = str(code_cmp.get("result") or "")
    return str(code_cmp.get("compared") or "") if result == "calculated" else result


def as_calculation(code_cmp: dict) -> dict:
    """A pairing of two PAPER values (`steps._paper_numbers`) as code stores it. With A10 on (`updates.numeric_checks`) a
    CALCULATION, never a Pass or a Fail: its limit is a value of the paper itself and its operator is not a held rule book's
    verified words (lead rule, #2176 twelfth round); code's result is kept in `compared`, so `outcome` still words the sent
    sentence of a computed fail and holds back a computed pass, as before. A10 off: unchanged, as main."""
    from .updates import numeric_checks

    if not numeric_checks():
        return code_cmp
    return {
        **code_cmp,
        "result": "calculated",
        "compared": code_cmp["result"],
        "why": f"{AI_PAIRED_OPERATOR}: {code_cmp['why']}",
    }


def code_calculation(code_cmp, want: str) -> bool:
    """A calculation by code on a HELD rule's limit (absolute or relative; not a pairing of two paper values, which `steps` words
    itself) whose computed outcome is `want` ("pass" or "fail")."""
    return (
        isinstance(code_cmp, dict)
        and code_cmp.get("result") == "calculated"
        and code_cmp.get("read_from") != "verified paper quotes"
        and outcome(code_cmp) == want
    )


def held_back(code_cmp, said) -> bool:
    """Is a PASSED comparison held back from the comments (on All points only)? A computed pass on a held rule's limit
    (`code_calculation`) when the AI said Met: never a new sent row (review B of #2176, S1); the AI's own Question, opinion or
    Not met stays sent as before (on 21 reviews holding those would drop 3 sent Questions, one asking about a different matter:
    never suppress a useful finding); a passed pairing of two paper values when its operator came
    from the rule's verified words or the checklist relationship, or from the AI when the AI itself (`said`, its own label) did
    not say Not met (the AI's Not met on its own operator stays a sent AI opinion)."""
    if code_calculation(code_cmp, "pass"):
        return said == "Met"
    return (
        isinstance(code_cmp, dict)
        and code_cmp.get("read_from") == "verified paper quotes"
        and outcome(code_cmp) == "pass"
        # an operator NOT taken from the AI (the rule's words or the checklist relationship of the two quoted fields) outranks
        # the AI's own "Not met" (3 Dec 2026: a design temperature above its operating temperature was sent as a gap)
        and (code_cmp.get("op_from") != "the AI's answer" or said != "Not met")
    )


def calc_comment(
    said_label, said: str, code_cmp, quote: str, base: dict
) -> tuple[str, str | None]:
    """(comment, the AI's words it replaced or None). A COMPUTED FAIL on a held rule's limit (`code_calculation`) is never left as
    the AI's words alone (review B of #2176, M1: "Complies." on 21 barg against "shall not exceed 20 barg"): code's sentence with
    both figures comes first, as for a pairing of two paper values (`_fails_comment`, asking the contractor to confirm); the AI's
    words follow, unless the AI itself said Met (they contradict the figures: kept whole in the team note, `formulas.replaced_note`)."""
    if not code_calculation(code_cmp, "fail"):
        return said, None
    head = _fails_comment(code_cmp, quote, base)
    if said_label == "Met" and said:
        return head, said
    return head + (" " + said if said else ""), None


def _num(v) -> str:
    return f"{float(v):f}".rstrip("0").rstrip(".")


#: The same check worded as a QUESTION, for a provisional figure (it is never a finding that it fails).
_APPEARS = {
    "is above": "appears above",
    "is not below": "appears not below",
    "is below": "appears below",
    "is not above": "appears not above",
    "is not": "appears not to be",
    "is": "appears to be",
    "does not meet": "appears not to meet",
}


def _fails_comment(
    code_cmp: dict, quote: str, base: dict, asking: bool = False, firm: bool = False
) -> str:
    """The sent comment of a failed check (a provisional figure, or two paper values), every number from code's check of the
    verified quotes; the who-supplies note beside the figure when the quote has one."""
    from app import blank_markers

    (pv, pu), (rv, ru) = code_cmp["paper"], code_cmp["rule"]
    stated = f"{code_cmp.get('paper_op') or ''} {_num(pv)} {pu}".strip()  # "> 20 bar"
    if code_cmp.get(
        "paper_range"
    ):  # both ends of the paper's range, as code compared them: "25 to 30 bar"
        stated = f"{' to '.join(map(str, code_cmp['paper_range']))} {pu}".strip()
    rule = f"{_num(rv)} {ru}".strip() + (
        f" ({code_cmp['converted']})" if code_cmp.get("converted") else ""
    )
    # a limit code computed from another value of the paper: how (`relative_limits`)
    if isinstance(code_cmp.get("relative"), dict):
        rule += f" ({code_cmp['relative'].get('formula')})"
    who = blank_markers.who_supplies(quote)
    if who:
        stated = f"{stated} ({who.lower()})"
    verb, noun = _FAILS_AS.get(str(code_cmp.get("op") or ""), ("does not meet", "rule"))
    verb, ask = (
        (_APPEARS.get(verb, verb), "please confirm")
        if asking
        else (verb, "contractor to confirm the value")
    )
    if code_cmp.get("read_from") == "verified paper quotes":
        # the AI chose which paper number is the other value: the sentence states both values and the page, no verdict
        page = code_cmp.get("limit_page")
        where = f"on page {page}" if page else "on this paper"
        # what the paper shows, with its page; the pairing is the AI's choice and says so (a guess is shown as a guess)
        return f"The stated {stated} {verb} the {rule} stated {where}; {ask}."  # who paired them: the team note only
    if base.get("standard"):
        where = f"{base['standard']} clause {base['clause']}".strip()
    else:
        where = "the rule"
    if firm:
        mixed = (
            " (gauge against absolute: the answer is the same for any atmospheric pressure)"
            if "gauge and absolute pressures" in str(code_cmp.get("why") or "")
            else ""
        )
        return f"{PROVEN_FAIL}: the stated {stated} {verb} the {rule} {noun} of {where}{mixed}; revise it to meet the rule."
    return f"The stated {stated} {verb} the {rule} {noun} of {where}; {ask}."


#: The words a fail proven by code opens with (`proven_fail`).
PROVEN_FAIL = "Not met, proven by code"


def proven_fail(label: str, code_cmp, deferred: bool, notes: list[str]) -> bool:
    """THE one decision "Not met, proven by code" (lead 4, owner's order of 18 Nov 2026): code compared the paper's VERIFIED
    quote with the HELD rule's verified words (`read_from` "verified quotes": both inputs are quotes) and the value breaks the
    limit. A figure FILLED IN beside a who-supplies note ("345 psig (By Contractor)") is a stated value (owner, after-live order
    of 18 Nov, item 5; lead 4's decision): it is proven too. Never a value left open (no figure: By Contractor, TBA, TBD, *),
    never a provisional figure, never the AI's words alone (no comparison, or a pairing of two paper values the AI chose)."""
    return (
        label == "Not met"
        and not deferred
        and isinstance(code_cmp, dict)
        and code_cmp.get("read_from") == "verified quotes"
        and code_cmp.get("result") == "fail"
        and not any(str(n).startswith(PROVISIONAL) for n in notes)
    )
