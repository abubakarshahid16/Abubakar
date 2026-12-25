"""A request for advice is not a failed document question.

    "i would like to implement FEED documentation for an EPC project, can you
     please help me with that?"

was searched, refused, and reported as

    "The documents do not answer this
     the closest passages were not a credible match. Nothing was made up to
     fill the gap."

Every clause of that describes something that did not happen. The reader never
asked what a document says, so the corpus was not what fell short, and the
passages were not "the closest match" to a question about their content - they
were the closest match to a question that was not about content at all.

Refusing is right. Describing the refusal falsely is the defect, and it is the
same class of defect as an invented citation: a confident sentence about
something the system did not do.

The model these tests hold the new wording to is this project's best refusal:

    "ABAP does not appear anywhere in the indexed documents. If it is an
     abbreviation, try the full term."

Specific, honest, and it tells the reader what to try next. Its own behaviour
is asserted here unchanged, because a fix that quietly moves an existing
refusal is not a fix.
"""

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import answer as answer_mod
from app import db, fts_index, intent
from app.config import settings
from app.ingest import IngestionWorker
from app.main import app

SPEC = [
    "3.2 Abbreviations",
    "MDFT minimum dry film thickness NDFT nominal dry film thickness",
    "NACE National Association of Corrosion Engineers RAL colour definition",
    "CPS coating procedure specification CPT coating procedure test applies",
    "throughout this specification wherever the abbreviation is used in text.",
]

SYSTEM_ONE = [
    "A.1 Coating system no. 1",
    "Coating system no. 1 shall have a nominal dry film thickness of 280 um",
    "applied as three coats over blast cleaned carbon steel in atmospheric",
    "service, and the zinc rich primer shall be in accordance with ISO 12944-5",
    "before any topcoat is applied to the prepared surface of the component.",
]

#: The question from the defect report, verbatim.
ADVICE = (
    "i would like to implement FEED documentation for an EPC project, "
    "can you please help me with that?"
)


@pytest.fixture(autouse=True)
def temp_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    fts_index.ensure_schema()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    yield
    db.reset_connection()


def upload(client, blocks=(SPEC, SYSTEM_ONE)) -> str:
    path = settings.data_dir / "spec.pdf"
    doc = pymupdf.open()
    for block in blocks:
        page = doc.new_page()
        for i, line in enumerate(block):
            page.insert_text((72, 100 + i * 16), line)
    doc.save(str(path))
    doc.close()
    with open(path, "rb") as fh:
        doc_id = client.post(
            "/api/documents", files={"file": ("spec.pdf", fh, "application/pdf")}
        ).json()["document"]["id"]
    IngestionWorker().process(doc_id)
    return doc_id


def ask(client, question: str) -> dict:
    convo = client.post("/api/conversations").json()
    return client.post(
        f"/api/conversations/{convo['id']}/ask", json={"question": question}
    ).json()


def _scope() -> frozenset[str]:
    from app import search as search_mod

    return search_mod.every_document_id()


# ------------------------------------------------ the request for advice


def test_a_request_for_advice_is_classified_as_one():
    assert intent.classify(ADVICE) == intent.ADVICE_REQUEST


@pytest.mark.parametrize(
    "text",
    [
        ADVICE,
        "can you help me write a coating procedure specification for this job",
        "how do i set up a document control process for the project",
        "we need to develop a commissioning plan, please help us",
    ],
)
def test_advice_requests_are_recognised(text):
    assert intent.classify(text) == intent.ADVICE_REQUEST


def _general_model(monkeypatch, text="Start with a FEED deliverables list, then a schedule."):
    """A fake model for the GENERAL lane - never the document lane."""
    from app import chat_model

    seen = []

    def post_json(path, body, timeout):
        seen.append(body)
        return {"response": text, "model": "qwen3.5:4b", "done_reason": "stop"}

    monkeypatch.setattr(chat_model.model_transport, "post_json", post_json)
    monkeypatch.setattr(settings, "reasoning_provider", "ollama")
    return seen


def test_the_advice_reply_is_general_knowledge_and_says_so(monkeypatch):
    """CHANGED 2026-09-26 (owner order, chat redesign 2c): a request for help
    with a task is answered - from general knowledge, LABELLED as such - not
    refused. What must still hold: it is never described as a failed search."""
    seen = _general_model(monkeypatch)
    client = TestClient(app)
    upload(client)
    body = ask(client, ADVICE)
    assert seen, "the general lane was never asked"
    assert body["answer_type"] == "general"
    assert body["answer_kind"] == "general"
    assert body["used_line"].startswith("General knowledge, not from your documents")
    assert "credible match" not in body["answer"].lower()
    assert "do not answer" not in body["answer"].lower()


def test_the_advice_request_is_never_searched():
    """Nothing was retrieved, so nothing may be shown as considered. A refusal
    costs a rerank; this must cost nothing."""
    called = []
    original = answer_mod.search_mod.search
    try:
        answer_mod.search_mod.search = lambda *a, **k: called.append(1) or {}
        result = answer_mod.answer(ADVICE, allowed_document_ids=_scope())
    finally:
        answer_mod.search_mod.search = original

    assert called == [], "an advice request must not reach retrieval"
    assert result["answer_type"] == "guidance"
    assert result["retrieval_mode"] == "not_searched"
    assert result["candidates_considered"] == 0
    assert result["passages"] == []
    assert result["reason"] is None


def test_the_advice_reply_carries_no_document_evidence(monkeypatch):
    """General knowledge is never dressed as a document answer: no passages,
    no citations, no coverage, nothing that could read as a finding - even if
    the model writes a citation marker, it is removed."""
    _general_model(monkeypatch, text="Plan the FEED deliverables first [S1].")
    client = TestClient(app)
    upload(client)
    body = ask(client, ADVICE)
    assert "[S1]" not in body["answer"]
    assert body["passages"] == []
    assert body["passage"] is None
    assert body["sources"] == []
    assert body.get("coverage") is None
    assert body.get("cited") in (None, [])
    assert body["verification"] is None
    assert body["retrieval_mode"] == "not_searched"


# --------------------------------------------- what must NOT change


def test_a_polite_document_question_is_still_a_document_question():
    """The false positive that would matter most: telling a reader asking a
    fair question about their own documents that they were not asking about
    their documents. Politeness is not a task."""
    question = "can you tell me what the coating thickness is?"
    assert intent.classify(question) == intent.DOCUMENT_QUESTION

    client = TestClient(app)
    upload(client)
    body = ask(client, question)

    assert body["answer_type"] != "guidance"
    assert body["input_kind"] is None
    assert body["retrieval_mode"] != "not_searched"


@pytest.mark.parametrize(
    "text",
    [
        "what is the NDFT for coating system no. 1",
        "what does clause 5.3.2 require",
        "is a zinc rich primer required",
        "can you help me find what the spec says about the primer",
        "how should i prepare the surface before coating",
        "hi-lo alarm setpoint for the separator",
    ],
)
def test_a_real_question_is_never_classified_as_advice(text):
    """Over-classifying is the worse failure. A lookup marker anywhere vetoes
    the advice branch, however polite the wrapper around it."""
    assert intent.classify(text) == intent.DOCUMENT_QUESTION


def _no_model_reachable(monkeypatch):
    """Simulate a machine with no reachable model, so a definitional EITHER
    question ("what is ABAP") cannot be answered as general knowledge.

    Without this the two ABAP tests below pass only where no model happens to
    be reachable (a clean sandbox, CI) and fail - while spending real API
    money - on a machine with Ollama up or Claude configured, where the
    documents-first refusal is correctly followed by a labelled
    general-knowledge answer (2026-09-24 requirement)."""
    from app import chat_answers, chat_claude_first

    monkeypatch.setattr(chat_claude_first, "answer", lambda *a, **k: None)
    monkeypatch.setattr(
        chat_answers, "general",
        lambda question, **k: {"answer_type": "model_unavailable", "answer": None,
                               "reason": "no model reachable in this test"})


def test_the_unknown_term_refusal_is_unchanged(monkeypatch):
    """The refusal this fix is modelled on must still fire for its own case,
    with its own wording and its own answer_type."""
    _no_model_reachable(monkeypatch)
    client = TestClient(app)
    upload(client)
    body = ask(client, "what is ABAP")

    assert body["answer_type"] == "insufficient_evidence"
    assert body["input_kind"] is None
    assert body["answer"] is None
    reason = body["reason"]
    assert "ABAP" in reason
    assert "does not appear anywhere in the indexed documents" in reason
    assert "If it is an abbreviation, try the full term" in reason


def test_a_spec_shaped_either_question_never_reaches_general_knowledge(monkeypatch):
    """FOUND 2026-09-28, on a real machine with Claude actually configured:
    "what is the hafnium concentration limit" was classified `either`,
    reached Claude-first, and came back answered from the model's own
    training data - honestly labelled, but still a guess about a real
    engineering limit. NORTH-STAR: "never reconstruct requirements from
    model memory". See intent.is_spec_shaped.

    Must hold even when chat_claude_first is fully willing to answer -
    monkeypatched to prove it, so the test fails if the gate is ever removed
    rather than only when a real Claude key is absent."""
    from app import chat_answers, chat_claude_first

    called = []

    def _claude_first_would_have_guessed(*args, **kwargs):
        called.append("claude_first")
        return None  # the assertion below must be what fails, not a schema error

    def _general_would_have_guessed(question, **kwargs):
        called.append("general_fallback")
        return {"answer_type": "model_unavailable", "answer": None,
                "reason": "test double"}

    monkeypatch.setattr(chat_claude_first, "answer", _claude_first_would_have_guessed)
    monkeypatch.setattr(chat_answers, "general", _general_would_have_guessed)

    client = TestClient(app)
    upload(client)
    body = ask(client, "what is the hafnium concentration limit")

    assert called == [], (
        f"a spec-shaped question absent from the corpus reached {called} - "
        "the gate should have kept it on the document pipeline"
    )
    assert body["answer_type"] == "insufficient_evidence"
    assert body["answer"] is None


def test_a_spec_shaped_document_question_never_reaches_general_knowledge(monkeypatch):
    """FOUND 2026-09-29: the gate above only checked route_kind == EITHER. A
    spec-shaped question that ALSO carries a document signal ("what is the
    hafnium concentration limit in our spec" - "our spec" routes it DOCUMENT
    per intent.route rule 6, not EITHER) skipped the gate entirely and
    reached Claude-first on its own judgement whether to search - the exact
    guess the EITHER gate exists to stop, reached through the one route
    intent.py itself says must "never" be answered from general knowledge.

    Must hold even when chat_claude_first is fully willing to answer -
    monkeypatched to prove it, so the test fails if the DOCUMENT half of the
    gate is ever removed rather than only when a real Claude key is absent."""
    from app import chat_answers, chat_claude_first

    called = []

    def _claude_first_would_have_guessed(*args, **kwargs):
        called.append("claude_first")
        return None  # the assertion below must be what fails, not a schema error

    def _general_would_have_guessed(question, **kwargs):
        called.append("general_fallback")
        return {"answer_type": "model_unavailable", "answer": None,
                "reason": "test double"}

    monkeypatch.setattr(chat_claude_first, "answer", _claude_first_would_have_guessed)
    monkeypatch.setattr(chat_answers, "general", _general_would_have_guessed)

    client = TestClient(app)
    upload(client)
    question = "what is the hafnium concentration limit in our spec"
    assert intent.route(question)["kind"] == intent.DOCUMENT  # confirms this IS the DOCUMENT route
    body = ask(client, question)

    assert called == [], (
        f"a spec-shaped DOCUMENT question absent from the corpus reached {called} - "
        "the gate should have kept it on the document pipeline"
    )
    assert body["answer_type"] == "insufficient_evidence"
    assert body["answer"] is None


def test_a_definitional_either_question_is_unaffected(monkeypatch):
    """The gate above must not become a blanket EITHER refusal. "what is
    ABAP" carries no spec-shaped cue and must still reach the normal
    Claude-first / general-knowledge path exactly as before."""
    _no_model_reachable(monkeypatch)

    client = TestClient(app)
    upload(client)
    body = ask(client, "what is ABAP")

    assert body["answer_type"] == "insufficient_evidence"
    assert "ABAP" in body["reason"]


def test_the_greeting_reply_is_natural():
    """CHANGED 2026-09-26: "hi" gets a natural reply, not the old guidance
    card - and is still never searched."""
    client = TestClient(app)
    upload(client)
    body = ask(client, "hi")
    assert body["answer_type"] == "guidance"
    assert body["input_kind"] == "greeting"
    assert body["answer"].startswith("Hello!")
    assert "I answer questions about your documents" not in body["answer"]
    assert body["passages"] == []
