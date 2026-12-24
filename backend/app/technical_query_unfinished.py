"""A query reply written before its search had finished SAYS SO, at the top, stored with the reply (owner, 2 Dec 2026: "Do not silently
generate engineering conclusions without evidence when retrieval times out. Clearly disclose incomplete investigation and produce only
evidence-supported findings.").

Two ways a reply can rest on an unfinished search:

  1. THE EVIDENCE SEARCH. The query's preparation job (`technical_query_jobs`) searches each numbered request of the query; a person may
     ask for a reply while that job is queued or running, or after it failed. The line names how far the job had got, from the job's own
     progress label ("it was searching item 2 of 10"), and what to do.
  2. THE CLAUDE APP'S LOOK-THROUGH (`technical_query_agent`). It can stop before it finished: its time ran out, it reached its rounds or
     its reading limit, the app did not answer, a person stopped it. The line says why in plain words.

The lines go FIRST in the draft's stored list (`first`) and are read back by `stored`, so no later tidying of the reply's marks drops them
or moves them below another mark. The reply is still written and kept: the engineer may need it now, and nothing goes to a contractor
before an engineer approves it. Code words only (the job's progress label and the investigation's stop reason are written by code, never
taken from a document); nothing is sent anywhere.
"""

from __future__ import annotations

import json
import re
from typing import Any

#: The opening of every line here: a stored line is recognised by it.
SEARCH_HEAD = "The evidence search for this query"
LOOK_HEAD = "The Claude app stopped looking through the documents before it finished"
#: The failed search when every source the reply used was added by hand (`added_by_hand`).
HAND_HEAD = "The automatic search for this query failed"
HEADS = (SEARCH_HEAD, LOOK_HEAD, HAND_HEAD)
AFTER = "Points may be missing."
_WAIT = "Wait for the search to finish, then write the reply again."
#: The job's own drafting step, after its search has finished: a draft it writes is never "unfinished".
_PLACE = re.compile(
    r"^(?:reading attachment page|searching contract|searching item) \d+ of \d+$"
)

#: The investigation's stop reasons (`technical_query_agent`, `agentic_rag`) in plain words; an unknown one is shown as written.
_WHY = {
    "the person stopped it": "someone pressed Stop",
    "its time ran out": "its time ran out",
    "it reached its reading limit": "it had read as much as one reply may read",
    "a review step needed the Claude app": "a document review needed the Claude app",
    "the app answered without calling finish": "the Claude app answered without listing the points it had checked",
    "two rounds brought nothing new": "two more rounds of searching found nothing new",
    "the Claude app did not answer in time": "the Claude app did not answer in time",
    "the Claude app could not be reached": "the Claude app could not be reached",
    "a document may not be sent to the Claude app": "a document it needed may not be sent to the Claude app",
    "an error": "an error stopped it",
}
_ROUNDS = re.compile(r"^it reached (\d+) rounds$")


def search_note(
    job: dict[str, Any] | None, drafting_label: str, *, used=(), by_hand=frozenset()
) -> str | None:
    """The line for a reply asked for while the query's evidence job is queued or running, or after it failed; None when the latest job
    is done (or there is none: the engineer's own kept sources stand). `drafting_label` is the job's label while it writes its own draft
    after the search (the search has finished then). `used`: the ids of the sources the reply was written from; `by_hand`: the ids of
    the query's sources a person added (`added_by_hand`): a failed search whose reply used only those says exactly that."""
    if not job:
        return None
    state, label = job.get("state"), str(job.get("label") or "").strip()
    if state == "failed":
        if used and set(used) <= set(by_hand):
            return f"{HAND_HEAD}; only the sources added by hand were used. {AFTER} Find the sources again, then write the reply again."
        return f"{SEARCH_HEAD} failed before this reply was written. {AFTER} Find the sources again, then write the reply again."
    if state == "queued":
        return f"{SEARCH_HEAD} had not started when this reply was written (it was waiting its turn). {AFTER} {_WAIT}"
    if state != "running" or label == drafting_label:
        return None
    done, total = (
        int(job.get("progress_done") or 0),
        int(job.get("progress_total") or 0),
    )
    if _PLACE.match(label):  # the job's own words: "searching item 2 of 10"
        where = f"it was {label}"
    elif total > 0:
        where = f"it was at step {min(done + 1, total)} of {total}"
    else:
        where = "it had just started"
    return f"{SEARCH_HEAD} had not finished when this reply was written ({where}). {AFTER} {_WAIT}"


def finished_meanwhile(
    before: dict[str, Any] | None, after: dict[str, Any] | None, drafting_label: str
) -> bool:
    """The search was unfinished when the reply was asked for and has finished since (the look-through can take minutes): the reply is
    then written from the finished search, and says nothing about it."""
    return (
        search_note(before, drafting_label) is not None
        and search_note(after, drafting_label) is None
    )


def added_by_hand(conn, query_id: str) -> frozenset[str]:
    """The ids of the query's sources a person added (`technical_queries.add_evidence` records each in the query's history)."""
    rows = conn.execute(
        "SELECT detail FROM query_events WHERE query_id=? AND event='evidence_added'",
        (query_id,),
    ).fetchall()
    return frozenset(
        m.group(1)
        for r in rows
        if (m := re.match(r"evidence=([^;]+)", str(r[0] or "")))
    )


def look_note(result: Any) -> str | None:
    """The line for a reply whose Claude-app look-through stopped before it finished; None when it finished or did not run."""
    stopped = (
        str(getattr(result, "stopped", "finished") or "finished")
        if result is not None
        else "finished"
    )
    if stopped == "finished":
        return None
    rounds = _ROUNDS.match(stopped)
    why = (
        f"it reached its limit of {rounds.group(1)} rounds of searching"
        if rounds
        else _WHY.get("an error" if stopped.startswith("an error") else stopped, stopped)
    )
    unchecked = (
        ""
        if getattr(result, "points", None)
        else " It did not list the points it had checked."
    )
    return (
        f"{LOOK_HEAD}: {why}.{unchecked} {AFTER} Write the reply again to look again."
    )


def first(unresolved: list[str], *notes: str | None) -> list[str]:
    """The draft's stored list with the disclosure lines at the top, each once."""
    top = [n for n in dict.fromkeys(notes) if n]
    return top + [m for m in unresolved if m not in top]


def stored(draft: dict[str, Any] | None) -> list[str]:
    """The disclosure lines a model's draft was written with, in their stored order, on an engineer's edit of it too; [] for none."""
    from .technical_query_checked import edited

    if not draft or not (draft.get("model") or edited(draft)):
        return []
    try:
        kept = json.loads(draft.get("unresolved_json") or "[]")
    except ValueError:
        return []
    return (
        [m for m in kept if isinstance(m, str) and m.startswith(HEADS)]
        if isinstance(kept, list)
        else []
    )
