"""The assistant as an analyst (`chat_analyst`; owner, 25 Dec 2026). Invented queries and papers; the Claude session is a stand-in.

  A1 the session gets every question the person may see, and of one with a file they may not open the number and standing only;
  A2 a quote is shown as found only where its words stand: on its page, or in the question it names; a paper outside the rights proves nothing;
  A3 a count is held to the questions it names, a chart is counted here, and a number that stands nowhere is named;
  A4 a question with a reply on record is marked by code; one that does not exist is left out;
  A5 no answer (switch off, no program, an ended session, another form) gives None, so Chat's own ways answer; a stop is a stop;
  A6 the papers behind the answer are kept with it, so a right taken away later withholds it;
  A7 in Chat only a question asked in the panel, that code did not count, goes there.
"""

from __future__ import annotations

import contextlib
import json

import pytest

from app import chat, chat_analyst, chat_continuation, claude_host, claude_session, db
from app.config import settings
from tests.test_chat_queries import (
    storage,  # noqa: F401 - the seeded queries are its fixture
)
from tests.test_wp009_tq_agent import _doc

QUOTE = "The off-gas header shall be alloy steel in all sour service areas."
SAID = {
    "headline": "Two questions wait for one material decision.",
    "cards": [{"title": "Off-gas pipe", "text": "The contract asks for alloy steel.", "tag": "2 questions", "tone": "risk", "questions": ["TQ-9052", "CFC-7"], "sources": [1]}],
    "why": "It fixes what is bought.", "decide": {"what": "Fix the material.", "who": "Materials lead"}, "against": "The licensor may ask for more.", "limits": "", "chart": None,
    "counts": [{"number": 2, "questions": ["TQ-9052", "CFC-7"]}],
    "evidence": [{"n": 1, "document_id": "spec", "page": 1, "clause": "7.2", "quote": QUOTE}],
}  # fmt: skip


@pytest.fixture(autouse=True)
def ready(storage, monkeypatch):  # noqa: F811
    _doc("spec", "INV-SPEC-100.pdf", f"7.2 Material. {QUOTE} It is 12 inch.", role="CONTRACT_DOCUMENT", number="INV-SPEC-100")
    _doc("secret", "INV-SPEC-999.pdf", f"7.2 Material. {QUOTE}", role="CONTRACT_DOCUMENT", number="INV-SPEC-999")
    monkeypatch.setattr(settings, "assistant_analyst_enabled", True)
    monkeypatch.setattr(claude_host, "lane_on", lambda feature: True)
    monkeypatch.setattr(claude_session, "program", lambda: "claude")
    monkeypatch.setattr("app.claude_approved.refusal", lambda *a, **k: None)


class OnRecord:
    """A row whose reply is on record."""

    status = chat_analyst.inbox.ON_RECORD

    def __init__(self, row):
        self.row = row.row


def attach(query, doc):
    with db.connect() as conn:
        conn.execute("INSERT INTO query_attachments(id,message_id,document_id,filename,media_type,size_bytes,created_at) SELECT ?, id, ?, 'invented.pdf', 'application/pdf', 1, 'x' FROM query_messages WHERE query_id=?", (f"a-{query}", doc, query))


def ask(said=None, *, ended=claude_session.FINISHED, seen=None, opens=(("read_pages", {"document_id": "spec", "first_page": 1}),), text=None, **over):
    def run(system, task, reader, **kw):
        if seen is not None:
            seen.append(task)
        for name, arguments in opens:
            reader.call(name, arguments)
        return claude_session.Answer(text=text if text is not None else json.dumps(SAID | (said or {})), ended=ended, model="claude-invented", requests=1, calls=len(opens), seconds=2.0)

    return chat_analyst.answer("What hurts us most?", **({"user_id": "u1", "is_admin": False, "allowed": frozenset({"spec"}), "run": run} | over))


def test_a1_every_question_the_person_may_see_and_no_other():
    seen = []
    out = ask(seen=seen)
    assert out["analysis"]["questions"] == 10 and "TQ-9052 |" in seen[0] and "CFC-7 |" in seen[0]
    assert "TQ-9099" not in seen[0] and "Hidden Contractor" not in seen[0]


def test_a1_a_question_with_a_file_outside_the_rights_gives_its_number_and_standing_only():
    attach("q02", "secret")
    seen = []
    out = ask(seen=seen)
    line = next(x for x in seen[0].split("\n") if x.startswith("TQ-9052 |"))
    assert "may not open" in line and "Invented title 9052" not in seen[0]
    assert out["analysis"]["closed"] == 1 and "secret" not in out["context_document_ids"]


def test_a1_a_question_the_send_gate_holds_back_keeps_its_words_here(monkeypatch):
    attach("q02", "spec")
    monkeypatch.setattr(chat_analyst, "_refused", lambda ids, attachments=False: attachments)
    seen = []
    ask(seen=seen)
    assert "Invented title 9052" not in seen[0] and "Invented title 9051" in seen[0]


def test_a2_a_quote_is_found_only_where_it_stands():
    got = ask()["analysis"]
    assert got["evidence"][0] | {"name": ""} == {"n": 1, "document_id": "spec", "page": 1, "clause": "7.2", "quote": QUOTE, "found": True, "name": ""}
    assert got["cards"][0]["proven"] is True
    wrong = ask({"evidence": [{"n": 1, "document_id": "spec", "page": 1, "clause": "7.2", "quote": "The off-gas header shall be carbon steel in all areas."}]})["analysis"]
    assert wrong["evidence"][0]["found"] is False and wrong["cards"][0]["proven"] is False
    outside = ask({"evidence": [{"n": 1, "document_id": "secret", "page": 1, "clause": "", "quote": QUOTE}]})["analysis"]
    assert outside["evidence"] == [] and outside["cards"][0]["proven"] is False


def test_a2_a_quote_from_a_question_stands_in_that_question():
    got = ask({"evidence": [{"n": 1, "question": "TQ-09052", "quote": "status: Awaiting approval | came 2026-12-23 (days ago: 1)"}, {"n": 2, "question": "TQ-9051", "quote": "nobody ever wrote these seven words here"}]})
    first, second = got["analysis"]["evidence"]
    assert first["found"] and first["question"] == {"id": "q02", "ref": "TQ-9052"} and not second["found"]


def test_a3_counts_and_numbers_are_checked():
    assert ask()["analysis"]["unchecked"] == []
    got = ask({"headline": "17 questions wait and 450 bar is asked.", "counts": [{"number": 17, "questions": ["TQ-9052"]}]})["analysis"]
    assert set(got["unchecked"]) == {"17", "450"}
    assert ask({"headline": "5 questions wait.", "counts": [{"number": 5, "questions": ["TQ-9052"]}]})["analysis"]["unchecked"] == ["5"]
    chart = ask({"chart": {"title": "By subject", "parts": [{"label": "Pipe", "questions": ["TQ-9051", "TQ-9052", "TQ-1"], "count": 99}, {"label": "Civil", "questions": ["TQ-9053"]}]}})["analysis"]["chart"]
    assert [p["count"] for p in chart["parts"]] == [2, 1]


def test_a4_a_reply_on_record_is_marked_and_an_unknown_question_left_out(monkeypatch):
    real = chat_analyst.listed

    def on_record(*a, **k):
        out = real(*a, **k)
        out.rows["CFC-7"] = OnRecord(out.rows["CFC-7"])
        return out

    monkeypatch.setattr(chat_analyst, "listed", on_record)
    card = ask({"cards": [SAID["cards"][0] | {"questions": ["CFC-7", "CFC-99", "TQ-9052"]}]})["analysis"]["cards"][0]
    assert [q["ref"] for q in card["questions"]] == ["CFC-7", "TQ-9052"] and card["on_record"] == 1


@pytest.mark.parametrize("over", ({"ended": claude_session.TOO_LONG}, {"text": "I could not."}, {"text": '{"cards": []}'}, {"text": "[]"}))
def test_a5_no_usable_answer_is_none(over):
    assert ask(**over) is None and ask() is not None  # and the next question is not blocked


def test_a5_switch_program_and_stop(monkeypatch):
    stopped = ask(ended=claude_session.STOPPED)
    assert stopped["answer_type"] == "cancelled" and stopped["answer"] is None and "analysis" not in stopped
    monkeypatch.setattr(claude_session, "program", lambda: None)
    assert ask() is None
    monkeypatch.setattr(claude_session, "program", lambda: "claude")
    monkeypatch.setattr(settings, "assistant_analyst_enabled", False)
    assert ask() is None


@pytest.mark.parametrize("said", ({"cards": "x", "evidence": 3, "counts": [1], "decide": [], "chart": [], "why": None}, {"cards": [{"title": "A", "questions": "TQ-9052", "sources": 1, "tone": "loud"}]},
                                  {"evidence": [{"n": "1", "quote": QUOTE}, {"n": 1, "document_id": ["spec"], "quote": QUOTE}], "chart": {"parts": None}}))  # fmt: skip
def test_a5_odd_parts_are_left_out_never_a_fault(said):
    assert ask(said)["analysis"]["headline"] == SAID["headline"]


def test_a6_the_papers_behind_the_answer_go_with_it():
    attach("q02", "spec")
    out = ask(opens=(), before_papers=frozenset({"earlier"}))
    assert out["context_document_ids"] == ["earlier", "spec"]
    assert {"analysis"} <= set(chat._PAYLOAD_KEYS) & set(chat._LIFTED)


@pytest.mark.parametrize("question, panel, goes", (("Which decision would settle most of our open work?", True, True), ("Which decision would settle most of our open work?", False, False),
                                                   ("How many TQs are overdue?", True, False)))  # fmt: skip
def test_a7_in_chat_only_the_panels_open_questions_go_there(monkeypatch, question, panel, goes):
    asked, stack = [], contextlib.ExitStack()

    def analyst(typed, **kw):
        asked.append(kw)
        return chat_analyst._chat(typed, chat_analyst.checked(json.dumps(SAID | {"evidence": []}), chat_analyst.Listed(), chat_analyst.library_reader.Reader(()), ""),
                                  claude_session.Answer(text="", ended=claude_session.FINISHED, model="m", requests=1, calls=0, seconds=1.0), "generated") | {"context_document_ids": []}

    turn = chat_continuation.AppTurn(frozenset({"spec"}), 0, stack)
    monkeypatch.setattr(chat_continuation, "current_app_turn", lambda: turn)
    monkeypatch.setattr(chat_analyst, "answer", analyst)
    if not panel:
        monkeypatch.setattr("app.intent.is_collection_summary", lambda *a, **k: 1 / 0)  # the next way reached: this test ends there
    made = chat.create_conversation(owner_user_id="u1")
    with stack, contextlib.suppress(*(() if panel else (ZeroDivisionError,))):
        message = chat.ask(made["id"], question, tier="generated", model="claude", allowed_document_ids=frozenset({"spec"}), analyst=panel)["assistant_message"]
    assert bool(asked) is goes
    if goes:
        assert asked[0]["allowed"] == {"spec"} and asked[0]["user_id"] == "u1"
        assert message["analysis"]["headline"] == SAID["headline"] and message["answer_type"] == "generated"
