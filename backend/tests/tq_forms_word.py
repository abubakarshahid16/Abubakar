"""Reviewer B, PR #2325: realistic INVENTED TQ/CFC forms (Word-like packages and PDFs). All names and values invented."""
from __future__ import annotations

import io
import zipfile

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = (f'xmlns:w="{W_NS}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
      'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" mc:Ignorable="w14"')

CT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
      '<Default Extension="xml" ContentType="application/xml"/>'
      '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
      '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
      '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>'
      '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>'
      '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
      '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
      "</Types>")
RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>")
DOC_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>'
            '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>'
            '<Relationship Id="rId5" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>'
            "</Relationships>")
STYLES = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {NS}>'
          '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Arial"/><w:sz w:val="20"/></w:rPr></w:rPrDefault>'
          '<w:pPrDefault><w:pPr><w:spacing w:after="60"/></w:pPr></w:pPrDefault></w:docDefaults>'
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
          '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:pPr><w:keepNext/><w:numPr><w:numId w:val="2"/></w:numPr><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:sz w:val="24"/></w:rPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="FormLabel"><w:name w:val="Form Label"/><w:basedOn w:val="Normal"/><w:rPr><w:b/><w:caps/><w:sz w:val="18"/></w:rPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="FormEntry"><w:name w:val="Form Entry"/><w:basedOn w:val="Normal"/><w:rPr><w:rFonts w:ascii="Courier New" w:hAnsi="Courier New"/><w:color w:val="1F3864"/></w:rPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="ListNumber"><w:name w:val="List Number"/><w:basedOn w:val="Normal"/><w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr></w:style>'
          '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:tblPr><w:tblBorders>'
          '<w:top w:val="single" w:sz="4"/><w:left w:val="single" w:sz="4"/><w:bottom w:val="single" w:sz="4"/><w:right w:val="single" w:sz="4"/>'
          '<w:insideH w:val="single" w:sz="4"/><w:insideV w:val="single" w:sz="4"/></w:tblBorders></w:tblPr></w:style>'
          "</w:styles>")
NUMBERING = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering {NS}>'
             '<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/><w:pPr><w:ind w:left="360" w:hanging="360"/></w:pPr></w:lvl></w:abstractNum>'
             '<w:abstractNum w:abstractNumId="1"><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1.0"/><w:pPr><w:ind w:left="567" w:hanging="567"/></w:pPr></w:lvl></w:abstractNum>'
             '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num><w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num></w:numbering>')


def settings(track: bool = False) -> str:
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:settings {NS}>' + ("<w:trackRevisions/>" if track else "")
            + '<w:defaultTabStop w:val="720"/><w:compat/></w:settings>')


def header(text: str) -> str:
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:hdr {NS}>'
            f'<w:p><w:pPr><w:jc w:val="right"/></w:pPr><w:r><w:rPr><w:b/></w:rPr><w:t>{text}</w:t></w:r></w:p></w:hdr>')


def footer(text: str) -> str:
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:ftr {NS}>'
            f'<w:p><w:r><w:t xml:space="preserve">{text}  Page </w:t></w:r><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            '<w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r>'
            '<w:r><w:t>1</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p></w:ftr>')


def r(text: str, b: bool = False, extra: str = "") -> str:
    rpr = ("<w:b/>" if b else "") + extra
    return ('<w:r w:rsidR="00A1B2C3">' + (f"<w:rPr>{rpr}</w:rPr>" if rpr else "")
            + f'<w:t xml:space="preserve">{text}</w:t></w:r>')


def p(*runs: str, style: str | None = None, ppr_extra: str = "", mark_rpr: str = "") -> str:
    ppr = (f'<w:pStyle w:val="{style}"/>' if style else "") + ppr_extra + (f"<w:rPr>{mark_rpr}</w:rPr>" if mark_rpr else "")
    return '<w:p w:rsidR="00A1B2C3" w:rsidRDefault="00A1B2C3">' + (f"<w:pPr>{ppr}</w:pPr>" if ppr else "") + "".join(runs) + "</w:p>"


def lab(text: str) -> str:
    """A label paragraph as Word writes it: bold, often split into two runs with a proofing mark between."""
    if " " in text:
        a, b = text.split(" ", 1)
        return p(r(a + " ", True), '<w:proofErr w:type="spellStart"/>', r(b, True), '<w:proofErr w:type="spellEnd"/>',
                 style="FormLabel")
    return p(r(text, True), style="FormLabel")


def tc(*paras: str, w: int = 3000, props: str = "", shade: bool = False) -> str:
    sh = '<w:shd w:val="clear" w:color="auto" w:fill="D9E2F3"/>' if shade else ""
    return f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/>{props}{sh}</w:tcPr>{"".join(paras) or p()}</w:tc>'


def tr(*cells: str, height: int | None = None) -> str:
    trpr = f'<w:trPr><w:trHeight w:val="{height}"/></w:trPr>' if height else ""
    return f'<w:tr w:rsidR="00A1B2C3">{trpr}{"".join(cells)}</w:tr>'


def tbl(*rows: str, grid: tuple[int, ...] = (3000, 6000)) -> str:
    g = "".join(f'<w:gridCol w:w="{x}"/>' for x in grid)
    return (f'<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="0" w:type="auto"/><w:tblLook w:val="04A0"/></w:tblPr>'
            f'<w:tblGrid>{g}</w:tblGrid>{"".join(rows)}</w:tbl>')


def sect(landscape: bool = False) -> str:
    size = '<w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/>' if landscape else '<w:pgSz w:w="11906" w:h="16838"/>'
    return (f'<w:sectPr w:rsidR="00A1B2C3"><w:headerReference w:type="default" r:id="rId4"/><w:footerReference w:type="default" r:id="rId5"/>'
            f'{size}<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="567" w:footer="567" w:gutter="0"/>'
            '<w:cols w:space="708"/></w:sectPr>')


def docx(body: str, form_no: str = "FORM TQ-01 Rev 2", track: bool = False, landscape: bool = False) -> bytes:
    xml = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n<w:document {NS}><w:body>{body}{sect(landscape)}</w:body></w:document>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/_rels/document.xml.rels", DOC_RELS)
        z.writestr("word/document.xml", xml)
        z.writestr("word/styles.xml", STYLES)
        z.writestr("word/settings.xml", settings(track))
        z.writestr("word/numbering.xml", NUMBERING)
        z.writestr("word/header1.xml", header(form_no))
        z.writestr("word/footer1.xml", footer("Invented Co. TQ form, uncontrolled when printed."))
    return out.getvalue()


HEAD = tbl(
    tr(tc(lab("TQ No.")), tc(p(r("TQ-90012"))), tc(lab("Date")), tc(p(r("01-Dec-2026")))),
    tr(tc(lab("Project")), tc(p(r("Invented Gas Plant"))), tc(lab("Discipline")), tc(p(r("Mechanical")))),
    tr(tc(lab("Document ref.")), tc(p(r("ABC-ME-DS-0101 Rev B"))), tc(lab("Response required by")), tc(p(r("15-Dec-2026")))),
    grid=(2000, 3000, 2000, 3000),
)

Q = "May seal flush plan 53A be used for the invented pump P-901 instead of plan 53B?"


def form_a() -> bytes:
    """(a) 2-column table, header row 'Contractor query | COMPANY response', one blank response cell."""
    body = (p(r("TECHNICAL QUERY", True), ppr_extra='<w:jc w:val="center"/>') + HEAD + p()
            + tbl(tr(tc(lab("Contractor query"), shade=True, w=4500), tc(lab("COMPANY response"), shade=True, w=4500)),
                  tr(tc(p(r(Q)), p(r("Proposal: use plan 53A.")), w=4500), tc(p(), p(), w=4500), height=2400), grid=(4500, 4500))
            + p() + tbl(tr(tc(lab("Raised by")), tc(p(r("J. Invented")))), tr(tc(lab("Signature")), tc(p())), tr(tc(lab("Date")), tc(p()))))
    return docx(body)


def form_a2() -> bytes:
    """(a2) vertical layout: label cell left, answer cell right, plus contractor-side 'Contractor's proposal' and signature rows."""
    body = (HEAD + p()
            + tbl(tr(tc(lab("Query")), tc(p(r(Q)))),
                  tr(tc(lab("Contractor's proposal")), tc(p(r("Use plan 53A, see attached sketch.")))),
                  tr(tc(lab("Company Response")), tc(p(mark_rpr="<w:b/>"))),
                  tr(tc(lab("Response by (name)")), tc(p())),
                  tr(tc(lab("Signature / Date")), tc(p()))))
    return docx(body)


def form_b() -> bytes:
    """(b) CFC table: one answer row per numbered item (3 items)."""
    hdr = tr(tc(lab("Item"), w=800, shade=True), tc(lab("Clause"), w=1200, shade=True), tc(lab("Contractor comment"), w=4000, shade=True),
             tc(lab("Company response"), w=4000, shade=True))
    rows = [tr(tc(p(r(str(i))), w=800), tc(p(r(c)), w=1200), tc(p(r(t)), w=4000), tc(p(), w=4000)) for i, c, t in (
        (1, "6.2.1", "Proposed casing design pressure 40 barg; spec asks 45 barg."),
        (2, "7.1", "Proposed coupling guard material aluminium."),
        (3, "9.4", "Hydrotest duration 10 minutes proposed."))]
    body = p(r("CONCESSION / FIELD CHANGE (CFC) REQUEST", True)) + HEAD + p() + tbl(hdr, *rows, grid=(800, 1200, 4000, 4000))
    return docx(body, "FORM CFC-02 Rev 0")


def form_b2() -> bytes:
    """(b2) CFC where items 1 and 2 already carry an earlier COMPANY answer and only item 3 is open."""
    hdr = tr(tc(lab("Item"), w=800), tc(lab("Contractor comment"), w=4600), tc(lab("Company response"), w=4600))
    rows = [tr(tc(p(r("1"))), tc(p(r("Casing design pressure 40 barg proposed."))), tc(p(r("Rev 0: Not accepted. 45 barg required.")))),
            tr(tc(p(r("2"))), tc(p(r("Coupling guard aluminium."))), tc(p(r("Rev 0: Accepted.")))),
            tr(tc(p(r("3"))), tc(p(r("Hydrotest duration 10 minutes proposed."))), tc(p()))]
    return docx(p(r("CFC REQUEST Rev 1", True)) + tbl(hdr, *rows, grid=(800, 4600, 4600)), "FORM CFC-02 Rev 1")


def form_c() -> bytes:
    """(c) header block + 'Reply' heading paragraph with blank lines under it, then a sign-off block."""
    body = (HEAD + p() + p(r("1.0 Query", True), style="Heading2") + p(r(Q)) + p()
            + p(r("2.0 Reply", True), style="Heading2") + p() + p() + p()
            + p(r("3.0 Approval", True), style="Heading2") + tbl(tr(tc(lab("Approved by")), tc(p())), tr(tc(lab("Date")), tc(p()))))
    return docx(body)


def form_c2() -> bytes:
    """(c2) 'Company reply:' as a plain bold line in the body, nothing after it but the end of the document."""
    return docx(HEAD + p() + p(r("Query: ", True), r(Q)) + p() + p(r("Company reply:", True)))


def form_d(fill: str) -> bytes:
    """(d) answer cell pre-filled with a placeholder."""
    body = (HEAD + p() + tbl(tr(tc(lab("Query")), tc(p(r(Q)))),
                             tr(tc(lab("Company Response")), tc(p(r(fill)))),
                             tr(tc(p()), tc(p())),  # a blank spacer row, as forms often have
                             tr(tc(lab("Status")), tc(p(r("Open"))))))
    return docx(body)


def form_e_merged() -> bytes:
    """(e1) merged cells: label spans two rows (vMerge) beside a wide answer cell made of gridSpan, plus a merged-down answer area."""
    vm_r = '<w:vMerge w:val="restart"/>'
    vm_c = "<w:vMerge/>"
    body = (HEAD + p() + tbl(
        tr(tc(lab("Query"), w=2000), tc(p(r(Q)), w=7000, props='<w:gridSpan w:val="2"/>')),
        tr(tc(lab("Company response"), w=2000, props=vm_r), tc(p(), w=7000, props='<w:gridSpan w:val="2"/>' + vm_r)),
        tr(tc(p(), w=2000, props=vm_c), tc(p(), w=7000, props='<w:gridSpan w:val="2"/>' + vm_c)),
        tr(tc(lab("Accepted"), w=2000), tc(p(r("☐ Yes   ☐ No")), w=3500), tc(p(r("☐ With comments")), w=3500)),
        grid=(2000, 3500, 3500)))
    return docx(body)


def form_e_nested() -> bytes:
    """(e2) nested table: an outer 1-column frame whose cell holds the inner Q/A table."""
    inner = tbl(tr(tc(lab("Query"), w=2000), tc(p(r(Q)), w=6000)), tr(tc(lab("Company response"), w=2000), tc(p(), w=6000)),
                grid=(2000, 6000))
    outer = tbl(tr(tc(p(r("SECTION B: QUERY AND RESPONSE", True)), w=9000)), tr(tc(inner, p(), w=9000)), grid=(9000,))
    return docx(HEAD + p() + outer)


def form_f_sdt() -> bytes:
    """(f1) Word content control (plain text) in the response cell, showing its placeholder."""
    sdt = ('<w:sdt><w:sdtPr><w:alias w:val="Company response"/><w:tag w:val="resp"/><w:id w:val="-1234"/><w:showingPlcHdr/><w:text w:multiLine="1"/></w:sdtPr>'
           '<w:sdtContent><w:p><w:r><w:rPr><w:rStyle w:val="PlaceholderText"/></w:rPr><w:t>Click or tap here to enter text.</w:t></w:r></w:p></w:sdtContent></w:sdt>')
    body = HEAD + p() + tbl(tr(tc(lab("Query")), tc(p(r(Q)))),
                            tr(tc(lab("Company response")), f'<w:tc><w:tcPr><w:tcW w:w="6000" w:type="dxa"/></w:tcPr>{sdt}</w:tc>'))
    return docx(body)


def form_f_legacy() -> bytes:
    """(f2) legacy FORMTEXT field in the response cell (Word 97 style forms)."""
    fld = ('<w:p><w:r><w:fldChar w:fldCharType="begin"><w:ffData><w:name w:val="Text1"/><w:enabled/><w:calcOnExit w:val="0"/><w:textInput/></w:ffData></w:fldChar></w:r>'
           '<w:r><w:instrText xml:space="preserve"> FORMTEXT </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r>'
           '<w:r><w:t>\u2002\u2002\u2002\u2002\u2002</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>')
    body = HEAD + p() + tbl(tr(tc(lab("Query")), tc(p(r(Q)))), tr(tc(lab("Company response")), tc(fld)),
                            tr(tc(lab("Accepted")), tc(p(r("FORMCHECKBOX placeholder: Yes / No")))))
    return docx(body)


def form_g_tracked() -> bytes:
    """(g) tracked changes on; the contractor's own text holds an insertion and a deletion; the answer cell holds a tracked deletion."""
    ins = '<w:ins w:id="1" w:author="Contractor" w:date="2026-12-01T10:00:00Z"><w:r><w:t xml:space="preserve"> (revised)</w:t></w:r></w:ins>'
    dele = ('<w:del w:id="2" w:author="Contractor" w:date="2026-12-01T10:00:00Z"><w:r><w:delText>To be answered by Company</w:delText></w:r></w:del>')
    body = HEAD + p() + tbl(tr(tc(lab("Query")), tc(p(r(Q), ins))), tr(tc(lab("Company response")), tc(f"<w:p>{dele}</w:p>")))
    return docx(body, track=True)


def form_h_landscape() -> bytes:
    """(h) landscape, multi-page (a long attachment list before the answer box), header/footer with form number."""
    filler = "".join(p(r(f"{i}. Invented reference document ABC-PR-{1000 + i} Rev {i % 3}, read for this query."), style="ListNumber")
                     for i in range(1, 60))
    body = (p(r("TECHNICAL QUERY (landscape form)", True)) + HEAD + p() + p(r("References", True), style="Heading2") + filler
            + tbl(tr(tc(lab("Query"), w=3000), tc(p(r(Q)), w=11000)), tr(tc(lab("Company response"), w=3000), tc(p(), w=11000)),
                  grid=(3000, 11000)))
    return docx(body, "FORM TQ-07 Rev 4 (landscape)", landscape=True)


def form_i_numbered_cell() -> bytes:
    """(i) the answer cell's empty paragraph carries list numbering and a styled run mark (Courier, blue): does the answer inherit it?"""
    cell = p(style="FormEntry", ppr_extra='<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>',
             mark_rpr='<w:rFonts w:ascii="Courier New" w:hAnsi="Courier New"/><w:color w:val="1F3864"/>')
    body = HEAD + p() + tbl(tr(tc(lab("Query")), tc(p(r(Q)))), tr(tc(lab("Company response")), tc(cell)))
    return docx(body)


def form_m_antwort() -> bytes:
    """(m) German labels: 'Antwort des Auftraggebers' (reply of the employer)."""
    body = HEAD + p() + tbl(tr(tc(lab("Frage")), tc(p(r(Q)))), tr(tc(lab("Antwort des Auftraggebers")), tc(p())))
    return docx(body)


def form_m_twocol() -> bytes:
    """(m2) two side-by-side question/answer blocks (TQ 1 and TQ 2 on one sheet), each with its own 'Company response' cell."""
    body = HEAD + p() + tbl(
        tr(tc(lab("Query 1"), w=2250), tc(p(r("Plan 53A?")), w=2250), tc(lab("Query 2"), w=2250), tc(p(r("Coupling guard?")), w=2250)),
        tr(tc(lab("Company response"), w=2250), tc(p(), w=2250), tc(lab("Company response"), w=2250), tc(p(), w=2250)),
        grid=(2250, 2250, 2250, 2250))
    return docx(body)


def form_n_earlier() -> bytes:
    """(n) the answer box already holds an earlier COMPANY answer (Rev 0), and a blank 'Company response (Rev 1)' row below."""
    body = HEAD + p() + tbl(tr(tc(lab("Query")), tc(p(r(Q)))),
                            tr(tc(lab("Company response")), tc(p(r("Rev 0 (05-Nov-2026): Not accepted; plan 53B required.")))),
                            tr(tc(lab("Contractor's reply")), tc(p(r("We maintain 53A; see cost comparison attached.")))),
                            tr(tc(lab("Company response (Rev 1)")), tc(p())))
    return docx(body)


def form_n2_earlier_only() -> bytes:
    """(n2) the only answer box holds an earlier COMPANY answer; no blank box."""
    body = HEAD + p() + tbl(tr(tc(lab("Query")), tc(p(r(Q)))),
                            tr(tc(lab("Company response")), tc(p(r("Rev 0: Not accepted; plan 53B required.")))))
    return docx(body)


def form_label_under() -> bytes:
    """(x) label in its own cell with blank lines under it in the SAME cell (a big box)."""
    body = HEAD + p() + tbl(tr(tc(lab("Query"), p(r(Q)), w=9000)), tr(tc(lab("COMPANY REPLY:"), p(), p(), p(), w=9000)), grid=(9000,))
    return docx(body)


def form_reply_required_only() -> bytes:
    """(y) a form where the only reply-ish labels are dates/names: 'Response required by', 'Reply date'."""
    body = HEAD + p() + tbl(tr(tc(lab("Query")), tc(p(r(Q)))), tr(tc(lab("Reply date")), tc(p())), tr(tc(lab("Comments")), tc(p())))
    return docx(body)


WORD_FORMS = {
    "a_two_col_header": form_a,
    "a2_vertical_label_left": form_a2,
    "b_cfc_three_items": form_b,
    "b2_cfc_items_1_2_answered": form_b2,
    "c_reply_heading": form_c,
    "c2_reply_line_at_end": form_c2,
    "d_pending": lambda: form_d("Pending"),
    "d_tba": lambda: form_d("TBA"),
    "d_na": lambda: form_d("N/A"),
    "e1_merged": form_e_merged,
    "e2_nested": form_e_nested,
    "f1_content_control": form_f_sdt,
    "f2_legacy_formtext": form_f_legacy,
    "g_tracked_changes": form_g_tracked,
    "h_landscape_multipage": form_h_landscape,
    "i_numbered_styled_cell": form_i_numbered_cell,
    "m_german_antwort": form_m_antwort,
    "m2_two_side_by_side": form_m_twocol,
    "n_earlier_answer_plus_rev1": form_n_earlier,
    "n2_earlier_answer_only": form_n2_earlier_only,
    "x_label_with_blank_lines_in_cell": form_label_under,
    "y_only_date_fields": form_reply_required_only,
}
