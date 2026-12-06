"""WHERE THE RULE BOOK IS HELD, DID CODE COMPARE? (owner, 7 Dec 2026: "a missing rule book is not a system fault; judge the system
only where the rule book is held"). READ ONLY, counts only.

    python scripts/aim_held_rule_report.py <COPY of the database> [--files <folder of the stored files>] [--lines-out <file>]

Every finished general review of the copy is replayed by code's part of the method (`aim_numeric_replay.lines_of`: the stored
judgments, `aim_review.steps._decide`, no model), then the code-only steps (`relations.apply`, `quote_checks.mark`,
`not_compared.mark`), exactly as a run ends today. Then, per review and in total:

  * points;
  * points WITHOUT a held rule book: "not checked, rule book not held" (counted apart, never a system miss);
  * points WITH a held rule book (a held standard or a held contract);
  * of those, the points where the rule's verified words state a numeric limit AND the paper quote gives a value (not left open):
    how many code compared (Pass by code / Fail by code / calculated by code), and for each one it did not, its reason key
    (`aim_review.not_compared.REASONS`).

"States a numeric limit": the rule's words hold a figure with a unit the app's unit code knows (or a percent), or a bare number right
after a comparison word; a number inside a document, standard, clause, note or sheet reference ("SAES-X-100", "API 500", "Note 2",
"Sheet 5 of 6") is not a figure. "Gives a value": the quote holds a number outside such references and is not left open ("By
Contractor (Note 2)" holds no value: the 2 is a note reference).

Nothing of a document is printed: no text, no title, no file name; reviews are numbered in their start order with their kind. With
--lines-out, one JSON row per point in the subset (review number, line number, by-code result, reason key) is written for a
before/after diff; it holds no text either. The database is opened read-only and nothing is written to it. No model, no network.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(REPO / "scripts"))

HELD = ("held standard", "contract requirement")
NOT_HELD = "not checked, rule book not held"

#: References that hold digits but state no value: a document or standard number, a clause, a note, a sheet, a revision, an item.
_REFERENCE = re.compile(
    r"(?<![\w])(?:[A-Za-z]{1,8}-\d[\w.]*(?:[-/][\w.]+)*"  # SAES-X-100, SA-516 style numbers
    r"|[A-Za-z]{1,4}\d{2,}(?:\.\d+)*[A-Za-z]?"  # B16.5, N06625, MR0175, A995 (a unit such as m3 has one digit)
    r"|\d+[A-Za-z]+(?:[-/][\w.]+)+"  # 34-style numbers glued to letters and hyphens
    r"|\d+(?:-\d+)+(?:-[\w.]+)*"  # 175-341900 style numbers
    r"|(?:api|asme|astm|iso|nace|iec|bs|din|nfpa|nema|ansi|mss|aws|sec(?:tion)?|div(?:ision)?|clause|para(?:graph)?"
    r"|table|appendix|annex|fig(?:ure)?|form|item|rev(?:ision)?|std|rp)\.?\s?\d[\w.]*(?:\s*(?:&|and|,)\s*\d[\w.]*)*"
    r"|(?:part|pt)\.?\s*-?\s*\d+(?:\s*(?:&|and|,)\s*\d+)*"
    r"|(?:sheet|page)\s*\d+\s*(?:of\s*\d+)?"
    r"|\(?\s*notes?\s*[-.\u2013]?\s*\d+(?:\s*(?:,|&|and)\s*\d+)*\s*\)?)",
    re.IGNORECASE,
)
#: A list number at the start of a quote ("3. The ...", "10. All ...").
_LIST_NUMBER = re.compile(r"^\s*\d{1,3}[.)]\s+")


def _without_references(text: str) -> str:
    return _REFERENCE.sub(" ", _LIST_NUMBER.sub(" ", str(text or "")))


#: A limit word anywhere in a sentence: a bare number in that sentence is read as a figure of the limit ("the minimum rating shall
#: be Class 150").
_LIMIT_WORD = re.compile(
    r"\b(?:minimum|maximum|min|max|at\s+least|at\s+most|not\s+exceed\w*|not\s+(?:be\s+)?(?:less|more|greater|lower|higher)"
    r"|or\s+(?:less|more|lower|higher|greater)|limited\s+to|whichever)\b",
    re.IGNORECASE,
)


def rule_figure(rule_quote: str) -> bool:
    """Do the rule's verified words state a numeric limit: a figure with a unit (or a percent), or a bare number in a sentence
    with a limit word, outside references?"""
    from app import claims, numparse

    text = _without_references(rule_quote)
    if any(m.raw_unit and (m.raw_unit.strip() == "%" or claims.is_unit(m.raw_unit))
           for m in claims.extract_measurements(text)):  # fmt: skip
        return True
    return any(
        _LIMIT_WORD.search(sentence)
        and any(n.value is not None for n in numparse.find_numbers(sentence))
        for sentence in re.split(r"(?<=[.;!?])\s+", text)
    )


def paper_value(quote: str, deferred: bool) -> bool:
    """Does the paper quote give a value: a number outside references, not left open?"""
    from app import blank_markers, numparse

    if deferred or not quote or blank_markers.value_left_open(quote):
        return False
    return any(
        n.value is not None for n in numparse.find_numbers(_without_references(quote))
    )


def by_code(d: dict) -> str:
    """ "Pass" / "Fail" (a Pass or Fail by code as a person sees it), "calculated" (a calculation by code), or ""."""
    import aim_numeric_replay as R

    from app.aim_review import not_compared as NC

    if (NC._compare(d) or {}).get("result") == "calculated":
        return "calculated"
    return R.by_code(d)


def reason_key(d: dict, item: dict | None) -> str:
    """The key of `not_compared.REASONS` for a point code did not decide (its note, else `not_compared.reason`)."""
    from app.aim_review import not_compared as NC

    got = NC.of_note(d.get("code"))
    if got:
        for k, (_, words) in NC.REASONS.items():
            if words == got[1]:
                return k
    return NC.reason(d, item) or "?"


def review(conn, run: dict, files: Path, settings) -> tuple[Counter, list[dict]]:
    import aim_numeric_replay as R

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
    items = _items(body)
    paper = P.load_paper(conn, run["paper_document_id"], files)
    lines = R.lines_of(conn, run, items, paper, settings, True)
    RL.apply(lines, paper.pages)
    QC.mark(lines)
    NC.mark(lines, items)
    c, rows = Counter(), []
    for d in lines:
        c["points"] += 1
        src = str(d.get("source") or "")
        if src not in HELD:
            c[NOT_HELD] += 1
            continue
        c["held"] += 1
        item = items.get(str(d.get("item_id") or ""))
        rq = str((item or {}).get("rule_quote") or "")
        deferred = bool(d.get("deferred")) or bool(
            (NC._numbers(d) or {}).get("deferred")
        )
        if item is None or not rq:
            c["held, the rule's words are not stored with the point"] += 1
            if got_ := by_code(d):
                c["held, words not stored, by code " + got_] += 1
            continue
        if not rule_figure(rq):
            c["held, the rule states no numeric limit"] += 1
            continue
        if not paper_value(str(d.get("quote") or ""), deferred):
            c["held, the paper gives no value (blank, open or not quoted)"] += 1
            continue
        c["subset"] += 1
        got = by_code(d)
        key = "" if got else reason_key(d, item)
        if got:
            c["by code " + got] += 1
        else:
            c["reason " + key] += 1
        rows.append({"line": d.get("line_no"), "by_code": got, "reason": key})
    return c, rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("db", help="a COPY of the database, opened read-only")
    ap.add_argument(
        "--files",
        help="the folder the stored files are read from (default: the copy's folder)",
    )
    ap.add_argument(
        "--lines-out",
        help="write one JSON row per subset point (ids and results only) to this file",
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
    total, out = Counter(), []
    print(
        "review kind            points  not held  held  subset  Pass  Fail  calc  not compared"
    )
    for i, run in enumerate(runs, 1):
        kind = json.loads(run["identity_json"] or "{}").get("kind") or "?"
        c, rows = review(conn, dict(run), files, settings)
        total.update(c)
        out += [{"review": i, **r} for r in rows]
        decided = c["by code Pass"] + c["by code Fail"] + c["by code calculated"]
        print(f"{i:>6} {kind:<14} {c['points']:>7} {c[NOT_HELD]:>9} {c['held']:>5} {c['subset']:>7} {c['by code Pass']:>5}"
              f" {c['by code Fail']:>5} {c['by code calculated']:>5} {c['subset'] - decided:>13}")  # fmt: skip
    if not total["points"]:
        print("NOT MEASURED: no finished review in this library")
        return 1
    decided = (
        total["by code Pass"] + total["by code Fail"] + total["by code calculated"]
    )
    print(f"\ntotal, {len(runs)} finished reviews: {total['points']} points")
    print(f"  {total[NOT_HELD]} {NOT_HELD} (not a system miss)")
    print(f"  {total['held']} with a held rule book:")
    for k in (
        "held, the rule's words are not stored with the point",
        "held, the rule states no numeric limit",
        "held, the paper gives no value (blank, open or not quoted)",
    ):
        print(f"    {total[k]:>5} {k[6:]}")
    stored = ", ".join(
        f"{total['held, words not stored, by code ' + w]} {w}"
        for w in ("Pass", "Fail", "calculated")
    )
    print(
        f"          (of the points whose rule words are not stored, by code: {stored})"
    )
    print(
        f"    {total['subset']:>5} a numeric limit in the rule's verified words AND a value on the paper:"
    )
    print(f"          {decided} decided by code: {total['by code Pass']} Pass, {total['by code Fail']} Fail, "
          f"{total['by code calculated']} calculated (of {total['subset']})")  # fmt: skip
    print(f"          {total['subset'] - decided} not compared, by reason:")
    for k, (_, words) in NC.REASONS.items():
        if total["reason " + k]:
            print(f"            {total['reason ' + k]:>4} {k}: {words}")
    if total["reason ?"]:
        print(f"            {total['reason ?']:>4} ?: no reason recorded")
    if args.lines_out:
        Path(args.lines_out).write_text(json.dumps(out, indent=0), encoding="utf-8")
        print(f"\n{len(out)} subset rows written to {Path(args.lines_out).name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
