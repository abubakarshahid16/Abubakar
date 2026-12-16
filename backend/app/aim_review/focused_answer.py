"""THE CHECKING ENGINEER'S ANSWER READ INTO THE RUN (`focused.check`; one answer per request, a request per part and, on the
connected Claude app's lane, per group of checklist items, `focused_groups`): its additions, challenges, answers on the writer's
observations, bar challenges, generic-check coverage and item statuses. Moved out of `focused` unchanged (its size limit)."""

from __future__ import annotations

from . import comment_bar as CB
from . import focused_basis as FB
from . import focused_items as FI


def answer(out, shown, adds, challenges, held, m, seen, items_seen) -> int:
    """One checking-engineer answer read into the run, in place (additions, challenges, observations, coverage, items): unread rows.
    `shown`: the comments this request showed; only they (and its own additions) may be challenged, only the writer's among them
    bar-checked (off the app's lane every comment is shown, as before)."""
    from .focused import ADDED, _challenges, _comments, _rows, safe

    new, n = _comments(out, "E", len(adds), "add")
    for c in new:
        c["notes"].append(ADDED)
    adds += new
    got, n2 = _challenges(out, {c["id"] for c in shown + new})
    if CB.check_on():  # the checker's bar challenge, in this same request: labels only; its answer on each observation routes it
        n2 += CB.record_answers(*_rows(out, "observations"), held, "checker", safe)
        n2 += _bar_checks(out, [c for c in shown if str(c["id"]).startswith("W")])
    FB.coverage_of(out, seen if seen is not None else {})
    n2 += FI.items_of(
        out, m, items_seen if items_seen is not None else {}
    )  # every checklist item accounted for
    challenges += got
    return n + n2


def _bar_checks(out, comments: list[dict]) -> int:
    """The checking engineer's disagreements with the writer's bar (`comment_bar.check_on`): each named writer's comment whose class
    it holds otherwise gets the label (`comment_bar.checker_label`) and its reason in the team note, once (the first part that names
    it). Nothing is moved, removed or relabelled: the writer's bar still decides where the point stands. Returns the unreadable rows."""
    from .focused import _rows, safe

    rows, bad = _rows(out, "bar_check")
    by_id = {c["id"]: c for c in comments}
    for raw in rows:
        if not isinstance(raw, dict) or not raw.get("id"):
            bad += 1
            continue
        c = by_id.get(str(raw["id"]))
        if c is None or c.get("bar_checked"):
            continue
        label = CB.checker_label(c.get("bar"), raw.get("bar"))
        if label:
            c["bar_checked"] = True
            c["notes"].append(
                f"{label} - {safe(raw.get('reason') or 'no reason given')}"
            )
            if label == CB.CHECKER_MAY_BE_DEFECT and CB.is_held(c):
                # the checker holds a writer's observation to be a defect or a needed question: that is its answer, unless it
                # answered the observation itself
                c.setdefault("obs_answer", {"answer": CB.bar_of(raw.get("bar")), "reason": safe(raw.get("reason") or "no reason given"), "by": "checker", "fallback": True})  # fmt: skip
    return bad
