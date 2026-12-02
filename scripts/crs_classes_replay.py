"""Before / after counts of the comment classes of every stored general review (owner's corrective action 5, 2 Dec 2026). READ ONLY.

    python scripts/crs_classes_replay.py <COPY of the database>

For each ended general review (finished or stopped early) in a COPY of a library, the comments and confirmations are grouped exactly as
the page groups them (`aim_review_signed_groups.groups`: a signed review keeps its signed groups) and classed twice: under the four
classes as before (the card rules without `classes_v2`) and under the six classes with their basis (`aim_review_card.point_class`).
It prints one line of counts per review and the totals, then the basis counts and how many "Check a value" comments hold no number.
A review whose sign-off recorded rules is classed by those rules on the page (the line says "signed: keeps v1").

Counts only: no title, no document text, no file name; reviews are numbered 1, 2, 3 in their start order. The database is opened
read-only (`?mode=ro`) and nothing is written. No model, no network.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))


def _short(counts: dict, order: tuple[str, ...]) -> str:
    return " ".join(f"{k.split()[0]}={counts.get(k, 0)}" for k in order)


def _classed(conn, run: dict) -> tuple[dict, dict, Counter, int, int]:
    """(counts before, counts after, basis counts after, "Check a value" comments with no number after, comments) of one run."""
    from app import aim_review_card as C
    from app import aim_review_store as S
    from app import aim_review_view as V
    from app.aim_review_signed_groups import groups

    rows = S.lines(conn, run["run_id"])
    points = [V.line_view(r, i, False) for i, r in enumerate(rows, 1)]
    from app import aim_review_signoff

    out = []
    # before: the four classes; after: what the page shows now (a signed review keeps the rules its sign-off recorded)
    for rules in (
        (C.RULE_VALUE_NOT_SHOWN,),
        aim_review_signoff.card_rules(conn, run["run_id"]),
    ):
        comments, confirmations = groups(conn, run, points)
        counts = C.add(comments, confirmations, points, rules)
        out.append((counts, comments))
    (before, _), (after, comments) = out
    by_n = {p["n"]: p for p in points}
    basis = Counter(c.get("basis") for c in comments)
    no_number = sum(
        1
        for c in comments
        if c["severity"] == C.CHECK
        and not any(
            C.number_at_stake(by_n[n]) for n in c.get("lines") or [c["n"]] if n in by_n
        )
    )
    return before, after, basis, no_number, len(comments)


def _signed_rules(conn, run_id: str) -> bool:
    """Has the run a sign-off? Then the page keeps the rules it recorded (read only, never written)."""
    try:
        row = conn.execute(
            "SELECT 1 FROM aim_signoffs WHERE run_id = ? LIMIT 1", (run_id,)
        ).fetchone()
    except sqlite3.Error:
        return False
    return row is not None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("db", help="a COPY of the database, opened read-only")
    args = ap.parse_args(argv)
    path = Path(args.db).resolve()
    if not path.is_file():
        print(f"no such file: {path.name}")
        return 2
    from app import aim_review_card as C
    from app import aim_review_store as S

    read_only = path.as_uri() + "?mode=ro"  # a path with spaces or # stays one path
    conn = sqlite3.connect(read_only, uri=True)
    conn.row_factory = sqlite3.Row
    if not S.has_tables(conn):
        print("no general review in this library")
        return 1
    runs = conn.execute(
        "SELECT * FROM aim_runs WHERE status IN ('done', 'stopped') ORDER BY created_at, run_id"
    ).fetchall()
    if not runs:
        print("NOT MEASURED: no ended general review in this library")
        return 1
    tot_b, tot_a, tot_basis = Counter(), Counter(), Counter()
    last_b, last_a = Counter(), Counter()
    latest = {}  # the newest ended review of each paper (the page shows it): run id
    for row in runs:
        latest[row["paper_document_id"]] = row["run_id"]
    no_number_b = no_number_a = comments_all = 0
    print(
        "review  comments  before (four classes)                    after (six classes)"
    )
    for i, row in enumerate(runs, 1):
        run = S._run_dict(row)
        before, after, basis, no_number, n = _classed(conn, run)
        if latest.get(run["paper_document_id"]) == run["run_id"]:
            last_b.update(before)
            last_a.update(after)
        no_number_a += no_number
        no_number_b += _no_number_before(conn, run)
        comments_all += n
        tot_b.update(before)
        tot_a.update(after)
        tot_basis.update(basis)
        signed = (
            "  (signed: keeps the classes it was signed with)"
            if _signed_rules(conn, run["run_id"])
            else ""
        )
        print(
            f"{i:>6}  {n:>8}  {_short(before, C.SEVERITIES_V1):<40} {_short(after, C.SEVERITIES)}{signed}"
        )
    print(
        f"\ntotal over {len(runs)} ended general reviews, {comments_all} comments (confirmations counted under Please)"
    )
    print("before: " + ", ".join(f"{k} {tot_b.get(k, 0)}" for k in C.SEVERITIES_V1))
    print("after:  " + ", ".join(f"{k} {tot_a.get(k, 0)}" for k in C.SEVERITIES))
    print(f"\nthe newest ended review of each of the {len(latest)} papers only:")
    print("before: " + ", ".join(f"{k} {last_b.get(k, 0)}" for k in C.SEVERITIES_V1))
    print("after:  " + ", ".join(f"{k} {last_a.get(k, 0)}" for k in C.SEVERITIES))
    print(
        "\nbasis of the comments after: "
        + ", ".join(f"{k} {tot_basis.get(k, 0)}" for k in C.BASES)
    )
    print(
        f'"Check a value" comments with no number at stake: before {no_number_b}, after {no_number_a}'
    )
    return 0


def _no_number_before(conn, run: dict) -> int:
    """The "Check a value" comments of the four classes that hold no number at stake (the defect measured on 2 Dec 2026)."""
    from app import aim_review_card as C
    from app import aim_review_store as S
    from app import aim_review_view as V
    from app.aim_review_signed_groups import groups

    rows = S.lines(conn, run["run_id"])
    points = [V.line_view(r, i, False) for i, r in enumerate(rows, 1)]
    comments, confirmations = groups(conn, run, points)
    C.add(comments, confirmations, points, (C.RULE_VALUE_NOT_SHOWN,))
    by_n = {p["n"]: p for p in points}
    return sum(
        1
        for c in comments
        if c["severity"] == C.CHECK
        and not any(
            C.number_at_stake(by_n[n]) for n in c.get("lines") or [c["n"]] if n in by_n
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
