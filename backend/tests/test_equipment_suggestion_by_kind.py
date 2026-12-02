"""A procedure, study, contract or specification is not about one piece of equipment: no
equipment type is used for it from a running header, a section line or the body. A
datasheet keeps its type, and a procedure whose OWN title names the equipment keeps it, with
or without a document number, with an engineer-confirmed kind, or on a two-line title. Old
stored rows are ignored when read (no write). Invented pages only."""

from __future__ import annotations

import pytest

from app import agent_review_kind, classification, db
from app.aim_review import library
from app.config import settings

from .test_equipment_title_block import _doc, _row, temp_db  # noqa: F401


@pytest.fixture(autouse=True)
def guard_on(monkeypatch):
    """The suite pins the way-back switch off (env_isolation.LOCK3_PINNED); these tests are about it on."""
    monkeypatch.setattr(settings, "equipment_guess_by_kind_enabled", True)


def _page(title_lines, body_line="Fill the machine with oil"):
    body = [f"Step {i}: {body_line}" for i in range(12)]
    return "\n".join([*title_lines, *body, "Page 1 of 3"])


def _suggest(doc_id):
    classification.classify_equipment_type_for_submittal(doc_id)
    return _row(doc_id)["equipment_type"]


def _kind_row(doc_id, kind, state):
    conn = db.connect()
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO document_kinds (document_id, kind, state, evidence, routed_at) VALUES (?,?,?,?,?)",
            (doc_id, kind, state, "{}", "2026-12-02"))


def _store_old(doc_id, equipment):
    conn = db.connect()
    with conn:
        conn.execute("UPDATE document_classification SET equipment_type=? WHERE document_id=?",
                     (equipment, doc_id))


#: The owner's fault (2 Dec 2026): a procedure with a compressor line next to its title. Never weakened:
#: the compressor line directly under the title, above it, and a title that names no equipment.
HEADER_VARIANTS = {
    "under": ["Hazard Study Procedure", "Centrifugal Compressor K-101 Unit", "Rev 0"],
    "above": ["Centrifugal Compressor K-101 Unit", "Hazard Study Procedure", "Rev 0"],
    "sil": ["SIL Assessment Procedure", "Compressor Unit K-101", "Rev 0"],
}


@pytest.mark.parametrize("switch", [True, False])
@pytest.mark.parametrize("variant", sorted(HEADER_VARIANTS))
def test_a_procedure_with_a_compressor_in_its_header_gets_no_suggestion(monkeypatch, switch, variant):
    monkeypatch.setattr(settings, "equipment_from_title_block_enabled", switch)
    monkeypatch.setattr(settings, "document_kind_enabled", True)
    _doc("p1", _page(HEADER_VARIANTS[variant]))
    assert _suggest("p1") is None
    # the same paper with an OLD stored type: a review ignores it and the header hides it
    _store_old("p1", "Centrifugal Compressor")
    record = classification.of_document("p1")
    assert classification.equipment_type_used("p1", record) is False
    assert agent_review_kind.read_equipment("p1", frozenset({"p1"}))[0] is None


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


@pytest.mark.parametrize("switch", [True, False])
@pytest.mark.parametrize("number", ["Doc. No.: ABC-PD-0001", "Doc. No.: ABC-SP-0007"])
def test_a_numbered_procedure_or_spec_whose_title_names_the_equipment_keeps_it(monkeypatch, switch, number):
    monkeypatch.setattr(settings, "equipment_from_title_block_enabled", switch)
    _doc("n1", _page(["Centrifugal Pump Commissioning Procedure", number, "Rev 0"]))
    assert _suggest("n1") == "Centrifugal Pump"


def test_a_numbered_procedure_with_a_compressor_only_in_a_header_gets_nothing():
    _doc("n2", _page(["Commissioning Procedure", "Doc. No.: ABC-PD-0002",
                      "Centrifugal Compressor K-101 Unit"]))
    assert _suggest("n2") is None


def test_a_datasheet_page_with_a_specification_number_keeps_its_type():
    _doc("n3", _page(["CENTRIFUGAL PUMP DATA SHEET", "Doc. No.: ABC-SP-0009", "Rev 0"]))
    assert _suggest("n3") == "Centrifugal Pump"


def test_an_engineer_confirmed_procedure_kind_still_reads_its_own_title():
    _doc("c1", _page(["Centrifugal Pump Commissioning Procedure", "Rev 0"]))
    _kind_row("c1", "procedure", "confirmed")
    assert _suggest("c1") == "Centrifugal Pump"
    _doc("c2", _page(["Commissioning Procedure", "Rev 0"], "Trip the centrifugal pump"))
    _kind_row("c2", "procedure", "confirmed")
    assert _suggest("c2") is None


def test_a_two_line_title_gets_no_stored_type_the_safe_side():
    """Line shape cannot tell it from a header line under the title; the AI identity step names the equipment."""
    _doc("t1", "\n".join(["CENTRIFUGAL PUMP P-101", "COMMISSIONING PROCEDURE", "Rev 0",
                          *[f"Step {i}: Fill the machine" for i in range(10)]]))
    assert _suggest("t1") is None


def test_a_decided_drawing_keeps_its_type_over_a_stored_procedure_guess():
    _doc("m2", _page(["Pump General Arrangement Drawing", "Rev 0"]))
    _kind_row("m2", "procedure", "suggested")
    _store_old("m2", "Centrifugal Pump")
    assert classification.equipment_type_used("m2", classification.of_document("m2")) is True


def test_only_a_decided_not_guessed_kind_outranks_the_stored_guess():
    """A guessed kind (here a datasheet read from the equipment line alone) never outranks a stored procedure guess."""
    from app import document_kind
    text = "Centrifugal Compressor K-101 Unit\nRev 0\n" + "\n".join(f"Step {i}" for i in range(12))
    decided = document_kind.decide_document_kind([{"page_no": 1, "text": text}])
    # the premise: this cover really is decided as a GUESSED datasheet (from the equipment line alone)
    assert decided.guess is True and decided.kind == "datasheet" and decided.method == "title_equipment"
    _doc("m3", text)
    _kind_row("m3", "procedure", "suggested")
    _store_old("m3", "Centrifugal Compressor")
    assert classification.equipment_type_used("m3", classification.of_document("m3")) is False


def test_a_decided_datasheet_outranks_a_stored_guess_of_another_kind():
    _doc("m1", _page(["CENTRIFUGAL PUMP DATA SHEET", "Rev 0"]))
    _kind_row("m1", "procedure", "suggested")
    _store_old("m1", "Centrifugal Pump")
    assert classification.equipment_type_used("m1", classification.of_document("m1")) is True


def test_an_old_stored_type_on_a_procedure_is_ignored_when_read(monkeypatch):
    """An old row (written before the rule) is not rewritten; the readers ignore it."""
    _doc("o1", _page(["Commissioning Procedure", "Rev 0"], "Trip the centrifugal compressor"))
    _store_old("o1", "Centrifugal Compressor")
    record = classification.of_document("o1")
    record = {**record, "equipment_type_used": classification.equipment_type_used("o1", record)}
    assert record["equipment_type"] == "Centrifugal Compressor" and record["equipment_type_used"] is False
    assert agent_review_kind.read_equipment("o1", frozenset({"o1"}))[0] is None
    monkeypatch.setattr(settings, "equipment_guess_by_kind_enabled", False)
    assert classification.equipment_type_used("o1", classification.of_document("o1")) is True


def test_an_old_stored_type_gives_no_compressor_books_in_the_plan():
    _doc("o2", _page(["Commissioning Procedure", "Rev 0"], "Trip the centrifugal compressor"))
    _kind_row("o2", "procedure", "suggested")
    _store_old("o2", "Centrifugal Compressor")
    _kind, type_id, _how = library.stored_reading(db.connect(), "o2", frozenset({"o2"}))
    assert type_id is None


def test_a_datasheet_keeps_its_stored_type_when_read():
    _doc("o4", _page(["CENTRIFUGAL PUMP DATA SHEET", "Rev 0"]))
    _store_old("o4", "Centrifugal Pump")
    assert classification.equipment_type_used("o4", classification.of_document("o4")) is True


def test_a_confirmed_type_is_always_used():
    _doc("o3", _page(["Commissioning Procedure", "Rev 0"]), confirmed=True)
    assert classification.equipment_type_used("o3", classification.of_document("o3")) is True


def test_the_way_back_switch_restores_the_old_body_fallback(monkeypatch):
    monkeypatch.setattr(settings, "equipment_guess_by_kind_enabled", False)
    monkeypatch.setattr(settings, "document_kind_enabled", False)
    monkeypatch.setattr(settings, "equipment_from_title_block_enabled", False)
    _doc("w1", _page(["Hazard Study Procedure", "Rev 0"], "Trip the centrifugal compressor"))
    assert _suggest("w1") == "Centrifugal Compressor"
