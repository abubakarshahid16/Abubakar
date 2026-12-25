"""Make `query_records.json` (see backend/app/technical_query_records.py) from a checked list of queries, an Excel file.

    python scripts/query_records_from_list.py LIST.xlsx OUT.json

The first sheet needs the columns "Number", "KJO text in the form", "Reply date on record", "Result" and "Evidence". Only two results are
taken: "answered..." with a reply date, and "maybe answered...". The database is not opened. The output names real queries: it stays on
this computer, never in git.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path


def _source(evidence: object) -> str:
    """Who says so, in words. A file's name is never given: everybody who may see the query reads this."""
    said = str(evidence or "").split(":")[0].strip()
    return "register" if not said or len(said) > 80 or re.search(r"\.\w{3,4}\b|[/\\]", said) else said


def records(rows: list[dict]) -> list[dict]:
    out = []
    for row in rows:
        result, evidence = str(row.get("Result") or "").lower(), _source(row.get("Evidence"))
        day = row.get("Reply date on record")
        day = day.date() if isinstance(day, datetime) else day
        day = day.isoformat() if isinstance(day, date) else str(day)[:10] if day else None
        if result.startswith("answered") and day:
            out.append({"number": row["Number"], "state": "replied", "replied_on": day, "held": "not held" not in result, "source": evidence})
        elif result.startswith("maybe answered"):
            out.append({"number": row["Number"], "state": "company_text", "replied_on": None, "held": True, "source": "the form itself"})
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    import openpyxl

    sheet = openpyxl.load_workbook(argv[0], read_only=True, data_only=True).worksheets[0]
    lines = sheet.iter_rows(values_only=True)
    names = [str(x or "").strip() for x in next(lines)]
    if gone := {"Number", "Result", "Evidence", "Reply date on record"} - set(names):
        print(f"These columns are missing: {', '.join(sorted(gone))}")
        return 1
    found = records([dict(zip(names, line, strict=False)) for line in lines if line and line[0]])
    out = Path(argv[1])
    more = {k: v for k, v in json.loads(out.read_text("utf-8")).items() if k != "records"} if out.exists() else {}  # the list of tests stays
    out.write_text(json.dumps({**more, "records": found}, indent=1, ensure_ascii=False), "utf-8")
    print(f"{len(found)} written: {dict(Counter(x['state'] for x in found))}, {sum(1 for x in found if not x['held'])} replies not held")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
