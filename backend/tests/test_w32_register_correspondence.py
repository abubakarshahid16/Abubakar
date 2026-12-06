"""Live walk finding W32 (6 Dec 2026): the register said "could not be read" in Discipline, Status, Date and Originator for every
technical query and CFC paper.

Those fields are either not on such a paper (an issue status, a discipline: a deliverable's title block) or known from the technical
query record (the date received, the status, the sender of its first e-mail, its department). Now:
- a correspondence paper linked to a query the person may see takes Date, Status, Originator (and Discipline when the query has a
  department) from the query record, and says so (`where`: "technical query record (...)");
- a field this kind of paper does not carry, still empty, says "not on this kind of paper", never "could not be read";
- "could not be read" stays where a read was tried on a field the paper carries and failed (a letter's date), and on every other kind;
- a query the person may not see gives nothing (rule 5: intersection only).
Invented values only.
"""

from __future__ import annotations

import json

import pytest

from app import access, correspondence_store, db, technical_queries
from app import document_register_list as L
from app.config import settings
from app.db import connect

NOW = "2026-12-06T08:00:00Z"
NOT_READ = {"read": False, "why": "no Date line on the first page", "reader": "t"}
EVIDENCE = json.dumps(
    dict.fromkeys(
        ("discipline", "originator", "issue_status", "document_date"), NOT_READ
    )
)


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    monkeypatch.setattr(settings, "technical_queries_enabled", True)
    db.reset_connection()
    db.init_db()
    technical_queries.ensure_schema()
    with connect() as conn:
        correspondence_store.ensure(conn)
    yield
    db.reset_connection()


def _user(uid: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT OR IGNORE INTO users (id,email,display_name,password_hash,created_at) VALUES (?,?,?,?,?)",
            (uid, f"{uid}@example.test", uid, "h", NOW),
        )


def _doc(doc_id: str, register_kind: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,?,'ready',?)",
            (doc_id, f"INV-{doc_id}.pdf", f"sha-{doc_id}", f"/x/{doc_id}", NOW),
        )
        c.execute(
            "INSERT INTO document_classification (document_id, register_kind, register_evidence, suggested_by)"
            " VALUES (?,?,?,'rules')",
            (doc_id, register_kind, EVIDENCE),
        )


def _query(
    qid: str,
    *,
    owner: str = "eng1",
    status: str = "awaiting_review",
    department: str | None = None,
    sender: str = "sender@contractor.invalid",
    contractor: str | None = None,
) -> None:
    _user(owner)
    with connect() as c:
        c.execute(
            "INSERT INTO technical_queries (id, owner_user_id, department, contractor_name, subject, status, received_at,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                qid,
                owner,
                department,
                contractor,
                "Invented subject",
                status,
                "2026-11-20T09:30:00Z",
                NOW,
                NOW,
            ),
        )
        for n, (who, when) in enumerate(
            (
                (sender, "2026-11-20T09:30:00Z"),
                ("later@contractor.invalid", "2026-11-22T10:00:00Z"),
            )
        ):
            c.execute(
                "INSERT INTO query_messages (id, query_id, provider, provider_message_id, from_address, to_addresses,"
                " cc_addresses, subject, body, received_at, is_inbound, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,1,?)",
                (
                    f"{qid}-m{n}",
                    qid,
                    "gmail",
                    f"{qid}-p{n}",
                    who,
                    "[]",
                    "[]",
                    "s",
                    "b",
                    when,
                    NOW,
                ),
            )


def _link(doc_id: str, qid: str, kind: str = "TQ") -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO correspondence_items (document_id, kind, state, query_id, read_from, recogniser_version,"
            " recognised_at) VALUES (?,?,?,?,?,?,?)",
            (doc_id, kind, "open", qid, "file name", "t", NOW),
        )


def _attach(doc_id: str, qid: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO query_attachments (id, message_id, filename, media_type, size_bytes, document_id, created_at)"
            " VALUES (?,?,?,?,1,?,?)",
            (
                f"att-{doc_id}",
                f"{qid}-m0",
                f"INV-{doc_id}.pdf",
                "application/pdf",
                doc_id,
                NOW,
            ),
        )


def _rows(scope) -> dict[str, dict]:
    return {r["document_id"]: r for r in L.all_rows(scope)}


def _admin(ids) -> access.AccessScope:
    return access.AccessScope(
        user_id=None, allowed_document_ids=frozenset(ids), unrestricted=True
    )


def test_a_linked_query_paper_takes_date_status_and_originator_from_the_query_record_and_says_so():
    _doc("tq1", "tq")
    _query("q1")
    _link("tq1", "q1")
    row = _rows(_admin({"tq1"}))["tq1"]
    assert (row["date"], row["status"], row["originator"]) == (
        "2026-11-20",
        "Query: Awaiting review",
        "sender@contractor.invalid",
    )
    assert row["where"]["date"] == "technical query record (date received)"
    assert row["where"]["status"] == "technical query record (its status)"
    assert (
        row["where"]["originator"]
        == "technical query record (sender of its first e-mail)"
    )
    assert not {"date", "status", "originator"} & set(row["flags"])
    # no department on the query: Discipline is not on such a paper - "not on this kind of paper", never "could not be read"
    assert (
        row["discipline"] is None
        and row["flags"]["discipline"]["words"] == "not on this kind of paper"
    )


def test_the_query_department_fills_discipline():
    _doc("tq1", "tq")
    _query("q1", department="Invented mechanical")
    _link("tq1", "q1")
    row = _rows(_admin({"tq1"}))["tq1"]
    assert (
        row["discipline"] == "Invented mechanical"
        and row["where"]["discipline"] == "technical query record (department)"
    )


def test_a_query_attachment_is_linked_through_its_message():
    _doc("cfc1", "cfc")
    _query("q2", status="received")
    _attach("cfc1", "q2")
    row = _rows(_admin({"cfc1"}))["cfc1"]
    assert (row["date"], row["status"]) == ("2026-11-20", "Query: Received")


def test_an_unlinked_correspondence_paper_says_nothing_for_what_it_does_not_carry_and_could_not_be_read_for_the_rest():
    _doc("cfc2", "cfc")
    row = _rows(_admin({"cfc2"}))["cfc2"]
    assert {
        f: row["flags"][f]["words"] for f in ("status", "discipline")
    } == dict.fromkeys(("status", "discipline"), "not on this kind of paper")
    assert (
        row["flags"]["date"]["words"] == "could not be read"
    )  # carried, read tried, failed
    assert row["flags"]["originator"]["words"] == "could not be read"


def test_any_other_kind_keeps_could_not_be_read():
    _doc("ds1", "datasheet")
    row = _rows(_admin({"ds1"}))["ds1"]
    assert {
        f: row["flags"][f]["words"]
        for f in ("discipline", "originator", "status", "date")
    } == dict.fromkeys(
        ("discipline", "originator", "status", "date"), "could not be read"
    )


def test_a_query_the_person_may_not_see_gives_nothing_its_owner_sees_it():
    _doc("tq1", "tq")
    _query("q1", owner="eng1")
    _link("tq1", "q1")
    _user("eng2")
    other = access.AccessScope(user_id="eng2", allowed_document_ids=frozenset({"tq1"}))
    row = _rows(other)["tq1"]
    assert row["date"] is None and row["flags"]["date"]["words"] == "could not be read"
    assert row["status"] is None and row["flags"]["status"]["state"] == "not_applicable"
    owner = access.AccessScope(user_id="eng1", allowed_document_ids=frozenset({"tq1"}))
    assert _rows(owner)["tq1"]["date"] == "2026-11-20"
    assert (
        _rows(access.AccessScope(user_id="eng2", allowed_document_ids=frozenset()))
        == {}
    )


def test_a_value_the_paper_or_an_engineer_gave_is_never_replaced_by_the_query_record():
    _doc("tq1", "tq")
    with connect() as c:
        c.execute(
            "UPDATE document_classification SET document_date = '2026-10-01' WHERE document_id = 'tq1'"
        )
    _query("q1")
    _link("tq1", "q1")
    row = _rows(_admin({"tq1"}))["tq1"]
    assert (
        row["date"] == "2026-10-01"
        and row["where"].get("date") != "technical query record (date received)"
    )


def test_the_listing_counts_no_could_not_be_read_for_what_correspondence_does_not_carry():
    _doc("cfc2", "cfc")
    _doc("ds1", "datasheet")
    body = L.listing(_admin({"cfc2", "ds1"}))
    assert (
        body["not_read"]["status"] == 1 and body["not_read"]["discipline"] == 1
    )  # the datasheet only


def test_the_query_contractor_name_is_the_originator_and_the_sender_is_in_the_hover_text():
    _doc("tq1", "tq")
    _query("q1", contractor="Invented Contractor Ltd")
    _link("tq1", "q1")
    row = _rows(_admin({"tq1"}))["tq1"]
    assert row["originator"] == "Invented Contractor Ltd"
    assert (
        row["where"]["originator"]
        == "technical query record (contractor; sender: sender@contractor.invalid)"
    )


def test_with_technical_queries_off_the_query_record_fills_nothing(monkeypatch):
    monkeypatch.setattr(settings, "technical_queries_enabled", False)
    _doc("tq1", "tq")
    _query("q1")
    _link("tq1", "q1")
    row = _rows(_admin({"tq1"}))["tq1"]
    assert (row["date"], row["status"], row["originator"]) == (None, None, None)
    assert row["flags"]["date"]["words"] == "could not be read"


def test_a_date_an_engineer_set_then_cleared_stays_empty_the_query_record_never_refills_it():
    from app import document_register_store

    _doc("tq1", "tq")
    _query("q1")
    _link("tq1", "q1")
    document_register_store.set_field("tq1", "date", "2026-10-01", None)
    assert _rows(_admin({"tq1"}))["tq1"]["date"] == "2026-10-01"
    document_register_store.set_field("tq1", "date", None, None)
    row = _rows(_admin({"tq1"}))["tq1"]
    assert row["date"] is None
    assert row["where"].get("date") != "technical query record (date received)"
    # a field an engineer cleared is a choice, never "not on this kind of paper" refilled either: Status cleared stays empty too
    document_register_store.set_field("tq1", "status", "IFR", None)
    document_register_store.set_field("tq1", "status", None, None)
    row = _rows(_admin({"tq1"}))["tq1"]
    assert (
        row["status"] is None
        and row["flags"].get("status", {}).get("state") != "not_applicable"
    )
