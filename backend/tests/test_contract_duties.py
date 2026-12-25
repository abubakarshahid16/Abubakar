"""Which sentences of a contract ask the contractor for a paper. All sentences are invented."""

import pytest

from app import contract_duties


@pytest.mark.parametrize(
    ("sentence", "thing", "kind", "when"),
    [
        (
            "CONTRACTOR shall submit a monthly progress report to COMPANY.",
            "Monthly progress report",
            "report",
            "monthly",
        ),
        (
            "The Contractor shall submit to COMPANY for review and approval a crane lifting plan within ten (10) days after the award.",
            "Crane lifting plan",
            "plan",
            "within ten (10) days after the award",
        ),
        (
            "Contractor must prepare and submit three (3) copies of the paint repair procedure.",
            "Paint repair procedure",
            "procedure",
            None,
        ),
        ("The weld log shall be submitted weekly.", "Weld log", "log", "weekly"),
        (
            "4.2 All fence drawings shall be submitted in two copies.",
            "Fence drawings",
            "drawings",
            None,
        ),
        (
            "VENDOR shall furnish a list of spare gaskets before shipment of the pumps.",
            "List of spare gaskets",
            "list",
            "before shipment of the pumps",
        ),
        (
            "Prior to work, Contractor shall provide its method statement.",
            "Method statement",
            "method statement",
            None,
        ),
        (
            "CONTRACTOR shall, at its own cost, submit the noise study.",
            "Noise study",
            "study",
            None,
        ),
    ],
)
def test_a_paper_the_contractor_owes(sentence, thing, kind, when):
    assert contract_duties.read(sentence) == [(thing, kind, when, sentence)]


@pytest.mark.parametrize(
    "sentence",
    [
        "COMPANY shall provide Contractor with the site drawings.",
        "COMPANY will review the plan and shall submit its comments to Contractor.",
        "The site drawings shall be submitted by COMPANY.",
        "The site drawings shall be delivered to CONTRACTOR within five days.",
        "Contractor shall provide access, labour and tools for the tests.",
        "Contractor shall provide safe access to the drawings office.",
        "Contractor shall not submit a report twice.",
        "A notice to Contractor shall provide a list of faults.",
        "Contractor’s staff and COMPANY shall submit a report.",
        "The submitted report was read on site.",
        "Pumps shall be tested as section 4.2 says; see the deliverable list.",
    ],
)
def test_what_is_not_the_contractors_duty_or_names_no_paper_is_left_out(sentence):
    assert contract_duties.read(sentence) == []


def test_each_sentence_of_a_passage_is_read_and_a_long_one_is_cut_with_a_mark():
    text = "Contractor shall submit a site plan. The road is closed at night.\nContractor shall submit a crane log daily."
    assert [d[0] for d in contract_duties.read(text)] == ["Site plan", "Crane log"]
    long = contract_duties.read(
        "Contractor shall submit a site plan " + "showing many roads " * 60
    )[0][3]
    assert len(long) <= 602 and long.endswith(" …")


def test_a_passage_without_a_full_stop_is_read_in_a_moment():
    """A table of a contract can be one endless line."""
    import time

    began = time.perf_counter()
    contract_duties.read(
        "Contractor shall submit to COMPANY, for review and approval, " * 400
        + "list of list of plan " * 2000
    )
    contract_duties.read("Contractor " * 5000 + "shall submit")
    assert time.perf_counter() - began < 2
