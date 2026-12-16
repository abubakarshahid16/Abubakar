"""Rule 5: a person never sees a document they may not open, by id, by name or by what was written from it.

Found by a 20-user drill, then by four review rounds of #2277:
(a) the document list's `superseded_by` (and `classification.superseded_by`, the standards list) carried the id of a document
    outside the caller's grants: now null, with `superseded_by_unreadable`, and a save can neither set nor clear it.
(b) a review run is written from its rule books; hiding one book's words inside that text was never complete (four rounds).
    THE RUN GATE (`readable_refs`): a narrow caller who may not open every document a run used sees its frame only (id, paper,
    status, dates, counts and one line); every content route of the run, of its findings and of its paper answers 403 with
    that line. Admins and callers who may open every book see what they saw before.
Invented names only (STD-A-001, SUBMITTAL-A-001).
"""

from __future__ import annotations

import json
import time
import uuid

import pytest

from app import readable_refs
from app.db import connect

from tests.r2_security_support import add_document, h, now, temp_storage, world  # noqa: F401

STD_NAME = "STD-A-001.pdf"
SECRETS = ("doc_std", "STD-A-001", "STDA001", "QUOTE-FROM-BOOK", "6.2.2")


def _classify(
    doc_id: str,
    *,
    superseded_by: str | None = None,
    role: str | None = None,
    number: str | None = None,
) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO document_classification (document_id, suggested_by, document_role, document_number,"
            " superseded_by) VALUES (?, 'none', ?, ?, ?)",
            (doc_id, role, number, superseded_by),
        )


def _no_foreign(text: str, where: str) -> None:
    for secret in SECRETS:
        assert secret not in text, f"{secret!r} shown to a reader who may not open it, via {where}"


# ---------------------------------------------------------------- (a) superseded_by


def test_document_list_counts_never_names_an_unreadable_replacement(world):
    _classify("doc_sub", superseded_by="doc_std")
    r = world.get("/api/documents", headers=h("u_sub"))
    assert r.status_code == 200, r.text
    [doc] = r.json()
    _no_foreign(r.text, "GET /api/documents")
    assert doc["superseded_by"] is None and doc["superseded_by_unreadable"] is True
    assert doc["classification"]["superseded_by"] is None
    assert doc["classification"]["superseded_by_unreadable"] is True
    one = world.get("/api/documents/doc_sub/classification", headers=h("u_sub"))
    assert one.status_code == 200
    _no_foreign(one.text, "GET /api/documents/{id}/classification")
    assert one.json()["superseded_by_unreadable"] is True


def test_document_list_unchanged_for_the_full_grant_and_the_admin(world):
    _classify("doc_sub", superseded_by="doc_std")
    for user in ("u_full", "u_admin"):
        docs = {d["id"]: d for d in world.get("/api/documents", headers=h(user)).json()}
        assert docs["doc_sub"]["superseded_by"] == "doc_std", user
        assert docs["doc_sub"]["superseded_by_unreadable"] is False, user
        assert docs["doc_sub"]["classification"]["superseded_by"] == "doc_std", user


def test_a_metadata_filter_does_not_hide_a_readable_replacement(world):
    # the filter narrows the LIST; a row may still name a paper the caller can open
    _classify("doc_sub", superseded_by="doc_std", role="CONTRACTOR_SUBMITTAL")
    _classify("doc_std", role="COMPANY_STANDARD")
    r = world.get(
        "/api/documents?document_role=CONTRACTOR_SUBMITTAL", headers=h("u_full")
    )
    [doc] = r.json()
    assert (
        doc["superseded_by"] == "doc_std" and doc["superseded_by_unreadable"] is False
    )


def test_standards_list_counts_never_names_an_unreadable_replacement(world, tmp_path):
    add_document("doc_std2", "STD-B-002.pdf", tmp_path)
    with connect() as conn:
        conn.execute(
            "INSERT INTO document_role_access (document_id, role_id, permission, granted_at)"
            " VALUES ('doc_std2', 'r_admin', 'read', ?)",
            (now(),),
        )
    _classify(
        "doc_std", superseded_by="doc_std2", role="COMPANY_STANDARD", number="STD-A-001"
    )
    r = world.get("/api/standards", headers=h("u_full"))
    assert r.status_code == 200, r.text
    [std] = r.json()
    assert "doc_std2" not in r.text
    assert (
        std["superseded_by"] is None
        and std["superseded_by_unreadable"] is True
        and std["superseded"] is True
    )
    admin = {
        s["id"]: s for s in world.get("/api/standards", headers=h("u_admin")).json()
    }
    assert admin["doc_std"]["superseded_by"] == "doc_std2"


def _put(world, user: str, superseded_by):
    return world.put("/api/documents/doc_sub/classification", headers=h(user),
                     json={"superseded_by": superseded_by, "subject_ids": []})


def test_a_save_never_points_at_or_clears_a_hidden_replacement(world):
    from app.api import document_classification as route

    # a partial-grant admin: may administer, may not open doc_std (invented scope narrowing)
    from app.main import app

    app.dependency_overrides[route.admin_mod.current_admin] = lambda: {"id": "u_sub"}
    try:
        for target in ("doc_std", "no-such-document"):
            r = _put(world, "u_sub", target)
            assert r.status_code == 403, r.text
            assert "not a document you can open" in r.text and "doc_std" not in r.text
        _classify("doc_sub", superseded_by="doc_std")
        r = _put(world, "u_sub", None)  # the screen sends back the null it was shown
        assert r.status_code == 200, r.text
        assert r.json()["superseded_by"] is None and r.json()["superseded_by_unreadable"] is True
        stored = connect().execute(
            "SELECT superseded_by FROM document_classification WHERE document_id = 'doc_sub'").fetchone()[0]
        assert stored == "doc_std", "a save by a reader who could not see the link cleared it"
        r = _put(world, "u_full", None)  # one who sees the link may clear it
        assert r.status_code == 200 and r.json()["superseded_by"] is None
    finally:
        app.dependency_overrides.clear()




# ---------------------------------------------------------------- (b) the run gate

def _run(outcome: dict | None = None, *, applied: bool = False) -> str:
    """An invented earlier-method run of doc_sub; `applied`: STD-A-001 (doc_std) is on its applicable-standards list."""
    run_id = str(uuid.uuid4())
    with connect() as conn:
        conn.execute(
            "INSERT INTO review_runs (id, submittal_document_id, status, outcome_json, created_at, updated_at)"
            " VALUES (?, 'doc_sub', 'completed', ?, ?, ?)",
            (run_id, json.dumps(outcome or {"recommended_code": "Manual Review Required"}), now(), now()),
        )
        if applied:
            conn.execute(
                "INSERT INTO review_applicable_standards (id, review_run_id, standard_document_id, created_at)"
                " VALUES (?, ?, 'doc_std', ?)", (str(uuid.uuid4()), run_id, now()))
    return run_id


def _finding(run_id: str, *, standard: str | None = None, text: str = "invented finding") -> str:
    fid = str(uuid.uuid4())
    with connect() as conn:
        conn.execute(
            "INSERT INTO review_findings (id, document_id, category, severity, requirement, finding, required_action,"
            " created_at, updated_at, review_run_id, standard_document_id, rule_said)"
            " VALUES (?, 'doc_sub', 'requirement_deviation', 'major', 'QUOTE-FROM-BOOK 6.2.2', ?, 'act', ?, ?, ?, ?, 'QUOTE-FROM-BOOK')",
            (fid, text, now(), now(), run_id, standard))
    return fid


def _aim_run(*, standard: str | None = None, book_id: str | None = None) -> str:
    from app import aim_review_store

    conn = connect()
    aim_review_store.ensure_schema(conn)
    run_id = "aim-" + uuid.uuid4().hex[:12]
    with conn:
        conn.execute("INSERT INTO review_runs (id, submittal_document_id, status, outcome_json, created_at, updated_at)"
                     " VALUES (?, 'doc_sub', 'completed', '{}', ?, ?)", (run_id, now(), now()))
        conn.execute("INSERT INTO aim_runs (run_id, paper_document_id, status, created_at, finished_at)"
                     " VALUES (?, 'doc_sub', 'completed', ?, ?)", (run_id, now(), now()))
        conn.execute("INSERT INTO aim_lines (run_id, line_no, label, shown_label, comment, standard, book_document_id, clause)"
                     " VALUES (?, 1, 'Fail', 'Fail', 'QUOTE-FROM-BOOK', ?, ?, '6.2.2')", (run_id, standard, book_id))
    return run_id


RUN_ROUTES = [
    ("GET", "summary"), ("GET", "trace"), ("GET", "crs"), ("GET", "crs/preview"), ("GET", "crs/issued"),
    ("GET", "crs/issue-gate"), ("GET", "crs/decisions"), ("GET", "crs/transmittals"), ("GET", "coverage"),
    ("GET", "ai-numbers"), ("GET", "rules-used"), ("GET", "standards"), ("GET", "facts"), ("GET", "pages"),
    ("GET", "agent/lines"), ("GET", "agent/lines/i1/trace"), ("GET", "agent/crs"), ("GET", "agent/crs/older"),
    ("GET", "agent/summary"), ("GET", "live"), ("GET", "crs/comments/C-1/history"),
    ("POST", "code"), ("POST", "crs/issue"), ("POST", "crs/reply"), ("POST", "crs/comments/C-1/status"),
    ("POST", "crs/open-items/findings/f1/decision"), ("POST", "ai-check"), ("POST", "standards/override"),
]
PAPER_ROUTES = [
    ("GET", "general"), ("GET", "general/sheet"), ("GET", "crs"), ("GET", "crs/check"), ("GET", "points"),
    ("GET", "history"), ("POST", "general/decision"), ("POST", "general/signoff"), ("POST", "points/decision"),
]


def _gated(r, where: str, n: int = 1) -> None:
    assert r.status_code == 403, f"{where}: {r.status_code} {r.text[:200]}"
    detail = r.json()["detail"]
    assert detail["code"] == "rule_book_not_readable", where
    assert detail["message"] == readable_refs.gate_line(n), where
    _no_foreign(r.text, where)


def _send(world, method: str, url: str, user: str):
    return world.request(method, url, headers=h(user), json={} if method != "GET" else None)


@pytest.mark.parametrize("method,sub", RUN_ROUTES)
def test_every_content_route_of_a_gated_run_answers_one_counted_line(world, method, sub):
    run_id = _run(applied=True)
    _gated(_send(world, method, f"/api/reviews/runs/{run_id}/{sub}", "u_sub"), f"{method} runs/{{id}}/{sub}")


@pytest.mark.parametrize("method,sub", PAPER_ROUTES)
def test_every_route_of_a_paper_with_a_gated_run_answers_one_counted_line(world, method, sub):
    _aim_run(book_id="doc_std")  # the general (aim) review: its view, sheets and decisions
    _gated(_send(world, method, f"/api/reviews/papers/doc_sub/{sub}", "u_sub"), f"{method} papers/{{id}}/{sub}")


def test_any_review_route_asked_about_a_gated_run_answers_the_line(world):
    run_id = _run(applied=True)
    for url in (f"/api/reviews/findings?review_run_id={run_id}", f"/api/reviews/runs/counts?run_id={run_id}"):
        _gated(world.get(url, headers=h("u_sub")), url)


def test_a_gated_runs_findings_are_left_out_and_their_routes_refused(world):
    run_id = _run(applied=True)
    fid = _finding(run_id, standard=None, text="no book named here")  # a finding with no book of its own
    open_run = _run()
    open_fid = _finding(open_run, text="readable finding")
    r = world.get("/api/reviews/findings", headers=h("u_sub"))
    assert r.status_code == 200, r.text
    assert [f["id"] for f in r.json()["findings"]] == [open_fid] and r.json()["total"] == 1
    for sub in ("", "/evidence", "/history", "/traceability", "/evidence-image"):
        _gated(world.get(f"/api/reviews/findings/{fid}{sub}", headers=h("u_sub")), f"findings/{{id}}{sub}")
    _gated(world.patch(f"/api/reviews/findings/{fid}", headers=h("u_sub"), json={"status": "closed"}), "PATCH finding")
    full = world.get("/api/reviews/findings", headers=h("u_full")).json()
    assert {f["id"] for f in full["findings"]} == {fid, open_fid}


def test_the_run_list_and_detail_show_a_gated_run_as_its_frame_and_count(world):
    outcome = {"recommended_code": "Revise", "recommended_reason": "QUOTE-FROM-BOOK ＳＴＤ-A-００１ 6.2.2",
               "requirements_not_applied": [{"subject": "pump", "submittal_equipment": "valve", "count": 1,
                                             "line": "referenced standard", "standards": [
                                                 {"standard_document_id": "doc_std", "standard_name": STD_NAME,
                                                  "count": 1, "clauses": ["6.2.2"]}]}]}
    run_id = _run(outcome)
    _finding(run_id, standard="doc_std")
    r = world.get("/api/reviews/runs", headers=h("u_sub"))
    assert r.status_code == 200, r.text
    [row] = r.json()["runs"]
    _no_foreign(r.text, "GET /api/reviews/runs")
    assert "ＳＴＤ" not in r.text
    assert row["review_run_id"] == run_id and row["submittal_document_id"] == "doc_sub"
    assert row["rule_books_not_readable"] == 1 and row["not_shown"] == readable_refs.gate_line(1)
    assert row["recommended_code"] is None and row["recommended_reason"] is None
    assert row["findings_total"] == 1  # counts stay
    one = world.get(f"/api/reviews/runs/{run_id}", headers=h("u_sub"))
    assert one.status_code == 200, one.text
    _no_foreign(one.text, "GET /api/reviews/runs/{id}")
    assert one.json()["not_shown"] == readable_refs.gate_line(1)


def test_the_admin_and_the_full_grant_see_the_run_as_before(world):
    outcome = {"recommended_code": "Revise", "recommended_reason": "QUOTE-FROM-BOOK"}
    run_id = _run(outcome, applied=True)
    for user in ("u_full", "u_admin"):
        [row] = world.get("/api/reviews/runs", headers=h(user)).json()["runs"]
        assert row["standards_in_scope"] == 1 and row["recommended_code"], user
        assert row["rule_books_not_readable"] is None and row["not_shown"] is None, user
        for method, sub in RUN_ROUTES[:12]:
            r = _send(world, method, f"/api/reviews/runs/{run_id}/{sub}", user)
            assert not (r.status_code == 403 and "rule_book_not_readable" in r.text), (user, sub)
    from app import access

    admin = access.scope_for_user("u_admin")
    assert readable_refs.run_hidden(admin, [run_id]) == {}
    assert readable_refs.run_hidden(access.unrestricted_scope(), [run_id]) == {}


def test_a_run_whose_paper_the_caller_cannot_read_stays_a_404(world):
    run_id = _run(applied=True)
    r = world.get(f"/api/reviews/runs/{run_id}/summary", headers=h("u_none"))
    assert r.status_code == 404 and "rule_book_not_readable" not in r.text


def test_a_run_with_no_unreadable_book_is_not_gated(world):
    run_id = _run({"recommended_code": "Revise", "recommended_reason": "plain words"})
    [row] = world.get("/api/reviews/runs", headers=h("u_sub")).json()["runs"]
    [full] = world.get("/api/reviews/runs", headers=h("u_full")).json()["runs"]
    assert row["not_shown"] is None and row == full
    assert world.get(f"/api/reviews/runs/{run_id}/summary", headers=h("u_sub")).status_code == 200


@pytest.mark.parametrize("where", [
    "outcome-id", "outcome-text-id", "applied", "finding", "aim-id", "aim-name", "agent-line-id", "agent-line-name",
])
def test_every_place_a_run_stores_a_book_gates_it(world, monkeypatch, where):
    """Each probe of rounds 1-4, one place at a time: an id in the stored outcome (as a value, inside text), the
    applicable list, a finding with only an id, the general review's line (id, or the book's name with no id), and the AI
    reviewer's line (an id inside its JSON only, or the book's name only)."""
    from app import access

    scope = access.scope_for_user("u_sub")
    if where == "outcome-id":
        run_id = _run({"cited_clauses": [{"standard_document_id": "doc_std"}]})
    elif where == "outcome-text-id":
        run_id = _run({"requirement_split": {"examples": ["see doc_std clause 6.2.2"]}})
    elif where == "applied":
        run_id = _run(applied=True)
    elif where == "finding":
        run_id = _run()
        _finding(run_id, standard="doc_std")
    elif where == "aim-id":
        run_id = _aim_run(book_id="doc_std")
    elif where == "aim-name":
        run_id = _aim_run(standard="STD-A-001")
    else:
        from app import agent_review_schema
        from app.config import settings

        monkeypatch.setattr(settings, "agent_review_enabled", True)
        monkeypatch.setattr(agent_review_schema, "require_on", lambda: None)
        run_id = _run()
        conn = connect()
        agent_review_schema.create_tables(conn)
        line = {"standard_document_id": "doc_std"} if where == "agent-line-id" else {}
        with conn:
            conn.execute("INSERT INTO agent_review_line (run_id, item_id, verdict_class, word, clause, rule_book, reason,"
                         " rule_tier, line_json, decided_at) VALUES (?, 'i1', 'Query for the engineer', 'Query', '6.2.2', ?, 'QUOTE-FROM-BOOK',"
                         " 'Owner', ?, ?)",
                         (run_id, None if where == "agent-line-id" else STD_NAME, json.dumps(line), now()))
    assert readable_refs.run_hidden(scope, [run_id]) == {run_id: 1}, where
    _gated(world.get(f"/api/reviews/runs/{run_id}/summary", headers=h("u_sub")), where)


def test_a_name_only_adds_hiding_never_hides_a_readable_book(world, tmp_path):
    from app import access

    add_document("doc_std12", "STD-A-0012.pdf", tmp_path)  # u_sub may not open it; the run uses STD-A-001 only
    run_id = _aim_run(standard="STD-A-001")
    sub = access.scope_for_user("u_sub")
    assert readable_refs.run_hidden(sub, [run_id]) == {run_id: 1}
    full = access.scope_for_user("u_full")  # may open STD-A-001 but not STD-A-0012: a similar name never gates
    assert readable_refs.run_hidden(full, [run_id]) == {}


def test_the_report_file_and_the_deliverable_view_leave_out_a_gated_run(world):
    run_id = _run(applied=True)
    _finding(run_id)
    _gated(world.post("/api/reviews/report", headers=h("u_sub"), json={"document_id": "doc_sub"}), "POST report")


#: the rule book converter's own runs (not review runs); named only here, since only its modules may name them in app/
_RULE_BOOK_CONVERSION = {"compiled_rules", "rulebook_run"}


def test_every_table_with_a_run_id_is_decided(world, monkeypatch):
    """A new table that stores a run's content is either read by the gate (`SOURCES`) or listed with why it is not."""
    from app import agent_review_schema, aim_review_store
    from app.config import settings

    monkeypatch.setattr(settings, "agent_review_enabled", True)
    monkeypatch.setattr(agent_review_schema, "require_on", lambda: None)

    conn = connect()
    agent_review_schema.create_tables(conn)
    aim_review_store.ensure_schema(conn)
    scanned = {t for t, _c, _cols in readable_refs.SOURCES}
    undecided = []
    for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if (cols & {"run_id", "review_run_id"} and table not in scanned and table not in readable_refs.NOT_SCANNED
                and table not in _RULE_BOOK_CONVERSION):
            undecided.append(table)
    assert not undecided, f"decide in readable_refs.SOURCES or NOT_SCANNED: {undecided}"


def test_listing_200_runs_stays_quick_for_a_narrow_reader(world):
    for i in range(200):
        _run({"recommended_code": "Revise", "cited_clauses": [{"standard_document_id": "doc_std" if i % 2 else "doc_sub"}]})
    started = time.perf_counter()
    r = world.get("/api/reviews/runs?limit=200", headers=h("u_sub"))
    narrow = time.perf_counter() - started
    assert r.status_code == 200 and sum(1 for row in r.json()["runs"] if row["not_shown"]) == 100
    started = time.perf_counter()
    world.get("/api/reviews/runs?limit=200", headers=h("u_full"))
    full = time.perf_counter() - started
    assert narrow < full * 1.5 + 0.5, (narrow, full)
