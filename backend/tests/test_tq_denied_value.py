"""A query reply that says a value is not stated is read against the sources it was given (score of 22 Dec 2026). Invented values."""

import pytest

from app import answer, answer_denials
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
    ("No source states a temperature for the hot-wash.", "temperature"),
    ("No document held gives the hot-wash temperature.", "temperature"),
    ("The hot-wash temperature could not be found.", "temperature"),
    ("AI recommendation, to be checked: the contract states no temperature for the hot-wash (clause not checked).", "temperature"),
])
def test_a_denial_beside_a_source_that_prints_the_value_is_found(sentence, quantity):
    found = answer_denials.denied(f"COMPANY agrees. {sentence}", [OTHER, HOT_WASH])
    assert [(d["text"], d["quantity"], d["sources"]) for d in found] == [(sentence, quantity, [2])]


def test_the_apps_own_label_is_no_word_of_the_subject():
    said = "AI recommendation, to be checked: the contract states no temperature for the washing."
    assert len(answer_denials.denied(said, [{"text": "Washing at 131 \u00b0C."}])) == 1


@pytest.mark.parametrize("sentence", [
    "The hot-wash temperature is 131 \u00b0C.",  # no denial
    "No part of the vessel may reach the hot-wash temperature.",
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


FIRST = 'COMPANY agrees [S1 "checked for hot wash"]. The contract states no temperature for the hot-wash. The contractor shall submit the check.'
VALUE = 'The hot-wash temperature is 131 \u00b0C [S1 "hot wash at 131 \u00b0C"].'


@pytest.mark.parametrize("second, answered", [
    (VALUE, True), (f"COMPANY does not agree. {VALUE} The contractor may claim extra cost.", True),  # only the value is taken
    ("The contract states no temperature for the hot-wash.", False), ("I cannot say.", False),
    ('The hot-wash temperature is 131 \u00b0C [S1 "words that are not there"].', False), ("The hot-wash temperature is 131 \u00b0C.", False),
    ('The hot-wash temperature is 999 \u00b0C [S1 "hot wash at 131 \u00b0C"].', False), (RuntimeError("invented"), False)])
def test_the_app_is_asked_once_more_and_a_worse_second_reply_is_never_used(storage, monkeypatch, second, answered):  # noqa: F811
    from app import chat_model, verified_passages
    from app.claude_host import HostProvider

    asked = []

    def call(prompt, *_a, **_k):
        asked.append(prompt)
        said = FIRST if len(asked) == 1 else second
        if isinstance(said, Exception):
            raise said
        return {"response": said, "done_reason": "stop", "model": "invented"}

    monkeypatch.setattr(answer, "_call_model", call)
    monkeypatch.setattr(answer, "claude_lane", lambda: True)
    monkeypatch.setattr(chat_model, "provider", lambda *_a: HostProvider.__new__(HostProvider))
    given = [{"chunk_id": "evidence:1", "document_id": "d1", "filename": "d1", "section": "", "page_start": 1, "page_end": 1, "locator": None,
              "text": HOT_WASH["text"], "score": 1.0, "rrf": 1.0, "rerank_score": None, "identifier_hits": [], "text_source": "extracted"}]  # fmt: skip
    with verified_passages.given(given), answer.query_reply():
        out = answer.answer("hot-wash temperature", tier="generated", allowed_document_ids=frozenset({"d1"}))
    assert len(asked) == 2 and out["answer_type"] == "generated", out.get("reason")
    said = out["answer"]
    assert ("131" in said) == answered and "999" not in said and "does not agree" not in said and "extra cost" not in said
    # nothing of the first reply is taken away: its denial says it is to be checked, and the value stands after it
    assert said.startswith("COMPANY agrees") and said.endswith("The contractor shall submit the check.")
    assert f"The contract states no temperature for the hot-wash {answer.QUERY_UNCONFIRMED}." in said and len(out["unconfirmed_points"]) == 1
    assert (f"{answer.QUERY_UNCONFIRMED}. {answer_denials.SECOND_READING}The hot-wash temperature is 131" in said) == answered
    assert out["verification"]["verified"] == (2 if answered else 1) and "read S1 (temperature)" in asked[1]


HELD = [HOT_WASH, OTHER]


def _values(*said):
    return [(f"The hot-wash {kind} is {value} [S1].", {kind}, {"total": 1, "verified": 1}, []) for kind, value in said]


@pytest.mark.parametrize("denial", [
    "The contract states no temperature for the hot-wash.",
    "The contract states no minimum temperature for the hot-wash of P-102.",
    "The contract states no temperature for the hot-wash, and CONTRACTOR shall bear the cost.",
    "COMPANY has no objection and no hot-wash temperature is stated in the contract.",
])
def test_nothing_of_the_first_reply_is_ever_taken_away(denial):
    first = f"The hot-wash temperature shall be confirmed by the Licensor [S1]. {denial} COMPANY does not accept another hot-wash temperature."
    against = answer_denials.denied(first, HELD)
    assert [d["text"] for d in against] == [denial]
    text, used = answer_denials.answered(first, against, _values(("temperature", "131 \u00b0C")))
    added = f" {answer_denials.SECOND_READING}The hot-wash temperature is 131 \u00b0C [S1]."
    assert text.replace(f" {answer.QUERY_UNCONFIRMED}", "").replace(added, "") == first and added in text and len(used) == 1
    text, used = answer_denials.answered(first, against, [])
    assert text.replace(f" {answer.QUERY_UNCONFIRMED}", "") == first and used == []


def test_a_bold_denial_gets_its_label_and_a_value_said_twice_is_put_once():
    first = "**The contract states no temperature for the hot-wash.** The contractor shall confirm."
    text, used = answer_denials.answered(first, answer_denials.denied(first, HELD), _values(("temperature", "131 \u00b0C"), ("temperature", "131 \u00b0C")))
    assert answer.QUERY_UNCONFIRMED in text and text.count("131") == 1 and len(used) == 1 and text.endswith("The contractor shall confirm.")


def test_only_a_confirmed_sentence_on_the_same_subject_is_taken():
    against = answer_denials.denied(FIRST, HELD)

    def check(verified, total=1):
        return lambda one: (one, {"verified": verified, "total": total}, [], 0)

    said = "- The hot-wash temperature is 131 \u00b0C [S1]."
    assert [v[0] for v in answer_denials.found(said, against, check(1))] == [said[2:]]
    assert answer_denials.found(said, against, check(1, 2)) == [] and answer_denials.found(said, against, check(0)) == []
    assert answer_denials.found("The pump temperature is 60 \u00b0C [S2].", against, check(1)) == []
    assert answer_denials.found("The contract states no hot-wash temperature, only 131 \u00b0C for a tank [S1].", against, check(1)) == []


def test_a_bullet_that_begins_like_a_longer_one_is_not_changed_inside_it():
    first = "- The contract states no temperature for the hot-wash\n- The contract states no temperature for the hot-wash of the strainers"
    text, _used = answer_denials.answered(first, answer_denials.denied(first, HELD)[:1], _values(("temperature", "131 \u00b0C")))
    assert text.split("\n")[1] == "- The contract states no temperature for the hot-wash of the strainers"
    assert text.split("\n")[0].startswith("- The contract states no temperature for the hot-wash (")


@pytest.mark.parametrize("sentence", ["No other value is given for the hot-wash temperature.", "No source gives a different hot-wash temperature.", "No clause of the contract states otherwise on the hot-wash temperature."])
def test_saying_that_no_other_value_is_given_is_not_a_denial(sentence):
    assert answer_denials.denied(sentence, HELD) == []


@pytest.mark.parametrize("sentence", [
    "The contract states no hot-wash temperature for the different vessels.", "Unless otherwise agreed, the contract gives no hot-wash temperature.",
    "No hot-wash temperature is stated, so another document must give it.",
])  # fmt: skip
def test_a_denial_that_only_uses_such_a_word_elsewhere_is_still_found(sentence):
    assert len(answer_denials.denied(sentence, HELD)) == 1
