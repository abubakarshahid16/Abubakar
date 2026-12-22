"""GOAL 4, END TO END, ON A PRACTICE SETUP (a temporary database and data folder; never the live ports, never the live database):
"understand newly uploaded standards by itself and use them in later reviews", with every AI step on the Claude app (Claude-only
reasoning; a thread plays the connected app and answers the way it writes: words around one fenced JSON object).

  1. An INVENTED standard is made as a PDF through `pdf_guard` and UPLOADED through the app's own route, then read by the ingestion
     worker (text layer; nothing is recognised by a model).
  2. An administrator records it as a company standard with its number; it is put on the owner's approved list.
  3. It is COMPILED into rules on the Claude app (`standards_compiler` -> the batch-to-queue adapter, step "standards-compile",
     USD 0): code verifies every quote on its page; the rules are stored HELD (not approved).
  4. A LATER general review of an invented datasheet that cites the standard, started with the one Review button (plan shown,
     then start), uses the new standard: a point rests on the new book's clause and quote. The review reads the book's PAGES (it
     does not read compiled rules yet), so the point says exactly that on the team sheet ("rule read from the rule book's text; no
     compiled rule used; not yet approved by an engineer"), labelled "AI, to be checked"; the compiled rule of the same clause is
     recorded separately as held, not approved (`rule_approval.compiled_status`).

What is proven: a new standard is understood (compiled, verified, held) and used in a later review through its pages. What is NOT
claimed: that a review uses compiled rules (it does not yet; docs/claude-only-inventory.md).

Invented values only."""

from __future__ import annotations

import io
import json
import re
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import (
    aim_review_jobs,
    claude_approved,
    claude_batch_app,
    claude_host,
    claude_only,
    db,
    job_queue,
    pdf_guard,
    rule_approval,
    standards_compiler,
)
from app.aim_review import engine as method_engine
from app.aim_review import host_model
from app.config import settings
from app.main import app
from tests.test_aim_dry_run import _doc, _library
from tests.test_p3_review_jobs import _user, temp_storage  # noqa: F401 - fixture

NUMBER = "SAES-Z-907"
QUOTE = (
    "The invented relief valve inlet loss shall not exceed 3 percent of set pressure."
)
PAPER = "doc_g4paper01"
PAPER_TEXT = f"INVENTED DATA SHEET FOR A TEST RELIEF VALVE\nDesign to {NUMBER}\nInlet loss: 2 percent\nSet pressure: 10 barg\n"
RULE = {"applies_to": "relief valves", "condition": "", "field": "inlet loss", "comparator": "<=", "limit": "3",
        "unit": "percent", "clause": "5.2", "page": 1, "quote": QUOTE}  # fmt: skip


def _standard_pdf(path) -> bytes:
    with pdf_guard.open_pdf() as pdf:
        page = pdf.new_page()
        page.insert_textbox((60, 60, 540, 780), f"{NUMBER} Invented relief valve standard\n5.2 Inlet loss\n{QUOTE}",
                            fontsize=11)  # fmt: skip
        pdf.save(str(path))
    return path.read_bytes()


def _app_text(req: dict, fake) -> str:
    """The connected app's answer to any request: the compile step from the pages it was given; the review's steps as the
    method's fake answers, the checklist also citing the new standard by its alias (as the app would, reading its pages)."""
    step, material = req.get("step"), req.get("material") or ""
    if step == claude_batch_app.COMPILE:
        body = {"rules": [RULE] if "[page 1 " in material else []}
    else:
        body = fake.fake_answer(step, material, req.get("question") or "")
        if step in ("aim_checklist", "aim_checklist_retry"):
            # the alias the material gives the new book: its rule line or its page line holds the quote
            found = re.search(
                r'"(B\d+)"[^\n]*?' + re.escape(QUOTE[:30]),
                (req.get("question") or "") + material,
            )
            alias = found.group(1) if found else None
            if alias:
                body.setdefault("items", []).insert(0, {
                    "topic": "inlet loss", "what_to_check": "the inlet loss against the new standard", "book": alias,
                    "clause": "5.2", "page": 1, "rule_quote": QUOTE, "applies_when": "always",
                    "paper_fields": ["inlet loss"], "kind": "value", "source": "held standard"})  # fmt: skip
    return f"Here is my answer for this step.\n```json\n{json.dumps(body)}\n```\nThat is all."


@pytest.fixture
def practice(temp_storage, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "review_old_engine_enabled", False)
    monkeypatch.setattr(settings, "agent_review_enabled", True)
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    monkeypatch.setattr(settings, "claude_spend_log", settings.data_dir / "spend.jsonl")
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "aim_mcp_host_timeout_seconds", 20)
    monkeypatch.setattr(settings, "standards_compiler_enabled", True)
    monkeypatch.setattr(claude_only, "_LOCAL_FOR_TESTS", False)
    monkeypatch.setattr(claude_only, "POLL_SECONDS", 0.05)
    assert "rag_intelligence" not in str(
        settings.db_path
    )  # a practice copy, never the live database
    ids = _library()
    headers = _user("adm", ids, admin=True)
    fake = method_engine.FakeModel(kind="datasheet", subject_key="goal4_datasheet")
    seen: list[dict] = []
    stop = threading.Event()
    root = host_model.queue_dir()

    def loop():  # the connected Claude app: review steps and task requests share one queue
        while not stop.is_set():
            req = host_model.next_request(root)
            if req is None:
                time.sleep(0.02)
                continue
            seen.append(req)
            host_model.submit_answer(
                root, req["id"], _app_text(req, fake), "invented-host-model"
            )

    host_model.touch_alive(root)
    threading.Thread(target=loop, daemon=True).start()
    yield {"headers": headers, "seen": seen}
    stop.set()


def test_a_newly_uploaded_standard_is_compiled_on_the_app_and_a_later_review_uses_its_rule_with_its_approval_status(
    practice, tmp_path, monkeypatch
):
    client = TestClient(app)
    # 1. uploaded through the app's own route, read by the ingestion worker (text layer)
    blob = _standard_pdf(tmp_path / "invented-standard.pdf")
    up = client.post("/api/documents", headers=practice["headers"], data={"disciplines": ["r-adm"]},
                     files={"file": (f"{NUMBER} invented.pdf", io.BytesIO(blob), "application/pdf")})  # fmt: skip
    assert up.status_code in (200, 201), up.text
    book = up.json()["document"]["id"]
    from app.ingest import IngestionWorker

    IngestionWorker().process(book)
    conn = db.connect()
    pages = {
        r["page_no"]: r["text"]
        for r in conn.execute(
            "SELECT page_no, text FROM pages WHERE document_id = ?", (book,)
        )
    }
    assert QUOTE in " ".join(pages[1].split())
    # 2. recorded as a company standard with its number; on the owner's approved list
    with conn:
        conn.execute(
            "INSERT INTO document_classification (document_id, document_role, document_number, suggested_by) VALUES (?, ?, ?, 'test')"
            " ON CONFLICT (document_id) DO UPDATE SET document_role = excluded.document_role,"
            " document_number = excluded.document_number",
            (book, "COMPANY_STANDARD", NUMBER),
        )
    sha = conn.execute("SELECT sha256 FROM documents WHERE id = ?", (book,)).fetchone()[
        0
    ]
    claude_approved.list_path().write_text(json.dumps({"documents": [
        {"sha256": sha, "document_id": book, "status": "approved", "label": "invented", "approved_by": "owner",
         "approved_on": "2026-12-16"}]}), encoding="utf-8")  # fmt: skip
    # 3. compiled into rules on the Claude app (USD 0); code verified the quote; the rule is HELD
    said: list[str] = []
    report = standards_compiler.compile_standard(
        conn, book, NUMBER, progress=said.append
    )
    assert report["answered_by_claude_app"] == report["chunks"] >= 1, report
    assert said[0] == f"asking the Claude app (1 of {report['chunks']})"
    rules = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM compiled_rules WHERE standard_document_id = ?", (book,)
        )
    ]
    assert [(r["clause"], r["status"]) for r in rules] == [("5.2", "held")], report
    assert rules[0]["model"].startswith(claude_host.MODEL_PREFIX)
    assert {r["step"] for r in practice["seen"]} == {claude_batch_app.COMPILE}
    # 4. a LATER review of an invented datasheet that cites the new standard (the one Review button: plan shown, then start)
    with conn:
        _doc(conn, PAPER, "CONTRACTOR_SUBMITTAL", {1: PAPER_TEXT})
        conn.execute(
            "INSERT OR REPLACE INTO document_kinds (document_id, kind, state, routed_at) VALUES (?, 'datasheet', 'confirmed', 'x')",
            (PAPER,),
        )
        conn.execute(
            "INSERT INTO document_role_access (document_id, role_id, granted_at) VALUES (?, 'r-adm', 'x')",
            (PAPER,),
        )
    plan = client.get("/api/reviews/plan", params={"submittal_document_id": PAPER, "engine": "claude"},
                      headers=practice["headers"]).json()  # fmt: skip
    shown = [d["id"] for d in plan["documents"]["leaving"]]
    assert book in shown, plan[
        "documents"
    ]  # the new standard is on the list shown before the start
    started = client.post("/api/reviews/start", headers=practice["headers"],
                          json={"submittal_document_id": PAPER, "engine": "claude", "shown_document_ids": shown})  # fmt: skip
    assert started.status_code == 200, started.text
    worker = job_queue.worker_id()
    assert (
        aim_review_jobs.run(aim_review_jobs.claim_next(worker), worker)
        == job_queue.DONE
    )
    page = client.get(
        f"/api/reviews/papers/{PAPER}/general", headers=practice["headers"]
    ).json()
    mine = [p for p in page["points"] if p.get("book_document_id") == book]
    assert mine, [(p.get("standard"), p.get("clause")) for p in page["points"]]
    point = mine[0]
    assert point["clause"] == "5.2" and point["quote"]
    # the point says what the review used (the book's text), never a compiled rule it did not read
    assert point["rule_approval"] == rule_approval.WORDS[rule_approval.TEXT_ONLY]
    assert "not yet approved by an engineer" in point["rule_approval"]
    checklist = [
        r
        for r in practice["seen"]
        if r.get("step") in ("aim_checklist", "aim_checklist_retry")
    ]
    assert checklist and '"page_text"' in (checklist[0].get("question") or "") + (
        checklist[0].get("material") or ""
    )
    # the compiled rule of the same clause is a separate record: held, not approved by an engineer (removing the compile fails here)
    assert (
        rule_approval.compiled_status(conn, book, "5.2") == rule_approval.COMPILED_HELD
    )
    assert rules[0]["approved_by"] is None
    sheet = client.get(
        f"/api/reviews/papers/{PAPER}/general/sheet", headers=practice["headers"]
    )
    assert sheet.status_code == 200, sheet.text
    from openpyxl import load_workbook

    book_x = load_workbook(io.BytesIO(sheet.content), read_only=True, data_only=True)
    cells = [
        str(c)
        for ws in book_x.worksheets
        for row in ws.iter_rows(values_only=True)
        for c in row
        if c is not None
    ]
    assert "AI, to be checked" in cells
    assert any(rule_approval.WORDS[rule_approval.TEXT_ONLY] in c for c in cells)
    assert not any(rule_approval.WORDS[rule_approval.COMPILED_HELD] in c for c in cells)
    # the contractor copy carries no approval words (they are team-only, on the Source cell) and its counts agree
    from app import aim_review_contractor, aim_review_store, aim_review_view

    view = aim_review_view.build(conn, aim_review_store.run(conn, page["run_id"]))
    data, counts = aim_review_contractor.build(
        view, signed_by="Invented Engineer", signed_at="2026-12-16", code="INV-1"
    )
    copy = [str(c) for ws in load_workbook(io.BytesIO(data)).worksheets for row in ws.iter_rows(values_only=True) for c in row
            if c is not None]  # fmt: skip
    assert not any(w in c for w in rule_approval.WORDS.values() for c in copy)
    assert not any(rule_approval.NOT_YET in c for c in copy)
    assert (
        counts["in_file"] + counts["not_issued"]
        == counts["points"]
        == len(page["points"])
    )
    # every AI step of the whole chain was answered by the connected app (no local model, no paid API: the ledger holds no cost)
    from app import claude_spend

    assert sum(float(e.get("cost_usd") or 0) for e in claude_spend.entries()) == 0.0
