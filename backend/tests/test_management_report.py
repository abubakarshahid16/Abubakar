"""THE MANAGEMENT REPORT (owner, 24 Dec 2026): it says what the Dashboard says, in the same words and figures; a part that could not be read is
named and never 0; nothing is cut off or run off the page; a list that is not whole says so. Invented names, numbers and dates only."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import access, management_figures, management_report, pdf_guard
from app import management_words as W
from app.config import settings
from app.main import app
from tests.test_dashboard_brief import (  # noqa: F401 - the fixtures: a store and a fixed day
    _query,
    fixed_day,
)
from tests.test_tq_inbox import store  # noqa: F401

CASES = json.loads(
    (
        Path(__file__).parents[2] / "frontend/src/components/dashboard/needsCases.json"
    ).read_text("utf-8")
)


@pdf_guard.guarded
def _read(path) -> tuple[list[str], list[tuple]]:
    with pymupdf.open(path) as doc:
        return [p.get_text() for p in doc], [
            (n, *w[:5]) for n, p in enumerate(doc) for w in p.get_text("words")
        ]


def _flat(pages: list[str]) -> str:
    return " ".join(" ".join(pages).split())


def _figures(name: str) -> dict:
    return copy.deepcopy(next(c["figures"] for c in CASES if c["name"] == name))


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_the_report_says_what_the_dashboard_says(case):
    """The page is held to the same file by `needsCases.test.ts`."""
    found = W.needs(case["figures"])
    keys = ("id", "count", "what", "title", "why", "decide", "foot", "rows")
    assert {
        "headline": W.headline(case["figures"], found),
        "missing": W.missing_figures(case["figures"]),
        "needs": [{k: x[k] for k in keys} for x in found],
    } == case["says"]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_every_case_can_be_printed_with_its_first_sentence_and_its_decisions(case):
    pages, _ = _read(management_report.render(case["figures"]))
    text = _flat(pages)
    assert case["says"]["headline"] in _flat(pages[:1])
    for need in case["says"]["needs"]:
        if need["decide"]:
            assert f"To decide: {need['decide']}" in text
    for gone in case["says"]["missing"]:
        assert gone in text
    assert all(f"Page {n} of {len(pages)}" in p for n, p in enumerate(pages, 1))
    assert all("Not for the contractor" in p for p in pages)


def test_a_part_that_could_not_be_read_is_named_and_never_counted_as_zero():
    text = _flat(_read(management_report.render(dict.fromkeys(W_PARTS)))[0])
    assert "figures could not be read" in text
    assert "This is not a count of zero." in text
    assert "papers can be searched" not in text and "No missing standard" not in text


W_PARTS = ("brief", "reviews", "missing", "roles", "delivery", "warnings")


def test_long_words_and_long_lists_are_printed_whole_and_inside_the_page():
    figures = _figures("late with replies to approve")
    late = figures["brief"]["queries"]["late"]
    late["rows"][0]["about"] = "Invented long words " * 150 + "x" * 300 + " ENDMARK"
    figures["delivery"] = {
        "deliverables_total": 80,
        "alerts": [
            {
                "deliverable_id": str(i),
                "wbs_code": f"INV-{i}",
                "title": f"Invented item {i}",
                "days_overdue": 90 - i,
            }
            for i in range(40)
        ],
    }
    pages, words = _read(management_report.render(figures))
    text = _flat(pages)
    assert "ENDMARK" in text and text.count("x" * 20) >= 1
    assert "".join(w[5] for w in words).count("x") >= 300
    assert "Invented item 29" in text and "Invented item 30" not in text
    assert "30 of 40 are printed here." in text
    assert all(
        20 <= x0 and x1 <= 575 and y0 >= 20 and y1 <= 830
        for _, x0, y0, x1, y1, _w in words
    )


def test_a_title_in_another_script_is_kept():
    figures = _figures("deliverables late, one due today")
    figures["delivery"]["alerts"][1]["title"] = "\u062e\u0637\u0629 Invented"
    text = _flat(_read(management_report.render(figures))[0])
    assert "?" not in text.split("Deliverable Deadline")[1].split("How to read")[0]


def test_each_figure_is_the_one_its_own_page_reads(monkeypatch):
    _query(1, "2026-03-01")
    _query(2, "2026-03-12")
    scope = access.unrestricted_scope()
    figures = management_figures.collect(scope)
    assert W.missing_figures(figures) == []
    with TestClient(app) as client:
        brief = client.get("/api/dashboard/brief").json()
        got = client.get("/api/management/report")
        reviews = client.get("/api/reviews/dashboard").json()
    assert figures["brief"]["queries"] == brief["queries"]
    assert figures["brief"]["documents"] == brief["documents"]
    assert figures["reviews"]["reviews_signed"] == reviews["reviews_signed"]
    assert got.status_code == 200 and got.content[:5] == b"%PDF-"
    assert got.headers["cache-control"] == "private, no-store"

    def broken(*_a, **_k):
        raise RuntimeError("invented fault")  # any kind of fault costs its own part only

    from app import main

    monkeypatch.setattr(main, "review_dashboard_figures", broken)
    assert W.missing_figures(management_figures.collect(scope)) == ["reviews"]


def test_a_reader_with_no_grants_gets_no_name_and_no_number_of_another_ones_papers():
    _query(1, "2026-03-01")
    scope = access.empty_scope("nobody")
    text = _flat(_read(management_report.render(management_figures.collect(scope)))[0])
    assert "CFC-" not in text
    assert "There are no papers you can open yet" in text


def test_a_part_of_the_project_is_never_taken_for_the_whole():
    """The report and the Dashboard say it at the top, in the same words, to everybody but an administrator."""
    first = lambda scope: _flat(_read(management_report.render(management_figures.collect(scope)))[0][:1])  # noqa: E731
    assert management_report.OWN_FIGURES in first(access.empty_scope("nobody"))
    assert management_report.OWN_FIGURES not in first(access.unrestricted_scope())
    page = Path(__file__).parents[2] / "frontend/src/components/dashboard/DashboardBrief.tsx"
    assert f'OWN_FIGURES = "{management_report.OWN_FIGURES}"' in page.read_text("utf-8")


def test_the_file_goes_to_the_data_folder():
    path = management_report.render(_figures("nothing at all"))
    assert path.parent == settings.data_dir / "management_reports"


def test_an_administrator_without_grants_gets_the_dashboards_own_system_checks(monkeypatch):
    from app import main, metrics

    asked = []
    monkeypatch.setattr(metrics, "all_warnings", lambda allowed, host: asked.append((allowed, host)) or [])
    admin = access.AccessScope(user_id="a", allowed_document_ids=frozenset(), capabilities=frozenset({"admin"}))
    management_figures.collect(admin)
    management_figures.collect(access.empty_scope("nobody"))
    assert asked == [(None, True), ([], False)]
    assert asked[0] == main.metrics_scope(admin)


def test_the_reviews_add_up_and_a_sign_that_prints_nothing_cuts_no_title():
    figures = _figures("nothing at all")
    figures["reviews"] = {
        **_figures("reviews")["reviews"], "papers_with_a_review": 6, "reviews_signed": 0, "reviews_awaiting_decision": 1, "reviews_running": 0,
    }
    figures["delivery"] = {
        "deliverables_total": 1,
        "alerts": [{"deliverable_id": "1", "wbs_code": "INV-1", "title": "Before \x00\x07 after", "days_overdue": 3}],
    }
    text = _flat(_read(management_report.render(figures))[0])
    assert "5 others have not started, stopped, failed or ended" in text
    assert "Before after" in text
