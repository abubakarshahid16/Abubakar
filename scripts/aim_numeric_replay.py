"""A10 / A4 / A5 before and after, on the stored judgments of a library COPY, for EVERY finished general review (every kind of
paper). READ ONLY.

    python scripts/aim_numeric_replay.py <COPY of the database> [--files <folder of the stored files>]

For each finished review, every stored line whose checklist item is stored is judged again by code's part of the method
(`aim_review.steps._decide`, no model) from the stored judgment (label, quote, page, the judge's numbers, the value-left-open flag),
once with AIM_NUMERIC_CHECKS_ENABLED off (before) and once on (after); a line whose item is not stored is taken as stored. After,
the new code-only steps run on the lines (`updates.numeric_lines`: calculations by code, quote labels, why not compared). Printed
per review: points, compared by code (Pass / Fail) before and after, calculations stated, points added, contradictions and quotes
not showing their field labelled, and why the points code did not decide were not compared (by group); then every line whose
"by code" label changed. The stored label is the judge's label after code's earlier pass, so this approximates a fresh run's code
part; it never re-asks the model.

Counts only: no document text, no title, no file name; reviews are numbered in their start order with their kind. The database is
opened read-only and nothing is written. No model, no network.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))


def judgment(line: dict) -> dict:
    unverified = (
        line["quote_unverified"] if isinstance(line["quote_unverified"], str) else ""
    )
    return {"label": line["label"], "quote": line["quote"] or unverified, "page": line["page"],
            "numbers": json.loads(line["numbers_json"]) if line["numbers_json"] else None, "deferred": bool(line["deferred"]),
            "ask": line["ask"] or "", "field": line["field"], "comment": line["comment"]}  # fmt: skip


def stored(line: dict) -> dict:
    """A stored line as the run's own line dict (`code`, `numbers`, `code_compare`)."""
    out = dict(line)
    out["code"] = line["code_note"] or ""
    out["numbers"] = json.loads(line["numbers_json"]) if line["numbers_json"] else None
    out["code_compare"] = (
        json.loads(line["code_compare_json"]) if line["code_compare_json"] else None
    )
    out["deferred"] = bool(line["deferred"])
    return out


def by_code(d: dict) -> str:
    from app import aim_review_store as ST

    shown = ST.shown_label(
        d["label"], d.get("code_compare"), bool(d.get("deferred")), d.get("code") or ""
    )
    return {ST.PASS_BY_CODE: "Pass", ST.FAIL_BY_CODE: "Fail"}.get(shown, "")


def lines_of(conn, run: dict, items: dict, paper, settings, on: bool) -> list[dict]:
    from app.aim_review import steps as S

    settings.aim_numeric_checks_enabled = on
    out = []
    for row in conn.execute(
        "SELECT * FROM aim_lines WHERE run_id = ? ORDER BY line_no", (run["run_id"],)
    ):
        row = dict(row)
        it = items.get(row["item_id"])
        if it is None:
            d = stored(row)
        else:
            d = S._decide(it, judgment(row), paper, {}, "")
            d["field"] = row["field"]  # the judge's field as stored
            d["source"] = row["source"]
        d["line_no"] = row["line_no"]
        out.append(d)
    return out


def replay(conn, run: dict, files: Path, settings) -> dict:
    from app.aim_review import not_compared as NC
    from app.aim_review import paper as P
    from app.aim_review import quote_checks as QC
    from app.aim_review import relations as RL
    from app.aim_review.updates import _items

    body = {}
    if run["checklist_sha256"]:
        row = conn.execute("SELECT body_json FROM aim_checklists WHERE key = ? AND sha256 = ?",
                           (run["checklist_key"], run["checklist_sha256"])).fetchone()  # fmt: skip
        body = json.loads(row["body_json"]) if row else {}
    items = all_items = _items(body)
    paper = P.load_paper(conn, run["paper_document_id"], files)
    before = lines_of(conn, run, items, paper, settings, False)
    after = lines_of(conn, run, items, paper, settings, True)
    out = Counter(points=len(after))
    for d in before:
        if w := by_code(d):
            out[f"before {w}"] += 1
        if (k := NC.reason(d, all_items.get(str(d.get("item_id") or "")))) is not None:
            out["before why " + NC.REASONS[k][0]] += 1
            out["before reason " + k] += 1
    rel = RL.apply(after, paper.pages)
    q = QC.mark(after, paper.pages)
    NC.mark(after, all_items)
    out.update({"calculations": rel["calculations"], "points noted": rel["points_noted"], "points added": rel["points_added"],
                "not made": rel["not_made"], "contradicts": q["contradicts"], "not shown": q["not_shown"]})  # fmt: skip
    for d in after:
        if w := by_code(d):
            out[f"after {w}"] += 1
        got = NC.of_note(d.get("code"))
        if got:
            out["after why " + NC.GROUP_KEY[got[0]]] += 1
            out[
                "after reason "
                + next(k for k, v in NC.REASONS.items() if v[1] == got[1])
            ] += 1
    changes = []
    for b, a in zip(before, after, strict=False):
        if by_code(b) != by_code(a):
            changes.append((b["line_no"], by_code(b) or "-", by_code(a) or "-"))
    out["changes"] = changes  # type: ignore[assignment]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("db", help="a COPY of the database, opened read-only")
    ap.add_argument(
        "--run",
        type=int,
        help="also print the reasons of this review (its number in the list)",
    )
    ap.add_argument(
        "--files",
        help="the folder the stored files are read from (default: the copy's folder)",
    )
    args = ap.parse_args(argv)
    path = Path(args.db).resolve()
    if not path.is_file():
        print(f"no such file: {path.name}")
        return 2
    from app.aim_review import not_compared as NC
    from app.config import settings

    files = Path(args.files).resolve() if args.files else path.parent
    settings.data_dir = files
    conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    runs = conn.execute(
        "SELECT * FROM aim_runs WHERE status = 'done' ORDER BY created_at, run_id"
    ).fetchall()
    groups = list(NC.GROUPS)
    total: Counter = Counter()
    head = "review kind           points  by code before P/F  after P/F  calcs added  noted  not-made  contra  not-shown"
    print(head)
    why_rows = []
    all_changes = []
    detail: dict = {}
    for i, run in enumerate(runs, 1):
        kind = json.loads(run["identity_json"] or "{}").get("kind") or "?"
        c = replay(conn, dict(run), files, settings)
        all_changes += [(i, *x) for x in c.pop("changes")]
        total.update(c)
        print(f"{i:>6} {kind:<14} {c['points']:>6}  {c['before Pass']:>9} / {c['before Fail']:<4} {c['after Pass']:>4} / {c['after Fail']:<4}"
              f" {c['calculations']:>5} {c['points added']:>5} {c['points noted']:>6} {c['not made']:>8} {c['contradicts']:>7} {c['not shown']:>10}")  # fmt: skip
        if args.run and i == args.run:
            detail = {
                k: (c["before reason " + k], c["after reason " + k]) for k in NC.REASONS
            }
        why_rows.append(
            (
                i,
                kind,
                [c["before why " + g] for g in groups],
                [c["after why " + g] for g in groups],
            )
        )
    if not total["points"]:
        print("NOT MEASURED: no finished review in this library")
        return 1
    print(f"\ntotal: {total['points']} points; by code before {total['before Pass']} Pass / {total['before Fail']} Fail, after "
          f"{total['after Pass']} Pass / {total['after Fail']} Fail; {total['calculations']} calculations stated "
          f"({total['points added']} points added, {total['points noted']} points noted), {total['not made']} not made; "
          f"{total['contradicts']} contradictions and {total['not shown']} quotes not showing their field labelled")  # fmt: skip
    print(
        "\nwhy code did not decide a point, by group (before -> after): "
        + ", ".join(f"{k}={NC.GROUPS[k]}" for k in groups)
    )
    print("review kind           " + "  ".join(f"{g:>14}" for g in groups))
    for i, kind, b, a in why_rows:
        print(
            f"{i:>6} {kind:<14} "
            + "  ".join(f"{x:>6} -> {y:<5}" for x, y in zip(b, a, strict=True))
        )
    print("\nwhy, by reason, all reviews (before -> after):")
    for k, (g, words) in NC.REASONS.items():
        b, a = total["before reason " + k], total["after reason " + k]
        if b or a:
            print(f"  {b:>5} -> {a:<5} [{NC.GROUPS[g]}] {words}")
    if detail:
        print(f"\nreview {args.run}, by reason (before -> after):")
        for k, (b, a) in detail.items():
            if b or a:
                print(f"  {b:>5} -> {a:<5} {NC.REASONS[k][1]}")
    print("\nlines whose 'by code' label changed (review, line, before -> after):")
    for i, n, b, a in all_changes:
        print(f"  review {i} line {n}: {b} -> {a}")
    if not all_changes:
        print("  none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
