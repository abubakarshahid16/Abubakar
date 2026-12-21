"""The standing REVIEW AUDIT of one finished general review (owner, 16 Dec 2026). READ ONLY.

    python scripts/review_audit.py <run id> [--xlsx <downloaded team or client CRS>] [--db <database file>] [--out <folder>]

Part 1, what code decides (`app.aim_review_audit`): every check PASS / FAIL / WARN / CANNOT CHECK / INFO with its evidence ids, printed
as one line per check and written as `audit.json`. Exit 0 when nothing failed, 1 when a check failed, 2 when the run is not found
or has not ended.

Part 2, what only a reader can judge: `assessor-pack.json` (every point with its page, class, rule book, quote and comment; every
issued row; the text of each page a point cites) for an independent AI assessor, with the brief in docs/review-audit.md.
THE PACK HOLDS DOCUMENT TEXT: the folder defaults to backend/data/review_audit/<run> (git-ignored); never commit it, never paste it
into GitHub, a log or an outside report.

READ ONLY BY CONSTRUCTION: the database is opened as `file:<path>?mode=ro` with `PRAGMA query_only`, so SQLite itself refuses any
write; the live database may be read this way while the server runs (never copy a running database: a copy crashed live once)."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

#: Written at the top of both files: they carry names the paper cites and, in the pack, its words.
LOCAL_ONLY = "LOCAL ONLY: this file holds names and words from a client paper. Never put it in GitHub, an issue, a PR or any outside report."

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))


def open_read_only(db, path: Path):
    """The database as `file:...?mode=ro` with `PRAGMA query_only`, made this thread's connection (`db.connect()` returns it), so
    every reader of the app uses it and no write can happen. The app's live-write guard is for writers; this opens none."""
    import sqlite3

    if not path.is_file():
        raise SystemExit(f"no database file at {path}")
    uri = f"{path.resolve().as_uri()}?mode=ro"  # read only: SQLite refuses every write on this connection
    conn = sqlite3.connect(  # mode=ro
        uri,
        uri=True,
        timeout=30.0,
        factory=db.SchemaRetryConnection,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    db._local.conn = conn
    return conn


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_id")
    ap.add_argument(
        "--xlsx",
        help="a downloaded CRS file of this run (team file or the client's seven-column sheet)",
    )
    ap.add_argument(
        "--db",
        help="the database file, opened read-only (default: the app's own setting)",
    )
    ap.add_argument(
        "--out",
        help="the folder for audit.json and assessor-pack.json (default: a new private temporary folder, never inside backend/data)",
    )
    args = ap.parse_args(argv)
    from app.config import settings

    if args.db:
        db_path = Path(args.db).resolve()
        settings.data_dir, settings.db_path = db_path.parent, db_path
    settings.startup_warmup = False
    from app import access, aim_review_audit, aim_review_store, aim_review_view, db

    conn = open_read_only(db, Path(settings.db_path))
    scope = access.unrestricted_scope()
    run = aim_review_store.run(conn, args.run_id)
    if run is None or not aim_review_store.is_general(conn, args.run_id):
        print(f"no general review run {args.run_id}")
        return 2
    xlsx = Path(args.xlsx).read_bytes() if args.xlsx else None
    try:
        got = aim_review_audit.audit(conn, run, scope, xlsx)
        pack = aim_review_audit.assessor_pack(conn, run, scope)
    except aim_review_view.NotFinished as exc:
        print(f"run {args.run_id}: not ended ({exc})")
        return 2
    # never beside the live database: the files hold names and words from the paper (local only)
    out = (
        Path(args.out)
        if args.out
        else Path(tempfile.mkdtemp(prefix=f"review_audit_{args.run_id[:8]}_"))
    )
    out.mkdir(parents=True, exist_ok=True)
    got = {"local_only": LOCAL_ONLY, **got}
    pack = {"local_only": LOCAL_ONLY, **pack} if isinstance(pack, dict) else pack
    (out / "audit.json").write_text(
        json.dumps(got, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (out / "assessor-pack.json").write_text(
        json.dumps(pack, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"run {args.run_id}  kind {got.get('kind')}  status {got.get('status')}")
    for c in got[
        "checks"
    ]:  # check names, statuses and counts only: no document text on the screen
        ev = c["evidence"]
        ids = ", ".join(
            f"{k} {v if not isinstance(v, list) else len(v)}"
            for k, v in ev.items()
            if v not in (None, [], {}, 0)
        )
        print(
            f"{c['status']:<12} {c['group']:<9} {c['name']}"
            + (f"  [{ids}]" if ids else "")
        )
    print(got["summary"])
    print(
        f"written: {out / 'audit.json'} and {out / 'assessor-pack.json'} (both hold names and words from the paper: local only)"
    )
    return 1 if got["counts"]["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
