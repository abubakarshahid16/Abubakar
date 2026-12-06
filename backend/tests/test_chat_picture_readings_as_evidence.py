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
READING = (
    "\n".join(f"Legend entry {i}: invented symbol {i}" for i in range(120))
    + "\n"
    + TITLE_BLOCK
)


def _drawing(client):
    doc = upload(client)
    with db.connect() as conn:
        sha = conn.execute(
            "SELECT sha256 FROM documents WHERE id = ?", (doc,)
        ).fetchone()[0]
        DP.put(
            conn,
            doc,
            "page_picture",
            1,
            method=DP.CLAUDE_MCP,
            state=DP.READ,
            page_no=1,
            file_sha256=sha,
            text=READING,
        )
    return doc


def test_the_reading_is_a_labelled_source_whole_and_its_quote_is_checked_against_the_reading(
    monkeypatch, tmp_path
):
    from app import chat_tools as tools

    _on(monkeypatch, tmp_path)
    client = TestClient(app)
    doc = _drawing(client)
    monkeypatch.setattr(
        tools.search_mod, "search", lambda *a, **k: {"hits": []}
    )  # the page has no text layer: only the reading answers
    calls: list = []
    _scripted(
        monkeypatch,
        [
            _tool_use(
                "search_documents",
                {"query": "drawing number sheet prevailing wind north arrows"},
            ),
            _text(
                'The drawing number is DWG-INV-0042 [S1 "Drawing number: DWG-INV-0042 Sheet 3 of 7"], an AI reading of the picture.'
            ),
        ],
        calls,
    )
    convo = client.post("/api/conversations").json()["id"]
    body = _ask(
        client,
        convo,
        "what is the drawing number, which way is the wind, and what north arrows are shown?",
        document_id=doc,
        tier="generated",
    )
    second = json.dumps(calls[1])
    assert (
        "DWG-INV-0042" in second
        and "AI reading of the picture, to be checked" in second
    )  # the model was given the title block
    first_piece = tools.READING_PIECE
    assert (
        READING.index("Drawing number") > first_piece
    )  # the premise: beyond the old 1,500-character cut
    passage = body["passages"][0]
    assert (
        passage["ai_reading"] is True
        and passage["section"] == "AI reading of the picture, to be checked"
    )
    assert "DWG-INV-0042" in passage["text"]
    assert "DWG-INV-0042" in body["answer"]
    assert body["cited"] == [1]
    assert any("AI's reading of a picture" in n for n in body["notices"])
    assert body["verification"]["verified"] >= 1


def test_a_quote_that_is_not_in_the_reading_is_removed_and_one_that_is_passes():
    """The claim check reads the cited source's OWN text: for a reading, the reading (never the page's text layer)."""
    from app import answer as answer_mod

    piece = next(
        s
        for s in chat_tools._reading_sources(
            {
                "document_id": "d",
                "kind": "page_picture",
                "part_no": 1,
                "page_no": 1,
                "origin": "ai_interpretation",
                "label": "x",
                "text": READING,
            }
        )
        if "DWG-INV-0042" in s["text"]
    )
    good, verification, claims, removed = answer_mod.verify_claims(
        'The drawing number is DWG-INV-0042 [S1 "Drawing number: DWG-INV-0042 Sheet 3 of 7"].',
        [piece],
    )
    assert removed == 0 and verification["verified"] == 1 and claims[0]["n"] == 1
    bad, _v, _c, removed = answer_mod.verify_claims(
        'The drawing number is DWG-INV-9999 [S1 "Drawing number: DWG-INV-9999 Sheet 3 of 7"].',
        [piece],
    )
    assert removed == 1 and "DWG-INV-9999" not in bad


def test_a_document_the_person_may_not_read_never_has_its_readings_used():
    client = TestClient(app)
    doc = _drawing(client)
    other = frozenset({"some-other-document"})
    assert chat_tools.picture_readings(other, document_id=doc) == []
    assert chat_tools.picture_readings(other, query="drawing number sheet wind") == []
    assert (
        chat_tools.run_read_document(
            {"document_id": doc}, allowed_document_ids=other
        ).sources_added
        == []
    )
    run = chat_tools.run_search_documents(
        {"query": "drawing number sheet wind"}, allowed_document_ids=other
    )
    assert run.sources_added == [] and run.context_documents == []
    # and inside the grant they are found, each piece a source of its own
    inside = chat_tools.picture_readings(frozenset({doc}), document_id=doc)
    assert any("DWG-INV-0042" in s["text"] for s in inside) and all(
        s["ai_reading"] for s in inside
    )


def _ai_passage(**over):
    return {
        "chunk_id": "reading:d:page_picture-1:0",
        "document_id": "d",
        "filename": "d.pdf",
        "page_start": 1,
        "page_end": 1,
        "section": "AI reading of the picture, to be checked",
        "text": TITLE_BLOCK,
        "score": 1.0,
        "ai_reading": True,
        **over,
    }


def test_each_piece_opens_with_the_label_on_its_own_line_a_real_newline():
    sources = chat_tools._reading_sources(
        {
            "document_id": "d",
            "kind": "page_picture",
            "part_no": 1,
            "page_no": 1,
            "origin": "ai_interpretation",
            "label": "[LABEL]",
            "text": "first line\nsecond line",
        }
    )
    assert (
        sources[0]["text"] == "[LABEL]\nfirst line\nsecond line"
        and "\\n" not in sources[0]["text"]
    )


def test_the_source_block_a_model_reads_says_it_is_an_ai_reading():
    from app import chat_claude_first

    block = chat_claude_first._source_block(1, _ai_passage(), "; something else")
    assert (
        "AI reading of the picture, to be checked" in block
        and "something else" not in block
    )


def test_a_comment_written_from_an_ai_reading_says_so_in_the_draft_the_notice_and_what_is_filed():
    from app import chat_presentation

    result = {
        "route": chat_presentation.ACTION,
        "answer_type": "generated",
        "answer": "State the drawing number.",
        "passages": [_ai_passage()],
        "cited": [1],
    }
    draft = chat_presentation.draft(result)
    assert (
        draft["text"].startswith(chat_presentation.AI_READING_PREFIX)
        and draft["ai_reading"] is True
    )
    assert any(
        "AI reading of the picture" in n
        for n in chat_presentation.present(result)["notices"]
    )
    plain = {**result, "passages": [_ai_passage(ai_reading=False)]}
    assert not chat_presentation.draft(plain)["text"].startswith(
        chat_presentation.AI_READING_PREFIX
    )
    assert not any(
        "AI reading" in n for n in chat_presentation.present(plain)["notices"]
    )


def test_a_comment_filed_from_an_ai_reading_draft_carries_the_prefix_even_when_edited(
    monkeypatch,
):
    from app import chat, chat_actions, chat_presentation, review, submittal_review

    client = TestClient(app)
    submittal = upload(client)
    client.post(
        "/api/documents/bulk/role",
        json={"document_ids": [submittal], "document_role": "CONTRACTOR_SUBMITTAL"},
    )
    convo = client.post("/api/conversations").json()["id"]
    submittal_review.create_review_run(
        submittal_document_id=submittal, allowed_document_ids=frozenset({submittal})
    )
    conn = db.connect()
    chat._insert_message(
        conn,
        convo,
        role="user",
        text="write that as a comment",
        resolved_question="x",
        carried_terms=[],
    )
    text = f"{chat_presentation.AI_READING_PREFIX} State the drawing number."
    message = chat._insert_message(
        conn,
        convo,
        role="assistant",
        text=text,
        answer_type="general",
        payload={
            "draft": {
                "type": "comment",
                "text": text,
                "status": "draft",
                "ai_reading": True,
                "source_ids": [submittal],
            },
            "answer_kind": "action",
        },
    )
    r = client.post(
        f"/api/conversations/{convo}/messages/{message['id']}/comment",
        json={"text": "State the drawing number."},
    )
    assert r.status_code == 200, r.text
    assert review.get(r.json()["finding_id"])["finding"].startswith(
        chat_presentation.AI_READING_PREFIX
    )
    assert chat_actions  # the filing code under test


def test_a_saved_report_says_a_passage_is_an_ai_reading_of_a_picture():
    from app import reports

    html = reports._passage_html(_ai_passage(), 1)
    assert "Read by the AI from a picture of the page - not the document" in html
    assert "Read by the AI from a picture" not in reports._passage_html(
        _ai_passage(ai_reading=False), 1
    )


def test_the_claims_of_an_answer_citing_a_reading_carry_the_mark(monkeypatch, tmp_path):
    from app import chat_claude_first
    from tests.test_chat_claude_first import _text as ctext

    class Response:
        provider, model_tag, truncated, cost_usd = "claude", "m", False, 0.0
        text = 'The drawing number is DWG-INV-0042 [S1 "Drawing number: DWG-INV-0042 Sheet 3 of 7"].'

    piece = next(
        s
        for s in chat_tools._reading_sources(
            {
                "document_id": "d",
                "kind": "page_picture",
                "part_no": 1,
                "page_no": 1,
                "origin": "ai_interpretation",
                "label": "[L]",
                "text": READING,
            }
        )
        if "DWG-INV-0042" in s["text"]
    )
    done = chat_claude_first._finish(Response(), [piece], [], 0.0, None, 0.0)
    assert done["claims"][0]["ai_reading"] is True and any(
        "AI's reading of a picture" in n for n in done["notices"]
    )
    assert ctext  # imported for the shared helpers


def test_a_blocked_document_whose_reading_is_the_only_hit_is_never_sent(
    monkeypatch, tmp_path
):
    """The owner's block file wins: a search whose ONLY hit is a blocked document's picture reading sends nothing to Claude."""
    from app import chat_tools as tools
    from app import claude_approved
    from app.config import settings

    _on(monkeypatch, tmp_path)
    client = TestClient(app)
    doc = _drawing(client)
    with db.connect() as conn:
        sha = conn.execute(
            "SELECT sha256 FROM documents WHERE id = ?", (doc,)
        ).fetchone()[0]
    (settings.data_dir / claude_approved.BLOCK_FILE_NAME).write_text(
        json.dumps({"blocked_sha256": [sha]})
    )
    from app import chat_coverage

    # the first request must go out (no paper named in it), so the refusal comes AFTER the tool hands over the blocked reading:
    # this pins that a tool's results are declared to the send gate mid-turn (review of #2161)
    monkeypatch.setattr(chat_coverage, "one_paper_block", lambda _ids: "")
    real_search = tools.search_mod.search
    # no text hit: the search's own answer with its hits emptied (the local path after a refusal reads its other fields)
    monkeypatch.setattr(
        tools.search_mod, "search", lambda *a, **k: {**real_search(*a, **k), "hits": []}
    )
    calls: list = []
    _scripted(
        monkeypatch,
        [
            _tool_use(
                "search_documents",
                {"query": "drawing number sheet prevailing wind north arrows"},
            ),
            _text(
                'The drawing number is DWG-INV-0042 [S1 "Drawing number: DWG-INV-0042 Sheet 3 of 7"].'
            ),
        ],
        calls,
    )
    convo = client.post("/api/conversations").json()["id"]
    body = _ask(
        client, convo, "what is the drawing number?", document_id=doc, tier="generated"
    )
    assert len(calls) >= 1, (
        "the first request was expected to be sent, so the tool step is exercised"
    )
    assert "DWG-INV-0042" not in json.dumps(calls), (
        "a blocked document's reading reached the Claude transport"
    )
    # the blocked reading is left out and counted, never refusing the whole turn (follow-up of #2162): the request after the
    # tool goes out without it, and the answer rests on no passage of the documents (the scripted reply's words are the test's own)
    assert (
        len(calls) == 2
        and "1 passage from 1 document was left out because it is not approved to be sent to Claude"
        in json.dumps(calls[1])
    )
    assert body.get("passages") == [] and body.get("answer_type") == "general", body


def test_a_reading_is_cut_at_line_ends_not_at_a_character_count():
    pieces = chat_tools._pieces(READING)
    assert len(pieces) > 1 and "".join(pieces).replace("\n", "") == READING.replace(
        "\n", ""
    )
    assert all(len(p) <= chat_tools.READING_PIECE for p in pieces)
    assert any("Drawing number: DWG-INV-0042 Sheet 3 of 7" in p for p in pieces)
