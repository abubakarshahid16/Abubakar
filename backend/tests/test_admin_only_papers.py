"""New contract papers, prices and letters start closed to the teams (owner, 25 Dec 2026)."""

from __future__ import annotations

import pytest

from app import (
    access,
    admin,
    admin_access,
    admin_only_papers,
    classification,
    db,
    doc_router,
    document_register_list,
    document_register_store,
)
from app.config import settings
from tests.test_admin import grant_row, make_document, make_user, temp_storage, world  # noqa: F401

NEW, OLD = "2026-12-26T08:00:00+00:00", "2026-12-20T08:00:00+00:00"


def _paper(
    doc: str,
    name: str,
    *,
    kind: str | None = None,
    role: str | None = None,
    came: str = NEW,
) -> str:
    make_document(doc, name)
    conn = db.connect()
    with conn:
        conn.execute(
            "UPDATE documents SET uploaded_at = ?, indexed_at = ? WHERE id = ?",
            (came, came, doc),
        )
        conn.execute(
            "INSERT OR REPLACE INTO document_classification (document_id, document_role, register_kind, suggested_by) VALUES (?, ?, ?, 'test')",
            (doc, role, kind),
        )
    grant_row(doc, "Mechanical")
    grant_row(doc, "admin")
    return doc


def _open(user: str, doc: str) -> bool:
    return access.scope_for_user(user).may_read(doc)


@pytest.mark.parametrize(
    ("name", "kind", "role", "closed"),
    [
        ("Schedule C - Contract Price - Rev 07.pdf", None, "CONTRACT_DOCUMENT", True),
        ("Example Letter 0001.pdf", "letter", None, True),
        ("Example inquiry 0001.pdf", "iq", None, True),
        ("Example query 0001.pdf", "tq", None, False),
        ("123456A-9999-PDS-9999-0001_00.pdf", "contract", "CONTRACT_DOCUMENT", False),
        ("Example standard.pdf", "standard", "COMPANY_STANDARD", False),
    ],
)
def test_only_contract_papers_and_letters_start_closed(world, name, kind, role, closed):  # noqa: F811
    doc = _paper("doc_new", name, kind=kind, role=role)
    admin_only_papers.on_indexed(doc)
    assert _open(world["plain"], doc) is not closed
    assert _open(world["admin"], doc)


def test_a_paper_that_was_here_before_is_not_touched(world):  # noqa: F811
    doc = _paper("doc_old", "Example Letter 0002.pdf", kind="letter", came=OLD)
    admin_only_papers.on_indexed(doc)
    assert _open(world["plain"], doc)


def test_a_paper_the_administrator_opened_stays_open_when_it_is_read_again(world):  # noqa: F811
    doc = _paper("doc_new", "Example Letter 0003.pdf", kind="letter")
    admin_only_papers.on_indexed(doc)
    assert not _open(world["plain"], doc)
    admin.grant(
        admin.GrantRequest(document_id=doc, discipline="Mechanical"),
        {"id": world["admin"], "email": "boss@example.com"},
    )
    admin_only_papers.on_indexed(doc)
    assert _open(world["plain"], doc)


def put_together(whole: str, *parts: str, state: str = "written") -> None:
    """The papers become the parts of one merged file (`state` "duplicate": it repeats papers that are held)."""
    conn = db.connect()
    with conn:
        for n, part in enumerate(parts, 1):
            conn.execute(
                "INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, state, child_id, duplicate_of) "
                "VALUES (?, ?, ?, ?, 'test', 'part', ?, ?, ?)",
                (
                    whole,
                    n,
                    n,
                    n,
                    state,
                    part if state == "written" else None,
                    None if state == "written" else part,
                ),
            )


def _by_hand(world, doc: str, team: str = "Mechanical") -> None:  # noqa: F811
    admin.grant(
        admin.GrantRequest(document_id=doc, discipline=team),
        {"id": world["admin"], "email": "boss@example.com"},
    )


def test_a_letter_inside_a_merged_file_closes_the_file_too(world):  # noqa: F811
    whole = _paper("doc_whole", "merged.pdf")
    letter = _paper("doc_letter", "Example Letter 0004.pdf", kind="letter")
    query = _paper("doc_query", "Example query.pdf", kind="tq")
    put_together(whole, letter, query)
    admin_only_papers.on_indexed(letter)
    assert not any(_open(world["plain"], d) for d in (whole, letter, query))
    assert all(_open(world["admin"], d) for d in (whole, letter, query))
    said = (
        db.connect()
        .execute(
            "SELECT resource_id, detail FROM audit_events WHERE action = 'paper_starts_closed'"
        )
        .fetchall()
    )
    assert [tuple(r) for r in said] == [(whole, "letter")]


def test_a_new_part_of_a_file_that_was_here_before_changes_nothing(world):  # noqa: F811
    whole = _paper("doc_whole", "merged.pdf", came=OLD)
    letter = _paper("doc_letter", "Example Letter 0004.pdf", kind="letter")
    query = _paper("doc_query", "Example query.pdf", kind="tq", came=OLD)
    put_together(whole, letter, query)
    admin_only_papers.on_indexed(letter)
    assert all(_open(world["plain"], d) for d in (whole, letter, query))


@pytest.mark.parametrize("opened", ["doc_whole", "doc_query", "doc_letter"])
def test_what_an_administrator_opened_stays_open_with_its_file(world, opened):  # noqa: F811
    papers = [
        _paper("doc_whole", "merged.pdf"),
        _paper("doc_letter", "Example Letter.pdf", kind="letter"),
        _paper("doc_query", "Example query.pdf", kind="tq"),
    ]
    put_together(*papers)
    _by_hand(world, opened)
    admin_only_papers.on_indexed("doc_letter")
    assert all(_open(world["plain"], d) for d in papers)


def test_the_administrators_word_is_per_team_and_the_newest_counts(world):  # noqa: F811
    doc = _paper("doc_new", "Example Letter 0006.pdf", kind="letter")
    _by_hand(world, doc, "Civil Engineering")
    admin_access.change(
        admin_access.AccessChange(
            document_ids=[doc], user_id=world["plain"], open=True
        ),
        None,
    )
    admin_only_papers.on_indexed(doc)
    assert access.disciplines_for(doc) == [
        "Civil Engineering"
    ]  # Mechanical was the uploader's choice only
    assert _open(world["plain"], doc)  # opened for this person by name
    actor = {"id": world["admin"], "email": "boss@example.com"}
    admin.revoke_grant(
        admin.GrantRequest(document_id=doc, discipline="Civil Engineering"), actor
    )
    grant_row(doc, "Civil Engineering")
    admin_only_papers.on_indexed(doc)
    assert access.disciplines_for(doc) == []


def test_a_new_file_that_repeats_a_held_letter_closes(world):  # noqa: F811
    whole = _paper("doc_whole", "merged.pdf")
    held = _paper("doc_letter", "Example Letter 0004.pdf", kind="letter", came=OLD)
    put_together(whole, held, state="duplicate")
    admin_only_papers.on_indexed(whole)
    assert not _open(world["plain"], whole)
    assert _open(world["plain"], held)  # it was here before


def test_a_role_set_after_the_reading_closes_the_paper(world):  # noqa: F811
    doc = _paper("doc_new", "Volume 3 part 2.pdf")
    admin_only_papers.on_indexed(doc)
    assert _open(world["plain"], doc)
    assert classification.set_role(doc, "CONTRACT_DOCUMENT", only_if_unset=False)
    assert not _open(world["plain"], doc)


def test_a_file_split_earlier_closes_when_the_paper_it_repeats_becomes_a_contract_paper(
    world,
):  # noqa: F811
    whole = _paper("doc_whole", "merged.pdf")
    held = _paper("doc_held", "Volume 3 part 2.pdf", came=OLD)
    put_together(whole, held, state="duplicate")
    admin_only_papers.on_indexed(whole)
    assert _open(world["plain"], whole)
    classification.set_role(held, "CONTRACT_DOCUMENT", only_if_unset=False)
    assert not _open(world["plain"], whole)


def test_the_classification_form_closes_the_paper_too(world):  # noqa: F811
    doc = _paper("doc_new", "Volume 3 part 3.pdf")
    before = {"document_role": None}
    with db.connect() as conn:
        conn.execute(
            "UPDATE document_classification SET document_role = 'CONTRACT_DOCUMENT' WHERE document_id = ?",
            (doc,),
        )
    document_register_store.after_person_change(doc, before)
    assert not _open(world["plain"], doc)


@pytest.mark.parametrize(
    ("said", "closed"), [("contract", True), ("letter", True), ("datasheet", False)]
)
def test_a_type_a_person_sets_counts(world, said, closed):  # noqa: F811
    doc = _paper(
        "doc_new", "Example paper.pdf", kind="letter" if said == "datasheet" else None
    )
    doc_router.confirm(doc, said, world["admin"])
    assert _open(world["plain"], doc) is not closed
    admin_only_papers.on_indexed(doc)
    assert _open(world["plain"], doc) is not closed


def test_a_guess_about_the_type_does_not_keep_a_letter_open(world):  # noqa: F811
    doc = _paper("doc_new", "Example Letter 0009.pdf", kind="letter")
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO document_kinds (document_id, kind, state, routed_at) VALUES (?, 'drawing', 'suggested', ?)",
            (doc, NEW),
        )
    admin_only_papers.on_indexed(doc)
    assert not _open(world["plain"], doc)


def test_the_end_of_a_split_asks_about_the_file(world, monkeypatch):  # noqa: F811
    """The split file itself is never read: its split's end stands for the reading."""
    from app import merged_split, states

    whole = _paper("doc_whole", "merged.pdf")
    held = _paper("doc_letter", "Example Letter 0004.pdf", kind="letter", came=OLD)
    put_together(whole, held, state="duplicate")
    with db.connect() as conn:
        conn.execute(
            "UPDATE documents SET indexed_at = NULL, status = ? WHERE id = ?",
            (states.QUEUED, whole),
        )
        conn.execute(
            "INSERT INTO merged_pdf_plans (document_id, outcome, facts_json, checked_at) VALUES (?, 'merged', '{\"pages\": 1}', ?)",
            (whole, NEW),
        )
    monkeypatch.setattr(merged_split, "_still_running", lambda *_: True)
    monkeypatch.setattr(states, "check_transition", lambda *_: None)
    admin_only_papers.on_indexed(whole)
    assert _open(world["plain"], whole)  # the split is still running
    assert merged_split._finish(db.connect(), whole)
    assert not _open(world["plain"], whole)


def test_a_paper_that_is_not_read_yet_waits(world):  # noqa: F811
    doc = _paper("doc_new", "Example Letter 0007.pdf", kind="letter")
    with db.connect() as conn:
        conn.execute("UPDATE documents SET indexed_at = NULL WHERE id = ?", (doc,))
    admin_only_papers.on_indexed(doc)
    assert _open(world["plain"], doc)


@pytest.mark.parametrize("passages", [0, 1])
def test_the_end_of_the_reading_closes_a_letter_known_by_its_name(world, passages):  # noqa: F811
    from app import ingest, states

    doc = _paper("doc_new", "Example Letter 0008.pdf")
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM document_classification WHERE document_id = ?", (doc,)
        )
        conn.execute("DELETE FROM chunks WHERE document_id = ?", (doc,))
        conn.execute(
            "UPDATE documents SET status = ?, chunk_count = 0, embedded_count = 0, indexed_at = NULL WHERE id = ?",
            (states.PARTIALLY_SEARCHABLE, doc),
        )
    worker = ingest.IngestionWorker()
    if passages:  # one passage with its vector: the ordinary ending
        worker._recount_embedded = lambda _doc: None
        with db.connect() as conn:
            conn.execute(
                "UPDATE documents SET chunk_count = 1, embedded_count = 1 WHERE id = ?",
                (doc,),
            )
    worker._finish_if_embedded(doc)
    assert (
        db.connect()
        .execute("SELECT indexed_at FROM documents WHERE id = ?", (doc,))
        .fetchone()[0]
    )
    assert not _open(world["plain"], doc)


def test_the_switch_turns_it_off_and_a_failure_never_stops_the_reading(
    world, monkeypatch, caplog
):  # noqa: F811
    doc = _paper("doc_new", "Example Letter 0005.pdf", kind="letter")
    monkeypatch.setattr(settings, "contract_papers_admin_only", False)
    admin_only_papers.on_indexed(doc)
    assert _open(world["plain"], doc)
    monkeypatch.setattr(settings, "contract_papers_admin_only", True)
    monkeypatch.setattr(admin_only_papers, "_wants_admin", lambda *_: 1 / 0)
    admin_only_papers.on_indexed(doc)
    assert "could not be closed" in caplog.text


def test_a_second_copy_and_a_schedule_known_by_its_name_start_closed(
    world, monkeypatch
):  # noqa: F811
    from app import document_copies

    price = "Schedule C - Contract Price - Rev 07.pdf"
    first = _paper("doc_price1", price, role="CONTRACT_DOCUMENT")
    copy = _paper("doc_price2", price, role="CONTRACT_DOCUMENT")
    named = _paper("doc_named", "SCHEDULE Z - Att II - Example.pdf", kind="procedure")
    monkeypatch.setattr(document_copies, "aside", lambda _conn: {copy: first})
    for doc in (copy, named):
        admin_only_papers.on_indexed(doc)
        assert not _open(world["plain"], doc)


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("TQ-00070 - Schedule B clarification.pdf", "tq"),
        ("CFC-00090 Schedule C payment item.pdf", "cfc"),
        ("Door Schedule A.pdf", "drawing"),
        ("P and ID Schedule A.pdf", "pid"),
        ("Cable Schedule B.pdf", "datasheet"),
        ("Valve Schedule C.pdf", "list"),
        ("Pipe wall thickness schedule D.pdf", "calculation"),
    ],
)
def test_a_paper_with_a_schedule_of_its_own_stays_open(world, name, kind):  # noqa: F811
    doc = _paper("doc_own", name, kind=kind)
    admin_only_papers.on_indexed(doc)
    assert _open(world["plain"], doc)


def _reads_as_a_letter(doc: str) -> None:
    from app import letters

    with db.connect() as conn:
        letters.ensure(conn)
        conn.execute(
            "INSERT INTO letter_files (document_id, is_letter, reader, read_at) VALUES (?, 1, 1, ?)",
            (doc, NEW),
        )


def _register_has_read(doc: str, kind: str | None) -> None:
    with db.connect() as conn:
        conn.execute(
            "UPDATE document_classification SET register_evidence = '{}', register_kind = ? WHERE document_id = ?",
            (kind, doc),
        )


@pytest.mark.parametrize(
    ("kind", "guess", "closed"),
    [
        ("procedure", None, True),
        (None, "letter", True),
        ("transmittal", None, True),
        ("tq", None, False),
        ("cfc", "letter", False),
    ],
)
def test_a_paper_that_reads_as_a_letter_starts_closed(world, kind, guess, closed):  # noqa: F811
    doc = _paper("doc_reads", "Example paper 0009.pdf")
    if guess:
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO document_kinds (document_id, kind, state, routed_at) VALUES (?, ?, 'suggested', ?)",
                (doc, guess, NEW),
            )
    _reads_as_a_letter(doc)
    admin_only_papers.on_indexed(doc)
    assert _open(world["plain"], doc)  # the register has not said yet what it is
    _register_has_read(doc, kind)
    admin_only_papers.on_indexed(doc)
    assert _open(world["plain"], doc) is not closed


@pytest.mark.parametrize("name", ["SCHEDULE C - Example.pdf", "Example paper 0009.pdf"])
def test_a_company_standard_stays_open(world, name):  # noqa: F811
    doc = _paper("doc_s", name, role="COMPANY_STANDARD")
    _reads_as_a_letter(doc)
    _register_has_read(doc, "company_procedure")
    admin_only_papers.close_new_letters()
    admin_only_papers.on_indexed(doc)
    assert _open(world["plain"], doc)


def test_a_letter_that_could_not_be_closed_is_asked_again(world, monkeypatch):  # noqa: F811
    doc = _paper("doc_again", "Example paper 0009.pdf")
    old = _paper("doc_old", "Example paper 0001.pdf", came="2026-12-25T11:59:59")
    for d in (doc, old):
        _reads_as_a_letter(d)
        _register_has_read(d, "procedure")
    real = admin_only_papers.close_if_new
    monkeypatch.setattr(admin_only_papers, "close_if_new", lambda _doc: 1 / 0)
    admin_only_papers.close_new_letters()
    assert _open(world["plain"], doc)
    monkeypatch.setattr(admin_only_papers, "close_if_new", real)
    admin_only_papers.close_new_letters()
    assert not _open(world["plain"], doc) and _open(world["plain"], old)


def test_a_letter_whose_reading_failed_starts_closed(world):  # noqa: F811
    doc = _paper("doc_failed", "Example paper 0009.pdf")
    with db.connect() as conn:
        conn.execute(
            "UPDATE documents SET status = 'failed', indexed_at = NULL WHERE id = ?",
            (doc,),
        )
    _reads_as_a_letter(doc)
    admin_only_papers.close_new_letters()
    assert not _open(world["plain"], doc)


def test_a_loose_sheet_of_a_merged_contract_starts_as_open_as_before(world):  # noqa: F811
    """The Documents page calls it the contract's; who may open it is decided without that guess."""
    whole = _paper("doc_whole", "all of it.pdf")
    sheet = _paper("doc_sheet", "Widget sheet.pdf", role="CONTRACT_DOCUMENT")
    with db.connect() as conn:
        conn.execute("INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, 1, '3 widgets, 40 mm', 16, 0)", (sheet,))
    put_together(whole, sheet)
    everything = access.unrestricted_scope().allowed_document_ids
    assert document_register_list._kinds(db.connect(), {sheet}, everything) == {sheet: "contract"}
    admin_only_papers.on_indexed(sheet)
    assert _open(world["plain"], sheet)
