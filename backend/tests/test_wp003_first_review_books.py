"""The plan of a FIRST review (1 Dec 2026): a paper with a kind and no stored equipment type is listed the governing books and
the saved-checklist books of the equipment types its first page names, not a bulk of rule books of the kind.
Measured before the fix on a practice copy: a planted valve copy was listed 20 books, 17 of them only "rules of this kind", and 4
of the 7 books a known valve gets were missing. Invented values only."""

from __future__ import annotations

import sqlite3

import pytest

from app import aim_review
from app.aim_review import book_names as BN
from app.aim_review import library as L

GOV, MAY, RULES, SAVED, CITED = (aim_review.WHY_GOVERNS, aim_review.WHY_MAY_GOVERN, aim_review.WHY_RULES,
                                 aim_review.WHY_SAVED, aim_review.WHY_CITED)  # fmt: skip


class Store:
    def __init__(self, saved):
        self.saved = saved

    def get(self, key):
        return self.saved.get(key)


@pytest.fixture
def world(monkeypatch):
    """Two equipment types a first page may name; type_a has a governing book and a saved checklist, type_b only tagged rules."""
    ordered = {
        "type_a": ([("gov_a", GOV), ("cited_1", CITED), ("bulk_a", RULES), ("bulk_general", RULES)], [{"name": "X-1", "why": f"{GOV}; not held"}]),
        "type_b": ([("cited_1", CITED), ("bulk_b", RULES), ("bulk_general", RULES)], []),
        None: ([("cited_1", CITED), ("bulk_1", RULES), ("bulk_2", RULES)], []),
    }  # fmt: skip
    monkeypatch.setattr(
        L,
        "_ordered_books",
        lambda conn, paper, kind, t, earlier: ([*ordered[t][0]], [*ordered[t][1]]),
    )
    monkeypatch.setattr(L, "library", lambda conn, exclude=frozenset(), within=None: [])
    tagged = {"type_a": ["bulk_a"], "type_b": ["bulk_b"]}
    monkeypatch.setattr(L, "rule_pool", lambda conn, kind, t, **kw: t)
    monkeypatch.setattr(
        L,
        "catalog",
        lambda by_id, t: (
            [{"book": b, "tagged": 3} for b in tagged[t]]
            + [{"book": "bulk_general", "tagged": 0}]
        ),
    )
    return monkeypatch


def test_a_stored_type_or_no_kind_keeps_the_list_exactly_as_before(world):
    world.setattr(
        BN,
        "first_page_types",
        lambda conn, paper: pytest.fail(
            "the first page is not read when the type is stored"
        ),
    )
    assert BN.plan_order(None, "p", "datasheet", "type_a", frozenset(), Store({}))[0][
        0
    ] == ("gov_a", GOV)
    assert BN.plan_order(None, "p", None, None, frozenset(), Store({}))[0] == [
        ("cited_1", CITED),
        ("bulk_1", RULES),
        ("bulk_2", RULES),
    ]


def test_no_type_named_on_the_first_page_keeps_the_list_by_kind(world):
    world.setattr(BN, "first_page_types", lambda conn, paper: [])
    assert BN.plan_order(None, "p", "datasheet", None, frozenset(), Store({}))[0] == [
        ("cited_1", CITED),
        ("bulk_1", RULES),
        ("bulk_2", RULES),
    ]


def test_a_first_review_lists_the_governing_and_saved_books_of_the_named_types_and_no_bulk(
    world,
):
    world.setattr(BN, "first_page_types", lambda conn, paper: ["type_a", "type_b"])
    store = Store(
        {
            "datasheet__type_a": {
                "books": [{"book": "saved_1"}, {"book": "gov_a"}, {"book": "p"}]
            }
        }
    )
    order, not_held = BN.plan_order(None, "p", "datasheet", None, frozenset(), store)
    # the governing book says MAY govern (the type is not decided yet); each book once; the paper itself is never a book
    # type_a has governing books and a saved checklist: none of its bulk. type_b has neither: its own tagged-rule book stays
    assert order == [
        ("gov_a", MAY),
        ("cited_1", CITED),
        ("saved_1", SAVED),
        ("bulk_b", RULES),
    ]
    assert not_held == [{"name": "X-1", "why": f"{MAY}; not held"}]


def test_without_governing_or_saved_books_only_books_with_rules_tagged_for_a_named_type_are_listed(
    world,
):
    world.setattr(BN, "first_page_types", lambda conn, paper: ["type_b"])
    order, _nh = BN.plan_order(None, "p", "datasheet", None, frozenset(), Store({}))
    assert order == [
        ("cited_1", CITED),
        ("bulk_b", RULES),
    ]  # bulk_general holds no rule tagged for the type: not listed


def _pages(text: str):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE pages (document_id TEXT, page_no INTEGER, text TEXT)")
    conn.execute("INSERT INTO pages VALUES ('p', 1, ?)", (text,))
    conn.execute(
        "INSERT INTO pages VALUES ('p', 2, 'CENTRIFUGAL PUMP DATA SHEET')"
    )  # a later page is not the first page
    return conn


def test_the_first_page_names_types_by_the_apps_own_vocabulary_and_many_types_name_none():
    got = BN.first_page_types(
        _pages("INVENTED PRESSURE RELIEF VALVE DATA SHEET\nItem QX-1"), "p"
    )
    assert (
        "relief_valve" in got
        and "centrifugal_pump" not in got
        and len(got) <= BN.MAX_NAMED_TYPES
    )
    assert (
        BN.first_page_types(
            _pages("Invented cover page with a date and a number only"), "p"
        )
        == []
    )
    many = "pump compressor heat exchanger pressure vessel storage tank transformer relief valve control valve boiler"
    assert (
        BN.first_page_types(_pages(many), "p") == []
    )  # a page naming many types is no evidence of one
    assert BN.first_page_types(_pages("x"), "no_such_paper") == []


def test_the_books_a_first_review_does_not_list_are_counted_with_the_reason(world):
    world.setattr(BN, "first_page_types", lambda conn, paper: ["type_a", "type_b"])
    store = Store({"datasheet__type_a": {"books": [{"book": "saved_1"}]}})
    got = BN.not_listed(None, "p", "datasheet", None, frozenset(), store)
    # by kind alone the list held bulk_1 and bulk_2: neither is on the first review's list
    assert got == [{"count": 2, "why": BN.WHY_NOT_LISTED}]
    # only books the caller may read are counted (rule 5)
    assert BN.not_listed(
        None, "p", "datasheet", None, frozenset(), store, {"bulk_1"}
    ) == [{"count": 1, "why": BN.WHY_NOT_LISTED}]
    assert BN.not_listed(None, "p", "datasheet", None, frozenset(), store, set()) == []
    assert (
        BN.not_listed(None, "p", "datasheet", "type_a", frozenset(), store) == []
    )  # a stored type: nothing is left out
    world.setattr(BN, "first_page_types", lambda conn, paper: [])
    assert BN.not_listed(None, "p", "datasheet", None, frozenset(), store) == []


def test_the_sheets_own_type_comes_before_equipment_it_only_mentions():
    """The fresh reviewer's case (1 Dec 2026): alphabetical order put the real type last, where the cap could cut its books."""
    page = (
        "INVENTED PRESSURE RELIEF VALVE DATA SHEET\nRelief valve type: plain\nProtected equipment: pressure vessel\n"
        "Upstream pump: none\nRelief valve inlet: 2 in\n"
    )
    got = BN.first_page_types(_pages(page), "p")
    assert got[0] == "relief_valve" and len(got) >= 2
