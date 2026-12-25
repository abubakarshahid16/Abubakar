"""Set aside the second file of a paper that the library holds twice, or take it back (`app/document_copies.py`). Nothing is deleted.

    python scripts/set_copies_aside.py --db <COPY.sqlite> --pairs pairs.json --dry-run
    python scripts/set_copies_aside.py --db <COPY.sqlite> --pairs pairs.json --apply
    python scripts/set_copies_aside.py --db <live.sqlite> --pairs pairs.json --apply --live
    python scripts/set_copies_aside.py --db <COPY.sqlite> --pairs pairs.json --take-back
    python scripts/set_copies_aside.py --db <any.sqlite> --state

pairs.json: [{"copy": id, "keep": id, "difference": "the words that differ, empty when none"}, ...]. The list is a person's decision:
the script looks for no copies itself. The whole list is checked before anything is written: one pair that cannot be tied stops it (exit
code 1). --dry-run opens the file read-only and shows both papers side by side (role, state, rules, findings), so a pair written the wrong
way round is seen. --state names the copies in use again because the kept paper cannot stand in for them now. A live database goes through
`app.live_guard` (verified backup and restore drill first) and needs --live. Prints ids, file names, numbers, roles and counts, never a paper's words.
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


def _paper(conn, document_id: str) -> dict:
    """What a person compares before deciding which of the two is kept."""
    row = conn.execute(
        """SELECT d.filename AS file, c.document_number AS number, c.revision AS revision, d.status AS status, d.page_count AS pages, c.document_role AS role,
                  (SELECT COUNT(*) FROM standard_requirements WHERE standard_document_id = d.id AND superseded_at IS NULL) AS rules,
                  (SELECT COUNT(*) FROM standard_requirements WHERE standard_document_id = d.id AND superseded_at IS NULL
                    AND confirmed_by IS NOT NULL) AS rules_a_person_confirmed,
                  (SELECT COUNT(*) FROM review_findings WHERE standard_document_id = d.id) AS findings
           FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id = ?""",
        (document_id,),
    ).fetchone()
    if row is None:
        return {"status": "not in the library"}
    from app import document_copies as copies

    names = {"filename": row["file"], "document_number": row["number"]}
    return dict(row) | {"numbers_read": copies.numbers_of(names)}


def _by_eye(conn, copy: str) -> dict:
    """What code cannot tell of a pair: said, for a person to look at."""
    from app import document_copies as copies
    from app.aim_review.library import usable

    paper = copies._papers(conn, {copy})[copy]
    notes = [
        "permission to send a paper to Claude belongs to one file: check that the kept file has what the copy has"
    ]
    if usable(paper):
        notes.append(
            "a scope a person verified belongs to one file: check that the kept file has its own"
        )
    if usable(paper) and not copies.numbers_of(paper):
        notes.append(
            "no standard number is read in the copy's name: check that both files are found under the same name"
        )
    return {"look_at": notes}


def _bad_list(pairs) -> list[str]:
    """What is wrong with the list itself: a missing or empty field, a paper named twice, or one both kept and set aside."""
    wrong, copies, keeps = [], [], []
    for n, pair in enumerate(pairs, 1):
        fields = pair if isinstance(pair, dict) else {}
        if not all(
            isinstance(fields.get(k), str) for k in ("copy", "keep", "difference")
        ) or not (fields["copy"] and fields["keep"]):
            wrong.append(f"pair {n}: needs copy, keep and difference")
            continue
        copies.append(fields["copy"])
        keeps.append(fields["keep"])
    wrong += [
        f"{c}: set aside twice in this list"
        for c in sorted({c for c in copies if copies.count(c) > 1})
    ]
    return wrong + [
        f"{c}: both kept and set aside in this list"
        for c in sorted(set(copies) & set(keeps))
    ]


def _refusals(conn, pairs: list[dict], mode: str) -> dict[str, str]:
    """{copy: why not}. Taking back asks that the pair is the one on record."""
    from app import document_copies as copies

    if mode != "take_back":
        return {
            p["copy"]: why
            for p in pairs
            if (why := copies.refusal(conn, p["copy"], p["keep"]))
        }
    on_record = {
        r[0]: r[1]
        for r in conn.execute("SELECT document_id, kept_id FROM document_copies")
    }
    return {
        p["copy"]: "not set aside, or for another paper"
        for p in pairs
        if on_record.get(p["copy"]) != p["keep"]
    }


def _write(conn, pair: dict, mode: str) -> str:
    from app import document_copies as copies

    if mode == "take_back":
        copies.take_back(conn, pair["copy"], actor=BY)
        return "in use again"
    new = copies.set_aside(
        conn, pair["copy"], pair["keep"], difference=pair["difference"], actor=BY
    )
    return "set aside" if new else "was set aside already"


def _run(conn, pairs: list[dict], mode: str) -> tuple[list[dict], bool]:
    """(one row a pair, did all go through). Nothing is written when one pair is refused."""
    from app import document_copies as copies

    refused = _refusals(conn, pairs, mode)
    rows = []
    for p in pairs:
        row = {"copy": p["copy"], "keep": p["keep"]}
        if p["copy"] in refused:
            row["result"] = f"refused: {refused[p['copy']]}"
        elif mode == "dry_run":
            row["result"] = "would be set aside"
            row |= _by_eye(conn, p["copy"])
            row["words_of_the_copy_also_in_the_kept_percent"] = copies.words_shared(
                conn, p["copy"], p["keep"]
            )
        else:
            row["result"] = (
                "not written: another pair is refused"
                if refused
                else _write(conn, p, mode)
            )
        if mode == "dry_run":
            row |= {
                "the_copy": _paper(conn, p["copy"]),
                "the_kept": _paper(conn, p["keep"]),
            }
        rows.append(row)
    return rows, not refused


def _reading(target: Path):
    conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", required=True, type=Path)
    ap.add_argument("--pairs", type=Path)
    how = ap.add_mutually_exclusive_group(required=True)
    for flag in ("--dry-run", "--apply", "--take-back", "--state"):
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
    target = args.db.resolve()
    summary: dict = {"database": str(target), "mode": args.mode}
    if args.mode == "state":
        from app import document_copies as copies

        conn = _reading(target)
        summary |= {
            "set_aside": len(copies.aside(conn)),
            "in_use_again": copies.back_in_use(conn),
        }
        conn.close()
        print(json.dumps(summary, indent=2))
        return 0
    if args.pairs is None:
        ap.error("--pairs is needed")
    pairs = json.loads(args.pairs.read_text())
    wrong = _bad_list(pairs)
    if wrong:
        print(json.dumps(summary | {"list_refused": wrong}, indent=2))
        return 1
    if args.mode == "dry_run":
        conn = _reading(target)
    else:
        conn = _open_for_writing(target, args.live, args.backup_dir, summary)
    summary["rows"], done = _run(conn, pairs, args.mode)
    if args.mode == "dry_run":
        conn.close()
    elif args.live:
        from app import db, live_guard

        db.reset_connection()
        live_guard.revoke_all()
    print(json.dumps(summary, indent=2))
    return 0 if done else 1


if __name__ == "__main__":
    raise SystemExit(main())
