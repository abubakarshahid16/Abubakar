"""The owner's live CFC of 16 Dec 2026, round 2 of #2294 (invented text only; no model, no network):

  * headings, the subject line, an address heading and the proposed-position markers are the reply's structure, never labelled "no
    source given"; a heading that states a figure is still checked; a marker never stays in the reply;
  * CLAUDE ONLY (owner, 16 Dec 2026): while the Claude app lane is on, the AI on this computer never writes a reply; a new query's first
    reply waits on the app's line (said on the query, worded "not connected" while the app is away) and is written when the app can
    take it; an existing query is never re-drafted in bulk; a person's press while the app is away waits too; a saved reply ends the wait.
"""

from __future__ import annotations

import time

import pytest
from fastapi import HTTPException

from app import answer as A
from app import claude_host, db
from app import technical_query_app_draft as app_draft
from app import technical_query_auto as auto
from app import technical_query_jobs as jobs
from app.api import technical_queries as api
from app.technical_query_position import split_proposed

from .test_technical_queries import envelope, temp_storage  # noqa: F401 - the fixture is used by name

NS = A.QUERY_NO_SOURCE_LABEL
P = [{"text": "The invented room shall have a free height of 4.5 m.", "document_id": "d1"}]


def _check(text: str) -> str:
    clean, _v, _c, _r = A.verify_claims(text, P, question="TQ-90012", dropped=[], label_failed=True)
    return clean


# ------------------------------------------------------------------ structure is not a claim


@pytest.mark.parametrize("line", [
    "**Company evaluation**",
    "**Resolution / instruction**",
    "**Basis**",
    "**2. Room height**",
    "**Reference to sub-clause 4.2.1**",
    "**Clause 7.1**",
    "**Item 2**",
    "**Subject:** invented room height",
    "Re: invented plant room",
    "[[PROPOSED POSITION]]",
    "[[END PROPOSED POSITION]]",
])
def test_a_structure_line_carries_no_label(line):
    assert NS not in _check(line) and A.QUERY_UNCONFIRMED not in _check(line)
    assert _check(line).strip() == line


@pytest.mark.parametrize("line", [
    "**3. Set pressure 16 barg is used**",
    "**Not accepted**",  # a bare decision is a position, never structure
    "**Subject:** CFC-90012 invented room height 4.2 m",
    "Re: invented room. The free height is 3.0 m and the contractor shall comply.",
    "To: the contractor shall use 25 mm wall thickness.",
    "**Clause 7.1 requires 300 mm clearance**",
    "**Section 5: minimum clearance 300 mm**",
    "**Item 2 - wall 25 mm**",
])
def test_a_line_that_states_a_figure_or_a_claim_is_still_checked(line):
    assert NS in _check(line)
    assert A.structure_line(line) is False


def test_the_markers_are_split_out_after_the_check_so_none_stays_in_the_reply():
    reply = ("**Company evaluation**\nThe invented room is ZQ-17.\n[[PROPOSED POSITION]]\nCOMPANY does not accept extra cost.\n"
             "[[END PROPOSED POSITION]]\n**Basis**")
    kept, proposed = split_proposed(_check(reply))
    assert "[[" not in kept and proposed and "extra cost" in proposed


def test_the_structure_patterns_read_once_on_a_long_run_of_spaces():
    started = time.perf_counter()
    for text in (" " * 50_000 + "x", "**" + " " * 50_000 + "x", "[[" + " " * 50_000):
        A.structure_line(text)
        A._segments(text)
    assert time.perf_counter() - started < 1.0


# ------------------------------------------------------------------ Claude only


def _lane(monkeypatch, *, on: bool, state: str = "ready"):
    monkeypatch.setattr(claude_host, "lane_on", lambda _f: on)
    monkeypatch.setattr(claude_host, "state", lambda _f, root=None: state if on else "switched_off")
    monkeypatch.setattr(claude_host, "ready", lambda _f, root=None: (on and state == "ready", None if on and state == "ready" else "away"))


def _query(created_at: str | None = None) -> str:
    from app.technical_queries import import_message

    item, _ = import_message({**envelope(f"co-{time.time_ns()}"), "subject": "CFC-90012 invented room height",
                              "question": "Please confirm the invented room height."}, "u1", False, False)  # fmt: skip
    if created_at:
        with db.connect() as conn:
            conn.execute("UPDATE technical_queries SET created_at=? WHERE id=?", (created_at, item["id"]))
    return item["id"]


CALLER = {"allowed": [], "user_id": "u1", "is_admin": False, "unrestricted": True}


def test_a_new_query_waits_for_the_app_and_the_local_ai_never_writes_it(monkeypatch, temp_storage):  # noqa: F811
    _lane(monkeypatch, on=True, state="not_connected")
    queued: list = []
    monkeypatch.setattr(app_draft, "enqueue", lambda qid, caller: (queued.append(qid), app_draft._note(qid, app_draft.WAITING_NOTE)))
    monkeypatch.setattr(auto, "write_draft", lambda *a, **k: pytest.fail("the local AI must not write a reply while the lane is on"))
    qid = _query()
    assert app_draft.after_preparation(qid, CALLER) is True and queued == [qid]
    with db.connect() as conn:
        note = conn.execute("SELECT draft_note FROM technical_queries WHERE id=?", (qid,)).fetchone()[0]
    assert note == app_draft.WAITING_NOTE
    assert auto._waiting_words(note) == "Waiting for the Claude app: it is not connected. The reply will be written when it reconnects."


def test_an_existing_query_is_never_redrafted_in_bulk(monkeypatch, temp_storage):  # noqa: F811
    _lane(monkeypatch, on=True)
    monkeypatch.setattr(app_draft, "enqueue", lambda *_a: pytest.fail("an existing query is never queued by itself"))
    qid = _query(created_at="2026-01-01T00:00:00Z")
    assert app_draft.after_preparation(qid, CALLER) is True
    with db.connect() as conn:
        assert conn.execute("SELECT draft_note FROM technical_queries WHERE id=?", (qid,)).fetchone()[0] == app_draft.NOT_AUTOMATIC


def test_with_the_lane_off_the_local_ai_writes_as_before_the_way_back(monkeypatch, temp_storage):  # noqa: F811
    _lane(monkeypatch, on=False)
    assert app_draft.after_preparation(_query(), CALLER) is False


def test_the_line_waits_while_the_app_is_away_and_writes_when_it_is_back(monkeypatch, temp_storage):  # noqa: F811
    qid = _query()
    asked: list = []

    def fake_generate(query_id, scope, body):
        asked.append((query_id, body.engine, app_draft.on_line()))
        with db.connect() as conn:
            conn.execute("INSERT INTO query_drafts(id,query_id,version,answer,created_at) VALUES ('dz',?,1,'Invented reply.','2026-12-16')",
                         (query_id,))  # fmt: skip

    monkeypatch.setattr(api, "generate_query_draft", fake_generate)
    _lane(monkeypatch, on=True, state="not_connected")
    assert app_draft.write(qid, CALLER) == "wait" and asked == []
    _lane(monkeypatch, on=True, state="busy")
    assert app_draft.write(qid, CALLER) == "wait" and asked == []  # never in front of a review step
    _lane(monkeypatch, on=True, state="ready")
    app_draft._note(qid, app_draft.WAITING_NOTE)
    assert app_draft.write(qid, CALLER) == "claude" and asked == [(qid, "claude", True)]
    with db.connect() as conn:
        assert conn.execute("SELECT draft_note FROM technical_queries WHERE id=?", (qid,)).fetchone()[0] is None


def test_a_refusal_by_the_app_is_said_and_no_local_reply_is_written(monkeypatch, temp_storage):  # noqa: F811
    qid = _query()
    _lane(monkeypatch, on=True)

    def refuse(*_a):
        raise HTTPException(status_code=409, detail="no usable sources")

    monkeypatch.setattr(api, "generate_query_draft", refuse)
    monkeypatch.setattr(auto, "write_draft", lambda *a, **k: pytest.fail("never the local AI"))
    assert app_draft.write(qid, CALLER) == "not_written"
    with db.connect() as conn:
        note = conn.execute("SELECT draft_note FROM technical_queries WHERE id=?", (qid,)).fetchone()[0]
    assert note.startswith(app_draft.NOT_WRITTEN) and "no usable sources" in note


def test_the_route_refuses_the_local_ai_and_queues_a_press_while_the_app_is_away(monkeypatch, temp_storage):  # noqa: F811
    from app import access

    qid = _query()
    scope = access.AccessScope(user_id="u1", allowed_document_ids=frozenset(), unrestricted=True)
    _lane(monkeypatch, on=True, state="not_connected")
    with pytest.raises(HTTPException) as refused:
        api.generate_query_draft(qid, scope, api.GenerateDraftIn(engine="local"))
    assert refused.value.status_code == 409
    queued: list = []
    monkeypatch.setattr(app_draft, "enqueue", lambda q, caller: (queued.append(q), app_draft._note(q, app_draft.WAITING_NOTE)))
    item = api.generate_query_draft(qid, scope, api.GenerateDraftIn(engine="claude"))
    assert queued == [qid] and item["ready"]["draft"] == "waiting_app"
    engines = api._draft_engines()
    assert engines["claude_only"] is True and engines["local"]["available"] is False and engines["claude"]["connected"] is False


def test_a_saved_reply_ends_the_wait(monkeypatch, temp_storage):  # noqa: F811
    qid = _query()
    app_draft._pending[qid] = CALLER
    app_draft._note(qid, app_draft.WAITING_NOTE)
    assert app_draft.written(qid) is True and qid not in app_draft.waiting()
    with db.connect() as conn:
        assert conn.execute("SELECT draft_note FROM technical_queries WHERE id=?", (qid,)).fetchone()[0] is None


def test_a_restart_queues_the_waiting_replies_again(monkeypatch, temp_storage):  # noqa: F811
    from app import access

    qid = _query()
    app_draft._note(qid, app_draft.WAITING_NOTE)
    _lane(monkeypatch, on=True, state="not_connected")
    monkeypatch.setattr(jobs, "admin_scope", lambda: access.AccessScope(user_id="u1", allowed_document_ids=frozenset(), unrestricted=True))
    queued: list = []
    monkeypatch.setattr(app_draft, "enqueue", lambda q, caller: queued.append((q, caller["user_id"])))
    assert app_draft.recover() == 1 and queued == [(qid, "u1")]


def test_the_app_dropping_after_the_first_check_queues_the_reply_never_the_api(monkeypatch, temp_storage):  # noqa: F811
    from app import access, chat_model
    from app import reasoning_provider as rp

    qid = _query()
    scope = access.AccessScope(user_id="u1", allowed_document_ids=frozenset(), unrestricted=True)
    _lane(monkeypatch, on=True, state="ready")
    monkeypatch.setattr(claude_host, "ready", lambda _f, root=None: (False, "away"))  # it dropped between the two checks
    queued: list = []
    monkeypatch.setattr(app_draft, "enqueue", lambda q, caller: (queued.append(q), app_draft._note(q, app_draft.WAITING_NOTE)))
    monkeypatch.setattr(rp, "ClaudeProvider", lambda *a, **k: pytest.fail("the paid API is never taken under Claude only"))
    item = api.generate_query_draft(qid, scope, api.GenerateDraftIn(engine="claude"))
    assert queued == [qid] and item["ready"]["draft"] == "waiting_app"
    # the line's own request is refused so the line waits, never queued again from inside itself
    token = app_draft._ON_LINE.set(True)
    try:
        with pytest.raises(HTTPException) as refused:
            api.generate_query_draft(qid, scope, api.GenerateDraftIn(engine="claude"))
    finally:
        app_draft._ON_LINE.reset(token)
    assert refused.value.status_code == 503 and queued == [qid]
    # the draft's provider under Claude only is the app's, also when it is away (it refuses at once), never the API
    from app.config import settings

    monkeypatch.setattr(settings, "technical_query_draft_engine", "claude", raising=False)
    assert isinstance(chat_model.provider(chat_model.TQ_DRAFT), claude_host.HostProvider)


# ------------------------------------------------------------------ which model wrote each reply, from its own record (model_words)


def test_every_draft_carries_the_model_from_its_own_record_in_the_review_wording(temp_storage):  # noqa: F811
    from app.technical_queries import get

    qid = _query()
    with db.connect() as conn:
        conn.execute("INSERT INTO query_drafts(id,query_id,version,answer,model,created_at) VALUES "
                     "('old',?,1,'Invented older reply.','claude (through MCP)','2026-12-01'),"
                     "('new',?,2,'Invented reply.','claude (through MCP) claude-invented-9','2026-12-16')", (qid, qid))  # fmt: skip
    drafts = {d["id"]: d["written_by"] for d in get(qid, "u1", True, True)["drafts"]}
    assert drafts["new"] == "Written by Claude (claude-invented-9) through the Claude app."
    assert drafts["old"] == "Written by Claude (model not recorded) through the Claude app."


# ------------------------------------------------------------------ the app's reply as named fields (#2294 review B)

APP_FIELDS = (
    '{"evaluation": ["COMPANY does not accept the invented reduced height [S1].", '
    '"Numbers compared: 4.5 m (invented required height) against 4.2 m (invented proposed height); difference 0.3 m."], '
    '"resolution": ["The contractor shall revise the invented layout."], "next_step": "submit the revised invented drawing.", '
    '"basis": ["Invented specification, clause 7.1 [S1]."], '
    '"position": {"proposal": "Not accepted at any cost to COMPANY.", "basis": "engineering judgement"}, '
    # #2306: the app states each item's stance (a reply without one has its items held for the engineer)
    '"stances": [{"paragraph": 1, "stance": "not_accepted", "sources": [1]}]}'
)
CHATTER = ("I have drafted the reply below.", "Let me know if you want changes.")


def test_an_app_style_answer_gives_only_its_fields_never_the_words_around_them():
    from app import technical_query_reply_format as fmt

    text = f"{CHATTER[0]}\n\n```json\n{APP_FIELDS}\n```\n\n{CHATTER[1]}"
    reply = fmt.assemble(text)
    assert not any(c in reply for c in CHATTER)
    assert reply.startswith("**Company evaluation**\nCOMPANY does not accept the invented reduced height [S1].")
    # COMPANY's position is IN the reply, under the resolution, and what it rests on joins the basis (owner, 16 Dec 2026: the
    # position appeared only beside the reply as a proposal)
    assert ("**Resolution / instruction**\n- The contractor shall revise the invented layout.\nNot accepted at any cost to COMPANY.\n"
            "Next step: submit") in reply
    assert "**Basis**\n- Invented specification, clause 7.1 [S1].\n- engineering judgement" in reply
    shown, proposed = split_proposed(reply)  # no marker lines: nothing leaves the reply
    assert proposed is None and "Not accepted at any cost" in shown and "[[" not in shown
    assert NS not in _check("**Company evaluation**") and NS not in _check("**Basis**")


@pytest.mark.parametrize("text", [
    "COMPANY does not accept the invented reduced height. Let me know if you want changes.",  # plain words, no object
    "Here it is:\n```json\n{\"text\": \"COMPANY does not accept it.\"}\n```",  # an object without the reply's fields
    '```json\n{"evaluation": [], "resolution": [], "basis": []}\n```',  # the fields, all empty
])
def test_an_answer_without_the_reply_fields_is_a_format_failure_never_the_evidence(text):
    from app import technical_query_reply_format as fmt

    with pytest.raises(fmt.Unreadable):
        fmt.assemble(text)
    assert "evidence" not in fmt.WORDS and "press again" in fmt.WORDS


def test_the_app_lane_asks_for_the_fields_and_the_draft_holds_only_them(monkeypatch):
    from app import chat_model
    from app import technical_query_reply_format as fmt

    app = claude_host.HostProvider.__new__(claude_host.HostProvider)
    monkeypatch.setattr(chat_model, "provider", lambda preference=None: app)
    asked: dict = {}

    def fake_generate(system, prompt, **kw):
        for name, value in {**kw, "system": system}.items():
            asked.setdefault(name, value)  # the first request: a second one, the reply's second look, has rules of its own
        return {"response": f"{CHATTER[0]}\n```json\n{APP_FIELDS}\n```\n{CHATTER[1]}", "model": "claude (through MCP) invented-9"}

    monkeypatch.setattr(chat_model, "generate", fake_generate)
    with A.query_reply():
        raw = A._call_model("invented prompt")
    assert asked["json_schema"] is fmt.SCHEMA and asked["engine"] is app and fmt.INSTRUCTION in asked["system"]
    assert raw["response"].startswith("**Company evaluation**") and not any(c in raw["response"] for c in CHATTER)
    # plain words: a format failure, raised for the caller to say
    monkeypatch.setattr(chat_model, "generate", lambda system, prompt, **kw: {"response": "I have drafted it. COMPANY accepts."})
    with A.query_reply(), pytest.raises(fmt.Unreadable):
        A._call_model("invented prompt")
    # outside a query reply, or on another engine, nothing changes
    asked.clear()
    monkeypatch.setattr(chat_model, "generate", fake_generate)
    A._call_model("invented prompt")
    assert asked.get("json_schema") is None and fmt.INSTRUCTION not in asked["system"]


def test_the_api_and_local_engines_are_never_sent_the_schema():
    from app import chat_model

    assert chat_model._is_app(object()) is False


@pytest.mark.parametrize("label", [
    "",  # an uncited line, or one whose label a cited part took away: code still says nothing about the figures
    A.QUERY_NO_SOURCE_LABEL, A.QUERY_UNCONFIRMED, A.QUERY_QUOTE_LABEL, auto.QUOTE_LABEL, auto.SOURCE_LABEL,
])
@pytest.mark.parametrize("difference, own", [("0.3 m", "(difference worked out by code)"),
                                              ("0.5 m", "(difference does not match: code gets 0.3 m - to be checked)")])
def test_code_adds_only_its_arithmetic_and_never_touches_a_label_or_claims_the_figures(label, difference, own):
    """Code checks the subtraction, never where the figures come from (#2294 review A): every label on the line stays, with its hold."""
    from app import technical_query_numbers as numbers

    line = f"Numbers compared: 4.5 m (invented required) against 4.2 m (invented proposed); difference {difference}" + (
        f" {label}." if label else ".")
    checked = numbers.check(line)[0]
    assert checked == f"{line} {own}"  # the line as it was, every label kept, code's part appended
    assert numbers.check(checked)[0] == checked  # labelled afresh: nothing lost, nothing doubled
    assert "confirmed in the sources" not in checked.replace(A.QUERY_UNCONFIRMED, "")
    if label:
        assert auto._TO_BE_CHECKED.search(checked.replace(own, ""))  # the sentence check's hold stays


def test_the_numbers_line_after_the_sentence_check_keeps_its_label():
    from app import technical_query_numbers as numbers

    line = "Numbers compared: 4.5 m (invented required) against 4.2 m (invented proposed); difference 0.3 m."
    checked = numbers.check(_check(line))[0]
    assert NS in checked and checked.endswith(numbers.CHECKED)


def test_the_checks_marks_are_a_team_note_never_the_contractor_letter(tmp_path, temp_storage):  # noqa: F811
    import json
    from zipfile import ZipFile

    from app import technical_query_docx

    marks = ["Source check not run: no AI answered.", "What failed, as the AI wrote it: invented."]
    draft = {"id": "d1", "version": 1, "answer": "Invented reply.", "citations_json": "[]", "assumptions_json": "[]",
             "unresolved_json": json.dumps(marks), "model": "claude (through MCP) invented-9"}  # fmt: skip
    query = {"id": "q1", "subject": "CFC-90012 Invented", "status": "awaiting_review", "drafts": [draft], "evidence": []}

    def text(path):
        with ZipFile(path) as z:
            return z.read("word/document.xml").decode()

    team = text(technical_query_docx.render(query, tmp_path / "team.docx"))
    assert technical_query_docx.TEAM_POINTS in team and "Unresolved points" not in team and "Source check not run" in team
    letter = text(technical_query_docx.render({**query, "status": "approved"}, tmp_path / "letter.docx"))
    assert not any(m.split(":")[0] in letter for m in marks) and technical_query_docx.TEAM_POINTS not in letter


def test_first_replies_are_written_side_by_side_and_one_query_never_twice_at_once(monkeypatch):
    """17 new queries waited for one another (22 Dec 2026): the line now writes as many at once as a redraft run, never one query twice."""
    import threading
    import time

    from app import technical_query_redraft as redraft

    most = 1  # right after a start the app may still say one session
    now, seen, peak, lock, release = [], [], [], threading.Lock(), threading.Event()

    def write(qid, caller):
        with lock:
            assert qid not in now, "one query written twice at once"
            now.append(qid)
            peak.append(len(now))
        release.wait(5)
        with lock:
            now.remove(qid)
            seen.append((qid, caller["n"]))
        return "claude"

    monkeypatch.setattr(app_draft, "write", write)
    monkeypatch.setattr(app_draft, "_note", lambda *a: None)
    monkeypatch.setattr(app_draft, "RETRY_SECONDS", 0.02)
    monkeypatch.setattr(redraft, "at_once", lambda: most)
    monkeypatch.setattr(app_draft, "_pending", {})
    monkeypatch.setattr(app_draft, "_writing", set())
    monkeypatch.setattr(app_draft, "_threads", [])
    for n in range(7):
        app_draft.enqueue(f"q{n}", {"n": 1})
    time.sleep(0.1)
    assert len(now) == 1
    most = 3  # now it says its real number: the replies already waiting are written side by side
    until = time.monotonic() + 5
    while len(now) < most and time.monotonic() < until:
        time.sleep(0.01)
    app_draft.enqueue(now[0], {"n": 2})  # asked again while it is being written: it waits for that reply to end
    time.sleep(0.1)
    assert len(now) == most and len(app_draft._threads) <= redraft.AT_ONCE
    release.set()
    while len(seen) < 8 and time.monotonic() < until:
        time.sleep(0.01)
    assert sorted(q for q, n in seen if n == 1) == [f"q{n}" for n in range(7)] and [n for _q, n in seen].count(2) == 1
    assert max(peak) == most and not app_draft.waiting()


def test_a_press_on_the_page_goes_on_the_line_and_is_answered_at_once(monkeypatch):
    """Six presses answered only at their reply's end held every connection the browser has for the app (23 Dec 2026)."""
    from app import claude_host
    from app.api import technical_queries as api

    queued = []
    monkeypatch.setattr(claude_host, "lane_on", lambda *_a: True)
    monkeypatch.setattr(claude_host, "state", lambda *_a: "ready")
    monkeypatch.setattr(app_draft, "enqueue", lambda qid, caller: queued.append(qid))
    monkeypatch.setattr(app_draft, "caller_of", lambda scope: {})
    monkeypatch.setattr(api, "_require_identity_to_write", lambda scope: None)
    monkeypatch.setattr(api, "_visible", lambda scope: ())
    monkeypatch.setattr(api, "_safe_item", lambda item, scope: item)
    monkeypatch.setattr(api.technical_queries, "get", lambda qid, *_a: {"id": qid} if qid == "q1" else None)
    body = api.GenerateDraftIn(engine="claude", in_line=True)
    assert api.generate_query_draft("q1", object(), body) == {"id": "q1"} and queued == ["q1"]
    with pytest.raises(api.HTTPException):
        api.generate_query_draft("nobody", object(), body)
    assert queued == ["q1"]
