"""Owner, #1584, 1 Dec 2026 21:43 / 21:45 PKT, repeated 2 Dec 2026: through the connected Claude app (MCP) every library document the
person may open may go, contracts and kinds not yet scored included. Automatic on that lane carries the same consent as the explicit
choice of Claude; on the Claude API it keeps every older refusal; the block list still wins. Invented documents only."""

from __future__ import annotations

import dataclasses

import pytest

from fastapi.testclient import TestClient

from app import review_engine, review_engine_general, review_shown
from app.config import settings
from app.db import connect
from app.main import app
from tests.test_aim_dry_run import PAPERS
from tests.test_p3_review_jobs import temp_storage  # noqa: F401 - fixture
from tests.test_wp003_mcp_host import world  # noqa: F401 - fixture

BASE = review_engine.Facts(kind="contract", agent_enabled=True, provider="ollama", lane_open=False, caps_ok=False,
                           paper_approved=True, books_ok=True, scored_allowed=True, kind_scored=False,
                           is_contract=True, contract_yes=False)  # fmt: skip


@pytest.fixture(autouse=True)
def _general_method(monkeypatch):
    monkeypatch.setattr(
        settings, "review_old_engine_enabled", False
    )  # the general method, as live runs it


def _automatic(f):
    return review_engine_general.decide_general(
        review_engine.AUTOMATIC,
        review_engine_general.narrowed(review_engine.AUTOMATIC, f),
    )


def test_automatic_on_the_connected_app_takes_a_contract_and_an_unscored_kind():
    plan = _automatic(dataclasses.replace(BASE, mcp_host=True))
    assert plan.refused is None and plan.parts[1].engine == review_engine.ON_CLAUDE
    assert plan.parts[1].why == review_engine_general.GENERAL_ON_CLAUDE_MCP
    unscored = _automatic(
        dataclasses.replace(BASE, mcp_host=True, is_contract=False, kind="calculation")
    )
    assert unscored.refused is None


def test_on_the_claude_api_or_with_the_way_back_switch_off_automatic_still_refuses(
    monkeypatch,
):
    api = _automatic(
        dataclasses.replace(BASE, provider="claude", lane_open=True, caps_ok=True)
    )
    assert api.refused_code == "NEEDS_YES"  # the Claude API keeps every older limit
    monkeypatch.setattr(settings, "automatic_mcp_consent_enabled", False)
    assert (
        _automatic(dataclasses.replace(BASE, mcp_host=True)).refused_code == "NEEDS_YES"
    )


def test_the_block_list_still_wins_on_the_connected_app():
    plan = _automatic(dataclasses.replace(BASE, mcp_host=True, blocked=True))
    assert plan.refused_code == "BLOCKED"


def test_an_automatic_start_of_a_contract_lists_it_and_records_the_consent(world):  # noqa: F811
    paper, _engine = PAPERS["contract"]
    client = TestClient(app)
    plan = client.get("/api/reviews/plan", params={"submittal_document_id": paper, "engine": "automatic"},
                      headers=world["headers"]).json()  # fmt: skip
    assert not plan.get("refused"), plan.get("refused")
    leaving = {d["id"] for d in plan["documents"]["leaving"]}
    assert (
        paper in leaving
    )  # listed before the start, as with the explicit choice of Claude
    started = client.post("/api/reviews/start", headers=world["headers"],
                          json={"submittal_document_id": paper, "engine": "automatic", "shown_document_ids": sorted(leaving)})  # fmt: skip
    assert started.status_code == 200, started.text
    body = started.json()
    run_id = body["review_run_id"]
    with connect() as conn:
        consent = review_shown.consent_of(conn, run_id)
        assert consent is not None and paper in consent["documents"]
        engine = conn.execute(
            f"SELECT engine FROM {review_shown.CONSENT_TABLE} WHERE run_id = ?",
            (run_id,),
        ).fetchone()[0]
        assert engine == "automatic"  # who chose what is kept as it was
        assert paper in review_shown.consented_ids(
            conn, run_id, [paper]
        )  # so the send gate lets the listed contract go


def test_with_the_old_method_in_force_automatic_keeps_the_api_refusals(monkeypatch):
    """Review B of e0d8f4b8: the old method's AI review is the Claude API, so the app's consent never widens it."""
    from app import aim_review_gate

    monkeypatch.setattr(aim_review_gate, "general_on", lambda: False)
    f = dataclasses.replace(
        BASE, mcp_host=True, provider="claude", lane_open=True, caps_ok=True
    )
    assert (
        review_engine_general.consent_by_automatic(review_engine.AUTOMATIC, f) is False
    )
    assert (
        review_engine_general.narrowed(review_engine.AUTOMATIC, f).contract_yes is False
    )


def test_an_automatic_consent_opens_the_gate_for_the_connected_app_only(world):  # noqa: F811
    """Review A of e0d8f4b8: the consent an Automatic start records never lets a contract go to the Claude API."""
    from app import claude_app_lane, claude_approved

    paper, _engine = PAPERS["contract"]
    client = TestClient(app)
    plan = client.get("/api/reviews/plan", params={"submittal_document_id": paper, "engine": "automatic"},
                      headers=world["headers"]).json()  # fmt: skip
    leaving = sorted(d["id"] for d in plan["documents"]["leaving"])
    started = client.post("/api/reviews/start", headers=world["headers"],
                          json={"submittal_document_id": paper, "engine": "automatic", "shown_document_ids": leaving})  # fmt: skip
    run_id = started.json()["review_run_id"]
    with claude_approved.carrying([paper]), claude_approved.reviewing(run_id):
        api = claude_approved.refusal()
        with claude_app_lane.app_request():
            on_app = claude_approved.refusal()
    assert (
        api is not None and "contract" in api[1]
    )  # the Claude API keeps the old limit
    assert on_app is None  # the connected app may send the listed contract
