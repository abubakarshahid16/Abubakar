"""The permanent Claude connection (CLAUDE THROUGH MCP, owner, 30 Nov 2026): the supervisor that keeps one host running
(`scripts/mcp_host_supervisor.py`) and its launch agent (`scripts/mcp_host_launch_agent.py`).

No real claude program and no launchd: the host is a fake python script that ends the way it is told (normal, crash, sign-in
expired, usage limit, hang) and the clock is a fake that moves only when the supervisor sleeps. Invented values only."""

from __future__ import annotations

import importlib.util
import json
import plistlib
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        f"wp004_{name}", REPO / "scripts" / f"{name}.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sup_mod = _load("mcp_host_supervisor")
agent_mod = _load("mcp_host_launch_agent")

#: Invented page text a fake host prints: it must never reach the status file or the supervisor's log.
LEAK = "INVENTED-PAPER-TEXT design pressure 99.9 barg on page 7"

FAKE_HOST = f"""
import json, os, sys, time
mode = sys.argv[1]
out = os.environ.get("FAKE_ENV_OUT")
if out:
    with open(out, "w") as fh:
        json.dump(sorted(k for k in os.environ if k.startswith("ANTHROPIC")), fh)
if mode == "normal":
    print(json.dumps({{"is_error": False, "result": "Stopped after a long time with nothing to answer. {LEAK}"}}))
    sys.exit(0)
if mode == "crash":
    sys.stderr.write("Traceback: invented crash {LEAK}\\n")
    sys.exit(3)
if mode == "signin":
    print(json.dumps({{"is_error": True, "result": "Failed to authenticate: OAuth session expired and could not be refreshed"}}))
    sys.exit(1)
if mode == "limit":
    print(json.dumps({{"is_error": True, "result": "Claude AI usage limit reached, resets at 3pm", "terminal_reason": "x"}}))
    sys.exit(1)
if mode == "hang":
    time.sleep(60)
"""


class Clock:
    """A clock that moves only when the supervisor sleeps: no real waiting."""

    def __init__(self) -> None:
        self.t = 1_800_000_000.0
        self.slept: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.t += s


@pytest.fixture
def host(tmp_path):
    path = tmp_path / "fake_host.py"
    path.write_text(FAKE_HOST, encoding="utf-8")
    return path


def _sup(tmp_path, host, mode, *, env=None, min_healthy=0.0, logs=None):
    clock = Clock()
    s = sup_mod.Supervisor(
        tmp_path / "data", [sys.executable, str(host), mode], env=env, now=clock.now, sleep=clock.sleep,
        poll=0.05, grace=2.0, min_healthy=min_healthy, log=(logs.append if logs is not None else lambda _l: None),
    )  # fmt: skip
    return s, clock


def _status(s) -> dict:
    return json.loads(s.status_path.read_text(encoding="utf-8"))


def _until(s, pred, limit=10_000):
    for _ in range(limit):
        if pred():
            return
        s.tick()
    raise AssertionError(f"not reached in {limit} decisions; state {_status(s)}")


# ------------------------------------------------------------------ the ending of a host, sorted into fixed classes


@pytest.mark.parametrize(("code", "out", "err", "kind"), [
    (0, json.dumps({"is_error": False, "result": "done"}), "", "normal"),
    (1, json.dumps({"is_error": True, "result": "Failed to authenticate: OAuth session expired and could not be refreshed"}), "",
     "sign_in"),
    (1, json.dumps({"is_error": True, "result": "You have hit your usage limit"}), "", "limit"),
    (0, json.dumps({"is_error": True, "result": "API Error: rate limit"}), "", "limit"),
    (2, "", "segmentation fault", "failure"),
    (0, json.dumps({"is_error": True, "result": "something else"}), "", "failure"),
])  # fmt: skip
def test_the_hosts_ending_is_one_fixed_class(code, out, err, kind):
    assert sup_mod.classify(code, out, err) == kind


# ------------------------------------------------------------------ the supervisor


def test_a_host_runs_and_its_own_idle_stop_starts_a_fresh_one_at_once(tmp_path, host):
    logs: list[str] = []
    s, clock = _sup(tmp_path, host, "normal", logs=logs)
    s.tick()
    assert s.starts == 1 and _status(s)["state"] == "running"
    _until(s, lambda: s.starts == 2)
    assert s.restarts == 0 and s.failures == []  # a normal end is no failure
    assert not [x for x in clock.slept if x >= 1]  # and no wait before the fresh one
    s.stop_host()
    assert LEAK not in s.status_path.read_text(encoding="utf-8")
    assert not any(LEAK in line for line in logs)


def test_a_normal_end_right_after_the_start_counts_as_a_failure_so_it_never_loops_tightly(
    tmp_path, host
):
    s, _clock = _sup(tmp_path, host, "normal", min_healthy=60.0)
    s.tick()
    _until(s, lambda: s.proc is None)
    assert (
        s.failures and _status(s)["state"] == "starting" and _status(s)["restarts"] == 1
    )


def test_unexpected_ends_restart_with_a_growing_wait_then_stop_after_the_limit(
    tmp_path, host
):
    s, _clock = _sup(tmp_path, host, "crash")
    _until(
        s,
        lambda: (
            _status(s)["state"] == "stopped_after_failures"
            if s.status_path.exists()
            else False
        ),
    )
    assert s.starts == sup_mod.MAX_RESTARTS + 1
    assert _status(s)["restarts"] == sup_mod.MAX_RESTARTS
    waits = [round(b - a) for a, b in zip(s.failures, s.failures[1:], strict=False)]
    assert waits == sorted(waits) and waits[0] < waits[-1]  # the wait grows
    for _ in range(50):  # it waits for Connect Claude: never starts again by itself
        s.tick()
    assert s.starts == sup_mod.MAX_RESTARTS + 1
    status = s.status_path.read_text(encoding="utf-8")
    assert LEAK not in status and "Traceback" not in status
    assert set(_status(s)) == {
        "state",
        "since",
        "detail",
        "restarts",
        "pid",
        "supervisor_pid",
        "capacity",
        "extra_pids",
    }


def test_a_connect_request_starts_again_at_once_and_resets_the_count(tmp_path, host):
    s, _clock = _sup(tmp_path, host, "crash")
    _until(
        s,
        lambda: (
            s.status_path.exists() and _status(s)["state"] == "stopped_after_failures"
        ),
    )
    before = s.starts
    s.command[-1] = "hang"
    (s.root / "connect_requested").write_text("connect", encoding="utf-8")
    s.tick()
    assert not (s.root / "connect_requested").exists()
    assert (
        s.starts == before + 1
        and _status(s)["state"] == "running"
        and _status(s)["restarts"] == 0
    )
    assert s.failures == []
    s.stop_host()


def test_disconnect_stops_the_host_and_it_is_never_started_while_the_file_exists(
    tmp_path, host
):
    s, _clock = _sup(tmp_path, host, "hang")
    s.tick()
    assert s.proc is not None and s.proc.poll() is None
    proc = s.proc
    (s.root / "disconnect").write_text("x", encoding="utf-8")
    s.tick()
    assert proc.poll() is not None  # stopped
    assert _status(s) | {"since": None, "supervisor_pid": 0} == {
        "state": "disconnected", "since": None, "detail": sup_mod.DETAIL["disconnected"], "restarts": 0, "pid": None,
        "supervisor_pid": 0, "capacity": 1, "extra_pids": []}  # fmt: skip
    for _ in range(100):
        s.tick()
    assert s.starts == 1 and s.proc is None
    (s.root / "disconnect").unlink()
    s.tick()
    assert s.starts == 2 and _status(s)["state"] == "running"
    s.stop_host()


def test_a_disconnect_wins_over_a_connect_request(tmp_path, host):
    s, _clock = _sup(tmp_path, host, "hang")
    s.root.mkdir(parents=True)
    (s.root / "disconnect").write_text("x", encoding="utf-8")
    (s.root / "connect_requested").write_text("x", encoding="utf-8")
    for _ in range(20):
        s.tick()
    assert s.starts == 0 and _status(s)["state"] == "disconnected"


def test_sign_in_expired_waits_with_no_tight_loop_and_tries_again_only_after_the_long_pause(
    tmp_path, host
):
    s, clock = _sup(tmp_path, host, "signin")
    s.tick()
    _until(s, lambda: _status(s)["state"] == "sign_in_needed")
    started = clock.t
    slept = len(clock.slept)
    for _ in range(200):
        s.tick()
    assert s.starts == 1  # no retry inside the long pause
    assert (
        len(clock.slept) - slept == 200 and clock.t - started < sup_mod.LONG_PAUSE
    )  # every decision waited: no tight loop
    assert (
        s.status_path.read_text(encoding="utf-8").count("OAuth") == 0
    )  # the class only, never the text
    clock.t += sup_mod.LONG_PAUSE
    s.command[-1] = "hang"
    s.tick()
    assert s.starts == 2
    s.stop_host()


def test_a_usage_limit_is_limit_reached_and_a_connect_request_tries_now(tmp_path, host):
    s, _clock = _sup(tmp_path, host, "limit")
    s.tick()
    _until(s, lambda: _status(s)["state"] == "limit_reached")
    for _ in range(50):
        s.tick()
    assert s.starts == 1
    s.command[-1] = "hang"
    (s.root / "connect_requested").write_text("x", encoding="utf-8")
    s.tick()
    assert s.starts == 2 and _status(s)["state"] == "running"
    s.stop_host()


def test_the_host_never_gets_the_paid_apis_key_or_token(tmp_path, host):
    seen = tmp_path / "env.json"
    base = {"PATH": "/usr/bin", "ANTHROPIC_API_KEY": "sk-ant-invented-000", "ANTHROPIC_AUTH_TOKEN": "invented-token",
            "ANTHROPIC_MODEL_NOTE": "kept", "FAKE_ENV_OUT": str(seen)}  # fmt: skip
    env = sup_mod.child_env(sys.executable, base)
    assert "ANTHROPIC_API_KEY" not in env and "ANTHROPIC_AUTH_TOKEN" not in env
    assert str(Path(sys.executable).parent) in env["PATH"].split(":")
    s, _clock = _sup(tmp_path, host, "normal", env=env)
    assert s.once() == "starting"
    assert (
        json.loads(seen.read_text(encoding="utf-8")) == []
    )  # nothing named ANTHROPIC_* reaches the host
    status = s.status_path.read_text(encoding="utf-8")
    assert (
        "sk-ant" not in status and "invented-token" not in status and LEAK not in status
    )


def test_a_missing_claude_program_says_so_and_does_not_loop(tmp_path):
    clock = Clock()
    s = sup_mod.Supervisor(tmp_path / "data", [str(tmp_path / "no-such-claude")], env={}, now=clock.now, sleep=clock.sleep,
                           poll=0.05, log=lambda _l: None)  # fmt: skip
    for _ in range(30):
        s.tick()
    assert _status(s)["state"] == "claude_not_found" and s.starts == 0


def test_a_stop_signal_stops_the_host_and_does_not_write_disconnected(tmp_path, host):
    s, _clock = _sup(tmp_path, host, "hang")
    s.tick()
    proc = s.proc
    s.stopping = True
    s.run()
    assert (
        proc.poll() is not None and _status(s)["state"] == "stopped"
    )  # not "disconnected", and never left at "running" with nothing running


def test_the_command_and_the_mcp_config_name_only_the_review_tools(tmp_path):
    cfg = sup_mod.mcp_config(
        "/invented/venv/bin/python", Path("/invented/repo"), tmp_path
    )
    assert cfg == {"mcpServers": {"ragreview": {"command": "/invented/venv/bin/python",
                                                "args": ["/invented/repo/scripts/mcp_review_server.py", "--data-dir", str(tmp_path)]}}}  # fmt: skip
    cmd = sup_mod.host_command(
        "/invented/claude", "Invented prompt.", tmp_path / "c.json", "sonnet"
    )
    i = cmd.index("--allowedTools")
    assert cmd[i + 1 : i + 5] == ["mcp__ragreview__review_next_step", "mcp__ragreview__review_step_part",
                                  "mcp__ragreview__review_submit_answer", "mcp__ragreview__review_status"]  # fmt: skip
    assert (
        "--strict-mcp-config" in cmd and cmd[cmd.index("--output-format") + 1] == "json"
    )
    assert cmd[cmd.index("--model") + 1] == "sonnet" and cmd[1:3] == [
        "-p",
        "Invented prompt.",
    ]


def test_the_host_prompt_says_the_rules():
    text = (
        (REPO / "scripts" / "mcp_host_prompt.txt").read_text(encoding="utf-8").lower()
    )
    for words in ("review_next_step", "wait_seconds 50", "review_submit_answer", "word for word", "never invent",
                  "judge every item", "both figures", "only the four tools", "do not write", "keep waiting", "stop only"):  # fmt: skip
        assert words in text, words


def test_the_supervisor_opens_no_socket_of_its_own():
    for name in ("mcp_host_supervisor", "mcp_host_launch_agent"):
        src = (REPO / "scripts" / f"{name}.py").read_text(encoding="utf-8")
        for banned in (
            "import socket",
            "urllib",
            "http.client",
            "httpx",
            "requests",
            "anthropic",
        ):
            assert banned not in src.replace("ANTHROPIC_", ""), (name, banned)


# ------------------------------------------------------------------ the launch agent


def test_install_writes_the_agent_with_absolute_paths_and_no_secret(tmp_path, capsys):
    home, repo, data = tmp_path / "home", tmp_path / "repo", tmp_path / "data"
    claude = home / ".local" / "bin" / "claude"
    assert agent_mod.main(["install", "--home", str(home), "--repo", str(repo), "--data-dir", str(data),
                           "--claude", str(claude), "--python", "/invented/venv/bin/python"]) == 0  # fmt: skip
    path = home / "Library" / "LaunchAgents" / "com.rag-intelligence.mcp-host.plist"
    body = plistlib.loads(path.read_bytes())
    assert (
        body["RunAtLoad"] is True
        and body["KeepAlive"] is True
        and body["Label"] == "com.rag-intelligence.mcp-host"
    )
    args = body["ProgramArguments"]
    assert args[0] == "/invented/venv/bin/python" and args[1].endswith(
        "scripts/mcp_host_supervisor.py"
    )
    assert all(Path(a).is_absolute() for a in args if not a.startswith("--"))
    assert args[args.index("--claude") + 1] == str(claude) and args[
        args.index("--data-dir") + 1
    ] == str(data.resolve())
    assert (
        body["StandardOutPath"]
        == body["StandardErrorPath"]
        == str(data.resolve() / "logs" / "mcp-host.log")
    )
    assert str(claude.parent) in body["EnvironmentVariables"]["PATH"].split(":")
    raw = path.read_text(encoding="utf-8")
    assert "ANTHROPIC" not in raw and "sk-" not in raw and "TOKEN" not in raw.upper()
    out = capsys.readouterr().out
    assert "launchctl bootstrap gui/$(id -u)" in out and str(path) in out
    assert agent_mod.main(["status", "--home", str(home)]) == 0
    assert "Installed" in capsys.readouterr().out


def test_uninstall_prints_the_unload_command_and_removes_the_file(tmp_path, capsys):
    home = tmp_path / "home"
    agent_mod.main(["install", "--home", str(home), "--repo", str(tmp_path), "--data-dir", str(tmp_path / "d"),
                    "--claude", "/invented/claude"])  # fmt: skip
    capsys.readouterr()
    assert agent_mod.main(["uninstall", "--home", str(home)]) == 0
    out = capsys.readouterr().out
    assert "launchctl bootout gui/$(id -u)" in out
    assert not (
        home / "Library" / "LaunchAgents" / "com.rag-intelligence.mcp-host.plist"
    ).exists()
    agent_mod.main(["status", "--home", str(home)])
    assert "Not installed" in capsys.readouterr().out


def test_the_launch_agent_script_never_calls_launchctl_itself():
    src = (REPO / "scripts" / "mcp_host_launch_agent.py").read_text(encoding="utf-8")
    assert "subprocess" not in src and "os.system" not in src


def test_nothing_that_points_the_host_elsewhere_is_handed_over():
    M = sup_mod

    env = M.child_env("/invented/bin/claude", {
        "PATH": "/usr/bin", "HOME": "/invented", "ANTHROPIC_API_KEY": "sk-ant-invented", "ANTHROPIC_BASE_URL": "http://invented",
        "CLAUDE_CODE_USE_BEDROCK": "1", "AWS_PROFILE": "invented",
    })  # fmt: skip
    assert set(env) == {"PATH", "HOME"}


def test_the_host_gets_no_built_in_tool():
    M = sup_mod

    cmd = M.host_command(
        "claude", "prompt", Path("/invented/mcp_config.json"), "sonnet"
    )
    assert cmd[cmd.index("--tools") + 1] == ""


def test_a_host_left_by_a_killed_supervisor_is_stopped_before_a_new_one_starts(
    tmp_path,
):
    import json
    import subprocess
    import sys
    import time

    M = sup_mod

    marker = str(tmp_path / "mcp_host" / "mcp_config.json")
    left = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)", marker],
        start_new_session=True,
    )
    try:
        sup = M.Supervisor(
            tmp_path, ["invented-claude"], env={}, grace=3.0, log=lambda _l: None
        )
        sup.root.mkdir(parents=True, exist_ok=True)
        sup.status_path.write_text(
            json.dumps({"state": "running", "pid": left.pid}), encoding="utf-8"
        )
        assert sup.stop_leftover(marker) is True
        assert left.wait(timeout=5) is not None
        other = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            start_new_session=True,
        )
        sup.status_path.write_text(
            json.dumps({"state": "running", "pid": other.pid}), encoding="utf-8"
        )
        assert sup.stop_leftover(marker) is False  # not a host of ours: never touched
        time.sleep(0.2)
        assert other.poll() is None
        other.kill()
    finally:
        if left.poll() is None:
            left.kill()


def test_an_error_in_the_loop_never_leaves_the_host_running(tmp_path):
    import sys

    M = sup_mod

    sup = M.Supervisor(tmp_path, [sys.executable, "-c", "import time; time.sleep(60)"], env={}, grace=3.0, poll=0.05,
                       log=lambda _l: None)  # fmt: skip
    sup.start_host()
    proc = sup.proc

    def boom():
        raise RuntimeError("invented failure")

    sup.tick = boom
    try:
        sup.run()
    except RuntimeError:
        pass
    assert proc.poll() is not None
    assert M.json.loads(sup.status_path.read_text())["state"] == "stopped"


def test_a_claude_file_that_cannot_be_run_is_no_crash(tmp_path):
    M = sup_mod

    bad = tmp_path / "claude"
    bad.write_text("not a program", encoding="utf-8")
    sup = M.Supervisor(tmp_path, [str(bad)], env={}, log=lambda _l: None)
    sup.start_host()
    assert sup.proc is None and sup.hold == "claude_not_found"


def test_the_connected_app_answers_with_the_smartest_model_by_default():
    """Owner's standing order of 6 Dec 2026, item 1: app reviews use the smartest allowed engine (the walk found Sonnet)."""
    assert sup_mod.DEFAULT_MODEL == "opus"
    assert sup_mod.parse([]).model == "opus"
    assert sup_mod.parse(["--model", "sonnet"]).model == "sonnet"  # a test may still choose another


# ------------------------------------------------------------------ several sessions side by side (owner, 22 Dec 2026)


def _wait_file(root, rid, age=60.0):
    """A step waiting in the queue, written `age` seconds before the fake clock's moment."""
    name = f"{int((1_800_000_000.0 - age) * 1000):013d}-0001-{rid}"
    sup_mod.QUEUE._write_atomic(root / "requests" / f"{name}.json", {"id": name, "lane": "task", "deadline": 9e12})
    return name


def _many(tmp_path, host, extra="hang", most=3):
    s, clock = _sup(tmp_path, host, "hang")
    s.extra_command, s.most = [sys.executable, str(host), extra], most
    return s, clock


def test_more_sessions_start_only_while_steps_wait_and_never_more_than_the_most(tmp_path, host):
    s, clock = _many(tmp_path, host)
    for _ in range(5):
        s.tick()
    assert s.extras == [] and _status(s)["capacity"] == 3  # nothing waits: one session, room for three
    for n in range(6):
        _wait_file(s.root, f"q{n}")
    s.tick()
    assert len(s.extras) == 1
    for _ in range(5):
        clock.t += sup_mod.STARTING_SECONDS + 1
        s.tick()
    assert len(s.extras) == 2  # with the first session: three
    assert _status(s)["extra_pids"] == [x.proc.pid for x in s.extras]
    procs = [s.proc, *(x.proc for x in s.extras)]
    s.stop_host()
    assert all(p.poll() is not None for p in procs) and s.extras == []


def test_one_session_is_the_way_back_and_a_limit_goes_back_to_one(tmp_path, host):
    s, clock = _many(tmp_path, host, extra="limit")
    s.root.mkdir(parents=True, exist_ok=True)
    for asked, given in (("9", 9), ("40", 9)):  # eight replies side by side and one session for a person
        (s.root / "max_hosts").write_text(asked, encoding="utf-8")
        assert s.capacity() == given
    (s.root / "max_hosts").write_text("1", encoding="utf-8")
    _wait_file(s.root, "q")
    for _ in range(4):
        s.tick()
    assert s.extras == [] and _status(s)["capacity"] == 1
    (s.root / "max_hosts").unlink()
    s.tick()
    assert len(s.extras) == 1
    s.extras[0].proc.wait(timeout=10)
    s.tick()
    assert s.extras == [] and _status(s)["capacity"] == 1  # the usage limit: one session, and it is not tried again at once
    clock.t += sup_mod.LONG_PAUSE + 1
    s.tick()
    assert len(s.extras) == 1
    s.stop_host()


def test_the_extra_sessions_prompt_ends_soon_and_is_otherwise_the_same():
    prompt = sup_mod.PROMPT_FILE.read_text(encoding="utf-8")
    extra = sup_mod.extra_prompt(prompt)
    assert extra != prompt and extra.replace(sup_mod.SHORT_IDLE, sup_mod.LONG_IDLE) == prompt
