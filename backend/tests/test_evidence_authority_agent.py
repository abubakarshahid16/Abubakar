# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""The Claude-app look-through of a technical query (`technical_query_agent`) says what each source is and marks its points by
authority, as every other reply path does (owner, 2 Dec 2026, corrective action 2; follow-up of #2090). Invented documents and
queries only; the app is played by the scripted provider of `test_wp009_tq_agent` (no model, no network)."""

from __future__ import annotations

import json

from app import evidence_authority as EA
from app import technical_query_agent as TA
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - the autouse database fixture
)
from tests.test_wp009_tq_agent import (  # noqa: F401 - the invented library
    App,
    _doc,
    _finish,
    _run,
    library,
)

POINT = "Schedule A and Schedule C conflict on the invented delivery period."


def _two_schedules():
    _doc(
        "sa",
        "INV-SCH-A.pdf",
        "SCHEDULE A\nThe invented delivery period is 30 days for the invented works.",
        role="CONTRACT_DOCUMENT",
    )
    _doc(
        "sc",
        "INV-SCH-C.pdf",
        "SCHEDULE C\nThe invented delivery period is 45 days for the invented works.",
        role="CONTRACT_DOCUMENT",
    )


def test_each_source_says_what_it_is_and_the_request_says_what_each_kind_may_carry(
    library,
):
    item, readable = library
    app = App(
        [
            [("search_library", {"query": "flush plan barrier fluid"})],
            [_finish([])],
            [_finish([])],
        ]
    )
    run, _result = _run(item, readable, app)
    labels = {s["document_id"]: s["label"] for s in run.sources}
    assert labels["spec"].endswith("; contract requirement")
    assert labels["std"].endswith("; engineering standard")
    assert (
        json.dumps(EA.PROMPT_RULE)[1:-1] in app.seen[0]["transcript"]
    )  # said in the opening message


def test_a_look_through_point_that_says_two_contract_parts_conflict_gets_the_contract_conflict_mark(
    library,
):
    item, readable = library
    _two_schedules()
    points = [{"point": POINT, "sources": [1, 2], "answered": True}]
    app = App(
        [
            [("search_library", {"query": "invented delivery period"})],
            [_finish(points)],
            [_finish(points)],
        ]
    )
    run, result = _run(item, readable | {"sa", "sc"}, app)
    assert {s["document_id"] for s in run.sources[:2]} == {"sa", "sc"}
    conflict = [m for m in result.marks() if m.startswith(EA.CONFLICT_START)]
    assert conflict == [
        f"{EA.CONFLICT_START} (look-through point: {POINT}): no order of precedence was found in the contract documents of their "
        "package that you may read, so this conflict is not resolved by the contract. An engineer decides."
    ]


def test_a_look_through_point_resting_only_on_the_contractors_document_is_marked():
    result = TA.Result(points=[{"point": "The invented valve shall be WCB.", "sources": [1], "answered": True},
                               {"point": "The invented flange shall be class 300.", "sources": [2], "answered": True}])  # fmt: skip
    result.authority_sources = [
        {"document_id": "x", "authority": EA.CONTRACTOR},
        {"document_id": "y", "authority": EA.CONTRACT},
    ]
    result.allowed = frozenset({"x", "y"})
    assert result.authority_marks() == [
        f"{EA.MARK_START} (look-through point: The invented valve shall be WCB.): {EA.RESTS_ON[EA.CONTRACTOR]}"
    ]
    assert result.authority_marks()[0] in result.marks()


def test_a_result_without_sources_has_no_authority_mark():
    assert (
        TA.Result(
            points=[
                {
                    "point": "The invented valve shall be WCB.",
                    "sources": [1],
                    "answered": True,
                }
            ]
        ).authority_marks()
        == []
    )


def _contractor_result(point: str) -> TA.Result:
    result = TA.Result(points=[{"point": point, "sources": [1], "answered": True}])
    result.authority_sources = [{"document_id": "x", "authority": EA.CONTRACTOR}]
    result.allowed = frozenset({"x"})
    return result


def test_the_apps_point_text_is_inserted_as_plain_text_never_as_a_pattern():
    # a point holding "\1", "\d" or "\le" once raised re.error inside marks(); the route reads marks() after the draft is written
    point = r"The invented nozzle shall be 1\2 inch \d with \1 and \le gaskets."
    result = _contractor_result(point)
    assert result.authority_marks() == [
        f"{EA.MARK_START} (look-through point: {point}): {EA.RESTS_ON[EA.CONTRACTOR]}"
    ]
    assert result.authority_marks()[0] in result.marks()


def test_a_mark_that_fails_never_stops_the_marks(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("invented failure")

    monkeypatch.setattr(EA, "check_answer", boom)
    result = _contractor_result("The invented valve shall be WCB.")
    assert result.authority_marks() == []
    assert result.marks()  # the look-through's own lines are still there
    monkeypatch.setattr(TA.Result, "authority_marks", boom)
    assert result.marks()
