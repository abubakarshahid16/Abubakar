"""A table row is kept as a source with all its cells (invented words only)."""

import sqlite3

import pytest

from app import technical_queries as tq
from app import technical_query_tables as T

QUESTION = "Bidder asks whether the invented pump house needs a second stair on the north side of the building."
ANSWER = "Yes, one stair more."
#: the page's text gives the cells in another order, and its line breaks where the library joins with " - "
PAGE = f"Record of answers\n17\n{ANSWER}\n{QUESTION}\nN/A\nSheet 4\nRev 07 - Part B\nfirst line of a cell\nsecond line of a cell\n"
ROW = f"| 17 | {QUESTION} | {ANSWER} | N/A |"


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(
        "CREATE TABLE pages(document_id,page_no,text,needs_ocr); CREATE TABLE page_ocr(document_id,page_no,text);"
        "CREATE TABLE chunks(document_id,page_start,ordinal,text)"
    )
    c.execute("INSERT INTO pages VALUES ('d',2,?,0)", (PAGE,))
    c.execute("INSERT INTO chunks VALUES ('d',1,1,?)", ("| No. | Bidder's query | COMPANY response | Remarks |\n|---|---|---|---|\n| 1 | a long bidder question about nothing at all here | No. | x |",))
    return c


def test_the_answer_shorter_than_the_question_is_kept_with_it(conn):
    kept = tq._verbatim_quote(conn, "d", 2, 2, ROW)
    assert kept == ROW
    assert tq._quote_on_pages(conn, "d", 2, 2, kept, rows=True) and not tq._quote_on_pages(conn, "d", 2, 2, kept)
    assert T.columns(conn, "d", 2, kept) == "| No. | Bidder's query | COMPANY response | Remarks |"
    assert T.columns(conn, "d", 2, "| two | cells |") == "" == T.columns(conn, "d", 2, "no table")


def test_a_cell_not_on_the_page_is_shown_as_left_out_and_never_guessed(conn):
    kept = tq._verbatim_quote(conn, "d", 2, 2, f"| 17 | {QUESTION} | No, never. |\n| x | y |")
    assert kept == f"| 17 | {QUESTION} | … |\n| … |" and "never" not in kept
    assert tq._quote_on_pages(conn, "d", 2, 2, kept, rows=True)
    assert not tq._quote_on_pages(conn, "d", 2, 2, kept.replace("…", "No, never.", 1), rows=True)


def test_joined_lines_of_a_cell_are_split_only_when_the_cell_is_not_whole_on_the_page(conn):
    kept = tq._verbatim_quote(conn, "d", 2, 2, "| Rev 07 - Part B | first line of a cell - second line of a cell - third |")
    assert kept == "| Rev 07 - Part B | first line of a cell\nsecond line of a cell\n… |"
    assert tq._quote_on_pages(conn, "d", 2, 2, kept, rows=True)


def test_short_cells_alone_prove_nothing_and_numbers_are_whole(conn):
    assert tq._verbatim_quote(conn, "d", 2, 2, "| 17 | N/A |") is None
    assert not T.stands("7", "17") and not T.stands("10 bar", "110 bar") and T.stands("10 bar", "at 10 bar.")
    assert not tq._quote_on_pages(conn, "d", 2, 2, "| … |", rows=True)


def test_the_whole_row_takes_the_place_of_its_cut_copy_but_an_engineers_source_stays():
    whole = {"id": "w", "document_id": "d", "page_start": 2, "page_end": 2, "exact_quote": ROW, "evidence_state": "proposed"}
    cut = {**whole, "id": "c", "exact_quote": QUESTION}
    other = {**cut, "id": "o", "document_id": "e"}
    assert [e["id"] for e in T.whole_only([cut, other, whole])] == ["w", "o"] and whole["covers"] == ["c"]
    assert [e["id"] for e in T.whole_only([{**cut, "evidence_state": "verified"}, whole])] == ["c", "w"]


def test_long_hostile_text_is_read_quickly():
    import time

    began = time.monotonic()
    T.on_page("| a " * 20_000 + "|", "b " * 20_000, lambda w: None)
    T.on_page("| " + "x - " * 20_000 + " |", "b " * 20_000, lambda w: None)
    T.pieces("|" * 50_000)
    assert time.monotonic() - began < 5


def test_the_writer_is_told_the_columns_of_a_row_kept_without_them(monkeypatch):
    from app import answer as A

    monkeypatch.setattr(A.passages_mod, "expand_passage", lambda *a, **k: {})
    hit = {"chunk_id": "evidence:1", "filename": "f", "page_start": 2, "page_end": 2, "text": ROW, "document_id": "d", "section": "", "score": 1.0}
    passage = A._passage_payload({**hit, "columns": "| No. | Bidder's query |", "revision_note": "older revision"}, "q")
    assert "columns" not in A._passage_payload(hit, "q") and "older revision" in A._build_prompt("q", [passage])
    assert "table row, its columns: | No. | Bidder's query |" in A._build_prompt("q", [passage])
