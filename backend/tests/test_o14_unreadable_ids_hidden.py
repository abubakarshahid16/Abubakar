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


def _run() -> str:
    run_id = str(uuid.uuid4())
    with connect() as conn:
        conn.execute(
            "INSERT INTO review_runs (id, submittal_document_id, status, outcome_json, created_at, updated_at)"
            " VALUES (?, 'doc_sub', 'completed', ?, ?, ?)",
            (run_id, json.dumps(_outcome()), now(), now()),
        )
    return run_id


def _no_foreign(text: str, where: str) -> None:
    for secret in ("doc_std", "STD-A-001", "6.2.2"):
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
        assert (
            line["standard_name"] == readable_refs.BOOK_HIDDEN and line["tables"] == []
        )
        assert readable_refs.BOOK_HIDDEN in line["line"]
        [book] = row["requirements_not_applied"][0]["standards"]
        assert (
            book["count"] == 3
            and book["clauses"] == []
            and book["standard_document_id"] is None
        )
        by = row["requirement_split"]["clause_checks"]["by_standard"]
        assert by == {
            readable_refs.HIDDEN_KEY: {
                "sentences": 9,
                "asked": 5,
                "books": 1,
                "label": "1 rule book you cannot open",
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
