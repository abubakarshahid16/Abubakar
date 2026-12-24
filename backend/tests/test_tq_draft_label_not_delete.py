"""A technical-query reply's quote check LABELS a sentence it cannot confirm, never deletes it (independent TQ benchmark, round 8,
15 Dec 2026: 12 to 16 sentences cut per draft, headings left without their titles, stray fragments, one item without its answer), and
the reply prompt asks Claude for its recommended position per item and who resolves an open point, which code never strips or
replaces (REVIEW.md: code never asserts COMPANY's position). Every label and every open AI recommendation holds approval, each with its
own reason. Invented values only (TQ-90012, ZQ codes); no model.
"""

from __future__ import annotations

import json
import time

import pytest

from app import answer as A
from app import technical_query_auto as auto
from app import technical_query_position as position
from app import technical_query_reply_checks as RC
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - a throwaway database for the whole-lane test
)

P = [
    {"text": "The ZQ-17 valve body shall be rated Class 300 and hydrotested at 51 barg. Set pressure 15.5 barg. "
             "The ZQ-17 body shall not be made from grey cast iron.", "document_id": "d1"},
    {"text": "Coating shall follow system ZQ-C4 for all buried items.", "document_id": "d2"},
]  # fmt: skip
REPLY = (
    "**1. Valve rating.** COMPANY accepts the rating [S1 \"rated Class 300\"]. "
    'The test pressure is [S1 "hydrotested at 75 barg"].\n'
    '**2. Coating.** It names [S2 "system ZQ-C9"], as stated in [S2 "buried coating rules"].\n'
    "The contractor shall submit the ZQ ITP within 14 days."
)
Q, NS, U = A.QUERY_QUOTE_LABEL, A.QUERY_NO_SOURCE_LABEL, A.QUERY_UNCONFIRMED


def _check(text: str, **kw):
    dropped: list[dict] = []
    clean, verification, _claims, removed = A.verify_claims(text, P, question="TQ-90012", dropped=dropped, **kw)
    return clean, verification, removed, dropped


def _labels(text: str) -> int:
    return sum(text.count(label) for label in A.QUERY_LABELS) + text.count("quote not found in the source")


def test_a_failed_sentence_is_kept_labelled_with_its_heading_and_listed_for_the_team():
    clean, verification, removed, dropped = _check(REPLY, label_failed=True)
    lines = clean.splitlines()
    assert lines[0].startswith("**1. Valve rating.** COMPANY accepts the rating")  # a heading with nothing checkable: as written
    assert lines[1].startswith("**2. Coating.** ")
    assert f"The test pressure is hydrotested at 75 barg {Q}." in clean  # the quote's words kept, unquoted, no [Sn], one label
    assert f"It names system ZQ-C9 {Q}." in clean and "as stated in" not in clean  # the evidence citation goes with its lead-in
    assert f"The contractor shall submit the ZQ ITP within 14 days {NS}." in clean
    assert '"hydrotested at 75 barg"' not in clean and "“hydrotested" not in clean
    assert "COMPANY accepts the rating “rated Class 300” [S1]." in clean  # verified: unchanged
    assert verification["verified"] == 1 and verification["total"] == 4 and removed == 0
    kept = [d for d in dropped if d.get("kept")]
    assert len(kept) == 3 and any('[S1 "hydrotested at 75 barg"]' in d["text"] for d in kept) and all(d["why"] for d in kept)


def test_plant_without_the_switch_the_old_deletion_shows_so_the_test_can_fail():
    """Plant: the same reply checked the old way (chat callers, `label_failed` off) loses those sentences."""
    clean, _v, removed, dropped = _check(REPLY)
    assert _labels(clean) == 0 and "hydrotested" not in clean and removed >= 3
    assert not any(d.get("kept") for d in dropped)


def test_a1_a_heading_with_a_figure_is_checked_and_labelled_not_passed_through():
    clean, verification, removed, dropped = _check("**3. Set pressure 16 barg is accepted by COMPANY**", label_failed=True)
    assert clean == f"**3. Set pressure 16 barg is accepted by COMPANY** {NS}" and removed == 0
    assert verification["total"] == 1 and not verification["verified"] and [d for d in dropped if d.get("kept")]


@pytest.mark.parametrize("text, want", [
    ('It lists [S1 "pump ZQ-A"], [S1 "pump ZQ-B"] and [S2 "pump ZQ-C"].', f"It lists pump ZQ-A, pump ZQ-B and pump ZQ-C {Q}."),
    # "made from" is part of the sentence (#2258), never a lead-in: the words stay
    ('The ZQ-17 body shall not be made from [S1 "grey cast iron"] and is rated 400 [S1 "rated Class 300"].',
     f"The ZQ-17 body shall not be made from grey cast iron and is rated 400 {U}."),
    ('The coating is system ZQ-C4 for buried items [S9 "system ZQ-C4"].', f"The coating is system ZQ-C4 for buried items {U}."),
])  # fmt: skip
def test_a2_a3_one_label_no_stray_punctuation_no_duplicated_words(text, want):
    clean, *_ = _check(text, label_failed=True)
    assert clean == want and _labels(clean) == 1 and ",," not in clean and "and." not in clean
    assert "grey cast iron grey" not in clean and "not found" not in clean


def test_a3_a_quote_that_is_in_its_source_is_never_called_not_found():
    # its quote stands on the page; the sentence fails for its figure: labelled for that, never for the quote
    clean, *_ = _check('The ZQ-17 body is hydrotested at 87 barg [S1 "rated Class 300"].', label_failed=True)
    assert Q not in clean and U in clean and _labels(clean) == 1


def test_b1_a_quote_standing_alone_is_a_sentence_never_a_loose_fragment():
    assert _check('- [S1 "rated Class 900 only"]', label_failed=True)[0] == f"- rated Class 900 only {Q}."
    assert _check('[S1 "rated Class 300"]', label_failed=True)[0] == "“rated Class 300” [S1]."


@pytest.mark.parametrize("text, want", [
    ("Accepted [S9]", f"Accepted {U}"),
    ("- **Decision:** accepted [S9].", f"- **Decision:** accepted {U}."),
])  # fmt: skip
def test_b2_a_one_word_decision_is_kept_with_its_heading(text, want):
    assert _check(text, label_failed=True)[0] == want


def test_a4_an_unsourced_position_is_labelled_and_the_ai_recommendation_is_kept_as_written():
    assert _check("COMPANY accepts the proposal.", label_failed=True)[0] == f"COMPANY accepts the proposal {NS}."
    # an AI recommendation is checked like any position: deleting its opening words never leaves an unlabelled figure
    rec = "AI recommendation, to be checked: COMPANY accepts 16 barg."
    assert _check(rec, label_failed=True)[0] == f"AI recommendation, to be checked: COMPANY accepts 16 barg {NS}."
    bare = "AI recommendation, to be checked: COMPANY accepts the proposal."
    assert _check(bare, label_failed=True)[0] == f"AI recommendation, to be checked: COMPANY accepts the proposal {NS}."
    assert _check("COMPANY accepts the proposal.")[0] == "COMPANY accepts the proposal."  # chat: unchanged


@pytest.mark.parametrize("text, want", [
    ("**Not accepted**", f"**Not accepted** {NS}"),
    ("The request is rejected.", f"The request is rejected {NS}."),
    ("Accepted.", f"Accepted {NS}."),
    ("Not accepted; the contractor shall resubmit the ZQ sheet.", f"Not accepted; the contractor shall resubmit the ZQ sheet {NS}."),
    ("The contractor accepted the terms in the email.", "The contractor accepted the terms in the email."),  # not a position
])  # fmt: skip
def test_a_bare_position_without_company_is_a_position(text, want):
    assert _check(text, label_failed=True)[0] == want
    assert "ZQ" in text or _check(text)[0] == text  # chat: unchanged (a code with no source is removed there, as before)


def test_the_label_is_never_doubled_and_bold_closes_after_it():
    assert A._with_query_label(f"Text {U}.") == f"Text {U}."
    assert A._with_query_label("**Bold text.**", Q) == f"**Bold text {Q}.**"
    assert A._with_query_label("No stop") == f"No stop {U}"


def test_a5_each_hold_has_its_own_reason_in_the_refusal_and_on_the_item():
    def reasons(answer: str) -> list[str]:
        out = auto.approval_reasons({"answer": answer})
        assert auto.MARKED_REASON not in out  # a label with its own reason is not counted a second time (24 Dec 2026)
        return out

    assert reasons(f"Text {Q}.") == [auto.QUOTE_REASON] and auto.QUOTE_REASON == auto.FALSE_QUOTE_MARK
    assert reasons(f"Text {NS}.") == [auto.NO_SOURCE_REASON]
    assert reasons(f"Text {U}.") == [auto.UNCONFIRMED_REASON]
    assert reasons("AI recommendation, to be checked: COMPANY accepts it.") == [auto.RECOMMENDATION_REASON]
    assert reasons("Text (No Source  given for this – to be checked).") == [auto.NO_SOURCE_REASON]  # retyped by a person
    assert reasons("Text (quote not in the source - to be checked).") == [auto.QUOTE_REASON]  # the older label still holds
    assert reasons("COMPANY accepts it [S1].") == []
    # any other "to be checked", in any case and punctuation, holds too
    for left in ("Text [To Be Checked].", "Text - to  be checked", "TO BE CHECKED: the rating."):
        assert auto.approval_reasons({"answer": left}) == [auto.MARKED_REASON]
    assert len({auto.QUOTE_REASON, auto.NO_SOURCE_REASON, auto.UNCONFIRMED_REASON, auto.RECOMMENDATION_REASON}) == 4


def test_a5_the_approval_refusal_names_the_real_reasons(monkeypatch):
    from app import technical_queries as tq

    draft = {"id": "d1", "answer": f"AI recommendation, to be checked: COMPANY accepts it {NS}.", "model": "m"}
    current = {"status": "awaiting_review", "drafts": [draft], "evidence": []}
    monkeypatch.setattr(tq, "_require_cited", lambda _c: None)
    monkeypatch.setattr(tq, "get", lambda *a, **k: current)
    with pytest.raises(ValueError) as err:
        tq.decide("q1", "approve", "u1", None, "d1", "u1", False, False, reviewer=True)
    said = str(err.value)
    assert auto.NO_SOURCE_REASON in said and auto.RECOMMENDATION_REASON in said and auto.QUOTE_REASON not in said
    assert "A point is still marked to be checked." not in said


def test_the_team_marks_list_every_kept_sentence_and_the_open_recommendation():
    points = [{"text": 'The test pressure is [S1 "hydrotested at 75 barg"].', "why": "quoted words not found on the cited page"}]
    answer = f"AI recommendation, to be checked: COMPANY accepts it.\nThe test pressure is hydrotested at 75 barg {Q}."
    marks = auto.reply_marks({"answer": answer, "unconfirmed_points": points}, None)
    kept = next(m for m in marks if m.startswith(RC.UNCONFIRMED_MARK))
    assert "1 sentence of the AI's reply" in kept and points[0]["text"] in kept and "cannot be approved" in kept
    rec = next(m for m in marks if m.startswith(auto.RECOMMENDATION_MARK))
    assert "1 point of this reply" in rec and auto.RECOMMENDATION_REASON in rec
    assert RC.unconfirmed_mark([]) is None
    draft = {"model": "m", "answer": answer, "unresolved_json": json.dumps(marks)}
    stored = auto.stored_reply_marks(draft)
    assert any(m.startswith(RC.UNCONFIRMED_MARK) for m in stored) and any(m.startswith(auto.RECOMMENDATION_MARK) for m in stored)
    assert all(label.count('"') == 0 and "not found" not in label for label in A.QUERY_LABELS)


def test_the_whole_answer_lane_keeps_and_lists_inside_a_query_reply_only(storage, monkeypatch):  # noqa: F811
    import contextlib

    from app import verified_passages

    hits = [{"chunk_id": f"evidence:{n}", "document_id": p["document_id"], "filename": p["document_id"], "section": "",
             "page_start": 1, "page_end": 1, "locator": None, "text": p["text"], "score": 1.0, "rrf": 1.0, "rerank_score": None,
             "identifier_hits": [], "text_source": "extracted"} for n, p in enumerate(P, 1)]  # fmt: skip
    monkeypatch.setattr(A, "claude_lane", lambda: True)
    monkeypatch.setattr(A, "_call_model", lambda prompt, timeout=180.0: {"response": REPLY, "model": "synthetic"})
    monkeypatch.setattr("app.answer_correction.corrected", lambda *a, **k: None)

    def run(query: bool) -> dict:
        with verified_passages.given(hits), (A.query_reply() if query else contextlib.nullcontext()):
            return A.answer("TQ-90012 valve rating and coating", tier="generated", allowed_document_ids=frozenset({"d1", "d2"}))

    got = run(True)
    assert got.get("answer_type") == "generated", got.get("reason")
    assert Q in got["answer"] and "Valve rating" in got["answer"] and got["claims_removed"] == 0
    assert len(got["unconfirmed_points"]) == 3
    chat = run(False)
    assert _labels(chat.get("answer") or "") == 0 and not chat.get("unconfirmed_points")


# ---- 2. the position: asked of Claude, never stripped, never inserted by code


def test_the_reply_prompt_asks_for_a_recommended_position_and_who_resolves_it():
    with A.query_reply():
        fitted = " ".join(A._fit(A.SYSTEM_PROMPT).split())
    assert A.AI_RECOMMENDATION in fitted and "never leave the request without one" in fitted
    assert "say who resolves it" in fitted and "say who decides it" in fitted
    assert "COMPANY's position is to be confirmed" not in fitted  # the stand-in that left positions open
    assert A._fit(A.SYSTEM_PROMPT) == A.SYSTEM_PROMPT  # chat unchanged


def test_code_keeps_the_ai_recommended_position_and_never_writes_one_itself():
    shown = [{"document_id": "d1", "page_start": 1, "page_end": 1, "text": P[0]["text"]}]
    passages = [{"id": "e1", "document_id": "d1", "page_start": 1, "page_end": 1, "exact_quote": P[0]["text"]}]
    reply = ("1. AI recommendation, to be checked: COMPANY accepts the ZQ-17 rating as “rated Class 300” [S1]. "
             "The hydrotest value stays open: the contractor resolves it by submitting the ZQ test procedure.")
    result = {"answer": reply, "cited": [1], "passages": shown, "model": "synthetic"}
    out, citations, _advice, fault = auto.checked_reply(result, passages, "TQ-90012", label_quotes=True)
    assert fault is None and citations is not None
    assert out["answer"] == reply  # kept word for word: nothing stripped or softened
    assert position.POSITION_LINE not in out["answer"]  # code never inserts COMPANY's position


# ---- timing (REVIEW.md, 8 Dec 2026): every new pattern on 50,000 spaces + "x"


@pytest.mark.parametrize("text", [
    " " * 50_000 + "x", "(" + " " * 50_000 + "x", "as per" + " " * 50_000 + 'x [S1 "a b c"]',
    "AI recommendation" + " " * 50_000 + "x", "AI recommendation," + " ," * 25_000 + "x", "(no source given for this" + " " * 50_000 + "x",
    "COMPANY" + " " * 50_000 + "x", "- " + " " * 50_000 + "x", "The request is" + " " * 50_000 + "x", "not" + " " * 50_000 + "x",
    "to be" + " " * 50_000 + "x", "AI recommendation, to be checked:" + " " * 50_000 + "x",
])  # fmt: skip
def test_new_patterns_are_linear_on_long_runs_of_spaces(text):
    t0 = time.perf_counter()
    auto.approval_reasons({"answer": text})
    A._with_query_label(text)
    A._query_kept(text, "x")
    A.verify_claims(text, P, question="TQ-90012", label_failed=True)
    assert time.perf_counter() - t0 < 2.0


def test_a5_the_screen_hold_and_the_refusal_say_the_same_words(monkeypatch):
    """Parity: `ready()['approval_hold']` (the screen shows it before the press) is the decision's own refusal."""
    from app import technical_queries as tq

    draft = {"id": "d1", "answer": f"Accepted {NS}.", "model": "m", "unresolved_json": "[]", "citations_json": "[]"}
    item = {"id": "q1", "status": "awaiting_review", "drafts": [draft], "evidence": [], "question": "TQ-90012 invented question"}
    shown = auto.ready(item)["approval_hold"]
    monkeypatch.setattr(tq, "_require_cited", lambda _c: None)
    monkeypatch.setattr(tq, "get", lambda *a, **k: item)
    with pytest.raises(ValueError) as err:
        tq.decide("q1", "approve", "u1", None, "d1", "u1", False, False, reviewer=True)
    assert shown == str(err.value) == auto.approval_refusal(draft, item)
    assert auto.NO_SOURCE_REASON in shown and auto.MARKED_REASON not in shown


def test_a_label_with_its_own_hold_is_not_counted_twice():
    from app import answer as A

    for label, reason in ((A.QUERY_NO_SOURCE_LABEL, auto.NO_SOURCE_REASON), (A.QUERY_UNCONFIRMED, auto.UNCONFIRMED_REASON),
                          (A.QUERY_POSITION_LABEL, auto.POSITION_LABEL_REASON)):
        assert auto.approval_reasons({"answer": f"The invented lid is blue {label}."}) == [reason]
        assert auto.approval_reasons({"answer": f"The invented lid is blue {label}. The rim is to be checked."}) == [reason, auto.MARKED_REASON]


@pytest.mark.parametrize("text, asked", [
    ("Please submit the invented data sheet for TP-9A/B.", True),
    ("2. Please provide the lid drawing.", True),
    ("Please confirm the lid is not needed.", False),
    ("Please submit the sheet showing 900 mm clearance.", False),
    ("Please note the lid shall be blue.", False),
    ("Please state why the lid is rejected.", False),
    ("The lid drawing.", False),
])
def test_a_plain_request_to_the_contractor_is_not_asked_for_a_source(text, asked):
    assert A.asks_contractor(text) is asked
