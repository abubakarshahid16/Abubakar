"""Drawing and sketch pages read as pictures by the connected Claude app at ingestion and in idle time (owner order, 2 Dec 2026:
"Every page that is mainly a drawing or sketch ... must be read as a picture by the Claude app at ingestion, and the picture reading
stored with its page, so chat, TQ and reviews can use it. Back-fill existing documents.").

Acceptance points (invented PDFs made here, a thread plays the Claude app, no network, no Claude API, USD 0):
  P1 which pages: a sketch drawn as lines and a scanned picture are read; a page of plain text is not;
  P2 a pass: the consent record first (who, why, ids only), then one request at a time through the app (never the API), each
     reading stored with its page as a page_picture part, method claude_mcp; part_search finds it labelled "picture reading,
     page N"; the review's page view says "read as a picture"; a page read is never asked again;
  P3 no app connected: nothing is sent and the pages say "not read yet (Claude app not connected)";
  P4 the gate: a blocked file, a document nobody may open, an unfiled query attachment are never handed over;
  P5 bounds: the automatic page limit per document (the next pages on an administrator's "read now"), giving way to any other
     request waiting for the app; the background line picks new documents and back-fills;
  P6 the way-back switch.
"""

from __future__ import annotations

import json
import threading
import time

import pymupdf
import pytest

from app import claude_host, part_search
from app import document_parts as DP
from app import drawing_pictures as DPIC
from app.aim_review import figure_pages, host_queue
from app.config import settings
from tests.test_aim_method_helpers import _doc, open_aim_db

SKETCH_TEXT = "Invented datasheet sheet 2: nozzle sketch. See notes."
PLAIN = (
    "An invented paragraph of plain text only, long enough to be a page of words and nothing else at all. "
    * 2
)
READING = "Invented reading: vessel V-901 with nozzles N1 (2 in, 150#) and N2; level LT-901; notes not readable."


def _sketch(page):
    page.insert_text((40, 60), SKETCH_TEXT, fontsize=9)
    for i in range(40):  # a sketch: many slanted strokes (a table's rules are level)
        page.draw_line((100 + i * 5, 200), (140 + i * 5, 320))
    page.draw_circle((300, 420), 40)


def _scan(page):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 80), 0)
    pix.clear_with(200)
    page.insert_image(page.rect, pixmap=pix)


def _plain(page):
    page.insert_text((40, 60), PLAIN[:90], fontsize=9)
    page.insert_text((40, 80), PLAIN[90:180], fontsize=9)


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


@pytest.fixture
def lane(tmp_path, monkeypatch):
    root = tmp_path / "mcp_lane"
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "library_pictures_enabled", True)
    monkeypatch.setattr(claude_host, "queue_dir", lambda data_dir=None: root)
    monkeypatch.setattr(DPIC, "_paused_until", 0.0)
    host_queue.touch_alive(root)
    return root


def _paper(conn, tmp_path, makers, doc="doc_dp1", filename=None):
    path = tmp_path / f"{doc}.pdf"
    pdf = pymupdf.open()
    for make in makers:
        make(pdf.new_page())
    pdf.save(str(path))
    with pymupdf.open(str(path)) as opened:
        texts = {i + 1: p.get_text() for i, p in enumerate(opened)}
    with conn:
        _doc(conn, doc, filename or f"{doc}.pdf", "CONTRACTOR_SUBMITTAL", texts)
        conn.execute(
            "UPDATE documents SET stored_path = ? WHERE id = ?", (str(path), doc)
        )
    return doc


def _app(root, seen, answer=None):
    """A thread playing the connected Claude app: every request is kept (with its pictures) and answered."""
    stop = threading.Event()
    reply = answer or {"kind": "drawing", "reading": READING, "not_understood": ""}

    def loop():
        while not stop.is_set():
            req = host_queue.next_request(root)
            if req is None:
                time.sleep(0.02)
                continue
            seen.append({**req, "_images": host_queue.images_of(root, req)})
            host_queue.submit_answer(
                root, req["id"], json.dumps(reply), "invented-model"
            )

    threading.Thread(target=loop, daemon=True).start()
    return stop


def _consents(conn, doc):
    DPIC.ensure(conn)
    return [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM picture_reading_consent WHERE document_id = ?", (doc,)
        )
    ]


def _pages(conn, doc):
    return {r["page_no"]: r for r in DP.of(conn, doc) if r["kind"] == figure_pages.KIND}


def test_p1_the_sketch_and_the_scan_are_drawing_pages_and_plain_text_is_not(
    aim_db, tmp_path
):
    doc = _paper(aim_db, tmp_path, [_plain, _sketch, _scan])
    path = tmp_path / f"{doc}.pdf"
    pages = {1: PLAIN[:180], 2: SKETCH_TEXT, 3: ""}
    assert [n for n, _why in figure_pages.candidates(aim_db, doc, path, pages)] == [
        2,
        3,
    ]


def test_p2_a_pass_records_consent_then_reads_each_drawing_page_through_the_app(
    aim_db, tmp_path, lane
):
    doc = _paper(aim_db, tmp_path, [_plain, _sketch, _scan])
    seen = []
    stop = _app(lane, seen)
    try:
        got = DPIC.read_document(doc)
    finally:
        stop.set()
    assert got == {"page_picture read": 2}, [
        (r["page_no"], r["reason"]) for r in DP.of(aim_db, doc)
    ]
    assert len(seen) == 2 and all(
        r["lane"] == host_queue.TASK_LANE and r["feature"] == claude_host.LIBRARY
        for r in seen
    )
    assert all(
        len(r["_images"]) == 1 for r in seen
    )  # each page handed over as a picture
    assert (
        DPIC.DRAWING_NOTE in seen[0]["instructions"]
        and "nozzles" in seen[0]["instructions"]
    )
    consents = _consents(aim_db, doc)
    assert [(c["who"], c["why"]) for c in consents] == [
        ("sign-in off", DPIC.WHY_INGESTION)
    ]
    assert set(consents[0]) == {
        "id",
        "document_id",
        "user_id",
        "who",
        "why",
        "created_at",
    }  # ids only, never a title or text
    stored = _pages(aim_db, doc)
    assert {n: (r["state"], r["method"]) for n, r in stored.items()} == {
        2: (DP.READ, DP.CLAUDE_MCP),
        3: (DP.READ, DP.CLAUDE_MCP),
    }
    assert all(
        READING in r["text"] for r in stored.values()
    )  # the app's reading, kept with its page
    hits = part_search.search(aim_db, "nozzles N1 vessel", {doc})
    assert (
        hits
        and hits[0]["label"]
        == "[picture reading, page 2, AI reading of the picture, to be checked]"
    )
    assert hits[0]["origin"] == part_search.AI_INTERPRETATION
    seen.clear()
    stop = _app(lane, seen)
    try:
        assert DPIC.read_document(doc) == {}  # a page read is never asked again
    finally:
        stop.set()
    assert seen == []
    assert doc not in DPIC.pending(
        aim_db, 100
    )  # the document's pass is done for this file


def test_p2_the_page_view_says_read_as_a_picture():
    from app import aim_review_pages as AP

    assert (
        AP.HOW_WORDS[AP.PICTURE]
        == "read as a picture (AI reading of the picture, to be checked)"
    )
    assert (
        AP._how(3, {"text": {}, "native": {}, "ocr": {}, "pictures": {3}, "tags": {}})
        == AP.PICTURE
    )


def test_p3_with_no_app_connected_nothing_is_sent_and_the_pages_say_not_read_yet(
    aim_db, tmp_path, lane
):
    doc = _paper(aim_db, tmp_path, [_plain, _sketch])
    (lane / "alive").write_text(
        "0", encoding="utf-8"
    )  # the app's heartbeat is long gone
    assert claude_host.ready(claude_host.LIBRARY)[0] is False
    got = DPIC.read_document(doc)
    assert (
        got["waiting"] == claude_host.WHY["not_connected"]
        and got["pages marked not read yet"] == 1
    )
    assert (
        _pages(aim_db, doc)[2]["state"] == DP.REFUSED
        and _pages(aim_db, doc)[2]["reason"] == DPIC.NOT_CONNECTED
    )
    assert (
        _consents(aim_db, doc) == []
    )  # nothing was handed over, so nothing was consented
    assert host_queue.pending(lane) == []


def test_p4_a_blocked_file_is_never_handed_over(aim_db, tmp_path, lane):
    from tests.test_wp007_tq_material import _mark

    doc = _paper(
        aim_db, tmp_path, [_sketch], doc="doc_marked", filename="invented-marked.pdf"
    )
    _mark("invented-marked")
    seen = []
    stop = _app(lane, seen)
    try:
        assert DPIC.read_document(doc) == {
            "skipped": "blocked: never handed to the Claude app"
        }
    finally:
        stop.set()
    assert seen == [] and _consents(aim_db, doc) == []


def test_p4_the_apps_own_send_gate_is_asked_for_every_request(
    aim_db, tmp_path, lane, monkeypatch
):
    from app import claude_approved

    doc = _paper(aim_db, tmp_path, [_sketch])
    monkeypatch.setattr(
        claude_approved, "refusal", lambda: ("not_approved", "invented refusal")
    )
    seen = []
    stop = _app(lane, seen)
    try:
        got = DPIC.read_document(doc)
    finally:
        stop.set()
    assert (
        got["refused"] == "the send gate refused it" and seen == []
    )  # refused before anything was written
    assert _pages(aim_db, doc)[1]["reason"] == DPIC.REFUSED_WORDS
    assert doc not in DPIC.pending(aim_db, 100)  # not asked again for this file


def test_p4_a_document_nobody_may_open_or_an_unfiled_attachment_is_never_read(
    aim_db, tmp_path, lane, monkeypatch
):
    from app import access

    doc = _paper(aim_db, tmp_path, [_sketch])
    monkeypatch.setattr(
        access, "_unfiled_attachments", lambda: frozenset({doc})
    )  # a query attachment nobody filed
    assert DPIC.read_document(doc)["skipped"].startswith("no one who may open")
    monkeypatch.setattr(access, "_unfiled_attachments", lambda: frozenset())
    monkeypatch.setattr(
        settings, "auth_mode", "required"
    )  # sign-in on: the uploader has no grant to it, nor any admin
    assert DPIC.who(aim_db, doc) is None
    assert DPIC.who(aim_db, doc, "invented-user") is None
    assert _consents(aim_db, doc) == []


def test_p5_the_automatic_limit_per_document_and_the_administrators_read_now(
    aim_db, tmp_path, lane, monkeypatch
):
    monkeypatch.setattr(figure_pages, "MAX_PAGES", 1)
    doc = _paper(aim_db, tmp_path, [_sketch, _scan])
    seen = []
    stop = _app(lane, seen)
    try:
        assert DPIC.read_document(doc) == {
            "page_picture read": 1,
            "page_picture refused": 1,
        }
        assert _pages(aim_db, doc)[2]["reason"] == DPIC.PAST_LIMIT
        assert doc not in DPIC.pending(
            aim_db, 100
        )  # the automatic line is done with it
        assert DPIC.read_document(doc, why=DPIC.WHY_ASKED) == {
            "page_picture read": 1
        }  # read now: the next page
    finally:
        stop.set()
    assert len(seen) == 2 and [c["why"] for c in _consents(aim_db, doc)] == [
        DPIC.WHY_INGESTION,
        DPIC.WHY_ASKED,
    ]


def test_p5_it_gives_way_to_any_other_request_waiting_for_the_app(
    aim_db, tmp_path, lane
):
    doc = _paper(aim_db, tmp_path, [_sketch])
    host_queue._write_atomic(
        lane / "requests" / "0000000000001-0001-review.json",
        {"id": "0000000000001-0001-review", "lane": "review"},
    )
    got = DPIC.read_document(doc)
    assert "waiting" in got and _consents(aim_db, doc) == []
    assert doc in DPIC.pending(aim_db, 100)  # tried again later


def test_p5_the_background_line_reads_new_documents_and_back_fills(
    aim_db, tmp_path, lane, monkeypatch
):
    old = _paper(aim_db, tmp_path, [_sketch], doc="doc_old")
    assert (
        DPIC.auto_on() is False
    )  # off by default (owner, 2 Dec 2026: the full back-fill after the allowance reset)
    with aim_db:
        DPIC.ensure(aim_db)
    assert DPIC._next() is None  # nothing is picked while the automatic lines are off
    monkeypatch.setattr(settings, "library_pictures_auto_enabled", True)
    seen = []
    stop = _app(lane, seen)
    try:
        DPIC.on_indexed(
            "doc_new_missing"
        )  # queued: a document that is not there is skipped, the line goes on
        deadline = time.monotonic() + 10
        while (
            time.monotonic() < deadline
            and _pages(aim_db, old).get(1, {}).get("state") != DP.READ
        ):
            time.sleep(0.05)
    finally:
        DPIC.stop()
        stop.set()
    assert _pages(aim_db, old)[1]["state"] == DP.READ  # back-filled in idle time
    assert [c["why"] for c in _consents(aim_db, old)] == [DPIC.WHY_BACKFILL]


def test_p6_the_way_back_switch_and_never_the_claude_api(
    aim_db, tmp_path, lane, monkeypatch
):
    doc = _paper(aim_db, tmp_path, [_sketch])
    monkeypatch.setattr(settings, "library_pictures_enabled", False)
    assert DPIC.read_document(doc) == {
        "skipped": "reading drawing pages as pictures is switched off"
    }
    assert (
        DPIC.enqueue(doc) is False and claude_host.lane_on(claude_host.LIBRARY) is False
    )
    monkeypatch.setattr(settings, "library_pictures_enabled", True)
    monkeypatch.setattr(
        settings, "aim_mcp_host_enabled", False
    )  # the MCP lane off: nothing goes anywhere, never the API instead
    assert DPIC.read_document(doc) == {
        "waiting": claude_host.WHY["switched_off"],
        "pages marked not read yet": 0,
    }
    assert _consents(aim_db, doc) == []


def test_p4_the_document_is_consented_for_the_app_only_not_by_the_owners_cloud_list(
    aim_db, tmp_path, lane, monkeypatch
):
    """With the owner's approved list enforced, a library document NOT on it still goes to the connected app (owner decisions of
    1 Dec 2026 21:43 / 21:45 PKT): its consent is the picture-reading lane's, inside an app request only."""
    from app import claude_app_lane, claude_approved

    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    doc = _paper(aim_db, tmp_path, [_sketch], doc="doc_not_listed")
    with claude_approved.carrying({doc}):
        assert (
            claude_approved.refusal() is not None
        )  # not on the owner's list: refused on its own
        with claude_app_lane.library_documents({doc}):
            assert (
                claude_approved.refusal() is not None
            )  # consented only inside a request to the app
            with claude_app_lane.app_request():
                assert claude_approved.refusal() is None
    seen = []
    stop = _app(lane, seen)
    try:
        assert DPIC.read_document(doc) == {"page_picture read": 1}
    finally:
        stop.set()


def test_p5_ingestion_only_queues_it_and_the_administrators_read_now_route(
    aim_db, tmp_path, monkeypatch
):
    from fastapi.testclient import TestClient

    from app import ingest
    from app.main import app

    doc = _paper(aim_db, tmp_path, [_sketch])
    queued = []
    monkeypatch.setattr(
        DPIC, "kick", lambda: queued.append("kick")
    )  # the line itself is its own test's
    monkeypatch.setattr(DPIC, "_queue", {})
    import inspect

    assert "_queue_drawing_pictures(doc_id)" in inspect.getsource(
        ingest
    )  # called when a document is ready
    # on the ingestion worker's line: queued, never read there; and only while the automatic lines are on
    ingest._queue_drawing_pictures(doc)
    assert DPIC._queue == {} and queued == []
    monkeypatch.setattr(settings, "library_pictures_auto_enabled", True)
    ingest._queue_drawing_pictures(doc)
    assert DPIC._queue == {doc: (DPIC.WHY_INGESTION, None, None)} and queued == ["kick"]
    monkeypatch.setattr(settings, "library_pictures_auto_enabled", False)
    client = TestClient(app)
    got = client.post(
        f"/api/library/drawing-pictures/{doc}/read", json={"pages": [3, 1, 3]}
    ).json()
    assert got["queued"] is True and got["pages"] == [
        1,
        3,
    ]  # the administrator's read-now works with the automatic lines off
    assert DPIC._queue[doc] == (DPIC.WHY_ASKED, None, frozenset({1, 3}))
    assert (
        client.post(f"/api/library/drawing-pictures/{doc}/read").json()["pages"] is None
    )  # no body: the drawing pages
    assert (
        client.post("/api/library/drawing-pictures/no-such-document/read").status_code
        == 404
    )
    progress = client.get("/api/library/drawing-pictures/progress").json()
    assert progress["waiting_in_queue"] == 1 and "passes" in progress


# ------------------------------------------------------------------ live-shaped: the client's drawings are pictures in forms, or dense


def _form_with_pasted_pid(page):
    """A query form (text and a ruled table) whose P&ID is a RASTER picture pasted into it: the code's line reader sees only the
    form; the picture lane reads the drawing."""
    page.insert_text(
        (40, 50),
        "Invented technical query form TQ-90012: see the marked-up P&ID below.",
        fontsize=9,
    )
    for r in range(10):
        page.draw_rect(pymupdf.Rect(40, 60 + r * 9, 560, 69 + r * 9))
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 300, 200), 0)
    pix.clear_with(230)
    page.insert_image(
        pymupdf.Rect(40, 160, 560, 560), pixmap=pix
    )  # the pasted P&ID: about half the page


def _form_text_only(page):
    page.insert_text(
        (40, 50),
        "Invented form page of a document classed P&ID: answers continued from the previous page.",
        fontsize=9,
    )
    for r in range(10):
        page.draw_rect(pymupdf.Rect(40, 60 + r * 9, 560, 69 + r * 9))


def test_live_a_form_with_a_pasted_pid_picture_goes_to_the_picture_lane_and_chat_and_the_page_view_show_it(
    aim_db, tmp_path, lane
):
    from app import chat_tools, pid_graph, pid_graph_store

    doc = _paper(
        aim_db, tmp_path, [_form_with_pasted_pid, _form_text_only], doc="doc_tq_form"
    )
    aim_db.execute(
        "UPDATE document_classification SET doc_class = 'P&ID' WHERE document_id = ?",
        (doc,),
    )
    aim_db.commit()
    pid_graph_store.read_document(
        aim_db, doc
    )  # what live holds: the line reader finds no P&ID on either page
    assert {
        n: g.state for n, g in pid_graph_store.current_pages(aim_db, doc).items()
    } == {1: pid_graph.NOT_PID, 2: pid_graph.NOT_PID}
    assert DPIC.drawing_pages(aim_db, doc) == {
        1: DPIC.WHY_CLASS,
        2: DPIC.WHY_CLASS,
    }  # its class sends every page
    seen = []
    stop = _app(lane, seen)
    try:
        assert DPIC.read_document(doc) == {"page_picture read": 2}
    finally:
        stop.set()
    assert (
        "flow arrows" in seen[0]["instructions"]
        and "line numbers" in seen[0]["instructions"]
    )
    said = chat_tools.picture_readings(frozenset({doc}), document_id=doc, pages={1})
    assert said and said[0]["text"].startswith(
        "[picture reading, page 1, AI reading of the picture, to be checked]"
    )
    from app import aim_review_pages as AP

    lib = AP._library(aim_db, doc)
    assert (
        AP._how(1, lib) in (AP.TEXT_LAYER, AP.PICTURE) and 1 in lib["pictures"]
    )  # the page view knows it was read as a picture


def test_live_the_pasted_picture_alone_makes_a_form_page_a_drawing_page(
    aim_db, tmp_path
):
    doc = _paper(
        aim_db, tmp_path, [_form_with_pasted_pid, _form_text_only], doc="doc_tq_form2"
    )
    pages = {
        1: "Invented technical query form TQ-90012: see the marked-up P&ID below.",
        2: "Invented form page continued.",
    }
    assert figure_pages.candidates(aim_db, doc, tmp_path / f"{doc}.pdf", pages) == [
        (1, figure_pages.IMAGE)
    ]


def test_live_a_page_too_dense_for_the_line_reader_goes_to_the_picture_lane_without_being_measured_again(
    aim_db, tmp_path, lane, monkeypatch
):
    from app import pid_graph, pid_graph_store

    doc = _paper(aim_db, tmp_path, [_plain, _sketch], doc="doc_dense")
    monkeypatch.setattr(
        pid_graph, "MAX_ITEMS", 5
    )  # page 2 stands for a CAD sheet past the line reader's cap
    pid_graph_store.read_document(aim_db, doc)
    assert pid_graph_store.current_pages(aim_db, doc)[2].state == pid_graph.TOO_DENSE
    assert DPIC.drawing_pages(aim_db, doc) == {2: DPIC.WHY_DENSE}
    measured = []
    real = figure_pages._why
    monkeypatch.setattr(
        figure_pages,
        "_why",
        lambda page, *a, **k: measured.append(page.number + 1) or real(page, *a, **k),
    )
    seen = []
    stop = _app(lane, seen)
    try:
        assert DPIC.read_document(doc) == {"page_picture read": 1}
    finally:
        stop.set()
    assert (
        measured == [1] and _pages(aim_db, doc)[2]["state"] == DP.READ
    )  # the dense page was read, never measured


# ------------------------------------------------------------------ an administrator's chosen pages; large and dense sheets in parts


def test_admin_chosen_pages_are_read_even_a_page_the_finder_would_not_choose_and_only_those(
    aim_db, tmp_path, lane
):
    doc = _paper(aim_db, tmp_path, [_plain, _sketch, _scan], doc="doc_chosen")
    seen = []
    stop = _app(lane, seen)
    try:
        assert DPIC.read_document(doc, why=DPIC.WHY_ASKED, pages=frozenset({1, 2})) == {
            "page_picture read": 2
        }
    finally:
        stop.set()
    assert sorted(_pages(aim_db, doc)) == [
        1,
        2,
    ]  # the plain page 1 was chosen and read; the scan on page 3 was not asked


def test_tiles_cover_a_sheet_with_overlap_and_a_bounded_count():
    import pymupdf as fitz

    a1 = DPIC.tiles(fitz.Rect(0, 0, 2384, 1684))
    assert len(a1) == 12  # 4 x 3 parts of about 700 points
    assert (
        a1[0][0] == 0 and a1[0][1] == 0 and a1[-1][2] == 2384 and a1[-1][3] == 1684
    )  # the whole sheet
    assert (
        a1[0][2] > a1[1][0]
    )  # neighbours overlap: a tag cut at one edge is whole in the next part
    assert (
        len(DPIC.tiles(fitz.Rect(0, 0, 4768, 3368))) <= DPIC.MAX_TILES
    )  # an A0 sheet: still bounded
    assert len(DPIC.tiles(fitz.Rect(0, 0, 595, 842))) == 2


def _a1_sheet(page):
    page.insert_text(
        (60, 60),
        "Invented A1 drawing sheet: process and instrument diagram, unit 9.",
        fontsize=12,
    )
    for i in range(60):
        page.draw_line((200 + i * 30, 300), (260 + i * 30, 900))
    page.draw_circle((1200, 800), 30)


def test_a_large_sheet_is_read_in_overlapping_parts_at_good_resolution_and_kept_as_one_reading_per_page(
    aim_db, tmp_path, lane
):
    path = tmp_path / "doc_a1.pdf"
    pdf = pymupdf.open()
    _a1_sheet(pdf.new_page(width=2384, height=1684))
    pdf.save(str(path))
    with aim_db:
        _doc(
            aim_db,
            "doc_a1",
            "doc_a1.pdf",
            "CONTRACTOR_SUBMITTAL",
            {1: "Invented A1 drawing sheet: process and instrument diagram, unit 9."},
        )
        aim_db.execute(
            "UPDATE documents SET stored_path = ? WHERE id = 'doc_a1'", (str(path),)
        )
        aim_db.execute(
            "UPDATE document_classification SET doc_class = 'P&ID' WHERE document_id = 'doc_a1'"
        )
    seen = []
    stop = _app(lane, seen)
    try:
        assert DPIC.read_document("doc_a1") == {"page_picture read": 1}
    finally:
        stop.set()
    assert len(seen) == 12  # one request a part
    assert (
        "PART 1 of 12 of page 1" in seen[0]["instructions"]
        and "overlap" in seen[0]["instructions"]
    )
    import io

    from PIL import Image

    width = Image.open(io.BytesIO(seen[0]["_images"][0])).size[0]
    assert (
        width >= 1300
    )  # about 700 points at 150 dpi: small tags stay readable (a whole A1 page at one image would not)
    row = _pages(aim_db, "doc_a1")[1]
    assert row["state"] == DP.READ and row["reason"] == "read in 12 parts"
    assert (
        row["text"].startswith("[part 1 of 12: x 0-")
        and row["text"].count("[part ") == 12
        and READING in row["text"]
    )


def test_a_dense_sheet_is_read_in_parts_and_a_stop_leaves_it_for_later(
    aim_db, tmp_path, lane, monkeypatch
):
    from app import pid_graph, pid_graph_store

    doc = _paper(aim_db, tmp_path, [_plain, _sketch], doc="doc_dense_parts")
    monkeypatch.setattr(pid_graph, "MAX_ITEMS", 5)
    pid_graph_store.read_document(aim_db, doc)
    seen = []
    stop = _app(lane, seen)
    try:
        assert DPIC.read_document(doc) == {"page_picture read": 1}
    finally:
        stop.set()
    assert (
        len(seen) == 2 and _pages(aim_db, doc)[2]["reason"] == "read in 2 parts"
    )  # an A4 sheet: two parts
    calls = []
    with aim_db:
        aim_db.execute("DELETE FROM document_parts WHERE document_id = ?", (doc,))
    monkeypatch.setattr(
        DPIC, "others_waiting", lambda: bool(calls) or calls.append(1) or False
    )  # another request arrives
    seen.clear()
    stop = _app(lane, seen)
    try:
        DPIC.read_document(doc)
    finally:
        stop.set()
    assert (
        _pages(aim_db, doc)[2]["state"] == DP.REFUSED
        and _pages(aim_db, doc)[2]["reason"] == DPIC.WHY_LATER
    )


# ------------------------------------------------------------------ review of 1ceeb0d0 (reviewers A and B): one test per item


def _a1_doc(conn, tmp_path, doc="doc_a1b"):
    path = tmp_path / f"{doc}.pdf"
    pdf = pymupdf.open()
    _a1_sheet(pdf.new_page(width=2384, height=1684))
    pdf.save(str(path))
    with conn:
        _doc(
            conn,
            doc,
            f"{doc}.pdf",
            "CONTRACTOR_SUBMITTAL",
            {1: "Invented A1 drawing sheet: process and instrument diagram, unit 9."},
        )
        conn.execute(
            "UPDATE documents SET stored_path = ? WHERE id = ?", (str(path), doc)
        )
        conn.execute(
            "UPDATE document_classification SET doc_class = 'P&ID' WHERE document_id = ?",
            (doc,),
        )
    return doc


def test_b1_a_sheet_whose_parts_all_fail_is_never_stored_as_read(
    aim_db, tmp_path, lane, monkeypatch
):
    doc = _a1_doc(aim_db, tmp_path)
    monkeypatch.setattr(
        DPIC, "_tile_png", lambda path, n, box: (None, (0.0, 0.0, 2384.0, 1684.0))
    )
    assert DPIC.read_document(doc) == {"page_picture not_readable": 1}
    row = _pages(aim_db, doc)[1]
    assert (
        row["state"] == DP.NOT_READABLE and row["text"] == ""
    )  # never "read in 12 parts"
    assert part_search.search(aim_db, "drawing sheet", {doc}) == []


def test_b1_a_sheet_read_only_in_part_says_so_in_its_reason_on_the_page_view_and_in_chat(
    aim_db, tmp_path, lane, monkeypatch
):
    from app import aim_review_pages as AP
    from app import chat_tools

    doc = _a1_doc(aim_db, tmp_path, doc="doc_a1c")
    real = DPIC._tile_png
    monkeypatch.setattr(
        DPIC,
        "_tile_png",
        lambda path, n, box: (
            (None, real(path, n, box)[1])
            if box[0] == 0 and box[1] == 0
            else real(path, n, box)
        ),
    )
    seen = []
    stop = _app(lane, seen)
    try:
        assert DPIC.read_document(doc) == {"page_picture read": 1}
    finally:
        stop.set()
    assert (
        len(seen) == 11
        and _pages(aim_db, doc)[1]["reason"] == "read in 12 parts, 1 not read"
    )
    lib = AP._library(aim_db, doc)
    assert lib["partly"] == {1: "read in 12 parts, 1 not read"}
    said = chat_tools.picture_readings(frozenset({doc}), document_id=doc)
    assert said[0]["text"].startswith(
        "[picture reading, page 1, AI reading of the picture, to be checked; read in 12 parts, 1 not read]"
    )


def test_b2_a_pass_asks_nothing_more_after_the_app_leaves_a_request_unanswered(
    aim_db, tmp_path, lane, monkeypatch
):
    path = (
        tmp_path / "doc_a1d.pdf"
    )  # two A1 sheets (each read in parts) and an A4 sketch (read whole), classed P&ID
    pdf = pymupdf.open()
    _a1_sheet(pdf.new_page(width=2384, height=1684))
    _a1_sheet(pdf.new_page(width=2384, height=1684))
    _sketch(pdf.new_page())
    pdf.save(str(path))
    with aim_db:
        _doc(
            aim_db,
            "doc_a1d",
            "doc_a1d.pdf",
            "CONTRACTOR_SUBMITTAL",
            {1: "Invented A1 sheet.", 2: "Invented A1 sheet.", 3: SKETCH_TEXT},
        )
        aim_db.execute(
            "UPDATE documents SET stored_path = ? WHERE id = 'doc_a1d'", (str(path),)
        )
        aim_db.execute(
            "UPDATE document_classification SET doc_class = 'P&ID' WHERE document_id = 'doc_a1d'"
        )
    doc = "doc_a1d"
    asked = []

    def silent(self, packet, cancel=None):
        asked.append(packet.step)
        raise claude_host.HostRefused(
            "claude_mcp: the connected Claude app did not answer in time"
        )

    monkeypatch.setattr(claude_host.HostProvider, "reason", silent)
    other = _paper(aim_db, tmp_path, [_sketch, _scan], doc="doc_two_pages")
    got = DPIC.read_document(doc)
    # one part asked, then nothing more: not the other parts, not the second sheet, not the A4 page
    assert len(asked) == 1 and got.get("paused")
    assert {r["state"] for r in _pages(aim_db, doc).values()} == {DP.REFUSED}
    monkeypatch.setattr(DPIC, "_paused_until", 0.0)
    asked.clear()
    DPIC.read_document(other)
    assert (
        len(asked) == 1
    )  # the whole-page reader stops at the first unanswered page too


def test_b3_a_page_too_slow_for_the_line_reader_is_too_many_lines(monkeypatch):
    from app import pid_graph
    from tests.test_pid_graph import _dense_cad_sheet

    monkeypatch.setattr(pid_graph, "GRAPH_SECONDS", 0.0)  # the time cap reached at once
    sheet = pymupdf.open()
    page = sheet.new_page(width=2384, height=1684)
    _dense_cad_sheet(page, n=5_000)
    assert (
        pid_graph.read_page(page).state == pid_graph.TOO_DENSE
    )  # it goes to the picture lane


def test_b4_an_administrators_stop_and_a_disconnect_stop_a_pass(
    aim_db, tmp_path, lane, monkeypatch
):
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setattr(DPIC, "kick", lambda: None)
    monkeypatch.setattr(DPIC, "_queue", {"doc-x": (DPIC.WHY_ASKED, None, None)})
    got = TestClient(app).post("/api/library/drawing-pictures/stop").json()
    assert got["stopped"] is True and DPIC._queue == {}  # what was queued is dropped
    doc = _a1_doc(aim_db, tmp_path, doc="doc_a1e")
    seen = []
    stop = _app(lane, seen)
    try:
        (lane / "disconnect").write_text("1", encoding="utf-8")  # Settings, Disconnect
        assert "waiting" in DPIC.read_document(doc) and seen == []
    finally:
        stop.set()


def test_b5_a_text_page_is_not_sent_unless_an_administrator_chose_it_also_in_a_class_document(
    aim_db, tmp_path, lane
):
    def text_with_a_few_strokes(page):
        for i in range(60):
            page.insert_text(
                (40, 40 + i * 12),
                "Invented clause text of a long answer page, continued line after line. "
                * 2,
                fontsize=6,
            )
        for i in range(
            30
        ):  # a few slanted strokes: enough for the page finder, far too few for a drawing
            page.draw_line((40 + i * 4, 780), (60 + i * 4, 820))

    doc = _paper(
        aim_db, tmp_path, [text_with_a_few_strokes, _sketch], doc="doc_textual"
    )
    aim_db.execute(
        "UPDATE pages SET char_count = 9000 WHERE document_id = ? AND page_no = 1",
        (doc,),
    )
    aim_db.execute(
        "UPDATE document_classification SET doc_class = 'P&ID' WHERE document_id = ?",
        (doc,),
    )
    aim_db.commit()
    assert DPIC.text_pages(aim_db, doc, tmp_path / f"{doc}.pdf") == {1}
    seen = []
    stop = _app(lane, seen)
    try:
        assert DPIC.read_document(doc) == {"page_picture read": 1}
        assert sorted(_pages(aim_db, doc)) == [
            2
        ]  # the class did not send the text page
        assert DPIC.read_document(doc, why=DPIC.WHY_ASKED, pages=frozenset({1})) == {
            "page_picture read": 1
        }  # chosen: read
    finally:
        stop.set()


def test_b6_the_line_ends_when_nothing_is_asked_and_a_stop_then_read_now_is_never_stranded(
    aim_db, tmp_path, lane, monkeypatch
):
    assert DPIC.auto_on() is False
    monkeypatch.setattr(DPIC, "_thread", None)
    DPIC.kick()
    assert (
        DPIC._thread is None
    )  # the automatic lines off and nothing asked: no line is started
    doc = _paper(aim_db, tmp_path, [_sketch], doc="doc_stop_then_read")
    seen = []
    stop = _app(lane, seen)
    try:
        DPIC.stop()
        assert (
            DPIC.enqueue(doc, why=DPIC.WHY_ASKED) is True
        )  # right after a stop: a new line takes it
        deadline = time.monotonic() + 10
        while (
            time.monotonic() < deadline
            and _pages(aim_db, doc).get(1, {}).get("state") != DP.READ
        ):
            time.sleep(0.05)
        assert _pages(aim_db, doc)[1]["state"] == DP.READ
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and DPIC._thread is not None:
            time.sleep(0.05)
        assert (
            DPIC._thread is None
        )  # the queue empty and the automatic lines off: the line has ended
    finally:
        stop.set()


def test_a1_a_split_merged_file_whose_part_is_blocked_sends_nothing(
    aim_db, tmp_path, lane, monkeypatch
):
    from tests.test_wp007_tq_material import _mark

    parent = _paper(aim_db, tmp_path, [_sketch, _scan], doc="doc_merged_parent")
    child = _paper(
        aim_db,
        tmp_path,
        [_sketch],
        doc="doc_merged_part",
        filename="invented-marked-part.pdf",
    )
    _mark("invented-marked-part")
    with aim_db:
        aim_db.execute(
            "UPDATE documents SET status = 'split_into_parts' WHERE id = ?", (parent,)
        )
        aim_db.execute(
            "DELETE FROM pages WHERE document_id = ?", (parent,)
        )  # a split parent has no pages of its own
        aim_db.execute("INSERT INTO merged_pdf_parts(parent_id, part_no, first_page, last_page, method, title, state, child_id) "
                       "VALUES (?, 1, 1, 1, 'invented', 'invented part', 'written', ?)", (parent, child))  # fmt: skip
    seen = []
    stop = _app(lane, seen)
    try:
        assert DPIC.read_document(parent) == {
            "skipped": "a merged file read through its parts"
        }
        assert DPIC.read_document(child) == {
            "skipped": "blocked: never handed to the Claude app"
        }
    finally:
        stop.set()
    assert (
        seen == []
        and _consents(aim_db, parent) == []
        and parent not in DPIC.pending(aim_db, 100)
    )
    # a parent still being split is still "ready": it is left out all the same
    monkeypatch.setattr(settings, "merged_pdf_split_enabled", True)
    being = _paper(aim_db, tmp_path, [_sketch], doc="doc_being_split")
    with aim_db:
        aim_db.execute(
            "UPDATE documents SET pages_done = 0, chunk_count_total = 0 WHERE id = ?",
            (being,),
        )
        aim_db.execute("INSERT INTO merged_pdf_plans(document_id, outcome, checked_at, accepted_at) VALUES (?, 'merged', 'x', 'x')",
                       (being,))  # fmt: skip
    assert DPIC.not_eligible(
        aim_db, being
    ) == "a merged file read through its parts" and being not in DPIC.pending(
        aim_db, 100
    )


@pytest.fixture
def short_host_timeout(monkeypatch):
    """The app's answer is waited for one second at most: a request that should never have been made fails the test at once
    instead of waiting the lane's full timeout (#2102 review: test gap)."""
    monkeypatch.setattr(settings, "claude_host_task_timeout_seconds", 1)


def test_a3_every_request_declares_its_document_to_the_gate_and_none_is_handed_over_without_one(
    aim_db, tmp_path, lane, monkeypatch, short_host_timeout
):
    from app import claude_approved

    carried = []
    real = claude_approved.refusal
    monkeypatch.setattr(
        claude_approved,
        "refusal",
        lambda: carried.append(claude_approved.carried()) or real(),
    )
    whole = _paper(aim_db, tmp_path, [_sketch], doc="doc_whole_gate")
    tiled = _a1_doc(aim_db, tmp_path, doc="doc_tiled_gate")
    seen = []
    stop = _app(lane, seen)
    try:
        DPIC.read_document(whole)
        assert carried and all(c == frozenset({whole}) for c in carried)
        carried.clear()
        DPIC.read_document(tiled)
        assert len(carried) == 12 and all(c == frozenset({tiled}) for c in carried)
    finally:
        stop.set()
    reader = DPIC._AppReader(lambda: False)
    with pytest.raises(
        DPIC._Unanswered
    ):  # fail closed: nothing declared, nothing handed over
        reader.ask(
            step="x",
            model="",
            system="",
            cached=None,
            prompt="p",
            carries=(),
            max_tokens=10,
            images=(),
        )
    assert reader.refused is True
    assert host_queue.pending(lane) == []  # nothing was put on the app's line


def test_a1_read_now_on_a_split_merged_file_queues_nothing(
    aim_db, tmp_path, monkeypatch
):
    """#2102 review, test gap: the administrator's read-now route on a split parent reads nothing; its parts are read one by one."""
    from fastapi.testclient import TestClient

    from app.main import app

    parent = _paper(aim_db, tmp_path, [_sketch, _scan], doc="doc_route_parent")
    child = _paper(aim_db, tmp_path, [_sketch], doc="doc_route_part")
    with aim_db:
        aim_db.execute(
            "UPDATE documents SET status = 'split_into_parts' WHERE id = ?", (parent,)
        )
        aim_db.execute("DELETE FROM pages WHERE document_id = ?", (parent,))
        aim_db.execute("INSERT INTO merged_pdf_parts(parent_id, part_no, first_page, last_page, method, title, state, child_id) "
                       "VALUES (?, 1, 1, 1, 'invented', 'invented part', 'written', ?)", (parent, child))  # fmt: skip
    kicked = []
    monkeypatch.setattr(DPIC, "kick", lambda: kicked.append("kick"))
    monkeypatch.setattr(DPIC, "_queue", {})
    client = TestClient(app)
    got = client.post(
        f"/api/library/drawing-pictures/{parent}/read", json={"pages": [1]}
    ).json()
    assert got["queued"] is False and got["words"] == (
        "not queued: a merged file read through its parts"
    )
    assert DPIC._queue == {} and kicked == []
    part = client.post(f"/api/library/drawing-pictures/{child}/read").json()
    assert part["queued"] is True and list(DPIC._queue) == [child]  # its part is read


def test_a4_read_now_with_sign_in_on_queues_the_requesting_administrator(
    aim_db, tmp_path, monkeypatch
):
    from app import access
    from app.api import drawing_pictures as api

    doc = _paper(aim_db, tmp_path, [_sketch], doc="doc_signed_in")
    monkeypatch.setattr(DPIC, "kick", lambda: None)
    monkeypatch.setattr(DPIC, "_queue", {})
    scope = access.AccessScope(
        user_id="u-admin-1",
        allowed_document_ids=frozenset({doc}),
        capabilities=frozenset({"admin"}),
    )
    got = api.read_now(doc, api.DrawingPicturesReadNowIn(pages=[1]), scope)
    assert got["queued"] is True and DPIC._queue[doc] == (
        DPIC.WHY_ASKED,
        "u-admin-1",
        frozenset({1}),
    )


def test_a2_the_automatic_fallback_never_names_an_administrator_who_did_not_ask(
    aim_db, tmp_path, monkeypatch
):
    from app import access

    doc = _paper(aim_db, tmp_path, [_sketch], doc="doc_no_uploader")
    monkeypatch.setattr(settings, "auth_mode", "required")
    admin_scope = access.AccessScope(
        user_id="u-admin-2",
        allowed_document_ids=frozenset({doc}),
        capabilities=frozenset({"admin"}),
    )
    monkeypatch.setattr(
        access,
        "scope_for_user",
        lambda uid: admin_scope if uid == "u-admin-2" else access.empty_scope(uid),
    )
    with aim_db:
        aim_db.execute(
            "INSERT INTO users(id,email,display_name,password_hash,created_at) VALUES ('u-admin-2','a@example.test','A','x','x')"
        )
        aim_db.execute(
            "INSERT OR IGNORE INTO roles(id, name, description, kind, created_at) VALUES ('role-admin-x', 'admin', 'invented', 'capability', 'x')"
        )
        aim_db.execute(
            "INSERT INTO user_roles(user_id, role_id, granted_at) SELECT 'u-admin-2', id, 'x' FROM roles WHERE name = 'admin'"
        )
    assert (
        aim_db.execute(
            "SELECT COUNT(*) FROM user_roles WHERE user_id = 'u-admin-2'"
        ).fetchone()[0]
        == 1
    )
    assert DPIC.who(aim_db, doc) == (
        None,
        DPIC.AUTOMATIC,
    )  # recorded as automatic, never in the administrator's name


# ------------------------------------------------------------------ drawing pages with NO text layer, found by a general rule (6 Dec 2026)
# The owner's second reviewer found real P&ID markup sheets that are picture-only pages after a page headed as P&ID markups, in a
# contract part of no drawing kind; the drawing reader had looked at 71 of 628 documents. Invented pages only.

HEADED = (
    "Invented attachment 1 - P&IDs markup\nThe sheets that follow are marked-up copies."
)
#: The same heading over a page of text (a text layer of its own, as on the live contract part)
HEADED_PAGE = HEADED + "\n" + PLAIN[:90] + "\n" + PLAIN[90:180]
LISTED = "Invented drawing list\nSheet 1, sheet 2 and sheet 3 of the invented unit."
FIELD = "Drawing No. 90012-INV\nInvented vendor document, section 4: test records."


def _heading(text):
    def make(page):
        y = 60
        for line in text.splitlines():
            page.insert_text((40, y), line, fontsize=11)
            y += 16

    return make


def _blank(page):
    del page  # nothing on it


def _a3_scan(page):
    page.set_mediabox(
        pymupdf.Rect(0, 0, 1191, 842)
    )  # an A3 landscape sheet scanned as one picture
    _scan(page)


def _cad_no_text(page):
    """A vector drawing whose words were turned into lines: no text layer, slanted strokes and long ruled lines."""
    page.set_mediabox(pymupdf.Rect(0, 0, 842, 595))
    for i in range(30):
        page.draw_line((60 + i * 20, 100), (90 + i * 20, 160))
        page.draw_line((40, 200 + i * 10), (780, 200 + i * 10))


def _outlined_text(page):
    """A TEXT page whose letters are outlines: many short curves, no long ruled line, no text layer."""
    for row in range(40):
        for col in range(60):
            x, y = 40 + col * 8, 60 + row * 18
            page.draw_bezier((x, y), (x + 2, y - 3), (x + 4, y - 3), (x + 5, y))


def test_g1_picture_only_pages_after_a_page_headed_as_drawings_are_drawing_pages(
    aim_db, tmp_path
):
    makers = [_plain, _heading(HEADED_PAGE), _scan, _scan, _blank, _plain, _scan]
    doc = _paper(aim_db, tmp_path, makers, doc="doc_headed")
    path = tmp_path / f"{doc}.pdf"
    assert DPIC.headed_pages(aim_db, doc) == {
        3,
        4,
        5,
    }  # the run after the heading page (stored pages only)
    found = DPIC.picture_drawing_pages(aim_db, doc, path)
    # measured: pages 3 and 4 are pictures after the heading; page 5 holds nothing (never a drawing); page 7 follows a plain page
    assert found == {3: DPIC.WHY_HEADED, 4: DPIC.WHY_HEADED}
    assert (
        DPIC.drawing_pages(aim_db, doc, path) == found
    )  # the one finder of the picture lane holds them
    assert (
        DPIC.drawing_pages(aim_db, doc) == {}
    )  # without the file nothing is measured (as before)


def test_g1_a_short_divider_page_with_only_the_heading_has_no_text_layer_and_still_leads_the_run(
    aim_db, tmp_path
):
    makers = [_plain, _heading("Invented P&IDs"), _scan, _scan]
    doc = _paper(aim_db, tmp_path, makers, doc="doc_divider")
    with aim_db:  # what the page model says of a page under 100 characters
        aim_db.execute(
            "UPDATE pages SET needs_ocr = 1 WHERE document_id = ? AND page_no = 2",
            (doc,),
        )
    found = DPIC.picture_drawing_pages(aim_db, doc, tmp_path / f"{doc}.pdf")
    # the divider itself holds nothing drawn: not a drawing page
    assert found == {3: DPIC.WHY_HEADED, 4: DPIC.WHY_HEADED}


def test_g1_a_form_page_the_page_model_called_image_dominant_counts_as_no_text_layer(
    aim_db, tmp_path
):
    makers = [_heading(HEADED), _form_with_pasted_pid]
    doc = _paper(aim_db, tmp_path, makers, doc="doc_form_after_heading")
    with aim_db:  # the page model's verdict at upload: a picture with a short header text over it (image_dominant)
        aim_db.execute(
            "UPDATE pages SET needs_ocr = 1 WHERE document_id = ? AND page_no = 2",
            (doc,),
        )
    assert DPIC.picture_drawing_pages(aim_db, doc, tmp_path / f"{doc}.pdf") == {
        2: DPIC.WHY_HEADED
    }


def test_g2_a_scanned_text_page_is_not_mistaken_for_a_drawing(aim_db, tmp_path):
    makers = [_plain, _scan, _scan, _outlined_text]
    doc = _paper(aim_db, tmp_path, makers, doc="doc_scanned_text")
    path = tmp_path / f"{doc}.pdf"
    # A4 scans after a plain page, and a page whose letters are outlines
    assert DPIC.picture_drawing_pages(aim_db, doc, path) == {}
    assert DPIC.drawing_pages(aim_db, doc, path) == {}
    # it stays an ordinary picture page: read as a scan ("no text"), never as a drawing
    texts = {1: PLAIN[:180], 2: "", 3: "", 4: ""}
    whys = [
        w for n, w in figure_pages.candidates(aim_db, doc, path, texts) if n in (2, 3)
    ]
    assert whys == [figure_pages.NO_TEXT, figure_pages.NO_TEXT]


def test_g2_a_heading_naming_a_list_of_drawings_or_a_drawing_number_field_leads_no_run(
    aim_db, tmp_path
):
    makers = [_heading(LISTED), _scan, _heading(FIELD), _scan]
    doc = _paper(aim_db, tmp_path, makers, doc="doc_lists")
    assert DPIC.headed_pages(aim_db, doc) == set()
    assert DPIC.picture_drawing_pages(aim_db, doc, tmp_path / f"{doc}.pdf") == {}
    assert DPIC.names_drawings("Invented general arrangement\nof the unit")
    assert not DPIC.names_drawings("Invented list of drawings")
    assert not DPIC.names_drawings("DWG No. 90012\nInvented test report")


def test_g3_a_sheet_shaped_page_with_no_text_layer_is_a_drawing_page_in_any_document(
    aim_db, tmp_path
):
    makers = [_plain, _a3_scan, _cad_no_text, _outlined_text]
    doc = _paper(aim_db, tmp_path, makers, doc="doc_sheets")
    found = DPIC.picture_drawing_pages(aim_db, doc, tmp_path / f"{doc}.pdf")
    # an A3 scan, and a CAD sheet whose words are lines; the outlined text page (short curves only) is not a drawing
    assert found == {2: DPIC.WHY_SHEET, 3: DPIC.WHY_SHEET}


def test_g4_the_pass_reads_the_drawing_pages_first_and_says_there_is_no_text_layer(
    aim_db, tmp_path, lane, monkeypatch
):
    monkeypatch.setattr(figure_pages, "MAX_PAGES", 2)
    # three ordinary scans first, then the heading and two picture-only P&ID pages at the end of the document
    makers = [_scan, _scan, _scan, _heading(HEADED_PAGE), _scan, _scan]
    doc = _paper(aim_db, tmp_path, makers, doc="doc_markups_last")
    seen = []
    stop = _app(lane, seen)
    try:
        got = DPIC.read_document(doc)
    finally:
        stop.set()
    assert got == {"page_picture read": 2, "page_picture refused": 3}
    stored = _pages(aim_db, doc)
    # the drawing pages, not the first scans; the scans wait for an administrator's "read now"
    assert {n for n, r in stored.items() if r["state"] == DP.READ} == {5, 6}
    assert all(stored[n]["reason"] == DPIC.PAST_LIMIT for n in (1, 2, 3))
    assert len(seen) == 2 and all(
        figure_pages.NO_TEXT_NOTE in r["instructions"]
        and DPIC.DRAWING_NOTE in r["instructions"]
        for r in seen
    )


def test_g4_without_drawing_pages_the_page_finder_keeps_page_order_as_before(
    aim_db, tmp_path
):
    """A review passes no drawing pages: its candidates keep their page order and their reasons."""
    makers = [_scan, _heading(HEADED), _scan]
    doc = _paper(aim_db, tmp_path, makers, doc="doc_review_order")
    texts = {1: "", 2: HEADED, 3: ""}
    found = figure_pages.candidates(aim_db, doc, tmp_path / f"{doc}.pdf", texts)
    assert found == [(1, figure_pages.NO_TEXT), (3, figure_pages.NO_TEXT)]


def test_g5_pending_puts_a_document_with_headed_drawing_pages_first_whatever_its_kind(
    aim_db, tmp_path
):
    plain = _paper(aim_db, tmp_path, [_plain, _scan], doc="doc_g5_plain")
    marked = _paper(
        aim_db, tmp_path, [_plain, _heading(HEADED), _scan], doc="doc_g5_marked"
    )
    with aim_db:  # the plain one is newer: by date alone it would come first
        aim_db.execute(
            "UPDATE documents SET uploaded_at = '2026-12-01T00:00:00Z' WHERE id = ?",
            (plain,),
        )
    assert DPIC.pending(aim_db, 2) == [marked, plain]
    assert DPIC.headed_documents(aim_db, [plain, marked]) == {marked}


# ------------------------------------------------------------------ review of #2128: guards of the two rules (6 Dec 2026)


def _rasterised(draw, rect=None):
    """A page that is ONE picture of what `draw` puts on a page (a scan): no text layer, no drawn strokes."""

    def make(page):
        if rect is not None:
            page.set_mediabox(rect)
        src = pymupdf.open()
        drawn = src.new_page(width=page.rect.width, height=page.rect.height)
        draw(drawn)
        pix = drawn.get_pixmap(dpi=100)
        page.insert_image(page.rect, pixmap=pix)

    return make


def _text_lines(page):
    """Invented running text, line after line, as a scanned letter or specification page shows it."""
    for row in range(int((page.rect.height - 100) // 16)):
        page.insert_text(
            (50, 60 + row * 16),
            "Invented scanned sentence of running text number "
            + str(row)
            + " for the supply.",
            fontsize=11,
        )


def _pid_lines(page):
    """An invented P&ID drawn in lines (then scanned): vessels, long pipes joining them, a few tags."""
    page.draw_rect(pymupdf.Rect(80, 120, 180, 360), width=2)
    page.draw_rect(pymupdf.Rect(380, 160, 470, 330), width=2)
    for y in (180, 240, 300):
        page.draw_line((180, y), (380, y), width=2)
    page.draw_line((430, 330), (430, 700), width=2)
    page.draw_line((130, 360), (130, 700), width=2)
    page.draw_line((130, 700), (430, 700), width=2)
    page.insert_text((90, 110), "V-901", fontsize=9)
    page.insert_text((390, 150), "E-902", fontsize=9)


def _long_curves(page):
    """Letters turned into outlines with LONG strokes (curves of 9 pt and more): many strokes, no long ruled line."""
    for row in range(10):
        for col in range(20):
            x, y = 40 + col * 25, 80 + row * 40
            page.draw_bezier((x, y), (x + 3, y - 8), (x + 6, y - 8), (x + 9, y))


def test_g6_outlined_letters_with_long_curves_and_no_ruled_lines_are_not_a_sheet(
    aim_db, tmp_path
):
    doc = _paper(aim_db, tmp_path, [_plain, _long_curves], doc="doc_long_curves")
    path = tmp_path / f"{doc}.pdf"
    with pymupdf.open(str(path)) as pdf:
        _share, strokes, ruled = DPIC._shape(pdf.load_page(1))
    assert (
        strokes >= figure_pages.MIN_DRAWN_STROKES and ruled == 0
    )  # drawn, but no ruled line
    assert DPIC.picture_drawing_pages(aim_db, doc, path) == {}


def test_g7_a_scanned_text_page_after_a_drawings_heading_is_not_a_drawing(
    aim_db, tmp_path
):
    makers = [_heading(HEADED_PAGE), _rasterised(_text_lines), _rasterised(_pid_lines)]
    doc = _paper(aim_db, tmp_path, makers, doc="doc_heading_then_letter")
    path = tmp_path / f"{doc}.pdf"
    assert DPIC.headed_pages(aim_db, doc) == {2, 3}  # both follow the heading
    # the scanned letter shows lines of text: never a drawing; the scanned P&ID after it is one
    assert DPIC.picture_drawing_pages(aim_db, doc, path) == {3: DPIC.WHY_HEADED}
    with pymupdf.open(str(path)) as pdf:
        assert DPIC.scanned_text(pdf.load_page(1))
        assert not DPIC.scanned_text(pdf.load_page(2))


def test_g7_a_scanned_a3_text_sheet_is_not_a_drawing_but_a_scanned_a3_drawing_is(
    aim_db, tmp_path
):
    a3 = pymupdf.Rect(0, 0, 842, 1191)
    makers = [_plain, _rasterised(_text_lines, a3), _rasterised(_pid_lines, a3)]
    doc = _paper(aim_db, tmp_path, makers, doc="doc_a3_scans")
    found = DPIC.picture_drawing_pages(aim_db, doc, tmp_path / f"{doc}.pdf")
    assert found == {3: DPIC.WHY_SHEET}


def _legend_sheet(page):
    """An invented drawing with a vessel block in its upper part and a long legend of tag lines below it (as many lines as a letter)."""
    page.draw_rect(pymupdf.Rect(150, 40, 450, 330), width=2)
    for x in range(170, 440, 30):
        page.draw_line((x, 40), (x, 330))
    for row in range(30):
        page.insert_text(
            (60, 360 + row * 15), f"P-{101 + row}A  invented legend line", fontsize=10
        )


def _mixed_bands(page):
    """An invented drawing of many separate rows of mixed heights: small tags, short boxes and tall boxes, none of one height."""
    y = 50
    for k in range(30):
        h = (6, 14, 24)[k % 3]
        page.draw_rect(
            pymupdf.Rect(80 + (k % 5) * 60, y, 120 + (k % 5) * 60, y + h), width=1.5
        )
        y += h + 8


def test_g7_a_scanned_drawing_with_a_long_legend_or_rows_of_mixed_heights_stays_a_drawing(
    aim_db, tmp_path
):
    makers = [
        _heading(HEADED_PAGE),
        _rasterised(_legend_sheet),
        _rasterised(_mixed_bands),
    ]
    doc = _paper(aim_db, tmp_path, makers, doc="doc_scanned_drawings")
    path = tmp_path / f"{doc}.pdf"
    with pymupdf.open(str(path)) as pdf:
        assert not DPIC.scanned_text(
            pdf.load_page(1)
        )  # a tall drawn block: not a page of text
        assert not DPIC.scanned_text(
            pdf.load_page(2)
        )  # rows of many heights: not lines of text
    assert DPIC.picture_drawing_pages(aim_db, doc, path) == {
        2: DPIC.WHY_HEADED,
        3: DPIC.WHY_HEADED,
    }
