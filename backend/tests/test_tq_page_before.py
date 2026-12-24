"""A source that starts in the second half of something is given the end of the page before it, as a source by itself. Invented text only."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app import technical_query_cited as TC
from app import technical_query_complete as C

HEAD = "Invented Book of Lids\nRevision 2\n"
STEPS = (HEAD + "4.2 Coats\nSheds of the yard are painted twice.\n4.3.1 The rate for a late lid is paid in steps.\n4.3.1.1 The first step is one coin for every day of delay.\n"
         "4.3.1.2 The second step is two coins for every day of delay.\n4.3.1.3 The third step is paid as follows.\n41")
AFTER = HEAD + "For every further day of delay three coins are paid, up to ninety coins in all.\n4.4 Other Lids\nOther lids are free of charge in the yard."
SOURCE = {"document_id": "book", "page_start": 42, "text": "For every further day of delay three coins are paid, up to ninety coins in all."}


def _pages(monkeypatch, before: str, after: str) -> None:
    monkeypatch.setattr(TC, "_part_pages", lambda _conn, _doc: [(40, "4.1 First page of lids and sheds."), (41, before), (42, after)])


def test_the_page_before_is_given_from_the_opening_of_its_last_clause(monkeypatch):
    _pages(monkeypatch, STEPS, AFTER)
    got = TC.page_before(None, SOURCE)
    assert got["page_start"] == got["page_end"] == 41
    assert got["text"].startswith("4.3.1 The rate") and "first step" in got["text"] and "second step" in got["text"] and "Sheds" not in got["text"]
    assert all(line in STEPS for line in got["text"].splitlines())


@pytest.mark.parametrize(("source", "before", "after"), [
    ({"text": "Other lids are free of charge in the yard."}, STEPS, AFTER),  # its own page opens its clause
    ({"text": "4.4 Other Lids Other lids are free of charge in the yard."}, STEPS, AFTER),
    ({}, HEAD + "A page without any number at all.", AFTER),
    ({"text": "Lid | Coins for every day of the delay | 3 of them"}, STEPS, AFTER),
    ({"ai_reading": True}, STEPS, AFTER),
    ({"text": "Words of this source stand nowhere on that page of the book."}, STEPS, AFTER),
    ({"page_start": None}, STEPS, AFTER),
])  # fmt: skip
def test_nothing_is_given_without_cause(monkeypatch, source, before, after):
    _pages(monkeypatch, before, after)
    assert TC.page_before(None, {**SOURCE, **source}) is None


def test_a_long_page_gives_its_end(monkeypatch):
    _pages(monkeypatch, "4.3 Rates of the late lids in the yard.\n" + "\n".join(f"Line {i} of an invented long text about lids." for i in range(200)), AFTER)
    text = TC.page_before(None, SOURCE)["text"]
    assert len(text) <= TC.MOST_BEFORE and text.endswith("Line 199 of an invented long text about lids.")


def _run(*sources: dict):
    run = SimpleNamespace(sources=[dict(s) for s in sources], context=[], readable=frozenset({"book"}), cancel=None, followed=C.Followed())
    run._over = lambda _cancel: None
    run.add = lambda _conn, hit: run.sources.append(dict(hit)) or f"S{len(run.sources)}"
    return run


def test_it_becomes_a_source_of_its_own_once_and_says_only_that_it_may_go_on(monkeypatch):
    _pages(monkeypatch, STEPS, AFTER)
    run = _run(SOURCE)
    C.follow_up(run, None, [1], "")
    got = C.follow_up(run, None, [1, 2], "")
    assert len(run.sources) == 2 and run.sources[0] == SOURCE and run.sources[1]["page_start"] == 41
    assert "[S1] starts under no clause number of its page, so it may go on from page 41: read [S2]" in C.told(got, [], [])


def test_a_page_already_given_or_not_readable_or_over_the_most_is_not_given(monkeypatch):
    _pages(monkeypatch, STEPS, AFTER)
    run = _run(SOURCE, {"document_id": "book", "page_start": 41, "text": STEPS})
    C.follow_up(run, None, [1], "")
    assert len(run.sources) == 2
    run = _run({**SOURCE, "document_id": "other"})
    C.follow_up(run, None, [1], "")
    assert len(run.sources) == 1
    run = _run(*({**SOURCE, "text": f"{SOURCE['text']} {i}"} for i in range(2)))
    run.followed.pages = C.MOST_PAGES_BEFORE
    C.follow_up(run, None, [1, 2], "")
    assert len(run.sources) == 2
