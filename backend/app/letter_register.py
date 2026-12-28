"""THE LETTER REGISTER AS EXCEL (owner, 28 Dec 2026): the contractor's letters and ours, with the column names an office's own log uses, so
that it loads back here (`letter_log`) with the same values. Every text is written as text, never as a formula. Nothing is sent."""

from __future__ import annotations

import re
from datetime import date
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from . import letters
from .crs_export import _write
from .db import connect

HEADINGS = ["SR", "Letter No.", "Date", "Reference", "Subject", "Reply Required", "Due Date", "Action By", "OUT", "IN",
            "Reply Reference No.", "Date", "Stage", "Status", "Contractor Status", "Remarks"]  # fmt: skip
WIDTHS = [6, 30, 13, 30, 60, 10, 13, 14, 26, 26, 30, 13, 34, 16, 18, 40]


def _day(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _status(row: dict[str, Any]) -> str | None:
    """The status in the log's own words: the app's decision where it has one, else what the log said."""
    said, state = row["log_status"], row["state"]
    if row["side"] == letters.OUT:
        return said
    if row["aside"] == "cancelled":
        return "Cancelled"
    if row["on_hold"] or row["aside"] == "hold":  # parked here or in the log's stage: the hold must survive the reload
        return "On Hold"
    if state == letters.ANSWERED:
        return "Closed"
    if state == letters.WRITTEN:
        return "Under sign"
    if state == letters.NOTHING_ASKED:
        return said or "Info"
    return said or ("Closed" if state == letters.CLOSED else "Open")


def _written(number: str, raw: dict[str, str]) -> str:
    """A number as the log wrote it, else with the four digits the log reader needs."""
    return raw.get(letters.key(number)) or re.sub(r"-L-(\d+)", lambda m: f"-L-{int(m[1]):04d}", number)


def _stage(row: dict[str, Any]) -> str | None:
    if row["aside"] in ("cancelled", "duplicate"):
        return "Cancelled" if row["aside"] == "cancelled" else "Duplicate Request"
    return f"{row['step']}. {row['step_name']}" if row["step"] else row["log_stage"]


def _line(n: int, row: dict[str, Any], logged: dict, hidden: set[str]) -> list[Any]:
    # confirmed links, and the replies the log itself names; a refused one is not among the row's replies, a hidden one is never written
    named = {letters.key(n): n for n in logged.get("replies", [])}
    replies = [r for r in row["replies"] if (r["link"] == letters.CONFIRMED or r["letter"] in named) and not r["letter"].startswith("hidden-")]
    wanted = row["reply_needed"]
    return [
        n, row["reference"], _day(row["dated"]), " ".join(a for a in logged.get("answers", []) if letters.key(a) not in hidden), row["subject"],
        None if wanted is None else "Yes" if wanted else "No", _day(row["due"]), row["person"], row["sent_to"], row["came_back"],
        " ".join(_written(r["reference"], named) for r in replies), _day(logged.get("replied_on")), _stage(row), _status(row), row["their_status"], row["note"],
    ]  # fmt: skip


def workbook(rows: list[dict[str, Any]], hidden: list[str]) -> bytes:
    """The rows of `letters.overview` as two sheets: the contractor's letters, then ours and any whose side cannot be told. `hidden`: the
    letters the caller may not open; their numbers are never written, every other number the log names is kept."""
    with connect() as conn:
        log = letters._log_lines(conn)
    book = Workbook()
    book.remove(book.active)
    for title, mine in (("Contractor IN", [r for r in rows if r["side"] == letters.IN]), ("Contractor OUT", [r for r in rows if r["side"] != letters.IN])):
        ws = book.create_sheet(title)
        for col, (name, width) in enumerate(zip(HEADINGS, WIDTHS, strict=True), 1):
            _write(ws, 1, col, name).font = Font(bold=True)
            ws.column_dimensions[ws.cell(row=1, column=col).column_letter].width = width
        for n, row in enumerate(sorted(mine, key=lambda r: letters._parts(r["letter"])), 1):
            for col, value in enumerate(_line(n, row, log.get(row["letter"], {}), set(hidden)), 1):
                cell = _write(ws, n + 1, col, value)
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                if isinstance(value, date):
                    cell.number_format = "DD MMM YYYY"
        ws.freeze_panes = "C2"
        ws.auto_filter.ref = ws.dimensions
    out = BytesIO()
    book.save(out)
    return out.getvalue()
