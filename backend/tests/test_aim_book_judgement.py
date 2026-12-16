"""DOES A HELD COMPANY STANDARD GOVERN THIS PAPER? (`aim_review.book_judgement`, 8 Dec 2026). The AI judges in S1's own request, code
verifies the quote on the paper and that the book is held; the marks only add to `book_owner`'s code marks, per run, never saved with
the type's checklist. Invented owners ("ZQ" the paper's, "XW" another's), invented papers and words only; fake model, no socket."""

from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest

from app import aim_review, aim_review_store
from app import aim_review_client_crs as CRS
from app.aim_review import book_judgement as BJ
from app.aim_review import book_owner as BO
from app.aim_review import engine as E
from app.aim_review import library as L
from app.aim_review import prompts as P
from app.aim_review import steps as S
from app.config import settings
from tests.test_aim_book_owner import MINE, THEIRS, _by_id, _their_book
from tests.test_aim_book_owner import aim_db as aim_db
from tests.test_aim_method_candidates import OWN, _company_book
from tests.test_aim_method_helpers import BOOK_A, BOOK_B, PAPER, MemoryStore, _doc

#: An invented paper of owner ZQ: it calls up ZQ's own standards, which the library does NOT hold.
PAPER_ZQ = "doc_aimpaperzq1"
EVIDENCE = "All items shall comply with ZQ-ENG-900 and ZQ-PRC-120 of the owner"
PAPER_ZQ_PAGES = {
    1: "GENERAL DATA SHEET FOR A TEST ITEM OF TYPE QX\n" + EVIDENCE + "\n"
    "Design pressure of the test item: 12 bar gauge at the inlet\n",
    2: "Body material of the test item: carbon steel to the buyer list\n",
}
NOT_ON_PAPER = "All items shall comply with the XW family of standards"
LISTED = frozenset({BOOK_A, BOOK_B, THEIRS})


@pytest.fixture
def zq_paper(aim_db, monkeypatch):
    """Owner ZQ's paper; ZQ's books not held; another owner's (XW) book held and governing the type in the app's table."""
    with aim_db:
        _doc(aim_db, PAPER_ZQ, "paper-zq.pdf", "CONTRACTOR_SUBMITTAL", PAPER_ZQ_PAGES)
    _their_book(aim_db)
    by = _by_id(aim_db)
    monkeypatch.setattr(
        L, "governing_books", lambda lib, etype: [(by[THEIRS], "XW-MECH-077")]
    )
    monkeypatch.setattr(L, "method_books", lambda lib, kind: [])
    return by


def _judge(governs: bool, quote: str = EVIDENCE, page: int = 1, alias: str = "C01"):
    return {
        "alias": alias,
        "governs": governs,
        "reason": "invented reason",
        "page": page,
        "quote": quote,
    }


def _model(rows, cited=("ZQ-ENG-900",)):
    """The fake model; S1 answers with `rows` as its "books" judgement (and the paper's own cited names)."""
    m = E.FakeModel(kind="datasheet", subject_key="test_item")

    def s1(step, cached, prompt):
        out = m.fake_answer(step, cached, prompt)
        out["cited"] = [{"name": n, "page": 1, "quote": EVIDENCE} for n in cited]
        if rows is not None:
            out["books"] = rows
        return out

    m.answers["aim_identify"] = s1
    return m


def _run(conn, model, store=None, run_id="run_bj_1", allowed=LISTED, paper=PAPER_ZQ):
    return aim_review.run(conn, run_id=run_id, paper_id=paper, allowed_books=allowed,
                          store=store if store is not None else MemoryStore(), max_usd=5.0, model=model)  # fmt: skip


def _s1(model) -> dict:
    return next(c for c in model.asked if c["step"] == "aim_identify")


# ------------------------------------------------------------------ code verifies the AI's judgement (`read`)

CANDS = [{"alias": "C01", "book": THEIRS, "number": "XW-MECH-077", "title": ""}]


def test_a_verified_reference_judgement_is_reference_practice():
    got = BJ.read([_judge(False)], CANDS, PAPER_ZQ_PAGES)
    assert got == [{"book": THEIRS, "said": BJ.REFERENCE, "verdict": BJ.REFERENCE, "reason": "invented reason",
                    "page": 1, "verified": True}]  # fmt: skip


def test_a_verified_governs_judgement_governs():
    assert BJ.read([_judge(True)], CANDS, PAPER_ZQ_PAGES)[0]["verdict"] == BJ.GOVERNS


def test_reference_evidence_not_on_the_paper_is_applicability_to_be_confirmed():
    got = BJ.read([_judge(False, NOT_ON_PAPER)], CANDS, PAPER_ZQ_PAGES)[0]
    assert got["verdict"] == BJ.TO_CONFIRM and got["verified"] is False


def test_governs_with_evidence_not_on_the_paper_is_never_demoted():
    """Review of #2206 (MUST 1): only a "reference practice" answer may demote; the AI's own "governs" with an unverified quote is not
    judged (the book as before), recorded as such."""
    got = BJ.read([_judge(True, NOT_ON_PAPER)], CANDS, PAPER_ZQ_PAGES)[0]
    assert (
        got["verdict"] == "" and got["verified"] is False and got["said"] == BJ.GOVERNS
    )
    assert BJ.marks({"book_judgements": [got]}) == {}


def test_a_demotion_needs_a_quote_of_five_words():
    """Review of #2206 (SHOULD 1): a quote shorter than `MIN_WORDS` words proves no demotion, even when found on the paper."""
    short = "GENERAL DATA SHEET FOR"  # on page 1, four words
    got = BJ.read([_judge(False, short)], CANDS, PAPER_ZQ_PAGES)[0]
    assert got["verdict"] == BJ.TO_CONFIRM and got["verified"] is False
    five = "GENERAL DATA SHEET FOR A"
    assert (
        BJ.read([_judge(False, five)], CANDS, PAPER_ZQ_PAGES)[0]["verdict"]
        == BJ.REFERENCE
    )
    assert (
        BJ.read([_judge(True, short)], CANDS, PAPER_ZQ_PAGES)[0]["verdict"]
        == BJ.GOVERNS
    )  # the rule is for demotions only


def test_a_demotion_without_a_quote_is_to_be_confirmed_and_governs_without_one_is_as_before():
    assert (
        BJ.read([_judge(False, "")], CANDS, PAPER_ZQ_PAGES)[0]["verdict"]
        == BJ.TO_CONFIRM
    )
    assert BJ.read([_judge(True, "")], CANDS, PAPER_ZQ_PAGES)[0]["verdict"] == ""
    assert (
        BJ.marks(
            {"book_judgements": BJ.read([_judge(True, "")], CANDS, PAPER_ZQ_PAGES)}
        )
        == {}
    )


def test_only_listed_held_books_and_well_formed_rows_are_read():
    rows = [
        _judge(False, alias="C99"),
        {"alias": "C01", "governs": "no"},
        "x",
        _judge(False),
        _judge(True),
    ]
    got = BJ.read(rows, CANDS, PAPER_ZQ_PAGES)
    assert [g["verdict"] for g in got] == [
        BJ.REFERENCE
    ]  # unknown alias, non-boolean and a second answer left out
    assert BJ.read(None, CANDS, PAPER_ZQ_PAGES) == []


# ------------------------------------------------------------------ who is asked about (`candidates`)


def test_candidates_are_the_listed_held_company_books_never_public_or_cited(aim_db):
    _company_book(aim_db, OWN)  # ZQ-ENG-501, the client's own by role
    _their_book(aim_db)  # XW-MECH-077
    got = BJ.candidates(aim_db, PAPER, frozenset({BOOK_A, MINE, THEIRS}))
    assert [c["book"] for c in got] == [
        THEIRS,
        MINE,
    ]  # by number; BOOK_A is a public code (ISO): never asked about
    assert [c["alias"] for c in got] == ["C01", "C02"]
    assert (
        BJ.candidates(
            aim_db, PAPER, frozenset({BOOK_A, MINE, THEIRS}), cited=frozenset({MINE})
        )
        == got[:1]
    )
    assert (
        BJ.candidates(
            aim_db,
            PAPER,
            frozenset({MINE, THEIRS}),
            gate_ok=lambda b: "blocked" if b == MINE else None,
        )
        == got[:1]
    )
    assert (
        BJ.candidates(aim_db, PAPER, frozenset({THEIRS, MINE}) - {THEIRS, MINE}) == []
    )


# ------------------------------------------------------------------ the run: S1 asks, the checklist is marked


def test_owners_books_not_held_and_another_owners_held_the_ai_marks_it_reference(
    aim_db, zq_paper
):
    """The live case: the code rule has no evidence (ZQ's books cited, not held) and marks nothing; the AI's verified judgement marks
    the XW book reference practice for this paper."""
    r = _run(aim_db, _model([_judge(False)]))
    assert BO.of_run(aim_db, SimpleNamespace(paper_id=PAPER_ZQ, books={THEIRS}, reference_ids=set(),
                                             identity=r.identity, cited=frozenset())) == []  # the code rule: no evidence  # fmt: skip
    assert r.identity["book_judgements"][0]["verdict"] == BJ.REFERENCE
    assert THEIRS in r.other_owner_books and r.other_owner_by == {THEIRS: BJ.REFERENCE}
    why = r.book_why.get(THEIRS)
    assert (
        why
        == BJ.REFERENCE_WHY
        + "; AI reason: invented reason (paper page 1, quote found on the paper)"
    )
    assert "governs" not in why.lower()  # never said to govern
    assert (
        "AI judges it not governing" in BJ.REFERENCE_WORDS
    )  # a judgement, not a fact (review of #2206, SHOULD 4)
    # every book asked about is recorded (ids only) with the counts (SHOULD 3 and 5)
    assert r.identity["books_asked"] == [THEIRS]
    assert r.identity["book_judgement_counts"] == {
        "asked": 1,
        "answered": 1,
        "judged": 1,
    }
    assert not any(c["step"] == BJ.STEP for c in r.calls)


def test_an_unanswered_judgement_is_a_failed_step_and_marks_nothing(aim_db, zq_paper):
    """Review of #2206 (SHOULD 3): the AI gave no judgement: counted, shown as a failed step in the run's calls, nothing marked."""
    r = _run(aim_db, _model(None))
    assert r.identity["book_judgement_counts"] == {
        "asked": 1,
        "answered": 0,
        "judged": 0,
    }
    failed = [c for c in r.calls if c["step"] == BJ.STEP]
    assert (
        len(failed) == 1
        and failed[0]["ok"] is False
        and "answered 0 of 1" in failed[0]["code"]
    )
    assert r.other_owner_by == {} and THEIRS not in r.other_owner_books


def test_s1_names_the_books_and_carries_only_their_names(aim_db, zq_paper):
    m = _model([_judge(False)])
    r = _run(aim_db, m)
    s1 = _s1(m)
    assert (
        '"alias": "C01", "number": "XW-MECH-077"' in s1["prompt"]
        and P.S1_BOOKS.split("\n")[1] in s1["prompt"]
    )
    assert set(s1["carries"]) == {PAPER_ZQ, THEIRS}
    # one request (no extra call); S1 alone does not put a book on the run's list
    assert sum(1 for c in m.asked if c["step"] == "aim_identify") == 1
    assert set(r.books) <= LISTED


def test_ai_says_governs_with_verified_evidence_the_book_governs(aim_db, zq_paper):
    r = _run(aim_db, _model([_judge(True)]))
    assert r.identity["book_judgements"][0]["verdict"] == BJ.GOVERNS
    assert THEIRS not in r.other_owner_books and r.other_owner_by == {}


def test_ai_evidence_that_does_not_verify_is_applicability_to_be_confirmed(
    aim_db, zq_paper
):
    r = _run(aim_db, _model([_judge(False, NOT_ON_PAPER)]))
    assert r.other_owner_by == {THEIRS: BJ.TO_CONFIRM}
    assert (
        r.book_why[THEIRS]
        == BJ.CONFIRM_WHY
        + "; AI reason: invented reason (paper page 1, quote not found on the paper)"
    )
    # the AI's own "governs" with a quote not found: never demoted (review of #2206, MUST 1); the record says so
    r = _run(aim_db, _model([_judge(True, NOT_ON_PAPER)]), run_id="run_bj_2")
    assert r.other_owner_by == {} and THEIRS not in r.other_owner_books
    assert (
        r.identity["book_judgements"][0]["verdict"] == ""
        and r.identity["book_judgement_counts"]["judged"] == 0
    )


def test_a_reused_saved_checklist_gets_the_runs_own_marks_and_is_never_marked_itself(
    aim_db, zq_paper
):
    store = MemoryStore()
    first = _run(aim_db, _model([_judge(False)]), store=store)
    assert not first.checklist_reused and first.other_owner_by == {THEIRS: BJ.REFERENCE}
    saved = json.dumps(store.saved, sort_keys=True)
    assert (
        "other_owner" not in saved and BJ.REFERENCE_WORDS not in saved
    )  # nothing of the judgement is saved
    second = _run(aim_db, _model([_judge(False)]), store=store, run_id="run_bj_2")
    assert second.checklist_reused and second.other_owner_by == {THEIRS: BJ.REFERENCE}
    third = _run(
        aim_db, _model([_judge(True)]), store=store, run_id="run_bj_3"
    )  # another paper of the type: its own judgement
    assert third.checklist_reused and THEIRS not in third.other_owner_books
    assert json.dumps(store.saved, sort_keys=True) == saved


# ------------------------------------------------------------------ the AI only adds to the code's marks


def _state(judgements, ident_cited=("ZQ-ENG-501",), cited=frozenset()):
    ident = {"kind": "datasheet", "equipment_type": None, "cited": [{"name": n, "page": 1} for n in ident_cited],
             "book_judgements": judgements}  # fmt: skip
    return SimpleNamespace(paper_id=PAPER, identity=ident, cited=cited)


GOV = {
    "books": [
        {"alias": "B01", "book": MINE, "why": L.WHY_GOVERNS, "required": True},
        {"alias": "B02", "book": THEIRS, "why": L.WHY_GOVERNS, "required": True},
        {"alias": "B03", "book": BOOK_A, "why": L.WHY_GOVERNS, "required": True},
    ],
    "items": [],
}


def _j(book, verdict):
    return {
        "book": book,
        "said": "",
        "verdict": verdict,
        "reason": "",
        "page": 1,
        "verified": True,
    }


def _books(conn, state, checklist=GOV):
    return {
        b["book"]: b
        for b in BO.mark_checklist(conn, state, checklist, LISTED | {MINE})["books"]
    }


def test_the_ai_judgement_never_removes_or_rewords_a_code_mark(aim_db):
    _company_book(aim_db, OWN)
    _their_book(aim_db)
    # ZQ-ENG-501 cited and held: the code marks the XW book; the AI says it governs: the code's mark stays, with the code's words
    got = _books(aim_db, _state([_j(THEIRS, BJ.GOVERNS)]))
    assert (
        got[THEIRS]["other_owner"]
        and got[THEIRS]["why"] == BO.SEE_ALSO_WHY
        and BO.BY not in got[THEIRS]
    )
    got = _books(aim_db, _state([_j(THEIRS, BJ.REFERENCE)]))
    assert got[THEIRS]["why"] == BO.SEE_ALSO_WHY and BO.BY not in got[THEIRS]


def test_the_ai_marks_a_book_the_code_did_not_and_never_a_cited_or_public_one(aim_db):
    _company_book(aim_db, OWN)
    _their_book(aim_db)
    st = _state(
        [_j(MINE, BJ.REFERENCE), _j(BOOK_A, BJ.REFERENCE)], ident_cited=()
    )  # no code evidence
    before = copy.deepcopy(GOV)
    got = _books(aim_db, st)
    assert (
        got[MINE]["other_owner"]
        and got[MINE][BO.BY] == BJ.REFERENCE
        and got[MINE]["required"] is False
    )
    assert got[MINE]["why"].startswith(
        BJ.REFERENCE_WHY + "; AI reason: none given (paper page 1"
    )
    assert (
        "other_owner" not in got[BOOK_A] and got[BOOK_A] == GOV["books"][2]
    )  # a public code: untouched
    assert "other_owner" not in got[THEIRS]  # not judged: as before
    assert GOV == before  # a copy: the checklist given (a saved one) is untouched
    cited = _books(
        aim_db,
        _state([_j(MINE, BJ.REFERENCE)], ident_cited=(), cited=frozenset({MINE})),
    )
    assert "other_owner" not in cited[MINE]  # the paper cites it: it governs


def test_switch_off_is_main(aim_db, zq_paper, monkeypatch):
    """Way back: S1's request byte for byte as main's, no judgement recorded, no AI mark (even from a judgement already recorded)."""
    monkeypatch.setattr(settings, "aim_ai_governing_judgement_enabled", False)
    monkeypatch.setattr(
        settings, "aim_book_scope_mark_enabled", False
    )  # S1's location ask (#2280): its own way back
    m = _model([_judge(False)])
    r = _run(aim_db, m)
    s1 = _s1(m)
    types = "\n".join(f"{t['id']}: {t['name']}" for t in L.taxonomy())
    assert s1["prompt"] == P.S1_TASK % {
        "kinds": S._dumps(list(L.KINDS)),
        "types": types,
        "known": S._dumps([]),
    }
    assert set(s1["carries"]) == {PAPER_ZQ}
    assert (
        "book_judgements" not in r.identity
        and r.other_owner_by == {}
        and THEIRS not in r.other_owner_books
    )
    assert (
        BJ.candidates(aim_db, PAPER_ZQ, LISTED) == []
        and BJ.marks({"book_judgements": [_j(THEIRS, BJ.REFERENCE)]}) == {}
    )
    plain = {"books": [{"alias": "B01", "book": THEIRS, "why": "w"}], "items": []}
    assert (
        BO.mark_checklist(
            aim_db, _state([_j(THEIRS, BJ.REFERENCE)], ident_cited=()), plain, LISTED
        )
        == plain
    )
    assert aim_review_store._books_with_why(
        r.__dict__
    ) == aim_review_store._books_with_why(
        {k: v for k, v in r.__dict__.items() if k != "other_owner_by"}
    )


# ------------------------------------------------------------------ what readers say


def test_the_record_points_plan_and_basis_line_carry_the_ai_words(aim_db, zq_paper):
    rec = aim_review_store._books_with_why(
        {"books": [THEIRS, MINE], "book_why": {THEIRS: BJ.REFERENCE_WHY}, "other_owner_books": [THEIRS, MINE],
         "other_owner_by": {THEIRS: BJ.REFERENCE}})  # fmt: skip
    assert rec == [
        {
            "id": THEIRS,
            "why": BJ.REFERENCE_WHY,
            "other_owner": True,
            BO.BY: BJ.REFERENCE,
        },
        {"id": MINE, "why": "", "other_owner": True},
    ]
    aim_review_store.ensure_schema(aim_db)
    aim_review_store.start_run(aim_db, "run-bj", PAPER_ZQ, "2026-12-08T00:00:00Z")
    aim_db.execute(
        "UPDATE aim_runs SET books_json = ? WHERE run_id = 'run-bj'", (json.dumps(rec),)
    )
    pts = [{"book_document_id": THEIRS, "standard": "XW-MECH-077", "clause": "2.1", "source": "held standard"},
           {"book_document_id": MINE, "standard": "ZQ-ENG-501", "clause": "2.1", "source": "held standard"}]  # fmt: skip
    BO.mark_points(aim_db, pts, "run-bj")
    assert pts[0][BO.BY] == BJ.REFERENCE and BO.BY not in pts[1]
    assert (
        CRS.basis_line(pts[:1]) == f"Basis: XW-MECH-077 cl. 2.1 ({BJ.REFERENCE_WORDS})"
    )
    assert (
        CRS.basis_line(pts[1:]) == f"Basis: ZQ-ENG-501 cl. 2.1 ({BO.BASIS_WORDS})"
    )  # the code's words, as before
    # the plan reads the last ended review's judgement
    aim_db.execute("UPDATE aim_runs SET status = 'done', identity_json = ? WHERE run_id = 'run-bj'",
                   (json.dumps({"kind": "datasheet", "books_asked": [THEIRS], "book_judgements": [_j(THEIRS, BJ.TO_CONFIRM)]}),))  # fmt: skip
    plan = BO.mark_plan(
        aim_db,
        PAPER_ZQ,
        [{"id": THEIRS, "why": L.WHY_GOVERNS}],
        _by_id(aim_db),
        frozenset({PAPER_ZQ, THEIRS}),
    )
    assert plan == [
        {
            "id": THEIRS,
            "why": L.WHY_GOVERNS,
            "other_owner": True,
            BO.BY: BJ.TO_CONFIRM,
            "other_owner_said": "; AI reason: none given (paper page 1, quote found on the paper)",
        }
    ]
    from app import review_leaving

    assert (
        review_leaving.book_why(plan[0]) == BJ.CONFIRM_WHY + plan[0]["other_owner_said"]
    )
    from app.aim_review import focused

    assert focused._mark(plan[0]) == {"mark": BJ.CONFIRM_WORDS}
    assert focused._mark({"other_owner": True}) == {"mark": BO.REFERENCE_WORDS}


# ------------------------------------------------------------------ review of #2206, rounds 3-4: the AI's reason as the caller may see it
# Round 4 changed the design: the AI's free-text reason is shown only when the caller may read EVERY book the AI was asked about (and
# the plan's / run's books), by sets of ids, never by matching names in the AI's words; `served`'s name check stays a second lock.

HIDDEN = "doc_aimhidden01"  # a held company book the caller may NOT read (invented)
HIDDEN_TITLE = "Zebra Valve Purging Practice"  # its title only: no number, no file name in the reason
HIDDEN_REASON = "the paper follows QQ-HIDDEN-999 Secret Title of another owner"
TITLE_REASON = "the paper follows the Zebra Valve Purging Practice of another owner"
PLAIN_REASON = "the paper calls up another owner's standards"


def _hidden_run(aim_db, reason=HIDDEN_REASON):
    """The paper's last ended run (another user's): the AI was asked about THEIRS and HIDDEN; its reason on THEIRS is `reason`."""
    with aim_db:
        _doc(
            aim_db,
            HIDDEN,
            "QQ-HIDDEN-999.pdf",
            OWN,
            {1: "Section heading\n1.1 Invented rule.\n"},
        )
        aim_db.execute(
            "UPDATE document_classification SET title = ? WHERE document_id = ?",
            (HIDDEN_TITLE, HIDDEN),
        )
    aim_review_store.ensure_schema(aim_db)
    aim_review_store.start_run(aim_db, "run-hid", PAPER_ZQ, "2026-12-08T00:00:00Z")
    row = {**_j(THEIRS, BJ.REFERENCE), "reason": reason}
    ident = {
        "kind": "datasheet",
        "books_asked": [THEIRS, HIDDEN],
        "book_judgements": [row],
    }
    aim_db.execute("UPDATE aim_runs SET status = 'done', identity_json = ? WHERE run_id = 'run-hid'", (json.dumps(ident),))  # fmt: skip
    return dict(
        aim_db.execute("SELECT * FROM aim_runs WHERE run_id = 'run-hid'").fetchone()
    )


def _plan_why(aim_db, allowed):
    from app import review_leaving

    plan = BO.mark_plan(aim_db, PAPER_ZQ, [{"id": THEIRS, "why": L.WHY_GOVERNS}], _by_id(aim_db), frozenset(allowed))  # fmt: skip
    assert plan[0][BO.BY] == BJ.REFERENCE  # the verdict label always shows
    return review_leaving.book_why(plan[0]), plan


@pytest.mark.parametrize("reason", [HIDDEN_REASON, TITLE_REASON, PLAIN_REASON])
def test_a_caller_with_one_unreadable_asked_about_book_sees_the_fixed_words_on_the_plan(
    aim_db, zq_paper, reason
):
    """Whatever the reason says (a number, a TITLE only, or no name at all), a caller who may not open one of the books the AI was
    asked about sees the fixed words in place of the AI's reason."""
    _hidden_run(aim_db, reason)
    shown, plan = _plan_why(aim_db, {PAPER_ZQ, THEIRS})
    assert shown == BJ.REFERENCE_WHY + BJ.REASON_HIDDEN
    assert (
        "Zebra" not in json.dumps(plan)
        and "QQ-HIDDEN" not in json.dumps(plan)
        and reason not in json.dumps(plan)
    )


@pytest.mark.parametrize("reason", [HIDDEN_REASON, TITLE_REASON, PLAIN_REASON])
def test_a_caller_with_one_unreadable_asked_about_book_sees_the_fixed_words_in_the_run_view(
    aim_db, zq_paper, reason
):
    from app import aim_review_book_why as W

    run = _hidden_run(aim_db, reason)
    why = {
        THEIRS: BJ.why(BJ.REFERENCE, {"reason": reason, "page": 1, "verified": True})
    }
    assert W.served(aim_db, run, BJ._Readable({PAPER_ZQ, THEIRS}), [THEIRS], why) == {
        THEIRS: BJ.REFERENCE_WHY + BJ.REASON_HIDDEN
    }


def test_when_every_book_is_readable_the_reason_shows(aim_db, zq_paper):
    from app import aim_review_book_why as W

    run = _hidden_run(aim_db, TITLE_REASON)
    shown, _plan = _plan_why(aim_db, {PAPER_ZQ, THEIRS, HIDDEN})
    assert TITLE_REASON in shown
    why = {
        THEIRS: BJ.why(
            BJ.REFERENCE, {"reason": TITLE_REASON, "page": 1, "verified": True}
        )
    }
    assert (
        W.served(aim_db, run, BJ._Readable({PAPER_ZQ, THEIRS, HIDDEN}), [THEIRS], why)
        == why
    )


def test_a_run_without_the_record_of_books_asked_never_shows_an_ai_reason():
    assert not BJ.reason_readable({"kind": "datasheet"}, lambda d: True)
    assert BJ.reason_readable({"books_asked": [THEIRS]}, lambda d: True)
    assert (
        BJ.without_reason("governs the equipment type") is None
    )  # any other reason is untouched


# ------------------------------------------------------------------ the cap is disclosed (every count states its boundary)


def test_more_books_than_the_cap_say_the_real_total_and_how_many_were_not_asked(
    aim_db, monkeypatch
):
    _company_book(aim_db, OWN)
    _their_book(aim_db)
    monkeypatch.setattr(BJ, "MAX_BOOKS", 1)
    got = BJ.candidates(aim_db, PAPER, frozenset({MINE, THEIRS}))
    assert len(got) == 1 and got.total == 2  # two apply, one is asked
    monkeypatch.setattr(BJ, "MAX_BOOKS", 40)
    assert BJ.candidates(aim_db, PAPER, frozenset({MINE, THEIRS})).total == 2


def test_the_run_record_and_calls_say_n_more_not_asked(aim_db, zq_paper, monkeypatch):
    _company_book(aim_db, OWN)
    monkeypatch.setattr(BJ, "MAX_BOOKS", 1)
    r = _run(aim_db, _model(None), allowed=frozenset({BOOK_A, BOOK_B, THEIRS, MINE}))
    assert r.identity["book_judgement_total"] == 2
    assert r.identity["book_judgement_not_asked"] == 1
    assert len(r.identity["books_asked"]) == 1
    assert any("1 more not asked" in str(getattr(c, "code", c)) for c in r.calls)
