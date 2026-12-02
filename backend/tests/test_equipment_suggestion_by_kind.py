"""A procedure, study, contract or specification is not about one piece of equipment: no
equipment type is suggested for it from a running header, a section line or the body. A
datasheet keeps its suggestion, and a procedure whose OWN title names the equipment keeps it.
Invented pages only."""

from __future__ import annotations

import pytest

from app import classification
from app.config import settings

from .test_equipment_title_block import _doc, _row, temp_db  # noqa: F401


def _page(title_lines, body_line="Fill the machine with oil"):
    body = [f"Step {i}: {body_line}" for i in range(12)]
    return "\n".join([*title_lines, *body, "Page 1 of 3"])


def _suggest(doc_id):
    classification.classify_equipment_type_for_submittal(doc_id)
    return _row(doc_id)["equipment_type"]


@pytest.mark.parametrize("switch", [True, False])
def test_a_procedure_with_a_compressor_in_its_header_gets_no_suggestion(monkeypatch, switch):
    monkeypatch.setattr(settings, "equipment_from_title_block_enabled", switch)
    monkeypatch.setattr(settings, "document_kind_enabled", True)
    _doc("p1", _page(["Hazard Study Procedure", "Centrifugal Compressor K-101 Unit", "Rev 0"]))
    assert _suggest("p1") is None


@pytest.mark.parametrize("switch", [True, False])
def test_a_procedure_with_a_compressor_in_the_body_gets_no_suggestion(monkeypatch, switch):
    monkeypatch.setattr(settings, "equipment_from_title_block_enabled", switch)
    monkeypatch.setattr(settings, "document_kind_enabled", False)
    _doc("p2", _page(["Hazard Study Procedure", "Rev 0"], "Trip the centrifugal compressor"))
    assert _suggest("p2") is None


@pytest.mark.parametrize("switch", [True, False])
def test_a_datasheet_with_a_pump_title_keeps_its_suggestion(monkeypatch, switch):
    monkeypatch.setattr(settings, "equipment_from_title_block_enabled", switch)
    _doc("d1", _page(["CENTRIFUGAL PUMP DATA SHEET", "Doc 1", "Rev 0"]))
    assert _suggest("d1") == "Centrifugal Pump"


@pytest.mark.parametrize("switch", [True, False])
def test_a_procedure_whose_own_title_names_a_compressor_keeps_it(monkeypatch, switch):
    monkeypatch.setattr(settings, "equipment_from_title_block_enabled", switch)
    _doc("p3", _page(["Centrifugal Compressor Start-up Procedure", "Doc 1", "Rev 0"]))
    assert _suggest("p3") == "Centrifugal Compressor"
