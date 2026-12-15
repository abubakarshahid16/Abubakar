"""Run only the tests the files changed against origin/main can break.

Used before a push and by CI's FAST set (`.github/workflows/tests.yml`, job
`fast-backend`); the FULL set (a push to main, `live-update`) still runs the
whole suite.

    python scripts/test_changed.py              # run the mapped tests
    python scripts/test_changed.py --dry-run    # only print what would run
    python scripts/test_changed.py --base origin/main
    python scripts/test_changed.py --backend-only --workers auto   # CI, after a --dry-run

Changed files = committed since the merge base with --base, plus staged,
unstaged and untracked files. Mapping:

  backend/tests/test_*.py   -> that file
  backend/app/**/*.py, backend/tests/<helper>.py
                            -> every test that imports it, DIRECTLY OR THROUGH the
                               modules that import it (a reverse import graph over
                               backend/app and backend/tests, built with `ast`: the
                               first step counts any import, even one inside a
                               function; the steps after it count the imports a
                               module makes when it is loaded, and any import in a
                               test file); tests/test_<module>*.py;
                               tests that name the file; for backend/app, every test
                               that reads the package source (globs over app/, as
                               tests/test_aim_method_general.py does)
  scripts/**/*.py           -> tests that name it (<name>.py or scripts/<name>)
  frontend/src|tests/*.ts(x) -> `npx vitest related --run <files>` (not with --backend-only)
  frontend/** (other)       -> the frontend job's concern, no backend test
  docs/**, *.md             -> tests that name the file; none is fine (nothing reads it)
  EVERYTHING ELSE runs the WHOLE suite: conftest, pytest.ini, requirements and
  package files, workflows, a non-.py file under backend/app (reference tables are
  read by globs), a module the tests import through tests/conftest.py, a file
  under backend/ outside app/ and tests/, and any changed file that maps to no
  test at all. "Cannot map" never means "nothing to run".
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WHOLE_SUITE = {"backend/tests/conftest.py", "backend/pytest.ini", "backend/requirements.txt",
               "frontend/package.json", "frontend/package-lock.json", "frontend/vite.config.ts",
               "frontend/vitest.config.ts"}
WHOLE = "run the whole suite"  # CI greps for this phrase
#: A test that reads the app package's source as text (a glob or walk over app/).
_SOURCE_PATH = re.compile(r"""["']app["']|["'/]app/""")
_SOURCE_SCAN = re.compile(r"\.r?glob\(|os\.walk\(|\.iterdir\(")


def _git(*args: str) -> list[str]:
    out = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, check=True).stdout
    return [line.strip() for line in out.splitlines() if line.strip()]


def changed_files(base: str) -> list[str]:
    files = set(_git("diff", "--name-only", f"{base}...HEAD"))
    files |= set(_git("diff", "--name-only"))
    files |= set(_git("diff", "--name-only", "--cached"))
    files |= set(_git("ls-files", "--others", "--exclude-standard"))
    return sorted(f.replace("\\", "/") for f in files)


# ---- the reverse import graph ------------------------------------------------

def _module_of(rel: str) -> str | None:
    """'backend/app/aim_review/focused.py' -> 'app.aim_review.focused'."""
    if not (rel.startswith(("backend/app/", "backend/tests/")) and rel.endswith(".py")):
        return None
    parts = list(Path(rel[len("backend/"):]).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _nodes(tree: ast.AST, load_time: bool):
    """Every node, or (load_time) only those that run when the module is imported."""
    if not load_time:
        yield from ast.walk(tree)
        return
    stack = list(ast.iter_child_nodes(tree))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def _imports(name: str, tree: ast.AST, is_package: bool, known: set[str], load_time: bool) -> set[str]:
    package = name if is_package else name.rpartition(".")[0]
    raw: set[str] = set()
    for node in _nodes(tree, load_time):
        if isinstance(node, ast.Import):
            raw |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")
                base = base[: len(base) - (node.level - 1)]
                mod = ".".join(base + ([node.module] if node.module else []))
            else:
                mod = node.module or ""
            raw.add(mod)
            raw |= {f"{mod}.{a.name}" for a in node.names}  # `from app import x`
    found: set[str] = set()
    for mod in raw:
        while mod and mod not in known:
            mod = mod.rpartition(".")[0]
        while mod:  # importing app.a.b loads app.a and app too
            if mod in known:
                found.add(mod)
            mod = mod.rpartition(".")[0]
    found.discard(name)
    return found


class ImportGraph:
    """Who imports whom in backend/app and backend/tests (tests_dir's parent)."""

    def __init__(self, tests_dir: Path, extra: set[str] = frozenset()):
        backend = tests_dir.parent
        files = {
            _module_of("backend/" + p.relative_to(backend).as_posix()): p
            for p in [*(backend / "app").rglob("*.py"), *tests_dir.glob("*.py")]
        }
        known = set(files) | set(extra)
        self.any_import: dict[str, set[str]] = {}
        self.load_import: dict[str, set[str]] = {}
        for name, path in files.items():
            try:
                tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue  # a broken file fails its own tests; nothing to trace
            pkg = path.name == "__init__.py"
            for target in _imports(name, tree, pkg, known, load_time=False):
                self.any_import.setdefault(target, set()).add(name)
            for target in _imports(name, tree, pkg, known, load_time=True):
                self.load_import.setdefault(target, set()).add(name)

    def users(self, module: str) -> set[str]:
        """Modules that import `module` (any import), and, transitively, the
        modules that load those when they are imported."""
        seen: set[str] = set()
        stack = [module, *self.any_import.get(module, ())]
        while stack:
            name = stack.pop()
            if name not in seen:
                seen.add(name)
                stack.extend(self.load_import.get(name, ()))
        # a test file is the last step: an import inside a test function counts
        seen |= {user for name in seen for user in self.any_import.get(name, ())
                 if user.startswith("tests.")}
        seen.discard(module)
        return seen


# ---- mapping changed files to tests -----------------------------------------

def plan(paths: list[str], tests_dir: Path) -> tuple[set[str], list[str], list[str]]:
    """(test files relative to backend/, reasons to run the WHOLE suite, notes)."""
    tests = sorted(tests_dir.glob("test_*.py"))
    texts = {t: t.read_text(encoding="utf-8", errors="replace") for t in tests}
    scanners = {t for t, s in texts.items() if _SOURCE_PATH.search(s) and _SOURCE_SCAN.search(s)}
    modules = {m for p in paths if (m := _module_of(p))}
    graph = ImportGraph(tests_dir, modules)
    selected: set[Path] = set()
    whole: list[str] = []
    notes: list[str] = []

    def naming(p: str) -> set[Path]:
        rel = p[len("backend/"):] if p.startswith("backend/") else p
        name = Path(p).name
        return {t for t, s in texts.items() if name in s or rel in s}

    for p in paths:
        hit: set[Path] = set()
        module = _module_of(p)
        if p in WHOLE_SUITE:
            whole.append(f"{p} can affect any test")
            continue
        if p.startswith(".github/workflows/"):
            whole.append(f"{p} is a workflow")
            continue
        if p.startswith("frontend/"):
            continue  # vitest (below) and the frontend job
        if p.startswith("backend/tests/") and Path(p).name.startswith("test_") and p.endswith(".py"):
            if (tests_dir / Path(p).name).exists():
                hit.add(tests_dir / Path(p).name)
            else:
                continue  # a deleted test runs nothing
        elif module:
            users = graph.users(module)
            if "tests.conftest" in users:
                whole.append(f"{p} is imported by tests/conftest.py")
                continue
            hit |= {tests_dir / f"{u.split('.')[1]}.py" for u in users
                    if u.startswith("tests.test_")}
            mod = Path(p).stem
            hit |= {t for t in tests if t.name.startswith(f"test_{mod}")}
            hit |= naming(p)
            if p.startswith("backend/app/"):
                hit |= scanners
        elif p.startswith("backend/app/"):
            whole.append(f"{p} is not Python but sits in the app package (read by globs)")
            continue
        elif p.startswith("scripts/") and p.endswith(".py"):
            name = Path(p).stem
            hit |= {t for t, s in texts.items() if f"{name}.py" in s or f"scripts/{name}" in s}
        elif p.startswith("docs/") or p.endswith(".md"):
            hit |= naming(p)
            if not hit:
                notes.append(f"documentation, no test reads it: {p}")
                continue
        elif p.startswith("backend/") and not p.startswith("backend/tests/"):
            whole.append(f"{p} is backend configuration")
            continue
        else:
            hit |= naming(p)
        if hit:
            selected |= {t for t in hit if t.exists()}
        else:
            whole.append(f"no test mapped: {p}")
    return {f"tests/{t.name}" for t in selected}, whole, notes


def backend_tests_for(paths: list[str], tests_dir: Path) -> tuple[set[str], set[str]]:
    """(test files relative to backend/, changed paths that mapped to nothing)."""
    selected, whole, _ = plan(paths, tests_dir)
    unmapped = {w[len("no test mapped: "):] for w in whole if w.startswith("no test mapped: ")}
    return selected, unmapped


FRONTEND = re.compile(r"frontend/(src|tests)/.*\.(ts|tsx)$")


def frontend_files(paths: list[str]) -> list[str]:
    return [p[len("frontend/"):] for p in paths if FRONTEND.match(p)]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--backend-only", action="store_true",
                    help="no `vitest related` (CI's fast frontend job runs it)")
    ap.add_argument("--workers", default="",
                    help="pytest-xdist workers for the backend run, e.g. auto (default: one process)")
    args = ap.parse_args(argv)

    paths = changed_files(args.base)
    backend, whole, notes = plan(paths, REPO / "backend" / "tests")
    frontend = [] if args.backend_only else frontend_files(paths)

    print(f"{len(paths)} changed file(s) against {args.base}")
    for reason in whole:
        print(f"  can affect tests this cannot trace - {WHOLE}: {reason}")
    for note in notes:
        print(f"  {note}")
    if whole:
        print("backend: only the mapped tests run here; CI runs the whole suite")
    print(f"backend: {len(backend)} test file(s)" + ("" if backend else " - nothing to run"))
    for t in sorted(backend):
        print(f"  {t}")
    if not args.backend_only:
        print(f"frontend: {len(frontend)} file(s) for `vitest related`" + ("" if frontend else " - nothing to run"))
    if args.dry_run:
        return 0

    workers = ["-n", args.workers] if args.workers else []

    def run_all() -> int:
        rc = 0
        if backend:
            rc |= subprocess.run([sys.executable, "-m", "pytest", "-q", *workers, *sorted(backend)],
                                 cwd=REPO / "backend").returncode
        if frontend:
            npx = "npx.cmd" if sys.platform == "win32" else "npx"
            rc |= subprocess.run([npx, "vitest", "related", "--run", *frontend],
                                 cwd=REPO / "frontend").returncode
        return rc

    # One heavy job at a time on this machine (#680).
    sys.path.insert(0, str(REPO / "backend"))
    from app import heavy_lock

    return heavy_lock.run_locked("tests", run_all)


if __name__ == "__main__":
    sys.exit(main())
