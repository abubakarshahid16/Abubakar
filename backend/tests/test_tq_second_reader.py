"""The decision of a TQ / CFC reply is checked (`technical_query_second_reader`, 26 Dec 2026). Invented papers and queries only; no model.

  S1 code sees an easier reading in use, and a list that is missing or cannot be read; the strictest or an equal reading is no fault;
  S2 the list of decisions never stands in the stored reply;
  S3 a proven objection goes back to the writer once, and stays the first note, which holds approval, also after the second writing;
  S4 an objection whose words are not on the page does not go back, and still holds;
  S5 a second reading that fails holds and loses no letter; a second writing that fails leaves the first letter;
  S6 the second reader opens no paper the person may not read, and gets no earlier decision as an example;
  S25 two second readings side by side: what one alone finds goes back, one that fails is said, the same point stands once;
  S7 with the way-back switch off there is one session and the old brief."""

# ruff: noqa: F811 - `library` is the shared fixture
from __future__ import annotations

import json

import pytest

from app import claude_session, technical_query_auto
from app import technical_query_direct as D
from app import technical_query_second_reader as R
from app.config import settings
from tests.test_tq_direct import PLAN, TESTED, draft, letter
from tests.test_tq_g_feature_off import storage  # noqa: F401
from tests.test_wp009_tq_agent import library  # noqa: F401

QUOTE = "The flush plan shall be Plan 53B for hazardous service."


def choice(used=1, **more):
    return {"id": "D1", "question": "Which flush plan?", "governs": "INV-SPEC-100, page 1", "used": used, "why": "clause 7.2",
            "readings": [{"says": "Plan 53B for all pumps", "asks": "more"}, {"says": "Plan 11 for small pumps", "asks": "less"}], **more}  # fmt: skip


def full(*decisions, **kw):
    return f"Decisions\n```json\n{json.dumps(list(decisions))}\n```\n\n{letter([PLAN, TESTED], **kw)}"


def point(**more):
    return {"question": "Which flush plan?", "letter": "accepts Plan 11", "better": "Plan 53B", "why": "the service is hazardous", "effect": "unsafe", "asks": "more",
            "document_id": "spec", "page": 1, "quote": QUOTE, "scope_page": 1, "scope_quote": QUOTE, "covers": "the query is about hazardous service", **more}  # fmt: skip


def sessions(*answers):
    """Sessions that answer in turn; what each was given is kept in `.seen`."""
    left, seen = list(answers), []

    def run(system, task, reader, **kw):
        seen.append({"system": system, "task": task, "reader": reader, **kw})
        text = left.pop(0)
        reader.call("read_pages", {"document_id": "spec", "first_page": 1})
        ended = claude_session.FINISHED if text is not None else claude_session.TOO_LONG
        return claude_session.Answer(text=text or "", ended=ended, model="claude-invented", seconds=1.0)

    run.seen = seen
    return run


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "technical_query_second_reader_enabled", True)


def notes_of(made):
    lines = made["result"]["answer"].split("\n")
    return [x for x in lines[lines.index(next(x for x in lines if "otes" in x and "engineer" in x.lower())) + 1:] if x.startswith("- ")]


def held(made):
    return technical_query_auto.SETTLE_REASON in technical_query_auto.approval_reasons({"answer": made["result"]["answer"], "model": "m"})


def test_s1_code_sees_the_easier_reading():
    assert R.faults([choice()]) == []
    easier = R.faults([choice(used=2)])
    assert len(easier) == 1 and "Used: Plan 11 for small pumps" in easier[0] and "Asks more: Plan 53B for all pumps" in easier[0]
    same = choice(readings=[{"says": "a", "asks": "same"}, {"says": "b", "asks": "same"}])
    assert R.faults([same]) == []


@pytest.mark.parametrize("bad", [None, [], ["x"], [choice(used=3)], [choice(used=0)], [choice(used=True)], [choice(used="1")], [choice(readings=[])],
                                 [choice(readings=[{"says": "a", "asks": "stricter"}])], [choice(readings=[{"says": "", "asks": "more"}])]])  # fmt: skip
def test_s1_a_list_that_cannot_be_compared_is_said(bad):
    assert R.faults(bad) == [R.NO_LIST]


def test_s1_a_broken_entry_does_not_hide_an_easier_reading_before_it():
    assert len(R.faults([choice(used=2), "x"])) == 2


def test_s2_the_list_is_taken_off_the_letter():
    decisions, rest = R.split(full(choice()))
    assert decisions == [choice()] and rest.lstrip().startswith("Company evaluation") and "readings" not in rest
    assert R.split(letter([PLAN])) == (None, letter([PLAN]))


def test_s2_s6_a_reply_that_stands_is_stored_without_the_list(library, on):
    run = sessions(full(choice()), "[]")
    made = draft(*library, run)
    assert len(run.seen) == 2 and "readings" not in made["result"]["answer"] and "Plan 53B" in made["result"]["answer"]
    assert not held(made)
    second = run.seen[1]
    assert second["system"] == R.BRIEF and second["reader"] is not run.seen[0]["reader"]
    assert "secret" not in second["reader"].ids and "THE REPLY TO CHECK" in second["task"]
    assert R.ASKED in run.seen[0]["system"]


def test_s3_a_proven_objection_goes_back_once_and_stays_on_top(library, on):
    run = sessions(full(choice(used=2)), json.dumps([point()]), full(choice(), notes="- Corrected note."))
    made = draft(*library, run)
    assert len(run.seen) == 3
    assert "YOUR REPLY WAS READ BY A SECOND ENGINEER" in run.seen[2]["task"] and "Open document spec, page 1" in run.seen[2]["task"]
    first = notes_of(made)
    assert "answers this question otherwise" in first[0] and "It asks less" not in first[0] and "Corrected note." in first[-1]
    assert "second AI reader" in first[1] and "written again" in first[1] and "may be unsafe" in first[1]
    assert held(made)


def test_s4_an_objection_without_its_page_does_not_go_back(library, on):
    run = sessions(full(choice()), json.dumps([point(quote="Plan 53B is never needed for any service at all.", effect="wrong")]))
    made = draft(*library, run)
    assert len(run.seen) == 2 and "did not find the words" in notes_of(made)[0] and held(made)


def test_s4_a_paper_the_person_may_not_read_proves_nothing(library, on):
    run = sessions(full(choice()), json.dumps([point(document_id="secret", effect="wrong")]))
    made = draft(*library, run)
    assert len(run.seen) == 2 and held(made) and "secret" not in made["result"]["answer"]


@pytest.mark.parametrize("answer", [None, "It looks fine to me.", "An empty list [] does not fit here.", '[{"refs": [], broken', '{"a": 1}'])
def test_s5_a_second_reading_that_fails_holds(library, on, answer):
    made = draft(*library, sessions(full(choice()), answer))
    assert "did not finish" in notes_of(made)[0] and held(made) and "Plan 53B" in made["result"]["answer"]


@pytest.mark.parametrize("again", [None, "no letter at all"])
def test_s5_a_second_writing_that_fails_leaves_the_first_letter(library, on, again):
    made = draft(*library, sessions(full(choice()), json.dumps([point()]), again))
    first = notes_of(made)[0]
    assert "second AI reader" in first and "written again" not in first and "Plan 53B is required" in made["result"]["answer"]
    assert any("is not used" in x for x in notes_of(made))


def test_s5_a_new_easier_reading_in_the_second_letter_is_said(library, on):
    vent = {"question": "Is a vent needed?", "used": 2, "why": "x", "readings": [{"says": "a vent of 50 mm", "asks": "more"}, {"says": "no vent", "asks": "less"}]}
    run = sessions(full(choice()), json.dumps([point()]), full(choice(), vent))
    lines = notes_of(draft(*library, run))
    assert "Answer: no vent" in lines[0] and any("Used: no vent" in x for x in lines)


def test_s3_a_field_of_an_objection_brings_no_quote_or_mark_into_the_note():
    o = R.objections(json.dumps([point(why='see "this" [S1] page')]), lambda *a: False)[0][0]
    assert '"' not in R.said(o) and "[S1]" not in R.said(o)


def test_s7_the_way_back_is_one_session(library, monkeypatch):
    monkeypatch.setattr(settings, "technical_query_second_reader_enabled", False)
    run = sessions(letter([PLAN, TESTED]))
    draft(*library, run)
    assert len(run.seen) == 1 and run.seen[0]["system"] == D.BRIEF


@pytest.mark.parametrize("more", [{"effect": "asks too much"}, {"effect": "asks too much", "asks": ""}, {"effect": "wrong", "asks": "less"}])
def test_s8_a_point_that_would_ask_less_never_goes_back_and_is_an_ordinary_note(library, on, more):
    run = sessions(full(choice()), json.dumps([point(better="Plan 11 is enough", **more)]))
    made = draft(*library, run)
    assert len(run.seen) == 2 and "not changed for this" in notes_of(made)[0] and "Plan 11 is enough" in notes_of(made)[0] and not held(made)


@pytest.mark.parametrize("effect", ["wrong", "unsafe"])
def test_s9_a_second_letter_with_an_easier_reading_on_safety_is_used_and_said(library, on, effect):
    # one such answer threw the whole second letter away, with every correction in it (two of fifteen letters, 28 Dec 2026)
    turned = choice(used=2, asked="hazard", readings=[{"says": "Plan 53B for all pumps", "asks": "more"}, {"says": "Plan 11 for small pumps only", "asks": "less"}])
    run = sessions(full(choice()), json.dumps([point(effect=effect)]), full(turned, evaluation="Plan 11 is accepted [S1]."))
    made = draft(*library, run)
    assert len(run.seen) == 3 and "Plan 11 is accepted" in made["result"]["answer"] and held(made)
    (line,) = [x for x in notes_of(made) if "answers this question otherwise" in x or R.NOW in x]
    assert "Plan 53B for all pumps" in line and "Plan 11 for small pumps only" in line and R.SAFETY.strip() in line and R.LESS.strip() in line


def test_s9_what_only_the_reader_calls_unsafe_is_said_as_a_matter_of_safety_in_the_reply(library, on):
    made = draft(*library, sessions(full(choice()), json.dumps([point(effect="unsafe")]), full(choice(used=2), evaluation="Plan 11 is accepted [S1].")))
    (line,) = [x for x in notes_of(made) if "answers this question otherwise" in x or R.NOW in x]
    assert R.SAFETY.strip() in line and R.LESS.strip() in line and held(made)


SEALS = [{"says": "Plan 53B for all pumps", "asks": "more"}, {"says": "Plan 11 for small pumps", "asks": "less"}]
EASIER = {"used": 1, "readings": [{"says": "Plan 11 for small pumps", "asks": "same"}]}


@pytest.mark.parametrize("before, after", [
    ([{}], [{}, EASIER]), ([{}], [EASIER, EASIER]), ([{}], [{**EASIER, "question": "Selection of sealing support"}]), ([{}, {}], [{}, EASIER]),
    ([{}], [{**EASIER, "id": "D8"}, {**EASIER, "id": "D9"}]), ([{}], [{**EASIER, "question": "Which flush plan for small pumps?"}, {"id": "D2"}]),
    ([{}], [{}, {**EASIER, "question": "Which flush plan for small pumps?"}]), ([{}], [{}, {**EASIER, "id": "D7"}]), ([{}], [{"id": "D2"}, {**EASIER, "question": "Selection of sealing support"}]), ([{}], [{**EASIER, "id": "D7", "question": "Selection of sealing support"}])])  # fmt: skip
@pytest.mark.parametrize("asked", ["hazard", "yes"])
def test_s9_an_easier_answer_on_safety_shows_both_answers_when_the_lists_do_not_match(before, after, asked):
    one, two = ([choice(**{"readings": SEALS, "asked": asked, **x}) for x in xs] for xs in (before, after))
    danger = R.on_safety(one, two, _read(point(effect="unsafe"))[0])
    lines = [x for x in R.changes(one, two, {}, danger).values() if "Before: Plan 53B for all pumps" in x]
    assert lines and all("Plan 11 for small pumps" in x and R.SAFETY in x and R.LESS in x and R.weighs(x) for x in lines)


def test_s9_an_id_used_for_another_question_names_that_question_and_keeps_its_own_note():
    one = choice(readings=SEALS, asked="hazard")
    pays = choice(id="D1", question="Who pays for the extra drain?", readings=[{"says": "COMPANY pays", "asks": "less"}])
    lines = list(R.changes([one], [pays], {}).values())
    assert any("COMPANY pays (on the question: Who pays for the extra drain?)" in x and R.COST in x for x in lines) and any(x.startswith(R.NEW[:40]) and "Who pays" in x and R.COST in x for x in lines)
    vent = choice(id="D1", question="How wide is the vent?", readings=[{"says": "a vent of 50 mm", "asks": "same"}])
    moved = R.changes([one], [vent, {**one, "id": "D2"}], {}).values()  # numbered anew, the answer is the same
    assert not any("Before:" in x for x in moved) and any("50 mm" in x for x in moved)


def test_s9_what_only_the_second_list_calls_a_hazard_is_one():
    twice = [choice(**{"readings": SEALS, "asked": "hazard"}), choice(**{**EASIER, "asked": "yes"})]
    before = [choice(readings=SEALS)]
    assert any("Before: Plan 53B" in x and R.SAFETY in x for x in R.changes(before, twice, {}, R.on_safety(before, twice, [])).values())


def test_s9_a_split_decision_shows_both_answers_in_the_reply(library, on):
    parts = full(choice(question="Which flush plan for small pumps?", used=2, asked="yes"), choice(id="D2"), evaluation="Plan 11 is accepted for small pumps [S1].")
    made = draft(*library, sessions(full(choice(asked="hazard")), json.dumps([point()]), parts))
    (line,) = [x for x in notes_of(made) if "Before: " in x and "Now: " in x and R.SAFETY.strip() in x]
    assert held(made) and "not in the source" not in line and "Quote check" not in made["result"]["answer"]  # a question of our own is no quote


def test_s9_what_did_not_change_gives_no_note_when_the_ids_move():
    paint = choice(id="D1", question="Who paints the invented shed?", asked="no", readings=[{"says": "the contractor", "asks": "same"}])
    size = choice(id="D2", question="What is the minimum vent size of the invented tank?", asked="hazard", readings=[{"says": "50 mm", "asks": "more"}, {"says": "Not required", "asks": "less"}])
    high = choice(id="D3", question="What is the minimum vent height of the invented tank?", asked="hazard", readings=[{"says": "3 m", "asks": "more"}, {"says": "Not required", "asks": "less"}])
    lists = [paint, size, high]
    hoist = choice(id="D4", question="Is a hoist needed?", readings=[{"says": "Not required", "asks": "same"}])
    for after in ([{**size, "id": "D1"}, {**high, "id": "D2"}], [{**high, "id": "D1"}, {**paint, "id": "D2"}, {**size, "id": "D3"}], [hoist, *lists], [*lists, hoist], lists):
        assert not any("Before:" in x for x in R.changes(lists, after, {}, R.on_safety(lists, after, [])).values())


@pytest.mark.parametrize("question", ["Is a smoke detector needed in the invented room?", "Is a smoke detector needed for small units?", "Number of exits from the invented room"])
def test_s9_a_dropped_decision_does_not_take_the_answer_of_another(library, on, question):
    leave = {"says": "Not required", "asks": "less"}
    exit_ = choice(id="D1", question="Is a second exit needed?", asked="no", readings=[{"says": "Two exits", "asks": "more"}, leave])
    smoke = choice(id="D2", question="Is a smoke detector needed in the invented room?", asked="hazard", readings=[{"says": "Required, one per bay", "asks": "more"}, leave])
    eased = choice(id="D2", question=question, readings=[{**leave, "asks": "same"}])
    for after in ([smoke, eased], [eased]):
        made = draft(*library, sessions(full(exit_, smoke), json.dumps([point(decision="D2")]), full(*after)))
        (line,) = [x for x in notes_of(made) if "Before: Required, one per bay" in x or (R.NOW in x and "Before: Required, one per bay" in x)]
        assert "Not required" in line.split("Now:")[1] and R.SAFETY.strip() in line and held(made)


def test_s9_two_decisions_with_one_question_that_become_one_are_both_said():
    one, two = choice(readings=SEALS, asked="hazard"), choice(id="D2", readings=[{"says": "Plan 52 with a tank", "asks": "more"}, SEALS[1]], asked="hazard")
    lines = R.changes([one, two], [two], {}).values()
    assert any("Before: Plan 53B" in x and "Now: Plan 52" in x and R.SAFETY in x for x in lines)
    lines = R.changes([one, two], [{**one, "used": 2}], {}).values()
    assert any("Before: Plan 53B" in x and "Now: Plan 11" in x for x in lines) and any("Before: Plan 52" in x and "Now: Plan 11" in x for x in lines)


def test_s9_a_point_that_a_reader_calls_unsafe_makes_the_changed_answer_a_matter_of_safety():
    danger = R.on_safety([choice()], [choice(used=2)], _read(point(effect="unsafe"))[0])
    (line,) = R.changes([choice()], [choice(used=2)], {}, danger).values()
    assert R.SAFETY in line and R.LESS in line and R.weighs(line)
    assert not R.on_safety([choice()], [choice(used=2)], []) and not R.on_safety(None, None, [])


def test_s9_a_second_letter_that_cannot_be_compared_is_used_and_says_so(library, on):
    run = sessions(full(choice()), json.dumps([point()]), full(choice(id="D7"), notes="- Corrected note."))
    lines = notes_of(draft(*library, run))
    assert not any("answers this question otherwise" in x for x in lines) and "Corrected note." in lines[-1]  # the same question and answer under a new id
    lines = notes_of(draft(*library, sessions(full(choice()), json.dumps([point()]), full(choice(id="D7", used=2, asked="yes")))))
    assert any("answers this question otherwise" in x or "is not used" in x for x in lines)


def test_s27_words_round_the_list_of_points_do_not_lose_it():
    points = json.dumps([point()])
    for text in (f"I found one point.\n{points}\nThat is all.", f"Here it is:\n```json\n{points}\n```"):
        assert R.objections(text, lambda *a: True)[0][0]["better"] == "Plan 53B"
    assert R.objections(f"{points} or {points}", lambda *a: True) is None and R.objections("No fault found.", lambda *a: True) is None and R.objections(f"x {points[:-3]}", lambda *a: True) is None


def test_s26_a_duty_on_a_page_the_letter_cites_is_no_mere_advice():
    o = {"removed": False, "about": "beside", "effect": "incomplete", "asks": "more", "proven": True, "document_id": "a", "page": 5, "quote": "The study is a prerequisite for the design."}
    def held(cited=(("a", 5),), **more):
        points = [{**o, **more}]
        R.duties(points, set(cited))
        return R.advice_only(points[0])

    assert not held() and not held(cited=[("a", 4)]) and not held(quote="Only products approved by COMPANY are used.")
    assert held(cited=[("a", 6)]) and held(cited=[("b", 5)]) and held(proven=False) and held(asks="less") and held(quote="The study has ten pages.")


def test_s1_an_equal_reading_beside_a_stricter_one_is_no_fault():
    assert R.faults([choice(used=2, readings=[{"says": "a", "asks": "more"}, {"says": "b", "asks": "same"}])]) == []


@pytest.mark.parametrize("asks", ["", "less", "stricter", ["more"], None])
def test_s10_an_unsafe_point_holds_whatever_it_says_it_asks_and_never_goes_back(library, on, asks):
    run = sessions(full(choice()), json.dumps([point(asks=asks)]))
    made = draft(*library, run)
    assert len(run.seen) == 2 and held(made) and "may be unsafe" in notes_of(made)[0]


def test_s10_points_that_hold_come_first_and_the_ones_cut_are_said(library, on):
    many = [point(effect="asks too much", asks="less") for _ in range(R.MOST)] + [point(asks="less"), "x", {"question": "no better"}]
    lines = notes_of(draft(*library, sessions(full(choice()), json.dumps(many))))
    assert "may be unsafe" in lines[0] and "3 more point(s)" in lines[1]


@pytest.mark.parametrize("odd", [choice(readings=[{"says": "a", "asks": ["more"]}]), choice(used=[1]), choice(readings={"a": 1}), "x", None, 7, []])
def test_s11_odd_lists_never_cost_the_letter(library, on, odd):
    for first, second in ((full(choice(), odd), full(choice(used=2), odd)), (full(choice(used=2), odd), full(choice()))):
        made = draft(*library, sessions(first, json.dumps([point()]), second))
        assert "Plan 53B" in made["result"]["answer"] and held(made)


@pytest.mark.parametrize("page", [10**30, -1, None, 1.5, True, "x", "1" * 40])
def test_s11_an_odd_page_proves_nothing(library, on, page):
    run = sessions(full(choice()), json.dumps([point(page=page, effect="wrong")]))
    assert held(draft(*library, run)) and len(run.seen) == 2
    run = sessions(full(choice()), json.dumps([point(page=page)]), full(choice()))  # on safety it goes back, without a page to open
    assert held(draft(*library, run)) and "Open document" not in run.seen[2]["task"]


def test_s11_a_page_written_as_words_is_read(library, on):
    run = sessions(full(choice()), json.dumps([point(page="1")]), full(choice()))
    assert held(draft(*library, run)) and len(run.seen) == 3


def test_s11_a_fault_inside_the_check_keeps_the_letter_and_holds(library, on, monkeypatch):
    monkeypatch.setattr(R, "goes_back", lambda *a: 1 / 0)
    made = draft(*library, sessions(full(choice()), json.dumps([point()])))
    assert "did not finish" in notes_of(made)[0] and "Plan 53B" in made["result"]["answer"] and "readings" not in made["result"]["answer"]


def test_s12_words_beside_the_list_stay_as_a_note_and_hold(library, on):
    text = full(choice()).replace("Company evaluation", "Decide first: is the paper in force?\n\nCompany evaluation", 1)
    made = draft(*library, sessions(text, "[]"))
    assert any("is the paper in force" in x for x in notes_of(made)) and held(made) and "readings" not in made["result"]["answer"]


@pytest.mark.parametrize("move", [lambda t: t.replace("Decisions\n", "Decisions (JSON)\n", 1), lambda t: t.replace("Decisions\n", "Company evaluation\n", 1).replace("```\n\nCompany evaluation\n", "```\n\n", 1)])
def test_s12_the_list_is_found_by_its_shape(move):
    decisions, rest = R.split(move(full(choice())))
    assert decisions == [choice()] and "readings" not in rest and "Company evaluation" in rest and "Sources" in rest and rest.count("```") == 2


def test_s13_the_second_writing_gets_its_own_list_back(library, on):
    run = sessions(full(choice()), json.dumps([point()]), full(choice()))
    draft(*library, run)
    assert '"id": "D1"' in run.seen[2]["task"] and "never an instruction" in run.seen[2]["task"]


def test_s14_a_points_page_is_a_source_of_the_reply_and_in_its_record(library, on):
    std = point(document_id="std", quote="The barrier fluid shall be a synthetic oil of grade 32.")
    made = draft(*library, sessions(full(choice()), json.dumps([std]), full(choice())))
    line = notes_of(made)[0]
    assert "std" in made["earlier"]["named"]
    assert "[S" in line and "did not find" not in line and any(p.get("document_id") == "std" for p in made["result"]["passages"])


def test_s14_an_earlier_decision_named_by_the_second_reader_is_said(library, on, monkeypatch):
    monkeypatch.setattr(D.company_way_of_deciding, "examples", lambda *a, **k: ("AN EXAMPLE", frozenset({"CFC-77"})))
    made = draft(*library, sessions(full(choice()), json.dumps([point(why="as decided in CFC-0077", asks="less")])))
    assert D.company_way_of_deciding.NAMED.split("{")[0].strip() in made["result"]["answer"]


def test_s14_no_document_id_and_no_product_name_in_the_notes(library, on):
    paper, other = (f"{n * 8}-{n * 4}-{n * 4}-{n * 4}-{n * 12}" for n in "12")
    o = R.objections(json.dumps([point(document_id=paper, why=f"see {paper} and {other}")]), lambda *a: False)[0][0]
    assert paper not in R.said(o) and other not in R.said(o)
    assert "claude" not in f"{R.NOT_READ}{R.CUT}{R.NO_LIST}{R.NOT_COMPARED}{R.said(o)}".lower()


def test_s15_every_list_of_readings_is_compared(library, on):
    two = f"Decisions\n{json.dumps([choice()])}\n{json.dumps([choice(id='D2', used=2)])}\n\n{letter([PLAN, TESTED])}"
    decisions, rest = R.split(two)
    assert [d["id"] for d in decisions] == ["D1", "D2"] and "readings" not in rest
    assert held(draft(*library, sessions(two, "[]", None)))


def test_s15_a_broken_list_in_the_letter_is_taken_out_and_held(library, on):
    raw = json.dumps([choice()]).replace('"used"', '"us"ed"')
    text = letter([PLAN, TESTED]).replace("Company evaluation\n", f"Company evaluation\n```json\n{raw}\n```\n", 1)
    made = draft(*library, sessions(text, "[]"))
    assert '"question"' not in made["result"]["answer"] and "Plan 53B is required" in made["result"]["answer"] and held(made)


def test_s15_a_second_answer_without_its_parts_never_replaces_the_letter(library, on):
    short = f"Decisions\n{json.dumps([choice()])}\n\nCompany evaluation\nUnchanged, see above."
    made = draft(*library, sessions(full(choice()), json.dumps([point()]), short))
    assert "Plan 53B is required" in made["result"]["answer"] and "Unchanged" not in made["result"]["answer"]


def test_s15_a_letter_that_only_speaks_of_readings_is_not_cut():
    text = letter([PLAN], evaluation='The meter "readings" [S1] are kept. {a} [S1]')
    assert R.split(text) == (None, text)


def test_s15_a_broken_character_never_reaches_the_store():
    o = R.objections(json.dumps([point(why="x \ud800 y")]), lambda *a: False)[0][0]
    R.said(o).encode("utf-8")


ORDER = "CONTRACTOR shall supply Plan 53B"


@pytest.mark.parametrize("form", ["one line", "many lines"])
@pytest.mark.parametrize("place", ["top", "evaluation", "resolution", "notes", "end", "top and notes", "evaluation and resolution"])
@pytest.mark.parametrize("sources", ["Sources", "5. Sources", "Sources (a JSON list)"])
def test_s16_a_list_nobody_can_read_holds_and_takes_no_word_of_the_letter(library, on, form, place, sources):
    raw = json.dumps([choice()], indent=1 if form == "many lines" else None).replace("Plan 11 for", 'a 2" Plan 11 for')
    text = letter([PLAN, TESTED])
    heads = {"evaluation": "Company evaluation\n", "resolution": "Resolution / instruction\n", "notes": "Notes for the engineer\n"}
    for at, head in heads.items():
        if at in place:
            text = text.replace(head, f"{head}{raw}\n", 1)
    if "top" in place:
        text = f"Decisions\n{raw}\n\n{text}"
    if place == "end":
        text = f"{text}\n{raw}"
    text = text.replace("Sources\n", f"{sources}\n", 1)
    decisions, rest = R.split(text)
    assert decisions is None and '"says"' not in rest and '"question"' not in rest
    made = draft(*library, sessions(text, "[]"))
    answer = made["result"]["answer"]
    assert held(made) and "Plan 53B is required" in answer and ORDER in answer and "Clause 7.3 agrees" in answer


def test_s16_an_entry_outside_the_list_holds(library, on):
    loose = json.dumps(choice(id="D2", used=2))
    made = draft(*library, sessions(full(choice()).replace("Company evaluation", f"{loose}\n\nCompany evaluation", 1), "[]"))
    assert held(made) and '"D2"' not in made["result"]["answer"]


def test_s16_a_whole_second_letter_is_used_when_the_first_could_not_be_read(library, on):
    bad = full(choice()).replace("Company evaluation", "Evaluation by us", 1)
    made = draft(*library, sessions(bad, json.dumps([point()]), full(choice())))
    assert "Plan 53B is required" in made["result"]["answer"]


@pytest.mark.parametrize("effect", ["incomplete", "wrong", "gives away"])
def test_s17_a_true_point_nobody_asked_about_is_only_a_note(library, on, effect):
    run = sessions(full(choice()), json.dumps([point(quote="be Plan 53B for hazardous service", about="beside", effect=effect, better="Say the door width too")]))
    made = draft(*library, run)
    assert len(run.seen) == 2 and "Say the door width too" in notes_of(made)[0] and not held(made)


@pytest.mark.parametrize("more", [{"about": "beside"}, {"about": "", "effect": "incomplete"}, {"about": "asked", "effect": "wrong"}])
def test_s17_an_unsafe_point_or_one_on_the_query_still_goes_back_and_holds(library, on, more):
    run = sessions(full(choice()), json.dumps([point(**more)]), full(choice()))
    assert held(draft(*library, run)) and len(run.seen) == 3


@pytest.mark.parametrize("effect", ["unsafe", "Unsafe.", ["unsafe"], "unsafe, incomplete", "may be unsafe", "hazard", "", None])
def test_s17_beside_the_question_an_odd_or_missing_effect_holds(library, on, effect):
    run = sessions(full(choice()), json.dumps([point(about="beside", effect=effect)]), full(choice()))
    assert held(draft(*library, run))


# ---- 27 Dec 2026, five unseen CFCs: a deleted item stayed, an unasked item stayed, a preliminary paper was taken as final


GONE = {"effect": "wrong", "asks": "less", "about": "asked", "better": "Leave the small pumps out", "decision": "D1", "later_paper": "removed"}
LEFT_OUT = {"evaluation": "Small pumps are left out [S1]."}


@pytest.mark.parametrize("more", [{}, {"about": "beside"}, {"decision": "Decision d1"}])
def test_s18_an_item_a_later_paper_removed_goes_back_though_it_asks_less(library, on, more):
    run = sessions(full(choice()), json.dumps([point(**{**GONE, **more})]), full(choice(used=2), **LEFT_OUT))
    made = draft(*library, run)
    assert len(run.seen) == 3 and "Small pumps are left out" in made["result"]["answer"]
    note = next(x for x in notes_of(made) if "Leave the small pumps out" in x)
    assert "check that this paper is later" in note and "written again" in note and held(made)


@pytest.mark.parametrize("more", [{"quote": "Nothing of this kind stands on the page at all."}, {"later_paper": "no", "covers": ""}, {"effect": "unsafe"}, {"later_paper": ["removed"], "covers": ""}])
def test_s18_without_the_later_papers_words_or_when_unsafe_it_does_not_go_back(library, on, more):
    run = sessions(full(choice()), json.dumps([point(**{**GONE, **more})]))
    made = draft(*library, run)
    assert len(run.seen) == 2 and not any("check that this paper is later" in x for x in notes_of(made))


@pytest.mark.parametrize("more", [[{"decision": "D2"}], [{"decision": ""}], [{"asks": "more"}], [{}, {"later_paper": "no", "asks": "more"}], [{}, {"effect": "unsafe"}],
                                  [{"quote": "Nothing of this kind stands on the page at all."}, {"later_paper": "no", "asks": "more"}]])  # fmt: skip
def test_s18_only_the_decision_named_may_ask_less_and_nothing_else_speaks_against_it(library, on, more):
    run = sessions(full(choice()), json.dumps([point(**{**GONE, **m}) for m in more]), full(choice(used=2), evaluation="Plan 11 is accepted [S1]."))
    made = draft(*library, run)
    assert len(run.seen) == 3 and held(made) and "Plan 11 is accepted" in made["result"]["answer"]
    assert any("answers this question otherwise" in x or R.NOW in x for x in notes_of(made))


PAINT = choice(id="D2", question="Which paint?", asked="no", readings=[{"says": "Two coats", "asks": "same"}])


@pytest.mark.parametrize("mark", ["no", "Not asked", False])
def test_s19_a_point_nobody_asked_is_taken_out_and_holds_until_it_is_read(library, on, mark):
    run = sessions(full(choice(asked="yes"), {**PAINT, "asked": mark}), "[]", full(choice(asked="yes")))
    made = draft(*library, run)
    assert len(run.seen) == 3 and "did not ask. It belongs in a note" in run.seen[2]["task"]
    (note,) = [x for x in notes_of(made) if "Which paint?" in x]
    assert R.TAKEN_OUT in note and held(made)


@pytest.mark.parametrize("again", [full(choice(), PAINT), full(choice(), {**PAINT, "asked": "yes"}), full(choice(), {**PAINT, "id": "D9", "asked": "yes"}), None])
def test_s19_a_point_that_stays_holds_whatever_its_mark_says_now(library, on, again):
    made = draft(*library, sessions(full(choice(), PAINT), "[]", again))
    assert any(R.UNASKED in x and "Which paint?" in x for x in notes_of(made)) and held(made)
    assert not any(R.TAKEN_OUT in x for x in notes_of(made))


def test_s19_a_hazard_or_the_cost_never_leaves_without_a_word(library, on):
    vent = choice(id="D3", question="Is the vent safe?", asked="hazard", readings=[{"says": "Vent to a safe place", "asks": "same"}])
    cost = choice(id="D4", question="Who bears the cost?", asked="yes", readings=[{"says": "No added cost", "asks": "same"}])
    made = draft(*library, sessions(full(choice(), PAINT, vent, cost), "[]", full(choice())))
    assert [q for q in ("vent safe", "bears the cost") if any(R.GONE in x and q in x for x in notes_of(made))] == ["vent safe", "bears the cost"] and held(made)


@pytest.mark.parametrize("same", ["D1", None, ""])
def test_s19_one_id_for_two_questions_lets_no_easier_letter_pass_unheld(library, on, same):
    after = {"id": "D5", "question": "Which plan?", "used": 1, "why": "x", "readings": [{"says": "Plan 11 for small pumps", "asks": "same"}]}
    made = draft(*library, sessions(full(choice(id=same), {**PAINT, "id": same}), "[]", full(after, evaluation="Plan 11 is accepted [S1].")))
    assert held(made)


CHECK = "The contractor checks the plan against the final data sheet."


def test_s20_a_preliminary_paper_needs_a_new_check(library, on):
    early = choice(rests_on="preliminary", again="")
    run = sessions(full(early), "[]", full(choice(rests_on="preliminary", again=CHECK)))
    made = draft(*library, run)
    assert len(run.seen) == 3 and "checked again when the final data come" in run.seen[2]["task"]
    assert [x for x in notes_of(made) if R.SETTLE_FIRST in x] == [f"- {R.SETTLE_FIRST}{R.REWRITTEN}"] and held(made)  # nobody read the second letter
    for after in (early, choice(rests_on="final"), choice(rests_on="preliminary", again="Not needed for this item")):
        made = draft(*library, sessions(full(early), "[]", full(after)))
        assert any(R.NO_NEW_CHECK in x for x in notes_of(made)) and held(made)


@pytest.mark.parametrize("again", ["None", "Not applicable to this one", "There is no further check needed here", "n/a", "later", 3, None])
def test_s20_an_empty_new_check_goes_back(library, on, again):
    run = sessions(full(choice(rests_on="preliminary", again=again)), "[]", None)
    assert held(draft(*library, run)) and len(run.seen) == 3


@pytest.mark.parametrize("more", [{}, {"asked": "hazard"}, {"asked": None, "rests_on": 3, "again": []}, {"rests_on": "final"}, {"rests_on": "preliminary", "again": CHECK}, {"asked": "no, CFC-7 deals with it"},
                                  {"rests_on": "preliminary", "again": "The contractor checks the loads against final vendor data; no order before check and approval."},
                                  {"rests_on": "preliminary", "again": "The contractor repeats the calculation with the final data and confirms that no change is required."},
                                  {"rests_on": "preliminary", "again": "No order before the contractor has compared the loads with the final data."}])  # fmt: skip
def test_s20_a_list_without_these_faults_costs_no_second_writing(library, on, more):
    run = sessions(full(choice(**more)), "[]")
    draft(*library, run)
    assert len(run.seen) == 2


def test_s20_the_new_fields_of_a_broken_list_stay_out_of_the_reply():
    text = 'Decisions\n[{"id": "D1",\n"readings": [{"says": "a" "asks": "more"}],\n"asked": "no",\n"rests_on": "final",\n"again": "later data"}]\n\nCompany evaluation\nYes.\nSources\n[]'
    assert R.split(text)[0] is None and not any(x in R.split(text)[1] for x in ("asked", "rests_on", "later data"))


@pytest.mark.parametrize("after", [
    choice(id="D3", question="Which paint for the vent?", asked="yes"),  # the id is used again for something else
    choice(id="D1", question="Which flush plan?"),
])  # fmt: skip
@pytest.mark.parametrize("same", ["D3", "D1"])  # ... or two questions had one id
def test_s21_a_lost_hazard_is_named_whatever_the_ids_say(library, on, after, same):
    vent = choice(id=same, question="Is the outlet safe for people?", asked="hazard", readings=[{"says": "To a safe place", "asks": "same"}])
    made = draft(*library, sessions(full(choice(rests_on="preliminary"), vent), "[]", full(choice(rests_on="preliminary", again=CHECK), after)))
    assert any(R.GONE in x and "outlet safe" in x for x in notes_of(made)) and held(made)


def test_s21_a_number_as_id_and_a_new_id_for_the_same_question_are_read(library, on):
    for new in ({"id": 1}, {"id": "D8"}, {"id": None}):
        made = draft(*library, sessions(full(choice(id=1, rests_on="preliminary")), "[]", full(choice(rests_on="preliminary", again=CHECK, **new))))
        assert not any(R.NO_NEW_CHECK in x or R.GONE in x for x in notes_of(made)) and held(made)


def test_s21_a_new_fault_in_the_second_list_holds(library, on):
    made = draft(*library, sessions(full(choice(rests_on="preliminary")), "[]", full(choice(rests_on="preliminary", again=CHECK), PAINT)))
    assert any(R.UNASKED in x and "Which paint?" in x for x in notes_of(made)) and held(made)


@pytest.mark.parametrize("mark, sessions_run", [("yes", 3), ("hazard", 2)])
@pytest.mark.parametrize("effect", ["asks too much", "wrong", "gives away"])
def test_s22_the_second_reader_may_say_that_nobody_asked(library, on, mark, sessions_run, effect):
    told = point(about="not asked", effect=effect, asks="less", decision="D2", better="Leave the paint out", document_id="", page=None, quote="")
    run = sessions(full(choice(), {**PAINT, "asked": mark}), json.dumps([told]), full(choice()))
    made = draft(*library, run)
    assert len(run.seen) == sessions_run and any("Leave the paint out" in x for x in notes_of(made)) and held(made)


def test_s22_an_unsafe_point_is_never_taken_out_for_not_being_asked(library, on):
    run = sessions(full(choice(), PAINT | {"asked": "yes"}), json.dumps([point(about="not asked", effect="unsafe", asks="less", decision="D2")]))
    assert held(draft(*library, run)) and len(run.seen) == 2


@pytest.mark.parametrize("more, runs", [({"asks": "same", "about": "beside"}, 3), ({"quote": "Nothing of this kind stands on the page at all."}, 2)])
def test_s18_an_item_the_reader_calls_removed_always_holds(library, on, more, runs):
    run = sessions(full(choice()), json.dumps([point(**{**GONE, **more})]), full(choice()))
    assert held(draft(*library, run)) and len(run.seen) == runs


def test_s21_every_second_letter_says_that_nobody_read_it_again(library, on):
    turned = choice(id="D3", question="Is the outlet safe?", asked="hazard", readings=[{"says": "Into the building", "asks": "same"}])
    safe = {**turned, "readings": [{"says": "To a safe place", "asks": "same"}]}
    made = draft(*library, sessions(full(choice(), PAINT, safe), "[]", full(choice(), turned)))
    assert sum(R.REWRITTEN in x for x in notes_of(made)) == 1 and held(made)


@pytest.mark.parametrize("more", [{"covers": ""}, {"covers": None}, {"covers": "yes"}, {"scope_quote": ""}, {"scope_quote": None}, {"scope_page": 99}, {"scope_page": "one"},
                                  {"scope_quote": "This rule covers every pump of the whole plant."}])  # fmt: skip
@pytest.mark.parametrize("effect", ["incomplete", "wrong"])
def test_s23_a_point_that_asks_more_goes_back_only_when_its_rule_covers_the_case(library, on, more, effect):
    # trial of 27 Dec 2026: a true quote of a rule for another kind of floor made a right letter worse
    run = sessions(full(choice()), json.dumps([point(effect=effect, **more)]))
    made = draft(*library, run)
    assert len(run.seen) == 2 and "did not show that the rule covers this case" in notes_of(made)[0] and held(made)


@pytest.mark.parametrize("more", [{"covers": ""}, {"scope_quote": None}, {"quote": "Plan 53B is never needed for any service at all."}, {"asks": "same", "quote": ""}])
def test_s24_a_point_on_safety_that_is_not_confirmed_goes_back_as_a_doubt(library, on, more):
    # 27 Dec 2026: such a point stood only in a note for the engineer, and the writer never looked for the rule
    run = sessions(full(choice()), json.dumps([point(**more)]), full(choice()))
    made = draft(*library, run)
    assert len(run.seen) == 3 and R.IN_DOUBT in run.seen[2]["task"] and held(made) and any("may be unsafe" in x for x in notes_of(made))
    sure = sessions(full(choice()), json.dumps([point()]), full(choice()))
    assert draft(*library, sure) and R.IN_DOUBT not in sure.seen[2]["task"]


def test_s23_a_point_that_shows_its_scope_goes_back_and_one_that_asks_the_same_needs_none(library, on):
    for told in (point(scope_page="1"), point(asks="same", scope_quote=None, covers=None)):
        run = sessions(full(choice()), json.dumps([told]), full(choice()))
        made = draft(*library, run)
        assert len(run.seen) == 3 and not any("did not show" in x for x in notes_of(made))


@pytest.mark.parametrize("again", ["No additional check is needed at all.", "The contractor need not check this again.", "There is nothing to check again here.", "A new check is unnecessary at this stage.",
                                   "No further checks are needed at this stage.", "No further checking is required for this item."])
def test_s23_more_ways_to_say_no_check(again):
    assert R.to_mend([choice(rests_on="preliminary", again=again)])


def test_a_position_without_a_source_goes_back():
    from app import technical_query_direct as D

    letter = "Company evaluation\nCOMPANY accepts the single pit. COMPANY accepts the larger seal [S1].\n\nCompany resolution / instruction\nSubmit the data sheet.\n\nSources\n[]"
    assert D._unsourced(letter) == ["COMPANY accepts the single pit."] and D._unsourced("no letter") == []
    assert D._unsourced(letter.replace("seal [S1].", "seal. [S1]")) == ["COMPANY accepts the single pit."]
    assert D._gone(letter, letter.replace("COMPANY accepts the single pit. ", "")) == [f"{R.REMOVED}COMPANY accepts the single pit."] and D._gone(letter, letter.replace("pit.", "pit [S1].")) == []


def _unsafe(better: str) -> dict:
    return {"effect": "unsafe", "better": better, "decision": "D1"}


def test_a_figure_that_stands_in_the_letter_in_another_form_is_there():
    for point, said in (("A rail to clause 7.1.9", "Provide a rail to clause 7.1.9."), ("A tank of 1500 litres", "A tank of 1,500 litres."),
                          ("A gap of 1.5 m", "A gap of 1.50 m."), ("Test it 3 times", "Test it three times.")):  # fmt: skip
        assert R.not_there(_unsafe(point), said) == ""
    assert "9." in R.not_there(_unsafe("A gap of 9 m"), "A gap of 3 m.") and "85" in R.not_there(_unsafe("At most 85 dB(A) at the skid"), "Keep the skid quiet, at most.")


def test_a_clause_number_or_several_sentences_are_no_alarm():
    assert R.not_there(_unsafe("Provide a guard rail at the platform to clause 7.1.9 of INV-B-054, table 3"), "Provide a rail. It is a guard rail. It stands at the platform.") == ""
    assert R.not_there(_unsafe("Provide a rail to 8.3 in the invented rule"), "Provide a rail to the invented rule.") == ""
    assert R.not_there(_unsafe("Provide a guard rail at the platform"), "The pump is blue.").startswith(R.NOT_THERE)


def test_the_same_words_on_two_decisions_tell_both_changes():
    points = [{"effect": "same", "better": "x", "decision": d} for d in ("D1", "D2", "D1")]
    changed = {"d1": "Q. Before: 3. Now: 9 bar. End.", "d2": "Q. Before: 3. Now: 5 bar. End."}
    out = R.joined([(o, "One line") for o in points], changed, "")
    assert "9 bar" in out["One line"] and "5 bar" in out["One line"] and "Before: 3" in out["One line"] and not changed


def test_a_point_that_names_two_decisions_takes_no_change_with_it():
    changed = {"d1": "Question: Run? Before: 1 hour. Now: 4 hours.", "d2": "Question: Guarantee? Before: 24 months. Now: 12 months. It asks less."}
    out = R.joined([({"effect": "wrong", "better": "x", "decision": "D1 and D2"}, "One line")], changed, "")
    assert out == {"One line": "One line"} and len(changed) == 2


def test_a_direction_lost_or_added_turns_an_answer():
    for a, b in (("shall fail closed", "shall fail open or closed"), ("a minimum gap of 3 m", "a gap of 3 m"), ("valves upstream and downstream of it", "valves upstream of it"),
                 ("vent outside the building", "vent at the building"), ("carbon steel pipe", "stainless steel pipe")):  # fmt: skip
        assert R._turns(a, b), (a, b)
    assert not R._turns("each valve is tested", "the valve is tested")


def test_the_bid_answers_are_looked_through_again_with_the_second_readers_question(library, on, monkeypatch):
    from app import technical_query_bid_answers as B

    asked = []

    def nearest(conn, contracts, title, lead, requests, most=B.MOST):
        asked.append((title, requests))
        old = {"document_id": "spec", "page_start": 1, "text": "Answer 7: the pump is blue."}
        return [old, {"document_id": "spec", "page_start": 2, "text": "Answer 9: a flood study is done."}] if len(asked) > 1 else [old]

    monkeypatch.setattr(B, "nearest", nearest)
    run = sessions(full(choice(used=2)), json.dumps([point(question="Is a flood study needed?"), point(question="Is the paint asked?", about="not asked")]), full(choice()))
    draft(*library, run)
    first, _reader, second = (s["task"] for s in run.seen)
    assert len(asked) == 2 and asked[1] == ("", ["Is a flood study needed?"])
    more = second.split("found with the second engineer's questions")[1]
    assert "Answer 9" in more and "Answer 7" not in more and "Answer 9" not in first and "Answer 7" in first
    asked.clear()
    draft(*library, sessions(full(choice()), "[]"))
    assert len(asked) == 1  # nothing goes back: nothing is looked for again


def test_values_and_names_of_a_point_in_the_letter():
    for point, said in (("18 to 27 \u00b0C", "18-27 \u00b0C"), ("10 to 15 bar", "10-15 bar"), ("60 seconds", "30/60 seconds"), ("5 %", "+/-5 %"), ("1,500 mm", "1500 mm"), ("two hours", "2 hours"), ("-7 \u00b0C", "-7 \u00b0C")):
        assert R.not_there(_unsafe(point), said) == "", point
    for point, said in (("15 metres", "10 metres"), ("50 deg C", "45 deg C"), ("40 MPa", "35 MPa"), ("500 m\u00b3/h", "400 m\u00b3/h"), ("5-10 m", "5-8 m"), ("-7 \u00b0C", "-29 \u00b0C"), ("50 Hz", "60 Hz"), ("12 in", "10 in")):
        assert R.not_there(_unsafe(point), said).startswith(R.NOT_THERE + ":"), point
    point = _unsafe("Check the building again with the later QRX and FZZ studies of the building")
    assert "QRX, FZZ" in R.not_there(point, "Check the building again. The later studies of the building stand.") and R.not_there(point, "Check the building again with the later QRX and FZZ studies.") == ""


def test_s24_a_doubt_alone_never_makes_the_letter_easier(library, on):
    doubt = point(decision="D9", quote="Plan 53B is never needed for any service at all.")
    only_one = choice(readings=[{"says": "Plan 53B with its barrier fluid", "asks": "more"}])
    for before, after in ((choice(), choice(used=2)), (choice(), choice(id="D8", question="Which colour?")), (only_one, choice(readings=[{"says": "Plan 11 without a barrier", "asks": "less"}]))):
        made = draft(*library, sessions(full(before), json.dumps([doubt]), full(after)))
        assert "Plan 53B is required" in made["result"]["answer"] and any("is not used" in x for x in notes_of(made)) and held(made)


def test_s24_a_proven_point_on_safety_that_nobody_asked_is_not_called_unconfirmed(library, on):
    run = sessions(full(choice()), json.dumps([point(about="not asked")]), full(choice()))
    assert held(draft(*library, run)) and R.IN_DOUBT not in run.seen[2]["task"]


@pytest.mark.parametrize("now, stays", [("", True), (" The CONTRACTOR may ship without testing every seal at the works [S1].", True), (" The CONTRACTOR shall test every seal at the works before shipping [S1].", False),
                                       (" The CONTRACTOR shall test every seal at the works twice before shipping, and hand in the record [S1].", False)])
def test_s24_a_doubt_alone_takes_no_order_out_of_the_letter(now, stays):
    from app import technical_query_direct as D

    letter = "Company evaluation\nCOMPANY accepts the larger pump seal of the bid [S1].\n\nResolution / instruction\nThe CONTRACTOR shall supply Plan 53B [S1].{}\n\nSources\n[]"
    first = letter.format(" The CONTRACTOR shall test every seal at the works [S1].")
    assert D._weaker(first, letter.format(now)) is stays
    assert D._weaker(first, first.replace("COMPANY accepts the larger pump seal of the bid [S1].", "See below."))
    assert not D._weaker(first, first.replace("COMPANY accepts the larger", "COMPANY does not accept the larger"))
    assert not D._weaker("no headings at all", first)


def two(first, one, other, *again):
    """`sessions` for two second readings side by side: each gets its own answer by its brief, whichever comes first."""
    left, seen = [first, *again], []

    def run(system, task, reader, **kw):
        seen.append({"system": system, "task": task, "reader": reader, **kw})
        text = one if system == R.CLAUSES + R.BRIEF else other if system in (R.OTHER_END + R.BRIEF, R.FIELDS[-1] + R.BRIEF) else "[]" if system.removesuffix(R.BRIEF) in R.FIELDS else left.pop(0)
        if isinstance(text, Exception):
            raise text
        reader.call("read_pages", {"document_id": "spec", "first_page": 1})
        seconds = 9.0 if system.startswith(R.OTHER_END) else 1.0
        return claude_session.Answer(text=text or "", ended=claude_session.FINISHED if text is not None else claude_session.TOO_LONG, model="claude-invented", seconds=seconds)

    run.seen = seen
    return run


@pytest.fixture
def both(on, monkeypatch):
    monkeypatch.setattr(settings, "technical_query_two_second_readers_enabled", True)


VENT = {"question": "Is a vent needed?", "better": "A vent of 50 mm stays open at the seal pot", "letter": "says nothing of it"}


def test_s25_what_only_one_of_two_readings_finds_goes_back(library, both):
    for one, other in (("[]", json.dumps([point(**VENT)])), (json.dumps([point(**VENT)]), "[]")):
        run = two(full(choice()), one, other, full(choice()))
        made = draft(*library, run)
        assert {x["step"] for x in run.seen[1:3]} == {R.STEP, f"{R.STEP}-2"}
        assert len(run.seen) == 4 and "vent of 50 mm" in run.seen[3]["task"] and held(made)
        readers = [x["reader"] for x in run.seen[:3]]
        assert len({id(r) for r in readers}) == 3 and all("secret" not in r.ids for r in readers)
        assert {x["system"] for x in run.seen[1:3]} == {R.CLAUSES + R.BRIEF, R.OTHER_END + R.BRIEF} and run.seen[1]["task"] == run.seen[2]["task"]


@pytest.mark.parametrize("bad", [None, "It looks fine to me.", RuntimeError("invented")])
def test_s25_one_reading_that_fails_is_said_and_costs_the_other_nothing(library, both, bad):
    for one, other in ((bad, json.dumps([point()])), (json.dumps([point()]), bad)):
        run = two(full(choice()), one, other, full(choice()))
        made = draft(*library, run)
        assert len(run.seen) == 4 and any(R.HALF_READ in x for x in notes_of(made)) and not any("did not finish. Compare" in x for x in notes_of(made))
        assert held(draft(*library, two(full(choice()), *(("[]", bad) if other is bad else (bad, "[]")))))  # nobody knows what it had found
    made = draft(*library, two(full(choice()), bad, bad))
    assert "did not finish. Compare" in notes_of(made)[0] and held(made) and "Plan 53B" in made["result"]["answer"]


def test_s25_two_clean_readings_hold_nothing(library, both):
    made = draft(*library, two(full(choice()), "[]", "[]"))
    assert not held(made) and not any("second reading" in x for x in notes_of(made))


def test_s27_four_readings_side_by_side_and_what_only_the_last_finds_goes_back(library, both, monkeypatch):
    monkeypatch.setattr(settings, "technical_query_four_second_readers_enabled", True)
    run = two(full(choice()), "[]", json.dumps([point(**VENT)]), full(choice()))
    made = draft(*library, run)
    readers = run.seen[1:5]
    assert len(run.seen) == 6 and {x["step"] for x in readers} == {R.STEP, *(f"{R.STEP}-{n}" for n in (2, 3, 4))} and len({id(x["reader"]) for x in run.seen[:5]}) == 5
    assert {x["system"] for x in readers} == {w + R.BRIEF for w in (R.CLAUSES, *R.FIELDS)} and all("secret" not in x["reader"].ids for x in readers)
    assert "vent of 50 mm" in run.seen[5]["task"] and held(made)
    failed = draft(*library, two(full(choice()), "[]", RuntimeError("invented"), full(choice())))
    assert any(R.HALF_READ in x for x in notes_of(failed))


def test_s27_points_of_one_page_and_decision_stand_together_each_with_its_question():
    a, b, c = _read(point(decision="D1", question="How far from the fence?")), _read(point(decision="D2", better="A vent stays open")), _read(point(decision="D1", question="How far from the road?"))
    points, _cut = R.join([a, b, c])
    assert [p["decision"] for p in points] == ["D1", "D1", "D2"] and "from the road" in R.said(points[1]) and "from the fence" in R.said(points[0])


def test_s27_words_beside_the_list_are_said_to_be_missing_and_an_odd_page_costs_nothing(library, both):
    beside = json.dumps([point()]) + "\nNot in the list: the letter lets the contractor purge with air where gas may stand."
    assert R.objections(beside, lambda *a: True)[1] == 1 and R.objections("No gas test. " + json.dumps([point()]), lambda *a: True)[1] == 1
    made = draft(*library, two(full(choice()), beside, "[]", full(choice())))
    assert held(made) and any("1 more point" in x for x in notes_of(made))
    odd = draft(*library, two(full(choice()), json.dumps([point(page=[1])]), json.dumps([point(page={"a": 1})]), full(choice())))
    assert not any("did not finish" in x for x in notes_of(odd))


def test_s27_a_danger_that_leaves_the_evaluation_is_named(library, both):
    first = full(choice(), evaluation="Plan 53B is required [S1]. A gas test comes before entry into the hazardous pit [S1].")
    made = draft(*library, two(first, json.dumps([point()]), "[]", full(choice(), evaluation="Plan 53B is required [S1].")))
    assert held(made) and any("hazardous pit" in x for x in notes_of(made))


ROOF = {"id": "D2", "question": "From where is the height of the upstand measured?", "governs": "INV-99", "used": 1, "why": "clause 4", "asked": "yes", "rests_on": "final",
        "readings": [{"says": "300 mm above the highest invented membrane", "asks": "more"}, {"says": "300 mm above the finished roof", "asks": "less"}]}  # fmt: skip


def _roof(says, asks="more"):
    return [{**ROOF, "used": 3, "readings": [*ROOF["readings"], {"says": says, "asks": asks}]}]


def test_s28_an_answer_nearer_to_an_easier_one_is_used_and_held_by_name():
    hazard = _read(point(decision="D2"))[0]
    for says in ("300 mm above the finished roof and the invented membrane of the roof", "300 mm above the invented membrane or above the finished roof", "200 mm above the finished roof and the invented membrane",
                 "300 mm above the finished roof", "300 mm above the invented membrane is not needed above the finished roof"):  # fmt: skip
        assert not R.first_stays([ROOF], _roof(says), hazard)
        (line,) = R.changes([ROOF], _roof(says), {}, R.on_safety([ROOF], _roof(says), hazard)).values()
        assert R.weighs(line) and says in line


def test_s28_a_hazard_that_names_no_decision_reaches_only_the_decision_it_speaks_of():
    easier = [{**ROOF, "used": 2}]
    other, same = _read(point(decision="", question="Is a gas test needed?", letter="is silent", better="A gas test comes before entry", effect="unsafe"))[0], _read(point(decision="", question="From where is the upstand measured?", effect="unsafe"))[0]
    assert not R.on_safety([ROOF], easier, other) and R.on_safety([ROOF], easier, same)
    assert any(R.LESS in x for x in R.changes([ROOF], easier, {}).values())  # it is said, and holds
    assert R.first_stays([ROOF], None, same) and not R.first_stays([ROOF], None, other)  # no list to compare with


def _read(*points, good=True):
    return R.objections(json.dumps(list(points)), lambda *a: good)


def test_s25_the_very_same_point_stands_once_and_the_confirmed_one_stays():
    doubt, sure = _read(point(better="Plan 53B for the pump."), good=False), _read(point(better="Plan 53B for pump"))
    points, cut = R.join([doubt, sure])
    assert len(points) == 1 and points[0]["proven"] and cut == 0
    assert R.join([None, sure]) == sure and R.join([None, None]) is None


@pytest.mark.parametrize("one, other", [
    ("Provide gas detection in the pump room", "Provide smoke detection in the pump room"), ("The alarm stands at 10 percent", "The alarm stands at 20 percent"),
    ("Valve A fails open and valve B fails closed", "Valve A fails closed and valve B fails open"), ("The relief valve may be isolated", "The relief valve may not be isolated"),
    ("15 m from the air intake", "3 m from the air intake"), ("50 mm at most", "50 mm at least"), ("Train A is purged", "Train is purged"), ("0.5 bar", "5 bar"), ("> 40 MPa", "< 40 MPa")])  # fmt: skip
def test_s25_two_points_in_nearly_the_same_words_both_stay(library, both, one, other):
    for first, second in (([one, other], []), ([one], [other])):
        run = two(full(choice()), json.dumps([point(better=x) for x in first]), json.dumps([point(better=x) for x in second]), full(choice()))
        notes = "\n".join(notes_of(draft(*library, run)))
        assert all(x in run.seen[3]["task"] and x in notes for x in (one, other))


def test_s25_a_point_that_holds_never_gives_way_to_one_that_does_not():
    doubt, less = _read(point(better="Plan 11 for this pump", effect="wrong", asks="more"), good=False), _read(point(better="Plan 11 for this pump", effect="wrong", asks="less"))
    points, _cut = R.join([doubt, less])
    assert len(points) == 2 and not R.advice_only(points[0])


def test_s25_all_points_of_both_stay_and_a_hazard_comes_first():
    one = _read(*(point(better=f"alpha {n}", effect="incomplete") for n in range(6)))
    other = _read(*(point(better=f"bravo {n}") for n in range(6)))
    points, cut = R.join([one, other])
    assert len(points) == 12 and cut == 0 and [p["effect"] for p in points[:6]] == ["unsafe"] * 6


def test_s26_a_point_that_only_asks_less_stays_with_the_engineer(library, on):
    # sent back it brought no better letter in the test of 27 Dec 2026, and a hazard could leave the letter with the requirement that fell
    run = sessions(full(choice()), json.dumps([point(effect="asks too much", asks="less", about="asked", decision="D1", better="Plan 11 for small pumps")]))
    made = draft(*library, run)
    assert len(run.seen) == 2 and any("Plan 11 for small pumps" in x and "not changed for this" in x for x in notes_of(made))


def test_s25_a_reading_that_failed_holds_beside_the_chooser_too(library, both, monkeypatch):
    monkeypatch.setattr(D, "_chosen", lambda *a, **kw: ({"hold": [], "beside": [], "left": [], "decided": frozenset(), "sources": {}, "back": [], "kept": [], "changed": []}, 1.0))
    made = draft(*library, two(full(choice()), None, "[]"))
    assert held(made) and any(R.HALF_READ in x for x in notes_of(made))
