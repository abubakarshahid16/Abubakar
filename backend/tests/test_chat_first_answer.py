"""Faster chat answers (`chat_first_answer`; owner, 24 and 25 Dec 2026). Invented documents and questions; the app is played.

Acceptance points, written before the module:
  F1 the question is searched and its best clause opened by code before the app's first request, inside what the person may read;
  F2 the written answer is on the screen before its second check, only when code found every quote, under words that say it is being checked;
  F3 what the check changed is said beside the finished answer, old words and new; an unchanged answer says nothing;
  F4 an answer the check leaves nothing of is taken off the screen again; a Stop keeps what was shown and says the check did not finish;
  F5 the way-back switch: off, nothing is searched ahead and nothing is shown before the end.
"""

from __future__ import annotations

import pytest

from app import chat_agentic, chat_first_answer, chat_stream
from app.config import settings
from tests.test_agentic_rag_chat import ALL, App, finish, library  # noqa: F401 - the invented library is an autouse fixture

QUESTION = "hazardous service: which plan?"
RIGHT = 'Flush Plan 53B is needed [S1 "The flush plan shall be Plan 53B for hazardous service"].'
POINTS = [{"point": "flush plan", "sources": [1], "answered": True}]


@pytest.fixture(autouse=True)
def on(library, monkeypatch):  # noqa: F811 - the fixture imported above
    monkeypatch.setattr(settings, "chat_first_answer_enabled", True)


@pytest.fixture
def turn():
    t = chat_stream.open_turn(owner="u", conversation_id="c")
    token = chat_stream.bind(t)
    yield t
    chat_stream.unbind(token)


def events(t):
    out = []
    while not t.events.empty():
        out.append(t.events.get())
    return out


def changes(*pairs):
    return ("finish", {"points": POINTS, "changes": [{"old": a, "new": b} for a, b in pairs]})


def ask(app, **kw):
    return chat_agentic.answer(QUESTION, provider=app, allowed_document_ids=ALL, **kw)


def test_f1_the_first_request_already_carries_the_passage_and_its_whole_clause():
    app = App([[finish(RIGHT, POINTS)], [changes()]])
    result = ask(app)
    first = app.seen[0]["transcript"]
    assert "CODE HAS ALREADY SEARCHED" in first and "Plan 53B" in first
    assert len(app.seen) == 2 and result["answer"].startswith("Flush Plan 53B is needed")
    assert "secret" not in app.seen[0]["carried"] and "grade 46" not in first  # a paper outside the person's grants is never searched


def test_f1_a_clause_is_opened_by_the_number_of_its_passage(monkeypatch):
    asked = []
    real = chat_agentic.ChatInvestigation.run_tool
    monkeypatch.setattr(
        chat_agentic.ChatInvestigation, "run_tool", lambda self, name, inp: asked.append((name, inp)) or real(self, name, inp)
    )
    monkeypatch.setattr("app.search.search", lambda q, **kw: {"hits": [
        {"document_id": "ctr", "page_start": 1, "page_end": 1, "section": "7.2 Flush plan", "text": "The flush plan shall be Plan 53B for hazardous service.", "rerank_score": 1.0},
        {"document_id": "ctr", "page_start": 1, "page_end": 1, "section": "7.2 Flush plan", "text": "The barrier fluid shall be as INV-STD-200 requires.", "rerank_score": 0.9},
    ] if "ctr" in kw["allowed_document_ids"] else []})  # fmt: skip
    ask(App([[finish(RIGHT, POINTS)], [changes()]]))
    assert [(n, i.get("clause")) for n, i in asked if n == "read_clause"] == [("read_clause", "7.2")]  # once, not once for each passage


def test_f1_a_fault_in_the_search_ahead_leaves_the_app_to_search_by_itself(monkeypatch):
    monkeypatch.setattr(chat_agentic.ChatInvestigation, "run_tool", lambda *_a: (_ for _ in ()).throw(RuntimeError("no index")))
    app = App([[finish("The documents do not say it.")], [changes()]])
    ask(app)
    assert "CODE HAS ALREADY SEARCHED" not in app.seen[0]["transcript"]


def test_f2_the_answer_is_shown_before_its_second_check(turn):
    shown_when_asked = []

    class Watching(App):
        def reason(self, packet, cancel=None):
            shown_when_asked.append(list(turn.shown))
            return super().reason(packet, cancel)

    result = ask(Watching([[finish(RIGHT, POINTS)], [changes()]]))
    assert shown_when_asked[0] == [] and "Plan 53B" in shown_when_asked[1][0]
    got = events(turn)
    where = next(i for i, (e, _d) in enumerate(got) if e == "delta")
    assert got[where - 1] == ("step", {"label": "First answer, being checked", "count": None, "done": False})
    assert got[where][1]["replace"] is True and "still being checked" in got[where][1]["text"]
    assert not any("the check" in n for n in result["notices"])  # nothing changed: nothing said


def test_f2_an_answer_with_a_quote_that_is_not_there_is_not_shown_early(turn):
    wrong = RIGHT + ' Seals are welded [S1 "the seals shall be welded to the casing"].'
    ask(App([[finish(wrong, POINTS)], [changes((' Seals are welded [S1 "the seals shall be welded to the casing"].', ""))]]))
    assert not [e for e, _d in events(turn) if e == "delta"]


def test_f3_a_changed_answer_says_what_it_said_before_and_what_it_says_now(turn):
    result = ask(
        App([[finish(RIGHT, POINTS)], [changes(("Flush Plan 53B is needed", "Flush Plan 53B is needed for hazardous service only"))]])
    )
    said = [n for n in result["notices"] if n.startswith("Corrected after the check.")]
    assert said == [
        'Corrected after the check. First shown: "Flush Plan 53B is needed." Now: "Flush Plan 53B is needed for hazardous service only."'
    ]


def test_f3_the_words_of_a_change():
    one = "**Ten days.** [S1]\n- From receipt.\n- Friday counts."
    assert chat_first_answer.corrections(one, one.replace("[S1]", "[S2]")) == []
    assert chat_first_answer.corrections(one, one.replace("- Friday counts.", "")) == ['Taken out after the check: "Friday counts."']
    assert chat_first_answer.corrections(one, one + "\n- Holidays do not.") == ['Added after the check: "Holidays do not."']
    long = "\n".join(f"Line {n} says one thing." for n in range(6))
    assert chat_first_answer.corrections(long, "Something else altogether.") == [chat_first_answer.REWRITTEN]
    many = chat_first_answer.corrections(
        "\n".join(f"Row {n} is {n}." for n in range(20)), "\n".join(f"Row {n} is {n if n % 4 else 'x'}." for n in range(20))
    )
    assert len(many) == 4 and many[-1].startswith("2 more")
    cut = chat_first_answer.corrections("Short.", "word " * 100)
    assert cut[0].endswith(' ..."')  # a cut is marked


GONE = 'It is welded [S1 "the seals shall be welded to the casing"].'


def test_f4_an_answer_the_check_leaves_nothing_of_is_taken_off_the_screen(turn, monkeypatch):
    monkeypatch.setattr(settings, "chat_evidence_labels_enabled", False)  # a point that is not there is removed: nothing is left
    assert ask(App([[finish(RIGHT, POINTS)], [("finish", {"answer": GONE, "points": POINTS})]], corrected=GONE)) is None
    deltas = [d for e, d in events(turn) if e == "delta"]
    assert len(deltas) == 2 and deltas[-1] == {"text": "", "replace": True} and turn.shown == []


def test_f3_an_answer_turned_around_is_said(turn):
    other = 'The plan is needed only there [S1 "for hazardous service"].'
    result = ask(App([[finish(RIGHT, POINTS)], [("finish", {"answer": other, "points": POINTS})]]))
    said = next(n for n in result["notices"] if n.startswith("Corrected after the check."))
    assert "Flush Plan 53B is needed" in said and "The plan is needed only there" in said


def test_f4_a_stop_during_the_check_keeps_what_was_shown(turn):
    class Stopped(App):
        def reason(self, packet, cancel=None):
            if self.seen:
                turn.cancel.set()
            return super().reason(packet, cancel)

    result = ask(Stopped([[finish(RIGHT, POINTS)], [changes()]]))
    assert result["cancelled"] and "Plan 53B" in result["answer"] and result["notices"] == [chat_first_answer.STOPPED_NOTE]


def test_f4_a_check_that_did_not_finish_is_said(turn):
    result = ask(App([[finish(RIGHT, POINTS)], []]))  # the app answers the challenge with nothing
    assert chat_first_answer.UNFINISHED_NOTE in result["notices"]


def test_f5_off_nothing_is_searched_ahead_and_nothing_is_shown_early(turn, monkeypatch):
    monkeypatch.setattr(settings, "chat_first_answer_enabled", False)
    app = App([[("search_library", {"query": "hazardous service"})], [finish(RIGHT, POINTS)], [changes()]])
    ask(app)
    assert "CODE HAS ALREADY SEARCHED" not in app.seen[0]["transcript"]
    assert not [e for e, _d in events(turn) if e == "delta"]
