"""A source that starts in the second half of something is given the end of the page before it, as a source by itself. Invented text only."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from app import technical_query_cited as TC
from app import technical_query_complete as C
from tests.test_wp009_tq_agent import library, storage  # noqa: F401 - fixtures

HEAD = "Invented Book of Lids\nRevision 2\n"
STEPS = (HEAD + "4.2 Coats\nSheds of the yard are painted twice.\n4.3.1 The rate for a late lid is paid in steps.\n4.3.1.1 The first step is one coin for every day of delay.\n"
         "4.3.1.2 The second step is two coins for every day of delay.\n4.3.1.3 The third step is paid as follows.\n41")
AFTER = HEAD + "For every further day of delay three coins are paid, up to ninety coins in all.\n4.4 Other Lids\nOther lids are free of charge in the yard."
SOURCE = {"document_id": "book", "page_start": 42, "text": "For every further day of delay three coins are paid, up to ninety coins in all."}


def _pages(monkeypatch, before: str, after: str) -> None:
    monkeypatch.setattr(TC, "_part_pages", lambda _conn, _doc, *_pages: [(40, "4.1 First page of lids and sheds."), (41, before), (42, after)])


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
    run = _run(*({**SOURCE, "text": f"{SOURCE['text']}{' ' * i}"} for i in range(2)))
    run.followed.pages = C.MOST_PAGES_BEFORE
    C.follow_up(run, None, [1, 2], "")
    assert len(run.sources) == 2


@pytest.mark.parametrize("own_first", [True, False])
def test_another_source_of_the_same_page_does_not_hide_the_need(monkeypatch, own_first):
    _pages(monkeypatch, STEPS, AFTER)
    other = {**SOURCE, "text": "4.4 Other Lids Other lids are free of charge in the yard."}
    run = _run(*([other, SOURCE] if own_first else [SOURCE, other]))
    C.follow_up(run, None, [1, 2], "")
    assert [s["page_start"] for s in run.sources] == [42, 42, 41]


def test_a_failure_here_keeps_what_was_found_and_a_stop_is_heard(monkeypatch):
    def broken(*_args):
        raise RuntimeError("invented")

    monkeypatch.setattr(TC, "_part_pages", broken)
    run = _run(SOURCE)
    run.followed.found.append(("invented finding", ["S1"]))
    assert C.follow_up(run, None, [1], "").found == [("invented finding", ["S1"])]
    _pages(monkeypatch, STEPS, AFTER)
    run = _run(SOURCE)
    run._over = lambda _cancel: "cancelled"
    C.follow_up(run, None, [1], "")
    assert len(run.sources) == 1


def test_a_page_read_as_one_line_gives_its_end(monkeypatch):
    _pages(monkeypatch, "4.3 Rates of the late lids. " + "Invented words about lids. " * 400 + "The last words.", AFTER)
    text = TC.page_before(None, SOURCE)["text"]
    assert len(text) <= TC.MOST_BEFORE and text.endswith("The last words.")


def test_through_the_real_store_the_text_stands_on_that_one_page(library):  # noqa: F811 - the fixture
    from app import db, technical_query_agent, technical_query_auto

    item, _ = library
    pages = [(41, STEPS), (42, AFTER)]
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) VALUES ('book','book.pdf',?,1,'book','ready','x',2)", ("b" * 64,))
        conn.executemany("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('book',?,?,?,0)", [(n, t, len(t)) for n, t in pages])
        conn.execute("INSERT INTO document_classification(document_id,document_role,document_number,suggested_by) VALUES ('book','CONTRACT_DOCUMENT','INV-9','rules')")
    run = technical_query_agent.Investigation(item["id"], technical_query_auto.working(item)[0], allowed=frozenset({"book"}),
                                              attachment_documents=frozenset(), user_id="u1", provider=None)  # fmt: skip
    run.result, run.cancel, run.deadline = run.new_result(), threading.Event(), run.clock() + 60
    with db.connect() as conn:
        assert run.add(conn, {**SOURCE, "page_end": 42}) == "S1"
        C.follow_up(run, conn, [1], "")
        row = dict(conn.execute("SELECT page_start, page_end, exact_quote FROM query_evidence WHERE id=?", (run.sources[1]["evidence_id"],)).fetchone())
    assert (row["page_start"], row["page_end"], run.sources[1]["page_end"]) == (41, 41, 41)
    assert " ".join(row["exact_quote"].split()) in " ".join(STEPS.split()) and "further day" not in run.sources[1]["text"]
