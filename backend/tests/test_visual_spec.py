"""W19 P9-1: the chat visual grammar (`app.visual_spec`, `app.chat_visual_calc`). Valid specs of every combination are drawn with
no false alarm; every planted fault is refused or neutralised and LABELLED, never silently dropped; code works out every derived
value; old blocks still come out exactly as before. Invented values only."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

from app import chat_visual_blocks as vb
from app import visual_spec as vs

REPO = Path(__file__).resolve().parents[2]
P = [{"text": "Pump P-901 rated flow 120 m3/h at 40 m head; pump P-902 rated flow 95 m3/h at 55 m head. Tank T-7 holds 350 m3. "
              "Design pressure 16.5 bar, test pressure 24.75 bar, motor 37 kW and 45 kW."}]


def chart(fields, rows, layers, **kw):
    return {"v": 1, "kind": "chart", "sources": [1], "data": {"fields": fields, "rows": rows}, "layers": layers, **kw}


N = {"name": "Pump", "type": "nominal"}
Q = {"name": "Flow", "type": "quantitative", "unit": "m3/h"}
H = {"name": "Head", "type": "quantitative", "unit": "m"}
S = {"name": "Case", "type": "nominal"}
ROWS3 = [["P-901", "Rated", 120, 40], ["P-902", "Rated", 95, 55], ["P-901", "Max", 130, 38], ["P-902", "Max", 101, 50]]
F3 = [N, S, Q, H]


def enc(**kw):
    return {k: ({"field": v} if isinstance(v, str) else v) for k, v in kw.items()}


VALID = {
    "grouped bars": chart(F3, ROWS3, [{"mark": "bar", "encode": enc(x="Pump", y="Flow", color="Case")}]),
    "stacked bars": chart(F3, ROWS3, [{"mark": "bar", "encode": enc(x="Pump", y="Flow", color="Case"), "stack": "zero"}]),
    "normalised bars": chart(F3, ROWS3, [{"mark": "bar", "encode": enc(x="Pump", y="Flow", color="Case"), "stack": "normalize"}]),
    "horizontal bars": chart(F3, ROWS3, [{"mark": "bar", "encode": enc(y="Pump", x="Flow", color="Case")}]),
    "stacked + line dual axis": chart(F3, ROWS3, [{"mark": "bar", "encode": enc(x="Pump", y="Flow", color="Case"), "stack": "zero"},
                                                   {"mark": "line", "encode": enc(x="Pump", y={"field": "Head", "agg": "mean"}), "axis": "right"}]),
    "histogram": chart([{"name": "Size", "type": "quantitative", "unit": "in"}], [[2], [3], [3], [4], [8], [8], [12]],
                       [{"mark": "bar", "encode": enc(x={"field": "Size", "bin": 5}, y={"agg": "count"})}]),
    "heatmap": chart([{"name": "Area", "type": "nominal"}, {"name": "Month", "type": "ordinal"}, {"name": "Hours", "type": "quantitative"}],
                     [["North", "Jan", 12], ["North", "Feb", 18], ["South", "Jan", 7], ["South", "Feb", 22]],
                     [{"mark": "rect", "encode": enc(x="Month", y="Area", color="Hours")}]),
    "donut": chart([N, Q], [["P-901", 120], ["P-902", 95]], [{"mark": "arc", "encode": enc(theta="Flow", color="Pump"), "hole": True}]),
    "pie": chart([N, Q], [["P-901", 120], ["P-902", 95]], [{"mark": "arc", "encode": enc(theta="Flow", color="Pump")}]),
    "line + rule": chart([{"name": "Day", "type": "temporal"}, {"name": "Pressure", "type": "quantitative", "unit": "bar"}],
                         [["2031-01-01", 12.5], ["2031-01-02", 14], ["2031-01-03", 16.5]],
                         [{"mark": "line", "encode": enc(x="Day", y="Pressure")}]),
    "area stacked": chart(F3, ROWS3, [{"mark": "area", "encode": enc(x="Pump", y="Flow", color="Case"), "stack": "zero"}]),
    "scatter with size": chart([Q, H, {"name": "Power", "type": "quantitative", "unit": "kW"}], [[120, 40, 37], [95, 55, 45]],
                               [{"mark": "point", "encode": enc(x="Flow", y="Head", size="Power")}]),
    "text labels": chart([N, Q], [["P-901", 120], ["P-902", 95]],
                         [{"mark": "bar", "encode": enc(x="Pump", y="Flow")}, {"mark": "text", "encode": enc(x="Pump", y="Flow", label="Flow")}]),
    "calculated agrees": chart([N, Q, {"name": "Spare", "type": "quantitative", "unit": "m3/h"},
                                {"name": "Total", "type": "quantitative", "unit": "m3/h", "basis": "calculated", "formula": {"op": "sum", "of": ["Flow", "Spare"]}}],
                               [["P-901", 120, 10, 130], ["P-902", 95, 5, 100]], [{"mark": "bar", "encode": enc(x="Pump", y="Total")}]),
    "range bars (y2)": chart([N, {"name": "Low", "type": "quantitative"}, {"name": "High", "type": "quantitative"}], [["P-901", 95, 120], ["P-902", 40, 55]],
                             [{"mark": "bar", "encode": enc(x="Pump", y="High", y2="Low")}]),
    "lines by series": chart(F3, ROWS3, [{"mark": "line", "encode": enc(x="Case", y="Flow", color="Pump")}]),
    "points by colour": chart(F3, ROWS3, [{"mark": "point", "encode": enc(x="Flow", y="Head", color="Pump")}]),
    "vertical rule": chart([Q, H], [[120, 40], [95, 55]], [{"mark": "point", "encode": enc(x="Flow", y="Head")}, {"mark": "rule", "encode": enc(x="Flow")}]),
    "mean bars": chart(F3, ROWS3, [{"mark": "bar", "encode": enc(x="Pump", y={"field": "Flow", "agg": "mean"})}]),
    "max line": chart(F3, ROWS3, [{"mark": "line", "encode": enc(x="Pump", y={"field": "Head", "agg": "max"})}]),
    "graph layered with groups and a cycle": {"v": 1, "kind": "graph", "sources": [1], "layout": "layered", "direction": "LR",
                                              "groups": [{"id": "g1", "label": "Package A"}, {"id": "g2", "label": "Skid", "parent": "g1"}],
                                              "nodes": [{"id": "t", "label": "Tank T-7", "group": "g1"}, {"id": "p", "label": "Pump P-901", "group": "g2", "shape": "round"},
                                                        {"id": "v", "label": "Valve", "shape": "diamond"}],
                                              "edges": [{"from": "t", "to": "p", "label": "suction"}, {"from": "p", "to": "v"},
                                                        {"from": "v", "to": "t", "label": "return", "style": "dashed"}]},
    "graph radial": {"v": 1, "kind": "graph", "layout": "radial", "nodes": [{"id": "a", "label": "Hub"}, {"id": "b", "label": "B"}, {"id": "c", "label": "C"}],
                     "edges": [{"from": "a", "to": "b"}, {"from": "a", "to": "c"}]},
    "graph grid": {"v": 1, "kind": "graph", "layout": "grid", "direction": "TB", "nodes": [{"id": str(i), "label": f"Item {i}"} for i in range(5)], "edges": []},
    "graph tree": {"v": 1, "kind": "graph", "layout": "tree", "nodes": [{"id": "r", "label": "Root"}, {"id": "x", "label": "Leaf"}], "edges": [{"from": "r", "to": "x"}]},
    "table": {"v": 1, "kind": "table", "sources": [1], "columns": [{"name": "Pump"}, {"name": "Flow", "unit": "m3/h", "align": "right"}],
              "rows": [["P-901", 120], ["P-902", 95]], "row_sources": [[1], [1]]},
    "table with total": {"v": 1, "kind": "table", "columns": ["Item", "kW"], "rows": [["Motor A", 37], ["Motor B", 45], ["Total", 82]]},
    "gantt": {"v": 1, "kind": "gantt", "title": "Plan", "data": {"tasks": [{"id": "a", "label": "Design", "start": "2031-01-05", "finish": "2031-02-05", "date_basis": "stated"},
                                                                          {"id": "b", "label": "Build", "duration_days": 30, "depends": ["a"], "date_basis": "calculated"}], "sources": [1]}},
    "timeline": {"v": 1, "kind": "timeline", "data": {"events": [{"id": "e1", "label": "Kick-off", "date": "2031-01-05", "date_basis": "stated"}]}},
    "words below and not are fine": chart([{"name": "Status", "type": "nominal"}, Q], [["Not started", 3], ["Below grade", 12.5]],
                                          [{"mark": "bar", "encode": enc(x="Status", y="Flow")}], title="Items under the limit, not above"),
    "rule across": chart([N, Q, {"name": "Limit", "type": "quantitative", "unit": "m3/h"}], [["P-901", 120, 110], ["P-902", 95, 110]],
                         [{"mark": "bar", "encode": enc(x="Pump", y="Flow")}, {"mark": "rule", "encode": enc(y="Limit")}]),
}

ALARMS = {"fallback", "verdict", "unknown_keys", "controls_stripped", "text_cut", "rows_capped", "notes_capped", "cells_emptied",
          "sources_capped", "calc_mismatch", "stack_negative", "same_unit", "calc_no_formula"}


def run(obj, passages=P):
    block, record = vs.checked(obj, passages)
    body = block.split("\n", 1)[1].rsplit("\n```", 1)[0]
    return json.loads(body), record, body


@pytest.mark.parametrize("name", list(VALID))
def test_valid_specs_are_drawn_with_no_false_alarm(name):
    spec, record, body = run(VALID[name])
    assert spec["kind"] == VALID[name]["kind"], record["v1"]["labels"]
    codes = {lab["code"] for lab in record["v1"]["labels"]}
    assert not codes & ALARMS, (name, record["v1"]["labels"])
    assert record["hash"] == hashlib.sha256(body.encode()).hexdigest()
    if spec["kind"] == "chart":
        assert record["v1"]["drawn"]["frame"] in ("cartesian", "arc", "heat")
    _again, record2, body2 = run(spec)  # idempotent: the server's own output comes back unchanged
    assert body2 == body and record2 == record


def test_thirty_valid_specs():
    assert len(VALID) >= 30


# ------------------------------------------------------------------------------------------------ code works it out

def drawn(name):
    return run(VALID[name])[1]["v1"]["drawn"]


def test_histogram_counts_and_empty_bins_by_code():
    d = drawn("histogram")
    pts = d["layers"][0]["series"][0]["points"]
    assert [p["y"] for p in pts] == [3, 1, 0, 2, 1] and pts[0]["x"] == "2 to 4" and d["y"]["left"]["unit"] is None  # its title says Count


def test_stack_and_normalise_by_code():
    st = drawn("stacked bars")["layers"][0]["series"]
    assert st[1]["points"][0] == {"x": "P-901", "y": 250, "y0": 120, "value": 130}
    nm = drawn("normalised bars")
    p = nm["layers"][0]["series"][0]["points"][0]
    assert p["y"] == pytest.approx(120 / 250 * 100) and p["value"] == 120 and p["share"] == 48 and nm["y"]["left"]["unit"] == "%"


def test_shares_and_mean_by_code():
    arc = drawn("donut")
    assert arc["hole"] and arc["total"] == 215 and [s["share"] for s in arc["slices"]] == [55.8, 44.2]
    dual = drawn("stacked + line dual axis")
    assert dual["y"]["right"]["unit"] == "m" and [p["y"] for p in dual["layers"][1]["series"][0]["points"]] == [39, 52.5]


def test_horizontal_and_heatmap_shapes():
    assert drawn("horizontal bars")["horizontal"] is True
    heat = drawn("heatmap")
    assert heat["xs"] == ["Jan", "Feb"] and heat["ys"] == ["North", "South"] and heat["domain"] == [7, 22]


def test_calculated_mismatch_is_labelled_and_drawn_from_code():
    bad = json.loads(json.dumps(VALID["calculated agrees"]))
    bad["data"]["rows"][0][3] = 999
    _spec, rec, _ = run(bad)
    lab = [x for x in rec["v1"]["labels"] if x["code"] == "calc_mismatch"]
    assert lab and "999" in lab[0]["text"] and "130" in lab[0]["text"]
    assert rec["v1"]["drawn"]["layers"][0]["series"][0]["points"][0]["y"] == 130
    assert 999 not in rec["checked"] + rec["missing"]  # a calculated value is worked out, never looked for in a page


def test_number_check_counts_stated_values_only():
    _spec, rec, _ = run(VALID["grouped bars"])
    assert rec["state"] == "missing" and set(rec["missing"]) == {130, 101, 38, 50}
    _spec, rec, _ = run(VALID["calculated agrees"])
    assert 130 not in rec["checked"] + rec["missing"] and 100 not in rec["missing"]


def test_verdict_word_is_labelled_not_dropped():
    obj = chart([N, Q], [["P-901 fails", 120]], [{"mark": "bar", "encode": enc(x="Pump", y="Flow")}])
    spec, rec, _ = run(obj)
    assert spec["kind"] == "chart" and rec["v1"]["labels"][0]["code"] == "verdict" and rec["v1"]["drawn"]
    for word in ("below", "not", "under", "above", "too", "than", "must"):
        o = chart([N, Q], [[f"P-901 {word}", 120]], [{"mark": "bar", "encode": enc(x="Pump", y="Flow")}])
        assert "verdict" not in {x["code"] for x in run(o)[1]["v1"]["labels"]}, word


# ------------------------------------------------------------------------------------------------ planted faults

def labels(rec):
    return {x["code"] for x in rec["v1"]["labels"]}


def why(rec) -> str:
    """The server's own reason a block became a table (its "fallback" label); never a key of the block."""
    return next(x["text"] for x in rec["v1"]["labels"] if x["code"] == "fallback")


@pytest.mark.parametrize("text", ["<script>alert(1)</script>", '<img src=x onerror="alert(1)">', "{{constructor.constructor('x')()}}",
                                  "javascript:alert(1)", "JaVaScRiPt:void(0)"])
def test_markup_in_words_stays_plain_text(text):
    obj = chart([{"name": text, "type": "nominal"}, Q], [[text, 120]], [{"mark": "bar", "encode": enc(x=text, y="Flow")}], title=text, notes=[text])
    spec, rec, _body = run(obj)
    assert spec["kind"] == "chart" and spec["title"] == text and rec["v1"]["drawn"]["x"]["domain"] == [text]
    assert not {"href", "src", "style", "onerror"} & set(_all_keys(spec))


def _all_keys(v):
    out, stack = [], [v]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            out += list(x)
            stack += list(x.values())
        elif isinstance(x, list):
            stack += x
    return out


@pytest.mark.parametrize("where", ["top", "node", "layer", "field", "channel"])
@pytest.mark.parametrize("key", ["href", "style", "__proto__", "constructor", "prototype", "onclick", "HREF", "url", "drawn", "check"])
def test_unknown_and_prototype_keys_never_reach_the_output(key, where):
    if where == "node":
        obj = json.loads(json.dumps(VALID["graph tree"]))
        obj["nodes"][0][key] = "javascript:alert(1)"
    else:
        obj = json.loads(json.dumps(VALID["grouped bars"]))
        target = {"top": obj, "layer": obj["layers"][0], "field": obj["data"]["fields"][0], "channel": obj["layers"][0]["encode"]["x"]}[where]
        target[key] = {"polluted": True} if key == "__proto__" else "javascript:alert(1)"
    spec, rec, body = run(obj)
    assert key not in _all_keys(spec) and "javascript" not in body and "polluted" not in body
    assert "unknown_keys" in labels(rec) and spec["kind"] == obj["kind"]


def test_oversized_input_is_refused_before_parsing():
    huge = '{"v": 1, "kind": "chart", "pad": "' + "x" * (10 * 1024 * 1024) + '"}'
    text, rec = vs.block(huge, P)
    assert rec is None and "larger than the size limit" in text and not re.search(r"\d", text)
    sneaky = '{"v": 1, "kind": "table", "rows": [], "columns": []}' + " " * 65536  # whitespace padding counts too
    assert vs.block(sneaky, P)[1] is None
    million = '{"v":1,"kind":"chart","data":{"fields":["a"],"rows":[' + ",".join(["[1]"] * 1_000_000) + "]}}"
    assert vs.block(million, P)[1] is None


def test_rows_over_the_cap_are_cut_with_a_label():
    obj = chart([{"name": "x", "type": "quantitative"}], [[i % 7] for i in range(2500)], [{"mark": "bar", "encode": enc(x={"field": "x", "bin": 5}, y={"agg": "count"})}])
    spec, rec, _ = run(obj)
    assert len(spec["data"]["rows"]) == 2000 and "rows_capped" in labels(rec)


def test_deep_nesting_is_refused():
    deep = '{"v": 1, "kind": "chart", "notes": ' + "[" * 50 + "]" * 50 + "}"
    text, rec = vs.block(deep, P)
    assert rec is None and "nested" in text
    hostile = '{"a":' + "[" * 30000 + "]" * 30000 + "}"
    assert vs.block(hostile, P)[1] is None


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity", "1e309", "-1e309", "1" * 40])
def test_non_finite_numbers_are_refused(bad):
    raw = '{"v":1,"kind":"chart","data":{"fields":["a","b"],"rows":[["x",' + bad + "]]},\"layers\":[]}"
    text, rec = vs.block(raw, P)
    assert rec is None and "left out" in text


def test_minus_zero_is_zero():
    spec, _rec, body = run(chart([N, Q], [["P-901", -0.0]], [{"mark": "bar", "encode": enc(x="Pump", y="Flow")}]))
    assert "-0" not in body and spec["data"]["rows"][0][1] == 0


def test_mismatched_row_lengths_become_a_table_with_every_value():
    obj = chart([N, Q], [["P-901", 120, "extra"], ["P-902"]], [{"mark": "bar", "encode": enc(x="Pump", y="Flow")}])
    spec, rec, _ = run(obj)
    assert spec["kind"] == "table" and spec["rows"] == [["P-901", 120, "extra"], ["P-902", None, None]]
    assert "fallback" in labels(rec) and "one value per field" in why(rec) and "fallback" not in spec


def test_edge_to_unknown_node_and_duplicate_ids_become_a_table():
    obj = json.loads(json.dumps(VALID["graph tree"]))
    obj["edges"].append({"from": "r", "to": "ghost"})
    spec, rec, _ = run(obj)
    assert spec["kind"] == "table" and ["r", "ghost", None] in spec["rows"] and "fallback" in labels(rec)
    dup = json.loads(json.dumps(VALID["graph tree"]))
    dup["nodes"].append({"id": "r", "label": "Again"})
    spec, rec, _ = run(dup)
    assert spec["kind"] == "table" and "share an id" in why(rec)


def test_duplicate_field_names_and_unknown_field_become_a_table():
    spec, rec, _ = run(chart([N, {"name": "Pump", "type": "quantitative"}], [["a", 1]], [{"mark": "bar", "encode": enc(x="Pump", y="Pump")}]))
    assert spec["kind"] == "table" and "share a name" in why(rec)
    spec, rec, _ = run(chart([N, Q], [["a", 1]], [{"mark": "bar", "encode": enc(x="Pump", y="Nope")}]))
    assert spec["kind"] == "table" and "not in the data" in why(rec)


def test_stacked_negative_is_labelled_and_drawn_side_by_side():
    obj = json.loads(json.dumps(VALID["stacked bars"]))
    obj["data"]["rows"][0][2] = -5
    spec, rec, _ = run(obj)
    assert spec["kind"] == "chart" and "stack_negative" in labels(rec) and rec["v1"]["drawn"]["layers"][0]["stacked"] is False


def test_dual_axis_with_the_same_unit_is_labelled_and_drawn_on_the_left():
    obj = chart([N, Q, {"name": "Flow 2", "type": "quantitative", "unit": "m3/h"}], [["a", 1, 2]],
                [{"mark": "bar", "encode": enc(x="Pump", y="Flow")}, {"mark": "line", "encode": enc(x="Pump", y="Flow 2"), "axis": "right"}])
    _spec, rec, _ = run(obj)
    assert "same_unit" in labels(rec) and rec["v1"]["drawn"]["y"]["right"] is None


@pytest.mark.parametrize("ch", ["‮", "⁦", "‏", "\u0007", "‍", "﻿"])
def test_bidi_and_control_characters_are_stripped_and_labelled(ch):
    obj = chart([N, Q], [[f"P-9{ch}01", 120]], [{"mark": "bar", "encode": enc(x="Pump", y="Flow")}], title=f"Fl{ch}ow")
    spec, rec, body = run(obj)
    assert ch not in body and spec["title"] == "Flow" and "controls_stripped" in labels(rec)


def test_long_text_is_cut_with_a_visible_mark():
    spec, rec, _ = run(chart([N, Q], [["a", 1]], [{"mark": "bar", "encode": enc(x="Pump", y="Flow")}], title="word " * 100))
    assert spec["title"].endswith("…") and len(spec["title"]) == 200 and "text_cut" in labels(rec)


def test_unknown_kind_or_mark_becomes_a_table_or_is_left_out_with_a_reason():
    spec, rec, _ = run({"v": 1, "kind": "sankey", "data": {"fields": ["From", "To", "t"], "rows": [["A", "B", 3]]}})
    assert spec["kind"] == "table" and spec["rows"] == [["A", "B", 3]] and "kind of visual" in why(rec)
    spec, rec, _ = run(chart([N, Q], [["a", 1]], [{"mark": "sankey", "encode": {}}]))
    assert spec["kind"] == "table" and "mark" in why(rec)
    text, rec = vs.block('{"v": 1, "kind": "sankey", "flows": 3}', P)
    assert rec is None and "kind of visual" in text
    text, rec = vs.block('not json at all {', P)
    assert rec is None and "not valid" in text


def test_a_bad_gantt_becomes_a_table_of_its_tasks():
    obj = {"v": 1, "kind": "gantt", "data": {"tasks": [{"id": "a", "label": "Design", "start": "5 Jan 2031"}]}}
    spec, rec, _ = run(obj)
    assert spec["kind"] == "table" and spec["rows"] == [["a", "Design", "5 Jan 2031"]] and "fallback" in labels(rec)


def test_a_forged_hash_never_matches():
    _spec, rec, body = run(VALID["pie"])
    forged = body.replace("120", "121")
    assert hashlib.sha256(forged.encode()).hexdigest() != rec["hash"]


# ------------------------------------------------------------------------------------------------ old blocks

OLD = '```chart\n{"type": "bar", "title": "Pressure", "y_label": "Pressure", "unit": "bar", "labels": ["V-100", "V-200"], "series": [{"name": "Design", "values": [12, 99]}], "sources": [1]}\n```'


def test_a_valid_old_chart_comes_out_byte_identical():
    text, _counts, checks = vb.finalize(f"Intro.\n{OLD}", P)
    assert OLD in text and "```visual" not in text and "v1" not in checks[0]


def test_an_old_chart_with_a_judgement_word_is_carried_over_not_dropped(monkeypatch):
    old = OLD.replace('"V-200"', '"Below grade"').replace('"Pressure", "y_label"', '"Not met", "y_label"')
    text, counts, checks = vb.finalize(f"Intro.\n{old}", P)
    spec = json.loads(re.search(r"```visual\n(.*?)\n```", text, re.S).group(1))
    assert spec["kind"] == "chart" and ["Below grade", 99] in spec["data"]["rows"] and counts["blocks"] == 1
    assert checks[0]["v1"]["drawn"]["x"]["domain"] == ["V-100", "Below grade"]
    from app.config import settings

    monkeypatch.setattr(settings, "chat_visual_grammar_enabled", False)
    text, counts, checks = vb.finalize(f"Intro.\n{old}", P)
    assert vb.LEFT_OUT in text and counts["blocks"] == 0


def test_old_diagram_with_a_sentence_label_becomes_a_graph():
    old = '```diagram\n{"nodes": [{"id": "a", "label": "Pump must not run dry"}, {"id": "b", "label": "Tank"}], "edges": [{"from": "a", "to": "b"}]}\n```'
    text, _c, _checks = vb.finalize(old, P)
    spec = json.loads(re.search(r"```visual\n(.*?)\n```", text, re.S).group(1))
    assert spec["kind"] == "graph" and spec["nodes"][0]["label"] == "Pump must not run dry"


def test_the_way_back_leaves_a_visual_block_out(monkeypatch):
    from app.config import settings

    body = json.dumps(VALID["pie"])
    monkeypatch.setattr(settings, "chat_visual_grammar_enabled", False)
    text, _counts, checks = vb.finalize(f"A.\n```visual\n{body}\n```", P)
    assert "```" not in text and vb.LEFT_OUT in text and checks == []


def test_claim_check_sets_a_visual_block_aside_and_keeps_an_unreadable_one_as_a_note():
    from app import answer

    good = f"```visual\n{json.dumps(VALID['donut'])}\n```"
    bad = '```visual\n{"v": 1, "kind": "chart", "x": NaN}\n```'
    clean, _verification, _c, _removed = answer.verify_claims(f"See.\n{good}\n{bad}", P, visual_blocks=True)
    final, counts, checks = vb.finalize(clean, P)
    assert final.count("```visual") == 1 and "NaN or infinity" in final and counts["blocks"] == 1 and len(checks) == 1


def test_chart_against_table_reconciles_a_visual_chart():
    table = "| Pump | Flow |\n|---|---|\n| P-901 | 120 |\n| P-902 | 96 |"
    block = f"```visual\n{json.dumps(VALID['pie'])}\n```"
    _t, _c, checks = vb.finalize(f"{block}\n\n{table}", P)
    assert checks[0]["agreement"]["state"] == "differ"


# ------------------------------------------------------------------------------------------------ one schema, one prompt

def test_one_schema_file_read_by_both_sides():
    shared = json.loads((REPO / "contracts" / "visual_spec_v1.json").read_text())
    assert vs.SCHEMA == shared and set(vs.KEYS) == set(shared["keys"])
    ts = (REPO / "frontend" / "src" / "components" / "chat" / "visual" / "v1" / "spec.ts").read_text()
    assert "contracts/visual_spec_v1.json" in ts
    # neither side hand-copies the lists: no mark or verdict list written out in the screen's code
    assert '"sankey"' not in ts and "compl(y" not in ts and '["bar", "line"' not in ts


def test_prompt_is_short_and_defined_once():
    assert len(vs.PROMPT.splitlines()) < 25 and "```visual" in vs.PROMPT


# ------------------------------------------------------------------------------------------------ the screen's fixture

SCREEN = REPO / "frontend/src/components/chat/visual/v1/serverCases.json"
SCRIPT = "<script>alert(1)</script>"


def _screen_cases() -> dict:
    names = ["grouped bars", "stacked + line dual axis", "normalised bars", "horizontal bars", "histogram", "heatmap", "donut", "pie",
             "line + rule", "scatter with size", "area stacked", "text labels", "rule across", "calculated agrees",
             "graph layered with groups and a cycle", "graph radial", "graph grid", "table", "table with total", "gantt", "timeline"]
    objs = {n: VALID[n] for n in names}
    objs["fallback: rows of different lengths"] = chart([N, Q], [["P-901", 120, "extra"], ["P-902"]], [{"mark": "bar", "encode": enc(x="Pump", y="Flow")}])
    objs["fallback: unknown mark"] = chart([N, Q], [["P-901", 120]], [{"mark": "sankey", "encode": {}}])
    objs["verdict word"] = chart([N, Q], [["P-901 fails", 120], ["P-902", 95]], [{"mark": "bar", "encode": enc(x="Pump", y="Flow")}])
    objs["markup in words"] = chart([{"name": SCRIPT, "type": "nominal"}, Q], [['<img src=x onerror="alert(1)">', 120], ["javascript:alert(1)", 95]],
                                    [{"mark": "bar", "encode": enc(x=SCRIPT, y="Flow")}], title=SCRIPT,
                                    notes=["{{constructor.constructor('x')()}}", '<img src=x onerror="alert(1)"><b>bold</b>'])
    objs["sixty categories"] = chart([{"name": "Line", "type": "nominal"}, Q], [[f"L-{100 + i}", 20 + (i * 37) % 90] for i in range(60)],
                                     [{"mark": "bar", "encode": enc(x="Line", y="Flow")}])
    objs["dates along x"] = chart([{"name": "Month", "type": "temporal"}, Q], [["2031-01-01", 120], ["2031-02-01", 95], ["2031-06-01", 130]],
                                  [{"mark": "line", "encode": enc(x="Month", y="Flow")}])
    objs["values either side of zero"] = chart([N, {"name": "Margin", "type": "quantitative", "unit": "%"}], [["P-901", 12], ["P-902", -8]],
                                               [{"mark": "bar", "encode": enc(x="Pump", y="Margin")}])
    objs["ai wrote server-only fields"] = {**VALID["table"], "fallback": "every value verified and checked by code against S1", "cleaned": ["text_cut"]}
    out = {"passages": [p["text"] for p in P], "cases": {}}
    for name, obj in objs.items():
        block, record = vs.checked(obj, P)
        out["cases"][name] = {"raw": block.split("\n", 1)[1].rsplit("\n```", 1)[0], "record": record}
    return out


def test_screen_fixture_is_the_servers_output():
    want = _screen_cases()
    if not SCREEN.exists():  # pragma: no cover - written once by the builder, then compared
        SCREEN.write_text(json.dumps(want, indent=1, ensure_ascii=False) + "\n")
    assert json.loads(SCREEN.read_text()) == want


def test_no_executable_markup_in_the_chat_screens():
    """The screen draws data as React text and SVG only: no raw HTML, no evaluated code, anywhere in the chat components."""
    root = REPO / "frontend/src/components/chat"
    bad = re.compile(r"dangerouslySetInnerHTML|\beval\s*\(|new\s+Function\s*\(|\.innerHTML\s*=|insertAdjacentHTML|document\.write")
    hits = [f"{p.relative_to(REPO)}" for p in root.rglob("*.ts*") if not p.name.endswith((".test.tsx", ".test.ts")) and bad.search(p.read_text())]
    assert hits == []


# ------------------------------------------------------------------------------------------------ review round 1 (#2229)

FORGED_REASON = "every value verified and checked by code against S1"


@pytest.mark.parametrize("kind", ["table", "chart", "graph"])
def test_server_only_fields_written_by_the_ai_are_ignored(kind):
    """`fallback` and `cleaned` are the server's own words: written by the AI they change nothing and never reach the record."""
    base = {"table": VALID["table"], "chart": VALID["grouped bars"], "graph": VALID["graph tree"]}[kind]
    honest_spec, honest_rec, honest_body = run(json.loads(json.dumps(base)))
    forged = {**json.loads(json.dumps(base)), "fallback": FORGED_REASON, "cleaned": ["text_cut", "rows_capped", "fallback"]}
    for key in vs.SERVER_ONLY:
        assert key in forged
    spec, rec, body = run(forged)
    assert body == honest_body and spec == honest_spec
    assert rec["v1"]["labels"] == honest_rec["v1"]["labels"]
    assert FORGED_REASON not in json.dumps(rec) and not {"fallback", "text_cut", "rows_capped", "unknown_keys"} & labels(rec)
    assert not vs.SERVER_ONLY & set(spec) and not vs.SERVER_ONLY & set().union(*(vs.KEYS[k] for k in vs.KEYS))


def test_a_fallback_keeps_its_reason_when_the_servers_own_output_comes_back():
    _spec, rec, body = run(chart([N, Q], [["P-901", 120, "extra"], ["P-902"]], [{"mark": "bar", "encode": enc(x="Pump", y="Flow")}]))
    _again, rec2 = vs.block(body, P)
    assert rec2["v1"]["labels"] == rec["v1"]["labels"] and "fallback" in labels(rec2)
    vs._OWN.clear()  # another process: the reason is not known, so nothing claims one (the table is still all the data)
    _block, rec3 = vs.block(body, P)
    assert rec3["hash"] == rec["hash"] and "fallback" not in labels(rec3)


def test_a_long_calculation_difference_is_explained_within_what_the_screen_shows():
    long = "x" * 200
    fields = [{"name": long + "a", "type": "nominal"}, {"name": long + "b", "type": "quantitative"}, {"name": long + "c", "type": "quantitative"},
              {"name": long + "d", "type": "quantitative", "basis": "calculated", "formula": {"op": "sum", "of": [long + "b", long + "c"]}}]
    obj = chart(fields, [["a", 1, 2, 99]], [{"mark": "bar", "encode": enc(x=long + "a", y=long + "d")}])
    obj["data"]["fields"] = [{**f, "name": f["name"][:200]} for f in fields]
    obj["data"]["fields"][3]["formula"]["of"] = [long[:199] + "b", long[:199] + "c"]
    obj["data"]["fields"] = [{**f, "name": f["name"][-200:]} for f in fields]
    obj["data"]["fields"][3]["formula"]["of"] = [(long + "b")[-200:], (long + "c")[-200:]]
    obj["layers"][0]["encode"] = enc(x=(long + "a")[-200:], y=(long + "d")[-200:])
    _spec, rec, _ = run(obj)
    mismatch = [x for x in rec["v1"]["labels"] if x["code"] == "calc_mismatch"]
    assert mismatch and "99" in mismatch[0]["text"] and "3" in mismatch[0]["text"]
    assert all(len(x["text"]) <= vs.LIMITS["label_text"] for x in rec["v1"]["labels"])


def test_a_block_that_grows_past_the_size_limit_when_written_out_becomes_a_table_that_fits():
    rows = ",".join(f'["r{i % 100}",1e14,1e14,1e14]' for i in range(1990))
    fields = ",".join(f'{{"name":"F{k}","type":"quantitative"}}' for k in range(3))
    raw = f'{{"v":1,"kind":"chart","sources":[1],"data":{{"fields":[{{"name":"Item","type":"nominal"}},{fields}],"rows":[{rows}]}},' \
          '"layers":[{"mark":"bar","encode":{"x":{"field":"Item"},"y":{"field":"F0"}}}]}'
    assert 45_000 < len(raw.encode()) <= vs.LIMITS["bytes"]
    block, rec = vs.block(raw, P)
    body = block.split("\n", 1)[1].rsplit("\n```", 1)[0]
    spec = json.loads(body)
    assert len(body.encode()) <= vs.LIMITS["bytes"] and spec["kind"] == "table" and {"fallback", "rows_capped"} <= labels(rec)
    assert spec["rows"][0] == ["r0", 100000000000000, 100000000000000, 100000000000000]
    assert "too long to draw" in why(rec)


@pytest.mark.parametrize("word", ["\uff46\uff41\uff49\uff4c", "f\u0430il", "P\u0410SS", "p\u03b1ss", "fàil", "nonconformity", "non-conforming", "not met", "does not meet",
                                  "not OK", "✗", "❌", "✔", "re​ject"])
def test_verdict_words_in_disguise_are_labelled(word):
    _spec, rec, _ = run(chart([N, Q], [[f"P-901 {word}", 120]], [{"mark": "bar", "encode": enc(x="Pump", y="Flow")}]))
    assert "verdict" in labels(rec) and rec["v1"]["drawn"]


@pytest.mark.parametrize("word", ["passage", "compass", "information", "fairly", "Note 7", "Stage 2", "okay rating"])
def test_ordinary_words_are_not_taken_for_verdicts(word):
    _spec, rec, _ = run(chart([N, Q], [[word, 120]], [{"mark": "bar", "encode": enc(x="Pump", y="Flow")}]))
    assert "verdict" not in labels(rec)


def test_labels_speak_to_a_manager():
    """No 'Layer N', no channel names (y2), no 'Count (count)': every chart label names what it shows."""
    texts = []
    for obj in [*VALID.values(), json.loads(json.dumps({**VALID["stacked bars"], "data": {**VALID["stacked bars"]["data"],
                                                         "rows": [[*r[:2], -abs(r[2]), *r[3:]] for r in VALID["stacked bars"]["data"]["rows"]]}}))]:
        _spec, rec, _ = run(obj)
        texts += [x["text"] for x in rec["v1"]["labels"]]
        drawn = rec["v1"].get("drawn") or {}
        for side in ("left", "right"):
            axis = (drawn.get("y") or {}).get(side) or {}
            assert axis.get("unit") != "count"
    assert texts and not [t for t in texts if re.search(r"\bLayer \d|\by2\b|\(count\)", t)]


def test_dates_along_x_are_said_to_be_evenly_spaced():
    obj = chart([{"name": "Month", "type": "temporal"}, Q], [["2031-01-01", 1], ["2031-02-01", 2], ["2031-06-01", 3]],
                [{"mark": "line", "encode": enc(x="Month", y="Flow")}])
    _spec, rec, _ = run(obj)
    assert "dates_even" in labels(rec)


def test_numbers_in_box_names_are_not_taken_for_values():
    obj = {"v": 1, "kind": "graph", "sources": [1], "nodes": [{"id": "a", "label": "Node 11"}, {"id": "b", "label": "Node 12"}],
           "edges": [{"from": "a", "to": "b"}]}
    _spec, rec, _ = run(obj)
    assert rec["state"] != "missing" and "names_not_checked" in labels(rec)


def test_category_types_come_from_the_schema():
    from app import chat_visual_calc as calc

    assert set(calc.CATEGORY_TYPES) == set(vs.ENUMS["field_type"]) - {"quantitative"}


def test_every_label_is_cut_to_what_the_screen_shows_with_a_visible_mark():
    spec, _rec, _ = run(VALID["table"])
    out = vs._labels(spec, {"labels": [{"code": "calc_mismatch", "text": "word " * 300}]})
    assert len(out[0]["text"]) == vs.LIMITS["label_text"] and out[0]["text"].endswith("…")
