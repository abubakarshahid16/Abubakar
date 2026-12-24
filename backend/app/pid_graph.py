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
run of line joins two symbols, one of them a VALVE, VESSEL, PUMP OR OTHER EQUIPMENT (bubbles joined to bubbles alone are no P&ID; a
single-line or loop diagram, by its recorded class or name, is read without this rule). Circles laid out as a LIST (three or more
of one size in a column or a row at an even pitch: an instrument index) are no symbols. A tag about as near two symbols names
neither and is counted as not placed: never a guess. So a table's ruled cells, an index, a form or a page of text produces NOTHING
(state "not_a_pid_page"). Every symbol, word and line lookup goes through a spatial index (`_Grid`), never all against all. A page with
(almost) no vector paths that is a scan or a picture is "no_vectors": NOT READ FOR CONNECTIONS, never "no connection" (an unread page
is never the contractor's omission). A DENSE sheet is read TILE BY TILE (owner, 2 Dec 2026: "split each page into tiles instead of
a hard 60,000-item cap"): the page is cut into TILES x TILES parts, a part holding more than TILE_ITEMS drawn items is left out and
said ("N of 16 parts ... not followed"), and the rest is read as ONE graph, so a line crossing a part's border joins as anywhere
else. Only a page past the ceiling MAX_ITEMS (or with every part too dense) is "too_many_lines" (counted before anything is
converted): not read for connections either. Flow direction (arrowheads) is not read.

This module reads (`raw_page` under `pdf_guard`, then `graph_of`, pure) and words the summary; `pid_graph_store` keeps the readings.
Local only: nothing here sends anything or calls a model. The way-back switch: `PID_GRAPH_ENABLED`.
"""

from __future__ import annotations

import itertools
import logging
import math
import re
import time
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

READ_VERSION = "pid-graph-6"  # 6: tags of a page stored turned, line numbers led by plant and unit (`drawing_tags`); 5: a sheet whose text is drawn as lines is read with its recognised words (OCR); 4: radial nozzle lines keep stacked instruments, a tag level with one of two symbols, re-read on a class change (every older reading is read again)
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
MAX_ITEMS = 400_000
#: A dense sheet is read in TILES x TILES parts; a part with more drawn items than TILE_ITEMS is left out (and said), the rest read.
TILES, TILE_ITEMS = 4, 40_000
#: The longest the line reader spends on one page (seconds); past it the page is "too_many_lines" and goes to the picture lane.
GRAPH_SECONDS = 5.0


class _TooSlow(Exception):
    """The page's lines took longer than GRAPH_SECONDS to follow."""


def _check(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() > deadline:
        raise _TooSlow


#: A tag about as near two symbols (the second within this factor of the nearest gap, plus this many points) names neither.
AMBIGUOUS = (1.15, 0.5)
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
    dense_tiles: int = (
        0  # parts of a dense sheet left out (too many drawn items in them)
    )
    #: where the page's words came from: "" its text layer, OCR its recognised text (`raw["words_from"]`)
    words_from: str = ""


#: A page's words came from recognised text: the page has no text layer (its text is drawn as lines), so the local recogniser read
#: the page's picture (`ocr.page_lines`) and its words stand where the recogniser put them (an estimate within each line's box).
OCR = "ocr"
OCR_WORDS = ("its tags were read from recognised text (local OCR of the page picture; the page has no text layer), not from the "
             "drawing's own text: to be checked")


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
    tile_of = _tiler(page.rect)
    per_tile: dict[int, int] = {}
    for p in drawings if count <= MAX_ITEMS else ():
        t = tile_of(p.get("rect"))
        per_tile[t] = per_tile.get(t, 0) + len(p.get("items") or ())
    dense = {
        t for t, n in per_tile.items() if n > TILE_ITEMS
    }  # a part with too many items is left out, the rest is read
    for p in (
        drawings if count <= MAX_ITEMS else ()
    ):  # a page past the ceiling: nothing is converted
        if dense and tile_of(p.get("rect")) in dense:
            continue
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
        "dense_tiles": len(dense),
        "drawn_tiles": len(per_tile),
        "paths": paths,
        "words": [tuple(w[:5]) for w in page.get_text("words")],
        "turn": page.rotation,
        "picture_share": min(1.0, pictures / area),
        "chars": len(str(page.get_text("text") or "").strip()),
    }


def _tiler(rect):
    """The tile (0 .. TILES*TILES - 1) a path's box belongs to: the one holding its middle."""
    x0, y0, w, h = rect.x0, rect.y0, rect.width or 1.0, rect.height or 1.0

    def tile(box) -> int:
        if not box:
            return 0
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        i = min(TILES - 1, max(0, int((cx - x0) / w * TILES)))
        j = min(TILES - 1, max(0, int((cy - y0) / h * TILES)))
        return j * TILES + i

    return tile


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


def _runs(
    segs: list, dots: list, deadline: float | None = None
) -> tuple[list[int], _Grid]:
    """Each segment's run (the root of its chain) and the grid the segments are indexed in. Past `deadline`: `_TooSlow`."""
    grid = _Grid()
    boxes = [_seg_box(s) for s in segs]
    for k, box in enumerate(boxes):
        grid.add(k, box, TOL)
    parent = list(range(len(segs)))
    for k, s in enumerate(segs):
        if k % 2000 == 0:
            _check(deadline)
        a = boxes[k]
        for m in grid.near(a, TOL):
            b = boxes[m]
            if (
                m <= k
                or b[0] > a[2] + TOL
                or b[2] < a[0] - TOL
                or b[1] > a[3] + TOL
                or b[3] < a[1] - TOL
            ):
                continue  # boxes apart: they cannot meet (the cheap test first; a dense sheet has many neighbours per cell)
            if _find(parent, m) != _find(parent, k) and _joined(s, segs[m], dots):
                parent[_find(parent, m)] = _find(parent, k)
    return [_find(parent, k) for k in range(len(segs))], grid


def _index(boxes, pad: float = 0.0) -> _Grid:
    """A spatial index of boxes: every symbol and word lookup goes through one (never all against all)."""
    grid = _Grid()
    for k, box in enumerate(boxes):
        grid.add(k, box, pad)
    return grid


def _point(p) -> tuple[float, float, float, float]:
    return (p[0], p[1], p[0], p[1])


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


def _level_with(tag_box, box) -> bool:
    """The tag's middle stands within the symbol's row (its height) or its column (its width)."""
    c = _centre(tag_box)
    return box[1] <= c[1] <= box[3] or box[0] <= c[0] <= box[2]


def _name_shapes(shapes: list[Shape], tags: list) -> tuple[dict[int, object], int]:
    """({shape index: the tag that names it}, tags not placed). A tag inside a symbol names the smallest that holds it; any other
    tag names its nearest free symbol within NEAR_TAG, unless a second symbol is about as near (within AMBIGUOUS of it): then it
    names none and is counted as not placed. Never a guess."""
    owner: dict[int, object] = {}
    at = _index([s.rect for s in shapes])
    free = []
    for t in tags:
        c = _centre(t.rect)
        holders = [
            i
            for i in at.near(_point(c), 0.0)
            if i not in owner and _inside(c, shapes[i].rect)
        ]
        if holders:
            owner[min(holders, key=lambda i: _area(shapes[i].rect))] = t
        else:
            free.append(t)
    pairs, unplaced = [], 0
    for ti, t in enumerate(free):
        near = sorted(
            (g, i)
            for i in at.near(t.rect, NEAR_TAG)
            if i not in owner and (g := _box_gap(t.rect, shapes[i].rect)) <= NEAR_TAG
        )
        if len(near) >= 2 and near[1][0] <= AMBIGUOUS[0] * near[0][0] + AMBIGUOUS[1]:
            level = [(g, i) for g, i in near[:2] if _level_with(t.rect, shapes[i].rect)]
            if len(level) != 1:
                unplaced += 1  # about equally near two symbols, level with both or neither: left unplaced
                continue
            near = level  # a tight rack: the tag stands level with its own symbol only
        pairs += [(g, ti, i) for g, i in near[:1]]
    for _g, ti, i in sorted(pairs):
        if i not in owner:
            owner[i] = free[ti]
    return owner, unplaced


def graph_of(raw: dict, relaxed: bool = False) -> PageGraph:
    """The page's graph from its raw paths and words (pure: no file, no database). `relaxed`: the paper is a single-line or loop
    diagram by its recorded class or name, so a connection need not hold a valve, vessel, pump or other equipment. A page whose lines
    take longer than GRAPH_SECONDS to follow is "too_many_lines" (it goes to the picture lane)."""
    try:
        return _graph_of(raw, relaxed, time.monotonic() + GRAPH_SECONDS)
    except _TooSlow:
        return PageGraph(TOO_DENSE)


def _graph_of(raw: dict, relaxed: bool, deadline: float) -> PageGraph:
    from . import drawing_tags
    from . import pid_layout as L

    paths = raw.get("paths") or []
    items = int(raw.get("items", sum(len(p["items"]) for p in paths)))
    dense_tiles = int(raw.get("dense_tiles", 0))
    if items > MAX_ITEMS or (
        dense_tiles and dense_tiles >= int(raw.get("drawn_tiles", 0))
    ):
        return PageGraph(TOO_DENSE)
    if items < MIN_VECTOR_ITEMS:
        scan = (
            raw.get("picture_share", 0.0) >= MIN_SCAN_SHARE
            or raw.get("chars", 0) < MIN_PAGE_CHARS
        )
        return PageGraph(NO_VECTORS if scan else NOT_PID)
    shapes, segs, dots = _split(paths)
    words = list(raw.get("words") or [])
    L._lists(shapes, segs[PROCESS] + segs[SIGNAL])
    L._form_fields(shapes, words, _index([tuple(w[:4]) for w in words]))
    shapes = [s for s in shapes if s.shape != IGNORED]
    tags = drawing_tags.read_words(words, int(raw.get("turn") or 0))
    owner, _unplaced = _name_shapes(shapes, [t for t in tags if t.kind != "line"])
    at = _index([s.rect for s in shapes])
    # an untagged box round a tagged symbol (a shared-display square round a bubble) is part of that symbol
    for i, s in enumerate(shapes):
        if i not in owner:
            inner = [k for k in at.near(s.rect, 0.0) if k in owner and k != i and _inside(_centre(shapes[k].rect), s.rect)
                     and _area(shapes[k].rect) < _area(s.rect) <= 4 * _area(shapes[k].rect)]  # fmt: skip
            if inner:
                shapes[inner[0]].rect = _union(shapes[inner[0]].rect, s.rect)
                s.shape = DOT  # absorbed
    keep = [i for i, s in enumerate(shapes) if s.shape != DOT]
    runs = []
    for kind, lines in segs.items():
        ruled = L._ruling(lines, words, [shapes[i] for i in keep])
        lines = [seg for k, seg in enumerate(lines) if k not in ruled]
        _check(deadline)
        root, grid = _runs(lines, dots, deadline)
        _check(deadline)
        frames = L._frames(lines, root, grid)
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
    loose = len(tags) - sum(1 for t in tags if t.kind == "line") - len(owner)
    graph = _graph(shapes, owner, runs, loose, relaxed)
    graph.dense_tiles = dense_tiles if graph.state == READ else 0
    graph.words_from = str(raw.get("words_from") or "") if graph.state == READ else ""
    return graph


#: The kinds a connection must hold one of for the page to be a P&ID (never bubbles alone, never shapes not recognised).
_EQUIPMENT_LIKE = frozenset(
    {
        VALVE,
        CONTROL_VALVE,
        RELIEF_VALVE,
        PUMP,
        VESSEL,
        TANK,
        EXCHANGER,
        COMPRESSOR,
        EQUIPMENT,
    }
)


def _graph(
    shapes: list[Shape], owner: dict, runs: list, loose: int, relaxed: bool = False
) -> PageGraph:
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
    kinds = {n.no: n.kind for n in nodes}
    equipment = any(
        kinds[m] in _EQUIPMENT_LIKE for link in graph.links for m in link.members
    )
    if len(named) < 2 or not graph.links or not (equipment or relaxed):
        return PageGraph(NOT_PID)  # a table, a list, a form or a page of text: nothing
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
    if graph.words_from == OCR:
        lines.append(f"This page: {OCR_WORDS}.")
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
    if graph.dense_tiles:
        lines.append(
            f"{graph.dense_tiles} of {TILES * TILES} parts of this page held too many drawn lines to follow and were not read for "
            "connections: what they join is unknown, never missing."
        )
    if graph.loose_tags:
        lines.append(
            f"{graph.loose_tags} tag(s) were not placed on a symbol (none recognised near it, or two about as near: never "
            "guessed) and are not in the connections."
        )
    return "\n".join(lines)
