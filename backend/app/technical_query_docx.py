"""Small dependency-free DOCX response renderer for approved query drafts."""

from __future__ import annotations

import io
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from . import document_names
from . import technical_query_clean as C
from .aim_review_gate import AI_MARK
from .brand import APP_NAME
from .config import settings
from .technical_query_tables import shown
from .technical_query_unfinished import stored as unfinished

_CONTENT = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>
<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>
</Types>"""
_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
_DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>
<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>
</Relationships>"""
_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _style(sid: str, name: str, *, based: str | None = "Normal", ppr: str = "", rpr: str = "", kind: str = "paragraph", nxt: str | None = None) -> str:
    return (
        f'<w:style w:type="{kind}" w:styleId="{sid}"><w:name w:val="{name}"/>'
        + (f'<w:basedOn w:val="{based}"/>' if based else "")
        + (f'<w:next w:val="{nxt}"/>' if nxt else "")
        + "<w:qFormat/>"
        + (f"<w:pPr>{ppr}</w:pPr>" if ppr else "")
        + (f"<w:rPr>{rpr}</w:rPr>" if rpr else "")
        + "</w:style>"
    )


_STYLES = (
    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {_NS}>'
    '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/><w:color w:val="000000"/><w:sz w:val="21"/></w:rPr></w:rPrDefault>'
    '<w:pPrDefault><w:pPr><w:spacing w:after="100" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
    + _style("Title", "Title", ppr='<w:spacing w:before="0" w:after="160"/>', rpr='<w:b/><w:color w:val="12384F"/><w:sz w:val="36"/>', nxt="Normal")
    + _style("Heading1", "heading 1", ppr='<w:keepNext/><w:spacing w:before="280" w:after="100"/><w:outlineLvl w:val="0"/>', rpr='<w:b/><w:color w:val="12384F"/><w:sz w:val="28"/>', nxt="Normal")
    + _style("Heading2", "heading 2", ppr='<w:keepNext/><w:spacing w:before="200" w:after="80"/><w:outlineLvl w:val="1"/>', rpr='<w:b/><w:color w:val="12384F"/><w:sz w:val="24"/>', nxt="Normal")
    + _style("Heading3", "heading 3", ppr='<w:keepNext/><w:spacing w:before="160" w:after="60"/><w:outlineLvl w:val="2"/>', rpr='<w:b/><w:sz w:val="22"/>', nxt="Normal")
    + _style("ListBullet", "List Bullet", ppr='<w:ind w:left="540" w:hanging="270"/><w:spacing w:after="40"/>')
    + _style("ListNumber", "List Number", ppr='<w:ind w:left="540" w:hanging="360"/><w:spacing w:after="40"/>')
    + _style("Header", "header", ppr='<w:pBdr><w:bottom w:val="single" w:sz="4" w:space="1" w:color="999999"/></w:pBdr>', rpr='<w:sz w:val="17"/><w:color w:val="555555"/>')
    + _style("Footer", "footer", ppr='<w:jc w:val="center"/>', rpr='<w:sz w:val="17"/><w:color w:val="555555"/>')
    + _style("Banner", "Banner", ppr='<w:pBdr><w:top w:val="single" w:sz="6" w:space="2" w:color="B45309"/><w:bottom w:val="single" w:sz="6" w:space="2" w:color="B45309"/></w:pBdr>', rpr='<w:b/><w:color w:val="92400E"/>')
    + '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:tblPr><w:tblBorders>'
    + "".join(f'<w:{b} w:val="single" w:sz="4" w:space="0" w:color="9CA3AF"/>' for b in ("top", "left", "bottom", "right", "insideH", "insideV"))
    + '</w:tblBorders><w:tblCellMar><w:left w:w="80" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
    "</w:styles>"
)

APPROVED_STATES = {"approved", "sent", "awaiting_confirmation", "resolved"}
DRAFT_BANNER = "DRAFT - AI, to be checked - not for issue until an engineer approves"
#: The line over the reply in the team copy (the screen names the program that wrote it; a file never does).
LETTER_HEADER = "Draft: an engineer checks and signs before it is sent."
#: The heading of the checks' marks in the team copy: they are never part of the reply.
TEAM_POINTS = "Team note, not part of the reply: points to check before issue"

def _run(text: str, *, bold: bool = False, italic: bool = False, mono: bool = False, mark: bool = False) -> str:
    """One run; `mark`: the yellow of a sentence the engineer must check (team copy only). Properties in the order Word asks for."""
    props = (('<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/>' if mono else "") + ("<w:b/>" if bold else "") + ("<w:i/>" if italic else "")
             + ('<w:highlight w:val="yellow"/>' if mark else ""))  # fmt: skip
    props = f"<w:rPr>{props}</w:rPr>" if props else ""
    return f'<w:r>{props}<w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def _inline(text: str, bold: bool = False, own: bool = True) -> str:
    """One line with its Markdown signs read as Word runs (`technical_query_clean.inline`); `own` False: the contractor's words."""
    return "".join(_run(r.text, bold=r.bold, italic=r.italic, mono=r.mono) for r in C.inline([(text, None)], bold=bold, own=own))


def _para(runs: str, style: str | None = None, extra: str = "") -> str:
    ppr = (f'<w:pStyle w:val="{style}"/>' if style else "") + extra
    return f"<w:p>{f'<w:pPr>{ppr}</w:pPr>' if ppr else ''}{runs}</w:p>"


def _p(text: str, bold: bool = False, style: str | None = None, md: bool = False, own: bool = True) -> str:
    """PLAIN by default (quotes, appendix text, labels, ids stay character for character); md=True only for the AI's own prose."""
    # Word shows a newline inside one text run as a space, so each line is its own run with an explicit break between them.
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    one = (lambda line, b: _inline(line, b, own)) if md else (lambda line, b: _run(line, bold=b))
    return _para("<w:r><w:br/></w:r>".join(one(line, bold) for line in lines), style)


_BULLET = re.compile(r"^\s*[-*+\u2022]\s+(.*\S)\s*$")
_NUMBERED = re.compile(r"^\s*(\d{1,3})[.)]\s+(.*\S)\s*$")
#: A heading line. The closing hashes and spaces are taken off in code (`_heading_words`), never by the pattern: a lazy group
#: before `\s*#*\s*$` was quadratic on a long line of hashes (10.6 s on 50,000; reviewer A of #2325, round 2).
_HEADING = re.compile(r"^\s{0,3}(#{1,6}(?=\s)|#{2,6}(?=[^\s#\d]))\s*(.*)$")


def _heading_words(m: re.Match) -> str:
    return m.group(2).rstrip().rstrip("#").rstrip()
_RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")


_DOUBLE_PAGE = re.compile(r"\b(pages?)[ ,.:;]+(?=pages?\b)", re.IGNORECASE)


def shown_place(text: str) -> str:
    """A clause / page cell with no doubled "page page"."""
    return _DOUBLE_PAGE.sub("", text)


def markdown(text: str, own: bool = True) -> str:
    """Markdown as Word paragraphs: headings (Heading 3), bullets, numbered lines, bold and italic. `own` False: the contractor's words. A
    line that only named the AI that wrote it is left out."""
    out: list[str] = []
    plain: list[str] = []

    def flush() -> None:
        if plain:
            out.append(_p("\n".join(plain), md=True, own=own))
            plain.clear()

    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not line.strip() or _RULE.match(line):
            flush()
        elif own and not C.inline([(line, None)]):
            continue
        elif m := _HEADING.match(line):
            flush()
            out.append(_para(_inline(_heading_words(m), own=own), "Heading3"))
        elif m := _BULLET.match(line):
            flush()
            out.append(_para(_run("\u2022\t") + _inline(m.group(1), own=own), "ListBullet", '<w:tabs><w:tab w:val="left" w:pos="540"/></w:tabs>'))
        elif m := _NUMBERED.match(line):
            flush()
            out.append(_para(_run(f"{m.group(1)}.\t") + _inline(m.group(2), own=own), "ListNumber", '<w:tabs><w:tab w:val="left" w:pos="540"/></w:tabs>'))
        else:
            plain.append(line.strip())
    flush()
    return "".join(out) or _p("")


def _cell(content: str, width: int, shade: str | None = None) -> str:
    fill = f'<w:shd w:val="clear" w:color="auto" w:fill="{shade}"/>' if shade else ""
    return f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{fill}</w:tcPr>{content or _p("")}</w:tc>'


def _table(rows: list[list[str]], widths: list[int], header: bool = False, min_height: int = 0) -> str:
    """rows hold ready paragraphs XML (or plain text, wrapped here)."""
    out = [f'<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="{sum(widths)}" w:type="dxa"/><w:tblLayout w:type="fixed"/></w:tblPr><w:tblGrid>']
    out.append("".join(f'<w:gridCol w:w="{w}"/>' for w in widths) + "</w:tblGrid>")
    for n, row in enumerate(rows):
        head = header and n == 0
        trpr = ("<w:trPr><w:cantSplit/>" + ("<w:tblHeader/>" if head else "") + (f'<w:trHeight w:val="{min_height}" w:hRule="atLeast"/>' if min_height and not head else "") + "</w:trPr>")
        cells = "".join(
            _cell(c if c.startswith("<w:p") else _p(c, bold=head), w, "E5EDF2" if head else None) for c, w in zip(row, widths, strict=True)
        )
        out.append(f"<w:tr>{trpr}{cells}</w:tr>")
    out.append("</w:tbl>")
    return "".join(out) + _p("")


def _heading(text: str, level: int = 1) -> str:
    return _para(_run(text), f"Heading{level}")


def _field(instr: str) -> str:
    return (
        f'<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> {instr} </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>'
    )


def _header_xml(left: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:hdr {_NS}>{_para(_run(left), "Header")}</w:hdr>'


def _footer_xml(label: str) -> str:
    runs = _run(f"{label}  |  Page " if label else "Page ") + _field("PAGE") + _run(" of ") + _field("NUMPAGES")
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:ftr {_NS}>{_para(runs, "Footer")}</w:ftr>'


def _project(query: dict) -> str:
    """The project code printed in front of the reference number ("<project>-<contractor>-<company>-<TYPE>-<n>"), else not stated."""
    parts = [p for p in str(query.get("ref_key") or "").split("-") if p]
    return parts[0] if len(parts) >= 4 else "Not stated"


NO_NUMBER = "(no number)"


def _query_number(query: dict) -> str:
    """The query's own number, or NO_NUMBER: the internal id never reaches the letter (it means nothing to a contractor)."""
    from .technical_query_subject import display_number

    return query.get("ref_display") or display_number(query) or NO_NUMBER


#: A name that ends like a file ("....pdf", "....docx"): never shown as a letter's subject as it stands.
_FILE_END = re.compile(r"\.(?:pdf|docx?|xlsx?|xlsm|msg|eml|zip|txt|csv|dwg|dxf|png|jpe?g|tiff?|pptx?)$", re.IGNORECASE)
_SUBJECT_WORD = re.compile(r"[^\W\d_]{3,}")
#: Placeholders the engineer completes: bracketed and named, so they cannot pass for real values.
TO_PLACEHOLDER = "[originator: name and organisation - engineer to complete]"
ATTENTION_PLACEHOLDER = "[name and role of the originator - engineer to complete]"
SIGNATURE_LINES = ("[Name - engineer to complete]", "[Position - engineer to complete]", "for and on behalf of COMPANY")


def _subject_text(raw: str | None) -> str | None:
    """A subject candidate made readable: Re:/Fwd: and the query number taken off, a file ending dropped, underscores as spaces. None when
    nothing readable is left, or when it was a file name with fewer than two words (a scan or a running number is no subject)."""
    from .technical_query_subject import _REPLY, REF

    text = _REPLY.sub("", str(raw or "")).strip()
    file_like = bool(_FILE_END.search(text))
    text = _FILE_END.sub("", text)
    text = REF.sub(" ", text).replace("_", " ")
    text = " ".join(text.split()).strip(" -\u2013\u2014:.")
    if not text or (file_like and len(_SUBJECT_WORD.findall(text)) < 2):
        return None
    return text[:200]


def letter_subject(query: dict) -> str:
    """The reply's subject: the query's own title (read from its email subject), else its subject made readable, else the query type and
    number. Never a file name as it stands (live read, 16 Dec 2026: the subject line was a raw file name)."""
    from .technical_query_subject import TYPE_WORDS, parse

    parsed = parse(query.get("subject")) or {}
    for n, raw in enumerate((query.get("title_short"), parsed.get("title"), query.get("subject"))):
        text = _subject_text(raw)
        # a title read from the subject is used when it holds two words or more (a lone word is often the tail of a title the reader
        # split after a word it took for a discipline code); else the whole subject, made readable
        if text and (n == 2 or len(_SUBJECT_WORD.findall(text)) >= 2):
            return text
    kind = TYPE_WORDS.get(str(query.get("ref_type") or parsed.get("type") or "").upper(), "Technical query")
    return f"{kind} {_query_number(query)}"


def _addressee(query: dict) -> list[tuple[str, str]]:
    """To / Attention lines: the originator's organisation when the query stores it, else a placeholder the engineer completes."""
    from .technical_query_subject import parse

    org = str(query.get("contractor_name") or "").strip()
    if not org:  # else the contractor's code in the query number, said as a code for the engineer to complete
        code = next((c for raw in (query.get("subject"), query.get("ref_key")) if (c := (parse(raw) or {}).get("contractor_code"))), None)
        org = f"{code} [contractor code from the query number: full name - engineer to complete]" if code else ""
    return [("To", org or TO_PLACEHOLDER), ("Attention", ATTENTION_PLACEHOLDER)]


def _document_names(ids: set[str]) -> dict[str, str]:
    """File names for the cited documents: a contractor cannot read an internal id."""
    if not ids:
        return {}
    from .db import connect

    marks = ",".join("?" for _ in ids)
    with connect() as conn:
        rows = conn.execute(
            f"SELECT id,{document_names.shown_sql('')} AS filename FROM documents WHERE id IN ({marks})", tuple(ids)
        ).fetchall()
    return {row["id"]: row["filename"] for row in rows}


def no_evidence_line(citations: list) -> str:
    """The Evidence line when the verified-source table is empty. It states what the draft cites: sources cited but none marked verified by
    an engineer (the evidence state the table above lists) are said so; with nothing cited it says nothing is recorded. When some source IS
    marked verified the table is printed instead, so no count of verified ones is needed here."""
    n = sum(1 for c in citations if isinstance(c, dict))
    if not n:
        return "No verified source evidence is recorded. The engineer must resolve this before issue."
    return f"{n} {'source' if n == 1 else 'sources'} cited; none marked verified by an engineer. The engineer must resolve this before issue."


def _source_row(n: int, source: str, where: str, quote: str, check: str) -> list[str]:
    return [str(n), source, where, _p(quote) if not check else _para(_run(quote) + _run(f"  [{check}]", italic=True))]


def letter_xml(letter: dict, team: bool) -> str:
    """The clean letter (`technical_query_letter`) as Word paragraphs. In the team copy each sentence carries its evidence number
    (superscript) and a sentence that failed a check is highlighted; the contractor's letter carries neither."""
    out: list[str] = []
    plain: list[str] = []  # consecutive plain lines: one paragraph, a line break between them (as `markdown`)
    tabs = '<w:tabs><w:tab w:val="left" w:pos="540"/></w:tabs>'

    def flush() -> None:
        if plain:
            out.append(_para("<w:r><w:br/></w:r>".join(plain)))
            plain.clear()

    def runs_of(pieces: list[dict], first: str, bold: bool = False) -> str:
        # the whole line at once (bold may open in one sentence and close in the next); the space between two sentences is never marked
        line: list[tuple[str, int]] = []
        for j, piece in enumerate(pieces):
            line += [(" ", -1)] * bool(j) + [(first if j == 0 else str(piece.get("t") or "").strip(), j)]
        shown = C.inline(line, bold=bold)
        if not shown:
            return ""
        runs = []
        for j, piece in enumerate(pieces):
            begun = False  # the space after a sentence goes with the next one, so the evidence number stands right behind its own sentence
            while shown and (shown[0].tag == j or (shown[0].tag == -1 and not begun)):
                r = shown.pop(0)
                begun = begun or r.tag == j
                marked = team and r.tag == j and bool(piece.get("flag")) and not piece.get("wide")
                runs.append(_run(r.text, bold=r.bold, italic=r.italic, mono=r.mono, mark=marked))
            if team and piece.get("n"):
                runs.append(f'<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t xml:space="preserve">{int(piece["n"])}</w:t></w:r>')
        return "".join(runs)

    for pieces in letter.get("lines") or []:
        lead = str((pieces[0].get("t") if pieces else "") or "")
        if not pieces or _RULE.match(lead):
            flush()
        elif len(pieces) == 1 and pieces[0].get("head"):  # an item's heading sentence: a bold line of its own (`technical_query_letter`)
            flush()
            out.append(_para(runs_of(pieces, lead.strip().strip("*").strip(), bold=True)))
        elif m := _HEADING.match(lead):
            flush()
            out.append(_para(runs_of(pieces, _heading_words(m)), "Heading3"))
        elif m := _BULLET.match(lead):
            flush()
            out.append(_para(_run("•\t") + runs_of(pieces, m.group(1)), "ListBullet", tabs))
        elif m := _NUMBERED.match(lead):
            flush()
            out.append(_para(_run(f"{m.group(1)}.\t") + runs_of(pieces, m.group(2)), "ListNumber", tabs))
        else:
            if runs := runs_of(pieces, lead.strip()):
                plain.append(runs)
    flush()
    return "".join(out) or _p("")


def evidence_table(letter: dict) -> str:
    """The team note: one row per sentence of the letter (its number, words, class, sources with quotes, checks), then the code
    checks (cited clauses, design responsibility, earlier replies). Every cell is plain text."""
    rows = [[_p(h, bold=True) for h in ("Sentence no.", "Sentence", "Class", "Sources and quotes", "Checks")]]
    for e in letter.get("evidence") or []:
        sources = "; ".join(
            " ".join(str(x) for x in (s.get("label"), s.get("document"), f"page {s['page']}" if s.get("page") else None) if x)
            + (f": “{s['quote']}”" if s.get("quote") else "")
            for s in e.get("sources") or []
        )
        checks = C.our_line(" ".join([*(e.get("checks") or []), *([e["why"]] if e.get("why") else [])]))
        rows.append([_p(f"{e['n']}{' (note, not in the letter)' if e.get('note') else ''}"), _p(e.get("sentence") or "", md=True), _p(("CHECK: " if e.get("flag") else "") + (e.get("class_words") or "")),
                     _p(sources or "-"), _p(checks or "-")])  # fmt: skip
    out = [_table(rows, [700, 3100, 1600, 2600, 1360], header=True)] if len(rows) > 1 else []
    out += [_p(C.our_line(str(line))) for line in letter.get("checks") or []]
    return "".join(out)


def render(query: dict, output: Path | None = None, *, release: bool = False) -> Path:
    """The reply as a Word file. `release` (Optional approval mode, `technical_query_approval`): the clean letter of a reply NOT
    approved, with "DRAFT: not approved by COMPANY" as its first line, in its title, header and footer; an approved reply ignores it."""
    draft = query.get("drafts", [])[-1] if query.get("drafts") else None
    if draft is None:
        raise ValueError("a draft is required before generating a response")
    target = output or (
        settings.data_dir
        / "query_responses"
        / f"{query['id']}-v{draft['version']}.docx"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    citations = json.loads(draft.get("citations_json") or "[]")
    by_id = {e.get("id"): e for e in query.get("evidence") or []}  # a draft written before pages were spanned: its source row says
    names = _document_names(
        {e["document_id"] for e in query.get("evidence", [])}
        | {c["document_id"] for c in citations}
    )
    approved = query["status"] in APPROVED_STATES
    release = release and not approved  # an approved reply is never marked a draft
    clean = approved or release  # the letter without the team's notes
    today = datetime.now(UTC).strftime("%d %B %Y")
    number = _query_number(query)
    title = "Technical Query Response" if approved else "DRAFT Technical Query Response — engineer review required"
    if release:
        from .technical_query_approval import DRAFT_LINE, draft_line

        title = f"{DRAFT_LINE}: Technical Query Response"
    body: list[str] = ([_para(_run(draft_line(draft)), "Banner")] if release else []) + [_para(_run(title), "Title")]
    # 1. the header block
    info = [
        ("Project", _project(query)),
        ("Query number", number),
        ("Subject", letter_subject(query)),
        ("Date", today),
        ("Revision", str(draft["version"]) if approved else f"Draft {draft['version']}"),
    ]
    if query.get("received_at"):
        info.insert(4, ("Query received", str(query["received_at"])[:10]))
    body.append(_table([[_p(k, bold=True), v] for k, v in info], [2200, 7160]))
    # a letter: whom it is to, and an opening line (no position is stated in it: the answer below is the engineer's to approve)
    body.append(_table([[_p(k, bold=True), v] for k, v in _addressee(query)], [2200, 7160]))
    body.append(_p("Dear Sir or Madam,"))
    response = "our response" if approved else "the proposed response"
    body.append(_p(f"With reference to your query {number}, {response} is given below." if number != NO_NUMBER
                   else f"With reference to your query, {response} is given below."))
    if not clean:
        body.append(_para(_run(DRAFT_BANNER), "Banner"))
        # Until a reviewer approves, the words are an AI's: say so in the file (one home for the label: aim_review_gate.AI_MARK)
        # which program wrote it is on the app's own screen (`technical_query_writer`), never in a file (owner, 23 Dec 2026)
        body.append(_p(f"{AI_MARK}: not yet approved by an engineer.", True))
    # a reply written before its search had finished says so at the top of the file too (owner, 2 Dec 2026)
    body += [_p(C.our_line(line), True) for line in unfinished(draft)]

    # 2. the question: the extracted question the query page shows, never the raw attachment text
    body.append(_heading("1. Question"))
    asked = (query.get("extracted_question_main") or "").strip()
    if asked:
        body += [_p("Original question (from the email)", True), markdown(asked, own=False)]
    else:
        body.append(_p(
            "No question could be extracted from the email text; the query text as received is in Appendix A. "
            + (query.get("email_question_note") or "").strip()
        ))
        # the question read from the attachment (or an engineer's own wording) when nobody has confirmed one (live read, 16 Dec 2026)
        read = next((str(query.get(c) or "").strip() for c in ("edited_question", "proposed_question") if str(query.get(c) or "").strip()), "")
        if read and not (query.get("confirmed_question") or "").strip():
            body += [_p("Question as read from the query and its attachment" + ("" if approved else " (not yet confirmed by an engineer)"), True), markdown(read, own=False)]
    confirmed = (query.get("confirmed_question") or "").strip()
    if confirmed:
        body += [_p("Question answered (confirmed by the engineer)", True), markdown(confirmed, own=False)]

    # 3. the proposed answer: the clean letter (technical_query_letter) and, in the team copy, the evidence of each of its sentences;
    # markdown of the stored text only when no letter can be read from it
    from . import technical_query_letter

    letter = draft.get("letter") or technical_query_letter.split(draft, query.get("evidence") or [])
    answer_heading = "2. Response" if approved else "2. Proposed answer"
    if letter:
        body.append(_heading(answer_heading))
        if not clean and letter.get("header"):
            body.append(_p(LETTER_HEADER, True))
        body.append(letter_xml(letter, team=not clean))
        if not clean:
            body += [_heading("Evidence for each sentence (team note, not for the contractor)", 2), evidence_table(letter)]
    else:
        body += [_heading(answer_heading), markdown(draft["answer"])]
    from .technical_query_reply_checks import turned_back_mark

    handed_back = None if clean else turned_back_mark(draft["answer"] or "")
    if handed_back:  # the team's draft only, never an approved letter; labelled for the engineer, never rewritten
        body.append(_p("Check before issue: " + handed_back, True))
    if any(c.get("evidence_kind") for c in citations):
        body.append(_p("This reply cites a reading of a picture; see the cited passages." if approved
                       else "This reply cites an AI's reading of a picture (AI reading of the picture, to be checked); see the cited passages.", True))
    assumptions = json.loads(draft.get("assumptions_json") or "[]")
    if assumptions:
        body += [_heading("Assumptions", 2)] + [markdown("\n".join(f"- {x}" for x in assumptions))]
    # the checks' marks (a source the AI could not show, a check not run, what failed as the AI wrote it) are the team's, never the
    # reply's: a team note in the team copy, outside the reply, and never in an approved letter (standing order: internal AI or
    # process words only in a team-only note; #2294 review B)
    unresolved = [] if clean else json.loads(draft.get("unresolved_json") or "[]")
    if unresolved:
        body += [_heading(TEAM_POINTS, 2)] + [markdown("\n".join(f"- {C.our_line(str(x))}" for x in unresolved))]

    # 4. sources as numbered tables (source, clause or page, quote), keeping the quote-check labels
    body.append(_heading("3. Sources"))
    picture = "read from the picture" if approved else "AI reading of the picture, to be checked"
    sw = [500, 2600, 1700, 4560]
    head = ["No.", "Source", "Clause / page", "Quote and check"]
    if citations:
        body += [_heading("Cited passages", 2), _table(
            [head] + [
                _source_row(
                    # the source number is the team's key to the evidence panel: never in the approved letter (#2294 review B)
                    n, (f"[{c['label']}] " if not clean else "") + names.get(c["document_id"], c["document_id"]), c.get("pages") or by_id.get(c.get("evidence_id"), {}).get("pages_label") or f"page {c['page']}",
                    shown(c["exact_quote"]), picture if c.get("evidence_kind") else "",
                )
                for n, c in enumerate(citations, 1)
            ], sw, header=True)]
    body.append(_heading("Evidence", 2))
    coverage = query.get("evidence_coverage") or {}
    if coverage.get("line"):
        body.append(_p(C.our_line(str(coverage["line"]))))
    if coverage.get("top_rerank_score") is not None:
        body.append(_p(f"Best passage's relevance score (the search reranker's own score, a number and not a verdict): {coverage['top_rerank_score']}."))
    if not clean:  # found passages the draft was not given (not on the question's subject by a word check): counted, team copy
        left_out = query.get("off_subject_mark")  # set by the route for the person exporting (technical_query_auto.annotate_off_subject)
        if left_out:
            body.append(_p(C.our_line(str(left_out))))
    listed = [e for e in query.get("evidence") or [] if e.get("evidence_state", "verified") == "verified"]
    if not listed:
        body.append(_p(no_evidence_line(citations)))
    else:
        body.append(_table(
            [head] + [
                _source_row(
                    n, names.get(e["document_id"], e["document_id"]),
                    shown_place((f"{e['locator']}, " if e.get("locator") else "") + (e.get("pages_label") or f"page {e.get('page_start') or '?'}"))
                    + (f" ({e['match_count']} of {e['match_terms']} key terms)" if e.get("match_terms") else ""),
                    shown(e["exact_quote"]),
                    f"{e.get('evidence_state', 'unknown')}; {e.get('supersession_state', 'unknown')}"
                    + (f"; {picture}" if e.get("evidence_kind") else ""),
                )
                for n, e in enumerate(listed, 1)
            ], sw, header=True))

    # the letter's closing and signature, left for the engineer
    body += [_p("Yours faithfully,"), _p("\n".join(SIGNATURE_LINES))]

    # 5. approval block, left blank for the engineer
    body += [_heading("4. Approval"), _p("Left blank: the engineer completes it. Nothing is issued before this block is signed.")]
    body.append(_table(
        [["Role", "Name", "Signature", "Date"]] + [[_p(r, bold=True), "", "", ""] for r in ("Prepared", "Checked", "Approved")],
        [1800, 2800, 2800, 1960], header=True, min_height=520))

    # 6. the raw text as received, in an appendix
    attachments = query.get("attachment_context") or []
    if attachments:
        body.append(_heading("Appendix A. Original query text (as received)"))
        for part in attachments:
            body += [_p(f"Attachment text: {part['filename']}, page {part['page']}", True), _p(part["text"])]

    sect = (
        '<w:sectPr><w:headerReference w:type="default" r:id="rId2"/><w:footerReference w:type="default" r:id="rId3"/>'
        '<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1300" w:right="1273" w:bottom="1200" w:left="1273" w:header="560" w:footer="560" w:gutter="0"/></w:sectPr>'
    )
    document = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {_NS} '
        f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>{"".join(body)}{sect}</w:body></w:document>'
    )
    header_left = f"{_query_number(query)}  |  {letter_subject(query)}"[:140] + ("" if approved else "  |  DRAFT - AI, to be checked")
    if release:
        header_left = f"{_query_number(query)}  |  {letter_subject(query)}"[:140] + f"  |  {DRAFT_LINE}"
    footer = APP_NAME + ("" if approved else f" - {DRAFT_LINE}" if release else " - team copy, AI, to be checked")
    made = io.BytesIO()
    with ZipFile(made, "w", ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml", _CONTENT)
        package.writestr("_rels/.rels", _RELS)
        package.writestr("word/_rels/document.xml.rels", _DOC_RELS)
        package.writestr("word/styles.xml", _STYLES)
        package.writestr("word/header1.xml", _header_xml(header_left))
        package.writestr("word/footer1.xml", _footer_xml(footer))
        package.writestr("word/document.xml", document)
    if approved:  # every part of the finished file is read before it exists: no name of an AI program leaves in it
        C.refuse_docx(made.getvalue(), C.known_words(query, *names.values(), *(c.get("exact_quote") for c in citations)))
    target.write_bytes(made.getvalue())
    return target
