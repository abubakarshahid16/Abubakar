"""THE LETTER LOG A PERSON KEEPS IN EXCEL, read into rows. Pure reading: no database, nothing sent, the file is not kept.

Sheets and columns are found by their headings, not by their place: a sheet with a "Letter No." and a "Status" heading is a log sheet. Only
rows whose number is a project letter's number (`letter_reader.numbers`) are taken; what is left out is counted, never dropped in silence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO
from typing import Any

from openpyxl import load_workbook

from . import letter_reader, upload

MAX_BYTES = 20_000_000
#: The headings of one column, as logs write them; the first heading that fits wins.
_HEADINGS = {
    "number": r"letter\s*no",
    "dated": r"(?:letter\s*)?date$",
    "issued": r"issued\s*date",
    "answers": r"reference$",
    "subject": r"subject",
    "wanted": r"(?:reply|response)\s*required",
    "due": r"due\s*date",
    "by_whom": r"(?:action|initiated)\s*by",
    "reply": r"reply\s*reference",
    "status": r"status$",
    # where the office has it (steps 1 to 7, cancelled, on hold), how the contractor's side shows it, and which departments it went to
    "stage": r"(?:letter\s*)?stage$",
    "their_status": r"(?:tr|contractor)\s*status$",
    "sent_to": r"out$",
    "came_back": r"in$",
}
_WANTED = {"yes": True, "y": True, "no": False, "n": False}
_HEAD_ROWS = 6


@dataclass(frozen=True)
class LogRow:
    reference: str
    dated: date | None
    subject: str | None
    reply_wanted: bool | None
    due: date | None
    by_whom: str | None
    answers: tuple[str, ...]  # the letters its "Reference" names
    replies: tuple[str, ...]  # the letters its "Reply Reference No." names
    replied_on: date | None
    status: str | None
    stage: str | None = None
    their_status: str | None = None
    sent_to: str | None = None
    came_back: str | None = None


def _words(value: Any) -> str:
    return " ".join(str(value if value is not None else "").split())


def _day(value: Any) -> date | None:
    """A date cell, or a date written with its month's name. An empty formula shows as January 1900: no date."""
    day = (
        value.date()
        if isinstance(value, datetime)
        else value
        if isinstance(value, date)
        else letter_reader.day(_words(value))
    )
    return day if day and day.year >= 2000 else None


def _cell(value: Any) -> str | None:
    """A free cell as the person sees it: a date without a clock time."""
    day = _day(value) if isinstance(value, date) else None
    return day.strftime("%d %b %Y") if day else _words(value) or None


def _columns(row: tuple) -> dict[str, int] | None:
    found: dict[str, int] = {}
    for at, cell in enumerate(row):
        text = _words(cell).lower().rstrip(".:")
        if not text:
            continue
        if (
            re.match(r"date$", text) and "reply" in found
        ):  # the second "Date" stands behind the reply's number
            found.setdefault("replied_on", at)
            continue
        for name, pattern in _HEADINGS.items():
            if name not in found and re.match(pattern, text):
                found[name] = at
                break
    return found if {"number", "status"} <= set(found) else None


def _row(cells: tuple, at: dict[str, int]) -> LogRow | None:
    def cell(name: str) -> Any:
        place = at.get(name)
        return cells[place] if place is not None and place < len(cells) else None

    own = letter_reader.numbers(_words(cell("number")))
    if not own:
        return None
    return LogRow(
        reference=own[0],
        dated=_day(cell("dated")) or _day(cell("issued")),
        subject=_words(cell("subject")) or None,
        reply_wanted=_WANTED.get(_words(cell("wanted")).lower().rstrip(".")),
        due=_day(cell("due")),
        by_whom=_words(cell("by_whom")) or None,
        answers=tuple(
            n for n in letter_reader.numbers(str(cell("answers") or "")) if n != own[0]
        ),
        replies=tuple(
            n for n in letter_reader.numbers(str(cell("reply") or "")) if n != own[0]
        ),
        replied_on=_day(cell("replied_on")),
        status=_words(cell("status")) or None,
        stage=_words(cell("stage")) or None,
        their_status=_words(cell("their_status")) or None,
        sent_to=_cell(cell("sent_to")),
        came_back=_cell(cell("came_back")),
    )


def read(data: bytes) -> tuple[list[LogRow], int]:
    """(the letters' rows, how many numbered rows were left out). Raises ValueError with a plain reason."""
    if len(data) > MAX_BYTES:
        raise ValueError("this Excel file is too large for a letter log")
    try:
        upload.validate_xlsx(BytesIO(data))
        book = load_workbook(BytesIO(data), read_only=True, data_only=True)
    except (
        Exception
    ) as exc:  # damaged, not a workbook, or refused by the upload's own safety check
        raise ValueError("this file could not be opened as an Excel workbook") from exc
    rows: list[LogRow] = []
    left_out, logs = 0, 0
    try:
        for sheet in book.worksheets:
            at = None
            for n, cells in enumerate(sheet.iter_rows(values_only=True)):
                if at is None:
                    at = _columns(cells)
                    if at is None and n >= _HEAD_ROWS:
                        break
                    logs += at is not None
                    continue
                if not _words(
                    cells[at["number"]] if at["number"] < len(cells) else None
                ):
                    continue
                row = _row(cells, at)
                # a log is often numbered ahead: a number with nothing beside it is no letter yet
                if row and not (row.dated or row.subject or row.status or row.stage or row.replies):
                    continue
                if row:
                    rows.append(row)
                else:
                    left_out += 1
    finally:
        book.close()
    if not logs:
        raise ValueError('no sheet with a "Letter No." and a "Status" column was found')
    if not rows:
        raise ValueError("no project letter number was found in this log")
    return rows, left_out
