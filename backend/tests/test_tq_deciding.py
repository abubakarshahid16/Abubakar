"""The clauses a reply decides by, whole, beside the letter (`technical_query_deciding`). Invented papers only; no model.

  P1 the clause around a source stands whole, the words the letter quotes marked, nothing changed or left out;
  P2 the clause that an order rests on comes before one that is only named under Basis;
  P3 a paper the person may not open is counted, never named, and the query's own attachment is no clause of COMPANY's;
  P4 a source whose words are not in the text is shown with its page, not dropped; a query without a reply has none."""

# ruff: noqa: F811 - `library` is the shared fixture
from __future__ import annotations

import json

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
