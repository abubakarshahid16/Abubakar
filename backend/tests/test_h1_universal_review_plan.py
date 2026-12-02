"""One Review button for any kind of paper (owner's universal review requirement). Ten invented papers, each asked
`GET /api/reviews/plan` with Automatic on the connected-app lane (AIM_MCP_HOST_ENABLED on) and off, and with Local only.
Reads only: no call is made, no model runs. Invented words only."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import aim_review_gate, db, review_engine
from app.config import settings
from app.main import app
from tests.test_aim_dry_run import _doc
from tests.test_p3_review_jobs import _user, temp_storage  # noqa: F401 - fixture

#: name -> (title line, a body line). Every cover is invented.
PAPERS = {
    "hazop": ("HAZOP WORKSHEET", "Node 1 deviation more flow; cause invented valve opens; safeguard invented relief device."),
    "procedure": ("OPERATING PROCEDURE", "Step 1 the operator shall open the invented valve and record the reading."),
    "itp": ("INSPECTION AND TEST PLAN", "Activity 1 invented weld check, witness point, acceptance as agreed."),
    "method": ("METHOD STATEMENT", "Work sequence 1 invented lifting of the invented skid by the invented crew."),
    "calculation": ("ENGINEERING CALCULATION", "The invented wall thickness found is 9 mm for the invented pressure."),
    "transmittal": ("DOCUMENT TRANSMITTAL", "Invented documents sent for review, issue purpose for comment."),
    "inspection": ("INSPECTION REPORT", "Invented item inspected on an invented date; finding: no defect seen."),
    "schedule": ("PROJECT SCHEDULE", "Activity A starts on 2026-01-05 and finishes on 2026-01-19."),
    "letter": ("LETTER", "Dear invented reader, we refer to your invented message of last week."),
    "unknown": ("QWERTY ZORP", "Plink the blorf with an invented gleep; nothing here names a known kind."),
}


@pytest.fixture
def library(temp_storage):  # noqa: F811
    from tests.test_aim_dry_run import build_db

    build_db()
    ids = {}
    conn = db.connect()
    with conn:
        for name, (title, body) in PAPERS.items():
            doc_id = f"doc_h1u_{name}"
            _doc(conn, doc_id, "CONTRACTOR_SUBMITTAL", {1: f"{title}\n{body}\n"})
            ids[name] = doc_id
    return {"ids": ids, "headers": _user("adm", list(ids.values()), admin=True)}


def _plan(lib, name, engine):
    r = TestClient(app).get(
        "/api/reviews/plan",
        params={"submittal_document_id": lib["ids"][name], "engine": engine},
        headers=lib["headers"],
    )
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(autouse=True)
def _general(monkeypatch):
    monkeypatch.setattr(settings, "review_old_engine_enabled", False)
    monkeypatch.setattr(settings, "agent_review_enabled", True)
    monkeypatch.setattr(settings, "claude_approved_list_enforced", False)
    monkeypatch.setattr(settings, "claude_spend_log", settings.data_dir / "spend.jsonl")


@pytest.mark.parametrize("name", list(PAPERS))
def test_on_the_connected_app_automatic_reviews_every_kind_and_discloses_limits(library, monkeypatch, name):
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    plan = _plan(library, name, "automatic")
    print(name, plan["kind"], plan.get("refused_code"), bool(plan.get("unscored")))
    assert not plan.get("refused"), (name, plan.get("kind"), plan.get("refused"))
    assert plan["method"] == "general" and plan["text_leaves"] is True
    assert plan["cost"]["at_most_usd"] == 0.0  # the app lane: no Claude API cost
    # a kind not scored against a key, or not known, is reviewed as a draft, and the plan says so
    assert plan["unscored"] is True and plan["unscored_note"]
    assert aim_review_gate.AI_MARK in plan["sentence"]


@pytest.mark.parametrize("name", list(PAPERS))
def test_local_only_plans_the_general_review_on_the_local_model_for_every_kind(library, monkeypatch, name):
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    plan = _plan(library, name, "local")
    assert not plan.get("refused"), (name, plan.get("refused"))
    assert plan["text_leaves"] is False
    assert "local model" in plan["sentence"]


@pytest.mark.parametrize("name", list(PAPERS))
def test_with_the_app_lane_off_and_the_claude_api_closed_a_refusal_names_its_reason(library, monkeypatch, name):
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", False)
    plan = _plan(library, name, "automatic")
    assert plan["text_leaves"] is False
    if plan.get("refused"):
        assert plan["refused"].strip() and plan.get("refused_code")  # the existing words, with their code
    else:
        assert "local model" in plan["sentence"] or "Claude" in plan["sentence"]


@pytest.fixture
def api_lane(monkeypatch):
    """The Claude API lane "open" in the facts only (nothing can be sent: a plan makes no call), the app lane off."""
    import dataclasses

    monkeypatch.setattr(settings, "aim_mcp_host_enabled", False)
    real = review_engine.read_facts

    def open_lane(conn, document_id, allowed):
        facts, reading = real(conn, document_id, allowed)
        return dataclasses.replace(
            facts, provider="claude", agent_engine_claude=True, lane_open=True, caps_ok=True, mcp_host=False
        ), reading

    monkeypatch.setattr(review_engine, "read_facts", open_lane)


@pytest.mark.parametrize("name", list(PAPERS))
def test_on_the_claude_api_automatic_names_why_and_the_explicit_choice_reviews_it_as_a_draft(library, api_lane, name):
    auto = _plan(library, name, "automatic")
    print(name, auto["kind"], auto.get("refused_code"), "|", auto.get("refused"))
    claude = _plan(library, name, "claude")
    print("   claude:", claude.get("refused_code"), "|", claude.get("refused"), "| unscored", claude.get("unscored"))
    if auto.get("refused"):
        assert auto["refused_code"] and ("choose Claude" in auto["refused"] or "kind" in auto["refused"])
    assert not claude.get("refused"), (name, claude.get("kind"), claude.get("refused"))
    assert claude["text_leaves"] is True
    assert claude["unscored"] is True and claude["unscored_note"]  # a draft, said before the start
