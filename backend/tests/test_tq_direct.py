"""A TQ / CFC reply written by one Claude session that opens the papers itself (`technical_query_direct`, `claude_session`, `library_reader`; 24 Dec
2026). Invented documents and queries only. The Claude program is played by a small script that talks to the real relay; no model, no network.

Acceptance points, written before the build:
  D1 the tools show only what the asking person may read: another document, a held-out one, a blocked one is neither found, listed nor opened,
     and a refusal never says that it exists;
  D2 words recognised from a scan are found and read, and said to be recognised;
  D3 every paper is in the query's consent record before its words go out, and one the send gate refuses stays inside;
  D4 the letter's sources are found on their pages by code; a quote that is not there is labelled in place and holds approval, and its
     sentence stays; the decision and the cost position are never taken out or changed;
  D5 a picture's words and a number nobody can find are said beside the reply;
  D6 a session that fails, is stopped or is not on the subscription gives no reply and leaves nothing on disk;
  D7 the draft route uses it for a TQ / CFC and stores the reply; with the way-back switch off it never runs."""

from __future__ import annotations

import json
import os
import sys
import threading

import pytest

from app import claude_host, claude_session, db, library_reader, technical_query_auto, technical_query_cost, technical_query_direct, technical_query_remark
from app import technical_queries as tq
from app import technical_query_direct as D
from app.access import AccessScope
from app.api import technical_queries as api
from app.config import settings
from tests.test_tq_g_feature_off import REVIEWER, storage  # noqa: F401 - storage: the autouse database fixture
from tests.test_wp009_tq_agent import _doc, library  # noqa: F401 - library: the invented query and papers

COST = "The change is at CONTRACTOR's cost and gives no extra time [S2]."


def letter(sources, *, evaluation="Plan 53B is required for hazardous service [S1]. " + COST, notes="- Clause 7.3 agrees."):
    return (f"Company evaluation\n{evaluation}\n\nResolution / instruction\n- CONTRACTOR shall supply Plan 53B [S1].\n\nNotes for the engineer\n{notes}\n\n"
            f"Sources\n```json\n{json.dumps(sources)}\n```")  # fmt: skip


PLAN = {"n": 1, "document_id": "spec", "page": 1, "clause": "7.2", "quote": "The flush plan shall be Plan 53B for hazardous service."}
TESTED = {"n": 2, "document_id": "spec", "page": 1, "clause": "7.3", "quote": "Every seal shall be tested at the vendor works before shipment."}


def played(text, opens=(("read_pages", {"document_id": "spec", "first_page": 1}),), seen=None):
    """A session that makes `opens` tool calls and answers `text`."""

    def run(system, task, reader, **kw):
        answers = [reader.call(name, arguments) for name, arguments in opens]
        if seen is not None:
            seen.append({"task": task, "reader": reader, "answers": answers, **kw})
        return claude_session.Answer(text=text, ended=claude_session.FINISHED, model="claude-invented", requests=2, calls=len(answers), seconds=1.0)

    return run


def draft(item, readable, run, attachments=frozenset()):
    question, _ = technical_query_auto.working(item)
    return D.drafted(item["id"], item, question, allowed=readable, attachment_documents=attachments, user_id="u1",
                     evidence_of=lambda: tq.get(item["id"], "u1", False, True), run=run)  # fmt: skip


def said(answer):
    return answer[0][0]["text"]


# ---------------------------------------------------------------- D1, D2: the reading tools


def test_d1_a_paper_outside_the_persons_rights_is_never_found_listed_or_opened(library):
    reader = library_reader.Reader({"spec", "std"})
    assert "spec" in said(reader.call("search_library", {"query": "barrier fluid grade"}))
    for name, arguments in (("search_library", {"query": "barrier fluid grade"}), ("find_documents", {"words": "INV-STD-999 INV-STD-200"}),
                            ("find_words", {"words": "Barrier fluid grade"})):  # fmt: skip
        assert "secret" not in said(reader.call(name, arguments)) and "999" not in said(reader.call(name, arguments))
    unknown = reader.call("read_pages", {"document_id": "never-held", "first_page": 1})
    for name in ("read_pages", "list_contents", "look_at_page"):
        got = reader.call(name, {"document_id": "secret", "first_page": 1, "page": 1})
        assert got == unknown and got[1] is True  # the same words as for an id nobody holds


def test_d1_a_paper_that_may_not_go_out_is_left_out_everywhere(library):
    reader = library_reader.Reader({"spec", "std"}, hand_over=lambda ids: ids - {"std"})
    for name, arguments in (("search_library", {"query": "barrier fluid grade"}), ("find_documents", {"words": "INV-STD-200 INV-SPEC-100"}),
                            ("find_words", {"words": "barrier fluid"})):  # fmt: skip
        got = said(reader.call(name, arguments))
        assert "synthetic oil of grade" not in got and "INV-STD-200.pdf" not in got
    assert said(reader.call("read_pages", {"document_id": "std", "first_page": 1})) == library_reader.NOT_OPEN
    assert reader.withheld == {"std"} and not reader.opened


def test_d2_words_recognised_from_a_scan_are_found_read_and_said_to_be_recognised(library):
    _doc("scan", "INV-PROC-7.pdf", "", role="CONTRACT_DOCUMENT", number="INV-PROC-7")
    with db.connect() as conn:
        conn.execute("INSERT INTO page_ocr(document_id, page_no, text, char_count, engine, model, dpi, mean_conf, low_conf_boxes, box_count, seconds, recognised_at, batch_no) "
                     "VALUES ('scan', 1, 'Every deviation is asked for on the invented blue form.', 55, 'e', 'm', 300, 0.9, 0, 1, 1, 'x', 0)")
    reader = library_reader.Reader({"scan", "spec"})
    assert "scan" in said(reader.call("find_words", {"words": "deviation is asked"}))
    page = said(reader.call("read_pages", {"document_id": "scan", "first_page": 1}))
    assert "invented blue form" in page and library_reader.RECOGNISED in page
    assert "Every deviation" in said(reader.call("list_contents", {"document_id": "scan"}))
    assert library_reader.RECOGNISED not in said(reader.call("read_pages", {"document_id": "spec", "first_page": 1}))


def test_words_are_found_whatever_the_spacing_of_the_page(library):
    _doc("gaps", "INV-GAPS-1.pdf", "The  blue valve \n\t shall\u00a0stay         closed.")
    assert said(library_reader.Reader({"gaps"}).call("find_words", {"words": "blue valve shall stay closed"})).startswith("1 page(s)")


def test_words_are_found_whatever_the_shape_of_a_dash_or_an_apostrophe(library):
    _doc("signs", "INV-SIGNS-1.pdf", "The non\u2011return valve INV\u20137\u2013\n004 follows COMPANY\u2019s rule at 100%.")
    reader = library_reader.Reader({"signs"})
    for words in ("non-return valve", "INV-7-004", "COMPANY's rule", "COMPANY\u2019s rule at 100%", "non\u2013return"):
        assert said(reader.call("find_words", {"words": words})).startswith("1 page(s)"), words
    assert said(reader.call("find_words", {"words": "non return"})).startswith("0 page(s)") and said(reader.call("find_words", {"words": "INV-7-005"})).startswith("0 page(s)")


def test_a_search_says_when_a_contract_paper_could_not_be_searched(library):
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status = 'failed' WHERE id = 'std'")
        conn.execute("INSERT OR REPLACE INTO document_classification (document_id, document_role, suggested_by) VALUES ('std', 'COMPANY_STANDARD', 'x')")
    text = said(library_reader.Reader({"spec", "std"}).call("find_words", {"words": "no such invented words"}))
    assert text.startswith("0 page(s)") and "1 held paper(s) could not be searched" in text and "std" not in text
    assert "could not be searched" not in said(library_reader.Reader({"spec"}).call("find_words", {"words": "no such invented words"}))


def test_not_found_is_held_when_a_paper_was_out_of_reach(library):
    lost = letter([PLAN, TESTED]).replace("Company evaluation", "Company evaluation\nA test clause was not found in the papers.", 1)
    assert "held paper(s) could not be read" not in draft(*library, played(lost))["result"]["answer"]
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status = 'failed' WHERE id = 'std'")
        conn.execute("INSERT OR REPLACE INTO document_classification (document_id, document_role, suggested_by) VALUES ('std', 'COMPANY_STANDARD', 'x')")
    said_so = draft(*library, played(lost))["result"]["answer"]
    assert "1 held paper(s) could not be read" in said_so and "(not read in: " not in said_so  # counted, never named: another person may open the reply
    assert "held paper(s) could not be read" not in draft(*library, played(letter([PLAN, TESTED])))["result"]["answer"]


def test_words_of_a_table_count_as_found_and_a_lone_digit_needs_its_unit(library):
    table = json.dumps([[["Pump", "Seal plan", "Fluid grade"], ["P-7", "Plan 53B", "Grade 46 oil"]]])
    with db.connect() as conn:
        conn.execute("UPDATE pages SET tables_json = ? WHERE document_id = 'spec' AND page_no = 1", (table,))
    with db.connect() as conn:
        assert D.in_table(conn, "P-7 | Plan 53B | Grade 46 oil", "spec", 1) and not D.in_table(conn, "P-7 | Plan 53A | Grade 46 oil", "spec", 1) and not D.in_table(conn, "Plan 53B", "spec", 1)
    assert D.lone_numbers("The gap is 3 mm at item 3.", "Item 3: the gap is 5 mm.") == ["3 mm"] and D.lone_numbers("The gap is 5 mm.", "the gap is 5 mm") == []


def test_a_paper_asked_for_by_its_number_comes_first_and_a_cut_list_says_so(library):
    for n in range(6):
        _doc(f"noise{n}", f"INV-NOTE-60{n} barrier fluid seal plan.pdf", "x")
    reader = library_reader.Reader({"spec", "std", *(f"noise{n}" for n in range(6))})
    found = said(reader.call("find_documents", {"words": "INV-STD-200 barrier fluid seal plan", "limit": 3}))
    assert found.startswith("std |") and found.splitlines()[-1].startswith("(4 more")
    assert "more:" not in said(reader.call("find_documents", {"words": "INV-STD-200"}))


def test_a_ready_paper_whose_later_update_was_refused_stays_readable(library):
    with db.connect() as conn:
        conn.execute("UPDATE documents SET error_code = 'update_refused' WHERE id = 'std'")
    reader = library_reader.Reader({"std"})
    assert said(reader.call("find_documents", {"words": "INV-STD-200"})).startswith("std |")
    assert "synthetic oil" in said(reader.call("read_pages", {"document_id": "std", "first_page": 1}))


def test_a_wrong_call_is_answered_in_plain_words_and_never_ends_the_session(library, monkeypatch):
    reader = library_reader.Reader({"spec"})
    assert reader.call("delete_everything", {}) == ([{"type": "text", "text": "This tool is not offered."}], True)
    assert said(reader.call("read_pages", {"document_id": "spec"})) == "Give first_page."
    assert said(reader.call("read_pages", {"document_id": "spec", "first_page": 40})).startswith("This document has pages 1 to")
    monkeypatch.setattr("app.search.search", lambda *a, **k: 1 / 0)
    assert said(reader.call("search_library", {"query": "seal"})) == "This could not be opened (ZeroDivisionError)."


# ---------------------------------------------------------------- D3 to D5: one reply


def test_d3_the_consent_record_holds_a_paper_before_its_words_go_out_and_a_refused_one_stays(library, monkeypatch):
    from app import claude_approved

    item, readable = library
    at_gate = []

    def refusal():
        ids = claude_approved.carried()
        with db.connect() as conn:
            held = {d for r in conn.execute("SELECT document_ids_json FROM query_claude_consent WHERE query_id = ?", (item["id"],)) for d in json.loads(r[0])}
        at_gate.append(ids <= held)
        return ("blocked", "invented") if "std" in ids else None

    monkeypatch.setattr(claude_approved, "refusal", refusal)
    gate = D._Gate(item["id"], "u1")
    monkeypatch.setattr(gate, "lets_out", lambda ids: ids)  # asked before anything goes out, for the code's own look at the cited clauses
    monkeypatch.setattr(D, "_Gate", lambda *a: gate)
    seen = []
    draft(item, readable, played(letter([PLAN, TESTED]), opens=(("read_pages", {"document_id": "spec", "first_page": 1}),
                                                                ("read_pages", {"document_id": "std", "first_page": 1})), seen=seen))  # fmt: skip
    assert at_gate and all(at_gate)
    assert "Plan 53B" in said(seen[0]["answers"][0]) and said(seen[0]["answers"][1]) == library_reader.NOT_OPEN
    assert "std" in gate.refused and "std" not in gate.given


def test_d4_the_sources_are_found_on_their_pages_and_the_cost_position_stays_as_written(library):
    item, readable = library
    made = draft(item, readable, played(letter([PLAN, TESTED])))
    answer = made["result"]["answer"]
    assert "**Company evaluation**" in answer and "**Resolution / instruction**" in answer and "**Notes for the engineer (not sent)**" in answer
    assert COST in answer and "document_id" not in answer and "Sources" not in answer
    assert [c["exact_quote"] for c in made["citations"]] == [PLAN["quote"], TESTED["quote"]]
    assert "clause 7.2, page 1 [S1]" in answer
    assert made["result"]["model"].startswith("claude")
    assert D._MARK.search(answer) and "to be checked" not in answer


@pytest.mark.parametrize("wrong", [
    {**TESTED, "quote": "Every seal shall be tested twice at the vendor works before shipment."},  # a word that is not on the page
    {**TESTED, "document_id": "secret", "quote": "Barrier fluid grade 46 is required."},  # a paper the person may not read
    {**TESTED, "document_id": "held", "quote": "Barrier fluid grade 68 is required."},
    {**TESTED, "page": 9, "picture": True},  # "seen on a picture" of a page never opened
])  # fmt: skip
def test_d4_a_quote_that_is_not_there_is_labelled_holds_approval_and_its_sentence_stays(library, wrong):
    from app.answer import QUERY_QUOTE_LABEL

    item, readable = library
    made = draft(item, readable, played(letter([PLAN, wrong])))
    answer = made["result"]["answer"]
    assert f"The change is at CONTRACTOR's cost and gives no extra time {QUERY_QUOTE_LABEL}." in answer
    assert technical_query_auto.QUOTE_REASON in technical_query_auto.approval_reasons({"answer": answer, "model": "claude", "citations_json": json.dumps(made["citations"])})
    assert "secret" not in answer and "INV-STD-999" not in answer


def test_a_clause_found_in_one_named_part_is_not_missing_in_the_other_and_a_refused_contract_is_not_searched(library, monkeypatch):
    item, readable = library
    asked = []
    rows = [{"clause": "4.1", "part": "Schedule K", "state": "not_found"}, {"clause": "4.1", "part": "Schedule L", "state": "found", "document_id": "spec"}]
    monkeypatch.setattr(D.technical_query_clause_exists, "safe_check", lambda what, allowed: asked.append(allowed) or rows)
    gate = D._Gate(item["id"], "u1")
    for words, held in (("Clause 4.1 of Schedule L and clause 5.2 of Schedule K agree.", False), ("Clause 4.1 of Schedule K. Clause 4.1 of Schedule L.", True),
                        ("Clause 4.1, Schedule K. Clause 4.1, Schedule L.", True), ("Schedule K (clause 4.1) and Schedule L (clause 4.1) agree.", True), ("Schedule K Rev 2, clause 4.1.", True)):  # fmt: skip
        assert [r["holds"] for r in D._cited(item, words, "", readable, gate)] == [held, False], words
    assert "spec" in gate.given  # named by its page: in the consent record first
    assert asked[0]
    monkeypatch.setattr(D._Gate, "_refusal", lambda self, ids: "no" if ids & asked[0] else None)
    assert not any(r.get("document_id") for r in D._cited(item, "q", "", readable, gate))
    assert not asked[-1]


@pytest.mark.parametrize("head", ["Papers contradict:", "**Papers contradict:**", "* Papers contradict:", "1. Papers contradict:", "\u2022 Papers contradict:", "[S1] Papers contradict:", "Papers contradict [S1]:", "[S1] [S2] Papers contradict:", "(a) Papers contradict:", "Note 1: Papers contradict:", "The papers contradict:", "Two design papers contradict -"])
def test_every_way_to_write_it_holds(head):
    assert D._CONTRADICT.match(f"- {head} one says 10, one 20")
    assert not D._CONTRADICT.match("- The papers contradict nothing: all say 10")


def test_papers_that_contradict_wait_for_the_engineer(library):
    item, readable = library
    made = draft(item, readable, played(letter([PLAN, TESTED], notes="- **Papers contradict:** the sheet says 10, the list says 20.\n- Clause 7.3 agrees.")))
    assert "- Decide this first, two design papers contradict each other: the sheet says 10" in made["result"]["answer"]
    assert technical_query_auto.CONFLICT_REASON in technical_query_auto.approval_reasons(made["result"])
    first = draft(item, readable, played(letter([PLAN, TESTED], notes="- **Decide first:** the manager's approval of the deviation.")))
    assert "- Decide this first, before the letter is approved: the manager's approval" in first["result"]["answer"]
    assert technical_query_auto.SETTLE_REASON in technical_query_auto.approval_reasons(first["result"])
    plain = draft(item, readable, played(letter([PLAN, TESTED], notes="- The papers contradict nothing.")))
    assert technical_query_auto.CONFLICT_REASON not in technical_query_auto.approval_reasons(plain["result"])


@pytest.mark.parametrize(("says", "held"), [
    *[(x, True) for x in ("", "Clause 11.9.9 governs. ", "Clause 1.11.9.9 of Schedule K was not found in the contract. ", "Under clause 11.9.9 CONTRACTOR shall not claim extra cost. ",
                          "Clause 11.9.9 governs; no extra cost is due. ", "Clause 11.9.9 was not found in Schedule L. ", "The report asked by clause 11.9.9 was not found in the submittal. ", "Clause 11.9.9 asks for a report, which was not found in the submittal. ", "CONTRACTOR does not have a claim under clause 11.9.9. ")],
    *[(x, False) for x in ("Clause 11.9.9 of Schedule K was not found in the contract documents held. ", "Clause 11.9.9 was not found in the contract documents held (Schedule K). ",
                           "**Clause 11.9.9** of Schedule K was not found in the contract documents held [S1]. ")],
])  # fmt: skip
def test_a_cited_clause_that_is_not_there_is_said_in_the_letter_or_holds(library, monkeypatch, says, held):
    item, readable = library
    missing = {"clause": "11.9.9", "part": "Schedule K", "state": "not_found", "searched": 1, "revision": None, "line": "Clause check: no clause 11.9.9 was found in Schedule K."}
    given, seen = [], []
    monkeypatch.setattr(D.technical_query_clause_exists, "safe_check", lambda asked, allowed: given.append(asked) or [missing])
    made = draft(item, readable, played(letter([PLAN, TESTED], evaluation=f"{says}Plan 53B is required for hazardous service [S1]. {COST}"), seen=seen))
    assert "no clause 11.9.9 was found in Schedule K" in seen[0]["task"] and missing["line"] in made["unresolved"]
    assert (technical_query_auto.DECIDED_REASON in technical_query_auto.approval_reasons(made["result"])) is held
    if "(Schedule K)" in says:
        assert "(Schedule K)." in made["result"]["answer"]  # no label: code itself found that it is not there
    assert set(given[0]) == {"subject", "extracted_question", "attachment_context"}  # only the words the session is given too


def test_the_facts_an_engineer_noted_for_the_project_go_to_every_session_and_stay_out_of_the_code(library, tmp_path, monkeypatch):
    item, readable = library
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    seen = []
    draft(item, readable, played(letter([PLAN, TESTED]), seen=seen))
    (tmp_path / "register_series.local.json").write_text(json.dumps({"writer_facts": ["The invented start date stands in INV-LET-9, page 1.", 7, "x" * 900]}))
    draft(item, readable, played(letter([PLAN, TESTED]), seen=seen))
    assert "Noted for this project" not in seen[0]["task"]
    assert "- The invented start date stands in INV-LET-9, page 1.\n" in seen[1]["task"] and "x" * 500 in seen[1]["task"] and "x" * 501 not in seen[1]["task"]


def test_a_note_may_quote_any_words_of_its_cited_page_and_the_letter_only_the_kept_words(library):
    item, readable = library
    label = technical_query_auto.QUOTE_LABEL
    beside = '"seal shall be tested at the vendor works"'  # on the page of [S1], outside the words kept for it
    assert label not in draft(item, readable, played(letter([PLAN], notes=f"- Clause 7.3 says {beside} [S1].")))["result"]["answer"]
    assert "page_texts" not in draft(item, readable, played(letter([PLAN])))["result"]
    wrong = draft(item, readable, played(letter([PLAN], notes='- It says "seal shall be painted yellow" [S1].')))
    assert label in wrong["result"]["answer"]
    held = draft(item, readable, played(letter([PLAN], evaluation=f"Plan 53B is required, {beside} [S1]. {COST}")))["result"]["answer"]
    assert label in held


@pytest.mark.parametrize(("record", "given"), [({"state": "replied"}, False), ({"state": "company_text"}, True), ({"state": "unreadable"}, True), (None, True)])
def test_the_querys_own_papers_stay_closed_once_a_reply_is_on_record(library, monkeypatch, record, given):
    from app import technical_query_records

    item, readable = library
    _doc("ownpaper", "signed.pdf", "We confirm the invented answer: class 300.")
    with db.connect() as conn:
        message = conn.execute("SELECT id FROM query_messages WHERE query_id=?", (item["id"],)).fetchone()[0]
        conn.execute("INSERT INTO query_attachments(id,message_id,filename,media_type,size_bytes,document_id,created_at) VALUES ('a1',?,'signed.pdf','application/pdf',1,'ownpaper','x')", (message,))
    monkeypatch.setattr(technical_query_records, "for_email", lambda _row: record)
    monkeypatch.setattr(D._Gate, "__call__", lambda _self, ids: frozenset(ids))
    seen = []
    draft(item, readable | {"ownpaper"}, played(letter([PLAN]), seen=seen), attachments=frozenset({"ownpaper"}))
    assert ("ownpaper" in seen[0]["reader"].ids) is given and ("We confirm the invented answer" in seen[0]["task"]) is given


def test_d4_a_source_the_letter_names_but_does_not_give_is_labelled(library):
    from app.answer import QUERY_QUOTE_LABEL

    item, readable = library
    assert QUERY_QUOTE_LABEL in draft(item, readable, played(letter([PLAN])))["result"]["answer"]


@pytest.mark.parametrize(("quote", "page", "found"), [
    ("the flush  plan shall be \u201cPlan 53B\u201d", 'x The flush plan shall be "Plan 53B" for', 'The flush plan shall be "Plan 53B'),
    ("10 \u2013 12 bar at the seal", "about 10 - 12 bar at the seal.", "10 - 12 bar at the seal"),
    ("12 bar at the seal", "about 112 bar at the seal", None), ("shall not exceed 12", "it shall not exceed 125 bar", None),
    ("is 5 bar or more", "it is 5 bar or more", "is 5 bar or more"), ("5 bar at the seal", "about 1.5 bar at the seal", None), ("it shall not exceed 5.", "it shall not exceed 5.5 bar", None),
    ("as in clause 7.2.", "as in clause 7.2.1 here", None), (".5 bar at the seal", "about 1.5 bar at the seal", None), ("2 inch valves are used", "1/2 inch valves are used", None),
    ("conforming seals are accepted", "non-conforming seals are accepted", None), ("it is so agreed here.", "It is so agreed here. Next", "It is so agreed here."), ("5 bar at the seal", "about -5 bar at the seal", None),
    ("acceptable for sour service", "unacceptable for sour service, but acceptable for sour service water", "acceptable for sour service"), ("shall be", "it shall be so", None),
    ("the rule INV-X-004 shall be read", "Here the rule INV-X-\n004 shall be read.", "the rule INV-X- 004 shall be read"), ("the high-pressure side is closed", "the high-\npressure side is closed", "the high- pressure side is closed"),
    ("type- a seal accepted", "The type- A seal accepted here", "type- A seal accepted"), ("-29 C at the inlet", "a range of 10-\n29 C at the inlet", None), ("-29 C at the inlet", "about -29 C at the inlet", "-29 C at the inlet"), ("metallic seals are accepted", "non-\nmetallic seals are accepted", None), ("short", "a short page", None), ("", "a page", None),
])  # fmt: skip
def test_a_quote_may_differ_only_in_spacing_case_and_the_shape_of_marks(quote, page, found):
    assert D.on_page(quote, page) == found


def test_d5_a_picture_and_a_number_nobody_can_find_are_said_beside_the_reply(library, monkeypatch):
    item, readable = library
    monkeypatch.setattr(library_reader.Reader, "look_at_page", lambda self, document_id, page: self.opened.add((document_id, page)) or self.pictured.add((document_id, page)) or [{"type": "text", "text": "a page"}])
    seen_there = {"n": 2, "document_id": "std", "page": 1, "clause": "", "quote": "the drawing shows two pumps", "picture": True}
    made = draft(item, readable, played(letter([PLAN, seen_there], evaluation="Plan 53B is required at 777 bar [S1]. Two pumps are shown [S2]."),
                                        opens=(("look_at_page", {"document_id": "std", "page": 1}), ("read_pages", {"document_id": "spec", "first_page": 1}))))  # fmt: skip
    beside = " ".join(made["unresolved"])
    assert "Two pumps are shown." in made["result"]["answer"]
    assert [x for x in made["unresolved"] if x.startswith("This sentence rests on")] == [D.PICTURE_SENTENCE.format(sentence="Two pumps are shown.")]
    assert "Read from the picture of a page" in beside and "777" in beside and "53" not in D.lone_numbers("Plan 53 [S1]", "Plan 53")


def test_the_forms_company_boxes_and_this_querys_own_reply_are_never_given(library, monkeypatch):
    from app import technical_query_material as M

    item, readable = library
    _doc("form", "INV-TQ-0002.pdf", "The contractor asks which plan applies. COMPANY writes: the hidden invented answer.")
    monkeypatch.setattr(M, "material", lambda conn, query_id, allowed, **_k: ("The contractor asks which plan applies.", frozenset({"form"})))
    monkeypatch.setattr(M, "form_begun", lambda document_id: True)
    monkeypatch.setattr(D._Gate, "_refusal", lambda self, ids: None)
    seen = []
    draft(item, readable | {"form"}, played(letter([PLAN, TESTED]), opens=(("read_pages", {"document_id": "form", "first_page": 1}), ("find_words", {"words": "hidden invented"}),
                                                                         ("read_pages", {"document_id": "spec", "first_page": 1})), seen=seen), frozenset({"form"}))  # fmt: skip
    assert "The contractor asks which plan applies." in seen[0]["task"]
    assert "hidden invented answer" not in json.dumps([seen[0]["task"], seen[0]["answers"]])


def test_a_picture_is_no_way_round_the_quote_check(library):
    """A page read as text only, or opened by nobody, is not "seen on a picture"."""
    from app.answer import QUERY_QUOTE_LABEL

    item, readable = library
    made = draft(item, readable, played(letter([PLAN, {**TESTED, "quote": "Seals need no test at all before shipment", "picture": True}])))
    assert QUERY_QUOTE_LABEL in made["result"]["answer"]


@pytest.mark.parametrize(("mark", "plain"), [
    ("[S1, S2]", "[S1][S2]"), ("[S1-S3]", "[S1][S2][S3]"), ("[S1 and S2]", "[S1][S2]"), ("[S2, page 4]", "[S2]"), ("[S1; 3]", "[S1][S3]"),
    ("[S1 to 3]", "[S1][S2][S3]"), ("[ S1 ]", "[S1]"), ("[s2]", "[S2]"), ("[S1, clause 7.2, page 1]", "[S1]"), ("[see page 4]", "[see page 4]"),
    ("[see S1]", "[S1]"), ("[S1 and 2, page 4]", "[S1][S2]"), ("[S1\u2013S3, page 4]", "[S1][S2][S3]"), ("[S355JR]", "[S355JR]"),
    ("[S1, clause 7.1.9 (page 4)]", "[S1]"), ("[S1, clause 7.1.9(b), page 4]", "[S1]"), ("[S1/S2]", "[S1][S2]"), ("[only at 50 barg, S1]", "(only at 50 barg) [S1]"),
    ("[the vendor's 2 seals]", "[the vendor's 2 seals]"), ("[S1, except for small valves]", "(except for small valves) [S1]"),
])  # fmt: skip
def test_every_shape_of_a_source_mark_is_read(mark, plain):
    assert D.plain_marks(f"It is so {mark}.") == f"It is so {plain}."


def test_a_mark_after_the_full_stop_goes_with_its_sentence():
    assert D.plain_marks("COMPANY does not accept it. [S1] [S2]\nNext.") == "COMPANY does not accept it [S1] [S2].\nNext."
    assert D.plain_marks("A 24 in. [S1] pump.") == "A 24 in. [S1] pump." and D.plain_marks("1. [S1] is the basis.") == "1. [S1] is the basis."


@pytest.mark.parametrize(("line", "plain"), [
    ('SCHEDULE "J" applies.', "SCHEDULE J applies."), ('Lines of 4" and 6" are clad.', "Lines of 4 inch and 6 inch are clad."),
    *[(x, x) for x in ('It is "acceptable for this service".', 'The seal is "not required".', 'states \u201cthe wall shall be 45"', 'says "valves of 4" size are used"', "COMPANY's part.")],
])  # fmt: skip
def test_only_a_real_quotation_faces_the_quote_check(line, plain):
    assert D.plain_quotes(line) == plain


def test_words_round_the_list_and_a_loose_notes_line_are_said(library):
    item, readable = library
    text = letter([PLAN, TESTED]).replace("Sources\n", "Sources\n[S1] was opened; request 3 is rejected: no data is held.\n").replace("- CONTRACTOR shall supply Plan 53B [S1].", "- CONTRACTOR shall supply Plan 53B [S1].\nNotes\n- Check before sending.")
    made = draft(item, readable, played(text))
    assert "no data is held" in made["result"]["answer"].split("(not sent)")[1] and D.LOOSE_NOTES in made["unresolved"]


def test_the_waiting_line_leaves_a_reply_that_another_press_is_writing(library, monkeypatch):
    from fastapi import HTTPException

    from app import technical_query_app_draft as AD
    from app import technical_query_jobs

    item, _readable = library
    noted = []
    monkeypatch.setattr(AD, "claude_only", lambda: True)
    monkeypatch.setattr(claude_host, "state", lambda feature, root=None: "ready")
    monkeypatch.setattr(AD, "_search_again", lambda *a: None)
    monkeypatch.setattr(AD, "_scope", lambda caller: None)
    monkeypatch.setattr(AD, "_note", lambda query_id, note: noted.append(note))
    monkeypatch.setattr(technical_query_jobs, "is_drafting", lambda query_id: False)

    def refuse(*a, **k):
        raise HTTPException(409, {"message": D.BUSY})

    monkeypatch.setattr(api, "generate_query_draft", refuse)
    assert AD.write(item["id"], {}) == "skipped" and noted == [None]


@pytest.mark.parametrize(("paper", "shown"), [("INVENTED PIPING SCHEDULE K", "INVENTED PIPING SCHEDULE K"), ("Schedule Z of another paper", "merged pages"), ("", "merged pages"),
                                                 ("INV-900 welding of pipes", "merged pages"), ("Piping schedule", "merged pages"), ("Part two valves", "Part two valves")])
def test_a_part_the_app_named_itself_is_called_by_its_printed_title(library, paper, shown):
    item, readable = library
    _doc("part", "Part 3 - merged pages 10-20.pdf", "Invented piping schedule K\nPart two\nValves\nSee also INV-900 welding of pipes.\nThe blue valve shall stay closed at all times.", role="CONTRACT_DOCUMENT")
    source = {"n": 1, "document_id": "part", "page": 1, "paper": paper, "clause": "", "quote": "The blue valve shall stay closed at all times."}
    made = draft(item, readable | {"part"}, played(letter([source], evaluation="The valve stays closed [S1]."), opens=(("read_pages", {"document_id": "part", "first_page": 1}),)))
    assert shown in made["result"]["answer"].split("**Basis**")[1].split("Notes")[0]


def test_the_marks_follow_their_source_when_the_numbers_change(library):
    item, readable = library
    oil = {"n": 1, "document_id": "std", "page": 1, "clause": "5.1", "quote": "The barrier fluid shall be a synthetic oil of grade 32."}
    made = draft(item, readable, played(letter([oil, {**PLAN, "n": 2}, {**TESTED, "n": 3}],
                 evaluation="Seals are tested at the works [S3]. Plan 53B is required [S2]. The oil grade is fixed [S1, page 1].").replace("Plan 53B [S1]", "Plan 53B [S2]"),
                 opens=(("read_pages", {"document_id": "spec", "first_page": 1}), ("read_pages", {"document_id": "std", "first_page": 1}))))  # fmt: skip
    quotes = [c["exact_quote"] for c in made["citations"]]
    assert "The oil grade is fixed [S3]." in made["result"]["answer"] and quotes[2] == oil["quote"]


def test_a_company_position_with_no_source_is_labelled_and_holds(library):
    item, readable = library
    made = draft(item, readable, played(letter([PLAN, TESTED], evaluation="Plan 53B is required [S1]. COMPANY accepts the deviation to use Plan 11.")))
    stored = {"answer": made["result"]["answer"], "model": "claude", "citations_json": json.dumps(made["citations"])}
    assert technical_query_auto.approval_reasons(stored)


def test_words_outside_the_letter_are_kept_as_notes_and_never_go_into_it():
    parts = D.parts_of("I checked all.\n\nCompany evaluation\nIt applies.\nNotes for COMPANY's engineer\n- internal one\nSources\n[]\nNotes\n- a late one")
    assert parts["evaluation"] == ["It applies."] and parts["resolution"] == []
    assert any("I checked all." in line for line in parts["notes"]) and {"- internal one", "- a late one"} <= set(parts["notes"])


@pytest.mark.parametrize("word", ["Note", "Note:", "Notes:", "**Note:**", "Sources of supply"])
def test_an_ordinary_line_of_the_letter_is_no_heading(word):
    parts = D.parts_of(f"Company evaluation\nIt applies.\n{word}\nRequest 2 is rejected.\nResolution / instruction\n- Do it.\n{word}\n- Test it.\nSources\n[]")
    assert "Request 2 is rejected." in parts["evaluation"] and "- Test it." in parts["resolution"] and not parts["notes"]


def test_words_after_the_list_of_sources_are_kept(library):
    item, readable = library
    after = letter([PLAN, TESTED]) + "\n\nRequest 3 is open [S2]: the vendor data is not held."
    answer = draft(item, readable, played(after))["result"]["answer"]
    notes = answer.split("Notes for the engineer (not sent)")[1]
    assert "the vendor data is not held" in notes and "to be checked" not in answer.split("Notes for the engineer (not sent)")[0]


def test_who_asks_is_read_from_the_querys_own_words_alone(library, monkeypatch):
    from app import chat_model, claude_approved
    from app import technical_query_direction as TD

    item, _readable = library
    asked = []

    def generate(system, prompt, **kw):
        asked.append((prompt, claude_approved.carried()))
        return {"response": json.dumps({"direction": TD.INTERFACE, "asking_party": "other_party", "type": "IQ"})}

    monkeypatch.setattr(chat_model, "generate", generate)
    monkeypatch.setattr(TD, "ai_enabled", lambda: True)
    monkeypatch.setattr(TD, "by_code", lambda query: None)
    direction, unread = api._who_asks(item)
    assert asked and not asked[0][1] and TD.is_interface(direction) and unread is None


def test_a_second_press_never_starts_a_second_session(library):
    from app.technical_query_agent import Investigation

    item, readable = library
    with Investigation.LOCK:
        Investigation.STOPS[item["id"]] = threading.Event()
    try:
        with pytest.raises(D.NotWritten, match="already being written"):
            draft(item, readable, lambda *a, **k: pytest.fail("no session"))
        assert item["id"] in Investigation.STOPS  # the first one's Stop still works
    finally:
        Investigation.STOPS.pop(item["id"], None)


@pytest.mark.parametrize("text", ["", "I could not find anything.", "Resolution / instruction\n- Do it."])
def test_an_answer_without_an_evaluation_is_no_reply(library, text):
    item, readable = library
    with pytest.raises(D.NotWritten):
        draft(item, readable, played(text))


# ---------------------------------------------------------------- D6: the session itself, with a played program and the real relay

PROGRAM = r'''
import json, os, subprocess, sys, time
config = json.load(open(sys.argv[sys.argv.index("--mcp-config") + 1]))["mcpServers"]["library"]
task = sys.stdin.read()
def out(**body): print(json.dumps(body), flush=True)
out(type="system", subtype="init", apiKeySource=os.environ.get("PLAY_KEY", "none"))
relay = subprocess.Popen([config["command"], *config["args"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
def ask(mid, method, **params):
    relay.stdin.write(json.dumps({"jsonrpc": "2.0", "id": mid, "method": method, "params": params}) + "\n"); relay.stdin.flush()
    return json.loads(relay.stdout.readline())["result"]
ask(1, "initialize")
names = [t["name"] for t in ask(2, "tools/list")["tools"]]
page = ask(3, "tools/call", name="read_pages", arguments={"document_id": "spec", "first_page": 1})
out(type="assistant", message={"id": "m1", "model": "claude-invented", "content": []})
if "WAIT" in task: time.sleep(60)
def part(**event): out(type="stream_event", event=event)
if "--include-partial-messages" in sys.argv:
    for said in ("I open a page. ", "The first line. "), ("Ten days. ", "The clause says so."):
        part(type="message_start", message={"id": said[0]})
        part(type="content_block_delta", delta={"type": "thinking_delta", "thinking": "a hidden thought"})
        for words in said:
            part(type="content_block_delta", delta={"type": "text_delta", "text": words})
            time.sleep(0.5)
secrets = sorted(k for k in os.environ if "KEY" in k or "TOKEN" in k and k != "MAX_MCP_OUTPUT_TOKENS")
out(type="result", subtype="success", is_error="FAIL" in task, result=json.dumps({"tools": names, "page": page["content"][0]["text"], "secrets": secrets, "argv": sys.argv}))
'''


@pytest.fixture
def program(tmp_path, monkeypatch):
    path = tmp_path / "claude"
    path.write_text(f"#!{sys.executable}\n{PROGRAM}")
    path.chmod(0o755)
    monkeypatch.setattr(claude_session, "program", lambda: str(path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "invented")
    monkeypatch.setenv("SOME_TOKEN", "invented")
    return path


def _session(task="Which plan?", **kw):
    return claude_session.run("Be brief.", task, library_reader.Reader({"spec"}), step="test", feature=claude_host.TECHNICAL_QUERY, **{"seconds": 30, **kw})


def _left():
    root = claude_host.queue_dir() / "sessions"
    return list(root.iterdir()) if root.is_dir() else []


def test_d6_a_session_reads_through_the_relay_without_a_key_and_leaves_nothing_on_disk(library, program):
    heard = []
    answer = _session(heard=lambda *counts: heard.append(counts))
    got = json.loads(answer.text)
    assert answer.ended == claude_session.FINISHED and answer.model == "claude-invented" and (answer.requests, answer.calls) == (1, 1)
    assert got["tools"] == list(library_reader.NAMES) and "Plan 53B" in got["page"] and got["secrets"] == []
    assert "Which plan?" not in " ".join(got["argv"])  # the task goes through standard input, never on the command line
    assert got["argv"][got["argv"].index("--tools") + 1] == ""  # no built-in tool at all
    assert _left() == []
    line = json.loads((settings.data_dir / "logs" / "mcp-usage.jsonl").read_text().splitlines()[-1])
    assert line["documents"] == ["spec"] and "Plan" not in json.dumps(line)


def test_the_words_are_told_while_they_are_written_and_never_its_thinking(library, program):
    told = []
    answer = _session(said=told.append)
    assert answer.ended == claude_session.FINISHED and "tools" in answer.text  # the answer is the program's own last word, not the pieces
    assert told[-1] == "Ten days. The clause says so." and "Ten days. " in told  # whole so far, and a new message begins anew
    assert not [t for t in told if "hidden" in t or ("page" in t and "Ten" in t)]
    line = json.loads((settings.data_dir / "logs" / "mcp-usage.jsonl").read_text().splitlines()[-1])
    assert 0 < line["first_heard"] <= line["last_words_from"] <= line["seconds"] and "Ten" not in json.dumps(line)


def test_without_a_listener_the_program_is_asked_as_before(library, program):
    answer = _session()
    assert "--include-partial-messages" not in json.loads(answer.text)["argv"]
    line = json.loads((settings.data_dir / "logs" / "mcp-usage.jsonl").read_text().splitlines()[-1])
    assert line["first_heard"] > 0 and line["last_words_from"] is None


def test_a_piece_that_is_no_piece_is_passed_over():
    talk = claude_session._Talk()
    for event in (None, "x", {}, {"type": "content_block_delta"}, {"type": "content_block_delta", "delta": None}, {"type": "content_block_delta", "delta": {"type": "text_delta"}}):
        talk.hear(json.dumps({"type": "stream_event", "event": event}))
    assert talk.writing == "" and not talk.done


def test_d6_a_failed_stopped_late_or_paid_session_gives_no_answer(library, program, monkeypatch):
    failed = _session("FAIL")
    assert (failed.ended, failed.text) == (claude_session.FAILED, "")
    late = _session("WAIT", seconds=1.5)
    assert (late.ended, late.text) == (claude_session.TOO_LONG, "")
    stop = threading.Event()
    threading.Timer(1.0, stop.set).start()
    stopped = _session("WAIT", stop=stop)
    assert stopped.ended == claude_session.STOPPED and stopped.seconds < 15
    monkeypatch.setattr(claude_session, "ENVIRONMENT", (*claude_session.ENVIRONMENT, "PLAY_KEY"))
    monkeypatch.setenv("PLAY_KEY", "ANTHROPIC_API_KEY")
    paid = _session("WAIT")
    assert (paid.ended, paid.text) == (claude_session.PAID, "")
    monkeypatch.setattr(claude_session, "program", lambda: None)
    assert _session().ended == claude_session.NOT_FOUND
    assert _left() == []


def test_d6_the_program_is_always_given_the_users_name(library, program, monkeypatch):
    """Live's server was started with HOME and PATH only: the program did not find its sign-in (24 Dec 2026)."""
    import pwd

    for name in ("USER", "LOGNAME"):
        monkeypatch.delenv(name, raising=False)
    env = claude_session._environment(str(program))
    assert env["USER"] == env["LOGNAME"] == pwd.getpwuid(os.getuid()).pw_name
    monkeypatch.setenv("USER", "somebody")
    assert claude_session._environment(str(program))["USER"] == "somebody"


def test_d6_a_program_that_is_not_signed_in_is_said_so():
    talk = claude_session._Talk()
    talk.hear(json.dumps({"type": "result", "is_error": True, "result": "Not logged in \u00b7 Please run /login"}))
    assert talk.signed_out and not talk.used_up
    talk = claude_session._Talk()
    talk.hear(json.dumps({"type": "result", "is_error": False, "result": "The operator is not logged in."}))
    assert not talk.signed_out


def test_d6_the_relay_ends_a_session_whose_app_is_gone(tmp_path):
    import importlib.util
    import subprocess

    spec = importlib.util.spec_from_file_location("relay", claude_session.RELAY)
    relay = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(relay)
    over = subprocess.Popen([sys.executable, "-c", "pass"])
    over.wait()
    (tmp_path / "owner.json").write_text(json.dumps({"pid": os.getpid()}))
    assert not relay.app_is_gone(tmp_path) and claude_session._owned(tmp_path)
    (tmp_path / "owner.json").write_text(json.dumps({"pid": over.pid}))
    assert relay.app_is_gone(tmp_path) and relay.app_is_gone(tmp_path / "none") and not claude_session._owned(tmp_path)


def test_every_tool_tells_the_program_how_long_its_answer_may_be(library):
    """Without it the Claude program keeps a long answer back and hands on its first lines only."""
    assert all(t["_meta"]["anthropic/maxResultSizeChars"] == library_reader.ANSWER_CHARS < 49_000 for t in library_reader.TOOLS)
    with db.connect() as conn:
        conn.execute("UPDATE documents SET page_count = 12 WHERE id = 'spec'")
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('spec',12,?,1,0)", ("one very long page " * 5000,))
    for n in range(2, 12):
        with db.connect() as conn:
            conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('spec',?,?,1,0)", (n, "word " * 4000))
    page = said(library_reader.Reader({"spec"}).call("read_pages", {"document_id": "spec", "first_page": 1, "last_page": 11}))
    assert len(page) <= library_reader.ANSWER_CHARS and "go on from page" in page
    for name, arguments in (("read_pages", {"document_id": "spec", "first_page": 12}), ("find_words", {"words": "word word", "limit": 100})):
        assert len(said(library_reader.Reader({"spec"}).call(name, arguments))) <= library_reader.ANSWER_CHARS
    assert "cut here" in said(library_reader.Reader({"spec"}).call("read_pages", {"document_id": "spec", "first_page": 12}))


def test_an_answer_the_program_kept_back_is_said_beside_the_reply(library):
    item, readable = library

    def run(*a, **k):
        done = played(letter([PLAN, TESTED]))(*a, **k)
        done.kept_back = 2
        return done

    assert any(line.startswith("2 answer(s) of the library were too long") for line in draft(item, readable, run)["unresolved"])
    talk = claude_session._Talk()
    talk.hear(json.dumps({"type": "user", "message": {"content": "Error: Output too large (81 KB). Full output saved to: /x"}}))
    assert talk.kept_back == 1


def test_d6_a_folder_left_by_a_stopped_app_is_removed(library, tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    os.utime(old, (1, 1))
    assert claude_session.sweep(tmp_path) == 1 and not old.exists() and new.exists()


# ---------------------------------------------------------------- D7: the draft route


def _press(monkeypatch, item, readable, run):
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", True)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (True, None))
    monkeypatch.setattr(claude_host, "state", lambda feature, root=None: "ready")
    monkeypatch.setattr(claude_host, "busy_with_review", lambda root=None: False)
    monkeypatch.setattr(D.drafted, "__kwdefaults__", {**D.drafted.__kwdefaults__, "run": run})
    return api.generate_query_draft(item["id"], AccessScope("u1", readable, capabilities=REVIEWER), api.GenerateDraftIn(engine="claude"))


def test_d7_the_route_stores_the_sessions_reply(library, monkeypatch):
    item, readable = library
    monkeypatch.setattr(settings, "technical_query_direct_enabled", True)
    out = _press(monkeypatch, item, readable, played(letter([PLAN, TESTED])))
    assert COST in out["drafts"][-1]["answer"] and out["drafts"][-1]["model"].startswith("claude")
    assert out["status"] == "awaiting_review" or out["drafts"][-1]["answer"]


def test_d7_a_session_that_did_not_finish_saves_nothing_and_says_so(library, monkeypatch):
    from fastapi import HTTPException

    item, readable = library
    monkeypatch.setattr(settings, "technical_query_direct_enabled", True)
    with pytest.raises(HTTPException) as refused:
        _press(monkeypatch, item, readable, lambda *a, **k: claude_session.Answer(ended=claude_session.TOO_LONG))
    assert refused.value.status_code == 503 and claude_session.TOO_LONG in str(refused.value.detail)
    assert not tq.get(item["id"], "u1", False, True)["drafts"]
    monkeypatch.undo()


def test_d7_a_failed_press_leaves_the_earlier_reply_waiting_for_approval(library, monkeypatch):
    from fastapi import HTTPException

    item, readable = library
    monkeypatch.setattr(settings, "technical_query_direct_enabled", True)
    _press(monkeypatch, item, readable, played(letter([PLAN, TESTED])))
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status = 'awaiting_review' WHERE id = ?", (item["id"],))
    def broken(*_a, **_k):
        raise RuntimeError("an invented fault")

    for run, error in ((lambda *a, **k: claude_session.Answer(ended=claude_session.FAILED), HTTPException), (broken, RuntimeError)):
        with pytest.raises(error):
            _press(monkeypatch, item, readable, run)
        after = tq.get(item["id"], "u1", False, True)
        assert after["status"] == "awaiting_review" and len(after["drafts"]) == 1


def test_d7_with_the_way_back_switch_off_no_session_starts(library, monkeypatch):
    item, readable = library
    monkeypatch.setattr("app.verified_passages.answer", lambda *a, **k: {"answer_type": "model_unavailable"})
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        _press(monkeypatch, item, readable, lambda *a, **k: pytest.fail("no session is started"))


def test_d6_the_end_of_the_sign_in_is_asked_on_the_side_and_nothing_else_is_kept(tmp_path, monkeypatch):
    calls = tmp_path / "calls"
    fake = tmp_path / "claude"
    fake.write_text(f"#!/bin/sh\necho x >> {calls}\necho '{{\"loggedIn\": true, \"email\": \"a@b.test\", \"loginExpiresAt\": \"2030-02-03T10:00:00Z\"}}'\n")
    fake.chmod(0o755)
    monkeypatch.setattr(claude_session, "program", lambda: str(fake))
    monkeypatch.setattr(claude_session, "_sign_in", (0.0, None))

    def asked() -> str | None:
        claude_session.sign_in_ends()  # the first page does not wait for the answer
        with claude_session._asking:
            pass
        return claude_session.sign_in_ends()

    assert [asked() for _ in range(3)] == ["2030-02-03"] * 3
    assert calls.read_text().count("x") == 1
    assert "b.test" not in str(claude_session._sign_in)
    for said, ends in (("nonsense", None), ('{"loggedIn": false, "loginExpiresAt": null}', claude_session.SIGNED_OUT)):
        fake.write_text(f"#!/bin/sh\necho '{said}'\n")
        monkeypatch.setattr(claude_session, "_sign_in", (0.0, None))
        assert asked() == ends


@pytest.mark.parametrize("note", ["Decide first - x", "Decide-first: x", "Decide first. x", "Decide first (COMPANY): x", "[S1] Decide first: x", "a) Decide first: x", "Note: Decide first: x",
                                  "Clause 5 applies. Decide first: x", "Decide  first: x", "Decide\u00a0first: x", "**Decide first**", "**Decide this** first before it goes"])
def test_d7_a_point_to_decide_first_holds_however_it_is_written(library, note):
    item, readable = library
    result = draft(item, readable, played(letter([PLAN, TESTED], notes=f"- {note}")))["result"]
    assert technical_query_auto.SETTLE_REASON in technical_query_auto.approval_reasons(result)


def test_d7_a_point_to_decide_keeps_its_own_words():
    said = technical_query_direct._held_first("- 1. Decide first: the design papers contradict nothing; COMPANY approves the deviation.")
    assert said == "- Decide this first, before the letter is approved: the design papers contradict nothing; COMPANY approves the deviation."


def _remarked(monkeypatch, item, readable, run, remark):
    monkeypatch.setattr(settings, "technical_query_direct_enabled", True)
    _press(monkeypatch, item, readable, played(letter([PLAN, TESTED])))
    monkeypatch.setattr(D.drafted, "__kwdefaults__", {**D.drafted.__kwdefaults__, "run": run})
    return api.generate_query_draft(item["id"], AccessScope("u1", readable, capabilities=REVIEWER), api.GenerateDraftIn(engine="claude", remark=remark))


def test_d8_a_remark_goes_to_claude_with_the_present_reply_and_the_new_one_stays_claudes(library, monkeypatch):
    item, readable = library
    told = []

    def run(system, task, reader, **rest):
        told.append(task)
        return played(letter([PLAN, TESTED], evaluation="Plan 53B is required, as remarked [S1]."))(system, task, reader, **rest)

    out = _remarked(monkeypatch, item, readable, run, " Say that plan 53B is required. ")
    assert "THE ENGINEER'S REMARK ON IT:\nSay that plan 53B is required.\n" in told[0] and COST.split(" [S")[0] in told[0].split("THE PRESENT REPLY", 1)[1]
    assert len(out["drafts"]) == 2 and "as remarked" in out["drafts"][-1]["answer"] and out["drafts"][-1]["model"].startswith("claude")
    # it was for that reply: the next press does not repeat it
    api.generate_query_draft(item["id"], AccessScope("u1", readable, capabilities=REVIEWER), api.GenerateDraftIn(engine="claude"))
    assert "REMARK" not in told[1]


def test_d8_an_old_letter_with_working_notes_is_no_pattern_for_the_new_one():
    old = {"id": "d1", "model": "claude-x", "answer": "Refused (cited words: shall not be used).", "citations_json": '[{"document_id": "std"}]', "earlier_rulings_json": '{"queries": []}'}
    for draft_, goes in ((old, False), ({**old, "answer": "Refused."}, True)):
        item = {"id": "q", "status": "awaiting_review", "drafts": [draft_], "events": [{"event": technical_query_remark.EVENT, "detail": "draft=d1; Shorter.", "actor_user_id": "u1"}]}
        said, papers, _replies = technical_query_remark.task(item, lambda ids: ids, "u1")
        assert "Shorter." in said and ("Refused" in said) is goes and bool(papers) is goes


def test_d8_a_failed_try_keeps_the_remark_for_the_next(library, monkeypatch):
    from fastapi import HTTPException

    item, readable = library
    with pytest.raises(HTTPException):
        _remarked(monkeypatch, item, readable, lambda *a, **k: claude_session.Answer(ended=claude_session.FAILED), "An invented remark.")
    assert technical_query_remark.of(tq.get(item["id"], "u1", False, True)) == "An invented remark."


def test_d8_a_person_who_may_not_open_a_cited_paper_never_hands_the_present_reply_on(library):
    import json

    def told(gate, by="u1", **draft):
        latest = {"id": "d1", "model": "claude-x", "answer": "A held secret [S1].", "citations": [{"document_id": "seen"}], **draft}
        item = {"id": "q", "status": "awaiting_review", "drafts": [latest], "events": [{"event": technical_query_remark.EVENT, "actor_user_id": "u1", "detail": "draft=d1; Shorter."}]}
        return technical_query_remark.task(item, gate, by)

    def only_seen(ids):
        return ids & {"seen"}

    assert "secret.\n" in told(only_seen)[0] and told(only_seen)[1] == {"seen"}
    behind = [{"citations": [{"document_id": "hidden"}]}, {"earlier_rulings_json": json.dumps({"named": ["hidden"]})}, {"earlier_rulings_json": json.dumps({"documents": ["hidden"]})},
              {"earlier_rulings_json": json.dumps({"queries": ["q0"]})}, {"earlier_rulings_json": "{"}, {"unresolved_json": json.dumps([D.PICTURE_NOTE.format(names="An invented sheet")])}]  # fmt: skip
    for case in behind:
        kept = told(only_seen, **case)[0]
        assert "secret" not in kept and "Shorter." in kept, case
        assert told(only_seen, by="u2", **case)[0] == "", case  # another person's remark speaks of a reply this one may not see


def test_d8_a_number_no_page_has_is_still_said_after_a_remark_and_the_old_list_of_sources_is_not_handed_on(library, monkeypatch):
    item, readable = library
    told = []

    def run(system, task, reader, **rest):
        told.append(task)
        return played(letter([PLAN, TESTED], evaluation="Plan 53B is required within 4711 days [S1]."))(system, task, reader, **rest)

    out = _remarked(monkeypatch, item, readable, run, "Say 4711 days.")
    assert any("4711" in str(line) for line in [out["drafts"][-1]["unresolved_json"]])
    old = told[0].split("THE PRESENT REPLY", 1)[1]
    assert "[S1]" not in old and "**Basis**" not in old


def test_d8_a_remark_is_not_shown_where_the_reply_is_hidden_and_not_taken_for_another_projects_letter(library, monkeypatch):
    from fastapi import HTTPException

    shown = api._drafts_hidden({"drafts": [{"id": "d"}], "events": [{"event": technical_query_remark.EVENT, "detail": "draft=d; quotes it"}, {"event": "created", "detail": None}]})
    assert [e["event"] for e in shown["events"]] == ["created"]
    item, readable = library
    monkeypatch.setattr(api.technical_query_direction, "is_interface", lambda direction: True)
    with pytest.raises(HTTPException) as refused:
        _remarked(monkeypatch, item, readable, played(letter([PLAN, TESTED])), "Shorter.")
    assert refused.value.status_code in (409, 503)


@pytest.mark.parametrize("change", [{"model": None}, {"prompt_version": "word-import-1"}, {"model": "qwen-local"}])
def test_d8_a_persons_own_words_are_never_rewritten_on_a_remark(change):
    item = {"id": "q", "status": "awaiting_review", "drafts": [{"id": "d1", "model": "claude-x", "answer": "x", **change}]}
    assert not technical_query_remark.may(item)
    assert technical_query_remark.may({**item, "drafts": [{"id": "d1", "model": "claude-x", "answer": "x"}]})
    assert not technical_query_remark.may({**item, "status": "approved", "drafts": [{"id": "d1", "model": "claude-x", "answer": "x"}]})


def test_d9_a_reply_of_the_small_ai_is_never_ready_for_approval_while_claude_writes_the_replies(monkeypatch):
    """Nine such replies answered another question than the one asked (25 Dec 2026)."""
    from app import technical_query_approval, technical_query_inbox

    row = {"status": "awaiting_review"}
    local, claude = {"id": "d", "model": "qwen-invented:9b", "answer": "Yes."}, {"id": "d", "model": "claude-x", "answer": "Yes."}
    word, typed = {**local, "prompt_version": "word-import-1"}, {"id": "d", "model": None, "answer": "Yes."}
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", True)
    for lane in (True, False):
        monkeypatch.setattr(settings, "aim_mcp_host_enabled", lane)
        assert technical_query_approval.small_ai(local) is lane
        assert (technical_query_auto.SMALL_AI_REASON in technical_query_auto.approval_reasons(local)) is lane
        status = technical_query_inbox.delivery_status(row, local, [])
        assert status == (technical_query_inbox.DRAFT if lane else technical_query_inbox.AWAITING)
        assert (technical_query_inbox.next_action(row, status, "none") == "Have this reply written again") is lane
        for other in (claude, word, typed):
            assert not technical_query_approval.small_ai(other)
            assert technical_query_inbox.delivery_status(row, other, []) == technical_query_inbox.AWAITING


def test_d9_an_old_letter_with_working_notes_in_it_is_never_offered_for_approval():
    from app import technical_query_approval, technical_query_inbox
    from app.technical_query_reply_format import NOTES_HEADING

    row, note = {"status": "awaiting_review"}, "The tank is refused (cited words: shall not be used)."
    old = {"id": "d", "model": "claude-x", "answer": note, "earlier_rulings_json": '{"queries": []}'}
    assert technical_query_approval.old_reply(old) and technical_query_auto.WORKING_NOTES_REASON in technical_query_auto.approval_reasons(old)
    assert technical_query_inbox.delivery_status(row, old, []) == technical_query_inbox.DRAFT
    assert technical_query_approval.working_notes({**old, "earlier_rulings_json": "{bad"})
    for other in ({**old, "earlier_rulings_json": '{"named": []}'}, {**old, "model": None}, {**old, "prompt_version": "word-import-1"},
                  {**old, "answer": f"The tank is refused.\n\n{NOTES_HEADING}\n- {note}"}, {**old, "answer": None}, None):  # fmt: skip
        assert not technical_query_approval.working_notes(other)
    assert technical_query_inbox.delivery_status(row, {**old, "answer": "The tank is refused."}, []) == technical_query_inbox.AWAITING


def test_d9_the_list_says_old_reply_for_such_a_letter(library):
    from app import technical_query_inbox

    item, _readable = library
    with db.connect() as conn:
        conn.execute("INSERT INTO query_drafts(id,query_id,version,answer,model,created_at) VALUES ('o1',?,1,'Refused (cited words: shall not be used).','claude-x','2026')", (item["id"],))
        conn.execute("UPDATE technical_queries SET status='awaiting_review' WHERE id=?", (item["id"],))
        lines = technical_query_inbox.describe(conn, [{**item, "status": "awaiting_review"}], read=False)
    assert next(r for r in tq.list_queries("u1", False, True) if r["id"] == item["id"])["reply_by"] == "old"
    assert lines[item["id"]]["status"] == technical_query_inbox.DRAFT


@pytest.mark.parametrize("text", ["COMPANY confirms that the invented sheet Rev. 00 governs the tank.", "COMPANY confirms the invented drawing Rev. B for the tank.",
                                  "COMPANY confirms the invented drawing Rev. C01 for the tank.",
                                  "COMPANY accepts the invented seal of bid answer Sr. No. 12 for the tank.", "COMPANY accepts the invented seal of Sr. 12 for the tank.", "COMPANY accepts the invented seal of S. No. 12 for the tank.",
                                  "COMPANY confirms the invented paving height El. +104.050 for the tank."])  # fmt: skip
def test_e1_a_label_never_stands_inside_a_revision(text):
    from app import technical_query_unsupported as U

    assert U.label(text, [], [])[0] == f"{text} {U.POSITION_LABEL}"


@pytest.mark.parametrize("first, second", [
    ("COMPANY confirms the answer is No.", "A waiver is required by clause 4.2 [S1]."),
    ("COMPANY accepts the invented seal at 5 bar Max.", "A test is required [S1]."),
    ("COMPANY accepts the deviation to 10 bar Min.", "3 tests are required by clause 4 [S1]."),
    ("COMPANY accepts the invented seal, see Ref.", "A valve is needed by clause 4 [S1]."),
    ("COMPANY accepts the invented sheet in its first Rev.", "A test is required [S1]."),
    ("COMPANY accepts the invented grade S.", "3 tests are required [S1]."),
    ("COMPANY confirms the answer is No.", "3 tests are required [S1]."),
])  # fmt: skip
def test_e1_a_position_never_borrows_the_source_of_the_next_sentence(first, second):
    from app import technical_query_unsupported as U

    assert U.label(f"{first} {second}", [], [])[0] == f"{first} {U.POSITION_LABEL} {second}"


def test_the_brief_never_has_the_letter_show_the_contractor_the_way_to_a_claim():
    """25 Dec 2026: eight of seventeen approved replies told the contractor under which clause to ask for more; COMPANY's own words never do."""
    brief = D.BRIEF.lower()
    assert "never invites, suggests or explains a claim" in brief and "the contractor may ask for it" not in brief and "points the contractor to a change" not in brief
    assert "cost and time are two questions" in brief and "a further paper, other than those two" in brief and "the notes always have a \"decide first:\" line on cost and time" in brief
    for open_line in ("This reply does not decide cost or time.", "This reply does not decide time.", "This reply does not decide cost."):
        assert open_line in D.BRIEF and not technical_query_cost.states(open_line)  # the app's own check reads it as open, not as a position


def test_a_right_reply_is_not_doubted_and_a_short_time_line_is_not_missed():
    """Trial of 25 Dec 2026: three right replies carried false alarms, and their short "Time:" lines were not held for a person."""
    from app import technical_query_auto as A
    from app import technical_query_cost as K
    from app.technical_query_reply_format import NOTES_HEADING

    # a list dash before a paper's number is no minus sign; a minus sign still is one
    assert D.on_page("99-PAINT-005 (Painting of Water Pumps)", "Papers: -99-PAINT-005 (Painting of Water Pumps)")
    assert D.on_page("99 C is the lowest invented temperature", "at -99 C is the lowest invented temperature") is None
    assert D.on_page("99-PAINT is the lowest invented value", "at -99-PAINT is the lowest invented value") is None
    # a short word in quotation marks is paired before it is left out: what stands between two quotes is no quote
    line = 'Tick "No" for both. If so, write "the invented pump is red" [S1].'
    assert A.unsupported_quotes(line, {1: "the invented pump is red"}) == 0 and A.unsupported_quotes(line, {1: "it is blue"}) == 1
    # an inch sign opens nothing: the real quote behind it is still read, exactly as before
    for inch in ('The nozzle is 6", "the valve is purple" [S1].', 'DN 50 (2"), "the valve is purple" [S1].', '2" "the valve is purple" [S1].', 'a "2" "the valve is purple" [S1].', '"a 6" valve is purple" [S1].'):
        assert A.unsupported_quotes(inch, {1: "the valve is green"}) >= 1
    # the app's own sentence, suggested in a note, is nobody's quotation; in the letter it still is checked
    own = 'write "This reply does not decide cost or time."'
    reply = f"**Company evaluation**\nIt is red. {{}}\n\n{NOTES_HEADING}\n- Decide first: is it red? If not, {{}}"
    result = {"passages": [], "page_texts": {1: "x"}}
    assert A.label_reply_quotes(reply.format("", own), result, "")[1]["not_found"] == 0
    assert A.label_reply_quotes(reply.format(own, "say so."), result, "")[1]["not_found"] == 1
    assert A.label_reply_quotes(reply.format("", 'write "an invented sentence."'), result, "")[1]["not_found"] == 1
    for said in ("Cost: nothing extra is due under Annex Q, 9.9 [S1].", "Time: no added time, because it was in scope from the start [S2].", "There is no extension of the invented date.", "Time: none.", "Cost, time: none", "Time impact: none.", "Cost - none", "This decision adds no time.", "No extension of time is due."):
        assert K.states(said)
    for plain in ("Time: This reply does not decide time.", "This reply does not decide cost or time.", "**Cost and time**", "No extension piece is needed on the nozzle.", "Schedule B: the invented valve is red.", "Time: 10 s closing time.", "Time: 30 minutes at test pressure.", "Price: see Schedule C.",
                  "The valve does not need more time to close than 10 s.", "No extension of the stem is required.", "Give no more time for curing."):  # fmt: skip
        assert not K.states(plain)


def test_the_brief_never_leaves_the_contractor_waiting():
    """25 Dec 2026: sixteen of seventeen approved replies left a point open without a date or a basis to work on."""
    brief = " ".join(D.BRIEF.split())
    assert "An open point never leaves the contractor waiting." in brief and "the letter gives the basis an opened paper supports, never an assumed value" in brief
    assert "That no paper was found is never COMPANY's answer" in brief and "in the contract documents held.\"" in brief  # the one sentence the code reads word for word


@pytest.mark.parametrize(("status", "draft", "words"), [
    ("awaiting_review", {"model": "claude-x", "prompt_version": "word-import-1"}, "CORRECTED_REPLY_STAYS"),
    ("awaiting_review", {"model": None}, "CORRECTED_REPLY_STAYS"),
    ("approved", {"model": "claude-x"}, "APPROVED_REPLY_STAYS"),
])  # fmt: skip
def test_a_reply_that_may_not_be_written_over_is_said_before_the_ai_starts(library, monkeypatch, status, draft, words):
    """25 Dec 2026: the AI wrote for eight minutes and only then heard that its reply was not taken."""
    from fastapi import HTTPException

    item, readable = library
    kept = {**item, "status": status, "drafts": [{"id": "d1", "version": 1, "answer": "Yes.", **draft}]}
    monkeypatch.setattr(api.technical_queries, "get", lambda *a, **k: kept)
    monkeypatch.setattr(api.technical_query_wording, "renew", lambda query_id: False)
    monkeypatch.setattr(claude_host, "state", lambda feature: "ready")
    monkeypatch.setattr(claude_host, "ready", lambda feature: (True, None))
    monkeypatch.setattr(claude_host, "busy_with_review", lambda: False)
    monkeypatch.setattr(claude_host, "lane_on", lambda feature: True)
    monkeypatch.setattr(api, "_direct_draft", lambda *a, **k: pytest.fail("the AI was started"))
    for in_line in (False, True):  # the page's own press asks for the line
        with pytest.raises(HTTPException) as refused:
            api._generated(item["id"], AccessScope("u1", readable, capabilities=REVIEWER), api.GenerateDraftIn(engine="claude", in_line=in_line), [])
        assert refused.value.status_code == 409 and getattr(technical_query_auto, words) in str(refused.value.detail)


@pytest.mark.parametrize("item", [
    {"status": "changes_requested", "drafts": [{"model": None}]}, {"status": "drafting", "drafts": [{"model": "claude-x"}]}, {"status": "triage", "drafts": []},
])  # fmt: skip
def test_a_reply_that_was_sent_back_may_be_written_again(item):
    assert technical_query_auto.keeps_its_reply(item) is None


def test_a_page_with_words_of_its_own_also_gives_what_only_the_picture_reading_saw():
    # ECC check of 27 Dec 2026: on a drawing the session got the stamps and never heard of the words the search had found there
    from app import library_reader as L

    stamps = "Issued for design. Checked by the invented office. Sheet 1 of 2, revision B, not to scale."
    page = f"{stamps} Pit level 2, gap 40, pump P-101A east. Weld notes: zone A, 40 m long, see the comments. Set at -5."
    more = "\n".join(("PIT 7 DEPTH 3.2 m", "PIT LEVEL \u2212 2", "GAP \u2265 40", "GAP >= 40", "PUMP P-101B", "PUMP WEST", "ZONE C", "GAP 40 mm", "WELD NOT PERMITTED"))
    assert L._also_seen(page, f"{page}\n{more}\nSheet 1 of 2") == f"{L.ALSO_SEEN}\n{more}" and L._page_words(page, more) == page
    for known in ("sheet 1 OF 2\nIssued for design", "set at \u22125", " . ", None, ""):
        assert L._also_seen(page, known) == ""
    assert L._also_seen("", "PIT 7") == "" and L.own_words(f"one\n{L.ALSO_SEEN}\nAttachments: N0ne\n===== page 2 =====\ntwo\n{L.ALSO_SEEN}\nx") == "one\n\n===== page 2 =====\ntwo\n"
    assert L._page_words("", "PIT 7") == f"{L.RECOGNISED}\nPIT 7" and L._page_words(None, None) == L.NO_TEXT


def test_a_long_list_of_pages_can_be_read_to_its_end(library):
    from app import library_reader as L

    with db.connect() as conn:
        conn.executemany("INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES ('spec', ?, 'an invented flange note', 23, 0)", [(n,) for n in range(501, 513)])
    reader = L.Reader({"spec"})
    first, second = reader.find_words("invented flange", limit=5), reader.find_words("invented flange", limit=10, skip=5)
    assert "12 page(s) have these words, the first 5 (go on with skip=5," in first and "page 505 |" in first and "page 506 |" not in first
    assert "page 505 |" not in second and "page 506 |" in second and "page 512 |" in second and "numbers 6 to 12:" in second and "go on" not in second
    assert "none after number 40" in reader.find_words("flange", skip=40)
    assert all("page 501 |" in reader.find_words("invented flange", limit=3, skip=n) for n in (-5, 0.5, "0", "x", None))
    with db.connect() as conn:  # long names: what does not fit comes with the next look, nothing is cut away
        conn.execute("UPDATE documents SET display_name = ? WHERE id = 'spec'", ("invented " * 900,))
    reader = L.Reader({"spec"})
    seen, skip = "", 0
    while (said_now := reader.find_words("invented flange", limit=100, skip=skip)) and "go on with skip=" in said_now:
        assert len(said_now) < L.ANSWER_CHARS
        seen, skip = seen + said_now, int(said_now.split("go on with skip=")[1].split(",")[0])
    assert skip and all(f"page {n} |" in seen + said_now for n in range(501, 513))


def test_the_querys_own_form_is_read_without_what_only_the_picture_reading_saw(library):
    from app import library_reader as L

    with db.connect() as conn:
        conn.execute("UPDATE pages SET text = ? WHERE document_id = 'spec' AND page_no = 1", ("COMPANY EVALUATION of the invented lid, still empty. " * 3,))
        conn.execute("DELETE FROM page_ocr WHERE document_id = 'spec'")
        conn.execute("INSERT INTO page_ocr(document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no) VALUES ('spec', 1, 'The purple lid.', 9, 'x', 'x', 300, 1, 1, '2026-01-01', 1)")
    assert "purple" in L.Reader({"spec"}).read_pages("spec", 1) and "purple" not in L.Reader({"spec"}, bare={"spec"}).read_pages("spec", 1)


def test_a_clause_number_of_a_list_is_no_value_found_on_no_page():
    text = "The standard, 12.2 and 12.3, page 16, asks for 12.4 mm. Clauses 4.1, 4.2 and 4.3 apply; sections 5.5 and 2.5 m of cover."
    assert D.clause_numbers(text) == {"12.2", "12.3", "4.1", "4.2", "4.3", "5.5"} or D.clause_numbers(text) == {"12.2", "12.3", "4.1", "4.2", "4.3"}


@pytest.mark.parametrize("text", ["Under Table 4.2, 12.5 kN is the highest load.", "As in clause 7.1, 0.85 is the joint factor.", "The joint factor is 0.85, page 16 of the calculation.",
                                  "The levels are 12.5 and 13.5, page 1.", "Clause 12.77 asks for it."])  # fmt: skip
def test_a_value_never_leaves_the_check_as_a_clause(text):
    assert D.clause_numbers(text) == set()


def test_a_sign_before_a_number_counts_in_a_table():
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE pages (document_id, page_no, tables_json)")
    conn.execute("INSERT INTO pages VALUES ('d', 1, ?)", (json.dumps([[["Minimum design temperature", "-29 degC"], ["Chloride content of water", "\u2264 50 ppm"]]]),))
    assert D.in_table(conn, "Minimum design temperature | -29 degC", "d", 1) and D.in_table(conn, "Chloride content of water \u2264 50 ppm", "d", 1)
    assert not D.in_table(conn, "Minimum design temperature 29 degC", "d", 1) and not D.in_table(conn, "Chloride content of water \u2265 50 ppm", "d", 1)
    assert not D.in_table(conn, "Chloride content of water 50 ppm", "d", 1)


@pytest.mark.parametrize("cell, quote", [("\u2264 -29 degC of metal", "\u2265 -29 degC of metal"), ("\u2264 DN 50 for the line", "\u2265 DN 50 for the line"), ("< -29 degC of metal", "-29 degC of metal"),
                                         ("+/- 5 mm of the wall", "- 5 mm of the wall"), (".5 mm of the wall", "5 mm of the wall"), ("5 > the level x", "5 < the level x"), ("a = b in all cases", "a \u2260 b in all cases"),
                                         ("\u2265 approx. 5 mm of wall", "\u2264 approx. 5 mm of wall"), ("\u2a7d 5 mm of the wall", "\u2a7e 5 mm of the wall"), ("10-20 mm of the wall", "10 20 mm of the wall")])  # fmt: skip
def test_no_sign_of_a_table_is_lost(cell, quote):
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE pages (document_id, page_no, tables_json)")
    conn.execute("INSERT INTO pages VALUES ('d', 1, ?)", (json.dumps([[["Invented value", cell]]]),))
    assert D.in_table(conn, f"Invented value | {cell}", "d", 1) and not D.in_table(conn, f"Invented value {quote}", "d", 1) and not D.in_table(conn, quote, "d", 1)


def test_only_a_search_in_the_papers_counts_as_not_found():
    assert D._not_found("No clause on this was found in the contract.") and D._not_found("The value is not stated in the specification.") and D._not_found("The standard is silent on it.")
    assert not D._not_found("No defect was found. The contract applies.") and not D._not_found("The pump is not included in CONTRACTOR's scope.")


def test_cells_are_joined_as_they_stand_and_an_inch_is_no_foot():
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE pages (document_id, page_no, tables_json)")
    conn.execute("INSERT INTO pages VALUES ('d', 1, ?)", (json.dumps([[["Invented flow", None, "20 m3/h"], ["Water\twith much salt", 'a size of 5"']]]),))
    assert D.in_table(conn, "Invented flow 20 m3/h", "d", 1) and D.in_table(conn, "Water with much salt", "d", 1)
    assert D.in_table(conn, 'a size of 5"', "d", 1) and not D.in_table(conn, "a size of 5'", "d", 1)


@pytest.mark.parametrize("text", ["No later edition was found.", "No other notice on this subject was found among the project letters held.", "We could not find a clause on this.", "The contract does not state this."])
def test_a_search_among_letters_and_editions_counts_too(text):
    assert D._not_found(text)
