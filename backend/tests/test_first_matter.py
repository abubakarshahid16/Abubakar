"""What comes first is decided in one place (`first_matter`), for the Dashboard and the assistant alike. Invented points only."""

from __future__ import annotations

from datetime import date

import pytest

from app import (
    access,
    assistant_opening,
    assistant_today,
    chat,
    chat_analyst,
    chat_queries,
    chat_quick,
    first_matter,
    letters,
    money_terms,
)
from tests.test_assistant_today import client  # noqa: F401
from tests.test_chat_queries import (  # noqa: F401 - the seeded store
    ask,
    mail,
    seed,
    storage,
)

TODAY = date(2027, 3, 10)
BOSS = access.AccessScope(user_id="u1", allowed_document_ids=frozenset({"mine"}), unrestricted=True)


def card(title: str, tone: str = "risk", proven: bool = True, **over) -> dict:
    return {"title": title, "text": f"{title} matters.", "tone": tone, "proven": proven, "short": None, "do": "Write to them.", "questions": [], "answered": []} | over


def reading(*cards, made: str = "2027-03-10T06:00:00+00:00", **over) -> dict:
    return {"allowed": True, "state": "ready", "made_at": made, "cards": list(cards), "looked_at": None, "trouble": None} | over


@pytest.mark.parametrize(
    ("day", "money", "first"),
    [
        (reading(card("Yard")), reading(card("Fence")), ("money", 0)),  # money comes before the day
        (reading(card("Yard")), reading(card("Fence", "info")), ("day", 0)),  # a risk comes before what is only to be checked
        (reading(card("Yard", "info")), reading(card("Pump", proven=False), card("Fence", "info")), ("money", 1)),  # what no paper proves leads nothing
        (reading(card("Yard")), reading(card("Fence"), made="2027-03-06T06:00:00+00:00"), ("day", 0)),  # money read four days ago
        (reading(card("Yard")), reading(card("Fence"), made="2027-03-07T06:00:00+00:00"), ("money", 0)),
        (reading(card("Yard"), made="2027-03-09T06:00:00+00:00"), reading(), None),  # the reading of yesterday
        (reading(card("Yard"), made="2027-03-09T06:00:00+00:00", looked_at="2027-03-10T05:00:00+00:00"), reading(), ("day", 0)),  # nothing new since
        (reading(card("Yard"), made="2027-03-08T06:00:00+00:00", trouble="It did not work."), reading(), ("day", 0)),
        (reading(card("Yard"), state="running"), {"allowed": True, "state": "none"}, None),
        (reading(card("Yard", proven=False)), reading(), None),
    ],
)
def test_the_rule(day, money, first):
    assert first_matter.pick(day, money, TODAY) == first


@pytest.mark.parametrize("question", ["What is most urgent?", "what's the most urgent thing today", "what should I decide first", "What do we have to do first today?", "what comes first", "please tell me what is the most important matter now", "what is urgent", "which is the most urgent?", "most urgent", "which one is most urgent"])
def test_the_question_is_known(question):
    assert first_matter.asked(question)


@pytest.mark.parametrize("question", ["what is the most urgent CFC", "most urgent tq", "what should I decide first about the pump", "what is most urgent for the welding team", "what is important in the contract", "which is more important?", "which one is more urgent", ""])
def test_a_question_with_a_condition_goes_its_own_way(question):
    assert not first_matter.asked(question)


@pytest.fixture
def two(monkeypatch, storage):  # noqa: F811
    """The two readings of today, as the Dashboard shows them."""
    held = {assistant_today.TODAY.table: reading(card("Yard data")), money_terms.READING.table: reading(card("The fence letter", answered=["TQ-9001"]))}
    monkeypatch.setattr(assistant_today, "allowed", lambda scope: scope.is_admin)
    monkeypatch.setattr(assistant_today, "shown", lambda scope, about=assistant_today.TODAY: held[about.table])
    monkeypatch.setattr(assistant_today, "rests_on", lambda scope, about: frozenset({"mine"}))
    monkeypatch.setattr(first_matter.inbox, "saudi_day", lambda value: TODAY)
    monkeypatch.setattr(first_matter.inbox, "today", lambda: TODAY)
    monkeypatch.setattr(letters, "overview", lambda scope, today: {"rows": []})
    return held


def test_the_dashboard_the_opening_and_the_answer_name_the_same_matter(two, client):  # noqa: F811
    page = client.get("/api/assistant/first").json()
    assert page == {"of": "money", "index": 0, "title": "The fence letter"}
    rows = chat_queries._rows("u1", True, None)
    opened = assistant_opening.opening(rows, BOSS, None, None, [])
    assert opened["first"] == "The fence letter." and opened["first_one"] and "KJO has already answered TQ-9001" in opened["first_why"]
    assert opened["also"] and all("fence" not in a["text"] for a in opened["also"])  # the counts come after it
    said = chat_quick.answer(opened["first_ask"], allowed=frozenset({"mine"}), user_id="u1", is_admin=True)
    assert said["answer"].startswith("**Decide first: The fence letter.**") and "KJO has already answered TQ-9001" in said["answer"] and "Start today" not in said["answer"]
    assert said["context_document_ids"] == ["mine"]  # a right taken away withholds the answer too
    assert "No AI wrote this" not in str(said["quick"]["how"])
    beside = chat_quick.answer("what is most urgent", allowed=frozenset({"mine"}), user_id="u1", is_admin=True, alone=False)
    assert beside["answer"].startswith("**Decide first: The fence letter.**") and "This is over all contractor questions and letters." in beside["answer"]
    # it reopens for who may see every question, attachments of the questions included, and for nobody else
    kept = {"context_document_ids": ["mine", "attachment"], "quick": said["quick"]}
    readable = frozenset({"mine", "attachment"})
    assert chat_analyst.still_open(kept, user_id="u1", is_admin=True, readable=readable) and not chat_analyst.still_open(kept, user_id="u1", is_admin=True, readable=frozenset({"mine"}))
    assert not chat_analyst.still_open(kept, user_id="u1", is_admin=False, readable=readable)
    work = chat_quick.answer("what do I have to do today", allowed=frozenset({"mine"}), user_id="u1", is_admin=True)
    assert work["answer"].startswith("**Decide first: The fence letter.**")


def test_who_may_not_see_the_readings_gets_the_counts_only(two):
    scope = access.AccessScope(user_id="u1", allowed_document_ids=frozenset({"mine"}), unrestricted=False)
    assert first_matter.now(scope) is None and first_matter.for_the_reader(scope) == ("", frozenset())
    opened = assistant_opening.opening(chat_queries._rows("u1", False, frozenset()), scope, None, None, [])
    assert not opened["first_one"] and "fence" not in str(opened)
    assert chat_quick.answer("what is most urgent", allowed=frozenset({"mine"}), user_id="u1") is None  # the lists answer as before


def test_the_assistants_own_thinking_is_told_the_order_only_when_its_papers_may_go(two, monkeypatch):
    monkeypatch.setattr(chat_analyst, "hand_over", lambda ids: ids)
    told, papers = first_matter.for_the_reader(BOSS)
    assert '"The fence letter"' in told and "Never call another matter the most urgent" in told and papers == {"mine"}
    monkeypatch.setattr(chat_analyst, "hand_over", lambda ids: frozenset())
    assert first_matter.for_the_reader(BOSS) == ("", frozenset())


def test_a_fault_takes_away_the_matter_and_never_the_answer(two, monkeypatch, client):  # noqa: F811
    two[money_terms.READING.table]["cards"][0]["tone"] = two[assistant_today.TODAY.table]["cards"][0]["tone"] = "info"
    calm = chat_quick.answer("what is most urgent", allowed=frozenset({"mine"}), user_id="u1", is_admin=True)
    assert "no risk is proven by a paper" in str(calm["quick"]["how"])
    monkeypatch.setattr(assistant_today, "shown", lambda *a, **k: 1 / 0)
    assert first_matter.known(BOSS) is None and first_matter.for_the_reader(BOSS) == ("", frozenset())
    assert chat_quick.answer("what do I have to do today", allowed=frozenset({"mine"}), user_id="u1", is_admin=True)["answer"].startswith("**Start today")


def test_in_chat_the_same_matter_comes_beside_an_open_question_and_after_another_answer(two):
    made = chat.create_conversation(owner_user_id="u1")["id"]
    for query in (None, "q03", None):  # the first words of a conversation, beside an open question, and as a later turn
        said = chat.ask(made, "which is the most urgent?", tier="generated", model="claude", allowed_document_ids=frozenset({"mine"}), query_attachment_ids=frozenset(), include_unowned_records=True, query_id=query)["assistant_message"]
        assert said["text"].startswith("**Decide first: The fence letter.**"), said["text"]
    listed = chat.ask(made, "which is the most urgent CFC?", tier="generated", model="claude", allowed_document_ids=frozenset({"mine"}), query_attachment_ids=frozenset(), include_unowned_records=True)["assistant_message"]
    assert "fence" not in listed["text"]
