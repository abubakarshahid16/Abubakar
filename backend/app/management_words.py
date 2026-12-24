"""THE MANAGEMENT REPORT'S SENTENCES, the same as the Dashboard's (owner, 24 Dec 2026: the report "can be far better"; the two must never
disagree).

The Dashboard writes its sentences in the page (`frontend/src/components/dashboard/needsYou.ts`), because it shows them while figures
still load. This is the same list for paper. ONE SET OF CASES HOLDS BOTH: `frontend/src/components/dashboard/needsCases.json` is read by
`needsCases.test.ts` and by `tests/test_management_report.py`, so a sentence changed on one side only fails a test.

It counts nothing: every figure comes from `management_figures.collect`. A figure that could not be read is None and is named in
`missing_figures`, never taken as 0.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

ROWS = 4
#: the words of `ROLE_WORDS` in frontend/src/api/roleSuggestion.ts
ROLE_WORDS = {
    "CONTRACTOR_SUBMITTAL": "contractor submittal",
    "COMPANY_STANDARD": "company standard",
    "CONTRACT_DOCUMENT": "contract document",
    "SPECIFICATION": "specification",
    "SUPPORTING_DOCUMENT": "supporting document",
    "CRS_TEMPLATE": "CRS template",
}
_TAG = re.compile(r"(?:TQ|CFC|IQ)(?:-[A-Za-z])?-\d+$", re.IGNORECASE)
_FILE_END = re.compile(
    r"\.(pdf|docx?|xlsx?|pptx?|txt|msg|eml|png|jpe?g|tiff?|zip)\s*$", re.IGNORECASE
)


def n(value: int) -> str:
    return f"{value:,}"


def plural(count: int, one: str, many: str) -> str:
    return one if count == 1 else many


def tag_of(query: dict) -> str:
    found = _TAG.search(query.get("ref") or "")
    return found.group(0).upper() if found else ""


def subject_of(query: dict) -> str:
    """What the query is about: its stored line, else its short title or subject without its own number and file ending."""
    if query.get("about"):
        words = str(query["about"])
    else:
        words = str(query.get("title_short") or query.get("subject") or "").strip()
        words = _FILE_END.sub("", words).replace("_", " ")
        ref, tag = str(query.get("ref") or ""), tag_of(query)
        for own in (ref, tag):
            if own:
                words = re.sub(re.escape(own), "", words, flags=re.IGNORECASE)
        words = re.sub(r"\s+", " ", words).strip(" -\u2013:")
    if not re.search(r"[A-Za-z]{2,}", words):
        words = tag or "No subject"
    return words[0].upper() + words[1:]


def days_words(left: int | None) -> str:
    if left is None:
        return "No clear deadline"
    if left < 0:
        return f"{-left} {plural(-left, 'day', 'days')} overdue"
    return "Due today" if left == 0 else f"{left} {plural(left, 'day', 'days')} left"


def not_asked_for(missing: list[dict] | None) -> list[dict]:
    """The cited standards nobody has asked for yet, the most cited first."""
    rows = [r for r in missing or [] if r["status"] == "MISSING_LOCALLY"]
    return sorted(rows, key=lambda r: (-len(r["cited_by"]), r["identifier"]))


def late_deliverables(delivery: dict | None) -> list[dict]:
    """The server's alerts hold the ones due today too: those are not late yet."""
    rows = [a for a in (delivery or {}).get("alerts", []) if a["days_overdue"] > 0]
    return sorted(rows, key=lambda a: -a["days_overdue"])


def need_of(brief: dict | None, need: str) -> dict | None:
    rows = brief["documents"]["needs"] if brief else []
    return next((x for x in rows if x["id"] == need), None)


def _query_row(q: dict) -> dict:
    return {
        "name": tag_of(q),
        "text": subject_of(q),
        "note": days_words(q["days_left"]),
    }


def needs(f: dict[str, Any]) -> list[dict]:
    """What needs a person, the most urgent first: count, what, title, why, decide, rows, foot."""
    brief = f.get("brief")
    queries = (brief or {}).get("queries")
    found = [
        _late(queries),
        _waiting(queries),
        _deliverables(f.get("delivery")),
        _same_number(brief),
        _missing(f.get("missing")),
        _reviews(f.get("reviews")),
        _role(brief, f.get("roles")),
        _system(f.get("warnings")),
    ]
    return [x for x in found if x]


def _late(q: dict | None) -> dict | None:
    if not q or not q["late"]["count"]:
        return None
    count, rows = q["late"]["count"], q["late"]["rows"]

    def at(status: str) -> list[dict]:
        return [r for r in rows if r["status"] == status]

    written, approved, failed = at("Awaiting approval"), at("Approved"), at("Failed")

    def of(some: list[dict]) -> str:
        if len(some) != count:
            return f"{n(len(some))} of the {n(count)} late questions"
        return "The late question" if count == 1 else f"All {n(count)} late questions"

    def has(some: list[dict]) -> str:
        return plural(len(some), "has", "have")

    told = written or approved or failed
    # the rows begin with the questions the sentences speak of
    shown = [*told, *(r for r in rows if r not in told)][:ROWS]
    names = [t for t in map(tag_of, written) if t]
    start = (
        f"Start with {', '.join(names)}: only"
        if len(names) == len(written) and len(written) <= 3
        else "Start with those: only"
    )
    if written:
        title = f"{of(written)} {has(written)} a reply to approve"
        decide = "Who reads and approves the replies today?"
    elif approved:
        title = f"{of(approved)} {has(approved)} an approved reply that is not sent"
        decide = "Who sends the approved replies today?"
    else:
        decide = "Who answers these today?"
        if failed:
            title = f"{of(failed)} {has(failed)} stopped and {plural(len(failed), 'needs', 'need')} a look"
        elif count == 1:
            title = "The late question has no reply ready yet"
        else:
            title = f"None of the {n(count)} late questions has a reply ready"
    left = f"{start} an engineer\u2019s reading and approval is left. " if written else ""
    foot = None
    if count > ROWS:
        foot = (
            f"{ROWS} of {n(count)} are shown, starting with those."
            if told
            else f"The {ROWS} longest overdue of {n(count)} are shown."
        )
    return {
        "id": "late",
        "count": count,
        "late": True,
        "what": plural(
            count,
            "contractor question is past its deadline",
            "contractor questions are past their deadline",
        ),
        "title": title,
        "why": f"A late reply can hold up the contractor\u2019s work. {left}The app holds no cost figures, so it does not guess what a delay costs.",
        "decide": decide,
        "rows": [_query_row(r) for r in shown],
        "foot": foot,
    }


def _waiting(q: dict | None) -> dict | None:
    if not q or not q["waiting"]["count"]:
        return None
    count, rows = q["waiting"]["count"], q["waiting"]["rows"]
    first = rows[0] if rows else None
    if first is None or first["days_left"] is None:
        title = (
            "It has no clear deadline"
            if count == 1
            else "None of them has a clear deadline"
        )
    else:
        left = first["days_left"]
        when = (
            "it is overdue"
            if left < 0
            else "it is due today"
            if left == 0
            else "it is due soonest"
        )
        title = f"Read {tag_of(first) or 'the first one'} first: {when}"
    return {
        "id": "waiting",
        "count": count,
        "what": plural(
            count, "reply is ready for approval", "replies are ready for approval"
        ),
        "title": title,
        "why": "The app has written these replies. Nothing goes to a contractor until an engineer has read a reply and approved it.",
        "decide": "Who reads and approves them?",
        "rows": [_query_row(r) for r in rows[:ROWS]],
        "foot": f"The first {n(len(rows))} of {n(count)} are shown."
        if count > len(rows)
        else None,
    }


def _deliverables(delivery: dict | None) -> dict | None:
    rows = late_deliverables(delivery)
    if not delivery or not rows:
        return None
    late = len(rows)
    return {
        "id": "deliverables",
        "count": late,
        "late": True,
        "what": plural(late, "deliverable is late", "deliverables are late"),
        "title": f"{n(late)} of {n(delivery['deliverables_total'])} deliverables in the register {plural(late, 'is', 'are')} late",
        "why": "Their due date has passed and they are not approved. The longest overdue come first.",
        "decide": "Chase the person responsible, or agree a new date?",
        "rows": [
            {"name": "", "text": a["title"], "note": days_words(-a["days_overdue"])}
            for a in rows[:ROWS]
        ],
        "foot": None,
    }


def _same_number(brief: dict | None) -> dict | None:
    shared = need_of(brief, "same_number")
    if not brief or not shared or not shared["count"]:
        return None
    numbers = shared["numbers"] or 0
    return {
        "id": "same_number",
        "count": numbers,
        "what": plural(
            numbers,
            "document number is held in several files",
            "document numbers are held in several files",
        ),
        "title": "The app does not guess which file governs",
        "why": f"{n(numbers)} {plural(numbers, 'number appears', 'numbers appear')} in {n(shared['count'])} files, often as two revisions. Until a person looks, any of them could be the one that counts.",
        "decide": "Which file should everyone use?",
        "rows": [
            {"name": s["number"], "text": s["title"], "note": f"{n(s['files'])} files"}
            for s in brief["documents"]["same_number"]
        ],
        "foot": "Nothing is deleted.",
    }


def _missing(missing: list[dict] | None) -> dict | None:
    gaps = not_asked_for(missing)
    if not gaps:
        return None
    count = len(gaps)
    cited = sum(len(g["cited_by"]) for g in gaps)
    share = sum(len(g["cited_by"]) for g in gaps[:3])
    return {
        "id": "missing",
        "count": count,
        "what": plural(
            count,
            "cited standard is missing and not asked for yet",
            "cited standards are missing and not asked for yet",
        ),
        "title": "The app cannot check against a standard it does not hold"
        if count <= 3
        else f"3 standards account for {n(share)} of the {n(cited)} citations on this list",
        "why": "Our papers cite these standards. Until a licensed copy is added, a review says the standard is not held and leaves that point to an engineer.",
        "decide": "Buy a licensed copy, or have an engineer check these points by hand?",
        "rows": [
            {
                "name": g["identifier"],
                "text": g["standard_family"],
                "note": f"{n(len(g['cited_by']))} {plural(len(g['cited_by']), 'citation', 'citations')}",
            }
            for g in gaps[:ROWS]
        ],
        "foot": f"The {ROWS} cited most of {n(count)} are shown."
        if count > ROWS
        else None,
    }


def _reviews(reviews: dict | None) -> dict | None:
    count = (reviews or {}).get("reviews_awaiting_decision") or 0
    if not reviews or not count:
        return None
    unsigned = [
        r
        for r in reviews.get("recent") or []
        if r.get("status") == "completed"
        and r.get("general_signoff") != "signed"
        and not r.get("engineer_final_code")
        and not r.get("not_shown")
    ]
    rows = []
    for r in unsigned[:ROWS]:
        comments = (r.get("general_counts") or {}).get("comments")
        note = (
            f"{n(comments)} {plural(comments, 'comment', 'comments')}"
            if isinstance(comments, int)
            else ""
        )
        rows.append(
            {"name": "", "text": r.get("submittal_filename") or "A paper", "note": note}
        )
    shown = f"The newest {n(len(rows))} of {n(count)} are shown. " if rows else ""
    return {
        "id": "reviews",
        "count": count,
        "what": plural(count, "review is not signed off", "reviews are not signed off"),
        "title": "An engineer signs before anything goes to the contractor",
        "why": "The app wrote the comments and marked them \u201cAI, to be checked\u201d. An engineer keeps, changes or drops each one, then signs.",
        "decide": "Which engineer checks and signs them?",
        "rows": rows,
        "foot": f"{shown}The review page lists them all."
        if count > len(rows)
        else None,
    }


def _role(brief: dict | None, roles: dict | None) -> dict | None:
    role = need_of(brief, "role")
    if not role or not role["count"]:
        return None
    count = role["count"]
    ready = min((roles or {}).get("total") or 0, count)
    groups = sorted((roles or {}).get("groups") or [], key=lambda g: -g["count"])
    if ready > 0:
        title = f"The app has a suggestion for {n(ready)} of the {n(count)}"
    elif roles:
        title = "The app has no suggestion for these papers"
    else:
        title = "Each paper needs a role before it can be used"
    return {
        "id": "role",
        "count": count,
        "what": plural(
            count,
            "paper still needs a person to say what it is for",
            "papers still need a person to say what they are for",
        ),
        "title": title,
        "why": "A role says how a paper is used: as contract, as standard, or as something to review. Without one it is not used as any of them.",
        "decide": "What is each paper for: the contract, a standard, or something to review?",
        "rows": [
            {
                "name": f"{n(g['count'])} {plural(g['count'], 'paper', 'papers')}",
                "text": f"Suggested role: {ROLE_WORDS.get(g['role'], g['role'])}",
                "note": "",
            }
            for g in groups[:ROWS]
        ],
        "foot": "You confirm each group before it is saved." if ready > 0 else None,
    }


def _system(warnings: list[dict] | None) -> dict | None:
    """One finding said of a hundred papers is one thing to look at. The report names no single check: they are for the app's keeper."""
    count = len({w["code"] for w in warnings or [] if w["severity"] != "info"})
    if not count:
        return None
    return {
        "id": "system",
        "count": count,
        "what": plural(
            count, "system check needs a look", "system checks need a look"
        ),
        "title": "The app found something about itself to look at",
        "why": "These are about the app and how it reads papers, not about a reply. Each one is listed under \u201cHow the app itself is doing\u201d, lower on this page.",
        "decide": None,
        "rows": [],
        "foot": None,
    }


def headline(f: dict[str, Any], found: list[dict]) -> str:
    """The first sentence: what is late and what waits for approval; with neither, the first thing on the list."""
    brief = f.get("brief")
    if brief is None:
        return "Today\u2019s figures could not be read"
    q = brief["queries"]
    late = q["late"]["count"] if q else 0
    waiting = q["waiting"]["count"] if q else 0
    late_words = (
        f"{n(late)} contractor {plural(late, 'question is late', 'questions are late')}"
    )
    wait_words = (
        f"{n(waiting)} {plural(waiting, 'reply waits', 'replies wait')} for approval"
    )
    if late:
        return f"{late_words} and {wait_words}" if waiting else late_words
    overdue = next((x["count"] for x in found if x["id"] == "deliverables"), 0)
    if overdue:
        words = f"{n(overdue)} {plural(overdue, 'deliverable is late', 'deliverables are late')}"
        return f"{words} and {wait_words}" if waiting else words
    if waiting:
        known = q["dated"] > 0 and q["undated"] == 0 and f.get("delivery")
        return f"No known deadline has passed, and {wait_words}" if known else wait_words
    if found:
        return f"{n(found[0]['count'])} {found[0]['what']}"
    if missing_figures(f):
        return "Some of today\u2019s figures could not be read"
    return "Nothing needs you right now"


def missing_figures(f: dict[str, Any]) -> list[str]:
    """The parts that could not be read, in words."""
    parts = (
        ("queries and papers", "brief"),
        ("reviews", "reviews"),
        ("missing standards", "missing"),
        ("deliverables", "delivery"),
        ("system checks", "warnings"),
        ("suggested roles", "roles"),
    )
    return [words for words, key in parts if f.get(key) is None]


def day_words(day: str | date) -> str:
    """"Thursday 24 December", written out here so the computer's language setting never changes it."""
    d = date.fromisoformat(day) if isinstance(day, str) else day
    return f"{DAY[d.weekday()]} {d.day} {MONTH[d.month - 1]}"


DAY = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTH = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip


def due_title(due: list[dict]) -> str:
    sizes = [len(d["queries"]) for d in due]
    if not any(sizes):
        return f"No reply is due in the next {len(due)} days"
    most = max(sizes)
    busiest = sizes.index(most)
    if most > 1 and sizes.count(most) == 1:
        day = "Today" if busiest == 0 else day_words(due[busiest]["day"])
        return f"{day} is the busiest day: {most} replies are due"
    first = next(i for i, size in enumerate(sizes) if size)
    return f"The next reply is due {'today' if first == 0 else 'on ' + day_words(due[first]['day'])}"


def due_note(q: dict) -> str:
    dated, later, undated = q["dated"], q["due_later"], q["undated"]
    words = f"Contractor questions by deadline: {n(dated)} {plural(dated, 'has', 'have')} a clear one"
    words += f", {n(later)} of them later than this." if later else "."
    if undated:
        words += f" {n(undated)} more {plural(undated, 'has', 'have')} none, so the app cannot tell when {plural(undated, 'it is', 'they are')} late."
    return words


def reading_title(d: dict) -> str:
    if d["total"] == 0:
        return "There are no papers you can open yet"
    if d["ready"] == d["total"]:
        return f"All {n(d['total'])} papers can be searched"
    return f"{n(d['ready'])} of {n(d['total'])} papers can be searched now"


def missing_title(rows: list[dict], cited: int) -> str:
    """`rows`: those nobody has asked for yet; `cited`: every cited standard that is not held, asked for or not."""
    if not rows:
        if cited == 0:
            return "Every standard our papers cite is in the library"
        return (
            "The one missing standard has been asked for"
            if cited == 1
            else f"All {n(cited)} missing standards have been asked for"
        )
    asked = cited > len(rows)
    if len(rows) == 1 or len(rows[0]["cited_by"]) > len(rows[1]["cited_by"]):
        first = rows[0]["identifier"]
        return f"{first} is the {'one to ask for first' if asked else 'missing standard cited most'}"
    return (
        f"{n(len(rows))} missing standards have not been asked for yet"
        if asked
        else f"{n(len(rows))} cited standards are not in the library"
    )


def change_words(change: dict) -> str:
    k = change["count"] or 0
    ref = tag_of(change) or change["ref"]
    return {
        "papers_added": f"{n(k)} {plural(k, 'paper was', 'papers were')} added to the library.",
        "values_corrected": f"{n(k)} register {plural(k, 'value was', 'values were')} corrected by a person.",
        "query_received": f"{ref or 'A query'} came in.",
        "follow_up_received": f"A follow-up came in on {ref or 'a query'}.",
        "reply_written": f"A new reply was written for {ref or 'a query'}.",
        "reply_approved": f"The reply to {ref or 'a query'} was approved.",
    }.get(change["what"], "")
