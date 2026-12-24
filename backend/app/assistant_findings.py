"""What the contractors' questions tell the business (owner, 24 Dec 2026: the assistant must give business insight).

Counted by code from the records of the TQ and CFC page, over the queries the person may see (`chat_queries._rows`); no AI, nothing
is written. Each finding says what was counted, what it means, what to decide, and names its queries. Four rules:

  * a finding appears only with enough records behind it (the limits below); a figure that is not known is left out, never 0;
  * a paper is named only when the person may open it (CLAUDE.md rule 5); one they may not open is not mentioned;
  * no lateness and no reply speed: most open queries have no firm deadline and the approvals of the first weeks were recorded on one
    day (counted 24 Dec 2026), so either figure would mislead;
  * the app holds no cost figures, so no finding gives one.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date
from typing import Any

from . import chat_queries as Q
from . import technical_query_inbox as inbox
from .db import connect

#: The fewest queries behind a pattern (a paper, a discipline), and with a known discipline before one is named.
PATTERN = 3
KNOWN = 5
#: How many queries a finding names; the rest are counted.
NAMED = 5


def _days(n: int) -> str:
    return f"{n} day{'' if n == 1 else 's'}"


def _replies(n: int) -> str:
    return f"{n} {'reply' if n == 1 else 'replies'}"


def _finding(key: str, title: str, means: str, decide: str, rows: list, ask: str | None = None) -> dict[str, Any]:
    named = rows[:NAMED]
    titles = Q._titles(named)
    return {"key": key, "title": title, "means": means, "decide": decide, "ask": ask, "more": len(rows) - len(named),
            "queries": [{"id": r.row["id"], "ref": Q._ref(r), "title": titles[r.row["id"]]} for r in named]}  # fmt: skip


def _unsent(rows: list, today: date) -> dict | None:
    ready = [r for r in rows if r.status == inbox.APPROVED]
    if not ready:
        return None
    days = Q._event_days(inbox.APPROVED)
    ready.sort(key=lambda r: max(days.get(r.row["id"]) or {today}))
    known = [(today - max(days[r.row["id"]])).days for r in ready if days.get(r.row["id"])]
    longest = f" The longest has waited {_days(max(known))} since its approval." if known and max(known) > 0 else ""
    one = len(ready) == 1
    return _finding("unsent", f"{_replies(len(ready))} approved, no sending recorded",
                    f"The app does not send replies to contractors and may not know that one already went out. If {'this one' if one else 'one'} never went out, the contractor is still waiting.{longest}",
                    f"{Q.CHECK_FIRST[0].upper()}{Q.CHECK_FIRST[1:]}. If it did, close the query here; if not, send the reply.",
                    ready, "Which queries are approved but not sent?")  # fmt: skip


def _source(rows: list, readable: frozenset[str] | None) -> dict | None:
    """The paper the newest replies of the most queries rest on."""
    ids = {r.row["id"]: r for r in rows}
    cited: dict[str, set[str]] = defaultdict(set)
    pages: dict[str, Counter] = defaultdict(Counter)
    sql = "SELECT d.query_id, d.citations_json FROM query_drafts d WHERE d.version=(SELECT MAX(version) FROM query_drafts WHERE query_id=d.query_id)"
    for query_id, raw in connect().execute(sql):
        if query_id not in ids:
            continue
        try:
            cites = [c for c in json.loads(raw or "[]") if isinstance(c, dict) and c.get("document_id")]
        except (TypeError, ValueError):
            continue
        for doc, page in {(str(c["document_id"]), c.get("page")) for c in cites}:
            if readable is None or doc in readable:
                cited[doc].add(query_id)
                if isinstance(page, int):
                    pages[doc][page] += 1
    if not cited:
        return None
    doc = min(cited, key=lambda d: (-len(cited[d]), d))
    if len(cited[doc]) < PATTERN:
        return None
    row = connect().execute("SELECT filename FROM documents WHERE id=?", (doc,)).fetchone()
    name = str((row and row["filename"]) or "").rsplit(".", 1)[0].strip()
    if not name:
        return None
    page = pages[doc].most_common(2)
    where = f" Page {page[0][0]} is used most, by {page[0][1]} of them." if page and page[0][1] >= PATTERN and (len(page) == 1 or page[1][1] < page[0][1]) else ""
    behind = sorted((ids[q] for q in cited[doc]), key=lambda r: (r.came is None, r.came or date.max), reverse=True)
    return _finding("source", f"One paper stands behind {len(behind)} questions: {name}",
                    f"The replies to {len(behind)} different questions rest on it.{where}",
                    "Read that paper once with the contractor: one meeting may settle several questions.", behind)  # fmt: skip


#: The part of all queries whose discipline must be known: a "most" over a third of them may name the wrong one (seen on real records).
SURE = 0.8


def _discipline(rows: list) -> dict | None:
    known = [r for r in rows if r.discipline]
    by = Counter(str(r.discipline).upper() for r in known)
    if len(by) < 2 or len(known) < KNOWN or len(known) < SURE * len(rows):
        return None
    (name, n), (_, second) = by.most_common(2)
    if n < PATTERN or n == second:
        return None
    unknown = len(rows) - len(known)
    left = f" {unknown} more {'has' if unknown == 1 else 'have'} no discipline recorded." if unknown else ""
    mine = sorted((r for r in known if str(r.discipline).upper() == name), key=lambda r: (r.came or date.min), reverse=True)
    return _finding("discipline", f"{name} has the most questions: {n} of {len(known)}",
                    f"This part of the design may leave the most open for the contractor.{left}",
                    "Consider one meeting on this discipline instead of answering each question alone.", mine, "Queries per discipline")  # fmt: skip


def findings(*, user_id: str | None = None, is_admin: bool = False, readable: frozenset[str] | None = None) -> dict[str, Any] | None:
    """{findings, boundary}, the most pressing first (None: the app keeps no technical queries). `readable`: the files the person may
    open, their query attachments included (None: all)."""
    from . import technical_queries

    if not technical_queries.enabled():
        return None
    today = inbox.today()
    rows = [r for r in Q._rows(user_id, is_admin, readable) if not r.test]
    found = [_unsent(rows, today), _source(rows, readable), _discipline(rows)]
    return {"findings": [f for f in found if f], "boundary": f"{Q._boundary(is_admin)} The app holds no cost figures."}
