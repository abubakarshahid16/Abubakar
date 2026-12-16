"""The standing REVIEW AUDIT of one finished general review (owner, 16 Dec 2026). READ ONLY.

    python scripts/review_audit.py <run id> [--xlsx <downloaded team or client CRS>] [--db <COPY of the database>] [--out <folder>]

Part 1, what code decides (`app.aim_review_audit`): every check PASS / FAIL / WARN / CANNOT CHECK / INFO with its evidence ids, printed
as one line per check and written as `audit.json`. Exit 0 when nothing failed, 1 when a check failed, 2 when the run is not found
or has not ended.

Part 2, what only a reader can judge: `assessor-pack.json` (every point with its page, class, rule book, quote and comment; every
issued row; the text of each page a point cites) for an independent AI assessor, with the brief in docs/review-audit.md.
THE PACK HOLDS DOCUMENT TEXT: the folder defaults to backend/data/review_audit/<run> (git-ignored); never commit it, never paste it
into GitHub, a log or an outside report.

The connection is set to query only (`PRAGMA query_only`): this process cannot write the database it reads. A live database is
refused by the app's own guard unless this process may open it; use --db with a copy (`F_live_snapshot.py`)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_id")
    ap.add_argument(
        "--xlsx",
        help="a downloaded CRS file of this run (team file or the client's seven-column sheet)",
    )
    ap.add_argument(
        "--db", help="a COPY of the database (default: the app's own setting)"
    )
    ap.add_argument(
        "--out",
        help="the folder for audit.json and assessor-pack.json (default: backend/data/review_audit/<run>)",
    )
    args = ap.parse_args(argv)
    from app.config import settings

    if args.db:
        db_path = Path(args.db).resolve()
        settings.data_dir, settings.db_path = db_path.parent, db_path
    settings.startup_warmup = False
    from app import access, aim_review_audit, aim_review_store, aim_review_view, db

    conn = db.connect()
    conn.execute(
        "PRAGMA query_only = ON"
    )  # read only, enforced by SQLite for this process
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
    out = (
        Path(args.out)
        if args.out
        else Path(settings.data_dir) / "review_audit" / args.run_id
    )
    out.mkdir(parents=True, exist_ok=True)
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
        f"written: {out / 'audit.json'} and {out / 'assessor-pack.json'} (holds document text: local only)"
    )
    return 1 if got["counts"]["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
