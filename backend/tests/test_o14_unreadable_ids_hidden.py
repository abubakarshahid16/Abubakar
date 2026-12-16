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
import re
import time
import uuid

import pytest

from app import readable_refs
from app.db import connect
from tests.r2_security_support import (  # noqa: F401
    add_document,
    h,
    now,
    temp_storage,
    world,
)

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


def _aim_run(*, standard: str | None = None, book_id: str | None = None, at: str | None = None) -> str:
    from app import aim_review_store

    conn = connect()
    aim_review_store.ensure_schema(conn)
    run_id = "aim-" + uuid.uuid4().hex[:12]
    with conn:
        conn.execute("INSERT INTO review_runs (id, submittal_document_id, status, outcome_json, created_at, updated_at)"
                     " VALUES (?, 'doc_sub', 'completed', '{}', ?, ?)", (run_id, now(), now()))
        conn.execute("INSERT INTO aim_runs (run_id, paper_document_id, status, created_at, finished_at)"
                     " VALUES (?, 'doc_sub', 'done', ?, ?)", (run_id, at or now(), at or now()))
        uses_book = bool(standard or book_id)
        conn.execute("INSERT INTO aim_lines (run_id, line_no, label, shown_label, comment, standard, book_document_id, clause)"
                     " VALUES (?, 1, 'Fail', 'Fail', ?, ?, ?, ?)",
                     (run_id, "QUOTE-FROM-BOOK" if uses_book else "an open comment", standard, book_id,
                      "6.2.2" if uses_book else "1.1"))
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
    ("POST", "general/decision"), ("POST", "general/signoff"), ("POST", "points/decision"),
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
    _run(applied=True)  # and the rule check the points page and its file draw from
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
_RULE_BOOK_CONVERSION = {"compiled_rules", "compile_runs", "rulebook_run", "rulebook_provenance", "rulebook_snapshot", "rulebook_compiled_row"}
def _names_a_run(name: str) -> bool:
    """A column (or table) whose name holds a `run` token, split on "_" (run_id, origin_run_key, run_ref, made_by_run)."""
    return bool({"run", "runs"} & set(name.casefold().split("_")))


def _run_columns(conn, table: str) -> list[str]:
    """The columns of `table` naming a run: by a `run` token, or by a foreign key to a table whose name holds one."""
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    keyed = {r[3] for r in conn.execute(f"PRAGMA foreign_key_list({table})") if _names_a_run(r[2])}
    return [c for c in cols if _names_a_run(c) or c in keyed]


def _undecided_tables(conn) -> list[str]:
    scanned = {t for t, _c, _cols in readable_refs.SOURCES}
    return sorted(
        table for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        if _run_columns(conn, table) and table not in scanned and table not in readable_refs.NOT_SCANNED
        and table not in _RULE_BOOK_CONVERSION)


def _full_schema(monkeypatch):
    """The app's whole schema: `init_db`, then every module's own table maker (tables made lazily included)."""
    import importlib
    import inspect
    import pkgutil

    import app as app_pkg
    from app import agent_review_schema
    from app.config import settings

    monkeypatch.setattr(settings, "agent_review_enabled", True)
    monkeypatch.setattr(agent_review_schema, "require_on", lambda: None)
    conn = connect()
    for info in pkgutil.walk_packages(app_pkg.__path__, "app."):
        try:
            module = importlib.import_module(info.name)
        except Exception:  # noqa: BLE001 - a module that cannot import here makes no table
            continue
        for name in ("ensure_schema", "ensure_tables", "create_tables", "_ensure", "ensure_table"):
            fn = getattr(module, name, None)
            if not callable(fn) or getattr(fn, "__module__", None) != module.__name__:
                continue
            params = [p for p in inspect.signature(fn).parameters.values() if p.default is p.empty]
            try:
                fn(conn) if len(params) == 1 else fn() if not params else None
            except Exception:  # noqa: BLE001 - a maker that needs more is covered by the source scan below
                pass
    return conn


def test_every_table_with_a_run_column_of_any_name_is_decided(world, monkeypatch):
    """Every table with a column naming a run, by ANY name (run_id, review_run_id, first_/last_review_run_id, from_run_id,
    made_by_run, ...), in the app's whole schema, is read by the gate (`SOURCES`) or listed with why it is not."""
    conn = _full_schema(monkeypatch)
    undecided = _undecided_tables(conn)
    assert not undecided, f"decide in readable_refs.SOURCES or NOT_SCANNED: {undecided}"
    for table in ("crs_comment_numbers", "review_code_open_points", "agent_review_answer", "agent_review_answer_run",
                  "aim_issues", "aim_issue_links"):
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (table,)).fetchone(), f"{table} not made"


def test_every_create_table_in_the_source_with_a_run_column_is_decided():
    """The same, read from the source: a table made only on some path still has to be decided."""
    from pathlib import Path

    app_dir = Path(readable_refs.__file__).parent
    decided = ({t for t, _c, _cols in readable_refs.SOURCES} | set(readable_refs.NOT_SCANNED) | _RULE_BOOK_CONVERSION)
    undecided = set()
    for path in app_dir.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r"CREATE TABLE IF NOT EXISTS ([A-Za-z_][A-Za-z0-9_]*)\s*\((.*?)\n\s*\)", text, re.S):
            lines = [line.strip() for line in m.group(2).split(",") if line.strip()]
            names_run = any(_names_a_run(line.split()[0]) for line in lines) or any(
                _names_a_run(t) for t in re.findall(r"REFERENCES\s+([A-Za-z_][A-Za-z0-9_]*)", m.group(2)))
            if names_run and m.group(1) not in decided:
                undecided.add(m.group(1))
    assert not undecided, f"decide in readable_refs.SOURCES or NOT_SCANNED: {sorted(undecided)}"


def test_a_run_column_of_an_odd_name_or_a_foreign_key_to_a_run_is_found(world):
    """Planted faults: tables naming a run as `origin_run_key`, `run_ref`, or only by a foreign key, are undecided."""
    conn = connect()
    with conn:
        conn.execute("CREATE TABLE planted_a (id TEXT, origin_run_key TEXT)")
        conn.execute("CREATE TABLE planted_b (id TEXT, run_ref TEXT)")
        conn.execute("CREATE TABLE planted_c (id TEXT, src TEXT REFERENCES review_runs(id))")
        conn.execute("CREATE TABLE planted_d (id TEXT, running_total INTEGER, rerun TEXT)")  # no `run` token: not a run
    got = _undecided_tables(conn)
    assert {"planted_a", "planted_b", "planted_c"} <= set(got) and "planted_d" not in got, got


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


# ---------------------------------------------------------------- round 5 of #2277: data level, per run, counted


def test_structured_search_never_returns_a_gated_runs_finding(world):
    """Reviewer B: /api/search/structured returned a gated run's finding sentence (a finding with no book id of its own)."""
    run_id = _run(applied=True)
    _finding(run_id, standard=None, text="SECRET-SENTENCE written from the hidden book")
    open_run = _run()
    _finding(open_run, text="SECRET-SENTENCE from an open review")
    r = world.get("/api/search/structured?q=SECRET-SENTENCE&kind=finding", headers=h("u_sub"))
    assert r.status_code == 200, r.text
    assert [x["label"] for x in r.json()["results"]] == ["SECRET-SENTENCE from an open review"]
    full = world.get("/api/search/structured?q=SECRET-SENTENCE&kind=finding", headers=h("u_full")).json()
    assert len(full["results"]) == 2


def test_the_findings_list_counts_what_it_left_out(world):
    gated = _run(applied=True)
    _finding(gated)
    _finding(gated)
    _finding(_run())
    body = world.get("/api/reviews/findings", headers=h("u_sub")).json()
    assert body["total"] == 1 and body["not_shown"] == 2
    assert body["not_shown_line"] == "2 finding(s) from reviews that used rule books you cannot open are not shown."
    full = world.get("/api/reviews/findings", headers=h("u_full")).json()
    assert full["total"] == 3 and full["not_shown"] is None and full["not_shown_line"] is None


def test_a_gated_row_sends_null_not_zero_for_what_it_does_not_hold(world):
    _run(applied=True)
    [row] = world.get("/api/reviews/runs", headers=h("u_sub")).json()["runs"]
    assert row["standards_in_scope"] is None
    _aim_run(book_id="doc_std")
    for row in world.get("/api/reviews/runs", headers=h("u_sub")).json()["runs"]:
        assert row["standards_in_scope"] is None and row["not_shown"]


def test_one_gated_and_one_open_review_of_a_paper_are_judged_per_run(world):
    old = _aim_run(book_id="doc_std", at="2026-01-01T00:00:00+00:00")  # older, gated
    new = _aim_run(at="2026-02-01T00:00:00+00:00")  # newer, open
    r = world.get("/api/reviews/papers/doc_sub/general", headers=h("u_sub"))
    assert r.status_code == 200, r.text
    assert r.json()["run_id"] == new
    assert r.json()["other_reviews_not_shown"] == (
        "1 other review(s) of this paper used rule books you cannot open and are not shown.")
    _no_foreign(r.text, "the open review's page")
    _gated(world.get(f"/api/reviews/papers/doc_sub/general?run_id={old}", headers=h("u_sub")), "general?run_id=old")
    _gated(world.post("/api/reviews/papers/doc_sub/general/decision", headers=h("u_sub"),
                      json={"run_id": old, "item_id": "x", "state": "accepted"}), "decision on the gated run (body)")
    hist = world.get("/api/reviews/papers/doc_sub/history", headers=h("u_sub"))
    assert hist.status_code == 200, hist.text
    rows = {row["run_id"]: row for row in hist.json()["runs"]}
    assert rows[old]["files"] == [] and rows[old]["not_shown"] == readable_refs.gate_line(1)
    assert "not_shown" not in rows[new]
    full = world.get("/api/reviews/papers/doc_sub/general", headers=h("u_full")).json()
    assert "other_reviews_not_shown" not in full


def test_the_newest_review_gated_and_an_older_one_open_still_gates_the_page(world):
    _aim_run(at="2026-01-01T00:00:00+00:00")
    _aim_run(book_id="doc_std", at="2026-02-01T00:00:00+00:00")
    _gated(world.get("/api/reviews/papers/doc_sub/general", headers=h("u_sub")), "general (newest gated)")


def test_the_feedback_report_leaves_gated_runs_out(world):
    _finding(_run(applied=True), text="SECRET-SENTENCE")
    r = world.get("/api/reviews/feedback", headers=h("u_sub"))
    assert r.status_code == 200 and "SECRET-SENTENCE" not in r.text and "QUOTE-FROM-BOOK" not in r.text


def test_every_reader_of_run_content_is_listed_with_how_it_is_gated():
    """Every module in app/ that reads a run's content tables is in `readable_refs.READERS` with how a caller's view of it
    is gated; a new reader fails here until it is decided."""
    import re
    from pathlib import Path

    pattern = re.compile(
        r"FROM\s+(review_findings|aim_lines|agent_review_line|agent_review_rule|agent_review_general)\b"
        r"|FROM \{(aim_review_store\.)?LINES\}|SELECT[^\"]*outcome_json|outcome_json FROM")
    app_dir = Path(readable_refs.__file__).parent
    found = set()
    for path in app_dir.rglob("*.py"):
        if pattern.search(path.read_text(encoding="utf-8")):
            found.add(".".join(path.relative_to(app_dir).with_suffix("").parts))
    # the rule book v2 CRS (behind its own switch) is named only here: only its own modules may name it in app/
    missing = sorted(found - set(readable_refs.READERS) - {"rulebook_v2_crs"})
    assert not missing, f"list in readable_refs.READERS with how it is gated: {missing}"


def test_structured_search_is_no_word_probe_of_a_gated_run(world):
    """Reviewer A: a word that only a gated run's requirement or quote holds finds nothing (no oracle)."""
    _finding(_run(applied=True), standard=None)
    for q in ("QUOTE-FROM-BOOK", "6.2.2", "act"):
        r = world.get(f"/api/search/structured?q={q}&kind=finding", headers=h("u_sub"))
        assert r.status_code == 200 and r.json()["results"] == [], q


def test_a_carried_comment_written_on_a_gated_run_is_withheld_and_counted(world):
    from app import crs_numbers

    gated = _run(applied=True)
    clean = _run()
    key, label = crs_numbers.scope_of_document("doc_sub", None)
    with connect() as conn:
        conn.execute(
            "INSERT INTO crs_comment_numbers (scope_key, row_key, seq, label, first_document_id, first_review_run_id,"
            " last_review_run_id, assigned_at, status, comment, standard_reference, issued)"
            " VALUES (?, 'k-old', 1, ?, 'doc_sub', ?, ?, ?, 'Open', 'QUOTE-FROM-BOOK', 'STD-A-001 6.2.2', 1)",
            (key, label, gated, gated, now()))
    r = world.get(f"/api/reviews/runs/{clean}/crs/preview", headers=h("u_sub"))
    assert r.status_code == 200, r.text
    _no_foreign(r.text, "the clean run's preview")
    assert readable_refs.carried_line(1) in r.text
    full = world.get(f"/api/reviews/runs/{clean}/crs/preview", headers=h("u_full"))
    assert "QUOTE-FROM-BOOK" in full.text and readable_refs.carried_line(1) not in full.text
    import io

    from openpyxl import load_workbook

    x = world.get(f"/api/reviews/runs/{clean}/crs", headers=h("u_sub"))
    assert x.status_code == 200, x.text
    text = " ".join(str(c.value) for ws in load_workbook(io.BytesIO(x.content)).worksheets
                    for row in ws.iter_rows() for c in row if c.value is not None)
    _no_foreign(text, "the clean run's xlsx")


def test_the_feedback_report_counts_what_it_left_out(world):
    _finding(_run(applied=True))
    body = world.get("/api/reviews/feedback", headers=h("u_sub")).json()
    assert "1 finding(s) from reviews that used rule books you cannot open are not shown." in body["boundary"]
    assert "not shown" not in world.get("/api/reviews/feedback", headers=h("u_full")).json()["boundary"]


def test_a_run_that_reused_a_checklist_built_from_a_hidden_book_is_gated(world):
    from app import access, aim_review_store

    conn = connect()
    aim_review_store.ensure_schema(conn)
    run_id = _aim_run()
    with conn:
        conn.execute(f"INSERT INTO {aim_review_store.CHECKLISTS} (key, sha256, current, built_from, body_json, books_json,"
                     " made_at) VALUES ('ck', 'sha', 1, 'invented', '{}', '[\"doc_std\"]', ?)", (now(),))
        conn.execute("UPDATE aim_runs SET checklist_key = 'ck', checklist_sha256 = 'sha' WHERE run_id = ?", (run_id,))
    assert readable_refs.run_hidden(access.scope_for_user("u_sub"), [run_id]) == {run_id: 1}


def test_a_chat_comment_is_never_filed_on_a_gated_review(world):
    """Reviewer A: "file as comment" must refuse adding to a run gated for the caller (403, the sentence)."""
    from app import chat, db

    _run(applied=True)
    convo = world.post("/api/conversations", headers=h("u_sub")).json()["id"]
    conn = db.connect()
    chat._insert_message(conn, convo, role="user", text="write that as a comment",
                         resolved_question="write that as a comment", carried_terms=[])
    message = chat._insert_message(
        conn, convo, role="assistant", text="an invented comment", answer_type="general",
        payload={"draft": {"type": "comment", "text": "an invented comment", "status": "draft",
                           "source_ids": ["doc_sub"]}, "answer_kind": "action"})
    r = world.post(f"/api/conversations/{convo}/messages/{message['id']}/comment", headers=h("u_sub"),
                   json={"text": "an invented comment"})
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["message"] == readable_refs.gate_line(1)
    assert connect().execute("SELECT COUNT(*) FROM review_findings WHERE origin = 'chat'").fetchone()[0] == 0


def test_a_run_that_used_a_deleted_rule_book_is_gated_for_all_but_an_admin(world):
    """Deletion-design study: a reference to a document that no longer exists used to be skipped, so a DELETED rule book's
    wording stayed readable for everyone. Fail closed: a deleted book counts as one the caller cannot open."""
    run_id = _run({"cited_clauses": [{"standard_document_id": "doc_std"}]})
    _finding(run_id, standard="doc_std")
    from app import document_refs

    with connect() as conn:  # deleted as the app deletes: the row goes, the delete is recorded
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("DELETE FROM document_role_access WHERE document_id = 'doc_std'")
        conn.execute("DELETE FROM documents WHERE id = 'doc_std'")
        document_refs.record_document_deleted(conn, "doc_std", {}, actor=None)
    _gated(world.get(f"/api/reviews/runs/{run_id}/summary", headers=h("u_full")), "deleted book, full grant")
    [row] = world.get("/api/reviews/runs", headers=h("u_full")).json()["runs"]
    assert row["not_shown"] == readable_refs.gate_line(1)
    r = world.get(f"/api/reviews/runs/{run_id}/summary", headers=h("u_admin"))
    assert r.status_code == 200 and "rule_book_not_readable" not in r.text


def test_a_deleted_book_in_the_apps_id_shape_is_gated_even_without_a_record(world):
    gone = readable_refs._Gone(connect(), frozenset({"doc_0123456789ab"}))
    assert "doc_fedcba987654" in gone and "doc_0123456789ab" not in gone
    assert "an-invented-id" not in gone  # a pointer that never named a document of this app names nothing


def test_a_carried_comment_from_a_revision_the_caller_cannot_open_is_withheld_and_counted(world, tmp_path):
    """Reviewer A, round 6: revisions A and B share one document number (one comment sequence); the caller may open B,
    not A. A run on A, with readable books only, left an issued Open comment: B's preview, sheet and the number's own
    routes never give its words or A's file name; it is counted. The admin sees it."""
    import io

    from openpyxl import load_workbook

    from app import crs_numbers

    add_document("doc_rev_a", "invented-revision-a.pdf", tmp_path)  # revision A: no grant for u_sub
    run_a = str(uuid.uuid4())
    run_b = _run()  # a review of revision B (doc_sub), no unreadable book
    with connect() as conn:
        conn.execute(
            "INSERT INTO review_runs (id, submittal_document_id, status, outcome_json, created_at, updated_at)"
            " VALUES (?, 'doc_rev_a', 'completed', '{}', ?, ?)", (run_a, now(), now()))
        key, label = crs_numbers.scope_of_document("doc_sub", None)
        conn.execute(
            "INSERT INTO crs_comment_numbers (scope_key, row_key, seq, label, first_document_id, first_review_run_id,"
            " last_review_run_id, assigned_at, status, document_name, comment, issued)"
            " VALUES (?, 'k-rev-a', 1, ?, 'doc_rev_a', ?, ?, ?, 'Open', 'invented-revision-a.pdf', 'REVISION-A-WORDS', 1)",
            (key, label, run_a, run_a, now()))
    assert readable_refs.run_hidden(__import__("app.access", fromlist=["x"]).scope_for_user("u_sub"), [run_a]) == {}
    narrow = world.get(f"/api/reviews/runs/{run_b}/crs/preview", headers=h("u_sub"))
    assert narrow.status_code == 200, narrow.text
    for word in ("REVISION-A-WORDS", "invented-revision-a", "doc_rev_a", run_a):
        assert word not in narrow.text, word
    assert readable_refs.carried_line(1) in narrow.text
    x = world.get(f"/api/reviews/runs/{run_b}/crs", headers=h("u_sub"))
    assert x.status_code == 200, x.text
    text = " ".join(str(c.value) for ws in load_workbook(io.BytesIO(x.content)).worksheets
                    for row in ws.iter_rows() for c in row if c.value is not None)
    assert "REVISION-A-WORDS" not in text and "invented-revision-a" not in text
    ref = crs_numbers.format_ref(label, 1)
    assert world.get(f"/api/reviews/runs/{run_b}/crs/comments/{ref}/history", headers=h("u_sub")).status_code == 404
    admin = world.get(f"/api/reviews/runs/{run_b}/crs/preview", headers=h("u_admin"))
    assert "REVISION-A-WORDS" in admin.text and readable_refs.carried_line(1) not in admin.text
    assert world.get(f"/api/reviews/runs/{run_b}/crs/comments/{ref}/history", headers=h("u_admin")).status_code == 200


def _revision_a_comment(tmp_path) -> tuple[str, str, str]:
    """Revision A (doc_rev_a, no grant for u_sub) and a run on it that left an issued Open comment in the number sequence it
    shares with revision B (doc_sub). Returns (run on A, scope key, label)."""
    from app import crs_numbers

    add_document("doc_rev_a", "invented-revision-a.pdf", tmp_path)
    run_a = str(uuid.uuid4())
    with connect() as conn:
        conn.execute(
            "INSERT INTO review_runs (id, submittal_document_id, status, outcome_json, created_at, updated_at)"
            " VALUES (?, 'doc_rev_a', 'completed', '{}', ?, ?)", (run_a, now(), now()))
        key, label = crs_numbers.scope_of_document("doc_sub", None)
        conn.execute(
            "INSERT INTO crs_comment_numbers (scope_key, row_key, seq, label, first_document_id, first_review_run_id,"
            " last_review_run_id, assigned_at, status, document_name, comment, issued)"
            " VALUES (?, 'k-rev-a', 1, ?, 'doc_rev_a', ?, ?, ?, 'Open', 'invented-revision-a.pdf', 'REVISION-A-WORDS', 1)",
            (key, label, run_a, run_a, now()))
    return run_a, key, label


def _grant(doc: str, role: str) -> None:
    with connect() as conn:
        conn.execute("INSERT INTO document_role_access (document_id, role_id, permission, granted_at)"
                     " VALUES (?, ?, 'read', ?)", (doc, role, now()))


def test_an_issued_copy_holding_a_comment_from_a_revision_the_caller_cannot_open_is_refused(world, tmp_path):
    """Reviewer A, round 7: A -> B -> C. A comment of revision A is carried into the copy issued on run C of revision B. The
    copy is stored with the ids its comments rest on; u_sub (may open B, not A) is refused with the counted sentence; the
    full grant and the admin get the bytes unchanged. A copy kept before the ids were stored is judged from its paper's
    whole sequence."""
    import hashlib

    from app import crs_issue

    _revision_a_comment(tmp_path)
    _grant("doc_rev_a", "r_full")
    run_c = _run()  # a later review of revision B, no unreadable book
    data = b"INVENTED-ISSUED-BYTES"
    copy = crs_issue.archive(run_c, data, "invented-issued.xlsx", actor="u_full")
    stored = connect().execute("SELECT sources_json FROM crs_issued_copies WHERE id = ?", (copy["id"],)).fetchone()[0]
    assert "doc_rev_a" in stored and "REVISION-A" not in stored and "invented-revision" not in stored  # ids only
    url = f"/api/reviews/runs/{run_c}/crs/issued/{copy['id']}"
    narrow = world.get(url, headers=h("u_sub"))
    assert narrow.status_code == 404 and readable_refs.copy_line(1) in narrow.text
    assert "INVENTED-ISSUED-BYTES" not in narrow.text and "doc_rev_a" not in narrow.text
    for user in ("u_full", "u_admin"):
        got = world.get(url, headers=h(user))
        assert got.status_code == 200 and hashlib.sha256(got.content).hexdigest() == copy["sha256"], user
    assert all("sources_json" not in c for c in crs_issue.issued(run_c))  # never served
    with connect() as conn:  # a copy kept before the ids were stored
        conn.execute("UPDATE crs_issued_copies SET sources_json = NULL WHERE id = ?", (copy["id"],))
    assert world.get(url, headers=h("u_sub")).status_code == 404
    assert world.get(url, headers=h("u_full")).status_code == 200


def test_a_reply_to_a_withheld_number_is_answered_as_an_unknown_number_and_writes_nothing(world, tmp_path):
    """Reviewer A, round 7: the reply import treats a number withheld from the caller exactly as one that does not exist."""
    import io

    from openpyxl import Workbook

    from app import crs_export, crs_numbers

    _run_a, key, label = _revision_a_comment(tmp_path)
    run_b = _run()

    def reply(user: str, seq: int) -> dict:
        book = Workbook()
        sheet = book.active
        for col, head in enumerate(("Item No", "Page", "Section", "Comment", "Ref", "Contractor's Response"), 1):
            sheet.cell(crs_export.COLUMN_HEADER_ROW, col).value = head
        sheet.cell(crs_export.COLUMN_HEADER_ROW + 1, 1).value = crs_numbers.format_ref(label, seq)
        sheet.cell(crs_export.COLUMN_HEADER_ROW + 1, 6).value = "Accepted - invented reply"
        buffer = io.BytesIO()
        book.save(buffer)
        r = world.post(f"/api/reviews/runs/{run_b}/crs/reply", headers=h(user),
                       files={"file": ("reply.xlsx", buffer.getvalue(), "application/octet-stream")})
        assert r.status_code == 200, r.text
        return r.json()

    withheld, unknown = reply("u_sub", 1), reply("u_sub", 99)
    assert {k: v for k, v in withheld.items() if k != "rows"} == {k: v for k, v in unknown.items() if k != "rows"}
    assert withheld["unknown_number"] == 1 and withheld["rows"][0]["outcome"] == unknown["rows"][0]["outcome"]
    row = connect().execute("SELECT response_text FROM crs_comment_numbers WHERE scope_key = ? AND seq = 1", (key,)).fetchone()
    assert row[0] is None  # nothing written
    assert reply("u_admin", 1)["updated"] == 1  # the admin control
