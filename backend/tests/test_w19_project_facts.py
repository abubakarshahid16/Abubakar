"""W19 section 9: project facts (kept apart from the contract) and date arithmetic by code. Invented values only (collection ZQ, 2031)."""

from __future__ import annotations

from datetime import date

import pytest

from app import access, db
from app import project_facts as pf
from app.db import connect
from tests.r2_security_support import (  # noqa: F401
    add_document,
    h,
    now,
    temp_storage,
    world,
)


@pytest.fixture
def zq(world, tmp_path):  # noqa: F811
    add_document("ZQ", "CONTRACT-ZQ.pdf", tmp_path)
    with connect() as conn:
        for role in (
            "r_admin",
            "r_sub",
        ):  # u_sub may read ZQ, u_full and u_none may not
            conn.execute(
                "INSERT INTO document_role_access (document_id, role_id, permission, granted_at) VALUES ('ZQ', ?, 'read', ?)",
                (role, now()),
            )
    return world


def body(**kw):
    base = {
        "scope_id": "ZQ",
        "kind": "effective_date",
        "value": "2031-03-01",
        "basis": "owner-provided provisional",
    }
    base.update(kw)
    return base


# ---- storage
def test_migration_is_idempotent():
    db.init_db()
    db.init_db()
    cols = [r[1] for r in connect().execute("PRAGMA table_info(project_facts)")]
    assert {
        "scope_id",
        "kind",
        "value",
        "basis",
        "basis_document_id",
        "basis_page",
        "note",
        "entered_by",
        "entered_at",
        "superseded_by",
    } <= set(cols)


def test_bad_kind_and_basis_refused_by_the_table():
    import sqlite3

    with pytest.raises(sqlite3.IntegrityError):
        connect().execute(
            "INSERT INTO project_facts (scope_id, kind, value, basis, entered_by, entered_at)"
            " VALUES ('ZQ', 'bogus', 'x', 'engineer-confirmed', 'a', 'b')"
        )


# ---- API roles and access
def test_non_admin_cannot_write(zq):
    r = zq.post("/api/project-facts", json=body(), headers=h("u_sub"))
    assert r.status_code == 404
    assert zq.post("/api/project-facts", json=body()).status_code == 404
    assert connect().execute("SELECT COUNT(*) FROM project_facts").fetchone()[0] == 0


def test_admin_adds_and_a_reader_sees_it_labelled(zq):
    r = zq.post(
        "/api/project-facts",
        json=body(note="provisional until the letter"),
        headers=h("u_admin"),
    )
    assert r.status_code == 201, r.text
    got = zq.get("/api/project-facts?scope_id=ZQ", headers=h("u_sub")).json()
    assert [f["value"] for f in got["items"]] == ["2031-03-01"]
    assert (
        got["items"][0]["basis_label"]
        == "owner-provided provisional, not from the contract"
    )


def test_no_access_sees_nothing_and_count_is_not_named(zq):
    zq.post("/api/project-facts", json=body(), headers=h("u_admin"))
    for who in ("u_none", "u_full"):
        got = zq.get("/api/project-facts?scope_id=ZQ", headers=h(who)).json()
        assert got["items"] == [] and "count" not in got and "total" not in got
    # identical to a scope that does not exist
    other = zq.get("/api/project-facts?scope_id=NOPE", headers=h("u_none")).json()
    assert other["items"] == []
    assert (
        zq.get("/api/project-facts?scope_id=ZQ").json()["items"] == []
    )  # anonymous under required auth


def test_admin_cannot_write_to_an_unreadable_scope_or_cite_unreadable_document(
    zq, tmp_path
):
    add_document("HIDDEN", "H.pdf", tmp_path)  # no grant to anyone
    assert (
        zq.post(
            "/api/project-facts", json=body(scope_id="HIDDEN"), headers=h("u_admin")
        ).status_code
        == 404
    )
    r = zq.post(
        "/api/project-facts",
        json=body(basis="from document", basis_document_id="HIDDEN", basis_page=3),
        headers=h("u_admin"),
    )
    assert r.status_code == 404


def test_validation_words(zq):
    for bad, frag in (
        (body(value="2031-02-30"), "does not exist"),
        (body(value="1 March 2031"), "year-month-day"),
        (body(basis="from document"), "document and the page"),
        (body(kind="nope"), "listed kinds"),
    ):
        r = zq.post("/api/project-facts", json=bad, headers=h("u_admin"))
        assert r.status_code == 422 and frag in r.json()["detail"]
    ok = zq.post(
        "/api/project-facts",
        json=body(kind="other", value="site closed in August"),
        headers=h("u_admin"),
    )
    assert ok.status_code == 201


def test_supersede_keeps_history_and_never_overwrites(zq):
    first = zq.post("/api/project-facts", json=body(), headers=h("u_admin")).json()
    r = zq.post(
        f"/api/project-facts/{first['id']}/supersede",
        json=body(value="2031-04-15", basis="engineer-confirmed"),
        headers=h("u_admin"),
    )
    assert r.status_code == 201
    cur = zq.get("/api/project-facts?scope_id=ZQ", headers=h("u_sub")).json()["items"]
    assert [f["value"] for f in cur] == ["2031-04-15"]
    hist = zq.get(
        "/api/project-facts?scope_id=ZQ&history=true", headers=h("u_sub")
    ).json()["items"]
    assert sorted(f["value"] for f in hist) == ["2031-03-01", "2031-04-15"]
    old = next(f for f in hist if f["value"] == "2031-03-01")
    assert old["superseded_by"] == r.json()["id"] and old["current"] is False
    # the old row is intact, and cannot be superseded twice
    assert (
        zq.post(
            f"/api/project-facts/{first['id']}/supersede",
            json=body(value="2031-05-01"),
            headers=h("u_admin"),
        ).status_code
        == 422
    )
    # a different kind is refused
    assert (
        zq.post(
            f"/api/project-facts/{r.json()['id']}/supersede",
            json=body(kind="bid_date"),
            headers=h("u_admin"),
        ).status_code
        == 422
    )
    assert connect().execute("SELECT COUNT(*) FROM project_facts").fetchone()[0] == 2


def test_no_delete_route(zq):
    first = zq.post("/api/project-facts", json=body(), headers=h("u_admin")).json()
    assert zq.delete(
        f"/api/project-facts/{first['id']}", headers=h("u_admin")
    ).status_code in (404, 405)


# ---- module
def test_facts_for_and_prompt_block(zq):
    conn = connect()
    pf.add_fact(
        conn,
        scope_id="ZQ",
        kind="effective_date",
        value="2031-03-01",
        basis=pf.BASIS_PROVISIONAL,
        entered_by="x",
    )
    pf.add_fact(
        conn,
        scope_id="ZQ",
        kind="bid_date",
        value="2031-01-10",
        basis=pf.BASIS_DOCUMENT,
        entered_by="x",
        basis_document_id="ZQ",
        basis_page=4,
    )
    pf.add_fact(
        conn,
        scope_id="ZQ",
        kind="actual_date",
        value="2031-06-02",
        basis=pf.BASIS_ENGINEER,
        entered_by="x",
    )
    scope = access.scope_for_user("u_sub")
    txt = pf.prompt_block(pf.facts_for(conn, scope, "ZQ"), scope)
    assert (
        "effective date: 2031-03-01 (owner-provided provisional, not from the contract)"
        in txt
    )
    assert "bid date: 2031-01-10 (from document ZQ, page 4)" in txt
    assert "actual date: 2031-06-02 (engineer-confirmed, not from the contract)" in txt
    assert "kept apart from the contract" in txt
    assert pf.facts_for(conn, access.scope_for_user("u_none"), "ZQ") == []
    assert pf.prompt_block([]) == ""


# ---- date arithmetic
D = date


def test_add_days_edges():
    assert pf.add_days(D(2031, 2, 27), 2).value == D(2031, 3, 1)
    assert pf.add_days(D(2032, 2, 27), 2).value == D(2032, 2, 29)  # leap year
    assert pf.add_days(D(2031, 3, 1), -1).value == D(2031, 2, 28)
    assert "calendar" in pf.add_days(D(2031, 1, 1), 5).convention


def test_add_months_end_of_month_rule():
    assert pf.add_months(D(2031, 1, 31), 1).value == D(2031, 2, 28)
    assert pf.add_months(D(2032, 1, 31), 1).value == D(2032, 2, 29)
    assert pf.add_months(D(2031, 3, 31), -1).value == D(2031, 2, 28)
    assert pf.add_months(D(2031, 11, 30), 3).value == D(2032, 2, 29)
    assert pf.add_months(D(2031, 12, 15), 1).value == D(2032, 1, 15)
    assert pf.add_months(D(2031, 1, 15), -13).value == D(2029, 12, 15)
    assert "last day of the month" in pf.add_months(D(2031, 1, 31), 1).convention
    assert "last day" not in pf.add_months(D(2031, 1, 15), 1).convention


def test_working_days_weekend_sets():
    thu = D(2031, 3, 6)  # a Thursday
    assert thu.weekday() == 3
    # Fri+Sat weekend: Thu + 1 working day = Sun
    r = pf.add_working_days(thu, 1, weekend=pf.WEEKEND_FRI_SAT)
    assert r.value == D(2031, 3, 9) and "Fri+Sat" in r.convention
    # Sat+Sun weekend: Thu + 1 = Fri, + 2 = Mon
    assert pf.add_working_days(thu, 1, weekend=pf.WEEKEND_SAT_SUN).value == D(
        2031, 3, 7
    )
    assert pf.add_working_days(thu, 2, weekend=pf.WEEKEND_SAT_SUN).value == D(
        2031, 3, 10
    )
    # negative, and zero from a weekend day returns the start unchanged
    assert pf.add_working_days(
        D(2031, 3, 10), -1, weekend=pf.WEEKEND_SAT_SUN
    ).value == D(2031, 3, 7)
    sat = D(2031, 3, 8)
    assert pf.add_working_days(sat, 0, weekend=pf.WEEKEND_SAT_SUN).value == sat
    assert pf.add_working_days(sat, 1, weekend=pf.WEEKEND_SAT_SUN).value == D(
        2031, 3, 10
    )
    # holidays skipped and stated
    r = pf.add_working_days(
        thu, 1, weekend=pf.WEEKEND_SAT_SUN, holidays=frozenset({D(2031, 3, 7)})
    )
    assert r.value == D(2031, 3, 10) and "1 listed holiday" in r.convention
    # a big offset crossing a month end and a leap day
    assert pf.add_working_days(
        D(2032, 2, 27), 3, weekend=pf.WEEKEND_SAT_SUN
    ).value == D(2032, 3, 3)


def test_weekend_must_be_stated_and_sane():
    with pytest.raises(TypeError):
        pf.add_working_days(D(2031, 3, 6), 1)  # no default weekend
    for bad in (frozenset(), frozenset(range(7)), frozenset({7}), frozenset({True})):
        with pytest.raises(ValueError):
            pf.add_working_days(D(2031, 3, 6), 1, weekend=bad)


def test_days_between_signed_with_convention():
    r = pf.days_between(D(2031, 3, 1), D(2031, 3, 11))
    assert r.days == 10 and "second minus first" in r.convention
    assert pf.days_between(D(2032, 3, 1), D(2032, 2, 1)).days == -29


def test_holiday_wording_counts_only_holidays_actually_skipped():
    far = frozenset({D(2040, 1, 1)})
    r = pf.add_working_days(D(2031, 3, 6), 1, weekend=pf.WEEKEND_SAT_SUN, holidays=far)
    assert "1 listed" not in r.convention and "no listed holiday fell" in r.convention


def test_a_cited_document_the_reader_may_not_open_is_never_named(zq, tmp_path):
    add_document("ADMONLY", "A.pdf", tmp_path)
    with connect() as conn:
        conn.execute(
            "INSERT INTO document_role_access (document_id, role_id, permission, granted_at) VALUES ('ADMONLY', 'r_admin', 'read', ?)",
            (now(),),
        )
    r = zq.post(
        "/api/project-facts",
        json=body(basis="from document", basis_document_id="ADMONLY", basis_page=2),
        headers=h("u_admin"),
    )
    assert (
        r.status_code == 201 and r.json()["basis_document_id"] == "ADMONLY"
    )  # the admin may open it
    got = zq.get("/api/project-facts?scope_id=ZQ", headers=h("u_sub"))
    assert "ADMONLY" not in got.text
    item = got.json()["items"][0]
    assert (
        item["basis_label"] == "from a document you may not open"
        and item["basis_page"] is None
    )
    conn = connect()
    reader = access.scope_for_user("u_sub")
    facts = pf.facts_for(conn, reader, "ZQ")
    assert "ADMONLY" not in pf.prompt_block(facts, reader)
    assert "ADMONLY" not in pf.prompt_block(facts)  # no reader named: nothing named
    adm = access.scope_for_user("u_admin")
    assert "ADMONLY" in pf.prompt_block(pf.facts_for(conn, adm, "ZQ"), adm)


def test_the_entering_persons_address_is_for_administrators_only(zq):
    zq.post("/api/project-facts", json=body(), headers=h("u_admin"))
    got = zq.get("/api/project-facts?scope_id=ZQ", headers=h("u_sub"))
    assert got.json()["items"][0]["entered_by"] == "an administrator"
    assert "u_admin@example.com" not in got.text


def test_supersede_cannot_cross_collections(zq, tmp_path):
    add_document("ZR", "CONTRACT-ZR.pdf", tmp_path)
    with connect() as conn:
        conn.execute(
            "INSERT INTO document_role_access (document_id, role_id, permission, granted_at) VALUES ('ZR', 'r_admin', 'read', ?)",
            (now(),),
        )
    first = zq.post("/api/project-facts", json=body(), headers=h("u_admin")).json()
    r = zq.post(
        f"/api/project-facts/{first['id']}/supersede",
        json=body(scope_id="ZR", value="2031-05-01"),
        headers=h("u_admin"),
    )
    assert r.status_code == 422 and "not found in this collection" in r.json()["detail"]
    assert (
        connect()
        .execute("SELECT superseded_by FROM project_facts WHERE id = ?", (first["id"],))
        .fetchone()[0]
        is None
    )


def test_an_unrestricted_scope_does_not_bypass_the_document_check(zq):
    assert pf.may_read_scope(access.unrestricted_scope(), "NOPE") is False
