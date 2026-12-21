"""GOAL 4 ON THE CLAUDE APP (Claude-only reasoning, owner 16 Dec 2026): the standards steps that were refused (the paid Message
Batches API, the paid label lane, the paid figure reader) run on the Claude app connected to this computer through the shared
adapter (`claude_host.HostProvider`, request lane "task"), each under its OWN step name, through the REAL send gate
(`claude_spend._refuse_unapproved` -> `claude_approved.refusal`, the owner's approved list enforced, the block file read; never a
stub). A connected app is played by a thread that answers the way the app writes: a sentence, a fenced JSON block, a closing line.

Proved here: the batch-to-queue adapter (`claude_batch_app`): the standards compiler, rule field naming and material references; a
blocked or unlisted rule book never reaches the app; the app away -> "waiting for the Claude app (N of M)", then it goes on; the lane
switched off mid-run -> "waiting" with why, the answers kept, the next run asks only for the rest. The label lane (`rule_label_lane`)
and the figure reader on the app, declared through the standards lane. Invented documents and values only; no network, no model."""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import pytest

from app import (
    claude_approved,
    claude_batch_app,
    claude_host,
    claude_only,
    claude_spend,
    db,
    material_reference,
    rule_field_naming,
    rule_label_lane,
    rule_second_approval,
    standards_compiler,
    standards_lane,
    submittal_review,
)
from app import reasoning_provider as rp
from app.aim_review import host_queue
from app.config import settings

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import convert_standards
import standards_figures

NOW = "2026-12-16T00:00:00Z"
DOC, LABEL = "inv-std-1", "SAES-Z-901"
BLOCKED = "inv-std-blocked"
QUOTE = "The invented relief flange pressure shall not exceed 25 bar for gas service."
PAGE_1 = f"Invented standard for testing only.\n4.1 Flanges\n{QUOTE}\n"
PAGE_2 = "4.2 Bolts\nThe invented bolt torque shall be at least 40 Nm."
RULES = {
    1: {"applies_to": "relief flanges", "condition": "for gas service", "field": "flange pressure", "comparator": "<=",
        "limit": "25", "unit": "bar", "clause": "4.1", "page": 1, "quote": QUOTE},
    2: {"applies_to": "bolts", "condition": "", "field": "bolt torque", "comparator": ">=", "limit": "40", "unit": "Nm",
        "clause": "4.2", "page": 2, "quote": "The invented bolt torque shall be at least 40 Nm."},
}  # fmt: skip
PSV = "Pressure Safety Valve"


def app_answer(req: dict) -> str:
    """The connected app's answer, written the way the app writes (words around one fenced JSON object)."""
    step, material = req.get("step"), req.get("material") or ""
    if step == claude_batch_app.COMPILE:
        body = {"rules": [r for n, r in RULES.items() if f"[page {n} " in material]}
    elif step == claude_batch_app.FIELD_NAMING:
        body = {"field_role": "set_pressure", "reason": None}
    elif step == claude_batch_app.MATERIAL_REFERENCE:
        body = {"entries": []}
    elif step in rule_label_lane.APP_STEPS.values():
        body = {
            "answers": [
                {"n": 1, "verdict": "right", "reason": "the invented quote says it"}
            ]
        }
    elif step == standards_figures.APP_STEP:
        body = {
            "rules": [
                {
                    "rule": "The invented flange face shall be 9 mm.",
                    "figure": "Figure 1",
                    "values": ["9 mm"],
                }
            ]
        }
    else:
        body = {}
    return f"Here is my reading of the invented material.\n```json\n{json.dumps(body)}\n```\nThat is all I found."


class App:
    """The connected Claude app: answers every request; `alive` False = away (no heartbeat, takes nothing)."""

    def __init__(self, root: Path, alive: bool = True) -> None:
        self.root, self.seen, self.alive = root, [], alive
        self.after = None  # called with each request after it is answered
        self._stop = threading.Event()
        if alive:
            host_queue.touch_alive(root)
        threading.Thread(target=self._loop, daemon=True).start()

    def come_back(self) -> None:
        self.alive = True
        host_queue.touch_alive(self.root)

    def _loop(self) -> None:
        while not self._stop.is_set():
            req = host_queue.next_request(self.root) if self.alive else None
            if req is None:
                time.sleep(0.02)
                continue
            self.seen.append(req)
            host_queue.submit_answer(
                self.root, req["id"], app_answer(req), "invented-host-model"
            )
            if self.after is not None:
                self.after(req)

    def stop(self) -> None:
        self._stop.set()


def _document(
    doc_id: str, sha: str, pages=(PAGE_1, PAGE_2), number: str = LABEL
) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at)"
            " VALUES (?,?,?,1,?,'ready',?,?)",
            (doc_id, f"{number}_{doc_id}.pdf", sha, f"{doc_id}.pdf", len(pages), NOW),
        )
        conn.execute(
            "INSERT INTO document_classification (document_id,suggested_by,document_role,document_number)"
            " VALUES (?,?,?,?)",
            (doc_id, "test", "COMPANY_STANDARD", number),
        )
        for n, text in enumerate(pages, 1):
            conn.execute(
                "INSERT INTO pages (document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)",
                (doc_id, n, text, len(text)),
            )


SHA = {DOC: "d1" * 32, BLOCKED: "e2" * 32}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "practice.sqlite")
    monkeypatch.setattr(settings, "claude_spend_log", tmp_path / "spend.jsonl")
    monkeypatch.setattr(settings, "claude_cache_dir", tmp_path / "cache")
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "standards_compiler_enabled", True)
    monkeypatch.setattr(settings, "rule_field_naming_engine", "claude")
    monkeypatch.setattr(settings, "material_reference_engine", "claude")
    monkeypatch.setattr(claude_only, "_LOCAL_FOR_TESTS", False)
    monkeypatch.setattr(claude_only, "POLL_SECONDS", 0.05)

    def never(*_a, **_k):
        raise AssertionError("the local model or the paid API was asked")

    monkeypatch.setattr(rp.OllamaProvider, "reason", never)
    monkeypatch.setattr(rp.ClaudeProvider, "_send", never)
    db.reset_connection()
    db.init_db()
    submittal_review.ensure_schema()
    for doc, sha in SHA.items():
        _document(doc, sha)
    claude_approved.list_path().write_text(json.dumps({"documents": [
        {"sha256": sha, "document_id": doc, "status": "approved", "label": "invented", "approved_by": "owner",
         "approved_on": "2026-12-16"} for doc, sha in SHA.items()]}), encoding="utf-8")  # fmt: skip
    claude_approved.block_file_path().write_text(
        json.dumps({"blocked_sha256": [SHA[BLOCKED]]}), encoding="utf-8"
    )
    yield tmp_path / "mcp_host"
    db.reset_connection()


@pytest.fixture
def app(world):
    host = App(world)
    yield host
    host.stop()


def _compile(doc=DOC, **kw):
    return standards_compiler.compile_standard(db.connect(), doc, LABEL, **kw)


def _rules(doc=DOC):
    return [dict(r) for r in db.connect().execute(
        "SELECT * FROM compiled_rules WHERE standard_document_id = ? ORDER BY page", (doc,))]  # fmt: skip


# ------------------------------------------------------------------ the batch-to-queue adapter


def test_a_new_standard_is_compiled_on_the_app_under_its_own_step_and_its_rules_are_held_and_verified(
    app,
):
    report = _compile()
    assert report["status"] != "waiting", report
    assert report["answered_by_claude_app"] == report["chunks"] >= 1
    assert {r["step"] for r in app.seen} == {claude_batch_app.COMPILE}
    rules = _rules()
    assert [(r["clause"], r["status"]) for r in rules] == [
        ("4.1", "held"),
        ("4.2", "held"),
    ]
    assert all(
        r["model"].startswith(claude_host.MODEL_PREFIX) for r in rules
    )  # who really answered
    assert all(r["batch_id"] == claude_batch_app.APP_SEND for r in rules)
    assert (
        sum(float(e.get("cost_usd") or 0) for e in claude_spend.entries()) == 0.0
    )  # USD 0: nothing billed
    raw = (
        db.connect().execute("SELECT api_batch_id FROM claude_batch_answers").fetchall()
    )
    assert raw and {r[0] for r in raw} == {claude_batch_app.APP_SEND}


def test_a_second_compile_of_the_same_text_asks_the_app_nothing(app):
    _compile()
    before = len(app.seen)
    assert _compile()["status"] == "skipped"
    assert len(app.seen) == before


def test_a_blocked_rule_book_is_refused_by_the_real_gate_and_the_app_is_handed_nothing(
    app,
):
    with pytest.raises(claude_spend.DocumentNotApproved):
        _compile(BLOCKED)
    assert app.seen == []
    # and the adapter's own gate, asked per request inside the job's declaration, refuses it too (in the ledger, at USD 0)
    provider = claude_batch_app.provider_for("m", step=claude_batch_app.COMPILE)
    packet = rp.Packet(
        prompt="invented", num_ctx=0, num_predict=10, step=claude_batch_app.COMPILE
    )
    with (
        claude_approved.carrying([BLOCKED]),
        pytest.raises(claude_spend.DocumentNotApproved),
    ):
        provider.reason(packet)
    assert app.seen == []
    refused = [e for e in claude_spend.entries() if e.get("refused")]
    assert refused and refused[-1]["step"] == claude_batch_app.COMPILE


def test_a_rule_book_off_the_approved_list_is_refused_before_anything_is_built(app):
    claude_approved.list_path().write_text(
        json.dumps({"documents": []}), encoding="utf-8"
    )
    with pytest.raises(claude_spend.DocumentNotApproved):
        _compile()
    assert app.seen == []


def test_an_undeclared_request_on_the_app_is_refused_by_the_gate(app):
    provider = claude_batch_app.provider_for("m", step=claude_batch_app.COMPILE)
    packet = rp.Packet(
        prompt="invented", num_ctx=0, num_predict=10, step=claude_batch_app.COMPILE
    )
    with pytest.raises(claude_spend.DocumentNotApproved):
        provider.reason(packet)
    assert app.seen == []


def test_while_the_app_is_away_the_compile_waits_says_so_and_goes_on_when_it_is_back(
    world,
):
    host = App(world, alive=False)
    said: list[str] = []
    out: dict = {}
    job = threading.Thread(
        target=lambda: out.update(report=_compile(progress=said.append)), daemon=True
    )
    job.start()
    deadline = time.time() + 10
    while not claude_only.waiting_now(world) and time.time() < deadline:
        time.sleep(0.05)
    assert said and said[0].startswith("waiting for the Claude app (1 of ")
    assert [w["step"] for w in claude_only.waiting_now(world)] == [
        claude_batch_app.COMPILE
    ]
    host.come_back()
    job.join(20)
    host.stop()
    assert out["report"]["answered_by_claude_app"] == out["report"]["chunks"]
    assert len(_rules()) == 2


def test_the_lane_switched_off_mid_run_keeps_what_was_answered_and_the_next_run_asks_only_for_the_rest(
    app, monkeypatch
):
    _compile()
    app.seen.clear()

    def off_after_first(_req):
        monkeypatch.setattr(settings, "aim_mcp_host_enabled", False)
        app.after = None

    app.after = off_after_first
    said: list[str] = []
    first = rule_field_naming.name_fields(
        db.connect(), {DOC: LABEL}, PSV, progress=said.append
    )[0]
    assert first["status"] == "waiting" and "switched off" in first["why"], first
    assert first["answered"] == 1 and len(app.seen) == 1
    assert said == ["asking the Claude app (1 of 2)", "asking the Claude app (2 of 2)"]
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    second = rule_field_naming.name_fields(db.connect(), {DOC: LABEL}, PSV)[0]
    assert second["status"] != "waiting", second
    assert len(app.seen) == 2  # only the rest was asked


def test_the_rule_fields_are_named_on_the_app_under_their_own_step(app):
    _compile()
    report = rule_field_naming.name_fields(db.connect(), {DOC: LABEL}, PSV)[0]
    assert report["answered"] == report["rules"] == 2, report
    assert {r["step"] for r in app.seen} == {
        claude_batch_app.COMPILE,
        claude_batch_app.FIELD_NAMING,
    }
    models = {
        r[0]
        for r in db.connect().execute("SELECT field_role_model FROM compiled_rules")
    }
    assert all(m.startswith(claude_host.MODEL_PREFIX) for m in models)


def test_material_references_are_asked_on_the_app_carrying_no_document(app):
    report = material_reference.propose(db.connect())
    assert report["status"] == "done", report
    assert [r["step"] for r in app.seen] == [claude_batch_app.MATERIAL_REFERENCE]
    assert report["document_text_sent"] == 0


def test_the_typed_check_and_every_batch_job_build_the_app_provider_under_their_own_step(
    world,
):
    for step in claude_batch_app.STEPS:
        provider = claude_batch_app.provider_for("m", step=step)
        assert isinstance(provider, claude_host.HostProvider) and provider._step == step
    with pytest.raises(ValueError):
        claude_batch_app.provider_for("m", step="unnamed")


def test_progress_words_say_which_request_and_how_many():
    assert (
        claude_batch_app.progress_words(2, 5, waiting=True)
        == "waiting for the Claude app (2 of 5)"
    )
    assert (
        claude_batch_app.progress_words(1, 1, waiting=False)
        == "asking the Claude app (1 of 1)"
    )


# ------------------------------------------------------------------ the label lane, the figure reader, the converter


def _lane_parts() -> dict:
    return {"system": [{"type": "text", "text": "Judge each invented rule.", "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": [{"type": "text", "text": json.dumps({"rules": [{"n": 1}]})}]}]}  # fmt: skip


def test_the_rule_approval_judge_runs_on_the_app_and_its_strict_reader_reads_the_answer(
    app,
):
    lane = rule_label_lane.Lane(rule_label_lane.CapLedger(1.0))
    with standards_lane.open_for(db.connect(), [DOC], user="rule approval judge"):
        answer, usd = lane.call("m", _lane_parts(), 300, 1)
    assert usd == 0.0 and answer["model"].startswith(claude_host.MODEL_PREFIX)
    # the judge's reader is json.loads of the whole text: the app's words around the JSON never reach it
    assert rule_second_approval._verdicts(rule_second_approval._text_of(answer), 1) == {
        1: ("right", "the invented quote says it")
    }
    assert [r["step"] for r in app.seen] == ["rule-second-judge"]


@pytest.mark.parametrize(
    "user,step",
    [("standards converter", "rule-labels"), ("rule approval", "rule-second-approval")],
)
def test_every_label_lane_user_has_its_own_step_on_the_app(app, user, step):
    lane = rule_label_lane.Lane(rule_label_lane.CapLedger(1.0))
    with standards_lane.open_for(db.connect(), [DOC], user=user):
        lane.call("m", _lane_parts(), 300, 1)
    assert [r["step"] for r in app.seen] == [step]


def test_the_label_lane_refuses_a_call_outside_the_standards_lane_and_a_blocked_book(
    app,
):
    lane = rule_label_lane.Lane(rule_label_lane.CapLedger(1.0))
    with claude_approved.carrying([DOC]), pytest.raises(rule_label_lane.NotInLane):
        lane.call("m", _lane_parts(), 300, 1)
    with (
        standards_lane.open_for(db.connect(), [BLOCKED], user="rule approval"),
        pytest.raises(claude_spend.DocumentNotApproved),
    ):
        lane.call("m", _lane_parts(), 300, 1)
    assert app.seen == []


def _figure_pdf(path: Path) -> Path:
    from app import pdf_guard

    with pdf_guard.open_pdf() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 72), "Figure 1 Invented flange face chart")
        page.draw_rect(
            page.rect * 0.5 + (100, 150, 100, 150),
            color=(0, 0, 0),
            fill=(0.8, 0.8, 0.8),
        )
        pdf.save(str(path))
    return path


def test_figure_pages_of_a_rule_book_are_read_on_the_app_and_go_to_a_file_first(
    app, world
):
    import io

    out = io.StringIO()
    counts = standards_figures.read_book(
        db.connect(), DOC, [1], _figure_pdf(world.parent / "fig.pdf"), out
    )
    assert counts[standards_figures.READ] == 1, out.getvalue()
    line = json.loads(out.getvalue().splitlines()[0])
    assert line["mark"] == "from a figure, page 1" and line["model"].startswith(
        claude_host.MODEL_PREFIX
    )
    assert [r["step"] for r in app.seen] == [standards_figures.APP_STEP]
    assert app.seen[0]["images"]  # the page went as a picture


def test_the_converter_and_the_figure_reader_say_the_app_lane_is_off(
    monkeypatch, world
):
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", False)
    said: dict = {}
    assert convert_standards._provider_for("claude", None, None, 1, said) is None
    assert said["lane_closed"] == "APP_OFF"
    with pytest.raises(standards_figures.ClaudeNotOpen):
        standards_figures.read_book(db.connect(), DOC, [1], "nowhere.pdf", None)
    assert claude_batch_app.lane_closed()[0] == "APP_OFF"


def test_the_converter_gets_the_app_provider_under_its_own_step(world):
    provider = convert_standards._provider_for("claude", None, None, 1, {})
    assert (
        isinstance(provider, claude_host.HostProvider)
        and provider._step == convert_standards.APP_STEP
    )


def _held_book(doc_id: str, sha: str, number: str, filename: str) -> None:
    """An invented book on the approved list whose OWN record (number, file name) says what it is."""
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at)"
            " VALUES (?,?,?,1,?,'ready',2,?)",
            (doc_id, filename, sha, f"{doc_id}.pdf", NOW),
        )
        conn.execute(
            "INSERT INTO document_classification (document_id,suggested_by,document_role,document_number)"
            " VALUES (?,?,'COMPANY_STANDARD',?)",
            (doc_id, "test", number),
        )
        for n, text in enumerate((PAGE_1, PAGE_2), 1):
            conn.execute(
                "INSERT INTO pages (document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)",
                (doc_id, n, text, len(text)),
            )
    docs = {**SHA, doc_id: sha}
    claude_approved.list_path().write_text(json.dumps({"documents": [
        {"sha256": s, "document_id": d, "status": "approved", "label": "invented", "approved_by": "owner",
         "approved_on": "2026-12-16"} for d, s in docs.items()]}), encoding="utf-8")  # fmt: skip


@pytest.mark.parametrize(
    "number, filename, label",
    [
        (
            "DIN 2501",
            "DIN_2501_invented.pdf",
            "API 600",
        ),  # outside the families, labelled as an API book by the caller
        (
            "API 999",
            "Engineering Deliverable" + "s.pdf",
            "API 999",
        ),  # the client's register by name, classed as a standard
    ],
)
def test_the_family_comes_from_the_stored_book_never_the_callers_label(
    app, number, filename, label
):
    _held_book("x-book", "a4" * 32, number, filename)
    assert standards_lane.not_standards(db.connect(), ["x-book"]) == ["x-book"]
    with pytest.raises(Exception):
        standards_compiler.compile_standard(db.connect(), "x-book", label)
    with pytest.raises(Exception):
        with standards_lane.open_for(
            db.connect(), ["x-book"], user="standards converter"
        ):
            pass
    assert app.seen == []


APP_STYLE = (
    "Here is my reading of the requirement.\n```json\n{body}\n```\nI hope this helps."
)


def test_the_typed_check_reads_an_app_style_answer():
    from app import rule_typed_check
    from app.aim_review import host_model

    schema = rule_typed_check.ANSWER_SCHEMA
    text = APP_STYLE.format(body='{"op": "is_not", "values": ["cast iron"]}')
    want = {"op": "is_not", "values": ["cast iron"]}
    assert host_model.parse_json(text, frozenset(schema["required"])) == want
    read = claude_host._structured(text, sorted(schema["required"]), schema)
    assert rule_typed_check._reply({"text": read}) == want


def test_the_converter_reads_an_app_style_answer():
    from types import SimpleNamespace

    from app import standards_converter
    from app.aim_review import host_model

    schema = standards_converter.SCHEMA
    body = '{"checks": [{"i": 0, "field": 0, "comparator": "<=", "limit": "25", "unit": "bar", "quote": "x"}]}'
    text = APP_STYLE.format(body=body)
    assert (
        host_model.parse_json(text, frozenset(schema["required"]))["checks"][0]["i"]
        == 0
    )
    read = claude_host._structured(text, sorted(schema["required"]), schema)
    got = standards_converter._answers(
        SimpleNamespace(text=read, schema_errors=(), truncated=False), 1
    )
    assert got is not None and got[0]["limit"] == "25"


def test_a_partly_answered_compile_resumes_with_only_the_rest_and_no_rule_twice(
    app, monkeypatch
):
    from app import compiled_rule_pages

    monkeypatch.setattr(compiled_rule_pages, "MAX_RULES_PER_CHUNK", 1)  # two requests

    def off_after_first(_req):
        monkeypatch.setattr(settings, "aim_mcp_host_enabled", False)
        app.after = None

    app.after = off_after_first
    first = _compile()
    assert first["chunks"] == 2 and first["answered_by_claude_app"] == 1, first
    # a waiting compile stores no rule: the answered request is kept in the batch store until every request is answered
    assert len(app.seen) == 1 and _rules() == []
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    second = _compile()
    assert len(app.seen) == 2, second  # only the unanswered request was asked again
    keys = [(r["clause"], r["page"], r["quote"]) for r in _rules()]
    assert len(keys) == len(set(keys)) == 2, (
        keys
    )  # every rule once: replaced, not added to
