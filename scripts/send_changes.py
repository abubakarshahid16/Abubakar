#!/usr/bin/env python3
"""Bring a finished backup set (scripts/backup_data.py) to another Mac and send only what is new or changed.

  send_changes.py send SET --use before|last --old DIR --root DIR [--restore DIR --tool backup_data.py] CONNECTION
  send_changes.py serve            the other side; started by `send` over ssh, talks on stdin/stdout only

The other side builds a NEW set <root>/<name of SET>. A file that is equal in --old (by SHA-256, read there, also under
another name) becomes an APFS clone; of a big file only the 16 KB blocks that differ travel, written into a clone. --old is only ever read. Work happens in <root>/arriving-<name>;
the set and the restored folder get their final names after every SHA-256 of MANIFEST.json fits and `backup_data.py restore` has passed.
A lost connection is made again and goes on where it stopped.

What the other Mac shall not get stands as "leave_out" in a private file (--private, never on GitHub): paths or patterns; a folder stands for
all in it. Such a file is neither sent nor made there. Both sides work the list out for themselves; the MANIFEST.json there names every
file that was left out, so each file of the backup is either there and equal or named. The private file can hold the connection too. Standard library only, Python 3.9 or later. Prints no file names."""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import datetime
import errno
import fcntl
import fnmatch
import hashlib
import json
import os
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MAGIC = b"send-changes 1\n"
BLOCK = 16 * 1024            # compared piece of a big file
BIG = 8 * 1024 * 1024        # from this size on a file goes by blocks
FRAME = 1024 * 1024          # payload of one message
DIGEST = 16                  # bytes kept of a block's SHA-256; the whole file is proven by its full SHA-256
MANIFEST = "MANIFEST.json"
#: Never left out, whatever a pattern says: the live database and the papers, pictures, mails and forms its rows point at.
#: Also the lists that say what may go to the AI, and what was spent: without them the other Mac would be less careful.
ALWAYS = ("rag_intelligence.sqlite", "uploads", "page_images", "technical_query_mail", "query_returns",
          "claude_blocked_hashes.json", "claude_approved_documents.json", "claude_spend.jsonl")
SILENCE = 180                # seconds without a byte after which the other side gives up a connection
THREADS = min(8, os.cpu_count() or 1)


class Refused(RuntimeError):
    """Must not go on, and trying again does not help."""


class Lost(RuntimeError):
    """The connection ended; try again."""


class NoStart(Lost):
    """Not even a first word: the network is away, or the key is not accepted."""


class Busy(Lost):
    """An earlier run still holds the set there; try again."""


# ---------------------------------------------------------------- both sides
def read_exact(f, n: int) -> bytes:
    out = bytearray()
    while len(out) < n:
        piece = f.read(n - len(out))
        if not piece:
            raise Lost("connection ended")
        out += piece
    return bytes(out)


def get(f) -> tuple[dict, bytes]:
    a, b = struct.unpack(">II", read_exact(f, 8))
    if a > 64 << 20 or b > 1 << 30:
        raise Refused("damaged message")
    try:
        head = json.loads(read_exact(f, a))
        body = read_exact(f, b)
        return head, zlib.decompress(body) if head.get("z") else body
    except (ValueError, zlib.error) as exc:
        raise Refused("damaged message") from exc


def packed(head: dict, body: bytes = b"") -> bytes:
    if len(body) > 512:
        small = zlib.compress(body, 1)
        if len(small) < len(body) * 0.95:
            head, body = {**head, "z": 1}, small
    h = json.dumps(head).encode()
    return struct.pack(">II", len(h), len(body)) + h + body


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for piece in iter(lambda: f.read(4 << 20), b""):
            h.update(piece)
    return h.hexdigest()


def block_list(path: Path) -> bytes:
    """The first DIGEST bytes of the SHA-256 of every block, one after another."""
    size, step = path.stat().st_size, 64 << 20

    def part(start: int) -> bytes:
        with path.open("rb") as f:
            f.seek(start)
            data = memoryview(f.read(step))
        return b"".join(hashlib.sha256(data[i:i + BLOCK]).digest()[:DIGEST] for i in range(0, len(data), BLOCK))
    with ThreadPoolExecutor(THREADS) as pool:
        return b"".join(pool.map(part, range(0, size, step)))


def read_manifest(raw: bytes) -> dict:
    try:
        m = json.loads(raw)
        assert m["format"] == 1 and m["files"]
        names = [f["path"] for f in m["files"]]
        for f in m["files"]:
            parts = f["path"].split("/")
            assert not ({"", ".", ".."} & set(parts)) and "\0" not in f["path"] and f["path"] != MANIFEST
            assert isinstance(f["bytes"], int) and f["bytes"] >= 0 and len(f["sha256"]) == 64
        assert len(set(names)) == len(names)
    except (ValueError, KeyError, TypeError, AssertionError) as exc:
        raise Refused(f"{MANIFEST} is not one that backup_data.py wrote") from exc
    return m


def leave_out(manifest: dict, patterns: list) -> tuple[dict, bytes, list]:
    """The manifest without what the patterns name, its bytes, and (pattern, files, bytes) for the report."""
    counts = {}
    for p in patterns:
        if not isinstance(p, str) or not p.strip("/ ") or p.startswith("/") or ".." in p.split("/"):
            raise Refused("the leave-out list holds a line that is not a path inside the data folder")
        counts[p] = [0, 0]
    kept, out = [], []
    for f in manifest["files"]:
        hit = hit_by(f["path"], patterns)
        if hit is None:
            kept.append(f)
            continue
        top = f["path"].split("/")[0]
        if top in ALWAYS:
            raise Refused(f"the leave-out list would leave out something of {top}, which must always go")
        counts[hit][0] += 1
        counts[hit][1] += f["bytes"]
        out.append(f)
    if not kept:
        raise Refused("the leave-out list leaves nothing")
    names = {f["path"] for f in kept}
    small = {**manifest, "files": kept, "databases": {k: v for k, v in manifest["databases"].items() if k in names}, "left_out": out}
    return small, json.dumps(small, indent=1, sort_keys=True).encode(), [(p, *c) for p, c in counts.items()]


def hit_by(path: str, patterns: list) -> str | None:
    """The pattern that names this file or a folder it lies in."""
    parts = path.split("/")
    heads = ["/".join(parts[:n]) for n in range(1, len(parts) + 1)]
    return next((p for p in patterns if any(fnmatch.fnmatchcase(h, p.rstrip("/")) for h in heads)), None)


def called(files: list, k: int) -> str:
    """A file named without its name: names can be a client's."""
    return f"file {k + 1} of {len(files)} (in {files[k]['path'].split('/')[0] if '/' in files[k]['path'] else 'the top folder'})"


# ---------------------------------------------------------------- the other side
CLONES = sys.platform == "darwin"


def clone(source: Path, target: Path) -> None:
    """Shares its blocks with the source. Only a system without clones (the tests on GitHub) gets an ordinary copy."""
    if not CLONES:
        shutil.copy2(source, target)
        return
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.clonefile(os.fsencode(source), os.fsencode(target), 0):
        code = ctypes.get_errno()
        raise Refused(f"cannot clone on this disk ({os.strerror(code)})")


@contextlib.contextmanager
def not_for_ever(seconds: int):
    """A cable pulled out ends the sender, but this side may never hear of it: a wait that is too long ends the run, and with it the lock."""
    def over(*_):
        raise Lost("no word from the other side")
    before = signal.signal(signal.SIGALRM, over)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)


def inside(path: Path, folder: Path) -> bool:
    """Is `path` this folder or in it? By the folders themselves: APFS takes a name in any case."""
    return any(p.exists() and p.samefile(folder) for p in (path, *path.parents))


class Receiver:
    def __init__(self, f_in, f_out, silence: int = SILENCE):
        self.i, self.o, self.times, self.silence = f_in, f_out, {}, silence

    def put(self, head: dict, body: bytes = b"") -> None:
        with not_for_ever(self.silence):
            self.o.write(packed(head, body))
            self.o.flush()

    def get(self) -> tuple[dict, bytes]:
        with not_for_ever(self.silence):
            return get(self.i)

    def timed(self, name: str, t0: float) -> None:
        self.times[name] = round(self.times.get(name, 0) + time.time() - t0, 1)

    def run(self) -> None:
        hello, raw = self.get()
        manifest, raw, _ = leave_out(read_manifest(raw), hello["leave_out"])
        self.files = manifest["files"]
        name, self.looks = hello["name"], hello["looks"]
        if len(self.looks) != len(self.files):
            raise Refused("damaged message")
        if name in ("", ".", "..") or "/" in name or name.endswith(".unproven"):
            raise Refused("bad set name, or a set that is not proven")
        root, self.old = Path(hello["root"]), Path(hello["old"])
        restore = Path(hello["restore"]) if hello["restore"] else None
        self.final, self.work = root / name, root / f"arriving-{name}"
        for p, what in ((root, "the folder for sets"), (self.old, "the earlier copy")):
            if not p.is_absolute() or not p.is_dir():
                raise Refused(f"{what} is not there")
        if hello["use"] == "last" and not (self.old / MANIFEST).is_file():
            raise Refused(f"the earlier copy has no {MANIFEST}: the last run needs the result of the run before")
        rootr, oldr = root.resolve(), self.old.resolve()
        if inside(rootr, oldr) or (self.work.exists() and inside(oldr, self.work)):
            raise Refused("the new set would lie inside the earlier copy")
        if restore:
            if not restore.is_absolute() or not restore.parent.is_dir() or not Path(hello["tool"]).is_file():
                raise Refused("the folder for the restored data or backup_data.py is not there")
            if inside(restore.resolve(), oldr) or (restore.name == "data" and restore.resolve().parent.name == "backend"):
                raise Refused("will not restore into the earlier copy or into an app's live data folder")
        if self.already(raw, restore):
            return
        if restore and restore.exists():
            raise Refused("the folder for the restored data already exists")
        self.work.mkdir(mode=0o700, exist_ok=True)
        self.lock = (self.work / "lock").open("w")
        for _ in range(2 * self.silence):            # the other end of a cut connection may still be finishing
            try:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                time.sleep(0.5)
        else:
            raise Busy("another run is at work on this set")
        if self.already(raw, restore):  # it was finished by the run this one waited for
            shutil.rmtree(self.work, ignore_errors=True)
            return
        self.set, self.incoming = self.work / "set", self.work / "incoming"
        self.set.mkdir(exist_ok=True)
        self.incoming.mkdir(exist_ok=True)
        if (self.work / MANIFEST).exists() and (self.work / MANIFEST).read_bytes() != raw:
            raise Refused("an unfinished run of another set with this name is there")
        (self.work / MANIFEST).write_bytes(raw)
        wanted, cloned = self.compare(hello, bool(restore))
        self.put({"t": "want", "files": wanted, "cloned": cloned, "times": self.times})
        t0 = time.time()
        for k in wanted:
            self.receive(k)
        self.timed("receive", t0)
        for k, source in self.twins:
            target = self.set / self.files[k]["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            clone(source, target)
            self.dress(k, target)
        self.prove(self.set, repair=True)
        (self.set / MANIFEST).write_bytes(raw)
        os.sync()
        rows = None
        if restore:
            rows = self.restore(hello["tool"], restore)
            os.sync()
        self.set.rename(self.final)
        if restore:
            self.unproven(restore).rename(restore)
        shutil.rmtree(self.work)          # only this run's own empty folders, list and lock
        self.put({"t": "done", "already": False, "times": self.times, "restored": rows})

    def already(self, raw: bytes, restore: Path | None) -> bool:
        """The set stands there from an earlier run: prove it again, and the restored data too."""
        if not self.final.exists():
            return False
        if not (self.final / MANIFEST).is_file() or (self.final / MANIFEST).read_bytes() != raw:
            raise Refused("another set with this name is already there")
        if restore and not restore.exists():
            raise Refused("the set is already there, but the restored folder is not: restore it with backup_data.py")
        for folder in (self.final, restore):
            if folder:
                self.prove(folder)
        self.put({"t": "done", "already": True, "times": self.times})
        return True

    def compare(self, hello: dict, restore: bool) -> tuple[list, int]:
        """Which files must travel. Refuses for want of space before anything is written."""
        t0 = time.time()

        def equal(f) -> bool:
            p = self.old / f["path"]
            return not p.is_symlink() and p.is_file() and p.stat().st_size == f["bytes"] and sha256(p) == f["sha256"]
        have = [(self.set / f["path"]).is_file() for f in self.files]
        with ThreadPoolExecutor(THREADS) as pool:
            same = list(pool.map(lambda k: have[k] or equal(self.files[k]), range(len(self.files))))
        self.timed("compare", t0)
        by_sha, wanted, self.twins = {}, [], []         # equal content under another name does not travel
        for k, f in enumerate(self.files):
            if same[k]:
                by_sha.setdefault(f["sha256"], (self.set if have[k] else self.old) / f["path"])
        for k, f in enumerate(self.files):
            if not same[k]:
                if f["sha256"] in by_sha:
                    self.twins.append((k, by_sha[f["sha256"]]))
                else:
                    wanted.append(k)
                    by_sha[f["sha256"]] = self.set / f["path"]
        total = sum(f["bytes"] for f in self.files)
        need = sum(self.files[k]["bytes"] for k in wanted) + (total if restore else 0) + (0 if CLONES else total)      # the worst case: every block differs
        free = shutil.disk_usage(self.work).free
        if free < need + hello["keep_free"]:
            raise Refused(f"not enough space: {free / 1e9:.1f} GB free, {need / 1e9:.1f} GB needed and "
                          f"{hello['keep_free'] / 1e9:.1f} GB must stay free; nothing was written")
        t0 = time.time()
        cloned = 0
        for k, f in enumerate(self.files):
            if same[k] and not have[k]:
                target = self.set / f["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                clone(self.old / f["path"], target)
                self.dress(k, target)
                cloned += 1
        self.timed("clone", t0)
        return wanted, cloned + len(self.twins)

    def dress(self, k: int, path: Path) -> None:
        """Rights and time as in the set that was sent."""
        mode, mtime = self.looks[k]
        path.chmod(mode & 0o777)
        os.utime(path, ns=(mtime, mtime))

    def receive(self, k: int) -> None:
        f = self.files[k]
        part, target = self.incoming / f"{k}-{f['sha256'][:20]}", self.set / f["path"]
        size = f["bytes"]
        if size >= BIG:
            source = self.old / f["path"]
            has_old = source.is_file() and not source.is_symlink()
            t0 = time.time()
            if part.exists():
                mine, old = block_list(part), block_list(source) if has_old else b""
            else:
                if has_old:
                    clone(source, part)
                    part.chmod(0o600)
                else:
                    part.touch()
                mine = old = block_list(part)
            same_list = mine == old
            self.timed("blocks", t0)
            with part.open("r+b") as out:
                out.truncate(size)
                self.put({"t": "blocks", "same": same_list}, mine)
                if not same_list:
                    self.put({"t": "old"}, old)
                earlier = source.open("rb") if has_old else None
                while True:
                    head, body = self.get()
                    if head["t"] == "end":
                        break
                    at = 0
                    for b in head["n"]:                      # sent blocks, one after another
                        n = min(BLOCK, size - b * BLOCK)
                        if b < 0 or n <= 0:
                            raise Refused("damaged message")
                        out.seek(b * BLOCK)
                        out.write(body[at:at + n])
                        at += n
                    for b, a in head.get("m", []):           # blocks that stand elsewhere in the earlier file
                        n = min(BLOCK, size - b * BLOCK)
                        earlier.seek(a * BLOCK)
                        out.seek(b * BLOCK)
                        out.write(earlier.read(n))
                if earlier:
                    earlier.close()
                out.flush()
                os.fsync(out.fileno())
        else:
            with part.open("wb") as out:
                while True:
                    head, body = self.get()
                    if head["t"] == "end":
                        break
                    out.write(body)
        if head["k"] != k:
            raise Refused("damaged message")
        if part.stat().st_size != size or sha256(part) != f["sha256"]:
            part.unlink()
            raise Refused(f"{called(self.files, k)} does not match its SHA-256; nothing was put in place")
        self.dress(k, part)
        target.parent.mkdir(parents=True, exist_ok=True)
        part.rename(target)

    def prove(self, folder: Path, repair: bool = False) -> None:
        """Every file of the manifest with its SHA-256, and no other file."""
        t0 = time.time()

        def good(f) -> bool:
            p = folder / f["path"]
            return p.is_file() and not p.is_symlink() and sha256(p) == f["sha256"]
        with ThreadPoolExecutor(THREADS) as pool:
            bad = [k for k, ok in enumerate(pool.map(good, self.files)) if not ok]
        named = {f["path"] for f in self.files} | {MANIFEST}
        extra = [p for p in folder.rglob("*") if not p.is_dir() and p.name != ".DS_Store" and p.relative_to(folder).as_posix() not in named]
        self.timed("proof", t0)
        if bad and repair:              # our own unfinished copy: taken out so that the next run brings it again
            for k in bad:
                (folder / self.files[k]["path"]).unlink(missing_ok=True)
        if bad:
            raise Refused(f"{len(bad)} file(s) do not match the manifest, first {called(self.files, bad[0])}; nothing was put in place")
        if extra:
            raise Refused(f"{len(extra)} file(s) that the manifest does not name; nothing was put in place")
        if repair:                      # a run that was killed between the copy of a file and its rights and time
            for k, f in enumerate(self.files):
                self.dress(k, folder / f["path"])

    @staticmethod
    def unproven(restore: Path) -> Path:
        return restore.with_name(restore.name + ".unproven")

    def restore(self, tool: str, restore: Path) -> dict:
        t0, target = time.time(), self.unproven(restore)
        if target.exists():
            raise Refused(f"an unfinished restore is there: look at {target.name} and move it away first")
        # output into files, so that nothing of it can reach our stdout, which is the connection
        done = subprocess.run([sys.executable, "-B", tool, "restore", str(self.set), str(target)], stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.timed("restore", t0)
        if done.returncode:
            raise Refused(f"backup_data.py restore did not pass (exit {done.returncode}); nothing was put in place, its folder is {target.name}")
        return json.loads(done.stdout)


def serve() -> int:
    os.umask(0o077)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)                       # a stray print must not get into the connection
    out.write(MAGIC)
    out.flush()
    r = Receiver(sys.stdin.buffer, out, int(os.environ.get("SEND_CHANGES_SILENCE", SILENCE)))
    try:
        r.run()
        return 0
    except Busy:
        with contextlib.suppress(OSError, Lost):
            r.put({"t": "busy"})
        return 3
    except (Lost, BrokenPipeError):
        return 3
    except Exception as exc:  # noqa: BLE001 - every other failure is told, never only a cut connection
        if isinstance(exc, Refused):
            why = str(exc)
        elif isinstance(exc, OSError):
            why = f"{type(exc).__name__}: {os.strerror(exc.errno or errno.EIO)}"      # str(exc) would show a file name
        else:
            why = type(exc).__name__
        with contextlib.suppress(OSError, Lost):
            r.put({"t": "refused", "why": why})
        return 1


# ---------------------------------------------------------------- this side
class Link:
    """One started connection: paced writing, and an end to one that hardly moves."""

    def __init__(self, command: list, rate: int, window: float, least: int):
        self.p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, start_new_session=True)
        self.rate, self.sent, self.writing, self.slow_end = rate, 0, False, False
        self.t0, self.over = time.time(), threading.Event()
        self.least = min(least, int(rate * window / 3)) if rate else least
        threading.Thread(target=self.watch, args=(window,), daemon=True).start()
        seen, late = b"", threading.Timer(90, self.p.kill)
        late.start()
        try:
            while not seen.endswith(MAGIC):              # a login text of the other Mac may come first
                c = self.p.stdout.read(1)
                if not c or len(seen) > 65536:
                    self.close()
                    raise NoStart("the other side did not start")
                seen += c
        finally:
            late.cancel()

    def watch(self, window: float) -> None:
        before, slow = 0, 0
        while not self.over.wait(window):
            busy, now = self.writing, self.sent
            slow = slow + 1 if busy and now - before < self.least else 0
            before = now
            if slow >= 2:
                self.slow_end = True
                self.p.kill()
                return

    def put(self, head: dict, body: bytes = b"") -> None:
        data = memoryview(packed(head, body))
        self.writing = True
        try:
            for i in range(0, len(data), 65536):
                piece = data[i:i + 65536]
                self.p.stdin.write(piece)
                self.p.stdin.flush()
                self.sent += len(piece)
                if self.rate:
                    self.t0 = max(self.t0, time.time() - 1)          # a pause is not caught up with a burst
                    self.t0 += len(piece) / self.rate
                    time.sleep(max(0, self.t0 - time.time()))
        except OSError as exc:
            self.refusal()
            raise Lost("connection ended") from exc
        finally:
            self.writing = False

    def refusal(self) -> None:
        """The other side may have said why before it ended."""
        try:
            while True:
                self.answer()
        except (Lost, OSError, struct.error):
            return

    def answer(self, *kinds: str) -> tuple[dict, bytes]:
        head, body = get(self.p.stdout)
        if head["t"] == "refused":
            raise Refused("the other side stopped: " + head["why"])
        if head["t"] == "busy":
            raise Busy("an earlier run is still at work there")
        if kinds and head["t"] not in kinds:
            raise Refused("damaged message")
        return head, body

    def close(self) -> None:
        self.over.set()
        for f in (self.p.stdin, self.p.stdout):
            with contextlib.suppress(OSError):
                f.close()
        try:
            self.p.wait(5)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()


def send_big(link: Link, path: Path) -> int:
    with ThreadPoolExecutor(1) as pool:
        ours = pool.submit(block_list, path)
        head, there = link.answer("blocks")
        old = there if head["same"] else link.answer("old")[1]
        ours = ours.result()
    D = DIGEST
    elsewhere = {old[i:i + D]: i // D for i in range(0, len(old), D)}
    numbers, moves, body, count = [], [], bytearray(), 0
    with path.open("rb") as f:
        for b in range(len(ours) // D):
            mine = ours[b * D:b * D + D]
            if there[b * D:b * D + D] == mine:
                continue
            if mine in elsewhere:
                moves.append((b, elsewhere[mine]))
            else:
                f.seek(b * BLOCK)
                body += f.read(BLOCK)
                numbers.append(b)
                count += 1
            if len(body) >= FRAME or len(moves) >= 20000:
                link.put({"t": "b", "n": numbers, "m": moves}, bytes(body))
                numbers, moves, body = [], [], bytearray()
        if numbers or moves:
            link.put({"t": "b", "n": numbers, "m": moves}, bytes(body))
    return count


def once(a, raw: bytes, patterns: list, files: list, link: Link, say) -> dict:
    link.put({"t": "hello", "name": a.set.name, "use": a.use, "old": a.old, "root": a.root, "restore": a.restore, "tool": a.tool, "leave_out": patterns,
              "keep_free": int(a.keep_free * 1e9), "looks": [(s.st_mode, s.st_mtime_ns) for s in ((a.set / f["path"]).stat() for f in files)]}, raw)
    head, _ = link.answer("want", "done")
    if head["t"] == "done":
        return {**head, "files": 0, "blocks": 0, "cloned": 0}
    wanted, blocks = head["files"], 0
    say(f"equal there: {len(files) - len(wanted)}, to send: {len(wanted)} file(s); {head['times']}")
    for k in wanted:
        path = a.set / files[k]["path"]
        if files[k]["bytes"] >= BIG:
            blocks += send_big(link, path)
        else:
            with path.open("rb") as f:
                for piece in iter(lambda: f.read(FRAME), b""):
                    link.put({"t": "d"}, piece)
        link.put({"t": "end", "k": k})
    say(f"sent {link.sent / 1e6:.1f} MB; the other side is proving it now")
    return {**link.answer("done")[0], "files": len(wanted), "blocks": blocks, "cloned": head["cloned"]}


def cable_there(a) -> bool:
    """Does the ssh of the other Mac answer over the cable's own interface?"""
    try:
        with socket.socket() as s:
            s.setsockopt(socket.IPPROTO_IP, 25, socket.if_nametoindex(a.cable_if))      # 25 = IP_BOUND_IF
            s.settimeout(3)
            s.connect((a.cable_host, 22))
            return True
    except OSError:
        return False


def connection(a) -> tuple[list, int, str]:
    if a.via:
        return shlex.split(a.via), int(a.rate * 1000), "test pipe"
    cable = bool(a.cable_host and a.cable_if) and cable_there(a)
    ssh = ["ssh", "-F", "/dev/null", "-T", "-i", a.key]
    for x in ("IdentitiesOnly=yes", "IdentityAgent=none", "BatchMode=yes", "StrictHostKeyChecking=yes", f"UserKnownHostsFile={a.known_hosts}",
              "GlobalKnownHostsFile=/dev/null", f"HostKeyAlias={a.wifi_host}", "ConnectTimeout=15", "ServerAliveInterval=15", "ServerAliveCountMax=8"):
        ssh += ["-o", x]
    if cable:
        ssh += ["-B", a.cable_if]
    ssh += [f"{a.user}@{a.cable_host if cable else a.wifi_host}", f"{shlex.quote(a.python)} -B {shlex.quote(a.program)} serve"]
    return ssh, 0 if cable else int(a.rate * 1000), "cable" if cable else f"Wi-Fi at {a.rate:.0f} KB/s"


def still_the_last_word(a, manifest: dict) -> None:
    """For the last run: the app is stopped, and nothing of its data was written, added or taken away after this backup began.
    What a backup passes over is decided by backup_data.py itself, so that both always mean the same files."""
    with socket.socket() as s:
        s.settimeout(2)
        if s.connect_ex(("127.0.0.1", a.app_port)) == 0:
            raise Refused("the app still runs; the last run is made after it is stopped and a new backup is finished")
    try:
        began = datetime.datetime.strptime(a.set.name, "data-%Y%m%d-%H%M%S-%f").timestamp()
    except ValueError as exc:
        raise Refused("the name of the set is not one of backup_data.py") from exc
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import backup_data
    except ImportError as exc:
        raise Refused("the last run needs backup_data.py and backup_db.py beside this program") from exc
    source, again = Path(manifest["source"]), "make a new backup first"
    if not source.is_dir() or not all((source / rel).is_file() for rel in manifest["databases"]):
        raise Refused("the data folder this backup was made from is not there, so nobody can say that the backup is still the newest")
    named = {f["path"] for f in manifest["files"]}
    passed_over = {x["path"] for x in manifest.get("not_backed_up", [])}
    there = set()
    for databases in (True, False):
        for p in backup_data._to_copy(source, databases=databases):
            rel = p.relative_to(source).as_posix()
            if rel in passed_over or hit_by(rel, a.leave_out):
                continue
            there.add(rel)
            looks = p.stat()
            if rel not in named or max(looks.st_mtime, looks.st_ctime) > began:
                raise Refused(f"the data was written after this backup began: {again}")
    if named - there:
        raise Refused(f"files of the data were taken away after this backup began: {again}")
    for rel in manifest["databases"]:
        wal = source / (rel + "-wal")
        if wal.is_file() and wal.stat().st_size and wal.stat().st_mtime > began:
            raise Refused(f"the data was written after this backup began: {again}")


def send(a) -> int:
    def say(text: str) -> None:
        print(time.strftime("%H:%M:%S "), text, sep="", flush=True)
    raw = (a.set / MANIFEST).read_bytes() if (a.set / MANIFEST).is_file() else b""
    patterns = a.leave_out
    manifest, _, left = leave_out(read_manifest(raw), patterns)
    files = manifest["files"]
    for line, (_, n, size) in enumerate(left, 1):          # by number: a line can hold a client's name
        say(f"left out by line {line} of the list: {n} file(s), {size / 1e6:.1f} MB")
    for k, f in enumerate(files):
        p = a.set / f["path"]
        if not p.is_file() or p.stat().st_size != f["bytes"]:
            raise Refused(f"the set here is not whole: {called(files, k)}")
    if a.use == "last":
        still_the_last_word(a, manifest)
    t0, total, no_start = time.time(), 0, 0
    for attempt in range(1, a.tries + 1):
        command, rate, how = connection(a)
        say(f"try {attempt}, {how}")
        link = None
        try:
            link = Link(command, rate, a.window, a.least)
            no_start = 0
            r = once(a, raw, patterns, files, link, say)
            total += link.sent
            r.update(tries=attempt, bytes_sent=total, seconds=round(time.time() - t0, 1), of_bytes=sum(f["bytes"] for f in files),
                     left_out=[sum(x[1] for x in left), sum(x[2] for x in left)])
            if a.use == "last":
                try:
                    still_the_last_word(a, manifest)
                except Refused as exc:
                    raise Refused(f"while the set was on its way: {exc}. The set and the data now on the other Mac must NOT be used") from exc
            say("DONE " + json.dumps({k: v for k, v in r.items() if k != "t"}))
            return 0
        except Lost as exc:
            total += link.sent if link else 0
            no_start = no_start + 1 if isinstance(exc, NoStart) else 0
            if no_start >= a.no_start:
                raise Refused("the other Mac cannot be reached, or does not accept the key") from exc
            say(f"{'too slow' if link and link.slow_end else exc}; trying again")
        finally:
            if link:
                link.close()
        time.sleep(a.pause)
    raise Refused("gave up; start again and it goes on where it stopped")


def private(p: argparse.ArgumentParser, s: argparse.ArgumentParser, argv: list) -> list:
    """What the private file says: the leave-out list, and values for arguments that are not given."""
    first = argparse.ArgumentParser(add_help=False)
    first.add_argument("--private", type=Path, default=Path(__file__).resolve().with_name("send_changes.local.json"))
    path = first.parse_known_args(argv)[0].private
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
        patterns = said.pop("leave_out")
        assert isinstance(patterns, list)
    except (OSError, ValueError, KeyError, AttributeError, AssertionError):
        p.error('the private file is missing or has no "leave_out" list; an empty list sends everything')
    known = {x.dest for x in s._actions} - {"help", "set", "private", "use"}
    if set(said) - known:
        p.error("the private file holds a value that is no argument of this program")
    s.set_defaults(**said)
    for x in s._actions:
        x.required = x.required and x.dest not in said
    return patterns


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    s = sub.add_parser("send")
    s.add_argument("set", type=lambda x: Path(x).resolve())
    s.add_argument("--use", choices=("before", "last"), required=True)
    for name in ("old", "root"):
        s.add_argument("--" + name, required=True, help="full path on the other Mac")
    for name in ("restore", "tool", "cable-host", "cable-if", "wifi-host", "user", "key", "known-hosts", "program"):
        s.add_argument("--" + name, default="")
    s.add_argument("--python", default="/usr/bin/python3")
    s.add_argument("--via", default="", help="for tests: a command in place of ssh")
    s.add_argument("--rate", type=float, default=None, help="KB/s over Wi-Fi (600); 0 = no limit")
    s.add_argument("--keep-free", type=float, default=60, help="GB that must stay free on the other Mac")
    s.add_argument("--app-port", type=int, default=8000)
    s.add_argument("--tries", type=int, default=1000)
    s.add_argument("--no-start", type=int, default=100, help="connections in a row without a first word, then stop")
    s.add_argument("--pause", type=float, default=5)
    s.add_argument("--window", type=float, default=15)
    s.add_argument("--least", type=int, default=1_500_000, help="bytes per window; two slower windows end the connection")
    s.add_argument("--private", help="JSON: leave_out (list), and any argument by its name with _; default: send_changes.local.json beside this")
    argv = sys.argv[1:] if argv is None else argv
    patterns = private(p, s, argv) if argv[:1] == ["send"] and not {"-h", "--help"} & set(argv) else []
    a = p.parse_args(argv)
    a.leave_out = patterns
    if a.cmd == "serve":
        return serve()
    a.rate = (0 if a.via else 600) if a.rate is None else a.rate
    if bool(a.restore) != bool(a.tool):
        p.error("--restore and --tool go together")
    if not a.via and not all((a.wifi_host, a.user, a.key, a.known_hosts, a.program)):
        p.error("ssh needs --wifi-host --user --key --known-hosts --program")
    try:
        return send(a)
    except Refused as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:              # its own text would show a file name
        print(f"STOPPED: {type(exc).__name__}: {os.strerror(exc.errno or errno.EIO)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
