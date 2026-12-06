"""Follow-up of #2162 (its privacy reviewer's findings), the Claude-first chat path. Faked Claude transport (no network), invented
documents and names only.

1. The send-gate check chat asks AHEAD (to decide whether a tool's note may NAME a document, and now whether a passage may go):
   (a) writes no line to the spend / consent ledger, and (b) is asked in the same lane context as the request itself
   (`claude_host.send_lane`: the connected Claude app's own rules, e.g. `claude_app_lane.register_allowed`, apply exactly as at
   send time).
2. A passage from a document the gate would refuse on this turn's lane is left out of what is sent and counted ("3 passages from
   2 documents were left out because they are not approved to be sent to Claude"), to Claude AND to the person (a notice), never
   named, and never refuses the WHOLE turn; the same check `list_cited_standards` names by (one helper)."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import (
    chat_claude_first,
    chat_coverage,
    chat_tools,
    claude_app_lane,
    claude_approved,
    claude_host,
    db,
    fts_index,
)
from app import reasoning_provider as rp
from app.config import settings
from app.main import app
from tests.test_chat import temp_storage  # noqa: F401 - the fixture is autouse
from tests.test_chat_claude_first import _ask, _on, _text, _tool_use
from tests.test_o14_chat_privacy_followup import _approve, _doc, _watched

pytestmark = pytest.mark.usefixtures("temp_storage")

#: the register's file NAME only (built from parts, as test_1584 does); no test reads that file
REGISTER_NAME = "Engineering_Deliverable" + "s.pdf"
#: words both invented standards hold, so one search finds a passage in each
WORDS = "invented gasket seating stress quillon"
OK_NAME, NO_NAME = (
    "Invented Approved Rulebook.pdf",
    "Invented Unlisted Rulebook QZ-77.pdf",
)


@pytest.fixture(autouse=True)
def _review_schema(temp_storage):  # noqa: F811 - after the chat storage: the standards' tables
    from app import submittal_review

    submittal_review.ensure_schema()


def _ledger(tmp_path):
    path = tmp_path / "spend-ledger.jsonl"
    path.write_text("")
    return path


def _api_engine():
    return rp.ClaudeProvider(settings.claude_reasoning_model)


def _app_engine(tmp_path):
    return claude_host.HostProvider(claude_host.CHAT, root=tmp_path / "mcp_host")


# ------------------------------------------------------------------ 1(a). asking ahead writes nothing


def test_asking_the_gate_ahead_writes_no_line_to_the_spend_or_consent_ledger(
    monkeypatch, tmp_path
):
    ledger = _ledger(tmp_path)
    monkeypatch.setattr(settings, "claude_spend_log", ledger)
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    ok = _doc("std_ok", OK_NAME, "COMPANY_STANDARD")
    no = _doc("std_no", NO_NAME, "COMPANY_STANDARD")
    _approve(ok)
    for engine in (_api_engine(), _app_engine(tmp_path)):
        may_send = chat_claude_first._gate_lets_through(engine, set())
        assert may_send({ok, no, "doc_absent"}) == {
            ok
        }  # the premise: one refused as not approved, one as unknown
    assert ledger.read_text() == "", (
        "asking the send gate ahead wrote to the spend / consent ledger"
    )
    assert claude_approved.sent_documents() == []  # and nothing was recorded as sent


# ------------------------------------------------------------------ 1(b). asked in the request's own lane


def test_the_lane_a_request_is_gated_in_is_one_answer():
    with claude_host.send_lane(_app_engine_bare()):
        assert claude_app_lane.in_app_request()
    with claude_host.send_lane(_api_engine()):
        assert not claude_app_lane.in_app_request()


def _app_engine_bare():
    return claude_host.HostProvider(claude_host.CHAT)


def test_asking_ahead_uses_the_connected_apps_own_rules_exactly_as_at_send_time(
    monkeypatch, tmp_path
):
    """The register's built-in name block is lifted for the connected Claude app only (owner, #1584, 1 Dec 2026 21:45 PKT): the
    check ahead lets it through on the app's lane and refuses it on the Claude API's, as the request itself would be."""
    monkeypatch.setattr(settings, "claude_app_register_allowed", True)
    reg = _doc("doc_reg", REGISTER_NAME, "")
    with claude_approved.per_request_consent(
        [reg]
    ):  # the person picked it: only the lane's own rules decide
        assert chat_claude_first._gate_lets_through(_app_engine(tmp_path), set())(
            {reg}
        ) == {reg}
        assert (
            chat_claude_first._gate_lets_through(_api_engine(), set())({reg})
            == frozenset()
        )
        # the same answers as the gate gives at send time, in the lane each request is sent in
        with claude_approved.carrying([reg]):
            with claude_host.send_lane(_app_engine(tmp_path)):
                assert claude_approved.refusal() is None
            with claude_host.send_lane(_api_engine()):
                assert claude_approved.refusal() is not None


def test_the_connected_app_gates_its_request_in_the_same_lane(monkeypatch, tmp_path):
    """`HostProvider.reason` asks the gate through `claude_host.send_lane`, the call the check ahead makes: never two answers."""
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    monkeypatch.setattr(settings, "claude_spend_log", _ledger(tmp_path))
    blocked = _doc("std_blocked", "invented-marked.pdf", "COMPANY_STANDARD")
    (settings.data_dir / claude_approved.BLOCK_FILE_NAME).write_text(
        json.dumps({"blocked_names": ["invented-marked"]})
    )
    seen = []
    real = claude_host.send_lane
    monkeypatch.setattr(
        claude_host, "send_lane", lambda engine: seen.append(engine) or real(engine)
    )
    engine = _app_engine(tmp_path)
    packet = rp.Packet(
        prompt="invented", num_ctx=1000, num_predict=10, temperature=0.0, step="chat"
    )
    with claude_approved.carrying([blocked]), pytest.raises(Exception):
        engine.reason(packet)
    assert seen == [engine]


# ------------------------------------------------------------------ 2. passages through the same gate


def _whole_library(monkeypatch, tmp_path):
    _on(monkeypatch, tmp_path)
    monkeypatch.setattr(settings, "claude_approved_list_enforced", True)
    # a small test library would otherwise be listed as "selected papers" in the first message
    monkeypatch.setattr(chat_coverage, "selected_block", lambda _ids: "")
    monkeypatch.setattr(chat_coverage, "one_paper_block", lambda _ids: "")


ONE_OF_ONE = "1 passage from 1 document was left out because it is not approved to be sent to Claude"
THREE_OF_TWO = "3 passages from 2 documents were left out because they are not approved to be sent to Claude"


def _names_any(notices, *ids) -> bool:
    said = json.dumps(notices or [])
    return any(n in said for n in (*ids, OK_NAME, NO_NAME, "QZ-77", "Rulebook"))


def _more(doc_id: str, text: str) -> None:
    """A second passage of an invented document."""
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO chunks (id,document_id,filename,ordinal,page_start,page_end,section,kind,text,token_count,
               content_hash,retrievable) VALUES (?,?,?,1,2,2,NULL,'prose',?,1,?,1)""",
            (f"{doc_id}-c2", doc_id, NO_NAME, text, f"h2-{doc_id}"),
        )
    fts_index.index_document(doc_id)


def _two_rulebooks():
    ok = _doc(
        "std_ok",
        OK_NAME,
        "COMPANY_STANDARD",
        text=f"Clause 4.2 {WORDS} shall be 40 MPa for the approved book.",
    )
    no = _doc(
        "std_no",
        NO_NAME,
        "COMPANY_STANDARD",
        text=f"Clause 7.1 {WORDS} shall be 55 MPa in the unlisted book.",
    )
    _approve(ok)  # the second book is held and readable, but not approved to send
    return ok, no


def _turn(
    monkeypatch, scripted, seen, question="what seating stress do the rule books give"
):
    _watched(monkeypatch, scripted, seen)
    client = TestClient(app)
    convo = client.post("/api/conversations").json()["id"]
    return _ask(client, convo, question, tier="generated")


def test_a_passage_the_gate_refuses_is_left_out_and_counted_and_the_turn_still_answers(
    monkeypatch, tmp_path
):
    _whole_library(monkeypatch, tmp_path)
    ok, no = _two_rulebooks()
    found = chat_tools.run_search_documents(
        {"query": WORDS}, allowed_document_ids=frozenset({ok, no})
    )
    assert {s["document_id"] for s in found.sources_added} == {
        ok,
        no,
    }  # the premise: the search finds a passage in each
    seen: list = []
    body = _turn(
        monkeypatch,
        [
            _tool_use("search_documents", {"query": WORDS}),
            _text(f'The approved book says [S1 "{WORDS} shall be 40 MPa"].'),
        ],
        seen,
    )
    assert len(seen) == 2, (
        body
    )  # the request after the tool went out: the whole turn was not refused
    sent, carried = seen[1]
    assert ok in (carried or ()) and "40 MPa" in sent
    assert (
        no not in (carried or ()) and "55 MPa" not in sent
    )  # left out of what is sent
    assert NO_NAME not in sent and "QZ-77" not in sent  # never named
    assert ONE_OF_ONE in sent  # counted, to Claude
    # and to the person, the same sentence, once
    assert (body.get("notices") or []).count(ONE_OF_ONE + ".") == 1, body
    assert not _names_any(body.get("notices"), ok, no)
    assert body.get("answer_type") != "model_unavailable" and "40 MPa" in (
        body.get("answer") or ""
    ), body
    lines = [
        json.loads(x)
        for x in (tmp_path / "spend.jsonl").read_text().splitlines()
        if x.strip()
    ]
    assert lines and not any(x.get("refused") for x in lines), (
        "a refusal was written: the turn's request was refused"
    )


def test_with_every_passage_refused_the_model_is_told_no_results_and_the_count(
    monkeypatch, tmp_path
):
    _whole_library(monkeypatch, tmp_path)
    _ok, no = _two_rulebooks()
    _approve()  # neither book approved
    _more(
        no, f"Table 9 lists {WORDS} values for class 600 flanged joints, see note 3."
    )  # 3 passages from 2 documents
    seen: list = []
    body = _turn(
        monkeypatch,
        [
            _tool_use("search_documents", {"query": WORDS}),
            _text("Nothing may be read here."),
        ],
        seen,
    )
    assert len(seen) == 2, body
    sent, carried = seen[1]
    assert (
        not ({_ok, no} & set(carried or ()))
        and "MPa" not in sent
        and NO_NAME not in sent
    )
    assert "no results" in sent and THREE_OF_TWO in sent
    assert (body.get("notices") or []).count(THREE_OF_TWO + ".") == 1, body
    assert not _names_any(body.get("notices"), _ok, no)


def test_a_paper_the_gate_refuses_is_not_read_and_not_declared(monkeypatch, tmp_path):
    _whole_library(monkeypatch, tmp_path)
    _ok, no = _two_rulebooks()
    seen: list = []
    body = _turn(
        monkeypatch,
        [
            _tool_use("read_document", {"document_id": no}),
            _text("That book may not be read."),
        ],
        seen,
    )
    assert len(seen) == 2, body
    sent, carried = seen[1]
    assert no not in (carried or ()) and "55 MPa" not in sent and NO_NAME not in sent
    assert chat_tools.LEFT_OUT_PAPER in sent
    assert any(
        st.get("label") == chat_tools.LEFT_OUT_LABEL for st in body.get("steps") or []
    ), body


def test_a_refused_page_is_never_drawn():
    pages: list = []
    run, image = chat_tools.dispatch("look_at_page", {"document_id": "doc_x", "page": 1}, allowed_document_ids=frozenset({"doc_x"}),
                                     pages_used=pages, may_send=lambda _ids: frozenset())  # fmt: skip
    assert (
        image is None
        and pages == []
        and run.note == chat_tools.LEFT_OUT_PAPER
        and not run.ok
    )


def test_the_cited_standards_tool_gives_no_passage_of_a_standard_the_gate_refuses(
    monkeypatch, tmp_path
):
    """Gate first: with its own citation lines as passages, an unapproved held standard used to give its first passage anyway."""
    _whole_library(monkeypatch, tmp_path)
    held = _doc("std_held", "Invented Company Q Standard.pdf", "COMPANY_STANDARD", document_number="QQX-STD-210",
                text="Invented held standard body text 61 MPa.")  # fmt: skip
    sub = _doc(
        "sub_1", "invented-sheet.pdf", "CONTRACTOR_SUBMITTAL", text="Per QQX-STD-210."
    )
    _approve(sub)  # the sheet only
    scope = frozenset({sub, held})
    ungated = chat_tools.run_list_cited_standards(
        {"document_id": sub}, allowed_document_ids=scope
    )
    assert held in {
        s["document_id"] for s in ungated.sources_added
    }  # the premise: the standard gives a passage
    may_send = chat_claude_first._gate_lets_through(_api_engine(), set())
    gated, _ = chat_tools.dispatch("list_cited_standards", {"document_id": sub}, allowed_document_ids=scope, pages_used=[],
                                   may_send=may_send)  # fmt: skip
    assert (
        held not in {s["document_id"] for s in gated.sources_added}
        and held not in gated.named_documents
    )
    assert (
        "Invented Company Q Standard" not in gated.note
        and "1 more held or possible standard(s) not named here" in gated.note
    )


def test_through_gate_keeps_what_may_go_and_counts_the_rest_by_number_only():
    run = chat_tools.ToolRun("search_documents", {}, "Searched your documents", True, [
        {"document_id": "a", "text": "kept"}, {"document_id": "b", "text": "gone"}, {"document_id": "b", "text": "gone too"},
    ], note="3 found", named_documents=["a", "b"], context_documents=["b"])  # fmt: skip
    out = chat_tools.through_gate(run, lambda ids: frozenset(ids) & {"a"})
    assert [s["text"] for s in out.sources_added] == ["kept"]
    assert out.named_documents == ["a"] and out.context_documents == []
    assert (
        out.caveat
        == "2 passages from 1 document were left out because they are not approved to be sent to Claude"
    )
    assert out.left_out_passages == 2 and out.left_out_documents == ["b"]
    nothing = chat_tools.through_gate(
        chat_tools.ToolRun(
            "search_documents",
            {},
            "x",
            True,
            [{"document_id": "b", "text": "gone"}],
            note="1 found",
        ),
        lambda _ids: frozenset(),
    )
    assert (
        nothing.sources_added == [] and nothing.note == ""
    )  # the note's counts no longer hold: not handed over
    whole = chat_tools.ToolRun(
        "search_documents",
        {},
        "x",
        True,
        [{"document_id": "a", "text": "kept"}],
        note="1 found",
    )
    assert (
        chat_tools.through_gate(whole, lambda ids: frozenset(ids)).caveat == ""
    )  # nothing left out: nothing said


def test_no_notice_when_nothing_is_left_out(monkeypatch, tmp_path):
    _whole_library(monkeypatch, tmp_path)
    ok, no = _two_rulebooks()
    _approve(ok, no)  # both books may go
    seen: list = []
    body = _turn(
        monkeypatch,
        [
            _tool_use("search_documents", {"query": WORDS}),
            _text(f'The books say [S1 "{WORDS}"].'),
        ],
        seen,
    )
    assert len(seen) == 2 and "left out" not in seen[1][0], body
    assert not any("left out" in n for n in body.get("notices") or []), body


def test_a_paper_left_out_is_told_to_the_person_by_number():
    assert (
        chat_tools.left_out_words(0, 1)
        == "1 document was left out because it is not approved to be sent to Claude"
    )
    assert (
        chat_tools.left_out_words(0, 2)
        == "2 documents were left out because they are not approved to be sent to Claude"
    )
    told = chat_claude_first._told(
        {"notices": ["Earlier."]}, {"passages": 0, "documents": {"doc_x"}}
    )
    assert told["notices"] == [
        "Earlier.",
        "1 document was left out because it is not approved to be sent to Claude.",
    ]
    assert (
        chat_claude_first._told({}, {"passages": 0, "documents": set()}) == {}
    )  # nothing left out: nothing said


def test_a_passage_that_names_no_document_is_left_out_and_counted():
    """Fail closed: the gate cannot be asked about a passage with no document id, so it never goes."""
    asked = []
    run = chat_tools.ToolRun(
        "search_documents",
        {},
        "x",
        True,
        [
            {"document_id": "a", "text": "kept"},
            {"text": "no id"},
            {"document_id": "", "text": "empty id"},
        ],
    )
    out = chat_tools.through_gate(
        run, lambda ids: asked.append(set(ids)) or frozenset(ids)
    )
    assert [s["text"] for s in out.sources_added] == ["kept"] and asked == [{"a"}]
    assert out.left_out_passages == 2
    assert (
        out.caveat
        == "2 passages from 1 document were left out because they are not approved to be sent to Claude"
    )
