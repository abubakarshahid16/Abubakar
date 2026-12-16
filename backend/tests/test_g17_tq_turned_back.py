"""Goal 17: a reply that only hands the query back to the contractor ("the Contractor shall confirm ...") is labelled for the engineer,
never rewritten: code never writes COMPANY's position (live read, 16 Dec 2026). Invented values only."""

from __future__ import annotations

from app import technical_query_reply_checks as RC


def test_a_reply_that_only_asks_the_contractor_is_marked():
    assert RC.turned_back("The Contractor shall confirm the design pressure of the inlet line [S1].")
    assert RC.turned_back("Please provide the vendor datasheet for the pump. The vendor is requested to submit the curve.")
    assert RC.turned_back_mark("Contractor to provide the seal plan.").startswith(RC.TURNED_BACK_MARK)


def test_a_reply_with_a_position_or_a_company_step_is_not_marked():
    assert not RC.turned_back("Class 300 applies to the inlet flanges [S1]. The Contractor shall confirm the bolt material.")
    assert not RC.turned_back("COMPANY will review the revised calculation within 10 days of receipt.")
    assert not RC.turned_back("Not found in the documents searched.")  # a disclosure, not a hand-back
    # "may" grants: a COMPANY position, never an ask (reviewer's example)
    assert not RC.turned_back("You may submit the curve later; it is not required for approval.")
    assert RC.turned_back_mark("Galvanizing is acceptable for the supports [S2].") is None


def test_each_numbered_answer_is_judged_on_its_own():
    reply = "1. Class 300 applies [S1].\n2. The Contractor shall provide the dew point at the dryer outlet.\n3. Stainless steel 316 [S2]."
    found = RC.turned_back(reply)
    assert len(found) == 1 and found[0].startswith("2.")


def test_a_long_run_of_spaces_is_read_quickly():
    import time

    start = time.monotonic()
    RC.turned_back("Contractor" + " " * 50000 + "shall" + " " * 50000 + "x")
    assert time.monotonic() - start < 1.0


def test_the_label_says_it_is_a_word_check_guess_and_the_reply_is_not_rewritten():
    reply = "The Contractor shall confirm the design pressure of the inlet line [S1]."
    mark = RC.turned_back_mark(reply)
    assert mark.startswith("Word check, to be checked: this answer may only ask the contractor to provide or confirm something; "
                           "add COMPANY's position or next step if missing: ")
    assert "gives no COMPANY position" not in mark
    assert reply == "The Contractor shall confirm the design pressure of the inlet line [S1]."  # a label only: the text is untouched


def test_a_verdict_before_the_ask_is_a_company_position_and_is_not_labelled():
    for reply in ("Not accepted. The Contractor shall resubmit the calculation with the corrected load case.",
                  "Rejected: the Contractor shall provide the hydrotest records for the spool.",
                  "Accepted, provided that the Contractor shall confirm the bolt material in the next revision."):
        assert RC.turned_back(reply) == [] and RC.turned_back_mark(reply) is None, reply
