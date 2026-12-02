"""Tables and formulas as structured, searchable evidence (owner priority 2). INVENTED documents only, built here."""

from __future__ import annotations

import pymupdf
import pytest

from app import document_parts as DP
from app import part_search, table_parts
from app.config import settings
from tests import docx_builder as B
from tests.test_aim_method_helpers import _hex, open_aim_db


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


TABLE = [
    ["Item", "Design pressure", "Material"],
    ["Pump P-1", "12 bar", "A105"],
    ["Flange F-2", "20 bar", "316L"],
]
TEXT_FORMULA = "Wall thickness\nt = P * D / (2 * S)\nwhere P is the design pressure; D is the outside diameter\nand S is the allowable stress\n"


def _pdf(path, *, scanned_page=False):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (60, 60), "Invented data sheet for a test item, page one.", fontsize=11
    )
    x0, y0, cw, rh = 60, 100, 120, 24
    for r, row in enumerate(TABLE):
        for c, cell in enumerate(row):
            rect = pymupdf.Rect(
                x0 + c * cw, y0 + r * rh, x0 + (c + 1) * cw, y0 + (r + 1) * rh
            )
            page.draw_rect(rect, width=0.8)
            page.insert_text((rect.x0 + 4, rect.y0 + 16), cell, fontsize=10)
    page.insert_text((60, 260), "t = P * D / (2 * S)", fontsize=11)
    page.insert_text(
        (60, 280),
        "where P is the design pressure; D is the outside diameter",
        fontsize=11,
    )
    if scanned_page:
        doc.new_page()  # a page with no text layer
    doc.save(str(path))
    doc.close()
    return path


def _add(
    conn,
    doc_id,
    path,
    filename,
    pages,
    pagination=None,
    stored=None,
    scans=(),
    route="v1",
):
    conn.execute(
        "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, page_count, status, uploaded_at)"
        " VALUES (?, ?, ?, 1, ?, ?, 'ready', '2026-12-01T00:00:00Z')",
        (doc_id, filename, _hex(doc_id), str(path), len(pages)),
    )
    if pagination:
        conn.execute(
            "UPDATE documents SET pagination = ? WHERE id = ?", (pagination, doc_id)
        )
    for n, t in pages.items():
        conn.execute(
            "INSERT INTO pages (document_id, page_no, text, char_count, batch_no, tables_json, needs_ocr, ocr_route_version) VALUES (?, ?, ?, ?, 0, ?, ?, ?)",
            (
                doc_id,
                n,
                t,
                len(t),
                (stored or {}).get(n),
                1 if n in scans else 0,
                route,
            ),
        )
    conn.commit()


def _pdf_doc(conn, tmp_path, scanned=False):
    from app import extract

    path = _pdf(tmp_path / "invented.pdf", scanned_page=scanned)
    with pymupdf.open(str(path)) as d:
        count = d.page_count
    got = extract.extract_batch(
        str(path), 1, count
    )  # the real extraction: the pages and their stored tables
    _add(
        conn,
        "doc_tp1",
        path,
        "invented.pdf",
        {r[0]: r[1] for r in got},
        stored={r[0]: r[5] for r in got},
    )
    return "doc_tp1"


def test_a_pdf_table_is_stored_row_by_row_with_headers_and_page(aim_db, tmp_path):
    doc = _pdf_doc(aim_db, tmp_path)
    got = table_parts.read_document(doc)
    assert got["rows"] == 2
    rows = [p for p in DP.of(aim_db, doc) if p["kind"] == table_parts.KIND_ROW]
    assert [r["page_no"] for r in rows] == [1, 1]
    assert (
        rows[0]["text"] == "Item: Pump P-1 | Design pressure: 12 bar | Material: A105"
    )
    assert rows[0]["method"] == DP.FILE


def test_a_search_for_a_cell_value_returns_that_row_with_its_headers(aim_db, tmp_path):
    doc = _pdf_doc(aim_db, tmp_path)
    table_parts.read_document(doc)
    hits = part_search.search(aim_db, "316L", {doc})
    assert [h["kind"] for h in hits] == ["table_row"]
    assert (
        "Design pressure: 20 bar" in hits[0]["text"]
        and "Item: Flange F-2" in hits[0]["text"]
    )
    assert hits[0]["says"] == "table row, page 1"
    assert "page 1" in hits[0]["label"]
    by_header = part_search.search(aim_db, "design pressure of the pump", {doc})
    assert by_header[0]["kind"] == "table_row" and "Pump P-1" in by_header[0]["text"]


def test_a_formula_is_stored_with_its_variables_and_found_by_a_meaning(
    aim_db, tmp_path
):
    doc = _pdf_doc(aim_db, tmp_path)
    table_parts.read_document(doc)
    f = [p for p in DP.of(aim_db, doc) if p["kind"] == table_parts.KIND_FORMULA]
    assert len(f) == 1 and f[0]["page_no"] == 1
    assert table_parts.variables_of(f[0]["text"]) == {
        "P": "design pressure",
        "D": "outside diameter",
    }
    hit = part_search.search(aim_db, "outside diameter", {doc})[0]
    assert hit["kind"] == "formula" and hit["says"] == "formula, page 1"


def test_formula_parser_takes_a_where_paragraph_over_lines_and_skips_label_lines():
    got = table_parts.formulas_in(TEXT_FORMULA)
    assert got[0]["variables"] == {
        "P": "design pressure",
        "D": "outside diameter",
        "S": "allowable stress",
    }
    assert (
        table_parts.formulas_in(
            "Design pressure: 12 bar\nRating = 150\nSet pressure = 10 barg"
        )
        == []
    )


def test_a_scanned_page_is_disclosed_as_not_read(aim_db, tmp_path):
    doc = _pdf_doc(aim_db, tmp_path, scanned=True)
    table_parts.read_document(doc)
    got = table_parts.not_read(aim_db, doc)
    assert [g["page"] for g in got] == [2]
    assert got[0]["why"] in (table_parts.WHY_SCAN, table_parts.WHY_BLANK)
    assert "not read" in got[0]["why"]


def test_a_word_table_is_stored_with_headers_and_found(aim_db, tmp_path):
    body = (
        B.para("Invented Word paper.")
        + B.table(TABLE)
        + B.para("t = P * D / (2 * S)")
        + B.para("where P is the design pressure")
    )
    path = B.build(tmp_path / "invented.docx", body)
    _add(
        aim_db,
        "doc_tp2",
        path,
        "invented.docx",
        {1: "Invented Word paper."},
        pagination="flow",
    )
    got = table_parts.read_document("doc_tp2")
    assert got["rows"] == 2 and got["formulas"] == 1
    hit = part_search.search(aim_db, "A105", {"doc_tp2"})[0]
    assert (
        hit["text"] == "Item: Pump P-1 | Design pressure: 12 bar | Material: A105"
        and hit["says"] == "table row, page 1"
    )
    assert part_search.search(
        aim_db, "design pressure", {"doc_tp2"}, origins=("author_file",)
    )


def test_reading_is_once_per_file_and_the_switch_is_a_way_back(
    aim_db, tmp_path, monkeypatch
):
    doc = _pdf_doc(aim_db, tmp_path)
    assert table_parts.read_document(doc) is not None
    assert table_parts.read_document(doc) is None  # the marker row: not read again
    monkeypatch.setattr(settings, "table_formula_reading_enabled", False)
    DP.drop(aim_db, doc, DP.TABLE_KINDS)
    assert table_parts.read_document(doc) is None
    assert DP.of(aim_db, doc) == []


def test_the_text_index_the_reviews_and_whole_document_readings_do_not_change(
    aim_db, tmp_path
):
    doc = _pdf_doc(aim_db, tmp_path)
    pages = [(1, "Invented page text.")]
    table_parts.read_document(doc)
    assert (
        DP.folded(aim_db, doc, pages) == pages
    )  # table rows and formulas are not folded into the text index
    assert part_search.readings_of(aim_db, doc, {doc}) == []
    assert DP.request_index(aim_db, doc) is False
    from app.aim_review import parts as P

    class Paper:
        def __init__(self):
            self.pages = {1: "x"}

    paper = Paper()
    P._merge(paper, DP.of(aim_db, doc))
    assert paper.readings == {} and paper.read_spans == []


# ------------------------------------------------------------------------------------------ review of 9ecfbd24


@pytest.mark.parametrize(
    "line",
    [
        "Flow = 120 m3/h",
        "Q = 50 m3/h",
        "Size = 2 in (DN50)",
        "Class = 150 (PN20)",
        "Rev = A (IFC)",
        "TAG = P-101A/B",
        "MDMT = -46 C / -50 F",
        "NPSHr = 3.2 m (at rated flow)",
        "Range = 10 - 20 bar",
        "Trim = SS + Stellite",
        "Material = A105 + HFS",
        "Type = API 610 / ISO 13709",
        "Remarks = N/A",
        "Q = 50 m3 / h",
        "Size = DN50/DN80",
    ],
)
def test_a_datasheet_value_line_is_not_a_formula(line):
    assert table_parts.formulas_in(line) == []


@pytest.mark.parametrize(
    "line",
    [
        "t = P * D / (2 * S)",
        "t = P*D/(2*S*E+2*y*P)",
        "Q = m * cp * dT",
        "A = pi * d^2 / 4",
        "L = P + 5",
        "P = F/A",
        "v = Q/A",
        "t = PD/2S",
        "E = m * c^2",
    ],
)
def test_a_real_formula_is_still_a_formula(line):
    assert len(table_parts.formulas_in(line)) == 1


def _picture(conn, doc):
    with conn:
        DP.put(
            conn,
            doc,
            "picture",
            1,
            method=DP.CLAUDE_MCP,
            state=DP.READ,
            page_no=1,
            text="a sketch reading 316L",
            file_sha256=_hex(doc),
        )


def test_the_compare_material_leaves_table_rows_out(aim_db, tmp_path):
    from app import chat_documents_compare as C

    doc = _pdf_doc(aim_db, tmp_path)
    table_parts.read_document(doc)
    _picture(aim_db, doc)
    text = " ".join(C.readings(doc).values())
    assert (
        "sketch reading" in text
        and "Design pressure" not in text
        and "outside diameter" not in text
    )


def test_the_reading_route_lists_no_table_part_and_search_says_what_a_hit_is(
    aim_db, tmp_path
):
    from fastapi.testclient import TestClient

    from app.main import app

    doc = _pdf_doc(aim_db, tmp_path)
    table_parts.read_document(doc)
    _picture(aim_db, doc)
    client = TestClient(app)
    body = client.get(f"/api/documents/{doc}/reading").json()
    kinds = {p["kind"] for pg in body["pages"] for p in pg["parts"]} | {
        p["kind"] for p in body["parts_with_no_page"]
    }
    assert kinds == {"picture"} and set(body["part_counts"]) == {"picture"}
    hits = client.get("/api/document-parts/search", params={"q": "316L"}).json()["hits"]
    row = next(h for h in hits if h["kind"] == "table_row")
    assert row["says"] == "table row, page 1"


def test_the_origin_and_kind_filters_are_made_in_sql(aim_db, tmp_path):
    doc = _pdf_doc(aim_db, tmp_path)
    table_parts.read_document(doc)
    _picture(aim_db, doc)
    seen: list[str] = []
    aim_db.set_trace_callback(seen.append)
    ai = part_search.search(
        aim_db, "316L", {doc}, origins=(part_search.AI_INTERPRETATION,)
    )
    aim_db.set_trace_callback(None)
    assert [h["kind"] for h in ai] == ["picture"]
    assert any("method != 'file'" in q for q in seen)
    assert [
        h["kind"]
        for h in part_search.search(aim_db, "316L", {doc}, exclude_kinds=DP.TABLE_KINDS)
    ] == ["picture"]
    assert {h["kind"] for h in part_search.search(aim_db, "316L", {doc})} == {
        "picture",
        "table_row",
    }


def test_chat_picture_slots_leave_table_rows_out(aim_db, tmp_path, monkeypatch):
    from app import chat_tools

    doc = _pdf_doc(aim_db, tmp_path)
    table_parts.read_document(doc)
    monkeypatch.setattr(chat_tools, "connect", lambda: aim_db)
    assert chat_tools.picture_readings(frozenset({doc}), query="316L") == []


def test_a_long_document_says_the_whole_range_past_the_limit_is_not_read(monkeypatch):
    monkeypatch.setattr(table_parts, "MAX_PAGES", 2)
    pages = dict.fromkeys(range(1, 6), "An invented page of running text.")
    found = table_parts.read_pdf(pages)
    assert [n for n, _w in found["unread"]] == [3]
    assert "pages 3 to 5" in found["unread"][0][1]


def test_a_blank_page_is_not_called_a_scan_unless_it_was_routed_to_recognition():
    pages = {1: "An invented page of running text.", 2: "", 3: ""}
    found = dict(table_parts.read_pdf(pages, scans=frozenset({3}))["unread"])
    assert found == {2: table_parts.WHY_BLANK, 3: table_parts.WHY_SCAN}


def test_word_rows_after_a_blank_row_keep_their_own_page(tmp_path, monkeypatch):
    from app import docx_reader

    body = B.table([*TABLE, ["", "", ""], ["Valve V-3", "30 bar", "WCB"]])
    path = B.build(tmp_path / "invented.docx", body)
    real = docx_reader.read_structure

    def paged(p, *a, **k):
        st = real(p, *a, **k)
        for b in st.blocks:
            if b.kind == docx_reader.KIND_TABLE:
                b.row_pages = [
                    1,
                    1,
                    1,
                    2,
                    2,
                ]  # the blank row (index 3) is on page 2, as is the last row
        return st

    monkeypatch.setattr(docx_reader, "read_structure", paged)
    found = table_parts.read_word(str(path))
    assert found["rows"][-1] == (
        2,
        "Item: Valve V-3 | Design pressure: 30 bar | Material: WCB",
    )
    assert [p for p, _t in found["rows"]][:2] == [1, 1]


# ------------------------------------------------------------------------------------------ follow-up (non-blocking items)


def test_the_review_pages_picture_set_leaves_table_rows_out(aim_db, tmp_path):
    from app import aim_review_pages

    doc = _pdf_doc(aim_db, tmp_path)
    table_parts.read_document(doc)
    assert [
        p for p in DP.of(aim_db, doc) if p["kind"] == "table_row" and p["page_no"] == 1
    ]  # rows sit on page 1
    assert 1 not in aim_review_pages._library(aim_db, doc)["pictures"]
    _picture(aim_db, doc)
    assert (
        1 in aim_review_pages._library(aim_db, doc)["pictures"]
    )  # a real picture reading still counts


def test_the_review_part_count_leaves_table_rows_out(aim_db, tmp_path):
    from types import SimpleNamespace

    from app.aim_review import parts as P

    doc = _pdf_doc(aim_db, tmp_path)
    table_parts.read_document(doc)
    calls: list = []
    model = SimpleNamespace(meter=SimpleNamespace(calls=calls))
    P._record(model, DP.of(aim_db, doc), {})
    assert calls[-1].code == "no part to read"
    _picture(aim_db, doc)
    P._record(model, DP.of(aim_db, doc), {})
    assert calls[-1].code == "picture: 1 read"


def test_a_text_page_with_no_stored_table_state_is_not_read_and_says_so():
    pages = {
        1: "An invented page of running text.",
        2: "Another invented page of text.",
    }
    stored = {1: None, 2: None}
    found = table_parts.read_pdf(pages, stored, legacy=frozenset({1}))
    assert found["unread"] == [(1, table_parts.WHY_LEGACY)]
    assert "extracted before tables were stored" in table_parts.WHY_LEGACY
    assert (
        table_parts.read_pdf(pages, stored)["unread"] == []
    )  # a page extracted with the table reader and holding none


def test_the_stored_pages_of_an_old_extraction_are_listed_as_not_read(aim_db, tmp_path):
    path = _pdf(tmp_path / "invented.pdf")
    _add(
        aim_db,
        "doc_tp3",
        path,
        "invented.pdf",
        {1: "An invented page of running text."},
        route=None,
    )
    table_parts.read_document("doc_tp3")
    assert table_parts.not_read(aim_db, "doc_tp3") == [
        {"page": 1, "why": table_parts.WHY_LEGACY}
    ]


# ------------------------------------------------------------------------------ local chat reads the rows, backfill


DATASHEET = [
    ["Tag", "Set pressure", "Orifice", "Rating"],
    ["Relief A", "12 barg", "Orifice J", "150 x 300"],
    ["Relief B", "18 barg", "Orifice L", "300 x 300"],
]


def _datasheet(conn, tmp_path, *, route="v1", with_tables=True):
    """An invented relief valve datasheet: a title line, then a ruled table (stored as extraction stores it)."""
    from app import extract

    path = tmp_path / "datasheet.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 60), "Invented relief valve datasheet", fontsize=12)
    for r, row in enumerate(DATASHEET):
        for c, cell in enumerate(row):
            rect = pymupdf.Rect(
                60 + c * 110, 100 + r * 24, 60 + (c + 1) * 110, 100 + (r + 1) * 24
            )
            page.draw_rect(rect, width=0.8)
            page.insert_text((rect.x0 + 4, rect.y0 + 16), cell, fontsize=10)
    doc.save(str(path))
    doc.close()
    got = extract.extract_batch(str(path), 1, 1)
    _add(
        conn,
        "doc_ds1",
        path,
        "datasheet.pdf",
        {1: got[0][1]},
        stored={1: got[0][5] if with_tables else None},
        route=route,
    )
    return "doc_ds1"


def _drain() -> int:
    n = 0
    while table_parts.backfill_one() and n < 50:
        n += 1
    return n


def _title_only_search(monkeypatch, doc, text="Invented relief valve datasheet"):
    from app import answer, answerability
    from app import search as search_mod

    title = {
        "chunk_id": "c-title", "document_id": doc, "filename": "datasheet.pdf", "section": None, "page_start": 1, "page_end": 1,
        "locator": None, "text": text, "score": 0.4, "identifier_hits": [], "numeric_hits": [],
        "phrase_hits": [], "text_source": "extracted", "ocr_min_conf": None, "ocr_alphabet_violations": 0,
        "ocr_alphabet_sample": None, "context": "", "conflicts": [], "defines_term": False, "heading_declares": False,
    }  # fmt: skip
    found = {
        "hits": [title],
        "mode": "keyword",
        "reranked": False,
        "timings": {},
        "total": 1,
        "seconds": 0.0,
        "shortlist_excluded": [],
    }
    monkeypatch.setattr(search_mod, "search", lambda *a, **k: found)
    monkeypatch.setattr(
        answerability, "judge", lambda q, r, v, p: v
    )  # no model is asked
    return answer


def test_the_local_chat_gets_the_matching_table_row_with_its_page(
    aim_db, tmp_path, monkeypatch
):
    doc = _datasheet(aim_db, tmp_path)
    table_parts.read_document(doc)
    answer = _title_only_search(monkeypatch, doc)
    result = answer.answer(
        "What is the set pressure of Relief B?",
        allowed_document_ids=frozenset({doc}),
        tier="extract",
    )
    shown = " ".join(p["text"] for p in result["passages"])
    assert (
        "(table row, page 1)" in shown
        and "Set pressure: 18 barg" in shown
        and "Orifice: Orifice L" in shown
    )
    assert result["passages"][0]["page_start"] == 1


def test_a_document_from_before_the_change_gets_its_rows_from_the_idle_backfill(
    aim_db, tmp_path
):
    doc = _datasheet(aim_db, tmp_path)
    assert [
        p for p in DP.of(aim_db, doc) if p["kind"] == "table_row"
    ] == []  # no reading yet: held before the change
    steps = _drain()  # one document per step; the other invented documents of the fixture have no file and are marked done
    total = aim_db.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    assert 1 <= steps <= total
    rows = [p for p in DP.of(aim_db, doc) if p["kind"] == "table_row"]
    assert len(rows) == 2 and rows[0]["page_no"] == 1
    assert (
        table_parts.backfill_one() is False
    )  # nothing waits any more: never read twice


def test_the_backfill_stops_with_the_switch_and_marks_a_file_that_breaks(
    aim_db, tmp_path, monkeypatch
):
    doc = _datasheet(aim_db, tmp_path)
    monkeypatch.setattr(settings, "table_formula_reading_enabled", False)
    assert table_parts.backfill_one() is False and DP.of(aim_db, doc) == []
    monkeypatch.setattr(settings, "table_formula_reading_enabled", True)
    monkeypatch.setattr(
        table_parts,
        "read_pdf",
        lambda *a, **k: (_ for _ in ()).throw(ValueError("broken")),
    )
    assert _drain() >= 1  # a broken file is marked done, not tried again
    assert table_parts.backfill_one() is False
    marker = next(p for p in DP.of(aim_db, doc) if p["kind"] == "table_read_done")
    assert marker["reason"].startswith("not read")


def test_when_no_row_matches_the_answer_says_what_could_not_be_read(
    aim_db, tmp_path, monkeypatch
):
    doc = _datasheet(
        aim_db, tmp_path, with_tables=False, route=None
    )  # a page extracted before tables were stored
    table_parts.read_document(doc)
    answer = _title_only_search(monkeypatch, doc)
    result = answer.answer(
        "What is the set pressure of Relief B?",
        allowed_document_ids=frozenset({doc}),
        tier="extract",
    )
    said = " ".join(result.get("notices") or [])
    assert (
        "No table row could be given" in said
        and "could not be read" in said
        and "page 1" in said
    )


def test_a_question_no_row_holds_is_told_so_not_given_a_title(
    aim_db, tmp_path, monkeypatch
):
    doc = _datasheet(aim_db, tmp_path)
    table_parts.read_document(doc)
    answer = _title_only_search(monkeypatch, doc)
    result = answer.answer(
        "What is the capacity of the valve?",
        allowed_document_ids=frozenset({doc}),
        tier="extract",
    )
    assert "none of its 2 table rows holds the words of your question" in " ".join(
        result.get("notices") or []
    )


def test_a_document_the_caller_may_not_read_gives_no_row(aim_db, tmp_path):
    doc = _datasheet(aim_db, tmp_path)
    table_parts.read_document(doc)
    assert (
        table_parts.question_hits(
            aim_db, "set pressure of Relief B", frozenset({"another"}), None
        )
        == []
    )
    assert (
        table_parts.question_hits(
            aim_db, "set pressure of Relief B", frozenset({doc}), "another"
        )
        == []
    )


# ------------------------------------------------------------------------------------------ review of 546fc8dc


def _break_the_reader(monkeypatch):
    monkeypatch.setattr(
        table_parts,
        "read_pdf",
        lambda *a, **k: (_ for _ in ()).throw(ValueError("broken")),
    )


def _age_the_markers(conn):
    with conn:
        conn.execute(
            "UPDATE document_parts SET at = '2020-01-01T00:00:00+00:00' WHERE kind = 'table_read_done'"
        )


def test_a_failed_reading_is_said_as_a_failure_never_as_no_table(
    aim_db, tmp_path, monkeypatch
):
    doc = _datasheet(aim_db, tmp_path)
    _break_the_reader(monkeypatch)
    _drain()
    marker = next(p for p in DP.of(aim_db, doc) if p["kind"] == "table_read_done")
    assert marker["state"] == DP.FAILED and marker["reason"].startswith("not read")
    said = table_parts.cannot_read(
        aim_db,
        frozenset({doc}),
        None,
        "Invented relief valve datasheet",
        "What is the set pressure?",
    )
    assert "its tables could not be read" in said and "no table was found" not in said
    answer = _title_only_search(monkeypatch, doc)
    result = answer.answer(
        "What is the set pressure of Relief B?",
        allowed_document_ids=frozenset({doc}),
        tier="extract",
    )
    assert "its tables could not be read" in " ".join(result.get("notices") or [])


def test_a_document_with_no_table_is_told_no_table_was_found(aim_db, tmp_path):
    path = _pdf(tmp_path / "plain.pdf")
    _add(
        aim_db,
        "doc_pl1",
        path,
        "plain.pdf",
        {1: "An invented page of running text, no table."},
        stored={1: None},
    )
    table_parts.read_document("doc_pl1")
    said = table_parts.cannot_read(
        aim_db,
        frozenset({"doc_pl1"}),
        None,
        "Invented plain paper",
        "What is the rating in the table?",
    )
    assert "no table was found in it" in said


def test_a_short_prose_answer_and_a_non_table_question_get_no_table_notice(
    aim_db, tmp_path, monkeypatch
):
    doc = _datasheet(aim_db, tmp_path)
    table_parts.read_document(doc)
    prose = "The vessel shall be hydrotested at 1.5 times the design pressure."
    assert table_parts.looks_like_title(
        "Invented relief valve datasheet"
    ) and not table_parts.looks_like_title(prose)
    assert (
        table_parts.cannot_read(
            aim_db, frozenset({doc}), None, prose, "What is the capacity of the valve?"
        )
        is None
    )
    assert (
        table_parts.cannot_read(
            aim_db,
            frozenset({doc}),
            None,
            "Invented relief valve datasheet",
            "Who wrote this paper?",
        )
        is None
    )
    answer = _title_only_search(monkeypatch, doc, text=prose)
    result = answer.answer(
        "What is the capacity of the valve?",
        allowed_document_ids=frozenset({doc}),
        tier="extract",
    )
    assert not any("No table row" in n for n in result.get("notices") or [])
    answer = _title_only_search(monkeypatch, doc)
    result = answer.answer(
        "Who wrote this paper?", allowed_document_ids=frozenset({doc}), tier="extract"
    )
    assert not any("No table row" in n for n in result.get("notices") or [])


def test_a_failed_reading_is_retried_once_later_and_then_left(
    aim_db, tmp_path, monkeypatch
):
    doc = _datasheet(aim_db, tmp_path)
    _break_the_reader(monkeypatch)
    _drain()
    assert (
        table_parts.backfill_one() is False
    )  # a fresh failure is not tried again at once
    _age_the_markers(aim_db)
    assert _drain() >= 1  # the one retry: it fails again
    assert (
        next(p for p in DP.of(aim_db, doc) if p["kind"] == "table_read_done")["part_no"]
        == 2
    )
    _age_the_markers(aim_db)
    assert _drain() == 0  # final after the second failure
    assert (
        next(p for p in DP.of(aim_db, doc) if p["kind"] == "table_read_done")["part_no"]
        == 2
    )


def test_a_retry_that_works_replaces_the_failure_with_the_rows(
    aim_db, tmp_path, monkeypatch
):
    doc = _datasheet(aim_db, tmp_path)
    with monkeypatch.context() as m:
        _break_the_reader(m)
        _drain()
    _age_the_markers(aim_db)
    assert table_parts.backfill_one() is True
    assert len([p for p in DP.of(aim_db, doc) if p["kind"] == "table_row"]) == 2
    assert [
        p["state"] for p in DP.of(aim_db, doc) if p["kind"] == "table_read_done"
    ] == [DP.NO_TEXT]


def test_a_row_passage_keeps_its_page_and_text_through_the_answer_payload(
    aim_db, tmp_path
):
    from app import answer, passages

    doc = _datasheet(aim_db, tmp_path)
    table_parts.read_document(doc)
    hits = table_parts.question_hits(
        aim_db, "set pressure of Relief B", frozenset({doc})
    )
    hit = next(h for h in hits if "Relief B" in h["text"])
    assert hit["chunk_id"].startswith("table-row:")
    assert (
        passages.expand_passage(hit["chunk_id"], doc) == {}
    )  # not a chunk: nothing to expand
    shown = answer._passage_payload(hit, "set pressure of Relief B")
    assert shown["page_start"] == 1 and shown["page_end"] == 1
    assert (
        "(table row, page 1)" in shown["text"]
        and "Set pressure: 18 barg" in shown["text"]
    )
