"""Rows of a general review: why a listed paper's pages were chosen, partly-supporting quotes, the checker's no-defect points,
rows on the same clause, one kind label. Invented values only."""

import sqlite3

from app import aim_review_ai_first as AF
from app import aim_review_kind_label as KL
from app.aim_review import comment_bar as CB
from app.aim_review import listed_papers as LP
from app.aim_review import support as SUP


def _pages(n, size=500, named=()):
    return {
        i: ("tag ZQ-100 here " if i in named else "plain words ") * (size // 14)
        for i in range(1, n + 1)
    }


# ---------------------------------------------------------------- (f) listed papers' pages
def test_pick_says_why_named_pages():
    got, how = LP.pick_how(_pages(10, named={4}), ["ZQ-100"], set(), 2_000)
    assert how == LP.HOW_NAMED and 4 in got and 5 in got and len(got) < 10


def test_pick_says_every_page_and_order():
    pages = _pages(3)
    assert LP.pick_how(pages, [], set(), 100_000)[1] == LP.HOW_ALL
    assert LP.pick_how(_pages(10), ["NOPE-1"], set(), 2_000)[1] == LP.HOW_ORDER
    assert (
        LP.pick(_pages(10), ["NOPE-1"], set(), 2_000)
        == LP.pick_how(_pages(10), ["NOPE-1"], set(), 2_000)[0]
    )


def test_not_read_words():
    assert (
        LP.not_read_words("Paper A", 16, 419)
        == "The other 403 pages of Paper A were not read."
    )
    assert (
        LP.not_read_words("Paper A", 9, 10)
        == "The other 1 page of Paper A was not read."
    )
    assert LP.not_read_words("Paper A", 10, 10) == ""
    assert LP.not_read_words("Paper A", None, 10) == ""


def _db():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE documents (id TEXT, filename TEXT)")
    c.execute("INSERT INTO documents VALUES ('d1','a.pdf')")
    return c


class _Scope:
    def __init__(self, ok):
        self.ok = ok

    def may_read(self, _id):
        return self.ok


def test_view_names_or_hides_the_paper():
    row = {
        "id": "d1",
        "name": "Secret Name",
        "status": LP.USED,
        "reason": "",
        "pages_given": 16,
        "pages_held": 419,
        "pages_how": LP.HOW_NAMED,
    }
    run = {"listed_papers": [row]}
    seen = LP.view_of(_db(), run, _Scope(True))["papers"][0]
    assert (
        "Secret Name" in seen["not_read"]
        and "403" in seen["not_read"]
        and "tag or subject" in seen["pages_how"]
    )
    hid = LP.view_of(_db(), run, _Scope(False))["papers"][0]
    assert (
        "Secret Name" not in hid["not_read"]
        and LP.HIDDEN_PAPER_WORDS in hid["not_read"]
    )
    assert (
        LP.view_of(
            _db(), {"listed_papers": [{**row, "status": LP.NOT_USED}]}, _Scope(True)
        )["papers"][0]["not_read"]
        == ""
    )


# ---------------------------------------------------------------- (h) partly
def test_partly_note_becomes_a_flag_and_keeps_the_note():
    p = {"n": 1, "code_note": f"x; {SUP.PARTLY_NOTE}"}
    AF._partly_flag(p)
    assert p["flags"] == [SUP.PARTLY_FLAG] and SUP.PARTLY_NOTE in p["code_note"]
    q = {"n": 2, "code_note": f"{SUP.NOTE}: the quote does not show the claim"}
    AF._partly_flag(q)
    assert not q.get("flags")


# ---------------------------------------------------------------- (i) checker says no defect
def test_checker_no_defect_holds_as_observation_for_new_runs():
    line = {
        "bar": "needed question",
        "quote": "q",
        "code": f"{CB.CHECKER_NO_DEFECT} - reason",
    }
    note, why = CB.reason_of(line)
    assert note == "observation" and why == CB.CHECKER_NO_DEFECT_REASON
    # a code-proven failure is never held by an AI's opinion
    assert CB.reason_of({**line, "code_compare": {"result": "fail"}})[0] == ""
    # the other label does not hold
    assert CB.reason_of({**line, "code": f"{CB.CHECKER_MAY_BE_DEFECT} - r"})[0] == ""


def test_mark_keeps_it_off_issued_rows_but_counted(monkeypatch):
    from app import aim_review as A
    from app.config import settings

    monkeypatch.setattr(settings, "aim_comment_bar_enabled", True, raising=False)

    d = {
        "label": "Question",
        "bar": "needed question",
        "quote": "q",
        "page": 1,
        "comment": "c",
        "code": f"{CB.CHECKER_NO_DEFECT} - r",
    }
    assert CB.mark([d]) == 1
    assert CB.is_observation(d["code"])
    assert not A.sendable({"label": d["label"], "code_note": d["code"]})


# ---------------------------------------------------------------- (j) same clause
def test_same_clause_flags_each_row_with_the_others():
    def c(n, **kw):
        return {
            "n": n,
            "standard": "Std A",
            "clause": "4.2",
            "field": "Rated value",
            "page": 3,
            **kw,
        }

    rows = [
        c(1),
        c(2, field="rated  VALUE"),
        c(3, clause="5.1"),
        c(4, page=None),
        c(5, standard=""),
    ]
    AF._same_clause(rows)
    assert rows[0]["flags"] == ["same clause as row 2"] and rows[1]["flags"] == [
        "same clause as row 1"
    ]
    assert not any(r.get("flags") for r in rows[2:])


# ---------------------------------------------------------------- 6 kind label
def _kdb(role, cls, who=None):
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute(
        "CREATE TABLE document_classification (document_id TEXT, document_role TEXT, doc_class TEXT, confirmed_by TEXT)"
    )
    c.execute(
        "INSERT INTO document_classification VALUES ('p', ?, ?, ?)", (role, cls, who)
    )
    return c


def test_kind_label_status_and_note():
    got = KL.of(_kdb("contract document", "SPECIFICATION"), "p", {"kind": "datasheet"})
    assert got["kind_status"] == KL.DECIDED
    assert (
        got["library_labels_note"]
        == "library labels differ: role contract document, class SPECIFICATION (guessed)"
    )
    done = KL.of(_kdb("datasheet", None, "An Engineer"), "p", {"kind": "datasheet"})
    assert done == {
        "kind_status": "confirmed by An Engineer",
        "library_labels_note": None,
    }
    assert KL.of(_kdb("x", "y"), "p", {"kind": None}) == {
        "kind_status": None,
        "library_labels_note": None,
    }
    assert (
        KL.of(_kdb("x", "y"), "missing", {"kind": "datasheet"})["library_labels_note"]
        is None
    )
