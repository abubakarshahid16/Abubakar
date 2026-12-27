"""WHAT EACH STEP OF ONE REPLY GAVE, kept so that a wrong answer can be traced to the first step that failed (owner, 27 Dec 2026: "break it into
parts ... find an actual reason").

Before this the app kept only the finished reply: nobody could say whether the deciding paper was never opened, opened and not used, or whether the
second writing made a right letter wrong. One file for each writing, `<data_dir>/reply-steps/<query id>-<time>.json`: per session its text word for
word, its seconds and calls, and the pages it had opened. It holds words of papers, so it stays on this computer beside the database, readable by its
user only, and no page, mail or log of the app shows it. A file that cannot be written never costs the reply."""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import errors
from .config import settings

FOLDER = "reply-steps"


def kept(query_id: str, run):
    """`run` as it is; after each session the file of this reply holds one step more."""
    steps: list[dict[str, Any]] = []
    one_at_a_time = threading.Lock()  # sessions may run side by side
    path = Path(settings.data_dir) / FOLDER / f"{re.sub(r'[^A-Za-z0-9-]', '_', query_id)}-{datetime.now(UTC):%Y%m%dT%H%M%S%f}.json"

    def one(system: str, task: str, reader, **kw):
        before = set(reader.opened)
        answer = run(system, task, reader, **kw)
        try:
            step = {"step": str(kw.get("step")), "ended": answer.ended, "model": answer.model, "seconds": round(answer.seconds, 1), "calls": answer.calls,
                          "opened": sorted([d, p] for d, p in set(reader.opened) - before), "text": answer.text}  # fmt: skip
            with one_at_a_time:
                steps.append(step)
                _write(path, {"query": query_id, "steps": steps})
        except Exception as exc:  # noqa: BLE001 - logged by type; the reply goes on without its record
            errors.fell_back("technical_query_steps: a step was not kept; the reply goes on", exc, None)
        return answer

    return one


def _write(path: Path, content: dict[str, Any]) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8", errors="backslashreplace") as f:
        json.dump(content, f, ensure_ascii=False)
    part.replace(path)
