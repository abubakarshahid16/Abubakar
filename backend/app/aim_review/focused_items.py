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
record.

A NOT-JUDGED LINE OBEYS THE CLAUSE RULE OF A JUDGED LINE (independent assessor, 22 Dec 2026: four not-judged rows of a live review
cited a clause the held book does not have, a table row number and "1.0"). Its clause is shown only when the library's rule record
confirms it (`focused._clause`: `clause_place.check`, then the book must print it); anything else is hidden and noted, never guessed.
NOISE (same read): the "could not judge" items are grouped by code's own words (`CANNOT_WHY`), not by the AI's sentence after it, so
more than `GROUP_OVER` of them are ONE line naming each item with its own why; an item of a rule book this run marked as reference
practice only for this paper (`book_owner`, `other_owner`) is never a line of its own citing that book: it is named on one line
`REFERENCE_ONLY` with no book (the book is not governing for this paper). AI words in a why go through `focused.safe`. No model of its own, no network: every request goes through the run's model.
"""

from __future__ import annotations

import json
import re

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
NOT_REPORTED = "Nobody judged this item"
STOPPED = "the review stopped before this item was judged"
SWEEP_FAILED = "the ask for the items not yet judged failed"
CANNOT_WHY = "the checking engineer could not judge it"
#: The why of the items of a rule book that is reference practice only for this paper (`book_owner`): one line, no book named.
REFERENCE_ONLY = (
    "a rule book that is reference practice only for this paper, not governing"
)
NO_COMMENT = "it was reported raised by a comment that is not on the sheet (removed, or never written)"
_WHY_MAX = 160
#: More than this many items not judged for the same why are one grouped line (`_group_line`, id GROUP_ID + number).
GROUP_OVER = 5
GROUP_ID = "NJ"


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


def cited(c: dict, m: dict) -> set[str]:
    """The item ids a comment's basis cites: its rule, read as one id or several ("C001, C002"); only ids of this review."""
    rule = str((c.get("basis") or {}).get("rule") or "")[:400]
    return {t for t in re.split(r"[\s,;/&+]+", rule) if t in m["items"]}


def _raises(c: dict | None) -> bool:
    """The named comment still stands (`live`: not taken off, or merged into one that stands). Whatever its basis: the writer groups
    points, so one comment may rightly raise several items (live run of 8 Dec 2026: 29 of 34 "not judged" items were raised by an
    issued comment whose basis named another item). A comment that is not there, or was removed, raises nothing."""
    return c is not None


def status_of(
    item: str, seen: dict, live: dict, _m: dict | None = None
) -> tuple[str | None, str]:
    """(the item's status, its why) against the comments standing: raised only by a comment that is there and may raise it; then
    "cannot judge" from ANY part (an unread page is never the author's omission); then no defect, then not applicable; else None
    (not accounted for)."""
    e = seen.get(item)
    if e is None:
        return None, ""
    if any(_raises(live.get(b)) for b in e["by"]):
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
        for i in sorted(cited(c, m)):
            _put(seen, i, RAISED, c["id"])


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
        ids = _ids_of(row.get("by")) if status == RAISED else [""]
        for by in ids or [""]:
            _put(seen, item, status, by, why)
    return bad


def _ids_of(by) -> list[str]:
    """The comment ids a "by" names: one ("W003") or several ("W003, W016"); each id at most 8 characters."""
    return [t[:8] for t in re.split(r"[\s,;/&+]+", str(by or "")[:200]) if t]


def missing(m: dict, seen: dict, live: dict) -> list[str]:
    """The items no answer accounted for (a "raised" with no comment standing that raises it included), in checklist order."""
    return [i for i in m["items"] if status_of(i, seen, live, m)[0] is None]


def _bar() -> str:
    from . import focused_prompts as FP

    return FP.bar_rules() if FP.bar_on() else ""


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
    from . import (
        focused_groups as FG,
    )  # on the app's lane the items are asked in groups (off: one request, as before)

    for k in range(len(parts)):
        left = missing(m, seen, live_of(known + adds))
        if not left or F._stopped(state, cancelled):
            break

        def said() -> str:
            return "\n".join(_dumps({"id": c["id"], "page": c["page"], "finding": c["finding"]}) for c in known + adds) or "(none)"  # noqa: B023 - late binding wanted: what earlier requests added  # fmt: skip

        stop = False
        sub = {**m, "items": {i: m["items"][i] for i in left}}
        for _g, items, line in FG.ask_groups(sub, lambda: FG.fixed_chars(paper, parts, k, m, said())):  # lane: groups  # noqa: B023 - late binding wanted: what earlier requests added  # fmt: skip
            if F._stopped(state, cancelled):
                stop = True
                break
            prompt = FP.SWEEP_TASK % {
                "part": F._part_line(paper, parts, k) + line, "identity": F._identity(state), "books": F._books_text(m),
                "rules": F._rules_text({**m, "items": items}), "basis_rule": FP.BASIS_RULE,
                "bar": _bar(), "item_row": FP.ITEM_ROW, "shape": FP.shape(), "comments": said(),
            }  # fmt: skip
            try:
                out = F._ask(mdl, STEP_SWEEP, lead, F._cached(paper, parts, k) + F._listed_in(m), prompt, m["carries"], SWEEP_MAX_TOKENS)  # fmt: skip
            except StepFailed as exc:
                if exc.stops_run:
                    state.stop(str(exc))
                faults.record(STEP_SWEEP, "item sweep", F._code(exc))
                still = set(missing(m, seen, live_of(known + adds)))
                for i in (
                    [i for i in items if i in still] if line else still
                ):  # one group of several: its own items
                    _put(seen, i, CANNOT, "", SWEEP_FAILED)
                if line and not exc.stops_run:
                    continue
                stop = True
                break
            new, n = F._comments(out, "E", start + len(adds), "add")
            for c in new:
                c["notes"].append(F.ADDED)
            adds += new
            by_basis(new, m, seen)
            bad += n + items_of(out, m, seen)
        if stop:
            break
    F._unread(STEP_SWEEP, "item sweep", bad)
    return adds


def not_judged_lines(
    m: dict, seen: dict, paper, stopped: bool, live: dict, text=None
) -> list[dict]:
    """The All-points lines of the items not accounted for or not judged: Question "not judged (<why>)", code note `NOT_JUDGED` (never
    sent), with the item's own id, book and clause, as the judge writes one (`steps._decide`), the clause only when the rule record
    confirms it (`text`: the run's book text; None: no clause is confirmed, so none is shown). More than `GROUP_OVER` items with the
    same why (code's own words: the AI's sentence after "could not judge it" does not split them) are ONE Question "N checklist items
    not judged (<why>)" that names each item (id, topic and its own why, none cut): one point on the page, one line in the database,
    one row in each file (review B of #2241: a lazy answer left up to 160 like rows). The items of a reference-practice book are one
    such line whatever their number (`REFERENCE_ONLY`)."""
    from . import focused as F

    by_why: dict[str, list[tuple[str, str]]] = {}
    for i in m["items"]:
        status, got = status_of(i, seen, live, m)
        if status not in (None, CANNOT):
            continue
        own = ""
        if status is None:
            why = got or (STOPPED if stopped else NOT_REPORTED)
        elif got == SWEEP_FAILED:
            why = got
        else:
            why, own = CANNOT_WHY, (F.safe(got) if got else "")
        if _reference_only(m, i):
            why, own = REFERENCE_ONLY, why + (" - " + own if own else "")
        by_why.setdefault(why, []).append((i, own))
    lines, groups = [], 0
    for why, rows in by_why.items():
        if len(rows) > GROUP_OVER or why == REFERENCE_ONLY:
            # one group line per rule book (rule 5, review A of #2334): the line carries its book's id, so a viewer who may not
            # open that book has the line withheld by id (`aim_review_view.book_hidden`), never by finding a name in the words
            by_book: dict[str, list[tuple[str, str]]] = {}
            for i, own in rows:
                by_book.setdefault(_book_id(m, i), []).append((i, own))
            for part in by_book.values():
                groups += 1
                lines.append(_group_line(m, part, why, paper, groups))
        else:
            lines += [
                _item_line(m, i, why + (" - " + own if own else ""), paper, text)
                for i, own in rows
            ]
    return lines


def _reference_only(m: dict, i: str) -> bool:
    """The item rests on a rule book this run marked reference practice only for this paper (`book_owner.mark_checklist`)."""
    return bool(_book_of(m, i).get("other_owner"))


def _book_of(m: dict, i: str) -> dict:
    """The run's book entry the item names (by alias), or {}."""
    return (m.get("books") or {}).get(str(m["items"][i].get("book") or "")) or {}


def _book_id(m: dict, i: str) -> str:
    """The document id of the rule book the item names, whatever its source ('' for none)."""
    it = m["items"][i]
    return str(it.get("book_id") or _book_of(m, i).get("book") or "")


def _named(m: dict, rows: list[tuple[str, str]]) -> list[dict]:
    """[{id, name}] of every book the group's items name: each item's rule book and the books its words name (an always-on item's
    `named_books`), each once: `book_hidden` withholds the line from a viewer who may not open any of them."""
    out: dict[str, str] = {}
    for i, _own in rows:
        if bid := _book_id(m, i):
            out.setdefault(bid, str(_book_of(m, i).get("identifier") or ""))
        for b in m["items"][i].get("named_books") or []:
            if isinstance(b, dict) and b.get("id"):
                out.setdefault(str(b["id"]), str(b.get("name") or ""))
    return [{"id": k, "name": v} for k, v in out.items()]


def _item_line(m: dict, i: str, why: str, paper, text=None) -> dict:
    from . import focused as F
    from . import steps as S

    it = m["items"][i]
    base = {"clause": "", "source": S.KNOWLEDGE, "topic": "", "named_books": []}
    line = S._decide({**base, **it, "id": i}, None, paper, m["books"], why)
    line["book_document_id"] = S.item_book(it, m["books"])
    line["finding_no"] = 1
    line.update(producer="code", requirement_item_id=i)  # the issue record
    # the clause as on a judged line: from the rule record only, never the checklist's own words (assessor, 22 Dec 2026)
    # The note stays the ONE whole not-judged note (`verify._whole_notes`: review A of #2334): an unconfirmed clause is cleared
    # without a second note, so no later step appends its own reading to a point that was not judged.
    note = line.get("code")
    F._clause(line, str(it.get("rule_quote") or ""), text)
    line["code"] = note
    return line


def _group_line(m: dict, rows: list[tuple[str, str]], why: str, paper, k: int) -> dict:
    """ONE line for `rows` ((item id, its own why)), all not judged for `why` and resting on one rule book (or none): its own id
    (NJ001, ...), no clause of its own, every item named with its own why; `named_books` holds the ids of every book its items name,
    so the view withholds it by id from a viewer who may not open one (rule 5)."""
    from . import steps as S

    def name(i: str, own: str) -> str:
        topic = str(m["items"][i].get("topic") or "").strip()
        return " ".join(x for x in (i, topic, f"({own})" if own else "") if x)

    names = "; ".join(name(i, own) for i, own in rows)
    n = len(rows)
    items = f"{n} checklist item{'' if n == 1 else 's'} not judged"
    item = {"id": f"{GROUP_ID}{k:03d}", "clause": "", "source": S.KNOWLEDGE, "topic": items, "named_books": _named(m, rows)}  # fmt: skip
    line = S._decide(item, None, paper, m["books"], why)
    line["comment"] = f"{items} ({why}): {names}"
    line["book_document_id"] = None
    line["finding_no"] = 1
    line["producer"] = "code"  # the issue record
    return line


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
    ("Steps that did not run" says it in plain words; review A2 of #2315: code does not know why an item went unjudged, a failed
    sweep, an item nobody accounted for or a stop, so it never says the papers do not answer it). Returns the counts."""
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
