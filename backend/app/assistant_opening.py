"""What the assistant opens with, never twice the same words (owner, 25 Dec 2026: "do you think it is static"): what came in since this person's last
visit, the first step chosen from the contractor's questions AND the letters with the reason, and questions that fit the page and the day.

Counted by code at each opening over what the person may open; no AI, writes nothing. The time of the last visit comes from the person's own
browser and is a time only."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from . import chat_queries, first_matter, letters
from . import technical_query_inbox as inbox
from .chat_queries import CHECK_FIRST

LETTERS_LATE, LETTERS_OPEN, LATE = "Which letters are late?", "Which letters need a reply?", "What is overdue?"
PROJECT = "Is our project moving forward?"


def _n(count: int, one: str, many: str) -> str:
    return f"{count:,} {one if count == 1 else many}"


def _kind(row) -> str:
    return str(row.row.get("ref_type") or "").upper()


def moment(text: str | None) -> datetime | None:
    """A time a browser sent; None: none, or not a time that has been."""
    try:
        at = datetime.fromisoformat((text or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    at = at if at.tzinfo else at.replace(tzinfo=UTC)
    return at if at <= datetime.now(UTC) else None


def _after(text: Any, at: datetime) -> bool:
    try:
        when = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return False
    return (when if when.tzinfo else when.replace(tzinfo=UTC)) > at


def _past(held: list[dict]) -> list[dict]:
    """Past the reply date and nothing sent, as far as the app knows: without a reply, or with one that is only written (the Letters page's headline)."""
    return [r for r in held if r["side"] != letters.OUT and r["days_late"] and r["state"] in (letters.OPEN, letters.WRITTEN)]


def _waiting(scope, today: date) -> tuple[list[dict], list[dict]]:
    """(the letters the person may open, those of the contractor that need our reply), as the Letters page counts them."""
    rows = letters.overview(scope, today)["rows"]
    return rows, [r for r in rows if r["side"] != letters.OUT and r["state"] == letters.OPEN]


def changes(rows: list, held: list[dict], scope, since: datetime, today: date) -> list[str]:
    """What is new since `since`, the short way: "2 new CFCs", "1 more is past its date". Nothing new: an empty list."""
    from .db import connect

    day, conn, said = inbox.saudi_day(since.isoformat()), connect(), []
    new = [r for r in rows if not r.loaded and _after(r.row["created_at"], since)]
    for kind, one, many in (("TQ", "new TQ", "new TQs"), ("CFC", "new CFC", "new CFCs")):
        if n := sum(1 for r in new if _kind(r) == kind):
            said.append(_n(n, one, many))
    if n := sum(1 for r in new if _kind(r) not in ("TQ", "CFC")):
        said.append(_n(n, "other new question", "other new questions"))
    known = {r.row["id"] for r in rows} - {r.row["id"] for r in new}
    mails = [q for q, at in conn.execute("SELECT query_id, created_at FROM query_messages WHERE is_inbound=1 AND provider<>'library'") if q in known and _after(at, since)]
    if mails:
        said.append(_n(len(mails), "follow-up e-mail", "follow-up e-mails"))
    papers = {d for d, at in conn.execute("SELECT id, uploaded_at FROM documents") if _after(at, since) and scope.may_read(d)}
    came = {r["document_id"] for r in held if r["document_id"]} & papers
    if came:
        said.append(_n(len(came), "new letter", "new letters"))
    late = sum(1 for r in rows if r.owed and (left := r.line["days_left"]) is not None and left < 0 and day and (today - day).days >= -left)
    late += sum(1 for r in _past(held) if day and (today - day).days >= r["days_late"])
    if late:
        said.append(_n(late, "more is past its date", "more are past their date"))
    ours = {r.row["id"] for r in rows if r.owed}
    if n := len({q for q, at in conn.execute("SELECT query_id, created_at FROM query_drafts") if q in ours and _after(at, since)}):
        said.append(_n(n, "reply written or changed", "replies written or changed"))
    if n := len(papers - came):
        said.append(_n(n, "paper added", "papers added"))
    return said


def steps(rows: list, wanting: list[dict], past_letters: list[dict]) -> list[dict]:
    """What waits, the most pressing first: the kind with the most past their date, then what is due today, then what is open."""
    late = [-r.line["days_left"] for r in rows if chat_queries._has(chat_queries.OVERDUE, r)]
    due = sum(1 for r in rows if r.owed and r.line["days_left"] == 0)
    late_letters = [r["days_late"] for r in past_letters]
    money = sum(1 for r in past_letters if r["kind"] == "contract")
    written = sum(1 for r in past_letters if r["state"] == letters.WRITTEN)
    past = []
    if late:
        past.append((len(late), max(late), {"text": f"{_n(len(late), 'contractor question is', 'contractor questions are')} overdue", "ask": LATE}, ""))
    if late_letters:
        past.append((len(late_letters), max(late_letters), {"text": f"{_n(len(late_letters), 'letter past its date still waits', 'letters past their date still wait')} for an answer", "ask": LETTERS_LATE},
                     f"; {money} {'is' if money == 1 else 'are'} about contract, money or claims" * bool(money) + f"; {written} {'has' if written == 1 else 'have'} a reply that is written and not sent" * bool(written)))  # fmt: skip
    out = []
    for count, longest, step, more in sorted(past, key=lambda p: (-p[0], -p[1])):
        waited = f"It is {_n(longest, 'day', 'days')} late" if count == 1 else f"The longest is {_n(longest, 'day', 'days')} late"
        out.append(step | {"late": True, "why": f"{waited}{more}. Start there, and {CHECK_FIRST}."})
    if due:
        out.append({"text": f"{_n(due, 'contractor question is', 'contractor questions are')} due today", "ask": "Which queries are due today?", "late": False, "why": "The last day to answer in time."})
    if (left := sum(1 for r in wanting if not r["days_late"])) > 0:
        out.append({"text": f"{_n(left, 'more letter needs', 'more letters need') if late_letters else _n(left, 'letter needs', 'letters need')} our reply, with no known date passed", "ask": LETTERS_OPEN, "late": False, "why": "By what the app knows, no reply went out."})
    if len(past) > 1:
        out[0]["why"] = f"More of these are late than anything else. {out[0]['why']}" if past[0][0] != past[1][0] else out[0]["why"]
    check = sum(1 for r in rows if r.status == inbox.AWAITING)
    if check and not out:
        out.append({"text": f"{_n(check, 'reply waits', 'replies wait')} for an engineer to check", "ask": "Which replies must an engineer check?", "late": False, "why": "No contractor question is known to be past its date, so among the questions this comes first."})
    return out


def questions(page: str | None, rows: list, wanting: list[dict], used: set[str]) -> list[str]:
    """Questions that fit the page and what the records hold now, the page's own first; what stands on a button already is left out."""
    money = ["Which letters are about money?"] if any(r["kind"] == "contract" for r in wanting) else []
    own = {
        "review": ["Which reviews wait for a signature?", "How many reviews are signed?"], "reports": ["Which reviews wait for a signature?", "How many reviews are signed?"],
        "letters": [*money, LETTERS_LATE, LETTERS_OPEN], "documents": ["How many documents do we have?", "How many contracts do we have?"], "standards": ["How many standards do we have?", "Are my standards searchable?"],
        "analysis": ["How many contracts do we have?"], "ingestion": ["Are my documents searchable?"], "deliverables": [],
    }.get(page or "", [])  # fmt: skip
    if page == "letters" and not any(r["days_late"] for r in wanting):
        own.remove(LETTERS_LATE)
    open_ = [r for r in rows if r.owed]
    soon = any(0 < (r.line["days_left"] or 0) <= 7 for r in open_)
    general = [
        *(["What is due next week?"] if soon else []), *money, PROJECT,
        *[f"How old is the oldest open {kind}?" for kind in ("CFC", "TQ") if any(_kind(r) == kind for r in open_)],
        *(["Which open queries have no deadline?"] if any(chat_queries._has(chat_queries.UNDATED, r) for r in rows) else []),
        *[f"Latest {kind}" for kind in ("CFC", "TQ") if any(_kind(r) == kind for r in rows)],
    ]  # fmt: skip
    return [q for q in dict.fromkeys([*own, *general]) if q not in used]


def paper(document_id: str, scope) -> dict | None:
    """The open paper for the person beside it; None: it is not there, or not theirs to open."""
    from . import chat_presentation, main, states
    from .db import connect

    if not scope.may_read(document_id):
        return None
    row = connect().execute("SELECT status, page_count FROM documents WHERE id=?", (document_id,)).fetchone()
    if row is None:
        return None
    pages = f"It has {_n(row['page_count'], 'page', 'pages')}" if row["page_count"] else "Its pages are not counted yet"
    can = "and can be searched" if row["status"] in states.ANSWERABLE_STATES else "and cannot be searched" if row["status"] in states.NOT_SEARCHABLE_STATES else "and is still being read"
    points = [{"text": "Its newest review waits for a signature.", "to": "/review?show=unsigned"}] if document_id in main.reviews_awaiting(scope) else []
    return {"title": chat_presentation.display_name(chat_presentation._roles([document_id])[document_id]), "head": f"{pages} {can}.", "points": points}


def opening(rows: list, scope, page: str | None, since: str | None, figures: list[dict]) -> dict[str, Any]:
    """{first, first_why, first_ask, also, changes, asks}. `rows`: the questions the person may see."""
    today = inbox.today()
    rows = [r for r in rows if not r.test]
    held, wanting = _waiting(scope, today)
    # on their own page the letters are its own words, said above
    order = steps(rows, *(([], []) if page == "letters" else (wanting, _past(held))))
    if matter := first_matter.known(scope):  # one order for the Dashboard and the assistant: the counts come after it
        why = " ".join(p for p in (matter["words"], f"Next step: {matter['do']}" if matter["do"] else "", matter["known"]) if p)
        order.insert(0, {"text": matter["title"].rstrip("."), "ask": first_matter.ASK, "late": matter["risk"], "why": why or None})
    first, also = (order[0], order[1:3]) if order else (None, [])
    at = moment(since)
    used = {s["ask"] for s in (*([first] if first else []), *also)} | {f["ask"] for f in figures}
    return {
        "first": f"{first['text']}." if first else None, "first_why": first and first["why"], "first_ask": first and first["ask"], "first_late": bool(first and first["late"]), "first_one": matter is not None,
        "also": [{k: s[k] for k in ("text", "ask", "late")} for s in also],
        "changes": changes(rows, held, scope, at, today) if at else None, "asks": questions(page, rows, wanting, used),
    }  # fmt: skip
