"""What the page expects from the contractor comes from the contract papers only, at each reading, and is written nowhere. Invented papers."""
from __future__ import annotations

import pytest

from app import db, deliverables

ASKS = "Contractor shall submit a crane lifting plan within ten days after the award."


@pytest.fixture
def papers(tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "data_dir", tmp_path); monkeypatch.setattr(settings, "db_path", tmp_path / "infer.sqlite")
    db.reset_connection(); db.init_db(); deliverables.ensure_schema()

    def add(name: str, text: str, *, role: str | None = "CONTRACT_DOCUMENT", section: str | None = "1.2", replaced_by: str | None = None):
        with db.connect() as conn:
            conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,'x','ready','2026-01-01')",
                         (name, f"{name}.pdf", name))
            conn.execute("INSERT INTO document_classification(document_id,document_role,title,superseded_by,suggested_by) VALUES (?,?,?,?,'user')",
                         (name, role, f"Paper {name}", replaced_by))
            conn.execute("INSERT INTO chunks(id,document_id,filename,ordinal,page_start,page_end,section,kind,token_count,content_hash,text,retrievable)"
                         " VALUES (?,?,'f',0,4,4,?,'prose',10,'h',?,1)", (f"c-{name}", name, section, text))

    yield add
    db.reset_connection()


def test_a_contract_paper_says_what_is_owed_where_and_by_when(papers):
    papers("a", ASKS)
    before = list(db.connect().iterdump())
    (row,) = deliverables.expected_missing()
    assert (row["title"], row["deliverable_type"], row["wbs_code"], row["by_when"], row["asks"]) == (
        "Crane lifting plan", "plan", "1.2", "within ten days after the award", ASKS)
    assert (row["source_document_id"], row["source_name"], row["source_title"], row["source_page"]) == ("a", "a.pdf", "Paper a", 4)
    assert (row["origin"], row["state"]) == ("inferred", "missing")
    assert deliverables.expected_missing() == [row] and list(db.connect().iterdump()) == before


def test_no_other_paper_and_no_replaced_one_asks_for_anything(papers):
    papers("standard", ASKS, role="COMPANY_STANDARD")
    papers("submittal", ASKS, role="CONTRACTOR_SUBMITTAL")
    papers("unknown", ASKS, role=None)
    papers("old", ASKS, replaced_by="new")
    assert deliverables.expected_missing() == []


def test_a_row_an_earlier_version_stored_is_kept_and_not_shown(papers):
    with db.connect() as conn:
        conn.execute("INSERT INTO deliverable_expectations(id,wbs_code,deliverable_type,title,required,inferred,created_at)"
                     " VALUES ('x','9.9','report','Inferred report requirement',1,1,'2026')")
    assert deliverables.expected_missing() == []
    assert db.connect().execute("SELECT COUNT(*) FROM deliverable_expectations").fetchone()[0] == 1


def test_the_same_sentence_in_two_papers_is_one_demand_and_a_paper_not_readable_shows_nothing(papers):
    papers("a", ASKS)
    papers("b", ASKS)
    papers("c", "Contractor shall submit a fence report.", section=None)
    assert [(r["source_document_id"], r["wbs_code"]) for r in deliverables.expected_missing()] == [("a", "1.2"), ("c", "page 4")]
    assert [r["source_document_id"] for r in deliverables.expected_missing(allowed_document_ids=frozenset({"b"}))] == ["b"]
    assert deliverables.expected_missing(allowed_document_ids=frozenset()) == []


def test_once_on_the_list_it_is_not_missing_and_only_its_readers_see_that(papers):
    papers("a", ASKS)
    papers("b", ASKS)
    deliverables.create({"wbs_code": "1.2", "title": "Crane lifting plan", "deliverable_type": "plan", "document_id": "a"}, created_by=None)
    assert deliverables.expected_missing()[0]["state"] == "registered"
    assert deliverables.expected_missing(allowed_document_ids=frozenset({"b"}))[0]["state"] == "missing"
