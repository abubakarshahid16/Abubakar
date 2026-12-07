# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""THE CRS EDITOR PASS, the review rounds' findings of #2174 (reviewers A and A3) as cases code refuses or that cannot happen any more:
a rule book the starter may not open (M1), words the model writes (M2-M4: no word of the model reaches a row), different fields on one
page (M3), another paper named by a cross-document line (its id from the STORED line, decided by the send gate), the Stop and the
editor's own time limit, a copy's queue, and the duplicate kinds of a real review in invented form. A scripted fake model only;
invented papers, fields, numbers and words only."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from app import aim_review_card as K
from app import aim_review_editor_pass as EP
from app import aim_review_store, aim_review_view, db
from app.aim_review import crs_editor as E
from app.aim_review import host_model
from app.aim_review.fake import FakeModel
from app.config import settings
from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, _line, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_o14_crs_editor_pass import (  # noqa: F401 - fixtures
    BLANK,
    REFUSED,
    _client_rows,
    _decide,
    _file,
    _id,
    _pass,
    _rows,
    _shape,
    _view,
    app_lane,
)

OTHER = "doc-other-invented"
NOTHING = {"joins": [], "moves": []}


@pytest.fixture
def papers(temp_db, monkeypatch, app_lane):
    monkeypatch.setattr(settings, "claude_approved_list_enforced", False)
    monkeypatch.setattr(settings, "claude_spend_log", settings.data_dir / "spend.jsonl")
    for doc, name in (
        (PAPER, "invented-paper.pdf"),
        (BOOK, "invented-book.pdf"),
        (OTHER, "invented-other-sheet.pdf"),
    ):
        _doc(doc, name)


def _run_with(scope, *lines, answer=None, run_id=RUN):
    make_run(run_id, lines=list(lines))
    model = FakeModel(answers={E.STEP: answer or NOTHING})
    with db.connect() as conn:
        rec = EP.run_pass(conn, run_id, model, scope)
    return rec, [a for a in model.asked if a["step"] == E.STEP]


NOISE = _line(2, "Question", "Question", field="Invented noise", page=3, ask="concern", standard="", book_document_id="",
              clause="", source="not from a held standard", comment="Please state the invented noise level.")  # fmt: skip


# ------------------------------------------------------------------ M1: a rule book the starter may not open


def test_m1_a_row_resting_on_a_rule_book_the_starter_may_not_open_is_never_offered_and_is_counted(
    papers,
):
    hidden = _line(1, "Question", "Question", field="Invented rated power", page=3, ask="concern",
                   comment="Please confirm the invented rated power of 888 kW per STD-X clause 4.1.")  # fmt: skip
    rec, asked = _run_with(frozenset({PAPER}), hidden, NOISE)
    assert rec["refused"] == {EP.HIDDEN: 1}
    assert (
        "888" not in asked[0]["prompt"]
        and "invented noise" in asked[0]["prompt"]
        and asked[0]["carries"] == frozenset({PAPER})
    )


def test_m1_the_rule_book_of_a_line_is_declared_from_the_stored_line_even_when_the_page_does_not_carry_it(
    papers,
):
    line = _line(1, "Question", "Question", field="Invented rated power", page=3, ask="concern",
                 comment="Please confirm the invented rated power of 888 kW.")  # fmt: skip
    make_run(lines=[line, NOISE])
    with db.connect() as conn:
        named = EP._named(conn, RUN)
        view = aim_review_view.build(conn, aim_review_store.run(conn, RUN), None)
    assert named[1] == [BOOK] and named[2] == []
    for p in view["points"]:  # a page whose points do not carry the book's id
        p["book_document_id"] = None
    rows, hidden = EP.rows_for(view, {}, named)
    assert hidden == 0 and {tuple(r["key"]): r["docs"] for r in rows}[(1,)] == {BOOK}
    REFUSED.add(
        BOOK
    )  # ... so the send gate decides it: a book it refuses keeps the row back
    with db.connect() as conn:
        rec = EP.run_pass(conn, RUN, FakeModel(answers={E.STEP: NOTHING}), None)
    assert rec["refused"] == {EP.NOT_SENT: 1}


# ------------------------------------------------------------------ M2-M4: no word of the model reaches a row


REWORDS = [
    "Please state the invented alpha within 5 %.",  # a tolerance dropped (M4: +/-5 % -> 5 %)
    "Please state the invented alpha of at least 10 kW and at most 12 kW.",  # a bound added (M4)
    "Please state the invented alpha for every unit except the spare.",  # an exception added (M4)
    "Please state the invented alpha for the unit.",  # "only" dropped (M4)
    "Please state the invented alpha of 20 kW and the invented beta of 10 kW.",  # values swapped (M3)
    "The invented alpha is not required.",  # a negation moved (S3)
]


@pytest.mark.parametrize("words", REWORDS)
def test_m2_to_m4_words_the_model_writes_never_reach_a_row(papers, words):
    alpha = _line(1, "Question", "Question", field="Invented alpha", page=3, ask="concern",
                  comment="Please state the invented alpha of 10 kW within ±5 % for the only unit.")  # fmt: skip
    beta = _line(3, "Question", "Question", field="Invented alpha", page=3, ask="confirm", quote_unverified="", item_id="C07",
                 comment="Please state the invented alpha of 10 kW for the duty point.")  # fmt: skip

    def rewording(step, cached, prompt):
        ids = [
            *_id(prompt, "comment", "Invented alpha"),
            *_id(prompt, "confirmation", "Invented alpha"),
        ]
        return {"joins": [{"rows": ids, "request": words}], "rewrites": [{"row": ids[0], "request": words}],
                "splits": [{"row": ids[0], "parts": [{"lines": [1], "request": words}]}],
                "moves": [{"row": ids[0], "into": [{"row": ids[1], "lines": [1], "request": words}]}]}  # fmt: skip

    rec, _asked = _run_with(None, alpha, NOISE, beta, answer=rewording)
    assert [ch["kind"] for ch in rec["changes"]] == ["join"] and rec["refused"] == {
        E.TWICE: 1
    }
    joined = _rows(_view())[(1, 3)]["we_ask"]
    assert words not in json.dumps(_view()) and words not in json.dumps(rec)
    assert joined.endswith(f"Please state the invented alpha of 10 kW within ±5 % for the only unit.\n{K.ALSO_ASKED} "
                           "Please state the invented alpha of 10 kW for the duty point.")  # fmt: skip


def test_m3_rows_of_different_fields_on_one_page_are_never_one_row(papers):
    head = _line(
        1,
        "Question",
        "Question",
        field="Invented head",
        page=5,
        ask="concern",
        comment="Please state the invented head of 40 m.",
    )
    dp = _line(2, "Question", "Question", field="Invented differential pressure", page=5, ask="confirm", quote_unverified="",
               item_id="C08", comment="Please confirm the invented differential pressure of 4 bar.")  # fmt: skip

    def joining(step, cached, prompt):
        return {"joins": [{"rows": [r["id"] for r in json.loads("[" + ",".join(
            x for x in prompt.split("THE ROWS:\n", 1)[1].splitlines() if x.strip()) + "]")]}]}  # fmt: skip

    rec, _asked = _run_with(None, head, dp, answer=joining)
    assert rec["changes"] == [] and rec["refused"] == {
        E.NO_LINE: 1
    }  # two lines of the page
    assert _shape(_view()) == {"c": [(1,)], "f": [(2,)]}


# ------------------------------------------------------------------ another paper named by a cross-document line


def _cross_line(named=True):
    return _line(1, "Question", "Question", field="Invented rated power", page=3, ask="concern",
                 comment="This paper states invented rated power 250 kW, but invented-other-sheet.pdf states 777 kW; please confirm.",
                 standard="", book_document_id="", clause="", source="the held papers against each other (by tag)",
                 item_id="X1", code_note="cross_document: 99-X-1",
                 named_books_json=json.dumps([{"id": OTHER, "name": "invented-other-sheet.pdf"}]) if named else None)  # fmt: skip


def test_another_papers_words_go_only_with_that_paper_declared_to_the_send_gate(papers):
    _rec, asked = _run_with(frozenset({PAPER, BOOK, OTHER}), _cross_line(), NOISE)
    assert "777" in asked[0]["prompt"] and OTHER in asked[0]["carries"]


def test_a_row_naming_a_paper_the_gate_refuses_is_not_offered_and_is_counted(papers):
    REFUSED.add(OTHER)
    rec, asked = _run_with(frozenset({PAPER, BOOK, OTHER}), _cross_line(), NOISE)
    assert "777" not in asked[0]["prompt"] and OTHER not in asked[0]["carries"]
    assert "invented noise" in asked[0]["prompt"] and rec["refused"] == {EP.NOT_SENT: 1}


def test_a_row_naming_a_paper_the_starter_may_not_read_or_whose_id_is_not_stored_is_not_offered(
    papers,
):
    rec, asked = _run_with(
        frozenset({PAPER, BOOK}), _cross_line(), NOISE
    )  # the page hides it from the starter (rule 5)
    assert "777" not in asked[0]["prompt"] and rec["refused"] == {EP.HIDDEN: 1}
    rec, asked = _run_with(
        frozenset({PAPER, BOOK, OTHER}),
        _cross_line(named=False),
        NOISE,
        run_id="run-invented-2",
    )
    assert "777" not in asked[0]["prompt"] and rec["refused"] == {EP.NOT_SENT: 1}


def test_a_review_that_stopped_or_a_paper_the_company_issued_is_never_edited(
    papers, monkeypatch
):
    make_run(lines=[NOISE], status="stopped")
    rec, model = _pass()
    assert (
        rec["status"] == EP.SKIPPED
        and rec["why"] == EP.STOPPED_WORDS
        and model.asked == []
    )
    with db.connect() as conn:
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET status = 'done', editor_json = NULL WHERE run_id = ?",
            (RUN,),
        )
        conn.commit()
    build = aim_review_view.build
    monkeypatch.setattr(
        aim_review_view,
        "build",
        lambda *a, **k: {**build(*a, **k), "company_issued": True},
    )
    rec, model = _pass()
    assert (
        rec["status"] == EP.SKIPPED
        and rec["why"] == EP.COMPANY_WORDS
        and model.asked == []
    )
    with db.connect() as conn:
        assert aim_review_store.run(conn, RUN).get("editor") is None  # nothing written


# ------------------------------------------------------------------ the Stop, the editor's own time limit, a copy's queue


def test_the_editor_call_on_the_app_waits_at_most_its_own_limit_and_ends_on_stop(
    tmp_path: Path,
):
    stop = [False]
    run_model = host_model.HostModel(
        root=tmp_path, timeout=1200, run_id="r", lane="task"
    )
    model = EP._model(run_model, lambda: stop[0])
    assert (
        model.engine == "claude_mcp"
        and model.timeout == EP.EDITOR_SECONDS
        and model.lane == "task"
    )
    assert model.meter is run_model.meter and model.root == tmp_path
    stop[0] = True
    t0 = time.time()
    assert model._wait(tmp_path / "never.json", t0) is None and time.time() - t0 < 2


def test_a_copy_never_writes_into_the_live_queue(tmp_path: Path):
    import importlib.util

    path = Path(__file__).resolve().parents[2] / "scripts" / "run_crs_editor_pass.py"
    spec = importlib.util.spec_from_file_location("_run_crs_editor_pass", path)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)  # type: ignore[union-attr]
    copy = tmp_path / "copy" / "invented.sqlite"
    assert (
        script.queue_root(copy, live=False)
        == host_model.queue_dir(copy.parent)
        != host_model.queue_dir()
    )
    assert script.queue_root(copy, live=True) == host_model.queue_dir()


# ------------------------------------------------------------------ the duplicate kinds of a real review, invented


DUPLICATES = [
    # the same value asked by a comment and a please-confirm row (one decision)
    _line(1, "Question", "Question", item_id="C01", field="Invented head", page=3, ask="concern", comment="Please state the invented head of 40 m."),
    _line(2, "Question", "Question", item_id="C02", field="Invented head", page=3, ask="confirm", quote_unverified="",
          comment="Please confirm the invented head of 40 m."),
    # the same field asked under two checklist items on two pages: never one row (a join needs a shared page)
    _line(3, "Question", "Question", item_id="C05", field="Invented NPSH margin", page=4, ask="concern",
          comment="Please state the invented NPSH margin at 150 % flow."),
    _line(4, "Question", "Question", item_id="C06", field="Invented NPSH margin", page=7, ask="concern",
          comment="Please state the invented NPSH margin at 150 % flow."),
    # a blank value and the row already asking it
    _line(5, "Question", "Question", item_id="C09", field="Invented coupling type", page=5, comment="The invented coupling type is blank.", **BLANK),
    _line(6, "Question", "Question", item_id="C10", field="Invented coupling type", page=5, comment="The invented coupling type is still blank.", **BLANK),
    _line(7, "Question", "Question", item_id="C11", field="Invented coupling type", page=8, ask="concern",
          comment="Please state the invented coupling type and its spacer length."),
    # a near-duplicate of OTHER fields on one page: never one row (a missed join is WEAK, a false one WRONG)
    _line(8, "Question", "Question", item_id="C12", field="Invented differential pressure", page=3, ask="concern",
          comment="Please confirm the invented differential pressure of 4 bar."),
]  # fmt: skip


def _dedupe(step, cached, prompt):
    """The perfect grouping a good editor gives (and the false one it must not)."""
    head = [
        *_id(prompt, "comment", "Invented head"),
        *_id(prompt, "confirmation", "Invented head"),
    ]
    npsh = _id(prompt, "comment", "Invented NPSH margin")
    blanks, coupling = (
        _id(prompt, "comment", "Invented coupling type", True),
        _id(prompt, "comment", "Invented coupling type"),
    )
    return {"joins": [{"rows": head}, {"rows": npsh}, {"rows": [head[0], *_id(prompt, "comment", "Invented differential pressure")]}],
            "moves": [{"row": blanks[0], "into": [{"row": coupling[0], "lines": [5, 6]}]}]}  # fmt: skip


def test_the_duplicate_kinds_that_share_their_exact_fields_are_joined_with_every_count_kept(
    papers,
):
    from app import aim_review_client_crs as X
    from app import aim_review_contractor as C

    make_run(lines=DUPLICATES)
    before = _view()
    assert _shape(before) == {"c": [(1,), (3,), (4,), (5, 6), (7,), (8,)], "f": [(2,)]}
    _rows_before, head_before = _client_rows(_file("crs"))
    rec, _model = _pass(_dedupe)
    assert rec["status"] == EP.APPLIED and rec["refused"] == {
        E.TWICE: 1,
        E.NO_PAGE: 2,
    }, (
        rec
    )  # the NPSH rows on two pages, and the blank coupling (page 5) into the row on page 8
    after = _view()
    assert _shape(after) == {"c": [(1, 2), (3,), (4,), (5, 6), (7,), (8,)], "f": []}
    rows = _rows(after)
    assert (
        rows[(7,)]["we_ask"] == _rows(before)[(7,)]["we_ask"]
    )  # the move refused: as drafted
    assert (
        after["counts"]["points"] == before["counts"]["points"] == len(DUPLICATES)
        and after["completeness"]["ok"] is True
    )
    got, head = _client_rows(_file("crs"))
    said, was = C.parse_issued(head[X.POINTS]), C.parse_issued(head_before[X.POINTS])
    assert (said["points"], said["in_file"], said["not_issued"]) == (
        was["points"],
        was["in_file"],
        was["not_issued"],
    )
    assert said["rows"] == len(got) == rec["rows_after"] == rec["rows_before"] - 1


# ------------------------------------------------------------------ reviewer B of 998426f6: the sheet and the paper's own names


#: One quoted page line two invented rows rest on (route 2 joins only rows on one line).
SHARED = "Invented shared page line"


def _two_of(first: str, second: str):
    def joining(step, cached, prompt):
        return {
            "joins": [
                {
                    "rows": [
                        *_id(prompt, "comment", first),
                        *_id(prompt, "comment", second),
                    ]
                }
            ]
        }

    return joining


def test_an_anchor_a_decided_row_holds_never_joins_two_other_rows(papers):
    alpha = _line(
        1,
        "Question",
        "Question",
        field="Invented alpha",
        page=3,
        ask="concern",
        quote=SHARED,
        comment="The invented alpha is ZQ-41.",
    )
    beta = _line(
        3,
        "Question",
        "Question",
        field="Invented beta",
        page=3,
        ask="concern",
        item_id="C07",
        quote=SHARED,
        comment="The invented beta is ZQ-41.",
    )
    gamma = _line(4, "Question", "Question", field="Invented gamma", page=3, ask="concern", item_id="C08",
                  comment="The invented gamma is ZQ-41.")  # fmt: skip
    rec, _asked = _run_with(
        None,
        alpha,
        beta,
        answer=_two_of("Invented alpha", "Invented beta"),
        run_id="invented-run-two",
    )
    assert [ch["kind"] for ch in rec["changes"]] == [
        "join"
    ]  # ZQ-41 held by these two rows only
    make_run(lines=[alpha, beta, gamma])
    _decide(_rows(_view())[(3,)])  # gamma, the third point
    model = FakeModel(answers={E.STEP: _two_of("Invented alpha", "Invented beta")})
    with db.connect() as conn:
        rec = EP.run_pass(conn, RUN, model, None)
    assert rec["changes"] == [] and rec["refused"] == {
        E.NO_ANCHOR: 1
    }  # the decided row holds it too


def test_a_token_of_the_papers_own_names_never_joins(papers):
    alpha = _line(
        1,
        "Question",
        "Question",
        field="Invented alpha",
        page=3,
        ask="concern",
        quote=SHARED,
        comment="The invented alpha of PX-77Q.",
    )
    beta = _line(3, "Question", "Question", field="Invented beta", page=3, ask="concern", item_id="C07", quote=SHARED,
                 comment="The invented beta of PX-77Q.")  # fmt: skip
    make_run(lines=[alpha, beta])
    with db.connect() as conn:
        conn.execute(
            "UPDATE documents SET display_name = ? WHERE id = ?",
            ("Invented data sheet PX-77Q", PAPER),
        )
        conn.commit()
        assert "Invented data sheet PX-77Q" in EP.identity_of(conn, PAPER)
    model = FakeModel(answers={E.STEP: _two_of("Invented alpha", "Invented beta")})
    with db.connect() as conn:
        rec = EP.run_pass(conn, RUN, model, None)
    assert rec["changes"] == [] and rec["refused"] == {E.NO_ANCHOR: 1}


def test_rows_that_do_not_carry_the_page_row_fact_never_join_on_a_shared_value():
    rows = [
        {"id": f"R{i}", "part": "comment", "key": [i], "class": "Missing information", "compared": False, "fields": [f],
         "pages": [3], "request": f"The invented {f} of 20 barg.", "blank_list": False, "lines": [{"n": i, "field": f, "page": 3}]}
        for i, f in ((1, "alpha"), (2, "beta"))
    ]  # fmt: skip
    assert E.checked({"joins": [{"rows": ["R1", "R2"]}]}, rows) == (
        [],
        {E.TWO_VALUES: 1},
    )


def test_a_paper_the_company_issued_writes_nothing_even_when_its_review_stopped(
    papers, monkeypatch
):
    make_run(lines=[NOISE], status="stopped")
    build = aim_review_view.build
    monkeypatch.setattr(
        aim_review_view,
        "build",
        lambda *a, **k: {**build(*a, **k), "company_issued": True},
    )
    rec, model = _pass()
    assert (
        rec["status"] == EP.SKIPPED
        and rec["why"] == EP.COMPANY_WORDS
        and model.asked == []
    )
    with db.connect() as conn:
        assert aim_review_store.run(conn, RUN).get("editor") is None  # nothing written


def test_a_starter_who_may_not_read_the_paper_gets_the_papers_refusal(papers):
    rec, asked = _run_with(frozenset({BOOK}), NOISE)
    assert rec["status"] == EP.FAILED and rec["why"] == EP.PAPER_REFUSED and asked == []


def test_an_anchor_a_rejected_row_holds_never_joins_two_other_rows(papers):
    """The sheet the anchors are counted over holds rejected rows too (the safe side)."""
    from app import aim_review_decisions as D

    alpha = _line(
        1,
        "Question",
        "Question",
        field="Invented alpha",
        page=3,
        ask="concern",
        quote=SHARED,
        comment="The invented alpha is ZQ-41.",
    )
    beta = _line(
        3,
        "Question",
        "Question",
        field="Invented beta",
        page=3,
        ask="concern",
        item_id="C07",
        quote=SHARED,
        comment="The invented beta is ZQ-41.",
    )
    gamma = _line(4, "Question", "Question", field="Invented gamma", page=3, ask="concern", item_id="C08",
                  comment="The invented gamma is ZQ-41.")  # fmt: skip
    make_run(lines=[alpha, beta, gamma])
    with db.connect() as conn:
        D.record(
            conn,
            RUN,
            PAPER,
            _rows(_view())[(3,)],
            "comment",
            D.REJECT,
            actor="eng",
            text=None,
            reason="invented reason",
        )
        conn.commit()
    assert (_view()["comments"][-1].get("decision") or {}).get("state") == D.REJECT
    model = FakeModel(answers={E.STEP: _two_of("Invented alpha", "Invented beta")})
    with db.connect() as conn:
        rec = EP.run_pass(conn, RUN, model, None)
    assert rec["changes"] == [] and rec["refused"] == {E.NO_ANCHOR: 1}


def test_the_sheet_is_counted_over_rows_the_starter_may_not_open_too(papers):
    """A row hidden from the starter (another paper's value) still holds its marks: the sheet is read from the unmasked page, locally,
    never sent."""
    alpha = _line(3, "Question", "Question", field="Invented alpha", page=3, ask="concern", item_id="C07", quote=SHARED,
                  comment="The invented alpha is ZQ-41.")  # fmt: skip
    beta = _line(4, "Question", "Question", field="Invented beta", page=3, ask="concern", item_id="C08", quote=SHARED,
                 comment="The invented beta is ZQ-41.")  # fmt: skip
    cross = _line(1, "Question", "Question", field="Invented rated power", page=3, ask="concern",
                  comment="This paper states ZQ-41, but invented-other-sheet.pdf states ZQ-41 too; please confirm.",
                  standard="", book_document_id="", clause="", source="the held papers against each other (by tag)",
                  item_id="X1", code_note="cross_document: 99-X-1",
                  named_books_json=json.dumps([{"id": OTHER, "name": "invented-other-sheet.pdf"}]))  # fmt: skip
    rec, asked = _run_with(
        frozenset({PAPER, BOOK}),
        cross,
        alpha,
        beta,
        answer=_two_of("Invented alpha", "Invented beta"),
    )
    assert (
        "invented-other-sheet" not in asked[0]["prompt"]
    )  # the starter's page hides it: never offered
    assert rec["changes"] == [] and rec["refused"] == {EP.HIDDEN: 1, E.NO_ANCHOR: 1}


def test_a_line_a_third_row_also_rests_on_never_joins_two_rows(papers):
    """The sheet carries each row's quoted lines: a line a third row rests on too is no line of these two alone."""
    alpha = _line(1, "Question", "Question", field="Invented alpha", page=3, ask="concern", quote=SHARED,
                  comment="The invented alpha is ZQ-41.")  # fmt: skip
    beta = _line(3, "Question", "Question", field="Invented beta", page=3, ask="concern", item_id="C07", quote=SHARED,
                 comment="The invented beta is ZQ-41.")  # fmt: skip
    gamma = _line(4, "Question", "Question", field="Invented gamma", page=3, ask="concern", item_id="C08", quote=SHARED,
                  comment="The invented gamma is left blank.")  # fmt: skip
    rec, _asked = _run_with(
        None, alpha, beta, gamma, answer=_two_of("Invented alpha", "Invented beta")
    )
    assert rec["changes"] == [] and rec["refused"] == {E.NO_LINE: 1}
