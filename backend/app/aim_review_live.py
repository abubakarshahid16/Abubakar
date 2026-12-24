"""The live review centre's one read: what a general review has recorded so far, whatever state it is in (W17).

READ-ONLY and built only from what is already stored. No model, no network, no new record, no write:
  * the job's own progress (`jobs.progress_done/progress_label`), the five named steps of the run;
  * the run's own record so far (`aim_runs.identity_json`: the kind it named, the local models it started with);
  * what the library holds for each page of the paper (text layer, recognised text, picture reading, failed recognition): the same
    reader `aim_review_pages` uses, but served while the run is still working, where the finished-only page list answers 409;
  * the list of documents shown before the start (`review_shown`): the readable ones by name, the rest counted, never named;
  * for a run that ended with lines: its findings (stored lines, grouped into the comments of the draft sheet), each with the stage it is
    at and whether a second reader's record is stored for it.

NOTHING IS SIMULATED. A value that is not stored is None and the screen says "Not yet available". Findings exist only after the run's
lines are stored (at its end): while it works there are none, and the answer says so. No finding is ever called approved: the stages are
"preliminary" (a point kept off the sheet) and "draft sheet" (a comment on the draft comment sheet), both under the AI mark until an
engineer signs.
"""

from __future__ import annotations

import json
import re
import sqlite3

from . import aim_review_pages as PG
from . import aim_review_store, aim_review_view, review_shown
from .aim_review import unread

#: The run's five steps in plain English (`aim_review_jobs.STEPS` order): only the one the job row names is "now".
STEP_WORDS = (
    ("read the paper", "Reading the paper's pages"),
    ("name the paper", "Naming the kind of paper and its subject"),
    ("checklist", "Building or reusing the checklist from the rule books"),
    ("judge", "Judging each checklist item against the paper"),
    ("counts", "Counting and checking the result"),
)
#: A step reported by its own name inside one of the five (`aim_review_jobs.SUB_STEPS`): shown as the step it belongs to.
SUB_STEPS = {"answer the questions": "judge"}
ENDED_WITH_LINES = ("done", "stopped")
#: A run that ended without a finished review: what it had reached is shown as stopped or failed, never as completed.
ENDED_UNFINISHED = ("stopped", "failed", "cancelled")
#: A stored sentence may start with its own code ("mcp_not_available: this review was planned ..."): the code is dropped, the sentence stays.
_CODE_PREFIX = re.compile(r"^[A-Za-z_.]+:\s+(?=\S+\s)")
GENERIC_STOP = "The review stopped on an error and was not retried; start it again."


def plain_stop(reason) -> str | None:
    """The sentence a person sees for why a run ended early: an account refusal's own words, a stored sentence as it is, and for
    anything that is only a technical code (a class name, a snake_case code) a generic sentence, never the code itself."""
    from . import aim_review_gate

    said = str(reason or "").strip()
    if not said:
        return None
    words = aim_review_gate.account_words(said)
    if words:
        return words
    # a reason is a CODE only when the whole string is one token ("StepTimeLimit", "review_process_ended"); any sentence is shown as written
    if not re.search(r"\s", said):
        return GENERIC_STOP
    return _CODE_PREFIX.sub("", said, count=1)


PENDING, TEXT, PICTURE, BOTH, PARTIAL, CONFIRM, FAILED = (
    "pending", "text_read", "picture_read", "text_and_picture_read", "partly_understood", "requires_confirmation", "failed",
)  # fmt: skip

MAX_FINDINGS = 300
BOUNDARY = "this paper, this review"


def _job(conn, run_id: str) -> dict | None:
    row = conn.execute(
        "SELECT id, state, progress_done, progress_total, progress_label, cancel_requested, started_at, updated_at"
        " FROM jobs WHERE review_run_id = ? ORDER BY started_at DESC LIMIT 1",
        (run_id,),
    ).fetchone()
    if row is None:
        return None
    return {
        "id": row["id"], "state": row["state"], "label": row["progress_label"], "done": row["progress_done"],
        "total": row["progress_total"], "cancel_requested": bool(row["cancel_requested"]),
        "started_at": row["started_at"], "updated_at": row["updated_at"],
    }  # fmt: skip


def _steps(job: dict | None, status: str) -> list[dict]:
    """The five steps with the state the job row supports: steps before the recorded one are finished, the recorded one works."""
    label = SUB_STEPS.get((job or {}).get("label"), (job or {}).get("label"))
    now = next((i for i, (code, _w) in enumerate(STEP_WORDS) if code == label), None)
    out = []
    for i, (code, words) in enumerate(STEP_WORDS):
        if status == "done":
            state = "completed"  # only a finished review completes every step
        elif now is None:
            state = "pending"  # queued, or a label the five names do not hold: nothing is claimed
        else:
            state = (
                "completed"
                if i < now
                else ("failed" if status == "failed" else "stopped")
                if i == now and status in ENDED_UNFINISHED
                else "active"
                if i == now and status == "running"
                else "pending"
            )
        out.append({"id": code, "words": words, "state": state})
    return out


def _page_states(
    conn, run: dict, finished: bool, points: list[dict], comments: list[dict]
) -> tuple[list[dict], dict]:
    paper_id = str(run["paper_document_id"])
    lib = PG._library(conn, paper_id)
    doc = conn.execute(
        "SELECT page_count FROM documents WHERE id = ?", (paper_id,)
    ).fetchone()
    calls = aim_review_view._json(run.get("calls_json"), []) if finished else []
    items = unread.from_calls(calls) if finished else []
    by_page = {
        int(i["where"].split()[1]): i for i in items if i["where"].startswith("page ")
    }
    last = max([int((doc["page_count"] if doc else 0) or 0), *lib["text"], *by_page, 0])
    cited = PG._comment_pages(comments)
    asked = {
        p["page"]
        for p in points
        if aim_review_store.asks(p.get("shown_label"))
        and isinstance(p.get("page"), int)
    }
    failed_ocr = {n for n, (err, _c) in lib["ocr"].items() if err}
    pages = []
    for n in range(1, last + 1):
        chars = lib["text"].get(n, 0)
        ocr_error, ocr_chars = lib["ocr"].get(n, ("no row", 0))
        text_by = None
        if lib["native"].get(n) == "text" and chars >= unread.MIN_PAGE_CHARS:
            text_by = "text layer"
        elif ocr_error is None and ocr_chars >= unread.MIN_PAGE_CHARS:
            text_by = "recognised text"
        elif chars >= unread.MIN_PAGE_CHARS:
            text_by = "text"
        picture = n in lib["pictures"]
        item = by_page.get(n)
        part = bool(item) and item["why"] in unread.PART_READ
        recorded_unread = (
            bool(item) and not part and item["why"] not in unread.CONNECTIONS
        )
        state = (
            BOTH
            if text_by and picture
            else TEXT
            if text_by
            else PICTURE
            if picture
            else PENDING
        )
        if finished and (recorded_unread or state == PENDING):
            state = FAILED
        elif not finished and state == PENDING and n in failed_ocr:
            state = FAILED  # the local recognition itself stored an error for this page
        elif (part or n in lib["partly"]) and state != PENDING:
            state = PARTIAL
        if finished and n in asked and state in (TEXT, PICTURE, BOTH, PARTIAL):
            state = CONFIRM
        pages.append({
            "page": n, "state": state, "text_by": text_by, "picture_read": picture,
            "why": unread.WHY_WORDS.get(item["why"], "no reading came back") if recorded_unread else None,
            "findings": cited.get(n, 0), "tags": lib["tags"].get(n, 0),
        })  # fmt: skip
    counts = {
        "pages": len(pages),
        "text_read": sum(1 for p in pages if p["text_by"]),
        "picture_read": sum(1 for p in pages if p["picture_read"]),
    }
    for key, state in (
        ("failed", FAILED),
        ("pending", PENDING),
        ("partly", PARTIAL),
        ("requires_confirmation", CONFIRM),
    ):
        counts[key] = sum(1 for p in pages if p["state"] == state)
    return pages, counts


def _shown(conn, run_id: str, scope) -> dict:
    """The documents shown before the start that the caller may read, by name; the rest counted, never named."""
    try:
        ids = review_shown.shown_ids(conn, run_id)
    except sqlite3.Error:
        ids = None
    if ids is None:
        return {"recorded": False, "documents": [], "not_readable": 0}
    docs, hidden = [], 0
    for doc_id in sorted(ids):
        row = conn.execute(
            "SELECT filename, display_name FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        if row is None or (scope is not None and not scope.may_read(doc_id)):
            hidden += 1
        else:
            docs.append({"id": doc_id, "title": row["display_name"] or row["filename"]})
    return {"recorded": True, "documents": docs, "not_readable": hidden}


def _finding(c: dict, stage: str) -> dict:
    """One stored point or comment as the centre lists it. `independent_check`: what the run stored about a second reader (None: nothing)."""
    note = str(c.get("code_note") or "")
    readers = c.get("readers")
    if "readers differ" in note:
        checked = "readers_differ"
    elif "two readers agree" in note:
        checked = "agree"
    elif isinstance(readers, dict) and (readers.get("first") or readers.get("second")):
        checked = "second_reader"
    else:
        checked = None
    pages = (
        c.get("pages")
        if isinstance(c.get("pages"), list)
        else ([c["page"]] if isinstance(c.get("page"), int) else [])
    )
    return {
        "n": c.get("n"), "title": c.get("field") or c.get("topic") or c.get("label") or "",
        "pages": [p for p in pages if isinstance(p, int)], "classification": c.get("shown_label") or "",
        "standard": c.get("standard") or "", "clause": c.get("clause") or "", "source": c.get("source") or "",
        "quote_found": (not c.get("quote_unverified")) if c.get("quote") else None,
        "compared_by_code": c.get("compare_kind") or "", "independent_check": checked, "stage": stage,
    }  # fmt: skip


def _capabilities(
    steps: list[dict],
    counts: dict,
    status: str,
    view: dict | None,
    findings: list[dict],
) -> list[dict]:
    """Only what the stored records show was used: each with its status and the record it rests on."""
    by = {s["id"]: s["state"] for s in steps}
    out = []

    def add(cid: str, words: str, state: str, basis: str) -> None:
        out.append({"id": cid, "words": words, "state": state, "basis": basis})

    n = counts["pages"]
    if n:
        held = f"text held for {counts['text_read']} of {n} pages"
        if counts["failed"] and status in ENDED_WITH_LINES:
            add(
                "text",
                "Text in the library",
                "requires_confirmation",
                f"{held}; {counts['failed']} not read",
            )
        elif counts["text_read"] == n:
            add("text", "Text in the library", "completed", held)
        else:
            add(
                "text",
                "Text in the library",
                "active" if by["read the paper"] == "active" else "pending",
                held,
            )
    if counts["picture_read"]:
        add("picture", "Picture readings in the library", "active" if by["read the paper"] == "active" else "completed",
            f"{counts['picture_read']} page picture readings held (they may predate this review)")  # fmt: skip
    elif status in ENDED_WITH_LINES:
        add(
            "picture",
            "Picture readings in the library",
            "not_required",
            "no page picture reading is stored for this paper",
        )
    if view is not None:
        books = len(view.get("books") or []) + int(view.get("books_not_readable") or 0)
        add("standards", "Rule books", "completed" if books else "requires_confirmation",
            f"{books} rule book(s) recorded as used" if books else "no rule book is recorded as used")  # fmt: skip
    elif by["checklist"] in ("active", "completed"):
        add(
            "standards",
            "Rule books",
            by["checklist"],
            "the books used are recorded when the run ends",
        )
    add("checklist", "Checklist", by["checklist"], "the job's own step record")
    add(
        "judging", "Judging against the paper", by["judge"], "the job's own step record"
    )
    checked = sum(1 for f in findings if f["independent_check"])
    if checked:
        add(
            "independent",
            "Second reading",
            "completed",
            f"{checked} of {len(findings)} findings carry a second reader's record",
        )
    return out


def _ended_note(conn, run: dict, status: str) -> str | None:
    """Why a run ended the way it did, in plain words: the cancel note of a run that finished with its points (#2201), or the plain
    sentence for a stopped, failed or cancelled run. Never a raw error code."""
    if status == "done":
        row = conn.execute(
            "SELECT outcome_json FROM review_runs WHERE id = ?", (run["run_id"],)
        ).fetchone()
        try:
            note = (json.loads(row["outcome_json"] or "{}") if row else {}).get(
                "cancel_note"
            )
        except ValueError:
            note = None
        return str(note) if note else None
    if status in ENDED_UNFINISHED:
        return plain_stop(run.get("stop_reason")) or (
            "This review was cancelled before it finished."
            if status == "cancelled"
            else None
        )
    return None


def build(conn, run: dict, scope=None) -> dict:
    """The live centre's answer for ONE stored general run, in any state (the caller has checked the run and its paper are readable)."""
    run_id = str(run["run_id"])
    paper_id = str(run["paper_document_id"])
    status = str(run.get("status") or "")
    finished = status in ENDED_WITH_LINES
    job = _job(conn, run_id)
    view = None
    ended = status in ENDED_UNFINISHED or finished
    if finished:
        try:
            view = aim_review_view.build(conn, run, scope)
        except aim_review_view.NotFinished:
            view = None
    points = view["points"] if view else []
    comments = view["comments"] if view else []
    pages, counts = _page_states(conn, run, finished, points, comments)
    identity = aim_review_view._json(run.get("identity_json"), {})
    steps = _steps(job, status)
    findings: list[dict] = []
    total = 0
    by_stage = None
    if view is not None:
        sent = {n for c in comments for n in (c.get("lines") or [c.get("n")])}
        every = [_finding(c, "draft_sheet") for c in comments] + [
            _finding(p, "preliminary") for p in points if p["n"] not in sent
        ]
        total, findings = len(every), every[:MAX_FINDINGS]
        by_stage = {
            "draft_sheet": sum(1 for f in every if f["stage"] == "draft_sheet"),
            "preliminary": sum(1 for f in every if f["stage"] == "preliminary"),
        }
    doc = conn.execute(
        "SELECT filename, display_name, page_count FROM documents WHERE id = ?",
        (paper_id,),
    ).fetchone()
    now = (
        next(
            (
                w
                for code, w in STEP_WORDS
                if job and code == SUB_STEPS.get(job["label"], job["label"])
            ),
            None,
        )
        if status == "running"
        else None
    )
    activity = []
    if status == "queued":
        activity.append({"words": "Waiting to start", "source": "run status"})
    if now:
        activity.append({"words": now, "source": "job progress"})
    if identity.get("kind"):
        named = ", ".join(
            str(identity[k]) for k in ("kind", "equipment_type") if identity.get(k)
        )
        activity.append(
            {"words": f"The review named this paper: {named}", "source": "run record"}
        )
    if identity.get("local_models"):
        activity.append(
            {
                "words": "Local model in use: "
                + ", ".join(map(str, identity["local_models"])),
                "source": "run record",
            }
        )
    sources: dict = {"shown": _shown(conn, run_id, scope)}
    if view is not None:
        sources.update({
            "used": [{"id": b["id"], "title": b["title"], "why": b["why"]} for b in view["books"]], "used_not_readable": view["books_not_readable"], "not_held": [{"name": b.get("name"), "why": b.get("why")} for b in view["not_held"]],
            "kept_out": [{k: b.get(k) for k in ("name", "why", "reason")} for b in view["books_kept_out"]],
            "needs_confirmation": {k: view["unlisted_books"].get(k) for k in ("count", "sentence")}, "references": [{k: r.get(k) for k in ("part", "title", "status", "reason")} for r in view["references"]],
        })  # fmt: skip
    return {
        "run_id": run_id, "status": status, "finished": finished, "ended": ended,
        "ended_note": _ended_note(conn, run, status), "findings_by_stage": by_stage, "boundary": BOUNDARY,
        "paper": {
            "document_id": paper_id, "title": (doc["display_name"] or doc["filename"]) if doc else None,
            "page_count": doc["page_count"] if doc else None, "kind": identity.get("kind"),
            "equipment_type": identity.get("equipment_type"), "revision": None,  # no revision is stored: "Not yet available"
        },
        "job": job, "steps": steps, "activity": activity, "pages": pages, "counts": counts,
        "capabilities": _capabilities(steps, counts, status, view, findings), "sources": sources,
        "findings": findings, "findings_total": total if finished else None,
        "findings_note": None if finished else "Findings are stored when the review ends; none exist yet.",
        "elapsed": {"started_at": job["started_at"] if job else None, "seconds": run.get("seconds")},
        "remaining": None,  # no reliable estimate is stored: the screen says so
    }  # fmt: skip
