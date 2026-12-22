"""An earlier COMPANY reply to the SAME query number is never support for that query's reply (22 Dec 2026 walk: circular citing).
Invented numbers only."""

from __future__ import annotations

from app import db
from app import technical_query_rulings as R
from tests.test_tq_earlier_rulings import (
    PAGE,
    VIS,
    _library_reply,
    _query,
)
from tests.test_tq_g_feature_off import on, storage  # noqa: F401


def test_same_number_reply_is_not_a_source_but_is_said(monkeypatch):
    on(monkeypatch)
    item = _query("m-s1", "ZQP-INVCON-INVCO-TQ-00007 invented flange", "which invented flange rating applies?")
    assert item["ref_type"] == "TQ" and str(item["ref_number"]) == "7"
    _library_reply("d-same", "ZQP-INVCON-INVCO-TQ-00007", page=PAGE.replace("90007", "00007"))
    _library_reply("d-other", "ZQP-INVCON-INVCO-TQ-90008", page=PAGE.replace("90007", "90008"))
    with db.connect() as conn:
        assert R.same_query_reply_ids(conn, item) == frozenset({"d-same"})
        found = R.find(conn, item, frozenset({"d-same", "d-other"}), unrestricted=False, visible=VIS, search=False)
    assert all(p["document_id"] != "d-same" for p in found.passages)
    assert found.same_query == ["ZQP-INVCON-INVCO-TQ-00007"]
    lines = R.marks(found)
    assert any("same query" in line and "not used as support" in line for line in lines)
    assert not any("takes the same position" in line for line in lines)


def test_number_styles_are_one_number(monkeypatch):
    on(monkeypatch)
    item = _query("m-s2", "TQ-7 invented flange", "which invented flange rating applies?")
    for style, doc in (("TQ-00007", "d1"), ("TQ-7", "d2"), ("ZQP-INVCON-INVCO-TQ-00007", "d3")):
        _library_reply(doc, style)
    with db.connect() as conn:
        assert R.same_query_reply_ids(conn, item) == frozenset({"d1", "d2", "d3"})


def test_other_project_prefix_is_another_query(monkeypatch):
    on(monkeypatch)
    item = _query("m-s3", "ZQP-INVCON-INVCO-TQ-00007 invented flange", "which invented flange rating applies?")
    _library_reply("d-x", "ZZZ-OTHER-OTHER-TQ-00007")
    with db.connect() as conn:
        assert R.same_query_reply_ids(conn, item) == frozenset()


def test_new_patterns_stay_linear_on_layout_spaces():
    from app import technical_query_docx as D
    from app import technical_query_return as TR
    from tests.timing_guard import assert_linear

    def run(n):
        text = " " * n + "x"
        D.shown_place("page" + text)
        TR.reply_page("page" + text)

    assert_linear(run, 5000, 50000, "docx and return patterns")


def test_reply_page_is_read_from_the_placement_sentence():
    from app import technical_query_return as TR

    assert TR.reply_page("the form field 'Reply' on page 3 of the contractor's PDF") == 3
    assert TR.reply_page("a new last page (page 12) of the contractor's PDF") == 12
    assert TR.reply_page("the end of the contractor's Word form") is None
    assert TR.reply_page(None) is None


def test_files_show_no_doubled_page_word():
    from app import technical_query_docx as D

    assert D.shown_place("Invented plan, page page 29") == "Invented plan, page 29"
    assert D.shown_place("pages 4-5") == "pages 4-5"
