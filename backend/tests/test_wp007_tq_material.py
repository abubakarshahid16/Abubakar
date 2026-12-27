"""A technical query's own e-mail and attachments go to its Claude draft as CONTEXT, through the connected Claude app only (owner, 1
Dec 2026, WORK PACKAGE 007 AUTHORIZATION, purpose 2). Never on the Claude API; never another query's attachment; never one the caller
may not read; the register still blocked; every file in the consent record first. Invented values; no model, no network."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app import (
    answer,
    chat_model,
    claude_app_lane,
    claude_approved,
    claude_host,
    claude_spend,
    db,
    technical_query_material,
)
from app import reasoning_provider as rp
from app import technical_queries as tq
from app import technical_query_claude as C
from app.access import AccessScope
from app.aim_review import host_queue
from app.api import technical_queries as api
from app.config import settings
from tests.test_technical_queries import envelope
from tests.test_tq_g_feature_off import (  # noqa: F401 - storage: the autouse database fixture
    REVIEWER,
    draft_ready,
    storage,
)

#: the blocked register's file NAME only (no test reads that file); built from parts so no line holds it whole
REGISTER_NAME = "Engineering Deliverable" + "s.pdf"
PAGE = "Invented attachment page: the pump seal flush plan is shown on sheet 9."


def _attach(
    query_id: str,
    doc: str,
    filename: str = "invented-attachment.pdf",
    sha: str = "ab" * 32,
) -> None:
    with db.connect() as conn:
        conn.execute("INSERT OR IGNORE INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) "
                     "VALUES (?,?,?,1,?,'ready','x')", (doc, filename, sha, filename))  # fmt: skip
        conn.execute(
            "INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,1,?,?,0)",
            (doc, PAGE, len(PAGE)),
        )
        message = conn.execute(
            "SELECT id FROM query_messages WHERE query_id=?", (query_id,)
        ).fetchone()[0]
        conn.execute("INSERT INTO query_attachments(id,message_id,filename,media_type,size_bytes,document_id,created_at) "
                     "VALUES (?,?,?,'application/pdf',1,?,'x')", (f"a-{doc}", message, filename, doc))  # fmt: skip


def _mark(name_key: str) -> None:
    """The owner marks a file NAME in the block file (it stays blocked on every route, the connected app included)."""
    import json

    claude_approved.block_file_path().write_text(
        json.dumps({"blocked_names": [name_key], "blocked_sha256": []})
    )


@pytest.fixture
def app_lane(monkeypatch, tmp_path):
    lane = tmp_path / "mcp_lane"
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", True)
    monkeypatch.setattr(claude_host, "queue_dir", lambda data_dir=None: lane)
    host_queue.touch_alive(lane)
    return lane


def _capture(monkeypatch):
    from app import technical_query_pictures

    monkeypatch.setattr(
        technical_query_pictures, "enqueue", lambda *a, **k: False
    )  # the background pass is its own test file's
    seen = {}

    def fake(question, **kwargs):
        seen["material"], seen["carried"] = answer._QUERY_MATERIAL.get()
        seen["own"] = claude_app_lane._ATTACHMENTS.get()
        return {"answer_type": "generated", "answer": "It applies [S1].", "cited": [1], "model": "claude (through MCP) invented",
                "passages": [{"document_id": "d1", "page_start": 1, "page_end": 1, "text": "q"}]}  # fmt: skip

    monkeypatch.setattr("app.answer.answer", fake)
    return seen


def test_through_the_app_the_draft_reads_the_email_and_own_attachment_as_context_and_records_it_first(
    app_lane, monkeypatch
):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att1")
    seen = _capture(monkeypatch)
    scope = AccessScope(
        "u1", frozenset({"d1"}), capabilities=REVIEWER
    )  # an unfiled attachment is in no library scope
    api.generate_query_draft(
        item["id"], scope, api.GenerateDraftIn(engine="claude", document_ids=["d1"])
    )
    assert PAGE in seen["material"] and seen["material"].startswith(
        technical_query_material.HEAD
    )
    assert seen["carried"] == seen["own"] == frozenset({"att1"})
    with db.connect() as conn:
        assert [e["document_ids"] for e in C.entries(conn, item["id"])] == [
            ["att1", "d1"]
        ]  # recorded before anything went


def test_on_the_claude_api_lane_the_material_is_never_given(monkeypatch):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att1")
    monkeypatch.setattr(
        settings, "technical_query_draft_engine", "claude"
    )  # the API lane; no app connected
    seen = _capture(monkeypatch)
    api.generate_query_draft(item["id"], AccessScope("u1", frozenset({"d1"}), capabilities=REVIEWER),
                             api.GenerateDraftIn(engine="claude", document_ids=["d1"]))  # fmt: skip
    assert seen["material"] == "" and seen["own"] == frozenset()
    with db.connect() as conn:
        assert [e["document_ids"] for e in C.entries(conn, item["id"])] == [["d1"]]


def test_another_querys_attachment_and_a_filed_one_the_caller_may_not_read_are_never_given(
    app_lane, monkeypatch
):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    other, _ = tq.import_message(
        {**envelope("another-query"), "provider_thread_id": "thread-other"},
        "u1",
        False,
        False,
    )
    assert other["id"] != item["id"]
    _attach(item["id"], "att1")
    _attach(item["id"], "att-filed", sha="cd" * 32)
    _attach(other["id"], "att-other", sha="ef" * 32)
    with db.connect() as conn:
        conn.execute(
            "UPDATE query_attachments SET filed_at='x' WHERE document_id='att-filed'"
        )  # filed: the library's grants rule
        text, ids = technical_query_material.material(
            conn, item["id"], frozenset({"d1"})
        )
        assert (
            ids == frozenset({"att1"})
            and "att-other" not in text
            and "att-filed" not in text
        )
        assert (
            "1 attachment(s) of this query are not given" in text
        )  # counted, never named
        _text, ids = technical_query_material.material(
            conn, item["id"], frozenset({"d1", "att-filed"})
        )
        assert ids == frozenset({"att1", "att-filed"})


def test_the_gate_lets_only_this_querys_own_attachments_past_the_hold_only_for_the_app_and_never_a_marked_file(
    monkeypatch,
):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att1")
    _attach(
        item["id"], "att-reg", filename=REGISTER_NAME, sha="99" * 32
    )  # the register's name only
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    with claude_approved.carrying(["d1", "att1"]):
        with (
            claude_approved.technical_query_lane({"d1", "att1"}),
            claude_app_lane.app_request(),
        ):
            assert (
                claude_approved.refusal() is not None
            )  # not declared as own: held as before
        with claude_approved.technical_query_lane(
            {"d1", "att1"}, own_attachments={"att1"}
        ):
            assert (
                claude_approved.refusal() is not None
            )  # declared, but NOT a request to the app (the API): held
            with claude_app_lane.app_request():
                assert claude_approved.refusal() is None  # the connected app only
    with (
        claude_approved.carrying(["d1", "att-reg"]),
        claude_app_lane.app_request(),
        claude_approved.technical_query_lane(
            {"d1", "att-reg"}, own_attachments={"att-reg"}
        ),
    ):
        assert (
            claude_approved.refusal() is None
        )  # owner, #1584, 1 Dec 2026 21:45 PKT: the register block is lifted for the app
    _mark("invented-attachment")
    with (
        claude_approved.carrying(["d1", "att1"]),
        claude_app_lane.app_request(),
        claude_approved.technical_query_lane({"d1", "att1"}, own_attachments={"att1"}),
    ):
        assert (
            claude_approved.refusal() is not None
        )  # a file the owner marks: the block list is asked first and wins
    with (
        claude_approved.carrying(["d1", "att1"]),
        pytest.raises(claude_spend.DocumentNotApproved),
    ):
        claude_spend._refuse_unapproved(
            ["chat"], model="claude (through MCP)", prompt_sha256="x", batch=False
        )


class _Api(rp.ClaudeProvider):
    def __init__(self):  # never built for real: a stand-in for the paid API's provider
        pass


#: An app answer in the reply's named fields (`technical_query_reply_format`): a query reply on the app is read only from them.
APP_REPLY = '```json\n{"evaluation": ["x"], "resolution": [], "basis": []}\n```'


def test_the_engine_is_chosen_once_so_the_material_never_follows_a_switch_to_the_api(
    app_lane, monkeypatch
):
    host = claude_host.HostProvider(claude_host.TECHNICAL_QUERY)
    picks = iter(
        [host, host, _Api()]
    )  # the system prompt's choice, the material's choice, then the app "drops"
    monkeypatch.setattr(
        chat_model, "provider", lambda preference=None: next(picks)
    )  # the app "drops" after the first pick
    seen = []

    def generate(system, prompt, *, engine=None, **k):
        seen.append((type(engine).__name__, prompt, claude_approved.carried()))
        return {"response": APP_REPLY}

    monkeypatch.setattr(chat_model, "generate", generate)
    token = answer._PREFERENCE.set(chat_model.TQ_DRAFT)
    try:
        with (
            claude_approved.carrying(["d1"]),
            answer.query_material("MATERIAL-X", {"att1"}),
            answer.query_reply(),
        ):
            answer._call_model("PROMPT")
    finally:
        answer._PREFERENCE.reset(token)
    assert seen == [
        ("HostProvider", "MATERIAL-X\n\nPROMPT", frozenset({"d1", "att1"}))
    ]  # declared, and the question last


def test_the_material_caps_each_part_leaves_out_blocked_and_unread_attachments_and_counts_them(
    monkeypatch,
):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att-marked", filename="invented-marked.pdf", sha="99" * 32)
    _mark("invented-marked")  # a file the owner marks stays blocked for the app too
    _attach(item["id"], "att1")
    with db.connect() as conn:
        conn.execute(
            "UPDATE query_messages SET body=? WHERE query_id=?",
            ("long thread " * 2000, item["id"]),
        )
        message = conn.execute(
            "SELECT id FROM query_messages WHERE query_id=?", (item["id"],)
        ).fetchone()[0]
        conn.execute("INSERT INTO query_attachments(id,message_id,filename,media_type,size_bytes,document_id,created_at) "
                     "VALUES ('a-unread',?,'invented-later.pdf','application/pdf',1,NULL,'x')", (message,))  # fmt: skip
        text, ids = technical_query_material.material(
            conn, item["id"], frozenset({"d1"})
        )
    assert (
        ids == frozenset({"att1"}) and PAGE in text
    )  # the long e-mail did not push the attachment out
    assert "more characters of the e-mails were not given" in text
    assert (
        "(1 attachment(s) of this query are not given: they are blocked.)" in text
        and "att-marked" not in text
    )
    assert (
        "(2 attachment(s) of this query have not been read yet and are not given.)"  # the fixture's e-mail brings one too
        in text
    )


def test_an_email_only_query_gives_the_email_and_declares_no_document(monkeypatch):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    with db.connect() as conn:
        conn.execute("DELETE FROM query_attachments")
        text, ids = technical_query_material.material(
            conn, item["id"], frozenset({"d1"})
        )
    assert (
        text.startswith(technical_query_material.HEAD)
        and "E-mail 1:" in text
        and ids == frozenset()
    )


def test_the_prompt_gains_the_material_only_on_the_app_and_only_for_a_query_reply(
    app_lane, monkeypatch
):
    prompts = []
    monkeypatch.setattr(
        chat_model,
        "generate",
        lambda system, prompt, **k: prompts.append(prompt) or {"response": APP_REPLY},
    )
    token = answer._PREFERENCE.set(chat_model.TQ_DRAFT)  # what the draft route asks for
    with (
        claude_approved.carrying(["d1"]),
        answer.query_material("MATERIAL-X", {"att1"}),
    ):
        answer._call_model("PROMPT")  # not a query reply: never
        with answer.query_reply():
            answer._call_model("PROMPT")
        monkeypatch.setattr(settings, "technical_query_mcp_enabled", False)
        monkeypatch.setattr(settings, "chat_mcp_enabled", False)
        with answer.query_reply():
            answer._call_model("PROMPT")  # the app is not the engine: never
    answer._PREFERENCE.reset(token)
    assert prompts == ["PROMPT", "MATERIAL-X\n\nPROMPT", "PROMPT"]


def test_the_screen_is_offered_exactly_the_documents_the_claude_draft_route_accepts(
    monkeypatch,
):
    """Live walk, 1 Dec 2026: a kept document whose revision was not confirmed was offered and then refused. One rule for both."""
    from tests.test_technical_queries import hold_contract

    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att1")
    hold_contract("d-unknown")
    with db.connect() as conn:
        for eid, doc, state in (
            ("ea", "att1", "current"),
            ("eu", "d-unknown", "unknown"),
        ):
            conn.execute("INSERT INTO query_evidence(id,query_id,document_id,page_start,page_end,exact_quote,quote_hash,supersession_state,"
                         "evidence_state,created_at) VALUES (?,?,?,1,1,'q',?,?,'verified','x')", (eid, item["id"], doc, f"h-{eid}", state))  # fmt: skip
    scope = AccessScope(
        "u1", frozenset({"d1", "d-unknown", "att1"}), capabilities=REVIEWER
    )
    shown = api._claude_documents(tq.get(item["id"], "u1", False, True), scope)
    assert [c["document_id"] for c in shown["contracts"]] == [
        "d1"
    ]  # the attached file is never offered
    assert shown["waiting_revision"] == 1 and shown["standards"] == []
    monkeypatch.setattr(settings, "technical_query_draft_engine", "claude")
    _capture(monkeypatch)
    for doc in (
        "att1",
        "d-unknown",
    ):  # what is not offered is refused by the route, and what is offered is accepted
        with pytest.raises(HTTPException):
            api.generate_query_draft(
                item["id"],
                scope,
                api.GenerateDraftIn(engine="claude", document_ids=[doc]),
            )
    api.generate_query_draft(
        item["id"], scope, api.GenerateDraftIn(engine="claude", document_ids=["d1"])
    )


def test_a_file_attached_to_an_outgoing_reply_is_never_part_of_the_material(
    monkeypatch,
):
    """The leak check of 1 Dec 2026: a reply sent by the company (is_inbound = 0) may carry an approved answer; never context."""
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att-in")
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO query_messages(id,query_id,provider,provider_message_id,from_address,to_addresses,cc_addresses,subject,body,"
            "received_at,is_inbound,created_at) VALUES ('m-out',?,'manual','m-out','company@example.test','[]','[]','Re: invented',"
            "'Invented company reply text.','x',0,'x')",
            (item["id"],),
        )
        conn.execute(
            "INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES "
            "('att-out','invented-reply.pdf',?,1,'invented-reply.pdf','ready','x')",
            ("ef" * 32,),
        )
        conn.execute(
            "INSERT INTO query_attachments(id,message_id,filename,media_type,size_bytes,document_id,created_at) "
            "VALUES ('a-out','m-out','invented-reply.pdf','application/pdf',1,'att-out','x')"
        )
        text, ids = technical_query_material.material(
            conn, item["id"], frozenset({"d1"})
        )
        own = technical_query_material.own_attachment_ids(conn, item["id"])
    assert ids == frozenset({"att-in"}) and own == frozenset({"att-in"})
    assert "Invented company reply text." not in text and "att-out" not in text


def _found(query_id: str, eid: str, doc: str, score: float = 0.5) -> None:
    """A passage the search found for the CURRENT wording (not kept by anyone), with its reranker score."""
    from app import technical_query_auto

    item = tq.get(query_id, "u1", False, True)
    question, _ = technical_query_auto.working(item)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO query_evidence(id,query_id,document_id,page_start,page_end,exact_quote,quote_hash,supersession_state,"
            "evidence_state,created_at,found_for,rank_score) VALUES (?,?,?,1,1,'Invented found passage.',?,'unknown','proposed','x',?,?)",
            (eid, query_id, doc, f"h-{eid}", technical_query_auto.key(question), score),
        )


def test_with_nothing_ticked_the_claude_app_uses_the_best_found_library_documents_held_to_the_app(
    app_lane, monkeypatch
):
    """Owner and planner, 1 Dec 2026 (goal-first): no mandatory manual source selection on the app lane; owner, #1584, 21:43 PKT:
    every project document held in the library, not only contracts and standards. The send rules stay; the picks go to the app only."""
    from tests.test_technical_queries import hold_contract

    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    with (
        db.connect() as conn
    ):  # nothing kept: the fixture's kept passage becomes a mere find
        conn.execute(
            "UPDATE query_evidence SET evidence_state='proposed', supersession_state='unknown' WHERE query_id=?",
            (item["id"],),
        )
    hold_contract("d-found")
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) "
                     "VALUES ('d-sub','invented-submittal.pdf',?,1,'x','ready','x')", ("5" * 64,))  # fmt: skip
        conn.execute("INSERT OR REPLACE INTO document_classification(document_id,document_role,suggested_by) "
                     "VALUES ('d-sub','CONTRACTOR_SUBMITTAL','rules')")  # fmt: skip
    _found(item["id"], "ef1", "d-found")
    _found(item["id"], "ef2", "d-sub")
    _found(
        item["id"], "ef3", "d-found", score=-5.0
    )  # below the relevance floor: never used
    from app import technical_query_pictures

    monkeypatch.setattr(technical_query_pictures, "enqueue", lambda *a, **k: False)
    scope = AccessScope(
        "u1", frozenset({"d1", "d-found", "d-sub"}), capabilities=REVIEWER
    )
    sent = []

    def spy(
        question, **kw
    ):  # the model's side: cites the one passage the automatic selection gave it
        sent.append(
            (
                sorted(e["id"] for e in kw["evidence"]),
                sorted(kw["allowed_document_ids"]),
            )
        )
        return {"answer_type": "generated", "answer": "It applies [S1].", "cited": [1], "model": "claude (through MCP) invented",
                "passages": [{"document_id": "d-found", "page_start": 1, "page_end": 1, "text": "Invented found passage."}]}  # fmt: skip

    monkeypatch.setattr(api.verified_passages, "answer", spy)
    api.generate_query_draft(
        item["id"], scope, api.GenerateDraftIn(engine="claude", document_ids=[])
    )
    evidence_ids, allowed = sent[0]
    assert (
        "ef1" in evidence_ids and "ef2" in evidence_ids and "ef3" not in evidence_ids
    )  # below the floor: never
    assert {"d-sub", "d-found"} <= set(allowed)
    with db.connect() as conn:
        recorded = C.entries(conn, item["id"])[-1]["document_ids"]
    assert {"d-found", "d-sub"} <= set(recorded)  # recorded before anything went


def test_an_automatic_selection_is_consented_to_only_inside_a_request_to_the_app(
    monkeypatch,
):
    """Reviewer on caa218dd: should the app drop after the route chose it, the automatic picks must never reach the Claude API."""
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    with (
        claude_approved.carrying(["d1"]),
        claude_approved.technical_query_lane({"d1"}, own_attachments={"d1"}),
    ):
        assert claude_approved.refusal() is not None  # the API lane: not consented
        with claude_app_lane.app_request():
            assert claude_approved.refusal() is None


def test_the_budget_grows_with_the_number_of_requested_items(monkeypatch):
    from app import technical_query_auto as auto

    monkeypatch.setattr(auto, "working", lambda item: (item["q"], "edited"))
    one = auto.app_budget({"q": "What is the invented burial depth?"})
    many = auto.app_budget(
        {"q": "\n".join(f"{n}. Invented request number {n}?" for n in range(1, 9))}
    )
    assert one == 10 and many == min(
        52, settings.claude_app_context_passages
    )  # 6 per item + 4, at most the ceiling


def test_an_empty_automatic_selection_says_no_source_is_close_enough_and_sends_nothing(
    app_lane, monkeypatch
):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    with db.connect() as conn:  # nothing kept, nothing found for the current wording
        conn.execute(
            "UPDATE query_evidence SET evidence_state='proposed', supersession_state='unknown' WHERE query_id=?",
            (item["id"],),
        )
    asked = []
    monkeypatch.setattr(
        api.verified_passages, "answer", lambda *a, **k: asked.append(1)
    )
    with pytest.raises(HTTPException) as refused:
        api.generate_query_draft(item["id"], AccessScope("u1", frozenset({"d1"}), capabilities=REVIEWER),
                                 api.GenerateDraftIn(engine="claude", document_ids=[]))  # fmt: skip
    assert refused.value.status_code == 409 and "Keep at least one source" not in str(
        refused.value.detail
    )
    assert asked == []
    with db.connect() as conn:
        assert C.entries(conn, item["id"]) == []  # nothing recorded, nothing sent


@pytest.mark.parametrize("decided,written", [(True, 1), (False, 2)])
def test_a_faulty_sentence_never_has_a_decided_reply_decided_again_it_is_labelled_and_holds_approval(app_lane, monkeypatch, decided, written):
    from app import technical_query_auto

    monkeypatch.setattr(settings, "technical_query_decide_first_enabled", decided)
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _capture(monkeypatch)
    asked = []

    def fake(question, **_kw):
        asked.append(question)
        return {"answer_type": "generated", "answer": 'The shed is dry [S1 "words that stand on no invented page"].', "cited": [1], "model": "claude (through MCP) invented",
                "passages": [{"document_id": "d1", "page_start": 1, "page_end": 1, "text": "q"}]}  # fmt: skip

    monkeypatch.setattr("app.answer.answer", fake)
    got = api.generate_query_draft(item["id"], AccessScope("u1", frozenset({"d1"}), capabilities=REVIEWER), api.GenerateDraftIn(engine="claude", document_ids=["d1"]))
    assert len(asked) == written
    draft = got["drafts"][-1]
    assert technical_query_auto.QUOTE_LABEL in str(draft) and technical_query_auto.approval_reasons(draft)


def test_once_a_reply_is_on_record_no_attachment_is_given_and_the_mail_stays(monkeypatch):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "a1", "signed reply.pdf")
    with db.connect() as conn:
        given, carried = technical_query_material.material(conn, item["id"], frozenset({"d1", "a1"}), answered=True)
        before, all_of_it = technical_query_material.material(conn, item["id"], frozenset({"d1", "a1"}))
    assert "E-mail 1:" in given and PAGE not in given and "they may hold that answer" in given and carried == frozenset()
    assert PAGE in before and all_of_it == frozenset({"a1"})  # a query that waits: nothing changes


@pytest.mark.parametrize("state", ["replied", None])
def test_the_older_way_gives_no_attachment_either_once_a_reply_is_on_record(monkeypatch, state):
    from app import technical_query_agent, technical_query_records

    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "a1", "signed reply.pdf")
    monkeypatch.setattr(technical_query_records, "for_email", lambda _row: state and {"state": state})
    given = {}
    monkeypatch.setattr(technical_query_agent, "Investigation", lambda *_a, **kw: given.update(kw) or (_ for _ in ()).throw(RuntimeError("stop")))
    with pytest.raises(RuntimeError, match="stop"):
        technical_query_agent.investigate_for_draft(item["id"], item, "?", [], allowed=frozenset({"d1", "a1"}), attachment_documents={"a1"}, user_id=None)
    assert (PAGE in given["material"]) is (state is None) and given["own"] == (frozenset() if state else frozenset({"a1"}))
