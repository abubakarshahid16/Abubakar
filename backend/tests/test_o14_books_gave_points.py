""" "N were used" also says how many of the used books gave at least one point (builder's live walk of 6 Dec 2026: the summary said
20 of 20 listed documents were used while only 4 of them were the book of any point). Invented values only."""

from __future__ import annotations

from app import aim_review_book_why as W
from app import aim_review_card as K
from app import aim_review_view as V


def _listed(monkeypatch, ids):
    from app import review_shown

    monkeypatch.setattr(review_shown, "shown_ids", lambda _conn, _run: ids)


RUN = {"run_id": "run_x", "paper_document_id": "doc_paper"}


def test_used_books_say_how_many_gave_a_point(monkeypatch):
    _listed(monkeypatch, ["doc_paper", "doc_a", "doc_b", "doc_c"])
    rows = [
        {"book_document_id": "doc_a"},
        {"book_document_id": "doc_a"},
        {"book_document_id": None},
    ]
    got = W.listed_and_used(None, RUN, ["doc_a", "doc_b", "doc_c"], rows)
    assert got["gave"] == 1
    assert got["sentence"] == (
        "Of the 3 other documents listed before the start, 3 were used; 1 of them gave at least one point of this review."
    )


def test_all_and_none_are_said_in_words(monkeypatch):
    _listed(monkeypatch, ["doc_a", "doc_b"])
    every = W.listed_and_used(
        None,
        RUN,
        ["doc_a", "doc_b"],
        [{"book_document_id": "doc_a"}, {"book_document_id": "doc_b"}],
    )
    assert every["sentence"].endswith(
        "2 were used; all of them gave at least one point of this review."
    )
    none = W.listed_and_used(
        None, RUN, ["doc_a", "doc_b"], [{"book_document_id": "doc_other"}]
    )
    assert none["gave"] == 0 and none["sentence"].endswith(
        "none of them gave at least one point of this review."
    )


def test_a_book_not_used_never_counts_as_giving(monkeypatch):
    _listed(monkeypatch, ["doc_a", "doc_b"])
    got = W.listed_and_used(None, RUN, ["doc_a"], [{"book_document_id": "doc_b"}])
    assert got["used"] == 1 and got["gave"] == 0


def test_a_review_signed_before_this_rule_keeps_its_sentence(monkeypatch):
    _listed(monkeypatch, ["doc_a"])
    assert K.RULE_BOOKS_GAVE_POINTS in K.CARD_RULES
    got = V.listed(None, RUN, ["doc_a"], [{"book_document_id": "doc_a"}], rules=())
    assert (
        "gave" not in got
        and got["sentence"]
        == "Of the 1 other document listed before the start, 1 was used."
    )
