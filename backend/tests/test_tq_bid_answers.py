"""COMPANY's answers to bidders on the query's subject reach the look-through from the start (invented words only)."""

from app import db
from app import technical_query_agent as TA
from app import technical_query_auto
from app import technical_query_bid_answers as B

from .test_tq_g_feature_off import storage  # noqa: F401 - the autouse database fixture
from .test_wp009_tq_agent import App, _doc, _finish, library  # noqa: F401 - the fixture


def _chunks(doc: str, pages: dict[int, list[str]]) -> None:
    with db.connect() as conn:
        n = 0
        for page, parts in pages.items():
            conn.execute("INSERT OR REPLACE INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)",
                         (doc, page, "\n".join(parts), 1))  # fmt: skip
            for text in parts:
                n += 1
                conn.execute("INSERT INTO chunks(id,document_id,filename,ordinal,page_start,page_end,text,token_count,content_hash,retrievable) "
                             "VALUES (?,?,?,?,?,?,?,1,?,1)", (f"{doc}-{n}", doc, doc, n, page, page, text, f"{doc}-{n}"))  # fmt: skip


def _entry(number: int, asked: str, answered: str) -> str:
    return f"{number}\nBidder query: {asked}\nCOMPANY response: {answered}"


FENCE = _entry(41, "May the orchard fence be built of willow up to the gate?", "No. Willow ends at the orchard corner, oak from there.")
GATE = _entry(43, "Is the hinge at the gate of brass?", "Brass hinges at the gate are confirmed.")
OTHER = [_entry(n, f"Is lamp type {n} blue?", "Lamps are green.") for n in range(1, 30)]


def _record(doc="spec"):
    # the record stands among other papers of one big file whose name does not say so
    _chunks(doc, {1: ["1 Orchard fence\nThe orchard fence is described in the drawing."], 2: OTHER[:15], 3: OTHER[15:], 4: [FENCE, GATE]})


def test_the_entries_on_the_subject_are_found_whatever_the_file_is_called(library):  # noqa: F811
    _record()
    with db.connect() as conn:
        got = B.nearest(conn, ["spec"], "Orchard fence", "", ["Can willow be used up to the gate?"])
    assert got[0]["text"] == FENCE and got[1]["text"] == GATE  # the one beside it on its page follows
    assert all(e["page_start"] != 1 for e in got) and len(got) <= B.MOST


def test_a_labelled_passage_of_the_record_is_an_entry_too(library):  # noqa: F811
    _record()
    with db.connect() as conn:
        conn.execute("UPDATE chunks SET retrievable=2")
    with db.connect() as conn:
        got = B.nearest(conn, ["spec"], "Orchard fence", "", ["Can willow be used up to the gate?"])
    assert got[0]["text"] == FENCE and got[1]["text"] == GATE  # the one beside it on its page follows
    assert all(e["page_start"] != 1 for e in got) and len(got) <= B.MOST


def test_a_long_record_whose_heading_stands_once_a_page_is_read_from_end_to_end(library):  # noqa: F811
    head = "No. Bidder query COMPANY response"
    lines = [f"{n} Is lamp type {n} blue? Lamps are green." for n in range(1, 25)]
    pages = {n: [head + "\n" + line] for n, line in enumerate(lines, 1)}
    pages[25] = ["41 May the orchard fence be of willow? Willow ends at the orchard corner."]  # its page repeats no heading
    _chunks("spec", {**pages, 1: [head + "\n1 General"]})
    with db.connect() as conn:
        got = B.nearest(conn, ["spec"], "Fence", "", ["Can willow be used at the orchard?"])
    assert got[0]["page_start"] == 25
    few = {n: ("Query and COMPANY response" if n == 40 else "plain words") for n in range(1, 90)}
    assert B.record_pages(list(few.items()), "Invented scope") == set()  # one labelled page alone is no record
    assert B.record_pages([*few.items(), (41, few[40])], "Invented scope") == {40, 41}


def test_the_reranker_reads_what_the_words_chose_once_for_each_wording(library, monkeypatch):  # noqa: F811
    _record()
    read = []

    def rerank(asked, passages):
        read.append((asked, len(passages)))
        return [(i, 1.0 if "hinge" in text else 0.0) for i, text in passages]

    monkeypatch.setattr("app.reranker.rerank", rerank)
    with db.connect() as conn:
        got = B.nearest(conn, ["spec"], "Orchard fence", "", ["May willow be used?", "Is an orchard gate asked for?"])
    assert got[0]["text"] in (FENCE, GATE) and GATE in [e["text"] for e in got[:2]]
    title = [n for asked, n in read if asked == "Orchard fence"]
    assert len(title) == 2 and title[1] < title[0] + 1 and {a for a, _n in read} == {
        "Orchard fence", "Orchard fence May willow be used?", "Orchard fence Is an orchard gate asked for?"}


def test_the_same_entry_in_two_files_is_given_once_and_each_request_has_its_turn(library):  # noqa: F811
    _record()
    _record("std")
    with db.connect() as conn:
        assert len(B.entries(conn, ["spec", "std"])) == len(OTHER) + 2
        got = B.nearest(conn, ["spec", "std"], "", "", ["Is lamp type 7 blue?", "willow fence"])
        assert B.nearest(conn, ["note"], "Orchard fence", "", ["willow"]) == [] == B.nearest(conn, [], "", "", ["willow"])
        assert B.nearest(conn, ["spec"], "", "", ["zebra"]) == []
    assert {e["text"] for e in got[:2]} == {OTHER[6], FENCE} and len(got) <= B.MOST


def _look(item, readable, app):
    _record()
    question = "Can the orchard fence be of willow up to the gate?"
    run = TA.Investigation(item["id"], question, allowed=readable, attachment_documents=frozenset(), user_id="u1", provider=app)
    return run, run.run([])


def test_they_are_sources_from_the_first_request_and_only_a_named_one_reaches_the_reply(library):  # noqa: F811
    item, readable = library
    end = [_finish([{"point": "Willow?", "sources": [1], "answered": True}])]
    app = App([end, end])
    run, result = _look(item, readable, app)
    assert run.bid_refs[0] == "S1" and "oak from there" in run.sources[0]["text"] and result.stopped == "finished"
    first = app.seen[0]["transcript"]
    assert "COMPANY'S ANSWERS TO THE BIDDERS" in first and "oak from there" in first
    assert result.bid_answers == frozenset(result.evidence_ids) and len(result.bid_answers) >= 2
    from app import technical_queries as tq

    now = tq.get(item["id"], "u1", False, True)
    unnamed = [e for e in now["evidence"] if e["id"] in result.bid_answers and e["id"] != result.evidence_ids[0]]
    assert [e["id"] for e in TA.draft_evidence(now, result, unnamed)] == [result.evidence_ids[0]]
    result.points = []  # the look-through ended before its points: nothing found is held back
    assert len(TA.draft_evidence(now, result, [])) == len(result.evidence_ids)


def test_a_second_writing_holds_them_back_too_and_one_the_app_finds_itself_is_kept(library):  # noqa: F811
    from app import technical_queries as tq

    item, readable = library
    end = [_finish([{"point": "Willow?", "sources": [1], "answered": True}])]
    _run, first = _look(item, readable, App([end, end]))
    kept = [e for e in tq.get(item["id"], "u1", False, True)["evidence"] if e["id"] in first.evidence_ids]
    chosen = {**kept[-1], "rank_score": 1.0}  # the evidence search scored this one: it stays a source
    for start, held in ((kept, set(first.evidence_ids)), ([*kept[:-1], chosen], set(first.evidence_ids) - {chosen["id"]})):
        run = TA.Investigation(item["id"], _run.question, allowed=readable, attachment_documents=frozenset(), user_id="u1", provider=App([end, end]))
        assert run.run(start).bid_answers == held
    again = App([[("search_library", {"query": "willow"})], end, end])
    run = TA.Investigation(item["id"], _run.question, allowed=readable, attachment_documents=frozenset(), user_id="u1", provider=again)
    B_hit = next(e for e in kept if "willow" in e["exact_quote"].lower())
    result = run.run([])
    assert result.bid_answers <= set(first.evidence_ids)
    with db.connect() as conn:
        run.add(conn, {"document_id": "spec", "page_start": 4, "page_end": 4, "text": FENCE})
    assert B_hit["id"] not in run.result.bid_answers and len(run.result.bid_answers) == len(first.evidence_ids) - 1


def test_a_record_that_cannot_be_read_never_stops_the_look_through(library, monkeypatch):  # noqa: F811
    item, readable = library
    monkeypatch.setattr(B, "nearest", lambda *a, **k: 1 / 0)
    run, result = _look(item, readable, App([[_finish([])], [_finish([])]]))
    assert run.bid_refs == () and result.bid_answers == frozenset() and result.stopped == "finished"
    assert technical_query_auto.items_of_question(run.question) == []


def test_a_record_the_person_may_not_read_is_never_given(library):  # noqa: F811
    item, readable = library
    app = App([[_finish([])], [_finish([])]])
    run, _ = _look(item, readable - {"spec"}, app)
    assert run.bid_refs == () and "willow ends" not in app.seen[0]["transcript"].lower()


def test_a_title_alone_is_its_own_wording_and_without_one_the_rare_words_are(library, monkeypatch):  # noqa: F811
    _record()
    asked = []
    monkeypatch.setattr("app.reranker.rerank", lambda a, passages: asked.append(a) or [])
    with db.connect() as conn:
        B.nearest(conn, ["spec"], "", "", ["Please say whether willow may be used at the hinge?"])
        assert set(asked[1].split()) >= {"willow", "hinge"} and "whether" not in asked[1]
        asked.clear()
        B.nearest(conn, ["spec"], "Orchard fence", "The lead", ["one?", "two?"])
    assert asked == ["Orchard fence The lead one?", "Orchard fence", "Orchard fence The lead two?", "Orchard fence"]


def test_the_writer_and_the_look_through_use_the_forms_own_item_numbers():
    from app import technical_query_agent, technical_query_reply_format

    writing = " ".join(technical_query_reply_format.WRITING.split())
    assert "name each item by the number its form gives it" in writing
    assert "Answer each request once, and where the numbers differ the form's count." in writing
    system = " ".join(technical_query_agent.SYSTEM.split())
    assert "Take the requests and their numbers from the contractor's own form" in system
    assert "Read the drawing's own notes too" in system


def test_the_session_that_opens_the_papers_gets_them_too_and_they_prove_no_number(library, monkeypatch):  # noqa: F811
    """25 Dec 2026: 14 of 41 approved answers rest on a bid answer, and the session wrote twice that none was found."""
    from app import claude_approved
    from app import technical_query_direct as D

    from .test_tq_direct import PLAN, TESTED, draft, letter, played

    item, readable = library
    _record()
    monkeypatch.setattr(technical_query_auto, "items_of_question", lambda question: ["Can the orchard fence be of willow?"])
    seen: list = []
    made = draft(item, readable, played(letter([PLAN, TESTED], evaluation="Use 41 pieces of oak [S1]."), seen=seen))
    task = seen[0]["task"]
    assert "document_id spec, page 4: 41 Bidder query" in task and "oak from there" in task and D.BID_ANSWERS.split("{")[0] in task
    assert any("41" in line and "stand on no page" in line for line in made["unresolved"])  # beside the task: no proof of a number
    # a paper the gate keeps back is not shown, and a fault never costs the reply
    monkeypatch.setattr(claude_approved, "refusal", lambda: ("blocked", "invented") if "spec" in claude_approved.carried() else None)
    gate = D._Gate(item["id"], "u1")
    assert D.bid_answers(item, "x", frozenset(readable), gate, frozenset(readable)) == "" and "spec" not in gate.given
    assert D.bid_answers(item, "x", frozenset(readable), gate, frozenset({"std"})) == ""  # the session cannot open it
    monkeypatch.setattr(B, "nearest", lambda *a: 1 / 0)
    assert D.bid_answers(item, "x", frozenset(readable), gate, frozenset(readable)) == D.BID_NOT_SEARCHED


def test_a_paper_is_searched_for_its_record_once_and_again_when_it_is_read_in_anew(library, monkeypatch):  # noqa: F811
    _record()
    looked, real = [], B.record_pages
    monkeypatch.setattr(B, "_SEEN", {})
    monkeypatch.setattr(B, "record_pages", lambda pages, title: looked.append(title) or real(pages, title))
    with db.connect() as conn:
        first = B.entries(conn, ["spec", "std"])
        assert first and B.entries(conn, ["spec", "std"]) == first and len(looked) == 2
        assert B.entries(conn, ["std"]) == [] and len(looked) == 2  # what one person may read never brings another paper in
        conn.execute("UPDATE pages SET rowid = rowid + 1000 WHERE document_id='spec'")
        assert B.entries(conn, ["spec", "std"]) == first and len(looked) == 3


def test_a_scanned_record_is_read_from_its_recognised_words(library):  # noqa: F811
    with db.connect() as conn:
        for n in (2, 3):
            conn.execute("INSERT OR REPLACE INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('spec',?,'',0,0)", (n,))
            conn.execute("INSERT INTO page_ocr (document_id, page_no, text, char_count, engine, model, dpi, mean_conf, low_conf_boxes, box_count, seconds, recognised_at, batch_no) "
                         "VALUES ('spec', ?, ?, 90, 'e', 'm', 300, 0.9, 0, 1, 1, 'x', 0)", (n, FENCE if n == 2 else GATE))  # fmt: skip
    with db.connect() as conn:
        B._SEEN.clear()
        assert B.records_of(conn, ["spec"])["spec"][1] == {2, 3}


def test_a_search_that_failed_is_said_and_never_taken_for_none_found(library, monkeypatch):  # noqa: F811
    from app import technical_query_direct as D

    from .test_tq_direct import PLAN, TESTED, draft, letter, played

    monkeypatch.setattr(B, "nearest", lambda *a: 1 / 0)
    run = played(letter([PLAN, TESTED]))
    seen = []

    def listen(system, task, reader, **kw):
        seen.append(task)
        return run(system, task, reader, **kw)

    answer = draft(*library, listen)["result"]["answer"]
    assert D.BID_NOT_SEARCHED in seen[0] and "could not search COMPANY's written bid answers" in answer.split("Notes")[-1]


def test_only_the_passages_of_papers_with_bid_answers_are_read(library):  # noqa: F811
    _record()
    asked: list[str] = []
    with db.connect() as conn:
        conn.set_trace_callback(asked.append)
        found = B.entries(conn, ["spec", "std"])
        conn.set_trace_callback(None)
    chunks = [q for q in asked if "FROM chunks" in q]
    assert found and len(chunks) == 1 and "'spec'" in chunks[0] and "'std'" not in chunks[0]
