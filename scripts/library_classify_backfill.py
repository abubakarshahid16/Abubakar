"""Classification backfill of the library, one document at a time (`app.library_classify`; owner, 16 Dec 2026).

Code steps first (nothing sent), then ONE reasoning step on the Claude app connected to this computer (MCP, USD 0; never the local
model, never the Claude API). Resumable: every document gets a pass record, so a second run goes on from the next one. Fills only
EMPTY classification fields; never replaces a confirmed or stored value, never deletes, never reads or writes a review record.
When the Claude app is not connected the run stops and says so.

On the live app, use the Administration page's Library health section (the server is the only writer of the live database).
This script is for a practice copy, or a live database through `app.live_guard` (verified backup and restore drill first):

    python scripts/library_classify_backfill.py --db <copy.sqlite> --limit 20
    python scripts/library_classify_backfill.py --db backend/data/rag_intelligence.sqlite --live --limit 20

Prints counts only: never a title, a file name or document text.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", required=True, type=Path)
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--live", action="store_true", help="write a live database, after the backup + restore drill")
    ap.add_argument("--backup-dir", type=Path, default=None)
    args = ap.parse_args(argv)
    target = args.db.resolve()

    from app import db, library_classify, live_guard  # noqa: E402
    from app.config import settings  # noqa: E402

    summary: dict = {}
    if args.live:
        clearance = live_guard.prepare_live_write(target, reason="library classification backfill", backup_dir=args.backup_dir)
        summary["rollback_point"] = clearance.backup_path
    elif live_guard.is_live_shaped(target):
        raise SystemExit("refusing: that is a live database; pass --live, which takes a verified backup and runs a restore drill first")
    settings.db_path = target
    db.reset_connection()
    db.init_db()
    summary.update(library_classify.backfill(args.limit))
    summary["progress"] = library_classify.progress()
    db.reset_connection()
    live_guard.revoke_all()
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
