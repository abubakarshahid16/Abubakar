"""Order 216: the checks every push must pass, run BEFORE the push.

Rule R1 (order 215) was written down and still skipped three times in one day,
so a machine now refuses the push. Only what the branch changed against
`origin/main` is checked, so it stays fast (target: under 60 s):

  * formatting of the lines the branch touched: `quality_ratchet.py format-check
    --base origin/main` - NOT whole-file `ruff format --check`, which would
    fail on every drifting line of a big file the branch only touched a little;
  * STYLE and SIZE checks (formatting, the size and quality ratchet, the lint baseline)
    stop only for files on the verdict path (`scripts/verdict_path.py`, the one list);
    for every other file they print a WARNING naming the file and the number and
    the push goes on (owner order, 12 Nov 2026). Every other check stops everywhere;
  * the size and quality ratchet (`quality_ratchet.py check`, the same line CI runs),
    `check_lint_baseline.py check`, `check_mutation_anchors.py`,
    `check_system_map.py` (Python changes);
  * `gen_contract_types.py --check` when contract files or models changed;
  * the frontend type check when frontend files changed;
  * the house-rule tests (`HOUSE_RULE_TESTS`) when a file under backend/app changed: the
    list-keeping checks that most often sent a pull request back (measured 24 Dec 2026), and
    the tests `lessons.py` learned from the red runs since;
  * no second number reader or text fold outside `numparse` (`check_second_number_reader.py`, the CI test
    `test_w2_number_parser`: three PRs of one batch were sent back for it);
  * no mistake that came back (`repeat_blocks.py`): tests, files that decide answers, changes too large to review;
  * no client data added (`check_client_identifiers.py`), on every push.

It also WARNS (never blocks) when the branch is behind `origin/main` (R2).

NOTE: the diff is `origin/main...HEAD` of the CHECKED-OUT branch; pushing a different
branch than the one checked out checks the wrong files.

ruff is found the same way on the Mac and in cloud sessions: `$PRE_PUSH_PYTHON`,
then `backend/.venv`, then the Python running this script, `python3`, `python`;
the first that reports ruff 0.16.6 wins. If none does the push is REFUSED with
a message saying so - it never passes, or blocks, silently.

    python scripts/pre_push_guard.py            # what .githooks/pre-push runs
    python scripts/pre_push_guard.py --base origin/main
    python scripts/pre_push_guard.py --check-hook  # exit 1 unless the hook text calls this
                                                   # (a text check, not proof it runs)

A missing or unresolvable comparison base REFUSES the push (nothing could be checked).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lessons  # noqa: E402 - beside this file
import repeat_blocks  # noqa: E402 - beside this file

REPO = Path(__file__).resolve().parent.parent
RUFF_VERSION = "0.16.6"
BUDGET_SECONDS = 60
FRONTEND_NODE_TSC = ("node_modules", "typescript", "bin", "tsc")

#: Tests that read the whole app for one fixed rule ("a new route has an area", "a new
#: document column is filed"). `test_changed.py` finds them too, among minutes of other
#: tests; here they run alone, in seconds, before CI spends seven minutes on the same answer.
HOUSE_RULE_TESTS = (
    "test_api_tags.py::test_every_operation_has_exactly_one_known_area",
    "test_w1_document_refs_registry.py::test_every_document_reference_is_in_the_registry",
    "test_o14_sealed_records.py::test_every_table_the_source_makes_with_a_document_column_is_filed_and_the_old_gaps_only_shrink",
    "test_aim_gate_routes.py::test_each_sentence_has_one_home_in_the_backend",
    "test_socket_containment.py::test_only_the_allowlisted_transports_open_a_socket",
    "test_w3_633_silent_excepts.py::test_no_new_silent_handler_of_any_exception_type",
    "test_env_isolation.py::test_every_risky_setting_is_classified",
    "test_w19_chat_gantt.py::test_one_function_checks_every_visual_date",
)


def _run(cmd: list[str], cwd: Path, timeout: int = 300) -> tuple[int, str]:
    try:
        done = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 124, f"{type(exc).__name__}: {exc}"
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def has_ruff(python: str, root: Path = REPO) -> bool:
    code, out = _run([python, "-m", "ruff", "--version"], root, timeout=30)
    return (
        code == 0 and re.search(rf"\bruff {re.escape(RUFF_VERSION)}\b", out) is not None
    )


def candidate_pythons(root: Path = REPO) -> list[str]:
    found = [os.environ.get("PRE_PUSH_PYTHON", "")]
    for rel in (
        ("backend", ".venv", "bin", "python"),
        ("backend", ".venv", "Scripts", "python.exe"),
    ):
        found.append(str(root.joinpath(*rel)))
    found += [
        sys.executable,
        shutil.which("python3") or "",
        shutil.which("python") or "",
    ]
    seen: list[str] = []
    for one in found:
        if one and one not in seen and (Path(one).exists() or shutil.which(one)):
            seen.append(one)
    return seen


def find_python(root: Path = REPO) -> str | None:
    return next((p for p in candidate_pythons(root) if has_ruff(p, root)), None)


def find_test_python(root: Path = REPO) -> str | None:
    """A Python that can start the backend tests, or None: they need the app's packages, which a
    light cloud session may not have. Without the staged models `push_tests.py` starts them too."""
    needs = "import fastapi, pytest"
    return next(
        (
            p
            for p in candidate_pythons(root)
            if _run([p, "-c", needs], root, 30)[0] == 0
        ),
        None,
    )


def changed_files(base: str, root: Path = REPO) -> list[str] | None:
    code, out = _run(
        [
            "git",
            "diff",
            "--no-renames",
            "--name-only",
            "--diff-filter=ACMR",
            f"{base}...HEAD",
        ],
        root,
        60,
    )
    return None if code else [line for line in out.splitlines() if line.strip()]


def hook_problem(root: Path = REPO) -> str | None:
    """None when `git push` in `root` runs this guard: the hooks folder git uses
    (core.hooksPath, else .git/hooks) holds an executable `pre-push` that names
    scripts/pre_push_guard.py. Otherwise a plain sentence saying what is wrong."""
    code, out = _run(["git", "rev-parse", "--git-path", "hooks"], root, 30)
    if code:
        return f"not a git checkout ({root})"
    hooks = Path(out.strip())
    if not hooks.is_absolute():
        hooks = root / hooks
    hook = hooks / "pre-push"
    fix = (
        f'cd "{root}" && bash scripts/session_hooks.sh   '
        "(the live checkout: git config core.hooksPath .githooks)"
    )
    if not hook.is_file():
        return f"NOT WIRED: no {hook}. Fix: {fix}"
    if not os.access(hook, os.X_OK):
        return f"NOT WIRED: {hook} is not executable. Fix: chmod +x {hook}"
    text = hook.read_text(encoding="utf-8", errors="replace")
    ours = root / ".githooks" / "pre-push"
    if '/.githooks/pre-push" "$@"' in text and ours.is_file():
        text = ours.read_text(encoding="utf-8", errors="replace")  # a pointer to it
    if not runs_guard(text):
        return f"NOT WIRED: {hook} does not run scripts/pre_push_guard.py. Move it away, then: {fix}"
    return None


def runs_guard(script: str) -> bool:
    """Does this hook script call the guard? A TEXT check, not proof that the hook
    runs it: the guard must sit on a command line (not a comment, an echo or
    printf), outside any `if` or `case`, with no `|| true` / `|| :` swallowing
    its result, and with no `exit` on any line before it, conditional or not."""
    depth = 0
    for line in script.splitlines():
        code = line.split(" #", 1)[0].strip()
        if not code or code.startswith("#"):
            continue
        words = re.findall(r"[A-Za-z_]+", code)
        if "exit" in words:
            return False
        if "pre_push_guard.py" in code:
            return (
                depth == 0
                and not re.match(r"(echo|printf|:)\b", code)
                and not re.search(r"\|\|\s*(true|:)(\s|;|$)", code)
                and not ({"if", "case", "then"} & set(words))
            )
        depth += sum(w in ("if", "case") for w in words) - sum(
            w in ("fi", "esac") for w in words
        )
    return False


def is_behind(base: str, root: Path = REPO) -> bool:
    code, _ = _run(["git", "merge-base", "--is-ancestor", base, "HEAD"], root, 30)
    return code != 0


def touches_app(files: list[str]) -> bool:
    return any(f.startswith("backend/app/") and f.endswith(".py") for f in files)


def _touches_models(files: list[str], root: Path) -> bool:
    for name in files:
        if name.startswith(("contracts/", "scripts/gen_")):
            return True
        if name.startswith("backend/app/") and name.endswith(".py"):
            try:
                text = (root / name).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if "BaseModel" in text or "sent_defaults" in text:
                return True
    return False


def plan(
    files: list[str], python: str | None, root: Path = REPO, base: str = "origin/main"
) -> list[tuple[str, list[str], Path, str]]:
    """(label, command, cwd, the fix to print on failure) for each check that applies."""
    steps: list[tuple[str, list[str], Path, str]] = []
    scripts = root / "scripts"
    if any(f.endswith(".py") for f in files) and python:
        steps.append(
            (
                "formatting of the lines this branch touched",
                [
                    python,
                    str(scripts / "quality_ratchet.py"),
                    "format-check",
                    "--base",
                    base,
                ],
                root,
                "format ONLY the lines you changed (or a new file whole): "
                "python -m ruff format <new-file>; for an old file, rewrap just your lines to ruff's shape",
            )
        )
        steps.append(
            (
                "size and quality ratchet",
                [
                    python,
                    str(scripts / "quality_ratchet.py"),
                    "check",
                    "--baseline",
                    "eval/quality/baseline.json",
                ],
                root,
                "a file or function got longer: shrink it, or move code out (the numbers may only go down)",
            )
        )
        steps.append(
            (
                "ruff lint baseline",
                [python, str(scripts / "check_lint_baseline.py"), "check"],
                root,
                "fix the new finding it names (do not run `record` to hide it)",
            )
        )
        steps.append(
            (
                "every module is reached",
                [python, str(scripts / "check_unused_modules.py")],
                root,
                "wire the new module in, or delete it",
            )
        )
        steps.append(
            (
                "flag register",
                [python, str(scripts / "check_flag_expiry.py"), "--no-dates"],
                root,
                "list the new on/off setting in docs/flags.md",
            )
        )
        steps.append(
            (
                "no test-sheet names in code",
                [python, str(scripts / "check_no_test_sheet_names.py")],
                root,
                "remove the datasheet/part name it shows from the code (order 143: no per-sheet code)",
            )
        )
        steps.append(
            (
                "no second number reader",
                [python, str(scripts / "check_second_number_reader.py")],
                root,
                "rename the digit-run pattern, or call app.word_fold.fold_compat instead of an NFKC fold; "
                "read numbers only through app.numparse",
            )
        )
        steps.append(
            (
                "mutation anchors",
                [python, str(scripts / "check_mutation_anchors.py")],
                root,
                "re-anchor the mutation it names in scripts/mutations/",
            )
        )
        steps.append(
            (
                "system map",
                [python, str(scripts / "check_system_map.py")],
                root,
                "list the new module in docs/system-map.md",
            )
        )
    if python and _touches_models(files, root):
        steps.append(
            (
                "contract types",
                [python, str(scripts / "gen_contract_types.py"), "--check"],
                root,
                "python scripts/gen_contract_types.py, then commit contracts/generated",
            )
        )
    tester = find_test_python(root) if touches_app(files) else None
    if tester:
        steps.append(
            (
                "house rules",
                [
                    tester,
                    str(scripts / "push_tests.py"),
                    *(f"tests/{t}" for t in HOUSE_RULE_TESTS),
                ],
                root / "backend",
                "the failed test names the list to add the new route, setting, table or call to",
            )
        )
    if any(f.startswith("frontend/") for f in files):
        tsc = root / "frontend" / Path(*FRONTEND_NODE_TSC)
        node = shutil.which("node")
        if tsc.exists() and node:
            steps.append(
                (
                    "frontend type check",
                    [node, str(tsc), "-p", "tsconfig.app.json", "--noEmit"],
                    root / "frontend",
                    "fix the type error it names",
                )
            )
    if repeat_blocks.concerns(files):
        steps.append(
            (
                "no mistake that came back",
                [sys.executable, str(scripts / "repeat_blocks.py"), "--base", base],
                root,
                "do what it says above; how it works: scripts/repeat_blocks.py",
            )
        )
    steps.append(
        (
            "no client data added",
            [
                sys.executable,
                str(scripts / "check_client_identifiers.py"),
                "--base",
                base,
                "--commits",
            ],
            root,
            "write the role or an invented value instead; never paste the hit anywhere public",
        )
    )
    return steps


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--root", default=str(REPO))
    ap.add_argument(
        "--check-hook",
        action="store_true",
        help="only check that git runs this guard on push; exit 1 when it does not",
    )
    args = ap.parse_args(argv)
    root = Path(args.root)
    started = time.monotonic()

    if os.environ.get("PRE_PUSH_NOTHING_TO_CHECK") == "1":
        print("pre-push: only branch deletes, nothing to check")
        return 0
    if args.check_hook:
        problem = hook_problem(root)
        print(
            f"pre-push hook: {problem}"
            if problem
            else "pre-push hook: wired (a text check of the hook file, not proof that it runs)"
        )
        return 1 if problem else 0
    files = changed_files(args.base, root)
    if files is None:
        # Fail safe: with no base nothing can be compared, so nothing was checked;
        # a push that was never checked must not pass as if it had been.
        print(
            f"pre-push: REFUSED. The comparison base {args.base} was not found, so nothing could be checked.\n"
            "  Fix: git fetch origin main   (then push again)"
        )
        return 1
    if is_behind(args.base, root):
        print(
            f"WARNING (R2): this branch is behind {args.base}. Merge main first: git merge {args.base}"
        )
    needs_python = any(f.endswith(".py") for f in files)
    python = find_python(root) if needs_python or _touches_models(files, root) else None
    if needs_python and python is None:
        print(
            f"pre-push: REFUSED. No Python with ruff {RUFF_VERSION} found, so the format and lint checks cannot run.\n"
            "  Looked at: $PRE_PUSH_PYTHON, backend/.venv, the Python running this hook, python3, python.\n"
            f"  Fix: python3 -m pip install ruff=={RUFF_VERSION}   (or: PRE_PUSH_PYTHON=/path/to/python git push)"
        )
        return 1
    failed = []
    warnings: list[str] = []
    for label, cmd, cwd, fix in plan(files, python, root, args.base):
        t0 = time.monotonic()
        code, out = _run(cmd, cwd)
        took = time.monotonic() - t0
        print(f"  {'ok  ' if code == 0 else 'FAIL'} {label} ({took:.0f}s)")
        if code:
            failed.append((label, fix))
            print(re.sub(r"(?m)^", "      ", out.strip()[-1500:]))
        else:
            # style stops outside the verdict path are warnings: show every one
            # (a passing step prints nothing else), with its file and number
            warnings.extend(
                ln.strip() for ln in out.splitlines() if "WARNING (not a stop" in ln
            )
    if touches_app(files) and find_test_python(root) is None:
        print(
            "  WARNING: the house-rule tests were NOT RUN (no Python here has the app's packages:\n"
            "  make a venv from backend/requirements.txt, then PRE_PUSH_PYTHON=<venv>/bin/python git push). CI runs them."
        )
    for name, times in lessons.again(files, root)[:3]:
        print(
            f"  AGAIN: {name} was changed by {times} merged changes in 7 days. If this is one more repair of the\n"
            "  same fault, stop: two failed repairs of a kind mean another method (skill prove-better)."
        )
    total = time.monotonic() - started
    if warnings:
        print(
            f"\n  {len(warnings)} style warning(s), not stops (the files are off the verdict path, scripts/verdict_path.py):"
        )
        for line in warnings:
            print(f"    {line}")
    if total > BUDGET_SECONDS:
        print(f"  note: the checks took {total:.0f}s (target {BUDGET_SECONDS}s)")
    if failed:
        print("\npre-push: REFUSED. Fix, then push again:")
        for label, fix in failed:
            print(f"  - {label}: {fix}")
        print(
            "  (a hook bypass, `git push --no-verify`, is for an emergency only and is visible in review)"
        )
        return 1
    print(f"pre-push: ok ({len(files)} changed files, {total:.0f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
