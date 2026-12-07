"""W18 PR 2: chat understanding. Invented documents and values only; no model, no network.

  D  with NO document picked, a question is searched over the documents the person may read and nothing else; a document outside
     their grants is never searched, opened or named (counted only where a person picked it: test_agentic_rag_chat C2);
  E  "show me the drawing in the contract" is answered with the document's own page picture (document and page named), never an
     AI sketch; a document the person may not read is never chosen; no page found says so; the way-back switch restores the old answer;
  F  "that drawing", "the second one" point at an item of the previous answer; an assumption is stated; an unclear one asks once.
"""

from __future__ import annotations

import json

import pytest

from app import chat, chat_original_pages, chat_reference, db
from app.config import settings
from app.main import app  # noqa: F401 - the app's routes are importable
from tests.test_chat import temp_storage  # noqa: F401 - the fixture

pytestmark = pytest.mark.usefixtures("temp_storage")

SPEC_TEXT = "7.2 The barrier fluid system shall be tested at 12.5 bar for 30 minutes. " * 3
SKETCH = '```diagram\n{"direction": "LR", "nodes": [{"id": "a", "label": "Pump"}, {"id": "b", "label": "Tank"}], "edges": [{"from": "a", "to": "b", "label": null}], "sources": []}\n```'


def _doc(conn, doc, name, role, pages, doc_class=None):
    conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                 "VALUES (?,?,?,1,?,'ready','2026-12-07T00:00:00Z',?)", (doc, name, doc.encode().hex().ljust(64, "0")[:64], name, len(pages)))
    for n, text in enumerate(pages, start=1):
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)", (doc, n, text, len(text)))
    conn.execute("INSERT INTO document_classification(document_id,document_role,document_number,doc_class,suggested_by) VALUES (?,?,?,?,'rules')",
                 (doc, role, name.rsplit(".", 1)[0], doc_class))


@pytest.fixture
def library(monkeypatch):
    with db.connect() as conn:
        _doc(conn, "ctr", "INV-CTR-100.pdf", "CONTRACT_DOCUMENT", [SPEC_TEXT, "DRAWING 7 COOLING WATER LAYOUT", SPEC_TEXT, "SHEET 9"], doc_class="P&ID")
        _doc(conn, "std", "INV-STD-200.pdf", "COMPANY_STANDARD", [SPEC_TEXT])
        _doc(conn, "outside", "INV-OUT-999.pdf", "CONTRACT_DOCUMENT", ["DRAWING 1 OUTSIDE LAYOUT"], doc_class="P&ID")
    seen = {"search": [], "doc_answer": []}

    def search(query, *, limit=10, allowed_document_ids=frozenset(), **_k):
        seen["search"].append((query, frozenset(allowed_document_ids)))
        hits = [{"document_id": d, "page_start": p} for d, p in (("outside", 1), ("ctr", 2), ("ctr", 4), ("std", 1))]
        return {"hits": [h for h in hits if h["document_id"] in allowed_document_ids]}

    def document_answer(conversation_id, resolved, understood, **kw):
        seen["doc_answer"].append({"allowed": kw["allowed_document_ids"], "understood": understood, "resolved": resolved})
        return {"retrieval_mode": "hybrid", "reranked": False, "candidates_considered": 0, "timings": {}, "answer_type": "generated",
                "answer": f"The layout is below [S1] [S2].\n{SKETCH}\nDone.", "reason": None, "provider": "ollama",
                "passages": CITED, "cited": list(range(1, len(CITED) + 1)), "claims": [{"n": i + 1, "quote": "x"} for i in range(len(CITED))]}, resolved

    def general(question, **_k):
        return {"retrieval_mode": "none", "reranked": False, "candidates_considered": 0, "timings": {}, "answer_type": "general",
                "answer": "A general answer.", "reason": None, "passages": [], "provider": "ollama"}

    monkeypatch.setattr("app.search.search", search)
    monkeypatch.setattr(chat, "_document_answer", document_answer)
    monkeypatch.setattr(chat.chat_answers, "general", general)
    return seen


CITED = [{"document_id": d, "page_start": p, "page_end": p, "text": f"{d} page {p}", "chunk_id": f"{d}-{p}"} for d, p in (("ctr", 2), ("ctr", 4))]
ALLOWED = frozenset({"ctr", "std"})  # "outside" is outside the person's grants


def ask(conversation, question, allowed=ALLOWED, **kw):
    return chat.ask(conversation, question, allowed_document_ids=allowed, model="local", **kw)


# ---------------------------------------------------------------------------------------------------------------- D


def test_d_nothing_picked_searches_the_whole_readable_library_and_never_a_document_outside_it(library):
    convo = chat.create_conversation()["id"]
    out = ask(convo, "what does the contract say about the barrier fluid test pressure?")
    assert library["doc_answer"][0]["allowed"] == ALLOWED  # the person's grants, nothing narrower, nothing wider
    assert "outside" not in json.dumps(out) and "INV-OUT" not in json.dumps(out)


def test_d_a_picked_document_only_narrows(library):
    convo = chat.create_conversation()["id"]
    ask(convo, "what does it say about the barrier fluid test pressure?", document_ids=frozenset({"std", "outside"}))
    assert library["doc_answer"][0]["allowed"] == frozenset({"std"})  # an intersection, never a union


# ---------------------------------------------------------------------------------------------------------------- E


def test_e_a_drawing_request_shows_the_original_page_and_names_document_and_page(library):
    convo = chat.create_conversation()["id"]
    out = ask(convo, "Show me the drawing in the contract")
    pages = out["page_pictures"]
    assert pages and pages[0]["document_id"] == "ctr" and pages[0]["page"] in (2, 4)
    assert all(p["document_id"] in ALLOWED for p in pages)  # a document outside the grants is never chosen
    assert [(p["document_id"], p["page"]) for p in pages] == [("ctr", 2), ("ctr", 4)]  # exactly the cited pages, in citation order
    assert all(p["why"] == "page cited by the answer" for p in pages)
    assert any(f"INV-CTR-100.pdf, page {pages[0]['page']}" in n and "the answer cites" in n for n in out["notices"])
    assert "```diagram" not in out["answer"] and chat_original_pages.SKETCH_LEFT_OUT in out["answer"]  # no sketch of a drawing
    assert "INV-OUT" not in json.dumps(out)
    stored = chat.get_messages(convo, allowed_document_ids=ALLOWED)[-1]
    assert stored["page_pictures"] == pages  # reopened exactly as shown


def test_e_a_revoked_grant_withholds_the_pictures_with_the_answer(library):
    convo = chat.create_conversation()["id"]
    ask(convo, "Show me the drawing in the contract")
    gone = chat.get_messages(convo, allowed_document_ids=frozenset({"std"}))[-1]
    assert gone["text"] == chat.WITHHELD_TEXT and "page_pictures" not in gone


def test_e_no_drawing_page_says_so(library):
    convo = chat.create_conversation()["id"]
    out = ask(convo, "Show me the drawing in the contract", allowed=frozenset({"std"}))
    assert not out.get("page_pictures") and chat_original_pages.NO_PAGE_CITED in out["notices"]


def test_e_a_question_that_is_not_a_request_to_see_is_untouched(library):
    for q in ("Compare the drawings in the two contracts", "What is the mean and the standard deviation of the test pressures 12.5, 13.1 and 12.9 bar?"):
        assert not chat_original_pages.asks(q)
    out = ask(chat.create_conversation()["id"], "what does the contract say about the barrier fluid test pressure?")
    assert not out.get("page_pictures") and "```diagram" in out["answer"]


def test_e_the_way_back_switch(library, monkeypatch):
    monkeypatch.setattr(settings, "chat_original_pages_enabled", False)
    out = ask(chat.create_conversation()["id"], "Show me the drawing in the contract")
    assert not out.get("page_pictures") and "```diagram" in out["answer"]


# ---------------------------------------------------------------------------------------------------------------- F


def test_f_that_drawing_points_at_the_page_just_shown_and_says_so(library):
    convo = chat.create_conversation()["id"]
    first = ask(convo, "Show me the drawing in the contract")
    again = ask(convo, "show that drawing again")
    assert again["page_pictures"] == [{"document_id": first["page_pictures"][0]["document_id"], "page": first["page_pictures"][0]["page"],
                                       "name": "INV-CTR-100", "why": "the page you pointed back at"}]
    assert again["page_pictures"][0]["page"] == 2
    assert any(n.startswith('Taking "that drawing" as INV-CTR-100, page 2, the first page the earlier answer cited') for n in again["notices"])


def test_f_the_second_one_is_the_second_item_of_the_earlier_answer(library):
    convo = chat.create_conversation()["id"]
    first = ask(convo, "Show me the drawing in the contract")
    assert len(first["page_pictures"]) == 2  # pages 2 and 4 of the contract
    second = ask(convo, "show me the second one")
    assert second["page_pictures"][0]["page"] == first["page_pictures"][1]["page"]
    assert any("item 2 of the earlier answer" in n for n in second["notices"])


def test_f_there_is_no_fifth_one_so_it_asks_once_and_searches_nothing(library):
    convo = chat.create_conversation()["id"]
    ask(convo, "Show me the drawing in the contract")
    before = len(library["doc_answer"]), len(library["search"])
    out = ask(convo, "show me the fifth one")
    assert out["answer_type"] == "guidance" and "no \"fifth one\"" in out["answer"] and out["answer"].count("?") == 1
    assert (len(library["doc_answer"]), len(library["search"])) == before


def test_f_nothing_to_point_back_at_asks_one_short_line(library):
    out = ask(chat.create_conversation()["id"], "that drawing")
    assert out["answer_type"] == "guidance" and "no earlier list" in out["answer"] and len(out["answer"]) < 220
    assert library["doc_answer"] == []


def test_f_a_reference_narrows_this_turns_search_to_that_document(library):
    convo = chat.create_conversation()["id"]
    ask(convo, "Show me the drawing in the contract")
    ask(convo, "that drawing")
    understood = library["doc_answer"][-1]["understood"]
    assert understood["document_id"] == "ctr" and "Taking" in understood["scope_reason"]


def test_f_unit_references():
    assert chat_reference.mentions("what does page 3 say") is None and chat_reference.mentions("explain that drawing") is None and chat_reference.mentions("the first pump start-up") is None
    assert chat_reference.mentions("open the last one")[0] == -1
    assert chat_reference.resolve("what does this document say", None, allowed=frozenset({"a"})) is None  # not clearly a reference
    prev = {"page_pictures": [{"document_id": "a", "page": 3, "name": "A.pdf"}, {"document_id": "b", "page": 9, "name": "B.pdf"}]}
    got = chat_reference.resolve("that drawing", prev, allowed=frozenset({"a", "b"}))
    assert "Which page do you mean?" in got["clarify"]  # nothing was cited: asked, never the shown order
    prev["sources"] = [{"document_id": "b", "display_name": "B", "page": 9, "cited": True}]
    assert chat_reference.resolve("that drawing", prev, allowed=frozenset({"a", "b"}))["item"]["document_id"] == "b"
    assert chat_reference.resolve("the last one", prev, allowed=frozenset({"a", "b"}))["item"]["document_id"] == "b"
    assert "not open to you" in chat_reference.resolve("that drawing", prev, allowed=frozenset())["clarify"]
    chips = {"sources": [{"document_id": "a", "display_name": "A", "page": 1, "cited": True}, {"document_id": "a", "display_name": "A", "page": 1, "cited": True}]}
    assert chat_reference.resolve("this standard", chips, allowed=frozenset({"a"}))["item"]["page"] == 1  # one item once de-duplicated


# ------------------------------------------------------------------------------------------- review round: Claude mode, grants


@pytest.fixture
def claude_lane(monkeypatch):
    """Claude-mode turns with the model lane stubbed: records what each lane was given (no model, no network)."""
    from app import chat_agentic, chat_claude_first, claude_approved

    seen = {"first": [], "turn": []}

    def first(question, **kw):
        seen["first"].append({"allowed": kw["allowed_document_ids"], "carried": claude_approved.carried()})
        return {"retrieval_mode": "claude_tools", "reranked": False, "candidates_considered": 0, "timings": {}, "answer_type": "generated",
                "answer": "An invented answer [S1].", "reason": None, "passages": CITED[:1], "cited": [1], "claims": [{"n": 1, "quote": "x"}],
                "provider": "claude"}

    def for_turn(question, **kw):
        seen["turn"].append({"selected": kw["selected"], "carried": claude_approved.carried()})
        return chat_agentic.Turn()

    monkeypatch.setattr(chat_claude_first, "answer", first)
    monkeypatch.setattr(chat_agentic, "for_turn", for_turn)
    return seen


def test_must1_a_claude_mode_follow_up_carries_its_document_and_a_revoked_grant_withholds_it(library, claude_lane):
    convo = chat.create_conversation()["id"]
    ask(convo, "Show me the drawing in the contract")  # the local turn that shows pages of "ctr"
    out = chat.ask(convo, "that drawing", allowed_document_ids=ALLOWED, model="claude")
    assert out["reference"]["document_id"] == "ctr"
    stored = chat.get_messages(convo, allowed_document_ids=ALLOWED)[-1]
    assert stored["reference"]["document_id"] == "ctr"  # kept with the turn, whichever lane answered it
    gone = chat.get_messages(convo, allowed_document_ids=frozenset({"std"}))[-1]
    assert gone["text"] == chat.WITHHELD_TEXT and "reference" not in gone and "ctr" not in json.dumps(gone)


def test_must1_the_reference_is_in_the_persisted_and_lifted_keys():
    assert "reference" in chat._PAYLOAD_KEYS and "reference" in chat._LIFTED


def test_must2_a_resolved_reference_is_never_a_claude_selection(library, claude_lane):
    convo = chat.create_conversation()["id"]
    ask(convo, "Show me the drawing in the contract")
    claude_lane["first"].clear()
    claude_lane["turn"].clear()
    out = chat.ask(convo, "that drawing", allowed_document_ids=ALLOWED, model="claude")
    assert out["reference"]["document_id"] == "ctr"
    assert claude_lane["turn"] or claude_lane["first"], "a Claude lane was reached, so the checks below are not vacuous"
    for t in claude_lane["turn"]:
        assert not t["selected"] and not t["carried"]  # nothing selected for Claude, nothing carried as consent
    for f in claude_lane["first"]:
        assert f["allowed"] == frozenset() and not f["carried"]  # no document goes to the Claude lane by a pointing word


def test_must2_the_same_pointing_word_with_a_real_pick_is_the_picks_consent_only(library, claude_lane):
    convo = chat.create_conversation()["id"]
    ask(convo, "Show me the drawing in the contract")
    claude_lane["first"].clear()
    claude_lane["turn"].clear()
    chat.ask(convo, "that drawing", allowed_document_ids=ALLOWED, model="claude", document_ids=frozenset({"std"}))
    consent = [t["carried"] for t in claude_lane["turn"]] + [f["carried"] for f in claude_lane["first"]]
    assert consent and all(c == frozenset({"std"}) for c in consent)  # the person's pick, never the resolved "ctr"


def test_d_a_document_outside_the_grants_is_never_searched_for_a_page(library):
    out = ask(chat.create_conversation()["id"], "Show me the drawing in the contract")
    assert all(q_allowed <= ALLOWED for _q, q_allowed in library["search"])
    assert "outside" not in json.dumps(out)


def test_e_a_page_of_a_document_still_being_read_is_never_shown(library):
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status = 'processing' WHERE id = 'ctr'")
    out = ask(chat.create_conversation()["id"], "Show me the drawing in the contract")
    assert not out.get("page_pictures") and chat_original_pages.NO_PAGE_CITED in out["notices"]


def test_e_the_claude_prompt_carries_the_drawing_line_only_while_its_switch_is_on(monkeypatch):
    from app import chat_claude_first, chat_visual_blocks

    on = chat_visual_blocks.prompt_for_now(chat_claude_first.SYSTEM_PROMPT)
    assert chat_visual_blocks.DRAWING_LINE in on and "{DRAWING_LINE}" not in on
    monkeypatch.setattr(settings, "chat_original_pages_enabled", False)
    off = chat_visual_blocks.prompt_for_now(chat_claude_first.SYSTEM_PROMPT)
    assert chat_visual_blocks.DRAWING_LINE not in off and "{DRAWING_LINE}" not in off and "```diagram" in off


# ----------------------------------------------------------------------------------- F: only a SHORT pointer is a reference back

NOT_A_REFERENCE = ("What does the last page of the contract say?", "what is the first page of this datasheet", "summarise the last document",
                   "compare the second drawing with the first", "this page is blank", "explain that drawing", "the last item in the list of clauses",
                   "what is the last page of the datasheet?", "where is the figure in API 610 clause 6")
SHORT_POINTERS = ("show me the second one", "that drawing", "the last one", "open the first source", "the second figure", "Show me the last one again, please")


def test_f_a_question_that_names_its_subject_is_not_a_reference_back():
    for q in NOT_A_REFERENCE:
        assert chat_reference.mentions(q) is None, q
    for q in SHORT_POINTERS:
        assert chat_reference.mentions(q) is not None, q


@pytest.mark.parametrize("question", NOT_A_REFERENCE)
def test_f_a_fresh_chat_answers_these_instead_of_asking_what_they_point_at(library, question):
    out = ask(chat.create_conversation()["id"], question)
    assert "no earlier list" not in out["answer"] and not out.get("reference")
    assert library["doc_answer"] or out["answer"] == "A general answer."  # went through the normal flow


def test_f_with_earlier_sources_a_question_about_a_named_page_is_not_narrowed_to_the_last_source(library):
    convo = chat.create_conversation()["id"]
    ask(convo, "Show me the drawing in the contract")
    ask(convo, "what is the last page of the datasheet?")
    understood = library["doc_answer"][-1]["understood"]
    assert not understood.get("document_id") and not str(understood.get("scope_reason", "")).startswith("Taking")


def test_f_a_bare_pointer_with_nothing_earlier_asks_which_document(library):
    for q in ("show me the second one", "that drawing"):
        out = ask(chat.create_conversation()["id"], q)
        assert out["answer_type"] == "guidance" and "Which document do you mean?" in out["answer"]


def test_f_the_way_back_switch_routes_a_pointer_as_before(library, monkeypatch):
    monkeypatch.setattr(settings, "chat_followup_references_enabled", False)
    convo = chat.create_conversation()["id"]
    ask(convo, "Show me the drawing in the contract")
    out = ask(convo, "show me the second one")
    assert not out.get("reference") and not any("of the earlier answer" in n for n in out.get("notices", []))
    out = ask(chat.create_conversation()["id"], "that drawing")
    assert "no earlier list" not in out["answer"]


def test_e_requests_that_are_about_content_are_not_requests_to_see_a_picture():
    for q in ("show the sheet 2 values", "send me the layout summary", "give me the layout requirement for pumps", "find the sheets about seals",
              "where is the figure in API 610 clause 6", "get me the data sheet for P-101"):
        assert not chat_original_pages.asks(q), q
    for q in ("Show me the drawing in the contract", "show me the P&ID of the cooling system", "let me see the diagram"):
        assert chat_original_pages.asks(q), q
