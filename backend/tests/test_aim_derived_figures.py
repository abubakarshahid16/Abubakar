# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""The figures a paper derives, recomputed by code (`aim_review.derived`, `derived_calc`). AI pairs, code calculates; agreement is
server metadata, a disagreement waits on the engineer's Please confirm list, a figure code cannot check says why; never Pass or
Fail. Invented papers only: an XW pump calculation sheet ZQ-CALC-7 and a schedule TQ-90012 (no client text, name or number)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from openpyxl import load_workbook

from app import aim_review, aim_review_store, aim_review_view, db
from app import aim_review_completeness as AC
from app import aim_review_contractor as CO
from app import aim_review_to_confirm as TC
from app.aim_review import derived as D
from app.aim_review import derived_calc as C
from app.aim_review import engine as E
from app.config import settings
from tests import test_aim_method_helpers as H
from tests.test_aim_sheet_rule import BOOK, LINES, PAPER, RUN, _doc, _line, make_run
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_g_signoff import client

CALC = (
    "ZQ-CALC-7 XW PUMP CALCULATION SHEET, REVISION B\n"
    "Flow of suction line A: 120.5 m3/h\n"
    "Flow of suction line B: 80.0 m3/h\n"
    "Flow of suction line C: 49.5 m3/h\n"
    "Total flow to the common header: 250.0 m3/h\n"
    "Total flow to the spare header: 260.0 m3/h\n"
    "Total flow to the flare header: 250.1 m3/h\n"
    "Rated discharge pressure 16 bar (232 psi)\n"
    "Test discharge pressure 16 bar (250 psi)\n"
    "Spare capacity 30.0 m3/h, which is 12.0 % of the total flow 250.0 m3/h\n"
    "Minimum flow 30.0 m3/h, which is 15.0 % of the total flow 250.0 m3/h\n"
    "Pipe inside diameter 0.150 m, velocity 2.0 m/s, flow 127.2 m3/h\n"
    "Casing pressure 10 barg, margin 2 bar, design 12 bar\n"
    "Spool weight 1.500 t\n"
    "Outlet head 85.0 m, inlet head 12.5 m, differential head 72.5 m, net head 70.5 m\n"
)
SCHEDULE = (
    "TQ-90012 INVENTED INSTALLATION SCHEDULE\n"
    "Start date: 01-Mar-2026\n"
    "End date: 15-Apr-2026\n"
    "Planned duration: 45 days\n"
    "Revised duration: 52 days\n"
    "Site duration: 33 working days\n"
)
PAGES = {1: CALC, 2: SCHEDULE}


def _in(ident, quote, value, unit, page=1):
    return {"id": ident, "page": page, "quote": quote, "value": value, "unit": unit}


def _res(quote, value, unit, page=1):
    return {"page": page, "quote": quote, "value": value, "unit": unit}


A = _in("a", "Flow of suction line A: 120.5 m3/h", "120.5", "m3/h")
B = _in("b", "Flow of suction line B: 80.0 m3/h", "80.0", "m3/h")
Cc = _in("c", "Flow of suction line C: 49.5 m3/h", "49.5", "m3/h")
START = _in("s", "Start date: 01-Mar-2026", "01-Mar-2026", "date", 2)
END = _in("e", "End date: 15-Apr-2026", "15-Apr-2026", "date", 2)

SUM_OK = {"what": "total flow to the common header", "inputs": [A, B, Cc], "expression": "a + b + c",
          "result": _res("Total flow to the common header: 250.0 m3/h", "250.0", "m3/h")}  # fmt: skip
SUM_WRONG = {**SUM_OK, "what": "total flow to the spare header",
             "result": _res("Total flow to the spare header: 260.0 m3/h", "260.0", "m3/h")}  # fmt: skip
CONV_OK = {"what": "rated discharge pressure in psi", "inputs": [_in("p", "Rated discharge pressure 16 bar (232 psi)", "16", "bar")],
           "expression": "p", "result": _res("Rated discharge pressure 16 bar (232 psi)", "232", "psi")}  # fmt: skip
CONV_WRONG = {"what": "test discharge pressure in psi", "inputs": [_in("p", "Test discharge pressure 16 bar (250 psi)", "16", "bar")],
              "expression": "p", "result": _res("Test discharge pressure 16 bar (250 psi)", "250", "psi")}  # fmt: skip
PCT_OK = {"what": "spare capacity share", "expression": "s / t",
          "inputs": [_in("s", "Spare capacity 30.0 m3/h, which is", "30.0", "m3/h"), _in("t", "12.0 % of the total flow 250.0 m3/h", "250.0", "m3/h")],
          "result": _res("which is 12.0 % of the total flow", "12.0", "%")}  # fmt: skip
PCT_WRONG = {"what": "minimum flow share", "expression": "s / t",
             "inputs": [_in("s", "Minimum flow 30.0 m3/h, which is", "30.0", "m3/h"), _in("t", "15.0 % of the total flow 250.0 m3/h", "250.0", "m3/h")],
             "result": _res("which is 15.0 % of the total flow", "15.0", "%")}  # fmt: skip
FLOW_OK = {"what": "flow from diameter and velocity", "expression": "pi * d^2 / 4 * v",
           "inputs": [_in("d", "Pipe inside diameter 0.150 m", "0.150", "m"), _in("v", "velocity 2.0 m/s, flow", "2.0", "m/s")],
           "result": _res("velocity 2.0 m/s, flow 127.2 m3/h", "127.2", "m3/h")}  # fmt: skip
DAYS_OK = {"what": "planned duration", "inputs": [START, END], "expression": "days(e, s)",
           "result": _res("Planned duration: 45 days", "45", "days", 2)}  # fmt: skip
DAYS_WRONG = {
    **DAYS_OK,
    "what": "revised duration",
    "result": _res("Revised duration: 52 days", "52", "days", 2),
}
MISQUOTED = {
    **SUM_WRONG,
    "inputs": [_in("a", "Flow of suction line A: 125.5 m3/h", "125.5", "m3/h"), B, Cc],
}


def _one(fig) -> dict:
    recs, _lines = D.check_all([fig], PAGES)
    return recs[0]


# ------------------------------------------------------------------------------------------------ code's calculation


@pytest.mark.parametrize(
    "fig",
    [SUM_OK, CONV_OK, PCT_OK, FLOW_OK, DAYS_OK],
    ids=["sum", "conversion", "percent", "flow", "days"],
)
def test_a_figure_that_adds_up_is_checked_by_code_and_makes_no_line(fig):
    recs, lines = D.check_all([fig], PAGES)
    assert recs[0]["status"] == D.CHECKED, recs[0]
    assert lines == []


@pytest.mark.parametrize(
    ("fig", "computed", "stated"),
    [
        (SUM_WRONG, "250 m3/h", "260.0 m3/h"),
        (CONV_WRONG, "232.06 psi", "250 psi"),
        (PCT_WRONG, "12 %", "15.0 %"),
        (DAYS_WRONG, "45 days", "52 days"),
    ],
    ids=["wrong sum", "unit conversion error", "percentage error", "duration error"],
)
def test_a_figure_that_does_not_add_up_is_one_question_with_both_figures(
    fig, computed, stated
):
    recs, lines = D.check_all([fig], PAGES)
    assert recs[0]["status"] == D.DISAGREES
    assert (recs[0]["computed"], recs[0]["stated"]) == (computed, stated)
    (line,) = lines
    assert line["label"] == "Question" and line["label"] not in ("Met", "Not met")
    assert computed in line["comment"] and stated in line["comment"]
    assert line["code"].startswith(aim_review.DERIVED_DISAGREES)
    assert (
        "code_compare" not in line and "numbers" not in line
    )  # never a comparison verdict
    stored = E.to_line(1, line)
    assert (
        aim_review_store.shown_label(
            stored["label"], stored["code_compare_json"], False, stored["code_note"]
        )
        == "Question"
    )
    assert not aim_review.sendable(stored)  # never sent by itself
    assert (
        TC.kind({**stored, "shown_label": "Question"}) == TC.DERIVED
    )  # it waits on Please confirm


def test_the_label_is_the_one_the_brief_names_and_carries_no_note_separator():
    assert (
        D.DERIVED_DISAGREES
        == "calculation by code disagrees with the stated figure, pairing by AI, to be checked"
    )
    assert ";" not in D.DERIVED_DISAGREES and ":" not in D.DERIVED_DISAGREES


def test_a_duration_counted_with_both_days_agrees_and_says_both_counts():
    fig = {**DAYS_OK, "result": _res("Planned duration: 45 days", "45", "days", 2)}
    rec = _one(fig)
    assert rec["computed"] == "45 days" and rec["counting_both_days"] == "46 days"
    _recs, (line,) = D.check_all([DAYS_WRONG], PAGES)
    assert "counting both the start and the end day it is 46 days" in line["comment"]


def test_a_percentage_written_times_a_hundred_is_read_as_the_percentage():
    rec = _one({**PCT_OK, "expression": "s / t * 100"})
    assert rec["status"] == D.CHECKED and rec["note"] == D.HUNDREDFOLD
    wrong = _one({**PCT_WRONG, "expression": "s / t * 100"})
    assert wrong["status"] == D.DISAGREES and wrong["computed"] == "12 %"


def test_a_gap_the_inputs_rounding_could_explain_is_not_checked_never_an_agreement_or_a_question():
    # the printed parts add to 250.0; 250.1 is reachable only through the parts' rounding (0.05 each): neither agrees nor disagrees
    off_by_a_tenth = {
        **SUM_OK,
        "result": _res("Total flow to the flare header: 250.1 m3/h", "250.1", "m3/h"),
    }
    recs, lines = D.check_all([off_by_a_tenth], PAGES)
    assert recs[0]["status"] == D.NOT_CHECKED and recs[0]["why"] == D.ROUNDING
    assert lines == []
    # the printed 0.150 m and 2.0 m/s give 127.23 m3/h, inside 127.2's own rounding: checked by code
    flow = _one(FLOW_OK)
    assert flow["status"] == D.CHECKED and flow["low"] != flow["high"]


# ------------------------------------------------------------------------------------------------ not checked, never a verdict


@pytest.mark.parametrize(
    ("fig", "why"),
    [
        (MISQUOTED, "a figure's quote is not found on its page"),
        (
            {
                **SUM_WRONG,
                "inputs": [
                    _in("a", "Flow of suction line A: 120.5 m3/h", "125.5", "m3/h"),
                    B,
                    Cc,
                ],
            },
            "a figure's value is not in its quote as printed",
        ),
        (
            {
                **SUM_WRONG,
                "inputs": [
                    _in("a", "Flow of suction line A: 120.5 m3/h", "120.5", "m3/s"),
                    B,
                    Cc,
                ],
            },
            "a figure's unit is not in its quote as printed",
        ),
        (
            {**SUM_WRONG, "inputs": [{**A, "page": 9}, B, Cc]},
            "a figure's page is not a page of the paper",
        ),
        (
            {
                **DAYS_OK,
                "result": _res("Site duration: 33 working days", "33", "days", 2),
            },
            "working days are not counted by code (the calendar is not known)",
        ),
        (
            {
                "what": "design",
                "expression": "p + m",
                "inputs": [
                    _in("p", "Casing pressure 10 barg, margin", "10", "barg"),
                    _in("m", "margin 2 bar, design 12 bar", "2", "bar"),
                ],
                "result": _res("margin 2 bar, design 12 bar", "12", "bar"),
            },
            "a gauge and an absolute (or unmarked) pressure are not combined by code",
        ),
        (
            {
                "what": "weight",
                "expression": "w",
                "inputs": [_in("w", "Spool weight 1.500 t", "1.500", "t")],
                "result": _res("Spool weight 1.500 t", "1.500", "t"),
            },
            "a figure may be a thousand or a decimal (one digit mark, three digits after it)",
        ),
        (
            {
                **SUM_OK,
                "result": _res("velocity 2.0 m/s, flow 127.2 m3/h", "2.0", "m/s"),
            },
            "the calculation gives another quantity than the stated figure's unit",
        ),
        ({**SUM_OK, "inputs": []}, "no inputs were given"),
    ],
    ids=[
        "misquoted input",
        "value not in quote",
        "unit not in quote",
        "no such page",
        "working days",
        "gauge and unmarked",
        "thousand or decimal",
        "other quantity",
        "no inputs",
    ],
)
def test_a_figure_code_cannot_check_says_why_and_is_never_a_verdict(fig, why):
    recs, lines = D.check_all([fig], PAGES)
    assert recs[0]["status"] == D.NOT_CHECKED
    assert recs[0]["why"] == why or recs[0]["why"].startswith(why)
    assert lines == []


MALICIOUS = [
    "__import__('os').system('ls')",
    "a.__class__",
    "open('x')",
    "a; b",
    "a ** b",
    "eval(a)",
    "lambda: a",
    "a if b else c",
    "[a for a in b]",
    "a ^ 9",
    "a ^ b",
    "(" * 20 + "a" + ")" * 20,
    "a + " * 60 + "a",
    "a @ b",
    "a\n+ __builtins__",
    "x + a",
    "sqrt(a, b)",
    "days(a)",
    "1e308 * a",
]


@pytest.mark.parametrize("expr", MALICIOUS)
def test_an_expression_outside_the_fixed_form_is_refused_and_never_run(
    expr, monkeypatch
):
    import builtins

    def boom(*_a, **_k):
        raise AssertionError("code ran a string")

    for name in ("eval", "exec"):
        monkeypatch.setattr(builtins, name, boom)
    with pytest.raises(C.Refused):
        C.parse(expr, ["a", "b", "c"])
    rec = _one({**SUM_WRONG, "expression": expr})
    assert rec["status"] == D.NOT_CHECKED


def test_the_calculator_has_no_string_runner():
    src = Path(C.__file__).read_text(encoding="utf-8") + Path(D.__file__).read_text(
        encoding="utf-8"
    )
    import re

    for word in (
        r"(?<![.\w])eval\(",
        r"(?<![.\w])exec\(",
        r"(?<![.\w])compile\(",
        "__import__",
        "importlib",
        "pickle",
    ):
        assert not re.search(word, src), word


def test_a_division_by_zero_and_a_negative_root_are_refused():
    zero = {
        "what": "z",
        "expression": "a / (b - b)",
        "inputs": [A, B],
        "result": SUM_OK["result"],
    }
    assert _one(zero)["why"].startswith("a division by a figure")
    with pytest.raises(C.Refused):
        C.evaluate(C.parse("sqrt(0 - a)", ["a"]), {"a": C.Q(1.0, 1.0, C.Unit((), 1.0))})


def test_units_are_the_app_tables_products_or_opaque():
    assert C.unit_of("m2").dims == (("L", 2),) and C.unit_of(
        "m2"
    ).factor == pytest.approx(1.0)
    assert C.unit_of("m3/h").dims == C.unit_of("L/s").dims
    usd = C.unit_of("USD")
    assert (
        usd.dims == (("u:USD", 1),) and C.unit_of("EUR").dims != usd.dims
    )  # never converted
    with pytest.raises(C.Refused):
        C.unit_of("date")


def test_at_most_forty_figures_are_checked_and_the_rest_counted():
    recs, _ = D.check_all([SUM_OK] * 45, PAGES)
    assert len(recs) == D.MAX_FIGURES
    words = D.words({"status": "done", "listed": 45, "beyond": 5, "figures": recs})
    assert "5 more listed were not checked (over 40)" in words and words.endswith(
        "None is a Pass or a Fail."
    )


# ------------------------------------------------------------------------------------------------ the review run


@pytest.fixture
def calc_db(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "PAPER_PAGES", {1: CALC, 2: SCHEDULE})
    yield from H.open_aim_db(tmp_path, monkeypatch)


ANSWER = {
    "derived": [
        SUM_OK,
        SUM_WRONG,
        CONV_WRONG,
        PCT_WRONG,
        DAYS_OK,
        MISQUOTED,
        {**SUM_OK, "expression": MALICIOUS[0]},
    ]
}


def _review(conn, model, run_id="run_derived"):
    return aim_review.run(conn, run_id=run_id, paper_id=H.PAPER, allowed_books=frozenset({H.BOOK_A, H.BOOK_B}),
                          store=H.MemoryStore(), max_usd=5.0, model=model)  # fmt: skip


def _model(**kw):
    return E.FakeModel(
        kind="datasheet", subject_key="test_item", answers={D.STEP: ANSWER}, **kw
    )


def _dump(r, model) -> bytes:
    asked = [
        {k: c.get(k) for k in ("step", "prompt", "cached_text", "carries")}
        for c in model.asked
    ]
    body = {
        "lines": r.lines,
        "asked": asked,
        "status": r.status,
        "steps": [c["step"] for c in r.calls],
    }
    return json.dumps(body, sort_keys=True, ensure_ascii=False, default=sorted).encode()


def test_on_one_call_carrying_the_paper_only_and_one_question_per_disagreement(
    calc_db, monkeypatch
):
    monkeypatch.setattr(settings, "aim_derived_figures_enabled", True)
    model = _model()
    r = _review(calc_db, model)
    asked = [c for c in model.asked if c["step"] == D.STEP]
    assert (
        len(asked) == 1
        and asked[0]["carries"] == frozenset({H.PAPER})
        and asked[0]["cached"]
    )
    assert r.status == "done"
    df = [ln for ln in r.lines if ln["item_id"].startswith("DF")]
    assert len(df) == 3 and all(
        ln["label"] == "Question" and ln["code_compare_json"] is None for ln in df
    )
    assert all(ln["code_note"].startswith(aim_review.DERIVED_DISAGREES) for ln in df)
    c = D.counts(r.derived)
    assert (c["listed"], c["checked"], c["disagrees"], c["not_checked"]) == (7, 2, 3, 2)
    assert not any(
        ln["label"] in ("Met", "Not met") and ln["item_id"].startswith("DF")
        for ln in r.lines
    )


def test_off_no_call_no_line_no_record_and_the_same_bytes_as_the_step_removed(
    calc_db, monkeypatch
):
    monkeypatch.setattr(settings, "aim_derived_figures_enabled", False)
    off_model = _model()
    off = _review(calc_db, off_model, "run_off")
    assert D.STEP not in [c["step"] for c in off_model.asked] and off.derived is None
    monkeypatch.setattr(
        D, "add_lines", lambda *a, **k: None
    )  # the step taken out of the code entirely
    gone_model = _model()
    gone = _review(calc_db, gone_model, "run_off")
    assert _dump(off, off_model) == _dump(gone, gone_model)


def test_a_failed_call_applies_nothing_and_the_run_says_so(calc_db, monkeypatch):
    monkeypatch.setattr(settings, "aim_derived_figures_enabled", True)
    r = _review(calc_db, _model(fail={D.STEP: "boom"}))
    assert not any(ln["item_id"].startswith("DF") for ln in r.lines)
    assert r.derived["status"] == D.NOT_RUN
    assert any(
        c["step"] == D.STEP and "not applied" in str(c.get("code")) for c in r.calls
    )
    assert D.words(r.derived).startswith("Not checked: the step did not run")


# ------------------------------------------------------------------------------------------------ the page, the files, completeness

BASE = f"/api/reviews/papers/{PAPER}/general"


def _derived_line(i: int) -> dict:
    _recs, (ln,) = D.check_all([SUM_WRONG], PAGES)
    row = E.to_line(i, ln)
    return _line(i, "Question", "Question", **{k: row[k] for k in ("item_id", "field", "page", "quote", "comment", "source",
                                                                   "topic", "code_note")}, book_document_id=None, standard="",
                 clause="")  # fmt: skip


@pytest.fixture(params=[True, False], ids=["ai-first output", "ai-first output off"])
def world(temp_db, request, monkeypatch):
    monkeypatch.setattr(settings, "crs_ai_first_enabled", request.param)
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(RUN, [*LINES, _derived_line(7)])
    recs, _ = D.check_all([SUM_OK, SUM_WRONG, MISQUOTED], PAGES)
    with db.connect() as conn:
        aim_review_store.ensure_schema()
        conn.execute(f"UPDATE {aim_review_store.RUNS} SET derived_json = ? WHERE run_id = ?",
                     (json.dumps({"status": "done", "listed": 3, "beyond": 0, "figures": recs}), RUN))  # fmt: skip
    return client(PAPER, BOOK)


def _view() -> dict:
    conn = db.connect()
    return aim_review_view.build(conn, aim_review_store.run(conn, RUN))


def test_the_page_lists_the_record_and_the_disagreement_waits_on_please_confirm(world):
    v = _view()
    assert (
        v["derived"]["counts"]["checked"] == 1
        and v["derived"]["counts"]["disagrees"] == 1
    )
    assert [f["status"] for f in v["derived"]["figures"]] == [
        D.CHECKED,
        D.DISAGREES,
        D.NOT_CHECKED,
    ]
    waiting = [c for c in v["confirmations"] if c.get("to_confirm") == TC.DERIVED]
    assert [c["n"] for c in waiting] == [7]
    assert not any(7 in c["lines"] for c in v["comments"])  # never sent by itself
    assert TC.counts(v)[TC.DERIVED] == 1
    assert TC.REASON_DERIVED in TC.reason_waiting(v)
    page = world.get(f"{BASE}?run_id={RUN}")
    assert page.status_code == 200, page.text
    assert page.json()["derived"]["counts"] == v["derived"]["counts"]


def test_completeness_still_agrees_and_the_team_first_sheet_says_what_code_found(world):
    r = world.get(f"{BASE}/sheet?run_id={RUN}")
    assert r.status_code == 200, r.text
    ws = load_workbook(io.BytesIO(r.content))["Summary"]
    cells = [
        str(x) for row in ws.iter_rows(values_only=True) for x in row if x is not None
    ]
    said = next(c for c in cells if "figures the paper derives were listed" in c)
    assert said.startswith(
        "3 figures the paper derives were listed by the AI (pairing by AI): 1 checked by code and agree, 1 disagree"
    )
    assert "1 not checked (1: a figure's quote is not found on its page)" in said
    rep = AC.report_for(db.connect(), aim_review_store.run(db.connect(), RUN), _view())
    assert rep["ok"], rep["sentence"]
    assert rep["page"] == rep["database"] == rep["file_rows"] == 7
    cnt = CO.counts_of(_view())
    assert cnt["in_file"] + cnt["not_issued"] == cnt["points"] == 7
    assert sum(cnt["reasons"].values()) == cnt["not_issued"]


def test_accepted_by_the_engineer_it_reaches_the_contractor_with_both_figures_and_no_ai_word(
    world,
):
    from tests.test_g_signoff import CODE

    r = world.post(f"{BASE}/accept-rest", json={"run_id": RUN})
    assert r.status_code == 200, r.text
    r = world.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
    assert r.status_code == 200, r.text
    copy = world.get(f"{BASE}/sheet?run_id={RUN}&copy=contractor")
    assert copy.status_code == 200, copy.text
    wb = load_workbook(io.BytesIO(copy.content))
    rows = [
        [str(x) for x in v if x is not None]
        for v in wb["Please confirm"].iter_rows(values_only=True)
    ]
    ask = next(c for v in rows for c in v if c.startswith(TC.ASKS[TC.DERIVED]))
    assert "250 m3/h" in ask and "260.0 m3/h" in ask
    assert " AI" not in ask and D.DERIVED_DISAGREES not in ask


@pytest.mark.parametrize(
    ("stated", "status"), [("72.5", D.CHECKED), ("70.5", D.DISAGREES)]
)
def test_a_difference_is_end_minus_start(stated, status):
    words = "differential head 72.5 m" if stated == "72.5" else "net head 70.5 m"
    fig = {"what": "head", "expression": "o - i", "inputs": [_in("o", "Outlet head 85.0 m, inlet", "85.0", "m"),
                                                            _in("i", "inlet head 12.5 m, differential", "12.5", "m")],
           "result": _res(words, stated, "m")}  # fmt: skip
    assert _one(fig)["status"] == status


# ------------------------------------------------------------------------------------------------ review round 1 (#2214, reviewer A)

SHEET3 = (
    "ZQ-CALC-7 SHEET 3, INVENTED FIGURES\n"
    "Base flow 200 m3/h, bypass flow 20 m3/h, bypass share 0.1 %\n"
    "Pump efficiency 80 %, motor efficiency 90 %, overall 0.72 %\n"
    "Bypass power 5 kW of input power 50 kW, ratio 1000 %\n"
    "Bypass power 5 kW of input power 50 kW, share 10 %\n"
    "4 motors of 25 kW each, connected load 110 kW\n"
    "4 motors of 25 kW each, running load 100 kW\n"
    "Pit 10 m x 5 m x 4 m, volume 230 m3\n"
    "Slab 2 m by 3 m, area 8 m2\n"
    "Fill rate 12 m3/h for 8 h, volume 100 m3\n"
    "Pump A 10 kW and pump B 15 kW, total 20 kW\n"
    "Pump C 10 kW and pump D 10 kW, total 20 kW\n"
    "3 equal parts of 33.3 % each, together 100.0 %\n"
    "Two bags of 1.4 kg and 1.4 kg, together 2.9 kg\n"
    "Clearance 1.2 m (4.00 ft)\n"
    "Gas 2 Nm3 per day, 2 m3 per day\n"
    "Ambient minimum -10 C, design minimum 10 C\n"
    "Area 4 m2, area again 4 m2\n"
)
P3 = {**PAGES, 3: SHEET3}


def _fig(expr, inputs, result):
    return {"what": "an invented figure", "expression": expr, "inputs": [_in(*i, page=3) for i in inputs],
            "result": _res(*result, page=3)}  # fmt: skip


def _on3(fig) -> dict:
    recs, _ = D.check_all([fig], P3)
    return recs[0]


@pytest.mark.parametrize(
    "fig",
    [
        _fig("b / f", [("f", "Base flow 200 m3/h,", "200", "m3/h"), ("b", "bypass flow 20 m3/h,", "20", "m3/h")],
             ("bypass share 0.1 %", "0.1", "%")),
        _fig("p * m", [("p", "Pump efficiency 80 %,", "80", "%"), ("m", "motor efficiency 90 %,", "90", "%")],
             ("overall 0.72 %", "0.72", "%")),
        _fig("b / i * 100", [("b", "Bypass power 5 kW of input power 50 kW, ratio", "5", "kW"),
                             ("i", "input power 50 kW, ratio 1000 %", "50", "kW")], ("ratio 1000 %", "1000", "%")),
        _fig("100 * b / i", [("b", "Bypass power 5 kW of input power 50 kW, ratio", "5", "kW"),
                             ("i", "input power 50 kW, ratio 1000 %", "50", "kW")], ("ratio 1000 %", "1000", "%")),
    ],
    ids=["share read as a fraction", "percent inputs", "times a hundred", "a hundred times"],
)
def test_must1_the_percentage_reading_comes_from_the_expression_never_from_which_reading_agrees(fig):
    rec = _on3(fig)
    assert rec["status"] == D.DISAGREES, rec


def test_must1_a_right_percentage_agrees_in_both_written_forms():
    inputs = [("b", "Bypass power 5 kW of input power 50 kW, share", "5", "kW"), ("i", "input power 50 kW, share 10 %", "50", "kW")]
    assert _on3(_fig("b / i", inputs, ("share 10 %", "10", "%")))["status"] == D.CHECKED
    hundred = _on3(_fig("b / i * 100", inputs, ("share 10 %", "10", "%")))
    assert hundred["status"] == D.CHECKED and hundred["note"] == D.HUNDREDFOLD
    assert C.hundredfold(C.parse("b / i * 100", ["b", "i"])) and not C.hundredfold(C.parse("b / (i * 100)", ["b", "i"]))


@pytest.mark.parametrize(
    ("fig", "status"),
    [
        (_fig("n * p", [("n", "4 motors of 25 kW each, connected", "4", ""), ("p", "4 motors of 25 kW each, connected", "25", "kW")],
              ("connected load 110 kW", "110", "kW")), D.DISAGREES),
        (_fig("n * p", [("n", "4 motors of 25 kW each, running", "4", ""), ("p", "4 motors of 25 kW each, running", "25", "kW")],
              ("running load 100 kW", "100", "kW")), D.CHECKED),
        (_fig("a * b * c", [("a", "Pit 10 m x 5 m x 4 m,", "10", "m"), ("b", "Pit 10 m x 5 m x 4 m,", "5", "m"),
                            ("c", "Pit 10 m x 5 m x 4 m,", "4", "m")], ("volume 230 m3", "230", "m3")), D.NOT_CHECKED),
        (_fig("a * b", [("a", "Slab 2 m by 3 m,", "2", "m"), ("b", "Slab 2 m by 3 m,", "3", "m")], ("area 8 m2", "8", "m2")),
         D.NOT_CHECKED),
        (_fig("q * t", [("q", "Fill rate 12 m3/h for 8 h,", "12", "m3/h"), ("t", "Fill rate 12 m3/h for 8 h,", "8", "h")],
              ("volume 100 m3", "100", "m3")), D.NOT_CHECKED),
    ],
    ids=["count exact, wrong", "count exact, right", "volume", "area", "flow times time"],
)
def test_must2_agreement_only_inside_the_stated_figures_own_rounding(fig, status):
    rec = _on3(fig)
    assert rec["status"] == status, rec
    if status == D.NOT_CHECKED:
        assert rec["why"] == D.ROUNDING  # never counted as agreeing
        assert D.counts({"status": "done", "figures": [rec]})["checked"] == 0


def test_must3_one_printed_figure_is_never_two_inputs_unless_printed_twice():
    reused = _fig("a + b", [("a", "Pump A 10 kW and pump B 15 kW,", "10", "kW"), ("b", "Pump A 10 kW and pump B 15 kW,", "10", "kW")],
                  ("total 20 kW", "20", "kW"))  # fmt: skip
    rec = _on3(reused)
    assert rec["status"] == D.NOT_CHECKED and rec["why"] == "one printed figure is used as two inputs"
    twice = _fig("a + b", [("a", "Pump C 10 kW and pump D 10 kW,", "10", "kW"), ("b", "Pump C 10 kW and pump D 10 kW,", "10", "kW")],
                 ("total 20 kW", "20", "kW"))  # fmt: skip
    assert _on3(twice)["status"] == D.CHECKED


@pytest.mark.parametrize(
    "fig",
    [
        _fig("n * a", [("n", "3 equal parts of 33.3 % each,", "3", ""), ("a", "3 equal parts of 33.3 % each,", "33.3", "%")],
             ("together 100.0 %", "100.0", "%")),
        _fig("a + b", [("a", "Two bags of 1.4 kg and 1.4 kg,", "1.4", "kg"), ("b", "Two bags of 1.4 kg and 1.4 kg,", "1.4", "kg")],
             ("together 2.9 kg", "2.9", "kg")),
        _fig("c", [("c", "Clearance 1.2 m (4.00 ft)", "1.2", "m")], ("Clearance 1.2 m (4.00 ft)", "4.00", "ft")),
    ],
    ids=["thirds", "two bags", "metres in feet"],
)
def test_should_a_right_paper_whose_gap_is_rounding_is_not_checked_never_a_question(fig):
    recs, lines = D.check_all([fig], P3)
    assert recs[0]["status"] == D.NOT_CHECKED and recs[0]["why"] == D.ROUNDING, recs[0]
    assert lines == []


def test_should_unit_letter_case_is_read_as_printed():
    for unsure in ("Mm3", "Nm3", "Ms", "Nm3/h", "mpa"):
        with pytest.raises(C.Refused, match="letter case"):
            C.unit_of(unsure)
    assert C.unit_of("mw").dims != C.unit_of("MW").dims  # an opaque unit keeps its case
    for sure in ("mm3", "ms", "kW", "MPa", "m3/h", "L/min", "barg", "kPa"):
        C.unit_of(sure)
    rec = _on3(_fig("g", [("g", "Gas 2 Nm3 per day,", "2", "Nm3")], ("2 m3 per day", "2", "m3")))
    assert rec["status"] == D.NOT_CHECKED and "letter case" in rec["why"]


@pytest.mark.parametrize(
    ("fig", "why"),
    [
        (_fig("t", [("t", "Ambient minimum -10 C, design", "10", "C")], ("design minimum 10 C", "10", "C")),
         "a figure's value is not in its quote as printed"),
        (_fig("a", [("a", "Area 4 m2, area again", "2", "m2")], ("area again 4 m2", "4", "m2")),
         "a figure's value is not in its quote as printed"),
    ],
    ids=["minus sign dropped", "digit of a unit"],
)
def test_should_a_value_is_a_whole_number_token_of_its_quote(fig, why):
    assert _on3(fig)["why"] == why


def test_should_switch_off_leaves_the_page_json_as_before(temp_db):
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run(RUN, list(LINES))  # derived_json NULL: the step was off
    assert "derived" not in _view()



# ------------------------------------------------------------------------------------------------ review round 2 (#2214, reviewer A)

SHEET4 = (
    "TQ-90012 INVENTED FILL PLAN\n"
    "Fill start: 01-Mar-2026, fill end: 31-Mar-2026\n"
    "Fill rate 100 m3/h, volume filled 73000 m3\n"
    "Fill period 30 days, also 31 days, also 30.6 days, also 740 h\n"
    "Length 9.8 m over width 5.0 m, ratio 2\n"
    "Base load 2000 kW, growth 10 %, future load 2200 kW\n"
)
P4 = {**PAGES, 4: SHEET4}
S4 = _in("s", "Fill start: 01-Mar-2026, fill end", "01-Mar-2026", "date", 4)
E4 = _in("e", "fill end: 31-Mar-2026", "31-Mar-2026", "date", 4)


def _on4(expr, inputs, result) -> dict:
    fig = {"what": "an invented figure", "expression": expr, "inputs": inputs, "result": _res(*result, page=4)}
    recs, _ = D.check_all([fig], P4)
    return recs[0]


def test_must_a_date_span_inside_a_calculation_is_not_checked():
    q = _in("q", "Fill rate 100 m3/h, volume", "100", "m3/h", 4)
    for expr in ("days(e, s) * q", "q * days(e, s)", "days(e, s) + 0"):
        rec = _on4(expr, [S4, E4, q], ("volume filled 73000 m3", "73000", "m3"))
        assert rec["status"] == D.NOT_CHECKED and rec["why"] == D.DATE_SPAN, rec


@pytest.mark.parametrize(
    ("stated", "status"),
    [
        (("Fill period 30 days, also", "30", "days"), D.CHECKED),
        (("also 31 days, also", "31", "days"), D.CHECKED),
        (("also 30.6 days, also", "30.6", "days"), D.DISAGREES),
        (("also 740 h", "740", "h"), D.DISAGREES),
    ],
    ids=["without both days", "with both days", "between the counts", "hours between the counts"],
)
def test_must_a_date_span_alone_agrees_only_with_one_of_its_two_exact_counts(stated, status):
    assert _on4("days(e, s)", [S4, E4], stated)["status"] == status


def test_should_a_unitless_result_keeps_its_own_rounding_while_a_unitless_whole_input_is_a_count():
    inputs = [_in("a", "Length 9.8 m over width", "9.8", "m", 4), _in("b", "width 5.0 m, ratio 2", "5.0", "m", 4)]
    assert _on4("a / b", inputs, ("width 5.0 m, ratio 2", "2", ""))["status"] == D.CHECKED


@pytest.mark.parametrize(
    "expr",
    ["b * (1 + p * 100)", "b * (1 + p * 50 * 2)", "b * (1 + p / 0.01)", "b * (1 + 100 * p)", "b * ((1 + p) * 2)"],
)
def test_should_a_constant_applied_to_a_figure_already_in_percent_is_not_checked(expr):
    b = _in("b", "Base load 2000 kW, growth", "2000", "kW", 4)
    p = _in("p", "growth 10 %, future load", "10", "%", 4)
    rec = _on4(expr, [b, p], ("future load 2200 kW", "2200", "kW"))
    assert rec["status"] == D.NOT_CHECKED and rec["why"] == D.PERCENT_CONSTANT


def test_should_one_plus_a_percentage_stays_allowed():
    b = _in("b", "Base load 2000 kW, growth", "2000", "kW", 4)
    p = _in("p", "growth 10 %, future load", "10", "%", 4)
    result = ("future load 2200 kW", "2200", "kW")
    assert _on4("b * (1 + p)", [b, p], result)["status"] == D.CHECKED
    assert _on4("b + b * p", [b, p], result)["status"] == D.CHECKED
