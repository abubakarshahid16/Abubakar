"""Set aside the second file of a paper that the library holds twice, or take it back (`app/document_copies.py`). Nothing is deleted.

    python scripts/set_copies_aside.py --db <COPY.sqlite> --pairs pairs.json --dry-run
    python scripts/set_copies_aside.py --db <COPY.sqlite> --pairs pairs.json --apply
    python scripts/set_copies_aside.py --db <live.sqlite> --pairs pairs.json --apply --live
    python scripts/set_copies_aside.py --db <COPY.sqlite> --pairs pairs.json --take-back

pairs.json: [{"copy": id, "keep": id, "difference": "the words that differ, empty when none"}, ...]. The list is a person's decision:
the script looks for no copies itself. --dry-run opens the file read-only and says what would happen to each pair. A live database goes
through `app.live_guard` (verified backup and restore drill first) and needs --live. Prints ids and reasons only.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))

BY = (None, "set_copies_aside.py")


def _open_for_writing(target: Path, live: bool, backup_dir: Path | None, summary: dict):
    from app import db, live_guard
    from app.config import settings

    if live:
        summary["rollback_point"] = live_guard.prepare_live_write(
            target,
            reason="set aside the second file of papers held twice",
            backup_dir=backup_dir,
        ).backup_path
    elif live_guard.is_live_shaped(target):
        raise SystemExit(
            "refusing: that is a live database; pass --live, which takes a verified backup first"
        )
    settings.db_path, settings.data_dir = target, target.parent
    db.reset_connection()
    db.init_db()
    return db.connect()


def _one(conn, pair: dict, mode: str) -> str:
    from app import document_copies as copies

    copy, keep = pair["copy"], pair["keep"]
    if mode == "take_back":
        return (
            "in use again"
            if copies.take_back(conn, copy, actor=BY)
            else "was not set aside"
        )
    why = copies.refusal(conn, copy, keep)
    if why:
        return f"refused: {why}"
    if mode == "dry_run":
        return "would be set aside"
    return (
        "set aside"
        if copies.set_aside(conn, copy, keep, difference=pair["difference"], actor=BY)
        else "was set aside already"
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", required=True, type=Path)
    ap.add_argument("--pairs", required=True, type=Path)
    how = ap.add_mutually_exclusive_group(required=True)
    for flag in ("--dry-run", "--apply", "--take-back"):
        how.add_argument(
            flag,
            action="store_const",
            const=flag.strip("-").replace("-", "_"),
            dest="mode",
        )
    ap.add_argument(
        "--live",
        action="store_true",
        help="write a live database, after a verified backup and restore drill",
    )
    ap.add_argument("--backup-dir", type=Path, default=None)
    args = ap.parse_args(argv)
    pairs, target = json.loads(args.pairs.read_text()), args.db.resolve()
    summary: dict = {"database": str(target), "mode": args.mode}
    if args.mode == "dry_run":
        conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
    else:
        conn = _open_for_writing(target, args.live, args.backup_dir, summary)
    summary["rows"] = [
        {"copy": p["copy"], "keep": p["keep"], "result": _one(conn, p, args.mode)}
        for p in pairs
    ]
    if args.mode == "dry_run":
        conn.close()
    elif args.live:
        from app import db, live_guard

        db.reset_connection()
        live_guard.revoke_all()
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
