"""WP008, review A of #2051: what may split by itself, what a split may adopt, and what a duplicate is.

Every PDF is invented by PyMuPDF here (the helpers of `test_wp008_merged_split`): no client text or numbers.
"""

from __future__ import annotations

import io
from contextlib import nullcontext

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import (
    access,
    classification,
    db,
    merged_detect,
    merged_split,
    merged_view,
    states,
    upload,
)
from app.config import settings
from app.ingest import IngestionWorker
from tests.test_wp008_merged_split import (
    _doc,
    _numbered,
    _parts,
    _pdf,
    _readers,
    _role,
    _three_files,
    _upload,
)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    yield tmp_path
    db.reset_connection()


# ------------------------------------------------------------------------------------------------ the probes


def _marks(spec):
    return [[m] if m else [] for m in spec]


def _sheets(per_tag: int, tags: int) -> list[list[tuple[int, int]]]:
    return [
        merged_detect.footer_marks(f"Sheet {n} of {per_tag}")
        for _ in range(tags)
        for n in range(1, per_tag + 1)
    ]


def test_sheet_numbering_is_never_a_signal():
    """One datasheet for four tags ("Sheet 1 of 2" each) and a drawing set ("SHEET 1 OF 1" each) stay single."""
    assert not merged_detect.plan([], _sheets(2, 4)).merged
    assert not merged_detect.plan(
        [], [merged_detect.footer_marks("SHEET 1 OF 1")] * 6
    ).merged


@pytest.mark.parametrize(
    "spec",
    [
        # a standard whose two appendices restart "Page n of m"
        [
            *((n, 20) for n in range(1, 21)),
            *((n, 4) for n in range(1, 5)),
            *((n, 3) for n in range(1, 4)),
        ],
        # a contract with three exhibits
        [*((n, 10) for n in range(1, 11)), *[(n, 2) for n in range(1, 3)] * 3],
        # a calculation with a "Page 1 of 1" cover, a body and an annex
        [(1, 1), *((n, 8) for n in range(1, 9)), *((n, 2) for n in range(1, 3))],
    ],
)
def test_footer_restarts_are_never_split_by_themselves(spec):
    plan = merged_detect.plan([], _marks(spec))
    assert not plan.automatic  # at most an offer a person may accept


def test_file_name_bookmarks_after_a_body_are_only_an_offer():
    """A spec whose body has chapter bookmarks and two attachment bookmarks after it: never split by itself."""
    toc = [
        [1, "1 Scope", 1],
        [1, "2 Design", 3],
        [1, "attachment-a.pdf", 8],
        [1, "attachment-b.pdf", 10],
    ]
    plan = merged_detect.plan(toc, [[] for _ in range(12)])
    assert not plan.automatic
    toc = [[1, "attachment-a.pdf", 3], [1, "attachment-b.pdf", 5]]  # not from page 1
    assert not merged_detect.plan(toc, [[] for _ in range(6)]).automatic


# ------------------------------------------------------------------------------------------------ never adopt


def _bytes_of_part(data: bytes, first: int, last: int, tmp) -> bytes:
    """The exact bytes the split writes for pages first..last (the same copy code)."""
    out = tmp / "part.pdf"
    with pymupdf.open(stream=data) as pdf:
        merged_split._copy_pages(pdf, first, last, out, lambda: None)
    return out.read_bytes()


def _role_of(doc_id: str):
    row = (
        db.connect()
        .execute(
            "SELECT document_role FROM document_classification WHERE document_id = ?",
            (doc_id,),
        )
        .fetchone()
    )
    return row["document_role"] if row else None


def test_a_file_already_held_is_never_adopted_given_a_grant_or_a_role(
    home, monkeypatch
):
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    alpha, beta = _role("Discipline Alpha"), _role("Discipline Beta")
    data, _toc = _three_files()
    held = _upload(_bytes_of_part(data, 3, 5, home), "held-already.pdf")
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO document_role_access (document_id, role_id, permission, granted_at) VALUES (?, ?, 'read', 'x')",
            (held, beta),
        )
    parent = _upload(data, "bundle.pdf")
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO document_role_access (document_id, role_id, permission, granted_at) VALUES (?, ?, 'read', 'x')",
            (parent, alpha),
        )
    classification.set_role(parent, "CONTRACT_DOCUMENT")
    IngestionWorker().process(parent)
    part = _parts(parent)[1]
    assert (
        part["state"] == "duplicate"
        and part["child_id"] is None
        and part["held_other_access"] == 1
    )
    assert _readers(held) == {beta}  # never widened
    assert _role_of(held) is None  # never given the parent's role
    gamma = _role("Discipline Gamma")
    with (
        db.connect() as conn
    ):  # a later grant on the parent never reaches the held twin either
        conn.execute(
            "INSERT INTO document_role_access (document_id, role_id, permission, granted_at) VALUES (?, ?, 'read', 'x')",
            (parent, gamma),
        )
    assert _readers(held) == {beta}
    assert (
        merged_view.fields_for([parent], access.unrestricted_scope())[parent]["split"][
            "parts_held_other_access"
        ]
        == 1
    )


def test_a_twin_that_arrives_during_the_ingest_is_never_adopted(home, monkeypatch):
    data, _toc = _three_files()
    parent = _upload(data, "bundle.pdf")
    twin = _upload(_bytes_of_part(data, 3, 5, home), "someone-else.pdf")
    # the check before the ingest misses it: the ingest itself finds the twin
    monkeypatch.setattr(merged_split, "_held_copy", lambda sha: None)
    classification.set_role(parent, "CONTRACT_DOCUMENT")
    IngestionWorker().process(parent)
    part = _parts(parent)[1]
    assert (
        part["state"] == "duplicate"
        and part["child_id"] is None
        and part["duplicate_of"] == twin
    )
    assert _role_of(twin) is None


# ------------------------------------------------------------------------------------------------ duplicates


def test_a_part_with_one_changed_page_is_read_in_as_a_possible_revision(home):
    """Nine of ten pages the same, one value changed: a real revision, read in (a 90% rule called it held)."""
    held_pages = _numbered("held", 10)
    held = _upload(_pdf(held_pages), "held-original.pdf")
    IngestionWorker().process(held)
    changed = [*held_pages[:9], {**held_pages[9], "seed": "held-10-revised"}]
    pages = [*_numbered("new-a", 2), *changed]
    parent = _upload(
        _pdf(pages, [[1, "new-a.pdf", 1], [1, "revised.pdf", 3]]), "bundle.pdf"
    )
    IngestionWorker().process(parent)
    part = _parts(parent)[1]
    assert part["state"] == "written" and part["child_id"] is not None  # read in
    assert part["revision_of"] == held
    assert part["duplicate_note"].endswith("this may be a new revision of it")


def test_a_repeat_of_a_part_already_held_points_at_the_held_document(home):
    """Part 1 is held in the same bytes (not yet read, so no words to compare); part 3 repeats part 1 by words.
    Part 3 must point at the held document, never at nothing."""
    once = _numbered("repeat", 2)
    pages = [*once, *_numbered("other", 2), *({**p, "reverse": True} for p in once)]
    data = _pdf(pages, [[1, "first.pdf", 1], [1, "middle.pdf", 3], [1, "again.pdf", 5]])
    held = _upload(
        _bytes_of_part(data, 1, 2, home), "held.pdf"
    )  # stored, not read: no page text yet
    parent = _upload(data, "bundle.pdf")
    IngestionWorker().process(parent)
    parts = _parts(parent)
    assert parts[0]["state"] == "duplicate" and parts[0]["duplicate_of"] == held
    assert parts[2]["state"] == "duplicate" and parts[2]["duplicate_of"] == held


# ------------------------------------------------------------------------------------------------ guards


def test_deleting_the_merged_file_mid_split_stops_cleanly(home, monkeypatch):
    alpha = _role("Discipline Alpha")
    data, _toc = _three_files()
    parent = _upload(data, "bundle.pdf")
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO document_role_access (document_id, role_id, permission, granted_at) VALUES (?, ?, 'read', 'x')",
            (parent, alpha),
        )
    real_copy = merged_split._copy_pages
    copies = {"n": 0}

    def delete_during_the_second_copy(pdf, first, last, out, beat):
        copies["n"] += 1
        real_copy(pdf, first, last, out, beat)
        if copies["n"] == 2:
            with db.connect() as conn:
                conn.execute("DELETE FROM documents WHERE id = ?", (parent,))

    monkeypatch.setattr(merged_split, "_copy_pages", delete_during_the_second_copy)
    got = merged_split.run(parent)
    assert got["merged"] and not got["finished"]
    others = [r[0] for r in db.connect().execute("SELECT id FROM documents")]
    assert len(others) == 1  # the first part only: no second document left unlinked
    assert _readers(others[0]) == {alpha}  # and it keeps its grants
    leftovers = [
        p.name for p in settings.upload_dir.iterdir() if p.name.startswith(".split-")
    ]
    assert leftovers == []


def test_the_worker_beats_while_it_compares_and_while_it_copies_a_large_part(
    home, monkeypatch
):
    monkeypatch.setattr(merged_split, "COPY_BATCH", 1)
    data, _toc = _three_files()
    parent = _upload(data, "bundle.pdf")
    beats = {"n": 0}

    def beat():
        beats["n"] += 1

    merged_split.run(parent, beat=beat)
    # scan (1 batch) + the library comparison (at least 1) + one per copied page (6) + one per part (3)
    assert beats["n"] >= 1 + 1 + 6 + 3


def test_the_library_comparison_asks_for_grants_in_one_query(home):
    from app import merged_dedupe

    conn = db.connect()
    with conn:
        for n in range(30):
            conn.execute(
                "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at, page_count)"
                " VALUES (?, ?, ?, 1, 'x.pdf', 'ready', 'x', 3)",
                (f"held{n}", f"held{n}.pdf", f"{n:02d}".ljust(64, "0")),
            )
    asked: list[str] = []
    conn.set_trace_callback(
        lambda sql: asked.append(sql) if "document_role_access" in sql else None
    )
    try:
        merged_dedupe.held_index(conn, "parent", {3})
    finally:
        conn.set_trace_callback(None)
    assert len(asked) == 1


def test_a_split_file_attached_to_a_technical_query_is_read_through_its_parts(home):
    from app import technical_query_material

    data, _toc = _three_files()
    parent = _upload(data, "bundle.pdf")
    IngestionWorker().process(parent)
    for part in _parts(parent):
        IngestionWorker().process(part["child_id"])
    pages = merged_view.pages_through_parts(db.connect(), parent)
    assert [p for p, _ in pages] == [
        1,
        2,
        3,
        4,
        5,
        6,
    ]  # numbered as pages of the merged file
    text = technical_query_material._attachment(
        db.connect(), parent, 1, "application/pdf"
    )
    assert "(no text was read from this attachment)" not in text and "[page 6]" in text


def test_only_an_administrator_or_the_uploader_may_accept_an_offer(home, monkeypatch):
    from app.main import app

    pages = [
        *_numbered("one", 2),
        *_numbered("two", 2),
        *_numbered("three", 2),
        *_numbered("four", 2),
        *_numbered("five", 2),
    ]
    parent = _upload(_pdf(pages), "bundle.pdf")
    IngestionWorker().process(parent)
    stranger = access.AccessScope(
        user_id="u9", allowed_document_ids=frozenset({parent})
    )
    uploader = access.AccessScope(
        user_id="u1", allowed_document_ids=frozenset({parent})
    )
    alpha = _role("Discipline Alpha")
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO users (id, email, display_name, password_hash, created_at) VALUES"
            " ('u1', 'one@example.test', 'One', 'x', 'x')"
        )
    access.grant_uploaded_document_to_disciplines(parent, [alpha], "u1")
    conn = db.connect()
    assert merged_view.may_split(conn, parent, uploader) and not merged_view.may_split(
        conn, parent, stranger
    )
    with nullcontext(TestClient(app)) as client:  # no start-up: no second worker
        assert client.post(f"/api/documents/{parent}/split").status_code == 200
        assert (
            client.post(f"/api/documents/{parent}/split").status_code == 409
        )  # no offer any more
    assert merged_split.unfinished(parent)
    assert (
        _doc(parent)["status"] in states.ANSWERABLE_STATES
    )  # still searchable until the split is done


def test_an_offer_reaches_nothing_with_the_switch_off(home, monkeypatch):
    pages = [
        *_numbered("one", 2),
        *_numbered("two", 2),
        *_numbered("three", 2),
        *_numbered("four", 2),
        *_numbered("five", 2),
    ]
    parent = _upload(_pdf(pages), "bundle.pdf")
    IngestionWorker().process(parent)
    merged_split.accept_offer(parent)
    monkeypatch.setattr(settings, "merged_pdf_split_enabled", False)
    assert IngestionWorker()._next_document() is None


def test_a_bundle_upload_is_read_with_split_merged_false_as_before(home):
    data, _toc = _three_files()
    row, _job, _dup = upload.ingest(
        io.BytesIO(data), "attachment.pdf", split_merged=False
    )
    IngestionWorker().process(row["id"])
    assert (
        _doc(row["id"])["status"] in states.ANSWERABLE_STATES
        and _parts(row["id"]) == []
    )
