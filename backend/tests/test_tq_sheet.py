"""The sheet of a TQ / CFC reply (`technical_query_sheet`, 27 Dec 2026): collected and checked before anything is decided. Invented papers; no model.

  T1 three sessions make the sheet, the writer gets it with its gaps, and the second reader too;
  T2 a sheet that cannot be made costs no reply: the writer reads for itself;
  T3 code marks words it does not find and names a question without a rule;
  T4 an item, a change or a question the list of decisions leaves out goes back once, and holds when it stays out;
  T5 a paper the person may not read proves nothing; the switch off changes nothing."""

# ruff: noqa: F811 - `library` is the shared fixture
from __future__ import annotations

import json
import threading

import pytest

from app import claude_session, technical_query_auto
from app import technical_query_sheet as T
from app.config import settings
from tests.test_tq_direct import draft
from tests.test_tq_g_feature_off import storage  # noqa: F401
from tests.test_tq_second_reader import QUOTE, choice, full, notes_of
from tests.test_wp009_tq_agent import library  # noqa: F401

ASKED = [{"id": "Q1", "asks": "Which flush plan is needed?", "about": "the pumps", "terms": ["flush plan"], "cited": []}]
RULE = {"id": "R1", "question": "Q1", "paper": "INV-SPEC-100", "document_id": "spec", "page": 1, "clause": "7.2", "quote": QUOTE, "requires": "Plan 53B", "covers": "hazardous service",
        "covers_page": 1, "covers_quote": QUOTE, "stands": "contract", "exemption": "", "items": [{"id": "R1a", "needs": "Plan 53B for hazardous service", "page": 1, "quote": QUOTE}]}  # fmt: skip
CHANGE = {"id": "C1", "question": "Q1", "kind": "bid answer", "paper": "INV-SPEC-100", "document_id": "spec", "page": 1, "quote": QUOTE, "says": "Plan 53B stays", "effect": "confirms"}
ALL = {"for": "Q1", "items": {"R1a": "named"}, "changes": {"C1": "used"}}


def by_step(**answers):
    """Sessions answered by their step (two run side by side); a list is answered in turn."""
    seen, lock = [], threading.Lock()

    def run(system, task, reader, *, step, **kw):
        with lock:
            seen.append({"system": system, "task": task, "step": step})
            text = answers[step.replace("-", "_")]
            text = text.pop(0) if isinstance(text, list) and text and isinstance(text[0], str) else text
        reader.call("read_pages", {"document_id": "spec", "first_page": 1})
        text = text if isinstance(text, str) or text is None else json.dumps(text)
        return claude_session.Answer(text=text or "", ended=claude_session.FINISHED if text is not None else claude_session.TOO_LONG, model="claude-invented", seconds=10.0)

    run.seen = seen
    return run


def play(library, letters, rules=(RULE,), changes=(CHANGE,), asked=ASKED, points="[]"):
    run = by_step(tq_sheet_asked=asked, tq_sheet_rules=rules and list(rules), tq_sheet_changes=changes and list(changes), tq_direct=list(letters), tq_second_reader=points)
    return run, draft(*library, run)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "technical_query_second_reader_enabled", True)
    monkeypatch.setattr(settings, "technical_query_sheet_enabled", True)


def held(made):
    return technical_query_auto.SETTLE_REASON in technical_query_auto.approval_reasons({"answer": made["result"]["answer"], "model": "m"})


def test_t1_the_writer_decides_from_a_checked_sheet(library, on):
    run, made = play(library, [full(choice(**ALL))])
    assert run.seen[0]["step"] == T.ASK_STEP and sorted(s["step"] for s in run.seen[1:3]) == [T.CHANGES_STEP, T.RULES_STEP]
    writer, second = run.seen[3:]
    for given in (writer, second):
        assert "R1 for Q1: INV-SPEC-100, clause 7.2" in given["task"] and "item R1a: Plan 53B" in given["task"] and "C1 for Q1: bid answer" in given["task"]
    assert "THE SHEET." in writer["task"] and "GAPS\n- none" in writer["task"] and "{sheet}" not in writer["task"]
    assert not held(made) and "Plan 53B is required" in made["result"]["answer"]
    assert any("40 s" in line for line in made["unresolved"])  # the two halves count once, side by side


@pytest.mark.parametrize("part", [{"asked": None}, {"asked": []}, {"asked": "I cannot say"}, {"rules": None}, {"rules": ("odd",)}])
def test_t2_no_sheet_costs_no_reply(library, on, part):
    run, made = play(library, [full(choice())], **part)
    writer = next(s for s in run.seen if s["step"] == "tq-direct")
    assert "THE SHEET." not in writer["task"] and "Plan 53B is required" in made["result"]["answer"] and not held(made)


def test_t2_a_missing_half_is_a_gap(library, on):
    run, _made = play(library, [full(choice(**ALL))], changes=None)
    assert "Q1: nobody has said whether a later paper" in next(s for s in run.seen if s["step"] == "tq-direct")["task"]


def test_t2_a_fault_in_the_sheet_costs_no_reply(library, on, monkeypatch):
    monkeypatch.setattr(T, "checked", lambda *a: 1 / 0)
    assert "Plan 53B is required" in play(library, [full(choice())])[1]["result"]["answer"]


def there(document_id, page, quote, picture):
    return document_id == "spec" and page == 1 and quote == QUOTE


def test_t3_what_code_does_not_find_is_marked_and_named():
    sheet = T.checked(ASKED, [{**RULE, "quote": "Words that stand nowhere at all.", "covers_quote": ""}], [CHANGE], there)
    assert len(sheet["gaps"]) == 2 and T.shown(sheet).count(T.UNFOUND) == 2
    none = T.checked(ASKED, [{"id": "R1", "question": "Q1", "requires": "not found", "covers": "searched the list"}], [{"id": "C1", "question": "Q1", "effect": "none", "says": "searched"}], there)
    assert none["gaps"] == ["Q1: no governing rule was found."] and "Searched: searched the list" in T.shown(none)


@pytest.mark.parametrize("odd", [{"items": "none"}, {"items": [3, {"id": "x"}]}, {"page": "one"}, {"page": 10**400}, {"document_id": ["spec"]}, {"quote": None}, {"question": 7}, {"covers": {"a": 1}}])
def test_t3_odd_entries_break_nothing(library, on, odd):
    run, made = play(library, [full(choice(**ALL))] * 2, rules=({**RULE, **odd},), changes=({**CHANGE, **odd},))
    assert "Plan 53B is required" in made["result"]["answer"] and any("THE SHEET." in s["task"] for s in run.seen)


@pytest.mark.parametrize("left, words", [
    ({"items": {}}, "Plan 53B for hazardous service"), ({"items": {"R1a": ""}}, "Plan 53B for hazardous service"), ({"changes": None}, "Plan 53B stays"), ({"for": "Q2"}, "Which flush plan is needed?"),
])  # fmt: skip
def test_t4_what_the_list_leaves_out_goes_back_once_and_holds_when_it_stays_out(library, on, left, words):
    run, made = play(library, [full(choice(**{**ALL, **left})), full(choice(**ALL))])
    again = [s for s in run.seen if s["step"] == "tq-direct"]
    assert len(again) == 2 and words in again[1]["task"].split("THE POINTS:")[1] and not any(words in x for x in notes_of(made))
    made = play(library, [full(choice(**{**ALL, **left}))] * 2)[1]
    assert any(words in x for x in notes_of(made)) and held(made)


def test_t4_a_decision_for_no_question_is_said_and_a_hazard_is_not():
    sheet = T.checked(ASKED, [RULE], [CHANGE], there)
    extra = choice(id="D2", question="Which paint?")
    assert T.unaccounted(sheet, [choice(**ALL), {**extra, "for": ""}]) == [f"{T.NOT_ON_SHEET}Which paint?."]
    assert T.unaccounted(sheet, [choice(**ALL), {**extra, "for": "hazard"}, {**extra, "asked": "hazard"}]) == [] and T.unaccounted(sheet, None) == []


def test_t4_of_two_readings_only_the_one_used_needs_a_word():
    other = {**RULE, "id": "R2", "items": [{"id": "R2a", "needs": "Plan 11", "quote": QUOTE}]}
    sheet = T.checked(ASKED, [{**RULE, "items": [*RULE["items"], {"id": "R1b", "needs": "an alarm"}]}, other], [CHANGE], there)
    assert T.unaccounted(sheet, [choice(**ALL)]) == [f"{T.NO_WORD}an alarm (INV-SPEC-100, page 1)."]


def test_t5_a_paper_the_person_may_not_read_proves_nothing(library, on):
    run, _made = play(library, [full(choice(**ALL))], rules=({**RULE, "document_id": "secret"},))
    assert "R1: its words were not found" in next(s for s in run.seen if s["step"] == "tq-direct")["task"]


def test_t5_a_picture_counts_only_when_a_session_saw_it(library, on):
    run, _made = play(library, [full(choice(**ALL))], rules=({**RULE, "quote": "the drawing shows a barrier tank", "picture": True},))
    assert "R1: its words were not found" in next(s for s in run.seen if s["step"] == "tq-direct")["task"]


def test_t5_the_switch_off_is_the_way_before(library, on, monkeypatch):
    monkeypatch.setattr(settings, "technical_query_sheet_enabled", False)
    run, _made = play(library, [full(choice())])
    assert [s["step"] for s in run.seen] == ["tq-direct", "tq-second-reader"]
