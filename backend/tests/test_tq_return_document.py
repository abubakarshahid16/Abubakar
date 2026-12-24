"""The reply inside the contractor's own document (owner, 22 Dec 2026). Invented forms built here; no client document, no model,
no network. Every form is small: a Word package of four parts, or a PDF drawn with pymupdf."""

from __future__ import annotations

import io
import re
import time
import zipfile

import pymupdf
import pytest

from app import technical_query_return as R

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_CT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
       '<Default Extension="xml" ContentType="application/xml"/>'
       '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
       "</Types>")
_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
         '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
         "</Relationships>")


def p(text: str = "", rpr: str = "") -> str:
    ppr = f"<w:pPr><w:spacing w:after=\"0\"/>{rpr}</w:pPr>"
    return f"<w:p>{ppr}" + (f"<w:r>{rpr.replace('<w:pPr>', '')}<w:t>{text}</w:t></w:r>" if text else "") + "</w:p>"


def tc(*paras: str, props: str = "") -> str:
    return f"<w:tc><w:tcPr><w:tcW w:w=\"4000\" w:type=\"dxa\"/>{props}</w:tcPr>{''.join(paras) or p()}</w:tc>"


def tr(*cells: str) -> str:
    return f"<w:tr>{''.join(cells)}</w:tr>"


def tbl(*rows: str) -> str:
    return f"<w:tbl><w:tblPr/>{''.join(rows)}</w:tbl>"


def docx(body: str, extra: dict[str, bytes] | None = None) -> bytes:
    xml = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {W}><w:body>{body}'
           '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr></w:body></w:document>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", _CT)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("word/document.xml", xml)
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return out.getvalue()


def doc_xml(data: bytes) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()


def words(xml: str) -> str:
    return "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml))


def paras(*lines: str, held: int | None = None) -> list[R.Para]:
    return [R.Para(runs=[(line, False, i == held)]) for i, line in enumerate(lines)]


ANSWER = paras("COMPANY accepts the proposed seal flush plan 53B.", "The barrier fluid shall be as clause 6.4 of the invented spec.")
FORM_A = tbl(
    tr(tc(p("Query no.")), tc(p("TQ-90012"))),
    tr(tc(p("Contractor's query")), tc(p("May plan 53A be used for the invented pump P-901?"))),
    tr(tc(p("Contractor's proposal")), tc(p("Use plan 53A."))),
    tr(tc(p("Company response:")), tc(p())),
    tr(tc(p("Response required by")), tc(p())),
)


# ------------------------------------------------------------------------------------------------------------------ labels

@pytest.mark.parametrize("label", ["Company response", "COMPANY RESPONSE:", "Reply by COMPANY", "Company's Reply", "Response to TQ",
                                   "ABC Response", "Client comments / response", "CompanyResponse", "Answer"])
def test_reply_labels_found(label):
    assert R.is_reply_label(label)


@pytest.mark.parametrize("label", ["Contractor's reply", "Vendor response", "Response required by", "Response date", "Reply due",
                                   "Please provide your response by return of mail", "Response No.", "Signature", "Abc Response",
                                   "The contractor's proposal", "", "response " * 20])
def test_other_fields_are_not_reply_labels(label):
    assert not R.is_reply_label(label)


# ------------------------------------------------------------------------------------------------------------------ Word

def test_answer_written_into_the_box_beside_the_label_and_nothing_else_changes():
    src = docx(FORM_A)
    out, done = R.fill_word(src, ANSWER, draft=False)
    assert done["placed"] == "in_form" and "table 1, row 4, the box beside 'Company response'" in done["where"]
    before, after = doc_xml(src), doc_xml(out)
    # the only change: the empty paragraph of that one cell became the answer's paragraphs; every other byte is the same
    empty = before.split("Company response:")[1].split("<w:p>", 1)[1].split("</w:p>", 1)[0]
    i = before.index("<w:p>" + empty + "</w:p>", before.index("Company response:"))
    j = i + len("<w:p>" + empty + "</w:p>")
    assert after.startswith(before[:i]) and after.endswith(before[j:])
    assert "COMPANY accepts the proposed seal flush plan 53B." in after[i:]
    assert R.DRAFT_LABEL not in after  # approved: the contractor's copy, no AI mark
    # every other zip entry is byte-identical
    a, b = zipfile.ZipFile(io.BytesIO(src)), zipfile.ZipFile(io.BytesIO(out))
    assert [i.filename for i in a.infolist()] == [i.filename for i in b.infolist()]
    for name in a.namelist():
        if name != "word/document.xml":
            assert a.read(name) == b.read(name)
    # "Response required by" stays empty: a date field is never an answer place
    assert after.count("<w:tc>") == before.count("<w:tc>")


def test_the_answer_takes_the_cells_own_look():
    look = '<w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial"/><w:sz w:val="18"/></w:rPr>'
    form = tbl(tr(tc(p("Company reply")), tc(f'<w:p><w:pPr><w:jc w:val="left"/>{look}</w:pPr></w:p>')))
    out, _ = R.fill_word(docx(form), ANSWER, draft=False)
    xml = doc_xml(out)
    seg = xml[xml.index("seal flush") - 700 : xml.index("seal flush")]
    assert 'w:ascii="Arial"' in seg and '<w:jc w:val="left"/>' in seg


@pytest.mark.parametrize("draft", [True, False])
def test_the_answer_never_takes_the_white_bold_letters_of_a_title(draft):
    look = ('<w:rPr><w:rStyle w:val="Title9"/><w:rFonts w:ascii="Arial"/><w:b/><w:bCs/><w:i/><w:color w:val="F2F2F2" w:themeColor="background1"/>'
            '<w:sz w:val="22"/><w:u w:val="single"/><w:lang w:val="en-GB"/></w:rPr>')  # fmt: skip
    form = tbl(tr(tc(p("Company reply")), tc(f'<w:p><w:pPr><w:jc w:val="left"/>{look}</w:pPr></w:p>')))
    out, _ = R.fill_word(docx(form), paras("COMPANY agrees to the lid.", "The hatch is to be checked.", held=1), draft=draft)
    xml = doc_xml(out)
    runs = re.findall(r"<w:r>.*?</w:r>", xml[xml.index("Company reply") :])
    assert runs and all('<w:color w:val="auto"/>' in run and "F2F2F2" not in run and "<w:u " not in run and "Title9" not in run and 'w:ascii="Arial"' in run and '<w:sz w:val="22"/>' in run for run in runs)
    agreed = next(run for run in runs if "agrees" in run)
    assert '<w:b w:val="0"/>' in agreed and "<w:b/>" not in agreed
    assert not draft or any("<w:b/>" in run and R.DRAFT_LABEL in run for run in runs)
    assert ["to be checked." in run for run in runs if "highlight" in run] == [True] * draft  # yellow on the held sentence alone


def test_two_similar_forms_each_find_their_own_place():
    # form B: the label is a column heading and the answer box is the ONE cell directly under it
    form_b = tbl(tr(tc(p("Query")), tc(p("Reply by COMPANY"))), tr(tc(p("Is a lighter grade allowed?")), tc(p())))
    _out_b, done_b = R.fill_word(docx(form_b), ANSWER, draft=False)
    assert done_b["placed"] == "in_form" and "row 2, the box under 'Reply by COMPANY'" in done_b["where"]
    # the same heading with a second row of the same layout under it (a signature row, or a second item): never guessed
    form_b2 = tbl(tr(tc(p("Query")), tc(p("Reply by COMPANY"))), tr(tc(p("Is a lighter grade allowed?")), tc(p())),
                  tr(tc(p("Signature")), tc(p("Date"))))
    _out, done = R.fill_word(docx(form_b2), ANSWER, draft=False)
    assert done["placed"] == "appended" and "one answer row per item" in done["why"]
    # form C: one full-width box holding the label with blank lines under it
    form_c = tbl(tr(tc(p("Query: Is a lighter grade allowed?"))), tr(tc(p("COMPANY RESPONSE:"), p(), p(), p())))
    out_c, done_c = R.fill_word(docx(form_c), ANSWER, draft=False)
    assert done_c["placed"] == "in_form" and "under 'COMPANY RESPONSE' in the same box" in done_c["where"]
    xml_c = doc_xml(out_c)
    assert xml_c.index("COMPANY RESPONSE:") < xml_c.index("seal flush plan 53B")
    # form D: a heading paragraph and blank lines, no table
    _out_d, done_d = R.fill_word(docx(p("Question") + p("Is a lighter grade allowed?") + p("Company reply") + p() + p()), ANSWER, False)
    assert done_d["placed"] == "in_form" and done_d["where"].endswith("under the heading 'Company reply'")


def test_no_answer_place_appends_a_headed_section_and_never_guesses():
    form = tbl(tr(tc(p("Query")), tc(p("Is a lighter grade allowed?"))))
    src = docx(form)
    out, done = R.fill_word(src, ANSWER, draft=False)
    assert done["placed"] == "appended" and done["why"] == "no empty answer box was found on the form with certainty, and words that stand in a box are never replaced"
    before, after = doc_xml(src), doc_xml(out)
    cut = before.index("<w:sectPr>")
    assert after.startswith(before[:cut]) and after.endswith(before[cut:])  # the form itself is untouched
    assert words(after[cut:]).startswith(R.APPENDED_HEADING)


def test_a_filled_answer_box_is_never_written_over():
    form = tbl(tr(tc(p("Company response")), tc(p("Already answered by hand."))))
    out, done = R.fill_word(docx(form), ANSWER, draft=False)
    assert done["placed"] == "appended" and "Already answered by hand." in doc_xml(out)


def test_several_places_or_one_row_per_item_are_not_guessed():
    two = FORM_A + tbl(tr(tc(p("Company reply")), tc(p())))
    _, done = R.fill_word(docx(two), ANSWER, draft=False)
    assert done["placed"] == "appended" and done["why"].startswith("the form has 2 places")
    cfc = tbl(tr(tc(p("Comment")), tc(p("Company response"))), tr(tc(p("Item one")), tc(p())), tr(tc(p("Item two")), tc(p())))
    _, done = R.fill_word(docx(cfc), ANSWER, draft=False)
    assert done["placed"] == "appended" and "one answer row per item" in done["why"]


def test_a_merged_down_cell_is_never_the_answer_box():
    form = tbl(tr(tc(p("Company response"), props='<w:vMerge w:val="restart"/>'), tc(p("x"))),
               tr(tc(p(), props="<w:vMerge/>"), tc(p("y"))))
    _, done = R.fill_word(docx(form), ANSWER, draft=False)
    assert done["placed"] == "appended"


def test_draft_carries_the_label_and_highlights_held_sentences():
    out, _done = R.fill_word(docx(FORM_A), paras("First.", "A held sentence.", held=1), draft=True)
    xml = doc_xml(out)
    assert words(xml).startswith(R.DRAFT_TOP) and R.DRAFT_LABEL in words(xml.split("Company response:")[1])
    held = xml[xml.index("A held sentence.") - 200 : xml.index("A held sentence.")]
    assert '<w:highlight w:val="yellow"/>' in held
    first = xml[xml.index("First.") - 200 : xml.index("First.")]
    assert "highlight" not in first.split("<w:r>")[-1]


def test_tick_boxes_are_reported_and_never_ticked():
    form = FORM_A + p("☐ Accepted   ☐ Not accepted")
    out, done = R.fill_word(docx(form), ANSWER, draft=False)
    assert done["ticks"] is True and doc_xml(out).count("☐") == 2 and "☑" not in doc_xml(out)


def test_text_that_looks_like_xml_is_written_as_text():
    out, _ = R.fill_word(docx(FORM_A), paras("Pressure < 5 bar & temperature > 10 °C"), draft=False)
    assert "Pressure &lt; 5 bar &amp; temperature &gt; 10 °C" in doc_xml(out)


def test_a_damaged_word_file_is_refused_with_a_reason():
    with pytest.raises(R.FormError, match="could not be opened"):
        R.fill_word(b"not a zip", ANSWER, draft=False)


# ------------------------------------------------------------------------------------------------------------------ PDF

def _pdf(draw) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    draw(doc, page)
    data = doc.tobytes()
    doc.close()
    return data


def _text(data: bytes) -> list[str]:
    import unicodedata

    with pymupdf.open(stream=data, filetype="pdf") as doc:  # the PDF's drawn ligatures ("fl") read back as their letters
        return [unicodedata.normalize("NFKC", pg.get_text()) for pg in doc]


def test_pdf_form_field_is_filled():
    def draw(doc, page):
        page.insert_text((72, 72), "Query: may plan 53A be used?")
        for name, rect in (("ContractorProposal", (72, 100, 500, 140)), ("CompanyResponse", (72, 160, 500, 300))):
            w = pymupdf.Widget()
            w.field_type, w.field_name, w.rect = pymupdf.PDF_WIDGET_TYPE_TEXT, name, pymupdf.Rect(rect)
            page.add_widget(w)

    out, done = R.fill_pdf(_pdf(draw), ANSWER, draft=False)
    assert done["placed"] == "in_form" and "form field 'CompanyResponse' on page 1" in done["where"]
    with pymupdf.open(stream=out, filetype="pdf") as doc:
        values = {w.field_name: w.field_value for w in doc[0].widgets()}
    assert values["CompanyResponse"].startswith("COMPANY accepts") and not values["ContractorProposal"]


def test_pdf_empty_area_under_the_label_is_used():
    def draw(doc, page):
        page.insert_text((72, 72), "Contractor's query: may plan 53A be used?")
        page.insert_text((72, 120), "Company response:")
        page.insert_text((72, 400), "Signature")

    out, done = R.fill_pdf(_pdf(draw), ANSWER, draft=False)
    assert done["placed"] == "in_form" and "page 1, in the empty space under 'Company response'" in done["where"]
    text = _text(out)
    assert len(text) == 1 and "seal flush plan 53B" in text[0]


def test_pdf_without_an_answer_place_gets_a_new_last_page():
    def draw(doc, page):
        page.insert_text((72, 72), "Contractor's query: may plan 53A be used?")

    src = _pdf(draw)
    out, done = R.fill_pdf(src, ANSWER, draft=True)
    text = _text(out)
    assert done["placed"] == "appended" and done["where"] == "a new last page (page 2) of the contractor's PDF"
    assert len(text) == 2 and text[1].startswith(R.APPENDED_HEADING)
    # the draft line once, on page 1's free band; the added page is laid out exactly as the approved one
    assert R.DRAFT_TOP.split(".")[0] in text[0] and R.DRAFT_LABEL not in text[1] and done["draft_mark"] == "page 1"


def test_pdf_label_with_no_room_goes_to_a_new_page():
    def draw(doc, page):
        page.insert_text((72, 72), "Company response:")
        page.insert_text((72, 90), "Already answered: no.")
        page.insert_text((300, 72), "x")

    _, done = R.fill_pdf(_pdf(draw), ANSWER, draft=False)
    assert done["placed"] == "appended"


def test_a_scanned_pdf_gets_a_new_page():
    def draw(doc, page):
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 50, 50), 0)
        pix.clear_with(200)
        page.insert_image(page.rect, pixmap=pix)

    out, done = R.fill_pdf(_pdf(draw), ANSWER, draft=False)
    assert done["placed"] == "appended" and R.DRAFT_LABEL not in "".join(_text(out))


def test_a_damaged_or_locked_pdf_is_refused_with_a_reason():
    with pytest.raises(R.FormError, match="could not be opened"):
        R.fill_pdf(b"%PDF-1.4 broken", ANSWER, draft=False)
    doc = pymupdf.open()
    doc.new_page()
    locked = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="o")
    with pytest.raises(R.FormError, match="locked"):
        R.fill_pdf(locked, ANSWER, draft=False)


# ------------------------------------------------------------------------------------------------------------------ speed

@pytest.mark.parametrize("text", [" " * 50_000 + "x", "<w:p " + " " * 50_000 + "x", "<w:pPr>" + " " * 50_000 + "x",
                                  "response " + " " * 50_000 + "x", "<w:sectPr>" + " " * 50_000 + "x</w:body>"])
def test_patterns_are_fast_on_long_runs(text):
    start = time.perf_counter()
    R.is_reply_label(text)
    try:
        R._tree(text)
    except R.FormError:  # an opening tag longer than the reader reads is refused, never skipped
        pass
    R._PPR.search(text)
    R._RPR_IN_PPR.search(text)
    R._BODY_SECT.search(text)
    R._TRAILER.sub("", text)
    R._TOKEN.findall(text)
    R._CAMEL.sub(" ", text)
    for pat in (R._BULLET, R._NUMBERED, R._HEADING, R._RULE, R._GRID_SPAN, R._VMERGE, R._CHECKBOX, R._BODY_OPEN):
        pat.search(text)
    assert time.perf_counter() - start < 0.5
