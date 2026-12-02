"""Fill the document register from each document's file name and first page (owner, 2 Dec 2026, items 2, 4 and 7).

    python scripts/register_fill.py --db COPY.sqlite --dry-run [--ids ID,ID] [--groups PATH]
    python scripts/register_fill.py --db COPY.sqlite --apply   [--ids ID,ID] [--groups PATH]
    python scripts/register_fill.py --db LIVE.sqlite --apply --live --reason "why" [--ids ...]

DRY RUN writes nothing: the database is opened READ ONLY (`mode=ro`), the same reader and the same decisions as --apply run, and the
script prints counts and, for the papers now "awaiting a type" (no type, no role: the Documents page's own definition), which of them
got a number, a revision and a type and the ids of the ones that did not, with what was not read and why. Ids and counts only: no
file name, no document text, no client group name is printed.

APPLY goes through the app's own modules (`document_register_store.fill`, then `relink` per number): it fills only empty fields no
person has set, records each write "by the register reader" in the field history, and links the revisions of one number. A live
database needs `--live` and a reason: `live_guard.prepare_live_write` makes and verifies a backup first and refuses otherwise.

The client's group list is read from the data folder's `document_groups.local.json` (or `--groups PATH`); without it the types come
from the repository's examples and the kind list. Local only: no model, no network, USD 0.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))

from app import document_groups, live_guard  # noqa: E402
from app import document_register as R  # noqa: E402
from app import document_register_store as S  # noqa: E402
from app.config import settings, shared_backend_dir  # noqa: E402

KEY_FIELDS = ("number", "revision", "type")


def _groups_file(given: str | None) -> Path | None:
    if given:
        return Path(given)
    for folder in (Path(settings.data_dir), shared_backend_dir() / "data"):
        candidate = folder / document_groups.LOCAL_NAME
        if candidate.is_file():
            return candidate
    return None


def _awaiting(conn) -> set[str]:
    """No register type and no role: what the Documents page calls "awaiting a type" (`register_type_split`)."""
    return {
        r[0]
        for r in conn.execute(
            "SELECT d.id FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id"
            " WHERE (c.document_id IS NULL OR c.doc_type IS NULL) AND (c.document_id IS NULL OR c.document_role IS NULL)"
        )
    }


def run(db: Path, *, apply: bool, ids: list[str] | None, out=print) -> dict:
    if apply:
        from app import db as app_db

        settings.db_path = db
        app_db.reset_connection()
        app_db.init_db()
        conn = app_db.connect()
    else:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
    every = [r[0] for r in conn.execute("SELECT id FROM documents ORDER BY id")]
    chosen = [i for i in every if i in set(ids)] if ids else every
    awaiting = _awaiting(conn)
    read, wrote, kept, not_read = Counter(), Counter(), Counter(), Counter()
    fills: dict[str, S.Fill] = {}
    failed: list[str] = []
    for doc_id in chosen:
        try:
            f = S.fill(conn, doc_id, write=apply)
        except (sqlite3.Error, KeyError, ValueError, OSError) as exc:
            failed.append(f"{doc_id} ({type(exc).__name__})")
            continue
        fills[doc_id] = f
        read.update(f.read.keys())
        wrote.update(f.written)
        kept.update(f.kept)
        not_read.update(f.not_read.keys())
    links = 0
    if apply:
        links = sum(len(f.links) for f in fills.values())
    else:
        pending = {d: {"columns": f.assignments, "where": f.where} for d, f in fills.items()}
        numbers: dict[str, str] = {}
        for d, f in fills.items():
            n = f.assignments.get("document_number") or (f.read.get("number") or (None,))[0]
            held = conn.execute("SELECT * FROM document_classification WHERE document_id = ?", (d,)).fetchone()
            n = (dict(held).get("document_number") if held else None) or n
            if n:
                numbers.setdefault(R.number_key(n), n)
        for n in numbers.values():
            links += len(S.relink(conn, n, write=False, pending=pending))
    mode = "APPLY" if apply else "DRY RUN (nothing written)"
    out(f"register_fill: {mode}")
    out(f"documents read: {len(fills)} of {len(chosen)}" + (f"; failed: {len(failed)}" if failed else ""))
    out(f"{'field':<12}{'read':>8}{'filled' if apply else 'would fill':>12}{'kept':>8}{'not read':>10}")
    for name in R.FIELDS:
        out(f"{name:<12}{read[name]:>8}{wrote[name]:>12}{kept[name]:>8}{not_read[name]:>10}")
    out(f"revision links {'changed' if apply else 'that would change'}: {links}")
    shielded = [f for f in fills.values() if f.protected]
    given = [f for f in shielded if set(f.assignments) & S.OWN_COLUMNS]
    out(f"contracts and possible rule books: {len(shielded)}; given a number, revision, title or discipline: {len(given)}")
    waiting = [d for d in chosen if d in awaiting and d in fills]
    got = [d for d in waiting if all(_has(fills[d], conn, k) for k in KEY_FIELDS)]
    missed = [d for d in waiting if d not in set(got)]
    out(f'"awaiting a type" (no type, no role): {len(waiting)}')
    each = {k: sum(1 for d in waiting if _has(fills[d], conn, k)) for k in KEY_FIELDS}
    out("  got automatically: " + ", ".join(f"{k} {each[k]}" for k in KEY_FIELDS))
    out(f"  got a number, a revision and a type automatically: {len(got)}")
    out(f"  did not: {len(missed)}")
    for d in missed:
        f = fills[d]
        why = "; ".join(f"{k}: {f.not_read[k]}" for k in KEY_FIELDS if k in f.not_read and not _has(f, conn, k))
        out(f"    {d}  {why}")
    for line in failed:
        out(f"  failed: {line}")
    return {"protected": len(shielded), "protected_given": len(given), "read": dict(read), "written": dict(wrote), "kept": dict(kept), "not_read": dict(not_read), "links": links,
            "awaiting": len(waiting), "awaiting_got": len(got), "awaiting_each": each, "awaiting_missed": missed, "failed": failed}


def _has(f: S.Fill, conn, name: str) -> bool:
    """A field the document has after this run: read now, or already held."""
    if name in f.read:
        return True
    row = conn.execute("SELECT * FROM document_classification WHERE document_id = ?", (f.document_id,)).fetchone()
    return bool(row and dict(row).get(R.FIELDS[name]))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", required=True, help="the database file (a copy; the live one needs --live)")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="read and report, write nothing (the database is opened read only)")
    mode.add_argument("--apply", action="store_true", help="fill empty fields and link revisions through the app's modules")
    ap.add_argument("--ids", help="only these document ids, comma separated; with --apply, the revision links of EVERY document "
                                  "carrying one of their numbers are settled too")
    ap.add_argument("--groups", help="the client's document groups file (default: the data folder's)")
    ap.add_argument("--live", action="store_true", help="the database is the live one: back it up and verify first (live_guard)")
    ap.add_argument("--reason", default="", help="why a live database is written (required with --live)")
    args = ap.parse_args(argv)
    db = Path(args.db).resolve()
    if not db.is_file():
        print(f"STOP - no database at {db}")
        return 1
    groups = _groups_file(args.groups)
    document_groups.LOCAL_OVERRIDE = groups if groups else Path("/nonexistent") / document_groups.LOCAL_NAME
    try:
        n = len(document_groups.table().get("local_groups") or [])
        print(f"groups file: {'found, ' + str(n) + ' client groups' if groups and n else 'not found: the repository examples and the kind list'}")
    except document_groups.DocumentGroupsError as exc:
        print(f"STOP - the groups file cannot be read: {exc}")
        return 1
    if live_guard.is_live_shaped(db):
        if not args.apply:
            # a dry run opens it read only, which needs no clearance; still, copies are the rule
            print("note: this is a live-shaped database; opened read only")
        elif not args.live:
            print("STOP - this is a live database: add --live and --reason (a verified backup is made first)")
            return 1
        else:
            try:
                live_guard.prepare_live_write(db, reason=args.reason or "")
            except live_guard.LiveWriteRefused as exc:
                print(f"STOP - {exc}")
                return 1
    ids = [i.strip() for i in (args.ids or "").split(",") if i.strip()] or None
    run(db, apply=args.apply, ids=ids)
    return 0


if __name__ == "__main__":
    sys.exit(main())
