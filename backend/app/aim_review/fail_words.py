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


#: The words of a comparison code COMPUTED but does not decide (AI-first, `by_ai`): team note and All points only.
CALCULATION = "calculation by code, to be checked"
#: The flag of a calculation that disagrees with the AI's verdict (AI-first, `by_ai`): for human review, shown in the team note and on
#: All points; the line is never moved, held or rewritten for it.
DISCREPANCY = "unresolved discrepancy, for human review"


def by_ai(
    before: str, label: str, code_cmp, notes: list[str]
) -> tuple[str, dict | None]:
    """AI-FIRST NUMBERS (owner decision of 7 Dec 2026; way back `updates.ai_first`): the AI's label `before` stands, whatever code
    found (`label` is what code would have set). A comparison code reached on the value and verified quote the AI supplied
    (`code_cmp` pass or fail) is kept as a CALCULATION (result "calculated", what code computed in `compared`, both figures, the
    operator and where it came from in the team note), never a Pass, a Fail or "proven by code"; when it disagrees with the AI's
    verdict (a computed fail under Met, a computed pass under Not met) the team note carries `DISCREPANCY` for human review. The
    line is not moved, held or rewritten. Switch off: (`label`, `code_cmp`) unchanged."""
    from .updates import ai_first

    if not ai_first():
        return label, code_cmp
    computed = code_cmp.get("result") if isinstance(code_cmp, dict) else None
    if computed not in ("pass", "fail"):
        return before, code_cmp
    op = code_cmp.get("op") or code_cmp.get("operator") or "?"
    source = code_cmp.get("op_from") or "the rule's verified words"
    why = f"{CALCULATION}: {code_cmp.get('why')} (operator {op} from {source})"
    notes[:] = [n for n in notes if not str(n).startswith("code compared")]
    notes.append(why.replace(";", ","))
    if {"fail": "Met", "pass": "Not met"}[computed] == before:
        notes.append(
            f"{DISCREPANCY}: the AI said {before}, code's calculation gives {computed}"
        )
    return before, {
        **code_cmp,
        "result": "calculated",
        "compared": computed,
        "why": why,
    }
