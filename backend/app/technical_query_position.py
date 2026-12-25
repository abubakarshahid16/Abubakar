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
# asks the AI to put a proposed position and its basis (a cited contract clause, quote-checked like every other sentence, or
# "engineering judgement") between two exact marker lines. That is COMPANY's decision, so code never leaves it in the reply as
# decided: `split_proposed` takes out ONLY text between paired markers, the draft stores it beside the reply as a mark (`PROPOSED_MARK`), and the page offers it,
# labelled "proposed position, engineer to confirm", with the same one action that adds the usual sentence to the engineer's own
# reply. Plain string work; nothing leaves the machine.

#: The start of the stored mark that carries the AI's proposed position (read back by `technical_query_auto.stored_reply_marks`).
PROPOSED_MARK = "Proposed COMPANY position (AI proposal, engineer to confirm): "
#: The label the page shows above it.
PROPOSED_LABEL = "Proposed position, engineer to confirm"
#: The two marker lines the reply prompt asks the proposal to sit between (`answer._QUERY_REPLY_LEAD`). Code takes out ONLY text
#: between a correctly paired set of these exact lines (review A of #2275, second round: a parser that guesses where a section of AI
#: prose ends moves or drops reply text; REVIEW.md #2272).
START = "[[PROPOSED POSITION]]"
END = "[[END PROPOSED POSITION]]"
#: Any marker-like text (any case, spacing or bracket count): when one is left in the reply, or a pair is broken, nothing is moved.
_MARKER_LIKE = re.compile(r"\[{1,4}+[ \t]{0,4}+(?:end[ \t]{1,4}+)?proposed[ \t]{1,4}+position[ \t]{0,4}+\]{0,4}+", re.IGNORECASE)
#: The per-sentence "no source" label of the quote check (`answer.QUERY_NO_SOURCE_LABEL`): the whole proposal is already labelled as a
#: proposal, so it is not said twice inside it. A failed quote's label stays (it says something else: the quote is not in its source).
_NO_SOURCE_IN_PROPOSAL = re.compile(r"[ \t]?\(no source given for this - to be checked\)")
#: What the reply says when ALL of it was a proposed position (stored beside the reply, never left in it). It holds approval.
NO_REPLY_YET = "No reply text yet: see the proposed position."
#: The approval hold when a proposed position may sit inside the reply text (a broken marker pair, or a line that looks like a
#: position heading outside the markers): labelled, never moved or deleted; the engineer checks it.
SUSPECT_REASON = "A proposed position may be inside the reply text: engineer to check."
_HEAD_MARKERS = re.compile(r"^[ \t>#\-*\u2022]{0,12}+")
_WORDS = re.compile(r"[a-z']+")


def looks_like_heading(line: str) -> bool:
    """A DETECTOR only (it never moves text): the line reads like a heading of a proposed COMPANY position: a short label naming
    "propos...", "position" and "COMPANY" in any order and case (the words before a colon within the first 80 characters, or a
    whole line of at most 8 words)."""
    plain = _HEAD_MARKERS.sub("", line[:2000]).replace("*", "").strip()
    colon = plain.find(":")
    label = plain[:colon] if 0 < colon <= 80 else plain
    words = _WORDS.findall(label.lower())
    return (len(words) <= 8 and any(w.startswith("propos") for w in words) and "position" in words
            and any(w in ("company", "company's") for w in words))


def split_proposed(reply: str) -> tuple[str, str | None]:
    """The reply without the text between each correctly paired [[PROPOSED POSITION]] / [[END PROPOSED POSITION]] line, and that
    text (pairs joined; None when there is none). Marker lines must be exactly those (spaces round them aside). A broken pair (one
    missing, nested, misspelled, or inside a line): NOTHING is removed and the reply is returned as it is (`suspect` then holds it)."""
    text = reply or ""
    lines = text.replace("\r", "").split("\n")
    kept: list[str] = []
    pairs: list[list[str]] = []
    inside = False
    for line in lines:
        bare = line.strip()
        if bare == START:
            if inside:
                return reply, None
            inside = True
            pairs.append([])
        elif bare == END:
            if not inside:
                return reply, None
            inside = False
        elif _MARKER_LIKE.search(line):  # a misspelled marker, or one inside a sentence
            return reply, None
        else:
            (pairs[-1] if inside else kept).append(line)
    if inside or not pairs:
        return reply, None
    words = "\n\n".join("\n".join(p).strip() for p in pairs if "\n".join(p).strip())
    words = re.sub(r"\n{3,}", "\n\n", _NO_SOURCE_IN_PROPOSAL.sub("", words)).strip()
    rest = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    return rest, (words if re.search(r"\w", words) else None)


def suspect(answer: str) -> bool:
    """A proposed position may sit inside the reply text: a marker-like text is left in it (a broken pair), or a line outside the
    markers looks like a position heading (`looks_like_heading`, a detector only)."""
    text = answer or ""
    return bool(_MARKER_LIKE.search(text)) or any(looks_like_heading(line) for line in text.split("\n"))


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


def claim_ways(draft: dict) -> list[str]:
    """The sentences of a reply's letter that may show the contractor a way to a claim: a hint for the person who reads it, never proof."""
    from .letter_reply_checks import ways_to_a_claim
    from .technical_query_reply_format import letter_part

    said = re.sub(r"(?ms)^[ \t]*\*\*Basis\*\*.*?(?=^[ \t]*\*\*|\Z)", "", letter_part(draft.get("answer") or ""))  # its quotes are the papers' words
    plain = re.sub(r"[ \t]?\[S\d{1,3}[^\]]{0,900}\]|[*_`]", "", said)
    return list(dict.fromkeys(" ".join(x.split()) for x in ways_to_a_claim(plain)))
