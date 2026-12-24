"""Claude reads the question, code counts (`chat_query_reader`). Invented queries; the engine is a stand-in.

  R1 the engine is asked only when the word rules could not place every word, and is given no record;
  R2 an answer outside the form is not used: the word rules answer as before;
  R3 every number is the one the plain question gives; a condition the form cannot hold is said, never dropped;
  R4 not sure: one line is asked back, and the next question is read with it.
"""

from __future__ import annotations

import json
from datetime import date

import pytest

from app import chat_queries
from app import chat_query_reader as reader_
from app import reasoning_provider as rp
from tests.test_chat_queries import (  # noqa: F401 - the seeded queries are its fixture
    ask,
    storage,
)

TODAY = date(2026, 12, 24)
BLANK = {"about": "queries", "want": "count", "kinds": [], "number": "", "statuses": [], "days_of": "", "from": "", "to": "", "contractor": "", "discipline": "", "mine": False,
         "detail": "status", "not_held": "", "ask_back": ""}  # fmt: skip


class Engine:
    def __init__(self, **said):
        self.text, self.packets = json.dumps(BLANK | said), []

    def reason(self, packet, cancel=None):
        self.packets.append(packet)
        return rp.Response(text=self.text, provider="claude", model_tag="m", digest="d", finish_reason="stop", prompt_sha256="p")


def by(engine, question, about=None):
    return chat_queries.answer(question, user_id="u1", readable=frozenset(), about=about, reader=lambda q, beside: reader_.read(q, today=TODAY, beside=beside, provider=engine))


def ids(out):
    return sorted(r["id"] for r in out["query_records"]["rows"])


@pytest.mark.parametrize("question", ("How many TQs are overdue?", "What came yesterday?", "what needs my approval today", "status of TQ-9053", "whats overdue"))
def test_a_question_the_rules_place_whole_asks_no_engine(question):
    engine = Engine()
    assert by(engine, question) == ask(question) and not engine.packets


@pytest.mark.parametrize("question", ("What does the contract say about pipe class?", "thanks", "summarise this document", "which standard is applicable for the valves on this page"))
def test_a_question_about_papers_asks_no_engine(question):
    engine = Engine()
    assert by(engine, question) is None and not engine.packets


def test_the_engine_is_given_the_question_and_the_day_and_no_record():
    engine = Engine(statuses=["awaiting_approval"], kinds=["TQ"])
    by(engine, "any tq pendng aprovl for me to look")
    packet = engine.packets[0]
    assert "2026-12-24" in packet.prompt and "pendng aprovl" in packet.prompt
    assert not any(word in packet.prompt + packet.system for word in ("Invented", "Sample Steel", "INV-", "9053"))


@pytest.mark.parametrize("typed, said, plain", (
    ("any tq pendng aprovl for me to look", {"want": "list", "kinds": ["TQ"], "statuses": ["awaiting_approval"]}, "which TQs are awaiting approval"),
    ("cfc approvel left hw much", {"kinds": ["CFC"], "statuses": ["awaiting_approval"]}, "how many CFCs are awaiting approval"),
    ("stuff that came in the last couple of days", {"want": "list", "days_of": "came", "from": "2026-12-23", "to": "2026-12-24"}, "which queries came from 23 December to 24 December"),
    ("tqs from smple steel pls count", {"kinds": ["TQ"], "contractor": "smple steel"}, "how many TQs from Sample Steel Co"),
    ("which we approved these days and when", {"want": "list", "days_of": "approved", "from": "2026-12-20", "to": "2026-12-24"}, "which queries did we approve from 20 December to 24 December"),
    ("tell which contractor bothers us most with queries", {"want": "per_contractor"}, "queries per contractor"),
    ("late ones among cfcs nobody approved so far pls", {"want": "list", "kinds": ["CFC"], "statuses": ["overdue", "not_approved"]}, "which CFCs are overdue and not approved"),
))  # fmt: skip
def test_the_count_is_the_one_of_the_plain_question(typed, said, plain):
    out, other = by(Engine(**said), typed), ask(plain)
    assert out["answer"].split("\n")[0] == other["answer"].split("\n")[0] and ids(out) == ids(other)


def test_what_the_form_cannot_hold_is_said_and_gives_no_number():
    out = by(Engine(statuses=["overdue"], not_held="about valves"), "how many overdue ones are about valves then")
    assert "could not work out" in out["answer"] and "about valves" in out["answer"]
    both = by(Engine(statuses=["open"], days_of="approved", **{"from": "2026-12-01"}), "how many open queries got approval lately")
    assert "could not work out" in both["answer"]


@pytest.mark.parametrize("text", ("", "no", json.dumps(BLANK | {"want": "guess"}), json.dumps(BLANK | {"more": 1}), json.dumps(BLANK | {"from": "2026-12-01"}), json.dumps(BLANK | {"days_of": "came"}),
                                  json.dumps(BLANK | {"days_of": "came", "from": "2026-12-09", "to": "2026-12-01"}), json.dumps(BLANK | {"want": "one"}), json.dumps(BLANK | {"number": "all"})))  # fmt: skip
def test_an_answer_outside_the_form_is_not_used(text):
    engine = Engine()
    engine.text = text
    assert reader_.checked(text, TODAY) is None
    assert by(engine, "how many urgent TQs are there") == ask("how many urgent TQs are there")


def test_an_engine_that_fails_leaves_the_rules_and_the_guess_is_said():
    class Away:
        def reason(self, packet, cancel=None):
            raise RuntimeError("away")

    out = by(Away(), "how many tqs are aproved")
    assert out["answer"].split("\n")[0] == ask("how many tqs are approved")["answer"].split("\n")[0] and "I read \u201caproved\u201d as \u201capproved\u201d" in out["answer"]


def test_not_sure_asks_back_in_one_line_without_a_number():
    out = by(Engine(about="unclear", ask_back="Do you mean the ones that came in, or the ones waiting for you?"), "how many new things are there for me now")
    assert out["answer"] == "Do you mean the ones that came in, or the ones waiting for you?" and out["query_records"] is None
    for bad in ("There are 5 of them, all?", "It is fine.", "x" * 200 + "?"):
        assert by(Engine(about="unclear", ask_back=bad), "how many new things are there for me now")["answer"] == reader_.NOT_SURE


def test_the_open_query_is_told_and_its_papers_are_not():
    assert ids(by(Engine(about="open_query", want="one", detail="can_send"), "ok to shoot this over nw", about="q03")) == ["q03"]
    assert by(Engine(about="open_query", want="one", detail="can_send"), "ok to shoot this over nw", about="q03")["answer"].startswith("Not yet")
    assert by(Engine(about="open_query", want="one", not_held="why the pipe is thin"), "when was this and why is the pipe thin", about="q03") is None
    assert by(Engine(about="other"), "is this one ok for any new valves", about="q03") is None


def test_a_query_of_another_person_stays_unknown():
    out = by(Engine(want="one", number="TQ-9099"), "wheres tq nr 9099 gone to now")
    assert "There is no TQ-9099 among the queries you may see" in out["answer"]


def test_the_answer_to_what_was_asked_back_is_read_with_it():
    from app import chat, db

    convo = chat.create_conversation()["id"]
    assert reader_.asked_back(convo) is None
    conn = db.connect()
    chat._insert_message(conn, convo, role="user", text="how many new", resolved_question="", carried_terms=[])
    chat._insert_message(conn, convo, role="assistant", text="Came in, or waiting?", answer_type="guidance", reason=None, explains_id=None, payload={"input_kind": "records_question"})
    assert reader_.asked_back(convo) == ("how many new", "Came in, or waiting?")
    engine = Engine()
    reader_.read("waiting", today=TODAY, beside=False, before=reader_.asked_back(convo), provider=engine)
    assert "THE APP ASKED BACK: Came in, or waiting?" in engine.packets[0].prompt


def test_only_a_turn_bound_to_the_connected_app_has_a_reader():
    assert reader_.for_turn(None, False) is None and reader_.for_turn(None, True) is not None


# ------------------------------------------------------------------------- the review of 24 Dec 2026: a condition is never dropped


ODD = "tell me which tqs and cfcs, the gist pls"  # the word rules cannot place it: the form decides


def first(out):
    return out["answer"].split("\n")[0]


def test_a_number_in_the_form_is_answered_for_that_query():
    assert ids(by(Engine(number="TQ-9053"), ODD, about="q03")) == ["q03"]  # want: count
    assert ids(by(Engine(about="open_query", want="one", number="TQ-9051"), ODD, about="q03")) == ["q01"]
    assert ids(by(Engine(about="open_query", want="one", number="TQ-9053"), ODD, about="q03")) == ["q03"]
    both = by(Engine(number="TQ-9053", kinds=["CFC"], statuses=["overdue"]), ODD, about="q03")
    assert both["answer_type"] == "guidance" and both["query_records"] is None


@pytest.mark.parametrize("said", (
    {"days_of": "approved", "from": "2026-12-01", "statuses": ["approved_not_sent"]}, {"statuses": ["approved_not_sent", "sent"]}, {"statuses": ["open", "sent"]},
    {"statuses": ["closed", "awaiting_approval"]}, {"statuses": ["sent", "overdue"]}, {"statuses": ["sent"], "days_of": "deadline", "to": "2026-12-31"},
    {"statuses": ["no_deadline"], "days_of": "deadline", "to": "2026-12-31"}, {"statuses": ["not_approved", "approved_not_sent"]}, {"statuses": ["approved_not_sent"], "want": "per_month"},
))  # fmt: skip
def test_conditions_that_cannot_hold_together_give_no_number(said):
    assert "I give no number" in by(Engine(**said), ODD, about="q03")["answer"]


@pytest.mark.parametrize("said", ({"statuses": ["overdue", "awaiting_approval"]}, {"statuses": ["open", "not_approved"]}, {"statuses": ["sent"], "days_of": "sent"}, {"statuses": ["overdue"], "days_of": "came", "from": "2026-12-01"}))
def test_conditions_that_can_hold_together_are_counted(said):
    assert "could not work out" not in by(Engine(**said), ODD, about="q03")["answer"]


def test_approved_by_month_is_counted_by_the_month_it_was_approved():
    out, plain = by(Engine(want="per_month", days_of="approved"), ODD, about="q03"), ask("approved queries per month")
    assert out["answer"] == plain["answer"]


def test_what_comes_first_for_one_contractor_leaves_out_what_is_done():
    out = by(Engine(want="what_first", contractor="Sample Steel Co"), ODD, about="q03")
    assert ids(out) == ["q03", "q09", "q10"] and out["query_records"]["rows"][0]["id"] == "q03"


def test_a_time_ahead_and_a_person_not_known_give_no_zero():
    assert "has not come yet" in first(by(Engine(days_of="came", **{"from": "2027-02-01"}), ODD, about="q03"))
    nobody = chat_queries.answer("how many TQs are assigned to me", user_id=None, is_admin=True, readable=frozenset())
    assert "Nobody is signed in" in nobody["answer"]


def test_the_reader_never_waits_for_an_app_that_is_away(monkeypatch):
    from app import claude_host

    for state in ("switched_off", "not_connected", "busy"):
        monkeypatch.setattr(claude_host, "state", lambda feature, state=state: state)
        assert reader_._app() is None and reader_.read("how many", today=TODAY, beside=False) is None
    monkeypatch.setattr(claude_host, "state", lambda feature: "ready")
    monkeypatch.setattr(claude_host, "_claude_only_on", lambda: True)
    assert claude_host.HostProvider(claude_host.CHAT).waits and not reader_._app().waits


def test_a_stop_while_it_reads_gives_no_other_answer(monkeypatch):
    from app import chat_stream

    monkeypatch.setattr(chat_stream, "cancelled", lambda: True)
    out = chat_queries.answer("how many tqs are aproved", user_id="u1", readable=frozenset(), reader=lambda q, beside: None)
    assert out["answer_type"] == "cancelled" and out["answer"] is None


@pytest.mark.parametrize("question", ("what is a gate valve", "what is the design pressure of the reactor", "who invented the pump", "which material is best for sour water", "is there any limit for noise"))
def test_an_ordinary_question_is_not_sent_to_the_reader(question):
    engine = Engine()
    assert by(engine, question) is None and not engine.packets


def test_the_first_screen_leaves_a_test_record_out_as_the_dashboard_does():
    from app import db

    before = {f["key"]: f["count"] for f in chat_queries.brief(user_id="u1", readable=frozenset())["figures"]}
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET title_short='Test', subject='Test' WHERE id='q07'")
    after = {f["key"]: f["count"] for f in chat_queries.brief(user_id="u1", readable=frozenset())["figures"]}
    assert after["waiting"] == before["waiting"] - 1 and after["overdue"] == before["overdue"] - 1


def test_who_sent_an_open_question_and_who_approved_a_numbered_one():
    rows = chat_queries.answer("who sent it", user_id="u1", readable=frozenset(), about="q03")
    assert "The question came from Sample Steel Co. The app has no record of sending our reply." in rows["answer"]
    assert "approved by u1" in ask("who approved CFC-10")["answer"]


@pytest.mark.parametrize("question", ("How many TQs are open and closed?", "how many TQs are open and sent", "show closed and open tqs", "which CFCs are approved and not approved", "CFCs without deadline are overdue"))
def test_the_word_rules_too_give_no_zero_for_what_no_query_can_be(question):
    out = ask(question)
    assert out is None or "I give no number" in out["answer"]


def test_due_per_month_is_the_month_of_the_deadline():
    typed = ask("How many queries are due per month")["answer"]
    assert "- January 2027: 1" in typed and "- December 2026: 4" in typed
    form = by(Engine(want="per_month", days_of="deadline", **{"from": "2026-12-24", "to": "2027-01-31"}), ODD, about="q03")["answer"]
    assert "- January 2027: 1" in form and "- December 2026: 2" in form
    assert "By the month they came:" in ask("overdue queries per month")["answer"]


@pytest.mark.parametrize("beside", (None, "q03"))
@pytest.mark.parametrize("reply", ("overdue", "open ones", "the overdue ones", "came in"))
def test_a_short_reply_through_chat_is_read_with_what_was_asked_back(monkeypatch, reply, beside):
    from app import chat, db

    engine = Engine(kinds=["CFC"], statuses=["overdue"])
    monkeypatch.setattr(reader_, "_app", lambda: engine)
    whole = reader_.for_turn
    monkeypatch.setattr(reader_, "for_turn", lambda before, app: whole(before, True))
    convo = chat.create_conversation()["id"]
    with db.connect() as conn:
        conn.execute("UPDATE conversations SET owner_user_id='u1' WHERE id=?", (convo,))
        chat._insert_message(conn, convo, role="user", text="cfcs wich 1 for me", resolved_question="", carried_terms=[])
        chat._insert_message(conn, convo, role="assistant", text="Came in, or overdue?", answer_type="guidance", reason=None, explains_id=None, payload={"input_kind": "records_question"})
    out = chat.ask(convo, reply, allowed_document_ids=frozenset(), query_id=beside)
    assert len(engine.packets) == 1 and "THE PERSON ASKED BEFORE: cfcs wich 1 for me" in engine.packets[0].prompt
    assert ids(out) == ["q07"]


def test_with_claude_away_a_few_words_about_the_queries_are_answered_at_once(monkeypatch):
    from app import chat, chat_model, claude_host

    for question in ("tq cnt", "cfc approvl pendng", "latst cfc"):
        assert chat_queries.not_read(question)["answer"] == chat_queries.NOT_READ and ask(question) is None
    for question in ("what is a gate valve", "what does the contract say about TQs", "summarise this document", "which spec applies to TQ-9053", "is TQ-9053 covered by the agreement", "TQ response time in the agreement", "TQ about API 610", "TQs API 610", "agreement TQ time", "What is a TQ", "TQ SAES", "tq specs"):
        assert chat_queries.not_read(question) is None
    monkeypatch.setattr(claude_host, "state", lambda feature: "not_connected")
    convo = chat.create_conversation()["id"]

    def said(question):
        return chat.ask(convo, question, allowed_document_ids=frozenset(), model=chat_model.CLAUDE, include_unowned_records=True)["answer"]

    assert said("tq cnt") == chat_queries.NOT_READ
    assert reader_.asked_back(convo) is None  # it asked nothing back
    for counted in ("How many TQs are overdue?", "how many specs and TQs do we have"):  # code counts these without Claude
        assert said(counted) != chat_queries.NOT_READ
    for state, gone in (("not_connected", True), ("ready", False), ("busy", False), ("switched_off", False)):
        monkeypatch.setattr(claude_host, "state", lambda feature, state=state: state)
        assert reader_.app_away(chat_model.CLAUDE) is gone and not reader_.app_away(chat_model.LOCAL)


@pytest.mark.parametrize("question", ("How many TQs were sent but not closed", "How many TQs are closed but not sent", "closed but never answered TQs"))
def test_a_pair_the_status_cannot_show_is_not_said_to_be_impossible(question):
    out = ask(question)["answer"]
    assert "I give no number" in out and "No query" not in out


def test_a_whole_new_question_after_an_ask_back_needs_no_engine():
    engine = Engine(about="unclear")
    out = chat_queries.answer("How many TQs are overdue?", user_id="u1", readable=frozenset(), replying=True, reader=lambda q, beside: reader_.read(q, today=TODAY, beside=beside, provider=engine))
    assert out == ask("How many TQs are overdue?") and not engine.packets


@pytest.mark.parametrize("said, expected", (
    ({"statuses": ["overdue"], "days_of": "approved"}, {"statuses": ["overdue", "approved_not_sent"]}),
    ({"statuses": ["no_deadline"], "days_of": "approved"}, {"statuses": ["no_deadline", "approved_not_sent"]}),
))  # fmt: skip
def test_approved_beside_another_condition_is_how_it_stands(said, expected):
    assert by(Engine(want="list", **said), ODD, about="q03") == by(Engine(want="list", **expected), ODD, about="q03")


def test_days_and_a_standing_are_counted_together():
    due = by(Engine(want="list", statuses=["approved_not_sent"], days_of="deadline", to="2026-12-30"), ODD, about="q03")
    came = by(Engine(want="list", statuses=["approved_not_sent"], days_of="came", **{"from": "2026-12-01", "to": "2026-12-31"}), ODD, about="q03")
    assert ids(due) == ["q04"] and ids(came) == ["q04"]
    assert ids(by(Engine(want="list", statuses=["no_deadline", "approved_not_sent"]), ODD, about="q03")) == ["q10"]


def test_a_discipline_is_found_by_its_longer_or_shorter_name():
    assert ids(by(Engine(want="list", discipline="electrical"), ODD, about="q03")) == ["q06", "q08"]
    assert "I give no number" in by(Engine(want="list", discipline="HVAC"), ODD, about="q03")["answer"]  # only another person's query has it
    assert "I read \u201celectrical\u201d as discipline ELEC." in by(Engine(discipline="electrical"), ODD, about="q03")["answer"]
    for several in ("electrical and civil", "ELEC/CIVIL", "ELEC and CIVIL", "electrical except piping", "pipeline", "civilian"):
        assert "I give no number" in by(Engine(discipline=several), ODD, about="q03")["answer"]


def test_discipline_wise_means_the_queries():
    assert ask("discipline wise")["answer"] == ask("queries discipline wise")["answer"]
    assert ask("documents discipline wise") is None


def test_an_app_that_gives_no_form_is_not_waited_for_a_second_time(monkeypatch):
    from app import chat, claude_host

    class Silent:
        def reason(self, packet, cancel=None):
            raise RuntimeError("no answer in time")

    monkeypatch.setattr(reader_, "_app", Silent)
    monkeypatch.setattr(claude_host, "state", lambda feature: "ready")  # still believed to be there
    whole = reader_.for_turn
    monkeypatch.setattr(reader_, "for_turn", lambda before, app: whole(before, True))
    convo = chat.create_conversation()["id"]
    assert chat.ask(convo, "latst tq", allowed_document_ids=frozenset(), include_unowned_records=True)["answer"] == chat_queries.NOT_READ


def test_the_count_beside_papers_leaves_the_test_record_out_too():
    from app import chat_counts, db

    with db.connect() as conn:
        before = chat_counts._queries(conn, "u1", False, "TQ")
        conn.execute("UPDATE technical_queries SET title_short='Test', subject='Test' WHERE id='q01'")
        after = chat_counts._queries(conn, "u1", False, "TQ")
    assert before.startswith("6 TQs") and after.startswith("5 TQs") and after.endswith("Not counted: 1 test record.")


@pytest.mark.parametrize("question", (
    "Which questions are late and which comes first?", "which contractor questions are late, and which one should I do first?", "what is late and what comes first",
    "which tqs and cfcs are overdue and which should we answer first", "Which contractor questions are late today and which must be answered first?", "What is overdue, and what should come first?",
))  # fmt: skip
def test_late_and_which_comes_first_is_the_dashboards_own_list(question):
    from app import access, dashboard_brief

    out = ask(question)
    late = dashboard_brief.brief(access.scope_for_user("u1"))["queries"]["late"]
    assert [r["id"] for r in out["query_records"]["rows"]] == [r["id"] for r in late["rows"]] == ["q03", "q07"]
    assert out["answer"].startswith("Start with **INV-ABC-XYZ-TQ-09053**: for an engineer to check, 4 days overdue (20 Dec 2026).")
    assert "Counted on 24 Dec 2026" in out["answer"] and out["query_records"]["summary"].startswith("Start with")


def test_who_must_act_names_only_a_recorded_person():
    from app import db

    some = ask("who must act today?")
    assert "- u1: 2 assigned" in some["answer"] and "2 of them have no responsible person recorded" in some["answer"]
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET assignee_user_id=NULL")
    for question in ("who must act today?", "who should act first", "who is responsible for the late questions?", "who has to act on the late ones?"):
        out = ask(question)
        assert "None of them has a responsible person recorded, so I cannot say who must act" in out["answer"] and out["query_records"]["rows"][0]["id"] == "q03"
    for other in ("who must sign the welding procedure", "who is responsible for hydrotest", "who is responsible for this?", "who is responsible", "who should answer this"):
        assert ask(other) is None
    assert ids(ask("who must answer the cfcs")) == ["q07"] and ids(ask("who is responsible for the open cfcs")) == ["q07", "q08", "q09", "q10"]


def test_who_must_answer_the_open_query_is_told_of_that_query():
    def said(question, about):
        return chat_queries.answer(question, user_id="u1", readable=frozenset(), about=about)

    assert said("who is responsible for this query", "q07")["answer"].startswith("It is assigned to u1.")
    for other in ("who is responsible for this work, contractor or company?", "who is responsible for the hydrotest in this", "who is responsible for this scope according to the contract"):
        assert said(other, "q07") is None
    out = said("who should answer this tq", "q03")
    assert out["answer"].startswith("No responsible person is recorded for it.") and ids(out) == ["q03"]


def test_what_needs_approval_and_which_comes_first_begins_with_one_that_waits():
    from app import db

    with db.connect() as conn:  # approved and the longest late: it needs sending, not approval
        conn.execute("UPDATE technical_queries SET due_at='2026-11-15T00:00:00Z' WHERE id='q04'")
    out = ask("what needs my approval and which comes first")
    assert out["answer"].startswith("Start with **INV-ABC-XYZ-TQ-09053**: for an engineer to check") and "q04" not in ids(out)
    assert ask("who must answer the overdue iqs")["answer"].startswith("No IQ is overdue now")


def test_which_comes_first_is_an_open_one_and_drops_no_condition():
    week = ask("which tqs came this week and which should I answer first")["answer"]
    assert week.startswith("Start with **INV-ABC-XYZ-TQ-09052**")
    assert not ask("which tqs came in november and which should we answer first")["answer"].startswith("Start with")  # both are done
    for more in ("which tqs are open and which must be sent before Sunday first", "which tqs are open and which is from Sample Steel first", "what is late and which should be sent first"):
        out = ask(more)
        assert out is None or "Start with" not in out["answer"]


def test_the_day_is_known():
    for question in ("what is today's date", "what date is it today", "which day is today"):
        assert ask(question)["query_records"] is None  # a date has no list to open
        assert ask(question)["answer"].startswith("Today is Thursday, 24 Dec 2026")
