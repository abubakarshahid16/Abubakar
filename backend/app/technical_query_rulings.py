"""EARLIER REPLIES FOR A QUERY'S REPLY (independent scorer, 16 Dec 2026: a query that refers to, or depends on, a ruling already given in
another query or CFC was drafted without that earlier record, and the COMPANY replies already stored in the library for related queries
were missed). Found by code; the AI uses them; code never writes a COMPANY position itself.

ONE WORDING (review A of #2268): every earlier reply is an "earlier COMPANY reply (to be confirmed as a ruling)", a mail sent from the
mailbox an "earlier reply sent by mail" (a mail may be an acknowledgement or a holding reply), and none is a ruling until an engineer
confirms it; the place, the context, the lines beside the draft and the reply prompt (`answer._QUERY_REPLY_LEAD`) say the same.

Two kinds of earlier record, each only when the person may read it (rule 5: a filter that only narrows; anything else is counted, never
named):
  * A LIBRARY REPLY: a recognised TQ / CFC / IQ form in the library holding a written COMPANY reply (`correspondence_items`, state
    "approved" = signed, or "reply_unsigned" = written, signing not proven). Its reply area becomes a proposed source of the query
    (`technical_queries.store_found`: verbatim on its page), so the reply can cite it and every existing check judges it. Whether a row
    is such a reply, and its signing, are read NOW from `correspondence_items` (`ruling_docs`), never from the stored place;
    `evidence_authority` labels an unsigned one "a letter or message, not a signed reply".
  * A QUERY RECORD IN THIS APP: the earlier query the request names, when the person may see it: its reply SENT from the mailbox (the
    papers it relied on are not recorded: said), or its draft an engineer APPROVED (the latest decision). A draft nobody approved is
    never a reply: it is said to be a draft, and its text is never given. An approved draft that cites a document the person may not
    read is counted, never given. These are context for the connected Claude app (`context_text`) and a line beside every draft
    (`marks`); they are not documents, so they are never S sources. The draft stores their ids and the documents they cite
    (`refs_of`), and a viewer who may not see each of them is not shown that draft or its lines (`api.technical_queries._safe_item`).

Found by: (a) EXPLICIT NUMBERS: every TQ / CFC / IQ number the request writes, in its wording, e-mails or attachments
(`technical_query_refs.numbers_in`, the subject parser's
own recogniser), other than the query's own; a bare number ("CFC-5") is read under the query's own prefix; (b) THE SAME SUBJECT: one
search of the readable library replies for the query's wording (`search.search`, the evidence lane's relevance floor), and the earlier
query records whose wording shares enough key words (`technical_query_match.score`). A number named but with no reply held is said:
"referred to but not held".

BENCHMARKS (`correspondence_store.policy()` not "normal"): what the evidence job holds out is held out here too (the tested query's own
number under any prefix, every correspondence item not proven dated before it, the held-out numbers under the strict policy, and the
bodies of e-mails after the first: `technical_query_material.held_out_message_ids`); a query record's reply is used only when its own
number is not held out and its date (sent, or approved) is before the tested query's own date; an unknown date holds it out.
Nothing here leaves the machine; nothing logs text.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from .db import rows_at_once

#: The correspondence states that hold a written COMPANY reply (`correspondence.STATES`).
REPLY_STATES = ("approved", "reply_unsigned")
#: How many library replies one query takes: named by number, and found by subject.
MAX_NAMED_REPLIES = 4
#: COMPANY's signed replies are a few sentences each, and they show how it decides: enough of them for every kind of request a query makes.
MAX_RELATED_REPLIES = 8
#: How many earlier query records (named, then same subject) one query takes, and how much of each reply is given.
MAX_RECORDS = 4
REPLY_CHARS = 1500
#: The start of every place an earlier library reply is stored under (`query_evidence.locator`): how the draft finds them first.
PLACE_START = "Earlier reply to "
#: Query statuses after an engineer approved the reply (the decision may also be read directly).
_DECIDED = ("approved", "send_pending", "sent", "awaiting_confirmation", "resolved")
#: The start of every line this module puts beside a draft (`technical_query_auto.stored_reply_marks` reads it back).
#: Every line about earlier replies starts with one of these (whole words for one and for many); MARK_START is their common start,
#: used to find the lines.
ONE_START, MANY_START = "Earlier reply", "Earlier replies"
MARK_START = "Earlier repl"
#: The one wording for every earlier reply, wherever it is said (place, context, marks, the reply prompt): none is a ruling until an
#: engineer confirms it (review A of #2268).
TO_CONFIRM = "to be confirmed as a ruling"


@dataclass
class Found:
    passages: list[dict[str, Any]] = field(
        default_factory=list
    )  # library replies, as search-shaped passages to store
    records: list[dict[str, Any]] = field(
        default_factory=list
    )  # earlier query records in this app
    not_held: list[str] = field(
        default_factory=list
    )  # numbers named with no reply held
    hidden: int = (
        0  # named numbers held only where the person may not read: counted, never named
    )
    benchmark_out: int = 0  # held out by a benchmark: counted
    #: the numbers of earlier replies held only as ANOTHER query's returned form (filed into the library): kept as sources of the query;
    #: a lane that does not give query attachments to the draft says them beside it (`marks`), never silent (review B of #2303)
    forms: list[str] = field(default_factory=list)
    #: references of earlier replies held to THIS query's own number: said, never a source (`same_query_reply_ids`)
    same_query: list[str] = field(default_factory=list)
    #: the same, when the number alone matches (either side has no project prefix): possibly this query's own earlier reply
    possibly_same: list[str] = field(default_factory=list)


# ------------------------------------------------------------------------------------------------ numbers the request names


def _texts(conn, item: dict[str, Any]) -> list[str]:
    """The request's own words: its wording, the contractor's e-mails (in a benchmark, never an e-mail after the first) and its
    attachments' pages as read for it, without what COMPANY has written in its own boxes."""
    from . import technical_query_company_words, technical_query_material

    held = (
        technical_query_material.held_out_message_ids(conn, item["id"])
        if item.get("id")
        else frozenset()
    )
    texts = [
        item.get("confirmed_question") or "",
        item.get("edited_question") or "",
        item.get("proposed_question") or "",
    ]
    texts += [technical_query_company_words.mail(m.get("body_main") or m.get("body")) for m in item.get("messages") or []
              if m.get("is_inbound", 1) and str(m.get("id")) not in held]  # fmt: skip
    # the query's own attachments as read for it (a form often cites the earlier ruling: 1 live query's form names 11 others); the
    # evidence job reads them afresh, with a benchmark's later e-mails' attachments already left out
    texts += [
        str(c.get("text") or "")
        for c in item.get("attachment_context") or []
        if isinstance(c, dict)
    ]
    return texts


def named_numbers(conn, item: dict[str, Any]) -> list[str]:
    """Every other query number the request writes, as a full reference: a bare "CFC-5" under the query's own prefix (a contractor
    citing a bare number means its own project's); the query's own number never."""
    from .technical_query_refs import numbers_in

    own = (item.get("ref_key") or "").upper()
    own_bare = (
        f"{(item.get('ref_type') or '').upper()}-{item.get('ref_number')}"
        if item.get("ref_type")
        else ""
    )
    prefix = own[: -len(own_bare)] if own_bare and own.endswith(own_bare) else ""
    out: list[str] = []
    for ref in numbers_in("\n".join(_texts(conn, item))):
        full = ref["reference"] if ref["prefixed"] else f"{prefix}{ref['reference']}"
        bare = f"{ref['type']}-{ref['number']}"
        if full == own or (not ref["prefixed"] and bare == own_bare):
            continue
        if full not in out:
            out.append(full)
    return out


# ------------------------------------------------------------------------------------------------ library replies


def reply_rows(conn, within: frozenset[str] | None = None) -> dict[str, dict[str, Any]]:
    """The library documents holding a written COMPANY reply WITH a number: {document id: {reference, state, date}} (read by the current
    recogniser only, as `technical_query_contracts.approved_reply_ids`). `within` narrows."""
    from .correspondence_store import RECOGNISER_VERSION

    try:
        rows = conn.execute(
            "SELECT document_id, reference, state, reply_date, form_date FROM correspondence_items"
            f" WHERE state IN ({','.join('?' * len(REPLY_STATES))}) AND reference IS NOT NULL AND recogniser_version = ?",
            (*REPLY_STATES, RECOGNISER_VERSION),
        ).fetchall()
    except sqlite3.OperationalError:  # no correspondence table yet
        return {}
    return {
        str(r[0]): {"reference": r[1], "state": r[2], "date": r[3] or r[4]}
        for r in rows if within is None or str(r[0]) in within
    }  # fmt: skip


_REF_TAIL = re.compile(r"(TQ|CFC|IQ)-(\d{1,50})\s*$")


def same_query_split(rows: dict[str, dict[str, Any]], item: dict[str, Any]) -> tuple[frozenset[str], frozenset[str]]:
    """(certain, possible): the reply rows (`reply_rows`) whose number is THIS query's own (type and running number, zeros ignored:
    TQ-80 = TQ-00080 = <project>-TQ-00080). CERTAIN: both sides carry the same project prefix. POSSIBLE: either side carries none (a
    bare number can be any project's, so it may be this query's own earlier reply). Two different known prefixes are two queries."""
    kind, number = str(item.get("ref_type") or "").upper(), str(item.get("ref_number") or "")
    if not kind or not number.isdigit():
        return frozenset(), frozenset()
    own_key = str(item.get("ref_key") or "").upper()
    own_bare = f"{kind}-{number}"
    own_prefix = own_key[: -len(own_bare)] if own_key.endswith(own_bare) else ""
    certain: set[str] = set()
    possible: set[str] = set()
    for doc, row in rows.items():
        ref = str(row["reference"] or "").upper()
        m = _REF_TAIL.search(ref)
        if not m or m.group(1) != kind or int(m.group(2)) != int(number):
            continue
        prefix = ref[: m.start()]
        if prefix and own_prefix:
            if prefix == own_prefix:
                certain.add(doc)
        else:
            possible.add(doc)
    return frozenset(certain), frozenset(possible)


def same_query_reply_ids(conn, item: dict[str, Any]) -> frozenset[str]:
    """The library documents that are, or may be, THIS query's own number, whatever the recogniser read on them: a signed reply that is a
    scan without words reads as unanswered, and the lock then let it through (25 Dec 2026). Such a paper is this query's own history, never
    support for its reply (circular: 22 Dec 2026 walk); a reply read as one is said beside the draft (`marks`). The query's
    number in a file name counts too, however it is written ("TQ_00007", "TQ 7") and whatever stands before it. A contract paper or a company
    standard stays usable unless it is linked to the query or a written reply was read on it."""
    try:
        rows = rows_at_once(conn,
            "SELECT i.document_id, i.reference, i.query_id, i.state, d.filename, c.document_role FROM correspondence_items i"
            " JOIN documents d ON d.id = i.document_id LEFT JOIN document_classification c ON c.document_id = i.document_id")  # fmt: skip
    except sqlite3.OperationalError:  # no correspondence table yet
        return frozenset()
    kind, number = str(item.get("ref_type") or ""), str(item.get("ref_number") or "")
    named = re.compile(rf"(?<![A-Za-z]){re.escape(kind)}[\s_-]{{0,3}}0{{0,20}}{int(number)}(?!\d)", re.IGNORECASE) if kind and number.isdigit() else None
    own: set[str] = set()
    for doc, reference, query_id, state, filename, role in rows:
        if query_id and query_id == item.get("id"):
            own.add(str(doc))
        elif role in ("CONTRACT_DOCUMENT", "COMPANY_STANDARD") and state not in REPLY_STATES:
            continue
        elif any(same_query_split({"d": {"reference": reference}}, item)) or (named and named.search(filename or "")):
            own.add(str(doc))
    return frozenset(own)


def numbered_reply_ids(readable: frozenset[str], conn) -> frozenset[str]:
    """The readable library documents holding a numbered COMPANY reply, signed or not (the look-through may cite them; each is labelled
    by `evidence_authority`: an unsigned one is "a letter or message, not a signed reply")."""
    return frozenset(reply_rows(conn, frozenset(readable)))


def earlier_reply_attachments(conn, query_id: str | None) -> frozenset[str]:
    """The attachments of OTHER queries that hold a written, numbered COMPANY reply (`reply_rows`: a TQ / CFC form returned with the
    reply filled in): an earlier reply of the same project, never this query's own attachment (owner, 16 Dec 2026: earlier rulings in
    the same query set were reported "not found" because every query attachment was left out of every search). Whether the person may
    read one is decided where it is used, as for every source; under a benchmark the held-out documents stay held out there too."""
    replies = frozenset(reply_rows(conn))
    if not replies:
        return frozenset()
    own = {
        str(r[0])
        for r in conn.execute(
            "SELECT a.document_id FROM query_attachments a JOIN query_messages m ON m.id=a.message_id"
            " WHERE m.query_id=? AND a.document_id IS NOT NULL",
            (query_id or "",),
        )
    }
    others = {
        str(r[0])
        for r in conn.execute("SELECT DISTINCT document_id FROM query_attachments WHERE document_id IS NOT NULL")
    }
    return frozenset((others & replies) - own)


def place(reference: str, state: str, date: str | None) -> str:
    """Where an earlier library reply is stored: its number, its date and whether its signing is proven (never a ruling until it is)."""
    when = f"dated {date}" if date else "date not read"
    signed = "signed on its form" if state == "approved" else "signing not proven"
    return f"{PLACE_START}{reference} (earlier COMPANY reply, {when}; {signed}; {TO_CONFIRM})"


def ruling_docs(conn) -> dict[str, dict[str, Any]]:
    """The library documents holding a numbered earlier reply, read NOW (`reply_rows`): whether an evidence row is an earlier reply,
    and its signing, are decided from this, never from the place stored with the row (review A of #2268: a stored place can be stale)."""
    return reply_rows(conn)


def is_ruling_row(
    row: dict[str, Any], docs: dict[str, dict[str, Any]] | None = None
) -> bool:
    """An evidence row of a library document that holds a numbered earlier reply (as read now; `docs` from `ruling_docs`)."""
    if docs is None:
        from .db import connect

        with connect() as conn:
            docs = ruling_docs(conn)
    return str(row.get("document_id")) in docs


def placed(row: dict[str, Any], docs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The evidence row with its place as read NOW (number, date, signing), for the prompt; any other row unchanged."""
    meta = docs.get(str(row.get("document_id")))
    return (
        {**row, "locator": place(meta["reference"], meta["state"], meta["date"])}
        if meta
        else row
    )


def refs_of(found: Found) -> dict[str, list[str]]:
    """What a draft written with `found` rests on, ids only, stored with it (`query_drafts.earlier_rulings_json`): the earlier query
    records and the documents their replies cite. A viewer who may not see each of them is not shown the draft or its lines."""
    return {
        "queries": sorted({str(r["query_id"]) for r in found.records}),
        "documents": sorted(
            {str(d) for r in found.records for d in r.get("cites") or []}
        ),
    }


def reply_passage(conn, document_id: str) -> dict[str, Any] | None:
    """The reply area of a library form as a passage on its own page: from the COMPANY reply heading (else the last reply heading) to at
    most REPLY_CHARS further on that page. None when no heading is on a readable page."""
    from . import correspondence
    from . import technical_queries as tq

    last = company = (
        None  # as `correspondence._reply_area`: a COMPANY heading wins wherever it is; else the LAST reply heading
    )
    for row in tq._source_pages(conn, document_id, 1, 80):
        text = tq._page_text(row)
        for line in text.splitlines():
            head, _rest = correspondence._heading(line.strip())
            if head is None:
                continue
            last = (row["page_no"], text[text.find(line) :])
            if head.startswith("company"):
                company = last
    pick = company or last
    if pick is None:
        return None
    body = pick[1][:REPLY_CHARS]
    if len(pick[1]) > REPLY_CHARS and " " in body:
        body = body.rsplit(" ", 1)[0]
    return (
        {
            "document_id": document_id,
            "page_start": pick[0],
            "page_end": pick[0],
            "text": body.strip(),
        }
        if body.strip()
        else None
    )


def _library(
    conn, refs: list[str], readable: frozenset[str], question: str, search: bool, own: frozenset[str] = frozenset()
) -> tuple[list[dict], set[str]]:
    """(the library replies to store, the named numbers they answer). Named ones first, then the same subject's."""
    rows = reply_rows(conn, readable)
    rows = {d: r for d, r in rows.items() if d not in own}
    out: list[dict] = []
    answered: set[str] = set()
    for ref in refs:
        docs = [
            d for d, r in sorted(rows.items()) if (r["reference"] or "").upper() == ref
        ]  # by its identity only
        for doc in docs[:MAX_NAMED_REPLIES]:
            p = reply_passage(conn, doc)
            if (
                p is not None
                and len([o for o in out if o["via"] == "named"]) < MAX_NAMED_REPLIES
            ):
                out.append({**p, **_meta(rows[doc]), "via": "named"})
                answered.add(ref)
    if search and question.strip() and rows:
        seen = {o["document_id"] for o in out}
        # the whole request, then each of its numbered items with its lead line, taken in turn (`subject_texts`): a ruling on ONE item's
        # subject is found though the whole list's wording dilutes it (scorer, 16 Dec 2026: two related items drafted without it)
        lists = [_search(text, frozenset(rows) - seen) for text in subject_texts(question)]
        turns = [h[rank] for rank in range(max((len(h) for h in lists), default=0)) for h in lists if rank < len(h)]
        for hit in turns:
            doc = str(hit.get("document_id"))
            if (
                doc in seen
                or len([o for o in out if o["via"] == "same subject"])
                >= MAX_RELATED_REPLIES
            ):
                continue
            p = reply_passage(conn, doc)
            if p is not None:
                seen.add(doc)
                out.append(
                    {
                        **p,
                        **_meta(rows[doc]),
                        "via": "same subject",
                        "rerank_score": hit.get("rerank_score"),
                    }
                )
    return out, answered


def subject_texts(question: str) -> list[str]:
    """What the same subject is looked for by: the whole request, then, for a request of several numbered items, each item with the
    request's lead line (`technical_query_items`, as the evidence search does: an item's own subject is never diluted by the rest)."""
    from .technical_query_items import MAX_ITEMS, items_of, lead_of

    items = items_of(question)
    lead = lead_of(question) if items else ""
    return [question, *(f"{lead} {it}".strip() for it in items[:MAX_ITEMS])]


def _meta(row: dict[str, Any]) -> dict[str, Any]:
    return {"reference": row["reference"], "state": row["state"], "date": row["date"],
            "locator": place(row["reference"], row["state"], row["date"]), "cited": True}  # fmt: skip


def _search(question: str, within: frozenset[str]) -> list[dict]:
    """The library replies closest to the wording, above the evidence lane's relevance floor (one search, reranked)."""
    from . import search
    from .technical_query_auto import RELEVANCE_FLOOR

    if not within:
        return []
    try:
        res = search.search(
            question[:2000],
            limit=MAX_RELATED_REPLIES * 3,
            rerank=True,
            dense=True,
            allowed_document_ids=within,
        )
    except Exception as exc:  # noqa: BLE001 - a failed search never stops the evidence job; said by its class in the log
        import logging

        logging.getLogger(__name__).info(
            "earlier rulings: the subject search failed (%s)", type(exc).__name__
        )
        return []
    return [
        h
        for h in res.get("hits") or []
        if h.get("rerank_score") is None or float(h["rerank_score"]) >= RELEVANCE_FLOOR
    ]


# ------------------------------------------------------------------------------------------------ query records in this app


#: A subject marked as a test ("[TEST] ...", "(Test) ...", "TEST: ...", "Re: [Test] ..."): the owner's own-mailbox test send. A subject
#: that only starts with the word ("Test pressure ...") is not one. Possessive runs: linear on any subject (50,000 spaces + "x").
_TEST_SUBJECT = re.compile(
    r"^\s*+(?:(?:re|fw|fwd|aw|wg)\s*+:\s*+)*+(?:[\[(]\s*+test\b|test\s*+:)|[\[(]\s*+test\b",
    re.IGNORECASE,
)


def _test_send(conn, message) -> bool:
    """A mail this app sent itself (a test send to the owner's own mailbox, read back into the thread), never an earlier reply: its
    subject is marked as a test, it went to the very address it came from, or its provider id is one of this app's own sends."""
    subject, sender, to, provider_id = message[2], message[3], message[4], message[5]
    if _TEST_SUBJECT.search(
        str(subject or "")
    ):  # possessive runs: linear on any subject (no cap needed)
        return True
    try:
        addresses = {str(a).strip().lower() for a in json.loads(to or "[]")}
    except (TypeError, ValueError):
        addresses = set()
    if sender and str(sender).strip().lower() in addresses:
        return True
    if provider_id:
        try:
            return (
                conn.execute(
                    "SELECT 1 FROM query_sends WHERE provider_message_id=? LIMIT 1",
                    (provider_id,),
                ).fetchone()
                is not None
            )
        except sqlite3.OperationalError:
            return False
    return False


#: At most this many of the engineer's own sentences are pointed at, each cut at a whole word.
MAX_OWN, OWN_CHARS = 8, 400


def _engineers_own(conn, query_id: str, draft_id: str) -> list[str]:
    """The sentences of an approved reply that its engineer wrote: those whose words stand nowhere in the AI's reply before it. Only when a person wrote the
    approved version (on the page, or as a corrected Word file) after an AI's (owner, 24 Dec 2026: the app learns from corrections). They stand in the approved
    reply that goes anyway; the AI's old words are never given: they may rest on papers or queries this person may not see."""
    from .technical_query_complete import sentences_of
    from .technical_query_reply_format import letter_part
    from .technical_query_word_import import is_import

    drafts = [dict(d) for d in conn.execute("SELECT id, model, prompt_version, answer FROM query_drafts WHERE query_id=? ORDER BY version", (query_id,))]

    def by_ai(d: dict[str, Any]) -> bool:
        return bool(str(d["model"] or "").strip()) and not is_import(d)

    def words(text: str) -> str:
        return f" {' '.join(re.findall(r'(?<![\w.])[-\u2212](?=\d)|[a-z0-9]+|[<>\u2264\u2265]', text.casefold()))} "

    at = next((n for n, d in enumerate(drafts) if d["id"] == draft_id), None)
    before = next((d for d in reversed(drafts[:at]) if by_ai(d)), None) if at is not None and not by_ai(drafts[at]) else None
    if before is None:
        return []
    marks = re.compile(r"[ \t]*\[S\d+[^\]]*\]")
    there = words(marks.sub("", before["answer"] or ""))
    lines = (re.sub(r"^\s*(?:[-*\u2022#]+\s+)?", "", line) for line in marks.sub("", letter_part(drafts[at]["answer"])).splitlines())
    own = [" ".join(t.split()).strip("* ") for line in lines for t in sentences_of(line)]  # a minus sign is no bullet
    own = [t for t in own if len(words(t).split()) > 3 and words(t) not in there]
    return [t if len(t) <= OWN_CHARS else t[:OWN_CHARS].rsplit(" ", 1)[0] + " ..." for t in own[:MAX_OWN]]


def _decided_reply(conn, query_id: str) -> dict[str, Any] | None:
    """The query's ruling: its latest reply sent from the mailbox, else the draft of its latest decision when that is an approval;
    {"kind": "sent" | "approved" | "draft", "date", "text", "cites"}; a draft nobody approved has no text."""
    sent = next(
        (
            m
            for m in conn.execute(
                "SELECT body, COALESCE(sent_at, received_at), subject, from_address, to_addresses, provider_message_id FROM query_messages"
                " WHERE query_id=? AND is_inbound=0 ORDER BY received_at DESC, rowid DESC",
                (query_id,),
            )
            if not _test_send(conn, m)
        ),
        None,
    )
    if sent is not None:
        from .technical_query_mail import page_body

        return {
            "kind": "sent",
            "date": sent[1],
            "text": page_body(sent[0])[0],
            "cites": [],
        }
    last = conn.execute("SELECT decision, draft_id, created_at FROM query_decisions WHERE query_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                        (query_id,)).fetchone()  # fmt: skip
    if last is not None and last[0] == "approve" and last[1]:
        draft = conn.execute(
            "SELECT answer, citations_json FROM query_drafts WHERE id=?", (last[1],)
        ).fetchone()
        if draft is not None:
            from .technical_query_reply_format import letter_part

            try:
                cites = [
                    str(c.get("document_id"))
                    for c in json.loads(draft[1] or "[]")
                    if isinstance(c, dict) and c.get("document_id")
                ]
            except ValueError:
                cites = [
                    "?"
                ]  # unreadable citations: treated as a document the person may not read (withheld)
            return {
                "kind": "approved",
                "date": last[2],
                "text": letter_part(draft[0]),  # never the notes written for COMPANY's own engineer
                "cites": cites,
                "own": _engineers_own(conn, query_id, last[1]),
            }
    if conn.execute(
        "SELECT 1 FROM query_drafts WHERE query_id=? LIMIT 1", (query_id,)
    ).fetchone():
        return {"kind": "draft", "date": None, "text": None, "cites": []}
    return None


def _benchmark_gate(conn, item: dict[str, Any]):
    """None in normal use; else a test `(reference, type, number, date) -> bool` that says whether a query record's reply may be used."""
    from . import correspondence_store as cs

    if cs.policy() == "normal":
        return None
    own = cs.own_answer_ids(
        conn, item.get("ref_key"), item.get("ref_type"), item.get("ref_number")
    )
    day = cs.query_date(conn, own)
    held: set[str] = set()
    if cs.policy() == "strict":
        try:
            held = {
                str(r[0]).upper()
                for r in conn.execute("SELECT reference FROM search_holdout")
            }
        except sqlite3.OperationalError:
            held = set()
    own_bare = f"{(item.get('ref_type') or '').upper()}-{item.get('ref_number')}"

    def may(
        reference: str | None, kind: str | None, number: str | None, date: str | None
    ) -> bool:
        # proven to be before the tested query, and not a held-out number or the tested query's own
        return bool(day and date and str(date)[:10] < day) and not (
            (reference or "").upper() in held
            or f"{(kind or '').upper()}-{number}" == own_bare
        )

    return may


def _records(conn, item: dict[str, Any], refs: list[str], allowed: frozenset[str] | None, visible: tuple[str, list],
             question: str) -> tuple[list[dict], set[str], int, int]:  # fmt: skip
    """(the records, the named numbers held as a query here, named ones held but not visible, held out by a benchmark)."""
    from . import technical_query_match

    where, args = visible
    gate = _benchmark_gate(conn, item)
    out: list[dict] = []
    held_named: set[str] = set()
    hidden = benchmark_out = 0
    rows = conn.execute("SELECT id, ref_key, ref_type, ref_number, subject, COALESCE(confirmed_question, edited_question,"
                        " proposed_question, extracted_question, '') FROM technical_queries WHERE id<>?", (item.get("id") or "",)).fetchall()  # fmt: skip
    seen_ids = (
        {r[0] for r in conn.execute("SELECT id FROM technical_queries" + where, args)}
        if where
        else {r[0] for r in rows}
    )
    by_ref: dict[str, list] = {}
    for r in rows:
        by_ref.setdefault((r[1] or "").upper(), []).append(r)

    def take(r, via: str) -> bool:
        nonlocal benchmark_out
        ruling = _decided_reply(conn, r[0]) or {
            "kind": "open",
            "date": None,
            "text": None,
            "cites": [],
        }
        if gate is not None and not gate(r[1], r[2], r[3], ruling["date"]):
            benchmark_out += 1
            return False
        withheld = allowed is not None and any(
            c not in allowed for c in ruling["cites"]
        )
        out.append({"query_id": r[0], "reference": r[1] or (r[4] or "")[:80], "kind": ruling["kind"], "date": ruling["date"], "via": via,
                    "text": None if withheld or ruling["text"] is None else ruling["text"][:REPLY_CHARS], "withheld": withheld,
                    "own": [] if withheld else ruling.get("own") or [], "cites": ruling["cites"]})  # fmt: skip
        return True

    for ref in refs:
        for r in by_ref.get(ref, []):
            held_named.add(ref)
            if r[0] not in seen_ids:
                hidden += 1
                continue
            if len(out) < MAX_RECORDS:
                take(r, "named")
    # the whole request's key words, and each numbered item's (`subject_texts`): an earlier query on one item's subject matches that
    # item's words; held to the whole list's words it never could (half of 40 terms; scorer, 16 Dec 2026)
    term_sets = [t for t in (technical_query_match.key_terms(text) for text in subject_texts(question)) if t]
    if term_sets and len(out) < MAX_RECORDS:
        scored = []
        for r in rows:
            if (
                r[0] not in seen_ids
                or any(o["query_id"] == r[0] for o in out)
                or (r[1] or "").upper() in refs
            ):
                continue
            text = f"{r[4] or ''}\n{r[5] or ''}"
            best = 0
            for terms in term_sets:
                sc = technical_query_match.score(terms, text)
                if sc["count"] >= max(technical_query_match.required(len(terms)), 2):
                    best = max(best, sc["count"])
            if best:
                scored.append((best, r))
        for _count, r in sorted(scored, key=lambda x: -x[0]):
            if len(out) >= MAX_RECORDS:
                break
            take(r, "same subject")
    return out, held_named, hidden, benchmark_out


# ------------------------------------------------------------------------------------------------ the one entry


def _shown(doc: str, readable: frozenset[str] | None, held: frozenset[str]) -> bool:
    """May this reply be named beside the draft: the person may read it and no benchmark holds it out (otherwise only counted)."""
    return (readable is None or doc in readable) and doc not in held


def find(conn, item: dict[str, Any], allowed, *, unrestricted: bool, visible: tuple[str, list], attachment_documents=frozenset(),
         search: bool = True) -> Found:  # fmt: skip
    """The earlier rulings for this query that the person may read (see the module text). `allowed`: the documents the person may read
    (ignored when `unrestricted`); `visible`: the person's own query filter (`technical_queries._visible_where`)."""
    from .technical_query_auto import _held_out, working

    question, _source = working(item)
    held = _held_out(item)
    refs = named_numbers(conn, item)
    # an earlier COMPANY reply returned as ANOTHER query's attachment is an earlier reply for every caller (the evidence job, the local
    # draft's lines, a draft with documents ticked), never only for the app's own selection (scorer, 16 Dec 2026: a ruling in the same
    # query set did not reach a related item); this query's own attachments stay out, an attachment nobody filed into the library stays
    # out of search until it is filed (`technical_queries.unfiled_attachment_ids`; review B of #2303), and readability and the benchmark
    # still decide
    from .technical_queries import unfiled_attachment_ids

    forms = earlier_reply_attachments(conn, item.get("id")) - unfiled_attachment_ids(conn)
    attachment_documents = frozenset(attachment_documents) - forms
    readable = None if unrestricted else frozenset(str(d) for d in allowed)
    all_rows = reply_rows(conn)
    certain_own, possible_own = same_query_split(all_rows, item)
    own_replies = certain_own | possible_own
    every = frozenset(all_rows) - own_replies
    within = (
        (every if readable is None else every & readable)
        - frozenset(attachment_documents)
        - held
    )
    passages, answered = _library(conn, refs, within, question, search, own_replies)
    records, held_named, hidden, benchmark_out = _records(
        conn, item, refs, readable, visible, question
    )
    answered |= {
        r["reference"].upper()
        for r in records
        if r["via"] == "named" and r["kind"] in ("sent", "approved")
    }
    # a named number whose reply is held only where the person may not read it (counted, never named), or held out by a benchmark
    out_of_reach = {
        d: row
        for d, row in reply_rows(conn).items()
        if d not in within and d not in attachment_documents
    }
    unreadable = {ref for ref in refs if ref not in answered and ref not in held_named
                  and any((row["reference"] or "").upper() == ref and d not in held for d, row in out_of_reach.items())}  # fmt: skip
    benchmark_out += len({ref for ref in refs if ref not in answered and ref not in held_named and ref not in unreadable
                          and any((row["reference"] or "").upper() == ref and d in held for d, row in out_of_reach.items())})  # fmt: skip
    found = Found(
        passages=passages,
        records=records,
        hidden=hidden + len(unreadable) + len({d for d in own_replies if not _shown(d, readable, held)}),
        benchmark_out=benchmark_out,
        same_query=sorted({str(all_rows[d]["reference"]) for d in certain_own if _shown(d, readable, held)}),
        possibly_same=sorted({str(all_rows[d]["reference"]) for d in possible_own if _shown(d, readable, held)}),
        forms=sorted({str(p["reference"]) for p in passages if str(p.get("document_id")) in forms and p.get("reference")}),
    )
    found.not_held =[ref for ref in refs if ref not in answered and ref not in held_named and ref not in unreadable
                      and not any((row["reference"] or "").upper() == ref for row in out_of_reach.values())]  # fmt: skip
    return found


def store(conn, query_id: str, found: Found, question: str) -> int:
    """Keep each library reply as a proposed source of the query, found for this wording (`technical_queries.store_found`: verbatim on
    its page); how many were kept."""
    from . import technical_queries
    from .technical_query_auto import key
    from .technical_query_match import key_terms

    terms, kept = key_terms(question), 0
    for p in found.passages:
        stored = technical_queries.store_found(
            conn, query_id, p, terms=terms, found_for=key(question)
        )
        if stored is not None and not stored.get("turned_down"):
            # the place as read now: a passage kept earlier (by the general search, or before a re-reading) keeps no stale place
            if not stored.get("other_file"):
                conn.execute(
                    "UPDATE query_evidence SET locator=? WHERE id=?",
                    (p["locator"], stored["evidence_id"]),
                )
            kept += 1
    return kept


def prepare(item: dict[str, Any], allowed, *, unrestricted: bool, visible: tuple[str, list], attachment_documents=frozenset(),
            search: bool = True) -> Found:  # fmt: skip
    """`find` and `store` in one connection (the draft route before it reads the sources). A query past drafting (approved, sent,
    closed) only finds: its sources are never added to."""
    from .db import connect
    from .technical_query_auto import PREPARABLE, working

    with connect() as conn:
        found = find(conn, item, allowed, unrestricted=unrestricted, visible=visible, attachment_documents=attachment_documents,
                     search=search)  # fmt: skip
        if (
            item.get("id")
            and found.passages
            and item.get("status") in (*PREPARABLE, "awaiting_review")
        ):
            store(conn, item["id"], found, working(item)[0])
    return found


# ------------------------------------------------------------------------------------------------ what the AI and the engineer see


_KIND_WORDS = {
    "sent": f"earlier reply sent by mail ({TO_CONFIRM})",
    "approved": f"earlier COMPANY reply ({TO_CONFIRM})",
    "draft": "only a draft, not a reply",
    "open": "held here, not answered yet",
}


#: Before the engineer's own sentences in the context: how COMPANY decides, held to the sources like every other thing said there.
OWN_START = ("  Of this reply, COMPANY's engineer wrote these sentences in place of the AI's. Where this request is the same case, decide it the same way when a clause "
             "among your sources says so; the clause decides, never this line:")


def context_text(found: Found) -> str:
    """The earlier query records as one labelled context block for the connected Claude app ("" when none): each with its number, its
    date and what it is. Never a source number: the reply names the earlier query by its number."""
    lines = []
    for r in found.records:
        head = f"- {r['reference']}: {_KIND_WORDS[r['kind']]}" + (
            f", {str(r['date'])[:10]}" if r.get("date") else ""
        )
        if r["withheld"]:
            lines.append(
                head + " (its text cites a document you may not read: not given)."
            )
        elif r["text"]:
            # a mail sent from the mailbox records no papers it relied on: said, so it is never read as resting on a source
            unknown = (
                " (sent by mail: the papers it relied on are not recorded)"
                if r["kind"] == "sent"
                else ""
            )
            lines.append(head + unknown + ":\n" + r["text"])
            if r.get("own"):
                lines.append(OWN_START + "".join(f"\n  - {c}" for c in r["own"]))
        else:
            lines.append(head + " (no text given: a draft is never a reply).")
    if not lines:
        return ""
    return (f"EARLIER REPLIES IN THIS APP (context, not an S source; each is an earlier COMPANY reply {TO_CONFIRM}, never a ruling "
            "by itself; a draft is not a reply; where one bears on the request, name its number and say it is to be confirmed):\n"
            + "\n".join(lines))  # fmt: skip


def app_context(conn, found: Found) -> str:
    """`context_text` for the connected Claude app: an approved reply that cites a file on the block list is withheld too (the app's
    own block, `technical_query_material._blocked`)."""
    from .technical_query_material import _blocked

    for r in found.records:
        if r["text"] and any(_blocked(conn, d) for d in r.get("cites") or []):
            r["text"], r["withheld"] = None, True
    return context_text(found)


def marks(
    found: Found, *, given: int | None = None, records_given: bool = False
) -> list[str]:
    """The lines beside a draft (each short, each saying an earlier reply is to be confirmed as a ruling): the earlier replies found and whether the AI was given them, and what the request names
    that is not held. `given`: how many earlier library replies are among the draft's sources (None: as found); `records_given`: the
    query records went to the AI as context (the connected Claude app). A named query that is only a draft or still open is shown by
    the page's own list of named queries (`technical_query_refs`), not again here."""
    out = []
    short = {
        "sent": "mail",
        "approved": "approved",
    }  # the kind in one word: a mail sent, or a draft an engineer approved
    for r in found.records:
        if r["via"] != "named" or r["kind"] not in ("sent", "approved"):
            continue
        when = f", {str(r['date'])[:10]}" if r.get("date") else ""
        given_words = (
            "given to the AI" if records_given and r["text"] else "read it first"
        )
        out.append(
            f"{ONE_START} {r['reference']} ({short[r['kind']]}{when}), {given_words}: {TO_CONFIRM}."
        )
    related = [
        r["reference"]
        for r in found.records
        if r["via"] == "same subject" and r["kind"] in ("sent", "approved")
    ]
    if related:
        out.append(
            f"{ONE_START} on the same subject: {related[0]}. Check it still applies."
            if len(related) == 1
            else f"{MANY_START} on the same subject: {', '.join(related)}. Check they still apply."
        )
    replies = len(found.passages) if given is None else given
    if replies:
        out.append(
            f"{ONE_START}: 1 from the library given to the AI, {TO_CONFIRM}."
            if replies == 1
            else f"{MANY_START}: {replies} from the library given to the AI, each {TO_CONFIRM}."
        )
    if found.forms and not records_given:
        # held only as another query's returned form: a lane that does not give query attachments to the draft says so (the
        # connected Claude app is given it with the query's sources)
        many = len(found.forms) > 1
        out.append(
            f"{MANY_START if many else ONE_START} held only as another query's returned form: {', '.join(found.forms)}. "
            f"Read {'them' if many else 'it'} first, {TO_CONFIRM}."
        )
    for refs, lead in ((found.same_query, f"{ONE_START} to this same query is held"),
                       (found.possibly_same, f"{ONE_START} that is possibly this query's own is held")):
        if refs:
            names = ", ".join(refs[:5]) + (f" and {len(refs) - 5} more" if len(refs) > 5 else "")
            out.append(f"{lead} ({names}): it is this query's own history, not used as support.")
    if found.not_held:
        out.append(
            f"{ONE_START if len(found.not_held) == 1 else MANY_START} referred to but not held: {', '.join(found.not_held)}. Ask for {'it' if len(found.not_held) == 1 else 'them'}."
        )
    if found.hidden:
        out.append(
            f"{ONE_START if found.hidden == 1 else MANY_START} held that you may not read: {found.hidden}. Not used."
        )
    if found.benchmark_out:
        out.append(
            f"{ONE_START if found.benchmark_out == 1 else MANY_START} held out by the benchmark: {found.benchmark_out}."
        )
    return out
