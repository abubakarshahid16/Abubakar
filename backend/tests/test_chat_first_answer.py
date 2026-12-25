"""Faster chat answers (`chat_first_answer`; owner, 24 and 25 Dec 2026). Invented documents and questions; the app is played.

Acceptance points, written before the module:
  F1 the question is searched and its best clause opened by code before the app's first request, inside what the person may read;
  F2 the written answer is on the screen before its second check, only when code found every quote, under words that say it is being checked;
  F3 what the check changed is said beside the finished answer, old words and new; an unchanged answer says nothing;
  F4 an answer the check leaves nothing of is taken off the screen again; a Stop keeps what was shown and says the check did not finish;
  F5 the way-back switch: off, nothing is searched ahead and nothing is shown before the end.
"""

from __future__ import annotations

import pytest

from app import chat_agentic, chat_first_answer, chat_stream
from app.config import settings
from tests.test_agentic_rag_chat import ALL, App, finish, library  # noqa: F401 - the invented library is an autouse fixture

QUESTION = "hazardous service: which plan?"
RIGHT = 'Flush Plan 53B is needed [S1 "The flush plan shall be Plan 53B for hazardous service"].'
POINTS = [{"point": "flush plan", "sources": [1], "answered": True}]


@pytest.fixture(autouse=True)
def on(library, monkeypatch):  # noqa: F811 - the fixture imported above
    monkeypatch.setattr(settings, "chat_first_answer_enabled", True)
    monkeypatch.setattr(settings, "chat_evidence_labels_enabled", True)  # as in production


@pytest.fixture
def turn():
    t = chat_stream.open_turn(owner="u", conversation_id="c")
    token = chat_stream.bind(t)
    yield t
    chat_stream.unbind(token)


def events(t):
    out = []
    while not t.events.empty():
        out.append(t.events.get())
    return out


def changes(*pairs):
    return ("finish", {"points": POINTS, "changes": [{"old": a, "new": b} for a, b in pairs]})


def ask(app, **kw):
    return chat_agentic.answer(QUESTION, provider=app, allowed_document_ids=ALL, **kw)


def test_f1_the_first_request_already_carries_the_passage_and_its_whole_clause():
    app = App([[finish(RIGHT, POINTS)], [changes()]])
    result = ask(app)
    first = app.seen[0]["transcript"]
    assert "CODE HAS ALREADY SEARCHED" in first and "Plan 53B" in first
    assert len(app.seen) == 2 and result["answer"].startswith("Flush Plan 53B is needed")
    assert "secret" not in app.seen[0]["carried"] and "grade 46" not in first  # a paper outside the person's grants is never searched


def test_f1_a_clause_is_opened_by_the_number_of_its_passage(monkeypatch):
    asked = []
    real = chat_agentic.ChatInvestigation.run_tool
    monkeypatch.setattr(
        chat_agentic.ChatInvestigation, "run_tool", lambda self, name, inp: asked.append((name, inp)) or real(self, name, inp)
    )
    monkeypatch.setattr("app.search.search", lambda q, **kw: {"hits": [
        {"document_id": "ctr", "page_start": 1, "page_end": 1, "section": "7.2 Flush plan", "text": "The flush plan shall be Plan 53B for hazardous service.", "rerank_score": 1.0},
        {"document_id": "ctr", "page_start": 1, "page_end": 1, "section": "7.2 Flush plan", "text": "The barrier fluid shall be as INV-STD-200 requires.", "rerank_score": 0.9},
    ] if "ctr" in kw["allowed_document_ids"] else []})  # fmt: skip
    ask(App([[finish(RIGHT, POINTS)], [changes()]]))
    assert [(n, i.get("clause")) for n, i in asked if n == "read_clause"] == [("read_clause", "7.2")]  # once, not once for each passage


def test_f1_a_fault_in_the_search_ahead_leaves_the_app_to_search_by_itself(monkeypatch):
    monkeypatch.setattr(chat_agentic.ChatInvestigation, "run_tool", lambda *_a: (_ for _ in ()).throw(RuntimeError("no index")))
    app = App([[finish("The documents do not say it.")], [changes()]])
    ask(app)
    assert "CODE HAS ALREADY SEARCHED" not in app.seen[0]["transcript"]


def test_f2_the_answer_is_shown_before_its_second_check(turn):
    shown_when_asked = []

    class Watching(App):
        def reason(self, packet, cancel=None):
            shown_when_asked.append(list(turn.shown))
            return super().reason(packet, cancel)

    result = ask(Watching([[finish(RIGHT, POINTS)], [changes()]]))
    assert shown_when_asked[0] == [] and "Plan 53B" in shown_when_asked[1][0]
    got = events(turn)
    where = next(i for i, (e, _d) in enumerate(got) if e == "delta")
    assert got[where - 1] == ("step", {"label": "First answer, being checked", "count": None, "done": False})
    assert got[where][1]["replace"] is True and "still being checked" in got[where][1]["text"]
    assert not any("the check" in n for n in result["notices"])  # nothing changed: nothing said


def test_f2_an_answer_with_a_quote_that_is_not_there_is_not_shown_early(turn):
    wrong = RIGHT + ' Seals are welded [S1 "the seals shall be welded to the casing"].'
    ask(App([[finish(wrong, POINTS)], [changes((' Seals are welded [S1 "the seals shall be welded to the casing"].', ""))]]))
    assert not [e for e, _d in events(turn) if e == "delta"]


def test_f3_a_changed_answer_says_what_it_said_before_and_what_it_says_now(turn):
    result = ask(
        App([[finish(RIGHT, POINTS)], [changes(("Flush Plan 53B is needed", "Flush Plan 53B is needed for hazardous service only"))]])
    )
    said = [n for n in result["notices"] if n.startswith("Corrected after the check.")]
    assert said == [
        'Corrected after the check. First shown: "Flush Plan 53B is needed." Now: "Flush Plan 53B is needed for hazardous service only."'
    ]


def test_f3_the_words_of_a_change():
    said = chat_first_answer.corrections
    one = "**Ten days.** [S1]\n- From receipt.\n- Friday counts."
    assert said(one, one.replace("[S1]", "[S2]")) == []
    assert said(one, one.replace("- Friday counts.", "")) == ['Taken out after the check: "Friday counts."']
    assert said(one, one + "\n- Holidays do not.") == ['Added after the check: "Holidays do not."']
    long = "\n".join(f"Line {n} says one thing." for n in range(6))
    assert said(long, "Something else altogether.") == [chat_first_answer.REWRITTEN]
    many = said("\n".join(f"Row {n} is {n}." for n in range(20)), "\n".join(f"Row {n} is {n if n % 4 else 'x'}." for n in range(20)))
    assert len(many) == 5
    assert said("Short.", "Short.\n" + "word " * 100)[0].endswith(' ..."')  # a cut is marked


@pytest.mark.parametrize(("was", "now"), [
    ("- -29 °C is the lowest", "- 29 °C is the lowest"), ("| -20 | bar |", "| 20 | bar |"), ("> 5 mm", "5 mm"), ("Take 1.000 mm", "Take 1,000 mm"),
    ("A slope of 1:5", "A slope of 1.5"), ("Test at 5 MPa", "Test at 5 mPa"), ("| P1 | 5 |  |", "| P1 |  | 5 |"), ("7.5 bar", "75 bar"), ("10-15 days", "10 15 days"),
])  # fmt: skip
def test_f3_a_small_change_of_a_figure_is_a_change(was, now):
    (told,) = chat_first_answer.corrections(was, now)
    first, last = told.removeprefix('Corrected after the check. First shown: "').removesuffix('"').split('" Now: "')
    assert first != last


def test_f3_a_change_at_the_end_of_a_long_sentence_is_told_with_the_changed_words():
    start = "The contractor sends the paper to the engineer named in the letter " * 5
    (told,) = chat_first_answer.corrections(f"{start}and the reply comes within 10 days.", f"{start}and the reply comes within 30 days.")
    assert "within 10 days" in told and "within 30 days" in told and told.count("... ") == 2


def _all_told(was, now):
    """Every figure that came or went stands in a notice, or the rest is counted."""
    return " ".join(chat_first_answer.corrections(was, now))


def test_f3_neighbouring_changes_are_told_one_by_one():
    same = "\n".join(f"- Point {n} stays as it is." for n in range(6))
    was = [
        "The coat is 3 mm thick on every joint of the frame and the pipe",
        "The test takes 4 hours",
        "The delay costs 10 percent at most",
        "Spare parts for 2 years",
    ]
    now = [
        "The coat is 4 mm thick on every joint of the frame and the pipe",
        "The test takes 6 hours",
        "The delay costs 5 percent at most",
        "Spare parts for 3 years",
    ]
    told = _all_told(same + "\n- " + ".\n- ".join(was), same + "\n- " + ".\n- ".join(now))
    for figure in ("3 mm", "4 mm", "4 hours", "6 hours", "10 percent", "5 percent", "2 years", "3 years"):
        assert figure in told


def test_f3_every_changed_row_is_told_or_counted():
    rows = "\n".join(f"| P{n} | {n} bar |" for n in range(1, 21))
    more = rows
    for n in range(4, 12):
        more = more.replace(f"| P{n} | {n} bar |", f"| P{n} | {n}0 bar |")
    told = chat_first_answer.corrections(rows, more)
    assert len(told) == 6 and told[-1].startswith("3 more statement(s)")


def test_f3_two_changes_in_one_long_sentence_are_both_told():
    long = (
        "The contractor pays {} days after the letter "
        + "and the parties go on with the work as the schedule says " * 5
        + "with a cap of {} percent of the price."
    )
    told = _all_told(long.format(10, 5), long.format(30, 50))
    assert all(w in told for w in ("10 days", "30 days", "5 percent", "50 percent"))


def test_f3_a_changed_word_never_pushes_a_changed_figure_out():
    was = [f"Part {'abcdefgh'[n]} is grey today" for n in range(7)] + ["The cap is 10 percent"] + [f"Kept line {n}" for n in range(9)]
    now = [w.replace("grey", "blue").replace("10 percent", "5 percent") for w in was]
    assert "5 percent" in _all_told("\n".join(was), "\n".join(now))


def test_f3_form_alone_is_no_correction():
    assert chat_first_answer.corrections('**AB_12** says "ten days"', "AB_12 says \u201cten days\u201d.") == []
    assert chat_first_answer.corrections("Take 10**3 Pa", "Take 103 Pa") != []


def test_f3_an_item_taken_out_of_a_numbered_list_is_told_alone():
    assert chat_first_answer.corrections("1. Alpha one.\n2. Beta two.\n3. Gamma three.", "1. Beta two.\n2. Gamma three.") == [
        'Taken out after the check: "Alpha one."'
    ]


def test_f3_a_changed_chart_is_named_and_not_written_out():
    chart = 'Shown below.\n```chart\n{"a": 1}\n```'
    assert chat_first_answer.corrections(chart, chart.replace("1", "2")) == [chat_first_answer.BLOCK_CHANGED]


GONE = 'It is welded [S1 "the seals shall be welded to the casing"].'


def test_f4_an_answer_the_check_leaves_nothing_of_is_taken_off_the_screen(turn, monkeypatch):
    monkeypatch.setattr(settings, "chat_evidence_labels_enabled", False)  # a point that is not there is removed: nothing is left
    assert ask(App([[finish(RIGHT, POINTS)], [("finish", {"answer": GONE, "points": POINTS})]], corrected=GONE)) is None
    deltas = [d for e, d in events(turn) if e == "delta"]
    assert len(deltas) == 2 and deltas[-1] == {"text": "", "replace": True} and turn.shown == []


@pytest.mark.parametrize("more", [
    " The barrier pressure shall be 12 bar under Clause 9.9.",
    "\n\n[Evidence: unverified, needs confirmation]\nThe seals probably leak.",
])  # fmt: skip
def test_f2_an_answer_with_a_part_that_is_not_confirmed_waits_for_its_check(turn, more):
    ask(App([[finish("[Evidence: verified contract fact]\n" + RIGHT + more, POINTS)], [changes()]]))
    assert not [e for e, _d in events(turn) if e == "delta"]


def test_f2_the_first_answer_carries_its_labels(turn):
    text = "[Evidence: verified contract fact]\n" + RIGHT + "\n\n[Evidence: general engineering knowledge]\nSuch plans use two seals."
    ask(App([[finish(text, POINTS)], [changes()]]))
    (shown,) = [d["text"] for e, d in events(turn) if e == "delta"]
    assert shown.index("Plan 53B is needed") < shown.index("From the contract, words found on the page") < shown.index("two seals")
    assert shown.rstrip().endswith("*General engineering knowledge, not from your papers*")


def test_f3_a_part_the_check_leaves_unconfirmed_is_said(turn):
    text = "[Evidence: verified contract fact]\n" + RIGHT
    result = ask(App([[finish(text, POINTS)], [finish(text.replace("verified contract fact", "unverified, needs confirmation"), POINTS)]]))
    assert 'After the check, 1 part is marked "Not confirmed: check before using".' in result["notices"]


def test_f1_asking_for_what_code_fetched_ahead_is_no_idle_round():
    same = ("search_library", {"query": "hazardous service"})
    result = ask(App([[same], [("read_clause", {"document_id": "ctr", "clause": "7.2"})], [finish(RIGHT, POINTS)], [changes()]]))
    assert result is not None and "Plan 53B" in result["answer"]


def test_f4_a_stopped_answer_names_every_paper_it_was_given_and_its_sources_open(turn, monkeypatch):
    from app import chat, chat_presentation

    monkeypatch.setattr(chat_agentic, "_given", lambda run: {"context_document_ids": ["std"]})

    class Stopped(App):
        def reason(self, packet, cancel=None):
            if self.seen:
                turn.cancel.set()
            return super().reason(packet, cancel)

    result = ask(Stopped([[finish(RIGHT, POINTS)], [changes()]]))
    assert "no page read" not in " ".join(chat_agentic.pages_read_notice(result, frozenset({"ctr"})))
    assert result["context_document_ids"] == ["std"] and result["verification"]["verified"] == 1 and result["cited"] == [1]
    shown = chat_presentation.present(result)
    assert [s["n"] for s in shown["sources"]][:1] == [1]
    assert {"ctr", "std"} <= set(chat.referenced_document_ids({**result, **shown}))


def test_f1_a_whole_contract_sweep_is_not_searched_ahead():
    from app import chat_contracts

    assert chat_contracts._SweepRun.SEARCH_AHEAD is False


def test_f3_an_answer_turned_around_is_said(turn):
    other = 'The plan is needed only there [S1 "for hazardous service"].'
    result = ask(App([[finish(RIGHT, POINTS)], [("finish", {"answer": other, "points": POINTS})]]))
    said = next(n for n in result["notices"] if n.startswith("Corrected after the check."))
    assert "Flush Plan 53B is needed" in said and "The plan is needed only there" in said


def test_f4_a_stop_during_the_check_keeps_what_was_shown(turn):
    class Stopped(App):
        def reason(self, packet, cancel=None):
            if self.seen:
                turn.cancel.set()
            return super().reason(packet, cancel)

    result = ask(Stopped([[finish(RIGHT, POINTS)], [changes()]]))
    assert result["cancelled"] and "Plan 53B" in result["answer"] and result["notices"] == [chat_first_answer.STOPPED_NOTE]


def test_f4_a_check_that_did_not_finish_is_said(turn):
    result = ask(App([[finish(RIGHT, POINTS)], []]))  # the app answers the challenge with nothing
    assert chat_first_answer.UNFINISHED_NOTE in result["notices"]


def test_f5_off_nothing_is_searched_ahead_and_nothing_is_shown_early(turn, monkeypatch):
    monkeypatch.setattr(settings, "chat_first_answer_enabled", False)
    app = App([[("search_library", {"query": "hazardous service"})], [finish(RIGHT, POINTS)], [changes()]])
    ask(app)
    assert "CODE HAS ALREADY SEARCHED" not in app.seen[0]["transcript"]
    assert not [e for e, _d in events(turn) if e == "delta"]
