"""THE PERMANENT CLAUDE CONNECTION (CLAUDE THROUGH MCP, owner, 30 Nov 2026): keeps a Claude host running on this computer,
and starts more beside it while steps wait (`MAX_HOSTS`).

    <the app's python> scripts/mcp_host_supervisor.py [--repo R] [--data-dir D] [--claude PATH] [--model opus] [--once]

WHAT IT DOES. A general review whose plan puts it on Claude is answered by the Claude Code program run headless on the owner's
own subscription (the "host"), connected to the app's MCP server (`scripts/mcp_review_server.py`). This supervisor starts that
host, starts it again when it ends, stops it when the app asks, and writes what it is doing to one small file the app reads:

    <data>/mcp_host/host_status.json   {"state", "since", "detail", "restarts", "pid"}: a fixed sentence, never the host's output
    <data>/mcp_host/disconnect         written by the app's "Disconnect": the host is stopped and is not started while it exists
    <data>/mcp_host/connect_requested  written by the app's "Connect Claude": removed here; the failure count is reset; start now
    <data>/mcp_host/mcp_config.json    the MCP config handed to the host (the app's python and the server's path; no secret)

PRIVACY (CLAUDE.md rule 1, "CLAUDE THROUGH MCP"). Standard library only; this file opens no socket and makes no Claude API call.
The host gets no ANTHROPIC_API_KEY and no ANTHROPIC_AUTH_TOKEN (never the paid API: it runs on the subscription's own sign-in).
What the host prints is read in memory only to sort its ending into a few fixed classes (normal, sign-in expired, usage limit,
failure); it is never printed, logged or stored. No token is printed or stored here.

STATES: starting, running, disconnected, sign_in_needed, limit_reached, stopped_after_failures, claude_not_found.
  - an unexpected end is started again after a growing wait, at most MAX_RESTARTS times within WINDOW seconds; beyond that it
    waits for "Connect Claude" (stopped_after_failures);
  - the host's own stop after a long idle run is no failure: it is started again at once (unless it ended within MIN_HEALTHY
    seconds of its start, which counts as a failure, so a host that ends at once can never loop tightly);
  - sign-in expired or usage limit: no tight retry; it waits for "Connect Claude", or tries again by itself after LONG_PAUSE;
  - SIGTERM / SIGINT (the computer shutting down, launchd unloading it): the host is stopped; "disconnected" is NOT written;
    the next launch writes "starting".
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PROMPT_FILE = Path(__file__).resolve().parent / "mcp_host_prompt.txt"
SERVER_NAME = "ragreview"
TOOLS = (
    "review_next_step",
    "review_step_part",
    "review_submit_answer",
    "review_status",
)

MAX_RESTARTS = 5
WINDOW = 600.0  # seconds
LONG_PAUSE = (
    1800.0  # seconds: sign-in expired or usage limit, before trying again by itself
)
FIRST_WAIT = 5.0  # seconds: the first wait after an unexpected end; doubled each time
MAX_WAIT = 120.0
MIN_HEALTHY = (
    60.0  # seconds: a "normal" end sooner than this after the start counts as a failure
)
GRACE = 10.0  # seconds between asking the host to stop and making it stop
POLL = 2.0  # seconds between looks at the files and the host
#: SEVERAL SESSIONS SIDE BY SIDE (owner, 22 Dec 2026: "why 7 hours when we are using Claude"). One session is always kept; more are
#: started only while steps wait that no session has taken, and each ends by itself when nothing waits (an idle session costs
#: usage). `<data>/mcp_host/max_hosts` (a number) sets the most at once without a restart; 1 is the way back.
MAX_HOSTS = 5
#: A step waiting this long untaken needs one more session; a session younger than STARTING_SECONDS is on its way to take one.
UNTAKEN_SECONDS, STARTING_SECONDS = 3.0, 25.0
#: This many extra sessions failing within WINDOW: back to one session for LONG_PAUSE.
MAX_EXTRA_FAILURES = 3
#: The extra session's own stop: the prompt's words, replaced (`extra_prompt`).
LONG_IDLE, SHORT_IDLE = "about 60 calls", "3 calls"
#: Never handed to the host: the paid API's key and token (the host runs on the subscription's own sign-in).
SECRET_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
#: Never handed to the host either: anything that could point it at another endpoint or a paid cloud lane.
SECRET_PREFIXES = ("ANTHROPIC_", "CLAUDE_CODE_USE_", "AWS_", "GOOGLE_", "VERTEX_")

STATES = (
    "starting",
    "running",
    "disconnected",
    "sign_in_needed",
    "limit_reached",
    "stopped_after_failures",
    "claude_not_found",
    "stopped",
)
DETAIL = {
    "stopped": "The helper that keeps Claude connected is not running on this computer.",
    "starting": "Starting Claude on this computer.",
    "restarting": "Claude stopped unexpectedly; it starts again shortly.",
    "running": "Claude is running and asks the app for review steps.",
    "disconnected": "Claude was disconnected on purpose; it waits for Connect Claude.",
    "sign_in_needed": "Claude's sign-in has expired; sign in again in Terminal, then press Connect Claude.",
    "limit_reached": "Claude's usage limit is reached; it tries again by itself in 30 minutes.",
    "stopped_after_failures": "Claude stopped unexpectedly too many times in 10 minutes; it waits for Connect Claude.",
    "claude_not_found": "The claude program was not found on this computer.",
}

#: Fixed patterns of the host's ending (lower case). Only the class is kept, never the text.
SIGN_IN_PATTERNS = (
    "failed to authenticate",
    "oauth session expired",
    "could not be refreshed",
    "please run /login",
    "not logged in",
    "invalid api key",
    "authentication_error",
)
LIMIT_PATTERNS = (
    "usage limit",
    "rate limit",
    "rate_limit",
    "limit reached",
    "hit your limit",
    "limit will reset",
)


def now_iso(t: float) -> str:
    return datetime.fromtimestamp(t, tz=UTC).isoformat(timespec="seconds")


def default_claude() -> str:
    return shutil.which("claude") or str(Path.home() / ".local" / "bin" / "claude")


def classify(returncode: int | None, stdout: str, stderr: str) -> str:
    """The host's ending as one fixed class: "normal", "sign_in", "limit" or "failure". The texts are read, never kept."""
    result, is_error = "", returncode not in (0, None)
    for line in reversed((stdout or "").strip().splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            with contextlib.suppress(ValueError):
                body = json.loads(line)
                if isinstance(body, dict):
                    result = (
                        str(body.get("result") or "")
                        + " "
                        + str(body.get("terminal_reason") or "")
                    )
                    result += " " + str(body.get("subtype") or "")
                    is_error = is_error or bool(body.get("is_error"))
                    break
    said = f"{result} {stderr or ''}".lower()
    if any(p in said for p in SIGN_IN_PATTERNS):
        return "sign_in"
    if any(p in said for p in LIMIT_PATTERNS):
        return "limit"
    return "failure" if is_error else "normal"


def ending_facts(stdout: str) -> str:
    """How the host's session ended, as fixed fields only (never its words): "turns N, subtype S"; "" when it said nothing."""
    for line in reversed((stdout or "").strip().splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            with contextlib.suppress(ValueError):
                body = json.loads(line)
                if isinstance(body, dict):
                    turns = body.get("num_turns")
                    subtype = str(body.get("subtype") or "")[:40]
                    safe = subtype if subtype.replace("_", "").isalnum() else "other"
                    return f"turns {turns if isinstance(turns, int) else '?'}, subtype {safe or 'none'}"
    return ""


def child_env(claude: str, base: dict | None = None) -> dict:
    """The host's environment: this one's, without the paid API's key and token, with the claude program's folder on PATH."""
    env = {
        k: v
        for k, v in (os.environ if base is None else base).items()
        if k not in SECRET_ENV and not k.startswith(SECRET_PREFIXES)
    }
    folder = str(Path(claude).parent)
    parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    if folder not in parts:
        parts.insert(0, folder)
    env["PATH"] = os.pathsep.join(parts)
    return env


def mcp_config(python: str, repo: Path, data_dir: Path) -> dict:
    server = str(Path(repo) / "scripts" / "mcp_review_server.py")
    return {
        "mcpServers": {
            SERVER_NAME: {
                "command": python,
                "args": [server, "--data-dir", str(data_dir)],
            }
        }
    }


#: The model the connected Claude app answers with: the smartest allowed (owner's standing order of 6 Dec 2026, item 1: "App reviews
#: always use the smartest allowed engine"). The builder's live walk of 6 Dec found every review step and chat answer on Sonnet,
#: the earlier default. `--model` still chooses another for a test.
DEFAULT_MODEL = "opus"


def host_command(claude: str, prompt: str, config_path: Path, model: str) -> list[str]:
    return [
        claude, "-p", prompt, "--mcp-config", str(config_path), "--strict-mcp-config",
        "--allowedTools", *(f"mcp__{SERVER_NAME}__{t}" for t in TOOLS),
        "--tools", "",  # no built-in tool at all (no command, no file, no web): only the review tools above
        "--model", model, "--output-format", "json",
    ]  # fmt: skip


def extra_prompt(prompt: str) -> str:
    """The same instructions, ending soon after nothing waits."""
    assert LONG_IDLE in prompt, "the host prompt no longer says when to stop"
    return prompt.replace(LONG_IDLE, SHORT_IDLE)


def _queue_module():
    path = REPO / "backend" / "app" / "aim_review" / "host_queue.py"
    spec = importlib.util.spec_from_file_location("rag_host_queue_supervisor", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


QUEUE = _queue_module()


class Session:
    """One extra Claude session: its process, and how it ended (its output is read in memory only to sort the ending)."""

    def __init__(self, proc: subprocess.Popen, started_at: float) -> None:
        self.proc, self.started_at = proc, started_at
        self.output = ("", "")
        self.asked_to_stop = False
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self) -> None:
        out, err = self.proc.communicate()
        self.output = (out or "", err or "")

    def signal(self, sig) -> None:
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            os.killpg(self.proc.pid, sig)  # the session and the MCP server it started


def host_workdir() -> Path:
    """Where the host runs: an empty folder OUTSIDE the repo, so no project instruction file or project setting is loaded."""
    return Path.home() / "Library" / "Caches" / "rag-intelligence-mcp-host"


def is_host(pid: int, marker: str) -> bool:
    """Is this process a host this supervisor's kind started (its command line holds our MCP config's path)?"""
    try:
        proc_file = Path(f"/proc/{int(pid)}/cmdline")
        if proc_file.exists():  # Linux: the whole command line, never cut
            out = proc_file.read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        else:  # macOS: -ww keeps the whole line whatever the terminal's width
            out = subprocess.run(
                ["ps", "-ww", "-o", "command=", "-p", str(int(pid))], capture_output=True, text=True, timeout=5, check=False
            ).stdout  # fmt: skip
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return bool(marker) and marker in out


def write_atomic(path: Path, body: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


class Supervisor:
    """Keeps one host running. `tick()` makes one decision; `run()` repeats it until a stop signal. The command, the clock and
    the sleep are given, so a test runs a fake host and no real waiting."""

    def __init__(self, data_dir: Path, command: list[str], *, env: dict | None = None, now=time.time, sleep=time.sleep,
                 poll: float = POLL, grace: float = GRACE, min_healthy: float = MIN_HEALTHY, cwd: Path | None = None,
                 log=None, extra_command: list[str] | None = None, max_hosts: int = MAX_HOSTS) -> None:  # fmt: skip
        self.root = Path(data_dir) / "mcp_host"
        #: the extra sessions' command (None: one session only, as before)
        self.extra_command = list(extra_command) if extra_command else None
        self.most = max(1, int(max_hosts))
        self.extras: list[Session] = []
        self.extra_failures: list[float] = []
        self.extras_off_until = 0.0
        self.command = list(command)
        self.env = env if env is not None else child_env(self.command[0])
        self.now, self.sleep, self.poll, self.grace, self.min_healthy = (
            now,
            sleep,
            poll,
            grace,
            min_healthy,
        )
        self.cwd = Path(cwd) if cwd is not None else self.root / "host_workdir"
        self.log = log or (lambda line: print(line, flush=True))
        self.proc: subprocess.Popen | None = None
        self.reader: threading.Thread | None = None
        self.output: tuple[str, str] = ("", "")
        self.started_at = 0.0
        self.failures: list[float] = []
        self.restarts = 0
        self.starts = 0
        self.hold: str | None = (
            None  # a state that waits for "Connect Claude" (or, for some, the long pause)
        )
        self.hold_until: float | None = None
        self.next_start_at = 0.0
        self.stopping = False
        self._status: tuple | None = None
        self._since = ""

    # ------------------------------------------------------------------ the status file

    @property
    def status_path(self) -> Path:
        return self.root / "host_status.json"

    def set_state(self, state: str, detail_key: str | None = None) -> None:
        assert state in STATES, state
        detail = DETAIL[detail_key or state]
        pid = (
            self.proc.pid
            if self.proc is not None and self.proc.poll() is None
            else None
        )
        extra_pids = [s.proc.pid for s in self.extras]
        capacity = self.capacity() if state == "running" else 1
        key = (state, detail, self.restarts, pid, capacity, tuple(extra_pids))
        if key == self._status:
            return
        since_changed = self._status is None or self._status[0] != state
        since = now_iso(self.now()) if since_changed else self._since
        self._since, self._status = since, key
        write_atomic(
            self.status_path,
            {
                "state": state,
                "since": since,
                "detail": detail,
                "restarts": self.restarts,
                "pid": pid,
                "supervisor_pid": os.getpid(),
                "capacity": capacity,
                "extra_pids": extra_pids,
            },
        )
        self.log(f"{now_iso(self.now())} {state}: {detail} (restarts {self.restarts})")

    # ------------------------------------------------------------------ the extra sessions

    def capacity(self) -> int:
        """How many steps can be answered at once now (the app reads it in the status file: `host_queue.capacity`)."""
        if self.extra_command is None or self.now() < self.extras_off_until:
            return 1
        return self._most_asked()

    def _most_asked(self) -> int:
        try:
            asked = int((self.root / "max_hosts").read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return self.most
        return max(1, min(asked, 9))  # eight replies side by side and one session kept for a person (`technical_query_redraft.AT_ONCE`)

    def _untaken(self) -> int:
        """Steps that have waited UNTAKEN_SECONDS and that no running session was handed."""
        moment, waiting = self.now(), 0
        in_hand = {r["id"] for r in QUEUE.in_hand(self.root)}
        for rid in QUEUE.pending(self.root):
            written = QUEUE._written_at(rid)
            if rid not in in_hand and (
                written is None or moment - written >= UNTAKEN_SECONDS
            ):
                waiting += 1
        return waiting

    def tend_extras(self) -> None:
        """Sort the extra sessions that ended, and start one more when steps wait that nobody takes."""
        for s in [s for s in self.extras if s.proc.poll() is not None]:
            self.extras.remove(s)
            s.reader.join(timeout=self.grace)
            ran = self.now() - s.started_at
            kind = classify(s.proc.returncode, *s.output)
            facts = ending_facts(s.output[0])
            self.log(
                f"{now_iso(self.now())} an extra session ended: {kind}, after {int(ran)} s"
                + (f", {facts}" if facts else "")
            )
            if kind in ("sign_in", "limit"):
                self.extras_off_until = self.now() + LONG_PAUSE
            elif s.asked_to_stop:
                continue  # stopped on purpose: no failure of its own
            elif kind == "failure" or ran < self.min_healthy:
                t = self.now()
                self.extra_failures = [
                    f for f in self.extra_failures if t - f < WINDOW
                ] + [t]
                if len(self.extra_failures) >= MAX_EXTRA_FAILURES:
                    self.extras_off_until, self.extra_failures = t + LONG_PAUSE, []
        if self.proc is not None and self.proc.poll() is None and self.hold is None:
            on_their_way = sum(
                1 for s in self.extras if self.now() - s.started_at < STARTING_SECONDS
            )
            if (
                1 + len(self.extras) < self.capacity()
                and self._untaken() > on_their_way
            ):
                self._start_extra()
            elif self._most_asked() < 1 + len(self.extras):  # the person asked for fewer: the newest goes, its step is given back
                self.extras[-1].asked_to_stop = True
                self.extras[-1].signal(signal.SIGTERM)
            self.set_state("running")

    def _start_extra(self) -> None:
        try:
            proc = subprocess.Popen(
                self.extra_command, env=self.env, cwd=str(self.cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, start_new_session=True,
            )  # fmt: skip
        except OSError:
            self.extras_off_until = self.now() + LONG_PAUSE
            return
        self.extras.append(Session(proc, self.now()))

    def stop_extras(self) -> None:
        """Part of `stop_host` only: every session is asked to stop."""
        for s in self.extras:
            s.signal(signal.SIGTERM)
        if self.proc is not None and self.proc.poll() is None:
            self._signal(signal.SIGTERM)  # the first session too, so all of them share one wait
        deadline = time.time() + self.grace
        for s in self.extras:
            try:
                s.proc.wait(timeout=max(0.1, deadline - time.time()))
            except subprocess.TimeoutExpired:
                s.signal(signal.SIGKILL)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    s.proc.wait(timeout=self.grace)
            s.reader.join(timeout=self.grace)
        self.extras = []

    # ------------------------------------------------------------------ the host

    def start_host(self) -> None:
        if not Path(self.command[0]).exists() and shutil.which(self.command[0]) is None:
            self.hold, self.hold_until = "claude_not_found", self.now() + LONG_PAUSE
            self.set_state("claude_not_found")
            return
        self.cwd.mkdir(parents=True, exist_ok=True)
        self.set_state("starting")
        self.output = ("", "")
        try:
            self.proc = subprocess.Popen(
                self.command, env=self.env, cwd=str(self.cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, start_new_session=True,
            )  # fmt: skip
        except (
            OSError
        ):  # the program is there but cannot be run: wait, never a crash loop
            self.proc = None
            self.hold, self.hold_until = "claude_not_found", self.now() + LONG_PAUSE
            self.set_state("claude_not_found")
            return
        proc = self.proc

        def read() -> None:  # the host's output stays in memory: only its class is kept
            out, err = proc.communicate()
            self.output = (out or "", err or "")

        self.reader = threading.Thread(target=read, daemon=True)
        self.reader.start()
        self.started_at = self.now()
        self.starts += 1
        self.set_state("running")

    def _signal(self, sig) -> None:
        if self.proc is None:
            return
        try:
            os.killpg(self.proc.pid, sig)  # the host and the MCP server it started
        except (ProcessLookupError, PermissionError, OSError):
            with contextlib.suppress(ProcessLookupError, OSError):
                self.proc.send_signal(sig)

    def stop_host(self) -> None:
        """Ask the host (and every extra session) to stop; make it stop after the grace period."""
        self.stop_extras()
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self._signal(signal.SIGTERM)
            try:
                self.proc.wait(timeout=self.grace)
            except subprocess.TimeoutExpired:
                self._signal(signal.SIGKILL)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    self.proc.wait(timeout=self.grace)
        if self.reader is not None:
            self.reader.join(timeout=self.grace)
        self.proc, self.reader = None, None
        self.output = ("", "")

    def stop_leftover(self, marker: str) -> bool:
        """A host an earlier supervisor left behind (that supervisor was killed or crashed): stopped before anything starts, so
        no forgotten host runs beside the new ones and a Disconnect reaches it. Only a process whose command line holds our MCP config."""
        try:
            body = json.loads(self.status_path.read_text(encoding="utf-8"))
            pids = [body.get("pid"), *(body.get("extra_pids") or [])]
        except (OSError, ValueError, TypeError, AttributeError):
            return False
        stopped = [self._stop_one(p, marker) for p in pids]  # every one, never only the first
        return any(stopped)

    def _stop_one(self, pid, marker: str) -> bool:
        try:
            pid = int(pid)
        except (ValueError, TypeError):
            return False
        if pid <= 1 or not is_host(pid, marker):
            return False
        for sig in (signal.SIGTERM, signal.SIGKILL):
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.killpg(pid, sig)
            deadline = time.time() + self.grace
            while time.time() < deadline and is_host(pid, marker):
                time.sleep(0.2)
            if not is_host(pid, marker):
                break
        self.log(f"{now_iso(self.now())} a host left by an earlier run was stopped")
        return True

    def _ended(self) -> None:
        """The host ended by itself: sort the ending and decide what comes next."""
        if self.reader is not None:
            self.reader.join(timeout=self.grace)
        code = self.proc.returncode if self.proc is not None else None
        ran = self.now() - self.started_at
        kind = classify(code, *self.output)
        facts = ending_facts(self.output[0])
        self.log(
            f"{now_iso(self.now())} host ended: {kind}, exit code {code}, after {int(ran)} s"
            + (f", {facts}" if facts else "")
        )
        self.proc, self.reader, self.output = None, None, ("", "")
        if kind == "normal" and ran >= self.min_healthy:
            self.next_start_at = (
                0.0  # the host's own stop after a long idle run: a fresh one at once
            )
            self.set_state("starting")
            return
        if kind in ("sign_in", "limit"):
            self.hold, self.hold_until = (
                ("sign_in_needed" if kind == "sign_in" else "limit_reached"),
                self.now() + LONG_PAUSE,
            )
            self.set_state(self.hold)
            return
        t = self.now()
        self.failures = [f for f in self.failures if t - f < WINDOW] + [t]
        if len(self.failures) > MAX_RESTARTS:
            self.hold, self.hold_until = "stopped_after_failures", None
            self.set_state("stopped_after_failures")
            return
        self.restarts += 1
        self.next_start_at = t + min(
            MAX_WAIT, FIRST_WAIT * 2 ** (len(self.failures) - 1)
        )
        self.set_state("starting", "restarting")

    # ------------------------------------------------------------------ one decision

    def _flag(self, name: str) -> Path:
        return self.root / name

    def tick(self) -> None:
        self.tend_extras()
        if self._flag("disconnect").exists():
            self.stop_host()
            self.hold = None
            self.set_state("disconnected")
            self.sleep(self.poll)
            return
        if self._flag("connect_requested").exists():
            self._flag("connect_requested").unlink(missing_ok=True)
            (
                self.failures,
                self.restarts,
                self.hold,
                self.hold_until,
                self.next_start_at,
            ) = [], 0, None, None, 0.0
            self.extras_off_until, self.extra_failures = 0.0, []
            if self.proc is None:
                self.start_host()
            return
        if (
            self._status is not None
            and self._status[0] == "disconnected"
            and self.proc is None
            and self.hold is None
        ):
            self.next_start_at = 0.0  # the disconnect file was removed: start again
        if self.hold is not None:
            if self.hold_until is None or self.now() < self.hold_until:
                self.sleep(self.poll)
                return
            self.hold, self.hold_until = None, None
        if self.proc is None:
            wait = self.next_start_at - self.now()
            if wait > 0:
                self.sleep(min(self.poll, wait))
                return
            self.start_host()
            return
        try:
            self.proc.wait(timeout=self.poll)
        except subprocess.TimeoutExpired:
            return
        self._ended()

    def run(self, max_ticks: int | None = None) -> None:
        ticks = 0
        try:
            while not self.stopping and (max_ticks is None or ticks < max_ticks):
                self.tick()
                ticks += 1
        finally:  # a stop signal or any error: the host never outlives its supervisor; "disconnected" is not written
            self.stop_host()
            if max_ticks is None and not self._flag("disconnect").exists():
                with contextlib.suppress(OSError):
                    self.set_state("stopped")

    def once(self) -> str:
        """Start the host once and wait for it to end (by hand, or a test). Returns the state written."""
        self.start_host()
        if self.proc is not None:
            self.proc.wait()
            self._ended()
        return self._status[0] if self._status else "starting"


def build(args: argparse.Namespace) -> Supervisor:
    repo = Path(args.repo).resolve()
    data_dir = Path(args.data_dir or repo / "backend" / "data").resolve()
    claude = args.claude or default_claude()
    root = data_dir / "mcp_host"
    config_path = root / "mcp_config.json"
    write_atomic(config_path, mcp_config(args.python, repo, data_dir))
    prompt = Path(args.prompt_file).read_text(encoding="utf-8")
    return Supervisor(
        data_dir,
        host_command(claude, prompt, config_path, args.model),
        env=child_env(claude),
        cwd=host_workdir(),
        extra_command=host_command(
            claude, extra_prompt(prompt), config_path, args.model
        ),
    )


def parse(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Keep one Claude host connected to the app's MCP server."
    )
    p.add_argument("--repo", default=str(REPO))
    p.add_argument("--data-dir", default=None, help="default: <repo>/backend/data")
    p.add_argument(
        "--claude",
        default=None,
        help="the claude program (default: found on PATH or ~/.local/bin/claude)",
    )
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument(
        "--python",
        default=sys.executable,
        help="the python that runs the MCP server (default: this one)",
    )
    p.add_argument("--prompt-file", default=str(PROMPT_FILE))
    p.add_argument(
        "--once",
        action="store_true",
        help="start the host once, wait for it to end, then stop",
    )
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    sup = build(args)

    def stop(_signum, _frame) -> None:
        sup.stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    if args.once:
        sup.once()
        return 0
    sup.stop_leftover(str(sup.root / "mcp_config.json"))
    sup.set_state(
        "starting"
    )  # every launch begins here (a shutdown never wrote "disconnected")
    sup.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
