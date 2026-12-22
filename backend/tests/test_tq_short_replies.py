"""A TQ / CFC reply is as short as COMPANY signs it, one answer for all the items it settles, and follows COMPANY's earlier replies
(owner, 22 Dec 2026: the first Claude replies ran to 1,400 words where COMPANY signed one sentence). Invented values."""

import contextlib

import pytest

from app import answer as A
from app import technical_query_agent as G
from app import technical_query_auto as Q
from app import technical_query_reply_format as F
from app import technical_query_rulings as RU


def said(text: str) -> str:
    return " ".join(text.split())


def test_the_reply_is_asked_for_short_and_one_answer_covers_its_items():
    lead = said(A._QUERY_REPLY_LEAD)
    assert "one to five sentences" in lead and "give it ONCE for all of them" in lead and "THE ROUTE COMES FIRST" in lead
    assert "one to five sentences" in F.INSTRUCTION and "one paragraph for all the items" in F.INSTRUCTION.lower()
    assert "The length never removes a needed cost or schedule position" in lead
    assert "at most one supporting sentence" in F.WRITING and "at most FOUR short lines" in F.WRITING


def test_a_paragraph_that_names_its_items_counts_as_their_answer():
    question = "Please provide:\n1. the invented isometrics\n2. the invented model\n3. the invented loads"
    reply = "**Company evaluation**\nItems 1 to 3 \u2013 through interface. COMPANY answers this once [S1]."
    assert Q.answered_items(reply) == {1, 2, 3}
    assert Q.unanswered_mark(reply, question) is None


def test_an_earlier_reply_guides_but_never_outranks_the_contract_and_lends_no_value():
    lead = said(A._QUERY_REPLY_LEAD)
    for words in ("read them first", "The contract and the standards decide", "Never carry a value, tag, clause number, acceptance or concession",
                  "whose signing is not proven, or a mail, is guidance only"):  # fmt: skip
        assert words in lead, words
    # the examples never lean to one route: a scored answer is never shown to the drafting model
    assert "every document among the sources that already gives what is asked for" in F.WRITING
    assert "interface" not in (lead + F.WRITING + G.SYSTEM).lower().replace("interface reply", "")


@pytest.mark.parametrize(("words", "numbers"), [
    ("Items 1 to 3, 5 and 6 \u2013 not accepted.", {1, 2, 3, 5, 6}), ("Items 1 to 3 and 5 to 6", {1, 2, 3, 5, 6}),
    ("Items 1 through 6", {1, 2, 3, 4, 5, 6}), ("Items 1\u20146", {1, 2, 3, 4, 5, 6}), ("Items 1, 2, and 4", {1, 2, 4}), ("Request 3", {3}),
    ("Item 1 \u2013 24 inch line: accepted.", {1}), ("Item 2 - 30 day period", {2}), ("Items 1 - 3", {1, 2, 3}), ("Items 1, 2025", {1}),
])
def test_grouped_items_are_all_counted(words, numbers):
    assert Q.answered_items(words) == numbers


@pytest.mark.parametrize("count", [3, 8, 12])
def test_earlier_replies_never_take_a_contract_passages_place(monkeypatch, count):
    from app import technical_query_revisions as V

    replies = [{"id": f"r{i}", "document_id": f"reply{i}", "rerank_score": 9 - i / 100} for i in range(count)]
    contract = [{"id": f"c{i}", "document_id": f"contract{i}", "rerank_score": 1.0} for i in range(8)]
    rows = [{**e, "evidence_state": "proposed", "supersession_state": "current", "item_no": None} for e in replies + contract]
    monkeypatch.setattr(Q, "_readable", lambda *a, **k: rows)
    monkeypatch.setattr(Q, "named_documents", lambda *a, **k: {})
    monkeypatch.setattr(Q, "_given", lambda *a, **k: (rows, []))
    monkeypatch.setattr(Q, "connect", lambda: contextlib.nullcontext(None))
    monkeypatch.setattr(V, "standings", lambda *a: {})
    monkeypatch.setattr(V, "ranked", lambda found, _s: found)
    monkeypatch.setattr(RU, "ruling_docs", lambda _c: {})
    monkeypatch.setattr(RU, "is_ruling_row", lambda e, _d: e["document_id"].startswith("reply"))
    monkeypatch.setattr(RU, "placed", lambda e, _d: e)
    item = {"proposed_question": "What is the invented burial depth?"}
    local, app = Q.draft_passages(item, None, set()), Q.app_passages(item, None, set())
    given = [[e["id"][0] for e in picked].count(kind) for picked in (local, app) for kind in "rc"]
    assert given == [3, 5, min(count, 8), 7]


def test_the_look_through_searches_the_route_and_more_earlier_replies():
    assert "how the project handles this kind of request" in " ".join(G.SYSTEM.casefold().split())
    assert RU.MAX_RELATED_REPLIES >= 8


def test_what_the_contractor_does_not_need_is_a_note_for_the_engineer_and_never_reaches_the_letter_or_the_form():
    import json

    from app import technical_query_letter as L
    from app import technical_query_return as R

    reply = F.assemble(json.dumps({"evaluation": ["The invented lid is accepted [S1]."], "resolution": ["Proceed."], "basis": ["Clause 4 [S1]"],
                                   "stances": [{"paragraph": 1, "stance": "confirmed", "sources": [1]}],
                                   "notes": ["Clause 9 of the invented book agrees (no source - to be checked)."]}))
    assert reply.endswith(F.NOTES_HEADING + "\n- Clause 9 of the invented book agrees (no source - to be checked).")
    draft = {"answer": reply, "model": "m", "citations_json": "[]"}
    letter = L.split(draft, [])
    assert "Clause 9" not in letter["text"] and "Notes for" not in letter["text"] and letter["text"].endswith("Clause 4")
    assert "Clause 9 of the invented book agrees" in letter["notes"][0][0]["t"]
    entry = next(e for e in letter["evidence"] if "Clause 9" in e["sentence"])
    assert entry["note"] and entry["flag"] and not entry["in_letter"] and entry["n"] == letter["notes"][0][0]["n"]
    assert letter["flagged"] == sum(e["flag"] for e in letter["evidence"] if not e["note"])
    assert "Clause 9" not in " ".join(p.text() for p in R.reply_paragraphs({}, draft))
    assert L.split({"answer": "**Company evaluation**\nNoted.", "model": "m"}, [])["notes"] == []


def test_the_notes_are_no_part_of_what_company_said_and_words_added_after_them_are_the_letters():
    from app import technical_query_letter as L

    letter = "**Company evaluation**\n1. The invented lid is accepted.\n\n**Basis**\n- Clause 4"
    for head in (F.NOTES_HEADING, "**Notes for the engineer**", "Notes for the engineer (not sent):", "## Notes for the engineer", "- **Notes for the engineer (not sent)**"):
        stored = f"{letter}\n\n{head}\n- The colour of the hatch was not found.\n\nThis has no cost impact."
        assert F.letter_part(stored) == f"{letter}\n\n\nThis has no cost impact."
        shown = L.split({"answer": stored, "model": "m"}, [])
        assert "hatch" not in shown["text"] and "Notes" not in shown["text"] and shown["text"].endswith("This has no cost impact.") and len(shown["notes"]) == 1
    assert F.letter_part(letter) == letter and F.letter_part(None) == ""
    question = "Please confirm:\n1. the grade of the invented lid\n2. the colour of the invented hatch"
    assert "question 2" in Q.unanswered_mark(f"{letter}\n\n{F.NOTES_HEADING}\n- The colour of the hatch was not found.", question)


def test_a_sentence_of_the_letter_that_opens_like_the_notes_heading_stays_in_the_letter():
    letter = "**Company evaluation**\nNotes for the engineer of record shall stand on the invented drawing."
    assert F.letter_part(f"{letter}\n\n{F.NOTES_HEADING}\n- A note.") == letter
