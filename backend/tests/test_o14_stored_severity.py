# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""THE AI'S STORED SEVERITY ON THE LIVE PATH (reviewer A of #2315, finding 4; card rule `aim_review_card.RULE_STORED_SEVERITY`): with
AI-first output on (the default), a stored "should fix" is "Should fix" on the card, the tiles and the client sheet, a stored "must
fix" is "Must fix"; a row shown in a lower class carries a visible flag; a picture reading keeps its basis; code's own Pass is never
"Must fix / Verified by code"; and a review signed before the rule keeps its classes and files byte for byte. Invented values only."""

from __future__ import annotations

import pytest

from app import aim_review_ai_first as AF
from app import aim_review_card as K
from app import aim_review_client_crs as X
from app import aim_review_contractor as C
from app import aim_review_signoff, aim_review_store, db
from app.aim_review.parts import AI_READ
from app.aim_review_store import PASS_BY_CODE
from app.config import settings
from tests.test_aim_sheet_rule import _line
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_g_signoff import CODE, client
from tests.test_o14_ai_first import (
    BASE,
    BOOK,
    PAPER,
    RUN,
    _cells,
    _complete,
    _files,
    _make,
    _row,
    _view,
)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "crs_ai_first_enabled", True)


def _opinion(i: int, severity: str, **over) -> dict:
    """An AI opinion on a held rule, its quote verified, with the AI's own stored severity."""
    base = {
        "code_note": f"severity: {severity}",
        "comment": f"Invented request {i}: state the invented basis.",
    }
    return _line(i, "AI opinion", "AI opinion", **{**base, **over})


def _client_class(v: dict, n: int) -> str:
    """The class word the client sheet prints for the row holding line `n` (its COMPANY Comments cell's first line)."""
    issued, _ = C._issued(v)
    number = next(i for i, (_, c) in enumerate(issued, 1) if n in c["lines"])
    return X.rows_of(v, "invented-paper.pdf")[number - 1][3].splitlines()[0]


def test_the_rule_is_in_force_for_an_unsigned_review_and_recorded_at_sign_off():
    assert K.RULE_STORED_SEVERITY in K.rules_in_force()
    assert K.RULE_STORED_SEVERITY in K.RECORDED_RULES
    assert K.SEVERITIES.index(K.SHOULD_FIX) == K.SEVERITIES.index(K.MUST_FIX) + 1


def test_an_ai_opinion_rated_should_fix_is_should_fix_on_the_card_the_tiles_and_the_client_sheet(
    temp_db, on
):
    _make(
        [
            _opinion(1, "should fix"),
            _opinion(2, "must fix"),
            _opinion(3, "clarification"),
        ]
    )
    v = _view()
    assert K.RULE_AI_FIRST in v["card_rules"]  # the live default path
    assert (
        _row(v, 1)["severity"] == K.SHOULD_FIX
    )  # never "Recommendation" (the audit's 4.4)
    assert _row(v, 2)["severity"] == K.MUST_FIX
    assert _row(v, 3)["severity"] == AF.severity_of(
        _line(3, "AI opinion", "AI opinion")
    )
    assert v["counts"]["by_severity"][K.SHOULD_FIX] == 1
    assert _client_class(v, 1).startswith(K.SHOULD_FIX)
    assert _client_class(v, 2).startswith(K.MUST_FIX)
    assert not any(f.startswith("the AI rated this") for f in _row(v, 1)["flags"])
    _complete(v)


@pytest.mark.parametrize("over", [{"deferred": 1}, {"ask": "open"}])
def test_a_must_fix_left_open_is_missing_information_with_a_visible_flag(
    temp_db, on, over
):
    _make([_opinion(1, "must fix", **over)])
    v = _view()
    row = _row(v, 1)
    assert row["severity"] == K.MISSING
    assert (
        "the AI rated this must fix; shown as Missing information because the value is left open"
        in row["flags"]
    )
    _complete(v)


@pytest.mark.parametrize("label", ["Met", "Not met", "AI opinion", "Question"])
def test_code_own_pass_is_never_must_fix_verified_by_code_and_says_why(label):
    """GUARD: a stored "must fix" on a point code compared and found passing (a Pass is never sent today, so the card is built
    directly) is never "Must fix / Verified by code"; the card says why it is lower."""
    p = {**_line(1, label, PASS_BY_CODE, code_note="severity: must fix"), "n": 1}
    assert AF.severity_of(p, True) != K.MUST_FIX
    row = AF.card({"n": 1, "lines": [1]}, [p], False, K.rules_in_force())
    assert row["severity"] != K.MUST_FIX
    assert (
        "the AI rated this must fix; shown as "
        f"{row['severity']} because code's own comparison passed" in row["flags"]
    )
    assert K.point_class(p, True)[0] != K.MUST_FIX


def test_a_picture_reading_keeps_its_basis_whatever_the_class(temp_db, on):
    _make([_opinion(1, "should fix", code_note=f"severity: should fix; {AI_READ}")])
    v = _view()
    assert (_row(v, 1)["severity"], _row(v, 1)["basis"]) == (
        K.SHOULD_FIX,
        K.BASIS_READING,
    )


def test_the_switch_off_path_keeps_the_basis_rule_apart_from_the_class(
    temp_db, monkeypatch
):
    """With AI-first off (`point_class`), a stored severity no longer hides a picture reading's basis (#2129)."""
    monkeypatch.setattr(settings, "crs_ai_first_enabled", False)
    p = {**_opinion(1, "should fix"), "code_note": f"severity: should fix; {AI_READ}"}
    assert K.point_class(p, True) == (K.SHOULD_FIX, K.BASIS_READING)
    assert K.point_class(p) == (
        K.CLARIFY,
        K.BASIS_READING,
    )  # without the rule: as before
    _make([_opinion(1, "must fix", deferred=1)])
    row = _row(_view(), 1)
    assert row["severity"] == K.MISSING and any(
        f.startswith("the AI rated this must fix") for f in row["flags"]
    )


def test_a_review_signed_before_the_rule_keeps_its_classes(temp_db, on, monkeypatch):
    _make([_opinion(1, "should fix"), _opinion(2, "must fix", deferred=1)])
    recorded = tuple(r for r in K.rules_in_force() if r != K.RULE_STORED_SEVERITY)
    monkeypatch.setattr(aim_review_signoff, "card_rules", lambda *_: recorded)
    v = _view()
    assert _row(v, 1)["severity"] == K.RECOMMEND  # the class it was signed with
    assert K.SHOULD_FIX not in v["counts"]["by_severity"]
    assert not any(
        f.startswith("the AI rated this") for c in v["comments"] for f in c["flags"]
    )


@pytest.mark.parametrize("with_rule", [False, True])
def test_a_signed_review_keeps_its_files_byte_for_byte(
    temp_db, on, monkeypatch, with_rule
):
    """Signed without the rule (every review signed before it) or with it: every later download gives the same files."""
    _make([_opinion(1, "should fix"), _opinion(2, "must fix", deferred=1)])
    every = K.CARD_RULES
    if not with_rule:  # signed by the code before this rule
        monkeypatch.setattr(
            K, "CARD_RULES", tuple(r for r in every if r != K.RULE_STORED_SEVERITY)
        )
    c = client(PAPER, BOOK)
    assert c.post(f"{BASE}/accept-rest", json={"run_id": RUN}).status_code == 200
    r = c.post(f"{BASE}/signoff", json={"run_id": RUN, "review_code": CODE})
    assert r.status_code == 200, r.text
    first = _files(c)
    monkeypatch.setattr(K, "CARD_RULES", every)  # the code of today
    assert _files(c) == first
    v = _view()
    assert (
        K.RULE_STORED_SEVERITY in v["signoff"]["signed"]["counts"]["card_rules"]
    ) is with_rule
    assert _row(v, 1)["severity"] == (K.SHOULD_FIX if with_rule else K.RECOMMEND)
    assert any(K.SHOULD_FIX in x for x in first[1]) is with_rule  # the client sheet
    _complete(v)


def test_the_team_file_colours_and_counts_should_fix(temp_db, on):
    from app.aim_review_sheet import SEVERITY_FILLS, severity_words

    assert list(SEVERITY_FILLS)[:2] == [K.MUST_FIX, K.SHOULD_FIX]
    assert set(SEVERITY_FILLS) == set(K.SEVERITIES)
    _make([_opinion(1, "should fix")])
    v = _view()
    assert "Should fix 1" in severity_words(v["counts"]["by_severity"])
    conn = db.connect()
    assert aim_review_store.run(conn, RUN) is not None
    c = client(PAPER, BOOK)
    team = c.get(f"{BASE}/sheet", params={"run_id": RUN})
    assert team.status_code == 200 and any(
        K.SHOULD_FIX in x for x in _cells(team.content)
    )
