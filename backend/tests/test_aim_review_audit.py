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
        "standard": "INV-STD 100", "book_document_id": BOOK, "clause": f"4.{i}", "source": "held standard", "topic": f"invented topic {i}",
        "code_note": None, "numbers_json": None, "code_compare_json": None, "ask": "concern", "requirement_item_id": f"C{i:02d}",
    }  # fmt: skip
    return {**base, **over}


def clean_lines() -> list[dict]:
    return [
        _line(1, "Question", "Question"),
        _line(2, "AI opinion", "AI opinion", code_note=TWO_READERS_AGREE),
        _line(
            3, "Question", "Question"
        ),  # every row a comment: the first sheet's "as N comments" is then true (see 6.3)
    ]


CALLS = [
    {"step": "aim_unread_pages", "model": "code", "usd": 0, "ok": True, "code": "none"},
    {"step": "aim_identify", "model": "claude-inv", "usd": 0, "input_tokens": 10, "output_tokens": 5, "ok": True, "engine": "claude_mcp"},
    {"step": "aim_judge", "model": "claude-inv", "usd": 0, "input_tokens": 10, "output_tokens": 5, "ok": True, "engine": "claude_mcp"},
    {"step": "aim_second_read", "model": "claude-inv", "usd": 0, "input_tokens": 10, "output_tokens": 5, "ok": True, "engine": "claude_mcp"},
]  # fmt: skip


def make(
    lines=None,
    *,
    calls=None,
    not_held=None,
    books=None,
    identity=None,
    checklist=None,
    listed=None,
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
            " created_at, finished_at, listed_papers_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (RUN, PAPER, "done", "aim-1",
             json.dumps(identity or {"kind": "datasheet", "equipment_type": "relief_valve", "subject": "invented valve"}),
             "inv-key", "sha-inv", 0, json.dumps(books if books is not None else [{"id": BOOK, "why": "governs the equipment type"}]),
             json.dumps(not_held if not_held is not None else [{"name": "INV-PUB 999 Part 2", "why": "cited by the paper; not held"}]),
             "[]", 0.0, 12.5, json.dumps(CALLS if calls is None else calls), None, NOW, NOW,
             None if listed is None else json.dumps(listed)),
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
        # the library's own kind for the paper (without one, kind_consistent says it could not compare)
        conn.execute(
            "INSERT INTO document_kinds (document_id, kind, state, routed_at) VALUES (?, 'datasheet', 'suggested', ?)",
            (PAPER, NOW),
        )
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
    assert "model_per_step" in failing(got)
    # the app reports no input tokens by design: a 0 there is worded in the file or WARNed, never a failed review; the team file's
    # cost cell now says "tokens not reported by the app" (#2315, `aim_review_wording.APP_COST`), so it is worded: PASS
    tok = by_id(got)["app_tokens_reported"]
    assert tok["status"] == aim_review_audit.PASS and "does not report" in tok["words"]


def test_a_contradicting_kind_fails(world):
    _no_held_not_held()
    make()
    with db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO document_kinds (document_id, kind, state, routed_at, confirmed_by) VALUES (?, 'calculation', 'x', ?, NULL)",
            (PAPER, NOW),
        )
        conn.commit()
    assert by_id(run_audit())["kind_consistent"]["status"] == aim_review_audit.FAIL


def test_a_library_class_or_an_undecided_kind_against_the_review_fails(world):
    _no_held_not_held()
    make()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO document_classification (document_id, suggested_by, doc_class) VALUES (?, 'test', 'CALCULATION')",
            (PAPER,),
        )
        conn.commit()
    c = by_id(run_audit())["kind_consistent"]
    assert (
        c["status"] == aim_review_audit.FAIL
        and c["evidence"]["library_class"] == "CALCULATION"
    )
    with db.connect() as conn:
        conn.execute(
            "UPDATE document_classification SET doc_class = 'DATASHEET' WHERE document_id = ?",
            (PAPER,),
        )
        conn.execute(
            "INSERT OR REPLACE INTO document_kinds (document_id, kind, state, routed_at) VALUES (?, NULL, 'needs_engineer', ?)",
            (PAPER, NOW),
        )
        conn.commit()
    # a kind merely awaiting an engineer is INFO; an empty kind in any other state is WARN
    assert by_id(run_audit())["kind_consistent"]["status"] == aim_review_audit.INFO
    with db.connect() as conn:
        conn.execute(
            "UPDATE document_kinds SET state = 'unknown' WHERE document_id = ?",
            (PAPER,),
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
    # the waiting row sits on the To-confirm sheet but the issued sentence leaves it out: the counts disagree (all-kinds 4.2)
    counted = checks["issued_counts_agree"]
    assert (
        counted["status"] == aim_review_audit.FAIL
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


def test_a_listed_paper_given_no_page_or_part_of_its_pages_fails_with_its_id(world):
    _no_held_not_held()
    _doc("doc_inv_x", "INV-SCHEDULE-X.pdf")
    _doc("doc_inv_y", "INV-SCHEDULE-Y.pdf")
    make(listed=[{"id": "doc_inv_x", "name": "x", "pages_given": 0, "pages_held": 4},
                 {"id": "doc_inv_y", "name": "y", "pages_given": 3, "pages_held": 40}])  # fmt: skip
    checks = by_id(run_audit())
    assert checks["listed_paper_no_pages"]["status"] == aim_review_audit.FAIL
    assert checks["listed_paper_no_pages"]["evidence"]["documents"] == [
        "doc_inv_x"
    ]  # the id, never None
    assert checks["supporting_pages_given"]["status"] == aim_review_audit.FAIL
    assert checks["supporting_pages_given"]["evidence"]["documents"] == ["doc_inv_y"]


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


def test_the_same_quote_of_the_same_page_in_two_issued_rows_fails(world):
    from app import paper_issuer

    _no_held_not_held()
    lines = clean_lines()
    lines[1].update(
        page=1, quote=QUOTES[1], clause="9.9", field="Invented field 1"
    )  # the same quote of the same page for the same subject: the same finding (a different subject is WARN, below)
    lines[0]["comment"] = f"{paper_issuer.contract_gap()}: state the invented value."
    make(lines)
    checks = by_id(run_audit())
    assert checks["same_finding_twice"]["status"] == aim_review_audit.FAIL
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


# ------------------------------------------------------------------ the reviewer's measured misses (review A of #2308, 17 Dec 2026)


def _confirm_line(i: int, **over) -> dict:
    return _line(i, "Question", "Question", ask="confirm", **over)


def test_a_defect_stored_as_should_fix_shown_as_advice_fails(world, monkeypatch):
    from app import aim_review_card as K
    from app import aim_review_signoff

    _no_held_not_held()
    lines = clean_lines()
    lines[1]["code_note"] = (
        f"severity: should fix; {TWO_READERS_AGREE}"  # stored a defect, labelled AI opinion
    )
    make(lines)
    # under the card rule `stored_severity` (#2315) the card shows it as "Should fix": nothing is shown below its stored class
    c = by_id(run_audit())["severity_stored_shown"]
    assert (
        c["status"] == aim_review_audit.PASS
        and c["evidence"]["comments_with_stored_severity"] >= 1
    )
    # a review read under rules without it (a signed older review) shows it as a Recommendation: the audit still catches that
    older = tuple(r for r in K.CARD_RULES if r != K.RULE_STORED_SEVERITY)
    monkeypatch.setattr(aim_review_signoff, "card_rules", lambda conn, run_id: older)
    c = by_id(run_audit())["severity_stored_shown"]
    assert (
        c["status"] == aim_review_audit.FAIL
        and c["evidence"]["rows"][-1]["stored"] == "should fix"
    )


def _stored_open(word: str) -> dict:
    """The audit's severity check for one point the AI stored as `word`, with its value left open (ask=open)."""
    _no_held_not_held()
    lines = clean_lines()
    lines[1] = {
        **lines[1],
        "code_note": f"severity: {word}; {TWO_READERS_AGREE}",
        "ask": "open",
    }
    make(lines)
    return by_id(run_audit())["severity_stored_shown"]


def test_a_should_fix_with_an_open_value_shown_below_should_fix_is_not_a_pass(world):
    c = _stored_open("should fix")
    shown = [
        r["shown"] for r in c["evidence"]["rows"] if r.get("stored") == "should fix"
    ]
    # under the card rule `stored_severity` a "should fix" shown below Should fix (e.g. Missing information) is a downgrade
    assert c["status"] == aim_review_audit.FAIL and shown and "Should fix" not in shown


def test_a_must_fix_with_an_open_value_shown_below_must_fix_fails(world):
    c = _stored_open("must fix")
    assert c["status"] == aim_review_audit.FAIL
    assert any(r.get("stored") == "must fix" for r in c["evidence"]["rows"])


def test_a_please_confirm_row_holding_a_stored_defect_says_cannot_check_with_its_count(
    world,
):
    _no_held_not_held()
    lines = clean_lines()
    lines[2] = _confirm_line(3, code_note=f"severity: must fix; {TWO_READERS_AGREE}")
    make(lines)
    got = by_id(run_audit())
    c = got.get("severity_confirm_rows")
    assert c and c["status"] == aim_review_audit.CANNOT
    assert c["evidence"]["rows"] and c["words"].startswith("1 please-confirm row")


def test_a_please_confirm_row_breaks_the_first_sheet_line_and_the_pages_screen(world):
    _no_held_not_held()
    lines = clean_lines()
    lines[2] = _confirm_line(3)  # page 3 holds only a please-confirm row
    make(lines)
    checks = by_id(run_audit())
    assert (
        checks["first_sheet_consistent"]["status"] == aim_review_audit.FAIL
    )  # "3 in this file, as 2 comments"
    assert checks["pages_screen_rows"]["status"] == aim_review_audit.FAIL
    assert checks["pages_screen_rows"]["evidence"]["pages"] == [3]


def test_checking_steps_that_ran_are_a_second_look_and_the_page_must_say_so(world):
    _no_held_not_held()
    calls = [c for c in CALLS if c["step"] != "aim_second_read"]
    calls.append(
        {
            "step": "aim_check",
            "model": "claude-inv",
            "usd": 0,
            "output_tokens": 5,
            "ok": True,
            "engine": "claude_mcp",
        }
    )
    lines = clean_lines()
    lines[1]["code_note"] = None
    make(lines, calls=calls)
    checks = by_id(run_audit())
    assert (
        checks["second_look"]["status"] == aim_review_audit.PASS
    )  # the checking engineer looked again
    assert (
        checks["second_look_shown"]["status"] == aim_review_audit.FAIL
    )  # the page says no second look


def test_a_run_record_naming_another_model_and_another_count_fails(world):
    _no_held_not_held()
    make()
    with db.connect() as conn:
        outcome = {
            "answer_model": "inv-local-9b",
            "engine_ran": {"claude_steps": []},
            "points": 7,
        }
        conn.execute(
            "UPDATE review_runs SET outcome_json = ? WHERE id = ?",
            (json.dumps(outcome), RUN),
        )
        conn.commit()
    c = by_id(run_audit())["run_record_true"]
    assert c["status"] == aim_review_audit.FAIL and c["evidence"]["record_points"] == 7
    with db.connect() as conn:
        outcome = {
            "answer_model": "claude-inv",
            "engine_ran": {"claude_steps": ["aim_judge"]},
            "points": 3,
        }
        conn.execute(
            "UPDATE review_runs SET outcome_json = ? WHERE id = ?",
            (json.dumps(outcome), RUN),
        )
        conn.commit()
    assert by_id(run_audit())["run_record_true"]["status"] == aim_review_audit.PASS


def test_the_checklist_account_size_and_items_left_shown_as_a_failed_step(world):
    _no_held_not_held()
    lines = clean_lines()
    lines[2].update(
        code_note="not_judged", comment="not judged (Nobody judged this item)"
    )
    coverage = {"step": "aim_item_coverage", "model": "code", "code": "coverage", "ok": True,
                "note": "items 5; raised 2; no_defect 2; not_applicable 0; not_judged 1"}  # fmt: skip
    failed = {
        "step": "aim_item_coverage",
        "model": "code",
        "ok": False,
        "code": "checklist account not applied: 1 of 5 checklist items not judged",
    }  # the shape `faults.record` writes
    make(lines, calls=[*CALLS, coverage, failed])
    checks = by_id(run_audit())
    judged = checks["checklist_items_judged"]
    assert (
        judged["status"] == aim_review_audit.WARN
        and judged["evidence"]["not_judged"] == 1
    )  # said and on All points
    assert (
        checks["checklist_size"]["status"] == aim_review_audit.FAIL
    )  # 3 stored, 5 in the account
    assert (
        checks["items_left_not_a_failed_step"]["status"] == aim_review_audit.FAIL
    )  # the step ran; items were left


def test_a_cited_held_schedule_called_not_held_vanished_and_left_off_the_plan(world):
    from app import review_engine

    _no_held_not_held()
    _doc("doc_inv_sched_k", "Schedule K - Invented Materials and Tools.pdf")
    _doc("doc_inv_sched_k_att", "Schedule K Attachment IV.pdf")
    identity = {"kind": "datasheet", "equipment_type": "relief_valve", "subject": "invented valve",
                "cited": [{"name": "Schedule K", "page": 1}, {"name": "Invented Drawing Index ZZ-77", "page": 2}]}  # fmt: skip
    make(
        not_held=[{"name": "Schedule K", "why": "cited by the paper; not held"}],
        identity=identity,
    )
    with db.connect() as conn:
        plan = {"choice": "claude", "kind": "datasheet", "kind_guess": False,
                "documents": {"leaving": [{"id": PAPER, "kind": "paper"}, {"id": BOOK, "kind": "rule book"}], "rule_books_count": 1}}  # fmt: skip
        review_engine.record_in(
            conn, RUN, plan, None, then_ai=False, bar_claude=False, now=NOW
        )
        conn.commit()
    checks = by_id(run_audit())
    held = checks["not_held_is_held"]
    assert held["status"] == aim_review_audit.FAIL
    assert held["evidence"]["matches"][0]["documents"] == [
        "doc_inv_sched_k"
    ]  # the schedule, never its attachment
    assert (
        checks["cited_accounted"]["status"] == aim_review_audit.FAIL
        and checks["cited_accounted"]["evidence"]["count"] == 1
    )
    offered = checks["plan_offers_cited_held"]
    assert offered["status"] == aim_review_audit.FAIL and offered["evidence"][
        "documents"
    ] == ["doc_inv_sched_k"]
    assert checks["plan_kind"]["status"] == aim_review_audit.PASS


def test_the_plan_and_the_result_naming_rule_books_differently_and_another_kind(world):
    from app import review_engine

    _no_held_not_held()
    make()
    with db.connect() as conn:
        plan = {"choice": "claude", "kind": "other", "kind_guess": True,
                "documents": {"leaving": [{"id": PAPER, "kind": "paper"}, {"id": BOOK, "kind": "rule book"}], "rule_books_count": 1}}  # fmt: skip
        review_engine.record_in(
            conn, RUN, plan, None, then_ai=False, bar_claude=False, now=NOW
        )
        conn.commit()
    checks = by_id(run_audit())
    assert checks["plan_kind"]["status"] == aim_review_audit.FAIL
    # 1 rule book planned, "1 other document" after: the counts agree, only the word differs -> INFO, never FAIL
    assert checks["plan_result_same_words"]["status"] == aim_review_audit.INFO, checks[
        "plan_result_same_words"
    ]["words"]
    with (
        db.connect() as conn
    ):  # the plan offers one more rule book than the result counts -> the counts differ
        plan["documents"]["leaving"].append(
            {"id": "inv-extra-book", "kind": "rule book"}
        )
        conn.execute(
            "UPDATE review_engine_choice SET plan_json = ? WHERE run_id = ?",
            (json.dumps(plan), RUN),
        )
        conn.commit()
    assert (
        by_id(run_audit())["plan_result_same_words"]["status"] == aim_review_audit.FAIL
    )


def test_a_removed_point_called_no_comment_and_knowledge_on_a_verified_listed_quote_fail(
    world,
):
    _no_held_not_held()
    lines = clean_lines()
    lines.append(_line(3, "Question", "Question", item_id="C04", requirement_item_id="C04", ask="",
                       code_note="edited: removed after the checking engineer's challenge"))  # fmt: skip
    lines[0].update(standard="", book_document_id=None, clause="", source="engineering knowledge",
                    code_note="cross_document: listed paper quote verified by code")  # fmt: skip
    make(lines)
    checks = by_id(run_audit())
    assert checks["not_issued_reason_true"]["status"] == aim_review_audit.FAIL
    assert checks["not_issued_reason_true"]["evidence"]["points"] == [4]
    assert checks["basis_matches_evidence"]["status"] == aim_review_audit.FAIL


def test_a_blank_paper_says_cell_fails_and_a_knowledge_row_may_leave_standard_blank(
    world,
):
    _no_held_not_held()
    lines = clean_lines()
    lines[0].update(
        standard="", book_document_id=None, clause="", source="engineering knowledge"
    )
    make(lines)
    checks = by_id(run_audit())
    assert (
        checks["cells_filled"]["status"] == aim_review_audit.PASS
    )  # the row says why it names no standard
    wb = load_workbook(io.BytesIO(aim_review_completeness.file_or_refuse(RUN, None)))
    ws = wb["Comments"]
    head = [
        c.value
        for c in ws[next(r for r in range(1, 12) if ws.cell(r, 1).value == "No.")]
    ]
    row = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == 1)
    ws.cell(row, head.index("Paper says") + 1).value = None
    out = io.BytesIO()
    wb.save(out)
    got = by_id(run_audit(out.getvalue()))["cells_filled"]
    assert got["status"] == aim_review_audit.FAIL and any(
        "Paper says" in c for c in got["evidence"]["cells"]
    )


def test_the_names_match_rules():
    m = aim_review_audit._names_doc
    assert m("Schedule K", "Schedule K - Invented Materials.pdf")
    assert not m("Schedule K", "Schedule K Attachment IV.pdf")  # a part of it, not it
    assert m("Attachment IV", "Schedule K Attachment IV.pdf")
    assert m(
        "Work Description", "07 Section J Work Description Rev 06.pdf"
    )  # the title ends with it
    assert not m(
        "Project Specification", "Project Specification Index of Drawings.pdf"
    )  # a description mid-title
    assert not m("INVS's", "INVS-X-100.pdf")
    rep = aim_review_audit._repeat
    assert rep("INV-MP-027", "INV-MP-027 Pt. 1&2") and not rep(
        "INV 70001", "INV 70001-1"
    )


# ------------------------------------------------------------------ round 3: CANNOT CHECK, never PASS, when the input is missing


def _relines(lines) -> None:
    with db.connect() as conn:
        conn.execute(f"DELETE FROM {aim_review_store.LINES} WHERE run_id = ?", (RUN,))
        for no, ln in enumerate(lines, 1):
            cols = ["run_id", "line_no", *ln]
            conn.execute(
                f"INSERT INTO {aim_review_store.LINES} ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
                (RUN, no, *ln.values()),
            )
        conn.commit()


def test_no_stored_severity_is_cannot_check_never_pass(world):
    _no_held_not_held()
    make()  # the clean lines keep no "severity: ..." note: a downgrade cannot be seen
    c = by_id(run_audit())["severity_stored_shown"]
    assert (
        c["status"] == aim_review_audit.CANNOT
        and c["evidence"]["comments_with_stored_severity"] == 0
    )
    lines = clean_lines()
    lines[0]["code_note"] = "severity: clarification"
    _relines(lines)
    assert (
        by_id(run_audit())["severity_stored_shown"]["status"] == aim_review_audit.PASS
    )


def test_completed_says_gaps_cannot_check_when_the_checklist_account_cannot_be_read(
    world,
):
    _no_held_not_held()
    make()
    with (
        db.connect() as conn
    ):  # no checklist kept and no account of it: what was left undone is not known
        conn.execute(f"DELETE FROM {aim_review_store.CHECKLISTS}")
        conn.commit()
    checks = by_id(run_audit())
    assert checks["checklist_items_judged"]["status"] == aim_review_audit.CANNOT
    assert checks["completed_says_gaps"]["status"] == aim_review_audit.CANNOT
    assert "Nothing left undone" not in checks["completed_says_gaps"]["words"]


def test_a_failed_held_lookup_is_cannot_check_for_the_plan(world, monkeypatch):
    from app import review_engine

    _no_held_not_held()
    make(
        identity={
            "kind": "datasheet",
            "cited": [{"name": "INV-PUB 999 Part 2", "page": 1}],
        }
    )
    with db.connect() as conn:
        review_engine.record_in(conn, RUN, {"choice": "claude", "kind": "datasheet", "documents": {"leaving": [{"id": PAPER, "kind": "paper"}]}},
                                None, then_ai=False, bar_claude=False, now=NOW)  # fmt: skip
        conn.commit()

    def boom(*_a, **_k):
        raise RuntimeError("lookup failed")

    monkeypatch.setattr(aim_review_audit, "_held_matches", boom)
    assert (
        by_id(run_audit())["plan_offers_cited_held"]["status"]
        == aim_review_audit.CANNOT
    )


class _Failing:
    """The issuer module as the audit sees it, with one lookup that raises."""

    def __init__(self, real, name: str):
        self._real, self._name = real, name

    def __getattr__(self, attr):
        if attr == self._name:

            def boom(*_a, **_k):
                raise RuntimeError("lookup failed")

            return boom
        return getattr(self._real, attr)


def test_a_failed_issuer_lookup_is_cannot_check_for_the_words(world, monkeypatch):
    from app import paper_issuer

    _no_held_not_held()
    make()

    def boom(*_a, **_k):
        raise RuntimeError("lookup failed")

    monkeypatch.setattr(
        aim_review_audit, "paper_issuer", _Failing(paper_issuer, "company_issued")
    )
    c = by_id(run_audit())["audience_words"]
    assert (
        c["status"] == aim_review_audit.CANNOT
        and "contractor's paper" not in c["words"]
    )


def test_a_failed_issuer_lookup_keeps_the_confirm_header_check_as_cannot(
    world, monkeypatch
):
    from app import paper_issuer

    _no_held_not_held()
    lines = clean_lines()
    lines[2]["ask"] = "confirm"  # a To-confirm sheet exists
    make(lines)

    def boom(*_a, **_k):
        raise RuntimeError("lookup failed")

    monkeypatch.setattr(
        aim_review_audit, "paper_issuer", _Failing(paper_issuer, "company_issued")
    )
    assert (
        by_id(run_audit())["confirm_sheet_audience"]["status"]
        == aim_review_audit.CANNOT
    )


def test_a_failed_pages_lookup_is_cannot_check_for_items_left_outside_a_range(
    world, monkeypatch
):
    from app import aim_review_pages

    _no_held_not_held()
    lines = clean_lines()
    lines.append(_line(3, "Question", "Question", item_id="C04", requirement_item_id="C04", ask="",
                       comment="Not judged: outside pages 1 to 2 reviewed.", code_note="not_judged"))  # fmt: skip
    make(lines)

    def boom(*_a, **_k):
        raise RuntimeError("lookup failed")

    monkeypatch.setattr(aim_review_pages, "build", boom)
    assert (
        by_id(run_audit())["not_judged_outside_range"]["status"]
        == aim_review_audit.CANNOT
    )


def test_no_library_kind_or_a_failed_lookup_is_cannot_check_for_the_kind(
    world, monkeypatch
):
    from app import paper_issuer

    _no_held_not_held()
    make()
    with db.connect() as conn:
        conn.execute("DELETE FROM document_kinds WHERE document_id = ?", (PAPER,))
        conn.commit()
    assert by_id(run_audit())["kind_consistent"]["status"] == aim_review_audit.CANNOT

    def boom(*_a, **_k):
        raise RuntimeError("lookup failed")

    monkeypatch.setattr(
        aim_review_audit, "paper_issuer", _Failing(paper_issuer, "contract_part")
    )
    c = by_id(run_audit())["kind_consistent"]
    assert c["status"] == aim_review_audit.CANNOT and "contract" in c["words"]


# ------------------------------------------------------------------ round 3: blanks, matches, duplicates, new checks


def _sheet_with(edit) -> bytes:
    wb = load_workbook(io.BytesIO(aim_review_completeness.file_or_refuse(RUN, None)))
    ws = wb["Comments"]
    head = [
        c.value
        for c in ws[next(r for r in range(1, 12) if ws.cell(r, 1).value == "No.")]
    ]
    row = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == 1)
    edit(ws, head, row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_a_heading_only_ask_and_an_empty_comment_are_blank_cells(world):
    from app import paper_issuer

    _no_held_not_held()
    make()

    def heading_only(ws, head, row):
        ws.cell(row, head.index("We ask") + 1).value = f"{paper_issuer.contract_gap()}:"
        ws.cell(row, head.index("Comment") + 1).value = ""

    got = by_id(run_audit(_sheet_with(heading_only)))["cells_filled"]
    assert got["status"] == aim_review_audit.FAIL
    assert any("We ask (only the heading)" in c for c in got["evidence"]["cells"])
    assert any(c.endswith(": Comment") for c in got["evidence"]["cells"])
    assert not aim_review_audit._heading_only(
        f"{paper_issuer.contract_gap()}: state the invented value."
    )


def test_a_technical_query_named_like_a_cited_book_is_not_the_book(world):
    _no_held_not_held()
    _doc("doc_inv_tq", "TQ-90012 on INV-PUB 999 Part 2.pdf")
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO document_classification (document_id, suggested_by, register_kind) VALUES (?, 'test', 'tq')",
            ("doc_inv_tq",),
        )
        conn.commit()
    make()
    conn = db.connect()
    assert (
        aim_review_audit._held_matches(
            conn, aim_review_store.run(conn, RUN), ["INV-PUB 999 Part 2"]
        )
        == {}
    )


def test_a_shared_quote_for_different_subjects_is_to_look_at_not_a_fail(world):
    _no_held_not_held()
    lines = clean_lines()
    lines[1].update(page=1, quote=QUOTES[1], clause="9.9", field="Another invented field", topic="another invented topic",
                    comment="Give the mill certificate for the invented casting.")  # fmt: skip
    make(lines)
    c = by_id(run_audit())["same_finding_twice"]
    assert c["status"] == aim_review_audit.WARN, c["words"]


def test_an_issued_row_the_checker_or_the_quote_check_doubts_fails(world):
    _no_held_not_held()
    lines = clean_lines()
    lines[0]["code_note"] = "Checker: no defect stated"
    lines[2]["code_note"] = "quote support: the quote does not show the claim"
    make(lines)
    c = by_id(run_audit())["issued_checker_doubts"]
    assert c["status"] == aim_review_audit.FAIL and len(c["evidence"]["rows"]) == 2


def test_project_numbers_cut_and_glued_names_and_repeats_in_the_not_held_list_fail(
    world,
):
    names = [
        "INVS9999",
        "INV 300 / HX 1.6",
        "HX 1.6",
        "ASME B99.9",
        "B99.9",
        "INV 70001",
        "INV 70001-1",
        "API 999",
        "ISO 999",
    ]
    _no_held_not_held()
    make(not_held=[{"name": n, "why": "cited by the paper; not held"} for n in names])
    c = by_id(run_audit())["not_held_names"]
    assert c["status"] == aim_review_audit.FAIL
    assert set(c["evidence"]["names"]) == {"INVS9999", "HX 1.6", "B99.9"}
    junk = aim_review_audit._junk_name  # names the page may list from an older run
    assert "project document number" in junk("123456A-1000-PR-0001-0001")
    assert "cut short" in junk("INVX-ABC-D-")
    assert "did not read" in junk(
        'a standard name on page 3 is not readable (read as "INV 1O0")'
    )
    assert junk("INV-STD 100") is None and junk("ASME B99.9") is None


def test_counts_stored_at_the_end_that_differ_today_fail(world):
    _no_held_not_held()
    make()
    with db.connect() as conn:
        conn.execute(f"UPDATE {aim_review_store.RUNS} SET completeness_json = ? WHERE run_id = ?",
                     (json.dumps({"page": 9, "comments": 3, "confirmations": 0}), RUN))  # fmt: skip
        conn.commit()
    c = by_id(run_audit())["stored_counts_today"]
    assert c["status"] == aim_review_audit.FAIL and c["evidence"]["differ"] == [
        "page: 9 then, 3 now"
    ]


def test_a_cited_name_held_under_another_spelling_is_accounted_for(world):
    make(
        identity={
            "kind": "datasheet",
            "cited": [{"name": "INV PUB 999 Part 2", "page": 1}],
        },
        not_held=[],
    )
    c = by_id(run_audit())["cited_accounted"]
    assert c["status"] == aim_review_audit.PASS and "another spelling" in c["words"]


def test_a_hidden_match_never_writes_the_name(world):
    from app import access

    make()
    scope = access.AccessScope(
        user_id="eng",
        allowed_document_ids=frozenset({PAPER, BOOK}),
        capabilities=frozenset(),
    )
    c = by_id(run_audit(scope=scope))["not_held_is_held"]
    assert (
        c["status"] == aim_review_audit.FAIL and c["evidence"]["names_not_shown"] == 1
    )
    assert "INV-PUB 999" not in c["words"] and c["evidence"]["matches"] == []


def test_the_points_reviewed_pattern_is_linear():
    import time

    t = time.perf_counter()
    assert aim_review_audit._POINTS_REVIEWED.search("1" * 50_000 + " x") is None
    assert time.perf_counter() - t < 0.5
    assert (
        aim_review_audit._POINTS_REVIEWED.search("12 points reviewed").group(1) == "12"
    )


# ------------------------------------------------------------------ round 4 (review A3): one test per fix


def test_a_held_book_used_that_gave_no_point_is_to_look_at(world):
    _no_held_not_held()
    make(
        books=[
            {"id": BOOK, "why": "governs the equipment type"},
            {"id": OTHER, "why": "in the saved checklist"},
        ]
    )
    c = by_id(run_audit())["books_used_gave_no_point"]
    assert c["status"] == aim_review_audit.WARN and c["evidence"]["documents"] == [
        OTHER
    ]


def test_a_stored_checklist_no_line_carries_is_a_warning_not_cannot(world):
    _no_held_not_held()
    lines = [{**ln, "requirement_item_id": None, "item_id": None} for ln in clean_lines()]
    make(lines)
    checks = by_id(run_audit())
    c = checks["checklist_items_judged"]
    assert c["status"] == aim_review_audit.WARN and c["evidence"]["untraced"] == 3
    assert checks["completed_says_gaps"]["status"] == aim_review_audit.CANNOT


def test_an_issued_row_asking_for_the_paper_itself_as_not_held_and_a_grade_fail(world):
    _no_held_not_held()
    with db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO document_classification (document_id, suggested_by, title) VALUES (?, 'test', 'Invented Schedule Q')",
            (PAPER,),
        )
        conn.commit()
    lines = clean_lines()
    lines[0]["comment"] = (
        "Provide Invented Schedule Q, not held, so the terms can be checked."
    )
    make(
        lines,
        not_held=[{"name": "ASTM A999 Gr B7", "why": "cited by the paper; not held"}],
    )
    checks = by_id(run_audit())
    assert (
        checks["not_held_is_the_paper"]["status"] == aim_review_audit.FAIL
        and checks["not_held_is_the_paper"]["evidence"]["rows"]
    )
    # 22 Dec 2026 (assessor): a material grade is no longer said as a rule book not held; the review lists it apart
    # (`book_names.MATERIAL`, read-time), so the names the audit reads hold no grade to flag
    assert "material grade" not in checks["not_held_names"]["words"]
    assert checks["not_held_names"]["words"].startswith("0 names of books not held")


def test_a_shared_quote_and_section_heading_is_not_a_repeat_but_the_same_ask_is(world):
    _no_held_not_held()
    lines = clean_lines()
    lines[1].update(page=1, quote=QUOTES[1], field="Invented field 1", clause="9.9",
                    comment="Give the mill certificate for the invented casting.")  # fmt: skip
    make(lines)
    assert (
        by_id(run_audit())["same_finding_twice"]["status"] == aim_review_audit.WARN
    )  # one heading, two findings
    lines[1].update(
        field="Another heading",
        comment="Please state the invented value 1 with its basis and its unit.",
    )
    _relines(lines)
    assert (
        by_id(run_audit())["same_finding_twice"]["status"] == aim_review_audit.FAIL
    )  # two headings, one finding


def test_a_scope_of_work_class_on_a_contract_is_no_contradiction(world):
    _no_held_not_held()
    make(identity={"kind": "contract"})
    with db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO document_classification (document_id, suggested_by, doc_class) VALUES (?, 'test', 'SCOPE OF WORK')",
            (PAPER,),
        )
        conn.execute(
            "UPDATE document_kinds SET kind = 'contract' WHERE document_id = ?",
            (PAPER,),
        )
        conn.commit()
    assert by_id(run_audit())["kind_consistent"]["status"] == aim_review_audit.PASS


def test_the_first_sheet_reads_this_file_only():
    text = (
        "9 points reviewed, 9 in this file, as 9 comments. 7 in the contractor's file."
    )
    assert sorted(
        {int(x.group(1)) for x in aim_review_audit._IN_FILE.finditer(text)}
    ) == [9]


def test_no_listed_record_is_cannot_and_a_failed_library_lookup_is_cannot(
    world, monkeypatch
):
    from app.aim_review import library as L

    make()
    checks = by_id(run_audit())
    assert checks["listed_paper_no_pages"]["status"] == aim_review_audit.CANNOT

    def boom(*_a, **_k):
        raise RuntimeError("lookup failed")

    monkeypatch.setattr(L, "library", boom)
    assert by_id(run_audit())["not_held_is_held"]["status"] == aim_review_audit.CANNOT


def test_a_refused_pages_read_is_cannot_never_none_read(world, monkeypatch):
    from app import aim_review_pages

    _no_held_not_held()
    make()

    def boom(*_a, **_k):
        raise RuntimeError("not authorized")

    monkeypatch.setattr(aim_review_pages, "build", boom)
    c = by_id(run_audit())["pages_read"]
    assert c["status"] == aim_review_audit.CANNOT


def test_a_group_that_raises_is_cannot_and_the_audit_runs_on(world, monkeypatch):
    _no_held_not_held()
    make()

    def boom(*_a, **_k):
        raise RuntimeError("lookup failed")

    monkeypatch.setattr(aim_review_audit, "_record", boom)
    got = run_audit()
    assert any(
        c["group"] == "how" and c["status"] == aim_review_audit.CANNOT
        for c in got["checks"]
    )
    assert by_id(got)["rows_per_tab"]["status"] == aim_review_audit.PASS


def test_a_not_held_name_matching_only_a_contract_paper_is_a_warning(world):
    make()  # the library's "INV-PUB-999-Part-2.pdf" made a contract paper: the match does not know the project
    with db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO document_classification (document_id, suggested_by, document_role) VALUES (?, 'test', 'CONTRACT_DOCUMENT')",
            (OTHER,),
        )
        conn.commit()
    assert by_id(run_audit())["not_held_is_held"]["status"] == aim_review_audit.WARN


def test_a_paper_named_by_its_short_name_in_a_not_held_ask():
    key = aim_review_audit._short_name("SCHEDULE Q INVENTED SPEC.pdf")
    assert key == ["schedule", "q"]
    assert aim_review_audit._says(
        "Schedules Q are named but not held; please provide them.", key
    )
    assert not aim_review_audit._says("Schedule R is not held.", key)


# ------------------------------------------------------------------ follow-up (after #2308)


def test_checklist_items_traced_by_their_item_id_are_not_untraced(world):
    _no_held_not_held()
    make(
        [{**ln, "requirement_item_id": None} for ln in clean_lines()]
    )  # each line still carries its item_id C01..C03
    c = by_id(run_audit())["checklist_items_judged"]
    assert c["status"] == aim_review_audit.PASS, c["words"]


def test_grade_words_count_only_after_a_material_number():
    junk = aim_review_audit._junk_name
    for grade in (
        "ASTM A193 Gr.B7",
        "A194 Gr.2H",
        "ASTM A216 WCB",
        "SA 516 Gr 70N",
        "SA 790 UNS S32570",
        "A352 LCC",
    ):
        assert junk(grade) and "material grade" in junk(grade), grade
    for book in (
        "API 2H",
        "API Spec 2H",
        "ANSI B7.1",
        "NORSOK M-630",
        "INV-GR-100",
        "UNS Guide 5",
        "Grade Beam Practice 12",
    ):
        assert junk(book) is None or "material grade" not in junk(book), book


def test_the_internal_file_is_another_file_on_a_company_paper(world, monkeypatch):
    _no_held_not_held()
    make()
    data = aim_review_completeness.file_or_refuse(RUN, None)
    wb = load_workbook(io.BytesIO(data))
    ws = wb["Summary"]
    ws.cell(
        ws.max_row + 1, 1
    ).value = "3 points reviewed, 3 in this file. 2 in the internal file."
    out = io.BytesIO()
    wb.save(out)
    assert (
        by_id(run_audit(out.getvalue()))["first_sheet_consistent"]["status"]
        == aim_review_audit.FAIL
    )  # a contractor's paper
    monkeypatch.setattr(
        aim_review_audit, "_company", lambda _c, _r: ("INVENTED CO", True)
    )
    assert (
        by_id(run_audit(out.getvalue()))["first_sheet_consistent"]["status"]
        == aim_review_audit.PASS
    )
