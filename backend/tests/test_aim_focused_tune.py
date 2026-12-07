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


# ------------------------------------------------------------------ c. the clause only from the rule record


def test_a_cited_clause_the_rule_record_does_not_hold_is_not_shown(
    aim_db, focused, monkeypatch
):
    real = FOC.material

    def relabelled(*a, **k):
        m = real(*a, **k)
        m["items"]["C001"]["clause"] = (
            "4.2"  # the checklist's label; the rule record stores 4.1 for these words
        )
        return m

    monkeypatch.setattr(FOC, "material", relabelled)
    writer = [_c("must fix", "Pressure.", 1, Q_PRESSURE, basis={"type": "held rule", "rule": "C001"}),
              _c("must fix", "Temperature.", 1, Q_PRESSURE, basis={"type": "held rule", "rule": "C002"})]  # fmt: skip
    r, _m = _run(aim_db, _scripted(writer, NO_CHALLENGE))
    w1, w2 = _ai(r)
    assert w1["clause"] == "" and CP.NOT_CONFIRMED in w1["code_note"]
    assert w1["book_document_id"] == BOOK_A and w1["comment"].startswith(
        "Pressure."
    )  # the finding stays
    for w in (w1, w2):  # the note is the team's: never in the finding's own words
        assert CP.NOT_CONFIRMED not in w["comment"]
    assert (
        w2["clause"] == "4.2" and CP.NOT_CONFIRMED not in w2["code_note"]
    )  # the record confirms it


def test_a_book_only_basis_never_shows_a_clause(aim_db, focused):
    for clause in (
        "88.8",
        "4.1",
    ):  # one the book does not print, one it prints: no rule words, no record, hidden
        writer = [
            _c(
                "must fix",
                "Against a clause.",
                1,
                Q_PRESSURE,
                basis={"type": "held rule", "book": "B01", "clause": clause},
            )
        ]
        r, _m = _run(
            aim_db, _scripted(writer, NO_CHALLENGE), run_id=f"run_foc_{clause}"
        )
        (w,) = _ai(r)
        assert w["clause"] == "" and CP.NOT_CONFIRMED in w["code_note"]


_RULE = "the invented hold time shall be one hour for every lined vessel"


@pytest.fixture
def store():
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE standard_requirements (id TEXT, standard_document_id TEXT, clause TEXT, page INTEGER,"
                 " requirement_text TEXT, source_text TEXT, superseded_at TEXT)")  # fmt: skip
    return conn


def _put(conn, clause, text=_RULE, book="bk1", gone=None):
    conn.execute(
        "INSERT INTO standard_requirements VALUES ('r', ?, ?, 1, ?, ?, ?)",
        (book, clause, text, text, gone),
    )


def _line(clause, quote=_RULE, conn=None, book="bk1"):
    line = {"book_document_id": book, "clause": clause, "code": ""}
    return line, CP.check(line, quote, conn)


@pytest.mark.parametrize(
    "page",
    [  # every reviewer layout of rounds 1 to 3: a printed number above the words shows nothing, the record decides
        "7.3 Pressure test\n1.5 times the design pressure, " + _RULE,
        "8.1 Wall thickness\n3.2 mm plus allowance; " + _RULE,
        "12.4 Flanges\nAnnex A\nA.3 Bolting\n" + _RULE,
        "5.4 Marking\n6 Testing\n" + _RULE,
        "5.1 General\nthe invented hold time shall be\n5.2 Tests\n" + _RULE,
        "5.3.1 Alpha\nfoo\n5.3.2 If the vessel is lined, " + _RULE,
        "5.3.1 Alpha\nfoo\n5.3.2 (a) " + _RULE,
        "5.2 Alpha\nfoo\n5.3\nPressure Testing\n" + _RULE,
        "7.3 Testing\nas required by\n5.2 of this standard, " + _RULE,
        "\u2022 4.2 Alpha\r\f\u2028\u00a05.3 Testing " + _RULE,
        "4.2 Alpha foo. 5.3 Testing " + _RULE,
    ],
)
def test_no_page_layout_shows_a_clause_the_record_does_not_confirm(store, page):
    _put(store, "5.3.2")
    for wrong in (
        "4.2",
        "5.1",
        "5.2",
        "1.5",
        "7.3",
        "8.1",
        "12.4",
        "5.3.1",
        "A.3",
        "6",
    ):
        line, ok = _line(wrong, conn=store)
        assert not ok and line["clause"] == "" and CP.NOT_CONFIRMED in line["code"]
    assert "page" not in CP.check.__code__.co_varnames  # page text is never an input


def test_a_rule_record_match_shows_the_clause_and_its_branch(store):
    _put(store, "Clause 5.3.2")
    for good in ("5.3.2", "Clause 5.3.2 (a)", "5.3", "5"):
        line, ok = _line(good, conn=store)
        assert ok and line["clause"] == good and line["code"] == ""


@pytest.mark.parametrize(
    ("rows", "quote"),
    [
        ([("",)], _RULE),  # a stored rule with no clause
        ([(None,)], _RULE),
        ([("5.3.2",), ("6.1",)], _RULE),  # the words stand in rows of two clauses
        ([("6.1",), ("5.3.2",)], _RULE),  # the same, the other order (never the first row alone)
        (
            [("5.3.2", "other invented words of another rule entirely")],
            _RULE,
        ),  # no row holds the words
        ([("5.3.2", _RULE, "otherbook")], _RULE),  # a row of another book
        ([("5.3.2", _RULE, "bk1", "2026-01-01")], _RULE),  # a superseded row
        ([("5.3.2",)], "the invented hold time shall be two hours"),  # the words differ
        ([("5.3.2",)], ""),  # no rule words: a book-only basis
        (
            [
                (
                    "5.3.2",
                    "the invented hold time, shall be one hour",
                )
            ],
            "the invented hold time shall be one hour",
        ),
    ],
)
def test_no_single_confirming_record_hides_the_clause(store, rows, quote):
    for row in rows:
        _put(store, *row)
    line, ok = _line("5.3.2", quote=quote, conn=store)
    assert not ok and line["clause"] == "" and CP.NOT_CONFIRMED in line["code"]


def test_no_rule_store_hides_the_clause():
    import sqlite3

    line, ok = _line("5.3.2", conn=sqlite3.connect(":memory:"))
    assert not ok and line["clause"] == ""
    line, ok = _line("5.3.2", conn=None)
    assert not ok and line["clause"] == ""


@pytest.mark.parametrize(
    ("a", "b"), [("5.1", "5.10"), ("5.1.2", "5.12"), ("5.1", "5.12"), ("A.1", "A.10")]
)
def test_a_number_prefix_is_never_the_same_branch(store, a, b):
    assert not CP.same_branch(a, b) and not CP.same_branch(b, a)
    _put(store, b)
    assert not _line(a, conn=store)[1]


@pytest.mark.parametrize(
    ("basis", "target"),
    [
        ({"type": "held rule", "rule": "C003"}, "Z999"),  # a rule not held
        ({"type": "held rule", "book": "B02", "clause": "7.3"}, "C003"),  # a HELD rule of the reference-practice book
    ],
)
def test_a_re_base_onto_a_rule_that_is_not_governing_is_never_applied(
    aim_db, focused, b_is_reference, basis, target
):
    writer = [_c("must fix", "The grade is missing.", 2, Q_MATERIAL, basis=basis)]
    resolve = {
        "decisions": [
            {"n": 1, "decision": "accept", "reason": "ok", "basis": {"rule": target}}
        ]
    }
    r, _m = _run(aim_db, _scripted(writer, NO_CHALLENGE, resolve))
    (w,) = _ai(r)
    assert (
        w["book_document_id"] == BOOK_B
        and f"{FB.REFERENCE_ONLY} ({FB.ON_MUST_FIX})" in w["code_note"]
    )
    assert FB.REBASED not in w["code_note"]


@pytest.mark.parametrize("decision", ["reject", "keep", "", None])
def test_a_re_base_that_is_not_accepted_is_never_applied(
    aim_db, focused, b_is_reference, decision
):
    writer = [
        _c(
            "must fix",
            "The grade is missing.",
            2,
            Q_MATERIAL,
            basis={"type": "held rule", "rule": "C003"},
        )
    ]
    resolve = {
        "decisions": [
            {"n": 1, "decision": decision, "reason": "no", "basis": {"rule": "C001"}}
        ]
    }
    r, _m = _run(aim_db, _scripted(writer, NO_CHALLENGE, resolve))
    (w,) = _ai(r)
    assert (
        w["book_document_id"] == BOOK_B
        and FB.REFERENCE_ONLY in w["code_note"]
        and FB.REBASED not in w["code_note"]
    )


def test_the_coverage_record_is_never_counted_as_a_call_on_the_screen():
    """The run's coverage row (model "code") is kept in the run record; the screen's per-step call count skips it."""
    from pathlib import Path

    from app import aim_review_local_view as LV

    screen = (
        Path(__file__).resolve().parents[2]
        / "frontend/src/components/review/general/HowReviewMade.tsx"
    )
    assert f'NOT_A_CALL = new Set(["{FB.COVERAGE_STEP}"])' in screen.read_text(
        encoding="utf-8"
    )
    run = {"calls_json": f'[{{"step": "{FB.COVERAGE_STEP}", "model": "code"}}]'}
    assert LV.by_step(run)["steps"] == {}


@pytest.mark.parametrize(
    ("stored", "cited", "ok"),
    [
        (
            "5.3",
            "5.3.2",
            False,
        ),  # a cited sub-clause of the stored parent section: the words may stand in 5.3.1
        ("5.3", "5.3", True),
        ("5.3.2", "5.3", True),  # the cited parent of the stored clause
        ("A.3", "Annex A", True),
        ("A", "A.3", False),
        ("Annex A", "A.3", False),
        ("5.10", "5.1", False),
    ],
)
def test_only_the_stored_clause_or_a_parent_of_it_shows(store, stored, cited, ok):
    _put(store, stored)
    line, shown = _line(cited, conn=store)
    assert shown is ok and (line["clause"] == cited) is ok


def test_the_rule_words_match_whole_words_only(store):
    _put(store, "5.3.2", "a wall of 15 mm thick min for the invented shell")
    assert not _line(
        "5.3.2", quote="5 mm thick min for the invented shell", conn=store
    )[1]
    assert _line("5.3.2", quote="15 mm thick min for the invented shell", conn=store)[1]


def test_the_rule_words_match_word_for_word_even_on_the_local_model(store, monkeypatch):
    from app.aim_review import budget

    monkeypatch.setattr(budget, "is_local", lambda: True)
    _put(store, "5.3.2", "the invented hold time, shall be one hour")
    assert not _line(
        "5.3.2", quote="the invented hold time shall be one hour", conn=store
    )[1]
