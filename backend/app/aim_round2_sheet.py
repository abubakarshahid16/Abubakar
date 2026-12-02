"""CRS Round 2 on the page, in the file and in the completeness check (`aim_round2`, `aim_round2_store`).

  * `attach`: the page's `round2` (each earlier comment with its status, page and quote in this revision, and the points of THIS
    review that repeat it, matched by code: same field and the same rule or clause named on both; a field match with no
    rule named on both is only a POSSIBLE repeat, counted apart), the counts sentence and
    how many of this review's comments repeat an earlier one. A viewer who may not open the earlier paper sees the rows counted and
    their statuses, never their words; a rule book the viewer may not open is not named (rule 5).
  * `add`: the sheet "Round 2" (every row carries the mark) and, on the first sheet, "N earlier comments: x closed, y still open,
    z not checked".
  * `extend_report`: completeness for that sheet too: the page's rows = the stored rows = the rows on "Round 2", the first sheet
    states the counts, the sheet and each row carry the mark. A difference refuses the file like any other.
A run that is no Round 2 has none of this: its page, file and check are unchanged.
"""

from __future__ import annotations

from . import aim_review, aim_review_gate
from . import aim_round2_store as S

SHEET = "Round 2"
HIDDEN_EARLIER = "an earlier revision you may not open"
HIDDEN_BOOK = "a rule book you may not open"
HEADERS = (
    "No.", "Earlier comment No.", "Field", "Earlier comment", "Earlier page", "Earlier status", "Rule", "New status",
    "Page in this revision", "Quote in this revision", "Why", "Compared by code", "Repeated in this review (All points No.)",
    "Possible repeat: same field, no rule named (All points No.)", "Status",
)  # fmt: skip
WIDTHS = {"No.": 6, "Earlier comment No.": 10, "Field": 26, "Earlier comment": 60, "Earlier page": 8, "Earlier status": 28,
          "Rule": 22, "New status": 26, "Page in this revision": 10, "Quote in this revision": 45, "Why": 40,
          "Compared by code": 30, "Repeated in this review (All points No.)": 16,
          "Possible repeat: same field, no rule named (All points No.)": 18, "Status": 14}  # fmt: skip


def counts_sentence(n: int, closed: int, still_open: int, not_checked: int) -> str:
    """The first sheet's Round 2 line (one home: the file writes it, the check looks for it)."""
    return f"{n} earlier comments: {closed} closed, {still_open} still open, {not_checked} not checked"


def _fold(text) -> str:
    return " ".join(str(text or "").casefold().split())


def _repeats(row: dict, points: list[dict]) -> tuple[list[int], list[int]]:
    """(repeats, possible repeats) among the SENT points of this review, by code. A REPEAT: one of the earlier comment's fields,
    no disagreeing rule or clause, and at least one of them named the same on both. A POSSIBLE repeat: the same field, nothing
    disagreeing, but no rule or clause named on both sides (a field alone may be another point), counted apart."""
    fields = {_fold(f) for f in str(row.get("field") or "").split(";") if _fold(f)}
    sure, maybe = [], []
    for p in points:
        if not aim_review.sendable(p) or _fold(p.get("field")) not in fields:
            continue
        keys = [k for k in ("standard", "clause") if row.get(k) and p.get(k)]
        if any(_fold(row.get(k)) != _fold(p.get(k)) for k in keys):
            continue
        (sure if keys else maybe).append(p["n"])
    return sure, maybe


def _held(conn, doc_id: str) -> bool:
    return (
        conn.execute("SELECT 1 FROM documents WHERE id = ?", (doc_id,)).fetchone()
        is not None
    )


def _row_view(conn, r: dict, points: list[dict], scope, earlier_ok: bool) -> dict:
    sure, maybe = _repeats(r, points)
    book_hidden = scope is not None and any(
        not scope.may_read(b) or not _held(conn, b) for b in r.get("books") or []
    )
    rule = " ".join(
        x for x in (r.get("standard"), r.get("clause") and f"clause {r['clause']}") if x
    )
    comment = "\n".join(x for x in (r.get("title"), r.get("comment")) if x)
    if book_hidden and r.get("standard"):
        comment, rule = comment.replace(str(r["standard"]), HIDDEN_BOOK), HIDDEN_BOOK
    out = {
        "n": r["n"], "earlier_n": r.get("earlier_n"), "field": r.get("field") or "", "earlier_comment": comment,
        "earlier_page": r.get("earlier_page"), "earlier_status": r.get("earlier_status") or "", "rule": rule,
        "status": r["status"], "status_words": S.WORDS.get(r["status"], S.WORDS[S.NOT_CHECKED]), "page": r.get("page"),
        "quote": r.get("quote") or "", "reason": r.get("reason") or (S.NOT_RECORDED if r["status"] == S.PENDING else ""),
        "compared": r.get("compared") or "", "repeated_by": sure, "possible_repeats": maybe,
    }  # fmt: skip
    if (
        not earlier_ok
    ):  # the earlier paper's words are its content too: counted, never shown (rule 5)
        out |= {
            "field": HIDDEN_EARLIER,
            "earlier_comment": HIDDEN_EARLIER,
            "rule": "",
            "reason": "",
            "earlier_status": "",
        }
    return out


def attach(conn, run: dict, view: dict, scope=None) -> dict:
    """`view` with its `round2` when the run is a Round 2; the view unchanged otherwise."""
    rec = S.run_record(conn, run["run_id"])
    if rec is None:
        return view
    earlier_ok = scope is None or (
        scope.may_read(rec["earlier_document_id"])
        and _held(conn, rec["earlier_document_id"])
    )
    rows = [
        _row_view(conn, r, view["points"], scope, earlier_ok)
        for r in S.rows(conn, run["run_id"])
    ]
    closed = sum(1 for r in rows if r["status"] in S.CLOSED)
    still_open = sum(1 for r in rows if r["status"] in S.OPEN)
    repeated = {n for r in rows for n in r["repeated_by"]}
    possible = {n for r in rows for n in r["possible_repeats"]} - repeated
    lines = [set(c.get("lines") or [c["n"]]) for c in view["comments"]]
    repeats = sum(1 for ls in lines if repeated & ls)
    maybe = sum(1 for ls in lines if possible & ls and not repeated & ls)
    view["round2"] = {
        "earlier": {"document_id": rec["earlier_document_id"] if earlier_ok else None, "revision": rec.get("earlier_revision"),
                    "how": rec.get("how"), "signed": bool(rec.get("signed"))},
        "rows": rows,
        "counts": {"comments": len(rows), "closed": closed, "open": still_open, "not_checked": len(rows) - closed - still_open,
                   "removed": int(rec.get("removed") or 0), "repeats": repeats,
                   "possible_repeats": maybe, "new": len(view["comments"]) - repeats - maybe,
                   "boundary": "the earlier revision's comments, this review"},
        "sentence": counts_sentence(len(rows), closed, still_open, len(rows) - closed - still_open),
        "source": "the earlier revision's " + ("signed review" if rec.get("signed") else "latest finished review")
        + (f"; {rec['removed']} comment(s) an engineer removed from it are not carried" if rec.get("removed") else ""),
        "repeats_sentence": f"Of this review's {len(view['comments'])} comments, {repeats} repeat an earlier comment, {maybe} "
        f"possibly repeat one (same field, no rule named; to be checked), both marked on the sheet {SHEET}, and "
        f"{len(view['comments']) - repeats - maybe} are new.",
    }  # fmt: skip
    return view


# ------------------------------------------------------------------ the file


def _cells(model: dict, r: dict) -> list:
    return [r["n"], r.get("earlier_n"), r["field"], r["earlier_comment"], r.get("earlier_page"), r["earlier_status"] or None,
            r["rule"] or None, r["status_words"], r.get("page"), r["quote"] or None, r["reason"] or None, r["compared"] or None,
            ", ".join(map(str, r["repeated_by"])) or None, ", ".join(map(str, r["possible_repeats"])) or None, model["mark"]]  # fmt: skip


def add(wb, model: dict) -> None:
    """The sheet "Round 2" before "All points", and the counts on the first sheet. Nothing for a run that is no Round 2."""
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    from .aim_review_sheet import (
        ALL_POINTS,
        EXCEL_CELL_LIMIT,
        HEADER_ROW,
        SUMMARY,
        _head,
        _put,
        cut,
    )

    r2 = model.get("round2")
    if not r2:
        return
    at = (
        wb.sheetnames.index(ALL_POINTS)
        if ALL_POINTS in wb.sheetnames
        else len(wb.sheetnames)
    )
    ws = wb.create_sheet(SHEET, at)
    _head(ws, f"Round 2: {r2['sentence']}")
    _put(
        ws,
        3,
        1,
        f"{r2['source']}. Every status is the AI's, to be checked by an engineer, unless it says compared by code.",
    )
    for c, h in enumerate(HEADERS, 1):
        _put(ws, HEADER_ROW, c, h).font = Font(bold=True)
        ws.column_dimensions[get_column_letter(c)].width = WIDTHS.get(h, 14)
    for i, r in enumerate(r2["rows"], HEADER_ROW + 1):
        for c, v in enumerate(_cells(model, r), 1):
            value = cut(v, EXCEL_CELL_LIMIT)[0] if isinstance(v, str) else v
            _put(ws, i, c, value).alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = ws.cell(row=HEADER_ROW + 1, column=1)
    if SUMMARY in wb.sheetnames:
        first = wb[SUMMARY]
        row = first.max_row + 2
        _put(first, row, 1, "Round 2").font = Font(bold=True)
        _put(first, row, 2, f"{r2['sentence']} ({r2['counts']['boundary']}).")
        _put(first, row + 1, 2, f"{r2['source']}.")
        _put(first, row + 2, 2, r2["repeats_sentence"])


def _table(wb) -> list[list]:
    if SHEET not in wb.sheetnames:
        return []
    values = [list(r) for r in wb[SHEET].iter_rows(values_only=True)]
    start = next((i for i, r in enumerate(values) if r and r[0] == HEADERS[0]), None)
    if start is None:
        return []
    return [r for r in values[start + 1 :] if any(c is not None for c in r)]


def extend_report(rep: dict, wb, view: dict, conn) -> None:
    """COMPLETENESS for the sheet Round 2: page = database = rows of the built file, the counts on the first sheet, the mark on
    the sheet and every row, every text whole. A difference is added to `rep["problems"]` (the file is then refused). Nothing
    for a run with no Round 2 row anywhere."""
    from .crs_completeness import CUT_MARK

    r2, rec = view.get("round2") or {}, S.run_record(conn, rep["run_id"])
    page, database, file_rows = (
        len(r2.get("rows") or []),
        S.count(conn, rep["run_id"]),
        _table(wb),
    )
    if not r2 and not database and rec is None and SHEET not in wb.sheetnames:
        return
    recorded = (
        int(rec["comments"]) if rec else None
    )  # the earlier comments recorded at the start: a lost row is seen
    rep["round2"] = {
        "page": page,
        "database": database,
        "file_rows": len(file_rows),
        "recorded": recorded,
    }
    problems = rep["problems"]
    if not page == database == len(file_rows) == recorded:
        problems.append(f"the sheet {SHEET} has {len(file_rows)} rows, the page has {page} earlier comments, the database holds "
                        f"{database}, the start recorded {recorded}")  # fmt: skip
    if (
        SHEET in wb.sheetnames
        and wb[SHEET].cell(row=1, column=1).value != aim_review_gate.AI_MARK
    ):
        problems.append(f"the sheet {SHEET} does not carry the mark")
    if any(r[-1] != aim_review_gate.AI_MARK for r in file_rows):
        problems.append(f"a row of the sheet {SHEET} does not carry the mark")
    if any(isinstance(c, str) and c.endswith(CUT_MARK) for r in file_rows for c in r):
        problems.append(f"a text is cut on the sheet {SHEET}")
    first = wb[wb.sheetnames[0]] if wb.sheetnames else None
    cells = (
        [
            str(c)
            for row in first.iter_rows(values_only=True)
            for c in row
            if c is not None
        ]
        if first is not None
        else []
    )
    if r2 and not any(r2["sentence"] in c for c in cells):
        problems.append(f"the first sheet does not state the {SHEET} counts")
