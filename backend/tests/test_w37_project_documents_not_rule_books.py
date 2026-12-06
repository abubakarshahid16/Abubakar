"""W37: a project document number or a cut-off fragment the paper cites is no rule book not held; it is listed apart.
Invented values only."""

import json

from app import aim_review_sheet, aim_review_to_confirm as tc
from app.aim_review import book_names as bn


def test_project_numbers_and_fragments_are_not_standards():
    assert bn.reference_kind("123-AB-4567") == bn.PROJECT_DOCUMENT
    assert bn.reference_kind("ZZ9-DAS-E-0012") == bn.PROJECT_DOCUMENT
    assert bn.reference_kind("ZZ9-DAS-E-") == bn.CUT_OFF
    assert bn.reference_kind("ISO 15156-") == bn.CUT_OFF


def test_real_standard_names_stay():
    for name in [
        "API 610",
        "ISO 15156-3",
        "ASME BPVC, Section V",
        "SAES-L-100",
        "IEC-61511-1",
        "SAMSS-005-1",
        "NACE MR0175",
    ]:
        assert bn.reference_kind(name) == bn.STANDARD, name


def _run(names):
    return {"not_held_json": json.dumps([{"name": n, "why": "w"} for n in names])}


def test_read_time_split_of_a_stored_run():
    run = _run(["API 610", "123-AB-4567", "ZZ9-DAS-E-", "ISO 15156-3"])
    assert [d["name"] for d in tc.not_held_of(run)] == ["API 610", "ISO 15156-3"]
    apart = tc.project_documents_of(run)
    assert [(d["name"], d["kind"]) for d in apart] == [
        ("123-AB-4567", "project_document"),
        ("ZZ9-DAS-E-", "cut_off"),
    ]


def test_cited_placeholders_stay_counted_and_are_said_apart():
    pts = [
        {"n": 1, "standard": "API 610"},
        {"n": 2, "standard": "123-AB-4567"},
        {"n": 3, "standard": "ZZ9-DAS-E-"},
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
        l.startswith("Project documents cited (not rule books): 1: 123-AB-4567")
        for l in lines
    )
    assert any(l.startswith("Cut-off references") and "ZZ9-DAS-E-" in l for l in lines)
    assert not any("not held, not checked: 123-AB-4567" in l for l in lines)


def test_sheet_statement_does_not_claim_anything_was_sent():
    s = aim_review_sheet.sent_statement(5, 2, 1)
    assert (
        s
        == "5 points reviewed, 2 comments for the contractor, 1 confirmations not included"
    )
    assert "sent" not in s
