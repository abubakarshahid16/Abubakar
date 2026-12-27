"""Which letters a card of the AI's reading is about (`card_letters`). Every number, name and word here is invented.

C1 ours and the contractor's numbers both count from 1: code finds the one that is meant, or none;
C2 the contractor's letter comes first, also when the card only quotes its page;
C3 a contractor's question that only our draft connects with a letter's card is not shown on it;
C4 a title never closes a matter for good without its condition;
C5 a letter's number is no question's number."""

from __future__ import annotations

import types

import pytest

from app import assistant_today, card_letters, chat_analyst, letters

THEIRS, OURS = "99001-ABCDE-XYZ-L-", "XYZ-AB-PKG9-L-"


def _row(reference: str, side: str, doc: str | None = None) -> dict:
    return {
        "letter": letters.key(reference),
        "reference": reference,
        "side": side,
        "document_id": doc,
    }


ROWS = [
    _row(f"{THEIRS}00012", "in", "d12"),
    _row(f"{THEIRS}00074", "in", "d74"),
    _row(f"{OURS}0012-31", "out"),
    _row(f"{OURS}0033-31", "out", "o33"),
    _row(f"{OURS}0012-30", "out"),
]


def refs(papers=(), **card) -> list[str]:
    return [
        x["ref"]
        for x in card_letters.of(card, [{"document_id": p} for p in papers], ROWS)
    ]


@pytest.mark.parametrize(("said", "found"), [
    ("Check our unsent reply L-0012-31 today.", ["L-0012-31"]), ("Answer L-00012 today.", ["L-00012"]), ("Answer letter L-74.", []), ("Check reply 0033 against letter 00074.", ["L-00074", "L-0033-31"]),
    ("Check L-0033-31 against L-00074.", ["L-00074", "L-0033-31"]), ("See our letter L-12.", []), ("See letter L-0012.", []), ("Follow SAES-L-074 and L-00074-12.", []), ("Reply 33 days later.", []), ("Answer letter L-99.", []),
    ("Send our reply to letter L-33.", []), ("The contractor's reply L-33 refuses.", []), ("The contractor's reply L-74 refuses.", []), ("Check SAES L-74.", []), ("The contractor's reply to letter L-33 refuses.", []), ("There is no reply to L-0033-31.", ["L-0033-31"]), ("Send our replies to letters L-74 and L-33.", []), ("Our letters L-0033 and L-0012-30 wait.", ["L-0033-31", "L-0012-30"]), ("Send our reply to letter L-00033.", []), ("Check our unsent reply 00074.", []), (f"Answer {THEIRS}00012 now.", ["L-00012"]), (f"Answer {THEIRS}00099 now.", []),
])  # fmt: skip
def test_c1_the_letter_that_is_meant_or_none(said, found):
    assert refs(do=said) == found


def test_c1_a_bare_number_is_the_contractors_letter_only_when_the_card_quotes_it():
    for said in (
        "Answer letter L-74.",
        "Send our reply to letter L-74.",
        "The contractor's reply to the letter L-74 refuses.",
    ):
        assert (
            refs(["d74"], do=said) == ["L-00074"]
            and refs(["d12"], do=said) == []
            and refs(do=said) == []
        )
    assert (
        refs(["o33"], do="Send our reply to letter L-33.") == []
    )  # never ours by a bare number
    assert "L-00074" not in [
        x["ref"]
        for x in card_letters.of(
            {"do": "Check our letter L-74."}, [{"document_id": "d74"}], ROWS
        )
        if x["named"]
    ]


def test_c2_the_contractors_letter_comes_first():
    assert refs(["o33", "d74", "d12"], do="Check our reply L-0033-31.") == [
        "L-0033-31",
        "L-00074",
    ]
    assert refs(["x1", "d12"], title="Answer about the fence") == ["L-00012"]
    assert refs(["d12"], title="Answer L-00074") == [
        "L-00074"
    ]  # what it names, not what it quotes too
    assert refs(["x1"], title="Answer about the fence") == []
    assert card_letters.of({"do": "Check our letter L-0033-31."}, [], ROWS) == [
        {
            "letter": f"{OURS}33-31",
            "ref": "L-0033-31",
            "ours": True,
            "named": True,
            "quoted": False,
        }
    ]
    assert (
        refs(["d12"], title="Answer letter L-00099") == []
    )  # a letter the list does not hold hides behind no other
    assert [
        x["named"]
        for x in card_letters.of({"title": "The fence"}, [{"document_id": "d12"}], ROWS)
    ] == [False]


def test_c1_the_only_one_with_that_figure_is_not_enough():
    ours, theirs = ([_row(f"{OURS}0012-31", "out")], [_row(f"{THEIRS}00033", "in")])
    assert (
        card_letters.of({"do": "Answer letter L-00012."}, [], ours) == []
        and card_letters.of({"do": "Check our unsent reply 0033."}, [], theirs) == []
    )


def test_c1_our_letter_beside_theirs_with_the_same_four_digits_and_two_in_one_breath():
    rows = [
        _row(f"{THEIRS}0033", "in"),
        _row(f"{OURS}0033-31", "out"),
        _row(f"{OURS}0034-31", "out"),
    ]
    got = lambda words: [x["ref"] for x in card_letters.of({"text": words}, [], rows)]  # noqa: E731
    assert got("Our letter L-0033 waits.") == ["L-0033-31"] and got(
        "Our replies 0033 and 0034 wait."
    ) == ["L-0033-31", "L-0034-31"]
    assert got("Answer letter L-0033.") == []  # either could be meant


def test_c1_a_reply_of_the_contractor_that_is_not_held_hides_behind_no_quoted_letter():
    rows = [_row(f"{THEIRS}00012", "in", "d12")]
    assert (
        card_letters.of(
            {"text": "The contractor's reply L-00074 refuses."},
            [{"document_id": "d12"}],
            rows,
        )
        == []
    )


def test_c2_the_letter_it_quotes_comes_before_the_one_that_is_a_next_step():
    words = {
        "do": "Answer L-00074 first.",
        "text": "Letter L-00012 says that the fence is late.",
    }
    assert refs(["d12"], **words) == ["L-00012", "L-00074"] and refs(
        ["d74", "d12"], **words
    ) == ["L-00074", "L-00012"]
    only = {"do": words["do"]}
    assert refs(["d12"], **only) == ["L-00012", "L-00074"] and refs([], **only) == [
        "L-00074"
    ]  # quoted, and named nowhere
    about = card_letters.of(only, [{"document_id": "d12"}], ROWS)
    assert (
        card_letters.beside(
            only | {"questions": [{"id": "q1", "ref": "TQ-9"}]}, {"evidence": []}, about
        )
        == set()
    )
    assert refs(["d12"], title="Read letter L-00074", **words) == [
        "L-00074",
        "L-00012",
    ]  # the title says it


def test_c2_the_other_copy_of_a_letter_is_the_same_letter():
    rows = [_row(f"{THEIRS}00012", "in", "d12") | {"read_from": "copy"}]
    assert card_letters.of({"do": "Answer L-00012."}, [{"document_id": "copy"}], rows)[
        0
    ]["quoted"]


def test_the_one_waiting_longest_is_said_again_only_of_a_letter():
    from app.assistant_today import _LONGEST

    assert _LONGEST.search("the one waiting longest is L-00029.") and _LONGEST.search(
        "The one waiting longest is letter ABC-L-00029."
    )
    assert not _LONGEST.search("the one waiting longest is CFC-9.")


def test_c3_a_question_only_our_draft_connects_stands_beside():
    q = [
        {"id": "q1", "ref": "TQ-75"},
        {"id": "q2", "ref": "CFC-8"},
        {"id": "q3", "ref": "TQ-9"},
    ]
    card = {
        "title": "Look into a credit",
        "text": "CFC-8 asks the same.",
        "questions": q,
        "sources": [1, 2, 3],
    }
    seen = {
        "evidence": [
            {
                "n": 1,
                "question": q[0],
                "name": "TQ-75",
                "found": True,
                "where": "draft",
            },
            {"n": 2, "question": q[2], "name": "TQ-9", "found": True, "where": "asks"},
        ]
    }
    assert card_letters.beside(card, seen, [{"named": True, "ours": False}]) == {"q1"}
    seen["evidence"].append(
        {"n": 3, "name": "a letter", "found": True, "quote": "see TQ-75"}
    )  # the contractor's letter names it itself
    assert card_letters.beside(card, seen, [{"named": True, "ours": False}]) == set()
    for about in (
        [],
        [{"named": False, "ours": False}],
        [{"named": True, "ours": True}],
    ):  # the card is about its questions
        assert card_letters.beside(card, seen, about) == set()


@pytest.mark.parametrize(("said", "shown"), [
    ("Answer the fence letter, accept nothing", "Answer the fence letter, accept nothing yet"), ("Pay nothing.", "Pay nothing yet."), ("Answer before 5 January, accept nothing", "Answer before 5 January, accept nothing yet"),
    ("The contract person writes a refusal of the claim", "The contract person writes a draft refusal of the claim"), ("Refuse the wider promise before the review, then answer", "Check whether to refuse the wider promise before the review, then answer"),
    ("Refuse the wider promise", "Check whether to refuse the wider promise"), ("Answer the letter, reject the claim", "Answer the letter, check whether to reject the claim"),
    ("Answer in writing and accept nothing.", "Answer in writing and accept nothing yet."), ("Answer the contractor's letter, refuse the claim", "Answer the contractor's letter, check whether to refuse the claim"), ("Answer the contractor and refuse the claim", "Answer the contractor and check whether to refuse the claim"),
    ("Do not pay, reject the claim", "Do not pay, check whether to reject the claim"), ("Answer and refuse the claim", "Answer and check whether to refuse the claim"), *((x, None) for x in ("Decide whether to accept, reject or negotiate the claim", "Ask why they delay and refuse the repair", "Ask why they delay and pay nothing.", "Do not accept and reject the claim", "Refuse or accept the claim", "Accept nothing before the review", "Accept nothing yet", "Confirm no gas test is needed", "Pay no later than 5 January", "Ask why they refuse the repair", "Do not reject the claim", "Check the rejected valve", "Refuse", None)),
])  # fmt: skip
def test_c4_a_title_keeps_its_condition(said, shown):
    assert card_letters.careful(said) == (shown or said)


@pytest.mark.parametrize(("said", "takes"), [
    ("Answer L-00012.", []), ("Our reply L-0012-31 waits.", []), ("Check letter 00012 and reply 0012.", []), ("TQs 7, 9, and 12 wait.", ["TQ-12"]), ("Letter 12 and question 12.", ["TQ-12"]), ("L-00012 speaks of TQ-12.", ["TQ-12"]),
])  # fmt: skip
def test_c5_a_letters_number_takes_no_card_away(said, takes):
    assert (
        chat_analyst._spoken_of(
            {"title": said}, types.SimpleNamespace(rows={"TQ-12": None, "TQ-5": None})
        )
        == takes
    )


def test_the_card_on_the_page_carries_its_letters(monkeypatch):
    """Whole way: a kept reading that writes only bare numbers, as the live one did."""
    card = {"title": "Seek credit, accept nothing", "text": "They cancel two gates.", "do": "Check reply 0033 against letter 00074.", "tone": "info", "proven": True, "names": [], "sources": [1],
            "questions": [{"id": "q1", "ref": "TQ-75", "status": "open"}], "answered": []}  # fmt: skip
    evidence = [
        {
            "n": 1,
            "document_id": "d74",
            "name": "0817_INV",
            "page": 1,
            "quote": "two gates",
            "found": True,
        }
    ]
    kept = {
        "cards": [card],
        "evidence": evidence,
        "names": {},
        "unchecked": [],
        "uncounted": [],
        "settled": [],
        "headline": "A gate is late. Accept nothing.",
        "decide": {
            "why": "Most at risk: L-1; the one waiting longest is L-2.",
            "what": "Refuse the claim",
            "then": "Answer the letter, accept nothing",
        },
        "against": "",
        "limits": "",
    }
    for name, value in {
        "allowed": lambda scope: True,
        "_newest": lambda scope, about: ("2031-12-20T05:00:00+00:00", kept, {}),
        "_stamps": lambda scope: {},
        "_about": lambda scope, ids: {},
        "_went": lambda about, at: {},
    }.items():
        monkeypatch.setattr(assistant_today, name, value)
    monkeypatch.setattr(letters, "overview", lambda scope, today: {"rows": ROWS})
    got = assistant_today.shown(None)
    assert [x["ref"] for x in got["cards"][0]["letters"]] == [
        "L-00074",
        "L-0033-31",
    ] and got["cards"][0]["questions"][0]["beside"]
    assert (
        got["cards"][0]["title"].endswith("accept nothing yet")
        and got["decide"]["what"] == "Check whether to refuse the claim"
        and got["decide"]["why"].endswith(
            "the letter on contract or money that waits longest is L-2."
        )
        and got["decide"]["then"].endswith("accept nothing yet")
        and got["headline"] == "A gate is late. Accept nothing yet."
    )
