"""W19 P9-1: ONE declarative visual grammar for chat answers (a fenced ```visual block of JSON, version 1).

THE AI WRITES DATA, NEVER CODE. A block is an envelope {"v": 1, "kind": chart | graph | table | gantt | timeline, "title",
"sources", "notes", ...}. The schema (keys, enums, limits, the verdict words, the characters stripped, the palette) lives in ONE
file, `contracts/visual_spec_v1.json`, read here and by the screen (`frontend/.../visual/v1/spec.ts`); neither side copies it.

WHAT THIS MODULE DOES TO A BLOCK
- Reads it safely: a byte cap BEFORE parsing; NaN, Infinity and numbers too large to draw refused; a depth cap.
- Rebuilds it from allow-listed keys only (an unknown key, `__proto__`, `style`, `href` ... never reaches the output); strips
  control and direction-override characters; cuts text over the cap WITH a visible "…". What it cleaned is said, never silent.
- LABELS, NEVER DROPS: a verdict word (pass, fail, comply, accept, reject) makes the block "AI opinion, to be checked"; it is still
  drawn. A chart that cannot be drawn honestly (an unknown mark, rows of different lengths, a value that is not a number ...)
  becomes a TABLE of its data with the reason. Only JSON that cannot be read at all is left out, with the reason.
- Code works out everything a chart claims as computed (`chat_visual_calc`: bins, sums, means, stacks, shares, calculated fields)
  and the server's number check looks for every STATED number in the cited passages (`chat_visual_blocks.check_numbers`).
  Both go to the server's record of the block (`visual_checks`, keyed by the SHA-256 of the canonical body); the screen draws a
  chart only from that record and shows "checked by code" only from it, never from the block text.

Gantt charts and timelines keep their own schema and code (`chat_gantt`), wrapped in the envelope ("data" holds the #2224 JSON).

The way back is CHAT_VISUAL_GRAMMAR_ENABLED (default on): off, a ```visual block is left out and an old ```chart or ```diagram
block is handled exactly as before.
"""

from __future__ import annotations

import json
import logging
import re
from collections import OrderedDict
from pathlib import Path

from . import chat_visual_calc as calc

log = logging.getLogger(__name__)

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "contracts" / "visual_spec_v1.json"


def _load_schema() -> dict | None:
    try:
        return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("visual grammar: schema file not readable; ```visual blocks are left out")
        return None


SCHEMA = _load_schema() or {}
LIMITS: dict = SCHEMA.get("limits", {})
KEYS: dict = {k: frozenset(v) for k, v in SCHEMA.get("keys", {}).items()}
ENUMS: dict = {k: tuple(v) for k, v in SCHEMA.get("enums", {}).items()}
_VERDICT = re.compile(SCHEMA.get("verdict_words", r"(?!x)x"), re.IGNORECASE)
#: keys only the server writes: what it cleaned and why a block became a table. In what the AI wrote they are ignored.
SERVER_ONLY = frozenset(SCHEMA.get("server_only", ()))
_STRIP = re.compile(SCHEMA.get("strip_chars", r"(?!x)x"))
FENCE = SCHEMA.get("fence", "visual")


def enabled() -> bool:
    from .config import settings

    return bool(SCHEMA) and bool(getattr(settings, "chat_visual_grammar_enabled", True))


#: What stands in for a ```visual block whose JSON cannot be read at all (its reason follows, in words without figures, so the
#: claim check never takes it for a claim).
LEFT_OUT = "(A visual the AI wrote could not be read, so it was left out: {reason}. AI-made, to be checked.)"

#: The record's plain words for what the server cleaned (kept with the server's own output, `_OWN`, never read from a block).
CLEANED_TEXT = {
    "unknown_keys": "Keys that are not part of the format were left out.",
    "text_cut": "Text longer than the limit was cut; the cut is marked with …",
    "controls_stripped": "Hidden control or direction characters were removed.",
    "rows_capped": "Only the first rows up to the limit are kept.",
    "notes_capped": "Only the first notes up to the limit are kept.",
    "cells_emptied": "Cells that were not one value (a list or an object) are left empty.",
    "sources_capped": "Source numbers that could not be read were left out.",
}
VERDICT_TEXT = "Words of a verdict (pass, fail, comply, accept or reject) are written in it: AI opinion, to be checked."


class Unreadable(ValueError):
    """The block's JSON cannot be read; `str(e)` is the reason in plain words (no figures)."""


# ------------------------------------------------------------------------------------------------ reading

def _no_constant(_name: str):
    raise Unreadable("it holds a value that is not a real number (NaN or infinity)")


def _finite_float(s: str) -> float:
    v = float(s)
    if not calc.isnum(v) or abs(v) > LIMITS.get("number_abs", 1e15):
        raise Unreadable("it holds a number too large to draw")
    return 0.0 if v == 0 else v


def _bounded_int(s: str) -> int:
    if len(s.lstrip("-")) > 16:
        raise Unreadable("it holds a number too large to draw")
    v = int(s)
    if abs(v) > LIMITS.get("number_abs", 1e15):
        raise Unreadable("it holds a number too large to draw")
    return v


def _depth(obj) -> int:
    """How deeply the value nests (iterative: a hostile depth cannot overflow the stack)."""
    deepest, stack = 0, [(obj, 1)]
    while stack:
        v, d = stack.pop()
        if isinstance(v, (dict, list)):
            deepest = max(deepest, d)
            stack.extend((x, d + 1) for x in (v.values() if isinstance(v, dict) else v))
    return deepest


def read(raw: str) -> dict:
    """The block's JSON object, read safely; `Unreadable` with the reason otherwise."""
    if len((raw or "").encode("utf-8")) > LIMITS.get("bytes", 65536):
        raise Unreadable("it is larger than the size limit")
    try:
        obj = json.loads(raw, parse_constant=_no_constant, parse_float=_finite_float, parse_int=_bounded_int)
    except Unreadable:
        raise
    except (ValueError, RecursionError):
        raise Unreadable("its JSON is not valid") from None
    if not isinstance(obj, dict):
        raise Unreadable("it is not one JSON object")
    if _depth(obj) > LIMITS.get("depth", 6):
        raise Unreadable("it is nested more deeply than the format allows")
    return obj


# ------------------------------------------------------------------------------------------------ cleaning

class _Clean:
    """What the rebuild cleaned (codes of `ENUMS["cleaned"]`)."""

    def __init__(self):
        self.codes: set[str] = set()
        #: why the block is drawn as a table: set by the server's own fallback path only, never read from the block
        self.fallback: str | None = None

    def text(self, v, limit: int | None = None) -> str | None:
        if v is None or isinstance(v, bool):
            return None
        if calc.isnum(v):
            s = calc.show(v)
        elif isinstance(v, str):
            s = v
        else:
            return None
        stripped = _STRIP.sub("", s)
        if stripped != s:
            self.codes.add("controls_stripped")
        from .chat_visual_blocks import normalise

        s = re.sub(r"\s+", " ", normalise(stripped)).strip()
        limit = limit or LIMITS.get("text", 200)
        if len(s) > limit:
            s = s[:limit - 1].rstrip() + "…"
            self.codes.add("text_cut")
        return s or None

    def keys(self, o: dict, allowed: frozenset) -> dict:
        o = {k: v for k, v in o.items() if k not in SERVER_ONLY}  # the server's own words: never taken from the AI
        if set(o) - allowed:
            self.codes.add("unknown_keys")
        return {k: v for k, v in o.items() if k in allowed}

    def sources(self, v) -> list[int]:
        out: list[int] = []
        for x in v if isinstance(v, list) else ([] if v is None else [v]):
            if isinstance(x, str) and re.fullmatch(r"[Ss]?\d{1,3}", x.strip()):
                x = int(x.strip().lstrip("Ss"))
            if isinstance(x, bool) or not isinstance(x, int) or not 1 <= x <= 999:
                self.codes.add("sources_capped")
                continue
            if x not in out:
                out.append(x)
        if len(out) > LIMITS.get("sources", 50):
            out = out[:LIMITS.get("sources", 50)]
            self.codes.add("sources_capped")
        return out

    def notes(self, v) -> list[str]:
        items = v if isinstance(v, list) else ([v] if isinstance(v, str) else [])
        out = [t for t in (self.text(x) for x in items) if t]
        if len(out) > LIMITS.get("notes", 6):
            out = out[:LIMITS.get("notes", 6)]
            self.codes.add("notes_capped")
        return out

    def enum(self, v, name: str, default=None):
        return v if isinstance(v, str) and v in ENUMS.get(name, ()) else default

    def cell(self, v):
        if v is None or isinstance(v, bool):
            return None if v is None else ("true" if v else "false")
        if calc.isnum(v):
            return calc.clean(v)
        if isinstance(v, str):
            return self.text(v)
        self.codes.add("cells_emptied")
        return None


class _Fallback(Exception):
    """The block cannot be drawn as asked: `table` is its data as a table, `reason` why."""

    def __init__(self, reason: str, table: dict | None):
        super().__init__(reason)
        self.reason, self.table = reason, table


def _envelope(o: dict, kind: str, c: _Clean) -> dict:
    head: dict = {"v": 1, "kind": kind}
    title = c.text(o.get("title"))
    if title:
        head["title"] = title
    head["sources"] = c.sources(o.get("sources"))
    notes = c.notes(o.get("notes"))
    if notes:
        head["notes"] = notes
    return head


# ------------------------------------------------------------------------------------------------ chart

def _table_from(head: dict, columns: list[dict], rows: list[list], reason: str) -> dict:
    del reason  # the reason goes with the _Fallback, never into the block
    return {**{k: v for k, v in head.items() if k != "kind"}, "kind": "table", "columns": columns, "rows": rows}


def _channel(v, names: set[str], c: _Clean, where: str) -> dict | None:
    if isinstance(v, str):
        v = {"field": v}
    if not isinstance(v, dict):
        return None
    v = c.keys(v, KEYS["channel"])
    ch: dict = {}
    field = c.text(v.get("field"))
    if field is not None:
        if field not in names:
            raise ValueError(f"{where} uses a field that is not in the data")
        ch["field"] = field
    agg = c.enum(v.get("agg"), "agg")
    if v.get("agg") is not None and agg is None:
        raise ValueError(f"{where} asks for a sum or count code does not know")
    if agg:
        ch["agg"] = agg
    if v.get("bin") is not None:
        b = v.get("bin")
        if b is True:
            b = 10
        if isinstance(b, bool) or not isinstance(b, int) or not LIMITS["bins_min"] <= b <= LIMITS["bins_max"]:
            raise ValueError(f"{where} asks for a number of bins outside {LIMITS['bins_min']} to {LIMITS['bins_max']}")
        ch["bin"] = b
    if "field" not in ch and agg != "count":
        raise ValueError(f"{where} names no field")
    return ch


def _chart(o: dict, c: _Clean) -> tuple[dict, dict | None]:
    """(canonical chart, drawn) or `_Fallback` with the data as a table."""
    o = c.keys(o, KEYS["chart"])
    head = _envelope(o, "chart", c)
    data = o.get("data") if isinstance(o.get("data"), dict) else {}
    data = c.keys(data, KEYS["data"])
    fields_raw, rows_raw = data.get("fields"), data.get("rows")
    if not isinstance(fields_raw, list) or not fields_raw or not isinstance(rows_raw, list):
        raise _Fallback("the chart has no data table (fields and rows)", None)
    if len(rows_raw) > LIMITS["rows"]:
        rows_raw = rows_raw[:LIMITS["rows"]]
        c.codes.add("rows_capped")
    rows = [[c.cell(x) for x in r] if isinstance(r, list) else [c.cell(r)] for r in rows_raw]
    width = max([len(fields_raw)] + [len(r) for r in rows])
    names_seen: list[str] = []
    for i in range(width):
        f = fields_raw[i] if i < len(fields_raw) and isinstance(fields_raw[i], dict) else {}
        n = c.text(f.get("name") if f else (fields_raw[i] if i < len(fields_raw) else None)) or f"Column {i + 1}"
        names_seen.append(n)
    columns_for_table = []
    for i, n in enumerate(names_seen):
        f = fields_raw[i] if i < len(fields_raw) and isinstance(fields_raw[i], dict) else {}
        unit = c.text(f.get("unit"), 40) if f else None
        columns_for_table.append({"name": n, **({"unit": unit} if unit else {})})

    def fallback(reason: str):
        padded = [r + [None] * (width - len(r)) for r in rows]
        return _Fallback(reason, _table_from(head, columns_for_table, padded, reason))

    if len(fields_raw) > LIMITS["fields"]:
        raise fallback(f"it has more fields than the limit of {LIMITS['fields']}")
    if any(len(r) != len(fields_raw) for r in rows):
        raise fallback("its rows do not all have one value per field")
    if len(set(names_seen)) != len(names_seen):
        raise fallback("two fields share a name")
    try:
        fields = _fields(fields_raw, rows, names_seen, c)
        layers = _layers(o.get("layers"), {f["name"] for f in fields}, c)
        drawn, labels = calc.build(fields, rows, layers, LIMITS)
    except (ValueError, calc.CannotDraw) as e:  # CannotDraw is a ValueError too: either way, the data as a table
        raise fallback(str(e)) from None
    spec = {**head, "data": {"fields": fields, "rows": rows}, "layers": layers}
    return spec, {"drawn": drawn, "labels": labels}


def _fields(fields_raw: list, rows: list[list], names: list[str], c: _Clean) -> list[dict]:
    """The chart's fields (name, type, unit, basis, formula); ValueError with the reason when they cannot hold its rows."""
    fields: list[dict] = []
    for i, f in enumerate(fields_raw):
        f = c.keys(f, KEYS["field"]) if isinstance(f, dict) else {"name": f}
        col = [r[i] for r in rows]
        typ = c.enum(f.get("type"), "field_type")
        if typ is None:
            typ = "quantitative" if col and all(v is None or calc.isnum(v) for v in col) and any(calc.isnum(v) for v in col) else "nominal"
        if typ == "quantitative" and any(v is not None and not calc.isnum(v) for v in col):
            raise ValueError(f"{names[i]} is a number field but holds a value that is not a number")
        field = {"name": names[i], "type": typ}
        unit = c.text(f.get("unit"), 40)
        if unit:
            field["unit"] = unit
        field["basis"] = c.enum(f.get("basis"), "basis", "stated")
        if field["basis"] == "calculated" and isinstance(f.get("formula"), dict):
            fo = c.keys(f["formula"], KEYS["formula"])
            op, of = c.enum(fo.get("op"), "formula_op"), fo.get("of")
            need = 2 if op in ("difference", "ratio", "percent_of") else None
            if op and isinstance(of, list) and all(isinstance(x, str) for x in of) and (len(of) == need if need else len(of) >= 2):
                field["formula"] = {"op": op, "of": [c.text(x) for x in of]}
        fields.append(field)
    by_name = {f["name"]: f for f in fields}
    for f in fields:
        fo = f.get("formula")
        if fo and not all(n in by_name and by_name[n]["type"] == "quantitative" and by_name[n]["basis"] != "calculated" for n in fo["of"]):
            raise ValueError(f"{f['name']} is worked out from fields that are not stated number fields of this chart")
    return fields


def _layers(layers_raw, names: set[str], c: _Clean) -> list[dict]:
    """The chart's layers (mark, encodings, stack, axis, hole); ValueError with the reason when one cannot be drawn."""
    if not isinstance(layers_raw, list) or not layers_raw:
        raise ValueError("it says no way to draw the data (no layers)")
    if len(layers_raw) > LIMITS["layers"]:
        raise ValueError(f"it has more layers than the limit of {LIMITS['layers']}")
    layers: list[dict] = []
    for li, ly in enumerate(layers_raw):
        if not isinstance(ly, dict):
            raise ValueError(f"layer {li + 1} is not a layer")
        ly = c.keys(ly, KEYS["layer"])
        mark = c.enum(ly.get("mark"), "mark")
        if mark is None:
            raise ValueError(f"layer {li + 1} asks for a mark code cannot draw")
        enc_raw = c.keys(ly.get("encode") if isinstance(ly.get("encode"), dict) else {}, KEYS["encode"])
        enc = {name: ch for name in ENUMS_ORDER_ENCODE if name in enc_raw
               for ch in [_channel(enc_raw[name], names, c, f"layer {li + 1}")] if ch}
        layer = {"mark": mark, "encode": enc}
        stack = c.enum(ly.get("stack"), "stack")
        if stack and stack != "none":
            layer["stack"] = stack
        if c.enum(ly.get("axis"), "axis") == "right":
            layer["axis"] = "right"
        if ly.get("hole") is True:
            layer["hole"] = True
        layers.append(layer)
    return layers


ENUMS_ORDER_ENCODE = ("x", "y", "y2", "color", "size", "theta", "label")


# ------------------------------------------------------------------------------------------------ graph

def _graph(o: dict, c: _Clean) -> dict:
    o = c.keys(o, KEYS["graph"])
    head = _envelope(o, "graph", c)
    nodes_raw = o.get("nodes") if isinstance(o.get("nodes"), list) else []
    edges_raw = o.get("edges") if isinstance(o.get("edges"), list) else []
    groups_raw = o.get("groups") if isinstance(o.get("groups"), list) else []
    nodes = [c.keys(n, KEYS["node"]) if isinstance(n, dict) else {"id": n, "label": n} for n in nodes_raw]
    edges = [c.keys(e, KEYS["edge"]) for e in edges_raw if isinstance(e, dict)]
    groups = [c.keys(g, KEYS["group"]) for g in groups_raw if isinstance(g, dict)]

    def fallback(reason: str):
        rows = [[c.text(e.get("from")), c.text(e.get("to")), c.text(e.get("label"))] for e in edges]
        linked = {r[0] for r in rows} | {r[1] for r in rows}
        rows += [[c.text(n.get("label")) or c.text(n.get("id")), None, None] for n in nodes if c.text(n.get("id")) not in linked]
        return _Fallback(reason, _table_from(head, [{"name": "From"}, {"name": "To"}, {"name": "Label"}], rows[:LIMITS["rows"]], reason))

    if not nodes:
        raise fallback("it has no boxes (nodes)")
    if len(nodes) > LIMITS["nodes"] or len(edges) > LIMITS["edges"] or len(groups) > LIMITS["groups"]:
        raise fallback("it has more boxes, arrows or groups than can be drawn")
    out_groups, gids = [], set()
    for g in groups:
        gid = c.text(g.get("id"))
        if not gid or gid in gids:
            raise fallback("two groups share a name, or a group has none")
        gids.add(gid)
        out_groups.append({"id": gid, "label": c.text(g.get("label")) or gid, **({"parent": c.text(g.get("parent"))} if g.get("parent") else {})})
    for g in out_groups:
        seen, p = {g["id"]}, g.get("parent")
        while p:
            if p not in gids or p in seen:
                raise fallback("a group sits inside a group that is not listed, or inside itself")
            seen.add(p)
            p = next(x.get("parent") for x in out_groups if x["id"] == p)
    out_nodes, ids = [], set()
    for n in nodes:
        nid = c.text(n.get("id"))
        if not nid or nid in ids:
            raise fallback("two boxes share an id, or a box has none")
        ids.add(nid)
        node = {"id": nid, "label": c.text(n.get("label")) or nid}
        grp = c.text(n.get("group"))
        if grp:
            if grp not in gids:
                raise fallback(f"box {nid} is in a group that is not listed")
            node["group"] = grp
        shape = c.enum(n.get("shape"), "shape")
        if shape and shape != "box":
            node["shape"] = shape
        out_nodes.append(node)
    out_edges = []
    for e in edges:
        a, b = c.text(e.get("from")), c.text(e.get("to"))
        if a not in ids or b not in ids:
            raise fallback("an arrow starts or ends at a box that is not listed")
        edge = {"from": a, "to": b}
        lab = c.text(e.get("label"))
        if lab:
            edge["label"] = lab
        if c.enum(e.get("style"), "edge_style") == "dashed":
            edge["style"] = "dashed"
        out_edges.append(edge)
    spec = {**head, "nodes": out_nodes, "edges": out_edges}
    if out_groups:
        spec["groups"] = out_groups
    spec["layout"] = c.enum(o.get("layout"), "layout", "layered")
    spec["direction"] = c.enum(o.get("direction"), "direction", "LR")
    return spec


# ------------------------------------------------------------------------------------------------ table

def _table(o: dict, c: _Clean) -> dict:
    o = c.keys(o, KEYS["table"])
    head = _envelope(o, "table", c)
    cols_raw = o.get("columns") if isinstance(o.get("columns"), list) else []
    rows_raw = o.get("rows") if isinstance(o.get("rows"), list) else []
    if len(rows_raw) > LIMITS["rows"]:
        rows_raw = rows_raw[:LIMITS["rows"]]
        c.codes.add("rows_capped")
    rows = [[c.cell(x) for x in r] if isinstance(r, list) else [c.cell(r)] for r in rows_raw]
    width = max([len(cols_raw)] + [len(r) for r in rows] + [1])
    if width > LIMITS["columns"]:
        rows = [r[:LIMITS["columns"]] for r in rows]
        width = LIMITS["columns"]
        c.codes.add("cells_emptied")
    columns = []
    for i in range(width):
        col = cols_raw[i] if i < len(cols_raw) else None
        col = c.keys(col, KEYS["column"]) if isinstance(col, dict) else {"name": col}
        name = c.text(col.get("name")) or (f"Column {i + 1}" if i < len(cols_raw) else f"Extra {i + 1 - len(cols_raw)}")
        column = {"name": name}
        unit = c.text(col.get("unit"), 40)
        if unit:
            column["unit"] = unit
        align = c.enum(col.get("align"), "align")
        if align:
            column["align"] = align
        columns.append(column)
    if any(len(r) != width for r in rows) and not c.fallback:
        c.fallback = "some rows had fewer values than columns; their empty cells are shown empty"
    rows = [r + [None] * (width - len(r)) for r in rows]
    spec = {**head, "columns": columns, "rows": rows}
    rs = o.get("row_sources")
    if isinstance(rs, list):
        spec["row_sources"] = [c.sources(x) for x in rs[:len(rows)]]
    return spec


# ------------------------------------------------------------------------------------------------ gantt and timeline

_SCHEDULE_COLUMNS = ("id", "label", "group", "lane", "start", "finish", "date", "duration_days", "depends", "date_basis")


def _schedule(o: dict, kind: str, c: _Clean) -> tuple[dict, dict]:
    """(canonical envelope, chat_gantt's spec) or `_Fallback` with the tasks or events as a table."""
    from . import chat_gantt

    o = c.keys(o, KEYS[kind])
    head = _envelope(o, kind, c)
    data = o.get("data") if isinstance(o.get("data"), dict) else {}
    inner = dict(data)
    if "title" not in inner and head.get("title"):
        inner["title"] = head["title"]
    if "sources" not in inner and head.get("sources"):
        inner["sources"] = head["sources"]
    items = data.get("tasks" if kind == "gantt" else "events")
    items = [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []

    def fallback(reason: str):
        cols = [k for k in _SCHEDULE_COLUMNS if any(k in x for x in items)]
        rows = [[c.cell(", ".join(map(str, x[k])) if isinstance(x.get(k), list) else x.get(k)) for k in cols] for x in items]
        return _Fallback(reason, _table_from(head, [{"name": k.replace("_", " ")} for k in cols] or [{"name": "Item"}], rows[:LIMITS["rows"]], reason))

    if not chat_gantt.enabled():
        raise fallback("Gantt charts and timelines are switched off")
    spec = (chat_gantt.parse_gantt if kind == "gantt" else chat_gantt.parse_timeline)(json.dumps(inner, ensure_ascii=False))
    if spec is None:
        raise fallback(f"the {'Gantt chart' if kind == 'gantt' else 'timeline'} does not follow its schedule format "
                       "(dates as YYYY-MM-DD, known ids, no loop)")
    canon = {"v": 1, "kind": kind, "data": spec}
    if head.get("notes"):
        canon["notes"] = head["notes"]
    return canon, spec


# ------------------------------------------------------------------------------------------------ the one entry

def _strings(v) -> list[str]:
    out, stack = [], [v]
    while stack:
        x = stack.pop()
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, dict):
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)
    return out


def _numbers(spec: dict) -> list[float]:
    """Every number the block STATES (the server's number check): stated number cells, and any number written in its words.
    Values code works out (calculated fields, bins, sums, shares) are not looked for; assumed values and dates are labelled."""
    from .chat_visual_blocks import numbers_in

    words: list[str] = [spec.get("title") or "", *(spec.get("notes") or [])]
    nums: list[float] = []
    kind = spec["kind"]
    if kind == "chart":
        fields = spec["data"]["fields"]
        for r in spec["data"]["rows"]:
            for f, v in zip(fields, r, strict=True):
                if f["type"] == "quantitative":
                    if f["basis"] == "stated" and calc.isnum(v):
                        nums.append(v)
                elif f["type"] != "temporal" and isinstance(v, str):
                    words.append(v)
        words += [f["name"] for f in fields]
    elif kind == "graph":
        # box and group names are names ("Node 11", "Stage 2"), not values: only the arrows' words are looked for (said, _labels)
        words += [e.get("label") or "" for e in spec["edges"]]
    elif kind == "table":
        words += [col["name"] for col in spec["columns"]]
        for r in spec["rows"]:
            for v in r:
                if calc.isnum(v):
                    nums.append(v)
                elif isinstance(v, str):
                    words.append(v)
    return nums + [n for w in words for n in numbers_in(w)]


def canonical(obj: dict) -> tuple[dict, dict]:
    """The canonical block (allow-listed, cleaned, possibly turned into a table) and what code made of it:
    {kind, labels, drawn?, schedule_spec?}. Never raises for a readable object."""
    c = _Clean()
    named = obj.get("kind").strip().lower() if isinstance(obj.get("kind"), str) else obj.get("kind")  # "Gantt" is the gantt kind
    kind = named if named in ENUMS_KINDS() else None
    extra: dict = {"labels": []}
    try:
        if obj.get("v") not in (1, None):
            raise _Fallback("it is written for another version of the format", _guess_table(obj, c))
        if kind == "chart":
            spec, got = _chart(obj, c)
            extra.update(got)
            extra["labels"] = got["labels"]
        elif kind == "graph":
            spec = _graph(obj, c)
        elif kind == "table":
            spec = _table(obj, c)
        elif kind in ("gantt", "timeline"):
            spec, extra["schedule_spec"] = _schedule(obj, kind, c)
        else:
            raise _Fallback("it asks for a kind of visual code cannot draw", _guess_table(obj, c))
    except _Fallback as fb:
        if fb.table is None:
            fb.table = _guess_table(obj, c)
        if fb.table is None:
            raise Unreadable(fb.reason) from None
        c.fallback = fb.reason
        spec = _table(fb.table, c)
        extra = {"labels": []}
    spec, extra = _fit_size(spec, extra, obj, c)
    extra["fallback"], extra["cleaned"] = c.fallback, sorted(c.codes)
    return spec, extra


def _size(spec: dict) -> int:
    return len(json.dumps(spec, ensure_ascii=False).encode("utf-8"))


def _fit_size(spec: dict, extra: dict, obj: dict, c: _Clean) -> tuple[dict, dict]:
    """The block as written out must still fit the format's size (long numbers grow when written in full): a chart becomes a
    table of its data, and a table keeps its first rows (said); anything else that does not fit is left out with its reason."""
    cap = LIMITS.get("bytes", 65536)
    if _size(spec) <= cap:
        return spec, extra
    if spec["kind"] == "chart":
        table = _guess_table(obj, c)
        if table is None:
            raise Unreadable("written out in full it is larger than a visual may be")
        c.fallback = "written out in full, its numbers are too long to draw as a chart; its data is shown instead"
        spec, extra = _table(table, c), {"labels": []}
    if spec["kind"] != "table":
        raise Unreadable("written out in full it is larger than a visual may be")
    rows = spec["rows"]
    keep = len(rows)
    while keep > 1 and _size({**spec, "rows": rows[:keep], "row_sources": (spec.get("row_sources") or [])[:keep]}) > cap:
        keep = keep * 3 // 4
    spec = {**spec, "rows": rows[:keep]}
    if "row_sources" in spec:
        spec["row_sources"] = spec["row_sources"][:keep]
    if _size(spec) > cap:
        raise Unreadable("written out in full it is larger than a visual may be")
    c.codes.add("rows_capped")
    return spec, extra


def ENUMS_KINDS() -> tuple:
    return tuple(SCHEMA.get("kinds", ()))


def _guess_table(obj: dict, c: _Clean) -> dict | None:
    """The data of a block of an unknown kind, as a table, when it has any (fields and rows, or columns and rows); else None."""
    head = {"v": 1, "kind": "table", "title": c.text(obj.get("title")), "sources": c.sources(obj.get("sources"))}
    head = {k: v for k, v in head.items() if v is not None}
    data = obj.get("data") if isinstance(obj.get("data"), dict) else obj
    rows = data.get("rows") if isinstance(data.get("rows"), list) else None
    if rows is None:
        return None
    cols = data.get("fields") or data.get("columns") or []
    cols = [x if isinstance(x, dict) else {"name": x} for x in (cols if isinstance(cols, list) else [])]
    return {**head, "columns": [{"name": x.get("name"), **({"unit": x["unit"]} if x.get("unit") else {})} for x in cols], "rows": rows}


def verdict_in(s: str) -> bool:
    """A verdict word in `s`, also when written with look-alike letters (fullwidth, Cyrillic, Greek) or accents."""
    from .word_fold import fold_compat

    return bool(_VERDICT.search(fold_compat(_STRIP.sub("", s))))


def _cut_label(text: str) -> str:
    cap = LIMITS.get("label_text", 480)
    return text if len(text) <= cap else text[:cap - 1].rstrip() + "…"


def _labels(spec: dict, extra: dict) -> list[dict]:
    out = list(extra.get("labels") or [])
    if spec["kind"] == "graph" and any(re.search(r"\d", x["label"]) for x in [*spec["nodes"], *spec.get("groups", [])]):
        out.append({"code": "names_not_checked", "text": "Numbers in the names of boxes and groups are read as names, not values: "
                                                         "code does not look for them in the sources."})
    if extra.get("fallback"):
        out.insert(0, {"code": "fallback", "text": f"Drawn as a table: {extra['fallback']}."})
    for code in extra.get("cleaned") or []:
        out.append({"code": code, "text": CLEANED_TEXT[code]})
    if any(verdict_in(s) for s in _strings({k: v for k, v in spec.items() if k != "kind"})):
        out.insert(0, {"code": "verdict", "text": VERDICT_TEXT})
    return [{"code": lab["code"], "text": _cut_label(lab["text"])} for lab in out]


#: The labels of the blocks this server wrote, by the hash of the body it wrote: when its own output comes back (a block set
#: aside while the claims are checked is checked again at the final step) it keeps what the server said of it the first time.
#: Only the server's exact output matches; nothing the AI writes can set these.
_OWN: OrderedDict[str, list[dict]] = OrderedDict()
_OWN_MAX = 4096


def _remember(key: str, labels: list[dict]) -> None:
    _OWN[key] = labels
    _OWN.move_to_end(key)
    while len(_OWN) > _OWN_MAX:
        _OWN.popitem(last=False)


def checked(obj: dict, passages: list[dict], counts: list[dict] | None = None) -> tuple[str, dict]:
    """The ```visual block as the server writes it and its record (number check, labels, drawn chart), keyed by the body's hash.
    `Unreadable` when nothing can be shown. `counts`: the library counts code gave this turn (server-side): a chart whose every
    stated value equals them is "counted" (`chat_library_counts.counted_check`), else the number check decides as before."""
    from . import chat_gantt
    from .chat_visual_blocks import _clean, block_hash, check_numbers, table_totals

    came = block_hash(json.dumps(obj, ensure_ascii=False))
    spec, extra = canonical(obj)
    body = json.dumps(spec, ensure_ascii=False)
    key = block_hash(body)
    labels = _OWN[key] if came == key and key in _OWN else _labels(spec, extra)
    _remember(key, labels)
    if spec["kind"] in ("gantt", "timeline"):
        check = chat_gantt.check(spec["kind"], extra["schedule_spec"], passages)
    else:
        sources = list(spec.get("sources") or [])
        for rs in spec.get("row_sources") or []:
            sources += [n for n in rs if n not in sources]
        check = check_numbers(_numbers(spec), sources, passages)
        if counts and spec["kind"] == "chart":
            from . import chat_library_counts

            check = chat_library_counts.counted_check(spec, counts) or check
    record = {"hash": key, **check,
              "checked": [_clean(x) for x in check["checked"]], "missing": [_clean(x) for x in check["missing"]]}
    v1: dict = {"kind": spec["kind"], "labels": [dict(lab) for lab in labels]}
    if "drawn" in extra:
        v1["drawn"] = extra["drawn"]
    record["v1"] = v1
    if spec["kind"] == "table":
        sums = table_totals({"header": [col["name"] for col in spec["columns"]],
                             "rows": [["" if v is None else str(v) for v in r] for r in spec["rows"]]})
        if sums:
            record["agreement"] = {"state": "differ", "differences": sums[:8], "more": max(0, len(sums) - 8),
                                   "chart_rows": 0, "table_rows": len(spec["rows"]), "compared": 0}
    return f"```{FENCE}\n{body}\n```", record


def left_out(reason: str) -> str:
    return LEFT_OUT.format(reason=reason)


def block(body: str, passages: list[dict], counts: list[dict] | None = None) -> tuple[str, dict | None]:
    """A ```visual body: (block, record), or (the left-out sentence with its reason, None)."""
    try:
        return checked(read(body), passages, counts)
    except Unreadable as e:
        return left_out(str(e)), None


# ------------------------------------------------------------------------------------------------ old blocks

def from_legacy(kind: str, old: dict) -> dict:
    """An old ```chart or ```diagram spec (`chat_visual_blocks.parse_chart` / `parse_diagram` with loose labels) as a v1 block."""
    head = {"v": 1, "title": old.get("title"), "sources": old.get("sources") or []}
    if kind == "diagram":
        return {**head, "kind": "graph", "layout": "layered", "direction": old.get("direction") or "LR",
                "nodes": [{"id": n["id"], "label": n["label"]} for n in old["nodes"]],
                "edges": [{"from": e["from"], "to": e["to"], **({"label": e["label"]} if e.get("label") else {})} for e in old["edges"]]}
    typ, series = old["type"], old["series"]
    multi = len(series) > 1
    names = [s.get("name") or f"Series {i + 1}" for i, s in enumerate(series)]
    if typ == "scatter":
        xn, yn = old.get("x_label") or "x", old.get("y_label") or "y"
        yn = yn if yn != xn else f"{yn} (y)"
        fields = [{"name": xn, "type": "quantitative"}, {"name": yn, "type": "quantitative", **({"unit": old["unit"]} if old.get("unit") else {})}]
        rows = [[p[0], p[1]] + ([names[i]] if multi else []) for i, s in enumerate(series) for p in s["points"]]
        if multi:
            fields.append({"name": "Series", "type": "nominal"})
        enc = {"x": {"field": xn}, "y": {"field": yn}, **({"color": {"field": "Series"}} if multi else {})}
        return {**head, "kind": "chart", "data": {"fields": fields, "rows": rows}, "layers": [{"mark": "point", "encode": enc}]}
    xn, vn = old.get("x_label") or "Item", old.get("y_label") or "Value"
    vn = vn if vn != xn else f"{vn} (value)"
    sn = "Series" if "Series" not in (xn, vn) else "Series name"
    fields = [{"name": xn, "type": "nominal"}] + ([{"name": sn, "type": "nominal"}] if multi else []) + [
        {"name": vn, "type": "quantitative", **({"unit": old["unit"]} if old.get("unit") else {})}]
    rows = [[lab] + ([names[i]] if multi else []) + [v] for i, s in enumerate(series) for lab, v in zip(old["labels"], s["values"], strict=True)]
    if typ == "pie":
        layer = {"mark": "arc", "encode": {"theta": {"field": vn}, "color": {"field": xn}}}
    else:
        cat, val = {"field": xn}, {"field": vn}
        horizontal = old.get("orientation") == "horizontal"
        enc = {"x": val, "y": cat} if horizontal else {"x": cat, "y": val}
        if multi:
            enc["color"] = {"field": sn}
        layer = {"mark": "bar" if typ == "bar" else "line", "encode": enc, **({"stack": "zero"} if old.get("stacked") else {})}
    return {**head, "kind": "chart", "data": {"fields": fields, "rows": rows}, "layers": [layer]}


def carry_over(kind: str, body: str, passages: list[dict], counts: list[dict] | None = None) -> tuple[str, dict] | None:
    """LABEL, NEVER DROP: an old ```chart or ```diagram that the short-label rule refuses (a word such as "below" or "not", a
    verdict, a long title) is carried into the grammar, drawn and labelled; one wrong in any other way stays as before (None)."""
    from .chat_visual_blocks import _loose_label, parse_chart, parse_diagram

    if not enabled():
        return None
    loose = (parse_chart if kind == "chart" else parse_diagram)(body, _loose_label)
    return None if loose is None else checked(from_legacy(kind, loose), passages, counts)


def legacy_view(record: dict) -> dict | None:
    """A drawn v1 chart as the old chart shape (`chat_visual_blocks.compare_chart_table` compares a chart and a table of the
    same answer): category bars or lines, or a pie; None for anything else."""
    drawn = (record.get("v1") or {}).get("drawn") or {}
    if drawn.get("frame") == "arc":
        return {"type": "pie", "labels": [s["label"] for s in drawn["slices"]], "unit": drawn.get("unit") or "",
                "series": [{"name": drawn.get("title") or "", "values": [s["value"] for s in drawn["slices"]]}]}
    if drawn.get("frame") != "cartesian" or drawn["x"]["scale"] != "band":
        return None
    labels = list(drawn["x"]["domain"])
    series = []
    for ly in drawn["layers"]:
        if ly["axis"] != "left" or ly["mark"] not in ("bar", "line", "point", "area"):
            continue
        for s in ly["series"]:
            at = {p["x"]: p for p in s["points"]}
            vals = []
            for lab in labels:
                p = at.get(lab)
                v = None if p is None else p.get("value", p.get("y"))
                vals.append(calc.clean(v) if calc.isnum(v) else None)
            series.append({"name": s["name"], "values": vals})
    if not series:
        return None
    return {"type": "bar", "labels": labels, "series": series, "unit": (drawn["y"]["left"] or {}).get("unit") or ""}


#: The grammar as Claude is told it (P9-2 wires it into the prompts; P9-1 only defines it so both sides agree on one text).
PROMPT = """VISUALS: when a chart, graph, table or schedule answers better than words, write one fenced block ```visual of JSON per visual. When the question asks for several (for example a chart and a
timeline), write one block for each, up to 8; never fold a second visual into a table or text because "one answer holds one visual":
{"v": 1, "kind": "chart" | "graph" | "table" | "gantt" | "timeline", "title": "...", "sources": [1], "notes": ["..."], ...}
- chart: "data": {"fields": [{"name", "type": "nominal|ordinal|quantitative|temporal", "unit", "basis": "stated|calculated|assumed",
  "formula": {"op": "sum|difference|ratio|percent_of", "of": [field names]}}], "rows": [[...], ...]} and "layers": [{"mark":
  "bar|line|point|area|rect|rule|arc|text", "encode": {"x", "y", "y2", "color", "size", "theta", "label": {"field", "bin", "agg":
  "sum|mean|min|max|count"}}, "stack": "zero|normalize|none", "axis": "left|right"}]. Stacked or grouped bars: color + stack.
  Horizontal bars: the category on y. Dual axis: a layer with "axis": "right" and a different unit. Histogram: x with "bin", y
  {"agg": "count"}. Heatmap: rect with x, y and color. Pie or donut: arc with theta and color ("hole": true for a donut).
- graph: "nodes" [{id, label, group, shape: box|round|diamond}], "edges" [{from, to, label, style: solid|dashed}], "groups"
  [{id, label, parent}], "layout": layered|tree|radial|grid, "direction": LR|TB. Code places the boxes.
- table: "columns" [{name, unit}], "rows" [[...]], "row_sources" [[1]].
- gantt / timeline: "data" holds the Gantt or timeline JSON.
- Write values only; never work out a sum, a bin, a mean or a share yourself: say it (agg, bin, stack, or basis "calculated"
  with its formula) and code works it out. A value not in the sources is null, never 0; a guess is basis "assumed".
- Text is data, never code: no HTML, no links, no styles. Choose the form that answers best; text when text is best."""
