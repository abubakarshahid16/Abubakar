"""The forms reviewer B of #2325 built (invented names and values only), one test per layout that put the answer in the wrong box, and
the draft-file rules: the red draft line never over the contractor's print, and the answer in the same place in the draft and in the
approved file. PRINCIPLE: when in doubt the headed 'COMPANY reply' section is appended; a box is never guessed; the sentence on
screen says what was done."""

from __future__ import annotations

import base64
import io
import re
import zipfile

import pymupdf
import pytest

from app import technical_query_return as R

from . import tq_forms_pdf as PF
from . import tq_forms_word as WF

ANSWER = """COMPANY does not accept seal flush plan 53A for pump P-901.

1. Plan 53B shall be provided as specified in clause 8.5.3 of the invented pump specification.
2. The barrier fluid shall be as listed in the invented lube oil schedule."""
CFC = """Item 1: Not accepted. The casing design pressure shall be 45 barg.
Item 2: Accepted.
Item 3: Not accepted. The hydrotest shall be held for 30 minutes minimum."""


def paras(md: str = ANSWER):
    return R.reply_paragraphs({"evidence": []}, {"id": "d1", "answer": md, "citations_json": "[]"})


def doc_xml(data: bytes) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()


def texts(xml: str) -> list[str]:
    return re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", xml)


def appended(data: bytes, md: str = ANSWER, draft: bool = False) -> tuple[str, dict]:
    out, done = R.fill_word(data, paras(md), draft)
    assert done["placed"] == "appended", done
    xml = doc_xml(out)
    heading = xml.index(R.APPENDED_HEADING)
    assert xml.index(paras(md)[0].text()[:20]) > heading  # the answer sits only in the added section
    assert xml.count(paras(md)[0].text()[:20]) == 1
    return xml, done


# ---------------------------------------------------------------- Word: the WRONG layouts of review B


def test_b2_cfc_with_some_items_already_answered_gets_the_section():
    """One answer row per item, two already holding an earlier answer: all three replies once went into item 3's row."""
    xml, done = appended(WF.form_b2(), CFC)
    assert "one answer row per item" in done["why"]
    assert "Rev 0: Not accepted. 45 barg required." in texts(xml) and "Rev 0: Accepted." in texts(xml)


@pytest.mark.parametrize("fill", ["Pending", "TBA", "N/A", "-", "to follow"])
def test_d_placeholder_in_the_answer_box_is_never_replaced_and_no_spacer_row_is_taken(fill):
    xml, done = appended(WF.form_d(fill))
    assert fill in texts(xml) and f"already holds '{fill}'" in done["why"]
    assert "Status" in done["why"] or "Company Response" in done["why"]
    sentence = R.sentence({"kind": "word", **done, "why_appended": done.get("why")})
    assert sentence.startswith("Added at the end") and "Nothing on the form was changed" in sentence


def test_i_the_answer_never_takes_the_empty_cells_list_numbering():
    out, done = R.fill_word(WF.form_i_numbered_cell(), paras(), False)
    assert done["placed"] == "in_form"
    xml = doc_xml(out)
    at = xml.index("COMPANY does not accept")
    para = xml[xml.rindex("<w:p>", 0, at) : at]
    assert "<w:numPr" not in para and "ListNumber" not in para
    # the reply's own numbers stay as written, once
    assert "1. " in "".join(texts(xml)) and "1. 1. " not in "".join(texts(xml))


def test_i_a_numbered_paragraph_style_is_dropped_too():
    form = WF.docx(WF.HEAD + WF.p() + WF.tbl(WF.tr(WF.tc(WF.lab("Company response")), WF.tc(WF.p(style="ListNumber")))))
    out, done = R.fill_word(form, paras(), False)
    assert done["placed"] == "in_form"
    xml = doc_xml(out)
    at = xml.index("COMPANY does not accept")
    assert "ListNumber" not in xml[xml.rindex("<w:p>", 0, at) : at]


def test_p1_numbered_label_is_found_and_the_response_by_name_box_is_not_an_answer_place():
    body = WF.HEAD + WF.p() + WF.tbl(WF.tr(WF.tc(WF.lab("1. Query")), WF.tc(WF.p(WF.r(WF.Q)))),
                                     WF.tr(WF.tc(WF.lab("2. Company Response")), WF.tc(WF.p())),
                                     WF.tr(WF.tc(WF.lab("Response by")), WF.tc(WF.p())),
                                     WF.tr(WF.tc(WF.lab("Date")), WF.tc(WF.p())))
    out, done = R.fill_word(WF.docx(body), paras(), False)
    assert done["placed"] == "in_form" and "the box beside '2. Company Response'" in done["where"]
    xml = doc_xml(out)
    by = xml.index(">by<")  # the label 'Response by' (Word splits it into two runs)
    assert xml.index("COMPANY does not accept") < by  # written beside the label, never into the name box below it


@pytest.mark.parametrize("label", ["2. Company Response", "2.0 Company response", "Company response (Rev 1)", "3) COMPANY REPLY:"])
def test_numbered_and_revision_marked_labels_are_reply_labels(label):
    assert R.is_reply_label(label)


@pytest.mark.parametrize("label", ["Response by", "Reply by", "ResponseBy", "RespondedBy", "Response date", "Reply No."])
def test_name_date_and_number_boxes_are_not_reply_labels(label):
    assert not R.is_reply_label(label)


def test_a_column_heading_uses_only_the_one_box_directly_below():
    one = WF.tbl(WF.tr(WF.tc(WF.lab("Company response")), WF.tc(WF.lab("Query"))), WF.tr(WF.tc(WF.p()), WF.tc(WF.p(WF.r(WF.Q)))))
    _out, done = R.fill_word(WF.docx(WF.HEAD + WF.p() + one), paras(), False)
    assert done["placed"] == "in_form" and "the box under 'Company response'" in done["where"]
    # an empty row of the same layout lower down is a second candidate: no guess
    two = WF.tbl(WF.tr(WF.tc(WF.lab("Company response")), WF.tc(WF.lab("Query"))), WF.tr(WF.tc(WF.p()), WF.tc(WF.p(WF.r(WF.Q)))),
                 WF.tr(WF.tc(WF.p()), WF.tc(WF.p())))
    appended(WF.docx(WF.HEAD + WF.p() + two))


def test_markup_in_the_answer_box_survives_after_the_answer():
    cell = ('<w:tc><w:p><w:bookmarkStart w:id="7" w:name="ans"/><w:del w:id="9" w:author="C"><w:r><w:delText>old words</w:delText>'
            '</w:r></w:del><w:bookmarkEnd w:id="7"/></w:p></w:tc>')
    out, done = R.fill_word(WF.docx(WF.HEAD + WF.p() + WF.tbl(WF.tr(WF.tc(WF.lab("Company response")), cell))), paras(), False)
    xml = doc_xml(out)
    assert done["placed"] == "in_form" and "old words" in xml and 'w:name="ans"' in xml
    assert xml.index("COMPANY does not accept") < xml.index("old words")


@pytest.mark.parametrize("make", [WF.form_a, WF.form_a2, WF.form_c, WF.form_e_merged, WF.form_e_nested, WF.form_g_tracked,
                                  WF.form_h_landscape, WF.form_n_earlier])
def test_the_forms_with_one_sure_place_still_take_the_answer_there(make):
    out, done = R.fill_word(make(), paras(), False)
    assert done["placed"] == "in_form", done
    assert doc_xml(out).count("COMPANY does not accept") == 1


@pytest.mark.parametrize("name", sorted(WF.WORD_FORMS))
def test_every_word_form_keeps_the_contractors_words_and_other_parts(name):
    data = WF.WORD_FORMS[name]()
    md = CFC if name.startswith("b") else ANSWER
    for draft in (False, True):
        out, done = R.fill_word(data, paras(md), draft)
        old, new = texts(doc_xml(data)), texts(doc_xml(out))
        it = iter(new)
        assert all(any(t == x for x in it) for t in old), (name, draft)
        a, b = zipfile.ZipFile(io.BytesIO(data)), zipfile.ZipFile(io.BytesIO(out))
        assert all(a.read(n) == b.read(n) for n in a.namelist() if n != "word/document.xml")
        assert done["placed"] in {"in_form", "appended"} and (done["placed"] == "in_form" or done["why"])


def test_word_draft_and_approved_use_the_same_place():
    for name, make in WF.WORD_FORMS.items():
        data, md = make(), CFC if name.startswith("b") else ANSWER
        _a, done_a = R.fill_word(data, paras(md), False)
        _d, done_d = R.fill_word(data, paras(md), True)
        assert done_a["where"] == done_d["where"], name


# ---------------------------------------------------------------- PDF


def _pdf_spots(data: bytes, needle: str) -> list[tuple[int, tuple]]:
    doc = pymupdf.open(stream=data, filetype="pdf")
    spots = [(p.number, tuple(round(v) for v in r)) for p in doc for r in p.search_for(needle)]
    spots += [(p.number, ("field", w.field_name)) for p in doc for w in p.widgets() or [] if needle in str(w.field_value or "")]
    return spots


def test_j2_a_field_with_a_machine_name_under_the_printed_label_is_filled_not_written_over():
    out, done = R.fill_pdf(PF.pdf_acro_unnamed(), paras(), False)
    assert done["placed"] == "in_form" and "the form field under" in done["where"]
    doc = pymupdf.open(stream=out, filetype="pdf")
    fields = {w.field_name: str(w.field_value or "") for w in doc[0].widgets()}
    assert any("COMPANY does not accept" in v for v in fields.values())
    # no page text written over a field: the only copy of the answer is the field's own
    src = pymupdf.open(stream=PF.pdf_acro_unnamed(), filetype="pdf")
    rects = [w.rect for w in src[0].widgets()]
    for block in doc[0].get_text("words"):
        if block[4] == "accept":
            assert any(pymupdf.Rect(block[:4]).intersects(r) for r in rects)  # it is the field's appearance, inside the field


def test_a_field_is_never_counted_as_free_space():
    doc = pymupdf.open(stream=PF.pdf_acro_unnamed(), filetype="pdf")
    labels = R._label_lines(doc)
    assert len(labels) == 1
    area = R._free_area(doc[0], labels[0][1])
    assert area is None or not any(area.intersects(w.rect) for w in doc[0].widgets())


@pytest.mark.parametrize("name", sorted(PF.PDF_FORMS))
def test_pdf_draft_and_approved_put_the_answer_in_the_same_place(name):
    data, md = PF.PDF_FORMS[name](), CFC if name.startswith("b") else ANSWER
    approved, done_a = R.fill_pdf(data, paras(md), False)
    draft, done_d = R.fill_pdf(data, paras(md), True)
    first = paras(md)[0].text()[:20]
    assert _pdf_spots(approved, first) == _pdf_spots(draft, first) != []
    assert done_a["where"] == done_d["where"]


@pytest.mark.parametrize("name", sorted(PF.PDF_FORMS))
def test_pdf_draft_line_is_never_over_the_contractors_print(name):
    data, md = PF.PDF_FORMS[name](), CFC if name.startswith("b") else ANSWER
    out, done = R.fill_pdf(data, paras(md), True)
    src = pymupdf.open(stream=data, filetype="pdf")
    doc = pymupdf.open(stream=out, filetype="pdf")
    found = 0
    for page in doc:
        for hit in page.search_for(R.DRAFT_LABEL):
            found += 1
            if page.number < src.page_count:
                old = [pymupdf.Rect(w[:4]) for w in src[page.number].get_text("words")]
                old += [pymupdf.Rect(i["bbox"]) for i in src[page.number].get_image_info()]
                old += [w.rect for w in src[page.number].widgets() or []]
                assert not any((hit & o).get_area() > 1 for o in old), (name, page.number)
    assert found >= 1 and done["draft_mark"]
    assert not R.fill_pdf(data, paras(md), False)[1].get("draft_mark")


def test_pdf_with_no_free_band_gets_the_draft_line_on_an_added_page():
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((40, 12), "CONTRACTOR TITLE LINE AT THE VERY TOP", fontsize=10)  # print in the top band
    page.insert_text((40, page.rect.height - 6), "Footer line at the very bottom", fontsize=10)  # and in the bottom band
    page.insert_text((40, 60), "Company response:", fontsize=10)
    page.draw_rect(pymupdf.Rect(36, 66, 559, 300), width=0.6)
    data = doc.tobytes()
    out, done = R.fill_pdf(data, paras(), True)
    assert done["placed"] == "in_form" and done["draft_mark"].startswith("an added last page")
    assert pymupdf.open(stream=out, filetype="pdf").page_count == 2


@pytest.mark.parametrize("odd, where", [(None, "page 2"), ("turned", "an added last page (page 3)"), ("stamp", "an added last page (page 3)")])
def test_the_draft_line_takes_a_later_page_before_a_page_of_its_own(odd, where):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((40, 12), "CONTRACTOR TITLE LINE AT THE VERY TOP", fontsize=10)
    page.insert_text((40, page.rect.height - 6), "Footer line at the very bottom", fontsize=10)
    page.insert_text((40, 60), "Company response:", fontsize=10)
    page.draw_rect(pymupdf.Rect(36, 66, 559, 300), width=0.6)
    later = doc.new_page()
    later.insert_text((40, 300), "An invented second page", fontsize=10)
    if odd == "turned":
        later.set_rotation(90)
    elif odd:
        later.add_freetext_annot(pymupdf.Rect(40, 4, 300, 28), "INVENTED STAMP")
    out, done = R.fill_pdf(doc.tobytes(), paras(), True)
    made = pymupdf.open(stream=out, filetype="pdf")
    assert done["draft_mark"] == where and made.page_count == (3 if odd else 2) and made[-1].search_for(R.DRAFT_LABEL)


def test_pdf_page_limit_and_picture_size():
    doc = pymupdf.open()
    for _ in range(R.MAX_PDF_PAGES + 1):
        doc.new_page(width=200, height=200)
    with pytest.raises(R.FormError):
        R.fill_pdf(doc.tobytes(), paras(), False)
    big = pymupdf.open()
    big.new_page(width=14000, height=14000)
    pages, total = R._pdf_pages(big.tobytes())
    png = base64.b64decode(pages[0].split(",", 1)[1])
    picture = pymupdf.Pixmap(png)
    assert total == 1 and max(picture.width, picture.height) <= R.MAX_PICTURE_PX
