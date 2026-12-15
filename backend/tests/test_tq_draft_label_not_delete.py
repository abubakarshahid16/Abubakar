"""A technical-query reply's quote check LABELS a sentence it cannot confirm, never deletes it (independent TQ benchmark, round 8,
15 Dec 2026: 12 to 16 sentences cut per draft, headings left without their titles, stray fragments, one item without its answer), and
the reply prompt asks Claude for its recommended position per item and who resolves an open point, which code never strips or
replaces (REVIEW.md: code never asserts COMPANY's position). Invented values only (TQ-90012, ZQ codes); no model.
"""

from __future__ import annotations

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
    {"text": "The ZQ-17 valve body shall be rated Class 300 and hydrotested at 51 barg.", "document_id": "d1"},
    {"text": "Coating shall follow system ZQ-C4 for all buried items.", "document_id": "d2"},
]
REPLY = (
    '**1. Valve rating (TQ-90012 item 1).** COMPANY accepts the rating [S1 "rated Class 300"]. '
    'The test pressure is [S1 "hydrotested at 75 barg"].\n'
    '**2. Coating.** It names [S2 "system ZQ-C9"], as stated in [S2 "buried coating rules"].\n'
    "The contractor shall submit the ZQ ITP within 14 days."
)
L = A.QUERY_UNCONFIRMED


def _check(text: str, **kw):
    dropped: list[dict] = []
    clean, verification, _claims, removed = A.verify_claims(text, P, question="TQ-90012", dropped=dropped, **kw)
    return clean, verification, removed, dropped


def test_a_failed_sentence_is_kept_labelled_with_its_heading_and_listed_for_the_team():
    clean, verification, removed, dropped = _check(REPLY, label_failed=True)
    lines = clean.splitlines()
    # headings keep their titles, as written, with no label
    assert lines[0].startswith("**1. Valve rating (TQ-90012 item 1).** COMPANY accepts the rating")
    assert lines[1].startswith("**2. Coating.** ")
    # the failed sentence keeps its words; the unconfirmed quote is plain words, no quotation marks, no [Sn]; the label in place
    assert f"The test pressure is hydrotested at 75 barg {L}." in clean
    assert f"It names system ZQ-C9 {L}." in clean and "as stated in" not in clean  # the lead-in goes with its evidence citation
    assert f"The contractor shall submit the ZQ ITP within 14 days {L}." in clean
    assert '"hydrotested at 75 barg"' not in clean and "“hydrotested" not in clean
    # the verified sentence is unchanged
    assert "COMPANY accepts the rating “rated Class 300” [S1]." in clean
    # counted: never verified, never "removed"
    assert verification["verified"] == 1 and verification["total"] == 4 and removed == 0
    # the team's list: each failed sentence as the AI wrote it, with its reason
    kept = [d for d in dropped if d.get("kept")]
    assert len(kept) == 3 and any('[S1 "hydrotested at 75 barg"]' in d["text"] for d in kept)
    assert all(d["why"] for d in kept)


def test_plant_without_the_switch_the_old_deletion_shows_so_the_test_can_fail():
    """Plant: the same reply checked the old way (chat callers, `label_failed` off) loses those sentences and a heading."""
    clean, _v, removed, dropped = _check(REPLY)
    assert L not in clean and "hydrotested" not in clean and "Valve rating" not in clean and removed >= 3
    assert not any(d.get("kept") for d in dropped)


def test_a_quote_that_is_part_of_the_sentence_keeps_its_words_and_no_stray_punctuation():
    text = 'It lists [S1 "pump ZQ-A"], [S1 "pump ZQ-B"] and [S2 "pump ZQ-C"].'
    clean, *_ = _check(text, label_failed=True)
    assert clean == f"It lists pump ZQ-A, pump ZQ-B and pump ZQ-C {L}."
    assert ",," not in clean and "and." not in clean


def test_a_source_number_that_does_not_exist_is_labelled_not_deleted():
    clean, verification, removed, _d = _check('The coating is system ZQ-C4 for buried items [S9 "system ZQ-C4"].', label_failed=True)
    assert clean == f"The coating is system ZQ-C4 for buried items {L}." and removed == 0 and not verification["verified"]


def test_the_label_is_never_doubled_and_bold_closes_after_it():
    assert A._with_query_label(f"Text {L}.") == f"Text {L}."
    assert A._with_query_label("**Bold text.**") == f"**Bold text {L}.**"
    assert A._with_query_label("No stop") == f"No stop {L}"


def test_the_team_mark_lists_every_kept_sentence_and_the_label_holds_approval():
    points = [{"text": 'The test pressure is [S1 "hydrotested at 75 barg"].', "why": "quoted words not found on the cited page"}]
    marks = auto.reply_marks({"answer": f"The test pressure is hydrotested at 75 barg {L}.", "unconfirmed_points": points}, None)
    mark = next(m for m in marks if m.startswith(RC.UNCONFIRMED_MARK))
    assert "1 sentence of the AI's reply" in mark and points[0]["text"] in mark and "cannot be approved" in mark
    assert RC.unconfirmed_mark([]) is None
    # the mark is read back with the draft; the label in the reply holds approval (rule 4: never final without a person)
    draft = {"model": "m", "answer": f"The test pressure is hydrotested at 75 barg {L}.", "unresolved_json": __import__("json").dumps(marks)}
    assert any(m.startswith(RC.UNCONFIRMED_MARK) for m in auto.stored_reply_marks(draft))
    assert auto.labelled_quotes_open(draft)
    assert auto.labelled_quotes_open({"answer": "Text (Not Confirmed in the  Sources \u2013 to be checked)."})  # retyped by a person
    assert not auto.labelled_quotes_open({"answer": "Text with no label."})
    assert L.count('"') == 0 and "not found" not in L


def test_the_whole_answer_lane_keeps_and_lists_inside_a_query_reply_only(storage, monkeypatch):  # noqa: F811
    from app import verified_passages

    hits = [{"chunk_id": f"evidence:{n}", "document_id": p["document_id"], "filename": p["document_id"], "section": "",
             "page_start": 1, "page_end": 1, "locator": None, "text": p["text"], "score": 1.0, "rrf": 1.0, "rerank_score": None,
             "identifier_hits": [], "text_source": "extracted"} for n, p in enumerate(P, 1)]  # fmt: skip
    monkeypatch.setattr(A, "claude_lane", lambda: True)
    monkeypatch.setattr(A, "_call_model", lambda prompt, timeout=180.0: {"response": REPLY, "model": "synthetic"})
    monkeypatch.setattr("app.answer_correction.corrected", lambda *a, **k: None)

    def run(query: bool) -> dict:
        with verified_passages.given(hits), (A.query_reply() if query else __import__("contextlib").nullcontext()):
            return A.answer("TQ-90012 valve rating and coating", tier="generated",
                            allowed_document_ids=frozenset({"d1", "d2"}))

    got = run(True)
    assert got.get("answer_type") == "generated", got.get("reason")
    assert L in got["answer"] and "Valve rating" in got["answer"] and got["claims_removed"] == 0
    assert len(got["unconfirmed_points"]) == 3
    chat = run(False)
    assert L not in (chat.get("answer") or "") and not chat.get("unconfirmed_points")


# ---- 2. the position: asked of Claude, never stripped, never inserted by code


def test_the_reply_prompt_asks_for_a_recommended_position_and_who_resolves_it():
    with A.query_reply():
        fitted = " ".join(A._fit(A.SYSTEM_PROMPT).split())
    assert "AI recommendation, to be checked:" in fitted and "never leave the request without one" in fitted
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


@pytest.mark.parametrize("text", [" " * 50_000 + "x", "(" + " " * 50_000 + "x", "as per" + " " * 50_000 + 'x [S1 "a b c"]'])
def test_new_patterns_are_linear_on_long_runs_of_spaces(text):
    t0 = time.perf_counter()
    auto.labelled_quotes_open({"answer": text})
    A._with_query_label(text)
    A._query_kept(text)
    A.verify_claims(text, P, question="TQ-90012", label_failed=True)
    assert time.perf_counter() - t0 < 2.0
