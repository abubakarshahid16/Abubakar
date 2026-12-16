"""COMPLETENESS IS A HARD RULE (owner, 15 Nov 2026, like "0 wrong"): ONE home that compares THREE counts for a paper's review:

  the points on the page      what `review_points_service.assemble` serves,
  the lines in the database   the AI review's stored lines, the rule check's sheet rows (and the removed ones a decision keeps), the
                              engineer's added points,
  the rows in each CRS file   read back from the workbook as BUILT (never from the builder's own number).

Team file: N = N, or the file is refused. Contractor file: it holds fewer rows by design (code-proven Fails and the engineer's own
words), so code checks M in the file + K not issued = N, with K split by reason. When anything differs the download is refused (409)
and the sentence says what is missing (which points by name and page, how many): never a silent short file.

The numbers on the first sheet of each file ("N points reviewed, N in this file") come from this module, never typed twice. The check
runs after every review ends (the result is stored with the run: `record_after_run`) and again at every download.

No model, no network; reads only (the stored result is the one write). No document text is logged: counts and ids only.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import UTC, datetime
from io import BytesIO

from openpyxl import load_workbook

from . import ai_text_whole
from . import review_point_decisions as decisions_mod
from .db import connect

log = logging.getLogger(__name__)
LIST_AT_MOST = 10
CUT_MARK = "…"  # the visible mark of a shortened cell: one literal, checked here whatever a builder writes
#: The reasons a point is not in the contractor file, in the contractor's words (they are printed on the contractor file's first sheet:
#: FTU-16, no internal words there). Each point is counted under exactly ONE reason, so a removed point is counted once.
REASON_REMOVED = "removed"
REASON_NO_WORDING = "kept, with no comment written for the contractor"
REASON_NOT_DECIDED = "not decided yet"
#: owner on PR #1872: a line the AI thought does not apply and the engineer confirmed (contractor words)
REASON_NOT_APPLICABLE = "does not apply"
REASON_ORDER = (REASON_NOT_DECIDED, REASON_NO_WORDING, REASON_NOT_APPLICABLE, REASON_REMOVED)


#: FTU-1: the sentence of a CRS asked for a paper with no finished review (the download answers 409 with it, never an empty file)
NOT_REVIEWED = "This paper has not been reviewed yet; start a review first."
#: FTU-17: the same, when the paper's latest review was cancelled (the check route says it too, never "Complete")
CANCELLED_NOT_REVIEWED = "This paper has no finished review: its latest review was cancelled; start a review again."


def latest_cancelled(paper_id: str, runs_used=()) -> str | None:
    """FTU-17: the start date of the paper's NEWEST review run when that run was cancelled and is newer than every run a file holds
    (`runs_used`); None otherwise. Read from the stored runs only."""
    from . import aim_review_store

    conn = connect()
    at = "COALESCE(started_at, created_at)"
    row = conn.execute(  # a general review run (order 14) is not one of this file's runs
        f"SELECT r.id, r.status, {at} AS at FROM review_runs r WHERE r.submittal_document_id = ?"
        f"{aim_review_store.exclude(conn)} ORDER BY {at} DESC LIMIT 1",
        (paper_id,),
    ).fetchone()
    used = [r for r in runs_used if r]
    if not row or row["status"] != "cancelled" or row["id"] in used:
        return None
    marks = ",".join("?" for _ in used)
    last = (
        conn.execute(f"SELECT MAX({at}) FROM review_runs WHERE id IN ({marks})", used).fetchone()[0]
        if used
        else None
    )
    if last and str(row["at"] or "") <= str(last):
        return None
    return str(row["at"] or "")[:10] or "date not recorded"


def cancelled_line(paper_id: str, facts: dict) -> list[str]:
    """FTU-17: the first sheet's line of a file whose paper's latest review was cancelled ([] when it was not)."""
    at = latest_cancelled(paper_id, (facts.get("rc_run"), facts.get("ai_run")))
    return (
        [f"Review cancelled: the latest review of this paper (started {at}) was cancelled; this file holds the last finished review."]
        if at
        else []
    )


def not_reviewed(raw: list[dict], facts: dict) -> bool:
    """FTU-1: no finished review and no point on the page (an engineer's added point is one): nothing to put in a CRS file."""
    return not (facts.get("rc_run") or facts.get("ai_run") or raw)


def not_reviewed_report(paper_id: str, copy: str = "") -> dict:
    """FTU-17: the report of a paper with no finished review: "not reviewed" (or "cancelled"), never "Complete"."""
    sentence = CANCELLED_NOT_REVIEWED if latest_cancelled(paper_id) else NOT_REVIEWED
    return {"ok": False, "sentence": sentence, "missing": [], "not_reviewed": True, **({"copy": copy} if copy else {})}


class Incomplete(Exception):
    """The three counts differ: the file is not given out. `.report` holds the numbers; `str()` is the plain sentence."""

    def __init__(self, report: dict):
        super().__init__(report["sentence"])
        self.report = report


# ------------------------------------------------------------------------------------------------ the one statement


def team_statement(n: int, comments: int | None = None, split: dict | None = None) -> str:
    """Sheet 1's count line. With `split` (`review_split`, the ONE count, from the sheet's own partition): exactly how many points
    were raised as a finding or a question, and every other group by its name and count (order 14 W-C5); never "reviewed" for all."""
    as_comments = f", as {comments} comments" if comments is not None else ""
    if not split:
        return f"{n} points reviewed, {n} in this file{as_comments}"
    parts = [
        f"{split['raised']} raised as a finding or a question (a question compares nothing: the sheet What was not checked "
        "counts what was not compared)",
        *(f"{k} {label}" for label, k in split["other"].items() if k),
    ]
    return f"{n} points in this review, {n} in this file{as_comments}: " + "; ".join(parts)


NOT_REVIEWED_WORDS = "not reviewed (a part of the review that did not run)"
NOT_CHECKED_WORDS = "not checked (rule book not held)"
TO_CONFIRM_WORDS = "to confirm 'does not apply'"
REMOVED_WORDS = "removed by an engineer"
MET_IN_COMMENT_WORDS = "met, listed inside a comment with a question"


def _group_words(kind: str) -> str:
    """A group of the sheet Not a comment (or a set-apart kind) in the words of the count line."""
    from . import crs_ai_words as words

    return {
        words.KIND_NOT_REVIEWED: NOT_REVIEWED_WORDS,
        words.KIND_NOT_HELD: NOT_CHECKED_WORDS,
        words.KIND_COVERAGE: "coverage notes",
        words.KIND_NOTHING_TO_CHANGE: "checked, nothing to change",
        words.KIND_MET_NOT_CONFIRMED: "AI says met, not confirmed (engineer to tick)",
        words.KIND_NOT_APPLICABLE: "does not apply",
        words.KIND_UNAPPROVED: "rule not yet approved",
        words.KIND_NOT_CHECKED_HERE: "not checked on this paper",
    }.get(kind, kind)


def review_split(raw: list[dict]) -> dict:
    """THE count of the page's points by what happened to them, from the SAME partition the sheets use (order 14 W-C5; review of PR
    #1890: "raised" counted met, does-not-apply and coverage points too). {"raised": the points of the sheet CRS's comments that
    are findings or questions (ranks 1-4), "other": {group words: count}}: removed, to confirm "does not apply"
    (`crs_one.to_confirm`), each kind of the sheet Not a comment (`crs_comments.set_aside`), the comment points that only mark a
    rule book not held, a met point inside a comment, a set-apart point inside a comment. Adds up to the page's points."""
    from . import crs_ai_words as words
    from . import crs_comments
    from . import review_points as rp

    kind_of = {i: kind for c, kind in crs_comments.set_aside(raw) for i in c["member_ids"]}
    other: dict[str, int] = {}
    raised = 0
    for p in raw:
        if (p.get("decision") or {}).get("state") == decisions_mod.REMOVE:
            label = REMOVED_WORDS
        elif p.get("rank") == 9:
            label = TO_CONFIRM_WORDS
        elif p["id"] in kind_of:
            label = _group_words(kind_of[p["id"]])
        elif rp._books_marked(p):
            label = NOT_CHECKED_WORDS
        elif p.get("rank") in (5, 6, 7):  # a met point grouped into a comment with a question: listed there, not raised
            label = MET_IN_COMMENT_WORDS
        elif p.get("rank") == 8:
            label = _group_words(p.get("other_kind") or words.KIND_NOT_APPLICABLE)
        else:
            raised += 1
            continue
        other[label] = other.get(label, 0) + 1
    return {"raised": raised, "other": other}


def contractor_statement(n: int, m: int, reasons: dict[str, int]) -> str:
    why = (
        "; ".join(f"{reasons[r]} {r}" for r in REASON_ORDER if reasons.get(r)) or "none"
    )
    return f"{n} points reviewed, {m} in this file, {n - m} not issued: {why}"


def contractor_split(raw: list[dict]) -> tuple[list[dict], dict[str, int]]:
    """(the points in the contractor file, K split by reason). M + sum(reasons) is always the number of points."""
    from . import crs_one

    mine, _withheld = crs_one.contractor_points(raw)
    ids = {id(p) for p in mine}
    reasons: Counter = Counter()
    for p in raw:
        if id(p) in ids:
            continue
        d = p.get("decision") or {}
        state = d.get("state")
        wanted = (
            p.get("source") == "added"
            or state == decisions_mod.EDIT
            or (p.get("rank") == 1 and state == decisions_mod.KEEP)
        )
        if state == decisions_mod.REMOVE:
            reasons[REASON_REMOVED] += 1
        elif state == decisions_mod.KEEP and p.get("rank") == 9:  # confirmed: does not apply
            reasons[REASON_NOT_APPLICABLE] += 1
        elif (
            wanted or state == decisions_mod.KEEP
        ):  # kept, but no words of the engineer's own to issue
            reasons[REASON_NO_WORDING] += 1
        else:
            reasons[REASON_NOT_DECIDED] += 1  # no decision yet (nothing else reaches here)
    return mine, dict(reasons)


# ------------------------------------------------------------------------------------------------ the database count


def rule_row_ids(run_id: str, paper_id: str, scope) -> dict[str, str]:
    """{point id: a plain label} of the rule check's rows for the paper as its own sheet builder returns them, plus the removed points
    whose row left the sheet but whose decision keeps them in the record: the ids a point of the page must carry, made without a point."""
    from . import main as main_mod
    from . import review as review_mod

    rows = main_mod._crs_content(
        run_id, scope, "internal", apply_point_decisions=False
    )[0]
    out: dict[str, str] = {}
    shown = set()
    for row in rows:
        shown.add(row.get("finding_id"))
        shown.update(row.get("finding_ids") or [])
        key = str(row.get("finding_id") or row.get("crs_row_key") or "")
        page = f", page {row['page_section']}" if row.get("page_section") else ""
        out[f"rc:{key}"] = f"a rule-check row{page}"
    for pid, d in decisions_mod.latest(paper_id).items():
        key = pid.removeprefix("rc:")
        if (
            pid.startswith("rc:")
            and d["state"] == decisions_mod.REMOVE
            and key not in shown
        ):
            finding = review_mod.get(key)
            if (
                finding
                and finding.get("review_run_id") == run_id
                and scope.may_read(finding["document_id"])
            ):
                out[pid] = "a removed rule-check point"
    return out


def database_lines(paper_id: str, scope, facts: dict) -> dict:
    """{"ai": lines of the AI run, "rule_check": rule rows, "added": the engineer's added points, "total": their sum, "ids": every
    point id the database says the page must carry, with a plain label}."""
    conn = connect()
    ids: dict[str, str] = {}
    ai = 0
    if facts.get("ai_run"):
        for r in conn.execute(
            "SELECT item_id, line_json FROM agent_review_line WHERE run_id = ?",
            (facts["ai_run"],),
        ):
            try:
                line = json.loads(r["line_json"] or "{}")
            except ValueError:
                line = {}
            page = f", page {line['paper_page']}" if line.get("paper_page") else ""
            ids[f"ai:{facts['ai_run']}:{r['item_id']}"] = (
                f"an AI line ({_clean(line.get('field')) or r['item_id']}{page})"
            )
            ai += 1
    rc_ids = (
        rule_row_ids(facts["rc_run"], paper_id, scope) if facts.get("rc_run") else {}
    )
    ids.update(rc_ids)
    added_rows = decisions_mod.added(paper_id)
    for r in added_rows:
        ids[f"add:{r['id']}"] = "a point the engineer added"
    return {
        "ai": ai,
        "rule_check": len(rc_ids),
        "added": len(added_rows),
        "total": ai + len(rc_ids) + len(added_rows),
        "ids": ids,
    }


def _clean(text) -> str:
    return " ".join(str(text or "").split())


# ------------------------------------------------------------------------------------------------ rows as built


def _table_rows(ws, first_header: str) -> list[list]:
    values = [list(r) for r in ws.iter_rows(values_only=True)]
    start = next((i for i, r in enumerate(values) if r and r[0] == first_header), None)
    if start is None:
        return []
    return [r for r in values[start + 1 :] if any(c is not None for c in r)]


def absent_sheets(data: bytes, copy: str) -> list[str]:
    """The sheets the count needs that the file lacks, each as a sentence: team, the Evidence and CRS sheets; contractor, its one sheet."""
    from . import crs_one

    need = (
        (crs_one.EVIDENCE_SHEET, crs_one.TEAM_SHEET)
        if copy == "team"
        else (crs_one.CONTRACTOR_SHEET,)
    )
    have = load_workbook(BytesIO(data), read_only=True).sheetnames
    return [f"the sheet {name} is missing" for name in need if name not in have]


def rows_in_file(data: bytes, copy: str) -> tuple[int, list[int]]:
    """(rows in the workbook as built, the point numbers found). Team: the sheet CRS and the sheet Removed (record); contractor:
    its one sheet."""
    from . import crs_one

    wb = load_workbook(BytesIO(data), read_only=False)
    if copy == "team":
        rows = _table_rows(wb[crs_one.EVIDENCE_SHEET], "No")
        return len(rows), [r[0] for r in rows if isinstance(r[0], int)]
    rows = _table_rows(wb[crs_one.CONTRACTOR_SHEET], "Item No")
    return len(rows), []


# ------------------------------------------------------------------------------------------------ no cut without a mark


def cut_report(data: bytes, raw: list[dict]) -> dict:
    """Every long cell of the team file against the point's own full text: {"marked": shortened cells with the mark AND their full text
    beside them, "problems": cells that differ from the full text without the mark, or marked without the full text beside them}."""
    from . import crs_one

    wb = load_workbook(BytesIO(data))
    ws = wb[crs_one.EVIDENCE_SHEET]
    values = [list(r) for r in ws.iter_rows(values_only=True)]
    start = next(i for i, r in enumerate(values) if r and r[0] == "No")
    head = values[start]
    col = {name: head.index(name) for name in crs_one.TEAM_COLUMNS}
    long_col = {
        "action": col["What the contractor must do"],
        "paper_shows": col["What the paper shows"],
        "requires": col["What the rule requires"],
        "reason": col["Reason"],
    }
    by_no = dict(enumerate(raw, start=1))
    marked, problems = 0, []
    for r in values[start + 1 :]:
        if not isinstance(r[0], int) or r[0] not in by_no:
            continue
        for key, full in crs_one.full_texts(by_no[r[0]]).items():
            cell = r[long_col[key]]
            shown = "" if cell is None else str(cell)
            want = crs_one._cell(full) if full else ""
            if (shown or "") == (want or ""):
                continue
            beside = str(r[col["Full text"]] or "")
            body = shown[:-1].rstrip() if shown.endswith(CUT_MARK) else None
            if body is None:
                problems.append(f"row {r[0]}: {key} is cut without the mark")
            elif (
                not str(want).startswith(body)
                or f"{key.replace('_', ' ')}: {full}" not in beside
            ):
                problems.append(
                    f"row {r[0]}: {key} has the mark but not its full text beside it"
                )
            else:
                marked += 1
    problems += _reasoning_cuts(head, values[start + 1 :], by_no)
    problems += words_dropped(values[start + 1 :], by_no)
    marked, problems = _comment_cuts(wb[crs_one.TEAM_SHEET], raw, marked, problems)
    return {"marked": marked, "problems": problems}


def _reasoning_cuts(head: list, rows: list, by_no: dict) -> list[str]:
    """The AI reviewer's reasoning cell is never shortened: each must equal the point's whole `ai_reasoning` (an empty cell for a point
    with none). A cell that differs is a cut, marked or not: the column has no Full text entry, so any difference is a problem."""
    from . import crs_one

    col, out = head.index(crs_one.REASONING_COLUMN), []
    for r in rows:
        if not isinstance(r[0], int) or r[0] not in by_no:
            continue
        want = crs_one._cell(by_no[r[0]].get("ai_reasoning")) or ""
        if str("" if r[col] is None else r[col]) != str(want):
            out.append(
                f"row {r[0]}: the AI reviewer's reasoning is shortened or changed"
            )
        elif words_left_out(by_no[r[0]], want):
            out.append(f"row {r[0]}: the AI reviewer's reasoning is not shown whole (cut without the mark)")
    return out


def words_dropped(rows: list, by_no: dict) -> list[str]:
    """A text dropped ENTIRELY is a cut too (completeness rule 3; order 14, review of PR #1890: 36 rows of a general review held only
    their kind while each stored line held words, and the counts still agreed). A row of a general review's line whose shown line
    (`_line`, after the viewer's guard) holds words must carry them somewhere in its cells; each row that does not is named."""
    out = []
    for r in rows:
        if not isinstance(r[0], int) or r[0] not in by_no:
            continue
        line = by_no[r[0]].get("_line") or {}
        said = ai_text_whole.tokens(ai_text_whole.plain_whole(line.get("text")))
        if not line.get("general") or not said:
            continue
        cells = ai_text_whole.tokens(" ".join(str(c) for c in r[1:] if c not in (None, "")))
        if not ai_text_whole.holds(cells, said[: ai_text_whole.PREFIX_WORDS]):
            out.append(f"row {r[0]}: the words of the AI line {line.get('item_id') or ''} are not in the file (the row holds only its kind)")
    return out


def words_left_out(point: dict, shown: str) -> int:
    """1 when the shown cell does not hold the line's STORED reasoning whole (only in-place marks allowed; order 14 W-C6): the cell is
    checked against what the AI said, not against the point's own copy of the cell. 0 for an empty cell (a field removed by design)."""
    line = point.get("_line") or {}
    return ai_text_whole.reasoning_left_out(line.get("reasoning"), shown) if shown and line.get("reasoning") else 0


def _comment_cuts(
    ws, raw: list[dict], marked: int, problems: list[str]
) -> tuple[int, list[str]]:
    """The same rule for the sheet CRS: each comment's long cells against the full text of its strongest point and its clauses."""
    from . import crs_comments, crs_editions, crs_one

    values = [list(r) for r in ws.iter_rows(values_only=True)]
    start = next(i for i, r in enumerate(values) if r and r[0] == "Comment")
    head = values[start]
    col = {name: head.index(name) for name in crs_one.COMMENT_COLUMNS}
    spots = {
        "action": col["What the contractor must do"],
        "paper_shows": col["What the paper shows"],
        "requires": col["What the rule requires"],
        "reason": col["Reason"],
        "clauses": col["Rule books and clauses"],
        # FTU-1: the Note is a long cell too: shortened only with the mark and its whole text beside it
        "note": col["Note"],
    }
    by_id = {p["id"]: p for p in raw}
    by_no = {c["number"]: c for c in crs_comments.group(raw)}
    # lane G: the book references carry the edition status the builder gave them
    editions = crs_editions.verdicts(raw)
    rcol = col[crs_one.REASONING_COLUMN]
    for r in values[start + 1 :]:
        if not isinstance(r[0], int) or r[0] not in by_no:
            continue
        want_r = crs_one._cell(by_no[r[0]]["strongest"].get("ai_reasoning")) or ""
        if str("" if r[rcol] is None else r[rcol]) != str(want_r):
            problems.append(
                f"comment {r[0]}: the AI reviewer's reasoning is shortened or changed"
            )
        elif words_left_out(by_no[r[0]]["strongest"], want_r):
            problems.append(f"comment {r[0]}: the AI reviewer's reasoning is not shown whole (cut without the mark)")
        texts = crs_one.comment_full_texts(by_no[r[0]], by_id, editions)
        for key, full in texts.items():
            shown = "" if r[spots[key]] is None else str(r[spots[key]])
            want = crs_one._cell(full) if full else ""
            if shown == (want or ""):
                continue
            body = shown[:-1].rstrip() if shown.endswith(CUT_MARK) else None
            beside = str(r[col["Full text"]] or "")
            if body is None:
                problems.append(f"comment {r[0]}: {key} is cut without the mark")
            elif (
                not str(want).startswith(body)
                or f"{key.replace('_', ' ')}: {full}" not in beside
            ):
                problems.append(
                    f"comment {r[0]}: {key} has the mark but not its full text beside it"
                )
            else:
                marked += 1
    return marked, problems


# ------------------------------------------------------------------------------------------------ the check


def _named(p: dict) -> str:
    page = f", page {p['page']}" if p.get("page") else ""
    return f"{p.get('name') or 'a point'}{page}"


def sentence_of(report: dict) -> str:
    unchecked = f" Not checked: {report['stored_text_unchecked']}." if report.get("stored_text_unchecked") else ""
    if report["ok"]:
        return "Complete: the page, the database and the file agree." + unchecked
    parts = [
        f"This CRS file is not complete and was not given out: the page has {report['page']} points, "
        f"the database holds {report['database']['total']} lines, the file accounts for {report['accounted']}."
    ]
    miss = report["missing"]
    if miss:
        shown = "; ".join(miss[:LIST_AT_MOST])
        more = (
            f" and {len(miss) - LIST_AT_MOST} more" if len(miss) > LIST_AT_MOST else ""
        )
        parts.append(f"Missing: {shown}{more}.")
    return " ".join(parts) + unchecked


def _comment_accounting(data: bytes, raw: list[dict]) -> list[str]:
    """The sheet CRS must hold every comment of the one grouping function and the sheet "Not a comment" every field that carries no
    finding (order 14 lane B); their Points columns plus the removed points must add up to every point of the page."""
    from . import crs_comments, crs_one

    wb = load_workbook(BytesIO(data))
    groups, aside = crs_comments.group(raw), crs_comments.set_aside(raw)
    removed = sum(1 for p in raw if (p.get("decision") or {}).get("state") == decisions_mod.REMOVE)
    # owner on PR #1872: the lines the AI thinks do not apply are their own sheet, one row and one point each
    to_confirm = len(crs_one.to_confirm(raw))
    out, points = [], 0
    for sheet, first, want, what in (
        (crs_one.TEAM_SHEET, "Comment", len(groups), "comments"),
        (crs_one.NOT_A_COMMENT_SHEET, "Field or item", len(aside), "fields that are not comments"),
        (crs_one.NA_SHEET, "No on the sheet Evidence", to_confirm, "lines the AI thinks do not apply"),
    ):
        if sheet not in wb.sheetnames:
            if want or sheet != crs_one.NA_SHEET:  # the section's sheet is needed only when it has lines
                out.append(f"the sheet {sheet} is missing")
            continue
        ws = wb[sheet]
        rows = _table_rows(ws, first)
        head = next(list(r) for r in ws.iter_rows(values_only=True) if r and r[0] == first)
        points += sum(int(r[head.index("Points")] or 0) for r in rows) if "Points" in head else len(rows)
        if len(rows) != want:
            out.append(f"the sheet {sheet} has {len(rows)} rows, the grouping has {want} {what}")
    if points + removed != len(raw):
        out.append(
            f"the comments ({points} points with the fields that are not comments and the lines the AI thinks do not apply) and the "
            f"{removed} removed points do not add up "
            f"to the {len(raw)} points of the page"
        )
    return out


def verify(
    paper_id: str,
    scope,
    copy: str,
    data: bytes,
    listing: dict,
    raw: list[dict],
    facts: dict,
) -> dict:
    """The report for one built file. `ok` only when page == database == the file's own count (team), or M + K == page == database
    (contractor)."""
    db = database_lines(paper_id, scope, facts)
    page = listing["of"]
    # R101: a file missing a whole sheet is refused with a sentence (409), never a KeyError (500)
    absent = absent_sheets(data, copy)
    in_file, numbers = rows_in_file(data, copy) if not absent else (0, [])
    missing: list[str] = list(absent)
    if copy == "team":
        accounted = in_file
        present = set(numbers)
        missing += [_named(p) for n, p in enumerate(raw, start=1) if n not in present]
    else:
        mine, reasons = contractor_split(raw)
        accounted = in_file + sum(reasons.values())
        if in_file != len(mine):
            missing += [f"{len(mine) - in_file} row(s) of the contractor file"]
    on_page = {p["id"]: p for p in raw}
    missing += [
        f"{label} is stored but not on the page"
        for pid, label in db["ids"].items()
        if pid not in on_page
    ]
    missing += [
        f"{_named(p)} is on the page but not in the database"
        for pid, p in on_page.items()
        if pid not in db["ids"]
    ]
    if copy == "team" and not absent:
        missing += _comment_accounting(data, raw)
    cuts = (
        cut_report(data, raw)
        if copy == "team" and not absent
        else {"marked": 0, "problems": []}
    )
    missing += cuts["problems"]
    # order 14 W-C6: an AI text cut BEFORE the file (when the line was stored) is invisible to the file's own cells: checked
    # against the run's record of what the AI sent
    stored = ai_text_whole.check(facts.get("ai_run"))
    stored_cuts = stored["problems"]
    missing += stored_cuts
    ok = page == db["total"] == accounted and not missing
    report = {
        "ok": ok,
        "copy": copy,
        "page": page,
        "database": {k: v for k, v in db.items() if k != "ids"},
        "rows_in_file": in_file,
        "accounted": accounted,
        "missing": missing,
        "cut_cells_marked": cuts["marked"],
        "cut_problems": len(cuts["problems"]) + len(stored_cuts),
        "checked_at": datetime.now(UTC).isoformat(timespec="seconds"),
        # a run that keeps no record of what the AI sent: its lines could not be checked for a cut before storage, and the check SAYS so
        "stored_text_unchecked": stored["unchecked"],
    }
    report["sentence"] = sentence_of(report)
    return report


def checked_files(paper_id: str, scope) -> dict:
    """Both files built ONCE, each checked: {"team": (bytes, report), "contractor": (bytes, report)}. Reads only."""
    from . import crs_one
    from . import review_points_service as svc

    listing, raw, facts = svc.export_listing(paper_id, scope)
    out = {}
    for copy, build in (
        ("team", crs_one.build_team),
        ("contractor", crs_one.build_contractor),
    ):
        try:
            data = build(paper_id, scope, listing_raw=(listing, raw, facts))
        except crs_one.NoContractorCopy as exc:  # a paper the COMPANY issued has no contractor file: the check says so, never "Complete"
            out[copy] = (b"", {**out["team"][1], "ok": False, "copy": copy, "rows_in_file": 0, "accounted": 0, "missing": [],
                               "cut_cells_marked": 0, "cut_problems": 0, "sentence": str(exc)})  # fmt: skip
            continue
        report = verify(paper_id, scope, copy, data, listing, raw, facts)
        if not_reviewed(raw, facts):  # FTU-17: nothing was reviewed: said so, never "Complete" (the download refuses it, 409)
            report = {**report, **not_reviewed_report(paper_id)}
        out[copy] = (data, report)
    return out


def file_or_refuse(paper_id: str, scope, copy: str, **build_kw) -> bytes:
    """The file for a download, or `Incomplete` (the caller answers 409 with the sentence)."""
    from . import crs_one
    from . import review_points_service as svc

    listing, raw, facts = svc.export_listing(paper_id, scope)
    # FTU-1: no finished review and no point on the page (an engineer's added point is one), so nothing to put in a CRS file
    if not_reviewed(raw, facts):
        raise Incomplete(not_reviewed_report(paper_id))
    build = crs_one.build_team if copy == "team" else crs_one.build_contractor
    data = build(paper_id, scope, listing_raw=(listing, raw, facts), **build_kw)
    report = verify(paper_id, scope, copy, data, listing, raw, facts)
    if not report["ok"]:
        raise Incomplete(report)
    return data


# ------------------------------------------------------------------------------------------------ the older stored files


OLDER_LIST_AT_MOST = 8


def _older_expected(conn, run_id: str, copy: str) -> int:
    """How many rows the stored file of this run's AI review should hold, by the exporter's OWN selection (`crs_ai_workbook`:
    `ordered_item_lines`, `other_lines`, `contractor_rows`; no second rule): internal = item rows + the other lines (the Evidence
    sheet's rows); contractor = what its selection issues (nothing for a general review, whose contractor copies are empty by design)."""
    if copy == "contractor" and conn.execute("SELECT 1 FROM agent_review_general WHERE run_id = ?", (run_id,)).fetchone():
        return 0
    from . import crs_ai_workbook
    from .review_points_service import stored_lines

    lines = stored_lines(conn, run_id)  # the one reading every CRS uses (order 14)
    items = crs_ai_workbook.ordered_item_lines(lines)
    if copy != "contractor":
        return len(items) + len(crs_ai_workbook.other_lines(lines))
    kind = conn.execute("SELECT paper_kind FROM agent_review_run WHERE run_id = ?", (run_id,)).fetchone()
    return len(crs_ai_workbook.contractor_rows(lines, kind["paper_kind"] if kind else None))


def _older_listed(wb) -> int | None:
    """The rows of an older run file's sheet CRS plus its sheet of the other lines (today's "Not a comment", before order 14 "Not
    reviewed or not applicable"), without the rows of rule books not held (they are not lines); None when the file has neither."""
    from . import crs_ai_words as words

    other = next((n for n in (words.NOT_A_COMMENT_SHEET, words.OTHER_SHEET) if n in wb.sheetnames), None)
    if "CRS" not in wb.sheetnames or other is None:
        return None
    crs = _table_rows(wb["CRS"], "Item No")
    rest = [r for r in _table_rows(wb[other], "Item No") if len(r) < 5 or r[4] != words.KIND_NOT_HELD]
    return len(crs) + len(rest)


def older_report(run_id: str, copy: str, data: bytes) -> dict:
    """The check of ONE stored file of an AI run (`copy`: internal | contractor): the rows read back from the workbook as stored against the
    AI lines of THAT run in the database. The stored file holds the AI review's lines only, by design; it is not the paper's CRS."""
    from . import crs_one

    wb = load_workbook(BytesIO(data), read_only=False)
    sheet, first = (crs_one.CONTRACTOR_SHEET, "Item No") if copy == "contractor" else (crs_one.EVIDENCE_SHEET, "Item No")
    if sheet not in wb.sheetnames:  # a file from before this layout: its rows cannot be compared, so it is not given out as complete
        return {
            "ok": False, "copy": copy, "ai_lines": None, "expected": None, "rows_in_file": None, "missing": [],
            "sentence": "This older CRS file was written before the completeness check and its rows cannot be compared with the lines of its run, "
            "so it was not given out. Use the one CRS of the paper.",
        }
    rows = _table_rows(wb[sheet], first)
    found = {r[0] for r in rows if isinstance(r[0], int)}
    conn = connect()
    expected = _older_expected(conn, run_id, copy)
    ai_lines = conn.execute("SELECT COUNT(*) FROM agent_review_line WHERE run_id = ?", (run_id,)).fetchone()[0]
    missing = [] if copy == "contractor" else [f"item {n}" for n in sorted(set(range(1, expected + 1)) - found)]
    general = conn.execute("SELECT 1 FROM agent_review_general WHERE run_id = ?", (run_id,)).fetchone()
    if copy != "contractor" and not general:  # R91: the sheet CRS and the sheet of the other lines hold every line too (the AI run file)
        listed = _older_listed(wb)
        if listed is None:  # R94: the Evidence layout always has both sheets; one missing is not complete
            missing.append("the sheet CRS or the sheet of the other lines is missing")
        elif listed != ai_lines:
            missing.append(f"the sheets CRS and Not a comment hold {listed} row(s) for the {ai_lines} line(s) of the run")
    ok = len(rows) == expected and not missing
    sentence = "Complete: the older file holds every line of its run."
    if not ok:
        shown = "; ".join(missing[:OLDER_LIST_AT_MOST]) + (f" and {len(missing) - OLDER_LIST_AT_MOST} more" if len(missing) > OLDER_LIST_AT_MOST else "")
        sentence = (
            f"This older CRS file is not complete and was not given out: its run holds {expected} line(s) for this copy, the file holds "
            f"{len(rows)} row(s)." + (f" Missing: {shown}." if shown else "") + " Use the one CRS of the paper."
        )
    return {"ok": ok, "copy": copy, "ai_lines": ai_lines, "expected": expected, "rows_in_file": len(rows), "missing": missing, "sentence": sentence}


def older_file_or_refuse(run_id: str, copy: str, path) -> None:
    """The stored file of an AI run for a download: returns when its rows equal its run's lines, else `Incomplete` (409 with the sentence)."""
    from pathlib import Path

    report = older_report(run_id, copy, Path(path).read_bytes())
    if not report["ok"]:
        raise Incomplete(report)


def older_counts(run_id: str, paper_id: str, scope) -> dict:
    """What the page says under an Older files button: the AI review's lines of this run and the paper's complete CRS points (None when
    that cannot be read: null renders as nothing, never 0)."""
    from . import review_points_service as svc

    ai = connect().execute("SELECT COUNT(*) FROM agent_review_line WHERE run_id = ?", (run_id,)).fetchone()[0]
    try:
        points = int(svc.export_listing(paper_id, scope)[0]["of"])
    except Exception:  # a count that cannot be read is not a number
        log.warning("older files: the paper's points could not be read")
        points = None
    return {"run_id": run_id, "ai_lines": ai or None, "paper_points": points}


# ------------------------------------------------------------------------------------------------ stored with the run


def ensure_schema(conn=None) -> None:
    conn = conn or connect()
    with conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS crs_completeness (run_id TEXT PRIMARY KEY, paper_id TEXT, checked_at TEXT, ok INTEGER,"
            " page INTEGER, database_lines INTEGER, team_rows INTEGER, contractor_rows INTEGER, detail_json TEXT)"
        )


def record_after_run(run_id: str) -> dict | None:
    """After a review ends: check both files and store the result with the run. Never fails the run (a failure is logged by type and
    the stored result says "not checked"); None when the run has no paper."""
    from . import access

    try:
        row = (
            connect()
            .execute(
                "SELECT submittal_document_id FROM review_runs WHERE id = ?", (run_id,)
            )
            .fetchone()
        )
        if row is None:
            return None
        paper = row["submittal_document_id"]
        got = checked_files(paper, access.unrestricted_scope())
        team, contractor = got["team"][1], got["contractor"][1]
        ensure_schema()
        with connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO crs_completeness VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    run_id, paper, team["checked_at"], int(team["ok"] and contractor["ok"]), team["page"],
                    team["database"]["total"], team["rows_in_file"], contractor["rows_in_file"],
                    json.dumps({"team": team, "contractor": contractor}),
                ),
            )  # fmt: skip
        if not (team["ok"] and contractor["ok"]):
            log.error(
                "crs completeness: run %s differs (page %s, database %s)",
                run_id,
                team["page"],
                team["database"]["total"],
            )
        return {"team": team, "contractor": contractor}
    except Exception as exc:  # noqa: BLE001 - logged by type; a failed check never fails the review
        log.warning(
            "crs completeness: the check could not run (%s)", type(exc).__name__
        )
        return None


def stored(run_id: str | None) -> dict | None:
    """The result stored with a run, for the page: {"ok", "page", "database", "team_rows", "contractor_rows", "missing", "sentence",
    "checked_at"}; None when the run has none (a run from before the check, or a check that could not run): the page then says nothing."""
    if not run_id:
        return None
    try:
        row = (
            connect()
            .execute(
                "SELECT ok, page, database_lines, team_rows, contractor_rows, detail_json, checked_at FROM crs_completeness WHERE run_id = ?",
                (run_id,),
            )
            .fetchone()
        )
    except Exception as exc:  # noqa: BLE001 - logged by type; no table yet means no stored result
        log.debug("crs completeness: no stored result (%s)", type(exc).__name__)
        return None
    if row is None:
        return None
    detail = json.loads(row["detail_json"] or "{}")
    missing = list(
        dict.fromkeys(
            [
                *(detail.get("team") or {}).get("missing", []),
                *(detail.get("contractor") or {}).get("missing", []),
            ]
        )
    )
    bad = [
        (detail.get(c) or {}).get("sentence")
        for c in ("team", "contractor")
        if not (detail.get(c) or {}).get("ok", True)
    ]
    return {
        "ok": bool(row["ok"]), "page": row["page"], "database": row["database_lines"], "team_rows": row["team_rows"],
        "contractor_rows": row["contractor_rows"], "missing": missing, "sentence": (bad or [None])[0], "checked_at": row["checked_at"],
    }  # fmt: skip


def stored_latest(*run_ids: str | None) -> dict | None:
    """The newest stored result among a paper's runs (each check covers the whole paper at the time it ran)."""
    got = [r for r in (stored(i) for i in run_ids) if r]
    return max(got, key=lambda r: r["checked_at"]) if got else None
