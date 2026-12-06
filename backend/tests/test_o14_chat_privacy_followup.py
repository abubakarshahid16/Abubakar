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
def test_a_refused_first_request_tells_the_person_the_answer_was_made_on_this_computer(
    monkeypatch, tmp_path, chosen
):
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
    assert said.strip(), f"no notice at all: {body}"
    assert "made on this computer" in said, said
