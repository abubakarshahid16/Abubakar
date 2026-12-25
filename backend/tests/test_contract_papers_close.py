"""One press closes the contract papers, prices and letters that were here before; one press takes it back (owner, 25 Dec 2026)."""

from __future__ import annotations

import pytest

from app import access, admin, db, document_copies, document_register_list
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


def _back(client, boss, closing=None):  # noqa: F811
    last = client.get(URL, headers=boss).json()["last"] or {}
    return call(
        client,
        "POST",
        f"{URL}/reopen",
        {"closing": closing or last.get("closing", "none")},
        boss,
    )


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
    _back(client, boss)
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
    assert _back(client, boss).json()["last"]["documents"] == 1
    assert _back(client, boss).json()["last"] is None
    assert _rows() == before
    r = _back(client, boss)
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
    _back(client, boss)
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
    _back(client, boss)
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
    assert (
        call(client, "POST", f"{URL}/reopen", {"closing": "x"}, plain).status_code
        == 404
    )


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
        lambda _conn, ids, _allowed, **_k: dict.fromkeys(ids, "design"),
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


def test_a_file_that_shows_a_closed_paper_is_named_and_offered_again(
    client, library, boss
):  # noqa: F811
    r = call(client, "POST", f"{URL}/close", {"document_ids": ["doc_letter"]}, boss)
    assert r.json()["still_shown_in"] == ["mail of the day.pdf"]
    assert _items(client, boss)["doc_mail"]["suggested"]
    r = call(client, "POST", f"{URL}/close", {"document_ids": ["doc_mail"]}, boss)
    assert r.json()["still_shown_in"] == [] and "doc_mail" not in _items(client, boss)


@pytest.mark.parametrize("state", ["written", "duplicate"])
def test_a_file_around_a_file_is_offered_and_its_other_parts_stay_open(
    client, world, library, boss, state
):  # noqa: F811
    _paper("doc_box", "box of mails.pdf")
    _paper("doc_draw", "Example drawing.pdf", kind="drawing")
    put_together("doc_box", "doc_mail", state=state)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, state, child_id) "
            "VALUES ('doc_box', 9, 9, 9, 'test', 'part', 'written', 'doc_draw')"
        )
    before, got = _rows(), _items(client, boss)
    assert got["doc_box"]["why"] == "file" and got["doc_box"]["suggested"]
    ticked = [d for d, i in got.items() if i["suggested"]]
    call(client, "POST", f"{URL}/close", {"document_ids": ticked}, boss)
    assert _open(
        world["plain"], "doc_box", "doc_mail", "doc_letter", "doc_query", "doc_draw"
    ) == [False, False, False, True, True]
    _back(client, boss)
    assert _rows() == before


def test_every_line_has_its_own_time_and_giver_again(client, world, library, boss):  # noqa: F811
    with db.connect() as conn:
        conn.execute(
            "UPDATE document_role_access SET granted_at = document_id || role_id"
        )
        conn.execute(
            "UPDATE document_role_access SET granted_by = ? WHERE document_id = 'doc_letter'",
            (world["admin"],),
        )
    before = _rows()
    call(
        client,
        "POST",
        f"{URL}/close",
        {"document_ids": ["doc_letter", "doc_mail"]},
        boss,
    )
    _back(client, boss)
    assert _rows() == before


def test_a_file_closed_by_hand_later_keeps_its_parts_closed(
    client, world, library, boss
):  # noqa: F811
    call(
        client,
        "POST",
        f"{URL}/close",
        {"document_ids": ["doc_letter", "doc_mail"]},
        boss,
    )
    call(
        client,
        "PUT",
        "/api/admin/access",
        {"document_ids": ["doc_mail"], "discipline": "Mechanical", "open": False},
        boss,
    )
    _back(client, boss)
    assert _open(world["plain"], "doc_letter", "doc_mail") == [False, False]


def test_only_the_closing_the_page_showed_is_taken_back(client, world, library, boss):  # noqa: F811
    call(client, "POST", f"{URL}/close", {"document_ids": ["doc_price"]}, boss)
    seen = call(
        client,
        "POST",
        f"{URL}/close",
        {"document_ids": ["doc_letter", "doc_mail"]},
        boss,
    ).json()["last"]["closing"]
    assert _back(client, boss, seen).status_code == 200
    assert _back(client, boss, seen).status_code == 409
    assert _open(world["plain"], "doc_price") == [False]


def test_a_second_copy_of_a_price_is_offered_too(
    client, world, library, boss, monkeypatch
):  # noqa: F811
    _paper(
        "doc_copy",
        "Schedule C - Contract Price - Rev 07 copy.pdf",
        role="CONTRACT_DOCUMENT",
    )
    monkeypatch.setattr(
        document_copies, "aside", lambda _conn: {"doc_copy": "doc_price"}
    )
    assert {"doc_copy", "doc_price"} <= set(_items(client, boss))


def test_a_paper_or_a_team_that_is_gone_is_left_out(client, world, library, boss):  # noqa: F811
    guest = make_user("guest@example.com", ("Civil Engineering",))
    grant_row("doc_price", "Civil Engineering")
    call(
        client, "POST", f"{URL}/close", {"document_ids": ["doc_price", "doc_odd"]}, boss
    )
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM user_roles WHERE role_id = (SELECT id FROM roles WHERE name = 'Civil Engineering')"
        )
        conn.execute("DELETE FROM roles WHERE name = 'Civil Engineering'")
        conn.execute("DELETE FROM documents WHERE id = 'doc_odd'")
    assert _back(client, boss).json()["documents"] == 1
    assert _open(world["plain"], "doc_price") == [True] and _open(
        guest, "doc_price"
    ) == [False]


def test_two_closings_come_back_one_after_the_other(client, world, library, boss):  # noqa: F811
    before = _rows()
    call(
        client,
        "POST",
        f"{URL}/close",
        {"document_ids": ["doc_price", "doc_letter"]},
        boss,
    )
    call(client, "POST", f"{URL}/close", {"document_ids": ["doc_mail"]}, boss)
    assert [_back(client, boss).json()["documents"] for _ in range(2)] == [1, 2]
    assert _rows() == before


def test_a_word_between_two_closings_still_stands(client, world, library, boss):  # noqa: F811
    call(
        client,
        "POST",
        f"{URL}/close",
        {"document_ids": ["doc_price", "doc_letter"]},
        boss,
    )
    call(
        client,
        "PUT",
        "/api/admin/access",
        {"document_ids": ["doc_price"], "discipline": "Mechanical", "open": False},
        boss,
    )
    call(client, "POST", f"{URL}/close", {"document_ids": ["doc_mail"]}, boss)
    assert [_back(client, boss).json()["documents"] for _ in range(2)] == [1, 1]
    assert _open(world["plain"], "doc_price", "doc_letter") == [False, True]


def test_a_company_standard_is_never_offered(client, world, library, boss):  # noqa: F811
    _paper(
        "doc_std2", "Schedule C - Example.pdf", kind="letter", role="COMPANY_STANDARD"
    )
    assert not {"doc_std", "doc_std2"} & set(_items(client, boss))


def test_the_file_of_a_closed_unsure_paper_is_offered(
    client, world, library, boss, monkeypatch
):  # noqa: F811
    real = document_register_list._kinds
    monkeypatch.setattr(
        document_register_list,
        "_kinds",
        lambda *a, **k: {**real(*a, **k), "doc_unsure": "design"},
    )
    _paper(
        "doc_unsure",
        "123456A-9999-RT-9999-0001_00.pdf",
        role="CONTRACT_DOCUMENT",
        kind="other",
    )
    _paper("doc_other", "mail of another day.pdf")
    put_together("doc_other", "doc_unsure")
    got = _items(client, boss)
    assert not got["doc_unsure"]["suggested"] and "doc_other" not in got
    for _ in range(2):  # the second press closes nothing more and still names the file
        r = call(client, "POST", f"{URL}/close", {"document_ids": ["doc_unsure"]}, boss)
        assert r.json()["still_shown_in"] == ["mail of another day.pdf"]
    assert _items(client, boss)["doc_other"]["suggested"]


def test_a_paper_with_a_schedule_of_its_own_has_no_tick(client, world, library, boss):  # noqa: F811
    _paper("doc_cable", "Cable Schedule B.pdf", kind="datasheet")
    got = _items(client, boss)["doc_cable"]
    assert (got["why"], got["suggested"]) == ("contract", False)


def test_loose_sheets_of_a_merged_contract_are_offered_as_unknown(client, world, boss):  # noqa: F811
    names = {"doc_sheet": "Widget sheet.pdf", "doc_numbered": "123456A-9999-RT-9999-0001_00.pdf"}
    _paper("doc_whole", "all of it.pdf")
    for doc, name in names.items():
        _paper(doc, name, role="CONTRACT_DOCUMENT")
        with db.connect() as conn:
            conn.execute("INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, 1, '3 widgets, 40 mm', 16, 0)", (doc,))
    put_together("doc_whole", *names)
    got = _items(client, boss)
    assert {d: (got[d]["why"], got[d]["suggested"]) for d in names} == {"doc_sheet": ("unknown", True), "doc_numbered": ("unknown", False)}
