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
from itertools import pairwise
from typing import Any

ROWS = 4
#: A reply is sent by a person, outside the app. The Dashboard says the same (`needsYou.ts`).
CHECK_FIRST = "The app does not send replies to contractors and may not know that one already went out, so check first."
_TAG = re.compile(r"(?:TQ|CFC|IQ)(?:-[A-Za-z])?-[0-9]+\Z", re.IGNORECASE)
_FILE_END = re.compile(
    r"\.(pdf|docx?|xlsx?|pptx?|txt|msg|eml|png|jpe?g|tiff?|zip)\s*$", re.IGNORECASE
)

_LEADING_NUMBER = re.compile(
    r"^(?:TQ|CFC|IQ)\s*[-\u2013]?\s*[0-9]+\s*[-\u2013:]?\s*", re.IGNORECASE
)


def n(value: int) -> str:
    return f"{value:,}"


def plural(count: int, one: str, many: str) -> str:
    return one if count == 1 else many


def tag_of(query: dict) -> str:
    found = _TAG.search(query.get("ref") or "")
    return found.group(0).upper() if found else ""


def _without_own_number(subject: str, tag: str) -> str:
    """`withoutOwnNumber` of frontend/src/views/technicalQueryQuestion.ts, rule for rule: only the exact own number goes, with the one
    joining sign beside it, and a subject that would be left with nothing is kept whole."""
    parts = re.fullmatch(r"(TQ|CFC|IQ)(-[A-Z])?-([0-9]+)", tag, re.IGNORECASE)
    if not parts:
        return subject
    series = rf"[-\s]?{parts[2][1:]}" if parts[2] else ""
    own = re.compile(
        rf"{parts[1]}{series}[-\s]?0*{int(parts[3])}(?![0-9A-Za-z])", re.IGNORECASE
    )
    out = subject
    for hit in reversed(list(own.finditer(subject))):
        start, end = hit.span()
        before = subject[start - 1] if start else ""
        after = subject[end : end + 1]
        if re.match(r"[0-9A-Za-z]", before):
            continue  # inside another word or number ("XTQ-80")
        join = " "
        if before and before in "([" and after and after in ")]":
            start, end = start - 1, end + 1
        elif before == "-" and after == "-":
            end, join = end + 1, ""
        elif before == "-":
            start -= 1
        elif separator := re.match(r"\s*[-\u2013:](?=\s|$)", subject[end:]):
            end += separator.end()
        out = f"{out[:start]}{join}{out[end:]}"
    out = re.sub(r"\s+", " ", out)
    out = re.sub(r"\s+([.,;:!?)\]])", r"\1", out).strip()
    return out if re.search(r"[0-9A-Za-z]", out) else subject


def _slug_words(topic: str) -> str:
    """`slugWords` of the same file: a file-name-like subject ("Seal-Gas-Panel") in words, codes and tags kept as they are."""
    if not re.fullmatch(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+", topic.strip()):
        return topic
    parts = topic.strip().split("-")

    def code(part: str) -> bool:
        return bool(re.search(r"[0-9]", part)) or len(part) == 1 or part.upper() == part

    if not all(re.match(r"[A-Z0-9]", p) for p in parts) or all(map(code, parts)):
        return topic
    out = parts[0]
    for previous, part in pairwise(parts):
        both = code(part) and code(previous)
        out += ("-" if both else " ") + (part if code(part) else part.lower())
    return out


_NUMBER_RANGE = re.compile(r"\d\s+(?:to|and|&)\s+(?:TQ|CFC|IQ)\b", re.IGNORECASE)
_MAIL_PREFIX = re.compile(r"^(?:(?:fwd?|re)\s*:\s*)+", re.IGNORECASE)
_SHORT_NUMBER = re.compile(r"\b(?:TQ|CFC|IQ(?:-[A-Za-z])?)\s*[-\u2013]?\s*\d+", re.IGNORECASE)


def subject_of(query: dict) -> str:
    """What the query is about, as every list shows it (`listSubject` of the same file): its stored line, else its short title or subject
    without its own number; a subject that is only a file name gives the file name's words."""
    tag = tag_of(query)
    if query.get("about"):
        words = str(query["about"])
    else:
        titles = [_MAIL_PREFIX.sub("", str(query.get(k) or "").strip()) for k in ("title_short", "subject")]
        words = next((t for t in titles if re.search(r"[A-Za-z]{2,}", _SHORT_NUMBER.sub("", t, count=1))), titles[0] or titles[1])
        if _FILE_END.search(words):
            words = _LEADING_NUMBER.sub("", _FILE_END.sub("", words))
            words = re.sub(r"\s+", " ", words.replace("_", " ")).strip()
        words = _slug_words(words if _NUMBER_RANGE.search(words) else _without_own_number(words, tag))
        if not re.search(r"[A-Za-z]{2,}", words):
            words = tag or "No subject"
    return words[:1].upper() + words[1:]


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
        _approved(queries),
        _deliverables(f.get("delivery")),
        _same_number(brief),
        _missing(f.get("missing")),
        _reviews(f.get("reviews")),
        _role(brief),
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
            return f"{n(len(some))} of them"
        return "It" if count == 1 else "All of them"

    def has(some: list[dict]) -> str:
        return plural(len(some), "has", "have")

    told = written or approved or failed
    ready = (
        "reply ready"
        if written
        else "approved, no sending recorded"
        if approved
        else "stopped"
    )

    def line(r: dict) -> dict:
        out = _query_row(r)
        return {**out, "note": f"{out['note']}, {ready}"} if r in told else out

    names = [t for t in map(tag_of, written) if t]
    start = (
        f"Start with {', '.join(names)}: only"
        if len(names) == len(written) and len(written) <= 3
        else "Start with those: only"
    )
    if written:
        title = f"{of(written)} {has(written)} a written reply for an engineer to check"
        decide = "Which engineer checks the replies today?"
    elif approved:
        title = (
            f"{of(approved)} {has(approved)} an approved reply with no sending recorded"
        )
        decide = "Who checks and sends the approved replies today?"
    else:
        decide = "Who answers these today?"
        if failed:
            title = f"{of(failed)} {has(failed)} stopped and {plural(len(failed), 'needs', 'need')} a look"
        elif count == 1:
            title = "It has no reply ready yet"
        else:
            title = "None of them has a reply ready"
    left = (
        f"{start} an engineer\u2019s check is left. "
        if written
        else f"{CHECK_FIRST} "
        if approved
        else ""
    )
    foot = None
    if count > ROWS:
        foot = f"The {ROWS} longest overdue of {n(count)} are shown."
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
        "why": f"A late reply can hold up the contractor\u2019s work. {left}".strip(),
        "decide": decide,
        "rows": [line(r) for r in rows[:ROWS]],  # the worst first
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
            count,
            "reply is written, for an engineer to check",
            "replies are written, for an engineer to check",
        ),
        "title": title,
        "why": "The app has written these replies. Nothing goes to a contractor until an engineer has checked it.",
        "decide": "Which engineer checks them?",
        "rows": [_query_row(r) for r in rows[:ROWS]],
        "foot": f"The first {n(len(rows))} of {n(count)} are shown."
        if count > len(rows)
        else None,
    }


def _approved(q: dict | None) -> dict | None:
    part = (q or {}).get("approved")
    if not part or not part["count"]:
        return None
    count, rows = part["count"], part["rows"][:ROWS]
    return {
        "id": "approved",
        "count": count,
        "what": plural(
            count,
            "approved reply has no sending recorded",
            "approved replies have no sending recorded",
        ),
        "title": plural(
            count,
            "Check whether it went out, then send it",
            "Check whether they went out, then send them",
        ),
        "why": f"An engineer has approved {plural(count, 'this reply. A person sends it, then marks the question as answered', 'these replies. A person sends them, then marks the questions as answered')}. {CHECK_FIRST}",
        "decide": plural(
            count,
            "Who sends it to the contractor?",
            "Who sends them to the contractor?",
        ),
        "rows": [_query_row(r) for r in rows],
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
            "document number is used by more than one file",
            "document numbers are used by more than one file",
        ),
        "title": "The app does not guess which file governs",
        "why": f"{n(numbers)} {plural(numbers, 'number appears', 'numbers appear')} in {n(shared['count'])} files, and the app cannot tell from the papers which one to use. Until a person looks, any of them could be the one that counts.",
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
                "text": (g.get("obtain") or {}).get("publisher") or "",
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
        "foot": f"{shown}The list holds them all." if count > len(rows) else None,
    }


def _role(brief: dict | None) -> dict | None:
    role = need_of(brief, "role")
    if not role or not role["count"]:
        return None
    count = role["count"]
    ready = min(
        role.get("suggested") or 0, count
    )  # the register's own suggestions, the ones its list shows
    if ready == 0:
        title = "Say what each paper is for"
    elif ready == count:
        title = f"The app has a suggestion for {plural(count, 'it', 'each of them')}"
    else:
        title = f"The app has a suggestion for {n(ready)} of the {n(count)}"
    return {
        "id": "role",
        "count": count,
        "what": plural(
            count,
            "paper still needs a person to say what it is for",
            "papers still need a person to say what they are for",
        ),
        "title": title,
        "why": "Each paper is the contract, a standard, or something to review. This tells the app whether to check other papers against it, or to check it.",
        "decide": "What is each paper for: the contract, a standard, or something to review?",
        "rows": [],
        "foot": "Nothing is saved until a person confirms it." if ready > 0 else None,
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
        f"{n(waiting)} written {plural(waiting, 'reply waits for an engineer to check it', 'replies wait for an engineer to check them')}"
    )
    if late:
        return f"{late_words} and {wait_words}" if waiting else late_words
    overdue = next((x["count"] for x in found if x["id"] == "deliverables"), 0)
    if overdue:
        words = f"{n(overdue)} {plural(overdue, 'deliverable is late', 'deliverables are late')}"
        return f"{words} and {wait_words}" if waiting else words
    if waiting:
        known = q["dated"] > 0 and q["undated"] == 0 and f.get("delivery")
        return (
            f"No known deadline has passed, and {wait_words}" if known else wait_words
        )
    still = q["open"] if q else 0
    if still:
        return f"{n(still)} contractor {plural(still, 'question is', 'questions are')} open, none known to be late"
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
    )
    return [words for words, key in parts if f.get(key) is None]


def day_words(day: str | date) -> str:
    """ "Thursday 24 December", written out here so the computer's language setting never changes it."""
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
            return "No missing standard is cited in the papers read so far"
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
        "submittals_added": f"{n(k)} {plural(k, 'submittal', 'submittals')} came in.",
        "papers_reviewed": f"{n(k)} {plural(k, 'paper was', 'papers were')} reviewed by the app.",
        "reviews_signed": f"{n(k)} {plural(k, 'review was', 'reviews were')} signed by an engineer.",
        "values_corrected": f"{n(k)} register {plural(k, 'value was', 'values were')} corrected by a person.",
        "query_received": f"{ref or 'A query'} came in.",
        "follow_up_received": f"A follow-up came in on {ref or 'a query'}.",
        "reply_written": f"A new reply was written for {ref or 'a query'}.",
        "approval_overtaken": f"The reply to {ref or 'a query'} was approved, then written again. The new one is not approved yet.",
        "reply_approved": f"The reply to {ref or 'a query'} was approved.",
    }.get(change["what"], "")
