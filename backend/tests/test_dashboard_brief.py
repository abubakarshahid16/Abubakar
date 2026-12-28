"""The Dashboard's brief (owner, 24 Dec 2026): each figure is the number of rows its own page lists, only what the caller may open is counted,
a part that is switched off is null and never 0, and nothing is written. Invented numbers, names and dates only."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import access, dashboard_brief, db
from app import document_register_list as L
from app import technical_query_inbox as I
from app.config import settings
from app.main import app
from tests.test_tq_inbox import (  # noqa: F401 - `store` is the fixture
    _form,
    _mail,
    _set,
    store,
)

TODAY = date(2026, 3, 10)


@pytest.fixture(autouse=True)
def fixed_day(monkeypatch, store):  # noqa: F811
    monkeypatch.setattr(I, "today", lambda: TODAY)
    monkeypatch.setattr(I, "_read_later", lambda ids: None)
    monkeypatch.setattr(settings, "document_register_enabled", True)


def _query(
    n: int, due: str | None, status: str | None = None, at="2026-03-01T08:00:00Z"
) -> str:
    number = f"CFC-0090{n}"
    q = _mail(
        f"m{n}",
        at,
        number=number,
        files={
            f"a{n}.pdf": _form(
                f"Response required by: {due}" if due else "No date", number
            )
        },
    )
    if status:
        _set(q, status=status)
    with db.connect() as conn:
        I.read_waiting(
            [
                r[0]
                for r in conn.execute(
                    "SELECT document_id FROM query_attachments WHERE document_id IS NOT NULL"
                )
            ]
        )
    return q


def _draft(query: str, at: str) -> None:
    with db.connect() as c:
        c.execute(
            "INSERT INTO query_drafts (id,query_id,version,answer,created_at) VALUES (?,?,1,'Invented reply.',?)",
            (f"d-{query}", query, at),
        )


def _paper(
    doc: str,
    *,
    status="ready",
    at="2026-03-09T09:00:00Z",
    role=None,
    number=None,
    revision=None,
) -> None:
    with db.connect() as c:
        c.execute(
            "INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,?,?,?)",
            (doc, f"{doc}.pdf", f"sha-{doc}", f"/x/{doc}", status, at),
        )
        c.execute(
            "INSERT INTO document_classification (document_id, document_role, document_number, revision, suggested_by) VALUES (?,?,?,?,'none')",
            (doc, role, number, revision),
        )


def _brief() -> dict:
    r = TestClient(app).get("/api/dashboard/brief")
    assert r.status_code == 200, r.text
    return r.json()


def test_late_waiting_and_due_are_the_query_pages_own_rows():
    late = _query(1, "05 Mar 2026")
    today = _query(2, "10 Mar 2026", "awaiting_review")
    soon = _query(3, "12 Mar 2026")
    undated = _query(4, None, "awaiting_review")
    for q in (today, undated):
        _draft(q, "2026-03-02T08:00:00Z")
    _query(5, "30 Apr 2026")
    done = _query(6, "02 Mar 2026", "resolved")
    q = _brief()["queries"]
    assert (q["open"], q["dated"], q["undated"], q["due_later"]) == (5, 4, 1, 1)
    assert [(r["id"], r["days_left"]) for r in q["late"]["rows"]] == [(late, -5)] and q[
        "late"
    ]["count"] == 1
    assert (
        q["waiting"]["count"] == 2 and q["waiting"]["rows"][0]["id"] == today
    )  # the one due first is read first
    assert {
        d["day"]: [r["id"] for r in d["queries"]] for d in q["due"] if d["queries"]
    } == {"2026-03-10": [today], "2026-03-12": [soon]}
    assert len(q["due"]) == dashboard_brief.DAYS and done not in str(
        q
    )  # a closed query is never late
    page = TestClient(app).get("/api/technical-queries").json()
    rows = (
        page
        if isinstance(page, list)
        else next(v for v in page.values() if isinstance(v, list))
    )
    assert (
        sum(
            1
            for r in rows
            if (r["inbox"]["days_left"] or 0) < 0 and r["inbox"]["status"] not in I.DONE
        )
        == q["late"]["count"]
    )


def test_the_weeks_count_a_question_once_and_only_an_approval_given_here():
    here, _outside = _query(1, "30 Apr 2026"), _query(2, None, "resolved")
    old = _query(3, None, at="2025-01-05T08:00:00Z")
    with db.connect() as c:
        for n, (q, decision, at) in enumerate(
            (
                (here, "request_changes", "2026-03-03T08:00:00Z"),
                (here, "approve", "2026-03-07T22:30:00Z"),  # Sunday the 8th in Saudi Arabia
                (here, "approve", "2026-03-10T08:00:00Z"),
            )
        ):
            c.execute(
                "INSERT INTO query_decisions (id,query_id,decision,created_at) VALUES (?,?,?,?)",
                (f"w{n}", q, decision, at),
            )
    loaded = _query(4, None, at="2026-03-10T07:00:00Z")
    with db.connect() as c:  # opened from a paper of the library: no mail brought it
        c.execute("UPDATE query_messages SET provider='library' WHERE query_id=?", (loaded,))
    answer = _brief()
    assert loaded not in str([x for x in answer["changes"] if x["what"] == "query_received"])
    weeks = answer["queries"]["weeks"]
    assert len(weeks) == dashboard_brief.WEEKS and old
    assert [(w["from"], w["received"], w["approved"]) for w in weeks[-2:]] == [
        ("2026-03-01", 2, 0),
        ("2026-03-08", 0, 1),
    ]
    assert sum(w["received"] for w in weeks) == 2  # the old one is before the first week


def test_queries_switched_off_are_null_never_zero(monkeypatch):
    monkeypatch.setattr(settings, "technical_queries_enabled", False)
    assert _brief()["queries"] is None


def test_the_papers_part_counts_the_registers_own_rows():
    _paper("p1", role="CONTRACT_DOCUMENT", number="AB-1", revision="1")
    _paper("p2", number="AB-1", revision="2", at="2026-03-10T09:00:00Z")
    _paper(
        "p3", status="failed", at="2026-03-09T22:30:00Z"
    )  # 01:30 on the 10th in Saudi Arabia
    _paper("p4", status="extracting", at="2026-01-01T00:00:00Z")
    d = _brief()["documents"]
    assert (d["total"], d["ready"], d["reading"], d["not_searchable"]) == (4, 2, 1, 1)
    assert sum(k["total"] for k in d["kinds"]) == d["total"] and all(
        k["total"] == k["ready"] + k["reading"] + k["not_searchable"]
        for k in d["kinds"]
    )
    assert {a["day"]: a["count"] for a in d["added"] if a["count"]} == {
        "2026-03-09": 1,
        "2026-03-10": 2,
    }
    assert [(u["document_id"], u["why"]) for u in d["unsearchable"]] == [("p3", "The app could not read it: its reading ended in an error")]  # named, with its reason
    listing = TestClient(app).get("/api/register").json()
    assert d["needs"] == listing["needs"] and d["total"] == listing["total"]
    assert {n: sum(1 for r in listing["rows"] if n in r["needs"]) for n in L.NEEDS} == {
        n["id"]: n["count"] for n in d["needs"]
    }
    for need in d["needs"]:  # a figure is the length of the list it opens
        assert (
            TestClient(app).get(f"/api/register?needs={need['id']}").json()["total"]
            == need["count"]
        )
    assert [(s["number"], s["files"]) for s in d["same_number"]] == [("AB-1", 2)]
    with (
        db.connect() as c
    ):  # a person links the two revisions: named on the row, no longer a thing to look at
        c.execute(
            "UPDATE document_classification SET superseded_by='p2' WHERE document_id='p1'"
        )
    assert _brief()["documents"]["same_number"] == []


def test_changes_are_today_and_yesterday_only_newest_first():
    _paper("p1", at="2026-03-10T09:00:00Z")
    _paper("p2", at="2026-03-07T09:00:00Z")
    old, new = (
        _query(1, None, at="2026-03-01T08:00:00Z"),
        _query(2, None, at="2026-03-09T08:00:00Z"),
    )
    _draft(old, "2026-03-10T10:00:00Z")
    _draft(new, "2026-03-05T10:00:00Z")
    with db.connect() as c:
        c.execute(
            "INSERT INTO document_field_history (document_id,field,old_value,new_value,source,changed_by,changed_at) VALUES ('p1','revision',NULL,'3','person','u1','2026-03-09T12:00:00Z')"
        )
    got = [(c["what"], c["count"], c["query_id"]) for c in _brief()["changes"]]
    assert got == [
        ("reply_written", None, old),
        ("papers_added", 1, None),
        ("values_corrected", 1, None),
        ("query_received", None, new),
    ]


def test_a_reader_gets_only_what_they_may_open():
    _paper("p1", number="AB-1")
    _paper("p2", number="AB-1")
    _query(1, "05 Mar 2026")
    scope = access.AccessScope(user_id="u2", allowed_document_ids=frozenset({"p1"}))
    said = dashboard_brief.brief(scope)
    assert (
        said["documents"]["total"] == 1 and said["documents"]["same_number"] == []
    )  # the other file is not hinted at
    assert (
        said["queries"]["open"] == 0
        and "p2" not in str(said)
        and said["changes"][0]["count"] == 1
    )


def test_it_reads_and_never_writes():
    _paper("p1")
    _brief()  # the pages it reads make their own empty tables the first time they are asked
    before = "\n".join(db.connect().iterdump())
    _brief()
    assert "\n".join(db.connect().iterdump()) == before


def test_an_unknown_parameter_is_refused():
    assert TestClient(app).get("/api/dashboard/brief?days=3").status_code == 422
    assert L.needs_counts([])[0]["count"] == 0


def test_a_value_with_no_evidence_is_said_to_be_not_recorded_never_that_the_paper_was_not_read():
    # true both before the register reader came and for a contract or a standard, for which it stores nothing
    from app import document_register_list as L

    assert L.NOT_YET == "not recorded"


def test_an_approval_of_a_reply_written_again_since_does_not_read_as_done():
    """On real papers the report said "approved" of nine replies that had been rewritten hours later and waited again."""
    from app import management_words

    again, stands = _query(7, "2026-03-20"), _query(8, "2026-03-20")
    with db.connect() as conn:
        for q, first, approved, second in (
            (again, "2026-03-15T01:00:00Z", "2026-03-15T02:00:00+00:00", "2026-03-15T06:00:00Z"),
            (stands, "2026-03-15T01:00:00Z", "2026-03-15T02:00:00+00:00", None),
        ):
            for version, at in enumerate((first, second), 1):
                if at:
                    conn.execute(
                        "INSERT INTO query_drafts (id,query_id,version,answer,created_at) VALUES (?,?,?,'Invented reply.',?)",
                        (f"{q}-{version}", q, version, at),
                    )
            conn.execute("INSERT INTO query_decisions (id,query_id,decision,created_at) VALUES (?,?,'approve',?)", (f"{q}-d", q, approved))
    got = {q: [c for c in _brief()["changes"] if c["query_id"] == q and c["what"] != "query_received"] for q in (again, stands)}
    assert [c["what"] for c in got[again]] == ["approval_overtaken"]
    assert sorted(c["what"] for c in got[stands]) == ["reply_approved", "reply_written"]
    assert management_words.change_words(got[again][0]).endswith("approved, then written again. The new one is not approved yet.")


def test_approved_replies_wait_for_the_sending_and_are_never_counted_as_waiting_for_approval():
    from app import technical_query_inbox as I

    far, near = _query(31, None, "approved"), _query(32, "10 Mar 2026", "approved")
    waiting = _query(33, None, "awaiting_review")
    _draft(waiting, "2026-03-02T08:00:00Z")
    q = _brief()["queries"]
    assert q["approved"]["count"] == 2
    assert [r["id"] for r in q["approved"]["rows"]] == [near, far]
    assert {r["status"] for r in q["approved"]["rows"]} == {I.APPROVED}
    assert [r["id"] for r in q["waiting"]["rows"]] == [waiting]


def test_the_number_of_papers_says_which_files_it_leaves_out(monkeypatch):
    """2,017 papers on one screen and 2,144 files on another (the owner, 25 Dec 2026): the difference is counted in words, never named."""
    from app import access

    for doc in ("p1", "came1", "came2", "kept"):
        _paper(doc)
    monkeypatch.setattr(access, "_unfiled_attachments", lambda: frozenset({"came1", "came2"}))
    monkeypatch.setattr(access, "_held_out", lambda: frozenset({"kept"}))
    d = _brief()["documents"]
    assert d["total"] == 1
    assert d["boundary"].endswith("Not in this number: 2 files that came with questions and are not filed in the library, and 1 paper kept out of search on purpose.")
    with db.connect() as c:
        reader = access.AccessScope(user_id="u", allowed_document_ids=frozenset({"p1"}), query_attachment_ids=frozenset({"came1"}))
        assert c and L.left_out_words(reader) == "Not in this number: 1 file that came with a question and is not filed in the library."


def test_the_warm_up_reads_the_brief_and_starts_no_reading_of_a_new_form(monkeypatch):
    from app import warmup

    _mail(
        "m1",
        "2026-03-01T08:00:00Z",
        number="CFC-00901",
        files={"a1.pdf": _form("No date", "CFC-00901")},
    )
    asked = []
    monkeypatch.setattr(I, "_read_later", asked.append)
    warmup._dashboard()
    assert asked == []
    dashboard_brief.brief(access.unrestricted_scope())
    assert len(asked) == 1  # a reader's own opening still does
