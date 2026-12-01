"""The file queue between a review run and the MCP server (`host_model`, `scripts/mcp_review_server.py`). STANDARD LIBRARY ONLY and
no import of the app: the MCP server loads this one file by its path, so that process never reads the app's settings or its key.
What the files are and when they are removed: `host_model`'s docstring. No socket, no database, no model here."""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

#: A Claude app asked for work within this many seconds: it is connected.
ALIVE_SECONDS = 180


def _write_atomic(path: Path, body: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def touch_alive(root: Path) -> None:
    # written whole and swapped in: a reader never sees the file half written (it read "" now and then, and a running review
    # stopped with "host not connected" although the app was asking for work)
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f".alive.{uuid.uuid4().hex}.tmp"
    tmp.write_text(str(time.time()), encoding="utf-8")
    tmp.replace(root / "alive")


def host_alive(root: Path, now: float | None = None) -> bool:
    if (
        root / "disconnect"
    ).exists():  # "Disconnect" was pressed: no step is handed over, whatever still asks for work
        return False
    try:
        seen = float((root / "alive").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    return (now if now is not None else time.time()) - seen <= ALIVE_SECONDS


# ------------------------------------------------------------------ a step's pictures (files beside the queue, removed with the step)

#: The most pictures one step carries, and the largest one (bytes): a bigger picture is not written and the step says so.
MAX_IMAGES, MAX_IMAGE_BYTES = 4, 4_000_000
#: A picture younger than this is never swept as a leftover (the sweep runs every second; the request follows the picture).
IMAGE_GRACE_SECONDS = 120


def write_images(root: Path, rid: str, images) -> list[Path]:
    """The step's pictures written under `images/` (PNG bytes), swapped in whole. Raises ValueError for too many or too large."""
    images = list(images or ())
    if len(images) > MAX_IMAGES or any(len(i) > MAX_IMAGE_BYTES for i in images):
        raise ValueError("too many pictures for one step, or one too large")
    out = []
    for n, data in enumerate(images, start=1):
        path = Path(root) / "images" / f"{rid}.{n}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        tmp.write_bytes(bytes(data))
        tmp.replace(path)
        out.append(path)
    return out


def images_of(root: Path, request: dict) -> list[bytes]:
    """The pictures a waiting step names, read from `images/` (only names of this step's own shape are opened)."""
    rid, out = str(request.get("id") or ""), []
    for name in request.get("images") or []:
        name = str(name)
        if (
            rid
            and name.startswith(rid + ".")
            and name.endswith(".png")
            and "/" not in name
            and "\\" not in name
        ):
            try:
                out.append((Path(root) / "images" / name).read_bytes())
            except OSError:
                continue
    return out


def sweep_images(root: Path) -> None:
    """Remove every picture whose step is no longer waiting (answered, timed out, its review ended, a leftover part file)."""
    folder = Path(root) / "images"
    if not folder.is_dir():
        return
    for path in folder.iterdir():
        rid = path.name.lstrip(".").split(".", 1)[0]
        try:  # a picture is written a moment BEFORE its request: a young one is never taken for a leftover
            young = time.time() - path.stat().st_mtime < IMAGE_GRACE_SECONDS
        except OSError:
            continue
        if not young and not (Path(root) / "requests" / f"{rid}.json").exists():
            path.unlink(missing_ok=True)


# ------------------------------------------------------------------ the task lane (the shared adapter, `app/claude_host.py`)

#: A request of another feature than a review (a technical query's draft, a chat answer): `lane` "task" and a `deadline`.
TASK_LANE = "task"


def is_task(body: dict) -> bool:
    return str((body or {}).get("lane") or "") == TASK_LANE


def task_waiting(body: dict, now: float | None = None) -> bool:
    """A task is handed over only before its deadline; after it the app has stopped waiting and the request is removed."""
    try:
        deadline = float((body or {}).get("deadline") or 0)
    except (TypeError, ValueError):
        return False
    return (now if now is not None else time.time()) < deadline


# ------------------------------------------------------------------ the MCP server's side of the queue (no model, no database)


def pending(root: Path, run_id: str | None = None) -> list[str]:
    """The ids of the steps waiting for an answer, oldest first."""
    folder = Path(root) / "requests"
    if not folder.is_dir():
        return []
    ids = sorted(
        p.stem
        for p in folder.glob("*.json")
        if not (Path(root) / "answers" / p.name).exists()
    )
    if run_id:
        ids = [i for i in ids if _read(folder / f"{i}.json").get("run_id") == run_id]
    return ids


def _read(path: Path) -> dict:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return body if isinstance(body, dict) else {}


def next_request(root: Path, run_id: str | None = None) -> dict | None:
    """The oldest waiting step, for the connected Claude app; marks the app as connected. None: nothing is waiting."""
    touch_alive(Path(root))
    for rid in pending(Path(root), run_id):
        body = _read(Path(root) / "requests" / f"{rid}.json")
        if body:
            return body
    return None


def submit_answer(root: Path, request_id: str, text, host_model: str = "") -> bool:
    """The connected Claude app's answer to one step. False: no such waiting step (answered already, timed out, or unknown)."""
    rid = str(request_id or "")
    if not rid or "/" in rid or "\\" in rid or rid.startswith("."):
        return False
    if not (Path(root) / "requests" / f"{rid}.json").exists():
        return False
    touch_alive(Path(root))
    _write_atomic(
        Path(root) / "answers" / f"{rid}.json",
        {"text": text, "host_model": str(host_model or "")},
    )
    return True
