"""Papers a person ticks, and several papers named in one line, are read by the one session of the assistant: a card for each paper, what was
read counted by code (live, 25 Dec 2026: ten ticked papers fell to the small model and gave "0 of 10 read")."""

from __future__ import annotations

import json

import pytest
from app import chat, chat_agentic, chat_analyst, claude_approved, claude_host, claude_session

from tests.test_chat_queries import (
    storage,  # noqa: F401 - the empty app of its fixture
)
from tests.test_wp009_tq_agent import _doc

PAPERS = {"p1": "Invented pump paper", "p2": "Invented valve paper", "p3": "Invented cable paper"}


@pytest.fixture(autouse=True)
def the_app(storage, monkeypatch):  # noqa: F811
    from app.config import settings

    monkeypatch.setattr(settings, "assistant_analyst_enabled", True)
    monkeypatch.setattr(claude_host, "lane_on", lambda feature: True)
    monkeypatch.setattr(claude_session, "program", lambda: "claude")
    monkeypatch.setattr(chat_analyst, "hand_over", lambda ids: ids)
    for n, (doc, title) in enumerate(PAPERS.items(), 1):
        _doc(doc, f"{title}.pdf", f"The {title} asks for {n}0 bar at the outlet of every unit.", role="CONTRACT_DOCUMENT", number=f"INV-PAPER-{n}")


def card(doc: str, n: int, **more) -> dict:
    return {"document_id": doc, "title": f"Paper {n}", "text": f"It asks for {n}0 bar.", "tag": "", "tone": "info", "sources": [n]} | more


def proof(doc: str, n: int) -> dict:
    return {"n": n, "document_id": doc, "page": 1, "quote": f"asks for {n}0 bar at the outlet of every unit"}


def session(answer: dict, opens=("p1", "p2"), seen: dict | None = None):
    def run(system, task, reader, **kw):
        if seen is not None:
            seen.update(task=task, ids=reader.ids, **kw)
        for d in opens:
            reader.call("read_pages", {"document_id": d, "first_page": 1})
        return claude_session.Answer(text=json.dumps({"headline": "All ask for pressure."} | answer), ended=claude_session.FINISHED)

    return run


def ask(question="summarise these papers", picked=("p1", "p2"), allowed=frozenset(PAPERS), each=True, run=None):
    return chat_analyst.answer(question, user_id="u1", is_admin=False, allowed=allowed, picked=picked, each=each, run=run)


def test_every_ticked_paper_gets_a_card_and_code_says_what_was_read():
    seen: dict = {}
    out = ask(run=session({"cards": [card("p1", 1), card("p2", 2)], "watch": [{"text": "They differ.", "sources": [1]}, {"text": "A guess.", "sources": [9]}], "evidence": [proof("p1", 1), proof("p2", 2)]}, seen=seen))
    a = out["analysis"]
    assert [(c["paper"]["document_id"], c["proven"]) for c in a["cards"]] == [("p1", True), ("p2", True)]
    assert [(w["text"], w["proven"]) for w in a["watch"]] == [("They differ.", True), ("A guess.", False)]
    assert [(r["name"], r["pages"], r["of"], r["told"]) for r in a["read"]] == [("Invented pump paper.pdf", 1, 1, True), ("Invented valve paper.pdf", 1, 1, True)]
    assert seen["ids"] == {"p1", "p2"} and "TICKED 2 PAPERS" in seen["task"] and "cable" not in seen["task"]
    assert set(out["context_document_ids"]) == {"p1", "p2"}


def test_a_paper_not_opened_or_left_out_is_said():
    out = ask(picked=("p1", "p3"), run=session({"cards": [card("p1", 1), card("p3", 3)], "evidence": [proof("p1", 1)]}, opens=("p1",)))
    a = out["analysis"]
    assert [c["proven"] for c in a["cards"]] == [True, False]
    assert "Invented cable paper.pdf: not opened, so nothing here comes from it" in out["answer"]
    out = ask(picked=("p1", "p2"), run=session({"cards": [card("p1", 1)], "evidence": [proof("p1", 1)]}))
    assert "Invented valve paper.pdf: 1 of 1 pages opened. The AI wrote no summary of it" in out["answer"]


def test_a_card_is_proven_only_by_its_own_paper_and_named_once():
    a = ask(run=session({"cards": [card("p1", 2), card("p1", 1), card("p9", 1)], "evidence": [proof("p1", 1), proof("p2", 2)]}))["analysis"]
    assert [(c["paper"]["document_id"], c["proven"]) for c in a["cards"]] == [("p1", False)]


def test_only_papers_the_person_may_read_and_the_ai_may_have_are_read(monkeypatch):
    seen: dict = {}
    out = ask(picked=("p1", "p2", "p3"), allowed=frozenset({"p1", "p2"}), run=session({"cards": [card("p1", 1)], "evidence": [proof("p1", 1)]}, seen=seen))
    assert seen["ids"] == {"p1", "p2"} and "cable" not in seen["task"] and out["analysis"]["left_out"] == 1
    assert "1 of the papers you ticked could not be read" in out["answer"] and "cable" not in out["answer"]
    monkeypatch.setattr(chat_analyst, "hand_over", lambda ids: ids - {"p2"})
    out = ask(run=session({"cards": [card("p1", 1)], "evidence": [proof("p1", 1)]}, opens=("p1",), seen=seen))
    assert "valve" not in seen["task"] and out["analysis"]["left_out"] == 1
    monkeypatch.setattr(chat_analyst, "hand_over", lambda ids: frozenset())
    assert ask(run=lambda *a, **k: pytest.fail("nothing may be read")) is None


def test_a_question_about_ticked_papers_keeps_the_short_form():
    seen: dict = {}
    out = ask("what is the pressure", each=False, run=session({"cards": [{"title": "10 bar", "text": "At the outlet.", "sources": [1]}], "evidence": [proof("p1", 1)]}, seen=seen))
    assert out["analysis"]["cards"][0]["proven"] and "paper" not in out["analysis"]["cards"][0] and "SUMMARY OF SEVERAL" not in seen["task"]
    assert out["analysis"]["read"][0]["pages"] == 1


def test_which_lines_name_some_papers():
    may = frozenset(PAPERS)
    for q in ("summarise these ten papers: a, b", "summary of the 3 contract schedules", "summarise all of Invented pump paper and invented valve paper"):
        assert chat_analyst.names_papers(q, may), q
    for q in ("summarise all documents", "summarise all of Invented pump paper", "summary of these files", "summarise all 20 documents", "summarise all documents in two short files"):
        assert not chat_analyst.names_papers(q, may), q
    assert not chat_analyst.names_papers("summarise Invented pump paper and invented valve paper", frozenset({"p1"}))


@pytest.fixture()
def turn(monkeypatch):
    """`chat.ask` on the connected app with the analyst's session replaced: what it was given."""
    from app import chat_continuation, chat_model

    given: dict = {}

    def answer(question, **kw):
        given.update(kw, question=question, refused=claude_approved.refusal())
        return chat_analyst._chat(question, chat_analyst.checked('{"headline": "Said."}', chat_analyst.Listed(), type("R", (), {"ids": frozenset(), "opened": set()})(), ""), claude_session.Answer(), "generated")

    monkeypatch.setattr(chat_analyst, "answer", answer)
    monkeypatch.setattr(chat_continuation, "app_lane", lambda model: model == "claude")
    monkeypatch.setattr(chat_agentic, "for_turn", lambda *a, **k: chat_agentic.Turn())
    monkeypatch.setattr(chat_model, "history", lambda *a, **k: [])
    conversation = chat.create_conversation(owner_user_id="u1")["id"]

    def asked(question, **kw):
        given.clear()
        chat.ask(conversation, question, allowed_document_ids=frozenset(PAPERS), model="claude", asker_user_id="u1", **kw)
        return dict(given)

    return asked


@pytest.mark.parametrize("question, each", [("summarise these papers", True), ("what pressure is asked for in these documents", False)])
def test_chat_gives_ticked_papers_to_the_same_reader(turn, question, each):
    got = turn(question, document_ids=frozenset({"p1", "p2"}))
    assert set(got["picked"]) == {"p1", "p2"} and got["each"] is each


@pytest.mark.parametrize("question", ["show me the drawing on page 4", "draft a letter from this", "write the reply", "translate this", "compare these papers", "make a table of the pressures"])
def test_another_form_than_cards_keeps_its_own_way(turn, question):
    assert turn(question, document_ids=frozenset({"p1", "p2"})) == {}


def test_a_letter_or_an_address_asked_about_is_a_question_not_a_form():
    from app import chat_agentic

    for question in ("what is the email address of the contractor", "which letters are named here", "is a letter of credit required", "who must prepare the letter", "summarise these letters"):
        assert not chat_agentic.wants_a_form(question), question
    for question in ("can you write letter for this", "prepare letter to contractor", "i need a letter to the contractor", "give me a draft reply", "pls write reply", "translation in arabic"):
        assert chat_agentic.wants_a_form(question), question


def test_a_paper_without_a_stored_name_is_read_like_any_other(monkeypatch):
    monkeypatch.setattr("app.technical_query_contracts.source_of", lambda conn, d: (None, ""))
    out = ask(picked=("p1",), each=False, run=session({"cards": [], "evidence": [proof("p1", 1)]}, opens=("p1",)))
    assert out["analysis"]["evidence"][0]["found"] and out["analysis"]["evidence"][0]["name"]


def test_no_second_line_counts_the_papers_otherwise():
    from app import chat_coverage

    out = ask(run=session({"cards": [card("p1", 1), card("p2", 2)], "evidence": [proof("p1", 1), proof("p2", 2)]}))
    assert "paper_coverage" not in chat_coverage.attach(out, "summarise these papers", {"p1", "p2"}, chat_coverage.sources_of(out))
