"""W34: the books that govern an equipment type follow its sub-type.

A review whose type is a sub-type (a centrifugal pump, a dosing pump, a centrifugal compressor, an air-cooled exchanger) gets only
the governing books of that sub-type, read from `governing_standards.json` `equipment_subtypes` by the type's own taxonomy name;
a generic type ("pump", kind not stated) keeps every governing book exactly as before. Invented library entries only."""

from __future__ import annotations

from app.aim_review import library as L


def _names(type_id: str, lib: list[dict] | None = None) -> list[str]:
    return [name for _e, name in L.governing_books(lib or [], type_id)]


def _book(doc_id: str, number: str) -> dict:
    return {
        "id": doc_id,
        "document_number": number,
        "filename": f"{number}.pdf",
        "document_role": L.STANDARD_ROLE,
    }


def test_centrifugal_pump_gets_centrifugal_books_only():
    assert _names("centrifugal_pump") == ["API 610", "API 682"]


def test_dosing_pump_gets_the_metering_book_only():
    assert _names("dosing_pump") == ["API 675"]


def test_generic_pump_keeps_every_book():
    assert _names("pump") == ["API 610", "API 674", "API 675", "API 676", "API 682"]


def test_centrifugal_compressor_gets_its_book_only():
    assert _names("centrifugal_compressor") == ["API 617"]


def test_reciprocating_compressor_gets_its_book_only():
    assert _names("reciprocating_compressor") == ["API 618"]


def test_compressor_kind_not_stated_keeps_every_book():
    assert _names("compressor") == ["API 617", "API 618", "API 619"]
    assert _names("air_compressor") == [
        "API 617",
        "API 618",
        "API 619",
    ]  # its name states no sub-type


def test_air_cooler_gets_the_air_cooled_book_only():
    assert _names("air_cooler") == ["API 661"]


def test_heat_exchanger_and_unstated_kinds_keep_every_book():
    assert _names("heat_exchanger") == ["API 660", "API 661"]
    assert _names("condenser") == ["API 660", "API 661"]


def test_type_without_subtypes_unchanged():
    assert _names("relief_valve") == [
        "API 520 Part I",
        "API 520 Part II",
        "API 521",
        "API 526",
        "API 527",
        "SAES-J-600",
    ]
    assert _names("") == [] and _names("not_a_type") == []


def test_held_book_of_another_subtype_is_not_selected():
    lib = [_book("d-674", "API 674"), _book("d-610", "API 610")]
    got = L.governing_books(lib, "centrifugal_pump")
    held = {name: (e or {}).get("id") for e, name in got}
    assert "API 674" not in held
    assert held == {"API 610": "d-610", "API 682": None}
    # the same held book IS selected for a pump whose kind is not stated
    assert ("d-674", "API 674") in [
        ((e or {}).get("id"), n) for e, n in L.governing_books(lib, "pump")
    ]


def test_stated_subtype_comes_from_the_table(monkeypatch):
    """No code names a pump type: an invented sub-type table decides, and a book the table does not mention stays."""
    real = L._json

    def fake(name: str) -> dict:
        data = real(name)
        if name != "governing_standards.json":
            return data
        return {
            **data,
            "equipment_types": {
                **data["equipment_types"],
                "pump": ["ZQ 1", "ZQ 2", "ZQ 3"],
            },
            "equipment_subtypes": {
                "pump": {
                    "subtypes": {
                        "alpha": ["centrifugal pump"],
                        "beta": ["dosing pump"],
                    },
                    "standards": {"ZQ 1": ["alpha"], "ZQ 2": ["beta"]},
                }
            },
        }

    monkeypatch.setattr(L, "_json", fake)
    assert _names("centrifugal_pump") == ["ZQ 1", "ZQ 3"]
    assert _names("dosing_pump") == ["ZQ 2", "ZQ 3"]
    assert _names("pump") == ["ZQ 1", "ZQ 2", "ZQ 3"]
