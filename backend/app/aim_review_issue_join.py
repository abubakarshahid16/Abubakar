"""SAME-ISSUE JOINS THROUGH THE ISSUE RECORD (ARCHITECTURE-CONSOLIDATION step 3; duplicate benchmark #2279): for EVERY lane.

Root cause recorded on the benchmark: under AI-first output and the focused review only the Claude-app lane's editor pass joined two
lines, so the writer, the checking engineer and the page pass raising one point gave the engineer two or three rows on the API and on
Local only, and on the app whenever the editor was not asked. This module joins the lines that are ONE issue for every lane, at store
time, from what the model itself recorded on each line (REVIEW.md, 7 Dec 2026: let the AI group, let code write the words):

  * WHAT THE MODEL PROPOSED: the requirement it judged (`requirement_item_id`, the checklist item its comment cites, kept by step 2,
    with the rule book and clause: `requirement_of`) and the statement of the paper it quoted (the CODE-VERIFIED quote and its page).
    Two lines that quote the SAME verified statement of the same page are about the same subject; they are one issue when
      (a) the model cited the same requirement for both, and either they name the same field or two DIFFERENT steps wrote them
          (the writer and the checking engineer, the page pass: a repeat under another field name; one step's two comments under
          one requirement are two points it meant, `_other_producers`), or
      (b) the requirements differ or one is not stated, but both name the same field (`aim_review_one_finding.field_of`, the whole
          name as written: never "the same field" by trimming words) and are the same kind of finding (`deviation_kind`).
  * WHAT CODE REFUSES (a missed join is WEAK, a false one WRONG): a line without a verified quote or page, a line taken off, a value
    code compared (it keeps its own row), different stated numbers, different equipment tags code read in the quotes (both
    present), a Not met with a Question. A group is a CLIQUE: every pair in it passes (no chain A-B-C joins A and C on nothing).
  * ACROSS PAGES nothing is joined: two lines of the same requirement and field on different pages stay two rows, and the later one
    carries the team flag `POSSIBLE` ("possibly the same as row ...", engineer to confirm) -- never in the contractor's words.
  * WHAT IS WRITTEN (`aim_review_issues`, append-only links): each joined line gets an `exact` link to the group's lead issue (made by
    code, with the reason); the lead issue lists every line as its evidence, the others say "joined"; a cross-page pair gets a
    `proposed_same` link. Line numbers only: no words are written by this step, and nothing is dropped (`rows` is a union).
  * HOW IT IS SHOWN (`apply`, from `aim_review_ai_first.groups`): the rows holding the lines of one joined issue become ONE row of
    the lines' own words (`aim_review_view._same_point`: the first line's words, then every other line's field, page, rule, comment
    and quote, whole; the "Lines" cell lists every line), flagged `JOINED` for the team. A group an engineer decided is never
    regrouped (it is not offered here), a confirmation is never joined with a comment (each part on its own), and a run made before
    the record (no links) is shown exactly as before. The page and the team file's first sheet state "N lines joined into M issues" (`shown_joins`).

No model call, no network, no new switch: the record is written only for runs that recorded it when they started (`issue-1`).
"""

from __future__ import annotations

import re

#: The row's own key for this module's team flags (`aim_review_ai_first.card` adds them to the row's flags, after its lines' own).
ISSUE_FLAGS = "issue_flags"
#: The team flag on a joined row (never in the contractor's words).
JOINED = "joined by code: one issue raised on several lines (the same quoted statement), each line's own words kept; to be checked"
#: The team flag on a row whose line has the same requirement and field as another row on another page (not joined).
POSSIBLE = "possibly the same as row with line {n} (the same requirement and field on another page): engineer to confirm"
SAME_REQUIREMENT = (
    "the same verified quote on the same page, under the same requirement"
)
SAME_FIELD = "the same verified quote on the same page, the same field and the same kind of finding"
OTHER_PAGE = (
    "the same requirement and field on another page: not joined, engineer to confirm"
)

_TAG_SPLIT = re.compile(r"\s*,\s*")


def _fold(text) -> str:
    return " ".join(str(text or "").split())


def requirement_of(line: dict) -> tuple[str, str, str] | None:
    """(rule book, checklist item, clause) of the requirement the model judged on this line; None when it cited none."""
    item = str(line.get("requirement_item_id") or "").strip()
    if not item:
        return None
    return (
        str(line.get("book_document_id") or ""),
        item,
        _fold(line.get("clause")),
    )


def _compared(line: dict) -> bool:
    from .aim_review_store import FAIL_BY_CODE, _json_of

    return (
        bool(_json_of(line.get("code_compare_json")))
        or line.get("shown_label") == FAIL_BY_CODE
    )


def candidate(line: dict) -> bool:
    """May this stored line join another at all: a sendable label, a code-verified quote and a page, not taken off, no value code
    compared."""
    from . import aim_review
    from .aim_review_issues import _taken_off

    return (
        line.get("label") in aim_review.SENDABLE
        and bool(_fold(line.get("quote")))
        and line.get("page") is not None
        and not _taken_off(line.get("code_note"))
        and not _compared(line)
    )


def _tags(line: dict) -> frozenset[str]:
    return frozenset(
        t for t in _TAG_SPLIT.split(str(line.get("subject_tag") or "").strip()) if t
    )


def _numbers(line: dict):
    from .aim_review_store import _json_of

    return _json_of(line.get("numbers_json"))


def same_issue(a: dict, b: dict) -> str | None:
    """The reason two candidate lines are one issue (module docstring), or None."""
    from .aim_review_issues import deviation_kind
    from .aim_review_one_finding import field_of

    if a.get("page") != b.get("page") or _fold(a.get("quote")) != _fold(b.get("quote")):
        return None
    kinds = {deviation_kind(a), deviation_kind(b)}
    if kinds == {"not met", "question"}:
        return None
    ta, tb = _tags(a), _tags(b)
    if ta and tb and ta != tb:
        return None
    if _numbers(a) != _numbers(b):
        return None
    fa = field_of(a)
    same_field = bool(fa) and fa == field_of(b)
    ra, rb = requirement_of(a), requirement_of(b)
    if ra is not None and ra == rb and (same_field or _other_producers(a, b)):
        return SAME_REQUIREMENT
    if same_field and len(kinds) == 1:
        return SAME_FIELD
    return None


def _other_producers(a: dict, b: dict) -> bool:
    """Were the two lines written by two DIFFERENT steps (the writer and the checking engineer, the page pass, the sweep)? Two
    comments one step wrote apart under one requirement are two points it meant (two values of one clause, "+Fx" and "-Fx" of one
    load line): only the same field joins them. A line whose producer is not recorded counts as the other's own step."""
    pa, pb = str(a.get("producer") or ""), str(b.get("producer") or "")
    return bool(pa and pb) and pa != pb and "other" not in (pa, pb)


def plan(
    lines: list[dict],
) -> tuple[list[tuple[list[int], str]], list[tuple[int, int]]]:
    """([(the line numbers of one joined issue, ascending, its reason)], [(line, earlier line) of the same requirement and field on
    another page]) over the stored lines (`line_no` order). Deterministic: a line joins the FIRST group every member of which it is
    one issue with (`same_issue`); a group of one line is not listed."""
    from .aim_review_one_finding import field_of

    rows = sorted((d for d in lines if candidate(d)), key=lambda d: int(d["line_no"]))
    groups: list[tuple[list[dict], list[str]]] = []
    for line in rows:
        for members, reasons in groups:
            why = [same_issue(m, line) for m in members]
            if all(why):
                members.append(line)
                reasons.extend(w for w in why if w)
                break
        else:
            groups.append(([line], []))
    joined = [
        (
            [int(m["line_no"]) for m in ms],
            SAME_REQUIREMENT if SAME_REQUIREMENT in reasons else SAME_FIELD,
        )
        for ms, reasons in groups
        if len(ms) > 1
    ]
    lead_of = {
        int(m["line_no"]): int(ms[0]["line_no"]) for ms, _r in groups for m in ms
    }
    proposed: list[tuple[int, int]] = []
    for line in rows:
        n, req, fld = int(line["line_no"]), requirement_of(line), field_of(line)
        if req is None or not fld:
            continue
        for other in rows:
            m = int(other["line_no"])
            if m >= n or other.get("page") == line.get("page"):
                continue
            if requirement_of(other) == req and field_of(other) == fld:
                if lead_of[m] != lead_of[n]:
                    proposed.append((n, lead_of[m]))
                break
    return joined, proposed


# ------------------------------------------------------------------ read side


def apply(rows: list[dict], points: list[dict], joins: dict) -> list[dict]:
    """The rows of ONE part (comments, or confirmations) with the rows holding the lines of one joined issue made one row (module
    docstring); a row whose line has a cross-page match carries `POSSIBLE`. `joins` = `aim_review_issues.joins`. Every line stays
    in exactly one row (a union); a joined issue only part of whose lines are in this part joins those that are."""
    from .aim_review_view import _same_point

    groups = joins.get("groups") or []
    proposed = joins.get("proposed") or {}
    if not groups and not proposed:
        return rows
    by_n = {p["n"]: p for p in points}
    issue_of = {n: i for i, g in enumerate(groups) for n in g}
    merged: dict[object, list[dict]] = {}
    order: list[object] = []
    for r in rows:
        lines = r.get("lines") or [r["n"]]
        keys = {issue_of[n] for n in lines if n in issue_of}
        key = ("issue", min(keys)) if keys else ("row", r["n"])
        if key not in merged:
            merged[key] = []
            order.append(key)
        merged[key].append(r)
    out = []
    for key in order:
        group = merged[key]
        if len(group) == 1:
            row = group[0]
        else:
            lines = sorted({n for r in group for n in (r.get("lines") or [r["n"]])})
            members = [by_n[n] for n in lines if n in by_n]
            row = _same_point(members)
            # one statement quoted by every line (`same_issue`): its words once, as a row of one line shows them
            quoted = {(m["page"], m["quote"]) for m in members if m["quote"]}
            if len(quoted) == 1:
                row["quote"] = next(iter(quoted))[1]
            row[ISSUE_FLAGS] = list(
                dict.fromkeys(
                    [*(f for r in group for f in r.get(ISSUE_FLAGS) or []), JOINED]
                )
            )
        out.append(row)
    row_of = {n: r["n"] for r in out for n in (r.get("lines") or [r["n"]])}
    for r in out:
        for n in r.get("lines") or [r["n"]]:
            other = proposed.get(n)
            if other is not None and row_of.get(other) not in (None, r["n"]):
                words = POSSIBLE.format(n=row_of[other])
                if words not in (r.get(ISSUE_FLAGS) or []):
                    r[ISSUE_FLAGS] = [*(r.get(ISSUE_FLAGS) or []), words]
    return sorted(out, key=lambda g: g["n"])


def shown_joins(rows: list[dict]) -> dict | None:
    """{"lines", "issues", "words"} of the rows shown joined by the issue record (`JOINED`): "N lines joined into M issues", for the
    page and the team file's first sheet; None when no row is (a run made before the record, or nothing joined)."""
    joined = [r for r in rows if JOINED in (r.get(ISSUE_FLAGS) or [])]
    if not joined:
        return None
    lines = sum(len(r.get("lines") or [r["n"]]) for r in joined)
    issues = len(joined)
    words = (
        f"{lines} lines joined into {issues} issue{'' if issues == 1 else 's'} by code (the same quoted statement raised more"
        " than once); each joined row lists every line and its own words, and every line stays on All points"
    )
    return {"lines": lines, "issues": issues, "words": words}


def attach(view: dict) -> dict:
    """The view with `issue_joins` (`shown_joins` over its rows) when a row is shown joined; untouched otherwise (as before)."""
    rows = [
        *view.get("comments", []),
        *view.get("confirmations", []),
        *view.get("rejected_before", []),
    ]
    joined = shown_joins(rows)
    if joined:
        view["issue_joins"] = joined
    return view
