"""How a technical query's reply is packed (blind CFC benchmark, 1 Dec 2026: 12-37 kept sources per query, 5 reached the model, and
the Claude app answered "insufficient evidence"): every kept passage reaches the packing step; the connected Claude app (USD 0) gets
its own larger budget; the paid Claude API keeps its ceiling; the local query lane gets its documented 8. Invented values only."""

from __future__ import annotations

from app import answer, chat_model, claude_host, verified_passages
from app import reasoning_provider as rp
from app.config import settings


class _Api(rp.ClaudeProvider):
    def __init__(self):  # a stand-in for the paid API's provider; never called
        pass


def _budget(monkeypatch, engine, reply=True):
    monkeypatch.setattr(chat_model, "provider", lambda preference=None: engine)
    token = answer._PREFERENCE.set(chat_model.TQ_DRAFT)
    try:
        if reply:
            with answer.query_reply():
                return answer.context_budget_for_lane()
        return answer.context_budget_for_lane()
    finally:
        answer._PREFERENCE.reset(token)


def test_the_connected_app_gets_its_own_budget_for_a_query_reply_and_the_paid_api_keeps_its_ceiling(
    monkeypatch,
):
    app = claude_host.HostProvider(claude_host.TECHNICAL_QUERY)
    got = _budget(monkeypatch, app)
    assert (got["lane"], got["passages"], got["chars"], got["tokens"]) == (
        "claude",
        settings.claude_app_context_passages,
        settings.claude_app_context_chars,
        settings.claude_app_context_tokens,
    )
    api = _budget(monkeypatch, _Api())
    assert (api["passages"], api["chars"], api["tokens"]) == (
        settings.claude_context_passages,
        settings.claude_context_chars,
        settings.claude_context_tokens,
    )
    assert (
        _budget(monkeypatch, app, reply=False)["passages"]
        == settings.claude_context_passages
    )  # chat: unchanged


def test_every_kept_passage_reaches_the_packing_step_of_a_query_reply(monkeypatch):
    seen = {}

    def fake(question, tier, document_id, limit, **kw):
        seen["limit"] = limit
        return {"answer_type": "insufficient_evidence"}

    monkeypatch.setattr(answer, "_answer", fake)
    hits = [{"id": f"h{i}", "text": "invented"} for i in range(12)]
    with verified_passages.given(hits):
        answer.answer(
            "Invented question?",
            tier="generated",
            allowed_document_ids=frozenset({"d1"}),
        )
    assert seen["limit"] == 12
    answer.answer(  # an ordinary answer: the one top-k, unchanged
        "Invented question?", tier="generated", allowed_document_ids=frozenset({"d1"})
    )
    assert seen["limit"] == answer.gate_candidates()


def test_a_clause_number_in_a_query_never_cuts_the_kept_passages_to_one_or_two(
    monkeypatch,
    tmp_path,
):
    """The chat rule 'a decimal in the question is a one-row lookup' must not apply to a reply from the engineer's kept passages."""
    import re

    from app import db

    monkeypatch.setattr(settings, "db_path", tmp_path / "packing.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    db.reset_connection()
    db.init_db()
    q = "Item 1: clause 7.1 of the invented specification requires what?"
    assert re.search(r"(?<![\w.])\d+\.\d+(?![\w.])", q)
    seen = {}
    real = answer.with_gating_passage
    monkeypatch.setattr(
        answer,
        "with_gating_passage",
        lambda hits, gate, n: seen.setdefault("n", n) and real(hits, gate, n),
    )
    monkeypatch.setattr(
        answer,
        "_call_model",
        lambda prompt, timeout=180.0: {"response": "INSUFFICIENT EVIDENCE"},
    )
    with db.connect() as conn:
        hits = verified_passages.hits_from_evidence(conn, [
            {"id": f"e{i}", "document_id": "d1", "page_start": 1, "page_end": 1, "exact_quote": f"Invented passage {i} on clause 7.1."}
            for i in range(9)])  # fmt: skip
    with (
        verified_passages.given(hits),
        answer.query_reply(),
    ):  # a query reply on the local lane: its documented 8
        answer.answer(q, tier="generated", allowed_document_ids=frozenset({"d1"}))
    assert seen.get("n", 0) == answer.QUERY_REPLY_PASSAGES


def _claude_query(monkeypatch, tmp_path, replies, call=None, engine=None):
    from app import db

    monkeypatch.setattr(settings, "db_path", tmp_path / "corr.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    db.reset_connection()
    db.init_db()
    chosen = engine or claude_host.HostProvider(claude_host.TECHNICAL_QUERY)
    monkeypatch.setattr(chat_model, "provider", lambda preference=None: chosen)
    prompts = []

    def fake(prompt, timeout=180.0):
        prompts.append(prompt)
        if call is not None:
            return call(prompt, len(prompts))
        return {
            "response": replies[min(len(prompts), len(replies)) - 1],
            "model": "claude (through MCP) invented",
            "done_reason": "stop",
        }

    monkeypatch.setattr(answer, "_call_model", fake)
    with db.connect() as conn:
        hits = verified_passages.hits_from_evidence(conn, [
            {"id": "e1", "document_id": "d1", "page_start": 1, "page_end": 1,
             "exact_quote": "The invented pipe shall be buried at a depth of not less than one metre below grade."}])  # fmt: skip
    token = answer._PREFERENCE.set(chat_model.TQ_DRAFT)
    try:
        with verified_passages.given(hits), answer.query_reply():
            result = answer.answer("What is the burial depth?", tier="generated", allowed_document_ids=frozenset({"d1"}),
                                   model=chat_model.TQ_DRAFT)  # fmt: skip
    finally:
        answer._PREFERENCE.reset(token)
    return result, prompts


def test_a_claude_query_reply_whose_quotes_all_fail_gets_one_correction_under_the_same_check(
    monkeypatch, tmp_path
):
    bad = 'The pipe is buried two metres deep [S1 "buried at a depth of two metres"].'
    good = 'The pipe is buried at least one metre below grade [S1 "buried at a depth of not less than one metre below grade"].'
    result, prompts = _claude_query(monkeypatch, tmp_path, [bad, good])
    assert (
        len(prompts) == 2
        and "CORRECTION NEEDED" in prompts[1]
        and "buried at a depth of two metres" in prompts[1]
    )
    assert (
        result["answer_type"] == "generated"
        and "one metre" in result["answer"]
        and "two metres" not in result["answer"]
    )


def test_a_correction_that_still_fails_keeps_the_refusal_and_is_tried_only_once(
    monkeypatch, tmp_path
):
    bad = 'The pipe is buried two metres deep [S1 "buried at a depth of two metres"].'
    result, prompts = _claude_query(monkeypatch, tmp_path, [bad, bad, bad])
    assert len(prompts) == 2  # bounded: one correction
    assert result["answer_type"] == "insufficient_evidence" and result["answer"] is None


BAD = 'The pipe is buried two metres deep [S1 "buried at a depth of two metres"].'


def test_a_failed_correction_call_keeps_the_first_honest_refusal(monkeypatch, tmp_path):
    def flaky(prompt, n):
        if n == 2:
            raise claude_host.HostRefused(
                "claude_mcp: the connected Claude app did not answer in time"
            )
        return {
            "response": BAD,
            "model": "claude (through MCP) invented",
            "done_reason": "stop",
        }

    result, prompts = _claude_query(monkeypatch, tmp_path, [], call=flaky)
    assert len(prompts) == 2 and result["answer_type"] == "insufficient_evidence"
    assert "could be found on the page" in result["reason"]


def test_the_correction_is_only_asked_of_the_connected_claude_app(
    monkeypatch, tmp_path
):
    result, prompts = _claude_query(monkeypatch, tmp_path, [BAD, BAD], engine=_Api())
    assert (
        len(prompts) == 1 and result["answer_type"] == "insufficient_evidence"
    )  # the paid API lane: no second call
