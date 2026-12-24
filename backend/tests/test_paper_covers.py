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
