"""A paper held twice (`app/document_copies.py`): one file is used and shown, the other set aside and never lost. Invented papers only."""

from __future__ import annotations

import pytest
from tests.test_620_company_standard_confirm import (  # noqa: F401  (the fixture is used by name)
    BEFORE,
    _selectable,
    _standard,
    temp_storage,
)

from app import access, chat_library_counts, company_standard_confirm, corpus, db, document_copies, paper_picker, states
from app import document_register_list as L
from app.aim_review import kept_out_books, library

BY = ("u-admin", "admin")


@pytest.fixture()
def two(temp_storage):  # noqa: F811
    """The kept file, its copy, and a third paper; all used by reviews."""
    ids = [_standard(i, uploader="u-admin", at=BEFORE) for i in ("kept", "copy", "third")]
    return db.connect(), frozenset(ids)


def _scope(ids):
    return access.AccessScope(user_id="u-eng", allowed_document_ids=frozenset(ids))


def _set(conn, **more):
    return document_copies.set_aside(conn, "copy", "kept", **{"difference": "manager, coordinator", "actor": BY, **more})


def test_the_copy_leaves_the_searches_the_counts_the_lists_and_the_reviews(two):
    conn, ids = two
    assert states.searchable_scope(ids) == ids and L.library_ids(ids) == ids
    assert _set(conn) is True and _set(conn) is False  # said once
    left = {"kept", "third"}
    assert states.searchable_scope(ids) == left == L.library_ids(ids) == _selectable(*ids)
    assert {r["document_id"] for r in L.all_rows(_scope(ids))} == left
    assert {e["id"] for e in library.library(conn)} == left
    assert kept_out_books.kept_out(conn) == {"copy": kept_out_books.COPY}
    assert corpus.counts(allowed_document_ids=ids)["COMPANY_STANDARD"]["loaded"] == 2
    picked = paper_picker.picker(_scope(ids))
    assert picked["total"] == 2
    counted = L.total(ids)
    assert (counted["documents"], counted["merged_files_kept"], counted["copies_set_aside"]) == (2, 0, 1)
    for words in (counted["boundary"], picked["boundary"], chat_library_counts.counts(ids)["boundary"]):
        assert "1 copy of a paper held twice is not counted" in words and "merged" not in words


def test_nothing_is_deleted_and_the_copy_still_opens(two):
    conn, ids = two
    _set(conn)
    assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 3
    assert states.searchable_scope(frozenset({"copy"})) == {"copy"}  # asked for by itself
    assert [r["document_id"] for r in L.all_rows(_scope({"copy"}))] == ["copy"]
    rows = {r["document_id"]: r["copies"] for r in L.all_rows(_scope(ids))}
    assert rows["third"] == [] and [(c["id"], c["difference"]) for c in rows["kept"]] == [("copy", "manager, coordinator")]
    assert document_copies.copies_of(conn, "kept", frozenset({"kept"})) == []  # never named to one who may not open it


def test_taken_back_it_is_in_use_again_and_both_steps_are_on_record(two):
    conn, ids = two
    _set(conn)
    assert document_copies.take_back(conn, "copy", actor=BY) is True and document_copies.take_back(conn, "copy", actor=BY) is False
    assert states.searchable_scope(ids) == ids and _selectable(*ids) == ids
    said = [r[0] for r in conn.execute("SELECT action FROM audit_events WHERE resource_id = 'copy' ORDER BY id")]
    assert said == [document_copies.SET_ASIDE, document_copies.TAKEN_BACK]


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE documents SET status = 'failed' WHERE id = 'kept'",
        "UPDATE document_classification SET superseded_by = 'third' WHERE document_id = 'kept'",
        "DELETE FROM document_role_access WHERE document_id = 'kept'",
        "UPDATE document_role_access SET granted_by = 'u-eng', granted_at = '2026-10-19T09:00:00Z' WHERE document_id = 'kept'",
        "DELETE FROM documents WHERE id = 'kept'",
    ],
)
def test_the_copy_is_in_use_again_when_the_kept_file_cannot_stand_in(two, change):
    conn, ids = two
    _set(conn)
    with conn:
        conn.execute(change)
    assert "copy" in states.searchable_scope(ids) and "copy" in L.library_ids(ids) and "copy" in _selectable(*ids)
    assert "copy" not in kept_out_books.kept_out(conn)
    if "DELETE FROM documents" not in change:
        document_copies.take_back(conn, "copy", actor=BY)
        with pytest.raises(document_copies.NotACopy):
            _set(conn)


def test_a_chain_of_copies_or_a_paper_that_is_not_there_is_refused(two):
    conn, _ids = two
    _set(conn)
    for copy, kept in (("third", "copy"), ("kept", "third"), ("copy", "third"), ("third", "third"), ("third", "nowhere"), ("nowhere", "third")):
        with pytest.raises(document_copies.NotACopy):
            document_copies.set_aside(conn, copy, kept, difference="", actor=BY)
    assert document_copies.aside(conn) == {"copy": "kept"}


def test_a_copy_waiting_for_confirmation_is_no_longer_asked_about(two):
    conn, ids = two
    _standard("held", uploader="u-eng")
    assert [r["id"] for r in company_standard_confirm.list_held()] == ["held"]
    document_copies.set_aside(conn, "held", "third", difference="", actor=BY)
    assert company_standard_confirm.list_held() == [] and "held" not in _selectable(*ids, "held")
