"""HOW LONG EVERY REQUEST TOOK (owner, 27 Dec 2026: structured log, request tracing, the p95 of each page).

One line for each request, in `<data>/logs/requests.jsonl`, a new file each day, kept for `DAYS_KEPT` days:

    {"at": "2026-12-27T10:15:02Z", "id": "9f0c2a7b61de", "method": "GET", "route": "/api/documents/{document_id}",
     "status": 200, "first_ms": 41.2, "ms": 44.0, "beside": 3}

`first_ms` is the wait until the answer began, `ms` until its last byte: a chat answer that is written while one reads is long and not slow.
`beside` is how many other requests were being answered when this one came in, so a slow page can be told from a busy moment.

NO DOCUMENT IS IN IT. The route is the pattern in the code, never the address asked for: an address can hold an id or a search word. No
user, no words, no file name.

THE NUMBER (`id`) is made here for each request, goes back in the header `X-Request-ID`, and stands beside a failure in the app's log
(`errors.record_failure`), so one slow or failed press can be found in both. A number sent by the browser is not used.

Only the server writes it (`live_guard.is_server_process`); a script or a test that opens the app does not. A log that cannot be written
never disturbs an answer: that is said once in the server's log. Read it with `scripts/request_times.py`.
Way back: REQUEST_TIMES_ENABLED=false.
"""

from __future__ import annotations

import contextlib
import json
import logging
import time
import uuid
from collections.abc import Iterable, Iterator
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

from . import live_guard
from .config import settings

log = logging.getLogger("uvicorn.error")

DAYS_KEPT = 90  # docs/security/logging.md
HEADER = b"x-request-id"
#: No route in the code fits the address (a 404), or a check in front refused the request before a route was looked for.
NO_ROUTE = "(no route)"

#: The number of the request being answered, for the app's own log. A plain function route runs in a copy of the context, so it sees it too.
current: ContextVar[str | None] = ContextVar("request_id", default=None)


def folder() -> Path:
    return settings.data_dir / "logs"


class _Book:
    """The file being written. It follows `settings.data_dir`, like `errors.logger`."""

    def __init__(self) -> None:
        self._handler: TimedRotatingFileHandler | None = None
        self._said = False

    def write(self, line: dict) -> None:
        try:
            target = folder().resolve() / "requests.jsonl"
            if self._handler is None or self._handler.baseFilename != str(target):
                self.close()
                target.parent.mkdir(parents=True, exist_ok=True)
                self._handler = TimedRotatingFileHandler(
                    target,
                    when="midnight",
                    backupCount=DAYS_KEPT,
                    encoding="utf-8",
                    utc=True,
                )
                self._handler.handleError = self._failed  # type: ignore[method-assign]
            words = json.dumps(line, separators=(",", ":"))
            self._handler.emit(
                logging.LogRecord("requests", logging.INFO, "", 0, words, None, None)
            )
        except OSError as exc:
            self._say(exc)

    def _failed(self, _record: logging.LogRecord) -> None:
        import sys

        self._say(sys.exc_info()[1])

    def _say(self, exc: BaseException | None) -> None:
        if not self._said:
            self._said = True
            log.warning(
                "the times of requests cannot be written (%s)", type(exc).__name__
            )

    def close(self) -> None:
        if self._handler is not None:
            self._handler.close()
            self._handler = None


book = _Book()


class RequestTimes:
    """Plain ASGI, around every check in `main.py`. Only `ai_words.PlainAiNames` stands outside of it, by its own rule: the moment in
    which that changes the words of a finished answer is in `ms`, not in `first_ms`."""

    def __init__(self, app) -> None:
        self.app = app
        self.beside = 0

    async def __call__(self, scope, receive, send) -> None:
        if (
            scope["type"] != "http"
            or not settings.request_times_enabled
            or not live_guard.is_server_process()
        ):
            await self.app(scope, receive, send)
            return
        number = uuid.uuid4().hex[:12]
        token = current.set(number)
        began, first, status = time.perf_counter(), None, None
        beside = self.beside
        self.beside += 1

        async def answer(message) -> None:
            nonlocal first, status
            if message["type"] == "http.response.start":
                first, status = time.perf_counter(), message["status"]
                message = {
                    **message,
                    "headers": [
                        *message.get("headers", []),
                        (HEADER, number.encode()),
                    ],
                }
            await send(message)

        try:
            await self.app(scope, receive, answer)
        except Exception as exc:
            # the plain "internal error" is sent outside of here, without the number: this line ties it to the traceback that follows
            log.warning("request %s broke off (%s)", number, type(exc).__name__)
            raise
        finally:
            self.beside -= 1
            current.reset(token)
            ended = time.perf_counter()
            book.write(
                {
                    "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "id": number,
                    "method": scope["method"],
                    "route": getattr(scope.get("route"), "path", None) or NO_ROUTE,
                    "status": status,  # None: it broke off before an answer began
                    "first_ms": None
                    if first is None
                    else round((first - began) * 1000, 1),
                    "ms": round((ended - began) * 1000, 1),
                    "beside": beside,
                }
            )


# ------------------------------------------------------------------ reading


def lines(where: Path, since: datetime) -> Iterator[dict]:
    """The lines from `since` on. A line cut off by a stop of the server is left out."""
    for path in sorted(where.glob("requests.jsonl*")):
        with contextlib.suppress(OSError):
            if datetime.fromtimestamp(path.stat().st_mtime, UTC) < since:
                continue
            with path.open(encoding="utf-8") as file:
                for raw in file:
                    try:
                        line = json.loads(raw)
                        at = datetime.fromisoformat(line["at"])
                    except (ValueError, KeyError, TypeError):
                        continue
                    if at >= since:
                        yield line


def share(values: list[float], part: float) -> float:
    """The time that `part` of the requests stayed at or under (nearest rank): of 20, the 95% is the 19th."""
    ordered = sorted(values)
    return ordered[max(0, -(-len(ordered) * round(part * 100) // 100) - 1)]


def by_route(found: Iterable[dict]) -> list[dict]:
    """Each route with its count, the middle and the 95% of its waits, the worst, and how many answers failed; the slowest first."""
    waits: dict[str, list[float]] = {}
    failed: dict[str, int] = {}
    for line in found:
        name = f"{line.get('method')} {line.get('route')}"
        status, first = line.get("status"), line.get("first_ms")
        waits.setdefault(name, []).append(
            float(first if first is not None else line.get("ms") or 0)
        )
        failed[name] = failed.get(name, 0) + (status is None or status >= 500)
    return sorted(
        (
            {
                "route": name,
                "count": len(ms),
                "p50_ms": share(ms, 0.5),
                "p95_ms": share(ms, 0.95),
                "worst_ms": max(ms),
                "failed": failed[name],
            }
            for name, ms in waits.items()
        ),
        key=lambda row: -row["p95_ms"],
    )


def summary(hours: float, where: Path | None = None) -> list[dict]:
    return by_route(
        lines(where or folder(), datetime.now(UTC) - timedelta(hours=hours))
    )
