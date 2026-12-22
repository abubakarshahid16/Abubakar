"""The attacks reviewer A of #2325 ran on the returned document and the reply email, kept as tests (invented forms and values only).
Each test asserts the SAFE behaviour."""

from __future__ import annotations

import email
import io
import socket
import zipfile
from email import policy

import pytest
from fastapi.testclient import TestClient

from app import access, db
from app import technical_query_return as R
from app.main import app

from .test_technical_queries import temp_storage  # noqa: F401
from .test_tq_return_document import FORM_A, docx, p, tbl, tc, tr
from .test_tq_return_document_routes import _seed
from .timing_guard import assert_linear, assert_under

pytestmark = pytest.mark.usefixtures("temp_storage")
PATHS = ["/api/technical-queries/q1/returned-document", "/api/technical-queries/q1/returned-document/file",
         "/api/technical-queries/q1/returned-document/view", "/api/technical-queries/q1/reply-email.eml"]


@pytest.fixture
def client():
    yield TestClient(app)
    app.dependency_overrides.clear()


def _eml(client):
    got = client.get("/api/technical-queries/q1/reply-email.eml")
    assert got.status_code == 200, got.text
    return got.content, email.message_from_bytes(got.content, policy=policy.default)


def _set(sql, *args):
    with db.connect() as conn:
        conn.execute(sql, args)


# ---------------------------------------------------------------- (1) EML safety
@pytest.mark.parametrize("subject", [
    "TQ-1\u2028Bcc: e@evil.test", "TQ-1\u2029Bcc: e@evil.test", "TQ-1\u0085Bcc: e@evil.test", "TQ-1\rBcc: e@evil.test",
    "=?utf-8?q?TQ-1=0D=0ABcc:_e@evil.test?=", "=?utf-8?b?VFEtMQ0KQmNjOiBlQGV2aWwudGVzdA==?=",
    "x" * 100_000, "TQ-1\x00\x0bBcc: e@evil.test", "Re: Re: Fwd: AW: " * 40 + "TQ-1",
])
def test_subject_never_adds_a_header(tmp_path, client, subject):
    _seed(tmp_path, form=docx(FORM_A), subject=subject)
    raw, msg = _eml(client)
    assert msg["Bcc"] is None and msg["Cc"] is None
    assert len(msg.get_all("To") or []) <= 1
    assert b"\nBcc:" not in raw and b"\nbcc:" not in raw.lower().replace(b"\nbcc", b"\nbcc")
    assert len(msg["Subject"]) <= 300


@pytest.mark.parametrize("sender,expected", [
    ("Ann Contractor <ann@contractor.test>", "ann@contractor.test"),
    ('"Evil, <e@evil.test>" <ann@contractor.test>', "ann@contractor.test"),
    ("ann@contractor.test, e@evil.test", None),
    ("Ann <ann@contractor.test>, Eve <e@evil.test>", None),
    ("ann@contractor.test\u2028Bcc: e@evil.test", None),
    ("=?utf-8?q?Eve_=3Ce@evil.test=3E?= <ann@contractor.test>", None),  # an '@' inside an encoded name: refused (the safe side)
    ("=?utf-8?b?2LnZhNmK?= <ali@contractor.test>", "ali@contractor.test"),  # an ordinary encoded (non-Latin) name: kept
    ("ann@contractor.test (comment e@evil.test)", "ann@contractor.test"),
    ("<e@evil.test>ann@contractor.test", None),
    ("ann@contractor.test;e@evil.test", None),
    ("ann@[127.0.0.1]", None),
    ("a" * 10_000 + "@contractor.test", None),
])
def test_to_is_only_the_stored_sender(tmp_path, client, sender, expected):
    _seed(tmp_path, form=docx(FORM_A), sender=sender)
    if expected is None:  # no single plain address: no file is made and no address is guessed (22 Dec 2026, order 14)
        refused = client.get(PATHS[3])
        assert refused.status_code == 409 and "evil.test" not in refused.text
        return
    raw, msg = _eml(client)
    tos = msg.get_all("To") or []
    assert msg["Bcc"] is None and msg["Cc"] is None and len(tos) <= 1
    got = tos[0].addresses[0].addr_spec if tos else None
    assert got == expected, (sender, got)
    assert b"evil.test" not in raw.split(b"\n\n", 1)[0] or (expected is None and b"To:" not in raw.split(b"\n\n", 1)[0])


def test_reply_to_and_body_addresses_never_become_to(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    _set("UPDATE query_messages SET body=? WHERE id='m-q1'", "Reply-To: e@evil.test\nPlease answer to e@evil.test")
    _set("UPDATE query_drafts SET answer=? WHERE id='d-q1'", "Please write to e@evil.test.\nTo: e@evil.test\nBcc: e@evil.test")
    raw, msg = _eml(client)
    assert msg["To"] == "ann@contractor.test" and msg["Bcc"] is None and msg["Reply-To"] is None
    head = raw.split(b"\n\n", 1)[0]
    assert b"evil" not in head


@pytest.mark.parametrize("mid", ["<a@b.test>\r\nBcc: e@evil.test", "<a@b.test>\u2028Bcc:e@evil.test", "<a@b.test> <c@d.test>",
                                 "<" + "a" * 5000 + "@b.test>", "a@b.test"])
def test_message_ids_never_add_a_header(tmp_path, client, mid):
    _seed(tmp_path, form=docx(FORM_A))
    _set("UPDATE query_messages SET internet_message_id=? WHERE id='m-q1'", mid)
    raw, msg = _eml(client)
    assert msg["Bcc"] is None and b"evil" not in raw.split(b"\n\n", 1)[0]


def test_outbound_message_is_not_the_to(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO query_messages(id,query_id,provider,provider_message_id,internet_message_id,from_address,to_addresses,cc_addresses,"
            "subject,body,received_at,created_at,is_inbound) VALUES ('m2','q1','gmail','p2','<o@company.test>','tq@company.test','[]','[]',"
            "'Re: x','b','2026-12-02T00:00:00Z','2026-12-02T00:00:00Z',0)")
    _raw, msg = _eml(client)
    assert msg["To"] == "ann@contractor.test" and "<o@company.test>" not in str(msg["References"])


def test_attachment_filename_traversal(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    _set("UPDATE query_attachments SET filename=? WHERE id='a-q1'", '..\\..\\evil"\r\nX: y/../a\u202eexe.docx')
    got = client.get("/api/technical-queries/q1/reply-email.eml")
    assert got.status_code == 200
    msg = email.message_from_bytes(got.content, policy=policy.default)
    name = next(iter(msg.iter_attachments())).get_filename()
    assert "/" not in name and "\\" not in name and "\r" not in name and "\u202e" not in name and '"' not in name, name
    cd = got.headers["content-disposition"]
    assert "\r" not in cd and "\n" not in cd and ".." not in cd.split("filename=")[1].strip('"')[:2], cd
    f = client.get("/api/technical-queries/q1/returned-document/file")
    assert "\u202e" not in f.headers["content-disposition"] and "/" not in f.headers["content-disposition"].split("filename")[1]


# ---------------------------------------------------------------- (2) nothing sent
def test_no_socket_is_opened_by_any_route(tmp_path, client, monkeypatch):
    opened = []

    def refuse(*a, **k):
        opened.append(a)
        raise OSError("network refused in review")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    from app import vector_convert

    monkeypatch.setattr(vector_convert, "converter_path", lambda: None)
    _seed(tmp_path, form=docx(FORM_A))
    for path in PATHS:
        assert client.get(path).status_code == 200, path
    assert opened == []


# ---------------------------------------------------------------- (3) access
def test_flagged_or_unchecked_attachment_is_never_used(tmp_path, client):
    """The static check writes 'static_check_flagged' / 'static_check_unreadable' / 'not_scanned' / 'pending', never 'flagged'."""
    for status in ("static_check_flagged", "static_check_unreadable", "not_scanned", "pending"):
        _seed(tmp_path, form=docx(FORM_A), query_id=f"q-{status}")
        _set("UPDATE query_attachments SET scan_status=? WHERE id=?", status, f"a-q-{status}")
        body = client.get(f"/api/technical-queries/q-{status}/returned-document").json()
        assert body["kind"] == "letter" and body["choices"] == [], (status, body["kind"], body["choices"])


def test_attachment_id_guessing_gives_no_name(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    _seed(tmp_path, form=docx(FORM_A), query_id="q2", filename="SECRET-NAME.docx")
    for aid in ("a-q2", "form-q2", "../a-q1", "a-q1' OR '1'='1"):
        got = client.get("/api/technical-queries/q1/returned-document", params={"attachment_id": aid})
        assert got.status_code == 404 and b"SECRET" not in got.content


def test_form_not_readable_letter_carries_no_form_name(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A), filename="SECRET-FORM-NAME.docx")
    no_form = access.AccessScope(user_id="u1", allowed_document_ids=frozenset({"lib-1"}), unrestricted=False)
    app.dependency_overrides[access.current_scope] = lambda: no_form
    for path in PATHS:
        got = client.get(path)
        assert b"SECRET" not in got.content and "SECRET" not in got.headers.get("content-disposition", ""), path


# ---------------------------------------------------------------- (4) approval integrity
def test_auto_closed_query_with_an_ai_draft_is_not_an_approved_reply(tmp_path, client):
    """correspondence_queue closes an untouched query 'resolved' (no decision): its AI draft was never approved."""
    _seed(tmp_path, status="resolved", form=docx(FORM_A), decided=False)
    _set("UPDATE query_drafts SET model='claude-app' WHERE id='d-q1'")
    with db.connect() as conn:
        n = conn.execute("SELECT COUNT(*) FROM query_decisions WHERE query_id='q1'").fetchone()[0]
    assert n == 0
    body = client.get("/api/technical-queries/q1/returned-document").json()
    assert not body["approved"], "no approve decision exists, but the file is the clean contractor copy"
    assert client.get("/api/technical-queries/q1/reply-email.eml").status_code == 409


def test_approved_status_but_latest_draft_never_approved(tmp_path, client):
    """Race decide vs typed add_draft: status 'approved' while the approve decision names an older draft."""
    _seed(tmp_path, status="approved", form=docx(FORM_A))
    with db.connect() as conn:
        conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,actor_user_id,decision,comment,created_at) "
                     "VALUES ('x1','q1','d-q1',NULL,'approve',NULL,'2026-12-01T00:00:00Z')")
        conn.execute("INSERT INTO query_drafts(id,query_id,version,answer,citations_json,created_at) VALUES "
                     "('d2','q1',2,'Unapproved newer words.','[]','2026-12-01T00:00:01Z')")
    body = client.get("/api/technical-queries/q1/returned-document").json()
    assert not body["approved"] or "Unapproved newer words" not in (body["reply_text"] or "")


def test_letter_view_cache_follows_approval(tmp_path, client, monkeypatch):
    from app import vector_convert

    monkeypatch.setattr(vector_convert, "converter_path", lambda: None)
    _seed(tmp_path, status="approved", form=None, filename="")
    v1 = client.get("/api/technical-queries/q1/returned-document/view").json()
    _set("UPDATE technical_queries SET status='changes_requested' WHERE id='q1'")  # e.g. add_evidence after approval
    meta = client.get("/api/technical-queries/q1/returned-document").json()
    assert not meta["approved"]
    v2 = client.get("/api/technical-queries/q1/returned-document/view").json()
    assert v2 != v1, "the view still shows the approved (clean) letter while the reply is back to draft"


# ---------------------------------------------------------------- (5) form writing safety
def _write(body: str, extra=None, draft=False):
    data = docx(body, extra)
    paras = R.reply_paragraphs({"evidence": []}, {"answer": "Plan 53B is required."})
    out, done = R.fill_word(data, paras, draft)
    return data, out, done


def test_other_parts_are_byte_identical_incl_active_parts():
    extra = {"word/vbaProject.bin": b"\xd0\xcf\x11\xe0VBA", "word/_rels/document.xml.rels": b"<Relationships/>",
             "word/embeddings/oleObject1.bin": b"OLE"}
    src, out, done = _write(tbl(tr(tc(p("Company response")), tc(p()))), extra)
    a, b = zipfile.ZipFile(io.BytesIO(src)), zipfile.ZipFile(io.BytesIO(out))
    assert [i.filename for i in a.infolist()] == [i.filename for i in b.infolist()]
    for i in a.infolist():
        if i.filename != "word/document.xml":
            assert a.read(i.filename) == b.read(i.filename), i.filename
    assert done["placed"] == "in_form"


def test_tracked_deletion_comment_bookmark_in_answer_cell_are_kept():
    cell = ('<w:p><w:bookmarkStart w:id="7" w:name="ans"/><w:commentRangeStart w:id="3"/>'
            '<w:del w:id="9" w:author="C"><w:r><w:delText>contractor deleted words</w:delText></w:r></w:del>'
            '<w:commentRangeEnd w:id="3"/><w:bookmarkEnd w:id="7"/></w:p>')
    _src, out, done = _write(tbl(tr(tc(p("Company response")), f"<w:tc><w:tcPr/>{cell}</w:tc>")))
    xml = zipfile.ZipFile(io.BytesIO(out)).read("word/document.xml").decode()
    lost = [m for m in ("contractor deleted words", 'commentRangeStart w:id="3"', 'bookmarkStart w:id="7"') if m not in xml]
    assert not lost, (done, lost)


def test_checkboxes_untouched_and_no_tick():
    body = tbl(tr(tc(p("Company response")), tc(p())), tr(tc(p("Accepted ☐")), tc(p("Rejected ☐"))))
    _src, out, done = _write(body)
    xml = zipfile.ZipFile(io.BytesIO(out)).read("word/document.xml").decode()
    assert "☑" not in xml and "☒" not in xml and done["ticks"]


def test_zip_bomb_document_part_is_bounded():
    big = io.BytesIO()
    with zipfile.ZipFile(big, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "x")
        z.writestr("word/document.xml", " " * (200 * 1024 * 1024))
    data = big.getvalue()

    def go():
        try:
            R.fill_word(data, [], False)
        except R.FormError:
            pass

    took = assert_under(go, "zip bomb", runs=2)
    print(f"\nzip bomb: {len(data)} bytes packed, 200 MB unpacked, best {took:.2f}s")


def _pdf_with(js=False, xfa=False, label=True, small=False):
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Contractor query: may plan 53A be used?")
    if label:
        page.insert_text((72, 120), "Company response:")
    if small:
        page.insert_text((72, 180), "Signed:")
    if js:
        xref = doc.pdf_catalog()
        doc.xref_set_key(xref, "OpenAction", "<</S/JavaScript/JS(app.alert(1))>>")
    return doc.tobytes()


def test_pdf_output_adds_no_active_content():
    src = _pdf_with()
    paras = R.reply_paragraphs({"evidence": []}, {"answer": "Plan 53B is required."})
    out, done = R.fill_pdf(src, paras, False)
    for marker in (b"/JavaScript", b"/JS", b"/Launch", b"/OpenAction", b"/XFA", b"/EmbeddedFile", b"/URI"):
        assert marker not in out or marker in src, marker
    print("\npdf:", done)


def test_pdf_no_partial_overlapping_writes_when_too_long():
    import pymupdf

    src = _pdf_with(small=True)
    paras = R.reply_paragraphs({"evidence": []}, {"answer": "\n".join(f"Long sentence number {i} about the seal." for i in range(60))})
    out, done = R.fill_pdf(src, paras, False)
    doc = pymupdf.open(stream=out, filetype="pdf")
    first = doc[0].get_text()
    print("\npdf long:", done, "| page1 count of 'Long sentence number 0':", first.count("Long sentence number 0"))
    assert done["placed"] == "appended"
    assert "Long sentence number" not in first, "partial text left on the form page before the fallback"


# ---------------------------------------------------------------- (6) regex timing
@pytest.mark.parametrize("name", ["_TAG", "_PPR", "_RPR_IN_PPR", "_GRID_SPAN", "_VMERGE", "_CHECKBOX", "_BODY_OPEN", "_BODY_SECT",
                                  "_TOKEN", "_CAMEL", "_TRAILER", "_BULLET", "_NUMBERED", "_HEADING", "_RULE", "_CONTROL",
                                  "_MESSAGE_ID", "_RE_PREFIX", "_PLAIN_ADDRESS", "_LEAD_NUMBER", "_TRAIL_BRACKET", "_PLACEHOLDER",
                                  "_NUMPR", "_PSTYLE", "_STYLE_DEF"])
@pytest.mark.parametrize("filler", [" ", "a", "-", "<w:sectPr>", "#", "1"])
@pytest.mark.parametrize("prefix", ["", "- ", "1. ", "# ", "<w:pPr>", "<w:sectPr>", "a@"])
def test_regex_timing(name, filler, prefix):
    pat = getattr(R, name)

    def run(n):
        s = prefix + filler * n + "x"
        for fn in (pat.search, pat.match, pat.fullmatch):
            fn(s)
        list(pat.finditer(s))

    assert_linear(run, 5_000, 50_000, (name, prefix, filler), runs=2)


_HOSTILE_ANSWERS = [  # n characters each; 100,000 characters is the most a typed reply may hold (DraftIn)
    lambda n: "# " + "#" * n + "x",
    lambda n: "\n".join(["# a"] * (n // 2)),
    lambda n: "- " + " " * n + "-",
    lambda n: "1. " + " " * n + ".",
    lambda n: "# " + " " * n + "# x " + " " * n + "y",
    lambda n: "-" * n + "x",
    lambda n: "*" * n + "x",
]


@pytest.mark.parametrize("make", _HOSTILE_ANSWERS)
def test_reply_paragraphs_timing_on_hostile_answer(make):
    assert_linear(lambda n: R.reply_paragraphs({"evidence": []}, {"answer": make(n)}), 5_000, 50_000, make(8))


def test_is_reply_label_cases():
    yes = ["Company response", "Reply by COMPANY", "ABC response:", "Response to TQ", "2. Company Response", "2.0 Company response",
           "Company response (Rev 1)", "3) COMPANY REPLY:"]
    no = ["Contractor's reply", "Response required by", "Response date", "Vendor response", "Contractor reply / Company response",
          "Response by", "Reply by", "ResponseBy", "RespondedBy", "Response date (Rev 1)"]
    assert [R.is_reply_label(x) for x in yes] == [True] * len(yes), [R.is_reply_label(x) for x in yes]
    assert [R.is_reply_label(x) for x in no] == [False] * len(no), [R.is_reply_label(x) for x in no]


@pytest.fixture(autouse=True)
def _reply_email_switch_on(monkeypatch):
    from app.config import settings as _s

    monkeypatch.setattr(_s, "tq_eml_export_enabled", True)
