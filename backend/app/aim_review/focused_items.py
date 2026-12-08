"""EVERY CHECKLIST ITEM ACCOUNTED FOR IN THE FOCUSED REVIEW (8 Dec 2026). Measured on three papers: when the focused review
(`focused`) replaced the per-item judge, every point it lost was "not asked": the writer and the checking engineer were given the
checklist only as topics with no ids, and only the nine generic checks had to be reported, so an item no one took up left no trace.
The usefulness of the focused review (no row per met item) is kept; what changes is the account:

1. The checking engineer reports EVERY checklist item by its id (`items_of`): "raised" (by the comment id that raises it), "no
   defect found", "not applicable" or "cannot judge" (with why). A writer's or checker's comment whose basis names an item's rule id
   accounts for that item as raised (`by_basis`). Across parts, the strongest status is kept.
2. The items still unaccounted for are put to the AI ONCE MORE (`sweep`, one call per part, only those items, with their rules):
   it adds a comment for a real problem and reports each item. Nothing else is asked again; a failed sweep is a failed step.
3. An item still unaccounted for, or one the AI could not judge, is a line of its own on All points (`not_judged_lines`): Question
   "not judged (<why>)", code note `NOT_JUDGED`, never sent to the contractor, counted by the completeness check like every line.
   The run record keeps the account as counts (`record`): never a judgement that silently disappears.

Items that are "no defect found" or "not applicable" get no row (that is the focused review's gain); their count is in the run
record. AI words in a why go through `focused.safe`. No model of its own, no network: every request goes through the run's model.
"""

from __future__ import annotations

import json

RAISED, NO_DEFECT, NOT_APPLICABLE, CANNOT = (
    "raised",
    "no defect found",
    "not applicable",
    "cannot judge",
)
STATUSES = (RAISED, NO_DEFECT, NOT_APPLICABLE, CANNOT)
STEP_SWEEP = (
    "aim_check_items"  # the AI's second ask, only for the items no answer accounted for
)
COVERAGE_STEP = (
    "aim_item_coverage"  # code's row in the run record: the account, counts only
)
SWEEP_MAX_TOKENS = 16000
#: The why of a not-judged line (fixed code words; an AI why is added after `CANNOT_WHY`, through `focused.safe`).
NOT_REPORTED = "no AI step reported this checklist item"
STOPPED = "the review stopped before this item was judged"
SWEEP_FAILED = "the ask for the items not yet judged failed"
CANNOT_WHY = "the checking engineer could not judge it"
NO_COMMENT = "it was reported raised, but no comment of this review raises it"
_WHY_MAX = 160


def _dumps(o) -> str:
    return json.dumps(o, ensure_ascii=False)


def _put(seen: dict, item: str, status: str, by: str = "", why: str = "") -> None:
    """Every claim about an item is kept (`status_of` decides at the end, against the comments that are really there): the comment ids
    that are said to raise it, the first "cannot judge" with its why, and whether any part found no defect or no application."""
    e = seen.setdefault(
        item, {"by": [], "cannot": None, "no_defect": False, "na": False}
    )
    if status == RAISED:
        e["by"].append(by)
    elif status == CANNOT:
        e["cannot"] = why if e["cannot"] is None else e["cannot"]
    elif status == NO_DEFECT:
        e["no_defect"] = True
    else:
        e["na"] = True


def live_of(comments: list[dict]) -> dict[str, dict]:
    """{comment id: the comment} for every comment still standing: one not taken off, and one merged into a comment still standing
    (its own basis is kept for the check)."""
    by_id = {c["id"]: c for c in comments}
    live = {}
    for c in comments:
        if c.get("off"):
            continue
        live[c["id"]] = c
        for a in c.get("absorbed") or []:
            if a in by_id:
                live[a] = by_id[a]
    return live


def _raises(c: dict | None, item: str, m: dict) -> bool:
    """The comment is there and may raise the item: its basis names this item's rule, or no rule of this review (engineering
    knowledge, a book and clause); never a comment whose basis is ANOTHER item's rule."""
    if c is None:
        return False
    rule = str((c.get("basis") or {}).get("rule") or "")
    return rule == item or rule not in m["items"]


def status_of(item: str, seen: dict, live: dict, m: dict) -> tuple[str | None, str]:
    """(the item's status, its why) against the comments standing: raised only by a comment that is there and may raise it; then
    "cannot judge" from ANY part (an unread page is never the author's omission); then no defect, then not applicable; else None
    (not accounted for)."""
    e = seen.get(item)
    if e is None:
        return None, ""
    if any(_raises(live.get(b), item, m) for b in e["by"]):
        return RAISED, ""
    if e["cannot"] is not None:
        return CANNOT, e["cannot"]
    if e["no_defect"]:
        return NO_DEFECT, ""
    if e["na"]:
        return NOT_APPLICABLE, ""
    return None, NO_COMMENT if e["by"] else ""


def by_basis(comments: list[dict], m: dict, seen: dict) -> None:
    """Each comment whose basis names a rule id of this review accounts for that item as raised (checked again at the end)."""
    for c in comments:
        rule = str((c.get("basis") or {}).get("rule") or "")
        if rule in m["items"]:
            _put(seen, rule, RAISED, c["id"])


def items_of(out, m: dict, seen: dict) -> int:
    """The item rows of one answer into `seen`. Returns the rows that could not be read (an unknown id, an unknown status, a row that
    is not an object). A "raised" row is only a claim: `status_of` keeps it when its comment is there and may raise the item."""
    rows = out.get("items") if isinstance(out, dict) else None
    if rows is None or rows == "":
        return 0
    if not isinstance(rows, list):
        return 1
    bad = 0
    for row in rows:
        if not isinstance(row, dict):
            bad += 1
            continue
        item = str(row.get("item") or row.get("id") or "").strip()
        status = str(row.get("status") or "").strip().lower()
        if item not in m["items"] or status not in STATUSES:
            bad += 1
            continue
        why = " ".join(str(row.get("why") or "").split())[:_WHY_MAX]
        _put(seen, item, status, str(row.get("by") or "").strip()[:8], why)
    return bad


def missing(m: dict, seen: dict, live: dict) -> list[str]:
    """The items no answer accounted for (a "raised" with no comment standing that raises it included), in checklist order."""
    return [i for i in m["items"] if status_of(i, seen, live, m)[0] is None]


def _bar() -> str:
    from . import focused_prompts as FP

    return FP.BAR_RULES if FP.bar_on() else ""


def sweep(state, mdl, paper, m: dict, parts, known: list[dict], lead: str, start: int, cancelled=None, seen=None) -> list[dict]:  # fmt: skip
    """The items still unaccounted for, asked ONCE more, one call per part (stopping when none is left): the new comments (E ids
    from `start` + 1, each noted as added by the checking engineer). A failed call is a failed step; its items stay unaccounted."""
    from . import faults
    from . import focused as F
    from . import focused_prompts as FP
    from .engine import StepFailed

    seen = seen if seen is not None else {}
    adds: list[dict] = []
    bad = 0
    for k in range(len(parts)):
        left = missing(m, seen, live_of(known + adds))
        if not left or F._stopped(state, cancelled):
            break
        prompt = FP.SWEEP_TASK % {
            "part": F._part_line(paper, parts, k), "identity": F._identity(state), "books": F._books_text(m),
            "rules": F._rules_text({**m, "items": {i: m["items"][i] for i in left}}), "basis_rule": FP.BASIS_RULE,
            "bar": _bar(), "item_row": FP.ITEM_ROW, "shape": FP.shape(),
            "comments": "\n".join(_dumps({"id": c["id"], "page": c["page"], "finding": c["finding"]}) for c in known + adds) or "(none)",
        }  # fmt: skip
        try:
            out = F._ask(mdl, STEP_SWEEP, lead, F._cached(paper, parts, k) + F._listed_in(m), prompt, m["carries"], SWEEP_MAX_TOKENS)  # fmt: skip
        except StepFailed as exc:
            if exc.stops_run:
                state.stop(str(exc))
            faults.record(STEP_SWEEP, "item sweep", F._code(exc))
            for i in missing(m, seen, live_of(known + adds)):
                _put(seen, i, CANNOT, "", SWEEP_FAILED)
            break
        new, n = F._comments(out, "E", start + len(adds), "add")
        for c in new:
            c["notes"].append(F.ADDED)
        adds += new
        by_basis(new, m, seen)
        bad += n + items_of(out, m, seen)
    F._unread(STEP_SWEEP, "item sweep", bad)
    return adds


def not_judged_lines(
    m: dict, seen: dict, paper, stopped: bool, live: dict
) -> list[dict]:
    """One All-points line per item not accounted for or not judged: Question "not judged (<why>)", code note `NOT_JUDGED`
    (never sent), with the item's own id, book and clause, as the judge writes one (`steps._decide`)."""
    from . import focused as F
    from . import steps as S

    lines = []
    for i, it in m["items"].items():
        status, got = status_of(i, seen, live, m)
        if status not in (None, CANNOT):
            continue
        if status is None:
            why = got or (STOPPED if stopped else NOT_REPORTED)
        elif got == SWEEP_FAILED:
            why = got
        else:
            why = CANNOT_WHY + (" - " + F.safe(got) if got else "")
        base = {"clause": "", "source": S.KNOWLEDGE, "topic": "", "named_books": []}
        line = S._decide({**base, **it, "id": i}, None, paper, m["books"], why)
        line["book_document_id"] = S.item_book(it, m["books"])
        line["finding_no"] = 1
        lines.append(line)
    return lines


def counts(m: dict, seen: dict, live: dict) -> dict[str, int]:
    """The account as counts: items, and each status (not judged = not accounted for, or "cannot judge")."""
    got = dict.fromkeys((*STATUSES, None), 0)
    for i in m["items"]:
        got[status_of(i, seen, live, m)[0]] += 1
    return {
        "items": len(m["items"]),
        "raised": got[RAISED],
        "no_defect": got[NO_DEFECT],
        "not_applicable": got[NOT_APPLICABLE],
        "not_judged": got[CANNOT] + got[None],
    }


def record(meter, m: dict, seen: dict, live: dict) -> dict[str, int]:
    """The account in the run record (one row of the run's calls, counts only) and, when any item was not judged, a failed step
    ("Steps that did not run" says it in plain words). Returns the counts."""
    from . import faults
    from .engine import CallRecord

    n = counts(m, seen, live)
    note = "; ".join(f"{k} {v}" for k, v in n.items())
    meter.calls.append(CallRecord(step=COVERAGE_STEP, model="code", prompt_chars=0, code="coverage", note=note))  # fmt: skip
    if n["not_judged"]:
        faults.record(
            COVERAGE_STEP,
            "checklist account",
            f"{n['not_judged']} of {n['items']} checklist items not judged",
        )
    return n
