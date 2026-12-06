"""The parts of a paper that are not plain text are READ, stored once with place and method, and used by the review (owner,
1 Dec 2026: document understanding; pictures through the MCP connection). Invented values only."""

from __future__ import annotations

import base64
import io
import json
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from app import document_parts as DP
from app import docx_unread, omml_text
from app import part_reading as PR
from app.aim_review import host_queue as Q
from app.aim_review import parts as PARTS
from app.aim_review import unread as U
from app.aim_review.engine import Meter
from app.aim_review.paper import load_paper
from tests import docx_builder as B
from tests.test_aim_method_helpers import _doc, open_aim_db
from tests.test_wp005_unread_parts import FIRST, IMAGE, NOTES, RELS, SECOND

M = "http://schemas.openxmlformats.org/officeDocument/2006/math"


def _eq(inner: str) -> ET.Element:
    return ET.fromstring(f'<m:oMath xmlns:m="{M}">{inner}</m:oMath>')


def _r(text: str) -> str:
    return f"<m:r><m:t>{text}</m:t></m:r>"


def test_an_equation_is_written_as_one_line_with_its_structure():
    frac = f"<m:f><m:num>{_r('Q')}</m:num><m:den>{_r('A')}</m:den></m:f>"
    power = f"<m:sSup><m:e>{_r('d')}</m:e><m:sup>{_r('2')}</m:sup></m:sSup>"
    root = f"<m:rad><m:deg/><m:e>{_r('2gh')}</m:e></m:rad>"
    assert omml_text.line(_eq(_r("v=") + frac)) == "v=(Q)/(A)"
    assert omml_text.line(_eq(_r("A=k") + power)) == "A=kd^(2)"
    assert omml_text.line(_eq(_r("u=") + root)) == "u=sqrt(2gh)"


def test_an_unknown_shape_keeps_its_text_and_a_long_equation_is_kept_whole():
    assert (
        omml_text.line(_eq(f"<m:newThing><m:e>{_r('x+y')}</m:e></m:newThing>")) == "x+y"
    )
    assert omml_text.line(_eq(_r("7" * 3000))) == "7" * 3000


def test_rows_stacks_signs_and_marks_before_a_symbol_are_not_lost_or_run_together():
    rows = f"<m:eqArr><m:e>{_r('a=5')}</m:e><m:e>{_r('10=b')}</m:e></m:eqArr>"
    stack = f"<m:f><m:fPr><m:type m:val='noBar'/></m:fPr><m:num>{_r('n')}</m:num><m:den>{_r('k')}</m:den></m:f>"
    arrow = f"<m:acc><m:accPr><m:chr m:val='>'/></m:accPr><m:e>{_r('v')}</m:e></m:acc>"
    before = f"<m:sPre><m:sub>{_r('6')}</m:sub><m:sup>{_r('14')}</m:sup><m:e>{_r('C')}</m:e></m:sPre>"
    assert omml_text.line(_eq(rows)) == "a=5; 10=b"
    assert omml_text.line(_eq(stack)) == "stack(n; k)"
    assert omml_text.line(_eq(arrow)) == "accent[>](v)"
    assert omml_text.line(_eq(before)) == "_(6)^(14)C"


def _png(size=(120, 80)) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", size, "white").save(out, format="PNG")
    return out.getvalue()


BOX = "<w:r><w:pict><w:txbxContent><w:p><w:r><w:t>Invented words in a box.</w:t></w:r></w:p></w:txbxContent></w:pict></w:r>"
EQUATION = f'<m:oMathPara xmlns:m="{M}"><m:oMath>{_r("F=ma")}</m:oMath></m:oMathPara>'
REF = '<w:r><w:footnoteReference w:id="1"/></w:r>'


def _file(tmp_path, body, notes=None):
    extra = {"word/_rels/document.xml.rels": RELS}
    if notes:
        extra["word/footnotes.xml"] = notes
    path = B.build(tmp_path / "invented.docx", body, extra=extra)
    import zipfile

    with zipfile.ZipFile(path, "a") as zf:
        zf.writestr("word/media/image1.png", _png())
    return path


def test_code_reads_an_equation_a_text_box_and_a_note_from_the_file(tmp_path):
    body = B.para(FIRST, raw=EQUATION) + B.para(SECOND, raw=BOX + REF)
    got = {(p.kind, p.no): p for p in docx_unread.parts(_file(tmp_path, body, NOTES))}
    assert got[("equation", 1)].text == "F=ma"
    assert got[("picture", 1)].text == "Invented words in a box."
    assert (
        got[("footnote", 1)].text == "an invented note body"
        and got[("footnote", 1)].before == SECOND
    )


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


class _Host:
    """A stand-in for the connected Claude app's model: it answers a picture step and records what it was given."""

    engine = "claude_mcp"

    def __init__(self, answer=None, fail=False):
        self.meter, self.asked, self.answer, self.fail = (
            Meter(cap=0.0),
            [],
            answer,
            fail,
        )

    def ask(self, **kw):
        self.asked.append(kw)
        if self.fail:
            raise RuntimeError("refused")
        return self.answer


def _paper(conn, tmp_path, monkeypatch, body, pages, notes=None):
    path = _file(tmp_path, body, notes)
    with conn:
        _doc(conn, "doc_w6", "invented.docx", "CONTRACTOR_SUBMITTAL", pages)
    monkeypatch.setattr(
        U, "_ref", lambda c, pid: {"word": True, "path": path, "pages": len(pages)}
    )
    return load_paper(conn, "doc_w6")


READING = {
    "kind": "table",
    "reading": "Level | Meaning\n1 | invented low",
    "not_understood": "",
}


def test_a_review_on_the_connected_claude_reads_every_part_and_nothing_is_left_unread(
    aim_db, tmp_path, monkeypatch
):
    body = B.para(FIRST, raw=IMAGE) + B.para(SECOND, raw=EQUATION + REF)
    host = _Host(READING)
    paper = PARTS.read(
        aim_db,
        "doc_w6",
        _paper(aim_db, tmp_path, monkeypatch, body, {1: FIRST, 2: SECOND}, NOTES),
        host,
    )
    paper = U.with_unread(aim_db, "doc_w6", paper, load_paper)
    assert paper.unread == [] and paper.unread_checked is True
    # the author's own words (a note) join the page; a picture's reading and an equation's line go to the AI reader only
    assert (
        paper.pages[1] == FIRST
        and paper.pages[2].startswith(SECOND)
        and "an invented note body" in paper.pages[2]
    )
    assert "invented low" not in paper.pages[1] and "F=ma" not in paper.pages[2]
    assert (
        "[picture 1, read from its picture by Claude (through MCP), AI, to be checked]"
        in paper.readings[1]
    )
    assert "[equation 1, read from the file by code]\nF=ma" in paper.readings[2]
    shown = paper.text_with_markers()
    assert PARTS.READINGS_HEAD in shown and "invented low" in shown and "F=ma" in shown
    asked = host.asked[0]
    assert (
        asked["step"] == PR.STEP
        and asked["carries"] == {"doc_w6"}
        and asked["images"][0][:4] == b"\x89PNG"
    )
    rows = {(r["kind"], r["part_no"]): r for r in DP.of(aim_db, "doc_w6")}
    assert (
        rows[("picture", 1)]["method"] == DP.CLAUDE_MCP
        and rows[("picture", 1)]["page_no"] == 1
    )
    assert (
        rows[("equation", 1)]["method"] == DP.FILE
        and rows[("footnote", 1)]["page_no"] == 2
    )


def test_a_note_is_placed_by_its_own_mark_even_when_a_later_part_stands_after_it(
    aim_db, tmp_path, monkeypatch
):
    body = B.para(FIRST, raw=REF) + B.para(SECOND, raw=EQUATION)
    PARTS.read(
        aim_db,
        "doc_w6",
        _paper(aim_db, tmp_path, monkeypatch, body, {1: FIRST, 2: SECOND}, NOTES),
        _Host(READING),
    )
    rows = {(r["kind"], r["part_no"]): r for r in DP.of(aim_db, "doc_w6")}
    assert (
        rows[("footnote", 1)]["page_no"] == 1 and rows[("equation", 1)]["page_no"] == 2
    )


def test_no_code_check_ever_reads_a_number_from_a_reading(
    aim_db, tmp_path, monkeypatch
):
    """A picture's reading laid out like a value row must never become a field code reads (the code checks read `pages`)."""
    from app.aim_review import formulas

    body = B.para(FIRST, raw=IMAGE)
    row = {
        "kind": "form",
        "reading": "Design pressure    10    barg\nMax allowable working pressure    8    barg",
        "not_understood": "",
    }
    paper = PARTS.read(
        aim_db,
        "doc_w6",
        _paper(aim_db, tmp_path, monkeypatch, body, {1: FIRST}),
        _Host(row),
    )
    assert "Design pressure" in paper.readings[1] and paper.pages == {1: FIRST}
    assert formulas.read_fields(paper.pages) == formulas.read_fields({1: FIRST})


def test_a_picture_is_asked_once_for_the_same_file(aim_db, tmp_path, monkeypatch):
    body = B.para(FIRST, raw=IMAGE)
    paper = _paper(aim_db, tmp_path, monkeypatch, body, {1: FIRST})
    first, second = _Host(READING), _Host(READING)
    PARTS.read(aim_db, "doc_w6", paper, first)
    PARTS.read(aim_db, "doc_w6", load_paper(aim_db, "doc_w6"), second)
    assert len(first.asked) == 1 and second.asked == []


def test_a_local_run_reads_what_code_can_and_leaves_the_picture_not_read(
    aim_db, tmp_path, monkeypatch
):
    body = B.para(FIRST, raw=IMAGE) + B.para(SECOND, raw=EQUATION)
    local = _Host(READING)
    local.engine = "local"
    paper = PARTS.read(
        aim_db,
        "doc_w6",
        _paper(aim_db, tmp_path, monkeypatch, body, {1: FIRST, 2: SECOND}),
        local,
    )
    paper = U.with_unread(aim_db, "doc_w6", paper, load_paper)
    assert local.asked == [] and [i["where"] for i in paper.unread] == ["picture 1"]
    assert "F=ma" in paper.readings[2]


def test_a_refused_picture_stays_not_read_and_the_review_goes_on(
    aim_db, tmp_path, monkeypatch
):
    body = B.para(FIRST, raw=IMAGE)
    paper = PARTS.read(
        aim_db,
        "doc_w6",
        _paper(aim_db, tmp_path, monkeypatch, body, {1: FIRST}),
        _Host(fail=True),
    )
    paper = U.with_unread(aim_db, "doc_w6", paper, load_paper)
    assert (
        [i["where"] for i in paper.unread] == ["picture 1"]
        and paper.pages[1] == FIRST
        and paper.readings == {}
    )
    assert DP.of(aim_db, "doc_w6")[0]["state"] == DP.REFUSED


def test_stop_is_honoured_before_each_picture(aim_db, tmp_path, monkeypatch):
    body = B.para(FIRST, raw=IMAGE) + B.para(SECOND, raw=IMAGE)
    host = _Host(READING)
    PARTS.read(
        aim_db,
        "doc_w6",
        _paper(aim_db, tmp_path, monkeypatch, body, {1: FIRST, 2: SECOND}),
        host,
        lambda: len(host.asked) >= 1,
    )
    states = [(r["part_no"], r["state"], r["reason"]) for r in DP.of(aim_db, "doc_w6")]
    assert len(host.asked) == 1 and states == [
        (1, DP.READ, ""),
        (2, DP.REFUSED, "not read: the review was stopped"),
    ]


def test_the_way_back_switch_leaves_the_paper_as_it_was(aim_db, tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "aim_part_reading_enabled", False)
    body = B.para(FIRST, raw=IMAGE) + B.para(SECOND, raw=EQUATION)
    host = _Host(READING)
    paper = PARTS.read(
        aim_db,
        "doc_w6",
        _paper(aim_db, tmp_path, monkeypatch, body, {1: FIRST, 2: SECOND}),
        host,
    )
    assert (
        host.asked == []
        and paper.pages == {1: FIRST, 2: SECOND}
        and DP.of(aim_db, "doc_w6") == []
    )
    assert paper.text_with_markers() == load_paper(aim_db, "doc_w6").text_with_markers()


def _read_paper():
    from app.aim_review.paper import Paper

    paper = Paper(paper_id="doc_w6", pages={1: FIRST})
    paper.read_spans = [
        (
            4,
            "what it is: table\nLevel | Meaning\n1 | invented low and 2 | invented high",
            PARTS.AI_READ,
        )
    ]
    return paper


@pytest.mark.parametrize(
    "quote",
    [
        "1 | invented low",
        "Level | Meaning ... 2 | invented high",
        "level|meaning 1|invented low",
    ],
)
def test_a_quote_that_stands_in_a_reading_gets_its_true_reason_and_is_never_a_verdict(
    quote,
):
    """Code did not find the quote in the paper's own text (so it compared nothing); it stands in a picture's reading. The same
    tolerant match as the quote check itself: an ellipsis and squeezed spaces are found too."""
    line = {"label": "Question", "quote": "", "quote_unverified": quote, "page": None,
            "code": f"paper quote not found by code; {aim_review_marks()}"}  # fmt: skip
    out = PARTS.qualify(line, _read_paper())
    assert out["label"] == "Question" and out["page"] == 4 and out["ask"] == "concern"
    # its true reason replaces "not found". CHANGED by the owner's permanent directive of 6 Dec 2026 ("rules may label a result,
    # never block it"): the hold for the engineer gives way to the label; the reading is kept as the line's quote, labelled
    assert out["code"] == f"{PARTS.AI_READ} (page 4)"
    assert out["quote"].startswith(PARTS.READING_LABEL[PARTS.AI_READ]) and out["quote_unverified"] == ""
    from app import aim_review

    assert not aim_review.held_for_engineer({**out, "code_note": out["code"]})


def aim_review_marks() -> str:
    from app import aim_review

    return aim_review.STATED_NOT_VERIFIED


def test_a_quote_of_the_papers_own_text_and_a_quote_found_nowhere_are_left_alone():
    paper = _read_paper()
    own = {
        "label": "Not met",
        "quote": FIRST[:30],
        "quote_unverified": "",
        "page": 1,
        "code": "",
    }
    lost = {"label": "Question", "quote": "", "quote_unverified": "words that stand nowhere at all", "page": None,
            "code": "paper quote not found by code"}  # fmt: skip
    assert PARTS.qualify(own, paper) == own and PARTS.qualify(lost, paper) == lost


def test_a_reading_always_says_how_it_was_read(aim_db):
    with pytest.raises(ValueError):
        DP.put(aim_db, "d", "picture", 1, method="", state=DP.READ, text="x")
    DP.put(
        aim_db,
        "d",
        "picture",
        1,
        method=DP.CLAUDE_MCP,
        state=DP.NO_TEXT,
        text="must not be kept",
    )
    assert (
        DP.of(aim_db, "d")[0]["text"] == ""
        and DP.as_page_text(DP.of(aim_db, "d")) == {}
    )


def test_a_picture_that_cannot_be_opened_or_is_too_small_is_not_readable():
    assert PR.to_png(b"not an image")[0] is None
    assert PR.to_png(_png((10, 10))) == (None, PR.WHY_SMALL)
    big = PR.to_png(_png((4000, 1000)))[0]
    from PIL import Image

    assert max(Image.open(io.BytesIO(big)).size) == PR.MAX_EDGE_PX


# ------------------------------------------------------------------ the picture travels with its step and never outlives it


def test_a_steps_pictures_are_written_handed_over_as_images_and_removed_with_the_step(
    tmp_path,
):
    root = tmp_path / "mcp_host"
    rid = "0000000000001-0001-abcdef12"
    paths = Q.write_images(root, rid, [_png()])
    Q._write_atomic(
        root / "requests" / f"{rid}.json",
        {"id": rid, "run_id": "r1", "step": PR.STEP, "images": [p.name for p in paths]},
    )
    req = Q.next_request(root)
    assert Q.images_of(root, req) == [_png()]
    assert (
        Q.images_of(root, {"id": rid, "images": ["../x.png", "other.1.png"]}) == []
    )  # only this step's own files
    (root / "requests" / f"{rid}.json").unlink()
    import os
    import time

    old = time.time() - Q.IMAGE_GRACE_SECONDS - 5
    os.utime(paths[0], (old, old))  # a leftover, not a picture written a moment ago
    Q.sweep_images(root)
    assert list((root / "images").iterdir()) == []
    with pytest.raises(ValueError):
        Q.write_images(root, rid, [_png()] * (Q.MAX_IMAGES + 1))


def test_the_server_hands_a_picture_step_over_as_image_content(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import mcp_review_server as S

    server = S.Server(tmp_path)
    monkeypatch.setattr(server, "_sweep", lambda: {"r1"})
    rid = "0000000000002-0001-abcdef12"
    paths = Q.write_images(server.root, rid, [_png()])
    Q._write_atomic(server.root / "requests" / f"{rid}.json", {
        "id": rid, "run_id": "r1", "step": PR.STEP, "instructions": "read it", "material": "", "question": "picture 1",
        "answer_keys": ["kind", "reading"], "images": [p.name for p in paths]})  # fmt: skip
    out = S.handle(server, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                            "params": {"name": "review_next_step", "arguments": {}}})  # fmt: skip
    content = out["result"]["content"]
    said = json.loads(content[0]["text"])
    assert said["pictures"] == 1 and "_images" not in said and said["request_id"] == rid
    assert (
        content[1]["type"] == "image" and base64.b64decode(content[1]["data"]) == _png()
    )
    paths[
        0
    ].unlink()  # a picture that is gone from disk: the step is refused, never handed over without it
    again = S.handle(server, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                              "params": {"name": "review_next_step", "arguments": {}}})  # fmt: skip
    assert again["result"]["isError"] is True
    assert (
        Q.pending(server.root) == []
    )  # and it is ended, so it never blocks the steps behind it


# ------------------------------------------------------------------ the evidence of the reading, page by page (the viewer's route)


def test_the_reading_route_shows_each_page_its_method_and_its_parts(aim_db):
    from fastapi.testclient import TestClient

    from app.main import app

    with aim_db:
        _doc(
            aim_db, "doc_r6", "invented.docx", "CONTRACTOR_SUBMITTAL", {1: FIRST, 2: ""}
        )
        DP.put(
            aim_db,
            "doc_r6",
            "picture",
            1,
            method=DP.CLAUDE_MCP,
            state=DP.READ,
            text="what it is: table\nA | B",
            page_no=1,
            model="m",
        )
        DP.put(
            aim_db,
            "doc_r6",
            "picture",
            2,
            method=DP.FILE,
            state=DP.NOT_READABLE,
            reason=PR.WHY_FORMAT,
            page_no=1,
        )
        DP.put(
            aim_db,
            "doc_r6",
            "footnote",
            1,
            method=DP.FILE,
            state=DP.READ,
            text="an invented note body",
        )
    body = TestClient(app).get("/api/documents/doc_r6/reading").json()
    one, two = body["pages"]
    assert body["total_pages"] == 2 and body["boundary"] == "this document"
    assert one["method"] == "text in the file" and two["method"].startswith("not read")
    assert [(p["kind"], p["number"], p["state"]) for p in one["parts"]] == [
        ("picture", 1, "read"),
        ("picture", 2, "not_readable"),
    ]
    assert (
        "AI, to be checked" in one["parts"][0]["method"]
        and one["parts"][1]["text"] == ""
    )
    assert body["parts_with_no_page"][0]["kind"] == "footnote"
    assert body["part_counts"] == {
        "picture": {"read": 1, "not_readable": 1},
        "footnote": {"read": 1},
    }


def test_the_reading_route_hides_a_document_the_caller_may_not_read(aim_db):
    from fastapi.testclient import TestClient

    from app import access
    from app.main import app

    with aim_db:
        _doc(aim_db, "doc_r6", "invented.docx", "CONTRACTOR_SUBMITTAL", {1: FIRST})
    app.dependency_overrides[access.current_scope] = lambda: access.AccessScope(
        user_id="someone", allowed_document_ids=frozenset()
    )
    try:
        hidden = TestClient(app).get("/api/documents/doc_r6/reading")
        unknown = TestClient(app).get("/api/documents/doc_nothing/reading")
    finally:
        app.dependency_overrides.pop(access.current_scope, None)
    assert hidden.status_code == unknown.status_code == 404


# ------------------------------------------------------------------ a PDF's pages that hold more than their text


def _pdf(tmp_path):
    """Page 1: text only. Page 2: text and a drawn diagram (curves). Page 3: no text, one stored picture."""
    import pymupdf

    path = tmp_path / "invented.pdf"
    pdf = pymupdf.open()
    one = pdf.new_page()
    one.insert_text((72, 100), FIRST)
    two = pdf.new_page()
    two.insert_text((72, 100), SECOND)
    for k in range(60):
        two.draw_circle((300, 400), 20 + k, color=(0, 0, 0))
    three = pdf.new_page()
    three.insert_image(pymupdf.Rect(100, 100, 500, 400), stream=_png((400, 300)))
    pdf.save(str(path))
    pdf.close()
    return path


def _pdf_paper(conn, tmp_path, monkeypatch):
    path = _pdf(tmp_path)
    with conn:
        _doc(
            conn,
            "doc_p6",
            "invented.pdf",
            "CONTRACTOR_SUBMITTAL",
            {1: FIRST, 2: SECOND, 3: ""},
        )
    monkeypatch.setattr(
        U, "_ref", lambda c, pid: {"word": False, "path": path, "pages": 3}
    )
    return path, load_paper(conn, "doc_p6")


def test_code_finds_the_pages_that_hold_more_than_their_text(
    aim_db, tmp_path, monkeypatch
):
    from app.aim_review import figure_pages as F

    path, paper = _pdf_paper(aim_db, tmp_path, monkeypatch)
    assert F.candidates(aim_db, "doc_p6", path, {1: FIRST, 2: SECOND, 3: ""}) == [
        (2, F.DRAWN),
        (3, F.NO_TEXT),
    ]
    assert paper is not None


def test_the_connected_claude_reads_those_pages_and_they_are_no_longer_unread(
    aim_db, tmp_path, monkeypatch
):
    from app.aim_review import figure_pages as F

    _path, paper = _pdf_paper(aim_db, tmp_path, monkeypatch)
    host = _Host(
        {
            "kind": "flow chart or diagram",
            "reading": "Box A -> Box B (invented)",
            "not_understood": "",
        }
    )
    paper = U.with_unread(
        aim_db, "doc_p6", PARTS.read(aim_db, "doc_p6", paper, host), load_paper
    )
    assert [k["prompt"] for k in host.asked] == [
        "This is page 2 of the paper. Read it.",
        "This is page 3 of the paper. Read it.",
    ]
    assert (
        F.HAS_TEXT in host.asked[0]["system"]
        and F.NO_TEXT_NOTE in host.asked[1]["system"]
    )
    assert (
        "[page picture 2, read from its picture by Claude (through MCP), AI, to be checked]"
        in paper.readings[2]
    )
    assert paper.pages[2] == SECOND and 3 not in {
        n for n, t in paper.pages.items() if t
    }  # the author's text is untouched
    assert (
        "=== PAGE 3 ===" in paper.text_with_markers()
        and "Box A -> Box B" in paper.readings[3]
    )
    assert paper.unread == []


def test_a_picture_printed_on_most_pages_is_a_letterhead_not_a_pages_content(
    aim_db, tmp_path
):
    import pymupdf

    from app.aim_review import figure_pages as F

    path, pdf, mark = tmp_path / "letterhead.pdf", pymupdf.open(), _png((400, 300))
    for _n in range(4):
        page = pdf.new_page()
        page.insert_text((72, 500), FIRST)
        page.insert_image(pymupdf.Rect(50, 50, 550, 300), stream=mark)
    pdf.save(str(path))
    pdf.close()
    assert (
        F.candidates(aim_db, "doc_none", path, dict.fromkeys(range(1, 5), FIRST)) == []
    )


def test_a_run_that_reads_no_pictures_names_the_picture_part_as_not_read(
    aim_db, tmp_path, monkeypatch
):
    _path, paper = _pdf_paper(aim_db, tmp_path, monkeypatch)
    local = _Host()
    local.engine = "local"
    paper = U.with_unread(
        aim_db, "doc_p6", PARTS.read(aim_db, "doc_p6", paper, local), load_paper
    )
    assert local.asked == []
    assert [(i["where"], i["why"]) for i in paper.unread] == [
        ("page 3", U.NO_TEXT),
        ("page 2", "figure_part_not_read"),
    ]


def test_the_plan_lists_the_pages_and_pictures_that_will_go_as_images(
    aim_db, tmp_path, monkeypatch
):
    _pdf_paper(aim_db, tmp_path, monkeypatch)
    plan = PARTS.plan_block(aim_db, "doc_p6")
    assert (
        plan["pages"] == [2, 3]
        and "the connected Claude will read as images: 2 (pages 2, 3)"
        in plan["sentence"]
    )


# ------------------------------------------------------------------ a reading is searchable by every feature, with its page


def test_a_stored_reading_is_folded_into_the_pages_the_search_index_is_built_from(
    aim_db,
):
    with aim_db:
        _doc(
            aim_db,
            "doc_s6",
            "invented.docx",
            "CONTRACTOR_SUBMITTAL",
            {1: FIRST, 2: SECOND},
        )
        sha = DP.file_sha(aim_db, "doc_s6")
        DP.put(
            aim_db,
            "doc_s6",
            "picture",
            1,
            method=DP.CLAUDE_MCP,
            state=DP.READ,
            text="what it is: table\nA | B",
            page_no=2,
            file_sha256=sha,
        )
        DP.put(
            aim_db,
            "doc_s6",
            "footnote",
            1,
            method=DP.FILE,
            state=DP.READ,
            text="an invented note body",
            file_sha256=sha,
        )
        DP.put(
            aim_db,
            "doc_s6",
            "picture",
            2,
            method=DP.FILE,
            state=DP.NOT_READABLE,
            reason="x",
            page_no=1,
            file_sha256=sha,
        )
        DP.put(
            aim_db,
            "doc_s6",
            "picture",
            3,
            method=DP.CLAUDE_MCP,
            state=DP.READ,
            text="a reading of an older file",
            page_no=1,
            file_sha256="old",
        )
    before = aim_db.total_changes
    pages = DP.folded(aim_db, "doc_s6", [(1, FIRST), (2, SECOND)])
    assert aim_db.total_changes == before  # read-only: the fold writes nothing
    assert pages[0] == (1, FIRST)  # the reading of an older file is never served
    # an AI's reading of a picture is NOT in the index (the index feeds code that decides a document's type and kind)
    assert (
        pages[1][1].startswith(SECOND)
        and "read from its picture by Claude" not in pages[1][1]
    )
    assert (
        "[footnote 1, read from the file by code]\nan invented note body" in pages[1][1]
    )  # no page found: the last page
    assert DP.folded(aim_db, "doc_other", [(1, FIRST)]) == [(1, FIRST)]


def test_a_ready_paper_with_a_reading_newer_than_its_index_goes_back_to_indexing(
    aim_db,
):
    from app import states

    with aim_db:
        _doc(aim_db, "doc_s6", "invented.docx", "CONTRACTOR_SUBMITTAL", {1: FIRST})
        aim_db.execute(
            "UPDATE documents SET indexed_at = '2026-11-18T00:00:00Z' WHERE id = 'doc_s6'"
        )
    assert DP.request_index(aim_db, "doc_s6") is False  # nothing read: nothing to index
    with aim_db:
        DP.put(
            aim_db,
            "doc_s6",
            "footnote",
            1,
            method=DP.FILE,
            state=DP.READ,
            text="an invented note body",
            page_no=1,
        )
    assert DP.request_index(aim_db, "doc_s6") is True
    assert (
        aim_db.execute("SELECT status FROM documents WHERE id = 'doc_s6'").fetchone()[0]
        == states.CHUNKING
    )
    with aim_db:  # the upload worker indexed it again: nothing newer is left
        aim_db.execute(
            "UPDATE documents SET status = 'ready', indexed_at = '2099-01-01T00:00:00+00:00' WHERE id = 'doc_s6'"
        )
    assert DP.request_index(aim_db, "doc_s6") is False


# ------------------------------------------------------------------ reviewer findings of 1 Dec (each was a real fault)


def test_every_text_box_of_a_drawing_is_read_and_a_deleted_equation_is_not_part_of_the_paper(
    tmp_path,
):
    def box(words: str) -> str:
        return (
            f"<w:txbxContent><w:p><w:r><w:t>{words}</w:t></w:r></w:p></w:txbxContent>"
        )

    chart = f"<w:r><w:pict>{box('Invented step one')}{box('Invented step two')}{box('Invented step one')}</w:pict></w:r>"
    gone = (
        f'<w:del w:id="5" w:author="A" w:date="2026-01-01T00:00:00Z">{EQUATION}</w:del>'
    )
    got = docx_unread.parts(
        _file(tmp_path, B.para(FIRST, raw=chart) + B.para(SECOND, raw=gone))
    )
    assert [(p.kind, p.text) for p in got] == [
        ("picture", "Invented step one\nInvented step two")
    ]


def test_a_busy_picture_is_made_small_enough_for_a_step_and_a_huge_one_is_not_opened(
    monkeypatch,
):
    import os

    from PIL import Image

    noisy = io.BytesIO()
    Image.frombytes("RGB", (1800, 1800), os.urandom(1800 * 1800 * 3)).save(
        noisy, format="PNG"
    )
    png, why = PR.to_png(noisy.getvalue())
    assert why == "" and len(png) <= PR.MAX_PNG_BYTES <= Q.MAX_IMAGE_BYTES
    monkeypatch.setattr(PR, "MAX_PIXELS", 1000)
    assert PR.to_png(_png((120, 80))) == (None, PR.WHY_HUGE)


def test_a_picture_just_written_is_never_swept_before_its_request_arrives(tmp_path):
    import os
    import time

    root = tmp_path / "mcp_host"
    (path,) = Q.write_images(root, "0000000000003-0001-abcdef12", [_png()])
    Q.sweep_images(root)  # the request is not written yet
    assert path.exists()
    old = time.time() - Q.IMAGE_GRACE_SECONDS - 5
    os.utime(path, (old, old))
    Q.sweep_images(root)  # a real leftover is removed
    assert not path.exists()


def test_a_page_that_is_only_a_reading_is_in_the_windows_of_a_long_paper():
    from app.aim_review.paper import Paper, windows

    paper = Paper(paper_id="doc_w6", pages={1: FIRST, 2: SECOND})
    paper.readings = {3: "an invented reading of a scanned page"}
    assert sorted({n for win in windows(paper, None) for n in win}) == [1, 2, 3]
    plain = Paper(paper_id="doc_w6", pages={1: FIRST, 2: SECOND})
    assert sorted({n for win in windows(plain, None) for n in win}) == [1, 2]
