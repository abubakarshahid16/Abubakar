"""Two lines on each open letter (25 Dec 2026): read once by the AI after a press, proven in the letter's own words. Everything is invented."""

from __future__ import annotations

import json
import threading
import time

import pytest
from fastapi import HTTPException

from app import access, claude_host, claude_spend, db, letter_asks, letters
from app.aim_review import host_queue
from app.api import letters as api
from app.config import settings
from tests.test_letter_reader import MINE, _in
from tests.test_letters import _paper
from tests.test_tq_g_feature_off import storage  # noqa: F401 - the database fixture

ALL = access.unrestricted_scope
MONEY = (
    "We request payment of the extra cost of 120,000 dollars for the changed pump. We need an answer within 14 days, else a later cost of 3 million "
    "dollars and a de-\nlay of 2 weeks follow. The late order was not caused by the Company."
)
GOOD = {
    "asks": "Pay the extra cost of the changed pump.",
    "asks_words": "We request payment of the extra cost of 120,000 dollars",
    "asks_page": 1,
    "stake": "The extra cost of the changed pump.",
    "stake_words": "the extra cost of 120,000 dollars for the changed pump",
    "stake_page": 1,
}


@pytest.fixture(autouse=True)
def lane(storage, tmp_path, monkeypatch):  # noqa: F811 - the database first
    root = tmp_path / "mcp_lane"
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "library_pictures_enabled", True)
    monkeypatch.setattr(settings, "technical_queries_enabled", True)
    monkeypatch.setattr(claude_host, "queue_dir", lambda data_dir=None: root)
    monkeypatch.setattr(letter_asks, "_running", None)
    monkeypatch.setattr(letter_asks, "_failed", None)
    monkeypatch.setattr(letter_asks, "_hard", set())
    host_queue.touch_alive(root)
    yield root
    if letter_asks._running:
        letter_asks._running.join(20)


@pytest.fixture
def app_answers(lane):
    """The connected app, played by a thread: each request is kept and answered with the next answer (the last one again after that)."""
    stop, seen, answers = threading.Event(), [], [GOOD]

    def loop():
        while not stop.is_set():
            req = host_queue.next_request(lane)
            if req is None:
                time.sleep(0.01)
                continue
            seen.append(json.dumps(req))
            host_queue.submit_answer(lane, req["id"], json.dumps(answers[min(len(seen), len(answers)) - 1]), "invented-model")

    worker = threading.Thread(target=loop, daemon=True)
    worker.start()
    yield seen, answers
    stop.set()
    worker.join(5)


def _letter(n: str, subject: str, body: str) -> None:
    _paper(f"d{n}", f"{MINE}{n}.pdf", _in(n, subject, body))
    letters.read_files()


def _press() -> dict[str, dict]:
    api.read_asks(ALL())
    letter_asks._running.join(20)
    return _rows()


def _rows(scope=None) -> dict[str, dict]:
    return {r["letter"]: r for r in api._list(scope or ALL())["rows"]}


def test_nothing_is_read_before_the_press_then_money_first_and_each_letter_once(app_answers):
    seen, _ = app_answers
    _letter("00015", "REQUEST FOR PUMP DATA SHEETS", "Please send the pump data sheets.")
    _letter("00016", "CLAIM FOR EXTRA COST", MONEY)
    got = api._list(ALL())
    assert (got["asks_left"], got["asks_busy"], seen) == (2, False, [])
    rows = _press()
    assert MINE + "00016" in seen[0] and rows[MINE + "16"]["asks"]["asks"] ["text"] == GOOD["asks"]
    asked = len(seen)
    # the pump letter was given the money answer: those words are not in it, so neither line is shown, after one more try
    assert asked == 3 and rows[MINE + "15"]["asks"] == {"asks": None, "stake": None, "stake_none": False, "read": 1, "of": 1}
    api.read_asks(ALL())
    assert len(seen) == asked and api._list(ALL())["asks_left"] == 0
    with db.connect() as conn:
        assert {r[0] for r in conn.execute("SELECT document_id FROM picture_reading_consent WHERE why=?", (letter_asks.WHY,))} == {"d00015", "d00016"}


def test_the_reading_changes_nothing_else_of_the_letter(app_answers):
    _letter("00016", "CLAIM FOR EXTRA COST", MONEY)
    before = letters.overview(ALL(), letters.date(2031, 12, 20))
    _press()
    assert letters.overview(ALL(), letters.date(2031, 12, 20)) == before


@pytest.mark.parametrize(
    ("change", "asks", "stake", "none"),
    [
        ({}, True, True, False),
        ({"asks_page": 7}, True, True, False),  # a miscounted page: the words decide
        ({"stake": "", "stake_words": ""}, True, False, True),
        ({"asks_words": "We request payment of a bonus for the pump"}, False, True, False),  # words not in the letter
        ({"asks_words": "We request"}, False, True, False),  # too little to prove anything
        ({"stake_words": "20,000 dollars for the changed pump"}, True, False, False),  # a piece of a longer figure
        ({"asks": ""}, False, True, False),
    ],
)
def test_a_line_is_kept_only_when_its_words_stand_in_the_letter(change, asks, stake, none):
    got = letter_asks.checked({**GOOD, **change}, [_in("00016", "CLAIM", MONEY)])
    assert (bool(got["asks"]), bool(got["stake"]), got["stake_none"]) == (asks, stake, none)
    assert letter_asks.checked({"asks": "x"}, ["x"]) is None and letter_asks.checked([], ["x"]) is None


@pytest.mark.parametrize(
    "said",
    ["Pay 120,000 dollars.", "Pay a hundred thousand dollars.", "Fourteen days of delay.", "Twenty-five vendors.", "Half the price.", "A large percentage.", "Pay \u0661\u0662.", "Millions of cost.", "Reply by the fifteenth.", "Approve one month more.",
     "Approve one extra month.", "A couple of weeks.", "A tenth of the price.", "Reply by Monday.", "Reply before the end of December.", "Reply before May.", "A lakh of cost.",
     "Approve a one-month extension of time.", "A one-week delay.", "A one\u2011year warranty.", "Extend by another month.", "Reply in Sept.", "Reply by mid-May."],
)
def test_a_figure_is_never_the_ais_own_only_the_letters_words_show_it(said):
    line = letter_asks.checked({**GOOD, "stake": said}, [_in("00016", "CLAIM", MONEY)])["stake"]
    assert line["text"] is None and "the extra cost of 120,000 dollars for the changed pump" in line["words"]


@pytest.mark.parametrize(
    ("page", "copied", "shown"),
    [
        ("We now claim 1 250 000 dollars in total for it.", "250 000 dollars in total", "We now claim 1 250 000 dollars in total for it."),
        ("Our cost is one hundred and twenty thousand dollars.", "twenty thousand dollars", "Our cost is one hundred and twenty thousand dollars."),
        ("The later cost is 3. 5 million dollars.", "5 million dollars", "The later cost is 3. 5 million dollars."),
        ("This cost of 500 dollars is not claimed by us.", "cost of 500 dollars", "This cost of 500 dollars is not claimed by us."),
        ("We do not in any way claim here an extra cost.", "claim here an extra cost", "We do not in any way claim here an extra cost."),
        ("A credit of -500 dollars is given and a de-\nlay too.", "is given and a delay", "A credit of -500 dollars is given and a de- lay too."),
        # as printed: nothing is folded or joined in what is shown
        ("The cost is USD 1\u00bd million for it.", "cost is USD 1\u00bd million", "The cost is USD 1\u00bd million for it."),
        ("We claim USD 500,000\u00b2 for the pump.", "USD 500,000\u00b2 for the pump", "We claim USD 500,000\u00b2 for the pump."),
        ("A delay of 10-\n20 days, due 2031-12-\n15 at site.", "delay of 10-20 days, due 2031-12-15", "A delay of 10- 20 days, due 2031-12- 15 at site."),
        ("It costs - 500 dollars for us now.", "500 dollars for us", "It costs - 500 dollars for us now."),
        ("First part. " + "word " * 60 + "the cost is ours " + "more " * 60, "the cost is ours", None),
    ],
)
def test_the_letters_words_are_shown_as_printed_with_the_words_around_them(page, copied, shown):
    got = letter_asks._in_the_letter(copied, page)
    if shown is None:
        assert got.startswith("\u2026 word") and got.endswith("more \u2026") and len(got.split()) == 4 + 80 + 2
    else:
        assert got == shown


def test_more_pages_read_since_or_another_file_and_the_letter_is_to_be_read_again(app_answers):
    _letter("00016", "CLAIM FOR EXTRA COST", MONEY)
    assert _press()[MINE + "16"]["asks"]
    with db.connect() as conn:
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('d00016',2,'More.',5,0)")
    assert _rows()[MINE + "16"]["asks"] is None and api._list(ALL())["asks_left"] == 1


def test_when_the_ai_is_away_nothing_is_kept_and_the_page_says_so(lane, monkeypatch):
    _letter("00016", "CLAIM FOR EXTRA COST", MONEY)
    _letter("00017", "CLAIM FOR MORE COST", MONEY)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (False, "away"))
    got = api.read_asks(ALL())
    assert got["asks_failed"] == letter_asks.AWAY and got["asks_left"] == 2 and not got["asks_busy"]
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (True, None))

    def silent(self, packet, cancel=None):
        raise claude_host.HostTimeout("no answer")

    monkeypatch.setattr(claude_host.HostProvider, "reason", silent)
    _press()
    got = api._list(ALL())
    assert got["asks_failed"] == letter_asks.STOPPED and got["asks_left"] == 2


def test_a_refused_or_deleted_file_stops_nobody_is_said_and_is_asked_again_at_the_next_press(monkeypatch):
    for n in ("00016", "00017", "00018"):
        _letter(n, f"CLAIM FOR COST {n}", MONEY)
    shut = {"d00016"}

    def gate(document_id, pages):
        if document_id in shut:
            raise claude_spend.DocumentNotApproved("not_approved", "blocked")
        return letter_asks.checked(GOOD, pages), "invented"

    monkeypatch.setattr(letter_asks, "_ask", gate)
    real = letter_asks._read

    def deleted_meanwhile(letter, document_id, actor):
        if document_id == "d00017":
            with db.connect() as conn:
                conn.execute("DELETE FROM documents WHERE id='d00017'")
        real(letter, document_id, actor)

    monkeypatch.setattr(letter_asks, "_read", deleted_meanwhile)
    rows = _press()
    assert rows[MINE + "16"]["asks"] is None and rows[MINE + "18"]["asks"]["asks"]
    got = api._list(ALL())
    assert got["asks_failed"].startswith("2 letters could not be read now: the file is blocked") and got["asks_left"] == 1
    shut.clear()
    assert _press()[MINE + "16"]["asks"]["asks"] and api._list(ALL())["asks_failed"] is None


def test_only_an_administrator_starts_or_sees_it(app_answers):
    _letter("00016", "CLAIM FOR EXTRA COST", MONEY)
    _press()
    other = access.AccessScope("u2", frozenset({"d00016"}))
    assert _rows(other)[MINE + "16"]["asks"] is None
    assert api._list(other)["asks_left"] == 0
    with pytest.raises(HTTPException) as refused:
        api.read_asks(other)
    assert refused.value.status_code == 403


def test_a_paper_that_may_not_be_read_here_is_never_handed_over(app_answers):
    seen, _ = app_answers
    _letter("00016", "CLAIM FOR EXTRA COST", MONEY)
    with pytest.raises(claude_spend.DocumentNotApproved):
        with db.connect() as conn:
            conn.execute("UPDATE documents SET status='failed' WHERE id='d00016'")
        letter_asks._read(MINE + "16", "d00016", None)
    assert seen == []


@pytest.mark.parametrize("said", ["Approve one valve.", "It may cost more time.", "Accept a changed pump and its extra cost.", "Confirm the first revision.", "Approve the manifold drawing."])
def test_an_ordinary_sentence_is_shown(said):
    assert letter_asks.checked({**GOOD, "asks": said}, [_in("00016", "CLAIM", MONEY)])["asks"]["text"] == said


def test_two_hard_letters_come_last_at_the_next_press(monkeypatch):
    for n in ("00016", "00017", "00018"):
        _letter(n, f"CLAIM FOR COST {n}", MONEY)

    def away(document_id, pages):
        if document_id != "d00018":
            raise claude_host.HostTimeout("no answer")
        return letter_asks.checked(GOOD, pages), "invented"

    monkeypatch.setattr(letter_asks, "_ask", away)
    assert _press()[MINE + "18"]["asks"] is None and api._list(ALL())["asks_failed"] == letter_asks.STOPPED
    assert _press()[MINE + "18"]["asks"]["asks"]


def test_one_hard_letter_never_holds_up_the_others_and_nothing_is_kept_of_it(monkeypatch):
    for n in ("00016", "00017", "00018"):
        _letter(n, f"CLAIM FOR COST {n}", MONEY)

    def hard(document_id, pages):
        if document_id == "d00016":
            raise claude_host.HostTimeout("no answer")
        return (None if document_id == "d00018" else letter_asks.checked(GOOD, pages)), "invented"

    monkeypatch.setattr(letter_asks, "_ask", hard)
    rows = _press()
    assert [bool(rows[MINE + n]["asks"]) for n in ("16", "17", "18")] == [False, True, False]
    got = api._list(ALL())
    assert got["asks_failed"] == "2 letters could not be read now: the AI gave no usable answer. Nothing was kept of them." and got["asks_left"] == 2


@pytest.mark.parametrize(
    ("stored", "shown"),
    [
        ("\u2026 Ann Example - ann@contractor.test CONTRACTOR also asks for access. \u2026", "\u2026 CONTRACTOR also asks for access. \u2026"),
        ("\u2026 do not write to ann@contractor.test about the claim.", "\u2026 do not write to ann@contractor.test about the claim."),
        ("\u2026 of the pump. We do not claim 500 dollars.", "\u2026 of the pump. We do not claim 500 dollars."),
        ("\u2026 Extra: 40 valves @ USD 500 each as extra cost.", "\u2026 Extra: 40 valves @ USD 500 each as extra cost."),
        ("\u2026 Do not email ann@contractor.test CONTRACTOR shall proceed.", "\u2026 Do not email ann@contractor.test CONTRACTOR shall proceed."),
        ("\u2026 is Not Ann ann@contractor.test CONTRACTOR shall proceed.", "\u2026 is Not Ann ann@contractor.test CONTRACTOR shall proceed."),
        ("Send it to ann@contractor.test Today.", "Send it to ann@contractor.test Today."),
        ("\u2026 one two three four five ann@contractor.test CONTRACTOR asks.", "\u2026 one two three four five ann@contractor.test CONTRACTOR asks."),
    ],
)
def test_a_quotation_does_not_begin_with_a_signature_and_its_address(stored, shown):
    assert letter_asks.begins(stored) == shown
