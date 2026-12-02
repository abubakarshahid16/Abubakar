"""A picture the review's reader lane stored as "not readable" for its FORMAT (an old vector or old-format image) is tried again once
when the converter state changes (2 Dec 2026: the live HAZOP/SIL procedure's EMF picture kept its 1 Dec "cannot be opened" after
LibreOffice was installed, because the lane treated every stored "not readable" as final). Any other stored result stays final, and a
failure under the CURRENT converter is not retried on every review. Invented pictures only."""

from __future__ import annotations

import io

from PIL import Image

from app import db, vector_convert
from app import document_parts as DP
from app import part_reading as PR
from tests.test_h1_emf_convert import _fake_converter
from tests.test_h1_emf_wmf_pictures import (  # noqa: F401 - fixture
    _word_with_vectors,
    temp_storage,
)

PARTS = [{"kind": "picture", "no": 2, "page": 1, "target": "word/media/b.emf"}]


def _png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (400, 300), "white").save(out, "PNG")
    return out.getvalue()


def _ask(seen):
    def ask(png, name):
        seen.append(name)
        return {
            "kind": "other",
            "reading": "a valve tag",
            "not_understood": "",
        }, "model-x"

    return ask


def test_an_old_format_failure_is_read_again_once_a_converter_is_there(
    tmp_path, monkeypatch
):
    path = _word_with_vectors(tmp_path)
    conn = db.connect()
    with conn:  # what the lane stored before any converter existed (no converter state recorded)
        DP.put(
            conn,
            "doc_r",
            "picture",
            2,
            method=DP.FILE,
            state=DP.NOT_READABLE,
            text="",
            page_no=1,
            model="",
            reason=PR.WHY_FORMAT,
        )
    _fake_converter(monkeypatch)
    monkeypatch.setattr(vector_convert, "to_png", lambda data, kind="emf": (_png(), ""))
    seen = []
    counts = PR.read_pictures(conn, "doc_r", path, PARTS, _ask(seen), method=DP.FILE)
    assert seen == ["picture 2"] and counts.get(DP.READ) == 1
    row = DP.state_of(DP.of(conn, "doc_r"))[("picture", 2)]
    assert row["state"] == DP.READ and vector_convert.CONVERTED_NOTE in row["model"]


def test_a_failure_under_the_current_converter_is_not_retried_on_every_review(
    tmp_path, monkeypatch
):
    path = _word_with_vectors(tmp_path)
    _fake_converter(monkeypatch)
    monkeypatch.setattr(
        vector_convert,
        "to_png",
        lambda data, kind="emf": (None, vector_convert.WHY_FAILED),
    )
    conn = db.connect()
    seen = []
    PR.read_pictures(conn, "doc_f", path, PARTS, _ask(seen), method=DP.FILE)
    row = DP.state_of(DP.of(conn, "doc_f"))[("picture", 2)]
    assert (
        row["state"] == DP.NOT_READABLE and row["model"] == vector_convert.version_tag()
    )
    calls = []
    monkeypatch.setattr(
        vector_convert,
        "to_png",
        lambda data, kind="emf": (calls.append(1), (None, vector_convert.WHY_FAILED))[
            1
        ],
    )
    PR.read_pictures(conn, "doc_f", path, PARTS, _ask(seen), method=DP.FILE)
    assert (
        calls == [] and seen == []
    )  # same converter state: final, not converted again


def test_a_reading_or_another_reason_stays_final(tmp_path, monkeypatch):
    path = _word_with_vectors(tmp_path)
    conn = db.connect()
    with conn:
        DP.put(
            conn,
            "doc_k",
            "picture",
            2,
            method=DP.FILE,
            state=DP.NOT_READABLE,
            text="",
            page_no=1,
            model="",
            reason="too small to read",
        )
        DP.put(
            conn,
            "doc_k2",
            "picture",
            2,
            method=DP.FILE,
            state=DP.READ,
            text="a reading",
            page_no=1,
            model="m",
            reason="",
        )
    _fake_converter(monkeypatch)
    monkeypatch.setattr(
        vector_convert, "to_png", lambda data, kind="emf": (_png(), "")
    )  # a retry WOULD reach the reader
    seen = []
    PR.read_pictures(conn, "doc_k", path, PARTS, _ask(seen), method=DP.FILE)
    PR.read_pictures(conn, "doc_k2", path, PARTS, _ask(seen), method=DP.FILE)
    assert seen == []


def test_with_no_converter_a_format_failure_is_tried_once_then_settles(
    tmp_path, monkeypatch
):
    path = _word_with_vectors(tmp_path)
    monkeypatch.setattr(vector_convert, "converter_path", lambda: None)
    conn = db.connect()
    with conn:  # stored before any converter state was recorded
        DP.put(
            conn,
            "doc_n",
            "picture",
            2,
            method=DP.FILE,
            state=DP.NOT_READABLE,
            text="",
            page_no=1,
            model="",
            reason=PR.WHY_FORMAT,
        )
    seen = []
    PR.read_pictures(conn, "doc_n", path, PARTS, _ask(seen), method=DP.FILE)
    row = DP.state_of(DP.of(conn, "doc_n"))[("picture", 2)]
    assert (
        row["state"] == DP.NOT_READABLE and row["model"] == vector_convert.version_tag()
    )
    calls = []
    monkeypatch.setattr(
        vector_convert,
        "to_png",
        lambda data, kind="emf": (
            calls.append(1),
            (None, vector_convert.WHY_NO_CONVERTER),
        )[1],
    )
    PR.read_pictures(conn, "doc_n", path, PARTS, _ask(seen), method=DP.FILE)
    assert (
        calls == [] and seen == []
    )  # settled: the same (absent) converter is not asked again
