"""Name the contract parts of a library from what their first pages print (owner's corrective action 4, 2 Dec 2026).

    python scripts/contract_part_names.py --db <COPY.sqlite> --dry-run [--ids ID ...]
    python scripts/contract_part_names.py --db <COPY.sqlite> --apply --ids ID [ID ...]
    python scripts/contract_part_names.py --db <live.sqlite> --apply --ids ID ... --live

--dry-run writes nothing: it lists each document's current name, the proposed name and the page and words it came from.
--apply renames only the listed ids that the dry-run marks "will rename", through `document_names.rename` (history: old name
kept, "the name finder", when). A name an engineer set by hand is never overwritten; file names and ids never change.
A live database goes through `app.live_guard` (verified backup and restore drill first) and needs --live.
Prints ids, names and the quoted heading lines only (the lines are the evidence; do not paste output outside the Mac).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))


def _asker(args, queue_root):
    """The AI-title asker when --ai-titles was given; stops with the reason when the switches are off."""
    if not args.ai_titles:
        return None
    from app import contract_part_names

    asker = contract_part_names.ai_asker(root=queue_root)
    if asker is None:
        raise SystemExit("--ai-titles: switched off (set CONTRACT_PART_NAMES_AI_ENABLED and AIM_MCP_HOST_ENABLED for this run)")
    return asker


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", required=True, type=Path)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    ap.add_argument("--ids", nargs="+", default=None, help="document ids (default for --dry-run: every split part and contract)")
    ap.add_argument("--approve-review-ids", nargs="+", default=[],
                    help="ids of rows the dry-run marked \"for review\" that you checked and accept (a normal --ids run never applies them)")
    ap.add_argument("--ai-titles", action="store_true",
                    help="for a part no code source could name, ask the connected Claude app for a title (a proposal for review; needs "
                         "CONTRACT_PART_NAMES_AI_ENABLED and AIM_MCP_HOST_ENABLED; opens the copy through the app's own gate)")
    ap.add_argument("--mcp-data-dir", type=Path, default=None,
                    help="the data folder whose mcp_host the connected app watches (default: this checkout's own data folder)")
    ap.add_argument("--live", action="store_true", help="write a live database, after a verified backup and restore drill")
    ap.add_argument("--backup-dir", type=Path, default=None)
    args = ap.parse_args(argv)
    if args.apply and not args.ids:
        raise SystemExit("--apply needs --ids (apply only what the dry-run listed and you checked)")
    if set(args.approve_review_ids) - set(args.ids or []):
        raise SystemExit("--approve-review-ids must also be listed in --ids")
    target = args.db.resolve()

    from app import contract_part_names

    summary: dict = {"database": str(target)}
    queue_root = None
    if args.ai_titles:
        from app import claude_host

        queue_root = claude_host.queue_dir(args.mcp_data_dir)  # where the connected app listens (this checkout's data folder by default)
    if args.apply:
        from app import db, live_guard
        from app.config import settings

        if args.live:
            clearance = live_guard.prepare_live_write(target, reason="contract part names (display names only)",
                                                      backup_dir=args.backup_dir)
            summary["rollback_point"] = clearance.backup_path
        elif live_guard.is_live_shaped(target):
            raise SystemExit("refusing: that is a live database; pass --live, which takes a verified backup first")
        settings.db_path = target
        settings.data_dir = target.parent
        db.reset_connection()
        db.init_db()  # additive: a copy made before a table existed still opens (apply only, after the guard)
        conn = db.connect()
        rows = contract_part_names.apply(conn, args.ids, args.approve_review_ids, ai=_asker(args, queue_root))
    else:
        # the dry-run opens the file READ-ONLY: no schema step, no WAL write, nothing the guard would have to clear
        import sqlite3

        from app.config import settings

        settings.data_dir = args.db.resolve().parent  # stored paths are relative to the data folder (in memory only, nothing written)

        if args.ai_titles:
            # the send gate reads the library through the app's own connection, so this one mode opens the COPY that way (never a live
            # database: `db.connect` refuses it); it may write the copy's own WAL, nothing else
            from app import db

            settings.db_path = target
            db.reset_connection()
            conn = db.connect()
            conn.execute("PRAGMA query_only = 1")
            try:
                rows = contract_part_names.propose(conn, args.ids, ai=_asker(args, queue_root))
            finally:
                db.reset_connection()
        else:
            conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only = 1")
            try:
                rows = contract_part_names.propose(conn, args.ids)
            finally:
                conn.close()
    summary["mode"] = "apply" if args.apply else "dry-run"
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    summary["counts"] = counts
    summary["rows"] = rows
    if args.apply:
        db.reset_connection()
        if args.live:
            live_guard.revoke_all()
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
