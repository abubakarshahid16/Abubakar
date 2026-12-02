# ruff: noqa: F811 - pytest fixtures imported from the ready-query and investigation tests are used as parameters
"""A reply written before its search had finished SAYS SO at its top (owner, 2 Dec 2026: "Do not silently generate engineering
conclusions without evidence when retrieval times out. Clearly disclose incomplete investigation and produce only evidence-supported
findings."). The evidence job queued, running or failed; the Claude app's look-through stopped early; a judging sentence with no source in
its point; and no later tidying of the marks drops or moves the line. Invented values only; no model, no network."""

from __future__ import annotations

import json
import zipfile

from app import technical_queries as tq
from app import technical_query_auto as auto
from app import technical_query_jobs as J
from app import technical_query_reply_checks as RC
from app import technical_query_unfinished as U
from app.api import technical_queries as api
from tests.test_h2_draft_race import _prepared
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - the autouse database fixture
)
from tests.test_u16_tq_ready import QUOTE, query  # noqa: F401 - the ready-query fixture
from tests.test_wp009_tq_agent import (  # noqa: F401 - the investigation fixture
    App,
    _route,
    library,
)

RUNNING = ("The evidence search for this query had not finished when this reply was written (it was searching item 2 of 10). "
           "Points may be missing. Wait for the search to finish, then write the reply again.")  # fmt: skip
FAILED = ("The evidence search for this query failed before this reply was written. Points may be missing. "
          "Find the sources again, then write the reply again.")  # fmt: skip
QUEUED = ("The evidence search for this query had not started when this reply was written (it was waiting its turn). "
          "Points may be missing. Wait for the search to finish, then write the reply again.")  # fmt: skip
SOURCED = "1. The contract requires the flange rating shall be class 300 [S1]."


def _reply(answer: str):
    def write(question, **kwargs):
        return {"answer_type": "generated", "answer": answer, "cited": [1], "model": "synthetic-local",
                "passages": [{"document_id": "d1", "page_start": 3, "page_end": 3, "text": QUOTE}]}  # fmt: skip

    return write


def _job(qid: str, scope, **fields) -> None:
    """A second preparation of the query, left in the given state (the first one, by `_prepared`, is done)."""
    job_id = J.enqueue(qid, scope.readable_with_attachments, "u1", False, False)
    if fields:
        J._set(job_id, **fields)


def _draft(item, scope, monkeypatch, answer: str = SOURCED) -> tuple[list[str], dict]:
    monkeypatch.setattr("app.answer.answer", _reply(answer))
    api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
    got = tq.get(item["id"], "u1", False, False)
    return json.loads(got["drafts"][-1]["unresolved_json"]), got


# ------------------------------------------------------------------ the evidence search


def test_a_reply_asked_for_while_the_search_runs_says_how_far_it_got_at_the_top(
    query, monkeypatch
):
    item, scope, _ = query
    _prepared(item, scope, monkeypatch)
    _job(
        item["id"],
        scope,
        state="running",
        progress_done=1,
        progress_total=10,
        label="searching item 2 of 10",
    )
    unresolved, got = _draft(item, scope, monkeypatch)
    assert unresolved[0] == RUNNING  # stored with the draft, first
    assert got["ready"]["unfinished"] == [RUNNING]  # and shown above the reply
    assert RUNNING not in got["ready"]["marks"]  # once, not again among the marks
    assert (
        got["status"] == "awaiting_review" and got["ready"]["reply_stays"] is True
    )  # the job will not replace it: never "being rewritten"


def test_a_reply_after_the_search_finished_carries_no_such_line(query, monkeypatch):
    item, scope, _ = query
    _prepared(item, scope, monkeypatch)
    unresolved, got = _draft(item, scope, monkeypatch)
    assert not any(m.startswith(U.SEARCH_HEAD) for m in unresolved)
    assert got["ready"]["unfinished"] == [] and got["ready"]["reply_stays"] is False


def test_a_reply_after_the_search_failed_says_so(query, monkeypatch):
    item, scope, _ = query
    _prepared(item, scope, monkeypatch)
    _job(
        item["id"],
        scope,
        state="failed",
        error="the evidence could not be prepared; try again",
        label="stopped",
    )
    unresolved, got = _draft(item, scope, monkeypatch)
    assert unresolved[0] == FAILED and got["ready"]["unfinished"] == [FAILED]


def test_a_reply_while_the_search_waits_its_turn_says_it_had_not_started(
    query, monkeypatch
):
    item, scope, _ = query
    _prepared(item, scope, monkeypatch)
    _job(item["id"], scope, label=J.WAITING_WORDS)
    unresolved, _got = _draft(item, scope, monkeypatch)
    assert unresolved[0] == QUEUED


def test_the_job_numbers_are_used_when_its_label_is_not_a_place_and_its_own_draft_step_is_never_unfinished():
    assert "(it was at step 4 of 7)" in U.search_note(
        {"state": "running", "progress_done": 3, "progress_total": 7, "label": "x"}, "d"
    )
    assert "(it had just started)" in U.search_note(
        {"state": "running", "label": "starting"}, "d"
    )
    assert "(it was searching contract 3 of 5)" in U.search_note(
        {"state": "running", "label": "searching contract 3 of 5"}, "d"
    )
    assert (
        U.search_note({"state": "running", "label": J.DRAFTING_LABEL}, J.DRAFTING_LABEL)
        is None
    )  # the search has finished then
    assert (
        U.search_note({"state": "done", "label": "done"}, "d") is None
        and U.search_note(None, "d") is None
    )


# ------------------------------------------------------------------ the Claude app's look-through


def test_a_look_through_that_stopped_early_says_why_in_plain_words(
    library, monkeypatch
):
    item, readable = library
    app = App(
        [[("search_library", {"query": "flush plan"})]]
    )  # one search, then an answer with no finish call
    _route(monkeypatch, item, readable, app)
    got = tq.get(item["id"], "u1", False, True)
    unresolved = json.loads(got["drafts"][-1]["unresolved_json"])
    expected = ("The Claude app stopped looking through the documents before it finished: the Claude app answered without listing the "
                "points it had checked. It did not list the points it had checked. Points may be missing. Write the reply again to look "
                "again.")  # fmt: skip
    assert unresolved[0] == expected and got["ready"]["unfinished"] == [expected]


def test_a_finished_look_through_carries_no_such_line(library, monkeypatch):
    item, readable = library
    finish = (
        "finish",
        {"points": [{"point": "Which flush plan?", "sources": [1], "answered": True}]},
    )
    _route(monkeypatch, item, readable, App([[finish], [finish]]))
    got = tq.get(item["id"], "u1", False, True)
    assert got["ready"]["unfinished"] == []


def test_every_stop_reason_has_plain_words():
    class R:
        def __init__(self, stopped, points=()):
            self.stopped, self.points = stopped, list(points)

    p = [{"point": "x"}]
    assert "its time ran out." in U.look_note(R("its time ran out", p))
    assert "it reached its limit of 8 rounds of searching." in U.look_note(
        R("it reached 8 rounds", p)
    )
    assert "someone pressed Stop." in U.look_note(R("the person stopped it", p))
    assert "the Claude app did not answer in time." in U.look_note(
        R("the Claude app did not answer in time", p)
    )
    assert "It did not list" not in U.look_note(R("its time ran out", p))
    assert U.look_note(R("finished", p)) is None and U.look_note(None) is None


# ------------------------------------------------------------------ only evidence-supported findings


def test_a_conclusion_with_no_source_in_its_point_is_marked_never_shown_as_a_finding():
    reply = ("1. The flange rating is acceptable. The contract requires class 300 [S1].\n"
             "2. The coating thickness is acceptable for this service.\n"
             "3. No source was found for the paint system, so it could not be confirmed.\n"
             "4. COMPANY confirms the change.")  # fmt: skip
    assert RC.unsourced_conclusions(reply) == [
        "The coating thickness is acceptable for this service."
    ]
    marks = auto.reply_marks({"answer": reply}, None)
    assert RC.UNSOURCED_MARK in marks  # the COMPANY position keeps its own mark
    assert (
        RC.CONCLUSION_MARK + "The coating thickness is acceptable for this service."
        in marks
    )
    assert RC.unsourced_conclusions(SOURCED) == []


def test_the_line_stays_at_the_top_whatever_the_reply_checks_add(query, monkeypatch):
    item, scope, _ = query
    _prepared(item, scope, monkeypatch)
    _job(
        item["id"],
        scope,
        state="running",
        progress_done=1,
        progress_total=10,
        label="searching item 2 of 10",
    )
    reply = (
        SOURCED
        + "\n2. The gasket material is suitable for the service.\n\nWhat I'd do: ask the vendor for the gasket datasheet."
    )
    unresolved, got = _draft(item, scope, monkeypatch, reply)
    assert unresolved[0] == RUNNING
    assert any(
        m.startswith(RC.ADVICE_MARK) for m in unresolved[1:]
    )  # the advice taken out of the reply comes after it
    assert any(
        m.startswith(RC.CONCLUSION_MARK) for m in got["ready"]["marks"]
    )  # the unsourced conclusion is shown, marked
    assert got["ready"]["unfinished"] == [RUNNING]
    assert U.first(["a", RUNNING, "b"], RUNNING, None) == [
        RUNNING,
        "a",
        "b",
    ]  # once, first
    # an engineer's own typed reply is the engineer's: no stored line is read back for it
    assert U.stored({"model": None, "unresolved_json": json.dumps([RUNNING])}) == []
    # the team copy of the file says it at its top too, before the reply
    path = __import__("app.technical_query_docx", fromlist=["render"]).render(got)
    with zipfile.ZipFile(path) as z:
        body = z.read("word/document.xml").decode()
    assert body.index(
        "The evidence search for this query had not finished"
    ) < body.index("Proposed answer")
