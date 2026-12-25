"""New contract papers, prices and letters start closed to the teams (owner, 25 Dec 2026)."""

from __future__ import annotations

import pytest

from app import access, admin, admin_only_papers, db
from app.config import settings
from tests.test_admin import grant_row, make_document, make_user, temp_storage, world  # noqa: F401

NEW, OLD = "2026-12-26T08:00:00+00:00", "2026-12-20T08:00:00+00:00"


def _paper(
    doc: str,
    name: str,
    *,
    kind: str | None = None,
    role: str | None = None,
    came: str = NEW,
) -> str:
    make_document(doc, name)
    conn = db.connect()
    with conn:
        conn.execute("UPDATE documents SET uploaded_at = ? WHERE id = ?", (came, doc))
        conn.execute(
            "INSERT OR REPLACE INTO document_classification (document_id, document_role, register_kind, suggested_by) VALUES (?, ?, ?, 'test')",
            (doc, role, kind),
        )
    grant_row(doc, "Mechanical")
    grant_row(doc, "admin")
    return doc


def _open(user: str, doc: str) -> bool:
    return access.scope_for_user(user).may_read(doc)


@pytest.mark.parametrize(
    ("name", "kind", "role", "closed"),
    [
        ("Schedule C - Contract Price - Rev 07.pdf", None, "CONTRACT_DOCUMENT", True),
        ("Example Letter 0001.pdf", "letter", None, True),
        ("Example inquiry 0001.pdf", "iq", None, True),
        ("Example query 0001.pdf", "tq", None, False),
        ("123456A-9999-PDS-9999-0001_00.pdf", "contract", "CONTRACT_DOCUMENT", False),
        ("Example standard.pdf", "standard", "COMPANY_STANDARD", False),
    ],
)
def test_only_contract_papers_and_letters_start_closed(world, name, kind, role, closed):  # noqa: F811
    doc = _paper("doc_new", name, kind=kind, role=role)
    admin_only_papers.on_indexed(doc)
    assert _open(world["plain"], doc) is not closed
    assert _open(world["admin"], doc)


def test_a_paper_that_was_here_before_is_not_touched(world):  # noqa: F811
    doc = _paper("doc_old", "Example Letter 0002.pdf", kind="letter", came=OLD)
    admin_only_papers.on_indexed(doc)
    assert _open(world["plain"], doc)


def test_a_paper_the_administrator_opened_stays_open_when_it_is_read_again(world):  # noqa: F811
    doc = _paper("doc_new", "Example Letter 0003.pdf", kind="letter")
    admin_only_papers.on_indexed(doc)
    assert not _open(world["plain"], doc)
    admin.grant(
        admin.GrantRequest(document_id=doc, discipline="Mechanical"),
        {"id": world["admin"], "email": "boss@example.com"},
    )
    admin_only_papers.on_indexed(doc)
    assert _open(world["plain"], doc)


def test_a_letter_inside_a_merged_file_closes_the_file_too(world):  # noqa: F811
    whole = _paper("doc_whole", "merged.pdf")
    letter, query = (
        _paper("doc_letter", "Example Letter 0004.pdf", kind="letter"),
        _paper("doc_query", "Example query.pdf", kind="tq"),
    )
    conn = db.connect()
    columns = {
        r["name"]: r for r in conn.execute("PRAGMA table_info(merged_pdf_parts)")
    }
    for n, child in enumerate((letter, query)):
        row = {"parent_id": whole, "child_id": child, "state": "written"}
        for name, c in columns.items():
            if c["notnull"] and c["dflt_value"] is None and name not in row:
                row[name] = n + 1 if "INT" in c["type"] else f"x{n}"
        with conn:
            conn.execute(
                f"INSERT INTO merged_pdf_parts ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                list(row.values()),
            )
    admin_only_papers.on_indexed(letter)
    assert not any(_open(world["plain"], d) for d in (whole, letter, query))
    assert all(_open(world["admin"], d) for d in (whole, letter, query))


def test_the_switch_turns_it_off_and_a_failure_never_stops_the_reading(
    world, monkeypatch, caplog
):  # noqa: F811
    doc = _paper("doc_new", "Example Letter 0005.pdf", kind="letter")
    monkeypatch.setattr(settings, "contract_papers_admin_only", False)
    admin_only_papers.on_indexed(doc)
    assert _open(world["plain"], doc)
    monkeypatch.setattr(settings, "contract_papers_admin_only", True)
    monkeypatch.setattr(admin_only_papers, "_wants_admin", lambda *_: 1 / 0)
    admin_only_papers.on_indexed(doc)
    assert "could not be closed" in caplog.text


def test_the_reading_line_calls_it(monkeypatch):
    from app import ingest

    seen = []
    monkeypatch.setattr(admin_only_papers, "on_indexed", seen.append)
    ingest._close_new_contract_paper("doc_x")
    assert seen == ["doc_x"]
