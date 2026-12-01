"""Package 010, candidate (b): the main search also returns the stored readings of pictures holding its words, labelled "AI, to be
checked" and kept APART from the passages (rule 4: never the author's text, never ranked among it). Invented data only.

Measured before (2 Dec 2026): `/api/search` returned no reading of a picture at all; the readings had their own route only.
  R1 a reading of a picture that holds the words comes back in `picture_readings`, labelled, never in `hits`;
  R2 only documents searched (the caller's scope, narrowed by a document filter); never a reading of an older file; a reading code
     took from the file itself is not repeated there (it is in the passages already);
  R3 the way-back switch turns it off.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import db, document_parts as DP
from app.aim_review_gate import AI_MARK
from app.config import settings
from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "s.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    db.reset_connection()
    db.init_db()
    with db.connect() as conn:
        for doc in ("da", "db"):
            conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                         "VALUES (?,?,?,1,?,'ready','x',2)", (doc, f"{doc}.pdf", f"sha-{doc}", f"{doc}.pdf"))  # fmt: skip
        DP.put(conn, "da", "picture", 1, method=DP.CLAUDE_MCP, state=DP.READ, page_no=2, file_sha256="sha-da",
               text="Sketch: agitator blade tilt 45 degrees.")  # fmt: skip
        DP.put(conn, "db", "picture", 1, method=DP.CLAUDE_MCP, state=DP.READ, page_no=1, file_sha256="an-older-file",
               text="Sketch: agitator blade tilt 30 degrees.")  # fmt: skip
        DP.put(conn, "da", "equation", 1, method=DP.FILE, state=DP.READ, page_no=1, file_sha256="sha-da",
               text="agitator blade tilt formula")  # fmt: skip
    yield TestClient(app)
    db.reset_connection()


def test_r1_r2_a_reading_comes_back_labelled_apart_from_the_passages(client):
    out = client.get("/api/search", params={"q": "agitator blade tilt", "mode": "keyword"}).json()
    readings = out["picture_readings"]
    assert [(r["document_id"], r["page_no"], r["part"]) for r in readings] == [("da", 2, "picture 1")]  # not the older file's
    assert AI_MARK in readings[0]["label"] and readings[0]["status"] == AI_MARK
    assert all("45 degrees" not in (h.get("text") or "") for h in out["hits"])  # never among the author's passages
    narrowed = client.get("/api/search", params={"q": "agitator blade tilt", "mode": "keyword", "document_id": "db"}).json()
    assert narrowed["picture_readings"] == []


def test_r3_the_way_back_switch(client, monkeypatch):
    monkeypatch.setattr(settings, "picture_readings_in_search_enabled", False)
    assert client.get("/api/search", params={"q": "agitator blade tilt", "mode": "keyword"}).json()["picture_readings"] == []
