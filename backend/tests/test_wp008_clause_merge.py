"""Milestone 2, duplicate comments (measured on the stored scored sheets, 2 Dec 2026: the largest duplicate kind is a Question and an AI
opinion raised about the same clause and quoted place, kept apart because every merge key holds the shown label). A newer review merges
them into one lossless comment; a compared Fail never joins; two different values or quotes never join; older reviews keep their
grouping. Invented values only."""

from __future__ import annotations

from app import aim_review_merge as M
from app import aim_review_view as V
from tests.test_g_asks import point

QUOTE = "Invented design pressure : 19 bar per the invented table"


def _lines(comments):
    return sorted(c["lines"] for c in comments)


def _pair(**kw):
    return [
        point(1, field="Design pressure", label="AI opinion", standard="ZQ-STD-1", clause="4.2", quote=QUOTE, **kw),
        point(2, field="Pressure note", label="Question", standard="ZQ-STD-1", clause="4.2", quote=QUOTE),
    ]  # fmt: skip


def test_a_question_and_an_ai_opinion_on_one_clause_and_quote_become_one_comment_keeping_both():
    comments, _ = V.comments_and_confirmations(_pair(), by_clause=True)
    assert _lines(comments) == [[1, 2]]
    merged = comments[0]
    assert merged["shown_label"] == "AI opinion"  # the finding leads
    assert (
        "Please confirm Pressure note" in merged["comment"]
    )  # the Question's own words are kept


def test_without_the_clause_merge_an_older_review_keeps_its_grouping():
    comments, _ = V.comments_and_confirmations(_pair())
    assert _lines(comments) == [[1], [2]]
    assert not M.clause_merge_for({"created_at": "2026-11-30T10:00:00Z"})
    assert M.clause_merge_for({"created_at": "2026-12-02T08:00:00Z"})


def test_a_compared_fail_or_a_different_quote_or_value_never_joins():
    fail = [point(1, label="Not met", standard="ZQ-STD-1", clause="4.2", quote=QUOTE, field="Design pressure"),
            point(2, label="Question", standard="ZQ-STD-1", clause="4.2", quote=QUOTE, field="Pressure note")]  # fmt: skip
    assert _lines(V.comments_and_confirmations(fail, by_clause=True)[0]) == [[1], [2]]
    other_quote = _pair()
    other_quote[1]["quote"] = "Invented design pressure : 21 bar per the invented table"
    assert _lines(V.comments_and_confirmations(other_quote, by_clause=True)[0]) == [
        [1],
        [2],
    ]
    values = _pair(
        numbers={
            "paper_value": "19",
            "paper_unit": "bar",
            "rule_value": "20",
            "rule_unit": "bar",
        }
    )
    values[1]["numbers"] = {
        "paper_value": "19",
        "paper_unit": "bar",
        "rule_value": "25",
        "rule_unit": "bar",
    }
    assert _lines(V.comments_and_confirmations(values, by_clause=True)[0]) == [[1], [2]]


def test_another_page_or_another_clause_never_joins():
    pts = _pair()
    pts[1]["page"] = 9
    assert _lines(V.comments_and_confirmations(pts, by_clause=True)[0]) == [[1], [2]]
    pts = _pair()
    pts[1]["clause"] = "4.3"
    assert _lines(V.comments_and_confirmations(pts, by_clause=True)[0]) == [[1], [2]]
