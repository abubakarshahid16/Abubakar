# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""Two faults found on the live app after the focused review was tuned (8 Dec 2026). Invented owners, books and words only.

1. BASIS: another owner's company standard (`book_owner`) was still selected as GOVERNING the equipment type, and a SAVED checklist
   (shared by every paper of its type) carried no mark for this paper, so the writer was told the book "governs" and lines rested on
   it unflagged. Now it is never governing: not required by the type's selection, offered as reference practice, and every run marks
   its checklist's books for its own paper; a paper that cites the other owner's books keeps them governing.
2. COVERAGE: the checking engineer's sweep was recorded in the run, but the screen and the team file counted only the judge's
   always-items, so every focused run said 0. Now they read the sweep ("N of M reported"); a sweep that reports nothing is a failed
   step with plain words."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app import aim_review_view as AV
from app.aim_review import book_owner as BO
from app.aim_review import checklist as CL
from app.aim_review import engine as E
from app.aim_review import faults
from app.aim_review import focused as FOC
from app.aim_review import focused_basis as FB
from app.aim_review import focused_prompts as FP
from app.aim_review import library as L
from app.aim_review.prompts import ANSWER_KEYS, parse_json
from app.config import settings
from tests.test_aim_book_owner import IDENT, MINE, THEIRS, _by_id, _their_book
from tests.test_aim_book_owner import aim_db as aim_db
from tests.test_aim_focused_review import (  # noqa: F401
    BOOK_B,
    Q_PRESSURE,
    _c,
    _run,
    focused,
)
from tests.test_aim_method_candidates import OWN, _company_book
from tests.test_aim_method_helpers import PAPER

LISTED = frozenset({MINE, THEIRS})


@pytest.fixture
def both_govern(aim_db, monkeypatch):
    """The paper's owner's book (family ZQ) and another owner's book (family XW) both govern the type in the app's table."""
    _company_book(aim_db, OWN)
    _their_book(aim_db)
    by = _by_id(aim_db)
    monkeypatch.setattr(
        L,
        "governing_books",
        lambda lib, etype: [(by[MINE], "ZQ-ENG-501"), (by[THEIRS], "XW-MECH-077")],
    )
    monkeypatch.setattr(L, "method_books", lambda lib, kind: [])
    return by


# ------------------------------------------------------------------ 1. the governing selection


def test_another_owners_book_is_never_selected_as_governing(aim_db, both_govern):
    want = CL.wanted(aim_db, PAPER, IDENT, LISTED)
    assert want["listed"] == {MINE: L.WHY_GOVERNS}  # the paper's owner's book governs
    assert want["reference"] == [THEIRS]  # the other owner's: reference practice only


def test_it_is_offered_in_the_catalog_as_reference_practice_never_required(
    aim_db, both_govern
):
    want = CL.wanted(aim_db, PAPER, IDENT, LISTED)
    cat, _pool, required, _r = CL._catalog(
        aim_db, PAPER, IDENT, LISTED, want, lambda b: None
    )
    by = {c["book"]: c for c in cat}
    assert THEIRS in by and by[THEIRS].get("other_owner") and not by[THEIRS]["required"]
    assert THEIRS not in required and required.get(MINE) == L.WHY_GOVERNS


def test_a_paper_that_cites_the_other_owners_books_keeps_them_governing(
    aim_db, both_govern
):
    spec = {
        **IDENT,
        "cited": [*IDENT["cited"], {"name": "XW-MECH-012 rev 3", "page": 2}],
    }
    want = CL.wanted(aim_db, PAPER, spec, LISTED)
    assert (
        want["listed"] == {MINE: L.WHY_GOVERNS, THEIRS: L.WHY_GOVERNS}
        and want["reference"] == []
    )


def test_switch_off_the_selection_is_as_before(aim_db, both_govern, monkeypatch):
    monkeypatch.setattr(settings, "aim_other_owner_books_enabled", False)
    want = CL.wanted(aim_db, PAPER, IDENT, LISTED)
    assert (
        want["listed"] == {MINE: L.WHY_GOVERNS, THEIRS: L.WHY_GOVERNS}
        and want["reference"] == []
    )


def _state(ident=IDENT):
    from types import SimpleNamespace

    return SimpleNamespace(paper_id=PAPER, identity=ident, cited=frozenset())


SAVED = {
    "books": [
        {
            "alias": "B01",
            "book": THEIRS,
            "why": "Governs the item's sizing",
        },  # saved for another paper: no mark, "governs"
        {
            "alias": "B02",
            "book": MINE,
            "why": "own",
            "other_owner": True,
        },  # a stale mark saved for another paper
    ],
    "items": [],
}


def test_a_saved_checklist_is_marked_again_for_this_paper(aim_db, both_govern):
    before = json.dumps(SAVED, sort_keys=True)
    got = {
        b["alias"]: b
        for b in BO.mark_checklist(aim_db, _state(), SAVED, LISTED)["books"]
    }
    assert (
        got["B01"]["other_owner"]
        and got["B01"]["why"] == BO.SEE_ALSO_WHY
        and "Governs" not in got["B01"]["why"]
    )
    assert "other_owner" not in got["B02"] and got["B02"]["why"] == "own"
    assert (
        json.dumps(SAVED, sort_keys=True) == before
    )  # the saved checklist (and its sha) untouched
    cites = {
        **IDENT,
        "cited": [{"name": "XW-MECH-012", "page": 1}],
    }  # the spec case: the paper calls up the other family
    spec = {
        b["alias"]: b
        for b in BO.mark_checklist(aim_db, _state(cites), SAVED, LISTED)["books"]
    }
    assert (
        "other_owner" not in spec["B01"]
        and spec["B01"]["why"] == SAVED["books"][0]["why"]
    )


def test_switch_off_the_checklist_is_given_back_as_it_is(
    aim_db, both_govern, monkeypatch
):
    monkeypatch.setattr(settings, "aim_other_owner_books_enabled", False)
    assert BO.mark_checklist(aim_db, _state(), SAVED, LISTED) is SAVED


# ------------------------------------------------------------------ review of #2198: positive evidence only


PUBLIC_ONLY = {
    **IDENT,
    "cited": [{"name": "API 610", "page": 1}, {"name": "ISO 99101", "page": 1}],
}


def test_a_paper_citing_only_public_codes_keeps_every_company_book_governing(
    aim_db, both_govern
):
    """MUST 1: a public code is no evidence of the paper's owner; with no company family cited nothing is demoted (as on main)."""
    want = CL.wanted(aim_db, PAPER, PUBLIC_ONLY, LISTED)
    assert want["listed"] == {MINE: L.WHY_GOVERNS, THEIRS: L.WHY_GOVERNS}
    assert want["reference"] == []
    got = BO.mark_checklist(aim_db, _state(PUBLIC_ONLY), SAVED, LISTED)["books"]
    assert not any(b.get("other_owner") for b in got)
    assert BO.of_run(aim_db, SimpleNamespace(paper_id=PAPER, books=set(LISTED), reference_ids=set(),
                                             identity=PUBLIC_ONLY, cited=frozenset())) == []  # fmt: skip


@pytest.mark.parametrize(
    "spelling", ["ZQENG900", "ZQ.ENG.900", "ZQ ENG 900", "zq-eng-900", "ZQ-ENG-900"]
)
def test_one_family_in_every_spelling_of_the_citation(aim_db, both_govern, spelling):
    """MUST 1: "ZQENG900", "ZQ.ENG.900" and "ZQ ENG 900" are the same family: the paper's owner's book governs, the other is demoted."""
    assert BO._name_family(spelling, {"ZQ", "XW"}) == "ZQ"
    ident = {**IDENT, "cited": [{"name": spelling, "page": 1}, {"name": "API 610", "page": 1}]}  # fmt: skip
    want = CL.wanted(aim_db, PAPER, ident, LISTED)
    assert want["listed"] == {MINE: L.WHY_GOVERNS} and want["reference"] == [THEIRS]


def test_a_run_together_number_of_no_held_family_is_no_evidence(aim_db, both_govern):
    assert BO._name_family("QQENG900", {"ZQ", "XW"}) is None
    ident = {**IDENT, "cited": [{"name": "QQENG900", "page": 1}]}
    assert CL.wanted(aim_db, PAPER, ident, LISTED)["reference"] == []


def test_a_saved_checklist_holding_a_required_book_only_as_reference_practice_is_built_again(
    aim_db, both_govern
):
    """SHOULD b: a checklist saved for an owner-ZQ paper holds XW only as reference practice; an XW paper requires XW: build again."""
    from app.aim_review import book_names as BN

    saved = {"books": [{"alias": "B01", "book": MINE, "required": True},
                       {"alias": "B02", "book": THEIRS, "required": False}], "items": []}  # fmt: skip

    def needs(saved_):
        return BN.new_required(aim_db, PAPER, saved_, {THEIRS: L.WHY_GOVERNS}, frozenset(), LISTED, "datasheet", lambda b: None)  # fmt: skip

    assert needs(saved) == [THEIRS]
    marked = {**saved, "books": [saved["books"][0], {"alias": "B02", "book": THEIRS, "other_owner": True}]}  # fmt: skip
    assert needs(marked) == [THEIRS]
    full = {**saved, "books": [saved["books"][0], {"alias": "B02", "book": THEIRS, "required": True}]}  # fmt: skip
    assert needs(full) == []  # governing there too: reused
    older = {**saved, "books": [saved["books"][0], {"alias": "B02", "book": THEIRS}]}  # fmt: skip
    assert needs(older) == []  # an older checklist without the field: as before


def test_g1_library_facts_never_call_a_demoted_book_governing(aim_db, both_govern):
    from app.aim_review import always

    facts, _named = always._library_facts(aim_db, IDENT, LISTED, {1: ""}, {THEIRS})
    gov = next(x for x in facts.splitlines() if "governing table" in x)
    see = next(x for x in facts.splitlines() if "reference practice only" in x)
    assert "XW-MECH-077" not in gov and "XW-MECH-077" in see and "ZQ-ENG-501" in gov
    plain, _n = always._library_facts(aim_db, IDENT, LISTED, {1: ""})
    assert "reference practice only" not in plain and "XW-MECH-077" in plain


def test_the_writer_and_checker_are_told_see_also_and_the_run_records_it(
    aim_db, focused, monkeypatch
):
    """The engine marks the checklist it judges with (a reused one too): the writer's and checker's book list says "see also",
    never the saved "governs", and the run's book reasons say the same."""
    monkeypatch.setattr(BO, "catalog_families", lambda *a, **k: frozenset({"ZZ"}))
    monkeypatch.setattr(
        BO,
        "other_owner_ids",
        lambda by, ids, cited=(), fams=None: frozenset(i for i in ids if i == BOOK_B),
    )
    r, model = _run(aim_db)
    for step in (FOC.STEP_WRITE, FOC.STEP_CHECK):
        (call,) = [c for c in model.asked if c["step"] == step]
        assert BO.SEE_ALSO_WHY in call["prompt"]
    assert r.book_why.get(BOOK_B) == BO.SEE_ALSO_WHY and BOOK_B in r.other_owner_books


# ------------------------------------------------------------------ 2. the checking engineer's sweep on the screen


def _live(answer: dict):
    """The checker's answer as the connected app gives it: text with the JSON in a fenced block, read by the host's own parser."""
    text = "Here is the check.\n```json\n" + json.dumps(answer) + "\n```"

    def given(step, _cached, _prompt):
        return parse_json(text, ANSWER_KEYS.get(step))

    return given


def _model(check):
    return E.FakeModel(kind="datasheet", subject_key="test_item",
                       answers={FOC.STEP_WRITE: {"comments": [_c("must fix", "The pressure.", 1, Q_PRESSURE)]}, FOC.STEP_CHECK: check})  # fmt: skip


def _shown(r):
    run = {"calls_json": json.dumps(r.calls), "checklist_key": None}
    return AV._checklist(None, run, []), AV.steps_not_applied(r.calls)


def test_a_full_sweep_in_the_live_answer_shape_is_counted(aim_db, focused):
    cover = [
        {"check": k, "status": "covered", "by": "W001"} for k, _w in FP.GENERIC_CHECKS
    ]
    r, _m = _run(aim_db, _model(_live({"add": [], "challenge": [], "coverage": cover})))
    ck, failed = _shown(r)
    n = len(FP.GENERIC_CHECKS)
    assert (ck["always_items"], ck["always_of"]) == (n, n)
    assert not [f for f in failed if f["step"] == FB.COVERAGE_STEP]


def test_a_checker_that_reports_nothing_is_a_failed_step_and_says_zero(aim_db, focused):
    r, _m = _run(aim_db, _model(_live({"add": [], "challenge": []})))
    ck, failed = _shown(r)
    assert (ck["always_items"], ck["always_of"]) == (0, len(FP.GENERIC_CHECKS))
    (row,) = [f for f in failed if f["step"] == FB.COVERAGE_STEP]
    assert row["sentence"].startswith(
        "The checking engineer did not report every general check"
    )


def test_a_partial_sweep_counts_only_the_checks_reported():
    calls = [{"step": FB.COVERAGE_STEP, "model": "code", "ok": True, "note": "K1 added; K2 covered by W003; K4 not applicable"},
             {"step": FB.COVERAGE_STEP, "ok": False, "code": "checking engineer's sweep not applied: 6 generic checks"}]  # fmt: skip
    assert FB.reported(calls) == {
        "always_items": 3,
        "always_of": len(FP.GENERIC_CHECKS),
    }
    assert (
        FB.reported([{"step": "aim_judge", "ok": True}]) is None
    )  # a judge run: the always-items count as before
    assert faults.NOT_APPLIED_WORDS[FB.COVERAGE_STEP]


def test_a_judge_run_keeps_its_always_items_count():
    run = {
        "calls_json": json.dumps([{"step": "aim_judge", "ok": True}]),
        "checklist_key": None,
    }
    ck = AV._checklist(None, run, [{"item_id": "A01"}])
    assert "always_of" not in ck


def test_the_team_file_says_n_of_m():
    from openpyxl import Workbook

    from app import aim_review_sheet as SH

    def facts(ck):
        ws = Workbook().active
        SH._how(ws, {"checklist": {"key": None, "items": None, "reused": None, "built_from": None, **ck}, "run_id": "r",
                     "created_at": None, "finished_at": None, "calls": []})  # fmt: skip
        return {
            r[0].value: r[1].value
            for r in ws.iter_rows(min_row=4, max_col=2)
            if r[0].value
        }

    label = "Items every review checks besides the checklist"
    assert (
        facts({"always_items": 7, "always_of": 9})[label]
        == "7 of 9 reported by the checking engineer"
    )
    assert (
        facts({"always_items": 0, "always_of": 9})[label]
        == "0 of 9 reported by the checking engineer"
    )
    assert facts({"always_items": 3})[label] == 3  # a judge run: as before
