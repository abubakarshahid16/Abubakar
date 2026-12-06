"""No contractor copy of a paper the COMPANY issued, on EVERY route (behaviour reviewer of #2115, 6 Dec 2026): the one CRS file
(`GET /api/reviews/papers/{id}/crs?copy=contractor`), its builder, its issue and its issued file (`crs_one`), the one issuing and
serving path (`crs_issue.archive`, `issued_bytes`), and the completeness check. The gate reads the paper's CURRENT role, so a copy
issued before the paper counted as company-issued is refused too (owner's rule: a company paper stays internal). Invented data only."""

from __future__ import annotations

import pytest

from app import access, crs_completeness, crs_issue, crs_one, db, paper_issuer
from app.config import settings
from tests.test_b1_review_points import world_with_both
from tests.test_crs_endpoint import (
    temp_db,  # noqa: F401 - fixture (autouse: a fresh database per test)
)


@pytest.fixture(autouse=True)
def on(monkeypatch):
    monkeypatch.setattr(settings, "agent_review_enabled", True)
    monkeypatch.setattr(settings, "review_page_v2_enabled", True)
    monkeypatch.setattr(settings, "review_code_resubmit_at_kept_mandatory_not_met", 0)


def _scope():
    ids = frozenset(r[0] for r in db.connect().execute("SELECT id FROM documents"))
    return access.AccessScope(user_id=None, allowed_document_ids=ids)


def _role(doc_id: str, role: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO document_classification (document_id, suggested_by, document_role) VALUES (?,?,?)"
            " ON CONFLICT(document_id) DO UPDATE SET document_role = excluded.document_role",
            (doc_id, "test", role),
        )


def test_a_contractor_paper_keeps_its_contractor_file():
    doc, rc, _ai, client = world_with_both()
    assert (
        client.get(f"/api/reviews/papers/{doc}/crs?copy=contractor").status_code == 200
    )
    assert crs_one.issue(rc, _scope(), actor="Engineer A")[1] == crs_one.ISSUED_NAME


def test_a_company_paper_has_no_contractor_file_built_issued_or_served():
    doc, rc, _ai, client = world_with_both()
    _role(doc, "CONTRACT_DOCUMENT")
    said = paper_issuer.no_contractor_copy()
    got = client.get(f"/api/reviews/papers/{doc}/crs?copy=contractor")
    assert got.status_code == 409 and "No contractor copy" in got.text
    assert (
        client.get(f"/api/reviews/papers/{doc}/crs?copy=team").status_code == 200
    )  # the team file stays
    with pytest.raises(crs_one.NoContractorCopy, match="No contractor copy"):
        crs_one.build_contractor(doc, _scope())
    with pytest.raises(crs_issue.IssueError, match="No contractor copy"):
        crs_one.issue(rc, _scope(), actor="Engineer A")
    with pytest.raises(crs_issue.IssueError, match="No contractor copy"):
        crs_issue.archive(rc, b"invented bytes", "invented.xlsx", actor="Engineer A")
    with db.connect() as conn:
        held = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'crs_issued_copies'"
        ).fetchone()
        assert (
            held is None
            or conn.execute("SELECT COUNT(*) FROM crs_issued_copies").fetchone()[0] == 0
        )  # nothing was kept
    # the completeness check says why there is no contractor file, never "Complete"
    report = crs_completeness.checked_files(doc, _scope())["contractor"][1]
    assert report["ok"] is False and report["sentence"] == said


def test_a_copy_issued_before_the_paper_counted_as_company_issued_is_refused():
    doc, rc, _ai, client = world_with_both()
    _data, _name, rec = crs_one.issue(
        rc, _scope(), actor="Engineer A"
    )  # issued while it was a contractor's paper
    assert (
        client.get(f"/api/reviews/papers/{doc}/crs?copy=contractor").status_code == 200
    )
    _role(
        doc, "CONTRACT_DOCUMENT"
    )  # it is now known as a contract part: its CURRENT role decides
    got = client.get(f"/api/reviews/papers/{doc}/crs?copy=contractor")
    assert got.status_code == 409 and "No contractor copy" in got.text
    with pytest.raises(crs_one.NoContractorCopy):
        crs_one.issued_file(doc)
    with pytest.raises(crs_issue.IssueError, match="No contractor copy"):
        crs_issue.issued_bytes(rc, rec["id"])
    served = client.get(f"/api/reviews/runs/{rc}/crs/issued/{rec['id']}")
    assert served.status_code == 409 and "No contractor copy" in served.text


def test_the_run_gate_follows_the_paper_of_the_run():
    doc, rc, _ai, _client = world_with_both()
    with db.connect() as conn:
        assert paper_issuer.run_refusal(conn, rc) is None
        _role(doc, "SPECIFICATION")
        assert paper_issuer.run_refusal(conn, rc) == paper_issuer.no_contractor_copy()
        assert paper_issuer.run_refusal(conn, "no-such-run") is None


def test_the_contractor_preview_is_refused_and_the_team_preview_stays():
    doc, rc, _ai, client = world_with_both()
    assert (
        client.get(f"/api/reviews/runs/{rc}/crs/preview?copy=contractor").status_code
        == 200
    )
    _role(doc, "CONTRACT_DOCUMENT")
    for word in ("contractor", "issue"):
        got = client.get(f"/api/reviews/runs/{rc}/crs/preview?copy={word}")
        assert got.status_code == 409 and "No contractor copy" in got.text, word
    assert (
        client.get(f"/api/reviews/runs/{rc}/crs/preview?copy=internal").status_code
        == 200
    )


@pytest.mark.parametrize("page_v2", [True, False])
def test_issuing_is_refused_on_both_paths_of_the_issue_route(monkeypatch, page_v2):
    """`POST .../crs/issue`: the one-CRS path (page v2 on) and the older fallback path (off) both refuse a company paper."""
    monkeypatch.setattr(settings, "review_page_v2_enabled", page_v2)
    doc, rc, _ai, client = world_with_both()
    _role(doc, "CONTRACT_DOCUMENT")
    got = client.post(f"/api/reviews/runs/{rc}/crs/issue")
    assert got.status_code == 409 and "No contractor copy" in got.text
    with db.connect() as conn:
        held = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'crs_issued_copies'"
        ).fetchone()
        assert (
            held is None
            or conn.execute("SELECT COUNT(*) FROM crs_issued_copies").fetchone()[0] == 0
        )


def test_the_older_agent_file_route_refuses_the_contractor_copy(monkeypatch):
    """`GET .../agent/crs?copy=contractor` (off by the old-file switch: turned on here) answers 409 before reading any file."""
    monkeypatch.setattr(settings, "old_crs_download_enabled", True)
    doc, _rc, ai, client = world_with_both()
    assert (
        client.get(f"/api/reviews/runs/{ai}/agent/crs?copy=contractor").status_code
        != 409
    )  # a contractor's paper: no refusal
    _role(doc, "CONTRACT_DOCUMENT")
    got = client.get(f"/api/reviews/runs/{ai}/agent/crs?copy=contractor")
    assert got.status_code == 409 and "No contractor copy" in got.text
