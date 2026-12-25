"""Start the API.

Use this rather than invoking uvicorn directly. Two of the settings here
cannot be applied from inside the ASGI application:

  * `server_header=False` - uvicorn writes `Server: uvicorn` at the HTTP
    protocol layer, AFTER the app has returned its headers, so the response
    middleware cannot remove it. Suppressing it requires the server config.
    A test using TestClient will never see this header at all, which is how
    it was reported fixed while still being sent.
  * `host` - bound to loopback so document text is never reachable from the
    network.
  * `timeout_graceful_shutdown` - without it, Ctrl+C waits forever for any
    request the browser still holds open, and the operator has to press it
    a second time to force quit. Five seconds, then open requests are cut.

    python run.py
"""

from __future__ import annotations

import sys

#: The version every pin in requirements.txt was resolved against.
#: onnxruntime 1.29.0 and numpy 2.5.3 ship per-minor-version wheels, so a
#: different 3.x resolves to different binaries - or to none at all, and the
#: failure then surfaces from inside a wheel as an opaque import error rather
#: than as "you are on the wrong Python". Checked here, before anything heavy
#: is imported, so the message is the first thing the operator sees.
REQUIRED_PYTHON = (3, 12)


def check_python() -> None:
    if sys.version_info[:2] != REQUIRED_PYTHON:
        want = ".".join(str(n) for n in REQUIRED_PYTHON)
        have = ".".join(str(n) for n in sys.version_info[:3])
        raise SystemExit(
            f"\nThis project requires Python {want}. You are running {have}.\n"
            f"  interpreter: {sys.executable}\n\n"
            f"Every pin in backend/requirements.txt was resolved against "
            f"{want}; onnxruntime and numpy ship per-minor-version wheels, so "
            f"another version installs different binaries or none at all.\n\n"
            f"Create the virtual environment with {want} explicitly:\n"
            f"    py -{want} -m venv .venv          (Windows)\n"
            f"    python{want} -m venv .venv        (macOS / Linux)\n"
        )


check_python()

import uvicorn  # noqa: E402 - after the version check, deliberately

from app.config import settings  # noqa: E402


#: How long one Ctrl+C waits for open requests before stopping anyway.
GRACEFUL_SHUTDOWN_SECONDS = 5


def _keep_oauth_code_out_of_the_access_log() -> None:
    """The Gmail return address carries a one-time code in its query string: that one request line is never logged (reviewer's M4); every
    other request is logged exactly as before."""
    import logging

    class _NoOauthCallback(logging.Filter):
        def filter(self, record: logging.LogRecord) -> bool:
            return "/providers/gmail/oauth/callback" not in record.getMessage()

    logging.getLogger("uvicorn.access").addFilter(_NoOauthCallback())


#: Seconds a thread keeps Python's one turn while another asks for it (Python's own: 0.005). A thread gives its turn up at every database
#: row it reads, so a list beside a busy thread takes this long FOR EACH ROW. A fifth of it makes every page and search that much
#: quicker beside other work, for about 4% of pure computing (measured 25 Dec 2026).
TURN_SECONDS = 0.001


def main() -> None:
    sys.setswitchinterval(TURN_SECONDS)
    # THE SERVER OWNS THE LIVE DATABASE. Marked here and only here, before the
    # app is imported, so `db.connect()` lets this process - and the worker
    # processes it spawns, which inherit the environment - open the live file.
    # Every other process must pass live_guard.prepare_live_write first.
    from app import live_guard

    live_guard.mark_server_process()
    # Order 252: a native crash (bus error, segfault) leaves every thread's stack in a file.
    from app import crash_log

    crash_log.enable(settings.data_dir / "logs" / "native-crash.log")
    # Order 218.1: follow the whole pipeline in debug/live.log. This MUST stay before
    # uvicorn imports the app: modules doing `from .x import f` must bind the wrapped f.
    if settings.review_debug:
        from app import review_trace

        review_trace.install_live()
    _keep_oauth_code_out_of_the_access_log()
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        server_header=False,
        date_header=True,
        log_level="info",
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
    )


if __name__ == "__main__":
    main()
