"""A10 / A4 / A5 (6 Dec 2026): code compares every value it can, says why it did not, computes the physical relations between
values one paper states (a calculation by code, never a Pass or a Fail without a held tolerance), and labels a point whose own quote
contradicts it or does not show its field. Invented papers and rules only; no model, no network, no database."""

from __future__ import annotations

import pytest

from app import aim_review
from app import aim_review_store as ST
from app.aim_review import not_compared as NC
from app.aim_review import quote_checks as QC
from app.aim_review import relations as RL
from app.aim_review import steps as S
from app.aim_review import updates as U
from app.aim_review import verify as V
from app.aim_review.paper import Paper
from app.config import settings

#: An invented sheet laid out as a form is read in visual order: label, unit cell, value cell, note cell, two or more spaces apart.
SHEET = (
    "10      SPECIFIC GRAVITY:            0.974 @ 170 F            OTHER FIELD : (1.2.3)\n"
    "18      DISCHARGE PRESSURE:   bar g (psig)          [Note 3]\n"
    "20      DIFFERENTIAL PRESSURE:   bar (psi)          7.6 (110)        [Note 2]\n"
    "21      DIFFERENTIAL HEAD:    m (ft)          78 (256)        [Note 2]\n"
    "23      HYDRAULIC POWER:     kW        *\n"
)


@pytest.fixture(autouse=True)
def _switch_on(monkeypatch):
    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", True, raising=False)


# ------------------------------------------------------------------ A4: the calculation by code


def test_head_and_specific_gravity_give_the_computed_pressure_with_no_tolerance_and_no_verdict():
    res = {r.relation.id: r for r in RL.compute({2: SHEET})}["pressure_from_head"]
    assert res.computed == pytest.approx(0.974 * 1000 * 9.80665 * 78 / 1e5)
    assert round(res.computed, 2) == 7.45
    words = RL.words(res)
    assert (
        "gives 7.45 bar" in words
        and "states 7.6 bar (page 2)" in words
        and "Difference 0.15 bar" in words
    )
    assert (
        "differential head 78 m (page 2)" in words
        and "specific gravity 0.974 (page 2)" in words
    )
    assert RL.NO_TOLERANCE in words and ";" not in words  # a code note is split on ";"
    cmp_ = RL.compare_of(res)
    assert cmp_["result"] == RL.CALCULATED and cmp_["tolerance"] is None
    assert (
        ST.shown_label("Question", cmp_) == "Question"
    )  # never "Pass/Fail, compared by code"
    assert ST.shown_label("Not met", cmp_) not in (ST.PASS_BY_CODE, ST.FAIL_BY_CODE)


def test_a_calculation_no_point_is_about_is_one_added_point_for_the_engineer_never_sent():
    decided: list[dict] = []
    counts = RL.apply(decided, {2: SHEET})
    assert counts["calculations"] == 1 and counts["points_added"] == 1
    added = decided[0]
    assert (
        added["label"] == "Question"
        and added["code_compare"]["result"] == RL.CALCULATED
    )
    assert added["quote"] in " ".join(SHEET.split()) and added["page"] == 2
    row = ST._line_row("run-x", 1, added)  # the store takes it as any line
    assert row[ST.LINE_COLUMNS.index("shown_label")] == "Question"
    line = {"label": "Question", "code_note": added["code"]}
    assert not aim_review.sendable(
        line
    )  # an engineer's question: on All points, never sent by itself


def test_two_points_resting_on_one_calculation_carry_one_key_and_no_point_is_added():
    a = {
        "label": "Question",
        "page": 2,
        "field": "DIFFERENTIAL HEAD / DIFFERENTIAL PRESSURE",
        "quote": "78 (256)",
        "code": "",
    }
    b = {
        "label": "AI opinion",
        "page": 2,
        "field": "Specific gravity / differential pressure",
        "quote": "0.974",
        "code": "x",
    }
    other = {
        "label": "Question",
        "page": 2,
        "field": "Differential head",
        "quote": "78 (256)",
        "code": "",
    }
    decided = [a, b, other]
    counts = RL.apply(decided, {2: SHEET})
    assert (
        counts["points_noted"] == 2
        and counts["points_added"] == 0
        and len(decided) == 3
    )
    assert (
        RL.calc_key(a["code"])
        == RL.calc_key(b["code"])
        == "pressure_from_head:differential_head@2+specific_gravity@2+differential_pressure@2"
    )
    assert b["code"].startswith("x; " + RL.NOTE)
    assert (
        RL.calc_key(other["code"]) is None
    )  # names one field of the relation only: it does not rest on it


def test_a_qualified_label_is_another_field_and_two_values_in_a_row_are_not_chosen():
    page = (
        "MAXIMUM DIFFERENTIAL PRESSURE:   bar    9.1\n"
        "DIFFERENTIAL HEAD:   m    78    80\n"
        "SPECIFIC GRAVITY:   0.974\n"
        "DIFFERENTIAL PRESSURE:   bar    7.6\n"
    )
    got, skipped = RL.read({1: page}, RL.table()[0])
    assert [r.printed for r in got["differential_pressure"]] == ["7.6"]
    assert "more than one value" in skipped["differential_head"][0].why
    res = {r.relation.id: r for r in RL.compute({1: page})}["pressure_from_head"]
    assert res.computed is None and "differential head" in res.why_not


@pytest.mark.parametrize(
    ("high", "low", "computed", "why"),
    [
        ("12 barg", "2 barg", 10.0, ""),
        ("12 bara", "3 bara", 9.0, ""),
        ("12 barg", "3 bara", None, "one pressure is gauge and the other absolute"),
        ("12 bar", "2 bar", None, "a pressure does not state gauge or absolute"),
    ],
)
def test_gauge_and_absolute_are_never_joined(high, low, computed, why):
    page = f"DISCHARGE PRESSURE:   {high}\nSUCTION PRESSURE:   {low}\nDIFFERENTIAL PRESSURE:   bar   10\n"
    res = {r.relation.id: r for r in RL.compute({1: page})}["pressure_rise"]
    if computed is None:
        assert res.computed is None and res.why_not == why
    else:
        assert res.computed == pytest.approx(computed)


def test_a_pressure_from_a_head_is_never_set_against_a_gauge_or_absolute_figure():
    page = "DIFFERENTIAL HEAD:   m   78\nSPECIFIC GRAVITY:   0.974\nDIFFERENTIAL PRESSURE:   barg   7.6\n"
    res = {r.relation.id: r for r in RL.compute({1: page})}["pressure_from_head"]
    assert res.computed is None and "marked gauge or absolute" in res.why_not


def test_test_ratio_only_on_two_gauge_pressures_and_never_a_verdict():
    gauge = "DESIGN PRESSURE:   10 barg\nHYDROTEST PRESSURE:   14.3 barg\n"
    res = {r.relation.id: r for r in RL.compute({1: gauge})}["test_ratio"]
    assert res.computed == pytest.approx(1.43) and res.stated is None
    assert (
        "gives 1.43" in RL.words(res) and RL.compare_of(res)["result"] == RL.CALCULATED
    )
    mixed = "DESIGN PRESSURE:   10 barg\nHYDROTEST PRESSURE:   15.3 bara\n"
    assert {r.relation.id: r for r in RL.compute({1: mixed})}[
        "test_ratio"
    ].computed is None


def test_power_flow_and_velocity_relations_in_other_units():
    page = (
        "RATED FLOW:   m3/h   36\nDIFFERENTIAL HEAD:   m   50\nDENSITY:   kg/m3   850\nHYDRAULIC POWER:   kW   4.2\n"
        "EFFICIENCY:   %   70\nRATED POWER:   kW   6.0\nINSIDE DIAMETER:   mm   100\nVELOCITY:   m/s   1.27\n"
    )
    res = {r.relation.id: r for r in RL.compute({3: page})}
    hydraulic = 850 * 9.80665 * (36 / 3600) * 50 / 1000
    assert res["hydraulic_power"].computed == pytest.approx(hydraulic)
    assert res["shaft_power"].computed == pytest.approx(hydraulic / 0.70)
    assert res["velocity_from_flow"].computed == pytest.approx(
        (36 / 3600) / (3.141592653589793 * 0.1**2 / 4)
    )


def test_a_value_left_open_or_in_a_unit_code_does_not_convert_is_not_computed():
    page = "RATED FLOW:   m3/h   36\nDIFFERENTIAL HEAD:   m   50\nSPECIFIC GRAVITY:   0.9\nHYDRAULIC POWER:   hp   *\n"
    res = {r.relation.id: r for r in RL.compute({1: page})}["hydraulic_power"]
    assert res.computed is None and "left open" in res.why_not
    page2 = page.replace("hp   *", "hp   5")
    res2 = {r.relation.id: r for r in RL.compute({1: page2})}["hydraulic_power"]
    assert res2.computed is None and "hp is not a power unit" in res2.why_not
    assert RL.to_si(5, "hp", "power") == "the unit hp is not a power unit code converts"


# ------------------------------------------------------------------ A10: compared by code, or why not

PAGES = {
    1: "Design pressure: 150 psi at the inlet\nSet pressure: 120 psig\n",
    2: "Noise level: to be advised by the vendor\nBody material: carbon steel\n",
}
PAPER = Paper(paper_id="doc_x", pages=PAGES)
RULE = "The design pressure shall not be less than 10 bar."


def _item(rule=RULE, kind="limit", source=S.HELD, **kw):
    it = {
        "id": "C001",
        "book": "B01",
        "clause": "4.1",
        "source": source,
        "topic": "t",
        "kind": kind,
        "rule_quote": rule,
    }
    it.update(kw)
    return it


def test_a_held_limit_and_a_read_value_in_a_convertible_unit_are_compared_pass_or_fail_by_code():
    passed = S._decide(
        _item(),
        {"label": "Question", "quote": "Design pressure: 150 psi", "page": 1},
        PAPER,
        {},
        "",
    )
    assert (
        ST.shown_label(passed["label"], passed["code_compare"]) == ST.PASS_BY_CODE
    )  # 150 psi is 10.3 bar
    failed = S._decide(_item(rule="The design pressure shall not be less than 11 bar."),
                       {"label": "Question", "quote": "Design pressure: 150 psi", "page": 1}, PAPER, {}, "")  # fmt: skip
    assert ST.shown_label(failed["label"], failed["code_compare"]) == ST.FAIL_BY_CODE
    assert NC.reason(passed, _item()) is None and NC.reason(failed, _item()) is None


def test_judge_numbers_that_do_not_stand_on_the_quote_are_never_replaced_by_code_s_own_reading():
    """The model's numbers only point at a value (review R1, B1, B2): a limit the rule does not state is never compared, and code
    does not then compare on its own reading instead. The point stays a Question and says why code did not compare."""
    j = {"label": "Question", "quote": "Design pressure: 150 psi", "page": 1,
         "numbers": {"paper_value": "150", "paper_unit": "psi", "operator": ">=", "rule_value": "9.9", "rule_unit": "bar"}}  # fmt: skip
    d = S._decide(_item(), j, PAPER, {}, "")
    assert d["label"] == "Question" and d["code_compare"] is None
    NC.mark([d], {"C001": _item()})
    group, words = NC.REASONS["limit_not_in_rule"]
    assert NC.of_note(d["code"]) == (NC.GROUPS[group], words)


@pytest.mark.parametrize("whole", [S.NOT_JUDGED, "rule book not cited by this paper"])
def test_a_line_whose_note_is_its_whole_content_is_counted_but_never_extended(whole):
    """Other steps read these notes whole (the second chance for items not judged compares `code == not_judged`)."""
    d = _line(code=whole, label="Does not apply" if "cited" in whole else "Question")
    counts = NC.mark([d], {"C001": _item()})
    assert d["code"] == whole and sum(counts.values()) == 1


def test_a_figure_the_judge_converted_is_found_printed_in_the_quote():
    got = V.value_in("10.34", "barg", "Set pressure: 150 psig")
    assert got is not None and got["value"] == "150" and got["unit"] == "psig"
    assert (
        V.value_in("10.34", "bara", "Set pressure: 150 psig") is None
    )  # gauge is never read as absolute


def _line(**kw) -> dict:
    base = {
        "item_id": "C001",
        "label": "Question",
        "source": S.HELD,
        "quote": "Design pressure: 150 psi",
        "page": 1,
        "code": "",
        "deferred": False,
    }
    base.update(kw)
    return base


CASES = {
    "no_rule_book": (_line(source="engineering knowledge (book not held)"), _item()),
    "rule_no_number": (_line(), _item(rule="The body shall be of forged steel.")),
    "rule_figure_not_limit": (
        _line(),
        _item(rule="For a class 300 body the bonnet is bolted."),
    ),
    "rule_not_stored": (_line(), None),
    "limit_not_in_rule": (
        _line(code="the rule value is not in the rule's verified words"),
        _item(),
    ),
    "no_comparison_words": (
        _line(code="the rule's verified words give no comparison code can read"),
        _item(),
    ),
    "left_open": (_line(deferred=True), _item()),
    "no_quote": (_line(quote=""), _item()),
    "quote_not_found": (
        _line(quote="", quote_unverified="a sentence on no page"),
        _item(),
    ),
    "quote_no_figure": (_line(quote="Body material: carbon steel"), _item()),
    "value_not_in_quote": (
        _line(code="the paper value is not in the verified quote"),
        _item(),
    ),
    "no_numbers": (_line(code="a limit with no numbers for code to compare"), _item()),
    "figure_no_unit": (_line(quote="Design pressure: 150"), _item()),
    "units": (
        _line(
            code="code could not compare: the figures are written in unit words code does not know"
        ),
        _item(),
    ),
    "several_limits": (
        _line(),
        _item(rule="The design pressure shall be at least 10 bar and at most 40 bar."),
    ),
    "share_of_other": (
        _line(),
        _item(
            rule="The test pressure shall be not less than 130 % of the design pressure."
        ),
    ),
    "other_quantity": (_line(quote="Design temperature: 120 degC"), _item()),
    "several_values": (_line(quote="Design pressure: 150 psi / 160 psi"), _item()),
    "other_field": (
        _line(
            code="code read a value of the rule's quantity, but the paper's field label does not name what the rule limits; not compared by code"
        ),
        _item(),
    ),  # fmt: skip
    "paper_pair": (
        _line(
            code="the AI chose which paper value is the limit: an AI opinion, never a code verdict"
        ),
        _item(),
    ),
    "direction": (_line(code=S.DIRECTION_NOT_SETTLED), _item()),
    "does_not_apply": (_line(label="Does not apply"), _item()),
    "not_judged": (_line(code=S.NOT_JUDGED), _item()),
    "approximate": (
        _line(
            code="code could not compare: the figure is written as approximate (approx., about)"
        ),
        _item(),
    ),
    "undecided": (_line(), _item()),
}


@pytest.mark.parametrize("key", sorted(NC.REASONS))
def test_each_reason_code_did_not_compare_appears_for_a_constructed_point(key):
    line, item = CASES[key]
    assert NC.reason(line, item) == key
    marked = [dict(line)]
    counts = NC.mark(marked, {"C001": item} if item else {})
    group, words = NC.REASONS[key]
    assert counts == {group: 1}
    if line["code"] in V._whole_notes():  # counted, its one note never extended
        assert marked[0]["code"] == line["code"]
        return
    assert NC.of_note(marked[0]["code"]) == (NC.GROUPS[group], words)
    NC.mark(marked, {})  # once only
    assert marked[0]["code"].count(NC.PREFIX + " (") == 1


def test_every_reason_is_constructed_and_reads_back_whole():
    assert set(CASES) == set(NC.REASONS)
    for group, words in NC.REASONS.values():
        assert ";" not in words and group in NC.GROUPS


def test_a_point_code_decided_or_calculated_carries_no_reason():
    decided = {
        "label": "Met",
        "code_compare": {"result": "pass", "read_from": "verified quotes"},
        "code": "",
    }
    calc = {"label": "Question", "code_compare": {"result": RL.CALCULATED}, "code": ""}
    assert NC.reason(decided, _item()) is None and NC.reason(calc, None) is None
    assert NC.mark([decided, calc], {}) == {}


# ------------------------------------------------------------------ A5: the point's own quote

QPAGES = {
    1: "Specific gravity:   0.98\nShaft sleeve material:   12% Cr steel\nSeal type:   cartridge, single\nSpecific heat:   \n"
}


def _qline(**kw) -> dict:
    base = {"label": "Question", "page": 1, "code": "", "deferred": False}
    base.update(kw)
    return base


def test_a_point_saying_its_field_is_blank_whose_own_quote_gives_a_value_is_labelled_a_contradiction():
    d = _qline(
        field="Specific gravity",
        quote="Specific gravity:   0.98",
        comment="The specific gravity is blank; please state it.",
    )
    counts = QC.mark([d], QPAGES)
    assert counts["contradicts"] == 1 and QC.CONTRADICTS in d["code"]
    assert (
        d["label"] == "Question"
    )  # a label, never a change of the point's label or a hold
    assert not aim_review.held_for_engineer({**d, "code_note": d["code"]})


@pytest.mark.parametrize(
    "comment",
    [
        "Specific gravity 0.98 is given but the specific heat is blank.",  # another field is blank
        "Maximum and minimum are not stated.",  # the clause does not name the field
        "Confirm the specific gravity at pumping temperature.",  # no missing-word
    ],
)
def test_no_contradiction_when_the_blank_claim_is_about_something_else(comment):
    d = _qline(
        field="Specific gravity", quote="Specific gravity:   0.98", comment=comment
    )
    assert QC.mark([d], QPAGES)["contradicts"] == 0 and QC.CONTRADICTS not in d["code"]


def test_a_label_inside_a_longer_word_is_not_the_field():
    assert not QC.states_value("NPSH TESTING TO CODE: witnessed", "NPSH test")
    assert QC.states_value("NPSH test: witnessed", "NPSH test")


def test_a_quote_from_a_neighbouring_line_that_does_not_show_the_field_is_labelled():
    d = _qline(
        field="Shaft sleeve",
        quote="Seal type:   cartridge, single",
        comment="The sleeve should be hardened to 40 HRC.",
    )
    assert QC.mark([d], QPAGES)["not_shown"] == 1 and QC.NOT_SHOWN in d["code"]
    ok = _qline(
        field="Shaft sleeve",
        quote="Shaft sleeve material:   12% Cr steel",
        comment="Confirm the hardness.",
    )
    topic = _qline(
        field="Materials against the service",
        quote="Seal type:   cartridge, single",
        comment="Confirm the grade.",
    )
    missing = _qline(
        field="Shaft sleeve",
        quote="Seal type:   cartridge, single",
        comment="The shaft sleeve is not stated.",
    )
    assert (
        QC.mark([ok, topic, missing], QPAGES)["not_shown"] == 0
    )  # shown / a topic the paper does not print / a missing claim


def test_quote_checks_skip_points_code_decided_or_left_open():
    d = _qline(
        field="Shaft sleeve",
        quote="Seal type:   cartridge, single",
        comment="x",
        deferred=True,
    )
    e = _qline(
        field="Shaft sleeve",
        quote="Seal type:   cartridge, single",
        comment="x",
        code_compare={"result": "fail"},
    )
    assert QC.mark([d, e], QPAGES) == {"contradicts": 0, "not_shown": 0}


# ------------------------------------------------------------------ the hook and its way back


class _State:
    def __init__(self, decided):
        self.decided = decided


def test_numeric_lines_runs_last_and_the_switch_off_changes_nothing():
    point = _line(item_id="C001", quote="Body material: carbon steel")
    state = _State([point])
    paper = Paper(paper_id="doc_y", pages={2: SHEET})
    settings.aim_numeric_checks_enabled = False
    try:
        U.numeric_lines(paper, state, {"items": [_item()]})
    finally:
        settings.aim_numeric_checks_enabled = True
    assert state.decided == [point] and point["code"] == ""
    U.numeric_lines(paper, state, {"items": [_item()]})
    assert len(state.decided) == 2  # the calculation's point
    assert NC.of_note(point["code"]) == (
        NC.GROUPS[NC.VALUE],
        NC.REASONS["quote_no_figure"][1],
    )


def test_a_failing_part_is_a_step_that_did_not_run_and_the_review_goes_on(monkeypatch):
    from app.aim_review import faults

    seen = []
    monkeypatch.setattr(
        faults, "record", lambda step, what, exc, logged=None: seen.append(step)
    )
    monkeypatch.setattr(
        RL, "apply", lambda *a: (_ for _ in ()).throw(RuntimeError("boom"))
    )
    point = _line(item_id="C001")
    U.numeric_lines(
        Paper(paper_id="doc_z", pages={1: ""}), _State([point]), {"items": [_item()]}
    )
    assert seen == ["aim_value_relations"]
    assert NC.of_note(point["code"]) is not None  # the other parts still ran


# ------------------------------------------------------------------ Claude reviews: no label, comment or quote changes


@pytest.mark.parametrize(
    "kind", ["contract", "datasheet", "procedure", "specification"]
)
def test_with_the_switch_on_every_main_line_keeps_its_label_comment_and_quote(
    tmp_path, monkeypatch, kind
):
    """The fake-model review of main's record (test_aim_claude_route_as_main): switched on, every line main reached is still there
    with the same label, shown label, comment, field, page and quote; only the code note gains parts, and a calculation's engineer
    question may be added. Pins "Claude reviews unchanged" for this update."""
    import json
    from pathlib import Path

    from app.aim_review import engine as E
    from tests.test_aim_method_helpers import BOOK_A, BOOK_B, MemoryStore, open_aim_db
    from tests.test_aim_method_helpers import PAPER as PAPER_ID

    main = json.loads(
        (Path(__file__).parent / "data" / "aim_review_main_475adb91.json").read_text(
            encoding="utf-8"
        )
    )[kind]
    monkeypatch.setattr(settings, "aim_answered_check_enabled", True)
    monkeypatch.setattr(settings, "aim_discipline_reviewers_enabled", False)
    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", True)
    conn = next(open_aim_db(tmp_path, monkeypatch))
    model = E.FakeModel(
        kind=main.get("kind", kind), subject_key=main.get("subject_key", f"test_{kind}")
    )
    r = aim_review.run(conn, run_id=f"run_{kind}", paper_id=PAPER_ID, allowed_books=frozenset({BOOK_A, BOOK_B}),
                       store=MemoryStore(), max_usd=5.0, model=model)  # fmt: skip
    keys = (
        "item_id",
        "label",
        "shown_label",
        "comment",
        "field",
        "page",
        "quote",
        "ask",
        "deferred",
        "source",
    )
    got = json.loads(
        json.dumps([{k: ln.get(k) for k in keys} for ln in r.lines], default=str)
    )
    want = [{k: ln.get(k) for k in keys} for ln in main["lines"]]
    assert got[: len(want)] == want and r.status == main["status"]
    assert all(
        str(x.get("item_id", "")).startswith("R-") for x in got[len(want) :]
    )  # only calculations are added
    for ln, old in zip(r.lines, main["lines"], strict=False):
        assert str(ln.get("code_note") or "").startswith(
            str(old.get("code_note") or "")
        )  # notes only gain parts
