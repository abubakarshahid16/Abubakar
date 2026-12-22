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
def test_checker_no_defect_holds_as_observation_for_new_runs(monkeypatch):
    from app.config import settings

    line0 = {
        "bar": "needed question",
        "quote": "q",
        "code": f"{CB.CHECKER_NO_DEFECT} - reason",
    }
    # off by default (review of #2315): the route as before
    monkeypatch.setattr(settings, "aim_contract_drafting_enabled", False)
    assert CB.reason_of(line0)[1] != CB.CHECKER_NO_DEFECT_REASON
    monkeypatch.setattr(settings, "aim_contract_drafting_enabled", True)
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
    monkeypatch.setattr(settings, "aim_contract_drafting_enabled", True)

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
    assert (
        KL.of(_kdb("subcontract plan", None, "An Engineer"), "p", {"kind": "contract"})[
            "kind_status"
        ]
        == KL.DECIDED
    )
    # a person confirmed another type: the review's kind is still the AI's decision
    other = KL.of(_kdb("procedure", None, "An Engineer"), "p", {"kind": "datasheet"})
    assert other["kind_status"] == KL.DECIDED
    assert KL.of(_kdb("x", "y"), "p", {"kind": None}) == {
        "kind_status": None,
        "library_labels_note": None,
    }
    assert (
        KL.of(_kdb("x", "y"), "missing", {"kind": "datasheet"})["library_labels_note"]
        is None
    )


# ------------------------------------------------------------------ a point the checker removed waits; never issued by default


def _held_view(decision=None):
    from app import aim_review as A
    from app import aim_review_to_confirm as TC

    removed = {"n": 1, "page": 2, "label": "Question", "shown_label": "Question", "code_note": f"{A.CHECKER_REMOVED}: not a real problem",
               "comment": "Invented point.", "we_ask": "Please state the invented value."}  # fmt: skip
    plain = {"n": 2, "page": 3, "label": "Question", "shown_label": "Question", "code_note": "", "comment": "Another invented point."}  # fmt: skip
    confirmations = [{**removed, "lines": [1], "pages": [2]}]
    comments = [{**plain, "lines": [2], "pages": [3]}]
    confirmations = TC.add([removed, plain], confirmations, (TC.RULE,))
    if decision:
        confirmations[0]["decision"] = decision
    return {
        "counts": {"points": 2},
        "points": [removed, plain],
        "comments": comments,
        "confirmations": confirmations,
    }


def test_a_checker_removed_point_waits_and_is_counted_not_issued():
    from app import aim_review_contractor as C
    from app import aim_review_sheet as S
    from app import aim_review_to_confirm as TC

    view = _held_view()
    held = view["confirmations"][0]
    assert held["to_confirm"] == TC.CHECKER and held["removed"]
    mine, _rejected = C._issued(view)
    assert [c["n"] for _p, c in mine] == [
        2
    ]  # the removed point is in no file for the contractor
    got = C.counts_of(view)
    assert (
        got["points"] == 2 and got["in_file"] == 1 and got["not_issued"] == 1
    )  # N = M + K
    assert got["reasons"] == {TC.REASON_CHECKER: 1} and got["confirmations"] == 0
    assert f"1 not issued: 1 {TC.REASON_CHECKER}" in C.issued_statement(got)
    # the writer's own ask stays; the checker's reason is in the team note
    assert (
        TC.ask(TC.CHECKER, "Please state the invented value.")
        == "Please state the invented value."
    )
    assert "Removed by the checker: not a real problem." in (S.team_note(held) or "")
    # an engineer's accept issues it as written
    accepted = _held_view({"state": "accept"})
    assert C.counts_of(accepted)["in_file"] == 2


def test_an_app_run_says_usd_0_on_the_summary_whatever_was_stored():
    from app import aim_review_wording as W

    app = [
        {"step": "aim_write", "engine": W.APP_ENGINE, "model": W.APP_ENGINE},
        {"step": "x", "model": "code"},
    ]
    assert W.cost_cell(app, 0.51) == W.APP_COST
    assert (
        W.cost_cell([{"step": "aim_write", "model": "an-api-model"}, *app], 0.51)
        == 0.51
    )
    assert W.cost_cell([], None) is None
