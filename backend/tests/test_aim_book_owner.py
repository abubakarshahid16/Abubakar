"""WHOSE COMPANY STANDARD A HELD BOOK IS (`aim_review.book_owner`; 7 Dec 2026): another owner's company standard is said to the AI and on
the CRS basis line as reference practice, not governing; nothing is removed, relabelled or reworded by code. Invented owners and books."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app import aim_review_client_crs as CRS
from app import aim_review_store, evidence_authority
from app.aim_review import book_owner as BO
from app.aim_review import checklist as CL
from app.aim_review import library as L
from app.config import settings
from tests.test_aim_method_candidates import OWN, _company_book
from tests.test_aim_method_helpers import BOOK_A, PAPER, _doc, _hex, open_aim_db

MINE, THEIRS = (
    "doc_aimcompany1",
    "doc_aimtheirs01",
)  # the paper's own owner's book (family ZQ), another owner's book (family XW)
IDENT = {
    "kind": "datasheet",
    "equipment_type": None,
    "cited": [
        {"name": "ZQ-ENG-501 Part 2", "page": 1},
        {"name": "ISO 99101", "page": 1},
    ],
}


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


def _their_book(conn):
    with conn:
        _doc(
            conn,
            THEIRS,
            "XW-MECH-077.pdf",
            OWN,
            {3: "Section heading\n2.1 The item shall be marked.\n"},
        )
        conn.execute(
            "INSERT INTO standard_requirements (id, standard_document_id, clause, page, requirement_text, source_text, created_at,"
            " updated_at) VALUES ('req_xw', ?, '2.1', 3, 'The item shall be marked.', 'The item shall be marked.', 'x', 'x')",
            (THEIRS,),
        )
        conn.execute(
            "INSERT INTO rule_label (source, rule_ref, paper_kind, state, a_model, a_prompt, a_answer_sha256, b_model, b_prompt,"
            " b_answer_sha256, reading_json, quote_page, quote_sha256, labelled_at) VALUES ('requirement', 'req_xw', 'datasheet',"
            " 'ai_approved', 'm-a', 'p', ?, 'm-b', 'p', ?, ?, 3, ?, 'x')",
            (_hex("a"), _hex("b"), json.dumps({"subject": "marking"}), _hex("q")),
        )


def _by_id(conn):
    return {e["id"]: e for e in L.library(conn, exclude=frozenset({PAPER}))}


def test_family_reads_a_company_number_and_never_a_public_body():
    assert (
        BO.family_of("XW-MECH-077") == "XW"
        and BO.family_of("zq-eng-900 Part 2") == "ZQ"
    )
    for name in (
        "API RP 520",
        "ASME B31.3",
        "ISO-15156",
        "ASTM A216 WCB",
        "Pressure vessel",
        "WCB",
        "",
        None,
    ):
        assert BO.family_of(name) is None


def test_related_families_are_prefix_siblings():
    assert (
        BO._related("ZQ", "ZQP")
        and BO._related("SAES", "SAEP")
        and not BO._related("ZQ", "XW")
    )


def _fams(conn, cited, contract=None, monkeypatch=None):
    ident = {"kind": "datasheet", "cited": [{"name": n} for n in cited]}
    return BO.cited_families(conn, PAPER, ident, frozenset({PAPER}), None)


def test_families_are_every_cited_name_even_a_bare_one(aim_db):
    assert _fams(aim_db, ["DIN-4102", "VND-77-1", "10-20-3004"]) == {"DIN", "VND"}
    assert _fams(aim_db, ["ISO 99101"]) == {
        "ISO"
    }  # cites a standard, no company-style family
    # cites nothing at all: no family, no evidence (None is a fault only)
    none = _fams(aim_db, [])
    assert none == frozenset() and none.owner == frozenset()
    # no held family: no evidence
    assert _fams(aim_db, ["DIN-4102"]).owner == frozenset()


def test_a_paper_citing_only_families_of_no_held_company_book_marks_nothing(
    aim_db,
):
    """Review of #2198: DIN, vendor and public numbers are no evidence of the paper's owner; only a held company family is."""
    _company_book(aim_db, OWN)  # ZQ
    _their_book(aim_db)  # XW
    by = _by_id(aim_db)
    fams = _fams(aim_db, ["DIN-4102", "VND-77-1", "10-20-3004", "ISO 99101"])
    assert (
        BO.other_owner_ids(by, [MINE, THEIRS, BOOK_A], frozenset(), fams) == frozenset()
    )
    fams = _fams(aim_db, ["DIN-4102", "ZQ-ENG-501", "ISO 99101"])  # evidence: ZQ
    assert BO.other_owner_ids(by, [MINE, THEIRS, BOOK_A], frozenset(), fams) == {
        THEIRS
    }  # BOOK_A: public ISO, never


def test_a_paper_citing_a_book_of_family_x_never_has_x_books_marked(aim_db):
    _company_book(aim_db, OWN)  # ZQ
    _their_book(aim_db)  # XW
    by = _by_id(aim_db)
    fams = _fams(aim_db, ["ZQ-ENG-501 Part 2", "ISO 99101"])
    assert BO.other_owner_ids(by, [MINE, THEIRS], frozenset(), fams) == {THEIRS}
    both = _fams(aim_db, ["ZQ-ENG-501", "XW-MECH-012 rev 3"])
    assert BO.other_owner_ids(by, [MINE, THEIRS], frozenset(), both) == frozenset()
    assert (
        BO.other_owner_ids(by, [THEIRS], {THEIRS}, frozenset({"ZQ"})) == frozenset()
    )  # the paper cites the book itself


def test_sibling_prefixes_count_as_cited(aim_db):
    _company_book(aim_db, OWN)  # ZQ: the evidence below is a held family
    _their_book(aim_db)
    with aim_db:
        _doc(aim_db, "doc_sibling01", "XWP-MECH-009.pdf", OWN, {1: "x\n"})
    by = _by_id(aim_db)
    assert (
        BO.other_owner_ids(
            by, [THEIRS, "doc_sibling01"], frozenset(), BO.Cited({"XW"}, {"XW"})
        )
        == frozenset()
    )
    assert BO.other_owner_ids(
        by, [THEIRS, "doc_sibling01"], frozenset(), BO.Cited({"ZQ"}, {"ZQ"})
    ) == {THEIRS, "doc_sibling01"}


def test_a_contract_part_citing_family_y_keeps_y_books_unmarked(aim_db, monkeypatch):
    from app import agent_review_standards as ARS
    from app.aim_review import contract_reqs as CR

    _their_book(aim_db)  # XW
    real = ARS.read_book

    part = SimpleNamespace(
        pages={1: "The vendor shall follow XW-MECH-012 for all marking."}
    )

    monkeypatch.setattr(
        CR, "ordered", lambda conn, pid, allowed, etype: ([("doc_contract", "x")], 0)
    )
    monkeypatch.setattr(
        ARS, "read_book", lambda conn, d: part if d == "doc_contract" else real(conn, d)
    )
    fams = _fams(aim_db, ["DIN-4102"])
    assert "XW" in fams
    assert (
        BO.other_owner_ids(_by_id(aim_db), [THEIRS], frozenset(), fams) == frozenset()
    )
    monkeypatch.setattr(
        CR, "ordered", lambda conn, pid, allowed, etype: ([], 0)
    )  # PLANTED: no contract part read
    _company_book(aim_db, OWN)  # ZQ, cited by the paper: the evidence
    assert BO.other_owner_ids(
        _by_id(aim_db), [THEIRS], frozenset(), _fams(aim_db, ["DIN-4102", "ZQ-ENG-501"])
    ) == {THEIRS}


def test_a_paper_that_cites_nothing_marks_nothing(aim_db):
    _their_book(aim_db)
    assert (
        BO.other_owner_ids(_by_id(aim_db), [THEIRS], frozenset(), _fams(aim_db, []))
        == frozenset()
    )
    assert (
        BO.other_owner_ids(_by_id(aim_db), [THEIRS], frozenset(), None) == frozenset()
    )


def _State():
    return SimpleNamespace(
        paper_id=PAPER,
        books={MINE, THEIRS},
        reference_ids=set(),
        identity=IDENT,
        cited=frozenset(),
    )


def test_the_run_state_gives_its_other_owner_books(aim_db):
    _company_book(aim_db, OWN)
    _their_book(aim_db)
    assert BO.of_run(aim_db, _State()) == [THEIRS]


def test_switch_off_marks_nothing(aim_db, monkeypatch):
    _company_book(aim_db, OWN)
    _their_book(aim_db)
    monkeypatch.setattr(settings, "aim_other_owner_books_enabled", False)
    assert (
        BO.other_owner_ids(
            _by_id(aim_db), [MINE, THEIRS], frozenset(), frozenset({"DIN"})
        )
        == frozenset()
    )
    assert BO.of_run(aim_db, _State()) == []


def test_the_catalog_and_the_books_line_say_it_and_off_they_do_not(aim_db, monkeypatch):
    _company_book(aim_db, OWN)
    _their_book(aim_db)
    listed = frozenset({MINE, THEIRS})

    def got():
        return CL._catalog(
            aim_db,
            PAPER,
            IDENT,
            listed,
            {"listed": {}},
            lambda b: None,
            frozenset({MINE}),
        )[0]

    cat = {c["book"]: c for c in got()}
    assert cat[THEIRS].get("other_owner") and not cat[MINE].get("other_owner")
    sel = {"books": [{**c, "identifier": c["identifier"]} for c in cat.values()]}
    line = CL._books_line(sel)
    assert (
        BO.REFERENCE_WORDS in line
        and BO.BOOKS_NOTE in line
        and line.count(BO.REFERENCE_WORDS) == 2
    )  # one book + the note
    monkeypatch.setattr(settings, "aim_other_owner_books_enabled", False)
    assert not any(c.get("other_owner") for c in got())
    plain = CL._books_line({"books": [{"alias": "B01", "identifier": "XW-MECH-077"}]})
    assert plain == "B01 = XW-MECH-077"  # as main, byte for byte


def test_the_choice_prompt_carries_the_note_only_when_a_book_is_marked(aim_db):
    _company_book(aim_db, OWN)
    _their_book(aim_db)
    seen = []

    class Model:
        def ask(self, **kw):
            seen.append(kw["prompt"])
            return {"books": []}

    CL.s2_select(
        Model(),
        aim_db,
        PAPER,
        IDENT,
        frozenset({MINE, THEIRS}),
        lambda b: None,
        "lead",
        frozenset({MINE}),
    )
    assert BO.CATALOG_NOTE in seen[0] and '"other_owner"' in seen[0]
    seen.clear()
    CL.s2_select(
        Model(), aim_db, PAPER, IDENT, frozenset({MINE}), lambda b: None, "lead"
    )
    assert BO.CATALOG_NOTE not in seen[0]


def test_the_basis_line_says_reference_practice_and_nothing_else_changes():
    base = {"standard": "XW-MECH-077", "clause": "2.1", "source": "held standard"}
    assert (
        CRS.basis_line([base])
        == "Basis: XW-MECH-077 cl. 2.1 (contract applicability to be confirmed)"
    )
    assert (
        CRS.basis_line([{**base, "other_owner": True}])
        == f"Basis: XW-MECH-077 cl. 2.1 ({BO.BASIS_WORDS})"
    )
    contract = {
        **base,
        "other_owner": True,
        "source": "contract requirement",
    }  # a contract clause stays the contract's basis
    assert "project contract or specification" in CRS.basis_line([contract])
    assert (
        CRS.basis_line([{"standard": "", "source": "held standard"}])
        == CRS.PRACTICE_BASIS
    )


def test_the_run_record_carries_the_mark_and_points_read_it(aim_db):
    assert aim_review_store._books_with_why({"books": ["a", "b"], "book_why": {}}) == [
        "a",
        "b",
    ]  # nothing to say: as before
    kept = aim_review_store._books_with_why(
        {"books": ["a", "b"], "book_why": {"a": "x"}, "other_owner_books": ["b"]}
    )
    assert kept == [
        {"id": "a", "why": "x"},
        {"id": "b", "why": "", "other_owner": True},
    ]
    aim_review_store.ensure_schema(aim_db)
    aim_review_store.start_run(aim_db, "run-1", PAPER, "2026-12-07T00:00:00Z")
    aim_db.execute(
        "UPDATE aim_runs SET books_json = ? WHERE run_id = 'run-1'", (json.dumps(kept),)
    )
    pts = [{"book_document_id": "a"}, {"book_document_id": "b"}, {}]
    BO.mark_points(aim_db, pts, "run-1")
    assert [bool(p.get("other_owner")) for p in pts] == [False, True, False]
    old = [
        {"book_document_id": "b"}
    ]  # a run stored before this record, or no run: nothing marked
    BO.mark_points(aim_db, old, "run-unknown")
    assert not old[0].get("other_owner")
    aim_db.execute(
        "UPDATE aim_runs SET books_json = ? WHERE run_id = 'run-1'",
        (json.dumps(["a", "b"]),),
    )
    BO.mark_points(aim_db, old, "run-1")
    assert not old[0].get("other_owner")


def test_a_points_book_is_marked_from_the_runs_own_record(aim_db):
    aim_review_store.ensure_schema(aim_db)
    aim_review_store.start_run(aim_db, "run-2", PAPER, "2026-12-07T00:00:00Z")
    aim_db.execute(
        "UPDATE aim_runs SET books_json = ? WHERE run_id = 'run-2'",
        (json.dumps([{"id": "b", "why": "", "other_owner": True}]),),
    )
    pts = [{"book_document_id": "b", "comment": "x"}]
    evidence_authority.label_points(aim_db, pts, PAPER)
    BO.mark_points(aim_db, pts, "run-2")
    assert pts[0]["other_owner"] is True


def test_the_plan_marks_by_the_citations_of_the_last_review_and_marks_nothing_for_a_paper_citing_none(
    aim_db,
):
    _company_book(aim_db, OWN)
    _their_book(aim_db)
    by = _by_id(aim_db)
    books = [{"id": MINE, "why": "x"}, {"id": THEIRS, "why": "y"}]
    assert (
        BO.mark_plan(aim_db, PAPER, books, by) == books
    )  # no review yet, the paper's text cites nothing: nothing is known
    aim_review_store.ensure_schema(aim_db)
    aim_review_store.start_run(aim_db, "run-3", PAPER, "2026-12-07T00:00:00Z")
    aim_db.execute(
        "UPDATE aim_runs SET status = 'done', identity_json = ? WHERE run_id = 'run-3'",
        (json.dumps(IDENT),),
    )
    assert BO.mark_plan(aim_db, PAPER, books, by) == [
        {"id": MINE, "why": "x"},
        {"id": THEIRS, "why": "y", "other_owner": True},
    ]


def test_plan_words_are_the_same_words():
    from app import review_leaving

    assert review_leaving.BASIS_WORDS_PLAN.startswith(BO.REFERENCE_WORDS)
    assert (
        "neither this paper nor its contract cites" in review_leaving.BASIS_WORDS_PLAN
    )


def test_only_company_role_books_are_marked_and_a_cited_books_family_counts(aim_db):
    _company_book(
        aim_db, "REFERENCE_DOCUMENT"
    )  # a held document of another role, a company-style number
    assert (
        BO.other_owner_ids(_by_id(aim_db), [MINE], frozenset(), frozenset({"XW"}))
        == frozenset()
    )
    _their_book(aim_db)
    with aim_db:
        _doc(aim_db, "doc_ownsib001", "XWQ-MECH-001.pdf", OWN, {1: "x\n"})
    by = _by_id(aim_db)
    # the paper cites THEIRS (held): its whole family is cited, so a sibling-numbered book is not marked either
    assert (
        BO.other_owner_ids(by, ["doc_ownsib001"], {THEIRS}, frozenset({"DIN"}))
        == frozenset()
    )
    assert (
        BO.other_owner_ids(by, ["doc_ownsib001"], frozenset(), frozenset({"DIN"}))
        == frozenset()
    )  # DIN: no held company family, no evidence
    with aim_db:
        _doc(aim_db, "doc_ownzq0001", "ZQ-ENG-777.pdf", OWN, {1: "z\n"})  # ZQ
    assert BO.other_owner_ids(
        _by_id(aim_db), ["doc_ownsib001"], frozenset(), BO.Cited({"ZQ"}, {"ZQ"})
    ) == {"doc_ownsib001"}


@pytest.mark.parametrize(
    "spelling",
    [
        "XW MECH 012",
        "XW\N{EN DASH}MECH\N{EN DASH}012",
        "XW\N{NON-BREAKING HYPHEN}MECH\N{NON-BREAKING HYPHEN}012",
        "XW/MECH/012",
        "xw-mech-012",
        "XW MECH-012",
        "XW\N{EM DASH}MECH 012",
    ],
)
def test_a_book_cited_in_any_spelling_in_the_text_is_never_marked(
    aim_db, monkeypatch, spelling
):
    """Review of #2188 at 056ea757: spaces, en dashes, non-breaking hyphens, slashes and lower case each missed the family."""
    from app import agent_review_standards as ARS
    from app.aim_review import contract_reqs as CR

    _their_book(aim_db)  # XW
    real = ARS.read_book
    part = SimpleNamespace(pages={1: f"Design per {spelling} and ISO 99101."})
    monkeypatch.setattr(
        CR, "ordered", lambda conn, pid, allowed, etype: ([("doc_contract", "x")], 0)
    )
    monkeypatch.setattr(
        ARS, "read_book", lambda conn, d: part if d == "doc_contract" else real(conn, d)
    )
    fams = _fams(aim_db, [])
    assert fams is not None and "XW" in fams
    assert (
        BO.other_owner_ids(_by_id(aim_db), [THEIRS], frozenset(), fams) == frozenset()
    )
    assert BO._name_family(spelling) == "XW"  # an S1 name in the same spelling


def test_an_ordinary_word_before_a_number_is_not_read_as_a_family(aim_db, monkeypatch):
    """Review of #2188 at 80f384d7: "Data sheet 12" or "see note 4" must not hide a held book of a similar family."""
    from app import agent_review_standards as ARS
    from app.aim_review import contract_reqs as CR

    _their_book(aim_db)  # XW
    real = ARS.read_book
    part = SimpleNamespace(
        pages={1: "XWA sheet 12, see note 4, shall be 5; per ISO 99101."}
    )
    monkeypatch.setattr(
        CR, "ordered", lambda conn, pid, allowed, etype: ([("doc_contract", "x")], 0)
    )
    monkeypatch.setattr(
        ARS, "read_book", lambda conn, d: part if d == "doc_contract" else real(conn, d)
    )
    _company_book(aim_db, OWN)  # ZQ, cited by the paper: the evidence
    fams = _fams(aim_db, ["ZQ-ENG-501"])
    assert fams is not None and not {"XWA", "SEE", "SHALL"} & fams
    assert BO.other_owner_ids(_by_id(aim_db), [THEIRS], frozenset(), fams) == {THEIRS}


@pytest.mark.parametrize("cited", ["PXW-MECH-077", "pxw mech 077", "AXW MECH-077"])
def test_a_longer_family_cited_still_marks_a_held_book_of_the_shorter_family(
    aim_db, monkeypatch, cited
):
    """Review of #2188 (lookbehind): a contract citing "PXW-MECH-077" cites family PXW, not the held XW; the XW book stays marked."""
    from app import agent_review_standards as ARS
    from app.aim_review import contract_reqs as CR

    _their_book(aim_db)  # XW
    real = ARS.read_book
    part = SimpleNamespace(pages={1: f"Design per {cited} and ISO 99101."})
    monkeypatch.setattr(
        CR, "ordered", lambda conn, pid, allowed, etype: ([("doc_contract", "x")], 0)
    )
    monkeypatch.setattr(
        ARS, "read_book", lambda conn, d: part if d == "doc_contract" else real(conn, d)
    )
    _company_book(aim_db, OWN)  # ZQ, cited by the paper: the evidence
    fams = _fams(aim_db, ["ZQ-ENG-501"])
    assert fams is not None and "XW" not in fams
    assert BO.other_owner_ids(_by_id(aim_db), [THEIRS], frozenset(), fams) == {THEIRS}
