"""The whole-paper check and a comment that only asks the contractor to STATE something (2 Dec 2026, #2113): such a comment is
absence-shaped, so its own page may answer it, but only when it carries no conflict signal, and such an answer HOLDS the line for the
engineer (an item to confirm), never takes it off. Main's own-place rule is otherwise unchanged. Behind AIM_QUOTE_SUPPORT_ENABLED:
off, every answer is exactly main's. Both checks are tested: `answered` (guard v3) and `answered_v0` (the check live runs while
update 6b is off). Invented paper; no model, no socket."""

from __future__ import annotations

import pytest

from app import aim_review
from app.aim_review import answered as A
from app.aim_review import answered_v0 as A0
from app.aim_review.engine import to_line
from app.aim_review.paper import Paper
from app.config import settings

PAGES = {
    1: "Design pressure: 25 bar gauge at the inlet of the invented vessel V-1.\nNozzle size of V-1: 4 in on this sheet.\n",
    2: "Seat material: invented alloy grade two for the invented vessel.\n",
    3: "Line size at V-1: 6 in per the invented P&ID.\n",
}
DOC = Paper(paper_id="doc_probe", pages=PAGES)
NOZ, NOZ_L = "Nozzle size of V-1: 4 in", "Nozzle size of V-1: 4 in on this sheet"
DP = "Design pressure: 25 bar gauge at the inlet"
DP_L = "Design pressure: 25 bar gauge at the inlet of the invented vessel"
DP_S = "Design pressure: 25 bar gauge"
SEAT = "Seat material: invented alloy grade two"


def _l(comment, quote, page=1, label="Question", **o):
    return {"item_id": "C01", "field": "f", "label": label, "page": page, "quote": quote, "comment": comment, "code": "",
            "source": "engineering knowledge (book not held)", "code_compare": None, "deferred": False, **o}  # fmt: skip


def _ans(quote: str, page: int) -> str:
    return f'answered: the paper covers what it says ("an invented claim") on page {page}: "{quote}"; an engineer to check'


#: (probe, line, answer, what main 9066fd24 returns: computed by running main's `answered` and `answered_v0` on these probes)
PROBES = [
    (
        "whether",
        _l("Specify whether V-1 is 4 in or 6 in; page 3 shows 6 in.", NOZ),
        (1, NOZ_L),
        None,
    ),
    (
        "but",
        _l(
            "Provide the corrected size: this sheet says 4 in but the P&ID says 6 in.",
            NOZ,
        ),
        (1, NOZ_L),
        None,
    ),
    ("absent_same", _l("The design pressure is not stated.", DP), (1, DP), _ans(DP, 1)),
    (
        "absent_shorter",
        _l("The design pressure is not stated.", DP_L),
        (1, DP_S),
        _ans(DP_S, 1),
    ),
    (
        "absent_longer",
        _l("The design pressure is not stated.", DP),
        (1, DP_L),
        _ans(DP_L, 1),
    ),
    ("request_longer", _l("State the design pressure.", DP), (1, DP_L), None),
    ("request_same", _l("State the design pressure.", DP), (1, DP), None),
    (
        "request_other_page",
        _l("State the seat material.", DP),
        (2, SEAT),
        _ans(SEAT, 2),
    ),
    ("conflict_plain", _l("The nozzle differs from page 3.", NOZ), (1, NOZ_L), None),
    (
        "not_met_absent",
        _l("The design pressure is not stated.", DP, label="Not met"),
        (1, DP_L),
        None,
    ),
]
#: Switch on: what changes from main (every other probe gives main's answer).
HELD = {"request_longer": DP_L, "request_same": DP}


def _reason(mod, line, page_quote):
    page, quote = page_quote
    a = {
        "n": 1,
        "answered": True,
        "claim": "an invented claim",
        "page": page,
        "quote": quote,
    }
    return mod.answer_reason(a, {1: dict(line)}, DOC)


@pytest.mark.parametrize("mod", [A, A0], ids=["guard_v3", "main_v0_live"])
def test_switch_off_every_answer_is_exactly_mains(monkeypatch, mod):
    monkeypatch.setattr(settings, "aim_quote_support_enabled", False)
    assert {k: _reason(mod, line, pq) for k, line, pq, _ in PROBES} == {
        k: main for k, _, _, main in PROBES
    }


@pytest.mark.parametrize("mod", [A, A0], ids=["guard_v3", "main_v0_live"])
def test_switch_on_only_a_plain_state_it_comment_changes_and_it_is_held(
    monkeypatch, mod
):
    monkeypatch.setattr(settings, "aim_quote_support_enabled", True)
    for key, line, pq, main in PROBES:
        got = _reason(mod, line, pq)
        if key in HELD:
            assert got == (f'{aim_review.OWN_PLACE_ANSWER}: the paper may state what it asks, on its own page 1: "{HELD[key]}"; '
                           "an engineer to check"), key  # fmt: skip
        else:
            assert got == main, (
                key
            )  # conflicts stay sent; honest absence answers (same, shorter, longer) are accepted


@pytest.mark.parametrize(
    "comment",
    [
        "Specify whether V-1 is 4 in or 6 in; page 3 shows 6 in.",
        "Provide the corrected size: this sheet says 4 in but the P&ID says 6 in.",
        "State the size: 4 in here and 6 in on the P&ID.",  # two values of one quantity, no conflict word
        "Define the size, which is inconsistent with the P&ID.",
        "State the size; it conflicts with the P&ID.",
        "Give the size; page 3 has another one.",
        "State the size or the class.",
    ],
)
def test_a_request_with_a_conflict_signal_is_never_absence_shaped(monkeypatch, comment):
    monkeypatch.setattr(settings, "aim_quote_support_enabled", True)
    assert not A.asks_to_state({"comment": comment}) and not A._says_absent(
        _l(comment, NOZ)
    )
    for mod in (A, A0):
        assert _reason(mod, _l(comment, NOZ), (1, NOZ_L)) is None


@pytest.mark.parametrize("mod", [A, A0], ids=["guard_v3", "main_v0_live"])
def test_an_own_place_answer_on_a_state_it_line_goes_to_the_items_to_confirm(
    monkeypatch, mod
):
    from app import aim_review_view as V

    monkeypatch.setattr(settings, "aim_quote_support_enabled", True)
    line = _l("State the design pressure.", DP, ask="concern")
    out = {
        "verdicts": [
            {
                "n": 1,
                "answered": True,
                "claim": "c",
                "page": 1,
                "quote": DP_L,
                "claims": [],
            }
        ]
    }
    assert mod._apply(out, {1: line}, DOC) == 0  # held, not taken off
    row = to_line(1, line)
    assert aim_review.sendable(row) and aim_review.held_for_engineer(row)
    assert aim_review.ANSWERED not in {
        p.split(":", 1)[0].strip() for p in line["code"].split(";")
    }
    comments, confirm = V.comments_and_confirmations([V.line_view(row, 1)])
    assert comments == [] and [c["n"] for c in confirm] == [1]


def test_the_request_words_are_the_asks_modules_own():
    from app.aim_review import asks

    words = set(asks._REQUEST_WORDS.split("|"))
    assert set(A.ASK_TO_STATE_WORDS) <= words and "revise" not in A.ASK_TO_STATE_WORDS


@pytest.mark.parametrize("mod", [A, A0], ids=["guard_v3", "main_v0_live"])
def test_a_state_it_line_that_also_says_not_stated_is_answered_as_main_never_held(
    monkeypatch, mod
):
    """An absence word keeps main's rule: its own page answers it ("answered", taken off), whatever request words it also holds.
    Only a line that is absence-shaped by its request words ALONE is held (review of #2113)."""
    monkeypatch.setattr(settings, "aim_quote_support_enabled", True)
    line = _l("The design pressure is not stated. State it.", DP)
    assert _reason(mod, line, (1, DP_L)) == _ans(DP_L, 1)
    out = {
        "verdicts": [
            {
                "n": 1,
                "answered": True,
                "claim": "c",
                "page": 1,
                "quote": DP_L,
                "claims": [],
            }
        ]
    }
    taken = mod._apply(out, {1: line}, DOC)
    assert taken == 1 and not aim_review.held_for_engineer(to_line(1, line))
