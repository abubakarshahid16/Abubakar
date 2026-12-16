"""A SIGNED REVIEW KEEPS THE COMMENTS IT WAS SIGNED WITH (G7 audit, lead-4, 26 Nov 2026).

The engineer's decisions are named by the lines each comment covered (`aim_review_decisions.key_of`). A later update may group the
same lines differently; a signed review then showed its signed comments split into smaller ones with no decision, beside a
sign-off that still stands and a contractor copy (kept byte for byte) that has the signed groups. Here, for a review with a
sign-off, the comments whose lines ALL fall inside ONE group decided up to the sign-off are joined back into that group, by the
review's own lossless merge (`aim_review_view._same_point`: every line's own words, pages and quotes). Lines in no signed group,
keep today's grouping. A review not signed yet keeps every group an engineer has DECIDED the same way (F, 27 Nov 2026): a regrouping
never takes a recorded decision off its comment. Comments and confirmations are joined only within their own part.
Reads only; no model.
"""

from __future__ import annotations

import logging
import sqlite3

from . import aim_review_merge as M
from . import aim_review_one_finding as one_finding
from .aim_review_card import RULE_BLANK_CARD, RULE_ONE_FIELD_PER_ROW, RULE_ONE_FINDING
from .aim_review_decisions import SHOWN_MISSING, marked

log = logging.getLogger(__name__)


def _signed_groups(
    conn, run_id: str, shown: set | None = None
) -> dict[str, list[list[int]]]:
    """{part: [the lines of each group decided up to the latest sign-off]}; with no sign-off, every group an engineer has DECIDED
    (F, 27 Nov 2026: a regrouping, such as one comment per field for the always-on items, must never take a recorded decision off its
    comment on a review not signed yet). The latest decided group comes first, so where two decided groups overlap the newer wins.
    `shown`, when given, gets each decided comment group (frozenset of lines) whose latest decision was made on it shown as ONE missing
    value (`aim_review_decisions.SHOWN_MISSING`): it is rebuilt in that shape, and no other decided group is."""
    from . import aim_review_signoff
    from .aim_review_store import DECISIONS

    try:
        if not aim_review_signoff._has(conn):
            return {}
        signed = aim_review_signoff.latest(conn, run_id)
        until = signed["signed_at"] if signed is not None else None
        rows = conn.execute(
            f"SELECT part, comment_key, MAX(decided_at) AS at, original FROM {DECISIONS} WHERE run_id = ?"
            + (" AND decided_at <= ?" if until is not None else "")
            + " GROUP BY part, comment_key ORDER BY at DESC, comment_key",
            (run_id, until) if until is not None else (run_id,),
        ).fetchall()
    except (
        sqlite3.Error
    ) as exc:  # an unreadable sign-off: today's grouping stays, and the log says why
        log.warning("signed groups not read for %s (%s)", run_id, type(exc).__name__)
        return {}
    out: dict[str, list[list[int]]] = {}
    for r in rows:
        lines = sorted(
            int(n) for n in str(r["comment_key"]).split(",") if n.strip().isdigit()
        )
        if lines:
            out.setdefault(r["part"], []).append(lines)
            if (
                shown is not None
                and r["part"] == "comment"
                and marked(r["original"], SHOWN_MISSING)
            ):
                shown.add(frozenset(lines))
    return out


def _group(members: list[dict]) -> dict:
    """One comment of exactly these lines, by the same rules as `aim_review_view._item_comments`."""
    from . import aim_review_view as V

    members = sorted(members, key=lambda m: (m["page"] is None, m["page"] or 0, m["n"]))
    if len(members) == 1:
        m = members[0]
        return {
            **m,
            "lines": [m["n"]],
            "pages": [m["page"]] if m["page"] is not None else [],
        }
    one_field = len({V._field_key(m.get("field")) for m in members}) == 1
    same_words = len({m.get("comment") or "" for m in members}) == 1
    return V._places_of(members) if one_field and same_words else V._same_point(members)


def _rebuilt(members: list[dict], by_clause: bool) -> dict:
    """A signed group as it was signed. In a run with the same-issue marker, a group of more than one shown label can only be one issue
    raised as a Question and an AI opinion (every other pass joins one label only): it is rebuilt by `aim_review_merge.joined`, so it
    keeps its lead, its label and its words; any other group by `_group`, as before."""
    from .aim_review_merge import joined

    again = _marked_again(members) if by_clause and len(members) > 1 else None
    # a field card or a repeat card: rebuilt by the same passes, so it keeps its sub-points and every ask
    if again is not None:
        return again
    if by_clause and len({m.get("shown_label") for m in members}) > 1:
        return joined(members)
    return _group(members)


def _marked_again(members: list[dict]) -> dict | None:
    """The signed lines grouped again by the marked run's own passes; the one comment they make, or None when they make several."""
    from . import aim_review_merge as M
    from . import aim_review_view as V

    by_n = {m["n"]: m for m in members}
    out = M.after_finding(V._same_finding(V._item_comments(members), by_n), by_n, True)
    return out[0] if len(out) == 1 and sorted(out[0]["lines"]) == sorted(by_n) else None


def groups(
    conn, run: dict, points: list[dict], rules: tuple[str, ...] | None = None
) -> tuple[list[dict], list[dict]]:
    """The comments and confirmations of the page (`_groups`), with what each point and each group rests on (owner, 2 Dec 2026,
    corrective action 2: `evidence_authority.label_points` first, so a point resting only on the contractor's own words is never
    worded as a requirement in any group; then each group's class from its own lines). Under the card `rules` that apply (the
    review's own, `aim_review_signoff.card_rules`, when none is given), each point the AI alone read as not applying or as met is
    one more confirmation for the engineer (`aim_review_to_confirm.add`; a review signed before that rule: unchanged)."""
    from . import aim_review_ai_first, aim_review_to_confirm, evidence_authority, sealed_access
    from .aim_review import book_owner
    from .aim_review_view import Sealed

    if sealed_access.closed(conn, run["run_id"]):  # a sealed record's decisions are grouped only for a request granted in full
        raise Sealed(sealed_access.frame(conn, run["run_id"])["note"])
    if rules is None:
        from .aim_review_signoff import card_rules

        rules = card_rules(conn, run["run_id"])
    if aim_review_ai_first.on(rules):  # grouped only where the AI grouped
        return aim_review_ai_first.groups(conn, run, points, rules)
    evidence_authority.label_points(conn, points, run.get("paper_document_id"))
    book_owner.mark_points(conn, points, run.get("run_id"))  # a book that is another owner's company standard (the run's record)
    comments, confirmations = _groups(conn, run, points)
    confirmations = aim_review_to_confirm.add(points, confirmations, rules)
    if M.per_issue_for(run):
        # one accept/reject line per issue (a run that recorded the marker when it started): a comment bundling several asks is cut,
        # its parts kept side by side with their reading group; a group decided or signed as one ask is one part, unchanged
        from . import aim_review_view as V

        by_n = {p["n"]: p for p in points}
        comments = M.per_issue(
            comments,
            by_n,
            V.comments_and_confirmations(points, by_clause=True, by_editor=True)[0],
        )
    if RULE_ONE_FIELD_PER_ROW in rules:
        # one blank value, one row (A2): a list of blank values over several fields is one per field; others as they are
        signed, by_n = _signed_groups(conn, run["run_id"]), {p["n"]: p for p in points}
        comments = one_finding.per_field(comments, by_n, signed.get("comment", []))
        confirmations = one_finding.per_field(
            confirmations, by_n, signed.get("confirmation", [])
        )
    if set(rules) & {RULE_ONE_FINDING, RULE_BLANK_CARD}:
        # one comment per finding, one card for the blanks; a decided group keeps its lines and the words it was decided with
        shown: set = set()
        decided = _signed_groups(conn, run["run_id"], shown).get("comment", [])
        by_n = {p["n"]: p for p in points}
        comments = one_finding.apply(comments, by_n, rules, decided, shown)
    # the CRS editor pass's joins and splits, after every other grouping (card rule `RULE_EDITOR_PASS`; a signed review: as signed)
    from . import aim_review_editor_pass
    from .aim_review_merge import clause_merge_for

    comments, confirmations = aim_review_editor_pass.regroup(
        conn,
        run,
        rules,
        comments,
        confirmations,
        points,
        lambda ms: _rebuilt(ms, clause_merge_for(run)),
    )
    evidence_authority.label_groups(points, [*comments, *confirmations])
    return comments, confirmations


def _groups(conn, run: dict, points: list[dict]) -> tuple[list[dict], list[dict]]:
    """`aim_review_view.comments_and_confirmations`; for a SIGNED review, each group it was signed with is rebuilt from its own
    lines when every one of them is still sent and in no other signed group (else never guessed: those lines keep today's
    grouping), and the lines in no signed group are grouped as today."""
    from . import aim_review
    from . import aim_review_view as V
    from .aim_review_merge import clause_merge_for

    by_clause = clause_merge_for(
        run
    )  # only a run that recorded the marker when it started (every older run: grouped as before)
    by_editor = M.per_issue_for(
        run
    )  # the editor's groups honoured: a run that recorded the marker when it started
    signed = _signed_groups(conn, run["run_id"])
    if not signed:
        return V.comments_and_confirmations(
            points, by_clause=by_clause, by_editor=by_editor
        )
    by_n = {p["n"]: p for p in points}
    sendable = {p["n"] for p in points if aim_review.sendable(p)}
    used: set[int] = set()
    kept: dict[str, list[dict]] = {"comment": [], "confirmation": []}
    for part in ("comment", "confirmation"):
        for lines in signed.get(part, []):
            if all(n in sendable for n in lines) and not used & set(lines):
                kept[part].append(_rebuilt([by_n[n] for n in lines], by_clause))
                used |= set(lines)
    rest_c, rest_f = V.comments_and_confirmations(
        [p for p in points if p["n"] not in used],
        by_clause=by_clause,
        by_editor=by_editor,
    )
    return (
        sorted([*kept["comment"], *rest_c], key=lambda g: g["n"]),
        sorted([*kept["confirmation"], *rest_f], key=lambda g: g["n"]),
    )
