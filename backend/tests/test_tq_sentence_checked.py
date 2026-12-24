"""An engineer's own "I checked this" for one held sentence (`technical_query_checked`): its label goes, nothing else changes, every other
hold stands, and a false quotation is never cleared this way. Invented values."""

import json

import pytest
from test_technical_queries import cited, envelope, temp_storage  # noqa: F401 - the storage fixture runs by itself

from app import technical_queries as TQ
from app import technical_query_auto as A
from app import technical_query_checked as C
from app import technical_query_unsupported as US
from app.answer import QUERY_NO_SOURCE_LABEL, QUERY_POSITION_LABEL, QUERY_QUOTE_LABEL
from app.technical_query_reply_format import NOTES_HEADING

OWNER = ("owner", True, False)
LETTER = (f"**Company evaluation**\nThe lid is not accepted [S1]. The hinge is grey [S1]. {US.UNSUPPORTED_LABEL}\n\n"
          f"**Resolution / instruction**\n- Paint the door {QUERY_NO_SOURCE_LABEL}.\n- Submit the list [S1].")  # fmt: skip
NOTES = f"\n\n{NOTES_HEADING}\n- The wall is blue. {US.UNSUPPORTED_LABEL}"


def _query(answer, name="checked", model="claude-app"):
    item, _ = TQ.import_message(envelope(name), "u1", False, False)
    return TQ.add_draft(item["id"], answer, [], ["Invented mark"], "u1", "u1", False, False, citations=cited(item["id"]), model=model)


def _press(item, n, sentence=None, reviewer=True):
    latest = item["drafts"][-1]
    return C.check(item["id"], latest["id"], n, sentence or C.points(latest)[n - 1]["sentence"], "owner", OWNER, reviewer=reviewer)


def test_each_press_takes_one_label_out_and_the_reply_is_approved_only_when_all_are_checked():
    item = _query(LETTER + NOTES)
    listed = C.points(item["drafts"][-1])
    assert [(p["sentence"], p["kinds"], p["sources"], p["can_check"]) for p in listed] == [
        ("The hinge is grey.", ["unsupported"], ["S1"], True), ("- Paint the door.", ["no_source"], [], True)]  # fmt: skip
    after = _press(item, 1)
    latest = after["drafts"][-1]
    assert latest["answer"] == (LETTER + NOTES).replace(f" {US.UNSUPPORTED_LABEL}\n\n**R", "\n\n**R")  # not one other character
    assert latest["model"] == "claude-app" and latest["created_by"] == "owner" and latest["version"] == 2 and after["status"] == "awaiting_review"
    assert json.loads(latest["unresolved_json"]) == ["Invented mark", C.CHECKED + "The hinge is grey [S1]."]
    assert latest["citations_json"] == item["drafts"][-1]["citations_json"]
    with pytest.raises(ValueError, match="no source"):
        TQ.decide(item["id"], "approve", "owner", None, latest["id"], *OWNER, reviewer=True)
    done = _press(after, 1)
    assert C.points(done["drafts"][-1]) == [] and A.approval_reasons(done["drafts"][-1]) == []
    assert TQ.decide(item["id"], "approve", "owner", None, done["drafts"][-1]["id"], *OWNER, reviewer=True)["status"] == "approved"


def test_a_false_quotation_and_an_unknown_source_have_no_tick():
    for label in (QUERY_QUOTE_LABEL, A.SOURCE_LABEL):
        item = _query(f"The lid is grey [S1] {label}.", name=label)
        assert [p["can_check"] for p in C.points(item["drafts"][-1])] == [False]
        with pytest.raises(ValueError, match="Correct the sentence"):
            _press(item, 1)


def test_an_unsourced_cost_sentence_is_checked_by_its_own_words_and_a_new_one_is_held_again():
    item = _query("The lid is accepted [S1]. This has no cost or schedule impact to COMPANY.")
    assert A.COST_REASON in A.approval_reasons(item["drafts"][-1])
    latest = _press(item, 1)["drafts"][-1]
    assert A.approval_reasons(latest) == [] and C.points(latest) == []
    changed = {**latest, "answer": latest["answer"].replace("no cost or schedule impact", "a cost and schedule impact")}
    assert A.COST_REASON in A.approval_reasons(changed)


def test_an_old_page_another_person_or_a_decided_reply_changes_nothing():
    item = _query(LETTER)
    with pytest.raises(PermissionError):
        _press(item, 1, reviewer=False)
    with pytest.raises(ValueError, match="sentence changed"):
        _press(item, 1, sentence="Another sentence.")
    with pytest.raises(ValueError, match="sentence changed"):
        _press(item, 9, sentence="The hinge is grey.")
    after = _press(item, 1)
    with pytest.raises(ValueError, match="reply changed"):
        _press(item, 2)  # the page still shows version 1
    with pytest.raises(ValueError, match="reply changed"):
        TQ.add_draft(item["id"], "x", [], [], "owner", *OWNER, model="m", checked_from=item["drafts"][-1]["id"])
    assert len(TQ.get(item["id"], *OWNER)["drafts"]) == len(after["drafts"]) == 2


@pytest.mark.parametrize("answer", ["", "No label here [S1].", US.UNSUPPORTED_LABEL, "- - (", f"A.\n{US.UNSUPPORTED_LABEL}\nB."])
def test_odd_replies_list_nothing_wrong(answer):
    for p in C.points({"answer": answer, "model": "m", "unresolved_json": "no json"}):
        assert p["sentence"]


def test_every_label_that_holds_a_sentence_is_listed_with_a_reason():
    for label in (US.UNSUPPORTED_LABEL, US.POSITION_LABEL, US.ABBREVIATION_LABEL.format(abbr="ABC"), QUERY_NO_SOURCE_LABEL, "(not confirmed in the sources - to be checked)",
                  "(clause not checked)", QUERY_POSITION_LABEL, QUERY_QUOTE_LABEL):  # fmt: skip
        draft = {"answer": f"The lid is grey [S1]. {label}", "model": None, "unresolved_json": "[]"}
        (point,) = C.points(draft)
        assert A.approval_reasons(draft) and point["why"] and point["sentence"] == "The lid is grey.", label
        if point["can_check"]:
            assert A.approval_reasons({**draft, "answer": C._without_labels(draft["answer"])}) == [], label
    ai = {"answer": "AI recommendation, to be checked: paint the lid.", "model": None, "unresolved_json": "[]"}
    assert C.points(ai)[0]["kinds"] == ["recommendation"] and C._without_labels(ai["answer"]) == "paint the lid."


def test_the_note_of_an_older_reply_over_a_whole_part_is_one_point_and_has_no_tick():
    from app.technical_query_letter import split
    from app.technical_query_reply_checks import PART_LABEL

    draft = {"answer": f"1. The lid is grey [S1].\nThe wall is 12 mm.\nThe bolt is 20 mm.\n{PART_LABEL.format(n=2)}", "model": "m", "unresolved_json": "[]"}
    assert [(p["kinds"], p["can_check"]) for p in C.points(draft)] == [(["part"], False)]
    assert "Evidence for this part" not in split(draft, [])["text"]


def test_a_new_reply_keeps_each_statements_own_label_so_each_can_be_checked():
    result = {"answer_type": "generated", "model": "m", "cited": [1], "passages": [{"document_id": "d1", "page_start": 1, "page_end": 1, "text": "The lid is grey."}],
              "answer": f"1. The lid is grey [S1].\nThe wall is 12 mm {QUERY_NO_SOURCE_LABEL}.\nThe bolt is 20 mm {QUERY_NO_SOURCE_LABEL}."}  # fmt: skip
    out, *_ = A.checked_reply(result, [{"id": "e1", "document_id": "d1", "page_start": 1, "page_end": 1, "exact_quote": "The lid is grey."}], "q", label_quotes=True)
    assert [p["sentence"] for p in C.points({"answer": out["answer"], "model": "m", "unresolved_json": "[]"})] == ["The wall is 12 mm.", "The bolt is 20 mm."]


def test_a_bracket_the_writer_wrote_is_shown_and_never_taken_out():
    draft = {"answer": f"The lid is accepted (the weld map is to be checked by the vendor before delivery) [S1]. {US.UNSUPPORTED_LABEL}", "model": "m", "unresolved_json": "[]"}
    (point,) = C.points(draft)
    assert "before delivery" in point["sentence"] and not point["can_check"]
    assert "before delivery" in C._without_labels(draft["answer"])


def test_a_sentence_is_shown_whole_also_past_an_abbreviation():
    for whole in ("The gap is 3 m as shown in Fig. 4 of the book.", "Valve No. 5 shall be of 40 bar.", "Bolts, e.g. those of the lid, are grey."):
        draft = {"answer": f"The door is red [S1]. {whole} {US.UNSUPPORTED_LABEL}", "model": "m", "unresolved_json": "[]"}
        assert [p["sentence"] for p in C.points(draft)] == [whole]


def test_a_checked_cost_line_never_clears_a_longer_one_that_holds_its_words():
    short, longer = "No cost or schedule impact to COMPANY", "No cost or schedule impact to COMPANY when the delay is below 5 days"
    draft = {"answer": f"{short}\n{longer}", "model": "m", "unresolved_json": json.dumps([C.CHECKED + short])}
    assert A.COST_REASON in A.approval_reasons(draft) and [p["sentence"] for p in C.points(draft)] == [longer]
    both = {**draft, "unresolved_json": json.dumps([C.CHECKED + short, C.CHECKED + longer])}
    assert A.approval_reasons(both) == [] == C.points(both)


def _edit(item, answer):
    return TQ.add_draft(item["id"], answer, [], [], "owner", *OWNER)


def test_an_edit_of_another_sentence_clears_no_point_nobody_settled():
    cost = "This has no cost or schedule impact to COMPANY."
    item = _query(f"The hinge is grey [S1]. {US.UNSUPPORTED_LABEL}\nThe lid is accepted [S1].\n{cost}")
    before = [(p["sentence"], p["kinds"]) for p in C.points(item["drafts"][-1])]
    assert [k for _s, k in before] == [["unsupported"], ["cost"]]
    first = _edit(item, item["drafts"][-1]["answer"].replace("The lid is accepted", "The round lid is accepted"))
    again = _edit(first, first["drafts"][-1]["answer"].replace("round lid", "square lid"))
    latest = again["drafts"][-1]
    assert latest["model"] is None and [(p["sentence"], p["kinds"]) for p in C.points(latest)] == before
    assert A.COST_REASON in A.approval_reasons(latest) and json.loads(latest["unresolved_json"])[:2] == [C.EDITED, "Invented mark"]
    for same in (f"- **{cost}**", cost[:-1], cost.replace(" ", "  ")):
        assert A.COST_REASON in A.approval_reasons(_edit(item, latest["answer"].replace(cost, same))["drafts"][-1]), same
    again = _edit(item, latest["answer"])
    checked = _press(_press(again, 2), 1)
    assert A.approval_reasons(checked["drafts"][-1]) == [] and C.points(checked["drafts"][-1]) == []
    edited = _edit(checked, checked["drafts"][-1]["answer"].replace("square lid", "oval lid"))["drafts"][-1]
    assert A.approval_reasons(edited) == [] and C.CHECKED + cost in json.loads(edited["unresolved_json"])  # what was checked stays checked


def test_the_mark_of_words_not_found_stays_until_a_person_checked_the_sentence():
    item = _query(f"The lid is accepted (cited words: only if the maker tests it) {QUERY_NO_SOURCE_LABEL}. The hinge is grey [S1].")
    edited = _edit(item, item["drafts"][-1]["answer"].replace("grey", "blue"))
    assert "(cited words: only" in edited["drafts"][-1]["answer"] and A.approval_reasons(edited["drafts"][-1])
    latest = _press(edited, 1)["drafts"][-1]
    assert latest["answer"].startswith("The lid is accepted (only if the maker tests it).") and A.approval_reasons(latest) == []


def test_the_apps_own_records_cannot_be_typed_in():
    cost = "This has no cost or schedule impact to COMPANY."
    item = _query(f"The lid is accepted [S1].\n{cost}")
    saved = TQ.add_draft(item["id"], item["drafts"][-1]["answer"], [], [C.CHECKED + cost, "My own note"], "owner", *OWNER)["drafts"][-1]
    assert A.COST_REASON in A.approval_reasons(saved) and "My own note" in json.loads(saved["unresolved_json"])


def test_an_engineers_own_words_and_a_corrected_quotation_hold_nothing():
    cost = "This has no cost or schedule impact to COMPANY."
    item = _query(f"The lid is accepted [S1].\n{cost}")
    own = _edit(item, "The lid is accepted [S1].\nThe cost is borne by CONTRACTOR.")["drafts"][-1]
    assert A.approval_reasons(own) == []
    counted = {"answer": "The lid is grey.", "model": "m", "unresolved_json": json.dumps([f"{A.QUOTE_CHECK_MARK_HEAD} 3 quoted, 1 not found", "Another note"])}
    assert C.kept_through_edit(counted, "The lid is grey. It is round.") == [C.EDITED, "Another note"]
    assert C.kept_through_edit(counted, "The lid is blue.") == []  # another letter: the notes were not about it
    assert C.kept_through_edit(None, "x") == []
