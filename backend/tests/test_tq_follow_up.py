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


def _come(n: int, body: str = "Which pipe?") -> str:
    return tq.import_message(_mail(n, body), "u1", False, True)[0]["id"]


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
