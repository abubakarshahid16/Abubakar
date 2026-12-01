"""WP008, review A of #2051 at 9b34b6ba: the accept-offer path never strands a document, a split file is never a rule
book, a part of a part is never split, offers are shown only for five or more parts, and a query reads a split
bundle's parts through the block check. Invented PDFs and rows only.
"""

from __future__ import annotations

from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient

from app import access, db, merged_split, merged_state, merged_view, states
from app.config import settings
from app.ingest import IngestionWorker
from tests.test_wp008_merged_split import (
    _doc,
    _numbered,
    _parts,
    _pdf,
    _three_files,
    _upload,
)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    yield tmp_path
    db.reset_connection()


def _offered(runs: int = 5) -> str:
    names = ("one", "two", "three", "four", "five", "six")
    pages = [p for name in names[:runs] for p in _numbered(name, 2)]
    parent = _upload(_pdf(pages), "bundle.pdf")
    IngestionWorker().process(parent)
    assert _doc(parent)["status"] in states.ANSWERABLE_STATES
    return parent


def _fail_part(monkeypatch, number: int) -> dict:
    """Copying the `number`-th part fails while `trouble["on"]`; the test turns it off to try again."""
    real = merged_split._copy_pages
    seen = {"n": 0}
    trouble = {"on": True}

    def copy(pdf, first, last, out, beat):
        seen["n"] += 1
        if trouble["on"] and seen["n"] == number:
            raise OSError("disk trouble")  # invented
        real(pdf, first, last, out, beat)

    monkeypatch.setattr(merged_split, "_copy_pages", copy)
    return trouble


def _split_field(parent: str) -> dict | None:
    return merged_view.fields_for([parent], access.unrestricted_scope())[parent][
        "split"
    ]


# ------------------------------------------------------------------------------------------------ P2-1


def test_a_failed_accepted_split_leaves_the_file_searchable_and_says_so(
    home, monkeypatch
):
    parent = _offered()
    merged_split.accept_offer(parent)
    trouble = _fail_part(monkeypatch, 2)
    IngestionWorker().process(parent)
    row = _doc(parent)
    assert (
        row["status"] in states.ANSWERABLE_STATES
    )  # never taken out of search, never failed
    assert parent in states.searchable_scope(frozenset({parent}))
    parts = _parts(parent)
    assert [p["state"] for p in parts] == [
        "written",
        "planned",
        "written",
        "written",
        "written",
    ]  # the others went on
    assert parts[1]["error"] == "OSError"
    split = _split_field(parent)
    assert split["offer"] and split["error"] == "1 of 5 documents could not be made"
    assert not merged_split.unfinished(parent)
    assert IngestionWorker()._next_document() != parent  # not taken again by itself
    trouble["on"] = False
    # a person tries again: the written parts are not made twice
    merged_split.accept_offer(parent)
    IngestionWorker().process(parent)
    assert _doc(parent)["status"] == states.SPLIT_INTO_PARTS
    assert (
        db.connect()
        .execute("SELECT COUNT(*) FROM documents WHERE id != ?", (parent,))
        .fetchone()[0]
        == 5
    )


def test_a_failed_automatic_split_reads_the_file_in_whole(home, monkeypatch):
    data, _toc = _three_files()
    parent = _upload(data, "bundle.pdf")
    _fail_part(monkeypatch, 2)
    IngestionWorker().process(parent)
    assert (
        _doc(parent)["status"] in states.ANSWERABLE_STATES
        and _doc(parent)["pages_done"] == 6
    )
    assert _split_field(parent)["error"] == "1 of 3 documents could not be made"


def test_a_person_may_stop_an_accepted_split(home):
    parent = _offered()
    merged_split.accept_offer(parent, "u1")
    plan = merged_state.plan_row(db.connect(), parent)
    stranger = access.AccessScope(
        user_id="u9", allowed_document_ids=frozenset({parent})
    )
    accepter = access.AccessScope(
        user_id="u1", allowed_document_ids=frozenset({parent})
    )
    assert merged_view.may_withdraw(plan, accepter) and not merged_view.may_withdraw(
        plan, stranger
    )
    from app.main import app

    with nullcontext(TestClient(app)) as client:  # no start-up: no second worker
        assert client.post(f"/api/documents/{parent}/split/withdraw").status_code == 200
        assert client.post(f"/api/documents/{parent}/split/withdraw").status_code == 409
    assert not merged_split.unfinished(parent)
    assert _split_field(parent)["offer"]  # it is an offer again
    assert IngestionWorker()._next_document() != parent


def test_nothing_blocks_reading_again_when_the_switch_is_off(home, monkeypatch):
    from app.main import app

    parent = _offered()
    merged_split.accept_offer(parent)
    monkeypatch.setattr(settings, "merged_pdf_split_enabled", False)
    assert not merged_split.unfinished(parent)
    with nullcontext(TestClient(app)) as client:  # no start-up: no second worker
        assert client.post(f"/api/documents/{parent}/chunk").status_code != 409


def test_an_automatic_plan_left_by_the_switch_is_never_carried_out_on_a_file_read_in_meanwhile(
    home, monkeypatch
):
    names = ("a", "b", "c", "d", "e")
    pages = [p for n in names for p in _numbered(n, 2)]
    toc = [[1, f"{n}.pdf", 1 + 2 * i] for i, n in enumerate(names)]
    parent = _upload(_pdf(pages, toc), "bundle.pdf")
    merged_split.run(
        parent, stopping=lambda: True
    )  # planned, then stopped before any part
    monkeypatch.setattr(settings, "merged_pdf_split_enabled", False)
    IngestionWorker().process(parent)  # read in whole as before
    assert _doc(parent)["status"] in states.ANSWERABLE_STATES
    monkeypatch.setattr(settings, "merged_pdf_split_enabled", True)
    assert not merged_split.unfinished(parent)
    assert IngestionWorker()._next_document() != parent
    assert _split_field(parent)["offer"]  # a person may accept it
    merged_split.accept_offer(parent)
    assert merged_split.unfinished(parent)


# ------------------------------------------------------------------------------------------------ P2-2


def test_a_split_file_is_never_a_rule_book(home):
    from app.aim_review import library

    parent = _offered()
    conn = db.connect()
    assert parent in {b["id"] for b in library.library(conn)}
    merged_split.accept_offer(parent)  # being split: not a book for a new review
    assert parent not in {b["id"] for b in library.library(conn)}
    IngestionWorker().process(parent)
    assert _doc(parent)["status"] == states.SPLIT_INTO_PARTS
    books = {b["id"] for b in library.library(conn)}
    assert parent not in books and {p["child_id"] for p in _parts(parent)} <= books


def _rules_for(conn, book: str) -> None:
    """One invented stored rule of `book`, approved for datasheets (minimal tables where the feature never ran)."""
    with conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS standard_requirements (id TEXT PRIMARY KEY, standard_document_id TEXT,"
            " clause TEXT, page INTEGER, source_text TEXT, requirement_text TEXT, superseded_at TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS rule_label (source TEXT, rule_ref TEXT, paper_kind TEXT, state TEXT,"
            " reading_json TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS review_applicable_standards (review_run_id TEXT,"
            " standard_document_id TEXT, included INTEGER)"
        )
        conn.execute(
            "INSERT INTO standard_requirements (id, standard_document_id, clause, page, source_text,"
            " requirement_text) VALUES ('r1', ?, '4.1', 1, 'The flange shall be checked.', 'The flange shall be checked.')",
            (book,),
        )
        conn.execute(
            "INSERT INTO rule_label (source, rule_ref, paper_kind, state) VALUES ('requirement', 'r1', 'datasheet', 'ai_approved')"
        )


def test_the_rules_of_a_split_file_are_never_selected(home):
    """A file being split whose rules were stored before (accepted while it held none): never selected, in the general
    review's rule pool or in the older review's counts; selected again once the split is stopped."""
    from app import agent_review_items
    from app.aim_review import library

    parent = _offered()
    conn = db.connect()
    merged_split.accept_offer(parent, "u1")
    _rules_for(conn, parent)
    assert library.rule_pool(conn, None, None, books={parent}) == []
    counts = agent_review_items.books_not_selected(conn, "run-x", "datasheet", {parent})
    assert counts == {"books": 0, "ai_approved_of_this_kind": 0}
    merged_state.withdraw(conn, parent)
    assert [r["id"] for r in library.rule_pool(conn, None, None, books={parent})] == [
        "r1"
    ]
    counts = agent_review_items.books_not_selected(conn, "run-x", "datasheet", {parent})
    assert counts == {"books": 1, "ai_approved_of_this_kind": 1}


# ------------------------------------------------------------------------------------------------ P3


def test_a_part_of_a_part_is_never_split_again(home):
    conn = db.connect()
    with conn:
        for doc_id in ("top", "mid", "low"):
            conn.execute(
                "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at, page_count)"
                " VALUES (?, ?, ?, 1, 'x.pdf', 'ready', 'x', 12)",
                (doc_id, f"{doc_id}.pdf", doc_id.ljust(64, "0")),
            )
        conn.execute(
            "INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, state, child_id)"
            " VALUES ('top', 1, 1, 12, 'outline', 'mid.pdf', 'written', 'mid'),"
            " ('mid', 1, 1, 12, 'outline', 'low.pdf', 'written', 'low')"
        )
        conn.execute(
            "INSERT INTO merged_pdf_plans (document_id, outcome, method, parts_total, checked_at)"
            " VALUES ('low', 'offer', 'footer', 6, 'x')"
        )
    with pytest.raises(LookupError, match="not split again"):
        merged_split.accept_offer("low")


@pytest.mark.parametrize("runs, shown", [(3, False), (4, False), (5, True)])
def test_an_offer_is_shown_only_for_five_parts_or_more(home, runs, shown):
    parent = _offered(runs)
    split = _split_field(parent)
    assert (split is not None and split["offer"]) is shown
    if not shown:
        with pytest.raises(LookupError):
            merged_split.accept_offer(parent)


def test_a_query_reads_only_the_parts_its_block_check_lets_through(home):
    data, _toc = _three_files()
    parent = _upload(data, "bundle.pdf")
    IngestionWorker().process(parent)
    for part in _parts(parent):
        IngestionWorker().process(part["child_id"])
    blocked = _parts(parent)[1]["child_id"]
    pages = merged_view.pages_through_parts(
        db.connect(), parent, lambda part: part != blocked
    )
    assert [p for p, _ in pages] == [
        1,
        2,
        6,
    ]  # the blocked part's pages 3-5 are not given


def test_a_failure_outside_any_one_part_never_fails_an_accepted_file(home, monkeypatch):
    parent = _offered()
    merged_split.accept_offer(parent)

    def unreadable(path, beat=lambda: None):
        raise OSError(
            "disk trouble"
        )  # invented: the accepted file is scanned again for duplicates

    monkeypatch.setattr(merged_split, "scan", unreadable)
    IngestionWorker().process(parent)
    assert _doc(parent)["status"] in states.ANSWERABLE_STATES
    assert _split_field(parent)["error"] == "the documents could not be made"
    assert not merged_split.unfinished(parent)


def test_stopping_a_split_between_two_parts_writes_no_more_parts(home, monkeypatch):
    parent = _offered()
    merged_split.accept_offer(parent, "u1")
    real = merged_split._one_part
    made = {"n": 0}

    def withdraw_after_the_second(conn, parent_row, part, pdf, beat):
        real(conn, parent_row, part, pdf, beat)
        made["n"] += 1
        if (
            made["n"] == 2
        ):  # the person clicks "Stop the split" while the worker is running
            merged_state.withdraw(db.connect(), parent)

    monkeypatch.setattr(merged_split, "_one_part", withdraw_after_the_second)
    real_copy, copies = merged_split._copy_pages, {"n": 0}

    def counted_copy(*args):
        copies["n"] += 1
        real_copy(*args)

    monkeypatch.setattr(merged_split, "_copy_pages", counted_copy)
    got = merged_split.run(parent)
    assert got["merged"] and not got["finished"]
    assert copies["n"] == 2  # the worker stops at once: no third part is even copied
    assert [p["state"] for p in _parts(parent)] == [
        "written",
        "written",
        "planned",
        "planned",
        "planned",
    ]
    row = _doc(parent)
    assert row["status"] in states.ANSWERABLE_STATES  # one searchable document still
    assert parent in states.searchable_scope(frozenset({parent}))
    assert merged_state.plan_row(db.connect(), parent)["outcome"] == "offer"
    split = _split_field(parent)
    assert split["offer"] and split["parts_added"] == 2


def test_a_split_stopped_just_before_its_finish_is_never_finished(home, monkeypatch):
    parent = _offered()
    merged_split.accept_offer(parent)
    real = merged_split._still_running
    calls = {"n": 0}

    def stopped_at_the_end(conn, parent_id):
        calls["n"] += 1
        if (
            calls["n"] == 6
        ):  # after the five parts: the person stops it before the finish
            merged_state.withdraw(db.connect(), parent_id)
        return real(conn, parent_id)

    monkeypatch.setattr(merged_split, "_still_running", stopped_at_the_end)
    got = merged_split.run(parent)
    assert not got["finished"] and _doc(parent)["status"] in states.ANSWERABLE_STATES
    assert merged_state.plan_row(db.connect(), parent)["outcome"] == "offer"


def test_a_summary_says_a_file_is_being_split(home):
    from app import analysis

    parent = _offered()
    merged_split.accept_offer(parent)
    got = analysis.collection_summary(
        "Summarise this document",
        frozenset({parent}),
        allowed_document_ids=frozenset({parent}),
    )
    assert (
        got["reason"]
        == "This file is being split into separate documents: pick those once they are ready."
    )


@pytest.mark.parametrize("how", ["role", "rules"])
def test_a_rule_book_is_never_offered_or_split(home, how):
    """A held standard with five or more page-numbering restarts: its plan is kept, no button, and accept is refused."""
    from app import classification

    parent = _offered()
    conn = db.connect()
    if how == "role":
        classification.set_role(parent, "COMPANY_STANDARD")
    else:
        with conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS standard_requirements (id TEXT PRIMARY KEY, standard_document_id TEXT,"
                " clause TEXT, page INTEGER, source_text TEXT, requirement_text TEXT, superseded_at TEXT)"
            )
            conn.execute(
                "INSERT INTO standard_requirements (id, standard_document_id, clause, page, source_text,"
                " requirement_text) VALUES ('r1', ?, '4.1', 1, 'A rule.', 'A rule.')",
                (parent,),
            )
    assert merged_state.plan_row(conn, parent)["parts_total"] == 5  # the plan is kept
    assert _split_field(parent) is None  # no button, no line
    with pytest.raises(
        LookupError, match="This rule book is used by reviews; it is kept whole"
    ):
        merged_split.accept_offer(parent)


def test_the_older_general_review_never_takes_a_split_file_as_a_book(home):
    from app import agent_general_review

    conn = db.connect()
    with conn:
        for doc_id, name, pages in (
            ("book", "API 999.pdf", 0),
            ("paper", "sheet.pdf", 1),
        ):
            conn.execute(
                "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at,"
                " page_count, pages_done) VALUES (?, ?, ?, 1, 'x.pdf', 'ready', 'x', 1, ?)",
                (doc_id, name, doc_id.ljust(64, "0"), pages),
            )
        conn.execute(
            "INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES"
            " ('paper', 1, 'The pump shall meet API 999 in full.', 36, 0)"
        )
    _rules_for(conn, "book")  # the older review knows a book by its stored rules
    before = agent_general_review.books_of(conn, "paper", "datasheet")
    assert "book" in {**before["held_fit"], **before["held_not_fit"]}
    with conn:  # the book is a merged file a person chose to split
        conn.execute(
            "INSERT INTO merged_pdf_plans (document_id, outcome, method, parts_total, checked_at, accepted_at)"
            " VALUES ('book', 'merged', 'footer', 6, 'x', 'x')"
        )
    after = agent_general_review.books_of(conn, "paper", "datasheet")
    assert "book" not in {**after["held_fit"], **after["held_not_fit"]}
