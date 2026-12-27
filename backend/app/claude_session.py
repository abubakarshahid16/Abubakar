"""ONE FRESH CLAUDE SESSION THAT READS THE LIBRARY ITSELF (24 Dec 2026).

A task that needs judgement over many papers (a technical query's reply first) is given to one new session of the Claude program on this
computer, on the owner's subscription, with the reading tools of `library_reader` and nothing else: no command, no file, no web. The
session decides what to open. In the test of 24 Dec 2026 this wrote better replies in a fifth of the time than handing over chosen passages.

HOW THE PAPERS REACH IT. The session's only tool server is `scripts/mcp_library_server.py`, a relay on standard input and output: each call
comes here as a small file in the session's own folder and is answered here, so rights, the send gate and the count of what was opened stay
in the app. No socket is opened, no Claude API call is made (USD 0): the program gets no key and an environment of a few plain names, and a
session that reports any key as its sign-in is stopped at once. The folder is removed when the session ends, and leftovers at the next start.

Nothing here logs words of a document: the usage line holds counts, seconds, the model that answered and the documents' ids."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import pwd
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from . import claude_host, library_reader

log = logging.getLogger(__name__)

#: The smartest allowed engine (owner's standing order of 6 Dec 2026), by its full name: a short name follows the program's own choice.
MODEL = "claude-opus-5-6"
SERVER = "library"
#: The program's own words in place of a tool answer it found too long to hand on.
KEPT_BACK = "Output too large"
RELAY = Path(__file__).resolve().parents[2] / "scripts" / "mcp_library_server.py"
#: The only names of this process's environment the program is given: never a key, a token or a cloud setting.
ENVIRONMENT = ("HOME", "USER", "LOGNAME", "PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "SHELL")
POLL = 0.05
#: Characters of search results one web session may bring.
WEB_MAX = 2_000_000
AT_ONCE = 6
GRACE = 5.0

FINISHED = "finished"
STOPPED = "the person stopped it"
TOO_LONG = "its time ran out"
DISCONNECTED = "Claude was disconnected"
NOT_FOUND = "the Claude program was not found on this computer"
PAID = "the Claude program was not on the subscription, so it was stopped"
FAILED = "the Claude app ended without an answer"
NOT_SIGNED_IN = "the Claude program is not signed in on this computer: run \"claude auth login\" there, then ask again"
USED_UP = "the Claude subscription's allowance is used up for now"


@dataclass
class Answer:
    text: str = ""
    ended: str = FAILED
    model: str = ""
    requests: int = 0
    calls: int = 0
    seconds: float = 0.0
    kept_back: int = 0  # tool answers the program did not hand on whole
    web: list[str] = field(default_factory=list)  # the raw lines of a web session's search results


def program() -> str | None:
    """The Claude program: on PATH, else where its installer puts it."""
    usual = Path.home() / ".local" / "bin" / "claude"
    return shutil.which("claude") or (str(usual) if usual.exists() else None)


def _root() -> Path:
    return claude_host.queue_dir() / "sessions"


def _owned(folder: Path) -> bool:
    """Is the app that opened this session still running? A folder being made (no owner written yet) counts as owned."""
    try:
        os.kill(int(json.loads((folder / "owner.json").read_text(encoding="utf-8"))["pid"]), 0)
    except ProcessLookupError:
        return False
    except (OSError, ValueError, KeyError, TypeError):
        return True
    return True


def sweep(root: Path | None = None, older_than: float = 3600.0) -> int:
    """Remove the folders of sessions a stopped app left behind (they may hold words of a document)."""
    root, gone = root or _root(), 0
    for folder in root.iterdir() if root.is_dir() else ():
        with contextlib.suppress(OSError):
            if time.time() - folder.stat().st_mtime > older_than or not _owned(folder):
                shutil.rmtree(folder, ignore_errors=True)
                gone += 1
    return gone


def command(claude: str, system: str, config: Path, model: str, names: Iterable[str] = library_reader.NAMES, parts: bool = False, effort: str = "high") -> list[str]:
    """The program's command line. It holds the standing instructions only; the task itself goes through standard input."""
    return [claude, "-p", "--system-prompt", system, "--mcp-config", str(config), "--strict-mcp-config", "--setting-sources", "",
            "--tools", "", "--disable-slash-commands", "--no-session-persistence",
            "--allowedTools", *(f"mcp__{SERVER}__{name}" for name in names),
            "--model", model, "--effort", effort, "--output-format", "stream-json", "--verbose", *(["--include-partial-messages"] if parts else [])]  # fmt: skip


def _environment(claude: str) -> dict[str, str]:
    env = {k: os.environ[k] for k in ENVIRONMENT if k in os.environ}
    # a server started with an almost empty environment has no user name, and on a Mac the program finds its sign-in by it (live, 24 Dec 2026)
    with contextlib.suppress(KeyError, OSError):
        name = pwd.getpwuid(os.getuid()).pw_name
        env = {"USER": name, "LOGNAME": name} | {k: v for k, v in env.items() if v}
    env["PATH"] = os.pathsep.join([str(Path(claude).parent), env.get("PATH", os.defpath)])
    # the model's window is a million tokens; by itself the program sums the work up at about a third of it, and the pages are then gone
    return env | {"MCP_TOOL_TIMEOUT": "600000", "MAX_MCP_OUTPUT_TOKENS": "60000", "CLAUDE_CODE_AUTO_COMPACT_WINDOW": "800000"}


_sign_in: tuple[float, str | None] = (0.0, None)
_asking = threading.Lock()
SIGNED_OUT = "signed out"


def sign_in_ends() -> str | None:
    """The last day Claude's sign-in on this computer can work ("2026-12-28"), from the program's own status command, asked every ten
    minutes on the side: a page never waits for it. `SIGNED_OUT` when it says so; None when it does not say. Only that one date is kept: the answer also names the account. No question goes to the model."""
    if (claude := program()) is None:
        return None
    if (not _sign_in[0] or time.monotonic() - _sign_in[0] > 600) and _asking.acquire(blocking=False):
        def ask() -> None:
            try:
                _ask_sign_in(claude)
            finally:
                _asking.release()

        try:
            threading.Thread(target=ask, daemon=True, name="claude-sign-in").start()
        except RuntimeError:  # no thread to spare: asked again at the next page
            _asking.release()
    return _sign_in[1]


def _ask_sign_in(claude: str) -> None:
    global _sign_in
    ends = None
    with contextlib.suppress(OSError, ValueError, AttributeError, subprocess.SubprocessError):
        said = subprocess.run([claude, "auth", "status", "--json"], capture_output=True, text=True, timeout=5, env=_environment(claude), stdin=subprocess.DEVNULL)
        told = json.loads(said.stdout)
        ends = SIGNED_OUT if told.get("loggedIn") is False else date.fromisoformat(str(told.get("loginExpiresAt"))[:10]).isoformat()
    _sign_in = (time.monotonic(), ends)


def _write(path: Path, body) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def web_command(claude: str, system: str, model: str, sites: Iterable[str] = ()) -> list[str]:
    """The same program with the public web search as its only tool: no paper, no file, no command. With `sites`: it opens pages of those
    sites instead, and of no other."""
    tool, may = ("WebFetch", [f"WebFetch(domain:{s})" for s in sites]) if sites else ("WebSearch", ["WebSearch"])
    return [claude, "-p", "--system-prompt", system, "--strict-mcp-config", "--setting-sources", "", "--tools", tool, "--disable-slash-commands", "--no-session-persistence",
            "--allowedTools", *may, "--model", model, "--effort", "medium", "--output-format", "stream-json", "--verbose"]  # fmt: skip


class _NoPapers:
    """In place of a reader: a session that is given no paper of ours and can ask for none."""

    calls = 0
    tools: tuple = ()
    opened = given = handed = frozenset()


class _Talk:
    """What the program says, line by line: counts, the model, the final answer. No line is kept or logged. `web`: the public search results too."""

    def __init__(self, web: bool = False) -> None:
        self.writing = ""  # the words of the message being written now (only when asked for: `run(said=...)`)
        self.heard_first: float | None = None  # when it asked Claude the first time, and when the last message's first words came
        self.words_first: float | None = None
        self.web: list[str] | None = [] if web else None
        self.requests: set[str] = set()
        self.model = self.text = ""
        self.paid = self.failed = self.used_up = self.signed_out = False
        self.done = False
        self.kept_back = 0

    def hear(self, line: str) -> None:
        try:
            said = json.loads(line)
        except ValueError:
            return
        if not isinstance(said, dict):
            return
        if said.get("type") == "stream_event":
            self._part(said.get("event"))
        elif said.get("type") == "system" and said.get("subtype") == "init":
            self.paid = str(said.get("apiKeySource") or "none") != "none"
        elif said.get("type") == "assistant":
            message = said.get("message") or {}
            self.heard_first = self.heard_first or time.monotonic()
            self.requests.add(str(message.get("id")))
            self.model = str(message.get("model") or self.model)
        elif said.get("type") == "user":
            self.kept_back += KEPT_BACK in line
            if self.web is not None and sum(map(len, self.web)) < WEB_MAX:
                self.web.append(line)
        elif said.get("type") == "result":
            self.done = True
            self.failed = bool(said.get("is_error"))
            self.used_up = self.failed and bool(re.search(r"\blimit\b", str(said.get("result") or ""), re.IGNORECASE))
            self.signed_out = self.failed and bool(re.search(r"not logged in|/login\b|authentication", str(said.get("result") or ""), re.IGNORECASE))
            self.text = str(said.get("result") or "")

    def _part(self, event: Any) -> None:
        """A piece of the message being written. Its thinking is never taken up, only its words; a new message begins anew."""
        if not isinstance(event, dict):
            return
        if event.get("type") == "message_start":
            self.heard_first = self.heard_first or time.monotonic()
            self.writing, self.words_first = "", None
        elif event.get("type") == "content_block_delta" and isinstance(delta := event.get("delta"), dict) and delta.get("type") == "text_delta":
            self.words_first = self.words_first or time.monotonic()
            self.writing += str(delta.get("text") or "")


def _end(process: subprocess.Popen) -> None:
    """The program and the relay it started, by the group they alone are in."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        if process.poll() is not None:
            return
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, sig)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(GRACE)


def _serve(folder: Path, reader: library_reader.Reader, over: threading.Event) -> None:
    """Answer the session's tool calls until it is over. A call that has not begun by then is dropped: a stopped question went on searching
    behind the next one (25 Dec 2026)."""

    def one(path: Path) -> None:
        if over.is_set():
            return
        try:
            call = json.loads(path.read_text(encoding="utf-8"))
            path.unlink(missing_ok=True)
            content, refused = reader.call(str(call.get("name") or ""), call.get("arguments") or {})
            if not over.is_set():
                _write(folder / "answers" / f"{call['id']}.json", {"content": content, "isError": refused})
        except (OSError, ValueError, KeyError) as exc:
            log.warning("claude_session: a tool call was not answered (%s)", type(exc).__name__)

    taken: set[str] = set()
    with ThreadPoolExecutor(AT_ONCE, thread_name_prefix="library-reader") as pool:
        while not over.wait(POLL):
            for path in sorted((folder / "calls").glob("[!.]*.json")):
                if path.name not in taken:
                    taken.add(path.name)
                    pool.submit(one, path)


def run(system: str, task: str, reader: library_reader.Reader | None, *, step: str, feature: str, seconds: float, stop: threading.Event | None = None, model: str = MODEL,
        sites: Iterable[str] = (), heard: Callable[[int, int], None] | None = None, said: Callable[[str], None] | None = None, effort: str = "high") -> Answer:  # fmt: skip
    """The session's answer to `task`. Never raises for the program's own failure: `ended` says how it went. `heard(requests, calls)` is told
    the counts while it works. `said(words)` is told the message being written, whole so far, a few times a second: it is NOT checked, may be a remark
    before a look-up instead of the answer, and starts anew with each message; only the returned text is the answer. The caller has asked the send gate for what `task` holds; `reader` asks it for every paper. No reader:
    a public web search and nothing of ours (`project_news`); then `task` holds public words only."""
    web, reader = reader is None, reader or _NoPapers()
    began, answer, stop = time.monotonic(), Answer(), stop or threading.Event()
    claude = program()
    if claude is None:
        answer.ended = NOT_FOUND
        return answer
    if (claude_host.queue_dir() / "disconnect").exists():  # a person pressed Disconnect: nothing is handed over, not even the question
        answer.ended = DISCONNECTED
        return answer
    sweep()
    folder = _root() / uuid.uuid4().hex
    for part in ("calls", "answers", "work"):
        (folder / part).mkdir(parents=True, mode=0o700)
    folder.chmod(0o700)
    talk, over = _Talk(web), threading.Event()
    process = None
    try:
        _write(folder / "tools.json", reader.tools)
        _write(folder / "owner.json", {"pid": os.getpid()})  # the relay ends the session when this app is gone
        config = folder / "config.json"
        _write(config, {"mcpServers": {SERVER: {"command": sys.executable, "args": [str(RELAY), "--dir", str(folder)]}}})
        process = subprocess.Popen(web_command(claude, system, model, sites) if web else command(claude, system, config, model, [t["name"] for t in reader.tools], parts=said is not None, effort=effort),
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   text=True, encoding="utf-8", cwd=folder / "work", env=_environment(claude), start_new_session=True)  # fmt: skip

        def listen() -> None:
            for line in process.stdout:
                talk.hear(line)

        def tell() -> None:
            with contextlib.suppress(OSError, ValueError):  # the program ended before it read the task: said by `ended`
                process.stdin.write(task)
                process.stdin.close()

        threads = [threading.Thread(target=t, daemon=True, name="claude-session") for t in (listen, tell, lambda: _serve(folder, reader, over))]
        for thread in threads:
            thread.start()
        answer.ended = _watched(process, talk, reader, stop, began + seconds, heard, said)
        threads[0].join(GRACE)
        if answer.ended == FINISHED:
            answer.text = talk.text.strip()
            if talk.paid:
                answer.text, answer.ended = "", PAID
            elif talk.failed or not answer.text:
                answer.text, answer.ended = "", NOT_SIGNED_IN if talk.signed_out else USED_UP if talk.used_up else FAILED
    except OSError as exc:
        log.warning("claude_session: the Claude program could not be started (%s)", type(exc).__name__)
    finally:
        over.set()
        if process is not None:
            _end(process)
        shutil.rmtree(folder, ignore_errors=True)
    answer.web = talk.web or []
    answer.model, answer.requests, answer.calls, answer.kept_back = talk.model, len(talk.requests), reader.calls, talk.kept_back
    answer.seconds = round(time.monotonic() - began, 1)

    def since(at: float | None) -> float | None:
        return None if at is None else round(at - began, 1)

    claude_host._usage({"at": round(time.time(), 3), "feature": feature, "step": step, "ok": answer.ended == FINISHED, "seconds": answer.seconds,
                        "prompt_chars": len(system) + len(task), "answer_chars": len(answer.text), "model": answer.model, "requests": answer.requests,
                        "tool_calls": answer.calls, "first_heard": since(talk.heard_first), "last_words_from": since(talk.words_first), "kept_back": answer.kept_back, "documents": sorted({d for d, _page in set(reader.opened)} | reader.given | reader.handed)})  # fmt: skip
    return answer


def _watched(process, talk: _Talk, reader: library_reader.Reader, stop: threading.Event, end: float, heard, said=None) -> str:
    """Wait for the program: until it ends, is stopped, runs out of time, or is not on the subscription."""
    away = claude_host.queue_dir() / "disconnect"
    last, told = None, ""
    while process.poll() is None and not talk.done:
        if talk.paid:
            return PAID
        if stop.wait(0.2):
            return STOPPED
        if time.monotonic() > end:
            return TOO_LONG
        if away.exists():
            return DISCONNECTED
        if heard is not None and (now := (len(talk.requests), reader.calls)) != last:
            last = now
            heard(*now)
        if said is not None and (words := talk.writing) and words != told:
            told = words
            said(words)
    return FINISHED
