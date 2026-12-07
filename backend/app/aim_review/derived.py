"""THE FIGURES A PAPER DERIVES, RECOMPUTED BY CODE (independent benchmark, 7 Dec 2026: 15 of 21 misses were derived figures the paper
states that nobody recomputed: a total that is not the sum of its parts, a percentage that does not match its base, a unit
conversion stated wrongly, an area or a flow from stated inputs, a duration that does not match its dates).

AI-FIRST, CALCULATION BY CODE, PAIRING BY AI. After every other step of the review, ONE added step (`STEP`, through the run's own
model, lane and gates; the paper is the only document it carries) asks the AI to LIST each derived figure the paper states: the
figures it is made from (each with its exact quote, page, value and unit as printed), the operation in a small fixed expression form
(`derived_calc.parse`: input ids, numbers, + - * / ^ ( ), pi, sqrt(), days(end, start); no free code) and the stated result. Code then:

  1. finds every quote on its own page (`verify.quote_in`, word for word) and the printed value and unit inside it (exact, never
     trimmed); a figure that may be a thousand or a decimal is not read (`fail_words.ambiguous`);
  2. computes the expression with units (`derived_calc`: the app's unit table, interval arithmetic with the rounding of the printed
     figures, never eval);
  3. AGREES only when the value computed from the PRINTED inputs falls inside the stated figure's own rounding (a whole number
     with no unit is an exact count; a percentage is read times 100 only when the expression multiplies by a literal 100; each
     input must be its own printing of a figure; unit letter case as printed): nothing is written on the paper's points; the
     run's own record (server metadata, `Result.derived`, stored as `derived_json`) says "checked by code". Never AI text.
     WITHIN ROUNDING (the printed inputs miss, their rounding could reach): "not checked" (`ROUNDING`), neither agreement nor
     a question (REVIEW.md: a false agreement is WRONG, a missed one WEAK).
     DISAGREES (not even the inputs' rounding reaches the stated figure): one Question line (`DISAGREES_MARK` in its code note, `aim_review.DERIVED_DISAGREES`) with both figures. It is never
     sent by itself: it waits on the engineer's "Please confirm" list (`aim_review_to_confirm.DERIVED`), like every calculation
     that disagrees (REVIEW.md: code never sends its own verdict). Never Pass, never Fail.
     CANNOT (a quote not on its page, a value not in its quote, an expression outside the form, units code cannot convert):
     "not checked: <reason>" in the run's record and counted on the team file's first sheet. Never Pass, never Fail.

Page text never gives a verdict here: the AI names the figures, code only calculates. A failed call applies nothing and the run's
calls say so. Way back: AIM_DERIVED_FIGURES_ENABLED (off: no call, no line, no record: the review as before). No document text is
logged.
"""

from __future__ import annotations

import logging
import re
from datetime import date

from . import DERIVED_DISAGREES
from . import derived_calc as C

log = logging.getLogger(__name__)

STEP = "aim_derived"
WHAT = "the check of the figures the paper derives"
MAX_FIGURES, MAX_INPUTS, MAX_TOKENS = 40, 12, 8000
CHECKED, DISAGREES, NOT_CHECKED, NOT_RUN = (
    "checked by code",
    "disagrees",
    "not checked",
    "not run",
)
#: The line's source and topic (no held rule book: the paper against its own figures).
SOURCE = "the paper's own figures, calculated by code"
TOPIC = "derived figure"
#: What a percentage written as share / base * 100 is read as when the stated figure is a percentage (said in the record).
HUNDREDFOLD = "the expression gives the percentage itself (x 100)"
#: The reasons code does not compute: a date span inside arithmetic (review round 2: a range of counts is not a printed figure),
#: and a number that multiplies or divides an input already in % (its unit already makes it a share; x 100 in any spelling).
DATE_SPAN = "date span used in a calculation"
PERCENT_CONSTANT = "a constant applied to a percentage"
#: The reason of a figure the printed inputs miss but their rounding could reach: not an agreement and not a disagreement.
ROUNDING = "agrees only within the rounding of the inputs (the printed inputs give another figure)"
_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,19}$")
_WORKING = re.compile(r"\b(?:working|business|work)\s+days?\b", re.IGNORECASE)
_TEXT_MAX = 120

TASK = """TASK S4E - FIGURES THE PAPER DERIVES. Do not judge the paper. List each figure the paper STATES that is CALCULATED from
other figures the paper STATES: a total or subtotal of its parts, a difference, a percentage or share of a base, a unit conversion
(the same figure in two units), an area, a volume, a flow, a mass, a speed, a power or any other product or quotient of stated
figures, a duration between two stated dates. Code recomputes each one; you only say what it is made of.
For each derived figure give:
"what": at most 12 words naming it;
"inputs": each stated figure it is calculated from, as {"id": a short letter id ("a", "b", ...), "page": p, "quote": the exact paper
words (5 to 30 words, ONE page, character for character, no "...") that hold the figure, "value": the figure exactly as printed
(digits and marks only, no unit; a date exactly as printed), "unit": the unit exactly as printed beside or above it ("" for a plain
count, "date" for a date)};
"expression": the calculation in this fixed form ONLY: the input ids, plain numbers, + - * / ^ ( ), pi, sqrt(x), and days(end,
start) for the calendar days from a start date to an end date. A percentage is share / base. A unit conversion is the input id
alone (code converts the units). A power is a whole number 1 to 4. No other words, names or functions;
"result": the stated derived figure, as {"page": p, "quote": "...", "value": "...", "unit": "..."} in the same way.
Only figures whose inputs the paper itself states; at most 40, the most important first. None: {"derived": []}.
Reply COMPACT, with ONE JSON object only and no other words:
{"derived": [{"what": "...", "inputs": [{"id": "a", "page": 1, "quote": "...", "value": "...", "unit": "..."}], "expression": "a + b",
"result": {"page": 1, "quote": "...", "value": "...", "unit": "..."}}]}"""


def on() -> bool:
    """The way-back switch (AIM_DERIVED_FIGURES_ENABLED, ON): off, the step does not run and nothing here changes a review."""
    from app.config import settings

    return bool(getattr(settings, "aim_derived_figures_enabled", True))


def add_lines(paper, state, model, lead: str) -> None:
    """The step (see the module): one call, then code's check of each listed figure. Adds the Question line of each figure code's
    calculation does not match to `state.decided`, and the run's record to `state.derived`. Off: nothing."""
    if not on():
        return
    from . import faults
    from .engine import StepFailed
    from .steps import paper_block

    try:
        out = model.ask(step=STEP, model=lead, system="", cached=paper_block(paper), prompt=TASK,
                        carries={str(paper.paper_id)}, max_tokens=MAX_TOKENS)  # fmt: skip
    except (
        StepFailed
    ) as exc:  # nothing of a failed answer is applied; the run's calls say why
        faults.record(STEP, WHAT, exc)
        state.derived = {"status": NOT_RUN, "why": faults.why_of(exc), "figures": []}
        return
    figures = out.get("derived") if isinstance(out, dict) else None
    if not isinstance(figures, list):
        faults.record(STEP, WHAT, "no list of figures in the answer")
        state.derived = {
            "status": NOT_RUN,
            "why": "no list of figures in the answer",
            "figures": [],
        }
        return
    records, lines = check_all(figures, paper.pages)
    state.decided += lines
    state.derived = {
        "status": "done",
        "listed": len(figures),
        "beyond": max(0, len(figures) - MAX_FIGURES),
        "figures": records,
    }
    log.info(
        "general review: derived figures %s", counts(state.derived)
    )  # counts only, never text


def check_all(figures: list, pages: dict[int, str]) -> tuple[list[dict], list[dict]]:
    """(the record of each listed figure, the Question line of each that disagrees), in the AI's order; at most `MAX_FIGURES`."""
    from app import numparse

    comma = numparse.uses_decimal_comma("\n".join(str(t or "") for t in pages.values()))
    records, lines = [], []
    with numparse.document_context(comma):
        for n, fig in enumerate(figures[:MAX_FIGURES], 1):
            rec = check(fig, pages, comma)
            rec["n"] = n
            records.append(rec)
            if rec["status"] == DISAGREES:
                lines.append(line_of(rec, len(lines) + 1))
    return records, lines


def _text(raw, most: int = _TEXT_MAX) -> str:
    return " ".join(str(raw or "").split())[:most]


def check(fig, pages: dict[int, str], comma: bool) -> dict:
    """One figure's record: {"what", "page", "status", ...}; `NOT_CHECKED` with the reason when code cannot compute it.

    Three outcomes, the same interval rule both ways (REVIEW.md: a false agreement is WRONG, a missed one WEAK):
    `CHECKED` only when the value computed from the PRINTED inputs falls inside the stated figure's own rounding; `DISAGREES`
    only when not even the inputs' rounding can reach the stated figure; anything between is `NOT_CHECKED` (`ROUNDING`)."""
    fig = fig if isinstance(fig, dict) else {}
    result = fig.get("result") if isinstance(fig.get("result"), dict) else {}
    page = result.get("page") if isinstance(result.get("page"), int) else None
    rec = {
        "what": _text(fig.get("what")),
        "page": page,
        "expression": _text(fig.get("expression"), C.MAX_CHARS),
    }
    try:
        tree, inputs, used, computed, point, said = _computed(fig, result, pages, comma)
    except C.Refused as exc:
        return {**rec, "status": NOT_CHECKED, "why": str(exc)}
    unit = str(result.get("unit") or "").strip()
    rec.update(
        stated=f"{_text(result.get('value'), 40)} {unit}".strip(),
        inputs=[_input_record(i, inputs[i]) for i in sorted(used)],
    )
    if said.unit.factor == 0.01 and not said.unit.dims and C.hundredfold(tree):
        # written as share / base * 100 (decided by the expression's structure): the expression gives the percentage number itself
        rec["note"] = HUNDREDFOLD
        computed, point = (
            C.Q(q.lo / 100, q.hi / 100, q.unit) for q in (computed, point)
        )
    factor = said.unit.factor
    rec.update(
        computed=f"{C.shown(point.lo, factor)} {unit}".strip(),
        low=C.shown(computed.lo, factor),
        high=C.shown(computed.hi, factor),
    )
    if "days" in _heads(tree):
        rec["counting_both_days"] = f"{C.shown(point.hi, factor)} {unit}".strip()
    if tree[0] == "days":
        # dates are exact: each count (without and with both days) is a point; no interval arithmetic on dates
        if any(C.agrees(C.Q(n, n, point.unit), said) for n in (point.lo, point.hi)):
            return {**rec, "status": CHECKED}
        return {**rec, "status": DISAGREES, "quote": _text(result.get("quote"), 300)}
    if C.agrees(point, said):
        return {**rec, "status": CHECKED}
    if C.agrees(computed, said):
        return {**rec, "status": NOT_CHECKED, "why": ROUNDING}
    return {**rec, "status": DISAGREES, "quote": _text(result.get("quote"), 300)}


def _computed(fig: dict, result: dict, pages: dict[int, str], comma: bool):
    """(tree, inputs, used ids, the interval with the inputs' rounding, the value from the printed inputs, the stated figure with
    its own rounding); raises `derived_calc.Refused` with the reason code does not compute it."""
    inputs = _inputs(fig.get("inputs"))
    tree = C.parse(str(fig.get("expression") or ""), inputs)
    if tree[0] != "days" and "days" in _heads(tree):
        raise C.Refused(DATE_SPAN)
    used = C.inputs_of(tree)
    percent = {
        i
        for i in used
        if str(inputs[i].get("unit") or "").strip().casefold() != C.DATE
        and C.unit_of(str(inputs[i].get("unit") or "").strip()) == C.unit_of("%")
    }
    if percent and C.constant_on(tree, percent):
        raise C.Refused(PERCENT_CONSTANT)
    _distinct([inputs[i] for i in sorted(used)], pages)
    values = {i: stated(inputs[i], pages, comma, exact=False) for i in sorted(used)}
    computed = C.evaluate(tree, values)
    printed = {i: stated(inputs[i], pages, comma, exact=True) for i in sorted(used)}
    point = C.evaluate(tree, printed)
    said = stated(result, pages, comma, exact=False, count=False)
    if said.date:
        raise C.Refused("the stated figure is a date")
    if "days" in _heads(tree) and _WORKING.search(
        f"{result.get('unit') or ''} {result.get('quote') or ''}"
    ):
        raise C.Refused(
            "working days are not counted by code (the calendar is not known)"
        )
    if computed.unit.dims != said.unit.dims:
        raise C.Refused(
            "the calculation gives another quantity than the stated figure's unit"
        )
    if computed.unit.reference != said.unit.reference:
        raise C.Refused(
            "a gauge and an absolute (or unmarked) pressure are not compared by code"
        )
    return tree, inputs, used, computed, point, said


def _distinct(items: list, pages: dict[int, str]) -> None:
    """Each input is its own printed figure: inputs that read the same figure on one page must point (by their quotes' places) to
    as many different printings of it; when that cannot be shown, code does not compute the figure."""
    from .verify import norm

    groups: dict = {}
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("page"), int):
            key = (item["page"], norm(str(item.get("value") or "")))
            groups.setdefault(key, []).append(str(item.get("quote") or ""))
    for (page, value), quotes in groups.items():
        if len(quotes) > 1 and not _matched(
            [_places(value, q, norm(pages.get(page) or "")) for q in quotes]
        ):
            raise C.Refused("one printed figure is used as two inputs")


def _places(value: str, quote: str, page: str) -> set[int]:
    """The places on the (folded) page of each printing of `value` inside each place of `quote` there."""
    from .verify import norm

    q = norm(quote)
    out: set[int] = set()
    start = page.find(q) if q else -1
    while start >= 0:
        out |= {start + m.start() for m in _number(value).finditer(q)}
        start = page.find(q, start + 1)
    return out


def _matched(candidates: list[set[int]]) -> bool:
    """Every input gets a printing of its own (a matching; a dozen inputs at most)."""
    owner: dict[int, int] = {}

    def take(i: int, seen: set[int]) -> bool:
        for place in candidates[i] - seen:
            seen.add(place)
            if place not in owner or take(owner[place], seen):
                owner[place] = i
                return True
        return False

    return all(take(i, set()) for i in range(len(candidates)))


def _heads(tree) -> set[str]:
    out = {tree[0]}
    for t in tree[1:]:
        if isinstance(t, tuple):
            out |= _heads(t)
    return out


def _inputs(raw) -> dict[str, dict]:
    if not isinstance(raw, list) or not raw:
        raise C.Refused("no inputs were given")
    if len(raw) > MAX_INPUTS:
        raise C.Refused(f"more than {MAX_INPUTS} inputs")
    out: dict[str, dict] = {}
    for item in raw:
        ident = str(item.get("id") or "") if isinstance(item, dict) else ""
        if not _ID.match(ident) or ident in C.FUNCTIONS or ident in C.CONSTANTS:
            raise C.Refused("an input id is not a short name of letters and digits")
        if ident in out:
            raise C.Refused("two inputs have the same id")
        out[ident] = item
    return out


def _input_record(ident: str, item: dict) -> dict:
    return {"id": ident, "page": item.get("page") if isinstance(item.get("page"), int) else None,
            "value": _text(item.get("value"), 40), "unit": _text(item.get("unit"), 20)}  # fmt: skip


def stated(
    item, pages: dict[int, str], comma: bool, *, exact: bool, count: bool = True
) -> C.Q:
    """A figure as the paper states it, checked by code: its quote on its page (word for word), its printed value and unit inside the
    quote; then its quantity (`derived_calc.quantity`). Raises `derived_calc.Refused` with the reason."""
    from app import numparse
    from app.document_register import parse_date

    from .fail_words import ambiguous
    from .verify import quote_in

    item = item if isinstance(item, dict) else {}
    page, quote = item.get("page"), str(item.get("quote") or "")
    value, unit = (
        str(item.get("value") or "").strip(),
        str(item.get("unit") or "").strip(),
    )
    if not isinstance(page, int) or page not in pages:
        raise C.Refused("a figure's page is not a page of the paper")
    if not quote_in(quote, pages[page], loose=False):
        raise C.Refused("a figure's quote is not found on its page")
    if not value or len(value) > 40 or not _in_quote(value, quote, digits=True):
        raise C.Refused("a figure's value is not in its quote as printed")
    if unit.casefold() == C.DATE:
        iso = parse_date(value)
        if not iso:
            raise C.Refused("a date is not read unambiguously")
        return C.a_date(date.fromisoformat(iso).toordinal())
    if ambiguous(value):
        raise C.Refused(
            "a figure may be a thousand or a decimal (one digit mark, three digits after it)"
        )
    number = numparse.parse_value(value)
    if number is None:
        raise C.Refused("a figure is not read as one number")
    if unit and not _in_quote(unit, quote, digits=False):
        raise C.Refused("a figure's unit is not in its quote as printed")
    # an INPUT that is a whole number with no unit is a count (exact); a stated result keeps its own printed rounding
    count = count and not unit and re.fullmatch(r"[+-]?\d+", value) is not None
    return C.quantity(
        float(number), value, C.unit_of(unit), exact=exact or count, comma_decimal=comma
    )


def _in_quote(part: str, quote: str, *, digits: bool) -> bool:
    """`part` stands in the quote whole (spacing, case and typography folded as the quote check folds them): a value not inside a
    longer figure, a unit not inside a longer word."""
    from .verify import norm

    p = norm(part)
    if not p:
        return False
    if digits:
        return _printed(p, quote) > 0
    return (
        re.search(r"(?<![A-Za-z])" + re.escape(p) + r"(?![\w])", norm(quote))
        is not None
    )


#: A number token's edges: not inside a longer figure, not after a minus sign or a letter (a unit's "2" in "m2"); "x"
#: (a multiplier, "4x25") may stand before it.
_NUM_BEFORE = r"(?<![0-9A-WYZa-wyz_.,\-\u2212\u2013])"
_NUM_AFTER = r"(?![\d]|[.,]\d)"


def _printed(value: str, text: str) -> int:
    """How often `value` stands in `text` as a whole number token (both folded as the quote check folds them)."""
    from .verify import norm

    if not norm(value):
        return 0
    return len(_number(value).findall(norm(text)))


def _number(value: str) -> re.Pattern:
    from .verify import norm

    return re.compile(_NUM_BEFORE + re.escape(norm(value)) + _NUM_AFTER)


def line_of(rec: dict, k: int) -> dict:
    """The Question line of a figure whose stated value code's calculation does not match (a new dict; the engine's line shape)."""
    page = rec.get("page")
    made = ", ".join(f"{i['id']} = {i['value']} {i['unit']}".strip() + (f" (page {i['page']})" if i.get("page") else "")
                     for i in rec.get("inputs") or [])  # fmt: skip
    spread = (
        f"; counting both the start and the end day it is {rec['counting_both_days']}"
        if rec.get("counting_both_days")
        else f" (between {rec['low']} and {rec['high']} with the rounding of the printed figures)"
        if rec.get("low") != rec.get("high")
        else ""
    )
    what = rec.get("what") or "a stated figure"
    comment = (
        f"The paper states {what} as {rec['stated']}"
        + (f" (page {page})" if page else "")
        + ". Calculated from the figures the "
        f"paper states ({made}) as {rec['expression']}, it is {rec['computed']}{spread}. Please check the calculation and correct "
        "the stated figure, or the figures it is calculated from."
    )
    return {
        "item_id": f"DF{k}",
        "label": "Question",
        "field": _text(what, 80),
        "page": page,
        "quote": rec.get("quote") or "",
        "comment": comment,
        "source": SOURCE,
        "topic": TOPIC,
        "code": f"{DERIVED_DISAGREES}: code gives {rec['computed']}, the paper states {rec['stated']}".replace(
            ";", ","
        ),
    }


# ------------------------------------------------------------------ what the run's record says (team first sheet, the page's JSON)


def counts(record) -> dict:
    """{"listed", "checked", "disagrees", "not_checked", "beyond", "status"}: counts only, never text."""
    if not isinstance(record, dict):
        return {}
    figs = [f for f in record.get("figures") or [] if isinstance(f, dict)]
    by = {
        s: sum(1 for f in figs if f.get("status") == s)
        for s in (CHECKED, DISAGREES, NOT_CHECKED)
    }
    return {"status": record.get("status"), "listed": int(record.get("listed") or len(figs)), "checked": by[CHECKED],
            "disagrees": by[DISAGREES], "not_checked": by[NOT_CHECKED], "beyond": int(record.get("beyond") or 0)}  # fmt: skip


def words(record) -> str | None:
    """The team file's first-sheet sentence of a run that has a record; None for a run without one (the switch off, an older run)."""
    if not isinstance(record, dict):
        return None
    if record.get("status") == NOT_RUN:
        return f"Not checked: the step did not run ({_text(record.get('why'), 160)}). No stated figure was recomputed by code."
    c = counts(record)
    why: dict[str, int] = {}
    for f in record.get("figures") or []:
        if isinstance(f, dict) and f.get("status") == NOT_CHECKED:
            why[str(f.get("why") or "no reason")] = (
                why.get(str(f.get("why") or "no reason"), 0) + 1
            )
    reasons = "; ".join(
        f"{n}: {w}" for w, n in sorted(why.items(), key=lambda x: (-x[1], x[0]))
    )
    return (
        f"{c['listed']} figures the paper derives were listed by the AI (pairing by AI): {c['checked']} checked by code and agree, "
        f"{c['disagrees']} disagree with code's calculation (on the sheet of confirmations, for the engineer), {c['not_checked']} "
        f"not checked{(' (' + reasons + ')') if reasons else ''}"
        + (
            f"; {c['beyond']} more listed were not checked (over {MAX_FIGURES})"
            if c["beyond"]
            else ""
        )
        + ". None is a Pass or a Fail."
    )


def recorded(build):
    """`aim_review_view.build` as `calc_flags.recorded` gives it, with `view["derived"]` (`view_of` of the run's stored record; no key
    when the step was off or the run is older): the team file's first sheet (`aim_review_to_confirm.first_sheet`) and the completeness check read it."""
    import functools
    import json

    from .calc_flags import recorded as with_numbers

    inner = with_numbers(build)

    @functools.wraps(build)
    def viewed(conn, run: dict, *args, **kw):
        view = inner(conn, run, *args, **kw)
        try:
            stored = json.loads(run.get("derived_json") or "null")
        except ValueError:
            stored = None
        derived = view_of(stored)
        if (
            derived is not None
        ):  # the step off (or an older run): no key at all, the page's JSON as before
            view["derived"] = derived
        return view

    return viewed


def view_of(record) -> dict | None:
    """The run's record for the page's JSON: the counts and each figure's record (server metadata; no AI wording is shown as code's)."""
    if not isinstance(record, dict):
        return None
    return {
        "counts": counts(record),
        "figures": list(record.get("figures") or []),
        "words": words(record),
    }
