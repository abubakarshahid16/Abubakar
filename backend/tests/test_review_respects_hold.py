"""A general review never chooses a company standard that waits for an administrator's confirmation, nor a replaced document, and says so:
"in the library, waiting for confirmation", never "not held" (owner's rule for standards loaded by a non-administrator, #620; until
24 Dec 2026 only the submittal check kept to it). Invented names and texts only."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app import access, aim_review, aim_review_to_confirm
from app import company_standard_confirm as csc
from app.aim_review import book_names as BN
from app.aim_review import cited_papers
from app.aim_review import engine as E
from app.aim_review import library as L
from tests.test_aim_method_helpers import (
    BOOK_A,
    BOOK_B,
    PAPER,
    MemoryStore,
    _doc,
    open_aim_db,
)

NEW, OLD = "doc_aimhold_new", "doc_aimhold_old"
NAME = "ZQEP-1142"


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


def _book(conn, doc_id: str, filename: str, *, held: bool) -> None:
    """A company standard the paper cites; `held`: a non-administrator uploaded it and nobody confirmed it."""
    with conn:
        _doc(conn, doc_id, filename, "COMPANY_STANDARD", {1: "Invented company procedure\n1.1 Invented rule text.\n"})
        conn.execute("UPDATE document_classification SET document_number = ? WHERE document_id = ?", (NAME, doc_id))
        if held:
            conn.execute("INSERT OR IGNORE INTO roles (id, name, description, created_at) VALUES ('r-t', 'Team T', 't', '2026-01-01')")
            conn.execute("INSERT OR IGNORE INTO users (id, email, display_name, password_hash, is_active, created_at)"
                         " VALUES ('u-t', 't@example.invalid', 't', 'x', 1, '2026-01-01')")
            conn.execute("INSERT INTO document_role_access (document_id, role_id, permission, granted_at, granted_by)"
                         " VALUES (?, 'r-t', 'read', '2026-12-24T09:00:00Z', 'u-t')", (doc_id,))


def _cite(conn) -> None:
    with conn:
        conn.execute("UPDATE pages SET text = text || ? WHERE document_id = ? AND page_no = 1", (f"The work follows {NAME}.\n", PAPER))


def _confirm(conn, doc_id: str) -> None:
    with conn:
        conn.execute("INSERT INTO company_standard_confirmations (document_id, confirmed_by, confirmed_at) VALUES (?, 'u-t', '2026-12-24')", (doc_id,))


def _run(conn, *books: str):
    return aim_review.run(conn, run_id="run_hold", paper_id=PAPER, allowed_books=frozenset({BOOK_A, BOOK_B, *books}),
                          store=MemoryStore(), max_usd=5.0, model=E.FakeModel(kind="datasheet", subject_key="test_item"))


def _plan(conn, *books: str):
    return L.candidates(conn, PAPER, frozenset({PAPER, BOOK_A, BOOK_B, *books}), store=MemoryStore())


def test_a_standard_waiting_for_confirmation_is_not_chosen_and_the_plan_says_why(aim_db):
    before = _plan(aim_db).unreadable
    _book(aim_db, NEW, f"{NAME}.pdf", held=True)
    _cite(aim_db)
    assert csc.held_ids(frozenset({NEW})) == {NEW}
    assert NEW not in {e["id"] for e in L.library(aim_db)}
    plan = _plan(aim_db, NEW)
    assert NEW not in {b["id"] for b in plan.books}
    (said,) = [n for n in plan.not_held if n["name"] == NAME]
    assert (said["why"], said["reason"]) == (f"cited by the paper; {L.NOT_AVAILABLE}", L.WAITING)
    hidden = _plan(aim_db)  # a reader who may not open it: counted, never named
    assert NAME not in {n["name"] for n in hidden.not_held} and hidden.unreadable == before + 1
    _confirm(aim_db, NEW)
    plan = _plan(aim_db, NEW)
    assert NEW in {b["id"] for b in plan.books} and NAME not in {n["name"] for n in plan.not_held}


def test_the_run_says_waiting_and_never_not_held_even_from_an_older_plan(aim_db):
    _book(aim_db, NEW, f"{NAME}.pdf", held=True)
    _cite(aim_db)
    r = _run(aim_db, NEW)  # the book was on a plan made before
    assert r.status == "done", r.stop_reason
    assert NEW not in json.dumps([r.books, r.lines], default=str), "a book on an older plan is still never used"
    # what is stored names no held book to a reader who may not open it (rule 5)
    assert {n["name"]: n["why"] for n in r.not_held}[NAME] == f"cited by the paper; {L.NOT_AVAILABLE}"
    raw = json.dumps(r.not_held)
    assert NEW not in raw and L.WAITING not in raw
    stored = {"not_held_json": raw, "paper_document_id": PAPER}
    assert NAME not in {n["name"] for n in aim_review_to_confirm.not_held_of(stored)}
    for readable, reason in (({PAPER, NEW}, L.WAITING), ({PAPER}, None)):
        viewer = access.AccessScope(user_id=None, allowed_document_ids=frozenset(readable))
        (row,) = aim_review_to_confirm.kept_out_of(aim_db, stored, None, viewer)
        assert row == {"name": NAME, "why": f"cited by the paper; {L.NOT_AVAILABLE}", "reason": reason}
    assert aim_review_to_confirm.kept_out_of(aim_db, stored, None, None)[0]["reason"] is None  # no named reader
    (said,) = BN.cited_points([n for n in r.not_held if n["name"] == NAME])
    assert L.NOT_AVAILABLE in said["comment"] and "not held" not in said["comment"] + said["source"]
    (line,) = aim_review_to_confirm.cited_list([{**said, "n": 1}])
    assert line["words"] == f"Cited by the paper, {L.NOT_AVAILABLE}, not checked: {NAME}"


def test_the_confirmed_copy_is_used_while_a_newer_one_waits(aim_db):
    _book(aim_db, OLD, f"{NAME}.pdf", held=False)
    _book(aim_db, NEW, f"{NAME} _1_.pdf", held=True)
    _cite(aim_db)
    plan = _plan(aim_db, OLD, NEW)
    assert OLD in {b["id"] for b in plan.books} and NEW not in {b["id"] for b in plan.books}
    assert NAME not in {n["name"] for n in plan.not_held}


def test_a_new_run_says_the_waiting_book_though_its_plan_did_not_list_it_and_never_uses_it(aim_db):
    _book(aim_db, NEW, f"{NAME}.pdf", held=True)
    _cite(aim_db)
    r = aim_review.run(aim_db, run_id="run_hold", paper_id=PAPER, allowed_books=frozenset({BOOK_A, BOOK_B}), store=MemoryStore(),
                       max_usd=5.0, model=E.FakeModel(kind="datasheet", subject_key="test_item"), name_books=frozenset({NEW}))
    assert {n["name"]: n["why"] for n in r.not_held}[NAME] == f"cited by the paper; {L.NOT_AVAILABLE}"
    assert NEW not in json.dumps([r.books, r.lines], default=str)


def test_a_saved_checklist_resting_on_a_book_now_replaced_is_built_again_once(aim_db):
    store = MemoryStore()

    def go(run_id):
        r = aim_review.run(aim_db, run_id=run_id, paper_id=PAPER, allowed_books=frozenset({BOOK_A, BOOK_B}), store=store, max_usd=5.0,
                           model=E.FakeModel(kind="datasheet", subject_key="test_item"))
        assert r.status == "done", r.stop_reason
        return r

    go("run_1")
    assert go("run_2").checklist_reused
    (saved,) = [c[-1][1] for c in store.saved.values()]
    gone = L.saved_books(saved)[-1]
    with aim_db:
        aim_db.execute("UPDATE document_classification SET superseded_by = ? WHERE document_id = ?", (BOOK_A if gone != BOOK_A else BOOK_B, gone))
    r = go("run_3")
    assert not r.checklist_reused and gone not in L.saved_books([c[-1][1] for c in store.saved.values()][-1])
    assert go("run_4").checklist_reused


def test_a_waiting_copy_counts_before_a_replaced_one_and_several_copies_are_still_said(aim_db):
    _book(aim_db, OLD, f"{NAME}.pdf", held=False)
    with aim_db:
        aim_db.execute("UPDATE document_classification SET superseded_by = ? WHERE document_id = ?", (BOOK_A, OLD))
    _book(aim_db, NEW, f"{NAME} _1_.pdf", held=True)
    rows = [{"name": n, "why": "cited by the paper; not held"} for n in (NAME, f"{NAME} latest edition")]
    got, hidden = L.plan_kept_out(aim_db, PAPER, rows, {OLD, NEW})
    assert [r["reason"] for r in got] == [L.WAITING, L.WAITING] and hidden == 0


def test_a_replaced_part_is_no_part_of_the_package(aim_db):
    from app.aim_review import contract_package as CP

    with aim_db:
        for doc in (NEW, OLD):
            _doc(aim_db, doc, f"{doc}.pdf", "CONTRACT_DOCUMENT", {1: "Invented text.\n"})
        for no, child in enumerate((PAPER, NEW, OLD), 1):
            aim_db.execute("INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, child_id)"
                           " VALUES (?, ?, 1, 1, 'text', 'Invented', ?)", (BOOK_A, no, child))
        aim_db.execute("UPDATE document_classification SET superseded_by = ? WHERE document_id = ?", (NEW, OLD))
    assert CP._package_ids(aim_db, PAPER) == [NEW]


def test_a_replaced_document_serves_no_new_review_but_a_past_one_still_reads_its_name(aim_db):
    _book(aim_db, OLD, f"{NAME}.pdf", held=False)
    _cite(aim_db)
    with aim_db:
        aim_db.execute("UPDATE document_classification SET superseded_by = ? WHERE document_id = ?", (BOOK_A, OLD))
    assert OLD not in {e["id"] for e in L.library(aim_db)}
    assert {e["id"] for e in L.library(aim_db, within=frozenset({OLD}))} == {OLD}
    assert {n["name"]: n.get("reason") for n in _plan(aim_db, OLD).not_held}[NAME] == L.REPLACED


def test_a_book_kept_out_is_not_offered_for_ticking(aim_db):
    _book(aim_db, NEW, f"{NAME}.pdf", held=True)
    assert cited_papers.offers(aim_db, PAPER, [NAME], {NEW}) == ([], 0)
    _confirm(aim_db, NEW)
    assert [o.doc_id for o in cited_papers.offers(aim_db, PAPER, [NAME], {NEW})[0]] == [NEW]


def test_a_name_the_library_does_not_hold_stays_not_held(aim_db):
    _book(aim_db, NEW, f"{NAME}.pdf", held=True)
    rows = [{"name": "ZQEP-316", "why": "cited by the paper; not held"}]
    assert L.say_kept_out(aim_db, PAPER, rows) == rows


def test_a_replaced_project_document_is_never_asked_for_as_missing(aim_db):
    name = "999999X-9999-JSD-9999-0001"
    with aim_db:
        _doc(aim_db, OLD, f"{name}.pdf", "CONTRACT_DOCUMENT", {1: "Invented text.\n"})
        aim_db.execute("UPDATE document_classification SET superseded_by = ? WHERE document_id = ?", (BOOK_A, OLD))
    held = cited_papers.Held(aim_db, PAPER)
    assert held(name) and held.ids(name) == []  # the library has it, and it is not offered
    cited = [{"name": name, "quote": f"See {name}.", "page": 1, "verified": True}]
    assert name not in {n["name"] for n in BN.with_cited_not_held(aim_db, PAPER, cited, [])}


def test_a_kept_out_book_with_a_project_like_name_is_no_missing_project_document():
    name = "999999X-9999-JSD-9999-0001"
    row = {"name": name, "why": BN.WHY_CITED_KEPT_OUT, "page": 2}
    assert BN.reference_kind(name) != BN.STANDARD and BN.split_not_held([row]) == ([row], [])
    (said,) = BN.cited_points([row])
    assert L.NOT_AVAILABLE in said["comment"] and "not held" not in said["comment"] + said["source"]
    lines = aim_review_to_confirm.cited_lines(aim_review_to_confirm.cited_list([{**said, "n": 1}]))
    assert lines == [aim_review_to_confirm.KEPT_OUT_WORDS.format(name=name)]


from tests.test_crs_endpoint import temp_db  # noqa: E402,F401 - fixture


def test_a_reader_who_may_not_open_the_waiting_book_still_opens_the_review_and_deleting_it_seals_nothing(temp_db):  # noqa: F811
    from app import db, sealed_delete
    from tests import test_aim_sheet_rule as T

    T._doc(T.PAPER, "invented-paper.pdf")
    T._doc(T.BOOK, "invented-book.pdf")
    T.make_run("gen_run_hold", books=[T.BOOK])
    conn = db.connect()
    _book(conn, NEW, "Invented title of the waiting book.pdf", held=True)
    rows = L.say_kept_out(conn, T.PAPER, [{"name": NAME, "why": BN.WHY_CITED_NOT_HELD, "page": 1}])
    with conn:
        conn.execute("UPDATE aim_runs SET not_held_json = ? WHERE run_id = 'gen_run_hold'", (json.dumps(rows),))
    path = f"/api/reviews/papers/{T.PAPER}/general"
    for allowed, reason in (((T.PAPER, T.BOOK, NEW), L.WAITING), ((T.PAPER, T.BOOK), None)):
        got = T.client(*allowed).get(path)
        assert got.status_code == 200, got.text[:200]
        assert [b["reason"] for b in got.json()["books_kept_out"]] == [reason]
        assert NAME not in {n["name"] for n in got.json()["not_held"]}
        assert NEW not in got.text and "Invented title" not in got.text
        sheet = T._sheet(T.client(*allowed).get(f"{path}/sheet"))
        cells = [str(v) for ws in sheet for row in ws.iter_rows(values_only=True) for v in row if v]
        assert "Rule books not available to this review" in cells and not [c for c in cells if L.WAITING in c]
    assert sealed_delete.plan(conn, NEW)["seal_book"] == []


def test_the_plan_shown_before_the_start_gives_the_reason_and_not_the_words_not_held(aim_db):
    from app import review_leaving

    _book(aim_db, NEW, f"{NAME}.pdf", held=True)
    _cite(aim_db)
    facts = SimpleNamespace(paper_approved=True, is_contract=False)
    got = review_leaving.general_leaving(aim_db, PAPER, frozenset({PAPER, BOOK_A, BOOK_B, NEW}), facts, leaves=True, explicit=True)
    assert not got.get("unreadable")
    assert [n["reason"] for n in got["not_sent"] if n["name"] == NAME] == [L.WAITING]
