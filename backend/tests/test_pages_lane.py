"""The fast lane of the installer: only an update that changes nothing but page files may take it."""

import io
import os
import pathlib
import signal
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
            "frontend/vite.config.ts": "v",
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


SERVED = {"/": "good", "/src/App.tsx": "good", "/src/new.ts": "good"}


def _good(folder, first, pages):
    (folder / lane.GOOD).write_text(
        lane.json.dumps({"commit": pages, "stood_on": first, "served": SERVED})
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
    # A page server that starts anew when the time of its settings file changes, and nobody at work.
    monkeypatch.setattr(
        lane,
        "_token",
        lambda _url: str((path / "frontend/vite.config.ts").stat().st_mtime_ns),
    )
    monkeypatch.setattr(lane, "_busy", lambda _url: False)
    monkeypatch.setattr(lane.time, "sleep", lambda _s: None)
    monkeypatch.setattr(
        lane,
        "look",
        lambda _url, commit, addresses, *_a, **k: (
            seen.append((commit, addresses, k.get("wanted"))) or list(wrong)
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
    assert seen == [(pages, ["/src/App.tsx", "/src/new.ts"], SERVED)]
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
    with pytest.raises(lane.Stop, match="before are in place"):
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
        "/src/App.tsx": "x",
        "/src/A.tsx": 'from "/two/src/b.ts?t=99" old\n//# sourceMappingURL=data:1',
    }
    monkeypatch.setattr(lane, "_read", lambda url: body[url.removeprefix("u")])
    monkeypatch.setattr(
        lane.urllib.request, "urlopen", lambda _url, timeout: io.BytesIO(b"a" * 12)
    )
    monkeypatch.setattr(lane.time, "sleep", lambda _s: None)
    wanted = {
        "/": lane._same_words("x", ""),
        "/src/A.tsx": lane._same_words(
            'from "/one/src/b.ts" new\n//# sourceMappingURL=data:2', "/one"
        ),
    }
    assert lane.look("u", "a" * 40, ["/src/A.tsx"], "/two", wanted=wanted) == [
        "/src/A.tsx: not the words that were checked"
    ]
    body["/src/A.tsx"] = body["/src/A.tsx"].replace("old", "new")
    assert lane.look("u", "a" * 40, ["/src/A.tsx"], "/two", wanted=wanted) == []


@pytest.mark.parametrize("where", ["look", "record"])
def test_any_error_after_the_move_brings_the_old_pages_back(live, monkeypatch, where):
    path, git, first, pages, _server, record, _seen, _wrong = live
    write = lane._write

    def breaks(*_a, **_k):
        raise lane.http.client.IncompleteRead(b"")

    def full_disk(record, **line):
        if line["state"] != "started":
            raise OSError("no space")
        write(record, **line)

    monkeypatch.setattr(
        lane, *(("look", breaks) if where == "look" else ("_write", full_disk))
    )
    with pytest.raises(lane.Stop, match="before are in place"):
        lane.swap(str(path), pages, str(record), str(record.parent))
    assert (git("rev-parse", "HEAD"), (path / "frontend/src/App.tsx").read_text()) == (
        first,
        "a",
    )
    assert _states(record) == (
        ["started", "undone"] if where == "look" else ["started"]
    )


@pytest.mark.parametrize(
    ("name", "state"), [("other.ts", "undone"), ("App.tsx", "undo failed")]
)
def test_a_file_put_there_meanwhile_never_gets_lost_and_the_message_is_true(
    live, monkeypatch, name, state
):
    path, git, first, pages, _server, record, _seen, _wrong = live

    def meanwhile(*_a, **_k):
        (path / "frontend/src" / name).write_text("mine")
        return ["empty"]

    monkeypatch.setattr(lane, "look", meanwhile)
    with pytest.raises(
        lane.Stop, match="before are in place" if state == "undone" else "NEW OR MIXED"
    ):
        lane.swap(str(path), pages, str(record), str(record.parent))
    assert git("rev-parse", "HEAD") == (first if state == "undone" else pages)
    assert (path / "frontend/src" / name).read_text() == "mine"
    assert _states(record) == ["started", state]
    assert (
        signal.getsignal(signal.SIGTERM) is not signal.SIG_IGN
    )  # programs started later must be stoppable


def test_a_stop_from_outside_in_the_middle_leaves_the_old_pages(live):
    path, git, first, pages, _server, record, _seen, _wrong = live
    code = (
        "import os, signal, sys, pages_lane as l\n"
        "l._busy = lambda u: False\n"
        "l._token = lambda u: str(l.os.stat(sys.argv[2] + '/frontend/vite.config.ts').st_mtime_ns)\n"
        "l.look = lambda *a, **k: os.kill(os.getpid(), signal.SIGTERM) or []\n"
        "sys.exit(l.main(sys.argv[1:]))"
    )
    env = {**os.environ, "PYTHONPATH": str(pathlib.Path(lane.__file__).parent)}
    args = ["swap", str(path), pages, str(record), str(record.parent)]
    ran = subprocess.run(
        [sys.executable, "-c", code, *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert (ran.returncode, git("rev-parse", "HEAD"), _states(record)) == (
        1,
        first,
        ["started", "undone"],
    )
    assert "before are in place" in ran.stdout


def test_the_way_back_after_a_cut_off_and_its_own_guards(live):
    path, git, first, pages, server, record, _seen, _wrong = live
    git("reset", "-q", "--keep", pages)
    lane._write(str(record), state="undone", old=first, new=pages)
    with pytest.raises(lane.Stop, match="can be undone"):
        lane.back(str(path), str(record))
    lane._write(str(record), state="started", old=first, new=pages)
    assert lane.back(str(path), str(record)) == first
    (path / "backend/app/main.py").write_text("a")
    git("reset", "-q", "--hard", server)
    lane._write(str(record), state="live", old=first, new=server)
    with pytest.raises(lane.Stop, match="more than pages"):
        lane.back(str(path), str(record))
    assert git("rev-parse", "HEAD") == server


def test_a_move_starts_only_where_it_was_asked_to_and_not_over_settings_changed_by_hand(
    live,
):
    path, git, first, pages, server, _record, _seen, _wrong = live
    with pytest.raises(lane.Stop, match="moved meanwhile"):
        lane._untouched(str(path), pages)
    with pytest.raises(lane.Stop, match="moved meanwhile"):
        lane._move(str(path), pages, server)
    (path / "frontend/package.json").write_text("by hand")
    with pytest.raises(lane.Stop, match="by hand"):
        lane._untouched(str(path), first)
    assert git("rev-parse", "HEAD") == first


def test_the_start_page_is_never_removed(repo):
    assert _why(repo, {"frontend/index.html": None}) == ["the start page is removed"]


def test_what_is_compared_after_the_swap(repo):
    path, _git, commit, first = repo
    new = commit(
        {
            "frontend/src/a b.json": "{}",
            "frontend/public/x.svg": "x",
            "frontend/src/A.test.tsx": "t",
            "frontend/src/p.png": "p",
            "frontend/index.html": "b",
        }
    )
    assert lane._served(str(path), first, new) == ["/x.svg", "/src/a%20b.json"]


def _server(monkeypatch, body, version="a" * 12):
    def read(url):
        if isinstance(body[url.removeprefix("u")], Exception):
            raise body[url.removeprefix("u")]
        return body[url.removeprefix("u")]

    monkeypatch.setattr(lane, "_read", read)
    monkeypatch.setattr(
        lane.urllib.request,
        "urlopen",
        lambda _url, timeout: io.BytesIO(version.encode()),
    )
    monkeypatch.setattr(lane.time, "sleep", lambda _s: None)


def test_a_look_finds_another_version_an_empty_page_a_cut_answer_and_an_old_start_page(
    monkeypatch,
):
    page = {"/": "x", "/src/main.tsx": "x", "/src/App.tsx": "x"}
    _server(monkeypatch, page, "b" * 12)
    assert "not aaaa" in lane.look("u", "a" * 40, [])[0]
    _server(monkeypatch, page, "")
    assert "nothing" in lane.look("u", "a" * 40, [])[0]
    _server(monkeypatch, {**page, "/": ""})
    assert lane.look("u", "a" * 40, []) == ["/: empty"]
    _server(monkeypatch, {**page, "/": lane.http.client.IncompleteRead(b"")})
    assert len(lane.look("u", "a" * 40, [])) == 1
    _server(monkeypatch, page)
    assert lane.look("u", "a" * 40, [], wanted={"/": lane._same_words("new", "")}) == [
        "/: not the words that were checked"
    ]


@pytest.mark.parametrize("fails", ["", "tsc", "vitest", "look"])
def test_only_good_checks_of_every_kind_allow_a_swap(live, tmp_path_factory, fails):
    path, _git, first, pages, _server, _record, _seen, wrong = live
    tools = path / "frontend/node_modules/.bin"
    tools.mkdir(parents=True)
    for cache in lane.CACHES:
        (tools.parent / cache).mkdir()
    (tools.parent / "react").mkdir()
    for tool in ("tsc", "vitest", "vite"):
        (tools / tool).write_text(
            f"#!/bin/sh\n{'exec sleep 30' if tool == 'vite' else f'exit {int(tool == fails)}'}\n"
        )
        (tools / tool).chmod(0o755)
    if fails == "look":
        wrong.append("empty")
    folder = tmp_path_factory.mktemp("w") / "beside"
    if fails:
        with pytest.raises(lane.Stop, match="beside live"):
            lane.beside(str(path), pages, str(folder))
    else:
        lane.beside(str(path), pages, str(folder))
        assert lane.json.loads((folder / lane.GOOD).read_text())["stood_on"] == first
    assert (folder / lane.GOOD).exists() is not bool(fails)
    assert {x.name for x in (folder / "frontend/node_modules").iterdir()} == {
        ".bin",
        "react",
    }


def test_parts_exchanged_in_a_running_page_server_are_not_accepted(monkeypatch):
    page = {
        "/": "x",
        "/src/main.tsx": "x",
        "/src/App.tsx": 'from "/src/api/core.ts?t=1798340000000"',
    }
    _server(monkeypatch, page)
    assert lane.look("u", "a" * 40, [], wanted={}) == [
        "/src/App.tsx: the page server has not started anew"
    ]
    _server(monkeypatch, {**page, "/src/App.tsx": 'from "/src/api/core.ts"'})
    assert lane.look("u", "a" * 40, [], wanted={}) == []


def test_the_page_server_is_asked_to_start_anew_after_every_move(live):
    path, git, _first, pages, _server_change, record, _seen, wrong = live
    settings = path / "frontend/vite.config.ts"
    for step in ("swap", "back", "undone"):
        os.utime(settings, (1, 1))
        if step == "undone":
            wrong.append("empty")
            with pytest.raises(lane.Stop):
                lane.swap(str(path), pages, str(record), str(record.parent))
        elif step == "swap":
            lane.swap(str(path), pages, str(record), str(record.parent))
        else:
            lane.back(str(path), str(record))
        assert settings.stat().st_mtime > 1, step
    assert git("status", "--porcelain", "frontend") == ""


def test_a_changed_file_nobody_looked_at_stops_the_swap(live):
    path, git, first, pages, _server_change, record, _seen, _wrong = live
    (record.parent / lane.GOOD).write_text(
        lane.json.dumps({"commit": pages, "stood_on": first, "served": {"/": "good"}})
    )
    with pytest.raises(lane.Stop, match="not looked at"):
        lane.swap(str(path), pages, str(record), str(record.parent))
    assert git("rev-parse", "HEAD") == first


def test_only_what_is_not_in_the_commit_is_left_out_of_the_comparison():
    one = 'import.meta.env = {"DEV": true, "VITE_X": "1"};const a = "/one/src/a.ts";\nimport "/node_modules/.vite/deps/react.js?v=16268e13";\n//# sourceMappingURL=a'
    two = 'import.meta.env = {"DEV": true, "VITE_X": "2"};const a = "/two/src/a.ts";\nimport "/node_modules/.vite/deps/react.js?v=a60d3bb7";\n//# sourceMappingURL=b'
    assert lane._same_words(one, "/one") == lane._same_words(two, "/two")
    assert lane._same_words(one, "/one") != lane._same_words(
        two.replace("const a", "const b"), "/two"
    )


def test_a_move_cut_off_halfway_leaves_no_mixed_pages(live, monkeypatch):
    """git writes the files first and notes the commit last (review, 27 Dec 2026): the noted commit alone proves nothing."""
    path, git, first, pages, _server_change, record, _seen, _wrong = live

    def cut_off(*_a, **_k):
        (path / "frontend/src/App.tsx").write_text("b")
        (path / "frontend/src/new.ts").write_text("n")
        (path / "frontend/src/old.css").unlink()
        raise subprocess.CalledProcessError(128, "git")

    monkeypatch.setattr(lane, "_move", cut_off)
    with pytest.raises(lane.Stop, match="before are in place"):
        lane.swap(str(path), pages, str(record), str(record.parent))
    assert git("status", "--porcelain", "frontend") == ""
    assert not (path / "frontend/src/new.ts").exists()
    assert (path / "backend/app/main.py").read_text() == "by hand"
    # the same after a cut in which even the undo never ran: the way back repairs it
    with pytest.raises(subprocess.CalledProcessError):
        cut_off()
    lane._write(str(record), state="started", old=first, new=pages)
    assert lane.back(str(path), str(record)) == first
    assert git("status", "--porcelain", "frontend") == ""


@pytest.mark.skipif(os.geteuid() == 0, reason="nothing is closed to root")
def test_a_folder_that_cannot_be_written_stops_with_the_old_pages(
    repo, monkeypatch, tmp_path_factory
):
    path, git, commit, _first = repo
    old = commit(
        {f"frontend/src/{d}/{n}.ts": "a" for d in ("a", "m", "z") for n in range(9)}
    )
    new = commit(
        {f"frontend/src/{d}/{n}.ts": "b" for d in ("a", "m", "z") for n in range(9)}
    )
    git("reset", "-q", "--hard", old)
    monkeypatch.setattr(
        lane,
        "_token",
        lambda _url: str((path / "frontend/vite.config.ts").stat().st_mtime_ns),
    )
    monkeypatch.setattr(lane, "_busy", lambda _url: False)
    record = _good(tmp_path_factory.mktemp("r"), old, new)
    served = dict.fromkeys(lane._served(str(path), old, new), "")
    (record.parent / lane.GOOD).write_text(
        lane.json.dumps({"commit": new, "stood_on": old, "served": served})
    )
    (path / "frontend/src/m").chmod(0o555)
    try:
        with pytest.raises(lane.Stop, match="before are in place"):
            lane.swap(str(path), new, str(record), str(record.parent))
    finally:
        (path / "frontend/src/m").chmod(0o755)
    assert (git("status", "--porcelain"), git("rev-parse", "HEAD")) == ("", old)


def test_pages_that_stay_mixed_are_called_so(live, monkeypatch):
    path, _git, _first, pages, _server_change, record, _seen, wrong = live
    wrong.append("empty")
    monkeypatch.setattr(lane, "_mixed", lambda *_a: (["frontend/src/App.tsx"], []))
    with pytest.raises(lane.Stop, match="NEW OR MIXED"):
        lane.swap(str(path), pages, str(record), str(record.parent))
    assert _states(record) == ["started", "undo failed"]


def test_no_fresh_start_no_swap(live, monkeypatch):
    path, git, first, pages, _server_change, record, _seen, _wrong = live
    monkeypatch.setattr(lane, "_token", lambda _url: "the same")
    with pytest.raises(
        lane.Stop,
        match="files of the pages of before are in place, but the page server did not start anew",
    ):
        lane.swap(str(path), pages, str(record), str(record.parent))
    assert git("rev-parse", "HEAD") == first
    monkeypatch.setattr(lane, "_token", lambda _url: "")
    with pytest.raises(lane.Stop, match="does not answer"):
        lane.swap(str(path), pages, str(record), str(record.parent))


def test_no_stop_from_outside_reaches_the_move_or_the_way_back(live, monkeypatch):
    path, _git, _first, pages, _server_change, record, _seen, wrong = live
    wrong.append("empty")
    move, during = lane._move, []
    monkeypatch.setattr(
        lane,
        "_move",
        lambda *a, **k: (
            during.append(signal.getsignal(signal.SIGTERM)) or move(*a, **k)
        ),
    )
    with pytest.raises(lane.Stop):
        lane.swap(str(path), pages, str(record), str(record.parent))
    assert during == [signal.SIG_IGN] * 2


def test_somebody_at_work_is_waited_for_and_never_cut_off(live, monkeypatch):
    path, git, first, pages, _server_change, record, _seen, _wrong = live
    looks = [True, False, True, False, False, False]
    monkeypatch.setattr(lane, "_busy", lambda _url: looks.pop(0))
    lane._wait_for_a_quiet_moment("u")
    assert looks == []
    monkeypatch.setattr(lane, "_busy", lambda _url: True)
    clock = iter(range(0, 10_000, 50))
    monkeypatch.setattr(lane.time, "monotonic", lambda: next(clock))
    with pytest.raises(lane.Stop, match="somebody is working"):
        lane.swap(str(path), pages, str(record), str(record.parent))
    assert git("rev-parse", "HEAD") == first
    assert not record.exists()


@pytest.mark.parametrize(
    ("lines", "busy"),
    [
        ("p7\nn127.0.0.1:5173->127.0.0.1:60001", False),
        (
            "p7\nn127.0.0.1:5173->127.0.0.1:60001\nn127.0.0.1:60002->127.0.0.1:8000",
            True,
        ),
    ],
)
def test_a_connection_to_the_apps_server_means_work_an_open_tab_does_not(
    monkeypatch, lines, busy
):
    said = iter(["7\n", lines])
    monkeypatch.setattr(
        lane.subprocess,
        "run",
        lambda *_a, **_k: subprocess.CompletedProcess([], 0, next(said), ""),
    )
    assert lane._busy("http://127.0.0.1:5173") is busy


def test_lsof_without_an_answer_counts_as_work(monkeypatch):
    said = iter([("7\n", ""), ("", "lsof: no permission")])
    monkeypatch.setattr(
        lane.subprocess,
        "run",
        lambda *_a, **_k: subprocess.CompletedProcess([], 1, *next(said)),
    )
    assert lane._busy("http://127.0.0.1:5173")


@pytest.mark.parametrize(
    "name", ["App.tsx", "new.ts"]
)  # changed by the update, and added by it
def test_somebodys_own_work_survives_a_refused_swap_and_a_way_back(live, name):
    path, git, first, pages, _server_change, record, _seen, _wrong = live
    own = path / "frontend/src" / name
    own.write_text("my own work")
    with pytest.raises(lane.Stop, match="by hand: nothing was changed"):
        lane.swap(str(path), pages, str(record), str(record.parent))
    assert own.read_text() == "my own work"
    assert not record.exists()
    lane._write(str(record), state="started", old=first, new=pages)
    with pytest.raises(lane.Stop, match="left as it is"):
        lane.back(str(path), str(record))
    assert (own.read_text(), git("rev-parse", "HEAD")) == ("my own work", first)


def test_a_file_cut_off_in_the_middle_is_a_leftover_and_is_put_right(repo):
    path, git, commit, first = repo
    new = commit({"frontend/src/App.tsx": "the new text"})
    git("reset", "-q", "--hard", first)
    (path / "frontend/src/App.tsx").write_text("the new")
    lane._return(str(path), first, new)
    assert (path / "frontend/src/App.tsx").read_text() == "a"


def test_the_undo_asks_for_a_fresh_start_of_its_own(live, monkeypatch):
    path, _git, _first, pages, _server_change, record, _seen, wrong = live
    wrong.append("empty")
    anew, tokens = lane._anew, []
    monkeypatch.setattr(
        lane,
        "_anew",
        lambda repo, url, before: tokens.append(before) or anew(repo, url, before),
    )
    with pytest.raises(lane.Stop):
        lane.swap(str(path), pages, str(record), str(record.parent))
    assert len(set(tokens)) == 2
