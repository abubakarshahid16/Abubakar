"""The standing REVIEW AUDIT of a finished general review (`aim_review_audit`, owner 16 Dec 2026). Invented values only.

One clean run passes every check that code can decide (0 false alarms); each planted fault fails exactly its own check."""

from __future__ import annotations

import io
import json

import pytest
from openpyxl import load_workbook

from app import (
    aim_review_audit,
    aim_review_completeness,
    aim_review_store,
    db,
    review_shown,
)
from app.aim_review import TWO_READERS_AGREE
from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, _doc, client
from tests.test_crs_endpoint import NOW, temp_db  # noqa: F401 - fixture

OTHER = "doc_inv_other_std"
PAGE_TEXT = {
    1: "Invented sheet page one. The design pressure is 12 bar gauge at the inlet flange.",
    2: "Invented sheet page two. Body material is invented alloy grade QX-9 for all wetted parts.",
    3: "Invented sheet page three. The set pressure tolerance is plus or minus 3 percent.",
}
QUOTES = {
    1: "design pressure is 12 bar gauge",
    2: "Body material is invented alloy grade QX-9",
    3: "set pressure tolerance is plus or minus 3 percent",
}


def _line(i: int, label: str, shown: str, **over) -> dict:
    base = {
        "item_id": f"C{i:02d}", "label": label, "shown_label": shown, "field": f"Invented field {i}", "page": i,
        "quote": QUOTES[i], "quote_unverified": "", "comment": f"Please state the invented value {i} with its basis.",
        "standard": "INV-STD 100", "book_document_id": BOOK, "clause": f"4.{i}", "source": "held standard", "topic": "invented topic",
        "code_note": None, "numbers_json": None, "code_compare_json": None, "ask": "concern",
    }  # fmt: skip
    return {**base, **over}


def clean_lines() -> list[dict]:
    return [
        _line(1, "Question", "Question"),
        _line(2, "AI opinion", "AI opinion", code_note=TWO_READERS_AGREE),
        _line(3, "Question", "Question", ask="confirm"),  # a please-confirm question
    ]


CALLS = [
    {"step": "aim_unread_pages", "model": "code", "usd": 0, "ok": True, "code": "none"},
    {"step": "aim_identify", "model": "claude-inv", "usd": 0, "input_tokens": 10, "output_tokens": 5, "ok": True, "engine": "claude_mcp"},
    {"step": "aim_judge", "model": "claude-inv", "usd": 0, "input_tokens": 10, "output_tokens": 5, "ok": True, "engine": "claude_mcp"},
    {"step": "aim_second_read", "model": "claude-inv", "usd": 0, "input_tokens": 10, "output_tokens": 5, "ok": True, "engine": "claude_mcp"},
]  # fmt: skip


def make(
    lines=None, *, calls=None, not_held=None, books=None, identity=None, checklist=None
) -> None:
    aim_review_store.ensure_schema()
    lines = clean_lines() if lines is None else lines
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO review_runs (id, submittal_document_id, status, created_at, updated_at, started_at) VALUES (?,?,?,?,?,?)",
            (RUN, PAPER, "completed", NOW, NOW, NOW),
        )
        body = checklist if checklist is not None else {"items": [{"id": f"C{i:02d}"} for i in (1, 2, 3)],
                                                         "dropped": [{"topic": "invented", "why": "carried by another paper"}]}  # fmt: skip
        conn.execute(
            f"INSERT INTO {aim_review_store.CHECKLISTS} (key, sha256, current, built_from, body_json, items, made_at) VALUES (?,?,1,?,?,?,?)",
            (
                "inv-key",
                "sha-inv",
                aim_review_store.BUILT_FROM,
                json.dumps(body),
                len(body.get("items") or []),
                NOW,
            ),
        )
        conn.execute(
            f"INSERT INTO {aim_review_store.RUNS} (run_id, paper_document_id, status, method_version, identity_json, checklist_key,"
            " checklist_sha256, checklist_reused, books_json, not_held_json, unlisted_json, usd, seconds, calls_json, stop_reason,"
            " created_at, finished_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (RUN, PAPER, "done", "aim-1",
             json.dumps(identity or {"kind": "datasheet", "equipment_type": "relief_valve", "subject": "invented valve"}),
             "inv-key", "sha-inv", 0, json.dumps(books if books is not None else [{"id": BOOK, "why": "governs the equipment type"}]),
             json.dumps(not_held if not_held is not None else [{"name": "INV-PUB 999 Part 2", "why": "cited by the paper; not held"}]),
             "[]", 0.0, 12.5, json.dumps(CALLS if calls is None else calls), None, NOW, NOW),
        )  # fmt: skip
        for no, ln in enumerate(lines, 1):
            cols = ["run_id", "line_no", *ln]
            conn.execute(
                f"INSERT INTO {aim_review_store.LINES} ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
                (RUN, no, *ln.values()),
            )
        review_shown.record_in(conn, RUN, [PAPER, BOOK], NOW)
        conn.commit()


@pytest.fixture
def world(temp_db):  # noqa: F811
    _doc(PAPER, "invented-sheet.pdf")
    _doc(BOOK, "INV-STD-100.pdf")
    _doc(OTHER, "INV-PUB-999-Part-2.pdf")
    with db.connect() as conn:
        conn.execute("UPDATE documents SET page_count = 3 WHERE id = ?", (PAPER,))
        for n, text in PAGE_TEXT.items():
            conn.execute(
                "INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?,?,?,?,0)",
                (PAPER, n, text, len(text)),
            )
        conn.commit()


def run_audit(xlsx=None, scope=None) -> dict:
    conn = db.connect()
    return aim_review_audit.audit(conn, aim_review_store.run(conn, RUN), scope, xlsx)


def by_id(got: dict) -> dict[str, dict]:
    return {c["id"]: c for c in got["checks"]}


def failing(got: dict) -> set[str]:
    return {c["id"] for c in got["checks"] if c["status"] == aim_review_audit.FAIL}


def _no_held_not_held():
    """The clean run's not-held book is not in the library (the planted case puts it there)."""
    with db.connect() as conn:
        conn.execute("DELETE FROM documents WHERE id = ?", (OTHER,))
        conn.commit()


# ------------------------------------------------------------------ the clean run: no false alarm


def test_a_clean_run_has_no_fail_and_no_warning(world):
    _no_held_not_held()
    make()
    got = run_audit()
    bad = {
        c["id"]: c["words"]
        for c in got["checks"]
        if c["status"] in (aim_review_audit.FAIL, aim_review_audit.WARN)
    }
    assert bad == {}
    assert got["counts"]["FAIL"] == 0 and got["failing"] == []
    checks = by_id(got)
    for must in ("pages_read", "quote_on_page", "second_look", "checklist_items_judged", "page_db_file", "rows_per_tab",
                 "rows_match_database", "books_on_list", "not_held_is_held", "model_per_step", "kind_consistent"):  # fmt: skip
        assert checks[must]["status"] == aim_review_audit.PASS, must
    assert "Nothing failed" in got["summary"]
    assert (
        checks["quote_unverified"]["evidence"]["points"] == [] and got["withheld"] == 0
    )


def test_the_audit_writes_nothing(world):
    _no_held_not_held()
    make()
    conn = db.connect()
    tables = [
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    ]
    before = {
        t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables
    }
    changes = conn.total_changes
    run_audit()
    after = {
        t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables
    }
    assert before == after and conn.total_changes == changes


# ------------------------------------------------------------------ each planted fault fails its own check


def test_a_book_called_not_held_that_is_held_fails(world):
    make()  # the library holds "INV-PUB-999-Part-2.pdf"; the run calls "INV-PUB 999 Part 2" not held
    got = run_audit()
    c = by_id(got)["not_held_is_held"]
    assert c["status"] == aim_review_audit.FAIL and c["evidence"]["matches"][0][
        "documents"
    ] == [OTHER]
    assert "not_held_is_held" in failing(got)


def test_a_held_match_the_caller_may_not_open_is_counted_never_named(world):
    from app import access

    make()
    scope = access.AccessScope(
        user_id="eng",
        allowed_document_ids=frozenset({PAPER, BOOK}),
        capabilities=frozenset(),
    )
    got = run_audit(scope=scope)
    c = by_id(got)["not_held_is_held"]
    assert c["status"] == aim_review_audit.FAIL and c["evidence"]["not_named"] == 1
    assert OTHER not in json.dumps(got) and "INV-PUB-999-Part-2.pdf" not in json.dumps(
        got
    )
    assert got["withheld"] == 1


def test_junk_names_and_a_row_citing_a_book_not_held_fail(world):
    _no_held_not_held()
    make(
        not_held=[
            {"name": "the vendor's standard", "why": "x"},
            {"name": "API", "why": "x"},
            {"name": "INV-STD 100", "why": "x"},
        ]
    )
    got = run_audit()
    assert {"not_held_names", "row_cites_not_held"} <= failing(got)
    assert by_id(got)["not_held_names"]["evidence"]["names"] == [
        "the vendor's standard",
        "API",
    ]


def test_a_severity_shown_against_the_stored_label_fails(world, monkeypatch):
    from app import aim_review_ai_first

    _no_held_not_held()
    make()
    real = aim_review_ai_first.add

    def shifted(comments, confirmations, points, rules):
        counts = real(comments, confirmations, points, rules)
        for c in comments:
            c["severity"] = (
                "Must fix"  # shown above what the AI's own label (Question, AI opinion) gives
            )
        return counts

    monkeypatch.setattr(aim_review_ai_first, "add", shifted)
    got = run_audit()
    assert "severity_stored_shown" in failing(got)


def test_a_dropped_point_and_an_unjudged_item_fail(world):
    _no_held_not_held()
    make(
        checklist={
            "items": [{"id": "C01"}, {"id": "C02"}, {"id": "C03"}, {"id": "C04"}],
            "dropped": [{"topic": "x", "why": ""}],
        }
    )
    got = run_audit()
    checks = by_id(got)
    assert checks["checklist_items_judged"][
        "status"
    ] == aim_review_audit.FAIL and checks["checklist_items_judged"]["evidence"][
        "items"
    ] == ["C04"]
    assert checks["dropped_with_reason"]["status"] == aim_review_audit.FAIL
    # the Summary of the completed review does not say an item was not judged
    assert checks["completed_says_gaps"]["status"] == aim_review_audit.FAIL


def test_a_vendor_word_on_a_company_paper_fails(world):
    _no_held_not_held()
    make()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO document_classification (document_id, suggested_by, document_role) VALUES (?, 'test', 'SPECIFICATION')",
            (PAPER,),
        )
        conn.execute(
            f"UPDATE {aim_review_store.LINES} SET comment = 'The vendor shall state the invented value.' WHERE line_no = 1"
        )
        conn.commit()
    got = run_audit()
    assert by_id(got)["audience_words"]["status"] == aim_review_audit.FAIL


def test_a_missing_second_look_record_fails(world):
    _no_held_not_held()
    lines = clean_lines()
    lines[1]["code_note"] = None
    make(lines, calls=[c for c in CALLS if c["step"] != "aim_second_read"])
    got = run_audit()
    assert by_id(got)["second_look"]["status"] == aim_review_audit.FAIL and by_id(got)[
        "second_look"
    ]["evidence"]["points"] == [2]


def test_a_quote_on_another_page_and_a_failed_step_not_shown_fail(world):
    _no_held_not_held()
    lines = clean_lines()
    lines[0]["page"] = 2  # its words stand on page 1
    calls = [
        *CALLS,
        {
            "step": "aim_quote_support",
            "model": "claude-inv",
            "ok": False,
            "code": "timeout",
            "engine": "claude_mcp",
            "input_tokens": 1,
        },
    ]
    make(lines, calls=calls)
    got = run_audit()
    checks = by_id(got)
    assert checks["quote_on_page"]["evidence"]["wrong_page"] == [
        {"point": 1, "page": 2, "found_on": 1}
    ]
    assert checks["failed_steps_shown"]["status"] == aim_review_audit.FAIL


def test_local_reasoning_and_zero_app_tokens_fail(world):
    _no_held_not_held()
    calls = [dict(c) for c in CALLS]
    calls[2] = {**calls[2], "engine": "local", "model": "inv-local"}
    calls[3] = {**calls[3], "input_tokens": 0}
    make(calls=calls)
    got = run_audit()
    assert {"model_per_step", "app_tokens_reported"} <= failing(got)


def test_a_contradicting_kind_fails(world):
    _no_held_not_held()
    make()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO document_kinds (document_id, kind, state, routed_at, confirmed_by) VALUES (?, 'calculation', 'x', ?, NULL)",
            (PAPER, NOW),
        )
        conn.commit()
    assert by_id(run_audit())["kind_consistent"]["status"] == aim_review_audit.WARN


def test_a_downloaded_file_with_a_missing_row_fails(world):
    _no_held_not_held()
    make()
    conn = db.connect()
    data = aim_review_completeness.file_or_refuse(RUN, None)
    wb = load_workbook(io.BytesIO(data))
    ws = wb["All points"]
    ws.delete_rows(ws.max_row)
    out = io.BytesIO()
    wb.save(out)
    got = run_audit(out.getvalue())
    assert "rows_per_tab" in failing(got)
    assert by_id(got)["rows_per_tab"]["words"].startswith("the downloaded file")
    assert conn is not None


def test_a_no_defect_note_and_a_repeated_clause(world):
    _no_held_not_held()
    lines = clean_lines()
    lines[0]["comment"] = "No defect: this is covered elsewhere in the invented sheet."
    lines[1]["clause"] = lines[0]["clause"]
    make(lines)
    got = run_audit()
    checks = by_id(got)
    assert checks["issued_says_no_defect"]["status"] == aim_review_audit.FAIL
    assert checks["duplicate_clause"]["status"] == aim_review_audit.WARN


# ------------------------------------------------------------------ the route


def test_the_route_serves_the_runs_readers_only(world):
    _no_held_not_held()
    make()
    ok = client(PAPER, BOOK).get(f"/api/reviews/runs/{RUN}/audit")
    assert ok.status_code == 200, ok.text
    assert ok.json()["counts"]["FAIL"] == 0
    assert client(BOOK).get(f"/api/reviews/runs/{RUN}/audit").status_code == 404
    assert (
        client(PAPER, BOOK).get("/api/reviews/runs/no-such-run/audit").status_code
        == 404
    )
    assert client(PAPER, BOOK).get(
        f"/api/reviews/runs/{RUN}/audit?x=1"
    ).status_code in (400, 422)


def test_the_client_sheet_as_downloaded_passes_its_own_checks(world):
    from app import aim_review_client_crs, aim_review_view

    _no_held_not_held()
    make()
    conn = db.connect()
    run = aim_review_store.run(conn, RUN)
    data = aim_review_client_crs.file_or_refuse(
        conn, run, aim_review_view.build(conn, run)
    )
    got = run_audit(data)
    client_checks = {
        c["id"]: c["status"] for c in got["checks"] if c["id"].startswith("client_")
    }
    assert client_checks == {
        "client_rows": "PASS",
        "client_numbers": "PASS",
        "client_cells_filled": "PASS",
    }


def test_the_script_writes_the_audit_and_the_assessor_pack_and_cannot_write_the_database(
    world, tmp_path, capsys
):
    import importlib.util
    import sqlite3
    from pathlib import Path

    _no_held_not_held()
    make()
    spec = importlib.util.spec_from_file_location(
        "review_audit_script",
        Path(__file__).resolve().parents[2] / "scripts" / "review_audit.py",
    )
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert script.main([RUN, "--out", str(tmp_path / "out")]) == 0
    printed = capsys.readouterr().out
    assert (
        "Nothing failed" in printed and QUOTES[1] not in printed
    )  # no document text on the screen
    pack = json.loads((tmp_path / "out" / "assessor-pack.json").read_text())
    assert [p["n"] for p in pack["points"]] == [1, 2, 3] and set(pack["page_text"]) == {
        "1",
        "2",
        "3",
    }
    assert (
        json.loads((tmp_path / "out" / "audit.json").read_text())["counts"]["FAIL"] == 0
    )
    with pytest.raises(sqlite3.OperationalError):
        db.connect().execute("DELETE FROM pages")
    assert script.main(["no-such-run", "--out", str(tmp_path / "x")]) == 2


# ------------------------------------------------------------------ the all-kinds acceptance audit (16 Dec 2026)


def test_a_must_check_item_covered_only_by_a_point_not_issued_fails(world):
    _no_held_not_held()
    lines = clean_lines()
    lines[2].update(
        item_id="W003", label="Met", shown_label="AI opinion: met", ask=""
    )  # waits for the engineer: not issued
    calls = [
        *CALLS,
        {
            "step": "aim_check_coverage",
            "model": "code",
            "ok": True,
            "code": "coverage",
            "note": "K1 covered by W003",
        },
    ]
    make(lines, calls=calls)
    checks = by_id(run_audit())
    c = checks["must_check_covered_by_issued"]
    assert c["status"] == aim_review_audit.FAIL and c["evidence"]["items"] == [
        "K1 by W003"
    ]
    # the waiting row sits on the To-confirm sheet but the issued sentence leaves it out: said, as a row to look at
    counted = checks["issued_counts_agree"]
    assert (
        counted["status"] == aim_review_audit.WARN
        and counted["evidence"]["waiting_rows"] == 1
    )


def test_items_said_raised_with_no_comment_are_counted(world):
    _no_held_not_held()
    lines = clean_lines()
    lines[2].update(label="Question", shown_label="Question", ask="", code_note="not_judged",
                    comment="7 checklist items not judged (it was reported raised by a comment that is not on the sheet): C04 a")  # fmt: skip
    make(lines)
    c = by_id(run_audit())["raised_but_no_comment"]
    assert c["status"] == aim_review_audit.FAIL and c["evidence"]["items"] == 7


def test_an_item_left_outside_a_page_range_that_was_read_fails(world):
    _no_held_not_held()
    lines = clean_lines()
    lines[2].update(label="Question", shown_label="Question", ask="", code_note="not_judged",
                    comment="not judged (the checking engineer could not judge it - outside pages 1 to 2 reviewed here)")  # fmt: skip
    make(lines)
    assert (
        by_id(run_audit())["not_judged_outside_range"]["status"]
        == aim_review_audit.FAIL
    )


def test_a_listed_paper_given_no_page_fails(world, monkeypatch):
    from app.aim_review import listed_papers

    _no_held_not_held()
    make()
    monkeypatch.setattr(
        listed_papers, "view_entry",
        lambda conn, run, scope: {"listed_papers": {"papers": [{"id": "doc_inv_x", "name": "x", "pages_given": 0, "pages_held": 4}]}},
    )  # fmt: skip
    assert (
        by_id(run_audit())["listed_paper_no_pages"]["status"] == aim_review_audit.FAIL
    )


def test_the_same_finding_twice_and_contract_wording_on_a_datasheet(world):
    from app import paper_issuer

    _no_held_not_held()
    lines = clean_lines()
    lines[1].update(clause=lines[0]["clause"], field=lines[0]["field"])
    lines[0]["comment"] = f"{paper_issuer.contract_gap()}: state the invented value."
    make(lines)
    checks = by_id(run_audit())
    assert checks["same_finding_twice"]["status"] == aim_review_audit.WARN
    assert checks["contract_gap_on_contract_only"]["status"] == aim_review_audit.FAIL


def test_the_paper_named_as_a_book_it_lacks_and_an_idle_book_by_kind(world):
    from app.aim_review import WHY_RULES

    _no_held_not_held()
    _doc("doc_inv_idle", "INV-IDLE-7.pdf")
    make(
        not_held=[{"name": "invented-sheet", "why": "cited by the paper; not held"}],
        books=[
            {"id": BOOK, "why": "governs the equipment type"},
            {"id": "doc_inv_idle", "why": WHY_RULES},
        ],
    )
    checks = by_id(run_audit())
    assert checks["not_held_is_the_paper"]["status"] == aim_review_audit.FAIL
    idle = checks["books_by_kind_unused"]
    assert idle["status"] == aim_review_audit.WARN and idle["evidence"]["count"] == 1


def test_issued_counts_that_differ_between_tile_and_sheet_fail(world):
    _no_held_not_held()
    make()
    wb = load_workbook(io.BytesIO(aim_review_completeness.file_or_refuse(RUN, None)))
    ws = wb["Comments"]
    ws.delete_rows(ws.max_row)
    out = io.BytesIO()
    wb.save(out)
    got = run_audit(out.getvalue())
    assert by_id(got)["issued_counts_agree"]["status"] == aim_review_audit.FAIL
    assert by_id(run_audit())["issued_counts_agree"]["status"] == aim_review_audit.PASS
