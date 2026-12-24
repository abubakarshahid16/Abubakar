"""An e-mail that brings several query forms as separate files gives one query per form (23 Dec 2026: six forms, each a Word file and a PDF,
became one query under the package's number). Invented numbers and text; no model, no network."""

from __future__ import annotations

import io
import zipfile

import pytest

from app import attachment_safety, db, upload
from app import technical_queries as tq
from app import technical_query_app_draft as D
from app import technical_query_bundle as B
from app import technical_query_files as F
from app import technical_query_return as R
from app import technical_query_subject as S
from tests.test_tq_bundle_split import PRE, _pdf, _queries, store  # noqa: F401 - `store` is the fixture

EVAL = "COMPANY EVALUATION OF THE CONFLICT FINDING CLARIFICATION"
ANSWER = "COMPANY confirms that the painted lining is\nnot required for the tank and the drawing stands."


def _form(number: str, body: str, answer: str = "", title="Invented tank") -> bytes:
    return _pdf([f"Code: {PRE}{number}\nSubject: {title}\n{body}\n{EVAL}\n{answer}\nQuery Closed: Yes / No"])


def _word(number: str, body: str, answer: str = "", *more: str) -> bytes:
    def p(t):
        return f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" if t else "<w:p/>"

    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    rows = "".join(f"<w:tr><w:tc>{p(t)}</w:tc></w:tr>" for t in (body, EVAL, answer, *more))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("word/header1.xml", f"<w:hdr {ns}>{p('Code:')}{p(PRE + number)}</w:hdr>")
        z.writestr("word/document.xml", f"<w:document {ns}><w:body><w:tbl>{rows}</w:tbl></w:body></w:document>")
    return out.getvalue()


def _mail(subject: str, files: dict[str, bytes], mid="m1", body="Please see attached.", extra=()) -> str:
    rows = {name: upload.ingest(io.BytesIO(data), name, split_merged=False)[0] for name, data in files.items()}
    item, _ = tq.import_message(
        {"provider": "synthetic", "mailbox_id": "box", "provider_message_id": mid, "from_address": "sender@vendor.example", "to_addresses": [],
         "subject": subject, "body": body,
         "attachments": [{"filename": n, "media_type": "application/x", "size_bytes": len(d), "sha256": rows[n]["sha256"]} for n, d in files.items()]
         + [{"filename": n, "media_type": "application/x", "size_bytes": 5} for n in extra]},
        "u1", True, True)  # fmt: skip
    for a in (a for a in item["messages"][-1]["attachments"] if a["filename"] in rows):
        tq.link_attachment(item["id"], a["id"], rows[a["filename"]]["id"], "u1", "u1", True, True)
    with db.connect() as conn:
        conn.execute("UPDATE query_attachments SET scan_status=? WHERE document_id IS NOT NULL", (attachment_safety.CLEAN,))
    return item["id"]


def _held(query_id: str) -> set[str]:
    """The files a query reads."""
    with db.connect() as conn:
        return {r[0] for r in conn.execute(
            "SELECT a.filename FROM query_attachments a JOIN query_messages m ON m.id=a.message_id WHERE m.query_id=? AND a.document_id IS NOT NULL"
            " AND a.split_at IS NULL", (query_id,))}  # fmt: skip


SIX = {
    "a.docx": _word("CFC-00901", "Please confirm the pipe."), "a.pdf": _form("CFC-00901", "Please confirm the pipe."),
    "b.docx": _word("CFC-00902", "Please confirm the tank."), "b.pdf": _form("CFC-00902", "Please confirm the tank."),
}  # fmt: skip


def test_each_form_gets_its_own_query_with_its_word_file_and_its_pdf_and_the_mails_query_is_closed():
    mail = _mail("PKG-3-CFC-00008 Forms", SIX)
    assert F.split_query(mail) == 2
    q = _queries()
    assert set(q) == {"PKG-3-CFC-8", f"{PRE}CFC-901", f"{PRE}CFC-902"}
    assert _held(q[f"{PRE}CFC-901"]) == {"a.docx", "a.pdf"} and _held(q[f"{PRE}CFC-902"]) == {"b.docx", "b.pdf"} and _held(mail) == set()
    tank = tq.get(q[f"{PRE}CFC-902"], "u1", True, True)
    assert tank["subject"] == f"{PRE}CFC-00902: Invented tank" and "b.docx and b.pdf" in tank["messages"][0]["body"]
    closed = tq.get(mail, "u1", True, True)
    assert closed["status"] == "resolved" and closed["resolution_reason"] == f"{F.SPLIT_WORDS}{PRE}CFC-00901, {PRE}CFC-00902."
    assert F.closed(mail) and not F.closed(tank["id"]) and len(closed["messages"][0]["attachments"]) == 4
    assert F.split_query(mail) == 0 and F.split_stored() == 0 and B.split_stored() == 0 and _queries() == q  # a repeat changes nothing


def test_a_package_number_with_project_contractor_and_company_in_it_is_still_a_package_number():
    mail = _mail(f"FW: {PRE}PKG-3-CFC-00008", SIX)
    assert F.split_query(mail) == 2 and F.closed(mail)
    other = _mail(f"{PRE}CFC-00950 Tank", SIX, mid="m2")  # a real query that brings papers
    assert F.split_query(other) == 0 and not F.closed(other)


def test_a_stop_half_way_is_taken_up():
    mail = _mail("Forms", SIX)
    F.split_query(mail)
    before = _queries()
    with db.connect() as conn:
        conn.execute("UPDATE query_messages SET files_checked_at=NULL")
        conn.execute("UPDATE technical_queries SET status='received' WHERE id=?", (mail,))
        conn.execute("UPDATE query_attachments SET split_at=NULL")
        conn.execute("UPDATE query_attachments SET document_id=NULL, split_from=NULL WHERE filename='b.pdf' AND split_from IS NOT NULL")
    F.split_stored()
    assert _queries() == before and _held(before[f"{PRE}CFC-902"]) == {"b.docx", "b.pdf"} and F.closed(mail)


def test_a_tq_and_a_cfc_in_one_mail_are_two_queries_and_a_paper_without_a_number_goes_with_both():
    mail = _mail("Two forms", {"t.pdf": _form("TQ-00905", "Which pump?"), "c.pdf": _form("CFC-00906", "Which tank?"), "sketch.pdf": _pdf(["A sketch"])})
    assert F.split_query(mail) == 2
    q = _queries()
    assert _held(q[f"{PRE}TQ-905"]) == {"t.pdf", "sketch.pdf"} and _held(q[f"{PRE}CFC-906"]) == {"c.pdf", "sketch.pdf"} and F.closed(mail)


@pytest.mark.parametrize("body, goes", [
    ("Can both be answered by Monday?", True), ("Please also advise the design pressure of the tank.", True), ("Please review the attached forms.", False),
    ("Please find attached two CFCs. Kindly also confirm the design pressure of the tank before Monday.", True),
    ("Please advise the design pressure of the tank as well. The two forms are attached.", True),
    ("Please confirm the below tank nozzle may be deleted.", True),
    ("Please confirm\nthe wall thickness of the tank nozzle before Monday.", True), ("Please provide:\n- the design pressure of the tank", True),
    ("Let us know the design pressure for the attached.", True), ("We await your decision on the nozzle.", True),
    ("Please find attached 2 CFCs for your review and response.", False),
])  # fmt: skip
def test_what_the_mails_own_text_asks_goes_with_every_form(body, goes):
    F.split_query(_mail("Forms", SIX, body=body))
    for key in ("CFC-901", "CFC-902"):
        assert (body in tq.get(_queries()[f"{PRE}{key}"], "u1", True, True)["messages"][0]["body"]) is goes


def test_a_list_that_was_not_read_is_named_and_a_possible_form_keeps_the_mail_open():
    mail = _mail("Forms", SIX, extra=("list.xlsx", f"{PRE}CFC-00903 list.xlsx"))
    F.split_query(mail)
    assert F.closed(mail) and "list.xlsx, which was not read" in tq.get(mail, "u1", True, True)["resolution_reason"]
    assert "list.xlsx, which was not read" in tq.get(_queries()[f"{PRE}CFC-901"], "u1", True, True)["messages"][0]["body"]
    other = _mail("More", {"d.pdf": _form("CFC-00911", "Which?")}, mid="m2", extra=("old form.doc",))
    assert F.split_query(other) == 1 and not F.closed(other) and _held(other) == set()


def test_a_mail_whose_files_are_still_coming_is_looked_at_when_they_are_there():
    mail = _mail("Forms", {"a.pdf": SIX["a.pdf"]}, extra=("b.pdf",))
    assert F.split_query(mail) == 0 and len(_queries()) == 1
    with db.connect() as conn:
        conn.execute("UPDATE query_attachments SET scan_status='static_check_flagged' WHERE filename='b.pdf'")
    assert F.split_query(mail) == 1 and not F.closed(mail)  # refused by the safety check: it may be a form nobody has read


def test_a_reference_paper_never_takes_the_place_of_a_numbered_query():
    other = "YY-BBB-ACME-TQ-00012"
    mail = _mail(f"{other} - Piping", {"ref.pdf": _form("CFC-00903", "Which lining?", ANSWER), "scan.pdf": _pdf(["A sketch"])})
    assert F.split_query(mail) == 0 and len(_queries()) == 1 and len(_held(mail)) == 2
    with db.connect() as conn:  # a later mail of that query with no number in its subject
        conn.execute("UPDATE query_messages SET files_checked_at=NULL, subject='Additional information'")
    assert F.split_query(mail) == 0 and len(_held(mail)) == 2


@pytest.mark.parametrize("subject, names", [
    (f"{PRE}CFC-00901 - Pipes", ["CFC-00901", "CFC-00902"]),  # the second may be a paper the first refers to
    (f"{PRE}TQ-00901 - Pipes", ["CFC-00901", "CFC-00902"]),
    (f"{PRE}CFC-00901 - Pipes", ["CFC-00901"]),
    (f"{PRE}CFC-00901 - Pipes", ["CFC-00901", "TQ-00902", "TQ-00903"]),
])  # fmt: skip
def test_a_subject_that_names_the_forms_own_project_keeps_the_mail_together(subject, names):
    mail = _mail(subject, {f"{n}.pdf": _form(n, "Which one?") for n in names})
    assert F.split_query(mail) == 0 and len(_queries()) == 1 and len(_held(mail)) == len(names)


def test_three_forms_of_one_kind_are_split_and_the_named_one_stays():
    mail = _mail(f"{PRE}CFC-00901 - Pipes", {f"{n}.pdf": _form(n, "Which one?") for n in ("CFC-00901", "CFC-00902", "CFC-00903")})
    assert F.split_query(mail) == 2 and _held(mail) == {"CFC-00901.pdf"} and not F.closed(mail)


@pytest.mark.parametrize("subject", [f"{PRE}CFC-00001 to 00007 Response", "Response to forms", "TQ-00907"])
def test_one_form_gives_the_query_its_own_number(subject):
    mail = _mail(subject, {"x.pdf": _form("TQ-00907", "Which pump?")})
    assert F.split_query(mail) == 1 and _held(_queries()[f"{PRE}TQ-907"]) == {"x.pdf"} and F.closed(mail)


def test_a_person_s_work_keeps_the_mails_query_as_it_is():
    mail = _mail("Forms", SIX)
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET confirmed_question='Mine' WHERE id=?", (mail,))
    assert F.split_query(mail) == 0 and len(_held(mail)) == 4 and len(_queries()) == 1


@pytest.mark.parametrize("subject, many", [
    ("ZZ-INV-ACME-CFC-00001 to 00007", True), ("CFC-1-7", True), ("CFC-00001 & CFC-2", True), ("TQ-5 and TQ-6", True), ("CFC-5, 6", True),
    ("ZZ-INV-ACME-CFC-00001 - PIP_24 inch", False), ("CFC-00001-24 inch pipe", False), ("CFC-5 - 2 pumps", False), ("CFC-5 and tank", False),
    ('CFC-5, 6" valve', False), ("CFC-00001, 24 inch pipe", False), ("CFC-00001 and 2 pumps", False), ("CFC-5, 6 valves", False),
    ("TQ-00012-00001", False), ("CFC-00001 to 7 Response", True), ("CFC-00001, 00002 and 00005", True), ("CFC-00001-00007", True),
])  # fmt: skip
def test_a_range_is_not_a_number(subject, many):
    assert S.is_range(subject) is many


def _note(query_id: str) -> str | None:
    with db.connect() as conn:
        return conn.execute("SELECT draft_note FROM technical_queries WHERE id=?", (query_id,)).fetchone()[0]


@pytest.fixture()
def asked(monkeypatch):
    out: list[str] = []
    monkeypatch.setattr(D, "claude_only", lambda: True)
    monkeypatch.setattr(D, "enqueue", lambda q, c: out.append(q))
    return out


def test_a_form_company_answered_gets_our_own_reply_and_shows_that_answer_beside_it(asked):
    F.split_query(_mail("Response", {"x.pdf": _form("CFC-00907", "Which lining?", ANSWER), "y.pdf": _form("CFC-00908", "Which roof?")}))
    new, done = _queries()[f"{PRE}CFC-908"], _queries()[f"{PRE}CFC-907"]
    for q in (new, done):
        assert D.after_preparation(q, {"user_id": "u1"})
    assert asked == [new, done] and F.given_answer(new) is None and F.given_answer(done)
    D._note(done, F.ANSWERED_NOTE)  # a query noted before this change still shows the words
    item = {"id": done, "draft_note": _note(done), "ready": {"draft_note": _note(done)}}
    shown = F.with_answer(item)
    assert "painted lining is not required for the tank and the drawing stands" in shown["company_text"] and shown["ready"]["draft_note"] == shown["draft_note"] != F.ANSWERED_NOTE
    assert F.with_answer({**item, "attachment_text_hidden": True})["draft_note"] == F.ANSWERED_NOTE  # a viewer who may not read the file
    # once the app has a reply of its own, COMPANY's words stay beside it for the engineer to compare
    both = F.with_answer({"id": done, "drafts": [{"answer": "Accepted."}]})
    assert "drawing stands" in both["company_text"] and "company_text" not in F.with_answer({"id": done, "drafts": [1], "attachment_text_hidden": True})
    assert "company_text" not in F.with_answer({"id": new, "drafts": [1]})
    D.written(done)
    assert _note(done) is None


def test_a_scanned_form_is_judged_by_the_apps_own_reading_of_it(asked):
    F.split_query(_mail("Response", {f"{PRE}CFC-00907.pdf": _pdf([""])}))
    done = _queries()[f"{PRE}CFC-907"]
    assert F.given_answer(done) is None  # not read yet
    with db.connect() as conn:
        doc = conn.execute("SELECT document_id FROM query_attachments WHERE split_from IS NOT NULL").fetchone()[0]
        conn.execute("DELETE FROM pages WHERE document_id=?", (doc,))
        conn.execute("INSERT INTO pages(document_id, page_no, text, char_count, batch_no) VALUES (?, 1, ?, 99, 1)", (doc, f"Which lining?\n{EVAL}\n{ANSWER}\nQuery Closed: Yes / No"))
    assert "painted lining is not required" in F.given_answer(done)
    assert D.after_preparation(done, {"user_id": "u1"}) and asked == [done]


def test_a_word_form_with_an_empty_company_box_is_not_answered():
    F.split_query(_mail("Response", {"w.docx": _word("CFC-00907", "Which lining?"), "x.docx": _word("CFC-00908", "Which?", ANSWER.replace("\n", " "))}))
    assert set(_queries()) == {None, f"{PRE}CFC-907", f"{PRE}CFC-908"} and F.given_answer(_queries()[f"{PRE}CFC-908"]) and F.given_answer(_queries()[f"{PRE}CFC-907"]) is None


def test_a_form_whose_one_box_company_has_filled_is_answered_and_its_words_never_reach_the_writer():
    """23 Dec 2026: one of twenty forms held COMPANY's evaluation and an empty resolution box; the app took it as open and wrote its reply with those words before it."""
    from app import correspondence as C
    from app import technical_query_material as M

    words, box2 = ANSWER.replace("\n", " "), "COMPANY RESOLUTION/INSTRUCTION TO PROCEED ACCORDING TO EVALUATION"
    F.split_query(_mail("Response", {"x.docx": _word("CFC-00908", "Which lining?", words, box2, ""), "y.docx": _word("CFC-00907", "Which roof?", "", box2, "")}))
    begun, empty = _queries()[f"{PRE}CFC-908"], _queries()[f"{PRE}CFC-907"]
    assert "painted lining is not required" in F.given_answer(begun) and F.given_answer(empty) is None
    with db.connect() as conn:
        for q in (begun, empty):
            doc = conn.execute("SELECT a.document_id FROM query_attachments a JOIN query_messages m ON m.id=a.message_id WHERE m.query_id=?", (q,)).fetchone()[0]
            for n, text in enumerate(F.pages_of(doc), start=1):
                conn.execute("INSERT INTO pages(document_id, page_no, text, char_count, batch_no) VALUES (?, ?, ?, 99, 1)", (doc, n, text))
        given = M.material(conn, begun, None)[0]
        assert "Which lining?" in given and C.REPLY_HIDDEN in given and "painted lining" not in given
        assert C.REPLY_HIDDEN not in M.material(conn, empty, None)[0]
        of = lambda q: conn.execute("SELECT a.document_id FROM query_attachments a JOIN query_messages m ON m.id=a.message_id WHERE m.query_id=?", (q,)).fetchone()[0]  # noqa: E731
        assert M.form_begun(of(begun)) and not M.form_begun(of(empty))  # and no picture of that form's page is shown either


def test_companys_words_are_taken_whole_and_nothing_of_the_contractors(monkeypatch):
    """Two reviews, 23 Dec 2026: words behind "Note:" or "CONTRACTOR shall:" were left in, and an enclosure lost its own text."""
    from app import correspondence as C
    from app import technical_query_material as M

    box2 = "COMPANY RESOLUTION/INSTRUCTION TO PROCEED ACCORDING TO EVALUATION"
    inside = ["Not accepted at all.", "Note: the lid stays.", "CONTRACTOR shall do the following:", "Position the lid at the shed."]
    pages = ["Header\nWhich lining?", "\n".join(["Header", f"{EVAL}:", *inside[:2], box2, *inside[2:], "Query Closed: No", "Note: kept"]), "Header\nAttachment 1\nThe lid data."]
    said, rest, _ended = C.own_reply(pages)
    assert said == " ".join(inside) and rest == [pages[0], f"Header\n{EVAL}:\n{C.REPLY_HIDDEN}\n{box2}\n{C.REPLY_HIDDEN}\nQuery Closed: No\nNote: kept", pages[2]]
    for foot in ("Position Name Signature", "Attachment 2: lid list", "CONTRACTOR'S RESPONSE", "Contractor final comments:", "CONTRACTOR'S PROPOSAL", "Question:"):
        assert C.own_reply([f"Which?\n{EVAL}\nKeep it.\n{box2}\nAs above.\n{foot}\nThe lid data."])[1][0].endswith(f"{foot}\nThe lid data."), foot
    assert C.own_reply([f"Which?\n{EVAL}\n{box2}\nWrite here", "The contractor's next page."])[0] == ""
    # a title printed again by the page break, a wrapped line that starts like a foot, a numbered title
    twice = [f"Which?\n7. {EVAL}\nThe red lid is refused.", f"{EVAL}\nSee\nAttachment 3: the blue lid is refused.\nQuery Closed: No"]
    assert C.own_reply(twice)[0] == "The red lid is refused. See Attachment 3: the blue lid is refused."
    assert not any("refused" in page for page in C.own_reply(twice)[1])
    short = [f"Which lid is right for the shed?\n{EVAL}\nCOMPANY confirms that the red lid shall be used on the shed.\n{box2}\nCONTRACTOR shall proceed with the red lid.\nQuery Closed: No"]
    assert F.own_reply_of("none", "f.pdf", short)[0] == "COMPANY confirms that the red lid shall be used on the shed. CONTRACTOR shall proceed with the red lid."
    # in a printed form a word in the box may be the form's own: only what reads like a reply is one
    for own in ("Approved \u2610 Rejected \u2610", "Initials:", "For COMPANY:", "Lead Engineer    Project Manager", "Attachments: None"):
        assert F.own_reply_of("none", "f.pdf", [f"Which lid is right for the shed?\nCOMPANY Response:\n{own}\nName:\nSignature:\nDate:"]) is None, own
    assert F.own_reply_of("none", "f.pdf", [f"Which lid is right for the shed?\n{EVAL}\n{box2}\nShed Works form 2"]) is None  # a page's foot is no answer
    with db.connect() as conn:  # an enclosure is given whole, whatever it reads like
        conn.execute("INSERT INTO documents(id, filename, sha256, size_bytes, stored_path, status, uploaded_at) VALUES ('enc', 'e.pdf', 'enc', 1, '/nowhere/e.pdf', 'completed', '2026-01-01')")
        conn.execute("INSERT INTO pages(document_id, page_no, text, char_count, batch_no) VALUES ('enc', 1, ?, 9, 1)", (f"{EVAL}\nThe old lid was not accepted by COMPANY.\nQuery Closed: Yes",))
        assert "The old lid was not accepted" in M._attachment(conn, "enc", 1, "application/pdf")
        conn.execute("UPDATE pages SET text='', needs_ocr=1 WHERE document_id='enc'")  # a scanned form: the app's own reading of the page tells
        conn.execute("INSERT INTO page_ocr(document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no) VALUES ('enc', 1, ?, 9, 'x', 'x', 300, 1, 1, '2026-01-01', 1)", (f"Which?\n{EVAL}\nThe old lid was not accepted by COMPANY.\nQuery Closed: Yes",))
        monkeypatch.setattr(M.part_search, "readings_of", lambda *a, **k: [{"label": "Page picture", "document_id": "enc", "page_no": 1, "status": "read", "text": "The old lid was not accepted."}])
        assert "not accepted" not in M._attachment(conn, "enc", 1, "application/pdf", "enc.pdf") and "not accepted" in M._attachment(conn, "enc", 1, "application/pdf")


@pytest.mark.parametrize("under", [["Senior Engineer", "Owner Rep.", "Note: if this query changes the lid list, a separate order is needed", "and nobody starts before it."],
                                   ["Lid effect Yes No", "Shed effect: Yes / No"], ["Lid effect:", "Yes No", "Effect on the shed (if any):", "Yes No"], ["Lid effect: Yes No / Shed effect: Yes No"], ["Lead Engineer", "Shed Manager:"],
                                   ["LID IMPACT", "Yes", "No", "SHED IMPACT", "Yes", "No"], ["LID IMPACT:", "Yes", "No"], ["LID IMPACT", "Yes No"],
                                   ["Name:", "Signature:", "Date:"], ["Name: J. Doe", "Position: Shed Engineer", "Signature:", "Date:"], ["Responsible Engineer: J. Doe"], ["J. Doe", "Lead Engineer"], ["Date: 12 Mar 2026"], ["Prepared by: Reviewed by: Approved by:"]])  # fmt: skip
def test_what_the_form_prints_of_itself_under_a_box_is_no_answer(under):
    """24 Dec 2026, 132 stored forms: a page break inside the table of signatures left the signing places and the printed note under the title printed again."""
    from app import correspondence as C

    pages = [f"Which lid is right?\n{EVAL}\nWrite here", "\n".join([EVAL, *under, "Query Closed: No"])]
    assert C.own_reply(pages)[0] == "" and C.own_reply(pages)[1] == pages and F.own_reply_of("none", "f.pdf", pages) is None
    for beside in ("TBA", "Date: 12 Mar 2026", "Shed Engineer"):
        assert C.own_reply(["Which lid is right?\nCOMPANY Response: " + beside + "\n" + "\n".join([*under, "Query Closed: No"])])[0] == ""
    for words in (["The red lid stays."], ["No."], ["Yes, and no blue lid."], ["The blue lid is accepted. Cost effect: Yes No"], ["Blue lid is accepted.", "Cost effect: Yes No"], ["Use the flat head"], ["Name: use the red lid"], ["Red lid", "Lead Engineer"], ["Date: the lid is accepted from May."], ["Yes"], ["LID IMPACT", "Yes"], ["Position: option B"], ["Date: 14 days after delivery"], ["Blue lid may be used: \uf0fe Yes \uf0a8 No"], ["Blue lid may be used: \u2705 Yes No"], ["LID IMPACT", "\u2612 Yes", "\u2610 No"], ["The lid has no impact", "Yes No"], ["CONTRACTOR may use steel lids here: \u2612 Yes \u2610 No"], ["Senior Engineer", "Note: the blue lid is acceptable for all boxes"], ["-" * 200 + " Yes, the blue lid."], ["Approved", "Note: the red lid only."], ["The lid is chosen by the", "project manager"], ["Lid effect Yes No", "The red lid stays."]):
        assert C.own_reply([f"Which?\n{EVAL}", "\n".join([EVAL, *words, "Query Closed: No"])])[0] == " ".join(words)


@pytest.mark.parametrize("foot", ["Name Position Signature", "Query closed", "Approved by:"])
@pytest.mark.parametrize("ask", ["Question:", "Contractor Question:", "Clarification Required:"])
@pytest.mark.parametrize("answer", ["Response:", "COMPANY Response:"])
def test_an_empty_form_of_two_pages_that_prints_its_titles_on_each_is_not_answered(ask, answer, foot):
    from app import correspondence as C

    head = f"Blue Shed Works\nTechnical Query\nQuery No: 9\nSubject: lid\n{ask}\n"
    for number in ("\nPage {} of 2", ""):
        for one, two in (("Can the lid be blue here instead of red?", "Please confirm the hinge is made of steel.\n"), ("Can the lid be blue here instead of red?", "")):
            pages = [f"{head}{one}\n{answer}{number.format(1)}", f"{head}{two}{answer}\n{foot}{number.format(2)}"]
            assert F.own_reply_of("none", "f.pdf", pages) is None
    runs_on = [f"{head}The lid is blue and\n{answer}\nPage 1 of 2", f"Blue Shed Works\nmust the hinge be steel as well?\n{answer}\n{foot}\nPage 2 of 2"]
    assert F.own_reply_of("none", "f.pdf", runs_on) is None
    written = [pages[0], f"{head}Please confirm the hinge.\n{answer}\nCOMPANY confirms that the hinge shall be of steel as shown.\n{foot}"]
    assert C.own_reply(written)[0] == "COMPANY confirms that the hinge shall be of steel as shown."
    for number in ("Page 1 of 2", "- 1 -"):
        over = [f"{head}Can the lid be blue here?\nCOMPANY Response:\n{number}", "Blue Shed Works\nTechnical Query\nCOMPANY has no objection to the blue lid.\nThe hinge shall be of steel as shown.\nDate: 3 May 2026"]
        assert F.own_reply_of("none", "f.pdf", over)[0].startswith("COMPANY has no objection to the blue lid. The hinge shall be of steel as shown.")


def test_a_reply_is_never_written_into_another_queries_form():
    mail = _mail(f"{PRE}CFC-00901 - Pipes", {"CFC-00902.docx": SIX["b.docx"], "a.docx": SIX["a.docx"]})
    query = tq.get(mail, "u1", True, True) | {"drafts": [{"id": "d1", "answer": "Accepted.", "model": "m", "version": 1}]}
    got = R.build(query, lambda _d: True)
    assert got["kind"] == "word" and got["filename"].startswith("a")
    other = next(c["attachment_id"] for c in got["choices"] if c["filename"] == "CFC-00902.docx")
    got = R.build(query, lambda _d: True, other)
    assert got["placed"] == "letter" and "not this query's own form" in got["fallback"]


def test_reading_a_long_covering_text_takes_no_time():
    import time

    start = time.perf_counter()
    for text in ("please " * 20000 + "x", "a-" * 20000, "._" * 100000, "review, " * 5000 + "?", "Please review " + "a-b-TQ-5, " * 3000 + "pump."):
        F._asked(text)
    assert time.perf_counter() - start < 3


def test_only_a_package_right_before_the_kind_makes_a_number_no_whole_number():
    assert not F.whole_number(f"{PRE}PKG-3-CFC-8") and not F.whole_number("PKG-3-CFC-8")
    assert F.whole_number(f"{PRE}CFC-901") and F.whole_number(f"PKG-1-{PRE}CFC-901")


def test_one_letter_written_twice_in_the_forms_number_is_still_the_querys_own_form():
    assert F.same_number("ZZ-ACME-INV-CFC-7", "ZZ-ACME-INV-CFC-7") and F.same_number("ZZ-ACME-INV-CFC-7", "ZZ-ACMME-INV-CFC-7")
    for other in ("ZZ-ACME-INV-CFC-8", "ZZ-ACME-INV-TQ-7", "ZZ-ACNE-INV-CFC-7", "ZZ-BETA-INV-CFC-7", "ZZ-ACMMME-INV-CFC-7", "Z-ACME-INV-CFC-7", "ACME-CFC-7", "CFC-7", None):
        assert not F.same_number(other, "ZZ-ACME-INV-CFC-7") and not F.same_number("ZZ-ACME-INV-CFC-7", other)
    query = _mail(f"{PRE.replace('ACME', 'ACMME')}CFC-00907 Lining", {"w.docx": _word("CFC-00907", "Which lining?", ANSWER.replace("\n", " "))})
    held = tq.get(query, "u1", True, True)
    offered = [{"attachment_id": a["id"], **a} for a in held["messages"][0]["attachments"]]
    assert F.given_answer(query) and F.other_forms(held, offered) == {}


def test_beside_a_form_with_the_number_itself_a_near_number_is_another_querys_form(monkeypatch):
    monkeypatch.setattr(F, "pages_of", lambda document_id: [document_id])
    monkeypatch.setattr(F, "number_of", lambda name, pages: (pages[0], pages[0], False))
    own, near = "ZZ-ACME-INV-CFC-7", "ZZ-ACMME-INV-CFC-7"
    rows = [{"attachment_id": n, "filename": n, "document_id": n} for n in (own, near)]
    assert F.other_forms({"ref_key": own}, rows) == {near: near} and F.other_forms({"ref_key": own}, rows[1:]) == {}


def test_a_form_that_writes_the_number_with_one_letter_less_is_said_before_the_approval():
    item = {"ref_key": "ZZ-ACMME-INV-CFC-7", "ref_display": "ZZ-ACMME-INV-CFC-00007", "messages": [{"is_inbound": 1, "attachments": [{"filename": "ZZ-ACME-INV-CFC-00007.docx"}]}]}
    assert "ZZ-ACME-INV-CFC-00007, the e-mail ZZ-ACMME-INV-CFC-00007" in F.number_note(item)
    by_page = {**item, "messages": [], "attachment_context": [{"text": "Code: ZZ-ACME-INV-CFC-00007\nThe tank."}]}
    assert F.number_note(by_page)
    for name in ("ZZ-ACMME-INV-CFC-00007.docx", "ZZ-ACME-INV-CFC-00008.docx", "drawing.pdf"):
        assert F.number_note({**item, "messages": [{"attachments": [{"filename": name}]}]}) is None
