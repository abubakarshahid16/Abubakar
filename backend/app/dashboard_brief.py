"""THE DASHBOARD'S BRIEF (owner, 24 Dec 2026: the Dashboard "doesn't show any intelligence or insights"): what needs a person, by when,
how far the reading is, what arrived and what changed, in one answer.

NO SECOND COUNT. Every figure is taken from the rows its own page lists, so a number here is the number of rows the reader finds there:
  - queries: `technical_queries.list_queries` with `technical_query_inbox.describe`, the TQ and CFC page's own rows, statuses and days;
  - papers: `document_register_list.all_rows`, the Documents page's own rows, and `needs_counts`, its own lists of what is missing.
Reviews and missing standards keep their own answers (`/api/reviews/dashboard`, `/api/standards/missing`): the page asks for them there.

ACCESS (rule 5). Only the queries and papers the caller may open are read. A part that could not be measured is null, never 0 (rule 4).
Days are the inbox's Saudi days. Read only: no model, no network, no write.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from . import (
    access,
    dashboard_work,
    states,
    technical_queries,
    technical_query_inbox,
    technical_query_records,
)
from . import document_register as R
from . import document_register_list as L
from .db import connect, rows_at_once

DAYS = 14
#: How many rows of a list the brief names; the page it links to holds them all.
SHOWN = 4
#: Why a paper cannot be searched, by where its reading ended.
UNSEARCHABLE = {
    states.NO_SEARCHABLE_CONTENT: "A scan whose words could not be read: a clearer copy helps",
    states.STORED_NOT_INDEXED: "Kept to open only, such as a workbook",
    states.FAILED: "The app could not read it: its reading ended in an error",
    states.STOPPED: "Its reading was stopped before the end",
    states.SPLIT_INTO_PARTS: "Split into parts, and the parts can be searched",
}
#: How many weeks the page draws of questions received and replies approved.
WEEKS = 8


def _later(one: str, other: str) -> bool:
    """Whether stored time `one` is after `other`, whichever way each zone is written; False when either is not a time."""
    a, b = technical_query_inbox.when(one), technical_query_inbox.when(other)
    return a is not None and b is not None and a > b


def brief(scope: access.AccessScope, *, read: bool = True) -> dict[str, Any]:
    """The page's one answer. `read=False` (the warm-up): a form nobody has read yet is left alone, so nothing at all is written."""
    from . import technical_query_about

    today = technical_query_inbox.today()
    queries, query_rows = _queries(scope, today, read=read)
    rows = L.all_rows(scope)
    may_open = (
        None if scope.unrestricted else frozenset(scope.readable_with_attachments)
    )
    about = (
        technical_query_about.lines([r for r, _ in query_rows], may_open)
        if query_rows
        else {}
    )
    return {
        "as_of": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "today": today.isoformat(),
        "queries": queries,
        "documents": _documents(scope, rows, today),
        "changes": _changes(rows, query_rows, today),
        "work": dashboard_work.work(
            frozenset(scope.allowed_document_ids),
            query_rows,
            rows,
            about,
            _from_library() if query_rows else set(),
            today,
            letters=_letters(scope, today),
        ),
    }


def _letters(scope: access.AccessScope, today) -> dict[str, Any] | None:
    """The letters as their own page counts them (None: that page holds none yet)."""
    from . import letters

    held = letters.overview(scope, today)
    if not held["rows"]:
        return None
    return {
        "total": len(held["rows"]),
        "answer_wanted": held["counts"].get(letters.OPEN, 0),
        # late among those that need a reply; one whose reply was found and waits for a yes is not among them
        "answer_late": sum(
            1
            for r in held["rows"]
            if r["days_late"] and r["state"] == letters.OPEN
        ),
        # a reply written and not sent: the contractor still waits, so the Letters page's headline counts these as well
        "answer_written": sum(1 for r in held["rows"] if r["state"] == letters.WRITTEN and r.get("side") != letters.OUT),
        "answer_written_late": sum(1 for r in held["rows"] if r["days_late"] and r["state"] == letters.WRITTEN and r.get("side") != letters.OUT),
        "days": [
            (date.fromisoformat(r["due"]) - today).days
            for r in held["rows"]
            if r["due"] and not r["due_doubt"] and r.get("side") != letters.OUT and r["state"] in (letters.OPEN, letters.WRITTEN)
        ],
    }


# ----------------------------------------------------------------------------------------------------------------------- queries


def _query_line(row: dict, line: dict, about: dict) -> dict:
    from .technical_query_subject import display_number

    return {
        "id": row["id"],
        "ref": display_number(row),
        "kind": row.get("ref_type"),
        "subject": row["subject"],
        "title_short": row.get("title_short"),
        "about": about.get(row["id"]),
        "deadline": line["deadline"],
        "days_left": line["days_left"],
        "status": line["status"],
        "next_action": line["next_action"],
    }


def _queries(
    scope: access.AccessScope, today, *, read: bool = True
) -> tuple[dict | None, list[tuple[dict, dict]]]:
    """The queries' part (None: technical queries are switched off) and every visible query with its inbox line."""
    if not technical_queries.enabled():
        return None, []
    from . import technical_query_about

    rows = technical_queries.list_queries(
        scope.user_id, scope.is_admin, scope.unrestricted
    )
    may_open = (
        None if scope.unrestricted else frozenset(scope.readable_with_attachments)
    )
    with connect() as conn:
        inbox = technical_query_inbox.describe(conn, rows, may_open, read=read)
    about = technical_query_about.lines(rows, may_open)
    every = [(row, inbox[row["id"]]) for row in rows]
    pairs = [p for p in every if not p[1]["test"]]  # nobody waits for a record made to try the app
    recorded = [p for p in pairs if p[1]["status"] == technical_query_inbox.ON_RECORD]
    not_owed = (*technical_query_inbox.DONE, technical_query_inbox.ON_RECORD)
    owed = [(r, i) for r, i in pairs if i["status"] not in not_owed]
    dated = sorted(
        ((r, i) for r, i in owed if i["days_left"] is not None),
        key=lambda p: (p[1]["days_left"], p[0]["id"]),
    )
    late = [p for p in dated if p[1]["days_left"] < 0]
    waiting = [p for p in owed if p[1]["status"] == technical_query_inbox.AWAITING]
    approved = [p for p in owed if p[1]["status"] == technical_query_inbox.APPROVED]
    # the one due first is read first; one without a date comes last, the oldest first
    for part in (waiting, approved):
        part.sort(
            key=lambda p: (
                p[1]["days_left"] is None,
                p[1]["days_left"] or 0,
                str(p[1]["received_at"] or ""),
            )
        )
    due = [
        {
            "day": (today + timedelta(days=n)).isoformat(),
            "queries": [
                _query_line(r, i, about) for r, i in dated if i["days_left"] == n
            ],
        }
        for n in range(DAYS)
    ]
    return {
        "open": len(owed),
        "dated": len(dated),
        "undated": len(owed) - len(dated),
        "late": {
            "count": len(late),
            "rows": [_query_line(r, i, about) for r, i in late],
        },
        "waiting": {
            "count": len(waiting),
            "by_kind": dict(Counter(r.get("ref_type") or "other" for r, _ in waiting)),
            "rows": [_query_line(r, i, about) for r, i in waiting[:SHOWN]],
        },
        "approved": {
            "count": len(approved),
            "rows": [_query_line(r, i, about) for r, i in approved[:SHOWN]],
        },
        "recorded": {
            "count": len(recorded),
            "not_held": sum(1 for _, i in recorded if not i["on_record"]["held"]),
        },
        "tests": len(every) - len(pairs),
        "due": due,
        "due_later": sum(1 for _, i in dated if i["days_left"] >= DAYS),
        "weeks": _weeks(pairs, today),
    }, pairs


def _from_library() -> set[str]:
    """The questions the app opened from a paper of the library: no mail brought them, so their import is not the day they came in."""
    return {
        r["query_id"]
        for r in connect().execute(
            "SELECT query_id FROM query_messages GROUP BY query_id HAVING SUM(provider <> 'library') = 0"
        )
    }


def _weeks(pairs: list[tuple[dict, dict]], today) -> list[dict]:
    """The last weeks, Sunday to Saturday, the present one last: questions received, and replies approved in the app. A question counts once,
    on the day of its first approval; `answered` also counts a reply on record, on its day;
    one answered outside the app without a record is not guessed."""
    first = today - timedelta(days=(today.weekday() + 1) % 7 + 7 * (WEEKS - 1))

    def week(stamp) -> int | None:
        day = technical_query_inbox.saudi_day(stamp)
        n = (day - first).days // 7 if day else -1
        return n if 0 <= n < WEEKS else None

    mine = {r["id"] for r, _ in pairs}
    approved = {
        q["query_id"]: q["at"]
        for q in connect().execute(
            "SELECT query_id, MIN(created_at) AS at FROM query_decisions WHERE decision = 'approve' GROUP BY query_id"
        )
        if q["query_id"] in mine
    }
    loaded = _from_library()
    came = Counter(week(i["received_at"]) for r, i in pairs if r["id"] not in loaded)
    done = Counter(week(at) for at in approved.values())
    # answered: approved here, or a reply a register or an e-mail records with its day, whichever was first; also once the question is closed.
    # The same questions as `received`: one opened from a paper loaded into the app is in neither
    told = {}
    for r, _ in pairs:
        known = technical_query_records.of(r, None) if r["id"] not in loaded else None  # a later e-mail does not undo that week's answer
        if known and known["state"] == technical_query_records.REPLIED and known["replied_on"]:
            told[r["id"]] = known["replied_on"]
    answered = Counter(week(min(filter(None, (approved.get(q), told.get(q))))) for q in {*approved, *told} - loaded)
    return [
        {
            "from": (first + timedelta(days=7 * n)).isoformat(),
            "received": came[n],
            "approved": done[n],
            "answered": answered[n],
        }
        for n in range(WEEKS)
    ]


# ------------------------------------------------------------------------------------------------------------------------ papers


def _documents(scope: access.AccessScope, rows: list[dict], today) -> dict[str, Any]:
    status = dict(rows_at_once(connect(), "SELECT id, status FROM documents"))

    def stage(row: dict) -> str:
        """Searchable now; finished but not searchable (a failed or stopped reading, a scan with no words, a workbook); else being read."""
        s = status.get(row["document_id"])
        return (
            "ready"
            if s in states.ANSWERABLE_STATES
            else "not_searchable"
            if s in states.NOT_SEARCHABLE_STATES
            else "reading"
        )

    kinds: dict[str, Counter] = {}
    for row in rows:
        kinds.setdefault(row["button"], Counter())[stage(row)] += 1
    every = sum(kinds.values(), Counter())
    added = Counter(technical_query_inbox.saudi_day(r["uploaded_at"]) for r in rows)
    first = today - timedelta(days=DAYS - 1)
    return {
        "total": len(rows),
        "ready": every["ready"],
        "reading": every["reading"],
        "not_searchable": every["not_searchable"],
        "kinds": [
            {
                "id": b,
                "label": label,
                "total": sum(kinds[b].values()),
                "ready": kinds[b]["ready"],
                "reading": kinds[b]["reading"],
                "not_searchable": kinds[b]["not_searchable"],
            }
            for b, label in R.BUTTONS
            if b in kinds
        ],
        "added": [
            {
                "day": (d := first + timedelta(days=n)).isoformat(),
                "count": added.get(d, 0),
            }
            for n in range(DAYS)
        ],
        "needs": L.needs_counts(rows),
        "same_number": _same_number(rows),
        "unsearchable": [
            {
                "document_id": r["document_id"],
                "name": r["title"] or r["name"],
                "number": r["number"],
                "why": UNSEARCHABLE.get(
                    status.get(r["document_id"]), "Its reading did not finish"
                ),
            }
            for r in sorted(
                (r for r in rows if stage(r) == "not_searchable"),
                key=lambda r: (
                    status.get(r["document_id"]) == states.STORED_NOT_INDEXED,
                    str(r["title"] or r["name"]).casefold(),
                ),
            )[:SHOWN]
        ],
        "boundary": " ".join(
            filter(
                None,
                (
                    L.boundary_words(
                        *L.counted_apart(scope.allowed_document_ids)
                    ),
                    L.left_out_words(scope),
                ),
            )
        ),
    }


def _same_number(rows: list[dict]) -> list[dict]:
    """The numbers held in the most files, a few of them, each with one of its papers to open. It never says which one governs."""
    seen: set[str] = set()
    out = []
    for row in sorted(
        rows,
        key=lambda r: (
            -len(r["same_number"]),
            str(r["number"] or ""),
            r["document_id"],
        ),
    ):
        if len(out) == SHOWN or not row["same_number"]:
            break
        if (
            row["document_id"] in seen or "same_number" not in row["needs"]
        ):  # its revisions are linked: nobody has to look
            continue
        seen |= {row["document_id"], *(o["document_id"] for o in row["same_number"])}
        out.append(
            {
                "document_id": row["document_id"],
                "number": row["number"],
                "title": row["title"] or row["name"],
                "files": len(row["same_number"]) + 1,
            }
        )
    return out


# ----------------------------------------------------------------------------------------------------------------------- changes


def _reviewed(conn, mine: set[str], counted, start: str) -> None:
    """Papers whose review finished, and reviews signed, by day; each paper once a day however often it was reviewed."""
    from . import aim_review_store, submittal_review

    submittal_review.ensure_schema()
    has = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    done: dict[tuple, str] = {}
    signed: dict[tuple, str] = {}
    parts = [
        ("SELECT submittal_document_id, completed_at FROM review_runs WHERE status = 'completed' AND completed_at >= ?", "review_runs", done),
        (f"SELECT paper_document_id, finished_at FROM {aim_review_store.RUNS} WHERE status IN ('done', 'stopped') AND finished_at >= ?", aim_review_store.RUNS, done),
        (f"SELECT paper_document_id, signed_at FROM {aim_review_store.SIGNOFFS} WHERE signed_at >= ?", aim_review_store.SIGNOFFS, signed),
    ]  # fmt: skip
    for sql, table, into in parts:
        for doc, at in conn.execute(sql, (start,)) if table in has else ():
            if doc in mine:
                key = (doc, technical_query_inbox.saudi_day(at))
                into[key] = max(into.get(key, ""), str(at))
    counted("papers_reviewed", list(done.values()))
    counted("reviews_signed", list(signed.values()))


def _changes(rows: list[dict], queries: list[tuple[dict, dict]], today) -> list[dict]:
    """What happened today and yesterday, newest first. Papers and register values are counted by day; a query is named one by one."""
    from .technical_query_subject import display_number

    yesterday = today - timedelta(days=1)
    day_of = technical_query_inbox.saudi_day
    recent = (today, yesterday)
    start = (
        datetime.combine(yesterday, time(0), technical_query_inbox.SAUDI)
        .astimezone(UTC)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )
    out: list[dict] = []

    def counted(what: str, stamps: list[str]) -> None:
        for day in recent:
            of_day = [s for s in stamps if day_of(s) == day]
            if of_day:
                out.append(
                    {
                        "at": max(of_day),
                        "what": what,
                        "count": len(of_day),
                        "ref": None,
                        "query_id": None,
                    }
                )

    counted("papers_added", [r["uploaded_at"] for r in rows if r["uploaded_at"]])
    mine = {r["document_id"] for r in rows}
    refs = {r["id"]: display_number(r) or r["subject"] for r, _ in queries}
    conn = connect()
    by_hand = [
        r["changed_at"]
        for r in conn.execute(
            "SELECT document_id, changed_at FROM document_field_history WHERE changed_at >= ? AND changed_by IS NOT NULL",
            (start,),
        )
        if r["document_id"] in mine
    ]
    counted("values_corrected", by_hand)
    loaded = _from_library() if queries else set()
    for row, line in queries:
        if row["id"] not in loaded and day_of(line["latest_at"]) in recent:
            what = "follow_up_received" if line["follow_up_at"] else "query_received"
            out.append(
                {
                    "at": line["latest_at"],
                    "what": what,
                    "count": None,
                    "ref": refs[row["id"]],
                    "query_id": row["id"],
                }
            )
    _reviewed(conn, mine, counted, start)
    counted(
        "submittals_added",
        [
            r["uploaded_at"]
            for r in rows
            if r["role"] == "CONTRACTOR_SUBMITTAL" and r["uploaded_at"]
        ],
    )
    if refs:
        latest = conn.execute(
            "SELECT query_id, MAX(created_at) AS at FROM query_drafts WHERE created_at >= ? GROUP BY query_id",
            (start,),
        ).fetchall()
        done = conn.execute(
            "SELECT query_id, MAX(created_at) AS at FROM query_decisions WHERE decision = 'approve' AND created_at >= ? GROUP BY query_id",
            (start,),
        ).fetchall()
        written = {r["query_id"]: str(r["at"]) for r in latest}
        approved = {r["query_id"]: str(r["at"]) for r in done}
        # an approval is of the reply as it stood: one written later is not approved, and must not read as done
        overtaken = {q for q, at in approved.items() if q in written and _later(written[q], at)}
        for what, found in (
            ("reply_approved", {q: at for q, at in approved.items() if q not in overtaken}),
            ("approval_overtaken", {q: written[q] for q in overtaken}),
            ("reply_written", {q: at for q, at in written.items() if q not in overtaken}),
        ):
            out += [{"at": at, "what": what, "count": None, "ref": refs[q], "query_id": q} for q, at in found.items() if q in refs]  # fmt: skip
    return sorted(out, key=lambda c: str(c["at"]), reverse=True)
