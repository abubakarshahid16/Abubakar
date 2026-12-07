"""Review round 1 of #2202: fence parity with the screen, nothing-compared is never agree, no false differences, unverified points
counted and marked. Invented values."""
from __future__ import annotations

from app import chat_visual_blocks as cvb
from tests.test_chat_chart_table_agree import PASSAGES, _agreement, _chart, _table


def _agree(table_rows, header="| Vessel | Design |", **chart):
    _o, _n, checks = cvb.finalize(f"{_chart(**chart)}\n\n{_table(*table_rows, header=header)}", PASSAGES)
    return [c for c in checks if not c.get("table")][0].get("agreement")


def test_forged_agree_over_a_table_the_screen_shows_as_code():
    # the first table sits in a closed ```text fence: the screen shows it as code; the table the screen draws says 19 for V-2
    text = ("```text\n| Vessel | Design |\n|---|---|\n| V-1 | 12 bar |\n| V-2 | 15 bar |\n| V-3 | 9 bar |\n```\n"
            f"{_chart()}\n\n| Vessel | Design |\n|---|---|\n| V-1 | 12 bar |\n| V-2 | 19 bar |\n| V-3 | 9 bar |")
    _o, _n, checks = cvb.finalize(text, PASSAGES)
    a = [c for c in checks if not c.get("table")][0]["agreement"]
    assert a["state"] == "differ" and any("V-2" in d and "19" in d for d in a["differences"])


def test_a_table_after_an_unclosed_python3_line_is_still_checked():
    text = "```python3\n" + _table("| V-1 | 12 |", "| V-2 | 19 |", "| Total | 40 |")
    _o, _n, checks = cvb.finalize(text, PASSAGES)
    assert checks and checks[0]["agreement"]["state"] == "differ"


def test_nothing_compared_is_never_agree():
    got = _agree(["| V-1 | 12 | 20 |", "| V-2 | 15 | 21 |", "| V-3 | 9 | 22 |"],
                 header="| Vessel | Design (bar) | Operating (bar) |", series=[{"name": "Design pressure", "values": [12, 15, 9]}])
    assert got["state"] == "not_compared" and got["compared"] == 0


def test_units_with_brackets_words_and_header_qualifiers_are_not_false_differences():
    assert _agree(["| V-1 | 12 bar(g) |", "| V-2 | 15 bar(g) |", "| V-3 | 9 bar(g) |"], unit="barg")["state"] == "agree"
    assert _agree(["| V-1 | 12 bar max |", "| V-2 | 15 bar max |", "| V-3 | 9 bar max |"])["state"] == "agree"
    assert _agree(["| V-1 | 12 |", "| V-2 | 15 |", "| V-3 | 9 |"], header="| Vessel | Pressure (design) |",
                  series=[{"name": "Pressure (design)", "values": [12, 15, 9]}])["state"] == "agree"
    assert _agree(["| V-1 | 12 psi |", "| V-2 | 15 psi |", "| V-3 | 9 psi |"])["state"] == "differ"  # a real unit difference stays


def test_a_thousands_space_reads_as_one_number():
    chart = _chart(labels=["A", "B"], series=[{"name": "Cost", "values": [1250, 800]}], unit="USD")
    _o, _n, checks = cvb.finalize(f"{chart}\n\n| Item | Cost |\n|---|---|\n| A | 1 250 USD |\n| B | 800 USD |", PASSAGES)
    assert [c for c in checks if not c.get("table")][0]["agreement"]["state"] == "agree"


def test_rounding_is_agreement_and_a_different_figure_is_not():
    assert cvb._close(12.35, 12.4) and cvb._close(99.9, 100) and not cvb._close(12.3, 12.4) and not cvb._close(95, 100)
    rows = ["| A | 33.3 |", "| B | 33.3 |", "| C | 33.3 |", "| Total | 100 |"]
    assert cvb.table_totals(cvb.pipe_tables(_table(*rows))[0]) == []
    assert cvb.table_totals(cvb.pipe_tables(_table("| A | 50 |", "| B | 45 |", "| Total | 100 |"))[0])  # 95 against 100: named


def test_overall_is_a_row_not_a_total():
    assert cvb.table_totals(cvb.pipe_tables(_table("| Overall rating | 3 |", "| Fit | 4 |"))[0]) == []


def test_every_matching_table_is_compared_and_the_chart_names_it():
    two = (f"{_chart()}\n\n{_table('| V-1 | 12 bar |', '| V-2 | 15 bar |', '| V-3 | 9 bar |')}\n\n"
           f"{_table('| V-1 | 12 bar |', '| V-2 | 16 bar |', '| V-3 | 9 bar |', header='| Vessel | Other |')}")
    _o, _n, checks = cvb.finalize(two, PASSAGES)
    chart = [c for c in checks if not c.get("table")][0]["agreement"]
    assert chart["state"] == "differ" and "Other" in chart["against"]  # the worst of the two, and which table it was
    assert len([c for c in checks if c.get("table")]) == 2


def test_the_record_count_difference_is_reported():
    _o, charts, _t = _agreement(["| V-1 | 12 bar |", "| V-2 | 15 bar |"])
    assert "the chart has 3 records, the table 2" in charts[0]["agreement"]["differences"]


def test_a_table_with_trailing_spaces_has_the_hash_the_screen_computes():
    t = cvb.pipe_tables("| A | B |  \n|---|---|\t\n| x | 1 | ")[0]
    assert t["body"] == "| A | B |\n|---|---|\n| x | 1 |"
    assert cvb.block_hash(t["body"]) == "476f832b9b4964e2b2c6953f5d0f5b47c1d4b9606a0601b45c7b03516a7d44d9"  # the same constant in vitest


def test_unverified_points_say_how_many_more_and_mark_a_cut():
    from app import chat_presentation as cp

    many = [{"text": f"Statement number {i}.", "why": "x"} for i in range(25)] + [{"text": "L" * 2500, "why": "x"}]
    got = cp.present({"answer_type": "general", "removed_points": many})
    assert len(got["unverified_points"]) == 20 and got["unverified_more"] == 6
    big = cp.unverified_points({"removed_points": [{"text": "L" * 2500, "why": "x"}]})[0]
    assert big["cut"] is True and big["text"].endswith("…")


def test_the_fallback_path_never_shows_claudes_own_dropped_text():
    from app import chat_presentation as cp

    res = {"answer_type": "generated", "removed_points": [{"text": "Claude wrote this.", "why": "x"}], "unverified_hidden": True}
    got = cp.present(res)
    assert got["unverified_points"] == [] and got["unverified_more"] == 0
