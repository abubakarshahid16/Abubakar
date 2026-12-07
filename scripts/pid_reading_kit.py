"""THE LEAD'S SCORING KIT FOR A DRAWING PAGE'S STRUCTURED READING (`backend/app/pid_reading.py`; owner acceptance item 1).

For one page of one document it writes the APP'S structured reading (equipment, valves, instruments, line numbers, connections,
flow summary; each item with page, box, confidence and its text check) to a local file OUTSIDE git, so the lead can set it beside a
direct Claude reading of the same page and score it. It never reads a page with Claude, never scores, and never writes the database:

  * the STORED reading of the document's current file is written when there is one (made in the app by an administrator's
    "read this drawing page now": POST /api/documents/{id}/pages/{n}/pid/read, which reads the picture through the connected
    Claude app);
  * with none stored, code's own part is made IN MEMORY (the text layer's tags and the vector lines; nothing sent, nothing stored)
    and the file says so ("code only, in memory: the picture was not read").

The database is opened READ-ONLY. All PDF work goes through pdf_guard. The output holds client document content: it goes only under
the BUILD folder outside every repository (default ~/project/mirror/proof/order14/BUILD/pid/), never into git, an issue or a PR.

Run (from the repository root):
  .venv/bin/python scripts/pid_reading_kit.py --document <id> --page <n> [--data backend/data] [--out <folder>]
Exit 0 with the file's path; exit 1 when the document or page is not found or the output folder is inside a git repository.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
DEFAULT_OUT = Path.home() / "project" / "mirror" / "proof" / "order14" / "BUILD" / "pid"


def _inside_git(folder: Path) -> bool:
    probe = folder
    while not probe.exists():
        probe = probe.parent
    got = subprocess.run(
        ["git", "-C", str(probe), "rev-parse", "--is-inside-work-tree"],
        capture_output=True,
        text=True,
    )
    return got.returncode == 0 and got.stdout.strip() == "true"


def _connect(data: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{data / 'rag_intelligence.sqlite'}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _in_memory(conn, data: Path, document_id: str, page_no: int) -> dict | None:
    """Code's part of the reading, made in memory (nothing sent, nothing stored); None when the file is not a PDF on disk."""
    from app import pid_reading as R

    row = conn.execute(
        "SELECT stored_path FROM documents WHERE id = ?", (document_id,)
    ).fetchone()
    if row is None or not row[0]:
        return None
    path = Path(row[0]) if Path(row[0]).is_absolute() else data / row[0]
    if not path.exists() or path.suffix.lower() != ".pdf":
        return None
    rect, words, tags, graph = R._page_facts(path, page_no, want_graph=True)
    ocr = conn.execute(
        "SELECT text FROM pages WHERE document_id = ? AND page_no = ?",
        (document_id, page_no),
    ).fetchone()
    reading = R.check(R.combine(R.code_items(tags, graph), None), page_no, tags, words, has_text_layer=bool("".join(words).strip()),
                      ocr_text=str(ocr[0] or "") if ocr else "")  # fmt: skip
    reading["page"], reading["page_box"], reading["label"] = (
        page_no,
        [round(v, 1) for v in rect],
        R.label_of(reading),
    )
    reading["picture"] = (
        "code only, in memory: the picture was not read (ask the app to read the page first)"
    )
    return reading


def main(argv=None) -> int:
    from app import pid_reading as R

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--document", required=True)
    ap.add_argument("--page", type=int, required=True)
    ap.add_argument(
        "--data",
        type=Path,
        default=ROOT / "backend" / "data",
        help="the app's data folder (read-only)",
    )
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args(argv)
    if _inside_git(args.out):
        print(
            "refused: the output folder is inside a git repository (the reading holds client content)",
            file=sys.stderr,
        )
        return 1
    conn = _connect(args.data)
    if (
        conn.execute(
            "SELECT 1 FROM documents WHERE id = ?", (args.document,)
        ).fetchone()
        is None
    ):
        print("not found: no such document", file=sys.stderr)
        return 1
    got = R.stored(conn, args.document, args.page)
    if got and got["reading"]:
        reading, source = (
            got["reading"],
            f"stored ({got['state']}, {got['method']}, {got['model'] or 'no model'}, {got['at']})",
        )
    else:
        try:
            reading = _in_memory(conn, args.data, args.document, args.page)
        except IndexError:
            reading = None
        source = "code only, in memory"
    if reading is None:
        print("not found: the page is not in a PDF on disk", file=sys.stderr)
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    stem = args.out / f"{args.document}-p{args.page}"
    record = {"document_id": args.document, "page": args.page, "written_at": datetime.now(UTC).isoformat(timespec="seconds"),
              "source": source, "counts": R.counts(reading), "reading": reading}  # fmt: skip
    stem.with_suffix(".json").write_text(
        json.dumps(record, indent=1, ensure_ascii=False)
    )
    stem.with_suffix(".txt").write_text(
        f"source: {source}\n{R.as_text(reading, most=10_000)}\n"
    )
    print(f"{stem}.json")
    print("counts:", json.dumps(R.counts(reading)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
