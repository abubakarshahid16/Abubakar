"""EVERY KIND OF CONTRACTOR WORK ON ONE BOARD (owner, 24 Dec 2026, 22:04 PKT: the Dashboard must show "all kinds of things which a
contractor asks", not only technical queries and CFCs). For each kind: how many there are, where each one stands (in work, waits for an
engineer, approved and to be sent, answered outside the app, done), what is late, and the first few to open.

THE KINDS COME FROM THE DATA. A question's kind is its own type (`ref_type`), a paper's the register's type, so a new kind has a line here
the day the first one arrives; only its plain name may still have to be written in `WORDS`. A kind a contractor is known to send and the
app holds none of (`EXPECTED`) is said to be empty, never left out.

NO SECOND COUNT. Questions: the TQ and CFC page's own rows and statuses (`technical_query_inbox`). Reviews: `aim_review_dashboard`, the
rule of the review page's own list of what is not signed. Deliverables: `deliverables.list_items`. Papers: the Documents page's rows.

ACCESS (rule 5): every row was already narrowed to what the caller may open. A kind with no recorded steps has `stages` null: the app
does not know whether a letter still waits, and says so. Read only: no model, no network, no write.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any
from urllib.parse import quote

from . import technical_query_inbox as I
from .db import connect

WEEKS = 8
#: How many of a kind the board names; the page it opens holds them all.
SHOWN = 5
#: Due within a week: what a person can still finish in time.
SOON = 7
IN_WORK, ENGINEER, SEND, RECORD, DONE = "app", "engineer", "send", "record", "done"
STAGES = (IN_WORK, ENGINEER, SEND, RECORD, DONE)
_STAGE_OF_REPLY = {I.AWAITING: ENGINEER, I.APPROVED: SEND, I.ON_RECORD: RECORD, I.SENT: DONE, I.CLOSED: DONE}
_STAGE_OF_DELIVERABLE = {"submitted": ENGINEER, "under_review": ENGINEER, "approved": DONE}

#: Plain names of the kinds met so far: (heading, one, many, sign). A kind that is not here is shown by its own word.
WORDS: dict[str, tuple[str, str, str, str]] = {
    "CFC": ("CFCs", "CFC", "CFCs", "contract"),
    "TQ": ("Technical queries", "TQ", "TQs", "correspondence"),
    "IQ": ("Information queries", "IQ", "IQs", "correspondence"),
    "question": ("Other questions", "other question", "other questions", "other"),
    "submittal": ("Submittals", "submittal", "submittals", "submittal"),
    "review": ("Other reviews", "other review", "other reviews", "specification"),
    "deliverable": ("Deliverables", "deliverable", "deliverables", "calculation"),
    "letter": ("Letters", "letter", "letters", "correspondence"),
    "mail": ("Other mail", "other mail paper", "other mail papers", "correspondence"),
    "transmittal": ("Transmittals", "transmittal", "transmittals", "list"),
}
EXPECTED = ("submittal", "transmittal")
#: Register types whose papers are the questions themselves: they are counted as questions, once.
_QUESTION_PAPERS = frozenset({"tq", "cfc", "iq"})


def _kind(kid: str, page: str, items: list[dict], *, total: int, stages: Counter | None, search: str | None = None,
          late: int = 0, late_to_send: int = 0, dated: int = 0, stopped: int = 0, soon: dict | None = None, since: date | None = None,
          not_timed: int = 0, word: str | None = None, days: Iterable[int] = (), **more: int) -> dict:
    name = word or kid
    label, one, many, sign = WORDS.get(kid, (name, name, name, "other"))
    return {
        "id": kid, "label": label, "one": one, "many": many, "sign": sign, "total": total,
        "stages": {s: stages[s] for s in STAGES} if stages is not None else None,
        "late": late, "late_to_send": late_to_send, "dated": dated, "stopped": stopped,
        # due in the next seven days, late ones left out: how many wait for an engineer, how many to be sent, and the first day
        "soon": soon,
        # the day the longest waiting one came (a question) or was reviewed (a paper); `not_timed`: those whose day the app does not know
        "since": since.isoformat() if since else None, "not_timed": not_timed,
        # every open one with a date: days left, below 0 late; the Dashboard draws how late and what is coming from it
        "days": sorted(days),
        "page": page, "search": search, "items": items[:SHOWN], **more,
    }  # fmt: skip


def _soon(rows: list[tuple[str, int]], today: date) -> dict | None:
    if not rows:
        return None
    return {ENGINEER: sum(1 for s, _ in rows if s == ENGINEER), SEND: sum(1 for s, _ in rows if s == SEND), IN_WORK: sum(1 for s, _ in rows if s == IN_WORK),
            "first": (today + timedelta(days=min(d for _, d in rows))).isoformat()}


def _item(item_id: str, name: str, stage: str, text: str | None = None, **more) -> dict:
    return {"id": item_id, "name": name, "text": text, "stage": stage, "days_left": None, **more}


# --------------------------------------------------------------------------------------------------------------------- questions


def _questions(pairs: list[tuple[dict, dict]], about: dict, loaded: set[str], today: date) -> list[dict]:
    from .technical_query_subject import display_number

    of: dict[str, list[tuple[dict, dict]]] = {}
    for row, line in pairs:
        of.setdefault(str(row.get("ref_type") or "").upper() or "question", []).append((row, line))
    out = []
    for kid, rows in of.items():
        stage = {r["id"]: _STAGE_OF_REPLY.get(i["status"], IN_WORK) for r, i in rows}
        owed = [(r, i) for r, i in rows if stage[r["id"]] not in (RECORD, DONE)]
        recorded = [i for r, i in rows if stage[r["id"]] == RECORD]
        dated = [p for p in owed if p[1]["days_left"] is not None]
        late = [p for p in dated if p[1]["days_left"] < 0]
        timed = [day for r, i in owed if r["id"] not in loaded and (day := I.saudi_day(i["received_at"]))]
        soon = [p for p in dated if 0 <= p[1]["days_left"] <= SOON]
        # what is late first, the longest first; then what a person can finish, by its deadline; then the oldest
        order = sorted(owed, key=lambda p: (
            0 if p[1]["days_left"] is not None and p[1]["days_left"] < 0 else 1 if stage[p[0]["id"]] != IN_WORK else 2,
            p[1]["days_left"] is None, p[1]["days_left"] or 0, p[0]["id"] in loaded, str(p[1]["received_at"] or ""), p[0]["id"]))  # fmt: skip
        items = [{
            **_item(r["id"], display_number(r) or "", stage[r["id"]], r["subject"], days_left=i["days_left"]),
            "came": None if r["id"] in loaded or not (day := I.saudi_day(i["received_at"])) else day.isoformat(),
            "query": {"id": r["id"], "ref": display_number(r), "kind": r.get("ref_type"), "subject": r["subject"], "title_short": r.get("title_short"),
                      "about": about.get(r["id"]), "deadline": i["deadline"], "days_left": i["days_left"], "status": i["status"], "next_action": i["next_action"]},
        } for r, i in order[:SHOWN]]  # fmt: skip
        out.append(_kind(
            kid, "technicalQueries", items, total=len(rows), stages=Counter(stage.values()), search="?kind=other" if kid == "question" else f"?kind={kid}",
            late=len(late), late_to_send=sum(1 for p in late if stage[p[0]["id"]] == SEND), dated=len(dated),
            soon=_soon([(stage[r["id"]], i["days_left"]) for r, i in soon], today), since=min(timed, default=None), not_timed=len(owed) - len(timed),
            stopped=sum(1 for _, i in owed if i["status"] == I.FAILED),
            days=(i["days_left"] for _, i in dated),
            late_with_text=sum(1 for _, i in late if i["on_record"]), record_not_held=sum(1 for i in recorded if not i["on_record"]["held"]),
        ))  # fmt: skip
    return out


# ----------------------------------------------------------------------------------------------------------------------- reviews


def _apart(shown: list[str], paper: dict[str, dict]) -> dict[str, str]:
    """What tells papers of one title apart: the first of number, revision and file name that differs between all of them, or that the
    same file is held twice. The owner saw one procedure twice with nothing to say why (25 Dec 2026)."""
    alike: dict[str, list[str]] = {}
    for doc in shown:
        row = paper.get(doc) or {}
        alike.setdefault(str(row.get("title") or row.get("name") or doc).strip().casefold(), []).append(doc)
    out: dict[str, str] = {}
    for docs in (d for d in alike.values() if len(d) > 1):
        for field, words in (("number", "No. {}"), ("revision", "Revision {}"), ("name", "File: {}")):
            values = [str(paper[d].get(field) or "").strip() if d in paper else "" for d in docs]
            if all(values) and len({v.casefold() for v in values}) == len(values):
                out |= {d: words.format(v) for d, v in zip(docs, values)}
                break
        else:
            out |= dict.fromkeys(docs, f"The app holds {len(docs)} files of this name")
    return out


def _reviews(allowed: frozenset[str], rows: list[dict]) -> tuple[list[dict], set[str]]:
    """The contractor's submittals, reviewed or not, and the reviews of every other paper. A review waits exactly when the review page
    lists it as not signed (`Newest.awaiting`): those papers are the second answer."""
    from . import aim_review_dashboard, aim_review_runs, submittal_review

    conn = connect()
    old: dict[str, dict] = {}
    runs = submittal_review.list_review_runs(allowed_document_ids=allowed)
    for run in runs:  # newest first
        old.setdefault(run["submittal_document_id"], run)
    newest = aim_review_dashboard.newest(conn, allowed, list(old.values()), len(runs), counts=False)
    waits = set(newest.awaiting())
    face = {x["submittal_document_id"]: (kind, x) for kind, x in newest.ordered}

    def stage(doc: str) -> str:
        if doc in waits:
            return ENGINEER
        run = face.get(doc)
        return DONE if run and run[1].get("status") == "completed" else IN_WORK

    paper = {r["document_id"]: r for r in rows}

    def items(ids: list[str]) -> list[dict]:
        shown = sorted(ids, key=lambda d: (stage(d) == DONE, str((paper.get(d) or {}).get("uploaded_at") or ""), d))[:SHOWN]
        general = [face[d][1] for d in shown if d in face and face[d][0] == "general"]
        aim_review_runs.fill_counts(conn, general)
        apart = _apart(ids, paper)
        out = []
        for doc in shown:
            run = face[doc][1] if doc in face else None
            finished = run is not None and run.get("status") == "completed"
            row = paper.get(doc) or {}
            out.append(_item(
                run["review_run_id"] if run and "review_run_id" in run else run["id"] if run else doc, row.get("title") or row.get("name") or "A paper", stage(doc),
                row.get("number"), apart=apart.get(doc), document_id=doc, reviewed_run=run is not None,
                added=I.saudi_day(row.get("uploaded_at")).isoformat() if I.saudi_day(row.get("uploaded_at")) else None,
                reviewed=str(I.saudi_day(run.get("completed_at") or run.get("created_at")) or "") or None if finished else None,
                signed=_signed_day(conn, run) if finished and stage(doc) == DONE else None,
                comments=((run or {}).get("general_counts") or {}).get("comments"),
            ))  # fmt: skip
        return out

    submittals = [r["document_id"] for r in rows if r["role"] == "CONTRACTOR_SUBMITTAL"]
    others = [d for d in face if d not in set(submittals) and face[d][1].get("status") in ("completed", "running", "queued")]
    def finished(ids: list[str]) -> list[date]:
        runs = [face[d][1] for d in ids if stage(d) == ENGINEER]
        return [day for run in runs if (day := I.saudi_day(run.get("completed_at") or run.get("created_at")))]

    return [
        _kind(kid, "review", items(ids), total=len(ids), stages=Counter(map(stage, ids)), since=min(finished(ids), default=None))
        for kid, ids in (("submittal", submittals), ("review", others))
        if ids or kid in EXPECTED
    ], waits


def _signed_day(conn, run: dict) -> str | None:
    from .aim_review_store import SIGNOFFS

    got = conn.execute(f"SELECT MAX(signed_at) FROM {SIGNOFFS} WHERE run_id = ?", (run.get("review_run_id"),)).fetchone() if run.get("review_run_id") else None
    day = I.saudi_day((got and got[0]) or run.get("engineer_final_code_at") or run.get("updated_at"))
    return day.isoformat() if day else None


# ------------------------------------------------------------------------------------------------------ deliverables and letters


def _deliverables(allowed: frozenset[str], today: date, waiting: set[str]) -> list[dict]:
    from . import deliverables

    rows = [r for r in deliverables.list_items(allowed_document_ids=allowed) if r["status"] != "superseded"]
    if not rows:
        return []
    # a line marked submitted with no paper behind it gives an engineer nothing to read: it stays in work
    stage = {r["id"]: IN_WORK if (s := _STAGE_OF_DELIVERABLE.get(r["status"], IN_WORK)) == ENGINEER and not r["document_id"] else s for r in rows}
    left = {}
    for r in rows:
        due = I.saudi_day(r.get("due_date"))
        if due and stage[r["id"]] != DONE:
            left[r["id"]] = (due - today).days
    order = sorted((r for r in rows if stage[r["id"]] != DONE), key=lambda r: (left.get(r["id"]) is None, left.get(r["id"], 0), r["title"]))
    items = [_item(r["id"], r["wbs_code"] or r["title"], stage[r["id"]], r["title"], days_left=left.get(r["id"])) for r in order[:SHOWN]]
    return [_kind("deliverable", "deliverables", items, total=len(rows), stages=Counter(stage.values()), late=sum(1 for v in left.values() if v < 0),
                  soon=_soon([(stage[k], v) for k, v in left.items() if 0 <= v <= SOON], today), dated=len(left), days=left.values(),
                  twice=sum(1 for r in rows if stage[r["id"]] == ENGINEER and r["document_id"] in waiting))]  # one paper waits once


def _papers(rows: list[dict]) -> list[dict]:
    """The letters, transmittals and other papers of correspondence that are not a question's own form, by their register type; one that was also filed as a
    submittal is counted here too, as its list on the Documents page does."""
    from . import document_register as R

    of: dict[str, list[dict]] = {}
    for row in rows:
        if row["button"] == "correspondence" and row["type"] not in _QUESTION_PAPERS:
            of.setdefault(row["type"] or "mail", []).append(row)
    out = []
    for tid, papers in of.items():
        last = sorted(papers, key=lambda r: str(r["uploaded_at"] or ""), reverse=True)
        items = [_item(r["document_id"], r["title"] or r["name"], IN_WORK, r["number"]) for r in last[:SHOWN]]
        out.append(_kind(tid, "documents", items, total=len(papers), stages=None, search=f"?kind=correspondence&type={quote(papers[0]['type_words'])}", word=(R.label_of(tid) or tid).split(": ")[-1].capitalize()))
    return out


# ------------------------------------------------------------------------------------------------------------------------- the board


def _weeks(pairs: list[tuple[dict, dict]], rows: list[dict], kinds: list[dict], loaded: set[str], today: date) -> list[dict]:
    """What came in each week, by kind, Sunday to Saturday, the present week last: a question on the day its mail came (one opened from a
    paper of the library is not new), a submittal on the day it was added. Papers of correspondence are left out: they were loaded in
    bulk, and the day of loading is not the day they came."""
    first = today - timedelta(days=(today.weekday() + 1) % 7 + 7 * (WEEKS - 1))
    counts: list[Counter] = [Counter() for _ in range(WEEKS)]

    def add(kid: str, stamp: Any) -> None:
        day = I.saudi_day(stamp)
        n = (day - first).days // 7 if day else -1
        if 0 <= n < WEEKS:
            counts[n][kid] += 1

    for row, line in pairs:
        if row["id"] not in loaded:
            add(str(row.get("ref_type") or "").upper() or "question", line["received_at"])
    for row in rows:
        if row["role"] == "CONTRACTOR_SUBMITTAL":
            add("submittal", row["uploaded_at"])
    known = {k["id"] for k in kinds}
    return [{"from": (first + timedelta(days=7 * n)).isoformat(), "counts": {k: v for k, v in c.items() if k in known}} for n, c in enumerate(counts)]


def work(allowed: frozenset[str], pairs: list[tuple[dict, dict]], rows: list[dict], about: dict, loaded: set[str], today: date, letters: dict[str, int] | None = None) -> dict[str, Any]:
    """`pairs`: the visible questions with their inbox lines; `rows`: the Documents page's rows the caller may open; `loaded`: the
    questions opened from a paper of the library; `letters`: what the letters' own page counts, which then stands for the papers filed as letters."""
    reviews, waiting = _reviews(allowed, rows)
    kinds = [*_questions(pairs, about, loaded, today), *reviews, *_deliverables(allowed, today, waiting), *_papers(rows)]
    if letters is not None:
        kinds = [k for k in kinds if k["id"] != "letter"] + [_kind("letter", "documents", [], **{"stages": None, **letters})]
    have = {k["id"] for k in kinds}
    kinds += [_kind(k, "documents", [], total=0, stages=Counter()) for k in EXPECTED if k not in have]
    order = list(WORDS)  # one order whatever came first today, so a kind keeps its colour in the weekly chart
    kinds.sort(key=lambda k: (order.index(k["id"]) if k["id"] in WORDS else len(order), k["id"]))
    return {"kinds": kinds, "weeks": _weeks(pairs, rows, kinds, loaded, today)}
