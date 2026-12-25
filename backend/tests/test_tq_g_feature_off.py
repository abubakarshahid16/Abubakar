"""Technical queries brought live as its own update, sending OFF (order 14, planner 25 Nov 2026). The one way-back switch, the read-only Gmail
scope, the send lock, the per-contract evidence search with its coverage line, the questions proposed one by one, the refused Claude draft and
the query entered by hand. No Gmail call and no paid call: every transport is a fake that fails the test if it is reached. Invented values."""

from __future__ import annotations

import asyncio
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException, UploadFile
from fastapi.testclient import TestClient

from app import db, gmail_auth, gmail_sync
from app import technical_queries as tq
from app.access import AccessScope
from app.api import technical_queries as api
from app.config import Settings, settings
from app.gmail_client import GmailApiClient
from app.main import app
from tests.test_technical_queries import envelope, hold_contract

IDEMPOTENCY = "-".join(["send", "once", "please"])
REVIEWER = frozenset({"admin", tq.REVIEWER_CAPABILITY})


@pytest.fixture(autouse=True)
def storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "q.sqlite")
    monkeypatch.setattr(tq, "_READY_FOR", None)
    monkeypatch.setattr("app.technical_query_jobs.AUTO_START", False)
    monkeypatch.setattr("app.gmail_import_jobs.AUTO_START", False)
    db.reset_connection()
    db.init_db()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO users(id,email,display_name,password_hash,created_at) VALUES ('u1','u1@example.test','U','x','2026-01-01T00:00:00Z')"
        )
    yield
    db.reset_connection()


def on(monkeypatch):
    monkeypatch.setattr(settings, "technical_queries_enabled", True)
    tq.ensure_schema()


def no_socket(monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("a socket would have been opened")

    monkeypatch.setattr(httpx, "request", boom)
    monkeypatch.setattr(httpx, "post", boom)
    monkeypatch.setattr(httpx, "Client", boom)


def tables(name="technical_queries") -> bool:
    with db.connect() as conn:
        return (
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name = ?", (name,)
            ).fetchone()
            is not None
        )


# ---------------------------------------------------------------- F2: the one way-back switch


def test_both_switches_are_off_by_default():
    fresh = Settings()
    assert (
        fresh.technical_queries_enabled is False
        and fresh.technical_query_draft_engine == "local"
    )


def test_switched_off_every_route_answers_not_found_and_does_nothing(monkeypatch):
    monkeypatch.setattr(settings, "technical_queries_enabled", False)
    client = TestClient(app)
    for method, path in (
        ("get", "/api/technical-queries"),
        ("get", "/api/technical-queries/metrics"),
        ("get", "/api/technical-queries/providers/gmail/oauth/start"),
        ("get", "/api/technical-queries/providers/gmail/mailboxes"),
        ("post", "/api/technical-queries/providers/gmail/webhook"),
        ("post", "/api/technical-queries/manual"),
    ):
        response = getattr(client, method)(path)
        assert response.status_code == 404 and tq.OFF_WORDS in response.text, path
    assert not tables()  # not even the tables are made


def test_the_menu_is_told_by_the_servers_own_answer(monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(settings, "technical_queries_enabled", False)
    assert client.get("/api/auth/me").json()["technical_queries"] is False
    monkeypatch.setattr(settings, "technical_queries_enabled", True)
    assert client.get("/api/auth/me").json()["technical_queries"] is True


def test_switched_off_no_poller_starts_and_no_mailbox_is_read(monkeypatch):
    on(monkeypatch)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO gmail_mailboxes(id,owner_user_id,email,last_history_id,label_id,connection_state,connected_at,updated_at) VALUES ('mb','u1','e@example.test','h1','L','active','x','x')"
        )
    monkeypatch.setattr(settings, "technical_queries_enabled", False)
    monkeypatch.setattr(gmail_sync, "_thread", None)
    gmail_sync.start()
    assert gmail_sync._thread is None and gmail_sync.run_once() == 0


def test_switched_off_a_gmail_call_opens_no_socket(monkeypatch):
    monkeypatch.setattr(settings, "technical_queries_enabled", False)
    no_socket(monkeypatch)
    with pytest.raises(tq.FeatureOff):
        GmailApiClient("token")._request("GET", "/profile")
    with pytest.raises(tq.FeatureOff):
        gmail_auth._exchange({"code": "x"})


def test_switched_on_the_same_call_reaches_the_transport(monkeypatch):
    monkeypatch.setattr(settings, "technical_queries_enabled", True)
    reached = []

    def fake(method, url, **_k):
        reached.append(url)
        return httpx.Response(
            200, json={"ok": True}, request=httpx.Request(method, url)
        )

    monkeypatch.setattr(httpx, "request", fake)
    assert (
        GmailApiClient("token")._request("GET", "/profile") == {"ok": True}
        and len(reached) == 1
    )


# ---------------------------------------------------------------- F1: read only; sending is a later, separate consent


def test_google_is_asked_for_read_only_never_for_send(monkeypatch):
    assert gmail_auth.SCOPES == ("https://www.googleapis.com/auth/gmail.readonly",)
    monkeypatch.setenv("GMAIL_CLIENT_ID", "invented-client")
    monkeypatch.setenv("GMAIL_REDIRECT_URI", "http://127.0.0.1:8000/cb")
    on(monkeypatch)
    url = gmail_auth.start("u1")
    assert "gmail.readonly" in url and "send" not in url.replace("state=", "")


def test_only_the_own_mailbox_test_can_send_and_with_its_switch_off_the_send_route_only_refuses(
    monkeypatch,
):
    """Reviewer's B2, narrowed by the owner's words of 26 Nov 2026: sending to a contractor is not approved and no setting lifts it. The
    TWO send requests are `gmail_client.send_raw`, which refuses any address but the token's own (tests/test_tq_test_send.py), and
    `send_check`, which refuses any but the one stored address of COMPANY's own engineer (owner, 25 Dec 2026; tests/test_tq_check_mail.py);
    each has one caller, and the send permission is named in `gmail_auth` alone."""
    on(monkeypatch)
    from app import gmail_client, gmail_worker

    assert not hasattr(GmailApiClient, "send") and not hasattr(
        gmail_worker, "send_approved"
    )
    app_dir = Path(api.__file__).resolve().parent.parent
    requests, scopes, callers = {}, {}, {}
    for path in app_dir.rglob("*.py"):
        text = path.read_text()
        if n := text.count("messages/send"):
            requests[path.name] = n
        if n := text.count("auth/gmail.send"):
            scopes[path.name] = n
        if n := text.count(".send_raw(") + text.count(".send_check("):
            callers[path.name] = n
    assert requests == {"gmail_client.py": 2}
    assert scopes == {"gmail_auth.py": 1}
    assert callers == {"technical_query_send.py": 1, "technical_query_check_mail.py": 1}
    assert settings.technical_query_test_send_enabled is False
    assert "send" not in gmail_client.BASE
    item, _ = tq.import_message(envelope("lock"), "u1", False, False)
    scope = AccessScope("u1", frozenset(), capabilities=REVIEWER)
    for who in (scope, AccessScope("u1", frozenset(), unrestricted=True)):
        with pytest.raises(HTTPException) as refused:
            api.prepare_query_send(
                item["id"],
                api.SendIn(draft_id="d", mailbox_id="m", idempotency_key=IDEMPOTENCY),
                who,
            )
        assert refused.value.status_code == 409 and "not approved by the owner" in str(
            refused.value.detail
        )
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM query_sends").fetchone()[0] == 0


# ---------------------------------------------------------------- F3: every contract the caller may read, with its coverage


def query_with_question(monkeypatch, body="Does clause 4 allow a coating change?"):
    on(monkeypatch)
    monkeypatch.setattr("app.technical_query_questions._ask", lambda text: [])
    item, _ = tq.import_message(
        {**envelope("c1"), "body": body, "question": body}, "u1", False, False
    )
    return item


def test_each_readable_contract_is_searched_on_its_own_with_dense_and_rerank_and_the_coverage_is_stored(
    monkeypatch,
):
    item = query_with_question(monkeypatch)
    for d in ("con-a", "con-b", "con-c"):
        hold_contract(d)
    hold_contract(
        "con-not-readable"
    )  # a contract the caller may not read: never searched, never counted
    calls = []

    def fake_search(question, **kw):
        calls.append(kw)
        d = kw["document_id"]
        if d == "con-c":
            raise RuntimeError("the reranker is down")
        return {
            "hits": [
                {
                    "document_id": d,
                    "page_start": 1,
                    "page_end": 1,
                    "text": "x",
                    "score": 1.0,
                }
            ]
            if d == "con-a"
            else []
        }

    monkeypatch.setattr("app.search.search", fake_search)
    result = tq.prepare_evidence(
        item["id"], frozenset({"con-a", "con-b", "con-c"}), "u1", True, False, "u1"
    )
    assert [c["document_id"] for c in calls] == ["con-a", "con-b", "con-c"]
    assert all(
        c["rerank"] is True
        and c["dense"] is True
        and c["allowed_document_ids"] == frozenset({c["document_id"]})
        for c in calls
    )
    got = result["evidence_coverage"]
    assert {k: got[k] for k in ("searched", "of", "hits_in", "failed", "line")} == {
        "searched": 2,
        "of": 3,
        "hits_in": 1,
        "failed": 1,
        # the QUESTION's words are never read for citations (both builders' measures: they cite nothing); only the form's reference
        # lines are, and this query has no form, so the line is as before
        "line": "Searched 2 of 3 contracts, hits in 1. 1 could not be searched. No held standard that you may read: none was searched.",
    }


def test_no_readable_contract_is_said_not_passed_as_no_hit(monkeypatch):
    item = query_with_question(monkeypatch)
    monkeypatch.setattr(
        "app.search.search", lambda *a, **k: pytest.fail("nothing to search")
    )
    result = tq.prepare_evidence(item["id"], frozenset(), "u1", True, False, "u1")
    assert (
        result["evidence_coverage"]["of"] == 0
        and "nothing was searched" in result["evidence_coverage"]["line"]
    )


# ---------------------------------------------------------------- F4: the questions, one by one, with their page


def attachment_query(monkeypatch, page_text):
    on(monkeypatch)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES ('att','q.pdf',?,1,'q.pdf','ready','x')",
            ("a" * 64,),
        )
        conn.execute(
            "INSERT INTO pages(document_id,page_no,text,char_count,needs_ocr,batch_no) VALUES ('att',1,?,?,0,1)",
            (page_text, len(page_text)),
        )
    item, _ = tq.import_message(
        {**envelope("att-q"), "body": "See attached.", "question": None},
        "u1",
        False,
        False,
    )
    tq.link_attachment(
        item["id"],
        item["messages"][0]["attachments"][0]["id"],
        "att",
        "u1",
        "u1",
        True,
        False,
    )
    monkeypatch.setattr("app.search.search", lambda *a, **k: {"hits": []})
    return item


def test_the_attachment_pages_are_not_copied_in_bulk_and_an_invented_question_is_dropped(
    monkeypatch,
):
    page = "Contractor query form\nRef 12\nQ1 What is the minimum coating thickness for the tank?\nQ2 Is a holiday test required?\nThanks"
    item = attachment_query(monkeypatch, page)
    monkeypatch.setattr(
        "app.technical_query_questions._ask",
        lambda text: [
            "Q1 What is the minimum coating thickness for the tank?",
            "Is the vendor insured?",
        ],  # the second is not on the page
    )
    result = tq.prepare_evidence(
        item["id"], frozenset({"att"}), "u1", True, False, "u1"
    )
    assert result["proposed_questions"] == [
        {
            "question": "Q1 What is the minimum coating thickness for the tank?",
            "filename": "query.pdf",
            "page": 1,
        }
    ]
    for stray in ("Contractor query form", "Ref 12", "Thanks", "insured", "holiday"):
        assert stray not in result["proposed_question"]
    # the cover note is not a question (lead-4, 26 Nov 2026)
    assert (
        result["proposed_question"]
        == "About Technical query, the contractor asks for the following:\n1. Q1 What is the minimum coating thickness for the tank?"
    )
    assert (
        result["confirmed_question"] is None
    )  # the engineer confirms; nothing is decided here


def test_a_model_that_cannot_answer_proposes_nothing_and_says_so(monkeypatch):
    item = attachment_query(
        monkeypatch, "Q1 What is the minimum coating thickness for the tank?"
    )

    def down(text):
        raise RuntimeError("no model")

    monkeypatch.setattr("app.technical_query_questions._ask", down)
    result = tq.prepare_evidence(
        item["id"], frozenset({"att"}), "u1", True, False, "u1"
    )
    assert (
        result["proposed_questions"] == []
        and result["proposal_note"] == "model_unavailable"
    )
    # the mail only says "See attached.": nothing is proposed and nothing is searched for (lead-4, 26 Nov 2026)
    assert result["proposed_question"] == ""
    assert result["evidence_coverage"]["line"] == tq.NOT_SEARCHED


# ---------------------------------------------------------------- F5: Claude for the draft: the owner's lane, its own consent record


def draft_ready(monkeypatch, docs=("d1", "d2")):
    """A query with a confirmed question and verified, current evidence in contract documents `docs`."""
    on(monkeypatch)
    item, _ = tq.import_message(envelope("draft-" + "-".join(docs)), "u1", False, False)
    tq.confirm_question(
        item["id"], "What applies?", "u1", True, False, "u1", reviewer=True
    )
    with db.connect() as conn:
        for n, d in enumerate(docs):
            hold_contract(d)
            conn.execute(
                "INSERT INTO query_evidence(id,query_id,document_id,page_start,page_end,exact_quote,quote_hash,supersession_state,evidence_state,created_at) VALUES (?,?,?,1,1,'q',?,'current','verified','x')",
                (f"e{n}", item["id"], d, f"h{n}"),
            )
    return item, AccessScope("u1", frozenset(docs), capabilities=REVIEWER)


def test_claude_for_the_draft_is_refused_while_the_engine_setting_is_local_and_for_any_other_vendor(
    monkeypatch,
):
    item, scope = draft_ready(monkeypatch)
    monkeypatch.setattr(
        "app.answer.answer",
        lambda *a, **k: pytest.fail("no answer is asked"),
    )
    assert settings.technical_query_draft_engine == "local"
    with pytest.raises(HTTPException) as local_only:
        api.generate_query_draft(
            item["id"], scope, api.GenerateDraftIn(engine="claude", document_ids=["d1"])
        )
    assert local_only.value.status_code == 409 and "not enabled on this server" in str(
        local_only.value.detail
    )
    with pytest.raises(HTTPException) as other:
        api.generate_query_draft(
            item["id"], scope, api.GenerateDraftIn(engine="some-other-vendor")
        )
    assert "not approved by the owner" in str(other.value.detail)
    assert (
        "per_request_consent" not in Path(api.__file__).read_text()
    )  # chat's lane is chat's only


def test_the_default_draft_runs_on_the_local_model(monkeypatch):
    item, scope = draft_ready(monkeypatch)
    seen = []

    def fake(*a, **k):
        seen.append((k["model"], k["allowed_document_ids"]))
        raise RuntimeError("stop here")

    monkeypatch.setattr("app.answer.answer", fake)
    with pytest.raises(HTTPException):
        api.generate_query_draft(item["id"], scope)
    assert seen == [("local", frozenset({"d1", "d2"}))]


def test_a_claude_draft_needs_the_chosen_documents_records_the_choice_first_and_sends_only_those(
    monkeypatch,
):
    item, scope = draft_ready(monkeypatch)
    monkeypatch.setattr(settings, "technical_query_draft_engine", "claude")
    seen = []

    def fake(*a, **k):
        from app import claude_approved

        seen.append(
            (
                k["model"],
                k["allowed_document_ids"],
                claude_approved._consented(frozenset({"d1", "d2"})),
            )
        )
        with (
            db.connect() as conn
        ):  # the consent record already exists when the call is made
            from app import technical_query_claude as C

            assert [e["document_ids"] for e in C.entries(conn, item["id"])] == [["d1"]]
        raise RuntimeError("stop here")

    monkeypatch.setattr("app.answer.answer", fake)
    with pytest.raises(HTTPException) as nothing_chosen:
        api.generate_query_draft(
            item["id"], scope, api.GenerateDraftIn(engine="claude")
        )
    assert (
        "choose the contract documents" in str(nothing_chosen.value.detail)
        and seen == []
    )
    with pytest.raises(HTTPException) as not_evidence:
        api.generate_query_draft(
            item["id"],
            scope,
            api.GenerateDraftIn(engine="claude", document_ids=["elsewhere"]),
        )
    assert (
        "not verified, current evidence" in str(not_evidence.value.detail)
        and seen == []
    )
    with pytest.raises(HTTPException):  # the fake stops it after the checks
        api.generate_query_draft(
            item["id"], scope, api.GenerateDraftIn(engine="claude", document_ids=["d1"])
        )
    # only the chosen document is passed to the answer lane and only it is consented; the other one is not
    assert seen == [("technical_query_draft", frozenset({"d1"}), frozenset({"d1"}))]


def test_the_gate_lets_the_chosen_contract_go_but_the_client_register_block_and_other_documents_still_stop_it(
    monkeypatch,
):
    from app import claude_approved as CA

    on(monkeypatch)
    hold_contract("chosen")
    hold_contract("other")
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    with CA.carrying(["chosen"]):
        assert (
            CA.refusal() is not None
        )  # a contract without a yes is refused outside the lane
    with CA.technical_query_lane(["chosen"]), CA.carrying(["chosen"]):
        assert CA.refusal() is None
    with CA.technical_query_lane(["chosen"]), CA.carrying(["chosen", "other"]):
        assert (
            CA.refusal() is not None
        )  # a document the engineer did not choose is still refused
    monkeypatch.setattr(CA, "_block_stop", lambda ids: (CA.NOT_APPROVED, "blocked"))
    with CA.technical_query_lane(["chosen"]), CA.carrying(["chosen"]):
        assert CA.refusal() == (
            CA.NOT_APPROVED,
            "blocked",
        )  # the register block wins over the choice


def test_the_draft_provider_is_claude_only_when_its_own_engine_setting_and_the_lane_say_so(
    monkeypatch,
):
    from app import chat_model
    from app import reasoning_provider as rp

    monkeypatch.setattr(settings, "reasoning_provider", "per_task")
    monkeypatch.setattr(settings, "technical_query_draft_engine", "local")
    assert isinstance(chat_model.provider(chat_model.TQ_DRAFT), rp.OllamaProvider)
    monkeypatch.setattr(rp, "_lane_unavailable", lambda: (None, "claude"))
    monkeypatch.setattr(settings, "technical_query_draft_engine", "claude")
    assert isinstance(chat_model.provider(chat_model.TQ_DRAFT), rp.ClaudeProvider)
    monkeypatch.setattr(settings, "reasoning_provider", "ollama")
    assert isinstance(
        chat_model.provider(chat_model.TQ_DRAFT), rp.OllamaProvider
    )  # the master switch still keeps everything local


# ---------------------------------------------------------------- F6: a query by hand, with its papers


def scope_of(*caps, unrestricted=False):
    return AccessScope(
        "u1", frozenset(), capabilities=frozenset(caps), unrestricted=unrestricted
    )


def pdf_bytes(active: bool = False) -> bytes:
    import pymupdf

    doc = pymupdf.open()
    doc.new_page()
    if active:
        doc.xref_set_key(
            doc.pdf_catalog(), "OpenAction", "<</S/JavaScript/JS(app.alert(1))>>"
        )
    data = doc.tobytes()
    doc.close()
    return data


def make(scope, files=(), **kw):
    return asyncio.run(
        api.new_query_by_hand(
            subject=kw.get("subject", "Coating question"),
            body=kw.get("body", "Please confirm the coating."),
            contractor_name=None,
            from_address="engineer@contractor.example",
            question=None,
            files=list(files),
            scope=scope,
        )
    )


def test_a_reviewer_enters_a_query_by_hand_with_no_mailbox(monkeypatch):
    on(monkeypatch)
    out = make(scope_of(tq.REVIEWER_CAPABILITY))
    assert out["uploaded"] == 0 and out["item"]["subject"] == "Coating question"
    assert (
        tq.get(out["item"]["id"], "u1", False, True)["messages"][0]["provider"]
        == "manual"
    )
    # it opens ready like an imported mail: its evidence and draft are queued at once (owner, 26 Nov 2026 21:36)
    assert out["item"]["evidence_job"]["state"] == "queued"


def test_nobody_else_enters_a_query_and_only_an_administrator_uploads_its_papers(
    monkeypatch,
):
    on(monkeypatch)
    with pytest.raises(HTTPException) as nobody:
        make(scope_of())
    assert nobody.value.status_code == 403
    with pytest.raises(HTTPException) as no_files:
        make(
            scope_of(tq.REVIEWER_CAPABILITY),
            [UploadFile(filename="a.pdf", file=BytesIO(b"%PDF"))],
        )
    assert no_files.value.status_code == 403


def test_each_uploaded_paper_goes_through_the_one_guarded_ingest_and_safety_check(
    monkeypatch,
):
    on(monkeypatch)
    ingested = []
    PDF = pdf_bytes()

    def fake_ingest(file, name, split_merged=True):
        # WP008: an attachment is read as sent, never split
        assert split_merged is False
        ingested.append((name, file.read()))
        return {"id": "doc-by-hand"}, "job-1", None

    monkeypatch.setattr("app.api.technical_queries.upload_mod.ingest", fake_ingest)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES ('doc-by-hand','a.pdf',?,5,'a.pdf','ready','x')",
            ("c" * 64,),
        )
    out = make(
        scope_of("admin", tq.REVIEWER_CAPABILITY, unrestricted=True),
        [UploadFile(filename="a.pdf", file=BytesIO(PDF))],
    )
    assert out["uploaded"] == 1 and ingested == [("a.pdf", PDF)]
    attachment = tq.get(out["item"]["id"], "u1", True, False)["messages"][0][
        "attachments"
    ][0]
    assert (
        attachment["document_id"] == "doc-by-hand" and attachment["scan_status"]
    )  # the safety check ran when it was linked


# ---------------------------------------------------------------- reviewer's B5: a passage the search found is a guess until a reviewer keeps it


def test_a_passage_the_search_found_blocks_approval_until_a_reviewer_keeps_it(
    monkeypatch,
):
    item = query_with_question(monkeypatch)
    with db.connect() as conn:
        hold_contract("con-a")
        conn.execute(
            "INSERT INTO pages(document_id,page_no,text,char_count,needs_ocr,batch_no) VALUES ('con-a',1,'The limit is 12 bar.',20,0,1)"
        )
    monkeypatch.setattr(
        "app.search.search",
        lambda q, **k: {
            "hits": [
                {
                    "document_id": "con-a",
                    "page_start": 1,
                    "page_end": 1,
                    "text": "The limit is 12 bar.",
                    "score": 1.0,
                }
            ]
        },
    )
    prepared = tq.prepare_evidence(
        item["id"], frozenset({"con-a"}), "u1", True, False, "u1"
    )
    evidence = prepared["evidence"][0]
    assert evidence["evidence_state"] == "proposed"
    drafted = tq.add_draft(
        item["id"],
        "Answer",
        [],
        [],
        "u1",
        "u1",
        True,
        False,
        citations=[{"evidence_id": evidence["id"], "label": "S1"}],
    )
    draft_id = drafted["drafts"][-1]["id"]
    with pytest.raises(ValueError, match="not yet kept as evidence"):
        tq.decide(
            item["id"],
            "approve",
            "u1",
            None,
            draft_id,
            "u1",
            True,
            False,
            reviewer=True,
        )
    tq.update_evidence(
        item["id"],
        evidence["id"],
        "verified",
        "current",
        None,
        "u1",
        "u1",
        True,
        False,
        reviewer=True,
    )
    tq.decide(
        item["id"], "approve", "u1", None, draft_id, "u1", True, False, reviewer=True
    )


# ---------------------------------------------------------------- reviewer's M9: the safety check runs BEFORE a paper enters the library


def test_a_paper_with_active_content_is_never_ingested(monkeypatch):
    on(monkeypatch)
    monkeypatch.setattr(
        "app.api.technical_queries.upload_mod.ingest",
        lambda *a: pytest.fail("a flagged file must not be ingested"),
    )
    scope = scope_of("admin", tq.REVIEWER_CAPABILITY, unrestricted=True)
    with pytest.raises(HTTPException) as refused:
        make(
            scope,
            [UploadFile(filename="bad.pdf", file=BytesIO(pdf_bytes(active=True)))],
        )
    assert refused.value.status_code == 422 and "active content" in str(
        refused.value.detail
    )
    with db.connect() as conn:
        row = conn.execute(
            "SELECT scan_status,scan_detail,document_id FROM query_attachments"
        ).fetchone()
    assert (
        row["scan_status"] == "static_check_flagged"
        and row["document_id"] is None
        and "/JavaScript" in row["scan_detail"]
    )


def test_a_mailbox_attachment_with_active_content_is_marked_and_not_ingested(
    monkeypatch,
):
    on(monkeypatch)
    from app import gmail_worker
    from app.gmail_client import GmailMessage

    bad = pdf_bytes(active=True)
    message = GmailMessage(
        provider_message_id="m1",
        thread_id="t1",
        from_address="a@b.example",
        to_addresses=[],
        cc_addresses=[],
        subject="s",
        body="b",
        received_at="2026-01-01T00:00:00Z",
        attachments=[
            {
                "filename": "bad.pdf",
                "media_type": "application/pdf",
                "size_bytes": len(bad),
                "attachment_id": "a1",
            }
        ],
        label_ids=("L",),
    )

    class Client:
        def message(self, _id):
            return message

        def raw_message(self, _id):
            return b"From: a@b.example\n\nbody"

        def attachment(self, *_a):
            return bad

    monkeypatch.setattr(
        "app.gmail_worker.upload_mod.ingest",
        lambda *a: pytest.fail("a flagged file must not be ingested"),
    )
    out = gmail_worker.process_history(
        Client(), "h", "u1", mailbox_id="mb", message_ids=["m1"], label_id="L"
    )
    assert len(out) == 1
    with db.connect() as conn:
        row = conn.execute(
            "SELECT scan_status,document_id FROM query_attachments"
        ).fetchone()
    assert row["scan_status"] == "static_check_flagged" and row["document_id"] is None


# ---------------------------------------------------------------- reviewer's M3: one bad message must not block a mailbox for ever


def test_a_message_that_keeps_failing_is_tried_three_times_then_marked_and_stepped_over(
    monkeypatch,
):
    on(monkeypatch)
    from app import gmail_worker

    calls = []

    def boom(client, message_id, **kw):
        calls.append(message_id)
        if message_id == "bad":
            raise ValueError("size mismatch")
        return {"query_id": "q", "duplicate": False}

    monkeypatch.setattr(gmail_worker, "_process_message", boom)

    class Client:
        pass

    for _ in range(2):  # the first two polls fail and are retried from the same cursor
        with pytest.raises(ValueError):
            gmail_worker.process_history(
                Client(), "h", "u1", mailbox_id="mb", message_ids=["bad", "good"]
            )
    out = gmail_worker.process_history(
        Client(), "h", "u1", mailbox_id="mb", message_ids=["bad", "good"]
    )
    assert out == [
        {"query_id": "q", "duplicate": False}
    ]  # the third time the bad one is stepped over, the good one imported
    with db.connect() as conn:
        row = conn.execute(
            "SELECT tries,state,reason FROM gmail_failed_messages WHERE provider_message_id='bad'"
        ).fetchone()
    assert (
        (row["tries"], row["state"]) == (3, "failed")
        and "ValueError" in row["reason"]
        and "size mismatch" not in row["reason"]
    )
    # a mail that is not in the mailbox any more (a draft that went out) is no failure; a missing attachment of one that is there is
    missing = httpx.HTTPStatusError("gone", request=httpx.Request("GET", "https://g.test"), response=httpx.Response(404))
    asked = []

    class Gone:
        def message(self, message_id):
            asked.append(message_id)
            if message_id.startswith("draft"):
                raise missing

    monkeypatch.setattr(gmail_worker, "_process_message", lambda *a, **k: (_ for _ in ()).throw(missing))
    assert gmail_worker.process_history(Gone(), "h", "u1", mailbox_id="mb", message_ids=["draft", "draft2"]) == []  # several of them hold no mail behind them
    for _ in range(2):
        with pytest.raises(httpx.HTTPStatusError):
            gmail_worker.process_history(Gone(), "h", "u1", mailbox_id="mb", message_ids=["held"])
    assert gmail_worker.process_history(Gone(), "h", "u1", mailbox_id="mb", message_ids=["held"]) == []
    assert asked == ["draft", "draft2", "held", "held", "held"]
    with db.connect() as conn:
        assert [r[0] for r in conn.execute("SELECT provider_message_id FROM gmail_failed_messages WHERE state='failed' ORDER BY 1")] == ["bad", "held"]
        assert conn.execute("DELETE FROM gmail_failed_messages WHERE state='gone'").rowcount == 2  # a trace of each, never said as unread
        conn.execute("DELETE FROM gmail_failed_messages WHERE provider_message_id='held'")
    # it is said on the page until it is read after all, or a person has looked at it
    with db.connect() as conn:
        assert len(gmail_worker.given_up(conn, "mb")) == 1 and gmail_worker.given_up(conn, "other") == []
    from app import gmail_import_jobs

    monkeypatch.setattr(gmail_import_jobs, "_read_one", lambda *a, **k: False)
    gmail_import_jobs._import_one("job", None, {"id": "mb"}, "label", None, "bad", lambda: None)
    with db.connect() as conn:
        assert len(gmail_worker.given_up(conn, "mb")) == 1  # it failed again
    monkeypatch.setattr(gmail_import_jobs, "_read_one", lambda *a, **k: True)
    gmail_import_jobs._import_one("job", None, {"id": "mb"}, "label", None, "bad", lambda: None)
    with db.connect() as conn:
        assert gmail_worker.given_up(conn, "mb") == []
        conn.execute("INSERT INTO gmail_failed_messages VALUES ('mb','bad2',3,'r','failed','2026-12-01T00:00:00Z')")
    gmail_worker.forget_failure("mb", up_to="2026-11-30T00:00:00Z")
    with db.connect() as conn:
        assert len(gmail_worker.given_up(conn, "mb")) == 1  # given up after the page was loaded: still said
    gmail_worker.forget_failure("mb", up_to="2026-12-01T00:00:00Z")
    with db.connect() as conn:
        assert gmail_worker.given_up(conn, "mb") == [] and conn.execute("SELECT state FROM gmail_failed_messages").fetchone()[0] == "seen"


def test_a_draft_that_cites_no_verified_current_evidence_cannot_be_approved(
    monkeypatch,
):
    item = query_with_question(monkeypatch)
    bare = tq.add_draft(item["id"], "Answer", [], [], "u1", "u1", True, False)
    with pytest.raises(ValueError, match="cites no verified, current evidence"):
        tq.decide(
            item["id"],
            "approve",
            "u1",
            None,
            bare["drafts"][-1]["id"],
            "u1",
            True,
            False,
            reviewer=True,
        )
    other, _ = tq.import_message(envelope("c2"), "u1", False, False)
    with pytest.raises(
        ValueError, match="cites no verified, current evidence"
    ):  # a citation that resolves to nothing is no citation
        made = tq.add_draft(
            other["id"],
            "Answer 2",
            [],
            [],
            "u1",
            "u1",
            True,
            False,
            citations=[{"evidence_id": "nothing"}],
        )
        tq.decide(
            other["id"],
            "approve",
            "u1",
            None,
            made["drafts"][-1]["id"],
            "u1",
            True,
            False,
            reviewer=True,
        )


# ---------------------------------------------------------------- reviewer's M4, M5, M1/M2, M8


def test_the_access_log_stays_on_except_for_the_one_gmail_return_line():
    import importlib.util
    import logging

    spec = importlib.util.spec_from_file_location(
        "run_under_test", Path(__file__).resolve().parents[1] / "run.py"
    )
    run = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run)
    assert "access_log=False" not in Path(run.__file__).read_text()
    logger = logging.getLogger("uvicorn.access")
    before = list(logger.filters)
    run._keep_oauth_code_out_of_the_access_log()
    added = [f for f in logger.filters if f not in before]
    try:
        keep = logging.LogRecord(
            "uvicorn.access",
            logging.INFO,
            "",
            0,
            "GET /api/documents HTTP/1.1",
            None,
            None,
        )
        drop = logging.LogRecord(
            "uvicorn.access",
            logging.INFO,
            "",
            0,
            "GET /api/technical-queries/providers/gmail/oauth/callback?code=x HTTP/1.1",
            None,
            None,
        )
        assert all(f.filter(keep) for f in added) and not any(
            f.filter(drop) for f in added
        )
    finally:
        for f in added:
            logger.removeFilter(f)


def test_the_gmail_return_is_a_same_site_post_from_the_app_page_by_the_person_who_started_it(
    monkeypatch,
):
    """Reviewer's M5 and R4: Google sends the person to a page of the APP; that page posts the code as a same-site request (so the Strict
    sign-in cookie is sent), by the person the state names."""
    on(monkeypatch)
    monkeypatch.setenv("GMAIL_CLIENT_ID", "invented-client")
    monkeypatch.setenv(
        "GMAIL_REDIRECT_URI", "http://127.0.0.1:5173/technicalQueries/gmail-return"
    )
    state = gmail_auth.start("u1").split("state=")[1].split("&")[0]
    completed = []
    monkeypatch.setattr(
        "app.api.technical_queries.gmail_auth.complete",
        lambda code, st: completed.append((code, st)) or {"id": "mb-1"},
    )
    monkeypatch.setattr("app.api.technical_queries.gmail_sync.start", lambda: None)
    body = api.OauthCompleteIn(code="code", state=state)
    other = AccessScope("someone-else", frozenset(), capabilities=frozenset({"admin"}))
    with pytest.raises(HTTPException) as refused:
        api.gmail_oauth_complete(body, other)
    assert refused.value.status_code == 403 and completed == []
    owner = AccessScope("u1", frozenset(), capabilities=frozenset({"admin"}))
    assert api.gmail_oauth_complete(body, owner) == {
        "result": "connected",
        "mailbox_id": "mb-1",
    } and completed == [("code", state)]


def test_the_gmail_return_cannot_be_completed_without_a_sign_in_and_there_is_no_get_callback_any_more(
    monkeypatch,
):
    from app import access

    on(monkeypatch)
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    client = TestClient(app)
    answer = client.post(
        "/api/technical-queries/providers/gmail/oauth/complete",
        json={"code": "c", "state": "s"},
    )
    assert (
        answer.status_code == 401
    )  # a request without the session cookie (a cross-site navigation) completes nothing
    gone = client.get(
        "/api/technical-queries/providers/gmail/oauth/callback?code=c&state=s"
    )
    assert gone.status_code in (
        404,
        405,
    )  # the one-time code never lands on a server route


def test_attachment_text_original_email_and_word_file_need_the_grant_on_the_attachment(
    monkeypatch,
):
    item = attachment_query(
        monkeypatch, "Q1 What is the minimum coating thickness for the tank?"
    )
    monkeypatch.setattr(
        "app.technical_query_questions._ask",
        lambda text: ["Q1 What is the minimum coating thickness for the tank?"],
    )
    tq.prepare_evidence(item["id"], frozenset({"att"}), "u1", True, False, "u1")
    full = tq.get(item["id"], "u1", True, False)
    assert full["attachment_context"] and full["proposed_questions"]
    reader = AccessScope("u1", frozenset({"att"}), capabilities=REVIEWER)
    blind = AccessScope("u1", frozenset(), capabilities=REVIEWER)
    assert (
        api._safe_item(full, reader)["attachment_context"] == full["attachment_context"]
    )
    hidden = api._safe_item(full, blind)
    assert (
        hidden["attachment_context"] == []
        and hidden["proposed_questions"] == []
        and hidden["proposed_question"] is None
    )
    assert hidden["attachment_text_hidden"] is True
    message = full["messages"][0]
    with db.connect() as conn:
        conn.execute(
            "UPDATE query_messages SET raw_storage_ref=? WHERE id=?",
            ("/nowhere.eml", message["id"]),
        )
    with pytest.raises(HTTPException) as no_email:
        api.download_original_query_email(item["id"], message["id"], blind)
    assert no_email.value.status_code == 403
    with pytest.raises(HTTPException) as no_word:
        api.query_response_docx(item["id"], blind)
    assert no_word.value.status_code == 403


def test_a_draft_word_file_says_ai_to_be_checked_until_a_reviewer_approves(
    monkeypatch, tmp_path
):
    from zipfile import ZipFile

    from app.technical_query_docx import render

    item = query_with_question(monkeypatch)
    drafted = tq.add_draft(item["id"], "Draft answer", [], [], "u1", "u1", True, False)
    path = render(tq.get(item["id"], "u1", True, False), tmp_path / "d.docx")
    assert "AI, to be checked" in ZipFile(path).read("word/document.xml").decode()
    assert drafted["drafts"]


def test_a_workspace_that_has_not_allowed_the_app_is_said_in_one_plain_line(
    monkeypatch,
):
    on(monkeypatch)
    monkeypatch.setenv("GMAIL_CLIENT_ID", "invented-client")
    monkeypatch.setenv("GMAIL_CLIENT_SECRET", "invented-secret")
    monkeypatch.setenv(
        "GMAIL_REDIRECT_URI", "http://127.0.0.1:5173/technicalQueries/gmail-return"
    )
    owner = AccessScope("u1", frozenset(), capabilities=frozenset({"admin"}))
    # 1. Google sends the person back with the refusal in the address; the page posts it on
    assert api.gmail_oauth_complete(
        api.OauthCompleteIn(error="admin_policy_enforced"), owner
    ) == {"result": "admin_must_allow"}
    # 2. Google refuses at the token step (a stubbed 400 answer)
    state = gmail_auth.start("u1").split("state=")[1].split("&")[0]

    class Answer:
        status_code = 400

        def json(self):
            return {
                "error": "admin_policy_enforced",
                "error_description": "raw text that must not reach the screen",
            }

        def raise_for_status(self):
            raise AssertionError("must be said in words, not raised")

    monkeypatch.setattr(httpx, "post", lambda *a, **k: Answer())
    with pytest.raises(gmail_auth.CompanyAdminMustAllow) as said:
        gmail_auth.complete("code", state)
    assert str(
        said.value
    ) == "Your company's Google admin must allow this app." and "raw text" not in str(
        said.value
    )
    state2 = gmail_auth.start("u1").split("state=")[1].split("&")[0]
    assert api.gmail_oauth_complete(
        api.OauthCompleteIn(code="code", state=state2), owner
    ) == {"result": "admin_must_allow"}


def test_the_drafts_local_model_is_the_one_every_local_answer_uses(monkeypatch):
    """Lead's note: the draft's local model must not be a model of its own: it follows the one local answer model in use
    (`answer_model_choice`: ANSWER_MODEL when the engine lists it as a model file here)."""
    from app import chat_model, model_transport

    monkeypatch.setattr(
        model_transport,
        "get_json",
        lambda *a, **k: {
            "models": [
                {"name": "invented-local-model", "size": 1_000_000, "digest": "d"}
            ]
        },
    )
    monkeypatch.setattr(settings, "answer_model", "invented-local-model")
    assert chat_model.provider("local").requested_model == "invented-local-model"
    monkeypatch.setattr(settings, "reasoning_provider", "ollama")
    assert (
        chat_model.provider(chat_model.TQ_DRAFT).requested_model
        == "invented-local-model"
    )


def test_a_chosen_document_that_is_not_a_contract_is_not_sent_and_no_consent_is_recorded(
    monkeypatch,
):
    """Reviewer's R1: the owner approved CONTRACT documents only for the Claude draft."""
    item, scope = draft_ready(monkeypatch)
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES ('datasheet-1','d.pdf',?,1,'d.pdf','ready','x')",
            ("d" * 64,),
        )
        conn.execute(
            "INSERT OR REPLACE INTO document_classification(document_id,document_role,suggested_by) VALUES ('datasheet-1','CONTRACTOR_SUBMITTAL','r')"
        )
        conn.execute(
            "INSERT INTO query_evidence(id,query_id,document_id,page_start,page_end,exact_quote,quote_hash,supersession_state,evidence_state,created_at) VALUES ('e9',?,'datasheet-1',1,1,'q','h9','current','verified','x')",
            (item["id"],),
        )
    scope = AccessScope(
        "u1", frozenset({"d1", "d2", "datasheet-1"}), capabilities=REVIEWER
    )
    monkeypatch.setattr(settings, "technical_query_draft_engine", "claude")
    monkeypatch.setattr(
        "app.answer.answer",
        lambda *a, **k: pytest.fail("nothing may be sent"),
    )
    with pytest.raises(HTTPException) as refused:
        api.generate_query_draft(
            item["id"],
            scope,
            api.GenerateDraftIn(engine="claude", document_ids=["d1", "datasheet-1"]),
        )
    # a submittal is never sent: only contracts and held standards (owner, 26 Nov 2026 23:00 PKT)
    assert "not a contract or a held standard: not sent (datasheet-1)" in str(refused.value.detail)
    from app import technical_query_claude as C

    with db.connect() as conn:
        assert C.entries(conn, item["id"]) == []


def test_the_queue_list_carries_no_attachment_text_for_anyone(monkeypatch):
    """Reviewer's R2: the list shows a fixed set of columns; the text is in the detail, behind the grant check."""
    item = attachment_query(
        monkeypatch, "Q1 What is the minimum coating thickness for the tank?"
    )
    monkeypatch.setattr(
        "app.technical_query_questions._ask",
        lambda text: ["Q1 What is the minimum coating thickness for the tank?"],
    )
    tq.prepare_evidence(item["id"], frozenset({"att"}), "u1", True, False, "u1")
    for scope in (
        AccessScope("u1", frozenset({"att"}), capabilities=REVIEWER),
        AccessScope("u1", frozenset(), capabilities=REVIEWER),
    ):
        listed = api.list_technical_queries(scope=scope)["items"]
        assert listed and set(listed[0]) <= {*api.LIST_COLUMNS, "inbox"}
        # the inbox line (23 Dec 2026) is days, states and fixed sentences only
        assert set(listed[0]["inbox"]) == set(api.InboxOut.model_fields)
        assert "coating" not in str(listed[0]["inbox"])
        assert (
            "attachment_context" not in listed[0]
            and "proposed_question" not in listed[0]
            and "extracted_question" not in listed[0]
        )
    # a query whose subject is only a number says what it asks (22 Dec 2026), and only to a person who may read its attachment
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET subject='TQ-00012', title_short=NULL WHERE id=?", (item["id"],))
    seen = api.list_technical_queries(scope=AccessScope("u1", frozenset({"att"}), capabilities=REVIEWER))["items"][0]["about"]
    hidden = api.list_technical_queries(scope=AccessScope("u1", frozenset(), capabilities=REVIEWER))["items"][0]["about"]
    assert "coating thickness" in seen and hidden is None


def test_an_outage_or_a_google_5xx_or_429_never_counts_as_a_bad_message_and_the_wait_doubles(
    monkeypatch,
):
    """Reviewer's R3: only a failure of the message itself is counted; the network and Google's own faults are retried later."""
    on(monkeypatch)
    from app import gmail_worker

    request = httpx.Request("GET", "https://gmail.googleapis.com/x")
    for error in (
        httpx.ConnectError("down", request=request),
        httpx.HTTPStatusError(
            "busy", request=request, response=httpx.Response(429, request=request)
        ),
        httpx.HTTPStatusError(
            "fault", request=request, response=httpx.Response(503, request=request)
        ),
    ):
        assert gmail_worker.is_transient(error)
    assert not gmail_worker.is_transient(ValueError("size mismatch"))
    assert not gmail_worker.is_transient(
        httpx.HTTPStatusError(
            "gone", request=request, response=httpx.Response(404, request=request)
        )
    )

    def offline(client, message_id, **kw):
        raise httpx.ConnectError("down", request=request)

    monkeypatch.setattr(gmail_worker, "_process_message", offline)
    for _ in range(5):  # far more than the three tries
        with pytest.raises(httpx.ConnectError):
            gmail_worker.process_history(
                object(), "h", "u1", mailbox_id="mb", message_ids=["m1"]
            )
    with db.connect() as conn:
        counted = conn.execute(
            "SELECT name FROM sqlite_master WHERE name='gmail_failed_messages'"
        ).fetchone()
        assert (
            counted is None
            or conn.execute("SELECT COUNT(*) FROM gmail_failed_messages").fetchone()[0]
            == 0
        )
    assert [gmail_sync.wait_seconds(n) for n in (0, 1, 2, 3, 6)] == [
        60,
        120,
        240,
        480,
        900,
    ]


# ---------------------------------------------------------------- reviewer's R6, R5: the evidence runs as a job with progress; a cut says so


def test_preparing_evidence_is_a_job_with_progress_that_waits_for_a_running_review(
    monkeypatch,
):
    item = query_with_question(monkeypatch)
    from app import technical_query_jobs as J

    hold_contract("con-a")
    hold_contract("con-b")
    monkeypatch.setattr("app.search.search", lambda q, **k: {"hits": []})
    scope = AccessScope("u1", frozenset({"con-a", "con-b"}), capabilities=REVIEWER)
    queued = api.prepare_query_evidence(item["id"], scope)
    job = queued["evidence_job"]
    assert job["state"] == "queued"
    assert (
        api.prepare_query_evidence(item["id"], scope)["evidence_job"]["id"] == job["id"]
    )  # one active job per query, not a second
    seen = []
    real_set = J._set
    monkeypatch.setattr(
        J, "_set", lambda job_id, **f: (seen.append(f), real_set(job_id, **f))[1]
    )
    # a review is running: the job says it waits, and does not start
    flags = iter([True, False])
    monkeypatch.setattr(J, "_review_running", lambda: next(flags))
    monkeypatch.setattr(J, "_stop", __import__("threading").Event())  # an app closed by an earlier test leaves the module's own one set: the wait is then skipped
    monkeypatch.setattr(J._stop, "wait", lambda s: None)
    J.run_job(job["id"])
    assert any(f.get("label") == J.WAITING_WORDS for f in seen)
    done = tq.get(item["id"], "u1", True, False)["evidence_job"]
    assert (
        done["state"] == "done"
        and done["progress_total"] == 2
        and done["progress_done"] == 1
    )  # N of M while it ran
    assert any(
        str(f.get("label", "")).startswith("searching contract 2 of 2") for f in seen
    )


def test_a_job_that_fails_says_why_and_one_left_running_by_a_stopped_server_is_marked(
    monkeypatch,
):
    item = query_with_question(monkeypatch)
    from app import technical_query_jobs as J

    scope = AccessScope("u1", frozenset(), capabilities=REVIEWER)
    job = api.prepare_query_evidence(item["id"], scope)["evidence_job"]
    monkeypatch.setattr(
        tq,
        "prepare_evidence",
        lambda *a, **k: (_ for _ in ()).throw(
            ValueError("no question could be proposed")
        ),
    )
    J.run_job(job["id"], wait_for_review=False)
    failed = tq.get(item["id"], "u1", True, False)["evidence_job"]
    assert (
        failed["state"] == "failed"
        and failed["error"] == "no question could be proposed"
    )
    other = api.prepare_query_evidence(item["id"], scope)["evidence_job"]
    with db.connect() as conn:
        conn.execute(f"UPDATE {J.TABLE} SET state='running' WHERE id=?", (other["id"],))
    assert J.recover_interrupted() == 1
    assert (
        tq.get(item["id"], "u1", True, False)["evidence_job"]["error"]
        == J.INTERRUPTED_WORDS
    )


def test_a_read_of_a_query_never_creates_the_job_table(monkeypatch):
    on(monkeypatch)
    with db.connect() as conn:
        conn.execute("DROP TABLE query_evidence_jobs")
    item, _ = tq.import_message(envelope("ro"), "u1", False, False)
    assert tq.get(item["id"], "u1", True, False)["evidence_job"] is None
    with db.connect() as conn:
        assert (
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name='query_evidence_jobs'"
            ).fetchone()
            is None
        )


def test_the_pages_not_read_and_a_cut_wording_are_said_on_the_query(monkeypatch):
    item = attachment_query(
        monkeypatch, "Q1 What is the minimum coating thickness for the tank?"
    )
    with db.connect() as conn:
        conn.execute("UPDATE documents SET page_count=75 WHERE id='att'")  # past the 60-page read (was 12 past 5; lead-4 26 Nov)
    monkeypatch.setattr("app.technical_query_questions._ask", lambda text: [])
    got = tq.prepare_evidence(item["id"], frozenset({"att"}), "u1", True, False, "u1")
    assert (
        got["attachment_reading"][0]["line"]
        == "query.pdf: pages 1 to 60 of 75 read; pages 61 to 75 were not read: the reading stops at 60 pages per attachment."
    )
    long_text = tq.propose_question("x" * (tq.MAX_PROPOSED_QUESTION + 50))
    assert long_text.endswith(tq.CUT_MARK) and "The rest of the question is in the email files." in long_text
    # never cut inside a word (the owner's Queries page, 27 Nov 2026)
    words = tq.propose_question("invented " * (tq.MAX_PROPOSED_QUESTION // 9 + 20))
    assert words.endswith("invented" + tq.CUT_MARK)


# ---------------------------------------------------------------- Lead 4: a mailbox attachment is kept OUT of the library until filed


def flagged_attachment(monkeypatch):
    """A held document that arrived as a technical-query attachment, and an ordinary library document beside it."""
    item = attachment_query(
        monkeypatch, "Q1 What is the minimum coating thickness for the tank?"
    )
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES ('lib-doc','l.pdf',?,1,'l.pdf','ready','x')",
            ("9" * 64,),
        )
    return item


def test_an_unfiled_attachment_is_in_no_scope_but_the_query_screens_can_still_read_it(
    monkeypatch,
):
    from app import access

    flagged_attachment(monkeypatch)
    scope = access.unrestricted_scope()
    assert (
        "att" not in scope.allowed_document_ids
        and "lib-doc" in scope.allowed_document_ids
    )
    assert (
        scope.query_attachment_ids == frozenset({"att"})
        and scope.may_read_attachment("att")
        and not scope.may_read("att")
    )
    with db.connect() as conn:
        assert tq.unfiled_attachment_ids(conn) == frozenset({"att"})
        # and for a signed-in person whose role holds BOTH documents: the grant tables say yes, the flag keeps one out of every scope
        conn.execute(
            "INSERT INTO roles(id,name,description,kind,created_at) VALUES ('r-x','Role X','x','discipline','2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO user_roles(user_id,role_id,granted_at) VALUES ('u1','r-x','2026-01-01T00:00:00Z')"
        )
        for d in ("att", "lib-doc"):
            conn.execute(
                "INSERT INTO document_role_access(document_id,role_id,permission,granted_at) VALUES (?,?,'read','2026-01-01T00:00:00Z')",
                (d, "r-x"),
            )
    user = access.scope_for_user("u1")
    assert user.allowed_document_ids == frozenset(
        {"lib-doc"}
    ) and user.query_attachment_ids == frozenset({"att"})
    assert user.may_read_attachment("att") and not user.may_read("att")


def test_an_unfiled_attachment_is_not_listed_searched_or_reviewed_and_is_never_on_the_approved_list(
    monkeypatch,
):
    from app import claude_approved as CA
    from app import claude_auto_approve as AA
    from app import search

    flagged_attachment(monkeypatch)
    client = TestClient(app)
    listed = {d["id"] for d in client.get("/api/documents?limit=100").json()}
    assert "lib-doc" in listed and "att" not in listed  # the library list
    from app import access

    allowed = access.unrestricted_scope().allowed_document_ids
    found = search.search(
        "coating thickness",
        limit=5,
        rerank=False,
        dense=False,
        allowed_document_ids=allowed,
    )
    assert all(
        h["document_id"] != "att" for h in found.get("hits", [])
    )  # search and Chat read only the scope's ids
    assert client.get("/api/reviews/papers/att/general").status_code in (
        403,
        404,
    )  # the review picker/page: not a paper of this scope
    with db.connect() as conn:
        row = conn.execute(
            "SELECT id, sha256, filename FROM documents WHERE id='att'"
        ).fetchone()
    assert AA._want(row, "test") is None  # no automatic route may put it on the list
    monkeypatch.setattr(
        settings, "claude_approved_list_enforced", False
    )  # even with the list not enforced the gate holds it
    with CA.carrying(["att"]):
        refused = CA.refusal()
    assert refused is not None and "technical-query attachments not filed" in refused[1]
    with CA.carrying(["lib-doc"]):
        assert (
            CA.refusal() is None or "technical-query" not in CA.refusal()[1]
        )  # an ordinary library document is not held by it


def test_filing_an_attachment_on_purpose_with_a_role_makes_it_an_ordinary_library_document(
    monkeypatch,
):
    from app import access

    item = flagged_attachment(monkeypatch)
    attachment_id = tq.get(item["id"], "u1", True, False)["messages"][0]["attachments"][
        0
    ]["id"]
    scope = AccessScope(
        "u1",
        frozenset({"att"}),
        capabilities=REVIEWER,
        query_attachment_ids=frozenset(),
    )
    unrelated = AccessScope("u1", frozenset(), capabilities=frozenset())
    with pytest.raises(HTTPException) as nobody:
        api.file_attachment_into_library(
            item["id"],
            attachment_id,
            api.FileIntoLibraryIn(role="SPECIFICATION"),
            unrelated,
        )
    assert nobody.value.status_code == 403
    done = api.file_attachment_into_library(
        item["id"], attachment_id, api.FileIntoLibraryIn(role="SPECIFICATION"), scope
    )
    assert done["messages"][0]["attachments"][0]["filed_at"]
    allowed = access.unrestricted_scope().allowed_document_ids
    assert (
        "att" in allowed
    )  # now found by search, Chat and the review list like any library document
    with db.connect() as conn:
        assert tq.unfiled_attachment_ids(conn) == frozenset()
        assert (
            conn.execute(
                "SELECT document_role FROM document_classification WHERE document_id='att'"
            ).fetchone()["document_role"]
            == "SPECIFICATION"
        )
    with pytest.raises(HTTPException) as again:
        api.file_attachment_into_library(
            item["id"],
            attachment_id,
            api.FileIntoLibraryIn(role="SPECIFICATION"),
            scope,
        )
    assert again.value.status_code == 409


def test_a_paper_the_library_already_held_is_not_hidden_by_being_attached_to_a_query(
    monkeypatch,
):
    on(monkeypatch)
    item, _ = tq.import_message(
        {**envelope("dup"), "body": "See attached.", "question": None},
        "u1",
        False,
        False,
    )
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES ('already','a.pdf',?,1,'a.pdf','ready','x')",
            ("8" * 64,),
        )
    tq.link_attachment(
        item["id"],
        item["messages"][0]["attachments"][0]["id"],
        "already",
        "u1",
        "u1",
        True,
        False,
    )
    with db.connect() as conn:
        assert "already" in tq.unfiled_attachment_ids(conn)
        tq.mark_filed(
            conn, "already", "u1"
        )  # what both upload paths do when the upload was a duplicate of a held, unflagged paper
        assert "already" not in tq.unfiled_attachment_ids(conn)


def test_with_the_feature_never_switched_on_there_is_no_flag_and_scopes_are_exactly_as_before(
    monkeypatch,
):
    from app import access

    monkeypatch.setattr(settings, "technical_queries_enabled", False)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES ('plain','p.pdf',?,1,'p.pdf','ready','x')",
            ("7" * 64,),
        )
        assert tq.unfiled_attachment_ids(conn) == frozenset()
    scope = access.unrestricted_scope()
    assert (
        "plain" in scope.allowed_document_ids
        and scope.query_attachment_ids == frozenset()
    )


# ---------------------------------------------------------------- recheck 3: S3 open the paper before filing it, S4 an upload of a held attachment files it


def test_the_query_screen_opens_an_unfiled_attachment_by_its_own_route_and_the_general_route_still_says_404(
    monkeypatch, tmp_path
):
    import pymupdf

    item = flagged_attachment(monkeypatch)
    pdf = tmp_path / "attached.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(str(pdf))
    doc.close()
    with db.connect() as conn:
        conn.execute("UPDATE documents SET stored_path=? WHERE id='att'", (str(pdf),))
    attachment_id = tq.get(item["id"], "u1", True, False)["messages"][0]["attachments"][
        0
    ]["id"]
    client = TestClient(app)
    own = client.get(
        f"/api/technical-queries/{item['id']}/attachments/{attachment_id}/original"
    )
    assert own.status_code == 200 and own.content.startswith(
        b"%PDF"
    )  # the engineer can read the paper before filing it
    assert "no-store" in own.headers["cache-control"]
    assert (
        client.get("/api/documents/att/original").status_code == 404
    )  # the general document route does not serve an unfiled attachment
    assert (
        client.get(
            f"/api/technical-queries/{item['id']}/attachments/nope/original"
        ).status_code
        == 404
    )
    reader = AccessScope(
        "u1",
        frozenset(),
        capabilities=REVIEWER,
        query_attachment_ids=frozenset({"att"}),
    )
    stranger = AccessScope("u1", frozenset(), capabilities=REVIEWER)
    assert (
        api.query_attachment_original(
            item["id"], attachment_id, _Request(), False, reader
        ).status_code
        == 200
    )
    with pytest.raises(HTTPException) as hidden:
        api.query_attachment_original(
            item["id"], attachment_id, _Request(), False, stranger
        )
    assert (
        hidden.value.status_code == 404
    )  # a person who may not read it is told nothing exists


class _Request:
    query_params: dict = {}


def test_an_ordinary_upload_of_a_file_held_as_an_unfiled_attachment_files_it_with_the_chosen_role(
    monkeypatch,
):
    from app import access

    flagged_attachment(monkeypatch)
    scope = AccessScope(
        "u1",
        frozenset(),
        capabilities=REVIEWER,
        query_attachment_ids=frozenset({"att"}),
    )
    assert tq.file_if_unfiled_attachment("att", scope, "SPECIFICATION") is True
    with db.connect() as conn:
        assert tq.unfiled_attachment_ids(conn) == frozenset()
        assert (
            conn.execute(
                "SELECT document_role FROM document_classification WHERE document_id='att'"
            ).fetchone()["document_role"]
            == "SPECIFICATION"
        )
    assert (
        "att" in access.unrestricted_scope().allowed_document_ids
    )  # the document now shows as normal
    assert (
        tq.file_if_unfiled_attachment("att", scope, "SPECIFICATION") is False
    )  # nothing left to file


def test_an_upload_by_someone_who_may_not_read_the_attachment_files_nothing(
    monkeypatch,
):
    flagged_attachment(monkeypatch)
    stranger = AccessScope("u2", frozenset(), capabilities=frozenset())
    assert tq.file_if_unfiled_attachment("att", stranger, "SPECIFICATION") is False
    with db.connect() as conn:
        assert tq.unfiled_attachment_ids(conn) == frozenset({"att"})


def test_the_upload_route_files_a_held_attachment_and_answers_with_the_document_not_awaiting_a_grant(
    monkeypatch, tmp_path
):
    """Through the real upload route: the same bytes as the held attachment are uploaded; the response carries the document."""
    from io import BytesIO

    from app import upload as upload_mod

    flagged_attachment(monkeypatch)
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM documents WHERE id='att'").fetchone()
    monkeypatch.setattr(upload_mod, "ingest", lambda *a, **k: (row, None, "att"))
    monkeypatch.setattr(
        "app.api.documents.upload_mod.ingest", lambda *a, **k: (row, None, "att")
    )
    answer = TestClient(app).post(
        "/api/documents",
        files={"file": ("q.pdf", BytesIO(b"%PDF-1.4"), "application/pdf")},
        data={"document_role": "SUPPORTING_DOCUMENT"},
    )
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert (
        body["awaiting_grant"] is False
        and body["document"]["id"] == "att"
        and body["duplicate_of"] == "att"
    )
    with db.connect() as conn:
        assert tq.unfiled_attachment_ids(conn) == frozenset()
        assert (
            conn.execute(
                "SELECT document_role FROM document_classification WHERE document_id='att'"
            ).fetchone()["document_role"]
            == "SUPPORTING_DOCUMENT"
        )
    bad = TestClient(app).post(
        "/api/documents",
        files={"file": ("q.pdf", BytesIO(b"%PDF-1.4"), "application/pdf")},
        data={"document_role": "NOPE"},
    )
    assert bad.status_code == 422


@__import__("pytest").fixture(autouse=True)
def _each_contract_on_its_own(monkeypatch):
    """These tests pin the way back of TQ_CONTRACTS_ONE_SEARCH_ENABLED: one search per contract (the default, one search over every
    contract together, is pinned in test_o14_tq_contracts_together.py)."""
    from app.config import settings

    monkeypatch.setattr(settings, "tq_contracts_one_search_enabled", False)
