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
import threading
import re
from datetime import date

import pytest

from app import (
    chat,
    chat_analyst,
    chat_continuation,
    claude_approved,
    claude_host,
    claude_session,
    db,
)
from app.config import settings
from tests.test_chat_queries import (
    storage,  # noqa: F401 - the seeded queries are its fixture
)
from tests.test_wp009_tq_agent import _doc

REAL_GATE = claude_approved.refusal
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


def ask(said=None, *, answer=None, ended=claude_session.FINISHED, seen=None, opens=(("read_pages", {"document_id": "spec", "first_page": 1}),), text=None, **over):
    def run(system, task, reader, **kw):
        if seen is not None:
            seen.append(task)
        for name, arguments in opens:
            reader.call(name, arguments)
        return claude_session.Answer(text=text if text is not None else json.dumps(SAID | (said or {})), ended=ended, model="claude-invented", requests=1, calls=len(opens), seconds=2.0)

    return (answer or chat_analyst.answer)("What hurts us most?", **({"user_id": "u1", "is_admin": False, "allowed": frozenset({"spec"}), "run": run} | over))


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
    assert "may not be used here" in line and "Invented title 9052" not in seen[0]
    assert out["analysis"]["closed"] == 1 and "secret" not in out["context_document_ids"]


def test_a1_a_question_the_send_gate_holds_back_keeps_its_words_here(monkeypatch):
    attach("q02", "spec")
    monkeypatch.setattr(chat_analyst, "_refused", lambda ids, attachments=False: attachments)
    seen = []
    ask(seen=seen)
    assert "Invented title 9052" not in seen[0] and "Invented title 9051" in seen[0]


def test_a1_an_approved_reply_is_not_called_a_draft():
    records = chat_analyst.listed("u1", False, frozenset({"spec"}))
    assert "OUR APPROVED REPLY:" in chat_analyst._read_question(records, "TQ-9054") and "OUR DRAFT:" in chat_analyst._read_question(records, "TQ-9052")


def _q06(*statements):
    with db.connect() as conn:
        for statement in statements:
            conn.execute(statement)
    records = chat_analyst.listed("u1", False, frozenset({"spec"}))
    return records.stands["TQ-9056"], chat_analyst._read_question(records, "TQ-9056")


SENT = "INSERT INTO query_sends(id,query_id,draft_id,idempotency_key,to_addresses,cc_addresses,state,created_at,is_test) VALUES ('s9','q06',{},'k9','[]','[]','sent','2026-11-27T09:00:00Z',{})"
SHELL = "UPDATE technical_queries SET resolution_reason='The form this e-mail brought has its own query now: INV-9.' WHERE id='q06'"
APPROVED = "INSERT INTO query_decisions(id,query_id,draft_id,actor_user_id,decision,created_at) VALUES ('d9','q06','{}','u1','approve','2026-11-27T09:00:00Z')"


@pytest.mark.parametrize("known", ([], [SENT.format("'d-q06'", 1)], [SHELL], ["UPDATE technical_queries SET status='duplicate' WHERE id='q06'"]))
def test_a1_a_closed_question_nobody_answered_is_no_reply(known):
    """Closing a record approves nothing, nor does a test copy or the approval of another version: its draft must not be held against another reply."""
    stands, given = _q06("DELETE FROM query_decisions WHERE query_id='q06'", "DELETE FROM query_sends WHERE query_id='q06'", *known)
    assert stands == chat_analyst.NO_REPLY and f"status: {chat_analyst.NO_REPLY}" in given and chat_analyst.NEVER_SENT in given and "APPROVED REPLY" not in given
    got = ask({"cards": [SAID["cards"][0] | {"questions": [{"q": "TQ-9056", "words": chat_analyst.NO_REPLY}]}]})["analysis"]
    assert got["cards"][0]["questions"] == [{"id": "q06", "ref": "TQ-9056", "status": chat_analyst.NO_REPLY}]
    assert "1 closed without a known reply" in chat_analyst.as_text(got) and got["settled"] == ["TQ-9056"]


@pytest.mark.parametrize("known,said", (
    ([APPROVED.format("d-q06")], "OUR APPROVED REPLY:"), ([SENT.format("'d-q06'", 0)], "OUR APPROVED REPLY:"), ([SENT.format("'d-old'", 0)], "not known that it had these words"),
    ([APPROVED.format("d-old")], "not known that it had these words"),
))  # fmt: skip
def test_a1_a_closed_question_keeps_the_reply_that_was_approved_or_sent(known, said):
    if "d-old" in known[0]:
        known = ["INSERT INTO query_drafts(id,query_id,version,answer,created_at) VALUES ('d-old','q06',0,'An earlier invented reply.','x')", *known]
    stands, given = _q06("DELETE FROM query_decisions WHERE query_id='q06'", "DELETE FROM query_sends WHERE query_id='q06'", *known)
    assert stands == "Closed" and said in given and chat_analyst.NEVER_SENT not in given


@pytest.mark.parametrize("how", ("a person closed it", "held in the library", "the list of replies"))
def test_a1_a_question_closed_by_a_reply_of_kjo_says_so(monkeypatch, how):
    """A reply outside the app closes a question without any approval here: it is known, and our draft does not count beside it."""
    from app import technical_query_records as R

    reason = {"a person closed it": R.RECORDED + "an invented register, 2026-11-20", "held in the library": R.HELD}.get(how, "")
    if not reason:
        monkeypatch.setattr(R, "of", lambda row, last: {"state": R.REPLIED} if row["id"] == "q06" else None)
    stands, given = _q06("DELETE FROM query_decisions WHERE query_id='q06'", f"UPDATE technical_queries SET resolution_reason='{reason}' WHERE id='q06'")
    assert stands == chat_analyst.KJO_REPLIED and "A KJO REPLY IS ON RECORD" in given and "OUR DRAFT (KJO's own reply counts" in given
    got = ask({"cards": [SAID["cards"][0] | {"questions": [{"q": "TQ-9056", "words": chat_analyst.KJO_REPLIED}]}]})["analysis"]
    assert got["cards"][0]["on_record"] == 1
    assert got["cards"][0]["answered"] == ["TQ-9056"] and "days ago" not in given
    for text, known in (("Read our reply to TQ-9056.", ["TQ-9056"]), ("Letter L-9056 of the list, 9056 papers.", [])):  # a bare number names no question
        card = ask({"cards": [SAID["cards"][0] | {"title": "One thing", "tag": "", "questions": [], "text": text}]})["analysis"]["cards"][0]
        assert (card["answered"], "TQ-9056" in card["names"]) == (known, True)


def test_a1_a_question_that_waits_is_never_called_answered():
    """Approved, not sent: KJO's word is not out yet, so the card does not say that it is."""
    card = ask({"cards": [SAID["cards"][0] | {"questions": [], "text": "Answer TQ-9054 this week."}]})["analysis"]["cards"][0]
    assert "TQ-9054" in card["names"] and card["answered"] == []
    assert "never advise to answer it" in chat_analyst.BRIEF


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
    assert first["found"] and first["question"] == {"id": "q02", "ref": "TQ-9052", "status": "Awaiting approval"} and not second["found"]


def test_a2_a_cost_named_on_the_form_is_given_and_proves_its_point():
    words = "The larger header is a Change with Cost Impact for the widget plant"
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET ref_key='ABC-TQ-9052', attachment_context=? WHERE id='q02'", (json.dumps([{"filename": "form.pdf", "page": 1, "text": f"TQ No: ABC-TQ-9052\n{words}."}]),))
    seen = []
    got = ask({"cards": [SAID["cards"][0] | {"questions": [{"q": "TQ-9052", "words": "Change with Cost Impact"}]}], "evidence": [{"n": 1, "question": "TQ-9052", "quote": words}]}, seen=seen)["analysis"]
    assert "ITS FORM ALSO SAYS: " in seen[0] and words in seen[0]
    assert got["evidence"][0]["found"] and got["cards"][0]["proven"] and [q["ref"] for q in got["cards"][0]["questions"]] == ["TQ-9052"]


def draft(query, answer, *, citations=(), earlier=None):
    with db.connect() as conn:
        conn.execute("UPDATE query_drafts SET answer=?, citations_json=?, earlier_rulings_json=? WHERE query_id=?", (answer, json.dumps(list(citations)), json.dumps(earlier or {}), query))


def test_a2_our_own_draft_or_a_status_line_proves_nothing():
    draft("q02", "The pipe wall may be reduced to half by our reading [to be checked].")
    for quote, where in (("The pipe wall may be reduced to half", "draft"), ("status: Awaiting approval | came 2026-12-23", "record")):
        got = ask({"evidence": [{"n": 1, "question": "TQ-9052", "quote": quote}]})["analysis"]
        assert got["evidence"][0]["found"] and got["evidence"][0]["where"] == where and got["cards"][0]["proven"] is False


@pytest.mark.parametrize("clause, shown", (("7.2", "7.2"), ("99.9", ""), ("Annex Z", ""), ("Material", "Material")))
def test_a2_a_clause_is_shown_only_where_it_stands(clause, shown):
    got = ask({"evidence": [{"n": 1, "document_id": "spec", "page": 1, "clause": clause, "quote": QUOTE}]})["analysis"]
    assert got["evidence"][0]["clause"] == shown
    lost = ask({"evidence": [{"n": 1, "document_id": "spec", "page": 1, "clause": clause, "quote": "nobody ever wrote these seven words here"}]})["analysis"]
    assert lost["evidence"][0]["clause"] == ""


@pytest.mark.parametrize("rests", ({"citations": [{"document_id": "secret"}]}, {"earlier": {"documents": ["secret"]}}, {"earlier": {"queries": ["q11"]}}, {"earlier": ["odd"]}))
def test_a1_a_draft_resting_on_what_the_person_may_not_see_stays_out(rests):
    draft("q02", "MARKER words of a hidden paper.", **rests)
    seen = []
    out = ask(seen=seen)
    assert "MARKER" not in seen[0] and "Invented title 9052" in seen[0] and out["analysis"]["drafts_out"] == 1
    assert "secret" not in out["context_document_ids"]


def test_a1_a_document_answer_earlier_in_the_chat_closes_no_draft(monkeypatch):
    monkeypatch.setattr("app.claude_approved.refusal", REAL_GATE)
    _doc("old", "INV-OLD.pdf", "x")
    draft("q02", "MARKER words.", citations=[{"document_id": "spec"}])
    for earlier in (False, True):
        seen = []
        with chat_continuation.app_turn(frozenset({"spec", "old"}), 0) as turn:
            if earlier:
                turn.declare(["old"])
            out = ask(seen=seen, allowed=frozenset({"spec", "old"}))
        assert "MARKER" in seen[0] and out["analysis"]["drafts_out"] == 0


def test_a1_a_draft_resting_on_a_paper_blocked_since_stays_out(monkeypatch):
    draft("q02", "MARKER words.", citations=[{"document_id": "spec"}])
    seen = []
    assert "spec" in ask(seen=seen, opens=())["context_document_ids"] and "MARKER" in seen[0]
    monkeypatch.setattr(chat_analyst, "_refused", lambda ids, attachments=False: "spec" in ids)
    seen.clear()
    ask(seen=seen, opens=())
    assert "MARKER" not in seen[0]


def test_a1_a_long_draft_is_given_whole_and_a_very_long_list_is_cut_the_same_for_all(monkeypatch):
    draft("q02", "word " * 800 + "LASTWORD")
    seen = []
    ask(seen=seen)
    assert "LASTWORD" in seen[0]
    monkeypatch.setattr(chat_analyst, "LIST_MAX", 3000)
    seen.clear()
    ask(seen=seen)
    assert "LASTWORD" not in seen[0] and " ..." in seen[0]
    got = ask({"evidence": [{"n": 1, "question": "TQ-9052", "quote": "word word word word word LASTWORD"}]}, opens=(("read_question", {"number": "TQ-09052"}), ("read_question", {"number": "TQ-9099"})))
    assert got["analysis"]["evidence"][0]["found"]  # held to the whole draft, not to what the list had room for


def test_a1_a_cut_question_can_be_opened_whole_and_no_other(monkeypatch):
    draft("q02", "word " * 800 + "LASTWORD")
    records = chat_analyst.listed("u1", False, frozenset({"spec"}))
    reader = chat_analyst.library_reader.Reader((), more=((chat_analyst.READ_QUESTION, lambda number: chat_analyst._read_question(records, number)),))
    assert "LASTWORD" in reader.call("read_question", {"number": "TQ-9052"})[0][0]["text"]
    assert "not on the list" in reader.call("read_question", {"number": "TQ-9099"})[0][0]["text"]
    assert chat_analyst.READ_QUESTION["name"] in [t["name"] for t in reader.tools]


def test_a3_counts_and_numbers_are_checked():
    assert ask()["analysis"]["unchecked"] == []
    got = ask({"headline": "17 questions wait and 450 bar is asked.", "counts": [{"number": 17, "questions": ["TQ-9052"]}]})["analysis"]
    assert got["unchecked"] == ["450"] and got["uncounted"] == ["17"]
    assert ask({"headline": "5 questions wait.", "counts": [{"number": 5, "questions": ["TQ-9052"]}]})["analysis"]["uncounted"] == ["5"]
    chart = ask({"chart": {"title": "By subject", "parts": [{"label": "Pipe", "questions": ["TQ-9051", "TQ-9052", "TQ-1"], "count": 99}, {"label": "Civil", "questions": ["TQ-9053"]}]}})["analysis"]["chart"]
    assert [p["count"] for p in chart["parts"]] == [2, 1]


@pytest.mark.parametrize("words, missed", (("9 questions wait for one decision.", ["9"]), ("Six open pipe questions wait.", ["Six"]), ("Two questions wait.", []), ("The limit is 7 years.", []), ("Two decisions settle nine questions.", ["nine"]), ("14 of the CFCs wait.", ["14"]), ("It is asked in six questions.", ["six"]),
    ("KJO has 30 days to reply.", []), ("It takes 14 days for replies.", []), ("Clause 7 covers both questions.", []), ("A 12 inch pipe question.", []), ("Since 2024 no replies came.", []),
    ("Revision 3 changes the replies.", []), ("See page 40 of our drafts.", []), ("Three papers and two questions.", []), ("TQ-14 and CFC-7: other questions.", [])))
def test_a3_a_number_of_questions_needs_the_questions_it_counts(words, missed):
    assert ask({"headline": words})["analysis"]["uncounted"] == missed


def test_a4_a_reply_on_record_is_marked_and_an_unknown_question_left_out(monkeypatch):
    real = chat_analyst.listed

    def on_record(*a, **k):
        out = real(*a, **k)
        out.rows["CFC-7"] = OnRecord(out.rows["CFC-7"])
        return out

    monkeypatch.setattr(chat_analyst, "listed", on_record)
    card = ask({"cards": [SAID["cards"][0] | {"questions": ["CFC-7", "CFC-99", "TQ-9052"]}]})["analysis"]["cards"][0]
    assert [q["ref"] for q in card["questions"]] == ["CFC-7", "TQ-9052"] and card["on_record"] == 1


@pytest.mark.parametrize("over", ({"ended": claude_session.FAILED}, {"text": "I could not."}, {"text": '{"cards": []}'}, {"text": '{"headline": 5}'}, {"text": '{"headline": ["x"]}'}, {"text": "[]"}))
def test_a5_no_usable_answer_is_none(over):
    assert ask(**over) is None and ask() is not None  # and the next question is not blocked


def test_a5_a_fault_never_ends_the_turn(monkeypatch):
    assert ask({"evidence": [{"n": 1, "document_id": "spec", "page": 10**20, "clause": "", "quote": QUOTE}]})["analysis"]["evidence"][0]["found"] is False
    json.dumps(ask({"headline": "Half a pair \ud800 here"}), ensure_ascii=False).encode("utf-8")
    monkeypatch.setattr(chat_analyst, "listed", lambda *a, **k: 1 / 0)
    assert ask() is None


def test_a5_what_a_second_search_would_not_mend_is_said_at_once(monkeypatch):
    late = ask(ended=claude_session.TOO_LONG)
    assert late["answer_type"] == "guidance" and "8 minutes" in late["answer"]
    monkeypatch.setattr(chat_analyst, "WAIT", 0.01)
    with chat_analyst._SLOTS, chat_analyst._SLOTS:
        assert ask()["answer_type"] != "guidance"  # two places taken (one by the Dashboard's own question): a person is still answered
        with chat_analyst._SLOTS:
            assert ask()["answer"] == chat_analyst.BUSY


def test_a5_a_stop_while_it_waits_is_a_stop(monkeypatch):
    stop = threading.Event()
    stop.set()
    monkeypatch.setattr(chat_analyst, "_SLOTS", threading.Semaphore(0))
    assert ask(stop=stop)["answer_type"] == "cancelled"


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


def opened(conversation, *, user="u1", allowed=("spec",), files=("loose",)):
    readable = frozenset({*allowed, *files})
    return chat.get_messages(conversation, allowed_document_ids=frozenset(allowed), analysis_open=lambda p: chat_analyst.still_open(p, user_id=user, is_admin=False, readable=readable))


def test_a6_it_reopens_with_a_questions_own_file_and_closes_with_the_right_to_the_question(monkeypatch):
    _doc("loose", "invented form.pdf", "x")
    attach("q02", "loose")
    out = ask(allowed=frozenset({"spec"}), attachments=frozenset({"loose"}))
    assert "loose" in out["context_document_ids"]
    made = chat.create_conversation(owner_user_id="u1")
    with db.connect() as conn:
        for n, (role, text, payload) in enumerate((("user", "What hurts us most?", None), ("assistant", out["answer"], out)), 1):
            conn.execute("INSERT INTO messages(id,conversation_id,ordinal,role,text,payload,created_at) VALUES (?,?,?,?,?,?,'x')", (f"m{n}", made["id"], n, role, text, payload and json.dumps(payload)))
    assert opened(made["id"])[1]["analysis"]["headline"] == SAID["headline"]
    seen = []
    ask(seen=seen, attachments=frozenset({"loose"}), conversation_id=made["id"])
    assert "YOU ANSWERED: **" + SAID["headline"] in seen[0]  # "why?" can be asked
    assert chat_continuation.hidden_turns(made["id"], frozenset({"spec"})) == 0  # nothing says that it was kept from the AI
    assert opened(made["id"], files=())[1]["payload"] == {"withheld": True}
    assert chat.get_messages(made["id"], allowed_document_ids=frozenset({"spec"}))[1]["payload"] == {"withheld": True}  # any other history
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET owner_user_id='u2', assignee_user_id=NULL")
    assert opened(made["id"])[1]["payload"] == {"withheld": True}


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


def _kept(out, user="u1"):
    made = chat.create_conversation(owner_user_id=user)["id"]
    with db.connect() as conn:
        for n, (role, text, payload) in enumerate((("user", "What hurts us most?", None), ("assistant", out["answer"], out)), 1):
            conn.execute("INSERT INTO messages(id,conversation_id,ordinal,role,text,payload,created_at) VALUES (?,?,?,?,?,?,'x')", (f"k{n}", made, n, role, text, payload and json.dumps(payload)))
    return made


@pytest.mark.parametrize("tool", (("find_words", {"words": "alloy steel"}), ("list_contents", {"document_id": "spec"}), ("find_documents", {"words": "INV-SPEC-100"})))
def test_a6_a_paper_only_searched_or_quoted_closes_the_answer_too(tool):
    out = ask(opens=(tool,))
    assert out["analysis"]["evidence"][0]["found"] and out["context_document_ids"] == ["spec"]
    made = _kept(out)
    assert opened(made)[1]["analysis"] and opened(made, allowed=())[1]["payload"] == {"withheld": True}
    seen = []
    ask(seen=seen, allowed=frozenset(), conversation_id=made)
    assert QUOTE not in seen[0]


def test_a6_a_quoted_paper_counts_even_if_the_list_of_papers_missed_it():
    out = ask() | {"context_document_ids": []}
    assert not chat_analyst.still_open(out, user_id="u1", is_admin=False, readable=frozenset())


def test_a4_each_question_says_where_it_stands():
    card = ask({"cards": [{"title": "Not approved yet", "questions": ["TQ-9052", "TQ-9054"], "sources": []}]})["analysis"]["cards"][0]
    assert {q["ref"]: q["status"] for q in card["questions"]} == {"TQ-9052": "Awaiting approval", "TQ-9054": "Approved"}
    assert "2 questions: 1 for an engineer to check, 1 approved" in chat_analyst.as_text(ask({"cards": [{"title": "Not approved yet", "questions": ["TQ-9052", "TQ-9054"], "sources": []}]})["analysis"])


def test_a4_a_closed_question_is_not_said_to_be_approved():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='cancelled' WHERE id='q02'")
    assert "OUR APPROVED REPLY" not in chat_analyst._read_question(chat_analyst.listed("u1", False, frozenset({"spec"})), "TQ-9052")


@pytest.mark.parametrize("what, stands", (("Approve and send TQ-9052 today.", True), ("Release the reply.", True), ("Fix the material.", False)))
def test_a3_advice_to_approve_or_send_never_stands_alone(what, stands):
    assert bool(ask({"decide": {"what": what, "who": ""}})["analysis"]["check_first"]) is stands


@pytest.mark.parametrize("said, held, ok", (
    ("It costs USD 12.67 million.", "12,672,322", True), ("It costs USD 12.68 million.", "12,672,322", False), ("It is 12.67 bar.", "12,672,322", False),
    ("It costs 12.67 million and holds 12.67 bar.", "12,672,322", False), ("It costs 450 thousand.", "450,000", True), ("It costs 45 million.", "450,000", False),
))  # fmt: skip
def test_a3_a_pages_own_number_rounded_is_no_doubt_and_any_other_is(said, held, ok):
    assert chat_analyst._rounded(re.search(r"\d[\d.]*", said).group(0), said, held) is ok


def test_a3_a_part_of_a_count_is_held_to_the_questions_too():
    assert "5" in ask({"headline": "5 of 10 questions are late."})["analysis"]["uncounted"]
    assert "Thirteen" in ask({"headline": "Thirteen questions wait."})["analysis"]["uncounted"]


def test_a_page_that_was_not_given_is_not_page_0():
    one = ask({"evidence": [{"n": 1, "document_id": "spec", "quote": "These words stand on no page of it at all."}]})["analysis"]["evidence"][0]
    assert one["page"] is None and "page 0" not in one["name"] and not one["found"]


def test_a_paper_titled_with_a_bare_word_is_named_by_its_file():
    assert chat_analyst._paper_name("CFC, page 1", "INV-CFC-9.pdf") == "INV-CFC-9.pdf, page 1"
    assert chat_analyst._paper_name("INV-SPEC-100, clause 7, page 1", "x.pdf") == "INV-SPEC-100, clause 7, page 1"


@pytest.mark.parametrize("question, goes, web", (
    ("What are the delay penalties and is there a maximum?", True, False), ("How long is the warranty period?", True, False), ("Which valves must be fire safe tested, and to which standard?", True, False),
    ("If two contract papers say different things, which one wins?", True, False), ("What are the long lead items?", True, False), ("Draw a chart of the contract milestones", False, False), ("Compare the two contract schedules", True, False), ("What is the distance on the plot plan between the pump and the tank?", True, False), ("Give me a table of the contract milestones", False, False), ("What is the design pressure of the raw gas compressor", True, False), ("who checked the drawing of the control room, see its title block", True, False), ("How do I size a pump", False, False), ("what value stands in table 3 of the data sheet", True, False), ("what is the boiling point of water", True, False),
    ("how many days do we hav to replay a contractor document sent for review", True, False), ("What must the contractor deliver before handover?", True, False), ("how many days in a leap year", True, False), ("How do I handle a tight deadline", False, False),
    ("list the documents about spare parts", False, False), ("how many days of annual leave does a company give", True, False),
    ("What are the delay penalties and is there a maximum?", False, True), ("Which colour does the painting document name?", True, False),
))  # fmt: skip
def test_a7_the_chat_page_hands_what_the_contract_or_a_standard_settles_to_the_same_reader(monkeypatch, question, goes, web):
    asked, stack = [], contextlib.ExitStack()
    monkeypatch.setattr(chat_continuation, "current_app_turn", lambda: chat_continuation.AppTurn(frozenset({"spec"}), 0, stack))
    monkeypatch.setattr(chat_analyst, "answer", lambda typed, **kw: asked.append(typed) or chat_analyst._says(typed, chat_analyst.BUSY if question.startswith("Which") else "not signed in"))
    monkeypatch.setattr("app.chat_agentic.for_turn", lambda *a, **k: 1 / 0)  # the next way reached: this test ends there
    made = chat.create_conversation(owner_user_id="u1")["id"]
    with stack, pytest.raises(ZeroDivisionError):  # busy, or away: it goes on to the investigation, never ends there
        chat.ask(made, question, tier="generated", model="claude", allowed_document_ids=frozenset({"spec"}), web=web)
    assert bool(asked) is goes


@pytest.mark.parametrize("question, goes", (("what is a gate valve", True), ("plot plan distance pump p-101 to tank", True), ("title block date of cable layout dwg", True), ("How do I size a pump", False), ("how do we get paid under the contract", True), ("the flow diagram of the flare: which drum comes first", True), ("draw the piping of the pump", False),
                                            ("show me a diagram of the flare", False), ("is there a table of the pump loads", True), ("timeline of the contract milestones", False), ("graph the pump pressures", False), ("sketch the layout of the plant", False), ("give the pump loads in table format", False), ("What pumps are best for slurry?", True), ("Prepare a memo on the pump delay", False), ("prepare a transmittal letter for the data sheets", False), ("write a clause about noise", False), ("translate this into Arabic", False), ("make a checklist for the pump test", False), ("who must prepare the memo for the pump test", True), ("Which datasheets are held?", False), ("which pump is bigger, compare the two data sheets", True), ("summarise the pump data sheet", False)))  # fmt: skip
def test_a7_a_word_that_only_names_a_drawing_keeps_the_question_with_the_reader(question, goes):
    from app import chat_agentic

    assert chat_agentic.for_the_reader(question) is goes


@pytest.mark.parametrize("kind", ("generated", "general", "insufficient_evidence"))
@pytest.mark.parametrize("facts", (True, False))
def test_a7_a_question_the_reader_could_not_take_says_so(monkeypatch, facts, kind):
    monkeypatch.setattr(settings, "chat_project_facts_enabled", facts)
    stack = contextlib.ExitStack()
    monkeypatch.setattr(chat_continuation, "current_app_turn", lambda: chat_continuation.AppTurn(frozenset({"spec"}), 0, stack))
    asked: list = []
    monkeypatch.setattr(chat_analyst, "answer", lambda typed, **kw: asked.append(kw["papers"]) or chat_analyst._says(typed, chat_analyst.BUSY))
    monkeypatch.setattr("app.chat_agentic.for_turn", lambda q, **k: chat_agentic_turn(q, kind))
    with stack:
        out = chat.ask(chat.create_conversation(owner_user_id="u1")["id"], "Which colour does the painting document name?", tier="generated", model="claude", allowed_document_ids=frozenset({"spec"}))["assistant_message"]
    assert asked == [True] and chat_analyst.MISSED in out["notices"]


@pytest.mark.parametrize("question", ("what is a gate valve", "what is an open drain"))
@pytest.mark.parametrize("calls", (0, 2))
def test_a7_an_answer_for_which_no_page_was_opened_says_so(question, calls):
    out = chat_analyst.answer(question, user_id="u1", is_admin=True, allowed=frozenset({"spec"}), papers=True, run=lambda *a, **k: claude_session.Answer(text='{"headline": "A valve with a gate."}', ended=claude_session.FINISHED, calls=calls))
    assert chat_analyst.UNREAD in out["analysis"]["check_first"] and chat_analyst.UNREAD in out["answer"] and chat_analyst.UNREAD not in ask()["answer"]


@pytest.mark.parametrize("said, doubtful", (
    ("The tank is 12.5 m from the pump.", []), ("The tank is 12.5 metres away and 3.2 m high.", []), ("The tank is 12.6 m away.", ["12.6"]), ("The load is 12.5 kN.", ["12.5"]), ("It is 12.5 m and weighs 12.5 tonnes.", ["12.5"]),
    ("Report no. 4512 gives it.", []), ("The report 4512 gives it.", []), ("The pressure is 4512.", ["4512"]), ("Report 4512 gives 4512 bar.", ["4512"]), ("Report 4513 gives it.", ["4513"]),
))  # fmt: skip
def test_a3_a_size_in_metres_and_a_papers_own_number_raise_no_alarm(said, doubtful):
    """Three of seven right answers carried "check before using" on right numbers (exam, 25 Dec 2026)."""
    _doc("report", "Layout report 4512.pdf", "All sizes in mm. Tank to pump 12,500. Height 3200. Reference of nothing else.", role="CONTRACT_DOCUMENT", number="INV-LAY-4512")
    out = ask({"headline": said, "cards": [], "counts": [], "decide": {}, "why": "", "against": ""}, allowed=frozenset({"report"}), opens=(("read_pages", {"document_id": "report", "first_page": 1}),))
    assert out["analysis"]["unchecked"] == doubtful


def chat_agentic_turn(question, kind):
    from app import chat_agentic, chat_answers

    return chat_agentic.Turn(result={**chat_answers._base(question, "x"), "answer_type": kind, "answer": "Grey.", "reason": None, "examples": [], "seconds": 1.0})


def test_a_date_a_person_typed_in_goes_with_the_question_and_never_proves_a_number():
    seen: list = []

    def run(system, task, reader, **kw):
        seen.append(task)
        return claude_session.Answer(text='{"headline": "Phase 2 starts on 14 March 2031."}', ended=claude_session.FINISHED)

    out = chat_analyst.answer("when does phase 2 start", user_id="u1", is_admin=True, allowed=frozenset({"spec"}), papers=True, typed_in=("PROJECT FACTS entered by people: 2031-03-14", frozenset({"spec"})), run=run)
    assert "2031-03-14" in seen[0] and "a person typed it into the app" in seen[0] and "spec" in out["context_document_ids"] and "2031" in out["analysis"]["unchecked"]


@pytest.mark.parametrize("question, alone", (("What is the design pressure of the raw gas compressor, and has it a spare?", True), ("What did we reply about the compressor?", False), ("What are the open conflicts on the flare?", False), ("Which questions about the compressor are waiting?", False), ("what does the contractor say of the pump", False), ("compare 10-P-1234 with the data sheet", True)))  # fmt: skip
def test_a_question_the_router_gave_to_the_papers_is_read_without_the_list(question, alone):
    assert chat_analyst.of_the_papers_alone(question, papers=True) is alone
    seen: list = []
    chat_analyst.answer(question, user_id="u1", is_admin=True, allowed=frozenset({"spec"}), papers=True, run=lambda system, task, reader, **kw: seen.append(task) or claude_session.Answer(text='{"headline": "So."}', ended=claude_session.FINISHED))
    assert ("THIS IS A PLAIN QUESTION" in seen[0]) is alone


@pytest.mark.parametrize("question", ("How many contracts are loaded?", "List the company standards"))
def test_a7_what_the_library_can_count_is_not_asked(monkeypatch, question):
    asked = _panel(monkeypatch, question)
    assert not asked


@pytest.mark.parametrize("question", ("Why?", "Explain", "make it shorter"))
def test_a7_a_short_follow_up_is_about_the_analysts_answer(monkeypatch, question):
    assert _panel(monkeypatch, question, after=_kept(ask()))


@pytest.mark.parametrize("question", ("thanks", "hello"))
def test_a7_a_greeting_stays_small_talk(monkeypatch, question):
    assert not _panel(monkeypatch, question, after=_kept(ask()))


def _panel(monkeypatch, question, after=None):
    asked, stack = [], contextlib.ExitStack()
    monkeypatch.setattr(chat_continuation, "current_app_turn", lambda: chat_continuation.AppTurn(frozenset({"spec"}), 0, stack))
    monkeypatch.setattr(chat_analyst, "answer", lambda typed, **kw: asked.append(typed) or chat_analyst._says(typed, "x"))
    with stack:
        chat.ask(after or chat.create_conversation(owner_user_id="u1")["id"], question, tier="generated", model="claude", allowed_document_ids=frozenset({"spec"}), analyst=True)
    return asked


def test_a4_an_approved_question_is_never_left_under_open():
    parts = [{"label": "Pipe", "questions": ["TQ-9052", "TQ-9054"]}, {"label": "Civil", "questions": ["CFC-7"]}]
    out = ask({"headline": "Two open questions wait.", "chart": {"title": "Open questions by subject", "parts": parts}, "counts": [{"number": 2, "questions": ["TQ-9052", "TQ-9054"]}]})["analysis"]
    assert out["settled"] == ["TQ-9054"] and out["chart"]["parts"][0]["stand"] == "1 for an engineer to check, 1 approved"
    assert "Not open any more: TQ-9054 (approved" in chat_analyst.as_text(out) and "2 Pipe (1 for an engineer to check, 1 approved)" in chat_analyst.as_text(out)


@pytest.mark.parametrize("said", ({"headline": "TQ-9054 is unresolved and holds up the pipe."}, {"headline": "Two replies still await approval.", "counts": [{"number": 2, "questions": ["TQ-9052", "TQ-9054"]}]},
                                  {"cards": [{"title": "TQ-9054", "text": "No answer yet."}]}))  # fmt: skip
def test_a4_an_approved_question_is_named_as_such_however_it_is_spoken_of(said):
    assert ask({"cards": [], "counts": []} | said)["analysis"]["settled"] == ["TQ-9054"]


@pytest.mark.parametrize("said", ("The TQ-9052 and CFC-7 drafts contradict each other.", "Our TQ-73 and TQ-39 replies disagree.", "Clause 7.2 questions the pipe.", "The CFC-101 replies need a second look.",
                                  "In 2026 the questions grew.", "The 24 December replies differ.", "Until 30 January 2027 our replies can cost money.",
                                  "The contractor has 30 days, so questions wait.", "Schedule A page 6 settles both questions."))  # fmt: skip
def test_a3_a_number_that_counts_nothing_raises_no_alarm(said):
    assert ask({"headline": said})["analysis"]["uncounted"] == []


@pytest.mark.parametrize("said, wrong", (("5 of the 10 questions are late.", "5"), ("5 out of 10 questions", "5"), ("5 of our 10 questions", "5"), ("5/10 questions", "5"),
                                         ("Of 10 questions, 5 are late.", "5"), ("Twenty-five questions wait.", "Twenty-five"), ("Of the 10 questions, seven wait.", "seven"), ("1200 questions wait.", "1200")))
def test_a3_every_way_to_say_a_count_is_held_to_the_questions(said, wrong):
    assert ask({"headline": said})["analysis"]["uncounted"] == [wrong]


@pytest.mark.parametrize("question", ("hmm", "???", "/quote steel"))
def test_a7_no_long_search_for_a_sound_or_a_command(monkeypatch, question):
    assert not _panel(monkeypatch, question, after=_kept(ask()))


@pytest.fixture
def app_turn_end():
    """What a turn opened is closed with the test: left open, its documents stayed consented for the next test of the same process."""
    with contextlib.ExitStack() as end:
        yield end


@pytest.mark.parametrize("question", ("What should I decide today?", "what should i decide today and why"))
def test_a7_a_decision_is_asked_of_the_analyst_and_counted_only_when_it_cannot_answer(monkeypatch, question, app_turn_end):
    def count(*a, **k):
        raise AssertionError("counted first")

    monkeypatch.setattr("app.chat_queries.answer", count)
    assert _panel(monkeypatch, question)
    monkeypatch.setattr("app.chat_queries.answer", lambda q, **k: chat_analyst._says(q, "counted"))
    monkeypatch.setattr(chat_continuation, "current_app_turn", lambda: chat_continuation.AppTurn(frozenset({"spec"}), 0, app_turn_end))
    monkeypatch.setattr(chat_analyst, "answer", lambda *a, **k: None)
    made = chat.create_conversation(owner_user_id="u1")["id"]
    assert chat.ask(made, question, tier="generated", model="claude", allowed_document_ids=frozenset({"spec"}), analyst=True)["assistant_message"]["text"] == "counted"


def test_a4_a_question_stands_in_a_group_only_by_its_own_words():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET proposed_question='The invented case is not covered by the invented standard.' WHERE id='q02'")
    said = [{"q": "TQ-9052", "words": "not covered by the invented standard"}, {"q": "CFC-7", "words": "asks for something easier than the rule"}, {"q": "TQ-9051"}]
    card = ask({"cards": [{"title": "Cases without a rule", "questions": said, "sources": []}]})["analysis"]["cards"][0]
    assert [q["ref"] for q in card["questions"]] == ["TQ-9052"]


def test_a7_a_count_that_cannot_read_the_whole_question_leaves_it_to_the_analyst(monkeypatch, app_turn_end):
    question = "Which discipline or subject causes most of the questions, and why?"
    partly = {**chat_analyst._says(question, "I could not work out this part"), "part_unread": True}
    monkeypatch.setattr("app.chat_queries.answer", lambda *a, **k: partly)
    assert _panel(monkeypatch, question)
    monkeypatch.setattr(chat_analyst, "answer", lambda *a, **k: None)
    monkeypatch.setattr(chat_continuation, "current_app_turn", lambda: chat_continuation.AppTurn(frozenset({"spec"}), 0, app_turn_end))
    made = chat.create_conversation(owner_user_id="u1")["id"]
    said = chat.ask(made, question, tier="generated", model="claude", allowed_document_ids=frozenset({"spec"}), analyst=True)["assistant_message"]["text"]
    assert "I could not work out this part" in said  # Claude away: what code can say


def test_the_questions_a_sentence_names():
    assert chat_analyst.named_in("TQ-9052/CFC-7, CFC 8/1d2c, TQs 5, 6 and 7; TQ-9 and 30 days") == ["TQ-9052", "CFC-7", "CFC-8/1D2C", "TQ-5", "TQ-6", "TQ-7", "TQ-9"]
    assert ask({"headline": "The CFC-8/1d2c and TQ 9052 drafts disagree on 5 m² questions."})["analysis"]["uncounted"] == []


@pytest.mark.parametrize("said, named", (("TQ-9051/9052", {"TQ-9051", "TQ-9052"}), ("TQs 9051/9052", {"TQ-9051", "TQ-9052"}), ("TQ No. 9052", {"TQ-9052"}), ("TQ\u20119052", {"TQ-9052"}), ("CFC-8/1d2c", {"CFC-8/1D2C"})))
def test_the_ways_a_question_is_named(said, named):
    assert named <= set(chat_analyst.named_in(said)) and "CFC-8" not in chat_analyst.named_in(said)


def test_a4_a_group_by_standing_and_words_with_a_gap_hold():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET proposed_question='The invented case is not covered by the invented standard.' WHERE id='q02'")
    for words in ("Awaiting approval", "invented case ... invented standard"):
        assert ask({"cards": [{"title": "A", "questions": [{"q": "TQ-9052", "words": words}]}]})["analysis"]["cards"][0]["questions"]


@pytest.mark.parametrize(
    "way, right",
    [
        ("0.2 / 100 * 1,400,000 / 7", True),
        ("(1400000 × 0.2%) ÷ 7", True),
        ("0.3 / 100 * 1400000 / 7", False),  # 0.3 stands on no page
        ("1400000 / 7 * 0.2", False),  # another result
        ("400", False),  # no sum at all
        ("1400000 ** 99999999", False),
        ("__import__('os').getpid()", False),
        ("1400000 / (7 - 7)", False),
        ("(" * 79, False),
        ("100 * 100 / 24", False),  # no number of a page in it
        ("400", False),
    ],
)
def test_a3_a_number_worked_out_is_calculated_again_by_code(way, right):
    # right sums stood in a red "check before using" band (live, 25 Dec 2026)
    page = "The price is 1,400,000 and the rate is 0.2 % for each week."
    got = chat_analyst._worked_out([{"result": "400", "sum": way}], ["400"], page)
    assert [s["result"] for s in got] == (["400"] if right else [])


def test_a3_a_sum_done_again_may_be_said_rounded():
    _doc("price", "INV-PRICE-1.pdf", "The price is 1,642,135,000 and the limit is 5 %.", role="CONTRACT_DOCUMENT", number="INV-PRICE-1")
    said = {"headline": "At most 82.1 million.", "cards": [], "decide": {"what": "", "who": ""}, "why": "That is 82,106,750 in all.", "counts": [], "sums": [{"result": "82,106,750", "sum": "1642135000 * 5 / 100"}]}
    opens = (("read_pages", {"document_id": "price", "first_page": 1}),)
    assert ask(said, opens=opens, allowed=frozenset({"price"}))["analysis"]["unchecked"] == []
    assert ask(said | {"headline": "At most 82.4 million."}, opens=opens, allowed=frozenset({"price"}))["analysis"]["unchecked"] == ["82.4"]


def test_a3_a_sum_never_clears_a_number_it_does_not_give():
    page = "The price is 1,400,000 and the rate is 0.2 % for each week."
    assert chat_analyst._worked_out([{"result": "450", "sum": "0.2/100*1400000/7"}], ["450", "400"], page) == []
    price = "The price is 1,200,000 and the rate is 10 %."
    assert chat_analyst._worked_out([{"result": "8,400", "sum": "7*12*100"}], ["8,400"], price) == []
    assert chat_analyst._worked_out([{"result": "1,205,000", "sum": "1200000*100/100"}], ["1,205,000"], price) == []  # given to the thousand, 5,000 off
    assert chat_analyst._worked_out([{"result": "120,000", "sum": "1,200,000 * 10% # the contract says so"}], ["120,000"], price) == [
        {"result": "120,000", "sum": "1,200,000 \u00d7 (10 \u00f7 100)", "gives": "120,000"}]  # fmt: skip
    assert chat_analyst._worked_out([{"result": "12,000,000", "sum": "1200000 / 10%"}], ["12,000,000"], price)
    assert chat_analyst._worked_out([{"result": "171,000", "sum": "1200000 / 7"}], ["171,000"], price)[0]["gives"] == "171,428.57"
    assert chat_analyst._worked_out("no list", ["400"], page) == [] == chat_analyst._worked_out([{"sum": "1400000/7"}], ["400"], page)
    for said in ("USD 2.4 million a day", "USD2.4 to 2.6 million", "2.4 USD million", "2.4 a day"):
        assert chat_analyst._not_in_full("2.4", said), said  # a small number may stand for any scale
    for said in ("USD2,400 million", "2,400 to 2,600 thousand", "**2,400**k", "2,400 (million)", "2,400-2,600 mln", "2,400 USD million", "2,400 %", "USD 2,400 to USD 2,600 thousand", "between $2,400 and $2,600 thousand",
                 "USD million 2,400", "KUSD 2,400", "2,400 kUSD", "2,400 (in thousands)", "2,400, 2,600 and 2,800 thousand", "2,400 / 2,600 K", "2,400 AED thousand"):
        assert chat_analyst._not_in_full("2,400", said), said
    for said in ("USD 2,400 a day", "USD2,400 to 2,600 a day.", "2,400 months", "The price is 1.2 million. That is 2,400 a day.", "2,400, or 0.2 % of the price"):
        assert not chat_analyst._not_in_full("2,400", said), said
    got = ask({"headline": "It costs 450 a day.", "sums": [{"result": "450", "sum": "90 * 5"}]})["analysis"]
    assert got["unchecked"] == ["450"] and got["sums"] == []


def test_the_first_sentence_is_told_once_it_stands_whole_and_taken_back_when_the_answer_fails():
    told: list[str] = []

    def run(text, ended):
        def go(system, task, reader, *, said, **kw):
            for words in ('{"head', '{"headline": "Two clau', '{"headline": "Two clauses', "Let me look at a page.", '{"headline": "Two clauses decide it.", "cards"', '{"headline": "Two clauses decide it.", "cards": [], "why"'):
                said(words)
            return claude_session.Answer(text=text, ended=ended)

        return go

    who = {"user_id": "u1", "is_admin": False, "allowed": frozenset({"spec"}), "first": told.append}
    good = chat_analyst.answer("why", run=run('{"headline": "Two clauses decide it."}', claude_session.FINISHED), **who)
    assert told == ["Two clauses decide it."] and good["analysis"]["headline"] == told[0]
    told.clear()
    chat_analyst.answer("why", run=run("no form", claude_session.FINISHED), **who)
    assert told == ["Two clauses decide it.", ""]
    told.clear()
    chat_analyst.answer("why", run=run("", "failed"), **who)
    assert told == ["Two clauses decide it.", ""]


def test_words_given_as_a_quote_wait_for_the_check():
    assert chat_analyst._headline('{"headline": "The clause says \\"never\\" twice."') == ""
    assert chat_analyst._headline('{"headline": "It is allowed.", ') == "It is allowed."


@pytest.mark.parametrize("question,alone", (
    ("what are the delay penalties", True), ("if two contract papers disagree which one wins", True), ("what are the long lead items in the contract", True),
    ("what does the contract say about TQs", False), ("why are the delay penalties a risk for us", False), ("what is a gate valve", False),
    ("what does the contract say about TQ9054", False), ("what did the contractor ask about the warranty", False), ("any clarifications on liquidated damages", False), ("what claims has the contractor made", False),
    ("does the contract support CFC7", False), ("what does the contractor say about liquidated damages", False), ("what is the contractor's position on liquidated damages", False),
    ("what variations does the contractor want", False), ("which contract clauses does the contractor dispute", False), ("is the contractor right about the warranty", False), ("what does the contract say about 9054", False),
    ("who pays when the contractor must repair a defect", True), ("what insurance must the contractor hold", True), ("what warranty period does the contractor give", True),
    ("which contract clause causes most of our questions", False), ("what should I decide about the contract warranty", False),
))  # fmt: skip
def test_a_plain_contract_question_is_read_without_the_list_of_questions(question, alone):
    assert chat_analyst.of_the_papers_alone(question) is alone
    seen: dict = {}

    def run(system, task, reader, **kw):
        seen.update(task=task, **kw)
        return claude_session.Answer(text='{"headline": "So."}', ended=claude_session.FINISHED)

    for beside in (None, "q01"):
        seen.clear()
        out = chat_analyst.answer(question, user_id="u1", is_admin=True, allowed=frozenset({"spec"}), beside=beside, run=run)
        left_out = alone and beside is None
        assert ("test records left out" not in seen["task"]) is left_out and ("effort" in seen) is left_out
        assert bool(out["analysis"]["given"]) is not left_out and (chat_analyst.NOT_READ_HERE in seen["task"]) is left_out


def test_the_contracts_start_is_given_with_its_page_when_code_found_it(monkeypatch):
    from app import money_terms

    asked: list = []
    at = {"document_id": "spec", "name": "Invented letter.pdf", "page": 1, "clause": "", "quote": "q"}
    monkeypatch.setattr(money_terms, "known", lambda scope: asked.append(scope) or ("Days and limits the app has proven in the contract:\n- 2030-01-05: everything must be finished", frozenset({"spec"})))
    monkeypatch.setattr(money_terms, "terms", lambda scope, today: {"start": {"day": "2027-01-04", "at": at}})
    seen: dict = {}

    def run(system, task, reader, **kw):
        seen["task"] = task
        return claude_session.Answer(text='{"headline": "So."}', ended=claude_session.FINISHED)

    out = chat_analyst.answer("what are the delay penalties", user_id="u1", is_admin=True, allowed=frozenset({"spec"}), run=run)
    assert "- 2027-01-04: the contract began; every date above that the contract gives in days is counted from it (Invented letter.pdf, page 1)" in seen["task"]
    assert "spec" in out["context_document_ids"] and asked[0].allowed_document_ids <= {"spec"} and not asked[0].is_admin

    def broken(scope):
        raise RuntimeError

    monkeypatch.setattr(money_terms, "known", broken)
    assert chat_analyst.answer("what are the delay penalties", user_id="u1", is_admin=True, allowed=frozenset({"spec"}), run=run)["analysis"] and "began" not in seen["task"]


def test_one_step_is_recommended_with_what_follows_and_its_day():
    """The owner's screen, 25 Dec 2026: "decide A, or first B" left the manager with the choice."""
    out = ask({"decide": {"what": "Ask for a new schedule.", "why": "It shows the lost days.", "who": "Project manager", "by": "9 January", "then": "Send 450 letters."}})["analysis"]
    assert out["decide"] == {"what": "Ask for a new schedule.", "why": "It shows the lost days.", "who": "Project manager", "by": "9 January", "then": "Send 450 letters."}
    assert "450" in out["unchecked"] and out["check_first"]  # what follows is checked like the rest
    said = chat_analyst.as_text(out)
    assert "Decide: Ask for a new schedule. (Project manager, by 9 January)" in said and "Why this first: It shows" in said and "Then: Send" in said
    old = chat_analyst.as_text(out | {"decide": {"what": "Fix it.", "who": ""}})  # an answer kept from before
    assert "Decide: Fix it.\n" in old and "Then:" not in old


def _letter(reference, **kw):
    from app import letters

    return {"letter": reference, "reference": reference, "side": "in", "dated": "2026-12-18", "subject": "Survey start", "state": letters.OPEN, "due": None, "due_doubt": False, "days_late": 0,
            "replies": [], "document_id": None, "read_from": None, "with_question": False, "in_log": True} | kw  # fmt: skip


@pytest.mark.parametrize("by, told", (
    ("3 December 2026 (already passed)", "today, 25 December 2026: the day asked for, 3 December 2026, has passed"), ("2026-12-24", "today, 25 December 2026: the day asked for, 24 December 2026, has passed"),
    ("Dec 3rd, 2026", "today, 25 December 2026: the day asked for, 3 December 2026, has passed"), ("1 Sept 2026", "today, 25 December 2026: the day asked for, 1 September 2026, has passed"), ("January 9, 2027", "January 9, 2027"), ("3rd Dec. 2026", "today, 25 December 2026: the day asked for, 3 December 2026, has passed"), ("25 December 2026", "25 December 2026"), ("9 January", "9 January"), ("", ""), ("today", "today, 25 December 2026"),
    ("30 days after 3 December 2026", "30 days after 3 December 2026"), ("3 December 2026 or 5 January 2027", "3 December 2026 or 5 January 2027"), ("31 February 2026", "31 February 2026"), ("3 December 2026, extended to 9 January", "3 December 2026, extended to 9 January"), ("Not before 3 December 2026", "Not before 3 December 2026"),
))  # fmt: skip
def test_a_day_that_has_passed_is_never_the_day_to_act_by(monkeypatch, by, told):
    monkeypatch.setattr(chat_analyst.inbox, "today", lambda: date(2026, 12, 25))
    assert ask({"decide": {"what": "Answer the letter.", "by": by}})["analysis"]["decide"]["by"] == told


@pytest.mark.parametrize("what, why, added", (
    ("Answer INV-L-00038 in writing.", "Most money.", True), ("Answer L-38 in writing.", "", True), ("Answer L-00029 first.", "It waits longest.", False), ("Answer L-38.", "Most at risk; the one waiting longest is L-29.", False),
    ("Approve the pump.", "It is late.", False), ("Answer L-00050.", "A drawing.", False),
))  # fmt: skip
def test_another_letter_on_money_is_first_only_with_the_longest_waiting_beside_it(monkeypatch, what, why, added):
    """One rule for the Dashboard, the Letters page and the assistant (live, 25 Dec 2026: three pages named three letters as the first)."""
    from app import letters

    rows = [_letter("INV-L-00050", days_late=90, kind="technical"), _letter("INV-L-00038", days_late=22, kind="contract"), _letter("INV-L-00030", days_late=26, due="2026-11-29", kind="contract"),
            _letter("INV-L-00029", days_late=26, due="2026-11-28", kind="contract"), _letter("INV-L-00020", days_late=99, state=letters.WRITTEN, kind="contract"), _letter("INV-L-00021", side=letters.OUT, days_late=99, kind="contract")]  # fmt: skip
    monkeypatch.setattr(letters, "overview", lambda scope, today: {"rows": rows})
    seen: list = []
    out = ask({"decide": {"what": what, "why": why}}, seen=seen)["analysis"]
    line = "The letter on contract or money that waits longest is L-00029."
    assert (line in out["decide"]["why"]) == added and why in out["decide"]["why"] and "WAITS LONGEST: INV-L-00029" in seen[0]
    monkeypatch.setattr(letters, "overview", lambda scope, today: {"rows": [_letter("INV-L-8", document_id="secret", days_late=5, kind="contract"), _letter("INV-L-7", kind="contract")]})
    out = ask({"decide": {"what": "Answer INV-L-7."}}, seen=seen)["analysis"]
    assert not out["decide"]["why"] and "WAITS LONGEST" not in seen[1]  # a letter whose words may not go: its standing beside the others is not told either


@pytest.mark.parametrize("ticked, told", ((4, False), (5, True)))
def test_who_ticks_many_papers_is_told_at_once_how_long_it_takes(ticked, told):
    ids = tuple(f"many-{n}" for n in range(ticked))
    for d in ids:
        _doc(d, f"INV-{d}.pdf", f"7.2 Material. {QUOTE}", role="CONTRACT_DOCUMENT", number=f"INV-{d}")
    steps: list = []
    ask({"cards": [{"document_id": ids[0], "title": "Pump", "text": "It is so.", "sources": []}]}, allowed=frozenset(ids), picked=ids, each=True, tell=steps.append)
    assert ("take 2 to 3 minutes" in steps[0]) == told if steps else not told


def test_the_reader_gets_the_letters_as_their_page_lists_them(monkeypatch):
    """The owner's question of 25 Dec 2026, "is the project moving forward": our own newer replies stood only in the list of letters, which nobody read."""
    from app import letters

    scopes = []
    rows = [_letter("INV-L-9", replies=[{"reference": "INV-L-10", "step": letters.WRITTEN}], due="2026-12-20", days_late=4), _letter("INV-L-10", side=letters.OUT, state=letters.WRITTEN, document_id="spec"),
            _letter("INV-L-8", subject="Blocked words", document_id="secret"), _letter("INV-L-7", subject="Words of a held file", with_question=True), _letter("INV-L-6", subject="Words of a mail", in_log=False),
            _letter("INV-L-5", subject="Words of the other copy", document_id="spec", read_from="secret", due="2026-12-20", days_late=5)]  # fmt: skip
    monkeypatch.setattr(letters, "overview", lambda scope, today: (scopes.append(scope), {"rows": rows})[1])
    seen: list = []
    out = ask({}, seen=seen)
    assert "INV-L-9 | from the contractor | 2026-12-18 | Survey start |" in seen[0] and f"answered by INV-L-10 ({letters.WRITTEN})" in seen[0] and "4 days late" in seen[0] and "paper spec" in seen[0]
    for ref, words in (("INV-L-8", "Blocked words"), ("INV-L-7", "Words of a held file"), ("INV-L-6", "Words of a mail"), ("INV-L-5", "Words of the other copy")):  # a file that may not go out, or that is no paper of the library
        line = next(x for x in seen[0].split("\n") if x.startswith(ref))
        assert "may not be used here" in line and letters.OPEN in line and words not in seen[0] and "2026-12-18" not in line and "late" not in line
    assert scopes[0].allowed_document_ids and not scopes[0].unrestricted and "spec" in out["context_document_ids"] and "secret" not in out["context_document_ids"]
    for broken in (lambda scope, today: 1 / 0, lambda scope, today: {"rows": [{"reference": None}]}):
        monkeypatch.setattr(letters, "overview", broken)
        assert ask({})["analysis"]  # the answer never waits for it


@pytest.mark.parametrize("admin", (True, False))
def test_the_reader_knows_which_replies_the_app_has_written(monkeypatch, admin):
    """27 Dec 2026: a card asked for a reply the app had written hours before. Its texts are the administrator's alone."""
    from app import chat_analyst, letter_reply, letters

    rows = [_letter("INV-L-9"), _letter("INV-L-8"), _letter("INV-L-7", state=letters.WRITTEN)]
    monkeypatch.setattr(letters, "overview", lambda scope, today: {"rows": rows})
    monkeypatch.setattr(letter_reply, "states", lambda rows: {"INV-L-9": "written", "INV-L-8": "failed", "INV-L-7": "written"})
    reader = type("R", (), {"_may_go": staticmethod(lambda papers: papers)})()
    text = chat_analyst._letters("u", admin, frozenset(), frozenset(), reader).text
    assert ("the app has written a reply, not approved and not sent" in text.split("\n")[0]) == admin and "the app has written" not in "".join(text.split("\n")[1:])


@pytest.mark.parametrize("card, doubtful", (
    ("The contractor lost 27 days.", ["27"]), ("L-27 is 57 days late.", []), ("L-00027 is 57 days late.", []), ("INV-L-00027 came on 18 December.", []), ("The survey is 57 days late.", ["57"]), ("L-27 asks for 31 days.", ["31"]), ("L-26 is 57 days late.", ["57"]),
))  # fmt: skip
def test_a_number_of_the_letters_list_proves_only_its_own_letter(monkeypatch, card, doubtful):
    from app import letters

    monkeypatch.setattr(letters, "overview", lambda scope, today: {"rows": [_letter(f"INV-L-000{n}", days_late=57 if n == 27 else 0) for n in range(40, 10, -1)]})
    assert ask({"cards": [{"title": "Letters", "text": card, "tag": "", "questions": [], "sources": [1]}]})["analysis"]["unchecked"] == doubtful
