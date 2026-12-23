"""A TQ / CFC reply in two layers (owner, 16 Dec 2026: replies must read like a senior company engineer's reply; an independent score
found 11 to 30 labels, "AI recommendation" openings, evidence notes, code lines and source numbers in every reply):

  A. the letter carries no process words; every sentence's evidence (class, sources, quotes, checks) is beside it, keyed by number; a
     sentence a check failed on is HIGHLIGHTED and marked, never dropped (rule 4); a heading or letter-head line that carries a labelled
     claim is still marked, only a pure heading is structure; an unsourced cost / schedule position stays IN the reply, highlighted;
  B. each clause the contractor cites is looked up in the held contract and the result is told to the AI and kept beside the reply;
  C. an earlier COMPANY reply returned as ANOTHER query's attachment is an earlier reply, never this query's own attachment;
  D. the contract's design-responsibility passages are found by search (no wording in code) and given to the AI.
Invented values only; no model, no network."""

from __future__ import annotations

import json
import sqlite3
import time
from zipfile import ZipFile

import pytest

from app import technical_query_letter as L

from .test_technical_queries import (
    temp_storage,  # noqa: F401 - the fixture is used by name
)

QUOTE = "clear height of not less than 3650 mm above finished floor"
ANSWER = (
    "1. COMPANY does not accept the reduced free height [S1]. Clause 7.2 of Schedule Q requires a clear height of 3,650 mm "
    f'[S1 "{QUOTE}"]. The drawing shows 3,200 mm (no source given for this - to be checked).\n'
    "Numbers compared: 3200 mm (free height on the drawing) against 3650 mm (required clear height); difference 400 mm. "
    "(difference does not match: code gets 450 mm - to be checked)\n"
    "AI recommendation, to be checked: The contractor shall revise the invented room layout.\n"
    "2. The contractor is responsible for verifying the data it designs from [S2].\n"
    "(Evidence for this part: unverified, needs confirmation. Its quotes were found in their sources; 2 statements in it have no "
    "source of their own - to be checked)\n\n"
    "**Subject:** invented pump room, design pressure 16 barg (no source given for this - to be checked)\n"
    "**Resolution**\n"
    "This is at no cost or schedule impact to COMPANY."
)
CITES = [{"label": "S1", "evidence_id": "e1", "document_id": "d1", "page": 4, "exact_quote": QUOTE},
         {"label": "S2", "evidence_id": "e2", "document_id": "d2", "page": 9, "exact_quote": "invented verify all data"}]
EVIDENCE = [{"id": "e1", "document_id": "d1", "exact_quote": QUOTE, "page_start": 4, "authority": "contract_requirement", "source_name": "Invented Schedule Q", "source_kind": "contract document"},
            {"id": "e2", "document_id": "d2", "exact_quote": "invented verify all data", "page_start": 9,
             "authority": "engineering_standard", "source_name": "INV-STD-1", "source_kind": "standard"}]


def _draft(answer: str = ANSWER, model: str = "claude (through MCP) invented-app-model") -> dict:
    return {"answer": answer, "model": model, "system": True, "citations_json": json.dumps(CITES), "unresolved_json": "[]",
            "assumptions_json": "[]", "id": "d1", "version": 1}  # fmt: skip


# ------------------------------------------------------------------ A. the letter and its evidence


def test_the_letter_carries_no_process_words_and_names_its_model():
    out = L.split(_draft(), EVIDENCE)
    text = out["text"]
    for word in ("[S1", "[S2", "to be checked", "AI recommendation", "Numbers compared", "Evidence for this part", "needs confirmation",
                 "checked by code"):  # fmt: skip
        assert word not in text, word
    assert out["header"] == "Draft by Claude (invented-app-model) — an engineer checks and signs before it is sent."
    # the AI's words stay, in order; a quote that is part of the sentence keeps its words in quotation marks only when it is grammar
    assert "Clause 7.2 of Schedule Q requires a clear height of 3,650 mm." in text
    assert "The contractor is responsible for verifying the data it designs from." in text  # "from" is the AI's word, never cut
    assert "The contractor shall revise the invented room layout." in text


def test_every_sentence_has_its_evidence_and_failed_ones_are_highlighted_never_dropped():
    out = L.split(_draft(), EVIDENCE)
    by_sentence = {e["sentence"]: e for e in out["evidence"]}
    assert by_sentence["Clause 7.2 of Schedule Q requires a clear height of 3,650 mm."]["class"] == "contract"
    assert by_sentence["Clause 7.2 of Schedule Q requires a clear height of 3,650 mm."]["sources"][0]["quote"] == QUOTE
    shown = by_sentence["The drawing shows 3,200 mm."]
    assert shown["class"] == "unverified" and shown["flag"] and "(no source given for this - to be checked)" in shown["checks"]
    rec = by_sentence["The contractor shall revise the invented room layout."]
    assert rec["class"] == "recommendation" and rec["flag"]
    # a bare citation is an interpretation of its source, never "verified" (rule 4: verified needs its quote)
    assert by_sentence["1. COMPANY does not accept the reduced free height."]["class"] == "interpretation"
    # the code line leaves the letter and stays in the evidence, failed and marked
    code = next(e for e in out["evidence"] if e["sentence"].startswith("Numbers compared"))
    assert code["flag"] and not code["in_letter"] and code["class"] == "unverified"
    # every flagged sentence that is in the letter is highlighted there, with its number
    flagged_pieces = {p["n"] for line in out["lines"] for p in line if p["flag"]}
    assert flagged_pieces == {e["n"] for e in out["evidence"] if e["flag"] and e["in_letter"]}
    assert out["flagged"] == sum(1 for e in out["evidence"] if e["flag"])


def test_a_letterhead_or_heading_line_that_carries_a_labelled_claim_is_still_marked_a_pure_heading_is_not():
    out = L.split(_draft(), EVIDENCE)
    head = next(e for e in out["evidence"] if "16 barg" in e["sentence"])
    assert head["flag"] and head["class"] == "unverified"
    assert "to be checked" not in out["text"] and "**Subject:** invented pump room, design pressure 16 barg" in out["text"]
    assert not any(e["sentence"].strip("*") == "Resolution" for e in out["evidence"])  # structure: no entry


def test_an_unsourced_cost_position_stays_in_the_letter_highlighted():
    out = L.split(_draft(), EVIDENCE)
    assert "This is at no cost or schedule impact to COMPANY." in out["text"]
    cost = next(e for e in out["evidence"] if "no cost or schedule impact" in e["sentence"])
    assert cost["flag"] and cost["why"] == L.COST_WHY


def test_a_part_evidence_note_classes_its_uncited_sentences_and_leaves_the_letter():
    answer = ("1. The invented pump is rated 16 barg [S1 \"" + QUOTE + "\"]. The seal is a double seal.\n"
              "(Evidence for this part: unverified, needs confirmation. Its quotes were found in their sources; 1 statements in it have "
              "no source of their own - to be checked)")  # fmt: skip
    out = L.split(_draft(answer), EVIDENCE)
    seal = next(e for e in out["evidence"] if e["sentence"] == "The seal is a double seal.")
    assert seal["class"] == "unverified" and seal["flag"] and any("Evidence for this part" in c for c in seal["checks"])
    assert "Evidence for this part" not in out["text"]


def test_no_letter_without_a_draft_and_no_header_for_an_engineers_reply():
    assert L.split(None) is None and L.split({"answer": "  "}) is None
    mine = L.split({"answer": "COMPANY accepts the invented change.", "model": None, "system": False, "citations_json": "[]"})
    assert mine["header"] is None and mine["text"] == "COMPANY accepts the invented change."
    local = L.split(_draft("A.", model="invented-small:9b"))
    assert local["header"].startswith("Draft by the AI on this computer (invented-small:9b)")


def test_the_new_patterns_read_once_on_50000_spaces():
    from app import technical_query_clean as C

    spaces = " " * 50_000
    started = time.perf_counter()
    for pattern in (L._LABEL, L._RECOMMENDATION, L._NUMBERS_LINE, L._MARKER_TOKEN, L._PART_COUNT, L._LIST_PREFIX, L._lead_in(), C._SIGN, C._SOURCE, C._WRITTEN_BY, C._FRONT):
        pattern.search(spaces + "x")
        pattern.search("(" + spaces + "x")
    L.split(_draft(spaces + "x" + spaces), EVIDENCE)
    assert time.perf_counter() - started < 2.0


def test_the_word_team_copy_has_the_clean_letter_and_the_evidence_table_the_approved_letter_has_no_team_note(tmp_path, temp_storage):  # noqa: F811
    from app import technical_query_docx

    query = {"id": "q1", "subject": "CFC-0042 Invented", "status": "awaiting_review", "drafts": [_draft()], "evidence": EVIDENCE}

    def text(path) -> str:
        with ZipFile(path) as z:
            return z.read("word/document.xml").decode()

    team = text(technical_query_docx.render(query, tmp_path / "team.docx"))
    assert "Evidence for each sentence (team note, not for the contractor)" in team
    assert "an engineer checks and signs before it is sent" in team and "Claude" not in team and 'w:highlight w:val="yellow"' in team
    approved = text(technical_query_docx.render({**query, "status": "approved"}, tmp_path / "letter.docx"))
    assert "Evidence for each sentence" not in approved and "w:highlight" not in approved and "Draft by Claude" not in approved
    letter_part = approved.split("2. Proposed answer", 1)[1].split("3. Sources", 1)[0]
    assert "[S1" not in letter_part and "to be checked" not in letter_part



# ------------------------------------------------------------------ cost position kept in the reply (checked_reply)


def test_checked_reply_keeps_an_unsourced_cost_position_in_the_reply_and_says_so_beside_it():
    from app import technical_query_auto as auto
    from app import technical_query_reply_checks as RC

    result = {"answer": "1. The invented class is 300 [S1]. COMPANY will issue a change order for the extra cost.", "cited": [1],
              "passages": []}  # fmt: skip
    checked, _cites, _advice, _fault = auto.checked_reply(result, [], "invented question")
    assert "COMPANY will issue a change order for the extra cost." in checked["answer"]
    assert checked["cost_words"] and any(m.startswith(RC.COST_KEPT_MARK) for m in auto.reply_marks(checked, None))


# ------------------------------------------------------------------ the reply prompt


def test_the_reply_prompt_asks_for_a_clean_letter_with_the_position_clauses_rulings_and_design_responsibility():
    from app.answer import _QUERY_REPLY_LEAD as P

    for words in ("Never write process words", "COST, SCHEDULE AND ENTITLEMENT", "IN the reply", "CLAUSES THE CONTRACTOR CITES",
                  "EARLIER REPLIES", "DESIGN RESPONSIBILITY", "Numbers compared:", "AI recommendation, to be checked:"):  # fmt: skip
        assert words in P, words
    assert "[[PROPOSED POSITION]]" not in P  # the position is written in the reply, never beside it


# ------------------------------------------------------------------ B. the clauses the contractor cites


def test_cited_clauses_are_read_with_their_part_and_a_standards_line_is_skipped():
    from app import technical_query_clause_exists as C

    got = C.cited_clauses(["The contractor refers to sub-clause 14.3.2 of Schedule Q.", "Per API 610 clause 6.1.4 the pump ...",
                           "See also clause 8.4."])  # fmt: skip
    assert [(p and p[0], c) for p, c in got] == [(("schedule", "Q"), "14.3.2"), (None, "8.4")]


def test_a_cited_clause_is_found_or_said_not_found_within_its_boundary(monkeypatch):
    from app import technical_query_cited as TC
    from app import technical_query_clause_exists as C
    from app import technical_query_contracts

    pages = [(3, "8.4 Invented design data\nThe Contractor shall verify all invented data.\n8.5 Next\nMore text here.")]
    monkeypatch.setattr(technical_query_contracts, "contract_ids", lambda allowed: ["c1"])
    monkeypatch.setattr(TC, "_part_pages", lambda conn, doc: pages)
    monkeypatch.setattr(TC, "which", lambda contracts, part: [] if part and part[0] == ("schedule", "Z") else contracts)
    item = {"subject": "Invented", "confirmed_question": "Clause 8.4 and clause 7.7 apply. Clause 9.9 of Schedule A applies. Clause 2.1 of Schedule Z applies."}
    monkeypatch.setattr("app.technical_query_named.query_texts", lambda it: [it["confirmed_question"]])
    results = C.check(None, item, {"c1"})
    states = {(r["clause"], r["state"]) for r in results}
    assert states == {("8.4", "found"), ("9.9", "not_found"), ("2.1", "part_not_held")}
    nf = next(r for r in results if r["clause"] == "9.9")
    assert nf["line"].startswith(C.MARK_START) and "was found in Schedule A" in nf["line"]
    # 7.7 names no part: it can be a clause of another paper, so that it is not in the contract is never said
    prompt = C.prompt_text(results)
    assert prompt.startswith("CODE CHECK OF THE CLAUSES") and "not an S source" in prompt and C.MARK_START not in prompt
    monkeypatch.setattr(technical_query_contracts, "contract_ids", lambda allowed: [])
    assert C.check(None, item, set())[0]["state"] == "no_contract"  # nothing readable: never checked, said


def test_a_standards_clause_on_the_next_line_is_never_looked_up_in_the_contract():
    from app import technical_query_clause_exists as C

    broken = "The slope is given in SAES-X-000\nsection 5.8.3 and it is lower.\n\nInvented words.\nClause 11.2.2 of Schedule A applies."
    assert [(clause, bool(part)) for part, clause in C.cited_clauses([broken])] == [("11.2.2", True)]
    assert [clause for _part, clause in C.cited_clauses(["Invented words.\nsection 5.8.3 is lower."])] == ["5.8.3"]


def test_a_clause_that_opens_with_a_sentence_is_found_and_a_table_value_is_not():
    from app import technical_query_cited as TC

    long = "All below grade invented piping shall be laid with a slope that lets the whole line drain to the invented pit of Table 4"
    page = f"10.1 {long}\nmore words\n10.2 {long}\nand its second line.\n10.3\n{long} once more\n\nSize | Value\n12.5 kPa is the invented limit of the pump seal in the shed"
    found = TC.find_clause([(26, page)], "10.2")
    assert found["page"] == 26 and found["text"] == f"10.2 {long}\nand its second line." and found["heading"].startswith("10.2 All below grade")
    assert TC.find_clause([(26, page)], "10.3")["text"].startswith("10.3\nAll below")
    assert TC.find_clause([(26, page)], "12.5") is None and TC.find_clause([(26, page)], "10.4") is None
    refers = "10.1 Invented piping shall be painted in line with clauses\n10.2 and 10.3 of the invented book unless told otherwise, as " + long
    assert TC.find_clause([(1, refers)], "10.2") is None
    refers = f"10.1 Invented piping shall be painted, see\n10.2 Invented Book {long} {long}\n10.2 {long}"
    assert TC.find_clause([(1, refers)], "10.2")["text"] == f"10.2 {long}"
    contents = "10.1 Invented slopes 25\n10.2 Invented pits 26\n10.3 Invented drains 27"
    assert TC.find_clause([(2, contents)], "10.2") is None
    assert len(TC.find_clause([(26, page)], "10.2", max_chars=130)["text"]) <= 130


# ------------------------------------------------------------------ C. an earlier reply returned as another query's attachment


def test_another_querys_returned_reply_form_is_an_earlier_reply_never_this_querys_own():
    from app import technical_query_rulings as R

    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE query_messages(id TEXT, query_id TEXT);"
        "CREATE TABLE query_attachments(id TEXT, message_id TEXT, document_id TEXT);"
        "INSERT INTO query_messages VALUES('m1','q-this'),('m2','q-earlier');"
        "INSERT INTO query_attachments VALUES('a1','m1','own-form'),('a2','m2','earlier-form'),('a3','m2','earlier-drawing');")
    rows = {"own-form": {}, "earlier-form": {}}
    import app.technical_query_rulings as mod

    original = mod.reply_rows
    mod.reply_rows = lambda c, within=None: rows
    try:
        assert R.earlier_reply_attachments(conn, "q-this") == frozenset({"earlier-form"})
        rows.clear()
        assert R.earlier_reply_attachments(conn, "q-this") == frozenset()
    finally:
        mod.reply_rows = original


# ------------------------------------------------------------------ D. design responsibility, by search


def test_design_responsibility_passages_are_found_by_search_above_the_floor_and_one_for_the_subject(monkeypatch):
    from app import search
    from app import technical_query_design_duty as D
    from app.technical_query_auto import RELEVANCE_FLOOR

    seen, asked = {}, []

    def hit(doc, page, text, score):
        return {"document_id": doc, "page_start": page, "page_end": page, "text": text, "rerank_score": score}

    def fake(words, **kw):
        seen["within"] = kw["allowed_document_ids"]
        if not words.startswith(D.QUERY):
            asked.append(words)
            return {"hits": [hit("c5", 6, "invented weak", D.SUBJECT_FLOOR - 0.1), *(hit("c5", n, f"invented check {n}", D.SUBJECT_FLOOR + 1) for n in (7, 8))]}
        return {"hits": [
            hit("c1", 2, "invented a", RELEVANCE_FLOOR + 1), hit("c1", 2, "invented same page", RELEVANCE_FLOOR + 1),
            hit("c2", 5, "invented low", RELEVANCE_FLOOR - 1), hit("c3", 1, "invented b", RELEVANCE_FLOOR + 0.5), hit("c4", 1, "invented c", RELEVANCE_FLOOR + 0.5)]}

    monkeypatch.setattr(search, "search", fake)
    held = ["c1", "c2", "c3", "c4"]
    got = D.find("invented question", "RE: XX-YY-ZZ-TQ-0007 - PR_Invented tank level", held)
    assert [h["text"] for h in got] == ["invented a", "invented b", "invented check 7"] and seen["within"] == frozenset(held)
    assert asked == [D.SUBJECT_QUESTION.format(subject="Invented tank level")]  # its topic alone: no number, not the query's text
    for bare in ("XX-YY-ZZ-TQ-0007", "TQ-0007 - Invented file words.pdf", ""):  # says nothing: the form's own title
        D.find("invented question", bare, held, "Invented seal plan")
        assert asked[-1] == D.SUBJECT_QUESTION.format(subject="Invented seal plan")
        before = len(asked)
        assert len(D.find("Confirm the invented seal.", bare, held)) == 2 and len(asked) == before  # never the asked text in its place
    D.find("invented question", "XX-YY-ZZ-TQ-0007 - Pump", held, "Invented seal plan")  # one word: the form says more
    assert "Invented seal plan" in asked[-1]
    D.find("invented question", "XX-YY-ZZ-TQ-0007 - PR_Invented tank level per 90-XX-YYY-0001", held)
    assert asked[-1] == D.SUBJECT_QUESTION.format(subject="Invented tank level per")  # a document's code never steers the search
    for raw, topic in (("XX-YY-ZZ-TQ-0007 - PR_Invented tank_URGENT", "Invented tank"), ("XX-YY-ZZ-CFC-0002 - Tank level", "Tank level")):
        D.find("invented question", raw, held)
        assert topic in asked[-1] and "0007" not in asked[-1]


@pytest.mark.parametrize("page, title", [
    ("INVENTED FORM\nSubject: Seal plan of the invented pump\nContract No. 90000\nQuestion", "Seal plan of the invented pump"),
    ("INVENTED FORM\nSubject: Seal plan of the\ninvented pump Contract No. 90000", "Seal plan of the invented pump"),
    ("Subject:\nSeal plan of the invented pump\n\nThe contractor asks.", "Seal plan of the invented pump"),
    ("| Subject: Seal plan change | Date: today |", "Seal plan change"),
    ("Subject: Seal plan change XX-YYY-ZZ-TQ-0001", "Seal plan change"),
    ("Subject: DOC-90-XX-YYY-0001_Seal plan change", "Seal plan change"),
    ("Subject: PRC_DOC-90-XX-YYY-0001 Seal plan change", "Seal plan change"),
    ("Subject: DSS_Seal material per ABCD-L-310", "DSS Seal material per ABCD-L-310"),  # a material, a standard and a tag stay
    ("Subject: Set point for Unit No. 12 overhead", "Set point for Unit No. 12 overhead"),
    ("Subject: TQ-0007 - Seal plan change", "Seal plan change"),
    ("Subject: Response to TQ-0007 Seal plan change", "Seal plan change"),
    ("Subject: Seal plan change - TQ-0007 Rev 1 issued for the review today", "Seal plan change"),
    ("Subject: GEN set exhaust", "GEN set exhaust"),
    ("Subject: 90-P-101 Seal plan change", "90-P-101 Seal plan change"),
    ("Subject: PRC_GEN_Seal_plan change - Clarification", "Seal plan change"),
    ("Subject: PRC_XX-YYY-ZZ-0001 Seal plan change", "Seal plan change"),
    ("Subject: Step-by-step START-UP-PLAN change", "Step-by-step START-UP-PLAN change"),
    ("Subject: Seal plan change\nQuestion\nPlease confirm it", "Seal plan change"),
    ("Subject: Seal plan change\nPlease confirm it", "Seal plan change"),
    ("Subject: Seal plan change\n1. Confirm it", "Seal plan change"),
    ("Subject:\nTo: Mr X\nPump", ""),
    ("| Subject | Seal plan change | Date |", "Seal plan change"),
    ("Subject: TQ-0007", ""),
    ("Subject: Seal plan scan.pdf", ""),
    ("The subject of this query is a pump", ""),
])  # fmt: skip
def test_the_topic_is_read_from_the_forms_own_title(page, title):
    from app.technical_query_questions import form_subject

    assert form_subject([{"filename": "f.pdf", "page": 1, "text": page}, {"filename": "f.pdf", "page": 2, "text": "Subject: Another second page"}]) == title


def test_the_form_that_carries_the_query_number_gives_the_title_and_the_question_and_the_search_use_it(monkeypatch):
    from app import technical_query_contracts
    from app import technical_query_design_duty as D
    from app import technical_query_questions as Q

    pages = [{"filename": "letter.pdf", "page": 1, "text": "Subject: Invented vendor letter"},
             {"filename": "form.pdf", "page": 1, "text": "TQ-0007\nSubject: Invented seal plan\n\nConfirm the invented seal is right."}]
    assert Q.topic("TQ-0007 - Some file words.pdf", pages) == "Invented seal plan"
    import json

    from app import technical_queries
    from app import technical_query_jobs as J

    asks = [{"question": "Confirm the invented seal is right.", "filename": "form.pdf", "page": 1}]
    now = technical_queries.propose_question("", asks, "Invented seal plan")
    row = ["", json.dumps(pages), now, json.dumps(asks), None, None, "TQ-0007 - Some file words.pdf"]
    conn = type("C", (), {"execute": lambda self, *_a: type("R", (), {"fetchone": lambda self: row})()})()
    assert "Invented seal plan" in now and J.question_would_change(conn, "q") is False  # composed as the preparation composes it
    assert Q.topic("Own title of the query", pages) == "Own title of the query" and Q.topic("TQ-0007.pdf", []) == "TQ-0007.pdf"
    given = []
    monkeypatch.setattr(technical_query_contracts, "contract_ids", lambda ids: ["c1"])
    monkeypatch.setattr(D, "find", lambda *a: given.append(a) or [])
    D.prepare({"id": "q", "status": "awaiting_review", "confirmed_question": "Confirm it.", "subject": "TQ-0007.pdf", "attachment_context": pages}, ["c1"])
    assert given and given[0][3] == "Invented seal plan"


def test_one_failed_duty_search_never_takes_the_other_away(monkeypatch):
    from app import search
    from app import technical_query_design_duty as D

    def fake(words, **kw):
        if words.startswith(D.QUERY):
            raise RuntimeError("invented")
        return {"hits": [{"document_id": "c5", "page_start": 7, "page_end": 7, "text": "invented check", "rerank_score": 5.0}]}

    monkeypatch.setattr(search, "search", fake)
    assert [h["text"] for h in D.find("q", "Invented tank level", ["c5"])] == ["invented check"]
    assert D.find("q", "s", []) == []
    rows = D.with_rows([{"id": "x"}], {"evidence": [{"id": "x"}, {"id": "k1"}, {"id": "other"}]}, ["k1"])
    assert [r["id"] for r in rows] == ["x", "k1"]
    assert D.mark([]) is None and D.mark(["k1"]).startswith(D.MARK_START)


def test_the_letter_lists_the_code_checks_for_its_evidence_panel():
    from app import technical_query_clause_exists as C
    from app import technical_query_design_duty as D
    from app import technical_query_rulings as R

    marks = [f"{C.MARK_START} x", f"{D.MARK_START} y", f"{R.ONE_START} on the same subject: TQ-90012. Check it still applies.",
             "Something else."]  # fmt: skip
    assert L.checks(marks) == marks[:3]


@pytest.mark.parametrize("label", ["(quote not confirmed in its source - to be checked)", "(not confirmed in the sources - to be checked)",
                                   "(source not given to the AI - to be checked)", "(clause not checked)"])  # fmt: skip
def test_each_check_label_leaves_the_letter_and_flags_its_sentence(label):
    out = L.split(_draft(f"The invented flange is class 300 {label}."), EVIDENCE)
    assert out["text"] == "The invented flange is class 300." and out["evidence"][0]["flag"]


# ------------------------------------------------------------------ the app's named fields, end to end into the two layers


APP_ANSWER = (
    "I have drafted the reply below.\n\n```json\n"
    + json.dumps({
        "evaluation": ["COMPANY does not accept the invented reduced free height. Clause 7.2 of Schedule Q requires a clear height of "
                       f'3,650 mm [S1 "{QUOTE}"], against 3,200 mm on the drawing.',
                       "Numbers compared: 3200 mm (free height on the drawing) against 3650 mm (required clear height); difference 450 mm."],
        "resolution": ["The contractor shall revise the invented room layout and resubmit the drawing."],
        "next_step": None,
        "basis": ["Clause 7.2 of Schedule Q [S1]."],
        "position": {"proposal": "The revision is at no cost or schedule impact to COMPANY.", "basis": "Clause 7.2 of Schedule Q [S1]."},
    })
    + "\n```\n\nLet me know if you want changes."
)


def test_an_app_style_answer_becomes_a_clean_letter_with_the_position_in_it():
    from app import technical_query_numbers as numbers
    from app import technical_query_reply_format as fmt

    stored, _counts = numbers.check(fmt.assemble(APP_ANSWER))  # as the route stores it: the difference labelled by code
    out = L.split(_draft(stored), EVIDENCE)
    text = out["text"]
    assert "I have drafted" not in text and "Let me know" not in text and "[S1" not in text and "Numbers compared" not in text
    assert "The revision is at no cost or schedule impact to COMPANY." in text  # the position is in the letter, not beside it
    assert text.index("**Resolution / instruction**") < text.index("no cost or schedule impact")
    code = next(e for e in out["evidence"] if e["class"] == "code")
    assert any("worked out by code" in c for c in code["checks"]) and not code["flag"]
    cost = next(e for e in out["evidence"] if "no cost or schedule impact" in e["sentence"])
    assert cost["flag"] and cost["why"] == L.COST_WHY  # no source of its own in its sentence: highlighted for the engineer


# ------------------------------------------------------------------ #2294 review B: numbers lines and the approved letter


# as #2294 leaves it: the line's own claim label stays, code appends only its arithmetic part
COMBINED = "(no source given for this - to be checked) (difference worked out by code)"


def test_a_numbers_line_whose_figures_have_no_source_is_flagged_in_the_evidence_and_still_holds_approval():
    from app import technical_query_auto as auto

    stored = f"The free height is short [S1].\nNumbers compared: 3200 mm (a) against 3650 mm (b); difference 450 mm. {COMBINED}"
    out = L.split(_draft(stored), EVIDENCE)
    line = next(e for e in out["evidence"] if e["sentence"].startswith("Numbers compared"))
    assert line["flag"] and line["class"] == "unverified" and not line["in_letter"]
    assert line["checks"] == ["(no source given for this - to be checked)", "(difference worked out by code)"]
    assert "worked out by code" not in out["text"] and "Numbers compared" not in out["text"]
    # only code's arithmetic label: it leaves the letter, the line is code's and not flagged
    ok = L.split(_draft("Numbers compared: 3200 mm (a) against 3650 mm (b); difference 450 mm. "
                        "(difference worked out by code)"), EVIDENCE)
    assert ok["evidence"][0]["class"] == "code" and not ok["evidence"][0]["flag"] and "worked out" not in ok["text"]
    assert not any("confirmed" in c for c in ok["evidence"][0]["checks"])  # code claims only its arithmetic
    assert auto.approval_reasons({"answer": stored, "model": "invented"})  # the stored label still holds approval


def test_the_kept_note_for_a_numbers_line_says_its_input_figures_are_to_be_checked():
    from app import technical_query_reply_checks as RC

    mark = RC.unconfirmed_mark([{"text": "Numbers compared: 3200 mm (a) against 3650 mm (b); difference 450 mm.",
                                 "why": "states a figure, code or abbreviation with no quoted source"}])  # fmt: skip
    assert RC.NUMBERS_WHY in mark and "states a figure" not in mark


def test_the_approved_letter_has_no_code_label_and_no_source_numbers(tmp_path, temp_storage):  # noqa: F811
    from app import technical_query_docx

    stored = (f'The clear height shall be 3,650 mm [S1 "{QUOTE}"].\nNumbers compared: 3200 mm (a) against 3650 mm (b); difference 450 mm. '
              "(difference checked by code)")  # fmt: skip
    query = {"id": "q1", "subject": "CFC-0042 Invented", "status": "approved", "drafts": [_draft(stored)], "evidence": EVIDENCE}
    with ZipFile(technical_query_docx.render(query, tmp_path / "a.docx")) as z:
        word = z.read("word/document.xml").decode()
    assert "checked by code" not in word and "[S1" not in word and "Numbers compared" not in word
    assert "The clear height shall be 3,650 mm." in word


# ------------------------------------------------------------------ #2301 review A and B

def _words(text: str) -> list[str]:
    import re

    return re.findall(r"[A-Za-z]{3,}", text)


#: Planted shapes: a marker and a sentence on one line, a marker at the end, two markers, a nested heading, a numbers line, a part note.
SHAPES = [
    "[[END PROPOSED POSITION]] The contractor shall bear the cost (no source given for this - to be checked).",
    "**Resolution / instruction**\nThe invented room height stays as built. [[END PROPOSED POSITION]]",
    "[[PROPOSED POSITION]] The contractor resubmits the invented layout. [[END PROPOSED POSITION]] The engineer reviews it.",
    "**Company evaluation**\n**Basis**\n- 1. The invented duct runs above the ceiling.\n  - The invented fan sits on the roof.",
    "[[PROPOSED POSITION]]\nThe invented damper is fire rated.\n[[END PROPOSED POSITION]]",
    "Numbers compared: required 3650 mm, offered 3500 mm (difference worked out by code)\nThe invented room is low.",
    ("The invented pump is rated 16 barg [S1 \"" + QUOTE + "\"]. The seal is a double seal.\n"
     "(Evidence for this part: unverified, needs confirmation. Its quotes were found in their sources; 1 statements in it have "
     "no source of their own - to be checked)"),
]


@pytest.mark.parametrize("answer", SHAPES)
def test_no_sentence_of_the_stored_answer_is_ever_lost_from_the_letter_or_its_panel(answer):
    import re

    out = L.split(_draft(answer), EVIDENCE)
    shown = out["text"] + " " + " ".join(e["sentence"] for e in out["evidence"] if not e["in_letter"])
    for line in answer.split("\n"):
        if line.strip().startswith("(Evidence for this part"):
            continue
        body = L._LABEL.sub(" ", re.sub(r"\[\[[A-Z ]+\]\]", " ", line))
        body = re.sub(r"\[S\d+[^\]]*\]", " ", body)
        for word in _words(body):
            assert word in shown, (word, line, out["text"])
    assert "[[" not in out["text"]


def test_a_sentence_after_a_marker_on_its_line_is_kept_and_classed():
    out = L.split(_draft(SHAPES[0]), EVIDENCE)
    assert "The contractor shall bear the cost" in out["text"]
    entry = next(e for e in out["evidence"] if "bear the cost" in e["sentence"])
    assert entry["flag"] and entry["in_letter"]


def test_the_letter_superscripts_never_skip_a_number():
    answer = ("Numbers compared: required 3650 mm, offered 3500 mm (difference worked out by code)\n"
              "The invented room is low. The invented door is wide.")
    out = L.split(_draft(answer), EVIDENCE)
    shown = [p["n"] for pieces in out["lines"] for p in pieces if p["n"]]
    assert shown == list(range(1, len(shown) + 1))
    numbers = next(e for e in out["evidence"] if not e["in_letter"])
    assert numbers["n"] == len(shown) + 1 and numbers["after"] is None


def test_a_part_note_marks_only_its_unsourced_sentences_when_its_count_matches_else_every_unsourced_one_never_a_cited_one():
    matched = L.split(_draft(SHAPES[-1]), EVIDENCE)
    cited = next(e for e in matched["evidence"] if "16 barg" in e["sentence"])
    assert not cited["flag"]
    two = SHAPES[-1].replace("1 statements", "2 statements")
    whole = L.split(_draft(two), EVIDENCE)
    # changed (scorer, 16 Dec 2026: correct, sourced sentences were held): a note that cannot be matched marks every sentence of the
    # part with no source of its own, never a cited one (the note is written only for a part whose every quote was found)
    cited = next(e for e in whole["evidence"] if "16 barg" in e["sentence"])
    assert not cited["flag"]
    seal = next(e for e in whole["evidence"] if "double seal" in e["sentence"])
    assert seal["flag"] and seal["why"] == L.PART_WHY


def test_an_unsourced_cost_position_and_an_unchecked_clause_each_hold_approval_on_their_own():
    from app import technical_query_auto as A

    cost = _draft("The invented pump is accepted. This is at no cost or schedule impact to COMPANY.")
    assert A.COST_REASON in A.approval_reasons(cost)
    clause = _draft("The invented pump meets clause 7.2 (clause not checked).")
    assert A.CLAUSE_REASON in A.approval_reasons(clause)


def test_a_not_in_the_contract_sentence_without_its_boundary_is_labelled_with_it_is_left_alone():
    from app import technical_query_clause_exists as C

    bare, n = C.label_unbounded("Sub-clause 14.3.2 cited by the contractor does not exist. The invented pump is accepted.")
    assert n == 1 and C.BOUNDARY_LABEL in bare and "The invented pump is accepted." in bare
    bounded, n = C.label_unbounded("Sub-clause 14.3.2 cited by the contractor is not found in the contract documents held (Schedule B).")
    assert n == 0 and C.BOUNDARY_LABEL not in bounded
    other, n = C.label_unbounded("The invented layout is not in accordance with clause 4.1.")
    assert n == 0
    out = L.split(_draft(bare), EVIDENCE)
    assert C.BOUNDARY_LABEL not in out["text"] and next(e for e in out["evidence"] if "14.3.2" in e["sentence"])["flag"]
    assert "keeping the boundary" in C.prompt_text([{"line": C.MARK_START + " invented"}])


def test_the_boundary_pattern_reads_once_on_50000_spaces():
    from app import technical_query_clause_exists as C

    text = " " * 50000 + "x"
    began = time.monotonic()
    C._ABSENT.search(text)
    C._BOUNDARY.search(text)
    C.label_unbounded("clause 1 " + text + " does not exist")
    assert time.monotonic() - began < 1.0
