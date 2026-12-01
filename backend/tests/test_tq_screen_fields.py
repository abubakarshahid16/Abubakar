"""The read-only fields the query screen needs to say what is current (invented wording; nothing stored, nothing changed)."""

from __future__ import annotations

from app import technical_queries as tq

ASK = "About Invented tie-in, the contractor asks for the following:\n1. Invented first request\n2. Invented second request\n3. Invented third request"


def test_only_the_newest_draft_is_current_and_an_older_wording_is_named():
    drafts = [{"question": "Invented old wording"}, {"question": ASK}, {"question": ASK}, {"question": None}]
    tq._mark_draft_currency(drafts, ASK)
    assert [d["is_current"] for d in drafts] == [False, False, False, True]
    assert [d["replaced_by_newer"] for d in drafts] == [True, True, True, False]
    # a draft with no stored wording is unknown, never "earlier"
    assert [d["for_earlier_wording"] for d in drafts] == [True, False, False, None]


def test_no_working_wording_never_calls_a_draft_earlier():
    drafts = [{"question": "Invented wording"}]
    tq._mark_draft_currency(drafts, "")
    assert drafts[0]["for_earlier_wording"] is None


def _evidence(item_no, state, current=True):
    return {"item_no": item_no, "evidence_state": state, "for_current_question": current}


def test_item_counts_come_from_the_stored_sources_of_the_current_wording():
    item = {"confirmed_question": ASK, "evidence": [
        _evidence(1, "verified"), _evidence(1, "proposed"), _evidence(2, "proposed"), _evidence(3, "rejected"),
        _evidence(3, "verified", current=False),
    ]}
    assert tq.item_source_counts(item) == {"items": 3, "with_kept_source": 1, "with_found_source": 2}


def test_item_counts_claim_nothing_without_numbered_items_or_item_numbers():
    assert tq.item_source_counts({"confirmed_question": "Invented single question?", "evidence": [_evidence(1, "verified")]}) is None
    assert tq.item_source_counts({"confirmed_question": ASK, "evidence": [_evidence(None, "verified")]}) is None
    assert tq.item_source_counts({"confirmed_question": ASK, "evidence": []}) is None
