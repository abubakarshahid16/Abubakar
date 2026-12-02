"""P&ID understanding (owner priority 3, 2 Dec 2026): symbols, connections and process flow read by code from a drawing page's lines
(`pid_graph`), kept per page, and given to the review (`aim_review.pid_pages`). Every drawing here is INVENTED and made with PyMuPDF;
no model, no socket, no paid call.

Acceptance points:
  A1 the graph has the right nodes (tag, kind guessed from shape and letters) and the right connections, with the line number printed
     on the line it lies on;
  A2 a line that only crosses another (no junction) is no connection; with a junction dot on the crossing it is;
  A3 a page with no drawn lines (a scan) is "not read for connections", never "no connection";
  A4 a page that is no drawing (text, a ruled table holding tags) produces nothing;
  A5 kept per document page and file: a new file is never served the old reading; read at ingestion for a drawing;
  A6 the review material of a drawing page holds the code-made summary under its label, never in the paper's own text, and a drawing's
     scanned page is named "connections_not_read"; any other paper is untouched; the way-back switch turns it all off.
"""

from __future__ import annotations

import pymupdf
import pytest

from app import pid_graph as G
from app.aim_review import pid_pages as PP
from app.aim_review import unread as U
from app.aim_review.paper import load_paper
from app.config import settings
from tests.test_aim_method_helpers import _doc, open_aim_db

LINE_NO = '2"-P-0001-A1'


def _text(page, x, y, s, size=7):
    page.insert_text((x, y), s, fontsize=size)


def _bubble(page, x, y, letters, number):
    page.draw_circle((x, y), 14)
    _text(page, x - 8, y - 3, letters)
    _text(page, x - 8, y + 9, number)


def pid(page, *, dot=False):
    """An invented P&ID: pump P-101 -> valve XV-201 -> vessel V-301 (line 2"-P-0001-A1), a relief valve PSV-9401 on the vessel, a
    pressure transmitter PT-101 tapped off the valve-vessel line (a T), and TT-102 whose line crosses the pump line with no junction."""
    page.draw_circle((100, 300), 20)  # the pump
    _text(page, 88, 340, "P-101")
    page.draw_line((120, 300), (240, 300))
    page.draw_polyline(
        [(240, 294), (260, 306), (260, 294), (240, 306)], closePath=True
    )  # bow-tie valve
    _text(page, 236, 288, "XV-201")
    page.draw_line((260, 300), (400, 300))
    _text(page, 345, 296, LINE_NO)  # printed on the valve-vessel line
    page.draw_rect(
        pymupdf.Rect(400, 260, 460, 340), radius=0.3
    )  # the vessel's outline (straight sides, rounded heads)
    _text(page, 418, 303, "V-301")
    page.draw_line((430, 260), (430, 230))
    page.draw_polyline(
        [(424, 210), (436, 230), (424, 230), (436, 210)], closePath=True
    )  # the relief valve
    _text(page, 440, 223, "PSV-9401")
    _bubble(page, 330, 220, "PT", "101")
    page.draw_line((330, 234), (330, 300))  # ends ON the valve-vessel line: a T
    _bubble(page, 180, 186, "TT", "102")
    page.draw_line((180, 200), (180, 400))  # crosses the pump-valve line at (180, 300)
    if dot:
        page.draw_circle(
            (180, 300), 2, fill=(0, 0, 0)
        )  # a junction dot on the crossing
    _text(page, 600, 560, "DRAWING NO. INV-PID-0001  REV B", 9)


def scan(page):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 80), 0)
    pix.clear_with(200)
    page.insert_image(page.rect, pixmap=pix)


def table(page):
    """A page of text with a ruled table whose cells hold equipment tags: a form, not a drawing."""
    _text(
        page,
        40,
        60,
        "Invented equipment list of the invented unit. The pumps shall be supplied as stated below.",
        9,
    )
    for r, tag in enumerate(["P-101A", "P-101B", "V-2001", "E-301"]):
        for c in range(3):
            page.draw_rect(
                pymupdf.Rect(40 + c * 120, 100 + r * 20, 160 + c * 120, 120 + r * 20)
            )
        page.draw_line((40, 100 + r * 20), (400, 100 + r * 20))
        _text(page, 45, 114 + r * 20, tag)
        _text(page, 165, 114 + r * 20, "invented duty")


def _graph(make, **kw) -> G.PageGraph:
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=595)
    make(page, **kw)
    return G.read_page(page)


def _by_tag(graph):
    return {n.tag: n for n in graph.nodes if n.tag}


def _links(graph):
    by_no = {n.no: n.tag or n.kind for n in graph.nodes}
    return {
        (link.kind, frozenset(by_no[m] for m in link.members), tuple(link.line_numbers))
        for link in graph.links
    }


def test_a1_the_graph_has_the_right_nodes_kinds_and_connections():
    graph = _graph(pid)
    assert graph.state == G.READ
    kinds = {tag: (n.kind, n.shape) for tag, n in _by_tag(graph).items()}
    assert kinds == {
        "P-101": (G.PUMP, G.CIRCLE),
        "XV-201": (G.VALVE, G.BOWTIE),
        "V-301": (G.VESSEL, G.CAPSULE),
        "PSV-9401": (G.RELIEF_VALVE, G.BOWTIE),
        "PT-101": (G.BUBBLE, G.CIRCLE),
        "TT-102": (G.BUBBLE, G.CIRCLE),
    }
    assert _links(graph) == {
        (G.PROCESS, frozenset({"P-101", "XV-201"}), ()),
        (
            G.PROCESS,
            frozenset({"XV-201", "PT-101", "V-301"}),
            (LINE_NO,),
        ),  # the T joins the transmitter; the number is on it
        (G.PROCESS, frozenset({"V-301", "PSV-9401"}), ()),
    }
    said = G.summary(graph)
    assert G.LABEL in said and "flow direction was not read" in said
    assert f"line {LINE_NO}" in said and "PSV-9401 (relief valve)" in said
    assert "Not joined to another symbol by a line read here: TT-102." in said


def test_a1_the_kind_is_read_from_the_shape_and_the_tags_letters():
    from app.drawing_tags import Tag

    def t(tag, kind="instrument"):
        return Tag(tag, kind, (0, 0, 1, 1), "")

    assert G.kind_of(G.BOWTIE, t("FCV-9110")) == G.CONTROL_VALVE
    assert G.kind_of(G.BOWTIE, t("LV-120")) == G.CONTROL_VALVE
    assert G.kind_of(G.BOWTIE, t("PRV-9130")) == G.RELIEF_VALVE
    assert G.kind_of(G.BOWTIE, None) == G.VALVE
    assert G.kind_of(G.RECT, t("E-140", "equipment")) == G.EXCHANGER
    assert G.kind_of(G.CAPSULE, t("TK-150", "equipment")) == G.TANK
    assert G.kind_of(G.UNKNOWN, t("ZZ-160")) == G.NOT_RECOGNISED
    assert (
        G.kind_of(G.UNKNOWN, t("P-170", "equipment")) == G.NOT_RECOGNISED
    )  # a shape not recognised stays so


def test_a2_a_crossing_line_without_a_junction_is_not_a_connection_and_with_a_dot_it_is():
    plain = _links(_graph(pid))
    assert not any("TT-102" in members for _k, members, _n in plain)
    dotted = _links(_graph(pid, dot=True))
    assert (G.PROCESS, frozenset({"P-101", "XV-201", "TT-102"}), ()) in dotted


def test_a3_a_page_with_no_drawn_lines_is_not_read_for_connections():
    graph = _graph(scan)
    assert graph.state == G.NO_VECTORS and graph.nodes == [] and graph.links == []
    assert G.NOT_READ in G.STATE_WORDS[G.NO_VECTORS]
    assert G.summary(graph) == ""  # nothing is said as read


def test_a4_a_page_that_is_no_drawing_produces_nothing():
    for make in (
        table,
        lambda p: _text(
            p,
            40,
            60,
            "An invented paragraph of plain text only, nothing drawn on the page at all.",
            9,
        ),
    ):
        graph = _graph(make)
        assert graph.state == G.NOT_PID and graph.nodes == [] and graph.links == []
        assert G.summary(graph) == ""


# ------------------------------------------------------------------ store and review


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


def _paper(conn, tmp_path, makers, doc="doc_pid1", kind=None, doc_class=None):
    path = tmp_path / f"{doc}.pdf"
    pdf = pymupdf.open()
    for make in makers:
        make(pdf.new_page(width=842, height=595))
    pdf.save(str(path))
    with pymupdf.open(str(path)) as opened:
        texts = {i + 1: p.get_text() for i, p in enumerate(opened)}
    with conn:
        _doc(conn, doc, f"{doc}.pdf", "CONTRACTOR_SUBMITTAL", texts)
        conn.execute(
            "UPDATE documents SET stored_path = ? WHERE id = ?", (str(path), doc)
        )
        if kind:
            conn.execute(
                "INSERT INTO document_kinds (document_id, kind, state, routed_at) VALUES (?, ?, 'confirmed', '2026-12-02T00:00:00Z')",
                (doc, kind),
            )
        if doc_class:
            conn.execute(
                "UPDATE document_classification SET doc_class = ? WHERE document_id = ?",
                (doc_class, doc),
            )
    return doc


def test_a5_kept_per_page_and_file_and_never_served_for_a_new_file(aim_db, tmp_path):
    doc = _paper(aim_db, tmp_path, [pid, scan, table])
    assert G.current_pages(aim_db, doc) is None  # never read: nothing is served
    G.read_document(aim_db, doc)
    pages = G.current_pages(aim_db, doc)
    assert {n: g.state for n, g in pages.items()} == {
        1: G.READ,
        2: G.NO_VECTORS,
        3: G.NOT_PID,
    }
    assert _links(pages[1]) == _links(_graph(pid))  # the stored graph is the graph read
    aim_db.execute("UPDATE documents SET sha256 = 'a-new-file' WHERE id = ?", (doc,))
    aim_db.commit()
    assert G.current_pages(aim_db, doc) is None  # an old file's reading is never served
    G.read_document(aim_db, doc)
    assert G.current_pages(aim_db, doc)[1].state == G.READ


def test_a5_read_at_ingestion_for_a_drawing_and_by_the_idle_backfill(
    aim_db, tmp_path, monkeypatch
):
    from app import db, drawing_tags

    monkeypatch.setattr(db, "connect", lambda: aim_db)
    doc = _paper(aim_db, tmp_path, [pid], doc="doc_pid_ingest", doc_class="P&ID")
    drawing_tags.on_indexed(doc)
    assert G.current_pages(aim_db, doc)[1].state == G.READ
    aim_db.execute("DELETE FROM pid_graph_reads")
    aim_db.commit()
    assert (
        G.backfill_one(aim_db) is True
    )  # a drawing whose tags were read, with no reading of its lines
    assert G.current_pages(aim_db, doc)[1].state == G.READ
    assert G.backfill_one(aim_db) is False  # nothing left


def _review_paper(conn, doc):
    return U.with_unread(conn, doc, load_paper(conn, doc), load_paper)


def test_a6_the_review_material_of_a_drawing_page_carries_the_summary_with_its_label(
    aim_db, tmp_path
):
    doc = _paper(aim_db, tmp_path, [pid, scan])
    changes = aim_db.total_changes
    paper = _review_paper(aim_db, doc)
    assert (
        aim_db.total_changes == changes
    )  # read in memory: a review run never writes the database
    assert G.LABEL in paper.readings[1] and "XV-201 (valve)" in paper.readings[1]
    assert (
        G.LABEL not in paper.pages[1]
    )  # never the paper's own text: no quote check or number reading rests on it
    shown = paper.text_with_markers()
    assert shown.index("=== PAGE 1 ===") < shown.index(
        G.LABEL
    )  # given with its page, after the page's own text
    # the scan of this drawing: already named as a page not read (no text), so not named twice
    assert [(i["where"], i["why"]) for i in paper.unread] == [("page 2", U.NO_TEXT)]
    rows = [c.as_dict() for c in U.read_calls(paper)]
    assert [r["code"] for r in rows if r["step"] == PP.STEP] == [
        "pages read for connections: 1; pages not read for connections: 2"
    ]
    # a quote taken from the summary is never the paper's own text: it says so and is never a verdict
    from app.aim_review import parts

    line = parts.qualify(
        {
            "label": "Met",
            "quote_unverified": "XV-201 (valve)",
            "code": "paper quote not found by code",
        },
        paper,
    )
    assert line["label"] == "Question" and PP.FROM_LINES in line["code"]


def test_a6_a_drawings_scanned_page_with_its_text_read_is_named_not_read_for_connections(
    aim_db, tmp_path
):
    doc = _paper(aim_db, tmp_path, [pid, scan])
    aim_db.execute(
        "UPDATE pages SET text = ? WHERE document_id = ? AND page_no = 2",
        ("Invented text recognised on the scan page." * 2, doc),
    )
    aim_db.commit()
    paper = _review_paper(aim_db, doc)
    assert ("page 2", PP.NOT_READ) in [(i["where"], i["why"]) for i in paper.unread]
    assert "not read for connections" in U.block(
        paper
    )  # the reviewer is told; a connection there is unknown, never missing
    said = U.from_calls([c.as_dict() for c in U.read_calls(paper)])
    assert said[-1]["sentence"].startswith(
        "Page 2: the picture part was not read (it holds no drawn lines"
    )


def _scanned_with_text(page):
    scan(page)
    _text(
        page,
        40,
        60,
        "Invented text layer of a scanned drawing sheet, long enough to be read.",
        9,
    )


def test_a6_a_pid_class_paper_with_no_page_read_says_its_scan_was_not_read_for_connections(
    aim_db, tmp_path
):
    doc = _paper(aim_db, tmp_path, [_scanned_with_text], doc_class="P&ID")
    paper = _review_paper(aim_db, doc)
    assert [(i["where"], i["why"]) for i in paper.unread] == [("page 1", PP.NOT_READ)]
    assert paper.readings == {}  # nothing is said as read


def test_a6_a_confirmed_drawings_scan_already_named_is_not_named_twice(
    aim_db, tmp_path
):
    doc = _paper(aim_db, tmp_path, [_scanned_with_text], kind="drawing")
    paper = _review_paper(aim_db, doc)
    assert [(i["where"], i["why"]) for i in paper.unread] == [
        ("page 1", "picture_part_not_read")
    ]


def test_a6_any_other_paper_is_untouched(aim_db, tmp_path):
    def form(page):
        table(page)

    doc = _paper(aim_db, tmp_path, [form, scan], doc="doc_form")
    paper = _review_paper(aim_db, doc)
    assert all(G.LABEL not in str(v) for v in paper.readings.values())
    assert [(i["where"], i["why"]) for i in paper.unread] == [
        ("page 2", U.NO_TEXT)
    ]  # exactly as before this change
    assert not [c for c in U.read_calls(paper) if c.step == PP.STEP]  # no call row


def test_a6_a_paper_that_does_not_look_like_a_drawing_is_not_even_read_and_its_review_input_is_identical(
    aim_db, tmp_path, monkeypatch
):
    def prose(page):
        _text(
            page,
            40,
            60,
            "An invented paragraph of plain text, long enough to be a page.",
            9,
        )

    doc = _paper(aim_db, tmp_path, [prose, scan], doc="doc_prose")

    def never(*_a, **_k):
        raise AssertionError("a paper that does not look like a drawing is never read")

    monkeypatch.setattr(G, "read_file", never)
    on = _review_paper(aim_db, doc)
    monkeypatch.setattr(settings, "pid_graph_enabled", False)
    off = _review_paper(aim_db, doc)
    assert (
        on.text_with_markers() == off.text_with_markers()
    )  # what the reviewer is given: byte for byte as before
    assert on.unread == off.unread and U.block(on) == U.block(off)
    assert [c.as_dict() for c in U.read_calls(on)] == [
        c.as_dict() for c in U.read_calls(off)
    ]


def test_a6_a_drawing_whose_file_cannot_be_read_is_a_recorded_fault_never_no_connection(
    aim_db, tmp_path
):
    from app.aim_review import faults

    doc = _paper(aim_db, tmp_path, [pid], doc_class="P&ID")
    aim_db.execute(
        "UPDATE documents SET stored_path = ? WHERE id = ?",
        (str(tmp_path / "gone.pdf"), doc),
    )
    aim_db.commit()
    with faults.recording([]) as calls:
        paper = _review_paper(aim_db, doc)
    assert [(c.step, c.ok) for c in calls if c.step == PP.STEP] == [(PP.STEP, False)]
    assert not [
        c for c in U.read_calls(paper) if c.step == PP.STEP
    ]  # nothing is said as read


def test_a6_a_stored_reading_is_used_and_an_old_files_reading_is_read_again_in_memory(
    aim_db, tmp_path, monkeypatch
):
    doc = _paper(aim_db, tmp_path, [pid])
    G.read_document(
        aim_db, doc
    )  # the store, as ingestion or the idle backfill fills it
    calls = []
    real = G.read_file
    monkeypatch.setattr(
        G, "read_file", lambda *a, **k: calls.append(1) or real(*a, **k)
    )
    assert (
        G.LABEL in _review_paper(aim_db, doc).readings[1] and calls == []
    )  # the stored reading, no file read
    aim_db.execute("UPDATE documents SET sha256 = 'a-new-file' WHERE id = ?", (doc,))
    aim_db.commit()
    assert G.LABEL in _review_paper(aim_db, doc).readings[1] and calls == [
        1
    ]  # never the old file's reading


def test_a6_the_way_back_switch_turns_it_all_off(aim_db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "pid_graph_enabled", False)
    doc = _paper(aim_db, tmp_path, [pid])
    paper = _review_paper(aim_db, doc)
    assert all(G.LABEL not in str(v) for v in paper.readings.values())
    assert G.backfill_one(aim_db) is False
    assert G.current_pages(aim_db, doc) is None  # nothing was read
