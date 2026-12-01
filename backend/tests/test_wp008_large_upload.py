"""Owner order of 2 Dec 2026: a large document uploaded in parts through the normal screen, resumable after a
dropped connection, a page reload or a restart, cancellable; and a document's reading can be stopped and
started again from its checkpoint.

INVENTED files only: every PDF here is built by the test (`pymupdf` or a few literal bytes).
"""

from __future__ import annotations

import hashlib
import io
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pymupdf
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import (
    access,
    db,
    extract,
    ingest,
    job_queue,
    reading_control,
    states,
    upload_sessions,
)
from app.api import uploads as api_uploads
from app.config import settings
from app.db import connect
from app.main import app

NOW = "2026-12-02T00:00:00Z"
PART = 64 * 1024  # small parts so a test file has several


@pytest.fixture(autouse=True)
def isolated_store(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "test.sqlite")
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_REQUIRED)
    monkeypatch.setattr(upload_sessions, "CHUNK_BYTES", PART)
    db.reset_connection()
    db.init_db()
    with connect() as conn:
        for user_id in ("admin_user", "engineer", "engineer2"):
            conn.execute(
                "INSERT INTO users (id,email,display_name,password_hash,created_at) VALUES (?,?,?,?,?)",
                (user_id, f"{user_id}@test.local", user_id, "hash", NOW),
            )
        for rid, name in (
            ("role_admin", "admin"),
            ("role_civil", "Civil"),
            ("role_mech", "Mechanical"),
        ):
            conn.execute(
                "INSERT INTO roles (id,name,description,created_at) VALUES (?,?,?,?)",
                (rid, name, name, NOW),
            )
        for user_id, role in (
            ("admin_user", "role_admin"),
            ("engineer", "role_civil"),
            ("engineer2", "role_civil"),
        ):
            conn.execute(
                "INSERT INTO user_roles (user_id,role_id,granted_at) VALUES (?,?,?)",
                (user_id, role, NOW),
            )
        conn.execute("UPDATE roles SET kind = 'capability' WHERE name = 'admin'")
    access.set_user_resolver(lambda request: request.headers.get("x-test-user"))
    yield
    access.set_user_resolver(None)
    db.reset_connection()


def _pdf(size: int = 3 * PART + 1234, marker: bytes = b"x") -> bytes:
    head = b"%PDF-1.4\n"
    tail = b"\n%%EOF\n"
    return head + marker * (size - len(head) - len(tail)) + tail


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _parts(data: bytes, size: int = PART) -> list[bytes]:
    return [data[i : i + size] for i in range(0, len(data), size)]


def _h(user: str | None) -> dict:
    return {"x-test-user": user} if user else {}


def _start(
    client, user, data, *, sha=None, disciplines=("Civil",), name="invented-spec.pdf"
):
    return client.post(
        "/api/uploads",
        headers=_h(user),
        json={
            "name": name,
            "size": len(data),
            "sha256": sha or _sha(data),
            "disciplines": list(disciplines),
        },
    )


def _put(client, user, upload_id, n, part, *, sha=None):
    return client.put(
        f"/api/uploads/{upload_id}/chunks/{n}",
        content=part,
        headers={
            **_h(user),
            "X-Chunk-Sha256": sha or _sha(part),
            "Content-Type": "application/octet-stream",
        },
    )


def _count(table: str) -> int:
    return connect().execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]


def _folder(upload_id: str) -> Path:
    return upload_sessions.root() / upload_id


# ------------------------------------------------------------------ the upload in parts


def test_resume_after_a_simulated_drop():
    client = TestClient(app)
    data = _pdf()
    parts = _parts(data)
    started = _start(client, "engineer", data)
    assert started.status_code == 200, started.text
    up = started.json()
    assert (
        up["total_chunks"] == len(parts) == 4
        and up["chunk_bytes"] == PART
        and up["received"] == []
    )

    assert _put(client, "engineer", up["id"], 0, parts[0]).status_code == 200
    # The connection drops in the middle of part 1: only half its bytes arrive. Nothing of it is kept.
    dropped = _put(
        client, "engineer", up["id"], 1, parts[1][: PART // 2], sha=_sha(parts[1])
    )
    assert (
        dropped.status_code == 422
        and dropped.json()["detail"]["code"] == "upload_changed"
    )
    assert _put(client, "engineer", up["id"], 3, parts[3]).status_code == 200

    # The page comes back (a reload, a new connection) and asks what arrived.
    seen = client.get(f"/api/uploads/{up['id']}", headers=_h("engineer")).json()
    assert seen["received"] == [0, 3]
    assert seen["received_bytes"] == len(parts[0]) + len(parts[3])
    assert not any(p.name.endswith(".tmp") for p in _folder(up["id"]).iterdir())

    early = client.post(f"/api/uploads/{up['id']}/complete", headers=_h("engineer"))
    assert (
        early.status_code == 409
        and early.json()["detail"]["code"] == "upload_incomplete"
    )
    assert _count("documents") == 0

    for n in (1, 2):
        assert _put(client, "engineer", up["id"], n, parts[n]).status_code == 200
    done = client.post(f"/api/uploads/{up['id']}/complete", headers=_h("engineer"))
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["finished"] is True and body["received_bytes"] == len(data)
    doc = body["result"]["document"]
    assert (
        doc["sha256"] == _sha(data)
        and doc["size_bytes"] == len(data)
        and doc["status"] == "queued"
    )
    assert body["result"]["job_id"]
    stored = settings.upload_dir / f"{_sha(data)}.pdf"
    assert stored.read_bytes() == data
    # The parts are gone; the answer is kept, so a finish repeated after a lost reply gets the same one.
    assert not [p for p in _folder(up["id"]).iterdir() if p.name.startswith("part-")]
    again = client.post(f"/api/uploads/{up['id']}/complete", headers=_h("engineer"))
    assert again.status_code == 200 and again.json()["result"] == body["result"]
    assert _count("documents") == 1


def test_a_part_sent_twice_is_accepted_once():
    client = TestClient(app)
    data = _pdf()
    parts = _parts(data)
    up = _start(client, "engineer", data).json()
    first = _put(client, "engineer", up["id"], 0, parts[0])
    second = _put(client, "engineer", up["id"], 0, parts[0])
    assert first.status_code == second.status_code == 200
    assert first.json()["already_had"] is False and second.json()["already_had"] is True
    assert second.json()["received_count"] == 1
    for n in range(1, len(parts)):
        _put(client, "engineer", up["id"], n, parts[n])
    done = client.post(f"/api/uploads/{up['id']}/complete", headers=_h("engineer"))
    assert done.status_code == 200
    assert (settings.upload_dir / f"{_sha(data)}.pdf").read_bytes() == data


def test_a_part_with_a_wrong_check_code_is_refused_and_not_kept():
    client = TestClient(app)
    data = _pdf()
    parts = _parts(data)
    up = _start(client, "engineer", data).json()
    bad = _put(client, "engineer", up["id"], 1, parts[1], sha=_sha(b"something else"))
    assert bad.status_code == 422
    assert bad.json()["detail"]["code"] == "upload_changed"
    assert "changed" in bad.json()["detail"]["message"]
    assert (
        client.get(f"/api/uploads/{up['id']}", headers=_h("engineer")).json()[
            "received"
        ]
        == []
    )
    assert sorted(p.name for p in _folder(up["id"]).iterdir()) == ["session.json"]
    too_long = _put(client, "engineer", up["id"], 3, parts[3] + b"extra")
    assert too_long.status_code == 422
    out_of_range = _put(client, "engineer", up["id"], 9, parts[0])
    assert out_of_range.status_code == 422


def test_a_wrong_whole_file_check_code_stores_nothing():
    client = TestClient(app)
    data = _pdf()
    up = _start(client, "engineer", data, sha=_sha(b"not this file")).json()
    for n, part in enumerate(_parts(data)):
        assert _put(client, "engineer", up["id"], n, part).status_code == 200
    done = client.post(f"/api/uploads/{up['id']}/complete", headers=_h("engineer"))
    assert done.status_code == 422
    assert done.json()["detail"]["code"] == "upload_changed"
    assert _count("documents") == 0 and _count("jobs") == 0
    assert [p.name for p in settings.upload_dir.iterdir()] == [".partial-uploads"]
    assert not _folder(up["id"]).exists()
    assert (
        client.get(f"/api/uploads/{up['id']}", headers=_h("engineer")).status_code
        == 404
    )


def test_cancel_removes_only_this_uploads_parts():
    client = TestClient(app)
    keep = _pdf(marker=b"k")
    other = _start(client, "engineer", keep).json()
    _put(client, "engineer", other["id"], 0, _parts(keep)[0])
    data = _pdf()
    up = _start(client, "engineer", data).json()
    _put(client, "engineer", up["id"], 0, _parts(data)[0])
    gone = client.delete(f"/api/uploads/{up['id']}", headers=_h("engineer"))
    assert gone.status_code == 200 and gone.json() == {"cancelled": True}
    assert not _folder(up["id"]).exists()
    assert (
        client.get(f"/api/uploads/{up['id']}", headers=_h("engineer")).status_code
        == 404
    )
    assert client.get(f"/api/uploads/{other['id']}", headers=_h("engineer")).json()[
        "received"
    ] == [0]
    assert _count("documents") == 0


def test_a_new_app_instance_sees_the_upload_and_finishes_it():
    data = _pdf()
    parts = _parts(data)
    up = _start(TestClient(app), "engineer", data).json()
    for n in (0, 1):
        _put(TestClient(app), "engineer", up["id"], n, parts[n])
    # The app stopped while a finish was running: its marker is left behind.
    (_folder(up["id"]) / "finishing").write_text("")

    # A new app: nothing carried over in memory. Its startup sweep clears the marker, keeps the parts.
    upload_sessions.sweep(at_startup=True)
    fresh = FastAPI()
    fresh.include_router(api_uploads.router)
    client = TestClient(fresh)
    seen = client.get(f"/api/uploads/{up['id']}", headers=_h("engineer"))
    assert seen.status_code == 200 and seen.json()["received"] == [0, 1]
    for n in (2, 3):
        assert _put(client, "engineer", up["id"], n, parts[n]).status_code == 200
    done = client.post(f"/api/uploads/{up['id']}/complete", headers=_h("engineer"))
    assert done.status_code == 200, done.text
    assert done.json()["result"]["document"]["sha256"] == _sha(data)


def test_an_upload_untouched_for_a_day_is_removed():
    client = TestClient(app)
    data = _pdf()
    old = _start(client, "engineer", data).json()
    _put(client, "engineer", old["id"], 0, _parts(data)[0])
    recent = _start(client, "engineer", _pdf(marker=b"r")).json()
    past = time.time() - upload_sessions.IDLE_SECONDS - 60
    os.utime(_folder(old["id"]) / "session.json", (past, past))
    assert upload_sessions.sweep() == 1
    assert not _folder(old["id"]).exists() and _folder(recent["id"]).exists()


def test_another_person_cannot_see_continue_finish_or_cancel_it():
    client = TestClient(app)
    data = _pdf()
    parts = _parts(data)
    up = _start(client, "engineer", data).json()
    _put(client, "engineer", up["id"], 0, parts[0])
    other = "engineer2"
    assert client.get(f"/api/uploads/{up['id']}", headers=_h(other)).status_code == 404
    assert _put(client, other, up["id"], 1, parts[1]).status_code == 404
    assert (
        client.post(f"/api/uploads/{up['id']}/complete", headers=_h(other)).status_code
        == 404
    )
    assert (
        client.delete(f"/api/uploads/{up['id']}", headers=_h(other)).status_code == 404
    )
    assert client.get(f"/api/uploads/{up['id']}", headers=_h(None)).status_code == 401
    # Unchanged by any of it; an administrator may look.
    assert client.get(f"/api/uploads/{up['id']}", headers=_h("admin_user")).json()[
        "received"
    ] == [0]
    # An id that is not an upload's shape is the same "not found", never a path.
    assert (
        client.get("/api/uploads/..%2F..%2Fetc", headers=_h("engineer")).status_code
        == 404
    )


def _grants(doc_id: str) -> set[tuple]:
    return {
        tuple(r)
        for r in connect().execute(
            "SELECT role_id, permission, granted_by FROM document_role_access WHERE document_id = ?",
            (doc_id,),
        )
    }


def test_grants_are_exactly_the_one_request_uploads():
    client = TestClient(app)
    one = _pdf(marker=b"a")
    single = client.post(
        "/api/documents",
        headers=_h("engineer"),
        data={"disciplines": ["Civil"]},
        files={"file": ("a.pdf", io.BytesIO(one), "application/pdf")},
    )
    assert single.status_code == 200, single.text
    data = _pdf(marker=b"b")
    up = _start(client, "engineer", data).json()
    for n, part in enumerate(_parts(data)):
        _put(client, "engineer", up["id"], n, part)
    parts_doc = client.post(
        f"/api/uploads/{up['id']}/complete", headers=_h("engineer")
    ).json()
    single_grants = _grants(single.json()["document"]["id"])
    parts_grants = _grants(parts_doc["result"]["document"]["id"])
    assert (
        single_grants
        == parts_grants
        == {("role_admin", "read", "engineer"), ("role_civil", "read", "engineer")}
    )


def test_refused_up_front_for_what_the_one_request_upload_refuses(monkeypatch):
    client = TestClient(app)
    data = _pdf()
    assert _start(client, None, data).status_code == 401
    wrong = _start(client, "engineer", data, disciplines=("Mechanical",))
    assert wrong.status_code == 422
    none = _start(client, "engineer", data, disciplines=())
    assert none.status_code == 422
    role = client.post(
        "/api/uploads",
        headers=_h("engineer"),
        json={
            "name": "a.pdf",
            "size": len(data),
            "sha256": _sha(data),
            "disciplines": ["Civil"],
            "document_role": "not_a_role",
        },
    )
    assert role.status_code == 422
    monkeypatch.setattr(settings, "max_upload_mb", 1)
    big = client.post(
        "/api/uploads",
        headers=_h("engineer"),
        json={
            "name": "a.pdf",
            "size": 2 * 1024 * 1024,
            "sha256": _sha(data),
            "disciplines": ["Civil"],
        },
    )
    assert big.status_code == 400 and big.json()["detail"]["code"] == "too_large"
    assert not upload_sessions.root().exists() or not any(
        upload_sessions.root().iterdir()
    )


def test_a_file_that_is_not_a_pdf_is_refused_at_its_first_part():
    client = TestClient(app)
    data = b"MZ" + b"\0" * (2 * PART)
    up = _start(client, "engineer", data).json()
    first = _put(client, "engineer", up["id"], 0, _parts(data)[0])
    assert first.status_code == 400 and first.json()["detail"]["code"] == "not_pdf"
    assert (
        client.get(f"/api/uploads/{up['id']}", headers=_h("engineer")).json()[
            "received"
        ]
        == []
    )


def test_the_routes_are_described_and_grouped():
    spec = app.openapi()
    for path in (
        "/api/uploads",
        "/api/uploads/{upload_id}",
        "/api/uploads/{upload_id}/chunks/{part}",
        "/api/uploads/{upload_id}/complete",
        "/api/documents/{document_id}/stop-reading",
        "/api/documents/{document_id}/read-again",
    ):
        for op in spec["paths"][path].values():
            assert op["tags"] == ["documents"]
            assert "$ref" in str(op["responses"]["200"])


# ------------------------------------------------------------------ 300 MB with bounded memory

_BIG_SCRIPT = textwrap.dedent("""
    import hashlib, os, resource, sys
    from pathlib import Path
    tmp = Path(sys.argv[1]); size_mb = int(sys.argv[2])
    from app import access, db
    from app.config import settings
    from tests import env_isolation  # the suite's own isolation: no developer settings, no network
    env_isolation.isolate(settings)
    env_isolation.install_network_guard()
    os.environ["HEAVY_JOB_LOCK"] = "off"
    settings.data_dir = tmp; settings.upload_dir = tmp / "uploads"; settings.db_path = tmp / "big.sqlite"
    settings.auth_mode = access.AUTH_DISABLED
    db.reset_connection(); db.init_db()
    from app.main import app

    def rss_mb():
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return r / (1024 * 1024) if sys.platform == "darwin" else r / 1024

    # An invented PDF: one page, and one large stream object nothing reads, written in blocks.
    src = tmp / "big.pdf"
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>"]
    block = os.urandom(1024 * 1024)
    digest = hashlib.sha256()
    pos = [0]
    with open(src, "wb") as out:
        def wp(b):
            digest.update(b); out.write(b); pos[0] += len(b)
        offsets = []
        wp(b"%PDF-1.4\\n")
        for i, body in enumerate(objs, 1):
            offsets.append(pos[0]); wp(b"%d 0 obj\\n" % i + body + b"\\nendobj\\n")
        n = size_mb * 1024 * 1024
        offsets.append(pos[0]); wp(b"4 0 obj\\n<< /Length %d >>\\nstream\\n" % n)
        for _ in range(size_mb):
            wp(block)
        wp(b"\\nendstream\\nendobj\\n")
        xref = pos[0]
        wp(b"xref\\n0 5\\n0000000000 65535 f \\n" + b"".join(b"%010d 00000 n \\n" % o for o in offsets))
        wp(b"trailer\\n<< /Size 5 /Root 1 0 R >>\\nstartxref\\n%d\\n%%%%EOF\\n" % xref)
    size = src.stat().st_size
    sha = digest.hexdigest()
    del block
    # The app is called the way a real server calls it: the body arrives in 64 KB pieces read straight from
    # the file, so what is measured is the server's own memory, not a test client's copies of each part.
    import asyncio, json

    def call(method, path, body=b"", headers=None, stream=None):
        sent = {"status": None, "body": b""}
        pieces = iter(stream) if stream is not None else iter([body])
        async def receive():
            piece = next(pieces, None)
            if piece is None:
                return {"type": "http.request", "body": b"", "more_body": False}
            return {"type": "http.request", "body": piece, "more_body": True}
        async def send(message):
            if message["type"] == "http.response.start":
                sent["status"] = message["status"]
            elif message["type"] == "http.response.body":
                sent["body"] += message.get("body", b"")
        hdrs = [(b"host", b"testserver")] + [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
                 "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
                 "root_path": "", "headers": hdrs, "client": ("127.0.0.1", 50000), "server": ("testserver", 80)}
        asyncio.run(app(scope, receive, send))
        return sent["status"], json.loads(sent["body"] or b"null")

    def file_pieces(fh, length, piece=64 * 1024):
        left = length
        while left > 0:
            block = fh.read(min(piece, left))
            if not block:
                return
            left -= len(block)
            yield block

    def part_sha(path, offset, length):
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            fh.seek(offset)
            for block in file_pieces(fh, length):
                h.update(block)
        return h.hexdigest()

    def through_parts(path, size, sha):
        status, up = call("POST", "/api/uploads", json.dumps({"name": path.name, "size": size, "sha256": sha}).encode(),
                          {"content-type": "application/json"})
        assert status == 200, up
        with open(path, "rb") as fh:
            for n in range(up["total_chunks"]):
                length = min(up["chunk_bytes"], size - n * up["chunk_bytes"])
                digest_n = part_sha(path, n * up["chunk_bytes"], length)
                fh.seek(n * up["chunk_bytes"])
                status, r = call("PUT", f"/api/uploads/{up['id']}/chunks/{n}",
                                 headers={"x-chunk-sha256": digest_n, "content-type": "application/octet-stream",
                                          "content-length": str(length)},
                                 stream=file_pieces(fh, length))
                assert status == 200, r
        status, done = call("POST", f"/api/uploads/{up['id']}/complete")
        assert status == 200, done
        return done

    # Warm up on a small invented file through the same path (first-use imports, the database, the PDF
    # reader), so the measure below is what the LARGE file costs.
    small = tmp / "small.pdf"
    small.write_bytes(b"%PDF-1.4\\n" + os.urandom(9 * 1024 * 1024) + b"\\n%%EOF\\n")
    through_parts(small, small.stat().st_size, part_sha(small, 0, small.stat().st_size))
    base = rss_mb()
    answer = through_parts(src, size, sha)
    assert answer["result"]["document"]["size_bytes"] == size
    print(f"SIZE_MB={size / 1048576:.1f} BASE_MB={base:.1f} PEAK_MB={rss_mb():.1f}")
""")


def test_a_300_mb_file_goes_through_the_parts_with_bounded_memory(tmp_path):
    """Measured in a fresh process: its peak resident memory over the whole upload (start, 38 parts of 8 MB,
    finish through the one ingest path) stays within a fixed margin of its size before the upload began,
    far below the file's own 300 MB."""
    run = subprocess.run(
        [sys.executable, "-c", _BIG_SCRIPT, str(tmp_path), "300"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert run.returncode == 0, run.stderr[-2000:]
    line = [x for x in run.stdout.splitlines() if x.startswith("SIZE_MB=")][-1]
    print(line)
    fields = dict(kv.split("=") for kv in line.split())
    assert float(fields["SIZE_MB"]) >= 300
    # Measured 2 Dec 2026: about 7 MB above the warmed-up size for the 300 MB file.
    assert float(fields["PEAK_MB"]) - float(fields["BASE_MB"]) < 64, line


# ------------------------------------------------------------------ stop reading, read again


def _invented_pdf(path: Path, pages: int) -> bytes:
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text(
            (72, 72),
            f"Invented page {i + 1}: the pump casing shall be tested at the stated pressure.",
        )
    doc.save(path)
    doc.close()
    return path.read_bytes()


def _upload_pdf(client, tmp_path, pages=6) -> str:
    data = _invented_pdf(tmp_path / "invented.pdf", pages)
    r = client.post(
        "/api/documents",
        headers=_h("engineer"),
        data={"disciplines": ["Civil"]},
        files={"file": ("invented.pdf", io.BytesIO(data), "application/pdf")},
    )
    assert r.status_code == 200, r.text
    return r.json()["document"]["id"]


def _status(doc_id: str) -> str:
    return (
        connect()
        .execute("SELECT status FROM documents WHERE id = ?", (doc_id,))
        .fetchone()["status"]
    )


def test_stop_reading_and_read_again_by_the_uploader(tmp_path):
    client = TestClient(app)
    doc_id = _upload_pdf(client, tmp_path)
    assert _status(doc_id) == "queued"

    refused = client.post(
        f"/api/documents/{doc_id}/stop-reading", headers=_h("engineer2")
    )
    assert (
        refused.status_code == 403
        and refused.json()["detail"]["code"] == "uploader_only"
    )
    stop = client.post(f"/api/documents/{doc_id}/stop-reading", headers=_h("engineer"))
    assert stop.status_code == 200 and stop.json()["status"] == "stopped"
    assert _status(doc_id) == states.STOPPED
    assert (
        client.get(f"/api/documents/{doc_id}", headers=_h("engineer")).json()["status"]
        == "stopped"
    )
    # Stored, not searchable, and the worker does not pick it up.
    assert (
        settings.upload_dir
        / f"{connect().execute('SELECT sha256 FROM documents').fetchone()[0]}.pdf"
    ).exists()
    assert states.searchable_scope(frozenset({doc_id})) == frozenset()
    assert ingest.IngestionWorker()._next_document() is None
    job = (
        connect()
        .execute("SELECT state FROM jobs WHERE document_id = ?", (doc_id,))
        .fetchone()
    )
    assert job["state"] == job_queue.CANCELLED

    twice = client.post(f"/api/documents/{doc_id}/stop-reading", headers=_h("engineer"))
    assert twice.status_code == 200 and twice.json()["status"] == "stopped"

    again = client.post(f"/api/documents/{doc_id}/read-again", headers=_h("admin_user"))
    assert again.status_code == 200 and again.json()["status"] == "extracting"
    assert _status(doc_id) == states.EXTRACTING
    assert (
        connect()
        .execute("SELECT state FROM jobs WHERE document_id = ?", (doc_id,))
        .fetchone()["state"]
        == "running"
    )
    not_stopped = client.post(
        f"/api/documents/{doc_id}/read-again", headers=_h("engineer")
    )
    assert (
        not_stopped.status_code == 409
        and not_stopped.json()["detail"]["code"] == "reading_not_stoppable"
    )


def test_a_stop_while_the_worker_reads_ends_at_a_checkpoint_and_resumes_there(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "page_batch_size", 2)
    monkeypatch.setattr(settings, "extract_processes", 1)
    client = TestClient(app)
    doc_id = _upload_pdf(client, tmp_path, pages=6)
    worker = ingest.IngestionWorker()
    assert worker._next_document() == doc_id  # the worker holds it

    real_commit = extract._commit_batch
    asked = []

    def commit_then_stop(d, job, batch_no, rows):
        real_commit(d, job, batch_no, rows)
        if not asked:
            asked.append(
                reading_control.stop(d)
            )  # the person presses Stop while page 1-2 are being read

    monkeypatch.setattr(extract, "_commit_batch", commit_then_stop)
    result = worker.process(doc_id)
    assert asked == ["stopping"]  # the worker held it, so the worker wrote the stop
    assert result["stages"][-1] == states.STOPPED
    assert _status(doc_id) == states.STOPPED
    row = (
        connect()
        .execute("SELECT pages_done FROM documents WHERE id = ?", (doc_id,))
        .fetchone()
    )
    assert row["pages_done"] == 2
    worker._release(doc_id)
    monkeypatch.setattr(extract, "_commit_batch", real_commit)

    reading_control.read_again(doc_id)
    resumed = extract.extract_document(doc_id)
    assert (
        resumed["resumed_from_batch"] == 1 and resumed["pages_extracted_this_run"] == 4
    )
    assert resumed["pages_extracted"] == 6 and _status(doc_id) == states.CHUNKING


def test_a_stop_asked_as_the_worker_lets_go_is_never_lost(tmp_path):
    client = TestClient(app)
    doc_id = _upload_pdf(client, tmp_path)
    worker = ingest.IngestionWorker()
    assert worker._next_document() == doc_id
    with connect() as conn:
        conn.execute(
            "UPDATE documents SET status = ? WHERE id = ?",
            (states.PARTIALLY_SEARCHABLE, doc_id),
        )
    assert reading_control.stop(doc_id) == "stopping"
    assert _status(doc_id) == states.PARTIALLY_SEARCHABLE
    worker._release(doc_id)  # the same transaction as the release writes the stop
    assert _status(doc_id) == states.STOPPED


def test_a_document_that_finished_drops_an_old_stop_request(tmp_path):
    client = TestClient(app)
    doc_id = _upload_pdf(client, tmp_path)
    worker = ingest.IngestionWorker()
    assert worker._next_document() == doc_id
    assert reading_control.stop(doc_id) == "stopping"
    with connect() as conn:
        conn.execute(
            "UPDATE documents SET status = ? WHERE id = ?", (states.READY, doc_id)
        )
    worker._release(doc_id)
    row = (
        connect()
        .execute(
            "SELECT status, stop_requested_at FROM documents WHERE id = ?", (doc_id,)
        )
        .fetchone()
    )
    assert row["status"] == states.READY and row["stop_requested_at"] is None
    refused = client.post(
        f"/api/documents/{doc_id}/stop-reading", headers=_h("engineer")
    )
    assert (
        refused.status_code == 409
        and refused.json()["detail"]["code"] == "reading_not_stoppable"
    )


def test_the_state_machine_owns_the_stopped_state():
    assert states.STOPPED in states.ALL_STATES and states.is_terminal(states.STOPPED)
    assert not states.is_answerable(states.STOPPED)
    for s in states.STOPPABLE_STATES:
        assert states.can_transition(s, states.STOPPED)
    assert states.LEGAL_TRANSITIONS[states.STOPPED] == frozenset({states.EXTRACTING})
    for s in (
        states.READY,
        states.FAILED,
        states.STORED_NOT_INDEXED,
        states.NO_SEARCHABLE_CONTENT,
    ):
        assert not states.can_transition(s, states.STOPPED)


# ------------------------------------------------------------------ review round 1 of #2052


def _all_parts(client, user, data):
    up = _start(client, user, data).json()
    for n, part in enumerate(_parts(data)):
        assert _put(client, user, up["id"], n, part).status_code == 200
    return up


CLEAN_GRANTS = {("role_admin", "read", "engineer"), ("role_civil", "read", "engineer")}


def test_a_crash_in_the_grant_step_leaves_no_document_and_a_retry_has_every_grant(
    monkeypatch,
):
    """F1 (#79): the row and its grants commit together, or neither does."""
    from app import access as access_mod

    client = TestClient(app, raise_server_exceptions=False)
    data = _pdf(marker=b"g")
    up = _all_parts(client, "engineer", data)
    real = access_mod.write_upload_grants

    def crash(*args, **kwargs):
        raise RuntimeError("invented crash while granting")

    monkeypatch.setattr(access_mod, "write_upload_grants", crash)
    failed = client.post(f"/api/uploads/{up['id']}/complete", headers=_h("engineer"))
    assert failed.status_code == 500
    assert _count("documents") == 0 and _count("jobs") == 0
    monkeypatch.setattr(access_mod, "write_upload_grants", real)
    done = client.post(f"/api/uploads/{up['id']}/complete", headers=_h("engineer"))
    assert done.status_code == 200, done.text
    doc = done.json()["result"]["document"]
    assert doc is not None and done.json()["result"]["awaiting_grant"] is False
    assert _grants(doc["id"]) == CLEAN_GRANTS


def test_a_crash_after_the_document_is_stored_still_leaves_it_granted(monkeypatch):
    """F1 (#79): the app stops (here: an exception) the moment ingest has stored the document, before anything
    else runs. The document already holds every grant, and the retried finish answers it, never `awaiting_grant`."""
    from app import upload as upload_mod

    client = TestClient(app, raise_server_exceptions=False)
    data = _pdf(marker=b"h")
    up = _all_parts(client, "engineer", data)
    real = upload_mod.ingest

    def stored_then_crash(*args, **kwargs):
        real(*args, **kwargs)
        raise RuntimeError("invented restart right after storing")

    monkeypatch.setattr(upload_mod, "ingest", stored_then_crash)
    assert (
        client.post(
            f"/api/uploads/{up['id']}/complete", headers=_h("engineer")
        ).status_code
        == 500
    )
    doc_id = connect().execute("SELECT id FROM documents").fetchone()["id"]
    assert _grants(doc_id) == CLEAN_GRANTS
    monkeypatch.setattr(upload_mod, "ingest", real)
    again = client.post(f"/api/uploads/{up['id']}/complete", headers=_h("engineer"))
    assert again.status_code == 200, again.text
    assert again.json()["result"]["awaiting_grant"] is False
    assert again.json()["result"]["document"]["id"] == doc_id


def test_the_one_request_upload_has_the_same_protection(monkeypatch):
    from app import access as access_mod

    client = TestClient(app, raise_server_exceptions=False)
    monkeypatch.setattr(
        access_mod,
        "write_upload_grants",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("invented")),
    )
    r = client.post(
        "/api/documents",
        headers=_h("engineer"),
        data={"disciplines": ["Civil"]},
        files={"file": ("a.pdf", io.BytesIO(_pdf(marker=b"o")), "application/pdf")},
    )
    assert r.status_code == 500
    assert _count("documents") == 0


def test_open_uploads_per_person_are_limited(monkeypatch):
    """F3: three unfinished uploads per person, and together at most twice the upload cap."""
    client = TestClient(app)
    for marker in (b"1", b"2", b"3"):
        assert _start(client, "engineer", _pdf(marker=marker)).status_code == 200
    fourth = _start(client, "engineer", _pdf(marker=b"4"))
    assert (
        fourth.status_code == 409 and fourth.json()["detail"]["code"] == "upload_limit"
    )
    # someone else is not held back by it
    assert _start(client, "engineer2", _pdf(marker=b"4")).status_code == 200
    monkeypatch.setattr(settings, "max_upload_mb", 1)
    big = 900 * 1024
    first = client.post(
        "/api/uploads",
        headers=_h("admin_user"),
        json={
            "name": "a.pdf",
            "size": big,
            "sha256": "a" * 64,
            "disciplines": ["Civil"],
        },
    )
    second = client.post(
        "/api/uploads",
        headers=_h("admin_user"),
        json={
            "name": "b.pdf",
            "size": big,
            "sha256": "b" * 64,
            "disciplines": ["Civil"],
        },
    )
    third = client.post(
        "/api/uploads",
        headers=_h("admin_user"),
        json={
            "name": "c.pdf",
            "size": big,
            "sha256": "c" * 64,
            "disciplines": ["Civil"],
        },
    )
    assert first.status_code == second.status_code == 200
    assert (
        third.status_code == 409
        and "too large together" in third.json()["detail"]["message"]
    )


def test_an_upload_needs_free_disk_for_about_twice_its_size(monkeypatch):
    client = TestClient(app)
    data = _pdf()
    monkeypatch.setattr(upload_sessions, "free_bytes", lambda: 2 * len(data) - 1)
    r = _start(client, "engineer", data)
    assert r.status_code == 507 and r.json()["detail"]["code"] == "disk_full"
    monkeypatch.setattr(upload_sessions, "free_bytes", lambda: 2 * len(data))
    assert _start(client, "engineer", data).status_code == 200


def test_cancel_of_a_finished_upload_is_refused_and_the_document_kept():
    """F4: a finished upload is never "cancelled": its document is stored."""
    client = TestClient(app)
    data = _pdf(marker=b"f")
    up = _all_parts(client, "engineer", data)
    assert (
        client.post(
            f"/api/uploads/{up['id']}/complete", headers=_h("engineer")
        ).status_code
        == 200
    )
    r = client.delete(f"/api/uploads/{up['id']}", headers=_h("engineer"))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "upload_busy"
    assert "document is kept" in r.json()["detail"]["message"]
    assert _count("documents") == 1 and _folder(up["id"]).exists()


def test_an_administrator_may_look_and_cancel_but_not_continue_or_finish():
    """F5: the finished document's grants are the uploader's, so only the uploader finishes it."""
    client = TestClient(app)
    data = _pdf()
    parts = _parts(data)
    up = _start(client, "engineer", data).json()
    for n in range(len(parts) - 1):
        _put(client, "engineer", up["id"], n, parts[n])
    assert (
        client.get(f"/api/uploads/{up['id']}", headers=_h("admin_user")).status_code
        == 200
    )
    put = _put(client, "admin_user", up["id"], len(parts) - 1, parts[-1])
    assert put.status_code == 403 and put.json()["detail"]["code"] == "uploader_only"
    _put(client, "engineer", up["id"], len(parts) - 1, parts[-1])
    fin = client.post(f"/api/uploads/{up['id']}/complete", headers=_h("admin_user"))
    assert fin.status_code == 403 and _count("documents") == 0
    assert (
        client.delete(f"/api/uploads/{up['id']}", headers=_h("admin_user")).status_code
        == 200
    )
    assert not _folder(up["id"]).exists()


def test_a_finish_whose_bookkeeping_fails_is_not_busy_afterwards(monkeypatch):
    """L4: the finishing marker is cleared when the answer could not be kept."""
    client = TestClient(app, raise_server_exceptions=False)
    data = _pdf(marker=b"l")
    up = _all_parts(client, "engineer", data)
    real = upload_sessions.end_finish
    monkeypatch.setattr(
        upload_sessions,
        "end_finish",
        lambda *a, **k: (_ for _ in ()).throw(OSError("invented disk error")),
    )
    assert (
        client.post(
            f"/api/uploads/{up['id']}/complete", headers=_h("engineer")
        ).status_code
        == 500
    )
    assert not (_folder(up["id"]) / "finishing").exists()
    monkeypatch.setattr(upload_sessions, "end_finish", real)
    again = client.post(f"/api/uploads/{up['id']}/complete", headers=_h("engineer"))
    assert again.status_code == 200 and again.json()["result"]["document"] is not None


def test_an_idle_upload_being_finished_is_never_swept():
    client = TestClient(app)
    up = _start(client, "engineer", _pdf()).json()
    (_folder(up["id"]) / "finishing").write_text("")
    past = time.time() - upload_sessions.IDLE_SECONDS - 60
    os.utime(_folder(up["id"]) / "session.json", (past, past))
    assert upload_sessions.sweep() == 0 and _folder(up["id"]).exists()


def test_an_answerable_document_cannot_be_stopped(tmp_path):
    """S3: only search by meaning is left; stopping would take a working document out of search."""
    client = TestClient(app)
    doc_id = _upload_pdf(client, tmp_path)
    with connect() as conn:
        conn.execute(
            "UPDATE documents SET status = ?, indexed_at = ? WHERE id = ?",
            (states.PARTIALLY_SEARCHABLE, NOW, doc_id),
        )
    r = client.post(f"/api/documents/{doc_id}/stop-reading", headers=_h("engineer"))
    assert (
        r.status_code == 409 and r.json()["detail"]["code"] == "reading_not_stoppable"
    )
    assert "can already be searched" in r.json()["detail"]["message"]
    assert _status(doc_id) == states.PARTIALLY_SEARCHABLE


def test_a_review_waits_for_and_refuses_a_stopped_paper(tmp_path, monkeypatch):
    """F9 / S1: a review job is never claimed on a stopped paper, its run says why, and starting one is refused."""
    from app import review_jobs

    client = TestClient(app)
    doc_id = _upload_pdf(client, tmp_path)
    assert reading_control.stop(doc_id) == states.STOPPED
    with connect() as conn:
        assert review_jobs.paper_still_being_read(conn, doc_id)
        assert review_jobs.paper_stopped(conn, doc_id)
    # the review routes resolve identity through sign-in, not the test resolver: sign-in off here
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_DISABLED)
    r = client.post(
        "/api/reviews/start", json={"submittal_document_id": doc_id, "engine": "local"}
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "paper_stopped"
    assert "Read it again" in r.json()["detail"]["message"]


# ------------------------------------------------------------------ with #2051 (merged-PDF split) on main


def test_a_stopped_document_is_never_split(tmp_path, monkeypatch):
    """F2: STOPPED is left out of the "every state may move to split into parts" rule and out of the
    worker's split claim, even when a person had accepted an offer to split it."""
    assert not states.can_transition(states.STOPPED, states.SPLIT_INTO_PARTS)
    assert states.LEGAL_TRANSITIONS[states.STOPPED] == frozenset({states.EXTRACTING})
    monkeypatch.setattr(settings, "merged_pdf_split_enabled", True)
    client = TestClient(app)
    doc_id = _upload_pdf(client, tmp_path)
    assert reading_control.stop(doc_id) == states.STOPPED
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO merged_pdf_plans (document_id, outcome, parts_total, checked_at,"
            " accepted_at, accepted_by) VALUES (?, 'merged', 2, ?, ?, 'engineer')",
            (doc_id, NOW, NOW),
        )
    assert ingest.IngestionWorker()._next_document() is None
    # the same accepted offer on a document being read IS taken: the claim itself still works
    with connect() as conn:
        conn.execute(
            "UPDATE documents SET status = ? WHERE id = ?", (states.FAILED, doc_id)
        )
        conn.execute(
            "UPDATE documents SET status = ? WHERE id = ?", (states.READY, doc_id)
        )
    assert ingest.IngestionWorker()._next_document() == doc_id


def test_a_split_part_never_takes_an_uploaders_grants(tmp_path):
    """F2: a part of a merged PDF gets exactly its PARENT's grants (`merged_split.link_child`); ingest refuses
    to be handed an uploader's grants for one."""
    from app import upload as upload_mod

    with pytest.raises(ValueError, match="parent's grants"):
        upload_mod.ingest(
            io.BytesIO(_pdf()),
            "part.pdf",
            split_part=("doc_parent", 1),
            grants=upload_mod.UploadGrants("role_admin", ["role_civil"], "engineer"),
        )
    assert _count("documents") == 0


# ------------------------------------------------------------------ review B of 7e127583


def test_a_finish_with_other_disciplines_than_the_start_is_refused():
    """F1: a document never becomes visible to a discipline the person unticked after the upload started."""
    client = TestClient(app)
    data = _pdf(marker=b"d")
    up = _all_parts(client, "engineer", data)
    changed = client.post(
        f"/api/uploads/{up['id']}/complete",
        headers=_h("engineer"),
        json={"disciplines": ["Mechanical"]},
    )
    assert changed.status_code == 409
    assert "changed after the upload started" in changed.json()["detail"]["message"]
    assert _count("documents") == 0
    same = client.post(
        f"/api/uploads/{up['id']}/complete",
        headers=_h("engineer"),
        json={"disciplines": ["Civil"]},
    )
    assert same.status_code == 200, same.text
    assert _grants(same.json()["result"]["document"]["id"]) == CLEAN_GRANTS


def test_chat_never_calls_a_stopped_paper_ready():
    """F2: the chat's list of selected papers says a stopped one must be read again first."""
    from app import chat_coverage

    rows = [
        {"id": "doc_a", "filename": "a.pdf", "page_count": 3, "status": "stopped"},
        {"id": "doc_b", "filename": "b.pdf", "page_count": 3, "status": "ready"},
    ]
    original = chat_coverage._rows
    chat_coverage._rows = lambda selected: rows
    try:
        block = chat_coverage.selected_block(["doc_a", "doc_b"])
    finally:
        chat_coverage._rows = original
    assert (
        "doc_a: a.pdf (3 pages; stopped: read it again first; do not open it)" in block
    )
    assert "doc_b: b.pdf (3 pages; ready)" in block


def test_a_stopped_document_is_offered_no_split_and_cannot_accept_one(tmp_path):
    """Review A: the split offer is hidden and refused while a document's reading is stopped."""
    from app import merged_state

    client = TestClient(app)
    doc_id = _upload_pdf(client, tmp_path)
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO merged_pdf_plans (document_id, outcome, parts_total, checked_at)"
            " VALUES (?, 'offer', 9, ?)",
            (doc_id, NOW),
        )
        conn.execute("UPDATE documents SET status = 'ready' WHERE id = ?", (doc_id,))
    conn = connect()
    plan = merged_state.plan_row(conn, doc_id)
    row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    assert merged_state.offer_shown(
        plan, row, conn
    )  # the offer stands on a read document
    with connect() as c:
        c.execute("UPDATE documents SET status = 'stopped' WHERE id = ?", (doc_id,))
    row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    assert not merged_state.offer_shown(plan, row, conn)
    with pytest.raises(LookupError, match="read it again first"):
        merged_state.accept(conn, doc_id, "engineer")
