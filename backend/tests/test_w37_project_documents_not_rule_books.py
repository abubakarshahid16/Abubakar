"""W37: a project document number or a cut-off fragment the paper cites is no rule book not held; it is listed apart.
When in doubt a name stays a standard (a real book dropped from "not held" would hide a missing rule book). Invented values."""

import json

import pytest

from app import aim_review_sheet
from app import aim_review_to_confirm as tc
from app.aim_review import book_names as bn


def test_project_numbers_and_fragments_are_not_standards():
    assert bn.reference_kind("99-AB-4567") == bn.PROJECT_DOCUMENT
    assert bn.reference_kind("99-ABC-E-9912") == bn.PROJECT_DOCUMENT
    assert bn.reference_kind("99-DAS-E-") == bn.CUT_OFF
    assert bn.reference_kind("99-AB-") == bn.CUT_OFF


@pytest.mark.parametrize(
    "name",
    [
        "API 610", "ISO 15156-3", "ASME BPVC, Section V", "SAES-L-100", "IEC-61511-1", "SAMSS-005-1", "NACE MR0175",
        "SABP-A-001", "SAIC-W-2006", "SATR-W-2001", "IOGP-S-562", "IOGP-JIP33-S-562", "DNVGL-ST-F101", "DNVGL-RP-F101",
        "ASME-SEC-VIII-DIV-1", "GB-T-12459", "SH-T-3406", "HG-T-20592", "KS-D-3507", "ADNOC-STD-0001", "AGES-SP-07-003",
        "ADNOC-AGES-SP-07-003", "QP-STD-R-001", "PDO-SP-1234", "ENOC-SP-ME-01", "29-SAMSS-013",
        "API 6D,", "IEC 60079-14 /", "EN 1092-1/", "ASTM A995/", "ISO 15156-", "ISO 10423 (", "API RP 14C-",
    ],
)  # fmt: skip
def test_real_standard_names_stay(name):
    assert bn.reference_kind(name) == bn.STANDARD, name


def _run(names):
    return {"not_held_json": json.dumps([{"name": n, "why": "w"} for n in names])}


def test_read_time_split_of_a_stored_run():
    run = _run(["API 610", "99-AB-4567", "99-DAS-E-", "ISO 15156-3"])
    assert [d["name"] for d in tc.not_held_of(run)] == ["API 610", "ISO 15156-3"]
    apart = tc.project_documents_of(run)
    assert [(d["name"], d["kind"]) for d in apart] == [
        ("99-AB-4567", "project_document"),
        ("99-DAS-E-", "cut_off"),
    ]


def test_cited_placeholders_stay_counted_and_are_said_apart():
    pts = [
        {"n": 1, "standard": "API 610"},
        {"n": 2, "standard": "99-AB-4567"},
        {"n": 3, "standard": "99-DAS-E-"},
    ]
    cited = tc.cited_list(pts)
    assert [c["n"] for c in cited] == [
        1,
        2,
        3,
    ]  # completeness still finds every stored placeholder
    lines = tc.cited_lines(cited)
    assert lines[0].endswith("API 610")
    assert any(
        ln.startswith(
            "Project documents cited, not held in the library: ask for them: 1: 99-AB-4567"
        )
        for ln in lines
    )
    assert any(
        ln.startswith("Cut-off references") and "99-DAS-E-" in ln for ln in lines
    )
    assert not any("not held, not checked: 99-AB-4567" in ln for ln in lines)


def test_sheet_statement_does_not_claim_anything_was_sent():
    s = aim_review_sheet.sent_statement(5, 2, 1)
    assert (
        s
        == "5 points reviewed, 2 comments for the contractor, 1 confirmations not included"
    )
    assert "sent" not in s


def test_the_inventory_does_not_count_a_project_number_as_a_missing_standard(tmp_path):
    import inspect

    from app import standards_inventory  # the same split, by source

    assert "reference_kind(name) == STANDARD" in inspect.getsource(
        standards_inventory._review_citations
    )
