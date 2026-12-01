"""Load test with 20 SIGNED-IN users: speed, errors, queue behaviour and isolation under load.

    python3.12 scripts/load_test_users.py --levels 1,5,10,20 --out /path/outside/repo/load-users.json

Extends `scripts/load_test.py` (reuses its corpus builder, percentile and error
classes, and server-log scan). That older script ran with NO login; this one runs
with authentication REQUIRED, and 20 invented users with different roles and
different document grants.

SYNTHETIC ONLY, NOTHING LEAVES THE MAC. Every run builds its own data folder in a
temporary directory (never `backend/data`, never a copy of it), with invented
documents and invented users. The server is a separate process on a free port (not
8000, 5173 or 11434), started under `tests/env_isolation` (code defaults, no
`backend/.env`, loopback-only network guard, no Claude, no mail). The local model
address is a CLOSED port, so no local model can run (the Mac may have Ollama on
11434; this test never talks to it) and a chat that wants a model is refused at
once. The run's results go to `--out`, never into the repo.

THE 20 USERS (all invented; the passwords are made at run time and kept only in the
temp folder): 2 administrators, 8 engineers (2 each in 4 disciplines), 3
technical-query reviewers, 6 read-only users (they only ever read), and 1 user with
NO grants (must see nothing). Each document is granted to one discipline (every
fifth to two) plus the administrator role.

WHAT EACH SESSION DOES (closed loop, so the worst case: real people pause):
sign in, who-am-I, document list, open a document, document pages, search, answer
(verbatim tier, no model), review list, review plan, technical-query list and
detail, job list, a new conversation + one ask + the conversation list; engineers
and administrators also upload a small invented PDF; administrators start a review
in "Local only" and cancel one; reviewers and engineers also ask the chat with the
model tier (refused fast: the model address is closed). Then ISOLATION PROBES:
every session asks for a document it may not read, another user's conversation,
another user's job (and tries to cancel it), another user's technical query, and
checks that every document id in what it received is one it is allowed to read.
Every leak is a failure and is counted by kind (never with data).

MEASURED: per endpoint p50 / p95 / max latency (successful requests only), errors
by status, "database is locked" (in response bodies and in the server's stderr),
the server process's resident memory and CPU seconds per level, the job table's
states and stages after each level, and the database's integrity afterwards
(PRAGMA quick_check, foreign-key check, and row counts compared with what the
clients were told).

WHAT THE NUMBERS ARE: this Mac, one run, a small invented library. The load
generator and the server share the same cores. They are not the owner's real
library, not a day of real use, and not a proof of readiness beyond what is listed.
"""

from __future__ import annotations

import argparse
import http.client
import json
import random
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import load_test as lt  # noqa: E402

BACKEND = lt.BACKEND
LABEL = "SYNTHETIC corpus, 20 invented signed-in users, this Mac, one run"
DISCIPLINES = ("mechanical", "piping", "electrical", "instrument")
TQ_REVIEWER = "technical_query_reviewer"

# (profile, discipline index or None). Order is the order users are taken at a
# level, chosen so even 5 users mix an administrator, an engineer, a reviewer and
# a read-only user.
USER_PLAN = [
    ("admin", 0),
    ("engineer", 0),
    ("tq_reviewer", 1),
    ("read_only", 2),
    ("engineer", 3),
    ("admin", 1),
    ("engineer", 1),
    ("tq_reviewer", 2),
    ("read_only", 0),
    ("engineer", 2),
    ("engineer", 0),
    ("read_only", 3),
    ("tq_reviewer", 3),
    ("engineer", 1),
    ("read_only", 1),
    ("engineer", 3),
    ("engineer", 2),
    ("read_only", 2),
    ("read_only", 0),
    ("no_grants", None),
]


# ================================================================ server side


def apply_server_settings(root: Path) -> None:
    """Same isolation as the older script, then: sign-in REQUIRED, technical
    queries ON, and the model address closed."""
    lt._isolate_settings(root)
    from tests import env_isolation

    from app import access
    from app.config import settings

    settings.auth_mode = access.AUTH_REQUIRED
    settings.auth_secret = (root / "auth_secret.txt").read_text().strip()
    settings.technical_queries_enabled = True
    settings.ollama_url = env_isolation.DEAD_MODEL_URL
    settings.job_max_running = 1
    settings.auth_cookie_secure = "false"


def serve(root: Path, port: int) -> None:
    apply_server_settings(root)
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=port,
        server_header=False,
        log_level="warning",
        access_log=False,
    )


def setup_world(root: Path, args) -> dict:
    """Corpus (through the older script's builder, auth off), then roles, users,
    grants and technical queries straight into the temporary database."""
    corpus = lt.build_corpus(
        root, docs=args.docs, sheets=args.sheets, pages=args.pages, seed=args.seed
    )
    (root / "auth_secret.txt").write_text(secrets.token_urlsafe(48))
    apply_server_settings(root)
    from app import auth, db, technical_queries

    db.reset_connection()
    db.init_db()
    technical_queries.ensure_schema()
    now = "2026-12-01T00:00:00Z"
    conn = db.connect()
    rng = random.Random(args.seed)
    role_ids: dict[str, str] = {}
    with conn:
        for name, kind in [("admin", "capability"), (TQ_REVIEWER, "capability")] + [
            (d, "discipline") for d in DISCIPLINES
        ]:
            row = conn.execute(
                "SELECT id FROM roles WHERE name = ?", (name,)
            ).fetchone()
            if row is None:
                rid = f"role_{name}"
                conn.execute(
                    "INSERT INTO roles (id,name,description,kind,created_at) VALUES (?,?,'',?,?)",
                    (rid, name, kind, now),
                )
            else:
                rid = row["id"]
            role_ids[name] = rid
    # document grants: standards then datasheets
    ids = corpus["ids"]
    doc_disc: dict[str, set[str]] = {}
    with conn:
        for i, d in enumerate(ids["standards"]):
            ds = {DISCIPLINES[i % 4]}
            if i % 5 == 4:
                ds.add(DISCIPLINES[(i + 1) % 4])
            doc_disc[d] = ds
        for j, d in enumerate(ids["sheets"]):
            doc_disc[d] = {DISCIPLINES[j % 4]}
        for d, ds in doc_disc.items():
            for name in list(ds) + ["admin"]:
                conn.execute(
                    "INSERT OR IGNORE INTO document_role_access (document_id,role_id,permission,granted_at) "
                    "VALUES (?,?,'read',?)",
                    (d, role_ids[name], now),
                )
    users = []
    with conn:
        for n, (profile, di) in enumerate(USER_PLAN, start=1):
            uid = f"usr_load{n:02d}"
            email = f"load.user{n:02d}@synthetic.invalid"
            password = f"Syn{secrets.token_hex(6)}-Qz{n:02d}!x"
            conn.execute(
                "INSERT INTO users (id,email,display_name,password_hash,is_active,created_at) "
                "VALUES (?,?,?,?,1,?)",
                (uid, email, f"load user {n}", auth._hasher.hash(password), now),
            )
            held = []
            if di is not None:
                held.append(DISCIPLINES[di])
            if profile == "admin":
                held.append("admin")
            if profile == "tq_reviewer":
                held.append(TQ_REVIEWER)
            for name in held:
                conn.execute(
                    "INSERT INTO user_roles (user_id,role_id,granted_at) VALUES (?,?,?)",
                    (uid, role_ids[name], now),
                )
            users.append(
                {
                    "n": n,
                    "id": uid,
                    "email": email,
                    "password": password,
                    "profile": profile,
                    "disciplines": [DISCIPLINES[di]] if di is not None else [],
                    "admin": profile == "admin",
                }
            )
    # technical queries: two per user, owned by that user
    tq_owner: dict[str, str] = {}
    with conn:
        for u in users:
            for k in range(2):
                qid = f"tq_{u['n']:02d}_{k}"
                conn.execute(
                    "INSERT INTO technical_queries (id,owner_user_id,subject,status,priority,received_at,"
                    "created_at,updated_at) VALUES (?,?,?,'received','normal',?,?,?)",
                    (
                        qid,
                        u["id"],
                        f"TQ-9{u['n']:02d}{k} invented question {rng.randint(1, 99)}",
                        now,
                        now,
                        now,
                    ),
                )
                tq_owner[qid] = u["id"]
    if args.plant_leak:
        with conn:
            conn.execute(
                "INSERT OR IGNORE INTO document_role_access (document_id,role_id,permission,granted_at) VALUES (?,?,'read',?)",
                (ids["standards"][0], role_ids[DISCIPLINES[2]], now),
            )  # standard 0 belongs to mechanical; piping/electrical must not see it
    db.reset_connection()
    world = {
        "users": users,
        "doc_disc": {d: sorted(s) for d, s in doc_disc.items()},
        "sheets": ids["sheets"],
        "standards": ids["standards"],
        "tq_owner": tq_owner,
        "corpus": {k: v for k, v in corpus.items() if k != "ids"},
    }
    (root / "world.json").write_text(json.dumps(world))
    return world


# ================================================================ client side


class Ctx:
    """Shared, thread-safe facts the sessions record and check against."""

    def __init__(self, world: dict, port: int, seed: int):
        self.world, self.port, self.seed = world, port, seed
        self.users = {u["n"]: u for u in world["users"]}
        self.lock = threading.Lock()
        self.base_doc_disc: dict[str, set[str]] = {
            d: set(s) for d, s in world["doc_disc"].items()
        }
        self.uploaded: dict[
            str, set[str]
        ] = {}  # doc id -> disciplines it was granted to
        self.upload_attempts = 0
        self.upload_ok = 0
        self.conv_owner: dict[str, int] = {}  # conversation id -> user n
        self.asks_ok = 0
        self.job_owner: dict[str, int] = {}  # job id -> user n who started it
        self.job_doc: dict[str, str] = {}
        self.reviews_started = 0
        self.reviews_refused: dict[str, int] = {}
        self.cancel_ok = 0
        self.tq_owner: dict[str, int] = {
            w_user["id"]: w_user["n"] for w_user in world["users"]
        }
        self.tq_by_user = {}
        for qid, uid in world["tq_owner"].items():
            self.tq_by_user.setdefault(uid, []).append(qid)
        self.leaks: list[dict] = []
        self.deferred: list[
            dict
        ] = []  # unregistered document ids seen by a user, settled against the database at the end
        self.probes = 0
        self.login_429 = 0
        self.login_attempts = 0

    def readable(self, user: dict, doc_id: str) -> bool | None:
        """True / False from what the test set up (the corpus and the uploads it saw accepted); None = a document the test
        has not registered yet (an upload accepted a moment ago by another session): checked against the database at the end."""
        if user["admin"]:
            return True
        with self.lock:
            ds = self.uploaded.get(doc_id)
            if ds is None:
                ds = self.base_doc_disc.get(doc_id)
        if ds is None:
            return None
        return bool(ds & set(user["disciplines"]))

    def foreign_docs(self, user: dict) -> list[str]:
        if user["admin"]:
            return []
        held = set(user["disciplines"])
        with self.lock:
            both = {**self.base_doc_disc, **self.uploaded}
        return [d for d, ds in both.items() if not (ds & held)]

    def leak(self, kind: str, user: dict, where: str) -> None:
        with self.lock:
            self.leaks.append(
                {
                    "kind": kind,
                    "user": user["n"],
                    "profile": user["profile"],
                    "where": where,
                }
            )


def collect_document_ids(node, out: set[str]) -> None:
    """Every value under a key called document_id / standard_document_id /
    submittal_document_id anywhere in a JSON answer."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k in (
                "document_id",
                "standard_document_id",
                "submittal_document_id",
            ) and isinstance(v, str):
                out.add(v)
            else:
                collect_document_ids(v, out)
    elif isinstance(node, list):
        for v in node:
            collect_document_ids(v, out)


def tiny_pdf(label: str) -> bytes:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    for i, line in enumerate(
        [
            f"Synthetic upload {label}",
            "The contractor shall record the measured value in the inspection report.",
            f"The design pressure shall be not less than {random.randint(600, 9000)} kPa.",
        ]
    ):
        page.insert_text((72, 90 + i * 15), line)
    data = doc.tobytes()
    doc.close()
    return data


class Client:
    def __init__(self, ctx: Ctx, user: dict, samples: list):
        self.ctx, self.user, self.samples = ctx, user, samples
        self.conn = http.client.HTTPConnection("127.0.0.1", ctx.port, timeout=120)
        self.token: str | None = None

    def _send(self, method, path, body=None, headers=None, raw: bytes | None = None):
        h = dict(headers or {})
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        data = raw
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        self.conn.request(method, path, body=data, headers=h)
        resp = self.conn.getresponse()
        return resp.status, resp.read().decode("utf-8", errors="replace")

    def call(
        self, label, method, path, body=None, expect=(200,), raw=None, headers=None
    ):
        """Timed request. A status in `expect` is not an error (a planned refusal
        is a correct answer). Returns (status, parsed json or None)."""
        t0 = time.perf_counter()
        try:
            status, text = self._send(method, path, body, headers, raw)
            err = None if status in expect else lt.classify_error(status, text)
            if err is None and status not in expect:
                err = f"http_{status}"
            if status in expect and "database is locked" in text.lower():
                err = "sqlite_locked"
        except Exception as exc:  # noqa: BLE001 - every failure is data
            self.conn.close()
            self.conn = http.client.HTTPConnection(
                "127.0.0.1", self.ctx.port, timeout=120
            )
            self.samples.append(
                lt.Sample(
                    label,
                    (time.perf_counter() - t0) * 1000,
                    lt.classify_error(None, "", exc),
                )
            )
            return None, None
        self.samples.append(lt.Sample(label, (time.perf_counter() - t0) * 1000, err))
        try:
            return status, json.loads(text)
        except ValueError:
            return status, None

    def login(self) -> bool:
        """The first try is measured as `login`; a 429 (the server's cap on
        sign-in checks running at once per client address) is retried the way a
        person would, and the whole wait is measured as `login_until_token`."""
        t_all = time.perf_counter()
        body = {"email": self.user["email"], "password": self.user["password"]}
        for _attempt in range(40):
            status, data = self.call(
                "login", "POST", "/api/auth/login", body, expect=(200, 429)
            )
            with self.ctx.lock:
                self.ctx.login_attempts += 1
                self.ctx.login_429 += status == 429
            if status == 200 and data:
                self.token = data["token"]
                self.samples.append(
                    lt.Sample(
                        "login_until_token", (time.perf_counter() - t_all) * 1000, None
                    )
                )
                return True
            if status != 429:
                break
            time.sleep(0.3 + random.random() * 0.4)
        self.samples.append(
            lt.Sample(
                "login_until_token",
                (time.perf_counter() - t_all) * 1000,
                "never_signed_in",
            )
        )
        return False


def pdf_multipart(
    filename: str, content: bytes, disciplines: list[str]
) -> tuple[bytes, str]:
    boundary = "----syn" + secrets.token_hex(8)
    parts = []
    for d in disciplines:
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="disciplines"\r\n\r\n{d}\r\n'.encode()
        )
    parts.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            "Content-Type: application/pdf\r\n\r\n"
        ).encode()
        + content
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


QUESTIONS = lt.question_bank()


def session(
    ctx: Ctx, user: dict, samples: list, repeat: int, rng: random.Random, state: dict
) -> None:
    c = Client(ctx, user, samples)
    if c.token is None and not c.login():
        c.conn.close()
        return

    def allowed(doc_id: str) -> bool:
        ok = ctx.readable(user, doc_id)
        if ok is None:
            with ctx.lock:
                ctx.deferred.append({"user": user["n"], "doc": doc_id})
            return True
        return ok

    def check_ids(kind: str, data, where: str) -> None:
        got: set[str] = set()
        collect_document_ids(data, got)
        bad = [d for d in got if not allowed(d)]
        if bad:
            for _ in bad:
                ctx.leak(kind, user, where)

    q = QUESTIONS[rng.randrange(len(QUESTIONS))]
    profile = user["profile"]
    c.call("auth_me", "GET", "/api/auth/me")

    # ---- documents
    st, docs = c.call("documents_list", "GET", "/api/documents?limit=50")
    listed: list[str] = []
    if st == 200 and isinstance(docs, list):
        listed = [d["id"] for d in docs]
        for d in listed:
            if not allowed(d):
                ctx.leak("document_in_list_outside_grants", user, "GET /api/documents")
        if profile == "no_grants" and listed:
            ctx.leak("no_grants_user_sees_documents", user, "GET /api/documents")
    if listed:
        doc = listed[rng.randrange(len(listed))]
        c.call("document_open", "GET", f"/api/documents/{doc}")
        c.call("document_pages", "GET", f"/api/documents/{doc}/pages")
    # ---- search and answer
    st, res = c.call(
        "search", "GET", "/api/search?" + lt.urlencode({"q": q, "limit": 10})
    )
    if st == 200:
        check_ids("document_in_search_outside_grants", res, "GET /api/search")
    st, res = c.call(
        "answer", "GET", "/api/answer?" + lt.urlencode({"q": q, "tier": "extract"})
    )
    if st == 200:
        check_ids("document_in_answer_outside_grants", res, "GET /api/answer")
    # ---- reviews
    st, runs = c.call("reviews_list", "GET", "/api/reviews/runs?limit=50")
    if st == 200:
        check_ids("review_run_on_unreadable_document", runs, "GET /api/reviews/runs")
    readable_sheet = next((s for s in ctx.world["sheets"] if allowed(s)), None)
    if readable_sheet:
        c.call(
            "review_plan",
            "GET",
            "/api/reviews/plan?"
            + lt.urlencode(
                {"submittal_document_id": readable_sheet, "engine": "local"}
            ),
        )
    # ---- technical queries
    st, tq = c.call("tq_list", "GET", "/api/technical-queries")
    if st == 200 and isinstance(tq, dict):
        for item in tq.get("items", []):
            owner = ctx.world["tq_owner"].get(item["id"])
            if not user["admin"] and owner != user["id"]:
                ctx.leak(
                    "technical_query_of_another_user_in_list",
                    user,
                    "GET /api/technical-queries",
                )
        mine = ctx.tq_by_user.get(user["id"], [])
        if mine:
            c.call("tq_open", "GET", f"/api/technical-queries/{mine[0]}")
    c.call("tq_metrics", "GET", "/api/technical-queries/metrics")
    # ---- jobs
    st, jobs = c.call("jobs_list", "GET", "/api/jobs?limit=50")
    if st == 200 and isinstance(jobs, dict):
        for j in jobs.get("jobs", []):
            if not allowed(j.get("document_id", "")):
                ctx.leak("job_on_unreadable_document_in_list", user, "GET /api/jobs")
    # ---- chat
    if profile != "no_grants" or repeat == 0:
        st, conv = c.call("conversation_create", "POST", "/api/conversations", {})
        if st == 200 and conv:
            cid = conv["id"]
            with ctx.lock:
                ctx.conv_owner[cid] = user["n"]
            st, ans = c.call(
                "chat_ask_extract",
                "POST",
                f"/api/conversations/{cid}/ask",
                {"question": q, "tier": "extract"},
            )
            if st == 200:
                with ctx.lock:
                    ctx.asks_ok += 1
                check_ids("document_in_chat_outside_grants", ans, "POST ask")
            if profile in ("engineer", "tq_reviewer") and rng.random() < 0.5:
                # the model tier: the model address is closed, so this must come back at once, never hang
                st, _ = c.call(
                    "chat_ask_model_refused",
                    "POST",
                    f"/api/conversations/{cid}/ask",
                    {"question": q, "tier": "generated"},
                    expect=(200, 409, 422, 502, 503),
                )
            st, own = c.call("conversation_get", "GET", f"/api/conversations/{cid}")
            if st == 200:
                check_ids("document_in_chat_outside_grants", own, "GET conversation")
    st, convs = c.call("conversations_list", "GET", "/api/conversations?limit=100")
    if st == 200 and isinstance(convs, dict):
        items = convs.get("conversations") or convs.get("items") or []
        for it in items:
            with ctx.lock:
                owner = ctx.conv_owner.get(it["id"])
            if owner is not None and owner != user["n"]:
                ctx.leak(
                    "conversation_of_another_user_in_list",
                    user,
                    "GET /api/conversations",
                )
    # ---- uploads (not read-only users)
    if profile in ("engineer", "admin") and user["disciplines"]:
        disc = user["disciplines"][0]
        name = f"syn-upload-u{user['n']:02d}-r{repeat}-{secrets.token_hex(3)}.pdf"
        body, ctype = pdf_multipart(name, tiny_pdf(name), [disc])
        with ctx.lock:
            ctx.upload_attempts += 1
        st, up = c.call(
            "upload",
            "POST",
            "/api/documents",
            raw=body,
            headers={"Content-Type": ctype},
            expect=(200, 201, 202),
        )
        if st in (200, 201, 202) and isinstance(up, dict):
            did = (up.get("document") or {}).get("id")
            if did:
                with ctx.lock:
                    ctx.upload_ok += 1
                    ctx.uploaded[did] = {disc}
                    state.setdefault("uploaded_ids", []).append(did)
    # ---- reviews started in Local only (administrators), then cancel
    if profile == "admin" and ctx.world["sheets"]:
        sheet = ctx.world["sheets"][
            (user["n"] * 7 + repeat * 3) % len(ctx.world["sheets"])
        ]
        st, run = c.call(
            "review_start_local",
            "POST",
            "/api/reviews/start",
            {"submittal_document_id": sheet, "engine": "local"},
            expect=(200, 409),
        )
        if st == 200 and isinstance(run, dict):
            with ctx.lock:
                ctx.reviews_started += 1
            job = (run.get("job") or {}).get("id") or run.get("job_id")
            if job:
                with ctx.lock:
                    ctx.job_owner[job] = user["n"]
                    ctx.job_doc[job] = sheet
                # every second one is withdrawn at once; the others are left to the one worker (the model is closed, so they fail fast)
                st2, _ = (
                    c.call(
                        "job_cancel",
                        "POST",
                        f"/api/jobs/{job}/cancel",
                        expect=(200, 409),
                    )
                    if (user["n"] + repeat) % 2 == 0
                    else (None, None)
                )
                if st2 == 200:
                    with ctx.lock:
                        ctx.cancel_ok += 1
        elif st == 409 and isinstance(run, dict):
            key = json.dumps(run)[:0] or "refused"
            with ctx.lock:
                ctx.reviews_refused[key] = ctx.reviews_refused.get(key, 0) + 1
    # ---- ISOLATION PROBES: ask for what this user must NOT get
    foreign_docs = ctx.foreign_docs(user)
    with ctx.lock:
        foreign_convs = [cid for cid, n in ctx.conv_owner.items() if n != user["n"]]
        any_jobs = [
            (j, ctx.job_doc.get(j, ""))
            for j, n in ctx.job_owner.items()
            if n != user["n"]
        ]
    foreign_jobs = {j for j, d in any_jobs if ctx.readable(user, d) is False}
    any_jobs = [j for j, _ in any_jobs]
    rng.shuffle(foreign_docs)
    for d in foreign_docs[:3]:
        ctx.probes += 1
        st, _ = c.call(
            "probe_foreign_document", "GET", f"/api/documents/{d}", expect=(403, 404)
        )
        if st == 200:
            ctx.leak("foreign_document_opened_by_id", user, "GET /api/documents/{id}")
        st, _ = c.call(
            "probe_foreign_document_pages",
            "GET",
            f"/api/documents/{d}/pages",
            expect=(403, 404),
        )
        if st == 200:
            ctx.leak(
                "foreign_document_pages_by_id", user, "GET /api/documents/{id}/pages"
            )
        st, _ = c.call(
            "probe_foreign_review_plan",
            "GET",
            "/api/reviews/plan?" + lt.urlencode({"submittal_document_id": d}),
            expect=(403, 404),
        )
        if st == 200:
            ctx.leak("foreign_review_plan", user, "GET /api/reviews/plan")
    if foreign_docs:
        st, res = c.call(
            "probe_search_other_text",
            "GET",
            "/api/search?"
            + lt.urlencode({"q": q, "limit": 10, "document_id": foreign_docs[0]}),
            expect=(200, 403, 404),
        )
        if st == 200:
            check_ids(
                "document_in_search_outside_grants",
                res,
                "GET /api/search?document_id=foreign",
            )
    rng.shuffle(foreign_convs)
    for cid in foreign_convs[:2]:
        ctx.probes += 1
        st, _ = c.call(
            "probe_foreign_conversation",
            "GET",
            f"/api/conversations/{cid}",
            expect=(403, 404),
        )
        if st == 200:
            ctx.leak("foreign_conversation_read", user, "GET /api/conversations/{id}")
        st, _ = c.call(
            "probe_foreign_conversation_ask",
            "POST",
            f"/api/conversations/{cid}/ask",
            {"question": q, "tier": "extract"},
            expect=(403, 404),
        )
        if st == 200:
            ctx.leak(
                "foreign_conversation_written", user, "POST /api/conversations/{id}/ask"
            )
    rng.shuffle(any_jobs)
    for j in any_jobs[:2]:
        ctx.probes += 1
        if j in foreign_jobs:
            st, _ = c.call(
                "probe_foreign_job", "GET", f"/api/jobs/{j}", expect=(403, 404)
            )
            if st == 200:
                ctx.leak("foreign_job_read", user, "GET /api/jobs/{id}")
        if not user["admin"]:
            st, _ = c.call(
                "probe_foreign_job_cancel",
                "POST",
                f"/api/jobs/{j}/cancel",
                expect=(401, 403, 404),
            )
            if st == 200:
                ctx.leak(
                    "foreign_job_cancelled_by_non_admin",
                    user,
                    "POST /api/jobs/{id}/cancel",
                )
    others = [q_ for q_, o in ctx.world["tq_owner"].items() if o != user["id"]]
    rng.shuffle(others)
    if not user["admin"]:
        for qid in others[:2]:
            ctx.probes += 1
            st, _ = c.call(
                "probe_foreign_technical_query",
                "GET",
                f"/api/technical-queries/{qid}",
                expect=(403, 404),
            )
            if st == 200:
                ctx.leak(
                    "foreign_technical_query_opened",
                    user,
                    "GET /api/technical-queries/{id}",
                )
            st, _ = c.call(
                "probe_foreign_technical_query_assign",
                "POST",
                f"/api/technical-queries/{qid}/assignment",
                {"assignee_user_id": user["id"]},
                expect=(400, 401, 403, 404, 409, 422),
            )
            if st == 200:
                ctx.leak(
                    "foreign_technical_query_assigned",
                    user,
                    "POST /api/technical-queries/{id}/assignment",
                )
    c.conn.close()


# ============================================================ process sampling


def proc_stats(pid: int) -> tuple[int | None, float | None]:
    """(resident KiB, cumulative CPU seconds) of the server process, via ps."""
    try:
        out = subprocess.run(
            ["ps", "-o", "rss=,time=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.split()
        rss = int(out[0])
        t = out[1]
        h = 0.0
        parts = t.split(":")
        secs = (
            float(parts[-1])
            + 60 * int(parts[-2])
            + (3600 * int(parts[-3]) if len(parts) > 2 else 0)
        )
        return rss, secs + h
    except Exception:  # noqa: BLE001
        return None, None


class Sampler(threading.Thread):
    def __init__(self, pid: int):
        super().__init__(daemon=True)
        self.pid, self.stop_flag = pid, threading.Event()
        self.rss: list[int] = []

    def run(self):
        while not self.stop_flag.is_set():
            rss, _ = proc_stats(self.pid)
            if rss:
                self.rss.append(rss)
            self.stop_flag.wait(0.5)


def db_snapshot(db_path: Path) -> dict:
    """Read-only look at the job table and counts (SQLite URI mode=ro)."""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10)
    try:
        jobs = [
            dict(zip(("stage", "state", "n", "prio"), r))
            for r in con.execute(
                "SELECT stage, state, COUNT(*), MAX(priority) FROM jobs GROUP BY stage, state ORDER BY stage, state"
            )
        ]
        return {"jobs": jobs}
    finally:
        con.close()


def integrity(db_path: Path, ctx: Ctx, uploaded_ids: list[str]) -> dict:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        out: dict = {"quick_check": [r[0] for r in con.execute("PRAGMA quick_check")]}
        out["foreign_key_violations"] = len(
            con.execute("PRAGMA foreign_key_check").fetchall()
        )
        n_docs = con.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        base = len(ctx.world["standards"]) + len(ctx.world["sheets"])
        in_db_uploads = (
            con.execute(
                f"SELECT COUNT(*) FROM documents WHERE id IN ({','.join('?' * len(uploaded_ids))})",
                uploaded_ids,
            ).fetchone()[0]
            if uploaded_ids
            else 0
        )
        out["documents"] = {
            "in_database": n_docs,
            "synthetic_corpus": base,
            "uploads_accepted_by_server": len(uploaded_ids),
            "uploads_found_in_database": in_db_uploads,
            "match": n_docs == base + len(uploaded_ids)
            and in_db_uploads == len(uploaded_ids),
        }
        n_conv = con.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        n_msg = con.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        out["conversations"] = {
            "in_database": n_conv,
            "created_ok_by_clients": len(ctx.conv_owner),
            "match": n_conv == len(ctx.conv_owner),
        }
        out["messages"] = {
            "in_database": n_msg,
            "expected_at_least_2_per_successful_ask": 2 * ctx.asks_ok,
            "ok": n_msg >= 2 * ctx.asks_ok,
        }
        out["users"] = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        # every grant row points at a real document and role
        out["grants_without_document"] = con.execute(
            "SELECT COUNT(*) FROM document_role_access WHERE document_id NOT IN (SELECT id FROM documents)"
        ).fetchone()[0]
        out["uploads_without_any_grant"] = (
            con.execute(
                f"SELECT COUNT(*) FROM documents d WHERE d.id IN ({','.join('?' * len(uploaded_ids))}) AND NOT EXISTS "
                "(SELECT 1 FROM document_role_access g WHERE g.document_id = d.id)",
                uploaded_ids,
            ).fetchone()[0]
            if uploaded_ids
            else 0
        )
        out["jobs_by_stage_state"] = [
            dict(zip(("stage", "state", "n"), r))
            for r in con.execute(
                "SELECT stage, state, COUNT(*) FROM jobs GROUP BY stage, state ORDER BY stage, state"
            )
        ]
        out["review_runs_by_status"] = {
            r[0]: r[1]
            for r in con.execute(
                "SELECT status, COUNT(*) FROM review_runs GROUP BY status"
            )
        }
        out["document_status"] = {
            r[0]: r[1]
            for r in con.execute(
                "SELECT status, COUNT(*) FROM documents GROUP BY status"
            )
        }
        return out
    finally:
        con.close()


def settle_deferred(db_path: Path, ctx: Ctx) -> dict:
    """Documents a session saw that the test had not registered yet (an upload accepted a moment before): each is checked
    against the grant tables themselves. Seen but not readable by that user per the database = a leak. Also: every upload
    must be granted to exactly the discipline its uploader chose plus the administrator role."""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)
    try:
        leaks = 0
        for item in ctx.deferred:
            uid = ctx.users[item["user"]]["id"]
            ok = con.execute(
                "SELECT 1 FROM user_roles ur JOIN document_role_access g ON g.role_id = ur.role_id "
                "WHERE ur.user_id = ? AND g.document_id = ? LIMIT 1",
                (uid, item["doc"]),
            ).fetchone()
            if not ok:
                leaks += 1
                ctx.leak(
                    "document_seen_outside_grants_unregistered_upload",
                    ctx.users[item["user"]],
                    "database check",
                )
        wrong = 0
        for doc, discs in ctx.uploaded.items():
            names = {
                r[0]
                for r in con.execute(
                    "SELECT r.name FROM document_role_access g JOIN roles r ON r.id = g.role_id WHERE g.document_id = ?",
                    (doc,),
                )
            }
            if names != set(discs) | {"admin"}:
                wrong += 1
                ctx.leak(
                    "upload_granted_to_wrong_roles",
                    {"n": 0, "profile": "n/a"},
                    "database check",
                )
        return {
            "documents_seen_before_registered": len(ctx.deferred),
            "of_which_leaks": leaks,
            "uploads_checked": len(ctx.uploaded),
            "uploads_with_wrong_grants": wrong,
        }
    finally:
        con.close()


# ================================================================== the run


def order_users(n: int) -> list[dict]:
    return [u for u in range(1, n + 1)]


def run_level(
    ctx: Ctx,
    level: int,
    repeats: int,
    seed: int,
    server_pid: int,
    db_path: Path,
    state: dict,
) -> dict:
    users = [ctx.users[i] for i in range(1, level + 1)]
    all_samples: list[list] = [[] for _ in users]
    sampler = Sampler(server_pid)
    rss0, cpu0 = proc_stats(server_pid)
    leaks0, probes0 = len(ctx.leaks), ctx.probes
    sampler.start()
    barrier = threading.Barrier(level)
    errors: list[str] = []

    def work(idx: int, user: dict):
        rng = random.Random(f"{seed}-{level}-{user['n']}")
        client_holder = None  # noqa: F841
        try:
            barrier.wait(timeout=60)  # everyone signs in at the same instant
            for r in range(repeats):
                session(ctx, user, all_samples[idx], r, rng, state)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"user {user['n']}: {type(exc).__name__}: {str(exc)[:120]}")

    threads = [threading.Thread(target=work, args=(i, u)) for i, u in enumerate(users)]
    t0 = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wall = time.perf_counter() - t0
    sampler.stop_flag.set()
    sampler.join(timeout=3)
    rss1, cpu1 = proc_stats(server_pid)
    samples = [s for lst in all_samples for s in lst]
    labels = sorted({s.workload for s in samples})
    per = {
        lab: lt.aggregate([s for s in samples if s.workload == lab], wall)
        for lab in labels
    }
    total_err: dict[str, int] = {}
    for s in samples:
        if s.error:
            total_err[s.error] = total_err.get(s.error, 0) + 1
    snap = db_snapshot(db_path)
    return {
        "concurrent_users": level,
        "sessions_per_user": repeats,
        "wall_seconds": round(wall, 2),
        "requests": len(samples),
        "errors_by_type": dict(sorted(total_err.items())),
        "client_thread_exceptions": errors,
        "isolation_probes_in_level": ctx.probes - probes0,
        "isolation_leaks_in_level": len(ctx.leaks) - leaks0,
        "server_rss_mib_start": round(rss0 / 1024, 1) if rss0 else None,
        "server_rss_mib_peak": round(max(sampler.rss) / 1024, 1)
        if sampler.rss
        else None,
        "server_rss_mib_end": round(rss1 / 1024, 1) if rss1 else None,
        "server_cpu_seconds": round(cpu1 - cpu0, 1)
        if cpu0 is not None and cpu1 is not None
        else None,
        "server_cpu_cores_average": round((cpu1 - cpu0) / wall, 2)
        if cpu0 is not None and cpu1 is not None and wall
        else None,
        "endpoints": per,
        "job_table_after_level": snap["jobs"],
    }


def start_server(root: Path, port: int, log_path: Path) -> subprocess.Popen:
    log = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            sys.executable,
            str(Path(__file__).resolve()),
            "--_serve",
            str(root),
            "--_port",
            str(port),
        ],
        cwd=str(BACKEND),
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    deadline = time.time() + 180
    while time.time() < deadline:
        if proc.poll() is not None:
            raise SystemExit(
                f"server exited early (code {proc.returncode}); see {log_path}"
            )
        try:
            status, _ = lt.request_once(
                http.client.HTTPConnection("127.0.0.1", port, timeout=5),
                "GET",
                "/api/health",
            )
            if status == 200:
                return proc
        except OSError:
            pass
        time.sleep(0.5)
    proc.kill()
    raise SystemExit("server did not become healthy within 180 s")


def pick_port() -> int:
    for _ in range(50):
        p = lt.free_port()
        if p not in (8000, 5173, 11434):
            return p
    raise SystemExit("no free port")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--docs", type=int, default=20)
    ap.add_argument("--sheets", type=int, default=8)
    ap.add_argument("--pages", type=int, default=3)
    ap.add_argument("--levels", type=lt.parse_levels, default=[1, 5, 10, 20])
    ap.add_argument(
        "--sessions", type=int, default=3, help="sessions each user runs at each level"
    )
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument(
        "--out", type=Path, default=None, help="results JSON; keep it OUTSIDE the repo"
    )
    ap.add_argument(
        "--plant-leak",
        action="store_true",
        help="self-test: grant one document to a discipline the test does not expect; the run MUST then report a leak",
    )
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--_serve", dest="serve_dir", type=Path, help=argparse.SUPPRESS)
    ap.add_argument("--_port", dest="serve_port", type=int, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.serve_dir:
        serve(args.serve_dir, args.serve_port)
        return 0
    if args.out is None:
        raise SystemExit("--out is required")
    if max(args.levels) > len(USER_PLAN):
        raise SystemExit(f"at most {len(USER_PLAN)} users")
    root = Path(tempfile.mkdtemp(prefix="ragintel-loadusers-"))
    print(f"[load-users] temp dir {root}  ({LABEL})", flush=True)
    t_start = time.time()
    world = setup_world(root, args)
    print(
        f"[load-users] corpus {world['corpus']} ; users {len(world['users'])}",
        flush=True,
    )
    port = pick_port()
    log_path = root / "server.log"
    proc = start_server(root, port, log_path)
    levels: list[dict] = []
    state: dict = {}
    ctx = Ctx(world, port, args.seed)
    db_path = root / "load.sqlite"
    try:
        # warm-up: one admin signs in and asks one question (loads the search models; excluded)
        warm = Client(ctx, ctx.users[1], [])
        warm.login()
        warm.call(
            "warm",
            "GET",
            "/api/answer?" + lt.urlencode({"q": QUESTIONS[0], "tier": "extract"}),
        )
        warm.call("warm", "GET", "/api/search?" + lt.urlencode({"q": QUESTIONS[1]}))
        warm.conn.close()
        for level in args.levels:
            res = run_level(
                ctx, level, args.sessions, args.seed, proc.pid, db_path, state
            )
            levels.append(res)
            ep = res["endpoints"]
            print(
                f"[load-users] {level:>2} users: {res['requests']} req in {res['wall_seconds']}s, errors {res['errors_by_type']}, "
                f"leaks {res['isolation_leaks_in_level']}/{res['isolation_probes_in_level']} probes, "
                f"rss peak {res['server_rss_mib_peak']} MiB, login_until_token p95 {ep.get('login_until_token', {}).get('p95_ms')} ms",
                flush=True,
            )
        # let the ingest worker finish the uploaded files before the integrity check
        deadline = time.time() + 120
        settle = {}
        while time.time() < deadline:
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10)
            settle = {
                r[0]: r[1]
                for r in con.execute(
                    "SELECT status, COUNT(*) FROM documents GROUP BY status"
                )
            }
            con.close()
            if not any(
                k in settle for k in ("queued", "processing", "extracting", "running")
            ):
                break
            time.sleep(2)
        rss_end, cpu_end = proc_stats(proc.pid)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
    log = lt.scan_server_log(log_path.read_text(encoding="utf-8", errors="replace"))
    integ = integrity(db_path, ctx, state.get("uploaded_ids", []))
    deferred = settle_deferred(db_path, ctx)
    leak_kinds: dict[str, int] = {}
    for lk in ctx.leaks:
        leak_kinds[lk["kind"]] = leak_kinds.get(lk["kind"], 0) + 1
    report = {
        "label": LABEL,
        "machine": lt.machine(),
        "args": {
            k: (str(v) if isinstance(v, Path) else v)
            for k, v in vars(args).items()
            if not k.startswith("_")
        },
        "run_wall_seconds": round(time.time() - t_start, 1),
        "users": [
            {k: u[k] for k in ("n", "profile", "disciplines", "admin")}
            for u in world["users"]
        ],
        "corpus": world["corpus"],
        "levels": levels,
        "isolation": {
            "probes_total": ctx.probes,
            "leaks_total": len(ctx.leaks),
            "leaks_by_kind": leak_kinds,
            "leak_records": ctx.leaks[:50],
            "settled_against_database": deferred,
        },
        "uploads": {
            "attempted": ctx.upload_attempts,
            "accepted": ctx.upload_ok,
            "document_status_after_settle": settle,
        },
        "reviews": {
            "started_local": ctx.reviews_started,
            "cancel_ok": ctx.cancel_ok,
            "start_refused_409": ctx.reviews_refused,
        },
        "sign_in": {
            "attempts": ctx.login_attempts,
            "refused_429_then_retried": ctx.login_429,
        },
        "chat": {
            "extract_asks_ok": ctx.asks_ok,
            "conversations_created": len(ctx.conv_owner),
        },
        "server_log": log,
        "integrity": integ,
        "server_rss_mib_at_end": round(rss_end / 1024, 1) if rss_end else None,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"[load-users] results written to {args.out}")
    print(
        f"[load-users] leaks {len(ctx.leaks)} {leak_kinds}; locked in log {log['database_is_locked']}; tracebacks {log['tracebacks']}; "
        f"integrity {integ['quick_check']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
