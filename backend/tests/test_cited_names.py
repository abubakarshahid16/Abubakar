"""The names on the missing standards list. Every shape below was seen on real papers on 24 Dec 2026; the names are public standards."""

from __future__ import annotations

import pytest

from app import cited_names, db, standards_inventory
from app.config import settings


@pytest.mark.parametrize("name,why", [
    ("ASTM 19", cited_names.NOT_COMPLETE), ("ASTM VTA 13", cited_names.NOT_COMPLETE), ("ASTM NA 10", cited_names.NOT_COMPLETE),
    ("ASTM 2487", cited_names.NOT_COMPLETE), ("EN10", cited_names.NOT_COMPLETE), ("EN-001", cited_names.NOT_COMPLETE),
    ("EN 01.02.20", cited_names.NOT_COMPLETE), ("EN00", cited_names.NOT_COMPLETE), ("ISO -0090", cited_names.NOT_COMPLETE),
    ("IEC - 10", cited_names.NOT_COMPLETE), ("ASME 28.58", cited_names.NOT_COMPLETE), ("ASME B 0052", cited_names.NOT_COMPLETE),
    ("ASME B -03", cited_names.NOT_COMPLETE), ("MR-7700", cited_names.NOT_COMPLETE),
    ("ASME 150", cited_names.PRESSURE_CLASS), ("ANSI FF 150", cited_names.PRESSURE_CLASS), ("API 5000", cited_names.PRESSURE_CLASS),
    ("NFPA 20.6.3.3.2", cited_names.CLAUSE), ("IEC 2021", cited_names.YEAR), ("API Standards", cited_names.NO_NUMBER), ("NFPA 2013", cited_names.YEAR),
    ("ASTM", cited_names.NO_NUMBER), ("Attachment 4", cited_names.OWN_PAPER), ("Job Specification 12", cited_names.OWN_PAPER),
])
def test_what_is_not_a_standards_name(name, why):
    assert cited_names.read(name) == (None, why)


@pytest.mark.parametrize("name", [
    "EN 10204", "EN 54", "EN 81-20", "ISO 9001", "ISO 2019-1", "IEC 60079", "API 610", "API STD 521", "API Spec 5L", "API 2000", "API 6D",
    "SAEP-13", "ASME B16.20", "ASME B73.1", "ASME BPVC Section VIII", "ASME VIII", "ASME PTC 10", "ASME Y14.5", "NFPA 70", "NFPA 2001",
    "ASTM F1554", "ASTM STP 425", "NACE MR0175", "MR0175", "UL 142", "BS 5839", "SAES-H-101", "TEMA Class R", "ASME BPE", "EN54-2", "EN3-7", "ISO 7-1", "ISO 37", "ISO 2016", "IEEE C37.20.1", "IEEE C62.41.2",
    "NEC 4", "F316", "C276", "MSS SP-58", "GB/T 150",
])
def test_a_real_name_stays_as_it_was_cited(name):
    assert cited_names.read(name) == (name, None)


@pytest.mark.parametrize("spellings,one", [
    (("B31.3", "ASME 31.3"), "ASME B31.3"), (("ASME 73.1",), "ASME B73.1"),
    (("NEC", "National Electrical Codes", "National Electric Code/NFPA 70"), "NFPA 70"),
    (("IEC EN 60034", "BS EN 60034", "EN60034"), "IEC 60034"), (("IEC 228",), "IEC 60228"), (("IEC34",), "IEC 60034"),
    (("ISA/IEC 62443",), "IEC 62443"), (("IOGP 619",), "IOGP S-619"), (("NACE RP0472", "NACE RP-0472"), "NACE SP0472"),
    (("IEEE C57-21",), "IEEE C57.21"), (("A312", "ASTM A312M", "ASTM A312-17"), "ASTM A312"),
    (("ASTM D2487-06", "ASTM D 2487-17"), "ASTM D2487"), (("SAEP-B-064",), "SAES-B-064"),
])
def test_one_standard_has_one_name(spellings, one):
    for name in spellings:
        assert cited_names.read(name)[0] == one, name


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    yield
    db.reset_connection()


def _list(monkeypatch, names, held=()):
    cited = [{"identifier": n, "source_type": "submittal", "document_id": f"d{i}", "filename": f"paper {i}.pdf"} for i, n in enumerate(names)]
    monkeypatch.setattr(standards_inventory, "_submittal_citations", lambda **_: cited)
    monkeypatch.setattr(standards_inventory, "_requirement_citations", lambda **_: [])
    monkeypatch.setattr(standards_inventory, "_review_citations", lambda **_: [])
    monkeypatch.setattr(standards_inventory.standards, "list_standards",
                        lambda **_: [{"id": f"h{i}", "document_id": f"h{i}", "filename": f"{h}.pdf", "document_number": h, "title": None} for i, h in enumerate(held)])
    return standards_inventory.cited_but_not_held(allowed_document_ids=frozenset())


def test_the_list_joins_spellings_and_leaves_form_lines_out(library, monkeypatch):
    rows = _list(monkeypatch, ["ASTM VTA 13", "B31.3", "ASME B31.3", "ASME 31.3", "ASTM D2487-06", "ASTM D2487-17", "EN 10204"])
    assert {r["identifier"]: len(r["cited_by"]) for r in rows} == {"ASME B31.3": 3, "ASTM D2487": 2, "EN 10204": 1}


def test_a_request_made_under_the_old_spelling_is_still_shown(library, monkeypatch):
    """Requests are kept by the name they were made under; the list now shows one name for all spellings."""
    from app import standards_acquisition

    standards_acquisition.ensure_schema()
    with db.connect() as conn:
        conn.execute("INSERT INTO standard_acquisitions (identifier_key, identifier, status, note, requested_at, updated_at)"
                     " VALUES ('A312','A312','REQUESTED','order 7','2026-12-01','2026-12-01')")
    _list(monkeypatch, ["ASTM A312M", "A312"])
    [row] = standards_acquisition.missing_standards(allowed_document_ids=frozenset())
    assert (row["identifier"], row["status"], row["note"]) == ("ASTM A312", "REQUESTED", "order 7")
    assert standards_acquisition.mark_requested("A312", user_id="u", note=None, allowed_document_ids=frozenset())["identifier"] == "ASTM A312"


def test_a_standard_held_under_its_proper_name_is_not_missing_under_a_misspelt_one(library, monkeypatch):
    assert _list(monkeypatch, ["SAEP-B-064", "ASME 31.3"], held=["SAES-B-064", "ASME B31.3"]) == []
