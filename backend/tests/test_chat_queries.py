"""The in-app assistant, stage 1 (owner, 24 Dec 2026): questions about the technical queries themselves are answered in Chat by code
(`chat_queries`). Invented queries only; no model, no network.

  Q1 the written questions: every number equals the number worked out by hand from the seeded rows, never a guess;
  Q2 a word the form has no place for gives NO number (a "how many") or leaves the question to the documents (anything else);
  Q3 the numbers are the TQ and CFC page's own rows, statuses, days and filters;
  Q4 a query the person may not see is neither counted nor named, and a deadline from a file they may not open is not told;
  Q5 what a count cannot know is said: no deadline, no contractor, a day that is only the day the app opened a library paper;
  Q6 in Chat no model is asked on either engine, and no model reads the answer as history;
  Q7 the answer reopens with its links.
"""

from __future__ import annotations

import json
import re
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import (
    access,
    chat_model,
    chat_queries,
    db,
    technical_queries,
    technical_query_inbox,
)
from app.config import settings
from app.main import app

TODAY = date(2026, 12, 24)  # a Thursday; the week began on Sunday 20 December

#: id, owner, kind, number, stored status, day received, deadline a person confirmed, contractor, discipline, newest reply?
SEED = (
    ("q01", "u1", "TQ", 9051, "received", "2026-12-24", None, "Invented Pipe Works", "PIPING", False),
    ("q02", "u1", "TQ", 9052, "awaiting_review", "2026-12-23", "2026-12-26", "Invented Pipe Works", "PIPING", True),
    ("q03", "u1", "TQ", 9053, "awaiting_review", "2026-12-10", "2026-12-20", "Sample Steel Co", "CIVIL", True),
    ("q04", "u1", "TQ", 9054, "approved", "2026-12-02", "2026-12-24", "Invented Pipe Works", "PIPING", True),
    ("q05", "u1", "TQ", 9055, "sent", "2026-11-20", "2026-11-30", "Sample Steel Co", "CIVIL", True),
    ("q06", "u1", "TQ", 9056, "resolved", "2026-11-05", None, "Sample Steel Co", "ELEC", True),
    ("q07", "u1", "CFC", 7, "awaiting_review", "2026-12-21", "2026-12-23", "Invented Pipe Works", "PIPING", True),
    ("q08", "u1", "CFC", 8, "drafting", "2026-12-18", None, None, "ELEC", True),
    ("q09", "u1", "CFC", 9, "received", "2026-12-17", "2027-01-03", "Sample Steel Co", "CIVIL", False),
    ("q10", "u1", "CFC", 10, "approved", "2026-10-15", None, "Sample Steel Co", "CIVIL", True),
    ("q11", "u2", "TQ", 9099, "awaiting_review", "2026-12-24", "2026-12-01", "Hidden Contractor", "HVAC", True),
)  # fmt: skip


@pytest.fixture(autouse=True)
def storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "queries.sqlite")
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_DISABLED)
    monkeypatch.setattr(settings, "technical_queries_enabled", True)
    monkeypatch.setattr(technical_query_inbox, "today", lambda: TODAY)
    db.reset_connection()
    db.init_db()
    technical_queries.ensure_schema()
    with db.connect() as conn:
        for user in ("u1", "u2"):
            conn.execute("INSERT INTO users (id,email,display_name,password_hash,created_at) VALUES (?,?,?,'x','2026-01-01T00:00:00Z')", (user, f"{user}@invented.test", user))
        for row in SEED:
            seed(conn, *row)
        conn.execute("UPDATE technical_queries SET assignee_user_id='u1' WHERE id IN ('q02','q07')")
        for n, (query, day) in enumerate((("q04", "2026-12-22"), ("q05", "2026-11-25"), ("q10", "2026-12-21"))):
            conn.execute("INSERT INTO query_decisions(id,query_id,actor_user_id,decision,created_at) VALUES (?,?,'u1','approve',?)", (f"dec{n}", query, f"{day}T09:00:00Z"))
        conn.execute("INSERT INTO query_sends(id,query_id,draft_id,idempotency_key,to_addresses,cc_addresses,state,created_at,is_test) VALUES ('s1','q05','d-q05','k1','[]','[]','sent','2026-11-26T09:00:00Z',0)")
        conn.execute("INSERT INTO query_sends(id,query_id,draft_id,idempotency_key,to_addresses,cc_addresses,state,created_at,is_test) VALUES ('s2','q04','d-q04','k2','[]','[]','sent','2026-12-23T09:00:00Z',1)")
        conn.execute("UPDATE technical_queries SET resolved_at='2026-11-28T09:00:00Z' WHERE id='q06'")
    yield
    app.dependency_overrides.clear()
    db.reset_connection()


def seed(conn, qid, owner, kind, number, status, day, due, contractor, discipline, reply, provider="gmail"):
    ref = f"INV-ABC-XYZ-{kind}-{number:05d}"
    at = f"{day}T08:00:00Z"
    conn.execute(
        "INSERT INTO technical_queries(id,owner_user_id,contractor_name,subject,status,received_at,due_at,created_at,updated_at,ref_key,ref_type,ref_number,discipline_code,title_short)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (qid, owner, contractor, f"{ref} - {discipline}_Invented title {number}", status, at, due, at, at, f"INV-ABC-XYZ-{kind}-{number}", kind, str(number), discipline, f"Invented title {number}"),
    )
    mail(conn, qid, day, provider)
    if reply:
        conn.execute("INSERT INTO query_drafts(id,query_id,version,answer,created_at) VALUES (?,?,1,'secret reply words',?)", (f"d-{qid}", qid, at))


def mail(conn, qid, day, provider="gmail"):
    conn.execute(
        "INSERT INTO query_messages(id,query_id,provider,provider_message_id,from_address,to_addresses,cc_addresses,subject,body,received_at,created_at)"
        " VALUES (?,?,?,?,'a@invented.test','[]','[]','s','secret mail words',?,?)",
        (f"m-{qid}-{day}", qid, provider, f"p-{qid}-{day}", f"{day}T08:00:00Z", f"{day}T08:00:00Z"),
    )


def ask(question: str, user: str | None = "u1", admin: bool = False) -> dict | None:
    return chat_queries.answer(question, user_id=user, is_admin=admin, readable=frozenset())


def number(question: str) -> int | None:
    got = ask(question)
    found = re.match(r"\*\*(\d+) ", got["answer"]) if got else None
    return int(found[1]) if found else None


def named(question: str) -> list[str]:
    return [row["id"] for row in (ask(question) or {"query_records": {"rows": []}})["query_records"]["rows"]]


# ------------------------------------------------------------------------------------------------------------------ Q1

COUNTS = (
    ("how many TQs did we receive", 6),
    ("how many tqs or cfcs you recnved", 10),
    ("How many technical queries are there in total?", 6),
    ("how many queries do we have", 10),
    ("How many TQs did we receive this month?", 4),
    ("how many TQs were received in November", 2),
    ("how many TQs did we recieve last month", 2),
    ("how many queries came in today", 1),
    ("how many queries came yesterday", 1),
    ("how many queries came in the last 7 days", 4),
    ("number of CFCs received this week", 1),
    ("how many TQs since 10 December", 3),
    ("how many queries on 2026-12-21", 1),
    ("how many TQs in the last 2 weeks", 2),
    ("how many TQs are overdue", 1),
    ("how many queries are late", 2),
    ("how many queries are due today", 1),
    ("how many queries are due in the next 7 days", 1),
    ("how many queries have no deadline", 3),
    ("how many TQs are open", 4),
    ("how many CFCs are not answered yet", 4),
    ("how many CFCs are waiting for approval", 1),
    ("how many TQs are pending approval", 2),
    ("how many queries are approved", 2),
    ("how many TQs were approved this week", 1),
    ("how many queries did we approve in November", 1),
    ("how many TQs did we send in November", 1),
    ("how many TQs did we send this month", 0),
    ("how many TQs were closed last month", 1),
    ("how many CFCs are in draft", 1),
    ("how many TQs from Invented Pipe Works", 3),
    ("how many queries from Sample Steel are open", 3),
    ("how many piping queries", 4),
    ("how many queries are assigned to me", 2),
    ("how many TQs received this month are approved", 1),
    # the first review's questions (24 Dec 2026): each had a wrong number, from a word dropped in silence
    ("how mny tqs recieved this month", 4),
    ("how many TQs are open today", 4),
    ("as of today how many TQs are open", 4),
    ("total TQs till today", 6),
    ("how many CFCs awaiting approval today", 1),
    # the app's own words for it, typed back
    ("how many CFCs are for an engineer to check", 1),
    ("how many CFCs are waiting for an engineer to check", 1),
    ("how many CFCs need an engineer to check", 1),
    ("how many CFCs with a reply for an engineer to check", 1),
    ("how many tqs received up to 10 december", 4),
    ("how many tqs received before december", 2),
    ("how many tqs after 10 december", 2),
    ("how many TQs received between 1 dec and 15 dec", 2),
    ("how many tqs from 1 december until today", 4),
    ("how many TQs due on 26 december", 1),
    ("how many CFCs due in january", 1),
    ("how many tqs were sent by Sample Steel Co", 3),
    ("how many TQs were sent in December by Invented Pipe Works", 3),
    ("how many tqs are not approved", 3),
    ("how many TQs do we have to answer", 4),
    ("how many queries did we approve", 3),
    ("how many tqs from sample steel in civil", 2),
    # the second review's (24 Dec 2026): a word it thought it knew
    ("how many TQs from last month", 2),
    ("how many CFCs from October", 1),
    ("how many TQs from 10 december onwards", 3),
    ("how many TQs has Sample Steel sent", 3),
    ("how many TQs Sample Steel sent this month", 1),
    ("how many TQs issued by Sample Steel", 3),
    ("how many queries got approved this month", 2),
    ("how many tqs approved but not sent", 1),
    ("how many approved this month", 2),
    ("how many TQs waiting for reply", 4),
    ("hw many tqs recieved in decmber", 4),
    ("no of TQs", 6),
    # the third review's
    ("how many tq due until today", 2),
    ("how many tq sent", 1),
)  # fmt: skip


@pytest.mark.parametrize("question,expected", COUNTS)
def test_every_number_is_the_one_worked_out_by_hand(question, expected):
    assert number(question) == expected, ask(question)


LISTS = (
    ("which TQs are overdue", ["q03"]),
    ("list the queries that are overdue", ["q03", "q07"]),
    ("what is overdue?", ["q03", "q07"]),
    ("show me the CFCs awaiting approval", ["q07"]),
    ("which CFCs are for an engineer to check", ["q07"]),
    ("which queries are due today", ["q04"]),
    ("TQs received since 20 December", ["q01", "q02"]),
    ("which CFCs came in this month", ["q07", "q08", "q09"]),
    ("latest cfc", ["q07"]),
    ("oldest open TQ", ["q04"]),
    ("show the last 2 cfcs", ["q07", "q08"]),
    ("show me the TQs from yesterday", ["q02"]),
    ("status of TQ-9054", ["q04"]),
    ("where does tq 9054 stand", ["q04"]),
    ("when was INV-ABC-XYZ-CFC-00007 received", ["q07"]),
)


@pytest.mark.parametrize("question,expected", LISTS)
def test_a_list_names_exactly_the_queries_it_counts(question, expected):
    assert named(question) == expected, ask(question)


def test_what_needs_me_puts_the_late_ones_first_and_leaves_out_what_the_app_is_doing():
    got = ask("what needs my approval today")
    ids = [row["id"] for row in got["query_records"]["rows"]]
    assert ids == ["q03", "q07", "q02"] and got["answer"].startswith("**3 contractor questions** have replies for an engineer to check") and "3 more need a person" in got["answer"]
    got = ask("what needs my attention")
    ids = [row["id"] for row in got["query_records"]["rows"]]
    assert ids[:4] == ["q03", "q07", "q04", "q02"]
    assert "q01" not in ids and "q05" not in ids  # the app is preparing it; it was sent
    assert "2 overdue" in got["answer"] and "3 for an engineer to check" in got["answer"] and "not reviews" in got["answer"]


def test_the_engineer_question_is_the_approval_question_in_the_words_of_the_page():
    old = ask("what needs my approval today")["query_records"]["rows"]
    for question in ("Which replies must an engineer check?", "What replies must an engineer check today?", "which replies does the engineer need to check", "which replies do the engineers have to check", "Which replies are for an engineer to check?"):
        assert ask(question)["query_records"]["rows"] == old, question
    for other in ("What must an engineer check?", "Which replies must an engineer check against the pump standard?"):  # the documents may answer it
        assert not getattr(chat_queries.asked(other), "todo", False), other


def test_one_query_says_where_it_stands():
    text = ask("where does TQ-9052 stand?")["answer"]
    assert "is **for an engineer to check**" in text and "23 Dec 2026" in text and "2 days left (26 Dec 2026)" in text and "Read the reply and check it" in text
    assert "There is no TQ-1234" in ask("status of TQ-1234")["answer"]


def test_a_breakdown_adds_up_to_its_total():
    for by in ("contractor", "status", "discipline", "month", "kind"):
        got = ask(f"how many queries by {by}")["answer"]
        assert got.startswith("**10 contractor questions**") and sum(int(n) for n in re.findall(r"^- .+: (\d+)$", got, re.M)) == 10, got
    assert "- ABC: 1\n" in ask("how many queries per contractor")["answer"]


# ------------------------------------------------------------------------------------------------------------------ Q2


@pytest.mark.parametrize("question", ("how many TQs are about welding", "how many urgent TQs", "how many new TQs", "how many TQs from Nobody Ltd"))
def test_a_word_it_cannot_place_gives_no_number_for_it(question):
    got = ask(question)["answer"]
    assert got.startswith("I could not work out this part") and "I give no number" in got and "In all there are 6 TQs" in got


@pytest.mark.parametrize("question", (
    "how many TQs received today and yesterday", "how many tqs did i approve", "how many tqs received this month and how many approved",
    "how many tqs were overdue last month", "how many tqs are pending this week", "how many TQs are open or overdue", "how many TQs did they answer",
    "how many TQs have a reply", "how many TQs received a reply", "how many tqs were due last week", "how many tqs closed late", "how many tqs came late",
    "how many tqs by contractor and status", "how many TQs from pipe works or civil", "how many tqs in general", "how many TQ 2026", "how many of my TQs are open",
    "how many TQs not from Sample Steel Co", "how many TQs from Sample Steel Co were sent", 
    "how many approved TQs were sent", "how many approved TQs were closed in november", "how many TQs are with us", "how many TQs approved by Sample Steel",
    "how many TQs Sample Steel received", "how many TQs were approved late", "how many TQs can be sent now", "how many TQs have a CFC",
    "how many of these tqs are approved", "how many tq to be sent in november", "how many tq due to date", "how many TQs each contractor sent", "how many TQs on 26 december", "list TQs from 10 december", "how many Sample Steel TQs were sent",
))  # fmt: skip
def test_a_condition_it_cannot_hold_gives_no_number(question):
    got = ask(question)["answer"]
    assert got.startswith("I could not work out this part") and not ask(question)["query_records"]["rows"], got


def test_one_firm_spelled_two_ways_is_one_and_a_plain_word_is_no_firm():
    with db.connect() as conn:
        seed(conn, "q13", "u1", "TQ", 9061, "received", "2026-12-24", None, "SAMPLE STEEL CO.", "CIVIL", False)
        seed(conn, "q14", "u1", "TQ", 9062, "received", "2026-12-24", None, "General Piping Services", "PIPING", False)
    assert number("how many TQs from Sample Steel Co") == 4 and number("how many piping TQs") == 4
    assert "I could not work out" in ask("how many tqs in general")["answer"]
    assert ask("how many tqs in general")["part_unread"]  # the side panel asks its analyst instead
    assert ask("how many TQs by contractor")["answer"].lower().count("sample steel co") == 1


def test_approved_per_month_is_the_month_of_the_approval():
    got = ask("how many cfcs approved per month")["answer"]
    assert "- December 2026: 1" in got and "October" not in got  # it came in October


def test_a_reply_sent_and_then_closed_was_still_sent():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='resolved', resolved_at='2026-12-01T09:00:00Z' WHERE id='q05'")
    assert number("how many tq sent") == number("how many tq we sent") == 1
    assert "1 more was approved earlier" in ask("how many tq received in november were approved")["answer"]


def test_the_last_approved_is_by_the_day_of_the_approval():
    assert named("last approved query") == ["q04"] and named("oldest approved query") == ["q05"]  # q05 was sent since


def test_one_query_tells_the_day_it_was_approved_and_sent():
    assert "approved on 25 Nov 2026, sent on 26 Nov 2026" in ask("when was TQ-9055 sent")["answer"]


@pytest.mark.parametrize("question", (
    "how many copies must be submitted with a TQ", "how many contractors have open CFCs", "how many engineers must sign a CFC", "how many emails came for TQs",
    "what should we do", "what can i do", "what was sent in CFC 10", "which tq 5 days late", "how many people came today", "how many approved welders do we need", "how much late are the TQs",
    "what is a TQ", "what does the contract say about TQs", "how many days do we have to answer a TQ", "how many TQs does the contract allow",
    "what is the answer to TQ-9054", "which TQs mention earthing", "summarise TQ-9054", "draft a reply to TQ-9054", "how many standards",
    "how many standards and TQs do we have", "how many pages does TQ-9054 have", "compare TQ-9054 and CFC-7", "hello", "what is a gate valve",
    "what should the design pressure be", "what is due under clause 5", "what do I need to do to weld duplex steel",
))  # fmt: skip
def test_a_question_about_content_is_left_to_the_documents(question):
    assert ask(question) is None


# ------------------------------------------------------------------------------------------------------------------ Q3


def test_the_numbers_are_the_pages_own():
    rows = technical_queries.list_queries("u1", False, False)
    with db.connect() as conn:
        lines = technical_query_inbox.describe(conn, rows, frozenset())
    late = sum(1 for line in lines.values() if line["days_left"] is not None and line["days_left"] < 0)
    got = ask("how many queries are overdue")
    assert number("how many queries are overdue") == late == got["query_records"]["view_count"] and got["query_records"]["view"] == "overdue"


def test_a_follow_up_is_not_a_new_query_and_is_said():
    with db.connect() as conn:
        mail(conn, "q03", "2026-12-24")
    got = ask("how many queries did we receive today")
    assert got["answer"].startswith("**1 contractor question**") and "1 older one also had a new e-mail in that time." in got["answer"]
    assert (got["query_records"]["view"], got["query_records"]["view_count"]) == ("today", 2)  # what the page's own chip holds


# ------------------------------------------------------------------------------------------------------------------ Q4


def test_only_the_queries_the_person_may_see():
    assert "11 contractor questions" in ask("how many queries", admin=True)["answer"]
    assert "**1 contractor question**" in ask("how many queries", user="u2")["answer"]
    assert "**0 contractor questions**" in ask("how many queries", user=None)["answer"]
    assert "There is no TQ-9099" in ask("status of TQ-9099")["answer"]
    for question, _ in COUNTS + LISTS:
        assert "Hidden" not in json.dumps(ask(question))
    # the name of a contractor of a query they may not see is not recognised either
    assert ask("how many TQs from Hidden Contractor")["answer"].startswith("I could not work out")


def test_a_deadline_in_a_file_they_may_not_open_is_not_told():
    with db.connect() as conn:
        conn.execute("INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at) VALUES ('f1','INV.pdf','x',1,'f1.pdf','ready',1,'2026-12-24T08:00:00Z')")
        conn.execute("INSERT INTO query_attachments(id,message_id,filename,media_type,size_bytes,document_id,created_at) VALUES ('a1','m-q01-2026-12-24','INV-ABC-XYZ-TQ-09051.pdf','application/pdf',1,'f1','2026-12-24T08:00:00Z')")
        stamp = technical_query_inbox._stamps(conn, ["f1"])["f1"]
        conn.execute("INSERT INTO query_form_deadlines(document_id,stamp,numbers_json,dates_json,has_text,read_at) VALUES ('f1',?,'[]',?,1,'2026-12-24T08:00:00Z')", (stamp, json.dumps([{"dates": ["2026-12-30"], "why": None}])))
    seen = chat_queries.answer("status of TQ-9051", user_id="u1", readable=frozenset({"f1"}))["answer"]
    hidden = chat_queries.answer("status of TQ-9051", user_id="u1", readable=frozenset())["answer"]
    assert "30 Dec 2026" in seen and "30 Dec" not in hidden and "In a file you cannot open" in hidden


# ------------------------------------------------------------------------------------------------------------------ Q5


def test_what_a_count_cannot_know_is_said():
    assert "3 open ones have no confirmed deadline" in ask("how many queries are overdue")["answer"]
    assert "1 query has no contractor name recorded" in ask("how many queries from Sample Steel Co")["answer"]
    assert "1 more was approved earlier and is already sent or closed." in ask("how many TQs are approved")["answer"]
    assert "more are approved, with no sending recorded" in ask("how many queries were answered")["answer"]
    with db.connect() as conn:
        seed(conn, "q12", "u1", "TQ", 9060, "received", "2026-12-24", None, None, "ELEC", False, provider="library")
    got = ask("how many TQs did we receive today")["answer"]
    assert got.startswith("**1 TQ** came by e-mail on 24 Dec 2026.\nThe app also opened 1 from library papers"), got
    assert "7 TQs" in ask("how many TQs did we receive")["answer"] and "6 came by e-mail and 1 was opened by the app" in ask("how many TQs did we receive")["answer"]
    assert "- December 2026: 5 (1 opened by the app from library papers)" in ask("how many TQs per month")["answer"]
    assert "opened it from a library paper" in ask("status of TQ-9060")["answer"]


def test_a_zero_that_is_not_known_is_not_said_as_all_is_well():
    assert ask("how many CFCs are due next week")["answer"].startswith("**0 CFCs** due ") and "among the 2 with a confirmed deadline" in ask("how many CFCs are due next week")["answer"]
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET due_at=NULL")
    got = ask("how many TQs are overdue")["answer"]
    assert got.startswith("**Not known**: none of the 4 open ones has a confirmed deadline") and "**0" not in got, got


def test_a_record_made_to_try_the_app_is_left_out_and_named():
    with db.connect() as conn:
        seed(conn, "t1", "u1", "TQ", 99999, "awaiting_review", "2026-12-24", "2026-12-01", None, "TEST", True)
        seed(conn, "t2", "u1", "TQ", 9070, "awaiting_review", "2026-12-24", None, None, "ELEC", True)
        conn.execute("UPDATE technical_queries SET title_short='Test pressure of the hydrotest' WHERE id='t2'")
    got = ask("how many TQs")["answer"]
    assert got.startswith("**7 TQs**") and "Not counted: 1 test record (INV-ABC-XYZ-TQ-99999)." in got
    records = ask("what needs my approval")["query_records"]
    assert (records["view"], records["view_count"]) == ("waiting", 4)  # its link opens a list that leaves the test record out too
    assert "t1" not in named("what needs my approval") and "t2" in named("what needs my approval") and named("which TQs are overdue") == ["q03"]
    assert named("status of TQ-99999") == ["t1"]


def test_an_approved_reply_is_never_advised_for_sending_before_the_check():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET due_at='2026-12-20' WHERE id='q04'")
    check = "The app does not send replies to contractors and may not know that one already went out, so check first."
    assert ask("which TQs are overdue")["answer"].splitlines()[1:3] == ["1 of these 2 is approved, with no sending recorded.", check]
    for question in ("which TQs are overdue", "what should I do first today?", "which queries are approved but not sent?", "who must act today?", "which queries are late and which comes first?", "status of TQ-9054", "can TQ-9054 be sent?"):
        said = ask(question)["answer"]
        assert "check first" in said.lower() and "only need" not in said.lower(), question
    got = ask("what should I do first today?")["answer"]
    assert check in got and "Send first" not in got and named("what should I do first today?")[:3] == ["q03", "q04", "q07"]  # the longest late first, as on the Dashboard


def test_queries_late_by_the_same_days_come_in_one_order_everywhere():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET due_at='2026-12-20' WHERE id IN ('q03','q04','q07')")
    for question in ("What is overdue?", "who must act today?", "what should I do first today?", "which queries are late and which comes first?"):
        assert named(question)[:3] == ["q03", "q04", "q07"], question


def test_the_one_to_start_with_stands_first_in_its_list():
    with db.connect() as conn:  # nothing late: an approved one is due tomorrow, the waiting ones much later
        conn.execute("UPDATE technical_queries SET due_at='2027-01-20' WHERE due_at IS NOT NULL")
        conn.execute("UPDATE technical_queries SET due_at='2026-12-25' WHERE id='q04'")
    assert named("what should I do first today?")[0] == "q04"
    for start in ("what should I do today", "which queries are open", "which queries are approved", "show all queries", "which queries came this month", "what needs my approval", "which queries have a draft"):
        got = ask(f"{start} and which comes first?")
        if got and got["answer"].startswith("Start with") and got["query_records"]["rows"]:
            assert got["query_records"]["rows"][0]["ref"] in got["answer"].splitlines()[0], start


def test_the_approved_ones_not_sent_go_by_their_deadline():
    assert named("which queries are approved but not sent?") == ["q04", "q10"]  # q10 has no deadline, though it was approved


def test_a_reply_opened_again_after_its_approval_is_explained():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='awaiting_review' WHERE id='q04'")
    assert "approved on 22 Dec 2026, then opened again: the reply as it is now is not approved." in ask("status of TQ-9054")["answer"]
    assert "1 of these was opened again since and is not approved now." in ask("how many TQs did we approve this month")["answer"]


def test_a_title_says_what_it_is_about():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET title_short='FW: Invented_pump_seal.pdf' WHERE id='q07'")
        conn.execute("UPDATE technical_queries SET title_short='90000-ABC-CFC-00008.pdf', subject='90000-ABC-CFC-00008', extracted_question='Please confirm the invented flange rating.' WHERE id='q08'")
        conn.execute("UPDATE technical_queries SET title_short='CFC-00009', subject='CFC-00009' WHERE id='q09'")
    titles = {row["id"]: row["title"] for row in ask("which CFCs came in this month")["query_records"]["rows"]}
    assert titles["q07"] == "Invented pump seal" and "flange rating" in titles["q08"] and titles["q09"] == ""


def test_a_title_never_shows_the_people_of_a_sign_off_table():
    with db.connect() as conn:
        for title in ("Prepared by Invented Person Checked by Another Person", "Signature Invented Person", "Attention: Mr. Invented", "Person | | Attachments including revision: | |"):
            conn.execute("UPDATE technical_queries SET title_short=? WHERE id='q07'", (title,))
            assert ask("status of CFC-7")["query_records"]["rows"][0]["title"] == "" or "Person" not in ask("status of CFC-7")["answer"]
        conn.execute("UPDATE technical_queries SET title_short='Page 2 of 2 MS pipe drawing approved by COMPANY' WHERE id='q07'")
    assert ask("status of CFC-7")["query_records"]["rows"][0]["title"].endswith("MS pipe drawing approved by COMPANY")


def test_unknown_is_counted_among_the_ones_asked_about():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET due_at=NULL")
        conn.execute("UPDATE technical_queries SET contractor_name='Residue Treatment' WHERE id='q01'")
    assert number("how many TQs received in november are overdue") == 0 and "Not known" not in ask("how many TQs received in november are overdue")["answer"]
    assert number("how many TQs from Residue Treatment are closed") == 0
    assert "not in this count" not in ask("how many TQs from Residue Treatment")["answer"]


def test_a_real_title_that_holds_the_word_test_is_a_real_query():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET title_short='Hydrostatic leak (test) acceptance' WHERE id='q03'")
        conn.execute("UPDATE technical_queries SET title_short='FW: Test query - please ignore' WHERE id='q01'")
    got = ask("which TQs are overdue")
    assert [r["id"] for r in got["query_records"]["rows"]] == ["q03"] and number("how many TQs") == 5
    assert "Not counted" not in ask("how many TQs did we receive in november")["answer"]


def test_a_query_typed_in_is_not_called_an_e_mail():
    with db.connect() as conn:
        seed(conn, "h1", "u1", "TQ", 9080, "received", "2026-12-24", None, None, "ELEC", False, provider="manual")
        seed(conn, "h2", "u1", "TQ", 9081, "received", "2026-12-24", None, None, "ELEC", False, provider="library")
    assert ask("how many TQs did we receive today")["answer"].startswith("**2 TQs** came by e-mail or were entered by hand on 24 Dec 2026.")


def test_nothing_awaits_approval_is_said():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='received' WHERE status='awaiting_review'")
    assert ask("what needs my approval")["answer"].splitlines()[0 if "Send first" not in ask("what needs my approval")["answer"] else 1].startswith("No written reply waits for an engineer now")


@pytest.mark.parametrize("question", ("is the reply approved", "the reply is ready to send", "what should I do next", "what do I do now"))
def test_a_follow_up_about_something_else_is_not_taken(question):
    assert ask(question) is None


def test_the_kind_itself_is_no_discipline():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET discipline_code='TQ' WHERE id='q01'")
    got = ask("how many TQs per discipline")["answer"]
    assert "- TQ:" not in got and "- Not recorded: 1" in got


def test_everyday_ways_to_ask():
    got = ask("how old is the oldest open CFC?")
    assert [r["id"] for r in got["query_records"]["rows"]] == ["q10"] and "It came 70 days ago, on 15 Oct 2026." in got["answer"]
    assert named("how many replies are ready to send") == named("how many queries are approved but not sent") and number("how many replies are ready to send") == 2
    assert "The highest number is INV-ABC-XYZ-CFC-00010, which came before it, on 15 Oct 2026." in ask("latest cfc")["answer"]


def test_with_technical_queries_off_it_is_not_asked(monkeypatch):
    monkeypatch.setattr(settings, "technical_queries_enabled", False)
    assert ask("how many TQs are overdue") is None


# -------------------------------------------------------------------------------------------------------------- Q6, Q7


@pytest.mark.parametrize("model", ("local", "claude"))
def test_in_chat_no_model_is_asked_or_reads_it_later(model, monkeypatch):
    def never(*args, **kwargs):
        raise AssertionError("a model was asked")

    monkeypatch.setattr(chat_model, "generate", never)
    client = TestClient(app, base_url="http://127.0.0.1")
    chat_id = client.post("/api/conversations", json={}).json()["id"]
    sent = client.post(f"/api/conversations/{chat_id}/ask", json={"question": "which TQs are overdue?", "model": model})
    assert sent.status_code == 200, sent.text
    messages = client.get(f"/api/conversations/{chat_id}").json()["messages"]
    last = messages[-1]
    assert last["answer_type"] == "metadata" and "**2 TQs** overdue" in last["text"]  # sign-in is off: every query is counted
    assert [row["id"] for row in last["query_records"]["rows"]] == ["q11", "q03"] and last["query_records"]["view"] == "overdue"
    assert "secret" not in json.dumps(last)
    assert chat_model.previous_text(last) is None and chat_model.previous_text(last, app_lane=True) is None


# ----------------------------------------------------------------------------------------------------- the assistant's first screen


def test_every_figure_of_the_first_screen_is_the_answer_to_its_own_question():
    with db.connect() as conn:
        seed(conn, "t1", "u1", "TQ", 99999, "awaiting_review", "2026-12-24", "2026-12-01", None, "TEST", True)
        seed(conn, "l1", "u1", "TQ", 9081, "received", "2026-12-24", None, None, "ELEC", False, provider="library")
        conn.execute("UPDATE technical_queries SET due_at='2026-12-20' WHERE id='q04'")
    got = chat_queries.brief(user_id="u1", readable=frozenset())
    assert {f["key"]: f["count"] for f in got["figures"]} == {"overdue": 3, "ready": 2, "waiting": 3, "came": 3}
    for f in got["figures"]:
        assert number(f["ask"]) == f["count"], (f, ask(f["ask"])["answer"])
    assert got["first"].startswith("3 contractor questions are overdue. Start there, and check first whether a reply") and ask(got["first_ask"])["answer"].startswith("**3 contractor questions** overdue")
    assert "Hidden" not in json.dumps(got) and chat_queries.brief(user_id=None, readable=frozenset())["figures"][0]["count"] == 0


def test_the_first_screen_has_its_route_and_says_when_it_is_off(monkeypatch):
    client = TestClient(app, base_url="http://127.0.0.1")
    got = client.get("/api/assistant/brief")
    assert got.status_code == 200 and got.json()["on"] and len(got.json()["figures"]) == 4
    monkeypatch.setattr(settings, "technical_queries_enabled", False)
    assert client.get("/api/assistant/brief").json() == {"on": False, "figures": [], "first": None, "first_ask": None, "note": None, "boundary": None, "first_why": None, "first_late": True, "first_one": False, "also": [], "changes": None, "asks": [], "here": None}


@pytest.mark.parametrize("question", ("How many TQs and CFCs did we receive this month?", "What is due next week?", "Latest CFC", "How old is the oldest open CFC?", "Queries per contractor"))
def test_the_ready_questions_are_answered_by_the_records(question):
    got = ask(question)
    assert got and "I could not work out" not in got["answer"], got


def on_record(tmp_path, *records):
    import json

    (tmp_path / "query_records.json").write_text(json.dumps({"records": list(records)}))


def test_a_reply_on_record_is_neither_open_nor_late_and_every_count_names_it(tmp_path):
    before = {q: ask(q)["answer"] for q in ("how many open queries", "which queries are overdue", "what needs my approval")}
    assert not any("on record" in a for a in before.values())
    on_record(
        tmp_path,
        {"number": "TQ-9053", "state": "replied", "replied_on": "2026-12-19", "source": "invented register", "held": False},
        {"number": "TQ-9054", "state": "company_text", "source": "invented form", "held": True},
    )
    note = "1 has a reply on record that the app did not send: it is not counted as open. A person must look at it and close it."
    for question in ("how many open queries", "which queries are overdue", "what needs my approval", "who must act today?"):
        got = ask(question)["answer"]
        assert note in got or question == "what needs my approval", question
        assert "q03" not in named(question), question
    assert named("which queries have a reply on record") == ["q03"]
    records = ask("which queries have a reply on record")["query_records"]
    assert (records["view"], records["view_count"]) == ("record", 1)
    one = ask("status of TQ-9053")["answer"]
    assert "**reply on record**" in one and "A reply of 19 Dec 2026 is on record (invented register); the app did not send it. The app does not hold that reply." in one
    form = ask("status of TQ-9054")["answer"]
    assert "stands in its form without a signature (invented form): nobody has said yet whether it went out." in form and "Next step: Compare it with COMPANY's text in the form." in form
    assert note in ask("how many TQs")["answer"] and ask("how many TQs")["answer"].startswith("**6 TQs**")
    assert note in chat_queries.brief(user_id="u1")["note"]


@pytest.mark.parametrize(("typed", "same"), (("how many contractor questions do we have", "how many queries do we have"), ("which contractor questions need approval", "which queries need approval"), ("how many contractors' questions are overdue", "how many queries are overdue")))
def test_the_app_understands_the_words_it_uses_itself(typed, same):
    assert ask(typed)["answer"] == ask(same)["answer"]
