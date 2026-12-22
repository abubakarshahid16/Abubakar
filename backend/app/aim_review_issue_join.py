"""SAME-ISSUE JOINS THROUGH THE ISSUE RECORD (ARCHITECTURE-CONSOLIDATION step 3; duplicate benchmark #2279): for EVERY lane.

Root cause recorded on the benchmark: under AI-first output and the focused review only the Claude-app lane's editor pass joined two
lines, so the writer, the checking engineer and the page pass raising one point gave the engineer two or three rows on the API and on
Local only. This module joins, at store time and for every lane, ONLY lines that are the same point WORD FOR WORD, by line ids; it
never writes a word and never infers meaning (REVIEW.md, 7 Dec 2026: code cannot prove that a sentence keeps the meaning; let the AI
group, let code write the words. Two review rounds of #2289 found value and negation checks joining opposites: max vs min, barg vs
bara, missing vs present, two vs three. The AI-proposed grouping is the next step, not this module).

  * A JOIN (`same_issue` -> "join") needs ALL of: the same page and the same CODE-VERIFIED quote; the same whole field name
    (`aim_review_one_finding.field_of`); the same finding class (`deviation_kind`, from the stored label); the same action and the
    same comment sentence, IDENTICAL after collapsing spaces (case kept in the sentence, folded only in the action; nothing else stripped, no values or words
    parsed); the same set of equipment tags code read (`subject_tag`); the same stored numbers; and the same requirement (the same
    checklist item of the same rule book and clause, `requirement_of`, or both without one). Never: a value code compared, a line
    taken off, a line not sent. A group is a CLIQUE (every pair joins).
  * ACROSS RULE BOOKS NOTHING IS JOINED: two lines of the same field on the same page under two different books stay two rows; the
    later one carries the team flag `TWO_BOOKS` (no claim that the books agree or differ).
  * ANYTHING ELSE that shares the quoted statement and the field or the requirement (or, for a checking engineer's add on the
    writer's statement, the rule book and class: `_checker_repeat`), and the same requirement and field on another
    page, stays two rows; the later one carries the team flag `POSSIBLE` ("possibly the same as row with line N", engineer to
    confirm). Flags are the team's only, never the contractor's words.
  * WRITTEN (`aim_review_issues`, append-only links, line numbers and fixed reasons only): `exact` for a joined line, `proposed_same`
    for a possible repeat, `kept_apart` for two rule books on one point.
  * SHOWN (`apply`, from `aim_review_ai_first.groups`): one row of the lines' own words, led by the line of the STRONGEST class (Not
    met, then Question, then AI opinion; `joined_lead`), each other line with its own field, page and rule beside it (`joined_comment`;
    the identical sentence is not said twice); team flag `JOINED`. Decided rows are never regrouped, a confirmation never joins a
    comment, and a run made before the record is shown exactly as before. The page and the files state "N lines joined into M
    issues" (`shown_joins`, `attach`).

No model call, no network, no new switch: the record is written only for runs that recorded it when they started (`issue-1`).

STEP 4 (`aim_review_same_issue`, the connected Claude app only): the pairs this module flags (`pairs`: possibly the same, the same
requirement and field on another page, two rule books) go to the AI, which says which lines are the SAME decision for the contractor;
code joins a group only when every pair of it was flagged here and passes code's guards, as `ai_joined` links. Such a row is shown as
any joined row (its lines' own words, the strongest class first, each line with its own basis and rule) and carries `AI_JOINED`
instead of `JOINED`; `shown_joins` counts the two kinds apart.
"""

from __future__ import annotations

import re

#: The row's own key for this module's team flags (`aim_review_ai_first.card` adds them to the row's flags, after its lines' own).
ISSUE_FLAGS = "issue_flags"
#: The team flag on a joined row (never in the contractor's words).
JOINED = "joined by code: one point raised word for word on several lines (the same quote, field, class, action and sentence), each line kept; to be checked"
#: The team flag on a row whose lines the AI judged one point (`aim_review_same_issue`, step 4; code's guards passed, never word for word).
AI_JOINED = "joined: the AI judged these the same point (to be checked)"
#: The team flag on a row that may repeat another row but is not the same point word for word (not joined).
POSSIBLE = "possibly the same as row with line {n}: engineer to confirm"
#: The team flag on a row of the same field and page as another row under another rule book (not joined, no claim either way).
TWO_BOOKS = "two rule books cover this point: see row with line {n}"
SAME_POINT = "word for word the same point: quote, page, field, class, action, sentence, tags and requirement"
MAYBE = "the same statement or requirement, but not word for word the same point: not joined, engineer to confirm"
OTHER_PAGE = (
    "the same requirement and field on another page: not joined, engineer to confirm"
)
OTHER_BOOK = "the same field on the same page under another rule book: never joined"
#: (link relation, reason) of each kind of pair `plan` reports apart from the joins.
APART = {"possible": ("proposed_same", MAYBE), "page": ("proposed_same", OTHER_PAGE),
         "books": ("kept_apart", OTHER_BOOK)}  # fmt: skip

_TAG_SPLIT = re.compile(r"\s*,\s*")
#: The class order of a joined row's lead line: the strongest first.
_STRENGTH = {"Not met": 0, "Question": 1, "AI opinion": 2}


def _fold(text) -> str:
    return " ".join(str(text or "").split())


def _same_words(a, b) -> bool:
    """Identical after collapsing spaces only: case is kept ("10 MPa" is not "10 mPa") and nothing else is stripped (an empty text is
    never the same as anything)."""
    fa = _fold(a)
    return bool(fa) and fa == _fold(b)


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


def _other_books(a: dict, b: dict) -> bool:
    ra, rb = requirement_of(a), requirement_of(b)
    return ra is not None and rb is not None and ra[0] != rb[0]


def same_issue(a: dict, b: dict) -> tuple[str, str] | None:
    """("join", reason), ("books" | "possible", reason) for two lines of one page, or None (module docstring)."""
    from .aim_review_issues import deviation_kind
    from .aim_review_one_finding import field_of

    if a.get("page") != b.get("page"):
        return None
    fa = field_of(a)
    same_field = bool(fa) and fa == field_of(b)
    if same_field and _other_books(a, b):
        return ("books", OTHER_BOOK)
    if _fold(a.get("quote")) != _fold(b.get("quote")):
        return None
    ra = requirement_of(a)
    if (
        same_field
        and ra == requirement_of(b)
        and deviation_kind(a) == deviation_kind(b)
        and _fold(a.get("action")).casefold() == _fold(b.get("action")).casefold()
        and _same_words(a.get("comment"), b.get("comment"))
        and _tags(a) == _tags(b)
        and _numbers(a) == _numbers(b)
    ):
        return ("join", SAME_POINT)
    shares = (
        same_field
        or (ra is not None and ra == requirement_of(b))
        or _checker_repeat(a, b)
    )
    return ("possible", MAYBE) if shares else None


def repeat_only(a: dict, b: dict) -> bool:
    """A "possible" pair flagged ONLY as the checking engineer's add on the writer's statement (`_checker_repeat`): same page and
    quote, but neither the same field nor the same requirement. Its reason words differ (`aim_review_same_issue.WHY`)."""
    from .aim_review_one_finding import field_of

    if a.get("page") != b.get("page") or _fold(a.get("quote")) != _fold(b.get("quote")):
        return False
    fa, ra = field_of(a), requirement_of(a)
    return (
        not (fa and fa == field_of(b))
        and not (ra is not None and ra == requirement_of(b))
        and _checker_repeat(a, b)
    )


#: Who adds lines after the writer, having been given the writer's comments (`aim_review.focused.producers`).
_ADDERS = frozenset({"checker", "sweep"})


def _checker_repeat(a: dict, b: dict) -> bool:
    """A CHECKING ENGINEER'S ADD ON THE WRITER'S STATEMENT (independent assessor, 22 Dec 2026: the checking engineer re-raised the
    writer's point in its own words, with another field name and checklist item, and the same issue stood twice with no mark). Two
    lines of one page with the same code-verified quote (checked by `same_issue`): one the writer's, the other an add of the checking
    engineer, under the same rule book (both none included) and of the same class. Stored facts only, never a word of either
    sentence. FLAGGED, never joined by code ("shall" and "shall not" on one quote are two points: REVIEW.md, 7 Dec 2026): the row says
    "possibly the same", and the pair is offered to the AI grouping step (`aim_review_same_issue`), whose guards decide."""
    from .aim_review_issues import deviation_kind

    who = {str(a.get("producer") or ""), str(b.get("producer") or "")}
    return (
        "writer" in who
        and bool(who & _ADDERS)
        and str(a.get("book_document_id") or "") == str(b.get("book_document_id") or "")
        and deviation_kind(a) == deviation_kind(b)
    )


def plan(
    lines: list[dict],
) -> tuple[list[tuple[list[int], str]], list[tuple[int, int, str]]]:
    """([(the line numbers of one joined issue, ascending, its reason)], [(line, the lead line of the earlier issue, kind)] of the
    pairs kept apart: "possible" / "page" (`POSSIBLE`) and "books" (`TWO_BOOKS`)). Deterministic, in `line_no` order: a line joins
    the FIRST group every member of which it joins; a group of one line is not listed."""
    rows = sorted((d for d in lines if candidate(d)), key=lambda d: int(d["line_no"]))
    groups: list[list[dict]] = []
    for line in rows:
        for members in groups:
            why = [same_issue(m, line) for m in members]
            if all(w is not None and w[0] == "join" for w in why):
                members.append(line)
                break
        else:
            groups.append([line])
    joined = [
        ([int(m["line_no"]) for m in ms], SAME_POINT) for ms in groups if len(ms) > 1
    ]
    lead_of = {int(m["line_no"]): int(ms[0]["line_no"]) for ms in groups for m in ms}
    apart: list[tuple[int, int, str]] = []
    for line in rows:
        n = int(line["line_no"])
        for other in rows:
            m = int(other["line_no"])
            if m >= n or lead_of[m] == lead_of[n]:
                continue
            kind = flag_kind(other, line)
            if kind in APART:
                apart.append((n, lead_of[m], kind))
                break
    return joined, apart


def flag_kind(other: dict, line: dict) -> str | None:
    """ "possible" / "page" / "books" when code flags `line` as a possible repeat of the earlier `other` (`plan`); "join" for the
    same point word for word; None otherwise."""
    from .aim_review_one_finding import field_of

    got = same_issue(other, line)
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
    return kind


def pairs(lines: list[dict], groups: list[list[int]]) -> list[tuple[int, int, str]]:
    """EVERY pair (earlier line, later line, kind) of candidate lines code flags as a possible repeat ("possible", "page", "books";
    `flag_kind`), in line order, leaving out two lines already in one joined issue (`groups`). The pairs the AI step is asked about
    (`aim_review_same_issue`); a pair not listed here is never joined by it."""
    rows = sorted((d for d in lines if candidate(d)), key=lambda d: int(d["line_no"]))
    group_of = {n: i for i, g in enumerate(groups) for n in g}
    out = []
    for i, a in enumerate(rows):
        na = int(a["line_no"])
        for b in rows[i + 1 :]:
            nb = int(b["line_no"])
            if na in group_of and group_of.get(nb) == group_of[na]:
                continue
            kind = flag_kind(a, b)
            if kind in APART:
                out.append((na, nb, kind))
    return out


# ------------------------------------------------------------------ read side


def _lead(members: list[dict]) -> list[dict]:
    """The members, the line of the strongest class first (then by line number), never the first by position alone."""
    return sorted(
        members, key=lambda m: (_STRENGTH.get(str(m.get("label") or ""), 3), m["n"])
    )


def apply(rows: list[dict], points: list[dict], joins: dict) -> list[dict]:
    """The rows of ONE part (comments, or confirmations) with the rows holding the lines of one joined issue made one row (module
    docstring); a row whose line is kept apart from an earlier row carries `POSSIBLE` or `TWO_BOOKS`. `joins` =
    `aim_review_issues.joins`. Every line stays in exactly one row (a union); a joined issue only part of whose lines are in this
    part joins those that are."""
    from .aim_review_view import _same_point

    groups = joins.get("groups") or []
    by_ai = set(
        joins.get("by_ai") or ()
    )  # the joined issues the AI judged one point (step 4): their own team flag
    flagged = {
        n: (other, TWO_BOOKS if kind == "books" else POSSIBLE)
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
            how = AI_JOINED if groups[key[1]][0] in by_ai else JOINED
            row[ISSUE_FLAGS] = list(
                dict.fromkeys(
                    [*(f for r in group for f in r.get(ISSUE_FLAGS) or []), how]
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
    """{"lines", "issues", "words"} of the rows shown joined by the issue record: "N lines joined into M issues", for the page and
    the files' first sheets; when the AI judged some of them one point (`AI_JOINED`, step 4) also "ai_lines" / "ai_issues", and the
    words count code's joins and the AI's apart. None when no row is (a run made before the record, or nothing joined)."""

    def count(flag: str) -> tuple[int, int]:
        joined = [r for r in rows if flag in (r.get(ISSUE_FLAGS) or [])]
        return sum(len(r.get("lines") or [r["n"]]) for r in joined), len(joined)

    (code_lines, code_issues), (ai_lines, ai_issues) = count(JOINED), count(AI_JOINED)
    if not code_issues and not ai_issues:
        return None
    lines, issues = code_lines + ai_lines, code_issues + ai_issues
    tail = "each joined row lists every line, and every line stays on All points"
    if not ai_issues:
        words = (
            f"{lines} lines joined into {issues} issue{'' if issues == 1 else 's'} by code (the same point raised word for word more"
            f" than once); {tail}"
        )
        return {"lines": lines, "issues": issues, "words": words}
    said = [f"{code_lines} lines joined into {code_issues} issue{'' if code_issues == 1 else 's'} by code (the same point raised"
            " word for word more than once)"] if code_issues else []  # fmt: skip
    said.append(
        f"{ai_lines} lines joined into {ai_issues} issue{'' if ai_issues == 1 else 's'} where the AI judged them the same point"
        " (code checked the page or field, the numbers and units, and that every two lines were a pair it had flagged; to be"
        " checked)"
    )
    return {"lines": lines, "issues": issues, "ai_lines": ai_lines, "ai_issues": ai_issues,
            "words": "; ".join(said) + f"; {tail}"}  # fmt: skip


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
