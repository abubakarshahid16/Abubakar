"""A comparison question may name a document by the name a person gave it (WP011), within the caller's access only. Invented values."""

import pytest

from app import chat_comparison, db, document_names, understanding
from app.config import settings

NOW = "2026-12-02T00:00:00Z"


@pytest.fixture(autouse=True)
def private_database(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "cmp.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    db.reset_connection()
    db.init_db()
    with db.connect() as conn:
        for doc_id, name in (("a", "ZQ-111.pdf"), ("b", "ZQ-222.pdf"), ("c", "ZQ-333.pdf")):
            conn.execute(
                "INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at) VALUES (?,?,?,1,?, 'ready',1,?)",
                (doc_id, name, f"sha-{doc_id}", name, NOW))
    document_names.rename("b", "KT-900.pdf", None)
    document_names.rename("c", "MV-700.pdf", None)
    yield
    db.reset_connection()


def _readable(*ids):
    return understanding.document_names(frozenset(ids))


def test_a_renamed_paper_named_by_its_new_name_is_a_side_of_the_comparison():
    sides, missing = chat_comparison.resolve_sides("compare ZQ-111 and KT-900 on design pressure", _readable("a", "b", "c"))
    assert {ids for _, ids in sides} == {frozenset({"a"}), frozenset({"b"})} and missing == []
    assert len(chat_comparison.matched_sides("compare ZQ-111 and KT-900", _readable("a", "b"))) == 2


def test_the_automatic_name_still_matches():
    sides, _ = chat_comparison.resolve_sides("compare ZQ-111 and ZQ-222", _readable("a", "b"))
    assert {ids for _, ids in sides} == {frozenset({"a"}), frozenset({"b"})}


def test_a_paper_the_caller_may_not_read_is_never_matched_by_either_name():
    readable = _readable("a", "b")  # c is not readable: its two names must match nothing
    for question in ("compare ZQ-111 and MV-700", "compare ZQ-111 and ZQ-333"):
        sides, _ = chat_comparison.resolve_sides(question, readable)
        assert all("c" not in ids for _, ids in sides)
        assert len(chat_comparison.matched_sides(question, readable)) == 1
