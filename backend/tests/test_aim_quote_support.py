"""S4d, does the quote show the claim (2 Dec 2026: a sent comment asked the contractor to "state" a limit and quoted the clause that
states it; the quote check proved only that the words stand on the page). Invented paper; no model, no socket, no paid call.

The reader runs on the connected Claude app lane only, is given the claim, the quote and the quote's own sentence (no other paper
text), and may only MARK or HOLD a line: "not" is noted, one retry asks for words that show the claim, and a line whose retry
fails is held for the engineer. Code's own pre-filters only order the lines and add to a note; they never hold a line."""

from __future__ import annotations

import pytest

from app import aim_review
from app.aim_review import support as Q
from app.aim_review.engine import Meter, StepFailed, to_line
from app.aim_review.paper import Paper
from app.config import settings

SUBST = (
    "A junior checker may be used in place of a checker only if more than two checkers of one trade are needed "
    "under the order."
)
PAGES = {
    1: "4.1 Checkers: a checker shall have 6 years of work in the trade.\n"
    + SUBST
    + "\n4.3 Records shall be kept.\n",
    2: "OTHER-PAGE-SENTINEL words that the reader must never be given in its question.\n",
}
DOC = Paper(paper_id="doc_supp", pages=PAGES)
FRAGMENT = "more than two checkers of one trade are needed under the"  # the tail of the substitution sentence
FULL = "A junior checker may be used in place of a checker only if more than two checkers of one trade are needed"
MODEL = "claude-sonnet-5-5"


def _line(**over):
    return {"item_id": "C01", "field": "junior checker substitution", "label": "Question", "page": 1, "quote": FRAGMENT,
            "comment": "A junior checker may replace a checker with 6 years. State the substitution limit.",
            "code": "", "source": "not from a held standard", "code_compare": None, "deferred": False, "ask": "concern",
            **over}  # fmt: skip


class _App:
    """A stand-in for the connected Claude app (`host_model.HostModel`): same `ask` contract, `engine` claude_mcp."""

    engine = "claude_mcp"

    def __init__(self, reads=None, retry=None, reread=None, fail=None):
        self.reads, self.retry, self.reread, self.fail = (
            reads or {},
            retry,
            reread,
            fail or {},
        )
        self.asked, self.meter = [], Meter(cap=0.0)

    def ask(self, **kw):
        self.asked.append(kw)
        step = kw["step"]
        if step in self.fail:
            raise StepFailed(f"{step}: {self.fail[step]}")
        if step == Q.RETRY_STEP:
            return {"quotes": self.retry or []}
        reads = (
            self.reads
            if sum(1 for a in self.asked if a["step"] == Q.STEP) == 1
            else (self.reread or {})
        )
        return {
            "supports": [
                {"n": n, "answer": a, "reason": "invented reason"}
                for n, a in reads.items()
            ]
        }


class _Api(_App):
    engine = "claude_api"


def _held(d):
    return aim_review.held_for_engineer(to_line(1, d))


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setattr(settings, "aim_quote_support_enabled", True)


# ----------------------------------------------------------------- the failing shape


def test_a_state_x_claim_quoting_the_clause_that_states_x_is_noted_retried_and_held():
    lines = [_line()]
    app = _App(reads={1: "not"}, retry=[{"n": 1, "page": 1, "quote": ""}])
    counts = Q.s4d_support(app, DOC, lines, MODEL)
    d = lines[0]
    assert [a["step"] for a in app.asked] == [Q.STEP, Q.RETRY_STEP]
    assert aim_review.QUOTE_NOT_SHOWN in d["code"] and _held(d)
    assert "the quote does not show the claim" in d["code"]
    assert (
        d["label"] == "Question"
        and d["quote"] == FRAGMENT
        and d["comment"] == _line()["comment"]
    )
    assert aim_review.sendable(to_line(1, d))  # held for the engineer, never lost
    assert counts["not"] == 1 and counts["held"] == 1 and counts["corrected"] == 0


def test_a_retry_whose_quote_code_cannot_find_or_whose_reread_says_not_still_holds():
    for retry, reread in (
        (
            [
                {
                    "n": 1,
                    "page": 1,
                    "quote": "words that stand on no page of the paper at all",
                }
            ],
            {
                1: "supported"
            },  # the reader would agree, but code cannot find the words: never swapped in
        ),
        (
            [{"n": 1, "page": 2, "quote": FULL}],
            {1: "supported"},
        ),  # words of page 1 named as page 2: not on THAT page
        ([{"n": 1, "page": 1, "quote": FULL}], {1: "not"}),
        (
            [{"n": 1, "page": 1, "quote": FULL}],
            {1: "partly"},
        ),  # weaker evidence: held, never swapped in
        (
            [{"n": 1, "page": 1, "quote": FRAGMENT}],
            {1: "supported"},
        ),  # the same quote again is no correction
        (
            [{"n": 1, "page": 1, "quote": "junior checker ... two checkers"}],
            {1: "supported"},
        ),  # a "..." quote
    ):
        lines = [_line()]
        Q.s4d_support(
            _App(reads={1: "not"}, retry=retry, reread=reread), DOC, lines, MODEL
        )
        assert _held(lines[0]), retry
        assert lines[0]["quote"] == FRAGMENT and lines[0]["page"] == 1, retry


def test_the_retry_declares_the_paper_and_the_lines_books_and_sends_only_the_paper_block():
    from app.aim_review.steps import paper_block

    line = _line(
        book_document_id="doc_book_z",
        named_books=[{"id": "doc_sched_y", "name": "Invented Schedule Y"}],
    )
    app = _App(reads={1: "not"}, retry=[])
    Q.s4d_support(app, DOC, [line], MODEL)
    (retry,) = [a for a in app.asked if a["step"] == Q.RETRY_STEP]
    assert retry["carries"] == {"doc_supp", "doc_book_z", "doc_sched_y"}
    assert retry["cached"] == paper_block(DOC) and retry["system"] == ""
    assert (
        "OTHER-PAGE-SENTINEL" not in retry["prompt"]
    )  # the paper goes as the material, once


def test_the_app_lane_refuses_material_that_declares_no_document(tmp_path, monkeypatch):
    from app.aim_review.host_model import HostModel

    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    host = HostModel(root=tmp_path, timeout=0.1)
    with pytest.raises(StepFailed, match="undeclared_paper"):
        host.ask(step=Q.RETRY_STEP, model=MODEL, system="", cached="some paper text", prompt="p", carries=set(),
                 max_tokens=10)  # fmt: skip
    assert not list(tmp_path.rglob("*.json"))  # nothing was written


def test_held_lines_land_in_the_items_to_confirm_and_the_counts_hold():
    from app import aim_review_view as V
    from app.aim_review.engine import to_line

    held, kept = (
        _line(),
        _line(
            item_id="C02",
            quote=FULL,
            comment="Junior checkers may replace checkers. Confirm the supervision.",
        ),
    )
    Q.s4d_support(
        _App(reads={1: "not", 2: "supported"}, retry=[]), DOC, [held, kept], MODEL
    )
    rows = [to_line(n, d) for n, d in enumerate([held, kept], 1)]
    points = [V.line_view(r, n) for n, r in enumerate(rows, 1)]
    comments, confirm = V.comments_and_confirmations(points)
    sent = [n for c in comments for n in c.get("lines") or [c["n"]]]
    to_confirm = [n for c in confirm for n in c.get("lines") or [c["n"]]]
    assert to_confirm == [1] and sent == [2]
    assert sorted(sent + to_confirm) == [1, 2]  # every sent line in exactly one of them


def test_a_failed_retry_holds_the_line_and_says_the_retry_did_not_run():
    from app.aim_review import faults

    lines, calls = [_line()], []
    with faults.recording(calls):
        Q.s4d_support(
            _App(reads={1: "not"}, fail={Q.RETRY_STEP: "host_timeout"}),
            DOC,
            lines,
            MODEL,
        )
    assert _held(lines[0])
    assert any(c.step == Q.RETRY_STEP and "not applied" in c.code for c in calls)


def test_a_retry_that_finds_words_showing_the_claim_corrects_the_quote_and_does_not_hold():
    lines = [_line()]
    app = _App(
        reads={1: "not"},
        retry=[{"n": 1, "page": 1, "quote": FULL}],
        reread={1: "supported"},
    )
    counts = Q.s4d_support(app, DOC, lines, MODEL)
    d = lines[0]
    assert d["quote"] == FULL and d["page"] == 1 and not _held(d)
    assert aim_review.QUOTE_NOT_SHOWN not in d["code"] and "corrected" in d["code"]
    assert d["label"] == "Question" and counts["corrected"] == 1 and counts["held"] == 0


# ----------------------------------------------------------------- what passes


def test_a_supporting_quote_passes_unchanged():
    lines = [
        _line(
            quote=FULL,
            comment="Junior checkers may replace checkers. Confirm the supervision.",
        )
    ]
    before = dict(lines[0])
    Q.s4d_support(_App(reads={1: "supported"}), DOC, lines, MODEL)
    assert lines[0] == before


def test_an_absence_claim_with_a_place_marker_quote_passes_and_the_reader_is_told_so():
    marker = "4.3 Records shall be kept."
    lines = [
        _line(
            field="record retention",
            quote=marker,
            comment="No retention period is stated. State it.",
        )
    ]
    before = dict(lines[0])
    Q.s4d_support(_App(reads={1: "supported"}), DOC, lines, MODEL)
    assert lines[0] == before
    assert "place where it would be stated" in Q.READ_TASK


def test_partly_is_a_note_only_never_a_hold():
    lines = [_line()]
    Q.s4d_support(_App(reads={1: "partly"}), DOC, lines, MODEL)
    assert "shows part of the claim" in lines[0]["code"] and not _held(lines[0])


def test_code_pre_filters_never_hold_or_note_a_line_the_reader_supports():
    """The claim's figure ("6") is not in the quote and few field words are: code flags it, yet only the reader's "not" acts."""
    d = _line()
    assert Q.code_flags(d)  # both pre-filters see the fragment
    lines = [d]
    Q.s4d_support(_App(reads={1: "supported"}), DOC, lines, MODEL)
    assert lines[0]["code"] == "" and not _held(lines[0])


def test_code_flags_only_order_the_lines():
    plain = _line(
        quote=FULL,
        comment="Junior checkers may replace checkers. Confirm the supervision.",
        item_id="C02",
    )
    app = _App(reads={})
    Q.s4d_support(app, DOC, [plain, _line()], MODEL)
    prompt = app.asked[0]["prompt"]
    assert prompt.index('"n": 2') < prompt.index(
        '"n": 1'
    )  # the flagged line is read first


# ----------------------------------------------------------------- never raises confidence


@pytest.mark.parametrize("answer", ["supported", "partly", "not", "pass", ""])
def test_no_answer_changes_a_label_or_removes_a_note(answer):
    lines = [_line(label="AI opinion", code="two readers agree")]
    Q.s4d_support(_App(reads={1: answer}, retry=[]), DOC, lines, MODEL)
    assert lines[0]["label"] == "AI opinion" and lines[0]["code"].startswith(
        "two readers agree"
    )


def test_a_failed_reader_changes_nothing_and_is_disclosed():
    from app.aim_review import faults

    lines, calls = [_line()], []
    with faults.recording(calls):
        Q.s4d_support(_App(fail={Q.STEP: "no_json"}), DOC, lines, MODEL)
    assert lines[0]["code"] == "" and not _held(lines[0])
    assert any(
        c.step == Q.STEP and c.code == "quote support reader not applied: no_json"
        for c in calls
    )


# ----------------------------------------------------------------- the lane and the switch


@pytest.mark.parametrize("model", [_Api(reads={1: "not"}), None])
def test_off_the_connected_app_lane_nothing_is_asked_and_the_run_says_so(model):
    from app.aim_review import budget, faults
    from app.aim_review.fake import FakeModel

    lines, calls = [_line()], []
    model = model or FakeModel(
        answers={Q.STEP: {"supports": [{"n": 1, "answer": "not"}]}}
    )
    with faults.recording(calls):
        Q.s4d_support(model, DOC, lines, MODEL)
    assert not getattr(model, "asked", []) and lines[0]["code"] == ""
    assert [c.code for c in calls] == [
        f"quote support reader not applied: {Q.NOT_APP_LANE}"
    ]
    with (
        budget.using(budget.LOCAL),
        faults.recording(calls := []),
    ):  # Local only: never asked, said once
        app = _App(reads={1: "not"})
        Q.s4d_support(app, DOC, [_line()], MODEL)
    assert app.asked == [] and len(calls) == 1


def test_the_way_back_switch_off_asks_nothing_and_records_nothing(monkeypatch):
    from app.aim_review import faults

    monkeypatch.setattr(settings, "aim_quote_support_enabled", False)
    app, calls = _App(reads={1: "not"}), []
    with faults.recording(calls):
        assert Q.s4d_support(app, DOC, [_line()], MODEL) == {}
    assert app.asked == [] and calls == []


def test_the_reader_gets_only_the_claim_the_quote_and_its_sentence():
    app = _App(reads={})
    Q.s4d_support(app, DOC, [_line(book_document_id="doc_book_z")], MODEL)
    ask = app.asked[0]
    assert ask["cached"] is None and ask["step"] == Q.STEP
    assert (
        "OTHER-PAGE-SENTINEL" not in ask["prompt"]
        and "4.3 Records" not in ask["prompt"]
    )
    assert SUBST.split(" only if")[0] in ask["prompt"]  # the quote's own sentence
    assert ask["carries"] == {"doc_supp", "doc_book_z"}


def test_only_sent_lines_with_a_found_quote_and_nothing_code_compared_are_offered():
    lines = [
        _line(),  # 1 offered (a Question)
        _line(label="AI opinion"),  # 2 offered
        _line(label="Met"),  # never: a verdict is code's or held already
        _line(label="Does not apply"),
        _line(code_compare={"result": "fail", "read_from": "verified quotes"}),
        _line(deferred=True),
        _line(quote="", quote_unverified=FRAGMENT),
        _line(comment=""),
        _line(code="edited: repeats line 1"),  # not sent
        _line(code=aim_review.STATED_NOT_VERIFIED),  # already held
    ]
    assert list(Q.offered(lines)) == [1, 2]


def test_sentence_of_is_bounded_and_falls_back_to_the_quote():
    assert Q.sentence_of(FRAGMENT, PAGES[1]).startswith("A junior checker may be used")
    assert "4.3" not in Q.sentence_of(
        FRAGMENT, PAGES[1]
    ) and "4.1" not in Q.sentence_of(FRAGMENT, PAGES[1])
    assert Q.sentence_of("words not on the page", PAGES[1]) == "words not on the page"
    long = "word " * 400 + FRAGMENT + " word" * 400
    assert len(Q.sentence_of(FRAGMENT, long)) <= len(FRAGMENT) + 2 * Q.SENTENCE_SIDE + 2


def test_the_held_mark_is_a_held_mark_and_never_a_not_sent_note():
    assert aim_review.QUOTE_NOT_SHOWN in aim_review.HELD_MARKS
    assert aim_review.QUOTE_NOT_SHOWN not in aim_review.NOT_SENT_NOTES
    for label in ("Question", "AI opinion", "Not met"):
        assert aim_review.held_for_engineer(
            {"label": label, "code_note": aim_review.QUOTE_NOT_SHOWN}
        )


# ----------------------------------------------------------------- in a run


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    from tests.test_aim_method_helpers import open_aim_db

    yield from open_aim_db(tmp_path, monkeypatch)


def _run(aim_db, model):
    from tests.test_aim_method_helpers import BOOK_A, BOOK_B, PAPER, MemoryStore

    return aim_review.run(aim_db, run_id="run_support", paper_id=PAPER, allowed_books=frozenset({BOOK_A, BOOK_B}),
                          store=MemoryStore(), max_usd=5.0, model=model)  # fmt: skip


def test_a_run_on_the_app_lane_asks_the_reader_after_the_editor(aim_db):
    from app.aim_review.fake import FakeModel

    class _AppFake(FakeModel):
        engine = "claude_mcp"

        def names(self):
            return []

    model = _AppFake(
        kind="datasheet", subject_key="test_item", answers={Q.STEP: {"supports": []}}
    )
    r = _run(aim_db, model)
    steps = [c["step"] for c in model.asked]
    assert (
        r.status == "done"
        and Q.STEP in steps
        and steps.index("aim_edit") < steps.index(Q.STEP)
    )
    assert any(
        c["step"] == Q.STEP and c["model"] == "code" and c["ok"] for c in r.calls
    )  # its counts


def test_a_run_off_the_app_lane_never_asks_and_its_calls_say_so(aim_db):
    from app.aim_review.fake import FakeModel

    model = FakeModel(kind="datasheet", subject_key="test_item")
    r = _run(aim_db, model)
    assert Q.STEP not in [c["step"] for c in model.asked]
    assert [c["code"] for c in r.calls if c["step"] == Q.STEP] == [
        f"quote support reader not applied: {Q.NOT_APP_LANE}"
    ]
