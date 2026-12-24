"""Write the publisher's own list of its standards (an Excel sheet) into the data folder, for `app/document_issuer_list.py`.

    python scripts/issuer_list.py --xlsx LIST.xlsx --name "the publisher's list of 31 Dec 2024" --out <data folder>

Reads the first sheet by its column names (`document_issuer_list.COLUMNS`) and writes one JSON file there; an older one is replaced in one
step. The database is not opened. A number that stands twice is refused: nobody could say which title is right. Prints counts only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))


def _plain(value) -> str:
    """A cell as text: a date as 2024-12-31; dashes and quotes that were saved in the wrong alphabet put right."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()[:10]
    text = " ".join(str(value or "").split())
    try:
        return text.encode("cp1252").decode("utf-8")
    except UnicodeError:
        return text


def papers(rows) -> list[list[str]]:
    from app.document_issuer_list import COLUMNS, Entry, key

    head = [str(c or "").strip() for c in next(rows)]
    missing = [c for c in COLUMNS if c not in head]
    if missing:
        raise SystemExit(f"refused: the sheet has no column {', '.join(missing)}")
    at = {COLUMNS[c]: head.index(c) for c in COLUMNS}
    out = [
        [_plain(row[at[f]]) for f in Entry._fields] for row in rows if row[at["number"]]
    ]
    seen: set[str] = set()
    twice = {k for p in out if (k := key(p[0])) in seen or seen.add(k)}
    if twice:
        raise SystemExit(f"refused: {len(twice)} numbers stand twice in the sheet")
    return out


def main(argv=None) -> int:
    import openpyxl

    from app.document_issuer_list import FILE

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--xlsx", type=Path, required=True)
    ap.add_argument("--name", required=True, help="how the register names the list")
    ap.add_argument("--out", type=Path, required=True, help="the data folder")
    args = ap.parse_args(argv)
    if not args.out.is_dir():
        raise SystemExit("refused: the data folder is not there")
    book = openpyxl.load_workbook(args.xlsx, read_only=True, data_only=True)
    found = papers(book.worksheets[0].iter_rows(values_only=True))
    part = args.out / f"{FILE}.part"
    part.write_text(
        json.dumps({"name": args.name, "papers": found}, ensure_ascii=False),
        encoding="utf-8",
    )
    os.replace(part, args.out / FILE)
    print(
        f"{len(found)} papers written, {sum(not p[1] for p in found)} of them without a title"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
