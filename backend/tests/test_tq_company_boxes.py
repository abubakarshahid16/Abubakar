"""The two titled COMPANY boxes of a CFC form, a query form's "Write here" box, and a PDF box that opens to hold a long answer (owner,
22 Dec 2026). Invented forms and words only; no client document, no model, no network."""

from __future__ import annotations

import re
import time
from collections import Counter

import pymupdf
import pytest

from app import technical_query_return as R
from app import tq_form_boxes as B

from .test_tq_return_document import doc_xml, docx, p, tbl, tc, tr

EVAL = "COMPANY EVALUATION OF THE CONFLICT FINDING CLARIFICATION"
RES = "COMPANY RESOLUTION/INSTRUCTION TO PROCEED ACCORDING TO EVALUATION"
LONG = "The invented design pressure of vessel V-901 shall stay as printed in clause 4.2 of the invented vessel specification. "


def reply(items: int = 1, times: int = 1) -> list[R.Para]:
    def para(text, bold=False, prefix=""):
        return R.Para(runs=[(text, bold, False)], prefix=prefix)

    return [para("Company evaluation", True), *(para(f"EVALPART{i} {LONG * times}") for i in range(items)),
            para("Resolution / instruction", True), para("RESPART the contractor shall revise the invented datasheet.", prefix="• "),
            para("Information required from the contractor", True), para("INFOPART the invented nozzle list.", prefix="1. "),
            para("Basis", True), para("BASISPART invented specification, clause 4.2.", prefix="• ")]


# ------------------------------------------------------------------------------------------------------------------ titles


@pytest.mark.parametrize(("text", "kind"), [
    (EVAL, "evaluation"), (RES, "resolution"), ("7. Company Evaluation:", "evaluation"), ("Company resolution", "resolution"),
    ("Client's evaluation of the technical query", "evaluation"), ("RESPONSE", "reply"), ("COMPANY response", "reply"),
    ("CONTRACTOR submits below identified conflict to COMPANY for COMPANY resolution", None), ("Contractor evaluation", None),
    ("Evaluation", None), ("Company evaluation by", None), ("Company evaluation date", None), ("COMPANY Rep.", None),
    ("The Company evaluation of the bid was finished in June", None), ("Resolution of the conflict", None), ("", None),
])
def test_titles_are_read_by_their_words(text, kind):
    assert B.label_kind(text) == kind


@pytest.mark.parametrize(("text", "prompt"), [("Write here", True), ("[Type your response here]", True), ("Click or tap here to enter text.", True),
                                              ("Pending", False), ("Write here the pump tag", False), ("N/A", False)])
def test_only_an_invitation_to_write_is_a_prompt(text, prompt):
    assert B.is_prompt(text) is prompt


def test_the_reply_is_split_between_the_two_boxes():
    parts = {k: [q.text() for q in v] for k, v in B.split_parts(reply()).items()}
    assert [t.split()[0] for t in parts["evaluation"]] == ["EVALPART0", "Basis", "•"]
    assert parts["resolution"][0].startswith("• RESPART") and parts["resolution"][2].startswith("1. INFOPART")
    assert len(parts["resolution"]) == 3


def test_a_reply_without_a_resolution_heading_goes_whole_into_the_evaluation():
    whole = [q for q in reply() if "Resolution" not in q.text()]
    parts = B.split_parts(whole)
    assert not parts["resolution"] and len(parts["evaluation"]) == len(whole) - 1


def test_a_sentence_that_opens_with_a_heading_word_is_not_a_heading():
    one = R.Para(runs=[("Basis", False, False)])
    assert B.split_parts([one])["evaluation"] == [one]


def test_titles_and_splits_are_quick_on_hostile_text():
    t = time.perf_counter()
    for bad in ("company " * 10_000, "a" * 50_000, "(" * 50_000, " " * 50_000, "write here" * 5_000):
        B.label_kind(bad)
        B.is_prompt(bad)
        B.split_parts([R.Para(runs=[(bad, True, False)])])
    assert time.perf_counter() - t < 1


def place(kind):
    return R.Place(0, 1, None, kind, kind=kind)


@pytest.mark.parametrize(("labels", "places", "ok"), [
    ("evaluation resolution", "evaluation resolution", True), ("evaluation", "evaluation", True), ("reply", "reply", True),
    ("reply reply", "reply", True), ("evaluation resolution", "evaluation", False), ("resolution", "resolution", False),
    ("evaluation evaluation resolution resolution", "evaluation evaluation resolution resolution", False),
    ("evaluation resolution reply", "evaluation resolution", False), ("evaluation evaluation resolution", "evaluation resolution", False),
    ("reply reply", "reply reply", False), ("", "", False),
])
def test_only_a_certain_set_of_boxes_is_used(labels, places, ok):
    assert bool(B.targets(Counter(labels.split()), [place(k) for k in places.split()])) is ok


# ------------------------------------------------------------------------------------------------------------------ Word



def word_cfc(first=(p(), p()), second=(p(), p(), p())) -> bytes:
    return docx(p("Invented form") + tbl(tr(tc(p(EVAL))), tr(tc(*first))) + p() + tbl(tr(tc(p(RES))), tr(tc(*second)))
                + p() + tbl(tr(tc(p("POSITION")), tc(p("NAME"))), tr(tc(p("COMPANY Rep.")), tc(p()))))


def test_word_cfc_takes_each_part_in_its_own_box():
    new, done = R.fill_word(word_cfc(), reply(2), False)
    assert done["placed"] == "in_form" and done["left_empty"] == []
    boxes = re.findall(r"<w:tc>(.*?)</w:tc>", doc_xml(new), re.DOTALL)
    assert "EVALPART1" in boxes[1] and "BASISPART" in boxes[1] and "RESPART" not in boxes[1]
    assert "RESPART" in boxes[3] and "INFOPART" in boxes[3] and "EVALPART" not in boxes[3]
    assert "Resolution / instruction" not in doc_xml(new) and EVAL in boxes[0] and RES in boxes[2]


def test_word_box_already_answered_is_never_written_over():
    for words in ("Pending", "COMPANY has already answered this in full, see the invented letter 12 of June and its two attachments"):
        new, done = R.fill_word(word_cfc(second=(p(words),)), reply(), False)
        assert done["placed"] == "appended" and words in doc_xml(new)


def test_word_empty_resolution_is_said():
    whole = [q for q in reply() if "Resolution" not in q.text()]
    _new, done = R.fill_word(word_cfc(), whole, False)
    assert done["left_empty"] == ["COMPANY resolution"]
    said = R.sentence({"kind": "word", "placed": "in_form", "where": done["where"], "left_empty": done["left_empty"]})
    assert "COMPANY resolution box; it was left empty" in said


def test_word_query_form_answers_where_it_says_write_here_and_keeps_the_foot():
    body = tbl(tr(tc(p("RESPONSE"), props='<w:gridSpan w:val="2"/>')),
               tr(tc(p("Write here", "<w:rPr><w:highlight w:val=\"yellow\"/></w:rPr>"), p(), p(), p("Query Closed: Yes / No"), props='<w:gridSpan w:val="2"/>')),
               tr(tc(p("POSITION")), tc(p("NAME"))), tr(tc(p("COMPANY Rep.")), tc(p())))
    new, done = R.fill_word(docx(body), reply(), False)
    xml = doc_xml(new)
    assert done["placed"] == "in_form" and "Write here" not in xml and "highlight" not in xml
    assert xml.index("EVALPART0") < xml.index("Query Closed: Yes / No") < xml.index("POSITION")


def test_word_two_empty_rows_under_one_title_are_not_guessed():
    body = tbl(tr(tc(p("RESPONSE"))), tr(tc(p())), tr(tc(p())))
    assert R.fill_word(docx(body), reply(), False)[1]["placed"] == "appended"


# ------------------------------------------------------------------------------------------------------------------ PDF

BLUE = (0.18, 0.33, 0.59)


def blank(doc, n: int) -> list:
    for _ in range(n):
        doc.new_page(width=595, height=842)
    return [doc[i] for i in range(n)]


def furniture(page, n: int, of: int) -> None:
    page.draw_rect(pymupdf.Rect(50, 32, 554, 95), width=0.6)
    page.insert_text((190, 55), "INVENTED ONSHORE PROJECT", fontsize=10)
    page.insert_text((190, 72), "Invented clarification form", fontsize=10)
    page.insert_text((54, 108), "Code: INV-CFC-00001", fontsize=9)
    page.draw_line((50, 113), (554, 113), width=0.6)
    page.insert_text((85, 826), "INV-TMP05_REV.01", fontsize=8)
    page.insert_text((470, 826), f"Page {n} of {of}", fontsize=8)


def band(page, y: float, title: str) -> float:
    """A coloured title band as Word prints it (its lines are thin filled bars in pieces); returns its foot."""
    bars(page, y, 50, 554)
    page.draw_rect(pymupdf.Rect(50, y + 0.6, 554, y + 14), color=None, fill=BLUE)
    page.insert_text((130 if len(title) > 20 else 60, y + 10.5), title, fontsize=8, color=(1, 1, 1))
    bars(page, y + 14, 50, 554)
    return y + 14.6


def bars(page, y, x0, x1, pieces=3) -> None:
    step = (x1 - x0) / pieces
    for i in range(pieces):
        page.draw_rect(pymupdf.Rect(x0 + i * step, y, x0 + (i + 1) * step, y + 0.6), color=None, fill=(0, 0, 0))


def sides(page, y0, y1) -> None:
    for x in (49.6, 554):
        page.draw_rect(pymupdf.Rect(x, y0, x + 0.6, y1), color=None, fill=(0, 0, 0))
    bars(page, y1, 50, 554)


def signatures(page, y: float) -> float:
    for x, t in ((60, "POSITION"), (190, "NAME"), (310, "DATE"), (440, "SIGNATURE")):
        page.insert_text((x, y + 10), t, fontsize=8)
    for i, who in enumerate(("Responsible Engineer", "Sr. Project Engineer", "Sr. Operation Rep.", "COMPANY Rep.")):
        page.draw_rect(pymupdf.Rect(50, y + 14 + 21 * i, 554, y + 35 + 21 * i), width=0.6)
        page.insert_text((60, y + 28 + 21 * i), who, fontsize=8)
    page.insert_text((60, y + 118), "NOTE: this invented form is not a change to the invented contract.", fontsize=8)
    return y + 120


def question(page, rows: int) -> float:
    for i in range(rows):
        page.insert_text((54, 135 + 14 * i), f"Q{i}: the invented drawing and the invented datasheet differ.", fontsize=9)
    return 135 + 14 * rows


def pdf_cfc(first_y: float = 420, box: float = 28) -> bytes:
    doc = pymupdf.open()
    one, two = blank(doc, 2)
    furniture(one, 1, 2)
    question(one, 30)
    furniture(two, 2, 2)
    two.insert_text((54, 135), "Last words of the invented question.", fontsize=9)
    y = band(two, first_y, EVAL)
    sides(two, y, y + box)
    y = band(two, y + box + 12, RES)
    sides(two, y, y + box)
    signatures(two, y + box + 15)
    return doc.tobytes()


def pdf_cfc_split_from_its_box() -> bytes:
    """The page break falls between the resolution title and its box."""
    doc = pymupdf.open()
    one, two = blank(doc, 2)
    furniture(one, 1, 2)
    question(one, 38)
    y = band(one, 700, EVAL)
    sides(one, y, y + 28)
    band(one, y + 40, RES)
    furniture(two, 2, 2)
    bars(two, 125, 50, 554)
    sides(two, 125.6, 165)
    signatures(two, 180)
    return doc.tobytes()


def pdf_query(repeat: bool = False, y: float = 560) -> bytes:
    doc = pymupdf.open()
    pages = blank(doc, 2 if repeat else 1)
    for n, page in enumerate(pages, 1):
        furniture(page, n, len(pages))
    page = pages[0]
    question(page, 20)
    y = band(page, 700 if repeat else y, "RESPONSE")
    page.draw_rect(pymupdf.Rect(61, y + 1, 98, y + 10), color=None, fill=(1, 1, 0))
    page.insert_text((61, y + 9), "Write here", fontsize=8)
    page.insert_text((61, y + 33), "Query Closed:   Yes /   No", fontsize=8)
    for x in (124, 154):
        page.draw_rect(pymupdf.Rect(x, y + 26, x + 7, y + 33), width=0.5)
    sides(page, y, y + 36)
    if repeat:
        signatures(pages[1], band(pages[1], 125, "RESPONSE"))
    else:
        signatures(page, y + 37)
    return doc.tobytes()


def order(doc, names) -> list[tuple[int, float]]:
    """Where each name is printed first: (page, height on it)."""
    return [next((page.number, spot[0].y0) for page in doc if (spot := page.search_for(name))) for name in names]


def words(data: bytes) -> Counter:
    return Counter(w for page in pymupdf.open(stream=data, filetype="pdf") for w in page.get_text().split())


def check(form: bytes, paras, pages: int | None = None, draft: bool = False):
    """The answer is in the form; every printed word of the form is kept, once; nothing is printed over anything else."""
    new, done = R._fill_pdf_here(form, paras, draft)
    assert done["placed"] == "in_form", done
    doc = pymupdf.open(stream=new, filetype="pdf")
    if pages:
        assert doc.page_count == pages
    lost = words(form) - words(new)
    lost.subtract({"Write": 1, "here": 1})
    assert not +lost
    text = "\n".join(page.get_text() for page in doc)
    for once in ("EVALPART0", "RESPART", "BASISPART", "INFOPART", "Responsible", "SIGNATURE", "NOTE:"):
        assert text.count(once) == 1, once
    for page in doc:
        lines = [pymupdf.Rect(ln["bbox"]) for b in page.get_text("dict")["blocks"] for ln in b.get("lines", [])
                 if "".join(s["text"] for s in ln["spans"]).strip()]
        for i, a in enumerate(lines):
            assert page.rect.contains(a)
            assert not any((a & b).height > 4 and (a & b).width > 2 for b in lines[i + 1 :])
    return doc, done, text


def test_pdf_cfc_short_answer_sits_in_the_boxes_as_printed():
    doc, _done, text = check(pdf_cfc(box=75), reply(), pages=2)
    at = [doc[1].search_for(x)[0].y0 for x in (EVAL, "EVALPART0", "BASISPART", RES, "RESPART", "INFOPART", "POSITION")]
    assert at == sorted(at) and "continued" not in text


@pytest.mark.parametrize(("items", "times"), [(3, 2), (8, 3), (30, 4)])
def test_pdf_cfc_long_answer_opens_the_boxes(items, times):
    doc, done, _text = check(pdf_cfc(), reply(items, times))
    at = order(doc, ("EVALPART0", f"EVALPART{items - 1}", "BASISPART", RES, "RESPART", "POSITION", "NOTE:"))
    assert at == sorted(at) and doc.page_count > 2 and done["page"] == 2
    # what stood above the box has not moved
    first = pymupdf.open(stream=pdf_cfc(), filetype="pdf")[1].search_for("Last words")[0]
    assert abs(doc[1].search_for("Last words")[0].y0 - first.y0) < 0.5
    assert "INVENTED ONSHORE PROJECT" in doc[2].get_text()  # the running header is printed on the added page


def test_pdf_draft_and_approved_put_the_answer_in_the_same_place():
    spots = [[tuple(round(v) for v in r) for page in check(pdf_cfc(), reply(8, 3), draft=d)[0] for r in page.search_for("RESPART")] for d in (True, False)]
    assert spots[0] == spots[1]


def test_pdf_title_at_the_foot_of_a_page_and_its_box_on_the_next():
    doc, done, _text = check(pdf_cfc_split_from_its_box(), reply())
    assert "page 1" in done["where"]
    assert all(x in doc[1].get_text() for x in ("RESPART", "POSITION", "Page 2 of 2"))


def test_pdf_title_and_box_on_two_pages_stay_together_when_the_first_box_grows():
    doc, _done, _text = check(pdf_cfc_split_from_its_box(), reply(4, 2), pages=2)
    y = [doc[1].search_for(x)[0].y0 for x in ("BASISPART", RES, "RESPART", "POSITION", "Page 2 of 2")]
    assert y == sorted(y)


def test_pdf_a_heading_never_stands_alone_at_the_foot_of_a_page():
    for items in range(3, 12):
        doc = check(pdf_query(), reply(items, 2))[0]
        for page in doc:
            for head in ("Resolution / instruction", "Information required", "Basis"):
                if spot := page.search_for(head):
                    assert any(r[1] > spot[0].y1 for r in page.get_text("words") if r[4] in {"RESPART", "INFOPART", "BASISPART"})


@pytest.mark.parametrize(("repeat", "items", "times"), [(False, 1, 1), (False, 5, 3), (True, 1, 1), (True, 5, 3)])
def test_pdf_query_form_answers_where_it_says_write_here(repeat, items, times):
    doc, _done, text = check(pdf_query(repeat), reply(items, times))
    at = order(doc, ("RESPONSE", "EVALPART0", "BASISPART", "Query Closed:", "POSITION"))
    assert at == sorted(at) and "Write here" not in text
    assert "Company evaluation" in text and "Resolution / instruction" in text  # one box: the reply keeps its own headings


def test_pdf_three_clarifications_in_one_file_are_not_guessed():
    doc = pymupdf.open(stream=pdf_cfc(), filetype="pdf")
    doc.insert_pdf(pymupdf.open(stream=pdf_cfc(), filetype="pdf"))
    new, done = R._fill_pdf_here(doc.tobytes(), reply(), False)
    assert done["placed"] == "appended" and "none was guessed" in done["why"]
    assert not words(doc.tobytes()) - words(new)


def test_pdf_answered_box_is_never_written_into():
    for held in ("Pending", "COMPANY has answered this query in full in the invented letter of 12 June, see its two attachments."):
        doc = pymupdf.open(stream=pdf_cfc(box=40), filetype="pdf")
        spot = doc[1].search_for(RES)[0]
        doc[1].insert_text((60, spot.y1 + 30), held, fontsize=8)
        assert R._fill_pdf_here(doc.tobytes(), reply(), False)[1]["placed"] == "appended"


def test_pdf_pair_of_fillable_fields():
    doc = pymupdf.open()
    page = doc.new_page()
    for y, title, name in ((100, EVAL, "f1"), (300, RES, "f2")):
        page.insert_text((60, y), title, fontsize=8)
        w = pymupdf.Widget()
        w.field_type, w.field_name, w.rect = pymupdf.PDF_WIDGET_TYPE_TEXT, name, pymupdf.Rect(50, y + 6, 550, y + 150)
        page.add_widget(w)
    new, done = R._fill_pdf_here(doc.tobytes(), reply(), False)
    assert done["placed"] == "in_form"
    held = {w.field_name: w.field_value for w in pymupdf.open(stream=new, filetype="pdf")[0].widgets()}
    assert "EVALPART0" in held["f1"] and "RESPART" in held["f2"] and "RESPART" not in held["f1"]


def test_the_worker_writes_the_boxes_in_time():
    t = time.perf_counter()
    _new, done = R.fill_pdf(pdf_cfc(), reply(8, 3), True)
    assert done["placed"] == "in_form" and time.perf_counter() - t < R.PDF_WORKER_SECONDS


# ------------------------------------------------------------------------------------------------- the first review's findings


def alter(form: bytes, change) -> bytes:
    doc = pymupdf.open(stream=form, filetype="pdf")
    change(doc)
    return doc.tobytes()


def test_a_form_with_only_an_evaluation_box_takes_the_whole_reply():
    def one_box(doc):
        doc.new_page(width=595, height=842)
        furniture(doc[0], 1, 1)
        sides(doc[0], band(doc[0], 300, EVAL), 360)

    doc = pymupdf.open()
    one_box(doc)
    new, done = R._fill_pdf_here(doc.tobytes(), reply(), False)
    body = tbl(tr(tc(p(EVAL))), tr(tc(p(), p())))
    word, said = R.fill_word(docx(body), reply(), False)
    for text, did in (("".join(q.get_text() for q in pymupdf.open(stream=new, filetype="pdf")), done), (doc_xml(word), said)):
        assert did["placed"] == "in_form"
        assert all(x in text for x in ("EVALPART0", "Resolution / instruction", "RESPART", "INFOPART", "BASISPART"))


def test_word_hidden_merged_cell_is_never_the_box():
    body = tbl(tr(tc(p("RESPONSE"), props='<w:vMerge w:val="restart"/>')), tr(tc(p(), props="<w:vMerge/>")), tr(tc(p("X"))))
    assert R.fill_word(docx(body), reply(), False)[1]["placed"] == "appended"


@pytest.mark.parametrize("words_below", ["Accepted, proceed as per Rev 2.", "Contractor signature and date:", "Pending", RES])
def test_a_box_that_holds_any_words_but_its_own_foot_is_never_used(words_below):
    body = tbl(tr(tc(p("RESPONSE"))), tr(tc(p(), p(), p(words_below))))
    assert R.fill_word(docx(body), reply(), False)[1]["placed"] == "appended"

    def answer_low(doc):
        doc[1].insert_text((60, doc[1].search_for(RES)[0].y1 + 34), words_below, fontsize=8)

    assert R._fill_pdf_here(alter(pdf_cfc(box=40), answer_low), reply(), False)[1]["placed"] == "appended"


@pytest.mark.parametrize("change", [
    lambda doc: doc[1].insert_text((70, doc[1].search_for("POSITION")[0].y0 - 6), "TIGHT", fontsize=8),  # words that touch the box
    lambda doc: [doc[1].insert_text((570, 130 + 9 * i), f"m{i}", fontsize=7) for i in range(70)],  # line numbers beside it
    lambda doc: doc[1].insert_text((575, 560), "MARGINNOTE vertical words here beside the invented box", fontsize=8, rotate=90),
])
def test_pdf_no_printed_word_is_ever_lost(change):
    form = alter(pdf_cfc(), change)
    for paras in (reply(), reply(6, 3)):
        new, _done = R._fill_pdf_here(form, paras, False)
        assert not words(form) - words(new)


def test_pdf_two_pages_with_different_headers_keep_both():
    def numbers(doc):
        for i, page in enumerate(doc):
            page.insert_text((400, 108), f"HDRREV {7 + i} sheet {11 + i}", fontsize=9)
            page.insert_text((54, 122), f"Item {41 + i}: rating {91 + i} barg", fontsize=8)

    form = alter(pdf_cfc_split_from_its_box(), numbers)
    new, _done = R._fill_pdf_here(form, reply(4, 2), False)
    text = "".join(q.get_text() for q in pymupdf.open(stream=new, filetype="pdf"))
    assert text.count("Item 41: rating 91 barg") == 1 and text.count("Item 42: rating 92 barg") == 1 and "HDRREV 8 sheet 12" in text


def test_pdf_page_with_live_fields_or_notes_is_not_laid_out_again():
    def live(doc):
        w = pymupdf.Widget()
        w.field_type, w.field_name, w.rect = pymupdf.PDF_WIDGET_TYPE_TEXT, "date", pymupdf.Rect(300, 700, 400, 715)
        doc[1].add_widget(w)

    for change in (live, lambda doc: doc[1].add_text_annot((400, 700), "an invented note")):
        form = alter(pdf_cfc(), change)
        new, done = R._fill_pdf_here(form, reply(8, 3), False)
        out = pymupdf.open(stream=new, filetype="pdf")
        assert done["placed"] == "appended"
        assert len(list(out[1].widgets())) + len(list(out[1].annots())) >= 1


def test_pdf_links_still_work_after_the_page_is_laid_out_again():
    link = {"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(60, 600, 120, 612), "uri": "https://invented.example/"}
    doc = check(alter(pdf_cfc(), lambda d: d[1].insert_link(link)), reply(6, 3))[0]
    assert [k["uri"] for page in doc for k in page.get_links()] == ["https://invented.example/"]


def test_pdf_answer_that_cannot_be_laid_out_leaves_the_form_as_it_was():
    doc = pymupdf.open(stream=pdf_cfc(), filetype="pdf")
    new, done = R._fill_pdf_here(pdf_cfc(), reply(200, 8), False)
    out = pymupdf.open(stream=new, filetype="pdf")
    assert done["placed"] == "appended" and [out[i].get_text() for i in range(2)] == [q.get_text() for q in doc]
    assert "".join(q.get_text() for q in out).count("RESPART") == 1


@pytest.mark.parametrize("width", [0.5, 2, 3])
def test_pdf_a_thick_box_line_never_runs_through_the_answer(width):
    doc = pymupdf.open()
    page = blank(doc, 1)[0]
    furniture(page, 1, 1)
    page.insert_text((60, 295), "RESPONSE", fontsize=8)
    page.draw_rect(pymupdf.Rect(50, 300, 554, 340), width=width)
    signatures(page, 345)
    out, done = R._fill_pdf_here(doc.tobytes(), reply(3, 2), False)
    assert done["placed"] == "in_form"
    page = pymupdf.open(stream=out, filetype="pdf")[0]
    pix = page.get_pixmap(dpi=144, colorspace=pymupdf.csGRAY)
    ruled = {y / 2 for y in range(pix.height) if sum(v < 128 for v in pix.samples[y * pix.stride + 110 : y * pix.stride + 1100]) > 950}
    assert ruled  # the box's own lines are seen
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            assert not any(line["bbox"][1] + 2 < y < line["bbox"][3] - 2 for y in ruled)


@pytest.mark.parametrize("cell", [(p(), p("Write here"), p("Query Closed: Yes / No")),
                                  (p("Write here").replace("<w:r>", '<w:bookmarkStart w:id="1" w:name="a"/><w:r>', 1), p())])
def test_word_write_here_never_stays_under_the_answer(cell):
    new, done = R.fill_word(docx(tbl(tr(tc(p("RESPONSE"))), tr(tc(*cell)))), reply(), False)
    assert done["placed"] == "in_form" and "Write here" not in doc_xml(new)


@pytest.mark.parametrize("y", [600, 740, 750])
def test_pdf_one_page_form_with_the_box_near_its_foot(y):
    doc = pymupdf.open()
    page = blank(doc, 1)[0]
    furniture(page, 1, 1)
    top = band(page, y, "RESPONSE")
    sides(page, top, top + 36)
    page.insert_text((60, top + 30), "Query Closed: Yes / No", fontsize=8)
    new, done = R._fill_pdf_here(doc.tobytes(), reply(3, 2), False)
    assert done["placed"] == "in_form" and not words(doc.tobytes()) - words(new)


# ------------------------------------------------------------------------------------------------- the second review's findings


def sdt(inner: str) -> str:
    return f"<w:sdt><w:sdtPr/><w:sdtContent>{inner}</w:sdtContent></w:sdt>"


@pytest.mark.parametrize("body", [
    tbl(tr(tc(p("RESPONSE"))), sdt(tr(tc(p("Accepted by COMPANY")))), tr(tc(p()))),
    tbl(tr(tc(p("RESPONSE"))), tr(sdt(tc(p("Accepted by COMPANY"))), tc(p()))),
    tbl(tr(tc(p("RESPONSE"))), sdt(tr(tc(p("Accepted, see letter")))), sdt(tr(tc(p("CONTRACTOR REMARKS")))), tr(tc(p()))),
    tbl(tr(tc(p("RESPONSE")), sdt(tc(p("Accepted by COMPANY"))), tc(p()))),
    tbl(tr(tc(p(EVAL))), sdt(tr(tc(p("Accepted already")))), tr(tc(p())), tr(tc(p(RES))), tr(tc(p(), p()))),
    tbl(tr(tc(p("QUERY")), tc(p("COMPANY EVALUATION"))), sdt(tr(tc(p("What size?")), tc(p("Accepted")))), tr(tc(p()), tc(p()))),
    tbl(tr(tc(p("QUERY")), tc(p("RESPONSE"))), sdt(tr(tc(p("What size?")), tc(p()))), tr(tc(p("Remarks by CONTRACTOR")), tc(p()))),
])
def test_word_row_or_cell_in_a_content_control_is_never_skipped_over(body):
    assert R.fill_word(docx(body), reply(), False)[1]["placed"] == "appended"


def test_word_closed_alone_is_an_answer_not_the_foot():
    body = tbl(tr(tc(p("RESPONSE"))), tr(tc(p(), p("Closed"))))
    assert R.fill_word(docx(body), reply(), False)[1]["placed"] == "appended"


def test_pdf_a_word_of_the_reply_never_hides_a_lost_word_of_the_form():
    form = alter(pdf_cfc(), lambda doc: [doc[1].insert_text((570, 130 + 9 * i), str(i + 1), fontsize=7) for i in range(70)])
    paras = reply(3, 2)
    paras.insert(1, R.Para([("Use " + " and ".join(str(n) for n in range(1, 71)) + " bolts", False, False)]))
    new, _done = R._fill_pdf_here(form, paras, False)

    def margin(data):
        return Counter(w[4] for page in pymupdf.open(stream=data, filetype="pdf") for w in page.get_text("words") if w[0] > 555)

    assert not margin(form) - margin(new)


def _strike(page, y):
    page.draw_line((50, y), (554, y + 74), width=1)


def _ink(page, y):
    page.add_ink_annot([[(60, y + 45), (100, y + 65), (150, y + 45), (300, y + 70)]])


def _yellow(page, y):
    page.draw_line((60, y + 20), (500, y + 50), width=3, color=(1, 1, 0))


def _drawn(points):
    def mark(page, y):
        shape = page.new_shape()
        shape.draw_polyline([(x, y + dy) for x, dy in points])
        shape.finish(width=1, closePath=False)
        shape.commit()

    return mark


@pytest.mark.parametrize("mark", [_strike, _ink, _yellow, _drawn([(50 + 50.4 * i, 8 + 5 * i) for i in range(11)]),
                                  _drawn([(50 + 12.6 * i, 10 if i % 2 else 60) for i in range(41)]),
                                  _drawn([(150 + 5 * i, 35 if i % 2 else 60) for i in range(41)]),
                                  _drawn([(50 + i, 6 + 0.13 * i) for i in range(505)]),  # many tiny, nearly level pieces
                                  _drawn([(100, 40), (450, 40)])])  # a level strike over a part
@pytest.mark.parametrize("items", [1, 6])
def test_pdf_a_box_crossed_out_or_written_on_by_hand_is_never_used(mark, items):
    form = alter(pdf_cfc(box=75), lambda doc: mark(doc[1], doc[1].search_for(EVAL)[0].y1 + 6))
    assert R._fill_pdf_here(form, reply(items, 3), False)[1]["placed"] == "appended"


def test_pdf_bookmarks_still_open_the_right_page_after_a_box_is_opened():
    def after(doc):
        doc.new_page(width=595, height=842).insert_text((60, 100), "Attachment list")
        doc.set_toc([[1, "First", 1], [1, "Boxes", 2], [1, "List", doc.page_count]])

    form = alter(pdf_cfc(), after)
    new, done = R._fill_pdf_here(form, reply(6, 4), False)
    out = pymupdf.open(stream=new, filetype="pdf")
    marks = {title: page for _level, title, page in out.get_toc()}
    assert done["placed"] == "in_form" and out.page_count > pymupdf.open(stream=form, filetype="pdf").page_count
    assert marks["First"] == 1 and marks["Boxes"] == 2 and "Attachment list" in out[marks["List"] - 1].get_text()


def test_pdf_a_frame_with_round_corners_does_not_close_a_box_and_a_tick_in_it_does():
    def frame(doc):
        doc[1].draw_rect(pymupdf.Rect(40, 100, 564, 700), radius=0.05, width=0.6)

    def tick(doc):
        y = doc[1].search_for(EVAL)[0].y1
        doc[1].draw_line((400, y + 66), (405, y + 72))
        doc[1].draw_line((405, y + 72), (415, y + 60))

    assert R._fill_pdf_here(alter(pdf_cfc(box=75), frame), reply(), False)[1]["placed"] == "in_form"
    assert R._fill_pdf_here(alter(pdf_cfc(box=75), tick), reply(), False)[1]["placed"] == "appended"


def test_pdf_a_line_under_the_header_of_two_pages_only_is_kept_when_the_reply_says_the_same():
    line = "Feed pump P-2701 shaft seal"
    doc = pymupdf.open()
    pages = blank(doc, 3)
    for i, page in enumerate(pages, 1):
        furniture(page, i, 3)
    for page in pages[1:]:
        page.insert_text((54, 122), line, fontsize=9)
    question(pages[0], 30)
    question(pages[1], 36)
    y = band(pages[1], 700, EVAL)
    sides(pages[1], y, y + 28)
    band(pages[1], y + 40, RES)
    bars(pages[2], 130, 50, 554)
    sides(pages[2], 130.6, 170)
    signatures(pages[2], 185)
    paras = reply(4, 2)
    paras.insert(1, R.Para([(f"{line} shall be a double seal.", False, False)]))
    new, done = R._fill_pdf_here(doc.tobytes(), paras, False)
    out = pymupdf.open(stream=new, filetype="pdf")
    assert sum(len(page.search_for(line)) for page in out) >= 3 and done["placed"] in {"in_form", "appended"}


@pytest.mark.parametrize("ink", [False, True])
@pytest.mark.parametrize("size", [(1, 1), (3, 2), (9, 3)])
def test_pdf_a_stamp_or_initials_in_the_header_of_one_page_stay(ink, size):
    def mark(doc):
        if ink:
            note = doc[1].add_ink_annot([[(400, 40), (430, 70), (460, 40)]])
            note.set_colors(stroke=(1, 0, 1))
            note.update()
        else:
            doc[1].draw_rect(pymupdf.Rect(400, 40, 460, 70), color=(1, 0, 1), fill=(1, 0, 1))

    def seen(data):
        pages = pymupdf.open(stream=data, filetype="pdf")
        return sum(any(r > 200 and g < 90 and b > 200 for r, g, b in page.get_pixmap(alpha=False).color_count(colors=True)) for page in pages)

    form = alter(pdf_cfc_split_from_its_box(), mark)
    new, _done = R._fill_pdf_here(form, reply(*size), False)
    assert seen(new) == seen(form) == 1


def test_pdf_a_reply_word_broken_at_its_hyphen_is_not_lost():
    """23 Dec 2026: the second half already stood on the form, so the two halves were not found as one word and the boxes stayed empty."""
    before = pymupdf.open()
    before.new_page().insert_text((72, 72), "beta stands on the form")
    after = pymupdf.open(stream=before.tobytes(), filetype="pdf")
    after[0].insert_text((72, 200), "the alpha-")
    after[0].insert_text((72, 215), "beta pump")
    whole = [R.Para([("the alpha-beta pump", False, False)])]
    assert B.nothing_lost(before, after, [], whole)
    assert not B.nothing_lost(before, after, [], [R.Para([("the alpha-gamma pump", False, False)])])


@pytest.mark.parametrize("y", range(690, 716, 6))
def test_pdf_the_answer_begins_in_its_box_when_two_lines_fit(y):
    data, done = R._fill_pdf_here(pdf_cfc(first_y=y, box=12), reply(1, 4), False)
    doc = pymupdf.open(stream=data, filetype="pdf")
    title = next(n for n, page in enumerate(doc) if page.search_for("EVALUATION OF"))
    assert done["placed"] == "in_form" and done["page"] == title + 1
