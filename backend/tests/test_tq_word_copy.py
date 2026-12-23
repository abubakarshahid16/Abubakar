"""The editable Word copy of a filled PDF form (owner, 23 Dec 2026). Invented forms and words only; no model, no network."""

from __future__ import annotations

import io
import re
import zipfile
from collections import Counter
from xml.etree import ElementTree

import pymupdf
import pytest

from app import access
from app import technical_query_return as R
from app import tq_word_copy as W
from app.main import app

from .test_technical_queries import temp_storage  # noqa: F401 - the fixture is used by name
from .test_tq_company_boxes import (
    EVAL,
    RES,
    band,
    blank,
    furniture,
    pdf_cfc,
    pdf_cfc_split_from_its_box,
    pdf_query,
    reply,
    sides,
    signatures,
)
from .test_tq_return_document import FORM_A, docx
from .test_tq_return_document_routes import _seed, client  # noqa: F401 - the fixture is used by name

pytestmark = pytest.mark.usefixtures("temp_storage")
NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
URL = "/api/technical-queries/q1/returned-document"


def example() -> bytes:
    """A form with a ruled label / value header, a wrapped question, both COMPANY boxes and a ruled sign-off table."""
    doc = pymupdf.open()
    page = blank(doc, 1)[0]
    page.insert_text((190, 50), "Invented clarification form", fontsize=12)
    for i, row in enumerate((("CFC No.", "INV-CFC-00001", "Date", "1 December 2026"), ("Subject", "Vessel V-901 nozzle list", "Status", ""))):
        for x0, x1, text in zip((50, 130, 330, 400), (130, 330, 400, 554), row, strict=True):
            page.draw_rect(pymupdf.Rect(x0, 70 + 20 * i, x1, 90 + 20 * i), width=0.6)
            page.insert_text((x0 + 4, 84 + 20 * i), text, fontsize=9)
    page.insert_textbox(pymupdf.Rect(54, 125, 550, 200), "The invented drawing shows nozzle N1 as DN 80 and the invented datasheet shows it as DN 100. "
                        "The contractor asks which of the two sizes shall be used for the invented vessel, because the order must be placed soon.", fontsize=9)
    y = band(page, 220, EVAL)
    sides(page, y, y + 60)
    y = band(page, y + 72, RES)
    sides(page, y, y + 60)
    y += 80
    for i, row in enumerate((("POSITION", "NAME", "DATE", "SIGNATURE"), ("Responsible Engineer", "", "", ""), ("COMPANY Rep.", "", "", ""))):
        for k, text in enumerate(row):
            page.draw_rect(pymupdf.Rect(50 + 126 * k, y + 20 * i, 176 + 126 * k, y + 20 * i + 20), width=0.6)
            page.insert_text((54 + 126 * k, y + 20 * i + 14), text, fontsize=8)
    return doc.tobytes()


def form(data: bytes) -> dict:
    return R._in_worker({"op": "word"}, data)[0]["form"]


def words(xml: str) -> str:
    """The document's words, one line per paragraph."""
    root = ElementTree.fromstring(xml)
    return "\n".join("".join({"t": e.text or "", "tab": "\t"}.get(e.tag.removeprefix(NS), "") for e in p.iter()) for p in root.iter(f"{NS}p"))


def copy(data: bytes, paras=None, draft: bool = False) -> str:
    return words(f'<w:body xmlns:w="{NS[1:-1]}">{W._document(form(data), paras or reply(2), draft)}</w:body>')


def ordered(text: str, *parts: str) -> None:
    at = [text.index(p) for p in parts]
    assert at == sorted(at), at


@pytest.mark.parametrize("data", [example(), pdf_cfc(), pdf_cfc(box=75), pdf_cfc_split_from_its_box(), pdf_query(), pdf_query(True)],
                         ids=["example", "cfc", "cfc-tall", "cfc-split", "query", "query-two-pages"])
def test_every_printed_word_is_kept_and_the_reply_is_there_once(data):
    text = copy(data)
    printed = Counter(w for page in pymupdf.open(stream=data, filetype="pdf") for w in page.get_text().split())
    lost = printed - Counter(text.split())
    lost.subtract({"Write": 1, "here": 1})  # the prompt the reply takes the place of
    assert not +lost
    for once in ("EVALPART0", "RESPART", "INFOPART", "BASISPART", "COMPANY Rep."):
        assert text.count(once) == 1, once


def test_each_part_stands_under_its_own_title_and_the_sign_off_is_empty():
    ordered(copy(pdf_cfc()), W.LAYOUT_LINE, "Q29:", "Last words", EVAL, "EVALPART1", "BASISPART", RES, "RESPART", "INFOPART", "POSITION", "COMPANY Rep.")
    ordered(copy(pdf_cfc_split_from_its_box()), EVAL, "EVALPART0", RES, "RESPART", "POSITION")
    text = copy(pdf_query())
    ordered(text, "RESPONSE", "EVALPART0", "RESPART", "Query Closed:", "POSITION")
    assert "Write here" not in text


def test_ruled_rows_become_table_cells_and_a_wrapped_question_is_one_paragraph():
    blocks = form(example())["blocks"]
    tables = [b for b in blocks if b[0] == "table"]
    first = [[(c[1][0][1] if c[1] else "") for c in row] for row in tables[0][2]]
    assert first == [["CFC No.", "INV-CFC-00001", "Date", "1 December 2026"], ["Subject", "Vessel V-901 nozzle list", "Status", ""]]
    last = [[(c[1][0][1] if c[1] else "") for c in row] for row in tables[-1][2]]
    assert last == [["POSITION", "NAME", "DATE", "SIGNATURE"], ["Responsible Engineer", "", "", ""], ["COMPANY Rep.", "", "", ""]]
    question = [p for b in blocks if b[0] == "p" for p in b[1] if "DN 80" in p[1]]
    assert len(question) == 1 and question[0][1].endswith("placed soon.")


def test_a_fillable_answer_field_takes_the_reply_and_other_fields_keep_their_words():
    doc = pymupdf.open()
    page = blank(doc, 1)[0]
    for name, y, value in (("Tag", 60, "P-901 invented"), ("Response", 100, ""), ("Reviewer", 200, "A. Invented")):
        field = pymupdf.Widget()
        field.field_name, field.field_type, field.rect, field.field_value = name, pymupdf.PDF_WIDGET_TYPE_TEXT, pymupdf.Rect(60, y, 400, y + 20), value
        page.add_widget(field)
    ordered(copy(doc.tobytes()), "P-901 invented", "EVALPART0", "A. Invented")


def test_pictures_ticks_notes_and_a_scanned_page_are_said():
    doc = pymupdf.open()
    one, two = blank(doc, 2)
    one.insert_text((60, 60), "Invented question about pump P-901", fontsize=10)
    one.add_text_annot((300, 60), "Invented note of the contractor")
    tick = pymupdf.Widget()
    tick.field_name, tick.field_type, tick.rect, tick.field_value = "urgent", pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.Rect(60, 80, 70, 90), True
    one.add_widget(tick)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
    pix.clear_with(120)
    two.insert_image(pymupdf.Rect(50, 50, 500, 700), pixmap=pix)
    text = copy(doc.tobytes())
    assert W.NOTES["pictures"] in text and W.NOTES["ticks"] in text and "from page 2 of the PDF" in text
    assert "Note on page 1 of the PDF: Invented note of the contractor" in text
    ordered(text, "pump P-901", R.APPENDED_HEADING, "EVALPART0")  # no answer box: its own section at the end


def test_a_box_somebody_answered_is_never_joined_by_our_reply():
    doc = pymupdf.open()
    page = blank(doc, 1)[0]
    y = band(page, 200, EVAL)
    page.insert_text((60, y + 15), "Already answered in the invented letter 12", fontsize=8)
    sides(page, y, y + 40)
    signatures(page, y + 60)
    ordered(copy(doc.tobytes()), EVAL, "Already answered", "COMPANY Rep.", R.APPENDED_HEADING, "EVALPART0")


def test_control_characters_and_markup_are_escaped(tmp_path, monkeypatch):
    data = pdf_query()
    monkeypatch.setattr(R, "_stored_bytes", lambda _d: data)
    paras = [R.Para(runs=[("Use <w:p> & \x0b\x00plan\ud800 53B", False, False)])]
    out, name = W.make({"kind": "pdf", "document_id": "d", "approved": True, "paras": paras, "filename": 'a"\r\nb.pdf'})
    assert "Use <w:p> & plan 53B" in words(zipfile.ZipFile(io.BytesIO(out)).read("word/document.xml").decode())
    assert re.fullmatch(r"[A-Za-z0-9._ -]+-Word\.docx", name)


def _xml(got) -> str:
    book = zipfile.ZipFile(io.BytesIO(got.content))
    assert book.testzip() is None
    for part in book.namelist():
        ElementTree.fromstring(book.read(part))
    return book.read("word/document.xml").decode()


def test_the_route_gives_the_draft_before_and_the_clean_copy_after_approval(tmp_path, client):  # noqa: F811
    _seed(tmp_path, status="awaiting_review", form=pdf_query(), filename="TQ-90012 form.pdf")
    got = client.get(f"{URL}/word?attachment_id=a-q1")
    assert got.status_code == 200 and got.headers["cache-control"] == "private, no-store"
    assert 'filename="TQ-90012 form-DRAFT-Word.docx"' in got.headers["content-disposition"]
    xml = _xml(got)
    assert words(xml).startswith(R.draft_top()) and words(xml).count(R.DRAFT_LABEL) == 2
    from app import db

    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='approved' WHERE id='q1'")
    assert R.DRAFT_LABEL in words(_xml(client.get(f"{URL}/word")))  # a status without the engineer's decision is no approval
    with db.connect() as conn:
        conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,decision,created_at) VALUES ('x','q1','d-q1','approve','2026-12-02')")
    got = client.get(f"{URL}/word")
    text = words(_xml(got))
    assert R.DRAFT_LABEL not in text and "highlight" not in _xml(got) and "[S1]" not in text and "to be checked" not in text
    ordered(text, W.LAYOUT_LINE, "RESPONSE", "seal flush plan 53B", "Query Closed:")
    assert client.get(URL).json()["kind"] == "pdf" and client.get(f"{URL}/file").content.startswith(b"%PDF")  # the PDF stays the default


def test_a_held_sentence_is_marked_in_the_draft_only():
    held = [R.Para(runs=[("The invented flange is class 300.", False, True)])]
    data = form(pdf_query())
    assert W._document(data, held, True).count("highlight") == 1 and "highlight" not in W._document(data, held, False)


def test_a_word_form_needs_no_copy_and_a_bad_pdf_is_refused_plainly(tmp_path, client):  # noqa: F811
    _seed(tmp_path, form=docx(FORM_A))
    got = client.get(f"{URL}/word")
    assert got.status_code == 409 and "already in a Word file" in got.text
    _seed(tmp_path, form=b"%PDF-1.4 broken", filename="bad.pdf", query_id="q2")
    assert client.get("/api/technical-queries/q2/returned-document/word").status_code == 409


def test_the_same_access_and_wrong_form_checks_apply(tmp_path, client):  # noqa: F811
    from app import db

    _seed(tmp_path, form=pdf_query(), filename="TQ-90012 form.pdf")
    assert client.get(f"{URL}/word?attachment_id=other").status_code == 404
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET ref_key='inv-tq-00077' WHERE id='q1'")
        conn.execute("UPDATE documents SET filename='INV-TQ-00088.pdf' WHERE id='form-q1'")
        conn.execute("UPDATE query_attachments SET filename='INV-TQ-00088.pdf'")
    assert client.get(URL).json()["kind"] == "letter"
    assert client.get(f"{URL}/word").status_code == 409  # another query's form


@pytest.mark.parametrize(("user", "may_read", "status"), [("u1", {"lib-1", "form-q1"}, 200), ("other", {"lib-1", "form-q1"}, 404),
                                                          ("u1", {"form-q1"}, 403), ("u1", {"lib-1"}, 403)],
                         ids=["reader", "stranger", "no-source", "no-form"])
def test_only_who_may_open_the_query_its_sources_and_its_form_gets_the_copy(tmp_path, client, user, may_read, status):  # noqa: F811
    _seed(tmp_path, form=pdf_query(), filename="TQ-90012 form.pdf")
    app.dependency_overrides[access.current_scope] = lambda: access.AccessScope(
        user_id=user, allowed_document_ids=frozenset(may_read), unrestricted=False)
    got = client.get(f"{URL}/word")
    assert got.status_code == status, got.text[:200]


def _grid(page, y: float, rows: list[list[str]], edges: list[float]) -> None:
    for row in rows:
        for x0, x1, text in zip(edges, edges[1:], row, strict=False):
            page.draw_rect(pymupdf.Rect(x0, y, x1, y + 20), width=0.6)
            page.insert_text((x0 + 4, y + 14), text, fontsize=8)
        y += 20


def _missing(data: bytes) -> list[str]:
    said = Counter(re.findall(r"\S+", copy(data)))
    with pymupdf.open("pdf", data) as doc:
        printed = Counter(w[4] for page in doc for w in page.get_text("words"))
    return sorted((printed - said).elements())


def test_a_header_row_of_the_second_page_with_another_value_is_kept():
    doc = pymupdf.open()
    for size in ("10", "25"):
        page = doc.new_page()
        _grid(page, 60, [["P-901", "Pump", f"DN {size}"], ["Invented", "header", "row"]], [50, 150, 300, 554])
        page.insert_text((60, 200), f"Contractor question: which size of {size}?", fontsize=9)
    text = copy(doc.tobytes())
    assert _missing(doc.tobytes()) == [] and "DN 25" in text and text.count("Contractor question:") == 2


def test_the_last_rows_of_a_long_table_are_no_footer():
    doc = pymupdf.open()
    for n in range(2):
        page = doc.new_page()
        page.insert_text((60, 825), f"Page {n + 1} of 2", fontsize=8)
        _grid(page, 100, [[str(34 * n + k), f"N{34 * n + k}", f"DN {34 * n + k}"] for k in range(34)], [50, 150, 300, 554])
    assert _missing(doc.tobytes()) == []


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_a_page_turned_on_its_side_keeps_every_word_in_the_order_it_is_seen(turn):
    doc = pymupdf.open()
    page = doc.new_page()
    page.set_rotation(turn)
    back = page.derotation_matrix
    for r in range(4):
        for c in range(4):
            page.insert_text(pymupdf.Point(60 + 130 * c, 80 + 120 * r) * back, f"R{r}C{c}", fontsize=9, rotate=turn)
    text = copy(doc.tobytes())
    assert re.findall(r"R\dC\d", text) == [f"R{r}C{c}" for r in range(4) for c in range(4)]


def test_two_edges_almost_on_each_other_and_a_very_wide_table_lose_nothing():
    doc = pymupdf.open()
    page = doc.new_page()
    _grid(page, 100, [["one", "two"], ["three", "four"]], [50, 200, 400])
    page.draw_line((52, 100), (52, 140))
    page.insert_text((46, 114), "touch", fontsize=8)
    _grid(page, 300, [[f"c{i}" for i in range(70)]], [40 + 7.3 * i for i in range(71)])
    assert _missing(doc.tobytes()) == []


def test_short_lines_of_a_page_of_short_lines_are_not_joined():
    doc = pymupdf.open()
    page = doc.new_page()
    for i, line in enumerate(("Question: which size?", "Drawing: invented", "Tag: V-901 of the list")):
        page.insert_text((60, 80 + 14 * i), line)
    assert "Question: which size?\nDrawing: invented\nTag: V-901" in copy(doc.tobytes())


def test_a_large_form_reaches_a_worker_that_starts_slowly(monkeypatch):
    """The first look came before the worker had taken the whole PDF, and the rest was never sent: "too busy to open the PDF" (23 Dec 2026)."""
    import os

    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Company reply")
    doc.embfile_add("lid", os.urandom(400_000))
    monkeypatch.setattr(R, "FIRST_LOOK_SECONDS", 0.001)
    assert len(doc.tobytes()) > 300_000 and form(doc.tobytes())
