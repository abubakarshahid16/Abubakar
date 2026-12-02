"""Follow-up to the equipment-by-kind guard (2 Dec 2026): the classification ROUTE says whether the
stored equipment type is used, study / HAZOP / report titles stop a header line from naming the
equipment, and the applicability profile reads the same rule. Invented pages only."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import applicability, classification, db
from app.config import settings
from app.main import app

from .test_equipment_title_block import _doc, temp_db  # noqa: F401


@pytest.fixture(autouse=True)
def guard_on(monkeypatch):
    monkeypatch.setattr(settings, "equipment_guess_by_kind_enabled", True)


def _page(title_lines, body_line="Fill the machine with oil"):
    body = [f"Step {i}: {body_line}" for i in range(12)]
    return "\n".join([*title_lines, *body, "Page 1 of 3"])


def _store_old(doc_id, equipment):
    conn = db.connect()
    with conn:
        conn.execute("UPDATE document_classification SET equipment_type=? WHERE document_id=?",
                     (equipment, doc_id))


def _route(doc_id):
    return TestClient(app).get(f"/api/documents/{doc_id}/classification").json()


def test_the_route_says_false_for_a_procedure_and_true_for_a_datasheet():
    _doc("r1", _page(["Hazard Study Procedure", "Centrifugal Compressor K-101 Unit", "Rev 0"]))
    _store_old("r1", "Centrifugal Compressor")
    _doc("r2", _page(["CENTRIFUGAL PUMP DATA SHEET", "Rev 0"]))
    _store_old("r2", "Centrifugal Pump")
    assert _route("r1")["equipment_type_used"] is False
    assert _route("r2")["equipment_type_used"] is True
    assert _route("r1")["equipment_type"] == "Centrifugal Compressor"  # the row itself is not rewritten


# the owner's layouts, unchanged, with study / hazop / report title words
SHAPES = {
    "report-under": ["HAZOP Study Report", "Centrifugal Compressor K-101 Unit", "Rev 0"],
    "report-above": ["Centrifugal Compressor K-101 Unit", "HAZOP Study Report", "Rev 0"],
    "study-sil": ["SIL Assessment Study", "Compressor Unit K-101", "Rev 0"],
    "plain-report": ["Inspection Report", "Centrifugal Compressor K-101 Unit", "Rev 0"],
}


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_a_study_or_report_with_a_compressor_line_stores_no_type(shape):
    _doc("s1", _page(SHAPES[shape]))
    classification.classify_equipment_type_for_submittal("s1")
    row = db.connect().execute(
        "SELECT equipment_type FROM document_classification WHERE document_id='s1'").fetchone()
    assert row["equipment_type"] is None
    _store_old("s1", "Centrifugal Compressor")
    assert classification.equipment_type_used("s1", classification.of_document("s1")) is False


def test_a_report_whose_own_title_names_the_equipment_keeps_it():
    _doc("s2", _page(["Centrifugal Compressor Inspection Report", "Rev 0"]))
    classification.classify_equipment_type_for_submittal("s2")
    row = db.connect().execute(
        "SELECT equipment_type FROM document_classification WHERE document_id='s2'").fetchone()
    assert row["equipment_type"] == "Centrifugal Compressor"


def test_a_datasheet_is_not_touched_by_the_study_words():
    _doc("s3", _page(["CENTRIFUGAL PUMP DATA SHEET", "Rev 0"]))
    classification.classify_equipment_type_for_submittal("s3")
    row = db.connect().execute(
        "SELECT equipment_type FROM document_classification WHERE document_id='s3'").fetchone()
    assert row["equipment_type"] == "Centrifugal Pump"


def test_the_applicability_profile_ignores_an_unsupported_type():
    _doc("a1", _page(["Hazard Study Procedure", "Rev 0"], "Trip the centrifugal compressor"))
    _store_old("a1", "Centrifugal Compressor")
    assert applicability._submittal_profile("a1")["equipment_type"] is None
    _doc("a2", _page(["CENTRIFUGAL PUMP DATA SHEET", "Rev 0"]))
    _store_old("a2", "Centrifugal Pump")
    assert applicability._submittal_profile("a2")["equipment_type"] == "Centrifugal Pump"
