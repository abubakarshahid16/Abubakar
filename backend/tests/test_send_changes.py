"""A backup set reaches another Mac by its changes only. Invented data; both sides run here, joined by a pipe, no ssh."""
import hashlib
import json
import os
import random
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
PROG, TOOL = SCRIPTS / "send_changes.py", SCRIPTS / "backup_data.py"
M = 1 << 20
# stands in for a bad connection: passes stdin on, and on its first start(s) cuts, damages or slows it after N bytes
BAD = r'''
import os,subprocess,sys,time
kind,n,times,flag=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]),sys.argv[4]
p=subprocess.Popen(sys.argv[5:],stdin=subprocess.PIPE)
c=int(open(flag).read()) if os.path.exists(flag) else 0
open(flag,"w").write(str(c+1)); on=c<times; seen=0
while True:
    d=os.read(0,65536)
    if not d: break
    if on and seen+len(d)>n:
        if kind=="cut": p.stdin.write(d[:max(0,n-seen)]); p.stdin.flush(); p.stdin.close(); p.wait(); sys.exit(255)
        if kind=="flip": d=bytearray(d); d[n-seen]^=255; d=bytes(d); on=False
        if kind=="slow": time.sleep(0.4)
    seen+=len(d)
    try: p.stdin.write(d); p.stdin.flush()
    except OSError: break
p.stdin.close(); sys.exit(p.wait())
'''


def tree(folder):
    return {p.relative_to(folder).as_posix(): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns, p.stat().st_mode)
            for p in Path(folder).rglob("*") if p.is_file()}


class T(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="send-changes-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.d)
        self.rnd = random.Random(7)
        self.data, self.here, self.there = self.d / "app/data", self.d / "here", self.d / "there"
        for p in (self.data / "uploads", self.data / "inbox", self.here, self.there):
            p.mkdir(parents=True)
        c = sqlite3.connect(self.data / "rag_intelligence.sqlite")
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("CREATE TABLE documents(id INTEGER PRIMARY KEY, b BLOB)")
        c.executemany("INSERT INTO documents(b) VALUES(?)", ((self.rnd.randbytes(3500),) for _ in range(2600)))
        c.commit()
        c.close()
        for k in range(30):
            (self.data / f"uploads/p{k}.pdf").write_bytes(self.rnd.randbytes(20000 + k))
        (self.data / "uploads/empty").write_bytes(b"")
        (self.data / "big.bin").write_bytes(self.rnd.randbytes(12 * M))
        self.first = self.backup()
        self.old = self.there / "earlier"            # a copy made by hand: no manifest
        shutil.copytree(self.first, self.old)
        (self.old / "MANIFEST.json").unlink()
        self.before = tree(self.old)

    def backup(self):
        out = subprocess.run([sys.executable, "-B", TOOL, "backup", self.data, self.here], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        return Path(out.stdout.strip())

    def change_db(self, n=40):
        c = sqlite3.connect(self.data / "rag_intelligence.sqlite")
        for k in range(n):
            c.execute("UPDATE documents SET b=? WHERE id=?", (self.rnd.randbytes(3500), k * 101 + 1))
        c.executemany("INSERT INTO documents(b) VALUES(?)", ((self.rnd.randbytes(3500),) for _ in range(100)))
        c.commit()
        c.close()

    def send(self, s, *more, use="before", old=None, bad=None, restore=True, keep="0", out=()):
        (self.d / "private.json").write_text(json.dumps({"leave_out": list(out), "pause": 0.1, "app_port": 1}))
        via = [sys.executable, "-B", str(PROG), "serve"]
        if bad:
            (self.d / "bad.py").write_text(BAD)
            via = [sys.executable, str(self.d / "bad.py"), *map(str, bad), str(self.d / "flag"), *via]
        a = [sys.executable, "-B", PROG, "send", s, "--use", use, "--old", old or self.old, "--root", self.there, "--via", shlex.join(via),
             "--private", self.d / "private.json", "--keep-free", keep, *more]
        if restore:
            a += ["--restore", self.there / f"restored-{s.name}", "--tool", TOOL]
        r = subprocess.run(list(map(str, a)), capture_output=True, text=True, timeout=120)
        r.done = json.loads(r.stdout.split("DONE ")[1].splitlines()[0]) if "DONE " in r.stdout else None
        return r

    def good(self, r, s, restore=True):
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(tree(self.there / s.name).keys(), tree(s).keys())
        a, b = tree(self.there / s.name), tree(s)
        a.pop("MANIFEST.json"), b.pop("MANIFEST.json")
        self.assertEqual(a, b)                                       # content, time and rights
        if restore:
            self.assertEqual({k: v[0] for k, v in tree(self.there / f"restored-{s.name}").items()}, {k: v[0] for k, v in b.items()})
        self.assertEqual(tree(self.old), self.before)                # the earlier copy is untouched
        self.assertFalse(list(self.there.glob("arriving-*")) + list(self.there.glob("*.unproven")))

    def nothing(self, r, s, why):
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(why, r.stderr)
        self.assertFalse((self.there / s.name).exists() or (self.there / f"restored-{s.name}").exists())
        self.assertEqual(tree(self.old), self.before)

    def test_new_changed_removed_and_second_run(self):
        self.change_db()
        (self.data / "uploads/new.pdf").write_bytes(self.rnd.randbytes(50000))
        (self.data / "uploads/p3.pdf").write_bytes(self.rnd.randbytes(20003))        # same size, other content
        (self.data / "uploads/p4.pdf").unlink()
        shutil.copy(self.data / "uploads/p5.pdf", self.data / "inbox/other name é.pdf")   # known content, new name
        for n in ("a", "b"):
            (self.data / f"inbox/{n}.bin").write_bytes(b"x" * 9 * M)                   # new twice: travels once
        s = self.backup()
        r = self.send(s)
        self.good(r, s)
        self.assertEqual(r.done["files"], 4)
        self.assertLess(r.done["bytes_sent"], 4 * M)                                   # the database is about 11 MB
        self.assertEqual(r.done["restored"]["documents"], 2700)
        self.assertNotIn("p3", r.stdout + r.stderr)
        again = self.send(s)
        self.assertEqual((again.returncode, again.done["already"], again.done["files"]), (0, True, 0), again.stderr)
        self.assertLess(again.done["bytes_sent"], 20000)
        self.change_db(3)                                                              # "last" stands on the result of "before"
        final = self.backup()
        self.nothing(self.send(final, use="last"), final, "needs the result of the run before")
        r = self.send(final, use="last", old=self.there / s.name)
        self.good(r, final)
        self.assertLess(r.done["bytes_sent"], 2 * M)

    def test_big_file_grown_shrunk_moved(self):
        base = (self.data / "big.bin").read_bytes()
        cases = {"grown": base + self.rnd.randbytes(2 * M + 77), "shrunk": base[:9 * M + 5], "small now": base[:5 * M],
                 "moved": base[4 * M:8 * M] + base[:4 * M] + base[8 * M:], "shifted": b"!" + base, "one byte": base[:7 * M] + b"?" + base[7 * M + 1:]}
        most = {"grown": 2.3 * M, "shrunk": 0.2 * M, "small now": 5.3 * M, "moved": 0.2 * M, "shifted": 12.5 * M, "one byte": 0.2 * M}
        for name, content in cases.items():
            print(name)  # pytest shows it when it fails; a subTest is counted as one more run by GitHub's count
            (self.data / "big.bin").write_bytes(content)
            s = self.backup()
            r = self.send(s, restore=False)
            self.good(r, s, restore=False)
            self.assertLess(r.done["bytes_sent"], most[name])

    def test_cut_connection_goes_on(self):
        (self.data / "big.bin").write_bytes(self.rnd.randbytes(12 * M))
        self.change_db()
        s = self.backup()
        r = self.send(s, "--tries", "1", bad=("cut", 6 * M, 1))
        self.nothing(r, s, "gave up")
        self.assertTrue(list(self.there.glob("arriving-*")))
        r = self.send(s)
        self.good(r, s)
        self.assertLess(r.done["bytes_sent"], 8.5 * M)                 # about 13 in all: the first 6 are not sent again
        shutil.rmtree(self.there / s.name)
        shutil.rmtree(self.there / f"restored-{s.name}")
        (self.d / "flag").unlink()
        r = self.send(s, bad=("cut", 3 * M, 3))                        # three cuts in one run, each connection carries 3 MB
        self.good(r, s)
        self.assertEqual(r.done["tries"], 4)

    def test_slow_connection_is_made_anew(self):
        (self.data / "big.bin").write_bytes(self.rnd.randbytes(12 * M))
        s = self.backup()
        r = self.send(s, "--window", "0.5", "--least", "1000000", bad=("slow", 5 * M, 1), restore=False)
        self.good(r, s, restore=False)
        self.assertIn("too slow", r.stdout)

    def test_pace(self):
        (self.data / "uploads/n.bin").write_bytes(self.rnd.randbytes(3 * M // 2))
        s = self.backup()
        t = time.time()
        r = self.send(s, "--rate", "1000", restore=False)
        self.good(r, s, restore=False)
        self.assertGreater(time.time() - t, 1.2)

    def test_wrong_block_and_wrong_source(self):
        (self.data / "big.bin").write_bytes(self.rnd.randbytes(12 * M))
        s = self.backup()
        self.nothing(self.send(s, bad=("flip", 5 * M, 1)), s, "does not match its SHA-256")
        r = self.send(s)                                               # the next run repairs it
        self.good(r, s)
        (self.data / "uploads/z.pdf").write_bytes(self.rnd.randbytes(9000))
        s = self.backup()
        (s / "uploads/z.pdf").write_bytes(self.rnd.randbytes(9000))    # the finished set was damaged afterwards
        self.nothing(self.send(s), s, "does not match its SHA-256")

    def test_damaged_unfinished_copy_and_restore(self):
        self.change_db()
        s = self.backup()
        self.nothing(self.send(s, "--tries", "1", bad=("cut", 200000, 1)), s, "gave up")
        p = next(self.there.glob("arriving-*/set/uploads/p7.pdf"))
        p.write_bytes(b"spoilt")
        self.nothing(self.send(s), s, "do not match the manifest")
        self.good(self.send(s), s)
        self.change_db()
        s = self.backup()
        m = json.loads((s / "MANIFEST.json").read_text())
        m["databases"]["rag_intelligence.sqlite"]["documents"] += 1                # every checksum fits, the row count does not
        (s / "MANIFEST.json").write_text(json.dumps(m))
        self.nothing(self.send(s), s, "restore did not pass")

    def test_refusals_before_the_start(self):
        self.change_db()
        s = self.backup()
        self.nothing(self.send(s, keep="999999"), s, "not enough space")
        self.assertFalse(list(self.there.glob("arriving-*/set/*")))
        self.assertIn("nothing was written", self.send(s, keep="999999").stderr)
        with socket.socket() as app:
            app.bind(("127.0.0.1", 0))
            app.listen()
            self.nothing(self.send(s, "--app-port", app.getsockname()[1], use="last", old=self.first), s, "the app still runs")
        self.change_db(1)
        self.nothing(self.send(s, use="last"), s, "written after this backup began")
        live = self.there / "backend/data"
        live.parent.mkdir()
        self.nothing(self.send(s, "--restore", live, "--tool", TOOL, restore=False), s, "live data folder")
        for bad in ("../x", "/etc/x", "a//b"):
            m = json.loads((s / "MANIFEST.json").read_text())
            m["files"][0]["path"] = bad
            (s / "MANIFEST.json").write_text(json.dumps(m))
            self.nothing(self.send(s), s, "is not one that backup_data.py wrote")

    def test_last_refuses_whatever_was_written_after_the_backup(self):
        (self.data / "aside").mkdir()
        (self.data / "aside/log.txt").write_bytes(b"1")
        s = self.backup()
        (self.data / "aside/log.txt").write_bytes(b"2")                # left out, so it may change
        (self.data / "uploads/later.pdf").write_bytes(b"new")
        self.nothing(self.send(s, use="last", old=self.first, out=["aside"]), s, "written after this backup began")
        (self.data / "uploads/later.pdf").unlink()
        (self.data / "uploads/p9.pdf").rename(self.d / "p9")
        self.nothing(self.send(s, use="last", old=self.first, out=["aside"]), s, "taken away after this backup began")
        (self.data / "uploads/p9.pdf").write_bytes((self.d / "p9").read_bytes())
        self.nothing(self.send(s, use="last", old=self.first, out=["aside"]), s, "written after this backup began")
        self.data.rename(self.d / "app/moved")
        self.nothing(self.send(s, use="last", old=self.first, out=["aside"]), s, "is not there, so nobody can say")

    def test_last_refuses_a_write_while_the_set_is_on_its_way(self):
        s = self.backup()
        (self.d / "writer.py").write_text(f"""import subprocess,sys
open({str(self.data / 'uploads/late.pdf')!r},"wb").write(b"late")
sys.exit(subprocess.run([sys.executable,"-B",{str(PROG)!r},"serve"]).returncode)""")
        r = self.send(s, "--via", shlex.join([sys.executable, str(self.d / "writer.py")]), use="last", old=self.first)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("must NOT be used", r.stderr)
        self.assertNotIn("DONE", r.stdout)

    def test_a_receiver_that_hears_nothing_more_ends_and_gives_the_set_free(self):
        (self.data / "big.bin").write_bytes(self.rnd.randbytes(12 * M))
        s = self.backup()
        self.nothing(self.send(s, "--tries", "1", bad=("cut", 5 * M, 1)), s, "gave up")
        work = next(self.there.glob("arriving-*"))
        # stands in for a receiver whose sender vanished without a word: its input stays open and silent
        hold = "import fcntl,os,sys,time; f=open(sys.argv[1],'w'); fcntl.flock(f,fcntl.LOCK_EX); print('held',flush=True); time.sleep(2)"
        with subprocess.Popen([sys.executable, "-c", hold, work / "lock"], stdout=subprocess.PIPE, text=True) as other:
            self.assertEqual(other.stdout.readline(), "held\n")
            self.good(self.send(s), s)                                 # it waits, then goes on
        env = {**os.environ, "SEND_CHANGES_SILENCE": "1"}
        shutil.rmtree(self.there / s.name)
        shutil.rmtree(self.there / f"restored-{s.name}")
        work.mkdir()
        with subprocess.Popen([sys.executable, "-c", hold.replace("sleep(2)", "sleep(60)"), work / "lock"], stdout=subprocess.PIPE, text=True) as other:
            other.stdout.readline()
            r = self.send(s, "--tries", "2", "--via", shlex.join(["env", "SEND_CHANGES_SILENCE=1", sys.executable, "-B", str(PROG), "serve"]))
            other.kill()
        self.nothing(r, s, "gave up")                                  # not a refusal: it is tried again
        self.assertEqual(r.stdout.count("still at work there; trying again"), 2)
        with subprocess.Popen([sys.executable, "-B", PROG, "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env) as silent:
            t = time.time()
            self.assertEqual(silent.wait(20), 3)
            self.assertLess(time.time() - t, 15)

    def test_no_file_name_in_an_error(self):
        s = self.backup()
        (s / "uploads/p2.pdf").chmod(0)
        if os.access(s / "uploads/p2.pdf", os.R_OK):                    # root reads everything: a folder in its place fails for all
            (s / "uploads/p2.pdf").unlink()
            (s / "uploads/p2.pdf").symlink_to("p2.pdf")
        (self.old / "uploads/p2.pdf").write_bytes(b"other")
        self.before = tree(self.old)
        r = self.send(s)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("p2", r.stdout + r.stderr)
        self.assertIn("STOPPED", r.stderr)

    def test_a_key_that_is_not_accepted_ends(self):
        s = self.backup()
        self.nothing(self.send(s, "--no-start", "3", "--via", shlex.join([sys.executable, "-c", "raise SystemExit(255)"])), s, "does not accept the key")

    def test_left_out_files_are_named_and_never_made(self):
        for name in ("drop-in/a.pdf", "drop-in/deep/b.pdf", "host/state.json", "notes.txt", "x.lock"):
            (self.data / name).parent.mkdir(parents=True, exist_ok=True)
            (self.data / name).write_bytes(self.rnd.randbytes(9000))
        c = sqlite3.connect(self.data / "old.sqlite.kept")
        c.execute("CREATE TABLE t(a)")
        c.commit()
        c.close()
        self.change_db()
        s = self.backup()
        gone = {"drop-in/a.pdf", "drop-in/deep/b.pdf", "host/state.json", "x.lock", "old.sqlite.kept"}
        out = ["drop-in", "host/", "*.lock", "old.sqlite.*", "matches-nothing"]
        r = self.send(s, out=out)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("left out by line 1 of the list: 2 file(s), 0.0 MB", r.stdout)
        self.assertIn("left out by line 5 of the list: 0 file(s)", r.stdout)
        self.assertNotIn("drop-in", r.stdout + r.stderr)               # a line of the list can hold a client's name
        self.assertEqual(r.done["left_out"][0], 5)
        whole = set(tree(s)) - {"MANIFEST.json"}
        for folder in (self.there / s.name, self.there / f"restored-{s.name}"):
            self.assertEqual(set(tree(folder)) - {"MANIFEST.json"}, whole - gone)
            self.assertFalse((folder / "drop-in").exists() or (folder / "host").exists())
        m = json.loads((self.there / s.name / "MANIFEST.json").read_text())
        self.assertEqual({f["path"] for f in m["left_out"]}, gone)     # there and equal, or named; nothing third
        self.assertEqual({f["path"] for f in m["files"]}, whole - gone)
        self.assertEqual(list(m["databases"]), ["rag_intelligence.sqlite"])
        self.assertTrue(self.send(s, out=out).done["already"])
        (self.there / s.name / "x.lock").write_bytes(b"")              # a third thing is noticed
        self.assertIn("does not name", self.send(s, out=out).stderr)

    def test_what_must_always_go_cannot_be_left_out(self):
        for name in ("page_images", "technical_query_mail", "query_returns"):
            (self.data / name / "deep").mkdir(parents=True)
            (self.data / name / "deep/f.lock").write_bytes(b"1")
        s = self.backup()
        for pattern in ("*", "rag_*", "*.sqlite", "rag_intelligence.sqlite", "uploads", "upload?/", "uploads/p1.pdf", "page_images",
                        "*.lock", "technical_query_mail/deep", "query_*", "[q]uery_returns"):
            print(pattern)  # pytest shows it when it fails; a subTest is counted as one more run by GitHub's count
            self.nothing(self.send(s, out=[pattern]), s, "which must always go")
        for pattern in ("/uploads", "../x", "", " / "):
            print(pattern)  # pytest shows it when it fails; a subTest is counted as one more run by GitHub's count
            self.nothing(self.send(s, out=[pattern]), s, "not a path inside the data folder")
        r = self.send(s, "--private", self.d / "not-there.json")
        self.assertEqual(r.returncode, 2)
        self.assertIn("private file is missing", r.stderr)


if __name__ == "__main__":
    unittest.main()
