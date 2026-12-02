"""ONE SEARCH OVER EVERY CONTRACT (owner, 2 Dec 2026): a technical query's evidence searches the contracts the person may read TOGETHER
(one dense + keyword pool, one rerank), then groups the passages per document, so each document keeps its own best passages and the fair
share still lists every part that has one. Before, one search ran per contract: about 90 per question item once the contract was split
into its parts (measured on a practice copy: 55 s per item before, 3.2 s after). Fake search; invented documents only."""

from __future__ import annotations

from app import technical_query_contracts as TC
from app.config import settings
from tests.test_g_tq_wide_search import Q, hit
from tests.test_tq_g_feature_off import (  # noqa: F401 - helper, fixture
    hold_contract,
    on,
    storage,
)


def _hold(*ids):
    for d in ids:
        hold_contract(d)


def test_the_contracts_are_searched_once_together_within_what_the_person_may_read(
    monkeypatch,
):
    on(monkeypatch)
    _hold("con-a", "con-b", "con-c")
    calls = []

    def fake(question, **kw):
        calls.append(kw)
        return {
            "hits": [hit("con-a", 1, 0.9), hit("con-b", 4, 0.8), hit("con-a", 2, 0.7)]
        }

    monkeypatch.setattr("app.search.search", fake)
    got = TC.search_all(
        Q, frozenset({"con-a", "con-b"})
    )  # con-c is held but not readable for this person
    contract_calls = [
        kw
        for kw in calls
        if kw.get("allowed_document_ids") == frozenset({"con-a", "con-b"})
    ]
    assert len(contract_calls) == 1  # one search, not one per contract
    kw = contract_calls[0]
    assert (
        kw["candidates"] == TC.TOGETHER_CANDIDATES
        and kw["rerank_candidates"] == TC.TOGETHER_SHORTLIST
    )
    assert kw["rerank"] is True and kw["dense"] is True and "document_id" not in kw
    assert not any(
        "con-c" in (k.get("allowed_document_ids") or ()) for k in calls
    )  # rule 5: never wider than the person's reading
    assert [(h["document_id"], h["page_start"]) for h in got["hits"]] == [
        ("con-a", 1),
        ("con-b", 4),
        ("con-a", 2),
    ]
    assert (
        got["coverage"]["searched"] == 2
        and got["coverage"]["hits_in"] == 2
        and got["coverage"]["of"] == 2
    )
    assert "Searched 2 of 2 contracts, hits in 2." in got["coverage"]["line"]


def test_each_document_keeps_at_most_its_share_and_every_part_with_a_passage_is_listed(
    monkeypatch,
):
    on(monkeypatch)
    _hold("con-a", "con-b")

    def fake(question, **kw):
        crowd = [
            hit("con-a", p, 0.99 - p / 100) for p in range(1, 15)
        ]  # one part fills the field
        return {"hits": [*crowd, hit("con-b", 9, 0.1)]}

    monkeypatch.setattr("app.search.search", fake)
    got = TC.search_all(Q, frozenset({"con-a", "con-b"}))
    per = {}
    for h in got["hits"]:
        per[h["document_id"]] = per.get(h["document_id"], 0) + 1
    assert per == {
        "con-a": TC.PER_PART_LISTED,
        "con-b": 1,
    }  # the weaker part's best passage is still listed (fair share)
    assert (
        len(TC.together(Q, ["con-a", "con-b"])[0]) == TC.PER_CONTRACT
    )  # at most PER_CONTRACT per document from the one search


def test_a_failed_search_counts_every_contract_as_not_searched_and_never_as_no_hit(
    monkeypatch,
):
    on(monkeypatch)
    _hold("con-a", "con-b")

    def fake(question, **kw):
        if kw.get("allowed_document_ids") == frozenset({"con-a", "con-b"}):
            raise RuntimeError("down")
        return {"hits": []}

    monkeypatch.setattr("app.search.search", fake)
    got = TC.search_all(Q, frozenset({"con-a", "con-b"}))
    assert got["coverage"]["searched"] == 0 and got["coverage"]["failed"] == 2
    assert "2 could not be searched." in got["coverage"]["line"]


def test_a_passage_without_text_or_outside_the_contracts_is_dropped(monkeypatch):
    on(monkeypatch)
    _hold("con-a")

    def fake(question, **kw):
        return {
            "hits": [
                {**hit("con-a", 1, 0.9), "text": "  "},
                hit("other", 2, 0.8),
                hit("con-a", 3, 0.7),
            ]
        }

    monkeypatch.setattr("app.search.search", fake)
    assert [[h["page_start"] for h in part] for part in TC.together(Q, ["con-a"])] == [
        [3]
    ]


def test_the_progress_says_the_contracts_are_searched_together(monkeypatch):
    on(monkeypatch)
    _hold("con-a", "con-b")
    monkeypatch.setattr("app.search.search", lambda question, **kw: {"hits": []})
    seen = []
    TC.search_all(
        Q,
        frozenset({"con-a", "con-b"}),
        progress=lambda d, t, label: seen.append(label),
    )
    assert "searching the 2 contracts together" in seen


def test_the_way_back_searches_each_contract_on_its_own(monkeypatch):
    on(monkeypatch)
    _hold("con-a", "con-b")
    monkeypatch.setattr(settings, "tq_contracts_one_search_enabled", False)
    calls = []

    def fake(question, **kw):
        calls.append(kw)
        return {"hits": [hit(kw.get("document_id") or "x", 1, 0.5)]}

    monkeypatch.setattr("app.search.search", fake)
    TC.search_all(Q, frozenset({"con-a", "con-b"}))
    assert sorted(kw.get("document_id") for kw in calls if kw.get("document_id")) == [
        "con-a",
        "con-b",
    ]


def test_a_readable_contract_with_no_passage_is_counted_as_searched_with_no_hit(
    monkeypatch,
):
    on(monkeypatch)
    _hold("con-a", "con-b", "con-c")
    monkeypatch.setattr(
        "app.search.search",
        lambda question, **kw: {"hits": [hit("con-a", 1, 0.9), hit("con-b", 2, 0.8)]},
    )
    got = TC.search_all(Q, frozenset({"con-a", "con-b", "con-c"}))
    assert (
        got["coverage"]["searched"] == 3
        and got["coverage"]["hits_in"] == 2
        and got["coverage"]["failed"] == 0
    )
    assert "Searched 3 of 3 contracts, hits in 2." in got["coverage"]["line"]
