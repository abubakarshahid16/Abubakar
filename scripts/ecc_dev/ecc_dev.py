"""Switches ECC's learning and guards on or off for ONE development folder on one computer.

    python3 scripts/ecc_dev/ecc_dev.py on      # run inside the development folder
    python3 scripts/ecc_dev/ecc_dev.py status
    python3 scripts/ecc_dev/ecc_dev.py off     # the way back; what was learned stays

What it does: fetches ECC at one fixed commit into a tools folder outside the repository, lets ECC's own
installer put two of its modules THERE, and writes `.claude/settings.local.json` (not in git) here, which
uses the chosen programs only. It never touches ~/.claude, CLAUDE.md or `.claude/settings.json`.
It refuses a folder that holds the app's data. List and reasons: .claude/ECC.md.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import signal
import subprocess
import sys
from pathlib import Path

COMMIT = "88e768f5966094ce7ee163d205ce61c0a566ae31"
SOURCE = "https://github.com/affaan-m/ECC"
ROOT = Path(__file__).resolve().parents[2]
TOOLS = Path(os.environ.get("ECC_TOOLS") or Path.home() / "project" / "dev" / "ecc-tools").resolve()
SETTINGS = ROOT / ".claude" / "settings.local.json"
MARK = "written by scripts/ecc_dev/ecc_dev.py"


def run(*command: str, cwd: Path, home: Path | None = None) -> str:
    env = {**os.environ, "HOME": str(home)} if home else None
    return subprocess.run(command, cwd=cwd, check=True, text=True, capture_output=True, env=env).stdout.strip()


def data_here(root: Path) -> str | None:
    """The first sign that this folder holds the app's papers or database."""
    data = root / "backend" / "data"
    for name in ("uploads", "page_images", "watch-inbox"):
        if (data / name).is_dir() and any((data / name).iterdir()):
            return f"backend/data/{name}"
    for found in data.glob("*.db"):
        if found.stat().st_size > 5_000_000:
            return f"backend/data/{found.name}"
    return None


def install(tools: Path) -> None:
    source = tools / "src"
    if not source.exists():
        source.mkdir(parents=True)
        run("git", "init", "-q", cwd=source)
        run("git", "fetch", "-q", "--depth", "1", SOURCE, COMMIT, cwd=source)
        run("git", "checkout", "-q", "FETCH_HEAD", cwd=source)
    if run("git", "rev-parse", "HEAD", cwd=source) != COMMIT:
        sys.exit("stopped: the ECC copy is not the reviewed version")
    run("npm", "ci", "--omit=dev", "--ignore-scripts", "--no-audit", "--no-fund", cwd=source)
    installer = str(source / "scripts" / "install-apply.js")
    # ECC writes into the folder it is started in and keeps a list of installs in the home folder. Both are
    # the tools folder here: no session reads its settings, and ~/.claude stays as it is.
    run("node", installer, "--target", "claude-project", "--skills", "continuous-learning-v2",
        cwd=tools, home=tools)
    run("node", installer, "--target", "claude-project", "--modules", "hooks-runtime", "--enable-hooks",
        cwd=tools, home=tools)
    (tools / "learning.json").write_text(
        json.dumps({"version": "2.1", "observer": {
            "enabled": True, "run_interval_minutes": 240, "min_observations_to_analyze": 100}}) + "\n"
    )


def settings(tools: Path) -> dict:
    ecc = tools / ".claude"
    learn = {"type": "command", "command": f'python3 "{ROOT}/scripts/ecc_dev/observe_filter.py"', "async": True, "timeout": 10}
    learning = [{"matcher": "Bash|Read|Edit|Write|MultiEdit", "hooks": [learn]}]

    def node(script: str, **more: object) -> dict:
        return {"type": "command", "command": f'node "{ecc}/scripts/hooks/{script}"', "timeout": 10, **more}

    return {
        "_note": MARK,
        "env": {
            "ECC_OBSERVE": str(ecc / "skills" / "continuous-learning-v2" / "hooks" / "observe.sh"),
            "CLV2_CONFIG": str(tools / "learning.json"),
            "ECC_AGENT_DATA_HOME": str(tools / "data"),
            "CLV2_HOMUNCULUS_DIR": str(tools / "learned"),
            # At most one short Haiku reading in four hours, of the newest 300 steps.
            "ECC_OBSERVER_SIGNAL_EVERY_N": "400",
            "ECC_OBSERVER_ANALYSIS_COOLDOWN": "14400",
            "OBSERVER_INTERVAL_SECONDS": "14400",
            "OBSERVER_LAST_RUN_LOG": str(tools / "observer-last-run.log"),
            # The computer may stand unattended while a session works on it.
            "OBSERVER_MAX_IDLE_SECONDS": "0",
            "ECC_OBSERVER_MAX_ANALYSIS_LINES": "300",
            "ECC_SESSION_START_MAX_CHARS": "1500",
        },
        "hooks": {
            "PreToolUse": [{"matcher": "Bash", "hooks": [node("block-no-verify.js")]},
                           {"matcher": "Edit|Write|MultiEdit", "hooks": [node("config-protection.js")]}, *learning],
            "PostToolUse": learning,
            "PostToolUseFailure": learning,
            "SessionStart": [{"matcher": "startup|clear", "hooks": [node("session-start.js")]}],
            "Stop": [{"hooks": [node("cost-tracker.js", **{"async": True})]}],
        },
    }


def ours() -> bool:
    return SETTINGS.exists() and json.loads(SETTINGS.read_text()).get("_note") == MARK


def on() -> None:
    if found := data_here(ROOT):
        sys.exit(f"stopped: this folder holds the app's data ({found}). Learning is for code folders only.")
    if SETTINGS.exists() and not ours():
        sys.exit(f"stopped: {SETTINGS} exists already and is not ours. Nothing was changed.")
    TOOLS.mkdir(parents=True, exist_ok=True)
    install(TOOLS)
    SETTINGS.write_text(json.dumps(settings(TOOLS), indent=2) + "\n")
    status()


def stop_reader(tools: Path) -> None:
    """The reader runs on by itself after a session: stop it, and only it."""
    for file in (tools / "learned").glob("**/.observer.pid"):
        pid = file.read_text().strip()
        if not pid.isdigit():
            continue
        found = subprocess.run(["ps", "-o", "command=", "-p", pid], text=True, capture_output=True, check=False).stdout
        if "observer-loop.sh" in found and str(tools) in found:
            os.kill(int(pid), signal.SIGTERM)


def off() -> None:
    if not ours():
        sys.exit("nothing of ours is switched on here")
    stop_reader(TOOLS)
    SETTINGS.unlink()  # our own generated file; `on` writes it again
    print("off. Restart open sessions. What was learned stays in", TOOLS / "learned")


def status() -> None:
    learned = list((TOOLS / "learned").glob("**/instincts/personal/*.md"))
    print(f"{platform.node()}  {ROOT}\nswitched on: {'yes' if ours() else 'no'}\nlessons learned: {len(learned)}")
    for lesson in learned:
        print("  ", lesson)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("do", choices=("on", "off", "status"))
    {"on": on, "off": off, "status": status}[parser.parse_args().do]()
