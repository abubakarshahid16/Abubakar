"""An EMF/WMF picture is turned into a PNG by LibreOffice when it is there, and read like any picture; with no converter, a failure
or a time-out it keeps "picture not readable: EMF/WMF" with the reason. A fake converter stands in for the program; one test runs
the real one only when it is installed. Invented pictures only."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from app import db, vector_convert, word_pictures
from app import document_parts as DP
from app import part_reading as PR
from tests.test_h1_emf_wmf_pictures import _emf, _png, _word_with_vectors, temp_storage  # noqa: F401 - fixture
from tests.test_word_page_markers import _stub_engine


REAL_CONVERTER_PATH = vector_convert.converter_path  # the fixture hides the converter; two tests need the real finder


def _fake_converter(monkeypatch, behaviour="ok"):
    calls = []
    monkeypatch.setattr(vector_convert, "converter_path", lambda: "/fake/soffice")

    def run(argv, **kw):
        calls.append((argv, kw))
        if behaviour == "timeout":
            raise subprocess.TimeoutExpired(argv, kw["timeout"])
        if behaviour == "fail":
            raise subprocess.CalledProcessError(1, argv)
        if behaviour == "empty":
            return subprocess.CompletedProcess(argv, 0)
        out = Path(argv[argv.index("--outdir") + 1])
        (out / "picture.png").write_bytes(_png())
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(vector_convert.subprocess, "run", run)
    return calls


def test_the_conversion_is_an_argv_list_in_a_private_folder_with_a_time_limit_and_nothing_is_left(monkeypatch):
    calls = _fake_converter(monkeypatch)
    png, why = vector_convert.to_png(_emf(), "emf")
    assert png.startswith(b"\x89PNG") and why == ""
    (argv, kw), = calls
    assert isinstance(argv, list) and argv[0] == "/fake/soffice" and "--headless" in argv and "--convert-to" in argv
    assert kw["timeout"] == vector_convert.TIMEOUT_S and not kw.get("shell")
    folder = Path(argv[-1]).parent
    assert not folder.exists()  # the private folder is removed


@pytest.mark.parametrize(
    "behaviour,why",
    [("fail", vector_convert.WHY_FAILED), ("timeout", vector_convert.WHY_TIMEOUT), ("empty", vector_convert.WHY_FAILED)],
)
def test_a_failed_or_timed_out_conversion_says_why(monkeypatch, behaviour, why):
    _fake_converter(monkeypatch, behaviour)
    assert vector_convert.to_png(_emf()) == (None, why)


def test_no_converter_says_so(monkeypatch):
    monkeypatch.setattr(vector_convert, "converter_path", lambda: None)
    assert vector_convert.to_png(_emf()) == (None, vector_convert.WHY_NO_CONVERTER)


def test_the_converter_is_found_by_the_setting_then_the_path(monkeypatch, tmp_path):
    from app.config import settings

    monkeypatch.setattr(vector_convert, "converter_path", REAL_CONVERTER_PATH)
    fake = tmp_path / "soffice"
    fake.write_text("")
    monkeypatch.setattr(settings, "soffice_path", str(fake))
    assert vector_convert.converter_path() == str(fake)
    monkeypatch.setattr(settings, "soffice_path", "")
    monkeypatch.setattr(vector_convert.shutil, "which", lambda _n: str(fake))
    assert vector_convert.converter_path() == str(fake)


def test_a_converted_picture_goes_to_the_engine_like_any_picture_and_says_it_was_converted(tmp_path, monkeypatch):
    _fake_converter(monkeypatch)
    path = _word_with_vectors(tmp_path)
    asked = _stub_engine(monkeypatch, {1: "Tank label", 2: "Valve tag", 3: "Pump tag"})
    result = word_pictures.read_document(path)
    assert asked == [1, 2, 3]
    assert result == {"asked": 3, "not_readable": 0, "emf_wmf_converted": 2}
    stored = word_pictures.stored_readings(path)
    assert (stored[2].text, stored[3].text) == ("Valve tag", "Pump tag")
    engines = {
        r["picture_no"]: r["engine"]
        for r in db.connect().execute("SELECT picture_no, engine FROM word_picture_readings")
    }
    assert vector_convert.CONVERTED_NOTE in engines[2] and vector_convert.CONVERTED_NOTE not in engines[1]


@pytest.mark.parametrize("behaviour,why", [("fail", vector_convert.WHY_FAILED), ("timeout", vector_convert.WHY_TIMEOUT)])
def test_a_failed_conversion_leaves_the_picture_not_readable_with_the_reason_and_counted(tmp_path, monkeypatch, behaviour, why):
    _fake_converter(monkeypatch, behaviour)
    path = _word_with_vectors(tmp_path)
    _stub_engine(monkeypatch, {1: "Tank label"})
    result = word_pictures.read_document(path)
    assert result == {"asked": 1, "not_readable": 2, "emf_wmf_not_readable": 2}
    stored = word_pictures.stored_readings(path)
    assert stored[2].text == "" and stored[2].reason == why


def test_a_picture_said_not_readable_for_want_of_a_converter_is_asked_again_when_one_is_there(tmp_path, monkeypatch):
    monkeypatch.setattr(vector_convert, "converter_path", lambda: None)
    path = _word_with_vectors(tmp_path)
    _stub_engine(monkeypatch, {1: "Tank label", 2: "Valve tag", 3: "Pump tag"})
    assert word_pictures.read_document(path)["emf_wmf_not_readable"] == 2
    _fake_converter(monkeypatch)
    again = word_pictures.read_document(path)
    assert again["emf_wmf_converted"] == 2
    assert word_pictures.stored_readings(path)[2].text == "Valve tag"


def test_the_reader_lane_reads_the_converted_picture_and_records_the_conversion(tmp_path, monkeypatch):
    import io
    import zipfile

    from PIL import Image

    _fake_converter(monkeypatch)
    big = io.BytesIO()
    Image.new("RGB", (400, 300), "white").save(big, "PNG")
    monkeypatch.setattr(vector_convert, "to_png", lambda data, kind="emf": (big.getvalue(), ""))
    path = _word_with_vectors(tmp_path)
    parts = [{"kind": "picture", "no": 2, "page": 1, "target": "word/media/b.emf"}]
    seen = []

    def ask(png, name):
        seen.append(png[:4])
        return {"kind": "other", "reading": "a valve tag", "not_understood": ""}, "model-x"

    conn = db.connect()
    counts = PR.read_pictures(conn, "doc_h1c", path, parts, ask, method=DP.FILE)
    assert seen == [b"\x89PNG"] and counts.get(DP.READ) == 1
    row = DP.of(conn, "doc_h1c")[0]
    assert row["state"] == DP.READ and vector_convert.CONVERTED_NOTE in row["model"]


@pytest.mark.skipif(REAL_CONVERTER_PATH() is None, reason="LibreOffice is not installed here")
def test_the_real_converter_runs_on_an_invented_emf(monkeypatch):
    monkeypatch.setattr(vector_convert, "converter_path", REAL_CONVERTER_PATH)
    png, why = vector_convert.to_png(_emf(), "emf")
    # an invented header-only EMF may not draw; the point is that the program ran and the answer is a PNG or a stated reason
    assert (png is not None and png.startswith(b"\x89PNG")) or why in (vector_convert.WHY_FAILED, vector_convert.WHY_TIMEOUT)
