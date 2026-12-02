"""Owner's mandatory corrective action 3 (2 Dec 2026), DUPLICATE MANAGEMENT (`duplicate_links`). Invented documents only.

Acceptance points, each a test below:
  D1 the same text in other bytes is linked: same content, "N of N pages match", the later upload is the copy;
  D2 one extra cover page is a near duplicate, "N of N+1 pages match", the larger one kept;
  D3 Rev A and Rev B of one number are a revision link, never a duplicate, with changed text AND with the same text;
     an unnumbered edit (one page changed) is not linked at all;
  D4 similar names with different content are never linked;
  D5 a part uploaded alone and its package are "part of", never a duplicate; a merged file and the part it wrote are
     the split's own record and get no link;
  D6 a different scan of the same pages (a few words read differently) is linked, with the close pages said; a scan
     where a number differs is not;
  D7 two different recorded numbers with the same text are only suggested until a person confirms;
  D8 search and evidence lists leave a copy out only when the person may read the kept one; a person who cannot read
     the kept document still sees their own copy, and is never told its name;
  D9 undo restores everything, is recorded, and the automatic check never makes the link again; confirm brings it back;
  D10 nothing is ever deleted: documents, pages, chunks, grants and names stay; the link history is append-only;
  D11 bounded and stoppable: one document per idle step, paused by an administrator, real work first, the way-back switch;
  D12 the administrator's routes: list with evidence, read-only counts, confirm and undo (audited); a document's own
      screen says "same content as ..." within access.
"""

from __future__ import annotations

import random
import sqlite3
from contextlib import nullcontext
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, search
from app import duplicate_links as D
from app.access import AccessScope
from app.config import settings

_SYL = [
    "vor",
    "tel",
    "ban",
    "kix",
    "mur",
    "sol",
    "dap",
    "ren",
    "qua",
    "fip",
    "lor",
    "zen",
]
VOCAB = [a + b + c for a in _SYL for b in _SYL for c in _SYL]


def page(seed: str, words: int = 70) -> str:
    """An invented page: words from a made-up vocabulary and a few invented numbers."""
    rng = random.Random(seed)
    body = [rng.choice(VOCAB) for _ in range(words)]
    numbers = [str(rng.randint(100, 9999)) for _ in range(4)]
    return " ".join(body[:30] + numbers[:2] + body[30:] + numbers[2:])


def pages(tag: str, n: int) -> list[str]:
    return [page(f"{tag}-{i}") for i in range(1, n + 1)]


def misread(text: str, every: int = 25) -> str:
    """The same page read by another scan: every `every`-th word slightly wrong, the numbers untouched."""
    out = []
    for i, word in enumerate(text.split()):
        out.append(word + "x" if i % every == 3 and not word.isdigit() else word)
    return " ".join(out)


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "dups.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "duplicate_links_enabled", True)
    monkeypatch.setattr(D, "STEP_PAUSE_SECONDS", 0.0)
    db.reset_connection()
    db.init_db()
    conn = db.connect()
    D.ensure(conn)
    with conn:
        conn.execute(
            "INSERT INTO roles (id, name, description, created_at) VALUES ('r1', 'piping', 'x', 'x')"
        )
    count = {"n": 0}

    def put(
        doc_id: str,
        texts: list[str],
        *,
        name: str | None = None,
        number: str | None = None,
        revision: str | None = None,
        status: str = "ready",
    ) -> str:
        count["n"] += 1
        with conn:
            conn.execute(
                "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at, indexed_at,"
                " page_count) VALUES (?, ?, ?, 1, 'x', ?, ?, ?, ?)",
                (
                    doc_id,
                    name or f"{doc_id}.pdf",
                    f"sha-{doc_id}",
                    status,
                    f"2026-12-01T00:{count['n']:02d}:00",
                    f"2026-12-01T01:{count['n']:02d}:00",
                    len(texts),
                ),
            )
            for n, t in enumerate(texts, 1):
                conn.execute(
                    "INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, ?, ?, ?, 0)",
                    (doc_id, n, t, len(t)),
                )
            conn.execute(
                "INSERT INTO document_role_access (document_id, role_id, permission, granted_at) VALUES (?, 'r1',"
                " 'read', 'x')",
                (doc_id,),
            )
            if number or revision:
                conn.execute(
                    "INSERT INTO document_classification (document_id, suggested_by, document_number, revision)"
                    " VALUES (?, 'test', ?, ?)",
                    (doc_id, number, revision),
                )
        return doc_id

    yield put
    db.reset_connection()


def run_all() -> None:
    """Every held document printed and checked, the way the idle line does it, one document per step."""
    steps = 0
    while D.backfill_one():
        steps += 1
        assert steps < 200


def links() -> list[dict]:
    return [
        dict(r)
        for r in db.connect().execute("SELECT * FROM document_links ORDER BY id")
    ]


def scope(*ids: str) -> AccessScope:
    return AccessScope(user_id="u1", allowed_document_ids=frozenset(ids))


# ------------------------------------------------------------------ D1 - D7: what is linked, and what never is


def test_d1_same_text_in_other_bytes_is_linked(lib):
    lib("orig", pages("pump", 5))
    lib("again", pages("pump", 5))
    run_all()
    (link,) = links()
    assert (link["document_id"], link["other_id"], link["relation"], link["state"]) == (
        "again",
        "orig",
        D.SAME,
        D.LINKED,
    )
    assert (
        link["pages_matched"],
        link["pages_this"],
        link["pages_other"],
        link["method"],
    ) == (5, 5, 5, D.METHOD_TEXT)
    notes = D.notes_for(["again", "orig"], scope("again", "orig"))
    assert notes["again"][0]["words"] == "Same content as orig.pdf (5 of 5 pages match)"
    assert notes["orig"][0]["words"] == "Same content as again.pdf (5 of 5 pages match)"


def test_d2_one_extra_cover_page_is_a_near_duplicate(lib):
    lib("plain", pages("valve", 5))
    lib("covered", [page("a cover sheet"), *pages("valve", 5)])
    run_all()
    (link,) = links()
    assert (link["relation"], link["state"], link["document_id"], link["other_id"]) == (
        D.NEAR,
        D.LINKED,
        "plain",
        "covered",
    )
    assert D.notes_for(["plain"], scope("plain", "covered"))["plain"][0]["words"] == (
        "Same content as covered.pdf (5 of 6 pages match)"
    )


def test_d3_two_revisions_of_one_number_are_never_duplicates(lib):
    rev_a = pages("spec", 6)
    rev_b = [*rev_a[:5], page("spec-6 changed")]
    lib("a", rev_a, number="INV-0001-SP-001", revision="A")
    lib("b", rev_b, number="INV-0001-SP-001", revision="B")
    lib(
        "c", list(rev_b), number="INV 0001 SP 001", revision="C"
    )  # the same text as Rev B, another revision
    run_all()
    got = {
        (link["document_id"], link["other_id"]): link["relation"] for link in links()
    }
    assert got == {
        ("a", "b"): D.REVISION,
        ("a", "c"): D.REVISION,
        ("b", "c"): D.REVISION,
    }
    assert D.searchable({"a", "b", "c"}) == {"a", "b", "c"}
    assert (
        D.notes_for(["a"], scope("a", "b"))["a"][0]["words"]
        == "Earlier revision of b.pdf"
    )
    assert (
        D.notes_for(["b"], scope("a", "b"))["b"][0]["words"]
        == "Later revision of a.pdf"
    )


def test_d3_an_unnumbered_edit_of_one_page_is_not_linked(lib):
    first = pages("procedure", 6)
    words = first[5].split()
    words[30] = "1234"  # one value changed on the last page
    lib("one", first)
    lib("two", [*first[:5], " ".join(words)])
    run_all()
    assert links() == []


def test_d4_similar_names_with_different_content_are_never_linked(lib):
    lib("x1", pages("pump sheet", 4), name="INV-PUMP-DS-001.pdf")
    lib("x2", pages("compressor sheet", 4), name="INV-PUMP-DS-001 (1).pdf")
    lib("x3", pages("exchanger sheet", 4), name="INV-PUMP-DS-001.pdf.docx")
    run_all()
    assert links() == []


def test_d5_a_part_uploaded_alone_is_part_of_its_package_never_a_duplicate(lib):
    package = pages("letter", 2) + pages("datasheet", 3) + pages("calculation", 5)
    lib("package", package)
    lib("alone", pages("datasheet", 3))
    run_all()
    (link,) = links()
    assert (link["document_id"], link["other_id"], link["relation"]) == (
        "alone",
        "package",
        D.PART,
    )
    assert D.searchable({"alone", "package"}) == {
        "alone",
        "package",
    }  # containment hides nothing
    notes = D.notes_for(["alone", "package"], scope("alone", "package"))
    assert (
        notes["alone"][0]["words"]
        == "Part of package.pdf (its 3 pages with words are inside it)"
    )
    assert notes["package"][0]["words"] == "Holds alone.pdf (3 pages with words)"


def test_d5_a_merged_file_and_the_part_it_wrote_get_no_link(lib):
    lib("merged", pages("bundle", 4) + pages("form", 3))
    lib("child", pages("form", 3))
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, state, child_id)"
            " VALUES ('merged', 2, 5, 7, 'outline', 'form', 'written', 'child')"
        )
    run_all()
    assert links() == []


def test_d6_a_different_scan_of_the_same_pages_is_linked_and_said(lib):
    original = pages("scan", 4)
    lib("digital", original)
    lib("rescan", [misread(t) for t in original])
    run_all()
    (link,) = links()
    assert (link["relation"], link["pages_matched"], link["pages_close"]) == (
        D.SAME,
        4,
        4,
    )
    assert D.notes_for(["rescan"], scope("rescan", "digital"))["rescan"][0][
        "words"
    ] == (
        "Same content as digital.pdf (4 of 4 pages match; 4 read as a different scan of the same page)"
    )


def test_d6_a_scan_where_a_number_differs_is_not_linked(lib):
    original = pages("scan two", 3)
    changed = [misread(t) for t in original]
    words = changed[1].split()
    words[30] = "77777"  # one value changed: a revision, never a duplicate
    changed[1] = " ".join(words)
    lib("p", original)
    lib("q", changed)
    run_all()
    assert links() == []


def test_d7_two_recorded_numbers_with_the_same_text_are_only_suggested(lib):
    lib("n1", pages("form", 3), number="INV-0001-DS-001")
    lib("n2", pages("form", 3), number="INV-0001-DS-099")
    run_all()
    (link,) = links()
    assert (link["relation"], link["state"]) == (D.SAME, D.SUGGESTED)
    assert D.searchable({"n1", "n2"}) == {"n1", "n2"}
    assert D.notes_for(["n1"], scope("n1", "n2")) == {}


# ------------------------------------------------------------------ D8: access (rule 5)


def test_d8_a_copy_is_left_out_of_search_only_when_the_kept_one_is_readable(lib):
    lib("kept", pages("standard", 4))
    lib("copy", pages("standard", 4))
    lib("other", pages("something else", 4))
    run_all()
    assert D.searchable({"kept", "copy", "other"}) == {"kept", "other"}
    # a person who cannot read the kept document still sees their own copy, and is never told the kept one's name
    assert D.searchable({"copy", "other"}) == {"copy", "other"}
    assert D.notes_for(["copy"], scope("copy", "other")) == {}
    assert D.searchable({"copy"}) == {"copy"}


def test_d8_a_chain_of_copies_always_leaves_one_shown(lib):
    assert D.hidden_among([("a", "b"), ("b", "c")], frozenset({"a", "b", "c"})) == {
        "a",
        "b",
    }
    assert (
        D.hidden_among([("a", "b"), ("b", "c")], frozenset({"a", "c"})) == frozenset()
    )
    # a loop is never made, and never trusted either: nothing of it is hidden
    assert (
        D.hidden_among([("a", "b"), ("b", "a")], frozenset({"a", "b"})) == frozenset()
    )


def test_d8_the_search_narrows_only_when_asked_and_never_widens(lib, monkeypatch):
    lib("kept", pages("standard", 4))
    lib("copy", pages("standard", 4))
    run_all()
    seen = []
    monkeypatch.setattr(search, "SEARCH_CACHE_SECONDS", 0)
    monkeypatch.setattr(
        search,
        "_search",
        lambda *a, **kw: seen.append(kw["allowed_document_ids"]) or {"hits": []},
    )
    search.search(
        "q", allowed_document_ids=frozenset({"kept", "copy"}), hide_duplicates=True
    )
    search.search(
        "q", allowed_document_ids=frozenset({"kept", "copy"})
    )  # the AI reviewer's own search: unchanged
    search.search(
        "q",
        document_id="copy",
        allowed_document_ids=frozenset({"kept", "copy"}),
        hide_duplicates=True,
    )
    search.search("q", allowed_document_ids=frozenset({"copy"}), hide_duplicates=True)
    assert seen == [
        frozenset({"kept"}),
        frozenset({"kept", "copy"}),
        frozenset({"kept", "copy"}),
        frozenset({"copy"}),
    ]


# ------------------------------------------------------------------ D9, D10: undo, nothing deleted


def _counts() -> dict:
    conn = db.connect()
    return {
        t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        for t in (
            "documents",
            "pages",
            "chunks",
            "document_role_access",
            "document_classification",
        )
    }


def test_d9_undo_restores_everything_and_is_never_redone(lib):
    lib("kept", pages("contract", 3))
    lib("copy", pages("contract", 3))
    before = _counts()
    run_all()
    (link,) = links()
    assert D.searchable({"kept", "copy"}) == {"kept"}
    out = D.decide(db.connect(), link["id"], "undo", None)
    assert out == {"id": link["id"], "state": D.UNDONE, "changed": True}
    assert D.searchable({"kept", "copy"}) == {"kept", "copy"}
    assert D.notes_for(["copy", "kept"], scope("kept", "copy")) == {}
    D.recheck_all(db.connect())
    run_all()
    assert [link["state"] for link in links()] == [
        D.UNDONE
    ]  # the automatic check never makes it again
    assert D.decide(db.connect(), link["id"], "confirm", "u1")["state"] == D.CONFIRMED
    assert D.searchable({"kept", "copy"}) == {"kept"}
    actions = [
        r["action"]
        for r in db.connect().execute(
            "SELECT action FROM document_link_events ORDER BY id"
        )
    ]
    assert actions == ["found", "undone", "confirmed"]
    assert _counts() == before


def test_d10_nothing_is_ever_deleted_and_the_history_is_append_only(lib):
    lib("kept", pages("drawing", 3), name="INV-DRAWING.pdf")
    lib("copy", pages("drawing", 3))
    before = _counts()
    run_all()
    D.decide(db.connect(), links()[0]["id"], "undo", None)
    assert _counts() == before
    conn = db.connect()
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("DELETE FROM document_link_events")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("UPDATE document_link_events SET state = 'x'")
    source = Path(D.__file__).read_text(encoding="utf-8")
    deletes = [
        line.strip()
        for line in source.splitlines()
        if "DELETE FROM" in line and "document_page" not in line
    ]
    assert all(
        "document_link_events is append-only" in line or "BEFORE DELETE" in line
        for line in deletes
    ), deletes


def test_d10_a_re_read_document_is_printed_again_and_a_link_no_longer_found_is_withdrawn(
    lib,
):
    lib("kept", pages("sheet", 3))
    lib("copy", pages("sheet", 3))
    run_all()
    with db.connect() as conn:
        conn.execute(
            "UPDATE pages SET text = ? WHERE document_id = 'copy' AND page_no = 2",
            (page("sheet new"),),
        )
        conn.execute(
            "UPDATE documents SET indexed_at = '2026-12-02T00:00:00' WHERE id = 'copy'"
        )
    run_all()
    (link,) = links()
    assert link["state"] == D.WITHDRAWN
    assert D.searchable({"kept", "copy"}) == {"kept", "copy"}


# ------------------------------------------------------------------ D11: bounded, stoppable, switched


def test_d11_one_document_per_idle_step_and_paused_by_an_administrator(lib):
    lib("a1", pages("one", 2))
    lib("a2", pages("one", 2))
    D.set_paused(db.connect(), True, "u1")
    assert D.backfill_one() is False
    D.on_indexed("a1")  # a paused check leaves a new upload to the idle line
    assert D.progress(db.connect())["to_fingerprint"] == 2
    D.set_paused(db.connect(), False, "u1")
    assert D.backfill_one() is True
    assert D.progress(db.connect())["to_fingerprint"] == 1
    run_all()
    assert D.progress(db.connect()) | {"documents": 2} == {
        "documents": 2,
        "to_fingerprint": 0,
        "to_check": 0,
        "paused": False,
        "switched_on": True,
    }


def test_d11_real_work_goes_first(lib):
    lib("a1", pages("one", 2))
    lib("busy", pages("two", 2), status="queued")
    assert D.backfill_one() is False


def test_d11_a_new_upload_is_checked_after_indexing(lib):
    lib("held", pages("held", 3))
    run_all()
    lib("new", pages("held", 3))
    D.on_indexed("new")
    assert [(link["document_id"], link["relation"]) for link in links()] == [
        ("new", D.SAME)
    ]


def test_d11_the_way_back_switch_turns_everything_off(lib, monkeypatch):
    lib("kept", pages("off", 3))
    lib("copy", pages("off", 3))
    run_all()
    monkeypatch.setattr(settings, "duplicate_links_enabled", False)
    assert D.searchable({"kept", "copy"}) == {"kept", "copy"}
    assert D.notes_for(["copy"], scope("kept", "copy")) == {}
    assert D.backfill_one() is False
    assert len(links()) == 1  # the record stays


# ------------------------------------------------------------------ D12: routes and screens


def test_d12_the_administrators_routes(lib):
    from app.main import app

    lib("kept", pages("route", 3))
    lib("copy", pages("route", 3))
    lib("rev1", pages("route rev", 2), number="INV-9", revision="1")
    lib("rev2", pages("route rev two", 2), number="INV-9", revision="2")
    run_all()
    with nullcontext(TestClient(app)) as client:
        count = client.get("/api/admin/duplicates/count").json()
        assert (
            count["links"][D.SAME][D.LINKED] == 1
            and count["links"][D.REVISION][D.LINKED] == 1
        )
        assert count["progress"]["to_check"] == 0
        listed = client.get("/api/admin/duplicates", params={"relation": D.SAME}).json()
        assert listed["total"] == 1
        row = listed["links"][0]
        assert (
            row["document"]["name"] == "copy.pdf" and row["other"]["name"] == "kept.pdf"
        )
        assert row["words"] == "Same content as kept.pdf (3 of 3 pages match)"
        assert (
            client.post(f"/api/admin/duplicates/{row['id']}/undo").json()["state"]
            == D.UNDONE
        )
        assert (
            client.post(f"/api/admin/duplicates/{row['id']}/confirm").json()["state"]
            == D.CONFIRMED
        )
        assert client.post("/api/admin/duplicates/999/undo").status_code == 404
        assert (
            client.post("/api/admin/duplicates/scan", json={"paused": True}).json()[
                "progress"
            ]["paused"]
            is True
        )
        doc = client.get("/api/documents/copy").json()
        assert doc["linked_documents"] == [
            {
                "link_id": row["id"],
                "relation": D.SAME,
                "document_id": "kept",
                "words": "Same content as kept.pdf (3 of 3 pages match)",
            }
        ]
        listed_docs = {d["id"]: d for d in client.get("/api/documents").json()}
        assert (
            listed_docs["rev1"]["linked_documents"][0]["words"]
            == "Earlier revision of rev2.pdf"
        )
    audit = [
        r["action"]
        for r in db.connect().execute(
            "SELECT action FROM audit_events WHERE action LIKE 'duplicate%'"
        )
    ]
    assert audit == [
        "duplicate_link_undone",
        "duplicate_link_confirmed",
        "duplicate_scan_paused",
    ]


def test_d13_the_count_script_reads_a_copy_and_writes_nothing_to_it(
    lib, tmp_path, capsys
):
    import hashlib
    import importlib.util

    lib("kept", pages("copy count", 3))
    lib("copy", pages("copy count", 3))
    lib("part", pages("copy count", 3)[:2])
    db.reset_connection()
    path = Path(settings.db_path)
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    script = Path(__file__).resolve().parents[2] / "scripts" / "duplicate_count.py"
    spec = importlib.util.spec_from_file_location("duplicate_count", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main(["--db", str(path)]) == 0
    out = capsys.readouterr().out
    assert "same_content: linked 1" in out and "part_of: linked 2" in out
    assert (
        ".pdf" not in out and "sha-" not in out
    )  # counts only, never a name or a file
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert (
        db.connect().execute("SELECT COUNT(*) FROM document_links").fetchone()[0] == 0
    )
    assert D.ensure.__name__ == "ensure" and D._cleared.__name__ == "_cleared"  # the module is put back as it was
