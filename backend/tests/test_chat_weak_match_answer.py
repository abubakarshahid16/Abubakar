"""W1 and W2 of the weak-match change (`test_chat_weak_match_investigate.py` holds the story and W3-W5): a generated chat answer
whose best passage misses only the credibility floor is read by the model and labelled; every other refusal stays. An ingested,
invented relief-valve standard (`test_chat_honesty_602_610`); invented values only."""

from __future__ import annotations

import pytest

from app import answer as answer_mod
from tests.test_chat_honesty_602_610 import (  # noqa: F401 - an ingested, invented relief-valve standard
    PLAIN,
    relief,
)

# ------------------------------------------------------------------ W1 / W2: the credibility floor labels, it no longer refuses


@pytest.fixture
def weak(monkeypatch):
    """Every passage scores below the credibility floor (the live case); the local model answers, citing S1."""
    seen: list[str] = []

    def model(prompt, timeout=180.0):
        seen.append(prompt)
        return {"response": "Full rated capacity is reached at 10 percent overpressure [S1]."}

    monkeypatch.setattr(answer_mod, "_is_semantically_credible", lambda hit, question=None: False)
    monkeypatch.setattr(answer_mod, "claude_lane", lambda: False)
    monkeypatch.setattr(answer_mod, "_call_model", model)
    return seen


def test_w1_without_the_flag_a_weak_fit_is_refused_as_before(relief, weak):  # noqa: F811
    r = answer_mod.answer(PLAIN, tier="generated", allowed_document_ids=relief)
    assert r["answer_type"] == "insufficient_evidence"
    assert r["reason"] == "the closest matches were not a strong enough fit to answer confidently"
    assert weak == []  # refused unread: the fault


def test_w1_with_the_flag_the_model_reads_the_passages_and_the_answer_is_labelled(relief, weak):  # noqa: F811
    r = answer_mod.answer(PLAIN, tier="generated", allowed_document_ids=relief, label_weak_matches=True)
    assert r["answer_type"] == "generated", r.get("reason")
    assert len(weak) == 1
    assert r["weak_match"] is True
    assert answer_mod.WEAK_MATCH_NOTICE in r["notices"]
    assert "AI reading, to be checked" in answer_mod.WEAK_MATCH_NOTICE
    assert "not found in the held documents" in answer_mod.WEAK_MATCH_NOTICE


def test_w2_an_extract_question_and_a_missing_subject_still_refuse(relief, weak):  # noqa: F811
    r = answer_mod.answer(PLAIN, tier="extract", allowed_document_ids=relief, label_weak_matches=True)
    assert r["answer_type"] == "insufficient_evidence" and "weak_match" not in r
    absent = "At what overpressure must Inconel relief valves reach full rated capacity?"
    r = answer_mod.answer(absent, tier="generated", allowed_document_ids=relief, label_weak_matches=True)
    assert r["answer_type"] == "insufficient_evidence" and "weak_match" not in r
    assert weak == []
