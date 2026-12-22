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
        "CREATE TABLE chunks(document_id,page_start,page_end,ordinal,text)"
    )
    c.execute("INSERT INTO pages VALUES ('d',2,?,0)", (PAGE,))
    c.execute("INSERT INTO chunks VALUES ('d',1,1,1,?)", ("| No. | Bidder's query | COMPANY response | Remarks |\n|---|---|---|---|\n| 1 | a long bidder question about nothing at all here | No. | x |",))
    c.execute("INSERT INTO chunks VALUES ('d',2,2,2,?)", (ROW,))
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
    kept = T.whole_only([cut, other, whole])
    assert [e["id"] for e in kept] == ["w", "o"] and kept[0]["covers"] == ["c"] and "covers" not in whole
    turned = {**cut, "id": "t", "exact_quote": f"{QUESTION} Rejected by COMPANY."}  # it says more than the row does: both stay
    reading = {**whole, "evidence_kind": "figure"}
    older = {**whole, "revision_standing": "older"}
    assert len(T.whole_only([turned, whole])) == len(T.whole_only([cut, reading])) == len(T.whole_only([cut, older])) == 2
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
    passage = A._passage_payload({**hit, "table_note": "table row, its columns: | No. | Bidder's query |", "revision_note": "older revision"}, "q")
    assert "table_note" not in A._passage_payload(hit, "q") and "older revision" in A._build_prompt("q", [passage])
    assert "table row, its columns: | No. | Bidder's query |" in A._build_prompt("q", [passage])


def _kept(row: str, page: str) -> str | None:
    return T.on_page(row, T._squash(page), lambda w: None)


def test_a_minus_sign_or_a_range_the_page_prints_is_never_lost():
    page = "Minimum design temperature - 29 °C\nfor the invented piping\nPressure range 10 - 20 bar\nat the inlet\nValue\n- 5 °C at night"
    assert _kept("| Minimum design temperature - 29 °C - for the invented piping |", page) == "| Minimum design temperature - 29 °C\nfor the invented piping |"
    assert _kept("| Pressure range 10 - 20 bar - at the inlet |", page) == "| Pressure range 10 - 20 bar\nat the inlet |"
    assert "- 5 °C at night" in _kept("| for the invented piping - 5 °C at night |", page)


def test_a_lost_line_that_may_turn_the_meaning_takes_its_whole_cell_with_it():
    page = "COMPANY does n0t\nagree with this proposal at all\nThe second cell of the row is here and it is much longer than the first one is"
    assert _kept("| COMPANY does not - agree with this proposal at all | The second cell of the row is here and it is much longer than the first one is |", page) == "| … | The second cell of the row is here and it is much longer than the first one is |"


def test_text_between_the_rows_that_is_missing_or_shortened_says_so():
    page = "The only cell of this row"
    assert _kept("Not applicable unless stated.\n| The only cell of this row |", page) == "…\n| The only cell of this row |"
    assert T.on_page("a b c\n| The only cell of this row |", page, lambda w: "b") == "b …\n| The only cell of this row |"


def test_a_minus_sign_is_never_invented_from_another_place_on_the_page():
    page = "Maximum metal temperature\n5 °C\nas agreed for the invented line\nMinimum metal temperature - 5 °C for the other line\nA second cell that is long enough to carry the row on its own, for this test only"
    row = "| Maximum metal temperature - 5 °C - as agreed for the invented line | A second cell that is long enough to carry the row on its own, for this test only |"
    assert _kept(row, page) == "| … | A second cell that is long enough to carry the row on its own, for this test only |"


@pytest.mark.parametrize("dash", ["\u2212", "\u2013 "])
def test_a_minus_the_page_prints_in_another_form_leaves_the_cell_out(dash):
    page = f"The design temperature is {dash}29 °C at night\nA second cell that is long enough to carry the row on its own, for this test only"
    kept = _kept("| The design temperature is - 29 °C at night | A second cell that is long enough to carry the row on its own, for this test only |", page)
    assert kept == "| … | A second cell that is long enough to carry the row on its own, for this test only |"


@pytest.mark.parametrize("lost", ["COMPANY doesn’t", "COMPANY refuses to", "Deleted:", "We dis-", "Bidders who"])
def test_a_line_whose_beginning_is_lost_is_not_kept_alone(lost):
    page = "agree with this proposal of the bidder at all\nThe second cell of the row is here and it is much longer than the first one is"
    kept = _kept(f"| {lost} - agree with this proposal of the bidder at all | The second cell of the row is here and it is much longer than the first one is |", page)
    assert kept == "| … | The second cell of the row is here and it is much longer than the first one is |"


HEADS = "| No. | Bidder's query | COMPANY response | Remarks |"


@pytest.mark.parametrize("heads", [
    "| Item | Description | Vendor scope | Remarks |", "| # | Item | Vendor scope | Remarks |", "|  |  |  |  |",
    "| Item | Description of the thing that is to be supplied by the vendor | Vendor scope | Remarks |",
])  # fmt: skip
def test_the_headings_of_another_table_are_never_given_to_a_row(conn, heads):
    row = "| 4 | Export pump of the invented kind | Supply by vendor only | Spare rotor |"
    for page, text in ((3, f"{heads}\n|---|---|---|---|"), (4, row)):
        conn.execute("INSERT INTO chunks VALUES ('d',?,?,1,?)", (page, page, text))
    assert T.columns(conn, "d", 4, row) == ""


def test_headings_are_given_only_when_the_rows_lead_back_to_them(conn):
    def add(page, *lines):
        conn.execute("INSERT INTO chunks VALUES ('d',?,?,1,?)", (page, page, "\n".join(lines)))

    far, again = "| 30 | A question asked many pages later | Agreed so | y |", "| 3 | A question of a second table | Agreed so | y |"
    add(3, "| 18 | The next question of the bidder | Agreed. | x |", "| 19 | One more question of the bidder | Agreed. | x |")
    add(4, "| the rest of a long answer that was read as a row of its own |", "|  | which goes on from the page before | | |", "| 20 | The last question of the bidder | Agreed. | x |")
    add(5, again)
    add(9, far)
    assert T.columns(conn, "d", 4, "| 20 | The last question of the bidder | Agreed. | x |") == HEADS
    assert T.columns(conn, "d", 9, far) == ""  # pages without the table lie between
    add(5, "| 7 | A question of a second table | Agreed so | y |")
    assert T.columns(conn, "d", 5, "| … | A question of a second table | Agreed so | y |") == ""  # it stands twice, in different rows
    assert T.columns(conn, "d", 4, "| 9 | a row that is nowhere in the document | b | c |") == ""
    add(6, "| 90 | Row of a numbered table | b | c |", "| 2 | Row where the numbers start again | b | c |")
    assert T.columns(conn, "d", 6, "| 2 | Row where the numbers start again | b | c |") == ""
    add(10, HEADS, "| 1 | The first question of part A | Agreed. | x |")
    add(11, "| PART B: COMPANY ASKS AND THE BIDDER REPLIES |", "| 2 | The first question of part B | Agreed. | x |")
    assert T.columns(conn, "d", 11, "| 2 | The first question of part B | Agreed. | x |") == ""  # a title begins another part
    assert "words that could not be read" in T.note(conn, "d", 4, again) and T.note(conn, "d", 4, "plain words") == ""


def test_a_person_reads_the_row_without_its_borders():
    assert T.shown(f"Head\n{ROW}") == f"Head\n17 / {QUESTION} / {ANSWER} / N/A"
    assert T.shown("a | b") == "a | b" and T.shown("| 5 | A\nB |  | See remark |") == "5 / A\nB / (blank) / See remark"


def test_a_cited_whole_row_is_stored_whole_even_with_its_cut_copy_beside_it():
    from app import technical_query_auto as auto

    base = {"document_id": "d", "page_start": 2, "page_end": 2}
    rows = [{**base, "id": "c", "exact_quote": QUESTION}, {**base, "id": "w", "exact_quote": ROW}]
    result = {"cited": [1], "passages": [{**base, "text": ROW}]}
    assert auto.citations_of(result, rows)[0]["exact_quote"] == ROW
    result = {"cited": [1], "passages": [{**base, "text": ROW[:90]}]}  # shortened to fit
    assert auto.citations_of(result, rows[1:])[0]["evidence_id"] == "w"


@pytest.mark.parametrize("quote", [
    "| Design pressure of the invented widget shall be 150", "| Pump casing | 40 |\n| Design pressure shall be 150", "|",
    "| the wall is 12 mm and it is\npainted, design pressure 150", "Notes\n| Pressure 150\n| a |  | b\nc |\nend 7", ROW, "plain 150",
])  # fmt: skip
def test_the_word_file_never_loses_a_character_of_a_quote(quote):
    import re

    def letters(text):
        return re.sub(r"[^A-Za-z0-9.,]", "", text)

    assert letters(T.shown(quote).replace("(blank)", "")) == letters(quote)


def test_a_row_over_two_pages_keeps_its_page_range():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript("CREATE TABLE pages(document_id,page_no,text,needs_ocr); CREATE TABLE page_ocr(document_id,page_no,text)")
    c.executemany("INSERT INTO pages VALUES ('d',?,?,0)", [(2, QUESTION), (3, "Not accepted. Follow the specification.")])
    row = f"| 5 | {QUESTION} | Not accepted. Follow the specification. |"
    assert tq.quote_span(c, "d", 2, 3, tq._verbatim_quote(c, "d", 2, 3, row)) == (2, 3)


def _keep(row: str, page: str) -> str | None:
    on = T._squash(page)
    return T.on_page(row, on, lambda words: tq._longest_run(on, words))


def test_a_cell_that_differs_only_in_underscores_and_spaces_is_kept_in_the_pages_own_words():
    page = f"Reference WIDGET-001_00 sheet of the pump house\n{QUESTION} See note(4) of the bidder\u2019s list.\nNot accepted."
    row = f"| 12 | Reference WIDGET-001 00 sheet of _ the pump house | {QUESTION} See note (4) of the bidder's list. | Not accepted. |"
    kept = _keep(row, page)
    assert "WIDGET-001_00 sheet of the pump house" in kept and "note(4) of the bidder\u2019s list." in kept and kept.endswith("| Not accepted. |")
    assert T.still_on_page(kept, T._squash(page))


def test_a_number_is_never_matched_inside_a_longer_one():
    assert T.own_words("pressure of 10 bar at 15", "pressure of 10 bar at 150") is None
    assert T.own_words("design pressure of 1 5 0", "the design pressure of 150 bar") == "design pressure of 150"


def test_the_answer_stays_when_the_question_beside_it_is_not_readable():
    answer = "The bidder's understanding is incorrect. Follow the specification."
    page = f"Bidder pr0poses another widget with a longer shaft, of 177 mm, for all the pumps of the invented pump house on the north side\n{answer}"
    row = f"| 8 | Bidder proposes another widget with a longer shaft, of 177 mm, for all the pumps of the invented pump house on the north side | {answer} |"
    kept = _keep(row, page)
    assert kept.startswith("| … | … | " + answer + " |\n… ") and kept.endswith(" …") and "177 mm" in kept
    assert T.still_on_page(kept, T._squash(page))


def test_a_question_whose_answer_is_not_readable_is_never_shown_as_the_whole_row(conn):
    lost = "Not acc3pted."
    page = f"{QUESTION} {'More words of the same question. ' * 4}"
    kept = _keep(f"| 17 | {QUESTION} | {lost} | N/A |", page)
    assert kept == f"| … | {QUESTION} | … | … |"
    note = T.note(conn, "d", 2, kept)
    assert "decides nothing" in note and note.endswith("NOT SHOWN here: No., COMPANY response, Remarks")


def test_a_minus_the_page_prints_without_a_space_stays_a_minus():
    assert _kept("| The design temperature is - 29 \u00b0C at night |", "The design temperature is -29 \u00b0C at night") == "| The design temperature is -29 \u00b0C at night |"
    assert _kept("| The design temperature is - 29 \u00b0C at night |", "The design temperature is\n29 \u00b0C at night") == "| The design temperature is\n29 \u00b0C at night |"


def test_the_longest_run_never_ends_inside_a_word_of_the_page():
    answer = "COMPANY confirms the size."
    page = f"{answer}\nBidder proposes for the invented davit of the pump house a nozzle size of 150mm flanged and painted"
    kept = _keep(f"| 8 | Bidder proposes for the invented davit of the pump house a nozzle size of 150 mm flanged and pa1nted | {answer} |", page)
    assert kept.endswith("a nozzle size of …") and T.still_on_page(kept, T._squash(page))


LONG_ANSWER = "The bidder's understanding is incorrect. The pump house shall have two stairs, one on each side, and the second one shall be of steel with a landing every four metres."


def _library(conn, *chunks, page_text):
    conn.execute("DELETE FROM chunks")
    conn.execute("DELETE FROM pages")
    conn.execute("INSERT INTO pages VALUES ('d',5,?,0)", (page_text,))
    for n, text in enumerate(chunks):
        conn.execute("INSERT INTO chunks VALUES ('d',5,5,?,?)", (n, text))


@pytest.mark.parametrize("cut", [60, 63, 100])  # between two words, and inside one
def test_a_row_the_library_cut_in_two_is_made_whole_with_its_answer(conn, cut):
    row, before, after = f"| 9 | {QUESTION} | {LONG_ANSWER} | N/A |", "| 8 | Another question asked | Agreed so. | x |", "| 10 | One more question asked | Not agreed. | x |"
    at = row.index(LONG_ANSWER) + cut
    first, second = f"{before}\n{row[:at]}", f"{row[at - 45 :]}\n{after}"
    _library(conn, first, second, page_text=f"8 9 10\n{QUESTION}\n{LONG_ANSWER}\nN/A Another question asked Agreed so. One more question asked Not agreed.")
    base = {"document_id": "d", "page_start": 5, "page_end": 5}
    whole = T.joined(conn, {**base, "text": first})
    assert whole["text"] == f"{before}\n{row}" and T.joined(conn, {**base, "text": second})["text"] == f"{row}\n{after}"
    kept = tq._verbatim_quote(conn, "d", 5, 5, whole["text"])
    assert LONG_ANSWER in kept and "…" not in kept.splitlines()[-1]


def test_a_cut_row_with_no_neighbour_is_marked_where_it_was_cut(conn):
    _library(conn, page_text=f"{QUESTION}\n{LONG_ANSWER}")
    row = f"| 9 | {QUESTION} | {LONG_ANSWER} |"
    at = row.index(LONG_ANSWER) + 63
    kept = tq._verbatim_quote(conn, "d", 5, 5, row[:at])
    assert kept.startswith(f"| … | {QUESTION} | The bidder's understanding is incorrect.") and kept.endswith(" … |")
    assert tq._quote_on_pages(conn, "d", 5, 5, kept, rows=True)
    kept = tq._verbatim_quote(conn, "d", 5, 5, row[at:])
    assert kept.startswith("| … ") and kept.endswith("four metres. |") and tq._quote_on_pages(conn, "d", 5, 5, kept, rows=True)


def test_passages_that_do_not_carry_a_row_on_are_left_alone(conn):
    first = f"| 9 | {QUESTION} | The bidder's understanding is"
    _library(conn, first, "| 44 | A row of another place | Agreed so. |", page_text=QUESTION)
    passage = {"document_id": "d", "page_start": 5, "page_end": 5, "text": first}
    assert T.joined(conn, passage) is passage and T.joined(conn, {**passage, "text": "plain words"})["text"] == "plain words"


def test_a_part_of_a_passage_with_cells_never_looks_like_the_whole(conn):
    _library(conn, page_text=QUESTION)
    kept = tq._verbatim_quote(conn, "d", 5, 5, f"17 | {QUESTION} | Not acc3pted")
    assert kept == f"| … {QUESTION} … |" and tq._quote_on_pages(conn, "d", 5, 5, kept, rows=True)


def test_a_row_cut_just_behind_a_border_is_made_whole_or_marked(conn):
    before = "| 8 | Another question asked | Agreed so. | x |"
    row = f"| 9 | {QUESTION} | {LONG_ANSWER} | N/A |"
    first = f"{before}\n| 9 | {QUESTION} |"
    _library(conn, first, f"{QUESTION} | {LONG_ANSWER} | N/A |", page_text=f"8 9\n{QUESTION}\n{LONG_ANSWER}\nN/A Another question asked Agreed so.")
    passage = {"document_id": "d", "page_start": 5, "page_end": 5, "text": first}
    assert T.joined(conn, passage)["text"] == f"{before}\n{row}"
    conn.execute("DELETE FROM chunks WHERE ordinal=1")
    assert T.joined(conn, passage) is passage
    assert tq._verbatim_quote(conn, "d", 5, 5, first).endswith(f"{QUESTION} | … |")


def test_a_joined_row_never_grows_beyond_what_the_writer_is_given(conn):
    from app import agentic_rag

    long = " ".join(f"word{n} of the answer," for n in range(400))
    row = f"| 9 | {QUESTION} | {long} 77 kPa in all. |"
    parts = [row[at : at + 2000] for at in range(0, len(row), 1900)]
    _library(conn, *parts, page_text=f"9 {QUESTION} {long} 77 kPa in all.")
    passage = {"document_id": "d", "page_start": 5, "page_end": 5, "text": parts[-1].strip()}
    assert T.joined(conn, passage) is passage  # what the search found stays in front of the writer
    quote = f"| {'a ' * 2400}| 77 kPa |"
    assert "77 kPa" in agentic_rag.cut(quote, T.most_shown(quote, agentic_rag.SOURCE_CHARS)) and T.most_shown("plain", 3000) == 3000


def test_the_run_of_a_passage_with_cells_ends_at_a_whole_word(conn):
    _library(conn, page_text=f"{QUESTION[:-1]} and a flow of 150mm in all the lines of it")
    kept = tq._verbatim_quote(conn, "d", 5, 5, f"zzz | {QUESTION[:-1]} and a flow of 150 kPa")
    assert kept.endswith("a flow of … |") and tq._quote_on_pages(conn, "d", 5, 5, kept, rows=True)
