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
    ("The contract states no temperature for the hot-wash.", False),
    (f"The contract states no temperature for the hot-wash. {VALUE}", "both"),  # still denied: both are shown, the denial labelled
    ("I cannot say.", False),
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
    replaced = answered is True
    assert ("131" in out["answer"]) == bool(answered) and "999" not in out["answer"]
    assert out["answer"].startswith("COMPANY agrees") and out["answer"].endswith("The contractor shall submit the check.")  # word for word
    assert "does not agree" not in out["answer"] and "extra cost" not in out["answer"]
    assert out["verification"]["verified"] == (2 if answered else 1) and "read S1 (temperature)" in asked[1]
    assert (answer.QUERY_UNCONFIRMED in out["answer"]) == (not replaced)  # the denial that stands says it is to be checked
    assert len(out["unconfirmed_points"]) == (0 if replaced else 1)


HELD = [HOT_WASH, OTHER]


def _values(*said):
    return [(f"The hot-wash {kind} is {value} [S1].", {kind}, {"total": 1, "verified": 1}, []) for kind, value in said]


@pytest.mark.parametrize("denial, given, wanted", [
    ("The contract states no temperature for the hot-wash.", [("temperature", "131 \u00b0C")], "The hot-wash temperature is 131 \u00b0C [S1]."),
    # one kind of two given, or more said in the same sentence: the denial stays, labelled, with the value after it
    ("The contract states no pressure or temperature for the hot-wash.", [("temperature", "131 \u00b0C")],
     "The contract states no pressure or temperature for the hot-wash {L}. The hot-wash temperature is 131 \u00b0C [S1]."),
    ("The contract states no temperature for the hot-wash, and CONTRACTOR shall bear the cost.", [("temperature", "131 \u00b0C")],
     "The contract states no temperature for the hot-wash, and CONTRACTOR shall bear the cost {L}. The hot-wash temperature is 131 \u00b0C [S1]."),
    ("COMPANY has no objection and no hot-wash temperature is stated in the contract.", [("temperature", "131 \u00b0C")],
     "COMPANY has no objection and no hot-wash temperature is stated in the contract {L}. The hot-wash temperature is 131 \u00b0C [S1]."),
    ("The contract states no temperature for the hot-wash and COMPANY rejects the request.", [("temperature", "131 \u00b0C")],
     "The contract states no temperature for the hot-wash and COMPANY rejects the request {L}. The hot-wash temperature is 131 \u00b0C [S1]."),
    ("The contract states no temperature for the hot-wash of the strainers.", [("temperature", "131 \u00b0C")],
     "The contract states no temperature for the hot-wash of the strainers {L}. The hot-wash temperature is 131 \u00b0C [S1]."),
    ("The contract states no temperature for the hot-wash.", [], "The contract states no temperature for the hot-wash {L}."),
])
def test_only_a_bare_denial_is_replaced_and_every_other_sentence_stays(denial, given, wanted):
    first = f"The hot-wash temperature shall be confirmed by the Licensor [S1]. {denial} COMPANY does not accept another hot-wash temperature."
    against = [d for d in answer_denials.denied(first, HELD) if d["text"] == denial]
    text, still, used = answer_denials.answered(first, against, _values(*given))
    assert text == first.replace(denial, wanted.replace("{L}", answer.QUERY_UNCONFIRMED))
    assert len(used) == len(given) and bool(still) == ("{L}" in wanted)


def test_a_bullet_that_begins_like_a_longer_one_is_not_replaced_inside_it():
    first = "- The contract states no temperature for the hot-wash\n- The contract states no temperature for the hot-wash of the strainers"
    text, _still, _used = answer_denials.answered(first, answer_denials.denied(first, HELD)[:1], _values(("temperature", "131 \u00b0C")))
    assert text.split("\n")[1] == "- The contract states no temperature for the hot-wash of the strainers"
    assert text.split("\n")[0].startswith("- The contract states no temperature for the hot-wash (")
