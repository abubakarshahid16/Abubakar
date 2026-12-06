"""The editor's own same-point groups honoured on the comment sheet (2 Dec 2026, measured on 18 stored runs: 69 groups the editor judged
ONE point were sent as two or more comments). Only a run that recorded the marker `aim_review_merge.PER_ISSUE` when it started gets
it; every other run, signed or not, is grouped exactly as before. Lossless: every line stays a point and keeps its own words, and
lines the editor kept apart stay apart. Invented lines; no model, no socket."""

from __future__ import annotations

import json

import pytest

from app import aim_review_merge as M
from app import aim_review_view as V
from app.config import settings


def _row(
    n, item, *, label="AI opinion", group=None, ask="concern", quote=None, comment=None
):
    note = (
        f"two readers agree; same point as line {group}"
        if group
        else "two readers agree"
    )
    return {"line_no": n, "item_id": item, "label": label, "shown_label": label, "field": f"invented field {n}", "page": 1 + n % 3,
            "quote": quote or f"invented clause words number {n} of the paper", "quote_unverified": "",
            "comment": comment or f"Invented concern number {n}. Please state it.", "standard": "", "book_document_id": "",
            "clause": "", "source": "not from a held standard", "topic": "invented topic", "code_note": note, "numbers_json": None,
            "code_compare_json": None, "named_books_json": json.dumps([]), "ask": ask, "deferred": 0}  # fmt: skip


#: Item C08 holds three lines in three different editor groups (1, 2, none); item C20's lines 4 and 5 make the same points as 1 and 2;
#: line 6 (item C30) is a different point; lines 7 and 8 only ask to confirm a stated value, and the editor grouped them as one.
ROWS = [
    _row(1, "C08", group=1),
    _row(2, "C08", group=2),
    _row(3, "C08"),
    _row(4, "C20", group=1),
    _row(5, "C20", group=2),
    _row(6, "C30"),
    _row(7, "C40", label="Question", group=7, ask="confirm"),
    _row(8, "C41", label="Question", group=7, ask="confirm"),
]


def _points(rows=ROWS):
    return [V.line_view(r, n) for n, r in enumerate(rows, 1)]


def _lines(groups):
    return sorted(sorted(g.get("lines") or [g["n"]]) for g in groups)


@pytest.fixture(autouse=True)
def _seven_b_off(monkeypatch):
    monkeypatch.setattr(settings, "aim_u7b_enabled", False)


def test_an_unmarked_run_is_grouped_exactly_as_before():
    comments, confirm = V.comments_and_confirmations(_points(), by_clause=True)
    assert _lines(comments) == [
        [1, 2, 3],
        [4, 5],
        [6],
    ]  # by item: the editor's groups 1 and 2 split across comments, as today
    assert _lines(confirm) == [[7], [8]]


def test_a_marked_run_joins_the_editors_groups_and_keeps_distinct_points_apart():
    comments, confirm = V.comments_and_confirmations(
        _points(), by_clause=True, by_editor=True
    )
    assert _lines(comments) == [[1, 4], [2, 5], [3], [6]]
    assert _lines(confirm) == [[7, 8]]


def test_every_sent_line_is_in_exactly_one_group_either_way():
    for by_editor in (False, True):
        comments, confirm = V.comments_and_confirmations(
            _points(), by_clause=True, by_editor=by_editor
        )
        every = [n for g in [*comments, *confirm] for n in g.get("lines") or [g["n"]]]
        assert sorted(every) == list(range(1, 9))


def test_a_joined_comment_keeps_every_lines_own_words():
    comments, _ = V.comments_and_confirmations(
        _points(), by_clause=True, by_editor=True
    )
    (joined,) = [c for c in comments if sorted(c["lines"]) == [1, 4]]
    assert (
        "Invented concern number 1." in joined["comment"]
        and "Invented concern number 4." in joined["comment"]
    )


def test_the_editor_never_joins_kinds_code_keeps_apart():
    rows = [
        _row(1, "C08", group=1),
        _row(2, "C20", group=1, label="Question"),
    ]  # a Question never joins an AI opinion
    comments, _ = V.comments_and_confirmations(
        _points(rows), by_clause=True, by_editor=True
    )
    assert _lines(comments) == [[1], [2]]
    rows = [
        _row(1, "C08", group=1, label="Not met"),
        _row(2, "C20", group=1, label="Not met"),
    ]  # a Not met never joins
    comments, _ = V.comments_and_confirmations(
        _points(rows), by_clause=True, by_editor=True
    )
    assert _lines(comments) == [[1], [2]]


def test_the_mark_is_only_honoured_inside_a_marked_grouping():
    p = _points()[0]
    assert V.editor_group(p) is None  # outside: update 7b's rule (off here)
    with M.by_editor(True):
        assert V.editor_group(p) == 1
    assert V.editor_group(p) is None
    with M.by_editor(True):
        assert (
            V.editor_group({"same_point_as": True}) is None
        )  # a bool is never a line number


def test_the_marker_decides_and_signed_groups_are_rebuilt_as_signed(monkeypatch):
    """`aim_review_signed_groups._groups`: only a run that recorded `PER_ISSUE` is grouped by the editor; a signed group is rebuilt
    from its own lines whatever the marker."""
    from app import aim_review_signed_groups as SG

    seen = []
    real = V.comments_and_confirmations

    def spy(points, *, by_clause=False, by_editor=False):
        seen.append(by_editor)
        return real(points, by_clause=by_clause, by_editor=by_editor)

    monkeypatch.setattr(V, "comments_and_confirmations", spy)
    monkeypatch.setattr(SG, "_signed_groups", lambda conn, run_id: {})
    for marker, want in ((M.SAME_ISSUE, False), ("", False), (M.PER_ISSUE, True)):
        seen.clear()
        SG._groups(None, {"run_id": "run_x", "grouping_version": marker}, _points())
        assert seen == [want], marker
    signed = {"comment": [[1, 2, 3]], "confirmation": []}
    monkeypatch.setattr(SG, "_signed_groups", lambda conn, run_id: signed)
    comments, _ = SG._groups(
        None, {"run_id": "run_x", "grouping_version": M.PER_ISSUE}, _points()
    )
    assert [1, 2, 3] in _lines(
        comments
    )  # the signed group stands; only the other lines are grouped by the editor
    assert [4] in _lines(comments) and [5] in _lines(comments)
