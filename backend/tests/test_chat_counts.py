"""Owner's item 8 (2 Dec 2026): count questions in Chat are answered from the app's own records, by code, before any model, on both
engines (`chat_counts`). Invented documents, queries and reviews only; no model, no network.

  K1 each kind and the total: documents (the Documents page's own count), standards (company + unroled public), contracts (role or
     recorded kind), specifications, submittals, recorded kinds with their boundary, TQ / CFC / total queries, reviews and signed;
  K2 technical-query attachments nobody filed are kept apart and said apart, never counted as documents (the owner's "628 + 55");
  K3 a document the person may not read is never counted and never named;
  K4 both engines give the same answer from the records, and Claude is never asked (it never says it cannot count);
  K5 no text leaves: the answer is counts only, no document name and no page text; the reader is told how it was counted;
  K6 a content question ("how many standards cover hydrotesting") is not a count: it goes to the documents.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import access, chat_counts, db, technical_queries
from app.config import settings
from app.main import app

NOW = "2026-12-02T00:00:00Z"


@pytest.fixture(autouse=True)
def storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "counts.sqlite")
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_DISABLED)
    db.reset_connection()
    db.init_db()
    yield
    app.dependency_overrides.clear()
    db.reset_connection()


def doc(
    doc_id: str,
    *,
    role: str | None = None,
    kind: str | None = None,
    number: str | None = None,
    status: str = "ready",
    name: str | None = None,
) -> None:
    with db.connect() as conn:
        conn.execute("INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at) "
                     "VALUES (?,?,?,1,?,?,1,?)", (doc_id, name or f"INV-{doc_id}.pdf", f"sha-{doc_id}", f"{doc_id}.pdf", status, NOW))  # fmt: skip
        conn.execute("INSERT INTO pages (document_id,page_no,text,char_count,batch_no) VALUES (?,1,?,?,0)",
                     (doc_id, f"secret page words of {doc_id}", 20))  # fmt: skip
        if role or number:
            conn.execute("INSERT INTO document_classification (document_id,document_role,document_number,suggested_by) "
                         "VALUES (?,?,?,'rules')", (doc_id, role, number))  # fmt: skip
        if kind:
            conn.execute(
                "INSERT INTO document_kinds (document_id,kind,state,routed_at) VALUES (?,?,'suggested',?)",
                (doc_id, kind, NOW),
            )


@pytest.fixture
def library(monkeypatch):
    doc("ctr1", role="CONTRACT_DOCUMENT", name="Schedule Z - ctr1.pdf")
    doc("ctr2", kind="contract")  # no role: recorded as a contract
    doc("std1", role="COMPANY_STANDARD", number="INV-STD-100")
    doc("pub1", number="ISO 99999")  # an unroled public standard
    doc("spec1", role="SPECIFICATION")
    doc("sub1", role="CONTRACTOR_SUBMITTAL", kind="datasheet")
    doc("proc1", kind="procedure", status="processing")
    doc(
        "hidden", role="COMPANY_STANDARD", number="INV-STD-999"
    )  # outside the person's grants
    doc("att1")  # a technical-query attachment nobody filed
    doc("att2")
    # technical queries: two TQs, one CFC; one of the TQs is someone else's
    monkeypatch.setattr(settings, "technical_queries_enabled", True)
    technical_queries.ensure_schema()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO users (id, email, display_name, password_hash, created_at) VALUES "
            "('u1','u1@invented.test','u1','x',?), ('u2','u2@invented.test','u2','x',?)",
            (NOW, NOW),
        )
        for qid, owner, ref in (
            ("q1", "u1", "TQ"),
            ("q2", "u1", "CFC"),
            ("q3", "u2", "TQ"),
        ):
            conn.execute("INSERT INTO technical_queries (id, owner_user_id, subject, status, received_at, created_at, updated_at, ref_type) "
                         "VALUES (?,?,?,'received',?,?,?,?)", (qid, owner, f"invented subject {qid}", NOW, NOW, NOW, ref))  # fmt: skip
    # general reviews: two of a readable paper (one signed), one of the hidden paper
    from app import aim_review_face, aim_review_store

    aim_review_store.ensure_schema()
    with db.connect() as conn:
        for run, paper, status in (
            ("r1", "sub1", "done"),
            ("r2", "sub1", "running"),
            ("r3", "hidden", "done"),
        ):
            conn.execute(f"INSERT INTO {aim_review_store.RUNS} (run_id, paper_document_id, status, created_at) VALUES (?,?,?,?)",
                         (run, paper, status, NOW))  # fmt: skip
    monkeypatch.setattr(
        aim_review_face,
        "signoff_state",
        lambda conn, run_id: "signed" if run_id in ("r1", "r3") else "not_signed",
    )
    return frozenset({"ctr1", "ctr2", "std1", "pub1", "spec1", "sub1", "proc1"})


def count(question: str, allowed, **kw) -> str:
    out = chat_counts.answer(question, allowed_document_ids=allowed, **kw)
    assert out is not None, question
    return out["answer"]


# ------------------------------------------------------------------ K1, K3


def test_k1_k3_each_kind_and_the_total_and_nothing_outside_the_grants(library):
    allowed = library
    assert count("how many documents do we have in total?", allowed).startswith(
        "7 documents you may open; 1 of them is still being read or could not be read."
    )
    assert count("total documents", allowed).startswith("7 documents you may open")
    assert count("how many standards", allowed) == (
        "2 standards you may open: 1 company standard and 1 public standard held with no role recorded."
    )
    assert count("how many contracts are there?", allowed).startswith(
        "2 contract documents you may open"
    )
    assert count("number of specifications", allowed).startswith(
        "1 specification you may open"
    )
    assert count("how many contractor submittals", allowed).startswith(
        "1 contractor submittal you may open"
    )
    procedures = count("how many procedures", allowed)
    assert procedures.startswith("1 document you may open is recorded as procedures.")
    # the count's boundary (rule 4). Owner C.6: the kind is the one answer (`document_register_list.kinds`): the register type and
    # the role decide it too, so only the 1 paper nothing has typed is "no recorded kind" (it was 4 when only the kind reader counted)
    assert "1 document you may open has no recorded kind yet" in procedures
    assert count("how many datasheets", allowed).startswith(
        "1 document you may open is recorded as datasheets."
    )
    assert count("how many TQs and CFCs", allowed, user_id="u1") == (
        "1 TQ you may see (your own or assigned to you; an administrator sees all), of 2 technical queries.\n"
        "1 CFC you may see (your own or assigned to you; an administrator sees all), of 2 technical queries."
    )
    assert count("how many technical queries", allowed, user_id="u1").startswith(
        "2 technical queries you may see"
    )
    assert count("how many queries", allowed, is_admin=True).startswith(
        "3 technical queries you may see"
    )  # an administrator
    assert count("how many reviews", allowed) == (
        "2 reviews of the papers you may open: 1 finished, 1 of them signed; 1 not finished (running, stopped or failed)."
    )
    assert count("how many reviews are signed?", allowed).startswith(
        "1 signed review of the papers you may open"
    )
    # the hidden standard, its review and its name: never counted, never named
    everything = " ".join(
        count(q, allowed, is_admin=True)
        for q in ("how many documents", "how many standards", "how many reviews")
    )
    assert "hidden" not in everything and "INV-STD-999" not in everything


# ------------------------------------------------------------------ K2


def test_k2_query_attachments_are_kept_apart_and_the_total_is_the_documents_pages_own(
    library,
):
    """The Documents page counts `X-Total-Count` over the person's scope (`api.documents.list_documents`); attachments nobody filed
    are outside it (`access`). The chat's total is the same number, and the attachments are said apart."""
    with db.connect() as conn:
        conn.execute("INSERT INTO query_messages (id, query_id, provider, provider_message_id, from_address, to_addresses, "
                     "cc_addresses, subject, body, received_at, created_at) "
                     "VALUES ('m1','q1','gmail','pm1','someone@invented.test','[]','[]','s','b',?,?)", (NOW, NOW))  # fmt: skip
        for n, d in enumerate(("att1", "att2")):
            conn.execute("INSERT INTO query_attachments (id, message_id, filename, media_type, size_bytes, document_id, created_at) "
                         "VALUES (?,'m1',?,'application/pdf',1,?,?)", (f"a{n}", f"{d}.pdf", d, NOW))  # fmt: skip
    scope = access.unrestricted_scope()
    assert scope.query_attachment_ids == frozenset({"att1", "att2"})
    page = TestClient(app).get("/api/documents?limit=1")
    total = int(page.headers["X-Total-Count"])
    said = count(
        "how many documents",
        scope.allowed_document_ids,
        query_attachment_ids=scope.query_attachment_ids,
    )
    assert said.startswith(f"{total} documents you may open")
    assert (
        total == 8
    )  # the seven readable ones and the hidden one (no grants narrow this scope), never the two attachments
    assert (
        "2 technical-query attachments you may see are kept apart and not counted (not filed into the library)."
        in said
    )


# ------------------------------------------------------------------ K4, K5


@pytest.mark.parametrize("model", ["local", "claude"])
def test_k4_k5_both_engines_answer_from_the_records_and_nothing_is_sent(
    library, model, monkeypatch
):
    from app import chat_claude_first, chat_model

    asked_a_model = []
    monkeypatch.setattr(
        chat_claude_first,
        "answer",
        lambda *a, **k: asked_a_model.append("claude-first"),
    )
    monkeypatch.setattr(
        chat_model, "generate", lambda *a, **k: asked_a_model.append("generate")
    )
    app.dependency_overrides[access.current_scope] = lambda: access.AccessScope(user_id=None, allowed_document_ids=library,
                                                                                unrestricted=True)  # fmt: skip
    client = TestClient(app)
    conversation = client.post("/api/conversations", json={}).json()["id"]
    body = client.post(
        f"/api/conversations/{conversation}/ask",
        json={"question": "total documents", "model": model},
    ).json()
    assert asked_a_model == []  # answered before any model, on both engines
    assert body["answer_type"] == "metadata" and body["answer"].startswith(
        "7 documents you may open"
    )
    assert body["reason"] == chat_counts.REASON
    assert "cannot" not in body["answer"].lower() and not body.get("passages")
    text = json.dumps(body)
    assert (
        "secret page words" not in text and "INV-" not in text
    )  # counts only: no page text, no document name


# ------------------------------------------------------------------ K6


@pytest.mark.parametrize("question", [
    "how many standards cover hydrotesting",  # content: for the documents
    "how many bolts does the flange need",  # no record named
    "what is the total pressure",
    "how many queries are waiting for evidence",  # the records' own answer (chat_records)
    "which standards are loaded?",  # a list: the library's list answer
])  # fmt: skip
def test_k6_a_question_that_is_not_a_pure_count_is_not_answered_here(question):
    assert chat_counts.asked(question) is None


# ------------------------------------------------------------------ review of bdc422da: a narrowing word is never dropped


@pytest.mark.parametrize("question", [
    "how many open queries",  # open: not every query
    "how many documents were uploaded today",  # a day: not the total
    "how many contractor documents",  # a party: not the total
    "how many documents are in this contract",  # in THIS paper: not the library
    "how many standards are in this review",  # in THIS review: not the library
    "how many standards 610",  # a number: not a plain count of standards
    "how many documents so far",
    "how many documents ever",
    "how many queries currently",
])  # fmt: skip
def test_r_a_narrowed_count_is_never_answered_as_the_total(question):
    assert chat_counts.asked(question) is None


def test_r_company_and_public_standards_are_counted_apart_exactly(library):
    assert (
        count("how many company standards", library)
        == "1 company standard you may open (by the role recorded for each)."
    )
    assert (
        count("how many public standards", library)
        == "1 public standard you may open (held with no role recorded)."
    )


@pytest.mark.parametrize(
    "question",
    [
        "how many standards in the contract",  # a count INSIDE one paper: what it holds, not the library
        "how many standards are cited by the review",
        "how many standards does the contract hold",  # what one paper holds (review of #2105)
        "how many standards do the contracts hold",
        "how many documents were uploaded on 2 December",
        "how many documents in december",
    ],
)
def test_r_the_one_shared_narrowing_list_falls_through_here_and_in_the_library_count(question):
    """`chat_counts` reads the library count's own list (`corpus.narrowed`), so the two can never drift (review of #2093/#2097)."""
    from app import corpus

    assert corpus.narrowed(question) or corpus.inventory_question(question) is None
    assert chat_counts.asked(question) is None and corpus.inventory_question(question) is None


@pytest.mark.parametrize(
    "question,subject",
    [
        ("total number of the documents", "documents"),
        ("how many of the specifications are there", "specifications"),
        ("how many of our standards do we hold", "standards"),
    ],
)
def test_r_a_whole_library_count_phrased_with_of_still_counts(question, subject):
    """'of the documents' is the whole library, not one paper (review of #2105): never narrowed, still counted."""
    from app import corpus

    assert not corpus.narrowed(question)
    assert chat_counts.asked(question).subjects == (subject,)


# ------------------------------------------------------------------ live walk of release d17e373a: code never guesses the kind meant


@pytest.mark.parametrize(
    "question",
    [
        "how many documents with one figure",  # review of #2287: words beside the noun are content, never stripped
        "how many drawings with two figures",
        "how many contract documents with 2 lines",
        "how many standards with one line",
        "how many standards and contracts do we hold? answer in one sentence",
    ],
)
def test_w_a_count_with_more_words_is_no_whole_library_count(question):
    """The count trigger stays strict: a question with words beyond the count is answered normally, never as a library total."""
    from app import corpus

    assert chat_counts.asked(question) is None and corpus.inventory_question(question) is None


def test_w_a_content_question_naming_several_kinds_gets_no_count_of_the_first_kind(library, monkeypatch):
    """Live walk: 'how many standards and contract documents do we hold? Answer in one sentence.' was answered with the standards'
    count alone, the first kind named. Such a question now goes to the normal answer with no code count beside it."""
    from app import answer as answer_mod

    asked = []
    monkeypatch.setattr(answer_mod, "_answer_from_documents",
                        lambda *a, **k: asked.append(a[0]) or {"answer_type": "generated", "answer": "invented"})  # fmt: skip
    q = "how many standards and contracts do we hold? answer in one sentence"
    out = answer_mod.answer(q, allowed_document_ids=library)
    assert asked == [q] and "corpus" not in out
    # one kind with content keeps its count beside the documents' answer, as before
    out = answer_mod.answer("how many standards cover hydrotesting", allowed_document_ids=library)
    assert out["corpus"]["role"] == "COMPANY_STANDARD" and out["corpus"]["qualified"] is True


def test_w_every_answer_names_its_engine_from_the_servers_record_and_a_reopened_turn_keeps_it(library):
    """Live walk of release d17e373a: no answer said which engine wrote it. A count is written by code (no AI model), and a
    reopened conversation says the same."""
    app.dependency_overrides[access.current_scope] = lambda: access.AccessScope(user_id=None, allowed_document_ids=library,
                                                                                unrestricted=True)  # fmt: skip
    client = TestClient(app)
    conversation = client.post("/api/conversations", json={}).json()["id"]
    body = client.post(f"/api/conversations/{conversation}/ask", json={"question": "total documents", "model": "local"}).json()
    assert body["engine"]["kind"] == "code" and body["engine"]["model"] is None
    reopened = client.get(f"/api/conversations/{conversation}").json()
    assert [m["engine"]["kind"] for m in reopened["messages"] if m["role"] == "assistant"] == ["code"]


@pytest.mark.parametrize(
    "record,kind,words",
    [
        ({"model": "inv-local:9b", "provider": "ollama"}, "local", "the AI on this computer (inv-local:9b)"),
        ({"model": "claude (through MCP) inv-model", "provider": "claude"}, "claude_app",
         "Claude (inv-model) through the Claude app"),
        ({"model": "claude (through MCP)", "provider": "claude"}, "claude_app", "Claude (model not recorded) through the Claude app"),
        ({"model": "claude (through MCP; model not reported)", "provider": "claude"}, "claude_app",
         "Claude (model not recorded) through the Claude app"),
        ({"model": "claude-inv-1", "provider": "claude"}, "claude_api", "Claude (claude-inv-1) through the Claude API"),
        # no model and no lane in the record: no lane is claimed (MR23, 16 Dec 2026: this read as the paid API when the app ran)
        ({"provider": "claude"}, "claude", "Claude (model not recorded; route not recorded)"),
        ({"provider": "claude", "lane": "claude_app"}, "claude_app", "Claude (model not recorded) through the Claude app"),
        ({"answer_type": "generated", "provider": "ollama"}, "local", "the AI on this computer (model not recorded)"),
        ({"provider": "ollama"}, "code", "code, from your library's records (no AI)"),
    ],
)
def test_w_the_engine_is_the_model_the_server_called_never_the_choice_box(record, kind, words):
    from app import chat_presentation

    got = chat_presentation.engine(record)
    assert (got["kind"], got["words"]) == (kind, words)


def test_w_contract_documents_is_one_kind_not_every_document():
    from app import corpus

    assert corpus.named_roles("how many standards and contract documents") == ["COMPANY_STANDARD", "CONTRACT_DOCUMENT"]
    assert corpus.named_roles("how many documents and standards") == [None, "COMPANY_STANDARD"]


def test_a_number_on_the_list_of_test_queries_is_not_counted(library, monkeypatch):
    """27 Dec 2026: Chat said 149 queries where every page said 144: it did not read the number the list names."""
    import json

    from app import technical_query_records

    monkeypatch.setattr(technical_query_records, "_read", (None, {}))
    monkeypatch.setattr(technical_query_records, "_tests", set())
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET ref_number='90001' WHERE id='q2'")
    (settings.data_dir / technical_query_records.FILE_NAME).write_text(
        json.dumps({"records": [], "tests": ["CFC-90001"]}), "utf-8"
    )
    said = count("how many technical queries", {"ctr1"}, is_admin=True)
    assert said.startswith("2 technical queries you may see")
    assert "Not counted: 1 test record." in said
