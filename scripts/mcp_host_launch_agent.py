"""The macOS launch agent that keeps the Claude connection running (`scripts/mcp_host_supervisor.py`) from sign-in onwards.

    <the app's python> scripts/mcp_host_launch_agent.py install   [--home H] [--repo R] [--data-dir D] [--claude PATH] [--python P]
    <the app's python> scripts/mcp_host_launch_agent.py uninstall [--home H]
    <the app's python> scripts/mcp_host_launch_agent.py status    [--home H]

`install` writes ~/Library/LaunchAgents/com.rag-intelligence.mcp-host.plist and PRINTS the launchctl commands that load it;
`uninstall` prints the command that unloads it and removes the file; `status` says whether the file is there. This script never
calls launchctl itself: the person installing runs the printed commands. Standard library only; no network; no secret in the file.
"""

from __future__ import annotations

import argparse
import os
import plistlib
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LABEL = "com.rag-intelligence.mcp-host"
BASE_PATH = (
    "/usr/local/bin",
    "/opt/homebrew/bin",
    "/usr/bin",
    "/bin",
    "/usr/sbin",
    "/sbin",
)


def plist_path(home: Path) -> Path:
    return Path(home) / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def find_claude(home: Path) -> str:
    return shutil.which("claude") or str(Path(home) / ".local" / "bin" / "claude")


def agent(home: Path, repo: Path, data_dir: Path, claude: str, python: str) -> dict:
    """The launch agent's content: absolute paths only, no secret, no key."""
    repo, data_dir = Path(repo).resolve(), Path(data_dir).resolve()
    claude_path = Path(claude).expanduser().absolute()
    folders = [str(claude_path.parent), *BASE_PATH]
    path = os.pathsep.join(dict.fromkeys(folders))
    log = str(data_dir / "logs" / "mcp-host.log")
    return {
        "Label": LABEL,
        "ProgramArguments": [
            str(Path(python).absolute()),
            str(repo / "scripts" / "mcp_host_supervisor.py"),
            "--repo", str(repo),
            "--data-dir", str(data_dir),
            "--claude", str(claude_path),
            "--python", str(Path(python).absolute()),
        ],
        "RunAtLoad": True,
        "KeepAlive": True,
        "WorkingDirectory": str(repo),
        "EnvironmentVariables": {"PATH": path, "HOME": str(Path(home).absolute())},
        "StandardOutPath": log,
        "StandardErrorPath": log,
        "ProcessType": "Background",
    }  # fmt: skip


def load_commands(path: Path) -> list[str]:
    return [
        f'launchctl bootstrap gui/$(id -u) "{path}"',
        f"launchctl kickstart -k gui/$(id -u)/{LABEL}",
    ]


def unload_command(path: Path) -> str:
    return f'launchctl bootout gui/$(id -u) "{path}"'


def install(args: argparse.Namespace) -> int:
    home = Path(args.home).expanduser()
    repo = Path(args.repo)
    data_dir = Path(args.data_dir) if args.data_dir else repo / "backend" / "data"
    body = agent(home, repo, data_dir, args.claude or find_claude(home), args.python)
    (Path(data_dir) / "logs").mkdir(parents=True, exist_ok=True)
    path = plist_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plistlib.dumps(body))
    print(f"Written: {path}")
    claude = body["ProgramArguments"][body["ProgramArguments"].index("--claude") + 1]
    if not Path(claude).exists():
        print(
            f"Note: the claude program was not found at {claude}; the connection will say so."
        )
    print("To load it now (and at every sign-in from now on), run:")
    for line in load_commands(path):
        print(f"  {line}")
    return 0


def uninstall(args: argparse.Namespace) -> int:
    path = plist_path(Path(args.home).expanduser())
    print("First unload it (if it is loaded):")
    print(f"  {unload_command(path)}")
    if path.exists():
        path.unlink()
        print(f"Removed: {path}")
    else:
        print(f"Nothing to remove: {path} is not there.")
    return 0


def status(args: argparse.Namespace) -> int:
    path = plist_path(Path(args.home).expanduser())
    print(
        f"Installed: {path}"
        if path.exists()
        else f"Not installed: {path} is not there."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description="Install or remove the launch agent of the Claude connection."
    )
    p.add_argument("action", choices=("install", "uninstall", "status"))
    p.add_argument("--home", default=str(Path.home()))
    p.add_argument("--repo", default=str(REPO))
    p.add_argument("--data-dir", default=None, help="default: <repo>/backend/data")
    p.add_argument(
        "--claude",
        default=None,
        help="default: found on PATH or <home>/.local/bin/claude",
    )
    p.add_argument(
        "--python", default=sys.executable, help="the app's python (default: this one)"
    )
    args = p.parse_args(argv)
    return {"install": install, "uninstall": uninstall, "status": status}[args.action](
        args
    )


if __name__ == "__main__":
    raise SystemExit(main())
