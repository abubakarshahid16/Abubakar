"""Model factories for `test_aim_review_child.py`: module-level, so a review's child process (spawn) can import and call them.
Invented behaviour only; nothing here opens a socket or reads a real document."""

from __future__ import annotations

import os
import time

from app.aim_review.engine import FakeModel

KIND, SUBJECT = "datasheet", "dry_datasheet"


def normal() -> FakeModel:
    return FakeModel(kind=KIND, subject_key=SUBJECT)


class _Stuck(FakeModel):
    """Naming the paper never ends, in C code that holds the interpreter's lock (what froze the server on 7 Dec 2026)."""

    def ask(self, *, step: str, **kwargs):
        if step == "aim_identify":
            # for ever, unless a plant run bounds it (STUCK_TEST_SECONDS) so a failing run ends instead of hanging the session
            until = time.monotonic() + float(
                os.environ.get("STUCK_TEST_SECONDS") or "inf"
            )
            while time.monotonic() < until:
                sum(
                    range(300_000_000)
                )  # one builtin call holds the lock for about a second
        return super().ask(step=step, **kwargs)


def stuck() -> FakeModel:
    return _Stuck(kind=KIND, subject_key=SUBJECT)
