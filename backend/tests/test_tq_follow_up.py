"""A mail or a paper that comes later (audit of 28 Dec 2026, faults 3 to 6). Invented; no model, no network."""

from __future__ import annotations

import json

import pytest

from app import technical_queries as tq
from app import technical_query_app_draft as D
from app import technical_query_auto as A
from app import technical_query_follow_up as F
from app import technical_query_hold as H
from app import technical_query_jobs as J
from app.db import connect
from app.technical_query_mail import LATER, shown_question
from tests.test_tq_bundle_split import PRE, store  # noqa: F401 - `store` is the fixture

VISIBLE = ("u1", True, True)


def _mail(n: int, body: str = "Which pipe?", sender: str = "sender@vendor.example") -> dict:
    return {"provider": "synthetic", "mailbox_id": "box", "provider_message_id": f"m{n}", "provider_thread_id": "t1", "from_address": sender,
            "subject": f"{PRE}CFC-00911 Pipe", "body": body, "received_at": f"2026-12-0{n}T08:00:00Z"}  # fmt: skip


def _come(n: int, body: str | None = None) -> str:
    return tq.import_message(_mail(n, body or ("Which pipe?" if n == 1 else f"Which valve {n}?")), "u1", False, True)[0]["id"]


def _at(table: str, query_id: str, at: str) -> None:
    with connect() as conn:
        conn.execute(f"UPDATE {table} SET created_at=? WHERE query_id=?", (at, query_id))


@pytest.fixture
def replied(store, monkeypatch):  # noqa: F811
    """A query prepared and answered by the app this morning; its second e-mail comes now."""
    query = _come(1)
    job = J.enqueue(query, set(), *VISIBLE, start_thread=False)
    J._set(job, state="done")
    tq.add_draft(query, "Use the pipe of the drawing.", [], [], None, *VISIBLE, model="claude-invented")
    for table in ("query_messages", "query_drafts", J.TABLE):
        _at(table, query, "2026-12-01T08:00:00Z")
    monkeypatch.setattr(D, "claude_only", lambda: True)
    monkeypatch.setattr("app.technical_query_company_words.certain", lambda _q: True)
    return query


def _jobs(query: str) -> list[dict]:
    with connect() as conn:
        return [{**dict(r), "caller": json.loads(r["caller_json"])} for r in conn.execute(f"SELECT * FROM {J.TABLE} WHERE query_id=? ORDER BY rowid", (query,))]


def _auto_prepare(query: str, monkeypatch) -> None:
    from app import gmail_worker

    class Scope:
        readable_with_attachments, user_id, is_admin, unrestricted = frozenset(), "u1", True, True

    monkeypatch.setattr(gmail_worker.access, "scope_for_user", lambda _u: Scope)
    gmail_worker.auto_prepare(query, "u1")


def _whole_start(monkeypatch) -> None:
    """The server start as it is (`main.lifespan`), every step in its own order; only the background threads stay still."""
    from fastapi.testclient import TestClient

    from app import gmail_import_jobs, gmail_sync, technical_query_check_mail
    from app.main import app

    for module in (J, gmail_import_jobs, gmail_sync, technical_query_check_mail):
        monkeypatch.setattr(module, "start", lambda *_a, **_k: None)
    monkeypatch.setattr(J, "AUTO_START", True)
    with TestClient(app):
        pass


def test_a_second_mail_prepares_the_query_again_and_the_apps_reply_is_written_again(replied, monkeypatch):
    _auto_prepare(replied, monkeypatch)
    assert len(_jobs(replied)) == 1  # nothing new came: nothing is done twice
    assert _come(2, "Which valve?") == replied
    _auto_prepare(replied, monkeypatch)
    last = _jobs(replied)[-1]
    assert last["state"] == "queued" and last["caller"]["follow_up"] is True
    asked = []
    monkeypatch.setattr(D, "enqueue", lambda q, caller: asked.append(q))
    monkeypatch.setattr(tq, "prepare_evidence", lambda *_a, **_k: None)
    monkeypatch.setattr("app.technical_query_pictures.enqueue", lambda *_a, **_k: None)
    J.run_job(last["id"], wait_for_review=False)
    assert asked == [replied]


def test_a_preparation_that_runs_already_is_followed_by_another(replied, monkeypatch):
    J._set(_jobs(replied)[0]["id"], state="running")
    _come(2)
    _auto_prepare(replied, monkeypatch)
    first, second = _jobs(replied)
    assert second["state"] == "queued"
    monkeypatch.setattr(J, "_attachments_reading", lambda _q: False)
    with connect() as conn:
        assert J.next_ready(conn) is None  # never two of one query together
    J._set(first["id"], state="done")
    with connect() as conn:
        assert J.next_ready(conn) == second["id"]


@pytest.mark.parametrize("work", ["wording", "own reply", "decision", "nothing"])
def test_a_persons_work_is_never_written_over(replied, monkeypatch, work):
    _come(2)
    with connect() as conn:
        if work == "wording":
            conn.execute("UPDATE technical_queries SET edited_question='Mine?' WHERE id=?", (replied,))
        elif work == "decision":
            draft = conn.execute("SELECT id FROM query_drafts WHERE query_id=?", (replied,)).fetchone()[0]
            conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,decision,created_at) VALUES ('d1',?,?,'approve','2026-12-01T09:00:00Z')", (replied, draft))
    if work == "own reply":
        tq.add_draft(replied, "My own words.", [], [], "u1", *VISIBLE)
        _at("query_drafts", replied, "2026-12-01T08:00:00Z")
    assert F.to_write(replied) is (work == "nothing")
    asked = []
    monkeypatch.setattr(D, "enqueue", lambda q, caller: asked.append(q))
    D.after_preparation(replied, {"user_id": "u1", "follow_up": True})
    assert asked == ([replied] if work == "nothing" else [])
    item = tq.get(replied, *VISIBLE)
    assert A.ready(item)["marks"][0] == F.BEFORE  # said in every case


def test_the_new_mails_turn_waits_for_the_reply_being_written(replied, monkeypatch):
    _come(2)
    caller = {"user_id": "u1", "follow_up": True}
    monkeypatch.setattr(J, "is_drafting", lambda _q: True)
    assert D.write(replied, caller) == "wait"
    monkeypatch.setattr(D, "_pending", {replied: caller})
    D.written(replied)  # the reply begun before the e-mail is saved: the turn stays
    assert D.waiting() == [replied]
    monkeypatch.setattr(J, "is_drafting", lambda _q: False)
    tq.add_draft(replied, "Knows both.", [], [], None, *VISIBLE, model="claude-invented")
    _at("query_drafts", replied, "2026-12-31T08:00:00Z")
    assert D.write(replied, caller) == "skipped"  # that one knew it


def test_a_reply_begun_before_the_mail_says_so_first(replied):
    read = tq.get(replied, *VISIBLE)
    with connect() as conn:
        assert F.with_note(conn, read, ["x"]) == ["x"]
    _come(2)
    with connect() as conn:
        told = F.with_note(conn, read, ["x"])
    assert told == [F.KEPT, "x"]
    tq.add_draft(replied, "Knows the first only.", [], told, None, *VISIBLE, model="claude-invented")
    _at("query_drafts", replied, "2026-12-31T08:00:00Z")
    assert A.ready(tq.get(replied, *VISIBLE))["marks"][0] == F.KEPT and F.to_write(replied)
    assert F.take_up(replied)
    with connect() as conn:
        assert conn.execute("SELECT status FROM technical_queries WHERE id=?", (replied,)).fetchone()[0] == "drafting"


def test_a_paper_of_the_library_is_no_new_mail(replied):
    with connect() as conn:
        conn.execute("UPDATE query_messages SET provider='library', created_at='2026-12-31T08:00:00Z' WHERE query_id=?", (replied,))
        assert not F.came_after(conn, replied, "2026-12-01T08:00:00Z")
    assert F.points(tq.get(replied, *VISIBLE), {"created_at": "2026-12-01T08:00:00Z"}) == []


def _shown(*bodies: str, inbound=None) -> str:
    rows = [{"id": str(n), "provider": "gmail", "mailbox_id": "none", "body": b, "is_inbound": (inbound or [1] * len(bodies))[n]} for n, b in enumerate(bodies)]
    return shown_question({"messages": rows})["extracted_question_main"]


def test_the_question_of_a_later_mail_is_asked_too():
    first = "Please confirm the pipe size."
    asked = _shown(first, "Please confirm the valve type instead.\n\nFrom: A Person\nSent: Monday\n\n> " + first)
    assert asked == f"{first}\n\n{LATER}\nPlease confirm the valve type instead."
    assert _shown(first, "Dear all,\n\nThank you, noted.") == first
    assert _shown(first, first) == first
    assert _shown(first, "Please send the drawing.", inbound=[1, 0]) == first
    assert _shown("See the attached form.", first) == first


def test_what_a_later_mail_quotes_never_hides_or_repeats_a_question():
    first = "Question: Please confirm the pipe size of the long invented line.\n\n" + "\n\n".join(
        f"Please also confirm the size of the invented line number {n} between the tank and the pump house of area {n}." for n in range(4))
    quoted = "\n\nFrom: A Person\nSent: Monday\nTo: B\nSubject: Pipe\n\n" + first
    asked = _shown(first, "Please confirm the valve type." + quoted)
    assert asked.endswith(f"{LATER}\nPlease confirm the valve type.") and asked.count("area 3") == 1
    assert LATER not in _shown(first, "Thank you, noted." + quoted)


@pytest.mark.parametrize("line, asks", [("Kindly expedite your response.", False), ("Please provide your reply to TQ-0012 at the earliest.", False),
                                        ("Can you please advise the status?", False), ("Please send the drawing as soon as possible.", True), ("Can we follow API-610?", True),
                                        ("Please advise on the following:\n\n1. The drawing shows class 300, the data sheet class 600.", True)])  # fmt: skip
def test_a_reminder_is_no_question(line, asks):
    assert (LATER in _shown("Please confirm the pipe size.", line)) is asks


def test_a_mail_that_comes_while_the_job_waits_is_taken_in_whole(replied, monkeypatch):
    job = J.enqueue(replied, {"old"}, *VISIBLE, start_thread=False)
    told, waits = [], [True, False]

    def running():
        if waits[0]:  # the e-mail comes during the wait
            J._set(job, state="queued")
            assert J.enqueue(replied, {"old", "new"}, *VISIBLE, start_thread=False, follow_up=True) == job
        return waits.pop(0)

    monkeypatch.setattr(J, "_review_running", running)
    monkeypatch.setattr(J._stop, "wait", lambda _s: None)
    monkeypatch.setattr(J, "_prepare_and_draft", lambda _j, _q, caller, _p: told.append(caller))
    J.run_job(job)
    assert told[0]["allowed"] == ["new", "old"] and told[0]["follow_up"] is True


def test_a_repeated_import_prepares_only_for_a_new_mail(replied, store, monkeypatch):  # noqa: F811
    from app import gmail_worker

    class Scope:
        readable_with_attachments, user_id, is_admin, unrestricted = frozenset(), "u1", True, True

    monkeypatch.setattr(gmail_worker.access, "scope_for_user", lambda _u: Scope)
    gmail_worker.auto_prepare(replied, "u1", repeated=True)
    assert len(_jobs(replied)) == 1
    _come(2)
    gmail_worker.auto_prepare(replied, "u1", repeated=True)
    gmail_worker.auto_prepare(replied, "u1", repeated=True)
    assert len(_jobs(replied)) == 2
    with connect() as conn:
        conn.execute(f"DELETE FROM {J.TABLE} WHERE query_id=?", (replied,))
    gmail_worker.auto_prepare(replied, "u1", repeated=True)
    assert _jobs(replied) == []  # an old e-mail read again prepares nothing
    with connect() as conn:
        conn.execute("DELETE FROM query_drafts WHERE query_id=?", (replied,))
    gmail_worker.auto_prepare(replied, "u1", repeated=True)
    assert len(_jobs(replied)) == 1  # its first import broke off before it was prepared


def test_a_stopped_preparation_for_a_new_mail_is_done_once_more(replied, monkeypatch):
    monkeypatch.setattr(D, "recover", lambda: 0)
    job = J.enqueue(replied, set(), *VISIBLE, start_thread=False, follow_up=True)
    states = []
    for _ in range(2):
        J._set(job, state="running")
        _whole_start(monkeypatch)
        states.append(_jobs(replied)[-1]["state"])
    assert states == ["queued", "failed"]


@pytest.mark.parametrize("case", ["left", "changes", "mail", "waiting", "job", "wording"])
def test_a_finished_reply_left_in_drafting_waits_for_its_engineer_again(replied, monkeypatch, case):
    with connect() as conn:
        draft = conn.execute("SELECT id FROM query_drafts WHERE query_id=?", (replied,)).fetchone()[0]
        conn.execute("UPDATE query_drafts SET question='Which pipe?'")
        conn.execute("UPDATE technical_queries SET status='drafting', proposed_question='Which pipe?' WHERE id=?", (replied,))
        if case == "changes":
            conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,decision,created_at) VALUES ('d1',?,?,'request_changes','2026-12-01T09:00:00Z')", (replied, draft))
        if case == "waiting":
            conn.execute("UPDATE technical_queries SET draft_note=? WHERE id=?", (D.WAITING_NOTE, replied))
            from app import access

            monkeypatch.setattr(J, "admin_scope", lambda: access.scope_for_user("u1"))  # the start puts it on the line again, not written here
            monkeypatch.setattr(D, "enqueue", lambda *_a: None)
        if case == "wording":
            conn.execute("UPDATE technical_queries SET edited_question='Which valve?' WHERE id=?", (replied,))
    if case == "mail":
        _come(2)
        with connect() as conn:
            conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=?", (replied,))
    if case == "job":
        J.enqueue(replied, set(), *VISIBLE, start_thread=False)
    _whole_start(monkeypatch)
    with connect() as conn:
        status = conn.execute("SELECT status FROM technical_queries WHERE id=?", (replied,)).fetchone()[0]
    assert status == {"left": "awaiting_review", "changes": "changes_requested"}.get(case, "drafting")


def test_the_list_says_what_to_do_when_the_question_changed_after_the_reply(replied, monkeypatch):
    """Live, 28 Dec 2026: seven old queries stood in "drafting" beside a reply, no job running, and the list said "Finish the reply" although
    the page shows no reply for the new wording. No start moves them; a person is told what to do."""
    from app import technical_query_inbox

    with connect() as conn:
        conn.execute("UPDATE query_drafts SET question='Which pipe?'")
        conn.execute("UPDATE technical_queries SET status='drafting', proposed_question='Which pipe and which valve?', draft_note=?", (D.NOT_AUTOMATIC,))
        conn.execute(f"UPDATE {J.TABLE} SET state='done'")

    def step() -> str:
        rows = [r for r in tq.list_queries(user_id="u1", is_admin=True, unrestricted=True) if r["id"] == replied]
        with connect() as conn:
            return technical_query_inbox.describe(conn, rows)[replied]["next_action"]

    def put(**fields) -> None:
        with connect() as conn:
            for name, value in fields.items():
                conn.execute(f"UPDATE technical_queries SET {name}=?", (value,))

    _whole_start(monkeypatch)
    assert step() == technical_query_inbox.QUESTION_CHANGED
    assert tq.get(replied, "u1", True, True)["drafts"][-1]["for_earlier_wording"] is True  # the page says the same
    # a person who may not read the attached form is told the same: compared before the wording and the replies were hidden
    item = {**tq.get(replied, "u1", True, True), "proposed_question": None, "drafts": []}
    with connect() as conn:
        assert technical_query_inbox.describe(conn, [item])[replied]["next_action"] == technical_query_inbox.QUESTION_CHANGED
    put(draft_note=D.WAITING_NOTE)  # it stands on the app's line
    assert step() == technical_query_inbox.NEW_REPLY_COMES
    put(draft_note=None, status="changes_requested")
    job = J.enqueue(replied, set(), *VISIBLE, start_thread=False)  # its search is still to come
    assert step() == technical_query_inbox.NEW_REPLY_COMES
    J._set(job, state="done")
    put(status="awaiting_review")
    assert step() == technical_query_inbox.QUESTION_CHANGED and A.keeps_its_reply(tq.get(replied, "u1", True, True)) is None
    with connect() as conn:
        conn.execute("UPDATE query_drafts SET model=NULL")  # a person's own reply: the AI is refused, so it is not named as the way on
    assert step() == technical_query_inbox.OWN_REPLY_CHANGED and A.keeps_its_reply(tq.get(replied, "u1", True, True))
    put(status="drafting", proposed_question="Which pipe?")
    assert step() == "Finish the reply"


@pytest.mark.parametrize("search, queued", [("today", 0), ("older", 1)])
def test_a_reply_of_an_older_version_stays_with_its_engineer_over_whole_starts(replied, monkeypatch, search, queued):
    """Live, 28 Dec 2026: put back by one step of the start, and sent to "drafting" and searched again by the next one, at every start."""
    from app.technical_query_items import SEARCH_VERSION

    now = SEARCH_VERSION if search == "today" else SEARCH_VERSION - 1
    with connect() as conn:
        conn.execute("UPDATE query_drafts SET question='Which pipe?', prompt_version='system-draft-1'")
        conn.execute("UPDATE technical_queries SET status='drafting', owner_user_id='u1', proposed_question='Which pipe?', evidence_question='Which pipe?', "
                     "evidence_search_version=?, draft_note=?", (now, A.TOO_WEAK))  # fmt: skip
        conn.execute(f"UPDATE {J.TABLE} SET created_at='2026-12-01T09:00:00Z', question_rules=?", (J.QUESTION_RULES,))
    for _start in range(2):
        _whole_start(monkeypatch)
        assert len(_jobs(replied)) == 1 + queued  # a really new search still takes it, once
        with connect() as conn:
            if queued:  # the new search ran and again wrote no reply
                conn.execute(f"UPDATE {J.TABLE} SET state='done'")
                conn.execute("UPDATE technical_queries SET evidence_search_version=?", (SEARCH_VERSION,))
            else:
                assert conn.execute("SELECT status FROM technical_queries").fetchone()[0] == "awaiting_review"
    with connect() as conn:
        assert conn.execute("SELECT status FROM technical_queries").fetchone()[0] == "awaiting_review"


def test_a_mail_with_another_full_number_never_joins_the_thread(store):  # noqa: F811
    query = _come(1)
    other = tq.import_message({**_mail(2), "subject": f"{PRE}CFC-00912 Valve"}, "u1", False, True)[0]["id"]
    assert other != query
    assert tq.import_message({**_mail(3), "subject": "RE: the pipe"}, "u1", False, True)[0]["id"] == query  # no number: the thread says it


def test_an_engineers_words_never_cover_a_newer_reply_unseen(replied):
    seen = tq.get(replied, *VISIBLE)["drafts"][-1]["id"]
    with connect() as conn:
        conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=?", (replied,))
    tq.add_draft(replied, "Newer.", [], [], None, *VISIBLE, model="claude-invented")
    with pytest.raises(ValueError, match="newer reply"):
        tq.add_draft(replied, "Mine.", [], [], "u1", *VISIBLE, based_on=seen)
    item = tq.get(replied, *VISIBLE)
    assert [d["answer"] for d in item["drafts"]][-1] == "Newer."
    saved = tq.add_draft(replied, "Mine.", [], [], "u1", *VISIBLE, based_on=item["drafts"][-1]["id"])
    assert saved["drafts"][-1]["answer"] == "Mine."


def test_a_person_who_may_not_see_the_reply_can_still_write_one(replied, monkeypatch):
    from app import access
    from app.api import technical_queries as api

    with connect() as conn:
        conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=?", (replied,))
    monkeypatch.setattr(api, "_require_identity_to_write", lambda _s: None)
    monkeypatch.setattr(api, "_visible", lambda _s: VISIBLE)
    scope = access.AccessScope(user_id="u1", allowed_document_ids=frozenset(), unrestricted=True)
    body = api.DraftIn(answer="Mine.", based_on="")
    monkeypatch.setattr(api, "_safe_item", lambda item, _s: item)
    with pytest.raises(api.HTTPException):
        api.create_query_draft(replied, body, scope)
    monkeypatch.setattr(api, "_safe_item", lambda item, _s: {**item, "drafts": []})
    api.create_query_draft(replied, body, scope)
    assert tq.get(replied, *VISIBLE)["drafts"][-1]["answer"] == "Mine."


def _row(state: str, events=()) -> dict:
    return {"id": "q1", "drafts": [{"id": "d1", "citations_json": json.dumps([{"evidence_id": "e1", "label": "S1"}])}],
            "evidence": [{"id": "e1", "supersession_state": state}, {"id": "e2", "supersession_state": "superseded"}], "events": list(events)}  # fmt: skip


def test_an_approved_reply_whose_paper_was_replaced_waits_for_a_person(monkeypatch):
    assert H.why(_row("current")) is None  # a replaced paper the reply does not cite holds nothing
    assert "replaced by a newer one" in H.email_hold(_row("superseded"))
    kept = []
    monkeypatch.setattr(tq, "_event", lambda _c, _q, event, _u, detail: kept.append({"event": event, "detail": detail}))
    H.put(None, _row("superseded"), None, "u1")
    event = kept[0]
    assert H.why(_row("superseded", [event])) is None
    assert H.why({**_row("superseded", [event]), "drafts": [{"id": "d2", "citations_json": '[{"evidence_id": "e1"}]'}]}) is not None
    put = {"event": H.HELD_EVENT, "detail": "draft=d1; look at the size"}
    assert H.why(_row("superseded", [put])) == "look at the size"  # a person's own words first
    H.put(None, _row("superseded", [put]), None, "u1")  # E11: what was shown is settled, and the replaced paper then asks by itself
    assert "replaced by a newer one" in H.why(_row("superseded", [put, kept[-1]]))
    H.put(None, _row("superseded", [put, kept[-1]]), None, "u1")
    assert H.why(_row("superseded", [put, *kept[1:]])) is None


@pytest.mark.parametrize(("first", "second", "one"), [
    ('"Person, Ann" <ann@vendor.example>', "Ann Person <Ann@Vendor.example>", True), ("ann@vendor.example", "A. Person <ann@vendor.example>", True),
    ("Ann Person <ann@vendor.example>", "Ann Person <ann@other.example>", False), ("Ann Person", "Bob Person", False),
])  # fmt: skip
def test_the_address_and_not_the_name_beside_it_says_who_corrects_a_query(store, first, second, one):  # noqa: F811  (E10)
    ids = [tq.import_message({"provider": "gmail", "mailbox_id": "box", "provider_message_id": n, "provider_thread_id": "t9", "from_address": sender,
                              "subject": "Invented line flange", "body": f"{n}: which rating?"}, *VISIBLE)[0]["id"] for n, sender in (("a", first), ("b", second))]  # fmt: skip
    assert (ids[0] == ids[1]) is one


IDLE = ["Thank you, noted.", "Well received, thank you.\n\nBest regards,\nA Person\n\nThis e-mail is confidential and intended only for the addressee.\nPlease notify the sender and delete it.",
        "Reminder\n\nYour early reply to our TQ is highly appreciated.", "Please provide your response to CFC-00911 at the earliest.", "Kindly expedite your response.", "Dear Sir,\n\nGentle reminder, we are still awaiting your reply to CFC-00911.\n\nBest regards,\nA Person\nVendor Works Ltd",
        "Can you please advise the status?", "Dear Mr Person,\nThanks and regards\n\nA Person\nLead Engineer\nTel: +00 123 456 789\na@vendor.example", "Thank you.\n\nOn Mon, 1 Dec 2026 at 08:00, A Person wrote:\n> Which pipe?",
        "Noted, thank you.\n\nFrom: A Person\nSent: Monday\nTo: B\nSubject: Pipe\n\nWhich pipe?"]  # fmt: skip
NEW = ["Correction: the lid is 80 mm, not 50 mm.", "We withdraw item 2.", "Thank you, noted. We use the 6 inch pipe.", "Please do not reply.", "Is it the same?", "\u0627\u0644\u063a\u0637\u0627\u0621 \u0664\u0660",
       "Dear Sir,\n\nThank you.\nThe lid is 80 mm, not 50 mm.", "Thank you.\nWe withdraw item 2.", "Good morning, we do not accept the 6 inch pipe", "Which",
       "Reminder.\n\nhttps://files.example/rev-b.pdf", "Noted.\n\nLid 80 mm; bolt M20; gasket graphite", "OK, we can do the same", "OK, thank you.", "Kindly await our further update on this query.", "Please await our further clarification.",
       "Further clarifications to follow.", "Kindly delay your response to this query.", "Thank you for your response. We request further clarification.", "Which pipe?\n\nThank you.",
       "Thank you.\n\nOn Mon, 1 Dec 2026 at 08:00, A Person wrote:\n> Which valve?", "Regards,\nThe lid is green", "Regards,\n80 mm", "Thank you.\nBest regards,\nAli Person\nP.S. Please delete the drain valve from the scope.", "From: us\nlid 80", "On Mon, 1 Dec 2026 at 08:00, A Person wrote:\n> Which pipe?\n\nWhich pipe?",
       "Noted, thank you.\nDate: 5 January 2027\n\nOn Mon, 1 Dec 2026 at 08:00, A Person wrote:\n> Which pipe?", "Please look at CFC-0015 for our response.",
       "We follow the response to CFC-00031.", "REGARDS,\nA PERSON\nP.S. LID IS GREEN", "Regards,\n\u0627\u0644\u063a\u0637\u0627\u0621",
       "Noted.\n\nFrom: A Person\nSent: Monday\nTo: B\nSubject: Pipe\n\nWhich pipe? The 6 inch.", "Thank you.\nDate: 5 January 2027",
       "Is this \u00fcber?", "Reminder.\n\nThe pump has changed.", ""]  # fmt: skip


@pytest.mark.parametrize("status", ["awaiting_review", "approved"])
@pytest.mark.parametrize("body, new", [*((x, False) for x in IDLE), *((x, True) for x in NEW)])
def test_a_thank_you_or_a_reminder_starts_no_new_reply_over_a_whole_start(replied, monkeypatch, body, new, status):
    """Independent check of 28 Dec 2026: "Thank you, noted" had a whole new reply written each time."""
    with connect() as conn:
        if "regards" in body and not new:  # the sender's first mail stood over the same signature and notice
            conn.execute("UPDATE query_messages SET body=?", ("Which pipe?\n\nBest regards" + body.partition("regards")[2],))
        draft = conn.execute("UPDATE query_drafts SET question='Which pipe?' RETURNING id").fetchone()[0]
        conn.execute("UPDATE technical_queries SET status=?, proposed_question='Which pipe?'", (status,))
        if status == "approved":
            conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,decision,created_at) VALUES ('d1',?,?,'approve','2026-12-01T09:00:00Z')", (replied, draft))
    assert tq.import_message({**_mail(2, body), "subject": f"Reminder 2: RE: {PRE}CFC-00911 Pipe"}, "u1", False, True)[0]["id"] == replied
    _auto_prepare(replied, monkeypatch)
    _whole_start(monkeypatch)
    item = tq.get(replied, *VISIBLE)
    assert (len(_jobs(replied)) == 2) is new and (item["status"] == status) is not new
    assert [d["decision"] for d in item["decisions"]] == (["approve"] if status == "approved" else [])
    assert len(item["messages"]) == 2  # the mail itself is there to read


def test_a_file_a_new_subject_or_a_reply_that_went_out_is_always_looked_at(replied):
    file = {"filename": "a.pdf", "media_type": "application/pdf", "size_bytes": 9}
    with connect() as conn:
        for n, extra, idle in ((2, {"attachments": [file]}, False), (3, {"subject": f"{PRE}CFC-00911 Pipe: lid 80 mm"}, False),
                               (4, {"attachments": [{**file, "media_type": "image/png", "inline_picture": True}]}, True),
                               (5, {"attachments": [{**file, "size_bytes": 90_000, "inline_picture": True}]}, False)):  # fmt: skip
            tq.import_message({**_mail(n, "Thank you, noted."), **extra}, "u1", False, True)
            assert F.adds_nothing(conn, conn.execute("SELECT id FROM query_messages ORDER BY rowid DESC LIMIT 1").fetchone()[0]) is idle, n
        conn.execute("UPDATE technical_queries SET status='sent'")
    _come(6, "Kindly expedite.")
    assert tq.get(replied, *VISIBLE)["status"] == "triage"


def test_a_new_mail_behind_another_persons_waiting_preparation_gets_its_own(replied, monkeypatch):
    other = J.enqueue(replied, {"theirs"}, "u2", False, False, start_thread=False)
    _at(J.TABLE, replied, "2026-12-01T09:00:00Z")
    _come(2, "Which valve?")
    _auto_prepare(replied, monkeypatch)
    _auto_prepare(replied, monkeypatch)
    jobs = _jobs(replied)
    assert len(jobs) == 3 and jobs[1]["id"] == other and jobs[1]["caller"]["allowed"] == ["theirs"] and not jobs[1]["caller"].get("follow_up")
    assert jobs[2]["caller"]["user_id"] == "u1" and jobs[2]["caller"]["follow_up"] is True
    assert J.enqueue(replied, {"new"}, *VISIBLE, start_thread=False, follow_up=True) == jobs[2]["id"]  # a third e-mail joins it


def test_the_writer_is_told_that_the_newest_mail_counts(replied):
    from app import technical_query_material as M

    with connect() as conn:
        assert M.NEWEST_COUNTS not in M.material(conn, replied, set())[0]
    _come(2, "Correction: the lid is 80 mm, not 50 mm.")
    with connect() as conn:
        given = M.material(conn, replied, set())[0]
    assert M.NEWEST_COUNTS in given and "80 mm, not 50 mm" in given


def test_a_thank_you_during_the_writing_leaves_no_warning(replied):
    read = tq.get(replied, *VISIBLE)
    for n, body, warned in ((2, "Thank you, noted.", False), (3, "The lid is 80 mm.", True)):
        _come(n, body)
        with connect() as conn:
            assert (F.KEPT in F.with_note(conn, read, [])) is warned


@pytest.mark.parametrize("below, idle", [("", True), ("On Mon, 1 Dec 2026, Vendor wrote:<br>The pipe is 8 inch.", False), ("<table><tr><td>Pipe</td><td>8 inch</td></tr></table>", False),
                                         ("Please delete the drain valve from the scope.", False), ("Galvanised pipe is prohibited.", False), ("Von: A<br>Gesendet: Montag<br>Betreff: Pipe<br>Take the bigger pipe.", False)])  # fmt: skip
def test_what_stands_below_the_legal_notice_of_an_html_mail_is_read(below, idle):
    from app.gmail_client import visible
    from app.technical_query_mail import adds_nothing

    body = visible("<div>Thank you.</div><div>Best regards,</div><div>Ali Person</div><div>This e-mail is confidential and intended only for the addressee.</div>"
                   f"<div>Please notify the sender and delete it.</div><div>{below}</div>")  # fmt: skip
    first = "Which pipe?\nBest regards,\nAli Person\nThis e-mail is confidential and intended only for the addressee.\nPlease notify the sender and delete it."
    assert "\n\n" not in body and adds_nothing("RE: Pipe", body, [("Pipe", first)]) is idle


@pytest.mark.parametrize("below, idle", [
    ("Ali Person\nLead Engineer\n+00 123 456 789", True), ("Ali Person\nUse Steel Grade C", False), ("Use Steel Grade C", False), ("Ali Person\n1200 - 1500", False),
    ("Ali Person\nThis message is confidential.\nThe sender withdraws the second question in this message.", False), ("Ali Person\nYes", False),
    ("Ali Person\nOption 2: steel, 10 mm", False), ("Ali Person\nGrade 316 is acceptable.", False), ("Ali Person\nTemperature is +5 C", False),
    ("Ali Person\nBest regards,\nHold Item Two", False), ("> Grade 316 is acceptable?\nLead Engineer", False),
])  # fmt: skip
def test_under_a_sign_off_only_what_stood_under_one_before_is_passed_over(below, idle):
    """Second independent check of 28 Dec 2026: "Use Steel Grade C" was taken for a name, a withdrawal for the legal notice."""
    from app.technical_query_mail import adds_nothing

    first = ("Option 2: steel, 10 mm\nGrade 316 is acceptable?\nTemperature is -5 C\nYes\n\nRegards,\nAli Person\nLead Engineer\n+00 123 456 789\n"
             "This message is confidential.")  # fmt: skip
    later = f"Noted, thank you.\n\nRegards,\n{below}"
    assert adds_nothing("RE: Pipe", later, [("Pipe", first)]) is idle
    # a second mail that quotes the first below its own sign-off makes none of its questions a signature
    for head in ("From: A\nSent: Monday\nTo: B\nSubject: Pipe\n\n", "-----Original Message-----\n", "On Mon, 1 Dec 2026, A wrote:\n", "Von: A\nGesendet: Montag\n"):
        assert adds_nothing("RE: Pipe", later, [("Pipe", first), ("RE: Pipe", f"Please expedite.\n\nRegards,\nAli Person\n\n{head}{first}")]) is idle
