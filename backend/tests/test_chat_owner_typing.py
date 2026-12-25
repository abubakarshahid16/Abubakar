"""Short, misspelled and double questions are counted by code at once (owner, 25 Dec 2026: "it still stumbles over short or misspelled
questions"; live, a misspelled count waited ten seconds for Claude to read it). Every number here was worked out by hand from the invented
queries of `test_chat_queries`. The reader stands for Claude's reading step: none of these may reach it."""

from __future__ import annotations

import pytest

from app import chat_queries, chat_quick, letters
from tests.test_chat_queries import (
    storage,  # noqa: F401 - autouse: invented queries on an invented day
)
from tests.test_chat_quick import FILES, files  # noqa: F401


def by_code(question: str) -> str | None:
    def reader(_question, _beside):
        raise AssertionError(f"asked Claude to read {question!r}")

    who = {"user_id": "u1", "is_admin": True}
    out = chat_quick.answer(question, allowed=frozenset(FILES), **who) or chat_queries.answer(question, readable=frozenset(FILES), reader=reader, **who)
    return (out or chat_queries.library_count(question, allowed_document_ids=frozenset(FILES), **who) or {}).get("answer")


CHECKS = "**3 TQs** with a reply for an engineer to check"


@pytest.mark.parametrize("question,starts", (
    ("which tq wait for engineer", CHECKS), ("which tqs are waiting for engineer", CHECKS), ("tqs waiting for enginer to chek", CHECKS), ("tq for engineer", CHECKS),
    ("show me tqs not checked", CHECKS), ("how many tqs were not checked by engineer", CHECKS),
    ("which cfc need engineer", "**1 CFC** with a reply for an engineer to check"), ("whch replis wait for enginer check", "**4 contractor questions** with a reply for an engineer to check"),
    ("how mny tq recived", "**7 TQs** in all"), ("tq cnt", "**7 TQs** in all"), ("total tq", "**7 TQs** in all"),
    ("wich cfc are late", "**1 CFC** overdue"), ("late cfc", "**1 CFC** overdue"), ("giv me list of late cfc", "**1 CFC** overdue"), ("tq ovrdue", "**2 TQs** overdue"),
    ("hwo many cfc we got tis week", "**1 CFC** received since 20 Dec 2026"), ("new cfc", "**1 CFC** received since 20 Dec 2026"),
    ("which tqs r not aproved", "**4 TQs** still open and not approved yet"), ("hw many tqs r open", "**5 TQs** still open"), ("tqs we didnt answer", "**5 TQs** still open"),
    ("how much tq left", "**5 TQs** still open"), ("cfc not answerd", "**4 CFCs** still open"), ("how many cfc still pendng and not replyed", "**4 CFCs** still open"),
    ("how many tq n cfc", "**11 contractor questions** in all (7 TQs, 4 CFCs)"), ("tq cfc status", "**11 contractor questions** in all (7 TQs, 4 CFCs)"),
    ("which one is most urgent", "Start with **INV-ABC-XYZ-TQ-09099**"), ("which tqs shoud i check first", "Start with **INV-ABC-XYZ-TQ-09099**"), ("most urgent cfc", "Start with **INV-ABC-XYZ-CFC-00007**"),
    ("which tq is oldest", "The **oldest** by the day it came, of 7 TQs in all"), ("which cfc is newest", "The **newest** by the day it came, of 4 CFCs in all"),
    ("how many contarcts do we have", "3 contract documents"),
))  # fmt: skip
def test_it_is_counted_at_once(files, question, starts):  # noqa: F811
    assert (by_code(question) or "").startswith(starts)


def test_a_word_put_right_is_said():
    assert by_code("cfc not answerd").endswith("I read \u201canswerd\u201d as \u201canswered\u201d.")
    assert "I read" not in by_code("cfc not answered")


@pytest.mark.parametrize("question,first,second", (
    ("how many tq recieved and how many answerd", "**7 TQs** in all", "**1 TQ** with our reply sent"),
    ("how many tq did we receive and which are late", "**7 TQs** in all", "**2 TQs** overdue"),
    ("how many tqs came this week and how many are late", "**3 TQs** received since 20 Dec 2026", "**2 TQs** overdue, whenever they came"),
    ("how many late tqs and how many cfcs came this week", "**2 TQs** overdue", "**1 CFC** received since 20 Dec 2026"),
    ("how many tqs came today and how many cfcs came yesterday", "**2 TQs** received on 24 Dec 2026.", "**0 CFCs** received on 23 Dec 2026."),
    ("how many tqs are late and how many are open", "**2 TQs** overdue", "**5 TQs** still open"),
    ("how many tqs came in november and how many of them are open", "**2 TQs**", "Of those, **0 TQs** still open"),
    ("which tqs are late and which cfcs are due today", "**2 TQs** overdue", "**0 CFCs** due on 24 Dec 2026"),
    ("which tqs are late and which are open", "**2 TQs** overdue", "**5 TQs** still open"),
    ("how many overdue tqs and how many of those are from sample steel", "**2 TQs** overdue", "Of those, **1 TQ** from Sample Steel Co"),
    ("which tqs are late and which of them are from sample steel", "**2 TQs** overdue", "Of those, **1 TQ** from Sample Steel Co"),
    ("how many open tqs and how many of them from civil", "**5 TQs** still open", "Of those, **1 TQ** of discipline CIVIL"),
    ("how many tqs came this week and how many of those are open", "**3 TQs** received since 20 Dec 2026", "Of those, **3 TQs** still open"),
    ("how many tqs from sample steel and which ones are late", "**3 TQs** from Sample Steel Co", "Of those, **1 TQ** overdue"),
    ("how many tq how many cfc", "**7 TQs** in all", "**4 CFCs** in all"),
))  # fmt: skip
def test_two_questions_in_one_line_both_get_their_number(question, first, second):
    out = by_code(question)
    if question.startswith("which") and question.endswith("open"):
        assert "By number: TQ-9099, TQ-9053." in out  # the screen lists the second; the first's numbers are said
    assert -1 < out.find(first) and second in out and (not second.startswith("Of those") or out.index(first) < out.index(second)) and out.count("Counted on 24 Dec 2026") == 1


@pytest.mark.parametrize("question", (
    "how many tqs from sample steel and how many are late", "how many tqs came this week and how many approved",
    "how many tqs are late and why", "how many tqs are open and what do they ask", "how many tqs did the engineer reject", "which tq is most urgent for piping",
    "how many tqs and how many cfcs are late", "how many tqs and how many cfcs came this week", "how many tqs were not checked by contractor", "tqs waiting for engine",
    "how many tqs from sample steel are open and how many cfcs are open", "how many tqs from sample steel and how many cfcs are late", "how many civil tqs and how many cfcs are open",
    "how many tqs assigned to me and how many cfcs are late", "how many late tqs and how many cfcs from sample steel", "how many tqs from sample steel and how many cfcs", "how many tq came today and how many cfc", "how many tqs are late and how many cfcs", "how many tqs are late and how many from sample steel",
    "how many tqs are open and how many for piping", "how many tqs came this week and how many from sample steel",
    "how many tqs replied by engineer", "which engineer checks tqs",
))  # fmt: skip
def test_what_code_cannot_place_whole_is_still_read_by_claude(question):
    read = []
    chat_queries.answer(question, user_id="u1", is_admin=True, readable=frozenset(), reader=lambda q, beside: read.append(q))
    assert read == [question]


@pytest.mark.parametrize("question,starts,named", (("how many tqs are late and which", "**2 TQs** overdue", 2), ("how many cfc late and which ones", "**1 CFC** overdue", 1), ("how many tqs are open and which are they", "**5 TQs** still open", 5)))
def test_and_which_names_the_ones_just_counted(question, starts, named):
    out = by_code(question)
    assert out.startswith(starts) and out.count("INV-ABC-XYZ-") == named


@pytest.mark.parametrize("question", ("what does the contract say about delay penalties for the contractor", "how many contracts and tqs we have"))
def test_a_question_for_the_papers_or_the_library_does_not_wait_for_that_reading(files, question):  # noqa: F811
    by_code(question)


def test_the_letters_are_counted_as_their_own_page_does(monkeypatch):
    def row(n, side=letters.IN, state=letters.OPEN, late=0):
        return {"letter": f"L-{n}", "reference": f"INV-L-{n}", "side": side, "state": state, "days_late": late, "document_id": f"d{n}"}

    held = {"rows": [row(1, late=9), row(2), row(3, state=letters.ANSWERED), row(4, side=letters.OUT, state=None), row(5, state=letters.CONFIRM, late=3)]}
    monkeypatch.setattr(letters, "overview", lambda scope, today: held)
    for question in ("how many letter", "how many letters from contractor", "which letters need reply", "where are the letters", "how mny leters are late"):
        out = chat_quick.answer(question, allowed=frozenset(), user_id="u1")
        assert out["quick"]["parts"][0]["head"] == "The app holds 5 letters. 2 letters need our reply."
        assert [p["text"] for p in out["quick"]["parts"][0]["points"]] == [
            "4 came from the contractor and 1 is ours.",
            "2 have no reply that the app knows. 1 is past the reply date, the longest by 9 days: INV-L-1.",
            "There is also 1 with a reply found that a person must confirm.",
        ]
        assert out["context_document_ids"] == ["d1", "d2", "d3", "d4", "d5"]


def test_the_letters_about_money_are_listed_at_once(monkeypatch):
    """Live, 25 Dec 2026: "which letters are about money and late" took 80 to 157 s, and the Letters page knew it."""
    def row(n, kind="contract", side=letters.IN, state=letters.OPEN, late=0, due=None, subject="Invented subject"):
        return {"letter": f"L-{n}", "reference": f"INV-L-{n}", "side": side, "state": state, "days_late": late, "document_id": f"d{n}", "kind": kind, "due": due, "due_doubt": False, "subject": subject}

    held = {"rows": [row(1, late=9), row(2, due="2027-01-05", subject=None), row(3, kind="technical", late=30), row(4, side=letters.OUT, state=None), row(5, state=letters.CONFIRM), row(6, late=12), row(7)]}
    monkeypatch.setattr(letters, "overview", lambda scope, today: held)
    for question in ("which letters are about money and late", "wich leters about payment", "how many letters on claims", "show me the money letters", "list all letters on cost and claims"):
        out = chat_quick.answer(question, allowed=frozenset(), user_id="u1")
        part = out["quick"]["parts"][0]
        assert part["head"] == "4 letters on contract, money or claims wait for our reply; 2 are past the reply date.", question
        assert [p["text"] for p in part["points"]] == ["INV-L-6, 12 days late: Invented subject", "INV-L-1, 9 days late: Invented subject", "INV-L-2, reply by 5 January 2027",
                                                       "And 1 more on the Letters page.", "1 more has a reply that was found or written; a person must confirm it."]  # fmt: skip
        assert out["context_document_ids"] == ["d1", "d2", "d5", "d6", "d7"]
    assert chat_quick.answer(chat_quick.MONEY_ASK, allowed=frozenset(), user_id="u1") is None  # what they say is the reader's
    held["rows"] = held["rows"][2:3]
    assert chat_quick.answer("letters about money", allowed=frozenset(), user_id="u1")["quick"]["parts"][0]["head"].startswith("No letter on contract, money or claims waits")


@pytest.mark.parametrize("question", ("how much do the letters cost", "what do the letters claim", "how much money do letters need", "which letters are not about money", "what do letters say about cost", "letters about cost of the pump",
    "how much do the claim letters cost us", "what can the claim letters cost", "what is the total cost of all the claim letters", "how much money do the claims letters need"))
def test_what_letters_cost_is_for_the_papers(question):
    assert not chat_quick.asks_letters(question)


@pytest.mark.parametrize("question", ("what does letter 38 say", "letter from contractor about delay", "is there a letter about the pump", "write a letter", "how many letters today", "which letters did contractor not reply", "how many letters are waiting for contractor", "how many answered letters",
    "how many letters did we answer", "which contractor has late letters", "which is the latest letter", "which better answer", "what is better to answer now", "which latter is open", "how many litter", "how many letters did we reply to", "how many letters have reply",
    "what does the letter say", "how many tqs and letters are open"))
def test_what_a_letter_says_is_for_the_papers(question):
    assert not chat_quick.asks_letters(question)


def test_answered_counts_a_reply_on_record_too(monkeypatch):
    """Live, 25 Dec 2026: "how many answered" began with 0 while 21 had a reply on record."""
    whole = chat_queries.inbox.describe

    def described(conn, rows, readable=None):
        lines = whole(conn, rows, readable)
        lines["q03"] = {**lines["q03"], "status": chat_queries.inbox.ON_RECORD, "days_left": None, "on_record": {"state": "signed", "replied_on": "2026-12-15", "source": "register", "held": True}}
        return lines

    monkeypatch.setattr(chat_queries.inbox, "describe", described)
    out = by_code("how many tq answerd")
    assert out.startswith("**2 TQs** answered so far.\nSent by the app: 1. With a reply on record that went out another way: 1.") and out.count("INV-ABC-XYZ-TQ-") == 2 and out.count("have a reply on record") == 0 and out.count("has a reply on record") == 0
    assert by_code("how many tqs were sent").startswith("**1 TQ** with our reply sent")  # sent by the app is another question


def test_with_no_letters_it_says_so():
    assert chat_quick.answer("which letters are about money and late", allowed=frozenset(), user_id="u1")["answer"].startswith("**I find no letters in the list")  # never "none waits"
    assert chat_quick.answer("how many letters", allowed=frozenset(), user_id="u1")["answer"].startswith("**I find no letters in the list on the Letters page.**")
