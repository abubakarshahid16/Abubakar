"""Session-level guards, so a run that cannot prove anything says so.

Three things this file exists to prevent, all found by running the suite on a
clean machine for the first time.

1. WITHOUT MODELS THE SUITE FAILS 90 TIMES AND EXPLAINS NOTHING.
   The e5-small tokenizer is the prerequisite for chunking, so its absence
   cascades: 25 direct FileNotFoundError, then 65 downstream failures where a
   document could not be chunked and every assertion about its answers fell
   over. Ninety failures with one cause, and none of them said which.
   Now the session stops immediately with the command that fixes it.

2. A SKIPPED SUITE REPORTS SUCCESS.
   Nine tests guard themselves on model presence and skip when it is absent.
   That is correct behaviour for a single test and a disaster for a run: green
   ticks all the way down while the embedding and rerank paths were never
   exercised. Skips are now printed as a table with their reasons, and the
   count is stated in the summary rather than absorbed into the tick.

3. A SUITE THAT COLLECTS ALMOST NOTHING STILL PASSES.
   A broken conftest, a bad testpath or a filter typo can reduce a run to two
   tests and still exit zero. There is a floor: fewer than MINIMUM_TESTS
   actually executed is a failure, because a run that small has not tested the
   system regardless of what it reports.

4-5. See the fixtures below: the developer's database and the developer's
   `.env` never reach the suite.

6. A SUITE THAT SPENT REAL MONEY ON THE OWNER'S LAPTOP.
   The fixture named `_the_suite_does_not_read_the_developers_env` pinned
   only `auth_mode`. With REASONING_PROVIDER=claude, both STANDARDS_READER_*
   egress flags and a real key in `backend/.env`, test_reports.py made real,
   paid Anthropic calls, the spend ledger and response cache under
   `backend/data/` were the real ones, and 83 tests failed on that machine
   only. `env_isolation.isolate()` below runs at IMPORT, before any test
   module imports the application: every setting is the code's default,
   the environment variables that could configure the app are removed, and
   a network guard refuses anything but loopback.
"""

from __future__ import annotations

import gc
import os
import sys
import threading

import pytest

from app.config import settings

from tests import env_isolation

#: At import, not in a fixture: a test module imported during collection must
#: never see the developer's values, even for the length of an import.
_REMOVED_ENV = env_isolation.isolate(settings)
# V3: every child process a test starts (a script, the app in a subprocess) inherits the closed model port, so none of
# them can reach a real Ollama on a developer Mac. The in-process fixture below cannot reach a child; this does.
if not env_isolation.real_model_allowed():
    os.environ["OLLAMA_URL"] = env_isolation.DEAD_MODEL_URL
# The shared heavy-job lock (#680) is a machine-wide file; a test run must
# never take, wait on or collide with the real one. Tests of the lock itself
# pass an explicit path.
os.environ["HEAVY_JOB_LOCK"] = "off"
env_isolation.install_network_guard()

#: What the application opens at runtime. A missing file here is a setup
#: problem, not a test failure, and must be reported as one.
REQUIRED_MODEL_FILES = (
    ("e5-small tokenizer", lambda: settings.embed_model_dir / "tokenizer.json"),
    (
        "e5-small ONNX weights",
        lambda: settings.embed_model_dir / "onnx" / "model_qint8_avx512_vnni.onnx",
    ),
    ("reranker tokenizer", lambda: settings.embed_model_dir.parent / "reranker" / "tokenizer.json"),
    (
        "reranker ONNX weights",
        lambda: settings.embed_model_dir.parent / "reranker" / "onnx" / "model_quantized.onnx",
    ),
)

#: A floor on tests actually EXECUTED. Set well below the current count so it
#: does not need editing for every new test, but high enough that a collapsed
#: run cannot pass. The suite is at 409; anything under 300 means something
#: went wrong with collection rather than with the code.
MINIMUM_TESTS = 300

# --------------------------------------------------------------------------- the garbage collector and the tests' own weight
# WHY (24 Dec 2026). Python's full garbage collection stops EVERY thread and walks every object alive. Collecting this suite leaves about
# 1.5 million (53,000 tests, their parameters, their modules), so one collection stopped the process for 0.6 to 1.1 s on a build machine, at
# any moment. Two tests that time how fast the server answers beside a background job went red on that pause (health 1.019 s against 1.0,
# median 0.007), and the pause is the suite's, not the app's: a server holds none of the tests (the app's own modules, imported while collecting, are set apart with them). So the collector rests while the tests
# are collected, and what collection made is then set apart (`gc.freeze`): it lives until the end anyway. Everything a test makes itself is
# still collected, so a pause the APP causes is still seen.


@pytest.hookimpl(wrapper=True)
def pytest_collection(session: pytest.Session):
    gc.disable()
    try:
        return (yield)
    finally:
        gc.collect()
        gc.freeze()
        gc.enable()


def _minimum() -> int:
    """Overridable, so the guard can be PROVEN to fire.

    A check nobody has watched fail is not a check - that is the lesson of the
    whole honesty audit. Setting RAGINTEL_MIN_TESTS absurdly high plants the
    defect this guard exists to catch, without editing code.
    """
    #: The pre-rename name is still accepted. If a shell profile or CI job
    #: still exports NABAA_MIN_TESTS, dropping it would not error - the
    #: override would just stop applying and the guard would run at its
    #: default, which is the failure this variable exists to make visible.
    return int(
        os.environ.get(
            "RAGINTEL_MIN_TESTS", os.environ.get("NABAA_MIN_TESTS", MINIMUM_TESTS)
        )
    )


def pytest_sessionstart(session: pytest.Session) -> None:
    """Stop before the cascade, with the fix."""
    missing = [name for name, path in REQUIRED_MODEL_FILES if not path().exists()]
    if not missing:
        return

    raise pytest.UsageError(
        "\n\nThe local models are not staged, so this suite cannot prove anything.\n"
        "Missing:\n  - "
        + "\n  - ".join(missing)
        + "\n\nFix it with:\n    python scripts/fetch_models.py\n\n"
        "Stopping here on purpose. Without these the run produces about ninety\n"
        "failures with one cause, and nine silent skips that let the embedding\n"
        "and rerank paths go untested behind a green tick.\n"
    )


@pytest.fixture(autouse=True, scope="session")
def _the_suite_does_not_read_the_developers_env():
    """Refuse to run if any egress switch, key or secret reached the session.

    WHAT THIS USED TO SAY, AND WHY IT WAS FALSE. The name promised the suite
    did not read `backend/.env`; the body pinned `auth_mode` and nothing else.
    Every other value in that file - the reasoning provider, both Claude egress
    flags, the Anthropic key, the SMTP and market switches, the spend-ledger
    and cache paths - still reached the tests. On the owner's laptop that
    meant real, paid Anthropic calls from test_reports.py and 83 failures
    nobody else could reproduce (honesty audit entry 77).

    NOW. `env_isolation.isolate(settings)` runs when this file is imported:
    the `Settings` class stops reading any env file, every variable in
    `os.environ` that names a setting (or that the app reads directly:
    ANTHROPIC_API_KEY, STANDARDS_READER_*, RAG_LIVE_WRITER) is removed, and
    every field of the live `settings` is reset to the code's default. This
    fixture is the check on that: it FAILS the session if any field in
    `env_isolation.EGRESS_SAFE` is not at its safe value.

    The history that started this fixture still holds. `env_file` was once a
    relative path, so the same commit reported 32 failures from `backend/`
    and 0 from the repo root, depending on whether AUTH_MODE=demo_required
    was read. The suite tests `disabled` by default; `demo_required` is tested
    DELIBERATELY by fixtures that set it (test_access_routes.py,
    test_auth_required_mode.py). A test that needs an egress flag on sets it
    itself, with a fake transport, and monkeypatch undoes it.
    """
    unsafe = env_isolation.unsafe_fields(settings)
    if unsafe:
        pytest.exit(
            "test settings are not isolated from this machine; unsafe fields: "
            + ", ".join(unsafe), returncode=3)
    yield


@pytest.fixture(autouse=True)
def _import_path_is_put_back():
    """A folder one test puts on `sys.path` is gone before the next test runs.

    A test left a made-up `app` package first on the path. Every helper process a later test in the same worker
    started inherits that path, found the made-up package and died with "No module named app.extract": 3 or 4 failures
    that came and went with the order of the tests (27 Dec 2026).
    """
    before = list(sys.path)
    yield
    sys.path[:] = before


@pytest.fixture(autouse=True)
def _a_test_cannot_leave_the_process_settings_changed():
    """Every field of the process-wide `settings` is put back after each test.

    Some tests (and the bench scripts' `main()` through `use_settings_of`) assign
    `settings.<field>` directly, with no restore; every later test on that worker
    then ran with other values (upload gate 400, the live database path, switches
    on that should be off). Snapshot before, restore after, only the fields that
    changed (by equality), so nothing is copied; no setting holds a list or dict today. `settings`
    is the one instance (`SettingsExt` is a base class of it).
    """
    from app.config import settings as live

    names = list(type(live).model_fields)
    before = {n: getattr(live, n) for n in names}
    yield
    for n in names:
        now = getattr(live, n)
        if now != before[n]:
            setattr(live, n, before[n])


@pytest.fixture(autouse=True)
def _every_test_starts_with_an_empty_search_cache():
    """A search result kept for repeat questions never carries from one test's library into the next."""
    from app import search

    search.clear_search_cache()
    yield
    search.clear_search_cache()


@pytest.fixture(autouse=True)
def _a_test_cannot_leave_the_process_marked_as_a_server():
    """A test that starts and stops the whole app leaves this process marked as THE server and as stopping: a later test's paper
    would then go to a reading process that is closed (`helper_process`). The mail job keeps its stop mark too: a later test that runs
    an import by hand found it "queued" for ever (six tests of test_tq_live_fix, 25 Dec 2026). A helper process that is still up goes
    on reading the database of the test that began it: a later test on that worker got nothing (test_app_speed_review_list, 25 Dec 2026)."""
    from app import gmail_import_jobs, helper_process, live_guard, technical_query_check_mail

    before = os.environ.get(live_guard.SERVER_ENV)
    yield
    if before is None:
        os.environ.pop(live_guard.SERVER_ENV, None)
    else:
        os.environ[live_guard.SERVER_ENV] = before
    for helper in (helper_process.READING, helper_process.LOOKUP, helper_process.TABLE):
        if helper._process is not None:
            helper.end_now()
            helper.stop()
    helper_process.open_all()
    if not any(t.name == "gmail-import" for t in threading.enumerate()):  # one that is still ending must see the mark
        gmail_import_jobs._stop.clear()
    if not any(t.name == "technical-query-check-mail" for t in threading.enumerate()):  # the same mark of the check mail
        technical_query_check_mail._stop.clear()


@pytest.fixture(autouse=True)
def _a_test_cannot_leave_the_keyword_index_marked_as_not_compared():
    """A test in which the comparison at the start fails (`fts_index.recount_documents`) leaves its mark in the environment, as the
    app means it to. Every later test on that worker then found its own index "not up to date": 13 tests of the library transfer
    failed when they ran after test_app_speed_word_search (25 Dec 2026). Each test begins without the mark and leaves none."""
    from app import fts_index

    os.environ.pop(fts_index.NOT_COMPARED_ENV, None)
    yield
    os.environ.pop(fts_index.NOT_COMPARED_ENV, None)


@pytest.fixture
def paid_api_wire(monkeypatch):
    """For tests of the paid Claude API's OWN wire handling (host checks, logging, error words, the old routes' caps): lifts the
    Claude-only refusal of `reader_transport` (`_PAID_API_REFUSED`) for this test only. Production has no such switch (owner,
    16 Dec 2026: no paid Claude API); `test_claude_only_no_api_no_local.py` proves the refusal is on."""
    from app import reader_transport

    monkeypatch.setattr(reader_transport, "_PAID_API_REFUSED", False)


@pytest.fixture(autouse=True, scope="session")
def _the_old_local_paths_through_the_test_seam():
    """Claude-only reasoning (16 Dec 2026): the running app never reasons locally and the switch LOCAL_REASONING_ENABLED is retired.
    The suite's older tests were written for the local paths: for the whole session (as the switch's old pin was) they reach them
    through the TEST SEAM `claude_only._LOCAL_FOR_TESTS`, never through the switch. The Claude-only tests set the seam False (the
    running app's value) with monkeypatch, which puts it back after each."""
    from app import claude_only

    claude_only._LOCAL_FOR_TESTS = True
    yield
    claude_only._LOCAL_FOR_TESTS = False


@pytest.fixture(autouse=True)
def _a_test_cannot_leave_a_sign_in_resolver_behind():
    """The identity resolver (`access._resolve_user_id`) is put back after each test.

    Many tests sign a user in with `access.set_user_resolver(lambda request: "eng-1")` and no restore (the shared `_signed_in`
    helper of test_model_matching does). Every later test on that worker then had a signed-in engineer on a request that carries
    no cookie: the Gmail connection return answered 403 ("started by another person") instead of 401 ("sign in") only when
    test_standards_acquisition ran before test_tq_g_feature_off (integrator, 26 Nov 2026). Snapshot before, restore after."""
    from app import access

    before = access._resolve_user_id
    yield
    access._resolve_user_id = before


@pytest.fixture(autouse=True)
def _no_test_reads_the_local_edition_cutoff(tmp_path, monkeypatch):
    """Order 14 lane G: a contract's real edition cutoff lives in a git-ignored local file (`standard_editions.LOCAL_POLICY_FILE`,
    or the file EDITION_CUTOFF_FILE names). No test may read it: its contract names would print in an assertion diff. Every test
    sees no local file and no such variable; a test that needs a cutoff writes an invented one itself."""
    from app import standard_editions

    monkeypatch.setattr(
        standard_editions,
        "LOCAL_POLICY_FILE",
        tmp_path / "no-edition-cutoff.local.json",
    )
    monkeypatch.delenv("EDITION_CUTOFF_FILE", raising=False)


@pytest.fixture(autouse=True)
def _fresh_ollama_probe_state():
    """The Ollama probe answer is cached for 30 s and its HTTP client is shared
    (#626); the answer model's list is kept for a minute (`answer_model_choice`).
    None may leak from one test into the next."""
    from app import answer_model_choice, metrics, model_transport
    metrics.reset_ollama_cache()
    answer_model_choice.forget()
    model_transport.close_shared_client()
    yield
    metrics.reset_ollama_cache()
    answer_model_choice.forget()
    model_transport.close_shared_client()


@pytest.fixture(autouse=True)
def _fresh_login_limiter():
    """The sign-in failure limiter is process-wide on purpose (one budget per
    email and per client host), and every `TestClient` request comes from the
    same host, "testclient". A test that fills that host bucket - the
    fresh-email-per-request test in test_auth.py does - left it full for up to
    `auth_lockout_seconds`, so any later test in the same worker that signed in
    got 429 `rate_limited` (CI run 42679962305, test_review_code.py). Each test
    starts and ends with an empty limiter; the product limiter is unchanged."""
    from app import auth

    auth.reset_limiter()
    yield
    auth.reset_limiter()


@pytest.fixture(autouse=True)
def _ai_first_numbers_are_off_unless_a_test_asks_for_them(monkeypatch, request):
    """AI-first numbers (`aim_review.updates.ai_first`, ON in the app) are OFF in a
    test that does not ask for them, so the whole suite keeps proving that the way
    back (switch off) is the code as before. A test that asks (the `ai_first`
    fixture) runs with it on."""
    from app.config import settings

    on = "ai_first" in request.fixturenames
    monkeypatch.setattr(settings, "aim_ai_first_numbers_enabled", on, raising=False)


@pytest.fixture
def ai_first(monkeypatch):
    """AI-first numbers on (`aim_review.updates.ai_first`)."""
    from app.config import settings

    monkeypatch.setattr(settings, "aim_ai_first_numbers_enabled", True, raising=False)


@pytest.fixture(autouse=True)
def _the_local_answer_cache_is_off_unless_a_test_asks_for_it(monkeypatch):
    """No stored model answer is reused (or written) by a test that did not
    ask: with a model server running, `model_identity` would answer and a
    reused answer would change how many calls a test sees. The cache's own
    tests put `model_identity` back to a fixed value on purpose."""
    from app import ai_task_runner

    ai_task_runner._IDENTITY_MEMO.clear()
    monkeypatch.setattr(ai_task_runner, "model_identity", lambda requested: None)
    yield
    ai_task_runner._IDENTITY_MEMO.clear()


@pytest.fixture(autouse=True)
def _the_engines_model_list_is_not_asked_unless_a_test_asks_for_it():
    """`ai_task_runner.model_status` asks the engine which models it holds (cached
    60 s). A test that did not set that up must not depend on the machine's own
    Ollama: with a model server running that lacks the configured tag, the AI
    steps would run on another model and a dashboard warning would appear (this
    failed `test_metrics` on a developer Mac while CI, with no engine, was green).
    "Cannot be asked" is cached as the answer of a machine with no engine; the
    fall-back tests clear the cache and fake the engine themselves."""
    import time

    from app import ai_task_runner

    ai_task_runner._tags_cache["entry"] = (time.monotonic() + 1e9, None)
    ai_task_runner._logged.clear()
    yield
    ai_task_runner._tags_cache.clear()
    ai_task_runner._logged.clear()


@pytest.fixture(autouse=True)
def _no_test_reaches_past_loopback():
    """Fail, by name, any test that tried to open a non-loopback socket.

    The network guard (env_isolation.install_network_guard) refuses the
    connection with an OSError, which is what the code would see offline -
    and a caller that catches OSError and falls back would hide that. So the
    attempt is recorded and checked here.
    """
    env_isolation.take_attempts()
    yield
    attempts = env_isolation.take_attempts()
    if attempts:
        pytest.fail("this test tried to leave the machine: " + "; ".join(attempts))


@pytest.fixture(autouse=True)
def _every_test_has_its_own_spend_ledger_and_cache(tmp_path, monkeypatch):
    """A fresh Claude spend ledger and response cache for EVERY test (V3, review R72).

    The session fixture points `claude_spend_log` at ONE file per worker, so a row one test appended was read by a later
    test on the same worker (`claude_spend.entries() == []` failed in some full runs, depending on which tests shared a
    worker). A test that sets its own path still wins: its own monkeypatch runs after this one.
    """
    monkeypatch.setattr(settings, "claude_spend_log", tmp_path / "claude_spend.jsonl")
    monkeypatch.setattr(settings, "claude_cache_dir", tmp_path / "claude_cache")
    yield


@pytest.fixture(autouse=True)
def _no_test_reaches_the_real_local_model(monkeypatch):
    """No test may talk to a REAL Ollama on this machine (V2, 15 Nov).

    `ollama_url` is pinned to http://127.0.0.1:11434 and the network guard lets loopback through, so on a developer Mac
    that runs Ollama a test that reaches the model transport without a fake REALLY called the model: a 22 GB model was
    found loaded for 5 hours after a full run. In CI nothing listens there, so the same tests already see a refused
    connection; this makes a developer machine see the same. The REAL transport is refused (httpx.MockTransport and the
    tests' own fakes of model_transport are untouched). Set ALLOW_REAL_LOCAL_MODEL_IN_TESTS=1 to turn the guard off on
    purpose.
    """
    import os

    if os.environ.get("ALLOW_REAL_LOCAL_MODEL_IN_TESTS") == "1":
        yield
        return
    import httpx

    real = httpx.HTTPTransport.handle_request

    def handle(self, request):
        if request.url.port == 11434:
            raise httpx.ConnectError("a test may not reach the real local model (conftest guard)", request=request)
        return real(self, request)

    real_async = httpx.AsyncHTTPTransport.handle_async_request

    async def handle_async(self, request):
        if request.url.port == 11434:
            raise httpx.ConnectError("a test may not reach the real local model (conftest guard)", request=request)
        return await real_async(self, request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle_async)
    yield


@pytest.fixture(autouse=True, scope="session")
def _the_model_tier_is_off_unless_a_test_asks_for_it():
    """Pin `match_enabled` off for the suite, for the same reason as above.

    The model tier in `comparison.run_comparison` posts to Ollama. Left on, the
    suite's answer would depend on whether a model server happened to be
    running on the machine at the time: up, and comparison tests make real
    calls and take minutes; down, they pass quickly through
    `model_unavailable` - the same test, two different things being exercised,
    and nothing on the report to say which.

    The tier's own tests turn it on deliberately and stub the transport, which
    is the claim they are making. Everything else runs with it off.
    """
    settings.match_enabled = False
    yield


@pytest.fixture(autouse=True, scope="session")
def _the_startup_warmup_is_off_unless_a_test_asks_for_it():
    """Pin `startup_warmup` off, for the reason `match_enabled` is pinned.

    Every `with TestClient(app)` runs the lifespan. Left on, each one would
    start a background thread loading two ONNX models and harvesting acronyms
    while the test ran - CPU contention and a thread racing the test's own
    teardown, in hundreds of tests that are not about warm-up. The warm-up's
    own tests (test_perf_quick_wins.py) turn it on deliberately.
    """
    settings.startup_warmup = False
    yield


@pytest.fixture(autouse=True, scope="session")
def _never_the_developers_database(tmp_path_factory):
    """Point the DEFAULT database at a temp file for the whole session.

    4. A TEST THAT PASSES ONLY BECAUSE A DATABASE HAPPENS TO EXIST.
       `backend/data/rag_intelligence.sqlite` is 62 MB on a development machine and absent
       in CI. Two test files had no storage fixture of their own, so here they
       opened the real corpus and passed, and in CI they opened an empty file
       and raised `no such table: chunks` twenty times. The suite reported 756
       passing locally and 736 in CI, and the LOCAL number was the wrong one.

       Same shape as the three above: a check that appears to pass because of
       state nobody declared. Redirecting the default makes a forgotten fixture
       fail HERE, exactly as it fails in CI, instead of waiting for a pull
       request to find it.

       Nothing is created. A file that forgets `init_db()` gets an empty
       database and fails loudly, which is the point. Tests with their own
       `temp_storage` override this per test and are unaffected.
    """
    from app import db
    from app import access

    session_dir = tmp_path_factory.mktemp("ragintel-session")
    settings.data_dir = session_dir
    settings.upload_dir = session_dir / "uploads"
    settings.db_path = session_dir / "session.sqlite"
    #: The Claude spend ledger and response cache defaulted to backend/data -
    #: the REAL ledger that enforces the owner's USD 20 cap, and the real
    #: cache. A test that forgets its own tmp_path must still never read or
    #: write them.
    settings.claude_spend_log = session_dir / "claude_spend.jsonl"
    settings.claude_cache_dir = session_dir / "claude_cache"
    outside = env_isolation.paths_outside(settings, session_dir)
    assert not outside, f"session paths outside the temp dir: {outside}"
    db.reset_connection()
    yield
    db.reset_connection()


def pytest_terminal_summary(terminalreporter, exitstatus, config) -> None:
    """Print every skip with its reason, and state the count plainly.

    A skip is not a pass. Absorbed into the tick it is indistinguishable from
    one, which is how a run with the whole embedding path skipped looked
    healthy.
    """
    skipped = terminalreporter.stats.get("skipped", [])
    if not skipped:
        terminalreporter.write_line("")
        terminalreporter.write_line("no tests were skipped - the whole suite ran", green=True)
        return

    terminalreporter.write_line("")
    terminalreporter.write_sep("=", f"{len(skipped)} SKIPPED - these proved nothing")
    for report in skipped:
        reason = ""
        if isinstance(getattr(report, "longrepr", None), tuple) and len(report.longrepr) == 3:
            reason = str(report.longrepr[2]).replace("Skipped: ", "")
        terminalreporter.write_line(f"  {report.nodeid}")
        terminalreporter.write_line(f"      reason: {reason or 'not stated'}")


def _is_full_run(config: pytest.Config) -> bool:
    """Was this a whole-suite run, or a deliberate subset?

    The floor must not fire on `-k something` or a single file - that is how a
    developer works, and a guard that punishes normal use gets disabled. It
    applies only when the whole suite was asked for, which is the case CI runs
    and the case where a collapsed collection would otherwise pass.
    """
    if config.getoption("keyword") or config.getoption("markexpr"):
        return False
    # `args` holds the paths given on the command line; empty means testpaths
    # from pytest.ini, i.e. everything.
    given = [a for a in config.args if not a.startswith("-")]
    return not given or given == list(config.getini("testpaths"))


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """A run too small to have tested anything is a failure, not a pass."""
    if exitstatus != 0:
        return  # already failing; do not mask the real reason
    if not _is_full_run(session.config):
        return
    if session.testscollected < _minimum():
        session.exitstatus = 1
        print(
            f"\n\nFLOOR NOT MET: only {session.testscollected} tests were "
            f"collected on a FULL run, expected at least {_minimum()}.\n"
            "A run this small has not tested the system, whatever it reports. "
            "Check collection, testpaths and conftest import errors.\n"
        )


@pytest.fixture
def old_crs_path(monkeypatch):
    """OPT-IN, never autouse: the test pins the comment sheet as the earlier code made it, the way back of the owner's AI-first
    decision of 7 Dec 2026 (CRS_AI_FIRST_ENABLED=false: code's grouping, wording, holds and classes). The AI-first output itself is
    pinned by test_o14_ai_first.py."""
    from app.config import settings

    monkeypatch.setattr(settings, "crs_ai_first_enabled", False)
