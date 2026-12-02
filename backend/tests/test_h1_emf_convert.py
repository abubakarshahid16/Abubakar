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


class _FakeProc:
    def __init__(self, argv, kw, behaviour):
        self.argv, self.kw, self.behaviour, self.pid = argv, kw, behaviour, 424242
        self.killed = False

    def wait(self, timeout=None):
        if self.behaviour == "timeout" and not self.killed:
            raise subprocess.TimeoutExpired(self.argv, timeout)
        if self.behaviour == "fail":
            return 1
        if self.behaviour != "empty":
            out = Path(self.argv[self.argv.index("--outdir") + 1])
            (out / "picture.png").write_bytes(_png())
        return 0

    def kill(self):
        self.killed = True


class _Calls(list):
    """Each start of the program as (argv, kwargs); `killed` holds each process group killed."""

    killed: list


def _fake_converter(monkeypatch, behaviour="ok", sandbox=None):
    calls, procs = _Calls(), []
    calls.killed = []
    monkeypatch.setattr(vector_convert, "converter_path", lambda: "/fake/soffice")
    monkeypatch.setattr(vector_convert, "sandbox_exec", lambda: sandbox)

    def popen(argv, **kw):
        proc = _FakeProc(argv, kw, behaviour)
        mark = next(a for a in argv if str(a).startswith("-env:UserInstallation="))
        profile = Path(mark.split("file://", 1)[1]) / "user" / "registrymodifications.xcu"
        kw["_profile_seen"] = profile.read_text()  # the private profile is written BEFORE the program starts
        calls.append((argv, kw))
        procs.append(proc)
        return proc

    monkeypatch.setattr(vector_convert.subprocess, "Popen", popen)
    monkeypatch.setattr(vector_convert.os, "killpg", lambda pid, sig: (calls.killed.append((pid, sig)), procs[-1].kill()))
    return calls


def test_the_conversion_is_an_argv_list_in_a_private_folder_with_a_time_limit_and_nothing_is_left(monkeypatch):
    calls = _fake_converter(monkeypatch)
    png, why = vector_convert.to_png(_emf(), "emf")
    assert png.startswith(b"\x89PNG") and why == ""
    ((argv, kw),) = calls
    assert isinstance(argv, list) and argv[0] == "/fake/soffice" and "--headless" in argv and "--convert-to" in argv
    assert not kw.get("shell")
    folder = Path(argv[-1]).parent
    assert not folder.exists()  # the private folder is removed


def test_the_program_runs_in_its_own_process_group_with_no_pipes_and_a_private_home(monkeypatch):
    calls = _fake_converter(monkeypatch)
    vector_convert.to_png(_emf())
    ((argv, kw),) = calls
    assert kw["start_new_session"] is True
    assert kw["stdin"] == kw["stdout"] == kw["stderr"] == subprocess.DEVNULL
    assert kw["env"]["HOME"] == kw["env"]["TMPDIR"] == str(Path(argv[-1]).parent)


def test_a_timeout_kills_the_whole_process_group(monkeypatch):
    calls = _fake_converter(monkeypatch, "timeout")
    assert vector_convert.to_png(_emf()) == (None, vector_convert.WHY_TIMEOUT)
    assert calls.killed and calls.killed[0][0] == 424242
    import signal

    assert calls.killed[0][1] == signal.SIGKILL


def test_the_quiet_flags_are_there_and_the_update_check_is_off_in_the_private_profile(monkeypatch):
    calls = _fake_converter(monkeypatch)
    vector_convert.to_png(_emf())
    ((argv, kw),) = calls
    for flag in ("--norestore", "--nologo", "--nolockcheck", "--nodefault"):
        assert flag in argv
    assert "AutoCheckEnabled" in kw["_profile_seen"] and "<value>false</value>" in kw["_profile_seen"]


def test_on_a_mac_the_program_runs_in_a_sandbox_without_network_and_with_writes_only_in_its_folder(monkeypatch):
    calls = _fake_converter(monkeypatch, sandbox="/usr/bin/sandbox-exec")
    vector_convert.to_png(_emf())
    ((argv, _kw),) = calls
    assert argv[:2] == ["/usr/bin/sandbox-exec", "-p"]
    profile = argv[2]
    assert "(deny network-outbound (remote tcp))" in profile and "(deny network-outbound (remote udp))" in profile
    assert "(deny file-write*)" in profile
    folder = str(Path(argv[-1]).parent.resolve())
    assert f'(subpath "{folder}")' in profile
    assert argv[3] == "/fake/soffice"


def test_with_no_sandbox_program_it_runs_as_before_and_says_so_without_any_data(monkeypatch, caplog):
    import logging

    calls = _fake_converter(monkeypatch, sandbox=None)
    with caplog.at_level(logging.INFO, logger=vector_convert.log.name):
        vector_convert.to_png(_emf())
    ((argv, _kw),) = calls
    assert argv[0] == "/fake/soffice"
    assert any("no sandbox" in r.getMessage() for r in caplog.records)


def test_the_sandbox_exists_only_on_a_mac_that_has_it(monkeypatch):
    monkeypatch.setattr(vector_convert.sys, "platform", "linux")
    assert vector_convert.sandbox_exec() is None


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


def _many(tmp_path, n):
    """A Word file with `n` invented EMF pictures."""
    import zipfile

    from tests import docx_builder as d
    from tests.test_word_page_markers import _drawing, _rels

    body = d.para("Layout", style="Heading1") + "".join(f"<w:p>{_drawing(f'rId{i}')}</w:p>" for i in range(1, n + 1))
    path = d.build(
        tmp_path / "many.docx",
        body,
        extra={"word/_rels/document.xml.rels": _rels(*[f"media/p{i}.emf" for i in range(1, n + 1)])},
    )
    with zipfile.ZipFile(path, "a") as zf:
        for i in range(1, n + 1):
            zf.writestr(f"word/media/p{i}.emf", _emf())
    return path


def test_only_twenty_pictures_of_one_file_are_converted_and_the_rest_are_counted_over_the_limit(tmp_path, monkeypatch):
    calls = _fake_converter(monkeypatch)
    path = _many(tmp_path, 23)
    _stub_engine(monkeypatch, {i: f"tag {i}" for i in range(1, 24)})
    result = word_pictures.read_document(path)
    assert len(calls) == vector_convert.MAX_PER_FILE == 20
    assert result["emf_wmf_converted"] == 20 and result["emf_wmf_not_readable"] == 3 and result["not_readable"] == 3
    stored = word_pictures.stored_readings(path)
    assert stored[23].reason == vector_convert.WHY_OVER_LIMIT and "over the limit of 20" in stored[23].reason


def test_a_failed_conversion_is_kept_until_the_converter_changes(tmp_path, monkeypatch):
    calls = _fake_converter(monkeypatch, "fail")
    path = _word_with_vectors(tmp_path)
    _stub_engine(monkeypatch, {1: "Tank label"})
    word_pictures.read_document(path)
    assert len(calls) == 2
    word_pictures.read_document(path)  # a re-read does not try again
    assert len(calls) == 2
    monkeypatch.setattr(vector_convert, "version_tag", lambda: "vector_convert soffice newer")
    _stub_engine(monkeypatch, {2: "Valve tag", 3: "Pump tag"})
    _fake_converter(monkeypatch, "ok")
    monkeypatch.setattr(vector_convert, "version_tag", lambda: "vector_convert soffice newer")
    assert word_pictures.read_document(path)["emf_wmf_converted"] == 2


def test_the_reader_lane_also_stops_at_twenty(tmp_path, monkeypatch):
    import io

    from PIL import Image

    big = io.BytesIO()
    Image.new("RGB", (400, 300), "white").save(big, "PNG")
    monkeypatch.setattr(vector_convert, "to_png", lambda data, kind="emf": (big.getvalue(), ""))
    path = _many(tmp_path, 22)
    parts = [{"kind": "picture", "no": i, "page": 1, "target": f"word/media/p{i}.emf"} for i in range(1, 23)]
    counts = PR.read_pictures(db.connect(), "doc_h1m", path, parts, lambda png, name: ({"kind": "other", "reading": "x", "not_understood": ""}, "m"), method=DP.FILE)
    assert counts.get(DP.READ) == 20 and counts.get(DP.NOT_READABLE) == 2
