"""What of a query's mail and papers is not read is said, and what code can read is read before the reply (28 Dec 2026).
Invented numbers and text; no model, no network."""

from __future__ import annotations

import base64
import io
import re
import zipfile

import pytest

from app import db, docx_reader, gmail_client
from app import document_parts as DP
from app import technical_queries as tq
from app import technical_query_material as M
from app import technical_query_records as REC
from app import technical_query_unread as U
from tests.test_tq_bundle_split import PRE, store  # noqa: F401 - `store` is the fixture
from tests.test_tq_files_split import _form, _mail

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:v="urn:schemas-microsoft-com:vml"'


def _run(text: str, props: str = "") -> str:
    return f'<w:r><w:rPr>{props}</w:rPr><w:t xml:space="preserve">{text}</w:t></w:r>'


def _p(*runs: str) -> str:
    return f"<w:p>{''.join(runs)}</w:p>"


def _cell(text: str) -> str:
    return f"<w:tc>{_p(_run(text))}</w:tc>"


def _docx(*body: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("word/document.xml", f"<w:document {NS}><w:body>{''.join(body)}</w:body></w:document>")
    return out.getvalue()


def _text(tmp_path, *body: str) -> str:
    path = tmp_path / "invented.docx"
    path.write_bytes(_docx(*body))
    return "\n".join(docx_reader.read_structure(path).pages)


def _papers(query_id: str) -> list[str]:
    with db.connect() as conn:
        return [r[0] for r in conn.execute("SELECT a.document_id FROM query_attachments a JOIN query_messages m ON m.id=a.message_id "
                                           "WHERE m.query_id=? AND a.document_id IS NOT NULL ORDER BY a.rowid", (query_id,))]  # fmt: skip


def _pages(document_id: str, *texts: str) -> None:
    with db.connect() as conn:
        conn.execute("DELETE FROM pages WHERE document_id=?", (document_id,))
        for n, text in enumerate(texts, 1):
            conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,needs_ocr,batch_no) VALUES(?,?,?,?,?,0)", (document_id, n, text, len(text), int(not text)))
        conn.execute("UPDATE documents SET status='ready',page_count=? WHERE id=?", (len(texts), document_id))


def _material(query_id: str, **kw) -> str:
    with db.connect() as conn:
        return M.material(conn, query_id, None, **({"room": M.SESSION_ROOM} | kw))[0]


def _received(query_id: str, *days: str) -> None:
    with db.connect() as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM query_messages WHERE query_id=? ORDER BY rowid", (query_id,))]
        for message, day in zip(ids, days, strict=True):
            conn.execute("UPDATE query_messages SET received_at=? WHERE id=?", (f"{day}T08:00:00Z", message))


def _told(query_id: str) -> str:
    return "\n".join(r["line"] for r in tq.get(query_id, "u1", True, True)["attachment_reading"])


# ------------------------------------------------------------------ a Word file (S3)


def test_word_rows_and_cells_inside_a_fill_in_field_are_read(tmp_path):
    table = (f"<w:tbl><w:tr>{_cell('Pressure')}<w:sdt><w:sdtContent>{_cell('12 bar')}</w:sdtContent></w:sdt></w:tr>"
             f"<w:sdt><w:sdtContent><w:tr>{_cell('Lid type')}{_cell('B')}</w:tr></w:sdtContent></w:sdt></w:tbl>")  # fmt: skip
    text = _text(tmp_path, table)
    assert "| Pressure | 12 bar |" in text and "| Lid type | B |" in text


def test_word_signs_of_a_symbol_font_stay(tmp_path):
    text = _text(tmp_path, _p(_run("lid "), '<w:r><w:sym w:font="Symbol" w:char="F0B3"/></w:r>', _run(" 50 mm "),
                              '<w:r><w:sym w:font="Symbol" w:char="F0B1"/></w:r>', _run("2")),
                 _p(_run("gap \uf0a3 3 mm", '<w:rFonts w:ascii="Symbol"/>')))  # fmt: skip
    assert "lid \u2265 50 mm \u00b12" in text and "gap \u2264 3 mm" in text


def test_a_sign_that_is_not_known_is_said(tmp_path):
    path = tmp_path / "invented.docx"
    path.write_bytes(_docx(_p(_run("lid "), '<w:r><w:sym w:font="Invented Signs" w:char="F041"/></w:r>', _run(" 50 mm"))))
    s = docx_reader.read_structure(path)
    assert "[a sign the app cannot read]" in s.pages[0] and any("unknown font" in n for n in s.notes)


def test_crossed_out_words_are_not_read_as_valid(tmp_path):
    text = _text(tmp_path, _p(_run("The gap is "), _run("5", "<w:strike/>"), _run("0 mm", "<w:strike/>"), _run(" 40 mm"),
                              _run(" or less", '<w:strike w:val="0"/>')))  # fmt: skip
    assert text.strip() == "The gap is [crossed out: 5 0 mm] 40 mm or less" or text.strip() == "The gap is [crossed out: 50 mm] 40 mm or less"


@pytest.mark.parametrize(("before", "up", "read"), [("5 x 10", "6", "5 x 10^6"), ("10", "\u22123", "10^\u22123"), ("20 m", "2", "20 m2"), ("the 5", "th", "the 5th")])
def test_a_raised_number_is_a_power_and_not_one_more_digit(tmp_path, before, up, read):
    text = _text(tmp_path, _p(_run(before), _run(up, '<w:vertAlign w:val="superscript"/>'), _run(" units")))
    assert text.strip() == f"{read} units"


def test_the_ticked_boxes_of_a_form_are_seen(tmp_path):
    def box(state: str) -> str:
        return f'<w:r><w:fldChar w:fldCharType="begin"><w:ffData><w:checkBox>{state}</w:checkBox></w:ffData></w:fldChar></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>'

    text = _text(tmp_path, _p(box('<w:default w:val="0"/><w:checked/>'), _run("Cost"), box('<w:default w:val="0"/>'), _run("Time"),
                              box('<w:default w:val="1"/>'), _run("Safety"), box('<w:default w:val="1"/><w:checked w:val="0"/>'), _run("Other")))  # fmt: skip
    assert text.strip() == "\u2612 Cost \u2610 Time \u2612 Safety \u2610 Other"


# ------------------------------------------------------------------ an e-mail (T9)


def _part(mime: str, text: str = "", *parts, **headers) -> dict:
    return {"mimeType": mime, "body": {"data": base64.urlsafe_b64encode(text.encode()).decode(), "size": len(text)}, "parts": list(parts),
            "headers": [{"name": k.replace("_", "-"), "value": v} for k, v in headers.items()]}  # fmt: skip


def _read(*parts) -> gmail_client.GmailMessage:
    return gmail_client.normalize_message({"id": "1", "payload": _part("multipart/mixed", "", *parts)})


def test_a_plain_footer_does_not_replace_a_question_in_html():
    body = _read(_part("text/html", "<p>Please confirm the 50 mm lid.</p>"), _part("text/plain", "This message was scanned.")).body
    assert "Please confirm the 50 mm lid." in body and "This message was scanned." in body


@pytest.mark.parametrize(("plain", "kept"), [("Please view this e-mail in HTML.", False), ("Please confirm  the 50 mm lid.\r\nRegards", True)])
def test_of_two_versions_the_one_that_holds_the_text_is_read(plain, kept):
    body = _read(_part("multipart/alternative", "", _part("text/plain", plain), _part("text/html", "<p>Please confirm the 50 mm lid.</p><p>Regards</p>"))).body
    assert "50 mm lid" in body and (body == plain) is kept


@pytest.mark.parametrize("more", ["<table><tr><td>Lid A</td><td>80 mm</td></tr></table>", "<p>Only in red.</p>", "<p>Confirm 50 mm.</p>"])
def test_what_only_the_html_version_says_is_not_lost(store, more):  # noqa: F811
    same = "Please confirm the thickness of the invented lid is 50 mm as our drawing shows it, with kind regards"
    mail = _read(_part("multipart/alternative", "", _part("text/plain", same), _part("text/html", f"<p>{same}</p>{more}")))
    written = _material(_mail(f"{PRE}CFC-00901 Lid", {}, body=mail.body))
    assert gmail_client.visible(more) in written and written.count(same) == 1


def test_the_plain_version_stays_when_it_says_all_or_the_html_one_is_nearly_empty():
    long = "Please confirm the thickness of the invented lid is 50 mm <https://x.example/a1b2c3?d=99>"
    same = "<p>Please confirm the thickness of the invented lid is <a href='https://x.example/a1b2c3?d=99'>50 mm</a></p>"
    for html, exact in ((same, True), ("<p>Please confirm the thickness now</p>", False)):
        body = _read(_part("multipart/alternative", "", _part("text/plain", long), _part("text/html", html))).body
        assert body.startswith(long) and (body == long) is exact


@pytest.mark.parametrize("more", ["<table><tr><td>COMPANY Response</td><td>Scrap it</td></tr></table>", "<table><tr><td>COMPANY Decision</td><td>Scrap it</td></tr></table>",
                                  "<table><tr><td>Lid A</td><td>80 mm</td></tr></table>", "<p>Scrap it</p>"])  # fmt: skip
@pytest.mark.parametrize("title", ["COMPANY Response:", "COMPANY Evaluation:", "COMPANY Resolution:"])
def test_what_only_the_html_version_says_never_opens_companys_answer(store, title, more):  # noqa: F811
    lines = ["Please confirm the thickness of the invented lid is 50 mm as our drawing shows it.", "", title, "The purple lid is the one.", "", "The bolts are M20."]
    html = "".join(f"<p>{x}</p>" for x in lines) + more
    mail = _read(_part("multipart/alternative", "", _part("text/plain", "\n".join(lines)), _part("text/html", html)))
    written = _material(_mail(f"{PRE}CFC-00901 Lid", {}, body=mail.body))
    assert "purple" not in written and "Scrap it" not in written
    assert "The bolts are M20." in written and "More stands in the formatted version" in written


@pytest.mark.parametrize(("css", "cross"), [("", "<s>50</s>"), (".n{text-decoration:line-through}", "<span class=n>50</span>")])
@pytest.mark.parametrize("title", ["COMPANY Response:", "COMPANY Reply:", "COMPANY Evaluation:"])
def test_a_word_crossed_out_beside_companys_answer_does_not_open_it(store, title, css, cross):  # noqa: F811
    plain = f"Use 50 40 mm for the invented lid of our drawing.\n\n{title}\nThe purple lid is accepted.\n\nOur bolts are M20."
    html = f"<style>{css}</style>" + "".join(f"<p>{x}</p>" for x in plain.replace("50", cross, 1).split("\n") if x)
    mail = _read(_part("multipart/alternative", "", _part("text/plain", plain), _part("text/html", html)))
    written = _material(_mail(f"{PRE}CFC-00901 Lid", {}, body=mail.body))
    assert "purple" not in written and "crossed out" in written and "Our bolts are M20." in written


@pytest.mark.parametrize("same", ["Please confirm the thickness of the invented lid is 50 mm as our drawing shows it.",
                                  "Please find below the COMPANY response to our earlier invented query on the lid:"])  # fmt: skip
def test_a_form_title_that_begins_like_an_address_line_is_not_one(same):
    html = f"<p>{same}</p><table><tr><td>{'Lid' if 'COMPANY' in same else 'To be completed by COMPANY:'}</td><td>Scrap it</td></tr></table>"
    body = _read(_part("multipart/alternative", "", _part("text/plain", same), _part("text/html", html))).body
    assert "Scrap" not in body and "More stands" in body


def test_a_link_of_the_plain_version_stays_when_the_html_one_holds_a_table():
    plain = "Please confirm the thickness of the invented lid. See drawing here <https://x.example/DWG-77>"
    html = "<p>Please confirm the thickness of the invented lid. See drawing <a href='https://x.example/DWG-77'>here</a></p><table><tr><td>Lid A</td><td>80 mm</td></tr></table>"
    body = _read(_part("multipart/alternative", "", _part("text/plain", plain), _part("text/html", html))).body
    assert body == f"{plain}\n\n[Only in the formatted version of this e-mail:]\nLid A | 80 mm"


@pytest.mark.parametrize("rule", ["p.n{text-decoration:line-through}", ".n{text-decoration:line-through} .n{text-decoration:none}"])
def test_a_style_class_that_does_not_cross_this_word_out_is_not_said(rule):
    assert gmail_client.visible(f"<style>{rule}</style><span class=n>50</span> mm") == "50 mm"


def test_words_crossed_out_by_a_style_class_are_said():
    html = "<html><head><STYLE>p.a, span.Old {color:red; text-decoration: line-through}\n.b{color:blue}</STYLE></head><p>Use <span class='x old'>50</span> <span class=b>40</span> mm</p>"
    assert gmail_client.visible(html) == "Use [crossed out: 50] 40 mm"


def test_crossed_out_words_powers_and_cells_of_an_html_mail():
    html = ("<p>Use <s>50</s> 40 mm, not <span style='text-decoration:line-through'>30</span>; 5x10<sup>6</sup> on 3 m<sup>2</sup></p>"
            "<table><tr><td>Lid A<td>10</tr><tr><td><p>Lid B</p></td><td></td><td><p>20</p></td></tr></table><p>End")  # fmt: skip
    body = _read(_part("multipart/alternative", "", _part("text/plain", "Use 50 40 mm, not 30; 5x106 on 3 m2 Lid A 10 Lid B 20 End"), _part("text/html", html))).body
    assert body.split("\n") == ["Use [crossed out: 50] 40 mm, not [crossed out: 30] ; 5x10^6 on 3 m2", "Lid A | 10", "Lid B | | 20", "End"]


def test_a_table_that_only_lays_out_the_page_keeps_its_lines():
    html = "<table><tr><td><p>Dear all,</p><p>Please confirm.</p><table><tr><td>A</td><td>1</td></tr></table></td></tr></table>"
    assert _read(_part("text/html", html)).body.split("\n") == ["Dear all,", "Please confirm.", "A | 1"]


def test_the_cells_and_powers_of_an_html_mail_reach_the_writer(store):  # noqa: F811
    html = "<p>Please confirm <s>50</s> 40 mm at 5x10<sup>6</sup>?</p><table><tr><td>Lid A</td><td>10</td></tr></table>"
    mail = _read(_part("multipart/alternative", "", _part("text/plain", "Please see the HTML version."), _part("text/html", html)))
    written = _material(_mail(f"{PRE}CFC-00901 Lid", {}, body=mail.body))
    assert "[crossed out: 50] 40 mm at 5x10^6" in written and "Lid A | 10" in written


def test_very_deep_html_is_read():
    assert "lid 50 mm" in _read(_part("text/html", "<div>" * 5000 + "lid 50 mm" + "</div>" * 5000)).body


# ------------------------------------------------------------------ pictures in the mail itself (T13)


def _with_picture(number: str, mid: str, size: int, name="image001.png") -> str:
    item, _ = tq.import_message({"provider": "synthetic", "mailbox_id": "box", "provider_message_id": mid, "from_address": "sender@vendor.example", "to_addresses": [],
                                 "subject": f"{PRE}{number} Lid", "body": "Please see the sketch below.",
                                 "attachments": [{"filename": name, "media_type": "image/png", "size_bytes": size, "inline_picture": True}]}, "u1", True, True)  # fmt: skip
    return item["id"]


def test_a_sketch_in_the_mail_is_said_and_a_signature_is_not(store):  # noqa: F811
    sketch, signed, icon = _with_picture("CFC-00901", "m1", 90_000), _with_picture("CFC-00902", "m2", 11_000), _with_picture("CFC-00903", "m3", 2_000)
    _with_picture("CFC-00904", "m4", 11_000, "image007.png")  # the same signature in another query's mail
    assert "1 picture stands in the e-mail itself and was not read" in _told(sketch)
    assert "were not read; they may be sketches" in _material(sketch)
    assert [a["picture_not_read"] for a in tq.get(sketch, "u1", True, True)["messages"][0]["attachments"]] == [True]
    for other in (signed, icon):
        assert "e-mail itself" not in _told(other) and "sketches" not in _material(other)
        assert [a["picture_not_read"] for a in tq.get(other, "u1", True, True)["messages"][0]["attachments"]] == [False]


def test_a_pasted_picture_without_a_file_name_is_known():
    got = _read(_part("text/plain", "See below"), _part("image/png", "x" * 90, Content_ID="<a>")).attachments
    assert [(a["filename"], a["inline_picture"]) for a in got] == [("picture in the e-mail", True)]


# ------------------------------------------------------------------ what the writer and the engineer are given (T7, T8, T11, T12, T14)


def test_the_newest_mail_is_whole_when_the_thread_is_too_long(store):  # noqa: F811
    q = _mail(f"{PRE}CFC-00901 Lid", {}, body="FIRST words. " + "Old thread. " * 2500)
    _mail(f"RE: {PRE}CFC-00901 Lid", {}, mid="m2", body="CORRECTION use 80 mm, not 50 mm. LAST")
    _received(q, "2026-12-01", "2026-12-20")
    text = _material(q)
    assert "CORRECTION use 80 mm, not 50 mm. LAST" in text and "FIRST words." in text and "more characters of e-mail 1 were not given" in text
    assert len(text) < M.SESSION_ROOM[1] + 2_000
    # a point for the one who decides, once, not a note two folds deep (28 Dec 2026)
    got = tq.get(q, "u1", True, True)
    assert sum("characters of the others were left out" in m for m in got["ready"]["marks"]) == 1 and "left out" not in _told(q)


def test_the_room_is_kept_with_many_mails():
    texts = [f"E-mail {n}: " + "x" * 5_000 for n in range(1, 41)]
    out = M._newest_whole(texts, 20_000)
    assert len(out) == 40 and out[-1] == texts[-1] and sum(len(t) for t in out) < 20_000 + 40 * 100
    assert M._newest_whole(texts[:2], 20_000) == texts[:2]


def test_two_forms_say_which_mail_and_day_they_came_with(store):  # noqa: F811
    q = _mail(f"{PRE}CFC-00901 Lid", {"r0.pdf": _form("CFC-00901", "Please confirm the 50 mm lid.")})
    _mail(f"RE: {PRE}CFC-00901 Lid", {"r1.pdf": _form("CFC-00901", "Please confirm the 80 mm lid.")}, mid="m2")
    _received(q, "2026-12-01", "2026-12-20")
    for document, size in zip(_papers(q), ("50", "80"), strict=True):
        _pages(document, f"Code: {PRE}CFC-00901\nPlease confirm the {size} mm lid.")
    text = _material(q)
    assert '"r0.pdf", with e-mail 1 of 2026-12-01, document' in text and '"r1.pdf", with e-mail 2 of 2026-12-20, document' in text
    assert "E-mail 2 (2026-12-20)" in text and "the one of the later e-mail is the newer" in text


def test_an_empty_page_is_named_and_does_not_count_as_read(store, monkeypatch):  # noqa: F811
    from app import technical_query_items, technical_query_questions

    q = _mail(f"{PRE}CFC-00901 Lid", {"r0.pdf": _form("CFC-00901", "x")}, body="Please confirm the 50 mm lid?")
    document = _papers(q)[0]
    _pages(document, "Intro page.", "", " \n\u00a0", "End.")
    assert "[NOT READ in this attachment: pages 2 to 3 (no word could be read there" in _material(q)
    assert "r0.pdf: not read: pages 2 to 3" in _told(q)
    monkeypatch.setattr(technical_query_questions, "from_pages", lambda *a, **k: ([], "none_found"))
    monkeypatch.setattr(technical_query_questions, "record_consent", lambda *a: None)
    monkeypatch.setattr(technical_query_items, "search", lambda *a, **k: {"hits": [], "coverage": {"line": "x"}})
    tq.prepare_evidence(q, frozenset([document]), "u1", True, True, "u1")
    line = next(r for r in tq.get(q, "u1", True, True)["attachment_reading"] if r["filename"])
    assert line["pages_read"] == 2 and "of 4, but no word could be read on pages 2 to 3" in line["line"]
    with db.connect() as conn, conn:  # read as a picture later: nothing is missing any more
        for page in (2, 3):
            DP.put(conn, document, "page_picture", page, method=DP.CLAUDE_MCP, state=DP.READ, text="what it is: drawing\nlid", page_no=page, file_sha256=DP.file_sha(conn, document))
    assert "NOT READ" not in _material(q)


BOXED = ('<w:r><w:pict><v:shape><v:textbox><w:txbxContent>' + _p(_run("BOXED lid 77 mm")) + "</w:txbxContent></v:textbox></v:shape></w:pict></w:r>")  # fmt: skip


def test_the_words_of_a_text_box_reach_the_first_reply_and_an_unread_picture_is_said(store):  # noqa: F811
    q = _mail(f"{PRE}CFC-00901 Lid", {"f.docx": _docx(_p(_run("Please look at the box below."), BOXED), _p(_run("And at this drawing here."), "<w:r><w:drawing/></w:r>"))})
    document = _papers(q)[0]
    _pages(document, "Please look at the box below.\nAnd at this drawing here.")
    assert "BOXED" not in _material(q)
    with db.connect() as conn:
        U.read_by_code(conn, q)
        first = DP.of(conn, document)
        U.read_by_code(conn, q)
        assert DP.of(conn, document) == first
    text = _material(q)
    assert "BOXED lid 77 mm" in text and "[NOT READ in this attachment: 1 picture." in text and "f.docx: not read: 1 picture." in _told(q)


def test_a_picture_read_after_the_reply_is_said(store):  # noqa: F811
    q = _mail(f"{PRE}CFC-00901 Lid", {"f.docx": _docx(_p(_run("Look at this.")))})
    document = _papers(q)[0]
    _pages(document, "Look at this.")
    with db.connect() as conn, conn:
        conn.execute("INSERT INTO query_drafts(id,query_id,version,answer,model,created_at) VALUES('d',?,1,'reply','claude','2026-12-20T08:00:00Z')", (q,))
        DP.put(conn, document, "picture", 1, method=DP.CLAUDE_MCP, state=DP.READ, text="what it is: logo or decoration\nA logo", file_sha256=DP.file_sha(conn, document))
    assert "only after this reply" not in _told(q)
    with db.connect() as conn, conn:
        DP.put(conn, document, "picture", 2, method=DP.CLAUDE_MCP, state=DP.READ, text="what it is: drawing\nlid 80", file_sha256=DP.file_sha(conn, document))
        conn.execute(f"UPDATE {DP.TABLE} SET at='2099-01-01T00:00:00+00:00'")
    assert "1 picture of the Word papers was read only after this reply was written" in _told(q)


def test_a_paper_that_came_after_the_reply_on_record_is_said_and_not_given(store, monkeypatch):  # noqa: F811
    q = _mail(f"{PRE}CFC-00901 Lid", {"r0.pdf": _form("CFC-00901", "x")})
    _mail(f"RE: {PRE}CFC-00901 Lid", {"r1.pdf": _form("CFC-00901", "y")}, mid="m2")
    for document in _papers(q):
        _pages(document, "Please confirm the lid.")
    monkeypatch.setattr(REC, "for_email", lambda item: {"state": REC.REPLIED, "replied_on": "2026-12-10", "source": "register"})
    _received(q, "2026-12-01", "2026-12-20")
    assert "1 paper came with a later e-mail, on or after the day of the reply on record (2026-12-10). It was not given to the AI" in _told(q)
    assert "Please confirm the lid." not in _material(q, answered=True)
    _received(q, "2026-12-01", "2026-12-09")
    assert "after the reply on record" not in _told(q)


# ------------------------------------------------------------------ COMPANY's answer never comes in with the new readings (reviews of 28 Dec 2026)

GE = '<w:r><w:sym w:font="Symbol" w:char="F0B3"/></w:r>'
UP = '<w:vertAlign w:val="superscript"/>'
BOX = "<w:r><w:pict><v:shape><v:textbox><w:txbxContent>{}</w:txbxContent></v:textbox></v:shape></w:pict></w:r>"


TICK = '<w:r><w:fldChar w:fldCharType="begin"><w:ffData><w:checkBox><w:default w:val="1"/></w:checkBox></w:ffData></w:fldChar></w:r>'


@pytest.mark.parametrize("answer", [
    (_run("The invented lid stays blue."), "</w:p><w:p>", TICK),
    (TICK,),
    (_run("The invented lid stays blue."), "</w:p><w:p>", GE.replace("F0B3", "F057")),
    (_run("The invented lid shall be "), GE, _run(" 50 mm thick")),
    (_run("The invented gap is 5 "), GE.replace("F0B3", "F06D"), _run("m")),
    (_run("The invented lid holds 10"), _run("6", UP), _run(" cycles")),
    (_run("The invented lid is 40 mm"), _run("50 mm", "<w:strike/>"), _run(".")),
])
def test_a_text_box_after_companys_answer_with_signs_in_it_stays_out(store, answer):  # noqa: F811
    from app import technical_query_company_words as W
    from tests.test_tq_files_split import EVAL

    paper = _docx(_p(_run(f"Code: {PRE}CFC-00908")), _p(_run("Please confirm which lid is needed?")), _p(_run(EVAL)), _p(*answer),
                  _p(BOX.format(_p(_run("Agreed, use the purple lid.")))), _p(_run("Query Closed: Yes / No")))  # fmt: skip
    q = _mail(f"{PRE}CFC-00908", {f"{PRE}CFC-00908.docx": paper})
    (doc,) = _papers(q)
    with db.connect() as conn:
        path = conn.execute("SELECT stored_path FROM documents WHERE id=?", (doc,)).fetchone()[0]
    from app import stored_paths

    pages = docx_reader.read_structure(stored_paths.local(path)).pages
    _pages(doc, *pages)
    assert W.closed_parts(doc, pages) == {("picture", 1)}
    stored_before = [re.sub(r"[\u2265\u03bc^]|\\[crossed out: |\\]", "", p) for p in pages]  # as the reader left it until 28 Dec 2026
    assert W.closed_parts(doc, stored_before) == {("picture", 1)}
    with db.connect() as conn:
        U.read_by_code(conn, q)
    given = _material(q)
    assert "which lid is needed" in given and "purple" not in given


HEAD = f"Code: {PRE}CFC-00908\nPlease confirm which lid is needed?\n"


@pytest.mark.parametrize("rows", [
    "| COMPANY Response | Agreed, use the purple lid. |",
    "| COMPANY Evaluation | \u2612 Accepted purple \u2610 Rejected |",
    "| 4 | COMPANY Response: | Purple. |",
    "| COMPANY Response |  |  | \u2612 purple \u2610 Rejected |",
    "| COMPANY Evaluation | \u2610 purple \u2713 \u2610 Rejected |",
    "| COMPANY Evaluation | \u2610 Accepted | \u2612 purple |",
    "| COMPANY Evaluation | \u2610 Accepted \u2610 Rejected | Agreed, purple lid |",
    "| CONTRACTOR Query | Blue lid | COMPANY Response | Agreed, purple lid |",
    "| CONTRACTOR Query | COMPANY Response |\n| Blue lid | Agreed, purple lid |\n| Green lid | \u2612 purple \u2610 Rejected |",
    "| COMPANY Response |  |\n| Decision | Agreed, purple lid |",
    "| COMPANY Response: Agreed, purple lid |  |", "| COMPANY Decision | Agreed, purple lid |",
])
@pytest.mark.parametrize("numbered", [True, False])
def test_companys_answer_in_a_table_is_not_given_and_the_rest_is(rows, numbered):
    from app import technical_query_company_words as W

    page = (HEAD if numbered else HEAD.split("\n", 1)[1]) + rows + "\nQuery Closed: Yes / No"
    (given,) = W.separate("Query form.docx", [page], f"{PRE}CFC-908")
    assert "urple" not in given and "which lid is needed" in given and ("left out here" in given or "not shown here" in given)
    assert all(word in given for word in ("Blue lid", "Green lid") if word in rows)


@pytest.mark.parametrize("rows", [
    "| COMPANY Decision | \u2612 Accepted \u2610 Rejected |", "| COMPANY Approval | \u2610 Accepted | \u2611 Rejected |", "| Decision | \u2612 | Accepted | \u2610 | Rejected |",
    "| Item | COMPANY Review Status |\n| 1 | \u2612 Accepted \u2610 Rejected |", "COMPANY Final Decision:\n\u2612 Accepted\n\u2610 Rejected",
    "COMPANY Disposition: \u2612 Accepted \u2610 Rejected", "| For COMPANY use only |\n| \u2612 Accepted \u2610 Rejected |", "| Response | \u2612 Accepted \u2610 Rejected |",
    "COMPANY Decision:\n\u2610 Accepted\n\u2612 Rejected", "| COMPANY Approval |  |\n| Accepted | \u2610 |\n| Rejected | \u2612 |", "| Outcome | \u2610 Accepted \u2612 Rejected |", "COMPANY Decision\n| \u2610 | Accepted |\n| \u2612 | Rejected |",
])
def test_a_tick_beside_a_title_that_may_be_companys_is_not_told(rows):
    from app import technical_query_company_words as W

    page = f"{HEAD}| Discipline | \u2612 Piping \u2610 Civil |\n{rows}"
    pages = [{"filename": "x.docx", "page": 1, "text": page}]
    given = W.for_the_app(W.context(pages, f"{PRE}CFC-908"), f"{PRE}CFC-908")[0][0]["text"]
    assert given.count("\u2612") + given.count("\u2611") == 1 and "\u2612 Piping \u2610 Civil" in given


@pytest.mark.parametrize("rows", ["| COMPANY Evaluation | \u2612 Accepted \u2610 Rejected |", "| COMPANY Response | Agreed, the purple lid applies. |",
                                  "| CONTRACTOR Query | COMPANY Response |\n| Blue lid | \u2612 Accepted \u2610 Rejected |"])
@pytest.mark.parametrize("more", ["", "\nCOMPANY Response:\nThe lid is green."])
def test_companys_cells_stay_out_of_a_form_that_asks_nothing_in_words_and_of_one_that_is_not_certain(rows, more):
    from app import technical_query_company_words as W

    page = f"Code: {PRE}CFC-00908\nThe specification gives a 40 mm lid and the data sheet a 50 mm lid.\n{rows}{more}"
    pages = [{"filename": "x.docx", "page": 1, "text": page}]
    given = W.for_the_app(W.context(pages, f"{PRE}CFC-908"), f"{PRE}CFC-908")[0][0]["text"]
    assert "\u2612" not in given and "purple" not in given and "50 mm lid" in given


@pytest.mark.parametrize("rows", [
    "| COMPANY Response | (blank) |", "| COMPANY Response | |", "| COMPANY Evaluation | COMPANY Resolution |", "| Lid | COMPANY shall respond |",
    "| COMPANY Evaluation | \u2610 Accepted \u2610 Not accepted |", "| COMPANY Evaluation | \u2610 | Accepted | \u2610 | Rejected |",
    "| No | CONTRACTOR Query | COMPANY Response | Status |\n| 1 | Which lid is needed? | | Open |", "| # | COMPANY Response | Status |\n| 1 | | Open |",
    "| COMPANY Evaluation | \u2610 Approved \u2610 Approved as noted \u2610 Rejected |", "| 6 | COMPANY Response | \u2610 For information only \u2610 Not accepted, to be resubmitted |",
    "| COMPANY Response |  |  |\nQuery Closed: Yes / No\n| CONTRACTOR note | The lid is blue. |",
])
def test_a_table_without_an_answer_stays_whole(rows):
    from app import technical_query_company_words as W

    assert W.separate("x.docx", [HEAD + rows], f"{PRE}CFC-908") == [HEAD + rows]


@pytest.mark.parametrize("answer", ["<table><tr><td>COMPANY Response</td><td>Agreed, use the purple lid.</td></tr></table>",
                                    "<table><tr><td>COMPANY Response</td><td>Please use the purple lid.</td></tr></table>", "<p>COMPANY Response: Agreed, use the purple lid.</p>",
                                    "<p>COMPANY Response:</p><p>Agreed, use the purple lid.</p>"])
def test_companys_answer_in_the_html_version_alone_is_not_given(answer):
    from app.technical_query_company_words import mail

    body = _read(_part("multipart/alternative", "", _part("text/plain", "This message is in HTML."), _part("text/html", "<p>Which lid is needed for the invented tank in the yard?</p>" + answer))).body
    assert "purple" not in mail(body)


@pytest.mark.parametrize("rows", [
    "{}:\n\u2610 Accepted\n\u2610 Accepted with comments\n\u2612 Rejected", "| {} |  |\n| \u2610 | Accepted |\n| \u2612 | Rejected |",
    "| {0} | \u2610 Accepted |\n| {0} | \u2610 Accepted with comments |\n| {0} | \u2612 Rejected |",
])
@pytest.mark.parametrize("title", ["COMPANY Decision", "COMPANY Evaluation", "Status"])
def test_the_one_choice_without_an_empty_box_is_not_given_away(rows, title):
    from app import technical_query_company_words as W

    pages = [{"filename": "x.docx", "page": 1, "text": HEAD + "\u2612 Piping \u2610 Civil\n" + rows.format(title)}]
    given = W.for_the_app(W.context(pages, f"{PRE}CFC-908"), f"{PRE}CFC-908")[0][0]["text"]
    assert "\u2612 Piping \u2610 Civil" in given and given.count("\u2610") == 1


@pytest.mark.parametrize("choice", ["\u221a Accepted Rejected", "[a sign the app cannot read] Accepted \u2610 Rejected", "\u25a0 Accepted \u2610 Rejected", "Accepted / [crossed out: Rejected]"])
@pytest.mark.parametrize("layout", ["COMPANY Decision: {}", "COMPANY Decision:\n{}", "| Status | {} |", "| COMPANY Approval |  |\n| {} |  |"])
def test_no_mark_of_any_kind_tells_companys_choice(layout, choice):
    from app import technical_query_company_words as W

    page = HEAD + "The gap is [crossed out: 50] 40 mm\n" + layout.format(choice)
    (given,) = W.separate("x.docx", [page], f"{PRE}CFC-908")
    assert "[crossed out: 50] 40 mm" in given and not any(m in given.split("40 mm", 1)[1] for m in ("cannot read", "\u25a0", "\u221a", "crossed out"))
    assert "crossed out" not in W.mail("COMPANY Response: Accepted / [crossed out: Rejected]")


@pytest.mark.parametrize("layout", ["| {} {} |", "{} {}", "| {} (to be completed by the COMPANY Representative only) | {} |", "| {} (to be completed by the COMPANY Representative only) |  |\n| {} |  |",
                                    "{}\nTick one of the following:\n{}", "| {} |  |\n| Name | J. Doe |\n| {} |  |"])
@pytest.mark.parametrize("title", [
    "COMPANY Response", "COMPANY Evaluation", "COMPANY Decision", "Decision", "COMPANY Evaluation - to be completed by COMPANY Representative only",
    "COMPANY Representative to complete this part of the form after review", "To be completed and signed by the authorised COMPANY Representative",
    "Final decision on this query by the COMPANY Representative", "This section is to be completed by the COMPANY Representative",
    "COMPANY EVALUATION OF THE CONFLICT FINDING AND FINAL RESOLUTION", "For COMPANY use only, to be filled in by the engineer in charge of it",
])
def test_the_writer_gets_the_same_text_whichever_choice_is_ticked(layout, title):
    from app import technical_query_company_words as W

    given = set()
    for ticked in range(4):
        words = " ".join(f"{'\u2612' if n == ticked else '\u2610'} {w}" for n, w in enumerate(("Use as is", "Repair", "Rework", "Scrap and replace")))
        pages = [{"filename": "x.docx", "page": 1, "text": HEAD + layout.format(title, words)}]
        given.add(W.for_the_app(W.context(pages, f"{PRE}CFC-908"), f"{PRE}CFC-908")[0][0]["text"])
    assert len(given) == 1


def test_a_tick_in_a_text_box_of_companys_is_not_told():
    from app import technical_query_company_words as W

    given = W.reading("COMPANY Decision\n\u2610 Accepted \u2612 Rejected", f"{PRE}CFC-908")
    assert "\u2612" not in given and "Rejected" in given


def test_companys_answer_in_a_mail_is_still_taken_out_when_the_html_version_crosses_a_word_out():
    from app.technical_query_company_words import mail

    plain = "Dear all\nCOMPANY Response:\nAgreed, use the purple lid.\n\nThe gap is 50 40 mm\nRegards"
    rich = "<p>Dear all</p><p>COMPANY Response:</p><p>Agreed, use the purple lid.</p><p>The gap is <s>50</s> 40 mm</p><p>Regards</p>"
    body = _read(_part("multipart/alternative", "", _part("text/plain", plain), _part("text/html", rich))).body
    assert "purple" not in mail(body) and "40 mm" in mail(body)


def test_text_boxes_and_notes_say_signs_powers_and_crossed_out_words(tmp_path):
    from app import docx_unread

    path = tmp_path / "invented.docx"
    path.write_bytes(_docx(_p(BOX.format(_p(_run("gap "), GE, _run(" 10"), _run("6", UP), _run(" or "), _run("50", "<w:strike/>"), _run("40 mm"))))))
    (part,) = docx_unread.parts(path)
    assert part.text == "gap \u2265 10^6 or [crossed out: 50] 40 mm"


def test_a_part_after_words_with_a_sign_is_still_placed_on_its_page(tmp_path):
    from types import SimpleNamespace

    from app import part_reading
    from app.aim_review import unread

    pages = {1: "The first invented page.", 2: "The invented lid is \u2265 50 mm and holds 10^6 cycles", 3: "End"}
    assert part_reading.page_of("The invented lid is  50 mm and holds 106 cycles", pages) == 2
    assert part_reading.page_of("Size: ............", {1: "The oversized lid", 2: "Size: ............"}) == 2
    assert part_reading.page_of("Item 1.1 Design pressure of it", {1: "Item 11 Design pressure of it", 2: "Item 1.1 Design pressure of it"}) == 2
    assert unread._page_of("The invented lid is  50 mm and holds 106 cycles", SimpleNamespace(pages=pages), 1) == 2


def test_a_power_in_several_runs_and_a_sign_tracked_as_deleted(tmp_path):
    from app import datasheet_inputs as D

    assert "10^12 " in _text(tmp_path, _p(_run("10"), _run("1", UP), _run("2", UP), _run(" cycles")))
    assert "10^-6 " in _text(tmp_path, _p(_run("10"), _run("-", UP), _run("6", UP), _run(" bar")))
    para = D.ET.fromstring(f"<w:p {NS}>{_run('gap ')}<w:del>{GE}</w:del><w:ins>{GE.replace('B3', 'A3')}</w:ins>{_run(' 5')}{_run('0', '<w:dstrike/>')}</w:p>")
    assert " ".join(D._run_text(para).split()) == "gap \u2264 5 [crossed out: 0]"


def test_words_straight_in_a_row_of_an_html_table_stay_and_many_powers_are_read_fast():
    import time

    assert "Total 50 mm" in gmail_client.visible("<table><tr>Total 50 mm<td>a</td></tr></table>")
    start = time.monotonic()
    assert "1^2" in gmail_client.visible("1<sup>2</sup> " * 40_000)
    assert time.monotonic() - start < 5


@pytest.mark.parametrize(("days", "reply", "said"), [
    (("2026-12-01", "2026-12-05"), "2026-12-05", True), (("2026-12-01", "2026-12-05"), None, True),
    (("2026-12-01", "2026-12-05"), "2026-12-06", False), (("2026-12-01", "2026-12-01"), "2026-12-01", True),
])  # fmt: skip
def test_a_paper_that_may_have_come_after_the_reply_is_counted(store, days, reply, said):  # noqa: F811
    q = _mail(f"{PRE}CFC-00908", {"a.pdf": _form("CFC-00908", "Please confirm the lid?")}, mid="m1")
    _mail(f"RE: {PRE}CFC-00908", {"b.pdf": _form("CFC-00908", "Please confirm the blue lid?")}, mid="m2")
    with db.connect() as conn:
        for (message,), day, hour in zip(conn.execute("SELECT id FROM query_messages WHERE query_id=? ORDER BY rowid", (q,)).fetchall(), days, ("08", "15"), strict=True):
            conn.execute("UPDATE query_messages SET received_at=? WHERE id=?", (f"{day}T{hour}:00:00Z", message))
        assert bool(U.after(conn, q, reply)) is said
