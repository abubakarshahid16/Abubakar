"""Follow-up of #2161 (its reviewer's findings), the Claude-first chat path. Faked Claude transport (no network), invented documents.

1. A tool's note that NAMES a document (a held or possible standard by its file name) names only one the person may read and the
   send gate does not block, and that one is declared to the gate with the request; a blocked one is counted, never named.
2. The one paper in scope carries its state ("still being read in" / "stopped"), as several selected papers do (rule 4).
3. A tool given an id that is not a paper of this turn answers "not found" with the hint to give an id from the list of papers.
4. A turn whose FIRST request the send gate refuses (a blocked paper in scope) tells the person, in a notice, that the answer
   was made on this computer."""

from __future__ import annotations

import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from app import chat_coverage, chat_tools, claude_approved, db, fts_index
from app.config import settings
from app.main import app
from tests.test_chat import temp_storage, upload  # noqa: F401 - the fixture is autouse
from tests.test_chat_claude_first import _ask, _on, _scripted, _text, _tool_use

pytestmark = pytest.mark.usefixtures("temp_storage")


@pytest.fixture(autouse=True)
def _review_schema(temp_storage):  # noqa: F811 - after the chat storage: the standards' tables
    from app import submittal_review

    submittal_review.ensure_schema()


def _sha(doc_id: str) -> str:
    return hashlib.sha256(f"invented-{doc_id}".encode()).hexdigest()


def _doc(doc_id: str, filename: str, role: str, text: str = "", **meta) -> str:
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at)
               VALUES (?,?,?,1,?,'ready',1,'2026-12-01T00:00:00Z')""",
            (doc_id, filename, _sha(doc_id), filename),
        )
        columns = ["document_id", "suggested_by", "document_role", *meta]
        values = [doc_id, "test", role, *meta.values()]
        conn.execute(
            f"INSERT INTO document_classification ({','.join(columns)}) VALUES ({','.join('?' * len(values))})",
            values,
        )
        conn.execute(
            """INSERT INTO chunks (id,document_id,filename,ordinal,page_start,page_end,section,kind,text,token_count,
               content_hash,retrievable) VALUES (?,?,?,0,1,1,NULL,'prose',?,1,?,1)""",
            (f"{doc_id}-c1", doc_id, filename, text or filename, f"h-{doc_id}"),
        )
    fts_index.index_document(doc_id)
    return doc_id


#: Invented names: a held standard (cited by its document number), a possible one (its number only in its file name), and a
#: possible one the owner marked in the block file by name.
HELD, MAYBE, BLOCKED = (
    "Invented Company Q Standard.pdf",
    "QQX-ENG-PRC-0042 Rev 3.pdf",
    "QQX-ENG-PRC-0077 Rev 1.pdf",
)


def _library():
    held = _doc("std_held", HELD, "COMPANY_STANDARD", document_number="QQX-STD-210")
    maybe = _doc("std_maybe", MAYBE, "COMPANY_STANDARD")
    blocked = _doc("std_blocked", BLOCKED, "COMPANY_STANDARD")
    sub = _doc(
        "sub_1", "invented-sheet.pdf", "CONTRACTOR_SUBMITTAL",
        text="Per QQX-STD-210, QQX-ENG-PRC-0042 Rev 3 and QQX-ENG-PRC-0077 Rev 1.",
    )  # fmt: skip
    (settings.data_dir / claude_approved.BLOCK_FILE_NAME).write_text(
        json.dumps({"blocked_names": ["QQX-ENG-PRC-0077"]})
    )
    return sub, held, maybe, blocked


# ------------------------------------------------------------------ 1. a note names only what it may, and declares it


def test_the_cited_standards_note_names_only_documents_it_may_and_says_it_names_them():
    sub, held, maybe, blocked = _library()
    run = chat_tools.run_list_cited_standards(
        {"document_id": sub},
        allowed_document_ids=frozenset({sub, held, maybe, blocked}),
    )
    assert (
        f"held ({HELD})" in run.note
        and f"possible match, engineer to confirm ({MAYBE})" in run.note
    )
    assert BLOCKED not in run.note and "QQX-ENG-PRC-0077" not in run.note, run.note
    assert "1 more held or possible standard(s) not named here" in run.note
    assert set(run.named_documents) == {
        sub,
        held,
        maybe,
    }  # every document the note names, and no other
    assert blocked not in {s["document_id"] for s in run.sources_added}


def test_a_standard_the_person_may_not_read_is_never_named():
    sub, held, maybe, _blocked = _library()
    run = chat_tools.run_list_cited_standards(
        {"document_id": sub}, allowed_document_ids=frozenset({sub, held})
    )
    assert MAYBE not in run.note and maybe not in run.named_documents


def test_only_a_document_of_the_turn_that_is_not_blocked_may_be_named():
    sub, held, maybe, blocked = _library()
    scope = frozenset({sub, held, blocked})
    assert chat_tools.nameable(
        {sub, held, maybe, blocked, "doc_absent"}, allowed_document_ids=scope
    ) == {sub, held}


def test_a_block_file_that_cannot_be_read_names_no_standard(monkeypatch):
    sub, held, maybe, blocked = _library()
    (settings.data_dir / claude_approved.BLOCK_FILE_NAME).write_text("{not json")
    run = chat_tools.run_list_cited_standards(
        {"document_id": sub},
        allowed_document_ids=frozenset({sub, held, maybe, blocked}),
    )
    assert HELD not in run.note and MAYBE not in run.note and BLOCKED not in run.note
    assert "3 more held or possible standard(s) not named here" in run.note


def _watched(monkeypatch, payloads, seen):
    """Each request records its body and what the send gate was told it carries at that moment."""
    from app import reasoning_provider as rp
    from tests.test_chat_pr1_model_lane import _stream_events

    n = {"i": 0}

    def send(url, *, headers, body, timeout, cancel=None):
        seen.append((json.dumps(body), claude_approved.carried()))
        i = min(n["i"], len(payloads) - 1)
        n["i"] += 1
        yield from _stream_events(payloads[i])

    real = rp.ClaudeProvider
    monkeypatch.setattr(
        rp, "get_provider",
        lambda role="reasoning", *, step=None: real(settings.claude_reasoning_model, step=step, stream_transport=send),
    )  # fmt: skip


def test_a_standard_the_note_names_is_declared_before_the_request_that_carries_its_name(
    monkeypatch, tmp_path
):
    """Automatic, whole-library scope (no paper picked), the owner's list enforced and the four papers on it: the file name of a
    possible standard reaches Claude only on a request that declares that document; a blocked one's name never reaches it."""
    _on(monkeypatch, tmp_path)
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    sub, held, maybe, blocked = _library()
    claude_approved.list_path().write_text(json.dumps({"documents": [
        {"sha256": _sha(d), "status": "approved", "source": "owner"} for d in (sub, held, maybe, blocked)]}))  # fmt: skip
    # a small test library would otherwise be listed as "selected papers" in the first message
    monkeypatch.setattr(chat_coverage, "selected_block", lambda _ids: "")
    monkeypatch.setattr(chat_coverage, "one_paper_block", lambda _ids: "")
    monkeypatch.setattr(
        chat_tools, "_cited_standard_sources", lambda *a, **k: []
    )  # the note is what the model reads
    seen: list = []
    _watched(
        monkeypatch,
        [
            _tool_use("list_cited_standards", {"document_id": sub}),
            _text("It cites three standards."),
        ],
        seen,
    )
    client = TestClient(app)
    convo = client.post("/api/conversations").json()["id"]
    _ask(client, convo, "which standards does the sheet cite", tier="generated")
    assert len(seen) == 2, (
        seen
    )  # the request after the tool went out: the gate let the declared documents through
    body, carried = seen[1]
    assert (
        MAYBE in body and carried is not None and maybe in carried and held in carried
    )
    assert all(BLOCKED not in b for b, _c in seen), (
        "a blocked standard's file name reached the Claude transport"
    )


def _approve(*ids):
    claude_approved.list_path().write_text(
        json.dumps(
            {
                "documents": [
                    {"sha256": _sha(d), "status": "approved", "source": "owner"}
                    for d in ids
                ]
            }
        )
    )


def _automatic_whole_library(monkeypatch, tmp_path):
    _on(monkeypatch, tmp_path)
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    # a small test library would otherwise be listed as "selected papers" in the first message
    monkeypatch.setattr(chat_coverage, "selected_block", lambda _ids: "")
    monkeypatch.setattr(chat_coverage, "one_paper_block", lambda _ids: "")


def _ask_cited(monkeypatch, sub, seen):
    _watched(
        monkeypatch,
        [
            _tool_use("list_cited_standards", {"document_id": sub}),
            _text("It cites standards."),
        ],
        seen,
    )
    client = TestClient(app)
    convo = client.post("/api/conversations").json()["id"]
    return _ask(client, convo, "which standards does the sheet cite", tier="generated")


def test_with_passages_the_dropped_note_declares_nothing_so_an_unapproved_possible_standard_never_stops_the_turn(
    monkeypatch, tmp_path
):
    """Review of #2162 (A, must fix): the sheet's own citation line comes back as a passage, so the note is not handed over; a
    possible standard named only in that note was declared anyway and the approved list refused the next request."""
    _automatic_whole_library(monkeypatch, tmp_path)
    maybe = _doc("std_maybe", MAYBE, "COMPANY_STANDARD")
    sub = _doc(
        "sub_1",
        "invented-sheet.pdf",
        "CONTRACTOR_SUBMITTAL",
        text="Pumps per API 610 and QQX-ENG-PRC-0042 Rev 3.",
    )
    _approve(sub)  # the sheet only: the possible standard is not approved
    run = chat_tools.run_list_cited_standards(
        {"document_id": sub}, allowed_document_ids=frozenset({sub, maybe})
    )
    assert (
        run.sources_added and maybe in run.named_documents
    )  # the premise: passages, and a note naming the standard
    seen: list = []
    body = _ask_cited(monkeypatch, sub, seen)
    assert len(seen) == 2, body  # the request after the tool went out
    assert maybe not in (seen[1][1] or ()) and MAYBE not in seen[1][0]
    assert body.get("answer_type") != "model_unavailable" and "It cites standards" in (
        body.get("answer") or ""
    ), body


def test_without_passages_only_a_standard_the_gate_lets_through_is_named_and_the_other_is_counted(
    monkeypatch, tmp_path
):
    """Review of #2162 (A, should fix): with no passages the note is what leaves; one approved and one unapproved possible
    standard: the turn answers, the approved one is named (and declared), the other is counted."""
    _automatic_whole_library(monkeypatch, tmp_path)
    ok = _doc("std_ok", MAYBE, "COMPANY_STANDARD")
    other = _doc("std_other", "QQX-ENG-PRC-0091 Rev 2.pdf", "COMPANY_STANDARD")
    sub = _doc(
        "sub_1",
        "invented-sheet.pdf",
        "CONTRACTOR_SUBMITTAL",
        text="Per QQX-ENG-PRC-0042 Rev 3 and QQX-ENG-PRC-0091 Rev 2.",
    )
    _approve(sub, ok)
    seen: list = []
    body = _ask_cited(monkeypatch, sub, seen)
    assert len(seen) == 2, body
    sent, carried = seen[1]
    assert MAYBE in sent and ok in (carried or ())
    assert "QQX-ENG-PRC-0091 Rev 2.pdf" not in sent and other not in (carried or ())
    assert "1 more held or possible standard(s) not named here" in sent
    assert body.get("answer_type") != "model_unavailable" and "It cites standards" in (
        body.get("answer") or ""
    ), body


# ------------------------------------------------------------------ 2. the one paper in scope carries its state


@pytest.mark.parametrize(
    ("status", "words"),
    [("extracting", "still being read in: do not open it"), ("stopped", "stopped: read it again first; do not open it"),
     ("ready", "ready")],
)  # fmt: skip
def test_the_one_paper_in_scope_says_its_state(status, words):
    doc = _doc("paper_1", "invented-paper.pdf", "CONTRACTOR_SUBMITTAL")
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status = ? WHERE id = ?", (status, doc))
    line = chat_coverage.one_paper_block(frozenset({doc}))
    assert (
        line.startswith("THE PAPER IN SCOPE")
        and f"- {doc}: invented-paper.pdf (1 pages; {words})" in line
    )


# ------------------------------------------------------------------ 3. "not found" with the hint


def test_an_id_that_is_not_a_paper_of_the_turn_gets_the_hint_only_when_papers_are_listed():
    doc = _doc("paper_1", "invented-paper.pdf", "CONTRACTOR_SUBMITTAL")
    scope = frozenset({doc})
    for tool in ("read_document", "get_datasheet_fields", "list_cited_standards"):
        listed, _ = chat_tools.dispatch(tool, {"document_id": "invented guess.pdf"}, allowed_document_ids=scope,
                                        pages_used=[], papers_listed=True)  # fmt: skip
        assert (
            listed.note
            == chat_tools.NOT_FOUND_LISTED
            == "not found: give the id from the list of papers"
        )
        bare, _ = chat_tools.dispatch(
            tool,
            {"document_id": "invented guess.pdf"},
            allowed_document_ids=scope,
            pages_used=[],
        )
        assert bare.note == "not found"
    page, _ = chat_tools.dispatch("look_at_page", {"document_id": "invented guess.pdf", "page": 1},
                                  allowed_document_ids=scope, pages_used=[], papers_listed=True)  # fmt: skip
    assert page.note == chat_tools.NOT_FOUND_LISTED


def test_the_model_reads_the_hint_after_a_guessed_name(monkeypatch, tmp_path):
    _on(monkeypatch, tmp_path)
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    client = TestClient(app)
    doc = upload(client)
    calls: list = []
    _scripted(monkeypatch, [
        _tool_use("read_document", {"document_id": "invented drawing pages 1-9.pdf"}),
        _text("Please tell me which paper."),
    ], calls)  # fmt: skip
    convo = client.post("/api/conversations").json()["id"]
    _ask(
        client,
        convo,
        "what is this document about",
        document_ids=[doc],
        model="claude",
        tier="generated",
    )
    assert len(calls) == 2
    told = json.dumps(calls[1]["messages"][-1])
    assert "not found: give the id from the list of papers" in told


# ------------------------------------------------------------------ 4. an honest notice when the first request is refused


def _blocked_paper(client) -> str:
    doc = upload(client)
    with db.connect() as conn:
        sha = conn.execute(
            "SELECT sha256 FROM documents WHERE id = ?", (doc,)
        ).fetchone()[0]
    (settings.data_dir / claude_approved.BLOCK_FILE_NAME).write_text(
        json.dumps({"blocked_sha256": [sha]})
    )
    return doc


@pytest.mark.parametrize(
    "chosen", [{"model": "claude", "document_ids": True}, {"document_id": True}]
)
def test_a_refused_first_request_tells_the_person_claude_was_not_used(
    monkeypatch, tmp_path, chosen
):
    """The local pipeline found nothing to answer with (provider None): the notice says Claude was not used and why, once, and
    never "made on this computer" (nothing was made)."""
    _on(monkeypatch, tmp_path)
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    client = TestClient(app)
    doc = _blocked_paper(client)
    calls: list = []
    _scripted(monkeypatch, [_text("It is about a coating system.")], calls)
    extra = {
        k: ([doc] if k == "document_ids" else doc if k == "document_id" else v)
        for k, v in chosen.items()
    }
    convo = client.post("/api/conversations").json()["id"]
    body = _ask(client, convo, "what is this document about", tier="generated", **extra)
    assert calls == [], "the first request was expected to be refused by the send gate"
    said = " ".join(
        [str(body.get("provider_note") or ""), *map(str, body.get("notices") or [])]
    )
    assert body.get("provider") is None and not body.get("answer"), body  # the premise
    assert said.count("Claude was not used") == 1, said
    assert (
        "not approved for the cloud model" in said
        and "made on this computer" not in said
    ), said
    assert "answered locally" not in said, said


def _said(body) -> str:
    return " ".join(
        [str(body.get("provider_note") or ""), *map(str, body.get("notices") or [])]
    )


def test_no_notice_when_claude_answered(monkeypatch, tmp_path):
    _on(monkeypatch, tmp_path)
    client = TestClient(app)
    doc = upload(client)
    _scripted(monkeypatch, [_text("Hi there! Ask me anything about your documents.")])
    convo = client.post("/api/conversations").json()["id"]
    body = _ask(client, convo, "What is a gate valve?", document_ids=[doc], model="claude")
    assert body.get("provider") == "claude", body  # the premise: Claude wrote it
    assert "Claude was not used" not in _said(
        body
    ) and "made on this computer" not in _said(body)


def test_no_notice_on_a_local_only_turn(monkeypatch, tmp_path):
    _on(monkeypatch, tmp_path)
    client = TestClient(app)
    doc = upload(client)
    calls: list = []
    _scripted(monkeypatch, [_text("never asked")], calls)
    convo = client.post("/api/conversations").json()["id"]
    body = _ask(
        client,
        convo,
        "what is this document about",
        document_ids=[doc],
        model="local",
        tier="generated",
    )
    assert calls == []  # the premise: Claude was never asked
    assert "Claude was not used" not in _said(
        body
    ) and "made on this computer" not in _said(body)


def test_the_notice_rule():
    from app import chat_model

    why = (
        chat_model.fallback_words(None)
        or "a document here is not approved for the cloud model"
    )
    local = {"provider": "ollama", "answer": "An answer."}
    assert chat_model.fallback_notice(local, why) == (
        f"Claude was not used for this answer ({why}); it was made on this computer."
    )
    assert (
        chat_model.fallback_notice(local, None) is None
    )  # Claude was not tried (Local only)
    assert (
        chat_model.fallback_notice({**local, "provider_note": "said already"}, why)
        is None
    )  # never twice
    assert (
        chat_model.fallback_notice({"provider": "claude", "answer": "An answer."}, why)
        is None
    )  # Claude wrote it
    for nothing in (
        {"provider": None, "answer": None},
        {"answer": None},
        {"provider": "ollama", "answer": None},
    ):
        said = chat_model.fallback_notice(nothing, why)
        assert (
            said == f"Claude was not used for this question ({why})."
            and "made on this computer" not in said
        )


def test_the_reason_words_do_not_repeat_where_the_answer_was_made():
    from app import chat_model, claude_host, claude_spend

    for exc in (
        claude_spend.DocumentNotApproved(claude_approved.NOT_APPROVED, "1 of 1"),
        claude_host.HostRefused(
            "claude_mcp: the connected Claude app did not answer in time"
        ),
    ):
        assert "answered locally" not in chat_model.fallback_words(exc)
    app_refused = claude_spend.DocumentNotApproved(
        claude_approved.NOT_APPROVED, "1 of 1"
    )
    app_refused.app_words = "x"
    assert "answered locally" not in chat_model.fallback_words(app_refused)
