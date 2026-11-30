"""Every count says what it counts (owner, 30 Nov 2026): the contractor file's not-issued points, each under its true reason.
Invented values only."""

from __future__ import annotations

from app import aim_review_contractor as C
from app import aim_review_decisions as D


def _view(points, comments, confirmations=(), rejected_before=()):
    return {"counts": {"points": len(points)}, "points": points, "comments": list(comments),
            "confirmations": list(confirmations), "rejected_before": list(rejected_before)}  # fmt: skip


def _p(n, label):
    return {"n": n, "label": label}


def _c(n, lines, state=D.ACCEPT):
    return {"n": n, "lines": lines, "decision": {"state": state}}


def test_each_not_issued_point_has_its_true_reason_and_the_parts_add_up():
    points = [_p(1, "Question"), _p(2, "Question"), _p(3, "Met"), _p(4, "Does not apply"), _p(5, "Does not apply"),
              _p(6, "Question"), _p(7, "Not met"), _p(8, "Question")]  # fmt: skip
    # points 1 and 2 are one comment, 7 is a comment the engineer rejected, 8 is a point to confirm; 6 is a question kept back
    view = _view(points, [_c(1, [1, 2]), _c(7, [7], D.REJECT)], [_c(8, [8])])
    got = C.counts_of(view)
    assert got["points"] == 8 and got["in_file"] == 3 and got["not_issued"] == 5
    assert got["reasons"] == {C.REASON_REJECTED: 1, C.REASON_MET: 1, C.REASON_NOT_APPLICABLE: 2, C.REASON_KEPT: 1}
    assert sum(got["reasons"].values()) == got["not_issued"]  # M + K = N, by reason
    words = C.statement(got)
    assert words.startswith("8 points reviewed, 3 in this file, 5 not issued: ")
    assert "1 points the paper meets" in words and "2 points that do not apply to this paper" in words
    assert C.REASON_NOT_COMMENT not in words  # the lump "met, not applicable, not judged" is no longer said for a question kept back


def test_points_that_cannot_be_told_apart_keep_the_one_older_sentence_and_still_add_up():
    view = _view([], [_c(1, [1])])
    view["counts"]["points"] = 4  # the page holds no point list (an older answer)
    got = C.counts_of(view)
    assert got["reasons"] == {C.REASON_NOT_COMMENT: 3} and got["in_file"] + got["not_issued"] == 4


def test_no_reason_carries_a_word_a_contractor_file_may_not_hold():
    import re

    for words in (C.REASON_MET, C.REASON_NOT_APPLICABLE, C.REASON_KEPT):
        assert not any(re.search(p, words) for p, _w in C.INTERNAL)
