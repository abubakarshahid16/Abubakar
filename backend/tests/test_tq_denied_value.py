"""A query reply that says a value is not stated is read against the sources it was given (score of 22 Dec 2026). Invented values."""

import pytest

from app import answer, answer_correction, answer_denials
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - a throwaway database for the whole-lane test
)


HOT_WASH = {"document_id": "d1", "text": "7.3 Hot-wash of vessels. The vessel is checked for hot wash at 131 \u00b0C with an external pressure of 0.4 barg."}
OTHER = {"document_id": "d2", "text": "The pump casing is rated for 16 bar at 60 \u00b0C."}


@pytest.mark.parametrize("sentence, quantity", [
    ("The contract states no pressure or temperature for the hot-wash.", "pressure and temperature"),
    ("The hot-wash temperature is not given in the contract.", "temperature"),
    ("The specification does not specify a hot-wash pressure.", "pressure"),
    ("No temperature for the hot-wash is stated.", "temperature"),
    ("The contract is silent on the hot-wash temperature.", "temperature"),
    ("AI recommendation, to be checked: the contract states no temperature for the hot-wash (clause not checked).", "temperature"),
    ("AI recommendation, to be checked: the contract states no temperature for the washing.", "temperature"),
])
def test_a_denial_beside_a_source_that_prints_the_value_is_found(sentence, quantity):
    found = answer_denials.denied(f"COMPANY agrees. {sentence}", [OTHER, {**HOT_WASH, "text": HOT_WASH["text"] + " Washing at 131 \u00b0C."}])
    assert [(d["text"], d["quantity"], d["sources"]) for d in found] == [(sentence, quantity, [2])]


@pytest.mark.parametrize("sentence", [
    "The hot-wash temperature is 131 \u00b0C.",  # no denial
    "The contract states no colour for the hot-wash.",  # no quantity
    "The contract states no voltage for the hot-wash.",  # no such value printed
    "The contract states no temperature for the acid-flush.",  # another subject
    "The contract states no temperature for it.",  # names no subject
    "The hot-wash temperature is 131 \u00b0C, and no material is specified for it.",  # gives the value, denies something else
    "The contract does not specify who confirms the hot-wash temperature.",
    "If the hot-wash temperature is not given in the vendor data, ask for it.",
])
def test_a_denial_no_source_speaks_against_is_left_alone(sentence):
    assert answer_denials.denied(sentence, [OTHER, HOT_WASH]) == []


FIRST = 'COMPANY agrees [S1 "checked for hot wash"]. The contract states no temperature for the hot-wash.'
SECOND = 'COMPANY agrees [S1 "checked for hot wash"]. The hot-wash temperature is 131 \u00b0C [S1 "hot wash at 131 \u00b0C"].'


OMITS = 'COMPANY agrees [S1 "checked for hot wash"].'  # says nothing any more about what was denied
LOSES = 'The hot-wash temperature is 131 \u00b0C, see the source.'  # the confirmed point is gone


@pytest.mark.parametrize("second, answered", [(SECOND, True), (FIRST, False), ("I cannot say.", False), (OMITS, False), (LOSES, False),
                                              ({"response": SECOND, "done_reason": "length"}, False), (RuntimeError("invented"), False)])
def test_the_app_is_asked_once_more_and_a_worse_second_reply_is_never_used(storage, monkeypatch, second, answered):  # noqa: F811
    from app import chat_model, verified_passages
    from app.claude_host import HostProvider

    asked = []

    def call(prompt, *_a, **_k):
        asked.append(prompt)
        said = FIRST if len(asked) == 1 else second
        if isinstance(said, Exception):
            raise said
        if isinstance(said, dict):
            return {"model": "invented", **said}
        return {"response": said, "done_reason": "stop", "model": "invented"}

    monkeypatch.setattr(answer, "_call_model", call)
    monkeypatch.setattr(answer, "claude_lane", lambda: True)
    monkeypatch.setattr(chat_model, "provider", lambda *_a: HostProvider.__new__(HostProvider))
    given = [{"chunk_id": "evidence:1", "document_id": "d1", "filename": "d1", "section": "", "page_start": 1, "page_end": 1, "locator": None,
              "text": HOT_WASH["text"], "score": 1.0, "rrf": 1.0, "rerank_score": None, "identifier_hits": [], "text_source": "extracted"}]  # fmt: skip
    with verified_passages.given(given), answer.query_reply():
        out = answer.answer("hot-wash temperature", tier="generated", allowed_document_ids=frozenset({"d1"}))
    assert len(asked) == 2 and out["answer_type"] == "generated", out.get("reason")
    assert ("131" in out["answer"]) == answered and "COMPANY agrees" in out["answer"]
    assert (answer.QUERY_UNCONFIRMED in out["answer"]) == (not answered)  # the denial that stands says it is to be checked
    assert len(out["unconfirmed_points"]) == (0 if answered else 1)


def test_the_second_reading_names_the_sources_and_keeps_the_first_reply(monkeypatch):
    from app import chat_model
    from app.claude_host import HostProvider

    asked = []
    monkeypatch.setattr(chat_model, "provider", lambda *_a: HostProvider.__new__(HostProvider))
    monkeypatch.setattr(answer, "_call_model", lambda prompt: asked.append(prompt) or {"response": SECOND, "done_reason": "stop"})
    against = answer_denials.denied(FIRST, [HOT_WASH])
    second = answer_correction.reread("PROMPT", FIRST, against, [HOT_WASH], "q")
    assert "131" in second[1][0] and second[1][1]["verified"] == 2
    assert asked[0].startswith("PROMPT") and "read S1 (temperature)" in asked[0] and FIRST in asked[0]
    assert answer_denials.denied(second[1][0], [HOT_WASH]) == []


def test_a_denial_that_still_stands_is_labelled_and_loses_no_word():
    text = answer_denials.labelled(FIRST, answer_denials.denied(FIRST, [HOT_WASH]))
    assert text == FIRST[:-1] + f" {answer.QUERY_UNCONFIRMED}."


BEFORE = ("COMPANY agrees with the wash [S1]. The seal shall be type B unless COMPANY approves another [S1]. There is no cost or schedule impact. "
          "The contract states no temperature for the hot-wash.")
VALUE = "The hot-wash temperature is 131 \u00b0C [S1]."


@pytest.mark.parametrize("said, kept", [
    (BEFORE.replace("The contract states no temperature for the hot-wash.", VALUE), True),
    (BEFORE.replace("The contract states no temperature for the hot-wash.", "The hot-wash runs at 131 \u00b0C [S1]."), False),  # not named: safe side
    (f"COMPANY agrees with the wash [S1]. There is no cost or schedule impact. {VALUE}", False),  # a point of the same source is gone
    (f"COMPANY agrees with the wash [S1]. The seal shall be type B unless COMPANY approves another [S1]. {VALUE}", False),  # an uncited one
    (BEFORE.replace("COMPANY agrees", "COMPANY does not agree").replace("The contract states no temperature for the hot-wash.", VALUE), False),
    (BEFORE.replace(" unless COMPANY approves another", "").replace("The contract states no temperature for the hot-wash.", VALUE), False),
    (BEFORE.replace("another [S1]", "another [S2]").replace("The contract states no temperature for the hot-wash.", VALUE), False),
    (BEFORE.replace("The contract states no temperature for the hot-wash.", "The vessel is suitable."), False),  # the denied point is gone
])
def test_the_second_reply_may_cost_nothing_the_first_one_said(said, kept):
    assert answer_denials.keeps_all(BEFORE, said, answer_denials.denied(BEFORE, [HOT_WASH])) == kept
