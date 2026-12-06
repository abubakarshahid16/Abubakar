"""W38: the register's Originator column is a company or a person, never a placeholder or an address (live walk of 6 Dec 2026: 55
query rows showed "library upload", 112 showed "Name <address>"). The contractor's name first; else the display name of the sender
of the first e-mail, without the address; a placeholder or a bare address gives nothing (the page then says its plain reason, as for
a paper with no query); a value set or cleared by hand is never refilled. Invented values only."""

from __future__ import annotations

import pytest

from app import correspondence_queue as CQ
from app import document_register_list as L
from app.db import connect
from tests.test_w32_register_correspondence import (  # noqa: F401 - temp_db is an autouse fixture
    _admin,
    _doc,
    _link,
    _query,
    _rows,
    temp_db,
)


@pytest.mark.parametrize(
    ("sender", "want"),
    [
        ("Invented Sender <sender@contractor.invalid>", "Invented Sender"),
        ('"Sender, Invented" <s@contractor.invalid>', "Sender, Invented"),
        ("sender@contractor.invalid", None),
        ("<sender@contractor.invalid>", None),
        ("Invented Sender", "Invented Sender"),
        ("library upload", None),
        ("Library Upload", None),
        ("", None),
        (None, None),
    ],
)
def test_sender_name_is_a_name_never_an_address_or_the_placeholder(sender, want):
    assert L.sender_name(sender) == want


def test_the_placeholder_is_the_one_the_query_maker_writes():
    assert CQ.LIBRARY_SENDER == "library upload"
    assert (
        L.sender_name(CQ.LIBRARY_SENDER) is None
    )  # the same constant, not a second copy of the word


def test_a_query_made_from_a_library_paper_gives_no_originator_and_says_why():
    _doc("tq1", "tq")
    _query("q1", sender=CQ.LIBRARY_SENDER)
    _link("tq1", "q1")
    row = _rows(_admin({"tq1"}))["tq1"]
    assert row["originator"] is None and "originator" not in row["where"]
    assert row["date"] == "2026-11-20"  # the rest of the query record still fills
    assert row["flags"]["originator"][
        "words"
    ]  # a plain reason is shown, as for a paper with no query


def test_a_bare_address_gives_no_originator_and_a_display_name_gives_the_name_only():
    _doc("tq1", "tq")
    _doc("tq2", "tq")
    _query("q1", sender="sender@contractor.invalid")
    _query("q2", sender="Invented Sender <sender@contractor.invalid>")
    _link("tq1", "q1")
    _link("tq2", "q2")
    rows = _rows(_admin({"tq1", "tq2"}))
    assert rows["tq1"]["originator"] is None
    assert (
        rows["tq2"]["originator"] == "Invented Sender"
        and "@" not in rows["tq2"]["originator"]
    )


def test_the_contractor_name_wins_over_the_sender():
    _doc("tq1", "tq")
    _query("q1", contractor="Invented Contractor Ltd", sender=CQ.LIBRARY_SENDER)
    _link("tq1", "q1")
    row = _rows(_admin({"tq1"}))["tq1"]
    assert row["originator"] == "Invented Contractor Ltd"
    assert "library upload" not in row["where"]["originator"]


def test_only_the_first_email_gives_the_sender():
    # the first e-mail is the placeholder; the later one is a real sender: the later one is not "the sender of its first e-mail"
    _doc("tq1", "tq")
    _query(
        "q1", sender=CQ.LIBRARY_SENDER
    )  # its second message is from "later@contractor.invalid"
    with connect() as c:
        c.execute(
            "UPDATE query_messages SET from_address = ? WHERE id = ?",
            ("Later Person <l@contractor.invalid>", "q1-m1"),
        )
    _link("tq1", "q1")
    assert (
        _rows(_admin({"tq1"}))["tq1"]["originator"] is None
    )  # taking the later sender would give "Later Person"


def test_an_originator_cleared_by_hand_is_never_refilled():
    from app import document_register_store

    _doc("tq1", "tq")
    _query("q1", sender="Invented Sender <s@contractor.invalid>")
    _link("tq1", "q1")
    assert _rows(_admin({"tq1"}))["tq1"]["originator"] == "Invented Sender"
    document_register_store.set_field("tq1", "originator", "Typed By Hand Ltd", None)
    assert _rows(_admin({"tq1"}))["tq1"]["originator"] == "Typed By Hand Ltd"
    document_register_store.set_field("tq1", "originator", None, None)
    assert _rows(_admin({"tq1"}))["tq1"]["originator"] is None
