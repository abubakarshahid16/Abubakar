"""The other papers on the list shown before the start, given to the focused review's AI steps (`aim_review.listed_papers`,
AIM_LISTED_PAPERS_ENABLED). Invented papers, numbers and words only (an XW pump datasheet ZQ-100 and its specification ZQ-SPEC-1);
a fake model with scripted answers; no paid call, no socket."""

from __future__ import annotations

import json
import re

import pytest

from app import (
    aim_review,
    aim_review_store,
    aim_review_view,
    claude_approved,
    review_shown,
)
from app.aim_review import engine as E
from app.aim_review import focused as FOC
from app.aim_review import focused_items as FI
from app.aim_review import library as L
from app.aim_review import listed_papers as LP
from app.config import settings
from tests.test_aim_method_helpers import (
    BOOK_A,
    BOOK_B,
    MemoryStore,
    _doc,
    _hex,
    open_aim_db,
)

DS = "doc_zq100_ds"  # the paper under review: an invented XW pump datasheet
SPEC = "doc_zq_spec1"  # its invented specification, on the list
CALC = "doc_zq_calc9"  # an invented calculation, held but NEVER on the list
HELD_BACK = "doc_zq_note7"  # an invented supporting note on the list that the owner's block file holds
EMPTY = "doc_zq_blank3"  # an invented paper on the list with no stored page text
BOOKS = frozenset({BOOK_A, BOOK_B})

Q_DS = "Design pressure of pump ZQ-100: 16 bar gauge"
Q_SPEC = "The design pressure of every XW pump shall be at least 20 bar gauge."
DS_PAGES = {
    1: "XW PUMP DATA SHEET ZQ-100\nTag: ZQ-100\nRated flow of pump ZQ-100: 50 m3/h\n"
    + Q_DS
    + "\n",
    2: "Casing material of pump ZQ-100: cast iron\nNoise level of pump ZQ-100: to be advised by the vendor later\n",
}
SPEC_PAGES = {
    1: "SPECIFICATION ZQ-SPEC-1 FOR XW PUMPS\n1 Scope\nThis specification covers the invented XW pumps of the project.\n",
    2: "4 Design\n4.1 "
    + Q_SPEC
    + "\n4.2 The casing material of every XW pump shall be carbon steel.\n",
}
CALC_WORDS = "INVENTED HYDRAULIC CALCULATION ZQ-CALC-9 never on the list"
NOTE_WORDS = "INVENTED SUPPORTING NOTE ZQ-NOTE-7 held back by the owner"


@pytest.fixture
def world(tmp_path, monkeypatch):
    gen = open_aim_db(tmp_path, monkeypatch)
    conn = next(gen)
    monkeypatch.setattr(settings, "aim_focused_review_enabled", True, raising=False)
    monkeypatch.setattr(settings, "aim_listed_papers_enabled", True, raising=False)
    with conn:
        _doc(conn, DS, "zq-100-datasheet.pdf", "CONTRACTOR_SUBMITTAL", DS_PAGES)
        _doc(conn, SPEC, "zq-spec-1.pdf", "SPECIFICATION", SPEC_PAGES)
        _doc(
            conn,
            CALC,
            "zq-calc-9.pdf",
            "CONTRACTOR_SUBMITTAL",
            {1: CALC_WORDS + " pump ZQ-100 design pressure 25 bar\n"},
        )
        _doc(
            conn,
            HELD_BACK,
            "zq-note-7.pdf",
            "SUPPORTING_DOCUMENT",
            {1: NOTE_WORDS + " pump ZQ-100\n"},
        )
        _doc(conn, EMPTY, "zq-blank-3.pdf", "SUPPORTING_DOCUMENT", {})
        conn.execute(
            "UPDATE document_classification SET equipment_tags = ? WHERE document_id = ?",
            (json.dumps(["ZQ-100"]), DS),
        )
    yield conn
    try:
        next(gen)
    except StopIteration:
        pass


def _shown(conn, run_id: str, ids) -> None:
    review_shown.ensure_schema(conn)
    with conn:
        review_shown.record_in(conn, run_id, [DS, *sorted(ids)], "2026-12-07T00:00:00Z")


def _c(severity, finding, page, quote, other=None, numbers=None):
    out = {"severity": severity, "finding": finding, "field": "design pressure", "page": page, "quote": quote,
           "basis": {"type": "engineering knowledge"}, "action": "Revise the entry.", "numbers": numbers}  # fmt: skip
    return {**out, "other": other} if other is not None else out


WRITER = [
    _c(
        "must fix",
        "The design pressure is below the minimum the specification sets.",
        1,
        Q_DS,
        {"paper": "O1", "page": 2, "quote": Q_SPEC},
        {
            "paper_value": "16",
            "paper_unit": "bar",
            "operator": ">=",
            "rule_value": "20",
            "rule_unit": "bar",
        },
    ),
    _c(
        "should fix",
        "The casing material differs from the specification.",
        2,
        "Casing material of pump ZQ-100: cast iron",
        {
            "paper": "O1",
            "page": 2,
            "quote": "The casing shall be made of an invented alloy nobody printed.",
        },
    ),
    _c(
        "clarification",
        "Please state the noise level.",
        2,
        "Noise level of pump ZQ-100: to be advised by the vendor later",
        {"paper": "O9", "page": 1, "quote": "anything"},
    ),
]


def _model(writer=None):
    answers = {
        FOC.STEP_WRITE: {"comments": writer if writer is not None else WRITER},
        FOC.STEP_CHECK: {"add": [], "challenge": []},
    }
    return E.FakeModel(kind="datasheet", subject_key="test_item", answers=answers)


def _run(conn, run_id: str, allowed, model=None):
    model = model or _model()
    r = aim_review.run(conn, run_id=run_id, paper_id=DS, allowed_books=frozenset(allowed), store=MemoryStore(), max_usd=5.0,
                       model=model)  # fmt: skip
    return r, model


def _calls(model, step):
    return [c for c in model.asked if c["step"] == step]


def _ai(r):
    return {
        ln["item_id"]: ln for ln in r.lines if re.match(r"^[WE]\d{3}$", ln["item_id"])
    }


def _row(r, doc_id):
    rows = [x for x in r.listed_papers if x["id"] == doc_id]
    assert len(rows) == 1, r.listed_papers
    return rows[0]


def _everything_sent(model) -> str:
    return "\n".join(c["prompt"] + c["cached_text"] for c in model.asked)


# ------------------------------------------------------------------ a listed paper is used and cited


def test_a_listed_specification_is_given_to_the_writer_and_the_checking_engineer(world):
    _shown(world, "run_lp_1", BOOKS | {SPEC})
    r, model = _run(world, "run_lp_1", BOOKS | {SPEC})
    assert r.status == "done", r.stop_reason
    for step in (FOC.STEP_WRITE, FOC.STEP_CHECK):
        (call,) = _calls(model, step)
        assert (
            Q_SPEC in call["cached_text"]
            and "OTHER PAPERS ON THE LIST SHOWN BEFORE THE START" in call["cached_text"]
            and Q_SPEC not in call["prompt"]  # in the cached part, after the paper
        )
        assert (
            SPEC in call["carries"]
        )  # declared: the send gate is asked again at send time
    row = _row(r, SPEC)
    assert (
        row["status"] == LP.USED and row["pages_given"] == 2 and row["pages_held"] == 2
    )


def test_a_comment_resting_on_it_cites_the_paper_page_and_a_quote_code_found(world):
    _shown(world, "run_lp_2", BOOKS | {SPEC})
    r, _m = _run(world, "run_lp_2", BOOKS | {SPEC})
    w1 = _ai(r)["W001"]
    assert f'page 2: "{Q_SPEC}"' in w1["comment"] and "zq-spec-1" in w1["comment"]
    assert (
        w1["quote"] == Q_DS and w1["page"] == 1
    )  # the paper's own quote and page stay the paper's
    assert w1["code_note"].startswith(LP.NOTE_VERIFIED)
    assert (
        "compared by code (fail)" in w1["code_note"]
    )  # 16 bar against at least 20 bar: code's note, never a label
    assert w1["label"] == "AI opinion"
    assert SPEC in {b["id"] for b in json.loads(w1["named_books_json"])}
    assert _row(r, SPEC)["comments"] == 1 and _row(r, SPEC)["quotes_not_found"] == 1


def test_a_quote_code_cannot_find_on_the_listed_paper_is_never_cited(world):
    _shown(world, "run_lp_3", BOOKS | {SPEC})
    r, _m = _run(world, "run_lp_3", BOOKS | {SPEC})
    w2 = _ai(r)["W002"]
    assert (
        "invented alloy" not in w2["comment"] and "Compared with" not in w2["comment"]
    )
    assert w2["code_note"].startswith(LP.NOTE_NOT_FOUND)
    w3 = _ai(r)[
        "W003"
    ]  # an alias this review never gave: said, not cited, no paper named
    assert (
        w3["code_note"].startswith(LP.NOTE_UNKNOWN)
        and "Compared with" not in w3["comment"]
    )


# ------------------------------------------------------------------ refused, blocked, unreadable: not sent, said


def test_a_blocked_listed_paper_is_never_sent_and_is_said(world):
    claude_approved.block_file_path().write_text(
        json.dumps({"blocked_sha256": [_hex(HELD_BACK)]}), encoding="utf-8"
    )
    _shown(world, "run_lp_4", BOOKS | {SPEC, HELD_BACK})
    r, model = _run(world, "run_lp_4", BOOKS | {SPEC, HELD_BACK})
    assert r.status == "done", r.stop_reason
    assert NOTE_WORDS not in _everything_sent(model)
    assert not any(HELD_BACK in c["carries"] for c in model.asked)
    row = _row(r, HELD_BACK)
    assert (
        row["status"] == LP.NOT_USED
        and "privacy check did not allow" in row["reason"]
        and row["code"]
        and row["pages_given"] == 0
    )
    assert _row(r, SPEC)["status"] == LP.USED  # the others still go


def test_a_listed_contract_without_consent_is_refused_and_said(world):
    with world:
        world.execute(
            "UPDATE document_classification SET document_role = 'CONTRACT_DOCUMENT' WHERE document_id = ?",
            (HELD_BACK,),
        )
    _shown(world, "run_lp_5", BOOKS | {HELD_BACK})  # Automatic: no consent record
    r, model = _run(world, "run_lp_5", BOOKS | {HELD_BACK})
    assert NOTE_WORDS not in _everything_sent(model)
    assert (
        _row(r, HELD_BACK)["status"] == LP.NOT_USED
        and "privacy check did not allow" in _row(r, HELD_BACK)["reason"]
    )


def test_a_listed_paper_with_no_page_text_is_said_not_dropped(world):
    _shown(world, "run_lp_6", BOOKS | {SPEC, EMPTY})
    r, _m = _run(world, "run_lp_6", BOOKS | {SPEC, EMPTY})
    row = _row(r, EMPTY)
    assert row["status"] == LP.NOT_USED and row["reason"] == LP.NO_TEXT


def test_the_judge_path_says_every_listed_paper_was_not_used(world, monkeypatch):
    monkeypatch.setattr(settings, "aim_focused_review_enabled", False, raising=False)
    _shown(world, "run_lp_7", BOOKS | {SPEC})
    r, model = _run(world, "run_lp_7", BOOKS | {SPEC})
    assert Q_SPEC not in "\n".join(
        c["prompt"] for c in model.asked if c["step"] == "aim_judge"
    )
    assert (
        _row(r, SPEC)["status"] == LP.NOT_USED
        and _row(r, SPEC)["reason"] == LP.JUDGE_PATH
        and "older method" in LP.JUDGE_PATH
        and "AIM_FOCUSED" not in LP.JUDGE_PATH
        and _row(r, SPEC)["code"] == LP.JUDGE_PATH_CODE
    )


# ------------------------------------------------------------------ an unlisted paper is never read


def test_an_unlisted_paper_is_never_read_sent_or_named(world, monkeypatch):
    read: list[str] = []
    real = L.BookText.pages

    def spy(self, doc):
        read.append(str(doc))
        return real(self, doc)

    monkeypatch.setattr(L.BookText, "pages", spy)
    _shown(world, "run_lp_8", BOOKS | {SPEC})
    r, model = _run(world, "run_lp_8", BOOKS | {SPEC})
    assert (
        CALC not in read
    )  # never opened by this step (nor by any other step of the run)
    assert CALC_WORDS not in _everything_sent(model)
    assert not any(CALC in c["carries"] for c in model.asked)
    assert CALC not in {x["id"] for x in r.listed_papers}


def test_rule_books_are_not_listed_papers(world):
    found = [d for d, _e in LP.listed_ids(world, DS, BOOKS | {SPEC, DS})]
    assert (
        found == [SPEC]
    )  # the paper itself and the rule books (they reach the AI through the checklist) are not


# ------------------------------------------------------------------ the way back


def test_switch_off_reads_nothing_says_nothing_and_stores_nothing(world, monkeypatch):
    monkeypatch.setattr(settings, "aim_listed_papers_enabled", False, raising=False)
    called = []
    monkeypatch.setattr(LP, "pick", lambda *a, **k: called.append(1) or {})
    _shown(world, "run_lp_9", BOOKS | {SPEC})
    r, model = _run(world, "run_lp_9", BOOKS | {SPEC})
    assert not called and r.listed_papers == []
    assert "OTHER PAPERS ON THE LIST" not in _everything_sent(
        model
    ) and Q_SPEC not in _everything_sent(model)
    assert not any(
        SPEC in c["carries"]
        for c in model.asked
        if c["step"] in (FOC.STEP_WRITE, FOC.STEP_CHECK)
    )
    assert all("Compared with" not in ln["comment"] for ln in r.lines)


def test_switch_off_prompts_equal_a_run_with_nothing_listed(world, monkeypatch):
    """Off, the writer's and checking engineer's prompts are those of a run whose list holds no other paper (the template's new
    slot is empty): byte for byte."""
    monkeypatch.setattr(settings, "aim_listed_papers_enabled", False, raising=False)
    _r1, m1 = _run(world, "run_lp_10a", BOOKS | {SPEC}, _model(WRITER[:1]))
    monkeypatch.setattr(settings, "aim_listed_papers_enabled", True, raising=False)
    _r2, m2 = _run(world, "run_lp_10b", BOOKS, _model(WRITER[:1]))
    for step in (FOC.STEP_WRITE, FOC.STEP_CHECK):
        assert [(c["prompt"], c["cached_text"]) for c in _calls(m1, step)] == [
            (c["prompt"], c["cached_text"]) for c in _calls(m2, step)
        ]


# ------------------------------------------------------------------ pages, the store and the page


def test_pick_gives_the_pages_naming_the_tag_first_within_the_size():
    pages = {1: "x" * 500, 2: "y" * 500, 3: "Tag ZQ-100 " + "z" * 489, 4: "w" * 500}
    got = LP.pick(pages, ["ZQ-100"], set(), 1_000)
    assert sorted(got) == [3, 4]  # the page naming the tag and the page after it
    assert (
        LP.pick(pages, ["ZQ-100"], set(), 10_000) == pages
    )  # a paper that fits is given whole


def test_the_record_is_stored_and_the_page_says_how_many_were_used(world):
    claude_approved.block_file_path().write_text(
        json.dumps({"blocked_sha256": [_hex(HELD_BACK)]}), encoding="utf-8"
    )
    _shown(world, "run_lp_11", BOOKS | {SPEC, HELD_BACK})
    r, _m = _run(world, "run_lp_11", BOOKS | {SPEC, HELD_BACK})
    got = LP.summary(r.listed_papers)
    assert got["listed"] == 2 and got["used"] == 1 and got["cited"] == 1
    assert "1 of 2 was given to the reviewer" in got["sentence"]
    assert LP.used_ids(r.listed_papers) == [SPEC]


def test_a_viewer_who_may_not_open_the_listed_paper_never_sees_its_name_or_words(world):
    _shown(world, "run_lp_12", BOOKS | {SPEC})
    r, _m = _run(world, "run_lp_12", BOOKS | {SPEC})
    row = {
        **_ai(r)["W001"],
        "shown_label": "AI opinion",
        "named_books": json.loads(_ai(r)["W001"]["named_books_json"]),
    }
    shown = json.dumps(aim_review_view.line_view(row, 1, hidden=True))
    assert (
        Q_SPEC not in shown and "zq-spec-1" not in shown and LP.HIDDEN_COMMENT in shown
    )


def test_the_page_names_a_listed_paper_only_to_a_viewer_who_may_open_it(world):
    class Scope:
        def may_read(self, doc_id):
            return doc_id != SPEC

    record = [
        {
            "id": SPEC,
            "name": "ZQ-SPEC-1",
            "status": LP.USED,
            "reason": "",
            "pages_given": 2,
            "pages_held": 2,
            "comments": 1,
        }
    ]
    got = LP.view_of(world, {"listed_papers": record}, Scope())
    assert got["used"] == 1 and got["papers"][0]["name"] == LP.HIDDEN_PAPER_WORDS
    assert got["papers"][0]["title"] is None
    assert LP.view_of(world, {"listed_papers": None}, None) is None


def test_the_stored_run_serves_the_count_and_completeness_still_holds(world):
    import dataclasses

    from app import access, aim_review_completeness

    _shown(world, "run_lp_13", BOOKS | {SPEC})
    r, _m = _run(world, "run_lp_13", BOOKS | {SPEC})
    now = "2026-12-07T10:00:00Z"
    world.execute("INSERT INTO review_runs (id, submittal_document_id, status, created_at, updated_at, started_at) VALUES (?,?,?,?,?,?)",
                  ("run_lp_13", DS, "completed", now, now, now))  # fmt: skip
    aim_review_store.start_run(world, "run_lp_13", DS, now)
    aim_review_store.finish_run(world, "run_lp_13", dataclasses.asdict(r), now)
    run = aim_review_store.run(world, "run_lp_13")
    assert run["listed_papers"] == r.listed_papers and SPEC in json.dumps(
        run["listed_papers"]
    )
    view = aim_review_view.served(world, DS, access.unrestricted_scope(), "run_lp_13")
    assert view["listed_papers"]["used"] == 1 and view["listed_papers"]["listed"] == 1
    assert (
        view["documents_listed"]["used"] >= 1
    )  # the listed paper given to the reviewer counts as used
    rep = aim_review_completeness.verify("run_lp_13", access.unrestricted_scope())
    assert rep["ok"], rep


def test_a_run_with_the_switch_off_stores_no_record(world, monkeypatch):
    import dataclasses

    monkeypatch.setattr(settings, "aim_listed_papers_enabled", False, raising=False)
    r, _m = _run(world, "run_lp_14", BOOKS | {SPEC})
    now = "2026-12-07T10:00:00Z"
    aim_review_store.start_run(world, "run_lp_14", DS, now)
    aim_review_store.finish_run(world, "run_lp_14", dataclasses.asdict(r), now)
    row = world.execute(
        f"SELECT listed_papers_json FROM {aim_review_store.RUNS} WHERE run_id = ?",
        ("run_lp_14",),
    ).fetchone()
    assert row[0] is None


# ------------------------------------------------------------------ review of #2213 (S1 to S5)


def test_s1_a_listed_paper_is_never_counted_as_a_rule_book(world):
    _shown(world, "run_lp_s1", BOOKS | {SPEC})
    r, model = _run(world, "run_lp_s1", BOOKS | {SPEC})
    assert any(SPEC in c["carries"] for c in model.asked)  # it was carried...
    assert (
        SPEC not in r.books and SPEC not in r.book_why
    )  # ...but it is no rule book of the run
    assert _row(r, SPEC)["status"] == LP.USED


def test_s2_every_request_that_carries_the_papers_is_counted_as_sent(world):
    _shown(world, "run_lp_s2", BOOKS | {SPEC})
    r, model = _run(world, "run_lp_s2", BOOKS | {SPEC})
    carrying = [c for c in model.asked if Q_SPEC in c["cached_text"]]
    # the checking engineer here reports no checklist item, so the items are asked once more (`focused_items`): it carries them too
    assert {c["step"] for c in carrying} == {
        FOC.STEP_WRITE,
        FOC.STEP_CHECK,
        FI.STEP_SWEEP,
    }
    assert not any(
        Q_SPEC in c["prompt"] for c in model.asked
    )  # only in the cached part
    row = _row(r, SPEC)
    given = sum(len(t) for t in SPEC_PAGES.values())
    assert row["requests"] == len(carrying) == 3
    assert row["chars_sent"] == given * len(carrying)
    got = LP.summary(r.listed_papers)
    assert got["requests"] == 3 and "went with 3 requests" in got["sentence"]


def test_s3_no_page_text_of_a_listed_paper_is_logged(world, caplog):
    import logging

    caplog.set_level(logging.DEBUG)
    _shown(world, "run_lp_s3", BOOKS | {SPEC})
    _run(world, "run_lp_s3", BOOKS | {SPEC})
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "listed papers" in logged  # the step logs its counts...
    for words in (Q_SPEC, "SPECIFICATION ZQ-SPEC-1", "carbon steel", "zq-spec-1"):
        assert words not in logged  # ...never a page's text or a name


def test_s4_a_quote_found_only_loosely_on_the_local_model_is_never_cited(monkeypatch):
    from app.aim_review import budget, verify

    monkeypatch.setattr(budget, "is_local", lambda: True)
    loose = Q_SPEC.replace(
        "pump shall", "pump, shall"
    )  # the AI's wording: a comma the page does not print
    pages = {2: SPEC_PAGES[2]}
    assert (
        verify.find_page(loose, pages, 2) == 2
    )  # the local model's loose match would take it
    paper = LP.Paper(alias="O1", doc_id=SPEC, name="ZQ-SPEC-1", pages=pages, held=2)
    listed = LP.Listed(papers=[paper])
    line = {"comment": "Below the specification.", "code": "", "quote": Q_DS}
    LP.cite(line, {"paper": "O1", "page": 2, "quote": loose}, listed)
    assert "Compared with" not in line["comment"] and line["code"].startswith(
        LP.NOTE_NOT_FOUND
    )
    LP.cite(
        line, {"paper": "O1", "page": 2, "quote": Q_SPEC}, listed
    )  # word for word: cited
    assert f'"{Q_SPEC}"' in line["comment"]


def test_s5_switch_off_keeps_the_page_and_the_tag_check_words_as_before(
    world, monkeypatch
):
    import dataclasses

    from app import access, tag_cross

    tag_line = {"code_note": f"{tag_cross.NOTE}: X1"}
    assert (
        LP.hidden_comment(tag_line) == tag_cross.HIDDEN_COMMENT
    )  # the check by tag's words, unchanged
    assert "names the same tag" in tag_cross.HIDDEN_COMMENT
    monkeypatch.setattr(settings, "aim_listed_papers_enabled", False, raising=False)
    r, _m = _run(world, "run_lp_s5", BOOKS | {SPEC})
    now = "2026-12-07T10:00:00Z"
    world.execute("INSERT INTO review_runs (id, submittal_document_id, status, created_at, updated_at, started_at) VALUES (?,?,?,?,?,?)",
                  ("run_lp_s5", DS, "completed", now, now, now))  # fmt: skip
    aim_review_store.start_run(world, "run_lp_s5", DS, now)
    aim_review_store.finish_run(world, "run_lp_s5", dataclasses.asdict(r), now)
    view = aim_review_view.served(world, DS, access.unrestricted_scope(), "run_lp_s5")
    assert "listed_papers" not in view


# ------------------------------------------------------------------ follow-ups of the first review (7 Dec 2026)


def test_f1_a_comment_bar_line_citing_a_listed_paper_still_gets_the_word_for_word_quote_check(
    world, monkeypatch
):
    monkeypatch.setattr(settings, "aim_comment_bar_enabled", True, raising=False)
    bar = "checklist item, no defect found"
    fake = "The casing shall be made of an invented alloy nobody printed."
    real = Q_SPEC
    writer = [
        {**_c("should fix", "Add a provision for casing checks.", 2, "Casing material of pump ZQ-100: cast iron",
              {"paper": "O1", "page": 2, "quote": fake}), "bar": bar},
        {**_c("should fix", "Add a provision for pressure checks.", 1, Q_DS,
              {"paper": "O1", "page": 2, "quote": real}), "bar": bar},
    ]  # fmt: skip
    _shown(world, "run_lp_f1", BOOKS | {SPEC})
    r, _m = _run(world, "run_lp_f1", BOOKS | {SPEC}, _model(writer))
    w1, w2 = _ai(r)["W001"], _ai(r)["W002"]
    assert (
        "observation" in w1["code_note"] and "observation" in w2["code_note"]
    )  # both are bar lines
    assert (
        fake not in w1["comment"] and "Compared with" not in w1["comment"]
    )  # a fabricated quote is never cited
    assert (
        w1["code_note"].startswith(LP.NOTE_NOT_FOUND)
        or LP.NOTE_NOT_FOUND in w1["code_note"]
    )
    assert (
        f'page 2: "{real}"' in w2["comment"] and LP.NOTE_VERIFIED in w2["code_note"]
    )  # a real one is


LEAKY = {
    "value+unit": ("Design pressure 10 barg is below the 16 barg minimum the specification sets.", "16 barg minimum"),
    "clause": ("The datasheet omits the seal flush plan required by clause 6.3.2 of the specification.", "6.3.2"),
    "tag": ("Pump ZQ-100B is listed as standby there, but this sheet shows it duty.", "standby there"),
    "docnum": ("Conflicts with ZQ SPEC 1 on casing material.", "ZQ SPEC 1"),
    "alias": ("O1 calls for duplex stainless steel casing; this sheet says cast iron.", "duplex stainless"),
    "title": ("The pump spec zeta asks for API Plan 53B.", "Plan 53B"),
    "spacing": ("Below the  zq-spec-1  limit.", "zq-spec-1"),
}  # fmt: skip


class _NotThisPaper:
    """A viewer who may open everything except the listed specification."""

    def may_read(self, doc_id):
        return doc_id != SPEC

    def __getattr__(self, name):  # any other part of a scope: open, as for the starter
        return lambda *a, **k: True


def _stored_view(world, run_id, scope):
    import dataclasses

    writer = [
        _c("should fix", text, 1, Q_DS, {"paper": "O1", "page": 2, "quote": Q_SPEC}) | {"field": f"invented field {i}"}
        for i, (text, _tok) in enumerate(LEAKY.values())
    ]  # fmt: skip
    _shown(world, run_id, BOOKS | {SPEC})
    r, _m = _run(world, run_id, BOOKS | {SPEC}, _model(writer))
    now = "2026-12-07T10:00:00Z"
    world.execute("INSERT INTO review_runs (id, submittal_document_id, status, created_at, updated_at, started_at) VALUES (?,?,?,?,?,?)",
                  (run_id, DS, "completed", now, now, now))  # fmt: skip
    aim_review_store.start_run(world, run_id, DS, now)
    aim_review_store.finish_run(world, run_id, dataclasses.asdict(r), now)
    run = aim_review_store.run(world, run_id)
    return {
        **aim_review_view.build(world, run, scope),
        **LP.view_entry(world, run, scope),
    }  # as `served` makes it


def _xlsx_text(data: bytes) -> str:
    from io import BytesIO

    from openpyxl import load_workbook

    wb = load_workbook(BytesIO(data))
    return "\n".join(
        str(c.value)
        for ws in wb
        for row in ws.iter_rows()
        for c in row
        if c.value is not None
    )


def test_f2_a_viewer_who_may_not_open_the_paper_sees_none_of_its_values_anywhere(world):
    from app import aim_review_contractor as CON
    from app import aim_review_sheet as SH
    from app.aim_review_book_why import listed_and_used  # noqa: F401

    view = _stored_view(world, "run_lp_f2", _NotThisPaper())
    mine = [p for p in view["points"] if p["comment"] == LP.HIDDEN_COMMENT]
    assert len(mine) == len(
        LEAKY
    )  # every line that cites the paper is there, counted, with only the fixed words
    team = json.dumps(view) + "\n" + _xlsx_text(SH.build(view))
    for key, (text, token) in LEAKY.items():
        assert token not in team and text not in team, key
    assert "zq-spec-1" not in team.lower()  # the paper is named nowhere
    try:
        contractor = _xlsx_text(
            CON.build(
                view, signed_by="Invented Engineer", signed_at="2026-12-07", code="X1"
            )[0]
        )
    except (
        CON.NotIssuable
    ) as exc:  # refused for another reason: nothing is issued, so nothing leaks
        contractor = str(exc)
    for key, (text, token) in LEAKY.items():
        assert token not in contractor and text not in contractor, key
    # a viewer who may open it sees the AI's sentences (the control: the test can fail)
    full = json.dumps(_stored_view(world, "run_lp_f2b", None))
    assert LEAKY["clause"][1] in full


def test_f2b_the_team_file_names_a_paper_the_reader_may_not_open_only_by_fixed_words(
    world,
):
    from app import aim_review_sheet as SH

    view = _stored_view(world, "run_lp_f2c", _NotThisPaper())
    text = _xlsx_text(SH.build(view))
    assert LP.HIDDEN_PAPER_WORDS in text and "Other papers listed: 1 of 1 used" in text
    assert "zq-spec-1" not in text.lower() and "ZQ-SPEC-1" not in text


def test_f3_the_reasons_are_plain_words_and_the_codes_are_kept_apart(world):
    for why in (
        LP.NOT_READ,
        LP.REFUSED,
        LP.GATE_FAULT,
        LP.SIZE_USED,
        LP.JUDGE_PATH,
        LP.NO_TEXT,
    ):
        assert (
            "(" not in why
            and "gate" not in why.lower().replace("privacy", "")
            and "AIM_" not in why
        )


def test_f4_rule_books_and_other_papers_are_counted_apart_and_agree(world):
    from app import aim_review_book_why as W

    _shown(world, "run_lp_f4", BOOKS | {SPEC, HELD_BACK})
    r, _m = _run(world, "run_lp_f4", BOOKS | {SPEC, HELD_BACK})
    run = {
        "run_id": "run_lp_f4",
        "paper_document_id": DS,
        "listed_papers": r.listed_papers,
    }
    got = W.listed_and_used(world, run, sorted(BOOKS))
    papers = LP.summary(r.listed_papers)
    assert got["listed"] == len(BOOKS) and got["used"] == len(BOOKS)
    assert "rule book" in got["sentence"] and "counted apart" in got["sentence"]
    assert papers["listed"] == 2 and "not counting rule books" in papers["sentence"]
    # every listed document is counted once: books + other papers = all documents listed before the start
    assert got["listed"] + papers["listed"] == len(BOOKS) + 2


def test_f5_the_team_file_shows_the_listed_papers_like_the_page(world):
    from app import aim_review_sheet as SH

    claude_approved.block_file_path().write_text(
        json.dumps({"blocked_sha256": [_hex(HELD_BACK)]}), encoding="utf-8"
    )
    _shown(world, "run_lp_f5", BOOKS | {SPEC, HELD_BACK})
    r, _m = _run(world, "run_lp_f5", BOOKS | {SPEC, HELD_BACK})
    model = {
        "listed_papers": LP.view_of(world, {"listed_papers": r.listed_papers}, None)
    }
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    SH._listed_papers_part(ws, model, 1)
    text = "\n".join(
        str(c.value) for row in ws.iter_rows() for c in row if c.value is not None
    )
    assert "Other papers listed: 1 of 2 used" in text
    assert "characters in all" in text and "went with" in text
    assert "listed, not used: the privacy check did not allow it to be sent" in text
    assert any(c.value for c in ws["C"])  # the code, in the team note column only
    for row in ws.iter_rows():
        code, reason = row[2].value, row[1].value
        if code and row[0].value:
            assert str(code) not in str(
                reason
            )  # the reason column holds plain words, never the code
    assert "Team note" in text
    ws2 = Workbook().active
    assert SH._listed_papers_part(ws2, {}, 5) == 5  # an older run: nothing said


def test_f6_only_a_rule_book_is_counted_as_one_and_the_counts_add_up(world):
    from app import aim_review_book_why as W

    # CALC is on the list shown but is no rule book and was not read by this run (an earlier revision, or outside the starter's access)
    _shown(world, "run_lp_f6", BOOKS | {SPEC, CALC})
    r, _m = _run(world, "run_lp_f6", BOOKS | {SPEC})
    run = {
        "run_id": "run_lp_f6",
        "paper_document_id": DS,
        "listed_papers": r.listed_papers,
    }
    got = W.listed_and_used(world, run, sorted(BOOKS))
    papers = LP.summary(r.listed_papers)
    assert got["listed"] == len(BOOKS) and got["other"] == 1
    assert (
        "in neither count" in got["sentence"] and "earlier revision" in got["sentence"]
    )
    assert got["listed"] + papers["listed"] + got["other"] == len(BOOKS) + 2


def test_g1_page_and_team_file_carry_the_same_other_papers_line_on_summary_and_how(
    world,
):
    """The page's line (`HowReviewMade`: "Other papers listed: {used} of {listed} used") is the team file's line on BOTH the Summary
    and the How sheets, from the one record, so the file and the page never disagree."""
    from io import BytesIO

    from openpyxl import load_workbook

    from app import aim_review_sheet as SH

    view = _stored_view(world, "run_lp_g1", None)
    got = view["listed_papers"]
    line = f"Other papers listed: {got['used']} of {got['listed']} used"
    wb = load_workbook(BytesIO(SH.build(view)))
    for name in (SH.SUMMARY, SH.HOW):
        cells = [c.value for row in wb[name].iter_rows() for c in row]
        assert line in cells, name
        assert got["sentence"] in cells, name  # the page's own sentence beside it
    assert got["listed"] >= 1 and got["used"] <= got["listed"]
