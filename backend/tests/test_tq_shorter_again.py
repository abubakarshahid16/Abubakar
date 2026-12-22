"""A query letter that is too long is written once more, and kept only when nothing is lost (invented words only)."""

import pytest

from app import agentic_rag, answer
from app import answer_shorter as S
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - a throwaway database for the whole-lane test
)

LONG = (
    "**Company evaluation**\nThere is no conflict between Schedule Q and WID-L-001 [S1 \"shall be 40 bar\"]. The design pressure is 40 bar. "
    "The Licensor confirms it. " + "It goes on and on about the same thing. " * 40
    + "\n\n**Resolution / instruction**\n- The contractor shall follow clause 7.2.1 at no additional cost.\n\n**Basis**\n- WID-L-001 [S1 \"shall be 40 bar\"]"
)
SHORT = (
    "**Company evaluation**\nThere is no conflict between Schedule Q and WID-L-001: the design pressure is 40 bar and the Licensor confirms it "
    "[S1 \"shall be 40 bar\"].\n\n**Resolution / instruction**\n- The contractor shall follow clause 7.2.1 at no additional cost.\n\n**Basis**\n- WID-L-001 [S1 \"shall be 40 bar\"]"
)


def test_only_a_long_or_badly_marked_letter_is_asked_for_again():
    assert S.words(LONG) > S.LONGEST > S.words(SHORT)
    assert "words" in S.reason(LONG, []) and S.reason(SHORT, []) is None
    assert "no source mark" in S.reason(SHORT, [{"kept": True}] * 4) and S.reason(SHORT, [{"kept": False}] * 9) is None


def test_the_shorter_letter_is_kept_when_nothing_is_lost():
    assert S.lost(LONG, SHORT) == [] and S.better(LONG, [], SHORT, [], 1)
    assert not S.better(LONG, [], SHORT, [], 0) and not S.better(LONG, [], SHORT, [{"kept": True}], 1)
    assert not S.better(SHORT, [], SHORT, [], 1)


@pytest.mark.parametrize(("old", "new", "gone"), [
    ("40 bar and", "high and", "40 bar"), ("the Licensor", "the other side", "Licensor"), ("7.2.1", "7.2", "7.2.1"),
    ("no conflict", "a conflict", "no conflict"), (" at no additional cost", "", "no cost or time"), ("40 bar and", "140 bar and", "40 bar"),
])  # fmt: skip
def test_a_shorter_letter_that_loses_or_turns_something_is_not_kept(old, new, gone):
    second = SHORT.replace(old, new).replace('[S1 "shall be 40 bar"]', "")
    assert gone in S.lost(LONG, second) and not S.better(LONG, [], second, [], 1)


def test_the_app_is_told_what_must_stay():
    prompt = S.prompt_for("P", LONG, "It is long.")
    assert prompt.startswith("P") and all(w in prompt for w in ("40 bar", "7.2.1", "Licensor", "WID-L-001", "It is long."))


def test_a_picture_in_a_requests_messages_is_never_counted_as_text():
    picture = {"type": "image", "source": {"type": "base64", "data": "x" * 100_000}}
    messages = ({"role": "user", "content": [{"type": "tool_result", "content": [picture]}]},)
    assert agentic_rag.text_size(messages) < 500


@pytest.mark.parametrize(("second", "used"), [(SHORT, True), (SHORT.replace("40 bar", "41 bar"), False), ("", False), (RuntimeError("invented"), False), (LONG, False)])
def test_the_long_letter_is_asked_for_once_more_and_a_worse_one_is_never_used(storage, monkeypatch, second, used):  # noqa: F811
    from app import chat_model, verified_passages
    from app.claude_host import HostProvider

    asked = []

    def call(prompt, *_a, **_k):
        asked.append(prompt)
        said = LONG if len(asked) == 1 else second
        if isinstance(said, Exception):
            raise said
        return {"response": said, "done_reason": "stop", "model": "invented"}

    monkeypatch.setattr(answer, "_call_model", call)
    monkeypatch.setattr(answer, "claude_lane", lambda: True)
    monkeypatch.setattr(chat_model, "provider", lambda *_a: HostProvider.__new__(HostProvider))
    given = [{"chunk_id": "evidence:1", "document_id": "d1", "filename": "d1", "section": "", "page_start": 1, "page_end": 1, "locator": None,
              "text": "WID-L-001 clause 7.2.1: the design pressure shall be 40 bar for the invented widget.", "score": 1.0, "rrf": 1.0,
              "rerank_score": None, "identifier_hits": [], "text_source": "extracted"}]  # fmt: skip
    with verified_passages.given(given), answer.query_reply():
        out = answer.answer("design pressure of the widget", tier="generated", allowed_document_ids=frozenset({"d1"}))
    assert len(asked) == 2 and out["answer_type"] == "generated", out.get("reason")
    assert ("on and on" not in out["answer"]) == used and "40 bar" in out["answer"] and "41 bar" not in out["answer"]
    assert "WRITE THE SAME REPLY AGAIN" in asked[1]


def test_what_must_stay_is_a_short_and_whole_list():
    text = (
        "**Company evaluation**\nUnder clause 7.2.9, the Licensor and the Vendor Data Book give 852,606.8 kg and 40 bar in tag 3415-P-001 to the MSDS and "
        "MSDSs of 89, the item 0077 ties to Schedule Q. COMPANY and CONTRACTOR agree at -29 \u00b0C within 14 days.\n\n"
        "**Resolution / instruction**\n- Follow clause 5.3.\n\n**Basis**\n- WID-9"
    )
    assert set(S.facts(text)) == {"852,606.8 kg", "40 bar", "-29 \u00b0C", "14 days", "3415-P-001", "Licensor", "Vendor Data Book", "MSDS", "5.3"}
    assert "MSDS" not in S.lost(text, text.replace("MSDS and MSDSs", "MSDSs")) and S.lost(text, text) == []
