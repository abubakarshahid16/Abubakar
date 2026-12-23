"""A failed applicability check must never allow approval or clean letter release.

Use the existing isolated route-test fixtures and invented evidence only.
No AI, production database, mailbox or network is used.
"""

import json

import pytest

from app import technical_queries as tq
from app import technical_query_rule_fit as fit
from app import technical_query_reply_format as reply_format
from app.config import settings
from tests.test_tq_approval_modes import (
    MEM,
    REV,
    approve_one,
    as_,
    latest_id,
    rows,
    set_mode,
    status,
    waiting,
    world,  # noqa: F401 - imported autouse fixture creates an isolated database
)

MODEL = "claude-opus (through MCP)"
QUESTION = "This valve uses the specified design pressure limit."
PROMPT = "[S1] (spec-invented.pdf, page 1)\nThe design pressure limit is 12 bar.\n\nQuestion: " + QUESTION
LETTER = json.dumps({
    "evaluation": ["The design pressure limit of 12 bar governs [S1]."],
    "resolution": [],
    "basis": [],
    "stances": [{"paragraph": 1, "stance": "information_only", "sources": [1]}],
})


def _checked_reply(failure, monkeypatch):
    monkeypatch.setattr(settings, "technical_query_rule_fit_enabled", True)
    calls = []

    def ask(*_args):
        calls.append(True)
        if failure == "timeout":
            raise TimeoutError("invented applicability checker timeout")
        if failure == "invalid":
            return "not a JSON object"
        return json.dumps({"decisions": [{
            "n": 1,
            "rule_words": "The design pressure limit is 12 bar",
            "case_words": "This valve uses the specified design pressure limit",
            "fits": "yes",
            "why": "The valve uses the specified limit.",
            "missing": "",
        }]})

    result = fit.checked(LETTER, QUESTION, PROMPT, ask, lambda _wrong: None)
    assert len(calls) == 1, "test must actually reach the applicability checker"
    if failure:
        assert fit.NOT_RUN in json.loads(result)["notes"]
    else:
        assert not json.loads(result).get("notes")
    return reply_format.assemble(result)


def _attempt(item, action):
    if action == "approve":
        return approve_one(item)
    return as_(MEM).post(f"/api/technical-query-approval/{item['id']}/release.docx")


@pytest.mark.parametrize("failure", ["timeout", "invalid"])
@pytest.mark.parametrize("action", ["approve", "release"])
def test_applicability_failure_before_result_blocks_approval_and_clean_release(monkeypatch, failure, action):
    set_mode("optional")

    # Positive control: the same text and citations are eligible after a successful check.
    checked = _checked_reply(None, monkeypatch)
    control = waiting(1, model=MODEL, answer=checked)
    assert _attempt(control, action).status_code == 200

    failed = _checked_reply(failure, monkeypatch)
    assert fit.NOT_RUN in failed
    assert reply_format.letter_part(failed).strip() == reply_format.letter_part(checked).strip()
    item = waiting(2, model=MODEL, answer=failed)
    response = _attempt(item, action)
    assert 400 <= response.status_code < 500, response.text[:300]
    assert status(item["id"]) == "awaiting_review"
    assert rows(item["id"]) == []

    # Rerunning the check may make a new version eligible, never the failed version.
    previous = item["drafts"][-1]
    verified = tq.add_draft(
        item["id"], checked, [], [], "rev1", "rev1", False, False,
        citations=json.loads(previous["citations_json"]), model=MODEL,
    )
    assert latest_id(verified) != latest_id(item)
    assert _attempt(verified, action).status_code == 200
