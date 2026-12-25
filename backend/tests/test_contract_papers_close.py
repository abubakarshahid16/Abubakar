"""One press closes the contract papers, prices and letters that were here before; one press takes it back (owner, 25 Dec 2026)."""

from __future__ import annotations

import pytest

from app import access, admin, db, document_register_list
from tests.test_admin import (
    auth_headers,
    call,
    client,
    grant_row,
    make_user,
    temp_storage,
    world,
)  # noqa: F401
from tests.test_admin_only_papers import _paper, put_together

URL = "/api/admin/contract-papers"


def _open(user: str, *docs: str) -> list[bool]:
    scope = access.scope_for_user(user)
    return [scope.may_read(d) for d in docs]


def _rows() -> set[tuple]:
    return {
        tuple(r)
        for r in db.connect().execute(
            "SELECT document_id, role_id, permission, granted_at, granted_by FROM document_role_access"
        )
    }


@pytest.fixture
def boss(world):  # noqa: F811
    return auth_headers(world["admin"])


@pytest.fixture
def library(world):  # noqa: F811
    _paper(
        "doc_price",
        "Schedule C - Contract Price - Rev 07.pdf",
        role="CONTRACT_DOCUMENT",
    )
    _paper("doc_letter", "Example Letter 0001.pdf", kind="letter")
    _paper("doc_query", "Example query 0001.pdf", kind="tq")
    _paper("doc_std", "Example standard.pdf", kind="standard", role="COMPANY_STANDARD")
    _paper("doc_odd", "Example paper.pdf", role="CONTRACT_DOCUMENT")
    _paper("doc_mail", "mail of the day.pdf")
    put_together("doc_mail", "doc_letter", "doc_query")
    return ["doc_price", "doc_letter", "doc_query", "doc_std", "doc_mail"]


def _items(client, boss):  # noqa: F811
    return {i["document_id"]: i for i in client.get(URL, headers=boss).json()["items"]}


def test_it_proposes_the_papers_and_the_file_that_shows_one(client, library, boss):  # noqa: F811
    got = _items(client, boss)
    assert {d: got[d]["why"] for d in ("doc_price", "doc_letter", "doc_mail")} == {
        "doc_price": "contract",
        "doc_letter": "letter",
        "doc_mail": "file",
    }
    assert all(got[d]["suggested"] for d in ("doc_price", "doc_letter", "doc_mail"))
    assert not {"doc_query", "doc_std", "doc_1"} & set(got)
    assert got["doc_mail"]["stay_open"] == 1 and got["doc_mail"]["disciplines"] == [
        "Mechanical"
    ]


def test_closing_leaves_the_queries_inside_the_merged_file_open(
    client, world, library, boss
):  # noqa: F811
    asked = ["doc_price", "doc_letter", "doc_mail"]
    r = call(client, "POST", f"{URL}/close", {"document_ids": asked}, boss)
    assert r.status_code == 200 and r.json()["documents"] == 3
    assert _open(world["plain"], *library) == [False, False, True, True, False]
    assert _open(world["admin"], *library) == [True] * 5
    assert not {"doc_price", "doc_letter", "doc_mail"} & set(_items(client, boss))


def test_a_person_loses_the_paper_too(client, world, library, boss):  # noqa: F811
    guest = make_user("guest@example.com", ())
    call(
        client,
        "PUT",
        "/api/admin/access",
        {"document_ids": ["doc_price"], "user_id": guest, "open": True},
        boss,
    )
    assert _items(client, boss)["doc_price"]["people"] == 1
    call(client, "POST", f"{URL}/close", {"document_ids": ["doc_price"]}, boss)
    assert _open(guest, "doc_price") == [False]
    call(client, "POST", f"{URL}/reopen", None, boss)
    assert _open(guest, "doc_price") == [True]


def test_taking_it_back_brings_every_line_back_as_it_was(client, library, boss):  # noqa: F811
    before = _rows()
    call(client, "POST", f"{URL}/close", {"document_ids": ["doc_price"]}, boss)
    call(
        client,
        "POST",
        f"{URL}/close",
        {"document_ids": ["doc_letter", "doc_mail"]},
        boss,
    )
    assert client.get(URL, headers=boss).json()["last"]["documents"] == 2
    assert (
        call(client, "POST", f"{URL}/reopen", None, boss).json()["last"]["documents"]
        == 1
    )
    assert call(client, "POST", f"{URL}/reopen", None, boss).json()["last"] is None
    assert _rows() == before
    r = call(client, "POST", f"{URL}/reopen", None, boss)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nothing_to_take_back"


def test_a_part_that_was_closed_before_is_not_opened_by_taking_it_back(
    client, world, library, boss
):  # noqa: F811
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM document_role_access WHERE document_id = 'doc_query' AND role_id != 'role_admin' "
            "AND role_id NOT IN (SELECT id FROM roles WHERE kind = 'capability')"
        )
    before = _rows()
    call(
        client,
        "POST",
        f"{URL}/close",
        {"document_ids": ["doc_letter", "doc_mail"]},
        boss,
    )
    call(client, "POST", f"{URL}/reopen", None, boss)
    assert _rows() == before and _open(world["plain"], "doc_query") == [False]


def test_a_newer_word_of_the_administrator_stands(client, world, library, boss):  # noqa: F811
    call(
        client,
        "POST",
        f"{URL}/close",
        {"document_ids": ["doc_price", "doc_letter"]},
        boss,
    )
    said = {"document_ids": ["doc_price"], "discipline": "Mechanical"}
    call(client, "PUT", "/api/admin/access", {**said, "open": True}, boss)
    call(client, "PUT", "/api/admin/access", {**said, "open": False}, boss)
    call(client, "POST", f"{URL}/reopen", None, boss)
    assert _open(world["plain"], "doc_price", "doc_letter") == [False, True]


def test_an_unknown_paper_changes_nothing(client, library, boss):  # noqa: F811
    before = _rows()
    r = call(
        client,
        "POST",
        f"{URL}/close",
        {"document_ids": ["doc_price", "doc_gone"]},
        boss,
    )
    assert r.status_code == 404 and _rows() == before


def test_only_an_administrator_uses_it(client, world, library):  # noqa: F811
    plain = auth_headers(world["plain"])
    assert client.get(URL, headers=plain).status_code == 404
    assert (
        call(
            client, "POST", f"{URL}/close", {"document_ids": ["doc_price"]}, plain
        ).status_code
        == 404
    )
    assert call(client, "POST", f"{URL}/reopen", None, plain).status_code == 404


@pytest.mark.parametrize(
    ("name", "tick"),
    [
        ("Example paper.pdf", True),
        ("Part 22 - merged pages 5-6.pdf", True),
        ("123456A-9999-RT-9999-0001_00.pdf", False),
    ],
)
def test_a_paper_of_unknown_kind_with_a_document_number_has_no_tick(
    client, world, boss, monkeypatch, name, tick
):  # noqa: F811
    monkeypatch.setattr(
        document_register_list,
        "_kinds",
        lambda _conn, ids, _allowed: dict.fromkeys(ids, "design"),
    )
    _paper("doc_x", name, role="CONTRACT_DOCUMENT", kind="other")
    got = _items(client, boss).get("doc_x")
    assert got and (got["why"], got["suggested"]) == ("unknown", tick)


def test_every_closed_paper_has_its_audit_line(client, world, library, boss):  # noqa: F811
    call(client, "POST", f"{URL}/close", {"document_ids": ["doc_price"]}, boss)
    got = (
        db.connect()
        .execute(
            "SELECT action, detail, actor_user_id FROM audit_events WHERE resource_id = 'doc_price' ORDER BY id"
        )
        .fetchall()
    )
    assert [r["action"] for r in got] == ["admin_revoke", "contract_paper_closed"]
    assert got[0]["detail"] == "Mechanical" and {r["actor_user_id"] for r in got} == {
        world["admin"]
    }
    assert admin and "Schedule" not in got[1]["detail"]


def test_a_schedule_is_known_by_its_name_and_a_letter_filed_as_a_query_has_no_tick(
    client, world, boss
):  # noqa: F811
    from app import letters

    _paper("doc_sched", "14x - SCHEDULE Z - Att II - Example.docx", kind="procedure")
    _paper("doc_sent", "Example query 0002.pdf", kind="tq")
    _paper("doc_read", "Example paper 0003.pdf", kind="procedure")
    with db.connect() as conn:
        letters.ensure(conn)
        conn.executemany(
            "INSERT INTO letter_files (document_id, is_letter, reader, read_at) VALUES (?, 1, 3, '2026-12-25')",
            [("doc_sent",), ("doc_read",)],
        )
    got = _items(client, boss)
    assert {
        d: (got[d]["why"], got[d]["suggested"])
        for d in ("doc_sched", "doc_sent", "doc_read")
    } == {
        "doc_sched": ("contract", True),
        "doc_sent": ("letter", False),
        "doc_read": ("letter", True),
    }
