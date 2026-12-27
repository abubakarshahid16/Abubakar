"""The general review in the client's SEVEN-COLUMN comment sheet (master plan, 6 Dec 2026, priority 1 item 3).

ONE more rendering of the review's own view (`aim_review_view.build`), never a second content path: the rows are the view's comments
and confirmations in page order (so merged and split groups are exactly the review's own grouping, `aim_review_signed_groups.groups`,
and every row is one accept/reject decision), the counts are the contractor copy's (`aim_review_contractor.counts_of`: M + K = N, in
POINTS), the column names, the header labels, the title word and the cell writer are the app's CRS exporter's (`crs_export.HEADERS`,
`HEADER_FIELDS`, `SUBTITLE`, `default_company`, `_write`) and the styling is the one CRS layout's (`crs_layout`). The detailed team
workbook (`aim_review_sheet`) stays a separate file.

  * HEADER BLOCK: the company (from settings) and "COMMENT RESOLUTION SHEET"; the template's six fields; then the document number,
    the revision, the review date, who reviewed it (the AI mark, `AI_MARK`, until an engineer signs: then the signer and the date) and the
    counts line "N points reviewed, N in this file" (or "N points reviewed, M in this file, K not issued: <reasons>").
  * ROWS: Item No 1..N in sequence; Comment By is the AI mark until the sign-off, then the signer. Contractor's Response is
    always empty; Final Resolution is "Open" on a signed sheet, empty on a draft.
  * HONEST SEVERITY (#2092's six classes; "Should fix", the AI's own stored severity, under `K.RULE_STORED_SEVERITY`): "Must fix" and "Check a value" are printed ONLY on a point whose value code
    compared (a shown "Pass" or "Fail, compared by code", not a provisional figure). Any other such point is printed in the class an AI
    opinion has ("Recommendation" when it rests on engineering knowledge, else "Clarification question"); a missing value stays
    "Missing information"; the basis is printed beside the class, and an AI opinion says so.
  * SIGNED: built from the signed decisions (an edit's text replaces "We ask"; a rejected comment is left out and counted). Reads only:
    nothing is written, and the kept contractor copy is untouched.
  * A paper the COMPANY issued (`paper_issuer.company_issued`) has no client sheet: its comments are internal (`InternalOnly`).
  * READ BACK: the built bytes are read again and compared with the view: the seven headers and no eighth column, the numbers 1..N,
    each row's cells, and the counts line (N = the page's points, M = the points the rows cover, M + K = N, the reasons add up to K).
    A difference raises `crs_completeness.Incomplete` and the route answers 409 with the sentence (counts and numbers, no text).

THE PROFESSIONAL LAYOUT (CRS output audit A6, A7, A3, 7 Dec 2026; card rule `aim_review_card.RULE_ISSUED_ONE_COUNT`, which an unsigned
review takes and a sign-off records: a review signed before it keeps the layout above byte for byte):
  * A COMPACT HEADER: the company and "COMMENT RESOLUTION SHEET", the template's six fields beside the document number, revision,
    review date and reviewer (two columns of fields; the number and revision from the paper's recorded identity, `paper_meta`, else
    "not stated on the paper" when that identity holds none, never an empty cell), and ONE counts line, the one sentence of every file and the page
    (`aim_review_contractor.issued_statement`). The cited books not held, the counts to confirm and the rows' explanation are the
    team file's (its first sheet lists them all); nothing internal is named here.
  * PRINT: no frozen pane (the header block is not held on screen), the column-header row repeated on every printed page, "Page &P of
    &N" in the footer, landscape A4 fitted to one page wide, narrow margins, and each row as high as its wrapped text.
  * A CONCISE COMPANY COMMENT (`company_cell`): the class word and the request itself (the engineer's edit when there is one), then ONE
    basis line (`basis_line`): the standard and clause, with "(contract applicability to be confirmed)" when nothing recorded in the
    review establishes that the project's contract invokes it (only a point whose rule is a clause of a held contract or
    specification, `aim_review.CONTRACT_REQUIREMENT`, or whose book is a contract document by its recorded role, does), or
    engineering practice when no held standard governs it. The paper's quote, the rule's text and the reasoning stay in the team file.
  * READ BACK as before, in the new layout (`read_back_v2`): the seven headers, Item No 1..N, each row, the header's fields and the
    counts line (N, M, K, the reasons, and the rows = comments + please-confirm questions).

No model, no network, no write.
"""

from __future__ import annotations

import re
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font
from openpyxl.worksheet.page import PageMargins
from openpyxl.worksheet.properties import PageSetupProperties

from . import ai_words
from . import aim_review_card as K
from . import aim_review_contractor as C
from . import aim_review_to_confirm as TC
from .aim_review.book_owner import BASIS_WORDS as REFERENCE_PRACTICE
from .aim_review_gate import AI_MARK
from .aim_review_sheet import applies_text
from .crs_completeness import CUT_MARK, Incomplete, team_statement
from .crs_export import (
    ARIAL,
    BOX,
    HEADER_FIELDS,
    HEADERS,
    MAX_ROW_HEIGHT,
    SUBTITLE,
    WIDTHS,
    _write,
    default_company,
    safe_cell_text,
)
from .crs_layout import CHARS_PER_WIDTH, HEADING_FILL, style_header_row, style_table

SHEET = "CRS"
#: The labels the header block adds under the template's six fields (the master plan's header: number, revision, date, reviewer, counts).
NUMBER, REVISION, REVIEW_DATE, REVIEWED_BY, POINTS, ROWS = (
    "Document No.:",
    "Revision:",
    "Review date:",
    "Reviewed by:",
    "Points:",
    "Rows:",
)
#: Said beside a basis that does not name the AI itself (engineering advice): it is still an AI opinion.
AI_OPINION = "AI opinion"
#: The classes that claim a value was checked: only code's own comparison may carry them.
CODE_CLASSES = (K.MUST_FIX, K.CHECK)
#: Excel's own cell limit, less room for the note that says where the whole text is.
CELL_LIMIT = 32_000
CUT_NOTE = " (cut: the whole text is in the team file, Comments No. {n})"


class InternalOnly(ValueError):
    """The paper was issued by the COMPANY: its comments are internal, and only the team file is given out."""


def internal_only_words() -> str:
    from . import paper_issuer

    return f"No client comment sheet: {paper_issuer.company()} issued this paper, so its comments are internal. Download the team file."


# ------------------------------------------------------------------------------------------------ honest severity


def compared(p: dict) -> bool:
    """Did code compare this point's value (its shown label is code's own Pass or Fail, and the figure is not a provisional one)?"""
    return p.get("shown_label") in K.BY_CODE and not K._provisional(
        K._parts(p.get("code_note"))
    )


def honest_point(p: dict, stored: bool = False) -> tuple[str, str]:
    """(class, basis) of one point as the client sheet prints it: #2092's class, except that "Must fix" and "Check a value" stand only
    where code compared the value; any other such point is an AI opinion's class (advice: "Recommendation", else "Clarification
    question"), and a basis of code that compared nothing is a question. `stored`: card rule `K.RULE_STORED_SEVERITY`."""
    cls, basis = K.point_class(p, stored)
    if cls in CODE_CLASSES and not compared(p):
        cls = K.RECOMMEND if basis == K.BASIS_ADVICE else K.CLARIFY
        basis = K.BASIS_QUESTION if basis == K.BASIS_CODE else basis
    return cls, basis


def honest_class(
    comment: dict, members: list[dict], confirmation: bool = False, stored: bool = False
) -> tuple[str, str]:
    """(class, basis) of one row: a confirmation is "Please confirm"; a value the paper was said to state but code found on no page is
    "Missing information" (the card's G2 rule); otherwise the most severe of its points' honest classes. Never more severe than the
    page's own class: `rows_of` checks it and refuses the sheet otherwise."""
    first = members[0] if members else comment
    if comment.get(K.RULE_AI_FIRST):  # the AI's own class (`aim_review_ai_first`)
        return comment["severity"], comment.get("basis") or ""
    if confirmation or comment.get("severity") == K.CONFIRM:
        return K.CONFIRM, comment.get("basis") or K.basis_of(first)
    if comment.get("ask") == "open" and comment.get("severity") == K.MISSING:
        return K.MISSING, comment.get("basis") or K.BASIS_QUESTION
    found = [honest_point(m, stored) for m in (members or [comment])]
    return min(found, key=lambda c: K.SEVERITIES.index(c[0]))


def label(cls: str, basis: str) -> str:
    """The first line of a COMPANY Comments cell: the class and how it is known; engineering advice is named an AI opinion."""
    said = basis if basis != K.BASIS_ADVICE else f"{basis}, {AI_OPINION}"
    return f"{cls} ({said})" if said else cls


# ------------------------------------------------------------------------------------------------ the rows


def _members(view: dict, c: dict) -> list[dict]:
    by_n = {p["n"]: p for p in view.get("points") or []}
    return [by_n[n] for n in sorted(c.get("lines") or [c["n"]]) if n in by_n]


def comment_cell(c: dict, cls: str, basis: str) -> str:
    """COMPANY Comments: the class line, the title, and what the paper says, what the rule says and what we ask (an engineer's edit
    replaces the ask). A part with nothing in it is left out; a cell beyond Excel's limit is cut only with the mark and the note."""
    parts = [label(cls, basis), c.get("title") or ""]
    for head, text in (
        ("Paper says", c.get("paper_says")),
        ("Rule says", c.get("rule_says")),
        ("We ask", C._ask(c)),
    ):
        if str(text or "").strip():
            parts.append(f"{head}: {text}")
    text = safe_cell_text("\n".join(x for x in parts if x))
    if len(text) <= CELL_LIMIT:
        return text
    return text[: CELL_LIMIT - 1] + CUT_MARK + CUT_NOTE.format(n=c["n"])


def _page(c: dict) -> str:
    places = applies_text(c.get("applies_to"))
    if places:
        return places
    pages = [
        p
        for p in c.get("pages") or ([c["page"]] if c.get("page") is not None else [])
        if p is not None
    ]
    return ("Page " + ", ".join(map(str, pages))) if pages else ""


def signer(view: dict) -> dict | None:
    """{"by", "at"} when the review is SIGNED and no decision changed since; None for a draft, a sheet changed since sign-off, or a
    sign-off with no signer's name (the AI mark stays: never ", signed off <date>" with nobody before it)."""
    from .aim_review_signoff import SIGNED

    s = view.get("signoff") or {}
    signed = s.get("signed") if s.get("state") == SIGNED else None
    return signed if signed and str(signed.get("by") or "").strip() else None


def more_severe(cls: str, page: str | None) -> bool:
    """Is the sheet's class more severe than the page's own class (`aim_review_card.SEVERITIES`, most severe first)?"""
    known = K.SEVERITIES
    return cls in known and page in known and known.index(cls) < known.index(page)


def rows_of(view: dict, paper_name: str) -> list[list]:
    """The seven cells of every row, numbered 1..N: the comments, then the confirmations, each one decision; rejected ones left out."""
    from .crs_numbers import OPEN

    signed = signer(view)
    by = signed["by"] if signed else AI_MARK
    stored = K.RULE_STORED_SEVERITY in tuple(view.get("card_rules") or ())
    out = []
    issued, _rejected = C._issued(view)
    for number, (part, c) in enumerate(issued, 1):
        cls, basis = honest_class(c, _members(view, c), part == "confirmation", stored)
        if more_severe(
            cls, c.get("severity")
        ):  # honest only ever lowers a class: a higher one is a fault, never given out
            raise _refuse(
                view,
                f"row {number} would be more severe than the review's own comment {c['n']}",
            )
        cell = (
            company_cell(c, cls, _members(view, c))
            if C.issued_on(view)
            else comment_cell(c, cls, basis)
        )
        out.append([number, paper_name, _page(c), cell, by, "", OPEN if signed else ""])
    return out


# ------------------------------------------------------------------------------------------------ the concise COMPANY comment (A7, A3)

#: The class word the COMPANY comment opens with: the class itself, a clarification question said as "Question".
CLASS_WORDS = {K.CLARIFY: "Question"}
#: Said beside a held standard when nothing recorded in the review establishes that the project's contract invokes it (A3).
NOT_ESTABLISHED = "contract applicability to be confirmed"
#: `REFERENCE_PRACTICE` (imported above) is said beside another owner's company standard (`aim_review.book_owner`), never the paper's governing book.
#: Said beside a clause of a held contract part or specification: the contract itself is the basis.
CONTRACT_BASIS = "project contract or specification"
#: The basis when no held standard or contract clause governs the comment.
PRACTICE_BASIS = "Basis: engineering practice; not stated as a contract requirement"


def _one_line(text) -> str:
    return " ".join(str(text or "").split())


def contract_established(m: dict) -> bool:
    """Does the review itself record that this point's rule is the project's contract (a clause of a held contract part or
    specification that applies to the paper, `aim_review.CONTRACT_REQUIREMENT`, or a book whose recorded role is a contract document,
    `evidence_authority.CONTRACT`)? A held standard alone does not: the review does not record that the contract invokes it."""
    from . import aim_review, evidence_authority

    return (
        m.get("source") == aim_review.CONTRACT_REQUIREMENT
        or m.get("authority") == evidence_authority.CONTRACT
    )


def _reference_words(m: dict) -> str:
    """`REFERENCE_PRACTICE`, or the AI judgement's own words for a point whose book the AI judged (`book_owner.words`)."""
    from .aim_review.book_owner import words

    return (
        words(m.get("other_owner_by"))
        if m.get("other_owner_by")
        else REFERENCE_PRACTICE
    )


def basis_line(members: list[dict]) -> str:
    """ONE basis line for a row, from its points' own records: "Basis: <standard> cl. <clause> (<applicability>)", each distinct
    citation once in the points' order; engineering practice when none of them rests on a held book's clause (A7, A3)."""
    cites: list[str] = []
    for m in members:
        std = _one_line(m.get("standard"))
        if not std or m.get("source") in K.ADVICE_SOURCES:
            continue
        clause = _one_line(m.get("clause"))
        said = f"{std} cl. {clause}" if clause else std
        said += f" ({CONTRACT_BASIS if contract_established(m) else _reference_words(m) if m.get('other_owner') else NOT_ESTABLISHED})"
        if said not in cites:
            cites.append(said)
    return ("Basis: " + "; ".join(cites)) if cites else PRACTICE_BASIS


def company_cell(c: dict, cls: str, members: list[dict]) -> str:
    """COMPANY Comments, concise (A7): the class word and the request itself (an engineer's edit replaces the AI's ask; a comment with
    no ask says its title), then one basis line (`basis_line`). No quote, no reasoning, no process words: those are the team file's.
    A cell beyond Excel's limit is cut only with the mark and the note."""
    # the request as written, its lines kept (each line's spacing made single, empty lines dropped)
    ask = "\n".join(
        x for x in (_one_line(ln) for ln in C.contractor_ask(c).splitlines()) if x
    ) or _one_line(c.get("title"))
    word = CLASS_WORDS.get(cls, cls)
    request = ask if ask.casefold().startswith(word.casefold()) else f"{word}: {ask}"
    text = safe_cell_text(f"{request}\n{basis_line(members or [c])}")
    if len(text) <= CELL_LIMIT:
        return text
    return text[: CELL_LIMIT - 1] + CUT_MARK + CUT_NOTE.format(n=c["n"])


def statement(counts: dict) -> str:
    """The counts line: "N points reviewed, N in this file" when every point is in the file, else the contractor copy's own sentence."""
    if counts["not_issued"] == 0:
        return team_statement(counts["points"])
    return C.statement(counts)


# ------------------------------------------------------------------------------------------------ the header block


def header(view: dict, meta: dict, counts: dict, rows: int) -> list[tuple[str, str]]:
    """(label, value) of every header line, in order: the template's six, then number, revision, review date, reviewer, counts."""
    signed = signer(view)
    values = {
        "company_transmittal": "",
        "contractor_transmittal": "",
        "submittal_number": meta.get("submittal_number") or "",
        "document_title": meta.get("document_title") or "",
        "date_issued": str(signed["at"])[:10] if signed else "",
        "date_responded": "",
    }
    lines = [(lab, values.get(key, "")) for lab, key in HEADER_FIELDS]
    reviewer = (
        f"{signed['by']}, signed off {str(signed['at'])[:10]}" if signed else AI_MARK
    )
    return [*lines, (NUMBER, meta.get("document_number") or ""), (REVISION, meta.get("revision") or ""),
            (REVIEW_DATE, str(view.get("finished_at") or "")[:10]), (REVIEWED_BY, reviewer), (POINTS, statement(counts)),
            (ROWS, f"{rows} rows cover the {counts['in_file']} points in this file; one row is one decision, and a row may cover "
                   "several points"),
            # each cited book not held, and the points to confirm (`aim_review_to_confirm`; a signed older review: none)
            *((f"{lab}:", words) for lab, words in TC.first_sheet(view, team=False))]  # fmt: skip


def build(view: dict, meta: dict) -> tuple[bytes, dict]:
    """(the seven-column workbook, its counts), read back before it is returned (`read_back` raises `Incomplete`). A review under the
    one definition of issued gets the professional layout (`build_v2`); a review signed before it keeps this one."""
    if C.issued_on(view):
        return build_v2(view, meta)
    view = ai_words.shown(view)
    counts = C.counts_of(view)
    rows = rows_of(view, meta.get("document_name") or "")
    head = header(view, meta, counts, len(rows))
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET
    _write(ws, 1, 1, default_company() or None).font = Font(
        name=ARIAL, bold=True, size=12
    )
    _write(ws, 2, 1, SUBTITLE).font = Font(name=ARIAL, bold=True, size=12)
    for r, (lab, value) in enumerate(head, 3):
        _write(ws, r, 1, lab).font = Font(name=ARIAL, bold=True, size=10)
        _write(ws, r, 2, value or None)
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=len(HEADERS))
    top = 3 + len(head) + 1
    for c, name in enumerate(HEADERS, 1):
        _write(ws, top, c, name)
    for r, values in enumerate(rows, top + 1):
        for c, value in enumerate(values, 1):
            _write(ws, r, c, value if value != "" else None)
    style_table(
        ws, top, len(HEADERS), top + len(rows), [WIDTHS[k] for k in sorted(WIDTHS)]
    )
    for r in range(top + 1, top + len(rows) + 1):
        ws.cell(row=r, column=1).alignment = Alignment(
            horizontal="center", vertical="top"
        )
    out = BytesIO()
    wb.save(out)
    data = out.getvalue()
    read_back(data, view, rows, counts)
    return data, counts


# ------------------------------------------------------------------------------------------------ read back

_COUNTS = re.compile(
    r"^(\d+) points reviewed, (\d+) in this file(?:, (\d+) not issued: (.*))?$"
)


def _refuse(view: dict, why: str) -> Incomplete:
    n = (view.get("counts") or {}).get("points")
    return Incomplete({"ok": False, "page": n, "problems": [why],
                       "sentence": f"The client comment sheet was not given out: {why}. The page has {n} points."})  # fmt: skip


def read_back(data: bytes, view: dict, rows: list[list], counts: dict) -> None:
    """THE COUNTS, READ BACK FROM THE BYTES (completeness is a hard rule): the seven headers and no eighth column, the Item Nos 1..N,
    each row as the view says it, and the counts line: N = the page's points, M = the points the issued rows cover, M + K = N, the
    reasons add up to K. Raises `Incomplete` with a sentence of counts and numbers (no document text)."""
    ws = load_workbook(BytesIO(data))[SHEET]
    values = [list(r) for r in ws.iter_rows(values_only=True)]
    top = next((i for i, r in enumerate(values) if r and r[0] == HEADERS[0]), None)
    if (
        top is None
        or values[top][: len(HEADERS)] != list(HEADERS)
        or ws.max_column != len(HEADERS)
    ):
        raise _refuse(view, "the sheet does not have the seven columns")
    got = [r for r in values[top + 1 :] if any(v is not None for v in r)]
    numbers = [r[0] for r in got]
    if numbers != list(range(1, len(got) + 1)):
        raise _refuse(view, "the rows are not numbered 1 to N in sequence")
    if len(got) != counts["comments"] + counts["confirmations"] or len(got) != len(
        rows
    ):
        raise _refuse(
            view,
            f"the sheet has {len(got)} rows, the review has {counts['comments'] + counts['confirmations']} to give out",
        )
    for r, want in zip(got, rows, strict=True):
        if [v if v is not None else "" for v in r] != [safe_cell_text(v) for v in want]:
            raise _refuse(view, f"row {r[0]} is not the review's comment {r[0]}")
    said = {str(r[0]): str(r[1] or "") for r in values[:top] if r and r[0]}
    m = _COUNTS.match(said.get(POINTS, ""))
    if m is None:
        raise _refuse(view, "the header does not state the points")
    n, in_file = int(m.group(1)), int(m.group(2))
    k = int(m.group(3) or 0)
    reasons = [
        int(x.split(" ", 1)[0])
        for x in (m.group(4) or "").split("; ")
        if x[:1].isdigit()
    ]
    covered = sum(len(c.get("lines") or [c["n"]]) for _p, c in C._issued(view)[0])
    total = (view.get("counts") or {}).get("points")
    if not (
        n == total and in_file == covered and in_file + k == n and sum(reasons) == k
    ):
        raise _refuse(
            view,
            f"the header says {n} points, {in_file} in this file and {k} not issued; the rows cover {covered} of {total}",
        )


# ------------------------------------------------------------------------------------------------ the professional layout (A6)

#: The seven columns' widths in the professional layout (one A4 landscape page wide); the column names are `crs_export.HEADERS`.
WIDTHS_V2 = (7.0, 20.0, 18.0, 62.0, 16.0, 32.0, 13.0)
#: The header block: the template's six fields in columns A:B (label) and C:D (value); the paper's four beside them in E (label)
#: and F:G (value); the counts line across the sheet. Rows 1 and 2 are the company and the title.
FIRST_FIELD_ROW = 3
POINT_HEIGHT = 12.75  # one line of Arial 10, in points
FOOTER = "Page &P of &N"
#: The document number or revision when the paper's recorded identity holds none: the identity was read and states none, or no
#: identity of the paper is recorded at all (never an empty cell, never a guess).
NOT_STATED = "not stated on the paper"
NOT_RECORDED = "not recorded for this paper"


def _height(texts: list[tuple[object, float]]) -> float:
    """A row's height in points: enough lines for the longest wrapped cell (its text over its width), one line at least."""
    lines = 1
    for value, width in texts:
        text = "" if value is None else str(value)
        per = max(4, int(width * CHARS_PER_WIDTH))
        lines = max(
            lines, sum(max(1, -(-len(part) // per)) for part in text.split("\n"))
        )
    return min(MAX_ROW_HEIGHT, max(15.0, lines * POINT_HEIGHT + 3))


def header_v2(
    view: dict, meta: dict, counts: dict
) -> tuple[list[tuple[str, str]], list[tuple[str, str]], str]:
    """(the template's six fields, the paper's four: number, revision, review date, reviewer, the counts line)."""
    signed = signer(view)
    values = {
        "company_transmittal": "",
        "contractor_transmittal": "",
        "submittal_number": meta.get("submittal_number") or "",
        "document_title": meta.get("document_title") or "",
        "date_issued": str(signed["at"])[:10] if signed else "",
        "date_responded": "",
    }
    left = [(lab, values.get(key, "")) for lab, key in HEADER_FIELDS]
    reviewer = (
        f"{signed['by']}, signed off {str(signed['at'])[:10]}" if signed else AI_MARK
    )
    unknown = (
        NOT_STATED if meta.get("classified") else NOT_RECORDED
    )  # never an empty cell (live walk, 7 Dec 2026)
    right = [(NUMBER, meta.get("document_number") or unknown), (REVISION, meta.get("revision") or unknown),
             (REVIEW_DATE, str(view.get("finished_at") or "")[:10]), (REVIEWED_BY, reviewer)]  # fmt: skip
    return left, right, C.issued_statement(counts, C.THIS_FILE)


def _field(ws, row: int, col: int, label: str, value, span: tuple[int, int]) -> None:
    lab = _write(ws, row, col, label)
    lab.font = Font(name=ARIAL, bold=True, size=10)
    lab.fill = HEADING_FILL
    lab.alignment = Alignment(vertical="top", wrap_text=True)
    if col + 1 < span[0]:
        ws.merge_cells(
            start_row=row, start_column=col, end_row=row, end_column=span[0] - 1
        )
    cell = _write(ws, row, span[0], value or None)
    cell.font = Font(name=ARIAL, size=10)
    cell.alignment = Alignment(vertical="top", wrap_text=True)
    if span[1] > span[0]:
        ws.merge_cells(
            start_row=row, start_column=span[0], end_row=row, end_column=span[1]
        )
    for c in range(col, span[1] + 1):
        ws.cell(row=row, column=c).border = BOX


#: The header label of the line that says how many points were one point raised more than once (`_joined_row`).
JOINED = "Joined:"


def joined_words(view: dict) -> str | None:
    """The client sheet's words for the issue record's joins (`aim_review_issue_join.shown_joins`): the counts only, no process words;
    None when no row is joined (the sheet is then as before). When the AI judged some of them one point (step 4) the two kinds are
    counted apart."""
    joined = view.get("issue_joins")
    if not isinstance(joined, dict) or not joined.get("lines"):
        return None
    n, m = joined["lines"], joined["issues"]
    ai_n, ai_m = joined.get("ai_lines") or 0, joined.get("ai_issues") or 0
    said = (
        [
            f"{n - ai_n} points word for word into {m - ai_m} row{'' if m - ai_m == 1 else 's'}"
        ]
        if m - ai_m
        else []
    )
    said += (
        [
            f"{ai_n} points the AI judged the same point into {ai_m} row{'' if ai_m == 1 else 's'}, to be checked"
        ]
        if ai_m
        else []
    )
    apart = f" ({'; '.join(said)})" if ai_m else ""
    return (
        f"{n} points were the same point raised more than once and are joined into {m} row{'' if m == 1 else 's'}{apart}; "
        "each such row lists every one of them"
    )


def _joined_row(ws, count_row: int, view: dict, last_col: int) -> int:
    """Under the counts line, the joined points' line when the review joined any (`joined_words`); the counts line's row otherwise."""
    words = joined_words(view)
    if not words:
        return count_row
    _field(ws, count_row + 1, 1, JOINED, words, (3, last_col))
    ws.row_dimensions[count_row + 1].height = _height([(words, sum(WIDTHS_V2[2:]))])
    return count_row + 1


def build_v2(view: dict, meta: dict) -> tuple[bytes, dict]:
    """The professional seven-column sheet (A6): compact header, one counts line, print setup, row heights; read back (`read_back_v2`)."""
    view = ai_words.shown(view)
    counts = C.counts_of(view)
    rows = rows_of(view, meta.get("document_name") or "")
    left, right, said = header_v2(view, meta, counts)
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET
    last_col = len(HEADERS)
    for i, w in enumerate(WIDTHS_V2, 1):
        ws.column_dimensions[chr(64 + i)].width = w
    for r, value, size in ((1, default_company() or None, 11), (2, SUBTITLE, 14)):
        cell = _write(ws, r, 1, value)
        cell.font = Font(name=ARIAL, bold=True, size=size)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=last_col)
    ws.row_dimensions[2].height = 22
    for i in range(max(len(left), len(right))):
        r = FIRST_FIELD_ROW + i
        texts = []
        if i < len(left):
            _field(ws, r, 1, left[i][0], left[i][1], (3, 4))
            texts.append((left[i][1], WIDTHS_V2[2] + WIDTHS_V2[3]))
        if i < len(right):
            _field(ws, r, 5, right[i][0], right[i][1], (6, 7))
            texts.append((right[i][1], WIDTHS_V2[5] + WIDTHS_V2[6]))
        ws.row_dimensions[r].height = _height(texts)
    count_row = FIRST_FIELD_ROW + max(len(left), len(right))
    _field(ws, count_row, 1, POINTS, said, (3, last_col))
    ws.row_dimensions[count_row].height = _height([(said, sum(WIDTHS_V2[2:]))])
    count_row = _joined_row(ws, count_row, view, last_col)
    top = count_row + 2
    for c, name in enumerate(HEADERS, 1):
        _write(ws, top, c, name)
    style_header_row(ws, top, last_col)
    ws.row_dimensions[top].height = 28
    for r, values in enumerate(rows, top + 1):
        for c, value in enumerate(values, 1):
            cell = _write(ws, r, c, value if value != "" else None)
            cell.font = Font(name=ARIAL, size=10)
            cell.border = BOX
            cell.alignment = Alignment(
                horizontal="center" if c == 1 else "left",
                vertical="top",
                wrap_text=True,
            )
        ws.row_dimensions[r].height = _height(
            list(zip(values, WIDTHS_V2, strict=False))
        )
    last = top + len(rows)
    # print: no frozen pane, the column headers on every page, one page wide, landscape A4, page numbers in the footer
    ws.freeze_panes = None
    ws.print_title_rows = f"{top}:{top}"
    ws.print_area = f"A1:{chr(64 + last_col)}{max(last, top)}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_margins = PageMargins(
        left=0.4, right=0.4, top=0.5, bottom=0.6, header=0.3, footer=0.3
    )
    ws.oddFooter.center.text = FOOTER
    ws.oddFooter.center.size = 8
    ws.print_options.horizontalCentered = True
    out = BytesIO()
    wb.save(out)
    data = out.getvalue()
    read_back_v2(data, view, rows, counts)
    return data, counts


def _header_said(values: list[list], top: int) -> dict[str, str]:
    """{label: value} of the header block as built: a label in column A (value in C) or E (value in F)."""
    said: dict[str, str] = {}
    for r in values[:top]:
        for lab_at, val_at in ((0, 2), (4, 5)):
            lab = r[lab_at] if len(r) > lab_at else None
            if isinstance(lab, str) and lab.strip():
                said[lab] = (
                    "" if len(r) <= val_at or r[val_at] is None else str(r[val_at])
                )
    return said


def read_back_v2(data: bytes, view: dict, rows: list[list], counts: dict) -> None:
    """THE COUNTS, READ BACK FROM THE BYTES in the professional layout (completeness is a hard rule): the seven headers and no eighth
    column, the Item Nos 1..N, each row as the view says it, every header field, and the counts line read by
    `aim_review_contractor.parse_issued`: N = the page's points, M = the points the issued rows cover, M + K = N, the reasons add up to
    K, and the rows = the comments + the please-confirm questions = the rows in the sheet. Raises `Incomplete` (counts only)."""
    ws = load_workbook(BytesIO(data))[SHEET]
    values = [list(r) for r in ws.iter_rows(values_only=True)]
    top = next((i for i, r in enumerate(values) if r and r[0] == HEADERS[0]), None)
    if (
        top is None
        or values[top][: len(HEADERS)] != list(HEADERS)
        or ws.max_column != len(HEADERS)
    ):
        raise _refuse(view, "the sheet does not have the seven columns")
    got = [r for r in values[top + 1 :] if any(v is not None for v in r)]
    if [r[0] for r in got] != list(range(1, len(got) + 1)):
        raise _refuse(view, "the rows are not numbered 1 to N in sequence")
    if len(got) != counts["rows"] or len(got) != len(rows):
        raise _refuse(
            view,
            f"the sheet has {len(got)} rows, the review has {counts['rows']} to give out",
        )
    for r, want in zip(got, rows, strict=True):
        if [v if v is not None else "" for v in r] != [safe_cell_text(v) for v in want]:
            raise _refuse(view, f"row {r[0]} is not the review's comment {r[0]}")
    said = _header_said(values, top)
    wanted = [lab for lab, _k in HEADER_FIELDS] + [
        NUMBER,
        REVISION,
        REVIEW_DATE,
        REVIEWED_BY,
        POINTS,
    ]
    if any(lab not in said for lab in wanted):
        raise _refuse(view, "the header does not have every field")
    one = C.parse_issued(said.get(POINTS))
    if one is None:
        raise _refuse(view, "the header does not state the points")
    covered = sum(len(c.get("lines") or [c["n"]]) for _p, c in C._issued(view)[0])
    total = (view.get("counts") or {}).get("points")
    n, in_file, k = one["points"], one["in_file"], one["not_issued"]
    if not (n == total and in_file == covered and in_file + k == n and one["reasons_sum"] == k
            and one["where"] == C.THIS_FILE and one["rows"] == len(got) == one["comments"] + one["confirmations"]
            and (one["comments"], one["confirmations"]) == (counts["comments"], counts["confirmations"])):  # fmt: skip
        raise _refuse(
            view,
            f"the header says {n} points, {in_file} in this file, {k} not issued and {one['rows']} rows; the {len(got)} rows "
            f"cover {covered} of {total}",
        )


# ------------------------------------------------------------------------------------------------ the paper and the download


def paper_meta(conn, paper_id: str) -> dict:
    """The paper's shown name, title, number and revision (blank when not recorded, never a guess), and the template's Submittal No.
    (a recorded number, else the document number with its revision)."""
    from . import document_names

    row = conn.execute(
        "SELECT d.filename, d.display_name, c.document_id AS classified, c.title, c.document_number, c.revision, c.transmittal_number"
        " FROM documents d"
        " LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id = ?",
        (paper_id,),
    ).fetchone()
    if row is None:
        return {}
    number = (row["document_number"] or "").strip()
    revision = re.sub(r"(?i)^rev(ision)?\.?\s*", "", (row["revision"] or "").strip())
    with_rev = f"{number} Rev {revision}" if number and revision else number
    shown = document_names.shown(row)
    return {
        "document_name": with_rev or shown,
        "document_title": (row["title"] or "").strip() or shown,
        "document_number": number,
        "revision": revision,
        "submittal_number": (row["transmittal_number"] or "").strip() or with_rev,
        # the paper's identity was read (a classification row exists): a number or revision it holds none of is "not stated"
        "classified": row["classified"] is not None,
    }


def file_or_refuse(conn, run: dict, view: dict) -> bytes:
    """The client sheet of one finished general run, or a refusal: `Incomplete` when the team file's own counts (page = database =
    rows) or this sheet's counts differ, `InternalOnly` for a paper the COMPANY issued (the one gate of every contractor-facing copy,
    `paper_issuer.contractor_copy_refusal`: it reads the paper's current role and kind)."""
    from . import aim_review_completeness, paper_issuer

    if paper_issuer.contractor_copy_refusal(conn, run["paper_document_id"]):
        raise InternalOnly(internal_only_words())
    _team, rep = aim_review_completeness.checked(conn, run, view)
    if not rep["ok"]:
        raise Incomplete(rep)
    return build(view, paper_meta(conn, run["paper_document_id"]))[0]
