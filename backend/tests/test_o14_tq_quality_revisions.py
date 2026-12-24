"""TWO REVISIONS OF ONE CONTRACT PART, BOTH HELD (independent live read of 22 Dec 2026: a reply quoted a time limit from the OLDER revision
of the general conditions; the newer one held says otherwise). The newest is ranked first, an older one carries a plain "older
revision" mark, a reply citing it is flagged; stored facts only, and "revision not known" when they do not decide. Invented documents."""

from __future__ import annotations

import time

from app import db
from app import technical_queries as tq
from app import technical_query_revisions as R
from app import verified_passages
from tests.test_tq_g_feature_off import (  # noqa: F401 - helpers, fixture
    draft_ready,
    hold_contract,
    on,
    storage,
)


def _facts(doc: str, **columns) -> None:
    hold_contract(doc, f"{doc}.pdf")
    sets = ",".join(f"{k}=?" for k in columns)
    with db.connect() as conn:
        conn.execute(f"UPDATE document_classification SET {sets} WHERE document_id=?", (*columns.values(), doc))


def _standing(*ids: str) -> dict[str, str]:
    with db.connect() as conn:
        return R.standings(conn, set(ids))


def test_the_recorded_revision_decides_which_copy_is_newer():
    _facts("gc-old", document_number="ZQ-GC-001", revision="2")
    _facts("gc-new", document_number="ZQ-GC-001", revision="Rev. 3")
    _facts("other", document_number="ZQ-SPEC-009", revision="1")
    assert _standing("gc-old", "gc-new", "other") == {"gc-old": R.OLDER, "gc-new": R.NEWEST}  # a part held once has no standing


def test_one_part_by_its_title_without_revision_and_date_words_and_ordered_by_its_recorded_date():
    _facts("a", title="Invented General Conditions Rev 2 2026-11-16", document_date="2026-11-16")
    _facts("b", title="Invented General Conditions Rev 4 2026-12-02", document_date="2026-12-02")
    assert _standing("a", "b") == {"a": R.OLDER, "b": R.NEWEST}


def test_missing_facts_say_revision_not_known_never_a_guess():
    _facts("x1", document_number="ZQ-JS-100", revision="2")
    _facts("x2", document_number="ZQ-JS-100")  # no revision, no date: the order is not known
    assert _standing("x1", "x2") == {"x1": R.UNKNOWN, "x2": R.UNKNOWN}
    assert R.words(R.UNKNOWN) == "revision not known: another copy of this contract part is held"
    # a recorded replacement decides on its own
    with db.connect() as conn:
        conn.execute("UPDATE document_classification SET superseded_by='x1' WHERE document_id='x2'")
    assert _standing("x1", "x2") == {"x1": R.NEWEST, "x2": R.OLDER}


def test_the_older_revision_is_ranked_after_the_rest_and_marked():
    rows = [{"document_id": "gc-old", "n": 1}, {"document_id": "z", "n": 2}, {"document_id": "gc-new", "n": 3}]
    got = R.ranked(rows, {"gc-old": R.OLDER, "gc-new": R.NEWEST})
    assert [r["n"] for r in got] == [2, 3, 1]
    assert got[-1]["revision_words"] == "older revision: a newer revision of this contract part is held"
    assert got[0]["revision_words"] is None


def test_a_reply_citing_the_older_revision_is_flagged_and_one_citing_the_newer_is_not():
    passages = [{"revision_standing": R.NEWEST}, {"revision_standing": R.OLDER}, {"revision_standing": R.UNKNOWN}]
    marks = R.reply_marks(passages, [2])
    assert len(marks) == 1 and marks[0].startswith(R.MARK_START) and "OLDER revision" in marks[0] and "source 2" in marks[0]
    assert R.reply_marks(passages, [1]) == []
    assert "not known" in R.reply_marks(passages, [3])[0]
    # the system's reply marks carry it, and they are read back with the stored draft
    from app import technical_query_auto as auto

    out = auto.reply_marks({"answer": "Invented reply [S2].", "passages": passages, "cited": [2]}, None)
    assert any(m.startswith(R.MARK_START) for m in out)
    read_back = auto.stored_reply_marks({"model": "m", "unresolved_json": __import__("json").dumps(out)})
    assert [m for m in out if m.startswith(R.MARK_START)] == [m for m in read_back if m.startswith(R.MARK_START)] != []


def test_the_ai_reads_the_older_revision_mark_where_it_reads_the_source_s_place():
    _facts("gc-old", document_number="ZQ-GC-001", revision="2")
    evidence = [{"id": "e1", "document_id": "gc-old", "page_start": 3, "page_end": 3, "locator": "4.1 Invented time limit",
                 "exact_quote": "Invented notice within 14 days.", "revision_standing": R.OLDER, "revision_words": R.OLDER_WORDS}]  # fmt: skip
    with db.connect() as conn:
        hits = verified_passages.hits_from_evidence(conn, evidence)
    assert hits[0]["revision_note"] == R.OLDER_WORDS and hits[0]["revision_standing"] == R.OLDER
    from app.answer import _build_prompt

    prompt = _build_prompt("Invented question?", [{**hits[0], "filename": "gc-old.pdf"}])
    assert "4.1 Invented time limit; older revision: a newer revision of this contract part is held" in prompt


def test_the_query_lists_the_newest_first_and_marks_the_older_one(monkeypatch):
    item, _scope = draft_ready(monkeypatch, docs=("gc-old", "gc-new"))
    with db.connect() as conn:
        conn.execute("UPDATE document_classification SET document_number='ZQ-GC-001', revision='2' WHERE document_id='gc-old'")
        conn.execute("UPDATE document_classification SET document_number='ZQ-GC-001', revision='3' WHERE document_id='gc-new'")
        conn.execute("UPDATE query_evidence SET rank_score=5 WHERE document_id='gc-old'")  # the search scored the older one higher
        conn.execute("UPDATE query_evidence SET rank_score=1 WHERE document_id='gc-new'")
    got = tq.get(item["id"], "u1", True, False)
    assert [e["document_id"] for e in got["evidence"]] == ["gc-new", "gc-old"]
    assert got["evidence"][1]["revision_standing"] == R.OLDER and R.OLDER_WORDS in got["evidence"][1]["source_name"]
    assert got["evidence"][0]["revision_words"] is None
    # the draft's passages: the newer first, the older marked
    from app import technical_query_auto as auto

    passages = auto.draft_passages(got, frozenset({"gc-old", "gc-new"}), frozenset())
    assert [p["document_id"] for p in passages] == ["gc-new", "gc-old"]
    assert passages[1]["revision_words"] == R.OLDER_WORDS


def test_the_title_pattern_reads_long_runs_once():
    started = time.perf_counter()
    R._title_key(" " * 50_000 + "x")
    R._title_key("rev" + " " * 50_000 + "x")
    assert time.perf_counter() - started < 2.0


def _pages(doc: str, texts: list[str]) -> None:
    R._HELD.clear()
    with db.connect() as conn:
        conn.execute("DELETE FROM pages WHERE document_id=?", (doc,))
        for n, text in enumerate(texts, start=1):
            conn.execute("INSERT INTO pages (document_id, page_no, text, char_count, batch_no, needs_ocr) VALUES (?,?,?,?,0,0)", (doc, n, text, len(text)))


def _paper(rev: str | None, words: str, pages: int = 3, title: str = "SCHEDULE K") -> list[str]:
    head = f"{title}\nInvented contract" + (f"\nRev {rev}" if rev else "")
    return [f"{head}\n\n" + " ".join(f"{words}{n}x{i} is an invented word of the yard" for i in range(60)) for n in range(pages)]


def test_the_revision_printed_on_most_pages_decides_when_none_is_recorded():
    for doc, rev in (("k7", "07"), ("k8", "08"), ("k8b", "08")):
        hold_contract(doc, f"{doc}.pdf")
        _pages(doc, _paper(rev, "same"))
    assert _standing("k7", "k8", "k8b") == {"k7": R.OLDER, "k8": R.NEWEST, "k8b": R.NEWEST}
    with db.connect() as conn:
        assert R.older_copies(conn, {"k7", "k8"}) == {"k7"} and R.older_copies(conn, {"k7"}) == frozenset()
        assert R.older_copies(conn, {"k7", "k8"}, "What changed since Rev. 7 of the invented schedule?") == frozenset()


def test_the_same_revision_held_twice_is_no_question_of_revision():
    for doc in ("s1", "s2"):
        hold_contract(doc, f"{doc}.pdf")
        _pages(doc, _paper("04", "same"))
    assert _standing("s1", "s2") == {}


def test_a_recorded_date_that_says_otherwise_leaves_the_order_open_and_nothing_out():
    for doc, rev, date in (("j7", "07", "2026-05-01"), ("j8", "08", "2025-05-01")):
        _facts(doc, document_date=date)
        _pages(doc, _paper(rev, "same"))
    assert _standing("j7", "j8") == {"j7": R.UNKNOWN, "j8": R.UNKNOWN}
    with db.connect() as conn:
        assert R.older_copies(conn, {"j7", "j8"}) == frozenset()


def test_a_paper_that_only_shares_the_heading_or_prints_no_revision_is_never_older():
    for doc, texts in (("m8", _paper("08", "same")), ("att", _paper("02", "quite another paper ")), ("bare", _paper(None, "same"))):
        hold_contract(doc, f"{doc}.pdf")
        _pages(doc, texts)
    assert _standing("m8", "att") == {}
    assert R.OLDER not in _standing("m8", "bare").values()
    # a revision named once in the text is not the paper's own
    with db.connect() as conn:
        _pages("bare", [*_paper(None, "same")[:2], _paper("03", "same")[2]])
        assert R.printed_revision(conn, "bare") is None
    # too little text was read to compare: marked, never left out
    for doc, rev in (("thin", "1"), ("thin2", "2")):
        hold_contract(doc, f"{doc}.pdf")
        _pages(doc, [f"SCHEDULE W\nInvented contract\nRev {rev}"] * 2)
    with db.connect() as conn:
        assert R.standings(conn, {"thin", "thin2"}) == {"thin": R.OLDER, "thin2": R.NEWEST} and R.older_copies(conn, {"thin", "thin2"}) == frozenset()


def test_the_search_done_again_before_a_reply_changes_no_state_and_never_touches_an_engineers_own_reply(monkeypatch):
    from app import technical_query_app_draft as D

    item, _scope = draft_ready(monkeypatch, docs=("n1", "n2"))
    asked: list[str] = []

    def search(query_id, *_a, **kw):
        assert kw["keep_question"] is True
        asked.append(query_id)
        with db.connect() as conn:
            assert conn.execute("SELECT status FROM technical_queries WHERE id=?", (query_id,)).fetchone()[0] == "drafting"
        raise RuntimeError("invented failure")

    monkeypatch.setattr(tq, "prepare_evidence", search)
    caller = {"allowed": ["n1", "n2"], "user_id": "u1", "is_admin": True, "unrestricted": True}

    def state(model):
        with db.connect() as conn:
            conn.execute("DELETE FROM query_drafts")
            conn.execute("INSERT INTO query_drafts (id, query_id, version, answer, model, created_at) VALUES ('dr1', ?, 1, 'Invented.', ?, 'x')", (item["id"], model))
            conn.execute("UPDATE technical_queries SET status='awaiting_review', evidence_question='What applies?' WHERE id=?", (item["id"],))
        D._search_again(item["id"], caller)
        with db.connect() as conn:
            return conn.execute("SELECT status FROM technical_queries WHERE id=?", (item["id"],)).fetchone()[0]

    assert state(None) == "awaiting_review" and asked == []
    assert state("claude (invented)") == "awaiting_review" and asked == [item["id"]]
    # searched in the library held today: not again
    from app import technical_query_items as I

    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET evidence_search_version=?, evidence_library=?", (str(I.SEARCH_VERSION), I.library_stamp(conn)))
    assert state("claude (invented)") == "awaiting_review" and len(asked) == 1


def test_where_the_older_copy_reads_otherwise_the_engineer_confirms_which_revision_governs():
    for doc, rev, days in (("g7", "07", "175"), ("g8", "08", "90")):
        hold_contract(doc, f"{doc}.pdf")
        _pages(doc, [*_paper(rev, "same"), f"SCHEDULE K\nInvented contract\nRev {rev}\n2.2 The invented check is done within {days} days of the start of the yard."])
    said = {"document_id": "g8", "text": "2.2 The invented check is done within 90 days of the start of the yard."}
    same = {"document_id": "g8", "text": "same0x1 is an invented word of the yard same0x2 is an invented word of the yard"}
    with db.connect() as conn:
        marks = R.doubts(conn, [same, said], [1, 2], {"g7", "g8"})
        assert len(marks) == 1 and marks[0].startswith(R.MARK_START + "source 2 is from the newer copy") and "Confirm which revision" in marks[0]
        assert R.doubts(conn, [same, said], [1], {"g7", "g8"}) == [] == R.doubts(conn, [same, said], [2], {"g8"})


def _book(parent: str, *children: str, index: str = "CONTRACT INDEX") -> None:
    hold_contract(parent, f"{parent}.pdf")
    with db.connect() as conn:
        for n, (title, child) in enumerate([(index, None), ("A", None), ("B", None), ("C", None), *(("SCHEDULE K", c) for c in children)], start=1):
            conn.execute("INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, child_id) VALUES (?,?,?,?,?,?,?)",
                         (parent, n, n, n, "outline", title, child))  # fmt: skip


def test_the_copy_in_the_contract_book_is_no_doubt_and_a_higher_loose_number_does_not_beat_it():
    for doc, rev, days in (("b7", "07", "175"), ("b8", "08", "90")):
        hold_contract(doc, f"{doc}.pdf")
        _pages(doc, [*_paper(rev, "same"), f"SCHEDULE K\nInvented contract\nRev {rev}\n2.2 The invented check is done within {days} days of the start of the yard."])
    said = {"document_id": "b8", "text": "2.2 The invented check is done within 90 days of the start of the yard."}
    _book("merged", "b8", index="Invented drawings")
    with db.connect() as conn:
        assert R.in_the_book(conn, {"b7", "b8"}) == frozenset() and len(R.doubts(conn, [said], [1], {"b7", "b8"})) == 1
        conn.execute("UPDATE merged_pdf_parts SET title='Contract Index' WHERE part_no=1")
        assert R.in_the_book(conn, {"b7", "b8"}) == {"b8"} and R.doubts(conn, [said], [1], {"b7", "b8"}) == []
        assert _standing("b7", "b8") == {"b7": R.OLDER, "b8": R.NEWEST}
        conn.execute("UPDATE merged_pdf_parts SET child_id='b7' WHERE child_id='b8'")
        assert R.standings(conn, {"b7", "b8"}) == {"b7": R.UNKNOWN, "b8": R.UNKNOWN} and R.older_copies(conn, {"b7", "b8"}) == frozenset()


def test_chat_says_of_an_older_copy_what_it_is_and_neither_moves_nor_drops_it():
    from app import chat_claude_first
    from app.answer import _build_prompt as build_prompt

    _facts("s7", document_number="ZQ-SCH-007", revision="7")
    _facts("s8", document_number="ZQ-SCH-007", revision="8")
    every = frozenset({"s7", "s8"})
    R._OLD.clear()
    rows = [{"document_id": d, "filename": f"{d}.pdf", "page_start": 1, "page_end": 1, "text": "Notice within some days."} for d in ("s7", "s8")]
    with db.connect() as conn:
        got = R.told_older(conn, rows, every)
        assert [r["document_id"] for r in got] == ["s7", "s8"] and got[0]["revision_note"] == R.OLDER_WORDS and "revision_note" not in got[1]
        line = R.OLDER_CITED.format(names="s7.pdf")
        for result, said in (({"answer": "x [S1]"}, line), ({"answer": "x [S2]"}, None), ({"answer": "x", "cited": [1]}, line), ({"answer": "x"}, None),
                             ({"answer": "x", "answer_type": "extract"}, line), ({"answer": 'x [S1 "some days"]'}, line)):  # fmt: skip
            assert R.older_cited(conn, result, rows, every) == said
        assert R.told_older(conn, rows, frozenset({"s7"})) == rows  # the newer one may not be read: nothing is said of it
    assert R.OLDER_WORDS in build_prompt("How many days?", got).split("[S2]")[0]
    assert R.OLDER_WORDS in chat_claude_first._source_block(1, got[0]) and R.OLDER_WORDS not in chat_claude_first._source_block(2, got[1])


def test_copies_that_cannot_be_compared_are_given_as_before(monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("invented")

    R._OLD.clear()
    monkeypatch.setattr(R, "older_copies", broken)
    rows = [{"document_id": "s7", "filename": "s7.pdf"}]
    with db.connect() as conn:
        assert R.told_older(conn, rows, frozenset({"s7"})) is rows and R.older_cited(conn, {"answer": "x [S1]"}, rows, frozenset({"s7"})) is None


def test_two_papers_under_one_number_whose_texts_differ_are_not_two_revisions():
    _facts("n5", document_number="ZQ-CON-001", revision="5")
    _facts("n8", document_number="ZQ-CON-001", revision="8")
    with db.connect() as conn:
        for doc, word in (("n5", "lid"), ("n8", "door")):
            conn.execute("DELETE FROM pages WHERE document_id=?", (doc,))
            conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,needs_ocr,batch_no) VALUES (?,1,?,9000,0,1)", (doc, " ".join(f"{word}{i}" for i in range(2000))))
        R._READ.clear(), R._HELD.clear(), R._OLD.clear()
        rows = [{"document_id": "n5", "filename": "n5.pdf"}]
        assert R.told_older(conn, rows, frozenset({"n5", "n8"})) == rows
