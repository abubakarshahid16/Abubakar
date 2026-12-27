"""The reader of the separate copy (`scripts/library_copy/read.py`): its fence, its pause and its ends. No paper is read here."""

from __future__ import annotations

import importlib.util
import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

FOLDER = Path(__file__).resolve().parents[2] / "scripts" / "library_copy"
_spec = importlib.util.spec_from_file_location("library_copy_read", FOLDER / "read.py")
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)


def _live(tmp_path: Path) -> Path:
    live = tmp_path / "live"
    (live / "backend" / "data").mkdir(parents=True)
    (live / "backend" / "data" / "rag_intelligence.sqlite").write_text("x")
    return live


def test_without_the_fence_it_ends_before_any_work(tmp_path, monkeypatch):
    def no_network(*_a, **_k):
        raise PermissionError

    monkeypatch.setattr(socket, "create_connection", no_network)
    with pytest.raises(SystemExit, match="the live library can be read"):
        R.prove_fence(_live(tmp_path))
    monkeypatch.setattr(socket, "create_connection", lambda *_a, **_k: socket.socket())
    with pytest.raises(SystemExit, match="the network is open"):
        R.prove_fence(_live(tmp_path / "2"))


@pytest.mark.skipif(sys.platform != "darwin", reason="the fence is macOS's own")
def test_the_mac_refuses_network_live_data_settings_and_writes_to_it_and_its_helpers(tmp_path):
    live = _live(tmp_path).resolve()
    (live / "backend" / ".env").write_text("x")
    code = """
import socket, subprocess, sys
from pathlib import Path
live = Path(sys.argv[1])
tries = {"network": lambda: socket.create_connection(("127.0.0.1", 9), timeout=1), "data": lambda: (live / "backend/data/rag_intelligence.sqlite").read_text(),
         "settings": lambda: (live / "backend/.env").read_text(), "write": lambda: (live / "backend/x").write_text("x")}
for name, attempt in tries.items():
    try:
        attempt(); print(name, "ALLOWED")
    except PermissionError:
        print(name, "refused")
if len(sys.argv) == 2:
    subprocess.run([sys.executable, "-c", CODE, sys.argv[1], "helper"])
"""
    code = f"CODE = {code!r}\n{code}"
    done = subprocess.run(["sandbox-exec", "-D", f"LIVE={live}", "-f", str(FOLDER / "fence.sb"), sys.executable, "-c", code, str(live)], capture_output=True, text=True)
    assert done.stdout.split("\n")[:-1] == [f"{x} refused" for x in ("network", "data", "settings", "write")] * 2, done.stderr


def test_it_rests_while_the_file_pause_stands_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda _s, real=time.sleep: real(0.01))
    signs = R.Signs(tmp_path)
    signs.hold()
    (tmp_path / "PAUSE").touch()
    resting = threading.Thread(target=signs.hold)
    resting.start()
    until = time.time() + 5
    while not (tmp_path / "PAUSED").exists() and time.time() < until:
        time.sleep(0.01)
    assert (tmp_path / "PAUSED").exists() and resting.is_alive()
    (tmp_path / "PAUSE").unlink()
    resting.join(5)
    assert not resting.is_alive() and not (tmp_path / "PAUSED").exists()
    assert [json.loads(x)["paused"] for x in (tmp_path / "copyread.log").read_text().splitlines()] == [True, False]


@pytest.fixture()
def worker(monkeypatch):
    from app import helper_process, ingest

    monkeypatch.setattr(R, "KEEP_FREE", 0)  # a test machine may have a small disk
    monkeypatch.setattr(helper_process, "open_all", lambda: None)
    monkeypatch.setattr(ingest, "IngestionWorker", lambda: type("W", (), {"_touch_claim": lambda self, doc: None})())


def _run(tmp_path, monkeypatch, answers, most=10**9):
    seen = []

    def one(path, *_a):
        seen.append(path)
        answer = answers[len(seen) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(R, "read_one", one)
    count = R.read_all([Path(str(n)) for n in range(len(answers))], R.Signs(tmp_path), most)
    return count, len(seen)


def test_one_bad_paper_does_not_end_it_but_ten_in_a_row_do(tmp_path, monkeypatch, worker):
    assert _run(tmp_path, monkeypatch, ["ready", ValueError("x"), None, "failed", "ready"]) == ({"read": 2, "already_there": 1, "failed": 2}, 5)
    assert _run(tmp_path, monkeypatch, ["ready", *["failed"] * 12]) == ({"read": 1, "already_there": 0, "failed": 10}, 11)
    assert _run(tmp_path, monkeypatch, ["ready"] * 5, most=3) == ({"read": 3, "already_there": 0, "failed": 0}, 3)


def test_the_file_stop_and_a_full_disk_end_it(tmp_path, monkeypatch, worker):
    (tmp_path / "STOP").touch()
    assert _run(tmp_path, monkeypatch, ["ready"])[1] == 0
    (tmp_path / "STOP").unlink()
    assert _run(tmp_path, monkeypatch, ["ready"])[1] == 1
    monkeypatch.setattr(R, "KEEP_FREE", 10**30)
    assert _run(tmp_path, monkeypatch, ["ready"])[1] == 0


def test_a_helper_that_imports_the_file_again_reads_nothing():
    """The first try read every paper a second time inside the helper that opens the PDFs."""
    assert (FOLDER / "read.py").read_text(encoding="utf-8").rstrip().endswith("main()")
    assert subprocess.run([sys.executable, "-c", f"import runpy; runpy.run_path({str(FOLDER / 'read.py')!r}, run_name='__mp_main__')"], capture_output=True).returncode == 0


def test_without_a_user_to_upload_as_it_does_not_start(tmp_path, monkeypatch):
    monkeypatch.delenv("COPY_OWNER_ID", raising=False)
    monkeypatch.setenv("LIVE_ROOT", str(tmp_path / "live"))
    monkeypatch.setattr(sys, "argv", ["read.py", str(tmp_path / "copy"), "list"])
    with pytest.raises(SystemExit, match="COPY_OWNER_ID"):
        R.main()


def test_the_file_stop_ends_it_also_while_it_rests(tmp_path):
    signs = R.Signs(tmp_path)
    (tmp_path / "PAUSE").touch()
    (tmp_path / "STOP").touch()
    resting = threading.Thread(target=signs.hold, daemon=True)
    resting.start()
    resting.join(5)
    assert not resting.is_alive() and signs.must_end() == "the file STOP"


def test_a_paper_gets_the_rights_of_its_uploader_with_its_row(tmp_path, monkeypatch):
    from app import db, upload
    from app.config import settings

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "rag_intelligence.sqlite")
    db.reset_connection()
    db.init_db()
    with db.connect() as c:
        c.execute("INSERT INTO users (id, email, display_name, password_hash, created_at) VALUES ('u1', 'a@example.test', 'A', 'x', 'now')")
        c.execute("INSERT INTO roles (id, name, description, kind, created_at) VALUES ('r1', 'invented discipline', 'x', 'discipline', 'now'), ('r0', 'admin', 'x', 'capability', 'now')")
        c.execute("INSERT INTO user_roles (user_id, role_id, granted_at) VALUES ('u1', 'r1', 'now')")
    grants = R.grants_of("u1")
    assert isinstance(grants, upload.UploadGrants) and grants.admin_role_id == "r0" and grants.discipline_role_ids == ["r1"] and grants.actor_user_id == "u1"
    with pytest.raises(SystemExit, match="names no user"):
        R.grants_of("nobody")
    db.reset_connection()


def test_the_role_is_a_standard_unless_the_contract_is_named(monkeypatch):
    monkeypatch.delenv("COPY_ROLE", raising=False)
    assert R.role() == "COMPANY_STANDARD"
    monkeypatch.setenv("COPY_ROLE", "CONTRACT_DOCUMENT")
    assert R.role() == "CONTRACT_DOCUMENT"
    monkeypatch.setenv("COPY_ROLE", "CONTRACT")
    with pytest.raises(SystemExit, match="COPY_ROLE is"):
        R.role()
