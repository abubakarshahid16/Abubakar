"""Library classification backfill (owner, 16 Dec 2026): why `document_subjects` stayed empty, and the backfill that fills subjects,
kind, equipment type, tags and discipline for documents already held, through the app's own paths.

The one reasoning step runs on the Claude app connected to this computer only (never the local model, never the Claude API), under
its own step name; its answer is read through the lane's real reader with app-style text (a sentence, a fenced JSON block, a closing
line); the send gate is asked before the request and again after a wait for the app. Code keeps only what it can find in the text.
Only empty fields of the classification tables are written; confirmed values, existing kinds and needs_engineer rows stay.
Invented values only. No network, no model: a thread plays the connected app through the queue functions the MCP server uses."""

from __future__ import annotations

import json
import threading
import time

import pytest

from app import (
    access,
    claude_host,
    claude_only,
    claude_spend,
    classification,
    db,
    doc_router,
    library_classify,
    library_health,
)
from app import reasoning_provider as rp
from app.aim_review import host_model, host_queue
from app.config import settings
from app.db import connect

DOC = "doc_inv0000001"
PAGE_1 = (
    "INVENTED PROJECT 99\nDatasheet for Centrifugal Pump P-9901A\nService: Invented Cooling Water System\n"
    "Location: Invented North Unit\nDiscipline: Invented Rotating Equipment\n"
)
PAGE_2 = "Rated flow 99 m3/h. Driver: electric motor M-9901A.\n"

ANSWER = {
    "document_kind": "datasheet",
    "subjects": [
        {"name": "Invented Cooling Water System", "type": "system"},
        {"name": "Invented North Unit", "type": "facility"},
        {"name": "Invented Steam System", "type": "system"},  # not in the text: dropped by code
    ],
    "equipment_type": "pump",
    "equipment_phrase": "Centrifugal Pump P-9901A",
    "equipment_tags": ["P-9901A", "M-9901A", "X-0000Z"],  # the last is not in the text: dropped
    "discipline": "Invented Rotating Equipment",
}


def app_style(obj: dict) -> str:
    """How the connected app really writes: a sentence, a fenced JSON block, a closing line."""
    return f"Here is my classification of the invented paper.\n```json\n{json.dumps(obj)}\n```\nThat is all I could read."


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_DISABLED)
    monkeypatch.setattr(settings, "local_reasoning_enabled", False)
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(claude_only, "POLL_SECONDS", 0.05)

    def no_local(*_a, **_k):
        raise AssertionError("the local model was asked to reason")

    monkeypatch.setattr(rp.OllamaProvider, "reason", no_local)
    db.reset_connection()
    db.init_db()
    yield tmp_path / "mcp_host"
    db.reset_connection()


@pytest.fixture
def gate(monkeypatch):
    """The send gate, recorded (its own tests prove what it refuses)."""
    calls: list = []
    monkeypatch.setattr(claude_spend, "_refuse_unapproved", lambda *a, **k: calls.append(a))
    return calls


def _doc(doc_id: str = DOC, role: str | None = None, pages=(PAGE_1, PAGE_2), status: str = "ready") -> None:
    conn = connect()
    with conn:
        conn.execute(
            "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at)"
            " VALUES (?, ?, ?, 1, 'p', ?, '2026-12-16T00:00:00Z')",
            (doc_id, f"{doc_id}.pdf", doc_id, status),
        )
        for n, text in enumerate(pages, start=1):
            conn.execute("INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, ?, ?, ?, 0)",
                         (doc_id, n, text, len(text)))
        conn.execute(
            "INSERT INTO document_classification (document_id, suggested_by, document_role) VALUES (?, 'none', ?)",
            (doc_id, role),
        )


def _host(root, answer, stop, seen=None):
    """The connected app, played by a thread. Like the real app it answers a request id once: `host_queue.next_request` hands a
    request over again until its answer is written, so a second reader of the same id (a slow earlier thread) is not a second ask."""
    done: set[str] = set()

    def loop():
        while not stop.is_set():
            req = host_queue.next_request(root)
            if req is None or req["id"] in done:
                time.sleep(0.02)
                continue
            done.add(req["id"])
            if seen is not None:
                seen.append(req)
            host_queue.submit_answer(root, req["id"], answer(req), "invented-host-model")

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


def _run(root, answer_text, fn, seen=None):
    host_queue.touch_alive(root)
    stop = threading.Event()
    thread = _host(root, lambda r: answer_text, stop, seen)
    try:
        return fn()
    finally:
        stop.set()
        thread.join(5)  # gone before the next run starts: a stale thread could answer (and be counted for) the next run's request


def _record(doc_id: str = DOC) -> dict:
    return dict(connect().execute("SELECT * FROM document_classification WHERE document_id = ?", (doc_id,)).fetchone())


def _kind(doc_id: str = DOC):
    row = connect().execute("SELECT kind, state, evidence FROM document_kinds WHERE document_id = ?", (doc_id,)).fetchone()
    return None if row is None else (row["kind"], row["state"], json.loads(row["evidence"] or "null"))


def _subjects(doc_id: str = DOC) -> set[tuple[str, str, str]]:
    return {tuple(r) for r in connect().execute(
        "SELECT s.name, s.kind, s.register_revision FROM document_subjects ds JOIN subjects s ON s.id = ds.subject_id"
        " WHERE ds.document_id = ?", (doc_id,))}


# ------------------------------------------------------------------ the root cause


def test_root_cause_no_register_means_no_subject_can_ever_be_named():
    """`subjects` has one writer (the register import); with no register, the upload's own suggestion names no subject, however
    plainly the paper names its system. This is why `document_subjects` was empty for every document."""
    assert classification.register_revision() is None
    suggestion = classification.suggest(f"{DOC}.pdf", PAGE_1, classification.register_revision())
    assert suggestion.subject_ids == ()
    assert connect().execute("SELECT COUNT(*) FROM subjects").fetchone()[0] == 0


# ------------------------------------------------------------------ the reader (REVIEW.md: app-style text through the real reader)


def test_app_style_text_is_read_as_the_step_json():
    keys = frozenset(library_classify.SCHEMA["required"])
    assert host_model.parse_json(app_style(ANSWER), keys) == ANSWER
    # the lane's own structured reader (`claude_host._structured`) reads it the same way, with this step's own keys
    assert json.loads(claude_host._structured(app_style(ANSWER), sorted(keys), library_classify.SCHEMA)) == ANSWER


def test_the_step_has_its_own_name_and_its_own_answer_keys(world, gate):
    seen: list = []
    _doc()
    _run(world, app_style(ANSWER), lambda: library_classify.classify_one(DOC), seen)
    assert len(seen) == 1 and seen[0]["feature"] == claude_host.REASONING
    assert seen[0]["answer_keys"] == sorted(library_classify.SCHEMA["required"])
    assert library_classify.STEP == "library-classify"


# ------------------------------------------------------------------ the backfill


def test_the_backfill_fills_subjects_kind_equipment_tags_and_discipline(world, gate):
    _doc()
    out = _run(world, app_style(ANSWER), lambda: library_classify.classify_one(DOC))
    assert out["state"] == library_classify.DONE
    assert set(out["filled"]) == {"subjects", "kind", "equipment_type", "equipment_tags", "discipline"}
    assert _subjects() == {
        ("Invented Cooling Water System", "system", classification.AI_SUBJECTS_REVISION),
        ("Invented North Unit", "facility", classification.AI_SUBJECTS_REVISION),
    }  # the subject not in the text was dropped by code
    rec = _record()
    assert rec["equipment_type"] == "Pump" and json.loads(rec["equipment_type_evidence"])["guess"] is True
    assert json.loads(rec["equipment_tags"]) == ["P-9901A", "M-9901A"]
    assert rec["discipline"] == "Invented Rotating Equipment" and rec["confirmed_by"] is None
    kind, state, evidence = _kind()
    assert (kind, state) == ("datasheet", doc_router.STATE_SUGGESTED)
    assert evidence["guess"] is True and evidence["by"] == library_classify.BY  # decides nothing until an engineer confirms
    assert len(gate) == 1, "the send gate was not asked before the request"
    consent = connect().execute("SELECT document_id, why FROM picture_reading_consent").fetchall()
    assert [tuple(r) for r in consent] == [(DOC, library_classify.WHY_CONSENT)]


def test_it_is_resumable_and_asks_nothing_twice(world, gate):
    _doc()
    _doc("doc_inv0000002")
    seen: list = []
    first = _run(world, app_style(ANSWER), lambda: library_classify.backfill(1), seen)
    assert first[library_classify.DONE] == 1 and len(seen) == 1
    second = _run(world, app_style(ANSWER), lambda: library_classify.backfill(10), seen)
    assert second[library_classify.DONE] == 1 and len(seen) == 2  # only the second document was asked
    assert library_classify.pending() == []
    third = _run(world, app_style(ANSWER), lambda: library_classify.backfill(10), seen)
    assert third["stopped_because"] == "nothing left to classify" and len(seen) == 2


def test_a_confirmed_record_an_existing_kind_and_a_needs_engineer_row_stay(world, gate):
    _doc()
    conn = connect()
    with conn:
        conn.execute("UPDATE document_classification SET confirmed_by = NULL, discipline = 'Invented Own Discipline',"
                     " equipment_type = 'Compressor' WHERE document_id = ?", (DOC,))
        conn.execute("INSERT INTO document_kinds (document_id, kind, state, evidence, router_version, routed_at)"
                     " VALUES (?, NULL, 'needs_engineer', '{}', '1', '2026-12-16T00:00:00Z')", (DOC,))
    _doc("doc_inv0000003")
    with conn:
        conn.execute("INSERT INTO users (id, email, display_name, password_hash, created_at)"
                     " VALUES ('u-admin', 'admin@invented.test', 'Invented Admin', 'x', '2026-12-16')")
        conn.execute("UPDATE document_classification SET confirmed_by = 'u-admin', confirmed_at = '2026-12-16'"
                     " WHERE document_id = 'doc_inv0000003'")
    _run(world, app_style(ANSWER), lambda: library_classify.backfill(10))
    rec = _record()
    assert (rec["discipline"], rec["equipment_type"]) == ("Invented Own Discipline", "Compressor")  # stored values never replaced
    assert _kind()[:2] == (None, "needs_engineer"), "a needs_engineer row is the engineer's"
    confirmed = _record("doc_inv0000003")
    assert confirmed["equipment_type"] is None and confirmed["discipline"] is None and confirmed["equipment_tags"] is None


def test_a_contractor_submittal_keeps_its_own_equipment_reader_and_a_contract_its_kind(world, gate):
    _doc(role="CONTRACTOR_SUBMITTAL")
    _doc("doc_inv0000004", role="CONTRACT_DOCUMENT")
    _run(world, app_style(ANSWER), lambda: library_classify.backfill(10))
    assert _record()["equipment_type"] is None
    contract_kind = _kind("doc_inv0000004")
    assert contract_kind is None or contract_kind[0] != "datasheet", "the AI's kind was written for a contract document"


def test_a_kind_outside_the_closed_list_goes_to_the_code_router(world, gate):
    _doc()
    _run(world, app_style({**ANSWER, "document_kind": "invented-kind"}), lambda: library_classify.classify_one(DOC))
    kind = _kind()
    assert kind is not None and kind[0] != "invented-kind"
    assert kind[2].get("by") != library_classify.BY  # the code router's own record


def test_an_answer_that_is_not_a_reading_is_labelled_not_read_never_nothing_found(world, gate):
    _doc()
    out = _run(world, "I could not classify this one, sorry.", lambda: library_classify.classify_one(DOC))
    assert out["state"] == library_classify.NOT_READ and out["filled"] == []
    assert _subjects() == set() and _kind() is None
    row = connect().execute("SELECT state, reason FROM library_classify_passes WHERE document_id = ?", (DOC,)).fetchone()
    assert row["state"] == library_classify.NOT_READ and row["reason"].startswith("not read")


def test_the_app_away_stops_the_run_writes_nothing_and_says_so(world, gate):
    _doc()
    out = library_classify.backfill(5)  # no app has asked for work
    assert out["stopped_because"].startswith("paused") and out[library_classify.DONE] == 0
    assert connect().execute("SELECT COUNT(*) FROM library_classify_passes").fetchone()[0] == 0
    assert library_classify.pending() == [DOC] and gate == []


def test_the_send_gate_is_asked_before_and_after_a_wait_for_the_app(world, gate):
    _doc()
    conn = connect()
    name, text, _ = library_classify._material(conn, DOC)
    result: dict = {}

    def ask():
        result["out"] = library_classify.ask(library_classify.provider(), DOC, name, text)

    worker = threading.Thread(target=ask, daemon=True)
    worker.start()
    end = time.time() + 5
    while time.time() < end and not claude_only.waiting_now(world):
        time.sleep(0.02)
    assert claude_only.waiting_now(world), "the step did not wait for the app"
    assert len(gate) == 1  # asked before the wait
    stop = threading.Event()
    _host(world, lambda r: app_style(ANSWER), stop)
    try:
        worker.join(timeout=10)
    finally:
        stop.set()
    assert result["out"] == ANSWER
    assert len(gate) == 2, "the send gate was not asked again after the wait"


def test_the_real_send_gate_lets_a_readable_library_document_go_to_the_app(world):
    """No stub: the app's own gate (`claude_approved.refusal` inside a request to the app) passes a READY library document that
    someone may open, consented for the app only (`claude_app_lane.library_documents`)."""
    _doc()
    seen: list = []
    out = _run(world, app_style(ANSWER), lambda: library_classify.classify_one(DOC), seen)
    assert out["state"] == library_classify.DONE and len(seen) == 1


def test_a_refused_document_runs_the_code_steps_only(world, monkeypatch):
    def refuse(*_a, **_k):
        raise claude_spend.DocumentNotApproved("invented_code", "invented refusal")

    monkeypatch.setattr(claude_spend, "_refuse_unapproved", refuse)
    _doc()
    seen: list = []
    out = _run(world, app_style(ANSWER), lambda: library_classify.classify_one(DOC), seen)
    assert out["state"] == library_classify.REFUSED and seen == []
    assert _subjects() == set() and _record()["equipment_type"] is None
    assert _kind() is not None and _kind()[2].get("by") != library_classify.BY  # the code router routed it


def test_a_document_not_ready_is_not_sent(world, gate):
    _doc(status="chunking")
    assert library_classify.pending() == []
    assert library_classify.classify_one(DOC)["state"] == library_classify.NOT_ELIGIBLE and gate == []


# ------------------------------------------------------------------ rule 5 and the admin screen's counts


def test_ai_named_subjects_are_listed_only_to_a_caller_who_may_read_a_document_they_name(world, gate):
    _doc()
    _run(world, app_style(ANSWER), lambda: library_classify.classify_one(DOC))
    reader = access.AccessScope(user_id="u-1", allowed_document_ids=frozenset({DOC}))
    stranger = access.AccessScope(user_id="u-2", allowed_document_ids=frozenset())
    assert {s["name"] for s in classification.vocabulary(reader)["subjects"]} == {
        "Invented Cooling Water System", "Invented North Unit"}
    assert classification.vocabulary(stranger)["subjects"] == [] and classification.vocabulary()["subjects"] == []
    # the subject filter now finds the document, and only inside the caller's scope (intersection, never union)
    sid = library_classify._subject_id("Invented Cooling Water System")
    wanted = classification.ScopeFilter(subject_ids=(sid,))
    assert classification.narrow_to_scope(reader, wanted) == (frozenset({DOC}), True)
    assert classification.narrow_to_scope(stranger, wanted) == (frozenset(), True)


def test_the_admin_counts_list_kindless_and_needs_engineer(world, gate):
    _doc()
    _doc("doc_inv0000005")
    conn = connect()
    with conn:
        conn.execute("INSERT INTO document_kinds (document_id, kind, state, evidence, router_version, routed_at)"
                     " VALUES ('doc_inv0000005', NULL, 'needs_engineer', '{}', '1', '2026-12-16T00:00:00Z')")
    counts = library_health.counts()
    assert (counts["of_documents"], counts["kind_not_routed"], counts["kind_needs_engineer"]) == (2, 1, 1)
    assert counts["no_subjects"] == 2
    _run(world, app_style(ANSWER), lambda: library_classify.backfill(10))
    after = library_health.counts()
    assert (after["kind_not_routed"], after["kind_needs_engineer"], after["kind_suggested"]) == (0, 1, 1)
    assert after["no_subjects"] == 0  # the needs_engineer paper got its subjects; its kind waits for the engineer


def test_the_admin_route_starts_one_run(world, gate):
    from fastapi.testclient import TestClient

    from app.main import app

    _doc()
    client = TestClient(app)
    first = client.post("/api/admin/library-health/classify", json={"limit": 1}).json()
    assert first["started"] is True
    end = time.time() + 5
    while time.time() < end and library_classify.progress()["running"]:
        time.sleep(0.05)
    body = client.get("/api/admin/library-health").json()
    assert body["classify"]["running"] is False and body["classify"]["last_reason"].startswith("paused")  # no app connected
    assert client.post("/api/admin/library-health/classify", json={"limit": 0}).status_code == 422


def test_the_text_checks_are_linear_on_50000_spaces():
    blob = " " * 50_000 + "xy"
    started = time.perf_counter()
    folded = library_classify.fold(blob)
    assert library_classify.found_in(blob, folded, max_len=10**6) == "xy"
    assert library_classify.found_in(" " * 50_000 + "x", library_classify.fold(" " * 50_000 + "x"), max_len=10**6) is None
    assert library_classify.checked({"subjects": [{"name": blob, "type": "system"}], "equipment_tags": [blob]}, folded)
    assert time.perf_counter() - started < 1.0


# ------------------------------------------------------------------ a standard's own number only (review A of #2304, B1)


def _standard(doc_id: str, filename: str, cover: str) -> None:
    from app import standards_inventory

    standards_inventory.ensure_schema()  # the live database has these columns (number, family)
    _doc(doc_id, role="COMPANY_STANDARD", pages=(cover, "Invented body text.\n"))
    conn = connect()
    with conn:
        conn.execute("UPDATE documents SET filename = ? WHERE id = ?", (filename, doc_id))


def _number_family(doc_id: str) -> tuple:
    row = connect().execute(
        "SELECT document_number, standard_family FROM document_classification WHERE document_id = ?", (doc_id,)
    ).fetchone()
    return row["document_number"], row["standard_family"]


#: Every input review A of #2304 tried (two rounds), plus spelling variants. `stored` = the book's own number may be recorded.
_LANE_PROBES = [
    # round 1: a non-family book whose cover only cites family numbers
    ("99-SAMSS-999.pdf", "COMPANY_STANDARD",
     "99-SAMSS-999 Invented Valve Specification\nThis specification supplements SAES-Z-999 and SAES-Y-111.\n", False),
    # round 1: own number absent from the cover, two cited numbers of its own family
    ("SAES-A-101.pdf", "COMPANY_STANDARD", "Invented Piping Practice\nRead with SAES-B-202 and SAES-C-303.\n", False),
    # round 1: the cited number is of another family than the book's own
    ("API-RP-999.pdf", "COMPANY_STANDARD", "API RP 999 Invented Practice\nThis practice supplements SAES-Z-999.\n", False),
    # round 2: the number stands in the file name, but not at its start
    ("review of SAES-A-101 comments.pdf", "COMPANY_STANDARD", "Comments on SAES-A-101 Invented\n", False),
    ("99-SAMSS-999 supplement to SAES-Z-999.pdf", "COMPANY_STANDARD",
     "99-SAMSS-999 Invented\nThis supplements SAES-Z-999.\n", False),
    ("Notes on SAES-A-101.pdf", "COMPANY_STANDARD", "SAES-A-101 notes invented\n", False),
    # round 2: two numbers in the file name
    ("SAES-A-101 and SAES-B-202.pdf", "COMPANY_STANDARD", "Read with SAES-B-202.\n", False),
    ("SAES-A-101 and SAES-B-202.pdf", "COMPANY_STANDARD", "SAES-A-101 Invented\nRead with SAES-B-202.\n", False),
    # the file name starts with the number but the cover's first number is another one
    ("SAES-A-101.pdf", "COMPANY_STANDARD", "Supplements SAES-B-202\nSAES-A-101 Invented\n", False),
    # a contract is never given a number by this step
    ("SAES-A-101 contract.pdf", "CONTRACT_DOCUMENT", "SAES-A-101 Invented contract\n", False),
    # the book's own number at the start of the file name, as its cover's first number
    ("SAES-A-101.pdf", "COMPANY_STANDARD", "SAES-A-101\nInvented Piping Practice\nRevision 2\n", True),
    ("saes a 101.pdf", "COMPANY_STANDARD", "SAES-A-101 Invented\n", True),
    ("SAES_a__0101.pdf", "COMPANY_STANDARD", "SAES-A-101\n", True),
    ("(SAES-A-101) Invented Practice.pdf", "COMPANY_STANDARD", "SAES-A-101 Invented\n", True),
]


@pytest.mark.parametrize(("filename", "role", "cover", "stored"), _LANE_PROBES)
def test_the_backfill_never_changes_what_the_claude_standards_lane_decides(world, gate, filename, role, cover, stored):
    """Monotonic by construction (review A of #2304): for every input the lane's family and refusal are the same before and
    after the backfill; a number is recorded only when the file name starts with it and holds exactly one."""
    from app import standards_inventory, standards_lane

    standards_inventory.ensure_schema()
    _doc("doc_inv_std", role=role, pages=(cover, "Invented body text.\n"))
    conn = connect()
    with conn:
        conn.execute("UPDATE documents SET filename = ? WHERE id = ?", (filename, "doc_inv_std"))
    family_before = standards_lane.family_of(conn, "doc_inv_std", filename)
    refused_before = bool(standards_lane.not_standards(conn, {"doc_inv_std"}))
    _run(world, app_style(ANSWER), lambda: library_classify.classify_one("doc_inv_std"))
    after = connect()
    assert standards_lane.family_of(after, "doc_inv_std", filename) == family_before
    assert bool(standards_lane.not_standards(after, {"doc_inv_std"})) == refused_before
    number, family = _number_family("doc_inv_std")
    if stored:
        assert number is not None and family == "SAES"
    else:
        assert (number, family) == (None, None), "a number that is not provably the book's own was stored"
        if role == "COMPANY_STANDARD":
            assert library_health.counts()["no_standard_family"] == 1  # left empty and counted as a gap


def test_the_file_name_number_reader_is_linear_on_50000_spaces():
    started = time.perf_counter()
    assert library_classify._number_keys("SAES" + " " * 50_000 + "x") == set()
    assert library_classify._number_keys(" " * 50_000 + "x") == set()
    assert library_classify._NAME_STARTS.match(" " * 50_000 + "x") is None
    assert library_classify._NAME_STARTS.match("SAES" + " " * 50_000 + "x") is None
    assert time.perf_counter() - started < 1.0
