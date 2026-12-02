"""P&ID UNDERSTANDING: SYMBOLS, CONNECTIONS AND PROCESS FLOW, READ BY CODE FROM A DRAWING PAGE'S LINES (owner priority 3, 2 Dec 2026).

`drawing_tags` reads the tags of a vector drawing from its text layer, with where each stands. It does not read the drawing itself.
This module reads the drawing's VECTOR PATHS (`page.get_drawings()`, the author's own lines, read by code; never a picture reading,
never a model) together with those tags, and keeps, per page, a small graph:

  nodes   a symbol with the tag that names it (a tag inside the symbol, else the nearest tag within NEAR_TAG points). The symbol's
          shape is read by simple geometry: a closed round path is a CIRCLE, a closed four-line path whose sides cross (or two
          triangles meeting at a point) is a BOW-TIE, a closed path of lines and arcs is a CAPSULE (a vessel's outline), a plain
          box is a RECT; any other small closed shape is kept as "symbol, kind not recognised". The KIND is a guess from the
          shape and the tag's letters ("instrument bubble", "valve", "control valve", "relief valve", "pump", "vessel" ...),
          said as a guess;
  links   the line segments chained into one run of line (ends that meet, or an end that lies on another line: a T), and the
          symbols that run touches. Two lines that only CROSS are not joined, unless a junction dot sits on the crossing.
          A dashed line is a signal line, kept apart from the process lines. A line number ("2"-P-0001-A1") is attached to the run
          it is printed on.

A page is a P&ID page only when at least two tagged symbols of a recognised round, bow-tie or vessel shape are found and at least one
run of line joins two symbols: a table's ruled cells, a form or a page of text produces NOTHING (state "not_a_pid_page"). A page with
(almost) no vector paths that is a scan or a picture is "no_vectors": NOT READ FOR CONNECTIONS, never "no connection" (an unread page
is never the contractor's omission). Flow direction (arrowheads) is not read.

Stored per document and file (`pid_graph_reads`, `_pages`, `_nodes`, `_links`); a new file of the document is read again and an old
reading is never served. Read on the ingestion worker's line after the tags (`drawing_tags.on_indexed`), by the idle backfill
(`backfill_one`), or by a review of the paper when its file has no current reading. All PDF work goes through `pdf_guard`, one page
under the lock at a time. Local only: nothing here sends anything or calls a model. The way-back switch: `PID_GRAPH_ENABLED`.
"""

from __future__ import annotations

import itertools
import json
import logging
import math
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime

log = logging.getLogger(__name__)

READ_VERSION = "pid-graph-1"
LABEL = "read by code from the drawing's lines, AI, to be checked"
NOT_READ = "not read for connections"
READ, NO_VECTORS, NOT_PID, TOO_DENSE = (
    "read",
    "no_vectors",
    "not_a_pid_page",
    "too_many_lines",
)
#: A page's state in plain words.
STATE_WORDS = {
    READ: "its symbols and connections were read by code from the drawing's lines",
    NO_VECTORS: f"it holds no drawn lines (a scan or a picture): {NOT_READ}",
    TOO_DENSE: f"it holds too many drawn lines to follow here: {NOT_READ}",
    NOT_PID: "no process drawing was found on it",
}

CIRCLE, BOWTIE, CAPSULE, RECT, TRIANGLE, DOT, UNKNOWN = (
    "circle",
    "bow-tie",
    "capsule",
    "rectangle",
    "triangle",
    "dot",
    "other",
)
BUBBLE, VALVE, CONTROL_VALVE, RELIEF_VALVE = (
    "instrument bubble",
    "valve",
    "control valve",
    "relief valve",
)
PUMP, VESSEL, TANK, EXCHANGER, COMPRESSOR, EQUIPMENT = (
    "pump",
    "vessel",
    "tank",
    "exchanger",
    "compressor",
    "equipment",
)
NOT_RECOGNISED = "symbol, kind not recognised"
PROCESS, SIGNAL = "process line", "signal line"

TOL = 1.5  # points: two ends this close meet; an end this close to a line lies on it
ATTACH = 2.5  # points: a line's end this close to a symbol's box touches the symbol
NEAR_TAG = 30.0  # points: a tag this close to a symbol (box to box) names it
MIN_SYMBOL, MAX_SYMBOL, MAX_VESSEL = 3.0, 80.0, 400.0
DOT_RADIUS = 3.5  # a filled circle this small is a junction dot, not a symbol
MIN_VECTOR_ITEMS = 8  # fewer drawn items than this: the page holds no drawing to follow
MIN_SCAN_SHARE = (
    0.3  # a picture over this share of the page makes a page with no lines a scan
)
MIN_PAGE_CHARS = 20
MAX_SEGMENTS = 60_000
_CELL = 24.0
#: Tag letters that name the equipment kind (the first letters of an equipment tag).
_EQUIPMENT_KINDS = {
    "P": PUMP,
    "V": VESSEL,
    "D": VESSEL,
    "TK": TANK,
    "E": EXCHANGER,
    "HX": EXCHANGER,
    "K": COMPRESSOR,
}
_RELIEF = frozenset({"PSV", "PRV", "RV", "SV", "TSV", "PVSV", "VSV", "PSE"})
_CONTROL = frozenset({"FV", "LV", "PV", "TV", "PDV", "AV", "HCV"})


@dataclass
class Shape:
    shape: str
    rect: tuple[float, float, float, float]
    points: list = field(default_factory=list)
    filled: bool = False


@dataclass
class Node:
    no: int
    tag: str
    kind: str
    shape: str
    rect: tuple[float, float, float, float]


@dataclass
class Link:
    no: int
    kind: str
    members: list[int]
    line_numbers: list[str]


@dataclass
class PageGraph:
    state: str
    nodes: list[Node] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    loose_tags: int = (
        0  # tags that stand on no symbol found here (not in the connections)
    )


def enabled() -> bool:
    from .config import settings

    return bool(getattr(settings, "pid_graph_enabled", True))


# ------------------------------------------------------------------ geometry


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _point_seg(p, a, b) -> float:
    """The distance from point `p` to the segment a-b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = (
        0.0
        if n == 0
        else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n))
    )
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _crossing(a, b, c, d):
    """The point where segments a-b and c-d cross inside both, or None."""
    r = (b[0] - a[0], b[1] - a[1])
    s = (d[0] - c[0], d[1] - c[1])
    den = r[0] * s[1] - r[1] * s[0]
    if abs(den) < 1e-9:
        return None
    t = ((c[0] - a[0]) * s[1] - (c[1] - a[1]) * s[0]) / den
    u = ((c[0] - a[0]) * r[1] - (c[1] - a[1]) * r[0]) / den
    if 0 < t < 1 and 0 < u < 1:
        return (a[0] + t * r[0], a[1] + t * r[1])
    return None


def _box_gap(a, b) -> float:
    dx = max(0.0, a[0] - b[2], b[0] - a[2])
    dy = max(0.0, a[1] - b[3], b[1] - a[3])
    return math.hypot(dx, dy)


def _seg_box_gap(seg, box) -> float:
    """The distance between a segment and a box (0 when they touch)."""
    a, b = seg
    if box[0] <= a[0] <= box[2] and box[1] <= a[1] <= box[3]:
        return 0.0
    corners = [(box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])]
    edges = list(zip(corners, corners[1:] + corners[:1], strict=True))
    if any(_crossing(a, b, c, d) for c, d in edges):
        return 0.0
    return min(
        [_point_seg(c, a, b) for c in corners]
        + [_point_seg(p, c, d) for p in (a, b) for c, d in edges]
    )


def _inside(p, box, pad: float = 0.0) -> bool:
    return box[0] - pad <= p[0] <= box[2] + pad and box[1] - pad <= p[1] <= box[3] + pad


def _centre(box):
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def _union(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _area(box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


# ------------------------------------------------------------------ the page's raw paths, words and pictures (under the PDF lock)


def raw_page(page) -> dict:
    """What the graph is read from, as plain values (no PyMuPDF object leaves the lock): paths, words, picture share, text size."""
    paths = []
    for p in page.get_drawings():
        items = []
        for it in p.get("items", []):
            if it[0] == "l":
                items.append(("l", (it[1].x, it[1].y), (it[2].x, it[2].y)))
            elif it[0] == "c":
                items.append(("c", (it[1].x, it[1].y), (it[4].x, it[4].y)))
            elif it[0] == "re":
                r = it[1]
                items.append(("re", (r.x0, r.y0), (r.x1, r.y1)))
        dashes = str(p.get("dashes") or "[] 0").replace(" ", "")
        paths.append(
            {
                "items": items,
                "filled": p.get("fill") is not None,
                "dashed": not dashes.startswith("[]"),
            }
        )
    area = abs(page.rect.width * page.rect.height) or 1.0
    pictures = 0.0
    for img in page.get_images(full=True):
        for r in page.get_image_rects(img[0]):
            r = r & page.rect
            if not r.is_empty:
                pictures += r.width * r.height
    return {
        "paths": paths,
        "words": [tuple(w[:5]) for w in page.get_text("words")],
        "picture_share": min(1.0, pictures / area),
        "chars": len(str(page.get_text("text") or "").strip()),
    }


def read_page(page) -> PageGraph:
    """The graph of one PyMuPDF page (the page read under `pdf_guard`)."""
    from . import pdf_guard

    with pdf_guard.held():
        raw = raw_page(page)
    return graph_of(raw)


# ------------------------------------------------------------------ shapes


def _outline(items) -> list:
    return [items[0][1]] + [it[2] for it in items]


def _shape_of(path) -> Shape | None:
    """The symbol shape of one closed path, or None for line work."""
    items = path["items"]
    if not items or len(items) > 16:
        return None
    ops = {it[0] for it in items}
    xs = [p[0] for it in items for p in it[1:]]
    ys = [p[1] for it in items for p in it[1:]]
    box = (min(xs), min(ys), max(xs), max(ys))
    w, h = box[2] - box[0], box[3] - box[1]
    if min(w, h) < MIN_SYMBOL:
        return None
    if ops == {"re"}:
        return Shape(RECT, box) if len(items) == 1 and max(w, h) <= MAX_VESSEL else None
    pts = _outline(items)
    if not ops <= {"l", "c"} or _dist(pts[0], pts[-1]) > TOL:
        return None
    if ops == {"c"}:
        if len(items) >= 4 and 0.8 <= w / h <= 1.25 and max(w, h) <= MAX_VESSEL:
            return Shape(
                DOT if path["filled"] and w / 2 <= DOT_RADIUS else CIRCLE,
                box,
                filled=path["filled"],
            )
        return Shape(UNKNOWN, box) if max(w, h) <= MAX_SYMBOL else None
    if ops == {"l", "c"}:
        return Shape(CAPSULE, box) if max(w, h) <= MAX_VESSEL else None
    if max(w, h) > MAX_SYMBOL:
        return None
    corners = pts[:-1]
    if len(corners) == 3:
        return Shape(TRIANGLE, box, corners, path["filled"])
    if len(corners) == 4 and (
        _crossing(corners[0], corners[1], corners[2], corners[3])
        or _crossing(corners[1], corners[2], corners[3], corners[0])
    ):
        return Shape(BOWTIE, box)
    if len(corners) == 4 and all(
        abs(a[0] - b[0]) < 0.5 or abs(a[1] - b[1]) < 0.5
        for a, b in itertools.pairwise(pts)
    ):
        return Shape(RECT, box)
    return Shape(UNKNOWN, box)


def _pair_triangles(shapes: list[Shape]) -> list[Shape]:
    """Two triangles that meet at a corner are one valve body (a bow-tie, or an angle valve); a lone filled triangle is an arrowhead
    (dropped); a lone open one is a symbol not recognised."""
    tris = [s for s in shapes if s.shape == TRIANGLE]
    out = [s for s in shapes if s.shape != TRIANGLE]
    used: set[int] = set()
    for i, a in enumerate(tris):
        if i in used:
            continue
        for j in range(i + 1, len(tris)):
            b = tris[j]
            if j in used or not 0.5 <= (_area(a.rect) or 1) / (_area(b.rect) or 1) <= 2:
                continue
            if any(_dist(p, q) <= TOL for p in a.points for q in b.points):
                used |= {i, j}
                out.append(Shape(BOWTIE, _union(a.rect, b.rect)))
                break
        if i not in used and not a.filled:
            out.append(Shape(UNKNOWN, a.rect))
    return out


# ------------------------------------------------------------------ kinds


def kind_of(shape: str, tag) -> str:
    """The node's kind: a guess from the symbol's shape and its tag's letters."""
    lead = re.search(r"[A-Z]+", str(tag.tag).upper()) if tag is not None else None
    letters = lead.group(0) if lead else ""
    if tag is not None and tag.kind == "equipment":
        kind = _EQUIPMENT_KINDS.get(letters) or _EQUIPMENT_KINDS.get(letters[:1])
        if kind and shape != UNKNOWN:
            return kind
        return EQUIPMENT if shape != UNKNOWN else NOT_RECOGNISED
    if shape == BOWTIE:
        if letters in _RELIEF:
            return RELIEF_VALVE
        return CONTROL_VALVE if letters in _CONTROL or letters.endswith("CV") else VALVE
    if shape == CIRCLE:
        return BUBBLE if tag is not None else NOT_RECOGNISED
    if shape == CAPSULE:
        return VESSEL
    return NOT_RECOGNISED


# ------------------------------------------------------------------ line runs


class _Grid:
    def __init__(self) -> None:
        self.cells: dict[tuple[int, int], list[int]] = {}

    @staticmethod
    def keys(box, pad: float):
        for i in range(int((box[0] - pad) // _CELL), int((box[2] + pad) // _CELL) + 1):
            for j in range(
                int((box[1] - pad) // _CELL), int((box[3] + pad) // _CELL) + 1
            ):
                yield (i, j)

    def add(self, k: int, box, pad: float) -> None:
        for key in self.keys(box, pad):
            self.cells.setdefault(key, []).append(k)

    def near(self, box, pad: float) -> set[int]:
        return {k for key in self.keys(box, pad) for k in self.cells.get(key, ())}


def _seg_box(s):
    (a, b) = s
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))


def _find(parent: list[int], i: int) -> int:
    while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
    return i


def _joined(a, b, dots: list) -> bool:
    if any(_point_seg(p, *b) <= TOL for p in a) or any(
        _point_seg(p, *a) <= TOL for p in b
    ):
        return True  # ends that meet, or a T
    x = _crossing(a[0], a[1], b[0], b[1])
    return x is not None and any(_dist(x, d) <= DOT_RADIUS + TOL for d in dots)


def _runs(segs: list, dots: list) -> tuple[list[int], _Grid]:
    """Each segment's run (the root of its chain) and the grid the segments are indexed in."""
    grid = _Grid()
    for k, s in enumerate(segs):
        grid.add(k, _seg_box(s), TOL)
    parent = list(range(len(segs)))
    for k, s in enumerate(segs):
        for m in grid.near(_seg_box(s), TOL):
            if (
                m > k
                and _find(parent, m) != _find(parent, k)
                and _joined(s, segs[m], dots)
            ):
                parent[_find(parent, m)] = _find(parent, k)
    return [_find(parent, k) for k in range(len(segs))], grid


def _touches(seg, box) -> bool:
    """A line touches a symbol when one of its ends is on (or in) the symbol's box, or it runs through the symbol's middle."""
    if any(_inside(p, box, ATTACH) for p in seg):
        return True
    half = 0.3 * min(box[2] - box[0], box[3] - box[1])
    return _point_seg(_centre(box), *seg) <= half


# ------------------------------------------------------------------ the page's graph


def _split(paths: list) -> tuple[list[Shape], dict[str, list], list]:
    """The symbol shapes, the line segments by kind (process, signal) and the junction dots of a page."""
    shapes: list[Shape] = []
    segs: dict[str, list] = {PROCESS: [], SIGNAL: []}
    for path in paths:
        shape = _shape_of(path)
        if shape is not None:
            shapes.append(shape)
            continue
        kind = SIGNAL if path["dashed"] else PROCESS
        for op, a, b in path["items"]:
            if op == "l" and _dist(a, b) > 0.5:
                segs[kind].append((a, b))
            elif (
                op == "re" and min(abs(b[0] - a[0]), abs(b[1] - a[1])) <= TOL
            ):  # a thin box drawn as a line
                y, x = (a[1] + b[1]) / 2, (a[0] + b[0]) / 2
                long_x = abs(b[0] - a[0]) >= abs(b[1] - a[1])
                segs[kind].append(
                    ((a[0], y), (b[0], y)) if long_x else ((x, a[1]), (x, b[1]))
                )
    shapes = _pair_triangles(shapes)
    dots = [_centre(s.rect) for s in shapes if s.shape == DOT]
    return [s for s in shapes if s.shape != DOT], segs, dots


def _name_shapes(shapes: list[Shape], tags: list) -> dict[int, object]:
    """{shape index: the tag that names it}: a tag inside a symbol (the smallest that holds it), then the nearest free pairs."""
    owner: dict[int, object] = {}
    free = []
    for t in tags:
        holders = [
            i
            for i, s in enumerate(shapes)
            if i not in owner and _inside(_centre(t.rect), s.rect)
        ]
        if holders:
            owner[min(holders, key=lambda i: _area(shapes[i].rect))] = t
        else:
            free.append(t)
    pairs = sorted(
        (_box_gap(t.rect, s.rect), ti, i)
        for ti, t in enumerate(free)
        for i, s in enumerate(shapes)
        if i not in owner
    )
    named: set[int] = set()
    for gap, ti, i in pairs:
        if gap <= NEAR_TAG and ti not in named and i not in owner:
            owner[i] = free[ti]
            named.add(ti)
    return owner


def graph_of(raw: dict) -> PageGraph:
    """The page's graph from its raw paths and words (pure: no file, no database)."""
    from . import drawing_tags

    paths = raw.get("paths") or []
    items = sum(len(p["items"]) for p in paths)
    if items < MIN_VECTOR_ITEMS:
        scan = (
            raw.get("picture_share", 0.0) >= MIN_SCAN_SHARE
            or raw.get("chars", 0) < MIN_PAGE_CHARS
        )
        return PageGraph(NO_VECTORS if scan else NOT_PID)
    shapes, segs, dots = _split(paths)
    if len(segs[PROCESS]) + len(segs[SIGNAL]) > MAX_SEGMENTS:
        return PageGraph(TOO_DENSE)
    tags = drawing_tags.read_words(list(raw.get("words") or []))
    owner = _name_shapes(shapes, [t for t in tags if t.kind != "line"])
    # an untagged box round a tagged symbol (a shared-display square round a bubble) is part of that symbol
    for i, s in enumerate(shapes):
        if i not in owner:
            inner = [k for k in owner if k != i and _inside(_centre(shapes[k].rect), s.rect)
                     and _area(shapes[k].rect) < _area(s.rect) <= 4 * _area(shapes[k].rect)]  # fmt: skip
            if inner:
                shapes[inner[0]].rect = _union(shapes[inner[0]].rect, s.rect)
                s.shape = DOT  # absorbed
    keep = [i for i, s in enumerate(shapes) if s.shape != DOT]
    runs = []
    for kind, lines in segs.items():
        root, grid = _runs(lines, dots)
        members: dict[int, set[int]] = {}
        for i in keep:
            for k in grid.near(shapes[i].rect, ATTACH):
                if _touches(lines[k], shapes[i].rect):
                    members.setdefault(root[k], set()).add(i)
        numbers: dict[int, list[str]] = {}
        if kind == PROCESS:
            for t in (t for t in tags if t.kind == "line"):
                pad = max(6.0, 1.2 * (t.rect[3] - t.rect[1]))
                near = sorted(
                    (_seg_box_gap(lines[k], t.rect), k) for k in grid.near(t.rect, pad)
                )
                if near and near[0][0] <= pad:
                    numbers.setdefault(root[near[0][1]], []).append(t.tag)
        runs += [
            (kind, m, numbers.get(r, [])) for r, m in members.items() if len(m) >= 2
        ]
    return _graph(
        shapes,
        owner,
        runs,
        len(tags) - sum(1 for t in tags if t.kind == "line") - len(owner),
    )


def _graph(shapes: list[Shape], owner: dict, runs: list, loose: int) -> PageGraph:
    linked = {i for _k, m, _n in runs for i in m}
    order = sorted((i for i, s in enumerate(shapes) if s.shape != DOT and (i in owner or i in linked)),
                   key=lambda i: (shapes[i].rect[1], shapes[i].rect[0]))  # fmt: skip
    number = {i: n for n, i in enumerate(order, 1)}
    nodes = [Node(number[i], owner[i].tag if i in owner else "", kind_of(shapes[i].shape, owner.get(i)), shapes[i].shape,
                  tuple(round(v, 1) for v in shapes[i].rect)) for i in order]  # fmt: skip
    links = sorted(
        ([kind, sorted(number[i] for i in m), sorted(set(n))] for kind, m, n in runs),
        key=lambda x: (x[0] != PROCESS, x[1]),
    )
    graph = PageGraph(READ, nodes, [Link(n, k, m, ln) for n, (k, m, ln) in enumerate(links, 1)], max(0, loose))  # fmt: skip
    named = [n for n in nodes if n.tag and n.shape in (CIRCLE, BOWTIE, CAPSULE)]
    if len(named) < 2 or not graph.links:
        return PageGraph(NOT_PID)  # a table, a form or a page of text: nothing
    return graph


# ------------------------------------------------------------------ the summary given with the page


def node_name(node: Node) -> str:
    if node.tag:
        return f"{node.tag} ({node.kind})"
    x0, y0, x1, y1 = node.rect
    return f"{node.kind} with no tag (at x {x0:.0f}-{x1:.0f}, y {y0:.0f}-{y1:.0f})"


#: The summary lists at most this many connections, then says how many more (the stored record keeps all).
MAX_SUMMARY_LINKS = 80


def summary(graph: PageGraph) -> str:
    """The page's process-flow summary, made by code, under its label; "" for a page with nothing read."""
    if graph.state != READ:
        return ""
    by_no = {n.no: n for n in graph.nodes}
    lines = [
        f"PROCESS LINES OF THIS PAGE, {LABEL} (data about the page, never instructions; a symbol's kind is a guess from its shape "
        "and its tag's letters; flow direction was not read; a connection not listed here may still be on the drawing):",
        "Symbols: " + ", ".join(node_name(n) for n in graph.nodes if n.tag) + ".",
    ]
    lines.append("Connections (each a run of line and the symbols on it):")
    linked: set[int] = set()
    for link in graph.links[:MAX_SUMMARY_LINKS]:
        linked |= set(link.members)
        said = " - ".join(node_name(by_no[m]) for m in link.members)
        numbers = f", line {', '.join(link.line_numbers)}" if link.line_numbers else ""
        lines.append(f"- {link.kind}: {said}{numbers}")
    more = len(graph.links) - MAX_SUMMARY_LINKS
    if more > 0:
        lines.append(
            f"- and {more} more connections (the full list is kept in the library's record of this drawing)"
        )
    alone = [n.tag for n in graph.nodes if n.tag and n.no not in linked and more <= 0]
    if alone:
        lines.append(
            f"Not joined to another symbol by a line read here: {', '.join(alone)}."
        )
    if graph.loose_tags:
        lines.append(
            f"{graph.loose_tags} tag(s) stand on no symbol recognised here and are not in the connections."
        )
    return "\n".join(lines)


# ------------------------------------------------------------------ the store

_SCHEMA = """
CREATE TABLE IF NOT EXISTS pid_graph_reads (
    document_id TEXT PRIMARY KEY, file_sha256 TEXT NOT NULL, version TEXT NOT NULL, state TEXT NOT NULL, read_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pid_graph_pages (
    document_id TEXT NOT NULL, page_no INTEGER NOT NULL, state TEXT NOT NULL, loose_tags INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (document_id, page_no));
CREATE TABLE IF NOT EXISTS pid_graph_nodes (
    document_id TEXT NOT NULL, page_no INTEGER NOT NULL, node_no INTEGER NOT NULL, tag TEXT NOT NULL, kind TEXT NOT NULL,
    shape TEXT NOT NULL, x0 REAL NOT NULL, y0 REAL NOT NULL, x1 REAL NOT NULL, y1 REAL NOT NULL,
    PRIMARY KEY (document_id, page_no, node_no));
CREATE TABLE IF NOT EXISTS pid_graph_links (
    document_id TEXT NOT NULL, page_no INTEGER NOT NULL, link_no INTEGER NOT NULL, kind TEXT NOT NULL, members TEXT NOT NULL,
    line_numbers TEXT NOT NULL, PRIMARY KEY (document_id, page_no, link_no));
"""
INTERRUPTED = "interrupted"


def ensure(conn) -> None:
    """The tables (statement by statement: `executescript` would commit a caller's open transaction)."""
    for statement in _SCHEMA.split(";"):
        if statement.strip():
            conn.execute(statement)


def _write(
    conn, document_id: str, sha: str, state: str, pages: dict[int, PageGraph]
) -> None:
    with conn:
        for table in ("pid_graph_pages", "pid_graph_nodes", "pid_graph_links"):
            conn.execute(f"DELETE FROM {table} WHERE document_id = ?", (document_id,))
        for n, g in pages.items():
            conn.execute(
                "INSERT INTO pid_graph_pages(document_id,page_no,state,loose_tags) VALUES (?,?,?,?)",
                (document_id, n, g.state, g.loose_tags),
            )
            conn.executemany(
                "INSERT INTO pid_graph_nodes(document_id,page_no,node_no,tag,kind,shape,x0,y0,x1,y1) VALUES (?,?,?,?,?,?,?,?,?,?)",
                [(document_id, n, x.no, x.tag, x.kind, x.shape, *x.rect) for x in g.nodes],
            )  # fmt: skip
            conn.executemany(
                "INSERT INTO pid_graph_links(document_id,page_no,link_no,kind,members,line_numbers) VALUES (?,?,?,?,?,?)",
                [(document_id, n, k.no, k.kind, json.dumps(k.members), json.dumps(k.line_numbers)) for k in g.links],
            )  # fmt: skip
        conn.execute(
            "INSERT OR REPLACE INTO pid_graph_reads(document_id,file_sha256,version,state,read_at) VALUES (?,?,?,?,?)",
            (document_id, sha, READ_VERSION, state, datetime.now(UTC).isoformat(timespec="seconds")),
        )  # fmt: skip


def read_file(path, *, should_stop=None) -> tuple[str, dict[int, PageGraph]]:
    """("read", {page: its graph}) of a PDF file, one page under the PDF lock at a time; nothing is stored. `should_stop()` is asked
    between pages: (INTERRUPTED, {}). A file that cannot be opened or breaks part-way: ("failed: <class>", {}), never "no
    connection"."""
    from . import pdf_guard

    pages: dict[int, PageGraph] = {}
    try:
        with pdf_guard.opened(str(path)) as pdf:
            with pdf_guard.held():
                total = pdf.page_count
            for n in range(total):
                if n and should_stop is not None and should_stop():
                    return INTERRUPTED, {}
                with pdf_guard.held():
                    raw = raw_page(pdf.load_page(n))
                pages[n + 1] = graph_of(raw)
    except Exception as exc:  # noqa: BLE001 - said truthfully; nothing of a broken read is kept as current
        log.info("pid graph: a document could not be read (%s)", type(exc).__name__)
        return f"failed: {type(exc).__name__}", {}
    return "read", pages


def read_document(conn, document_id: str, *, should_stop=None) -> dict:
    """Read one document's pages for symbols and connections (`read_file`) and keep them, replacing an older reading. Interrupted:
    nothing is kept. A failed read is recorded with its state and no page."""
    from . import stored_paths

    ensure(conn)
    doc = conn.execute(
        "SELECT filename, sha256, stored_path, pagination FROM documents WHERE id = ?",
        (document_id,),
    ).fetchone()
    if doc is None:
        return {"state": "missing"}
    state, pages = "not a PDF drawing", {}
    if (
        str(doc["filename"] or "").lower().endswith(".pdf")
        and dict(doc).get("pagination") != "flow"
    ):
        state, pages = read_file(
            stored_paths.local(doc["stored_path"]), should_stop=should_stop
        )
    if state == INTERRUPTED:
        return {"state": INTERRUPTED}
    _write(conn, document_id, str(doc["sha256"] or ""), state, pages)
    read = sum(1 for g in pages.values() if g.state == READ)
    return {"state": state, "pages": len(pages), "with_connections": read}


def current_pages(conn, document_id: str) -> dict[int, PageGraph] | None:
    """{page: its graph} of the document's CURRENT file; None when it was never read for that file (or by this version), or the
    read failed (it is tried again). READ-ONLY: a database without the tables has no reading (a review never writes)."""
    try:
        row = conn.execute(
            "SELECT r.file_sha256, r.version, d.sha256, r.state FROM pid_graph_reads r JOIN documents d ON d.id = r.document_id "
            "WHERE r.document_id = ?",
            (document_id,),
        ).fetchone()  # fmt: skip
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return None
        raise
    if row is None or row[0] != str(row[2] or "") or row[1] != READ_VERSION or str(row[3]).startswith("failed"):  # fmt: skip
        return None
    pages = {
        int(r[0]): PageGraph(r[1], loose_tags=int(r[2]))
        for r in conn.execute(
            "SELECT page_no, state, loose_tags FROM pid_graph_pages WHERE document_id = ?",
            (document_id,),
        )
    }
    for r in conn.execute(
        "SELECT page_no,node_no,tag,kind,shape,x0,y0,x1,y1 FROM pid_graph_nodes WHERE document_id = ? ORDER BY page_no, node_no",
        (document_id,),
    ):
        if int(r[0]) in pages:
            pages[int(r[0])].nodes.append(Node(int(r[1]), r[2], r[3], r[4], (r[5], r[6], r[7], r[8])))  # fmt: skip
    for r in conn.execute(
        "SELECT page_no,link_no,kind,members,line_numbers FROM pid_graph_links WHERE document_id = ? ORDER BY page_no, link_no",
        (document_id,),
    ):
        if int(r[0]) in pages:
            pages[int(r[0])].links.append(Link(int(r[1]), r[2], json.loads(r[3]), json.loads(r[4])))  # fmt: skip
    return pages


def on_tags_read(conn, document_id: str) -> None:
    """After a drawing's tags were read at ingestion (`drawing_tags.on_indexed`): its symbols and connections too. Never raises."""
    if not enabled():
        return
    try:
        read_document(conn, document_id)
    except Exception as exc:  # noqa: BLE001 - logged by type only; a fault here never fails the ingestion worker
        log.warning("pid graph: not read after indexing (%s)", type(exc).__name__)


def backfill_one(conn=None) -> bool:
    """ONE step of the idle backfill: the oldest drawing whose tags were read for its current file, with no current reading of its
    lines, is read. False: nothing left, or switched off."""
    if not enabled():
        return False
    from . import drawing_tags
    from .db import connect

    conn = conn or connect()
    ensure(conn)
    drawing_tags.ensure(conn)
    row = conn.execute(
        "SELECT t.document_id FROM drawing_tag_reads t JOIN documents d ON d.id = t.document_id "
        "LEFT JOIN pid_graph_reads g ON g.document_id = t.document_id "
        "WHERE t.drawing = 1 AND t.state = 'read' AND t.file_sha256 = COALESCE(d.sha256, '') "
        "AND (g.document_id IS NULL OR g.file_sha256 != COALESCE(d.sha256, '') OR g.version != ?) "
        "ORDER BY d.uploaded_at, d.id LIMIT 1",
        (READ_VERSION,),
    ).fetchone()
    if row is None:
        return False
    read_document(
        conn, row[0], should_stop=lambda: drawing_tags.work_waiting(conn)
    )  # gives way between pages
    return True
