"""The clauses a reply decides by, whole, beside the letter (`technical_query_deciding`). Invented papers only; no model.

  P1 the page of a source stands there in full with its neighbours, the words the letter quotes marked, the clause shaded, nothing left out;
  P2 the clause that an order rests on comes before one that is only named under Basis;
  P3 a paper the person may not open is counted, never named, and the query's own attachment is no clause of COMPANY's;
  P4 a source whose words are not in the text is shown with its page, not dropped; a query without a reply has none;
  P5 the shaded clause is only a help: a list, a wrapped line or a table never takes a line away, and gives no false number."""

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
    assert len(found["clauses"]) == 2 and found["closed"] == 0
    first = found["clauses"][0]
    pieces = [p for page in first["pages"] for p in page["pieces"]]
    near = "".join(p["t"] for p in pieces if p["near"])
    assert near.startswith("7.2 Flush plan") and "The barrier fluid shall be as INV-STD-200 requires." in near and "7.3" not in near and "7.3" in "".join(p["t"] for p in pieces)
    assert [p["t"] for p in pieces if p["used"]] == ["The flush plan shall be Plan 53B for hazardous service"]
    assert any("CONTRACTOR shall supply Plan 53B" in s for s in first["sentences"]) and "[S1]" not in " ".join(first["sentences"])


EXCEPTION = "Exception: Plan 53B is not allowed below minus 20 C."
QUOTE = "The seal plan shall be Plan 53B"


def one(*pages, quote=QUOTE, page=1):
    """(the shaded text, all of the text) for invented pages."""
    lines = [(n + 1, line) for n, text in enumerate(pages) for line in text.splitlines() if line.strip()]
    span = K.clause_at(lines, K._find(lines, quote, page))
    pieces = [p for shown in K.printed(lines, [quote], span) for p in shown["pieces"]]
    return "".join(p["t"] for p in pieces if p["near"]).strip(), "".join(p["t"] for p in pieces)


FRAMES = "\n".join(f"{x} Frame {n}M" for n, x in enumerate(("1.1", "1.5", "2.2", "3.0", "4.0", "5.5", "7.5")))
WITNESS = "7.4 Guards W\n7.5 Baseplates H\n7.6 Paint H\n8.1 Shop test W\n8.2 Report H\n8.3 Packing R"


@pytest.mark.parametrize("between", ["This applies to:\n1. Centrifugal pumps\n2. Gear pumps", "at a pressure not less than\n1.5 times the chamber pressure", "subject to clause\n9.4 of this specification",
                                     "Table 3\n12.5 Carbon steel\n0.50\n51.99", "Items:\n7. Seals\n8. Couplings\n9. Bearings", "at not less than\n1.5 MPa", "Table 4\n7.25\nmm"])  # fmt: skip
def test_p5_a_list_a_wrapped_line_or_a_small_table_never_ends_the_shaded_clause(between):
    near, _all = one(f"7.1 General\nText.\n7.2 Seal plans\n{QUOTE}.\n{between}\n{EXCEPTION}\n7.3 Couplings\nMore.")
    assert near.startswith("7.2 Seal plans") and near.endswith(EXCEPTION)
    near, _all = one(f"7.1 General\nText.\n7.2 Seal plans\n{between}\n{QUOTE}.\n{EXCEPTION}\n8 Testing\n8.1 Shop test\nMore.")
    assert near.startswith("7.2 Seal plans") and EXCEPTION in near


@pytest.mark.parametrize("table", [FRAMES, WITNESS])
def test_p5_a_long_table_shades_no_row_as_a_clause_and_takes_no_line_away(table):
    condition = "Only for pumps below 400 kW."
    for text in (f"{condition}\n{table}\n{QUOTE}.\n{EXCEPTION}", f"{condition}\n{QUOTE}.\n{table}\n{EXCEPTION}"):
        page = f"7.1 General\nText.\n7.2 Drivers\n{text}\n7.3 Couplings\nMore.\n7.4 Guards\nMore.\n7.5 Plates\nMore."
        near, everything = one(page)
        assert (not near or near.startswith("7.2")) and everything.strip() == page


def test_p5_a_lost_heading_shades_nothing_and_the_text_stays():
    page = f"6.2 General\nText.\n6.3 Drivers\nText.\nSeal plans\n{QUOTE}.\n{EXCEPTION}\n6.5 Couplings\nMore."
    assert one(page) == ("", page + "\n")


@pytest.mark.parametrize("page", ["6.9.1 General\nText.\n6.9.2 Oil\nText.\n\u25cf 6.9.3 Housings\n{q}\n6.10.1 Materials\nText.", "6.1.1 Rings\nText.\n6.1.2 Springs\nText.\n\u25cf 6.2 Housings\n{q}\n6.2.1 Bolts\nText."])
def test_p5_a_heading_that_code_does_not_know_shades_nothing(page):
    assert one(page.format(q=QUOTE)) == ("", page.format(q=QUOTE) + "\n")


def test_p5_very_many_numbered_rows_give_no_guess_and_take_no_time():
    page = f"7.2 Drivers\n{QUOTE}.\n" + "\n".join(f"{n % 9 + 1}.{n % 2 + 1} Row" for n in range(900)) + f"\n{EXCEPTION}"
    assert one(page) == ("", page + "\n")


@pytest.mark.parametrize("heads", [("A.7.1 General", "A.7.2 Seal plans", "A.7.3 Couplings"), ("Sec. 2103.1 General", "Sec. 2103.2 Seal plans", "Sec. 2103.3 Couplings"), ("7.1\nGeneral", "7.2\nSeal plans", "7.3\nCouplings")])
def test_p5_other_ways_to_number_a_clause(heads):
    near, _all = one(f"{heads[0]}\nText.\n{heads[1]}\n{QUOTE}.\n{EXCEPTION}\n{heads[2]}\nMore.")
    assert near.startswith(heads[1]) and near.endswith(EXCEPTION)


def test_p5_the_page_that_the_letter_names_comes_before_the_same_words_on_a_neighbour():
    pages = f"3.1 Scope\n{QUOTE}.\n3.2 Papers\nText.", f"7.2 Seal plans\n{QUOTE}.\n{EXCEPTION}\n7.3 Couplings\nMore."
    assert (one(*pages, page=2)[0][:3], one(*pages, page=1)[0][:3]) == ("7.2", "3.1")
    assert one(f"7.1 General\nText.\n7.2 Seal plans\n{QUOTE}.", f"{EXCEPTION}\n7.3 Couplings\nMore.")[0].endswith(EXCEPTION)


def test_p1_marking_never_changes_the_text():
    text = "4.1 Gap\nThe gap is 50 mm, or 80 mm where a crane passes.\nThe GAP is 50 mm."
    pieces = K.printed([(1, line) for line in text.splitlines()], ["the gap is 50 mm", "short", "not in this text at all"], None)[0]["pieces"]
    assert "".join(p["t"] for p in pieces) == text + "\n" and [p["t"] for p in pieces if p["used"]] == ["The gap is 50 mm", "The GAP is 50 mm"]
    assert all(p["used"] for p in K.printed([(1, "Stra\u00dfe der Probe \ufb02ange")], ["strasse der probe flange"], None)[0]["pieces"] if p["t"].strip())


def test_p3_a_closed_paper_is_counted_never_named(library):
    found = laid(stored(library), library[1] - {"spec"})
    assert found["clauses"] == [] and found["closed"] == 2 and "INV-SPEC" not in json.dumps(found)


def test_p4_a_source_without_its_words_in_the_text_keeps_its_page(library):
    item = stored(library)
    with db.connect() as conn:
        conn.execute("UPDATE pages SET text = '' WHERE document_id = 'spec'")
    found = laid(item, library[1])["clauses"]
    assert len(found) == 2 and all(c["pages"] == [] and c["page"] == 1 and c["quotes"] for c in found)


def test_p1_a_neighbour_without_a_readable_word_is_said(library):
    item = stored(library)
    with db.connect() as conn:
        conn.execute("DELETE FROM pages WHERE document_id = 'spec' AND page_no = 2")
        conn.execute("INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES ('spec', 2, ' ', 1, 0)")
    for c in laid(item, library[1])["clauses"]:
        assert [p["page"] for p in c["pages"]][:2] == [1, 2] and c["pages"][0]["pieces"] and c["pages"][1]["pieces"] == []


def test_the_route_gives_them_for_the_newest_reply_and_only_from_papers_the_person_may_open(library):
    item = stored(library)

    def got(scope):
        app.dependency_overrides[access.current_scope] = lambda: scope
        try:
            return TestClient(app).get(f"/api/technical-queries/{item['id']}/letter-clauses")
        finally:
            app.dependency_overrides.pop(access.current_scope, None)

    full = got(AccessScope("u1", library[1], capabilities=REVIEWER))
    assert full.status_code == 200 and ["7.2 Flush plan" in "".join(p["t"] for p in c["pages"][0]["pieces"] if p["near"]) for c in full.json()["clauses"]] == [True, False] and "clause" not in full.json()["clauses"][0] and full.json()["draft_id"] == item["drafts"][-1]["id"]
    blind = got(AccessScope("u1", library[1] - {"spec"}))
    assert blind.status_code == 200 and "Flush plan" not in blind.text and "INV-SPEC-100" not in blind.text
    assert got(AccessScope("nobody", library[1])).status_code == 404
