"""Rule 5: a row the caller may read never NAMES another document they may not open (counted, never named).

Found by a 20-user drill: (a) the document list's `superseded_by` (and `classification.superseded_by`) carried the id of a
document outside the caller's grants; (b) the review list carried `standard_document_id` and `standard_name` of rule books
outside the caller's grants (the run's stored outcome: requirements not applied, table values not compared, the clause
checks per standard, cited clauses). One rule now (`readable_refs`): the id and the name go, a count stays. The full grant
and the admin see everything as before. Invented names only (STD-A-001, STD-B-002).
"""

from __future__ import annotations

import json
import uuid

from app import readable_refs
from app.db import connect

from tests.r2_security_support import add_document, h, now, temp_storage, world  # noqa: F401

STD_NAME = "STD-A-001.pdf"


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


def _outcome() -> dict:
    return {
        "recommended_code": "Manual Review Required",
        "requirements_not_applied": [
            {
                "subject": "pump",
                "submittal_equipment": "valve",
                "count": 3,
                "line": "3 requirements not applied: they are about pump, this submittal is valve",
                "standards": [
                    {
                        "standard_document_id": "doc_std",
                        "standard_name": STD_NAME,
                        "count": 3,
                        "clauses": ["6.2.2", "7.1"],
                    }
                ],
            }
        ],
        "table_values_not_compared": [
            {
                "standard_document_id": "doc_std",
                "standard_name": STD_NAME,
                "count": 4,
                "table_count": 1,
                "reasons": {"no_field": 4},
                "line": f"4 table values in 1 table of {STD_NAME} not compared: no matching field on this submittal",
                "tables": [{"page": 14, "count": 4, "examples": ["design pressure"]}],
            }
        ],
        "requirement_split": {
            "clause_checks": {
                "sentences": 9,
                "asked": 5,
                "proposed": 4,
                "no_limit": 1,
                "refused": {},
                "could_not_read": 0,
                "not_asked_budget": 0,
                "model": "invented-model",
                "by_standard": {
                    "doc_std": {"label": STD_NAME, "sentences": 9, "asked": 5}
                },
            },
            "cited_clauses": [
                {
                    "standard_document_id": "doc_std",
                    "standard": "STD-A-001",
                    "clauses": ["6.2"],
                    "clauses_not_found": [],
                    "narrowed": True,
                    "sure": True,
                    "pages": [14],
                    "kept": 2,
                    "outside": 1,
                    "unsure": 0,
                }
            ],
        },
    }


def _run(outcome: dict | None = None) -> str:
    run_id = str(uuid.uuid4())
    with connect() as conn:
        conn.execute(
            "INSERT INTO review_runs (id, submittal_document_id, status, outcome_json, created_at, updated_at)"
            " VALUES (?, 'doc_sub', 'completed', ?, ?, ?)",
            (run_id, json.dumps(outcome or _outcome()), now(), now()),
        )
    return run_id


def _no_foreign(text: str, where: str) -> None:
    for secret in ("doc_std", "STD-A-001", "6.2.2", "STDA001", "STD A 001", "QUOTE-FROM-BOOK"):
        assert secret not in text, (
            f"{secret!r} named to a reader who may not open it, via {where}"
        )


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


# ---------------------------------------------------------------- (b) rule books on a review row


def test_review_list_counts_never_names_an_unreadable_rule_book(world):
    run_id = _run()
    for path in ("/api/reviews/runs", f"/api/reviews/runs/{run_id}"):
        r = world.get(path, headers=h("u_sub"))
        assert r.status_code == 200, (path, r.text)
        _no_foreign(r.text, path)
        row = r.json()["runs"][0] if "runs" in r.json() else r.json()
        assert row["rule_books_not_readable"] == 1
        # the counts stay: only the book's id and name go
        [line] = row["table_values_not_compared"]
        assert line["count"] == 4 and line["standard_document_id"] is None
        # one summed line for the hidden books: no subject, no reasons, no tables
        assert line["standard_name"] == "1 rule book you cannot open"
        assert line["tables"] == [] and line["reasons"] == {} and line["table_count"] == 1
        [applied] = row["requirements_not_applied"]
        assert applied["count"] == 3 and applied["subject"] is None
        [book] = applied["standards"]
        assert book["count"] == 3 and book["clauses"] == [] and book["standard_document_id"] is None
        by = row["requirement_split"]["clause_checks"]["by_standard"]
        assert by == {
            readable_refs.HIDDEN_KEY: {
                "sentences": 9,
                "asked": 5,
                "books": 1,
                "label": "1 rule book you cannot open",
                "standard_withheld": True,
            }
        }
    summary = world.get(f"/api/reviews/runs/{run_id}/summary", headers=h("u_sub"))
    assert summary.status_code == 200, summary.text
    _no_foreign(summary.text, "run summary")


def test_review_list_unchanged_for_the_full_grant_and_the_admin(world):
    _run()
    for user in ("u_full", "u_admin"):
        [row] = world.get("/api/reviews/runs", headers=h(user)).json()["runs"]
        assert row["rule_books_not_readable"] == 0, user
        assert (
            row["table_values_not_compared"] == _outcome()["table_values_not_compared"]
        ), user
        assert (
            row["requirements_not_applied"] == _outcome()["requirements_not_applied"]
        ), user
        assert row["requirement_split"]["clause_checks"]["by_standard"] == {
            "doc_std": {"label": STD_NAME, "sentences": 9, "asked": 5}
        }, user


def test_the_stored_outcome_is_never_rewritten(world):
    run_id = _run()
    world.get("/api/reviews/runs", headers=h("u_sub"))
    stored = (
        connect()
        .execute("SELECT outcome_json FROM review_runs WHERE id = ?", (run_id,))
        .fetchone()[0]
    )
    assert json.loads(stored) == _outcome()


def test_a_pointer_to_a_document_that_no_longer_exists_is_left_alone(world):
    # it names no document, the rule `review.withhold_unreadable_standards` follows too
    assert readable_refs.hidden(["gone"], frozenset({"doc_sub"})) == frozenset()
    assert readable_refs.hidden(
        ["doc_std", "doc_sub"], frozenset({"doc_sub"})
    ) == frozenset({"doc_std"})
    assert readable_refs.readable(
        ["doc_std", "doc_sub"], frozenset({"doc_sub"})
    ) == frozenset({"doc_sub"})


# ---------------------------------------------------------------- review round 1 of #2277: whole lines, any spelling

_RUN_PATHS = ("/api/reviews/runs", "/api/reviews/runs/{r}", "/api/reviews/runs/{r}/summary",
              "/api/reviews/runs/{r}/trace", "/api/reviews/runs/{r}/crs/preview")


def _probe(world, outcome: dict, user: str = "u_sub") -> list[str]:
    run_id = _run(outcome)
    texts = []
    for path in _RUN_PATHS:
        r = world.get(path.format(r=run_id), headers=h(user))
        assert r.status_code == 200, (path, r.text)
        texts.append(r.text)
    return texts


def test_a_book_only_named_as_not_checked_is_hidden_whole(world):
    outcome = {"recommended_code": "Manual Review Required",
               "reason": f"Manual review: 1 standard(s) in scope were not checked: {STD_NAME}",
               "details": f"not checked: {STD_NAME}", "standards_not_checked": [STD_NAME]}
    for text in _probe(world, outcome):
        _no_foreign(text, "a not-checked book")
    row = world.get("/api/reviews/runs", headers=h("u_sub")).json()["runs"][0]
    assert row["rule_books_not_readable"] == 1


def test_other_spellings_and_quotes_of_a_hidden_book_never_survive(world):
    outcome = _outcome()
    outcome["table_values_not_compared"][0]["line"] = "4 table values in 1 table of STD A 001 not compared"
    outcome["requirement_split"]["clause_checks"]["note"] = "Asked per standard: STDA001 5 of 9."
    outcome["requirements_not_applied"][0]["standards"][0]["requirement"] = "QUOTE-FROM-BOOK shall be stainless"
    outcome["run_record"] = {"rulebook": {"standards": ["doc_std"]},
                             "signed": [{"decision": "x", "standards": ["doc_std"], "n": 1}]}
    for text in _probe(world, outcome):
        _no_foreign(text, "another spelling")
    # a sentence that named the book is replaced WHOLE, never edited
    row = world.get("/api/reviews/runs", headers=h("u_sub")).json()["runs"][0]
    assert row["requirement_split"]["clause_checks"]["note"] == readable_refs.TEXT_HIDDEN


def test_rules_used_counts_never_shows_a_hidden_books_rules(world, monkeypatch):
    from app import agent_review_schema
    from app.config import settings

    run_id = _run()
    monkeypatch.setattr(settings, "agent_review_enabled", True)
    monkeypatch.setattr(agent_review_schema, "require_on", lambda: None)
    conn = connect()
    agent_review_schema.create_tables(conn)
    with conn:
        conn.execute("INSERT INTO agent_review_run (run_id, submittal_document_id, paper_kind, kind_source, started_at)"
                     " VALUES (?, 'doc_sub', 'datasheet', 'code', ?)", (run_id, now()))
        conn.execute("INSERT INTO agent_review_rule (run_id, rule_key, asked, rule_book, clause, quote, standard_document_id)"
                     " VALUES (?, 'k1', 1, 'STD-A-001', '6.2.2', 'QUOTE-FROM-BOOK', 'doc_std')", (run_id,))
        conn.execute("INSERT INTO agent_review_rule (run_id, rule_key, asked, rule_book, clause, left_out_reason)"
                     " VALUES (?, 'k2', 0, 'STD A 001', '7.1', 'needs a human')", (run_id,))
    r = world.get(f"/api/reviews/runs/{run_id}/rules-used", headers=h("u_sub"))
    assert r.status_code == 200, r.text
    _no_foreign(r.text, "rules-used")
    assert r.json()["rules_not_shown"] == 2 and r.json()["asked"] == []
    full = world.get(f"/api/reviews/runs/{run_id}/rules-used", headers=h("u_full")).json()
    assert full["rules_not_shown"] == 0 and full["asked"][0]["quote"] == "QUOTE-FROM-BOOK"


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


# ---------------------------------------------------------------- review round 2 of #2277: the run's CLOSED set of books


def _agent_run(monkeypatch, run_id: str, *, rule_book: str, reason: str, line: dict, book_rule: bool = True) -> None:
    """An invented AI-reviewer run; `book_rule`: the run asked a rule of the hidden book STD-A-001 (doc_std)."""
    from app import agent_review_schema
    from app.config import settings

    monkeypatch.setattr(settings, "agent_review_enabled", True)
    monkeypatch.setattr(agent_review_schema, "require_on", lambda: None)
    conn = connect()
    agent_review_schema.create_tables(conn)
    with conn:
        conn.execute("INSERT INTO agent_review_run (run_id, submittal_document_id, paper_kind, kind_source, started_at)"
                     " VALUES (?, 'doc_sub', 'datasheet', 'code', ?)", (run_id, now()))
        conn.execute("INSERT INTO agent_review_line (run_id, item_id, verdict_class, word, clause, rule_book, reason,"
                     " rule_tier, line_json, decided_at) VALUES (?, 'i1', 'Proven by code', 'Fail', '6.2.2', ?, ?,"
                     " 'Owner', ?, ?)", (run_id, rule_book, reason, json.dumps(line), now()))
        if book_rule:
            conn.execute("INSERT INTO agent_review_rule (run_id, rule_key, asked, rule_book, clause, quote,"
                         " standard_document_id) VALUES (?, 'k-book', 1, 'STD-A-001', '6.2.2', 'Q', 'doc_std')",
                         (run_id,))


def test_a_readable_book_is_never_hidden_for_an_unreadable_book_with_a_similar_name(world, tmp_path):
    add_document("doc_std_r", "STD-A-0012.pdf", tmp_path)
    with connect() as conn:
        conn.execute("INSERT INTO document_role_access (document_id, role_id, permission, granted_at)"
                     " VALUES ('doc_std_r', 'r_sub', 'read', ?)", (now(),))
    line = {"standard_document_id": "doc_std_r", "standard_name": "STD-A-0012.pdf", "count": 2, "table_count": 1,
            "reasons": {}, "line": "2 table values in 1 table of STD-A-0012.pdf not compared", "tables": []}
    run_id = _run({"recommended_code": "x", "reason": "checked against STD-A-0012.pdf",
                   "table_values_not_compared": [line]})
    row = world.get(f"/api/reviews/runs/{run_id}", headers=h("u_sub")).json()
    assert row["rule_books_not_readable"] == 0
    assert row["table_values_not_compared"] == [line]


def test_an_agent_line_with_no_book_name_but_a_hidden_id_shows_none_of_its_words(world, monkeypatch):
    # rule_book empty, the reason names no book: the stored line's own id decides (never a word check)
    run_id = _run()
    _agent_run(monkeypatch, run_id, rule_book="", reason="see clause 6.2.2 of the referenced standard: QUOTE-FROM-BOOK",
               line={"standard_document_id": "doc_std", "clause": "6.2.2", "clause_quote": "QUOTE-FROM-BOOK"})
    for path in ("agent/lines", "agent/lines/i1/trace"):
        r = world.get(f"/api/reviews/runs/{run_id}/{path}", headers=h("u_sub"))
        assert r.status_code == 200, (path, r.text)
        _no_foreign(r.text, path)
        assert readable_refs.TEXT_HIDDEN in r.text
        admin = world.get(f"/api/reviews/runs/{run_id}/{path}", headers=h("u_admin"))
        assert "QUOTE-FROM-BOOK" in admin.text or "6.2.2" in admin.text, path


def test_a_book_outside_the_runs_set_named_in_a_line_is_the_stated_boundary(world, monkeypatch):
    # the reviewer reads only the run's books: a name outside them comes from the readable paper and stays shown
    run_id = _run()
    _agent_run(monkeypatch, run_id, rule_book="A1", reason="the paper cites A1", line={"standard": "A1"})
    r = world.get(f"/api/reviews/runs/{run_id}/agent/lines", headers=h("u_sub"))
    assert r.status_code == 200 and "the paper cites A1" in r.text


def test_a_trace_of_a_hidden_books_line_shows_none_of_its_words(world, monkeypatch):
    run_id = _run()
    _agent_run(monkeypatch, run_id, rule_book="STD-A-001", reason="r",
               line={"standard": "STD-A-001", "clause": "6.2.2", "clause_quote": "QUOTE-FROM-BOOK", "paper_page": 1})
    r = world.get(f"/api/reviews/runs/{run_id}/agent/lines/i1/trace", headers=h("u_sub"))
    assert r.status_code == 200, r.text
    _no_foreign(r.text, "agent trace")
    full = world.get(f"/api/reviews/runs/{run_id}/agent/lines/i1/trace", headers=h("u_full")).json()
    assert full["rule_quote"] == "QUOTE-FROM-BOOK" and full["clause"] == "6.2.2"


def test_the_written_agent_crs_file_is_refused_to_a_reader_of_part_of_its_books(world, monkeypatch):
    from app import agent_review_jobs, crs_copy_words

    run_id = _run()
    _agent_run(monkeypatch, run_id, rule_book="STD-A-001", reason="r", line={"standard": "STD-A-001"})
    with connect() as conn:
        conn.execute("INSERT INTO review_applicable_standards (id, review_run_id, standard_document_id,"
                     " selection_reason, included, created_at) VALUES (?, ?, 'doc_std', 'invented', 1, ?)",
                     (str(uuid.uuid4()), run_id, now()))
    monkeypatch.setattr(crs_copy_words, "old_file_offered", lambda: True)
    folder = agent_review_jobs.run_dir(run_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "crs-internal.xlsx").write_bytes(b"PK invented")
    r = world.get(f"/api/reviews/runs/{run_id}/agent/crs?copy=internal", headers=h("u_sub"))
    assert r.status_code == 403 and "cannot open" in r.text and "doc_std" not in r.text


# ---------------------------------------------------------------- review round 3 of #2277: free text is never searched

SPELLINGS = ("STD-A-001Rev2", "STD-A-001R1", "XSTD-A-001", "STD-A-1", "STD-A-００１",
             "the standard for design pressure of pressure relief valves")  # the last: a 7+ word title


def test_free_text_of_a_run_with_a_hidden_book_is_withheld_whatever_its_spelling(world):
    outcome = _outcome()
    outcome["reason"] = "Manual review: " + "; ".join(SPELLINGS)
    outcome["details"] = "see clause 6.2.2 of the referenced standard: QUOTE-FROM-BOOK"
    outcome["requirement_split"]["note"] = "per " + SPELLINGS[0]
    run_id = _run(outcome)
    for path in ("/api/reviews/runs", f"/api/reviews/runs/{run_id}", f"/api/reviews/runs/{run_id}/summary",
                 f"/api/reviews/runs/{run_id}/trace", f"/api/reviews/runs/{run_id}/crs/preview"):
        r = world.get(path, headers=h("u_sub"))
        assert r.status_code == 200, (path, r.text)
        _no_foreign(r.text, path)
        for spelling in SPELLINGS:
            assert spelling not in r.text, (spelling, path)
    row = world.get(f"/api/reviews/runs/{run_id}", headers=h("u_sub")).json()
    assert row["rule_books_not_readable"] == 1 and row["items_not_shown"] > 0
    assert row["items_not_shown_line"] == f"{row['items_not_shown']} item(s) not shown: they rest on rule books you cannot open"
    summary = world.get(f"/api/reviews/runs/{run_id}/summary", headers=h("u_sub")).json()
    assert summary["rule_books_not_readable"] == 1 and summary["items_not_shown"] == row["items_not_shown"]


def test_the_admin_and_the_full_grant_see_the_stored_words(world):
    outcome = _outcome()
    outcome["reason"] = "Manual review: " + "; ".join(SPELLINGS)
    run_id = _run(outcome)
    for user in ("u_admin", "u_full"):
        row = world.get(f"/api/reviews/runs/{run_id}", headers=h(user)).json()
        assert row["items_not_shown"] == 0 and row["rule_books_not_readable"] == 0, user
        assert row["table_values_not_compared"] == outcome["table_values_not_compared"], user
        assert row["requirement_split"] == outcome["requirement_split"], user
