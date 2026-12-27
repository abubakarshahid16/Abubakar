"""Keeps the app running on the computer that is its server, and makes its daily backup.

    <python 3.12> scripts/server_keeper.py watch     --data-dir D --start "bash /path/start.sh"
    <python 3.12> scripts/server_keeper.py backup    --data-dir D --backups B [--second S]
    <python 3.12> scripts/server_keeper.py install   --data-dir D --start "..." --backups B [--second S] [--home H]
    <python 3.12> scripts/server_keeper.py uninstall [--home H]
    <python 3.12> scripts/server_keeper.py status    --data-dir D --backups B

`install` writes two macOS launch agents and PRINTS the launchctl commands that load them (like `mcp_host_launch_agent.py`, it never
calls launchctl itself):
  * com.rag-intelligence.keeper  at sign-in and every minute: `watch`;
  * com.rag-intelligence.backup  every night at 02:30: `backup`.
Agents of the signed-in user, not system daemons: Claude's sign-in and the Gmail token are in that user's Keychain, which a daemon
cannot open. So the server signs its user in by itself after a restart (docs/NEW-MACHINE-SETUP.md).

WATCH starts the app only when nothing listens on one of its two ports. It leaves the app alone:
  * while `<data-dir>/server_keeper/PAUSED` exists (a person paused it), and while an update is being installed (`INSTALLERS`);
  * when a program listens but does not answer: it may be busy, so that is written down as a problem and nothing is stopped;
  * while an earlier start is still at work, and after `MAX_STARTS` starts in an hour, until the hour is over.

BACKUP is `backup_data.py`: backup and drill, retention, then the copy to the second disk (and drill) and the retention there. A failed step
stops the ones after it: old backups are thinned out in a place only after the new one is proven in that place. It holds the data folder
alone: the settings file and the start scripts are not in it.

Both write what they saw to `<data-dir>/server_keeper/`: fixed words, times and numbers. No document name, no text, no secret.
"""

from __future__ import annotations

import argparse
import contextlib
import http.client
import json
import os
import plistlib
import shlex
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backup_data

KEEPER = "com.rag-intelligence.keeper"
BACKUP = "com.rag-intelligence.backup"
BASE_PATH = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin")
#: Programs that stop and start the app themselves. While one runs, the app being down is no fault.
INSTALLERS = ("install_live.sh", "h-order13.sh", "h-start.sh", "library_transfer.py")
MAX_STARTS = 5
HOUR = 3600
START_SECONDS = 420  # longer than the start script itself waits for the app
LOW_DISK_GB = 50
OLD_BACKUP_HOURS = 30


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def folder(data_dir: Path) -> Path:
    path = Path(data_dir) / "server_keeper"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _read(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _write(path: Path, value: dict) -> None:
    part = path.with_suffix(".part")
    part.write_text(json.dumps(value, indent=1, sort_keys=True), encoding="utf-8")
    part.replace(path)


def listening(port: int) -> bool:
    with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), timeout=2):
        return True
    return False


def answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=10) as reply:
            return reply.status == 200
    except (OSError, http.client.HTTPException):
        return False


def is_installer(command: str) -> bool:
    """Does this command line RUN one of `INSTALLERS`? A program that only names one (an editor, this keeper's own `--start`) does not."""
    words = command.split()
    program = Path(words[0]).name.lower() if words else ""
    if program in INSTALLERS:
        return True
    if not (program.lstrip("-") in ("bash", "sh", "zsh") or program.startswith("python")):
        return False
    for word in words[1:]:
        if Path(word).name in INSTALLERS:
            return True
        if word == "-c" or word.endswith((".py", ".sh")):  # another script: what follows is only told to it
            return False
    return False


def installing() -> bool:
    """Is an update being installed? When the question cannot be asked: yes, so nothing is started into one."""
    try:  # -ww: whole lines, also without a terminal
        found = subprocess.run(["ps", "-axww", "-o", "command="], capture_output=True, text=True, timeout=20, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return True
    return any(is_installer(line) for line in found.splitlines())


def alive(pid: object) -> bool:
    if not isinstance(pid, int):
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def size_of(folder: Path) -> int:
    total = 0
    for path in folder.rglob("*"):
        with contextlib.suppress(FileNotFoundError):  # it went away between the two looks
            total += path.stat().st_size if path.is_file() else 0
    return total


def last_backup_hours(backups: Path) -> float | None:
    """The age of the newest proven backup; None when there is none."""
    if not backups.is_dir():
        return None
    made = [(p / backup_data.MANIFEST).stat().st_mtime for p in backup_data.proven(backups)]
    return round((time.time() - max(made)) / HOUR, 1) if made else None


def problems(data_dir: Path, backups: Path | None, port: int, pages_port: int) -> list[str]:
    found = []
    for name, number, url in (("the app", port, f"http://127.0.0.1:{port}/api/health"), ("the pages", pages_port, f"http://127.0.0.1:{pages_port}/")):
        if not listening(number):
            found.append(f"{name}: not running")
        elif not answers(url):
            found.append(f"{name}: running, but not answering")
    last = _read(folder(data_dir) / "backup.json").get("failed")
    if last:
        found.append(f"backup: the last one failed at {last}")
    free = shutil.disk_usage(data_dir).free / 1024**3
    if free < LOW_DISK_GB:
        found.append(f"disk: only {free:.0f} GB free")
    if backups is not None:
        age = last_backup_hours(backups)
        if age is None:
            found.append("backup: none yet")
        elif age > OLD_BACKUP_HOURS:
            found.append(f"backup: the newest is {age:.0f} hours old")
    return found


def watch(args: argparse.Namespace) -> int:
    home = folder(args.data_dir)
    state = _read(home / "watch.json")
    starts = [t for t in state.get("starts", []) if time.time() - t < HOUR]
    did, starter = "nothing", None
    down = not listening(args.port) or not listening(args.pages_port)
    if down and (home / "PAUSED").exists():
        did = "paused by a person"
    elif down and installing():
        did = "an update is being installed"
    elif down and starts and alive(state.get("starter")):  # its number is trusted for an hour: after that it can be another program's
        starter, did = state["starter"], "an earlier start is still at work"
    elif down and len(starts) >= MAX_STARTS:
        did = f"gave up for now: {MAX_STARTS} starts in an hour"
    elif down:
        starts.append(time.time())
        saved = {**state, "starts": starts}
        _write(home / "watch.json", saved)  # counted before it runs, so a start that ends this program still counts
        try:
            begun = subprocess.Popen(shlex.split(args.start), stdin=subprocess.DEVNULL, start_new_session=True)
            starter = begun.pid
            _write(home / "watch.json", {**saved, "starter": starter})
            code = begun.wait(timeout=START_SECONDS)
            starter = None
            up = listening(args.port) and listening(args.pages_port)
            did = f"the start failed (exit {code})" if code else "started the app" if up else "the start ended well, but something is still down"
        except subprocess.TimeoutExpired:
            did = "the start takes long"  # it is left at work: a second one beside it would be two apps on one database
        except OSError as exc:
            did = f"the start failed ({type(exc).__name__})"
    found = problems(args.data_dir, args.backups, args.port, args.pages_port)
    line = {"at": _now(), "did": did, "problems": found}
    _write(home / "watch.json", {**line, "starts": starts, "starter": starter})
    if did != state.get("did") or found != state.get("problems"):  # only what changed, so the log stays small
        with (home / "watch.log").open("a", encoding="utf-8") as log:
            log.write(json.dumps(line) + "\n")
    return 0


def backup(args: argparse.Namespace) -> int:
    home, began, done = folder(args.data_dir), time.time(), []
    keep = {"keep_daily": args.keep_daily, "keep_monthly": args.keep_monthly}
    step = "disk space"
    try:
        size = size_of(args.data_dir)
        if shutil.disk_usage(args.backups).free < size + LOW_DISK_GB * 1024**3:
            raise backup_data.BackupError(f"not enough free disk for a backup of {size / 1024**3:.0f} GB")
        step = "backup"
        made = backup_data.backup(args.data_dir, args.backups)
        done.append(step)
        step = "retention"
        backup_data.prune(args.backups, **keep)
        done.append(step)
        if args.second:
            step = "second copy"
            backup_data.offdisk(made, args.second)
            done.append(step)
            step = "retention of the second copies"
            backup_data.prune(args.second, **keep)
            done.append(step)
        failed = None
    except Exception as exc:  # noqa: BLE001 - whatever went wrong is written down; the next night tries again
        failed = f"{step}: {type(exc).__name__}"  # never the message: it can name a paper
        print(f"FAILED at {failed}", file=sys.stderr)
    _write(home / "backup.json", {"at": _now(), "done": done, "failed": failed, "seconds": round(time.time() - began)})
    return 1 if failed else 0


def agents(args: argparse.Namespace) -> dict[str, dict]:
    me, python, logs = Path(__file__).resolve(), str(Path(args.python).absolute()), folder(args.data_dir)
    common = ["--data-dir", str(args.data_dir), "--backups", str(args.backups)]
    second = ["--second", str(args.second)] if args.second else []
    path = os.pathsep.join([str(Path(args.home) / ".local" / "bin"), *BASE_PATH])

    def one(label: str, words: list[str], when: dict) -> dict:
        log = str(logs / f"{label.rsplit('.', 1)[1]}-agent.log")
        return {
            "Label": label, "ProgramArguments": [python, str(me), *words], **when,
            "WorkingDirectory": str(args.home), "EnvironmentVariables": {"PATH": path, "HOME": str(args.home), "LANG": "en_US.UTF-8"},
            "StandardOutPath": log, "StandardErrorPath": log, "ProcessType": "Interactive" if label == KEEPER else "Background",
        }  # fmt: skip

    ports = ["--port", str(args.port), "--pages-port", str(args.pages_port)]
    return {
        # Interactive: the app inherits the keeper's class, and any other one is slowed down. AbandonProcessGroup: launchd would otherwise end the app it just started when this short program ends.
        KEEPER: one(KEEPER, ["watch", *common, *ports, "--start", args.start], {"RunAtLoad": True, "StartInterval": 60, "AbandonProcessGroup": True}),
        BACKUP: one(BACKUP, ["backup", *common, *second], {"StartCalendarInterval": {"Hour": 2, "Minute": 30}}),
    }


def plist(home: Path, label: str) -> Path:
    return Path(home) / "Library" / "LaunchAgents" / f"{label}.plist"


def install(args: argparse.Namespace) -> int:
    lost = [w for w in shlex.split(args.start) if "/" in w and not Path(w).exists()]
    lost += [str(p) for p in (args.data_dir, args.backups, args.second) if p is not None and not p.is_dir()]
    if lost:
        print(f"REFUSED: not there: {', '.join(lost)}", file=sys.stderr)
        return 1
    for label, body in agents(args).items():
        path = plist(args.home, label)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(plistlib.dumps(body))
        print(f'Written: {path}\n  launchctl bootout gui/$(id -u)/{label}   (only if it was loaded before)\n  launchctl bootstrap gui/$(id -u) "{path}"')
    print("Nothing runs until the two bootstrap lines are run.")
    return 0


def uninstall(args: argparse.Namespace) -> int:
    for label in (KEEPER, BACKUP):
        path = plist(args.home, label)
        print(f"First run:  launchctl bootout gui/$(id -u)/{label}")
        path.unlink(missing_ok=True)
        print(f"Removed: {path}")
    return 0


def status(args: argparse.Namespace) -> int:
    found = problems(args.data_dir, args.backups, args.port, args.pages_port)
    print("\n".join(f"PROBLEM {p}" for p in found) or "OK: the app and the pages answer, there is disk space and a fresh backup")
    return 1 if found else 0


def _place(value: str) -> Path:
    return Path(value).expanduser().absolute()


def _command(value: str) -> str:
    """`~` written out: no shell does it when launchd runs the command."""
    return shlex.join(str(Path(w).expanduser()) if w.startswith("~/") else w for w in shlex.split(value))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("action", choices=("watch", "backup", "install", "uninstall", "status"))
    p.add_argument("--data-dir", type=_place)
    p.add_argument("--backups", type=_place, help="the folder of the daily backups")
    p.add_argument("--second", type=_place, help="a folder on another disk, for the second copy")
    p.add_argument("--start", type=_command, help="the command that starts the app and its pages, and does nothing if they already run")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--pages-port", type=int, default=5173)
    p.add_argument("--keep-daily", type=int, default=7)
    p.add_argument("--keep-monthly", type=int, default=12)
    p.add_argument("--home", type=_place, default=Path.home())
    p.add_argument("--python", default=sys.executable)
    args = p.parse_args(argv)
    needs = {"watch": ("data_dir", "start"), "backup": ("data_dir", "backups"), "install": ("data_dir", "start", "backups"), "status": ("data_dir",)}
    missing = [f"--{n.replace('_', '-')}" for n in needs.get(args.action, ()) if getattr(args, n) is None]
    if missing:
        p.error(f"{args.action} needs {', '.join(missing)}")
    return {"watch": watch, "backup": backup, "install": install, "uninstall": uninstall, "status": status}[args.action](args)


if __name__ == "__main__":
    sys.exit(main())
