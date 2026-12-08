"""P&ID item 4, the AI decides (owner's direction for the next release): code's drawing facts go to the focused review's writer and
checking engineer with the other papers on the list shown (`aim_review.listed_papers`); the AI judges each fact and writes a
comment only for one that matters; code checks what it wrote and only flags; a fact the AI judged is never repeated by code; a
drawing not on the list is never sent. Invented papers, tags and values only; a fake model with scripted answers; no socket."""

from __future__ import annotations

import json
import re

import pytest

from app import aim_review, review_shown, tag_cross
from app import pid_reading as R
from app.aim_review import engine as E
from app.aim_review import focused as FOC
from app.aim_review import listed_papers as LP
from app.config import settings
from tests.test_aim_method_helpers import (
    BOOK_A,
    BOOK_B,
    MemoryStore,
    _doc,
    _hex,
    open_aim_db,
)

DS = "doc_zq_ds9001"  # the paper under review: an invented pump datasheet
PID = "doc_zq_pid100"  # an invented P&ID on the list
PID_OFF = "doc_zq_pid200"  # an invented P&ID held but NOT on the list
BOOKS = frozenset({BOOK_A, BOOK_B})
Q_TAG = "Tag No.: ZQ-P-9001 A/B"
Q_SIZE = "Suction size 4 in"
DS_PAGES = {
    1: f"INVENTED PUMP DATA SHEET\n{Q_TAG}\nService: invented water\n{Q_SIZE}\n"
}
PID_PAGES = {1: "INVENTED P&ID ZQ-PID-100\nZQ-P-9001A pump\nZQ-P-9001C spare pump\n"}
_SURE = {"box": [0, 0, 1, 1], "confidence": R.READ, "source": R.FROM_PICTURE}


@pytest.fixture
def world(tmp_path, monkeypatch):
    gen = open_aim_db(tmp_path, monkeypatch)
    conn = next(gen)
    monkeypatch.setattr(settings, "aim_focused_review_enabled", True, raising=False)
    monkeypatch.setattr(settings, "aim_listed_papers_enabled", True, raising=False)
    monkeypatch.setattr(settings, "pid_tag_cross_enabled", True, raising=False)
    with conn:
        _doc(conn, DS, "zq-ds-9001.pdf", "CONTRACTOR_SUBMITTAL", DS_PAGES)
        _doc(conn, PID, "zq-pid-100.pdf", "SUPPORTING_DOCUMENT", PID_PAGES)
        _doc(
            conn,
            PID_OFF,
            "zq-pid-200.pdf",
            "SUPPORTING_DOCUMENT",
            {1: "INVENTED P&ID ZQ-PID-200\nZQ-P-9001A\n"},
        )
        conn.execute(
            "UPDATE document_classification SET doc_class = 'DATASHEET' WHERE document_id = ?",
            (DS,),
        )
        for d, num in ((PID, "ZQ-PID-100"), (PID_OFF, "ZQ-PID-200")):
            conn.execute(
                "UPDATE document_classification SET doc_class = 'P&ID', document_number = ?, revision = 'B' WHERE document_id = ?",
                (num, d),
            )
    R._put(conn, PID, 1, _hex(PID), R.DONE, "picture", "m", "", {
        "equipment": [{"tag": t, "kind": "pump", "page": 1, **_SURE} for t in ("ZQ-P-9001A", "ZQ-P-9001C")],
        "valves": [], "instruments": [], "lines": [], "connections": []})  # fmt: skip
    R._put(conn, PID_OFF, 1, _hex(PID_OFF), R.DONE, "picture", "m", "", {
        "equipment": [{"tag": "ZQ-P-9001A", "kind": "pump", "page": 1, **_SURE}],
        "valves": [], "instruments": [], "lines": [], "connections": []})  # fmt: skip
    yield conn
    try:
        next(gen)
    except StopIteration:
        pass


def _shown(conn, run_id: str, ids) -> None:
    review_shown.ensure_schema(conn)
    with conn:
        review_shown.record_in(conn, run_id, [DS, *sorted(ids)], "2031-01-05T00:00:00Z")


#: The AI judges F2 (ZQ-P-9001C, read by the code as left out) a spare outside this sheet: no comment. It keeps F1 (ZQ-P-9001B).
ACCEPT_F1 = {
    "severity": "should fix", "finding": "ZQ-P-9001B is not shown on ZQ-PID-100 rev B; please confirm the train exists.",
    "field": "equipment tag", "page": 1, "quote": Q_TAG, "basis": {"type": "engineering knowledge"},
    "action": "Confirm the tag.", "other": {"paper": "O1", "page": 1, "quote": "ZQ-P-9001A pump", "fact": "F1"},
}  # fmt: skip


def _run(conn, run_id: str, allowed, writer):
    model = E.FakeModel(kind="datasheet", subject_key="test_item", answers={
        FOC.STEP_WRITE: {"comments": writer}, FOC.STEP_CHECK: {"add": [], "challenge": []}})  # fmt: skip
    r = aim_review.run(conn, run_id=run_id, paper_id=DS, allowed_books=frozenset(allowed), store=MemoryStore(), max_usd=5.0,
                       model=model)  # fmt: skip
    return r, model


def _sent(model) -> str:
    return "\n".join(c["prompt"] + c["cached_text"] for c in model.asked)


def _ai(r) -> list[dict]:
    return [ln for ln in r.lines if re.match(r"^[WE]\d{3}$", ln["item_id"])]


def test_the_ai_gets_the_facts_rejects_one_and_no_comment_appears_for_it(world):
    _shown(world, "run_pf_1", BOOKS | {PID})
    r, model = _run(world, "run_pf_1", BOOKS | {PID}, [ACCEPT_F1])
    assert r.status == "done", r.stop_reason
    sent = _sent(model)
    assert "DRAWING FACTS FOUND BY CODE" in sent and "O1 = ZQ-PID-100 rev B" in sent
    assert "F1: ZQ-P-9001B" in sent and "F2: ZQ-PID-100 rev B shows ZQ-P-9001C" in sent
    assert (
        "ZQ-PID-200" not in sent
        and "1 more drawing(s) share these tags but were not on the list" in sent
    )  # counted, not sent
    lines = _ai(r)
    assert (
        len(lines) == 1 and "ZQ-P-9001B" in lines[0]["comment"]
    )  # the AI's own comment, its own label
    assert not any(
        "ZQ-P-9001C" in ln["comment"] for ln in r.lines
    )  # F2 rejected by the AI: no comment anywhere
    assert "F1 values checked by code against its fact" in lines[0]["code_note"]
    judged = [c for c in r.calls if c["step"] == tag_cross.FACTS_STEP]
    keys = {
        f["key"] for f in tag_cross.drawing_facts(world, DS, frozenset({DS, PID})).facts
    }
    assert (
        len(judged) == 1
        and set(judged[0]["note"].split(",")) == keys
        and len(keys) == 2
    )
    # the facts on the drawing the AI judged are not repeated by code; the one on the drawing not sent is disclosed, not judged
    (later,) = tag_cross.drawing_lines(
        world, DS, frozenset({DS, PID}), 0, r.calls
    )  # only the closed drawing is said, by count
    assert (
        "not judged" not in later["comment"]
        and "1 more drawing with these tags is closed to you" in later["comment"]
    )
    assert "ZQ-P-9001B" not in later["comment"] and "ZQ-PID-200" not in json.dumps(
        later
    )
    off_list = tag_cross.drawing_lines(
        world, DS, frozenset({DS, PID, PID_OFF}), 0, r.calls
    )
    assert (
        len(off_list) == 1
        and "not judged by the AI" in off_list[0]["comment"]
        and "ZQ-PID-200" in off_list[0]["comment"]
    )


def test_a_value_or_revision_the_ai_gets_wrong_is_flagged_never_changed(world):
    wrong = {
        **ACCEPT_F1,
        "finding": "ZQ-P-9001D is not shown on the drawing.",
        "other": {**ACCEPT_F1["other"], "fact": "F1"},
    }
    _shown(world, "run_pf_2", BOOKS | {PID})
    r, _m = _run(world, "run_pf_2", BOOKS | {PID}, [wrong])
    (line,) = _ai(r)
    assert line["comment"].startswith(
        "ZQ-P-9001D is not shown on the drawing."
    )  # never rewritten
    assert (
        "F1 a value or tag stated is not code's fact, to be checked"
        in line["code_note"]
    )
    assert (
        "the comment does not name the drawing's revision, to be checked"
        in line["code_note"]
    )


def test_on_the_local_model_no_fact_is_sent_and_code_discloses_them(world, monkeypatch):
    monkeypatch.setattr(LP, "_lane", lambda: "local")
    _shown(world, "run_pf_3", BOOKS | {PID})
    r, model = _run(world, "run_pf_3", BOOKS | {PID}, [])
    assert "DRAWING FACTS FOUND BY CODE" not in _sent(model)
    assert not [c for c in r.calls if c["step"] == tag_cross.FACTS_STEP]
    (line,) = tag_cross.drawing_lines(world, DS, frozenset({DS, PID}), 0, r.calls)
    assert line["comment"].startswith(
        "Please check them against the drawings. Drawing check: 2 differences found by code, not judged by the AI."
    )
    assert line["label"] == "Question" and line["item_id"] == tag_cross.ITEM_ID_DRAWING


def test_a_drawing_not_on_the_list_is_never_sent(world):
    _shown(world, "run_pf_4", BOOKS)
    _r, model = _run(world, "run_pf_4", BOOKS, [])
    sent = _sent(model)
    assert (
        "DRAWING FACTS FOUND BY CODE" not in sent
        and "ZQ-PID-100" not in sent
        and "ZQ-PID-200" not in sent
    )


def _requests(model):
    return [
        (c["step"], c["prompt"], c["cached_text"], sorted(c["carries"]))
        for c in model.asked
    ]


def test_switch_off_every_request_is_byte_for_byte_a_run_with_no_facts(
    world, monkeypatch
):
    _shown(world, "run_pf_5", BOOKS | {PID})
    _r1, m1 = _run(world, "run_pf_5", BOOKS | {PID}, [])
    assert "DRAWING FACTS FOUND BY CODE" in _sent(m1) and tag_cross.SHAPE_FACT in _sent(
        m1
    )
    monkeypatch.setattr(settings, "pid_tag_cross_enabled", False, raising=False)
    _shown(world, "run_pf_6", BOOKS | {PID})
    _r2, off = _run(world, "run_pf_6", BOOKS | {PID}, [])
    monkeypatch.setattr(settings, "pid_tag_cross_enabled", True, raising=False)
    monkeypatch.setattr(
        tag_cross, "drawing_facts", lambda *_a, **_k: tag_cross.DrawingFacts(DS)
    )
    _shown(world, "run_pf_7", BOOKS | {PID})
    _r3, none = _run(world, "run_pf_7", BOOKS | {PID}, [])
    assert _requests(off) == _requests(
        none
    )  # every request, byte for byte, as a run where code found no fact
    assert tag_cross.SHAPE_FACT not in _sent(
        off
    ) and "DRAWING FACTS FOUND BY CODE" not in _sent(off)


def test_an_unreadable_writer_answer_leaves_its_facts_not_judged(world):
    _shown(world, "run_pf_8", BOOKS | {PID})
    model = E.FakeModel(kind="datasheet", subject_key="test_item", answers={
        FOC.STEP_WRITE: {"comments": "not a list"}, FOC.STEP_CHECK: {"add": [], "challenge": []}})  # fmt: skip
    r = aim_review.run(world, run_id="run_pf_8", paper_id=DS, allowed_books=frozenset(BOOKS | {PID}), store=MemoryStore(),
                       max_usd=5.0, model=model)  # fmt: skip
    assert any(c["step"] == FOC.STEP_WRITE and not c.get("ok", True) for c in r.calls)
    assert not [c for c in r.calls if c["step"] == tag_cross.FACTS_STEP]
    (line,) = tag_cross.drawing_lines(world, DS, frozenset({DS, PID}), 0, r.calls)
    assert (
        "Drawing check: 2 differences found by code, not judged by the AI."
        in line["comment"]
    )
