"""The reply inside the contractor's own document, through the routes (owner, 22 Dec 2026), and the ready reply email (.eml) made only
after approval. Invented query, invented forms; nothing is sent (no SMTP, no Gmail); no model."""

from __future__ import annotations

import json
import email
import io
import zipfile
from email import policy

import pytest
from fastapi.testclient import TestClient

from app import access, db
from app import technical_query_return as R
from app.attachment_safety import CLEAN
from app.config import settings
from app.main import app

from .test_technical_queries import (
    temp_storage,  # noqa: F401 - the fixture is used by name
)
from .test_tq_return_document import FORM_A, docx, p, tbl, tc, tr

pytestmark = pytest.mark.usefixtures("temp_storage")
NOW = "2026-12-01T00:00:00Z"
ANSWER = "COMPANY accepts the proposed seal flush plan 53B [S1].\nThe barrier fluid shall be as clause 6.4 (to be checked)."
HOSTILE_SUBJECT = "Re: RE: TQ-90012 pump seal\r\nBcc: someone@evil.test\r\nX-Injected: yes"


def _seed(tmp_path, *, status="approved", form: bytes | None = None, filename="TQ-90012 form.docx", sender="Ann Contractor <ann@contractor.test>",
          subject="TQ-90012 pump seal plan", query_id="q1", owner="u1", scan=CLEAN, decided: bool | None = None):
    """An invented query. `scan`: the attachment's REAL safety-check state (attachment_safety); `decided`: an 'approve' decision
    on the latest reply is recorded (by default whenever the status is an approved one, as the app's own approval writes it)."""
    decided = status in {"approved", "sent", "awaiting_confirmation", "resolved"} if decided is None else decided
    stored = tmp_path / f"{query_id}-{filename}"
    if form is not None:
        stored.write_bytes(form)
    with db.connect() as conn:
        for doc_id, name, path in ((f"form-{query_id}", filename, str(stored)), ("lib-1", "SYN-SPEC.pdf", "lib.pdf")):
            conn.execute("INSERT OR IGNORE INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,?,?,'ready',?)",
                         (doc_id, name, doc_id.ljust(64, "0")[:64], 1, path, NOW))
        conn.execute("INSERT INTO technical_queries(id,owner_user_id,subject,status,received_at,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                      (query_id, owner, subject, status, NOW, NOW, NOW))
        conn.execute(
            "INSERT INTO query_messages(id,query_id,provider,provider_message_id,internet_message_id,from_address,to_addresses,cc_addresses,"
            "subject,body,received_at,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"m-{query_id}", query_id, "gmail", f"p-{query_id}", "<first.90012@contractor.test>", sender, '["tq@company.test"]',
             '["copy@contractor.test"]', subject, "Please see the attached query form.", NOW, NOW))
        if form is not None or filename:
            conn.execute("INSERT INTO query_attachments(id,message_id,filename,media_type,size_bytes,scan_status,document_id,created_at) "
                         "VALUES (?,?,?,?,?,?,?,?)",
                         (f"a-{query_id}", f"m-{query_id}", filename, "application/octet-stream", len(form or b""), scan, f"form-{query_id}", NOW))
        conn.execute("INSERT INTO query_evidence(id,query_id,document_id,page_start,exact_quote,quote_hash,created_at) VALUES (?,?,?,?,?,?,?)",
                     (f"e-{query_id}", query_id, "lib-1", 3, "Plan 53B shall be used.", "h", NOW))
        conn.execute("INSERT INTO query_drafts(id,query_id,version,answer,citations_json,created_at) VALUES (?,?,?,?,?,?)",
                      (f"d-{query_id}", query_id, 1, ANSWER,
                       f'[{{"label":"S1","document_id":"lib-1","page":3,"exact_quote":"Plan 53B shall be used.","evidence_id":"e-{query_id}"}}]', NOW))
        if decided:
            conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,actor_user_id,decision,comment,created_at) VALUES (?,?,?,?,?,?,?)",
                         (f"dec-{query_id}", query_id, f"d-{query_id}", None, "approve", None, NOW))


@pytest.fixture
def client():
    yield TestClient(app)
    app.dependency_overrides.clear()


def _as(scope):
    app.dependency_overrides[access.current_scope] = lambda: scope


def test_approved_reply_is_written_into_the_contractors_word_form(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    got = client.get("/api/technical-queries/q1/returned-document")
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["kind"] == "word" and body["approved"] and body["label"] is None and body["placed"] == "in_form"
    assert body["sentence"] == "Written into: the contractor's Word form, table 1, row 4, the box beside 'Company response'."
    assert body["filename"] == "TQ-90012 form.docx" and body["email_ready"] and body["email_why_not"] is None
    f = client.get("/api/technical-queries/q1/returned-document/file")
    assert f.status_code == 200 and f.headers["cache-control"] == "private, no-store"
    xml = zipfile.ZipFile(io.BytesIO(f.content)).read("word/document.xml").decode()
    # the contractor's copy: the clean letter only (#2303), no AI mark, no source number, no check label
    assert "COMPANY accepts the proposed seal flush plan 53B." in xml
    for word in ("[S1]", "to be checked", R.DRAFT_LABEL, "Draft by", "AI"):
        assert word not in xml.replace("CONTRACTOR", "")
    assert "May plan 53A be used for the invented pump P-901?" in xml  # the contractor's own words kept


def test_before_approval_the_file_is_a_labelled_team_draft_and_no_email_is_offered(tmp_path, client):
    _seed(tmp_path, status="awaiting_review", form=docx(FORM_A))
    body = client.get("/api/technical-queries/q1/returned-document").json()
    assert not body["approved"] and body["label"] == R.DRAFT_LABEL and body["filename"].endswith("-DRAFT.docx")
    assert not body["email_ready"] and body["email_why_not"] == "The reply email is made after an engineer approves the reply."
    assert body["reply_text"] is None
    xml = zipfile.ZipFile(io.BytesIO(client.get("/api/technical-queries/q1/returned-document/file").content)).read("word/document.xml").decode()
    assert R.DRAFT_TOP in xml and R.DRAFT_LABEL in xml
    refused = client.get("/api/technical-queries/q1/reply-email.eml")
    assert refused.status_code == 409


def test_an_unreadable_attachment_falls_back_to_the_letter_and_says_so(tmp_path, client):
    _seed(tmp_path, form=b"this is not a Word package")
    body = client.get("/api/technical-queries/q1/returned-document").json()
    assert body["kind"] == "letter" and body["placed"] == "letter"
    assert body["sentence"] == ("The contractor's form could not be used: the Word file could not be opened (it may be damaged or locked). "
                                "This is the app's own reply letter instead.")
    f = client.get("/api/technical-queries/q1/returned-document/file")
    assert f.status_code == 200 and "Technical Query Response" in zipfile.ZipFile(io.BytesIO(f.content)).read("word/document.xml").decode()


def test_no_attachment_falls_back_to_the_letter(tmp_path, client):
    _seed(tmp_path, form=None, filename="")
    body = client.get("/api/technical-queries/q1/returned-document").json()
    assert body["kind"] == "letter" and "has no Word or PDF attachment you may open" in body["sentence"]


def test_the_view_shows_pages_or_the_words(tmp_path, client, monkeypatch):
    from app import vector_convert

    monkeypatch.setattr(vector_convert, "converter_path", lambda: None)
    _seed(tmp_path, form=docx(FORM_A))
    v = client.get("/api/technical-queries/q1/returned-document/view").json()
    assert v["pages"] == [] and "Company response" in v["html"] and "seal flush plan 53B" in v["html"]
    assert v["note"].startswith("This computer cannot draw the Word pages")


def test_the_view_of_a_pdf_form_is_its_pages(tmp_path, client):
    import pymupdf

    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Contractor's query: may plan 53A be used?")
    _seed(tmp_path, form=doc.tobytes(), filename="TQ-90012.pdf")
    body = client.get("/api/technical-queries/q1/returned-document").json()
    assert body["kind"] == "pdf" and body["placed"] == "appended"
    v = client.get("/api/technical-queries/q1/returned-document/view").json()
    assert v["total_pages"] == 2 and all(pg.startswith("data:image/png;base64,") for pg in v["pages"])


def test_the_reply_email_threads_attaches_the_returned_form_and_holds_no_ai_words(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    got = client.get("/api/technical-queries/q1/reply-email.eml")
    assert got.status_code == 200 and got.headers["content-type"].startswith("message/rfc822")
    msg = email.message_from_bytes(got.content, policy=policy.default)
    assert msg["To"] == "ann@contractor.test" and msg["Cc"] is None and msg["Bcc"] is None and msg["From"] is None
    assert msg["Subject"] == "Re: TQ-90012 pump seal plan"
    assert msg["In-Reply-To"] == "<first.90012@contractor.test>" and msg["References"] == "<first.90012@contractor.test>"
    text = msg.get_body(preferencelist=("plain",)).get_content()
    assert text.startswith("Dear Sir or Madam,") and "COMPANY accepts the proposed seal flush plan 53B." in text
    assert "Please see the attached form." in text
    for word in ("[S1]", "to be checked", R.DRAFT_LABEL, "Draft by", "Evidence"):
        assert word not in text
    attached = list(msg.iter_attachments())
    assert len(attached) == 1 and attached[0].get_filename() == "TQ-90012 form.docx"
    assert attached[0].get_content() == client.get("/api/technical-queries/q1/returned-document/file").content


def test_a_hostile_subject_never_adds_a_header_and_a_hostile_sender_makes_no_file(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A), subject=HOSTILE_SUBJECT)
    raw = client.get("/api/technical-queries/q1/reply-email.eml").content
    msg = email.message_from_bytes(raw, policy=policy.default)
    assert msg["Bcc"] is None and msg["X-Injected"] is None and b"\nBcc:" not in raw and b"\nX-Injected:" not in raw
    assert msg["Subject"].startswith("Re: TQ-90012 pump seal") and msg["Subject"].count("Re:") == 1
    assert msg["To"] == "ann@contractor.test"


def test_two_addresses_in_the_stored_sender_make_no_file(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A), sender="ann@contractor.test\r\nBcc: someone@evil.test")
    got = client.get("/api/technical-queries/q1/reply-email.eml")
    assert got.status_code == 409 and "original sender's address could not be read" in got.text  # no address is guessed


def test_another_query_never_leaks_into_this_ones_files(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    other = tbl(tr(tc(p("Company response")), tc(p())))
    _seed(tmp_path, form=docx(other), query_id="q2", subject="TQ-90099 other subject", filename="other.docx")
    raw = client.get("/api/technical-queries/q1/reply-email.eml").content
    assert b"90099" not in raw and b"other.docx" not in raw


def test_a_viewer_who_may_not_open_the_query_or_its_sources_gets_nothing(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    paths = ["/api/technical-queries/q1/returned-document", "/api/technical-queries/q1/returned-document/file",
             "/api/technical-queries/q1/returned-document/view", "/api/technical-queries/q1/reply-email.eml"]
    stranger = access.AccessScope(user_id="owner", allowed_document_ids=frozenset({"lib-1", "form-q1"}), unrestricted=False)
    _as(stranger)  # not the query's owner, assignee or an administrator
    assert [client.get(x).status_code for x in paths] == [404] * 4
    no_source = access.AccessScope(user_id="u1", allowed_document_ids=frozenset({"form-q1"}), unrestricted=False)
    _as(no_source)  # the query's owner, but the cited source is not theirs to read
    assert [client.get(x).status_code for x in paths] == [403] * 4
    no_form = access.AccessScope(user_id="u1", allowed_document_ids=frozenset({"lib-1"}), unrestricted=False)
    _as(no_form)  # the owner, who may read the source but not the contractor's form
    got = [client.get(x) for x in paths]
    assert [g.status_code for g in got] == [403] * 4 and all(b"seal flush" not in g.content for g in got)


def test_a_form_not_of_this_query_is_refused(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    got = client.get("/api/technical-queries/q1/returned-document", params={"attachment_id": "a-q2"})
    assert got.status_code == 404


def test_the_way_back_switch_turns_it_off(tmp_path, client, monkeypatch):
    _seed(tmp_path, form=docx(FORM_A))
    monkeypatch.setattr(settings, "technical_query_return_form_enabled", False)
    got = client.get("/api/technical-queries/q1/returned-document")
    assert got.status_code == 404 and "switched off" in got.json()["detail"]["message"]
    assert client.get("/api/technical-queries/q1/response.docx").status_code == 200  # the letter is unchanged


# ---------------------------------------------------------------- review A of #2325: approval of THIS reply version, block list, who


def _decide(query_id, decision, draft_id, at):
    with db.connect() as conn:
        conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,actor_user_id,decision,comment,created_at) VALUES (?,?,?,?,?,?,?)",
                     (f"dec-{decision}-{at}", query_id, draft_id, None, decision, None, at))


def _new_draft(query_id, at):
    with db.connect() as conn:
        conn.execute("INSERT INTO query_drafts(id,query_id,version,answer,citations_json,created_at) VALUES (?,?,?,?,?,?)",
                     ("d-new", query_id, 2, "Newer words nobody approved.", "[]", at))


def test_a_reply_typed_after_the_approval_is_not_approved(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    _new_draft("q1", "2026-12-02T00:00:00Z")
    body = client.get("/api/technical-queries/q1/returned-document").json()
    assert not body["approved"] and body["filename"].endswith("-DRAFT.docx") and body["reply_text"] is None
    assert client.get("/api/technical-queries/q1/reply-email.eml").status_code == 409


def test_approval_taken_back_is_not_approved_and_a_close_after_approval_still_is(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A), status="resolved")  # approved, then closed: still the approved reply
    assert client.get("/api/technical-queries/q1/returned-document").json()["approved"]
    _decide("q1", "close", "d-q1", "2026-12-02T00:00:00Z")
    assert client.get("/api/technical-queries/q1/returned-document").json()["approved"]
    _decide("q1", "request_changes", "d-q1", "2026-12-03T00:00:00Z")
    body = client.get("/api/technical-queries/q1/returned-document").json()
    assert not body["approved"] and body["label"] == R.draft_label()


def test_is_approved_version_is_the_one_check():
    base = {"status": "approved", "drafts": [{"id": "d1"}, {"id": "d2"}]}
    assert R.is_approved_version({**base, "decisions": [{"decision": "approve", "draft_id": "d2"}]})
    assert not R.is_approved_version({**base, "decisions": [{"decision": "approve", "draft_id": "d1"}]})
    assert not R.is_approved_version({**base, "decisions": []})
    assert not R.is_approved_version({**base, "status": "awaiting_review", "decisions": [{"decision": "approve", "draft_id": "d2"}]})
    assert R.is_approved_version({**base, "decisions": [{"decision": "approve", "draft_id": "d2"}, {"decision": "close", "draft_id": None}]})
    assert not R.is_approved_version({**base, "decisions": [{"decision": "approve", "draft_id": "d2"},
                                                            {"decision": "reject", "draft_id": "d2"}]})


def test_a_form_on_the_block_list_is_never_opened(tmp_path, client):
    import json

    _seed(tmp_path, form=docx(FORM_A))
    (settings.data_dir / "claude_blocked_hashes.json").write_text(json.dumps({"blocked_names": ["TQ-90012 form"]}))
    body = client.get("/api/technical-queries/q1/returned-document").json()
    assert body["kind"] == "letter" and body["choices"] == []
    (settings.data_dir / "claude_blocked_hashes.json").write_text("{ not json")  # unreadable: everything held back
    assert client.get("/api/technical-queries/q1/returned-document").json()["choices"] == []


def test_the_screen_gets_the_address_where_it_came_from_and_the_cc_names(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    body = client.get("/api/technical-queries/q1/returned-document").json()
    assert body["email_to"] == "ann@contractor.test" and body["email_cc"] == ["copy@contractor.test"]
    assert body["email_to_from"] == "the original sender of this query"
    msg = email.message_from_bytes(client.get("/api/technical-queries/q1/reply-email.eml").content, policy=policy.default)
    assert msg["Cc"] is None  # shown on screen, never put on the reply


def test_the_letter_fallback_is_its_own_file_not_the_shared_response_docx(tmp_path, client):
    _seed(tmp_path, form=None, filename="")
    item = client.get("/api/technical-queries/q1/returned-document").json()
    assert item["kind"] == "letter"
    made = list((settings.data_dir / "query_returns").glob("q1-d-q1-letter-*-approved.docx"))
    assert len(made) == 1
    assert not list((settings.data_dir / "query_responses").glob("*")) if (settings.data_dir / "query_responses").exists() else True


@pytest.fixture(autouse=True)
def _reply_email_switch_on(monkeypatch):
    from app.config import settings as _s

    monkeypatch.setattr(_s, "tq_eml_export_enabled", True)


# ---- a reply already on record outside the app holds the contractor's e-mail until a person has looked (24 Dec 2026)


def _on_record(tmp_path, monkeypatch, **entry):
    from app.config import settings

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    record = {"number": "TQ-90012", "state": "replied", "replied_on": "2999-01-01", "held": True, "source": "an invented register", **entry}
    (tmp_path / "query_records.json").write_text(json.dumps({"records": [record]}), "utf-8")


def _numbered():
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET ref_type='TQ', ref_number='90012' WHERE id='q1'")


@pytest.mark.parametrize("entry", [{}, {"state": "company_text", "replied_on": None}])
def test_a_reply_on_record_holds_the_email_until_a_person_has_looked(tmp_path, client, monkeypatch, entry):
    _seed(tmp_path, form=docx(FORM_A))
    _numbered()
    _on_record(tmp_path, monkeypatch, **entry)
    body = client.get("/api/technical-queries/q1/returned-document").json()
    assert body["approved"] and not body["email_ready"] and body["email_on_record"] and body["reply_text"] is None
    assert client.get("/api/technical-queries/q1/reply-email.eml").status_code == 409
    assert client.post("/api/technical-queries/q1/on-record-looked").status_code == 200
    assert client.get("/api/technical-queries/q1/returned-document").json()["email_ready"]
    assert client.get("/api/technical-queries/q1/reply-email.eml").status_code == 200
    # a newer reply is another one to compare, another source another record
    with db.connect() as conn:
        looked = conn.execute("SELECT detail FROM query_events WHERE event='reply_on_record_looked_at'").fetchone()[0]
    assert "draft=d-q1" in looked
    _on_record(tmp_path, monkeypatch, **entry, source="somebody else")
    assert not client.get("/api/technical-queries/q1/returned-document").json()["email_ready"]
    # another record of the same query is another reply: they look again
    _on_record(tmp_path, monkeypatch, replied_on="2999-02-02", source="a later invented register")
    assert not client.get("/api/technical-queries/q1/returned-document").json()["email_ready"]


@pytest.mark.parametrize("status", ["sent", "awaiting_confirmation", "resolved"])
def test_a_query_marked_as_answered_keeps_the_hold(tmp_path, client, monkeypatch, status):
    _seed(tmp_path, status=status, form=docx(FORM_A))
    _numbered()
    _on_record(tmp_path, monkeypatch, replied_on="2000-01-01")  # and a later e-mail of the contractor does not lift it
    body = client.get("/api/technical-queries/q1/returned-document").json()
    assert not body["email_ready"] and body["reply_text"] is None
    assert client.get("/api/technical-queries/q1/reply-email.eml").status_code == 409


def test_a_damaged_list_holds_and_a_missing_one_does_not(tmp_path, client, monkeypatch):
    _seed(tmp_path, form=docx(FORM_A))
    _numbered()
    _on_record(tmp_path, monkeypatch, number="TQ-7")
    assert client.get("/api/technical-queries/q1/returned-document").json()["email_ready"]
    _on_record(tmp_path, monkeypatch, replied_on="30/11/2026")  # this query's own line is damaged
    assert not client.get("/api/technical-queries/q1/returned-document").json()["email_ready"]
    (tmp_path / "query_records.json").write_text("{", "utf-8")
    assert not client.get("/api/technical-queries/q1/returned-document").json()["email_ready"]
    (tmp_path / "query_records.json").unlink()
    assert client.get("/api/technical-queries/q1/returned-document").json()["email_ready"]


def test_looking_at_a_record_needs_a_record(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    _numbered()
    assert client.post("/api/technical-queries/q1/on-record-looked").status_code == 409


def test_a_company_address_is_said_beside_the_email(tmp_path, client, monkeypatch):
    from app import technical_query_eml
    from app.config import settings

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    (tmp_path / "register_series.local.json").write_text(json.dumps({"company": ["ABC"], "mail_domains": ["Company.test"]}), "utf-8")
    _seed(tmp_path, form=docx(FORM_A), sender="Bo <bo@company.test>")
    assert client.get("/api/technical-queries/q1/returned-document").json()["email_caution"] == technical_query_eml.CAUTION_COMPANY


def test_an_open_point_holds_the_email_of_an_approved_reply_and_leaves_the_approval(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    url = "/api/technical-queries/q1"
    before = client.get(f"{url}/returned-document").json()
    assert before["email_ready"] and before["email_may_hold"] and not before["email_held"]
    assert client.post(f"{url}/email-hold", json={"why": "Settle the invented pressure"}).status_code == 200
    held = client.get(f"{url}/returned-document").json()
    assert held["approved"] and held["email_held"] and not held["email_ready"] and held["reply_text"] is None and "invented pressure" in held["email_why_not"]
    assert client.get(f"{url}/reply-email.eml").status_code == 409
    for settles_nothing in ({}, {"why": "  "}, {"reason": "x"}):
        assert client.post(f"{url}/email-hold", json=settles_nothing).status_code == 422
    assert client.get(f"{url}/returned-document").json()["email_held"]
    with db.connect() as conn:
        assert conn.execute("SELECT status FROM technical_queries WHERE id='q1'").fetchone()[0] == "approved"
    assert client.post(f"{url}/email-hold", json={"why": None}).status_code == 200
    assert client.get(f"{url}/returned-document").json()["email_ready"] and client.get(f"{url}/reply-email.eml").status_code == 200


def test_an_open_point_needs_an_approved_reply(tmp_path, client):
    _seed(tmp_path, status="awaiting_review", form=docx(FORM_A))
    assert client.post("/api/technical-queries/q1/email-hold", json={"why": "x"}).status_code == 409
