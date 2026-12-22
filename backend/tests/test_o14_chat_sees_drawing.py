"""Chat may LOOK at a page picture, and a follow-up keeps its one-paper scope (owner's live test: a follow-up asked for
"page 28 itself in detail, not the stored visual summary" of a picked drawing; it went to the investigation over five documents,
which could not see a picture at all, and the screen said "Starting" for four minutes). Invented documents, an invented drawing drawn
here, invented tags only; the connected Claude app is played by a thread on the real queue or by a scripted provider.

Acceptance points, written before the code:
  D1 the investigation's look_at_page draws a page (whole, or parts of a 2 x 2 / 3 x 3 grid) ONLY for a document in scope that the
     send gate lets go to the app, hands the pictures to the app through the queue, declares the document with every later request,
     counts them in the usage log (images=N) and leaves no picture file on disk;
  D2 a document outside the person's grants or the pick: nothing drawn, "not found", counted, never named;
  D3 a document the send gate refuses: nothing drawn, counted and told by number, never named;
  D4 off the app lane (a Claude API provider, Local): the tool is not offered and never draws;
  D5 a point taken from a picture is shown as [Sn] with "AI visual reading, not verified against text", its quotation never shown as
     the document's words; a text quote is still checked as before;
  D6 the person sees progress words while it runs ("Asking the Claude app", "Looking at page 1 (picture)", "Reading page 1", ...);
  D7 a follow-up keeps its one-paper scope: the pick is stored with the answer and given back when the chat is reopened (withheld
     with the answer for a revoked grant); a conversation about one paper investigates that paper only;
  D8 the one-paper path's look_at_page can look at one part of a grid, labelled the same way.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from app import (
    agentic_rag,
    chat,
    chat_agentic,
    chat_claude_first,
    chat_stream,
    chat_tools,
    claude_app_lane,
    claude_approved,
    claude_host,
    claude_spend,
    db,
    page_pictures,
)
from app.aim_review import host_queue
from app.config import settings

TITLE = "INVENTED PUMP SKID LAYOUT SHEET 1"
TAGS = ("P-9001A", "FV-9002", "6in-PW-9003")


def _drawing(path: Path) -> None:
    """An invented A3 drawing: a title, three tags spread over the sheet, a line between two of them."""
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=1190, height=842)
    page.insert_text((60, 800), TITLE, fontsize=14)
    for (x, y), tag in zip(((120, 120), (900, 160), (500, 600)), TAGS, strict=True):
        page.insert_text((x, y), tag, fontsize=7)
    page.draw_line((140, 130), (880, 165), color=(1, 0, 0), width=2)
    doc.save(str(path))
    doc.close()


@pytest.fixture(autouse=True)
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "drawing.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "chat_agentic_enabled", True)
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    db.reset_connection()
    db.init_db()
    pdf = tmp_path / "INV-PID-700.pdf"
    _drawing(pdf)
    for doc, name, text, role in (
        ("pid", "INV-PID-700.pdf", TITLE, "CONTRACT_DOCUMENT"),
        ("blk", "INV-BLOCKED-300.pdf", TITLE, "CONTRACT_DOCUMENT"),
        ("secret", "INV-PID-999.pdf", TITLE, "CONTRACT_DOCUMENT"),
        ("word", "INV-NOTE-400.docx", "An invented note.", "CONTRACT_DOCUMENT"),
    ):
        with db.connect() as conn:
            conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                         "VALUES (?,?,?,1,?,'ready','2026-12-07T00:00:00Z',1)",
                         (doc, name, doc.encode().hex().ljust(64, "0")[:64], str(pdf)))  # fmt: skip
            conn.execute(
                "INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,1,?,?,0)",
                (doc, text, len(text)),
            )
            conn.execute("INSERT INTO document_classification(document_id,document_role,document_number,suggested_by) "
                         "VALUES (?,?,?,'rules')", (doc, role, name.rsplit(".", 1)[0]))  # fmt: skip
    monkeypatch.setattr("app.search.search", lambda *a, **k: {"hits": []})
    yield tmp_path
    db.reset_connection()


ALL = frozenset({"pid", "blk", "word"})  # "secret" is outside the person's grants


@pytest.fixture
def drawn(monkeypatch):
    """Every page drawn (a planted fault shows here first: a picture drawn for a document that may not have one)."""
    calls: list[tuple] = []
    real = page_pictures.draw

    def draw(path, page_no, **kw):
        calls.append((str(path), page_no, kw))
        return real(path, page_no, **kw)

    monkeypatch.setattr(page_pictures, "draw", draw)
    return calls


def _calls(*calls):
    return {"tool_calls": [{"name": n, "input": i} for n, i in calls]}


def _finish(text):
    return (
        "finish",
        {
            "answer": text,
            "points": [{"point": "tags", "sources": [1], "answered": True}],
        },
    )


class Host(claude_host.HostProvider):
    """The connected app, scripted, without the queue (the queue's own path is D1). Asks the gate as the app's request does."""

    def __init__(self, rounds, root):
        super().__init__(claude_host.CHAT, root=root, timeout=5)
        self.rounds, self.seen = list(rounds), []

    def reason(self, packet, cancel=None):
        with claude_host.send_lane(self):
            refused = claude_approved.refusal()
        self.seen.append({"tools": [t["name"] for t in packet.tools or ()], "system": packet.system, "refused": refused,
                          "carried": claude_approved.carried(), "messages": packet.messages})  # fmt: skip
        if refused is not None:
            raise claude_spend.DocumentNotApproved(*refused)
        calls = self.rounds.pop(0) if self.rounds else [_finish("Nothing more.")]
        blocks = tuple(
            {"type": "tool_use", "id": f"h{len(self.seen)}-{n}", "name": c, "input": i}
            for n, (c, i) in enumerate(calls)
        )
        return self._response(
            "", packet, "tool_use", "claude (through MCP)", 0.1, blocks
        )


def _investigation(provider, readable=ALL, selected=frozenset({"pid"})):
    return chat_agentic.ChatInvestigation(
        "k",
        "what does page 1 show?",
        readable=readable,
        selected=selected,
        provider=provider,
    )


# ------------------------------------------------------------------ D1: the real queue, end to end


def _app(root: Path, answers: list[dict], seen: list[dict], stop: threading.Event):
    def loop():
        while not stop.is_set():
            req = host_queue.next_request(root)
            if req is None:
                time.sleep(0.02)
                continue
            pics = host_queue.images_of(root, req)
            seen.append(
                {
                    "material": req["material"],
                    "instructions": req["instructions"],
                    "images": pics,
                }
            )
            answer = answers.pop(0) if answers else _calls(_finish("Nothing more."))
            host_queue.submit_answer(
                root, req["id"], json.dumps(answer), "invented-host-model"
            )

    threading.Thread(target=loop, daemon=True).start()


def test_d1_a_page_picture_goes_to_the_app_through_the_queue_declared_counted_and_removed(
    library, drawn
):
    root = library / "mcp_host"
    host_queue.touch_alive(root)
    answer = (f"| Tag | Seen |\n|---|---|\n| {TAGS[0]} | [S1 \"{TAGS[0]}\"] |\n"
              f"The sheet's title is [S2 \"{TITLE}\"].")  # fmt: skip
    answers = [
        _calls(
            (
                "look_at_page",
                {"document_id": "pid", "page": 1, "grid": 2, "parts": [1, 2]},
            )
        ),
        _calls(("read_page", {"document_id": "pid", "page": 1})),
        _calls(_finish(answer)),
        _calls(_finish(answer)),
    ]
    seen, stop = [], threading.Event()
    _app(root, answers, seen, stop)
    turn = chat_stream.Turn(id="t1", owner=None, conversation_id="c1")
    token = chat_stream.bind(turn)
    try:
        result = chat_agentic.answer("what does page 1 show?", allowed_document_ids=ALL, selected=frozenset({"pid"}),
                                     provider=claude_host.HostProvider(claude_host.CHAT, root=root, timeout=10))  # fmt: skip
    finally:
        chat_stream.unbind(token)
        stop.set()
    # the tool is offered on the app lane, with the picture rules
    assert (
        "look_at_page" in seen[0]["instructions"]
        and "PAGE PICTURES" in seen[0]["instructions"]
    )
    # the two parts went with the round right after they were asked for, as real PNG pictures, and never again
    assert [len(s["images"]) for s in seen] == [0, 2, 0, 0]
    assert all(p.startswith(b"\x89PNG") for p in seen[1]["images"])
    assert (
        "Picture 1: part 1 of 4 of page 1" in seen[1]["material"]
        and agentic_rag.EARLIER_PICTURE in seen[2]["material"]
    )
    assert drawn == [
        (str(library / "INV-PID-700.pdf"), 1, {"grid": 2, "parts": [1, 2]})
    ]
    # nothing of the request or its pictures is left on disk
    assert not list((root / "requests").glob("*")) and not list(
        (root / "answers").glob("*")
    )
    assert not (root / "images").exists() or not list((root / "images").iterdir())
    # the usage log counts the pictures and declares the drawing from the request that carries its picture on; never a name
    usage = [
        json.loads(line)
        for line in (library / "logs" / "mcp-usage.jsonl").read_text().splitlines()
    ]
    sent = [u for u in usage if u.get("code") == "sent"]
    assert [u["images"] for u in sent] == [0, 2, 0, 0]
    assert all("pid" in (u.get("documents") or {}) for u in sent[1:])
    assert "INV-PID-700" not in json.dumps(usage) and TAGS[0] not in json.dumps(usage)
    # D5 the picture's point is labelled, its quotation is never shown as the document's words; the text quote still verifies
    assert result["answer_type"] == "generated"
    row = next(line for line in result["answer"].splitlines() if TAGS[0] in line)
    assert f"[S1] ({page_pictures.VISUAL_WORDS})" in row and f"“{TAGS[0]}”" not in row
    assert (
        result["passages"][0]["section"].endswith(page_pictures.VISUAL_WORDS)
        and result["passages"][0]["ai_reading"]
    )
    assert (
        result["verification"]["image_only"] == 1
        and result["verification"]["verified"] == 1
    )
    assert any(
        n.startswith(
            "1 point(s) of this answer come from the Claude app's own look at a page picture"
        )
        for n in result["notices"]
    )
    assert "looked at 2 page picture(s)" in result["notices"][0]
    # D6 progress words while it ran (numbers only, never a name)
    steps = []
    while not turn.events.empty():
        event, data = turn.events.get()
        if event == "step":
            steps.append(data["label"])
    assert steps[:2] == ["Asking the Claude app", "Looking at page 1 (picture)"]
    assert (
        "Reading page 1" in steps
        and steps[-1] == "Checking every quote against its page"
    )
    assert not any("INV-PID" in s for s in steps)


def test_d1_a_looked_at_document_is_declared_even_when_its_picture_keeps_no_source(
    library, drawn, monkeypatch
):
    """The picture rides in the next request whatever happens to its source: its document is declared on its own (`looked`)."""
    monkeypatch.setattr(
        chat_agentic.ChatInvestigation, "store", lambda self, conn, passage: None
    )
    host = Host(
        [[("look_at_page", {"document_id": "pid", "page": 1})]], library / "mcp_host"
    )
    run = _investigation(host)
    run.run([])
    assert len(drawn) == 1 and run.sources == []
    assert (
        "pid" in (host.seen[1]["carried"] or frozenset())
        and host.seen[1]["refused"] is None
    )


# ------------------------------------------------------------------ D2, D3, D4


def test_d2_a_document_outside_the_grants_or_the_pick_is_not_drawn_and_only_counted(
    library, drawn
):
    host = Host([[("look_at_page", {"document_id": "secret", "page": 1}), ("look_at_page", {"document_id": "blk", "page": 1})]],
                library / "mcp_host")  # fmt: skip
    run = _investigation(host, readable=frozenset({"pid"}))
    run.run([])
    said = json.dumps(host.seen[1]["messages"])
    assert said.count(agentic_rag.NOT_READABLE) == 2 and "INV-PID-999" not in said
    assert drawn == [] and run.outside == {"secret", "blk"} and run.result.pictures == 0
    assert all(not {"secret", "blk"} & (s["carried"] or frozenset()) for s in host.seen)


def test_d3_a_document_the_send_gate_refuses_is_not_drawn_and_is_counted_never_named(
    library, drawn
):
    claude_approved.block_file_path().write_text(
        json.dumps({"blocked_names": ["INV-BLOCKED-300"]}), encoding="utf-8"
    )
    host = Host([[("look_at_page", {"document_id": "blk", "page": 1})], [_finish("The page could not be seen.")],
                 [_finish("The page could not be seen.")]], library / "mcp_host")  # fmt: skip
    # the loop is built with the blocked file inside `readable` on purpose (`scope` leaves it out first): the gate itself must stop
    # the picture
    run = _investigation(host, readable=frozenset({"pid", "blk"}), selected=frozenset())
    run.run([])
    assert drawn == [] and run.result.pictures_refused == 1 and run.result.pictures == 0
    said = json.dumps(host.seen[1]["messages"])
    assert agentic_rag.PICTURE_REFUSED in said and "INV-BLOCKED-300" not in said
    assert all("blk" not in (s["carried"] or frozenset()) for s in host.seen)
    # through the chat answer: the scope leaves the blocked file out before anything (counted), and the picture of the other paper
    host2 = Host([[("look_at_page", {"document_id": "blk", "page": 1})], [_finish("Not seen.")], [_finish("Not seen.")]],
                 library / "mcp_host")  # fmt: skip
    shown = chat_agentic.answer(
        "what does page 1 show?",
        allowed_document_ids=ALL,
        selected=frozenset({"blk", "pid"}),
        provider=host2,
    )
    assert drawn == [] and "INV-BLOCKED-300" not in json.dumps(shown)
    assert "2 document(s) were not read" in " ".join(
        shown["notices"]
    )  # left out by the scope, then asked for by id


class ApiLane:
    """A Claude API provider stand-in (not the connected app): the loop must not offer a picture to it."""

    def __init__(self, rounds):
        self.rounds, self.seen = list(rounds), []

    def reason(self, packet, cancel=None):
        self.seen.append(
            {"tools": [t["name"] for t in packet.tools or ()], "system": packet.system}
        )
        calls = self.rounds.pop(0) if self.rounds else [_finish("Nothing more.")]
        blocks = tuple(
            {"type": "tool_use", "id": f"a{len(self.seen)}-{n}", "name": c, "input": i}
            for n, (c, i) in enumerate(calls)
        )
        return type(
            "R", (), {"text": "", "content_blocks": blocks, "finish_reason": "tool_use"}
        )()


def test_d4_off_the_app_lane_the_tool_is_not_offered_and_never_draws(library, drawn):
    api = ApiLane([[("look_at_page", {"document_id": "pid", "page": 1})]])
    run = _investigation(api)
    run.run([])
    assert all("look_at_page" not in s["tools"] for s in api.seen) and all(
        "PAGE PICTURES" not in s["system"] for s in api.seen
    )
    assert drawn == [] and run.result.pictures == 0
    assert (
        run.tool_look(None, {"document_id": "pid", "page": 1})
        == "page pictures are not available on this lane"
    )
    # the technical query's loop has it too (owner, 22 Dec 2026: diagrams), on the app lane only, as context and never as a source
    from app import technical_query_agent as TA

    assert TA.Investigation.PICTURES is True and TA.Investigation.PICTURE_IS_SOURCE is False
    api = ApiLane([[("look_at_page", {"document_id": "pid", "page": 1})]])
    query = TA.Investigation("q", "what is drawn", allowed=frozenset({"pid"}), user_id="u1", attachment_documents=frozenset(), provider=api)
    query.run([])
    assert api.seen and all("look_at_page" not in s["tools"] for s in api.seen)
    assert drawn == [] and query.result.pictures == 0


def test_d4_a_word_file_and_too_many_pictures_are_said_not_drawn(library, drawn):
    host = Host([[("look_at_page", {"document_id": "word", "page": 1}),
                  ("look_at_page", {"document_id": "pid", "page": 1, "grid": 3, "parts": [1, 2, 3, 4, 5, 6]}),
                  ("look_at_page", {"document_id": "pid", "page": 1})]], library / "mcp_host")  # fmt: skip
    run = _investigation(host)
    run.run([])
    said = json.dumps(host.seen[1]["messages"])
    assert "a Word file" in said and "Parts 5, 6 were not drawn now" in said
    assert (
        "at most 4 pictures a round" in said
        and len(drawn) == 1
        and run.result.pictures == 4
    )


# ------------------------------------------------------------------ D5 (the label alone)


def test_d5_a_quote_of_a_picture_is_never_shown_as_the_documents_words():
    passages = [{"document_id": "pid", "page_start": 1, "page_end": 1, "text": "[the picture]", "read_from_image": True,
                 "has_text_layer": False, "ai_reading": True},
                {"document_id": "pid", "page_start": 1, "page_end": 1, "text": TITLE}]  # fmt: skip
    clean, verification, claims, removed, _dropped = chat_agentic._check(
        f'The pump is tagged {TAGS[0]} [S1 "{TAGS[0]} pump"].\nThe title is [S2 "{TITLE}"].',
        passages,
        "q",
    )
    labelled, visual = chat_agentic._visual(clean, passages)
    assert (
        visual == 1
        and f"[S1] ({page_pictures.VISUAL_WORDS})" in labelled
        and f"{TAGS[0]} pump" not in labelled
    )
    assert (
        verification["image_only"] == 1
        and [c["n"] for c in claims] == [2]
        and removed == 0
    )
    # an invented quote of the page's TEXT is still removed, as before
    _c, _v, _cl, removed, _d = chat_agentic._check(
        'The title is [S2 "AN INVENTED OTHER TITLE"].', passages, "q"
    )
    assert removed == 1


# ------------------------------------------------------------------ D7: the follow-up keeps its paper


@pytest.fixture
def chat_lane(monkeypatch):
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (True, None))
    monkeypatch.setattr(claude_host, "busy_with_review", lambda root=None: False)
    seen = {"selected": []}

    def for_turn(question, **kw):
        seen["selected"].append(kw["selected"])
        return chat_agentic.Turn()

    def first(question, **kw):
        return {"retrieval_mode": "claude_tools", "reranked": False, "candidates_considered": 0, "timings": {}, "answer_type": "general",
                "answer": "An invented answer.", "reason": None, "passages": [], "provider": "claude"}  # fmt: skip

    monkeypatch.setattr(chat_agentic, "for_turn", for_turn)
    monkeypatch.setattr(chat_claude_first, "answer", first)
    return seen


def test_d7_the_pick_is_kept_with_the_answer_and_given_back_when_the_chat_is_reopened(
    library, chat_lane
):
    conversation = chat.create_conversation()["id"]
    asked = chat.ask(conversation, "what does page 1 of the drawing show?", allowed_document_ids=ALL, model="claude",
                     document_ids=frozenset({"pid", "secret"}))  # fmt: skip
    assert asked["picked"] == [
        {"document_id": "pid", "name": "INV-PID-700.pdf"}
    ]  # only a paper they may read
    reopened = chat.get_messages(conversation, allowed_document_ids=ALL)
    assert reopened[-1]["role"] == "assistant" and reopened[-1]["picked"] == [
        {"document_id": "pid", "name": "INV-PID-700.pdf"}
    ]
    # a grant revoked since: the turn is withheld whole, its pick too
    revoked = chat.get_messages(conversation, allowed_document_ids=frozenset({"blk"}))
    assert "picked" not in revoked[-1]
    # a turn asked with nothing picked stores none: the reader removed the pick, the follow-up is not narrowed again
    chat.ask(
        conversation,
        "and what about the whole library?",
        allowed_document_ids=ALL,
        model="claude",
    )
    assert "picked" not in chat.get_messages(conversation, allowed_document_ids=ALL)[-1]


def test_d7_a_conversation_about_one_paper_investigates_that_paper_only(
    library, chat_lane
):
    conversation = chat.create_conversation(document_id="pid")["id"]
    chat.ask(
        conversation,
        "what do the contract documents say about the pump skid?",
        allowed_document_ids=ALL,
        model="claude",
    )
    assert chat_lane["selected"] == [frozenset({"pid"})]
    # picked papers win over the conversation's paper, as before
    chat.ask(conversation, "what do the contract documents say about the pump skid?", allowed_document_ids=ALL, model="claude",
             document_ids=frozenset({"blk"}))  # fmt: skip
    assert chat_lane["selected"][-1] == frozenset({"blk"})


# ------------------------------------------------------------------ D8: the one-paper path


def test_d8_the_one_paper_path_looks_at_one_part_of_a_grid_labelled_the_same_way(
    library,
):
    run, image = chat_tools.run_look_at_page({"document_id": "pid", "page": 1, "grid": 3, "part": 5}, allowed_document_ids=ALL,
                                             pages_used=[], parts_allowed=True)  # fmt: skip
    assert run.ok and image is not None and image.media_type == "image/png"
    source = run.sources_added[0]
    assert (
        source["read_from_image"]
        and not source["has_text_layer"]
        and page_pictures.VISUAL_WORDS in source["text"]
    )
    assert "part 5 of 9 of page 1" in source["section"]
    labelled, n = chat_claude_first._relabel_image_only_citations(
        "The pump [S1].", [source]
    )
    assert n == 1 and page_pictures.VISUAL_WORDS in labelled
    bad, none = chat_tools.run_look_at_page({"document_id": "pid", "page": 1, "grid": 3, "part": 10}, allowed_document_ids=ALL,
                                            pages_used=[], parts_allowed=True)  # fmt: skip
    assert not bad.ok and none is None and "parts are numbers from 1 to 9" in bad.note
    outside, nothing = chat_tools.run_look_at_page({"document_id": "secret", "page": 1, "grid": 2, "part": 1},
                                                   allowed_document_ids=ALL, pages_used=[])  # fmt: skip
    assert not outside.ok and nothing is None
    assert (
        chat_claude_first._doing("look_at_page", {"page": 28, "grid": 3, "part": 5})
        == "Looking at page 28 (picture, part 5)"
    )


def test_d8_a_part_of_a_page_is_only_for_the_connected_app_never_the_claude_api(
    library, drawn
):
    """Review A of #2169: off the app lane the tool has no grid, and a grid sent anyway draws nothing; the whole page is as before."""
    api_tools = chat_claude_first._available_tools(web_enabled=False)
    app_tools = chat_claude_first._available_tools(web_enabled=False, parts=True)
    assert (
        chat_tools.LOOK_AT_PAGE in api_tools
        and chat_tools.LOOK_AT_PAGE_PARTS not in api_tools
    )
    assert (
        chat_tools.LOOK_AT_PAGE_PARTS in app_tools
        and "grid" not in chat_tools.LOOK_AT_PAGE["input_schema"]["properties"]
    )
    run, image = chat_tools.dispatch("look_at_page", {"document_id": "pid", "page": 1, "grid": 3, "part": 5},
                                     allowed_document_ids=ALL, pages_used=[])  # fmt: skip
    assert (
        not run.ok and image is None and run.note == chat_tools.NO_PARTS and drawn == []
    )
    whole, picture = chat_tools.dispatch(
        "look_at_page",
        {"document_id": "pid", "page": 1},
        allowed_document_ids=ALL,
        pages_used=[],
    )
    assert (
        whole.ok and picture is not None and drawn == []
    )  # the whole page: the old renderer, unchanged


def test_d1_the_per_answer_picture_cap_holds(library, drawn):
    """At most PICTURES_PER_RUN (16) pictures in one answer, whatever the app asks for."""
    look = ("look_at_page", {"document_id": "pid", "page": 1, "grid": 2})
    host = Host([[look]] * 5, library / "mcp_host")
    run = _investigation(host)
    run.run([])
    assert agentic_rag.PICTURES_PER_RUN == 16
    assert run.result.pictures == 16 and len(drawn) == 4
    assert "not drawn: at most 16 pictures in one answer" in json.dumps(
        host.seen[5]["messages"]
    )


def test_d5_the_source_line_handed_to_the_app_says_it_is_a_visual_reading(
    library, drawn
):
    """The picture's source line in the request carries the visual-reading words (`Loop._reading_words`), as cited S and as C."""
    host = Host(
        [[("look_at_page", {"document_id": "pid", "page": 1})]], library / "mcp_host"
    )
    run = _investigation(host)
    run.run([])
    words = f"({chat_agentic.picture_sources.AI_READING_WORDS}; {page_pictures.VISUAL_WORDS})"
    assert words in host.seen[1]["messages"][0]["content"]
    assert agentic_rag.Loop._reading_words({"picture": True}).endswith(
        page_pictures.VISUAL_WORDS
    )
    assert page_pictures.VISUAL_WORDS not in agentic_rag.Loop._reading_words(
        {"ai_reading": True}
    )


def test_d8_the_grid_overlaps_and_draws_each_part_readable(library):
    import pymupdf

    parts = page_pictures.boxes(pymupdf.Rect(0, 0, 1200, 900), 3)
    assert (
        len(parts) == 9 and parts[0][2] > 400 and parts[1][0] < 400
    )  # neighbours overlap
    assert page_pictures.asked(3, None) == (3, [1, 2, 3, 4], [5, 6, 7, 8, 9])
    assert page_pictures.asked(1, [5]) == (1, [0], [])
    with pytest.raises(page_pictures.NotDrawn):
        page_pictures.asked(4, None)
    pictures = page_pictures.draw(library / "INV-PID-700.pdf", 1, grid=3, parts=[1, 9])
    assert [p.part for p in pictures] == [1, 9] and all(
        p.png.startswith(b"\x89PNG") for p in pictures
    )
    with pytest.raises(page_pictures.NotDrawn, match="no page 2"):
        page_pictures.draw(library / "INV-PID-700.pdf", 2)


def test_d1_a_picture_is_never_counted_as_characters_of_the_reading_limit():
    big = {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": "image/png",
            "data": "A" * 3_000_000,
        },
    }
    messages = [
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "x",
                    "content": [{"type": "text", "text": "t"}, big],
                }
            ],
        }
    ]
    assert agentic_rag.text_size(messages) < 300
    assert (
        claude_app_lane.chat_consented() == frozenset()
    )  # nothing consented outside a request to the app
