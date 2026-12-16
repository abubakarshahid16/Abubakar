"""Sealed review records (owner decision of 16 Dec 2026, DOCUMENT-DELETION-RETENTION-DESIGN): what a document delete does to the
general reviews that rest on it, and who may read a sealed one (`app/sealed_access.py`).

A signed or issued review of a deleted paper is SEALED (kept byte for byte, its issued file's checksum unchanged, one seal row naming
the delete's audit row); an unsigned one has its text ERASED in place (counts unchanged); a review resting on a deleted rule book is
sealed and its saved checklist retired. A sealed run's text is read only by an administrator or its signing engineer (one
`sealed.read` audit row per full read); every other person, every list and every machine reader (chat, the learner, Claude through
the API or MCP, the export) gets the frame only. Each reader has a test that plants sealed text and fails if the text comes back.
No purge is built. Invented data only (SUBMITTAL-A-001, STD-A-001, SEALED-WORDS-*).
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import uuid
from pathlib import Path

import pytest

from app import document_refs, sealed_access
from app.db import connect
from tests.r2_security_support import (  # noqa: F401
    add_document,
    h,
    now,
    temp_storage,
    world,
)

#: Words planted in a run's text: none may reach a caller who gets the frame.
SECRET = "SEALED-WORDS-7Q"
BLOB = b"PK-invented-issued-copy-" + SECRET.encode()


def _aim(
    *,
    paper: str = "doc_sub",
    book: str | None = None,
    signed_by: str | None = None,
    issued: bool = False,
    at: str | None = None,
    kind: str = "datasheet",
) -> str:
    """An invented, finished general run of `paper` (resting on `book` when given), its text holding SECRET; optionally signed by
    `signed_by` and issued (a contractor copy BLOB)."""
    from app import aim_review_store

    conn = connect()
    aim_review_store.ensure_schema(conn)
    run_id = "aim-" + uuid.uuid4().hex[:12]
    stamp = at or now()
    with conn:
        conn.execute(
            "INSERT INTO review_runs (id, submittal_document_id, status, outcome_json, created_at, updated_at)"
            " VALUES (?, ?, 'completed', '{}', ?, ?)",
            (run_id, paper, stamp, stamp),
        )
        conn.execute(
            "INSERT INTO aim_runs (run_id, paper_document_id, status, identity_json, books_json, created_at, finished_at)"
            " VALUES (?, ?, 'done', ?, ?, ?, ?)",
            (
                run_id,
                paper,
                json.dumps({"kind": kind, "equipment_type": SECRET}),
                json.dumps([book] if book else []),
                stamp,
                stamp,
            ),
        )
        conn.execute(
            "INSERT INTO aim_lines (run_id, line_no, label, shown_label, field, page, quote, comment, standard,"
            " book_document_id, clause, ask) VALUES (?, 1, 'Fail', 'Fail', ?, 2, ?, ?, ?, ?, '1.1', ?)",
            (
                run_id,
                f"{SECRET} field",
                f"{SECRET} quote",
                f"{SECRET} comment",
                "STD-A-001" if book else None,
                book,
                f"{SECRET} ask",
            ),
        )
        conn.execute(
            "INSERT INTO aim_comment_decisions (id, run_id, paper_document_id, comment_key, part, state, text, original,"
            " reason, decided_by, decided_at) VALUES (?, ?, ?, '1', 'comment', 'edit', ?, ?, ?, 'u_full', ?)",
            (
                str(uuid.uuid4()),
                run_id,
                paper,
                f"{SECRET} edited",
                f"{SECRET} original",
                f"{SECRET} reason",
                stamp,
            ),
        )
        if signed_by:
            signoff = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO aim_signoffs (id, run_id, paper_document_id, signed_by, signed_at, review_code, statement,"
                " counts_json, decisions_digest, team_sha256) VALUES (?, ?, ?, ?, ?, 'B', ?, ?, 'd', ?)",
                (
                    signoff,
                    run_id,
                    paper,
                    signed_by,
                    stamp,
                    f"{SECRET} statement",
                    json.dumps(
                        {"points": 1, "in_file": 1, "not_issued": 0, "reasons": {}}
                    ),
                    "a" * 64,
                ),
            )
            if issued:
                conn.execute(
                    "INSERT INTO aim_issued_copies (id, run_id, signoff_id, filename, sha256, content, issued_by,"
                    " issued_at) VALUES (?, ?, ?, 'CRS-A-001.xlsx', ?, ?, ?, ?)",
                    (
                        str(uuid.uuid4()),
                        run_id,
                        signoff,
                        hashlib.sha256(BLOB).hexdigest(),
                        BLOB,
                        signed_by,
                        stamp,
                    ),
                )
    return run_id


def _plant_seal(
    run_id: str, cause_document_id: str = "doc_gone_000", cause: str = "book"
) -> None:
    """A seal row as a delete would write it (the cause names a document no run text names, so only the seal gates the run)."""
    with connect() as conn:
        conn.execute(
            "INSERT INTO record_seals (run_id, cause_document_id, cause, sealed_at) VALUES (?, ?, ?, ?)",
            (run_id, cause_document_id, cause, now()),
        )


def _no_secret(text: str, where: str) -> None:
    assert SECRET not in text, (
        f"sealed text reached a caller who gets the frame, via {where}"
    )


def _delete(world, doc_id: str):
    return world.delete(f"/api/documents/{doc_id}?confirm=true", headers=h("u_admin"))


def _audit_rows(action: str) -> list:
    return (
        connect()
        .execute("SELECT * FROM audit_events WHERE action = ? ORDER BY id", (action,))
        .fetchall()
    )


# ------------------------------------------------------------------------------------------------------------ a delete


def test_a_signed_and_issued_review_of_a_deleted_paper_is_sealed_byte_for_byte(world):
    run_id = _aim(signed_by="u_full", issued=True)
    before = (
        connect()
        .execute(
            "SELECT content, sha256 FROM aim_issued_copies WHERE run_id = ?", (run_id,)
        )
        .fetchone()
    )
    lines_before = [
        tuple(r)
        for r in connect().execute(
            "SELECT * FROM aim_lines WHERE run_id = ?", (run_id,)
        )
    ]
    r = _delete(world, "doc_sub")
    assert r.status_code == 200, r.text
    assert (
        r.json()["rows_removed"]["reviews_sealed"] == 1
        and r.json()["rows_removed"]["reviews_cleared"] == 0
    )
    conn = connect()
    after = conn.execute(
        "SELECT content, sha256 FROM aim_issued_copies WHERE run_id = ?", (run_id,)
    ).fetchone()
    assert bytes(after["content"]) == bytes(before["content"]) == BLOB
    assert (
        hashlib.sha256(bytes(after["content"])).hexdigest()
        == after["sha256"]
        == before["sha256"]
    )
    assert (
        conn.execute(
            "SELECT team_sha256 FROM aim_signoffs WHERE run_id = ?", (run_id,)
        ).fetchone()[0]
        == "a" * 64
    )
    assert [
        tuple(r)
        for r in conn.execute("SELECT * FROM aim_lines WHERE run_id = ?", (run_id,))
    ] == lines_before
    [seal] = conn.execute(
        "SELECT * FROM record_seals WHERE run_id = ?", (run_id,)
    ).fetchall()
    [deleted] = _audit_rows("document.deleted")
    assert (
        seal["cause"],
        seal["cause_document_id"],
        seal["delete_audit_id"],
        seal["purged_at"],
    ) == ("paper", "doc_sub", deleted["id"], None)
    assert SECRET not in (deleted["detail"] or "")


def test_an_unsigned_review_of_a_deleted_paper_is_erased_in_place_and_its_counts_stay(
    world,
):
    run_id = _aim()
    tables = ("aim_runs", "aim_lines", "aim_comment_decisions")
    counts = {
        t: connect()
        .execute(f"SELECT COUNT(*) FROM {t} WHERE run_id = ?", (run_id,))
        .fetchone()[0]
        for t in tables
    }
    r = _delete(world, "doc_sub")
    assert r.status_code == 200, r.text
    assert (
        r.json()["rows_removed"]["reviews_cleared"] == 1
        and r.json()["rows_removed"]["reviews_sealed"] == 0
    )
    conn = connect()
    assert {
        t: conn.execute(
            f"SELECT COUNT(*) FROM {t} WHERE run_id = ?", (run_id,)
        ).fetchone()[0]
        for t in tables
    } == counts
    for table in tables:
        for row in conn.execute(f"SELECT * FROM {table} WHERE run_id = ?", (run_id,)):
            _no_secret(json.dumps([str(v) for v in tuple(row)]), table)
    line = conn.execute(
        "SELECT * FROM aim_lines WHERE run_id = ?", (run_id,)
    ).fetchone()
    assert line["quote"] == line["comment"] == line["field"] == document_refs.ERASED
    assert (line["page"], line["line_no"], line["label"]) == (
        2,
        1,
        "Fail",
    )  # ids, counts and places stay
    identity = json.loads(
        conn.execute(
            "SELECT identity_json FROM aim_runs WHERE run_id = ?", (run_id,)
        ).fetchone()[0]
    )
    assert identity == {"erased": document_refs.ERASED}
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM record_seals WHERE run_id = ?", (run_id,)
        ).fetchone()[0]
        == 0
    )


def test_a_deleted_rule_book_seals_the_review_retires_its_checklist_and_a_narrow_reader_sees_the_frame(
    world,
):
    run_id = _aim(book="doc_std")
    other = _aim()  # a review of the same paper that never used the book
    with connect() as conn:
        conn.execute(
            "INSERT INTO aim_checklists (key, sha256, current, built_from, body_json, books_json, made_at)"
            " VALUES ('ck', 'sha', 1, 'standards only, no paper', '{}', ?, ?)",
            (json.dumps(["doc_std"]), now()),
        )
        conn.execute(
            "INSERT INTO aim_checklists (key, sha256, current, built_from, body_json, books_json, made_at)"
            " VALUES ('ck2', 'sha', 1, 'standards only, no paper', '{}', ?, ?)",
            (json.dumps(["doc_std_other"]), now()),
        )
    r = _delete(world, "doc_std")
    assert r.status_code == 200, r.text
    conn = connect()
    assert [tuple(s)[1:4] for s in conn.execute("SELECT * FROM record_seals")] == [
        (run_id, "doc_std", "book")
    ]
    assert (
        conn.execute(
            "SELECT quote FROM aim_lines WHERE run_id = ?", (run_id,)
        ).fetchone()[0]
        == f"{SECRET} quote"
    )  # kept
    retired = {
        r["key"]: (r["current"], r["retired_at"])
        for r in conn.execute("SELECT * FROM aim_checklists")
    }
    assert retired["ck"][0] == 0 and retired["ck"][1] and retired["ck2"] == (1, None)
    assert r.json()["rows_removed"]["checklists_retired"] == 1
    for user in ("u_sub", "u_full"):
        resp = world.get(
            f"/api/reviews/papers/doc_sub/general?run_id={run_id}", headers=h(user)
        )
        assert resp.status_code == 403, (user, resp.text[:200])
        _no_secret(resp.text, f"{user} GET general of a run resting on a deleted book")
    assert other not in sealed_access.sealed_ids()


def test_the_delete_confirmation_says_what_happens_to_the_reviews(world):
    _aim(signed_by="u_full")
    _aim()
    _aim()
    r = world.delete("/api/documents/doc_sub", headers=h("u_admin"))
    assert r.status_code == 400
    assert (
        "2 unsigned review(s) will be cleared, 1 signed review(s) sealed"
        in r.json()["detail"]["message"]
    )
    assert (r.json()["reviews_cleared"], r.json()["reviews_sealed"]) == (2, 1)
    assert (
        connect()
        .execute("SELECT COUNT(*) FROM documents WHERE id = 'doc_sub'")
        .fetchone()[0]
        == 1
    )  # nothing deleted


def test_picture_readings_go_with_the_document_and_rows_of_another_document_with_the_same_file_hash_stay(
    world, tmp_path
):
    """The library holds one document per file (`documents.sha256` is unique); a reading row of ANOTHER document that carries the
    same file hash (an older copy's reading) is that document's own and stays."""
    from app import document_parts

    add_document("doc_twin", "SUBMITTAL-A-001-copy.pdf", tmp_path)
    conn = connect()
    sha = conn.execute("SELECT sha256 FROM documents WHERE id = 'doc_sub'").fetchone()[
        0
    ]
    with conn:
        document_parts.create_table(conn)
        for doc in ("doc_sub", "doc_twin"):
            document_parts.put(
                conn,
                doc,
                "picture",
                1,
                method=document_parts.LOCAL_OCR,
                state=document_parts.READ,
                text=f"{SECRET} {doc}",
                page_no=1,
                file_sha256=sha,
            )
    assert _delete(world, "doc_sub").status_code == 200
    rows = {
        r["document_id"]: r["text"]
        for r in connect().execute("SELECT document_id, text FROM document_parts")
    }
    assert rows == {"doc_twin": f"{SECRET} doc_twin"}


def test_the_older_engine_delete_is_refused_while_an_engineer_owned_finding_exists(
    world,
):
    from app import review

    review.ensure_schema()
    fid = str(uuid.uuid4())
    with connect() as conn:
        conn.execute(
            "INSERT INTO review_findings (id, document_id, category, severity, requirement, finding, required_action,"
            " created_at, updated_at, approval_status, approved_by) VALUES (?, 'doc_sub', 'requirement_deviation',"
            " 'major', 'invented', 'invented', 'act', ?, ?, 'rejected', 'u_full')",
            (fid, now(), now()),
        )
    r = world.delete(
        "/api/documents/doc_sub?confirm=true&acknowledge_orphaned_findings=true",
        headers=h("u_admin"),
    )
    assert r.status_code == 409, r.text
    assert "engineer's decision" in r.json()["detail"]["message"]
    assert (
        connect()
        .execute("SELECT COUNT(*) FROM review_findings WHERE id = ?", (fid,))
        .fetchone()[0]
        == 1
    )
    with (
        connect() as conn
    ):  # an undecided finding alone: the acknowledged delete goes ahead as before
        conn.execute(
            "UPDATE review_findings SET approval_status = 'pending', approved_by = NULL WHERE id = ?",
            (fid,),
        )
    assert (
        world.delete(
            "/api/documents/doc_sub?confirm=true&acknowledge_orphaned_findings=true",
            headers=h("u_admin"),
        ).status_code
        == 200
    )


def test_a_seal_row_is_never_deleted_or_rewritten_and_no_purge_is_built(world):
    run_id = _aim()
    _plant_seal(run_id)
    conn = connect()
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM record_seals")
    conn.rollback()
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE record_seals SET run_id = 'other'")
    conn.rollback()
    with pytest.raises(sealed_access.Refused):
        sealed_access.purge([run_id])
    with pytest.raises(sealed_access.Refused):
        sealed_access.purge()
    assert conn.execute("SELECT COUNT(*) FROM record_seals").fetchone()[0] == 1
    assert not hasattr(sealed_access, "purge_route")
    from app.main import app

    assert not [r for r in app.routes if "purge" in getattr(r, "path", "")]


# ------------------------------------------------------------------------------------------------------- who reads a sealed run

PAPER_GETS = ["general", "general/sheet"]


@pytest.mark.parametrize("sub", PAPER_GETS)
def test_a_person_who_is_not_admin_or_signer_gets_the_frame_on_every_route(world, sub):
    run_id = _aim()
    _plant_seal(run_id)
    for user in ("u_sub", "u_full"):
        r = world.get(f"/api/reviews/papers/doc_sub/{sub}", headers=h(user))
        assert r.status_code == 403, (user, sub, r.text[:200])
        detail = r.json()["detail"]
        assert detail["code"] == "record_sealed" and detail["frame"]["run_id"] == run_id
        assert detail["frame"]["points"] == 1 and detail["frame"]["sealed"] is True
        _no_secret(r.text, f"{user} GET papers/{{id}}/{sub}")
    assert _audit_rows(sealed_access.AUDIT_ACTION) == []


def test_a_run_route_of_a_sealed_run_answers_the_frame(world):
    run_id = _aim()
    _plant_seal(run_id)
    for sub in ("live", "pages"):
        r = world.get(f"/api/reviews/runs/{run_id}/{sub}", headers=h("u_full"))
        assert r.status_code == 403 and r.json()["detail"]["code"] == "record_sealed", (
            sub,
            r.text[:200],
        )
        _no_secret(r.text, f"runs/{{id}}/{sub}")


def test_the_admin_reads_in_full_and_each_read_writes_exactly_one_audit_row(world):
    run_id = _aim()
    _plant_seal(run_id)
    r = world.get("/api/reviews/papers/doc_sub/general", headers=h("u_admin"))
    assert r.status_code == 200, r.text[:300]
    assert (
        SECRET in r.text
    )  # the full read is the purpose of the seal for an administrator
    rows = _audit_rows(sealed_access.AUDIT_ACTION)
    assert (
        len(rows) == 1
        and rows[0]["resource_id"] == run_id
        and rows[0]["actor_user_id"] == "u_admin"
    )
    assert SECRET not in (rows[0]["detail"] or "")
    world.get("/api/reviews/papers/doc_sub/general", headers=h("u_admin"))
    assert len(_audit_rows(sealed_access.AUDIT_ACTION)) == 2
    from app import access

    admin = access.scope_for_user("u_admin")
    with sealed_access.request_context():  # one request that asks twice writes one row
        assert (
            sealed_access.may_read(admin, run_id)
            == sealed_access.may_read(admin, run_id)
            == sealed_access.FULL
        )
    assert len(_audit_rows(sealed_access.AUDIT_ACTION)) == 3


def test_the_signing_engineer_reads_in_full_only_while_every_document_is_open_to_them(
    world,
):
    from app import access

    run_id = _aim(signed_by="u_full")
    _plant_seal(run_id)
    assert (
        sealed_access.may_read(access.scope_for_user("u_full"), run_id)
        == sealed_access.FULL
    )
    assert len(_audit_rows(sealed_access.AUDIT_ACTION)) == 1
    assert (
        sealed_access.may_read(access.scope_for_user("u_sub"), run_id)
        == sealed_access.FRAME
    )  # reads the paper, did not sign

    # a signer who may not open a rule book the run used gets the frame (signing gives no access)
    with connect() as conn:
        conn.execute(
            "UPDATE aim_lines SET book_document_id = 'doc_std' WHERE run_id = ?",
            (run_id,),
        )
        conn.execute(
            "UPDATE aim_signoffs SET signed_by = 'u_sub' WHERE run_id = ?", (run_id,)
        )
    assert (
        sealed_access.may_read(access.scope_for_user("u_sub"), run_id)
        == sealed_access.FRAME
    )
    assert len(_audit_rows(sealed_access.AUDIT_ACTION)) == 1


def test_a_sealed_run_is_read_only_even_for_the_admin(world):
    run_id = _aim()
    _plant_seal(run_id)
    r = world.post(
        "/api/reviews/papers/doc_sub/general/decision",
        headers=h("u_admin"),
        json={"run_id": run_id, "comment_key": "1", "state": "accept"},
    )
    assert r.status_code == 403 and r.json()["detail"]["code"] == "record_sealed", (
        r.text[:200]
    )
    assert (
        connect()
        .execute(
            "SELECT COUNT(*) FROM aim_comment_decisions WHERE run_id = ?", (run_id,)
        )
        .fetchone()[0]
        == 1
    )


def test_an_unsealed_run_is_not_touched_by_the_seal_gate(world):
    _aim()
    r = world.get("/api/reviews/papers/doc_sub/general", headers=h("u_full"))
    assert r.status_code == 200 and SECRET in r.text, r.text[:300]
    assert _audit_rows(sealed_access.AUDIT_ACTION) == []


# ---------------------------------------------------------------- every reader outside the run's routes (planted faults)


def test_the_page_builder_refuses_a_sealed_run_outside_a_granted_request(
    world, monkeypatch
):
    from app import aim_review_signed_groups, aim_review_store, aim_review_view

    run_id = _aim()
    _plant_seal(run_id)
    conn = connect()
    run = aim_review_store.run(conn, run_id)
    read: list[str] = []
    lines = aim_review_store.lines
    monkeypatch.setattr(
        aim_review_store, "lines", lambda c, r: read.append(r) or lines(c, r)
    )
    with pytest.raises(aim_review_view.Sealed) as got:
        aim_review_view.build(conn, run)
    _no_secret(str(got.value), "aim_review_view.build")
    assert read == [], "the builder read a sealed run's lines before refusing it"
    with pytest.raises(aim_review_view.Sealed):
        aim_review_signed_groups.groups(conn, run, [])
    with sealed_access.granted([run_id]):
        assert SECRET in json.dumps(aim_review_view.build(conn, run))


def test_the_runs_list_shows_a_sealed_run_as_its_frame_for_everyone(world):
    run_id = _aim()
    _plant_seal(run_id)
    for user in ("u_full", "u_admin"):
        r = world.get("/api/reviews/runs", headers=h(user))
        assert r.status_code == 200, r.text[:200]
        _no_secret(r.text, f"{user} GET /api/reviews/runs")
        row = next(x for x in r.json()["runs"] if x["review_run_id"] == run_id)
        assert (
            row["equipment_tags"] == []
            and row["general_counts"] is None
            and "sealed" in row["not_shown"].lower()
        )
    from app import aim_review_runs

    [entry] = aim_review_runs.entries(connect(), frozenset({"doc_sub"}))
    _no_secret(json.dumps(entry), "aim_review_runs.entries")
    assert _audit_rows(sealed_access.AUDIT_ACTION) == []


def test_chat_database_tools_answer_a_sealed_review_with_its_frame_line(world):
    from app import chat_db_tools

    run_id = _aim()
    _plant_seal(run_id)
    got = chat_db_tools.latest_review(
        {"document_id": "doc_sub"}, allowed=frozenset({"doc_sub", "doc_std"})
    )
    _no_secret(json.dumps(got), "chat_db_tools.latest_review")
    assert (
        got["found"] is True
        and "sealed" in got["note"].lower()
        and "top_comments" not in got
    )


def test_the_learner_never_reads_a_sealed_earlier_review(world, monkeypatch):
    from app import aim_review_learner, aim_review_store, aim_review_view

    sealed_run = _aim(at="2026-01-01T00:00:00+00:00")
    open_run = _aim(at="2026-01-02T00:00:00+00:00")
    current = _aim(at="2026-02-01T00:00:00+00:00")
    _plant_seal(sealed_run)
    with connect() as conn:
        conn.execute("UPDATE aim_comment_decisions SET state = 'reject'")
    built: list[str] = []
    monkeypatch.setattr(
        aim_review_view,
        "build",
        lambda conn, run, *a, **k: built.append(run["run_id"]) or {"comments": []},
    )
    aim_review_learner.rejections(connect(), aim_review_store.run(connect(), current))
    assert built == [open_run], built  # the control is read; the sealed one never is


def test_the_export_never_picks_a_sealed_run(world):
    from app import export_status, submittal_review

    submittal_review.ensure_schema()
    run_id = str(uuid.uuid4())
    with connect() as conn:
        conn.execute(
            "INSERT INTO review_runs (id, submittal_document_id, status, outcome_json, created_at, updated_at)"
            " VALUES (?, 'doc_sub', 'completed', ?, ?, ?)",
            (run_id, json.dumps({"error": SECRET}), now(), now()),
        )
    assert (
        export_status.latest_run("doc_sub")["id"] == run_id
    )  # the control: the run is the export's latest
    _plant_seal(run_id)
    assert export_status.latest_run("doc_sub") is None


def test_claude_is_refused_a_sealed_run_and_a_deleted_document(world):
    from app import claude_approved

    run_id = _aim()
    with claude_approved.reviewing(run_id):
        assert (
            sealed_access.claude_stop(
                claude_approved.review_run(), claude_approved.carried()
            )
            is None
        )  # the control: not sealed yet
    _plant_seal(run_id)
    with claude_approved.reviewing(run_id):
        code, words = claude_approved.refusal()
    assert (
        code == claude_approved.NOT_APPROVED
        and "sealed" in words.lower()
        and SECRET not in words
    )
    _aim(paper="doc_std")
    assert _delete(world, "doc_std").status_code == 200
    with claude_approved.carrying(["doc_std", "doc_sub"]):
        code, words = claude_approved.refusal()
    assert (
        code == claude_approved.NOT_APPROVED
        and "deleted" in words
        and "doc_std" in words
    )


def test_the_mcp_server_never_hands_over_a_step_or_a_document_of_a_sealed_run(world):
    import importlib.util

    from app.aim_review import host_model
    from app.config import settings

    path = Path(__file__).resolve().parents[2] / "scripts" / "mcp_review_server.py"
    spec = importlib.util.spec_from_file_location("mcp_review_server_sealed_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    server = mod.Server(settings.data_dir)
    server.db_path = Path(settings.db_path)
    run_id = _aim()
    with connect() as conn:
        conn.execute(
            "INSERT INTO jobs (id, document_id, stage, state, started_at, updated_at, review_run_id)"
            " VALUES (?, 'doc_sub', 'aim_review', 'running', ?, ?, ?)",
            (str(uuid.uuid4()), now(), now(), run_id),
        )
    rid = "0001"
    host_model._write_atomic(
        server.root / "requests" / f"{rid}.json",
        {
            "id": rid,
            "run_id": run_id,
            "step": "aim_judge",
            "instructions": "",
            "material": f"{SECRET} material",
            "question": "",
        },
    )
    db = server._db()
    try:
        assert run_id in server._active_runs(
            db
        )  # the control: a running run is handed over
    finally:
        db.close()
    _plant_seal(run_id)
    got = server.review_next_step()
    _no_secret(json.dumps(got), "mcp review_next_step")
    assert (
        got["waiting"] == 0 and not (server.root / "requests" / f"{rid}.json").exists()
    )
    db = server._db()
    try:
        assert run_id not in server._active_runs(db)
    finally:
        db.close()


# ----------------------------------------------------------------------------------------------------------------- ratchets


def test_every_aim_column_is_filed_exactly_once(world):
    """Every column of every `aim_` table is filed in `document_refs.AIM_COLUMNS` (erased, sealed or kept) exactly once, and no
    filed column is gone. The tables come from the SOURCE (`tests/schema_scan.py`: every module, a table made lazily included),
    checked against the schema the store modules build: a table or column added later is decided before it ships."""
    from app import aim_review_store, aim_round2_store
    from tests import schema_scan

    declared, unresolved = schema_scan.scan(schema_scan.app_sources())
    assert not unresolved, f"table names the source scan cannot resolve: {unresolved}"
    conn = connect()
    aim_review_store.ensure_schema(conn)
    aim_round2_store.ensure(conn)
    built = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE 'aim\\_%' ESCAPE '\\'"
        )
    }
    in_source = {t for t in declared if t.startswith("aim_")}
    assert in_source <= built, (
        f"aim tables the source makes that no test builds: {sorted(in_source - built)}"
    )
    assert built == set(document_refs.AIM_COLUMNS), sorted(
        built ^ set(document_refs.AIM_COLUMNS)
    )
    for table in sorted(built):
        have = {
            r[1] for r in conn.execute(f"PRAGMA table_info({table})")
        } | declared.get(table, set())
        filed = [c for cols in document_refs.AIM_COLUMNS[table].values() for c in cols]
        assert sorted(filed) == sorted(set(filed)), f"{table}: a column filed twice"
        assert have == set(filed), (
            f"{table}: not filed {sorted(have - set(filed))}, gone {sorted(set(filed) - have)}"
        )
        for column in document_refs.aim_erased_columns(table):
            assert (
                document_refs.REGISTRY[(table, column)][0]
                == document_refs.ERASED_ON_DELETE
            )


def _unfiled(sources: dict[str, str]) -> set[tuple[str, str]]:
    from tests import schema_scan

    declared, _ = schema_scan.scan(sources)
    pattern = re.compile(document_refs.REFERENCE_COLUMN_PATTERN)
    return {
        (t, c)
        for t, cols in declared.items()
        if t not in document_refs.NOT_REFERENCES
        for c in cols
        if pattern.search(c) and (t, c) not in document_refs.REGISTRY
    }


def test_every_table_the_source_makes_with_a_document_column_is_filed_and_the_old_gaps_only_shrink():
    """EVERY table any module declares (not only the ones a test schema builds): a column naming a document is filed in
    `document_refs.REGISTRY`, or is one of the gaps found on 16 Dec 2026 (`NOT_YET_FILED`, which may only shrink)."""
    from tests import schema_scan

    unfiled = _unfiled(schema_scan.app_sources())
    assert unfiled <= schema_scan.NOT_YET_FILED, (
        f"file these in app/document_refs.py: {sorted(unfiled - schema_scan.NOT_YET_FILED)}"
    )
    assert schema_scan.NOT_YET_FILED <= unfiled, (
        f"now filed: remove from NOT_YET_FILED {sorted(schema_scan.NOT_YET_FILED - unfiled)}"
    )


def test_a_new_lazily_made_table_naming_a_document_fails_the_ratchet_until_it_is_filed():
    planted = {
        "planted_store.py": 'TABLE = "planted_notes"\n'
        'def ensure(conn):\n    conn.execute(f"""CREATE TABLE IF NOT EXISTS {TABLE} (\n        id TEXT PRIMARY KEY,\n'
        '        source_document_id TEXT NOT NULL,\n        text TEXT\n    )""")\n'
        '    conn.execute(f"ALTER TABLE {TABLE} ADD COLUMN later_document_id TEXT")\n',
        "planted_other.py": "from .planted_store import TABLE\n"
        'add_column_if_missing(conn, TABLE, "third_document_id", "TEXT")\n',
    }
    assert _unfiled(planted) == {
        ("planted_notes", "source_document_id"),
        ("planted_notes", "later_document_id"),
        ("planted_notes", "third_document_id"),
    }


def test_every_module_that_reads_the_review_tables_is_listed_with_how_a_sealed_run_is_kept_from_it():
    repo = Path(__file__).resolve().parents[2]
    pattern = re.compile(
        r"aim_review_store|\baim_(runs|lines|comment_decisions|signoffs|issued_copies|issues|issue_links|"
        r"checklists)\b"
    )
    found = set()
    for base, prefix in (
        (repo / "backend" / "app", ""),
        (repo / "scripts", "scripts/"),
        (repo / "backend" / "scripts", "scripts/"),
    ):
        for path in base.rglob("*.py") if base.is_dir() else ():
            if pattern.search(path.read_text(encoding="utf-8")):
                found.add(
                    prefix + "/".join(path.relative_to(base).with_suffix("").parts)
                )
    missing = sorted(found - set(sealed_access.READERS))
    assert not missing, (
        f"list in sealed_access.READERS with how a sealed run is kept from it: {missing}"
    )
    stale = sorted(set(sealed_access.READERS) - found)
    assert not stale, (
        f"sealed_access.READERS lists modules that no longer read the tables: {stale}"
    )
    for module, how in {**sealed_access.READERS, **sealed_access.GATES}.items():
        if how.startswith("CALLS sealed_access"):
            name = module.removeprefix("scripts/")
            base = (
                repo / "scripts"
                if module.startswith("scripts/")
                else repo / "backend" / "app"
            )
            assert "sealed_access" in (base / f"{name}.py").read_text(
                encoding="utf-8"
            ), module


# ------------------------------------------------------------------------------------------------- reviewers' round (16 Dec)


def _round2(later_run: str, earlier_paper: str) -> None:
    """A Round 2 record of `later_run` carrying one comment of `earlier_paper` (its words hold SECRET)."""
    from app import aim_round2_store

    conn = connect()
    with conn:
        aim_round2_store.record(
            conn,
            later_run,
            {
                "earlier_document_id": earlier_paper,
                "earlier_run_id": "aim-earlier-000",
                "signed": True,
            },
            [
                {
                    "earlier_n": 1,
                    "field": f"{SECRET} r2 field",
                    "comment": f"{SECRET} r2 comment",
                    "paper_says": f"{SECRET} r2 says",
                    "books": ["doc_std"],
                }
            ],
            0,
        )
        conn.execute(
            "UPDATE aim_round2_rows SET quote = ? WHERE run_id = ?",
            (f"{SECRET} r2 quote", later_run),
        )


def _earlier_revision(tmp_path) -> None:
    add_document("doc_old", "SUBMITTAL-A-001-rev0.pdf", tmp_path)
    with connect() as conn:
        conn.execute(
            "INSERT INTO document_role_access (document_id, role_id, permission, granted_at) VALUES"
            " ('doc_old', 'r_admin', 'read', ?)",
            (now(),),
        )


def _round2_text(run_id: str) -> str:
    return json.dumps(
        [
            dict(r)
            for r in connect().execute(
                "SELECT * FROM aim_round2_rows WHERE run_id = ?", (run_id,)
            )
        ]
    )


def test_round_2_copies_are_erased_with_an_unsigned_run_when_its_paper_is_deleted(
    world,
):
    run_id = _aim()
    _round2(run_id, "doc_std")
    r = _delete(world, "doc_sub")
    assert r.status_code == 200, r.text
    _no_secret(_round2_text(run_id), "aim_round2_rows after the paper's delete")
    assert (
        connect()
        .execute("SELECT COUNT(*) FROM aim_round2_rows WHERE run_id = ?", (run_id,))
        .fetchone()[0]
        == 1
    )


def test_a_deleted_earlier_revision_erases_its_copied_comments_in_an_unsigned_later_run(
    world, tmp_path
):
    _earlier_revision(tmp_path)
    run_id = _aim()
    _round2(run_id, "doc_old")
    r = _delete(world, "doc_old")
    assert r.status_code == 200, r.text
    _no_secret(
        _round2_text(run_id), "aim_round2_rows after the earlier revision's delete"
    )
    assert not sealed_access.is_sealed(
        connect(), run_id
    )  # the later run's own review stays as it was
    assert SECRET in json.dumps(
        [
            dict(x)
            for x in connect().execute(
                "SELECT * FROM aim_lines WHERE run_id = ?", (run_id,)
            )
        ]
    )


def test_a_deleted_earlier_revision_seals_a_signed_later_run_and_narrow_readers_get_the_plain_line(
    world, tmp_path
):
    _earlier_revision(tmp_path)
    run_id = _aim(signed_by="u_full")
    _round2(run_id, "doc_old")
    r = _delete(world, "doc_old")
    assert r.status_code == 200, r.text
    conn = connect()
    assert [s["cause"] for s in sealed_access.seals_of(conn, run_id)] == ["earlier"]
    assert SECRET in _round2_text(run_id)  # sealed, byte for byte
    got = world.get("/api/reviews/papers/doc_sub/general", headers=h("u_sub"))
    assert got.status_code == 403 and "earlier revision" in got.text, got.text[:300]
    _no_secret(got.text, "GET general after the earlier revision's delete")
    from app import aim_round2_sheet  # noqa: F401 - its rows are read only through the run's build, refused while sealed
    from app import aim_review_store, aim_review_view

    with pytest.raises(aim_review_view.Sealed):
        aim_review_view.build(conn, aim_review_store.run(conn, run_id))


def _start_running(paper="doc_sub", book="doc_std") -> str:
    run_id = _aim(paper=paper, book=book)
    with connect() as conn:
        conn.execute(
            "UPDATE aim_runs SET status = 'running', finished_at = NULL WHERE run_id = ?",
            (run_id,),
        )
    return run_id


def test_a_document_a_running_review_uses_is_not_deleted_paper_or_rule_book(world):
    run_id = _start_running()
    for doc in ("doc_sub", "doc_std"):
        r = _delete(world, doc)
        assert r.status_code == 409, r.text
        assert "being reviewed now" in r.text and run_id in r.text
        assert (
            connect().execute("SELECT 1 FROM documents WHERE id = ?", (doc,)).fetchone()
            is not None
        )
    with connect() as conn:
        conn.execute("UPDATE aim_runs SET status = 'done' WHERE run_id = ?", (run_id,))
    assert _delete(world, "doc_std").status_code == 200


def test_a_book_only_on_the_list_shown_before_the_start_blocks_its_delete_while_queued(
    world,
):
    run_id = _aim(book=None)
    with connect() as conn:
        conn.execute(
            "UPDATE aim_runs SET status = 'queued', finished_at = NULL WHERE run_id = ?",
            (run_id,),
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS review_shown_lists (run_id TEXT PRIMARY KEY, documents_json TEXT)"
        )
        conn.execute(
            "INSERT INTO review_shown_lists (run_id, documents_json) VALUES (?, ?)",
            (run_id, json.dumps([{"document_id": "doc_std"}])),
        )
    assert _delete(world, "doc_std").status_code == 409


def test_a_run_whose_paper_or_book_went_mid_run_writes_nothing_more(world):
    """Belt and braces: the run's end, the editor pass and Round 2's statuses refuse a run whose paper is gone or that is sealed."""
    from app import (
        aim_review_editor_pass,
        aim_review_store,
        aim_round2_store,
        sealed_delete,
    )

    run_id = _start_running()
    _round2(run_id, "doc_std")
    _plant_seal(
        run_id, "doc_std", "book"
    )  # a rule book deleted mid-run (as if the refusal above had been missed)
    conn = connect()
    with pytest.raises(sealed_delete.WriteRefused):
        aim_review_store.finish_run(
            conn,
            run_id,
            {"status": "done", "lines": [{"label": "Pass", "comment": "NEW-TEXT"}]},
            now(),
        )
    assert (
        conn.execute(
            "SELECT status FROM aim_runs WHERE run_id = ?", (run_id,)
        ).fetchone()[0]
        == "failed"
    )
    assert "NEW-TEXT" not in json.dumps(
        [
            dict(x)
            for x in conn.execute("SELECT * FROM aim_lines WHERE run_id = ?", (run_id,))
        ]
    )
    with pytest.raises(sealed_delete.WriteRefused):
        aim_review_editor_pass._store(conn, run_id, {"groups": ["NEW-TEXT"]}, [])
    aim_round2_store.keep(
        conn,
        run_id,
        {"round2": {"rows": [{"n": 1, "status": "open", "quote": "NEW-TEXT"}]}},
    )
    assert "NEW-TEXT" not in json.dumps(
        [
            dict(x)
            for x in conn.execute("SELECT * FROM aim_runs WHERE run_id = ?", (run_id,))
        ]
    )
    assert "NEW-TEXT" not in _round2_text(run_id)
    paper_gone = _start_running(paper="doc_std", book=None)
    with connect() as c:
        c.execute("PRAGMA foreign_keys = OFF")
        c.execute(
            "DELETE FROM documents WHERE id = 'doc_std'"
        )  # as if the in-flight refusal had been missed
        document_refs.record_document_deleted(c, "doc_std", {}, actor=None)
    with pytest.raises(sealed_delete.WriteRefused):
        aim_review_store.finish_run(
            connect(), paper_gone, {"status": "done", "lines": []}, now()
        )


def test_a_seal_row_cannot_be_replaced_by_insert_or_replace(world):
    run_id = _aim()
    _plant_seal(run_id)
    conn = connect()
    [seal] = conn.execute(
        "SELECT * FROM record_seals WHERE run_id = ?", (run_id,)
    ).fetchall()
    with pytest.raises(sqlite3.DatabaseError):
        with conn:
            conn.execute(
                "INSERT OR REPLACE INTO record_seals (id, run_id, cause_document_id, cause, sealed_at) VALUES (?, ?, ?, ?, ?)",
                (seal["id"], "aim-other", "doc_other", "paper", now()),
            )
    assert dict(
        conn.execute(
            "SELECT * FROM record_seals WHERE id = ?", (seal["id"],)
        ).fetchone()
    ) == dict(seal)


def _deleted_paper_signed_by(world, user="u_full") -> str:
    run_id = _aim(signed_by=user, issued=True)
    assert _delete(world, "doc_sub").status_code == 200
    return run_id


def test_an_administrator_opens_a_sealed_review_of_a_deleted_paper_with_one_audit_row(
    world,
):
    run_id = _deleted_paper_signed_by(world)
    r = world.get("/api/reviews/papers/doc_sub/general", headers=h("u_admin"))
    assert r.status_code == 200 and SECRET in r.text, r.text[:300]
    assert len(_audit_rows(sealed_access.AUDIT_ACTION)) == 1
    live = world.get(f"/api/reviews/runs/{run_id}/live", headers=h("u_admin"))
    assert live.status_code == 200, live.text[:300]
    sheet = world.get(
        "/api/reviews/papers/doc_sub/general/sheet?copy=contractor",
        headers=h("u_admin"),
    )
    # the route resolves the deleted paper's sealed run (the invented sign-off's digest is not a real one, so the copy's own
    # rule may answer 409; never "no document with that id")
    assert sheet.status_code in (200, 409) and "no document" not in sheet.text, (
        sheet.text[:300]
    )
    listed = world.get("/api/reviews/runs", headers=h("u_admin")).json()["runs"]
    assert run_id in [x["review_run_id"] for x in listed]


def test_the_signing_engineer_opens_a_sealed_review_of_a_deleted_paper(world):
    run_id = _deleted_paper_signed_by(world, "u_sub")
    r = world.get("/api/reviews/papers/doc_sub/general", headers=h("u_sub"))
    assert r.status_code == 200 and SECRET in r.text, r.text[:300]
    assert len(_audit_rows(sealed_access.AUDIT_ACTION)) == 1
    assert run_id in [
        x["review_run_id"]
        for x in world.get("/api/reviews/runs", headers=h("u_sub")).json()["runs"]
    ]


def test_another_user_gets_the_plain_line_for_a_sealed_review_of_a_deleted_paper(world):
    run_id = _deleted_paper_signed_by(world)
    for user in ("u_sub", "u_none"):
        r = world.get("/api/reviews/papers/doc_sub/general", headers=h(user))
        assert r.status_code == 403, r.text[:300]
        assert r.json()["detail"]["message"].startswith(
            "Sealed: its paper was deleted on "
        ), r.text[:300]
        _no_secret(r.text, f"{user} GET general of a deleted paper")
        r = world.get(f"/api/reviews/runs/{run_id}/live", headers=h(user))
        assert r.status_code == 403 and "Sealed: its paper was deleted" in r.text
        assert run_id not in [
            x["review_run_id"]
            for x in world.get("/api/reviews/runs", headers=h(user)).json()["runs"]
        ]
    assert _audit_rows(sealed_access.AUDIT_ACTION) == []


def test_a_review_sealed_by_a_deleted_book_says_so_not_the_unreadable_book_line(world):
    run_id = _aim(book="doc_std")
    assert _delete(world, "doc_std").status_code == 200
    r = world.get("/api/reviews/papers/doc_sub/general", headers=h("u_sub"))
    assert (
        r.status_code == 403 and "Sealed: a rule book it used was deleted on" in r.text
    ), r.text[:300]
    assert "you cannot open" not in r.text
    row = next(
        x
        for x in world.get("/api/reviews/runs", headers=h("u_sub")).json()["runs"]
        if x["review_run_id"] == run_id
    )
    assert row["not_shown"].startswith("Sealed: a rule book it used was deleted on")


def test_the_signing_engineer_opens_a_review_sealed_by_a_deleted_book_past_the_rule_5_count(
    world,
):
    """The seal rule decides a sealed run; rule 5's count (a deleted book counts as hidden) is not applied to it on top."""
    _aim(book="doc_std", signed_by="u_full")
    assert _delete(world, "doc_std").status_code == 200
    r = world.get("/api/reviews/papers/doc_sub/general", headers=h("u_full"))
    assert r.status_code == 200 and SECRET in r.text, r.text[:300]
    assert len(_audit_rows(sealed_access.AUDIT_ACTION)) == 1


# ------------------------------------------------------------------------------------------------- review round 3 (16 Dec)
def test_a_rule_book_the_scope_step_added_and_that_went_mid_run_seals_the_run_at_its_end(world):
    """A Local only run (no list shown) whose scope step adds a rule book during the run: `in_flight` cannot see it, so its delete
    succeeds; the run's end then stores its lines SEALED (cause book, naming that delete's audit row), never unsealed."""
    from app import aim_review_store

    run_id = _start_running(book=None)
    assert _delete(world, "doc_std").status_code == 200  # nothing named it yet
    [deleted] = _audit_rows("document.deleted")
    aim_review_store.finish_run(
        connect(),
        run_id,
        {"status": "done", "lines": [{"label": "Not met", "comment": "NEW-TEXT", "book_document_id": "doc_std"}]},
        now(),
    )
    conn = connect()
    [seal] = conn.execute("SELECT * FROM record_seals WHERE run_id = ?", (run_id,)).fetchall()
    assert (seal["cause"], seal["cause_document_id"], seal["delete_audit_id"]) == ("book", "doc_std", deleted["id"])
    assert sealed_access.is_sealed(conn, run_id)
    r = world.get("/api/reviews/papers/doc_sub/general", headers=h("u_sub"))
    assert r.status_code == 403 and "NEW-TEXT" not in r.text, r.text[:300]


def test_a_review_that_starts_between_the_check_and_the_delete_is_seen_inside_the_write_lock(world, monkeypatch):
    """The race: a review starts after the first in-flight check. The delete asks again inside its own BEGIN IMMEDIATE and is
    refused; nothing is removed."""
    from app import document_derived

    run_id = _aim(book="doc_std")
    real = document_derived.refusal

    def start_a_review_now(conn, document_id):
        with connect() as other:
            other.execute("UPDATE aim_runs SET status = 'running', finished_at = NULL WHERE run_id = ?", (run_id,))
        return real(conn, document_id)

    monkeypatch.setattr(document_derived, "refusal", start_a_review_now)
    r = _delete(world, "doc_std")
    assert r.status_code == 409 and "being reviewed now" in r.text, r.text[:300]
    assert connect().execute("SELECT 1 FROM documents WHERE id = 'doc_std'").fetchone() is not None
    assert _audit_rows("document.deleted") == []


def _text_of(table: str, where: str, args: tuple) -> str:
    return json.dumps([dict(r) for r in connect().execute(f"SELECT * FROM {table} WHERE {where}", args)], default=str)


def test_ocr_boxes_and_their_page_records_go_with_the_document_even_under_the_older_trigger(world):
    from app import ocr_box_import

    with connect() as conn:
        for s in ocr_box_import._STATEMENTS:
            conn.execute(s)
        # a database made before the rule: the older, never-deletable trigger
        conn.execute("DROP TRIGGER ocr_box_no_delete")
        conn.execute(
            "CREATE TRIGGER ocr_box_no_delete BEFORE DELETE ON ocr_box BEGIN SELECT RAISE(ABORT, 'append-only'); END"
        )
        for doc in ("doc_sub", "doc_std"):
            conn.execute("INSERT INTO ocr_box (document_id, page_no, seq, text) VALUES (?, 1, 1, ?)", (doc, SECRET))
            conn.execute("INSERT INTO ocr_box_page (document_id, page_no, engine) VALUES (?, 1, 'x')", (doc,))
    assert _delete(world, "doc_sub").status_code == 200
    assert SECRET not in _text_of("ocr_box", "document_id = ?", ("doc_sub",))
    assert _text_of("ocr_box_page", "document_id = ?", ("doc_sub",)) == "[]"
    assert SECRET in _text_of("ocr_box", "document_id = ?", ("doc_std",))  # another document's rows stay
    with pytest.raises(sqlite3.DatabaseError):  # still append-only while its document exists
        with connect() as conn:
            conn.execute("DELETE FROM ocr_box WHERE document_id = 'doc_std'")


def test_drawing_picture_readings_and_cached_model_answers_go_with_the_document(world):
    from app import agent_review_reuse, picture_stage, pid_reading

    with connect() as conn:
        pid_reading.ensure(conn)
        picture_stage.create_table(conn)
        agent_review_reuse.ensure_tables(conn)
        conn.execute(
            "INSERT INTO pid_drawing_readings (document_id, page_no, file_sha256, version, state, method, reading, at)"
            " VALUES ('doc_sub', 1, 'f', 'v', 'read', 'm', ?, 't')",
            (SECRET,),
        )
        conn.execute(
            "INSERT INTO page_picture_reads (document_id, page_no, state, reason, at) VALUES ('doc_sub', 1, 'read', ?, 't')",
            (SECRET,),
        )
        conn.execute(
            "INSERT INTO agent_review_answer (request_key, prompt_version, model, max_tokens, answer_json, from_run_id,"
            " submittal_document_id, created_at) VALUES ('k1', 'p', 'm', 1, ?, 'r1', 'doc_sub', 't')",
            (json.dumps({"x": SECRET}),),
        )
    assert _delete(world, "doc_sub").status_code == 200
    assert SECRET not in _text_of("pid_drawing_readings", "1", ())
    assert SECRET not in _text_of("page_picture_reads", "1", ())
    assert SECRET not in _text_of("agent_review_answer", "1", ())


def test_older_review_rule_quotes_from_a_deleted_rule_book_are_erased_unless_that_review_was_issued(world):
    from app import agent_review_schema, crs_issue

    crs_issue.ensure_schema()
    with connect() as conn:
        for s in agent_review_schema._STATEMENTS:
            if s.split("(", 1)[0].rstrip().endswith(" agent_review_rule"):
                conn.execute(s)
        for run in ("old-open", "old-issued"):
            conn.execute(
                "INSERT INTO agent_review_rule (run_id, rule_key, asked, quote, standard_document_id) VALUES (?, 'k', 1, ?, ?)",
                (run, SECRET, "doc_std"),
            )
        conn.execute(
            "INSERT INTO crs_issued_copies (id, review_run_id, filename, sha256, size_bytes, path, issued_by, issued_at)"
            " VALUES ('c1', 'old-issued', 'f.xlsx', 's', 1, 'p', 'u_admin', 't')"
        )
    assert _delete(world, "doc_std").status_code == 200
    assert SECRET not in _text_of("agent_review_rule", "run_id = ?", ("old-open",))
    assert SECRET in _text_of("agent_review_rule", "run_id = ?", ("old-issued",))  # the signed record is kept


def test_point_decisions_and_added_points_on_a_deleted_paper_are_erased_in_place(world):
    from app import review_point_decisions

    review_point_decisions.ensure_schema()
    with connect() as conn:
        conn.execute(
            "INSERT INTO review_point_decision (id, paper_document_id, point_id, state, text, original, reason, decided_by,"
            " decided_at) VALUES ('d1', 'doc_sub', 'p1', 'edit', ?, ?, ?, 'u_full', 't')",
            (SECRET, SECRET, SECRET),
        )
        conn.execute(
            "INSERT INTO review_point_added (id, paper_document_id, text, added_by, added_at)"
            " VALUES ('a1', 'doc_sub', ?, 'u_full', 't')",
            (SECRET,),
        )
    assert _delete(world, "doc_sub").status_code == 200
    decision = _text_of("review_point_decision", "id = 'd1'", ())
    assert SECRET not in decision and "u_full" in decision  # who decided and when stay
    assert SECRET not in _text_of("review_point_added", "id = 'a1'", ())


def test_rules_compiled_from_a_deleted_rule_book_go_while_held_and_are_retired_once_decided(world):
    from app import standards_compiler

    standards_compiler.ensure_schema()
    with connect() as conn:
        conn.execute(
            "INSERT INTO compile_runs (id, standard_document_id, standard, rule_version, prompt_version, text_sha256,"
            " counts_json, created_at) VALUES ('cr1', 'doc_std', 'STD-A-001', 2, 'p', 't', '{}', 't')"
        )
        for rid, status in (("held1", "held"), ("ok1", "approved")):
            conn.execute(
                "INSERT INTO compiled_rules (id, run_id, rule_version, standard_document_id, standard, applies_to, field,"
                " clause, page, quote, status, model, prompt_version, text_sha256, created_at)"
                " VALUES (?, 'cr1', 2, 'doc_std', 'STD-A-001', 'x', 'f', '1.1', 1, ?, ?, 'm', 'p', 't', 't')",
                (rid, SECRET, status),
            )
    assert _delete(world, "doc_std").status_code == 200
    rows = {r["id"]: dict(r) for r in connect().execute("SELECT * FROM compiled_rules")}
    assert set(rows) == {"ok1"} and rows["ok1"]["status"] == "retired"
    assert SECRET not in json.dumps(rows)


def test_a_rule_book_the_approved_rule_book_cites_is_not_deleted(world):
    from app import rulebook_v2_schema

    with connect() as conn:
        for s in rulebook_v2_schema._TABLE_SQL:
            if s.split("(", 1)[0].rstrip().endswith(" rulebook_snapshot"):
                conn.execute(s)
        conn.execute(
            "INSERT INTO rulebook_snapshot (id, compile_run_id, standard_document_id, snapshot_hash, rules_total,"
            " rules_in_force, counts_json, created_by, created_at) VALUES ('s1', 'cr1', 'doc_std', ?, 1, 1, '{}', 'u', 't')",
            ("a" * 64,),
        )
    r = _delete(world, "doc_std")
    assert r.status_code == 409, r.text[:300]
    assert r.json()["detail"]["message"] == (
        "This rule book cannot be deleted: 1 approved rule(s) rest on it. An administrator must retire those rules first;"
        " nothing was removed."
    )
    assert connect().execute("SELECT 1 FROM documents WHERE id = 'doc_std'").fetchone() is not None


def _properly_signed_and_issued(world) -> str:
    """A signed, issued run whose sign-off digest is the real one, so the contractor copy is served byte for byte."""
    from app import aim_review_signoff

    run_id = _aim(signed_by="u_full", issued=True)
    with connect() as conn:
        conn.execute(
            "UPDATE aim_signoffs SET decisions_digest = ? WHERE run_id = ?",
            (aim_review_signoff.digest(conn, run_id), run_id),
        )
    assert _delete(world, "doc_sub").status_code == 200
    return run_id


def test_the_admin_and_the_signer_download_the_files_of_a_deleted_papers_sealed_review_and_others_get_the_line(world):
    run_id = _properly_signed_and_issued(world)
    url = f"/api/reviews/papers/doc_sub/general/sheet?run_id={run_id}"
    for user in ("u_admin", "u_full"):
        before = len(_audit_rows(sealed_access.AUDIT_ACTION))
        team = world.get(url, headers=h(user))
        assert team.status_code == 200, (user, team.status_code, team.text[:300])
        assert len(_audit_rows(sealed_access.AUDIT_ACTION)) == before + 1
    before = len(_audit_rows(sealed_access.AUDIT_ACTION))
    copy = world.get(url + "&copy=contractor", headers=h("u_admin"))
    assert copy.status_code == 200 and copy.content == BLOB, copy.text[:300]
    assert len(_audit_rows(sealed_access.AUDIT_ACTION)) == before + 1
    # admin only, never a 500; a REFUSED request read nothing, so it writes no `sealed.read` row
    assert world.get(url + "&copy=contractor", headers=h("u_full")).status_code == 403
    assert len(_audit_rows(sealed_access.AUDIT_ACTION)) == before + 1
    assert world.get("/api/reviews/papers/doc_sub/general?run_id=aim-none", headers=h("u_admin")).status_code >= 400
    assert len(_audit_rows(sealed_access.AUDIT_ACTION)) == before + 1
    for user in ("u_sub", "u_none"):
        for extra in ("", "&copy=contractor", "&copy=crs"):
            r = world.get(url + extra, headers=h(user))
            assert r.status_code == 403 and "Sealed: its paper was deleted on" in r.text, (user, extra, r.text[:300])
            _no_secret(r.text, f"{user} sheet{extra}")


def test_the_same_issue_step_skips_a_run_sealed_at_its_end(world):
    """A run sealed at its end (a rule book deleted while it ran) is never handed to the same-issue step: nothing sent or written."""
    from app import aim_review_issues, aim_review_same_issue

    run_id = _aim(book="doc_std")
    with connect() as conn:
        conn.execute(
            "UPDATE aim_runs SET issue_record_version = ? WHERE run_id = ?", (aim_review_issues.ISSUE_RECORD, run_id)
        )
    _plant_seal(run_id, "doc_std", "book")
    conn = connect()
    before = conn.execute("SELECT calls_json FROM aim_runs WHERE run_id = ?", (run_id,)).fetchone()[0]
    assert aim_review_same_issue.run_step(conn, run_id) == {"status": "skipped"}
    assert conn.execute("SELECT calls_json FROM aim_runs WHERE run_id = ?", (run_id,)).fetchone()[0] == before
