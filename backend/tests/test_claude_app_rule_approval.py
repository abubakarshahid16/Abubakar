"""Review A of #2316: on the Claude app (always Claude) no rule is approved, labelled or judged by the same family that already
answered. End to end through `run_second`, `run_pass` and `judge_sample` with the app's answers tagged the way the app tags them
(`claude (through MCP) <model>`). Invented rules only (`tests/rule_label_support.py`)."""

from __future__ import annotations

import pytest

from app import agent_claude, claude_host, claude_only, rule_label_lane, rule_labels
from app import rule_second_approval as RS
from tests import rule_label_support as s
from tests import test_rule_second_approval as base

_world, copy = (
    base._world,
    base.copy,
)  # the second-approval tests' fixtures (an invented copy)


def _on_app(monkeypatch, fake, name):
    """Claude-only reasoning on; every lane call answered by the connected app as `name` (the app's tag in front)."""

    def app_call(parts, max_tokens):
        body = {
            "model": "x",
            "messages": parts["messages"],
            "system": parts.get("system"),
        }
        ans = fake("u", headers={}, body=body, timeout=1)
        ans["model"] = f"{claude_host.MODEL_PREFIX} {name}".strip()
        return ans

    monkeypatch.setattr(claude_only, "on", lambda: True)
    monkeypatch.setattr(rule_label_lane, "app_call", app_call)


def _lane(fake):
    from app import rule_label_job as job

    return job.Lane(job.CapLedger(5.0), send=fake, env=s.ENV, retry_base=0)


@pytest.mark.parametrize("name", [s.MODEL_A, s.MODEL_B, "claude-haiku-5-5"])
def test_a_second_approval_on_the_app_after_claude_label_passes_is_refused_before_anything_is_sent(
    copy, monkeypatch, name
):
    from app import rule_label_job as job

    fake = s.FakeModel()
    asked: list = []
    _on_app(monkeypatch, lambda *a, **k: asked.append(1) or fake(*a, **k), name)
    conn = job.open_copy(copy)
    counts = RS.run_second(conn, job.select_rules(conn, books=[s.STANDARD]), model="claude-haiku-5-5", lane=_lane(fake),
                           out=lambda _m: None)  # fmt: skip
    assert counts["stopped"] == "app_same_family" and counts["sent"] == 0
    assert counts.get("state:second_approved", 0) == 0 and asked == []
    assert conn.execute("SELECT COUNT(*) FROM rule_second_approval").fetchone()[0] == 0


def test_label_pass_b_on_the_app_after_a_claude_pass_a_is_refused(copy, monkeypatch):
    from app import rule_label_job as job

    fake = s.FakeModel()
    _on_app(monkeypatch, fake, "claude-haiku-5-5")
    conn = job.open_copy(copy)
    counts = job.run_pass(conn, job.select_rules(conn, books=[s.STANDARD]), pass_="b", model="claude-haiku-5-5",
                          lane=_lane(fake), out=lambda _m: None)  # fmt: skip
    assert counts["stopped"] == "app_same_family" and counts["sent"] == 0


def test_the_judge_on_the_app_is_refused_when_a_claude_model_labelled_or_approved(
    copy, monkeypatch
):
    from app import rule_label_job as job

    fake = s.FakeModel()
    _on_app(monkeypatch, fake, "claude-haiku-5-5")
    conn = job.open_copy(copy)
    RS.create(conn)
    conn.execute(
        "INSERT INTO rule_second_approval (source, rule_ref, state, approver, model, prompt, answer_sha256, answer_json,"
        " agrees_with, paper_kind, field, reading_json, quote_sha256, quote_page, approved_at) VALUES ('requirement', 'r1',"
        " 'second_approved', 'second-model pass', 'gpt-invented', 'p', 'h', '{}', 'a', 'datasheet', NULL, '{}', 'q', 1, 'x')"
    )
    conn.execute(
        "INSERT INTO rule_second_sample (sample_id, source, rule_ref, drawn_at, seed) VALUES ('s1', 'requirement', 'r1', 'x', 1)"
    )
    rules = {r.ref: r for r in job.select_rules(conn, books=[s.STANDARD])}
    with pytest.raises(ValueError, match="another family"):
        RS.judge_sample(
            conn, "s1", judge_model="gemini-invented", lane=_lane(fake), rules=rules
        )


def test_the_app_tag_is_taken_off_the_family_and_a_nameless_app_answer_is_unknown():
    assert rule_labels.family(
        f"{claude_host.MODEL_PREFIX} {s.MODEL_A}"
    ) == rule_labels.family(s.MODEL_A)
    assert (
        rule_labels.family(f"{claude_host.MODEL_PREFIX} claude-opus-5-5-20261001")
        == "claude-opus-5-5"
    )
    assert rule_labels.family(claude_host.MODEL_PREFIX) == "unknown"


def test_an_app_answer_with_no_model_name_never_settles_anything(monkeypatch):
    monkeypatch.setattr(claude_only, "on", lambda: True)
    monkeypatch.setattr(
        rule_label_lane,
        "app_call",
        lambda parts, max_tokens: {
            "model": claude_host.MODEL_PREFIX,
            "content": [{"type": "text", "text": "{}"}],
        },
    )
    ledger = rule_label_lane.CapLedger(1.0)
    with pytest.raises(agent_claude.AgentBadReply, match="app_model_unknown"):
        rule_label_lane.Lane(ledger).call("m", {"messages": []}, 10, 1)
    assert ledger.log[-1]["ok"] is False and ledger.log[-1]["model"] == "no answer"
