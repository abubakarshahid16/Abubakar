"""What a paper covers, and what it refers to (`paper_covers`). Every paper, number and sentence here is made up."""

import pytest

from app import db
from app import paper_covers as P
from app.config import settings
from app.db import connect


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "covers.sqlite")
    monkeypatch.setattr(P, "_SET_ASIDE", {})
    db.reset_connection()
    db.init_db()
    yield connect()
    db.reset_connection()


def _paper(doc_id, filename, pages, status="ready", chunks=()):
    with connect() as c:
        c.execute(
            "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at, indexed_at) VALUES (?, ?, ?, 1, ?, ?, ?, ?)",
            (doc_id, filename, doc_id * 8, f"/none/{doc_id}", status, "2026-12-24", "2026-12-24"),
        )
        for n, text in enumerate(pages, 1):
            c.execute("INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, ?, ?, ?, 0)", (doc_id, n, text, len(text)))
        for n, (section, page, text) in enumerate(chunks):
            c.execute(
                "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, section, text, token_count, content_hash)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
                (f"{doc_id}-{n}", doc_id, filename, n, page, page, section, text, f"{doc_id}-{n}"),
            )


SCOPE = "1 Scope\nThis standard covers the minimum requirements for painting steel tanks at the made-up site."


def test_the_scope_is_the_papers_own_words_with_their_page():
    pages = [(1, "Cover page"), (2, "Contents\n1 Scope ........ 3\n2 Terms ....... 4\n3 Paint ...... 5\n4 Tests ...... 6"), (3, SCOPE)]
    words, page, guessed = P.scope_of(pages)
    assert words == "This standard covers the minimum requirements for painting steel tanks at the made-up site."
    assert (page, guessed) == (3, False)


def test_an_introduction_is_only_a_guess_and_a_real_scope_wins_over_it():
    intro = (2, "1 Introduction\nThis report presents the made-up field and the study that was carried out for it.")
    assert P.scope_of([intro])[1:] == (2, True)
    assert P.scope_of([intro, (4, SCOPE)])[1:] == (4, False)


def test_nothing_is_made_up_when_no_scope_is_printed():
    assert P.scope_of([(1, "Pump data\nFlow 99 m3/h\nScope\nBy vendor")]) is None


def test_links_go_both_ways_with_the_page_and_stay_inside_what_the_reader_may_open(conn):
    _paper("a", "999999X-9999-JSS-9999-0001_0.pdf", ["Cover", "Paint shall follow 999999X-9999-JSS-9999-0002.", "See 999999X-9999-JSS-9999-0002."])
    _paper("b", "999999X-9999-JSS-9999-0002_0.pdf", [SCOPE])
    for doc in ("a", "b"):
        assert P.read(conn, doc)
    got = P.about(["a", "b"], allowed={"a", "b"})
    (to,), (by,) = got["a"]["refers_to"], got["b"]["referred_by"]
    assert (to["document_id"], to["page"], to["pages"]) == ("b", 2, 2)
    assert (by["document_id"], by["page"]) == ("a", 2)
    alone = P.about(["a", "b"], allowed={"a"})
    assert set(alone) == {"a"} and alone["a"]["refers_to"] == []
    assert P.about(["b"], allowed={"b"})["b"]["referred_by"] == []


def test_another_copy_of_the_paper_is_no_link_and_a_shortened_list_says_how_many(conn):
    _paper("a", "999999X-9999-JSS-9999-0001_0.pdf", ["999999X-9999-JSS-9999-0001 names 999999X-9999-JSS-9999-0002 and 999999X-9999-JSS-9999-0003."])
    _paper("a2", "999999X-9999-JSS-9999-0001_1.pdf", ["999999X-9999-JSS-9999-0001"])
    _paper("b", "999999X-9999-JSS-9999-0002_0.pdf", [SCOPE])
    _paper("c", "999999X-9999-JSS-9999-0003_0.pdf", [SCOPE])
    for doc in ("a", "a2", "b", "c"):
        P.read(conn, doc)
    got = P.about(["a", "a2"], allowed={"a", "a2", "b", "c"}, links=1)
    assert (len(got["a"]["refers_to"]), got["a"]["refers_to_count"]) == (1, 2)
    assert got["a2"]["refers_to_count"] == got["a2"]["referred_by_count"] == got["a"]["referred_by_count"] == 0


def test_a_paper_without_a_scope_or_not_read_yet_is_still_given(conn):
    _paper("a", "Notes.pdf", ["Only a table"])
    _paper("b", "Later.pdf", [SCOPE])
    P.read(conn, "a")
    got = P.about(["a", "b"], allowed={"a", "b"})
    assert (got["a"]["scope"], got["a"]["read"]) == (None, True)
    assert (got["b"]["scope"], got["b"]["read"]) == (None, False)


def test_the_idle_step_reads_each_paper_once_and_again_when_it_changes(conn):
    _paper("a", "One.pdf", [SCOPE])
    _paper("b", "Two.pdf", [SCOPE], status="processing")
    assert P.backfill_one(conn) is True
    assert P.backfill_one(conn) is False
    with connect() as c:
        c.execute("UPDATE documents SET indexed_at = '2026-12-25' WHERE id = 'a'")
    assert P.pending(conn) == ["a"]


def test_one_paper_that_cannot_be_read_does_not_hold_up_the_others(conn, monkeypatch):
    _paper("a", "One.pdf", ["bad"])
    _paper("b", "Two.pdf", [SCOPE])
    real = P.scope_of

    def scope_of(pages):
        if pages[0][1] == "bad":
            raise ValueError("made-up fault")
        return real(pages)

    monkeypatch.setattr(P, "scope_of", scope_of)
    assert [P.backfill_one(conn) for _ in range(3)] == [True, True, False]
    assert P.about(["b"], allowed={"b"})["b"]["scope"]


def test_the_switch_turns_the_idle_step_off(conn, monkeypatch):
    _paper("a", "One.pdf", [SCOPE])
    monkeypatch.setattr(settings, "paper_covers_enabled", False)
    assert P.backfill_one(conn) is False


def test_deleting_a_paper_takes_its_lines_with_it(conn):
    _paper("a", "One.pdf", [SCOPE + "\nSee 999999X-9999-JSS-9999-0002."])
    P.read(conn, "a")
    with connect() as c:
        c.execute("DELETE FROM documents WHERE id = 'a'")
    assert [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("paper_covers", "paper_refers")] == [0, 0]


CONTRACT = [
    "TABLE OF CONTENTS\n1.\nDefinitions\n2.\nDuties of the parties\n3.\nPayment terms\n4.\nLost heading",
    "1. Definitions\nPayment terms are named here only in passing.",
    "2. Duties of the parties\n2.1 The supplier shall paint.",
    "3. Payment terms\n3.1 Paid monthly.",
]


def test_contract_headings_come_from_its_contents_page_with_the_page_where_each_stands():
    got = P.main_headings(list(enumerate(CONTRACT, 1)))
    assert [(h["clause"], h["title"], h["page"], h["guessed"]) for h in got] == [
        ("1", "Definitions", 2, False),
        ("2", "Duties of the parties", 3, False),
        ("3", "Payment terms", 4, False),
        ("4", "Lost heading", 1, True),
    ]


def test_a_heading_repeated_before_its_turn_is_not_taken_as_its_place():
    pages = [*CONTRACT]
    pages[1] = "1. Definitions\nPayment terms\n(see below)"
    assert [h["page"] for h in P.main_headings(list(enumerate(pages, 1)))][:3] == [2, 3, 4]


def test_the_clause_list_joins_headings_and_clauses_and_leaves_out_a_stray_number(conn):
    chunks = [("2.1", 3, "2.1 The supplier shall paint."), ("96", 3, "96 bolts of steel"), ("3.1", 4, "3.1 Paid monthly.")]
    _paper("a", "Contract.pdf", CONTRACT, chunks=chunks)
    got = P.contents("a", allowed={"a"})
    assert [r["clause"] for r in got] == ["1", "2", "2.1", "3", "3.1", "4"]
    assert P.contents("a", allowed=set()) == []


def _company(doc_id, number=None):
    with connect() as c:
        c.execute("INSERT INTO document_classification (document_id, document_role, document_number, suggested_by) VALUES (?, 'COMPANY_STANDARD', ?, 'test')", (doc_id, number))


def test_only_what_the_contents_page_confirms_is_proven_and_each_page_is_where_the_words_stand(conn):
    pages = [*CONTRACT]
    pages[2] += "\n2.2 The buyer shall pay."
    chunks = [
        ("2.1", 3, "2.1 The supplier shall paint."),
        ("2.2", 4, "2.2 The buyer shall pay."),  # its heading stands at the foot of the page before
        ("3.1", 4, "3.1 Paid monthly."),
        ("3.2", 4, "3.2 Words that stand on no page."),
        ("7.1", 4, "7.1 Relay row of a table"),
    ]
    _paper("a", "Contract.pdf", pages, chunks=chunks)
    got = {r["clause"]: (r["page"], r["guessed"]) for r in P.contents("a", allowed={"a"})}
    assert (got["2.1"], got["2.2"], got["3.1"]) == ((3, False), (3, False), (4, False))
    assert got["3.2"][1] is True
    assert "7.1" not in got or got["7.1"][1] is True


def test_a_paper_without_a_contents_page_has_only_guessed_clauses(conn):
    _paper("a", "Plain.pdf", ["1.1 The supplier shall paint."], chunks=[("1.1", 1, "1.1 The supplier shall paint.")])
    assert [r["guessed"] for r in P.contents("a", allowed={"a"})] == [True]


def test_the_edit_note_of_a_change_table_is_not_the_scope():
    table = (2, "Summary of Changes\nScope\nModification: this standard now covers made-up tanks and also describes pipes.")
    assert P.scope_of([table, (5, SCOPE)])[1:] == (5, False)
    assert P.scope_of([table])[1:] == (2, True)


def test_a_short_company_number_is_read_when_the_library_holds_its_family(conn):
    _paper("p", "QWEP-12.pdf", [SCOPE])
    _company("p", "QWEP-12")
    _paper("a", "Notes.pdf", ["Follow QWEP-12, not ZZEP-13, and not QWEP-12.5 or tag 9-QWEP-12."])
    for doc in ("p", "a"):
        P.read(conn, doc)
    (by,) = P.about(["p"], allowed={"a", "p"})["p"]["referred_by"]
    assert (by["document_id"], by["number"]) == ("a", "QWEP-12")
    assert conn.execute("SELECT number_key FROM paper_refers WHERE document_id = 'a'").fetchall()[0][0] == "QWEP12"


def test_not_known_is_never_said_as_none(conn):
    _paper("a", "Some notes.pdf", ["Only a table"])
    _paper("b", "999999X-9999-JSS-9999-0002_0.pdf", [SCOPE])
    _paper("c", "Later.pdf", [SCOPE])
    P.read(conn, "a")
    P.read(conn, "b")
    got = P.about(["a", "b", "c"], allowed={"a", "b", "c"})
    assert got["a"]["referred_by_count"] is None  # its own number is not known
    assert got["b"]["referred_by_count"] is None  # "c" may name it and is not read yet
    assert (got["a"]["refers_to_count"], got["c"]["refers_to_count"]) == (0, None)
    P.read(conn, "c")
    assert P.about(["b"], allowed={"a", "b", "c"})["b"]["referred_by_count"] == 0


def test_the_lines_of_an_older_file_are_not_given_as_the_present_ones(conn):
    _paper("a", "999999X-9999-JSS-9999-0001_0.pdf", [SCOPE + "\nSee 999999X-9999-JSS-9999-0002."])
    _paper("b", "999999X-9999-JSS-9999-0002_0.pdf", [SCOPE])
    P.read(conn, "a")
    P.read(conn, "b")
    assert P.about(["b"], allowed={"a", "b"})["b"]["referred_by_count"] == 1
    with connect() as c:
        c.execute("UPDATE documents SET sha256 = 'changed' WHERE id = 'a'")
    got = P.about(["a", "b"], allowed={"a", "b"})
    assert (got["a"]["read"], got["a"]["scope"], got["b"]["referred_by_count"]) == (False, None, None)


def test_a_caller_s_open_transaction_stays_the_caller_s(conn):
    _paper("a", "One.pdf", [SCOPE])
    conn.execute("UPDATE documents SET filename = 'Changed.pdf' WHERE id = 'a'")
    assert conn.in_transaction
    P.about(["a"], allowed={"a"})
    P.read(conn, "a")
    assert conn.in_transaction
    conn.rollback()
    assert conn.execute("SELECT filename FROM documents WHERE id = 'a'").fetchone()[0] == "One.pdf"


def test_reading_again_drops_the_old_links_and_the_switch_hides_the_lines(conn, monkeypatch):
    _paper("a", "One.pdf", ["See 999999X-9999-JSS-9999-0002."])
    P.read(conn, "a")
    with connect() as c:
        c.execute("UPDATE pages SET text = ? WHERE document_id = 'a'", (SCOPE,))
    P.read(conn, "a")
    assert conn.execute("SELECT COUNT(*) FROM paper_refers").fetchone()[0] == 0
    assert P.about(["a"], allowed={"a"})["a"]["scope"]
    monkeypatch.setattr(settings, "paper_covers_enabled", False)
    assert P.about(["a"], allowed={"a"})["a"]["read"] is False and P.contents("a", allowed={"a"}) == []


def test_a_part_of_a_longer_number_is_no_link():
    text = "999999X-9999-JSS-9999-0002-ABCDEFGHIJ and 999999X-9999-JSS-9999-0003/2"
    assert P.refers_of([(1, text)], "") == {}


def test_a_scan_is_read_from_its_recognised_words_and_every_line_is_a_guess(conn):
    _paper("a", "999999X-9999-JSS-9999-0001_0.pdf", ["", "", ""], chunks=[("2.1", 3, "2.1 The supplier shall paint.")])
    _paper("b", "999999X-9999-JSS-9999-0002_0.pdf", [SCOPE])
    seen = ["CONTENTS\n1 General rules\n2 Paint rules\n3 Payment rules", SCOPE + "\nSee 999999X-9999-JSS-9999-0002.",
            "1 General rules\n2 Paint rules\n2.1 The supplier shall paint.\n3 Payment rules"]  # fmt: skip
    with connect() as c:
        for n, text in enumerate(seen, 1):
            c.execute("INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no)"
                      " VALUES ('a', ?, ?, ?, 'x', 'x', 1, 1, 0, 'now', 1)", (n, text, len(text)))  # fmt: skip
    P.read(conn, "a")
    P.read(conn, "b")
    got = P.about(["a"], allowed={"a", "b"})["a"]
    assert (bool(got["scope"]), got["page"], got["guessed"]) == (True, 2, True)
    assert [(x["document_id"], x["page"], x["guessed"]) for x in got["refers_to"]] == [("b", 2, True)]
    rows = P.contents("a", allowed={"a"})
    assert ("2.1", 3) in [(x["clause"], x["page"]) for x in rows] and all(x["guessed"] for x in rows)


def test_a_page_with_its_own_text_is_never_replaced_by_recognised_words(conn):
    _paper("a", "One.pdf", [SCOPE])
    with connect() as c:
        c.execute("INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no)"
                  " VALUES ('a', 1, 'other words', 11, 'x', 'x', 1, 1, 0, 'now', 1)")  # fmt: skip
    P.read(conn, "a")
    got = P.about(["a"], allowed={"a"})["a"]
    assert got["scope"] and got["guessed"] is False


def test_the_number_of_the_next_heading_is_no_part_of_the_scope():
    text = "1. PURPOSE\nThe purpose of this invented procedure is to say how made-up tanks are painted and who checks the paint.\n2. SCOPE\n" + "This applies to all invented tanks " * 9
    assert P.scope_of([(1, text)])[0].endswith("who checks the paint.")


def test_a_paper_the_reader_may_not_open_changes_nothing_they_are_told(conn):
    _paper("p", "QWEP-12.pdf", [SCOPE])
    _paper("n", "Notes.pdf", ["Follow QWEP-12."])
    _paper("s", "ZZEP-7.pdf", [SCOPE])
    with connect() as c:  # their numbers are recorded, but neither is a company standard the reader may open
        c.executemany("INSERT INTO document_classification (document_id, document_role, document_number, suggested_by) VALUES (?, 'SUPPORTING_DOCUMENT', ?, 'test')",
                      [("p", "QWEP-12"), ("s", "ZZEP-7")])  # fmt: skip
    for doc in ("p", "n", "s"):
        P.read(conn, doc)
    mine = {"p", "n", "s"}
    before = P.about(sorted(mine), allowed=mine)
    _paper("h", "QWEP-13.pdf", ["See QWEP-12 and ZZEP-7."])
    _company("h", "QWEP-13")
    assert P.about(sorted(mine), allowed=mine) == before
    for doc in ("p", "n", "s", "h"):
        P.read(conn, doc)
    assert P.about(sorted(mine), allowed=mine) == before
    assert P.about(["p"], allowed=mine | {"h"})["p"]["referred_by_count"] == 2  # who may open it is told of both


def test_a_new_short_family_is_read_for_and_until_then_nothing_is_said_as_none(conn):
    _paper("n", "Notes.pdf", ["Follow QWEP-12."])
    P.read(conn, "n")
    _paper("p", "QWEP-12.pdf", [SCOPE])
    _company("p", "QWEP-12")
    P.read(conn, "p")
    assert "n" in P.pending(conn, limit=9)
    assert P.about(["p"], allowed={"n", "p"})["p"]["referred_by_count"] is None
    P.read(conn, "n")
    assert P.about(["p"], allowed={"n", "p"})["p"]["referred_by_count"] == 1
    assert P.pending(conn, limit=9) == []


def test_a_public_standard_known_by_its_file_name_never_says_nobody_names_it(conn):
    _paper("p", "ASME B99.9.pdf", [SCOPE])
    _company("p")
    P.read(conn, "p")
    assert P.about(["p"], allowed={"p"})["p"]["referred_by_count"] is None
    _paper("n", "Notes.pdf", ["As ASME B99.9 says."])
    P.read(conn, "n")
    assert P.about(["p"], allowed={"n", "p"})["p"]["referred_by_count"] == 1


def _seen(doc, page, text, error=None):
    with connect() as c:
        c.execute("INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no, error)"
                  " VALUES (?, ?, ?, ?, 'x', 'x', 1, 1, 0, 'now', 1, ?)", (doc, page, text, len(text), error))  # fmt: skip


def test_a_page_nobody_could_read_leaves_the_count_unknown_until_its_words_are_there(conn):
    _paper("a", "One.pdf", ["", "Only a table"])
    _paper("b", "999999X-9999-JSS-9999-0002_0.pdf", [SCOPE])
    P.read(conn, "a")
    P.read(conn, "b")
    assert P.about(["a"], allowed={"a", "b"})["a"]["refers_to_count"] is None
    _seen("a", 1, "See 999999X-9999-JSS-9999-0002.")
    assert P.pending(conn, limit=9) == ["a"]
    P.read(conn, "a")
    assert P.about(["a"], allowed={"a", "b"})["a"]["refers_to_count"] == 1


def test_recognised_words_that_ended_in_an_error_are_not_read(conn):
    _paper("a", "One.pdf", [""])
    _seen("a", 1, SCOPE, error="stopped")
    P.read(conn, "a")
    assert P.about(["a"], allowed={"a"})["a"]["scope"] is None


def test_a_scanned_contents_page_proves_no_clause(conn):
    body = "1 General rules\n2 Paint rules\n2.1 The supplier shall paint.\n3 Payment rules"
    _paper("a", "Terms.pdf", ["", body], chunks=[("2.1", 2, "2.1 The supplier shall paint.")])
    _seen("a", 1, "CONTENTS\n1 General rules\n2 Paint rules\n3 Payment rules")
    rows = P.contents("a", allowed={"a"})
    assert rows and all(r["guessed"] for r in rows)


def test_a_clause_outside_the_pages_of_its_heading_is_only_a_guess(conn):
    pages = ["CONTENTS\n1 General rules\n2 Paint rules\n3 Payment rules", "1 General rules", "2 Paint rules", "3 Payment rules", "2.1 The supplier shall paint."]
    _paper("a", "Terms.pdf", pages, chunks=[("2.1", 5, "2.1 The supplier shall paint.")])
    (row,) = [r for r in P.contents("a", allowed={"a"}) if r["clause"] == "2.1"]
    assert row["guessed"] is True


def test_a_scope_in_a_contents_page_is_not_read_as_the_scope():
    listing = "Contents\nScope\nThis part covers the made-up tanks of the yard .... 3\nTerms ........ 4\nPaint ........ 5\nTests ........ 6\nEnd ........ 7"
    assert P.scope_of([(1, listing)]) is None


def test_the_papers_own_number_and_its_other_copy_are_no_links(conn):
    own = "999999X-9999-JSS-9999-0001"
    _paper("a", f"{own}_0.pdf", [f"This is {own}."])
    _paper("a2", f"{own}_1.pdf", [f"This is {own}."])
    P.read(conn, "a")
    P.read(conn, "a2")
    assert P.refers_of([(1, f"This is {own}.")], P.number_key(own)) == {}
    with connect() as c:  # an older reading that kept it
        c.execute("INSERT INTO paper_refers (document_id, number_key, printed, page, times) VALUES ('a2', ?, ?, 1, 1)", (P.number_key(own), own))
    assert P.about(["a"], allowed={"a", "a2"})["a"]["referred_by"] == []


def test_a_paper_no_longer_ready_is_not_given_as_read(conn):
    _paper("a", "One.pdf", [SCOPE])
    P.read(conn, "a")
    with connect() as c:
        c.execute("UPDATE documents SET status = 'failed' WHERE id = 'a'")
    assert P.about(["a"], allowed={"a"})["a"]["read"] is False


def test_tables_of_an_older_shape_are_made_again(conn):
    with connect() as c:
        c.execute("CREATE TABLE paper_refers (document_id TEXT, number_key TEXT, printed TEXT, page INTEGER, times INTEGER)")
        c.execute("CREATE TABLE paper_covers (document_id TEXT PRIMARY KEY, stamp TEXT, scope TEXT, page INTEGER, guessed INTEGER, read_at TEXT)")
    _paper("a", "One.pdf", [SCOPE])
    assert P.about(["a"], allowed={"a"})["a"]["read"] is False
    assert P.read(conn, "a") and P.about(["a"], allowed={"a"})["a"]["read"] is True


def test_a_hidden_paper_not_read_yet_leaves_a_count_of_none_at_zero(conn):
    _paper("b", "999999X-9999-JSS-9999-0002_0.pdf", [SCOPE])
    P.read(conn, "b")
    assert P.about(["b"], allowed={"b"})["b"]["referred_by_count"] == 0
    _paper("h", "QWEP-13.pdf", ["See 999999X-9999-JSS-9999-0002."])
    _company("h", "QWEP-13")
    assert P.about(["b"], allowed={"b"})["b"]["referred_by_count"] == 0


def test_words_recognised_again_are_read_again(conn):
    _paper("a", "One.pdf", [""])
    _seen("a", 1, "Only a table")
    P.read(conn, "a")
    with connect() as c:
        c.execute("UPDATE page_ocr SET text = ?, recognised_at = 'then'", (SCOPE,))
    assert P.pending(conn, limit=9) == ["a"]


def test_the_quick_reading_goes_before_the_slow_drawings_and_after_a_waiting_document(monkeypatch):
    """24 Dec 2026, live: the lines of 291 drawings stood before it, so it had not begun."""
    from app import ingest

    worker = ingest.IngestionWorker(poll_seconds=0.01)
    order: list[str] = []
    waiting = ["doc-1"]
    covers = iter([True, True, False])
    monkeypatch.setattr(worker, "_next_document", lambda: waiting.pop(0) if waiting else None)
    monkeypatch.setattr(worker, "process", lambda doc: order.append(doc))
    monkeypatch.setattr(worker, "_is_finished", lambda doc: True)
    monkeypatch.setattr(worker, "_release", lambda doc: None)
    for name in ("_drain_standard_extraction", "_drain_re_embed", "_drain_table_parts"):
        monkeypatch.setattr(worker, name, lambda: False)

    def lines():
        order.append("covers")
        return next(covers)

    def drawings():
        order.append("drawings")
        worker._stop.set()
        return True

    monkeypatch.setattr(worker, "_drain_paper_covers", lines)
    monkeypatch.setattr(worker, "_drain_drawing_tags", drawings)
    worker._upload_run()
    assert order == ["doc-1", "covers", "covers", "covers", "drawings"]
