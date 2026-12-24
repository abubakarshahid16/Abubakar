"""A paper held twice (`app/document_copies.py`): one file is used and shown, the other set aside and never lost. Invented papers only."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from app import (
    access,
    chat_library_counts,
    company_standard_confirm,
    corpus,
    db,
    document_copies,
    fts_index,
    metrics,
    paper_picker,
    states,
)
from app import document_register_list as L
from app.aim_review import kept_out_books, library
from app.config import settings
from tests.test_620_company_standard_confirm import (  # noqa: F401  (the fixture is used by name)
    BEFORE,
    _selectable,
    _standard,
    temp_storage,
)

BY = ("u-admin", "admin")


@pytest.fixture()
def two(temp_storage):  # noqa: F811
    """The kept file, its copy, and a third paper; all used by reviews."""
    ids = [
        _standard(i, uploader="u-admin", at=BEFORE) for i in ("kept", "copy", "third")
    ]
    return db.connect(), frozenset(ids)


def _scope(ids):
    return access.AccessScope(user_id="u-eng", allowed_document_ids=frozenset(ids))


def _set(conn, **more):
    return document_copies.set_aside(
        conn,
        "copy",
        "kept",
        **{"difference": "manager, coordinator", "actor": BY, **more},
    )


def test_the_copy_leaves_the_searches_the_counts_the_lists_and_the_reviews(two):
    conn, ids = two
    assert states.searchable_scope(ids) == ids and L.library_ids(ids) == ids
    assert _set(conn) is True and _set(conn) is False  # said once
    left = {"kept", "third"}
    assert (
        states.searchable_scope(ids) == left == L.library_ids(ids) == _selectable(*ids)
    )
    assert {r["document_id"] for r in L.all_rows(_scope(ids))} == left
    assert {e["id"] for e in library.library(conn)} == left
    assert kept_out_books.kept_out(conn) == {"copy": kept_out_books.COPY}
    assert corpus.counts(allowed_document_ids=ids)["COMPANY_STANDARD"]["loaded"] == 2
    picked = paper_picker.picker(_scope(ids))
    assert picked["total"] == 2
    counted = L.total(ids)
    assert (
        counted["documents"],
        counted["merged_files_kept"],
        counted["copies_set_aside"],
    ) == (2, 0, 1)
    for words in (
        counted["boundary"],
        picked["boundary"],
        chat_library_counts.counts(ids)["boundary"],
    ):
        assert (
            "1 copy of a paper held twice is not counted" in words
            and "merged" not in words
        )


def test_nothing_is_deleted_and_the_copy_still_opens(two):
    conn, ids = two
    _set(conn)
    assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 3
    assert states.searchable_scope(frozenset({"copy"})) == {
        "copy"
    }  # asked for by itself
    assert [r["document_id"] for r in L.all_rows(_scope({"copy"}))] == ["copy"]
    rows = {r["document_id"]: r["copies"] for r in L.all_rows(_scope(ids))}
    assert rows["third"] == [] and [
        (c["id"], c["difference"]) for c in rows["kept"]
    ] == [("copy", "manager, coordinator")]
    assert (
        document_copies.copies_of(conn, "kept", frozenset({"kept"})) == []
    )  # never named to one who may not open it


def test_taken_back_it_is_in_use_again_and_both_steps_are_on_record(two):
    conn, ids = two
    _set(conn)
    assert (
        document_copies.take_back(conn, "copy", actor=BY) is True
        and document_copies.take_back(conn, "copy", actor=BY) is False
    )
    assert states.searchable_scope(ids) == ids and _selectable(*ids) == ids
    said = [
        r[0]
        for r in conn.execute(
            "SELECT action FROM audit_events WHERE resource_id = 'copy' ORDER BY id"
        )
    ]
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
    assert (
        "copy" in states.searchable_scope(ids)
        and "copy" in L.library_ids(ids)
        and "copy" in _selectable(*ids)
    )
    assert "copy" not in kept_out_books.kept_out(conn)
    if "DELETE FROM documents" not in change:
        document_copies.take_back(conn, "copy", actor=BY)
        with pytest.raises(document_copies.NotACopy):
            _set(conn)


def test_a_chain_of_copies_or_a_paper_that_is_not_there_is_refused(two):
    conn, _ids = two
    _set(conn)
    for copy, kept in (
        ("third", "copy"),
        ("kept", "third"),
        ("copy", "third"),
        ("third", "third"),
        ("third", "nowhere"),
        ("nowhere", "third"),
    ):
        with pytest.raises(document_copies.NotACopy):
            document_copies.set_aside(conn, copy, kept, difference="", actor=BY)
    assert document_copies.aside(conn) == {"copy": "kept"}


def test_a_copy_waiting_for_confirmation_is_no_longer_asked_about(two):
    conn, ids = two
    _standard("held", uploader="u-eng")
    assert [r["id"] for r in company_standard_confirm.list_held()] == ["held"]
    document_copies.set_aside(conn, "held", "third", difference="", actor=BY)
    assert company_standard_confirm.list_held() == [] and "held" not in _selectable(
        *ids, "held"
    )


def test_the_dashboard_counts_the_paper_once_with_its_pages_and_passages(two):
    conn, ids = two
    fts_index.ensure_schema(conn)
    for i in ids:
        conn.execute(
            "INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, 1, 'one page', 8, 1)",
            (i,),
        )
    conn.commit()
    before = metrics.corpus(None)
    _set(conn)
    after = metrics.corpus(None)
    assert (before["documents"], after["documents"], after["copies_set_aside"]) == (
        3,
        2,
        1,
    )
    assert after["pages_extracted"] < before["pages_extracted"]
    assert (
        metrics.corpus(["copy", "third"])["documents"] == 2
    )  # the reader may not open the paper kept: nothing is hidden from them
    assert metrics.corpus(sorted(ids))["documents"] == 2


def _script():
    path = Path(__file__).resolve().parents[2] / "scripts" / "set_copies_aside.py"
    spec = importlib.util.spec_from_file_location("set_copies_aside", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_script_says_first_and_writes_only_when_told(two, tmp_path, capsys):
    conn, _ = two
    pairs = tmp_path / "pairs.json"
    pairs.write_text(
        json.dumps(
            [
                {"copy": "copy", "keep": "kept", "difference": ""},
                {"copy": "third", "keep": "gone", "difference": ""},
            ]
        )
    )
    db_file = str(settings.db_path)
    run = _script().main
    assert (
        run(["--db", db_file, "--pairs", str(pairs), "--dry-run"]) == 0
        and document_copies.aside(conn) == {}
    )
    said = json.loads(capsys.readouterr().out)
    assert [r["result"] for r in said["rows"]] == [
        "would be set aside",
        "refused: the paper to keep is not in the library",
    ]
    assert run(["--db", db_file, "--pairs", str(pairs), "--apply"]) == 0
    assert document_copies.aside(db.connect()) == {"copy": "kept"}
    assert run(["--db", db_file, "--pairs", str(pairs), "--take-back"]) == 0
    assert document_copies.aside(db.connect()) == {}
