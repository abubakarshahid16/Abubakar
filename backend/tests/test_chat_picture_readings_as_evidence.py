"""A picked document's picture readings are EVIDENCE for chat (6 Dec 2026, a live fail: chat answered a drawing question from the
page's text layer only, "no text layer here", while the page's stored picture reading held the title block, drawing number, sheet,
north arrow and wind; the reading reached the model as a 1,500-character context, never as a source, so the title block beyond
its first lines was never seen and could not be cited).

What must hold: a reading is handed over as numbered sources, whole (cut at line ends, never at 1,500 characters), each saying
"AI reading of the picture, to be checked"; a quote from one is checked against THAT reading's own text (the claim check), kept
with an AI-reading mark, never shown as the document's own words; a reading of a document the person may not read is never used.
Invented drawing and words only; faked Claude transport (no network)."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import chat_tools, db, document_parts as DP
from app.main import app
from tests.test_chat import temp_storage, upload  # noqa: F401 - the fixture is autouse
from tests.test_chat_claude_first import _ask, _on, _scripted, _text, _tool_use

pytestmark = pytest.mark.usefixtures("temp_storage")

TITLE_BLOCK = "Drawing number: DWG-INV-0042 Sheet 3 of 7. Prevailing wind: from the north-west. North arrows: plant north and true north."
# a long reading: the title block stands beyond its first 1,500 characters, as on a real drawing page
READING = "\n".join(f"Legend entry {i}: invented symbol {i}" for i in range(120)) + "\n" + TITLE_BLOCK


def _drawing(client):
    doc = upload(client)
    with db.connect() as conn:
        sha = conn.execute("SELECT sha256 FROM documents WHERE id = ?", (doc,)).fetchone()[0]
        DP.put(conn, doc, "page_picture", 1, method=DP.CLAUDE_MCP, state=DP.READ, page_no=1, file_sha256=sha, text=READING)
    return doc


def test_the_reading_is_a_labelled_source_whole_and_its_quote_is_checked_against_the_reading(monkeypatch, tmp_path):
    from app import chat_tools as tools

    _on(monkeypatch, tmp_path)
    client = TestClient(app)
    doc = _drawing(client)
    monkeypatch.setattr(tools.search_mod, "search", lambda *a, **k: {"hits": []})  # the page has no text layer: only the reading answers
    calls: list = []
    _scripted(monkeypatch, [
        _tool_use("search_documents", {"query": "drawing number sheet prevailing wind north arrows"}),
        _text('The drawing number is DWG-INV-0042 [S1 "Drawing number: DWG-INV-0042 Sheet 3 of 7"], an AI reading of the picture.'),
    ], calls)
    convo = client.post("/api/conversations").json()["id"]
    body = _ask(client, convo, "what is the drawing number, which way is the wind, and what north arrows are shown?",
                document_id=doc, tier="generated")
    second = json.dumps(calls[1])
    assert "DWG-INV-0042" in second and "AI reading of the picture, to be checked" in second  # the model was given the title block
    first_piece = tools.READING_PIECE
    assert READING.index("Drawing number") > first_piece  # the premise: beyond the old 1,500-character cut
    passage = body["passages"][0]
    assert passage["ai_reading"] is True and passage["section"] == "AI reading of the picture, to be checked"
    assert "DWG-INV-0042" in passage["text"]
    assert "DWG-INV-0042" in body["answer"]
    assert body["cited"] == [1]
    assert any("AI's reading of a picture" in n for n in body["notices"])
    assert body["verification"]["verified"] >= 1


def test_a_quote_that_is_not_in_the_reading_is_removed_and_one_that_is_passes():
    """The claim check reads the cited source's OWN text: for a reading, the reading (never the page's text layer)."""
    from app import answer as answer_mod

    piece = next(s for s in chat_tools._reading_sources(
        {"document_id": "d", "kind": "page_picture", "part_no": 1, "page_no": 1, "origin": "ai_interpretation",
         "label": "x", "text": READING}) if "DWG-INV-0042" in s["text"])
    good, verification, claims, removed = answer_mod.verify_claims(
        'The drawing number is DWG-INV-0042 [S1 "Drawing number: DWG-INV-0042 Sheet 3 of 7"].', [piece])
    assert removed == 0 and verification["verified"] == 1 and claims[0]["n"] == 1
    bad, _v, _c, removed = answer_mod.verify_claims(
        'The drawing number is DWG-INV-9999 [S1 "Drawing number: DWG-INV-9999 Sheet 3 of 7"].', [piece])
    assert removed == 1 and "DWG-INV-9999" not in bad


def test_a_document_the_person_may_not_read_never_has_its_readings_used():
    client = TestClient(app)
    doc = _drawing(client)
    other = frozenset({"some-other-document"})
    assert chat_tools.picture_readings(other, document_id=doc) == []
    assert chat_tools.picture_readings(other, query="drawing number sheet wind") == []
    assert chat_tools.run_read_document({"document_id": doc}, allowed_document_ids=other).sources_added == []
    run = chat_tools.run_search_documents({"query": "drawing number sheet wind"}, allowed_document_ids=other)
    assert run.sources_added == [] and run.context_documents == []
    # and inside the grant they are found, each piece a source of its own
    inside = chat_tools.picture_readings(frozenset({doc}), document_id=doc)
    assert any("DWG-INV-0042" in s["text"] for s in inside) and all(s["ai_reading"] for s in inside)


def test_a_reading_is_cut_at_line_ends_not_at_a_character_count():
    pieces = chat_tools._pieces(READING)
    assert len(pieces) > 1 and "".join(pieces).replace("\n", "") == READING.replace("\n", "")
    assert all(len(p) <= chat_tools.READING_PIECE for p in pieces)
    assert any("Drawing number: DWG-INV-0042 Sheet 3 of 7" in p for p in pieces)
