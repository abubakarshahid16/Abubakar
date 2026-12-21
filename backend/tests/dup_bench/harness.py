"""THE DUPLICATE-COMMENT BENCHMARK's harness (ARCHITECTURE-CONSOLIDATION section 4, step 1: measure main as it is).

Each fixture (`tests/fixtures/synthetic/duplicates/case_NN.json`, invented text only) is one invented paper, its invented rule
books, the route it runs on and the scripted answers of the review's steps. Every planted issue carries a unique invented token
(`ZQ-nnn`) on its page and in the comments about it, so the rows of the files map back to the issues.

ONE RUN, as a user starts it: the plan (GET /api/reviews/plan), the start with the listed ids (POST /api/reviews/start), the
worker's REAL job (`aim_review_jobs.claim_next` + `run`), then the page (GET .../general), the team workbook, the client CRS and,
for a signed case, the contractor copy, each re-read from its xlsx bytes. Who answers the steps, per route:

  * app   - the real `host_model.HostModel` (the job picks it: AIM_MCP_HOST_ENABLED on, the plan on Claude) and a fake connected
            app on a thread that takes each request file and answers it IN APP STYLE (a sentence, a fenced JSON block, a closing
            line; sometimes a foreign example in the words), read by the real `host_model` -> `prompts.parse_json`;
  * api   - the real `engine.ClaudeModel` with a fake `reader_transport.transport` (USD 0: nothing leaves; the spend ledger is a
            temp file), the answer read by the real `_text_of` -> `parse_json`;
  * local - the real `local_model.LocalModel` with a fake `model_transport.post_json`, read by its real reader.

The answers come from the method's own fake (`aim_review.fake.FakeModel.fake_answer`: identify, select, checklist, coverage) with
the fixture's scripted answers laid over it per step. Placeholders in a scripted answer are filled from the step's own prompt:
"$RULEn" (the n-th rule id the prompt lists), "$ID:ZQ-nnn" (the comment id whose shown line holds that token), "$ROW:ZQ-nnn"
(the CRS editor's row id whose line holds it), "$LINE:ZQ-nnn#k" (the id of the k-th line of the prompt that holds that token: the
same-issue step's lines, `aim_review_same_issue`, where two lines quote one statement).

Nothing here is product code; nothing is sent; no money is spent.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import io
import json
import re
import secrets
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import load_workbook

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic" / "duplicates"
BASELINE = Path(__file__).resolve().parent / "baseline.json"
TOKEN = re.compile(r"ZQ-\d{3}")
ROUTES = ("app", "api", "local")
NOW = "2026-12-16T00:00:00Z"
SIGN_CODE = "Approved with Comments"
#: The general review's switches the test session pins OFF (`env_isolation.TEST_PINS`) that are ON in the app: set to the code's
#: default here, so the benchmark measures the review as it runs live. The child process stays off (one process, same code).
LIVE_SWITCHES = (
    "aim_focused_review_enabled",
    "aim_comment_bar_enabled",
    "aim_ai_bar_check_enabled",
    "aim_ai_first_numbers_enabled",
    "aim_listed_papers_enabled",
    "aim_derived_figures_enabled",
    "aim_question_set_answers_enabled",
)


def load_cases() -> list[dict]:
    return [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted(FIXTURES.glob("case_*.json"))
    ]


def routes_of(case: dict) -> tuple[str, ...]:
    return ROUTES if case["route"] == "all" else (case["route"],)


# ------------------------------------------------------------------ settings for one throwaway world


class Patches:
    """setattr with undo (the harness runs under pytest's monkeypatch and from the script alike)."""

    def __init__(self) -> None:
        self._undo: list[tuple] = []

    def set(self, obj, name: str, value) -> None:
        self._undo.append((obj, name, getattr(obj, name)))
        setattr(obj, name, value)

    def undo(self) -> None:
        while self._undo:
            obj, name, value = self._undo.pop()
            setattr(obj, name, value)


def _hex(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _doc(conn, doc_id: str, role: str, pages: dict[int, str]) -> None:
    conn.execute(
        "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, page_count, status, uploaded_at)"
        " VALUES (?, ?, ?, 1, ?, ?, 'ready', ?)",
        (doc_id, f"{doc_id}.pdf", _hex(doc_id), f"/nowhere/{doc_id}", len(pages), NOW),
    )
    conn.execute(
        "INSERT INTO document_classification (document_id, document_role, suggested_by) VALUES (?, ?, 'test')",
        (doc_id, role),
    )
    for n, t in pages.items():
        conn.execute(
            "INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, ?, ?, ?, 0)",
            (doc_id, n, t, len(t)),
        )


#: The paper kinds a rule label may name (the table's own check); a paper of another kind (a specification) gets no labels.
LABEL_KINDS = frozenset(
    {"datasheet", "procedure", "drawing", "calculation", "contract", "other"}
)


def paper_id(case: dict) -> str:
    return f"doc_dupb{case['id']:02d}p"


def _library(case: dict) -> list[str]:
    from app import db, rule_equipment, rule_label_schema, submittal_review

    db.init_db()
    submittal_review.ensure_schema()
    conn = db.connect()
    rule_label_schema.create_tables(conn)
    rule_equipment.create_tables(conn)
    kind, paper = case["kind"], paper_id(case)
    with conn:
        _doc(conn, paper, case["role"], {int(k): v for k, v in case["pages"].items()})
        for b, book in enumerate(case["books"], 1):
            bid = f"doc_dupb{case['id']:02d}b{b}"
            pages: dict[int, str] = {}
            for clause, text in book["rules"]:
                pages[1] = (
                    pages.get(1, f"Invented rule book {b} section heading\n")
                    + f"{clause} {text}\n"
                )
            _doc(conn, bid, "COMPANY_STANDARD", pages)
            for i, (clause, text) in enumerate(book["rules"]):
                rid = f"req_{bid}_{i}"
                conn.execute(
                    "INSERT INTO standard_requirements (id, standard_document_id, clause, page, requirement_text, source_text,"
                    " created_at, updated_at) VALUES (?, ?, ?, 1, ?, ?, 'x', 'x')",
                    (rid, bid, clause, text, text),
                )
                if (
                    kind not in LABEL_KINDS
                ):  # a label names one of the table's kinds; no label for another kind
                    continue
                conn.execute(
                    "INSERT INTO rule_label (source, rule_ref, paper_kind, state, a_model, a_prompt, a_answer_sha256, b_model,"
                    " b_prompt, b_answer_sha256, reading_json, quote_page, quote_sha256, labelled_at)"
                    " VALUES ('requirement', ?, ?, 'ai_approved', 'model-a', 'p', ?, 'model-b', 'p', ?, ?, 1, ?, 'x')",
                    (
                        rid,
                        kind,
                        _hex("a" + rid),
                        _hex("b" + rid),
                        json.dumps({"subject": "invented subject"}),
                        _hex(rid),
                    ),
                )
        conn.execute(
            "INSERT OR REPLACE INTO document_kinds (document_id, kind, state, routed_at) VALUES (?, ?, 'confirmed', 'x')",
            (paper, kind),
        )
    return [r[0] for r in conn.execute("SELECT id FROM documents")]


def _user(user_id: str, docs: list[str]) -> dict:
    from app import auth, db

    with db.connect() as conn:
        conn.execute("INSERT INTO users (id,email,display_name,password_hash,is_active,created_at) VALUES (?,?,?,'x',1,?)",
                     (user_id, f"{user_id}@invented.invalid", user_id, NOW))  # fmt: skip
        rid = f"r-{user_id}"
        conn.execute(
            "INSERT INTO roles (id,name,description,kind,created_at) VALUES (?,?,'',?,?)",
            (rid, rid, "discipline", NOW),
        )
        conn.execute(
            "INSERT INTO user_roles (user_id,role_id,granted_at) VALUES (?,?,?)",
            (user_id, rid, NOW),
        )
        conn.execute("INSERT OR IGNORE INTO roles (id,name,description,kind,created_at)"
                     " VALUES ('role_admin','admin','','capability',?)", (NOW,))  # fmt: skip
        adm = conn.execute("SELECT id FROM roles WHERE name = 'admin'").fetchone()["id"]
        conn.execute(
            "INSERT INTO user_roles (user_id,role_id,granted_at) VALUES (?,?,?)",
            (user_id, adm, NOW),
        )
        for d in docs:
            conn.execute(
                "INSERT INTO document_role_access (document_id,role_id,granted_at) VALUES (?,?,?)",
                (d, rid, NOW),
            )
    return {"Authorization": f"Bearer {auth.issue_token(user_id)}"}


@contextlib.contextmanager
def world(tmp: Path, case: dict, route: str):
    """A throwaway data folder and database holding the case's paper and books; the route's switches; a signed-in admin."""
    from app import access, auth, db, fts_index, review_engine, submittal_review
    from app.aim_review import host_model
    from app.config import settings

    p = Patches()
    p.set(settings, "data_dir", tmp)
    p.set(settings, "db_path", tmp / "bench.sqlite")
    p.set(settings, "auth_mode", access.AUTH_REQUIRED)
    p.set(settings, "auth_secret", secrets.token_urlsafe(48))
    p.set(settings, "geometry_reader_enabled", False)
    p.set(settings, "job_max_running", 1)
    p.set(settings, "review_old_engine_enabled", False)
    p.set(settings, "agent_review_enabled", True)
    p.set(settings, "claude_approved_list_enforced", False)
    p.set(settings, "claude_spend_log", tmp / "spend.jsonl")
    p.set(settings, "aim_mcp_host_enabled", route == "app")
    p.set(host_model, "POLL_SECONDS", 0.005)
    from app import claude_only

    # the bench's recorded routes (the app, and the API route with a recorded fake answer, never a real call) as the suite knew
    # them: the old paths through the test seam (the switch LOCAL_REASONING_ENABLED is retired, 16 Dec 2026)
    p.set(claude_only, "_LOCAL_FOR_TESTS", True)
    for name in (
        LIVE_SWITCHES
    ):  # the review as the app runs it (the test session pins these off)
        p.set(settings, name, type(settings).model_fields[name].default)
    real = review_engine.read_facts

    def lane_open(
        conn, document_id, allowed
    ):  # as `test_aim_dry_run`: the lane "open" only in the plan's facts
        facts, reading = real(conn, document_id, allowed)
        return dataclasses.replace(facts, agent_enabled=True, provider="per_task", agent_engine_claude=True, lane_open=True,
                                   caps_ok=True), reading  # fmt: skip

    p.set(review_engine, "read_facts", lane_open)
    db.reset_connection()
    try:
        db.init_db()
        submittal_review.ensure_schema()
        submittal_review.migrate_facts_to_per_document()
        fts_index.ensure_schema()
        access.set_user_resolver(auth.resolve_user_id)
        ids = _library(case)
        yield {"headers": _user("bench_engineer", ids), "ids": ids}
    finally:
        access.set_user_resolver(None)
        p.undo()
        db.reset_connection()


# ------------------------------------------------------------------ the scripted answers


def _rule_ids(prompt: str) -> list[str]:
    out: list[str] = []
    for r in re.findall(r'"rule": "([A-Z]+\d+)"', prompt):
        if r not in out:
            out.append(r)
    return out


def _id_of(prompt: str, token: str, key: str) -> str:
    for line in prompt.splitlines():
        if token in line:
            got = re.search(rf'"{key}": "([A-Z]+\d+)"', line)
            if got:
                return got.group(1)
    return ""


def _nth_id(prompt: str, token: str, k: int) -> str:
    found = [
        ln
        for ln in prompt.splitlines()
        if token in ln and re.search(r'"id": "[A-Z]+\d+"', ln)
    ]
    return (
        re.search(r'"id": "([A-Z]+\d+)"', found[k - 1]).group(1)
        if len(found) >= k
        else ""
    )


def _fill(obj, prompt: str):
    if isinstance(obj, dict):
        return {k: _fill(v, prompt) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_fill(v, prompt) for v in obj]
    if isinstance(obj, str) and obj.startswith("$"):
        if obj.startswith("$RULE"):
            rules = _rule_ids(prompt)
            n = int(obj[5:] or 1)
            return rules[n - 1] if len(rules) >= n else ""
        if obj.startswith("$ID:"):
            return _id_of(prompt, obj[4:], "id")
        if obj.startswith("$ROW:"):
            return _id_of(prompt, obj[5:], "id")
        if obj.startswith("$LINE:"):
            token, _, k = obj[6:].partition("#")
            return _nth_id(prompt, token, int(k or 1))
    return obj


def _permuted(answer: dict) -> dict:
    """The same answer with its lists of comments and additions in reverse order (repeatability under answer order)."""
    out = dict(answer)
    for key in ("comments", "add"):
        if isinstance(out.get(key), list):
            out[key] = list(reversed(out[key]))
    return out


class Script:
    """The answer of each step: the method's own fake, the fixture's scripted answer laid over it (a dict: the step's FIRST call;
    a list: the n-th call), placeholders filled from the step's prompt; a step the fake does not know answers its keys empty."""

    def __init__(self, case: dict, permute: bool = False) -> None:
        from app.aim_review.engine import FakeModel

        self.case, self.permute = case, permute
        self.fake = FakeModel(
            kind=case["kind"], subject_key=f"dupbench_{case['id']:02d}"
        )
        self.calls: Counter = Counter()
        self.lock = threading.Lock()

    def answer(self, step: str, cached: str, prompt: str) -> dict:
        from app.aim_review.prompts import ANSWER_KEYS

        with self.lock:
            n = self.calls[step]
            self.calls[step] += 1
        try:
            base = self.fake.fake_answer(step, cached or "", prompt or "")
        except (IndexError, ValueError):
            base = None
        base = dict(base) if isinstance(base, dict) else {}
        given = self.case.get("answers", {}).get(step)
        if isinstance(given, list):
            given = given[n] if n < len(given) else None
        elif n > 0:
            given = None
        if given:
            base.update(_fill(given, prompt or ""))
        for key in ANSWER_KEYS.get(step) or ():
            if not base:
                base[key] = []
        if step == "aim_identify":
            base.setdefault("kind", self.case["kind"])
        return _permuted(base) if self.permute else base


#: The app's real answer forms (REVIEW.md, 16 Dec 2026: a sentence, a fenced JSON block, a closing line; sometimes an example).
def app_text(obj: dict, n: int) -> str:
    body = json.dumps(obj, indent=1, ensure_ascii=False)
    forms = (
        f"Here is my answer.\n```json\n{body}\n```\nThat covers every item shown.",
        f"I read every page. Notes on {{page 1}} below.\n```json\n{body}\n```\nAll pages above are reported.",
        f'Answer (in the shape {{"example": [...]}} as asked):\n```json\n{body}\n```\nEnd of answer.',
    )
    return forms[n % len(forms)]


# ------------------------------------------------------------------ the three routes' fakes


@contextlib.contextmanager
def app_host(script: Script):
    """A fake connected Claude app: takes each waiting request file and answers it in app style (`host_queue`)."""
    from app.aim_review import host_model

    root = host_model.queue_dir()
    host_model.touch_alive(root)
    stop = threading.Event()
    count = [0]

    def loop():
        while not stop.is_set():
            req = host_model.next_request(root)
            if req is None:
                time.sleep(0.003)
                continue
            out = script.answer(
                req.get("step", ""), req.get("material", ""), req.get("question", "")
            )
            host_model.submit_answer(
                root, req["id"], app_text(out, count[0]), "invented-host-model"
            )
            count[0] += 1

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    try:
        yield
    finally:
        stop.set()
        t.join(timeout=5)


@contextlib.contextmanager
def api_lane(script: Script):
    """The Claude API lane with a fake socket (`reader_transport.transport`): the real ClaudeModel, request build and reader."""
    from app import agent_claude, reader_transport

    p = Patches()
    real_send_once = agent_claude._send_once
    count = [0]

    def send_once(raw, request, body, step=agent_claude.STEP):
        def raw_for_step(url, *, headers, body, timeout):
            del url, headers, timeout
            cached = "".join(
                str(b.get("text") or "")
                for b in body.get("system") or []
                if isinstance(b, dict)
            )
            prompt = "".join(
                str(b.get("text") or "")
                for b in body["messages"][0]["content"]
                if isinstance(b, dict)
            )
            out = script.answer(step, cached, prompt)
            count[0] += 1
            return {"model": body["model"], "stop_reason": "end_turn", "usage": {"input_tokens": 10, "output_tokens": 10},
                    "content": [{"type": "text", "text": app_text(out, count[0])}]}  # fmt: skip

        return real_send_once(raw_for_step, request, body, step)

    p.set(reader_transport, "transport", lambda: lambda *a, **k: None)
    p.set(agent_claude, "_request", lambda model, max_tokens, env: {"url": "https://fake.invalid/v1/messages", "headers": {},
                                                                      "body": {}, "timeout": 5.0})  # fmt: skip
    p.set(agent_claude, "_send_once", send_once)
    try:
        yield
    finally:
        p.undo()


def local_model(script: Script):
    """The real LocalModel with a fake `model_transport.post_json` (the step is told by the model's own `ask`)."""
    from app import agent_review_local, model_transport
    from app.aim_review import local_model as LM

    here = threading.local()
    count = [0]

    class BenchLocal(LM.LocalModel):
        def ask(self, *, step, **kw):
            here.step = step
            return super().ask(step=step, **kw)

    def post_json(path, body, timeout=None, **_kw):
        del timeout
        if path != "/api/chat":
            return {"capabilities": []}
        msgs = body["messages"]
        system = "".join(m["content"] for m in msgs if m["role"] == "system")
        prompt = "".join(m["content"] for m in msgs if m["role"] == "user")
        out = script.answer(getattr(here, "step", ""), system, prompt)
        count[0] += 1
        whole = "\n".join(m["content"] for m in msgs)
        return {"model": "invented-local-model", "done_reason": "stop", "message": {"content": app_text(out, count[0])},
                "prompt_eval_count": agent_review_local.lower_bound_tokens(whole) + 1, "eval_count": 10}  # fmt: skip

    model = BenchLocal("invented-local-model", steps={})
    return model, (model_transport, "post_json", post_json)


# ------------------------------------------------------------------ one run, its files and their rows


def _cells(row) -> str:
    return " | ".join(str(v) for v in row if v not in (None, ""))


def sheet_rows(xlsx: bytes, title: str | None = None) -> list[str]:
    """Every non-empty row after the header of one sheet (or of every sheet when `title` is None), as text."""
    wb = load_workbook(io.BytesIO(xlsx), read_only=True)
    sheets = [wb[title]] if title else wb.worksheets
    out = []
    for ws in sheets:
        for row in ws.iter_rows(min_row=2, values_only=True):
            text = _cells(row)
            if text:
                out.append(text)
    return out


def team_rows(xlsx: bytes) -> list[str]:
    """The team workbook's rows that carry a point to the contractor: "Comments" and the confirmations' sheet."""
    from app import aim_review_sheet as S

    names = set(load_workbook(io.BytesIO(xlsx), read_only=True).sheetnames)
    return [
        r
        for t in (S.COMMENTS, S.TO_CONFIRM, S.CONFIRMATIONS)
        if t in names
        for r in sheet_rows(xlsx, t)
    ]


#: The one part of an xlsx that holds the time the file was written (openpyxl stamps it at each build, to the second).
WRITE_TIME_PART = "docProps/core.xml"


def _parts_hash(xlsx: bytes) -> str:
    """sha256 over every byte of every part of the xlsx except its write-time stamp (`WRITE_TIME_PART`)."""
    import zipfile

    h = hashlib.sha256()
    with zipfile.ZipFile(io.BytesIO(xlsx)) as z:
        for name in sorted(z.namelist()):
            if name != WRITE_TIME_PART:
                h.update(name.encode())
                h.update(z.read(name))
    return h.hexdigest()


def run_once(
    tmp: Path, case: dict, route: str, permute: bool = False, raw: bool = False
) -> dict:
    """One review of the case's paper on one route, as a user runs it; the files' rows and the counts. `raw`: also the page's
    JSON and each file's bytes (`raw_page`, `raw_files`; the pinned-output test `test_dup_bench_golden`)."""
    from fastapi.testclient import TestClient

    from app.main import app

    script = Script(case, permute)
    t0 = time.time()
    with world(tmp, case, route) as w:
        client = TestClient(app)
        h, paper = w["headers"], paper_id(case)
        engine = "local" if route == "local" else "claude"
        out: dict = {"case": case["id"], "route": route, "permute": permute}
        runs = []
        for _n in range(2 if case.get("signed") else 1):
            run_id = _start_and_run(client, h, paper, engine, route, script)
            runs.append(run_id)
            if case.get("signed") and len(runs) == 1:
                out["signed"] = _sign(client, h, paper, run_id)
        run_id = runs[0]
        page = client.get(
            f"/api/reviews/papers/{paper}/general", params={"run_id": run_id}, headers=h
        )
        assert page.status_code == 200, page.text
        page = page.json()
        team = client.get(f"/api/reviews/papers/{paper}/general/sheet", params={"run_id": run_id, "rough_draft_ok": True},
                          headers=h)  # fmt: skip
        crs = client.get(f"/api/reviews/papers/{paper}/general/sheet",
                         params={"run_id": run_id, "copy": "crs", "rough_draft_ok": True}, headers=h)  # fmt: skip
        out.update(status=page.get("status"), completeness=page.get("completeness") or {}, points=len(page.get("points") or []),
                   page_comments=len(page.get("comments") or []), team_status=team.status_code, crs_status=crs.status_code,
                   steps=dict(script.calls), failed_steps=_failed(page), engines=_engines(page))  # fmt: skip
        if team.status_code == 200:
            out["team_comments"] = team_rows(team.content)
            out["team_all"] = sheet_rows(team.content, "All points")
        if crs.status_code == 200:
            out["crs_rows"] = sheet_rows(crs.content)
        con = None
        if case.get("signed"):
            out["signed_after"] = _signed_files(client, h, paper, run_id)
            con = client.get(f"/api/reviews/papers/{paper}/general/sheet", params={"run_id": run_id, "copy": "contractor"},
                             headers=h)  # fmt: skip
            if con.status_code == 200:
                out["contractor_rows"] = sheet_rows(con.content)
        if raw:
            out["raw_page"] = page
            out["raw_files"] = {name: (r.status_code, r.content if r.status_code == 200 else b"")
                                for name, r in (("team", team), ("crs", crs), ("contractor", con)) if r is not None}  # fmt: skip
    out["seconds"] = round(time.time() - t0, 2)
    return out


def _start_and_run(
    client, h, paper: str, engine: str, route: str, script: Script
) -> str:
    from app import aim_review_jobs, job_queue

    plan = client.get(
        "/api/reviews/plan",
        params={"submittal_document_id": paper, "engine": engine},
        headers=h,
    )
    assert plan.status_code == 200, plan.text
    shown = [d["id"] for d in (plan.json().get("documents") or {}).get("leaving") or []]
    started = client.post("/api/reviews/start", json={"submittal_document_id": paper, "engine": engine,
                                                      "shown_document_ids": shown}, headers=h)  # fmt: skip
    assert started.status_code == 200, started.text
    run_id = started.json()["review_run_id"]
    worker = job_queue.worker_id()
    job_id = aim_review_jobs.claim_next(worker)
    assert job_id is not None
    if route == "app":
        with app_host(script):
            state = aim_review_jobs.run(job_id, worker)
    elif route == "api":
        with api_lane(script):
            state = aim_review_jobs.run(job_id, worker)
    else:
        model, (mod, name, fake) = local_model(script)
        p = Patches()
        p.set(mod, name, fake)
        try:
            state = aim_review_jobs.run(job_id, worker, model=model)
        finally:
            p.undo()
    assert state == job_queue.DONE, state
    return run_id


def _failed(page: dict) -> list[str]:
    calls = (page.get("run") or {}).get("calls") or page.get("calls") or []
    return sorted(
        {
            f"{c.get('step')}: {c.get('code')}"
            for c in calls
            if isinstance(c, dict) and c.get("ok") is False
        }
    )


def _engines(page: dict) -> list[str]:
    """The engines that answered the run's model calls, from its own record (proves which lane the run took)."""
    calls = (page.get("run") or {}).get("calls") or page.get("calls") or []
    return sorted({str(c.get("engine") or "claude") for c in calls if isinstance(c, dict) and c.get("model") != "code"
                   and c.get("ok") is not False})  # fmt: skip


def _signed_files(client, h, paper: str, run_id: str) -> dict:
    got = {}
    for copy in ("team", "crs", "contractor"):
        r = client.get(
            f"/api/reviews/papers/{paper}/general/sheet",
            params={"run_id": run_id, "copy": copy},
            headers=h,
        )
        got[copy] = {"status": r.status_code, "sha256": hashlib.sha256(r.content).hexdigest() if r.status_code == 200 else "",
                     "parts": _parts_hash(r.content) if r.status_code == 200 else ""}  # fmt: skip
    return got


def _sign(client, h, paper: str, run_id: str) -> dict:
    base = f"/api/reviews/papers/{paper}/general"
    r = client.post(f"{base}/accept-rest", json={"run_id": run_id}, headers=h)
    assert r.status_code == 200, r.text
    r = client.post(
        f"{base}/signoff", json={"run_id": run_id, "review_code": SIGN_CODE}, headers=h
    )
    assert r.status_code == 200, r.text
    first = _signed_files(client, h, paper, run_id)
    again = _signed_files(
        client, h, paper, run_id
    )  # the control: the same download twice, nothing changed in between
    return {
        **first,
        "control": {k: first[k]["sha256"] == again[k]["sha256"] for k in first},
    }


# ------------------------------------------------------------------ the metrics (each with its denominator)


#: The words a row carries when code says it may repeat another row (step 3's team flags: "possibly the same as row with line N",
#: and "two rule books cover this point: see row with line N", reviewer of #2289: the second is a flagged repeat too): counted so
#: the bar can allow a labelled repeat on the cases whose target says so.
POSSIBLE_REPEAT = "possibly the same as row"
TWO_BOOKS_REPEAT = "two rule books cover this point"
REPEAT_FLAGS = (POSSIBLE_REPEAT, TWO_BOOKS_REPEAT)


def _issues_of(row: str, issue_map: dict[str, str]) -> set[str]:
    return {issue_map[t] for t in TOKEN.findall(row) if t in issue_map}


def score_rows(rows: list[str], case: dict, all_points: list[str]) -> dict:
    """duplicate extra rows / expected issues; false-merge rows / rows naming an issue; silent loss (an expected issue on no row
    here and nowhere on All points)."""
    imap = case["issues"]
    expected = sorted(set(imap.values()))
    named = [_issues_of(r, imap) for r in rows]
    named = [s for s in named if s]
    merged = [s for s in named if len(s) > 1]
    single = Counter(next(iter(s)) for s in named if len(s) == 1)
    flagged_by = Counter(
        next(iter(_issues_of(r, imap)))
        for r in rows
        if any(f in r.lower() for f in REPEAT_FLAGS) and len(_issues_of(r, imap)) == 1
    )
    # a repeat row that carries the team flag "possibly the same as row ..." is a FLAGGED repeat (reported apart), never a silent
    # extra row; the first row of an issue is never a repeat, so at most n - 1 of its n rows count as flagged
    flagged = sum(min(flagged_by[i], n - 1) for i, n in single.items() if n > 1)
    extra = sum(max(0, n - 1) for n in single.values()) - flagged
    labelled = flagged
    on_rows = set().union(*named) if named else set()
    on_all = (
        set().union(*(_issues_of(r, imap) for r in all_points)) if all_points else set()
    )
    apart_broken = sum(
        1
        for s in named
        for a, b in case.get("apart", [])
        if imap.get(a) in s and imap.get(b) in s
    )
    return {
        "expected": len(expected), "rows_naming": len(named), "extra_rows": extra, "flagged_repeat": labelled, "false_merge_rows": len(merged),
        "silent_loss": sum(1 for i in expected if i not in on_rows and i not in on_all),
        "not_on_rows": sum(1 for i in expected if i not in on_rows), "apart_joined": apart_broken,
        "partition": hashlib.sha256(json.dumps(sorted(sorted(set(TOKEN.findall(r))) for r in rows if TOKEN.search(r))).encode())
        .hexdigest()[:12],
    }  # fmt: skip


def score(run: dict, case: dict) -> dict:
    all_points = run.get("team_all") or []
    out = {"completeness_ok": bool((run.get("completeness") or {}).get("ok")), "team_status": run["team_status"],
           "crs_status": run["crs_status"]}  # fmt: skip
    if "team_comments" in run:
        out["team"] = score_rows(run["team_comments"], case, all_points)
    if "crs_rows" in run:
        out["crs"] = score_rows(run["crs_rows"], case, all_points)
    if "contractor_rows" in run:
        out["contractor"] = score_rows(run["contractor_rows"], case, all_points)
    if case.get("signed"):
        before, after = run.get("signed") or {}, run.get("signed_after") or {}
        out["signed_identical"] = {k: (before.get(k, {}).get("sha256") == after.get(k, {}).get("sha256"),
                                       before.get(k, {}).get("parts") == after.get(k, {}).get("parts"))
                                   for k in ("team", "crs", "contractor") if before.get(k, {}).get("status") == 200}  # fmt: skip
    return out


def run_case(tmp_root: Path, case: dict, repeats: int = 3) -> dict:
    """Every route of the case: `repeats` runs plus one with the answer order permuted; the scores and the repeatability."""
    result: dict = {}
    for route in routes_of(case):
        runs = []
        for k in range(repeats + 1):
            d = tmp_root / f"c{case['id']:02d}-{route}-{k}"
            d.mkdir(parents=True, exist_ok=True)
            runs.append(run_once(d, case, route, permute=(k == repeats)))
        scores = [score(r, case) for r in runs]
        parts = {s.get("team", {}).get("partition") for s in scores}
        result[route] = {"score": scores[0], "repeatable": len(parts) == 1, "partitions": sorted(p for p in parts if p),
                         "seconds": round(sum(r["seconds"] for r in runs), 2), "runs": len(runs),
                         "steps": runs[0]["steps"], "failed_steps": runs[0]["failed_steps"], "engines": runs[0]["engines"],
                         "points": runs[0]["points"], "page_comments": runs[0]["page_comments"]}  # fmt: skip
    return result


def totals(results: dict[int, dict]) -> dict:
    """Per route: sums over the cases (the denominators are the sums of expected issues and of rows naming an issue)."""
    by: dict[str, dict] = defaultdict(lambda: Counter())
    for res in results.values():
        for route, r in res.items():
            t = r["score"].get("team") or {}
            c = by[route]
            c["cases"] += 1
            c["expected"] += t.get("expected", 0)
            c["extra_rows"] += t.get("extra_rows", 0)
            c["flagged_repeat"] += t.get("flagged_repeat", 0)
            c["rows_naming"] += t.get("rows_naming", 0)
            c["false_merge_rows"] += t.get("false_merge_rows", 0)
            c["silent_loss"] += t.get("silent_loss", 0)
            c["completeness_ok"] += int(r["score"]["completeness_ok"])
            c["repeatable"] += int(r["repeatable"])
    return {k: dict(v) for k, v in by.items()}


def baseline_of(results: dict) -> dict:
    """The recorded baseline: per case and route, the team and client-CRS counts (counts only, no text)."""
    keys = (
        "expected",
        "rows_naming",
        "extra_rows",
        "flagged_repeat",
        "false_merge_rows",
        "silent_loss",
        "not_on_rows",
    )
    cases: dict = {}
    for cid, res in sorted(results.items(), key=lambda kv: int(kv[0])):
        for route, r in res.items():
            entry = {
                out: {k: r["score"][out][k] for k in keys}
                for out in ("team", "crs", "contractor")
                if out in r["score"]
            }
            entry.update(
                completeness_ok=r["score"]["completeness_ok"],
                repeatable=r["repeatable"],
                crs_status=r["score"]["crs_status"],
            )
            cases.setdefault(str(cid), {})[route] = entry
    return {
        "measured_on": "origin/main, 16 Dec 2026",
        "note": "counts only; rows = team Comments + To confirm",
        "cases": cases,
        "totals": totals(results),
    }
