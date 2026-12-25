"""The side panel's answers from the records (owner, 24 Dec 2026): short first, the open query explained, what the questions tell the
business. Invented queries only; no model, no network.

  A1 "what needs my approval" names three to start with and why; the rest stay in the answer, behind one press;
  A2 every finding's number is worked out by hand here, and the question it offers lists the same queries;
  A3 a finding without enough behind it is not made, and an unknown figure is never 0;
  A4 a query or a paper the person may not open is neither counted nor named, and the open query gives only what its page gives;
  A5 beside an open query "it" and "this" mean that query: its standing is told by code, any other question names it, and what its
     attachments say goes only to an engine that may have them; a question about other things is answered as typed.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import (
    assistant_findings,
    chat_queries,
    db,
    technical_queries,
)
from app.config import settings
from app.main import app
from tests.test_chat_queries import (  # noqa: F401 - the seeded queries are its fixture
    ask,
    seed,
    storage,
)


def got(user="u1", admin=False, readable=frozenset()):
    return {f["key"]: f for f in assistant_findings.findings(user_id=user, is_admin=admin, readable=readable)["findings"]}


def test_three_to_start_with_and_why():
    with db.connect() as conn:
        seed(conn, "w4", "u1", "TQ", 9060, "awaiting_review", "2026-12-14", None, None, "ELEC", True)
        seed(conn, "w5", "u1", "TQ", 9061, "awaiting_review", "2026-12-24", None, None, "ELEC", True)
    records = ask("what needs my approval today")["query_records"]
    assert records["start"] == 3 and [r["id"] for r in records["rows"]] == ["q03", "q07", "q02", "w4", "w5"]
    assert [r.get("why") for r in records["rows"]] == ["4 days overdue.", "1 day overdue.", "Due in 2 days.", None, None]
    assert "2 of them are overdue." in records["summary"]
    assert ask("which TQs are overdue")["query_records"]["start"] == 0


def test_no_start_when_three_or_fewer_wait():
    assert ask("what needs my approval today")["query_records"]["start"] == 0  # three in all: they are the list


def test_why_says_what_is_not_known():
    with db.connect() as conn:
        for n, day in enumerate(("2026-12-14", "2026-12-24", "2026-12-23", "2026-12-22")):
            seed(conn, f"n{n}", "u2", "CFC", 70 + n, "awaiting_review", day, None, None, "ELEC", True)
        conn.execute("UPDATE technical_queries SET status='received' WHERE id='q11'")
    rows = ask("what needs my approval", user="u2")["query_records"]["rows"]
    assert [r["why"] for r in rows[:3]] == ["No deadline is known. It has waited 10 days.", "No deadline is known. It has waited 2 days.", "No deadline is known. It has waited 1 day."]


def test_approved_but_not_sent():
    f = got()["unsent"]
    assert f["title"] == "2 replies approved, no sending recorded" and "3 days since its approval" in f["means"]  # q10 on 21 Dec, q04 on 22 Dec
    assert [q["id"] for q in f["queries"]] == ["q10", "q04"]
    assert {r["id"] for r in ask(f["ask"])["query_records"]["rows"]} == {"q04", "q10"}


def test_the_discipline_with_the_most_questions():
    assert "discipline" not in got()  # PIPING and CIVIL raised four each: no pattern
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET discipline_code='PIPING' WHERE id='q03'")
    f = got()["discipline"]
    assert f["title"] == "PIPING has the most questions: 5 of 10" and "discipline recorded" not in f["means"]


def test_too_few_with_a_known_discipline_make_no_pattern():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET discipline_code=NULL WHERE id NOT IN ('q01','q02','q04','q03')")
    assert "discipline" not in got() and "source" not in got()


def paper(conn, doc="docA", title="Invented Schedule Q"):
    conn.execute("INSERT INTO documents(id,filename,size_bytes,sha256,stored_path,status,uploaded_at) VALUES (?,?,1,?,?,'indexed','2026-12-01T00:00:00Z')", (doc, f"{title}.pdf", doc, f"/x/{doc}"))


def cites(conn, query, *docs, page=7):
    conn.execute("UPDATE query_drafts SET citations_json=? WHERE query_id=?", (json.dumps([{"label": "S1", "document_id": d, "page": page} for d in docs]), query))


def test_the_paper_behind_the_most_questions():
    with db.connect() as conn:
        paper(conn)
        for query in ("q02", "q03", "q04", "q11"):  # q11 is another person's
            cites(conn, query, "docA", "docA")
    f = got(readable=frozenset({"docA"}))["source"]
    assert f["title"] == "One paper stands behind 3 questions: Invented Schedule Q" and "Page 7 is used most, by 3 of them" in f["means"]
    assert "source" not in got(readable=frozenset())  # a paper this person may not open is not mentioned
    assert "4 questions" in got(user=None, admin=True, readable=None)["source"]["title"]


def test_an_older_version_of_a_reply_is_not_counted():
    with db.connect() as conn:
        paper(conn)
        for query in ("q02", "q03", "q04"):
            cites(conn, query, "docA")
        conn.execute("INSERT INTO query_drafts(id,query_id,version,answer,created_at) VALUES ('new','q02',2,'x','2026-12-24T00:00:00Z')")
    assert "source" not in got(readable=None)


def test_the_open_query_is_explained_from_its_record():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET proposed_question=? WHERE id='q03'", ("May the invented pipe be thinner? " * 30,))
    client = TestClient(app, base_url="http://127.0.0.1")
    one = client.get("/api/assistant/queries/q03").json()
    assert one["ref"].endswith("9053") and one["late"] and one["asks"].endswith(" ...") and one["asks_cut"] and one["reply"] == "secret reply words" and not one["reply_cut"]
    assert any("Nobody has confirmed the question" in m for m in one["missing"]) and one["missing"][-1] == "An engineer has not approved the reply. Its page lists any points to check first."
    done, gone = (client.get(f"/api/assistant/queries/{q}").json()["missing"] for q in ("q04", "q05"))
    assert done[-1] == "Its page may still list points to check by hand: look there before the reply is used."  # never "nothing" beside a page that asks
    assert not any("check by hand" in m for m in gone)
    none = client.get("/api/assistant/queries/q09").json()
    assert none["reply"] is None and "No reply has been written yet." in none["missing"]
    assert client.get("/api/assistant/queries/nothing").status_code == 404
    sent = client.get("/api/assistant/queries/q05").json()
    assert not sent["late"] and sent["deadline"] is None and not any("approved" in m for m in sent["missing"])


def test_a_query_of_another_person_is_not_explained():
    item = technical_queries.get("q11", None, True, True)
    assert chat_queries.explain(item, user_id="u1", is_admin=False, readable=frozenset()) is None


def test_the_findings_have_their_route_and_no_cost(monkeypatch):
    client = TestClient(app, base_url="http://127.0.0.1")
    body = client.get("/api/assistant/findings").json()
    assert body["findings"] and "no cost figures" in body["boundary"]
    monkeypatch.setattr(settings, "technical_queries_enabled", False)
    assert client.get("/api/assistant/findings").json() == {"findings": [], "boundary": None}


@pytest.mark.parametrize("question", ("Which queries are approved but not sent?", "Queries per discipline"))
def test_the_questions_the_findings_offer_are_answered(question):
    assert ask(question) and "could not work out" not in ask(question)["answer"]


SEEN = {"user_id": "u1", "is_admin": False, "readable": None}


@pytest.mark.parametrize("question", ("When is it due?", "is this approved?", "has the reply been sent", "deadline of this query", "when did it come", "status?", "is it overdue?", "how many days are left for this?", "is it ready to send", "has our reply gone out", "who is it from?", "is the deadline confirmed?", "can I send this now"))
def test_beside_an_open_query_its_standing_is_told_by_code(question):
    out = chat_queries.answer(question, **SEEN, about="q03")
    assert out and [r["id"] for r in out["query_records"]["rows"]] == ["q03"] and "Next step" in out["answer"]


@pytest.mark.parametrize("question", ("What is overdue?", "How many queries are overdue? show it by status", "How many TQs came this month?", "Where does TQ-9053 stand?", "What is due next week?"))
def test_beside_an_open_query_other_questions_are_answered_as_typed(question):
    assert chat_queries.answer(question, **SEEN, about="q05") == chat_queries.answer(question, **SEEN)


@pytest.mark.parametrize("question", ("What does the contract say about this?", "what was sent in it", "what is the answer to this", "Which standard applies?", "what does it say about approved vendors"))
def test_beside_an_open_query_what_papers_say_is_not_told_from_the_record(question):
    assert chat_queries.answer(question, **SEEN, about="q03") is None


def test_an_open_query_the_person_may_not_see_changes_nothing():
    assert chat_queries.answer("When is it due?", user_id="u1", readable=frozenset(), about="q11") is None
    assert chat_queries.named("What does the contract say about this?", "q11", user_id="u1", is_admin=False, readable=frozenset(), papers=frozenset()) is None


@pytest.fixture
def number_only():
    """A query whose e-mail says only a number: what it is about stands in its request, which may be an attachment's."""
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET title_short=NULL, subject='TQ-09053.pdf', proposed_question='May the invented valve be made of brass?' WHERE id='q03'")


def held(doc="f9", filed=False):
    """The query's mail has a file."""
    with db.connect() as conn:
        paper(conn, doc, "Invented form")
        conn.execute("INSERT INTO query_attachments(id,message_id,document_id,filename,media_type,size_bytes,created_at) SELECT 'a9', id, ?, 'form.pdf', 'application/pdf', 1, '2026-12-24T00:00:00Z' FROM query_messages WHERE query_id='q03' LIMIT 1", (doc,))
        if filed:
            technical_queries.mark_filed(conn, doc, None)


def test_the_words_of_an_attachment_go_only_where_they_may(number_only):
    held()
    ask_ = "What does the contract say about this?"
    may = chat_queries.named(ask_, "q03", **SEEN, papers=frozenset({"f9"}))
    assert "brass" in may.question and may.papers == {"f9"} and may.short == f"About TQ-9053: {ask_}"
    for papers, title in ((frozenset(), True), (frozenset({"f9"}), False)):
        out = chat_queries.named(ask_, "q03", **SEEN, papers=papers, title=title)
        assert out.question == out.short and not out.title and not out.papers


def test_the_subject_of_the_mail_needs_no_file():
    held()
    out = chat_queries.named("Which standard applies to this?", "q03", **SEEN, papers=frozenset())
    assert out.title == "Invented title 9053" and not out.papers


@pytest.mark.parametrize("question", ("Which standard applies to pumps?", "what is a gate valve and how does it work?", "What does the contract require the contractor to submit?", "how many queries are late, is it many"))
def test_it_is_not_always_the_open_query(question):
    assert chat_queries.named(question, "q03", **SEEN, papers=frozenset()) is None


def _asked_in_chat(question, model, query_id="q03"):
    client = TestClient(app, base_url="http://127.0.0.1")
    made = client.post("/api/conversations", json={}).json()["id"]
    return client.post(f"/api/conversations/{made}/ask", json={"question": question, "model": model, "query_id": query_id}).json()


def _turns(told):
    from app import chat_model

    return chat_model.transcript(chat_model.history(told["conversation"]["id"], allowed_document_ids=frozenset(), before_ordinal=99))


def test_the_chat_route_tells_the_open_query_by_code():
    told = _asked_in_chat("When is it due?", "local")
    assert told["user_message"]["text"] == "When is it due?" and told["assistant_message"]["query_records"]["rows"][0]["id"] == "q03"


def test_the_name_serves_one_search_and_is_never_kept_or_sent_on(monkeypatch):
    from app import chat

    seen = []
    real = chat.resolve_followup
    monkeypatch.setattr(chat, "resolve_followup", lambda q, before: seen.append(q) or real(q, before))
    held(filed=True)
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET title_short=NULL, subject='TQ-09053.pdf', proposed_question='May the invented valve be made of brass?' WHERE id='q03'")
    told = _asked_in_chat("What does the contract say about this?", "local")
    assert "brass" in seen[0]  # this turn's search has it
    assert told["question"] == told["user_message"]["text"] == "What does the contract say about this?"
    assert told["conversation"]["title"] == "What does the contract say about this?" and "brass" not in told["resolved_question"]
    assert told["assistant_message"]["payload"]["context_document_ids"] == ["f9"]
    assert "brass" not in _turns(told)


def test_without_a_name_nothing_is_searched_and_that_is_said(number_only):
    # Claude chosen and no Claude app connected: nothing beyond the number may go, and a search for a number finds nothing
    told = _asked_in_chat("What does the contract say about this?", "claude")
    assert "so I did not search" in told["assistant_message"]["text"] and told["user_message"]["text"] == "What does the contract say about this?"


@pytest.mark.parametrize("question", ("thanks", "make it shorter"))
def test_small_talk_and_rewording_are_not_about_the_open_query(question):
    assert "so I did not search" not in (_asked_in_chat(question, "claude")["assistant_message"]["text"] or "")


@pytest.mark.parametrize("question", ("What is overdue this week", "what needs my approval next week"))
def test_a_time_that_does_not_narrow_is_said(question):
    assert "does not narrow it" in ask(question)["answer"]
    assert "does not narrow it" not in ask("What is overdue?")["answer"] and "does not narrow it" not in ask("What needs my approval today?")["answer"]


@pytest.mark.parametrize("question, same", (
    ("What came yesterday?", "Which queries came yesterday?"), ("Did anything come in today?", "Which queries came in today?"),
    ("What is due on 31 December?", "Which queries are due on 31 December?"), ("What is ready to send?", "Which queries are ready to send?"),
    ("What did we approve today?", "Which queries did we approve today?"), ("How many replies have we sent this month?", "How many queries have we sent this month?"),
    ("Which contractor asks the most questions?", "Which contractor has the most queries?"), ("Which contractor sends the most queries?", "Which contractor has the most queries?"),
    ("How many came yesterday?", "How many queries came yesterday?"), ("How many replies are waiting for approval?", "How many queries are waiting for approval?"),
    ("What is assigned to me?", "Which queries are assigned to me?"), ("What is due on Sunday?", "Which queries are due on 27 December?"),
    ("Did we answer TQ-9055?", "Status of TQ-9055"), ("Which TQs came this week and are not approved?", "Which TQs came this week, not approved?"),
))  # fmt: skip
def test_everyday_questions_that_name_no_query_are_answered_the_same(question, same):
    """Asked on the real records on 24 Dec 2026 and lost to the document search."""
    one, other = ask(question), ask(same)
    assert one and "could not work out" not in one["answer"]
    assert [r["id"] for r in one["query_records"]["rows"]] == [r["id"] for r in other["query_records"]["rows"]]
    assert one["answer"].split("\n")[0] == other["answer"].split("\n")[0]


@pytest.mark.parametrize("question", ("What is approved for sour service?", "What is the due date in the contract?", "What is closed drain system", "What did we agree with the contractor?", "what is required on 31 December"))
def test_everyday_words_about_papers_stay_with_the_papers(question):
    assert ask(question) is None


def test_two_conditions_joined_by_and_must_both_hold():
    late = {r["id"] for r in ask("Which queries are overdue?")["query_records"]["rows"]}
    out = ask("Which queries are overdue and not approved?")
    open_ = {r["id"] for r in ask("Which queries are not approved?")["query_records"]["rows"]}
    assert {r["id"] for r in out["query_records"]["rows"]} == late & open_ and "overdue" in out["answer"] and "not approved" in out["answer"]
    assert "could not work out" in ask("Which queries are approved and sent?")["answer"]


def test_the_same_number_twice_in_one_project_is_not_called_another_project():
    with db.connect() as conn:
        seed(conn, "q50", "u1", "TQ", 9053, "received", "2026-12-24", None, None, "ELEC", False)
    assert "recorded twice" in ask("where does TQ-9053 stand")["answer"]


def test_no_discipline_is_named_the_first_while_many_are_unknown():
    with db.connect() as conn:
        for n in range(12):
            seed(conn, f"x{n}", "u1", "TQ", 9300 + n, "received", "2026-12-24", None, None, "ELEC", False)
        assert "discipline" in got(readable=None)
        conn.execute("UPDATE technical_queries SET discipline_code=NULL WHERE id IN ('x0','x1','x2','x3','x4','x5')")
        conn.commit()
    assert "discipline" not in got(readable=None)


def test_reviews_done_are_counted():
    from app import chat_counts

    assert chat_counts.asked("How many reviews have we done?").subjects == ("reviews",)
    assert chat_counts.asked("How many standards have we done?") is None


def test_who_did_it_is_told_or_said_not_to_be_known():
    with db.connect() as conn:
        conn.execute("DELETE FROM query_decisions WHERE query_id='q04'")
    assert "Nobody is recorded" in chat_queries.answer("who approved it?", **SEEN, about="q04")["answer"]
    with db.connect() as conn:
        conn.execute("INSERT INTO query_decisions(id,query_id,actor_user_id,decision,created_at) VALUES ('dx','q04','u2','approve','2026-12-24T00:00:00Z')")
    assert "Last approved by u2." in chat_queries.answer("who approved it?", **SEEN, about="q04")["answer"]
    assert "The app has no record of sending our reply." in chat_queries.answer("who sent it?", **SEEN, about="q04")["answer"]
    assert "does not say who" in chat_queries.answer("who sent it?", **SEEN, about="q05")["answer"]
    assert "From: " in chat_queries.answer("who is it from?", **SEEN, about="q04")["answer"]


def test_can_it_be_sent_is_answered_first():
    assert chat_queries.answer("can I send this now?", **SEEN, about="q03")["answer"].startswith("Not yet")
    assert chat_queries.answer("is it ready to send?", **SEEN, about="q04")["answer"].startswith("The reply is approved, so it can be sent. The app does not send replies")


@pytest.mark.parametrize("typed, meant", (
    ("any tq pending approvel", "any tq pending approval"), ("how many tqs are aproved", "how many tqs are approved"), ("how many cfc aproved but not snt", "how many cfc approved but not sent"),
    ("cfcs due tmrw", "cfcs due tomorrow"), ("wht came in last 7 days", "what came in last 7 days"), ("whats pending with me", "what is pending with me"),
    ("did the contractor send anything this week", "what came this week"), ("which tqs are waiting", "which tqs are awaiting approval"),
))  # fmt: skip
def test_a_typing_mistake_or_a_short_form_gives_the_same_answer(typed, meant):
    one, other = ask(typed), ask(meant)
    assert one and one["answer"].split("\n")[0] == other["answer"].split("\n")[0] and one["query_records"]["rows"] == other["query_records"]["rows"]


def test_a_word_between_approval_and_approved_is_not_guessed():
    out = ask("how many tqs approvel")
    assert out is None or "could not work out" in out["answer"]


def test_a_longer_number_does_not_make_a_new_contractor():
    with db.connect() as conn:
        seed(conn, "q60", "u1", "CFC", 8, "received", "2026-12-24", None, None, "ELEC", False)
        conn.execute("UPDATE technical_queries SET subject=?, ref_key=? WHERE id='q60'", ("INV-ABC-PKG-XYZ-CFC-00008 - ELEC_t", "INV-ABC-PKG-XYZ-CFC-8"))
        seed(conn, "q61", "u1", "CFC", 8, "received", "2026-12-23", None, None, "ELEC", False)
    row = next(r for r in chat_queries._rows("u1", False, None) if r.row["id"] == "q60")
    assert row.row["contractor_code"] == "ABC" and "PKG" not in ask("queries per contractor")["answer"]
    assert "recorded twice" in ask("show me CFC-8")["answer"]


def test_a_count_of_one_discipline_says_how_many_have_none():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET discipline_code=NULL WHERE id='q02'")
        conn.execute("UPDATE technical_queries SET discipline_code='TO' WHERE id='q05'")
    assert "have no discipline recorded" in ask("how many PIPING queries do we have")["answer"] and "TO:" not in ask("queries per discipline")["answer"]


def test_a_database_the_start_never_saw_gives_nothing_and_no_fault(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "bare.sqlite")
    db.reset_connection()
    db.init_db()
    client = TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False)
    assert client.get("/api/assistant/queries/any").status_code == 404
    assert client.get("/api/assistant/brief").json()["figures"][0]["count"] == 0 and client.get("/api/assistant/findings").status_code == 200
    monkeypatch.setattr(settings, "technical_queries_enabled", False)
    assert client.get("/api/assistant/queries/q03").status_code == 404


def test_the_opening_fits_the_page():
    client = TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False)
    here = client.get("/api/assistant/brief?page=standards").json()["here"]
    assert here["title"] == "Can the standards be searched?" and here["head"]
    assert client.get("/api/assistant/brief?page=dashboard").json()["here"] is None and client.get("/api/assistant/brief").json()["here"] is None
    assert client.get("/api/assistant/brief?pag=review").status_code == 422


def test_a_fault_in_the_pages_own_state_leaves_the_opening(monkeypatch):
    from app import chat_quick

    def broken(page, scope):
        raise RuntimeError("no")

    monkeypatch.setattr(chat_quick, "beside", broken)
    got = TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False).get("/api/assistant/brief?page=review")
    assert got.status_code == 200 and got.json()["here"] is None and got.json()["figures"]
