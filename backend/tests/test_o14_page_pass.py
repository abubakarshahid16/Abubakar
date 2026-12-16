"""THE PAGE PASS (`aim_review.page_pass`): on the connected Claude app's lane every page of the paper that no comment names is read
again by the AI and ends with a line on All points: a comment, "read by the AI, nothing to raise" (never sent), or "not reviewed
(<why>)" (never sent). Off the lane nothing is asked and the run record says so. Invented papers and words only; no socket, no
paid call."""

from __future__ import annotations

import dataclasses
import json
import re
from contextlib import nullcontext

import pytest

from app import aim_review, aim_review_store
from app.aim_review import faults, host_model
from app.aim_review import focused as FOC
from app.aim_review import page_pass as PP
from app.aim_review.engine import Meter, StepFailed
from app.aim_review.paper import Paper
from app.config import settings
from tests.test_aim_method_helpers import PAPER as PAPER_ID
from tests.test_aim_method_helpers import open_aim_db
from tests.test_o14_focused_groups import app_answer

PAGES = {p: f"Invented page {p} of a long invented procedure. Step {p}: the invented operator records the reading.\n" * 30
         for p in range(1, 11)}  # fmt: skip
PAPER = Paper(paper_id="doc_invented_pages", pages=PAGES)
M = {"items": {}, "books": {}, "shown": {}, "carries": {PAPER.paper_id}}


class _State:
    def __init__(self) -> None:
        self.stop_reason, self.identity = "", {"kind": "procedure"}

    def stop(self, why: str) -> None:
        self.stop_reason = self.stop_reason or why


class _Model:
    """The page pass's AI: a comment on page 4; page 3 and 6 nothing to raise, 4 raised, 5 cannot read, the rest not reported.
    `fail`: request numbers (1-based) that fail."""

    def __init__(self, fail=frozenset(), rows=None) -> None:
        self.asked, self.fail, self.meter = [], set(fail), Meter(5.0)
        self.rows = rows

    def ask(self, **kw):
        return app_answer(
            kw["step"], self._answer(**kw)
        )  # read back as the app lane reads it

    def _answer(
        self, *, step, model, system, cached, prompt, carries, max_tokens, **_kw
    ):
        self.asked.append({"step": step, "cached": cached or "", "prompt": prompt})
        if len(self.asked) in self.fail:
            raise StepFailed(f"{step}: no_json invented failure")
        shown = [int(p) for p in re.findall(r"=== PAGE (\d+) ===", cached or "")]
        rows = self.rows(shown) if self.rows else [
            {"page": 3, "status": "nothing to raise", "why": "invented general notes"},
            {"page": 4, "status": "raised", "why": "invented"}, {"page": 6, "status": "nothing to raise", "why": "invented"},
            {"page": 5, "status": "cannot read", "why": "invented smudge"}, {"page": 99, "status": "raised", "why": "not shown"},
        ]  # fmt: skip
        quote = "Step 4: the invented operator records the reading."
        comments = [{"severity": "clarification", "finding": "invented missing value", "field": "invented", "page": 4,
                     "quote": quote, "basis": {"type": "engineering knowledge"}, "action": "State it."}] if 4 in shown else []  # fmt: skip
        return {
            "comments": comments,
            "pages": [r for r in rows if r["page"] in shown or r["page"] == 99],
        }


def _comment(page: int) -> dict:
    return {"id": f"W{page:03d}", "page": page}


def _pass(model, host=True):
    state, written = _State(), [_comment(1), _comment(2)]
    with host_model.host_run() if host else nullcontext():
        adds, read = PP.run(state, model, PAPER, M, written, "lead", 0)
        every = written + adds
        lines = PP.lines(PAPER, read, every, M)
        got = PP.record(model.meter, PAPER, every, read)
    return state, adds, read, every, lines, got


def test_every_page_no_comment_names_ends_with_one_line_or_a_comment():
    model = _Model()
    _state, adds, read, every, lines, got = _pass(model)
    assert sorted(read) == list(
        range(3, 11)
    )  # pages 1 and 2 had comments: never asked again
    assert [c["page"] for c in adds] == [4] and PP.ADDED in adds[0]["notes"]
    by_page = {ln["page"]: ln for ln in lines}
    assert (
        sorted(by_page) == [3, 5, 6, 7, 8, 9, 10] and len(lines) == 7
    )  # one line a page; page 4 has its comment
    covered = {c["page"] for c in every} | set(by_page)
    assert covered == set(PAGES)  # every page: a comment or a line
    assert by_page[3]["label"] == "AI opinion" and PP.NOTHING_NOTE in by_page[3]["code"]
    assert (
        by_page[5]["label"] == "Question" and "invented smudge" in by_page[5]["comment"]
    )
    assert all(PP.NOT_REPORTED in by_page[p]["comment"] for p in (7, 8, 9, 10))
    for ln in lines:  # never sent to the contractor
        assert not aim_review.sendable({**ln, "code_note": ln["code"]})
    assert got == {
        "pages": 10,
        "with a line": 3,
        "read, nothing to raise": 2,
        "not reviewed": 5,
    }


def test_a_failed_request_leaves_its_pages_not_reviewed_and_said():
    calls: list = []
    with faults.recording(calls):
        _state, adds, _read, _every, lines, _got = _pass(_Model(fail={1}))
    assert (
        not adds and len(lines) == 8 and all(PP.FAILED in ln["comment"] for ln in lines)
    )
    assert any(c.step == PP.STEP and "the page pass" in c.code for c in calls)


def test_pages_are_asked_in_batches_of_whole_pages_within_the_size(monkeypatch):
    monkeypatch.setattr(PP, "PAGE_CHARS", 3 * len(PAGES[1]))
    model = _Model(
        rows=lambda shown: [
            {"page": p, "status": "nothing to raise", "why": "invented"} for p in shown
        ]
    )
    _state, _adds, read, _every, lines, _got = _pass(model)
    sizes = [len(re.findall(r"=== PAGE (\d+) ===", a["cached"])) for a in model.asked]
    assert sizes == [3, 3, 2] and sorted(read) == list(range(3, 11))
    assert (
        all(PP.NOTHING_NOTE in ln["code"] for ln in lines) and len(lines) == 7
    )  # page 4 holds its comment


def test_off_the_lane_nothing_is_asked_and_the_record_says_so():
    model = _Model()
    _state, adds, read, _every, lines, got = _pass(model, host=False)
    assert model.asked == [] and adds == [] and read == {} and lines == []
    assert got == {"pages": 10, "with a line": 2, "no line": 8}
    (row,) = [c for c in model.meter.calls if c.step == PP.COVERAGE_STEP]
    assert PP.LANE_ONLY in row.note


def test_a_page_whose_comment_quote_code_found_elsewhere_still_gets_a_line():
    """The writer named page 4, but code found its quote on page 5: the decided line sits on page 5. Page 4 was not asked again
    (a comment named it) and must not end silent."""
    model = _Model(
        rows=lambda shown: [
            {"page": p, "status": "nothing to raise", "why": "invented"} for p in shown
        ]
    )
    written = [_comment(1), _comment(4)]
    with host_model.host_run():
        adds, read = PP.run(_State(), model, PAPER, M, written, "lead", 0)
        decided = [
            {"item_id": "W001", "page": 1},
            {"item_id": "W002", "page": 5},
        ]  # page 4's quote found on page 5
        lines = PP.lines(PAPER, read, decided + adds, M)
        got = PP.record(model.meter, PAPER, decided + adds + lines, read)
    assert 4 not in read
    by_page = {ln["page"]: ln for ln in lines}
    assert 4 in by_page and PP.MOVED in by_page[4]["comment"]
    assert not aim_review.sendable({**by_page[4], "code_note": by_page[4]["code"]})
    assert {1, 5} | set(by_page) | {c["page"] for c in adds} >= set(PAGES)
    assert got["pages"] == 10 and got["with a line"] == 2 + len(
        {c["page"] for c in adds} - {1, 5}
    )
    (row,) = [c for c in model.meter.calls if c.step == PP.COVERAGE_STEP]
    assert row.note.startswith("10 of 10 pages hold text; 0 without text")


def test_a_stopped_review_says_the_pages_were_not_reviewed():
    model, state = _Model(), _State()
    state.stop("cancelled")
    with host_model.host_run():
        adds, read = PP.run(state, model, PAPER, M, [_comment(1)], "lead", 0)
    assert (
        model.asked == []
        and not adds
        and all(v == (PP.CANNOT, PP.STOPPED) for v in read.values())
    )


# ------------------------------------------------------------------ a whole run on the lane: page = database = rows


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "aim_focused_review_enabled", True, raising=False)
    yield from open_aim_db(tmp_path, monkeypatch)


def test_a_run_on_the_lane_gives_every_page_a_line_and_completeness_holds(aim_db):
    from app import access, aim_review_completeness
    from app.aim_review import engine as E
    from tests.test_aim_method_helpers import BOOK_A, BOOK_B, PAPER_PAGES, MemoryStore

    model = E.FakeModel(kind="datasheet", subject_key="test_item")
    with host_model.host_run():
        r = aim_review.run(aim_db, run_id="run_pages_1", paper_id=PAPER_ID, allowed_books=frozenset({BOOK_A, BOOK_B}),
                           store=MemoryStore(), max_usd=5.0, model=model)  # fmt: skip
    pages = {ln.get("page") for ln in r.lines}
    assert (
        set(PAPER_PAGES) <= pages
    )  # the fake writes on page 1 only: page 2 has the page pass's line
    assert any(str(ln["item_id"]).startswith(PP.ID) for ln in r.lines)
    now = "2031-01-07T10:00:00Z"
    aim_db.execute("INSERT INTO review_runs (id, submittal_document_id, status, created_at, updated_at, started_at) VALUES (?,?,?,?,?,?)",
                   ("run_pages_1", PAPER_ID, "completed", now, now, now))  # fmt: skip
    aim_review_store.start_run(aim_db, "run_pages_1", PAPER_ID, now)
    aim_review_store.finish_run(aim_db, "run_pages_1", dataclasses.asdict(r), now)
    rep = aim_review_completeness.verify("run_pages_1", access.unrestricted_scope())
    assert rep["ok"], rep


@pytest.mark.parametrize("empty_in_pages", [True, False])
def test_the_record_counts_each_page_of_the_paper_once(empty_in_pages):
    """4 pages: page 4 has no text (listed unread), page 2 has a picture no one read. Boundary: 3 of 4 pages hold text; 1."""
    pages = {
        1: "Invented text one.",
        2: "Invented text two.",
        3: "Invented text three.",
    } | ({4: ""} if empty_in_pages else {})
    unread = [
        {"where": "page 4", "why": "invented_blank"},
        {"where": "picture 1", "why": "invented", "page": 2},
    ]
    paper = Paper(paper_id="doc_invented_four", pages=pages, unread=unread)
    model = _Model()
    with host_model.host_run():
        PP.record(model.meter, paper, [{"item_id": "W001", "page": 1}], {})
    (row,) = [c for c in model.meter.calls if c.step == PP.COVERAGE_STEP]
    assert row.note.startswith(
        "3 of 4 pages hold text; 1 without text (pictures, unread) not in this pass;"
    ), row.note


def test_a_comment_with_no_page_and_a_quote_moved_to_an_earlier_page():
    """A pass comment with no page leaves every page it did not reach with a line; the writer named page 6 but code found the
    quote on page 3 (EARLIER): page 6 still gets its line, page 3 none (its comment's line sits there)."""
    model = _Model(
        rows=lambda shown: [
            {"page": p, "status": "nothing to raise", "why": "invented"} for p in shown
        ]
    )
    with host_model.host_run():
        _adds, read = PP.run(
            _State(), model, PAPER, M, [_comment(1), _comment(6)], "lead", 0
        )
        decided = [
            {"item_id": "W001", "page": 1},
            {"item_id": "W002", "page": 3},
            {"item_id": "E009", "page": None},
        ]
        lines = PP.lines(PAPER, read, decided, M)
    by_page = {ln["page"]: ln for ln in lines}
    assert 6 not in read and PP.MOVED in by_page[6]["comment"]
    assert 3 not in by_page and None not in by_page
    assert set(by_page) == set(PAGES) - {1, 3} and len(lines) == len(by_page)


# ------------------------------------------------------------------ the app's answers to the two lane-only steps are read


def _forms(obj) -> list[str]:
    body = json.dumps(obj, indent=2)
    return [
        body,  # bare
        f"```json\n{body}\n```",  # fenced
        f"I read every page. Notes on {{page 3}} below.\n```json\n{body}\n```\nAll pages above are reported.",  # words, braces, fence
        f'Answer (schema {{"pages": [...]}} as asked):\n{body}\nEnd of answer.',  # words with a foreign example, no fence
    ]


@pytest.mark.parametrize("step,obj", [
    (PP.STEP, {"comments": [], "pages": [{"page": p, "status": "nothing to raise", "why": "invented " * 40} for p in range(1, 400)]}),
    (PP.STEP, {"comments": [{"severity": "clarification", "finding": "invented", "page": 2, "quote": "q"}], "pages": []}),
    ("aim_check_observations", {"observations": [{"id": f"W{n:03d}", "answer": "keep", "reason": "invented"} for n in range(1, 31)]}),
])  # fmt: skip
def test_the_app_lane_reads_each_answer_form_of_the_two_new_steps(step, obj):
    from app.aim_review.prompts import ANSWER_KEYS, parse_json

    for text in _forms(obj):
        assert parse_json(text, ANSWER_KEYS.get(step)) == obj, text[:80]


def test_every_step_the_focused_review_asks_names_the_keys_its_answer_is_read_by():
    """The lane's reader takes the first object holding one of the STEP's answer keys: a step asked under another step's name
    never finds its own answer (16 Dec 2026: both new steps were asked as "aim_check" and every answer was "no json")."""
    from app.aim_review import focused_groups as FG
    from app.aim_review import focused_items as FI
    from app.aim_review import roles
    from app.aim_review.prompts import ANSWER_KEYS

    asked = {FOC.STEP_WRITE: "comments", FOC.STEP_CHECK: "add", FI.STEP_SWEEP: "items", FOC.STEP_RESOLVE: "decisions",
             FG.STEP_OBSERVE: "observations", PP.STEP: "pages"}  # fmt: skip
    assert len(set(asked)) == len(asked)
    for step, key in asked.items():
        assert key in ANSWER_KEYS[step] and step in roles.ROLE_OF_STEP, step


def test_the_fake_model_answers_both_new_steps_in_shape_through_the_lane_reader():
    from app.aim_review import focused_groups as FG
    from app.aim_review.engine import FakeModel
    from app.aim_review.prompts import ANSWER_KEYS, parse_json

    fake = FakeModel(kind="procedure", subject_key="invented")
    cached = (
        "=== PAGE 3 ===\nInvented page three.\n=== PAGE 7 ===\nInvented page seven.\n"
    )
    pages = fake.fake_answer(PP.STEP, cached, "invented page pass prompt")
    obs = fake.fake_answer(FG.STEP_OBSERVE, cached, "invented observation prompt")
    assert [r["page"] for r in pages["pages"]] == [3, 7] and pages["comments"] == []
    assert obs == {"observations": []}
    for step, out in ((PP.STEP, pages), (FG.STEP_OBSERVE, obs)):
        assert (
            parse_json(
                f"My answer:\n```json\n{json.dumps(out)}\n```\nDone.", ANSWER_KEYS[step]
            )
            == out
        )
