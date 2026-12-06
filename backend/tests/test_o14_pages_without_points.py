"""A page READ but with no point of the review on it is said, never silent (builder's live walk of 6 Dec 2026: a datasheet's
welding page got 0 of 77 points while the sheet said only "Pages not read: none"). Invented values only."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from app import aim_review_pages_no_point as N


_WORD = (N.RULE, N.WORD_RULE)


def _conn(pages, pagination=None, filename="invented.pdf"):
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE documents (id TEXT, page_count INTEGER, pagination TEXT, filename TEXT)"
    )
    conn.execute(
        "INSERT INTO documents VALUES ('doc_invented', ?, ?, ?)",
        (pages, pagination, filename),
    )
    return conn


def _run(calls=None):
    return {"paper_document_id": "doc_invented", "calls_json": json.dumps(calls or [])}


def _points(*pages):
    return [{"page": p} for p in pages]


def test_a_read_page_with_no_point_is_named():
    got = N.pages(_conn(7), _run(), _points(1, 2, 2, 3, 4, 5, 7))
    assert got == {
        "pages": [6],
        "sentence": "Page 6 was read, but no point of this review is on it: nothing on it was "
        "checked against a rule or by the AI.",
    }


def test_several_pages_are_named_together():
    got = N.pages(_conn(5), _run(), _points(1, 3))
    assert got["pages"] == [2, 4, 5] and got["sentence"].startswith(
        "Pages 2, 4, 5 were read, but no point of this review is on them"
    )


def test_every_page_with_a_point_says_nothing():
    assert N.pages(_conn(3), _run(), _points(1, 2, 3)) is None


def test_an_unread_page_is_not_counted_twice(monkeypatch):
    monkeypatch.setattr(
        N.unread,
        "from_calls",
        lambda _calls: [{"where": "page 2", "why": "x", "sentence": "s"}],
    )
    assert (
        N.pages(_conn(3), _run(), _points(1, 3)) is None
    )  # page 2 is already said as not read


def test_nothing_is_guessed_without_a_page_count_or_point_pages():
    assert N.pages(_conn(None), _run(), _points(1)) is None
    assert N.pages(_conn(4), _run(), [{"page": None}]) is None


def test_a_review_signed_before_this_rule_keeps_its_file():
    from app import aim_review_card as K
    from app import aim_review_sheet as S

    assert (
        K.RULE_PAGES_WITHOUT_POINTS in K.CARD_RULES
    )  # recorded at sign-off, so a later sign-off takes it
    from app import aim_review_view as V

    assert [r[0] for r in S._page_rows({})] == [
        "Pages not read"
    ]  # no row at all when absent
    assert (
        N.pages(_conn(3), _run(), _points(1), rules=()) is None
    )  # a review signed before the rule: no line
    assert "no_point.pages(conn, run, points, rules)" in Path(V.__file__).read_text(
        encoding="utf-8"
    )


def test_a_word_file_is_judged_by_the_same_rule_and_says_its_pages_are_reading_units():
    for conn in (_conn(5, filename="invented.docx"), _conn(5, pagination="flow")):
        got = N.pages(conn, _run(), _points(1, 3, 4), _WORD)
        assert got["pages"] == [2, 5] and got["sentence"].endswith(N.WORD_NOTE)
        assert got["sentence"].startswith("Pages 2, 5 were read, but no point")
        assert N.pages(conn, _run(), _points(1, 2, 3, 4, 5), _WORD) is None
        # signed before the Word rule: its file stays as it was
        assert N.pages(conn, _run(), _points(1, 3, 4), (N.RULE,)) is None
    assert N.pages(_conn(5, pagination="fixed"), _run(), _points(1))["pages"] == [
        2,
        3,
        4,
        5,
    ]
