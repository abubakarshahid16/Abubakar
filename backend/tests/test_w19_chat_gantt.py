"""W19: Gantt charts and timelines in a chat answer. Invented packages ZQ-1..ZQ-4, dates in 2031 (no client data)."""

import json

import pytest

from app import chat_gantt, chat_visual_blocks
from app.config import settings

P = [
    {
        "text": "Package ZQ-1 fabrication starts 2031-03-03 and takes 20 days. ZQ-2 starts on 24 March 2031 and takes 10 days. "
        "Testing of ZQ-3 takes 5 days."
    },
    {
        "text": "Delivery of ZQ-4 to site by 15.05.2031; the kick-off meeting was held on March 1, 2031."
    },
]


def gantt(**over):
    o = {
        "title": "Package programme",
        "groups": [
            {"id": "g1", "label": "Fabrication"},
            {"id": "g2", "label": "Shipping", "parent": "g1"},
        ],
        "tasks": [
            {
                "id": "ZQ-1",
                "label": "ZQ-1 fabrication",
                "group": "g1",
                "start": "2031-03-03",
                "duration_days": 20,
                "sources": [1],
            },
            {
                "id": "ZQ-2",
                "label": "ZQ-2 fabrication",
                "group": "g1",
                "start": "2031-03-24",
                "duration_days": 10,
                "depends": ["ZQ-1"],
                "sources": [1],
            },
            {
                "id": "ZQ-3",
                "label": "ZQ-3 testing",
                "group": "g2",
                "duration_days": 5,
                "depends": ["ZQ-1"],
                "date_basis": "calculated",
            },
            {
                "id": "ZQ-4",
                "label": "ZQ-4 delivery",
                "group": "g2",
                "milestone": True,
                "depends": ["ZQ-2", "ZQ-3"],
                "date_basis": "calculated",
            },
        ],
        "anchors": [
            {"id": "KO", "label": "Kick-off", "date": "2031-03-01", "basis": "stated"}
        ],
        "sources": [1, 2],
    }
    o.update(over)
    return json.dumps(o)


def run(raw, passages=P, kind="gantt"):
    got = chat_visual_blocks.checked_block(kind, raw, passages)
    assert got is not None
    return got


# ---- parse and validate


def test_a_valid_gantt_is_rebuilt_and_an_ai_check_is_dropped():
    block, check = run(gantt(check={"state": "found"}))
    body = block.split("\n")[1]
    assert '"check"' not in body and check["hash"] == chat_visual_blocks.block_hash(
        body
    )
    assert block.startswith("```gantt\n")


def test_rejections():
    tasks = json.loads(gantt())["tasks"]
    bad = [
        gantt(colour="red"),  # unknown key
        gantt(tasks=[{**tasks[0], "owner": "x"}]),  # unknown task key
        gantt(tasks=[{**tasks[0], "start": "03/03/2031"}]),  # not ISO
        gantt(tasks=[{**tasks[0], "start": "2031-02-30"}]),  # not a date
        gantt(
            tasks=[{**tasks[0], "start": "2031-03-10", "finish": "2031-03-01"}]
        ),  # finish before start
        gantt(tasks=[{**tasks[0], "depends": ["ZQ-9"]}]),  # unknown dependency
        gantt(tasks=[{**tasks[0], "depends": ["ZQ-1"]}]),  # depends on itself
        gantt(tasks=[{**tasks[0], "group": "g9"}]),  # unknown group
        gantt(
            tasks=[{**tasks[0], "label": "ZQ-1 fails the delivery date"}]
        ),  # a verdict, not a label
        gantt(tasks=[{**tasks[0], "duration_days": -2}]),
        gantt(tasks=[{**tasks[0], "duration_days": 2.5}]),
        gantt(tasks=[{**tasks[0], "milestone": True, "duration_days": 4}]),
        gantt(tasks=[{**tasks[0], "date_basis": "guess"}]),
        gantt(tasks=[tasks[0], tasks[0]]),  # duplicate id
        gantt(
            tasks=[
                {"id": f"T{i}", "label": f"Task {i}"}
                for i in range(chat_gantt.MAX_TASKS + 1)
            ]
        ),
        gantt(
            groups=[
                {"id": "g1", "label": "A", "parent": "g2"},
                {"id": "g2", "label": "B", "parent": "g1"},
            ]
        ),  # group cycle
        gantt(tasks=[]),
    ]
    for raw in bad:
        assert chat_gantt.parse_gantt(raw) is None, raw[:120]


def test_a_dependency_cycle_is_rejected():
    tasks = [
        {"id": "A", "label": "ZQ-1 work", "depends": ["C"]},
        {"id": "B", "label": "ZQ-2 work", "depends": ["A"]},
        {"id": "C", "label": "ZQ-3 work", "depends": ["B"]},
    ]
    assert chat_gantt.parse_gantt(json.dumps({"tasks": tasks, "sources": [1]})) is None


def test_a_task_with_no_dates_is_kept_and_listed_undated():
    raw = json.dumps(
        {"tasks": [{"id": "A", "label": "ZQ-1 survey", "sources": [1]}], "sources": [1]}
    )
    _block, check = run(raw)
    assert check["schedule"]["undated"] == ["A"]
    assert (
        check["schedule"]["tasks"]["A"]["start"] is None
        and check["schedule"]["tasks"]["A"]["status"] == "no_values"
    )


# ---- code computes


def test_dates_are_worked_out_by_code_from_durations_and_dependencies():
    _block, check = run(gantt())
    t = check["schedule"]["tasks"]
    assert t["ZQ-1"]["finish"] == "2031-03-23" and t["ZQ-1"]["calculated"] == ["finish"]
    assert t["ZQ-1"]["how"] == ["finish = start + 20 days"]
    assert (
        t["ZQ-3"]["start"] == "2031-03-23"
        and t["ZQ-3"]["finish"] == "2031-03-28"
        and t["ZQ-3"]["status"] == "calculated"
    )
    assert t["ZQ-2"]["finish"] == "2031-04-03"
    assert t["ZQ-4"]["start"] == t["ZQ-4"]["finish"] == "2031-04-03"
    assert "calendar days" in check["schedule"]["convention"]


def test_critical_path_and_floats_on_a_small_network():
    o = json.loads(gantt())
    del o["tasks"][1]["start"]  # ZQ-2 follows ZQ-1 with no date of its own
    _block, check = run(json.dumps(o))
    cp = check["schedule"]["critical_path"]
    t = check["schedule"]["tasks"]
    # ZQ-1 (days 0-20) -> ZQ-2 (20-30) and ZQ-3 (20-25) -> ZQ-4 (30): ZQ-3 has 5 days of float
    assert (
        cp["state"] == "computed"
        and cp["path"] == ["ZQ-1", "ZQ-2", "ZQ-4"]
        and cp["project_days"] == 30
    )
    assert (
        t["ZQ-3"]["total_float"] == 5
        and t["ZQ-3"]["free_float"] == 5
        and t["ZQ-3"]["critical"] is False
    )
    assert t["ZQ-1"]["total_float"] == 0 and t["ZQ-1"]["critical"] is True
    assert t["ZQ-2"]["start"] == "2031-03-23" and t["ZQ-4"]["start"] == "2031-04-02"


def test_a_stated_start_is_a_start_no_earlier_than_date():
    _block, check = run(
        gantt()
    )  # ZQ-2 is stated to start 2031-03-24, one day after ZQ-1 finishes
    cp = check["schedule"]["critical_path"]
    t = check["schedule"]["tasks"]
    assert cp["path"] == ["ZQ-2", "ZQ-4"] and cp["project_days"] == 31
    assert (
        t["ZQ-1"]["total_float"] == 1
        and t["ZQ-1"]["free_float"] == 0
        and t["ZQ-3"]["total_float"] == 6
    )


def test_no_critical_path_when_a_duration_is_missing():
    o = json.loads(gantt())
    del o["tasks"][2]["duration_days"]
    _block, check = run(json.dumps(o))
    cp = check["schedule"]["critical_path"]
    assert cp == {
        "state": "not_computed",
        "reason": "a duration is missing",
        "missing_duration": ["ZQ-3"],
    }
    assert "total_float" not in check["schedule"]["tasks"]["ZQ-1"]


def test_no_critical_path_without_dependencies():
    raw = json.dumps(
        {
            "tasks": [
                {"id": "A", "label": "ZQ-1", "start": "2031-03-03", "duration_days": 20}
            ],
            "sources": [1],
        }
    )
    assert (
        run(raw)[1]["schedule"]["critical_path"]["reason"]
        == "no dependencies between tasks are given"
    )


def test_an_anchor_starts_what_follows_it_and_a_late_start_is_labelled():
    raw = json.dumps(
        {
            "tasks": [
                {
                    "id": "A",
                    "label": "ZQ-1 design",
                    "duration_days": 30,
                    "depends": ["KO"],
                    "date_basis": "calculated",
                },
                {
                    "id": "B",
                    "label": "ZQ-2 design",
                    "start": "2031-03-10",
                    "duration_days": 20,
                    "depends": ["A"],
                },
            ],
            "anchors": [
                {
                    "id": "KO",
                    "label": "Kick-off",
                    "date": "2031-03-01",
                    "basis": "stated",
                }
            ],
            "sources": [2],
        }
    )
    t = run(raw)[1]["schedule"]["tasks"]
    assert t["A"]["start"] == "2031-03-01" and t["A"]["finish"] == "2031-03-31"
    assert "the date of anchor KO" in t["A"]["how"][0]
    assert t["B"]["conflicts"] == ["it starts before A (2031-03-31)"]


def test_an_ai_calculated_date_that_differs_from_code_is_labelled_and_code_wins():
    o = json.loads(gantt())
    o["tasks"][2]["start"] = "2031-03-25"
    t = run(json.dumps(o))[1]["schedule"]["tasks"]["ZQ-3"]
    assert t["start"] == "2031-03-23"
    assert t["ai_differs"] == [
        "start: the AI wrote 2031-03-25, code worked out 2031-03-23"
    ]


# ---- the date check


def test_stated_dates_found_and_not_found():
    o = json.loads(gantt())
    o["tasks"][1]["start"] = "2031-03-25"  # the passage says 24 March 2031
    _block, check = run(json.dumps(o))
    t = check["schedule"]["tasks"]
    assert t["ZQ-1"]["status"] == "stated_found" and t["ZQ-1"]["found"] == [
        "start 2031-03-03",
        "duration 20 days",
    ]
    assert (
        t["ZQ-2"]["status"] == "calculated_unchecked"
        and "start 2031-03-25" in t["ZQ-2"]["not_found"]
    )
    assert t["ZQ-3"]["status"] == "calculated"
    assert check["schedule"]["anchors"]["KO"]["status"] == "stated_found"
    assert check["state"] == "missing"


def test_owner_assumption_and_no_source():
    raw = json.dumps(
        {
            "tasks": [
                {
                    "id": "A",
                    "label": "ZQ-1",
                    "start": "2031-06-01",
                    "date_basis": "owner assumption",
                },
                {"id": "B", "label": "ZQ-2", "start": "2031-06-02"},
            ]
        }
    )
    t = run(raw, passages=[])[1]["schedule"]["tasks"]
    assert t["A"]["status"] == "owner_assumption" and t["B"]["status"] == "no_source"


def test_date_forms_in_passages():
    assert chat_gantt.dates_in(
        "on 15.05.2031, 1 March 2031, March 2, 2031, 03-Mar-2031 and 2031-03-04"
    ) == {"2031-05-15", "2031-03-01", "2031-03-02", "2031-03-03", "2031-03-04"}
    assert chat_gantt.dates_in("31.02.2031") == set()
    assert chat_gantt.durations_in("a 20-day test, 5 working days") == {20}


def test_timeline():
    raw = json.dumps(
        {
            "title": "ZQ-4 letters",
            "lanes": [{"id": "L1", "label": "Site"}],
            "events": [
                {
                    "id": "E1",
                    "label": "ZQ-4 delivery",
                    "lane": "L1",
                    "date": "2031-05-15",
                    "sources": [2],
                },
                {"id": "E2", "label": "ZQ-4 handover", "lane": "L1"},
            ],
            "sources": [2],
        }
    )
    block, check = run(raw, kind="timeline")
    assert block.startswith("```timeline\n")
    assert check["schedule"]["events"]["E1"]["status"] == "stated_found" and check[
        "schedule"
    ]["undated"] == ["E2"]
    assert (
        chat_gantt.parse_timeline(
            raw.replace('"lane": "L1", "date"', '"lane": "L9", "date"')
        )
        is None
    )


def test_finalize_sets_the_block_aside_and_stores_the_schedule():
    text = f"The programme [S1]:\n```gantt\n{gantt()}\n```\nDone."
    final, counts, checks = chat_visual_blocks.finalize(text, P)
    assert counts["blocks"] == 1 and "```gantt\n" in final
    assert checks[0]["schedule"]["critical_path"]["state"] == "computed"


def test_way_back_switch(monkeypatch):
    monkeypatch.setattr(settings, "chat_gantt_enabled", False)
    assert chat_visual_blocks.checked_block("gantt", gantt(), P) is None
    final, _c, _k = chat_visual_blocks.finalize(f"```gantt\n{gantt()}\n```", P)
    assert final == chat_visual_blocks.LEFT_OUT
    from app import chat_claude_first

    assert chat_visual_blocks.GANTT_LINES in chat_claude_first.SYSTEM_PROMPT
    assert "```gantt" not in chat_visual_blocks.prompt_for_now(
        chat_claude_first.SYSTEM_PROMPT
    )


# ---- bar options; the existing kinds unchanged

CHART = {
    "type": "bar",
    "title": "Design pressure",
    "labels": ["ZQ-1", "ZQ-2"],
    "series": [{"name": "A", "values": [12, 15]}],
    "sources": [1],
}


def test_existing_chart_is_rebuilt_byte_for_byte_as_before():
    block, _ = chat_visual_blocks.checked_block("chart", json.dumps(CHART), P)
    assert block.split("\n")[1] == json.dumps(
        {
            "type": "bar",
            "title": "Design pressure",
            "labels": ["ZQ-1", "ZQ-2"],
            "series": [{"name": "A", "values": [12, 15]}],
            "sources": [1],
        }
    )
    assert chat_visual_blocks.parse_chart(
        json.dumps({**CHART, "orientation": "vertical", "stacked": False})
    ) == chat_visual_blocks.parse_chart(json.dumps(CHART))


def test_bar_orientation_and_stacking():
    spec = chat_visual_blocks.parse_chart(
        json.dumps({**CHART, "orientation": "horizontal", "stacked": True})
    )
    assert spec["orientation"] == "horizontal" and spec["stacked"] is True
    for bad in (
        {"orientation": "diagonal"},
        {"stacked": 1},
        {"type": "line", "stacked": True},
        {"stacked": True, "series": [{"name": "A", "values": [12, -15]}]},
    ):
        assert chat_visual_blocks.parse_chart(json.dumps({**CHART, **bad})) is None, bad


# ---- the screen draws the server's own record: the fixture the vitest uses is exactly what the server writes today

FIXTURE = (
    __import__("pathlib").Path(__file__).resolve().parents[2]
    / "frontend/src/components/chat/visual/ganttServerCase.json"
)


def _fixture():
    o = json.loads(gantt())
    o["tasks"][1]["start"] = "2031-03-25"  # not in the passage: the screen must mark it
    computed = run(json.dumps(o))
    o["tasks"].append(
        {"id": "ZQ-5", "label": "ZQ-4 handover", "group": "g2", "sources": [2]}
    )  # no date: listed, never placed
    missing = run(json.dumps(o))
    case = lambda got: {"raw": got[0].split("\n")[1], "check": got[1]}  # noqa: E731
    assumed = json.loads(gantt())
    assumed["tasks"][0]["date_basis"] = (
        "owner assumption"  # ZQ-1's dates are the owner's: everything after them is assumed
    )
    assumption = run(json.dumps(assumed))
    return {
        "assumption": case(assumption),
        "passages": [p["text"] for p in P],
        "computed": case(computed),
        "missing_duration": case(missing),
    }


def test_screen_fixture_is_the_servers_output():
    want = _fixture()
    if (
        not FIXTURE.exists()
    ):  # pragma: no cover - written once by the builder, then compared
        FIXTURE.write_text(json.dumps(want, indent=1, ensure_ascii=False) + "\n")
    assert json.loads(FIXTURE.read_text()) == want


# ---- review A (#2224 at 8d720f3b): each planted input, re-checked


def test_a_calculated_timeline_event_or_anchor_is_checked_like_a_stated_one():
    raw = json.dumps(
        {
            "events": [
                {
                    "id": "E",
                    "label": "ZQ-1 letter",
                    "date": "2031-07-07",
                    "date_basis": "calculated",
                }
            ],
            "anchors": [
                {
                    "id": "X",
                    "label": "Award",
                    "date": "2031-09-09",
                    "basis": "calculated",
                }
            ],
            "sources": [1],
        }
    )
    check = run(raw, kind="timeline")[1]
    assert check["schedule"]["events"]["E"]["status"] == "stated_not_found"
    assert check["schedule"]["anchors"]["X"]["status"] == "stated_not_found"
    assert check["state"] == "missing"


def test_a_duration_not_in_the_source_taints_what_code_works_out_from_it():
    raw = json.dumps(
        {
            "tasks": [
                {
                    "id": "A",
                    "label": "ZQ-1 work",
                    "start": "2031-03-03",
                    "duration_days": 20,
                },
                {
                    "id": "B",
                    "label": "ZQ-2 work",
                    "depends": ["A"],
                    "duration_days": 77,
                    "date_basis": "calculated",
                },
                {
                    "id": "C",
                    "label": "ZQ-3 work",
                    "depends": ["B"],
                    "duration_days": 5,
                    "date_basis": "calculated",
                },
            ],
            "sources": [1],
        }
    )
    check = run(raw)[1]
    t = check["schedule"]["tasks"]
    assert t["A"]["status"] == "stated_found" and t["A"]["from_unchecked"] is False
    assert t["B"]["status"] == "calculated_unchecked" and t["B"]["not_found"] == [
        "duration 77 days"
    ]
    assert (
        t["C"]["status"] == "calculated_unchecked" and t["C"]["from_unchecked"] is True
    )  # from B's unchecked result
    assert check["state"] == "missing"


def test_an_anchor_is_a_start_no_earlier_than_date_in_the_critical_path():
    raw = json.dumps(
        {
            "tasks": [
                {"id": "A", "label": "ZQ-1", "start": "2031-03-01", "duration_days": 5},
                {
                    "id": "B",
                    "label": "ZQ-2",
                    "depends": ["A", "X"],
                    "duration_days": 10,
                },
                {"id": "C", "label": "ZQ-3", "depends": ["A"], "duration_days": 12},
            ],
            "anchors": [{"id": "X", "label": "Permit", "date": "2031-03-20"}],
            "sources": [1],
        }
    )
    check = run(raw)[1]
    t, cp = check["schedule"]["tasks"], check["schedule"]["critical_path"]
    assert (t["B"]["start"], t["B"]["finish"]) == ("2031-03-20", "2031-03-30")
    assert cp["from_unchecked"] is True  # the anchor's date is not in the passage
    assert (
        cp["path"] == ["B"] and cp["project_days"] == 29
    )  # 1 March + 29 days = 30 March, B's finish
    assert t["C"]["total_float"] == 12 and t["A"]["total_float"] == 12


def test_working_days_never_match_a_calendar_duration():
    raw = json.dumps(
        {
            "tasks": [
                {"id": "A", "label": "ZQ-1", "start": "2031-03-03", "duration_days": 20}
            ],
            "sources": [1],
        }
    )
    t = run(
        raw, passages=[{"text": "ZQ-1 starts 2031-03-03 and takes 20 working days."}]
    )[1]["schedule"]["tasks"]["A"]
    assert t["status"] == "calculated_unchecked"
    assert t["not_found"] == [
        "duration 20 days (the source states 20 working days, not calendar days)"
    ]
    assert chat_gantt.working_days_in("20 working days, 3 business days") == {20, 3}


def test_a_slash_date_with_both_parts_twelve_or_less_says_the_order_is_assumed():
    raw = json.dumps(
        {
            "tasks": [
                {"id": "A", "label": "ZQ-1", "start": "2031-03-04"},
                {"id": "B", "label": "ZQ-2", "start": "2031-03-24"},
            ],
            "sources": [1],
        }
    )
    t = run(raw, passages=[{"text": "ZQ-1 on 04/03/2031, ZQ-2 on 24/03/2031."}])[1][
        "schedule"
    ]["tasks"]
    assert t["A"]["found"] == ["start 2031-03-04 (day-first order assumed)"] and t["B"][
        "found"
    ] == ["start 2031-03-24"]


def test_depends_are_deduplicated_after_trimming():
    raw = json.dumps(
        {
            "tasks": [
                {"id": "A", "label": "ZQ-1"},
                {"id": "B", "label": "ZQ-2", "depends": [" A", "A"]},
            ]
        }
    )
    assert chat_gantt.parse_gantt(raw) is None


def test_a_critical_path_from_checked_inputs_is_plain_by_code():
    o = json.loads(gantt())
    del o["tasks"][1]["start"]
    cp = run(json.dumps(o))[1]["schedule"]["critical_path"]
    assert cp["state"] == "computed" and cp["from_unchecked"] is False


# ---- review A, second round (#2224 at 7de6ee8e)


def test_every_working_day_form_never_matches_a_calendar_duration():
    raw = json.dumps(
        {
            "tasks": [
                {"id": "A", "label": "ZQ-1", "start": "2031-03-03", "duration_days": 20}
            ],
            "sources": [1],
        }
    )
    for form in (
        "20 days (working)",
        "20 working-days",
        "20-working-day",
        "20 business days",
        "20 work days",
        "20 days, working",
    ):
        t = run(raw, passages=[{"text": f"ZQ-1 starts 2031-03-03 and takes {form}."}])[
            1
        ]["schedule"]["tasks"]["A"]
        assert t["not_found"] == [
            "duration 20 days (the source states 20 working days, not calendar days)"
        ], form
    for form in ("20 days", "20 calendar days", "a 20-day run"):
        t = run(raw, passages=[{"text": f"ZQ-1 starts 2031-03-03, {form}."}])[1][
            "schedule"
        ]["tasks"]["A"]
        assert t["status"] == "stated_found", form


def test_a_date_worked_out_from_an_owner_assumption_says_so():
    raw = json.dumps(
        {
            "tasks": [
                {
                    "id": "A",
                    "label": "ZQ-1",
                    "start": "2031-03-03",
                    "duration_days": 20,
                    "date_basis": "owner assumption",
                },
                {
                    "id": "B",
                    "label": "ZQ-2",
                    "depends": ["A"],
                    "duration_days": 20,
                    "date_basis": "calculated",
                },
                {
                    "id": "C",
                    "label": "ZQ-3",
                    "depends": ["Y"],
                    "duration_days": 20,
                    "date_basis": "calculated",
                },
            ],
            "anchors": [
                {
                    "id": "Y",
                    "label": "Award",
                    "date": "2031-03-01",
                    "basis": "owner assumption",
                }
            ],
            "sources": [1],
        }
    )
    check = run(raw)[1]
    t = check["schedule"]["tasks"]
    assert t["A"]["status"] == "owner_assumption"
    assert (
        t["B"]["status"] == "calculated_from_assumption"
        and t["B"]["from_assumption"] is True
    )
    assert t["C"]["status"] == "calculated_from_assumption"
    assert check["schedule"]["critical_path"]["from_assumption"] is True
    assert check["state"] != "found"


def test_the_critical_path_says_which_date_it_counts_from():
    raw = json.dumps(
        {
            "tasks": [
                {"id": "A", "label": "ZQ-1", "start": "2031-03-10", "duration_days": 5},
                {
                    "id": "B",
                    "label": "ZQ-2",
                    "depends": ["A", "KO"],
                    "duration_days": 5,
                },
            ],
            "anchors": [{"id": "KO", "label": "Kick-off", "date": "2031-03-01"}],
            "sources": [2],
        }
    )
    cp = run(raw)[1]["schedule"]["critical_path"]
    assert cp["counted_from"] == {"date": "2031-03-01", "what": "the date of anchor KO"}
    assert cp["project_days"] == 19  # 1 March to B's finish on 20 March
    cp = run(gantt())[1]["schedule"]["critical_path"]
    assert cp["counted_from"] == {"date": "2031-03-03", "what": "the start of ZQ-1"}


def test_the_prompt_says_never_invent_a_duration():
    assert "never invent a date or a duration" in chat_visual_blocks.GANTT_LINES


# ---- F1: one format-equivalent date matcher (invented 2031 dates)


def _status(start, text):
    raw = json.dumps({"tasks": [{"id": "A", "label": "ZQ-1", "start": start}], "sources": [1]})
    return run(raw, passages=[{"text": text}])[1]["schedule"]["tasks"]["A"]


def test_every_printed_form_of_one_date_is_found():
    for text in (
        "ZQ-1 starts 2031-03-04.",
        "ZQ-1 starts 04/03/2031.",
        "ZQ-1 starts 04.03.2031.",
        "ZQ-1 starts 4 March 2031.",
        "ZQ-1 starts March 4, 2031.",
        "ZQ-1 starts 04-Mar-2031.",
        "ZQ-1 starts 04-Mar-31.",
        "ZQ-1 starts 4th Mar 2031.",
    ):
        assert chat_gantt.dates_in(text) == {"2031-03-04"}, text
    assert _status("2031-03-24", "ZQ-1 on 24-Mar-31.")["status"] == "stated_found"


def test_a_two_digit_year_is_labelled():
    t = _status("2031-03-24", "ZQ-1 on 24-Mar-31.")
    assert t["found"] == ["start 2031-03-24 (2-digit year read as 20yy)"]
    assert _status("2031-03-24", "ZQ-1 on 24/03/31.")["found"] == ["start 2031-03-24 (2-digit year read as 20yy)"]
    # a plain four-digit print of the same date elsewhere in the passage carries no label
    assert _status("2031-03-24", "ZQ-1 on 24-Mar-31, also 24 March 2031.")["found"] == ["start 2031-03-24"]


def test_the_century_comes_from_the_passages_own_four_digit_years_else_20yy_up_to_69():
    assert chat_gantt.dates_in("on 05-Jun-31 (issued 1999)") == {"1931-06-05"}
    assert chat_gantt.dates_in("on 05-Jun-69") == {"2069-06-05"}
    assert chat_gantt.dates_in("on 05-Jun-70") == set()  # no century to give it: refused


def test_an_ambiguous_numeric_order_is_labelled_day_first():
    assert _status("2031-03-04", "ZQ-1 on 04/03/2031.")["found"] == ["start 2031-03-04 (day-first order assumed)"]


def test_a_passage_that_mixes_orders_refuses_the_ambiguous_date():
    both = "ZQ-1 on 04/03/2031, ZQ-2 on 24/03/2031 and ZQ-3 on 03/24/2031."
    assert chat_gantt.dates_in(both) == {"2031-03-24"}  # only the unambiguous one
    t = _status("2031-03-04", both)
    assert t["status"] == "stated_not_found" and t["not_found"] == ["start 2031-03-04"]


def test_a_numeric_two_digit_year_that_could_be_month_first_or_year_first_is_refused():
    assert chat_gantt.dates_in("on 04/03/31") == set()
    assert chat_gantt.dates_in("on 03/24/31") == set()  # mm/dd/yy
    assert chat_gantt.dates_in("on 24/03/31") == {"2031-03-24"}  # day above 12: only day first fits


def test_a_date_that_is_not_in_the_source_stays_not_found():
    # planted fault: a matcher that is loose (year-less, any month, nearby digits) would find these
    for text in (
        "ZQ-1 on 24-Mar-30 and 25-Mar-31.",
        "ZQ-1 on 2031-03-25.",
        "ZQ-1 in March 2031 (week 24).",
        "ZQ-1 on 1 March 24 pieces.",  # a count, not a year
        "ZQ-1 on 24-Mar 31 units.",  # a space before the year: not the printed 04-Mar-31 shape
        "Spec 1.24/03/2031 revision.",  # a revision chain, not a date
    ):
        assert _status("2031-03-24", text)["status"] == "stated_not_found", text


def test_one_function_checks_every_visual_date():
    import pathlib
    import re

    app = pathlib.Path(chat_gantt.__file__).parent
    code = {p.name: p.read_text() for p in app.glob("*.py")}
    import inspect

    assert "dates_found(" in inspect.getsource(chat_gantt.date_status)  # the check of every task, event and anchor reads dates here
    assert len(re.findall(r"\bdates_found\(", code["chat_gantt.py"])) == 3  # its definition, dates_in and date_status: no other reader
    assert len(re.findall(r"\bdate_status\(", code["chat_gantt.py"])) == 4  # the definition and the three kinds of item it checks
    for name, text in code.items():
        if name != "chat_gantt.py":
            assert "_DATE_FORMS" not in text and "dates_found(" not in text and "dates_in(" not in text, name
            # no second month-name date matcher anywhere else in the app
            assert not re.search(r"\(jan\(\?:uary\)\?", text), name


@pytest.mark.parametrize("text", ["Page 4\nMarch 2031 issue", "Rev 3\nMarch 2031", "Item 12\nMay 2031 review", "Milestone 4\r\nMarch 2031",
                                  "Section March\n4, 2031", "Week March 4\n2031"])
def test_a_line_break_never_joins_a_number_to_a_month_heading(text):
    # review B of #2234: a number ending one line above a "March 2031" heading is not the date
    assert chat_gantt.dates_in(text) == set()


@pytest.mark.parametrize("text", ["Table 4.12.2031 shows", "Clause 4.1.2031", "See 1.2.2031 for", "per 13.2.31 of the code"])
def test_a_clause_number_with_a_year_like_tail_is_never_a_date(text):
    assert chat_gantt.dates_in(text) == set()


def test_a_dotted_date_with_two_digit_day_and_month_is_still_read():
    assert chat_gantt.dates_in("issued 24.03.2031") == {"2031-03-24"}
    assert chat_gantt.dates_in("4 March 2031 and March 5, 2031") == {"2031-03-04", "2031-03-05"}


# ---------------------------------------------------------------------------------- 8 Dec 2026 live: schedule names and notes


def test_a_long_activity_name_a_long_title_and_sentence_notes_keep_the_chart():
    tasks = json.loads(gantt())["tasks"]
    name = "Commencement of Site preparation & Office Construction under the main works"
    note = ("The phase bars come from one sheet that lists only critical-path activities, so they show that span, "
            "not necessarily the full length of each phase; check the programme before planning on them.")
    spec = chat_gantt.parse_gantt(gantt(title="Invented onshore package of an invented contract: level 3 schedule, critical path only",
                                        tasks=[{**tasks[0], "label": name}, *tasks[1:]], notes=[note, note, note]))
    assert spec is not None
    assert spec["tasks"][0]["label"] == name and spec["notes"] == [note, note, note]


def test_a_note_that_is_too_long_or_not_text_is_dropped_alone():
    spec = chat_gantt.parse_gantt(gantt(notes=["x" * (chat_gantt.NOTE_MAX + 1), {"a": 1}, "kept"]))
    assert spec is not None and spec["notes"] == ["kept"]
    many = chat_gantt.parse_gantt(gantt(notes=[f"note {i}" for i in range(chat_gantt.MAX_NOTES + 3)]))
    assert many is not None and len(many["notes"]) == chat_gantt.MAX_NOTES


@pytest.mark.parametrize("label", ["ZQ-1 passes the review", "Rejected submittal", "Non-compliant coating", "Accepted"])
def test_a_bar_named_with_a_verdict_is_still_refused(label):
    tasks = json.loads(gantt())["tasks"]
    assert chat_gantt.parse_gantt(gantt(tasks=[{**tasks[0], "label": label}, *tasks[1:]])) is None


def test_ids_keep_the_strict_rule_and_names_have_a_length_limit():
    tasks = json.loads(gantt())["tasks"]
    assert chat_gantt.parse_gantt(gantt(tasks=[{**tasks[0], "label": "x" * (chat_gantt.NAME_MAX + 1)}, *tasks[1:]])) is None
    assert chat_gantt.parse_gantt(gantt(tasks=[{**tasks[0], "id": "an id that is a whole long sentence of words here"}, *tasks[1:]])) is None
    assert chat_gantt.parse_gantt(gantt(tasks=[{**tasks[0], "label": "Line one\nline two"}, *tasks[1:]]))["tasks"][0]["label"] == "Line one line two"
