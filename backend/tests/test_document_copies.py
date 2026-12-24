"""A paper held twice (`app/document_copies.py`): one file is used and shown, the other set aside and never lost. Invented papers only."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import (
    access,
    chat_db_tools,
    chat_library_counts,
    company_standard_confirm,
    corpus,
    db,
    document_copies,
    fts_index,
    main,
    metrics,
    paper_picker,
    standards,
    states,
    technical_query_contracts,
    vector_store,
)
from app import document_register_list as L
from app.aim_review import kept_out_books, library
from app.config import settings
from app.main import app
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
        "UPDATE documents SET status = 'partially_searchable' WHERE id = 'kept'",
        "UPDATE document_classification SET document_role = 'CONTRACT_DOCUMENT' WHERE document_id = 'kept'",
        "UPDATE document_classification SET document_role = NULL WHERE document_id = 'kept'",
        "UPDATE standard_requirements SET superseded_at = '2026-12-24' WHERE standard_document_id = 'kept'",
    ],
)
def test_the_copy_is_in_use_again_when_the_kept_file_cannot_stand_in(two, change):
    conn, ids = two
    _rule(conn, "copy")
    _rule(conn, "kept")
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


@pytest.mark.parametrize("why", ["attachment", "held out", "being split"])
def test_the_copy_is_in_use_again_when_the_app_keeps_the_kept_file_out_of_use(
    two, monkeypatch, why
):
    from app import correspondence_store, merged_state, technical_queries

    conn, _ids = two
    _set(conn)
    kept = {
        "attachment": (technical_queries, "unfiled_attachment_ids"),
        "held out": (correspondence_store, "held_out_ids"),
        "being split": (merged_state, "never_books"),
    }[why]
    monkeypatch.setattr(*kept, lambda _c: frozenset({"kept"}))
    assert document_copies.aside(conn) == {}
    assert "itself kept out of use" in document_copies.back_in_use(conn)["copy"]
    document_copies.take_back(conn, "copy", actor=BY)
    with pytest.raises(document_copies.NotACopy, match="itself kept out of use"):
        _set(conn)


@pytest.mark.parametrize(
    ("copy", "kept", "refused"),
    [
        (("SCHEDULE A Rev 08.pdf", None), ("SCHEDULE A Rev 07.pdf", None), True),
        (("one.pdf", "Rev 08"), ("two.pdf", "7"), True),
        (("one.pdf", "Rev 08"), ("two.pdf", "8"), False),
        (("SCHEDULE A Rev 08.pdf", None), ("two.pdf", "08"), False),
        (("one.pdf", "2"), ("two.pdf", None), False),
        (("one.pdf", "0"), ("two.pdf", "00"), False),
    ],
)
def test_another_revision_is_no_copy(two, copy, kept, refused):
    conn, _ids = two
    with conn:
        for i, (name, revision) in (("copy", copy), ("kept", kept)):
            conn.execute("UPDATE documents SET filename = ? WHERE id = ?", (name, i))
            conn.execute(
                "UPDATE document_classification SET revision = ?, document_role = 'CONTRACT_DOCUMENT' WHERE document_id = ?",
                (revision, i),
            )
    why = document_copies.refusal(conn, "copy", "kept")
    assert ("is revision" in why) if refused else why is None


def test_the_paper_is_found_by_the_file_name_of_its_copy(two):
    conn, ids = two
    with conn:
        conn.execute(
            "UPDATE documents SET filename = 'client issue.pdf' WHERE id = 'copy'"
        )
    _set(conn)
    rows = L.listing(_scope(ids), q="client issue")["rows"]
    assert [r["document_id"] for r in rows] == ["kept"]


def test_the_share_of_the_copys_words_that_stand_in_the_kept_file(two):
    conn, _ids = two
    with conn:
        conn.execute("DELETE FROM pages WHERE document_id IN ('copy', 'kept')")
        conn.executemany(
            "INSERT INTO pages(document_id, page_no, text, char_count, batch_no) VALUES (?, 1, ?, 9, 1)",
            [("copy", "One two two three."), ("kept", "one two other words three")],
        )
    assert document_copies.words_shared(conn, "copy", "kept") == 75
    with conn:
        conn.execute("DELETE FROM pages WHERE document_id = 'copy'")
    assert document_copies.words_shared(conn, "copy", "kept") is None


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


def _rule(conn, paper, n=0):
    conn.execute(
        "INSERT INTO standard_requirements (id, standard_document_id, requirement_text, created_at, updated_at) VALUES (?, ?, 'It shall be so.', '2026-12-01', '2026-12-01')",
        (f"rule-{paper}-{n}", paper),
    )
    conn.commit()


def test_a_kept_file_without_the_copys_rules_is_refused_and_the_state_says_why(two):
    conn, _ids = two
    _rule(conn, "copy")
    with pytest.raises(document_copies.NotACopy, match="less than half"):
        _set(conn)
    _rule(conn, "kept")
    _set(conn)
    assert document_copies.back_in_use(conn) == {}
    conn.execute("UPDATE documents SET status = 'failed' WHERE id = 'kept'")
    assert document_copies.back_in_use(conn) == {
        "copy": "the paper to keep cannot be searched yet"
    }


def test_a_kept_file_with_clearly_fewer_rules_is_refused_and_a_new_reading_does_not_bring_the_copy_back(
    two,
):
    conn, _ids = two
    for i in range(10):
        _rule(conn, "copy", i)
    for i in range(8):
        _rule(conn, "kept", i)
    with pytest.raises(document_copies.NotACopy, match="8 rules and the copy 10"):
        _set(conn)
    _rule(conn, "kept", 8)
    _set(conn)
    conn.execute(
        "DELETE FROM standard_requirements WHERE id IN ('rule-kept-0', 'rule-kept-1', 'rule-kept-2')"
    )
    assert document_copies.aside(conn) == {"copy": "kept"}
    conn.execute(
        "DELETE FROM standard_requirements WHERE id IN ('rule-kept-3', 'rule-kept-4')"
    )
    assert document_copies.aside(conn) == {}


def test_the_kept_file_must_be_found_under_the_copys_number(two):
    conn, _ids = two
    conn.execute(
        "UPDATE document_classification SET document_number = 'ZZZS-X-001' WHERE document_id = 'copy'"
    )
    with pytest.raises(document_copies.NotACopy, match="would not find"):
        _set(conn)
    conn.execute(
        "UPDATE document_classification SET document_number = 'ZZZS X 001' WHERE document_id = 'kept'"
    )
    assert _set(conn) is True


@pytest.mark.parametrize("role", ["COMPANY_STANDARD", None])
def test_a_standard_is_not_lost_when_only_its_file_name_carries_the_number(two, role):
    conn, _ids = two
    conn.execute("UPDATE document_classification SET document_role = ?", (role,))
    conn.execute("UPDATE documents SET filename = 'API 610.pdf' WHERE id = 'copy'")
    conn.execute("UPDATE documents SET filename = 'scan 14.pdf' WHERE id = 'kept'")
    with pytest.raises(document_copies.NotACopy, match="would not find"):
        _set(conn)
    conn.execute("UPDATE documents SET filename = 'API 610 (1).pdf' WHERE id = 'kept'")
    assert _set(conn) is True and document_copies.aside(conn) == {"copy": "kept"}
    conn.execute(
        "UPDATE documents SET filename = 'API 611.pdf' WHERE id = 'kept'"
    )  # a later change: the copy is in use again
    assert document_copies.aside(conn) == {}
    assert document_copies.back_in_use(conn) == {"copy": document_copies.NOT_FOUND}


def test_what_a_contractor_sent_is_refused_and_a_pair_on_record_is_not_asked_for_its_rules_again(
    two,
):
    conn, _ids = two
    for i in range(10):
        _rule(conn, "copy", i)
        _rule(conn, "kept", i)
    _set(conn)
    conn.execute(
        "DELETE FROM standard_requirements WHERE id IN ('rule-kept-0', 'rule-kept-1', 'rule-kept-2')"
    )
    assert document_copies.refusal(conn, "copy", "kept") is None
    conn.execute(
        "UPDATE document_classification SET document_role = 'CONTRACTOR_SUBMITTAL'"
    )
    assert "not for what a contractor sent" in document_copies.refusal(
        conn, "third", "kept"
    )


def test_a_contract_held_twice_is_searched_and_counted_once(two, monkeypatch):
    conn, ids = two
    conn.execute(
        "UPDATE document_classification SET document_role = 'CONTRACT_DOCUMENT'"
    )
    conn.commit()
    _set(conn)
    searched = []
    monkeypatch.setattr(
        technical_query_contracts,
        "together",
        lambda _q, papers: searched.append(set(papers)) or [],
    )
    technical_query_contracts.search_all("Which paint?", ids)
    assert searched == [{"kept", "third"}]
    assert set(technical_query_contracts.contract_ids(ids)) == ids
    assert technical_query_contracts.contracts_in_use(ids) == ["kept", "third"]


def test_every_step_that_takes_new_sources_reads_the_contracts_in_use():
    """`contract_ids` answers what a paper is (permission, an old citation); it would bring both files of one paper into a search."""
    import inspect

    from app import technical_query_agent, technical_query_clause_exists, technical_query_design_duty, technical_query_direct

    for step in (technical_query_design_duty.prepare, technical_query_clause_exists.check, technical_query_direct.in_force):
        said = inspect.getsource(step)
        assert "contracts_in_use(" in said and "contract_ids(" not in said
    assert inspect.getsource(technical_query_agent).count("contracts_in_use(self.readable)") == 2


def test_the_history_of_a_standard_still_shows_the_copy_that_was_asked_for(two):
    conn, ids = two
    _set(conn)
    assert [
        r["id"] for r in standards.revision_history("copy", allowed_document_ids=ids)
    ] == ["copy"]


def test_a_search_inside_the_copy_still_finds_it(two, monkeypatch):
    conn, ids = two
    fts_index.ensure_schema(conn)
    for i in ids:
        conn.execute(
            "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash)"
            " VALUES (?, ?, 'x.pdf', 0, 1, 1, 'The flange gasket shall be spiral wound.', 9, ?)",
            (f"c-{i}", i, i),
        )
        conn.commit()
        fts_index.index_document(i)
    _set(conn)

    def found(**more):
        return {
            h["document_id"]
            for h in fts_index.search("flange gasket", allowed_document_ids=ids, **more)
        }

    assert found() == {"kept", "third"}
    assert found(document_id="copy") == {"copy"}
    assert (
        fts_index.search(
            "flange gasket", allowed_document_ids=ids - {"copy"}, document_id="copy"
        )
        == []
    )  # never wider than the reader's scope
    asked = []
    monkeypatch.setattr(vector_store, "backend", lambda: ("sqlite_vec", None))
    monkeypatch.setattr(
        vector_store, "_sqlite_vec_search", lambda *a, **k: asked.append((a, k)) or []
    )
    vector_store.search(
        lambda: None, limit=5, allowed_document_ids=ids, document_id="copy"
    )
    vector_store.search(lambda: None, limit=5, allowed_document_ids=ids)
    assert ["copy" in str(a) for a in asked] == [True, False]


def test_every_list_and_figure_shows_the_paper_once(two):
    conn, ids = two
    _set(conn)
    left = {"kept", "third"}
    scope = _scope(ids)
    assert {s["id"] for s in standards.list_standards(allowed_document_ids=ids)} == left
    assert main.review_dashboard_figures(scope)["standards_available"] == 2
    assert sum(corpus._family_counts(allowed_document_ids=ids).values()) == 2
    assert {r["id"] for r in chat_db_tools._documents(ids)[0]} == left
    assert (
        technical_query_contracts.standard_ids(ids) == ids
    )  # what a paper is: a reply that cites the copy keeps its source
    app.dependency_overrides[access.current_scope] = lambda: scope
    try:
        client = TestClient(app)
        listed = client.get("/api/documents")
        assert {d["id"] for d in listed.json()} == left
        assert listed.headers["X-Total-Count"] == "2"
    finally:
        app.dependency_overrides.pop(access.current_scope, None)
    assert {
        s["id"] for s in standards.list_standards(allowed_document_ids=ids - {"kept"})
    } == {
        "copy",
        "third",
    }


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

    def run(*more, given=pairs):
        code = _script().main(["--db", db_file, "--pairs", str(given), *more])
        return code, json.loads(capsys.readouterr().out)

    code, said = run("--dry-run")
    assert code == 1 and document_copies.aside(conn) == {}
    assert [r["result"] for r in said["rows"]] == [
        "would be set aside",
        "refused: the paper to keep is not in the library",
    ]
    assert said["rows"][0]["the_kept"] == {
        "file": "kept.pdf",
        "number": None,
        "revision": None,
        "status": "ready",
        "pages": 3,
        "role": "COMPANY_STANDARD",
        "rules": 0,
        "rules_a_person_confirmed": 0,
        "numbers_read": [],
        "findings": 0,
    }
    assert (
        run("--apply")[0] == 1 and document_copies.aside(db.connect()) == {}
    )  # one refused pair: nothing is written
    good = tmp_path / "good.json"
    good.write_text(json.dumps([{"copy": "copy", "keep": "kept", "difference": ""}]))
    assert run("--apply", given=good)[0] == 0
    assert document_copies.aside(db.connect()) == {"copy": "kept"}
    assert run("--state")[1]["set_aside"] == 1
    other = tmp_path / "other.json"
    other.write_text(json.dumps([{"copy": "copy", "keep": "third", "difference": ""}]))
    assert run("--take-back", given=other)[0] == 1 and document_copies.aside(
        db.connect()
    )
    assert run("--take-back", given=good)[0] == 0
    assert document_copies.aside(db.connect()) == {}


@pytest.mark.parametrize(
    "pairs",
    [
        [
            {"copy": "copy", "keep": "kept", "difference": ""},
            {"copy": "kept", "keep": "third", "difference": ""},
        ],
        [
            {"copy": "copy", "keep": "kept", "difference": ""},
            {"copy": "copy", "keep": "third", "difference": ""},
        ],
        [
            {"copy": "copy", "keep": "kept", "difference": ""},
            {"copy": "third", "keep": "kept"},
        ],
    ],
)
def test_a_list_with_a_fault_is_refused_whole(two, tmp_path, pairs, capsys):
    given = tmp_path / "pairs.json"
    given.write_text(json.dumps(pairs))
    for mode in ("--dry-run", "--apply"):
        assert (
            _script().main(["--db", str(settings.db_path), "--pairs", str(given), mode])
            == 1
        )
    assert (
        "list_refused" in capsys.readouterr().out
        and document_copies.aside(db.connect()) == {}
    )


def test_a_database_without_the_table_is_said_and_never_breaks(two):
    conn, ids = two
    conn.execute("DROP TABLE document_copies")
    assert document_copies.aside(conn) == {} == document_copies.back_in_use(conn)
    assert "no table for copies" in document_copies.refusal(conn, "copy", "kept")
