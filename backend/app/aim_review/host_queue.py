"""The file queue between a review run and the MCP server (`host_model`, `scripts/mcp_review_server.py`). STANDARD LIBRARY ONLY and
no import of the app: the MCP server loads this one file by its path, so that process never reads the app's settings or its key.
What the files are and when they are removed: `host_model`'s docstring. No socket, no database, no model here."""

from __future__ import annotations

import contextlib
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


#: A request handed to the app and not yet answered within this many seconds: the app is working on it (busy), not away. The
#: longest a review step may take (`aim_mcp_host_timeout_seconds`' default) - a step older than that has been given up.
WORKING_SECONDS = 1200
#: The MCP server's own heartbeat (`touch_heartbeat`), every this many seconds while its process runs. The server is the connected
#: app's child: when the app ends, the server ends and the heartbeat stops. A handed request counts as "the app is working on it"
#: only while the heartbeat is younger than ALIVE_SECONDS (review A of #2281: a dead app left the chat "busy" for 20 minutes).
HEARTBEAT_SECONDS = 30


#: SEVERAL SESSIONS SIDE BY SIDE (owner, 22 Dec 2026: replies took hours because one Claude session answered every step in one line):
#: each MCP server process is one WORKER with its own beat file, and a request handed to a worker stays its own while that worker
#: runs, so two workers never answer the same step. A worker silent for this long has ended: its request is handed to the next one.
WORKER_SILENT_SECONDS = 100


def _worker_file(root: Path, worker: str) -> Path:
    return Path(root) / "workers" / f"{worker}.beat"


def sweep_workers(root: Path) -> None:
    """Remove the beat files of sessions that ended long ago (killed before they could remove their own)."""
    for path in (Path(root) / "workers").glob("*.beat"):
        try:
            if time.time() - path.stat().st_mtime > 3600:
                path.unlink(missing_ok=True)
        except OSError:
            continue


def end_worker(root: Path, worker: str) -> None:
    """The worker's process ends: what it was handed and did not answer is free for the others at once."""
    if worker:
        _worker_file(root, worker).unlink(missing_ok=True)


def worker_alive(root: Path, worker: str, now: float | None = None) -> bool:
    try:
        beat = float(_worker_file(root, worker).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    return (now if now is not None else time.time()) - beat <= WORKER_SILENT_SECONDS


def touch_heartbeat(root: Path, worker: str = "") -> None:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    if worker:
        path = _worker_file(root, worker)
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(f".{path.name}.tmp")
        part.write_text(str(time.time()), encoding="utf-8")
        part.replace(path)
    tmp = root / f".heartbeat.{uuid.uuid4().hex}.tmp"
    tmp.write_text(str(time.time()), encoding="utf-8")
    tmp.replace(root / "heartbeat")


def heartbeat_fresh(root: Path, now: float | None = None) -> bool:
    try:
        beat = float((Path(root) / "heartbeat").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    return (now if now is not None else time.time()) - beat <= ALIVE_SECONDS


def host_alive(root: Path, now: float | None = None) -> bool:
    """The app is connected: it asked for work within ALIVE_SECONDS, or it is working on a request it was handed (a long review
    step: the app asks for no work while it answers one, and was reported "not connected" although it was only busy; live fault
    of 16 Dec 2026). "Disconnect" pressed: never."""
    root = Path(root)
    if (
        root / "disconnect"
    ).exists():  # "Disconnect" was pressed: no step is handed over, whatever still asks for work
        return False
    moment = now if now is not None else time.time()
    try:
        seen = float((root / "alive").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        seen = None
    if seen is not None and moment - seen <= ALIVE_SECONDS:
        return True
    return working(root, moment) is not None


def mark_handed(
    root: Path, rid: str, now: float | None = None, worker: str = ""
) -> None:
    """Record that the app was handed this request (a small file: the moment and which worker, never the request's text)."""
    _write_atomic(
        Path(root) / "handed" / f"{rid}.json",
        {
            "at": now if now is not None else time.time(),
            **({"worker": worker} if worker else {}),
        },
    )


def held_by_another(
    root: Path, rid: str, worker: str = "", now: float | None = None
) -> bool:
    """Another worker was handed this request and is still running: never handed to a second one."""
    moment = now if now is not None else time.time()
    mark = _read(Path(root) / "handed" / f"{rid}.json")
    holder = str(mark.get("worker") or "")
    if not holder or holder == worker:
        return False
    try:
        at = float(mark.get("at") or 0)
    except (TypeError, ValueError):
        return False
    return moment - at <= WORKING_SECONDS and worker_alive(root, holder, moment)


def capacity(root: Path) -> int:
    """How many steps the connected app answers at the same time: written by the supervisor (`host_status.json`), 1 when not said."""
    try:
        return max(
            1, int(_read(Path(root) / "host_status.json").get("capacity") or 1)
        )
    except (TypeError, ValueError):
        return 1


@contextlib.contextmanager
def _handing_over(root: Path):
    """One worker at a time chooses its next request (a file lock: the workers are separate processes)."""
    try:
        import fcntl
    except ImportError:  # no such lock on this system: one worker only
        yield
        return
    with (Path(root) / "handing.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def handed_at(root: Path, rid: str) -> float | None:
    """When the app was handed this request, or None (not yet: it waits in the queue)."""
    try:
        return (
            float(_read(Path(root) / "handed" / f"{rid}.json").get("at") or 0) or None
        )
    except (TypeError, ValueError):
        return None


def working(root: Path, now: float | None = None) -> dict | None:
    """The request the app is working on now: handed within WORKING_SECONDS, not yet answered, and the MCP server still running
    (`heartbeat_fresh`: an app that died mid-step is "not connected" within ALIVE_SECONDS, never "busy"). {"id", "lane", "at"}
    (no text), or None. A marker whose request is gone is removed here."""
    return max(in_hand(root, now), key=lambda r: r["at"], default=None)


def in_hand(root: Path, now: float | None = None) -> list[dict]:
    """Every request being worked on now (`working`'s rules), one per busy worker."""
    root = Path(root)
    folder = root / "handed"
    if not folder.is_dir():
        return []
    moment = now if now is not None else time.time()
    if not heartbeat_fresh(root, moment):
        return []
    out = []
    for path in folder.glob("*.json"):
        request = root / "requests" / path.name
        if not request.exists():
            path.unlink(
                missing_ok=True
            )  # answered, failed or timed out: the caller removed the request
            continue
        if (root / "answers" / path.name).exists():
            continue
        mark = _read(path)
        try:
            at = float(mark.get("at") or 0)
        except (TypeError, ValueError):
            continue
        holder = str(mark.get("worker") or "")
        if holder and not worker_alive(root, holder, moment):
            continue  # that worker ended: the request waits for another one
        if moment - at <= WORKING_SECONDS:
            out.append(
                {
                    "id": path.stem,
                    "lane": str(_read(request).get("lane") or ""),
                    "at": at,
                }
            )
    return out


def all_busy(root: Path, now: float | None = None, besides: str = "") -> bool:
    """A new request would wait: every session the app may run is answering a step or has one waiting for it (`besides`: the asker's
    own waiting request, not counted)."""
    root = Path(root)
    taken = {r["id"] for r in in_hand(root, now)}
    folder = root / "requests"
    for rid in pending(root):
        body = _read(folder / f"{rid}.json")
        if body and (not is_task(body) or task_waiting(body, now)):
            taken.add(rid)
    taken.discard(besides)
    return len(taken) >= capacity(root)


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
    """Remove every picture whose step is no longer waiting (answered, timed out, its review ended, a leftover part file), and
    every handed-over marker whose request is gone."""
    handed = Path(root) / "handed"
    for path in handed.glob("*.json") if handed.is_dir() else ():
        if not (Path(root) / "requests" / path.name).exists():
            path.unlink(missing_ok=True)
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


#: A request's `priority`: a person waiting on the screen (a chat answer) is handed over before every review step and background
#: task that is waiting; a review waits one step for it. Within one priority, oldest first.
PRIORITY_INTERACTIVE = 1
#: Chat priority yields (review A of #2281: a steady run of chats must not hold a review step back): a waiting request older than
#: YIELD_SECONDS ranks with the chats (oldest first among them), and after MAX_CHAT_STREAK chats handed over in a row while another
#: request waited, the oldest other request is handed over next.
YIELD_SECONDS = 300
MAX_CHAT_STREAK = 3


def _written_at(rid: str) -> float | None:
    """When a request was written, from its id (`<milliseconds>-<seq>-<hex>`, both lanes); None when the id has no such head."""
    head = str(rid).split("-", 1)[0]
    return int(head) / 1000.0 if head.isdigit() and len(head) == 13 else None


def priority_of(body: dict) -> int:
    try:
        return int((body or {}).get("priority") or 0)
    except (TypeError, ValueError):
        return 0


def pending(root: Path, run_id: str | None = None) -> list[str]:
    """The ids of the steps waiting for an answer, in the order they are handed over: an interactive request (`priority`) first,
    then oldest first."""
    folder = Path(root) / "requests"
    if not folder.is_dir():
        return []
    bodies = {
        p.stem: _read(p)
        for p in folder.glob("*.json")
        if not (Path(root) / "answers" / p.name).exists()
    }
    moment = time.time()

    def rank(i: str) -> int:
        written = _written_at(i)
        if written is not None and moment - written >= YIELD_SECONDS:
            return (
                PRIORITY_INTERACTIVE  # waited long enough: no longer passed by a chat
            )
        return priority_of(bodies[i])

    # FAIR PER PERSON (Claude-only reasoning, 16 Dec 2026: chat's intent step and answers all go to the app): among requests of
    # one rank, a person's n-th waiting request comes after every other person's (n-1)-th, so one person asking many questions
    # never holds the others back. A request with no `person` (a review step, a background task) is its own: oldest first, as before.
    turn: dict[str, int] = {}
    seen: dict[tuple[int, str], int] = {}
    for i in sorted(bodies):
        person = str(bodies[i].get("person") or "")
        if person:
            key = (rank(i), person)
            turn[i] = seen.get(key, 0)
            seen[key] = turn[i] + 1
    ids = sorted(bodies, key=lambda i: (-rank(i), turn.get(i, 0), i))
    if run_id:
        ids = [i for i in ids if bodies[i].get("run_id") == run_id]
    return ids


def ahead_of(root: Path, rid: str) -> int | None:
    """How many requests the app answers before this one: those before it in `pending`'s order and those already handed over and
    not answered (being worked on). None when it is not waiting any more (answered, gone, or handed over itself)."""
    order = pending(root)
    if rid not in order or handed_at(root, rid) is not None:
        return None
    before = set(order[: order.index(rid)])
    before |= {i for i in order if i != rid and handed_at(root, i) is not None}
    return len(before)


def place_of(
    root: Path, *, run_id: str | None = None, person: str | None = None
) -> int | None:
    """The place in line of a review run's next waiting step (`run_id`) or of a person's first waiting question (`person`, the short
    hash chat writes): how many requests the app answers before it (`ahead_of`). None when nothing of theirs waits."""
    for rid in pending(root, run_id):
        if (
            person is not None
            and str(_read(Path(root) / "requests" / f"{rid}.json").get("person") or "")
            != person
        ):
            continue
        place = ahead_of(root, rid)
        if place is not None:
            return place
    return None


def _read(path: Path) -> dict:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return body if isinstance(body, dict) else {}


def next_request(
    root: Path, run_id: str | None = None, worker: str = ""
) -> dict | None:
    """`_next_request` for one worker, never while another worker chooses; a request another running worker holds is passed over."""
    root = Path(root)
    touch_alive(root)
    with _handing_over(root):
        return _next_request(root, run_id, worker)


def _next_request(root: Path, run_id: str | None, worker: str) -> dict | None:
    """The next waiting step for the connected Claude app (`pending`'s order; after MAX_CHAT_STREAK chats in a row while another
    request waited, the oldest other one); marks the app as connected and the request as handed over. None: nothing is waiting."""
    bodies = [
        (rid, _read(root / "requests" / f"{rid}.json"))
        for rid in pending(root, run_id)
        if not held_by_another(root, rid, worker)
    ]
    bodies = [(rid, body) for rid, body in bodies if body]
    if not bodies:
        return None
    if worker:  # its own unanswered step first: nobody else is handed it while this worker runs
        for rid, body in bodies:
            mark = _read(root / "handed" / f"{rid}.json")
            if str(mark.get("worker") or "") == worker:
                return body
    others = [
        (rid, body) for rid, body in bodies if priority_of(body) < PRIORITY_INTERACTIVE
    ]
    streak = int(_read(root / "streak.json").get("chats") or 0)
    rid, body = bodies[0]
    if (
        others
        and priority_of(body) >= PRIORITY_INTERACTIVE
        and streak >= MAX_CHAT_STREAK
    ):
        rid, body = min(others, key=lambda pair: pair[0])
    first_time = handed_at(root, rid) is None
    if first_time:  # a request handed again (the app asked twice) does not count twice
        chat = priority_of(body) >= PRIORITY_INTERACTIVE
        _write_atomic(
            root / "streak.json", {"chats": streak + 1 if chat and others else 0}
        )
    holder = str(_read(root / "handed" / f"{rid}.json").get("worker") or "")
    if first_time or holder != worker:  # new, or left by a worker that ended
        mark_handed(root, rid, worker=worker)
    return body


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
    if str(
        host_model or ""
    ).strip():  # the model the app last named, for the screen's "Claude app (<model>)" (a name only)
        _write_atomic(
            Path(root) / LAST_MODEL_FILE,
            {"host_model": str(host_model).strip()[:80], "at": time.time()},
        )
    return True


#: The model name the connected app reported with its latest answer (`submit_answer`); read by `last_model`.
LAST_MODEL_FILE = "last_model.json"


def last_model(root: Path) -> str | None:
    """The model name the connected Claude app reported with its latest answer, or None (none recorded yet)."""
    try:
        body = json.loads((Path(root) / LAST_MODEL_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    name = str(body.get("host_model") or "").strip() if isinstance(body, dict) else ""
    return name or None
