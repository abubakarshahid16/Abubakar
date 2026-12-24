"""Package 010, milestone 4: tags on a drawing with where they stand (`drawing_tags`). Invented drawings, made here with PyMuPDF.

Measured first (an invented vector P&ID): the app's tag reader found 0 of its 10 tags (it needs a "Tag No." label), the instrument
circle's "FIC" and "101" were two words, and no word position was kept. Acceptance points:
  T1 line numbers (led by their size), instrument tags (one word, a circle's letters above its number, or side by side; the join is
     said) and equipment tags are read with their rectangles; a document number, a revision or a plain number is no tag;
  T2 kept per document and file; a search by tag finds it on the drawings the caller may read only (rule 5), a train's members from
     its base tag, never an older file's reading; a scanned page is counted as not read, never as "no tag";
  T3 the routes answer within access; the page viewer's box comes from the stored rectangles;
  T4 chat's document search gives each place as a source "found on the drawing at ...", read by code (never an AI reading);
  T5 the way-back switch turns it all off.
"""

from __future__ import annotations

import pymupdf
import pytest

from app import chat_tools, classification, db, drawing_tags as D, highlight
from app.access import AccessScope
from app.api import drawing_tags as api
from app.config import settings


def drawing(path, *, title="DRAWING NO. INV-PID-0001  REV B", scanned_page=False) -> list[str]:
    """An invented P&ID-like vector page (and, when asked, a second page with no text layer, as a scan has). Returns the pages' text."""
    doc = pymupdf.open()
    page = doc.new_page(width=1190, height=842)

    def text(x, y, s, size=8, rotate=0):
        page.insert_text((x, y), s, fontsize=size, rotate=rotate)

    text(105, 440, "V-2001")
    text(385, 445, "P-101A")
    text(445, 445, "P-101B")
    text(720, 350, "E-301")
    text(1000, 450, "TK-101")
    for x, y, letters, num in ((300, 200, "FIC", "101"), (520, 200, "PT", "102")):
        page.draw_circle((x, y), 14)
        text(x - 8, y - 3, letters, 7)
        text(x - 8, y + 9, num, 7)
    text(900, 120, "TT")
    text(912, 120, "305")  # side by side on one line
    text(200, 355, '6"-P-1001-A1A')
    text(770, 560, '2"-CW-2003-B1', rotate=90)
    text(950, 780, title, 9)
    text(950, 800, "SCALE 1 TO 100  SHEET 2 OF 4  2024", 9)
    if scanned_page:
        doc.new_page().draw_rect(pymupdf.Rect(50, 50, 200, 200))  # lines only: no text layer
    doc.save(str(path))
    with pymupdf.open(str(path)) as opened:
        return [p.get_text() for p in opened]


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "tags.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    db.reset_connection()
    db.init_db()

    def put(doc_id: str, **kw) -> None:
        path = tmp_path / f"{doc_id}.pdf"
        texts = drawing(path, **kw)
        with db.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                         "VALUES (?,?,?,1,?,'ready','x',?)", (doc_id, f"{doc_id}.pdf", f"sha-{doc_id}", str(path), len(texts)))  # fmt: skip
            conn.execute("DELETE FROM pages WHERE document_id = ?", (doc_id,))
            for n, t in enumerate(texts, 1):
                conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)", (doc_id, n, t, len(t)))

    yield put
    db.reset_connection()


def test_t1_the_tags_of_a_drawing_are_read_with_where_they_stand(tmp_path):
    texts = drawing(tmp_path / "d.pdf")
    assert classification._tag_hits(1, texts[0]) == []  # measured: the label-led reader finds none on a drawing
    with pymupdf.open(str(tmp_path / "d.pdf")) as doc:
        tags = {t.tag: t for t in D.read_words(doc[0].get_text("words"))}
    assert set(tags) == {"V-2001", "P-101A", "P-101B", "E-301", "TK-101", "FIC-101", "PT-102", "TT-305", '6"-P-1001-A1A',
                         '2"-CW-2003-B1'}  # fmt: skip
    assert tags["FIC-101"].kind == "instrument" and tags["FIC-101"].how == D.JOINED
    assert tags["TT-305"].how == D.SIDE_BY_SIDE
    assert tags["TK-101"].kind == "equipment" and tags["P-101A"].kind == "equipment"
    assert tags['2"-CW-2003-B1'].kind == "line" and tags['6"-P-1001-A1A'].kind == "line"
    x0, y0, x1, y1 = tags["FIC-101"].rect
    assert 285 < x0 < x1 < 310 and 185 < y0 < y1 < 215  # inside its circle (centre 300, 200; radius 14)
    assert all(t.how == D.FROM_TEXT for name, t in tags.items() if name not in ("FIC-101", "PT-102", "TT-305"))


def test_t2_a_search_looks_up_stored_tags_only_on_readable_drawings_and_never_an_old_files_reading(library):
    library("dwg-a", scanned_page=True)
    library("dwg-hidden")
    with db.connect() as conn:
        before = D.find(conn, "fic 101", frozenset({"dwg-a"}))
        assert before["hits"] == [] and before["not_read_yet"] == 1  # nothing is read by a search: the drawing is counted
        assert D.read_state(conn, "dwg-a") is None
        D.read_document(conn, "dwg-a")  # read on request (or at ingestion)
        found = D.find(conn, "fic 101", frozenset({"dwg-a"}))
        assert [(h["document_id"], h["page_no"], h["tag"]) for h in found["hits"]] == [("dwg-a", 1, "FIC-101")]
        assert found["not_read_yet"] == 0
        train = D.find(conn, "P-101", frozenset({"dwg-a"}))
        assert sorted(h["tag"] for h in train["hits"]) == ["P-101A", "P-101B"]  # a train's members from its base tag
        assert D.find(conn, "P-10", frozenset({"dwg-a"}))["hits"] == []  # a shorter number is another tag, never a prefix match
        assert D.find(conn, "FIC-101", frozenset({"dwg-hidden"}))["hits"] == []  # read access narrows (and nothing is read)
        state = D.read_state(conn, "dwg-a")
        assert state["pages_read"] == 1 and state["pages_no_text"] == 1  # the scanned page: not read here, never "no tag"
        conn.execute("UPDATE documents SET sha256='sha-new' WHERE id='dwg-a'")  # a new file of the document
        conn.commit()
        assert D.tags_of(conn, "dwg-a") == []  # the old file's reading is never served
        again = D.find(conn, "FIC-101", frozenset({"dwg-a"}))
        assert again["hits"] == [] and again["not_read_yet"] == 1  # counted again until it is read again


def test_t2_tags_are_read_at_ingestion_for_drawings_only(library, tmp_path):
    library("dwg-a")
    path = tmp_path / "spec-b.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "The pump P-101A shall be supplied with a seal to the general specification. " * 3, fontsize=8)
    doc.save(str(path))
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES ('spec-b','spec-b.pdf','sha-spec-b',1,?,'ready','x',1)", (str(path),))  # fmt: skip
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('spec-b',1,?,10,0)",
                     ("The pump P-101A shall be supplied with a seal to the general specification. " * 3,))  # fmt: skip
    D.on_indexed("dwg-a")
    D.on_indexed("spec-b")
    with db.connect() as conn:
        assert D.read_state(conn, "dwg-a")["tags"] == 10
        assert D.read_state(conn, "spec-b") is None  # no drawing: not read at ingestion
        D.read_document(conn, "spec-b")  # on request only
        hit = D.find(conn, "P-101A", frozenset({"spec-b"}))["hits"][0]
    assert D.where_words(hit).startswith("found on page 1 at x ")  # no drawing: never "found on the drawing"


def test_t1_standards_materials_ratings_sensors_and_header_words_are_never_tags():
    shaped = ["API-610", "SS316", "A105", "PN16", "DN50", "CL150", "IS-2062", "DWG-001", "SH-02", "QTY-10", "PT100", "PT-100",
              "REV01", "B31", "ASME-B16", "NACE-0175", "SAES-W-010"]  # fmt: skip
    assert [w for w in shaped if D.kind_of(w)] == []
    words = [(10 + 60 * n, 10, 50 + 60 * n, 20, w) for n, w in enumerate(shaped)]
    words += [(10, 100, 30, 110, "QTY"), (10, 112, 24, 122, "10"), (60, 100, 72, 110, "SH"), (60, 112, 72, 122, "02"),
              (110, 100, 122, 110, "PT"), (110, 112, 128, 122, "100")]  # header words and a sensor type above numbers
    assert D.read_words(words) == []


def test_t3_the_routes_answer_within_access_and_the_box_comes_from_the_stored_rectangle(library, monkeypatch):
    from fastapi import HTTPException

    library("dwg-a")
    library("dwg-hidden")
    scope = AccessScope("u1", frozenset({"dwg-a"}), capabilities=frozenset())
    assert api.search_tags("FIC-101", scope)["not_read_words"].startswith("1 drawing(s) not read for tags yet")
    listing = api.read_document_tags("dwg-a", scope)
    assert listing["state"] == "read" and len(listing["tags"]) == 10
    out = api.search_tags("FIC-101", scope)
    assert [h["document_id"] for h in out["hits"]] == ["dwg-a"]
    assert out["hits"][0]["where"].startswith("found on the drawing at x ") and "joined by code" in out["hits"][0]["where"]
    assert out["hits"][0]["kind_words"] == "looks like an instrument tag"  # the kind is a guess, said as one
    assert api.document_tags("dwg-a", scope)["tags"] == listing["tags"]  # the GET lists what was kept, reads nothing new
    with pytest.raises(HTTPException):
        api.document_tags("dwg-hidden", scope)
    with pytest.raises(HTTPException):
        api.read_document_tags("dwg-hidden", scope)
    box = highlight.for_chunk("dwg-a", f"{highlight.TAG_CHUNK}1:FIC-101", "where is FIC-101")
    assert box["located"] and len(box["rects"]) == 1
    assert not highlight.for_chunk("dwg-a", f"{highlight.TAG_CHUNK}1:FIC-999", "q")["located"]
    monkeypatch.setattr(settings, "drawing_tags_enabled", False)
    with pytest.raises(HTTPException) as off:
        api.search_tags("FIC-101", scope)
    assert off.value.status_code == 404


def test_t4_chats_document_search_gives_each_stored_place_read_by_code_and_never_a_code_word(library, monkeypatch):
    library("dwg-a")
    monkeypatch.setattr(chat_tools.search_mod, "search", lambda *a, **k: {"hits": []})
    assert not chat_tools.run_search_documents({"query": "where is FIC-101?"}, allowed_document_ids=frozenset({"dwg-a"})).sources_added
    with db.connect() as conn:
        D.read_document(conn, "dwg-a")
    run = chat_tools.run_search_documents({"query": "where is FIC-101 shown?"}, allowed_document_ids=frozenset({"dwg-a"}))
    place = next(s for s in run.sources_added if s["chunk_id"].startswith(highlight.TAG_CHUNK))
    assert place["text"].startswith("FIC-101 (looks like an instrument tag) found on the drawing at x ")
    assert "AI" not in place["text"] and place["section"] == "tag on the drawing" and place["highlight"] == [0, 7]
    codes = chat_tools.run_search_documents({"query": "what does SAES-W-010 say about API-610 and PN16 for E-301"},
                                            allowed_document_ids=frozenset({"dwg-a"}))  # fmt: skip
    assert [s["text"].split(" ")[0] for s in codes.sources_added] == ["E-301"]  # never W-010, API-610 or PN16
    none = chat_tools.run_search_documents({"query": "where is FIC-101 shown?"}, allowed_document_ids=frozenset())
    assert not none.sources_added


def test_t4b_chat_says_how_many_drawings_were_not_read_for_tags_yet_when_the_query_names_a_tag(library, monkeypatch):
    """Second review of #2057: a tag absent from the places is never presented as absent while drawings are unread (rule 4)."""
    library("dwg-a")
    monkeypatch.setattr(chat_tools.search_mod, "search", lambda *a, **k: {"hits": []})
    scope = frozenset({"dwg-a"})
    said = "1 drawing(s) not read for tags yet: a tag not found here may still stand on them"
    assert said in chat_tools.run_search_documents({"query": "where is FIC-101?"}, allowed_document_ids=scope).note
    assert said not in (chat_tools.run_search_documents({"query": "what is the flush plan?"}, allowed_document_ids=scope).note or "")
    with db.connect() as conn:
        D.read_document(conn, "dwg-a")
    assert said not in (chat_tools.run_search_documents({"query": "where is FIC-101?"}, allowed_document_ids=scope).note or "")
    monkeypatch.setattr(D, "not_read_yet", lambda *a: 1 / 0)
    assert "could not be counted" in chat_tools.run_search_documents({"query": "where is FIC-101?"}, allowed_document_ids=scope).note


def test_t5_the_way_back_switch_turns_it_off(library, monkeypatch):
    library("dwg-a")
    monkeypatch.setattr(settings, "drawing_tags_enabled", False)
    with db.connect() as conn:
        assert D.find(conn, "FIC-101", frozenset({"dwg-a"}))["hits"] == []
    assert chat_tools.drawing_tag_sources("FIC-101", frozenset({"dwg-a"})) == []


def test_t1_words_of_a_sentence_or_a_table_row_are_never_joined():
    words = [  # "SCALE 1 TO 100" on one line; a table: header "PT  TT" above "102  305"
        (10, 10, 40, 20, "SCALE"), (44, 10, 50, 20, "1"), (54, 10, 66, 20, "TO"), (70, 10, 88, 20, "100"),
        (10, 40, 22, 50, "PT"), (30, 40, 42, 50, "TT"), (10, 52, 28, 62, "102"), (30, 52, 48, 62, "305"),
    ]  # fmt: skip
    assert D.read_words(words) == []


# ------------------------------------------------------------------ the idle-time backfill (next increment)


def test_b1_the_idle_backfill_reads_held_drawings_one_at_a_time_and_records_the_rest(library, tmp_path):
    library("dwg-a")
    path = tmp_path / "spec-b.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "General requirements for coating.", fontsize=8)
    doc.save(str(path))
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES ('spec-b','spec-b.pdf','sha-spec-b',1,?,'ready','y',1)", (str(path),))  # fmt: skip
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('spec-b',1,'General requirements.',10,0)")
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES ('note-c','note-c.docx','sha-c',1,'note-c.docx','ready','z',1)")  # no PDF: never looked at
        assert D.backfill_progress(conn)["pending"] == 2
        assert D.backfill_one(conn) is True and D.read_state(conn, "dwg-a")["tags"] == 10  # one step: one document
        assert D.backfill_progress(conn)["pending"] == 1
        assert D.backfill_one(conn) is True and D.read_state(conn, "spec-b")["state"] == D.NOT_A_DRAWING
        assert D.backfill_one(conn) is False  # nothing left: the spec is not looked at again
        assert D.backfill_progress(conn) == {"looked_at": 2, "drawings_read": 1, "not_a_drawing_by_first_20_pages": 0, "failed": 0,
                                             "tags": 10, "pending": 0}  # fmt: skip
        conn.execute("UPDATE documents SET sha256='sha-spec-new' WHERE id='spec-b'")  # a new file: looked at again
        conn.commit()
        assert D.backfill_progress(conn)["pending"] == 1


def test_b2_the_worker_reads_tags_only_when_no_document_waits_and_one_step_at_a_time(monkeypatch):
    from app import drawing_tags, ingest

    worker = ingest.IngestionWorker(poll_seconds=0.01)
    order: list[str] = []
    queue = ["doc-1"]
    monkeypatch.setattr(worker, "_next_document", lambda: queue.pop(0) if queue else None)
    monkeypatch.setattr(worker, "process", lambda doc: order.append(f"process {doc}"))
    monkeypatch.setattr(worker, "_is_finished", lambda doc: True)
    monkeypatch.setattr(worker, "_release", lambda doc: None)
    monkeypatch.setattr(worker, "_drain_standard_extraction", lambda: False)
    steps = iter([True, True, False])

    def step():
        order.append("tags")
        if len(order) == 3:
            queue.append("doc-2")  # real work arrives between two steps of the backfill
        more = next(steps, False)
        if not more:
            worker._stop.set()
        return more

    monkeypatch.setattr(drawing_tags, "backfill_one", step)
    worker._upload_run()
    assert order == ["process doc-1", "tags", "tags", "process doc-2", "tags"]


def test_b3_the_progress_route_is_for_an_administrator_and_counts_only(library):
    from fastapi import HTTPException

    library("dwg-a")
    with pytest.raises(HTTPException) as nope:
        api.backfill_progress(AccessScope("u1", frozenset({"dwg-a"}), capabilities=frozenset()))
    assert nope.value.status_code == 403
    admin = AccessScope("u1", frozenset({"dwg-a"}), capabilities=frozenset({"admin"}))
    assert api.backfill_progress(admin) == {"looked_at": 0, "drawings_read": 0, "not_a_drawing_by_first_20_pages": 0, "failed": 0,
                                            "tags": 0, "pending": 1,
                                            # owner C.6: the drawing / P&ID document counts from the one answer, with its boundary
                                            "drawing_documents": 0, "pid_documents": 0,
                                            "kind_boundary": "Counted over the library documents you can open."}  # fmt: skip


def test_c1_a_pressure_gauge_tag_is_read(tmp_path):
    """Review A of c2645522: PG is the pressure-gauge code, never a page header to leave out."""
    assert D.kind_of("PG-101") == "instrument"
    # a PG circle over its number, on a page that names a gauge (review of e7294840: without gauge words, a PG number below 200 is
    # a page marker)
    words = [(10, 10, 22, 20, "PG"), (10, 22, 28, 32, "101"), (200, 300, 240, 310, "GAUGE")]
    assert [(t.tag, t.kind) for t in D.read_words(words)] == [("PG-101", "instrument")]


def test_c2_a_tag_on_a_document_that_is_no_drawing_is_said_to_be_on_its_page(library, tmp_path, monkeypatch):
    path = tmp_path / "spec-b.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "The pump P-101A shall have a seal.", fontsize=8)
    doc.save(str(path))
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES ('spec-b','spec-b.pdf','sha-spec-b',1,?,'ready','x',1)", (str(path),))  # fmt: skip
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('spec-b',1,'The pump P-101A shall have a seal.',10,0)")
        D.read_document(conn, "spec-b")
    monkeypatch.setattr(chat_tools.search_mod, "search", lambda *a, **k: {"hits": []})
    run = chat_tools.run_search_documents({"query": "seal of P-101A"}, allowed_document_ids=frozenset({"spec-b"}))
    place = next(s for s in run.sources_added if s["chunk_id"].startswith(highlight.TAG_CHUNK))
    assert place["section"] == "tag on page 1" and "found on page 1 at" in place["text"]



# ------------------------------------------------------------------ review of e7294840 (#2057)


def _spec(tmp_path, doc_id: str, page_texts: list[str], page_count: int | None = None) -> None:
    path = tmp_path / f"{doc_id}.pdf"
    pdf = pymupdf.open()
    for text in page_texts:
        pdf.new_page().insert_text((72, 72), text, fontsize=8)
    pdf.save(str(path))
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES (?,?,?,1,?,'ready','y',?)", (doc_id, f"{doc_id}.pdf", f"sha-{doc_id}", str(path), page_count or len(page_texts)))  # fmt: skip
        for n, t in enumerate(page_texts, 1):
            conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)", (doc_id, n, t, len(t)))


def test_r1_the_read_goes_in_slices_releasing_the_lock_and_gives_way_to_real_work(library, tmp_path, monkeypatch):
    from app import pdf_guard

    _spec(tmp_path, "big-dwg", ["P-101A V-2001 E-301", "P-102A", "P-103A"])  # three pages; one page a slice here
    monkeypatch.setattr(D, "SLICE_PAGES", 1)
    free = []

    def stop():
        free.append(pdf_guard._lock.acquire(blocking=False))  # the lock is free between slices
        if free[-1]:
            pdf_guard._lock.release()
        return len(free) >= 2  # real work arrives before the third slice

    with db.connect() as conn:
        assert D.read_document(conn, "big-dwg", should_stop=stop)["state"] == D.INTERRUPTED
        assert all(free) and len(free) == 2 and D.read_state(conn, "big-dwg") is None  # nothing kept: read again later
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) "
                     "VALUES ('new-upload','u.pdf','sha-u',1,'u.pdf','queued','z')")  # fmt: skip
        assert D.work_waiting(conn) is True
        assert D.read_document(conn, "big-dwg")["tags"] == 5  # the upload path reads the whole file, slice by slice


def test_r2_a_record_that_cannot_be_written_never_heads_the_queue_forever(library, tmp_path, monkeypatch):
    import sqlite3

    _spec(tmp_path, "pid-x", ["P-101A V-2001 E-301"])
    monkeypatch.setattr(D, "_write", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("invented")))
    with db.connect() as conn:
        assert D.read_document(conn, "pid-x")["state"] == "failed"
        assert D.read_state(conn, "pid-x")["state"] == "failed: OperationalError"
        assert "pid-x" not in D._pending(conn, limit=50)  # asked again only for a new file or read version
        assert D.backfill_progress(conn)["failed"] == 1
        monkeypatch.setattr(D, "_state_row", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("invented")))
        conn.execute("UPDATE documents SET sha256='sha-new' WHERE id='pid-x'")
        conn.commit()
        D.read_document(conn, "pid-x")
        assert "pid-x" not in D._pending(conn, limit=50)  # not even the failure recorded: set aside for an hour
    D._BACK_OFF.clear()


def test_r3_a_pg_page_marker_is_no_tag_and_a_pressure_gauge_is(tmp_path):
    markers = [(10, 10, 30, 20, "PG-12"), (40, 10, 60, 20, "PG-13")]
    assert D.read_words(markers) == []  # page markers, no gauge words on the page
    gauge = [(10, 10, 30, 20, "PG-101"), (10, 40, 60, 50, "PRESSURE"), (62, 40, 90, 50, "GAUGE")]
    assert [t.tag for t in D.read_words(gauge)] == ["PG-101"]
    assert [t.tag for t in D.read_words([(10, 10, 30, 20, "PG-205")])] == ["PG-205"]  # a high number: a gauge's own number


def test_r3_pg_markers_never_make_a_specification_look_like_a_drawing(library, tmp_path):
    _spec(tmp_path, "spec-pg", ["Section 1 general requirements PG-10 PG-11 PG-12 for the supply"])
    with db.connect() as conn:
        assert D.looks_like_drawing(conn, "spec-pg") is False


TEXT_PAGE = "General requirements for the supply of pumps."
DRAWING_PAGE = "P-101A V-2001 E-301 P-102B"  # four different tags: a strong sign on its own
WEAK_PAGE = "P-101A V-2001 E-301"  # three: one such page alone is no sign of a drawing


def test_r4_a_long_document_is_judged_by_all_its_pages(library, tmp_path):
    """6 Dec 2026 (owner's second reviewer): only the first 20 pages were looked at, so drawing pages deep inside a long document were
    never found. Every page is looked at now; a long text document is plainly "not a drawing"."""
    _spec(tmp_path, "long-spec", [TEXT_PAGE] * 25)
    with db.connect() as conn:
        while D.backfill_one(conn):
            pass
        assert D.read_state(conn, "long-spec")["state"] == D.NOT_A_DRAWING
        assert D.backfill_progress(conn)["not_a_drawing_by_first_20_pages"] == 0


def test_r4_a_drawing_page_past_page_20_is_found_and_only_it_is_read_for_lines(library, tmp_path):
    from app import pid_graph_store as S

    _spec(tmp_path, "long-contract", [TEXT_PAGE] * 22 + [DRAWING_PAGE] + [TEXT_PAGE] * 2)
    with db.connect() as conn:
        assert D.looks_like_drawing(conn, "long-contract")
        assert D.drawing_text_pages(conn, "long-contract") == [23]
        assert D.pages_to_read(conn, "long-contract") == frozenset({23})
        while D.backfill_one(conn):
            pass
        state = D.read_state(conn, "long-contract")
        assert (state["state"], state["drawing"]) == ("read", 1)
        S.read_document(conn, "long-contract")  # the line reader's own step
        assert set(S.current_pages(conn, "long-contract")) == {23}  # the 24 text pages are never read for lines


def test_r6_one_page_of_three_tags_is_no_drawing_but_two_pages_or_four_tags_are(library, tmp_path):
    _spec(tmp_path, "std-one", [TEXT_PAGE, WEAK_PAGE, TEXT_PAGE])
    _spec(tmp_path, "std-two", [TEXT_PAGE, WEAK_PAGE, TEXT_PAGE, WEAK_PAGE])
    _spec(tmp_path, "dwg-four", [TEXT_PAGE, DRAWING_PAGE])
    with db.connect() as conn:
        assert D.drawing_text_pages(conn, "std-one") == [2]  # the page passes; the document is not called a drawing by it
        assert D.looks_like_drawing(conn, "std-one") is False
        assert D.looks_like_drawing(conn, "std-two") is True
        assert D.looks_like_drawing(conn, "dwg-four") is True


def test_r6_a_confirmed_drawing_is_read_on_all_its_pages_by_the_line_reader(library, tmp_path):
    from app import pid_graph_store as S

    _spec(tmp_path, "conf", [TEXT_PAGE] * 22 + [DRAWING_PAGE] + [TEXT_PAGE] * 2)
    with db.connect() as conn:
        assert D.pages_to_read(conn, "conf") == frozenset({23})
        S.read_document(conn, "conf", drawing=True)
        assert set(S.current_pages(conn, "conf")) == set(range(1, 26))


def _confirm_drawing(conn, doc_id):
    conn.execute("INSERT OR REPLACE INTO document_kinds(document_id,kind,state,routed_at) VALUES (?,?,?,?)", (doc_id, "drawing", "confirmed", "x"))


def _class_pid(conn, doc_id):
    conn.execute("INSERT OR REPLACE INTO document_classification(document_id,doc_class,suggested_by) VALUES (?,?,?)", (doc_id, "P&ID", "test"))


@pytest.mark.parametrize("mark", [_confirm_drawing, _class_pid])
def test_r6_read_document_looks_up_the_drawing_flag_itself(library, tmp_path, mark):
    """Called WITHOUT the `drawing` argument, a confirmed drawing (or one of class P&ID) is read on all its pages."""
    from app import pid_graph_store as S

    _spec(tmp_path, "conf-auto", [TEXT_PAGE] * 22 + [DRAWING_PAGE] + [TEXT_PAGE] * 2)
    with db.connect() as conn:
        assert D.pages_to_read(conn, "conf-auto") == frozenset({23})
        mark(conn, "conf-auto")
        S.read_document(conn, "conf-auto")
        assert set(S.current_pages(conn, "conf-auto")) == set(range(1, 26))


def test_r4_a_drawing_set_is_read_for_lines_on_every_page(library, tmp_path):
    from app import pid_graph_store as S

    _spec(tmp_path, "dwg-set", [TEXT_PAGE, DRAWING_PAGE] + [TEXT_PAGE] * 23)
    with db.connect() as conn:
        assert D.pages_to_read(conn, "dwg-set") is None  # its drawing pages begin within the first 20: a drawing set
        S.read_document(conn, "dwg-set")
        assert set(S.current_pages(conn, "dwg-set")) == set(range(1, 26))  # as before


def test_r4_a_document_judged_earlier_by_its_first_20_pages_is_looked_at_again(library, tmp_path):
    _spec(tmp_path, "judged-early", [TEXT_PAGE] * 21 + [DRAWING_PAGE])
    with db.connect() as conn:
        D.ensure(conn)
        with conn:  # what the earlier rule kept for it
            D._state_row(conn, "judged-early", "sha-judged-early", 0, 0, 0, D.NOT_A_DRAWING_FIRST_PAGES, 0)
        assert "judged-early" in D._pending(conn, limit=50)
        while D.backfill_one(conn):
            pass
        state = D.read_state(conn, "judged-early")
        assert (state["state"], state["drawing"]) == ("read", 1)
        assert "judged-early" not in D._pending(conn, limit=50)


def test_r4_a_review_reads_lines_only_on_the_pages_that_pass(library, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from app import pid_graph_store as S
    from app.aim_review import pid_pages

    _spec(tmp_path, "paper-long", [TEXT_PAGE] * 22 + [DRAWING_PAGE] + [TEXT_PAGE] * 2)
    asked, real = [], S.read_file

    def read_file(path, **kw):
        asked.append(kw.get("only"))
        return real(path, **kw)

    monkeypatch.setattr(S, "read_file", read_file)
    paper = SimpleNamespace(readings={}, unread=[], parts=[])
    with db.connect() as conn:
        pid_pages.add(conn, "paper-long", paper, tmp_path / "paper-long.pdf")
    assert asked == [frozenset({23})]


def test_r6_the_later_pages_of_a_review_past_its_budget_honour_only(library, tmp_path, monkeypatch):
    """The pages left for a later reading are the pages that pass, never every page after the budget."""
    from types import SimpleNamespace

    from app import pid_graph as G
    from app import pid_graph_store as S
    from app.aim_review import pid_pages

    _spec(tmp_path, "paper-budget", [TEXT_PAGE] * 22 + [DRAWING_PAGE] + [TEXT_PAGE] * 2)
    seen = {}
    # the budget ran out after the first slice: page 23 was read, the reading goes on from page 1 of the pages that pass
    monkeypatch.setattr(S, "read_file", lambda path, **kw: (S.READING, {23: SimpleNamespace(state=G.READ)}, 1, 25))
    monkeypatch.setattr(pid_pages, "_apply", lambda paper, graphs, read, later, plain=False: seen.update(later=later))
    monkeypatch.setattr(G, "enabled", lambda: True)
    paper = SimpleNamespace(readings={}, unread=[], parts=[])
    with db.connect() as conn:
        pid_pages.add(conn, "paper-budget", paper, tmp_path / "paper-budget.pdf")
    assert seen["later"] == [23]


def test_r5_a_read_that_fails_part_way_keeps_nothing_current_and_says_where_it_stopped(library, tmp_path, monkeypatch):
    """Review of f8ca4745 (rule 4): page 3 of an invented 3-page drawing fails to load after the first slice: no tag of the earlier
    pages is kept as current, the record names the page, and every lookup counts the drawing as not read."""
    import pymupdf as P

    _spec(tmp_path, "pid-y", ["P-101A V-2001 E-301", "P-102A", "P-103A"])
    monkeypatch.setattr(D, "SLICE_PAGES", 2)
    real = P.Document.load_page

    def load(self, n, *a, **k):
        if n == 2:
            raise RuntimeError("invented broken page")
        return real(self, n, *a, **k)

    monkeypatch.setattr(P.Document, "load_page", load)
    with db.connect() as conn:
        out = D.read_document(conn, "pid-y")
        assert out["state"] == "stopped at page 3 (RuntimeError)" and out["tags"] == 0
        assert D.tags_of(conn, "pid-y") == [] and D.read_state(conn, "pid-y")["state"] == "stopped at page 3 (RuntimeError)"
        assert D.not_read_yet(conn, frozenset({"pid-y"})) == 1
        found = D.find(conn, "P-101A", frozenset({"pid-y"}))
        assert found["hits"] == [] and found["not_read_yet"] == 1
    scope = AccessScope("u1", frozenset({"pid-y"}), capabilities=frozenset())
    assert api.search_tags("P-101A", scope)["not_read_words"].startswith("1 drawing(s) not read for tags yet")


# ------------------------------------------------------------------ pages stored turned, plant-led line numbers, alarm letters


def _turned(path, turn: int):
    """An invented sheet that LOOKS the same whatever `turn` it is stored with: two circles one above the other, one with alarm letters
    at its shoulder, a line number, an equipment tag and a table's header row over its numbers. Returns (words, rotation)."""
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=1190) if turn in (90, 270) else doc.new_page(width=1190, height=842)
    page.set_rotation(turn)

    def text(x, y, s, size=8):
        page.insert_text(pymupdf.Point(x, y) * page.derotation_matrix, s, fontsize=size, rotate=turn)

    for y, letters, num in ((200, "FIC", "10101"), (400, "PIT", "10102")):
        text(300, y - 3, letters, 7)
        text(297, y + 9, num, 7)
    text(318, 200, "H", 7)
    text(318, 209, "LL", 7)
    text(500, 300, '1200-55-3"-CW-9901-4AB5C06')
    text(105, 440, "V-2001")
    for x, head, value in ((700, "PT", "501"), (716, "FT", "502"), (732, "LT", "503")):
        text(x, 600, head)
        text(x, 609, value)
    doc.save(str(path))
    with pymupdf.open(str(path)) as opened:
        return opened[0].get_text("words"), opened[0].rotation


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_a_page_stored_turned_gives_the_tags_it_shows(tmp_path, turn):
    words, rotation = _turned(tmp_path / "t.pdf", turn)
    assert rotation == turn
    tags = D.read_words(words, rotation)
    assert {t.tag for t in tags} == {"FIC-10101", "PIT-10102", '1200-55-3"-CW-9901-4AB5C06', "V-2001"}  # never the table's row
    # the rectangle stays in the frame the words came in, so the viewer's box and the drawing's lines still match it
    fic = next(t for t in tags if t.tag == "FIC-10101")
    parts = [w for w in words if w[4] in ("FIC", "10101")]
    assert fic.rect == (min(w[0] for w in parts), min(w[1] for w in parts), max(w[2] for w in parts), max(w[3] for w in parts))


@pytest.mark.parametrize("word", ['1200-55-3"-CW-9901-4AB5C06', '55-2"-C-9902-6XY7Z08', "1200-55-FL-9903-6XY7Z08", '6"-P-1001-A1A', "2-CW-2003-B1"])
def test_a_line_number_is_read_with_or_without_its_plant_and_unit(word):
    assert D.kind_of(word) == "line"


@pytest.mark.parametrize("word", ["1200-PID-9904-8001-001", "1300-55-CN-9905-0001", "123456Z-1200-PID-9904", "1200-99-S-0102A", "2026-12-24", '1200-55-2"-DWG-9901-4AB5C06',
                                  "1200-PID-9904-REV1", "1200-PID-9904-001A", "1200-55-CN-9905-0001A", "1200-55-DS-9905-SHT1",
                                  "10-20-SAE-1045-4140H", "12-34-ABC-123456-7X9Z", "55-99-FIC-10101-LOOP1"])
def test_a_document_number_a_date_or_an_equipment_number_is_no_line(word):
    assert D.kind_of(word) != "line"


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_every_reader_is_told_how_the_page_is_turned(library, tmp_path, monkeypatch, turn):
    """Not only `read_words`: the tag store, the line reader and the page reader each hand it the page's own rotation."""
    from app import pid_graph, pid_reading

    library("turned")
    _turned(tmp_path / "turned.pdf", turn)
    with db.connect() as conn:
        D.read_document(conn, "turned")
        stored = {r[0] for r in conn.execute("SELECT tag FROM drawing_tags WHERE document_id = 'turned'")}
    assert {"FIC-10101", "PIT-10102"} <= stored
    _rect, _words, tags, _graph = pid_reading._page_facts(tmp_path / "turned.pdf", 1, False)
    assert {"FIC-10101", "PIT-10102"} <= {t.tag for t in tags}
    turns = []
    real = D.read_words
    monkeypatch.setattr(D, "read_words", lambda words, turn=0: turns.append(turn) or real(words, turn))
    with pymupdf.open(str(tmp_path / "turned.pdf")) as doc:
        raw = pid_graph.raw_page(doc[0])
    assert raw["turn"] == turn
    turns.clear()
    pid_graph.graph_of({**raw, "items": pid_graph.MIN_VECTOR_ITEMS, "paths": []})
    assert turns == [turn]


@pytest.mark.parametrize(("heads", "value_under"), [(("HH", "H", "L", "LL"), 3), (("FT", "H", "L"), 0), (("SIZE", "LL", "H"), 1)])
def test_a_table_with_alarm_columns_and_one_value_gives_no_tag(heads, value_under):
    words = [(100 + 20 * i, 100, 112 + 20 * i, 108, h) for i, h in enumerate(heads)]
    x = words[value_under][0]
    assert D.read_words([*words, (x, 110, x + 12, 118, "150")]) == []


def test_an_alarm_level_never_takes_the_number_of_the_circle_it_stands_beside():
    words = [(100, 100, 114, 107, "PIT"), (118, 104, 126, 109, "LL"), (98, 110, 118, 117, "10102")]
    assert [t.tag for t in D.read_words(words)] == ["PIT-10102"]


def test_two_circles_close_together_with_alarm_levels_between_them_are_both_read():
    def row(y, *w):
        return [(x, y, x + 3 * len(t), y + 6, t) for x, t in w]

    words = row(100, (104, "AI"), (115, "H"), (132, "PI"), (143, "H")) + row(107, (100, "10101"), (117, "L"), (128, "10102"), (145, "L"))
    assert {t.tag for t in D.read_words(words)} == {"AI-10101", "PI-10102"}
