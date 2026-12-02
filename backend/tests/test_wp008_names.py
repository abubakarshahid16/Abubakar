"""WP008, owner 2 Dec 2026: each document split off a merged PDF is named from its OWN first page (number, revision,
title), read with the app's general title-block readers; a file-name bookmark wins; where nothing can be read the
name is "Part N - merged pages X-Y". Invented PDFs and words only.
"""

from __future__ import annotations

import pymupdf
import pytest

from app import db, merged_names, merged_split
from app.config import settings
from app.ingest import IngestionWorker
from tests.test_wp008_merged_split import _parts, _upload


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    yield tmp_path
    db.reset_connection()


def _page(doc, lines: list[str]) -> None:
    page = doc.new_page()
    for row, line in enumerate(lines):
        page.insert_text((72, 80 + 16 * row), line)


def _bundle(first_pages: list[list[str]], toc_titles: list[str] | None = None) -> bytes:
    """One two-page document per entry; its first page holds the given lines, its second a footer only."""
    doc = pymupdf.open()
    for lines in first_pages:
        _page(doc, [*lines, "Page 1 of 2"])
        _page(doc, ["Page 2 of 2"])
    toc = [[1, title, 1 + 2 * i] for i, title in enumerate(toc_titles or [])]
    if toc:
        doc.set_toc(toc)
    data = doc.tobytes()
    doc.close()
    return data


def test_a_page_names_itself_by_number_revision_and_title():
    text = (
        "Doc. No.: AB-1234-XY\nRev. 3\nTitle: Cooling Water Pump Datasheet\nPage 1 of 2"
    )
    assert (
        merged_names.from_page(text)
        == "AB-1234-XY Rev 3 - Cooling Water Pump Datasheet.pdf"
    )
    assert (
        merged_names.from_page("Inspection And Test Plan\nPage 1 of 4")
        == "Inspection And Test Plan.pdf"
    )
    assert merged_names.from_page("Page 1 of 3") is None  # a footer is never a name
    assert merged_names.from_page("Rev. 2") is None  # a revision alone names nothing
    assert merged_names.from_page("") is None


def test_names_are_short_safe_and_never_the_same_twice():
    long_title = "Title: " + " ".join(["Pressure"] * 60)
    name = merged_names.from_page(long_title)
    assert len(name) <= merged_names.MAX_CHARS and name.endswith(".pdf")
    assert (
        merged_names.from_page("Title: Pump / Motor: Data <Sheet>")
        == "Pump Motor Data Sheet.pdf"
    )
    assert merged_names.unique(["A.pdf", "B.pdf", "a.pdf", "A.pdf"]) == [
        "A.pdf",
        "B.pdf",
        "a - 2.pdf",
        "A - 3.pdf",
    ]


def test_each_part_is_named_from_its_own_first_page_or_falls_back(home):
    pages = [
        ["Doc. No.: AB-1234-XY", "Rev. 3", "Title: Cooling Water Pump Datasheet"],
        ["Inspection And Test Plan"],
        [],  # blank: falls back
        [
            "Doc. No.: AB-1234-XY",
            "Rev. 3",
            "Title: Cooling Water Pump Datasheet",
        ],  # the same name again
        ["Method Statement For Hydrotest"],
    ]
    parent = _upload(_bundle(pages), "bundle.pdf")
    IngestionWorker().process(parent)  # footer restarts: an offer, named now
    assert [p["title"] for p in _parts(parent)] == [
        "AB-1234-XY Rev 3 - Cooling Water Pump Datasheet.pdf",
        "Inspection And Test Plan.pdf",
        "Part 3 - merged pages 5-6.pdf",
        "AB-1234-XY Rev 3 - Cooling Water Pump Datasheet - 2.pdf",
        "Method Statement For Hydrotest.pdf",
    ]


def test_a_file_name_bookmark_wins(home):
    pages = [["Title: Something Else Entirely"], ["Inspection And Test Plan"]]
    parent = _upload(_bundle(pages, ["first.pdf", "second.docx"]), "bundle.pdf")
    IngestionWorker().process(parent)
    assert [p["title"] for p in _parts(parent)] == ["first.pdf", "second.docx"]


def test_a_scanned_first_page_is_named_from_its_recognised_text_when_the_split_is_accepted(
    home,
):
    pages = [
        ["Inspection And Test Plan"],
        [],
        ["Method Statement For Hydrotest"],
        ["Quality Plan"],
        ["Weld Map"],
    ]
    parent = _upload(_bundle(pages), "bundle.pdf")
    IngestionWorker().process(parent)
    assert _parts(parent)[1]["title"] == "Part 2 - merged pages 3-4.pdf"
    with db.connect() as conn:  # the app recognised the picture-only page meanwhile
        conn.execute(
            "INSERT OR REPLACE INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi,"
            " box_count, seconds, recognised_at, batch_no)"
            " VALUES (?, 3, 'Painting Procedure For Tanks', 28, 'test', 'test', 200, 1, 0.1, 'x', 0)",
            (parent,),
        )
    merged_split.accept_offer(parent)
    IngestionWorker().process(parent)
    assert _parts(parent)[1]["title"] == "Painting Procedure For Tanks.pdf"


def test_a_running_header_stamps_and_table_lines_are_never_a_title():
    """Owner, 2 Dec 2026 (71 parts named): a project's name printed atop many documents, an issue stamp, a contents line,
    an amount and a numbered row named parts wrongly; the part's own title is taken instead."""
    firsts = [
        f"Northwind Plant Upgrade\nContract No. ZX-0042\nSCHEDULE {s} - General Conditions" for s in "ABCD"
    ] + ["Northwind Plant Upgrade\nLump Sum Contract Price", "Something Else Entirely"]
    running = merged_names.running_lines(firsts)
    assert "northwind plant upgrade" in running and "something else entirely" not in running
    # a printed schedule label names the part (contract_part_names, 2 Dec 2026, action 4): the running header is left out
    assert merged_names.from_page(firsts[0], running) == "Schedule A - General Conditions.pdf"
    # the shared line is kept beside the part's own line when no label is printed: nothing a person reads in it is lost
    assert merged_names.from_page(firsts[4], running) == "Northwind Plant Upgrade - Lump Sum Contract Price.pdf"
    assert merged_names.from_page("Northwind Plant Upgrade", running) == "Northwind Plant Upgrade.pdf"  # nothing else: kept
    assert merged_names.from_page("Issued For Construction\nTable Of Contents\nPiping Material Specification") == (
        "Piping Material Specification.pdf"
    )
    assert merged_names.from_page("Scope Of Work ..........\nRate Per Hour 12.50\n1.1 Lead Engineer\n2. Scope\n1    Site Crew") is None
    assert merged_names.from_page("a\nb\nc\nd\ne\nf\nLight Vehicle Hire") is None  # far down a table page: a cell
    for title in ("3 Phase Separator", "4 Stage Compressor", "Index Of Drawings"):
        assert merged_names.from_page(title) == f"{title}.pdf"  # review A of #2059: a title opening with a number stays
    assert merged_names.from_page("Index\nPiping Class Index Book") == "Piping Class Index Book.pdf"


def test_accepting_an_offer_names_every_part_again_with_the_running_headers_known(home):
    pages = [["Northwind Plant Upgrade", f"Section {n} Requirements Book"] for n in ("One", "Two", "Three", "Four", "Five")]
    parent = _upload(_bundle(pages), "bundle.pdf")
    IngestionWorker().process(parent)
    with db.connect() as conn:  # an offer made before running headers were known
        conn.execute("UPDATE merged_pdf_parts SET title = 'Northwind Plant Upgrade.pdf' WHERE parent_id = ?", (parent,))
    merged_split.accept_offer(parent)
    IngestionWorker().process(parent)
    assert [p["title"] for p in _parts(parent)] == [
        f"Northwind Plant Upgrade - Section {n} Requirements Book.pdf" for n in ("One", "Two", "Three", "Four", "Five")
    ]


def test_a_shared_kind_of_document_keeps_its_name():
    """Review A of #2059: four inspection and test plans share their first line; it stays in each name."""
    firsts = [f"Inspection And Test Plan\nFor {k}" for k in ("Pumps", "Valves", "Vessels", "Tanks")]
    running = merged_names.running_lines(firsts)
    assert [merged_names.from_page(t, running) for t in firsts] == [
        f"Inspection And Test Plan - For {k}.pdf" for k in ("Pumps", "Valves", "Vessels", "Tanks")
    ]


def test_unique_never_repeats_a_name_and_never_takes_a_name_that_is_not_to_change():
    assert merged_names.unique(["A - 2.pdf", "A.pdf", "A.pdf"]) == ["A - 2.pdf", "A.pdf", "A - 3.pdf"]
    assert merged_names.unique(["Pump Datasheet.pdf"], taken=["Pump Datasheet.pdf"]) == ["Pump Datasheet - 2.pdf"]


def test_a_bookmark_name_and_a_made_part_never_change_when_another_part_is_named_again(home):
    """Review A of #2059: a gap part named again to a bookmark's name took the name and pushed a suffix onto the bookmark."""
    pages = [["Pump Datasheet"], ["Inspection And Test Plan"], ["Method Statement"]]
    parent = _upload(_bundle(pages), "bundle.pdf")
    IngestionWorker().process(parent)
    with db.connect() as conn:  # part 1: a gap part still unnamed; part 2: named by a file-name bookmark; part 3: already made
        conn.execute("UPDATE merged_pdf_parts SET title = 'Part 1 - merged pages 1-2.pdf', method = 'gap' WHERE parent_id = ? AND part_no = 1",
                     (parent,))  # fmt: skip
        conn.execute("UPDATE merged_pdf_parts SET title = 'Pump Datasheet.pdf', method = 'outline' WHERE parent_id = ? AND part_no = 2",
                     (parent,))  # fmt: skip
        conn.execute("UPDATE merged_pdf_parts SET title = 'Pump Datasheet - 2.pdf', state = 'duplicate' WHERE parent_id = ? AND part_no = 3",
                     (parent,))  # fmt: skip
        merged_split._rename_from_read_pages(conn, parent)
    titles = [p["title"] for p in _parts(parent)]
    assert titles[1:] == ["Pump Datasheet.pdf", "Pump Datasheet - 2.pdf"]  # unchanged
    assert titles[0] == "Pump Datasheet - 3.pdf"  # the part named again takes the free suffix
