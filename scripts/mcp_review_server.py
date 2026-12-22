"""THE MCP SERVER OF THE RAG INTELLIGENCE SYSTEM (owner, 30 Nov 2026, #1584): a Claude app connected to this computer answers the
steps of a general review that the app itself runs, and may use the app's own checking tools.

    <the app's python> scripts/mcp_review_server.py            (started by the Claude app as a local "stdio" MCP server)

WHAT IT IS. MCP (Model Context Protocol) lets a Claude app call tools on this computer. This server speaks it over its own
standard input and output: it opens NO socket and makes NO Claude API call. The review is still started in the app with the one
Review button (the list of documents is shown first and stored with the run); the app's job hands each step to this server
through files in the data folder (`app/aim_review/host_queue.py`), the Claude app answers, and the app's own code verifies every
quote, clause, number and unit and writes the comment sheet. Nothing here decides a verdict.

THE TOOLS
  review_next_step        the next step waiting for an answer (a person's chat request first, then the oldest) (its instructions, its material, its question), or "nothing waiting"
  review_submit_answer    the answer to one step, as the JSON object its instructions ask for
  review_status           a run's state, counts and where to open it in the app (counts and ids only)
  review_documents        the documents on the stored list of a review that is running now (ids, kind, pages; no file names)
  document_read           pages of ONE of those documents (text), after the app's own send gate says yes
  standards_search        requirements of the rule books on that list that hold all the given words
  verify_quote            code's check that a quote is on a page of one of those documents
  verify_numbers          code's comparison of a value against a limit, with units (pass / fail / cannot)

PRIVACY (CLAUDE.md rule 1). Document text leaves this computer for Claude only through the review steps and the read tools,
only for documents on the STORED list of a review that is running now and whose stored plan puts it on Claude (a Local only review,
or a run with no stored list, gives nothing, not even its paper), only while the MCP lane is switched on in the app's settings,
and only after `claude_approved.refusal` (the block list, the listed documents, contracts) says yes. A waiting step of a review
that is no longer running is removed, never handed over. On the LIVE data folder the app's own guard lets only the app's server
open the database for its checks, so there the read and check tools refuse (fail closed); the review steps work. The client's register is blocked on every route. Tool errors and
logs carry ids and counts only, never text. The queue functions are loaded from one standard-library file, so answering steps
never loads the app's settings; the read and check tools import the app's own modules when they are first used.

Environment: RAG_DATA_DIR (default: backend/data beside this script's repo). A test may pass `--data-dir`.
"""

from __future__ import annotations

import base64
import contextlib
import importlib.util
import json
import os
import signal
import sqlite3
import sys
import threading
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SERVER_NAME, SERVER_VERSION = "rag-intelligence-review", "0.1.0"
PROTOCOL = "2024-11-05"
MAX_PAGES_PER_READ = 10
MAX_SEARCH_ROWS = 20
MAX_WAIT_SECONDS = 50
#: A step longer than this is handed over in parts of this many characters (`review_step_part`): a Claude app shows a tool's
#: answer only up to a size, and the host has no file tool to read a longer one from disk.
PART_CHARS = 18000


def _step_text(req: dict) -> str:
    return (
        "INSTRUCTIONS\n" + str(req.get("instructions") or "") + "\n\nMATERIAL\n" + str(req.get("material") or "")
        + "\n\nQUESTION\n" + str(req.get("question") or "")
    )  # fmt: skip


def _parts(text: str) -> list[str]:
    return [text[i : i + PART_CHARS] for i in range(0, len(text), PART_CHARS)] or [""]


def _queue_module():
    path = REPO / "backend" / "app" / "aim_review" / "host_queue.py"
    spec = importlib.util.spec_from_file_location("rag_host_queue", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


QUEUE = _queue_module()


class Refused(Exception):
    """A tool call that is not allowed or not possible. The message is plain words with ids and counts only."""


class Server:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.root = self.data_dir / "mcp_host"
        #: the app's database (read only here); RAG_DB_PATH or a test may name it when it is not the default file of the folder
        self.db_path = Path(
            os.environ.get("RAG_DB_PATH") or self.data_dir / "rag_intelligence.sqlite"
        )
        #: request id -> the parts of a long step this server has handed over: an answer is taken only after all of them
        self._served: dict[str, set[int]] = {}
        #: the model name the connected app last reported in THIS session (one app process, one connection): an answer that
        #: omits it is recorded with it, so every answer names the model that wrote it (owner, 16 Dec 2026; MR scoring of
        #: ce58353c: 17 of 20 chat answers said "model not recorded"). Never invented: empty until the app names itself.
        self._model = ""
        #: this process as one of the sessions answering side by side (`host_queue.held_by_another`)
        self.worker = uuid.uuid4().hex[:12]

    # ------------------------------------------------------------------ the database, read only

    def _db(self) -> sqlite3.Connection:
        path = self.db_path
        if not path.exists():
            raise Refused("the app's database was not found in the data folder")
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def _active_runs(self, conn) -> dict[str, str]:
        """{run id: paper id} of the general reviews that are queued or running now. A SEALED run (a document it rests on was
        deleted: `sealed_access`, owner 16 Dec 2026) is never one of them: its steps are removed and its documents never read."""
        rows = conn.execute(
            "SELECT review_run_id, document_id FROM jobs WHERE stage = 'aim_review' AND state IN ('queued', 'running')"
        ).fetchall()
        active = {
            str(r["review_run_id"]): str(r["document_id"])
            for r in rows
            if r["review_run_id"]
        }
        if str(REPO / "backend") not in sys.path:
            sys.path.insert(0, str(REPO / "backend"))
        from app import sealed_access  # no app settings are loaded: it reads this read-only connection only

        sealed = sealed_access.frames(sealed_access.MACHINE, list(active), conn)
        return {run: paper for run, paper in active.items() if run not in sealed}

    def _app(self):
        """The app's own modules, for the read and check tools only. Refused unless the MCP lane is switched on in the app's
        settings and the app's data folder is the one this server was started on (one database, never two)."""
        if str(REPO / "backend") not in sys.path:
            sys.path.insert(0, str(REPO / "backend"))
        from app import review_engine
        from app.config import settings

        if not getattr(settings, "aim_mcp_host_enabled", False):
            raise Refused(
                "the MCP lane is switched off on this install (AIM_MCP_HOST_ENABLED)"
            )
        if (
            Path(settings.data_dir).resolve() != self.data_dir.resolve()
            or Path(settings.db_path).resolve() != self.db_path.resolve()
        ):
            raise Refused(
                "this server was started on another data folder than the app's own: nothing is read"
            )
        return review_engine

    def _listed(self, conn, run_id: str | None = None) -> dict[str, set[str]]:
        """{run id: the documents on its STORED list} for the reviews that are queued or running now AND whose stored plan puts the
        AI review on Claude. A run with no stored list or plan (Local only, an older route) gives nothing: not even its paper."""
        review_engine = self._app()
        from app import review_shown

        out: dict[str, set[str]] = {}
        for run in self._active_runs(conn):
            if run_id and run != run_id:
                continue
            try:
                if review_engine.ai_review_engine(conn, run) != review_engine.ON_CLAUDE:
                    continue
                ids = {
                    str(d) for d in (review_shown.shown_ids(conn, run) or ())
                }  # the app's own reading of the stored list
            except (sqlite3.Error, ValueError, TypeError):
                continue  # a list or a plan that cannot be read gives nothing
            if ids:
                out[run] = ids
        return out

    def _sweep(self) -> set[str]:
        """The reviews queued or running now. A waiting step of any other run (its worker died, the run ended) is removed: its
        material is never handed over later. Raises Refused when the app's database cannot be read (nothing is handed over)."""
        try:
            conn = self._db()
            try:
                active = set(self._active_runs(conn))
            finally:
                conn.close()
        except sqlite3.Error:
            raise Refused(
                "the app's database cannot be read: no step is handed over"
            ) from None
        for folder in ("requests", "answers"):
            for path in (
                (self.root / folder).glob("*.json")
                if (self.root / folder).is_dir()
                else ()
            ):
                body = QUEUE._read(self.root / "requests" / path.name) if folder == "requests" else {}
                if folder != "requests":
                    gone = not (self.root / "requests" / path.name).exists()
                elif QUEUE.is_task(body):  # another feature's request (the shared adapter): kept only until its deadline
                    gone = not QUEUE.task_waiting(body)
                else:
                    gone = body.get("run_id") not in active
                if gone:
                    path.unlink(missing_ok=True)
        QUEUE.sweep_images(self.root)  # a picture never outlives its step
        return active

    def _allowed_document(self, conn, document_id: str) -> str:
        """The run whose stored list holds this document, after the app's own send gate says yes. Raises Refused."""
        doc = str(document_id or "")
        for run, ids in self._listed(conn).items():
            if doc in ids:
                why = self._gate(run, doc)
                if why:
                    raise Refused(
                        f"not sent: the app's send gate refused document {doc} ({why})"
                    )
                return run
        raise Refused(
            f"not sent: document {doc} is not on the list of a review that is running now"
        )

    def _gate(self, run_id: str, document_id: str) -> str | None:
        self._app()
        from app import claude_approved, claude_spend
        from app.aim_review import host_model

        with claude_spend.for_run(run_id), claude_approved.reviewing(run_id):
            refused = host_model.gate_refusal([document_id])
        return None if refused is None else str(refused[0])

    # ------------------------------------------------------------------ the tools

    def review_next_step(self, run_id: str = "", wait_seconds: int = 0) -> dict:
        """`wait_seconds` (at most MAX_WAIT_SECONDS): wait that long for a step to arrive before answering "nothing waiting"."""
        deadline = time.time() + max(0, min(int(wait_seconds or 0), MAX_WAIT_SECONDS))
        running = len(
            self._sweep()
        )  # only steps of reviews running now are ever handed over
        req = QUEUE.next_request(self.root, run_id or None, self.worker)
        while req is None and time.time() < deadline:
            time.sleep(1.0)
            running = len(self._sweep())
            req = QUEUE.next_request(self.root, run_id or None, self.worker)
        if req is None:
            return {"waiting": 0, "reviews_running": running,
                    "message": "no review is queued or running now; one may start at any time: call review_next_step again with wait_seconds" if running == 0
                    else "nothing is waiting yet; a review is working: call review_next_step again with wait_seconds"}  # fmt: skip
        keys = req.get("answer_keys") or []
        head = {
            "waiting": len(QUEUE.pending(self.root, run_id or None)),
            "request_id": req["id"], "run_id": req.get("run_id", ""), "step": req["step"],
        }  # fmt: skip
        parts = _parts(_step_text(req))
        if (
            len(parts) > 1
        ):  # a long step: the first part now, the others with review_step_part
            self._served.setdefault(str(req["id"]), set()).add(1)
            body = {
                "parts": len(parts), "part": 1, "text": parts[0],
                "read_all_parts": f"This step has {len(parts)} parts. Call review_step_part with this request_id and part 2 to "
                f"{len(parts)}, in order, and read them ALL before you answer: the parts joined are the step's instructions, "
                "material and question.",
            }  # fmt: skip
        else:
            body = {"instructions": req.get("instructions", ""), "material": req.get("material", ""),
                    "question": req.get("question", "")}  # fmt: skip
        pictures = QUEUE.images_of(self.root, req)
        if req.get("images") and len(pictures) != len(req["images"]):
            # the step is ended with a failure the review records (no JSON: "no_json"), so it never blocks the steps behind it
            QUEUE.submit_answer(self.root, req["id"], "", "")
            raise Refused("a picture of this step could not be read from disk: the step was ended, call review_next_step again")
        if pictures:  # handed over as image content with this answer (`handle`); the step's text says how many
            body = {**body, "pictures": len(pictures), "_images": pictures,
                    "pictures_note": f"{len(pictures)} picture(s) of the paper follow this text: read them as the step asks."}  # fmt: skip
        return {
            **head,
            **body,
            "answer_format": "ONE JSON object, exactly as the instructions ask"
            + (f"; it must hold one of the keys: {', '.join(keys)}" if keys else ""),
            "rule": "Answer only from the material. Do not use other tools to answer this step. Your JSON answer is the `answer` "
            "argument of review_submit_answer: call it now; never write the answer as a message, and do not end your turn.",
        }  # fmt: skip

    def review_step_part(self, request_id: str, part: int) -> dict:
        """One further part of a long step that is still waiting (the same gate as the step itself: only a step of a review
        running now is ever read)."""
        self._sweep()
        if str(request_id) not in QUEUE.pending(self.root):
            raise Refused("no step with this request_id is waiting")
        parts = _parts(
            _step_text(QUEUE._read(self.root / "requests" / f"{request_id}.json"))
        )
        n = int(part)
        if not 1 <= n <= len(parts):
            raise Refused(f"this step has parts 1 to {len(parts)}")
        self._served.setdefault(str(request_id), set()).add(n)
        return {
            "request_id": str(request_id),
            "parts": len(parts),
            "part": n,
            "text": parts[n - 1],
        }

    def review_submit_answer(self, request_id: str, answer, model: str = "") -> dict:
        text = (
            answer
            if isinstance(answer, str)
            else json.dumps(answer, ensure_ascii=False)
        )
        self._sweep()
        if str(request_id) not in QUEUE.pending(
            self.root
        ):  # the exact id of a waiting step, nothing else (not another letter case)
            raise Refused(
                "no step with this request_id is waiting (it was answered, it timed out, or the id is wrong)"
            )
        # a long step is answered only after every part was handed over: a part nobody read is never "not stated"
        n = len(_parts(_step_text(QUEUE._read(self.root / "requests" / f"{request_id}.json"))))  # fmt: skip
        unread = (
            sorted(set(range(1, n + 1)) - self._served.get(str(request_id), set()))
            if n > 1
            else []
        )
        if unread:
            raise Refused(
                f"read every part of this step first with review_step_part: not read yet: {unread}"
            )
        self._served.pop(str(request_id), None)
        named = str(model or "").strip()
        if named:
            self._model = named
        if not QUEUE.submit_answer(self.root, request_id, text, named or self._model):
            raise Refused(
                "no step with this request_id is waiting (it was answered, it timed out, or the id is wrong)"
            )
        return {
            "taken": True,
            "waiting": len(QUEUE.pending(self.root)),
            "next": "call review_next_step again",
        }

    def review_status(self, run_id: str) -> dict:
        conn = self._db()
        try:
            job = conn.execute(
                "SELECT state, progress_label, document_id FROM jobs WHERE review_run_id = ? AND stage = 'aim_review'"
                " ORDER BY updated_at DESC LIMIT 1", (run_id,)).fetchone()  # fmt: skip
            run = None
            with contextlib.suppress(sqlite3.OperationalError):
                run = conn.execute(
                    "SELECT status, stop_reason, usd, seconds, calls_json, completeness_json FROM aim_runs WHERE run_id = ?",
                    (run_id,)).fetchone()  # fmt: skip
        finally:
            conn.close()
        if job is None and run is None:
            raise Refused("no general review with this run id")
        out = {"run_id": run_id, "job_state": job["state"] if job else None, "step_now": job["progress_label"] if job else None,
               "waiting_steps": len(QUEUE.pending(self.root, run_id))}  # fmt: skip
        if run is not None:
            calls = json.loads(run["calls_json"] or "[]")
            out |= {
                "status": run["status"], "stop_reason": run["stop_reason"] or None, "usd": run["usd"], "seconds": run["seconds"],
                "completeness": json.loads(run["completeness_json"] or "null"),
                "calls": len(calls), "engines": sorted({str(c.get("engine") or "claude api") for c in calls if c.get("model") != "code"}),
                "models": sorted({str(c.get("model")) for c in calls if c.get("model") and c.get("model") != "code"}),
                "open_in_app": f"/review?document={job['document_id']}" if job else None,
            }  # fmt: skip
        return out

    def review_documents(self, run_id: str = "") -> dict:
        conn = self._db()
        try:
            listed = self._listed(conn, run_id or None)
            out = []
            for run, ids in sorted(listed.items()):
                paper = self._active_runs(conn).get(
                    run
                )  # the paper is on the list only when the list holds it
                for doc in sorted(ids):
                    row = conn.execute(
                        "SELECT page_count FROM documents WHERE id = ?", (doc,)
                    ).fetchone()
                    kind = conn.execute(
                        "SELECT kind FROM document_kinds WHERE document_id = ?", (doc,)
                    ).fetchone()
                    out.append({"run_id": run, "document_id": doc, "is_the_paper": doc == paper,
                                "pages": row["page_count"] if row else None, "kind": kind["kind"] if kind else None})  # fmt: skip
        finally:
            conn.close()
        return {
            "documents": out,
            "note": "only documents on the list shown before the start of a review that is running now",
        }

    def document_read(
        self, document_id: str, first_page: int = 1, last_page: int | None = None
    ) -> dict:
        first = max(1, int(first_page or 1))
        last = min(int(last_page or first), first + MAX_PAGES_PER_READ - 1)
        conn = self._db()
        try:
            run = self._allowed_document(conn, document_id)
            rows = conn.execute(
                "SELECT page_no, text FROM pages WHERE document_id = ? AND page_no BETWEEN ? AND ? ORDER BY page_no",
                (document_id, first, last)).fetchall()  # fmt: skip
        finally:
            conn.close()
        return {"run_id": run, "document_id": document_id,
                "pages": [{"page": r["page_no"], "text": r["text"] or "", "read": bool((r["text"] or "").strip())} for r in rows],
                "note": "a page with read=false has no stored text: it was not read, which is not the contractor leaving it out"}  # fmt: skip

    def standards_search(self, words: str, run_id: str = "") -> dict:
        terms = [w for w in str(words or "").lower().split() if len(w) >= 3][:8]
        if not terms:
            raise Refused("give at least one word of three letters or more")
        conn = self._db()
        try:
            books = set()
            for run, ids in self._listed(conn, run_id or None).items():
                books |= ids - {self._active_runs(conn).get(run)}
            books = sorted(b for b in books if self._gate_ok(conn, b))
            if not books:
                return {
                    "requirements": [],
                    "note": "no rule book is on the list of a review that is running now",
                }
            marks = ",".join("?" * len(books))
            sql = (f"SELECT standard_document_id, clause, page, requirement_text FROM standard_requirements"
                   f" WHERE standard_document_id IN ({marks})" + "".join(" AND lower(requirement_text) LIKE ?" for _ in terms)
                   + f" LIMIT {MAX_SEARCH_ROWS}")  # fmt: skip
            rows = conn.execute(sql, [*books, *(f"%{t}%" for t in terms)]).fetchall()
        finally:
            conn.close()
        return {"requirements": [{"book_document_id": r["standard_document_id"], "clause": r["clause"], "page": r["page"],
                                  "text": r["requirement_text"]} for r in rows],
                "searched_books": len(books)}  # fmt: skip

    def _gate_ok(self, conn, document_id: str) -> bool:
        try:
            self._allowed_document(conn, document_id)
        except Refused:
            return False
        return True

    def verify_quote(self, document_id: str, page: int, quote: str) -> dict:
        conn = self._db()
        try:
            self._allowed_document(conn, document_id)
            row = conn.execute(
                "SELECT text FROM pages WHERE document_id = ? AND page_no = ?",
                (document_id, int(page)),
            ).fetchone()
        finally:
            conn.close()
        from app.aim_review import verify

        found = bool(row) and verify.quote_in(
            str(quote or ""), row["text"] or "", loose=False
        )
        return {"found": found, "checked_by": "code, word for word", "page": int(page),
                "note": None if found else "not found on that page: a finding resting on this quote cannot be a firm verdict"}  # fmt: skip

    def verify_numbers(
        self,
        paper_value: str,
        paper_unit: str,
        operator: str,
        rule_value: str,
        rule_unit: str,
    ) -> dict:
        sys.path.insert(0, str(REPO / "backend")) if str(
            REPO / "backend"
        ) not in sys.path else None
        from app.aim_review import verify

        out = verify.compare(
            str(paper_value),
            str(paper_unit or ""),
            str(operator),
            str(rule_value),
            str(rule_unit or ""),
        )
        return {"result": out.get("result"), "why": out.get("why"), "checked_by": "code",
                "note": "pass or fail only from this comparison; 'cannot' means it is a Question, never Pass or Fail"}  # fmt: skip


def _schema(props: dict, required: list[str]) -> dict:
    return {
        "type": "object",
        "properties": props,
        "required": required,
        "additionalProperties": False,
    }


STR, INT = {"type": "string"}, {"type": "integer"}
TOOLS = [
    ("review_next_step", "The oldest review step waiting for your answer: its instructions, material and question. Answer it with"
     " review_submit_answer, then ask again. Keep asking while a review is running: asking also tells the app you are connected.",
     _schema({"run_id": STR, "wait_seconds": INT}, [])),
    ("review_step_part", "One further part of a long review step (review_next_step says how many parts it has). Read every part"
     " before answering.", _schema({"request_id": STR, "part": INT}, ["request_id", "part"])),
    ("review_submit_answer", "Your answer to one review step: ONE JSON object exactly as that step's instructions ask. `model` is"
     " the exact name of the model you are (every answer records it and shows it to the person).",
     _schema({"request_id": STR, "answer": {}, "model": STR}, ["request_id", "answer", "model"])),
    ("review_status", "A general review's state, counts, engines and models used, time and cost (ids and counts only).",
     _schema({"run_id": STR}, ["run_id"])),
    ("review_documents", "The documents on the stored list of a review that is running now (ids, kind, pages).",
     _schema({"run_id": STR}, [])),
    ("document_read", "Read pages of a document on that list (at most 10 pages a call). The app's send gate decides first.",
     _schema({"document_id": STR, "first_page": INT, "last_page": INT}, ["document_id"])),
    ("standards_search", "Requirements of the rule books on that list that hold all the given words.",
     _schema({"words": STR, "run_id": STR}, ["words"])),
    ("verify_quote", "Code's word-for-word check that a quote is on a page of a document on that list.",
     _schema({"document_id": STR, "page": INT, "quote": STR}, ["document_id", "page", "quote"])),
    ("verify_numbers", "Code's comparison of the paper's value against a rule's limit with units: pass, fail or cannot."
     " Operators: <=, >=, <, >, ==.", _schema({"paper_value": STR, "paper_unit": STR, "operator": STR, "rule_value": STR,
                                               "rule_unit": STR}, ["paper_value", "operator", "rule_value"])),
]  # fmt: skip


def handle(server: Server, msg: dict) -> dict | None:
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        version = (msg.get("params") or {}).get("protocolVersion") or PROTOCOL
        return {"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": version, "capabilities": {"tools": {}},
                                                        "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION}}}  # fmt: skip
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "tools": [
                    {"name": n, "description": d, "inputSchema": s} for n, d, s in TOOLS
                ]
            },
        }
    if method == "tools/call":
        params = msg.get("params") or {}
        name, args = params.get("name"), params.get("arguments") or {}
        if name not in {n for n, _d, _s in TOOLS}:
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "error": {"code": -32602, "message": "no such tool"},
            }
        try:
            if name == "verify_numbers":
                args = {"paper_unit": "", "rule_unit": "", **args}
            result, is_error = getattr(server, name)(**args), False
        except Refused as exc:
            result, is_error = {"refused": str(exc)}, True
        except TypeError:
            result, is_error = {"refused": "wrong arguments for this tool"}, True
        except Exception as exc:  # noqa: BLE001 - the class only: an error never carries document text
            result, is_error = (
                {"refused": f"the tool failed ({type(exc).__name__})"},
                True,
            )
        images = result.pop("_images", []) if isinstance(result, dict) else []
        content = [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]
        content += [{"type": "image", "data": base64.b64encode(i).decode("ascii"), "mimeType": "image/png"} for i in images]
        return {"jsonrpc": "2.0", "id": mid, "result": {"content": content, "isError": is_error}}  # fmt: skip
    if mid is None:
        return (
            None  # a notification (e.g. notifications/initialized): nothing to answer
        )
    return {
        "jsonrpc": "2.0",
        "id": mid,
        "error": {"code": -32601, "message": "method not found"},
    }


def start_heartbeat(root: Path, worker: str = "") -> threading.Thread:
    """This process's heartbeat (`host_queue.touch_heartbeat`) while it runs: the connected app is working on a step it was handed
    only while it beats (the process ends with the app). Nothing but the moment is written."""

    def beat() -> None:
        while True:
            with contextlib.suppress(OSError):  # a beat not written: the app is then told "not connected", the safe side
                QUEUE.touch_heartbeat(root, worker)
            time.sleep(QUEUE.HEARTBEAT_SECONDS)

    t = threading.Thread(target=beat, name="mcp-heartbeat", daemon=True)
    t.start()
    return t


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    data_dir = Path(os.environ.get("RAG_DATA_DIR") or REPO / "backend" / "data")
    if "--data-dir" in args:
        data_dir = Path(args[args.index("--data-dir") + 1])
    server = Server(data_dir)
    with contextlib.suppress(ValueError, OSError):  # asked to stop: the `finally` below still gives its step back

        def stop(_signum, _frame) -> None:
            raise SystemExit(0)

        signal.signal(signal.SIGTERM, stop)
    QUEUE.sweep_workers(server.root)
    with contextlib.suppress(OSError):  # known as running before it is handed anything
        QUEUE.touch_heartbeat(server.root, server.worker)
    start_heartbeat(server.root, server.worker)
    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            out = handle(server, msg) if isinstance(msg, dict) else None
            if out is not None:
                sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
                sys.stdout.flush()
    finally:  # the app closed this session: a step it did not answer goes to another one at once
        QUEUE.end_worker(server.root, server.worker)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
