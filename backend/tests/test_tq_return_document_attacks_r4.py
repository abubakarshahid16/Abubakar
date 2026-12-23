"""Reviewer A of #2325, round 4 (invented bytes only). DESIGN: every operation that opens a contractor PDF runs in a short-lived worker
process of its own (no settings, database or secrets; a wall-clock limit at which it is killed; a memory limit where the system
enforces one); this process holds no PDF lock meanwhile. The static checks stay as a cheap first filter: every stream is measured
unpacked whatever it says about itself, and the drawn-form graph is capped."""

from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import threading
import time
import zipfile
import zlib
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import pdf_guard
from app import technical_query_return as R
from app.main import app

from . import tq_forms_pdf as PF
from .test_technical_queries import temp_storage  # noqa: F401
from .test_tq_return_document import docx, p, tbl, tc, tr
from .test_tq_return_document_routes import _seed

pytestmark = pytest.mark.usefixtures("temp_storage")
PARAS = R.reply_paragraphs({"evidence": []}, {"answer": "Plan 53B is required."})
PATHS = ["/api/technical-queries/q1/returned-document", "/api/technical-queries/q1/returned-document/file",
         "/api/technical-queries/q1/returned-document/view", "/api/technical-queries/q1/reply-email.eml"]


@pytest.fixture
def client():
    yield TestClient(app)
    app.dependency_overrides.clear()


def _base():
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Contractor query")
    page.insert_text((72, 120), "Company response:")
    return doc


def _add_content(doc, packed: bytes, keys: dict[str, str] | None = None) -> int:
    page = doc[0]
    xref = doc.get_new_xref()
    doc.update_object(xref, "<<>>")
    doc.update_stream(xref, packed, compress=False)
    doc.xref_set_key(xref, "Filter", "/FlateDecode")
    for key, value in (keys or {}).items():
        doc.xref_set_key(xref, key, value)
    doc.xref_set_key(page.xref, "Contents", f"[{page.get_contents()[0]} 0 R {xref} 0 R]")
    return xref


def _fan_out(depth: int) -> bytes:
    """Drawn forms, each drawing the one before twice: 2**depth draws from a few KB."""
    doc = _base()
    prev = None
    for i in range(depth):
        xref = doc.get_new_xref()
        body = (f"/F{i - 1} Do /F{i - 1} Do" if prev else "0 0 m 1 1 l S").encode()
        res = f"/Resources <</XObject <</F{i - 1} {prev} 0 R>>>>" if prev else ""
        doc.update_object(xref, f"<</Type/XObject/Subtype/Form/BBox[0 0 10 10]{res}/Length {len(body)}>>")
        doc.update_stream(xref, body, compress=False)
        prev = xref
    doc.xref_set_key(doc[0].xref, "Resources", f"<</XObject <</Top {prev} 0 R>>>>")
    _add_content(doc, zlib.compress(b"q /Top Do Q\n"))
    return doc.tobytes()


BOMB = zlib.compress(b"q Q\n" * (10 * 1024 * 1024), 9)  # 40 MB unpacked from about 40 KB


@pytest.mark.parametrize("keys", [{}, {"Type": "/Metadata"}, {"Subtype": "/Image", "Width": "1", "Height": "1"},
                                  {"Type": "/EmbeddedFile"}])
def test_a_stream_is_measured_whatever_it_says_about_itself(keys):
    doc = _base()
    _add_content(doc, BOMB, keys)
    start = time.perf_counter()
    with pytest.raises(R.FormError, match="too complex"):
        R.fill_pdf(doc.tobytes(garbage=0, no_new_id=True), PARAS, False)
    assert time.perf_counter() - start < 3


@pytest.mark.parametrize("depth", [12, 20, 30])
def test_a_drawn_form_graph_past_the_bound_is_refused_quickly(depth):
    start = time.perf_counter()
    with pytest.raises(R.FormError, match="too complex"):
        R.fill_pdf(_fan_out(depth), PARAS, False)
    assert time.perf_counter() - start < 3


def test_a_small_drawn_form_graph_still_fills():
    _out, done = R.fill_pdf(_fan_out(5), PARAS, False)
    assert done["placed"] in {"in_form", "appended"}


def test_the_thirty_level_fan_out_through_every_route_then_a_normal_form(tmp_path, client, monkeypatch):
    from app import vector_convert

    monkeypatch.setattr(vector_convert, "converter_path", lambda: None)
    _seed(tmp_path, form=_fan_out(30), filename="TQ-90012 form.pdf")
    for path in PATHS:
        start = time.perf_counter()
        assert client.get(path).status_code == 200, path
        assert time.perf_counter() - start < 12, path
    body = client.get(PATHS[0]).json()
    assert body["kind"] == "letter" and "too complex" in body["sentence"]
    # straight after: an ordinary form on another query still fills (nothing is left holding a lock)
    _seed(tmp_path, form=PF.pdf_flat_box(), filename="TQ-90013 form.pdf", query_id="q2")
    got = client.get("/api/technical-queries/q2/returned-document").json()
    assert got["kind"] == "pdf" and got["placed"] == "in_form"


def _inherited(depth: int) -> bytes:
    """The same graph, its resources given by the page tree instead of the page."""
    doc = pymupdf.open(stream=_fan_out(depth), filetype="pdf")
    page = doc[0].xref
    parent = int(doc.xref_get_key(page, "Parent")[1].split()[0])
    doc.xref_set_key(parent, "Resources", doc.xref_get_key(page, "Resources")[1])
    doc.xref_set_key(page, "Resources", "null")
    return doc.tobytes()


def _drawers(depth: int) -> bytes:
    """The same graph, every form's names given by the page alone."""
    doc = pymupdf.open(stream=_fan_out(depth), filetype="pdf")
    forms = [x for x in range(1, doc.xref_length()) if doc.xref_get_key(x, "Subtype")[1] == "/Form"]
    for xref in forms[1:]:
        doc.xref_set_key(xref, "Resources", "null")
    doc.xref_set_key(doc[0].xref, "Resources", "<</XObject <<" + "".join(f"/F{n} {x} 0 R" for n, x in enumerate(forms)) + f"/Top {forms[-1]} 0 R>>>>")
    return doc.tobytes()


@pytest.mark.parametrize("data", [_fan_out(30), _inherited(30), _drawers(30)], ids=["own resources", "inherited resources", "the drawer's resources"])
def test_a_page_that_draws_without_end_is_never_read_for_its_forms(tmp_path, client, data):
    """Found 23 Dec 2026: the look for a form's own number read this page inside the PDF lock and never came back."""
    from app import technical_query_bundle, technical_query_files
    from app.db import connect

    _seed(tmp_path, form=data, filename="TQ-90014 form.pdf")
    with connect() as conn:
        conn.execute("UPDATE technical_queries SET ref_key='TQ-90014'")
        document_id, path = conn.execute("SELECT id, stored_path FROM documents WHERE filename LIKE 'TQ-90014%'").fetchone()
    start = time.perf_counter()
    assert technical_query_files.pages_of(document_id) == []
    with pytest.raises(R.FormError):
        technical_query_bundle._texts(path)
    assert client.get(PATHS[0]).status_code == 200
    assert time.perf_counter() - start < 12


def test_a_page_with_thousands_of_plain_symbols_is_measured_at_once():
    doc = _base()
    names = []
    for n in range(5000):
        xref = doc.get_new_xref()
        doc.update_object(xref, "<</Type/XObject/Subtype/Form/BBox[0 0 10 10]>>")
        doc.update_stream(xref, b"0 0 m 1 1 l S", compress=False)
        names.append(f"/S{n} {xref} 0 R")
    doc.xref_set_key(doc[0].xref, "Resources", "<</XObject <<" + "".join(names) + ">>>>")
    _add_content(doc, zlib.compress(b"".join(b"/S%d Do\n" % n for n in range(5000))))
    start = time.perf_counter()
    R.readable(doc[0])
    assert time.perf_counter() - start < 2


def test_a_page_naming_an_object_the_file_does_not_have_is_said_not_read(tmp_path):
    from app import technical_query_bundle

    doc = _base()
    doc.xref_set_key(doc[0].xref, "Resources", "<</XObject <</Top 9999 0 R>>>>")
    _add_content(doc, zlib.compress(b"q /Top Do Q\n"))
    path = tmp_path / "cut.pdf"
    path.write_bytes(doc.tobytes())
    with pytest.raises(R.FormError):
        technical_query_bundle._texts(str(path))


def test_an_ordinary_page_with_drawn_forms_is_read_whatever_its_packing(tmp_path):
    from app import technical_query_bundle

    doc = pymupdf.open(stream=_fan_out(5), filetype="pdf")
    xref = doc[0].get_contents()[-1]
    doc.update_stream(xref, zlib.compress(b"q /Top Do Q\n").hex().encode() + b">", compress=False)
    doc.xref_set_key(xref, "Filter", "[/ASCIIHexDecode /FlateDecode]")
    path = tmp_path / "a.pdf"
    path.write_bytes(doc.tobytes())
    assert "Contractor query" in technical_query_bundle._texts(str(path))[0]


def test_a_worker_past_its_time_is_killed_and_nothing_stays_held(monkeypatch):
    monkeypatch.setattr(R, "PDF_WORKER_SECONDS", 0.0)  # over at the first look, however fast the computer is
    with pytest.raises(R.FormError, match=R.PDF_NOT_SAFE):
        R.fill_pdf(PF.pdf_flat_box(), PARAS, False)
    pid = R.last_worker_pid
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)  # the worker is gone: killed and reaped, no orphan
    monkeypatch.setattr(R, "PDF_WORKER_SECONDS", 5.0)
    _out, done = R.fill_pdf(PF.pdf_flat_box(), PARAS, False)  # the next job runs at once
    assert done["placed"] == "in_form"
    free = threading.Event()

    def take():
        with pdf_guard.held():
            free.set()

    worker = threading.Thread(target=take)
    worker.start()
    worker.join(2)
    assert free.is_set()  # the app's own PDF lock was never held by the stopped job


def test_this_process_holds_no_pdf_lock_while_a_worker_runs(monkeypatch):
    seen = []
    import subprocess as sp

    original = sp.Popen

    class Watch(original):
        def communicate(self, *a, **k):
            got = threading.Event()

            def take():
                with pdf_guard.held():
                    got.set()

            t = threading.Thread(target=take)
            t.start()
            t.join(2)
            seen.append(got.is_set())
            return super().communicate(*a, **k)

    monkeypatch.setattr(sp, "Popen", Watch)
    R.fill_pdf(PF.pdf_flat_box(), PARAS, False)
    assert seen and all(seen)  # every look while the worker ran found the lock free


def test_a_busy_computer_is_not_an_unsafe_file(monkeypatch):
    """The clock ran out while the file had used next to no processor time: the reason says busy, and to try again."""
    monkeypatch.setattr(R, "PDF_WORKER_WALL_SECONDS", 0.01)
    with pytest.raises(R.FormError) as stopped:
        R.fill_pdf(PF.pdf_flat_box(), PARAS, False)
    assert str(stopped.value) == R.PDF_BUSY
    with pytest.raises(ProcessLookupError):
        os.kill(R.last_worker_pid, 0)
    monkeypatch.setattr(R, "_WORKERS", threading.BoundedSemaphore(1))
    with R._WORKERS, pytest.raises(R.FormError) as waited:  # no free worker in time
        R.fill_pdf(PF.pdf_flat_box(), PARAS, False)
    assert str(waited.value) == R.PDF_BUSY


def test_a_picture_drawn_inline_is_bounded_by_the_worker_not_this_process():
    side = 8000
    img = zlib.compress(b"\0" * (side * side), 9)
    content = f"q 80 0 0 80 72 200 cm BI /W {side} /H {side} /CS /G /BPC 8 /F /Fl /L {len(img)} ID ".encode() + img + b" EI Q\n"
    doc = _base()
    _add_content(doc, zlib.compress(content, 9))
    import resource

    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    start = time.perf_counter()
    try:
        R.fill_pdf(doc.tobytes(), PARAS, False)
    except R.FormError:
        pass
    assert time.perf_counter() - start < R.PDF_WORKER_SECONDS + 2
    grown = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before
    assert grown < 200 * (1 << 20 if sys.platform == "darwin" else 1 << 10)  # maxrss: bytes on macOS, KB on Linux


def test_the_worker_loads_no_settings_database_or_secrets():
    code = ("import sys, app.tq_pdf_worker, app.technical_query_return; "
            "print(sorted(m for m in sys.modules if m.startswith('app')))")
    got = subprocess.run([sys.executable, "-E", "-s", "-c", code], cwd=str(Path(R.__file__).resolve().parent.parent),
                         capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"}, check=True)
    assert got.stdout.strip() == "['app', 'app.pdf_guard', 'app.technical_query_clean', 'app.technical_query_return', 'app.tq_form_boxes', 'app.tq_pdf_worker']"


def test_the_worker_gets_a_minimal_environment(monkeypatch):
    import subprocess as sp

    seen = {}
    original = sp.Popen

    class Watch(original):
        def __init__(self, *a, **k):
            seen.update(k.get("env") or {"<inherited>": "yes"})
            super().__init__(*a, **k)

    monkeypatch.setattr(sp, "Popen", Watch)
    monkeypatch.setenv("SOME_SECRET_KEY", "x")
    R.fill_pdf(PF.pdf_flat_box(), PARAS, False)
    assert set(seen) == {"PATH", "LANG", "TQ_PDF_WORKER_MEMORY", "TQ_PDF_WORKER_SECONDS"}


def test_a_worker_that_answers_nothing_usable_gives_the_plain_sentence():
    with pytest.raises(R.FormError, match=R.PDF_NOT_SAFE):
        R._in_worker({"op": "nothing"}, b"")
    with pytest.raises(R.FormError, match=R.PDF_NOT_SAFE):
        R._in_worker({"op": "fill", "draft": False, "paras": "not a list"}, b"%PDF")  # the worker fails: no answer


_STAMP = re.compile(rb"D:\d{14}[^)<]{0,40}|\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[^<\"]{0,40}|uuid:[0-9a-f-]{1,60}")


def _blank(b: bytes) -> list[tuple[bytes, bytes]]:
    """Every object and every UNPACKED stream, with the random file id and the timestamps blanked (a timestamp can sit inside a
    packed stream, so comparing the packed bytes would differ whenever the clock ticks between the two runs)."""
    doc = pymupdf.open(stream=b, filetype="pdf")
    out = []
    for x in range(1, doc.xref_length()):
        obj = re.sub(r"/ID\s*\[<[0-9a-fA-F]+>\s*<[0-9a-fA-F]+>\]", "/ID[]", doc.xref_object(x, compressed=True)).encode()
        stream = (doc.xref_stream(x) or b"") if doc.xref_is_stream(x) else b""
        out.append((_STAMP.sub(b"", obj), _STAMP.sub(b"", stream)))
    return out


@pytest.mark.parametrize("name", sorted(PF.PDF_FORMS))
def test_the_worker_writes_the_same_file_as_the_work_done_here(name):
    data = PF.PDF_FORMS[name]()
    for draft in (False, True):
        here, done_here = R._fill_pdf_here(data, PARAS, draft)
        there, done_there = R.fill_pdf(data, PARAS, draft)
        assert done_here == done_there and _blank(here) == _blank(there)  # the file id and dates are new each time


def test_the_page_pictures_come_from_the_worker():
    out, _done = R.fill_pdf(PF.pdf_flat_box(), PARAS, False)
    pages, total = R._pdf_pages(out)
    assert total == 1 and pages[0].startswith("data:image/png;base64,")


def test_an_equation_alone_in_the_answer_box_is_never_written_over():
    math = ('<w:tc><w:p><m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><m:r><m:t>x</m:t></m:r>'
            "</m:oMath></w:p></w:tc>")
    out, done = R.fill_word(docx(tbl(tr(tc(p("Company response")), math))), PARAS, False)
    assert done["placed"] == "appended" and b"<m:oMath" in zipfile.ZipFile(io.BytesIO(out)).read("word/document.xml")


def test_a_worker_past_its_memory_is_killed(monkeypatch):
    monkeypatch.setattr(R, "PDF_WORKER_MEMORY", 40 * 1024 * 1024)  # below what drawing a page needs
    start = time.perf_counter()
    with pytest.raises(R.FormError, match=R.PDF_NOT_SAFE):
        R._pdf_pages(PF.pdf_flat_box())
    assert time.perf_counter() - start < R.PDF_WORKER_SECONDS
    with pytest.raises(ProcessLookupError):
        os.kill(R.last_worker_pid, 0)


@pytest.fixture(autouse=True)
def _reply_email_switch_on(monkeypatch):
    from app.config import settings as _s

    monkeypatch.setattr(_s, "tq_eml_export_enabled", True)
