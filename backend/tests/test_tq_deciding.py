"""The clauses a reply decides by, whole, beside the letter (`technical_query_deciding`). Invented papers only; no model.

  P1 the clause around a source stands whole, the words the letter quotes marked, nothing changed or left out;
  P2 the clause that an order rests on comes before one that is only named under Basis;
  P3 a paper the person may not open is counted, never named, and the query's own attachment is no clause of COMPANY's;
  P4 a source whose words are not in the text is shown with its page, not dropped; a query without a reply has none;
  P5 a clause ends only at a heading that follows in the paper's own order, and what is not the whole clause says so;
  P6 a bid answer stands whole with its question."""

# ruff: noqa: F811 - `library` is the shared fixture
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import access, db, technical_query_auto
from app import technical_queries as tq
from app import technical_query_deciding as K
from app.access import AccessScope
from app.main import app
from tests.test_tq_direct import PLAN, TESTED, draft, letter, played
from tests.test_tq_g_feature_off import REVIEWER, storage  # noqa: F401
from tests.test_wp009_tq_agent import library  # noqa: F401


def stored(library, sources=(PLAN, TESTED), **kw):
    item, readable = library
    made = draft(item, readable, played(letter(list(sources), **kw)))
    technical_query_auto.reopen_for_new_draft(item["id"], "u1", False, True)
    return tq.add_draft(item["id"], made["result"]["answer"], [], made["unresolved"], "u1", "u1", False, True, citations=made["citations"], model=made["result"]["model"], question=technical_query_auto.working(item)[0])


def laid(item, readable):
    with db.connect() as conn:
        return K.clauses(conn, item["drafts"][-1]["letter"], readable)


def test_p1_p2_the_whole_clause_with_the_quoted_words_marked_and_the_order_first(library):
    found = laid(stored(library), library[1])
    assert [c["clause"] for c in found["clauses"]] == ["7.2", "7.3"] and found["closed"] == 0
    first = found["clauses"][0]
    whole = "".join(p["t"] for p in first["pieces"])
    assert whole.startswith("7.2 Flush plan") and "The barrier fluid shall be as INV-STD-200 requires." in whole and "7.3" not in whole
    assert [p["t"] for p in first["pieces"] if p["used"]] == ["The flush plan shall be Plan 53B for hazardous service"]
    assert any("CONTRACTOR shall supply Plan 53B" in s for s in first["sentences"]) and "[S1]" not in " ".join(first["sentences"])


EXCEPTION = "Exception: Plan 53B is not allowed below minus 20 C."
QUOTE = "The seal plan shall be Plan 53B"


def one(*pages, quote=QUOTE, page=None):
    return K.cut([(n + 1, text) for n, text in enumerate(pages)], quote, page or 1)


@pytest.mark.parametrize("between", ["This applies to:\n1. Centrifugal pumps\n2. Gear pumps", "at a pressure not less than\n1.5 times the chamber pressure", "subject to clause\n9.4 of this specification",
                                     "Table 3\n12.5 Carbon steel\n0.50\n51.99", "Items:\n7. Seals\n8. Couplings\n9. Bearings", "at not less than\n1.5 MPa", "Table 4\n7.25\nmm"])  # fmt: skip
def test_p5_a_list_a_wrapped_line_or_a_table_never_ends_a_clause(between):
    got = one(f"7.1 General\nText.\n7.2 Seal plans\n{QUOTE}.\n{between}\n{EXCEPTION}\n7.3 Couplings\nMore.")
    assert got["clause"] == "7.2" and got["text"].endswith(EXCEPTION) and got["whole"] and got["note"] == K.UNTIL.format(next="7.3 Couplings")
    behind = one(f"7.1 General\nText.\n7.2 Seal plans\n{between}\n{QUOTE}.\n{EXCEPTION}\n8 Testing\n8.1 Shop test\nMore.")
    assert behind["clause"] == "7.2" and behind["text"].startswith("7.2 Seal plans") and behind["text"].endswith(EXCEPTION)


@pytest.mark.parametrize("heads", [("A.7.1 General", "A.7.2 Seal plans", "A.7.3 Couplings"), ("Sec. 2103.1 General", "Sec. 2103.2 Seal plans", "Sec. 2104.1 Couplings"), ("7.1\nGeneral", "7.2\nSeal plans", "7.3\nCouplings")])
def test_p5_other_ways_to_number_a_clause(heads):
    got = one(f"{heads[0]}\nText.\n{heads[1]}\n{QUOTE}.\n{EXCEPTION}\n{heads[2]}\nMore.")
    assert got["clause"] and got["clause"] in heads[1] and got["text"].endswith(EXCEPTION) and got["whole"] and "Couplings" in got["note"]


def test_p5_what_is_no_whole_clause_says_so():
    loose = one("\n".join(["Line of text."] * 5 + [f"{QUOTE}."] + ["Line of text."] * 30 + [EXCEPTION]))
    assert (loose["clause"], loose["note"], loose["whole"]) == ("", K.AROUND, False) and EXCEPTION not in loose["text"]
    long = one(f"7.1 General\nText.\n7.2 Seal plans\n{QUOTE}.\n" + "A long line of invented words.\n" * 200 + "7.3 Couplings")
    assert (long["note"], long["whole"]) == (K.SHORTENED, False) and QUOTE in long["text"]
    last = one(f"7.1 General\nText.\n7.2 Seal plans\n{QUOTE}.\n{EXCEPTION}")
    assert (last["note"], last["whole"]) == (K.NO_END, False) and last["text"].endswith(EXCEPTION)


def test_p5_the_page_that_the_letter_names_comes_before_the_same_words_on_a_neighbour():
    before, after = f"3.1 Scope\n{QUOTE}.\n3.2 Papers\nText.", f"7.2 Seal plans\n{QUOTE}.\n{EXCEPTION}\n7.3 Couplings\nMore."
    assert (one(before, after, page=2)["clause"], one(before, after, page=2)["page"]) == ("7.2", 2) and one(before, after, page=1)["clause"] == "3.1"
    over = one(f"7.1 General\nText.\n7.2 Seal plans\n{QUOTE}.", f"{EXCEPTION}\n7.3 Couplings\nMore.")
    assert over["text"].endswith(EXCEPTION) and over["whole"] and over["page"] == 1


def test_p6_a_bid_answer_stands_whole_with_its_question(library, monkeypatch):
    entries = [{"document_id": "spec", "page_start": 1, "page_end": 1, "text": "14 May Plan 11 be used?\nNo. " + TESTED["quote"] + "\nOnly for the spare pump."}, {"document_id": "spec", "page_start": 1, "page_end": 1, "text": "15 Next question"}]
    monkeypatch.setattr(K.W, "bid_answers", lambda conn, docs: entries)
    got = next(c for c in laid(stored(library), library[1])["clauses"] if TESTED["quote"] in c["quotes"])
    assert "".join(p["t"] for p in got["pieces"]) == entries[0]["text"] and got["note"] == K.UNTIL.format(next="15 Next question") and got["clause"] == ""


def test_p1_marking_never_changes_the_text():
    text = "4.1 Gap\nThe gap is 50 mm, or 80 mm where a crane passes.\nThe GAP  is 50 mm."
    pieces = K.marked(text, ["the gap is 50 mm", "short", "not in this text at all"])
    assert "".join(p["t"] for p in pieces) == text and [p["t"] for p in pieces if p["used"]] == ["The gap is 50 mm", "The GAP  is 50 mm"]
    assert K.marked("Stra\u00dfe der Probe \ufb02ange", ["strasse der probe flange"]) == [{"t": "Stra\u00dfe der Probe \ufb02ange", "used": True}]


def test_p3_a_closed_paper_is_counted_never_named(library):
    found = laid(stored(library), library[1] - {"spec"})
    assert found["clauses"] == [] and found["closed"] == 2 and "INV-SPEC" not in json.dumps(found)


def test_p4_a_source_without_its_words_in_the_text_keeps_its_page(library):
    item = stored(library)
    with db.connect() as conn:
        conn.execute("UPDATE pages SET text = '' WHERE document_id = 'spec'")
    found = laid(item, library[1])["clauses"]
    assert len(found) == 2 and all(c["pieces"] == [] and c["page"] == 1 and c["quotes"] for c in found)


def test_the_route_gives_them_for_the_newest_reply_and_only_from_papers_the_person_may_open(library):
    item = stored(library)

    def got(scope):
        app.dependency_overrides[access.current_scope] = lambda: scope
        try:
            return TestClient(app).get(f"/api/technical-queries/{item['id']}/letter-clauses")
        finally:
            app.dependency_overrides.pop(access.current_scope, None)

    full = got(AccessScope("u1", library[1], capabilities=REVIEWER))
    assert full.status_code == 200 and [c["clause"] for c in full.json()["clauses"]] == ["7.2", "7.3"] and full.json()["draft_id"] == item["drafts"][-1]["id"]
    blind = got(AccessScope("u1", library[1] - {"spec"}))
    assert blind.status_code == 200 and "Flush plan" not in blind.text and "INV-SPEC-100" not in blind.text
    assert got(AccessScope("nobody", library[1])).status_code == 404
