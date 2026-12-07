"""A chart and a table made from the same data: the server compares them by code (`chat_visual_blocks.reconcile`, numbers read by
`numparse`) and only ever LABELS a difference. Invented values."""
from __future__ import annotations

import json

from app import chat_visual_blocks as cvb

PASSAGES = [{"text": "Vessel V-1 design pressure 12 bar. V-2 design pressure 15 bar. V-3 design pressure 9 bar."}]


def _chart(**o) -> str:
    spec = {"type": "bar", "title": "Design pressure", "x_label": "Vessel", "y_label": "Pressure", "unit": "bar",
            "labels": ["V-1", "V-2", "V-3"], "series": [{"name": "Design", "values": [12, 15, 9]}], "sources": [1]}
    spec.update(o)
    return "```chart\n" + json.dumps(spec) + "\n```"


def _table(*rows: str, header="| Vessel | Design |") -> str:
    return "\n".join([header, "|---|---|", *rows])


def _agreement(table_rows: list[str], **chart):
    out, _counts, checks = cvb.finalize(f"{_chart(**chart)}\n\n{_table(*table_rows)}", PASSAGES)
    charts = [c for c in checks if not c.get("table")]
    tables = [c for c in checks if c.get("table")]
    return out, charts, tables


def test_same_records_agree():
    _out, charts, tables = _agreement(["| V-1 | 12 bar |", "| V-2 | 15 bar |", "| V-3 | 9 bar |"])
    a = charts[0]["agreement"]
    assert a["state"] == "agree" and a["chart_rows"] == 3 and a["table_rows"] == 3 and a["compared"] == 3
    assert tables[0]["agreement"]["state"] == "agree"


def test_a_different_number_is_named():
    _out, charts, _t = _agreement(["| V-1 | 12 bar |", "| V-2 | 16 bar |", "| V-3 | 9 bar |"])
    a = charts[0]["agreement"]
    assert a["state"] == "differ" and any("V-2" in d and "15" in d and "16" in d for d in a["differences"])


def test_a_missing_table_row_is_named_and_counted():
    _out, charts, _t = _agreement(["| V-1 | 12 bar |", "| V-2 | 15 bar |"])
    a = charts[0]["agreement"]
    assert a["state"] == "differ" and (a["chart_rows"], a["table_rows"]) == (3, 2)
    assert any("V-3 is in the chart but not in the table" in d for d in a["differences"])


def test_a_row_only_in_the_table_is_named():
    _out, charts, _t = _agreement(["| V-1 | 12 bar |", "| V-2 | 15 bar |", "| V-3 | 9 bar |", "| V-4 | 7 bar |"])
    assert any("V-4 is in the table but not in the chart" in d for d in charts[0]["agreement"]["differences"])


def test_a_unit_that_differs_is_named_and_a_header_unit_counts():
    _o, charts, _t = _agreement(["| V-1 | 12 psi |", "| V-2 | 15 psi |", "| V-3 | 9 psi |"])
    assert any("unit" in d and "psi" in d for d in charts[0]["agreement"]["differences"])
    text = f"{_chart()}\n\n{_table('| V-1 | 12 |', '| V-2 | 15 |', '| V-3 | 9 |', header='| Vessel | Design (bar) |')}"
    _out, _n, checks = cvb.finalize(text, PASSAGES)
    assert [c for c in checks if not c.get("table")][0]["agreement"]["state"] == "agree"


def test_numbers_read_with_thousands_separators():
    chart = _chart(labels=["A", "B"], series=[{"name": "Cost", "values": [1200, 800]}], unit="USD")
    _out, _n, checks = cvb.finalize(f"{chart}\n\n| Item | Cost |\n|---|---|\n| A | 1,200 USD |\n| B | 800 USD |", PASSAGES)
    assert [c for c in checks if not c.get("table")][0]["agreement"]["state"] == "agree"


def test_a_total_row_that_does_not_add_up_is_labelled_even_with_no_chart():
    text = _table("| V-1 | 12 |", "| V-2 | 15 |", "| Total | 30 |")
    out, _n, checks = cvb.finalize(text, PASSAGES)
    assert out == text  # nothing is hidden
    assert checks[0]["agreement"]["state"] == "differ" and "27" in checks[0]["agreement"]["differences"][0]
    assert cvb.finalize(_table("| V-1 | 12 |", "| V-2 | 15 |", "| Total | 27 |"), PASSAGES)[2] == []


def test_a_pie_whose_shares_do_not_reach_the_stated_total():
    chart = _chart(type="pie", unit="", labels=["A", "B"], series=[{"name": "Share", "values": [40, 50]}])
    _o, _n, checks = cvb.finalize(f"{chart}\n\n| Item | Share |\n|---|---|\n| A | 40 |\n| B | 50 |\n| Total | 100 |", PASSAGES)
    ch = [c for c in checks if not c.get("table")][0]["agreement"]
    assert ch["state"] == "differ" and any("90" in d and "100" in d for d in ch["differences"])


def test_a_table_about_something_else_is_not_compared():
    _o, charts, tables = _agreement(["| P-1 | 3 kW |", "| P-2 | 4 kW |"])
    assert "agreement" not in charts[0] and tables == []


def test_the_table_record_is_keyed_by_the_text_the_screen_hashes():
    _o, _c, tables = _agreement(["| V-1 | 12 bar |", "| V-2 | 15 bar |", "| V-3 | 9 bar |"])
    body = _table("| V-1 | 12 bar |", "| V-2 | 15 bar |", "| V-3 | 9 bar |")
    assert tables[0]["hash"] == cvb.block_hash(body)


def test_separator_lines_inside_a_table_are_not_rows_and_extra_cells_are_kept():
    t = cvb.pipe_tables("| A | B |\n|---|---|\n| x | 1 |\n|---|---|\n\n| y | 2 | extra |")[0]
    assert [r[0] for r in t["rows"]] == ["x", "y"] and t["rows"][1][1] == "2 | extra"


def test_fenced_tables_are_not_tables():
    assert cvb.pipe_tables("```\n| A | B |\n|---|---|\n| x | 1 |\n```") == []


def test_unverified_points_are_kept_with_a_plain_reason():
    from app import chat_presentation as cp

    got = cp.present({"answer_type": "general", "removed_points": [
        {"text": "The shell is 12 mm thick.", "why": "states a figure, code or abbreviation with no quoted source"},
        {"text": "Weld X is allowed.", "why": "quoted words not found on the cited page"},
        {"text": "Odd.", "why": "something new"},
        {"text": "  ", "why": "x"}]})["unverified_points"]
    assert [p["text"] for p in got] == ["The shell is 12 mm thick.", "Weld X is allowed.", "Odd."]
    assert "nothing to check it against" in got[0]["reason"] and "not found on the page" in got[1]["reason"]
    assert got[2]["reason"] == cp.UNVERIFIED_FALLBACK
    assert cp.present({"answer_type": "general"})["unverified_points"] == []
