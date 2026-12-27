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
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import urllib.error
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
    src = [
        n.removeprefix("frontend")
        for n in names
        if n.startswith("frontend/src/") and ".test." not in n and "/test/" not in n
    ]
    return [n for n in src if n.endswith((".ts", ".tsx", ".css"))]


def _same_words(body: str, root: str) -> str:
    """A served file without what differs between two servers of the same commit: folder, time marks, and the map back to the source."""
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
        return answer.read().decode()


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
        with contextlib.suppress(OSError, urllib.error.URLError):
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
    for address in ["/", "/src/main.tsx", *addresses]:
        for left in range(20, -1, -1):
            try:
                body = _read(url + address)
                wrong = "" if body else "empty"
                if seen is not None:
                    seen[address] = _same_words(body, root)
                if (
                    wanted is not None
                    and address in addresses
                    and _same_words(body, root) != wanted.get(address)
                ):
                    wrong = "not the words that were checked"
            except (OSError, ValueError) as exc:
                wrong = str(exc)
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
        if package.name not in {".vite", ".vite-temp"}:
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


def _move(repo: str, old: str, new: str) -> None:
    """The live folder from `old` to `new`. `--keep` changes only the files in which the two differ, and refuses if one of them was changed by hand."""
    if _head(repo) != old:
        raise Stop("live has moved meanwhile: nothing was changed")
    if _git(
        repo,
        "status",
        "--porcelain",
        "-z",
        "--",
        "frontend/src",
        "frontend/public",
        "frontend/index.html",
    ):
        raise Stop("a page file in live was changed by hand: nothing was changed")
    _git(repo, "reset", "-q", "--keep", new)
    if _head(repo) != new:
        raise Stop("live did not arrive at the asked commit")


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
    began = time.monotonic()
    _write(record, lane="pages", state="started", old=old, new=new)
    _move(repo, old, new)
    if bad := look(
        url,
        new,
        _served(repo, old, new),
        str((pathlib.Path(repo) / "frontend").resolve()),
        wanted=good["served"],
    ):
        _move(repo, new, old)
        _write(record, lane="pages", state="undone", old=old, new=new)
        raise Stop("the pages of before are back: " + "; ".join(bad[:5]))
    seconds = time.monotonic() - began
    _write(
        record, lane="pages", state="live", old=old, new=new, seconds=round(seconds, 2)
    )
    return seconds


def back(repo: str, record: str, url: str = "http://127.0.0.1:5173") -> str:
    """Undo the last swap. Only while live still stands on it, and only page files move."""
    lines = [json.loads(x) for x in pathlib.Path(record).read_text().splitlines()]
    last = lines[-1] if lines else {}
    if last.get("state") not in {"started", "live"} or last.get("new") != _head(repo):
        raise Stop(
            "live does not stand on a swap that can be undone: nothing was changed"
        )
    if why := reasons_for_the_full_way(repo, last["old"], last["new"]):
        raise Stop("the way back would touch more than pages: " + "; ".join(why[:5]))
    _move(repo, last["new"], last["old"])
    _write(record, lane="pages", state="back", old=last["old"], new=last["new"])
    if bad := look(url, last["old"], []):
        raise Stop("the pages of before are in place, but: " + "; ".join(bad))
    return last["old"]


def _run(argv: list[str]) -> int:
    match argv:
        case ["beside", repo, new, folder]:
            beside(repo, new, folder)
            print("BESIDE LIVE: types, page tests and pages are good")
        case ["swap", repo, new, record, checked]:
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
        except (Stop, subprocess.SubprocessError, OSError, ValueError) as exc:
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
