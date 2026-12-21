"""A comment sheet as the app shows it on screen ("Open" beside each download; owner, 17 Dec 2026).

ONE ROW LIST. The viewer never builds its own copy of a sheet. The route builds the file through the SAME function as the download
(same access check, same completeness check and 409, same team / contractor rules), and this module reads the rows back from those
very bytes. So the screen shows exactly what the file holds: nothing the download would refuse, and no row the file does not have.
The completeness check reads its rows back from the built bytes the same way (`aim_review_completeness.checked`).

Each sheet becomes: its name, the lines above its table (`lines`), the table's header (`headers`), its rows (`rows`) and the columns
the file hides when it opens (`hidden`). A sheet with no table (the Summary) has only `lines`. Fully empty rows are left out, as a
reader of the file would skip them; trailing empty cells of a line are dropped. `statement` is the first sheet's count sentence
("N points reviewed, N in this file"), shown on top. Nothing here logs a cell.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time
from io import BytesIO

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import range_boundaries

#: The count sentence every CRS file states on its first sheet (`crs_completeness.team_statement`, `contractor_statement`, the issued
#: statement): "N points reviewed, ...".
_STATEMENT = re.compile(r"\b\d[\d,]* points? reviewed\b")


def _cell(value):
    """A cell as JSON: numbers and booleans kept, dates as ISO text, everything else as text, empty as None."""
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    return str(value)


def _trim(row: list) -> list:
    out = list(row)
    while out and out[-1] in (None, ""):
        out.pop()
    return out


def _header_row(ws) -> int | None:
    """The table's header row (1-based) as the file marks it: its filter, else the rows printed on every page, else the frozen pane."""
    ref = ws.auto_filter.ref if ws.auto_filter is not None else None
    if ref:
        return range_boundaries(ref)[1]
    titles = ws.print_title_rows
    if titles:
        m = re.match(r"\$?(\d+):", str(titles))
        if m:
            return int(m.group(1))
    pane = ws.freeze_panes
    if pane:
        row = range_boundaries(f"{pane}:{pane}")[1]
        if row > 1:
            return row - 1
    return None


def sheet_rows(ws) -> dict:
    """One sheet as {name, lines, headers, rows, hidden} (see the module's note)."""
    head = _header_row(ws)
    values = [[_cell(v) for v in r] for r in ws.iter_rows(values_only=True)]
    if head is None or head > len(values):
        lines = [_trim(r) for r in values]
        return {
            "name": ws.title,
            "lines": [r for r in lines if r],
            "headers": [],
            "rows": [],
            "hidden": [],
        }
    headers = _trim(values[head - 1])
    width = len(headers)
    lines = [r for r in (_trim(r) for r in values[: head - 1]) if r]
    rows = []
    for r in values[head:]:
        if not any(c not in (None, "") for c in r):
            continue
        rows.append((list(r) + [None] * width)[: max(width, len(_trim(r)))])
    hidden = [
        i for i in range(width) if ws.column_dimensions[get_column_letter(i + 1)].hidden
    ]
    return {
        "name": ws.title,
        "lines": lines,
        "headers": headers,
        "rows": rows,
        "hidden": hidden,
    }


def statement_of(sheets: list[dict]) -> str | None:
    """The first sheet's count sentence, or None when the file states none."""
    for sheet in sheets[:1]:
        for row in [*sheet["lines"], *sheet["rows"]]:
            for cell in row:
                if isinstance(cell, str) and _STATEMENT.search(cell):
                    return cell
    return None


def view_of(data: bytes, filename: str, copy: str) -> dict:
    """The file's bytes as the viewer's JSON: {filename, copy, statement, sheets}."""
    wb = load_workbook(BytesIO(data))
    sheets = [sheet_rows(ws) for ws in wb.worksheets]
    return {
        "filename": filename,
        "copy": copy,
        "statement": statement_of(sheets),
        "sheets": sheets,
    }
