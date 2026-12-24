"""Goal 8: a chart of the library's documents by kind or role is drawn from the app's OWN counts, on every chat engine, and marked
"counted by code" only from the server's record (`chat_library_counts`). Invented documents, people and values only.

Acceptance points, written before the code:
  A1 the tool's counts by kind equal GET /api/classification/coverage's for the same person (an administrator: every document);
  A2 a narrow person gets only the counts of the documents they may open, the answer states "documents you can open: N", and no
     title, id or file name is in anything the tool returns;
  A3 a chart whose values equal the tool's counts is "counted" in the server's out-of-band record (keyed by the block's hash), on
     the grammar's ```visual block and on an older ```chart block; one altered number and it is not;
  A4 an AI-written "check" or "counted" in the block is never what marks it: without this turn's tool result nothing is counted;
  A5 the connected app's reply as the app writes it (a sentence, a fenced JSON block, a closing line; and a JSON reply with its
     visuals beside the text) goes through the lane's real reader and the final step marks the chart counted;
  A6 the tool is offered on the Claude chat lanes (Claude-first, the app's investigation) and its result carries no document;
     a pure "documents by kind" question is answered by code on every engine, Local included, with its chart counted;
  A7 the new module opens no socket (the containment test lists every module that may).
"""

from __future__ import annotations

import inspect
import json

import pytest

from app import (
    access,
    chat_agentic,
    chat_claude_first,
    chat_visual_blocks,
    classification,
    claude_host,
    db,
)
from app import (
    chat_library_counts as LC,
)
from app.config import settings

NOW = "2026-12-16T00:00:00Z"

#: invented library: (id, register kind, role, granted to the narrow person)
DOCS = (
    *((f"ctr{i}", "contract", "CONTRACT_DOCUMENT", i < 3) for i in range(12)),
    *((f"std{i}", None, "COMPANY_STANDARD", i < 5) for i in range(23)),
    *((f"ds{i}", "datasheet", "CONTRACTOR_SUBMITTAL", False) for i in range(17)),
    *((f"pr{i}", "procedure", None, i < 2) for i in range(14)),
    ("reg", "other", None, False),  # a register-like list: counted like any document, never named
)


@pytest.fixture(autouse=True)
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "counts.sqlite")
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_DISABLED)
    db.reset_connection()
    db.init_db()
    with db.connect() as conn:
        for uid, role_id, kind in (("u-admin", "role-adm", "capability"), ("u-narrow", "role-narrow", "discipline")):
            conn.execute("INSERT INTO users (id,email,display_name,password_hash,created_at) VALUES (?,?,?,?,?)",
                         (uid, f"{uid}@invented.test", uid, "h", NOW))
            conn.execute("INSERT OR IGNORE INTO roles (id,name,description,kind,created_at) VALUES (?,?,?,?,?)",
                         (role_id, "admin" if kind == "capability" else "Invented discipline", "x", kind, NOW))
            conn.execute("INSERT INTO user_roles (user_id,role_id,granted_at) VALUES (?,?,?)", (uid, role_id, NOW))
        for doc, kind, role, narrow in DOCS:
            conn.execute("INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at)"
                         " VALUES (?,?,?,1,?,'ready',1,?)", (doc, f"INV-FILE-{doc}{'-9999' if role == 'COMPANY_STANDARD' else ''}.pdf", f"sha-{doc}", f"{doc}.pdf", NOW))
            if kind or role:
                conn.execute("INSERT INTO document_classification (document_id,register_kind,document_role,suggested_by)"
                             " VALUES (?,?,?,'rules')", (doc, kind, role))
            for role_id in ("role-adm", *(("role-narrow",) if narrow else ())):
                conn.execute("INSERT INTO document_role_access (document_id,role_id,permission,granted_at) VALUES (?,?,'read',?)",
                             (doc, role_id, NOW))
    yield
    db.reset_connection()


def scope(uid: str) -> access.AccessScope:
    return access.scope_for_user(uid)


# ------------------------------------------------------------------------------------------------ A1, A2


def test_a1_counts_by_kind_equal_the_coverage_for_an_administrator():
    s = scope("u-admin")
    got = LC.counts(s.allowed_document_ids)
    coverage = classification.coverage(s)
    assert got["by_kind"] == coverage["by_kind"]
    assert got["documents"] == sum(r["count"] for r in coverage["by_kind"]) == len(DOCS)
    assert got["boundary"] == f"documents you can open: {len(DOCS)}"
    roles = {r["role"]: r["count"] for r in got["by_role"]}
    assert roles == {"CONTRACT_DOCUMENT": 12, "COMPANY_STANDARD": 23, "CONTRACTOR_SUBMITTAL": 17, None: 15}
    assert sum(r["count"] for r in got["by_kind_role"]) == len(DOCS)
    assert "design" not in {r["kind"] for r in got["by_kind_role"]}  # shown as one "Type unclear", as in the count by kind


def test_a2_a_narrow_person_gets_only_their_counts_and_no_names():
    s = scope("u-narrow")
    got = LC.counts(s.allowed_document_ids)
    assert got["by_kind"] == classification.coverage(s)["by_kind"]
    kinds = {r["kind"]: r["count"] for r in got["by_kind"]}
    assert (kinds["contract"], kinds["standard"], kinds["procedure"], kinds["datasheet"]) == (3, 5, 2, 0)
    assert got["documents"] == 10 and got["boundary"] == "documents you can open: 10"
    text = LC.tool_text(got)
    assert "documents you can open: 10" in text.lower()
    everything = text + json.dumps(got)
    for doc, *_ in DOCS:
        assert f"INV-FILE-{doc}" not in everything
    assert "INV-FILE" not in everything and "sha-" not in everything
    for word in ("ctr0", "std0", "pr0", "reg"):
        assert f'"{word}"' not in everything and f" {word} " not in f" {text} "


# ------------------------------------------------------------------------------------------------ A3, A4

def _visual(rows, *, title="Documents by kind"):
    return {"v": 1, "kind": "chart", "title": title, "sources": [],
            "data": {"fields": [{"name": "Kind", "type": "nominal"}, {"name": "Documents", "type": "quantitative"}], "rows": rows},
            "layers": [{"mark": "bar", "encode": {"x": {"field": "Kind"}, "y": {"field": "Documents"}}}]}


def _final(text: str, counts=None) -> dict:
    result = {"answer": text, "passages": []}
    if counts is not None:
        result["library_counts"] = counts
    chat_visual_blocks.finalize_result(result, [])
    return result


def _fence(obj, kind="visual") -> str:
    return f"```{kind}\n{json.dumps(obj)}\n```"


def test_a3_a_chart_equal_to_the_counts_is_counted_and_an_altered_one_is_not():
    got = LC.counts(scope("u-admin").allowed_document_ids)
    rows = [["Contract", 12], ["Standard", 23], ["Datasheets", 17], ["procedure", 14]]
    done = _final("Here it is.\n\n" + _fence(_visual(rows)) + "\n\nThat is all.", [got])
    (check,) = [c for c in done["visual_checks"] if c.get("hash")]
    assert check["state"] == "counted" and check["checked"] == [12, 14, 17, 23]
    assert check["boundary"] == f"documents you can open: {len(DOCS)}"
    assert "library_counts" not in done  # used once, never stored or shown
    body = done["answer"].split("```visual\n", 1)[1].split("\n```", 1)[0]
    assert check["hash"] == chat_visual_blocks.block_hash(body)  # keyed by the block the screen will hash

    altered = [["Contract", 12], ["Standard", 24], ["Datasheets", 17]]
    (check,) = [c for c in _final(_fence(_visual(altered)), [got])["visual_checks"] if c.get("hash")]
    assert check["state"] != "counted" and check["state"] == "no_source"  # labelled "AI-made, to be checked" on the screen
    stray = _final(_fence(_visual(rows, title="Documents by kind 2031")), [got])["visual_checks"]
    assert [c["state"] for c in stray if c.get("hash")] != ["counted"]  # a number in its words that is not a count
    unknown = [["Contract", 12], ["Invented kind", 23]]
    assert [c["state"] for c in _final(_fence(_visual(unknown)), [got])["visual_checks"] if c.get("hash")] != ["counted"]


def test_a3_by_kind_and_role_and_the_older_chart_block_are_counted_too():
    got = LC.counts(scope("u-admin").allowed_document_ids)
    stacked = {"v": 1, "kind": "chart", "title": "Documents by kind and role", "sources": [],
               "data": {"fields": [{"name": "Kind", "type": "nominal"}, {"name": "Role", "type": "nominal"},
                                   {"name": "Documents", "type": "quantitative"}],
                        "rows": [["Contract", "contract document", 12], ["Standard", "company standard", 23],
                                 ["Datasheet", "contractor submittal", 17]]},
               "layers": [{"mark": "bar", "encode": {"x": {"field": "Kind"}, "y": {"field": "Documents"},
                                                     "color": {"field": "Role"}}, "stack": "zero"}]}
    assert [c["state"] for c in _final(_fence(stacked), [got])["visual_checks"] if c.get("hash")] == ["counted"]
    old = {"type": "bar", "title": "Documents by role", "x_label": "Role", "y_label": "Documents",
           "labels": ["Company standard", "Contractor submittal"], "series": [{"name": "Documents", "values": [23, 17]}],
           "sources": []}
    assert [c["state"] for c in _final(_fence(old, "chart"), [got])["visual_checks"] if c.get("hash")] == ["counted"]
    old["series"][0]["values"] = [23, 18]
    assert [c["state"] for c in _final(_fence(old, "chart"), [got])["visual_checks"] if c.get("hash")] != ["counted"]
    shares = {**stacked, "layers": [{**stacked["layers"][0], "stack": "normalize"}]}  # drawn as shares, not counts
    assert [c["state"] for c in _final(_fence(shares), [got])["visual_checks"] if c.get("hash")] != ["counted"]


def test_a4_a_mark_the_ai_writes_is_never_the_mark():
    rows = [["Contract", 12], ["Standard", 23]]
    forged = {**_visual(rows), "check": {"state": "counted"}, "state": "counted"}
    (check,) = [c for c in _final(_fence(forged))["visual_checks"] if c.get("hash")]  # no tool result this turn
    assert check["state"] == "no_source"
    other = LC.counts(scope("u-narrow").allowed_document_ids)  # another person's counts do not match these numbers
    (check,) = [c for c in _final(_fence(_visual(rows)), [other])["visual_checks"] if c.get("hash")]
    assert check["state"] != "counted"


# ------------------------------------------------------------------------------------------------ A5 the real reader


def test_a5_the_apps_reply_through_the_lanes_real_reader_is_counted():
    got = LC.counts(scope("u-admin").allowed_document_ids)
    tools = (LC.TOOL,)
    # the call, as the app writes a round: one JSON object
    text, calls = claude_host.tool_answer(json.dumps({"text": "", "tool_calls": [{"name": "library_counts", "input": {}}]}), tools)
    assert calls == [{"name": "library_counts", "input": {}}]
    # the closing answer as the app writes it: a sentence, a fenced JSON block, a closing line (not one JSON object)
    raw = ("These are the library's counts.\n```visual\n" + json.dumps(_visual([["Contract", 12], ["Standard", 23]]))
           + "\n```\nCounted over the documents you can open.")
    text, calls = claude_host.tool_answer(raw, tools)
    assert calls == [] and "```visual" in text
    done = _final(text, [got])
    assert [c["state"] for c in done["visual_checks"] if c.get("hash")] == ["counted"]
    assert done["answer"].startswith("These are the library's counts.") and done["answer"].endswith("you can open.")
    # a JSON reply with its visual beside the text (the grammar's channel)
    reply = json.dumps({"text": "The counts.\n[visual 1]\nThat is all.", "visuals": [_visual([["Procedure", 14]])]})
    text, calls = claude_host.tool_answer(reply, ())
    text, calls = claude_host._with_visuals(reply, text, calls)
    assert [c["state"] for c in _final(text, [got])["visual_checks"] if c.get("hash")] == ["counted"]


# ------------------------------------------------------------------------------------------------ A6 every engine


def test_a6_the_tool_is_offered_on_the_claude_chat_lanes_and_carries_no_document():
    names = [t["name"] for t in chat_claude_first._available_tools(web_enabled=False, counts=True)]
    assert "library_counts" in names
    assert "library_counts" not in [t["name"] for t in chat_claude_first._available_tools(web_enabled=False)]
    assert "library_counts" in [t["name"] for t in chat_agentic.TOOLS]
    assert "library_counts" not in chat_claude_first.system_prompt() and "library_counts" in chat_agentic.SYSTEM
    allowed = scope("u-narrow").allowed_document_ids
    api = chat_agentic.ChatInvestigation("k", "q", readable=allowed, selected=None, provider=object(), counts_scope=allowed)
    assert "library_counts" not in [t["name"] for t in api.offered_tools()]  # not the connected app: never offered
    assert api.run_tool("library_counts", {}) == "unknown tool" and api.library_counts == []
    run = chat_agentic.ChatInvestigation("k", "q", readable=allowed, selected=None, provider=_AppLane(), counts_scope=allowed)
    assert "library_counts" in [t["name"] for t in run.offered_tools()]
    words = run.run_tool("library_counts", {})
    assert "documents you can open: 10" in words.lower()
    assert run.sources == [] and len(run.library_counts) == 1  # nothing became a source, the counts are kept for the check


class _AppLane:
    """Stands in for the connected Claude app's provider (`claude_host.HostProvider`) in `agentic_rag.app_lane`."""


@pytest.fixture(autouse=True)
def _app_lane_class(monkeypatch):
    monkeypatch.setattr(claude_host, "HostProvider", _AppLane)


class _Engine(_AppLane):
    """The Claude-first loop's provider, scripted: round 1 calls library_counts, round 2 answers with a chart of the counts."""

    def __init__(self, chart):
        self.chart, self.packets = chart, []

    def stream(self, packet, on_text, cancel=None):
        from app import reasoning_provider as rp

        self.packets.append(packet)
        if len(self.packets) == 1:
            blocks = ({"type": "tool_use", "id": "t1", "name": "library_counts", "input": {}},)
            return rp.Response(text="", provider="claude", model_tag="claude-test", digest="d", prompt_sha256="p",
                               content_blocks=blocks, finish_reason="tool_use", cost_usd=0.0)
        text = "The counts by kind.\n\n" + _fence(self.chart) + "\n\nCounted by the app."
        return rp.Response(text=text, provider="claude", model_tag="claude-test", digest="d", prompt_sha256="p",
                           finish_reason="stop", cost_usd=0.0)


def test_a6_claude_first_calls_the_tool_and_its_chart_is_counted(monkeypatch):
    from app import reasoning_provider as rp

    allowed = scope("u-narrow").allowed_document_ids
    engine = _Engine(_visual([["Contract", 3], ["Standard", 5], ["Procedure", 2]]))
    monkeypatch.setattr(chat_claude_first, "wants_claude_first", lambda _p: True)
    monkeypatch.setattr("app.chat_model.provider", lambda _p: engine)
    monkeypatch.setattr(rp, "ClaudeProvider", _Engine)
    result = chat_claude_first.answer("a bar chart of my documents by kind, and which matter most", history="",
                                      allowed_document_ids=frozenset(), web_enabled=False, preference="claude",
                                      counts_scope=allowed)
    assert result is not None and result["library_counts"][0]["documents"] == 10
    assert "library_counts" in [t["name"] for t in engine.packets[0].tools] and LC.PROMPT_LINE in engine.packets[0].system
    second = engine.packets[1].messages[-1]["content"][0]
    assert second["type"] == "tool_result" and "documents you can open: 10" in second["content"][0]["text"].lower()
    assert "INV-FILE" not in json.dumps(engine.packets[1].messages)
    chat_visual_blocks.finalize_result(result, [])
    assert [c["state"] for c in result["visual_checks"] if c.get("hash")] == ["counted"]


@pytest.mark.parametrize("question, axis", [
    ("Draw a bar chart of the documents by kind", "Kind"),
    ("show me a breakdown of the library by role", "Role"),
    ("chart of documents by kind and role", "contract document"),
])
def test_a6_a_pure_question_is_counted_by_code_on_every_engine(question, axis):
    allowed = scope("u-narrow").allowed_document_ids
    result = LC.answer(question, allowed_document_ids=allowed)
    assert result is not None and result["answer_type"] == "metadata"
    assert "documents you can open: 10" in result["answer"] and "INV-FILE" not in result["answer"]
    assert f'"name": "{axis}"' in result["answer"] or f'"x_label": "{axis}"' in result["answer"] or f'"{axis}"' in result["answer"]
    chat_visual_blocks.finalize_result(result, [])
    assert [c["state"] for c in result["visual_checks"] if c.get("hash")] == ["counted"]


def test_a6_the_grammar_off_writes_the_older_chart_block_and_it_is_counted(monkeypatch):
    monkeypatch.setattr(settings, "chat_visual_grammar_enabled", False)
    result = LC.answer("bar chart of the documents by kind", allowed_document_ids=scope("u-admin").allowed_document_ids)
    assert "```chart" in result["answer"]
    chat_visual_blocks.finalize_result(result, [])
    assert [c["state"] for c in result["visual_checks"] if c.get("hash")] == ["counted"]


def test_a6_the_grammar_on_writes_a_visual_block_and_it_is_counted(monkeypatch):
    monkeypatch.setattr(settings, "chat_answer_shape_enabled", True)
    monkeypatch.setattr(settings, "chat_visual_grammar_enabled", True)
    result = LC.answer("chart of documents by kind and role", allowed_document_ids=scope("u-admin").allowed_document_ids)
    assert "```visual" in result["answer"]
    chat_visual_blocks.finalize_result(result, [])
    (check,) = [c for c in result["visual_checks"] if c.get("hash")]
    assert check["state"] == "counted" and check["v1"]["kind"] == "chart" and check["v1"].get("drawn")


@pytest.mark.parametrize("question", [
    "chart of the design pressure by kind of valve",  # content, not the library's counts
    "how many contracts mention hydrotest by type",
    "documents by kind uploaded today",  # a narrowing the count does not apply
    "what is a document type",
    "bar chart of the pump curve",
])
def test_a6_other_questions_are_left_to_the_normal_answer(question):
    assert LC.answer(question, allowed_document_ids=scope("u-admin").allowed_document_ids) is None


def test_a6_through_chat_ask_on_the_local_engine(monkeypatch):
    from app import chat

    def no_model(*_a, **_k):
        raise AssertionError("no model is asked for a count")

    monkeypatch.setattr("app.answer.answer", no_model)
    allowed = scope("u-narrow").allowed_document_ids
    conv = chat.create_conversation("counts")
    out = chat.ask(conv["id"], "Draw a bar chart of the documents by kind", allowed_document_ids=allowed, model="local")
    assert out["answer_type"] == "metadata" and "documents you can open: 10" in out["answer"]
    assert [c["state"] for c in out["visual_checks"] if c.get("hash")] == ["counted"]
    again = chat.get_messages(conv["id"], allowed_document_ids=allowed)
    stored = [m for m in again if m["role"] == "assistant"][-1]
    assert [c["state"] for c in stored["visual_checks"] if c.get("hash")] == ["counted"]
    assert "library_counts" not in json.dumps(stored)


# ------------------------------------------------------------------------------------------------ A7


def test_a7_the_module_opens_no_socket():
    import pathlib

    source = pathlib.Path(LC.__file__).read_text(encoding="utf-8")
    for word in ("socket", "http", "requests", "urllib", "reader_transport", "model_transport"):
        assert f"import {word}" not in source and f"from .{word}" not in source and f"from . import {word}" not in source


# ------------------------------------------------------------------------------------------------ G the second Gantt chart

GANTT = {"v": 1, "kind": "gantt", "title": "Invented milestones", "sources": [],
         "data": {"anchors": [{"id": "start", "label": "Provisional start", "date": "2031-01-05", "basis": "owner assumption"}],
                  "tasks": [{"id": "m1", "label": "Invented milestone one", "milestone": True, "depends": ["start"],
                             "date_basis": "calculated"},
                            {"id": "a1", "label": "Invented activity", "duration_days": 40, "depends": ["m1"],
                             "date_basis": "calculated"}]}}


@pytest.mark.parametrize("item", [
    json.dumps(GANTT),  # the visual's JSON written as text
    "```visual\n" + json.dumps(GANTT) + "\n```",  # ... inside its own fence
    {**GANTT, "kind": "Gantt"},  # its kind written with a capital
])
def test_g_a_second_gantt_written_as_text_or_with_a_capital_kind_is_drawn(monkeypatch, item):
    monkeypatch.setattr(settings, "chat_visual_grammar_enabled", True)
    text = chat_visual_blocks.place_visuals("Two schedules.\n[visual 1]\n[visual 2]", [GANTT, item])
    done = _final(text)
    assert "could not be read" not in done["answer"]
    drawn = [c for c in done["visual_checks"] if c.get("hash")]
    assert len(drawn) == 2 and all(c["v1"]["kind"] == "gantt" for c in drawn)


@pytest.mark.parametrize("item", ["not a visual", "[1, 2]", "```visual\n{broken\n```", json.dumps([GANTT])])
def test_g_anything_else_is_still_left_out_with_its_reason(monkeypatch, item):
    monkeypatch.setattr(settings, "chat_visual_grammar_enabled", True)
    done = _final(chat_visual_blocks.place_visuals("One schedule.", [GANTT, item]))
    assert "could not be read, so it was left out" in done["answer"]
    assert len([c for c in done["visual_checks"] if c.get("hash")]) == 1



class _Api:
    """The Claude API lane (not the connected app): asks for library_counts anyway, then answers."""

    def __init__(self):
        self.packets = []

    def stream(self, packet, on_text, cancel=None):
        from app import reasoning_provider as rp

        self.packets.append(packet)
        if len(self.packets) == 1:
            blocks = ({"type": "tool_use", "id": "t1", "name": "library_counts", "input": {}},)
            return rp.Response(text="", provider="claude", model_tag="claude-test", digest="d", prompt_sha256="p",
                               content_blocks=blocks, finish_reason="tool_use", cost_usd=0.0)
        return rp.Response(text="No counts here.", provider="claude", model_tag="claude-test", digest="d", prompt_sha256="p",
                           finish_reason="stop", cost_usd=0.0)


def test_a6_the_claude_api_lane_never_carries_the_tool_or_its_results(monkeypatch):
    from app import reasoning_provider as rp

    allowed = scope("u-admin").allowed_document_ids
    engine = _Api()
    monkeypatch.setattr(chat_claude_first, "wants_claude_first", lambda _p: True)
    monkeypatch.setattr("app.chat_model.provider", lambda _p: engine)
    monkeypatch.setattr(rp, "ClaudeProvider", _Api)
    result = chat_claude_first.answer("chart my documents by kind, and which matter most", history="",
                                      allowed_document_ids=frozenset(), web_enabled=False, preference="claude",
                                      counts_scope=allowed)
    assert result is not None and "library_counts" not in result
    sent = json.dumps([{"system": p.system, "tools": p.tools, "messages": p.messages} for p in engine.packets])
    for p in engine.packets:
        assert "library_counts" not in [t["name"] for t in p.tools] and "library_counts" not in p.system
    assert "COUNTED BY CODE" not in sent and "documents you can open" not in sent and str(len(DOCS)) + " " not in sent


# ------------------------------------------------------------------------------------------------ H history (review A of #2283)


def _capture_claude_first(monkeypatch, answer_with=None):
    """`chat_claude_first.answer` as `chat.ask` calls it: records the history it would send; answers `answer_with` (or nothing)."""
    seen: list[str] = []

    def fake(question, *, history, **_kw):
        seen.append(history)
        if answer_with is None:
            return None
        return {"question": question, "retrieval_mode": "claude_tools", "reranked": False, "candidates_considered": 0,
                "timings": {}, "answer_type": "general", "answer": answer_with["text"], "reason": None, "passages": [],
                "input_kind": "general", "provider": "claude", "model": "claude (through MCP)", "seconds": 0.0, "cost_usd": 0.0,
                "library_counts": answer_with["counts"]}

    monkeypatch.setattr(chat_claude_first, "answer", fake)
    return seen


def _api_turn_history(monkeypatch, conv_id, allowed) -> str:
    from app import chat

    seen = _capture_claude_first(monkeypatch)
    monkeypatch.setattr("app.answer.answer", lambda *a, **k: {"question": "q", "answer_type": "general", "answer": "ok",
                                                             "reason": None, "passages": [], "input_kind": "general",
                                                             "retrieval_mode": "none", "reranked": False, "timings": {},
                                                             "candidates_considered": 0, "examples": [], "seconds": 0.0})
    try:
        chat.ask(conv_id, "and what does that mean for the next review?", allowed_document_ids=allowed, model="claude")
    except Exception:  # noqa: BLE001 - only the history handed to the Claude lane is under test here
        pass
    assert seen, "the Claude lane was not asked"
    return "\n".join(seen)


def test_h_a_local_counts_turn_never_reaches_the_claude_api_as_history(monkeypatch):
    from app import chat

    allowed = scope("u-admin").allowed_document_ids
    conv = chat.create_conversation("counts")
    out = chat.ask(conv["id"], "Draw a bar chart of the documents by kind", allowed_document_ids=allowed, model="local")
    assert f"documents you can open: {len(DOCS)}" in out["answer"]
    sent = _api_turn_history(monkeypatch, conv["id"], allowed)
    assert "documents you can open" not in sent and "Counted by code" not in sent and "```" not in sent
    assert '"Documents"' not in sent and "23" not in sent


def test_h_an_app_turn_that_used_library_counts_never_reaches_the_claude_api_as_history(monkeypatch):
    from app import chat

    allowed = scope("u-admin").allowed_document_ids
    got = LC.counts(allowed)
    text = "The library by kind.\n\n" + _fence(_visual([["Contract", 12], ["Standard", 23]])) + "\n\nCounted for documents you can open."
    _capture_claude_first(monkeypatch, {"text": text, "counts": [got]})
    conv = chat.create_conversation("counts")
    out = chat.ask(conv["id"], "chart my documents by kind and tell me which matter most", allowed_document_ids=allowed,
                   model="claude")
    assert [c["state"] for c in out["visual_checks"] if c.get("hash")] == ["counted"]
    sent = _api_turn_history(monkeypatch, conv["id"], allowed)
    assert "documents you can open" not in sent and "The library by kind" not in sent and "23" not in sent


def test_h_a_chat_counts_answer_is_not_history_either(monkeypatch):
    from app import chat

    allowed = scope("u-admin").allowed_document_ids
    conv = chat.create_conversation("counts")
    out = chat.ask(conv["id"], "how many documents", allowed_document_ids=allowed, model="local")
    assert str(len(DOCS)) in out["answer"]
    assert str(len(DOCS)) not in _api_turn_history(monkeypatch, conv["id"], allowed)


# ------------------------------------------------------------------------------------------------ R a rework of a counts answer


def _no_model_sees(monkeypatch) -> list[str]:
    seen: list[str] = []

    def record(*args, **kwargs):
        seen.append(" ".join(str(a) for a in args) + " " + " ".join(str(v) for v in kwargs.values()))
        raise AssertionError("no model is asked to rework the library's counts")

    monkeypatch.setattr("app.chat_answers._generate", record)
    monkeypatch.setattr("app.answer.generate_from_passages", record)
    _capture_claude_first(monkeypatch)
    return seen


@pytest.mark.parametrize("rework", ["make that shorter", "summarise that in one line"])
def test_r_a_local_counts_turn_then_a_rework_on_the_claude_api_sends_nothing(monkeypatch, rework):
    from app import chat, chat_answers

    allowed = scope("u-admin").allowed_document_ids
    conv = chat.create_conversation("counts")
    chat.ask(conv["id"], "Draw a bar chart of the documents by kind", allowed_document_ids=allowed, model="local")
    seen = _no_model_sees(monkeypatch)
    out = chat.ask(conv["id"], rework, allowed_document_ids=allowed, model="claude")
    assert out["answer"] == chat_answers.COUNTS_NOT_REWORKED
    assert seen == []


def test_r_an_app_answer_that_used_the_counts_is_not_reworked_off_the_app_either(monkeypatch):
    from app import chat_answers

    previous = {"id": "m1", "role": "assistant", "text": "12 contracts, 23 standards",
                "payload": {"library_counted": True, "input_kind": "general"}}
    seen = _no_model_sees(monkeypatch)
    for kind in ("rewrite", "action"):
        out = chat_answers.rewrite(previous, styles=["shorter"], history="", preference="claude", question="shorter", kind=kind)
        assert out["answer"] == chat_answers.COUNTS_NOT_REWORKED
    assert seen == []


def test_r_on_the_connected_claude_app_the_counts_may_be_reworked(monkeypatch):
    from app import chat_answers, chat_model

    previous = {"id": "m1", "role": "assistant", "text": "12 contracts, 23 standards", "payload": {"input_kind": "corpus_question"}}
    assert chat_model.previous_text(previous) is None
    assert chat_model.previous_text(previous, app_lane=True) == previous["text"]
    prompts: list[str] = []
    monkeypatch.setattr("app.chat_answers._generate", lambda _s, prompt, *_a, **_k: prompts.append(prompt) or {"response": "short"})
    out = chat_answers.rewrite(previous, styles=["shorter"], history="", preference="claude", question="shorter", app_lane=True)
    assert out["answer"] == "short" and "23 standards" in prompts[0]


def test_r_records_and_withheld_answers_reach_no_model_on_any_lane():
    from app import chat_model

    for payload in ({"input_kind": "records_question"}, {"withheld": True}):
        message = {"id": "m", "role": "assistant", "text": "x", "payload": payload}
        assert chat_model.previous_text(message) is None and chat_model.previous_text(message, app_lane=True) is None


# ------------------------------------------------------------------------------------------------ R guard: every reader goes through one function

#: The functions that read earlier chat turns (`get_messages`, `last_answer`, `last_document_answer`), with why each is safe. A new
#: reader fails this test until it reads an earlier answer's text for a model only through `chat_model.previous_text`.
_READERS = {
    ("chat.py", "last_answer"): "returns the turn; its text reaches a model only through chat_answers.rewrite (previous_text)",
    ("chat.py", "last_document_answer"): "the same",
    ("chat_analyst.py", "_earlier"): "asks with the person's readable papers and `still_open`, then the gate for the papers behind each answer",
    ("chat.py", "ask"): "routing, ids and pages only; the text goes to rewrite (previous_text) or history (previous_text)",
    ("chat_model.py", "history"): "every turn through previous_text",
    ("main.py", "get_conversation"): "the screen, to the person; no model",
}


def _calls(tree, names):
    import ast

    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for n in ast.walk(fn):
                if isinstance(n, ast.Call):
                    f = n.func
                    name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
                    if name in names:
                        yield fn, n


def test_r_guard_every_reader_of_earlier_turns_is_listed():
    import ast
    import pathlib

    app = pathlib.Path(__file__).resolve().parents[1] / "app"
    found = set()
    for path in sorted(app.rglob("*.py")):
        tree = ast.parse(path.read_text())
        for fn, _call in _calls(tree, {"get_messages", "last_answer", "last_document_answer"}):
            found.add((str(path.relative_to(app)), fn.name))
    assert found == set(_READERS), f"a new reader of earlier chat turns: {sorted(found - set(_READERS))}"


def test_r_guard_an_earlier_answers_text_is_read_only_after_previous_text():
    import ast
    import pathlib

    app = pathlib.Path(__file__).resolve().parents[1] / "app"
    names = {"previous", "anchor", "earlier", "prior", "target", "last"}
    allowed = {("chat_answers.py", "rewrite"), ("chat_answers.py", "_within_budget"), ("chat_model.py", "previous_text")}
    reads = set()
    for path in sorted(app.glob("chat*.py")):
        tree = ast.parse(path.read_text())
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for n in ast.walk(fn):
                key = None
                if isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant) and n.slice.value == "text":
                    key = n.value
                elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get" and n.args
                      and isinstance(n.args[0], ast.Constant) and n.args[0].value == "text"):
                    key = n.func.value
                if isinstance(key, ast.Name) and key.id in names:
                    reads.add((path.name, fn.name))
    assert reads <= allowed, f"an earlier answer's text read outside chat_model.previous_text: {sorted(reads - allowed)}"
    from app import chat_answers

    source = inspect.getsource(chat_answers.rewrite)
    gate = source.index("chat_model.previous_text(")
    assert all(i > gate for i in _all(source, "previous['text']")), "rewrite reads the text before previous_text"
    assert inspect.getsource(chat_answers._within_budget) and "_within_budget(previous)" in source[gate:]


def _all(text, needle):
    i = text.find(needle)
    while i >= 0:
        yield i
        i = text.find(needle, i + 1)
