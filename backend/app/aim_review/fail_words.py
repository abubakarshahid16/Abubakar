"""The words of a failed check, from code's comparison only: the sentence a fail sends, every number read by code from the
verified quotes; and THE one decision "Not met, proven by code" (`proven_fail`)."""

from __future__ import annotations

import re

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


#: The words of a comparison code COMPUTED but does not decide (AI-first, `by_ai`): the line's code note only (team note and All
#: points), never its comparison's own words, its comment or any place text.
CALCULATION = "calculation by code, to be checked"
#: The flag of a calculation that disagrees with the AI's verdict (AI-first, `by_ai`): for human review, in the code note (team note
#: and All points); the line is never moved, held or rewritten for it.
DISCREPANCY = "unresolved discrepancy, for human review"
#: Where the operator of a calculation came from when the comparison does not say (`_numbers`: the rule's verified words).
OP_FROM_RULE = "the rule's verified words"
#: A figure printed with ONE digit mark and three digits after it ("1.000", "1,000"): a thousand or a decimal, code cannot tell.
AMBIGUOUS = "not calculated: a figure with one digit mark and three digits after it may be a thousand or a decimal"
#: The notes of the older code verdicts that would mislead on a line whose label is the AI's (AI-first): dropped, or reworded.
_DROPPED = ("code compared", "the AI chose which paper value is the limit")
NO_DIRECTION = "not calculated: the rule names a comparison of other fields and the AI read the other way"
_AMBIGUOUS_FIGURE = re.compile(r"(?<![\d.,])[-+]?[1-9]\d{0,2}[.,]\d{3}(?![\d.,])")


def ambiguous(*texts) -> bool:
    """Does any text hold a figure whose one digit mark may be a thousands mark or a decimal mark ("1.000", "12,500")? A figure
    starting with 0 ("0,025") or with two marks ("1.000,5") is read as written."""
    return any(_AMBIGUOUS_FIGURE.search(str(t or "")) for t in texts)


def by_ai(
    before: str, label: str, code_cmp, notes: list[str], nums=None
) -> tuple[str, dict | None]:
    """AI-FIRST NUMBERS (owner decision of 7 Dec 2026; way back `updates.ai_first`): the AI's label `before` stands, whatever code
    found (`label` is what code would have set). A comparison code reached on the value and verified quote the AI supplied
    (`code_cmp` pass or fail) is kept as a CALCULATION: result "calculated", what code computed in `compared`, its own words (`why`)
    as code writes them; the figures, the operator and where it came from are in the code note, led by `CALCULATION`, never a Pass,
    a Fail or "proven by code". When it disagrees with the AI's verdict (a computed fail under Met, a computed pass under Not met)
    the code note also carries `DISCREPANCY` for human review. A figure that may be a thousand or a decimal (`ambiguous`) is not
    calculated ("cannot"). The notes of the older verdicts that would mislead under the AI's label are dropped or reworded. The line
    is not moved, held or rewritten. Switch off: (`label`, `code_cmp`) unchanged."""
    from .updates import ai_first

    if not ai_first():
        return label, code_cmp
    notes[:] = [n for n in notes if not str(n).startswith(_DROPPED)]
    notes[:] = [NO_DIRECTION if n == _direction_not_settled() else n for n in notes]
    computed = code_cmp.get("result") if isinstance(code_cmp, dict) else None
    if computed not in ("pass", "fail"):
        return before, code_cmp
    nums = nums if isinstance(nums, dict) else {}
    # the printed figures only (before ": true"): a converted figure code added after them is its own
    printed = str(code_cmp.get("why") or "").split(":", 1)[0]
    if ambiguous(printed, nums.get("paper_value"), nums.get("rule_value")):
        notes.append(AMBIGUOUS)
        return before, {**code_cmp, "result": "cannot", "why": AMBIGUOUS}
    op = code_cmp.get("op") or code_cmp.get("operator") or "?"
    source = code_cmp.get("op_from") or OP_FROM_RULE
    notes.append(
        f"{CALCULATION}: {code_cmp.get('why')} (operator {op} from {source})".replace(
            ";", ","
        )
    )
    if {"fail": "Met", "pass": "Not met"}[computed] == before:
        notes.append(
            f"{DISCREPANCY}: the AI said {before}, code's calculation gives {computed}"
        )
    return before, {**code_cmp, "result": "calculated", "compared": computed}


def _direction_not_settled() -> str:
    from .steps import DIRECTION_NOT_SETTLED

    return DIRECTION_NOT_SETTLED


def by_number(failed: bool, nums) -> bool:
    """`steps._ask`: does a number make a Question a concern? A failed compare by code or the judge's numbers did; AI-first
    (`updates.ai_first`): never, the AI's own ask stands."""
    from .updates import ai_first

    return bool(failed or nums) and not ai_first()


#: AI-FIRST FLAGS on an AI line (coordinator of #2183, from review A of #2184): where code would have overruled the AI's label, the
#: label and words stay and the line's code note carries one of these for the checking engineer (team note: `aim_review_sheet.team_note`).
QUOTE_FLAG = "quote not found by code, to be checked"
NO_QUOTE_FLAG = "no paper quote, to be checked"
SCOPE_FLAG = "scope not verified by code, to be checked"
PRECEDENCE_FLAG = "contract precedence by code, to be checked"
#: The store-time flags that qualify the label a person sees (`aim_review.check_flags`, way back AIM_STORE_FLAGS_ENABLED): a value left
#: to the vendor, and a knowledge item's label; in the code note so `aim_review_store.shown_label` and the team note read them.
VALUE_LEFT_FLAG = "value left to the vendor, to be checked"
KNOWLEDGE_FLAG = (
    "not from a held standard (engineering knowledge): the AI's label, to be checked"
)
LINE_FLAGS = (
    QUOTE_FLAG,
    NO_QUOTE_FLAG,
    SCOPE_FLAG,
    PRECEDENCE_FLAG,
    VALUE_LEFT_FLAG,
    KNOWLEDGE_FLAG,
)


def no_quote(label: str, quote: str, page, notes: list) -> str:
    """`steps._decide`: a Met or Not met whose quote code did not find on the paper, or that has no quote, is a Question; AI-first
    (`updates.ai_first`): the AI's label stands and the note carries `QUOTE_FLAG` / `NO_QUOTE_FLAG`. Code's own notes are kept."""
    from .updates import ai_first

    verdict = label in ("Met", "Not met")
    if quote and page is None:
        notes.append("paper quote not found by code")
    elif verdict and not quote:
        notes.append("no paper quote for a verdict")
    else:
        return label
    if not verdict:
        return label
    if ai_first():
        notes.append(QUOTE_FLAG if quote else NO_QUOTE_FLAG)
        return label
    return "Question"


def scope_kept() -> bool:
    """`steps._scope_unverified`: AI-first (`updates.ai_first`) keeps the AI's "Does not apply" with no verified scope, flagged
    `SCOPE_FLAG` by `steps._decide`; with the switch off it is judged as a Question."""
    from .updates import ai_first

    return ai_first()
