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
  * HONEST SEVERITY (#2092's six classes, no new one): "Must fix" and "Check a value" are printed ONLY on a point whose value code
    compared (a shown "Pass" or "Fail, compared by code", not a provisional figure). Any other such point is printed in the class an AI
    opinion has ("Recommendation" when it rests on engineering knowledge, else "Clarification question"); a missing value stays
    "Missing information"; the basis is printed beside the class, and an AI opinion says so.
  * SIGNED: built from the signed decisions (an edit's text replaces "We ask"; a rejected comment is left out and counted). Reads only:
    nothing is written, and the kept contractor copy is untouched.
  * A paper the COMPANY issued (`paper_issuer.company_issued`) has no client sheet: its comments are internal (`InternalOnly`).
  * READ BACK: the built bytes are read again and compared with the view: the seven headers and no eighth column, the numbers 1..N,
    each row's cells, and the counts line (N = the page's points, M = the points the rows cover, M + K = N, the reasons add up to K).
    A difference raises `crs_completeness.Incomplete` and the route answers 409 with the sentence (counts and numbers, no text).

No model, no network, no write.
"""

from __future__ import annotations

import re
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font

from . import aim_review_card as K
from . import aim_review_contractor as C
from . import aim_review_to_confirm as TC
from .aim_review_gate import AI_MARK
from .aim_review_sheet import applies_text
from .crs_completeness import CUT_MARK, Incomplete, team_statement
from .crs_export import (
    ARIAL,
    HEADER_FIELDS,
    HEADERS,
    SUBTITLE,
    WIDTHS,
    _write,
    default_company,
    safe_cell_text,
)
from .crs_layout import style_table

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


def honest_point(p: dict) -> tuple[str, str]:
    """(class, basis) of one point as the client sheet prints it: #2092's class, except that "Must fix" and "Check a value" stand only
    where code compared the value; any other such point is an AI opinion's class (advice: "Recommendation", else "Clarification
    question"), and a basis of code that compared nothing is a question."""
    cls, basis = K.point_class(p)
    if cls in CODE_CLASSES and not compared(p):
        cls = K.RECOMMEND if basis == K.BASIS_ADVICE else K.CLARIFY
        basis = K.BASIS_QUESTION if basis == K.BASIS_CODE else basis
    return cls, basis


def honest_class(
    comment: dict, members: list[dict], confirmation: bool = False
) -> tuple[str, str]:
    """(class, basis) of one row: a confirmation is "Please confirm"; a value the paper was said to state but code found on no page is
    "Missing information" (the card's G2 rule); otherwise the most severe of its points' honest classes. Never more severe than the
    page's own class: `rows_of` checks it and refuses the sheet otherwise."""
    first = members[0] if members else comment
    if confirmation or comment.get("severity") == K.CONFIRM:
        return K.CONFIRM, comment.get("basis") or K.basis_of(first)
    if comment.get("ask") == "open" and comment.get("severity") == K.MISSING:
        return K.MISSING, comment.get("basis") or K.BASIS_QUESTION
    found = [honest_point(m) for m in (members or [comment])]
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
    out = []
    issued, _rejected = C._issued(view)
    for number, (part, c) in enumerate(issued, 1):
        cls, basis = honest_class(c, _members(view, c), part == "confirmation")
        if more_severe(
            cls, c.get("severity")
        ):  # honest only ever lowers a class: a higher one is a fault, never given out
            raise _refuse(
                view,
                f"row {number} would be more severe than the review's own comment {c['n']}",
            )
        out.append(
            [
                number,
                paper_name,
                _page(c),
                comment_cell(c, cls, basis),
                by,
                "",
                OPEN if signed else "",
            ]
        )
    return out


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
    """(the seven-column workbook, its counts), read back before it is returned (`read_back` raises `Incomplete`)."""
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


# ------------------------------------------------------------------------------------------------ the paper and the download


def paper_meta(conn, paper_id: str) -> dict:
    """The paper's shown name, title, number and revision (blank when not recorded, never a guess), and the template's Submittal No.
    (a recorded number, else the document number with its revision)."""
    from . import document_names

    row = conn.execute(
        "SELECT d.filename, d.display_name, c.title, c.document_number, c.revision, c.transmittal_number FROM documents d"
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
