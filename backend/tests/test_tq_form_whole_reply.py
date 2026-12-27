"""A reply is never cut off in the contractor's form (audit of 28 Dec 2026: 3 of 12 items stood in a PDF field, 1 of 12 in a Word row of a
fixed height, and the app said "Written into"). It is shown whole, else it stands on added pages, else the app says so. Invented forms."""

from __future__ import annotations

import io
import zipfile

import pymupdf
import pytest

from app import technical_query_return as R
from app import tq_form_overlap as O
from tests import tq_forms_pdf as PF
from tests import tq_forms_word as WF

ITEM = "Item {i}: COMPANY does not accept the invented valve of size {i}00 mm, because the invented specification asks for a larger one."


def _paras(items: int):
    text = "**Company evaluation**\n" + "\n\n".join(ITEM.format(i=i) for i in range(1, items + 1)) + "\n**Resolution / instruction**\n- CONTRACTOR shall supply the LASTWORD valve."
    return R.reply_paragraphs({}, {"answer": text})


def _field(limit: int = 0, high: float = 124, name: str = "field_1") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((40, 200), "COMPANY RESPONSE", fontsize=10)
    w = pymupdf.Widget()
    w.field_type, w.field_name, w.rect = pymupdf.PDF_WIDGET_TYPE_TEXT, name, pymupdf.Rect(40, 206, 559, 206 + high)
    if limit:
        w.text_maxlen = limit
    page.add_widget(w)
    return doc.tobytes()


def _shown(pdf: bytes) -> str:
    """What stands on the drawn pages: the fields made part of the page, their cut lines gone."""
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    doc.bake()
    return "".join("".join(p.get_text().split()) for p in doc)


@pytest.mark.parametrize("name", ["field_1", "Company response"], ids=["field under a label", "field by its name"])
@pytest.mark.parametrize("draft", [True, False])
def test_a_reply_longer_than_the_field_stands_whole_on_added_pages(name, draft):
    out, done = R.fill_pdf(_field(name=name), _paras(12), draft)
    assert done["placed"] == "appended" and done["why"] == R.FIELD_TOO_SMALL
    assert "LASTWORD" in _shown(out) and _shown(out).count("Item12") == 1
    doc = pymupdf.open(stream=out, filetype="pdf")
    assert not next(iter(doc[0].widgets())).field_value  # the form's own page is as it came


def test_a_field_with_a_limit_of_letters_is_not_filled_past_it():
    out, done = R.fill_pdf(_field(limit=60), _paras(1), False)
    assert done["placed"] == "appended" and "LASTWORD" in _shown(out)


@pytest.mark.parametrize("items", [1, 3, 5])
def test_a_reply_that_fits_is_in_the_field_whole_and_in_a_size_that_can_be_read(items):
    out, done = R.fill_pdf(_field(), _paras(items), False)
    assert done["placed"] == "in_form" and "LASTWORD" in _shown(out)
    w = next(iter(pymupdf.open(stream=out, filetype="pdf")[0].widgets()))
    assert w.text_fontsize >= R.MIN_PT


def test_no_length_of_reply_is_ever_cut():
    for items in range(1, 13):
        out, _done = R.fill_pdf(_field(), _paras(items), False)
        assert all(f"Item{i}:" in _shown(out) for i in range(1, items + 1)) and "LASTWORD" in _shown(out), items


def test_the_invented_forms_with_a_large_field_are_filled_in_it():
    for form in (PF.pdf_acro_named(), PF.pdf_acro_unnamed()):
        out, done = R.fill_pdf(form, _paras(2), False)
        assert done["placed"] == "in_form" and "LASTWORD" in _shown(out)


def _row(rule: str) -> bytes:
    row = WF.tr(WF.tc(WF.p(), w=9000))
    at = row.index(">") + 1
    row = f'{row[:at]}<w:trPr><w:trHeight w:val="800" w:hRule="{rule}"/></w:trPr>{row[at:]}'
    return WF.docx(WF.tbl(WF.tr(WF.tc(WF.lab("COMPANY RESPONSE"), w=9000)), row, WF.tr(WF.tc(WF.p(WF.r("Signature")), w=9000)), grid=(9000,)))


def _xml(data: bytes) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()


def test_a_word_row_of_a_fixed_height_grows_with_the_reply():
    out, done = R.fill_word(_row("exact"), _paras(12), False)
    assert done["placed"] == "in_form" and 'w:val="800" w:hRule="atLeast"' in _xml(out) and "LASTWORD" in _xml(out)


def test_only_the_rows_around_the_answer_change():
    fixed = '<w:trPr><w:trHeight w:hRule="exact" w:val="300"/></w:trPr>'
    foot = WF.tr(WF.tc(WF.p(WF.r("Signature")), w=9000))
    at = foot.index(">") + 1
    form = WF.docx(WF.tbl(WF.tr(WF.tc(WF.lab("COMPANY RESPONSE"), w=9000)), WF.tr(WF.tc(WF.p(), w=9000)), foot[:at] + fixed + foot[at:], grid=(9000,)))
    assert _xml(R.fill_word(form, _paras(2), False)[0]).count('w:hRule="exact"') == 1


def _page(*lines: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    for i, line in enumerate(lines):
        page.insert_text((40, 60 + 14 * i), line, fontsize=9)
    return doc.tobytes()


def _made(tmp_path, data: bytes, placed="in_form"):
    path = tmp_path / "form.pdf"
    path.write_bytes(data)
    return {"path": str(path), "kind": "pdf", "placed": placed, "where": "the invented form", "paras": _paras(2)}


def test_a_form_that_still_hides_words_is_said_not_ready_first(tmp_path):
    made = _made(tmp_path, _page("Company resolution", ITEM.format(i=1)))
    assert not R.sentence(made).startswith("NOT READY")  # nobody has looked at its pages yet
    shown = R.view(made)
    assert shown["cut"] and shown["note"].startswith(O.CUT_OFF) and shown["pages"]
    assert R.sentence(made).startswith(O.CUT_OFF) and R.cut_off(made)


def test_a_whole_reply_is_not_said_to_be_cut(tmp_path):
    # the form prints its own titles, and the drawing breaks a word at the line's end
    whole = _page("COMPANY evaluation of the query", ITEM.format(i=1), ITEM.format(i=2).replace("specification", "speci-"), "fication", "CONTRACTOR shall supply the LASTWORD valve.")
    made = _made(tmp_path, whole)
    shown = R.view(made)
    assert shown["cut"] is False and shown["note"] is None and R.sentence(made) == "Written into: the invented form."


def test_the_check_mail_says_it_as_the_first_point(tmp_path):
    from app import technical_query_check_mail as mail

    assert mail._form_points(_made(tmp_path, _page(ITEM.format(i=1)))) == [O.CUT_OFF]
    assert mail._form_points(_made(tmp_path, _page(ITEM.format(i=1)), "appended")) == []


def test_a_look_that_fails_says_nothing_and_breaks_nothing(tmp_path):
    assert R.cut_off({"path": str(tmp_path / "gone.pdf"), "placed": "in_form"}, draw=True) is False


def _two_fields(high: float) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    for n, title in enumerate(("COMPANY EVALUATION", "COMPANY RESOLUTION")):
        page.insert_text((40, 200 + 250 * n), title, fontsize=10)
        w = pymupdf.Widget()
        w.field_type, w.field_name, w.rect = pymupdf.PDF_WIDGET_TYPE_TEXT, f"box_{n}", pymupdf.Rect(40, 206 + 250 * n, 559, 206 + 250 * n + high)
        page.add_widget(w)
    return doc.tobytes()


def test_a_form_with_two_titled_fields_too_small_for_the_reply_gets_added_pages():
    out, done = R.fill_pdf(_two_fields(30), _paras(12), False)
    assert done["placed"] == "appended" and done["why"] == R.FIELD_TOO_SMALL and "LASTWORD" in _shown(out)


def test_two_titled_fields_large_enough_are_filled():
    out, done = R.fill_pdf(_two_fields(200), _paras(4), False)
    assert done["placed"] == "in_form" and "LASTWORD" in _shown(out) and "Item4:" in _shown(out)


@pytest.mark.parametrize("hidden", [True, False])
def test_an_approved_reply_in_a_form_that_hides_words_is_not_passed_on_as_ready(tmp_path, monkeypatch, hidden):
    from app import technical_query_check_mail as mail
    from app import technical_query_hold, technical_query_records

    monkeypatch.setattr(technical_query_hold, "why", lambda _item: None)
    monkeypatch.setattr(technical_query_records, "for_email", lambda _item: None)
    monkeypatch.setattr(mail, "passed_on_before", lambda _item: [])
    monkeypatch.setattr(mail, "_name", lambda _item: "TQ-1")
    looks = [hidden]  # looked at once: a second look could say something else
    monkeypatch.setattr(R, "cut_off", lambda _made, draw=False: looks.pop())
    raw, _kind = mail.compose({"drafts": [{"version": 1}]}, {**_made(tmp_path, _page("x")), "approved": True, "filename": "form.pdf"}, to="a@example.org", code="1")
    said = raw.decode()
    assert ("Approved, but the form is not ready" in said) is hidden and ("for you to send" in said.split("MIME")[0]) is not hidden
    assert ("NOT READY" in said) is hidden


def test_a_word_form_that_could_not_be_drawn_is_drawn_again_at_the_next_look(tmp_path, monkeypatch):
    path = tmp_path / "form.docx"
    path.write_bytes(_row("atLeast"))
    made = {**_made(tmp_path, b""), "path": str(path), "kind": "word"}
    answers = [None, _page(ITEM.format(i=1))]
    monkeypatch.setattr(R, "_word_to_pdf", lambda _data: answers.pop(0))
    assert R.cut_off(made, draw=True) is False and R.cut_off(made, draw=True) is True
