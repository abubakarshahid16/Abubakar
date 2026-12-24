"""The contract's clauses on design work, cost and notice are among the sources of a query on a difference or a change. Invented text only."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app import technical_query_cost as K
from app import technical_query_cost_sources as S


@pytest.fixture(autouse=True)
def _empty(monkeypatch):
    monkeypatch.setattr(S, "_kept", {})


def _run(asked: list, readable=("terms", "scope", "letter")):
    def search(query, within):
        asked.append((query, within))
        return [{"document_id": d, "page_start": 1, "chunk_id": f"{d}-{n}", "text": f"Invented clause {n}."} for d in sorted(within) for n in (1, 2)]

    return SimpleNamespace(readable=frozenset(readable), _search=search)


def test_the_contract_is_asked_and_the_start_of_the_work_everywhere_and_the_answers_are_kept():
    asked: list = []
    got = S.passages(_run(asked), frozenset({"terms", "scope"}))
    assert len(got) == len({p["chunk_id"] for p in got}) == 4  # two of the contract, two of the letter, each once
    assert {within for q, within in asked if q in S.OF_THE_CONTRACT} == {frozenset({"terms", "scope"})}
    assert [within for q, within in asked if q in S.OF_ALL] == [frozenset({"terms", "scope", "letter"})]
    S.passages(_run(asked), frozenset({"terms", "scope"}))
    assert len(asked) == len(S.OF_THE_CONTRACT) + len(S.OF_ALL)
    S.passages(_run(asked, ("terms",)), frozenset({"terms"}))  # another person's papers: asked again, never the kept ones
    assert len(asked) == 2 * (len(S.OF_THE_CONTRACT) + len(S.OF_ALL))


@pytest.mark.parametrize(("question", "wanted"), [
    ("The two papers conflict on the lid.", True), ("CONTRACTOR requests a deviation.", True), ("Which one has cost impact?", True), ("Please send the lid list.", False), ("", False)])  # fmt: skip
def test_only_a_query_on_a_difference_a_change_or_cost_needs_them(question, wanted):
    assert S.wanted(question) is wanted


def test_the_look_through_gets_them_as_sources_and_a_failure_loses_nothing(monkeypatch):
    from app import technical_query_agent as G
    from app import technical_query_contracts as C

    run = object.__new__(G.Investigation)
    run.question, run.readable = "The two papers conflict.", frozenset({"terms"})
    monkeypatch.setattr(C, "contract_ids", lambda ids: ids)
    monkeypatch.setattr(S, "passages", lambda r, contracts: [{"n": 1}, {"n": 2}, {"n": 3}])
    monkeypatch.setattr(G.Investigation, "add", lambda self, conn, p: {1: "S4", 2: "C1", 3: "S4"}[p["n"]])
    assert run._cost_clauses() == ("S4",)
    monkeypatch.setattr(S, "passages", lambda r, contracts: 1 / 0)
    assert run._cost_clauses() == ()


@pytest.mark.parametrize("quote", ["CONTRACTOR shall check the design with no cost or schedule impact", "without any cost and time impact", "with no price implication"])
def test_no_cost_impact_decides_it(quote):
    assert K.clause_decides("no_impact", "There are no grounds for a cost impact.", quote)
    assert not K.clause_decides("company", "COMPANY bears the cost.", quote)
    assert not K.clause_decides("no_impact", "There are no grounds for a cost impact.", f"{quote}, unless COMPANY changes it")
