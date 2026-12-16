"""How a general review's comments are written (owner, 17 Dec 2026: one issue per comment, short, the action clear). READ ONLY.

    python scripts/comment_style_stats.py <run id> [<run id> ...] [--db <database file>]
    python scripts/comment_style_stats.py --latest 3 [--db <database file>]

For each run: the comments counted, their word counts (mean, median, largest), how many are longer than the shape's label limit
(`comment_style.LONG_WORDS`), how many ask for more than one action (`comment_style.action_count`, a heuristic), how many are
laid out in the new lines (finding / evidence / action) and how many carry the team-note label `comment_style.LONG_NOTE`.

The boundary: the lines of the run whose item id starts with W or E (the comments the AI wrote: writer, checking engineer, item
sweep, page pass), with a comment text. Counts only: no document text, field, quote or file name is printed.

The database is opened with SQLite's read-only URI (`?mode=ro`); it is never copied and never written. The app is not imported
(its settings are never loaded): only `backend/app/aim_review/comment_style.py` is read, by its path."""

from __future__ import annotations

import argparse
import importlib.util
import sqlite3
import statistics
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_DB = REPO / "backend" / "data" / "rag_intelligence.sqlite"
_STYLE = REPO / "backend" / "app" / "aim_review" / "comment_style.py"


def _style():
    spec = importlib.util.spec_from_file_location("comment_style", _STYLE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def open_ro(db: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db.resolve()}?mode=ro", uri=True)


def comments_of(conn: sqlite3.Connection, run_id: str) -> list[tuple[str, str]]:
    """(comment, code note) of the run's AI-written comments (item id W... or E...)."""
    rows = conn.execute(
        "SELECT comment, code_note FROM aim_lines WHERE run_id = ? AND (item_id LIKE 'W%' OR item_id LIKE 'E%') "
        "AND TRIM(COALESCE(comment, '')) != '' ORDER BY line_no",
        (run_id,),
    ).fetchall()
    return [(str(c or ""), str(n or "")) for c, n in rows]


def stats(rows: list[tuple[str, str]], cs=None) -> dict:
    """The counts of one run's comments (numbers only)."""
    cs = cs or _style()
    words = [cs.words(c) for c, _ in rows]
    n = len(rows)
    return {
        "comments": n,
        "words_mean": round(statistics.mean(words), 1) if words else None,
        "words_median": statistics.median(words) if words else None,
        "words_max": max(words) if words else None,
        "over_long": sum(1 for w in words if w > cs.LONG_WORDS),
        "over_40": sum(1 for w in words if w > 40),
        "two_or_more_actions": sum(1 for c, _ in rows if cs.action_count(c) > 1),
        "in_lines": sum(1 for c, _ in rows if len(cs.parts(c)) > 1),
        "labelled_long": sum(1 for _, note in rows if cs.LONG_NOTE in note),
        "would_label": sum(1 for c, _ in rows if cs.long_note(c)),
    }


def _share(k: int, n: int) -> str:
    return f"{k} of {n}" + (f" ({100 * k / n:.0f}%)" if n else "")


def report(run_id: str, s: dict, cs) -> str:
    n = s["comments"]
    if not n:
        return f"run {run_id}: 0 AI-written comments"
    return "\n".join(
        (
            f"run {run_id}: {n} AI-written comments (item ids W/E)",
            f"  words per comment: mean {s['words_mean']}, median {s['words_median']}, largest {s['words_max']}",
            f"  longer than {cs.LONG_WORDS} words: {_share(s['over_long'], n)}; longer than 40 words: {_share(s['over_40'], n)}",
            f"  more than one action (heuristic): {_share(s['two_or_more_actions'], n)}",
            f"  laid out as finding / evidence / action lines: {_share(s['in_lines'], n)}",
            f"  labelled '{cs.LONG_NOTE}': {_share(s['labelled_long'], n)}; the label's rule would mark {_share(s['would_label'], n)}",
        )
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("runs", nargs="*")
    ap.add_argument(
        "--latest", type=int, default=0, help="the N most recent finished general runs"
    )
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    a = ap.parse_args(argv)
    if not a.db.exists():
        print(f"no database at the path given ({a.db.name})")
        return 2
    cs = _style()
    conn = open_ro(a.db)
    try:
        runs = list(a.runs)
        if a.latest:
            runs += [r for (r,) in conn.execute(
                "SELECT run_id FROM aim_runs WHERE status = 'done' ORDER BY created_at DESC LIMIT ?", (a.latest,))]  # fmt: skip
        if not runs:
            ap.error("give a run id or --latest N")
        for run_id in runs:
            print(report(run_id, stats(comments_of(conn, run_id), cs), cs))
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
