"""The administrator opens and closes papers for a team or one person, many at once (owner, 25 Dec 2026)."""

from __future__ import annotations

import pytest

from app import access, auth, db
from tests.test_admin import (
    auth_headers,
    call,
    client,
    make_document,
    make_user,
    temp_storage,
    world,
)  # noqa: F401

PUT = "/api/admin/access"


def _reads(user: str) -> frozenset[str]:
    return access.scope_for_user(user).allowed_document_ids


@pytest.fixture
def papers(world):  # noqa: F811
    return [
        make_document(f"doc_{n}", f"paper {n}.pdf") for n in ("two", "three", "four")
    ]


def test_papers_opened_for_one_person_are_open_to_nobody_else(client, world, papers):  # noqa: F811
    other = make_user("other@example.com", ("Mechanical",))
    r = call(
        client,
        "PUT",
        PUT,
        {"document_ids": papers[:2], "user_id": world["plain"], "open": True},
        auth_headers(world["admin"]),
    )
    assert r.status_code == 200 and r.json()["changed"] == 2
    assert _reads(world["plain"]) == {"doc_1", *papers[:2]}
    assert _reads(other) == {"doc_1"}
    # the list of papers names the person; no list of teams shows the person's own access
    row = next(
        d
        for d in client.get(
            "/api/admin/grants", headers=auth_headers(world["admin"])
        ).json()["documents"]
        if d["document_id"] == papers[0]
    )
    assert (row["people"], row["disciplines"], row["warning"]) == (
        [world["plain"]],
        [],
        None,
    )
    assert access.disciplines_for(papers[0]) == []
    assert auth.describe(world["plain"])["roles"] == ["Mechanical"]
    teams = [
        d["name"]
        for d in client.get(
            "/api/admin/disciplines", headers=auth_headers(world["admin"])
        ).json()["disciplines"]
    ]
    assert not any("person" in t for t in teams)


def test_closing_counts_on_the_next_request_and_leaves_the_team(client, world, papers):  # noqa: F811
    boss = auth_headers(world["admin"])
    call(
        client,
        "PUT",
        PUT,
        {"document_ids": papers, "user_id": world["plain"], "open": True},
        boss,
    )
    r = call(
        client,
        "PUT",
        PUT,
        {"document_ids": ["doc_1", *papers], "user_id": world["plain"], "open": False},
        boss,
    )
    assert r.json()["changed"] == 3
    assert _reads(world["plain"]) == {"doc_1"}  # still open through the team


def test_many_papers_for_a_team_with_one_audit_line_each(client, world, papers):  # noqa: F811
    boss = auth_headers(world["admin"])
    assert (
        call(
            client,
            "PUT",
            PUT,
            {"document_ids": papers, "discipline": "mechanical", "open": True},
            boss,
        ).json()["discipline"]
        == "Mechanical"
    )
    assert _reads(world["plain"]) == {"doc_1", *papers}
    assert (
        call(
            client,
            "PUT",
            PUT,
            {"document_ids": papers, "discipline": "Mechanical", "open": False},
            boss,
        ).json()["changed"]
        == 3
    )
    said = (
        db.connect()
        .execute(
            "SELECT action, COUNT(*) FROM audit_events WHERE action IN ('admin_grant', 'admin_revoke') GROUP BY action"
        )
        .fetchall()
    )
    assert {r[0]: r[1] for r in said} == {"admin_grant": 3, "admin_revoke": 3}


@pytest.mark.parametrize(
    ("body", "status"),
    [
        (
            {
                "document_ids": ["doc_two", "doc_missing"],
                "discipline": "Mechanical",
                "open": True,
            },
            404,
        ),
        ({"document_ids": ["doc_two"], "open": True}, 422),
        (
            {
                "document_ids": ["doc_two"],
                "discipline": "Mechanical",
                "user_id": "PLAIN",
                "open": True,
            },
            422,
        ),
        ({"document_ids": ["doc_two"], "discipline": "admin", "open": True}, 422),
        ({"document_ids": ["doc_two"], "user_id": "usr_none", "open": True}, 404),
        ({"document_ids": ["doc_two"], "user_id": "ADMIN", "open": False}, 409),
        ({"document_ids": [], "discipline": "Mechanical", "open": True}, 422),
    ],
)
def test_a_refused_change_changes_nothing(client, world, papers, body, status):  # noqa: F811
    body = {
        k: {"PLAIN": world["plain"], "ADMIN": world["admin"]}.get(v, v)
        if isinstance(v, str)
        else v
        for k, v in body.items()
    }
    before = (
        db.connect().execute("SELECT COUNT(*) FROM document_role_access").fetchone()[0]
    )
    assert (
        call(client, "PUT", PUT, body, auth_headers(world["admin"])).status_code
        == status
    )
    assert (
        db.connect().execute("SELECT COUNT(*) FROM document_role_access").fetchone()[0]
        == before
    )


def test_only_an_administrator_changes_access(client, world, papers):  # noqa: F811
    me = auth_headers(world["plain"])
    assert (
        call(
            client,
            "PUT",
            PUT,
            {"document_ids": papers, "user_id": world["plain"], "open": True},
            me,
        ).status_code
        == 404
    )
    assert (
        call(
            client,
            "PUT",
            f"/api/admin/users/{world['plain']}/disciplines",
            {"disciplines": ["IT"]},
            me,
        ).status_code
        == 404
    )
    assert _reads(world["plain"]) == {"doc_1"}


def test_moving_a_person_to_another_team_keeps_what_was_opened_by_name(
    client, world, papers
):  # noqa: F811
    boss = auth_headers(world["admin"])
    call(
        client,
        "PUT",
        PUT,
        {"document_ids": papers[:1], "user_id": world["plain"], "open": True},
        boss,
    )
    r = call(
        client,
        "PUT",
        f"/api/admin/users/{world['plain']}/disciplines",
        {"disciplines": ["Civil Engineering"]},
        boss,
    )
    assert r.json()["disciplines"] == ["Civil Engineering"]
    assert _reads(world["plain"]) == {papers[0]}
    assert (
        call(
            client,
            "PUT",
            f"/api/admin/users/{world['admin']}/disciplines",
            {"disciplines": []},
            boss,
        ).status_code
        == 200
    )
    assert access.scope_for_user(world["admin"]).is_admin


def test_each_person_reads_only_their_own_papers(client, world, papers):  # noqa: F811
    boss, other = auth_headers(world["admin"]), make_user("other@example.com", ())
    for user, doc in ((world["plain"], papers[0]), (other, papers[1])):
        call(
            client,
            "PUT",
            PUT,
            {"document_ids": [doc, doc], "user_id": user, "open": True},
            boss,
        )
    assert _reads(world["plain"]) == {"doc_1", papers[0]}
    assert _reads(other) == {papers[1]}


def test_opening_a_held_standard_does_not_bring_it_into_reviews(
    client, world, papers, monkeypatch
):  # noqa: F811
    from app import admin, company_standard_confirm
    from app.config import settings

    monkeypatch.setattr(settings, "company_standard_confirm_from", "")
    held, boss = papers[0], auth_headers(world["admin"])
    admin.grant_on_upload(held, world["plain"])
    one = frozenset({held})
    assert company_standard_confirm.held_ids(one) == one
    other = make_user("other@example.com", ())
    for target in (
        {"user_id": other},
        {"discipline": "Civil Engineering"},
        {"discipline": "Mechanical"},
    ):
        for opens in (True, False, True):
            r = call(
                client,
                "PUT",
                PUT,
                {"document_ids": [held], "open": opens, **target},
                boss,
            )
            assert r.status_code == 200
            assert company_standard_confirm.held_ids(one) == one, (target, opens)


def test_a_change_of_teams_and_a_paper_named_twice_are_recorded_once(
    client, world, papers
):  # noqa: F811
    boss = auth_headers(world["admin"])
    r = call(
        client,
        "PUT",
        PUT,
        {
            "document_ids": [papers[0]] * 3,
            "discipline": "Civil Engineering",
            "open": True,
        },
        boss,
    )
    assert (r.json()["documents"], r.json()["changed"]) == (1, 1)
    call(
        client,
        "PUT",
        f"/api/admin/users/{world['plain']}/disciplines",
        {"disciplines": ["Civil Engineering"]},
        boss,
    )
    said = [
        tuple(x)
        for x in db.connect().execute(
            "SELECT action, resource_id, detail FROM audit_events WHERE action IN ('admin_grant', 'admin_user_teams') ORDER BY action"
        )
    ]
    assert said == [
        ("admin_grant", papers[0], "Civil Engineering"),
        ("admin_user_teams", world["plain"], "Civil Engineering"),
    ]


def test_closing_a_part_names_the_merged_file_that_still_shows_it(
    client, world, papers
):  # noqa: F811
    from tests.test_admin_only_papers import put_together

    boss, (whole, one, two) = auth_headers(world["admin"]), papers
    put_together(whole, one, two)
    ask = lambda ids, opens: call(
        client,
        "PUT",
        PUT,
        {"document_ids": ids, "discipline": "Mechanical", "open": opens},
        boss,
    ).json()  # noqa: E731
    ask([whole], True)
    said = ask([one, two], False)
    assert said["still_shown_in"] == [
        {"document_id": whole, "filename": "paper two.pdf", "papers": 2, "others": 0}
    ]
    ask([two], True)  # the other paper inside is open: closing the file would close it too, and that is said
    assert [f["others"] for f in ask([one], False)["still_shown_in"]] == [1]
    assert ask([whole], False)["still_shown_in"] == []
    assert _reads(world["plain"]) == {"doc_1"}
    ask([one], True)  # one part alone, then the file is closed: the part closes with it
    assert ask([whole], False)["changed"] == 1
    assert _reads(world["plain"]) == {"doc_1"}


def test_a_merged_file_that_repeats_a_closed_paper_is_named_only_while_it_is_open(
    client, world, papers
):  # noqa: F811
    from tests.test_admin_only_papers import put_together

    boss, (whole, held, _) = auth_headers(world["admin"]), papers
    put_together(whole, held, state="duplicate")
    ask = lambda ids, team, opens: call(
        client,
        "PUT",
        PUT,
        {"document_ids": ids, "discipline": team, "open": opens},
        boss,
    ).json()  # noqa: E731
    ask([whole, held], "Mechanical", True)
    ask([held], "Civil Engineering", True)
    assert (
        ask([held], "Civil Engineering", False)["still_shown_in"] == []
    )  # the file is not open to that team
    assert [
        f["document_id"] for f in ask([held], "Mechanical", False)["still_shown_in"]
    ] == [whole]
