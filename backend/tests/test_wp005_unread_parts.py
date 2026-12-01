"""A part of the paper that was not read is LISTED, told to the AI reader, and never raised as the author's omission (owner rule:
"an unread page is never treated as the contractor's omission"). Invented values only."""

from __future__ import annotations

import pytest

from app import aim_review, docx_unread
from app.aim_review import steps as S
from app.aim_review import unread as U
from app.aim_review.paper import load_paper
from tests import docx_builder as B
from tests.test_aim_method_helpers import _doc, open_aim_db

M = 'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
MC = 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
RELS = (
    '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId7" Type="t" Target="media/image1.png"/>'
    '<Relationship Id="rId8" Type="t" Target="http://example.invalid/x.png" TargetMode="External"/></Relationships>'
)
IMAGE = f'<w:r><w:drawing><a:blip {A} {R} r:embed="rId7"/></w:drawing></w:r>'
LINKED = f'<w:r><w:drawing><a:blip {A} {R} r:link="rId8"/></w:drawing></w:r>'
SHAPE = "<w:r><w:pict/></w:r>"
BOX = "<w:r><w:pict><w:txbxContent><w:p><w:r><w:t>boxed words</w:t></w:r></w:p></w:txbxContent></w:pict></w:r>"
TWICE = (
    f"<w:r><mc:AlternateContent {MC}><mc:Choice><w:drawing/></mc:Choice>"
    "<mc:Fallback><w:pict/></mc:Fallback></mc:AlternateContent></w:r>"
)
EQUATION = (
    f"<m:oMathPara {M}><m:oMath><m:r><m:t>a=b</m:t></m:r></m:oMath></m:oMathPara>"
)
FIRST = "The invented risk ranking of this study is shown in the figure below."
SECOND = "The invented flow relation used for sizing is given by the formula below."
NOTES = (
    f'<?xml version="1.0"?><w:footnotes {B.NS}><w:footnote w:type="separator" w:id="0">{B.para("")}</w:footnote>'
    f'<w:footnote w:id="1">{B.para("an invented note body")}</w:footnote></w:footnotes>'
)
EMPTY_NOTES = (
    f'<?xml version="1.0"?><w:footnotes {B.NS}><w:footnote w:type="separator" w:id="0">{B.para("")}</w:footnote>'
    "</w:footnotes>"
)


def _file(tmp_path, body: str, notes: str | None = None):
    extra = {"word/_rels/document.xml.rels": RELS, "word/media/image1.png": "x"}
    if notes:
        extra["word/footnotes.xml"] = notes
    return B.build(tmp_path / "invented.docx", body, extra=extra)


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


# ------------------------------------------------------------------ the file alone says what it holds that is not read


def test_every_kind_of_part_is_found_in_document_order(tmp_path):
    body = (
        B.para(FIRST, raw=IMAGE)
        + B.para(raw=LINKED)
        + B.para(SECOND, raw=EQUATION)
        + B.para(raw=SHAPE + BOX)
    )
    got = [
        (p.kind, p.no, p.why) for p in docx_unread.parts(_file(tmp_path, body, NOTES))
    ]
    assert got == [
        ("picture", 1, U.PICTURE_NOT_READ),
        ("picture", 2, U.PICTURE_LINKED),
        ("equation", 1, U.EQUATION_NOT_READ),
        ("picture", 3, U.PICTURE_NO_IMAGE),
        ("picture", 4, U.TEXT_BOX_NOT_READ),
        ("footnote", 1, U.NOTE_NOT_READ),
    ]


def test_a_thing_stored_twice_is_counted_once_and_an_empty_notes_part_is_none(tmp_path):
    got = docx_unread.parts(_file(tmp_path, B.para(FIRST, raw=TWICE), EMPTY_NOTES))
    assert [(p.kind, p.no) for p in got] == [("picture", 1)]


def test_a_part_remembers_the_words_before_it(tmp_path):
    body = B.para(FIRST) + B.para(raw=IMAGE) + B.para(SECOND, raw=EQUATION)
    got = docx_unread.parts(_file(tmp_path, body))
    assert [p.before for p in got] == [FIRST, SECOND]


def test_a_file_with_only_text_has_no_unread_part(tmp_path):
    assert (
        docx_unread.parts(_file(tmp_path, B.para(FIRST) + B.table([["a", "b"]]))) == []
    )


# ------------------------------------------------------------------ the review's list, whatever the Word-pages switch says


def _word_paper(conn, tmp_path, monkeypatch, body, pages, notes=None):
    path = _file(tmp_path, body, notes)
    with conn:
        _doc(conn, "doc_w5", "invented.docx", "CONTRACTOR_SUBMITTAL", pages)
    monkeypatch.setattr(
        U, "_ref", lambda c, pid: {"word": True, "path": path, "pages": len(pages)}
    )
    return U.with_unread(conn, "doc_w5", load_paper(conn, "doc_w5"), load_paper)


@pytest.mark.parametrize("switch", [False, True])
def test_a_word_files_unread_parts_are_listed_with_the_switch_off_and_on(
    aim_db, tmp_path, monkeypatch, switch
):
    from app.config import settings

    monkeypatch.setattr(settings, "word_page_markers_enabled", switch)
    body = B.para(FIRST, raw=IMAGE) + B.para(SECOND, raw=EQUATION)
    paper = _word_paper(
        aim_db, tmp_path, monkeypatch, body, {1: FIRST, 2: SECOND}, NOTES
    )
    assert [(i["where"], i["why"]) for i in paper.unread] == [
        ("picture 1", U.PICTURE_NOT_READ),
        ("equation 1", U.EQUATION_NOT_READ),
        ("footnote 1", U.NOTE_NOT_READ),
    ]
    assert [i["page"] for i in paper.unread] == [None if switch else 1, 2, None]
    assert paper.unread_checked is True


def test_the_record_holds_codes_only_and_reads_back(aim_db, tmp_path, monkeypatch):
    body = B.para(FIRST, raw=IMAGE) + B.para(SECOND, raw=EQUATION)
    paper = _word_paper(
        aim_db, tmp_path, monkeypatch, body, {1: FIRST, 2: SECOND}, NOTES
    )
    code = U.read_calls(paper)[-1].code
    assert (
        code
        == "picture 1: picture_not_read; equation 1: equation_not_read; footnote 1: note_not_read"
    )
    back = U.from_calls([{"step": U.STEP, "code": code}])
    assert [b["where"] for b in back] == ["picture 1", "equation 1", "footnote 1"]
    assert (
        back[1]["sentence"]
        == "Equation 1 was not read: " + U.WHY_WORDS[U.EQUATION_NOT_READ] + "."
    )
    assert U.record_state([{"step": U.STEP, "code": code}]) == U.LISTED


def test_the_one_line_summary_names_every_kind():
    items = [
        {"where": "page 7", "why": U.NO_TEXT},
        {"where": "picture 1", "why": U.PICTURE_NOT_READ},
        {"where": "picture 2", "why": U.PICTURE_NO_IMAGE},
        {"where": "equation 1", "why": U.EQUATION_NOT_READ},
        {"where": "footnote 3", "why": U.NOTE_NOT_READ},
    ]
    said = U.summary(items)
    assert "page 7; pictures 1, 2; equation 1; footnote 3." in said


# ------------------------------------------------------------------ the AI reader is told


def _paper(unread, pages=None):
    from app.aim_review.paper import Paper

    paper = Paper(paper_id="doc_w5", pages=pages or {1: FIRST, 2: SECOND})
    paper.unread = unread
    return paper


def test_a_paper_read_in_full_is_given_to_the_reader_exactly_as_before():
    paper = _paper([])
    assert S.paper_block(paper) == S.P.PAPER_HEAD + paper.text_with_markers()
    assert U.block(paper) == ""


def test_the_reader_is_told_each_part_not_read_and_where():
    paper = _paper(
        [
            {"where": "picture 1", "why": U.PICTURE_NOT_READ, "page": 2},
            {"where": "page 5", "why": U.NO_TEXT},
            {"where": "footnote 1", "why": U.NOTE_NOT_READ, "page": None},
        ]
    )
    said = S.paper_block(
        paper, [1]
    )  # one window of a long paper: the whole list is still given
    assert said.startswith(S.P.PAPER_HEAD) and said.endswith(
        paper.text_with_markers([1])
    )
    assert (
        "picture 1 (near page 2)" in said
        and "- page 5:" in said
        and "- footnote 1:" in said
    )
    assert '"unread": true' in said and "WERE NOT READ" in said


# ------------------------------------------------------------------ code holds a point that may sit in a part not read

ITEM = {
    "id": "C1",
    "kind": "statement",
    "clause": "4.1",
    "source": S.HELD,
    "topic": "an invented requirement",
    "book": "b1",
}
BOOKS = {"b1": {"identifier": "INV-STD-1"}}
ONE = [{"where": "picture 1", "why": U.PICTURE_NOT_READ, "page": 2}]


def _line(j, unread):
    return S._decide(ITEM, j, _paper(unread), BOOKS, "")


def _held(line) -> bool:
    return aim_review.held_for_engineer({**line, "code_note": line["code"]})


def test_a_question_the_reader_marks_as_maybe_unread_is_held_for_the_engineer():
    j = {
        "label": "Question",
        "comment": "The ranking is not included.",
        "quote": FIRST[:40],
        "page": 1,
        "unread": True,
    }
    line = _line(j, ONE)
    assert (
        aim_review.MAY_BE_UNREAD in line["code"]
        and line["label"] == "Question"
        and _held(line)
    )


def test_nothing_is_held_on_the_mere_presence_of_an_unread_part():
    """A paper with one small picture keeps its "not stated" questions: only the reader's own mark holds a point."""
    line = _line(
        {"label": "Question", "comment": "The paper does not give the ranking."}, ONE
    )
    assert aim_review.MAY_BE_UNREAD not in line["code"] and not _held(line)


def test_a_finding_whose_quote_code_did_not_find_stays_a_comment():
    j = {
        "label": "Not met",
        "comment": "It breaks the rule.",
        "quote": "words that are on no page at all",
        "unread": True,
    }
    line = _line(j, ONE)
    assert (
        line["label"] == "Question"
        and aim_review.MAY_BE_UNREAD not in line["code"]
        and not _held(line)
    )


def test_an_opinion_the_reader_marks_as_maybe_unread_is_held_too():
    item = {**ITEM, "source": S.KNOWLEDGE}
    j = {
        "label": "AI opinion",
        "comment": "The paper does not show it.",
        "quote": FIRST[:40],
        "page": 1,
        "unread": True,
    }
    line = S._decide(item, j, _paper(ONE), BOOKS, "")
    assert (
        line["label"] == "AI opinion"
        and aim_review.MAY_BE_UNREAD in line["code"]
        and _held(line)
    )
    assert not _held(S._decide(item, {**j, "unread": False}, _paper(ONE), BOOKS, ""))


def test_the_held_mark_survives_the_cut_for_a_viewer_who_may_not_open_the_book():
    from app import aim_review_view as V

    for mark in (aim_review.MAY_BE_UNREAD, aim_review.STATED_NOT_VERIFIED):
        assert V._state_words(f"paper quote not found by code; {mark}") == mark


def test_the_same_point_is_not_held_on_a_paper_read_in_full():
    marked = {
        "label": "Question",
        "comment": "x",
        "quote": FIRST[:40],
        "page": 1,
        "unread": True,
    }
    line = _line(marked, [])
    assert aim_review.MAY_BE_UNREAD not in line["code"] and not _held(line)


def test_a_question_on_words_the_paper_states_is_not_held():
    line = _line(
        {
            "label": "Question",
            "comment": "Please confirm.",
            "quote": FIRST[:40],
            "page": 1,
            "ask": "concern",
        },
        ONE,
    )
    assert aim_review.MAY_BE_UNREAD not in line["code"] and not _held(line)


def test_a_value_left_open_by_the_vendor_stays_a_comment():
    j = {
        "label": "Question",
        "comment": "Please state it.",
        "quote": "",
        "deferred": True,
        "unread": True,
    }
    line = _line(j, ONE)
    assert not _held(line)


def test_a_finding_on_stated_words_is_never_held_by_the_mark():
    paper_words = "The invented design margin is ten percent of the stated set value."
    j = {
        "label": "Not met",
        "comment": "It breaks the rule.",
        "quote": paper_words,
        "page": 1,
        "unread": True,
    }
    line = S._decide(ITEM, j, _paper(ONE, {1: paper_words}), BOOKS, "")
    assert line["label"] == "Not met" and aim_review.MAY_BE_UNREAD not in line["code"]


def test_the_older_word_test_shape_still_reads_a_stored_reading(
    aim_db, tmp_path, monkeypatch
):
    """With the switch on, a picture whose reading is stored is read: it is not listed."""
    from app import word_pictures
    from app.config import settings

    monkeypatch.setattr(settings, "word_page_markers_enabled", True)
    monkeypatch.setattr(word_pictures, "_sha256", lambda path: "sha")
    aim_db.execute(
        "CREATE TABLE IF NOT EXISTS word_picture_readings (file_sha256 TEXT, picture_no INT, status TEXT)"
    )
    aim_db.execute(
        "INSERT INTO word_picture_readings VALUES ('sha', 1, ?)",
        (word_pictures.STATUS_READ,),
    )
    body = B.para(FIRST, raw=IMAGE) + B.para(SECOND, raw=IMAGE)
    paper = _word_paper(aim_db, tmp_path, monkeypatch, body, {1: FIRST, 2: SECOND})
    assert [i["where"] for i in paper.unread] == ["picture 2"]


def test_a_long_list_is_cut_in_the_notice_with_a_mark_and_kept_whole_in_the_record():
    many = [
        {"where": f"picture {n}", "why": U.PICTURE_NO_IMAGE, "page": None}
        for n in range(1, 501)
    ]
    paper = _paper(many)
    said = U.block(paper)
    assert (
        said.count("\n- picture ") == U.BLOCK_LINES
        and "- and 440 more parts that were not read" in said
    )
    assert U.read_calls(paper)[-1].code.count("picture ") == 500


def test_a_notes_part_that_cannot_be_read_is_a_note_not_read_and_the_pictures_stay_listed(
    tmp_path,
):
    got = docx_unread.parts(_file(tmp_path, B.para(FIRST, raw=IMAGE), "<w:footnotes"))
    assert [(p.kind, p.why) for p in got] == [
        ("picture", U.PICTURE_NOT_READ),
        ("footnote", U.NOTE_NOT_READ),
    ]


def test_a_file_that_cannot_be_opened_is_not_checked_and_never_all_read(
    aim_db, tmp_path, monkeypatch
):
    bad = tmp_path / "invented.docx"
    bad.write_bytes(b"not a zip file at all")
    with aim_db:
        _doc(aim_db, "doc_w5", "invented.docx", "CONTRACTOR_SUBMITTAL", {1: FIRST})
    monkeypatch.setattr(
        U, "_ref", lambda c, pid: {"word": True, "path": bad, "pages": 1}
    )
    paper = U.with_unread(aim_db, "doc_w5", load_paper(aim_db, "doc_w5"), load_paper)
    code = U.read_calls(paper)[-1].code
    assert paper.unread_checked is False and code == U.NOT_CHECKED
    assert U.record_state([{"step": U.STEP, "code": code}]) == U.NOT_RECORDED


def test_with_the_switch_on_a_picture_has_the_number_the_uploads_walk_gave_it(
    aim_db, tmp_path, monkeypatch
):
    """A picture in a table row kept inside a content control is not walked at upload: the picture after it is "picture 1"
    there, and a stored reading of picture 1 is that one's. The reading must hide exactly one picture, the walked one."""
    from app import docx_reader, word_pictures
    from app.config import settings

    monkeypatch.setattr(settings, "word_page_markers_enabled", True)
    monkeypatch.setattr(word_pictures, "_sha256", lambda path: "sha")
    aim_db.execute(
        "CREATE TABLE IF NOT EXISTS word_picture_readings (file_sha256 TEXT, picture_no INT, status TEXT)"
    )
    aim_db.execute(
        "INSERT INTO word_picture_readings VALUES ('sha', 1, ?)",
        (word_pictures.STATUS_READ,),
    )
    row = f"<w:sdt><w:sdtContent><w:tr><w:tc>{B.para(FIRST, raw=IMAGE)}</w:tc></w:tr></w:sdtContent></w:sdt>"
    body = (
        f"<w:tbl>{row}</w:tbl>"
        + B.para(SECOND, raw=IMAGE)
        + B.para("More invented words follow here.", raw=IMAGE)
    )
    paper = _word_paper(aim_db, tmp_path, monkeypatch, body, {1: FIRST, 2: SECOND})
    walked = [
        p.no
        for p in docx_reader.read_structure(
            tmp_path / "invented.docx", picture_readings={}
        ).pictures
    ]
    listed = [i["where"] for i in paper.unread]
    assert listed == [f"picture {n}" for n in walked if n != 1] and len(walked) >= 2


def test_the_summary_keeps_its_older_words_for_pages_and_pictures_only():
    assert U.summary([{"where": "page 7", "why": U.NO_TEXT}]).startswith(
        "Not read (no text and no picture reading"
    )
    assert (
        U.summary([{"where": "equation 1", "why": U.EQUATION_NOT_READ}])
        == "Not read: equation 1."
    )
