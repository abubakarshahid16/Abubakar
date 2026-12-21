"""Reviewer B, PR #2325: invented PDF TQ/CFC forms drawn with pymupdf, the way real forms look."""
from __future__ import annotations

import pymupdf

Q = "May seal flush plan 53A be used for the invented pump P-901 instead of plan 53B?"


def _head(page, form_no="FORM TQ-01 Rev 2"):
    # a header band right at the top of the page, as many company forms have
    page.insert_text((40, 22), "INVENTED OPERATING CO.   TECHNICAL QUERY", fontsize=11, fontname="hebo")
    page.insert_text((430, 22), form_no, fontsize=9, fontname="helv")
    page.draw_rect(pymupdf.Rect(36, 30, 559, 100), width=0.8)
    for y in (53, 76):
        page.draw_line((36, y), (559, y), width=0.5)
    page.draw_line((297, 30), (297, 100), width=0.5)
    for (x, y, t) in ((40, 46, "TQ No.: TQ-90012"), (301, 46, "Date: 01-Dec-2026"), (40, 69, "Project: Invented Gas Plant"),
                      (301, 69, "Response required by: 15-Dec-2026"), (40, 92, "Document: ABC-ME-DS-0101 Rev B"),
                      (301, 92, "Discipline: Mechanical")):
        page.insert_text((x, y), t, fontsize=9, fontname="helv")


def pdf_acro_named() -> bytes:
    """(j1) AcroForm text field named 'Response', with a printed label beside it."""
    doc = pymupdf.open()
    page = doc.new_page()
    _head(page)
    page.insert_text((40, 130), "Query:", fontsize=10, fontname="hebo")
    page.insert_textbox(pymupdf.Rect(110, 120, 559, 180), Q, fontsize=10)
    page.insert_text((40, 210), "Company response:", fontsize=10, fontname="hebo")
    w = pymupdf.Widget()
    w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    w.field_name = "Response"
    w.rect = pymupdf.Rect(150, 200, 559, 330)
    w.field_flags = pymupdf.PDF_TX_FIELD_IS_MULTILINE
    w.border_width = 1
    w.border_color = (0, 0, 0)
    w.fill_color = (0.93, 0.95, 1)
    page.add_widget(w)
    for i, (name, label) in enumerate((("Accepted", "Accepted"), ("NotAccepted", "Not accepted"))):
        cb = pymupdf.Widget()
        cb.field_type = pymupdf.PDF_WIDGET_TYPE_CHECKBOX
        cb.field_name = name
        cb.rect = pymupdf.Rect(150 + i * 150, 345, 162 + i * 150, 357)
        page.add_widget(cb)
        page.insert_text((166 + i * 150, 355), label, fontsize=9)
    page.insert_text((40, 400), "Signature:", fontsize=10, fontname="hebo")
    sig = pymupdf.Widget()
    sig.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    sig.field_name = "Signature"
    sig.rect = pymupdf.Rect(150, 388, 400, 404)
    page.add_widget(sig)
    return doc.tobytes()


def pdf_acro_unnamed() -> bytes:
    """(j2) AcroForm text field 'field_1' (machine name) beside a printed 'COMPANY RESPONSE' label; a white-filled field box."""
    doc = pymupdf.open()
    page = doc.new_page()
    _head(page)
    page.insert_text((40, 130), "Query:", fontsize=10, fontname="hebo")
    page.insert_textbox(pymupdf.Rect(110, 120, 559, 180), Q, fontsize=10)
    page.insert_text((40, 200), "COMPANY RESPONSE", fontsize=10, fontname="hebo")
    w = pymupdf.Widget()
    w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    w.field_name = "field_1"
    w.rect = pymupdf.Rect(40, 206, 559, 330)
    w.field_flags = pymupdf.PDF_TX_FIELD_IS_MULTILINE
    w.fill_color = (1, 1, 1)
    w.border_width = 1
    w.border_color = (0, 0, 0)
    page.add_widget(w)
    page.insert_text((40, 360), "Signature / Date:", fontsize=10, fontname="hebo")
    return doc.tobytes()


def pdf_flat_box() -> bytes:
    """(k1) flat PDF: 'COMPANY RESPONSE' label row then a big ruled empty box, then a signature row."""
    doc = pymupdf.open()
    page = doc.new_page()
    _head(page)
    page.draw_rect(pymupdf.Rect(36, 110, 559, 200), width=0.8)
    page.insert_text((40, 124), "CONTRACTOR QUERY", fontsize=10, fontname="hebo")
    page.insert_textbox(pymupdf.Rect(40, 130, 555, 198), Q, fontsize=10)
    page.draw_rect(pymupdf.Rect(36, 210, 559, 420), width=0.8)
    page.insert_text((40, 224), "COMPANY RESPONSE", fontsize=10, fontname="hebo")
    page.draw_rect(pymupdf.Rect(36, 430, 559, 470), width=0.8)
    page.insert_text((40, 446), "Signed: ____________   Date: ________", fontsize=10)
    return doc.tobytes()


def pdf_flat_grid_beside() -> bytes:
    """(k2) flat PDF table: label cell left 'Company response', empty cell right (vertical rule between)."""
    doc = pymupdf.open()
    page = doc.new_page()
    _head(page)
    rows = [("Query", Q), ("Contractor's proposal", "Use plan 53A."), ("Company response", ""), ("Response by", "")]
    y = 120
    for label, text in rows:
        h = 90 if label == "Company response" else 34
        page.draw_rect(pymupdf.Rect(36, y, 559, y + h), width=0.6)
        page.draw_line((180, y), (180, y + h), width=0.6)
        page.insert_text((40, y + 14), label, fontsize=10, fontname="hebo")
        if text:
            page.insert_textbox(pymupdf.Rect(184, y + 3, 555, y + h - 2), text, fontsize=10)
        y += h
    return doc.tobytes()


def pdf_scanned() -> bytes:
    """(l) scanned: one page that is a picture only (the form drawn, then rasterised)."""
    src = pymupdf.open(stream=pdf_flat_box(), filetype="pdf")
    pix = src[0].get_pixmap(dpi=100)
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(page.rect, pixmap=pix)
    return doc.tobytes()


def pdf_twocol_antwort() -> bytes:
    """(m) two-column flat page: left column English query text, right column German 'Antwort' box."""
    doc = pymupdf.open()
    page = doc.new_page()
    _head(page)
    page.insert_text((40, 130), "Frage / Query", fontsize=10, fontname="hebo")
    page.insert_textbox(pymupdf.Rect(40, 136, 290, 260), Q, fontsize=10)
    page.insert_text((305, 130), "Antwort / Answer of Purchaser", fontsize=10, fontname="hebo")
    page.draw_rect(pymupdf.Rect(300, 136, 559, 300), width=0.6)
    return doc.tobytes()


def pdf_twocol_english() -> bytes:
    """(m2) two columns: left 'Contractor query' with text, right 'Company response' with an empty area; text in the left column
    continues below the label's line (so the band under the right label must not run into the left column)."""
    doc = pymupdf.open()
    page = doc.new_page()
    _head(page)
    page.insert_text((40, 130), "Contractor query", fontsize=10, fontname="hebo")
    page.insert_textbox(pymupdf.Rect(40, 136, 290, 400), (Q + " ") * 4, fontsize=10)
    page.insert_text((305, 130), "Company response", fontsize=10, fontname="hebo")
    page.draw_line((297, 115), (297, 420), width=0.6)
    return doc.tobytes()


def pdf_cfc_three() -> bytes:
    """(b-pdf) a flat CFC table with a 'Company response' column header over 3 empty item rows."""
    doc = pymupdf.open()
    page = doc.new_page()
    _head(page, "FORM CFC-02 Rev 0")
    xs = (36, 70, 300, 559)
    y = 120
    page.draw_rect(pymupdf.Rect(36, y, 559, y + 20), width=0.6)
    for x, t in zip(xs[:-1], ("No.", "Contractor comment", "Company response")):
        page.insert_text((x + 4, y + 14), t, fontsize=9, fontname="hebo")
    for x in xs[1:-1]:
        page.draw_line((x, y), (x, y + 20 + 3 * 60), width=0.6)
    y += 20
    for i, t in enumerate(("Casing design pressure 40 barg proposed.", "Coupling guard aluminium.", "Hydrotest 10 minutes."), 1):
        page.draw_rect(pymupdf.Rect(36, y, 559, y + 60), width=0.6)
        page.insert_text((40, y + 14), str(i), fontsize=9)
        page.insert_textbox(pymupdf.Rect(74, y + 3, 296, y + 58), t, fontsize=9)
        y += 60
    return doc.tobytes()


def pdf_header_top() -> bytes:
    """(z) contractor's logo/title text in the top 30 points (y 8 to 28), to see whether the draft banner covers it."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((40, 20), "CONTRACTOR LOGO TEXT  |  Doc. ABC-TQ-0042 Rev 1  |  Sheet 1 of 1", fontsize=10, fontname="hebo")
    page.insert_text((40, 60), "Company response:", fontsize=10, fontname="hebo")
    page.draw_rect(pymupdf.Rect(36, 66, 559, 300), width=0.6)
    return doc.tobytes()


PDF_FORMS = {
    "j1_acroform_named_Response": pdf_acro_named,
    "j2_acroform_field_1": pdf_acro_unnamed,
    "k1_flat_box_under_label": pdf_flat_box,
    "k2_flat_grid_beside": pdf_flat_grid_beside,
    "l_scanned": pdf_scanned,
    "m_twocol_antwort": pdf_twocol_antwort,
    "m2_twocol_english": pdf_twocol_english,
    "b_pdf_cfc_three_rows": pdf_cfc_three,
    "z_header_in_top_band": pdf_header_top,
}
