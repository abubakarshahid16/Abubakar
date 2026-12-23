"""A corrected Word reply loaded into its query's record, and its e-mail for internal engineering review (owner, 23 Dec 2026). Invented
numbers, names and text; no model, no network."""

from __future__ import annotations

import io
import zipfile
from email import policy
from email.parser import BytesParser

import pytest
from fastapi import HTTPException, UploadFile

from app import access, db
from app import technical_queries as tq
from app import technical_query_auto as A
from app import technical_query_eml as E
from app import technical_query_return as R
from app import technical_query_word_import as W
from app.api import technical_queries as api
from tests.test_tq_bundle_split import PRE, store  # noqa: F401 - `store` is the fixture
from tests.test_tq_files_split import EVAL, _mail

RESO = "COMPANY RESOLUTION/INSTRUCTION TO PROCEED ACCORDING TO EVALUATION"
ME = ("u1", True, True)
FIRST, SECOND = "The painted lining is not required for the tank.", "CONTRACTOR shall update the tank sheet."


def _p(text: str, bold=False) -> str:
    return f"<w:p><w:r>{'<w:rPr><w:b/></w:rPr>' if bold else ''}<w:t xml:space=\"preserve\">{text}</w:t></w:r></w:p>" if text else "<w:p/>"


def _form(number: str, evaluation=(), resolution=(), body="Please confirm the lining.", top="", signed="Name: A. Person") -> bytes:
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'

    def cell(inner: str) -> str:
        return f"<w:tr><w:tc>{inner}</w:tc></w:tr>"

    rows = [cell(_p(body)), cell(_p(EVAL)), cell("".join(map(_p, evaluation)) or "<w:p/>"), cell(_p(RESO)),
            cell("".join(map(_p, resolution)) or "<w:p/>"), cell(_p(signed))]  # fmt: skip
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("word/header1.xml", f"<w:hdr {ns}>{_p('Code:')}{_p(PRE + number)}</w:hdr>")
        z.writestr("word/document.xml", f"<w:document {ns}><w:body>{_p(top) if top else ''}<w:tbl>{''.join(rows)}</w:tbl></w:body></w:document>")
    return out.getvalue()


def _good(number="CFC-00901", evaluation=("Tank lining \u2013 not accepted.", FIRST), resolution=("\u2022 " + SECOND,), **more) -> bytes:
    return _form(number, evaluation, resolution, top=R.DRAFT_TOP, **more)


@pytest.fixture
def query(store) -> str:  # noqa: F811
    return _mail(f"{PRE}CFC-00901 Tank lining", {"form.docx": _form("CFC-00901")})






def _scope(user="u1", unrestricted=True, documents=frozenset(), capabilities=frozenset()):
    return access.AccessScope(user_id=user, unrestricted=unrestricted, allowed_document_ids=documents, capabilities=capabilities)


def _load(data: bytes, name="reply.docx", scope=None) -> dict:
    return api.load_word_reply(UploadFile(io.BytesIO(data), filename=name), scope or _scope())


def _item(query_id: str) -> dict:
    return tq.get(query_id, *ME)


def test_the_file_becomes_the_newest_reply_of_the_query_it_answers_and_is_given_back_byte_for_byte(query):
    data = _good()
    out = _load(data)
    assert out["state"] == "loaded" and out["query_id"] == query and "engineer" in out["words"]
    item = _item(query)
    draft = item["drafts"][-1]
    assert item["status"] == "awaiting_review" and FIRST in draft["answer"] and f"- {SECOND}" in draft["answer"]
    assert draft["model"] and draft["letter"]["header"] == W.HEADER and draft["letter"]["flagged"] == 0  # still an AI draft, nothing coloured
    made = R.build(item, lambda _d: True)
    with open(made["path"], "rb") as f:
        assert f.read() == data
    assert made["filename"] == "form-DRAFT.docx" and not made["approved"] and made["label"]


def test_a_newer_file_is_a_newer_version_and_the_same_file_twice_changes_nothing(query):
    _load(_good())
    assert _load(_good())["state"] == "same" and len(_item(query)["drafts"]) == 1
    assert _load(_good(evaluation=("COMPANY keeps the lining as drawn.",)))["state"] == "loaded"
    drafts = _item(query)["drafts"]
    assert [d["version"] for d in drafts] == [1, 2] and FIRST in drafts[0]["answer"] and "as drawn" in drafts[1]["answer"]


@pytest.mark.parametrize("data, says", [
    (_good(evaluation=()), "COMPANY evaluation box"),
    (_good(resolution=()), "COMPANY resolution box"),
    (_good(evaluation=("It is not required (to be checked).",)), "check mark"),
    (_good(evaluation=("Not required (the source says: \u201cno lining\u201d).",)), "check mark"),
    (_good(evaluation=("Not required [S4].",)), "check mark"),
    (_good(evaluation=("Draft by Claude Sonnet: not required.",)), "AI program"),
    (_good("CFC-00977"), "no query with this number"),
    (b"not a word file", "Word file"),
], ids=["no evaluation", "no resolution", "check mark", "source quote", "source mark", "AI name", "unknown number", "no Word file"])  # fmt: skip
def test_a_file_that_is_not_a_finished_reply_of_a_known_query_is_refused_with_the_reason(query, data, says):
    out = _load(data)
    assert out["state"] == "refused" and says.lower() in out["words"].lower(), out["words"]
    assert _item(query)["drafts"] == []


def test_a_reply_an_engineer_typed_or_an_approved_or_closed_one_is_never_replaced(query):
    tq.add_draft(query, "The lining stays.", [], [], "u1", *ME)
    assert "engineer wrote" in _load(_good())["words"]
    for status in ("approved", "send_pending", "sent", "resolved", "duplicate", "cancelled", "failed"):
        with db.connect() as conn:
            conn.execute("UPDATE query_drafts SET model='claude x'")
            conn.execute("UPDATE technical_queries SET status=?", (status,))
        assert _load(_good())["state"] == "refused", status
    assert len(_item(query)["drafts"]) == 1


def test_an_approval_or_a_typed_reply_given_in_the_same_moment_wins(query, monkeypatch):
    _load(_good())
    real = W._own_form

    def meanwhile(*a):
        with db.connect() as conn:
            conn.execute("UPDATE technical_queries SET status='approved' WHERE id=?", (query,))
        return real(*a)

    monkeypatch.setattr(W, "_own_form", meanwhile)
    assert _load(_good(evaluation=("Another text.",)))["state"] == "refused"
    assert len(_item(query)["drafts"]) == 1 and _item(query)["status"] == "approved"


def test_lines_outside_the_boxes_that_differ_are_counted_and_said(query):
    assert "outside" not in _load(_good())["words"]
    out = _load(_good(signed="Name:", evaluation=("Other words.",)))
    assert "2 lines outside the COMPANY boxes differ" in out["words"]
    assert "outside the COMPANY boxes" in _item(query)["drafts"][-1]["unresolved_json"]


def test_only_a_person_who_may_change_the_query_loads_a_file(query):
    with pytest.raises(HTTPException) as no:
        _load(_good(), scope=_scope(user="u2", unrestricted=False))
    assert no.value.status_code == 403
    stranger = _scope(user="u2", unrestricted=False, capabilities=frozenset({tq.REVIEWER_CAPABILITY}))
    assert "no query with this number" in _load(_good(), scope=stranger)["words"]
    assert _item(query)["drafts"] == []


def test_the_automatic_runs_leave_a_loaded_reply_alone_and_a_changed_question_does_not_hide_it(query):
    _load(_good())
    assert A.reopen(_item(query)) is False and _item(query)["status"] == "awaiting_review"
    with db.connect() as conn:
        assert conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=? AND status='awaiting_review'" + W.KEPT, (query,)).rowcount == 0
        conn.execute("UPDATE technical_queries SET edited_question='Is another lining allowed for the tank?'")
        from app import technical_query_redraft as RD

        assert query not in RD.candidates(conn)
    assert _item(query)["drafts"][-1]["for_earlier_wording"] is not True
    with pytest.raises(ValueError):
        tq.add_draft(query, "A new AI reply.", [], [], "u1", *ME, model="claude x")
    with db.connect() as conn:  # any other AI reply still goes back, as before
        conn.execute("UPDATE query_drafts SET prompt_version='system-draft-1'")
        assert conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=? AND status='awaiting_review'" + W.KEPT, (query,)).rowcount == 1


def _approve(query_id: str) -> dict:
    draft = _item(query_id)["drafts"][-1]
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='approved' WHERE id=?", (query_id,))
        conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,decision,created_at) VALUES ('d1',?,?,'approve',?)", (query_id, draft["id"], tq.now()))
    return _item(query_id)


def test_after_the_approval_only_the_draft_line_leaves_the_file_and_the_contractors_mail_carries_it(query):
    data = _good()
    _load(data)
    item = _approve(query)
    made = R.build(item, lambda _d: True)
    assert made["approved"] and made["filename"] == "form.docx"
    with open(made["path"], "rb") as f:
        final = f.read()
    before, after = zipfile.ZipFile(io.BytesIO(data)), zipfile.ZipFile(io.BytesIO(final))
    xml = after.read("word/document.xml").decode()
    assert R.DRAFT_TOP not in xml and FIRST in xml and xml == before.read("word/document.xml").decode().replace(_p(R.DRAFT_TOP), "")
    assert before.read("word/header1.xml") == after.read("word/header1.xml")
    raw, info = E.build(item, made)
    mail = BytesParser(policy=policy.default).parsebytes(raw)
    assert info["to"] == "sender@vendor.example" and next(mail.iter_attachments()).get_payload(decode=True) == final


def test_a_stored_file_that_no_longer_matches_its_reply_is_never_given(query):
    _load(_good())
    with db.connect() as conn:
        conn.execute("UPDATE query_reply_files SET data=?", (_good(evaluation=("Tampered.",)),))
    with pytest.raises(ValueError, match="does not match"):
        R.build(_item(query), lambda _d: True)


def _page(query_id: str) -> dict:
    return api.query_returned_document(query_id, _Request(), None, _scope())


class _Request:
    query_params: dict = {}


def test_the_page_shows_both_e_mails_before_the_approval_and_makes_only_the_internal_one(query):
    _load(_good())
    page = _page(query)
    assert page["email_to"] == "sender@vendor.example" and page["email_subject"].startswith("Re: ") and FIRST in page["email_body"]
    assert not page["email_ready"] and page["reply_text"] is None  # the contractor's file waits for the approval
    review = page["review"]
    assert review["to"] is None and review["status"] == "Not prepared" and "internal engineering review" in review["body"]
    assert "not been approved" in review["body"] and review["attachment"] == "form-DRAFT.docx"
    raw = api.query_review_email(query, _Request(), None, _scope()).body
    mail = BytesParser(policy=policy.default).parsebytes(raw)
    assert not any(mail.get_all(h) for h in ("To", "Cc", "Bcc", "From", "Reply-To")) and b"vendor.example" not in raw
    assert next(mail.iter_attachments()).get_payload(decode=True) == _good()
    assert _page(query)["review"]["status"] == "Prepared, not sent" and _item(query)["status"] == "awaiting_review"


def test_the_internal_review_is_recorded_once_per_version_and_is_never_an_approval_or_a_sending_to_the_contractor(query):
    _load(_good())
    first = _item(query)["drafts"][-1]["id"]
    api.query_review_sent(query, api.ReviewSentIn(draft_id=first), _scope())
    with pytest.raises(HTTPException) as again:
        api.query_review_sent(query, api.ReviewSentIn(draft_id=first), _scope())
    assert again.value.status_code == 409
    item = _item(query)
    assert item["status"] == "awaiting_review" and item["sends"] == [] and item["decisions"] == [] and _page(query)["review"]["sent_at"]
    _load(_good(evaluation=("Changed words.",)))  # a new version starts its own review
    assert _page(query)["review"]["status"] == "Not prepared"
    with pytest.raises(HTTPException):
        api.query_review_sent(query, api.ReviewSentIn(draft_id=first), _scope())


def test_the_review_mail_joins_the_thread_of_the_e_mail_that_brought_the_form(query, monkeypatch):
    _load(_good())
    ids = {"m1": "<old@mail.example>"}
    item = _item(query)
    item["messages"].insert(0, {"is_inbound": 1, "subject": "An older mail", "internet_message_id": "<older@mail.example>", "attachments": []})
    item["messages"].append({"is_inbound": 1, "subject": "A later mail", "internet_message_id": "<later@mail.example>", "attachments": []})
    item["messages"][1]["internet_message_id"] = ids["m1"]
    mail = BytesParser(policy=policy.default).parsebytes(W.review_email(item, R.build(item, lambda _d: True)))
    assert mail["In-Reply-To"] == ids["m1"] and mail["References"] == ids["m1"] and "Tank lining" in mail["Subject"]


def test_a_reply_the_app_wrote_has_an_internal_review_mail_too_so_every_query_works_the_same(query):
    tq.add_draft(query, f"**Company evaluation**\n{FIRST}\n\n**Resolution / instruction**\n{SECOND}", [], [], "u1", *ME, model="claude x")
    assert _page(query)["review"]["attachment"] == "form-DRAFT.docx"
    assert BytesParser(policy=policy.default).parsebytes(api.query_review_email(query, _Request(), None, _scope()).body)["X-Unsent"] == "1"


def test_the_words_of_the_boxes_are_read_line_by_line_with_their_bold_and_bullets():
    xml_bold = _good().replace(b"x", b"x")
    said = W.read_reply(xml_bold)
    assert said.splitlines()[:3] == ["**Company evaluation**", "Tank lining \u2013 not accepted.", FIRST]
    assert W.without_draft_line(_form("CFC-00901")) == _form("CFC-00901")  # no draft line: not one byte changed
