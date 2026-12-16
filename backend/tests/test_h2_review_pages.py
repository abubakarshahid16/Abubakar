"""Page by page: what a general review understood of its paper, what it did not, and why (`aim_review_pages`). Invented values only."""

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


def _pages(unread_code: str | None, *, local: bool = False) -> None:
    """Seven pages: 1-2 text layer, 3 recognised, 4 picture reading, 5 recorded not read, 6 recognition failed (recorded), 7 nothing held."""
    with db.connect() as conn:
        conn.execute("UPDATE documents SET page_count = 7 WHERE id = ?", (PAPER,))
        for n in range(1, 8):
            text = TEXT if n in (1, 2, 3, 4) else ""
            conn.execute("INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?,?,?,?,0)", (PAPER, n, text, len(text)))
            conn.execute(
                "INSERT INTO page_ledger (document_id, page_no, native_status, ocr_status, index_status, updated_at) VALUES (?,?,?,?,?,'x')",
                (PAPER, n, "text" if n in (1, 2) else "needs_ocr", "not_required", "retrievable"))  # fmt: skip
        conn.execute(
            "INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no, error)"
            " VALUES (?,3,?,?, 'e','m',200,3,1.0,'x',0,NULL)", (PAPER, TEXT, len(TEXT)))  # fmt: skip
        conn.execute(
            "INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no, error)"
            " VALUES (?,6,'',0, 'e','m',200,0,1.0,'x',0,'failed')", (PAPER,))  # fmt: skip
        DP.put(conn, PAPER, "page", 4, method=DP.CLAUDE_MCP, state=DP.READ, text="a valve sketch", page_no=4)
        calls = [{"step": "aim_judge", "model": "m", "usd": 0, "ok": True}]
        if unread_code is not None:
            calls.append({"step": "aim_unread_pages", "code": unread_code, "ok": True})
        conn.execute(f"UPDATE {aim_review_store.RUNS} SET calls_json = ? WHERE run_id = ?", (json.dumps(calls), RUN))
        conn.commit()


def _get(run=RUN, allowed=(PAPER, BOOK)):
    return client(*allowed).get(f"/api/reviews/runs/{run}/pages")


def _get_listed():
    with db.connect() as conn:
        calls = [{"step": "aim_unread_pages", "code": "page 5: no_text", "ok": True}]
        conn.execute(f"UPDATE {aim_review_store.RUNS} SET calls_json = ? WHERE run_id = ?", (json.dumps(calls), RUN))
        conn.commit()
    return _get().json()


def test_each_page_says_how_it_was_read_what_it_was_used_for_and_why_not(world):  # noqa: F811
    _pages("page 5: no_text; page 6: picture_reading_failed")
    body = _get().json()
    by = {p["page"]: p for p in body["pages"]}
    assert [by[n]["how"] for n in range(1, 8)] == ["text layer", "text layer", "recognised text", "picture reading", "not read", "not read", "not read"]
    assert "no picture reading came back" in by[5]["why"] and by[6]["why"] == "its picture reading failed"
    # a page the run's list does not name but nothing is held for is NOT read, never "empty"
    assert by[7]["why"] and "empty" not in by[7]["sentence"] and by[7]["how"] == "not read"
    # lines cite pages 3..8 (invented fixture): page 3 holds one sent comment
    assert by[3]["comments"] == 1 and by[3]["sentence"].startswith("Page 3: read from text the local recognition took off")
    assert by[5]["sentence"].startswith("Page 5: not read: ")
    t = body["totals"]
    assert t["pages"] == 7 and t["read"] == 4 and t["not_read"] == 3 and t["read_by"]["text layer"] == 2
    assert body["record"] == "listed" and body["record_words"] is None


def test_an_all_read_record_and_a_part_not_read(world):  # noqa: F811
    _pages("page 2: picture_part_not_read")
    body = _get().json()
    two = body["pages"][1]
    assert two["how"] == "text layer" and two["part_not_read"] and "drawing itself" in two["part_not_read"]
    assert "Its picture part was not read" in two["sentence"]
    assert body["totals"]["picture_part_not_read"] == 1


def test_a_run_with_no_record_never_claims_its_pages_read(world):  # noqa: F811
    _pages(None)
    body = _get().json()
    assert body["record"] == "not_recorded" and body["record_words"]
    assert body["totals_are"] == "the library's" and _get_listed()["totals_are"] == "this review's"
    assert all(p["not_recorded_by_run"] for p in body["pages"])
    assert all("(this review did not record it)" in p["sentence"] for p in body["pages"])


def test_a_local_only_review_says_no_picture_was_sent(world, monkeypatch):  # noqa: F811
    from app import aim_review_local_view

    _pages("page 5: no_text")
    monkeypatch.setattr(aim_review_local_view, "engine_of", lambda conn, run: {"local": True})
    body = _get().json()
    assert "no page picture was sent" in body["pages"][4]["sentence"] and body["engine_local"] is True


def test_the_route_has_the_runs_own_access_and_is_404_for_the_rest(world):  # noqa: F811
    _pages("page 5: no_text")
    assert _get(allowed=(BOOK,)).status_code == 404  # a paper the caller may not read is not found
    assert _get("no-such-run").status_code == 404
    assert _get(allowed=(PAPER, BOOK)).status_code == 200
    got = client(PAPER, BOOK).get(f"/api/reviews/runs/{RUN}/pages?x=1")
    assert got.status_code in (400, 422)


def test_a_run_that_has_not_ended_is_refused(world):  # noqa: F811
    _pages("page 5: no_text")
    with db.connect() as conn:
        conn.execute(f"UPDATE {aim_review_store.RUNS} SET status = 'running' WHERE run_id = ?", (RUN,))
        conn.commit()
    assert _get().status_code == 409
