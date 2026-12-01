"""Milestone 2 (2 Dec 2026): a held rule whose verified quote holds the limit but not its direction gets its comparison word from the
ONE sentence of the book's stored clause that holds the quote, only when that sentence names one comparison, it agrees with the AI's
operator, and the sentence carries no other figure with a unit. Otherwise a Question, as before. Invented rule words only."""

from __future__ import annotations

from app.aim_review import clause_operator as CO
from app.aim_review import steps as S

QUOTE = "3 mm for carbon steel"
CLAUSE = "5.2 Corrosion allowance. The corrosion allowance shall not be less than 3 mm for carbon steel. Other text follows here."


def test_the_direction_is_read_from_the_rules_own_sentence_when_it_agrees():
    assert CO.clause_operator(CLAUSE, QUOTE, {"operator": ">="}) == ">="


def test_no_direction_when_the_ai_disagrees_or_gives_none():
    assert CO.clause_operator(CLAUSE, QUOTE, {"operator": "<="}) is None
    assert CO.clause_operator(CLAUSE, QUOTE, {}) is None


def test_no_direction_when_the_sentence_holds_another_limit_or_two_directions():
    two_limits = "The allowance shall not be less than 3 mm for carbon steel and 1.5 mm for alloy steel."
    assert CO.clause_operator(two_limits, QUOTE, {"operator": ">="}) is None
    both = "The allowance shall not be less than 3 mm for carbon steel nor exceed the vendor maximum."
    assert CO.clause_operator(both, QUOTE, {"operator": ">="}) is None


def test_no_direction_when_the_quote_is_not_in_the_clause_text():
    assert (
        CO.clause_operator("Unrelated words only.", QUOTE, {"operator": ">="}) is None
    )
    assert CO.clause_operator("", QUOTE, {"operator": ">="}) is None


def test_the_number_path_compares_with_the_clause_direction_and_says_so():
    nums = {
        "paper_value": "2",
        "paper_unit": "mm",
        "rule_value": "3",
        "rule_unit": "mm",
        "operator": ">=",
    }
    notes: list[str] = []
    token = CO.CLAUSE.set(CLAUSE)
    label, cmp_ = S._numbers(nums, "corrosion allowance 2 mm", QUOTE, notes, None, "")
    CO.CLAUSE.reset(token)
    assert cmp_ and cmp_["result"] == "fail" and label == "Not met"
    assert CO.CLAUSE_OPERATOR in notes
    notes = []
    label, cmp_ = S._numbers(nums, "corrosion allowance 2 mm", QUOTE, notes, None, "")
    assert label == "Question" and cmp_ is None  # without the clause text: as before


def test_only_a_held_item_gets_the_clause_text_and_the_item_itself_is_never_changed():
    class Pages:
        def page(self, _doc, _n):
            return CLAUSE

    held = {
        "source": "held standard",
        "rule_quote": QUOTE,
        "book_id": "doc_x",
        "page": 3,
    }
    got = CO.with_clause(held, Pages())
    assert (
        "shall not be less than 3 mm" in got["_clause_text"]
        and "_clause_text" not in held
    )
    knowledge = {
        "source": "engineering knowledge",
        "rule_quote": QUOTE,
        "book_id": "doc_x",
        "page": 3,
    }
    assert CO.with_clause(knowledge, Pages()) is knowledge
