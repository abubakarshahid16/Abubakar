"""The focused general review (`aim_review.focused`, AIM_FOCUSED_REVIEW_ENABLED): writer, checking engineer, resolution, then code
that only verifies. Fake model, invented papers and words only; no paid call, no socket."""

from __future__ import annotations

import dataclasses
import io
import itertools
import re

import pytest

from app import aim_review, aim_review_store, review_engine
from app.aim_review import engine as E
from app.aim_review import focused as FOC
from app.config import settings
from tests.test_aim_method_helpers import (
    BOOK_A,
    BOOK_B,
    BOOK_C,
    BOOK_RULES,
    PAPER,
    PAPER_PAGES,
    MemoryStore,
    _doc,
    open_aim_db,
)

LISTED = frozenset({BOOK_A, BOOK_B})
FOCUSED_STEPS = (FOC.STEP_WRITE, FOC.STEP_CHECK, FOC.STEP_RESOLVE)
#: Verbatim lines of the invented paper (`test_aim_method_helpers.PAPER_PAGES`).
Q_PRESSURE = "Design pressure of the test item: 12 bar gauge at the inlet"
Q_TEMP = "Operating temperature of the test item: 80 degC at the outlet"
Q_MATERIAL = "Body material of the test item: carbon steel to the buyer list"
Q_NOISE = "Noise level of the test item: to be advised by the vendor later"


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


@pytest.fixture
def focused(monkeypatch):
    monkeypatch.setattr(settings, "aim_focused_review_enabled", True, raising=False)


def _run(conn, model=None, allowed=LISTED, store=None, run_id="run_foc_1", paper=PAPER):
    model = model or E.FakeModel(kind="datasheet", subject_key="test_item")
    r = aim_review.run(
        conn, run_id=run_id, paper_id=paper, allowed_books=allowed, store=store if store is not None else MemoryStore(),
        max_usd=5.0, model=model,
    )  # fmt: skip
    return r, model


def _c(severity, finding, page, quote, basis=None, **kw):
    return {"severity": severity, "finding": finding, "field": kw.pop("field", "invented field"), "page": page, "quote": quote,
            "basis": basis or {"type": "engineering knowledge"}, "action": kw.pop("action", "Revise the entry."), **kw}  # fmt: skip


def _ai(r):
    return [ln for ln in r.lines if re.match(r"^[WE]\d{3}$", ln["item_id"])]


def _calls(model, step):
    return [c for c in model.asked if c["step"] == step]


# ------------------------------------------------------------------ the way back


def test_switch_off_runs_the_judge_and_never_reaches_the_focused_review(
    aim_db, monkeypatch
):
    def boom(*_a, **_k):
        raise AssertionError("the focused review ran with its switch off")

    monkeypatch.setattr(FOC, "review", boom)
    assert (
        settings.aim_focused_review_enabled is False
    )  # the suite's pin: it proves the way back
    r, model = _run(aim_db)
    steps = [c["step"] for c in model.asked]
    assert "aim_judge" in steps and not set(steps) & set(FOCUSED_STEPS)
    assert r.status == "done" and not _ai(r)


def test_switch_on_replaces_the_judge_and_the_passes_after_it(aim_db, focused):
    r, model = _run(aim_db)
    steps = [c["step"] for c in model.asked]
    assert steps.count(FOC.STEP_WRITE) == 1 and steps.count(FOC.STEP_CHECK) == 1
    assert not {
        "aim_judge",
        "aim_second_read",
        "aim_edit",
        "aim_quote_support",
        "aim_answered",
    } & set(steps)
    assert FOC.STEP_RESOLVE not in steps  # nothing was challenged: no resolution call
    assert r.status == "done" and [ln["item_id"] for ln in _ai(r)] == ["W001"]
    rec = [c for c in r.calls if c["step"] in FOCUSED_STEPS]
    assert {c["step"] for c in rec} == {FOC.STEP_WRITE, FOC.STEP_CHECK}
    assert all(
        {"seconds", "input_tokens", "output_tokens", "usd"} <= set(c) for c in rec
    )


# ------------------------------------------------------------------ the writer's instructions and the paper's parts


def test_the_writer_is_told_to_group_blank_entries_and_never_to_write_compliance(
    aim_db, focused
):
    _r, model = _run(aim_db)
    (w,) = _calls(model, FOC.STEP_WRITE)
    assert (
        "ONE kind go into ONE comment" in w["prompt"]
        and "never one comment per blank field" in w["prompt"]
    )
    assert "Do NOT write a comment to say something complies" in w["prompt"]
    assert (
        "PART" not in w["prompt"].split("THE PAPER:")[0]
    )  # a paper that fits is read whole, in one call
    for text in PAPER_PAGES.values():  # the whole page text, never compacted
        for line in text.strip().splitlines():
            assert line in w["cached_text"]
    (chk,) = _calls(model, FOC.STEP_CHECK)
    assert (
        "THE COVERAGE LIST" in chk["prompt"]
        and "never write one\ncomment per topic" in chk["prompt"]
    )


def _long_paper(conn, n=6):
    pages = {k: f"Invented section {k} heading of the long paper\nInvented requirement line {k}: value {k * 10} units\n" * 3
             for k in range(1, n + 1)}  # fmt: skip
    with conn:
        _doc(conn, "doc_focus_long", "long-paper.pdf", "CONTRACTOR_SUBMITTAL", pages)
    return pages


def test_a_long_paper_is_read_in_parts_with_overlap_and_never_compacted(
    aim_db, focused, monkeypatch
):
    from app import kind_review_table

    pages = _long_paper(aim_db)
    monkeypatch.setattr(
        kind_review_table, "window_settings", lambda _k: (270, 1)
    )  # about three pages a part: several parts
    r, model = _run(
        aim_db,
        paper="doc_focus_long",
        allowed=frozenset({BOOK_A, BOOK_B, "doc_focus_long"}),
    )
    writes = _calls(model, FOC.STEP_WRITE)
    n = len(writes)
    assert n >= 3
    seen = []
    for k, w in enumerate(writes, 1):
        assert f"THIS IS PART {k} OF {n}" in w["prompt"]
        seen.append(
            {int(p) for p in re.findall(r"=== PAGE (\d+) ===", w["cached_text"])}
        )
    for a, b in itertools.pairwise(seen):
        assert a & b and max(a) <= max(b)  # consecutive pages, a page of overlap
    assert set().union(*seen) == set(pages)
    for no, text in pages.items():  # every page whole in the part that reads it
        assert any(
            text.strip() in w["cached_text"]
            for w in writes
            if no in seen[writes.index(w)]
        )
    assert (
        "W001" in writes[1]["prompt"]
        and "FINDINGS ALREADY WRITTEN" in writes[1]["prompt"]
    )
    assert "W001" not in writes[0]["prompt"]
    assert (
        len(_calls(model, FOC.STEP_CHECK)) == n
    )  # the checking engineer reads in the same parts
    assert len(_ai(r)) == n


# ------------------------------------------------------------------ add, challenge, resolution


def _scripted(writer, check, resolve=None, **kw):
    answers = {FOC.STEP_WRITE: {"comments": writer}, FOC.STEP_CHECK: check}
    if resolve is not None:
        answers[FOC.STEP_RESOLVE] = resolve
    return E.FakeModel(kind="datasheet", subject_key="test_item", answers=answers, **kw)


WRITER = [
    _c(
        "must fix", "The pressure entry repeats a later entry.", 1, Q_PRESSURE
    ),  # W001: removed
    _c(
        "should fix", "The temperature lacks its basis.", 1, Q_TEMP
    ),  # W002: basis fixed
    _c(
        "should fix", "The material grade is not stated.", 2, Q_MATERIAL
    ),  # W003: merged into W004
    _c(
        "should fix", "The material grade is missing for the body.", 2, Q_MATERIAL
    ),  # W004: challenge rejected
    _c(
        "clarification", "Is the outlet temperature the normal value?", 1, Q_TEMP
    ),  # W005: challenge never resolved
]
CHECK = {
    "add": [_c("must fix", "The noise level is left to the vendor.", 2, Q_NOISE)],
    "challenge": [
        {"id": "W001", "action": "remove", "reason": "not a real problem"},
        {
            "id": "W002",
            "action": "fix basis",
            "basis": {"type": "held rule", "rule": "C002"},
            "reason": "a held rule applies",
        },
        {
            "id": "W003",
            "action": "merge",
            "merge_with": "W004",
            "reason": "the same finding",
        },
        {"id": "W004", "action": "remove", "reason": "the grade is on another sheet"},
        {
            "id": "W005",
            "action": "remove",
            "reason": "the question is answered on the page",
        },
        {"id": "W999", "action": "remove", "reason": "no such comment"},
    ],
}
RESOLVE = {
    "decisions": [
        {"n": 1, "decision": "accept", "reason": "agreed"},
        {"n": 2, "decision": "accept", "reason": "agreed"},
        {
            "n": 3,
            "decision": "accept",
            "reason": "agreed",
            "comment": "The body material grade is not stated.",
        },
        {"n": 4, "decision": "reject", "reason": "no other sheet states it"},
    ]
}


def test_adds_challenges_and_the_resolution_are_applied_and_a_disagreement_is_kept(
    aim_db, focused
):
    r, model = _run(aim_db, _scripted(WRITER, CHECK, RESOLVE))
    by = {ln["item_id"]: ln for ln in _ai(r)}
    # nothing is lost: W003 (merged into W004) stays on All points, never sent; W001, removed by the checker ("not a real
    # problem"), is NOT sent: it waits for the engineer with the checker's reason (`aim_review_to_confirm.CHECKER`, review of #2315)
    from app import aim_review_to_confirm as TC

    assert list(by) == ["W001", "W002", "W003", "W004", "W005", "E001"]
    sent = [
        i
        for i, ln in by.items()
        if aim_review.sendable(ln) and not TC.removed_reasons(ln)
    ]
    assert sent == ["W002", "W004", "W005", "E001"]
    assert aim_review.held_for_engineer(by["W001"])
    assert TC.removed_reasons(by["W001"]) == [
        f"{aim_review.CHECKER_REMOVED}: not a real problem"
    ]
    assert (
        f"{aim_review.CHECKER_REMOVED}: not a real problem" in by["W001"]["code_note"]
    )
    assert by["W003"]["code_note"].startswith(
        f"{aim_review.EDITED}: {FOC.MERGED_INTO} W004"
    )
    assert by["W002"]["source"] == "held standard" and by["W002"]["clause"] == "4.2"
    assert (
        by["W002"]["book_document_id"] == BOOK_A
        and FOC.BASIS_FIXED in by["W002"]["code_note"]
    )
    assert by["W004"]["comment"].startswith("The body material grade is not stated.")
    assert f"{FOC.MERGED} W003" in by["W004"]["code_note"]
    # a rejected challenge and one never resolved: the comment stays, the disagreement in the team note (never the comment)
    assert (
        f"{FOC.DISAGREES} - remove - the grade is on another sheet"
        in by["W004"]["code_note"]
    )
    assert "writer kept it - no other sheet states it" in by["W004"]["code_note"]
    assert (
        f"{FOC.DISAGREES} - remove - the question is answered on the page (not resolved)"
        in by["W005"]["code_note"]
    )
    assert all(FOC.DISAGREES not in ln["comment"] for ln in r.lines)
    assert aim_review.sendable(by["W004"]) and aim_review.sendable(by["W005"])
    assert FOC.ADDED in by["E001"]["code_note"]
    (res,) = _calls(model, FOC.STEP_RESOLVE)
    assert "W999" not in res["prompt"]  # a challenge of no comment is not asked
    assert "=== PAGE" in res["cached_text"]  # the pages the challenged comments name


def test_a_failed_resolution_keeps_every_challenged_comment_with_its_disagreement(
    aim_db, focused
):
    r, _m = _run(aim_db, _scripted(WRITER, CHECK, fail={FOC.STEP_RESOLVE: "no_json"}))
    by = {ln["item_id"]: ln for ln in _ai(r)}
    assert set(by) == {"W001", "W002", "W003", "W004", "W005", "E001"}
    assert all(
        "(not resolved)" in by[i]["code_note"]
        for i in ("W001", "W002", "W003", "W004", "W005")
    )
    assert any(
        c["step"] == FOC.STEP_RESOLVE and not c["ok"] for c in r.calls
    )  # the failed step is in the run record


def test_a_failed_check_is_disclosed_on_every_comment(aim_db, focused):
    r, _m = _run(aim_db, _scripted(WRITER, CHECK, fail={FOC.STEP_CHECK: "no_json"}))
    assert len(_ai(r)) == 5 and all(FOC.NOT_CHECKED in ln["code_note"] for ln in _ai(r))


# ------------------------------------------------------------------ code verifies, never rewrites


def test_an_unverified_quote_is_flagged_and_kept(aim_db, focused):
    writer = [_c("must fix", "The rating is too low.", 1, "an invented sentence that is on no page"),
              _c("must fix", "The pressure is high.", 1, Q_PRESSURE)]  # fmt: skip
    r, _m = _run(aim_db, _scripted(writer, {"add": [], "challenge": []}))
    w1, w2 = _ai(r)
    assert (
        w1["quote"] == ""
        and w1["quote_unverified"] == "an invented sentence that is on no page"
    )
    assert "paper quote not found by code" in w1["code_note"] and w1[
        "comment"
    ].startswith("The rating is too low.")
    assert w2["quote"] == Q_PRESSURE and w2["page"] == 1 and not w2["quote_unverified"]


@pytest.mark.parametrize("ai_first", [False, True])
def test_the_ai_never_sets_met_or_not_met(aim_db, focused, monkeypatch, ai_first):
    monkeypatch.setattr(
        settings, "aim_ai_first_numbers_enabled", ai_first, raising=False
    )
    writer = [
        _c("must fix", "It fails.", 1, Q_PRESSURE, label="Not met"),
        _c("should fix", "It is fine.", 1, Q_TEMP, label="Met"),
        _c("clarification", "Confirm it.", 2, Q_MATERIAL, label="Met"),
        _c("whatever", "Unknown severity.", 2, Q_MATERIAL, label="Does not apply"),
        _c(
            "must fix",
            "The noise value is open.",
            2,
            Q_NOISE,
            basis={"type": "held rule", "rule": "C001"},
        ),
    ]
    r, _m = _run(aim_db, _scripted(writer, {"add": [], "challenge": []}))
    labels = [ln["label"] for ln in _ai(r)]
    assert labels == [
        "AI opinion",
        "AI opinion",
        "Question",
        "Question",
        "Question",
    ]  # a value left to the vendor: a Question
    assert "severity: clarification" in _ai(r)[3]["code_note"]


def test_a_basis_naming_no_rule_of_this_review_is_engineering_knowledge_said_so(
    aim_db, focused
):
    writer = [
        _c(
            "must fix",
            "Against a book.",
            1,
            Q_PRESSURE,
            basis={"type": "held rule", "book": "B99", "clause": "1.1"},
        )
    ]
    r, _m = _run(aim_db, _scripted(writer, {"add": [], "challenge": []}))
    (w,) = _ai(r)
    assert (
        w["source"] == "not from a held standard"
        and not w["book_document_id"]
        and FOC.BASIS_NOT_FOUND in w["code_note"]
    )


def test_a_clause_the_held_book_does_not_print_is_flagged(aim_db, focused):
    writer = [
        _c(
            "must fix",
            "Against a clause.",
            1,
            Q_PRESSURE,
            basis={"type": "held rule", "book": "B01", "clause": "88.8"},
        )
    ]
    r, _m = _run(aim_db, _scripted(writer, {"add": [], "challenge": []}))
    (w,) = _ai(r)
    assert (
        w["book_document_id"] == BOOK_A
        and "clause" in w["code_note"].lower()
        and w["clause"] in ("", "88.8")
    )


# ------------------------------------------------------------------ privacy: the gates and the list shown


def test_a_book_not_on_the_list_is_never_in_a_focused_request(aim_db, focused):
    store = MemoryStore()
    _run(aim_db, store=store)  # the checklist saved with both books
    r, model = _run(
        aim_db, store=store, allowed=frozenset({BOOK_A}), run_id="run_foc_2"
    )
    asked = [c for c in model.asked if c["step"] in FOCUSED_STEPS]
    assert asked
    for call in asked:
        assert call["carries"] <= {PAPER, BOOK_A}, call["step"]
        for book in (BOOK_B, BOOK_C):
            for _cl, _pg, text in BOOK_RULES[book]:
                assert text not in call["prompt"] and text not in call["cached_text"]
    assert BOOK_B in r.unlisted_books


def test_local_only_sends_nothing_from_a_focused_step(aim_db, focused):
    class Barred(E.FakeModel):
        def ask(self, **kw):
            if (
                kw["step"] in FOCUSED_STEPS
            ):  # the run's plan keeps it on this computer from the writer on
                with review_engine.barring():
                    return super().ask(**kw)
            return super().ask(**kw)

    r, _m = _run(aim_db, Barred(kind="datasheet", subject_key="test_item"))
    rec = [c for c in r.calls if c["step"] in FOCUSED_STEPS]
    assert rec and all(not c["ok"] and c["code"].startswith("refused:") for c in rec)
    assert r.status == "stopped" and not _ai(r)


# ------------------------------------------------------------------ the store, the CRS files and completeness unchanged


def test_completeness_agrees_and_the_client_sheet_has_seven_columns(aim_db, focused):
    from openpyxl import load_workbook

    from app import aim_review_completeness, aim_review_jobs
    from app.crs_export import HEADERS
    from tests.test_g_signoff import client

    writer = [
        *WRITER[:4],
        _c("should fix", "An unverified one.", 2, "no page holds this invented quote"),
    ]
    r, _m = _run(aim_db, _scripted(writer, CHECK, RESOLVE), run_id="run_foc_crs")
    now = "2026-12-07T10:00:00Z"
    aim_db.execute("INSERT INTO review_runs (id, submittal_document_id, status, created_at, updated_at, started_at) VALUES (?,?,?,?,?,?)",
                   ("run_foc_crs", PAPER, "completed", now, now, now))  # fmt: skip
    aim_review_store.start_run(aim_db, "run_foc_crs", PAPER, now)
    aim_review_jobs.aim_review_store.finish_run(
        aim_db, "run_foc_crs", dataclasses.asdict(r), now
    )
    from app import access

    rep = aim_review_completeness.verify("run_foc_crs", access.unrestricted_scope())
    assert rep["ok"], rep
    n = aim_db.execute(
        f"SELECT COUNT(*) FROM {aim_review_store.LINES} WHERE run_id = ?",
        ("run_foc_crs",),
    ).fetchone()[0]
    assert n == len(r.lines) and n >= len(_ai(r)) > 0
    from app.main import app

    try:
        got = client(PAPER, BOOK_A, BOOK_B).get(
            f"/api/reviews/papers/{PAPER}/general/sheet",
            params={"run_id": "run_foc_crs", "copy": "crs"},
        )
    finally:  # the signed-in test user never outlives this test
        app.dependency_overrides.clear()
    assert got.status_code == 200, got.text
    from app import aim_review_client_crs as X

    ws = load_workbook(io.BytesIO(got.content))[X.SHEET]
    values = [list(v) for v in ws.iter_rows(values_only=True)]
    top = next(i for i, v in enumerate(values) if v[0] == HEADERS[0])
    assert values[top] == list(HEADERS) and ws.max_column == 7
    said = next(
        str(v)
        for row in values[:top]
        for v in row
        if v and re.match(r"^\d+ points reviewed", str(v))
    )
    assert said.startswith(f"{n} points reviewed")


def test_a_book_marked_reference_practice_only_is_said_so_to_the_writer():
    from app.aim_review.book_owner import REFERENCE_WORDS

    m = {
        "shown": {
            "B01": {"identifier": "INV-STD-1", "why": "cited", "other_owner": True},
            "B02": {"identifier": "INV-STD-2", "why": "governs"},
        }
    }
    rows = FOC._books_text(m).splitlines()
    assert REFERENCE_WORDS in rows[0] and REFERENCE_WORDS not in rows[1]


# ------------------------------------------------------------------ round 1 of review: state words, chains, traces, disclosure


@pytest.mark.parametrize(
    "reason",
    [
        "duplicate; edited: same as W001",
        "same point as line 1",
        "readers differ: first Met, second Not met",
        "not_judged",
        "quote_not_showing_claim",
        "provisional_fails",
        "two readers agree",
        "cited_not_held; answered: yes",
    ],
)
def test_an_ai_reason_never_becomes_a_state_word_of_the_code_note(
    aim_db, focused, reason
):
    from app import aim_review_card as K
    from app import aim_review_view as VW

    check = {
        "add": [],
        "challenge": [{"id": "W001", "action": "remove", "reason": reason}],
    }
    resolve = {"decisions": [{"n": 1, "decision": "reject", "reason": reason}]}
    writer = [_c("must fix", "The pressure is high.", 1, Q_PRESSURE)]
    r, _m = _run(aim_db, _scripted(writer, check, resolve))
    (w,) = _ai(r)
    note = w["code_note"]
    assert FOC.DISAGREES in note and aim_review.sendable(w)
    assert not aim_review.held_for_engineer(w)
    assert (
        VW._group_of(note) is None
        and VW._state_words(note) == ""
        and VW._provisional_kind(note) == ""
    )
    assert K._NOTE.search(note) is None and not K._provisional(K._parts(note))
    for word in (
        aim_review.NOT_JUDGED,
        aim_review.CITED_NOT_HELD,
        aim_review.QUOTE_NOT_SHOWN,
        aim_review.READERS_DIFFER,
    ):
        assert word not in note


def test_the_quote_support_reader_runs_on_the_focused_path_and_holds_an_unshown_quote(
    aim_db, focused, monkeypatch
):
    from app.aim_review import support as Q

    monkeypatch.setattr(settings, "aim_quote_support_enabled", True)

    def nots(_step, _cached, prompt):
        return {
            "supports": [
                {"n": int(n), "answer": "not", "reason": "invented"}
                for n in re.findall(r'"n": (\d+)', prompt)
            ]
        }

    class _AppFake(E.FakeModel):
        engine = "claude_mcp"

        def names(self):
            return []

    answers = {FOC.STEP_WRITE: {"comments": [_c("must fix", "The pressure is high.", 1, Q_PRESSURE)]},
               FOC.STEP_CHECK: {"add": [], "challenge": []}, Q.STEP: nots, Q.RETRY_STEP: {"quotes": []}}  # fmt: skip
    r, model = _run(
        aim_db, _AppFake(kind="datasheet", subject_key="test_item", answers=answers)
    )
    steps = [c["step"] for c in model.asked]
    assert steps.index(FOC.STEP_CHECK) < steps.index(Q.STEP) < steps.index(Q.RETRY_STEP)
    (w,) = _ai(r)
    assert aim_review.QUOTE_NOT_SHOWN in w[
        "code_note"
    ] and aim_review.held_for_engineer(w)
    assert w["label"] == "AI opinion"  # marks or holds, never a label


def test_a_merge_then_a_remove_of_its_target_loses_nothing(aim_db, focused):
    writer = [
        _c("should fix", "First wording.", 2, Q_MATERIAL),
        _c("should fix", "Second wording.", 2, Q_MATERIAL),
    ]
    check = {"add": [], "challenge": [{"id": "W001", "action": "merge", "merge_with": "W002", "reason": "same"},
                                      {"id": "W002", "action": "remove", "reason": "not needed"}]}  # fmt: skip
    resolve = {
        "decisions": [
            {"n": 1, "decision": "accept", "reason": "ok"},
            {"n": 2, "decision": "accept", "reason": "ok"},
        ]
    }
    r, _m = _run(aim_db, _scripted(writer, check, resolve))
    w1, w2 = _ai(r)
    assert not aim_review.sendable(w1) and f"{FOC.MERGED_INTO} W002" in w1["code_note"]
    assert aim_review.sendable(w2) and f"{FOC.KEPT_HOLDS_MERGE} W001" in w2["code_note"]


def test_unreadable_rows_are_a_failed_step_and_a_digit_page_is_read(aim_db, focused):
    writer = [
        "not an object",
        {"other": "keys"},
        _c("must fix", "The pressure is high.", "1", Q_PRESSURE),
    ]
    check = {"add": [42], "challenge": [{"id": "W001", "action": "rewrite everything"}]}
    r, _m = _run(aim_db, _scripted(writer, check))
    (w,) = _ai(r)
    assert w["page"] == 1 and w["quote"] == Q_PRESSURE
    codes = {c["step"]: c["code"] for c in r.calls if not c["ok"]}
    assert "2 rows of the writer could not be read" in codes[FOC.STEP_WRITE]
    assert "2 rows of the checking engineer could not be read" in codes[FOC.STEP_CHECK]


def test_a_failed_later_part_or_a_stop_marks_the_written_comments_not_checked(
    aim_db, focused, monkeypatch
):
    from app import kind_review_table

    _long_paper(aim_db)
    monkeypatch.setattr(kind_review_table, "window_settings", lambda _k: (270, 1))
    seen = []

    def writer(_step, cached, _prompt):
        seen.append(1)
        if len(seen) == 2:
            raise E.StepFailed("aim_write: no_json")
        page = int(re.findall(r"=== PAGE (\d+) ===", cached)[0])
        return {
            "comments": [
                _c(
                    "must fix",
                    "Invented finding.",
                    page,
                    f"Invented requirement line {page}: value {page * 10} units",
                )
            ]
        }

    model = E.FakeModel(
        kind="datasheet", subject_key="test_item", answers={FOC.STEP_WRITE: writer}
    )
    r, model = _run(
        aim_db,
        model,
        paper="doc_focus_long",
        allowed=frozenset({BOOK_A, BOOK_B, "doc_focus_long"}),
    )
    assert r.status == "stopped" and not _calls(model, FOC.STEP_CHECK)
    (w,) = _ai(r)
    assert FOC.NOT_CHECKED in w["code_note"]
    # a Stop pressed after the writer: the check and the resolution are never asked
    calls = []

    def stop():
        return any(c["step"] == FOC.STEP_WRITE for c in calls)

    m2 = E.FakeModel(kind="datasheet", subject_key="test_item")
    calls = m2.asked
    r2 = aim_review.run(aim_db, run_id="run_foc_stop", paper_id=PAPER, allowed_books=LISTED, store=MemoryStore(),
                        max_usd=5.0, model=m2, cancelled=stop)  # fmt: skip
    assert r2.stop_reason == "cancelled" and not _calls(m2, FOC.STEP_CHECK)
    assert all(FOC.NOT_CHECKED in ln["code_note"] for ln in _ai(r2)) and _ai(r2)


@pytest.mark.parametrize("ai_first", [False, True])
def test_must_fix_with_numbers_but_no_code_comparison_is_never_not_met(
    aim_db, focused, monkeypatch, ai_first
):
    monkeypatch.setattr(
        settings, "aim_ai_first_numbers_enabled", ai_first, raising=False
    )
    nums = {
        "paper_value": "99",
        "paper_unit": "bar",
        "operator": "<=",
        "rule_value": "20",
        "rule_unit": "bar",
    }
    writer = [
        _c(
            "must fix",
            "The value fails.",
            2,
            Q_MATERIAL,
            basis={"type": "held rule", "rule": "C001"},
            numbers=nums,
        )
    ]
    r, _m = _run(aim_db, _scripted(writer, {"add": [], "challenge": []}))
    (w,) = _ai(r)
    assert w["label"] == "AI opinion" and w["code_compare_json"] is None


def test_each_request_declares_exactly_the_paper_and_the_books_whose_rules_it_carries(
    aim_db, focused
):
    """P7: a writer or checking-engineer request declares the paper and every book whose rule words it holds, and nothing else; the
    resolution (no rule words, AI comments on the paper) declares no book that is not the run's."""
    r, model = _run(aim_db, _scripted(WRITER, CHECK, RESOLVE))
    asked = [c for c in model.asked if c["step"] in FOCUSED_STEPS]
    assert {c["step"] for c in asked} == set(FOCUSED_STEPS)
    for call in asked:
        held = {
            b
            for b, rules in BOOK_RULES.items()
            if any(t in call["prompt"] for _c, _p, t in rules)
        }
        if call["step"] == FOC.STEP_RESOLVE:
            assert (
                not held
                and PAPER in call["carries"]
                and call["carries"] <= {PAPER, BOOK_A, BOOK_B}
            )
        else:
            assert held == {BOOK_A, BOOK_B} and call["carries"] == {PAPER} | held, call[
                "step"
            ]
    assert set(r.books) == {BOOK_A, BOOK_B}


def test_rules_of_a_company_book_the_paper_does_not_cite_are_never_sent(
    aim_db, focused, monkeypatch
):
    """P8: such a book does not apply (as the judge): its rules are not in any request, and it is not declared."""
    from app.aim_review import library as L

    real = L.company_books_not_cited
    monkeypatch.setattr(
        L,
        "company_books_not_cited",
        lambda conn, pid, books: real(conn, pid, books) | {BOOK_B},
    )
    _r, model = _run(aim_db)
    for call in [c for c in model.asked if c["step"] in FOCUSED_STEPS]:
        assert BOOK_B not in call["carries"]
        for _cl, _pg, text in BOOK_RULES[BOOK_B]:
            assert text not in call["prompt"]


def test_a_reference_practice_book_marks_each_of_its_rules(
    aim_db, focused, monkeypatch
):
    from app.aim_review.book_owner import REFERENCE_WORDS

    m = {"items": {"C001": {"id": "C001", "book": "B01", "source": "held standard"},
                   "C002": {"id": "C002", "book": "B02", "source": "held standard"}},
         "books": {"B01": {"other_owner": True}, "B02": {}}}  # fmt: skip
    rows = FOC._rules_text(m).splitlines()
    assert REFERENCE_WORDS in rows[0] and REFERENCE_WORDS not in rows[1]


def test_the_resolution_is_sent_only_the_pages_the_challenged_comments_name(
    aim_db, focused
):
    writer = [
        _c("must fix", "On page one.", 1, Q_PRESSURE),
        _c("must fix", "On page two.", 2, Q_MATERIAL),
    ]
    check = {
        "add": [],
        "challenge": [{"id": "W001", "action": "remove", "reason": "not real"}],
    }
    _r, model = _run(aim_db, _scripted(writer, check, {"decisions": []}))
    (res,) = _calls(model, FOC.STEP_RESOLVE)
    assert (
        "=== PAGE 1 ===" in res["cached_text"]
        and "=== PAGE 2 ===" not in res["cached_text"]
    )
    assert "On page two." not in res["prompt"]
