"""THE PAGE-LAYOUT RULES OF THE DRAWING-LINES READER (`pid_graph`): what on a page is a table, an index or a form, never a drawing.

  * a FRAME or ruled grid (`_frames`): a run of only level and upright lines, closed on itself, nearly every end held by a line
    across it, joins nothing (a pipe drawn in many collinear pieces, or with many bends, is no frame);
  * TABLE RULING (`_ruling`): three or more parallel long rules of one extent, evenly spaced, with text between them, and the
    rules across them, join nothing. A pipe is never ruling: a line ending ON a symbol is no rule, and a line number or a word
    printed on a rule is no row text;
  * a LIST of circles (`_lists`): three or more of one size in a column or a row at an even pitch (an instrument index) are no
    symbols;
  * FORM FIELDS (`_form_fields`): rounded boxes of one size, aligned, each with words inside, are no vessels.
Every symbol, word and line lookup goes through a spatial index (`pid_graph._Grid`), never all against all. Pure: no file, no
database, no model.
"""

from __future__ import annotations

import itertools

from .pid_graph import (
    ATTACH,
    CAPSULE,
    CIRCLE,
    IGNORED,
    TOL,
    UNKNOWN,
    Shape,
    _centre,
    _dist,
    _Grid,
    _index,
    _inside,
    _point,
    _point_seg,
    _seg_box,
)

#: A run of only level and upright lines with at least this share of its ends on another of its lines is a grid or a frame.
FRAME_ENDS = 0.9
#: Table ruling: at least this many parallel rules of one extent, this long, most gaps within this share of the usual gap, and
#: at least this share of the gaps holding words.
MIN_RULES, MIN_RULE_PT, EVEN_GAPS, ROWS_WITH_TEXT = 3, 100.0, 0.2, 0.5
#: A word this close to a rule is printed ON it (a line number above its pipe), never a table row's text.
ON_RULE = 3.0
#: A LIST of circles (an index): at least this many of one size in a column or a row, at an even pitch no wider than this many
#: diameters.
MIN_LIST, LIST_PITCH = 3, 2.0
#: A line leaves a circle along its radius when its direction is within about 30 degrees of the radius (cosine).
RADIAL_COS = 0.87
#: Form fields: at least this many rounded boxes of one size (within this share), aligned on one edge.
MIN_FIELDS, SAME_SIZE = 3, 0.1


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
    on a symbol is not a rule, and a line number (drawing_tags' "line" kind) or a word printed on a rule (within ON_RULE points) is
    no table text. Symbols, words and lines are looked up through spatial indexes."""
    from .drawing_tags import kind_of

    out: set[int] = set()
    on = _index([s.rect for s in shapes], ATTACH)
    text = [w for w in words if kind_of(str(w[4]).strip(".,;:()[]{}?!'\"")) != "line"]
    said = _index([tuple(w[:4]) for w in text])
    ruled = _index([_seg_box(s) for s in lines], TOL)
    for axis in (
        0,
        1,
    ):  # 0: level rules, stacked in y; 1: upright rules, side by side in x
        groups: dict[tuple[int, int], list[tuple[float, int]]] = {}
        for k, (a, b) in enumerate(lines):
            if _level((a, b)) != (axis == 0) or abs(b[axis] - a[axis]) < MIN_RULE_PT:
                continue
            if any(
                _on_symbol(e, shapes[i])
                for e in (a, b)
                for i in on.near(_point(e), 0.0)
            ):
                continue  # a pipe: it ends on a symbol
            lo, hi = sorted((a[axis], b[axis]))
            groups.setdefault((round(lo / 3), round(hi / 3)), []).append(
                (a[1 - axis], k)
            )
        for members in groups.values():
            if len(members) < MIN_RULES:
                continue
            members.sort()
            pos = [q for q, _k in members]
            a, b = lines[members[0][1]]
            lo, hi = sorted((a[axis], b[axis]))
            if _rows(pos, lo, hi, axis, text, said):
                span = (pos[0], pos[-1])
                out |= {k for _q, k in members}
                box = (
                    (lo, span[0], hi, span[1])
                    if axis == 0
                    else (span[0], lo, span[1], hi)
                )
                for k in ruled.near(
                    box, TOL
                ):  # the rules across them: within the ruling, spanning most of it
                    c, d = lines[k]
                    c_lo, c_hi = sorted((c[1 - axis], d[1 - axis]))
                    if _level((c, d)) != (axis == 0) and lo - TOL <= c[axis] <= hi + TOL \
                            and min(c_hi, span[1]) - max(c_lo, span[0]) >= 0.8 * (span[1] - span[0]):  # fmt: skip
                        out.add(k)
    return out


def _rows(
    pos: list[float], lo: float, hi: float, axis: int, text: list, said: _Grid
) -> bool:
    """Parallel rules at `pos` (from `lo` to `hi` along them) are evenly spaced with text between most of them (a word printed on a
    rule does not count)."""
    gaps = [b - a for a, b in itertools.pairwise(pos) if b - a > TOL]
    if len(gaps) < MIN_RULES - 1:
        return False
    usual = sorted(gaps)[len(gaps) // 2]
    if sum(1 for g in gaps if abs(g - usual) <= EVEN_GAPS * usual) < 2 * len(gaps) / 3:
        return False
    rows = 0
    for p, q in itertools.pairwise(pos):
        if q - p <= TOL:
            continue
        band = (lo, p, hi, q) if axis == 0 else (p, lo, q, hi)
        for i in said.near(band, 0.0):
            w = text[i]
            w0, w1 = (w[1], w[3]) if axis == 0 else (w[0], w[2])
            along = (w[0] + w[2]) / 2 if axis == 0 else (w[1] + w[3]) / 2
            if (
                p < (w0 + w1) / 2 < q
                and lo <= along <= hi
                and w0 - p > ON_RULE
                and q - w1 > ON_RULE
            ):
                rows += 1
                break
    return rows >= ROWS_WITH_TEXT * len(gaps)


def _radial(circle: Shape, lines: list, ends: _Grid) -> bool:
    """A line ENDS on the circle's round outline and leaves it outwards, along the radius (a nozzle or impulse line); a table's rule
    passing the circle's top point runs along the outline (a tangent) and is no such line."""
    c, r = _centre(circle.rect), (circle.rect[2] - circle.rect[0]) / 2
    for k in ends.near(circle.rect, ATTACH):
        for e, o in (lines[k], lines[k][::-1]):
            out, way = (e[0] - c[0], e[1] - c[1]), (o[0] - e[0], o[1] - e[1])
            size = _dist(e, c) * _dist(o, e)
            if (
                abs(_dist(e, c) - r) <= ATTACH
                and size
                and (out[0] * way[0] + out[1] * way[1]) / size >= RADIAL_COS
            ):
                return True
    return False


def _lists(shapes: list[Shape], segs: list = ()) -> None:
    """Circles laid out as a LIST (an instrument index): MIN_LIST or more of one size in a column or a row at an even pitch no wider
    than LIST_PITCH diameters. They are no symbols (they become IGNORED). Stacked instruments each on its own line (at least half of
    the run with a line leaving it along its radius, `_radial`) are drawing symbols, never a list."""
    circles = [s for s in shapes if s.shape == CIRCLE]
    ends = _index([_seg_box(s) for s in segs], TOL)
    for axis in (
        0,
        1,
    ):  # 0: a column (one x, stacked in y); 1: a row (one y, side by side in x)
        lines: dict[tuple[int, int], list[Shape]] = {}
        for s in circles:
            c, d = _centre(s.rect), s.rect[2] - s.rect[0]
            lines.setdefault((round(c[axis] / 2), round(d)), []).append(s)
        for same in lines.values():
            same.sort(key=lambda s: _centre(s.rect)[1 - axis])
            chain: list[Shape] = []
            for s in [*same, None]:
                if s is not None and chain:
                    d = s.rect[2] - s.rect[0]
                    if (
                        _centre(s.rect)[1 - axis] - _centre(chain[-1].rect)[1 - axis]
                        <= LIST_PITCH * d
                    ):
                        chain.append(s)
                        continue
                if len(chain) >= MIN_LIST:
                    steps = [
                        _centre(b.rect)[1 - axis] - _centre(a.rect)[1 - axis]
                        for a, b in itertools.pairwise(chain)
                    ]
                    usual = sorted(steps)[len(steps) // 2]
                    joined = sum(1 for t in chain if _radial(t, segs, ends))
                    if sum(
                        1 for g in steps if abs(g - usual) <= EVEN_GAPS * usual
                    ) >= 2 * len(steps) / 3 and 2 * joined < len(chain):
                        for t in chain:
                            t.shape = IGNORED
                chain = [s] if s is not None else []


def _form_fields(shapes: list[Shape], words: list, said: _Grid) -> None:
    """Rounded boxes laid out as a form (MIN_FIELDS or more of one size, aligned on one edge, each with words inside) are no
    vessels: each becomes a symbol not recognised."""
    caps = [s for s in shapes if s.shape == CAPSULE]
    labelled = [
        t
        for t in caps
        if any(
            _inside(_centre(tuple(words[i][:4])), t.rect)
            for i in said.near(t.rect, 0.0)
        )
    ]
    for s in labelled:
        w, h = s.rect[2] - s.rect[0], s.rect[3] - s.rect[1]
        like = [t for t in labelled if abs((t.rect[2] - t.rect[0]) - w) <= SAME_SIZE * w and abs((t.rect[3] - t.rect[1]) - h) <= SAME_SIZE * h
                and any(abs(t.rect[e] - s.rect[e]) <= TOL for e in range(4))]  # fmt: skip
        if len(like) >= MIN_FIELDS:
            for t in like:
                t.shape = UNKNOWN
