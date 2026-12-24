"""The missing-standards list reads each held name once and each paper once (24 Dec 2026), with the same answers as before."""

from __future__ import annotations

import random

import pytest

from app import access, applicability, standards_inventory
from app.db import connect
from app.standard_finder import StandardFinder

NAMES = [
    "API 610",
    "API RP 520 Pt-1",
    "API 520 Part 1",
    "API 520 Part 2",
    "API-RP-520 PT1",
    "API 65",
    "API 650",
    "API650",
    "ASME B16.5",
    "ASME-B16-47",
    "ASME B16.47",
    "ASME VIII DIV. 1",
    "ASME Sec VIII Div.1",
    "NACE MR0175",
    "ISO 15156",
    "ISO 15156-2",
    "SAES-L-100",
    "saes l 100",
    "SAES-L-1000",
    "STD-Q-210",
    "STD-Q-210_Ed2024",
    "House Rule",
    "HOUSE-RULE",
    "IEC 61511",
    "IEC 61511-1",
    "",
    "  ",
    "HVAC",
]


def _library(rng: random.Random, size: int) -> list[dict]:
    return [
        {
            "id": f"d{i}",
            "document_number": rng.choice([None, *NAMES]),
            "filename": rng.choice(["", "x.pdf", *[f"{n}.pdf" for n in NAMES], *NAMES]),
        }
        for i in range(size)
    ]


@pytest.mark.parametrize("seed", range(40))
def test_the_finder_gives_the_same_entry_as_find_standard(seed):
    rng = random.Random(seed)
    library = _library(rng, rng.randint(0, 25))
    finder = StandardFinder(library)
    for name in [*NAMES, *(f"{n} 3rd edition" for n in NAMES)]:
        assert finder.find(name) is applicability.find_standard(library, name), (
            seed,
            name,
        )
        assert finder.find(name) is applicability.find_standard(
            library, name
        )  # and when asked again


@pytest.fixture
def papers(tmp_path, monkeypatch):
    from app.config import settings
    from app import db

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    from app import submittal_review

    db.init_db()
    submittal_review.ensure_schema()
    standards_inventory.ensure_schema()
    conn = connect()
    for doc, text in (
        ("p1", "Pumps to API 610 and ISO 15156."),
        ("p2", "Flanges to ASME B16.5."),
    ):
        with conn:
            conn.execute(
                "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at) VALUES (?,?,?,1,'x','ready','2026')",
                (doc, f"{doc}.pdf", doc),
            )
            conn.execute(
                "INSERT INTO document_classification (document_id, document_role, suggested_by) VALUES (?, 'CONTRACT_DOCUMENT', 'manual')",
                (doc,),
            )
            _chunk(conn, doc, 0, text)
    standards_inventory._citations.clear()
    yield conn
    db.reset_connection()


def _chunk(conn, doc: str, ordinal: int, text: str) -> None:
    conn.execute(
        "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash)"
        " VALUES (?, ?, 'f', ?, 1, 1, ?, 5, 'h')",
        (f"{doc}-{ordinal}", doc, ordinal, text),
    )


def _names(allowed) -> list[str]:
    return [
        row["identifier"]
        for row in standards_inventory.cited_but_not_held(
            allowed_document_ids=frozenset(allowed)
        )
    ]


def test_a_paper_is_read_once_until_its_text_changes(papers, monkeypatch):
    read = []
    real = standards_inventory.read_citations

    def read_citations(document_id, families):
        read.append(document_id)
        return real(document_id, families)

    monkeypatch.setattr(standards_inventory, "read_citations", read_citations)
    first = _names({"p1", "p2"})
    assert first == ["API 610", "ASME B16.5", "ISO 15156"] and sorted(read) == [
        "p1",
        "p2",
    ]
    assert _names({"p1", "p2"}) == first and len(read) == 2
    with papers:
        _chunk(papers, "p2", 1, "Tanks to API 650.")
    assert "API 650" in _names({"p1", "p2"}) and read[2:] == ["p2"]


def test_a_remembered_paper_is_never_shown_to_someone_who_may_not_read_it(papers):
    assert len(_names({"p1", "p2"})) == 3
    assert _names({"p2"}) == ["ASME B16.5"]
    assert _names(set()) == []


def test_the_scope_of_a_request_is_read_as_one_row(papers):
    """Python gives its turn away at every row it fetches: thousands of rows per request cost a page seconds beside a busy thread."""
    assert access.unrestricted_scope().allowed_document_ids == {"p1", "p2"}
    with papers:
        papers.execute("DELETE FROM chunks")
        papers.execute("DELETE FROM documents")
    assert access.unrestricted_scope().allowed_document_ids == frozenset()


def test_a_missing_standard_keeps_the_spelling_an_engineers_request_was_recorded_under(
    papers,
):
    """The first paper by its id names it, whatever was uploaded first: the recorded request is found under that name."""
    with papers:
        papers.execute("DELETE FROM chunks")
        _chunk(papers, "p2", 0, "Sizing to API RP 520 Pt-1.")
        _chunk(papers, "p1", 0, "Sizing to API 520 Part 1.")
        papers.execute("UPDATE documents SET rowid = rowid + 10 WHERE id = 'p1'")
    order = [r["id"] for r in papers.execute("SELECT id FROM documents ORDER BY rowid")]
    assert order == ["p2", "p1"]
    assert _names({"p1", "p2"}) == ["API 520 Part 1"]
