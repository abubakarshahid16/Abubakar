"""Package 009, milestone 3: compare 2 to 20 picked papers in chat (`chat_documents_compare`). Invented documents only.

Acceptance points, written before the module:
  A1 two to twenty picked papers and a comparison question take this path; one paper, 21 papers or a summary request do not;
  A2 values printed after the same label in two or more papers are compared BY CODE, units converted, gauge and absolute kept apart;
  A3 every point the model writes must quote two papers word for word on their pages; a wrong page is corrected by code, an
     invented quote, a one-paper point or a number no quote holds is removed and counted;
  A4 twenty papers fit: the material is shared, what did not fit is said per paper, and the values table still covers every page;
  A5 an unread page is said, never taken as "the paper does not say"; a paper still being read is named and left out;
  A6 a picked paper the caller may not read stops the comparison without naming it (rule 5);
  A7 picture readings (`document_parts`) reach the material labelled "AI, to be checked" and can be quoted;
  A8 revisions of one document number are named; a failed model step is disclosed and the code's table still stands;
  A9 on Claude the call carries exactly the picked papers (per-request consent); the chat turn stores and reopens the comparison.
"""

import json

import pytest

from app import chat, chat_documents_compare as cdc, claude_approved, db, document_parts as DP
from app.config import settings
from app.schemas import AnswerResult


@pytest.fixture(autouse=True)
def private_database(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "compare.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    db.reset_connection()
    db.init_db()
    yield
    db.reset_connection()


def put(doc_id: str, pages: dict[int, str], *, status: str = "ready", number: str | None = None, revision: str | None = None,
        unread: tuple[int, ...] = (), sha: str | None = None) -> None:  # fmt: skip
    conn = db.connect()
    with conn:
        conn.execute(
            """INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, uploaded_at, status, chunk_count_total, page_count)
               VALUES (?, ?, ?, 1, ?, '2026-12-01T00:00:00Z', ?, ?, ?)""",
            (doc_id, f"{doc_id}.pdf", sha or f"sha-{doc_id}", f"{doc_id}.pdf", status, len(pages), len(pages)),
        )
        if number or revision:
            conn.execute(
                "INSERT INTO document_classification (document_id, suggested_by, document_number, revision) VALUES (?, 'test', ?, ?)",
                (doc_id, number, revision),
            )
        for n, (page, text) in enumerate(sorted(pages.items())):
            shown = "" if page in unread else text
            conn.execute(
                "INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, ?, ?, ?, 0)",
                (doc_id, page, shown, len(shown)),
            )
            conn.execute(
                """INSERT INTO page_ledger (document_id, page_no, native_status, ocr_status, index_status, updated_at)
                   VALUES (?, ?, ?, 'not_required', ?, '2026-12-01')""",
                (doc_id, page, "needs_ocr" if page in unread else "text", "not_retrievable" if page in unread else "retrievable"),
            )
            if page not in unread:
                conn.execute(
                    """INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 10, ?)""",
                    (f"{doc_id}-{n}", doc_id, f"{doc_id}.pdf", n, page, page, text, f"h-{doc_id}-{n}"),
                )


def answer(points: dict):
    """A stand-in model that returns `points` as its JSON answer and keeps the prompt it was given."""

    def generate(system: str, prompt: str):
        generate.prompts.append(prompt)
        return json.dumps(points), "test-model"

    generate.prompts = []
    return generate


NONE = {"agree": [], "differ": []}


def values(result: dict) -> dict[str, dict]:
    return {r["label"].lower(): r for r in result["document_comparison"]["values"]}


# ------------------------------------------------------------------ A1


def test_a1_the_path_is_taken_for_two_to_twenty_picked_papers_and_a_comparison_question():
    assert cdc.asks("compare these documents", 2)
    assert cdc.asks("what differs between the selected papers?", 20)
    assert cdc.asks("do they agree on the coating?", 5)
    assert not cdc.asks("compare these documents", 1)
    assert not cdc.asks("compare these documents", 21)
    assert not cdc.asks("summarize these documents in one page", 5)


# ------------------------------------------------------------------ A2


def test_a2_values_under_one_label_are_compared_by_code_with_units_converted():
    put("pa", {1: "Design pressure: 10 barg\nDesign temperature: 80 °C\nCorrosion allowance: 3 mm"})
    put("pb", {1: "Design pressure: 1000 kPag\nDesign temperature: 95 °C\nCorrosion allowance: 3 mm"})
    put("pc", {1: "Design Pressure : 10 bara\nCorrosion allowance: 0.3 cm"})
    ids = frozenset({"pa", "pb", "pc"})
    result = cdc.compare("compare these documents", ids, allowed_document_ids=ids, generate=answer(NONE))
    rows = values(result)
    assert rows["design temperature"]["status"] == "different"
    assert rows["corrosion allowance"]["status"] == "same"  # 3 mm and 0.3 cm are one value
    assert len(rows["corrosion allowance"]["cells"]) == 3
    pressure = rows["design pressure"]
    assert pressure["status"] == "cannot_compare" and "gauge" in pressure["why"]  # barg against bara is never compared
    assert "2 of the values can be compared with each other and are the same" in pressure["why"]  # 10 barg and 1000 kPag
    assert {c["page"] for c in pressure["cells"]} == {1}
    assert all(c["quote"] for r in rows.values() for c in r["cells"])
    assert result["document_comparison"]["sentence"].startswith("Compared 3 documents.")


def test_a2_one_paper_with_two_values_for_a_label_is_not_compared():
    put("pa", {1: "Test pressure: 15 barg", 2: "Test pressure: 18 barg"})
    put("pb", {1: "Test pressure: 15 barg"})
    ids = frozenset({"pa", "pb"})
    rows = values(cdc.compare("compare them", ids, allowed_document_ids=ids, generate=answer(NONE)))
    assert rows["test pressure"]["status"] == "cannot_compare"


# ------------------------------------------------------------------ A3


def test_a3_only_points_quoting_two_papers_on_their_pages_are_kept_and_every_removal_is_counted():
    put("pa", {1: "Scope of supply", 2: "The pump casing shall be duplex stainless steel."})
    put("pb", {1: "The pump casing shall be duplex stainless steel.", 2: "Seal plan 53B is required."})
    ids = frozenset({"pa", "pb"})
    points = {
        "agree": [
            # right quotes; D1's page is wrong (1 instead of 2): corrected by code, the quote stands on exactly one page
            {"point": "D1 and D2 both ask for a duplex casing.",
             "sources": [{"doc": "D1", "page": 1, "quote": "pump casing shall be duplex stainless steel"},
                         {"doc": "D2", "page": 1, "quote": "pump casing shall be duplex stainless steel"}]},
            # an invented quote
            {"point": "Both ask for a 3-year warranty.",
             "sources": [{"doc": "D1", "page": 2, "quote": "warranty of three years"},
                         {"doc": "D2", "page": 2, "quote": "warranty of three years"}]},
        ],
        "differ": [
            # quotes one paper only
            {"point": "D2 requires seal plan 53B.", "sources": [{"doc": "D2", "page": 2, "quote": "Seal plan 53B is required"}]},
            # a number no quote holds
            {"point": "D1 asks for 25 mm more steel than D2.",
             "sources": [{"doc": "D1", "page": 2, "quote": "pump casing shall be duplex stainless steel"},
                         {"doc": "D2", "page": 1, "quote": "pump casing shall be duplex stainless steel"}]},
        ],
    }
    result = cdc.compare("compare these documents", ids, allowed_document_ids=ids, generate=answer(points))
    assert result["answer_type"] == "generated"
    assert result["answer"].startswith("**What agrees**") and "What differs" not in result["answer"]
    assert "pa" in result["answer"] and "D1" not in result["answer"]  # the label is replaced by the paper's name
    assert [p["page_start"] for p in result["passages"]] == [2, 1]  # D1's page corrected to 2
    assert result["verification"] == {"verified": 1, "total": 4, "method": "quotes found on their pages"}
    removed = result["document_comparison"]["points"]
    assert removed["removed"] == 3
    assert removed["removed_why"] == {"quote_not_found": 1, "fewer_than_two": 1, "number_not_quoted": 1, "malformed": 0}
    assert any("3 point(s) written by the AI were removed" in n for n in result["notices"])
    AnswerResult.model_validate(result)


# ------------------------------------------------------------------ A4


def test_a4_twenty_papers_fit_what_did_not_fit_is_said_and_values_cover_every_page(monkeypatch):
    monkeypatch.setattr(settings, "num_ctx", 8192)
    filler = "General requirements for the supply of rotating equipment and its auxiliaries. " * 12
    for n in range(20):
        pages = {p: f"Section {p}. {filler}" for p in range(1, 31)}
        pages[30] = f"Rated flow: {100 + (n == 7) * 20} m3/h"
        put(f"p{n:02d}", pages)
    ids = frozenset(f"p{n:02d}" for n in range(20))
    model = answer(NONE)
    result = cdc.compare("compare these twenty documents", ids, allowed_document_ids=ids, generate=model)
    docs = result["document_comparison"]["documents"]
    assert len(docs) == 20 and all(d["status"] == "compared" for d in docs)
    assert all(d["pages_left_out"] for d in docs)  # each paper got its share only
    assert sum(1 for n in result["notices"] if n.startswith("Only part of")) == 20
    flow = values(result)["rated flow"]  # on page 30, past what the model was given: still compared by code
    assert flow["status"] == "different" and len(flow["cells"]) == 20
    budget = (8192 - cdc.LOCAL_ANSWER_TOKENS - 700) * cdc.CHARS_PER_TOKEN
    assert len(model.prompts[0]) < budget + 4000
    assert all(f"=== D{n}:" in model.prompts[0] for n in range(1, 21))


def test_a4_a_page_too_large_for_the_share_is_cut_with_a_visible_mark():
    put("pa", {1: "x " * 5000})
    put("pb", {1: "Short page."})
    ids = frozenset({"pa", "pb"})
    material, given = cdc.pack([{**r, "label": f"D{i}"} for i, r in enumerate(cdc._papers(sorted(ids)), start=1)],
                               {d: cdc.page_texts(d) for d in ids}, 4000, set())
    assert "[page cut here: the rest of this page did not fit]" in material
    assert given["pa"]["cut"] == [1] and given["pb"]["given"] == [1]


# ------------------------------------------------------------------ A5


def test_a5_unread_pages_are_said_and_a_paper_still_being_read_is_named_and_left_out():
    put("pa", {1: "Design pressure: 10 barg", 2: "(a scanned sketch)"}, unread=(2,))
    put("pb", {1: "Design pressure: 12 barg"})
    put("pc", {1: "Design pressure: 10 barg"}, status="indexing_keyword")
    ids = frozenset({"pa", "pb", "pc"})
    result = cdc.compare("compare these", ids, allowed_document_ids=ids, generate=answer(NONE))
    assert "Page 2 of pa could not be read; nothing on them is compared." in result["notices"]
    assert "pc is still being read, so it was not compared." in result["notices"]
    status = {d["document_id"]: d["status"] for d in result["document_comparison"]["documents"]}
    assert status == {"pa": "compared", "pb": "compared", "pc": "still being read"}
    assert len(values(result)["design pressure"]["cells"]) == 2


def test_a5_fewer_than_two_readable_papers_is_refused_plainly():
    put("pa", {1: "Design pressure: 10 barg"})
    put("pb", {1: "x"}, status="indexing_keyword")
    ids = frozenset({"pa", "pb"})
    result = cdc.compare("compare these", ids, allowed_document_ids=ids, generate=answer(NONE))
    assert result["answer_type"] == "insufficient_evidence"
    assert "Fewer than two" in result["reason"]


# ------------------------------------------------------------------ A6


def test_a6_a_picked_paper_the_caller_may_not_read_stops_it_without_a_name():
    put("pa", {1: "Design pressure: 10 barg"})
    put("hidden", {1: "Design pressure: 12 barg"})
    called = answer(NONE)
    result = cdc.compare("compare these", frozenset({"pa", "hidden"}), allowed_document_ids=frozenset({"pa"}), generate=called)
    assert result["answer_type"] == "insufficient_evidence"
    assert "hidden" not in json.dumps(result)
    assert called.prompts == []  # nothing was handed to a model


# ------------------------------------------------------------------ A7


def test_a7_picture_readings_reach_the_material_labelled_and_can_be_quoted():
    put("pa", {1: "General arrangement", 2: "Nozzle schedule"}, sha="sha-a")
    put("pb", {1: "Nozzle N4 faces north."})
    conn = db.connect()
    with conn:
        DP.put(conn, "pa", "picture", 1, method=DP.CLAUDE_MCP, state=DP.READ, text="Nozzle N4 faces north.", page_no=2,
               file_sha256="sha-a")  # fmt: skip
    ids = frozenset({"pa", "pb"})
    points = {"agree": [{"point": "Both put nozzle N4 to the north (picture reading).",
                         "sources": [{"doc": "D1", "page": 2, "quote": "Nozzle N4 faces north"},
                                     {"doc": "D2", "page": 1, "quote": "Nozzle N4 faces north"}]}], "differ": []}  # fmt: skip
    model = answer(points)
    result = cdc.compare("compare these", ids, allowed_document_ids=ids, generate=model)
    assert "AI, to be checked" in model.prompts[0]
    assert result["document_comparison"]["points"]["agree"] == 1
    assert {d["document_id"]: d["picture_readings"] for d in result["document_comparison"]["documents"]} == {"pa": 1, "pb": 0}
    assert any("an AI's words" in n for n in result["notices"])


# ------------------------------------------------------------------ A8


def test_a8_revisions_of_one_document_number_are_named():
    put("pa", {1: "Rated power: 75 kW"}, number="ABC-1234-DS-0001", revision="A")
    put("pb", {1: "Rated power: 90 kW"}, number="ABC-1234-DS-0001", revision="B")
    ids = frozenset({"pa", "pb"})
    result = cdc.compare("compare the revisions", ids, allowed_document_ids=ids, generate=answer(NONE))
    revisions = result["document_comparison"]["revisions"]
    assert len(revisions) == 1 and [d["revision"] for d in revisions[0]["documents"]] == ["A", "B"]
    assert "Revisions of one document: pa (revision A), pb (revision B)." in result["notices"]
    assert values(result)["rated power"]["status"] == "different"


def test_a8_a_failed_model_step_is_disclosed_and_the_code_table_stands():
    put("pa", {1: "Rated power: 75 kW"})
    put("pb", {1: "Rated power: 75 kW"})
    ids = frozenset({"pa", "pb"})

    def broken(system, prompt):
        raise RuntimeError("the model host refused")

    result = cdc.compare("compare these", ids, allowed_document_ids=ids, generate=broken)
    assert result["answer_type"] == "model_unavailable"
    assert "The values below were compared by code." in result["reason"]
    assert values(result)["rated power"]["status"] == "same"
    assert "No points were written" in result["document_comparison"]["sentence"]
    AnswerResult.model_validate(result)


def test_a8_an_unreadable_model_answer_is_disclosed():
    put("pa", {1: "Rated power: 75 kW"})
    put("pb", {1: "Rated power: 80 kW"})
    ids = frozenset({"pa", "pb"})
    result = cdc.compare("compare these", ids, allowed_document_ids=ids, generate=lambda s, p: ("not json at all", "m"))
    assert result["answer_type"] == "model_unavailable"
    assert "could not be read" in result["reason"]


# ------------------------------------------------------------------ A9


def test_a9_on_claude_the_call_carries_exactly_the_picked_papers(monkeypatch):
    put("pa", {1: "Rated power: 75 kW"})
    put("pb", {1: "Rated power: 80 kW"})
    put("other", {1: "Rated power: 99 kW"})
    seen = {}

    def fake_ask(engine, provider, system, prompt):
        seen["carried"] = claude_approved.carried()
        seen["provider"] = provider
        return json.dumps(NONE), "claude (through MCP)", 0.0

    monkeypatch.setattr(cdc, "_engine", lambda model: (object(), "claude", None))
    monkeypatch.setattr(cdc, "_ask", fake_ask)
    result = cdc.compare("compare these", frozenset({"pa", "pb"}), allowed_document_ids=frozenset({"pa", "pb", "other"}),
                         model="claude")  # fmt: skip
    assert seen == {"carried": frozenset({"pa", "pb"}), "provider": "claude"}
    assert result["provider"] == "claude" and result["cost_usd"] == 0.0
    assert claude_approved.carried() is None  # the consent ends with the call


def test_a9_the_chat_turn_routes_stores_and_reopens_the_comparison(monkeypatch):
    put("pa", {1: "Rated power: 75 kW"})
    put("pb", {1: "Rated power: 80 kW"})
    ids = frozenset({"pa", "pb"})
    monkeypatch.setattr(cdc, "_ask", lambda engine, provider, system, prompt: (json.dumps(NONE), "local-test", None))
    conversation = chat.create_conversation()
    result = chat.ask(conversation["id"], "compare these documents", allowed_document_ids=ids, document_ids=ids, model="local")
    assert result["retrieval_mode"] == "documents_compare"
    assert result["used_line"].startswith("Compared 2 selected documents · 1 values compared by code")
    assert "paper_coverage" not in result  # the comparison says what it read itself
    stored = chat.get_messages(conversation["id"], allowed_document_ids=ids)[-1]
    assert stored["document_comparison"]["values"][0]["status"] == "different"
    withheld = chat.get_messages(conversation["id"], allowed_document_ids=frozenset({"pa"}))[-1]
    assert "document_comparison" not in withheld  # a revoked grant withholds the whole turn
