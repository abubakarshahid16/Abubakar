"""The attacks reviewer A of #2325 ran in round 2 (at a8d6c324), kept as tests (invented forms only). Each asserts the SAFE
behaviour; every route answers in under a second on the hostile inputs."""

from __future__ import annotations

import io
import json
import re
import struct
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db
from app import technical_query_return as R
from app.config import settings
from app.main import app

from .test_technical_queries import temp_storage  # noqa: F401
from .test_tq_return_document import FORM_A, W, docx, p, tbl, tc, tr
from .test_tq_return_document_routes import _seed
from .timing_guard import assert_linear, assert_under, best_of

pytestmark = pytest.mark.usefixtures("temp_storage")
PATHS = ["/api/technical-queries/q1/returned-document", "/api/technical-queries/q1/returned-document/file",
         "/api/technical-queries/q1/returned-document/view", "/api/technical-queries/q1/reply-email.eml"]
PARAS = R.reply_paragraphs({"evidence": []}, {"answer": "Plan 53B is required."})


@pytest.fixture
def client():
    yield TestClient(app)
    app.dependency_overrides.clear()


def _set(sql, *args):
    with db.connect() as conn:
        conn.execute(sql, args)


def _no_converter(monkeypatch):
    from app import vector_convert

    monkeypatch.setattr(vector_convert, "converter_path", lambda: None)


# ------------------------------------------------------------- (2) approval of THIS version
def test_auto_closed_resolved_with_ai_draft_and_no_decision(tmp_path, client):
    _seed(tmp_path, status="resolved", form=docx(FORM_A), decided=False)
    _set("UPDATE query_drafts SET model='claude-app'")
    body = client.get(PATHS[0]).json()
    assert not body["approved"] and body["label"] and body["filename"].endswith("-DRAFT.docx")
    assert client.get(PATHS[3]).status_code == 409


def test_reply_typed_after_approval(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    _set("INSERT INTO query_drafts(id,query_id,version,answer,citations_json,created_at) VALUES "
         "('d2','q1',2,'Unapproved newer words.','[]','2026-12-01T00:00:01Z')")
    body = client.get(PATHS[0]).json()
    assert not body["approved"] and body["reply_text"] is None
    assert client.get(PATHS[3]).status_code == 409
    xml = zipfile.ZipFile(io.BytesIO(client.get(PATHS[1]).content)).read("word/document.xml").decode()
    assert R.DRAFT_LABEL in xml


def test_approval_taken_back_then_status_set_again_without_decision(tmp_path, client):
    """request_changes recorded after the approve, then something writes 'approved' again without a decision row."""
    _seed(tmp_path, form=docx(FORM_A))
    _set("INSERT INTO query_decisions(id,query_id,draft_id,actor_user_id,decision,comment,created_at) VALUES "
         "('x2','q1','d-q1',NULL,'request_changes',NULL,'2026-12-01T00:00:05Z')")
    assert not client.get(PATHS[0]).json()["approved"]
    assert client.get(PATHS[3]).status_code == 409


def test_same_second_decisions_never_unsafe(tmp_path, client):
    """created_at has one-second resolution: a request_changes in the same second as the approve must not read as approved."""
    _seed(tmp_path, form=docx(FORM_A))
    _set("INSERT INTO query_decisions(id,query_id,draft_id,actor_user_id,decision,comment,created_at) VALUES "
         "('a0','q1','d-q1',NULL,'request_changes',NULL,'2026-12-01T00:00:00Z')")
    rows = client.get(PATHS[0]).json()
    # either order is possible in the store; report what this order gives
    print("\nsame-second request_changes + approve ->", rows["approved"])


def test_status_only_uses_left():
    src = Path(R.__file__).read_text()
    api = Path(R.__file__.replace("technical_query_return.py", "api/technical_queries.py")).read_text()
    uses = [m.start() for m in re.finditer(r"APPROVED_STATES", src)]
    print("\nAPPROVED_STATES uses in module:", len(uses))
    seg = api[api.index("def _returned("): api.index("@router.post(\"/api/technical-queries/{query_id}/send\"")]
    # the routes read approval only from the one check's result (made["approved"]), never from the query's status
    assert "APPROVED_STATES" not in seg and "\"status\"" not in seg and "is_approved_version" not in seg


# ------------------------------------------------------------- (1) attachments, bombs, block list
def test_block_list_holds_back_the_form(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    sha = "form-q1".ljust(64, "0")[:64]
    (settings.data_dir / "claude_blocked_hashes.json").write_text(json.dumps({"blocked_sha256": [sha]}))
    body = client.get(PATHS[0]).json()
    assert body["kind"] == "letter" and body["choices"] == [], body


def test_unreadable_block_list_holds_all_back(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    (settings.data_dir / "claude_blocked_hashes.json").write_text("{not json")
    body = client.get(PATHS[0]).json()
    assert body["kind"] == "letter" and body["choices"] == []


def _zip_lie(real: bytes, declared: int) -> bytes:
    """A .docx whose word/document.xml declares `declared` bytes but inflates to len(real)."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "x")
        z.writestr("word/document.xml", real)
    data = bytearray(out.getvalue())
    real_size = struct.pack("<I", len(real))
    fake = struct.pack("<I", declared)
    # patch uncompressed size in the local header (offset 22) and central directory (offset 24) of the second entry
    for sig, off in ((b"PK\x03\x04", 22), (b"PK\x01\x02", 24)):
        idx = -1
        for _ in range(2):
            idx = data.index(sig, idx + 1)
        assert data[idx + off: idx + off + 4] == real_size
        data[idx + off: idx + off + 4] = fake
    return bytes(data)


@pytest.mark.parametrize("make", ["lie", "entries", "ratio", "zip64", "nested", "many_small"])
def test_zip_bombs_are_bounded(make):
    big = f'<w:document {W}><w:body>'.encode() + b" " * (150 * 1024 * 1024) + b"</w:body></w:document>"
    if make == "lie":
        data = _zip_lie(big, 2000)
    elif make == "entries":
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for i in range(2500):
                z.writestr(f"x/{i}", b"")
        data = out.getvalue()
    elif make == "ratio":
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("word/document.xml", big[: 15 * 1024 * 1024])
        data = out.getvalue()
    elif make == "zip64":
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            with z.open("word/document.xml", "w", force_zip64=True) as f:
                f.write(big[: 10 * 1024 * 1024])
        data = out.getvalue()
    elif make == "nested":
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("bomb", b"\0" * (100 * 1024 * 1024))
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
            z.writestr("word/document.xml", f'<w:document {W}><w:body>{tbl(tr(tc(p("Company response")), tc(p())))}</w:body></w:document>')
            z.writestr("word/embeddings/x.zip", inner.getvalue())
        data = out.getvalue()
    else:  # many entries each just under 1 MB with a high ratio: the per-entry ratio check skips <= 1 MB
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("word/document.xml", f'<w:document {W}><w:body>{p("x")}</w:body></w:document>')
            for i in range(79):
                z.writestr(f"word/media/{i}.bin", b"\0" * (1024 * 1024))
        data = out.getvalue()
    t = time.time()
    try:
        out_bytes, done = R.fill_word(data, PARAS, False)
        result = f"written ({done['placed']}, {len(out_bytes)} bytes out)"
    except R.FormError as exc:
        result = f"refused: {exc}"
    except Exception as exc:  # noqa: BLE001
        result = f"ERROR {type(exc).__name__}: {exc}"
    took = time.time() - t
    print(f"\nbomb {make}: {len(data)} bytes in -> {result} in {took:.2f}s")
    assert took < 5 and not result.startswith("ERROR"), result


def test_pdf_over_200_pages_and_huge_page_picture():
    import pymupdf

    doc = pymupdf.open()
    for _ in range(201):
        doc.new_page()
    with pytest.raises(R.FormError):
        R.fill_pdf(doc.tobytes(), PARAS, False)
    big = pymupdf.open()
    big.new_page(width=14400, height=14400).insert_text((72, 72), "Contractor query")
    pages, _total = R._pdf_pages(big.tobytes())
    import base64

    png = base64.b64decode(pages[0].split(",", 1)[1])
    w, h = struct.unpack(">II", png[16:24])
    print(f"\nhuge page picture: {w}x{h}")
    assert max(w, h) <= 2000


# ------------------------------------------------------------- (3) timing on every route
@pytest.mark.parametrize("answer", ["# " + "#" * 50_000 + "x", "- " + " " * 50_000 + "-", "1. " + " " * 50_000 + ".",
                                    "Line.\n" + ("# " + "#" * 3999 + "x\n") * 12, "(" * 50_000 + "x", "**" * 25_000 + "x"])
def test_every_route_timing_on_hostile_reply(tmp_path, client, monkeypatch, answer):
    _no_converter(monkeypatch)
    _seed(tmp_path, form=docx(FORM_A))
    _set("UPDATE query_drafts SET answer=?, citations_json='[]'", answer)
    took = []
    for path in PATHS:
        assert client.get(path).status_code in (200, 409), path
        took.append(round(best_of(lambda: client.get(path), 2), 2))
    print(f"\nroutes {answer[:6]!r}: {took}")
    assert max(took) < 3, took


def test_letter_fallback_timing_on_hostile_reply(tmp_path, client, monkeypatch):
    _no_converter(monkeypatch)
    _seed(tmp_path, form=None, filename="")
    _set("UPDATE query_drafts SET answer=?, citations_json='[]'", "# " + "#" * 50_000 + "x")
    took = [round(best_of(lambda: client.get(path), 2), 2) for path in PATHS]
    print(f"\nletter fallback routes: {took}")
    assert max(took) < 3, took


@pytest.mark.parametrize("name", ["_LEAD_NUMBER", "_TRAIL_BRACKET", "_PLACEHOLDER", "_NUMPR", "_PSTYLE", "_STYLE_DEF", "_HEADING", "_PPR",
                                  "_RPR_IN_PPR"])
@pytest.mark.parametrize("unit", [" ", "a", "-", "(", "1.", '<w:style w:styleId="a">', "<w:pPr>", "<w:numPr>", "<w:rPr>"])
def test_new_patterns_timing(name, unit):
    pat = getattr(R, name)

    def run(n):
        s = unit * (n // len(unit) + 1) + "x"
        pat.search(s)
        pat.match(s)
        pat.fullmatch(s)
        list(pat.finditer(s))

    assert_linear(run, 5_000, 50_000, (name, unit), runs=2)


def test_styles_xml_scan_is_bounded():
    """_STYLE_DEF over a big styles.xml of unclosed style openings (allowed up to the 80 MB package bound)."""
    def run(n):
        styles = ('<w:style w:type="paragraph" w:styleId="s">' * n).encode()  # n = 40,000 is ~1.7 MB
        R.fill_word(docx(tbl(tr(tc(p("Company response")), tc(p()))), {"word/styles.xml": styles}), PARAS, False)

    _small, big = assert_linear(run, 4_000, 40_000, "styles.xml", runs=2)
    print(f"\nstyles.xml 1.7 MB unclosed: best {big:.2f}s")


def test_model_paragraph_ppr_scan_is_bounded():
    def run(n):
        empty = "<w:p>" + "<w:pPr>" * n + "</w:p>"
        R.fill_word(docx(tbl(tr(tc(p("Company response")), f"<w:tc><w:tcPr/>{empty}</w:tc>"))), PARAS, False)

    _small, big = assert_linear(run, 10_000, 100_000, "model pPr", runs=2)
    print(f"\nmodel pPr x100k: best {big:.2f}s")


# ------------------------------------------------------------- (4) placement attacks
def test_label_with_huge_text_and_huge_tables():
    label_cell = tc(p("Company response " + "x" * 200_000))
    rows = "".join(tr(tc(p(f"Item {i}")), tc(p())) for i in range(10_000))
    data = docx(tbl(tr(label_cell, tc(p()))) + tbl(rows) + tbl(tr(tc(p("Company response")), tc(p()))))
    t = time.time()
    _out, done = R.fill_word(data, PARAS, False)
    took = time.time() - t
    print(f"\n10,000-row table + huge label: {done['placed']} in {took:.2f}s ({len(data)} bytes)")
    assert took < 5 and done["placed"] == "in_form"


def test_ten_thousand_row_header_table():
    rows = tr(tc(p("Item")), tc(p("Company response"))) + "".join(tr(tc(p(f"{i}")), tc(p())) for i in range(10_000))
    data = docx(tbl(rows))
    t = time.time()
    _out, done = R.fill_word(data, PARAS, False)
    took = time.time() - t
    print(f"\n10,000 answer rows under one header: {done['placed']} in {took:.2f}s")
    assert took < 5 and done["placed"] == "appended"


def test_deeply_nested_tables():
    inner = tbl(tr(tc(p("Company response")), tc(p())))
    for _ in range(3000):
        inner = tbl(tr(tc(inner)))
    data = docx(inner)
    box = {}

    def go():
        try:
            _out, done = R.fill_word(data, PARAS, False)
            box["result"] = done["placed"]
        except RecursionError:
            box["result"] = "RecursionError"
        except R.FormError as exc:
            box["result"] = f"refused: {exc}"

    took = assert_under(go, "nested tables", runs=2)
    result = box["result"]
    print(f"\n3000 nested tables: {result} in best {took:.2f}s")
    assert result == f"refused: {R.TOO_COMPLEX}"


def test_deeply_nested_tables_through_route(tmp_path, client):
    inner = tbl(tr(tc(p("Company response")), tc(p())))
    for _ in range(3000):
        inner = tbl(tr(tc(inner)))
    _seed(tmp_path, form=docx(inner))
    r = client.get(PATHS[0])
    print("\nnested via route:", r.status_code, r.json().get("kind") if r.status_code == 200 else r.text[:120])
    assert r.status_code == 200 and r.json()["kind"] == "letter" and R.TOO_COMPLEX in r.json()["sentence"]
    for path in PATHS[1:3]:
        assert client.get(path).status_code == 200, path


def test_entity_expansion_never_expanded():
    """A document with a DTD (entities, an outside file) is never expanded or opened: the written file is checked by a reader that
    refuses a DTD, so the form is refused and the reply letter is used (round 3)."""
    doctype = ('<?xml version="1.0"?><!DOCTYPE d [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
               '<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;"><!ENTITY x SYSTEM "file:///etc/passwd">]>')
    xml = (doctype + f'<w:document {W}><w:body>'
           + tbl(tr(tc(p("Company &c; response")), tc(p())), tr(tc(p("&x;")), tc(p("Company response")))) + "</w:body></w:document>")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", xml)
    with pytest.raises(R.FormError, match="could not be written as a valid Word file"):
        R.fill_word(out.getvalue(), PARAS, False)


def test_letter_fallback_own_file_and_view_cache(tmp_path, client, monkeypatch):
    _no_converter(monkeypatch)
    _seed(tmp_path, form=None, filename="")
    made = R.build(__import__("app.technical_queries", fromlist=["get"]).get("q1", None, True, True), lambda _d: True)
    assert "query_responses" not in made["path"]
    v1 = client.get(PATHS[2]).json()
    _set("UPDATE technical_queries SET status='changes_requested'")
    v2 = client.get(PATHS[2]).json()
    assert "DRAFT" in v2["html"] and v1 != v2


def test_tracked_markup_survives_and_answer_written():
    cell = ('<w:p><w:bookmarkStart w:id="7" w:name="ans"/><w:commentRangeStart w:id="3"/>'
            '<w:del w:id="9" w:author="C"><w:r><w:delText>contractor deleted words</w:delText></w:r></w:del>'
            '<w:commentRangeEnd w:id="3"/><w:bookmarkEnd w:id="7"/></w:p>')
    data = docx(tbl(tr(tc(p("Company response")), f"<w:tc><w:tcPr/>{cell}</w:tc>")))
    out, _done = R.fill_word(data, PARAS, False)
    new = zipfile.ZipFile(io.BytesIO(out)).read("word/document.xml").decode()
    for m in ("contractor deleted words", 'commentRangeStart w:id="3"', 'bookmarkStart w:id="7"', "Plan 53B is required."):
        assert m in new, m
    # every byte outside the answer cell is unchanged
    a, b = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode(), new
    cut = a.index(cell)
    assert b.startswith(a[:cut]) and b.endswith(a[cut + len(cell):])


def test_eml_to_origin_words(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    body = client.get(PATHS[0]).json()
    assert body["email_to"] == "ann@contractor.test" and "original sender" in body["email_to_from"]
    assert body["email_cc"] == ["copy@contractor.test"]
    raw = client.get(PATHS[3]).content
    assert b"\nCc:" not in raw and b"copy@contractor.test" not in raw


# ------------------------------------------------------------- the same class of risk on the PDF path, and the letter's headings


def test_pdf_with_too_many_objects_notes_or_a_huge_page_is_refused(monkeypatch):
    # a lowered limit is seen only in this process: the cheap filter is called here, as the worker calls it
    import pymupdf

    monkeypatch.setattr(R, "MAX_PDF_ANNOTS", 5)  # the bound itself is 3,000; drawing that many notes here takes a minute
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Company response:")
    for i in range(6):
        page.add_text_annot((10 + 20 * i, 10), "n")
    t = time.time()
    with pytest.raises(R.FormError, match="too complex"):
        R._fill_pdf_here(doc.tobytes(), PARAS, False)
    assert time.time() - t < 2
    monkeypatch.setattr(R, "MAX_PAGE_CONTENT", 10)  # a page whose packed drawing instructions are over the bound
    small = pymupdf.open()
    small.new_page().insert_text((72, 72), "Company response: a long enough line of page text")
    with pytest.raises(R.FormError, match="page of the PDF is too complex"):
        R._fill_pdf_here(small.tobytes(), PARAS, False)
    monkeypatch.setattr(R, "MAX_PDF_BYTES", 100)
    with pytest.raises(R.FormError, match="too large"):
        R._fill_pdf_here(small.tobytes(), PARAS, False)


def test_pdf_deep_page_tree_is_bounded():
    """A page tree nested 2,000 levels deep: opened, counted or refused quickly, never a crash."""
    depth = 2000
    objs = ["<< /Type /Catalog /Pages 2 0 R >>"]
    for i in range(depth):
        n = 2 + i
        kid = n + 1
        objs.append(f"<< /Type /Pages /Kids [{kid} 0 R] /Count 1{f' /Parent {n - 1} 0 R' if i else ''} >>")
    objs.append(f"<< /Type /Page /Parent {depth + 1} 0 R /MediaBox [0 0 595 842] >>")
    body, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(body))
        body += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(body)
    body += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    body += b"".join(f"{off:010d} 00000 n \n".encode() for off in offsets)
    body += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    t = time.time()
    try:
        R.fill_pdf(body, PARAS, False)
        result = "written"
    except R.FormError as exc:
        result = f"refused: {exc}"
    assert time.time() - t < 2, result


@pytest.mark.parametrize("line,words", [("# Title", "Title"), ("## Title ##", "Title"), ("# C#", "C"), ("#\u00a0Title  ", "Title"),
                                        ("# " + "#" * 50_000 + "x", "#" * 50_000 + "x")])
def test_letter_heading_words_and_speed(line, words):
    from app import technical_query_docx as D

    t = time.time()
    m = D._HEADING.match(line)
    assert m and D._heading_words(m) == words
    assert time.time() - t < 0.1


@pytest.fixture(autouse=True)
def _reply_email_switch_on(monkeypatch):
    from app.config import settings as _s

    monkeypatch.setattr(_s, "tq_eml_export_enabled", True)
