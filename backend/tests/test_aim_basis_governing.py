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


#: A checklist built for the type: both books govern it (the build never marks; each run marks for its own paper).
GOV = {
    "books": [
        {"alias": "B01", "book": MINE, "why": L.WHY_GOVERNS, "required": True},
        {"alias": "B02", "book": THEIRS, "why": L.WHY_GOVERNS, "required": True},
    ],
    "items": [],
}


def _marked(aim_db, ident) -> set[str]:
    """The live path: the books the run's own mark (`mark_checklist`) takes out of the governing selection for this paper."""
    return {b["book"] for b in BO.mark_checklist(aim_db, _state(ident), GOV, LISTED)["books"] if b.get("other_owner")}  # fmt: skip


def test_another_owners_book_is_never_selected_as_governing(aim_db, both_govern):
    # the type's selection is the tables' (both govern); the run's mark takes the other owner's book out for this paper
    assert CL.wanted(aim_db, PAPER, CL.type_identity(IDENT), LISTED)["listed"] == {MINE: L.WHY_GOVERNS, THEIRS: L.WHY_GOVERNS}  # fmt: skip
    got = {b["book"]: b for b in BO.mark_checklist(aim_db, _state(), GOV, LISTED)["books"]}
    assert got[MINE] == GOV["books"][0]  # the paper's owner's book governs
    assert got[THEIRS]["other_owner"] and got[THEIRS]["required"] is False  # reference practice only, never required
    assert got[THEIRS]["why"] == BO.SEE_ALSO_WHY and L.WHY_GOVERNS not in got[THEIRS]["why"]


def test_the_type_build_marks_nothing_in_the_catalog_or_its_prompts(aim_db, both_govern):
    """Follow-up of #2198: the build is for the TYPE (no citation), so the catalog carries no mark and no note (the dead path is
    gone: nothing of a contract part is read for it)."""
    from app.aim_review import contract_reqs as CR

    def boom(*a, **k):
        raise AssertionError("the build read the contract parts")

    want = CL.wanted(aim_db, PAPER, CL.type_identity(IDENT), LISTED)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(CR, "ordered", boom)
        cat, _pool, required, _r = CL._catalog(aim_db, PAPER, CL.type_identity(IDENT), LISTED, want, lambda b: None)  # fmt: skip
    assert not any("other_owner" in c for c in cat) and set(required) == {MINE, THEIRS}
    assert "other_owner" not in CL.saved_book({**cat[0], "why": "w", "chosen_subjects": "all", "other_owner": True})  # fmt: skip


def test_a_paper_that_cites_the_other_owners_books_keeps_them_governing(
    aim_db, both_govern
):
    spec = {
        **IDENT,
        "cited": [*IDENT["cited"], {"name": "XW-MECH-012 rev 3", "page": 2}],
    }
    assert _marked(aim_db, spec) == set()


def test_switch_off_the_selection_is_as_before(aim_db, both_govern, monkeypatch):
    monkeypatch.setattr(settings, "aim_other_owner_books_enabled", False)
    assert BO.mark_checklist(aim_db, _state(), GOV, LISTED) is GOV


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


def test_switch_off_a_saved_marked_checklist_reads_as_on_main(
    aim_db, both_govern, monkeypatch
):
    """Reviewer B: a checklist saved while the switch was on carries `other_owner`; with the switch off every reader sees main's
    checklist (no mark), and the saved one is untouched."""
    monkeypatch.setattr(settings, "aim_other_owner_books_enabled", False)
    before = json.dumps(SAVED, sort_keys=True)
    got = BO.mark_checklist(aim_db, _state(), SAVED, LISTED)
    assert not any("other_owner" in b for b in got["books"])
    assert (
        got["books"][0] == SAVED["books"][0]
    )  # why and required as saved by the build
    assert json.dumps(SAVED, sort_keys=True) == before
    plain = {"books": [SAVED["books"][0]], "items": []}
    assert (
        BO.mark_checklist(aim_db, _state(), plain, LISTED) is plain
    )  # nothing marked: given back as it is


# ------------------------------------------------------------------ review of #2198: positive evidence only


PUBLIC_ONLY = {
    **IDENT,
    "cited": [{"name": "API 610", "page": 1}, {"name": "ISO 99101", "page": 1}],
}


def test_a_paper_citing_only_public_codes_keeps_every_company_book_governing(
    aim_db, both_govern
):
    """MUST 1: a public code is no evidence of the paper's owner; with no company family cited nothing is demoted (as on main)."""
    assert _marked(aim_db, PUBLIC_ONLY) == set()
    got = BO.mark_checklist(aim_db, _state(PUBLIC_ONLY), SAVED, LISTED)["books"]
    assert not any(b.get("other_owner") for b in got)
    assert BO.of_run(aim_db, SimpleNamespace(paper_id=PAPER, books=set(LISTED), reference_ids=set(),
                                             identity=PUBLIC_ONLY, cited=frozenset())) == []  # fmt: skip


@pytest.mark.parametrize(
    "spelling", ["ZQENG501", "ZQ.ENG.501", "ZQ ENG 501", "zq-eng-501", "ZQ-ENG-501"]
)
def test_one_family_in_every_spelling_of_the_citation(aim_db, both_govern, spelling):
    """Every spelling the library's own resolver reads as the held ZQ book is evidence: the paper's owner's book governs."""
    ident = {**IDENT, "cited": [{"name": spelling, "page": 1}, {"name": "API 610", "page": 1}]}  # fmt: skip
    assert _marked(aim_db, ident) == {THEIRS}


def test_a_run_together_number_of_no_held_family_is_no_evidence(aim_db, both_govern):
    assert BO._name_families("QQENG900", {"ZQ", "XW"}) == set()
    ident = {**IDENT, "cited": [{"name": "QQENG900", "page": 1}]}
    assert _marked(aim_db, ident) == set()


def _needs(aim_db, saved, ident=None):
    from app.aim_review import book_names as BN

    return BN.new_required(aim_db, PAPER, saved, {THEIRS: L.WHY_GOVERNS}, frozenset(), LISTED, "datasheet", lambda b: None, ident)  # fmt: skip


SAVED_REF = {"books": [{"alias": "B01", "book": MINE, "required": True},
                       {"alias": "B02", "book": THEIRS, "required": True, "other_owner": True}], "items": []}  # fmt: skip


def test_a_saved_checklist_holding_a_required_book_only_as_reference_practice_is_built_again(
    aim_db, both_govern, monkeypatch
):
    """SHOULD b: a checklist saved for an owner-ZQ paper holds XW only as reference practice; a paper whose own build would not mark
    XW requires it: build again. A paper whose build marks it the same way reuses it (no rebuild every run)."""
    from app.aim_review import book_names as BN

    typed = CL.type_identity(IDENT)
    monkeypatch.setattr(BN, "paper_cited", lambda conn, pid, within: frozenset())
    assert _needs(aim_db, SAVED_REF, typed) == [
        THEIRS
    ]  # nothing structured says ZQ here
    monkeypatch.setattr(
        BO, "other_owner_ids", lambda *a, **k: frozenset({THEIRS})
    )  # this paper's build marks XW too
    assert (
        _needs(aim_db, SAVED_REF, typed) == []
    )  # the paper cites the ZQ book: its build marks XW too
    assert _needs(aim_db, SAVED_REF, None) == []  # no type identity given: as before


def test_switch_off_a_saved_reference_book_is_held_as_on_main(
    aim_db, both_govern, monkeypatch
):
    from app.aim_review import book_names as BN

    monkeypatch.setattr(BN, "paper_cited", lambda conn, pid, within: frozenset())
    monkeypatch.setattr(settings, "aim_other_owner_books_enabled", False)
    assert _needs(aim_db, SAVED_REF, CL.type_identity(IDENT)) == []


def test_an_ai_named_text_only_book_never_forces_a_rebuild(aim_db, both_govern):
    """`book_names.as_chosen` saves an AI-named held book as a text-only line with required False: never "reference only"."""
    from app.aim_review import book_names as BN

    line = BN.as_chosen(aim_db, [THEIRS], [], "AI: needed; held")[0]
    assert line["required"] is False and "other_owner" not in line
    saved = {"books": [{"alias": "B01", "book": MINE, "required": True}, line], "items": []}  # fmt: skip
    assert _needs(aim_db, saved, CL.type_identity(IDENT)) == []


def test_the_saved_checklist_shape_is_as_before():
    line = {"alias": "B01", "book": THEIRS, "identifier": "XW-MECH-077", "committee": "", "why": "w",
            "chosen_subjects": "all", "required": False}  # fmt: skip
    assert CL.saved_book(line) == line


# ------------------------------------------------------------------ round 3 of #2198: structured evidence only


def _paper_text(monkeypatch, text):
    from app import agent_review_standards as ARS

    real = ARS.read_book
    page = SimpleNamespace(pages={1: text})
    monkeypatch.setattr(ARS, "read_book", lambda conn, d: page if d == PAPER else real(conn, d))  # fmt: skip


@pytest.mark.parametrize(
    "text",
    [
        "Pump PT-1001 per API 610.",
        "Relief valve PSV-9001 per API 610.",
        "Data sheet XW-DS-0001 rev 2 per API 610.",
        "Spec ZQENG123 and XWMECH999 per API 610.",
    ],
)
def test_a_tag_or_number_in_the_text_is_never_evidence(
    aim_db, both_govern, monkeypatch, text
):
    """Reviewer A's tables: tags, line and document numbers (and run-together numbers) in the TEXT with only public codes cited:
    nothing is demoted."""
    _paper_text(monkeypatch, text)
    got = BO.mark_checklist(aim_db, _state(PUBLIC_ONLY), SAVED, LISTED)["books"]
    assert not any(b.get("other_owner") for b in got)


def test_text_still_keeps_a_book_governing(aim_db, both_govern, monkeypatch):
    """The KEEP side: the paper cites ZQ (structured) and its text prints an XW number: XW stays governing."""
    _paper_text(monkeypatch, "Marking per XW MECH 012.")
    assert _marked(aim_db, IDENT) == set()


def test_a_name_with_leading_words_keeps_but_never_demotes(aim_db, both_govern):
    """KEEP side reads the family inside a name with leading words; a name the resolver does not answer is never evidence."""
    assert BO._name_families("Company spec ZQ-ENG-900") == {"ZQ"}
    ident = {**IDENT, "cited": [{"name": "Company spec ZQ-ENG-900", "page": 1}]}
    assert _marked(aim_db, ident) == set()


@pytest.mark.parametrize(
    "number", ["XW-DS-0001", "XW-PID-1001", "XW PT 1001", "ZQ-DS-0001", "ZQ PT 1001"]
)
def test_a_document_or_tag_number_in_s1_cited_is_never_evidence(
    aim_db, both_govern, number
):
    """Reviewer A, round 4: S1 names datasheet, drawing and tag numbers too. With the held XW book carrying a letter code
    (XW-MECH-077) and only API 610 besides, nothing is demoted."""
    ident = {**IDENT, "cited": [{"name": number, "page": 1}, {"name": "API 610", "page": 1}]}  # fmt: skip
    fams = BO.cited_families(aim_db, PAPER, ident, LISTED)
    assert fams.owner == frozenset()
    assert not any(b.get("other_owner") for b in BO.mark_checklist(aim_db, _state(ident), SAVED, LISTED)["books"])  # fmt: skip


def test_a_sibling_number_not_held_is_no_evidence(aim_db, both_govern):
    """Reviewer A SHOULD 1: ZQP-501 (not held) no longer counts for ZQ: nothing demoted."""
    fams = BO.cited_families(aim_db, PAPER, {"cited": [{"name": "ZQP-501"}]}, LISTED)
    assert fams.owner == frozenset()
    assert (
        BO.other_owner_ids(_by_id(aim_db), [MINE, THEIRS], frozenset(), fams)
        == frozenset()
    )


def test_evidence_is_only_a_resolved_book_never_a_family_name(aim_db, both_govern):
    by = _by_id(aim_db)
    assert (
        BO.other_owner_ids(by, [MINE, THEIRS], frozenset(), frozenset({"ZQ"}))
        == frozenset()
    )  # a bare family: keep only
    assert BO.other_owner_ids(
        by, [MINE, THEIRS], frozenset(), BO.Cited({"ZQ"}, {"ZQ"})
    ) == {THEIRS}
    assert (
        BO.other_owner_ids(by, [MINE, THEIRS], {MINE}, frozenset()) == frozenset()
    )  # a book cited by id only keeps (the text path may read it inside a longer code)


def test_a_contract_part_not_read_marks_nothing(aim_db, both_govern, monkeypatch):
    from app.aim_review import contract_reqs as CR

    def boom(*a, **k):
        raise RuntimeError("x")

    from app.aim_review import book_names as BN

    monkeypatch.setattr(CR, "ordered", boom)
    # SHOULD 2: other evidence stands (S1 names the held ZQ book, the paper prints it alone too): a fault still marks nothing
    monkeypatch.setattr(BN, "paper_cited", lambda conn, pid, within: frozenset({MINE}) & within)  # fmt: skip
    _paper_text(monkeypatch, "Design per ZQ-ENG-501.")
    got = BO.mark_checklist(aim_db, _state(), SAVED, LISTED)["books"]
    assert not any(b.get("other_owner") for b in got)
    assert BO.of_run(aim_db, SimpleNamespace(paper_id=PAPER, books=set(LISTED), reference_ids=set(), identity=IDENT,
                                             cited=frozenset())) == []  # fmt: skip


def test_the_type_identity_demotes_nothing_in_wanted(aim_db, both_govern, monkeypatch):
    """`wanted` (the build and the reuse path, with the type identity) never demotes: `mark_checklist` alone decides."""
    from app.aim_review import book_names as BN

    monkeypatch.setattr(BN, "paper_cited", lambda conn, pid, within: frozenset({MINE}) & within)  # fmt: skip
    # evidence stands (as if read): only `wanted` must not use it with a type identity
    monkeypatch.setattr(BO, "catalog_families", lambda *a, **k: BO.Cited({"ZQ"}, {"ZQ"}))  # fmt: skip
    for ident in (CL.type_identity(IDENT), IDENT):  # even given the paper's citations
        want = CL.wanted(aim_db, PAPER, ident, LISTED)
        assert "reference" not in want and THEIRS in want["listed"]


def test_mark_checklist_reads_the_papers_stored_citations(
    aim_db, both_govern, monkeypatch
):
    from app.aim_review import book_names as BN

    monkeypatch.setattr(BN, "paper_cited", lambda conn, pid, within: frozenset({THEIRS}) & within)  # fmt: skip
    got = {
        b["alias"]: b
        for b in BO.mark_checklist(aim_db, _state(), SAVED, LISTED)["books"]
    }
    assert (
        "other_owner" not in got["B01"]
    )  # THEIRS: cited by the paper's stored citations (state.cited is empty)


def test_the_plan_reason_of_a_demoted_book_never_says_governs():
    from app import review_leaving as RL

    marked = RL.book_why({"why": RL.WHY_GOVERNS, "other_owner": True})
    assert "not governing for this paper" in marked and RL.WHY_GOVERNS not in marked
    assert RL.book_why({"why": RL.WHY_GOVERNS}) == RL.WHY_GOVERNS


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


# ------------------------------------------------------------------ round 5 of #2198: a held number inside a longer code


ISO_ONLY = {**IDENT, "cited": [{"name": "ISO 99101", "page": 1}]}


def _nothing_demoted(aim_db, ident):
    assert BO.cited_families(aim_db, PAPER, ident, LISTED).owner == frozenset()
    got = BO.mark_checklist(aim_db, _state(ident), SAVED, LISTED)["books"]
    assert not any(b.get("other_owner") for b in got)


def test_a_held_number_inside_a_tag_in_the_text_is_no_evidence(
    aim_db, both_govern, monkeypatch
):
    """Reviewer A, round 5: a held company book PV-1234 and the tag "Instrument tag 90-PV-1234" in the text: nothing demoted."""
    from tests.test_aim_method_helpers import _doc

    with aim_db:
        _doc(aim_db, "doc_pvbook001", "PV-1234.pdf", OWN, {1: "p\n"})
    _paper_text(monkeypatch, "Instrument tag 90-PV-1234, design per ISO 99101.")
    _nothing_demoted(aim_db, ISO_ONLY)


def test_a_held_number_inside_a_line_number_in_the_text_is_no_evidence(
    aim_db, both_govern, monkeypatch
):
    _paper_text(monkeypatch, "Line 100-ZQ-ENG-501-0001-A1, design per ISO 99101.")
    _nothing_demoted(aim_db, ISO_ONLY)


def test_a_held_number_at_the_start_of_an_s1_document_number_is_no_evidence(
    aim_db, both_govern
):
    _nothing_demoted(aim_db, {**IDENT, "cited": [{"name": "ZQ-ENG-501-DS-0001", "page": 1}, {"name": "ISO 99101", "page": 1}]})  # fmt: skip


@pytest.mark.parametrize(
    "text",
    [
        "Design per ZQ-ENG-501.",
        "Design per ZQ-ENG-501-2019 and ISO 99101.",
        "(ZQ ENG 501)",
    ],
)
def test_a_held_number_standing_alone_in_the_text_is_no_evidence_either(
    aim_db, both_govern, monkeypatch, text
):
    """Round 7: page text is never evidence, even the held number standing alone (S1 reads the paper's citations)."""
    _paper_text(monkeypatch, text)
    _nothing_demoted(aim_db, ISO_ONLY)


# ------------------------------------------------------------------ round 6 of #2198: whole-token equality


ROUND6_TEXT = [
    "Line 100_ZQ_ENG_501_0001_A1, design per ISO 99101.",
    "Line 100.ZQ.ENG.501.0001, design per ISO 99101.",
    "Ref dwg 100/ZQ-ENG-501/0001, design per ISO 99101.",
    "Doc ZQ-ENG-501-0001-A1, design per ISO 99101.",
    "Doc ZQ-ENG-501_DS_0001, design per ISO 99101.",
    "Line 100 ZQ ENG 501 0001 A1, design per ISO 99101.",
    "Doc ZQ-ENG-501-\n0002, design per ISO 99101.",  # never joined across a line break
    "Per ZQ - - ENG 501, design per ISO 99101.",  # reviewer A's P5 pin
    "Per ZQ-ENG-501-1, ZQ-ENG-501-01, ZQ-ENG-501-REV2 and ZQ-ENG-501 R1.",  # part / revision forms: the safe side
]
ROUND6_NAMES = [
    "ZQ-ENG-501-0001",
    "ZQ-ENG-501_DS_0001",
    "ZQ-ENG-501/DS-0001",
    "ZQ-ENG-501-0001-A1",
    "ZQ-ENG-501 Part 2",
    "ZQ - - ENG 501",
    "ZQ-ENG-501-2015",  # "-YYYY" is ambiguous with a serial: not an edition
    "ZQ-ENG-501, 0001",
    "XW-MECH-077-2015",
    "XW-MECH-077, 0001",
]


@pytest.mark.parametrize("text", ROUND6_TEXT)
def test_a_held_number_joined_into_a_longer_code_in_the_text_is_no_evidence(
    aim_db, both_govern, monkeypatch, text
):
    _paper_text(monkeypatch, text)
    _nothing_demoted(aim_db, ISO_ONLY)


@pytest.mark.parametrize("name", ROUND6_NAMES)
def test_an_s1_name_that_is_not_the_held_number_is_no_evidence(
    aim_db, both_govern, name
):
    _nothing_demoted(aim_db, {**IDENT, "cited": [{"name": name, "page": 1}, {"name": "ISO 99101", "page": 1}]})  # fmt: skip


@pytest.mark.parametrize(
    "text",
    [
        "Design per ZQ-ENG-501.",
        "Marking (ZQ-ENG-501) applies.",
        "ZQ ENG 501, clause 4",
        "Design per ZQ-ENG-501:2019 and ISO 99101.",
        "Design per ZQ-ENG-501-2019.",
        "design per zq-eng-501 here",
        "Design per ZQ\N{EN DASH}ENG\N{EN DASH}501; ISO 99101",
        "Design per ZQENG501 and ZQ.ENG.501",
    ],
)
def test_the_held_number_as_a_whole_token_in_the_text_is_no_evidence_either(
    aim_db, both_govern, monkeypatch, text
):
    _paper_text(monkeypatch, text)
    _nothing_demoted(aim_db, ISO_ONLY)


@pytest.mark.parametrize(
    "name",
    [
        "ZQ-ENG-501",
        "Company spec ZQ-ENG-501",
        "per zq eng 501",
        "ZQ-ENG-501:2019",
        "ZQ-ENG-501 2019",
        "ZQ-ENG-501 (2019)",
        "ZQ\N{EN DASH}ENG\N{EN DASH}501",
    ],
)
def test_an_s1_name_that_is_the_held_number_is_evidence(aim_db, both_govern, name):
    ident = {**IDENT, "cited": [{"name": name, "page": 1}]}
    assert BO.cited_families(aim_db, PAPER, ident, LISTED).owner == {"ZQ"}


# ------------------------------------------------------------------ round 7 of #2198: S1 names only


PUNCTUATION_TEXT = [
    "see XW-MECH-077, 0001",
    "XW-MECH-077;0001",
    "XW-MECH-077 / 0001",
    "XW-MECH-077 - 0001",
    "XW-MECH-077 & 0001",
    "0001,XW-MECH-077",
    "1  XW-MECH-077",
    "2. XW-MECH-077",
    "[2] XW-MECH-077",
    "Design per ZQ-ENG-501 and XW-MECH-077.",
]


@pytest.mark.parametrize("text", PUNCTUATION_TEXT)
def test_page_text_is_never_owner_evidence(aim_db, both_govern, monkeypatch, text):
    """Reviewer A's punctuation list and numbered reference lines: page text only keeps, so nothing is demoted."""
    _paper_text(monkeypatch, text)
    _nothing_demoted(aim_db, ISO_ONLY)


def test_a_contract_only_citation_demotes_nothing(aim_db, both_govern, monkeypatch):
    """A held ZQ number standing alone in a contract part (and in its stored citations) is no evidence: nothing is demoted."""
    from app import agent_review_standards as ARS
    from app.aim_review import contract_reqs as CR

    real = ARS.read_book
    part = SimpleNamespace(
        pages={1: "The vendor shall follow ZQ-ENG-501.\nZQ-ENG-501\n"}
    )
    monkeypatch.setattr(CR, "ordered", lambda conn, pid, allowed, etype: ([("doc_contract", "x")], 0))  # fmt: skip
    monkeypatch.setattr(ARS, "read_book", lambda conn, d: part if d == "doc_contract" else real(conn, d))  # fmt: skip
    assert any(e and e["id"] == MINE for e, _n in L.cited_rule_books(aim_db, "doc_contract"))  # fmt: skip
    _nothing_demoted(aim_db, ISO_ONLY)
