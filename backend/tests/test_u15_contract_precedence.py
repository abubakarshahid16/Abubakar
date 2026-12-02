"""The order of precedence decides (lead-4, 26 Nov 2026; the u6 miss list: "a precedence order compared but not decided"). A
comment that says two ranked parts conflict gets the contract's own deciding sentence; a comment whose ranking the list
contradicts gets the list's correction; a conflict the contract does not resolve is said to be unresolved (2 Dec 2026); behind
AIM_CONTRACT_PRECEDENCE_ENABLED (ON) or AIM_U13_ENABLED. Invented contract only."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.aim_review import contract_code, updates
from app.aim_review import contract_precedence as X

PAGES = {
    1: "Order of Precedence\n1. Schedule A\n2. Schedule B\n3. Schedule C\n\n4.1 Invented next clause"
}


def _decided(*comments):
    lines = [{"comment": c} for c in comments]
    return lines, X.decide(lines, PAGES)


def test_a_conflict_between_two_ranked_parts_is_decided_by_the_order_of_precedence():
    lines, n = _decided(
        "Schedule C's 30 days conflict with Schedule A's 45 days; please confirm."  # (2 Dec 2026: "whereas" is no conflict word)
    )
    assert n == 1
    assert lines[0]["comment"].endswith(
        "The order of precedence (page 1) ranks Schedule A above Schedule C, so Schedule A governs where they differ."
    )


def test_a_ranking_the_list_contradicts_gets_the_lists_correction():
    lines, n = _decided(
        "Schedule C prevails over Schedule A for the invented payment terms."
    )
    assert n == 1 and lines[0]["comment"].endswith(
        "Note: The order of precedence on page 1 ranks Schedule A above Schedule C."
    )


@pytest.mark.parametrize(
    "comment",
    [
        "Schedule B is missing an invented date.",  # one ranked part: nothing to decide
        "Schedule A and Schedule C conflict; Schedule A prevails over Schedule C.",  # already decided (and right)
        "Schedule A, Schedule B and Schedule C conflict on the invented rate.",  # three parts: not one pair
        "Schedule A and Schedule C agree on the invented rate.",  # no conflict
    ],
)
def test_anything_else_is_left_as_it_is(comment):
    lines, n = _decided(comment)
    assert n == 0 and lines[0]["comment"] == comment


def test_a_part_the_list_does_not_rank_is_disclosed_as_unresolved():
    # (before 2 Dec 2026 this comment was left as it was; the owner's corrective action 2: "Disclose unresolved conflicts")
    lines, n = _decided("Schedule A and Schedule Z are inconsistent on the invented rate.")
    assert n == 1 and lines[0]["comment"].endswith(
        "The order of precedence (page 1) does not rank Schedule Z, so the contract does not resolve this conflict: the engineer decides."
    )


def test_a_part_of_another_kind_is_never_called_unranked():
    # an Appendix may sit inside a ranked Schedule: code says it could not tell where it stands (review of #2090)
    lines, n = _decided("Appendix 3 is inconsistent with Schedule A on the invented milestones.")
    assert n == 1 and lines[0]["comment"].endswith(
        "Code could not tell where Appendix 3 stands in the order of precedence (page 1): the engineer decides."
    )
    assert "does not rank" not in lines[0]["comment"]


def test_a_contract_with_no_order_of_precedence_says_it_does_not_resolve_the_conflict():
    # (before 2 Dec 2026 nothing changed here: the conflict was left silent)
    text = "Schedule C's 30 days conflict with Schedule A's 45 days."
    lines = [{"comment": text}, {"comment": "Schedule B is missing an invented date."}]
    assert X.decide(lines, {1: "Invented contract text with no ranked list."}) == 1
    assert lines[0]["comment"] == f"{text} {X.NO_LIST}"
    assert lines[1]["comment"] == "Schedule B is missing an invented date."  # one part: no conflict to disclose


@pytest.mark.parametrize(("u13", "own", "on"), [(False, False, False), (True, False, True), (False, True, True)])
def test_the_hook_decides_with_its_own_switch_or_update_13s_and_only_for_a_contract(
    monkeypatch, u13, own, on
):
    from app.config import settings

    monkeypatch.setattr(updates, "u13", lambda: u13)
    monkeypatch.setattr(settings, "aim_contract_precedence_enabled", own)
    monkeypatch.setattr(
        contract_code, "held_labels", lambda conn, paper_id, allowed: set()
    )
    monkeypatch.setattr(contract_code, "lines", lambda pages, identity, held=None: [])
    text = "Schedule C's 30 days conflict with Schedule A's 45 days."
    for kind, changes in (("contract", on), ("datasheet", False)):
        state = SimpleNamespace(
            identity={"kind": kind},
            paper_id="doc_invented",
            decided=[{"comment": text}],
        )
        contract_code.add_lines(None, state, SimpleNamespace(pages=PAGES))
        assert (state.decided[0]["comment"] != text) is changes, kind
