"""The fast lane of the installer: only an update that changes nothing but page files may take it."""

import io
import os
import pathlib
import subprocess
import sys

import pages_lane as lane
import pytest


@pytest.fixture()
def repo(tmp_path):
    def git(*args):
        env = {
            **os.environ,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
        }
        who = (
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "-c",
            "commit.gpgsign=false",
        )
        return subprocess.run(
            ["git", "-C", str(tmp_path), *who, *args],
            check=True,
            capture_output=True,
            text=True,
            env=env,
        ).stdout.strip()

    def commit(change=None):
        for path, text in (change or {}).items():
            file = tmp_path / path
            if text is None:
                file.unlink()
            else:
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(text)
        git("add", "-A")
        git("commit", "-q", "--allow-empty", "-m", "x")
        return git("rev-parse", "HEAD")

    git("init", "-q", "-b", "main")
    first = commit(
        {
            "frontend/index.html": "a",
            "frontend/src/App.tsx": "a",
            "frontend/src/old.css": "a",
            "backend/app/main.py": "a",
            "frontend/package.json": "{}",
        }
    )
    return tmp_path, git, commit, first


def _why(repo, change):
    path, _git, commit, first = repo
    return lane.reasons_for_the_full_way(str(path), first, commit(change))


def test_changed_added_and_removed_page_files_are_pages_only(repo):
    change = {
        "frontend/index.html": "b",
        "frontend/src/App.tsx": "b",
        "frontend/src/views/New.test.tsx": "n",
        "frontend/public/x.svg": "n",
        "frontend/src/old.css": None,
    }
    assert _why(repo, change) == []


@pytest.mark.parametrize("path", [
    "backend/app/main.py", "backend/app/new.py", "frontend/package.json", "frontend/package-lock.json", "frontend/vite.config.ts", "frontend/tsconfig.app.json",
    "frontend/.env", "frontend/src/.env", "frontend/kit.html", "frontend/scripts/x.mjs", "frontend/node_modules/x/a.ts", "contracts/visual_spec_v1.json", "CLAUDE.md",
    "scripts/pages_lane.py", ".claude/settings.json", "frontend/src/hooks/useFreshPages.ts", "frontend/src/api/generated/words.ts", "frontend/src/a.generated.ts",
    "frontend/src/package.json", "frontend/src/tsconfig.json", "frontend/src/run.sh", "frontend/src/x.py", "Frontend/src/App.tsx", "x/frontend/src/App.tsx",
])  # fmt: skip
def test_one_other_file_beside_a_page_means_the_full_way(repo, path):
    if path == "Frontend/src/App.tsx" and (repo[0] / "FRONTEND").exists():
        pytest.skip("this disk does not tell the two spellings apart")
    why = _why(repo, {"frontend/src/App.tsx": "b", path: "new"})
    assert len(why) == 1
    assert path in why[0]


def test_a_file_moved_out_of_the_server_into_the_pages_is_seen_on_both_sides(repo):
    assert _why(repo, {"backend/app/main.py": None, "frontend/src/main.ts": "a"}) == [
        "not a page file: 'backend/app/main.py'"
    ]


def test_a_link_and_a_program_are_not_plain_files(repo):
    path, _git, commit, first = repo
    (path / "frontend/src/link.ts").symlink_to("../../backend/app/main.py")
    (path / "frontend/src/App.tsx").chmod(0o755)
    assert len(lane.reasons_for_the_full_way(str(path), first, commit())) == 2


def test_a_name_with_a_line_break_hides_nothing(repo):
    assert _why(repo, {"backend/app/a\nfrontend/src/b.ts": "x"})


def test_commits_that_do_not_stand_on_each_other_or_are_no_full_hashes(repo):
    path, git, commit, first = repo
    second = commit({"frontend/src/App.tsx": "b"})
    assert lane.reasons_for_the_full_way(str(path), first, first)
    assert lane.reasons_for_the_full_way(str(path), second, first)
    assert lane.reasons_for_the_full_way(str(path), first, "main")
    assert lane.reasons_for_the_full_way(str(path), first[:12], second)
    assert lane.reasons_for_the_full_way(str(path), "f" * 40, second)
    git("checkout", "-q", first)
    commit({"frontend/src/App.tsx": "c"})
    assert lane.reasons_for_the_full_way(str(path), git("rev-parse", "HEAD"), second)


def test_a_merge_is_judged_by_everything_it_brings(repo):
    """The server file came in on the other side of the merge, not in the last commit."""
    path, git, commit, first = repo
    git("checkout", "-q", "-b", "side")
    commit({"backend/app/main.py": "b"})
    git("checkout", "-q", "main")
    commit({"frontend/src/App.tsx": "b"})
    git("merge", "-q", "--no-edit", "side")
    assert lane.reasons_for_the_full_way(
        str(path), first, git("rev-parse", "HEAD")
    ) == ["not a page file: 'backend/app/main.py'"]


def test_the_exit_code_and_that_nothing_from_outside_turns_it(repo):
    path, _git, commit, first = repo
    pages = commit({"frontend/src/App.tsx": "b"})
    server = commit({"backend/app/main.py": "b"})
    script = str(pathlib.Path(lane.__file__))
    env = {**os.environ, "FORCE": "1", "PAGES_ONLY": "1", "H_PAGES_ONLY": "1"}

    def run(*args):
        return subprocess.run(
            [sys.executable, script, *args],
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )

    assert (
        run("decide", str(path), first, pages).returncode,
        run("decide", str(path), first, server).returncode,
    ) == (0, 10)
    assert run("decide", str(path / "nowhere"), first, pages).returncode in {1, 10}
    assert run("decide", str(path), first, server, "--force").returncode == 1
    assert run().returncode == 1


def _good(folder, first, pages):
    (folder / lane.GOOD).write_text(
        lane.json.dumps({"commit": pages, "stood_on": first, "served": {}})
    )
    return folder / "record.jsonl"


@pytest.fixture()
def live(repo, monkeypatch, tmp_path_factory):
    """A live folder with a change by hand beside the pages, as the real one has, and a page server that says what it is told to."""
    path, git, commit, first = repo
    pages = commit(
        {
            "frontend/src/App.tsx": "b",
            "frontend/src/new.ts": "n",
            "frontend/src/old.css": None,
        }
    )
    server = commit({"backend/app/main.py": "b"})
    git("reset", "-q", "--hard", first)
    (path / "backend/app/main.py").write_text("by hand")
    seen, wrong = [], []
    monkeypatch.setattr(
        lane,
        "look",
        lambda _url, commit, addresses, *_a, **_k: (
            seen.append((commit, addresses)) or list(wrong)
        ),
    )
    return (
        path,
        git,
        first,
        pages,
        server,
        _good(tmp_path_factory.mktemp("r"), first, pages),
        seen,
        wrong,
    )


def _states(record):
    return [lane.json.loads(x)["state"] for x in record.read_text().splitlines()]


def test_the_swap_moves_the_pages_and_the_way_back_returns_them(live):
    path, git, first, pages, _server, record, seen, _wrong = live
    lane.swap(str(path), pages, str(record), str(record.parent))
    assert git("rev-parse", "HEAD") == pages
    assert (path / "frontend/src/App.tsx").read_text() == "b"
    assert not (path / "frontend/src/old.css").exists()
    assert seen == [(pages, ["/src/App.tsx", "/src/new.ts"])]
    assert lane.back(str(path), str(record)) == first
    assert git("rev-parse", "HEAD") == first
    assert (
        (path / "frontend/src/App.tsx").read_text(),
        (path / "frontend/src/new.ts").exists(),
        (path / "frontend/src/old.css").exists(),
    ) == ("a", False, True)
    assert (
        path / "backend/app/main.py"
    ).read_text() == "by hand"  # what stands beside the pages is not touched
    assert _states(record) == ["started", "live", "back"]
    with pytest.raises(lane.Stop):
        lane.back(str(path), str(record))


def test_pages_that_do_not_answer_are_undone_at_once(live):
    path, git, first, pages, _server, record, _seen, wrong = live
    wrong.append("empty")
    with pytest.raises(lane.Stop, match="are back"):
        lane.swap(str(path), pages, str(record), str(record.parent))
    assert (
        git("rev-parse", "HEAD"),
        (path / "frontend/src/App.tsx").read_text(),
        _states(record),
    ) == (first, "a", ["started", "undone"])


def test_the_swap_itself_refuses_a_server_change(live):
    path, git, first, _pages, server, record, _seen, _wrong = live
    with pytest.raises(lane.Stop, match="FULL WAY"):
        lane.swap(str(path), server, str(record), str(record.parent))
    assert git("rev-parse", "HEAD") == first
    assert not record.exists()


def test_a_page_changed_by_hand_in_live_is_never_overwritten(live):
    path, git, first, pages, _server, record, _seen, _wrong = live
    (path / "frontend/src/mine.ts").write_text("m")
    with pytest.raises(lane.Stop, match="by hand"):
        lane.swap(str(path), pages, str(record), str(record.parent))
    assert git("rev-parse", "HEAD") == first


def test_no_way_back_once_another_update_stands_on_it(live):
    path, git, _first, pages, server, record, _seen, _wrong = live
    lane.swap(str(path), pages, str(record), str(record.parent))
    git("reset", "-q", "--hard", server)
    with pytest.raises(lane.Stop):
        lane.back(str(path), str(record))
    assert git("rev-parse", "HEAD") == server


def test_no_swap_without_good_checks_of_this_very_pair(live):
    path, git, first, pages, server, record, _seen, _wrong = live
    _good(record.parent, first, server)
    with pytest.raises(lane.Stop, match="another pair"):
        lane.swap(str(path), pages, str(record), str(record.parent))
    (record.parent / lane.GOOD).unlink()
    assert lane.main(["swap", str(path), pages, str(record), str(record.parent)]) == 1
    assert git("rev-parse", "HEAD") == first
    assert not record.exists()


def test_an_older_copy_from_the_page_servers_memory_is_noticed(monkeypatch):
    body = {
        "/": "x",
        "/src/main.tsx": "x",
        "/src/A.tsx": 'from "/two/src/b.ts?t=99" old\n//# sourceMappingURL=data:1',
    }
    monkeypatch.setattr(lane, "_read", lambda url: body[url.removeprefix("u")])
    monkeypatch.setattr(
        lane.urllib.request, "urlopen", lambda _url, timeout: io.BytesIO(b"a" * 12)
    )
    monkeypatch.setattr(lane.time, "sleep", lambda _s: None)
    wanted = {
        "/src/A.tsx": lane._same_words(
            'from "/one/src/b.ts" new\n//# sourceMappingURL=data:2', "/one"
        )
    }
    assert lane.look("u", "a" * 40, ["/src/A.tsx"], "/two", wanted=wanted) == [
        "/src/A.tsx: not the words that were checked"
    ]
    body["/src/A.tsx"] = body["/src/A.tsx"].replace("old", "new")
    assert lane.look("u", "a" * 40, ["/src/A.tsx"], "/two", wanted=wanted) == []
