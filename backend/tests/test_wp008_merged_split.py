"""WP008 (owner, 2 Dec 2026): a merged PDF is split into its documents inside the normal upload path.

Every PDF here is INVENTED and built by PyMuPDF in the test: no client text, names or numbers. The acceptance
points: detection by file-name bookmarks and by footer restarts (gap, nested restart, truncated run); an
ordinary chaptered PDF untouched; each part through `upload.ingest` at backfill priority with its parent's
grants and role; the merged file kept, not indexed; a near-duplicate of a held document not read in again; a
restart mid-split making no second children; the way-back switch.
"""

from __future__ import annotations

import io
import random
from datetime import UTC, datetime

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import (
    access,
    classification,
    db,
    job_queue,
    merged_detect,
    merged_split,
    states,
    upload,
)
from app.config import settings
from app.ingest import IngestionWorker

WORDS = (
    "valve flange gasket bolt pressure rating seal body bonnet stem trim seat ball gate globe check orifice "
    "plate nozzle shell tube baffle tray packing weld radiograph hydro test coating lining insulation"
).split()


def _page_words(seed: str, count: int = 6) -> list[str]:
    """Plain invented sentences, different for every seed (the quality gate reads them as prose)."""
    rnd = random.Random(seed)
    words: list[str] = []
    for _ in range(count):
        a, b, c, d = (rnd.choice(WORDS) for _ in range(4))
        words += f"The {a} of the {b} shall be checked against the {c} before the {d} is closed.".split()
    return words


def _pdf(pages: list[dict], toc: list | None = None) -> bytes:
    """pages: {"seed": str, "footer": str | None, "reverse": bool, "blank": bool}."""
    doc = pymupdf.open()
    for spec in pages:
        page = doc.new_page()
        if not spec.get("blank"):
            words = _page_words(spec["seed"])
            lines = [" ".join(words[i : i + 8]) for i in range(0, len(words), 8)]
            if spec.get("reverse"):
                lines = lines[::-1]
            for row, line in enumerate(lines):
                page.insert_text((72, 100 + 16 * row), line)
        if spec.get("footer"):
            page.insert_text((72, 780), spec["footer"])
    if toc:
        doc.set_toc(toc)
    data = doc.tobytes()
    doc.close()
    return data


def _numbered(doc_tag: str, total: int, present: int | None = None) -> list[dict]:
    return [
        {"seed": f"{doc_tag}-{n}", "footer": f"Page {n} of {total}"}
        for n in range(1, (present or total) + 1)
    ]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    yield tmp_path
    db.reset_connection()


def _upload(data: bytes, name: str, **kw) -> str:
    row, _job, _dup = upload.ingest(io.BytesIO(data), name, **kw)
    return row["id"]


def _doc(doc_id: str):
    return (
        db.connect()
        .execute("SELECT * FROM documents WHERE id = ?", (doc_id,))
        .fetchone()
    )


def _parts(doc_id: str):
    return (
        db.connect()
        .execute(
            "SELECT * FROM merged_pdf_parts WHERE parent_id = ? ORDER BY part_no",
            (doc_id,),
        )
        .fetchall()
    )


def _split(doc_id: str) -> dict:
    """The worker's first pass on the parent, stopped before any child is read in."""
    return IngestionWorker().process(doc_id)


# ------------------------------------------------------------------------------------------------ detection


def test_file_name_bookmarks_make_one_part_each():
    toc = [
        [1, "first-letter.pdf", 1],
        [2, "inner heading", 2],
        [1, "second-sheet.docx", 3],
        [1, "third.msg", 5],
    ]
    plan = merged_detect.plan(toc, [[] for _ in range(6)])
    assert plan.merged and plan.method == merged_detect.OUTLINE and plan.automatic
    assert [(p.first_page, p.last_page, p.title) for p in plan.parts] == [
        (1, 2, "first-letter.pdf"),
        (3, 4, "second-sheet.docx"),
        (5, 6, "third.msg"),
    ]


def test_chapter_bookmarks_and_round_part_markers_never_split():
    chapters = [[1, "1 Scope", 1], [1, "2 References", 3], [1, "3 Design", 5]]
    assert not merged_detect.plan(chapters, [[] for _ in range(8)]).merged
    rounds = [[1, "part-a.pdf", 1], [1, "part-b.pdf", 51], [1, "part-c.pdf", 101]]
    plan = merged_detect.plan(rounds, [[] for _ in range(150)])
    assert not plan.merged and "round page numbers" in plan.facts["outline"]
    out_of_order = [[1, "b.pdf", 4], [1, "a.pdf", 2]]
    assert not merged_detect.plan(out_of_order, [[] for _ in range(6)]).merged


def _marks(spec: list[tuple[int, int] | None]) -> list[list[tuple[int, int]]]:
    return [[m] if m else [] for m in spec]


def test_footer_restarts_with_a_gap_a_nested_restart_and_a_truncated_run():
    complete_a = [(1, 3), (2, 3), (3, 3)]
    no_footer = [None, None]  # a gap part
    b_with_nested = [(1, 5), (2, 5), (1, 2), (2, 2), (3, 5), (4, 5), (5, 5)]
    complete_c = [(1, 2), (2, 2)]
    truncated_d = [(1, 9), (2, 9), (3, 9)]  # declares 9, three present
    spec = [*complete_a, *no_footer, *b_with_nested, *complete_c, *truncated_d]
    plan = merged_detect.plan([], _marks(spec))
    # footer restarts are only ever an OFFER: an ordinary document can restart its numbering (review A)
    assert plan.merged and plan.method == merged_detect.FOOTER and not plan.automatic
    got = [(p.first_page, p.last_page, p.method, p.incomplete) for p in plan.parts]
    assert got == [
        (1, 3, "footer", None),
        (4, 5, "gap", None),
        (6, 12, "footer", None),
        (13, 14, "footer", None),
        (15, 17, "footer", "3 of 9 pages present"),
    ]
    assert plan.facts["gap_parts"] == 1 and plan.facts["incomplete_parts"] == 1


def test_one_numbering_or_a_cover_numbered_apart_is_not_merged():
    single = [(n, 40) for n in range(1, 41)]
    assert not merged_detect.plan([], _marks(single)).merged
    cover_and_body = [(1, 2), (2, 2)] + [(n, 30) for n in range(1, 31)]
    assert not merged_detect.plan([], _marks(cover_and_body)).merged


def test_footer_marks_read_close_variants_and_refuse_nonsense():
    assert merged_detect.footer_marks("PAGE: 3 OF 12") == [(3, 12)]
    assert merged_detect.footer_marks("Page 3/12 and Sheet 1 of 2") == [
        (3, 12)
    ]  # never "Sheet"
    assert merged_detect.footer_marks("Page\n4\nof\n9") == [(4, 9)]
    assert merged_detect.footer_marks("page 7 of 3") == []
    assert merged_detect.footer_marks("3 of 5 bolts") == []


# ------------------------------------------------------------------------------------------------ the worker


def _three_files() -> tuple[bytes, list]:
    pages = _numbered("alpha", 2) + _numbered("beta", 3) + _numbered("gamma", 1)
    toc = [
        [1, "alpha-letter.pdf", 1],
        [1, "beta-sheet.pdf", 3],
        [1, "gamma-note.docx", 6],
    ]
    return _pdf(pages, toc), toc


def test_a_merged_file_is_split_into_parts_through_the_normal_upload(home):
    data, _toc = _three_files()
    parent = _upload(data, "bundle.pdf")
    result = _split(parent)
    assert "split" in result["stages"]
    row = _doc(parent)
    assert row["status"] == states.SPLIT_INTO_PARTS and row["page_count"] == 6
    assert (
        db.connect()
        .execute("SELECT COUNT(*) FROM pages WHERE document_id = ?", (parent,))
        .fetchone()[0]
        == 0
    )
    parts = _parts(parent)
    assert [
        (p["first_page"], p["last_page"], p["method"], p["state"]) for p in parts
    ] == [
        (1, 2, "outline", "written"),
        (3, 5, "outline", "written"),
        (6, 6, "outline", "written"),
    ]
    children = [_doc(p["child_id"]) for p in parts]
    assert [c["filename"] for c in children] == [
        "alpha-letter.pdf",
        "beta-sheet.pdf",
        "gamma-note.docx.pdf",
    ]
    assert all(
        c["status"] == states.QUEUED and c["priority"] == job_queue.PRIORITY_BACKFILL
        for c in children
    )
    with (
        pymupdf.open(settings.upload_dir / f"{children[1]['sha256']}.pdf") as pdf,
        pymupdf.open(stream=data) as whole,
    ):
        assert pdf.page_count == 3  # child page n is the merged file's page 3 + n - 1
        assert [pdf.load_page(n).get_text() for n in range(3)] == [
            whole.load_page(n).get_text() for n in (2, 3, 4)
        ]
    plan = (
        db.connect()
        .execute("SELECT * FROM merged_pdf_plans WHERE document_id = ?", (parent,))
        .fetchone()
    )
    assert (
        plan["outcome"] == "merged"
        and plan["method"] == "outline"
        and plan["finished_at"]
    )
    assert all(
        j["state"] == "done"
        for j in db.connect()
        .execute("SELECT state FROM jobs WHERE document_id = ?", (parent,))
        .fetchall()
    )
    # A part is read in like any upload, and is not split again: its own pass finds one document.
    IngestionWorker().process(children[1]["id"])
    assert _doc(children[1]["id"])["status"] in states.ANSWERABLE_STATES
    assert _doc(children[1]["id"])["pages_done"] == 3


def test_the_api_says_where_a_part_sits_in_the_merged_file(home):
    from app.main import app

    data, _toc = _three_files()
    parent = _upload(data, "bundle.pdf")
    _split(parent)
    child = _parts(parent)[1]["child_id"]
    with TestClient(app) as client:
        got = client.get(f"/api/documents/{child}").json()
        assert got["part_of"] == {
            "parent_id": parent,
            "parent_filename": "bundle.pdf",
            "first_page": 3,
            "last_page": 5,
            "method": "outline",
            "incomplete_note": None,
        }
        top = client.get(f"/api/documents/{parent}").json()
        assert top["status"] == "split_into_parts"
        assert top["split"] == {
            "method": "outline",
            "offer": False,
            "may_split": False,
            "parts_total": 3,
            "parts_done": 3,
            "parts_added": 3,
            "parts_already_held": 0,
            "parts_held_other_access": 0,
            "finished": True,
        }
        # The merged file is never read in itself: reading it again would index every page twice.
        assert client.post(f"/api/documents/{parent}/extract").status_code == 409
        listed = client.get(f"/api/documents/{parent}/parts").json()
        assert [p["document_id"] for p in listed] == [
            p["child_id"] for p in _parts(parent)
        ]


def test_footer_restarts_are_read_in_whole_and_split_only_when_a_person_accepts(home):
    from app.main import app

    pages = [
        *_numbered("one", 2),
        {"seed": "loose-1"},
        {"seed": "loose-2"},
        *_numbered("two", 2),
        *_numbered("three", 2),
        *_numbered("four", 30, present=3),
    ]
    parent = _upload(_pdf(pages), "scan bundle.pdf")
    IngestionWorker().process(parent)
    row = _doc(parent)
    assert (
        row["status"] in states.ANSWERABLE_STATES and row["chunk_count"] > 0
    )  # read in whole, as before
    parts = _parts(parent)
    assert [(p["method"], p["title"], p["state"]) for p in parts] == [
        ("footer", "scan bundle - pages 1-2.pdf", "planned"),
        ("gap", "scan bundle - pages 3-4.pdf", "planned"),
        ("footer", "scan bundle - pages 5-6.pdf", "planned"),
        ("footer", "scan bundle - pages 7-8.pdf", "planned"),
        ("footer", "scan bundle - pages 9-11.pdf", "planned"),
    ]
    assert parts[-1]["incomplete_note"] == "3 of 30 pages present"
    chunks_before = row["chunk_count"]
    with TestClient(app) as client:
        offered = client.get(f"/api/documents/{parent}").json()["split"]
        assert offered["offer"] and offered["may_split"] and offered["parts_total"] == 5
        assert client.post(f"/api/documents/{parent}/split").json()["parts_total"] == 5
        assert (
            client.post(f"/api/documents/{parent}/extract").status_code == 409
        )  # mid-split
    worker = IngestionWorker()
    assert (
        worker._next_document() == parent
    )  # the worker takes an accepted offer, whatever its state
    worker.process(parent)
    row = _doc(parent)
    assert (
        row["status"] == states.SPLIT_INTO_PARTS and row["chunk_count"] == chunks_before
    )  # nothing deleted
    assert [p["state"] for p in _parts(parent)] == ["written"] * 5
    assert parent not in states.searchable_scope(frozenset({parent}))


def test_an_ordinary_chaptered_pdf_is_read_in_exactly_as_before(home):
    pages = _numbered("standard", 12)
    toc = [
        [1, "1 Scope", 1],
        [1, "2 References", 3],
        [2, "2.1 Codes", 4],
        [1, "3 Design", 6],
    ]
    doc_id = _upload(_pdf(pages, toc), "chaptered.pdf")
    IngestionWorker().process(doc_id)
    row = _doc(doc_id)
    assert row["status"] in states.ANSWERABLE_STATES
    assert row["pages_done"] == 12 and row["chunk_count"] > 0
    assert _parts(doc_id) == []
    plan = (
        db.connect()
        .execute(
            "SELECT outcome FROM merged_pdf_plans WHERE document_id = ?", (doc_id,)
        )
        .fetchone()
    )
    assert plan["outcome"] == "single"


def test_a_part_already_held_in_other_bytes_is_not_read_in_again(home):
    held_pages = _numbered("held", 3)
    held = _upload(_pdf(held_pages), "held-original.pdf")
    IngestionWorker().process(held)
    assert _doc(held)["pages_done"] == 3
    # The same three pages laid out in another order (another producer), between two new documents.
    again = [{**p, "reverse": True} for p in held_pages]
    pages = [
        *_numbered("new-a", 2),
        *again,
        *_numbered("new-b", 2),
        {"blank": True, "footer": None},
    ]
    toc = [
        [1, "new-a.pdf", 1],
        [1, "copy-of-held.pdf", 3],
        [1, "new-b.pdf", 6],
        [1, "picture.pdf", 8],
    ]
    parent = _upload(_pdf(pages, toc), "bundle.pdf")
    _split(parent)
    parts = _parts(parent)
    assert (
        parts[1]["state"] == "duplicate"
        and parts[1]["duplicate_of"] == held
        and parts[1]["child_id"] is None
    )
    assert (
        parts[1]["duplicate_note"]
        == "all 3 pages with words are the same as a document already held"
    )
    # A picture-only page has no words to compare: never a duplicate of anything.
    assert parts[3]["state"] == "written"
    assert [p["state"] for p in parts] == ["written", "duplicate", "written", "written"]


def test_a_part_repeated_inside_the_same_file_is_read_in_once(home):
    twice = _numbered("repeat", 2)
    pages = twice + _numbered("other", 2) + [{**p, "reverse": True} for p in twice]
    toc = [[1, "first.pdf", 1], [1, "middle.pdf", 3], [1, "first-again.pdf", 5]]
    parent = _upload(_pdf(pages, toc), "bundle.pdf")
    _split(parent)
    parts = _parts(parent)
    assert (
        parts[2]["state"] == "duplicate"
        and parts[2]["duplicate_of"] == parts[0]["child_id"]
    )
    note = "all 2 pages with words are the same as an earlier part of this file"
    assert parts[2]["duplicate_note"] == note


def test_a_restart_mid_split_makes_no_second_children(home, monkeypatch):
    data, _toc = _three_files()
    parent = _upload(data, "bundle.pdf")
    calls = {"n": 0}
    real_pass_role = merged_split.pass_role

    def crash_after_the_second_ingest(parent_id):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError(
                "power cut"
            )  # the second child exists and is linked; the split stops here
        real_pass_role(parent_id)

    monkeypatch.setattr(merged_split, "pass_role", crash_after_the_second_ingest)
    IngestionWorker().process(parent)
    assert _doc(parent)["status"] == states.FAILED
    monkeypatch.setattr(merged_split, "pass_role", real_pass_role)
    with db.connect() as conn:  # the retry is due now
        conn.execute(
            "UPDATE documents SET status = ? WHERE id = ?", (states.EXTRACTING, parent)
        )
    IngestionWorker().process(parent)
    assert _doc(parent)["status"] == states.SPLIT_INTO_PARTS
    parts = _parts(parent)
    assert [p["state"] for p in parts] == ["written"] * 3
    total = (
        db.connect()
        .execute("SELECT COUNT(*) FROM documents WHERE id != ?", (parent,))
        .fetchone()[0]
    )
    assert total == 3 and len({p["child_id"] for p in parts}) == 3
    plans = (
        db.connect()
        .execute("SELECT COUNT(*) FROM merged_pdf_plans WHERE outcome = 'merged'")
        .fetchone()[0]
    )
    assert plans == 1


def test_a_stop_between_parts_resumes_where_it_was(home):
    data, _toc = _three_files()
    parent = _upload(data, "bundle.pdf")
    asked = {"n": 0}

    def stop_after_one():
        asked["n"] += 1
        return asked["n"] > 1

    got = merged_split.run(parent, stopping=stop_after_one)
    assert got["merged"] and not got["finished"] and got["parts_done"] == 1
    got = merged_split.run(parent)
    assert got["finished"] and got["parts_done"] == 3
    assert len({p["child_id"] for p in _parts(parent)}) == 3


def _role(name: str) -> str:
    now = datetime.now(UTC).isoformat()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO roles (id, name, description, kind, created_at) VALUES (?, ?, '', 'discipline', ?)",
            (f"role-{name}", name, now),
        )
    return f"role-{name}"


def _readers(doc_id: str) -> set[str]:
    return {
        r[0]
        for r in db.connect().execute(
            "SELECT role_id FROM document_role_access WHERE document_id = ?", (doc_id,)
        )
    }


def test_each_part_reads_exactly_like_its_parent(home, monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    alpha, beta = _role("Discipline Alpha"), _role("Discipline Beta")
    data, _toc = _three_files()
    parent = _upload(data, "bundle.pdf")
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO users (id, email, display_name, password_hash, created_at) VALUES"
            " ('u1', 'one@example.test', 'One', 'x', '2026-12-02')"
        )
    access.grant_uploaded_document_to_disciplines(parent, [alpha], "u1")
    _split(parent)
    children = [p["child_id"] for p in _parts(parent)]
    assert _readers(parent) == {alpha}
    assert all(_readers(child) == {alpha} for child in children)
    assert beta not in set().union(*(_readers(c) for c in children))


def test_grants_written_after_the_split_reach_the_parts(home):
    alpha = _role("Discipline Alpha")
    data, _toc = _three_files()
    parent = _upload(data, "bundle.pdf")
    _split(parent)
    children = [p["child_id"] for p in _parts(parent)]
    assert all(_readers(child) == set() for child in children)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO users (id, email, display_name, password_hash, created_at) VALUES"
            " ('u1', 'one@example.test', 'One', 'x', '2026-12-02')"
        )
    access.grant_uploaded_document_to_disciplines(parent, [alpha], "u1")
    assert all(_readers(child) == {alpha} for child in children)


def test_a_part_takes_its_parents_role_now_and_later(home):
    data, _toc = _three_files()
    parent = _upload(data, "contracts.pdf")
    classification.set_role(parent, "CONTRACT_DOCUMENT")
    _split(parent)
    children = [p["child_id"] for p in _parts(parent)]

    def role(doc_id):
        row = (
            db.connect()
            .execute(
                "SELECT document_role FROM document_classification WHERE document_id = ?",
                (doc_id,),
            )
            .fetchone()
        )
        return row["document_role"] if row else None

    assert [role(c) for c in children] == ["CONTRACT_DOCUMENT"] * 3
    classification.set_role(
        children[2], "SUPPORTING_DOCUMENT"
    )  # a person's own choice for one part
    classification.set_role(parent, "SPECIFICATION")
    assert [role(c) for c in children] == [
        "SPECIFICATION",
        "SPECIFICATION",
        "SUPPORTING_DOCUMENT",
    ]


def test_the_switch_off_reads_a_merged_file_in_whole(home, monkeypatch):
    monkeypatch.setattr(settings, "merged_pdf_split_enabled", False)
    data, _toc = _three_files()
    parent = _upload(data, "bundle.pdf")
    IngestionWorker().process(parent)
    assert _doc(parent)["status"] in states.ANSWERABLE_STATES and _parts(parent) == []


def test_a_technical_query_attachment_is_read_as_sent(home):
    data, _toc = _three_files()
    parent = _upload(data, "attachment.pdf", split_merged=False)
    IngestionWorker().process(parent)
    assert _doc(parent)["status"] in states.ANSWERABLE_STATES and _parts(parent) == []
