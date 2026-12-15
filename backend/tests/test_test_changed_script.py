"""scripts/test_changed.py maps changed files to the tests worth running locally.

Checked on an invented tests/ tree: a changed test runs itself, a changed app
module runs the tests that import it, a changed script runs the tests that name
it, frontend files go to `vitest related`, and a file that maps to nothing is
reported rather than silently dropped.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "test_changed.py"


@pytest.fixture(scope="module")
def tc():
    spec = importlib.util.spec_from_file_location("test_changed", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    t = tmp_path / "tests"
    t.mkdir()
    (t / "test_alpha.py").write_text("from app import alpha\n", encoding="utf-8")
    (t / "test_uses_beta.py").write_text("import app.beta as b\n", encoding="utf-8")
    (t / "test_gamma_rules.py").write_text("x = 1\n", encoding="utf-8")
    (t / "test_report_script.py").write_text(
        'SCRIPT = "scripts/make_report.py"\n', encoding="utf-8"
    )
    (t / "test_unrelated.py").write_text("y = 2\n", encoding="utf-8")
    return t


def test_a_changed_test_file_runs_itself(tc, tree):
    sel, _ = tc.backend_tests_for(["backend/tests/test_unrelated.py"], tree)
    assert sel == {"tests/test_unrelated.py"}


def test_a_changed_app_module_runs_the_tests_that_import_it(tc, tree):
    sel, _ = tc.backend_tests_for(["backend/app/alpha.py", "backend/app/beta.py"], tree)
    assert sel == {"tests/test_alpha.py", "tests/test_uses_beta.py"}


def test_a_changed_app_module_runs_tests_named_after_it(tc, tree):
    sel, _ = tc.backend_tests_for(["backend/app/gamma.py"], tree)
    assert sel == {"tests/test_gamma_rules.py"}


def test_a_changed_script_runs_the_tests_that_name_it(tc, tree):
    sel, _ = tc.backend_tests_for(["scripts/make_report.py"], tree)
    assert sel == {"tests/test_report_script.py"}


def test_a_file_mapping_to_no_test_is_reported_and_runs_the_whole_suite(tc, tree):
    sel, unmapped = tc.backend_tests_for(["backend/app/delta.py"], tree)
    assert sel == set()
    assert unmapped == {"backend/app/delta.py"}
    _, whole, _ = tc.plan(["backend/app/delta.py"], tree)
    assert whole == ["no test mapped: backend/app/delta.py"]


@pytest.fixture
def backend(tmp_path: Path) -> Path:
    """An invented backend: app.leaf <- app.middle <- app.top <- tests/test_top.py,
    app.lazy imported only inside a function of app.middle, app.boot loaded by conftest."""
    app = tmp_path / "app"
    (app / "pkg").mkdir(parents=True)
    (app / "__init__.py").write_text("")
    (app / "leaf.py").write_text("X = 1\n")
    (app / "middle.py").write_text(
        "from app import leaf\n\ndef f():\n    from app import lazy\n"
    )
    (app / "top.py").write_text("from .middle import f\n")
    (app / "lazy.py").write_text("from app import deep\n")
    (app / "deep.py").write_text("Y = 2\n")
    (app / "boot.py").write_text("Z = 3\n")
    (app / "pkg" / "__init__.py").write_text("")
    (app / "pkg" / "inner.py").write_text("from ..leaf import X\n")
    (app / "kinds.json").write_text("{}\n")
    # a lazy import at a LATER step: rules <-load- books <-lazy- ingest <- test_ingest
    (app / "rules.py").write_text("R = 1\n")
    (app / "books.py").write_text("from app import rules\n")
    (app / "ingest.py").write_text("def run():\n    from app import books\n")
    # dynamic imports: a fixed name, and a computed one
    (app / "fixed_loader.py").write_text(
        'import importlib\nM = importlib.import_module("app.target")\n'
    )
    (app / "target.py").write_text("T = 1\n")
    (app / "any_loader.py").write_text(
        'import importlib\ndef get(h):\n    return importlib.import_module(f"app.{h}")\n'
    )
    (app / "lonely.py").write_text("L = 1\n")
    t = tmp_path / "tests"
    t.mkdir()
    (t / "conftest.py").write_text(
        "import pytest\n\n@pytest.fixture\ndef b():\n    from app import boot\n"
    )
    (t / "test_top.py").write_text("from app import top\n")
    (t / "test_lazy_user.py").write_text(
        "def test_x():\n    from app.middle import f\n"
    )
    (t / "test_inner.py").write_text("from app.pkg.inner import X\n")
    (t / "test_scans_source.py").write_text(
        'from pathlib import Path\nAPP = Path(__file__).parents[1] / "app"\nTEXT = [p.read_text() for p in APP.glob("*.py")]\n'
    )
    (t / "test_other.py").write_text("y = 2\n")
    (t / "test_ingest.py").write_text("from app import ingest\n")
    (t / "test_fixed_loader.py").write_text("from app import fixed_loader\n")
    (t / "test_any_loader.py").write_text("from app import any_loader\n")
    return t


def _plan(tc, backend, *paths):
    return tc.plan(list(paths), backend)


def test_a_two_hop_import_selects_the_test(tc, backend):
    # test_top imports app.top, which imports app.middle, which imports app.leaf
    sel, whole, _ = _plan(tc, backend, "backend/app/leaf.py")
    assert whole == []
    assert {
        "tests/test_top.py",
        "tests/test_lazy_user.py",
        "tests/test_inner.py",
    } <= sel
    assert "tests/test_other.py" not in sel


def test_an_import_inside_a_function_counts_for_the_first_step(tc, backend):
    # app.middle imports app.lazy only when f() runs: its users' tests still run
    sel, _, _ = _plan(tc, backend, "backend/app/lazy.py")
    assert {"tests/test_top.py", "tests/test_lazy_user.py"} <= sel


def test_a_lazy_import_counts_at_every_step_not_only_the_first(tc, backend):
    sel, _, _ = _plan(tc, backend, "backend/app/rules.py")
    assert "tests/test_ingest.py" in sel


def test_a_dynamic_import_is_an_edge(tc, backend):
    # a fixed name reaches only that module's loader
    sel, _, _ = _plan(tc, backend, "backend/app/target.py")
    assert "tests/test_fixed_loader.py" in sel
    # a computed name (f"app.{h}") could load any app module: its tests run for each
    sel, _, _ = _plan(tc, backend, "backend/app/lonely.py")
    assert "tests/test_any_loader.py" in sel and "tests/test_fixed_loader.py" not in sel


def test_a_rename_lists_the_old_and_the_new_path(tc, tmp_path, monkeypatch):
    import subprocess

    def git(*a):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *a],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    git("init", "-q", "-b", "main")
    (tmp_path / "old_name.py").write_text("x = 1\n" * 20)
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    git("branch", "base")
    git("mv", "old_name.py", "new_name.py")
    git("commit", "-q", "-m", "rename")
    monkeypatch.setattr(tc, "REPO", tmp_path)
    assert {"old_name.py", "new_name.py"} <= set(tc.changed_files("base"))


def test_a_test_reading_the_package_source_runs_for_any_app_change(tc, backend):
    sel, _, _ = _plan(tc, backend, "backend/app/deep.py")
    assert "tests/test_scans_source.py" in sel
    sel, _, _ = _plan(tc, backend, "scripts/make_report.py")
    assert "tests/test_scans_source.py" not in sel


def test_a_module_the_conftest_loads_runs_the_whole_suite(tc, backend):
    _, whole, _ = _plan(tc, backend, "backend/app/boot.py")
    assert whole and "conftest" in whole[0]


@pytest.mark.parametrize(
    "path",
    [
        "backend/app/kinds.json",  # a planted reference file: read by globs
        "backend/app/reference/new_table.json",
        ".github/workflows/tests.yml",
        "backend/pytest.ini",
        "backend/requirements.txt",
        "backend/tests/conftest.py",
        "backend/run.py",  # backend configuration outside app/ and tests/
        "contracts/types.ts",  # unknown, named by no test
        "scripts/never_named.py",  # a script no test names
    ],
)
def test_a_file_that_cannot_be_mapped_runs_the_whole_suite(tc, backend, path):
    _, whole, _ = _plan(tc, backend, path)
    assert whole, path


def test_documentation_nobody_reads_runs_nothing_and_frontend_is_left_to_its_job(
    tc, backend
):
    sel, whole, notes = _plan(tc, backend, "docs/notes.md", "frontend/src/App.css")
    assert (sel, whole) == (set(), [])
    assert notes == ["documentation, no test reads it: docs/notes.md"]


def test_the_whole_suite_phrase_ci_greps_for_is_printed(
    tc, backend, monkeypatch, capsys
):
    repo = backend.parent.parent / "repo"
    (repo / "backend").mkdir(parents=True)
    (repo / "backend" / "tests").symlink_to(backend)
    (repo / "backend" / "app").symlink_to(backend.parent / "app")
    monkeypatch.setattr(tc, "REPO", repo)
    monkeypatch.setattr(tc, "changed_files", lambda base: ["backend/app/kinds.json"])
    assert tc.main(["--dry-run", "--backend-only"]) == 0
    assert "run the whole suite" in capsys.readouterr().out
    monkeypatch.setattr(tc, "changed_files", lambda base: ["backend/app/leaf.py"])
    assert tc.main(["--dry-run", "--backend-only"]) == 0
    out = capsys.readouterr().out
    assert "run the whole suite" not in out and "tests/test_top.py" in out


def test_a_local_run_that_needs_the_whole_suite_says_so_and_fails(
    tc, backend, monkeypatch, capsys
):
    repo = backend.parent.parent / "repo2"
    (repo / "backend").mkdir(parents=True)
    (repo / "backend" / "tests").symlink_to(backend)
    (repo / "backend" / "app").symlink_to(backend.parent / "app")
    monkeypatch.setattr(tc, "REPO", repo)
    monkeypatch.setattr(tc, "changed_files", lambda base: ["backend/app/kinds.json"])
    monkeypatch.setenv("HEAVY_JOB_LOCK", "off")
    assert tc.main([]) == 3  # nothing mapped ran, and it never says "done"
    assert "NOT DONE: run the whole suite" in capsys.readouterr().out


def test_frontend_sources_go_to_vitest_related(tc):
    got = tc.frontend_files(
        ["frontend/src/views/ChatView.tsx", "frontend/package.json", "docs/x.md"]
    )
    assert got == ["src/views/ChatView.tsx"]


def test_files_that_can_affect_any_test_are_flagged(tc):
    assert {
        "backend/tests/conftest.py",
        "backend/pytest.ini",
        "backend/requirements.txt",
    } <= tc.WHOLE_SUITE
