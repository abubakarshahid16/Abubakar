"""W19 P9-1: what CODE works out for a chart of the visual grammar (`visual_spec`): the values the screen draws.

The AI writes data (fields and rows) and says how to draw it (layers of marks and encodings). It never writes a sum, a bin, a
mean, a stack or a share that is drawn: those are worked out here, from the rows, and stored in the server's record of the block
(`visual_checks[].v1.drawn`, keyed by the block's hash). The screen draws only that record; it computes nothing.

A field marked "calculated" names its formula (sum, difference, ratio, percent_of of other fields); code works each row out
again. A value the AI wrote that differs from code's is LABELLED (both numbers shown), never silently replaced: the drawing uses
code's value and says so.

Anything that cannot be drawn honestly raises `CannotDraw` with a plain reason; the caller then shows the block's data as a
table with that reason (never nothing, never a half-drawn picture).
"""

from __future__ import annotations

import json
import math
from pathlib import Path

#: what "the same number" means when a calculated value is compared (an ordinary rounding of code's value counts as the same)
from .chat_visual_blocks import _close


class CannotDraw(ValueError):
    """The chart cannot be drawn honestly; `str(e)` is the plain reason shown with the table."""


QUANT = "quantitative"


def _category_types() -> tuple:
    """Every field type of the one schema (contracts/visual_spec_v1.json) except numbers: drawn as categories."""
    try:
        schema = json.loads((Path(__file__).resolve().parents[2] / "contracts" / "visual_spec_v1.json").read_text(encoding="utf-8"))
        return tuple(t for t in schema["enums"]["field_type"] if t != QUANT)
    except (OSError, ValueError, KeyError):
        return ("nominal", "ordinal", "temporal")


CATEGORY_TYPES = _category_types()


def nm(name: str, limit: int = 60) -> str:
    """A field's name inside a label: cut (with …) so a label always fits what the screen shows."""
    return name if len(name) <= limit else name[:limit - 1].rstrip() + "…"


def isnum(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def clean(n: float):
    """A number as it is stored: 12.0 is 12, float noise rounded away (9 decimals), -0 is 0."""
    if not isnum(n):
        return None
    r = round(float(n), 9)
    if r == 0:
        return 0
    return int(r) if r.is_integer() and abs(r) < 1e15 else r


def show(n) -> str:
    """A number in words for a label: at most 6 significant digits, no exponent for ordinary sizes."""
    if not isnum(n):
        return ""
    c = clean(n)
    if isinstance(c, int):
        return str(c)
    return f"{c:.6g}" if abs(c) >= 1e-4 else f"{c:.3g}"


# ------------------------------------------------------------------------------------------------ calculated fields

def _formula_text(f: dict) -> str:
    op, of = f["formula"]["op"], [nm(n, 40) for n in f["formula"]["of"]]
    if op == "sum":
        return " + ".join(of)
    if op == "difference":
        return f"{of[0]} - {of[1]}"
    if op == "ratio":
        return f"{of[0]} / {of[1]}"
    return f"{of[0]} as a percent of {of[1]}"


def _work_out(op: str, ins: list[float]):
    if op == "sum":
        return sum(ins)
    if op == "difference":
        return ins[0] - ins[1]
    if ins[1] == 0:
        return None  # a ratio or a share of zero is not a number
    return ins[0] / ins[1] * (100 if op == "percent_of" else 1)


def recompute(fields: list[dict], rows: list[list]) -> tuple[list[list], list[dict]]:
    """The rows with every "calculated" field worked out by code, and a label for each field code filled or disagreed with."""
    idx = {f["name"]: i for i, f in enumerate(fields)}
    out = [list(r) for r in rows]
    labels: list[dict] = []
    for fi, f in enumerate(fields):
        if f.get("basis") != "calculated":
            continue
        if not f.get("formula"):
            labels.append({"code": "calc_no_formula", "text": f"{nm(f['name'])} is marked as calculated but names no formula code can "
                                                            "work out, so its values are the AI's own: to be checked."})
            continue
        op, of = f["formula"]["op"], [idx[n] for n in f["formula"]["of"]]
        filled, differ, zero_div, example = 0, 0, 0, None
        for r in out:
            ins = [r[i] for i in of]
            got = _work_out(op, [float(v) for v in ins]) if all(isnum(v) for v in ins) else None
            if got is None and all(isnum(v) for v in ins):
                zero_div += 1
            ai = r[fi]
            if isnum(ai) and got is not None and not _close(float(ai), float(got)):
                differ += 1
                example = example or (ai, got)
            elif ai is None and got is not None:
                filled += 1
            r[fi] = clean(got) if got is not None else None
        how = _formula_text(f)
        if differ:
            labels.append({"code": "calc_mismatch", "text": f"{nm(f['name'])}: {differ} value(s) the AI wrote differ from what code works out "
                                                          f"({how}); the drawing uses code's values (for example the AI wrote "
                                                          f"{show(example[0])}, code works out {show(example[1])})."})
        if filled:
            labels.append({"code": "calc_filled", "text": f"{nm(f['name'])}: {filled} value(s) worked out by code ({how})."})
        if zero_div:
            labels.append({"code": "calc_zero", "text": f"{nm(f['name'])}: {zero_div} value(s) divide by zero and are left empty."})
        if not differ and not filled and not zero_div:
            labels.append({"code": "calc_agree", "text": f"{nm(f['name'])}: worked out again by code ({how}); the AI's values agree."})
    return out, labels


# ------------------------------------------------------------------------------------------------ bins and aggregation

def bin_edges(values: list[float], n: int) -> list[float]:
    lo, hi = min(values), max(values)
    if hi == lo:
        hi = lo + 1
    width = (hi - lo) / n
    return [lo + i * width for i in range(n)] + [hi]


def bin_index(v: float, edges: list[float]) -> int:
    n = len(edges) - 1
    i = int((v - edges[0]) / (edges[-1] - edges[0]) * n)
    return min(max(i, 0), n - 1)


def bin_label(edges: list[float], i: int) -> str:
    return f"{show(edges[i])} to {show(edges[i + 1])}"


def aggregate(values: list, agg: str):
    if agg == "count":
        return len(values)
    nums = [float(v) for v in values if isnum(v)]
    if not nums:
        return None
    if agg == "sum":
        return clean(sum(nums))
    if agg == "mean":
        return clean(sum(nums) / len(nums))
    return clean(min(nums) if agg == "min" else max(nums))


# ------------------------------------------------------------------------------------------------ the drawing

class _Data:
    def __init__(self, fields: list[dict], rows: list[list]):
        self.fields = fields
        self.rows = rows
        self.idx = {f["name"]: i for i, f in enumerate(fields)}
        self._bins: dict[tuple[str, int], list[float]] = {}

    def field(self, ch: dict | None) -> dict | None:
        return self.fields[self.idx[ch["field"]]] if ch and ch.get("field") else None

    def col(self, name: str) -> list:
        i = self.idx[name]
        return [r[i] for r in self.rows]

    def is_category(self, ch: dict | None) -> bool:
        f = self.field(ch)
        return bool(ch and (ch.get("bin") or (f and f["type"] in CATEGORY_TYPES)))

    def key(self, ch: dict, row: list):
        """The value a row has on a channel: a bin's label, a category's words, or a number."""
        v = row[self.idx[ch["field"]]]
        if ch.get("bin"):
            if not isnum(v):
                return None
            edges = self.edges(ch)
            return bin_label(edges, bin_index(float(v), edges))
        if v is None:
            return None
        return v if isnum(v) else str(v)

    def edges(self, ch: dict) -> list[float]:
        k = (ch["field"], int(ch["bin"]))
        if k not in self._bins:
            vals = [float(v) for v in self.col(ch["field"]) if isnum(v)]
            if not vals:
                raise CannotDraw(f"{ch['field']} has no numbers to put into bins")
            self._bins[k] = bin_edges(vals, int(ch["bin"]))
        return self._bins[k]

    def domain(self, ch: dict) -> list:
        """A category axis's values in order: bins in order, dates sorted, numbers sorted, words as first written."""
        f = self.field(ch)
        if ch.get("bin"):
            edges = self.edges(ch)
            return [bin_label(edges, i) for i in range(len(edges) - 1)]
        keys = [k for k in (self.key(ch, r) for r in self.rows) if k is not None]
        keys = list(dict.fromkeys(keys))
        if f["type"] == "temporal" or (f["type"] == QUANT):
            keys.sort(key=lambda k: (0, float(k)) if isnum(k) else (1, str(k)))
        return keys


def _unit(data: _Data, ch: dict | None) -> str | None:
    """The unit of a channel's values; a count's is "count" (compared between axes, never shown: its title says Count)."""
    f = data.field(ch)
    if ch and ch.get("agg") == "count":
        return "count"
    return (f or {}).get("unit") or None


def _shown(unit: str | None) -> str | None:
    return None if unit == "count" else unit


def _title(_data: _Data, ch: dict | None) -> str:
    if not ch:
        return ""
    if ch.get("agg") == "count":
        return f"Count of {ch['field']}" if ch.get("field") else "Count"
    if ch.get("agg"):
        return f"{ch['agg'].capitalize()} of {ch['field']}"
    return ch.get("field") or ""


def _needs(ch: dict | None, what: str, mark: str):
    if not ch:
        raise CannotDraw(f"a {mark} needs {what}")


def build(fields: list[dict], rows: list[list], layers: list[dict], limits: dict) -> tuple[dict, list[dict]]:
    """The drawn chart (see module docstring) and the labels of what code did; `CannotDraw` when it cannot be drawn honestly."""
    rows, labels = recompute(fields, rows)
    data = _Data(fields, rows)
    for f in fields:
        if f.get("basis") == "assumed":
            labels.append({"code": "assumed", "text": f"{nm(f['name'])} holds assumed values, not taken from a source: to be checked."})
        if f["type"] == "temporal" and any(v is not None for v in data.col(f["name"])):
            labels.append({"code": "dates_unchecked", "text": f"The dates in {nm(f['name'])} were not checked against the sources by code."})
    marks = [ly["mark"] for ly in layers]
    if "arc" in marks:
        if len(layers) != 1:
            raise CannotDraw("a pie or donut cannot share its drawing with other marks")
        return _arc(data, layers[0], labels), labels
    if "rect" in marks:
        if len(layers) != 1:
            raise CannotDraw("a heatmap cannot share its drawing with other marks")
        return _heat(data, layers[0], labels, limits), labels
    return _cartesian(data, layers, labels, limits), labels


def _group(data: _Data, keyfn, val: dict, labels: list[dict], what: str) -> dict:
    """Rows grouped by `keyfn` with the value channel aggregated: the AI's agg, or a sum (labelled) when rows share a key."""
    groups: dict = {}
    for r in data.rows:
        k = keyfn(r)
        if k is None:
            continue
        v = 1 if val.get("agg") == "count" else r[data.idx[val["field"]]]
        groups.setdefault(k, []).append(v)
    agg = val.get("agg")
    if not agg and any(len(v) > 1 for v in groups.values()):
        agg = "sum"
        labels.append({"code": "aggregated", "text": f"Some rows share {what}; code added their {nm(val['field'])} values up."})
    if agg:
        if agg == "count":
            return {k: len(v) for k, v in groups.items()}
        return {k: aggregate(v, agg) for k, v in groups.items()}
    return {k: (clean(v[0]) if isnum(v[0]) else None) for k, v in groups.items()}


def _arc(data: _Data, layer: dict, labels: list[dict]) -> dict:
    enc = layer["encode"]
    theta, color = enc.get("theta"), enc.get("color")
    _needs(theta, "a value (theta)", "pie")
    _needs(color, "a category (color)", "pie")
    if data.field(theta) and data.field(theta)["type"] != QUANT and theta.get("agg") != "count":
        raise CannotDraw("a pie's value must be a number field")
    got = _group(data, lambda r: data.key(color, r), theta, labels, f"the same {nm(color['field'])}")
    order = data.domain(color)
    slices = [(k, got.get(k)) for k in order if k in got]
    if any(v is not None and v < 0 for _, v in slices):
        raise CannotDraw("a share cannot be negative")
    total = sum(v for _, v in slices if v is not None)
    if not total > 0:
        raise CannotDraw("the values add up to zero, so there are no shares to draw")
    if any(v is None for _, v in slices):
        labels.append({"code": "share_gaps", "text": "Some slices have no value; the shares are of the values shown."})
    labels.append({"code": "shares", "text": f"Shares worked out by code, of a total of {show(total)}"
                                             f"{' ' + _shown(_unit(data, theta)) if _shown(_unit(data, theta)) else ''}."})
    return {"frame": "arc", "hole": bool(layer.get("hole")), "unit": _shown(_unit(data, theta)), "title": _title(data, theta),
            "total": clean(total),
            "slices": [{"label": str(k), "value": v, "share": clean(round(v / total * 100, 1)) if v is not None else None,
                        "color": i} for i, (k, v) in enumerate(slices)]}


def _heat(data: _Data, layer: dict, labels: list[dict], limits: dict) -> dict:
    enc = layer["encode"]
    x, y, color = enc.get("x"), enc.get("y"), enc.get("color")
    for ch, what in ((x, "a column (x)"), (y, "a row (y)"), (color, "a value (color)")):
        _needs(ch, what, "heatmap")
    if not data.is_category(x) or not data.is_category(y):
        raise CannotDraw("a heatmap's x and y must be categories (or numbers put into bins)")
    if data.field(color) and data.field(color)["type"] != QUANT and color.get("agg") != "count":
        raise CannotDraw("a heatmap's colour must be a number field")
    xs, ys = data.domain(x), data.domain(y)
    if len(xs) > limits["categories"] or len(ys) > limits["categories"]:
        raise CannotDraw(f"more than {limits['categories']} categories on one axis")
    got = _group(data, lambda r: (lambda a, b: None if a is None or b is None else (a, b))(data.key(x, r), data.key(y, r)),
                 color, labels, f"the same {nm(x['field'])} and {nm(y['field'])}")
    cells = [{"x": k[0], "y": k[1], "v": v} for k, v in got.items()]
    vals = [c["v"] for c in cells if c["v"] is not None]
    return {"frame": "heat", "xs": xs, "ys": ys, "cells": cells, "domain": [min(vals), max(vals)] if vals else [0, 1],
            "unit": _shown(_unit(data, color)), "title": _title(data, color), "x_title": _title(data, x), "y_title": _title(data, y)}


def _orient(data: _Data, layers: list[dict]) -> bool:
    """Horizontal bars: every layer is a bar whose category is on y and whose value is on x."""
    return all(ly["mark"] == "bar" for ly in layers) and all(
        data.is_category(ly["encode"].get("y")) and ly["encode"].get("x") and not data.is_category(ly["encode"].get("x"))
        for ly in layers)


def _cartesian(data: _Data, layers: list[dict], labels: list[dict], limits: dict) -> dict:
    horizontal = _orient(data, layers)

    def cat_of(ly):
        return ly["encode"].get("y" if horizontal else "x")

    def val_of(ly):
        return ly["encode"].get("x" if horizontal else "y")

    band, xinfo = _x_axis(data, [cat_of(ly) for ly in layers if cat_of(ly)], [ly for ly in layers if cat_of(ly)], limits, labels)

    def xkey(ly, r):
        k = data.key(cat_of(ly), r)
        if k is None:
            return None
        return (show(k) if isnum(k) else k) if band else k

    colors: dict[str, int] = {}
    out_layers, units = [], {"left": [], "right": []}
    right_unit = None
    for li, ly in enumerate(layers):
        mark, enc = ly["mark"], ly["encode"]
        val, color = val_of(ly), enc.get("color")
        cat = cat_of(ly)
        if mark == "arc" or mark == "rect":
            raise CannotDraw(f"a {mark} cannot share its drawing with other marks")
        if color and not data.is_category(color):
            raise CannotDraw("colour by a number is drawn only in a heatmap; here colour must name a category")
        if mark == "text" and not enc.get("label"):
            raise CannotDraw("a text mark needs a label field")
        if not val and mark != "rule":
            raise CannotDraw(f"a {mark} needs a value on the {'x' if horizontal else 'y'} axis")
        if val and val.get("field") and data.field(val)["type"] != QUANT and val.get("agg") != "count":
            raise CannotDraw(f"{val['field']} is drawn as a height but is not a number field")
        axis = ly.get("axis") or "left"
        unit = _unit(data, val)
        if ly.get("stack") == "normalize":
            unit = "%"
        if axis == "right":
            left_units = {u for u in units["left"] if u}
            if not unit or unit in left_units or (right_unit and unit != right_unit):
                labels.append({"code": "same_unit", "text": f"{_layer_name(data, ly, li)} was asked for a second axis on the right "
                                                            "but its unit is not a different one; it is drawn on the left axis."})
                axis = "left"
            else:
                right_unit = unit
        units[axis].append(unit)
        series_key = (lambda r, ch=color: data.key(ch, r)) if color else (lambda _r: "")
        names = list(dict.fromkeys(k for k in (series_key(r) for r in data.rows) if k is not None))
        if len(names) > limits["series"]:
            raise CannotDraw(f"more than {limits['series']} series")
        series = []
        for name in names:
            sname = str(name) if color else (_title(data, val) if val else (enc.get("label") or {}).get("field", "") or _layer_name(data, ly, li))
            members = [r for r in data.rows if series_key(r) == name]
            sub = _Data(data.fields, members)
            sub._bins = data._bins
            pts = _points(sub, ly, cat, val, band, labels, xkey)
            series.append({"name": sname, "color": colors.setdefault(sname, len(colors) % limits["series"]), "points": pts})
        stacked = _stack(ly, series, labels, _layer_name(data, ly, li))
        out_layers.append({"mark": mark, "axis": axis, "stacked": stacked, "series": series})
    titles = {side: next((_title(data, val_of(ly)) for ly, out in zip(layers, out_layers, strict=True) if out["axis"] == side and val_of(ly)), "")
              for side in ("left", "right")}
    yinfo = {side: _y_axis(side, out_layers, units[side], titles[side], labels) for side in ("left", "right")}
    return {"frame": "cartesian", "horizontal": horizontal, "x": xinfo, "y": yinfo, "layers": out_layers}


def _x_axis(data: _Data, cats: list[dict], with_x: list[dict], limits: dict, labels: list[dict]) -> tuple[bool, dict]:
    """The x axis all layers share: categories in order (a band), or a number range; `CannotDraw` when they do not share one."""
    if not cats:
        raise CannotDraw("no layer says what goes along the x axis")
    kinds = {"cat" if data.is_category(ch) else "num" for ch in cats}
    if kinds == {"cat", "num"}:
        raise CannotDraw("the layers do not share one x axis (some use categories, some use numbers)")
    band = "cat" in kinds or any(ly["mark"] == "bar" for ly in with_x)
    head = {"title": _title(data, cats[0]), "unit": _shown(_unit(data, cats[0]))}
    if band:
        domain: list = []
        for ch in cats:
            domain += [k for k in data.domain(ch) if k not in domain]
        if len(domain) > limits["categories"]:
            raise CannotDraw(f"more than {limits['categories']} categories along the x axis")
        if any((data.field(ch) or {}).get("type") == "temporal" and not ch.get("bin") for ch in cats) and len(domain) > 2:
            labels.append({"code": "dates_even", "text": f"The dates along {nm(head['title'])} are spaced evenly, one step each, "
                                                         "not to the scale of time: read the gaps from the dates, not the spacing."})
        return True, {"scale": "band", "domain": [show(k) if isnum(k) else k for k in domain], **head}
    xs = [float(v) for ch in cats for v in data.col(ch["field"]) if isnum(v)]
    if not xs:
        raise CannotDraw("the x axis has no numbers")
    return False, {"scale": "linear", "domain": [clean(min(xs)), clean(max(xs))], **head}


def _y_axis(side: str, out_layers: list[dict], units: list, title: str, labels: list[dict]) -> dict | None:
    """One value axis: the extent of what is drawn on it (0 included under bars and areas), its title and its one unit."""
    if not any(ly["axis"] == side for ly in out_layers):
        return None if side == "right" else {"domain": [0, 1], "title": title, "unit": None}
    vals = [v for ly in out_layers if ly["axis"] == side for s in ly["series"] for p in s["points"]
            for v in (p.get("y"), p.get("y0")) if isnum(v)]
    if any(ly["mark"] in ("bar", "area") and ly["axis"] == side for ly in out_layers):
        vals.append(0)
    us = list(dict.fromkeys(u for u in units if u))
    if len(us) > 1:
        labels.append({"code": "mixed_units", "text": f"The {side} axis holds values in different units ({', '.join(us)}): read with care."})
    return {"domain": [clean(min(vals)), clean(max(vals))] if vals else [0, 1], "title": title, "unit": _shown(us[0]) if len(us) == 1 else None}


def _points(data: _Data, ly: dict, cat: dict | None, val: dict | None, band: bool, labels: list[dict], xkey) -> list[dict]:
    enc = ly["encode"]
    lab, size, y2 = enc.get("label"), enc.get("size"), enc.get("y2")
    if ly["mark"] == "rule" and (not cat or not val):
        # a reference line: across the plot at each value (y only), or down it at each x (x only)
        out = []
        for r in data.rows:
            if val:
                v = r[data.idx[val["field"]]]
                if isnum(v):
                    out.append({"x": None, "y": clean(v), **({"label": str(r[data.idx[lab['field']]])} if lab else {})})
            elif cat:
                k = xkey(ly, r)
                if k is not None:
                    out.append({"x": k, "y": None, **({"label": str(r[data.idx[lab['field']]])} if lab else {})})
        return out
    if band:
        got = _group(data, lambda r: xkey(ly, r), val, labels, f"the same {nm(cat['field'])}")
        extra = {}
        for r in data.rows:  # the label, size and range end of a category: its first row's (these are not summed)
            k = xkey(ly, r)
            if k is None or k in extra:
                continue
            extra[k] = {**({"label": _cell_text(r[data.idx[lab['field']]])} if lab else {}),
                        **({"size": clean(r[data.idx[size['field']]])} if size and isnum(r[data.idx[size['field']]]) else {}),
                        **({"y0": clean(r[data.idx[y2['field']]])} if y2 and isnum(r[data.idx[y2['field']]]) else {})}
        if cat.get("bin") and val.get("agg") == "count":  # a histogram: an empty bin is a real count of 0, drawn in its place
            got = {k: got.get(k, 0) for k in data.domain(cat)}
        return [{"x": k, "y": v, **extra.get(k, {})} for k, v in got.items()]
    out = []
    for r in data.rows:
        x = r[data.idx[cat["field"]]]
        y = 1 if val.get("agg") == "count" else r[data.idx[val["field"]]]
        if not isnum(x):
            continue
        out.append({"x": clean(x), "y": clean(y) if isnum(y) else None,
                    **({"label": _cell_text(r[data.idx[lab['field']]])} if lab else {}),
                    **({"size": clean(r[data.idx[size['field']]])} if size and isnum(r[data.idx[size['field']]]) else {}),
                    **({"y0": clean(r[data.idx[y2['field']]])} if y2 and isnum(r[data.idx[y2['field']]]) else {})})
    if ly["mark"] in ("line", "area"):
        out.sort(key=lambda p: p["x"])
    return out


def _cell_text(v) -> str:
    return "" if v is None else (show(v) if isnum(v) else str(v))


def _layer_name(data: _Data, ly: dict, li: int) -> str:
    """How a label names one layer of the chart for a reader: by what it shows ("The Flow bars"), never by its number alone."""
    marks = {"bar": "bars", "line": "line", "point": "points", "area": "area", "rule": "reference lines", "text": "labels"}
    enc = ly["encode"]
    val = enc.get("y") or enc.get("x") or enc.get("label")
    what = nm(_title(data, val), 40) if val else ""
    return f"The {what} {marks.get(ly['mark'], ly['mark'])}".replace("  ", " ") if what else f"The {marks.get(ly['mark'], ly['mark'])} (part {li + 1} of the chart)"


def _stack(ly: dict, series: list[dict], labels: list[dict], name: str) -> bool:
    """Stacks bars or areas: "zero" piles the series up, "normalize" makes each category's total 100 (shares by code)."""
    mode = ly.get("stack") or "none"
    if mode == "none" or ly["mark"] not in ("bar", "area") or len(series) < 1:
        if mode != "none" and ly["mark"] not in ("bar", "area"):
            labels.append({"code": "stack_ignored", "text": f"{name}: only bars and areas can be stacked; drawn as asked, not stacked."})
        return False
    if any(isnum(p.get("y")) and p["y"] < 0 for s in series for p in s["points"]):
        labels.append({"code": "stack_negative", "text": f"{name}: negative values cannot be stacked honestly; drawn side by side."})
        return False
    if any("y0" in p for s in series for p in s["points"]):
        labels.append({"code": "stack_ignored", "text": f"{name}: bars that have their own start value are not stacked."})
        return False
    totals: dict = {}
    for s in series:
        for p in s["points"]:
            if isnum(p.get("y")):
                totals[p["x"]] = totals.get(p["x"], 0) + p["y"]
    base: dict = {}
    for s in series:
        for p in s["points"]:
            if not isnum(p.get("y")):
                continue
            v = p["y"]
            p["value"] = p["y"]  # the part itself, as stated; y0 and y are where code piled it
            if mode == "normalize":
                t = totals.get(p["x"]) or 0
                v = v / t * 100 if t else 0
                p["share"] = clean(round(v, 1))
            b = base.get(p["x"], 0)
            p["y0"], p["y"] = clean(b), clean(b + v)
            base[p["x"]] = b + v
    if mode == "normalize":
        labels.append({"code": "normalized", "text": f"{name}: each bar shows percent of its own total, worked out by code."})
    else:
        labels.append({"code": "stacked", "text": f"{name}: stacked; each total is the sum of its parts, added by code."})
    return True
