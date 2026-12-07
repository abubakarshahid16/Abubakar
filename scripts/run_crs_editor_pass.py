"""Run the CRS editor pass on ONE stored general review, through the connected Claude app (MCP), and print counts only.

    python scripts/run_crs_editor_pass.py <run id> [--db <COPY of the database>] [--live] [--backup-dir DIR] [--dry-run]

A review made before the editor pass (`app/aim_review_editor_pass.py`) cannot be edited without a model; this script asks the Claude
app connected to this computer, exactly as the review's own job would at its end: the same rows (the draft client rows no engineer
has decided), the same send gate (the run's stored list and consent, `claude_approved.reviewing`, the API bar raised), the same checks
of every grouping (the model only groups rows; code writes every word), the same stored record. The step goes into the MCP queue of the app's data folder on the TASK lane (a review that
is no longer running is otherwise never handed over), so the app hands it over until its deadline. No Claude API call (USD 0).

Refused (exit 2, nothing written): a run that is not a finished general review, a signed review, a review already edited, a Local
only review or one whose plan did not put the AI review on Claude, the way-back switch off (CRS_EDITOR_PASS_ENABLED), the MCP lane off
(AIM_MCP_HOST_ENABLED) or no Claude app connected. A live database is written only with --live, which takes the project's verified
backup and restore drill first (`live_guard.prepare_live_write`); otherwise pass --db with a COPY, whose step goes into the COPY's
own data folder (never the live queue): a Claude app must watch that folder, or the run is refused. --dry-run (on a COPY only) asks
nothing and edits nothing: it prints the counts before and the rows that would be offered.

Prints counts only (no document text, no field name): the client rows before and after, the points, the points in the file and not
issued, the joins and moves applied, the rows and proposals code refused by reason, and the completeness and read-back result.
Exit 0 when the pass ran (or the dry run) and every count agrees; 1 when the call failed or a count differs.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))


def _counts(conn, run_id: str, scope) -> dict:
    """The draft rows offered, the client rows, N, M and K, and whether completeness and the client sheet's read-back agree."""
    from app import aim_review_client_crs as X
    from app import aim_review_completeness, aim_review_store, aim_review_view
    from app import aim_review_contractor as C
    from app import aim_review_editor_pass as EP
    from app.crs_completeness import Incomplete

    run = aim_review_store.run(conn, run_id)
    view = aim_review_view.build(conn, run, scope)
    counts = C.counts_of(view)
    report = aim_review_completeness.report_for(conn, run, view)
    try:
        X.file_or_refuse(conn, run, view)
        sheet = "agrees"
    except X.InternalOnly:
        sheet = "none (the COMPANY issued this paper)"
    except Incomplete:
        sheet = "DIFFERENT"
    return {"offered": len(EP.rows_for(view, EP._decided(conn, run_id), EP._named(conn, run_id))[0]), "rows": counts["rows"], "points": counts["points"], "in_file": counts["in_file"],
            "not_issued": counts["not_issued"], "completeness": "agrees" if report.get("ok") else "DIFFERENT", "sheet": sheet}  # fmt: skip


def _refusal(conn, run_id: str, root: Path, dry: bool = False) -> str | None:
    """Why this run may not be edited now, or None. A dry run asks nothing, so the switches and the app are not asked about."""
    from app import aim_review_editor_pass as EP
    from app import (
        aim_review_gate,
        aim_review_jobs,
        aim_review_signoff,
        aim_review_store,
        review_engine,
    )
    from app.aim_review import host_queue

    run = aim_review_store.run(conn, run_id)
    if run is None:
        return "no such general review"
    if run.get("status") != "done":
        return "the review did not finish"
    scope = _scope(conn, run_id)
    if scope is not None and not scope.may_read(str(run["paper_document_id"])):
        return f"{EP.PAPER_REFUSED}: the person who started the review may not read the paper"
    if (
        aim_review_signoff._has(conn)
        and aim_review_signoff.latest(conn, run_id) is not None
    ):
        return "the review is signed: a signed review is never edited"
    if (
        isinstance(run.get("editor"), dict)
        and run["editor"].get("status") == EP.APPLIED
    ):
        return "the review was already edited by the pass"
    if (
        aim_review_jobs.on_local(conn, run_id)
        or review_engine.ai_review_engine(conn, run_id) != review_engine.ON_CLAUDE
    ):
        return "the review's plan did not put the AI review on Claude"
    if dry:
        return None
    if not EP.on():
        return "the editor pass is switched off (CRS_EDITOR_PASS_ENABLED)"
    if not aim_review_gate.mcp_host_on():
        return "the MCP lane is switched off (AIM_MCP_HOST_ENABLED)"
    if not host_queue.host_alive(root):
        return (
            "no Claude app is connected: connect it to this computer's MCP server first"
        )
    return None


def _scope(conn, run_id: str):
    """The read set of the person who started the review (the job's own), as a viewer."""
    from app import aim_review_editor_pass as EP
    from app import review_jobs

    row = conn.execute(
        "SELECT created_by FROM jobs WHERE review_run_id = ? AND stage = 'aim_review' ORDER BY rowid DESC LIMIT 1",
        (run_id,),
    ).fetchone()
    return EP.viewer(review_jobs._scope_of(row["created_by"] if row else None))


def queue_root(target: Path, live: bool) -> Path:
    """The MCP queue the step is written to: the app's own (which its MCP server watches) for the live database; a COPY's own data
    folder for a copy, so a run on a copy never writes into the live queue (with no Claude app watching that folder it is refused)."""
    from app.aim_review import host_model

    return host_model.queue_dir() if live else host_model.queue_dir(target.parent)


def _print(label: str, c: dict) -> None:
    print(f"{label:<8} client rows {c['rows']}  (offered to the editor {c['offered']}); points {c['points']}: "
          f"{c['in_file']} in the file, {c['not_issued']} not issued; completeness {c['completeness']}; client sheet {c['sheet']}")  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_id")
    ap.add_argument(
        "--db", help="a COPY of the database (default: the app's own setting)"
    )
    ap.add_argument(
        "--live",
        action="store_true",
        help="write the live database (a verified backup and restore drill first)",
    )
    ap.add_argument("--backup-dir", help="where --live keeps its backup")
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="ask nothing, write nothing: print the rows that would be offered",
    )
    args = ap.parse_args(argv)
    from app import db, live_guard
    from app.aim_review import host_model
    from app.config import settings

    settings.startup_warmup = False
    target = Path(args.db).resolve() if args.db else Path(settings.db_path).resolve()
    root = queue_root(target, live_guard.is_live_shaped(target))
    if live_guard.is_live_shaped(target):
        if args.dry_run:
            print("refused: a dry run reads a COPY of the database (--db)")
            return 2
        if not args.live:
            print(
                "refused: that is the live database; pass --live (it takes a verified backup and runs a restore drill first)"
            )
            return 2
        live_guard.prepare_live_write(
            target,
            reason="CRS editor pass on one stored review",
            backup_dir=args.backup_dir,
        )
    if args.db:
        settings.db_path = target
        db.reset_connection()
    conn = db.connect()
    from app import aim_review_store

    aim_review_store.ensure_schema(conn)  # the editor's column exists on an older copy
    why = _refusal(conn, args.run_id, root, args.dry_run)
    if why:
        print(f"refused: {why}")
        return 2
    scope = _scope(conn, args.run_id)
    before = _counts(conn, args.run_id, scope)
    _print("before", before)
    if args.dry_run:
        return 0
    from app import aim_review_editor_pass as EP

    model = host_model.HostModel(root=root, run_id=args.run_id, lane="task")
    rec = EP.run_pass(conn, args.run_id, model, scope)
    after = _counts(conn, args.run_id, scope)
    _print("after", after)
    kinds = [ch["kind"] for ch in rec.get("changes") or []]
    print(
        f"pass     {rec.get('status')}" + (f" ({rec['why']})" if rec.get("why") else "")
    )
    print(f"applied  {kinds.count('join')} joins, {kinds.count('move')} moves")
    refused = rec.get("refused") or {}
    print(
        f"refused  {sum(refused.values())} rows or proposals"
        + "".join(f"; {n} {why}" for why, n in sorted(refused.items()))
    )
    same = (before["points"], before["in_file"], before["not_issued"]) == (
        after["points"],
        after["in_file"],
        after["not_issued"],
    )
    ok = (
        rec.get("status") == EP.APPLIED
        and same
        and after["completeness"] == "agrees"
        and after["sheet"] != "DIFFERENT"
    )
    print("all counts agree" if ok else "DIFFERENT or not applied")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
