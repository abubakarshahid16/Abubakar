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
    assert choice["a"]["evaluation"].startswith("COMPANY does not accept another plan [S") and choice["a"]["instruction"][0].startswith("Supply Plan 53B [S")
    assert choice["b"]["evaluation"].startswith("COMPANY keeps Plan 53B") and choice["b"]["instruction"] == []
    assert A.approval_reasons(latest) == [A.CHOICE_REASON]
    with db.connect() as conn:
        conn.execute("UPDATE query_evidence SET evidence_state='verified', supersession_state='current'")
    with pytest.raises(ValueError, match="choose one of the two texts"):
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
    assert (f"- {choice['a']['instruction'][0]}" in letter.split("\n")) is (side == "A")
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


@pytest.mark.parametrize("place", ["[COMPANY decides 1]", "[ company chooses 1 ]", "[COMPANY to decide 1]", "COMPANY decides 1", "[COMPANY's choice 1]", "[**COMPANY** shall decide 1]", "{COMPANY decides 1}", "[Choice 1]", "[COMPANY to confirm]", "[COMPANY determines 1]", "[TBD by COMPANY]", "[to be confirmed]", "[to be decided by COMPANY]", "[decision by COMPANY]", "[COMPANY] decides 1", "[COMPANY decision 1]", "[COMPANY's decision 1]", "[text A or text B, to be chosen by COMPANY]", "[Decision 1]", "COMPANY decides (1)", "COMPANY decides [1].", "[COMPANY\ndecides 1]", "1. Choice 1, evaluation A: Yes.", "COMPANY chooses text A or text B of choice 1", "- Choice 1, evaluation A: COMPANY accepts it.", "[COMPANY decides", "[COMPANY chooses text A or text B of choice 1]"])
def test_an_open_place_holds_however_it_is_written(place):
    assert A.CHOICE_REASON in A.approval_reasons({"answer": f"**Company evaluation**\n{place}"})


@pytest.mark.parametrize("words", ["COMPANY decides this against the change.", "Plan 5 is required (COMPANY's materials selection report agrees).", "COMPANY selected 2 pumps for this service.",
                                   "(COMPANY selected Plan 5)", "The gap stays (as COMPANY decided in TQ-12).", 'It stays [S1 "no change unless COMPANY decides otherwise"].', "COMPANY decides 2 points here.",
                                   "The plan stays (COMPANY's decision in TQ-12).", "It follows (COMPANY's decision of 3 May 2025).", "Submit it to [COMPANY] for approval.", "It stays (COMPANY's decision under Clause 4.2).", "See [COMPANY Standard INV-1, page 4]."])  # fmt: skip
def test_an_ordinary_sentence_is_no_open_place(words):
    assert A.CHOICE_REASON not in A.approval_reasons({"answer": f"**Company evaluation**\n{words}"})


@pytest.mark.parametrize("words", ["(COMPANY decides later)", "(COMPANY's decision pending)", "(COMPANY decision required)", "(COMPANY's choice of Plan 53B or Plan 54)", "(to be decided by COMPANY)", "(COMPANY to select text A or B)",
                                   "[COMPANY] to decide", "(COMPANY to confirm)", "(COMPANY's decision pending, see Clause 4.2(b))", "(COMPANY's decision in TQ-12 is pending)", "(COMPANY's decision in TQ-12)"])  # fmt: skip
def test_words_that_may_be_an_open_point_are_asked_when_the_reply_is_stored(library, words):  # noqa: F811
    text = reply(evaluation=f"Plan 53B is required [S1]. The gap follows {words}.", resolution="- Supply Plan 53B [S1].").replace(CHOICE, "")
    latest = stored(library, text)["drafts"][-1]
    assert words.split("(b")[0] in latest["answer"].split("Decide this first")[-1] and QUERY_QUOTE_LABEL not in latest["answer"] and A.SETTLE_REASON in A.approval_reasons(latest)


def test_a_place_a_person_wrote_over_is_said_when_the_other_one_is_filled(library):  # noqa: F811
    item = stored(library, reply())
    text = item["drafts"][-1]["answer"].replace(C.PLACE.format(n=1), "COMPANY accepts another plan [S1].", 1)
    edited = TQ.add_draft(item["id"], text, [], [], "u1", *OWNER)
    assert A.SETTLE_REASON in A.approval_reasons(press(edited, "A")["drafts"][-1])


@pytest.mark.parametrize("typed", ["- {place}", "COMPANY accepts another plan [S1]. {place}"])
def test_a_place_a_person_moved_or_wrote_beside_is_said_after_the_pick(library, typed):  # noqa: F811
    place = C.PLACE.format(n=1)
    item = stored(library, reply(choice=CHOICE.replace("\nA instruction: Supply Plan 53B [S1].", ""), resolution="- Submit the test record [S2]."))
    edited = TQ.add_draft(item["id"], item["drafts"][-1]["answer"].replace(place, typed.format(place=place), 1), [], [], "u1", *OWNER)
    assert A.SETTLE_REASON in A.approval_reasons(press(edited, "A")["drafts"][-1])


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
    parts = {h: lines for h, lines, _n in M.sections(item, {"paras": [para]}, points, check)}
    assert sum("does not accept another plan" in x for lines in parts.values() for x in lines) == 1
    assert "write A or B" in parts["How to answer"][0] and any(x.startswith("[S") for x in parts[M.PAPERS])
    page = M.as_html(M.DECIDE, item, {"paras": [para]}, points, check)
    assert page.count("does not accept another plan") == 1 and "Text A" in page and "Text B" in page


def test_what_was_said_of_the_text_not_taken_goes_with_it(library):  # noqa: F811
    false = {**TESTED, "quote": "Every seal is painted green by the vendor at the works."}
    item = stored(library, reply(evaluation="[COMPANY decides 1]", resolution="- [COMPANY decides 1]", sources=(PLAN, false), choice=CHOICE.replace("shown [S2]", 'shown, "painted green at the works" [S2]')))
    assert A.approval_reasons(press(item, "A")["drafts"][-1]) == []


def test_a_cost_sentence_of_the_ai_stays_held_when_a_person_edited_before_the_pick(library):  # noqa: F811
    item = stored(library, reply(choice=CHOICE.replace("another plan [S1].", "another plan [S1]. There is no added cost and no extra time.")))
    edited = TQ.add_draft(item["id"], item["drafts"][-1]["answer"].replace("Every seal is tested", "Each seal is tested"), [], [], "u1", *OWNER)
    assert not edited["drafts"][-1]["model"] and C.listed(edited["drafts"][-1])
    assert A.COST_REASON in A.approval_reasons(press(edited, "A")["drafts"][-1])
    assert A.COST_REASON not in A.approval_reasons(press_again(item, edited)["drafts"][-1])


def press_again(item, edited):
    """The other text of the same version, on a copy of it that stands as the newest."""
    again = TQ.add_draft(item["id"], edited["drafts"][-1]["answer"] + "\n", [], [], "u1", *OWNER)
    return press(again, "B")


def test_a_paper_without_a_mark_is_named_in_the_basis_only_with_its_text(library):  # noqa: F811
    from tests.test_wp009_tq_agent import _doc

    _doc("let", "INV-LET-9.pdf", "The vendor asks for a longer test at the works before shipment.", number="INV-LET-9")
    item, readable = library
    paper = {"n": 3, "document_id": "let", "page": 1, "clause": "", "quote": "The vendor asks for a longer test at the works before shipment."}
    made = draft(item, readable | {"let"}, played(reply(sources=(PLAN, TESTED, paper), choice=CHOICE.replace("shown [S2]", "shown [S2][S3]")), opens=(("read_pages", {"document_id": "spec", "first_page": 1}), ("read_pages", {"document_id": "let", "first_page": 1}))))
    draft_of = {"answer": made["result"]["answer"], "model": "m"}
    choice = C.listed(draft_of)[0]
    if choice["b"]["papers"]:
        assert "INV-LET-9" not in letter_part(draft_of["answer"])
        assert "INV-LET-9" in letter_part(C.with_pick(draft_of["answer"], choice, "B")) and "INV-LET-9" not in letter_part(C.with_pick(draft_of["answer"], choice, "A"))
    else:
        assert "INV-LET-9" not in letter_part(C.with_pick(draft_of["answer"], choice, "A"))


def test_the_basis_line_of_an_unmarked_paper():
    text = "\n".join(["**Company evaluation**", C.PLACE.format(n=1), "", "**Resolution / instruction**", "- Go on.", "", "**Basis**", "- Book one [S1]", "", "**Notes for the engineer (not sent)**",
                      "- Choice 1: Q?", "- Choice 1, for A: x", "- Choice 1, for B: y", "- Choice 1, evaluation A: Yes.", "- Choice 1, evaluation B: No.", "- Choice 1, paper B: Letter nine, page 1"])  # fmt: skip
    choice = C.listed({"answer": text})[0]
    taken = C.with_pick(text, choice, "B")
    assert "- Book one [S1]\n- Letter nine, page 1\n\n**Notes" in taken and "Letter nine" not in C.with_pick(text, choice, "A")
    assert "Letter nine, page 1" in letter_part(C.with_pick(text.replace("**Basis**\n- Book one [S1]\n\n", ""), choice, "B"))


@pytest.mark.parametrize(("title", "a", "b"), [("### **Choice 1**", "A: evaluation", "**B evaluation:**"), ("Choice 1: the plan", "Text A evaluation", "Evaluation B"), ("Choice 1 -", "A evaluation (advised)", "B - evaluation")])
def test_other_ways_to_write_a_choice_are_read(title, a, b):
    lines = [title, "- Question: Which one?", "For text A: x", "For B: y", f"{a}: Yes.", "A instruction:", "- Do this.", "- Do that.", f"{b}{'' if ':' in b else ':'} No.", "B instruction: None for this point."]
    found, loose = C.read(lines)
    assert not loose and found[1]["question"] == "Which one?" and found[1]["a evaluation"] == "Yes." and found[1]["b evaluation"] == "No."
    assert [x for x in found[1]["a instruction"] if x] == ["Do this.", "Do that."] and found[1]["b instruction"] == []


def test_one_number_twice_words_beside_a_place_and_no_action_left_hold(library):  # noqa: F811
    assert C.read((CHOICE + "\n" + CHOICE).split("\n"))[0] == {}
    beside = stored(library, reply(evaluation="For the pump [COMPANY decides 1] and nothing else."))
    assert A.SETTLE_REASON in A.approval_reasons(press(beside, "A")["drafts"][-1])
    _first, second, notes = C.shown_in_letter(["[COMPANY decides 1]"], ["1. [COMPANY decides 1]"], C.read(CHOICE.split("\n"))[0])
    assert second == ["- Choice 1, text A: Supply Plan 53B [S1]."] and notes == []


def test_a_pick_that_leaves_the_contractor_no_action_is_said_and_holds(library):  # noqa: F811
    bare = stored(library, reply(resolution="- [COMPANY decides 1]"))
    assert A.approval_reasons(press(bare, "B")["drafts"][-1]) == [A.SETTLE_REASON]


def test_a_missing_clause_said_in_one_text_only_stays_a_point():
    lines = ["Common.", "Choice 1, text A: said", "Choice 1, text B: other"]
    assert C.on_every_side(lambda x: [] if any("said" in y for y in x) else ["f"], lines) == ["f"]
    assert C.on_every_side(lambda x: [] if any("said" in y for y in x) else ["f"], [*lines[:2], "Choice 1, text B: said"]) == []


def test_the_writer_gets_an_open_choice_back_in_its_own_form(library):  # noqa: F811
    from app import technical_query_remark

    told = technical_query_remark._letter(stored(library, reply())["drafts"][-1]["answer"])
    assert "[COMPANY decides 1]" in told and "Choices for COMPANY\nChoice 1\nQuestion: Is another plan accepted?" in told and "Choice 1, " not in told


def test_a_word_file_offers_no_choice(library):  # noqa: F811
    assert C.listed({**stored(library, reply())["drafts"][-1], "prompt_version": "word-import-1"}) == []


def test_hostile_text_is_read_quickly():
    import time

    began = time.monotonic()
    for text in ("[" * 100_000, "[COMPANY " * 12_000, "COMPANY " * 12_000, "- Choice 1, evaluation A: " * 4_000, "choice " * 14_000, "A" + " " * 100_000):
        C.open_in(text), C.read([text]), C.listed({"answer": text}), C.to_notes(text)
    assert time.monotonic() - began < 5


def test_a_question_about_words_of_the_text_not_taken_goes_with_it(library):  # noqa: F811
    item = stored(library, reply(choice=CHOICE.replace("another plan [S1].", "another plan (COMPANY's decision pending) [S1].")))
    assert A.approval_reasons(press(item, "B")["drafts"][-1]) == []
    assert A.SETTLE_REASON in A.approval_reasons(press(stored_again(item), "A")["drafts"][-1])


def stored_again(item):
    """The first version once more, as the newest one."""
    first = item["drafts"][-1]
    now = TQ.get(item["id"], *OWNER)
    return TQ.add_draft(item["id"], first["answer"], [], [], "u1", *OWNER, model="claude-app", checked_from=now["drafts"][-1]["id"])
