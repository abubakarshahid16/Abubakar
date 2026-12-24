"""The contract's clauses on design work, cost and notice are among the sources of every query. Invented text only."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app import technical_query_cost as K
from app import technical_query_cost_sources as S
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - the autouse database fixture
)


@pytest.fixture(autouse=True)
def _empty(monkeypatch):
    monkeypatch.setattr(S, "_kept", {})


def _run(asked: list, readable):
    def search(query, within):
        asked.append((query, within))
        return [{"document_id": d, "page_start": 1, "chunk_id": f"{d}-{n}", "text": f"Invented clause {n}."} for d in sorted(within) for n in (1, 2)]

    return SimpleNamespace(readable=frozenset(readable), _search=search)


@pytest.fixture
def held(monkeypatch):
    from app import db
    from app import technical_query_revisions as V

    names = {"terms": "Terms Rev 2.pdf", "terms1": "Terms Rev 1.pdf", "offer": "Contractor Proposal.pdf", "letter": "Letter 10.pdf", "list": "Lid list.pdf", "offer2": "Annex 9.pdf"}
    with db.connect() as conn:
        for doc, name in names.items():
            conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,?,'ready','x')", (doc, name, doc.encode().hex().ljust(64, "0")[:64], name))
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('offer2',1,'ANNEX 9 CONTRACTOR\u2019S SUBMITTALS',10,1)")
    monkeypatch.setattr(V, "told_older", lambda conn, rows, allowed: [{**r, **({"revision_note": "older"} if r["document_id"] == "terms1" else {})} for r in rows])
    return frozenset(names)


def test_the_contract_in_force_is_asked_and_the_start_of_the_work_in_the_letters_and_the_answers_are_kept(held):
    asked: list = []
    contracts = frozenset({"terms", "terms1", "offer", "offer2"})
    got = S.passages(_run(asked, held), contracts)
    assert [p["chunk_id"] for p in got] == ["terms-1", "terms-2", "letter-1", "letter-2"]
    assert {within for q, within in asked if q in S.OF_THE_CONTRACT} == {frozenset({"terms", "offer2"})}
    assert [within for q, within in asked if q in S.OF_LETTERS] == [frozenset({"letter"})]
    S.passages(_run(asked, held), contracts)
    assert len(asked) == len(S.OF_THE_CONTRACT) + len(S.OF_LETTERS)
    S.passages(_run(asked, held - {"letter"}), contracts)  # another person's papers: asked again, never the kept ones
    assert asked[-1][1] == frozenset() and len(asked) == 2 * (len(S.OF_THE_CONTRACT) + len(S.OF_LETTERS))


def test_the_look_through_gets_them_as_sources_and_a_failure_loses_nothing(monkeypatch):
    from app import technical_query_agent as G
    from app import technical_query_contracts as C

    run = object.__new__(G.Investigation)
    run.result = G.Result()
    monkeypatch.setattr(G.Investigation, "_entry", lambda self, ref: {"evidence_id": f"e-{ref}", "document_id": "letter", "page_start": 2, "label": "Letter 10 (context)", "raw": "The works start on day one."})
    run.question, run.readable = "The two papers conflict.", frozenset({"terms"})
    monkeypatch.setattr(C, "contract_ids", lambda ids: ids)
    monkeypatch.setattr(S, "passages", lambda r, contracts: [{"n": 1}, {"n": 2}, {"n": 3}])
    monkeypatch.setattr(G.Investigation, "add", lambda self, conn, p: {1: "S4", 2: "C1", 3: "S4"}[p["n"]])
    assert run._cost_clauses() == ("S4", "C1") and run.result.cost_sources == frozenset({"e-S4"})
    assert [x["document_id"] for x in run.result.letters] == ["letter"]
    assert "(Letter 10, page 2)\nThe works start on day one." in run.result.letters_text() and G.Result().letters_text() == ""
    monkeypatch.setattr(S, "passages", lambda r, contracts: 1 / 0)
    assert run._cost_clauses() == ()


@pytest.mark.parametrize("quote", [
    "CONTRACTOR shall check and endorse the design as its own basis, with no cost or schedule impact", "CONTRACTOR is responsible to verify the lid layout without any cost and time impact",
    "CONTRACTOR shall fully develop the lid drawings, and correct them, without cost impact"])  # fmt: skip
def test_design_work_without_cost_impact_decides_it(quote):
    assert K.clause_decides("no_impact", "There are no grounds for a cost impact.", quote)
    assert not K.clause_decides("company", "COMPANY bears the cost.", quote)
    assert not K.clause_decides("no_impact", "There are no grounds for a cost impact.", f"{quote}, unless COMPANY changes it")


@pytest.mark.parametrize("quote", [
    "Technical queries with no cost or schedule impact shall be answered within 14 days", "A query is used for a clarification with no cost or schedule impact",
    "CONTRACTOR shall state in each query that it has no cost or schedule impact", "CONTRACTOR shall confirm in its request that there is no cost or schedule impact",
    "CONTRACTOR shall not treat a stricter standard as having no cost impact", "CONTRACTOR shall not develop the lid with no cost impact", "Table 2: Changes with no cost or schedule impact",
    "COMPANY may move the lid with no cost or schedule impact to CONTRACTOR", "Where a deviation has no cost or schedule impact, COMPANY answers it by letter",
    "CONTRACTOR shall complete the form for changes with no cost or schedule impact", "CONTRACTOR shall follow the query route for queries with no cost impact"])  # fmt: skip
def test_words_that_only_name_a_kind_of_query_or_a_statement_decide_nothing(quote):
    assert not any(K.clause_decides(a, "There are no grounds for a cost impact.", quote) for a in ("no_impact", "contractor"))


def test_an_unnamed_one_stands_after_every_other_source():
    from app import technical_query_agent as G

    rows = [{"id": i, "evidence_state": "proposed", "supersession_state": "current", "rank_score": None, "exact_quote": "Invented words.", "locator": None} for i in ("k1", "k2", "found", "auto")]
    result = G.Result()
    result.evidence_ids, result.points, result.cost_sources = ["k1", "k2", "found"], [{"point": "p", "sources": [2], "answered": True}], frozenset({"k1", "k2"})
    assert [r["id"] for r in G.draft_evidence({"evidence": rows}, result, [rows[3]])] == ["k2", "found", "auto", "k1"]
