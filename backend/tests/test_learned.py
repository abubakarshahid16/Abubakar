"""What the assistant learned (`learned`; owner, 25 Dec 2026). Invented words; the Claude session is a stand-in.

  L1 a correction in use goes with a later question, named as a person's word, and the answer shows it; one that waits or was taken back does not;
  L2 it goes only to a person who may see all that the corrected answer rested on, and only while the app may have those papers;
  L3 a figure that stands only in a correction is not "found";
  L4 only an administrator puts one in use; its writer may take it back; a count cannot be corrected here;
  L5 how a person likes answers goes with their own questions only, never with a reading made for everybody.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import access, chat, chat_analyst, db, learned
from app.config import settings
from app.main import app
from tests.test_chat_analyst import (  # noqa: F401 - the invented papers and session
    SAID,
    ask,
    attach,
    ready,
    storage,
)
from tests.test_wp009_tq_agent import _doc

RIGHT = "The header is stainless steel since the letter of 3 May, 47 metres of it."


@pytest.fixture
def answered():
    """An answer u1 got, stored in their conversation."""
    out = ask()
    made = chat.create_conversation(owner_user_id="u1")
    with db.connect() as conn:
        for n, (role, text, payload) in enumerate((("user", "What hurts us most?", None), ("assistant", out["answer"], out)), 1):
            conn.execute("INSERT INTO messages(id,conversation_id,ordinal,role,text,payload,created_at) VALUES (?,?,?,?,?,?,'x')", (f"m{n}", made["id"], n, role, text, payload and json.dumps(payload)))
    return made["id"]


def given(monkeypatch=None, **over):
    """(what the session was told, the answer)"""
    seen: list = []
    return (out := ask(seen=seen, **over)) and seen[0], out


def test_l1_a_correction_in_use_goes_with_a_later_question(answered):
    kept = learned.correct(answered, "m2", RIGHT, user_id="u1", is_admin=False)
    assert kept["state"] == learned.WAITS and RIGHT not in given()[0]
    assert learned.change(kept["id"], learned.IN_USE, user_id="boss", is_admin=True)
    told, out = given()
    assert RIGHT in told and "person's word, not a paper" in told and told.index(RIGHT) < told.index("THE MANAGER ASKS")
    assert [x["said"] for x in out["analysis"]["lessons"]] == [RIGHT]
    assert learned.change(kept["id"], learned.TAKEN_BACK, user_id="u1", is_admin=False)
    told, out = given()
    assert RIGHT not in told and "lessons" not in out["analysis"]


def test_l2_it_goes_only_to_who_may_see_what_it_rested_on(answered, monkeypatch):
    learned.correct(answered, "m2", RIGHT, user_id="u1", is_admin=True)
    assert RIGHT in given()[0]
    assert RIGHT not in given(allowed=frozenset())[0]  # not the paper
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET owner_user_id='u2', assignee_user_id=NULL")
    assert RIGHT not in given()[0]  # not the questions
    assert RIGHT in given(is_admin=True)[0]
    monkeypatch.setattr(chat_analyst, "_refused", lambda ids, attachments=False: "spec" in ids)
    assert RIGHT not in given(is_admin=True)[0]


def test_l2_the_answer_it_helped_closes_with_its_papers(monkeypatch):
    _doc("loose", "invented form.pdf", "x")
    attach("q02", "loose")
    monkeypatch.setattr(learned, "for_question", lambda *a, **k: ([{"id": 1, "question": "q", "said": RIGHT, "day": "2030-01-02"}], frozenset({"elsewhere"}), frozenset({"q-other"})))
    out = given()[1]
    assert "elsewhere" in out["context_document_ids"] and "q-other" in out["analysis"]["given"]


def test_l3_a_figure_only_a_person_gave_is_not_found(answered):
    learned.correct(answered, "m2", RIGHT, user_id="u1", is_admin=True)
    out = ask({"headline": "The header is 47 metres long."})
    assert "47" in out["analysis"]["unchecked"]


def test_l3_it_is_still_not_found_in_the_next_answer(answered):
    learned.correct(answered, "m2", RIGHT, user_id="u1", is_admin=True)
    out = ask({"headline": "The header is 47 metres long and 12 inch."})
    with db.connect() as conn:
        for n, (role, text, payload) in enumerate((("user", "How long?", None), ("assistant", out["answer"], out)), 3):
            conn.execute("INSERT INTO messages(id,conversation_id,ordinal,role,text,payload,created_at) VALUES (?,?,?,?,?,?,'x')", (f"m{n}", answered, n, role, text, payload and json.dumps(payload)))
    seen: list = []
    again = ask({"headline": "As said, 47 metres of 12 inch."}, conversation_id=answered, seen=seen)
    assert "The header is 47 metres long" in seen[0] and again["analysis"]["unchecked"] == ["47"]


@pytest.mark.parametrize("said", [{"limits": "The 47 metres comes from a correction; no paper has it."}, {"decide": {"what": "Fix it.", "who": "The lead of the 47 metres"}},
                                  {"evidence": [{"n": 1, "document_id": "spec", "page": 1, "clause": "", "quote": "The header is 47 metres long."}]}])  # fmt: skip
def test_l3_no_part_of_an_earlier_answer_proves_a_number(answered, said):
    out = ask(said)
    with db.connect() as conn:
        for n, (role, text, payload) in enumerate((("user", "How long?", None), ("assistant", out["answer"], out)), 3):
            conn.execute("INSERT INTO messages(id,conversation_id,ordinal,role,text,payload,created_at) VALUES (?,?,?,?,?,?,'x')", (f"m{n}", answered, n, role, text, payload and json.dumps(payload)))
    assert "47" in ask({"headline": "The header is 47 metres long."}, conversation_id=answered)["analysis"]["unchecked"]


def test_l3_the_persons_own_number_and_a_found_quote_are_no_doubt(answered):
    with db.connect() as conn:
        conn.execute("INSERT INTO messages(id,conversation_id,ordinal,role,text,created_at) VALUES ('m3',?,3,'user','And over 47 metres?','x')", (answered,))
    assert ask({"headline": "Over 47 metres the same."}, conversation_id=answered)["analysis"]["unchecked"] == []


def test_l5_the_daily_reading_is_made_without_corrections(answered):
    learned.correct(answered, "m2", RIGHT, user_id="u1", is_admin=True)
    assert RIGHT not in given(facts="the app's own")[0] and RIGHT not in given(facts="")[0]


def test_a_fault_here_never_ends_the_question(answered, monkeypatch):
    learned.correct(answered, "m2", RIGHT, user_id="u1", is_admin=True)
    monkeypatch.setattr(learned, "for_question", lambda *a, **k: 1 / 0)
    assert given()[1]["analysis"]["headline"]


def test_l4_new_words_wait_while_the_approved_ones_stay_in_use(answered):
    first = learned.correct(answered, "m2", RIGHT, user_id="u1", is_admin=False)["id"]
    learned.change(first, learned.IN_USE, user_id="boss", is_admin=True)
    second = learned.correct(answered, "m2", "It is copper, not steel.", user_id="u1", is_admin=False)["id"]
    assert RIGHT in given()[0] and "copper" not in given()[0]
    learned.change(second, learned.IN_USE, user_id="boss", is_admin=True)
    assert RIGHT not in given()[0] and "copper" in given()[0]


def test_l1_many_corrections_the_nearest_are_given(answered):
    with db.connect() as conn:
        rests = json.dumps({"context_document_ids": [], "analysis": {"given": []}})
        learned._tables(conn)
        for n in range(30):
            conn.execute("INSERT INTO assistant_lessons(message_id, question, said, rests_on, state, made_by, made_at) VALUES (?,?,?,?,?,?,?)", (f"x{n}", "Who paints the tank roof?", f"Painter number {n}", rests, learned.IN_USE, "u1", "2030-01-02"))
        conn.execute("INSERT INTO assistant_lessons(message_id, question, said, rests_on, state, made_by, made_at) VALUES ('y','What hurts most?','The flare hurts most',?,?,'u1','2030-01-01')", (rests, learned.IN_USE))
    got, _p, _g = learned.for_question("what hurts us most", user_id="u1", is_admin=False, readable=frozenset(), files=frozenset())
    assert [x["said"] for x in got] == ["The flare hurts most"]


def test_every_correction_in_use_is_counted(answered, monkeypatch):
    learned.correct(answered, "m2", RIGHT, user_id="u1", is_admin=True)
    with db.connect() as conn:
        for n in range(14):
            conn.execute("INSERT INTO assistant_lessons(message_id, question, said, rests_on, state, made_by, made_at) SELECT ?, 'Who paints?', 'A painter', rests_on, state, made_by, made_at FROM assistant_lessons WHERE message_id='m2'", (f"x{n}",))
    may = {"user_id": "u1", "is_admin": False, "files": frozenset()}
    readable = frozenset({"spec"})
    assert learned.in_use(**may, readable=readable) == 15 and learned.in_use(**may, readable=frozenset()) == 0
    monkeypatch.setattr(learned, "connect", None)
    assert learned.in_use(**may, readable=readable) == 0


def test_l5_a_persons_way_goes_with_their_own_questions_only():
    learned.set_way("Short, with the cost first", "u1")
    assert "Short, with the cost first" in given()[0]
    assert "Short, with the cost first" not in given(user_id="u2")[0]
    assert "Short, with the cost first" not in given(facts="the app's own")[0]
    learned.set_way("", "u1")
    assert "LIKES ANSWERS" not in given()[0]


@pytest.mark.parametrize("answered,shown", (
    ("Which insurance must the contractor hold? Four policies, all before work starts.", []), ("The header is stainless steel.", ["steel"]), ("Plan for 47 metres.", ["steel"]),
    ("As corrected on 3 May, ask first.", ["steel", "forklift", "short"]), ("Who lifts the forklifts of KJO?", ["forklift"]), ("The contract says that the contractor signs.", []), ("In 2026 the correction factor is one.", []), ("Who pays the crane? KJO pays it.", ["short"])))
def test_only_a_correction_that_bears_on_the_answer_stands_under_it(answered, shown):
    lessons = [{"id": "steel", "question": "What is the header made of?", "said": RIGHT}, {"id": "forklift", "question": "What must KJO bring?", "said": "KJO lifts with forklifts since 2026, the contract says."}, {"id": "short", "question": "Who pays?", "said": "No, KJO pays."}]
    assert [x["id"] for x in learned.bearing_on(lessons, answered)] == shown


@pytest.mark.parametrize("way,short", (("short, with the cost first", True), ("Keep it brief", True), ("not too short please", False), ("not short", False), ("with a table", False), ("in fewer words", True), ("don't be short", False), ("avoid short answers", False), ("no short answers please", False), ("list material shortages first", False), ("explain cost shortfalls", False)))
def test_short_is_told_with_its_measure(way, short):
    assert learned.as_way(way).startswith(way) and ("in the headline;" in learned.as_way(way)) is ("first" in way) and ("at most 20 words" in learned.as_way(way)) is short


def test_switched_off_nothing_is_given(answered, monkeypatch):
    learned.correct(answered, "m2", RIGHT, user_id="u1", is_admin=True)
    learned.set_way("Short", "u1")
    monkeypatch.setattr(settings, "assistant_learning_enabled", False)
    told, _out = given()
    assert RIGHT not in told and "LIKES ANSWERS" not in told


def test_l4_the_page(answered):
    client = TestClient(app, base_url="http://127.0.0.1")

    def as_(user, admin=False):
        app.dependency_overrides[access.current_scope] = lambda: access.AccessScope(user_id=user, allowed_document_ids=frozenset({"spec"}), unrestricted=admin)

    def put(n, state):
        return client.put(f"/api/assistant/lessons/{n}", json={"state": state}).status_code

    try:
        as_("u2")
        assert client.post("/api/assistant/lessons", json={"message_id": "m2", "said": RIGHT}).status_code == 404  # another person's conversation
        assert client.post("/api/assistant/lessons", json={"message_id": "none", "said": RIGHT}).status_code == 404
        as_("u1")
        assert client.post("/api/assistant/lessons", json={"message_id": "m1", "said": RIGHT}).status_code == 422
        assert client.post("/api/assistant/lessons", json={"message_id": "m2", "said": "x" * 700}).status_code == 422
        assert client.post("/api/assistant/lessons", json={"message_id": "m2", "said": "The old words"}).status_code == 200
        got = client.post("/api/assistant/lessons", json={"message_id": "m2", "said": RIGHT}).json()
        assert [(x["said"], x["state"], x["mine"]) for x in got["lessons"]] == [(RIGHT, "waits", True), ("The old words", "taken back", True)] and not got["may_approve"]
        number = got["lessons"][0]["id"]
        assert put(number, "in use") == 404
        as_("u2")
        assert client.get("/api/assistant/lessons").json()["lessons"] == [] and put(number, "taken back") == 404
        as_("boss", admin=True)
        assert client.get("/api/assistant/lessons").json()["may_approve"] and put(number, "in use") == 200
        as_("u1")
        assert client.get("/api/assistant/lessons").json()["lessons"][0]["state"] == "in use" and put(number, "taken back") == 200
        assert put(10**30, "taken back") == 422
        assert client.put("/api/assistant/way", json={"said": "Short"}).json()["way"] == "Short"
    finally:
        app.dependency_overrides.pop(access.current_scope)
