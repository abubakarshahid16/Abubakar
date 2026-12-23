"""An engineer's own "I checked this" for one held sentence (`technical_query_checked`): its label goes, nothing else changes, every other
hold stands, and a false quotation is never cleared this way. Invented values."""

import json

import pytest
from test_technical_queries import cited, envelope, temp_storage  # noqa: F401 - the storage fixture runs by itself

from app import technical_queries as TQ
from app import technical_query_auto as A
from app import technical_query_checked as C
from app import technical_query_unsupported as US
from app.answer import QUERY_NO_SOURCE_LABEL, QUERY_QUOTE_LABEL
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
    from app.technical_query_reply_checks import PART_LABEL

    for label in (US.UNSUPPORTED_LABEL, US.POSITION_LABEL, US.ABBREVIATION_LABEL.format(abbr="ABC"), QUERY_NO_SOURCE_LABEL, "(not confirmed in the sources - to be checked)",
                  "(clause not checked)", PART_LABEL.format(n=2), "(invented - to be checked)", QUERY_QUOTE_LABEL):  # fmt: skip
        draft = {"answer": f"The lid is grey [S1]. {label}", "model": None, "unresolved_json": "[]"}
        (point,) = C.points(draft)
        assert A.approval_reasons(draft) and point["why"] and point["sentence"] == "The lid is grey.", label
        if point["can_check"]:
            assert A.approval_reasons({**draft, "answer": C._without_labels(draft["answer"])}) == [], label
    ai = {"answer": "AI recommendation, to be checked: paint the lid.", "model": None, "unresolved_json": "[]"}
    assert C.points(ai)[0]["kinds"] == ["recommendation"] and C._without_labels(ai["answer"]) == "paint the lid."
