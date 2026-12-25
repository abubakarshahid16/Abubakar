"""A decision that is COMPANY's own choice (`technical_query_choice`): the letter holds an open place, both ready texts are checked as the letter is,
approval stays shut until one is picked, and code puts it in as it was written. Invented values."""

import json

import pytest

from app import db
from app import technical_queries as TQ
from app import technical_query_auto as A
from app import technical_query_check_mail as M
from app import technical_query_choice as C
from app import technical_query_direct as D
from app.answer import QUERY_QUOTE_LABEL
from app.technical_query_reply_format import letter_part
from tests.test_tq_direct import PLAN, TESTED, draft, played
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - the autouse database fixture
)
from tests.test_wp009_tq_agent import (
    library,  # noqa: F401 - the invented query and papers
)

OWNER = ("u1", True, False)
CHOICE = """Choice 1
Question: Is another plan accepted?
For A: Plan 53B is printed [S1].
For B: The vendor may know a better one.
A evaluation: COMPANY does not accept another plan [S1].
A instruction: Supply Plan 53B [S1].
B evaluation: COMPANY keeps Plan 53B until the test at the vendor works is shown [S2].
B instruction: none"""


def reply(evaluation="[COMPANY decides 1]\n\nEvery seal is tested [S2].", resolution="- [COMPANY decides 1]\n- Submit the test record [S2].", choice=CHOICE, sources=(PLAN, TESTED), notes="- Clause 7.3 agrees."):
    return (f"Company evaluation\n{evaluation}\n\nResolution / instruction\n{resolution}\n\nChoices for COMPANY\n{choice}\n\nNotes for the engineer\n{notes}\n\n"
            f"Sources\n{json.dumps(list(sources))}")  # fmt: skip


def stored(library, text):  # noqa: F811
    item, readable = library
    made = draft(item, readable, played(text))
    return TQ.add_draft(item["id"], made["result"]["answer"], [], made["unresolved"], "u1", *OWNER, citations=made["citations"], model="claude-app", prompt_version=D.PROMPT_VERSION)


def press(item, side, n=1, question="Is another plan accepted?", reviewer=True):
    return C.pick(item["id"], item["drafts"][-1]["id"], n, side, question, "u1", OWNER, reviewer=reviewer)


def test_the_letter_holds_the_place_and_the_notes_both_texts(library):  # noqa: F811
    item = stored(library, reply())
    latest = item["drafts"][-1]
    letter = letter_part(latest["answer"])
    assert letter.count(C.PLACE.format(n=1)) == 2 and "does not accept" not in letter and "Text A" not in letter and "text A:" not in letter
    assert "Every seal is tested" in letter and "Submit the test record" in letter
    [choice] = C.listed(latest)
    assert choice["question"] == "Is another plan accepted?" and choice["for_b"] == "The vendor may know a better one."
    assert choice["a"]["evaluation"].startswith("COMPANY does not accept another plan [S") and choice["a"]["instruction"].startswith("Supply Plan 53B [S")
    assert choice["b"]["evaluation"].startswith("COMPANY keeps Plan 53B") and choice["b"]["instruction"] is None
    assert A.approval_reasons(latest) == [A.CHOICE_REASON]
    with db.connect() as conn:
        conn.execute("UPDATE query_evidence SET evidence_state='verified', supersession_state='current'")
    with pytest.raises(ValueError, match="choose text A or text B"):
        TQ.decide(item["id"], "approve", "u1", None, latest["id"], *OWNER, reviewer=True)


@pytest.mark.parametrize("side", ["A", "B"])
def test_the_picked_text_stands_word_for_word_and_the_reply_can_be_approved(library, side):  # noqa: F811
    item = stored(library, reply())
    before = item["drafts"][-1]
    choice = C.listed(before)[0]
    after = press(item, side)
    latest = after["drafts"][-1]
    letter, other = letter_part(latest["answer"]), choice["b" if side == "A" else "a"]
    assert choice[side.lower()]["evaluation"] in letter.split("\n") and other["evaluation"] not in latest["answer"]
    assert (f"- {choice['a']['instruction']}" in letter.split("\n")) is (side == "A")
    assert "COMPANY chooses" not in latest["answer"] and "\n- \n" not in latest["answer"] and C.listed(latest) == []
    assert f"settled by COMPANY's engineer, text {side}" in latest["answer"]
    assert ("**Basis**" in letter) and (letter.count("7.2") > 0) is (side == "A")  # the source only the other text used is gone
    assert latest["version"] == before["version"] + 1 and latest["created_by"] == "u1" and latest["model"] == "claude-app"
    assert len(json.loads(before["citations_json"])) == 2 and len(json.loads(latest["citations_json"])) == (2 if side == "A" else 1)
    assert after["status"] == "awaiting_review" and A.approval_reasons(latest) == []
    assert any(f"text_chosen=1{side}" in str(e.get("detail")) for e in after["events"])
    with pytest.raises(ValueError, match="changed"):
        C.pick(item["id"], before["id"], 1, "A", "Is another plan accepted?", "u1", OWNER, reviewer=True)  # the page still shows the version before


def test_a_person_without_the_right_or_with_an_old_page_picks_nothing(library):  # noqa: F811
    item = stored(library, reply())
    with pytest.raises(PermissionError):
        press(item, "A", reviewer=False)
    for wrong in ({"side": "C"}, {"side": "A", "n": 2}, {"side": "A", "question": "Another?"}):
        with pytest.raises(ValueError, match="choice changed"):
            press(item, **wrong)
    assert len(TQ.get(item["id"], *OWNER)["drafts"]) == len(item["drafts"])


def test_a_false_quote_of_a_text_is_labelled_there_and_holds_once_it_is_picked(library):  # noqa: F811
    false = {**TESTED, "quote": "Every seal is painted green by the vendor at the works."}
    item = stored(library, reply(evaluation="[COMPANY decides 1]", resolution="- [COMPANY decides 1]", sources=(PLAN, false)))
    choice = C.listed(item["drafts"][-1])[0]
    assert QUERY_QUOTE_LABEL in choice["b"]["evaluation"] and QUERY_QUOTE_LABEL not in choice["a"]["evaluation"]
    assert A.approval_reasons(press(item, "B")["drafts"][-1])


def test_a_text_without_a_source_is_held_once_it_is_picked(library):  # noqa: F811
    item = stored(library, reply(choice=CHOICE.replace("does not accept another plan [S1]", "does not accept another plan")))
    assert A.approval_reasons(press(item, "A")["drafts"][-1])


def test_a_choice_without_a_place_gets_one_and_a_place_without_a_choice_holds(library):  # noqa: F811
    item = stored(library, reply(evaluation="Every seal is tested [S2].", resolution="- Submit the test record [S2]."))
    letter = letter_part(item["drafts"][-1]["answer"])
    assert letter.count("COMPANY chooses") == 2 and len(C.listed(item["drafts"][-1])) == 1
    half = "\n".join(line for line in CHOICE.split("\n") if not line.startswith("B evaluation"))
    made = draft(library[0], library[1], played(reply(choice=half)))["result"]
    assert C.listed(made) == [] and {A.CHOICE_REASON, A.SETTLE_REASON} <= set(A.approval_reasons(made))
    assert "does not accept another plan" in made["answer"]  # the words are not lost


@pytest.mark.parametrize("place", ["[COMPANY decides 1]", "[ company chooses 1 ]", "(COMPANY decides later)", "[COMPANY decides", "[COMPANY chooses text A or text B of choice 1]"])
def test_an_open_place_holds_however_it_is_written(place):
    assert A.CHOICE_REASON in A.approval_reasons({"answer": f"**Company evaluation**\n{place}"})
    assert A.CHOICE_REASON not in A.approval_reasons({"answer": "**Company evaluation**\nCOMPANY decides this against the change."})


def test_two_choices_are_settled_one_by_one(library):  # noqa: F811
    second = CHOICE.replace("Choice 1", "**Choice 2**").replace("another plan accepted", "the record needed").replace("B instruction: none", "B instruction: Show the record [S2].")
    item = stored(library, reply(evaluation="[COMPANY decides 1]\n\n[COMPANY decides 2]", resolution="- [COMPANY decides 1]\n- [COMPANY decides 2]", choice=f"{CHOICE}\n\n{second}"))
    assert [c["n"] for c in C.listed(item["drafts"][-1])] == [1, 2]
    after = press(item, "B")
    assert [c["n"] for c in C.listed(after["drafts"][-1])] == [2] and A.CHOICE_REASON in A.approval_reasons(after["drafts"][-1])
    done = press(after, "A", n=2, question="Is the record needed?")
    assert A.approval_reasons(done["drafts"][-1]) == [] and "7.2" in letter_part(done["drafts"][-1]["answer"])


def test_a_reply_without_a_choice_is_as_before(library):  # noqa: F811
    text = reply(evaluation="Plan 53B is required [S1].", resolution="- Supply Plan 53B [S1].", choice="none").replace("Choices for COMPANY\nnone\n\n", "")
    item = stored(library, text)
    assert "Choice" not in item["drafts"][-1]["answer"] and C.listed(item["drafts"][-1]) == [] and A.approval_reasons(item["drafts"][-1]) == []


def test_the_check_mail_shows_both_texts_once(library):  # noqa: F811
    from types import SimpleNamespace

    item = stored(library, reply())
    points, check = M.open_points(item)
    assert points[0] == M.CHOOSE + "Is another plan accepted?"
    para = SimpleNamespace(text=lambda: "x", prefix="", runs=[("x", False)])
    parts = dict((h, lines) for h, lines, _n in M.sections(item, {"paras": [para]}, points, check))
    assert sum("does not accept another plan" in x for lines in parts.values() for x in lines) == 1
    assert "write A or B" in parts["How to answer"][0] and any(x.startswith("[S") for x in parts[M.PAPERS])
    page = M.as_html(M.DECIDE, item, {"paras": [para]}, points, check)
    assert page.count("does not accept another plan") == 1 and "Text A" in page and "Text B" in page
