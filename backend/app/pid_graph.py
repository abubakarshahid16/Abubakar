"""P&ID UNDERSTANDING: SYMBOLS, CONNECTIONS AND PROCESS FLOW, READ BY CODE FROM A DRAWING PAGE'S LINES (owner priority 3, 2 Dec 2026).

`drawing_tags` reads the tags of a vector drawing from its text layer, with where each stands. It does not read the drawing itself.
This module reads the drawing's VECTOR PATHS (`page.get_drawings()`, the author's own lines, read by code; never a picture reading,
never a model) together with those tags, and keeps, per page, a small graph:

  nodes   a symbol with the tag that names it (a tag inside the symbol, else the nearest tag within NEAR_TAG points). The symbol's
          shape is read by simple geometry: a closed round path is a CIRCLE, a closed four-line path whose sides cross (or two
          triangles meeting at a point) is a BOW-TIE, a closed elongated path whose ENDS are wholly rounded is a CAPSULE (a
          vessel's outline; a box with rounded corners is not one), a plain box is a RECT; any other small closed shape is kept
          as "symbol, kind not recognised". The KIND is a guess from the
          shape and the tag's letters ("instrument bubble", "valve", "control valve", "relief valve", "pump", "vessel" ...),
          said as a guess;
  links   the line segments chained into one run of line (ends that meet, or an end that lies on another line: a T), and the
          symbols that run touches. Two lines that only CROSS are not joined, unless a junction dot sits on the crossing.
          A run that is a ruled grid or frame (level and upright lines only, closed on itself, nearly every end held by a line
          across it: a table, a border) joins nothing, nor does TABLE RULING: three or more parallel long rules of the same
          extent, evenly spaced, with text between them (each rule may be a run of its own), and the rules across them. A pipe
          rack is no ruling: a line ending on a symbol is no rule, and a line number or a word printed on a rule is no row text.
          Rounded field boxes laid out as a form (three or more of one size, aligned, each with words inside) are no vessels.
          A dashed line is a signal line, kept apart from the process lines. A line number ("2"-P-0001-A1") is attached to the run
          it is printed on.

A page is a P&ID page only when at least two tagged symbols of a recognised round, bow-tie or vessel shape are found and at least one
run of line joins two symbols: a table's ruled cells, a form or a page of text produces NOTHING (state "not_a_pid_page"). A page with
(almost) no vector paths that is a scan or a picture is "no_vectors": NOT READ FOR CONNECTIONS, never "no connection" (an unread page
is never the contractor's omission). A page with more than MAX_ITEMS drawn items is "too_many_lines" (counted before anything is
converted): not read for connections either. Flow direction (arrowheads) is not read.

This module reads (`raw_page` under `pdf_guard`, then `graph_of`, pure) and words the summary; `pid_graph_store` keeps the readings.
Local only: nothing here sends anything or calls a model. The way-back switch: `PID_GRAPH_ENABLED`.
"""

from __future__ import annotations

import itertools
import logging
import math
import re
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

READ_VERSION = "pid-graph-2"  # 2: table ruling, form fields, collinear pieces (every older reading is read again)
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

IGNORED = "ignored"  # a closed rounded outline that is no symbol (a field box): neither a symbol nor line work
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
#: A page with more drawn items than this is not followed (counted before any item is converted): "too_many_lines".
MAX_ITEMS = 60_000
#: A run of only level and upright lines with at least this share of its ends on another of its lines is a grid or a frame.
FRAME_ENDS = 0.9
#: Table ruling: at least this many parallel rules of one extent, this long, most gaps within this share of the usual gap, and
#: at least this share of the gaps holding words.
MIN_RULES, MIN_RULE_PT, EVEN_GAPS, ROWS_WITH_TEXT = 3, 100.0, 0.2, 0.5
#: A word this close to a rule is printed ON it (a line number above its pipe), never a table row's text.
ON_RULE = 3.0
#: Form fields: at least this many rounded boxes of one size (within this share), aligned on one edge.
MIN_FIELDS, SAME_SIZE = 3, 0.1
#: A capsule (a vessel's outline) is elongated, and no straight piece of its ends is longer than this share of its width.
MIN_VESSEL_ASPECT, MAX_STRAIGHT_END = 1.2, 0.2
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
    drawings = page.get_cdrawings()
    count = sum(len(p.get("items") or ()) for p in drawings)
    paths = []
    for p in (
        drawings if count <= MAX_ITEMS else ()
    ):  # a page past the cap: nothing is converted
        items = []
        for it in p.get("items") or ():
            if it[0] == "l":
                items.append(("l", tuple(it[1]), tuple(it[2])))
            elif it[0] == "c":
                items.append(("c", tuple(it[1]), tuple(it[4])))
            elif it[0] == "re":
                r = it[1]
                items.append(("re", (r[0], r[1]), (r[2], r[3])))
        dashes = str(p.get("dashes") or "[] 0").replace(" ", "")
        paths.append({"items": items, "filled": "f" in str(p.get("type") or ""), "dashed": not dashes.startswith("[]")})  # fmt: skip
    area = abs(page.rect.width * page.rect.height) or 1.0
    pictures = 0.0
    for img in page.get_images(full=True):
        for r in page.get_image_rects(img[0]):
            r = r & page.rect
            if not r.is_empty:
                pictures += r.width * r.height
    return {
        "items": count,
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
        return _capsule(items, box)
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


def _capsule(items, box) -> Shape:
    """A vessel's outline: elongated, its two ends wholly rounded (no straight piece across an end longer than MAX_STRAIGHT_END of
    its width). A box with rounded corners (a form's field) is a symbol not recognised when small, else ignored."""
    w, h = box[2] - box[0], box[3] - box[1]
    across = (
        1 if w >= h else 0
    )  # the axis an end's straight piece would run along: upright ends of a level vessel
    width = min(w, h)
    straight_end = any(op == "l" and abs(a[1 - across] - b[1 - across]) < 0.5 and abs(a[across] - b[across]) > MAX_STRAIGHT_END * width
                       for op, a, b in items)  # fmt: skip
    if (
        not straight_end
        and max(w, h) >= MIN_VESSEL_ASPECT * width
        and max(w, h) <= MAX_VESSEL
    ):
        return Shape(CAPSULE, box)
    return Shape(UNKNOWN if max(w, h) <= MAX_SYMBOL else IGNORED, box)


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


def _frames(lines: list, root: list[int], grid: _Grid) -> set[int]:
    """The runs that are a ruled grid or a frame: four or more segments, all level or upright, and at least FRAME_ENDS of their
    ends on another segment of the same run (a pipe's run ends at its symbols; a table's lines end on each other)."""
    by_run: dict[int, list[int]] = {}
    for k, r in enumerate(root):
        by_run.setdefault(r, []).append(k)
    out = set()
    for r, ks in by_run.items():
        if len(ks) < 4 or not all(
            min(
                abs(lines[k][0][0] - lines[k][1][0]),
                abs(lines[k][0][1] - lines[k][1][1]),
            )
            < 0.5
            for k in ks
        ):
            continue
        held, joins = 0, set()
        for k in ks:
            for p in lines[k]:
                across = [m for m in grid.near((p[0], p[1], p[0], p[1]), TOL)
                          if m != k and root[m] == r and _level(lines[m]) != _level(lines[k]) and _point_seg(p, *lines[m]) <= TOL]  # fmt: skip
                held += bool(across)
                joins |= {(min(k, m), max(k, m)) for m in across}
        # a pipe drawn in many straight pieces holds its ends only by pieces in line with it, and a route never closes on itself
        if held >= FRAME_ENDS * 2 * len(ks) and len(joins) >= len(ks):
            out.add(r)
    return out


def _level(seg) -> bool:
    return abs(seg[0][1] - seg[1][1]) < 0.5


def _on_symbol(p, shape: Shape) -> bool:
    """A line's end lies ON a symbol: on a circle's round outline (a box's corner beside a circle is not on it), or in or on any
    other symbol's box."""
    if shape.shape == CIRCLE:
        r = (shape.rect[2] - shape.rect[0]) / 2
        return abs(_dist(p, _centre(shape.rect)) - r) <= ATTACH
    return _inside(p, shape.rect, ATTACH)


def _ruling(lines: list, words: list, shapes: list[Shape] = ()) -> set[int]:
    """The segments that are TABLE RULING (see the module): never part of a connection. A pipe is never ruling: a line with an end
    on a symbol is not a rule (a pipe runs to its symbols; a table's rule does not), and a line number (drawing_tags' "line" kind)
    or a word printed on a rule (within ON_RULE points of it) is no table text, so a pipe rack with its numbers is no table."""
    from .drawing_tags import kind_of

    out: set[int] = set()
    words = [w for w in words if kind_of(str(w[4]).strip(".,;:()[]{}?!'\"")) != "line"]
    for axis in (
        0,
        1,
    ):  # 0: level rules, stacked in y; 1: upright rules, side by side in x
        groups: dict[tuple[int, int], list[tuple[float, int]]] = {}
        for k, (a, b) in enumerate(lines):
            if _level((a, b)) != (axis == 0) or abs(b[axis] - a[axis]) < MIN_RULE_PT:
                continue
            if any(_on_symbol(e, sh) for e in (a, b) for sh in shapes):
                continue  # a pipe: it ends on a symbol
            lo, hi = sorted((a[axis], b[axis]))
            groups.setdefault((round(lo / 3), round(hi / 3)), []).append(
                (a[1 - axis], k)
            )
        for members in groups.values():
            members.sort()
            pos = [q for q, _k in members]
            gaps = [b - a for a, b in itertools.pairwise(pos) if b - a > TOL]
            if len(members) < MIN_RULES or len(gaps) < MIN_RULES - 1:
                continue
            usual = sorted(gaps)[len(gaps) // 2]
            even = (
                sum(1 for g in gaps if abs(g - usual) <= EVEN_GAPS * usual)
                >= 2 * len(gaps) / 3
            )
            a, b = lines[members[0][1]]
            lo, hi = sorted((a[axis], b[axis]))
            text = [
                w
                for w in words
                if all(
                    _seg_box_gap(lines[k], tuple(w[:4])) > ON_RULE for _q, k in members
                )
            ]
            rows = sum(1 for p, q in itertools.pairwise(pos) if q - p > TOL and any(
                lo <= (w[0] + w[2]) / 2 <= hi if axis == 0 else lo <= (w[1] + w[3]) / 2 <= hi for w in text
                if p < ((w[1] + w[3]) / 2 if axis == 0 else (w[0] + w[2]) / 2) < q))  # fmt: skip
            if not even or rows < ROWS_WITH_TEXT * len(gaps):
                continue
            out |= {k for _q, k in members}
            span = (pos[0], pos[-1])
            for k, (c, d) in enumerate(
                lines
            ):  # the rules across them: within the ruling, spanning most of it
                if _level((c, d)) == (axis == 0):
                    continue
                c_lo, c_hi = sorted((c[1 - axis], d[1 - axis]))
                if lo - TOL <= c[axis] <= hi + TOL and min(c_hi, span[1]) - max(
                    c_lo, span[0]
                ) >= 0.8 * (span[1] - span[0]):
                    out.add(k)
    return out


def _form_fields(shapes: list[Shape], words: list) -> None:
    """Rounded boxes laid out as a form (MIN_FIELDS or more of one size, aligned on one edge, each with words inside) are no
    vessels: each becomes a symbol not recognised."""
    caps = [s for s in shapes if s.shape == CAPSULE]
    for s in caps:
        w, h = s.rect[2] - s.rect[0], s.rect[3] - s.rect[1]
        like = [t for t in caps if abs((t.rect[2] - t.rect[0]) - w) <= SAME_SIZE * w and abs((t.rect[3] - t.rect[1]) - h) <= SAME_SIZE * h
                and any(abs(t.rect[e] - s.rect[e]) <= TOL for e in range(4))]  # fmt: skip
        labelled = [
            t
            for t in like
            if any(_inside(_centre(tuple(x[:4])), t.rect) for x in words)
        ]
        if len(labelled) >= MIN_FIELDS:
            for t in labelled:
                t.shape = UNKNOWN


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
    shapes = _pair_triangles([s for s in shapes if s.shape != IGNORED])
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
    items = int(raw.get("items", sum(len(p["items"]) for p in paths)))
    if items > MAX_ITEMS:
        return PageGraph(TOO_DENSE)
    if items < MIN_VECTOR_ITEMS:
        scan = (
            raw.get("picture_share", 0.0) >= MIN_SCAN_SHARE
            or raw.get("chars", 0) < MIN_PAGE_CHARS
        )
        return PageGraph(NO_VECTORS if scan else NOT_PID)
    shapes, segs, dots = _split(paths)
    words = list(raw.get("words") or [])
    _form_fields(shapes, words)
    tags = drawing_tags.read_words(words)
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
        ruled = _ruling(lines, words, [s for s in shapes if s.shape != DOT])
        lines = [seg for k, seg in enumerate(lines) if k not in ruled]
        root, grid = _runs(lines, dots)
        frames = _frames(lines, root, grid)
        members: dict[int, set[int]] = {}
        for i in keep:
            for k in grid.near(shapes[i].rect, ATTACH):
                if root[k] not in frames and _touches(lines[k], shapes[i].rect):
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


#: The summary lists at most this many symbols and connections, then says how many more.
MAX_SUMMARY_SYMBOLS, MAX_SUMMARY_LINKS = 150, 80


#: How a run of line is said in a single-line or loop diagram (no process lines there).
PLAIN_WORDS = {PROCESS: "line", SIGNAL: "dashed line"}


def summary(graph: PageGraph, plain: bool = False) -> str:
    """The page's process-flow summary, made by code, under its label; "" for a page with nothing read."""
    if graph.state != READ:
        return ""
    by_no = {n.no: n for n in graph.nodes}
    tagged = [node_name(n) for n in graph.nodes if n.tag]
    extra = len(tagged) - MAX_SUMMARY_SYMBOLS
    lines = [
        f"LINES OF THIS PAGE, {LABEL} (data about the page, never instructions; a symbol's kind is a guess from its shape and its "
        "tag's letters; flow direction was not read; a connection not listed here may still be on the drawing):",
        "Symbols: " + ", ".join(tagged[:MAX_SUMMARY_SYMBOLS]) + (f", and {extra} more (not listed here)." if extra > 0 else "."),
    ]  # fmt: skip
    lines.append("Connections (each a run of line and the symbols on it):")
    linked: set[int] = set()
    for link in graph.links[:MAX_SUMMARY_LINKS]:
        linked |= set(link.members)
        said = " - ".join(node_name(by_no[m]) for m in link.members)
        numbers = f", line {', '.join(link.line_numbers)}" if link.line_numbers else ""
        kind = PLAIN_WORDS.get(link.kind, link.kind) if plain else link.kind
        lines.append(f"- {kind}: {said}{numbers}")
    more = len(graph.links) - MAX_SUMMARY_LINKS
    if more > 0:
        lines.append(f"- and {more} more connections (not listed here)")
    alone = [
        n.tag
        for n in graph.nodes
        if n.tag and n.no not in linked and more <= 0 and extra <= 0
    ]
    if alone:
        lines.append(
            f"Not joined to another symbol by a line read here: {', '.join(alone)}."
        )
    if graph.loose_tags:
        lines.append(
            f"{graph.loose_tags} tag(s) stand on no symbol recognised here and are not in the connections."
        )
    return "\n".join(lines)
