"""THE READING TOOLS AS A CLAUDE SESSION SEES THEM (24 Dec 2026): a thin relay on its own standard input and output.

    <the app's python> scripts/mcp_library_server.py --dir <one session's folder>

The app starts one Claude session for one task (`backend/app/claude_session.py`) and this program beside it. Each tool call is written as a
small file into that session's folder; the app answers it there with the asking person's own access (`backend/app/library_reader.py`)
and this program passes the answer on. Standard library only. It opens no socket, reads no database and no document, holds no right of
its own and prints nothing but the protocol; the app removes the folder when the session ends."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import signal
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROTOCOL = "2025-06-18"
POLL = 0.03
#: The longest one tool call waits for the app (seconds).
LONGEST = 600.0
AT_ONCE = 8
#: How often it looks whether the app still runs (seconds).
WATCH = 5.0


def write_atomic(path: Path, body: dict) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def asked(folder: Path, name: str, arguments: dict, *, longest: float = LONGEST) -> dict:
    """The app's answer to one tool call: {"content", "isError"}; a plain refusal when none comes."""
    key = uuid.uuid4().hex
    answer = folder / "answers" / f"{key}.json"
    try:
        write_atomic(folder / "calls" / f"{key}.json", {"id": key, "name": name, "arguments": arguments})
        end = time.monotonic() + longest
        while time.monotonic() < end and folder.exists():
            if answer.exists():
                said = json.loads(answer.read_text(encoding="utf-8"))
                answer.unlink(missing_ok=True)
                return {"content": said["content"], "isError": bool(said.get("isError"))}
            time.sleep(POLL)
    except (OSError, ValueError, KeyError):
        pass
    return {"content": [{"type": "text", "text": "The app did not answer this call."}], "isError": True}


def app_is_gone(folder: Path) -> bool:
    """The app removed the session's folder, or is no longer running."""
    if not folder.exists():
        return True
    try:
        os.kill(int(json.loads((folder / "owner.json").read_text(encoding="utf-8"))["pid"]), 0)
    except ProcessLookupError:
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return False


def watch(folder: Path, session: int, every: float = WATCH) -> None:
    """End the Claude session (this program's own parent) when the app that started it is gone: nobody could stop it any more."""
    while not app_is_gone(folder):
        time.sleep(every)
    if os.getppid() == session and session > 1:
        with contextlib.suppress(OSError):
            os.kill(session, signal.SIGTERM)
    os._exit(0)


def handle(folder: Path, msg: dict) -> dict | None:
    method, mid = msg.get("method"), msg.get("id")
    if mid is None:
        return None  # a notification: nothing to answer
    if method == "initialize":
        version = (msg.get("params") or {}).get("protocolVersion") or PROTOCOL
        result = {"protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": {"name": "library", "version": "1"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": json.loads((folder / "tools.json").read_text(encoding="utf-8"))}
    elif method == "tools/call":
        params = msg.get("params") or {}
        result = asked(folder, str(params.get("name") or ""), params.get("arguments") or {})
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "method not found"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The app's reading tools for one Claude session.")
    parser.add_argument("--dir", required=True)
    folder = Path(parser.parse_args(argv).dir)
    out = threading.Lock()
    threading.Thread(target=watch, args=(folder, os.getppid()), daemon=True).start()

    def answer(msg: dict) -> None:
        said = handle(folder, msg)
        if said is not None:
            with out:
                sys.stdout.write(json.dumps(said, ensure_ascii=False) + "\n")
                sys.stdout.flush()

    with ThreadPoolExecutor(AT_ONCE) as pool:  # a session asks for several pages in one step
        for line in sys.stdin:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if isinstance(msg, dict):
                pool.submit(answer, msg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
