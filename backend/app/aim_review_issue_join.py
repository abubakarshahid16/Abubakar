"""SAME-ISSUE JOINS THROUGH THE ISSUE RECORD (ARCHITECTURE-CONSOLIDATION step 3; duplicate benchmark #2279): for EVERY lane.

Root cause recorded on the benchmark: under AI-first output and the focused review only the Claude-app lane's editor pass joined two
lines, so the writer, the checking engineer and the page pass raising one point gave the engineer two or three rows on the API and on
Local only. This module joins, at store time and for every lane, ONLY the lines that are provably the same point, by line ids; it
never writes a word (REVIEW.md, 7 Dec 2026: let the AI group, let code write the words; 6 Dec 2026: a missed join is WEAK, a false
join WRONG, so joins rest on EXACT equality, never on trimmed or similar words).

  * A JOIN (`same_issue` -> "join") needs ALL of: the same page and the same CODE-VERIFIED quote; the same whole field name
    (`aim_review_one_finding.field_of`: casefold and collapsed spaces only); the same finding class (`deviation_kind`, from the stored
    label); the same action as written (casefold, spaces); the same set of equipment tags code read (`subject_tag`); the same numbers
    with their units in the two comments, as sets, and the same negations ("not", "no", "never" ...); the same stored numbers; and
    the same requirement: the same checklist item of the same rule book and clause (`requirement_of`), or both without one. Under
    two DIFFERENT rule books the lines join only when the books' stored rule records state the same values with units
    (`rule_values`, from `standard_requirements`, never the AI's prose); otherwise they stay two rows and the later one carries the
    team flag `BOOKS_DIFFER`. Never: a value code compared, a line taken off, a line not sent. A group is a CLIQUE (every pair joins).
  * LESS THAN THAT IS NEVER JOINED. Two lines of the same quoted statement that differ in any of the above, but share the field or
    the requirement, and two lines of the same requirement and field on different pages, stay two rows; the later one carries the
    team flag `POSSIBLE` ("possibly the same as row with line N", engineer to confirm). Flags are the team's only, never the
    contractor's words.
  * WRITTEN (`aim_review_issues`, append-only links, line numbers and fixed reasons only): `exact` for a joined line, `proposed_same`
    for a possible repeat, `kept_apart` for rule books that differ.
  * SHOWN (`apply`, from `aim_review_ai_first.groups`): one row of the lines' own words, led by the line of the STRONGEST class (Not
    met, then Question, then AI opinion; `joined_lead`), each other line with its own field, page and rule beside it and its own
    sentence when it differs (`joined_comment`); team flag `JOINED`. Decided rows are never regrouped, a confirmation never joins a
    comment, and a run made before the record is shown exactly as before. The page and the files state "N lines joined into M
    issues" (`shown_joins`, `attach`).

No model call, no network, no new switch: the record is written only for runs that recorded it when they started (`issue-1`).
"""

from __future__ import annotations

import re

#: The row's own key for this module's team flags (`aim_review_ai_first.card` adds them to the row's flags, after its lines' own).
ISSUE_FLAGS = "issue_flags"
#: The team flag on a joined row (never in the contractor's words).
JOINED = "joined by code: one point raised on several lines (the same quoted statement, field, class, action and values), each line's own words kept; to be checked"
#: The team flag on a row that may repeat another row but is not provably the same point (not joined).
POSSIBLE = "possibly the same as row with line {n}: engineer to confirm"
#: The team flag on a row of the same point under another rule book whose stored requirement differs (not joined).
BOOKS_DIFFER = "rule books differ on this point: see row with line {n}"
SAME_POINT = "the same quote, page, field, class, action, tags and values under the same requirement"
SAME_VALUES = "the same quote, page, field, class, action, tags and values; the rule books state the same values"
MAYBE = "the same statement or requirement, but not provably the same point: not joined, engineer to confirm"
OTHER_PAGE = (
    "the same requirement and field on another page: not joined, engineer to confirm"
)
DIFFERENT_BOOKS = "the rule books' stored requirements differ: not joined"
#: (link relation, reason) of each kind of pair `plan` reports apart from the joins.
APART = {"possible": ("proposed_same", MAYBE), "page": ("proposed_same", OTHER_PAGE),
         "books": ("kept_apart", DIFFERENT_BOOKS)}  # fmt: skip

_TAG_SPLIT = re.compile(r"\s*,\s*")
_NUMBER = re.compile(r"[-+]?\d+(?:[.,]\d+)?(?:\s*(?:%|°\s*[cf]|[a-zμ/]+))?")
_WORD = re.compile(r"[a-z']+")
_NEGATIONS = frozenset({"not", "no", "never", "none", "nor", "without", "cannot"})
#: The class order of a joined row's lead line: the strongest first.
_STRENGTH = {"Not met": 0, "Question": 1, "AI opinion": 2}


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


def values_in(text) -> frozenset[str]:
    """The numbers with their units in a text, as a set ("10 bar" is not "10 barg", "10" is not "10 %")."""
    return frozenset(
        " ".join(m.split()) for m in _NUMBER.findall(str(text or "").casefold())
    )


def _negations(text) -> frozenset[str]:
    words = _WORD.findall(str(text or "").casefold())
    return frozenset(w for w in words if w in _NEGATIONS or w.endswith("n't"))


def _numbers(line: dict):
    from .aim_review_store import _json_of

    return _json_of(line.get("numbers_json"))


def _alike(a: dict, b: dict) -> bool:
    """Every part of the point equal (module docstring), the requirement aside."""
    from .aim_review_issues import deviation_kind
    from .aim_review_one_finding import field_of

    fa = field_of(a)
    return (
        bool(fa)
        and fa == field_of(b)
        and deviation_kind(a) == deviation_kind(b)
        and _fold(a.get("action")).casefold() == _fold(b.get("action")).casefold()
        and _tags(a) == _tags(b)
        and values_in(a.get("comment")) == values_in(b.get("comment"))
        and _negations(a.get("comment")) == _negations(b.get("comment"))
        and _numbers(a) == _numbers(b)
    )


def same_issue(a: dict, b: dict, rule_values=None) -> tuple[str, str] | None:
    """("join", reason), ("books" | "possible", reason) for two lines of one quoted statement, or None. `rule_values(line)`: the
    values with units the line's rule record states (a frozenset), or None when it has no stored record."""
    from .aim_review_one_finding import field_of

    if a.get("page") != b.get("page") or _fold(a.get("quote")) != _fold(b.get("quote")):
        return None
    ra, rb = requirement_of(a), requirement_of(b)
    if _alike(a, b):
        if ra == rb:
            return ("join", SAME_POINT)
        if ra is None or rb is None:  # a requirement on one line only: not provably the same point
            return ("possible", MAYBE)
        va = rule_values(a) if rule_values is not None else None
        vb = rule_values(b) if rule_values is not None else None
        if va is not None and va == vb:
            return ("join", SAME_VALUES)
        return ("books", DIFFERENT_BOOKS)
    shares = (ra is not None and ra == rb) or (
        bool(field_of(a)) and field_of(a) == field_of(b)
    )
    return ("possible", MAYBE) if shares else None


def plan(
    lines: list[dict], rule_values=None
) -> tuple[list[tuple[list[int], str]], list[tuple[int, int, str]]]:
    """([(the line numbers of one joined issue, ascending, its reason)], [(line, the lead line of the earlier issue, kind)] of the
    pairs kept apart: "possible" / "page" (`POSSIBLE`) and "books" (`BOOKS_DIFFER`)). Deterministic, in `line_no` order: a line joins
    the FIRST group every member of which it joins; a group of one line is not listed."""
    from .aim_review_one_finding import field_of

    rows = sorted((d for d in lines if candidate(d)), key=lambda d: int(d["line_no"]))
    groups: list[tuple[list[dict], list[str]]] = []
    for line in rows:
        for members, reasons in groups:
            why = [same_issue(m, line, rule_values) for m in members]
            if all(w is not None and w[0] == "join" for w in why):
                members.append(line)
                reasons.extend(w[1] for w in why if w)
                break
        else:
            groups.append(([line], []))
    joined = [
        (
            [int(m["line_no"]) for m in ms],
            SAME_POINT if SAME_POINT in reasons else SAME_VALUES,
        )
        for ms, reasons in groups
        if len(ms) > 1
    ]
    lead_of = {
        int(m["line_no"]): int(ms[0]["line_no"]) for ms, _r in groups for m in ms
    }
    apart: list[tuple[int, int, str]] = []
    for line in rows:
        n = int(line["line_no"])
        for other in rows:
            m = int(other["line_no"])
            if m >= n or lead_of[m] == lead_of[n]:
                continue
            got = same_issue(other, line, rule_values)
            kind = got[0] if got is not None else None
            if kind is None and other.get("page") != line.get("page"):
                req = requirement_of(line)
                if (
                    req is not None
                    and requirement_of(other) == req
                    and field_of(line)
                    and field_of(other) == field_of(line)
                ):
                    kind = "page"
            if kind in APART:
                apart.append((n, lead_of[m], kind))
                break
    return joined, apart


def rule_values_of(conn):
    """`rule_values` read from the stored rule records (`standard_requirements`: the rule book's id and the clause), cached."""
    import sqlite3

    seen: dict[tuple[str, str], frozenset[str] | None] = {}

    def values(line: dict) -> frozenset[str] | None:
        key = (str(line.get("book_document_id") or ""), _fold(line.get("clause")))
        if not all(key):
            return None
        if key not in seen:
            try:
                rows = conn.execute(
                    "SELECT requirement_text FROM standard_requirements WHERE standard_document_id = ? AND clause = ?",
                    key,
                ).fetchall()
            except sqlite3.Error:  # no rule records on this database: nothing provable
                rows = []
            seen[key] = (
                frozenset().union(*(values_in(r[0]) for r in rows)) if rows else None
            )
        return seen[key]

    return values


# ------------------------------------------------------------------ read side


def _lead(members: list[dict]) -> list[dict]:
    """The members, the line of the strongest class first (then by line number), never the first by position alone."""
    return sorted(
        members, key=lambda m: (_STRENGTH.get(str(m.get("label") or ""), 3), m["n"])
    )


def apply(rows: list[dict], points: list[dict], joins: dict) -> list[dict]:
    """The rows of ONE part (comments, or confirmations) with the rows holding the lines of one joined issue made one row (module
    docstring); a row whose line is kept apart from an earlier row carries `POSSIBLE` or `BOOKS_DIFFER`. `joins` =
    `aim_review_issues.joins`. Every line stays in exactly one row (a union); a joined issue only part of whose lines are in this
    part joins those that are."""
    from .aim_review_view import _same_point

    groups = joins.get("groups") or []
    flagged = {
        n: (other, BOOKS_DIFFER if kind == "books" else POSSIBLE)
        for n, (other, kind) in (joins.get("apart") or {}).items()
    }
    if not groups and not flagged:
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
            members = _lead([by_n[n] for n in lines if n in by_n])
            row = _same_point(members, keep_order=True)
            row["n"], row["joined_lead"] = min(lines), members[0]["n"]
            quoted = {(m["page"], m["quote"]) for m in members if m["quote"]}
            if len(quoted) == 1:  # one statement quoted by every line: its words once
                row["quote"] = next(iter(quoted))[1]
            row["comment"] = joined_comment(members)
            row[ISSUE_FLAGS] = list(
                dict.fromkeys(
                    [*(f for r in group for f in r.get(ISSUE_FLAGS) or []), JOINED]
                )
            )
        out.append(row)
    row_of = {n: r["n"] for r in out for n in (r.get("lines") or [r["n"]])}
    for r in out:
        for n in r.get("lines") or [r["n"]]:
            other, words = flagged.get(n, (None, ""))
            if other is not None and row_of.get(other) not in (None, r["n"]):
                words = words.format(n=row_of[other])
                if words not in (r.get(ISSUE_FLAGS) or []):
                    r[ISSUE_FLAGS] = [*(r.get(ISSUE_FLAGS) or []), words]
    return sorted(out, key=lambda g: g["n"])


def joined_comment(members: list[dict]) -> str:
    """The team Comment cell of a joined row, from the lines' own words only (code's frame, no AI words): the lead line's sentence,
    then "The same point at N more place(s): " and each other line's field, page and rule (its own basis, beside it); that line's
    own sentence and quote follow only when they differ from the lead's (an identical sentence is not said twice)."""
    from .aim_review_card import basis_of
    from .aim_review_view import _member

    first, others = members[0], members[1:]
    said = _fold(first.get("comment"))
    parts = []
    for m in others:
        own = basis_of(m)
        if own != basis_of(
            first
        ):  # each line's own basis beside it, never the lead's for all
            m = {**m, "field": f"{m.get('field') or 'no field'} [basis: {own}]"}
        if said and _fold(m.get("comment")) == said:
            same = {**m, "comment": "", "quote": "" if m.get("quote") == first.get("quote") else m.get("quote")}  # fmt: skip
            parts.append(_member(same).removesuffix(": "))
        else:
            parts.append(_member(m))
    n = len(others)
    return f"{first['comment']}\nThe same point at {n} more place{'' if n == 1 else 's'}: " + "; ".join(parts)  # fmt: skip


def shown_joins(rows: list[dict]) -> dict | None:
    """{"lines", "issues", "words"} of the rows shown joined by the issue record (`JOINED`): "N lines joined into M issues", for the
    page and the files' first sheets; None when no row is (a run made before the record, or nothing joined)."""
    joined = [r for r in rows if JOINED in (r.get(ISSUE_FLAGS) or [])]
    if not joined:
        return None
    lines = sum(len(r.get("lines") or [r["n"]]) for r in joined)
    issues = len(joined)
    words = (
        f"{lines} lines joined into {issues} issue{'' if issues == 1 else 's'} by code (the same point raised more than once:"
        " the same quote, field, class, action and values); each joined row lists every line and its own words, and every line"
        " stays on All points"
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
