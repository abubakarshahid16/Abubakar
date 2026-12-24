"""P&ID understanding (owner priority 3, 2 Dec 2026): symbols, connections and process flow read by code from a drawing page's lines
(`pid_graph`), kept per page (`pid_graph_store`), and given to the review (`aim_review.pid_pages`). Every drawing here is INVENTED
and made with PyMuPDF; no model, no socket, no paid call.

Acceptance points:
  A1 the graph has the right nodes (tag, kind guessed from shape and letters) and the right connections, with the line number printed
     on the line it lies on;
  A2 a line that only crosses another (no junction) is no connection; with a junction dot on the crossing it is;
  A3 a page with no drawn lines (a scan) is "not read for connections"; a page past MAX_ITEMS is "too many lines", counted before
     anything is converted;
  A4 a page that is no drawing produces nothing: text, a ruled table holding tags, a table whose first column holds circles touching
     its grid, a form of rounded field boxes;
  A5 kept per document page and file: a new file is never served the old reading; nothing is read at ingestion itself; the idle
     backfill reads within its budget, gives way to real work and goes on where it stopped; a record that cannot be written is a
     failed record, else set aside;
  A6 the review: the code-made summary under its label, never the paper's own text; the review writes nothing and reads within a
     budget, honouring its cancel; a drawing page whose connections were not read is named in its own words (no lines, too many
     lines, not read yet), never as a picture part not read; a page whose picture was read in the run, and a text page, is never
     named; any other paper is untouched; the way-back switch turns it all off.
"""

from __future__ import annotations

import pymupdf
import pytest

from app import pid_graph as G
from app import pid_graph_store as S
from app import pid_layout as L
from app.aim_review import faults
from app.aim_review import pid_pages as PP
from app.aim_review import unread as U
from app.aim_review.paper import load_paper
from app.config import settings
from tests.test_aim_method_helpers import _doc, open_aim_db

LINE_NO = '2"-P-0001-A1'
#: The label words, pinned as the owner reads them (not the constant itself).
LABEL_WORDS = "read by code from the drawing's lines, AI, to be checked"


def _text(page, x, y, s, size=7):
    page.insert_text((x, y), s, fontsize=size)


def _bubble(page, x, y, letters, number, r=14):
    page.draw_circle((x, y), r)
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
        pymupdf.Rect(400, 260, 460, 340), radius=0.5
    )  # the vessel: straight sides, wholly rounded heads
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


def text_page(page):
    _text(
        page,
        40,
        60,
        "An invented paragraph of plain text only, nothing drawn on the page at all.",
        9,
    )


def dense(page):
    for i in range(300):  # many short lines: past a small item cap
        page.draw_line((40 + i, 100), (40 + i, 140))
    _text(page, 40, 60, "Invented notes of a dense sheet, long enough to be a page.", 9)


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


def circle_table(page):
    """An instrument index: a ruled grid (frame and rules ending on each other) whose first column holds circles touching its rules,
    with the tags in the next cell. Not a drawing."""
    x0, x1, y0, rows, h = 40, 400, 100, 4, 28
    y1 = y0 + rows * h
    for a, b in (
        ((x0, y0), (x1, y0)),
        ((x1, y0), (x1, y1)),
        ((x1, y1), (x0, y1)),
        ((x0, y1), (x0, y0)),
    ):
        page.draw_line(a, b)  # the frame
    for r in range(1, rows):
        page.draw_line((x0, y0 + r * h), (x1, y0 + r * h))  # rules ending on the frame
    page.draw_line((x0 + h, y0), (x0 + h, y1))  # the first column's rule
    for r, (letters, number) in enumerate(
        [("PT", "101"), ("FIC", "202"), ("LT", "303"), ("TT", "404")]
    ):
        cy = y0 + r * h + h / 2
        page.draw_circle(
            (x0 + h / 2, cy), h / 2
        )  # touching the rules and the frame's corners
        _text(page, x0 + h + 6, cy + 3, f"{letters}-{number}")


INDEX = [("PT", "101"), ("FIC", "202"), ("LT", "303"), ("TT", "404")]


def rows_table(page, *, left_rule=False):
    """An instrument index ruled with LEVEL rules only (each rule a run of its own), or with a left rule and no right rule: circles
    in the first column touch the rules above and below them. Not a drawing."""
    x0, x1, y0, h = 40, 400, 100, 28
    for r in range(len(INDEX) + 1):
        page.draw_line((x0, y0 + r * h), (x1, y0 + r * h))
    if left_rule:
        page.draw_line((x0, y0), (x0, y0 + len(INDEX) * h))
    for r, (letters, number) in enumerate(INDEX):
        cy = y0 + r * h + h / 2
        page.draw_circle((x0 + h / 2, cy), h / 2)
        _text(page, x0 + h + 6, cy + 3, f"{letters}-{number}")
        _text(page, x0 + 160, cy + 3, "invented service")


def pill_form(page):
    """A form of PILL-shaped field boxes (wholly rounded ends) of one size, aligned, each with a tag inside, joined by leader lines.
    Not vessels; not a drawing."""
    for i, tag in enumerate(["V-301", "V-302", "V-303"]):
        x = 60 + i * 160
        page.draw_rect(pymupdf.Rect(x, 200, x + 80, 224), radius=0.5)
        _text(page, x + 22, 215, tag)
        if i:
            page.draw_line((x - 80, 212), (x, 212))
    _text(page, 40, 60, "Invented data form: fill in every field below.", 9)


def pieces(page):
    """One pipe from a pump to a valve drawn as 12 collinear pieces (every inner end held by the next piece, in line with it)."""
    page.draw_circle((100, 300), 20)
    _text(page, 88, 340, "P-101")
    for i in range(12):
        page.draw_line((120 + i * 10, 300), (130 + i * 10, 300))
    page.draw_polyline([(240, 294), (260, 306), (260, 294), (240, 306)], closePath=True)
    _text(page, 236, 288, "XV-201")


def staircase(page):
    """One pipe from a pump to a valve routed with twelve bends: every inner end is held by a line across it, but a route never
    closes on itself, so it is no frame."""
    page.draw_circle((100, 300), 20)
    _text(page, 88, 340, "P-101")
    x, y = 120, 300
    for _ in range(6):
        page.draw_line((x, y), (x + 10, y))
        page.draw_line((x + 10, y), (x + 10, y + 10))
        x, y = x + 10, y + 10
    page.draw_line((x, y), (240, y))
    page.draw_polyline(
        [(240, y - 6), (260, y + 6), (260, y - 6), (240, y + 6)], closePath=True
    )
    _text(page, 236, y - 12, "XV-201")


def rack(
    page,
    *,
    n=4,
    gap=20.0,
    x=60.0,
    y=240.0,
    length=300.0,
    second_vessel=False,
    numbers_between=False,
    labels=False,
    first=201,
):
    """A PIPE RACK: a vessel with `n` parallel lines `gap` apart, equal start and end x, each to its own valve (or all to a second
    vessel), each with its line number printed just above it (or midway between the lines). A drawing, never a table."""
    span = gap * (n + 1)
    page.draw_rect(pymupdf.Rect(x, y, x + 60, y + span), radius=0.5)
    _text(page, x + 15, y + span / 2 + 3, f"V-{first - 100}")
    end = x + length
    if second_vessel:
        page.draw_rect(pymupdf.Rect(end, y, end + 60, y + span), radius=0.5)
        _text(page, end + 15, y + span / 2 + 3, f"V-{first - 99}")
    for i in range(n):
        ly = y + gap * (i + 1)
        page.draw_line((x + 60, ly), (end, ly))
        if not second_vessel:
            page.draw_polyline(
                [(end, ly - 5), (end + 20, ly + 5), (end + 20, ly - 5), (end, ly + 5)],
                closePath=True,
            )
            _text(page, end + 24, ly + 3, f"XV-{first + i}", 6)
        _text(
            page,
            x + 110,
            ly + (gap / 2 + 2 if numbers_between or labels else -2),
            "STEAM" if labels else f'2"-P-{3001 + i}-A1',
            6,
        )


INDEX5 = [*INDEX, ("PI", "505")]


def index_from_tops(page, rows=None):
    """An instrument index whose rules start at each first-column circle's TOP point and run across its row."""
    x0, y0, h = 40, 100, 28
    for r, (letters, number) in enumerate(rows or INDEX5):
        cy = y0 + r * h + h / 2
        page.draw_circle((x0 + h / 2, cy), h / 2)
        page.draw_line((x0 + h / 2, cy - h / 2), (400, cy - h / 2))
        _text(page, x0 + h + 6, cy + 3, f"{letters}-{number}")


def tight_table(page, rows=INDEX5):
    """A tight table: 11 pt rows, 8 pt text, row-height circles in the first column."""
    x0, y0, h = 40, 100, 11
    for r in range(len(rows) + 1):
        page.draw_line((x0, y0 + r * h), (400, y0 + r * h))
    for r, (letters, number) in enumerate(rows):
        cy = y0 + r * h + h / 2
        page.draw_circle((x0 + h / 2, cy), h / 2)
        _text(page, x0 + h + 4, cy + 3, f"{letters}-{number}", 8)


PUMPS = [("P", str(101 + i)) for i in range(5)]


def pump_list(page):
    """The tight table listing PUMPS (a circle with a pump tag reads as a pump)."""
    tight_table(page, PUMPS)


def pump_index(page):
    """The index with rules from each circle's top point, listing PUMPS: its rules end ON the circles, so they are no table
    ruling, and a pump is equipment: only the LIST rule tells it from a drawing."""
    index_from_tops(page, PUMPS)


def bubbles_only(page):
    """Two instrument bubbles joined by a line and nothing else: a loop diagram's kind of page, no P&ID by itself."""
    _bubble(page, 100, 200, "PT", "101")
    _bubble(page, 300, 200, "PI", "102")
    page.draw_line((114, 200), (286, 200))
    _bubble(page, 500, 200, "TT", "103")
    page.draw_line((314, 200), (486, 200))


def ambiguous_tag(page):
    """A tag printed midway above two valves: about as near each, so it names neither."""
    page.draw_circle((20, 300), 20)
    _text(page, 10, 340, "P-102")
    for x in (100, 160):
        page.draw_polyline(
            [(x, 294), (x + 20, 306), (x + 20, 294), (x, 306)], closePath=True
        )
    page.draw_line((40, 300), (100, 300))
    page.draw_line((120, 300), (160, 300))
    page.draw_line((180, 300), (240, 300))
    page.draw_circle((260, 300), 20)
    _text(page, 255, 340, "P-101")
    _text(page, 130, 285, "XV-777", 6)


def dense_sheet(page, seed=7):
    """About 10,000 drawn items: 400 bundles of 10 parallel 140 pt lines, 1,500 circles, 3,000 words (invented, seeded)."""
    import random

    rnd = random.Random(seed)
    shape = page.new_shape()
    for _ in range(400):
        x, y = rnd.uniform(20, 2200), rnd.uniform(20, 1500)
        for i in range(10):
            shape.draw_line((x, y + i * 4), (x + 140, y + i * 4))
            shape.finish()
    for _ in range(1500):
        shape.draw_circle(
            (rnd.uniform(20, 2300), rnd.uniform(20, 1600)), rnd.choice((6, 8, 10))
        )
        shape.finish()
    shape.commit()
    writer = pymupdf.TextWriter(
        page.rect
    )  # one write for all the words (3,000 insert_text calls take seconds)
    for i in range(3000):
        word = (
            rnd.choice(("PT", "FIC", "LT")) + f"-{100 + i % 900}"
            if i % 2
            else "invented"
        )
        writer.append((rnd.uniform(20, 2300), rnd.uniform(20, 1650)), word, fontsize=6)
    writer.write_text(page)


def field_form(page):
    """A form of rounded field boxes holding tags, joined by leader lines: rounded corners, not a vessel's heads. Not a drawing."""
    for i, tag in enumerate(["V-301", "V-302", "TK-303"]):
        x = 60 + i * 160
        page.draw_rect(pymupdf.Rect(x, 200, x + 70, 230), radius=0.15)
        _text(page, x + 15, 219, tag)
        if i:
            page.draw_line((x - 90, 215), (x, 215))
    _text(page, 40, 60, "Invented data form: fill in every field below.", 9)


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
    assert said.startswith(
        f"LINES OF THIS PAGE, {LABEL_WORDS} ("
    )  # the label, word for word
    assert "flow direction was not read" in said and "PROCESS LINES" not in said
    assert f"line {LINE_NO}" in said and "PSV-9401 (relief valve)" in said
    assert "Not joined to another symbol by a line read here: TT-102." in said


def test_a1_the_summary_caps_its_symbols_line_with_a_mark(monkeypatch):
    monkeypatch.setattr(G, "MAX_SUMMARY_SYMBOLS", 2)
    said = G.summary(_graph(pid))
    symbols = next(ln for ln in said.splitlines() if ln.startswith("Symbols: "))
    assert symbols.count("(") == 3 and symbols.endswith(
        ", and 4 more (not listed here)."
    )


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


def test_a3_a_page_past_the_item_cap_is_too_many_lines_and_nothing_is_converted(
    monkeypatch,
):
    monkeypatch.setattr(G, "MAX_ITEMS", 200)
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=595)
    dense(page)
    raw = G.raw_page(page)
    assert raw["items"] == 300 and raw["paths"] == []  # counted, never converted
    assert G.graph_of(raw).state == G.TOO_DENSE
    assert _graph(pid).state == G.READ  # a page under the cap is read as before


@pytest.mark.parametrize(
    "make", [pieces, staircase], ids=["collinear-pieces", "twelve-bends"]
)
def test_a2_a_pipe_drawn_in_many_pieces_or_bends_is_a_connection_not_a_frame(make):
    graph = _graph(make)
    assert graph.state == G.READ
    assert _links(graph) == {(G.PROCESS, frozenset({"P-101", "XV-201"}), ())}


@pytest.mark.parametrize(
    ("kw", "expected"),
    [
        ({}, {(f"XV-{201 + i}", f'2"-P-{3001 + i}-A1') for i in range(4)}),
        (
            {"n": 6, "gap": 14},
            {(f"XV-{201 + i}", f'2"-P-{3001 + i}-A1') for i in range(6)},
        ),
        (
            {"n": 5, "second_vessel": True, "numbers_between": True},
            {("V-102", f'2"-P-{3001 + i}-A1') for i in range(5)},
        ),
    ],
    ids=["4-lines-20pt", "6-lines-14pt", "5-lines-between-vessels"],
)
def test_a2_a_pipe_rack_with_its_line_numbers_is_no_table(kw, expected):
    graph = _graph(rack, **kw)
    assert graph.state == G.READ
    got = {
        (next(t for t in members if t != "V-101"), numbers[0])
        for _k, members, numbers in _links(graph)
    }
    assert got == expected and all(
        len(m) == 2 and "V-101" in m for _k, m, _n in _links(graph)
    )
    assert "Not joined" not in G.summary(graph)


def test_a2_a_pipe_rack_with_plain_labels_between_its_lines_is_still_no_table():
    """Words that are no line number, between the lines: only the ends on the valves tell a rack from a table."""
    graph = _graph(rack, labels=True)
    assert {frozenset(m) for _k, m, _n in _links(graph)} == {
        frozenset({"V-101", f"XV-{201 + i}"}) for i in range(4)
    }


def test_a2_each_word_rule_of_table_ruling_holds_on_its_own():
    """Parallel rules with no symbol at their ends: words between them make a table, but a line number (wherever it stands) and
    any word printed on a rule do not."""
    lines = [((100.0, y), (400.0, y)) for y in (100.0, 120.0, 140.0, 160.0)]

    def words(texts):
        return [(150.0, y0, 190.0, y0 + 7, t) for y0, t in texts]

    assert L._ruling(lines, words([(106, "duty"), (126, "duty"), (146, "duty")])) == {
        0,
        1,
        2,
        3,
    }  # row text: a table
    assert (
        L._ruling(
            lines,
            words(
                [(106, '2"-P-3001-A1'), (126, '2"-P-3002-A1'), (146, '2"-P-3003-A1')]
            ),
        )
        == set()
    )  # numbers
    assert (
        L._ruling(lines, words([(111.5, "STEAM"), (131.5, "STEAM"), (151.5, "STEAM")]))
        == set()
    )  # words on the rules
    # the second rule ends on the pump's round outline
    pump = G.Shape(G.CIRCLE, (400.0, 100.0, 440.0, 140.0))
    assert 1 not in L._ruling(
        lines, words([(106, "duty"), (126, "duty"), (146, "duty")]), [pump]
    )  # a pipe is never a rule


def test_a2_a_mixed_page_says_no_symbol_is_unjoined_that_a_line_joins():
    def mixed(page):
        pid(page)
        rack(page, x=500, y=80, length=230, first=211)

    graph = _graph(mixed)
    links = _links(graph)
    assert {
        (G.PROCESS, frozenset({"V-111", f"XV-{211 + i}"}), (f'2"-P-{3001 + i}-A1',))
        for i in range(4)
    } <= links
    assert (
        G.PROCESS,
        frozenset({"P-101", "XV-201"}),
        (),
    ) in links  # the P&ID part is read as before
    alone = next(
        ln for ln in G.summary(graph).splitlines() if ln.startswith("Not joined")
    )
    assert (
        alone == "Not joined to another symbol by a line read here: TT-102."
    )  # only the one truly not joined


@pytest.mark.parametrize(
    "make",
    [
        table,
        circle_table,
        field_form,
        text_page,
        rows_table,
        lambda p: rows_table(p, left_rule=True),
        pill_form,
        index_from_tops,
        tight_table,
        pump_list,
        pump_index,
        bubbles_only,
    ],
    ids=[
        "table",
        "circles",
        "fields",
        "text",
        "level-rules",
        "left-rule",
        "pills",
        "index-from-tops",
        "tight-table",
        "pump-list",
        "pump-index",
        "bubbles",
    ],
)
def test_a4_a_page_that_is_no_drawing_produces_nothing(make):
    graph = _graph(make)
    assert graph.state == G.NOT_PID and graph.nodes == [] and graph.links == []
    assert G.summary(graph) == ""


def test_a4_a_grid_joins_nothing_and_rounded_corners_are_no_vessel():
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=595)
    circle_table(page)
    raw = G.raw_page(page)
    shapes, segs, dots = G._split(raw["paths"])
    root, grid = G._runs(segs[G.PROCESS], dots)
    assert set(root) == L._frames(
        segs[G.PROCESS], root, grid
    )  # every run of the grid is a frame
    page = doc.new_page(width=842, height=595)
    field_form(page)
    shapes, _segs, _dots = G._split(G.raw_page(page)["paths"])
    assert {s.shape for s in shapes} == {G.UNKNOWN}  # never a capsule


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
    assert S.current_pages(aim_db, doc) is None  # never read: nothing is served
    S.read_document(aim_db, doc)
    pages = S.current_pages(aim_db, doc)
    assert {n: g.state for n, g in pages.items()} == {
        1: G.READ,
        2: G.NO_VECTORS,
        3: G.NOT_PID,
    }
    assert _links(pages[1]) == _links(_graph(pid))  # the stored graph is the graph read
    aim_db.execute("UPDATE documents SET sha256 = 'a-new-file' WHERE id = ?", (doc,))
    aim_db.commit()
    assert S.current_pages(aim_db, doc) is None  # an old file's reading is never served
    S.read_document(aim_db, doc)
    assert S.current_pages(aim_db, doc)[1].state == G.READ


def test_a5_the_backfill_gives_way_and_goes_on_where_it_stopped(aim_db, tmp_path):
    doc = _paper(aim_db, tmp_path, [pid, scan, pid])
    got = S.read_document(
        aim_db, doc, should_stop=lambda: True
    )  # real work waits: one page, then give way
    assert got["state"] == S.READING and got["next_page"] == 2
    assert S.current_pages(aim_db, doc) is None  # a part reading is never served
    got = S.read_document(
        aim_db, doc, max_seconds=0.0
    )  # a spent time budget: one more page, kept
    assert got["state"] == S.READING and got["next_page"] == 3
    got = S.read_document(aim_db, doc)
    assert got["state"] == G.READ and got["pages"] == 1  # only the last page was left
    assert {n: g.state for n, g in S.current_pages(aim_db, doc).items()} == {
        1: G.READ,
        2: G.NO_VECTORS,
        3: G.READ,
    }


def test_a5_nothing_is_read_at_ingestion_and_the_idle_backfill_reads_a_drawing(
    aim_db, tmp_path, monkeypatch
):
    from app import db, drawing_tags

    monkeypatch.setattr(db, "connect", lambda: aim_db)
    doc = _paper(aim_db, tmp_path, [pid], doc="doc_pid_ingest", doc_class="P&ID")
    drawing_tags.on_indexed(doc)  # the tags are read at ingestion
    assert (
        S.current_pages(aim_db, doc) is None
    )  # the lines are not: the ingestion line is never held by them
    assert (
        S.backfill_one(aim_db) is True
    )  # a drawing whose tags were read, with no reading of its lines
    assert S.current_pages(aim_db, doc)[1].state == G.READ
    assert S.backfill_one(aim_db) is False  # nothing left


def test_a5_a_record_that_cannot_be_written_is_a_failed_record_else_set_aside(
    aim_db, tmp_path, monkeypatch
):
    from app import db, drawing_tags

    monkeypatch.setattr(db, "connect", lambda: aim_db)
    doc = _paper(aim_db, tmp_path, [pid], doc="doc_pid_fail", doc_class="P&ID")
    drawing_tags.on_indexed(doc)

    def broken(*_a, **_k):
        raise RuntimeError("invented write fault")

    monkeypatch.setattr(S, "_write", broken)
    assert S.read_document(aim_db, doc)["state"] == "failed"
    assert (
        aim_db.execute(
            "SELECT state FROM pid_graph_reads WHERE document_id = ?", (doc,)
        )
        .fetchone()[0]
        .startswith("failed")
    )
    assert (
        S.backfill_one(aim_db) is False
    )  # a failed reading is not asked again for the same file
    aim_db.execute("DELETE FROM pid_graph_reads")
    aim_db.commit()
    monkeypatch.setattr(S, "_record", broken)
    monkeypatch.setattr(S, "_BACK_OFF", {})
    assert S.read_document(aim_db, doc)["state"] == "failed"
    assert doc in S._BACK_OFF  # set aside for an hour
    assert S.backfill_one(aim_db) is False  # never heads the queue meanwhile


def _review_paper(conn, doc, paper=None, cancelled=None):
    return U.with_unread(
        conn, doc, paper or load_paper(conn, doc), load_paper, cancelled
    )


def _named(paper):
    return [(i["where"], i["why"]) for i in paper.unread]


def test_a6_the_review_material_of_a_drawing_page_carries_the_summary_with_its_label(
    aim_db, tmp_path
):
    doc = _paper(aim_db, tmp_path, [pid, scan, text_page])
    changes = aim_db.total_changes
    paper = _review_paper(aim_db, doc)
    assert (
        aim_db.total_changes == changes
    )  # read in memory: a review run never writes the database
    assert LABEL_WORDS in paper.readings[1] and "XV-201 (valve)" in paper.readings[1]
    assert (
        LABEL_WORDS not in paper.pages[1]
    )  # never the paper's own text: no quote check or number reading rests on it
    shown = paper.text_with_markers()
    assert shown.index("=== PAGE 1 ===") < shown.index(
        LABEL_WORDS
    )  # given with its page, after the page's own text
    # the scan: already named as a page not read (no text), so not named twice; the text page (no drawing) is never named
    assert _named(paper) == [("page 2", U.NO_TEXT)]
    rows = [c.as_dict() for c in U.read_calls(paper)]
    assert [r["code"] for r in rows if r["step"] == PP.STEP] == [
        "pages read for connections: 1; pages not read for connections: 2 connections_not_read"
    ]
    from app.aim_review import parts

    line = parts.qualify(
        {
            "label": "Met",
            "quote_unverified": "XV-201 (valve)",
            "code": "paper quote not found by code",
        },
        paper,
    )
    assert (
        line["label"] == "Question" and PP.FROM_LINES in line["code"]
    )  # a quote from the summary is never a verdict


def _scanned_with_text(page):
    scan(page)
    _text(
        page,
        40,
        60,
        "Invented text layer of a scanned drawing sheet, long enough to be read.",
        9,
    )


def test_a6_a_drawing_page_not_read_for_connections_is_said_in_its_own_words(
    aim_db, tmp_path, monkeypatch
):
    monkeypatch.setattr(G, "MAX_ITEMS", 200)
    doc = _paper(aim_db, tmp_path, [pid, _scanned_with_text, dense, text_page])
    paper = _review_paper(aim_db, doc)
    assert _named(paper) == [
        ("page 2", PP.NO_LINES),
        ("page 3", PP.TOO_MANY),
    ]  # page 4, text with no drawing: never named
    said = {
        i["where"]: i["sentence"]
        for i in U.from_calls([c.as_dict() for c in U.read_calls(paper)])
    }
    assert (
        said["page 2"]
        == f"Page 2: its connections were not read ({U.WHY_WORDS[PP.NO_LINES]})."
    )
    assert said["page 3"].startswith(
        "Page 3: its connections were not read (it holds too many drawn lines to read their connections"
    )
    assert "no drawn lines" not in said["page 3"] and not any(
        "picture part" in s for s in said.values()
    )
    assert "too many drawn lines to read their connections" in U.block(
        paper
    )  # the reviewer is told
    assert (
        U.summary(U.from_calls([c.as_dict() for c in U.read_calls(paper)]))
        == "Connections not read: pages 2, 3."
    )


def test_a6_a_scan_whose_picture_was_read_in_this_run_is_not_named(aim_db, tmp_path):
    from app import document_parts as DP

    doc = _paper(aim_db, tmp_path, [pid, scan])
    paper = load_paper(aim_db, doc)
    paper.parts = [
        {
            "kind": "page_picture",
            "part_no": 2,
            "page_no": 2,
            "state": DP.READ,
            "method": DP.CLAUDE_MCP,
            "text": "x",
        }
    ]
    paper = _review_paper(aim_db, doc, paper)
    assert (
        _named(paper) == []
    )  # the picture reading came back: the page has content; its lines are not said to be missing


def test_a6_the_review_reads_within_its_budget_and_honours_its_cancel(
    aim_db, tmp_path, monkeypatch
):
    doc = _paper(aim_db, tmp_path, [pid, pid, pid])
    monkeypatch.setattr(S, "REVIEW_PAGES", 1)
    paper = _review_paper(aim_db, doc)
    assert LABEL_WORDS in paper.readings[1] and 2 not in paper.readings
    assert _named(paper) == [("page 2", PP.NOT_YET), ("page 3", PP.NOT_YET)]
    said = U.from_calls([c.as_dict() for c in U.read_calls(paper)])[0]["sentence"]
    assert said.startswith(
        "Page 2: its connections were not read (it was not looked at for connections yet (past this review"
    )
    assert "drawn lines were not read" not in said
    monkeypatch.setattr(S, "REVIEW_PAGES", 20)
    paper = _review_paper(
        aim_db, doc, cancelled=lambda: True
    )  # cancelled: no page past the first is read
    assert _named(paper) == [("page 2", PP.NOT_YET), ("page 3", PP.NOT_YET)]


def test_a6_a_stored_reading_is_used_and_an_old_files_reading_is_read_again_in_memory(
    aim_db, tmp_path, monkeypatch
):
    doc = _paper(aim_db, tmp_path, [pid])
    S.read_document(aim_db, doc)  # the store, as the idle backfill fills it
    calls = []
    real = S.read_file
    monkeypatch.setattr(
        S, "read_file", lambda *a, **k: calls.append(1) or real(*a, **k)
    )
    assert (
        LABEL_WORDS in _review_paper(aim_db, doc).readings[1] and calls == []
    )  # the stored reading, no file read
    aim_db.execute("UPDATE documents SET sha256 = 'a-new-file' WHERE id = ?", (doc,))
    aim_db.commit()
    assert LABEL_WORDS in _review_paper(aim_db, doc).readings[1] and calls == [
        1
    ]  # never the old file's reading


def test_a6_a_pid_class_paper_with_no_page_read_says_its_scan_was_not_read_for_connections(
    aim_db, tmp_path
):
    doc = _paper(aim_db, tmp_path, [_scanned_with_text], doc_class="P&ID")
    paper = _review_paper(aim_db, doc)
    assert _named(paper) == [("page 1", PP.NO_LINES)]
    assert paper.readings == {}  # nothing is said as read


def test_a6_a_confirmed_drawings_scan_already_named_is_not_named_twice(
    aim_db, tmp_path
):
    doc = _paper(aim_db, tmp_path, [_scanned_with_text], kind="drawing")
    assert _named(_review_paper(aim_db, doc)) == [("page 1", "picture_part_not_read")]


def test_a6_any_other_paper_is_untouched(aim_db, tmp_path):
    doc = _paper(aim_db, tmp_path, [table, scan], doc="doc_form")
    paper = _review_paper(aim_db, doc)
    assert all(LABEL_WORDS not in str(v) for v in paper.readings.values())
    assert _named(paper) == [("page 2", U.NO_TEXT)]  # exactly as before this change
    assert not [c for c in U.read_calls(paper) if c.step == PP.STEP]  # no call row


def test_a6_a_paper_that_does_not_look_like_a_drawing_is_not_even_read_and_its_review_input_is_identical(
    aim_db, tmp_path, monkeypatch
):
    doc = _paper(aim_db, tmp_path, [text_page, scan], doc="doc_prose")

    def never(*_a, **_k):
        raise AssertionError("a paper that does not look like a drawing is never read")

    monkeypatch.setattr(S, "read_file", never)
    with faults.recording([]) as recorded:
        on = _review_paper(aim_db, doc)
    assert [
        c for c in recorded if c.step == PP.STEP
    ] == []  # no fault swallowed: the file was really never read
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


def test_a6_the_way_back_switch_turns_it_all_off(aim_db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "pid_graph_enabled", False)
    doc = _paper(aim_db, tmp_path, [pid])
    paper = _review_paper(aim_db, doc)
    assert all(LABEL_WORDS not in str(v) for v in paper.readings.values())
    assert S.backfill_one(aim_db) is False
    assert S.current_pages(aim_db, doc) is None  # nothing was read


def test_a6_a_single_line_or_loop_diagram_says_line_not_process_line(aim_db, tmp_path):
    doc = _paper(aim_db, tmp_path, [pid], doc="doc_single_line_9")
    said = _review_paper(aim_db, doc).readings[1]
    assert "- line: " in said and "process line" not in said
    doc = _paper(aim_db, tmp_path, [pid], doc="doc_pid_9")
    assert (
        "- process line: " in _review_paper(aim_db, doc).readings[1]
    )  # a P&ID keeps its process lines


def test_a5_a_table_of_an_early_build_without_next_page_never_raises(aim_db, tmp_path):
    aim_db.execute(
        "CREATE TABLE pid_graph_reads (document_id TEXT PRIMARY KEY, file_sha256 TEXT NOT NULL, version TEXT NOT NULL, "
        "state TEXT NOT NULL, read_at TEXT NOT NULL)"
    )
    doc = _paper(aim_db, tmp_path, [pid])
    aim_db.execute(
        "INSERT INTO pid_graph_reads VALUES (?, ?, 'pid-graph-1', 'read', 'x')",
        (doc, "x"),
    )
    aim_db.commit()
    assert (
        S.current_pages(aim_db, doc) is None
    )  # no such column: no reading, never an error (a review never alters it)
    assert (
        LABEL_WORDS in _review_paper(aim_db, doc).readings[1]
    )  # the review reads in memory
    assert (
        S.read_document(aim_db, doc)["state"] == G.READ
    )  # the store adds the column and reads again
    assert S.current_pages(aim_db, doc)[1].state == G.READ
    assert (
        G.READ_VERSION != "pid-graph-1"
    )  # every reading of the earlier rules is read again


def test_a1_a_loop_or_single_line_diagram_is_read_without_the_equipment_rule(
    aim_db, tmp_path
):
    doc = pymupdf.open()
    bubbles_only(doc.new_page(width=842, height=595))
    raw = G.raw_page(doc[0])
    assert (
        G.graph_of(raw).state == G.NOT_PID
    )  # bubbles joined to bubbles alone: no P&ID
    relaxed = G.graph_of(raw, relaxed=True)
    assert relaxed.state == G.READ and len(relaxed.links) == 2
    paper = _paper(aim_db, tmp_path, [bubbles_only], doc="doc_Loop_Diagram_7")
    S.read_document(aim_db, paper)  # the idle backfill reads it by the same rule
    assert S.current_pages(aim_db, paper)[1].state == G.READ
    aim_db.execute("DELETE FROM pid_graph_reads")
    aim_db.commit()
    said = _review_paper(aim_db, paper).readings[1]
    assert (
        "- line: PT-101 (instrument bubble) - PI-102 (instrument bubble)" in said
        and "process line" not in said
    )


def test_a1_a_tag_about_as_near_two_symbols_names_neither():
    graph = _graph(ambiguous_tag)
    assert graph.state == G.READ and "XV-777" not in _by_tag(graph)
    assert graph.loose_tags == 1
    assert (
        "1 tag(s) were not placed on a symbol (none recognised near it, or two about as near: never guessed)"
        in G.summary(graph)
    )


def test_a1_a_dense_sheet_is_read_in_under_two_seconds():
    import time

    doc = pymupdf.open()
    page = doc.new_page(width=2384, height=1684)
    dense_sheet(page)
    began = time.process_time()
    graph = G.read_page(page)
    took = time.process_time() - began
    raw = G.raw_page(page)
    assert (
        raw["items"] >= 9_000 and len(raw["words"]) == 3000
    )  # the sheet really is dense
    assert took < 2.0, f"{took:.2f} s"
    assert graph.state in (G.READ, G.NOT_PID)


def _dense_cad_sheet(page, n=64_000, region=(20, 700, 2360, 1660)):
    """An invented dense CAD sheet: `n` tiny strokes (hatching, text drawn as lines) in `region`, and above them a pump and a valve
    either side of the first tile border (x = 596 on an A1 sheet), the line between them CROSSING that border."""
    import random

    rnd = random.Random(3)
    shape = page.new_shape()
    for _ in range(n):
        x, y = rnd.uniform(region[0], region[2]), rnd.uniform(region[1], region[3])
        shape.draw_line((x, y), (x + 1.2, y + 0.9))
        shape.finish()
    shape.commit()
    page.draw_circle((540, 300), 20)
    _text(page, 528, 340, "P-101")
    page.draw_line((560, 300), (640, 300))
    page.draw_polyline([(640, 294), (660, 306), (660, 294), (640, 306)], closePath=True)
    _text(page, 636, 288, "XV-201")


def test_a3_a_dense_sheet_past_60000_items_is_read_tile_by_tile_and_a_line_crossing_a_tile_border_joins(
    monkeypatch,
):
    import time

    # this test is about the tiles and the join; a busy test machine must not end the read
    monkeypatch.setattr(G, "GRAPH_SECONDS", 60.0)

    doc = pymupdf.open()
    page = doc.new_page(width=2384, height=1684)
    _dense_cad_sheet(page)
    began = time.process_time()
    raw = G.raw_page(page)
    graph = G.graph_of(raw)
    took = time.process_time() - began
    assert (
        raw["items"] > 60_000 and raw["dense_tiles"] == 0
    )  # past the old hard cap; no part over its budget
    assert graph.state == G.READ
    assert _links(graph) == {
        (G.PROCESS, frozenset({"P-101", "XV-201"}), ())
    }  # joined across the tile border
    assert took < 10.0, f"{took:.2f} s"  # bounded


def test_a3_a_page_past_its_time_is_too_many_lines_not_a_part_read(monkeypatch):
    doc = pymupdf.open()
    page = doc.new_page(width=2384, height=1684)
    _dense_cad_sheet(page, n=2_000)
    raw = G.raw_page(page)
    assert G.graph_of(raw).state == G.READ
    monkeypatch.setattr(G, "GRAPH_SECONDS", -1.0)
    assert G.graph_of(raw).state == "too_many_lines"


def test_a3_a_part_of_a_sheet_past_its_budget_is_left_out_and_said_and_the_rest_is_read(
    monkeypatch,
):
    monkeypatch.setattr(G, "TILE_ITEMS", 1_000)
    doc = pymupdf.open()
    page = doc.new_page(width=2384, height=1684)
    _dense_cad_sheet(
        page, n=2_000, region=(1800, 1300, 2300, 1650)
    )  # all the hatching in the bottom-right part
    graph = G.read_page(page)
    assert graph.state == G.READ and graph.dense_tiles == 1
    assert _links(graph) == {(G.PROCESS, frozenset({"P-101", "XV-201"}), ())}
    assert (
        "1 of 16 parts of this page held too many drawn lines to follow"
        in G.summary(graph)
    )
    monkeypatch.setattr(
        G, "TILE_ITEMS", 1
    )  # every part past its budget: the page is too dense
    assert G.read_page(page).state == G.TOO_DENSE


def stacked_transmitters(page):
    """Three level transmitters stacked in a column at an even pitch, EACH on its own nozzle line from the vessel: real symbols
    joined to the vessel, never a list."""
    page.draw_rect(pymupdf.Rect(100, 180, 160, 290), radius=0.5)
    _text(page, 115, 238, "V-101")
    for i, y in enumerate((200, 234, 268)):
        page.draw_line((160, y), (286, y))  # leaves the bubble along its radius
        _bubble(page, 300, y, "LT", str(101 + i))


def test_a1_stacked_instruments_each_on_its_own_line_are_symbols_not_a_list():
    graph = _graph(stacked_transmitters)
    assert graph.state == G.READ
    assert {frozenset(m) for _k, m, _n in _links(graph)} == {
        frozenset({"V-101", f"LT-{101 + i}"}) for i in range(3)
    }


def test_a1_in_a_tight_rack_each_tag_goes_to_the_valve_it_stands_level_with():
    graph = _graph(rack, gap=10)
    assert graph.state == G.READ and graph.loose_tags == 0
    assert {frozenset(m) for _k, m, _n in _links(graph)} == {
        frozenset({"V-101", f"XV-{201 + i}"}) for i in range(4)
    }


def test_a5_a_change_of_class_reads_the_drawing_again(aim_db, tmp_path):
    assert (
        G.READ_VERSION == "pid-graph-6"
    )  # readings of the earlier rules are read again (5: sheets with their text drawn as lines read with recognised words)
    doc = _paper(aim_db, tmp_path, [bubbles_only], doc="doc_class_change")
    S.read_document(aim_db, doc)
    assert S.current_pages(aim_db, doc)[1].state == G.NOT_PID  # bubbles alone: no P&ID
    aim_db.execute(
        "UPDATE document_classification SET doc_class = 'SLD' WHERE document_id = ?",
        (doc,),
    )
    aim_db.commit()
    assert (
        S.current_pages(aim_db, doc) is None
    )  # read under the old class: never served
    assert S.backfill_one(aim_db) is True  # the idle back-fill reads it again
    assert S.current_pages(aim_db, doc)[1].state == G.READ
