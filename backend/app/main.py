import json
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from . import agent_review_open_points as agent_open_points_mod
from . import ai_words, background_watch, request_times
from .brand import APP_NAME
from . import aim_review_dashboard as aim_review_dashboard_mod
from . import aim_review_store as aim_review_store_mod
from . import readable_refs as readable_refs_mod
from . import sealed_access as sealed_access_mod, source_page
from . import document_copies
from . import document_names as document_names_mod
from . import review_model_setting as review_model_setting_mod
from . import chat as chat_mod
from . import chat_analyst
from . import aim_review_runs as aim_review_runs_mod
from . import citations_ahead as citations_ahead_mod
from . import document_names
from . import classification as classification_mod
from . import absence as absence_mod
from . import ai_engineering_check as ai_engineering_check_mod
from . import ai_check_drafts as ai_check_drafts_mod
from . import ai_numbers as ai_numbers_mod
from . import evidence_boxes as evidence_boxes_mod
from . import scan_quality
from . import applicability as applicability_mod, cited_edition as cited_edition_mod
from . import comparison as comparison_mod
from . import clause_coverage as clause_coverage_mod
from . import kind_words as kind_words_mod
from . import crs_export as crs_export_mod
from . import crs_ai_cell as crs_ai_cell_mod
from . import review_point_decisions as review_point_decisions_mod
from . import review_code_proposal as review_code_proposal_mod
from . import crs_issue as crs_issue_mod
from . import paper_issuer as paper_issuer_mod
from . import crs_carry as crs_carry_mod
from . import crs_mapping as crs_mapping_mod
from . import crs_numbers as crs_numbers_mod
from . import crs_wording as crs_wording_mod
from . import export_status as export_status_mod
from . import review_trace as review_trace_mod
from . import engineer_feedback as engineer_feedback_mod
from . import datasheets as datasheets_mod
from . import disciplines as disciplines_mod
from . import ingest as ingest_mod, dashboard_pool
from . import helper_process as helper_process_mod
from . import gmail_sync as gmail_sync_mod
from . import job_queue as job_queue_mod
from . import review_jobs as review_jobs_mod, run_record as run_record_mod
from . import orphan_guard
from . import page_ledger as page_ledger_mod
from . import fts_index as keyword_mod
from . import metrics as metrics_mod
from . import answer as answer_mod
from . import search as search_mod
from . import pageimage as pageimage_mod
from . import watcher as watcher_mod
from . import fact_api as fact_api_mod
from . import watch_api as watch_api_mod
from . import sheet_page as sheet_page_mod
from . import warmup as warmup_mod
from .api_utils import (
    _actor_from_scope,
    _require_identity_to_write,
    _deliverable_visible,
    _require_named_reviewer,
    DEFAULT_LIMIT,
    MAX_LIMIT,
    reject_unknown_params,
    require_document,
)
from . import access
from . import admin as admin_mod
from . import playbooks as playbooks_mod, procedure_playbook_rows as ppr_mod
from . import requirement_split as requirement_split_mod
from . import auth as auth_mod, auth_session as auth_session_mod
from . import errors
from . import analysis as analysis_mod
from . import market as market_mod
from . import market_phrase as market_phrase_mod
from . import market_providers as market_providers_mod
from . import market_transport as market_transport_mod
from . import progress as progress_mod
from . import reports as reports_mod
from . import review as review_mod
from . import finding_query, paging as paging_mod
from . import deliverables as deliverables_mod
from . import structured_search as structured_search_mod
from . import risks as risks_mod
from . import standards as standards_mod
from . import crs_copy_words
from . import stored_paths as stored_paths_mod
from . import submittal_review as submittal_review_mod
from . import vector_store as vector_store_mod
from . import schemas
from .config import config_version, settings
from .db import connect, init_db


def _log_match_tier() -> None:
    """Say at boot whether the model tier of the matcher is running.

    `uvicorn.error` is the logger that prints "Application startup complete",
    so this lands in the stream the operator is already watching - the same
    reasoning as `auth.install`'s AUTH_MODE line.
    """
    import logging

    log = logging.getLogger("uvicorn.error")
    if settings.match_enabled:
        log.warning(
            "MATCH_ENABLED=true - the model tier of the requirement matcher is "
            "ON. It only PROPOSES: a pairing is used only when it passes the "
            "match refusal rules (it failed its hard gate without them on "
            "2026-09-19: six of seven pairings were false friends). Every "
            "pairing it makes is labelled match_method=model.")
    else:
        log.info(
            "MATCH_ENABLED=false - requirement matching is deterministic "
            "containment only; the model tier is OFF (it is on by default since "
            "2026-10-11, proposals only). Findings say so in their rationale.")


def _log_hooks_path() -> None:
    """Warn at boot when the git hooks are off (app.hooks_check). A log line,
    never a crash: a failing check must not stop the server."""
    import logging

    from . import hooks_check

    try:
        message = hooks_check.hooks_path_warning()
    except Exception as exc:  # noqa: BLE001 - boot must not depend on git
        errors.fell_back("main: git hooks check failed; no warning", exc, None)
        return
    if message:
        logging.getLogger("uvicorn.error").warning(message)


def _init_db() -> None:
    """The schema, then the stored file paths made relative to `data_dir`, once
    (order 121 C), before anything reads them."""
    init_db()
    stored_paths_mod.migrate()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_dirs()
    _init_db()
    # The ONLY wiring authentication needs. It hands access.py an identity
    # resolver and refuses to start on a weak secret when auth is required -
    # at startup rather than at first login, because a system that boots and
    # then rejects everyone looks like a broken deployment.
    auth_mod.install()
    keyword_mod.ensure_schema()
    # A keyword index written by older indexing code (trailing full stops
    # glued onto tokens - "MR0175." unsearchable) is rebuilt from `chunks`
    # here, once, before the worker starts. FTS only: nothing is re-chunked or
    # re-embedded. See fts_index.INDEX_VERSION.
    _fts = keyword_mod.migrate_index()
    if _fts["rebuilt"] and _fts["documents"]:
        import logging as _logging

        _logging.getLogger("uvicorn.error").warning(
            "keyword index rebuilt to version %s (was %s): %d documents, "
            "%d chunks, %.1f s", _fts["version"], _fts["from_version"],
            _fts["documents"], _fts["chunks"], _fts["seconds"])
    keyword_mod.recount_documents()  # the passages per paper, written down once before the pages and the worker ask
    for _module in (review_mod, deliverables_mod, risks_mod, submittal_review_mod):
        _module.ensure_schema()
    if technical_queries_mod.enabled():  # the way-back switch (default off): no tables, no poller, no routes
        technical_queries_mod.ensure_schema()
    aim_review_store_mod.ensure_schema()  # order 14: the general review's tables (additive only)
    review_model_setting_mod.ensure_schema()  # the Review model setting and its history (additive only)
    crs_issue_mod.ensure_indexes()  # order 109: an index for the review runs list
    # THE DISCIPLINE OVERLAY. `discipline_canonical` is derived from the raw
    # value at every write, so this backfill exists only for rows written
    # before the column did. It is idempotent - it recomputes from `discipline`
    # rather than from the previous canonical - and it never touches the raw
    # column, which is the document's own evidence.
    try:
        disciplines_mod.backfill()
    except Exception:  # noqa: BLE001 - an overlay that fails must not stop boot
        # Imported here, the way `_log_match_tier` above does it: this module
        # has no module-level `logging`, and the CI gate (F821) is what caught
        # the version of this line that assumed otherwise.
        import logging as _logging

        _logging.getLogger("uvicorn.error").exception(
            "discipline canonicalisation backfill failed")
    # A STRUCTURAL MIGRATION, ONCE, AT A MOMENT SOMEBODY CHOSE. It rebuilds
    # submittal_facts so `review_run_id` is nullable and facts are per
    # document. It used to sit inside `ensure_schema`, which every read path
    # calls - so a DROP/CREATE could fire mid-request, from any thread, and the
    # table's shape became a function of execution history. That produced
    # intermittent failures in unrelated tests, including the concurrency test,
    # because DDL on one SQLite connection blocks readers on the others.
    submittal_review_mod.migrate_facts_to_per_document()
    # Same reasoning, same place: a conditional rebuild belongs at startup and
    # never in a function every read path calls.
    submittal_review_mod.migrate_pair_rejections_to_stable_keys()
    # SAY WHICH MATCHER IS RUNNING, at boot, where the operator is already
    # looking. The tier being off changes what a review can find, and an
    # operator who does not know it is off reads "no pairing" as "the machine
    # looked and found nothing".
    _log_match_tier()
    # SAY WHEN THE GIT HOOKS ARE OFF (secret scan, live-checkout guard).
    _log_hooks_path()
    # A REVIEW RUN LEFT `running` BY A DEAD PROCESS IS FAILED, NOT BUSY. Same
    # reasoning as the extraction sweep below, and the same moment: this
    # process has just begun, so a run still marked running belongs to one
    # that is gone. Left alone it locks its submittal out of `POST
    # /api/reviews/run` forever, because that route refuses to start a second
    # run while one is going.
    try:
        submittal_review_mod.fail_orphaned_review_runs()
    except Exception as exc:  # noqa: BLE001 - a sweep that fails must not stop boot
        import logging as _logging
        _logging.getLogger("uvicorn.error").warning("the sweep for review runs left running by a dead process failed (%s); "
                          "such a run may still look busy", type(exc).__name__)
    # Put back any extraction that was `running` when a previous process died.
    # `next_extraction_job` only ever claims `queued` (or a `retrying` job
    # whose backoff is due, #177), so without this an
    # orphaned job is never picked up by anything - the standard is never
    # extracted and the status keeps reporting work in progress that no process
    # is doing. Before the worker starts, so a recovered job is in the queue by
    # the time the worker first looks at it.
    try:
        standards_mod.recover_stale_extraction_jobs()
        review_jobs_mod.recover_stale(at_startup=True)
    except Exception as exc:  # noqa: BLE001 - a sweep that fails must not stop boot
        import logging as _logging
        _logging.getLogger("uvicorn.error").warning("the recovery of stale extraction and review jobs failed (%s); "
                          "such a job may stay queued", type(exc).__name__)
    # Resumable uploads (owner order of 2 Dec 2026): parts untouched for a day are removed, and an upload a
    # stopped app was finishing can be finished again. Temporary parts only, never a stored document.
    try:
        from . import upload_sessions as _upload_sessions

        _upload_sessions.sweep(at_startup=True)
    except Exception as exc:  # noqa: BLE001 - a sweep that fails must not stop boot
        import logging as _logging
        _logging.getLogger("uvicorn.error").warning("the sweep of unfinished uploads failed (%s)", type(exc).__name__)
    # THE DENSE-SEARCH INDEX: say which backend is active (sqlite-vec, or the
    # exact numpy fallback and why), and backfill/sync the vec0 index from
    # chunk_vectors before the first question pays for it. Never raises. On a line of its own: the app opens first (24 Dec 2026).
    # LIBRARY HEALTH: a READY document whose vectors dense search cannot use is queued for the worker's own embed step (one job per
    # document, idempotent, counts logged; the worker runs them one at a time in idle time). Never raises.
    from . import library_health as _library_health

    if settings.startup_warmup:
        vector_store_mod.startup_in_background(then=_library_health.queue_at_startup)
    else:  # no background jobs (the test suite)
        vector_store_mod.startup()
        _library_health.queue_at_startup()
    # Correspondence items read by an older recogniser: their reply state read again once, on a background line (state only, never
    # the work queue). Off with the background jobs (the test suite pins `startup_warmup` off).
    if settings.startup_warmup:
        from . import correspondence_store as _correspondence_store

        _correspondence_store.refresh_states_in_background()
    # Drain the upload queue. Without this a document sits at 'queued'
    # forever while the API reports a job id that means nothing.
    helper_process_mod.open_all()
    ingest_mod.start_worker()
    # Automatic risk detection, off the request path (#478). No-op in tests.
    risks_mod.start_background_detection()
    # The watched folder is OFF unless WATCH_FOLDER is set in backend/.env.
    # start_watcher() returns a reason string rather than raising when it does
    # not start, so a machine with no drop folder boots exactly as before.
    watcher_mod.start_watcher()
    # WARM THE FIRST QUESTION'S COSTS IN THE BACKGROUND: the embedder and
    # reranker sessions and the acronym maps. This used to be
    # `acronyms_mod.harvest()` inline, which raised TypeError (the scope
    # argument is required) inside `except Exception: pass`, so nothing was
    # ever warmed and nothing said so. `warmup` runs in a daemon thread, never
    # blocks this start, never writes the database, and logs any failure.
    gmail_sync_mod.start()
    if technical_queries_mod.enabled():  # the evidence job of a technical query: interrupted ones are marked, then the one thread starts
        from . import technical_query_jobs

        technical_query_jobs.recover_interrupted()
        if technical_query_jobs.AUTO_START:  # the queries not yet ready are queued, one at a time (no "Prepare all" click needed)
            from . import technical_query_auto

            technical_query_auto.queue_backlog()
        technical_query_jobs.start()
        from . import gmail_import_jobs

        gmail_import_jobs.recover_interrupted()
        gmail_import_jobs.start()
        from . import technical_query_check_mail

        technical_query_check_mail.start()
    from . import chat_contract_jobs

    chat_contract_jobs.recover_interrupted()  # a whole-contract investigation cut off by a restart is said so in its chat
    chat_contract_jobs.start()
    citations_ahead_mod.start()  # the standards each paper names, read ahead for the missing-standards list
    aim_review_runs_mod.count_ahead()  # the numbers of the review list, for its first opening
    from . import morning

    morning.start()  # once a day after 07:00 PKT: public news, then the Dashboard's readings
    background_watch.start()  # a job that ends by itself is started again and told to an administrator
    warmup_mod.start()
    yield
    background_watch.stop()
    morning.stop()
    citations_ahead_mod.stop()
    gmail_sync_mod.stop()
    from . import chat_contract_jobs as _contract_jobs

    _contract_jobs.stop()
    if technical_queries_mod.enabled():
        from . import technical_query_check_mail, technical_query_jobs

        technical_query_check_mail.stop()
        technical_query_jobs.stop()
        from . import gmail_import_jobs

        gmail_import_jobs.stop()
    risks_mod.stop_background_detection()
    watcher_mod.stop_watcher()
    helper_process_mod.close_all()  # a paper being read keeps its state; nothing goes on writing after the server
    ingest_mod.stop_worker()


app = FastAPI(
    title=APP_NAME,
    version="0.1.0",
    lifespan=lifespan,
    # A trailing slash previously resolved to the same route via a redirect,
    # so /api/documents/ answered 200. Two spellings of one resource is a
    # contract ambiguity a generated client can trip over.
    redirect_slashes=False,
)


@app.exception_handler(orphan_guard.OrphaningRefused)
async def _orphaning_refused(_request: Request, exc: orphan_guard.OrphaningRefused):
    """B38: ONE answer for all four deleting paths. 409 - the request is
    valid, but it conflicts with the findings that cite what it would delete.
    The count is in the message; the attempt is already in audit_events."""
    return JSONResponse(status_code=409, content={"detail": errors.safe_error(
        errors.ORPHANING_REFUSED, str(exc), document_id=exc.document_id)})

# Vite dev server only. No wildcard - this API serves document content.
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(auth_session_mod.DEV_ORIGINS),
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[paging_mod.TOTAL_HEADER],  # a bare list's total (order 117 item 5)
)

# Routes in their own modules (watched folder; #473 fact confirmation) so this
# file stays the only place routing is declared without growing a feature.
from .api import admin as api_admin  # noqa: E402
from .api import crs_archive as api_crs_archive  # noqa: E402
from .api import deliverables as api_deliverables  # noqa: E402
from .api import document_classification as api_document_classification  # noqa: E402
from .api import document_files as api_document_files  # noqa: E402
from .api import document_reading as api_document_reading  # noqa: E402
from .api import documents as api_documents  # noqa: E402
from .api import review_points as api_review_points  # noqa: E402
from .api import review_start as api_review_start  # noqa: E402
from .api import paper_picker as api_paper_picker  # noqa: E402
from .api import review_templates as api_review_templates  # noqa: E402
from .api import run_standards as api_run_standards  # noqa: E402
from .api import run_summary as api_run_summary  # noqa: E402
from .api import project_facts as api_project_facts  # noqa: E402
from .api import standards as api_standards  # noqa: E402
from .api import technical_queries as api_technical_queries  # noqa: E402
from .api import technical_query_approval as api_technical_query_approval  # noqa: E402
from . import technical_queries as technical_queries_mod

# Order 73: the documents area's routes live in app/api/ (order 95: the run summary too).
for _r in (api_documents, api_document_classification, api_document_files, api_document_reading, api_admin):
    app.include_router(_r.router)
app.include_router(auth_session_mod.router)
app.include_router(api_run_summary.router)
app.include_router(api_project_facts.router)
app.include_router(api_review_start.router)
app.include_router(api_paper_picker.router)
app.include_router(api_review_points.router)
app.include_router(api_review_templates.router)
app.include_router(api_standards.router)
app.include_router(api_technical_queries.router)
app.include_router(api_technical_query_approval.router)  # how replies are approved (22 Dec 2026): its own path, no clash
app.include_router(api_crs_archive.router)
app.include_router(api_run_standards.router)
app.include_router(api_deliverables.router)
app.include_router(watch_api_mod.router)
app.include_router(fact_api_mod.router)
app.include_router(sheet_page_mod.router)  # #967: the Sheet's page with every card's value marked
from .api import upload_role_suggestion as upload_role_suggestion_mod  # noqa: E402  order 14 lane E
app.include_router(upload_role_suggestion_mod.router)  # one upload: the suggested role's switch and the review roles
from .api import correspondence as correspondence_api_mod  # noqa: E402  owner 2 Dec 2026: recognised correspondence, numbers held out
app.include_router(correspondence_api_mod.router)
from .api import letters as letters_api_mod  # noqa: E402  owner 25 Dec 2026: the letters list on the TQ and CFC page
app.include_router(letters_api_mod.router)
from .api import uploads as api_uploads  # noqa: E402  owner order of 2 Dec 2026: a large upload in parts

app.include_router(api_uploads.router)
from .api import drawing_tags as drawing_tags_api_mod  # noqa: E402  owner 2 Dec 2026: tags on drawings with where they stand
app.include_router(drawing_tags_api_mod.router)
from .api import register as register_api_mod  # noqa: E402  owner 2 Dec 2026: the document register and its type buttons
app.include_router(register_api_mod.router)
from .api import dashboard_brief as dashboard_brief_api_mod  # noqa: E402  owner 24 Dec 2026: what needs a person, on the Dashboard
app.include_router(dashboard_brief_api_mod.router)
from .api import drawing_pictures as drawing_pictures_api_mod  # noqa: E402  owner 2 Dec 2026: drawing pages read as pictures
app.include_router(drawing_pictures_api_mod.router)

# THE CLAUDE LANE (#222, revived by owner decision 2026-09-25). Every route is
# gated on the reader's two egress flags and answers 409 model_disabled when
# they are off; nothing leaves the machine from here unless both are true.
from . import claude_api as claude_api_mod  # noqa: E402

app.include_router(claude_api_mod.router)

# Order 14: the general review (aim_review) behind the ONE Review button: its page and file, its history, which method runs.
from .api import aim_history as api_aim_history  # noqa: E402
from .api import aim_method as api_aim_method  # noqa: E402
from .api import aim_review as api_aim_review  # noqa: E402

for _r in (api_aim_method, api_aim_history, api_aim_review):
    app.include_router(_r.router)

# CLAUDE THROUGH MCP (owner, 30 Nov 2026): is Claude connected to this computer, and Connect / Disconnect (files only).
from .api import claude_connection as api_claude_connection  # noqa: E402

app.include_router(api_claude_connection.router)
from .api import assistant as api_assistant  # noqa: E402

app.include_router(api_assistant.router)
from .api import money as api_money  # noqa: E402
from .api import company_lessons as api_company_lessons  # noqa: E402
from .api import heard as api_heard  # noqa: E402
from .api import learned as api_learned  # noqa: E402
from .api import news as api_news  # noqa: E402
from .api import project_view as api_project_view  # noqa: E402

app.include_router(api_money.router)
app.include_router(api_learned.router)
app.include_router(api_company_lessons.router)
app.include_router(api_heard.router)
app.include_router(api_news.router)
app.include_router(api_project_view.router)


#: The interactive API description. A map of every route, every parameter and
#: every error code - useful on a developer's machine, reconnaissance anywhere
#: else. `docs_url` is fixed when FastAPI() is built, and the auth mode can be
#: changed afterwards (the tests do), so this is decided per request.
_API_DOC_PATHS = frozenset({"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"})


def _api_docs_served() -> bool:
    return settings.auth_mode == access.AUTH_DISABLED or settings.api_docs_enabled


@app.middleware("http")
async def unreadable_book_gate(request: Request, call_next):
    """Rule 5, THE RUN GATE (`readable_refs`): every route under a review run, a finding or a paper, and any review route asked
    about one run, answers 403 with one counted line when the run used a document this (narrow) caller cannot open. By path,
    so a route added later under the same path is covered. Registered FIRST, so Starlette runs it LAST: after the host and
    identity gates."""
    from starlette.concurrency import run_in_threadpool

    path = request.url.path
    if request.method != "OPTIONS" and path.startswith("/api/reviews/"):
        body = None
        if request.method in ("POST", "PUT", "PATCH") and "json" in request.headers.get("content-type", ""):
            raw = await request.body()  # replayed to the route (Starlette caches it)
            if len(raw) <= 1_000_000:
                try:
                    body = json.loads(raw or b"null")
                except ValueError:
                    body = None

        who: list = []  # the scope the gate resolved, for the audit rows written once the read is served

        def _count() -> tuple[int, dict | None, frozenset[str]]:
            # the scope the route will get: `current_scope`, or what a test put in its place
            import inspect

            resolve = request.app.dependency_overrides.get(access.current_scope, access.current_scope)
            scope = resolve(request) if inspect.signature(resolve).parameters else resolve()
            who.append(scope)
            query, asked = dict(request.query_params), body if isinstance(body, dict) else None
            # SEALED RECORDS FIRST (owner, 16 Dec 2026, `sealed_access`): a sealed run (its paper deleted or not) is its plain
            # line for everyone but an administrator or its signing engineer (one audit row per full read), and read only
            conn = connect()
            runs = readable_refs_mod.request_runs(scope, path, query, asked)
            sealed = sealed_access_mod.sealed_ids(conn, runs)
            for run in sorted(sealed):
                full = sealed_access_mod.may_read(scope, run, conn, audit=False) == sealed_access_mod.FULL
                if request.method not in ("GET", "HEAD") or not full:
                    return 0, sealed_access_mod.frame(conn, run), frozenset()
            # then rule 5 (#2277) for every other run of the request
            n = readable_refs_mod.request_gate(scope, path, query, asked, skip=frozenset(sealed))
            if n:
                return n, None, frozenset()
            return 0, None, frozenset(sealed)

        def _audit(runs: frozenset[str]) -> None:  # the full read WAS served: one audit row per run
            conn = connect()
            for run in sorted(runs):
                sealed_access_mod.may_read(who[0], run, conn)

        with sealed_access_mod.request_context():
            n, sealed_frame, full = await run_in_threadpool(_count)
            if n:
                return JSONResponse(status_code=403, content={"detail": errors.safe_error(
                    errors.RULE_BOOK_NOT_READABLE, readable_refs_mod.gate_line(n))})
            if sealed_frame is not None:
                return JSONResponse(status_code=403, content={"detail": errors.safe_error(
                    errors.RECORD_SEALED, sealed_frame["note"]) | {"frame": sealed_frame}})
            if full:
                with sealed_access_mod.granted(full):
                    response = await call_next(request)
                # a refused request (403 admin only, 404, 409 ...) read nothing: no `sealed.read` row
                if response.status_code < 400:
                    await run_in_threadpool(_audit, full)
                return response
    return await call_next(request)


@app.middleware("http")
async def api_docs_gate(request: Request, call_next):
    """404 for /docs, /redoc and /openapi.json unless `_api_docs_served()`.

    The same 404 an unknown route gets, so the answer does not say the
    description exists. `app.openapi()` in-process is unaffected."""
    if request.url.path in _API_DOC_PATHS and not _api_docs_served():
        return JSONResponse(status_code=404, content={"detail": "Not Found"})
    return await call_next(request)


#: Routes that expose corpus-derived content (r2 S7). Under any mode but
#: `disabled` a request that names no identity gets 401 here - it used to get
#: 200 and an empty or unscoped answer (vocabulary, templates and baseline rules
#: were not scoped at all). A PREFIX, so a route added under it later is
#: covered without anyone remembering. NOT in this list on purpose:
#: `/api/health` (public), `/api/auth/*` (the login screen calls
#: `/api/auth/me` before it has a token) and `/api/watch/status` (no corpus
#: content: a flag, and a folder name for an admin only).
_IDENTITY_REQUIRED_PREFIXES = (
    "/api/reviews", "/api/classification", "/api/metrics",
    "/api/management/report", "/api/market/search",
)


@app.middleware("http")
async def identity_gate(request: Request, call_next):
    from starlette.concurrency import run_in_threadpool

    path = request.url.path
    if (settings.auth_mode != access.AUTH_DISABLED
            and request.method != "OPTIONS"
            and any(path == p or path.startswith(p + "/") for p in _IDENTITY_REQUIRED_PREFIXES)
            and not await run_in_threadpool(access.request_identity, request)):
        return JSONResponse(status_code=401, content={"detail": errors.safe_error(
            errors.UNAUTHENTICATED, "sign in to continue")})
    return await call_next(request)


@app.middleware("http")
async def trusted_host_gate(request: Request, call_next):
    """Refuse any Host header this server was not configured to answer to.

    DNS REBINDING (audit 2026-09-30): a page on a hostile domain re-points its
    own name at 127.0.0.1 and reads this API as same-origin, so CORS never
    applies - and under AUTH_MODE=disabled every document is served. The
    browser still sends the hostile name in `Host`, which is what this checks.
    The set is read per request (`config.trusted_host_names`), so a test can
    change it and the Vite dev proxy - which forwards the browser's own
    `127.0.0.1:5173` / `localhost:5173` - passes unchanged.

    Registered AFTER `api_docs_gate`, so Starlette runs it FIRST.
    """
    from .config import host_header_name, trusted_host_names

    if host_header_name(request.headers.get("host", "")) not in trusted_host_names(settings):
        return JSONResponse(status_code=400, content={"detail": errors.safe_error(
            errors.INVALID_PARAMETER, "this server does not answer to that host name")})
    return await call_next(request)


app.middleware("http")(source_page.plain_page_for_a_tab)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Minimal hardening. The server banner is noise an attacker does not need."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if "server" in response.headers:
        del response.headers["server"]
    return response


# Added after every check, so it runs around them: the time and number of every request (owner, 27 Dec 2026).
app.add_middleware(request_times.RequestTimes)
# Added LAST, so no layer stands outside it: the words of every answer say "the AI", never the engine's name (owner, 25 Dec 2026).
app.add_middleware(ai_words.PlainAiNames)


# ------------------------------------------------------------------ health


@app.get("/api/health", response_model=schemas.Health)
async def health():
    """Readiness, and NOTHING ELSE. This is the one unauthenticated route.

    It answers two questions: is the service up, and are the models present.
    Everything it used to carry belonged to somebody - it returned document
    counts, the exact answer-model name and version, free-text last_error and
    stalled_reasons, and current_document, which is a real document id. The UI
    joins that id against the document list to show a filename, so an
    unauthenticated caller learned that a specific document existed and was
    being processed. That is a privacy-boundary problem, not a cosmetic one.

    The full worker status still exists, on /api/metrics, which is scoped.
    THAT SENTENCE WAS FALSE WHEN IT WAS WRITTEN and is true only as of the
    commit that added this note: /api/metrics resolved an access scope and
    discarded it, so `current_document` and `last_error` moved from one
    unscoped route to another. Scoping now happens in `metrics.snapshot`, and
    `_scoped_worker` is what makes this paragraph's claim real.
    `alive` and `stalled` stay here because a client that cannot reach the
    backend has to distinguish "down" from "up but stuck", and neither is
    about anybody's documents.
    """
    worker = dashboard_pool.health_status(ingest_mod.get_worker())
    return {
        "ok": True,
        "embed_model_present": (settings.embed_model_dir / "tokenizer.json").exists(),
        # Whether an answer model is CONFIGURED, not which one. The exact name
        # and version is fingerprinting material and is on /api/metrics,
        # which is scoped to the caller's grants as of the commit that
        # added this note - it was not when the field was moved there.
        "answer_model_configured": bool(settings.answer_model),
        "ingestion": {
            "alive": worker["alive"],
            "stalled": worker["stalled"],
            # WHETHER work is happening, never WHICH document. The badge
            # needs this to avoid alarming during a healthy long ingest -
            # `stalled` goes true when nothing has COMPLETED for a while,
            # which is normal mid-embed on a 1,400-page document. A boolean
            # says work is under way; an id would say whose.
            "busy": worker["current_document"] is not None or worker["reviewing"],
        },
    }


@app.get("/api/metrics", response_model=schemas.Metrics, responses=schemas.ERRORS_422)
@dashboard_pool.heavy_route
def metrics(request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Everything the dashboard shows, restricted to what the caller may read.

    A value that has not been measured is null rather than zero, and the
    screen is required to say so. Throughput comes from stage runs actually
    recorded; retrieval latency comes from questions actually asked.

    THIS ROUTE TOOK `scope` AND DISCARDED IT. Resolved on every request and
    never passed on, so the corpus block was byte-identical for an admin, a
    Civil Engineering user with four grants, and a user granted nothing at all
    - measured, all three reporting 12 documents while /api/documents correctly
    returned 6, 4 and 0. Five comments elsewhere in this codebase described
    this endpoint as "the scoped /api/metrics", and that belief is why fields
    were moved here off /api/health.

    ADMIN SEES CORPUS-WIDE FIGURES, AND THAT IS A NEW CAPABILITY. The document
    routes build an administrator's scope from grants like anyone else's
    (`access.scope_for_user`) - an IT+admin user sees exactly the six documents
    IT sees - so this is not an existing power being surfaced. (The ONE
    deliberate exception is the read-only database explorer below, which reads
    every table by owner decision 2026-10-07: "admin can read everything".) It
    is deliberately narrow: aggregate counts only, never document content, and
    `corpus_wide` travels in the payload so the screen can say which kind of
    number it is showing. An admin reading counts for documents they cannot
    open is only defensible if the screen says so out loud.
    """
    reject_unknown_params(request, set())
    allowed, host = metrics_scope(scope)
    return metrics_mod.snapshot(
        ingest_mod.get_worker().status(), allowed, allowed is None, host)


def metrics_scope(scope: access.AccessScope) -> tuple[list[str] | None, bool]:
    """Whose papers the figures count (None: all) and whether the machine's own facts may be told. The ONE home, read by the route above
    and by the management report, so the two never count over different papers."""
    # Corpus-wide aggregate counts are a deliberate administrator capability;
    # host telemetry is narrower and must never be admitted merely because the
    # auth mode treats an anonymous caller as unrestricted for document reads.
    # AccessScope already resolved the capability set for this request, so this
    # is both the stronger predicate and the cheaper one.
    corpus_wide = scope.unrestricted or scope.is_admin
    allowed = None if corpus_wide else sorted(scope.allowed_document_ids)
    # The machine's own specifications go to an administrator only (#77). Not
    # a document, so the corpus scoping could never have removed them; and the
    # same flag governs whether the low-memory warning may state free RAM,
    # because gating the block while the prose restates the figure would move
    # the leak rather than close it.
    # `AccessScope.is_admin` intentionally treats AUTH_MODE=disabled as an
    # unrestricted development read scope. Host telemetry is not a document
    # read, so use the actual capability set here and keep the two boundaries
    # separate.
    return allowed, "admin" in scope.capabilities


# --------------------------------------------------------------- documents


# ------------------------------------------------------------- processing


@app.get("/api/search", response_model=schemas.SearchResult,
         responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def search(
    request: Request,
    q: str = Query(..., min_length=1, max_length=500),
    limit: int = Query(10, ge=1, le=MAX_LIMIT),
    document_id: str | None = Query(None),
    rerank: bool = Query(True),
    mode: str = Query("hybrid"),
    types: list[str] = Query(default_factory=list),
    disciplines: list[str] = Query(default_factory=list),
    subject_ids: list[str] = Query(default_factory=list),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Hybrid retrieval: FTS5 + dense vectors fused with RRF, then reranked.

    Works keyword-only before any embedding exists and upgrades to hybrid
    automatically as vectors arrive - `mode` in the response says which was
    actually used, rather than the caller having to guess.

    THE CLASSIFICATION FILTER IS OPTIONAL AND MAY ONLY NARROW. Absent, this
    behaves byte for byte as it did before classification existed. Present,
    the caller's scope is intersected with the matching documents BEFORE
    retrieval runs, so a filter naming a subject whose documents they may not
    read yields nothing rather than a leak.

    REPEATABLE QUERY PARAMS rather than a `scope` object, and this is the one
    place the shape differs from the analysis routes. `/api/search` is a GET
    with no request body to put an object in; encoding one into a query
    string would mean the frontend building JSON into a URL, which is a
    source of encoding bugs and unreadable logs. `?subject_ids=a&subject_ids=b`
    is the idiomatic form and stays cacheable.
    """
    reject_unknown_params(request, {"q", "limit", "document_id", "rerank",
                                    "mode", "types", "disciplines",
                                    "subject_ids"})
    if document_id:
        require_document(document_id, scope)
    if mode not in ("hybrid", "keyword"):
        return JSONResponse(
            status_code=422,
            content={"detail": errors.safe_error(
                errors.INVALID_PARAMETER, "mode must be hybrid or keyword")},
        )
    wanted = _scope_filter(types, disciplines, subject_ids)
    narrowed, applied = classification_mod.restrict(scope, wanted)
    result = search_mod.search(
        q,
        limit=limit,
        document_id=document_id,
        rerank=rerank,
        dense=(mode == "hybrid"),
        # THE INTERSECTION, and the only id set that reaches retrieval.
        allowed_document_ids=narrowed.allowed_document_ids,
        # contents pages, headers, short fragments: searchable, shown apart with their label (owner C.3)
        labelled=True,
    )
    readings = picture_readings_for(q, narrowed.allowed_document_ids, document_id)
    return {**result, "picture_readings": readings, "applied_scope": _applied(wanted, applied, narrowed)}


def picture_readings_for(q: str, allowed: frozenset[str], document_id: str | None = None, limit: int = 3) -> list[dict]:
    """Readings of pictures that hold the search's words (`part_search`, an AI's readings only: what code read from the file is in the
    passages already), from the documents searched; labelled, kept apart from the passages, never ranked among them (rule 4)."""
    if not settings.picture_readings_in_search_enabled:
        return []
    from . import part_search

    within = frozenset({document_id}) & allowed if document_id else allowed
    conn = connect()
    hits = part_search.search(conn, q, within, limit=limit, origins=(part_search.AI_INTERPRETATION,))
    names = {}
    for h in hits:
        if h["document_id"] not in names:
            row = conn.execute(f"SELECT {document_names.shown_sql('')} FROM documents WHERE id = ?", (h["document_id"],)).fetchone()
            names[h["document_id"]] = row[0] if row else None
    return [{"document_id": h["document_id"], "filename": names[h["document_id"]], "page_no": h.get("page_no"), "part": h["part"],
             "how": h["how"], "status": h["status"], "label": h["label"], "text": h["text"]} for h in hits]  # fmt: skip


@app.get("/api/answer", response_model=schemas.AnswerResult,
         responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def get_answer(
    request: Request,
    q: str = Query(..., min_length=1, max_length=500),
    tier: str = Query("extract"),
    document_id: str | None = Query(None),
    # None = settings.answer_top_k, the one top-k (answer.gate_candidates).
    limit: int | None = Query(None, ge=1, le=5),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Answer a question against the indexed documents.

    tier=extract   (default) the top passage verbatim, no model involved
    tier=generated             up to 3 passages summarised by the local model
                               (CLAUDE_CONTEXT_PASSAGES on the Claude lane)

    The response always carries answer_type, so a quotation and generated
    prose can never be confused.
    """
    reject_unknown_params(request, {"q", "tier", "document_id", "limit"})
    if document_id:
        require_document(document_id, scope)
    if tier not in ("extract", "generated"):
        return JSONResponse(
            status_code=422,
            content={"detail": errors.safe_error(
                errors.INVALID_PARAMETER, "tier must be extract or generated")},
        )
    return answer_mod.answer(
        q, tier=tier, document_id=document_id, limit=limit,
        allowed_document_ids=scope.allowed_document_ids,
    )


# ---------------------------------------------------------- conversations


def _require_owned_conversation(conversation_id: str, scope: access.AccessScope) -> dict:
    """The conversation, if it exists AND the caller owns it. Otherwise 404.

    THE PREDECESSOR ASKED ONLY "DOES THIS ROW EXIST" (#81). With no token at
    all, GET /api/conversations returned 200 and 80 conversations; GET on one of
    them returned 13,491 bytes including the cited passage text verbatim -
    corpus content, reaching a caller for whom /api/documents correctly
    returned [] in the same second. The document was unreachable by every
    scoped route and readable through conversation history.

    Same rule as `require_document`: a conversation the caller may not read is
    collapsed into the identical not-found path, so it is INDISTINGUISHABLE
    from one that never existed. A 403 would confirm the conversation is real,
    which is the fact ownership was protecting. And nothing of the hidden row -
    not its title - reaches the refusal.

    WHO OWNS WHAT is decided in exactly one place, `AccessScope.owns_conversation`
    - not here, not per route. The 81 legacy rows with owner NULL are assigned
    to the admin capability and denied to ordinary users (plan line 1017); an
    unidentified caller owns nothing. The unrestricted scope (auth off) sees
    everything, as it always did; that is what keeps the pre-existing suite
    meaning what it means.
    """
    row: dict | None
    try:
        row = chat_mod.get_conversation(conversation_id)
    except chat_mod.ConversationNotFound:
        row = None
    if row is not None and not scope.owns_conversation(row.get("owner_user_id")):
        row = None          # fall through to the identical not-found path
    if row is None:
        raise HTTPException(
            status_code=404,
            detail=errors.safe_error(errors.NOT_FOUND, "no conversation with that id"),
        )
    return row


# ------------------------------------------------------------------- auth
#
# Two routes, and `access.current_scope` changes by zero lines: it already
# calls the resolver, already falls to empty_scope() without one, and already
# derives the scope from the grant tables. Authentication supplies WHO;
# authorisation was already deciding WHAT.


@app.post("/api/auth/login", response_model=schemas.LoginResult,
          responses={**schemas.ERRORS_422})
def login(body: schemas.LoginRequest, request: Request, response: Response):
    """Exchange credentials for a bearer token (or an HttpOnly cookie).

    Unauthenticated by construction - it is how a caller becomes
    authenticated. It is also the only unauthenticated WRITER in the API, and
    it writes exactly one row (`last_login_at`) on success plus an audit row,
    which is why the rate limiter is in memory rather than a table.
    """
    try:
        # The client host bounds the Argon2 work: the email bucket alone is
        # keyed on what the caller picks per request, so a fresh address each
        # time met an empty bucket and paid a 64 MiB verify. `request.client`
        # is None for some transports (a raw ASGI call): the email bucket only.
        client_host = request.client.host if request.client else None
        result = auth_mod.login(body.email, body.password, client_host=client_host)
        result = {**result, "technical_queries": technical_queries_mod.enabled()}  # the menu entry shows from the first screen after sign-in
        return auth_session_mod.session_login(body.session, request, response, result)
    except auth_mod.AuthError as exc:
        headers = ({"Retry-After": str(exc.retry_after)}
                   if exc.retry_after else None)
        raise HTTPException(
            status_code=429 if exc.code == errors.RATE_LIMITED else 401,
            detail=errors.safe_error(exc.code, exc.message),
            headers=headers,
        ) from exc


@app.post("/api/auth/password/reset", response_model=schemas.PasswordResetResult,
          responses={**schemas.ERRORS_401, **schemas.ERRORS_422})
def reset_password(body: schemas.PasswordResetRequest):
    """Redeem a shown-once setup/reset token for a new password."""
    try:
        return admin_mod.redeem_password_token(body.token, body.password)
    except auth_mod.AuthError as exc:
        raise HTTPException(
            status_code=422 if exc.code == errors.WEAK_PASSWORD else 401,
            detail=errors.safe_error(exc.code, exc.message),
        ) from exc


@app.get("/api/auth/me", response_model=schemas.AuthStatus,
         responses={**schemas.ERRORS_401})
def me(request: Request,
       scope: access.AccessScope = Depends(access.current_scope)):
    """Who the caller is, and whether signing in is required at all.

    The frontend calls this once at startup, and the ANSWER decides the
    screen: 401 means show the login form, `required: false` means
    authentication is off and there is nothing to sign in to.

    Under `disabled` this is 200 with no user. Telling an anonymous caller
    that authentication is off is not a leak, because under `disabled` that
    same caller can already read every document; showing them a login form
    they cannot use would be the actual defect.
    """
    features = {"technical_queries": technical_queries_mod.enabled()}
    if settings.auth_mode == access.AUTH_DISABLED:
        return {"required": False, "user": None, **features}

    user_id = scope.user_id or auth_mod.resolve_user_id(request)
    described = auth_mod.describe(user_id) if user_id else None
    if described is None:
        raise HTTPException(
            status_code=401,
            detail=errors.safe_error(errors.UNAUTHENTICATED,
                                     "sign in to continue"),
        )
    return {"required": True, "user": described, **features}


@app.post("/api/auth/revoke/{user_id}", response_model=schemas.TokenRevocationResult,
          responses={**schemas.ERRORS_404})
def revoke_user_tokens(user_id: str,
                       _actor: dict | None = Depends(admin_mod.current_admin)):
    """Invalidate every currently issued token for a user.

    Only administrators can force a logout. The token epoch is incremented
    atomically, so existing bearer tokens fail on their next request while a
    subsequent login receives the new epoch.
    """
    from . import system_owner

    system_owner.check_may_manage(user_id, _actor)
    if not auth_mod.revoke_user_tokens(user_id):
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no such user"))
    return {"user_id": user_id, "revoked": True}


@app.get("/api/progress/{progress_id}", response_model=schemas.Progress,
         responses={**schemas.ERRORS_401, **schemas.ERRORS_404})
def read_progress(progress_id: str,
                  scope: access.AccessScope = Depends(access.current_scope)):
    """What the machine is doing, as reported by the work itself.

    P5: AUTHENTICATED, AND ONLY TO THE ONE WHO ASKED. It carries no document
    content, but it did say to anyone at all what another user was doing and
    when; now an entry is read back only by the identity that started it (a
    stranger gets the same 404 as an unknown id), and with sign-in required
    an anonymous caller gets 401 - the same rule as every other route.
    """
    if not scope.unrestricted and not scope.user_id:
        raise HTTPException(status_code=401, detail=errors.safe_error(
            errors.UNAUTHENTICATED, "sign in to continue"))
    state = progress_mod.read(progress_id, reader=scope.user_id,
                              unrestricted=scope.unrestricted)
    if state is None:
        raise HTTPException(
            status_code=404,
            detail=errors.safe_error(errors.NOT_FOUND, "no such request"),
        )
    return state


# ---------------------------------------------------------------- analysis
#
# Three engines, one shape: retrieve inside the caller's scope, run a pure
# function over the evidence, return it. `summary` and `recommendations` call
# the local model; `gaps` does not - a mechanical comparison must not depend on
# a model being up.


def _analysis_scope(body, scope: access.AccessScope):
    """`(narrowed scope, applied echo)`. The one place analysis narrows.

    Written once and used by all three engines, so a filter cannot apply to
    the summary and silently not to the gap analysis - which would put two
    panels on one screen answering about different slices of the corpus.
    """
    wanted = _scope_filter(
        getattr(body.scope, "types", None), getattr(body.scope, "disciplines", None),
        getattr(body.scope, "subject_ids", None), getattr(body.scope, "kinds", None))
    narrowed, applied = classification_mod.restrict(scope, wanted)
    return narrowed, _applied(wanted, applied, narrowed)


def _analysis_or_503(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except analysis_mod.ModelUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail=errors.safe_error(
                errors.MODEL_UNAVAILABLE,
                exc.words or f"the answer model could not be reached ({exc})"),
        ) from exc


@app.post("/api/analysis/summary", response_model=schemas.AnalysisSummary,
          responses={**schemas.ERRORS_422})
def analysis_summary(body: schemas.AnalysisRequest,
                     scope: access.AccessScope = Depends(access.current_scope)):
    """Generated prose over retrieved evidence, every sentence cited.

    A sentence citing nothing, or carrying a number that appears in no span it
    cites, is DROPPED and reported in `dropped_sentences` - never rendered with
    a warning beside it, because the number would still be on screen.
    """
    narrowed, echo = _analysis_scope(body, scope)
    result = _analysis_or_503(analysis_mod.summary, body.question, narrowed,
                              limit=body.limit)
    return {**result, "applied_scope": echo}


@app.post("/api/analysis/recommendations",
          response_model=schemas.AnalysisRecommendation,
          responses={**schemas.ERRORS_422})
def analysis_recommendations(
        body: schemas.AnalysisRequest,
        scope: access.AccessScope = Depends(access.current_scope)):
    """One advisory recommendation and the checks behind its confidence."""
    narrowed, echo = _analysis_scope(body, scope)
    result = _analysis_or_503(
        analysis_mod.recommendation, body.question, narrowed, limit=body.limit,
        baseline_document_id=body.baseline_document_id)
    return {**result, "applied_scope": echo}


@app.post("/api/analysis/gaps", response_model=schemas.AnalysisGaps,
          responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def analysis_gaps(body: schemas.AnalysisRequest,
                  scope: access.AccessScope = Depends(access.current_scope)):
    """Mechanical claim comparison. No model call.

    A caller may explicitly choose a baseline. For an engineering submittal,
    a configured review rule can select one automatically; the manual choice
    always wins and every choice remains visible in the returned comparison.
    """
    if body.baseline_document_id:
        # Through require_document, so an id the caller may not read is 404 and
        # is indistinguishable from one that does not exist.
        require_document(body.baseline_document_id, scope)
    selected_baseline = body.baseline_document_id
    if body.document_id:
        require_document(body.document_id, scope)
        selection = review_mod.resolve_baseline(
            body.document_id, body.baseline_document_id,
            allowed_document_ids=scope.allowed_document_ids)
        selected_baseline = selection["document_id"] if selection else None
        if selected_baseline and selected_baseline != body.baseline_document_id:
            require_document(selected_baseline, scope)
    # THE BASELINE IS CHECKED AGAINST THE CALLER'S OWN SCOPE, above, and not
    # against the narrowed one. A caller may nominate a baseline they may read
    # and then filter the comparison to a subject that baseline is not in;
    # refusing that would make the filter silently reject a legitimate
    # baseline, which reads as the baseline being wrong.
    narrowed, echo = _analysis_scope(body, scope)
    result = analysis_mod.gaps(body.question, narrowed, limit=body.limit,
                               baseline_document_id=selected_baseline,
                               comparison_type=body.comparison_type)
    return {**result, "applied_scope": echo}


# ------------------------------------------------------- classification
#
# WHAT A DOCUMENT IS. Not who may read it. Every route here is scoped like
# every other, and the classification tables are never joined to the access
# tables - see classification.py and
# tests/test_classification_independence.py.
#
# WHO MAY DO WHAT, and the split is deliberate:
#   * use the filter, see the vocabulary, see scoped counts - EVERY user. The
#     Process engineer filtering IS the feature.
#   * suggest at upload - whoever uploads.
#   * CONFIRM or CHANGE - the admin capability, because a wrong
#     classification misroutes searches for everyone rather than only for the
#     person who set it.


def _scope_filter(types, disciplines, subject_ids, kinds=()) -> classification_mod.ScopeFilter:
    return classification_mod.ScopeFilter(
        types=tuple(types or ()), disciplines=tuple(disciplines or ()),
        subject_ids=tuple(subject_ids or ()), kinds=tuple(kinds or ()))


def _applied(wanted: classification_mod.ScopeFilter, applied: bool,
             narrowed: access.AccessScope) -> dict:
    """The echo. Says what was applied and how much was reachable after it."""
    return {
        "applied": applied,
        **wanted.as_api(),
        "documents_in_scope": len(narrowed.allowed_document_ids),
    }


@app.get("/api/playbooks", response_model=schemas.PlaybookList, responses={**schemas.ERRORS_404})
def list_playbooks(limit: int | None = paging_mod.limit_param(),
                   offset: int = paging_mod.offset_param(),
                   scope: access.AccessScope = Depends(access.current_scope)):
    """The review playbooks (data files): what each expects a document of its
    kind to contain, the standard clause each element comes from, and whether a
    discipline engineer has signed it off. A file that cannot be used is listed
    with the reason, never dropped - and never paged away: `unusable` is whole
    on every page (order 117 item 5)."""
    found, broken = playbooks_mod.available()
    rows = [
        {"id": pb.id, "title": pb.title, "version": pb.version, "document_kind": pb.document_kind,
         "signed_off": pb.signed_off, "sign_off": pb.sign_off, "clauses_verified": pb.clauses_verified,
         "notice": playbooks_mod.notice(pb), "elements": len(pb.elements)}
        for pb in found.values()]
    return {**paging_mod.page_body("playbooks", rows, limit, offset), "unusable": broken}


# ----------------------------------------------------------------- market
#
# No network call happens with the market lane's egress flags off (the
# shipped default) - `market_transport.transport()` below returns None in
# that state, so `search_all` reports "no transport supplied" rather than
# silently calling out. With both flags on, `market_search` DOES call a real
# provider over the phrase the caller previewed and approved. Every route
# here is scoped like every other, not because a sample is sensitive, but so
# that this flag-gated provider call inherits that shape rather than
# introducing an unscoped route the day it is turned on (corrected 2026-09-28,
# code-review audit finding #45 - the previous comment said no network call
# "exists in this build" at all, which the gated call below already
# contradicted).


@app.get("/api/market/findings", response_model=schemas.MarketFindings)
def market_findings(scope: access.AccessScope = Depends(access.current_scope)):
    """Illustrative rows, every one labelled as a sample."""
    return market_mod.findings()


@app.post("/api/market/preview-query", response_model=schemas.MarketQueryPreview)
def market_preview_query(body: schemas.MarketQueryRequest,
                         scope: access.AccessScope = Depends(access.current_scope)):
    """Build the object that would leave the machine. Do not send it.

    Takes the caller's own words. It must never be built from retrieved
    document text: that would exfiltrate the client's specification to a
    search engine one phrase at a time.
    """
    return market_mod.preview_query(body.query, body.country, body.freshness_days)


def _record_market_audit(rows, scope: access.AccessScope) -> None:
    """Persist one `audit_events` row per outbound query.

    THE EXISTING MECHANISM, NOT A SECOND ONE. `audit_events` is the
    append-only table `admin._audit` and `auth` already write to, and
    `market_providers.audit_record` builds rows whose keys are its columns -
    so this inserts them without translating, and a translation layer is where
    a field quietly stops being recorded.

    IT IS WRITTEN HERE BECAUSE IT CANNOT BE WRITTEN THERE. `market_providers`
    is forbidden to import `db` - enforced by AST inspection - precisely so
    the market feature cannot reach the corpus. Importing `db` there to write
    an audit row would hand the leakiest module in the system a live database
    handle. So that module builds the row and this route stores it.

    `detail` is the phrase VERBATIM. Safe by the only argument that matters:
    it is the text already judged fit to hand to a third party, so it is
    certainly fit for a local table. Not hashed and not summarised, because
    the single question this row exists to answer is "what exactly left this
    machine", and a digest cannot answer it.

    NEVER RAISES INTO THE CALLER, the same discipline as `admin._audit`. An
    unwritable audit row must not fail a request that has already been made -
    and note the ordering that follows from that: rows are written AFTER the
    calls, so a crash between the two loses the record of a query that did
    leave. That is a real gap and the honest fix is a write-ahead record,
    which is more machinery than a feature nobody has enabled needs. Recorded
    here rather than discovered later.
    """
    actor = "unauthenticated" if scope.user_id is None else scope.user_id
    try:
        conn = connect()
        with conn:
            for row in rows:
                conn.execute(
                    """INSERT INTO audit_events
                           (at, actor_user_id, actor_username, action,
                            resource_type, resource_id, outcome, detail)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (row["at"], scope.user_id, actor[:200], row["action"],
                     row["resource_type"], row["resource_id"], row["outcome"],
                     row["detail"]),
                )
    except Exception as exc:  # noqa: BLE001 - an unwritable audit must not fail the request
        # P5: NOT SILENT - the query already left; the missing record is logged.
        errors.record_failure(exc, stage="market_audit")


@app.get("/api/market/preview", response_model=schemas.MarketPreview)
def market_preview(
    phrase: str = Query(..., min_length=1, max_length=2000),
    country: str | None = Query(None, max_length=8),
    freshness_days: int | None = Query(None, ge=1, le=3650),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """What WOULD leave, per tier, and nothing is sent. Safe to call always.

    THE SCRUBBING HAPPENS HERE, and this is the only place in the request
    path that knows the corpus filenames. `phrase` arrives as the user's own
    words - a question, typically - and `market_phrase.market_phrase` reduces
    it to a whitelisted phrase or to None. `None` is returned as `phrase:
    null` and means NO SEARCH IS POSSIBLE; a caller that falls back to the raw
    text has broken the only guarantee that matters.

    THE FILENAMES ARE SCOPE-BOUND. `analysis._corpus_filenames(scope)` returns
    only names this caller may read, which is the right list for two separate
    reasons: a name they cannot see is not one they can ask about, and it
    means the strip list cannot itself become a way to enumerate the corpus.

    `country` and `freshness_days` are accepted and threaded through, because
    they appear in every payload a search sends. A preview that omitted them
    showed an object that was never sent - the defect this route was rewritten
    to close.
    """
    safe = market_phrase_mod.market_phrase(
        phrase, analysis_mod._corpus_filenames(scope))
    return market_providers_mod.preview(
        safe, country=country, freshness_days=freshness_days)


@app.post("/api/market/search", response_model=schemas.MarketSearchResult)
def market_search(body: schemas.MarketSearchRequest,
                  scope: access.AccessScope = Depends(access.current_scope)):
    """Run the configured tiers, or return the labelled samples with the flag
    off. NO TRANSPORT IS CONSTRUCTED HERE.

    `fetch` is left unset deliberately, so this route cannot open a socket in
    this build even with both flags on: `search_all` refuses with "no
    transport supplied" and reports a failure. Wiring a transport is a
    separate, reviewable change and is not part of this one.

    THE PHRASE IS RE-SCRUBBED SERVER-SIDE rather than trusted from the client.
    The browser previewed a scrubbed phrase, but a POST body can carry
    anything, and "the client already checked" is not a control. Scrubbing
    again here means the only text that can reach a provider is text this
    server derived.

    `audit` is stripped by `market_providers.to_api`. The rows it holds are for
    the persistence call site, not for a browser - shipping them would put a
    record of every outbound query into any page that calls this endpoint.
    `response_model` is the second, independent guard on that: even if a
    caller bypassed `to_api`, an undeclared field cannot be serialised.
    """
    raw = body.phrase or ""
    country = body.country
    freshness = body.freshness_days
    safe = market_phrase_mod.market_phrase(
        raw, analysis_mod._corpus_filenames(scope))
    # THE TRANSPORT, AND IT IS None UNLESS BOTH FLAGS ARE TRUE. No client is
    # constructed with the flags off, so the off state is the ABSENCE of a
    # transport rather than an unused one - `search_all` then reports "no
    # transport supplied" rather than appearing to work. This one line is what
    # makes flipping two flags the entire change on the day egress is
    # approved: no code lands that day.
    result = market_providers_mod.search_all(
        safe, fetch=market_transport_mod.transport(),
        country=country, freshness_days=freshness)
    _record_market_audit(result.get("audit") or (), scope)
    return market_providers_mod.to_api(result)


# ---------------------------------------------------------------- reports
#
# A report IS client document content - it quotes it - so every route takes
# the scope and the check is owner AND still authorised for every cited
# document. A report the caller may not see is 404, never 403: a 403 confirms
# it exists and which documents it cites, which is itself the leak.


def _report_or_404(fn, *args):
    try:
        return fn(*args)
    except reports_mod.ReportNotFound:
        raise HTTPException(
            status_code=404,
            detail=errors.safe_error(errors.NOT_FOUND, "no report with that id"),
        ) from None


@app.post("/api/reports", response_model=schemas.ReportRecord,
          responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def generate_report(body: schemas.GenerateReport,
                    scope: access.AccessScope = Depends(access.current_scope)):
    """Freeze one answered message and render it. Renders from the snapshot only."""
    try:
        return reports_mod.generate(body.message_id, scope)
    except reports_mod.ReportNotFound:
        raise HTTPException(
            status_code=404,
            detail=errors.safe_error(errors.NOT_FOUND, "no message with that id"),
        ) from None
    except reports_mod.NotReportable as exc:
        raise HTTPException(
            status_code=422,
            detail=errors.safe_error(errors.INVALID_PARAMETER, str(exc)),
        ) from exc


@app.get("/api/reports", response_model=schemas.ReportList,
         responses=schemas.ERRORS_422)
def list_reports(request: Request,
                 limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
                 offset: int = Query(0, ge=0),
                 sort: str = Query("created_at"),
                 direction: str = Query("desc"),
                 q: str | None = Query(None, max_length=200),
                 scope: access.AccessScope = Depends(access.current_scope)):
    reject_unknown_params(request, {"limit", "offset", "sort", "direction", "q"})
    if sort not in {"created_at", "question"}:
        raise HTTPException(status_code=422, detail=errors.safe_error(
            errors.INVALID_PARAMETER, "sort must be created_at or question"))
    if direction not in {"asc", "desc"}:
        raise HTTPException(status_code=422, detail=errors.safe_error(
            errors.INVALID_PARAMETER, "direction must be asc or desc"))
    return reports_mod.list_reports(scope, limit=limit, offset=offset,
                                    sort=sort, direction=direction, query=q)


@app.get("/api/reports/{report_id}/verify", response_model=schemas.ReportVerification,
         responses={**schemas.ERRORS_404})
def verify_report(report_id: str,
                  scope: access.AccessScope = Depends(access.current_scope)):
    return _report_or_404(reports_mod.verify, report_id, scope)


@app.get("/api/reports/{report_id}/view", response_model=schemas.ReportViewOut,
         responses={**schemas.ERRORS_404})
def view_report(report_id: str, response: Response,
                scope: access.AccessScope = Depends(access.current_scope)):
    """The "Open" beside Download (owner, 17 Dec 2026): the HTML the PDF is drawn from, with the same access check as the download."""
    try:
        view = _report_or_404(reports_mod.view, report_id, scope)
        # private, no-store, as the PDF download: the report quotes client text
        response.headers["Cache-Control"] = "private, no-store"
        return view
    except reports_mod.SnapshotChanged:
        raise HTTPException(
            status_code=409,
            detail=errors.safe_error(
                errors.INTERNAL,
                "The saved copy of this report has changed, so it cannot be shown. Use Verify to check it.",
            ),
        ) from None


@app.get("/api/reports/{report_id}/download",
         # response_class, not just `responses`: without it FastAPI adds a
         # default application/json entry alongside the PDF, and an endpoint
         # that claims to return JSON and returns bytes is the untyped-200
         # defect wearing a content type. A binary response has no JSON
         # schema, and DECLARING that is different from declaring nothing.
         response_class=FileResponse,
         responses={**schemas.ERRORS_404,
                    200: {"content": {"application/pdf": {}},
                          "description": "The report PDF"}})
def download_report(report_id: str,
                    scope: access.AccessScope = Depends(access.current_scope)):
    path = _report_or_404(reports_mod.stored_path, report_id, scope)
    if not path.exists():
        data = _report_or_404(reports_mod.recreate, report_id, scope)
        return Response(
            content=data, media_type="application/pdf",
            headers={
                "Cache-Control": "private, no-store",
                "Content-Disposition": f'attachment; filename="sanad-report-{report_id}-recreated.pdf"',
            },
        )
    # private, no-store - NOT the max-age page images use. A page image is a
    # fragment; this is the assembled evidence with quoted client text in it.
    # The download name is the server-assigned id, never the question.
    return FileResponse(
        path, media_type="application/pdf",
        filename=f"sanad-report-{report_id}.pdf",
        headers={"Cache-Control": "private, no-store"},
    )


# ------------------------------------------------------- engineering reviews

@app.post("/api/reviews/templates", response_model=schemas.ReviewTemplate,
          responses={**schemas.ERRORS_401, **schemas.ERRORS_422})
def create_review_template(
    body: schemas.ReviewTemplateCreate,
    scope: access.AccessScope = Depends(access.current_scope),
    _actor: dict | None = Depends(admin_mod.current_admin),
):
    """Register a client-approved review template; versions never overwrite.

    THE ADMIN CAPABILITY IS REQUIRED: a template governs every reviewer's
    checklist, not only the author's.
    """
    _require_identity_to_write(scope)
    return review_mod.create_template(body.model_dump(), created_by=scope.user_id)


@app.post("/api/reviews/baseline-rules", response_model=schemas.ReviewBaselineRule,
          responses=schemas.ERRORS_401)
def create_review_baseline_rule(body: schemas.ReviewBaselineRuleCreate,
                                scope: access.AccessScope = Depends(access.current_scope),
                                _actor: dict | None = Depends(admin_mod.current_admin)):
    # GLOBAL SETTING: the admin capability, via the same gate the admin surface
    # uses (404 to a non-admin). Identity alone let any signed-in engineer
    # change it for everyone (audit 2026-09-30).
    _require_identity_to_write(scope)
    payload = body.model_dump()
    return review_mod.create_baseline_rule(payload)


@app.patch("/api/reviews/baseline-rules/{rule_id}", response_model=schemas.ReviewBaselineRule,
           responses=schemas.ERRORS_404)
def update_review_baseline_rule(rule_id: str, body: schemas.ReviewBaselineRuleCreate,
                                scope: access.AccessScope = Depends(access.current_scope),
                                _actor: dict | None = Depends(admin_mod.current_admin)):
    # GLOBAL SETTING: the admin capability, via the same gate the admin surface
    # uses (404 to a non-admin). Identity alone let any signed-in engineer
    # change it for everyone (audit 2026-09-30).
    _require_identity_to_write(scope)
    item = review_mod.update_baseline_rule(rule_id, body.model_dump())
    if item is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(errors.NOT_FOUND, "baseline rule not found"))
    return item


@app.get("/api/reviews/baseline-selection/{document_id}",
         response_model=schemas.ReviewBaselineSelection,
         responses=schemas.ERRORS_404)
def select_review_baseline(document_id: str, scope: access.AccessScope = Depends(access.current_scope)):
    require_document(document_id, scope)
    selection = review_mod.auto_select_baseline(
        document_id, allowed_document_ids=scope.allowed_document_ids)
    if selection is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(errors.NOT_FOUND, "no configured baseline matches"))
    return selection


@app.post("/api/reviews/report", response_class=FileResponse,
          responses={**schemas.ERRORS_401, **schemas.ERRORS_404,
                     200: {"content": {"application/pdf": {}},
                           "description": "Engineering review PDF"}})
def export_review_report(
    body: schemas.ReviewReportRequest,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Export a document's evidence-linked review record as a PDF."""
    _require_identity_to_write(scope)
    require_document(body.document_id, scope)
    gate = readable_refs_mod.paper_gate(scope, body.document_id)
    if gate:  # rule 5, the run gate: the record holds findings of a run that used a book this caller cannot open
        raise HTTPException(status_code=403, detail=errors.safe_error(
            errors.RULE_BOOK_NOT_READABLE, readable_refs_mod.gate_line(gate)))
    try:
        path = review_mod.render_report(
            body.document_id, allowed_document_ids=scope.allowed_document_ids)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "review document not found")) from None
    return FileResponse(path, media_type="application/pdf",
                        filename=f"engineering-review-{body.document_id}.pdf",
                        headers={"Cache-Control": "private, no-store"})

def _document_scope(allowed_document_ids) -> tuple[str, list[str]]:
    """A WHERE clause restricting documents to the caller's grants.

    An EMPTY grant set is `1 = 0`, never "no restriction" - the
    deliverables.py defect this codebase keeps re-checking for.
    """
    if not allowed_document_ids:
        return " WHERE 1 = 0", []
    marks = ",".join("?" for _ in allowed_document_ids)
    return f" WHERE d.id IN ({marks})", sorted(allowed_document_ids)


def _now_date() -> str:
    """Today, as the CRS prints it. The only date this system actually knows
    about an export is the day it was made."""
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _missing_references(submittal_id: str, allowed: frozenset[str]) -> list[str]:
    """Standards this submittal CITES that the library does not hold: the one
    answer in `export_status.missing_standards`, shared by the CRS gap rows,
    the Active Standards tile, the readiness strip and the review PDF."""
    return export_status_mod.missing_standards(submittal_id, allowed)


def _standards_change(run: dict, scope: access.AccessScope) -> dict | None:
    """Owner order 2e: WHY THE IN-SCOPE COUNT MOVED BETWEEN RUNS.

    The applicability decision is stored per run (`review_applicable_standards`),
    so the change is a diff against the previous COMPLETED run of the same
    submittal (a failed or cancelled run never chose its scope for good;
    order 124 item 9): which standards were added and which left, by name,
    under the caller's grants. None when there is no such run.
    """
    previous = connect().execute(  # a general review run (order 14) chose no standards: not a run to compare with
        "SELECT r.id FROM review_runs r WHERE r.submittal_document_id = ? AND r.id != ?"
        " AND r.status = 'completed' AND r.created_at < ?" + aim_review_store_mod.exclude(connect())
        + " ORDER BY r.created_at DESC LIMIT 1",
        (run["submittal_document_id"], run["id"], run.get("created_at") or "")).fetchone()
    if previous is None:
        return None

    def in_scope(run_id: str) -> dict[str, str]:
        return {r["standard_document_id"]: r["filename"] or r["standard_document_id"]
                for r in connect().execute(
                    "SELECT a.standard_document_id, d.filename FROM review_applicable_standards a"
                    " LEFT JOIN documents d ON d.id = a.standard_document_id"
                    " WHERE a.review_run_id = ? AND a.included = 1", (run_id,))
                if scope.may_read(r["standard_document_id"])}

    now, before = in_scope(run["id"]), in_scope(previous["id"])
    return {"previous_run_id": previous["id"],
            "added": sorted(now[k] for k in now.keys() - before.keys()),
            "removed": sorted(before[k] for k in before.keys() - now.keys())}


def _finding_counts(run_id: str) -> tuple[int, dict[str, int], list[str], int]:
    """`_run_summary`'s numbers: total (no-status included), per status, tags, AI drafts."""
    by_status: dict[str, int] = {}
    total = drafts = 0
    for row in connect().execute(
            f"SELECT compliance_status, {ai_check_drafts_mod.DRAFT_SQL} AS draft, COUNT(*) AS n FROM"
            " review_findings WHERE review_run_id = ? AND origin IS NOT 'clause_review' AND origin IS NOT 'spec_kit' GROUP BY compliance_status, draft", (run_id,)):
        total += row["n"]
        if (status := row["compliance_status"]) is not None:
            by_status[status] = by_status.get(status, 0) + row["n"]
        elif row["draft"]:
            drafts += row["n"]
    tags = [
        row["equipment_tag"] for row in connect().execute(
            "SELECT DISTINCT equipment_tag FROM review_findings"
            " WHERE review_run_id = ? AND equipment_tag IS NOT NULL"
            " ORDER BY equipment_tag", (run_id,))
    ]
    by_status = submittal_review_mod.presence_check.with_stated_apart(run_id, by_status)
    return total, by_status, tags, drafts


def _run_summary(run: dict, scope: access.AccessScope) -> dict:
    """One review run as every screen shows it.

    ONE DEFINITION OF "HOW MANY FINDINGS, OF WHAT": the runs list, the dashboard
    and the code-decision response all return this shape.

    COUNTED IN SQL. Loading every finding to count them read 1,580 rows per
    run - fourteen thousand across nine runs - to produce six numbers, and
    the list spent seconds on it before rendering. The run is already scoped
    by its caller, so these aggregates inherit that scope.

    NOTHING ASKED TWICE (order 109): the list took 17-36 s for 57 runs. One
    grouped count gives both the total and the per-status counts; the run row
    the caller already holds is handed to `run_outcome` and `ai_check_status`
    instead of each reading it again; the plain sentence and the AI-check
    status are computed once.
    """
    findings_total, by_status, tags, drafts = _finding_counts(run["id"])
    job = review_jobs_mod.job_for_run(run["id"])
    outcome = comparison_mod.run_outcome(
        run["id"], allowed_document_ids=scope.allowed_document_ids, run=run) or {}
    plain_reason, plain_details = clause_coverage_mod.plain_outcome(outcome, run["id"])
    shown_code, code_note = review_code_proposal_mod.run_level(outcome.get("recommended_code"))
    ai_check = ai_engineering_check_mod.ai_check_status(
        run["id"], allowed_document_ids=scope.allowed_document_ids, run=run)
    document = connect().execute(
        f"SELECT {document_names_mod.shown_sql('')} AS filename FROM documents WHERE id = ?",
        (run["submittal_document_id"],)).fetchone()
    return {
        "review_run_id": run["id"],
        "submittal_document_id": run["submittal_document_id"],
        "submittal_filename": document["filename"] if document else None,
        "equipment_tags": tags,
        "status": run.get("status") or "pending",
        "created_at": run.get("created_at"),
        "completed_at": run.get("completed_at"),
        "standards_in_scope": connect().execute(
            "SELECT COUNT(*) AS n FROM review_applicable_standards"
            " WHERE review_run_id = ? AND included = 1",
            (run["id"],)).fetchone()["n"],
        "findings_total": findings_total,
        "by_status": by_status,
        "ai_observations": drafts,
        # Order 14: one run cannot read the paper's list, so an approving code is never shown here (`review_code_proposal.run_level`).
        "recommended_code": shown_code,
        "recommended_code_note": code_note,
        # 2g: plain words for the engineer; the technical sentence under "Details".
        # A run stored before 2g gets its plain sentence from the same counts.
        "recommended_reason": None if code_note else plain_reason,
        "recommended_details": plain_details,
        # The client's configured code labels, in policy order, so the screen
        # offers exactly the labels `record_engineer_code` accepts.
        "review_codes": list(comparison_mod.review_codes()),
        "failure_reason": outcome.get("error"),
        # THE ENGINEER'S DECISION BESIDE THE MACHINE'S, never instead of it.
        "engineer_final_code": run.get("engineer_final_code"),
        "override_reason": run.get("override_reason"),
        "decided_by": run.get("decided_by"),
        # THE NAME A READER RECOGNISES, from the run's own join (no lookup per row);
        # null, rendered as nothing, when the user row is gone (ON DELETE SET NULL).
        "decided_by_name": run.get("decided_by_name"),
        "decided_at": run.get("decided_at"),
        "completeness": outcome.get("completeness"),
        "page_coverage": outcome.get("page_coverage"),
        "unread_pages": page_ledger_mod.run_unread_pages_of(outcome),  # order 127
        "table_values_not_compared": outcome.get("table_values_not_compared") or [],
        "requirements_not_applied": outcome.get("requirements_not_applied") or [],
        "requirement_split": (outcome.get("requirement_split")
                              or requirement_split_mod.from_counts(outcome.get("unchecked_counts"))),
        # PF4 (#884): the clause coverage the run stored; null on an older run, never 0.
        "clause_coverage": outcome.get("clause_coverage"),
        "applicability": outcome.get("applicability"),
        # P3: the background job running this review - progress and cancel.
        "job": job,
        # 2e: which standards came into or left scope since the previous run.
        "standards_change": _standards_change(run, scope),
        # 2026-09-27: the AI engineering check's own outcome for this run -
        # null when it never ran (off, or the Claude lane is off), and NEVER
        # silent when it did: a truncated or budget-refused reply is a fact
        # on the run, with the plain-English boundary sentence a reviewer
        # reads directly (`ai_engineering_check._plain_status`).
        "ai_check_status": ai_check,
        # #633: the web standards check's own outcome, same rule.
        "web_check_status": _json_column(run.get("web_check_status")),
        # #633: findings written before a failed run stopped are PARTIAL.
        "partial_findings": outcome.get("partial_findings") or 0,
        # Order 95 piece 3: the inbox's "Signed"; null when nothing was issued.
        "crs_issued_at": crs_issue_mod.last_issued_at(run["id"]),
        # #845: the AI numbers, each with its denominator - stored data, no model call.
        "ai_numbers": _ai_numbers(run, scope, outcome, ai_check=ai_check),
    }


_UNREAD = object()


def _ai_numbers(run: dict, scope: access.AccessScope, outcome: dict | None,
                *, ai_check=_UNREAD) -> dict | None:
    """#845: the run's four AI steps as `ai_numbers.for_run` reads them from
    what the run stored. None when the run holds no record of any of them.
    `ai_check`: the run's `ai_check_status` when the caller already read it
    (order 109; None is a real answer, "never ran"); omitted, it is read here."""
    if ai_check is _UNREAD:
        ai_check = ai_engineering_check_mod.ai_check_status(
            run["id"], allowed_document_ids=scope.allowed_document_ids, run=run)
    return ai_numbers_mod.for_run(outcome, ai_check, crs_wording_mod.summary_of(run["id"]))


def _json_column(raw) -> dict | None:
    """A JSON object stored in a TEXT column, or None (never ran, or malformed)."""
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


@app.post("/api/reviews/runs/{review_run_id}/code",
          response_model=schemas.ReviewRunSummary,
          responses={**schemas.ERRORS_401, **schemas.ERRORS_404,
                     **schemas.ERRORS_422})
def decide_review_code(
    review_run_id: str,
    body: schemas.ReviewCodeDecision,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """The engineer's FINAL review code for a run.

    SECTION 15: the AI performs the review and recommends a code; the
    engineer's final action is governance, not the initial review. Both are
    stored - the recommendation is untouched here - so a screen can show what
    the machine said beside what the engineer decided.

    A reason is REQUIRED when the two differ. That rule lives in
    `comparison.record_engineer_code` and is enforced there rather than in
    this signature, because a client that simply omitted the field would
    otherwise be deciding whether the rule applied to it.

    AN ENGINEER'S ROUTE, NOT AN ADMIN'S. This depended on
    `admin.current_admin` for the audit actor alone, and that dependency is a
    gate: every non-admin engineer got its silent 404, so the screen said
    "not found" about a run it had just listed. Found by signing in as an
    ordinary engineer and pressing the button.
    """
    _require_identity_to_write(scope)
    actor = _actor_from_scope(scope)
    reject_unknown_params(request, set())
    found = submittal_review_mod.get_review_run(
        review_run_id, allowed_document_ids=scope.allowed_document_ids)
    if found is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no review run with that id"))
    # Order 14: an approving code while points of the paper are still to decide needs a typed reason (the engineer signs; he says why).
    from . import review_points_service
    left, of = review_points_service.undecided(found["submittal_document_id"], scope)
    if refusal := review_code_proposal_mod.open_code_refusal(body.code, body.override_reason, left, of):
        raise HTTPException(status_code=422, detail=errors.safe_error(errors.INVALID_PARAMETER, refusal))
    try:
        comparison_mod.record_engineer_code(
            review_run_id, code=body.code, reviewer=scope.user_id,
            override_reason=body.override_reason,
            allowed_document_ids=scope.allowed_document_ids, actor=actor)
    except comparison_mod.ComparisonError as exc:
        raise HTTPException(status_code=422, detail=errors.safe_error(
            errors.INVALID_PARAMETER, str(exc))) from exc
    # The final code is the moment a sheet can be issued: every comment an
    # engineer has confirmed must carry its permanent number by then.
    review_code_proposal_mod.remember_open(review_run_id, body.code, left, of)
    _mint_crs_numbers(review_run_id, scope)
    run = submittal_review_mod.get_review_run(
        review_run_id, allowed_document_ids=scope.allowed_document_ids)
    return _run_summary(run, scope)


@app.get("/api/reviews/dashboard", response_model=schemas.ReviewDashboard,
         responses=schemas.ERRORS_422)
def review_dashboard(
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """The four cards of master plan section 20, under the caller's grants.

    COUNTED IN SQL OVER THE SCOPED SET, never by loading rows to count them -
    the runs list learned that the hard way when counting 14,000 findings in
    Python made the page unusable.
    """
    reject_unknown_params(request, set())
    return review_dashboard_figures(scope)


def _newest_reviews(allowed: frozenset[str] | None) -> tuple[list[dict], Any]:
    """(every run of the earlier method, the newest review of each paper whichever method made it): the ONE home of "waits for a signature"."""
    # THE NEWEST REVIEW OF EACH PAPER, whichever method made it (V2 audit: 87 runs over 5 papers made "82 awaiting a decision" read as
    # 82 open jobs; order 14: a general review is counted too, a signed one is done). `list_review_runs` is newest first. Earlier
    # runs stay readable in the review list; they are not counted on these cards.
    runs = submittal_review_mod.list_review_runs(allowed_document_ids=allowed)
    seen_papers, old_latest = set(), []
    for run in runs:
        if run["submittal_document_id"] not in seen_papers:
            seen_papers.add(run["submittal_document_id"])
            old_latest.append(run)
    return runs, aim_review_dashboard_mod.newest(connect(), allowed, old_latest, len(runs))


def reviews_awaiting(scope: access.AccessScope) -> list[str]:
    """The papers whose newest review waits for a signature, without the Dashboard's other figures: those read the whole text of every submittal."""
    return _newest_reviews(scope.allowed_document_ids)[1].awaiting()


def review_dashboard_figures(scope: access.AccessScope) -> dict:
    """The dashboard's figures: the ONE home, read by the route above and by the management report (no second calculation)."""
    allowed = scope.allowed_document_ids
    where, args = _document_scope(allowed)

    submittals = [
        row["id"] for row in connect().execute(
            "SELECT d.id FROM documents d JOIN document_classification c"
            " ON c.document_id = d.id" + where +
            " AND c.document_role = 'CONTRACTOR_SUBMITTAL'", args)
    ]
    once, once_args = _document_scope(document_copies.without_copies(connect(), allowed))  # a paper held twice counts once
    standards_available = connect().execute(
        "SELECT COUNT(*) AS n FROM documents d JOIN document_classification c"
        " ON c.document_id = d.id" + once +
        " AND c.document_role = 'COMPANY_STANDARD'", once_args).fetchone()["n"]

    runs, newest = _newest_reviews(allowed)
    reviewed = {run["submittal_document_id"] for run in runs
                if (run.get("status") or "") == "completed"}
    reviewed |= {g["submittal_document_id"] for g in newest.general if g["status"] == "completed"}
    runs = newest.old  # the papers whose newest review is the earlier method keep the earlier method's counts
    running = sum(1 for run in runs if (run.get("status") or "") == "running") + newest.running_general()
    awaiting = newest.awaiting()

    # NEEDS ATTENTION, AND IT SAYS WHY. A bare tile reading "3" is a number a
    # reader has to trust; the breakdown is what makes it checkable.
    reasons: dict[str, int] = {}
    for run in runs:
        outcome = comparison_mod.run_outcome(
            run["id"], allowed_document_ids=allowed) or {}
        code = run.get("engineer_final_code") or outcome.get("recommended_code")
        if (run.get("status") or "") == "failed":
            reasons["the run failed"] = reasons.get("the run failed", 0) + 1
        # BY ROLE, not by label: the labels are the client's to configure
        # (reference/review_codes.json, CRS quick wins 2026-09-27).
        elif comparison_mod.code_role(code) == "revise_and_resubmit":
            reasons["rejected"] = reasons.get("rejected", 0) + 1
        elif comparison_mod.code_role(code) == "manual_review":
            key = "not enough was read to recommend a code"
            reasons[key] = reasons.get(key, 0) + 1

    # WHAT THE SUBMITTALS CITE THAT THE LIBRARY DOES NOT HOLD. Read from the
    # submittals' own chunk text, which is two documents here, rather than by
    # re-running the applicability selection for a tile.
    referenced: set[str] = set()
    missing: set[str] = set()
    if submittals:
        library = applicability_mod._library(allowed)
        for document_id in submittals:
            text = " ".join(
                row["text"] or "" for row in connect().execute(
                    "SELECT text FROM chunks WHERE document_id = ?",
                    (document_id,)))
            names = applicability_mod.rule_names(datasheets_mod.referenced_standards(text))
            # THE SAME RULE THE CRS USES, from its one home. This inline copy
            # compared identifiers against document ids and reported every
            # cited standard missing: the tile read "21 of 21 cited standards
            # are not in the library" from phase 6 until this line.
            for name in names:
                referenced.add(applicability_mod.normalise_identifier(name))
            for name in applicability_mod.missing_references(library, names):
                missing.add(applicability_mod.normalise_identifier(name))

    for reason, count in newest.reasons().items():
        reasons[reason] = reasons.get(reason, 0) + count
    recent = [_run_summary(item, scope) if kind == "old" else item for kind, item in newest.ordered[:5]]
    gated = readable_refs_mod.run_hidden(scope, [r["review_run_id"] for r in recent])  # rule 5, the run gate
    recent = [readable_refs_mod.gated_row(r, gated[r["review_run_id"]]) if r["review_run_id"] in gated else r for r in recent]
    return {
        "submittals_total": len(submittals),
        "submittals_awaiting_review": sum(
            1 for document_id in submittals if document_id not in reviewed),
        "standards_available": standards_available,
        "standards_referenced_total": len(referenced),
        "standards_referenced_missing": len(missing),
        "reviews_running": running,
        "reviews_awaiting_decision": len(awaiting),
        "awaiting_document_ids": awaiting,
        "reviews_signed": newest.signed_general(),
        "reviews_total": len(newest.ordered),
        "papers_with_a_review": len(newest.ordered),
        "earlier_runs_not_counted": newest.all_runs - len(newest.ordered),
        "needs_attention": sum(reasons.values()),
        "needs_attention_reasons": reasons,
        "recent": recent,
    }


@app.get("/api/reviews/runs/{review_run_id}/trace", response_model=schemas.ReviewTrace,
         responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def review_run_trace(
    review_run_id: str,
    request: Request,
    download: bool = Query(False, description="as a JSON file to save (the internal trace export)"),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """#791 parts 1-3: the run step by step - read, clean, equipment,
    standards, checklist, rules, decide, coverage, CRS, code - each with its
    status, counts, items and timing, and the run's AI use. The stored trace
    only for a caller who may read every document it names; any other reader
    of the run gets the steps built now under their own access. A run the
    caller may not read is 404. Read only. `download=true` returns the same
    as a file (internal: it carries document values; never for the contractor)."""
    reject_unknown_params(request, {"download"})
    trace = review_trace_mod.for_caller(review_run_id, scope)
    if trace is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no review run with that id"))
    trace = {k: v for k, v in trace.items() if k != "document_ids"}
    if download:
        return Response(content=json.dumps(trace, indent=2), media_type="application/json",
                        headers={"Content-Disposition":
                                 f'attachment; filename="review-trace-{review_run_id}.json"'})
    return trace


@app.get("/api/reviews/feedback", response_model=schemas.EngineerFeedback,
         responses=schemas.ERRORS_422)
def review_feedback(
    request: Request,
    since: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}",
                              description="only findings created on or after this ISO date"),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """R26 step 10: engineers' accept / edit / reject decisions on review
    findings, per standard and per rule, with the rules engineers keep
    rejecting listed as candidates for a checklist or guard change. Read only;
    only the findings of documents the caller may read are counted, and a
    standard they may not read is not named. Nothing changes automatically."""
    reject_unknown_params(request, {"since"})
    return engineer_feedback_mod.report(
        allowed_document_ids=scope.allowed_document_ids, since=since,
        exclude_run_ids=readable_refs_mod.gated_runs(scope))


@app.get("/api/reviews/runs/{review_run_id}/ai-numbers",
         response_model=schemas.ReviewAiNumbers,
         responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def review_run_ai_numbers(
    review_run_id: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """#845: the run's AI numbers - the AI reader, the AI matcher, the AI
    engineering check and the AI wording - each with its denominator and
    "local model" or "cloud model", read from what the run stored. No model is
    called. A step with no record is null (shown as nothing, never 0). A run
    the caller may not read is 404. Read only."""
    reject_unknown_params(request, set())
    run = submittal_review_mod.get_review_run(
        review_run_id, allowed_document_ids=scope.allowed_document_ids)
    if run is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no review run with that id"))
    outcome = comparison_mod.run_outcome(
        review_run_id, allowed_document_ids=scope.allowed_document_ids)
    steps = _ai_numbers(run, scope, outcome) or {}
    return {"review_run_id": review_run_id,
            **{k: steps.get(k) for k in ("reader", "matcher", "engineering_check", "wording",
                                         "clause_checks")}}


@app.post("/api/reviews/run", response_model=schemas.ReviewRunSummary,
          responses={**schemas.ERRORS_401, **schemas.ERRORS_404,
                     **schemas.ERRORS_422})
def start_review_run(
    body: schemas.ReviewRunRequest,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
    actor: dict | None = Depends(admin_mod.current_admin),
):
    """Select the applicable standards and compare, for one submittal.

    ADMIN-GATED, like queueing a standard for extraction: this writes findings
    that an engineer will act on, and it re-runs the selection that decides
    which standards were even considered.

    ONE RUN AT A TIME PER DOCUMENT. A second concurrent run over the same
    submittal would have both writing findings into the same table for the
    same document, and `replace=True` deletes the other's work mid-flight. The
    refusal names the run already going rather than silently queueing behind
    it.
    """
    _require_identity_to_write(scope)
    reject_unknown_params(request, set())
    document_id = body.submittal_document_id
    require_document(document_id, scope)
    from . import review_engine_start

    blocked = review_engine_start.legacy_start_blocked(connect(), document_id, scope.allowed_document_ids)
    if blocked:  # no list was shown and the Claude lane is open: the review page's start step is the way
        raise HTTPException(status_code=409, detail=errors.safe_error(errors.INVALID_PARAMETER, blocked))
    # P3: QUEUED, NOT RUN HERE. The run and its job are created together under
    # one write lock (no second active review of this submittal), and the
    # worker runs it under THIS caller's grants. The response is the queued
    # run with its job, so the screen can show progress and offer cancel.
    try:
        run_id, _job_id = review_jobs_mod.enqueue(
            document_id, allowed_document_ids=scope.allowed_document_ids,
            requested_by=scope.user_id)
    except review_jobs_mod.ReviewAlreadyActive as exc:
        raise HTTPException(status_code=409, detail=errors.safe_error(
            errors.INVALID_PARAMETER,
            f"a review of this submittal is already queued or running ({exc.args[0]})")) from exc
    return _run_summary(submittal_review_mod.get_review_run(
        run_id, allowed_document_ids=scope.allowed_document_ids), scope)


#: V1b: the page `GET /api/reviews/findings` returns when no limit is asked for. It used to be every finding (357 MB on one copy).
FINDINGS_DEFAULT_PAGE_SIZE = 200


@app.get("/api/reviews/findings", response_model=schemas.ReviewFindingList,
         responses=schemas.ERRORS_422)
def list_review_findings(
    request: Request,
    document_id: str | None = Query(None),
    status: schemas.ReviewStatus | None = Query(None),
    review_run_id: str | None = Query(
        None, description="only this comparison run's findings"),
    limit: int = Query(FINDINGS_DEFAULT_PAGE_SIZE, ge=1, le=1000,
                       description="page size (default 200, most severe first); `total` says how many there are, so a caller that needs every finding pages"),
    offset: int = Query(0, ge=0),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """List review findings only for documents the caller may read, or one
    page of them with `total` as its denominator (order 117 item 5).

    `review_run_id` NARROWS, IT DOES NOT WIDEN. The document scope is applied
    exactly as before and independently: a run id belonging to a submittal the
    caller cannot read returns nothing, rather than becoming a way to reach
    findings the grant tables withhold. That is CLAUDE.md rule 5's shape - a
    filter may only ever intersect with what a caller may already see.
    """
    reject_unknown_params(request, {"document_id", "status", "review_run_id", "limit", "offset"})
    if document_id is not None:
        require_document(document_id, scope)
    where = {"document_id": document_id, "status": status, "review_run_id": review_run_id,
             "allowed_document_ids": scope.allowed_document_ids,
             # rule 5, the run gate: findings of a run that used a book this caller cannot open are left out
             "exclude_run_ids": readable_refs_mod.gated_runs(scope)}
    findings = review_mod.list_findings(**where, limit=limit, offset=offset)
    total = len(findings) if len(findings) < limit and not offset else finding_query.count_findings(**where)
    hidden = (finding_query.count_findings(**{**where, "exclude_run_ids": ()}) - finding_query.count_findings(**where)
              if where["exclude_run_ids"] else 0)
    return {"findings": findings, "total": total, "limit": limit, "offset": offset,
            "not_shown": hidden or None, "not_shown_line": readable_refs_mod.findings_line(hidden)}


@app.post("/api/reviews/findings", response_model=schemas.ReviewFinding,
          responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_422})
def create_review_finding(
    body: schemas.ReviewFindingCreate,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Persist a cited AI finding for human engineering workflow."""
    _require_identity_to_write(scope)
    require_document(body.document_id, scope)
    if body.baseline_document_id:
        require_document(body.baseline_document_id, scope)
    if body.owner_user_id and not scope.unrestricted and not scope.is_admin and body.owner_user_id != scope.user_id:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "review owner not found"))
    return review_mod.create(body.model_dump(), created_by=scope.user_id)


@app.patch("/api/reviews/findings/{finding_id}", response_model=schemas.ReviewFinding,
           responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_422})
def update_review_finding(
    finding_id: str,
    body: schemas.ReviewFindingUpdate,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Update workflow fields without changing the original evidence."""
    _require_identity_to_write(scope)
    current = review_mod.get(finding_id)
    if current is None or not scope.may_read(current["document_id"]):
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no review finding with that id"))
    if body.owner_user_id and not scope.unrestricted and not scope.is_admin and body.owner_user_id != scope.user_id:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "review owner not found"))
    changes = body.model_dump(exclude_unset=True)
    # Owner order section 3: AN EDITED COMMENT IS THE ENGINEER'S, so saving
    # it confirms it - and a confirmed finding survives a re-run, where an
    # unconfirmed edit would silently vanish with the rest.
    if changes.get("engineer_comment"):
        changes["confirmed"] = True
    # CONFIRMATION IS THE CALLER'S OWN: `confirmed` is a flag on the body; the NAME comes from
    # the authenticated scope, never the client (a confirmation attributable to someone else is
    # worth nothing). An anonymous caller was already refused by `_require_identity_to_write`.
    if changes.pop("confirmed", None):
        if scope.user_id is None:
            # AN ANONYMOUS CONFIRMATION IS NOT ONE: `review.update` drops a None, so a 200 would
            # record nothing and the engineer would believe the pairing was signed for.
            raise HTTPException(status_code=401, detail=errors.safe_error(
                errors.UNAUTHENTICATED,
                "a confirmation must name the engineer who made it"))
        changes["confirmed_by"] = scope.user_id
        changes["confirmed_at"] = review_mod.now_iso()
    # B10: AN APPROVAL OR DISPOSITION IS THE CALLER'S OWN, never read from the body.
    if changes.get("approval_status") in ("accepted", "rejected") or changes.get("disposition"):
        if scope.user_id is None:
            raise HTTPException(status_code=401, detail=errors.safe_error(
                errors.UNAUTHENTICATED,
                "an approval must name the engineer who made it"))
        changes["approved_by"] = scope.user_id
        changes["approved_at"] = review_mod.now_iso()
    try:  # #962: a rejection of a finding of a run keeps a reason
        crs_issue_mod.reject_with_reason(current, changes, scope.user_id)
    except crs_issue_mod.IssueError as exc:
        raise HTTPException(
            status_code=422,
            detail=errors.safe_error(errors.INVALID_PARAMETER, str(exc)),
        ) from exc
    updated = review_mod.update(finding_id, changes, actor_user_id=scope.user_id)
    if updated is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no review finding with that id"))
    # A confirmed, accepted or re-worded comment gets its permanent CRS number now, not at export.
    _mint_crs_numbers(current.get("review_run_id"), scope)
    # r2 S2: the reply is a read of the finding too.
    review_mod.withhold_unreadable_standards([updated], scope.allowed_document_ids)
    return updated


@app.post("/api/reviews/pairs/reject", response_model=schemas.PairRejection,
          responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_422})
def reject_review_pair(
    body: schemas.PairRejectionCreate,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Refuse a pairing so no future run proposes it again.

    THE CORRECTION AN ENGINEER MAKES MOST OFTEN. A matcher - containment or
    model - pairs a clause with the wrong field; without this the same wrong
    pairing returns on every re-run and the engineer learns that correcting
    the machine achieves nothing.

    Scoped exactly like `GET /api/reviews/findings`. A caller who may not read
    the finding gets the same 404 as one asking about a finding that does not
    exist, because a different answer would confirm it does.
    """
    _require_identity_to_write(scope)
    try:
        rejection = comparison_mod.reject_pair_for_finding(
            body.finding_id, rejected_by=scope.user_id,
            reason=body.reason or None,
            allowed_document_ids=scope.allowed_document_ids)
    except comparison_mod.ComparisonError as exc:
        raise HTTPException(status_code=422, detail=errors.safe_error(
            errors.INVALID_PARAMETER, str(exc))) from exc
    if rejection is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no review finding with that id"))
    return rejection


@app.get("/api/reviews/findings/{finding_id}/history",
         response_model=schemas.ReviewFindingEventList,
         responses=schemas.ERRORS_404)
def review_finding_history(
    finding_id: str,
    limit: int | None = paging_mod.limit_param(),
    offset: int = paging_mod.offset_param(),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Return the immutable response/approval/disposition audit trail."""
    current = review_mod.get(finding_id)
    if current is None or not scope.may_read(current["document_id"]):
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no review finding with that id"))
    return paging_mod.page_body("events", review_mod.history(finding_id), limit, offset)


def _finding_for_evidence(finding_id: str, scope: access.AccessScope) -> dict:
    current = review_mod.get(finding_id)
    if current is None or not scope.may_read(current["document_id"]):
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no review finding with that id"))
    return current


@app.get("/api/reviews/findings/{finding_id}/evidence",
         response_model=scan_quality.FindingEvidenceScanned,
         responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def review_finding_evidence(
    finding_id: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """#785: for each side of a finding, the document and page the side-by-
    side view shows and what kind of box is drawn on it (or why the side
    cannot be shown). Same resolution as the evidence image. Read only."""
    reject_unknown_params(request, set())
    current = _finding_for_evidence(finding_id, scope)
    return scan_quality.evidence_response(finding_id, current, scope, evidence_boxes_mod.side)


@app.get("/api/reviews/findings/{finding_id}/evidence-image",
         response_class=FileResponse,
         responses={200: {"content": {"image/png": {}}, "description": "Cited page"},
                    **schemas.ERRORS_404, **schemas.ERRORS_422})
def review_finding_evidence_image(
    finding_id: str,
    request: Request,
    side: str = Query(..., pattern="^(submittal|standard)$"),
    dpi: int = Query(150, ge=50, le=300),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """The page one side of a finding cites, with the finding's own stored
    text boxed on it (R21 side-by-side view, #508).

    THE TEXT NEVER TRAVELS IN THE URL: the finding is looked up by id and its
    stored text is located on its page by `highlight.locate` - only shorter
    pieces of the same text, never a looser match. #785: when the quote cannot
    be placed, the submittal side falls back to the value's stored position,
    the fact's source line, the value when it occurs once on the page, then
    the field's label; a checklist row's standard side is the clause's page in
    the held standard. When nothing can be placed the page comes back WITHOUT
    a box and `X-Answer-Located: 0` says so; `X-Evidence-Box` names the kind
    of box drawn. One box in the wrong place and no box is trusted again.

    Access: the finding follows its submittal's grant, and the standard side
    also needs the standard's own grant - 404 either way, like every route.
    """
    reject_unknown_params(request, {"side", "dpi"})
    current = _finding_for_evidence(finding_id, scope)
    found = evidence_boxes_mod.side(current, side, scope)
    if found["document"] is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, found["reason"]))
    doc, page_no, rects = found["document"], found["page"], found["rects"]
    try:
        path = pageimage_mod.render_page_with_highlight(doc, page_no, rects, dpi=dpi)
    except pageimage_mod.PageOutOfRange as e:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, str(e), document_id=doc["id"])) from None
    return FileResponse(path, media_type="image/png", headers={
        "Cache-Control": "private, max-age=3600",
        "X-Answer-Located": "1" if rects else "0",
        "X-Evidence-Box": found["box"] or "none",
        "X-Evidence-Page": str(page_no),
    })


# ------------------------------------------------------------- deliverables / WBS


#: order 117 item 5: the structured search's default page (its old silent cap)
STRUCTURED_SEARCH_PAGE = 100


@app.get("/api/search/structured", response_model=schemas.StructuredSearchList)
def structured_search(q: str, kind: str | None = None,
                      limit: int = Query(STRUCTURED_SEARCH_PAGE, ge=1, le=1000,
                                         description="page size; 100 when omitted"),
                      offset: int = paging_mod.offset_param(),
                      scope: access.AccessScope = Depends(access.current_scope)):
    if kind not in {None, "deliverable", "finding", "risk", "stakeholder"}:
        raise HTTPException(status_code=422, detail="unsupported structured-search kind")
    # B42: `is_admin` is already "unrestricted or holds the admin capability",
    # the same test `owns_conversation` applies to a row with no owner - so the
    # unowned rule is stated once, in access.py, and read from there.
    # The old silent cap of 100 stays the default page, now with `total`
    # saying how many matched, so the screens get what they got before.
    return paging_mod.page_body("results", structured_search_mod.search(
        q, kind=kind, allowed_document_ids=scope.allowed_document_ids,
        include_unowned=scope.is_admin, exclude_run_ids=readable_refs_mod.gated_runs(scope)), limit, offset)


@app.get("/api/risks", response_model=risks_mod.RiskList)
@dashboard_pool.heavy_route
def list_risks(risk_type: str | None = None, limit: int = Query(risks_mod.PAGE_SIZE, ge=1, le=risks_mod.MAX_PAGE_SIZE), offset: int = Query(0, ge=0),
               scope: access.AccessScope = Depends(access.current_scope)):
    if risk_type is not None and risk_type not in risks_mod.RISK_TYPES:
        raise HTTPException(status_code=422, detail="unsupported risk type")
    return risks_mod.list_page(risk_type=risk_type, allowed_document_ids=scope.allowed_document_ids, limit=limit, offset=offset)


@app.post("/api/risks/detect", response_model=schemas.RiskDetectionResult,
          responses={**schemas.ERRORS_404})
def detect_risks(_actor: dict | None = Depends(admin_mod.current_admin)):
    """Run automatic risk detection now. Admin only (404 to anyone else, the
    admin surface's convention). Single-flight; sends at most one digest."""
    return risks_mod.run_detection()


@app.get("/api/reviews/findings/{finding_id}/traceability", response_model=schemas.ReviewTraceability)
def finding_traceability(finding_id: str, scope: access.AccessScope = Depends(access.current_scope)):
    item = review_mod.traceability(finding_id, allowed_document_ids=scope.allowed_document_ids)
    if item is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(errors.NOT_FOUND, "no finding with that id"))
    return item


@app.post("/api/risks", response_model=risks_mod.Risk,
          responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_422})
def create_risk(body: schemas.RiskCreate, scope: access.AccessScope = Depends(access.current_scope)):
    """Record a risk. The same rules as every other writer (audit 2026-09-30):

    an identity is required, anything it points at must be readable by the
    caller (a risk on a hidden document, deliverable or source finding is a
    write into somebody else's record), and an ordinary user may only name themselves as
    owner. Length limits live on `schemas.RiskCreate`.
    """
    _require_identity_to_write(scope)
    if body.risk_type not in risks_mod.RISK_TYPES:
        raise HTTPException(status_code=422, detail="unsupported risk type")
    if body.document_id:
        require_document(body.document_id, scope)
    if body.deliverable_id:
        linked = deliverables_mod.get(body.deliverable_id)
        if linked is None or not _deliverable_visible(linked, scope):
            raise HTTPException(status_code=404, detail=errors.safe_error(
                errors.NOT_FOUND, "no deliverable with that id"))
    if body.source_finding_id:
        # The finding a risk cites is read with its document (audit leftover
        # 2026-09-30): one on a document the caller may not read answers the
        # same 404 as one that does not exist.
        source = review_mod.get(body.source_finding_id)
        if source is None or not scope.may_read(source["document_id"]):
            raise HTTPException(status_code=404, detail=errors.safe_error(
                errors.NOT_FOUND, "no finding with that id"))
    if body.owner_user_id and not scope.is_admin and body.owner_user_id != scope.user_id:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "risk owner not found"))
    return risks_mod.create(body.model_dump())


@app.post("/api/conversations", response_model=schemas.Conversation,
          responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def create_conversation(body: schemas.NewConversation | None = None,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Start a conversation, owned by the caller. Optionally scoped to one document."""
    _require_identity_to_write(scope)
    body = body or schemas.NewConversation()
    if body.document_id:
        require_document(body.document_id, scope)
    return chat_mod.create_conversation(
        title=body.title or "New conversation", document_id=body.document_id,
        owner_user_id=scope.user_id,
    )


@app.get("/api/conversations", response_model=schemas.ConversationList,
         responses=schemas.ERRORS_422)
def list_conversations(
    request: Request,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    offset: int = Query(0, ge=0),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """The CALLER'S recent conversations, most recently used first.

    Filtered on owner IN THE QUERY - page and `total` both - by the same rule
    `_require_owned_conversation` applies per row, spelled as a WHERE clause by
    `scope.conversation_filter()`. With no token this route returned every
    conversation in the system, question text included (#81); an unauthenticated
    caller now filters on owner None, which matches no row in SQL, and does not
    include the unowned. The admin capability does: the legacy NULL-owner rows
    are assigned to it.
    """
    reject_unknown_params(request, {"limit", "offset"})
    where = scope.conversation_filter()
    if where is None:
        return chat_mod.list_conversations(limit=limit, offset=offset)
    owner, include_unowned = where
    return chat_mod.list_conversations(limit=limit, offset=offset, owner=owner,
                                       include_unowned=include_unowned)


@app.get("/api/conversations/{conversation_id}", response_model=schemas.ConversationDetail,
         responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def get_conversation(conversation_id: str, request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """A conversation with every turn, including the passages behind each
    answer, so reopening it restores the citations rather than bare text."""
    reject_unknown_params(request, set())
    conversation = _require_owned_conversation(conversation_id, scope)
    return {"conversation": conversation, "messages": chat_mod.get_messages(
        conversation_id, allowed_document_ids=scope.allowed_document_ids, user_key=scope.user_id or "",
        analysis_open=lambda payload: chat_analyst.still_open(payload, user_id=scope.user_id, is_admin=scope.is_admin, readable=scope.readable_with_attachments))}


@app.delete("/api/conversations/{conversation_id}", response_model=schemas.DeletedConversation,
            responses={**schemas.ERRORS_400, **schemas.ERRORS_404, **schemas.ERRORS_422})
def delete_conversation(conversation_id: str, request: Request, confirm: bool = Query(False),
    scope: access.AccessScope = Depends(access.current_scope),
):
    # THIS ROUTE HAD NO SCOPE AT ALL (#80). An unauthenticated DELETE returned
    # 200, removed another user's conversation, and echoed its title back.
    # The ownership check runs BEFORE the confirm check, so an unowned id gets
    # the same 404 whether or not confirm=true was passed - a 400 "pass
    # confirm=true" on a hidden conversation would confirm it exists.
    reject_unknown_params(request, {"confirm"})
    conversation = _require_owned_conversation(conversation_id, scope)
    if not confirm:
        return JSONResponse(
            status_code=400,
            content={"detail": errors.safe_error(
                errors.CONFIRM_REQUIRED, "pass confirm=true to delete this conversation")},
        )
    messages = conversation["message_count"]
    chat_mod.delete_conversation(conversation_id)
    return {
        "deleted": conversation_id,
        # A conversation has a TITLE. This said "filename" because the
        # document-delete response shape was copied without renaming the
        # field, so a client reading it built a wrong model of what it had
        # deleted - and the mistake was invisible, because a conversation
        # title looks exactly as plausible under that key as a filename does.
        "title": conversation["title"],
        # No files_removed: a conversation deletes no files, and reporting a
        # truthful-looking 0 for a thing that never applies is how a field
        # stops meaning anything.
        "rows_removed": {"conversations": 1, "messages": messages},
    }


@app.get("/api/chat/models", response_model=schemas.ChatModels, responses=schemas.ERRORS_422)
def chat_models(request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    """What the composer's Model menu may offer: only engines that can run
    here, with the reason one cannot (never a key). Signed-in callers only."""
    reject_unknown_params(request, set())
    if not scope.unrestricted and not scope.user_id:
        raise HTTPException(status_code=401, detail=errors.safe_error(
            errors.UNAUTHENTICATED, "sign in to continue"))
    from . import chat_model, chat_web
    web_ok, web_why = chat_web.available()
    return {**chat_model.available_models(), "web_available": web_ok, "web_reason": web_why}


@app.post("/api/conversations/{conversation_id}/ask", response_model=schemas.AskResult,
          responses={**schemas.ERRORS_400, **schemas.ERRORS_404, **schemas.ERRORS_422})
def ask(conversation_id: str, body: schemas.AskRequest,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Ask inside a conversation, resolving follow-ups from earlier questions.

    Only previous USER questions inform the resolution. A previous ANSWER is
    never evidence and never reaches retrieval or the prompt.

    Set `explain_of` to upgrade an existing extract answer to Tier 2 rather
    than asking again - the reader pressing Explain is not asking a new
    question, and should not get a duplicate turn in their transcript.
    """
    _require_owned_conversation(conversation_id, scope)
    if body.document_id:
        require_document(body.document_id, scope)
    # An empty question is not a client error - it is somebody pressing enter.
    # It classifies as "empty" and gets the guidance reply, like any other
    # input that was never a document question.
    try:
        progress_mod.start(body.progress_id, owner=scope.user_id)
        # `finally`, so an answer that raises still closes its record rather
        # than leaving a client polling a stage that will never advance.
        try:
            from . import claude_host  # the Claude app's queue takes each person's questions in turn (fair per person)

            with claude_host.asking_person(scope.user_id):
                return chat_mod.ask(
                    conversation_id, body.question, tier=body.tier, document_id=body.document_id, limit=body.limit,
                    explain_of=body.explain_of, allowed_document_ids=scope.allowed_document_ids,
                    progress_id=body.progress_id, model=body.model, include_unowned_records=scope.is_admin,
                    document_ids=_picked_documents(body, scope), web=body.web,
                    query_attachment_ids=scope.query_attachment_ids,
                    asker_user_id=scope.user_id, asker_unrestricted=scope.unrestricted, query_id=body.query_id, analyst=body.analyst,
                )  # fmt: skip
        finally:
            progress_mod.finish(body.progress_id)
    except chat_mod.MessageNotFound:
        raise HTTPException(
            status_code=404,
            detail=errors.safe_error(
                errors.NOT_FOUND, "no answered message with that id in this conversation"),
        ) from None


def _picked_documents(body: schemas.AskRequest, scope: access.AccessScope) -> frozenset[str] | None:
    """The documents picked with "@ a document", each checked readable - a
    404 for one that is not, the same answer as for one that does not exist.
    `chat.ask` then intersects them with the caller's permission anyway."""
    if not body.document_ids:
        return None
    for document_id in body.document_ids:
        require_document(document_id, scope)
    return frozenset(body.document_ids)


def _chat_action_errors(fn):
    """chat_actions' refusals, as the API states them."""
    from . import chat_actions
    try:
        return fn()
    except chat_actions.NotFound:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no such answer or comment in this conversation")) from None
    except chat_actions.RunNotReadable as exc:
        raise HTTPException(status_code=403, detail=errors.safe_error(
            errors.RULE_BOOK_NOT_READABLE, str(exc))) from exc
    except (chat_actions.NothingToFile, chat_actions.UndoClosed) as exc:
        raise HTTPException(status_code=409, detail=errors.safe_error(
            errors.INVALID_PARAMETER, str(exc))) from exc


@app.post("/api/conversations/{conversation_id}/messages/{message_id}/feedback",
          response_model=schemas.ChatFeedback,
          responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_422})
def chat_feedback(conversation_id: str, message_id: str, body: schemas.ChatFeedbackRequest,
                  scope: access.AccessScope = Depends(access.current_scope)):
    """ "Was this right?" on one answer: the caller's own, replaced if they
    change their mind. Stored on this machine only."""
    from . import chat_actions
    _require_identity_to_write(scope)
    _require_owned_conversation(conversation_id, scope)
    return _chat_action_errors(lambda: chat_actions.set_feedback(
        conversation_id, message_id, user_key=scope.user_id or "",
        helpful=body.helpful, note=body.note))


@app.post("/api/conversations/{conversation_id}/messages/{message_id}/web-search",
          response_model=schemas.Message,
          responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_409,
                     **schemas.ERRORS_422})
def chat_web_search(conversation_id: str, message_id: str,
                    scope: access.AccessScope = Depends(access.current_scope)):
    """ "Search once": run the one web search a consent turn offered.

    Takes NO text from the client. The phrase sent is exactly the one the
    consent turn showed and stored, re-checked against the market lane's
    whitelist before it leaves (chat_web.search), claimed atomically so it
    runs once, sent through the market transport, audited like every market
    query, and answered as a new turn citing the web as the web."""
    from . import chat_web
    _require_identity_to_write(scope)
    _require_owned_conversation(conversation_id, scope)
    try:
        result, audit = chat_web.search(conversation_id, message_id,
                                        allowed_document_ids=scope.allowed_document_ids)
    except chat_web.NotFound:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no web question with that id in this conversation")) from None
    except chat_web.Refused as exc:
        raise HTTPException(status_code=409, detail=errors.safe_error(
            errors.INVALID_PARAMETER, str(exc))) from exc
    _record_market_audit(audit, scope)
    result["route"] = "web"
    chat_mod.chat_visual_blocks.finalize_result(result, [])  # the web cites no document: a block is "no source", AI-made
    result.update(chat_mod.chat_presentation.present(result))
    conn = connect()
    return chat_mod._insert_message(
        conn, conversation_id, role="assistant", text=result["answer"],
        answer_type=result["answer_type"], reason=None, payload=chat_mod._payload(result))


@app.post("/api/conversations/{conversation_id}/messages/{message_id}/comment",
          response_model=schemas.FiledComment,
          responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_409,
                     **schemas.ERRORS_422})
def file_chat_comment(conversation_id: str, message_id: str, body: schemas.FileCommentRequest,
                      scope: access.AccessScope = Depends(access.current_scope)):
    """ "Add to comment sheet": file a drafted comment, as the caller wrote or
    kept it, as a finding on the submittal the answer drew on. Only a person
    pressing the button files anything; the model never does."""
    from . import chat_actions
    _require_identity_to_write(scope)
    _require_owned_conversation(conversation_id, scope)
    filed = _chat_action_errors(lambda: chat_actions.file_comment(
        conversation_id, message_id, text=body.text, user_id=scope.user_id,
        allowed_document_ids=scope.allowed_document_ids))
    # An engineer's own comment: numbered the moment it is filed.
    _mint_crs_numbers((filed or {}).get("review_run_id"), scope)
    return filed


@app.delete("/api/conversations/{conversation_id}/messages/{message_id}/comment/{finding_id}",
            response_model=schemas.WithdrawnComment,
            responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_409,
                       **schemas.ERRORS_422})
def withdraw_chat_comment(conversation_id: str, message_id: str, finding_id: str,
                          scope: access.AccessScope = Depends(access.current_scope)):
    """Undo a filing - by the person who filed it, within minutes, while
    nobody has changed the finding. After that it is changed on the review."""
    from . import chat_actions
    _require_identity_to_write(scope)
    _require_owned_conversation(conversation_id, scope)
    return _chat_action_errors(lambda: chat_actions.withdraw_comment(
        conversation_id, message_id, finding_id, user_id=scope.user_id))


#: A pipeline stage, as the streamed step list shows it. "generating" is not
#: here: the model call announces itself (chat_model), because a general
#: answer never passes through the document pipeline's stages.
_STEP_LABELS = {
    "retrieving": "Searching your documents",
    "reranking": "Ranking the closest passages",
    "reading": "Reading the best sources",
}


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/api/conversations/{conversation_id}/ask/stream", response_class=StreamingResponse,
          responses={200: {"content": {"text/event-stream": {}},
                           "description": "turn, step, delta, sources, verification, notice, "
                                          "then done (the full answer) or error"},
                     **schemas.ERRORS_404, **schemas.ERRORS_422})
async def ask_stream(conversation_id: str, body: schemas.AskRequest, request: Request,
                     scope: access.AccessScope = Depends(access.current_scope)):
    """`ask`, streamed as Server-Sent Events (owner order 2026-09-26, 2e).

    THE SAME ANSWER as the non-streaming route - `chat.ask` builds it - with
    its progress, its text and its Stop visible while it is written. Events:
    `turn` {turn_id}, `step` {label, count, done}, `delta` {text} (a document
    sentence only once its quote verified - chat_stream), `sources`,
    `verification`, `notice` {text}, then `done` (the full AskResult) or
    `error`. A reader who closes the page stops the provider call too.
    """
    import asyncio
    import threading

    from . import chat_stream

    _require_owned_conversation(conversation_id, scope)
    if body.document_id:
        require_document(body.document_id, scope)
    picked = _picked_documents(body, scope)
    turn = chat_stream.open_turn(owner=scope.user_id, conversation_id=conversation_id)

    def work() -> None:
        token = chat_stream.bind(turn)
        progress_mod.start(turn.id, owner=scope.user_id)

        def on_stage(name, detail):
            if name in _STEP_LABELS:
                count = int(detail.split()[0]) if detail and detail.split()[0].isdigit() else None
                turn.emit("step", {"label": _STEP_LABELS[name], "count": count, "done": False})

        progress_mod.listen(turn.id, on_stage)
        try:
            result = chat_mod.ask(
                conversation_id, body.question, tier=body.tier, document_id=body.document_id,
                limit=body.limit, explain_of=body.explain_of,
                allowed_document_ids=scope.allowed_document_ids, progress_id=turn.id,
                model=body.model, include_unowned_records=scope.is_admin,
                document_ids=picked, web=body.web, query_attachment_ids=scope.query_attachment_ids,
                asker_user_id=scope.user_id, asker_unrestricted=scope.unrestricted, query_id=body.query_id, analyst=body.analyst)
            final = schemas.AskResult.model_validate(result).model_dump(mode="json")
            if final.get("sources"):
                turn.emit("sources", {"sources": final["sources"]})
            if final.get("verification"):
                turn.emit("verification", final["verification"])
            for notice in final.get("notices") or []:
                turn.emit("notice", {"text": notice})
            turn.emit("done", final)
        except chat_mod.MessageNotFound:
            turn.emit("error", errors.safe_error(
                errors.NOT_FOUND, "no answered message with that id in this conversation"))
        except Exception as exc:  # noqa: BLE001 - reported on the stream, never a hung client
            errors.record_failure(exc, stage="chat_stream")
            turn.emit("error", errors.safe_error(errors.INTERNAL, "the answer could not be completed"))
        finally:
            progress_mod.unlisten(turn.id)
            progress_mod.finish(turn.id)
            chat_stream.unbind(token)
            turn.close()

    threading.Thread(target=work, daemon=True, name=f"chat-{turn.id}").start()

    async def events():
        yield _sse("turn", {"turn_id": turn.id})
        while True:
            if await request.is_disconnected():
                turn.cancel.set()
            try:
                item = turn.events.get_nowait()
            except chat_stream.Empty:  # nothing queued yet; only this (79c)
                await asyncio.sleep(0.05)
                continue
            if item is None:
                return
            yield _sse(*item)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/chat/contract-jobs/{job_id}", response_model=schemas.ContractJob, responses={**schemas.ERRORS_404})
def contract_job_status(job_id: str, scope: access.AccessScope = Depends(access.current_scope)):
    """Where a whole-contract investigation is ("Contract documents: batch 3 of 16; documents investigated 18 of 91"). Only the person who
    started it (any other id is 404). The chat screen polls it, also after a refresh."""
    from . import chat_contract_jobs

    found = chat_contract_jobs.status(job_id, owner=scope.user_id, unrestricted=scope.unrestricted)
    if found is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(errors.NOT_FOUND, "no investigation with that id"))
    return found


@app.post("/api/chat/contract-jobs/{job_id}/cancel", response_model=schemas.ContractJob, responses={**schemas.ERRORS_404})
def contract_job_cancel(job_id: str, request: Request, scope: access.AccessScope = Depends(access.current_scope)):
    """Stop a whole-contract investigation: what it had done is kept and said in the answer."""
    from . import chat_contract_jobs

    reject_unknown_params(request, set())
    if not chat_contract_jobs.cancel(job_id, owner=scope.user_id, unrestricted=scope.unrestricted):
        raise HTTPException(status_code=404, detail=errors.safe_error(errors.NOT_FOUND, "no investigation with that id"))
    return chat_contract_jobs.status(job_id, owner=scope.user_id, unrestricted=scope.unrestricted)


@app.post("/api/conversations/{conversation_id}/ask/{turn_id}/cancel",
          response_model=schemas.CancelledTurn,
          responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def cancel_turn(conversation_id: str, turn_id: str, request: Request,
                scope: access.AccessScope = Depends(access.current_scope)):
    """Stop a streamed answer. The provider call is closed, the ledger records
    what it cost, and the turn is stored as cancelled with what the reader was
    shown. Only the turn's owner may stop it; any other turn id is 404."""
    from . import chat_stream

    reject_unknown_params(request, set())
    _require_owned_conversation(conversation_id, scope)
    turn = chat_stream.find(turn_id, owner=scope.user_id, unrestricted=scope.unrestricted)
    if turn is None or turn.conversation_id != conversation_id:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no answer being written with that id"))
    turn.cancel.set()
    return {"turn_id": turn_id, "cancelled": True}


# ------------------------------------------------------------------ pages


@app.get("/api/jobs", response_model=schemas.JobList, responses={**schemas.ERRORS_422})
def list_jobs(
    request: Request,
    document_id: str | None = Query(None),
    state: str | None = Query(None),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """B11: background jobs on documents the caller may read, newest first, one
    page (100 by default, as before) with `total` (order 117 item 5)."""
    reject_unknown_params(request, {"document_id", "state", "limit", "offset"})
    where = {
        "allowed_document_ids": scope.allowed_document_ids,
        "document_id": document_id,
        "state": state,
    }
    return {
        "jobs": job_queue_mod.list_jobs(**where, limit=limit, offset=offset),
        "total": job_queue_mod.count_jobs(**where),
        "limit": limit,
        "offset": offset,
    }


@app.get("/api/jobs/{job_id}", response_model=schemas.Job,
         responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def get_job(job_id: str, request: Request,
            scope: access.AccessScope = Depends(access.current_scope)):
    """B11: one job - 404 when absent or on a document the caller cannot read."""
    reject_unknown_params(request, set())
    job = job_queue_mod.get_job(job_id, allowed_document_ids=scope.allowed_document_ids)
    if job is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no job with that id"))
    return job


@app.post("/api/jobs/{job_id}/cancel", response_model=schemas.Job,
          responses={**schemas.ERRORS_404, **schemas.ERRORS_409, **schemas.ERRORS_422})
def cancel_job(
    job_id: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
    actor: dict | None = Depends(admin_mod.current_admin),
):
    """B11: withdraw a job that has not started. The same administrators who may
    queue work may withdraw it, and only on documents they can read. A running
    or finished job is refused with 409 and its state - never reported as
    cancelled when it was not."""
    reject_unknown_params(request, set())
    if job_queue_mod.get_job(job_id, allowed_document_ids=scope.allowed_document_ids) is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no job with that id"))
    job = job_queue_mod.get_job(job_id, allowed_document_ids=scope.allowed_document_ids)
    if job["stage"] == review_jobs_mod.STAGE:
        # P3: a running review stops at its next step; the response says it
        # is still running with cancellation requested - never "cancelled".
        cancelled, state = review_jobs_mod.cancel(job_id, actor_user_id=(actor or {}).get("id"))
    elif job["stage"] == "aim_review":
        # 7 Dec 2026: a RUNNING general review can be cancelled too: its process is stopped within seconds
        # (`aim_review_child`; switched back, at its next step); the answer says "running" with cancellation requested.
        from . import aim_review_jobs

        cancelled, state = aim_review_jobs.cancel(job_id, actor_user_id=(actor or {}).get("id"))
    else:
        cancelled, state = job_queue_mod.cancel(job_id, actor_user_id=(actor or {}).get("id"))
    if not cancelled:
        raise HTTPException(status_code=409, detail=errors.safe_error(
            errors.INVALID_PARAMETER, f"this job can no longer be cancelled; it is {state}"))
    return job_queue_mod.get_job(job_id, allowed_document_ids=scope.allowed_document_ids)


# ----------------------------------------------------------------- chunks


# ---------------------------------------------- the Comment Resolution Sheet
#
# ONE COMPOSITION, TWO RENDERINGS. The .xlsx a client receives and the preview
# an engineer reads on screen are the same content: `_crs_content` decides
# what the sheet says, `crs_export.build_crs_view` shapes it, and the export
# draws that view into the client's template. Two code paths that could
# disagree about what the CRS says is the defect this project has been
# fighting - a preview showing something other than the delivered file would
# be worse than no preview at all.


def _crs_submittal_label(document) -> str:
    """The CRS header's "Submittal No.": a recorded number if an engineer
    entered one, else the document's own number with its revision, else ""."""
    if document is None:
        return ""
    recorded = (document["transmittal_number"] or "").strip()
    if recorded:
        return recorded
    number = (document["document_number"] or "").strip()
    if not number:
        return ""
    revision = re.sub(r"(?i)^rev(ision)?\.?\s*", "", (document["revision"] or "").strip())
    return f"{number} Rev {revision}" if revision else number


def _crs_scope_of(submittal_id: str) -> tuple[str, str]:
    """(crs scope key, printed label) for one submittal: its DOCUMENT NUMBER's
    sequence (read from its own page by the classifier, stable across
    revisions), or the sequence it was fixed to when its first comment was
    numbered. Never the transmittal number, which changes every submission."""
    row = connect().execute(
        "SELECT document_number FROM document_classification WHERE document_id = ?",
        (submittal_id,)).fetchone()
    number = (row["document_number"] if row is not None else None) or ""
    return crs_numbers_mod.scope_of_document(submittal_id, number)


#: R15 (#779): Final Resolution of a numbered machine draft (internal copy
#: only; the issue copy never carries an unconfirmed row).
DRAFT_NOT_ISSUED = "Draft (not issued)"


def number_crs_rows(review_run_id: str, scope: access.AccessScope) -> int:
    """R15 (#779): give every CRS row of a FINISHED review its permanent
    number, so the Item No column always carries it and a re-run of the same
    submittal gives the same comment the same number. Machine drafts are
    numbered NOT ISSUED (`crs_numbers.assign(issued=False)`); a number an
    engineer already made theirs stays issued. Called by the review job when
    the run completes - a write path, never the export or preview.

    NEVER FAILS THE REVIEW: the findings are stored when this runs; a failure
    is logged (ids and counts only) and the rows stay unnumbered until the
    next write. Returns how many rows carry a number afterwards."""
    import logging
    try:
        run = submittal_review_mod.get_review_run(
            review_run_id, allowed_document_ids=scope.allowed_document_ids)
        if run is None:
            return 0
        rows, _meta, _name, _stamp = _crs_content(review_run_id, scope, "internal")
        submittal_id = run["submittal_document_id"]
        crs_scope, label = _crs_scope_of(submittal_id)
        mine = [row for row in rows if row.get("crs_row_key")
                and row.get("row_kind") != crs_mapping_mod.ROW_KIND_CARRIED_FORWARD]
        if not mine:
            return 0
        drafts = [row for row in mine if not row.get("engineer_confirmed")]
        if drafts:
            crs_numbers_mod.assign(
                crs_scope, label, [row["crs_row_key"] for row in drafts],
                document_id=submittal_id, review_run_id=review_run_id,
                snapshots={row["crs_row_key"]: row for row in drafts},
                user_id=None, issued=False)
        return len(crs_numbers_mod.lookup(crs_scope, [row["crs_row_key"] for row in mine]))
    except Exception:  # noqa: BLE001 - see docstring: never fail a finished review
        logging.getLogger(__name__).warning(
            "crs numbers: numbering run %s failed; rows stay unnumbered", review_run_id,
            exc_info=True)
        return 0


def _mint_crs_numbers(review_run_id: str | None, scope: access.AccessScope) -> None:
    """Give every CRS comment an engineer has made their own its permanent
    number (`crs_numbers`). Called by the WRITE routes that make a comment an
    engineer's - a finding edited, confirmed or accepted, a comment filed from
    chat, the final code recorded - never by the export or preview.

    The rows are composed exactly as the export composes them, so the keys
    minted here are the keys the export looks up. An unconfirmed machine draft
    is not ISSUED here: it was numbered (not issued) when its review finished
    (`number_crs_rows`, R15), and confirming it issues that same number.

    NEVER FAILS THE CALLER'S SAVE. The engineer's decision is already stored
    when this runs; a failure here is logged and the numbers are minted by the
    next write on the run, rather than answering 500 about a saved decision.
    """
    if not review_run_id:
        return
    import logging
    try:
        run = submittal_review_mod.get_review_run(
            review_run_id, allowed_document_ids=scope.allowed_document_ids)
        if run is None:
            return
        rows, meta, _name, _stamp = _crs_content(review_run_id, scope, "internal")
        submittal_id = run["submittal_document_id"]
        crs_scope, label = _crs_scope_of(submittal_id)
        # Carried-forward rows are already numbered and are not this run's to
        # re-snapshot; every other confirmed row is numbered (if new) and its
        # snapshot refreshed, so a later carry-forward prints what it last said.
        mine = [row for row in rows
                if row.get("engineer_confirmed") and row.get("crs_row_key")
                and row.get("row_kind") != crs_mapping_mod.ROW_KIND_CARRIED_FORWARD]
        # #1178 review: a row still holding an AI/web draft prints a waiting
        # sentence, not the words an engineer confirmed under this number -
        # its stored text is kept, never overwritten (K1: nor a carried tick's).
        snapshots = {
            row["crs_row_key"]: row
            for row in mine
            if not str(row.get("ai_review_comment") or "").strip()
            and not row.get("confirmed_by_number")
        }
        if mine:
            crs_numbers_mod.assign(
                crs_scope, label, [row["crs_row_key"] for row in mine],
                document_id=submittal_id, review_run_id=review_run_id,
                snapshots=snapshots,
                user_id=scope.user_id)
        # A comment confirmed (so numbered) and then rejected is withdrawn -
        # never issued, never carried forward (audit 2026-09-30).
        if meta.get("rejected_row_keys"):
            crs_numbers_mod.withdraw(crs_scope, meta["rejected_row_keys"],
                                     user_id=scope.user_id)
    except HTTPException:
        return
    except Exception:  # noqa: BLE001 - see docstring: never fail a saved decision
        logging.getLogger(__name__).warning(
            "CRS numbers not minted for run %s; the next write will retry",
            review_run_id, exc_info=True)


def _display_names(user_ids: set[str]) -> dict[str, str]:
    """{user id: display name} for the ids that have a non-empty display name
    on record. An id with none is absent - the caller prints the id rather
    than invent a name."""
    ids = sorted(i for i in user_ids if i)
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    return {r["id"]: r["display_name"] for r in connect().execute(
        f"SELECT id, display_name FROM users WHERE id IN ({marks})", tuple(ids))
        if r["display_name"]}


def _prior_rejections(submittal_id: str, allowed: frozenset[str]
                      ) -> dict[str, tuple[str | None, str | None]]:
    """{comment key: (rejected by, rejected at)} for every comment an engineer
    rejected on ANY run of this submittal the caller may read - the latest
    rejection per key. Read only; keys as `crs_mapping.finding_comment_key`
    gives them (the row a finding lands on), AND as
    `crs_mapping.finding_member_key` (the finding's own clause, order 139
    part 2), over the same CRS context the rows are built from."""
    # #1066: the rejected rows alone, in one query - this used to load every
    # finding of every run of the submittal and keep the rejected ones.
    rejected = submittal_review_mod.list_rejected_findings(
        submittal_id, allowed_document_ids=allowed
    )
    if not rejected:
        return {}
    comparison_mod.attach_crs_context(rejected)
    out: dict[str, tuple[str | None, str | None]] = {}
    for f in sorted(rejected, key=lambda f: f.get("approved_at") or ""):
        seen = (f.get("approved_by"), f.get("approved_at"))
        out[crs_mapping_mod.finding_comment_key(f)] = seen
        out[crs_mapping_mod.finding_member_key(f)] = seen
    return out


def _rejection_of(row: dict, rejections: dict) -> tuple[str | None, str | None] | None:
    """The earlier rejection a row repeats, or None. A FIELD row (order 139
    part 2: one comment per datasheet field, keyed on the field) repeats one
    only when EVERY clause behind it was rejected before - one rejected
    per-clause comment does not make a 29-clause row "previously rejected".
    Any other row: its own key, as before. The latest rejection is named."""
    members = row.get("member_keys") or []
    if not members or row.get("comment_key") in members:
        return rejections.get(row.get("comment_key") or "")
    hits = [rejections[k] for k in members if k in rejections]
    if len(hits) < len(members):
        return None
    return max(hits, key=lambda seen: seen[1] or "")


#: Order 139 part 2 (spec d): the last line of a field row whose clauses an
#: engineer had already confirmed as comments of their own - once the field
#: row is confirmed (the earlier comments are then not carried forward).
REPLACES_LINE = "Replaces earlier {word} {refs} (now one comment per field)."
#: ... and while the field row is NOT confirmed: the earlier issued comments
#: are still on the sheet (carried forward, in both copies) until it is.
STAYS_LINE = (
    "Earlier issued {word} {refs} about this field {verb} on the sheet "
    "until this comment is confirmed (now one comment per field)."
)


def _replaced_numbers(crs_scope: str, rows: list[dict]) -> None:
    """ORDER 139 PART 2 (spec d): a FIELD ROW (one comment per datasheet
    field) stands on clauses that were comments of their own before. READ
    ONLY; marks the rows.

      * Every ISSUED, still OPEN number of one of its clauses is listed:
        `replaces_refs`, and a last line of the comment. While the field row
        is not confirmed those comments stay on the sheet as carried-forward
        rows (in the contractor's copy too: `_crs_content` counts a member
        key as present only on a confirmed row), and the line says so; once
        it is confirmed, the line says it replaces them. Either way the
        number stays Open in its table with its replies, and the reviewer
        closes it. A machine draft's number (not issued) is not printed again.
      * The row is the engineer's when EVERY clause was confirmed before
        (each holds an issued number); some but not all leaves it open, and
        the line says what was confirmed (#986: decided only when all its
        findings are).

    A row keyed on its own leader's clause (every row that is not a field
    row) has nothing to replace."""
    wanted = {
        k
        for row in rows
        for k in row.get("member_keys") or []
        if row.get("comment_key") not in (row.get("member_keys") or [])
    }
    if not wanted:
        return
    records = crs_numbers_mod.lookup(crs_scope, sorted(wanted))
    for row in rows:
        members = row.get("member_keys") or []
        if not members or row.get("comment_key") in members:
            continue
        issued = [
            records[k]
            for k in members
            if k in records
            and records[k].get("issued", 1)
            # OPEN only (cloud's #1179 review): a CLOSED number is a comment
            # the reviewer already resolved. It is neither "stays on the
            # sheet" (it is not carried: `open_elsewhere` is Open only) nor a
            # confirmation of the field row; a WITHDRAWN one is no comment.
            and records[k].get("status") == crs_numbers_mod.OPEN
        ]
        if not issued:
            continue
        refs = [r["ref"] for r in sorted(issued, key=lambda r: r["seq"])]
        row["replaces_refs"] = refs
        if len(issued) == len(members):
            row["engineer_confirmed"] = True
        line = (REPLACES_LINE if row.get("engineer_confirmed") else STAYS_LINE).format(
            word="comment" if len(refs) == 1 else "comments",
            refs=", ".join(refs),
            verb="stays" if len(refs) == 1 else "stay",
        )
        row["comment"] = "\n".join(p for p in (row.get("comment") or "", line) if p)


def _crs_content(review_run_id: str, scope: access.AccessScope, copy: str = "internal",
                 apply_point_decisions: bool = True) -> tuple[list[dict], dict, str, str]:
    """One run's CRS rows and meta, with the scope question asked once.

    Returns (rows, meta, submittal filename, date stamp). A run the caller may
    not read, or one that is not there, raises 404 here - the same answer for
    both, because a different one would confirm the run exists.

    MASTER PLAN SECTIONS 13 AND 17. `crs_mapping` decides which findings enter
    a CRS and as what text; `crs_export` renders it. This composes them and
    supplies the meta, and every field of that meta comes from real data or is
    left BLANK:

      document_title          the submittal's own filename
      submittal_number        the submittal's own number: one an engineer
                              recorded in the metadata editor, else its
                              document number and revision read from its page
                              (`_crs_submittal_label`), and BLANK when it carried none
      date_issued             today - the date this file was exported, which
                              is the only date this system actually knows
      company_transmittal     as an engineer ENTERED it on the run (#725 F7,
                              PUT .../crs/transmittals), else BLANK
      contractor_transmittal  the same, else BLANK
      recommended_code        the run's recommendation, and its reason, both
                              verbatim - never re-worded here

    A blank transmittal number renders as NOTHING rather than as a plausible
    placeholder. A CRS carrying an invented transmittal number is a document
    that lies about its own provenance to whoever receives it.
    """
    allowed = scope.allowed_document_ids
    run = submittal_review_mod.get_review_run(
        review_run_id, allowed_document_ids=allowed)
    if run is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no review run with that id"))

    submittal_id = run["submittal_document_id"]
    # LEFT JOIN, not an inner one: a submittal that was never classified has
    # no metadata row, and it must still export - with its number blank.
    document = connect().execute(
        "SELECT d.filename AS filename, c.transmittal_number AS transmittal_number,"
        " c.document_number AS document_number, c.revision AS revision"
        " FROM documents d"
        " LEFT JOIN document_classification c ON c.document_id = d.id"
        " WHERE d.id = ?", (submittal_id,)).fetchone()
    submittal_name = document["filename"] if document else submittal_id
    # THE SUBMITTAL'S OWN NUMBER. Not the company's transmittal and not the
    # contractor's - those name the covering transmittals and are blank below.
    # A number an engineer RECORDED for it (the metadata editor's field) wins;
    # otherwise the document's own number and revision as printed on its page
    # (read by the classifier, `_document_number_hits`). CORRECTED 2026-09-29:
    # this used to read the recorded field alone, described as "captured at
    # upload" - no upload captures it, it was empty on every real submittal,
    # and the sheet printed a blank while the document number sat unused.
    # A submittal with neither leaves this blank; never a placeholder.
    submittal_number = _crs_submittal_label(document)

    findings = submittal_review_mod.list_run_findings(
        review_run_id, allowed_document_ids=allowed)

    # THE STANDARD'S NAME, NOT ITS ID. `crs_mapping` falls back to
    # `standard_document_id` when no name is given, and a CRS whose
    # Page/Section column read `doc_a3df49861559` would be asking an engineer
    # to recognise a hash - the same defect the findings table had.
    names = {
        row["id"]: row["filename"] for row in connect().execute(
            "SELECT id, filename FROM documents")
    }
    for finding in findings:
        finding["standard_name"] = names.get(finding.get("standard_document_id"))
    # CRS quick wins: the clause's parsed limit and the field as the datasheet
    # printed it, for the engineer-voice comment (read-only lookups by id).
    comparison_mod.attach_crs_context(findings)
    # Owner order 2d/2f: a confirmed AI engineering check item is printed
    # "confirmed by <name>" - the engineer's display name, never their id.
    # Section 3: an edited comment names its editor the same way; 2d-2: so does a confirmed web standards check item.
    # Audit 2026-09-30: EVERY confirmed comment, or a plain one printed the raw user id.
    confirmers = {d for f in findings if (d := crs_mapping_mod.crs_decider.decider(f))}
    if confirmers:
        marks = ",".join("?" for _ in confirmers)
        people = {r["id"]: r["display_name"] for r in connect().execute(
            f"SELECT id, display_name FROM users WHERE id IN ({marks})", tuple(confirmers))}
        for finding in findings:
            # A name only when one is on record - never invented; the id stays the fallback in `crs_mapping`.
            if people.get(who := crs_mapping_mod.crs_decider.decider(finding)):
                finding["confirmed_by_name"] = people[who]

    outcome = comparison_mod.run_outcome(
        review_run_id, allowed_document_ids=allowed) or {}
    # B3: the pages this run could not read, AS STORED ON THE RUN (as the findings were decided on).
    unread = ((outcome.get("page_coverage") or {})
              .get("pages_not_read_into_fields") or [])
    missing = _missing_references(submittal_id, allowed)
    # #754 F5b: required vs cited, recomputed like `missing` (no stored copy to go stale).
    check = export_status_mod.standards_check(submittal_id, allowed)  # order 4c
    rows = crs_mapping_mod.build_crs_rows(findings, missing, submittal_name,
                                          unread_pages=unread, standards_check=check)
    rows, added = ppr_mod.merge(rows, submittal_id, submittal_name, allowed, findings)
    # PERMANENT COMMENT NUMBERS, READ ONLY: `_mint_crs_numbers` writes them, never this.
    crs_scope, _crs_label = _crs_scope_of(submittal_id)
    rows, added = export_status_mod.one_row(  # #1503
        rows, added, findings, check, review_run_id, crs_scope, allowed
    )
    crs_keys = crs_numbers_mod.row_keys(rows)
    numbered = crs_numbers_mod.lookup(crs_scope, crs_keys)
    # rule 5, the run gate: a numbered comment written on a review this caller may not see keeps its number only
    numbered_gated = readable_refs_mod.records_from_gated_runs(scope, list(numbered.values()))
    # ORDER 139 PART 2 (spec d): a field row stands on many clauses, and each
    # clause's comment had its own key (and maybe its own number) before
    # rows were one per field. Those MEMBER keys count as present on this
    # sheet: an Open per-clause comment now inside a field row is not carried
    # forward beside it as a second row, and is never withdrawn while a row
    # still stands on it.
    member_keys = {k for row in rows for k in row.get("member_keys") or []}
    # A REJECTED COMMENT IS NEVER ISSUED (audit 2026-09-30). Its key is not a
    # row of this sheet, so the carry-forward below printed it as "carried
    # forward from an earlier review". Its keys go to `_mint_crs_numbers`
    # (the write that follows every rejection), which withdraws the number.
    meta_rejected_keys = sorted(
        crs_mapping_mod.rejected_comment_keys(findings) - set(crs_keys) - member_keys)
    for row, key in zip(rows, crs_keys):
        row["crs_row_key"] = key
        if key in numbered and numbered[key].get("status") == crs_numbers_mod.WITHDRAWN:
            # A draft re-raising a comment an engineer rejected: it keeps no
            # number and is NOT an engineer's confirmation.
            continue
        if key in numbered:
            record = numbered[key]
            row["crs_ref"] = record["ref"]
            if record["row_key"] in numbered_gated:
                continue  # no status, reply or words carried from a review this caller may not see
            if not record.get("issued", 1):
                # R15 (#779): a MACHINE DRAFT'S number - printed in Item No so
                # the comment is the same comment on every re-run, but not an
                # engineer's: no confirmation carried, no status, no reply.
                row["crs_status"] = DRAFT_NOT_ISSUED
                continue
            row["crs_status"] = crs_numbers_mod.resolution_cell(record)
            row["crs_response"] = crs_numbers_mod.response_cell(record)
            # AN ISSUED NUMBER IS AN ENGINEER'S CONFIRMATION, CARRIED - for the words they
            # confirmed (K1: other words under the same number need a fresh tick, `crs_carry`).
            if crs_carry_mod.carry_confirmation(row, record):
                # 1b: a draft re-raised under an issued number keeps the words issued.
                crs_mapping_mod.carry_issued_wording(row, record, _display_names)
    _replaced_numbers(crs_scope, rows)
    crs_issue_mod.apply_row_decisions(review_run_id, rows)  # #986: rows with no finding
    if apply_point_decisions and settings.review_page_v2_enabled:  # 12 Nov (switch on): the sheets hold the kept, edited and added points, never a removed one
        review_point_decisions_mod.apply_to_rows(
            submittal_id, rows, _display_names(review_point_decisions_mod.people(submittal_id)))
    # A DRAFT THE ENGINEER ALREADY REJECTED SAYS SO: a new run raises the same comment
    # again as an unconfirmed draft; it is kept (a new run may be right), but
    # the engineer is never asked twice blind: its byline names who rejected
    # it and when, from the rejection on record. Never on a confirmed row.
    rejections = _prior_rejections(submittal_id, allowed)
    # Order 139 part 2: a member key counts as present only on a CONFIRMED
    # row. An issued per-clause comment inside a field row nobody has
    # confirmed yet keeps being carried forward on its own row - on the
    # contractor's copy too - until the field row replacing it is confirmed.
    confirmed_members = {
        k
        for row in rows
        if row.get("engineer_confirmed")
        for k in row.get("member_keys") or []
    }
    carried = crs_numbers_mod.open_elsewhere(
        crs_scope, set(crs_keys) | confirmed_members
    )
    # rule 5, the run gate: a carried comment written on a review this caller may not see is withheld, counted
    carried_gated = readable_refs_mod.records_from_gated_runs(scope, carried)
    carried = [r for r in carried if r["row_key"] not in carried_gated]
    people = _display_names(
        {by for by, _at in rejections.values() if by}
        | {
            who
            for who in (
                crs_mapping_mod.byline_person(r.get("comment_by")) for r in carried
            )
            if who
        }
    )
    for row in rows:
        seen = _rejection_of(row, rejections)
        if seen is None or row.get("engineer_confirmed"):
            continue
        by, at = seen
        note = "previously rejected" + (
            f" by {people.get(by) or by}" if by else "") + (
            f" on {at[:10]}" if at else "")
        row["previously_rejected"] = note
        row["comment_by"] = " - ".join(p for p in (row.get("comment_by"), note) if p)
    # CARRY-FORWARD (industry practice): an Open comment from an earlier run
    # or revision of this submittal that this run no longer raises stays on
    # the sheet until a reviewer closes it - never dropped because a later
    # run stopped producing it. Read only, from what the comment last said.
    # A comment an engineer rejected before issue is WITHDRAWN (not Open) by
    # `_mint_crs_numbers`, so `open_elsewhere` never returns it. A byline
    # snapshotted before bylines printed names ("confirmed by eng-1") is
    # resolved to the display name here when one is on record (audit
    # leftover 2026-09-30) - never invented.
    for record in carried:
        rows.append({
            "finding_id": "",
            "document_name": record.get("document_name") or submittal_name,
            "page_section": record.get("page_section") or "",
            "comment": record.get("comment") or "",
            "comment_by": " - ".join(p for p in (
                crs_mapping_mod.resolve_byline(record.get("comment_by"), people),
                "carried forward from an earlier review") if p),
            "standard_reference": record.get("standard_reference") or "",
            "row_kind": crs_mapping_mod.ROW_KIND_CARRIED_FORWARD,
            "engineer_confirmed": True,
            "crs_row_key": record["row_key"],
            "crs_ref": record["ref"],
            "crs_status": crs_numbers_mod.resolution_cell(record),
            "crs_response": crs_numbers_mod.response_cell(record),
        })
    # R26 STEP 8 (#763): THE AI'S WORDING, INTERNAL COPY ONLY. A rewrite the
    # lock accepted when the review finished (`crs_wording`) prints in the "AI
    # Review Comments" column beside the template of an UNCONFIRMED machine
    # row. Never on the issue copy: there a row with AI text is a draft and is
    # dropped (`crs_export`), and the contractor gets the template until an
    # engineer makes the comment theirs. Never over an AI/web item's own
    # draft, and never on a row an engineer confirmed (the words are theirs).
    if copy == "internal":
        crs_ai_cell_mod.apply(rows, review_run_id)
    # #633: THE PARTS THIS REVIEW COULD NOT CHECK, one list for every export. A
    # sheet for a run that failed, stopped, or left large parts unchecked must
    # never look like a complete review.
    unchecked = absence_mod.unchecked_parts(
        run_status=run.get("status"), outcome=outcome,
        partial_findings=int(outcome.get("partial_findings") or 0),
        ai_status=ai_engineering_check_mod.ai_check_status(
            review_run_id, allowed_document_ids=allowed),
        web_status=_json_column(run.get("web_check_status")))
    if carried_gated:
        unchecked.append({"part": "carried_not_shown", "note": "Carried comments not shown",
                          "line": readable_refs_mod.carried_line(len(carried_gated))})
    stamp = _now_date()
    shown_code, code_note = review_code_proposal_mod.run_level(outcome.get("recommended_code"))
    meta = {
        "document_title": submittal_name,
        "submittal_number": submittal_number,
        # Never printed: half the key of each row's stable reference, so re-exports match.
        "review_run_id": review_run_id,
        "date_issued": stamp,
        "header": export_status_mod.header_facts(connect(), review_run_id),
        # Left blank on purpose - see above. Absent, not invented.
        "company_transmittal": run.get("crs_company_transmittal") or "",
        "contractor_transmittal": run.get("crs_contractor_transmittal") or "",
        "date_responded": "",
        # Order 14: this one-run file never shows an approving proposal (`review_code_proposal.run_level`): the note stands in its place.
        "recommended_code": run.get("engineer_final_code")
                            or shown_code or code_note or "",
        "recommended_code_reason": (
            run.get("override_reason") if run.get("engineer_final_code")
            else "" if code_note else comparison_mod.plain_outcome(outcome)[0]) or "",
        # B10: the AI recommends, an engineer decides; the CRS says the code is not yet a decision.
        "recommended_code_status": (
            crs_export_mod.CODE_DECIDED_BY_ENGINEER if run.get("engineer_final_code")
            else crs_export_mod.CODE_NOT_YET_DECIDED if shown_code
            else ""),
        "applicable_standards": _crs_standards(review_run_id, submittal_id, allowed),
        # "internal" (with "AI Review Comments") or "issue" (to the contractor).
        "copy": copy,
        "review_notes": crs_mapping_mod.build_review_notes(findings, missing, unread, outcome) + [
            {"note": part["note"], "standard": "", "count": None, "detail": part["line"]}
            for part in unchecked],
        "unchecked_parts": [part["line"] for part in unchecked],
        "incomplete_notice": absence_mod.notice_for(unchecked),
        "run_status_note": export_status_mod.run_header_note(run.get("status"), outcome, unread, missing),
        # Never printed: this run's rejected comment keys, for `_mint_crs_numbers` to withdraw.
        "rejected_row_keys": meta_rejected_keys,
        **run_record_mod.crs_meta(run, outcome, unchecked, missing, copy, allowed),
    }
    meta = absence_mod.with_plain_notes(meta, rows, unchecked)
    meta["review_notes"] += cited_edition_mod.for_submittal(submittal_id, allowed)
    meta["review_notes"] += added + export_status_mod.equipment_notes(
        submittal_id, review_run_id, allowed
    )
    meta = clause_coverage_mod.crs_meta(meta, run["id"], allowed)
    meta = kind_words_mod.crs_meta(meta, submittal_id, outcome, findings, rows)
    return rows, meta, submittal_name, stamp


def word_crs_rows(review_run_id: str, scope: access.AccessScope) -> dict | None:
    """R26 step 8 (#763): ask the model to word each machine CRS comment of a
    FINISHED review like a reviewing engineer (`crs_wording.word_run`, which
    keeps only rewrites its lock accepts). Called by the review job when the
    run completes - a write path, never the export or preview.

    NEVER FAILS THE REVIEW: the findings are stored when this runs; a failure
    is logged (ids only) and the templates stay. Returns the run's AI-use
    summary, or None when it could not run."""
    import logging
    try:
        rows, _meta, _name, _stamp = _crs_content(review_run_id, scope, "internal")
        return crs_wording_mod.word_run(review_run_id, rows)
    except Exception:  # noqa: BLE001 - see docstring: never fail a finished review
        logging.getLogger(__name__).warning(
            "crs wording: run %s failed; templates kept", review_run_id, exc_info=True)
        return None


def _crs_standards(review_run_id: str, submittal_id: str,
                   allowed: frozenset[str]) -> list[dict]:
    """B5: the CRS's "Applicable standards" sheet - every standard the run
    considered, under the caller's grants (a standard they may not read is
    not listed), applied ones first, then the cited standards not held.

    The names come from the scoped rows only, never from an unscoped read of
    every filename in the database."""
    rows = submittal_review_mod.list_applicable_standards(
        review_run_id, allowed_document_ids=allowed, include_excluded=True)
    ids = [r["standard_document_id"] for r in rows]
    names = {}
    if ids:
        marks = ",".join("?" for _ in ids)
        names = {r["id"]: r["filename"] for r in connect().execute(
            f"SELECT d.id, {document_names.shown_sql('d')} AS filename FROM documents d WHERE d.id IN ({marks})", ids)}
    out = []
    for row in rows:
        included = bool(row.get("included", 1))
        evidence = ""
        if row.get("evidence_page") is not None:
            evidence = f"page {row['evidence_page']}"
            if row.get("evidence_quote"):
                evidence += f": {row['evidence_quote']}"
        out.append({
            "standard": names.get(row["standard_document_id"]) or "",
            "status": (crs_export_mod.STATUS_APPLIED if included
                       else crs_export_mod.STATUS_CONSIDERED),
            "method": row.get("selection_method") or "",
            "reason": (row.get("selection_reason") or "") + (
                "" if included else f" - {row.get('exclusion_reason') or ''}"),
            "evidence": evidence,
        })
    for ref in _missing_references(submittal_id, allowed):
        # 2g: plain words on the sheet the engineer and client read.
        out.append({"standard": ref, "status": crs_export_mod.STATUS_NOT_IN_LIBRARY,
                    "method": "referenced",
                    "reason": "cited by the submittal and not held locally; "
                              "its requirements were not checked",
                    "evidence": ""})
    return export_status_mod.standards_sheet(out, submittal_id)


def _readiness_payload(submittal_document_id: str, scope: access.AccessScope) -> dict:
    """Owner order section 3: the readiness strip's own numbers - shared by
    the GET route and the re-extraction route below, so "what changed" is
    computed once and cannot drift into two answers (CLAUDE.md rule 8)."""
    allowed = scope.allowed_document_ids
    # #1017: a GET writes nothing (#478) - the ledger is READ, never rebuilt here.
    missing = _missing_references(submittal_document_id, allowed)
    runs = submittal_review_mod.list_review_runs(
        allowed_document_ids=allowed, submittal_document_id=submittal_document_id)
    # The latest COMPLETED run: a failed or still-running one produced no result to compare against.
    last = next((r for r in runs if r.get("status") == "completed"), None)
    changes: list[str] = []
    if last is not None:
        since = last.get("completed_at") or last.get("updated_at") or ""
        newer_facts = connect().execute(
            "SELECT COUNT(*) FROM submittal_facts WHERE submittal_document_id = ?"
            " AND superseded_at IS NULL AND COALESCE(updated_at, created_at) > ?",
            (submittal_document_id, since)).fetchone()[0]
        if newer_facts:
            changes.append(f"{newer_facts} datasheet value(s) read since the last run")
        # F-b: a reader change is a change - the next review re-reads the sheet.
        if datasheets_mod.facts_reader_stale(submittal_document_id):
            changes.append("the datasheet reader changed since these values were read; "
                           "the next review reads the sheet again")
        # Roadmap R5 (#763): the review CODE is an input too. Same sheet, same
        # library, new code -> a new result (live, 10 Oct: 6,900 -> 3,470).
        stamped = review_jobs_mod.last_run_versions(last["id"])
        if not stamped or not stamped.get("code_version"):
            changes.append("the review code version of the last run is not recorded; "
                           "the next run uses the current review code")
        elif stamped["code_version"] != review_jobs_mod.review_code_version():
            changes.append("the review code was updated since the last run")
        if stamped and stamped.get("config_version") \
                and stamped["config_version"] != config_version():
            changes.append("the review settings changed since the last run")
        newer_standards = [r["filename"] for r in connect().execute(
            "SELECT d.id, d.filename FROM documents d JOIN document_classification c"
            " ON c.document_id = d.id WHERE c.document_role = 'COMPANY_STANDARD'"
            " AND d.uploaded_at > ?", (since,)) if scope.may_read(r["id"])]
        if newer_standards:
            changes.append(f"{len(newer_standards)} standard(s) added to the library since the "
                           f"last run: {', '.join(newer_standards[:5])}")
    held = [r["filename"] for r in connect().execute(
        "SELECT DISTINCT d.id, d.filename FROM review_applicable_standards a"
        " JOIN documents d ON d.id = a.standard_document_id"
        " WHERE a.review_run_id = ? AND a.included = 1", ((last or {}).get("id"),))
        if scope.may_read(r["id"])] if last else []
    return {
        "submittal_document_id": submittal_document_id,
        **page_ledger_mod.readiness_pages(submittal_document_id),
        "standards_cited": len(held) + len(missing),
        "standards_held": held,
        "standards_missing": missing,
        "last_run_id": (last or {}).get("id"),
        "nothing_changed": last is not None and not changes,
        "changes": changes,
    }


@app.get("/api/reviews/readiness/{submittal_document_id}",
         response_model=schemas.ReviewReadiness,
         responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def review_readiness(
    submittal_document_id: str, request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Owner order section 3: the readiness strip. Pages read (N of M) and the
    standards the submittal cites, held and missing, under the caller's
    grants - and whether anything changed since the last run, so a re-run
    that cannot say anything new is asked about first.

    404 when the caller may not read the submittal, like every review route.
    """
    reject_unknown_params(request, set())
    require_document(submittal_document_id, scope)
    return _readiness_payload(submittal_document_id, scope)


@app.post("/api/reviews/readiness/{submittal_document_id}/reread-pages",
          response_model=schemas.ReviewReadiness,
          responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def review_reread_pages(
    submittal_document_id: str, request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Owner order section 3: "Read unread pages" - re-run extraction on this
    ONE submittal so a page the ledger says is unread gets another try (the
    rule/geometry readers first, vision only where B7 says they still fail).

    NOTHING IS DELETED. `datasheets.extract_facts(replace=True)` supersedes a
    stale fact rather than removing it (#179) - a page that is re-read finds
    the same value again, or a different one, but a value nobody could
    re-derive from this run is never simply erased.

    NO PASS/FAIL HERE. This route reads fields; it does not compare them to
    anything and writes no compliance verdict - that is `run_comparison`'s
    job, on a later, explicit review run.

    404 when the caller may not read the submittal, like every review route.
    """
    reject_unknown_params(request, set())
    require_document(submittal_document_id, scope)
    datasheets_mod.extract_facts(
        submittal_document_id, allowed_document_ids=scope.allowed_document_ids,
        replace=True)
    return _readiness_payload(submittal_document_id, scope)


@app.get("/api/reviews/vision-reader-status",
         response_model=schemas.VisionReaderStatus,
         responses=schemas.ERRORS_422)
def review_vision_reader_status(
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Can the vision reader (Claude, page images) be used right now, and if
    not, what to change - the line beside "Read unread pages".

    ABOUT THE SERVICE, NOT ANYBODY'S DOCUMENTS: it names no document and
    reads none, so it asks only for a resolved scope like every other review
    route. At most one GET /v1/models a minute (cached in `vision_reader`),
    which costs no tokens and carries no document content.
    """
    reject_unknown_params(request, set())
    from . import vision_reader
    return vision_reader.reader_status()


@app.get("/api/reviews/runs/{review_run_id}/crs",
         response_class=Response,
         # A binary download still declares what it returns. Every other
         # route here does, `test_every_endpoint_declares_a_typed_success_
         # response` enforces it, and it is what lets a client know from the
         # schema alone that this answers with a spreadsheet, not JSON. Same
         # shape as `/api/documents/{document_id}/original`.
         responses={200: {"content": {
                              "application/vnd.openxmlformats-officedocument"
                              ".spreadsheetml.sheet": {}},
                          "description": "The Comment Resolution Sheet"},
                    **schemas.ERRORS_404, **schemas.ERRORS_409, **schemas.ERRORS_422})
def export_review_crs(
    review_run_id: str,
    request: Request,
    copy: str = Query("internal", description="internal or company; contractor or issue"),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """The run's findings as a Comment Resolution Sheet (.xlsx).

    SCOPED EXACTLY LIKE THE FINDINGS THEMSELVES, and READ ACCESS SUFFICES.
    Exporting is not a decision - it writes nothing, changes no run and
    records no judgement - so it asks the same question `GET
    /api/reviews/findings` asks: may this caller read this submittal. A run
    they may not read is 404, indistinguishable from one that is not there.

    THE CONTENT IS `_crs_content`'S, NOT THIS ROUTE'S, and the preview route
    beside it reads the very same composition - which is why the two cannot
    say different things about the same run. What is left here is the
    rendering and the filename: `crs_export.build_crs` draws the client's own
    template, and the meta - including the deliberately BLANK transmittal
    numbers - is documented where it is built.

    THE "ISSUE TO CONTRACTOR" COPY IS GATED (safety group, 2026-09-27): a copy
    meant to leave the building must carry a human's decision, not just the
    machine's recommendation. `copy=issue` with no `engineer_final_code` on
    the run is refused with 409 rather than exported with a recommendation
    dressed up as a decision. The "internal" copy is unaffected - an engineer
    reviewing their own work in progress needs no gate.
    """
    reject_unknown_params(request, {"copy"})
    crs_copy_words.refuse_old_file_when_off()  # owner order, 16 Nov 2026: no count line, so off while the one CRS is offered (FTU-1: first)
    copy = crs_copy_words.rule_check_copy(copy)  # V2: one set of copy words on every CRS route
    if copy == "issue":
        if submittal_review_mod.get_review_run(
                review_run_id, allowed_document_ids=scope.allowed_document_ids) is None:
            raise HTTPException(status_code=404, detail=errors.safe_error(
                errors.NOT_FOUND, "no review run with that id"))
        # PF5 (#885): THE CONTRACTOR'S COPY IS ISSUED, NOT DOWNLOADED. A GET
        # writes nothing, so it could not keep the copy it hands out; the
        # gated, archived issue is `POST .../crs/issue`.
        raise HTTPException(status_code=409, detail=errors.safe_error(
            errors.ISSUE_THROUGH_POST,
            "the contractor's copy is issued with POST /api/reviews/runs/{id}/crs/issue, "
            "which checks it is finished and keeps the issued copy"))
    workbook, filename = _crs_workbook(review_run_id, scope, copy)
    return _xlsx_response(workbook, filename)


_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _xlsx_response(workbook: bytes, filename: str, headers: dict | None = None) -> Response:
    return Response(content=workbook, media_type=_XLSX, headers={
        "Content-Disposition": f'attachment; filename="{filename}"', **(headers or {})})


def _crs_workbook(review_run_id: str, scope: access.AccessScope, copy: str) -> tuple[bytes, str]:
    """The CRS workbook for one copy and its file name. No gate: callers gate."""
    rows, meta, submittal_name, stamp = _crs_content(review_run_id, scope, copy)
    workbook = crs_export_mod.build_crs(rows, meta)
    safe = "".join(
        ch for ch in Path(submittal_name).stem if ch.isalnum() or ch in "-_")
    # Owner order 2f: the file name says which copy it is.
    filename = (f"CRS_{safe or 'submittal'}_{stamp}_"
                f"{crs_export_mod.COPY_FILE_SUFFIX[copy]}.xlsx")
    return workbook, filename


def _crs_issue_gate(review_run_id: str, scope: access.AccessScope) -> dict:
    """PF5 (#885): the run's open items (unread pages, undecided findings)
    and whether the final code is recorded. Read only; 404 like the export."""
    run = submittal_review_mod.get_review_run(
        review_run_id, allowed_document_ids=scope.allowed_document_ids)
    if run is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no review run with that id"))
    rows = crs_ai_cell_mod.kept(_crs_content, review_run_id, scope, "internal")[0]
    outcome = comparison_mod.run_outcome(
        review_run_id, allowed_document_ids=scope.allowed_document_ids) or {}
    # order 127: the reader record too, so the gate, the tick route and the
    # summary count the same pages (page_ledger.run_unread_pages)
    gate = crs_issue_mod.open_items(
        review_run_id,
        rows,
        outcome.get("page_coverage"),
        page_ledger_mod.run_reader(outcome),
    )
    final = bool(run.get("engineer_final_code"))
    points_read = None
    if settings.review_page_v2_enabled:  # the redesigned page (12 Nov): every point decided, on top of today's checks
        from . import review_point_sync, review_points_service

        try:
            undecided, total = review_points_service.undecided(run["submittal_document_id"], scope)
            split = review_point_sync.disagreements(run["submittal_document_id"], review_run_id)
            points_read = True
        except Exception as exc:  # noqa: BLE001 - FAIL CLOSED: points that cannot be read are never counted as "nothing undecided"
            import logging

            logging.getLogger(__name__).warning("sign gate: the points could not be read (%s)", type(exc).__name__)
            points_read, undecided, split = False, 0, []
            gate["blockers"].insert(0, "the points of this review could not be read, so it cannot be signed yet")
            gate["issuable"] = False
        if undecided:
            gate["blockers"].insert(0, f"{undecided} of {total} points are not decided yet")
            gate["issuable"] = False
        if split:  # the two decision records must name the same answer; if they ever do not, nothing is signed
            gate["blockers"].append(
                f"the two decision records disagree on {len(split)} point(s), so this cannot be signed until an engineer decides them again")
            gate["issuable"] = False
    if not final:
        gate["blockers"].insert(0, "an engineer has not recorded the final code")
    return {"review_run_id": review_run_id, **gate,
            "issuable": gate["issuable"] and final, "final_code_recorded": final, "points_read": points_read}


@app.get("/api/reviews/runs/{review_run_id}/crs/issue-gate",
         response_model=schemas.CrsIssueGate,
         responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def crs_issue_gate(
    review_run_id: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """PF5 (#885): what still stands between this run and its contractor
    copy - unread pages, findings with no engineer's decision, the final
    code. Read only."""
    reject_unknown_params(request, set())
    return _crs_issue_gate(review_run_id, scope)


def _crs_decision_actor(review_run_id: str, scope: access.AccessScope) -> str:
    _require_identity_to_write(scope)
    if scope.user_id is None:
        raise HTTPException(status_code=401, detail=errors.safe_error(
            errors.UNAUTHENTICATED, "a decision must name the engineer who made it"))
    if submittal_review_mod.get_review_run(
            review_run_id, allowed_document_ids=scope.allowed_document_ids) is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no review run with that id"))
    return scope.user_id


@app.post("/api/reviews/runs/{review_run_id}/crs/open-items/pages/{page_no}/decision",
          response_model=schemas.CrsIssueDecision,
          responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_422})
def decide_crs_unread_page(
    review_run_id: str,
    page_no: int,
    body: schemas.CrsIssueDecisionRequest,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """PF5 (#885): the engineer checked an unread page by eye, and says why
    that is enough. Who and when are the caller and the clock."""
    actor = _crs_decision_actor(review_run_id, scope)
    outcome = comparison_mod.run_outcome(
        review_run_id, allowed_document_ids=scope.allowed_document_ids) or {}
    unread = crs_issue_mod.pages_to_check(
        outcome.get("page_coverage"), page_ledger_mod.run_reader(outcome)
    )
    try:
        return crs_issue_mod.decide_page(review_run_id, page_no, unread=unread,
                                         reason=body.reason, actor=actor)
    except crs_issue_mod.IssueError as exc:
        raise HTTPException(status_code=422, detail=errors.safe_error(
            errors.INVALID_PARAMETER, str(exc))) from exc


@app.post("/api/reviews/runs/{review_run_id}/crs/open-items/findings/{finding_id}/decision",
          response_model=schemas.CrsIssueDecision,
          responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_422})
def decide_crs_open_finding(
    review_run_id: str,
    finding_id: str,
    body: schemas.CrsIssueDecisionRequest,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """PF5 (#885): the engineer accepts or rejects one finding of the run, with
    a reason, without waiting for any AI step. The decision is written on the
    finding (by the caller) and the reason is kept beside it."""
    actor = _crs_decision_actor(review_run_id, scope)
    rows = crs_ai_cell_mod.kept(_crs_content, review_run_id, scope, "internal")[0]
    current = review_mod.get(finding_id)
    is_finding = (current is not None and current.get("review_run_id") == review_run_id
                  and scope.may_read(current["document_id"]))
    if not is_finding and not crs_issue_mod.is_open_row_key(rows, finding_id):  # #986
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no review finding with that id in this run"))
    if not settings.review_page_v2_enabled:  # OFF: exactly as before the redesigned page
        try:
            record = crs_issue_mod.decide_finding(
                review_run_id, finding_id, body.decision or "", reason=body.reason, actor=actor,
                reason_code=body.reason_code, click_id=body.click_id)
        except crs_issue_mod.IssueError as exc:
            raise HTTPException(status_code=422, detail=errors.safe_error(
                errors.INVALID_PARAMETER, str(exc))) from exc
        changes = crs_issue_mod.finding_changes(body.decision, actor, review_mod.now_iso())
        for fid in crs_issue_mod.group_of(rows, finding_id) if is_finding else []:
            review_mod.update(fid, changes, actor_user_id=actor)
        _mint_crs_numbers(review_run_id, scope)
        return record
    from . import review_point_sync

    state = review_point_sync.NEW_OF_OLD.get(body.decision or "")
    if state is None:
        raise HTTPException(status_code=422, detail=errors.safe_error(
            errors.INVALID_PARAMETER, "a finding is accepted or rejected"))
    try:
        # ONE transaction for both decision records and every finding behind the row (12 Nov 2026: the two can never disagree)
        record = review_point_sync.record_rule_decision(
            submittal_review_mod.get_review_run(
                review_run_id, allowed_document_ids=scope.allowed_document_ids)["submittal_document_id"],
            review_run_id, finding_id, state, actor=actor,
            finding_ids=crs_issue_mod.group_of(rows, finding_id) if is_finding else [],
            reason=body.reason, reason_code=body.reason_code, click_id=body.click_id, old_door=True)
    except (crs_issue_mod.IssueError, review_point_decisions_mod.PointRefused) as exc:
        raise HTTPException(status_code=422, detail=errors.safe_error(
            errors.INVALID_PARAMETER, str(exc))) from exc
    _mint_crs_numbers(review_run_id, scope)
    return record


@app.post("/api/reviews/runs/{review_run_id}/crs/issue",
          response_class=Response,
          responses={200: {"content": {_XLSX: {}},
                           "description": "The contractor's copy, as issued and archived"},
                     **schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_409})
def issue_review_crs(
    review_run_id: str,
    ai_review_read: bool = False,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """PF5 (#885): ISSUE THE CONTRACTOR'S COPY - only a finished one.

    Refused (409) while the final code is not recorded, any page of the
    submittal is unread, or any finding on the sheet has no engineer's
    decision; the reply names each blocker in words. When it is issued, the
    exact workbook is kept with its sha256 and the run (`crs_issue.archive`)
    and the reply carries both. The internal copy is not gated.

    U2: refused (409) while the run's AI review has open lines (anything not
    Pass and not "Not applicable") unless the request says `ai_review_read=true`,
    which the screen sends only after the engineer ticked "I have read the AI
    review's points". The issued file is the same either way; the issued-copy
    row records the open count and the acknowledgement."""
    _require_identity_to_write(scope)
    # a paper the COMPANY issued: nothing is built on either path (only for a run the caller may read; any other is the gate's 404)
    readable = submittal_review_mod.get_review_run(review_run_id, allowed_document_ids=scope.allowed_document_ids) is not None
    if readable and (said := paper_issuer_mod.run_refusal(connect(), review_run_id)):
        raise HTTPException(status_code=409, detail=errors.safe_error(errors.CRS_NOT_FINISHED, said))
    gate = _crs_issue_gate(review_run_id, scope)
    if not gate["final_code_recorded"]:
        raise HTTPException(status_code=409, detail=errors.safe_error(
            errors.CODE_NOT_DECIDED,
            "an engineer must record the final code before this run can "
            "be issued to the contractor"))
    if not gate["issuable"]:
        raise HTTPException(status_code=409, detail=errors.safe_error(
            errors.CRS_NOT_FINISHED, "the contractor's copy is not finished: " + "; ".join(gate["blockers"])))
    open_count = agent_open_points_mod.open_points(connect(), review_run_id)
    # the redesigned page: every point is decided (the gate above refused otherwise), so the AI review's points ARE read
    # ... but only when the points list was really built (a gate that could not read it already refused above)
    ai_review_read = ai_review_read or (settings.review_page_v2_enabled and gate.get("points_read") is True)
    if not ai_review_read:
        if open_count:
            raise HTTPException(status_code=409, detail=errors.safe_error(
                errors.CRS_NOT_FINISHED, agent_open_points_mod.refusal(open_count)))
    ack = None if open_count is None else ai_review_read
    if settings.review_page_v2_enabled:
        # K4: ONE contractor file per signing. It is built first (a failure leaves nothing issued), then kept once through the
        # one issuing path; the reply, the page's contractor button and the archive are the same bytes.
        from . import crs_completeness as completeness_mod
        from . import crs_one

        try:
            workbook, filename, record = crs_one.issue(
                review_run_id, scope, actor=scope.user_id or "unrestricted", ai_open_points=open_count, ai_review_acknowledged=ack)
        except (crs_issue_mod.IssueError, completeness_mod.Incomplete) as exc:
            raise HTTPException(status_code=409, detail=errors.safe_error(errors.CRS_NOT_FINISHED, str(exc))) from exc
    else:
        workbook, filename = _crs_workbook(review_run_id, scope, crs_export_mod.COPY_ISSUE)
        record = crs_issue_mod.archive(review_run_id, workbook, filename,
                                       actor=scope.user_id or "unrestricted",
                                       ai_open_points=open_count,
                                       ai_review_acknowledged=ack)
    return _xlsx_response(workbook, filename, {"X-Issued-Copy-Id": record["id"],
                                               "X-Issued-Sha256": record["sha256"]})


@app.get("/api/reviews/runs/{review_run_id}/crs/issued/{copy_id}",
         response_class=Response,
         responses={200: {"content": {_XLSX: {}}, "description": "One issued copy, byte for byte"},
                    **schemas.ERRORS_404, **schemas.ERRORS_409, **schemas.ERRORS_422})
def get_issued_crs(
    review_run_id: str,
    copy_id: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """PF5 (#885): one issued copy exactly as issued - refused if its bytes
    no longer match the recorded sha256. Read only."""
    reject_unknown_params(request, set())
    if submittal_review_mod.get_review_run(
            review_run_id, allowed_document_ids=scope.allowed_document_ids) is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no review run with that id"))
    try:
        found = crs_issue_mod.issued_bytes(review_run_id, copy_id)
    except crs_issue_mod.IssueError as exc:
        raise HTTPException(status_code=409, detail=errors.safe_error(
            errors.CRS_NOT_FINISHED, str(exc))) from exc
    if found is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no issued copy with that id"))
    if n := readable_refs_mod.copy_withheld(scope, review_run_id, copy_id):  # rule 5: ids only, as a carried comment
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.RULE_BOOK_NOT_READABLE, readable_refs_mod.copy_line(n)))
    record, data = found
    return _xlsx_response(data, record["filename"], {"X-Issued-Sha256": record["sha256"]})


@app.get("/api/reviews/runs/{review_run_id}/coverage",
         response_model=schemas.ClauseCoverage,
         responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def review_run_coverage(
    review_run_id: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """PF4 (#884): the run's applicable requirements, each in exactly one
    state - checked, sent to the engineer, not checked - with the checklist-
    covered ones apart, read from the run's own scope ledger. Clause and
    standard only where the caller may read the standard. Read only."""
    reject_unknown_params(request, set())
    if submittal_review_mod.get_review_run(
            review_run_id, allowed_document_ids=scope.allowed_document_ids) is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no review run with that id"))
    return clause_coverage_mod.for_screen(review_run_id, scope.allowed_document_ids)


@app.get("/api/reviews/runs/{review_run_id}/crs/preview",
         response_model=schemas.CrsPreview,
         responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def preview_review_crs(
    review_run_id: str,
    request: Request,
    copy: str = Query("internal", description="internal or company; contractor or issue"),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """The same Comment Resolution Sheet, as JSON a browser can render.

    A SIBLING OF THE DOWNLOAD, NOT A SECOND OPINION. Both routes compose
    through `_crs_content` and shape through `crs_export.build_crs_view`; the
    export then draws that view into the client's template. So the table an
    engineer reads on screen and the file the client receives cannot disagree
    about a row, a citation, a label or the recommended code - and
    `test_the_preview_rows_are_the_rows_in_the_workbook` holds them to it.

    THE SAME SCOPE AS THE EXPORT, AND READ ACCESS SUFFICES. Previewing writes
    nothing, changes no run and records no judgement, so it asks the question
    the export asks: may this caller read this submittal. A run they may not
    read is 404, indistinguishable from one that is not there.

    Contractor's Response comes back EMPTY rather than missing - it belongs
    to the contractor. Final Resolution is the company's: "Open"/"Closed" on
    a numbered comment (`crs_numbers`), empty on an unnumbered draft. The
    sheet has seven columns whether or not anyone has answered yet.
    """
    reject_unknown_params(request, {"copy"})
    copy = crs_copy_words.rule_check_copy(copy)
    rows, meta, _submittal_name, _stamp = _crs_content(review_run_id, scope, copy)  # 404 first for a run the caller may not read
    if copy == "issue" and (said := paper_issuer_mod.run_refusal(connect(), review_run_id)):  # a paper the COMPANY issued
        raise HTTPException(status_code=409, detail=errors.safe_error(errors.CRS_NOT_FINISHED, said))
    return crs_export_mod.build_crs_view(rows, meta)


def _crs_run_scope(review_run_id: str, scope: access.AccessScope) -> tuple[str, str, str]:
    """(crs scope key, printed label, submittal id) for a run the caller may
    read, or 404 - the same 404 for a run that is not there."""
    run = submittal_review_mod.get_review_run(
        review_run_id, allowed_document_ids=scope.allowed_document_ids)
    if run is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no review run with that id"))
    submittal_id = run["submittal_document_id"]
    crs_scope, label = _crs_scope_of(submittal_id)
    return crs_scope, label, submittal_id


def _crs_comment(review_run_id: str, crs_ref: str, scope: access.AccessScope) -> tuple[str, int]:
    """(crs scope key, seq) of a numbered comment that belongs to THIS run's
    submittal, or 404. A number from another submittal is 404,
    indistinguishable from one that is not there, exactly as an unreadable
    run is."""
    crs_scope, label, _submittal = _crs_run_scope(review_run_id, scope)
    parsed = crs_numbers_mod.parse_own_ref(crs_ref, label, crs_scope)
    record = crs_numbers_mod.get(crs_scope, parsed[1]) if parsed is not None and parsed[0] == label else None
    # rule 5: a number written on a paper or a review this caller may not open is not there for them (the run gate)
    if record is None or readable_refs_mod.records_from_gated_runs(scope, [record]):
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no CRS comment with that number on this run"))
    return crs_scope, parsed[1]


@app.post("/api/reviews/runs/{review_run_id}/crs/comments/{crs_ref}/status",
          response_model=schemas.CrsComment,
          responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_422})
def set_crs_comment_status(
    review_run_id: str,
    crs_ref: str,
    body: schemas.CrsCommentStatusUpdate,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Close (or re-open) one numbered CRS comment - its Final Resolution.

    ONLY THE REVIEWER CLOSES A COMMENT (industry practice): a signed-in
    caller who may read this run's submittal, recorded by name from the
    session, never from the body, with an optional closing note.
    """
    _require_named_reviewer(scope, "closing a comment")
    reject_unknown_params(request, set())
    crs_scope, seq = _crs_comment(review_run_id, crs_ref, scope)
    return crs_numbers_mod.set_status(crs_scope, seq, body.status,
                                      user_id=scope.user_id, note=body.note)


@app.put("/api/reviews/runs/{review_run_id}/crs/transmittals",
         response_model=schemas.CrsTransmittals,
         responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_422})
def set_crs_transmittals(
    review_run_id: str,
    body: schemas.CrsTransmittals,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """#725 F7: enter the CRS header's company and contractor transmittal
    numbers for this run. A signed-in reviewer who may read the run's
    submittal; "" clears one. The sheet prints exactly what was entered and
    nothing when nothing was - never an invented number."""
    _require_named_reviewer(scope, "entering a transmittal number")
    reject_unknown_params(request, set())
    saved = submittal_review_mod.set_crs_transmittals(
        review_run_id, company=body.company_transmittal, contractor=body.contractor_transmittal,
        allowed_document_ids=scope.allowed_document_ids)
    if saved is None:
        raise HTTPException(status_code=404, detail=errors.safe_error(
            errors.NOT_FOUND, "no review run with that id"))
    return saved


@app.post("/api/reviews/runs/{review_run_id}/crs/comments/{crs_ref}/response",
          response_model=schemas.CrsComment,
          responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_422})
def record_crs_comment_response(
    review_run_id: str,
    crs_ref: str,
    body: schemas.CrsCommentResponseUpdate,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Record the contractor's reply to one comment when it arrived some
    other way than the returned sheet. Recorded as entered by the signed-in
    engineer, so nobody reads it as the contractor's own entry. A reply with
    no code keeps none."""
    _require_named_reviewer(scope, "recording a reply")
    reject_unknown_params(request, set())
    crs_scope, seq = _crs_comment(review_run_id, crs_ref, scope)
    return crs_numbers_mod.set_response(
        crs_scope, seq, code=body.code, text=body.text, user_id=scope.user_id,
        source=crs_numbers_mod.SOURCE_RECORDED)


@app.get("/api/reviews/runs/{review_run_id}/crs/comments/{crs_ref}/history",
         response_model=schemas.CrsCommentHistory,
         responses={**schemas.ERRORS_404, **schemas.ERRORS_422})
def crs_comment_history(
    review_run_id: str,
    crs_ref: str,
    request: Request,
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Everything that happened to one numbered comment, oldest first: when
    it was numbered, every reply recorded or imported, every close and
    re-open - who and when. READ ONLY; read access suffices."""
    reject_unknown_params(request, set())
    crs_scope, seq = _crs_comment(review_run_id, crs_ref, scope)
    record = crs_numbers_mod.get(crs_scope, seq)
    events = crs_numbers_mod.history(crs_scope, seq)
    # A PERSON'S NAME, NEVER THEIR ID - the rule the sheet's "confirmed by"
    # already follows. An id with no user row left is shown as it is.
    ids = {e["by"] for e in events if e.get("by")}
    if ids:
        marks = ",".join("?" for _ in ids)
        names = {r["id"]: r["display_name"] for r in connect().execute(
            f"SELECT id, display_name FROM users WHERE id IN ({marks})", tuple(ids))}
        for e in events:
            e["by"] = names.get(e.get("by"), e.get("by"))
    return {"ref": record["ref"], "events": events}


#: A returned CRS is a small spreadsheet; anything larger is not one.
CRS_REPLY_MAX_BYTES = 10 * 1024 * 1024


@app.post("/api/reviews/runs/{review_run_id}/crs/reply",
          response_model=schemas.CrsReplyImport,
          responses={**schemas.ERRORS_401, **schemas.ERRORS_404, **schemas.ERRORS_422})
def import_crs_reply(
    review_run_id: str,
    request: Request,
    file: UploadFile = File(...),
    scope: access.AccessScope = Depends(access.current_scope),
):
    """Import the contractor's returned Comment Resolution Sheet.

    Each row is matched ONLY by its permanent number ("CRS-<no>-NNN" in Item
    No) - never by position - and must belong to this run's submittal. Its
    "Contractor's Response" is stored with the response code it leads with
    (Accepted / Accepted with comment / Rejected / Clarification needed), or
    with NO code when it leads with none: a reply is never read as agreement.
    Every row with an Item No is accounted for in exactly one count.

    Recorded as imported by the signed-in engineer. Statuses are NOT changed:
    a reply is not a closure - only the reviewer closes a comment.
    """
    from . import crs_reply
    _require_named_reviewer(scope, "importing a reply sheet")
    reject_unknown_params(request, set())
    crs_scope, label, _submittal = _crs_run_scope(review_run_id, scope)
    data = file.file.read(CRS_REPLY_MAX_BYTES + 1)
    if len(data) > CRS_REPLY_MAX_BYTES:
        raise HTTPException(status_code=422, detail=errors.safe_error(
            errors.INVALID_PARAMETER, "the file is larger than 10 MB; a CRS is not"))
    try:
        replies = crs_reply.read_replies(data)
    except crs_reply.ReplySheetError as exc:
        raise HTTPException(status_code=422, detail=errors.safe_error(
            errors.INVALID_PARAMETER, str(exc))) from exc

    counts = {"updated": 0, "updated_without_code": 0, "no_response": 0,
              "not_a_crs_number": 0, "other_submittal": 0, "unknown_number": 0}
    rows = []
    for reply in replies:
        parsed = crs_numbers_mod.parse_reply_ref(reply, label, crs_scope, _submittal)
        if parsed is None:
            key, outcome = "not_a_crs_number", "not a CRS number"
        elif parsed[0] != label:
            key, outcome = "other_submittal", crs_numbers_mod.refusal(reply)
        elif (record := crs_numbers_mod.get(crs_scope, parsed[1])) is None or (
                readable_refs_mod.records_from_gated_runs(scope, [record])):  # rule 5: withheld = not there, no write
            key, outcome = "unknown_number", "no such number"
        elif not reply["response"]:
            key, outcome = "no_response", "no response"
        else:
            code, text = crs_numbers_mod.parse_response(reply["response"])
            crs_numbers_mod.set_response(
                crs_scope, parsed[1], code=code, text=text, user_id=scope.user_id,
                source=crs_numbers_mod.SOURCE_IMPORT)
            key = "updated" if code else "updated_without_code"
            outcome = "updated" if code else "updated, no response code stated"
        counts[key] += 1
        rows.append({"row": reply["row"], "item": reply["item"][:80], "outcome": outcome})
    return {"rows_read": len(replies), **counts, "rows": rows}


# Order 69: the API description grouped by area, file responses typed. Docs only;
# a route with no area fails the description build (test_api_tags).
from . import api_tags as api_tags_mod  # noqa: E402

api_tags_mod.describe(app)
