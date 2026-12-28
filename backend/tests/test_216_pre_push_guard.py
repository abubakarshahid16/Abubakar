"""Order 216: the pre-push guard refuses a badly formatted push and passes a clean one.

Each case builds a throwaway git repository (a copy of `quality_ratchet.py`
and `ruff.toml`, an `origin/main` ref, a branch with one new Python file) and
runs the real `scripts/pre_push_guard.py` logic on it. Nothing here touches
the working repository, the network or a model.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "pre_push_guard", REPO / "scripts" / "pre_push_guard.py"
)
guard = importlib.util.module_from_spec(spec)
sys.modules["pre_push_guard"] = guard
spec.loader.exec_module(guard)

needs_ruff = pytest.mark.skipif(
    not guard.has_ruff(sys.executable), reason="ruff 0.16.6 not installed here"
)
BAD = "def f( a,b ):\n    return {'a':a,\n        'b':b}\n"
CLEAN = 'def f(a, b):\n    return {"a": a, "b": b}\n'


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy(REPO / "scripts" / "quality_ratchet.py", tmp_path / "scripts")
    shutil.copy(REPO / "scripts" / "verdict_path.py", tmp_path / "scripts")
    shutil.copy(REPO / "ruff.toml", tmp_path)
    shutil.copy(REPO / "scripts" / "check_client_identifiers.py", tmp_path / "scripts")
    (tmp_path / ".github").mkdir()
    shutil.copy(
        REPO / ".github" / "client-identifier-patterns.txt", tmp_path / ".github"
    )
    shutil.copy(REPO / ".github" / "client-data-hashes.txt", tmp_path / ".github")
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    _git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(tmp_path, "checkout", "-q", "-b", "work")
    (tmp_path / "backend" / "app").mkdir(parents=True)
    return tmp_path


def _commit(root: Path, name: str, text: str) -> None:
    (root / "backend" / "app" / name).write_text(text)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "work")


def _format_step_only(monkeypatch):
    """Run the real format-check step; the other checks need the full repository."""
    real = guard.plan
    monkeypatch.setattr(
        guard,
        "plan",
        lambda files, python, root=guard.REPO, base="origin/main": real(
            files, python, root, base
        )[:1],
    )
    monkeypatch.setattr(guard, "find_python", lambda root=guard.REPO: sys.executable)


@needs_ruff
def test_a_badly_formatted_new_file_is_refused_and_the_fix_is_named(
    repo, monkeypatch, capsys
):
    # numparse.py is on the verdict path (scripts/verdict_path.py): style stops
    _commit(repo, "numparse.py", BAD)
    _format_step_only(monkeypatch)
    assert guard.main(["--root", str(repo)]) == 1
    out = capsys.readouterr().out
    assert (
        "REFUSED" in out
        and "formatting of the lines this branch touched" in out
        and "numparse.py" in out
    )


@needs_ruff
def test_a_badly_formatted_file_off_the_verdict_path_warns_and_the_push_goes_on(
    repo, monkeypatch, capsys
):
    _commit(repo, "bad.py", BAD)
    _format_step_only(monkeypatch)
    assert guard.main(["--root", str(repo)]) == 0
    out = capsys.readouterr().out
    assert "REFUSED" not in out
    assert "WARNING (not a stop, off the verdict path)" in out
    assert "backend/app/bad.py" in out and "5 lines differ" in out


@needs_ruff
def test_a_clean_file_passes(repo, monkeypatch, capsys):
    _commit(repo, "clean.py", CLEAN)
    _format_step_only(monkeypatch)
    assert guard.main(["--root", str(repo)]) == 0
    assert "pre-push: ok" in capsys.readouterr().out


def test_missing_ruff_refuses_loudly_never_silently(repo, monkeypatch, capsys):
    _commit(repo, "x.py", CLEAN)
    monkeypatch.setattr(guard, "find_python", lambda root=guard.REPO: None)
    assert guard.main(["--root", str(repo)]) == 1
    assert "No Python with ruff" in capsys.readouterr().out


def test_a_branch_with_no_python_change_needs_no_ruff(repo, monkeypatch, capsys):
    (repo / "notes.md").write_text("hi\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "notes")
    monkeypatch.setattr(guard, "find_python", lambda root=guard.REPO: None)
    assert guard.main(["--root", str(repo)]) == 0


def test_a_branch_behind_main_gets_a_warning_not_a_block(repo, monkeypatch, capsys):
    _git(repo, "checkout", "-q", "main")
    (repo / "later.txt").write_text("x\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "main moved")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "checkout", "-q", "work")
    (repo / "notes.md").write_text("hi\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "notes")
    assert guard.main(["--root", str(repo)]) == 0
    assert "behind origin/main" in capsys.readouterr().out


def test_without_origin_main_the_push_is_refused_with_the_fetch_to_run(
    tmp_path, capsys
):
    # Fail safe: a push nothing could be compared against was never checked.
    _git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "a.txt").write_text("a\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    assert guard.main(["--root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "REFUSED" in out and "git fetch origin main" in out
    # an unresolvable base named by hand is refused the same way
    assert guard.main(["--root", str(tmp_path), "--base", "no-such-ref"]) == 1


def _hook(root: Path, folder: str, text: str, mode: int = 0o755) -> None:
    hook = root / folder / "pre-push"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(text)
    hook.chmod(mode)


GUARD_HOOK = '#!/bin/sh\nexec python3 "$(git rev-parse --show-toplevel)/scripts/pre_push_guard.py"\n'


def test_the_hook_check_fails_unless_git_runs_the_guard_on_push(tmp_path, capsys):
    _git(tmp_path, "init", "-q", "-b", "main")
    # nothing configured: git's own hooks folder holds no pre-push
    assert "NOT WIRED" in guard.hook_problem(tmp_path)
    assert guard.main(["--root", str(tmp_path), "--check-hook"]) == 1
    # the folder is configured but its hook cannot run
    _git(tmp_path, "config", "core.hooksPath", ".githooks")
    _hook(tmp_path, ".githooks", GUARD_HOOK, mode=0o644)
    assert "not executable" in guard.hook_problem(tmp_path)
    # an executable hook that runs something else
    _hook(tmp_path, ".githooks", "#!/bin/sh\nexit 0\n")
    assert "does not run" in guard.hook_problem(tmp_path)
    # the guard named only in a comment, an echo, or after an exit does not run
    for fake in (
        "#!/bin/sh\n# runs scripts/pre_push_guard.py\nexit 0\n",
        "#!/bin/sh\necho scripts/pre_push_guard.py\n",
        "#!/bin/sh\nexit 0\npython3 scripts/pre_push_guard.py\n",
        "#!/bin/sh\ntrue  # python3 scripts/pre_push_guard.py\n",
        # reviewer B's three, and their near relatives
        "#!/bin/sh\npython3 scripts/pre_push_guard.py || true\n",
        "#!/bin/sh\npython3 scripts/pre_push_guard.py || :\n",
        '#!/bin/sh\n[ "$x" = 1 ] || exit 0\npython3 scripts/pre_push_guard.py\n',
        "#!/bin/sh\nif false; then python3 scripts/pre_push_guard.py; fi\n",
        "#!/bin/sh\nif false; then\n  python3 scripts/pre_push_guard.py\nfi\n",
        '#!/bin/sh\ncase "$x" in\n  y) python3 scripts/pre_push_guard.py ;;\nesac\n',
    ):
        _hook(tmp_path, ".githooks", fake)
        assert "does not run" in guard.hook_problem(tmp_path), fake
    # wired: relative and absolute paths both count
    _hook(tmp_path, ".githooks", GUARD_HOOK)
    assert guard.hook_problem(tmp_path) is None
    _git(tmp_path, "config", "core.hooksPath", str(tmp_path / ".githooks"))
    assert guard.hook_problem(tmp_path) is None
    assert guard.main(["--root", str(tmp_path), "--check-hook"]) == 0
    assert "wired" in capsys.readouterr().out


def test_the_committed_pre_push_hook_is_executable_and_runs_the_guard():
    staged = subprocess.run(
        ["git", "ls-files", "-s", ".githooks/pre-push"],
        cwd=REPO,
        capture_output=True,
        text=True,
    ).stdout.split()
    if not staged:
        pytest.skip("not a git checkout")
    assert staged[0] == "100755", "the pre-push hook lost its executable bit"
    text = (REPO / ".githooks" / "pre-push").read_text(encoding="utf-8")
    assert "scripts/pre_push_guard.py" in text and "exec " in text


def test_each_kind_of_change_selects_its_checks(tmp_path):
    names = lambda files: [s[0] for s in guard.plan(files, "py", tmp_path)]  # noqa: E731
    assert names(["README.md"]) == ["no client data added"]
    py = names(["backend/app/x.py"])
    assert (
        py[0].startswith("formatting")
        and "mutation anchors" in py
        and "contract types" not in py
    )
    assert "contract types" in names(["contracts/types.ts", "backend/app/x.py"])
    assert names(["frontend/src/a.tsx"]) == [
        "no mistake that came back",
        "no client data added",
    ]  # no node_modules here: skipped, not failed


def test_a_longer_version_number_is_not_the_pinned_one(monkeypatch):
    monkeypatch.setattr(
        guard, "_run", lambda cmd, cwd, timeout=300: (0, "ruff 0.16.60\n")
    )
    assert not guard.has_ruff("py")
    monkeypatch.setattr(
        guard, "_run", lambda cmd, cwd, timeout=300: (0, f"ruff {guard.RUFF_VERSION}\n")
    )
    assert guard.has_ruff("py")


def test_every_base_using_step_follows_the_base_asked_for(tmp_path):
    steps = guard.plan(["backend/app/x.py"], "py", tmp_path, "upstream/release")
    with_base = [cmd for _, cmd, _, _ in steps if "--base" in cmd]
    assert len(with_base) == 3  # format-check, repeated mistakes, client data
    for cmd in with_base:
        assert cmd[cmd.index("--base") + 1] == "upstream/release"
    assert not any("origin/main" in part for _, cmd, _, _ in steps for part in cmd)


def test_the_real_hook_passes_the_stricter_reading():
    assert guard.runs_guard(
        (REPO / ".githooks" / "pre-push").read_text(encoding="utf-8")
    )


def test_a_delete_only_push_passes_without_checking(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PRE_PUSH_NOTHING_TO_CHECK", "1")
    assert guard.main(["--root", str(tmp_path)]) == 0
    assert "nothing to check" in capsys.readouterr().out


def test_an_app_change_runs_the_house_rules_and_each_one_exists(monkeypatch, tmp_path):
    monkeypatch.setattr(guard, "find_test_python", lambda root=None: "py")
    steps = {s[0]: s[1] for s in guard.plan(["backend/app/x.py"], "py", tmp_path)}
    assert [t[6:] for t in steps["house rules"] if t.startswith("tests/")] == list(
        guard.HOUSE_RULE_TESTS
    )
    assert "house rules" not in [
        s[0] for s in guard.plan(["backend/tests/test_x.py"], "py", tmp_path)
    ]
    for one in guard.HOUSE_RULE_TESTS:
        name, test = one.split("::")
        text = (REPO / "backend" / "tests" / name).read_text(encoding="utf-8")
        assert f"def {test}(" in text, f"{one} was renamed or removed"


def test_a_checkout_that_cannot_run_the_house_rules_says_so(
    monkeypatch, tmp_path, capsys
):
    monkeypatch.setattr(guard, "find_test_python", lambda root: None)  # no Python with the app's packages
    monkeypatch.setattr(guard, "changed_files", lambda base, root: ["backend/app/x.py"])
    monkeypatch.setattr(guard, "is_behind", lambda base, root: False)
    monkeypatch.setattr(guard, "find_python", lambda root: "py")
    monkeypatch.setattr(guard, "_run", lambda cmd, cwd, timeout=300: (0, ""))
    assert guard.main(["--root", str(tmp_path)]) == 0
    assert "NOT RUN" in capsys.readouterr().out


def test_running_the_changed_tests_gives_a_clone_both_checks(tmp_path):
    """Not through `core.hooksPath`: that would also switch on post-checkout, which puts
    a plain clone back on main as if it were the live checkout."""
    tools = tmp_path / "tools"
    tools.mkdir()
    env = {
        **{k: v for k, v in os.environ.items() if k != "CI"},
        "HOME": str(tmp_path),  # no global git settings, no gitleaks in ~/.local/bin
        "PATH": f"{tools}:/usr/bin:/bin",
        "GIT_CONFIG_NOSYSTEM": "1",
    }

    def open_session(root):
        code = (
            f"import sys; sys.path.insert(0, {str(REPO / 'scripts')!r})\n"
            "from pathlib import Path; import test_changed\n"
            f"test_changed.switch_on_the_checks(Path({str(root)!r}))"
        )
        return subprocess.run(
            [sys.executable, "-c", code],
            check=True,
            env=env,
            capture_output=True,
            text=True,
        ).stdout

    def clone(name):
        root = tmp_path / name
        init = ["git", "init", "-q", "--template=", str(root)]
        subprocess.run(init, check=True, env=env)
        shutil.copytree(REPO / ".githooks", root / ".githooks")
        (root / "scripts").mkdir()
        shutil.copy(REPO / "scripts" / "session_hooks.sh", root / "scripts")
        return root, root / ".git" / "hooks"

    bare, hooks = clone("no gitleaks")
    script = bare / "scripts" / "session_hooks.sh"  # this computer may have gitleaks
    text = script.read_text().replace("/opt/homebrew/bin/", "/none/")
    script.write_text(text.replace("/usr/local/bin/", "/none/"))
    assert "NOT installed" in open_session(bare)
    assert [h.name for h in hooks.iterdir()] == ["pre-push"]

    (tools / "gitleaks").write_text("#!/bin/sh\n")
    (tools / "gitleaks").chmod(0o755)
    fresh, hooks = clone("fresh")
    assert open_session(fresh) == ""
    assert sorted(h.name for h in hooks.iterdir()) == ["pre-commit", "pre-push"]
    assert all(os.access(h, os.X_OK) for h in hooks.iterdir())

    assert guard.hook_problem(fresh) is None

    # the client list sits beside the real check, and is read from there
    (fresh / ".githooks" / "client-identifiers.local").write_text("INVENTEDCLIENT\n")
    (fresh / "note.txt").write_text("a line about INVENTEDCLIENT\n")
    git = ["git", "-C", str(fresh), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "switch", "-q", "-c", "work"], check=True, env=env)
    subprocess.run([*git, "add", "note.txt"], check=True, env=env)
    said = [*git, "commit", "-m", "x"]
    done = subprocess.run(said, env=env, capture_output=True, text=True)
    assert done.returncode != 0 and "BLOCKED" in done.stdout + done.stderr
    (fresh / "note.txt").write_text("a line about nobody\n")
    subprocess.run([*git, "add", "note.txt"], check=True, env=env)
    subprocess.run(said, check=True, env=env, capture_output=True)

    linked = tmp_path / "linked"  # a worktree has no list of its own
    add = [*git, "worktree", "add", "-q", "-b", "other", str(linked)]
    subprocess.run(add, check=True, env=env)
    (linked / "note.txt").write_text("a line about INVENTEDCLIENT\n")
    said[2] = git[2] = str(linked)
    subprocess.run([*git, "add", "note.txt"], check=True, env=env)
    done = subprocess.run(said, env=env, capture_output=True, text=True)
    assert done.returncode != 0 and "BLOCKED" in done.stdout + done.stderr

    own, hooks = clone("own")  # what somebody chose is kept
    hooks.mkdir()
    (hooks / "pre-push").write_text("mine")
    open_session(own)
    assert (hooks / "pre-push").read_text() == "mine"

    wired, hooks = clone("wired")
    setting = ["git", "-C", str(wired), "config", "core.hooksPath", ".githooks"]
    subprocess.run(setting, check=True, env=env)
    open_session(wired)
    assert not hooks.exists()
