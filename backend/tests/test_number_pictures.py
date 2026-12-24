"""Clause numbers that a paper prints as small pictures are read into the text (`app.number_pictures`). Every page here is made up."""

import inspect
import sqlite3

import pymupdf
import pytest

from app import (
    agent_review_code_proof,
    agent_review_context,
    agent_review_pass_guards,
    ai_requirement_tables,
    chat_original_pages,
    chunker,
    clause_review,
    compiled_rule_proof,
    extract,
    highlight,
    model_evidence,
    number_pictures,
    ocr,
    orphan_guard,
    playbooks,
    review_points_service,
    source_page,
    standards,
    technical_queries,
)

SENTENCES = [
    "Gates shall open outwards.",
    "Gates shall be painted yellow.",
    "Every gate shall have a lock.",
]


def _picture(words: str) -> bytes:
    with pymupdf.open() as doc:
        page = doc.new_page(width=8 + 5.6 * len(words), height=12)
        page.insert_text((2, 9.5), words, fontsize=9.5, fontname="hebo")
        return page.get_pixmap(dpi=300).tobytes("png")


def _page(
    tmp_path,
    marks,
    sentences=SENTENCES,
    rotate: int = 0,
    left: float = 36,
    start: int = 1,
    text_at: float = 120,
) -> str:
    """A page whose sentences stand beside `marks`, each printed as a picture (None: no picture)."""
    with pymupdf.open() as doc:
        for _ in range(start):
            page = doc.new_page()
        page.insert_text((60, 60), "Yard Gates of the Invented Harbour", fontsize=10)
        for n, (mark, words) in enumerate(zip(marks, sentences, strict=True)):
            y = 120 + 30 * n
            page.insert_text((text_at, y), words, fontsize=10)
            if mark:
                page.insert_image(
                    pymupdf.Rect(left, y - 9, left + 6 + 5.6 * len(mark), y + 2),
                    stream=_picture(mark),
                )
        page.set_rotation(rotate)
        doc.save(tmp_path / "gates.pdf")
    return str(tmp_path / "gates.pdf")


def _lines(path: str) -> list[str]:
    return [
        ln.rstrip().replace(number_pictures.MARK, " ")
        for ln in extract.extract_batch(path, 1, 1)[0][1].split("\n")
        if ln.strip()
    ]


def test_each_number_stands_in_front_of_its_own_sentence(tmp_path):
    assert _lines(_page(tmp_path, ["6.1", "6.2", "6.3"])) == [
        "Yard Gates of the Invented Harbour", "6.1 Gates shall open outwards.", "6.2 Gates shall be painted yellow.",
        "6.3 Every gate shall have a lock."]  # fmt: skip


def test_no_line_is_added_so_a_table_still_points_at_its_lines(tmp_path):
    path = _page(tmp_path, ["6.1", None, "6.3"])
    with pymupdf.open(path) as doc:
        raw = doc[0].get_text("text")
        new = number_pictures.text_with_numbers(doc[0], raw, raw, extract._raw_lines)
    assert new != raw and new.count("\n") == raw.count("\n")
    assert "\nGates shall be painted yellow." in new


def test_a_sentence_that_has_its_number_gets_no_second_one_and_one_that_begins_with_a_figure_does(
    tmp_path,
):
    got = _lines(
        _page(
            tmp_path,
            ["6.1", "6.2", None],
            ["6.1 Gates shall open outwards.", "12 gates shall be painted.", "Locks."],
        )
    )
    assert got[1:] == [
        "6.1 Gates shall open outwards.",
        "6.2 12 gates shall be painted.",
        "Locks.",
    ]


def test_a_logo_or_a_word_in_the_margin_is_no_number(tmp_path):
    assert _lines(_page(tmp_path, ["NEW", "OK", None]))[1:] == SENTENCES


@pytest.mark.parametrize(
    "left, text_at",
    [
        (300, 360),  # a cell of a table in the middle of the page
        (60, 30),  # printed over the sentence, not in front of it
        (-30, 120),  # outside the page
    ],
)
def test_a_picture_that_does_not_stand_in_the_margin_before_its_sentence_is_no_number(
    tmp_path, left, text_at
):
    assert (
        _lines(_page(tmp_path, ["6.1", "6.2", "6.3"], left=left, text_at=text_at))[1:]
        == SENTENCES
    )


def test_a_line_keeps_the_number_it_prints_itself(tmp_path, monkeypatch):
    path = _page(
        tmp_path, ["6.1", "6.2", "6.3"], ["6.1 Gates.", "7 Locks", "a) Hinges."]
    )
    # the first and the last line are not even read; the second one is, and it says the same
    monkeypatch.setattr(number_pictures, "_read", lambda page, box: ("7", 1.0))
    assert _lines(path)[1:] == ["6.1 Gates.", "7 Locks", "a) Hinges."]


def test_when_the_lines_are_not_those_of_the_text_nothing_is_changed(tmp_path):
    def other(page):
        texts, boxes = extract._raw_lines(page)
        return [t[::-1] for t in texts], boxes

    with pymupdf.open(_page(tmp_path, ["6.1", "6.2", "6.3"])) as doc:
        raw = doc[0].get_text("text")
        assert number_pictures.text_with_numbers(doc[0], raw, raw, other) == raw


def _said(monkeypatch, *answers):
    said = iter(answers)

    def read(page, box):
        one = next(said)
        if isinstance(one, Exception):
            raise one
        return one

    monkeypatch.setattr(number_pictures, "_read", read)


@pytest.mark.parametrize("answers, starts", [
    ([("6.3", 1.0), ("6.4", 0.88), ("6.5", 1.0)], ["6.3", "6.4", "6.5"]),  # unsure, but the one that is due
    ([("6.3", 1.0), ("6.9", 0.88), ("6.5", 1.0)], ["6.3", None, "6.5"]),  # unsure and not due: no number is better than a wrong one
    ([("6.3", 1.0), ("6.4", 0.6), ("6.5", 1.0)], ["6.3", None, "6.5"]),
    ([("k.", 1.0), ("1.", 1.0), ("m.", 1.0)], ["k.", "l.", "m."]),
    ([("k.", 1.0), ("1.", 1.0), ("2.", 1.0)], ["k.", "1.", "2."]),
    ([("l.", 1.0), ("2.", 1.0), ("3.", 1.0)], ["1.", "2.", "3."]),
    ([("b.", 1.0), ("C.", 0.99), ("d.", 1.0)], ["b.", "c.", "d."]),
    ([("D.", 1.0), ("E.", 1.0), ("F.", 1.0)], ["D.", "E.", "F."]),
    ([("6.3", 1.0), RuntimeError("one bad picture"), ("6.5", 1.0)], ["6.3", None, "6.5"]),
])  # fmt: skip
def test_what_is_taken_and_what_is_left_out(tmp_path, monkeypatch, answers, starts):
    path = _page(tmp_path, ["6.1", "6.2", "6.3"])
    _said(monkeypatch, *answers)
    assert _lines(path)[1:] == [
        f"{s} {words}" if s else words
        for s, words in zip(starts, SENTENCES, strict=True)
    ]


def test_without_the_recogniser_the_page_keeps_its_text(tmp_path, monkeypatch):
    monkeypatch.setattr(number_pictures, "_engine", None)

    def gone():
        raise FileNotFoundError("no model")

    monkeypatch.setattr(ocr, "_build_engine", gone)
    assert _lines(_page(tmp_path, ["6.1", "6.2", "6.3"]))[1:] == SENTENCES


def test_a_page_with_very_many_small_pictures_is_a_drawing(tmp_path, monkeypatch):
    monkeypatch.setattr(number_pictures, "_MOST", 2)
    assert _lines(_page(tmp_path, ["6.1", "6.2", "6.3"]))[1:] == SENTENCES


def test_a_turned_page_and_a_page_without_text_are_left_alone(tmp_path):
    assert _lines(_page(tmp_path, ["6.1", "6.2", "6.3"], rotate=90))[1:] == SENTENCES


@pytest.mark.parametrize("before, number, due", [
    ("6.3", "6.4", True), ("6.3", "7", True), ("6.3", "6.3.1", True), ("6.3.9", "6.4", True), ("6.3", "6.5", False), ("6.3", "7.1", False),
    ("6.3", "6.3", False), ("b.", "c.", True), ("b.", "d.", False), (None, "1", False)])  # fmt: skip
def test_which_number_may_come_next(before, number, due):
    assert number_pictures._due(before, number) is due


def test_a_quote_that_begins_with_a_pictured_number_is_still_found_on_the_page(
    tmp_path,
):
    path = _page(tmp_path, ["6.1", "6.2", "6.3"])
    boxes, said = highlight.locate(path, 1, _lines(path)[2])
    assert said == "Gates shall be painted yellow" and len(boxes) == 1
    assert 135 < boxes[0][1] < 150  # the second sentence, not another one


def test_the_numbers_can_be_taken_out_again_exactly(tmp_path):
    path = _page(tmp_path, ["6.1", "6.2", "6.3"])
    with pymupdf.open(path) as doc:
        raw = doc[0].get_text("text")
    stored = extract.extract_batch(path, 1, 1)[0][1]
    assert stored != raw and number_pictures.without(stored) == extract.normalise_text(
        raw
    )


def test_a_number_and_a_letter_before_one_sentence_are_both_kept_in_their_order(
    tmp_path, monkeypatch
):
    path = _page(tmp_path, ["6.1", None, None])
    monkeypatch.setattr(
        number_pictures,
        "_pictures",
        lambda page: [(70, 111, 80, 120), (36, 112, 50, 122)],
    )
    _said(monkeypatch, ("a.", 1.0), ("6.1", 1.0))
    assert _lines(path)[1] == "6.1 a. Gates shall open outwards."


def test_a_quote_kept_before_still_stands_on_its_page_and_a_changed_one_does_not(
    tmp_path,
):
    page = extract.extract_batch(_page(tmp_path, ["6.1", "6.2", "6.3"]), 1, 1)[0][1]
    old = "Gates shall open outwards. Gates shall be painted yellow."
    assert model_evidence.quote_verified(old, page)
    assert model_evidence.quote_verified(
        "6.1 Gates shall open outwards. 6.2 Gates shall be painted yellow.", page
    )
    assert not model_evidence.quote_verified(old.replace("yellow", "green"), page)
    assert not model_evidence.quote_verified(
        "6.1 Gates shall open outwards. Gates shall be painted yellow.", page
    )


#: Page 7 as it is stored once its numbers are read; before, the same page was stored without them.
PAGE = "Yard gates\n6.1\u2002Gates shall open outwards, away from the quay.\n6.2\u2002Gates shall be painted yellow all round.\nEvery gate has a lock."
KEPT = "Gates shall open outwards, away from the quay. Gates shall be painted yellow all round."


def _stored(text: str = PAGE):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE pages (document_id TEXT, page_no INTEGER, text TEXT, needs_ocr INTEGER DEFAULT 0);
        CREATE TABLE page_ocr (document_id TEXT, page_no INTEGER, text TEXT);
        CREATE TABLE chunks (id TEXT, document_id TEXT, page_start INTEGER, page_end INTEGER, text TEXT, ordinal INTEGER);
        CREATE TABLE standard_requirements (id TEXT, chunk_id TEXT, superseded_at TEXT, superseded_by_run TEXT, updated_at TEXT);
        CREATE TABLE review_findings (requirement_id TEXT);
        CREATE TABLE audit_events (at TEXT, actor_user_id TEXT, actor_username TEXT, action TEXT, resource_type TEXT, resource_id TEXT,
                                   outcome TEXT, detail TEXT);
    """)
    conn.execute(
        "INSERT INTO pages (document_id, page_no, text) VALUES ('std', 7, ?)", (text,)
    )
    conn.execute(
        "INSERT INTO pages (document_id, page_no, text) VALUES ('std', 8, 'Hinges shall be of steel.')"
    )
    return conn


def test_the_quote_of_an_approved_reply_may_still_be_sent_after_its_standard_was_read_again():
    conn = _stored()
    assert technical_queries._quote_on_pages(conn, "std", 7, 7, KEPT)
    assert technical_queries._quote_on_pages(
        conn, "std", 7, 7, "6.2 Gates shall be painted yellow all round."
    )
    assert not technical_queries._quote_on_pages(
        conn, "std", 7, 7, KEPT.replace("yellow", "green")
    )
    assert not technical_queries._quote_on_pages(conn, "std", 8, 8, KEPT)


def test_the_page_of_such_a_quote_is_still_told():
    assert technical_queries.quote_span(_stored(), "std", 7, 8, KEPT) == (7, 7)
    assert technical_queries.quote_span(
        _stored(), "std", 7, 8, "Every gate has a lock. Hinges shall be of steel."
    ) == (7, 8)


def test_the_page_that_opens_for_such_a_quote_is_still_the_right_one(monkeypatch):
    conn = _stored()
    monkeypatch.setattr(source_page, "connect", lambda: conn)
    assert source_page.quoted_page("std", 8, KEPT) == 7


@pytest.mark.parametrize(
    "text, chunk", [(KEPT, "new-1"), (KEPT.replace("yellow", "green"), None)]
)
def test_a_rule_whose_sentence_a_number_now_crosses_goes_to_the_passage_it_begins_in(
    text, chunk
):
    conn = _stored()
    conn.execute("INSERT INTO chunks VALUES ('new-0', 'std', 7, 7, 'Yard gates', 0)")
    conn.execute(
        "INSERT INTO chunks VALUES ('new-1', 'std', 7, 7, '6.1 Gates shall open outwards, away from the quay.', 1)"
    )
    conn.execute(
        "INSERT INTO chunks VALUES ('new-2', 'std', 7, 7, '6.2 Gates shall be painted yellow all round.', 2)"
    )
    conn.execute("INSERT INTO standard_requirements (id) VALUES ('rule')")
    old = {
        "id": "rule",
        "chunk_id": "gone",
        "page": 7,
        "requirement_text": text,
        "confirmed_by": None,
        "superseded_at": None,
        "requirement_type": "text",
    }
    counts = orphan_guard.reattach_requirements_after_rechunk(conn, "std", [old])
    row = conn.execute(
        "SELECT chunk_id, superseded_at FROM standard_requirements"
    ).fetchone()
    assert row["chunk_id"] == chunk
    assert (counts["repointed"], counts["superseded"]) == ((1, 0) if chunk else (0, 1))
    assert (row["superseded_at"] is None) is bool(chunk)


@pytest.mark.parametrize("answers, starts", [
    ([("m.", 1.0), ("n.", 1.0), ("0.", 0.98)], ["m.", "n.", "o."]),
    ([("0.", 1.0), ("0", 1.0), ("6.3", 1.0)], [None, None, "6.3"]),
    ([("1.", 1.0), ("m.", 1.0), ("n.", 1.0)], ["l.", "m.", "n."]),  # the list began on the page before
    ([("1.", 1.0), ("j.", 1.0), ("k.", 1.0)], ["i.", "j.", "k."]),
    ([("1.", 1.0), ("2.", 1.0), ("3.", 1.0)], ["1.", "2.", "3."]),
    ([("1.", 1.0), ("a.", 1.0), ("b.", 1.0)], ["1.", "a.", "b."]),
    ([("1", 0.97), ("6.2", 1.0), ("6.3", 1.0)], [None, "6.2", "6.3"]),  # a bar that marks a change reads as 1
    ([("1", 1.0), ("1.1", 1.0), ("2", 1.0)], ["1", "1.1", "2"]),
    ([("h.", 1.0), ("6.4", 1.0), ("1.", 1.0)], ["h.", "6.4", "1."]),  # the list of the clause before is over
    ([("c.", 1.0), ("A.", 1.0), ("B.", 1.0)], ["c.", "A.", "B."]),
])  # fmt: skip
def test_marks_that_look_alike_are_told_by_their_neighbours(
    tmp_path, monkeypatch, answers, starts
):
    path = _page(tmp_path, ["6.1", "6.2", "6.3"])
    _said(monkeypatch, *answers)
    assert _lines(path)[1:] == [
        f"{s} {words}" if s else words
        for s, words in zip(starts, SENTENCES, strict=True)
    ]


def test_a_mark_goes_to_the_first_line_of_its_sentence_though_the_boxes_of_the_lines_overlap():
    """Seen in real papers: boxes 19 points high on lines 12 points apart."""
    texts = ["An existing tank beside the", "pipeline;", "Another tank."]
    boxes = [(120, 100, 400, 119), (119.99, 112, 180, 131), (120, 124, 200, 143)]
    assert number_pictures._beside((84, 106, 96, 118), texts, boxes) == 0
    assert number_pictures._beside((84, 130, 96, 142), texts, boxes) == 2


def test_of_two_columns_the_near_one_is_numbered_and_a_far_one_never():
    assert (
        number_pictures._beside(
            (36, 100, 50, 110),
            ["left", "right"],
            [(80, 99, 200, 111), (320, 99, 500, 111)],
        )
        == 0
    )
    assert (
        number_pictures._beside(
            (36, 100, 50, 110),
            [" ", "right"],
            [(80, 99, 200, 111), (320, 99, 500, 111)],
        )
        is None
    )


def test_two_numbers_before_one_line_are_left_out(tmp_path, monkeypatch):
    path = _page(tmp_path, ["6.1", None, None])
    monkeypatch.setattr(
        number_pictures,
        "_pictures",
        lambda page: [(36, 111, 46, 120), (50, 111, 56, 120)],
    )
    _said(monkeypatch, ("10", 1.0), ("4", 1.0))
    assert _lines(path)[1:] == SENTENCES


@pytest.mark.parametrize(
    "line", ["1.3Engineering of gates", "1)The gates", "a)The gates"]
)
def test_a_number_printed_close_to_its_word_is_not_doubled(tmp_path, monkeypatch, line):
    path = _page(tmp_path, ["6.1", None, None], [line, "Locks.", "Hinges."])
    monkeypatch.setattr(number_pictures, "_read", lambda page, box: ("9.9", 1.0))
    assert _lines(path)[1] == line


@pytest.mark.parametrize("check", [
    ai_requirement_tables.quote_on_page, clause_review.verify_quote, compiled_rule_proof.quote_verified, model_evidence.quote_verified,
    playbooks.quote_in, model_evidence.claim_quote_verified, agent_review_context.quote_on_page,
])  # fmt: skip
def test_every_check_of_a_stored_quote_reads_the_page_both_ways(check):
    assert check(KEPT, PAGE)
    assert check("6.1 Gates shall open outwards, away from the quay.", PAGE)
    assert not check(KEPT.replace("yellow", "green"), PAGE)
    assert not check(
        KEPT, PAGE.replace(number_pictures.MARK, " ")
    )  # a number the paper's own text holds is part of its words


def test_a_kept_finding_and_a_kept_chat_answer_still_name_their_page(monkeypatch):
    conn = _stored()
    monkeypatch.setattr(review_points_service, "connect", lambda: conn)
    scope = type("Scope", (), {"may_read": lambda self, doc: True})()
    assert review_points_service._on_page("std", 7, KEPT, scope)
    assert not review_points_service._on_page("std", 8, KEPT, scope)
    conn.execute("UPDATE pages SET page_no = 9 WHERE page_no = 7")
    assert chat_original_pages._quoted_page(conn, "std", 8, 9, [KEPT]) == (9, False)


@pytest.mark.parametrize("old, new, carried", [
    (["Gates shall open."], "6.1 Gates shall  open.", ["0"]),
    (["6.1 Gates shall open."], "6.1 Gates shall open.", ["0"]),
    (["6.1 Gates shall open.", "7.1 Gates shall open."], "7.1 Gates shall open.", ["1"]),
    (["6.1 Gates shall open.", "Gates shall open."], "6.1 Gates shall open.", ["0"]),
    (["6.1 Gates shall open."], "7.1 Gates shall open.", []),
    (["6.1 Gates shall open."], "6.1 Gates shall close.", []),
    (["316 Stainless steel shall be used."], "304 Stainless steel shall be used.", []),
    (["Stainless steel shall be used."], "304 Stainless steel shall be used.", []),
    (["150 Class flanges shall be used."], "300 Class flanges shall be used.", []),
    (["5.5 mm shall be kept."], "6.5 mm shall be kept.", []),
])  # fmt: skip
def test_a_label_goes_to_the_same_rule_with_its_number_and_to_no_other(old, new, carried):
    gone = {}
    for n, text in enumerate(old):
        words, mark = standards._carry_text(text)
        gone.setdefault((words, words), []).append((str(n), (mark, mark)))
    assert standards._carried_from(gone, new, new) == carried


def test_the_checks_of_a_kept_review_line_read_the_page_both_ways(monkeypatch):
    book = agent_review_pass_guards.Book({7: PAGE})
    assert agent_review_pass_guards.locate(KEPT, book, 7).found
    assert not agent_review_pass_guards.locate(KEPT.replace("yellow", "green"), book, 7).found
    monkeypatch.setattr(agent_review_code_proof, "page_text_of", lambda line: PAGE)
    line = {"field": "Gates", "paper_quote": KEPT}
    assert agent_review_code_proof.paper_ok(line)
    assert not agent_review_code_proof.paper_ok({**line, "paper_quote": KEPT.replace("yellow", "green")})


@pytest.mark.parametrize("chunks, target", [
    (["The following conditions shall cause a trip of the pump.", "The following conditions shall cause a trip of the fan."], "c1"),
    (["The following conditions shall cause a trip of", "The following conditions shall cause a trip of"], None),
])  # fmt: skip
def test_a_rule_goes_to_the_passage_that_holds_most_of_it_and_to_none_when_two_hold_as_much(chunks, target):
    words = "The following conditions shall cause a trip of the fan. Its door shall be locked."
    conn = _stored()
    conn.execute("UPDATE pages SET text = ? WHERE page_no = 7", (words.replace("Its", f"\n6.2{number_pictures.MARK}Its"),))
    folded = {f"c{n}": orphan_guard._fold(text) for n, text in enumerate(chunks)}
    held = [{"id": i, "page_start": 7, "page_end": 7} for i in folded]
    assert orphan_guard._across_a_number(conn, "std", 7, orphan_guard._fold(words), held, folded) == target


def test_a_passage_is_stored_with_a_plain_space():
    conn = _stored()
    sql = "SELECT REPLACE(text, char(8194), ' ') FROM pages WHERE page_no = 7"
    assert conn.execute(sql).fetchone()[0] == PAGE.replace(number_pictures.MARK, " ")
    assert (
        "char(8194)" in inspect.getsource(chunker._load_pages)
        and ord(number_pictures.MARK) == 8194
    )
