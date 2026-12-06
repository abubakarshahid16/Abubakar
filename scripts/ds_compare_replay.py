"""Datasheet points compared by code, before / after, on the stored judgments of a library COPY (owner fault, 2 Dec 2026). READ ONLY.

    python scripts/ds_compare_replay.py <COPY of the database>

For each finished datasheet review whose checklist is stored (its rule quotes are needed), every line's judgment is rebuilt from
the stored line (label, quote, page, the judge's numbers, the value-left-open flag) and code's part of the method runs again
(`aim_review.steps._decide`, no model): once with AIM_CODE_READS_NUMBERS_ENABLED off (before) and once on (after). It prints, per
review, how many points are "compared by code" (Pass / Fail) before and after, then why each held-rule point is not compared
after, with counts. The stored label is the judge's label after code's earlier pass, so the replay is an approximation of a
fresh run's code part: it never re-asks the model.

Counts only: no document text, no title, no file name; reviews are numbered in their start order. The database is opened
read-only and nothing is written. No model, no network.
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

#: Why a held-rule point is not compared by code, read from code's own note (the first that applies).
REASONS = (
    (
        "the paper value is not in the verified quote",
        "the judge's paper value is not in the verified quote",
    ),
    (
        "the rule value is not in the rule's verified words",
        "the judge's limit is not in the rule's verified words",
    ),
    (
        "the rule's verified words give no comparison",
        "the rule's words give no comparison code reads",
    ),
    (
        "code could not compare",
        "code could not compare (units, approximate, range, two limits)",
    ),
    (
        "the AI chose which paper value is the limit",
        "the limit is another value of the paper (an AI pairing)",
    ),
    ("paper quote not found", "the paper quote is not on any page"),
)


def judgment(line: dict) -> dict:
    unverified = (
        line["quote_unverified"] if isinstance(line["quote_unverified"], str) else ""
    )
    return {"label": line["label"], "quote": line["quote"] or unverified, "page": line["page"],
            "numbers": json.loads(line["numbers_json"]) if line["numbers_json"] else None, "deferred": bool(line["deferred"]),
            "ask": line["ask"] or "", "field": line["field"], "comment": line["comment"]}  # fmt: skip


def why_not(new: dict, it: dict) -> str:
    from app.aim_review import code_numbers as CN

    note = str(new.get("code") or "")
    if new.get("deferred"):
        return "the value is left open by the vendor (never compared)"
    if new["label"] == "Does not apply":
        return "the judge found the item does not apply here"
    for key, words in REASONS:
        if key in note:
            return words
    if not CN.limits(str(it.get("rule_quote") or "")) and not new.get("numbers"):
        return "the rule's words state no limit with a figure"
    return "a limit, but no single value of its quantity in the quote"


def replay(conn, run: dict, data_dir: Path, settings) -> tuple[Counter, Counter]:
    from app import aim_review_store as ST
    from app.aim_review import paper as P
    from app.aim_review import steps as S

    row = conn.execute("SELECT body_json FROM aim_checklists WHERE key = ? AND sha256 = ?",
                       (run["checklist_key"], run["checklist_sha256"])).fetchone()  # fmt: skip
    items = (
        {it["id"]: it for it in json.loads(row["body_json"]).get("items", [])}
        if row
        else {}
    )
    paper = P.load_paper(conn, run["paper_document_id"], data_dir)
    counts, reasons = Counter(), Counter()
    for line in conn.execute(
        "SELECT * FROM aim_lines WHERE run_id = ? ORDER BY line_no", (run["run_id"],)
    ):
        line, it = dict(line), items.get(line["item_id"])
        counts["points"] += 1
        if it is None:
            continue
        for side, on in (("before", False), ("after", True)):
            settings.aim_code_reads_numbers_enabled = on
            new = S._decide(it, judgment(line), paper, {}, "")
            shown = ST.shown_label(
                new["label"],
                new.get("code_compare"),
                new.get("deferred"),
                new.get("code") or "",
            )
            word = {ST.PASS_BY_CODE: "Pass", ST.FAIL_BY_CODE: "Fail"}.get(shown)
            if word:
                counts[f"{side} {word}"] += 1
            elif on and it.get("source") == "held standard":
                reasons[why_not(new, it)] += 1
    return counts, reasons


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("db", help="a COPY of the database, opened read-only")
    args = ap.parse_args(argv)
    path = Path(args.db).resolve()
    if not path.is_file():
        print(f"no such file: {path.name}")
        return 2
    from app.config import settings

    settings.data_dir = path.parent
    read_only = path.as_uri() + "?mode=ro"
    conn = sqlite3.connect(read_only, uri=True)
    conn.row_factory = sqlite3.Row
    runs = conn.execute(
        "SELECT * FROM aim_runs WHERE status = 'done' AND json_extract(identity_json, '$.kind') = 'datasheet'"
        " ORDER BY created_at, run_id"
    ).fetchall()
    total, why, skipped = Counter(), Counter(), 0
    print("review  points  before Pass/Fail  after Pass/Fail")
    for i, run in enumerate(runs, 1):
        if not run["checklist_sha256"]:
            skipped += (
                1  # its checklist (the rule quotes) was not stored: not replayable
            )
            continue
        counts, reasons = replay(conn, dict(run), path.parent, settings)
        total.update(counts)
        why.update(reasons)
        print(f"{i:>6}  {counts['points']:>6}  {counts['before Pass']:>6} / {counts['before Fail']:<6}  "
              f"{counts['after Pass']:>6} / {counts['after Fail']}")  # fmt: skip
    if not total["points"]:
        print("NOT MEASURED: no replayable datasheet review in this library")
        return 1
    print(f"\ntotal: {total['points']} points; compared by code before {total['before Pass']} Pass / {total['before Fail']} Fail, "
          f"after {total['after Pass']} Pass / {total['after Fail']} Fail; {skipped} reviews without a stored checklist not replayed")  # fmt: skip
    print("held-rule points not compared after, by why (code's own notes):")
    for words, n in why.most_common():
        print(f"  {n:>5}  {words}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
