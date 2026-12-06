# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""THE CRS EDITOR PASS, its first review's findings (#2174, reviewer A): a value's unit and sign as written, comparison and negation
words, a value kept with its own field, a bare publisher's name, another paper named by a cross-document line (its id from the
STORED line, decided by the send gate), a decision made on the editor's words, the Stop and the editor's own time limit, and the
planted faults the first tests let through. A scripted fake model only; invented papers, fields, numbers and words only."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from app import aim_review_decisions as D
from app import aim_review_editor_pass as EP
from app import aim_review_store, aim_review_view, claude_approved, db
from app.aim_review import crs_editor as E
from app.aim_review import host_model
from app.aim_review.fake import FakeModel
from app.config import settings
from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, _line, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_o14_crs_editor_pass import (  # noqa: F401 - fixture
    JOINED,
    SPEED,
    _pass,
    _sign,
    _view,
    world,
)

OTHER = "doc-other-invented"
NAMES = ("", "alpha", "beta", "gamma")


def _row(i, **over):
    field = f"Invented field {NAMES[i]}"
    base = {"id": f"R{i}", "part": "comment", "key": [i], "class": "Missing information", "compared": False, "contract": False,
            "fields": [field], "pages": [3], "cites": [], "basis": "",
            "request": f"Please state the {field.lower()} of 25 kW.", "lines": [{"n": i, "field": field, "page": 3, "ask": ""}]}  # fmt: skip
    return {**base, **over}


U = {
    "fields": {E.fold(f"Invented field {n}") for n in NAMES[1:]},
    "standards": {"std x", "std y"},
}


def _rewrite(request, new):
    return E.checked(
        {"rewrites": [{"row": "R1", "request": new}]}, [_row(1, request=request)], U
    )


A = "Please state the invented field alpha"


@pytest.mark.parametrize(
    "request_,new,why",
    [
        (f"{A} of 10 barg.", f"{A} of 10 bar.", E.UNIT),  # gauge is not a bare pressure
        (f"{A} of 10 barg.", f"{A} of 10 bara.", E.UNIT),
        (f"{A} of 10 barg.", f"{A} of 10 psig.", E.UNIT),  # never converted
        (f"{A} of 10 psig.", f"{A} of 10 kPa.", E.UNIT),
        (f"{A} of 1.6 mm.", f"{A} of 1.6 in.", E.UNIT),
        (f"{A} of 5 MW.", f"{A} of 5 mW.", E.UNIT),  # case kept
        (f"{A} of 10 barg.", f"{A} of 10.", E.UNIT),  # a unit dropped
        (f"{A} of 1.6 mm.", f"{A} of 16 mm.", E.NUMBER_LOST),
        (f"{A} of -20 C.", f"{A} of 20 C.", E.NUMBER_LOST),  # the sign as written
        (f"{A} per STD-X clause 4.1.", f"{A} per STD-X.", E.NUMBER_LOST),
        (f"{A} per STD-X clause 4.1.", f"{A} per STD-X clause 4.10.", E.NUMBER_LOST),
        (
            f"{A} of 25 kW.",
            "Please state the invented field beta of 25 kW.",
            E.FIELD_LOST,
        ),
        (f"{A} of 25 kW.", f"{A} of 25 kW per STD-Y.", E.STANDARD),
        (f"{A} of 25 kW.", "The invented field alpha should be 25 kW.", E.OBLIGATION),
        (f"{A} of 25 kW.", "The invented field alpha needs to be 25 kW.", E.OBLIGATION),
        (f"{A} of 25 kW.", "The invented field alpha shall be 25 kW.", E.OBLIGATION),
        (
            f"{A} of at least 10 barg.",
            f"{A} of at most 10 barg.",
            E.UNIT,
        ),  # the bound is part of the value read
        (
            f"{A} of at least 10 m.",
            f"{A} of at most 10 m.",
            E.MEANING,
        ),  # a bound on a value the unit reader does not read
        (f"{A} of at least 10 m.", f"{A} of 10 m.", E.MEANING),
        (
            "Please confirm the invented field alpha is 25 kW.",
            "Please confirm the invented field alpha is not 25 kW.",
            E.MEANING,
        ),
        (
            "Please confirm the invented field alpha is not 25 kW.",
            "Please confirm the invented field alpha is 25 kW.",
            E.MEANING,
        ),
        (
            f"{A} of 25 kW.",
            f"{A} of 25 kW per NORSOK.",
            E.NAME_ADDED,
        ),  # a publisher named bare
        (f"{A} of 25 kW.", f"{A} of 25 kW, see sheet 3.", E.NUMBER_ADDED),
        (f"{A} of 25 kW.", f"{A} of twenty-five kW.", E.NUMBER_LOST),
        (
            f"{A} of 25 kW.",
            f"{A} of 25 kW. The AI reviewer found this.",
            E.INTERNAL_WORDS,
        ),
        (f"{A} of 25 kW.", 7, E.EMPTY),
    ],
)
def test_a_rewrite_that_changes_what_a_value_says_is_refused(request_, new, why):
    changes, refused = _rewrite(request_, new)
    assert changes == [] and refused == {why: 1}


def test_a_rewrite_that_keeps_the_value_the_bound_and_the_negation_as_written_is_accepted():
    changes, refused = _rewrite(
        "The invented field alpha is not given; it is at least 10 barg per the COMPANY sheet. We could not read it.",
        "Please state the invented field alpha, which is at least 10 barg, as it is not given.",
    )
    assert refused == {} and len(changes) == 1
    # a comparison word that is part of a field's own name is no bound
    row = _row(
        1,
        fields=["Minimum invented field alpha"],
        request="Please state the minimum invented field alpha of 25 kW.",
    )
    changes, refused = E.checked({"rewrites": [{"row": "R1", "request": "Please give the minimum invented field alpha of 25 kW."}]},
                                 [row], {**U, "fields": U["fields"] | {"minimum invented field alpha"}})  # fmt: skip
    assert refused == {} and len(changes) == 1


def test_a_join_that_swaps_values_between_fields_is_refused_and_one_that_keeps_them_is_accepted():
    r1 = _row(1, request="Please state the invented field alpha of 250 kW.")
    r2 = _row(2, request="Please state the invented field beta of 300 kW.")
    swapped = "Please state the invented field alpha of 300 kW and the invented field beta of 250 kW."
    kept = "Please state the invented field alpha of 250 kW and the invented field beta of 300 kW."
    assert E.checked(
        {"joins": [{"rows": ["R1", "R2"], "request": swapped}]}, [r1, r2], U
    ) == ([], {E.MOVED: 1})
    changes, refused = E.checked(
        {"joins": [{"rows": ["R1", "R2"], "request": kept}]}, [r1, r2], U
    )
    assert refused == {} and changes[0]["lines"] == [1, 2]


def test_a_split_whose_parts_drop_a_point_or_a_value_is_refused():
    lines = [
        {"n": n, "field": f"Invented field {NAMES[n]}", "page": 3, "ask": ""}
        for n in (1, 2)
    ]
    row = _row(1, key=[1, 2], fields=["Invented field alpha", "Invented field beta"], lines=lines,
               request="Please state the invented field alpha of 25 kW and the invented field beta of 30 kW.")  # fmt: skip
    one, two = (
        "Please state the invented field alpha of 25 kW.",
        "Please state the invented field beta of 30 kW.",
    )
    other = {
        "row": "R1",
        "parts": [{"lines": [1], "request": one}, {"lines": [3], "request": two}],
    }  # point 2 lost, 3 not the row's
    assert E.checked({"splits": [other]}, [row], U) == ([], {E.LINES: 1})
    # each part valid alone, but together they drop the row's 30 kW (the whole is kept or nothing is)
    dropped = {
        "row": "R1",
        "parts": [
            {"lines": [1], "request": one},
            {"lines": [2], "request": "Please state the invented field beta."},
        ],
    }
    assert E.checked({"splits": [dropped]}, [row], U) == ([], {E.NUMBER_LOST: 1})
    good = {
        "row": "R1",
        "parts": [{"lines": [1], "request": one}, {"lines": [2], "request": two}],
    }
    assert len(E.checked({"splits": [good]}, [row], U)[0]) == 1


# ------------------------------------------------------------------ another paper named by a cross-document line


@pytest.fixture
def cross(temp_db, monkeypatch):
    monkeypatch.setattr(settings, "claude_approved_list_enforced", False)
    monkeypatch.setattr(settings, "claude_spend_log", settings.data_dir / "spend.jsonl")
    for doc, name in (
        (PAPER, "invented-paper.pdf"),
        (BOOK, "invented-book.pdf"),
        (OTHER, "invented-other-sheet.pdf"),
    ):
        _doc(doc, name)


def _cross_line(named=True):
    return _line(1, "Question", "Question", field="Invented rated power", page=3, ask="concern",
                 comment="This paper states invented rated power 250 kW, but invented-other-sheet.pdf states 777 kW; please confirm.",
                 standard="", book_document_id="", clause="", source="the held papers against each other (by tag)",
                 item_id="X1", code_note="cross_document: 99-X-1",
                 named_books_json=json.dumps([{"id": OTHER, "name": "invented-other-sheet.pdf"}]) if named else None)  # fmt: skip


SECOND = _line(2, "Question", "Question", field="Invented motor power", page=3, ask="concern",
               comment="Please confirm the invented motor power of 250 kW.")  # fmt: skip


def _run_with(scope, *lines):
    make_run(lines=list(lines))
    model = FakeModel(answers={E.STEP: {"joins": [], "splits": [], "rewrites": []}})
    with db.connect() as conn:
        rec = EP.run_pass(conn, RUN, model, scope)
    asked = [a for a in model.asked if a["step"] == E.STEP]
    return rec, asked


def test_another_papers_words_go_only_with_that_paper_declared_to_the_send_gate(cross):
    _rec, asked = _run_with(frozenset({PAPER, BOOK, OTHER}), _cross_line(), SECOND)
    assert (
        "777" in asked[0]["prompt"] and OTHER in asked[0]["carries"]
    )  # declared: the gate decided it


def test_a_row_naming_a_paper_the_gate_refuses_is_not_offered_and_is_counted(
    cross, monkeypatch
):
    real = claude_approved.refusal

    def refusing():
        if OTHER in (claude_approved.carried() or ()):
            return "not_approved", "invented refusal"
        return real()

    monkeypatch.setattr(claude_approved, "refusal", refusing)
    rec, asked = _run_with(frozenset({PAPER, BOOK, OTHER}), _cross_line(), SECOND)
    assert "777" not in asked[0]["prompt"] and OTHER not in asked[0]["carries"]
    assert "Invented motor power" in asked[0]["prompt"] and rec["refused"] == {
        EP.NOT_SENT: 1
    }


def test_a_row_naming_a_paper_the_starter_may_not_read_or_whose_id_is_not_stored_is_not_offered(
    cross,
):
    rec, asked = _run_with(frozenset({PAPER, BOOK}), _cross_line(), SECOND)
    assert "777" not in asked[0]["prompt"] and rec["refused"] == {EP.NOT_SENT: 1}
    with db.connect() as conn:
        conn.execute(f"DELETE FROM {aim_review_store.LINES} WHERE run_id = ?", (RUN,))
        conn.execute(f"DELETE FROM {aim_review_store.RUNS} WHERE run_id = ?", (RUN,))
        conn.execute("DELETE FROM review_runs WHERE id = ?", (RUN,))
        conn.commit()
    rec, asked = _run_with(
        frozenset({PAPER, BOOK, OTHER}), _cross_line(named=False), SECOND
    )
    assert "777" not in asked[0]["prompt"] and rec["refused"] == {EP.NOT_SENT: 1}


# ------------------------------------------------------------------ decisions, the switch, the sign-off and the stored record


def _age_record() -> None:
    """The engineer reads the edited rows in a later second than the record was stored in."""
    with db.connect() as conn:
        rec = {
            **aim_review_store.run(conn, RUN)["editor"],
            "at": "2000-01-01T00:00:00+00:00",
        }
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET editor_json = ? WHERE run_id = ?",
            (json.dumps(rec), RUN),
        )
        conn.commit()


def _decide(c: dict) -> None:
    with db.connect() as conn:
        D.record(
            conn,
            RUN,
            PAPER,
            c,
            "comment",
            D.ACCEPT,
            actor="eng",
            text=None,
            reason=None,
        )
        conn.commit()


def test_a_row_decided_on_the_editors_words_keeps_them_when_the_switch_is_turned_off(
    world, monkeypatch
):
    _pass()
    _age_record()
    joined = next(c for c in _view()["comments"] if c["lines"] == [1, 2])
    speed = next(c for c in _view()["comments"] if c["lines"] == [6])
    _decide(joined)
    assert (
        speed["we_ask"] == SPEED
    )  # undecided: the editor's words only while the switch is on
    monkeypatch.setattr(settings, "crs_editor_pass_enabled", False)
    now = {tuple(c["lines"]): c for c in _view()["comments"]}
    assert (
        now[(1, 2)]["we_ask"] == JOINED and now[(1, 2)]["decision"]["state"] == D.ACCEPT
    )
    assert now[(6,)]["we_ask"] != SPEED


def test_a_row_decided_on_the_drafted_words_while_the_switch_was_off_keeps_the_drafted_words(
    world, monkeypatch
):
    _pass()
    _age_record()
    monkeypatch.setattr(settings, "crs_editor_pass_enabled", False)
    speed = next(c for c in _view()["comments"] if c["lines"] == [6])
    _decide(speed)
    monkeypatch.setattr(settings, "crs_editor_pass_enabled", True)
    assert (
        next(c for c in _view()["comments"] if c["lines"] == [6])["we_ask"]
        == speed["we_ask"]
        != SPEED
    )


def test_a_record_stored_after_the_sign_off_is_never_applied_to_the_signed_review(
    world,
):
    _sign()
    with db.connect() as conn:
        run = aim_review_store.run(conn, RUN)
        later = {
            "version": 1,
            "at": "2999-01-01T00:00:00+00:00",
            "status": EP.APPLIED,
            "changes": [],
            "refused": {},
        }
        run = {**run, "editor": later}
        from app import aim_review_card as K

        assert EP.record_of(conn, run, K.CARD_RULES) is None
        assert (
            EP.record_of(
                conn,
                {**run, "editor": {**later, "at": "2000-01-01T00:00:00+00:00"}},
                K.CARD_RULES,
            )
            is not None
        )


def _store(changes: list[dict]) -> None:
    rec = {
        "version": 1,
        "at": "2000-01-01T00:00:00+00:00",
        "status": EP.APPLIED,
        "rows_before": 5,
        "changes": changes,
        "refused": {},
    }
    with db.connect() as conn:
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET editor_json = ? WHERE run_id = ?",
            (json.dumps(rec), RUN),
        )
        conn.commit()


@pytest.mark.parametrize(
    "words",
    [
        "Please state the invented speed; the library does not hold it.",  # the form of now (the library words)
        "The invented speed is required.",  # no contract basis for this row
    ],
)
def test_a_stored_request_is_checked_again_for_its_form_and_its_rows_contract_basis_when_shown(
    world, words
):
    drafted = next(c for c in _view()["comments"] if c["lines"] == [6])["we_ask"]
    _store([{"kind": "rewrite", "part": "comment", "lines": [6], "request": words}])
    shown = next(c for c in _view()["comments"] if c["lines"] == [6])
    assert shown["we_ask"] == drafted and shown["editor"]["kept"]


def test_a_review_that_stopped_or_a_paper_the_company_issued_is_never_edited(
    world, monkeypatch
):
    with db.connect() as conn:
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET status = 'stopped' WHERE run_id = ?",
            (RUN,),
        )
        conn.commit()
    rec, model = _pass()
    assert rec["status"] == EP.SKIPPED and model.asked == []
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


# ------------------------------------------------------------------ the Stop and the editor's own time limit


def test_the_editor_call_on_the_app_waits_at_most_its_own_limit_and_ends_on_stop(
    tmp_path: Path,
):
    stop = [False]
    run_model = host_model.HostModel(
        root=tmp_path, timeout=1200, run_id="r", lane="task"
    )
    model, name, host = EP._model(run_model, {}, lambda: stop[0])
    assert (
        host
        and name == "claude_mcp"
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


# ------------------------------------------------------------------ duplicates across checklist items: moves and please-confirm joins


def _point(n: int, field: str, ask: str = "") -> dict:
    return {"n": n, "field": field, "page": 4, "ask": ask}


def test_a_move_takes_points_into_the_rows_asking_the_same_thing_and_keeps_everything_said():
    many = _row(1, key=[1, 2, 3], fields=["Invented field alpha", "Invented field beta", "Invented field gamma"], pages=[4],
                lines=[_point(1, "Invented field alpha"), _point(2, "Invented field beta"), _point(3, "Invented field gamma")],
                request="Please complete the invented field alpha, the invented field beta of 12 kW and the invented field gamma.")  # fmt: skip
    target = _row(2, key=[4], fields=["Invented field beta"], pages=[4], lines=[_point(4, "Invented field beta")],
                  request="Please state the invented field beta of 12 kW.")  # fmt: skip
    rows = [many, target]
    move = {"row": "R1", "into": [{"row": "R2", "lines": [2], "request": "Please state the invented field beta of 12 kW."}],
            "rest": "Please complete the invented field alpha and the invented field gamma."}  # fmt: skip
    changes, refused = E.checked({"moves": [move]}, rows, U)
    assert refused == {} and changes[0]["kind"] == "move"
    assert [(p["part"], p["lines"]) for p in changes[0]["parts"]] == [
        ("comment", [2, 4]),
        ("comment", [1, 3]),
    ]
    assert EP.rows_after(2, changes) == 2
    # a rest that also drops a subject it keeps, a target request that drops the field it takes, a point not the row's,
    # a target not linked to the moved point: refused, the rows stay
    for bad, why in (
        ({**move, "rest": "Please complete the invented field alpha."}, E.FIELD_LOST),
        ({**move, "into": [{**move["into"][0], "lines": [9]}]}, E.LINES),
        (
            {
                **move,
                "into": [
                    {
                        "row": "R2",
                        "lines": [2],
                        "request": "Please state the value of 12 kW.",
                    }
                ],
            },
            E.FIELD_LOST,
        ),
    ):
        assert E.checked({"moves": [bad]}, rows, U) == ([], {why: 1})
    far = {
        **target,
        "pages": [9],
        "fields": ["Invented field gamma"],
        "request": "Please state the invented field gamma of 12 kW.",
    }
    assert E.checked({"moves": [move]}, [many, far], U)[1] == {E.UNLINKED: 1}
    # every point moved: the row goes (no rest)
    whole = {"row": "R1", "into": [{"row": "R2", "lines": [1, 2, 3], "request": "Please complete the invented field alpha, the "
             "invented field beta of 12 kW and the invented field gamma."}]}  # fmt: skip
    changes, refused = E.checked({"moves": [whole]}, rows, U)
    assert refused == {} and EP.rows_after(2, changes) == 1


DUPLICATES = [
    _line(1, "Question", "Question", item_id="C01", field="Invented head", page=3, ask="concern",
          comment="Please state the invented head of 40 m."),
    _line(2, "Question", "Question", item_id="C02", field="Invented differential pressure", page=3, ask="confirm",
          quote_unverified="", comment="Please confirm the invented differential pressure of 4 bar."),
    _line(3, "Question", "Question", item_id="C09", field="Invented alpha", page=4, ask="concern", comment="Please state the invented alpha."),
    _line(4, "Question", "Question", item_id="C09", field="Invented beta", page=4, ask="concern", comment="Please state the invented beta."),
    _line(5, "Question", "Question", item_id="C09", field="Invented gamma", page=4, ask="concern", comment="Please state the invented gamma."),
    _line(6, "Question", "Question", item_id="C10", field="Invented beta", page=4, ask="concern",
          comment="Please state the invented beta of 12 kW."),
]  # fmt: skip


def _ids(prompt: str) -> dict[tuple, str]:
    rows = [
        json.loads(x)
        for x in prompt.split("THE ROWS:\n", 1)[1].splitlines()
        if x.strip()
    ]
    return {(r["part"], tuple(r["fields"])): r["id"] for r in rows}


def _dedupe(step, cached, prompt):
    i = _ids(prompt)
    head = i[("comment", ("Invented head",))]
    confirm = i[("confirmation", ("Invented differential pressure",))]
    many = i[("comment", ("Invented alpha", "Invented beta", "Invented gamma"))]
    beta = i[("comment", ("Invented beta",))]
    return {
        "joins": [{"rows": [head, confirm], "request": "Please state the invented head of 40 m and confirm the invented differential pressure of 4 bar."}],
        "moves": [{"row": many, "into": [{"row": beta, "lines": [4], "request": "Please state the invented beta of 12 kW."}],
                   "rest": "Please state the invented alpha and the invented gamma."}],
    }  # fmt: skip


@pytest.fixture
def dupes(temp_db, monkeypatch):
    monkeypatch.setattr(settings, "claude_approved_list_enforced", False)
    monkeypatch.setattr(settings, "claude_spend_log", settings.data_dir / "spend.jsonl")
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(lines=DUPLICATES)


def test_a_please_confirm_row_joins_its_comment_and_a_moved_point_joins_its_row_with_every_count_kept(
    dupes,
):
    from app import aim_review_client_crs as X
    from app import aim_review_contractor as C
    from tests.test_o14_crs_editor_pass import _client_rows, _file

    before = _view()
    assert [tuple(c["lines"]) for c in before["confirmations"]] == [(2,)]
    _rows_before, head_before = _client_rows(_file("crs"))
    rec, _model = _pass(_dedupe)
    assert rec["status"] == EP.APPLIED and rec["refused"] == {}, rec
    after = _view()
    shapes = {tuple(c["lines"]): c for c in after["comments"]}
    assert (
        (1, 2) in shapes
        and (4, 6) in shapes
        and (3, 5) in shapes
        and after["confirmations"] == []
    )
    assert shapes[(4, 6)]["we_ask"] == "Please state the invented beta of 12 kW."
    assert after["counts"]["points"] == before["counts"]["points"] == len(DUPLICATES)
    assert after["completeness"]["ok"] is True
    rows, head = _client_rows(_file("crs"))
    said, was = C.parse_issued(head[X.POINTS]), C.parse_issued(head_before[X.POINTS])
    assert (said["points"], said["in_file"], said["not_issued"]) == (
        was["points"],
        was["in_file"],
        was["not_issued"],
    )
    assert said["rows"] == len(rows) == rec["rows_after"] == rec["rows_before"] - 1
