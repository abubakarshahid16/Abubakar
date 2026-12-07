# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""The focused review, tuned after its first live measurement (8 Dec 2026): a reference-practice basis is flagged and re-based on a
governing clause; the checking engineer's sweep covers every generic check or the run says so; a clause label is shown only when
it stands above its rule's words in the held book. Fake model, invented books and words only."""

from __future__ import annotations

import pytest

from app.aim_review import clause_place as CP
from app.aim_review import focused as FOC
from app.aim_review import focused_basis as FB
from app.aim_review import focused_prompts as FP
from tests.test_aim_focused_review import (
    BOOK_A,
    BOOK_B,
    Q_MATERIAL,
    Q_PRESSURE,
    _ai,
    _c,
    _calls,
    _run,
    _scripted,
    aim_db,  # noqa: F401 - fixture
    focused,  # noqa: F401 - fixture
)

NO_CHALLENGE = {"add": [], "challenge": []}


@pytest.fixture
def b_is_reference(monkeypatch):
    """Book B (alias B02, rule C003) is marked reference practice only, as `book_owner` marks a book nobody cites."""
    real = FOC.material

    def marked(*a, **k):
        m = real(*a, **k)
        for b in m["books"].values():
            if b.get("book") == BOOK_B:
                b["other_owner"] = True
        return m

    monkeypatch.setattr(FOC, "material", marked)


# ------------------------------------------------------------------ a. the basis


def test_the_writer_and_checker_are_told_a_reference_book_is_never_the_only_basis(
    aim_db, focused
):
    _r, model = _run(aim_db)
    for step in (FOC.STEP_WRITE, FOC.STEP_CHECK):
        (call,) = _calls(model, step)
        assert FP.BASIS_RULE in call["prompt"]
    assert 'never as the only basis, and never on a\n"must fix"' in FP.BASIS_RULE


def test_a_must_fix_on_a_reference_book_alone_is_flagged_and_re_based_when_accepted(
    aim_db, focused, b_is_reference
):
    writer = [
        _c(
            "must fix",
            "The grade is missing.",
            2,
            Q_MATERIAL,
            basis={"type": "held rule", "rule": "C003"},
        ),
        _c(
            "should fix",
            "The grade again.",
            2,
            Q_MATERIAL,
            basis={"type": "held rule", "book": "B02", "clause": "7.3"},
        ),
        _c(
            "should fix",
            "Pressure.",
            1,
            Q_PRESSURE,
            basis={"type": "held rule", "rule": "C001", "see_also": "B02"},
        ),
    ]
    resolve = {"decisions": [{"n": 1, "decision": "accept", "reason": "ok", "basis": {"rule": "C001"}},
                             {"n": 2, "decision": "accept", "reason": "ok", "basis": {"rule": "C003"}}]}  # fmt: skip
    r, model = _run(aim_db, _scripted(writer, NO_CHALLENGE, resolve))
    (res,) = _calls(model, FOC.STEP_RESOLVE)
    assert (
        "re-base" in res["prompt"]
        and '"rule": "C001"' in res["prompt"].split("THE GOVERNING RULES:")[1]
    )
    assert '"rule": "C003"' not in res["prompt"].split("THE GOVERNING RULES:")[1]
    w1, w2, w3 = _ai(r)
    # re-based onto a governing rule: the governing book is the basis, the reference book a see-also
    assert (
        w1["book_document_id"] == BOOK_A
        and FB.REBASED in w1["code_note"]
        and FB.SEE_ALSO in w1["code_note"]
    )
    assert FB.REFERENCE_ONLY not in w1["code_note"]
    # a "re-base" onto another reference rule is not applied: the flag stays
    assert w2["book_document_id"] == BOOK_B and FB.REFERENCE_ONLY in w2["code_note"]
    assert FB.ON_MUST_FIX not in w2["code_note"]
    assert w3["book_document_id"] == BOOK_A and f"{FB.SEE_ALSO}: B02" in w3["code_note"]


def test_a_failed_re_base_keeps_the_flag_on_a_must_fix(aim_db, focused, b_is_reference):
    writer = [
        _c(
            "must fix",
            "The grade is missing.",
            2,
            Q_MATERIAL,
            basis={"type": "held rule", "rule": "C003"},
        )
    ]
    r, _m = _run(
        aim_db, _scripted(writer, NO_CHALLENGE, fail={FOC.STEP_RESOLVE: "no_json"})
    )
    (w,) = _ai(r)
    assert (
        f"{FB.REFERENCE_ONLY} ({FB.ON_MUST_FIX})" in w["code_note"]
        and w["label"] == "AI opinion"
    )


def test_no_re_base_is_asked_when_no_governing_rule_is_held(
    aim_db, focused, monkeypatch
):
    real = FOC.material

    def all_marked(*a, **k):
        m = real(*a, **k)
        for b in m["books"].values():
            b["other_owner"] = True
        return m

    monkeypatch.setattr(FOC, "material", all_marked)
    writer = [
        _c(
            "must fix",
            "The grade.",
            2,
            Q_MATERIAL,
            basis={"type": "held rule", "rule": "C003"},
        )
    ]
    r, model = _run(aim_db, _scripted(writer, NO_CHALLENGE))
    assert (
        not _calls(model, FOC.STEP_RESOLVE)
        and FB.REFERENCE_ONLY in _ai(r)[0]["code_note"]
    )


# ------------------------------------------------------------------ b. the checking engineer's sweep


def test_the_checker_is_given_every_generic_check_and_the_writers_room(aim_db, focused):
    r, model = _run(aim_db)
    (chk,) = _calls(model, FOC.STEP_CHECK)
    for k, words in FP.GENERIC_CHECKS:
        assert f"{k}: {words}" in chk["prompt"]
    assert "EVERY topic of THE COVERAGE LIST and EVERY generic check" in chk["prompt"]
    assert FOC.CHECK_MAX_TOKENS == FOC.WRITE_MAX_TOKENS
    rec = [c for c in r.calls if c["step"] == FB.COVERAGE_STEP]
    assert (
        len(rec) == 1
        and rec[0]["ok"]
        and rec[0]["note"].startswith("K1 not applicable")
    )


def test_a_generic_check_the_checker_does_not_report_is_a_failed_step(aim_db, focused):
    writer = [_c("must fix", "The pressure.", 1, Q_PRESSURE)]
    coverage = [
        {"check": f"K{k}", "status": "covered", "by": "W001"}
        for k in range(1, 10)
        if k not in (3, 7)
    ]
    coverage.append(
        {"check": "K3", "status": "made up"}
    )  # an unreadable status reports nothing
    r, _m = _run(aim_db, _scripted(writer, {**NO_CHALLENGE, "coverage": coverage}))
    failed = [c for c in r.calls if c["step"] == FB.COVERAGE_STEP and not c["ok"]]
    assert (
        len(failed) == 1
        and "2 generic checks not reported: K3, K7" in failed[0]["code"]
    )
    (ok,) = [c for c in r.calls if c["step"] == FB.COVERAGE_STEP and c["ok"]]
    assert "K1 covered by W001" in ok["note"] and "K3" not in ok["note"]


def test_the_coverage_record_holds_ids_and_fixed_words_only():
    seen: dict[str, str] = {}
    FB.coverage_of({"coverage": [{"check": "k2", "status": "Added", "by": "an invented sentence; with words"},
                                 {"check": "K4", "status": "covered", "by": "E002"}]}, seen)  # fmt: skip
    assert seen == {"K2": "added", "K4": "covered by E002"}


# ------------------------------------------------------------------ c. the clause above the rule's words


def test_a_clause_label_that_does_not_stand_above_its_rule_is_not_shown(
    aim_db, focused, monkeypatch
):
    real = FOC.material

    def relabelled(*a, **k):
        m = real(*a, **k)
        m["items"]["C001"]["clause"] = (
            "4.2"  # the checklist's label; the rule's words stand under 4.1 in the book
        )
        return m

    monkeypatch.setattr(FOC, "material", relabelled)
    writer = [_c("must fix", "Pressure.", 1, Q_PRESSURE, basis={"type": "held rule", "rule": "C001"}),
              _c("must fix", "Temperature.", 1, Q_PRESSURE, basis={"type": "held rule", "rule": "C002"})]  # fmt: skip
    r, _m = _run(aim_db, _scripted(writer, NO_CHALLENGE))
    w1, w2 = _ai(r)
    assert (
        w1["clause"] == ""
        and CP.MISMATCH in w1["code_note"]
        and "stand under 4.1" in w1["code_note"]
    )
    assert w1["book_document_id"] == BOOK_A and w1["comment"].startswith(
        "Pressure."
    )  # the finding stays
    assert w2["clause"] == "4.2" and CP.MISMATCH not in w2["code_note"]


def test_a_clause_the_held_book_does_not_print_is_not_shown(aim_db, focused):
    writer = [
        _c(
            "must fix",
            "Against a clause.",
            1,
            Q_PRESSURE,
            basis={"type": "held rule", "book": "B01", "clause": "88.8"},
        )
    ]
    r, _m = _run(aim_db, _scripted(writer, NO_CHALLENGE))
    (w,) = _ai(r)
    assert (
        w["clause"] == ""
        and "clause number not confirmed in the book" in w["code_note"]
    )


BOOK = {
    4: "Section heading\n5.3 Scope of the invented rules\nThe first invented rule text stands here.\n",
    5: "Table of sizes\n6\n7\nThe second invented rule text stands after a table.\n5.3.2 Testing of invented parts\n"
    "The third invented rule text stands in a sub-clause.\n",
}


@pytest.mark.parametrize(
    ("quote", "above"),
    [
        ("The first invented rule text stands here", "5.3"),
        (
            "The second invented rule text stands after a table",
            "5.3",
        ),  # bare figures are no headings; the page before
        ("The third invented rule text stands in a sub-clause", "5.3.2"),
        ("words printed nowhere in the invented book", None),
    ],
)
def test_clause_above_reads_the_nearest_heading_before_the_words(quote, above):
    assert CP.clause_above(quote, BOOK) == above


@pytest.mark.parametrize(
    ("clause", "ok"),
    [
        ("5.3", True),
        ("Clause 5.3.2 (a)", True),
        ("5", True),
        ("5.4", False),
        ("6.1", False),
    ],
)
def test_the_same_branch_is_accepted_and_another_branch_is_not(clause, ok):
    assert CP.same_branch(CP.base(clause), "5.3.2") is ok
