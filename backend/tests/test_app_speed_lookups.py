"""The missing-standards list reads each held name once and each paper once (24 Dec 2026), with the same answers as before."""

from __future__ import annotations

import random

import pytest

from app import access, applicability, standards_inventory
from app.db import connect
from app.standard_finder import StandardFinder

NAMES = [
    "API 610",
    "API RP 520 Pt-1",
    "API 520 Part 1",
    "API 520 Part 2",
    "API-RP-520 PT1",
    "API 65",
    "API 650",
    "API650",
    "ASME B16.5",
    "ASME-B16-47",
    "ASME B16.47",
    "ASME VIII DIV. 1",
    "ASME Sec VIII Div.1",
    "NACE MR0175",
    "ISO 15156",
    "ISO 15156-2",
    "SAES-L-100",
    "saes l 100",
    "SAES-L-1000",
    "STD-Q-210",
    "STD-Q-210_Ed2024",
    "House Rule",
    "HOUSE-RULE",
    "IEC 61511",
    "IEC 61511-1",
    "",
    "  ",
    "HVAC",
]


def _library(rng: random.Random, size: int) -> list[dict]:
    return [
        {
            "id": f"d{i}",
            "document_number": rng.choice([None, *NAMES]),
            "filename": rng.choice(["", "x.pdf", *[f"{n}.pdf" for n in NAMES], *NAMES]),
        }
        for i in range(size)
    ]


@pytest.mark.parametrize("seed", range(40))
def test_the_finder_gives_the_same_entry_as_find_standard(seed):
    rng = random.Random(seed)
    library = _library(rng, rng.randint(0, 25))
    finder = StandardFinder(library)
    for name in [*NAMES, *(f"{n} 3rd edition" for n in NAMES)]:
        assert finder.find(name) is applicability.find_standard(library, name), (
            seed,
            name,
        )
        assert finder.find(name) is applicability.find_standard(
            library, name
        )  # and when asked again


@pytest.fixture
def papers(tmp_path, monkeypatch):
    from app.config import settings
    from app import db

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    from app import submittal_review

    db.init_db()
    submittal_review.ensure_schema()
    standards_inventory.ensure_schema()
    conn = connect()
    for doc, text in (
        ("p1", "Pumps to API 610 and ISO 15156."),
        ("p2", "Flanges to ASME B16.5."),
    ):
        with conn:
            conn.execute(
                "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at) VALUES (?,?,?,1,'x','ready','2026')",
                (doc, f"{doc}.pdf", doc),
            )
            conn.execute(
                "INSERT INTO document_classification (document_id, document_role, suggested_by) VALUES (?, 'CONTRACT_DOCUMENT', 'manual')",
                (doc,),
            )
            _chunk(conn, doc, 0, text)
    standards_inventory._citations.clear()
    yield conn
    db.reset_connection()


def _chunk(conn, doc: str, ordinal: int, text: str) -> None:
    conn.execute(
        "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash)"
        " VALUES (?, ?, 'f', ?, 1, 1, ?, 5, 'h')",
        (f"{doc}-{ordinal}", doc, ordinal, text),
    )


def _names(allowed) -> list[str]:
    return [
        row["identifier"]
        for row in standards_inventory.cited_but_not_held(
            allowed_document_ids=frozenset(allowed)
        )
    ]


def test_a_paper_is_read_once_until_its_text_changes(papers, monkeypatch):
    read = []
    real = standards_inventory.read_citations

    def read_citations(document_id, families):
        read.append(document_id)
        return real(document_id, families)

    monkeypatch.setattr(standards_inventory, "read_citations", read_citations)
    first = _names({"p1", "p2"})
    assert first == ["API 610", "ASME B16.5", "ISO 15156"] and sorted(read) == [
        "p1",
        "p2",
    ]
    assert _names({"p1", "p2"}) == first and len(read) == 2
    with papers:
        _chunk(papers, "p2", 1, "Tanks to API 650.")
    assert "API 650" in _names({"p1", "p2"}) and read[2:] == ["p2"]


def test_a_remembered_paper_is_never_shown_to_someone_who_may_not_read_it(papers):
    assert len(_names({"p1", "p2"})) == 3
    assert _names({"p2"}) == ["ASME B16.5"]
    assert _names(set()) == []


def test_the_scope_of_a_request_is_read_as_one_row(papers):
    """Python gives its turn away at every row it fetches: thousands of rows per request cost a page seconds beside a busy thread."""
    assert access.unrestricted_scope().allowed_document_ids == {"p1", "p2"}
    with papers:
        papers.execute("DELETE FROM chunks")
        papers.execute("DELETE FROM documents")
    assert access.unrestricted_scope().allowed_document_ids == frozenset()


def test_a_missing_standard_keeps_the_spelling_an_engineers_request_was_recorded_under(
    papers,
):
    """The first paper by its id names it, whatever was uploaded first: the recorded request is found under that name."""
    with papers:
        papers.execute("DELETE FROM chunks")
        _chunk(papers, "p2", 0, "Sizing to API RP 520 Pt-1.")
        _chunk(papers, "p1", 0, "Sizing to API 520 Part 1.")
        papers.execute("UPDATE documents SET rowid = rowid + 10 WHERE id = 'p1'")
    order = [r["id"] for r in papers.execute("SELECT id FROM documents ORDER BY rowid")]
    assert order == ["p2", "p1"]
    assert _names({"p1", "p2"}) == ["API 520 Part 1"]


def _count_reads(monkeypatch) -> list:
    read, real = [], standards_inventory.read_citations

    def read_citations(document_id, families):
        read.append(document_id)
        return real(document_id, families)

    monkeypatch.setattr(standards_inventory, "read_citations", read_citations)
    return read


def test_the_papers_are_read_ahead_so_opening_the_list_reads_nothing(
    papers, monkeypatch
):
    from app import citations_ahead

    read = _count_reads(monkeypatch)
    assert citations_ahead.read_ahead() == 0 and sorted(read) == ["p1", "p2"]
    assert _names({"p1", "p2"}) == ["API 610", "ASME B16.5", "ISO 15156"]
    assert _names({"p2"}) == ["ASME B16.5"] and _names(set()) == []
    assert len(read) == 2
    before = citations_ahead._library_mark()
    with papers:
        _chunk(papers, "p2", 1, "Tanks to API 650.")
    assert citations_ahead._library_mark() != before
    citations_ahead.read_ahead()
    assert read[2:] == ["p2"]
    with papers:
        papers.execute(
            "UPDATE document_classification SET document_role = 'OTHER' WHERE document_id = 'p1'"
        )
    assert citations_ahead._library_mark()[2] != before[2]


def test_two_openings_at_once_read_each_paper_once(papers, monkeypatch):
    import threading
    import time

    read, real = [], standards_inventory.read_citations

    def slow(document_id, families):
        read.append(document_id)
        time.sleep(0.05)
        return real(document_id, families)

    monkeypatch.setattr(standards_inventory, "read_citations", slow)
    answers = []
    lines = [
        threading.Thread(target=lambda: answers.append(_names({"p1", "p2"})))
        for _ in range(4)
    ]
    [t.start() for t in lines]
    [t.join() for t in lines]
    assert (
        sorted(read) == ["p1", "p2"]
        and answers == [["API 610", "ASME B16.5", "ISO 15156"]] * 4
    )


def test_two_readers_with_different_rule_books_do_not_undo_each_other(
    papers, monkeypatch
):
    read = _count_reads(monkeypatch)
    mark = ("m",)
    for _ in range(3):
        for families in (frozenset(), frozenset({"ZZZZ"})):
            standards_inventory._cited_in("p1", mark, families)
    assert read == ["p1", "p1"]


def test_reading_ahead_starts_with_the_app_and_stops_with_it(papers, monkeypatch):
    import inspect
    import time

    from app import citations_ahead, main
    from app.config import settings

    assert citations_ahead.start() is None, "off with the background jobs"
    monkeypatch.setattr(settings, "startup_warmup", True)
    line = citations_ahead.start()
    assert citations_ahead.start() is line
    until = time.monotonic() + 10
    while len(standards_inventory._citations) < 2 and time.monotonic() < until:
        time.sleep(0.02)
    citations_ahead.stop()
    line.join(5)
    assert not line.is_alive() and len(standards_inventory._citations) == 2
    source = inspect.getsource(main.lifespan)
    assert (
        source.index("citations_ahead_mod.start()")
        < source.index("yield")
        < source.index("citations_ahead_mod.stop()")
    )


def test_a_paper_that_cannot_be_read_keeps_no_other_back(papers, monkeypatch):
    from app import citations_ahead

    real = standards_inventory.read_citations

    def broken(document_id, families):
        if document_id == "p1":
            raise RuntimeError("no")
        return real(document_id, families)

    monkeypatch.setattr(standards_inventory, "read_citations", broken)
    assert citations_ahead.read_ahead() == 1
    assert [key[1] for key in standards_inventory._citations] == ["p2"]
    monkeypatch.setattr(standards_inventory, "read_citations", real)
    assert (
        citations_ahead.read_ahead() == 0 and len(standards_inventory._citations) == 2
    )


def test_only_a_few_family_sets_are_remembered(papers):
    for n in range(9):
        standards_inventory._cited_in("p1", ("m",), frozenset({f"ZZZ{n}"}))
    kept = next(iter(standards_inventory._citations.values()))[1]
    assert (
        len(kept) == standards_inventory.MOST_FAMILY_SETS
        and frozenset({"ZZZ8"}) in kept
    )


def _restart() -> None:
    standards_inventory._citations.clear()


def test_after_a_restart_only_a_paper_that_changed_is_read_again(papers, monkeypatch):
    read = _count_reads(monkeypatch)
    first = _names({"p1", "p2"})
    _restart()
    assert _names({"p1", "p2"}) == first and len(read) == 2
    assert _names({"p2"}) == ["ASME B16.5"], "each caller still sees only the papers they may open"
    with papers:
        _chunk(papers, "p2", 1, "Tanks to API 650.")
    _restart()
    assert "API 650" in _names({"p1", "p2"}) and read[2:] == ["p2"]
    rows = papers.execute("SELECT document_id FROM paper_citations ORDER BY 1").fetchall()
    assert [r[0] for r in rows] == ["p1", "p2"], "what the older text named is not kept"


def test_a_changed_reader_or_other_held_families_read_the_paper_again(papers, monkeypatch):
    read = _count_reads(monkeypatch)
    _names({"p1"})
    _restart()
    monkeypatch.setattr(standards_inventory, "_citation_reader_mark", lambda: "a newer reader")
    _names({"p1"})
    assert read == ["p1", "p1"]
    mark = tuple(papers.execute("SELECT chunk_signature, '1:1' FROM documents WHERE id = 'p1'").fetchone())
    for n in range(9):
        assert standards_inventory._cited_in("p1", mark, frozenset({f"ZZZ{n}"}))[1]
    kept = papers.execute("SELECT COUNT(*) FROM paper_citations WHERE document_id = 'p1'").fetchone()[0]
    assert kept == standards_inventory.MOST_FAMILY_SETS


def test_a_paper_whose_names_cannot_be_kept_is_still_listed(papers):
    """A paper deleted while it was read, or a caller in the middle of its own work: the answer is given, nothing is written or committed."""
    names, read_now = standards_inventory._cited_in("p1", ("m",), frozenset())
    assert read_now and names == ["API 610", "ISO 15156"]
    standards_inventory._store_citations("gone", ("m",), frozenset(), ["API 610"])  # refused by the foreign key: no error
    papers.execute("BEGIN")
    papers.execute("UPDATE documents SET filename = 'half done' WHERE id = 'p1'")
    standards_inventory._cited_in("p2", ("m",), frozenset())
    assert papers.in_transaction
    papers.rollback()
    assert papers.execute("SELECT filename FROM documents WHERE id = 'p1'").fetchone()[0] == "p1.pdf"
    rows = papers.execute("SELECT document_id FROM paper_citations").fetchall()
    assert [r[0] for r in rows] == ["p1"]


def test_capital_letters_keep_every_letter_in_its_place():
    from app import standard_ids

    letters = "".join(map(chr, [*range(0xD800), *range(0xE000, 0x110000)]))
    one_by_one = "".join(c.upper() if len(c.upper()) == 1 else c for c in standard_ids._DASHES.sub("-", letters))
    assert standard_ids._same_length_upper(letters) == one_by_one
    text = "o\ufb03ce stra\u00dfe to api 610 and saes-l-105"
    assert [text[a:b] for _n, a, b in standard_ids.find_citations(text)] == ["api 610", "saes-l-105"]


def test_every_module_that_decides_what_a_paper_names_is_in_the_readers_mark():
    import sys
    from pathlib import Path

    from app import standard_ids

    home, entered = Path(standard_ids.__file__).parent, set()

    def watch(frame, _event, _arg):
        file = Path(frame.f_code.co_filename)
        if file.parent == home:
            entered.add(file.stem)

    standard_ids.reload_vocabulary()
    sys.setprofile(watch)
    try:
        named = standard_ids.cited_standards(
            "API RP 520 Pt-1 and 2 zorks, API 521 Part 1 and 3 bar, Part 1 and 2 m3/h, IEC 60534-2-1, ZQEP-316, stra\u00dfe 2 kPa(g)",
            frozenset({"ZQEP"}),
        )
    finally:
        sys.setprofile(None)
    assert "ZQEP-316" in named and "claims" in entered
    assert entered <= set(standards_inventory.CITATION_READER)


@pytest.mark.parametrize("made", [True, False])
def test_a_busy_database_costs_a_page_almost_nothing(papers, monkeypatch, made):
    import sqlite3
    import time

    from app.config import settings

    if made:  # else the first use after an install: the table itself cannot be made
        standards_inventory.ensure_citations_schema()
    other = sqlite3.connect(settings.db_path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    try:
        begun = time.monotonic()
        assert len(_names({"p1", "p2"})) == 3
        assert time.monotonic() - begun < 5, "two short tries, never the 30 seconds of a normal write"
    finally:
        other.execute("ROLLBACK")
        other.close()
    assert papers.execute("PRAGMA busy_timeout").fetchone()[0] == 30000
    if made:
        assert papers.execute("SELECT COUNT(*) FROM paper_citations").fetchone()[0] == 0

    def no_table() -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(standards_inventory, "ensure_citations_schema", no_table)
    _restart()
    assert len(_names({"p1", "p2"})) == 3


def test_the_first_use_after_an_install_never_commits_a_callers_unfinished_work(papers):
    papers.execute("BEGIN")
    papers.execute("UPDATE documents SET filename = 'half done' WHERE id = 'p1'")
    assert standards_inventory._cited_in("p2", ("m",), frozenset())[0] == ["ASME B16.5"]
    papers.rollback()
    assert papers.execute("SELECT filename FROM documents WHERE id = 'p1'").fetchone()[0] == "p1.pdf"
