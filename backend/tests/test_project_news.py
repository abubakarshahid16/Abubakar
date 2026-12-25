"""Public news of the project (`project_news`): only the administrator's own public names leave, only pages the search returned are shown, with a date
only where it was printed. Invented project, sites and reports; the Claude session is a stand-in."""

from __future__ import annotations

import json
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import access, chat_quick, claude_session, project_news
from app.main import app
from tests.test_chat_queries import (
    storage,  # noqa: F401 - the empty app of its fixture
)

A, B = "https://news.example.com/zorvo-award", "https://press.example.org/2030/01/05/zorvo"
SEARCH = [json.dumps({"type": "user", "message": {"content": []}, "tool_use_result": {"results": [{"content": [{"title": "Zorvo field contract is awarded to a builder", "url": A + "?utm_source=x"}, {"title": "Zorvo sea border talks go on in January", "url": B}]}]}})]
PAGES = [json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": "Published 9 January 2030. The contract is worth 400 million dollars."}]}})]


def item(url, **more):
    return {"url": url, "title": "Zorvo", "date": "2030-01-09", "what": "A builder won the contract, worth 400 million dollars.", "means": "Work can begin."} | more


@pytest.fixture(autouse=True)
def fresh(storage, monkeypatch):  # noqa: F811
    monkeypatch.setattr(project_news, "enabled", lambda: True)
    monkeypatch.setattr("app.technical_query_inbox.today", lambda: date(2030, 1, 10))
    monkeypatch.setattr(project_news, "date", type("D", (date,), {"today": classmethod(lambda cls: date(2030, 1, 10))}))


def session(items, pages=PAGES, asked=None, ended=claude_session.FINISHED, search=SEARCH):
    def run(system, task, reader, *, sites=(), **kw):
        if asked is not None:
            asked.append((system, task, reader, tuple(sites)))
        return claude_session.Answer(text=json.dumps({"news": items}), ended=ended, web=list(pages if sites else search))

    return run


def test_only_public_names_can_be_searched():
    assert project_news.set_words("Zorvo gas field, Al-Zorvo,  Zorvo gas field", "u") == ["Zorvo gas field", "Al-Zorvo"] == project_news.words()
    for bad in ("Contract 4711", "a@b.com", "http://x.y", "a, b, c", ",".join(f"name{'x' * n}" for n in range(1, 9)), "x" * 60):
        with pytest.raises(project_news.Refused):
            project_news.set_words(bad, "u")
    assert project_news.words()[0] == "Zorvo gas field"
    assert project_news.set_words("", "u") == []


def test_what_leaves_is_the_names_and_the_day_and_no_paper_is_given():
    project_news.set_words("Zorvo gas field", "u")
    asked: list = []
    assert project_news.look(run=session([item(A)], asked=asked)) is None
    (_s, first, reader, sites), (_s2, second, reader2, sites2) = asked
    assert first == "TODAY: 2030-01-10\nNAMES OF THE PROJECT: Zorvo gas field" and reader is None and sites == ()
    assert second.endswith(f"PAGES:\n{A}") and reader2 is None and sites2 == ("news.example.com",)


def test_a_page_the_search_did_not_return_and_a_figure_nobody_printed_are_not_shown():
    project_news.set_words("Zorvo", "u")
    project_news.look(run=session([item(A), item("https://made.up.com/x"), item(B, date="", what="It cost 999 million.")]))
    items = project_news.shown()["items"]
    assert [i["url"] for i in items] == [A, B]
    assert items[0]["day"] == "2030-01-09" and "400 million" in items[0]["what"] and items[0]["title"].startswith("Zorvo field contract")
    assert items[1]["day"] is None and items[1]["what"] is None


def test_a_failed_look_keeps_what_was_found_and_says_so():
    project_news.set_words("Zorvo", "u")
    project_news.look(run=session([item(A)]))
    before = project_news.shown()
    assert project_news.look(run=session([item(B)], ended=claude_session.TOO_LONG)) == project_news.FAILED
    assert project_news.look(run=session([item(B)], search=[])) == project_news.FAILED  # an answer without a search is a memory
    now = project_news.shown()
    assert now["items"] == before["items"] and now["looked_at"] == before["looked_at"] and now["trouble"] == project_news.FAILED


def test_without_names_nothing_is_searched():
    assert project_news.look(run=lambda *a, **k: 1 / 0) is None and project_news.shown()["items"] == []


def test_the_assistant_answers_with_what_was_found():
    project_news.set_words("Zorvo", "u")
    said = lambda: chat_quick.answer("give me the latest news of our project", allowed=frozenset(), user_id=None, is_admin=True)  # noqa: E731
    assert said()["answer"].startswith(f"**{chat_quick.NO_NEWS}**") and "not looked for yet" in said()["answer"]
    project_news.look(run=session([item(A), item(B, date="", what="")]))
    got = said()
    assert "9 January 2030, news.example.com: Zorvo field contract is awarded to a builder." in got["answer"] and "Date not given, press.example.org" in got["answer"]
    assert got["quick"]["parts"][0]["points"][0]["to"] == A
    assert any("not project records" in h for h in got["quick"]["how"]) and not any("No AI wrote" in h for h in got["quick"]["how"])


def test_only_an_administrator_sets_the_names_or_presses(monkeypatch):
    monkeypatch.setattr(project_news, "start", lambda: None)
    client = TestClient(app, base_url="http://127.0.0.1")
    app.dependency_overrides[access.current_scope] = lambda: access.AccessScope(user_id="u9", allowed_document_ids=frozenset(), unrestricted=False)
    try:
        assert client.get("/api/news").json()["may_set"] is False
        assert client.post("/api/news").status_code == client.put("/api/news/words", json={"words": "Zorvo"}).status_code == 403
    finally:
        app.dependency_overrides.pop(access.current_scope)
    app.dependency_overrides[access.current_scope] = access.unrestricted_scope
    try:
        assert client.put("/api/news/words", json={"words": "Zorvo"}).json()["words"] == ["Zorvo"]
        assert client.put("/api/news/words", json={"words": "Zorvo 7"}).status_code == 422
        assert client.post("/api/news").json()["may_set"] is True
    finally:
        app.dependency_overrides.pop(access.current_scope)


def test_a_date_that_can_be_two_days_is_not_given():
    assert project_news._day("2030-01-03", A, "Published 03/01/2030") is None
    assert project_news._day("2029-12-23", A, "Published 23/12/2029") == "2029-12-23"


def test_words_of_outside_pages_are_not_handed_to_a_later_answer():
    from app import chat, chat_model

    project_news.set_words("Zorvo", "u")
    project_news.look(run=session([item(A)]))
    conversation = chat.create_conversation(owner_user_id="u1")["id"]
    chat.ask(conversation, "latest news of our project", allowed_document_ids=frozenset(), model="local")
    said = chat_model.transcript(chat_model.history(conversation, allowed_document_ids=frozenset(), app_lane=True))
    assert "latest news" in said and "builder" not in said


def test_a_summary_read_on_the_page_is_not_taken_back_by_the_search_and_a_mark_stays():
    project_news.set_words("Zorvo", "u")
    project_news.look(run=session([item(A, what="A builder won the contract.")]))

    def page_closed(system, task, reader, *, sites=(), **kw):
        return claude_session.Answer(text=json.dumps({"news": [item(A, what="Only a line of the search.")]}), ended=claude_session.DISCONNECTED if sites else claude_session.FINISHED, web=list(SEARCH))

    project_news.look(run=page_closed)
    assert project_news.shown()["items"][0]["what"] == "A builder won the contract."

    def page_says_nothing(system, task, reader, *, sites=(), **kw):  # opened, but nothing on it held: the search's line is no newer reading of the page
        return claude_session.Answer(text=json.dumps({"news": [item(A, what="" if sites else "Only a line of the search.")]}), ended=claude_session.FINISHED, web=list(SEARCH))

    project_news.look(run=page_says_nothing)
    assert project_news.shown()["items"][0]["what"] == "A builder won the contract."
    def page_gives_no_meaning(system, task, reader, *, sites=(), **kw):
        return claude_session.Answer(text=json.dumps({"news": [item(A, what="A builder won the contract.", means="" if sites else "A guess of the search.")]}), ended=claude_session.FINISHED, web=list(SEARCH))

    project_news.look(run=page_gives_no_meaning)
    assert project_news.shown()["items"][0]["means"] == "Work can begin."
    project_news.look(run=session([item(A, what="Not confirmed by its publisher: a builder won.")]))
    project_news.look(run=session([item(A, what="A builder won the contract.")]))
    assert project_news.shown()["items"][0]["what"].startswith("Not confirmed")


def test_the_reader_is_asked_for_short_words_and_whether_it_is_this_project():
    """Owner, 25 Dec 2026: the news on the Dashboard must be easier to read."""
    for asked in (project_news.BRIEF, project_news.OPEN):
        assert "at most 18 words" in asked and "at most 14 words" in asked and '"About this project:"' in asked.replace("\\", "") and '"Only nearby:"' in asked.replace("\\", "")
