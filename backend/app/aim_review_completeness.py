"""COMPLETENESS IS A HARD RULE, for the general review's file (order 14, piece C; owner, 15 Nov 2026).

Three counts of ONE general run are compared, and the file is refused when they differ:
  page       the points the page serves (`aim_review_view.build`),
  database   the lines stored for the run (a separate `COUNT(*)` on `aim_lines`),
  file rows  the rows on the sheet "All points" of the workbook AS BUILT, read back from the bytes (never the builder's own number);
and the comments the page serves = the rows on the sheet "Comments", the confirmations = the rows on the sheet "To confirm" (a
review signed before the one definition of issued: "Confirmations (not sent)"; `aim_review_view.comments_and_confirmations`), and
the first sheet's one sentence of what goes to the contractor is read back against `aim_review_contractor.counts_of` (M + K = N,
rows = comments + please-confirm questions), and every sent line is in exactly one comment or
confirmation (its "Lines" cell, read back): comment lines + confirmation lines = sent lines.
Also read back: every sheet carries the mark, the first sheet states "N points reviewed, N in this file", a cell cut on "Comments" is
cut only with `crs_completeness.CUT_MARK` and is whole on "All points", and "All points" holds every text whole.

It runs after every review ends (`record_after_run`, the result is stored with the run) and again at every download
(`file_or_refuse`: a difference raises `crs_completeness.Incomplete`, the route answers 409 with the sentence). Counts, line numbers and
pages only: no document text is logged or put in a sentence. No model, no network.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from io import BytesIO

from openpyxl import load_workbook

from . import (
    ai_words,
    aim_review_gate,
    aim_review_sheet,
    aim_review_store,
    aim_review_view,
    aim_round2_sheet,
)
from .crs_completeness import CUT_MARK, Incomplete, team_statement
from .crs_export import safe_cell_text
from .db import connect

log = logging.getLogger(__name__)
LIST_AT_MOST = 10

#: Three counts of 0 compare nothing (REVIEW.md: "0 == 0 is not a pass"; H's one-real-file pass, 27 Nov 2026, R5: a review that stopped
#: before reading the paper said "all three agree"). Such a run has no file to give out, so it is refused, in these words.
NOTHING_TO_COMPARE = (
    "Nothing to compare: this review has no points (it stopped before reading the paper, or found nothing to check), so there is no "
    "file to give out."
)

__all__ = ["Incomplete", "file_or_refuse", "record_after_run", "report_for", "verify"]


def _table(wb, sheet: str) -> list[list]:
    """The data rows of one table sheet as built: the rows under the header whose first cell is "No."."""
    if sheet not in wb.sheetnames:
        return []
    values = [list(r) for r in wb[sheet].iter_rows(values_only=True)]
    start = next(
        (
            i
            for i, r in enumerate(values)
            if r and r[0] == aim_review_sheet.FIRST_HEADER
        ),
        None,
    )
    if start is None:
        return []
    return [r for r in values[start + 1 :] if any(c is not None for c in r)]


def _database_lines(conn, run_id: str) -> list[dict]:
    """The stored lines by a query of their own (not the view's): the database side of the comparison. `cited` marks the stored
    placeholder of a cited book not held (`aim_review_to_confirm.placeholder`, read from the stored note)."""
    from .aim_review_to_confirm import placeholder

    rows = conn.execute(
        f"SELECT line_no, item_id, page, code_note FROM {aim_review_store.LINES} WHERE run_id = ? ORDER BY line_no",
        (run_id,),
    ).fetchall()
    return [
        {
            "n": i,
            "item": r["item_id"],
            "page": r["page"],
            "cited": placeholder({"code_note": r["code_note"]}),
        }
        for i, r in enumerate(rows, 1)
    ]


def _cited_apart(db_lines: list[dict], view: dict) -> tuple[list[dict], list[str]]:
    """(the database lines that are points, problems). A review under `aim_review_to_confirm.RULE` lists each stored placeholder of
    a cited book not held on its first sheet instead of counting it as a point: the database's placeholders and the page's list
    must be the same lines; any other review counts every line (its `cited_not_held` is None)."""
    listed = view.get("cited_not_held")
    if listed is None:
        return db_lines, []
    want = sorted(c["n"] for c in listed)
    held = sorted(ln["n"] for ln in db_lines if ln["cited"])
    problems = (
        []
        if want == held
        else [
            f"the page lists {len(want)} cited books not held, the database holds {len(held)} such lines"
        ]
    )
    return [ln for ln in db_lines if ln["n"] not in set(held)], problems


def _named(line: dict) -> str:
    page = f", page {line['page']}" if line.get("page") else ""
    return f"point {line['n']}{' (' + str(line['item']) + ')' if line.get('item') else ''}{page}"


def _text(cell) -> str:
    return "" if cell is None else str(cell)


def _cut_check(
    comments_rows: list[list], view: dict, part: str = "comments"
) -> tuple[int, list[str]]:
    """(cells cut with the mark, problems). A Comments row is ONE comment (a Confirmations row ONE confirmation, `part`): its cell
    must equal that comment's text on the page, or be it cut with the mark and a note naming where each place's full text stands."""
    by_n = {c["n"]: c for c in view.get(part) or []}
    marked, problems = 0, []
    for r in comments_rows:
        n = r[0]
        if n not in by_n:
            problems.append(f"comment {n} is not a comment of the page")
            continue
        for col, name in (
            ("Comment", "comment"),
            ("Quote", "quote"),
            ("Paper says", "paper_says"),
            ("We ask", "we_ask"),
        ):  # columns found by their header, never by a number
            cell = _text(r[aim_review_sheet.comment_headers(view).index(col)])
            whole = safe_cell_text(by_n[n].get(name) or "")
            if cell == whole:
                continue
            if (
                cell.endswith(CUT_MARK)
                and whole.startswith(cell[:-1])
                and _text(r[aim_review_sheet.comment_headers(view).index("Note")])
            ):
                marked += 1
            else:
                problems.append(
                    f"the {name} of comment {n} is cut without the mark or without its full text beside it"
                )
    return marked, problems


def _lines_check(comments_rows: list[list], view: dict) -> list[str]:
    """Every SENT line belongs to exactly one comment or confirmation: the "Lines" cells of the file (rows of both sheets), read
    back, cover the page's sent lines once each and nothing else."""
    from . import aim_review, aim_review_to_confirm

    by_n = {p["n"]: p for p in view["points"]}
    asked = [
        n
        for c in view.get("confirmations") or []
        if c.get("to_confirm")
        for n in c["lines"]
    ]
    sent = sorted(
        {p["n"] for p in view["points"] if aim_review.sendable(p)} | set(asked)
    )
    covered: list[int] = []
    for r in comments_rows:
        cell = _text(r[aim_review_sheet.comment_headers(view).index("Lines")])
        covered += [int(x) for x in cell.replace(" ", "").split(",") if x.isdigit()]
    # a group held because the checker removed one of its points waits for its own reason (`aim_review_to_confirm.CHECKER`)
    removed = {n for c in view.get("confirmations") or [] if c.get("to_confirm") == aim_review_to_confirm.CHECKER for n in c["lines"]}  # fmt: skip
    problems = [
        f"line {n} is to confirm but is no point the AI alone read as not applying or as met"
        for n in asked
        if n not in removed
        and (n not in by_n or not aim_review_to_confirm.kind(by_n[n]))
    ][:LIST_AT_MOST]
    twice = sorted({n for n in covered if covered.count(n) > 1})
    if twice:
        problems.append(f"lines {twice[:LIST_AT_MOST]} are in more than one comment")
    if sorted(set(covered)) != sent:
        missing = sorted(set(sent) - set(covered))
        extra = sorted(set(covered) - set(sent))
        problems.append(
            f"the comments cover {len(set(covered))} lines, the page sends {len(sent)}"
            + (f"; not in any comment: {missing[:LIST_AT_MOST]}" if missing else "")
            + (
                f"; not sent lines in a comment: {extra[:LIST_AT_MOST]}"
                if extra
                else ""
            )
        )
    return problems


def _row_problems(
    view: dict, wb, comments_rows: list[list], points_rows: list[list]
) -> list[str]:
    mark = aim_review_gate.AI_MARK
    problems = [f"the sheet {s} does not carry the mark" for s in aim_review_sheet.sheets(view)
                if s not in wb.sheetnames or wb[s].cell(row=1, column=1).value != mark]  # fmt: skip
    status_at = aim_review_sheet.comment_headers(view).index("Status")
    point_status_at = aim_review_sheet.POINT_HEADERS.index("Status")
    if (
        any(r[status_at] != mark for r in comments_rows)
        or any(r[point_status_at] != mark for r in points_rows)
    ):  # the "Status" cell, found by its header (comments_rows: Comments and Confirmations)
        problems.append("a row does not carry the mark")
    first = (
        wb[aim_review_sheet.SUMMARY]
        if aim_review_sheet.SUMMARY in wb.sheetnames
        else None
    )
    statement = team_statement(view["counts"]["points"], view["counts"]["comments"])
    # what goes to the contractor: the one sentence of every file and the page (`aim_review_contractor.issued_statement`), or a
    # review signed before it: the older `sent_statement`
    sent = aim_review_sheet.issued_line(view)
    cells = (
        [_text(c) for r in first.iter_rows(values_only=True) for c in r]
        if first is not None
        else []
    )
    if not any(statement in c for c in cells) or not any(sent in c for c in cells):
        problems.append("the first sheet does not state the counts")
    elif aim_review_sheet.issued_on(view):
        problems += _issued_check(view, cells)
    problems += _first_sheet_lines(view, cells)
    by_n = {p["n"]: p for p in view["points"]}
    for r in (
        points_rows
    ):  # All points holds every text whole: its cell is the page's own text
        p = by_n.get(r[0]) if isinstance(r[0], int) else None
        if p is not None and (
            _text(r[aim_review_sheet.POINT_HEADERS.index("Comment")])
            != safe_cell_text(p["comment"])
            or _text(r[aim_review_sheet.POINT_HEADERS.index("Quote")])
            != safe_cell_text(p["quote"])
        ):
            problems.append(
                f"the text of point {r[0]} is cut on the sheet {aim_review_sheet.ALL_POINTS}"
            )
    return problems


def _issued_check(view: dict, cells: list[str]) -> list[str]:
    """The one sentence of what goes to the contractor, READ BACK from the first sheet (`aim_review_contractor.parse_issued`): M + K =
    N, the reasons add up to K, N is the page's points, and the rows are the comments plus the please-confirm questions the client
    sheet and the contractor copy carry (`aim_review_contractor.counts_of`)."""
    from . import aim_review_contractor as C

    got = next((x for c in cells if (x := C.parse_issued(c)) is not None), None)
    want = C.counts_of(view)
    if got is None:
        return ["the first sheet does not state what goes to the contractor"]
    if not (
        got["points"] == view["counts"]["points"] == want["points"]
        and got["in_file"] + got["not_issued"] == got["points"]
        and got["reasons_sum"] == got["not_issued"]
        and (got["in_file"], got["rows"], got["comments"], got["confirmations"])
        == (want["in_file"], want["rows"], want["comments"], want["confirmations"])
        and got["rows"] == got["comments"] + got["confirmations"]
    ):
        return [
            f"the first sheet says {got['rows']} rows and {got['in_file']} points for the contractor; the review has "
            f"{want['rows']} rows covering {want['in_file']} points"
        ]
    return []


def _first_sheet_lines(view: dict, cells: list[str]) -> list[str]:
    """Each line the first sheet must add (`aim_review_to_confirm.first_sheet`: every cited book not held, the counts to confirm)
    stands there as often as the page has it."""
    from collections import Counter

    from .aim_review_to_confirm import first_sheet

    want = Counter(words for _label, words in first_sheet(view, team=True))
    return [
        f"the first sheet does not say: {words.split(':', 1)[0]} ({n - cells.count(words)} missing)"
        for words, n in want.items()
        if cells.count(words) < n
    ]


def _sentence(rep: dict) -> str:
    parts = [
        f"This general review's file is not complete and was not given out: the page has {rep['page']} points, "
        f"the database holds {rep['database']} lines, the file has {rep['file_rows']} rows on the sheet {aim_review_sheet.ALL_POINTS} "
        f"and {rep['comment_rows']} on the sheet {aim_review_sheet.COMMENTS} (the page has {rep['comments']} comments) and "
        f"{rep['confirmation_rows']} on the sheet {rep.get('confirmation_sheet') or aim_review_sheet.CONFIRMATIONS} (the page has {rep['confirmations']})."
    ]
    # counted apart, never hidden: the stored lines of cited books not held
    if rep.get("cited_not_held"):
        parts.append(
            f"The database also holds {rep['cited_not_held']} lines for cited books not held, listed on the first sheet, not points."
        )
    if rep.get("rejected_before") or rep.get("rejected_before_rows"):
        parts.append(
            f"The sheet {aim_review_sheet.REJECTED_BEFORE} has {rep['rejected_before_rows']} rows (the page has {rep['rejected_before']})."
        )
    if rep["missing"]:
        shown = "; ".join(rep["missing"][:LIST_AT_MOST])
        more = (
            f" and {len(rep['missing']) - LIST_AT_MOST} more"
            if len(rep["missing"]) > LIST_AT_MOST
            else ""
        )
        parts.append(f"Missing: {shown}{more}.")
    if rep["problems"]:
        parts.append("Also: " + "; ".join(rep["problems"][:LIST_AT_MOST]) + ".")
    return " ".join(parts)


#: COUNTS SINCE THE REVIEW ENDED (real-paper baseline of 22 Dec 2026: two files rebuilt with 41 + 2 and 75 + 7 rows at the end of
#: the review held 40 + 17 and 107 + 21 later). The page and the file are built at read time under the rules in force for an
#: unsigned review, so they can differ from the count stored when the review ended; such a difference is SAID, on the first sheet
#: and in the page's answer, never silent (a label, not a refusal: owner, 6 Dec 2026, goals first). Page = database = file is still
#: the hard rule above.
SINCE_RUN_END = (
    "Counts changed since the review ended: at its end ({at}) the file counted {was_points} points, {was_comments} comments and "
    "{was_confirm}; this file holds {points} points, {comments} comments and {confirmations} to confirm. {why}"
)
#: A count the run-end record does not hold (null is never 0).
NOT_RECORDED = "a number to confirm that was not recorded"
#: The rule names stay in the page's answer (`rules_added`, `rules_removed`); the sentence says only how many.
WHY_RULES = "The rules that build the sheet changed since it ended ({changes})."
WHY_NOT_RECORDED = "The rules it was counted under were not recorded at its end; the rules or the code that builds the rows changed since."
WHY_CODE = "Its rules are the same; the code that builds the rows changed since."


def _counts_now(view: dict) -> dict:
    c = view["counts"]
    return {
        "points": c["points"],
        "comments": c["comments"],
        "confirmations": c.get("confirmations") or 0,
    }


def since_run_end(conn, run: dict, view: dict) -> dict | None:
    """{was, now, at, sentence} when the counts stored at the end of the review (`record_after_run`) differ from the counts rebuilt
    now; None when they agree, nothing was stored (a review still ending, a failed count) or the review is signed."""
    from . import aim_review_signoff

    if (view.get("signoff") or {}).get("state") == "signed":
        return None  # a signed review's file is the one the engineer signed: kept byte for byte
    stored = run.get("completeness")
    if not isinstance(stored, dict) or not all(
        isinstance(stored.get(k), int) for k in ("page", "comments")
    ):
        return None
    # a count the record does not hold is "not recorded" (null is never 0) and is never counted as a difference
    was = {
        "points": stored["page"],
        "comments": stored["comments"],
        "confirmations": stored.get("confirmations")
        if isinstance(stored.get("confirmations"), int)
        else None,
    }
    now = _counts_now(view)
    if all(v is None or v == now[k] for k, v in was.items()):
        return None
    rules_then = stored.get("rules")
    added = removed = None
    if isinstance(rules_then, list):
        rules_now = list(aim_review_signoff.card_rules(conn, run["run_id"]))
        added = [r for r in rules_now if r not in rules_then]
        removed = [r for r in rules_then if r not in rules_now]
        changes = ", ".join(
            f"{len(x)} {word}"
            for x, word in ((added, "added"), (removed, "removed"))
            if x
        )
        why = WHY_RULES.format(changes=changes) if changes else WHY_CODE
    else:
        why = WHY_NOT_RECORDED
    return {
        "was": was,
        "now": now,
        "rules_added": added,
        "rules_removed": removed,
        "at": str(stored.get("checked_at") or "")[:10] or None,
        "sentence": SINCE_RUN_END.format(
            at=str(stored.get("checked_at") or "")[:10] or "date not recorded",
            was_points=was["points"],
            was_comments=was["comments"],
            was_confirm=NOT_RECORDED
            if was["confirmations"] is None
            else f"{was['confirmations']} to confirm",
            **now,
            why=why,
        ),
    }


#: A signed review is shown and downloaded exactly as signed; an issued row that had no words when signed is said in the page's
#: answer, never by changing the signed file (its bytes are sealed at sign-off).
NO_WORDS_AT_APPROVAL = (
    "{n} row(s) had no words when signed (row {rows}); kept as signed."
)


def _no_words_at_approval(view: dict) -> dict:
    from . import paper_issuer

    if (view.get("signoff") or {}).get("state") != "signed":
        return {}
    blank = {"", paper_issuer.headed("").strip()}
    rows = [*(view.get("comments") or []), *(view.get("confirmations") or [])]
    empty = sorted(c["n"] for c in rows if str(c.get("we_ask") or "").strip() in blank)
    if not empty:
        return {}
    words = NO_WORDS_AT_APPROVAL.format(n=len(empty), rows=", ".join(map(str, empty)))
    return {"signed_without_words": {"rows": empty, "sentence": words}}


def checked(conn, run: dict, view: dict) -> tuple[bytes, dict]:
    """(the workbook of this run as built, the counted report). The rows are read back from the built bytes."""
    since = since_run_end(conn, run, view)
    view.pop("since_run_end", None)
    if (
        since
    ):  # only when the counts changed: a file and an answer that agree keep their bytes
        view["since_run_end"] = since
    view = ai_words.shown(
        view
    )  # what a person reads, before the file is written AND compared
    data = aim_review_sheet.build(view)
    wb = load_workbook(BytesIO(data))
    points_rows = _table(wb, aim_review_sheet.ALL_POINTS)
    comments_rows = _table(wb, aim_review_sheet.COMMENTS)
    confirmation_rows = _table(wb, aim_review_sheet.confirm_sheet(view))
    # the learner's team-only sheet (absent with its switch off): its comments still cover their lines, once each
    before_rows = _table(wb, aim_review_sheet.REJECTED_BEFORE)
    db_lines, cited_problems = _cited_apart(_database_lines(conn, run["run_id"]), view)
    in_file = {r[0] for r in points_rows if isinstance(r[0], int)}
    marked, cut_problems = _cut_check(comments_rows, view)
    marked_c, cut_problems_c = _cut_check(confirmation_rows, view, "confirmations")
    marked_b, cut_problems_b = _cut_check(before_rows, view, "rejected_before")
    problems = [
        *cited_problems,
        *cut_problems,
        *cut_problems_c,
        *cut_problems_b,
        *_lines_check([*comments_rows, *confirmation_rows, *before_rows], view),
        *_row_problems(
            view, wb, [*comments_rows, *confirmation_rows, *before_rows], points_rows
        ),
    ]
    rep = {
        "run_id": run["run_id"],
        "page": view["counts"]["points"],
        "database": len(db_lines),
        # the stored placeholders of cited books not held, listed on the first sheet (None: a review under the older rules)
        "cited_not_held": None
        if view.get("cited_not_held") is None
        else len(view["cited_not_held"]),
        "file_rows": len(points_rows),
        "comments": view["counts"]["comments"],
        "comment_rows": len(comments_rows),
        "confirmations": view["counts"].get("confirmations") or 0,
        "confirmation_rows": len(confirmation_rows),
        "confirmation_sheet": aim_review_sheet.confirm_sheet(view),
        "missing": [_named(ln) for ln in db_lines if ln["n"] not in in_file],
        "rejected_before": len(view.get("rejected_before") or []),
        "rejected_before_rows": len(before_rows),
        "cut_cells_marked": marked + marked_c + marked_b,
        "problems": problems,
        **({"since_run_end": since} if since else {}),
        **_no_words_at_approval(view),
        "checked_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    aim_round2_sheet.extend_report(rep, wb, view, conn)  # CRS Round 2: adds problems
    same = (
        rep["page"] == rep["database"] == rep["file_rows"]
        and rep["comments"] == rep["comment_rows"]
        and rep["confirmations"] == rep["confirmation_rows"]
        and rep["rejected_before"] == rep["rejected_before_rows"]
    )
    rep["nothing_to_compare"] = rep["page"] == rep["database"] == rep["file_rows"] == 0
    rep["ok"] = same and not problems and not rep["nothing_to_compare"]
    rep["sentence"] = (
        None
        if rep["ok"]
        else NOTHING_TO_COMPARE
        if rep["nothing_to_compare"] and same and not problems
        else _sentence(rep)
    )
    return data, rep


def report_for(conn, run: dict, view: dict) -> dict:
    """The page's `completeness` answer: {ok, page, database, file_rows, sentence, ...counts}. `sentence` is None when all agree."""
    return checked(conn, run, view)[1]


def _run_and_view(run_id: str, scope):
    conn = connect()
    run = aim_review_store.run(conn, run_id)
    from . import sealed_access

    if (
        run is None
        or (  # a sealed run granted in full here (`main.unreadable_book_gate`) is served though its paper is gone
            scope is not None
            and not scope.may_read(run["paper_document_id"])
            and not sealed_access.granted_in_full(conn, run_id)
        )
    ):
        raise LookupError("no general review with that id")
    return conn, run, aim_review_view.build(conn, run, scope)


def verify(run_id: str, scope) -> dict:
    """The counted report of one general run (raises `LookupError` for an unknown run or one the scope may not read, and
    `aim_review_view.NotFinished` for a run that has not ended)."""
    conn, run, view = _run_and_view(run_id, scope)
    return report_for(conn, run, view)


def file_or_refuse(run_id: str, scope) -> bytes:
    """THE HARD RULE: the file's bytes, or `Incomplete` carrying the report and the sentence naming what is missing."""
    conn, run, view = _run_and_view(run_id, scope)
    data, rep = checked(conn, run, view)
    if not rep["ok"]:
        raise Incomplete(rep)
    return data


def record_after_run(run_id: str) -> dict | None:
    """After a general review ends: check the file and store the result with the run (`aim_runs.completeness_json`). Never fails the
    run: a failure is logged by type and None is returned."""
    from . import access

    try:
        report = verify(run_id, access.unrestricted_scope())
        conn = connect()
        # the rules the file was counted under, so a later rebuild can say what changed (`since_run_end`)
        from . import aim_review_signoff

        report["rules"] = list(aim_review_signoff.card_rules(conn, run_id))
        # the one writer (piece D)
        aim_review_store.set_completeness(conn, run_id, report)
        if not report["ok"] and not report.get("nothing_to_compare"):
            log.error(
                "general review completeness: run %s differs (page %s, database %s)",
                run_id,
                report["page"],
                report["database"],
            )
        return report
    except Exception as exc:  # noqa: BLE001 - logged by type; a failed check never fails the review, and the run says it failed
        log.warning(
            "general review completeness: the check could not run (%s)",
            type(exc).__name__,
        )
        _record_failed(run_id, type(exc).__name__)
        return None


#: What the run keeps when the after-review count could not run (the page and every download count again, and refuse on a fault).
CHECK_FAILED = (
    "The count after the review could not run ({why}). The page and every download count again; a download is refused "
    "until the counts agree."
)


def _record_failed(run_id: str, why: str) -> None:
    """Keep with the run that the after-review count failed (class name only), so its record never reads as never checked."""
    try:
        aim_review_store.set_completeness(
            connect(),
            run_id,
            {
                "ok": False,
                "check_failed": why,
                "sentence": CHECK_FAILED.format(why=why),
            },
        )
    except Exception as exc:  # noqa: BLE001 - the record itself could not be written: logged by type
        log.warning(
            "general review completeness: the failure was not recorded (%s)",
            type(exc).__name__,
        )
