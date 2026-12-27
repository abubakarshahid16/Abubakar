"""The fast lane of the installer (owner, 26 Dec 2026): does an update change ONLY files the pages are made of?

  python scripts/pages_lane.py decide <repo> <live commit> <new commit>      exit 0 PAGES ONLY, 10 FULL WAY, 1 error (= full way)
  python scripts/pages_lane.py beside <repo> <new commit> <empty folder>     page tests, types and a page server of the exact commit beside live
  python scripts/pages_lane.py swap <live repo> <new commit> <record file> <that folder>
                                                 asks `decide` again, wants the good checks of `beside`, then moves the page files;
                                                 undone if live does not give out exactly what was checked
  python scripts/pages_lane.py back <live repo> <record file>                the pages of before, in one step

The page server gives out `frontend/` of the live folder as it stands, so such an update needs no stop of the app and no database backup. The
answer comes from the difference of the two commits and from nothing else: there is no switch, variable or list outside this file that turns a
FULL WAY into PAGES ONLY. Whatever is not known here to be a page file means the full way, and so does every doubt."""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import http.client
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

PAGES_ONLY, ERROR, FULL_WAY = 0, 1, 10
#: What the page server hands to the browser. Tests lie beside the pages and are handed to nobody.
PAGE_FILE = re.compile(
    r"frontend/(?:index\.html|(?:src|public)/[^\n]+\.(?:tsx?|css|json|svg|png|woff2|txt))"
)
#: Page files that are more than a page: how a tab learns that its pages are old, and lists the server writes for the pages.
NOT_ALONE = re.compile(
    r"frontend/src/(?:hooks/useFreshPages\.|(?:[^\n]*/)?generated/|[^\n]*\.generated\.)|[^\n]*package[^\n/]*\.json$|[^\n]*tsconfig[^\n/]*$"
)
#: Written by `beside` only when everything was good; `swap` does nothing without it.
GOOD = "good.json"
#: The mark of a part that was exchanged while the page server ran. With it an open tab could load a shared part a second time, and the two
#: copies would not know each other's unsaved work (review, 27 Dec 2026). A page server that has started anew gives no such marks.
TWICE = re.compile(r"\.(?:tsx?|css|json)\?(?:[^\"'\s]*&)?t=\d{13}")
#: Files of the source folder that a page server gives out by their own address; pictures there come in through these.
READ_ALONE = (".ts", ".tsx", ".css", ".json")
#: What tools write inside the packages: never shared with live.
CACHES = {".vite", ".vite-temp", ".tmp", ".vitest-cache"}
FULL_HASH = re.compile(r"[0-9a-f]{40}")
PLAIN_FILE = {"100644", "000000"}  # 000000 = no file on that side: added or removed


def _git(repo: str, *args: str) -> bytes:
    return subprocess.run(
        ["git", "-C", repo, *args], check=True, capture_output=True, timeout=60
    ).stdout


def reasons_for_the_full_way(repo: str, live: str, new: str) -> list[str]:
    """Empty only when every changed path is a plain page file; else one line for each thing that needs the full way."""
    if not (FULL_HASH.fullmatch(live) and FULL_HASH.fullmatch(new)):
        return ["both commits must be given as full hashes"]
    if live == new:
        return ["nothing to install: the two commits are the same"]
    if (
        subprocess.run(
            ["git", "-C", repo, "merge-base", "--is-ancestor", live, new],
            capture_output=True,
            timeout=60,
        ).returncode
        != 0
    ):
        return ["the new commit does not stand on the live one"]
    # No rename guessing: a moved file is one removed and one added path, and both are looked at.
    fields = (
        _git(
            repo,
            "diff-tree",
            "-r",
            "-z",
            "--raw",
            "--no-renames",
            "--no-ext-diff",
            live,
            new,
        )
        .decode("utf-8", "surrogateescape")
        .split("\0")
    )
    if len(fields) < 3 or len(fields) % 2 == 0:
        return ["the difference could not be read"]
    out = []
    for head, path in zip(fields[0:-1:2], fields[1:-1:2], strict=True):
        old_mode, new_mode, _old, _new, status = head.lstrip(":").split(" ")
        if status not in {"A", "M", "D"} or not {old_mode, new_mode} <= PLAIN_FILE:
            out.append(f"not a plain change of a plain file: {path!a}")
        elif not PAGE_FILE.fullmatch(path) or ".." in path.split("/"):
            out.append(f"not a page file: {path!a}")
        elif NOT_ALONE.match(path):
            out.append(f"more than a page: {path!a}")
        elif status == "D" and path == "frontend/index.html":
            out.append("the start page is removed")
    return out


class Stop(Exception):
    """The lane ends here; the text says what stands now."""


def _head(repo: str) -> str:
    return _git(repo, "rev-parse", "HEAD").decode().strip()


def _served(repo: str, live: str, new: str) -> list[str]:
    """The addresses at which the page server must give out the changed files (a test is given to nobody)."""
    names = (
        _git(
            repo,
            "diff",
            "--name-only",
            "-z",
            "--no-renames",
            "--diff-filter=AM",
            live,
            new,
        )
        .decode()
        .split("\0")
    )
    out = []
    for name in names:
        if name.startswith("frontend/public/"):
            out.append(urllib.parse.quote(name.removeprefix("frontend/public")))
        elif (
            name.startswith("frontend/src/")
            and ".test." not in name
            and "/test/" not in name
            and name.endswith(READ_ALONE)
        ):
            out.append(urllib.parse.quote(name.removeprefix("frontend")))
    return out


def _same_words(body: str, root: str) -> str:
    """A served file without what differs between two servers of the same commit: folder, time marks, the server's own settings (they are not in
    the commit and do not change with it), and the map back to the source."""
    body = re.sub(r"import\.meta\.env = \{[^\n{}]*\};", "", body, count=1)
    body = re.sub(
        r"\n?/[/*]# sourceMappingURL=[^\n]*",
        "",
        body.replace(root, "<pages>") if root else body,
    )
    return hashlib.sha256(
        re.sub(r"[?&](?:t|v)=[0-9a-f]+", "", body).encode()
    ).hexdigest()


def _read(url: str) -> str:
    with urllib.request.urlopen(url, timeout=30) as answer:
        return answer.read().decode(
            "latin-1"
        )  # every byte is one sign: a picture can be compared too


def look(
    url: str,
    commit: str,
    addresses: list[str],
    root: str = "",
    seen: dict[str, str] | None = None,
    wanted: dict[str, str] | None = None,
) -> list[str]:
    """What is wrong with the pages at `url`: empty when they are the pages of `commit` and every changed file can be read by a browser.
    `seen` is filled with what was given out; with `wanted` the server must give out exactly that, and not an older copy from its memory."""
    bad = []
    said = ""
    for _ in range(40):
        with contextlib.suppress(OSError, http.client.HTTPException):
            said = (
                urllib.request.urlopen(url + "/app-version", timeout=5)
                .read()
                .decode()
                .strip()
            )
        if said and commit.startswith(said):
            break
        time.sleep(0.25)
    else:
        return [f"the page server says {said or 'nothing'}, not {commit[:12]}"]
    for address in ["/", "/src/main.tsx", "/src/App.tsx", *addresses]:
        for left in range(20, -1, -1):
            try:
                body = _read(url + address)
                wrong = "" if body else "empty"
                seen_words = _same_words(body, root)
                if seen is not None:
                    seen[address] = seen_words
                if wanted is not None and TWICE.search(body):
                    wrong = "the page server has not started anew"
                elif wanted and address in wanted and seen_words != wanted[address]:
                    wrong = "not the words that were checked"
            except (OSError, ValueError, http.client.HTTPException) as exc:
                wrong = str(exc) or type(exc).__name__
            if not wrong or wanted is None or not left:
                break
            time.sleep(0.25)  # the page server needs a moment to see a changed file
        if wrong:
            bad.append(f"{address}: {wrong}")
    return bad


def beside(repo: str, new: str, folder: str, port: int = 5189) -> None:
    """The exact commit in a folder of its own, with live's packages (the same, or `decide` had said full way): types, page tests, page server."""
    work, live = pathlib.Path(folder), _head(repo)
    if work.exists():
        raise Stop(f"{folder} exists already")
    subprocess.run(
        ["git", "clone", "-q", "--shared", "--no-checkout", repo, str(work)],
        check=True,
        timeout=120,
    )
    _git(str(work), "checkout", "-q", "--detach", new)
    pages = work / "frontend"
    # Each package is a link, their folder is not: a page server keeps its cache in there, and live's cache must not be touched.
    (pages / "node_modules").mkdir()
    for package in (pathlib.Path(repo).resolve() / "frontend/node_modules").iterdir():
        if package.name not in CACHES:
            (pages / "node_modules" / package.name).symlink_to(package)
    if (own := pathlib.Path(repo) / "frontend/.env").is_file():
        shutil.copyfile(
            own, pages / ".env"
        )  # the page server's own settings, never printed: without them other words would be given out
    env = {
        k: os.environ[k]
        for k in ("HOME", "PATH", "USER", "LOGNAME", "TMPDIR")
        if k in os.environ
    } | {"LANG": "en_US.UTF-8", "CI": "1"}
    tools = pages / "node_modules/.bin"
    jobs = {
        "types": [str(tools / "tsc"), "-b"],
        "page tests": [str(tools / "vitest"), "run"],
    }
    running = {}
    for name, cmd in jobs.items():
        with (work / f"{name}.log").open("wb") as log:
            running[name] = subprocess.Popen(
                cmd,
                cwd=pages,
                env=env,
                stdout=log,
                stderr=log,
                stdin=subprocess.DEVNULL,
            )
    with (work / "page server.log").open("wb") as log:
        cmd = [str(tools / "vite"), "--port", str(port), "--strictPort"]
        server = subprocess.Popen(
            cmd, cwd=pages, env=env, stdout=log, stderr=log, stdin=subprocess.DEVNULL
        )
    try:
        seen: dict[str, str] = {}
        bad = look(
            f"http://127.0.0.1:{port}",
            new,
            _served(repo, live, new),
            str(pages.resolve()),
            seen,
        )
        for name, job in running.items():
            if job.wait(timeout=900) != 0:
                bad.append(f"{name}: failed, see {work / name}.log")
    finally:
        for job in [server, *running.values()]:
            if job.poll() is None:
                job.terminate()
                job.wait(timeout=20)
    if bad:
        raise Stop("beside live: " + "; ".join(bad[:5]))
    (work / GOOD).write_text(
        json.dumps({"commit": new, "stood_on": live, "served": seen})
    )


def _write(record: str, **line) -> None:
    with pathlib.Path(record).open("a") as f:
        f.write(
            json.dumps(
                {"at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), **line}
            )
            + "\n"
        )
        f.flush()
        os.fsync(f.fileno())


def _untouched(repo: str, old: str) -> None:
    """Asked before anything begins: a refusal must never reach the way back, which would take somebody's own work for a leftover."""
    if _head(repo) != old:
        raise Stop("live has moved meanwhile: nothing was changed")
    if _git(repo, "status", "--porcelain", "-z", "--", "frontend"):
        raise Stop(
            "a file of the pages in live was changed by hand: nothing was changed"
        )


def _move(repo: str, old: str, new: str) -> None:
    """The live folder from `old` to `new`. `--keep` changes only the files in which the two differ, and refuses if one of them was changed by hand."""
    if _head(repo) != old:
        raise Stop("live has moved meanwhile")
    _git(repo, "reset", "-q", "--keep", new)
    if _head(repo) != new:
        raise Stop("live did not arrive at the asked commit")


def _token(url: str) -> str:
    """The page server's own mark: it stays while the server runs and is another one after a fresh start. Empty: it did not answer."""
    with contextlib.suppress(OSError, http.client.HTTPException):
        if found := re.search(r'wsToken = "([^"]+)"', _read(url + "/@vite/client")):
            return found[1]
    return ""


def _anew(repo: str, url: str, before: str) -> None:
    """The page server starts itself anew when the time of its settings file changes (under a second, the same program); the file stays as it is.
    Without that an open tab could load a shared part a second time, and the two copies would not know each other's unsaved work."""
    os.utime(pathlib.Path(repo) / "frontend/vite.config.ts")
    for _ in range(80):
        if (now := _token(url)) and now != before:
            return
        time.sleep(0.25)
    raise Stop("the page server did not start anew")


def _busy(url: str) -> bool:
    """Is an answer or an upload on its way through the page server? It then holds a connection of its own to the app's server."""
    port = str(urllib.parse.urlsplit(url).port)
    ask = ["lsof", "-nP", "-t", f"-iTCP:{port}", "-sTCP:LISTEN"]
    if not (
        server := subprocess.run(
            ask, capture_output=True, text=True, timeout=30
        ).stdout.split()
    ):
        raise Stop("no page server found: nothing was changed")
    ask = ["lsof", "-nP", "-a", "-p", server[0], "-iTCP", "-sTCP:ESTABLISHED", "-Fn"]
    ran = subprocess.run(ask, capture_output=True, text=True, timeout=30)
    if ran.stderr.strip():
        return True  # no answer is not the answer "nobody"
    said = ran.stdout.splitlines()
    return any(
        line[0] == "n" and not line.split("->")[0].endswith(f":{port}") for line in said
    )


def _wait_for_a_quiet_moment(url: str, seconds: float = 180) -> None:
    """The fresh start would cut off an answer that is on its way: three looks in a row must find none."""
    quiet, end = 0, time.monotonic() + seconds
    while True:
        quiet = 0 if _busy(url) else quiet + 1
        if quiet == 3:
            return
        if time.monotonic() > end:
            raise Stop(
                "somebody is working in the app (an answer or an upload is on its way): nothing was changed, try again later"
            )
        time.sleep(0.3)


def _stopped(signum: int, _frame: object) -> None:
    raise KeyboardInterrupt(f"stopped by signal {signum}")


def swap(
    repo: str, new: str, record: str, checked: str, url: str = "http://127.0.0.1:5173"
) -> float:
    """The seconds the pages needed to change. The lane is asked again here: nobody can call the swap for another update."""
    old = _head(repo)
    if why := reasons_for_the_full_way(repo, old, new):
        raise Stop("FULL WAY: " + "; ".join(why[:5]))
    good = json.loads((pathlib.Path(checked) / GOOD).read_text())
    if (good["commit"], good["stood_on"]) != (new, old):
        raise Stop(
            "the checks beside live were made for another pair of commits: nothing was changed"
        )
    if missing := set(_served(repo, old, new)) - set(good["served"]):
        raise Stop(
            f"not looked at beside live: {sorted(missing)[:5]}: nothing was changed"
        )
    _wait_for_a_quiet_moment(url)
    if not (token := _token(url)):
        raise Stop("the page server does not answer: nothing was changed")
    _untouched(repo, old)
    began = time.monotonic()
    _write(record, lane="pages", state="started", old=old, new=new)
    try:
        with _not_disturbed():  # a stop from outside is not heard in these milliseconds; the swap then goes on to its end
            _move(repo, old, new)
        _anew(repo, url, token)
        root = str((pathlib.Path(repo) / "frontend").resolve())
        if bad := look(url, new, _served(repo, old, new), root, wanted=good["served"]):
            raise Stop("; ".join(bad[:5]))
        seconds = time.monotonic() - began
        _write(
            record,
            lane="pages",
            state="live",
            old=old,
            new=new,
            seconds=round(seconds, 2),
        )
    except BaseException as exc:  # whatever happened, also a full disk or a stop from outside: unchecked pages never stay
        _undo(repo, old, new, record, url, exc)
        raise Stop(
            f"the pages of before are in place: {str(exc) or type(exc).__name__}"
        ) from exc
    return seconds


@contextlib.contextmanager
def _not_disturbed():
    """No signal may cut off a way back that has begun. Only the main thread can set this, and only there a signal could come in between."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    before = {
        sig: signal.signal(sig, signal.SIG_IGN)
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
    }
    try:
        yield
    finally:
        for sig, then in before.items():
            signal.signal(sig, then)


def _mixed(repo: str, old: str, new: str) -> tuple[list[str], list[str]]:
    """What a move that was cut off left behind: files that are not those of `old`, and files that only `new` has. git writes the files first
    and notes the new commit last, so the noted commit alone proves nothing."""

    def names(*args: str) -> list[str]:
        return [os.fsdecode(n) for n in _git(repo, *args).split(b"\0") if n]

    changed = names("diff-tree", "-r", "-z", "--name-only", "--no-renames", old, new)
    only_new = set(
        names(
            "diff-tree",
            "-r",
            "-z",
            "--name-only",
            "--no-renames",
            "--diff-filter=A",
            old,
            new,
        )
    )
    differ = set(
        names(
            "diff",
            "--name-only",
            "-z",
            "--no-renames",
            "--no-ext-diff",
            old,
            "--",
            "frontend",
        )
    )
    return [n for n in changed if n in differ and n not in only_new], [
        n for n in only_new if os.path.lexists(f"{repo}/{n}")
    ]


def _from_the_move(repo: str, name: str, new: str) -> bool:
    """Is this file the work of a move that was cut off: gone, or the new version's text or the beginning of it? Anything else is somebody's own."""
    file = pathlib.Path(repo, name)
    if not os.path.lexists(file):
        return True
    if file.is_symlink() or not file.is_file():
        return False
    try:
        return _git(repo, "cat-file", "blob", f"{new}:{name}").startswith(
            file.read_bytes()
        )
    except (
        subprocess.CalledProcessError
    ):  # the new version has no such file: git would only have removed it
        return False


def _return(repo: str, old: str, new: str) -> None:
    """The page files of `old`, whether the move to `new` was finished or cut off."""
    if _head(repo) != old:
        _move(repo, new, old)
    differ, only_new = _mixed(repo, old, new)
    if own := [n for n in [*differ, *only_new] if not _from_the_move(repo, n, new)]:
        raise Stop(f"changed by hand and left as it is: {own[:5]}")
    for name in only_new:
        pathlib.Path(repo, name).unlink()
    if differ:
        _git(
            repo,
            "--literal-pathspecs",
            "restore",
            f"--source={old}",
            "--staged",
            "--worktree",
            "--",
            *differ,
        )
    if any(_mixed(repo, old, new)) or _head(repo) != old:
        raise Stop("some page files are still those of the new version")


def _undo(
    repo: str, old: str, new: str, record: str, url: str, exc: BaseException
) -> None:
    with _not_disturbed():
        token = _token(
            url
        )  # of now: the fresh start of the swap itself must not count for this one
        try:
            _return(repo, old, new)
        except Exception as again:
            with contextlib.suppress(OSError):
                _write(record, lane="pages", state="undo failed", old=old, new=new)
            raise Stop(
                f"THE PAGES IN LIVE ARE NEW OR MIXED, not checked to the end: {exc}; the way back failed: {again}"
            ) from again
        with contextlib.suppress(
            OSError
        ):  # the pages are back; a full disk must not hide that
            _write(record, lane="pages", state="undone", old=old, new=new)
        try:
            _anew(repo, url, token)
        except (Stop, OSError) as late:
            raise Stop(
                f"the files of the pages of before are in place, but {late}: {exc}"
            ) from exc


def back(repo: str, record: str, url: str = "http://127.0.0.1:5173") -> str:
    """Undo the last swap. Only while live still stands on it, and only page files move."""
    lines = [json.loads(x) for x in pathlib.Path(record).read_text().splitlines()]
    last = lines[-1] if lines else {}
    cut_off = last.get("state") in {"started", "undo failed"} and last.get(
        "old"
    ) == _head(repo)
    if not cut_off and (
        last.get("state") not in {"started", "live", "undo failed"}
        or last.get("new") != _head(repo)
    ):
        raise Stop(
            "live does not stand on a swap that can be undone: nothing was changed"
        )
    if why := reasons_for_the_full_way(repo, last["old"], last["new"]):
        raise Stop("the way back would touch more than pages: " + "; ".join(why[:5]))
    with contextlib.suppress(
        Stop
    ):  # wrong pages are worse than a cut answer: after half a minute the way back goes on
        _wait_for_a_quiet_moment(url, 30)
    token = _token(url)
    with _not_disturbed():
        _return(repo, last["old"], last["new"])
    _write(record, lane="pages", state="back", old=last["old"], new=last["new"])
    _anew(repo, url, token)
    if bad := look(url, last["old"], [], wanted={}):
        raise Stop("the pages of before are in place, but: " + "; ".join(bad))
    return last["old"]


def _run(argv: list[str]) -> int:
    match argv:
        case ["beside", repo, new, folder]:
            beside(repo, new, folder)
            print("BESIDE LIVE: types, page tests and pages are good")
        case ["swap", repo, new, record, checked]:
            for sig in (signal.SIGTERM, signal.SIGHUP):
                signal.signal(sig, _stopped)
            print(
                f"PAGES ARE LIVE: {new[:12]}, {swap(repo, new, record, checked):.1f} s"
            )
        case ["back", repo, record]:
            print(f"BACK ON {back(repo, record)[:12]}")
        case _:
            print(__doc__)
            return ERROR
    return PAGES_ONLY


def main(argv: list[str]) -> int:
    if len(argv) != 4 or argv[0] != "decide":
        try:
            return _run(argv)
        except (
            Stop,
            subprocess.SubprocessError,
            OSError,
            ValueError,
            KeyError,
            http.client.HTTPException,
        ) as exc:
            print(f"STOP: {exc}")
            return ERROR
    try:
        why = reasons_for_the_full_way(*argv[1:])
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        print(f"FULL WAY: the difference could not be read ({type(exc).__name__})")
        return ERROR
    if why:
        print("\n".join(f"FULL WAY: {line}" for line in why[:20]))
        return FULL_WAY
    print("PAGES ONLY")
    return PAGES_ONLY


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
