"""COMPANY's usual position on cost and schedule: a set sentence OFFERED to the engineer beside the draft, never put in by code (lead-4's
final design, 27 Nov 2026, after three rounds of builder H's gate showed that no word list tells reliably whether a request raises money
or time).

Builder H's blind look at seven approved replies: most state plainly that there are no grounds for a schedule or cost impact. That is
COMPANY's decision, so neither the model nor this code ever writes it into a draft. The page shows the sentence (an INVENTED wording,
never text taken from any approved reply; the owner may give his own wording later) with one action that adds it to the engineer's own
reply. The word check below is only a quiet HINT above that action ("this request mentions money or time: state COMPANY's position
yourself"); it never adds, blocks or decides anything. Local text handling only; nothing leaves the machine.
"""

from __future__ import annotations

import re

#: The set sentence: an INVENTED wording, written to stand apart from any approved reply (builder H's gate of #1963: the first draft of it
#: followed an approved reply's sentence too closely). Replace with the owner's own wording when he gives it.
POSITION_LINE = "On the information given, COMPANY finds no basis for a change to cost or schedule from this item."
#: The quiet hint above the action when the request mentions money or time (a word check: a hint, never a gate).
HINT = "This request mentions money or time: state COMPANY's position yourself."

# The money and time words behind the HINT (built over builder H's gates of #1963). It is only a hint: a request it misses still gets the
# engineer's own judgement, since nothing is ever added without the engineer. Technical uses that only look like money or time are left out: an instrument's "time delay", a pipe "schedule 80" or a contract's "Schedule B", a "slip-on" flange,
# a "push button", a flow or corrosion "rate", seismic "acceleration", a part "behind" another.
_MONEY = (
    r"\bcosts?\b|\bcosted\b|\bcostly\b|\bprices?\b|\bpricing\b|\bpa(?:y|ys|id|ying|yment|yments)\b|\bexpenses?\b|\bbudget\w*"
    r"|\bcommercial\w*|\bclaims?\b|\bclaimed\b|\bcompensat\w*|\breimburs\w*|\bman[- ]?hours?\b|\bmanhours?\b"
    r"|\b(?:unit|hourly|daily|labou?r|day)\s+rates?\b|\b(?:variation|change)\s+orders?\b|\binvoice\w*|\bcontract\s+(?:price|sum|value)\b"
)
_TIME = (
    r"\b(?:extra|additional|more)\s+time\b|\bextensions?\b|(?<!time )\bdelay(?:s|ed|ing)?\b|\blate\b|\bslip(?:s|ped|page)?\b(?![- ](?:on|joint|blind|ring|plate|type))"
    r"|\bmilestones?\b|\b(?:completion|delivery|handover|start[- ]?up|target|due)\s+dates?\b|\bbehind\s+(?:schedule|plan|programme|program)\b"
    r"|\bpush(?:es|ed|ing)?\s+(?:back|out)\b|\bpush(?:es|ed|ing)?\s+(?:the|our|its)\s+[\w\s-]{0,30}?\bdates?\b"
    r"|\bpostpon\w*|\baccelerat\w*\s+(?:the\s+)?(?:work|works|schedule|programme|program|delivery|completion)\b"
    r"|\b\d+\s*(?:-\s*)?(?:days?|weeks?|months?)\b|\bschedule\b(?!\s*(?:[A-H]\b|[A-H]-?\d|\d|XS\b|XXS\b|STD\b))(?<!pipe schedule)"
    # a technical LIST called a schedule ("Coating Schedule", "valve schedule") is not time (builder H's replay of #1992, row 16)
    r"(?<!coating schedule)(?<!painting schedule)(?<!paint schedule)(?<!insulation schedule)(?<!line schedule)(?<!valve schedule)(?<!equipment schedule)(?<!cable schedule)(?<!lubrication schedule)(?<!inspection schedule)(?<!test schedule)(?<!testing schedule)(?<!maintenance schedule)(?<!material schedule)(?<!data schedule)(?<!drawing schedule)(?<!document schedule)(?<!instrument schedule)(?<!piping schedule)(?<!welding schedule)(?<!heat treatment schedule)(?<!pwht schedule)(?<!hydrotest schedule)"
)
_RAISES = re.compile(f"{_MONEY}|{_TIME}", re.IGNORECASE)


def raises_cost(question: str) -> bool:
    """True when the request holds any money or time word: the page then shows the HINT (and still offers the sentence). Runs of spaces
    and a hyphen between words read as one space first, so "coating-schedule" and "coating  schedule" meet the same exceptions (H)."""
    return bool(_RAISES.search(re.sub(r"(?<=\w)[\s-]+(?=\w)", " ", question or "")))


# ------------------------------------------------------------------ the AI's PROPOSED position (goal 22, 16 Dec 2026)
#
# Where the contractor asks for a concession, a deviation, extra cost or time or a change, the reply prompt (`answer._QUERY_REPLY_LEAD`)
# asks the AI to end its reply with a "Proposed COMPANY position:" section and its basis (a cited contract clause, quote-checked like
# every other sentence, or "engineering judgement"). That section is COMPANY's decision, so code never leaves it in the reply as
# decided: `split_proposed` takes it out, the draft stores it beside the reply as a mark (`PROPOSED_MARK`), and the page offers it,
# labelled "proposed position, engineer to confirm", with the same one action that adds the usual sentence to the engineer's own
# reply. Plain string work; nothing leaves the machine.

#: The start of the stored mark that carries the AI's proposed position (read back by `technical_query_auto.stored_reply_marks`).
PROPOSED_MARK = "Proposed COMPANY position (AI proposal, engineer to confirm): "
#: The label the page shows above it.
PROPOSED_LABEL = "Proposed position, engineer to confirm"
#: The heading line of the section ("Proposed COMPANY position:", in bold, as a heading or a bullet). Anchored, bounded runs.
_PROPOSED_HEAD = re.compile(
    r"^[ \t>#\-*\u2022]{0,12}+(?:\*\*)?[ \t]{0,4}+proposed[ \t]{1,4}+company(?:['\u2019]s)?[ \t]{1,4}+position\b[ \t*]{0,8}+:?[ \t*]{0,8}+",
    re.IGNORECASE,
)
#: A line that starts another part of the reply (a numbered request, a markdown heading, a bold heading line): the section ends there.
_NEXT_PART = re.compile(r"^[ \t]{0,8}+(?:#{1,6}[ \t]|(?:\*\*)?[ \t]{0,4}+\(?\d{1,2}[.)][ \t]|\*\*(?![ \t]{0,4}+basis\b)[^*\n]{1,120}+\*\*[ \t]*+$)",
                        re.IGNORECASE)
#: The per-sentence "no source" label of the quote check (`answer.QUERY_NO_SOURCE_LABEL`): the whole proposal is already labelled as a
#: proposal, so it is not said twice inside it. A failed quote's label stays (it says something else: the quote is not in its source).
_NO_SOURCE_IN_PROPOSAL = re.compile(r"[ \t]?\(no source given for this - to be checked\)")


def split_proposed(reply: str) -> tuple[str, str | None]:
    """The reply without its "Proposed COMPANY position" section, and that section's words (heading taken off; None when there is
    none or it holds no words). The section runs from its heading line to the next numbered request or heading, else to the end."""
    lines = (reply or "").replace("\r", "").split("\n")
    kept: list[str] = []
    taken: list[str] = []
    cutting = found = False
    for line in lines:
        head = _PROPOSED_HEAD.match(line)
        if head and not found:
            cutting = found = True
            rest = line[head.end():].strip().strip("*").strip()
            if rest:
                taken.append(rest)
            continue
        if cutting and _NEXT_PART.match(line):
            cutting = False
        (taken if cutting else kept).append(line)
    if not found:
        return reply, None
    words = "\n".join(t.rstrip() for t in taken).strip()
    words = _NO_SOURCE_IN_PROPOSAL.sub("", words)
    words = re.sub(r"\n{3,}", "\n\n", words).strip()
    rest = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    return rest, (words if re.search(r"\w", words) else None)


def proposed_of(marks) -> str | None:
    """The AI's proposed position stored beside a draft (`PROPOSED_MARK`), or None."""
    for m in marks or []:
        if isinstance(m, str) and m.startswith(PROPOSED_MARK):
            return m[len(PROPOSED_MARK):].strip() or None
    return None


def offer(question: str, reply: str | None = None, proposed: str | None = None) -> dict[str, str | bool | None]:
    """What the page offers beside the draft: the set sentence, the hint when the request mentions money or time, and whether the reply
    ALREADY states a cost or schedule position (with its source), so the page says one cost / schedule message, never two (owner,
    27 Nov 2026: builder H's table, 6h and 6r). `proposed`: the AI's proposed position for this request (`split_proposed`), offered
    labelled for the engineer to confirm and add; None once the reply already holds it."""
    from .technical_query_reply_checks import states_cost

    speaks = states_cost(reply or "")
    held = bool(proposed) and " ".join(proposed.split()) in " ".join((reply or "").split())
    out: dict[str, str | bool | None] = {"line": POSITION_LINE, "hint": HINT if raises_cost(question) and not speaks else None,
                                         "reply_speaks": speaks}
    if proposed and not held:  # only when there is one to offer: the offer's shape is otherwise as before
        out |= {"proposed": proposed, "proposed_label": PROPOSED_LABEL}
    return out
