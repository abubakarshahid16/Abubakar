"""The live review centre's read (`aim_review_live`): every value comes from a stored record; nothing simulated. Invented values only."""

import json

from app import aim_review_store, db
from app import document_parts as DP
from tests.test_aim_sheet_rule import (  # noqa: F401 - fixture
    BOOK,
    HIDDEN_BOOK,
    PAPER,
    RUN,
    _doc,
    client,
    make_run,
    world,
)
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture

TEXT = "Invented design pressure is stated on this page for the test. "


def _live(allowed=(PAPER, BOOK), run=RUN):
    return client(*allowed).get(f"/api/reviews/runs/{run}/live")


def _paper_pages() -> None:
    with db.connect() as conn:
        conn.execute("UPDATE documents SET page_count = 5 WHERE id = ?", (PAPER,))
        for n in range(1, 6):
            text = TEXT if n in (1, 2, 3) else ""
            conn.execute(
                "INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?,?,?,?,0)",
                (PAPER, n, text, len(text)),
            )
            conn.execute(
                "INSERT INTO page_ledger (document_id, page_no, native_status, ocr_status, index_status, updated_at) VALUES (?,?,?,?,?,'x')",
                (PAPER, n, "text" if n in (1, 2) else "needs_ocr", "not_required", "retrievable"))  # fmt: skip
        conn.execute(
            "INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no, error)"
            " VALUES (?,5,'',0,'e','m',200,0,1.0,'x',0,'failed')", (PAPER,))  # fmt: skip
        DP.put(
            conn,
            PAPER,
            "page",
            2,
            method=DP.CLAUDE_MCP,
            state=DP.READ,
            text="an invented sketch",
            page_no=2,
        )
        conn.commit()


def _running(step: str | None, cancel: bool = False) -> None:
    """Turn the fixture's finished run into one that is still working, with its job row."""
    with db.connect() as conn:
        conn.execute(f"UPDATE {aim_review_store.RUNS} SET status = 'running', finished_at = NULL, identity_json = ? WHERE run_id = ?",
                     (json.dumps({"kind": "datasheet", "local_models": ["invented-model"]}), RUN))  # fmt: skip
        conn.execute(f"DELETE FROM {aim_review_store.LINES} WHERE run_id = ?", (RUN,))
        conn.execute("INSERT INTO jobs (id, document_id, stage, state, started_at, updated_at, review_run_id, progress_done, progress_total, progress_label, cancel_requested)"
                     " VALUES ('job_inv', ?, 'aim_review', 'running', '2026-12-07T10:00:00Z', '2026-12-07T10:01:00Z', ?, 3, 5, ?, ?)",
                     (PAPER, RUN, step, 1 if cancel else 0))  # fmt: skip
        conn.commit()


def test_a_working_run_is_served_with_its_own_step_pages_and_no_findings(world):  # noqa: F811
    _paper_pages()
    _running("judge")
    body = _live().json()
    assert body["status"] == "running" and body["finished"] is False
    assert [s["state"] for s in body["steps"]] == [
        "completed",
        "completed",
        "completed",
        "active",
        "pending",
    ]
    assert body["activity"][0]["words"].startswith("Judging each checklist item")
    assert {a["source"] for a in body["activity"]} == {"job progress", "run record"}
    by = {p["page"]: p["state"] for p in body["pages"]}
    assert by == {
        1: "text_read",
        2: "text_and_picture_read",
        3: "text_read",
        4: "pending",
        5: "failed",
    }
    assert body["counts"]["pending"] == 1 and body["counts"]["picture_read"] == 1
    # nothing exists to list yet, and the answer says so; no time left is claimed
    assert (
        body["findings"] == []
        and body["findings_total"] is None
        and "none exist yet" in body["findings_note"]
    )
    assert body["remaining"] is None and body["paper"]["revision"] is None
    assert {c["id"]: c["state"] for c in body["capabilities"]}["judging"] == "active"
    assert "independent" not in {c["id"] for c in body["capabilities"]}


def test_a_queued_run_claims_no_step(world):  # noqa: F811
    _running("queued")
    with db.connect() as conn:
        conn.execute(f"UPDATE {aim_review_store.RUNS} SET status = 'queued'")
        conn.commit()
    body = _live().json()
    assert all(s["state"] == "pending" for s in body["steps"])
    assert body["activity"][0] == {"words": "Waiting to start", "source": "run status"}


def test_cancellation_request_is_the_servers_own_record(world):  # noqa: F811
    _running("judge", cancel=True)
    assert _live().json()["job"]["cancel_requested"] is True
    with db.connect() as conn:
        conn.execute("UPDATE jobs SET cancel_requested = 0")
        conn.commit()
    assert _live().json()["job"]["cancel_requested"] is False


def test_a_finished_run_lists_its_findings_by_stage_never_as_approved(world):  # noqa: F811
    body = _live().json()
    assert body["finished"] is True and body["findings_note"] is None
    assert body["findings_total"] == len(body["findings"]) > 0
    assert {f["stage"] for f in body["findings"]} <= {"draft_sheet", "preliminary"}
    assert "approved" not in json.dumps(body).lower()
    assert all(s["state"] == "completed" for s in body["steps"])


def test_the_list_shown_before_the_start_names_only_what_the_caller_may_read(world):  # noqa: F811
    from app import review_shown

    _doc(HIDDEN_BOOK, "invented-secret.pdf")
    with db.connect() as conn:
        review_shown.record_in(
            conn, RUN, [PAPER, BOOK, HIDDEN_BOOK], "2026-12-07T10:00:00Z"
        )
        conn.commit()
    gated = _live(allowed=(PAPER, BOOK))  # the hidden book was on the list shown: the run is gated whole (#2277)
    assert gated.status_code == 403 and "1 rule book(s) you cannot open" in gated.text
    assert HIDDEN_BOOK not in gated.text and "invented-secret" not in gated.text
    shown = _live(allowed=(PAPER, BOOK, HIDDEN_BOOK)).json()["sources"]["shown"]
    assert shown["recorded"] is True and shown["not_readable"] == 0
    assert {d["id"] for d in shown["documents"]} == {PAPER, BOOK, HIDDEN_BOOK}


def test_a_paper_the_caller_may_not_read_or_an_unknown_run_is_404(world):  # noqa: F811
    assert _live(allowed=(BOOK,)).status_code == 404
    assert _live(run="no_such_run").status_code == 404


def test_the_read_writes_nothing(world):  # noqa: F811
    _paper_pages()
    _running("judge")

    def dump() -> list:
        with db.connect() as conn:
            return [
                conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall()
                for t in ("aim_runs", "jobs", "pages", "document_parts")
            ]

    before = [[tuple(r) for r in t] for t in dump()]
    assert _live().status_code == 200
    assert [[tuple(r) for r in t] for t in dump()] == before
