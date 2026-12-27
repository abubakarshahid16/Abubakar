"""THE QUERY'S OWN MATERIAL for a Claude draft written by the Claude app connected to this computer (owner, 1 Dec 2026, WORK
PACKAGE 007 AUTHORIZATION, purpose 2: "Technical Query and CFC analysis, including authorized incoming email content, Word and PDF
attachments, tables, formulas, drawings and pictures"; CLAUDE.md rule 1).

What it gives the drafting model: the subject and body of the query's e-mails (never an address) and the text of the query's OWN
attachments page by page, with what was already read from their pictures, equations and notes (`part_search.readings_of`, each
labelled with how it was read). It is CONTEXT, so the model understands what is asked: never a source. The reply still cites only
the numbered sources [S#] (contracts and held standards), and every check of the reply is unchanged: a phrase quoted from this
material is a false quote there, never a citation.

Where it may go: ONLY the connected Claude app (MCP lane, USD 0), never the Claude API, and only the attachments of THIS query
(`own_attachment_ids`), declared with `claude_approved.technical_query_lane(..., own_attachments=...)` so the send gate lets them
past the unfiled-attachment hold for this request alone. The register and the block list are asked first, as everywhere.
Nothing is written here; ids and counts only would ever be logged.
"""

from __future__ import annotations

from . import merged_view, part_search
from .db import connect

#: The most characters of material one draft carries, and of it the most the e-mails may take (a long quoted thread never pushes
#: the attachments out). A cut is always marked, never silent.
MAX_CHARS, MAX_EMAIL_CHARS = 16_000, 4_000
#: The same for the writer that works in one long session (`technical_query_direct`): the question is read whole, a cut only stops a runaway file.
SESSION_ROOM = (120_000, 20_000)
#: The material is never a SOURCE of a stated fact; it IS the basis of the QUESTIONS the reply asks the asking party (IQ benchmark
#: diagnosis, 16 Dec 2026: the drawings showed what changed at the interface, and no impact question was asked).
HEAD = (
    "THE QUERY'S OWN MATERIAL (the asking party's e-mail and its attachments, with what was read from their pictures). It is given "
    "so you understand what is asked, and so you can judge the impact of what the asking party proposes. "
    "It is NOT a source: never cite it, never quote it, never present what the asking party states as verified or as the "
    "COMPANY's position. State facts only from the numbered sources [S#]. You MAY use what this material shows (equipment, "
    "layouts, routing, conditions, the asking party's design stage), together with your general engineering knowledge, to write "
    "the information required from the asking party: questions and requests for documents or values, never findings or verdicts."
)
_KIND = {
    "application/pdf": "PDF",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "Word",
}


def own_attachment_ids(
    conn, query_id: str, allowed_document_ids=None
) -> frozenset[str]:
    """The documents made from THIS query's attachments (never another query's) that the caller may send: one still held apart
    as an attachment goes with the query the caller may see; one an engineer FILED into the library is governed by the library's
    grants like any document (`allowed_document_ids`; None = no filter, for a caller that checked already)."""
    return own_attachment_scope(conn, query_id, allowed_document_ids)[0]


def own_attachment_scope(
    conn, query_id: str, allowed_document_ids=None
) -> tuple[frozenset[str], dict]:
    """(`own_attachment_ids`, a record of what a benchmark held out of them: counts and plain words, never a name or text).

    A benchmark (`correspondence_store.policy` operational or strict) holds out of the query's own inbound attachments: the tested
    query's own answer (`own_answer_ids`: every document carrying its number), under the strict policy a held-out reference
    (`held_out_ids`), and, from an inbound message received AFTER the query's first one (a later e-mail in the thread can carry a
    later reply under another number), every correspondence item not proven dated before the query (`not_dated_before_ids`, the
    evidence search's own rule). The attachments of the ORIGINATING message (the query's first inbound
    message) are the question itself: the dated rule never takes them, so a query whose own date is not known keeps them (fix of
    15 Dec 2026: the picture pass and the material read nothing on a benchmark run). The first message is ONE message, found by its
    id (`_first_message_id`): another received at the very same time counts as later (16 Dec 2026), and so do the BODIES of the
    later messages in the material (`held_out_message_ids`)."""
    from .technical_queries import unfiled_attachment_ids

    ids = frozenset(
        str(r[0])
        for r in conn.execute(
            "SELECT DISTINCT a.document_id FROM query_attachments a JOIN query_messages m ON m.id = a.message_id "
            "WHERE m.query_id = ? AND m.is_inbound = 1 AND a.document_id IS NOT NULL AND a.split_at IS NULL",  # the contractor's mail only, never a reply sent
            (query_id,),
        )
    )
    out, record = _held_out(conn, query_id)
    kept = ids - out
    if ids - kept:
        record = {**record, "held out of its own attachments": len(ids - kept)}
    if allowed_document_ids is None:
        return kept, record
    return kept & (
        frozenset(str(d) for d in allowed_document_ids) | unfiled_attachment_ids(conn)
    ), record


#: Said in the pass record when a benchmark cannot date the tested query (counts and words only).
NO_DATE = (
    "the query's own date is not known: the attachments of its first e-mail were kept; those of later e-mails that are "
    "correspondence were held out"
)


def _held_out(conn, query_id: str) -> tuple[frozenset[str], dict]:
    """What a benchmark holds out of THIS query's own inbound attachments (see `own_attachment_scope`). Normal use: nothing, and
    an empty record."""
    from . import correspondence_store as cs

    if cs.policy() == "normal":
        return frozenset(), {}
    row = conn.execute(
        "SELECT ref_key, ref_type, ref_number FROM technical_queries WHERE id = ?",
        (query_id,),
    ).fetchone()
    own = (
        cs.own_answer_ids(conn, row[0], row[1], row[2])
        if row is not None
        else frozenset()
    )
    record: dict = {"benchmark policy": cs.policy()}
    day = cs.query_date(conn, own)
    if day is None:
        record["query date"] = NO_DATE
    first = _first_message_id(conn, query_id)
    later = frozenset(
        str(r[0])
        for r in conn.execute(
            "SELECT DISTINCT a.document_id FROM query_attachments a JOIN query_messages m ON m.id = a.message_id "
            "WHERE m.query_id = ? AND m.is_inbound = 1 AND a.document_id IS NOT NULL AND m.id IS NOT ?",
            (query_id, first),
        )
    )  # every inbound message but the first one, by its id: one received at the very same time counts as later
    originating = frozenset(
        str(r[0])
        for r in conn.execute(
            "SELECT DISTINCT a.document_id FROM query_attachments a JOIN query_messages m ON m.id = a.message_id "
            "WHERE m.query_id = ? AND m.is_inbound = 1 AND a.document_id IS NOT NULL AND m.id IS ?",
            (query_id, first),
        )
    )
    dated_out = (
        (later - originating) & cs.not_dated_before_ids(conn, day)
        if later
        else frozenset()
    )
    return own | cs.held_out_ids(conn) | dated_out, record


def _first_message_id(conn, query_id: str) -> str | None:
    """The id of the query's FIRST inbound message (the question itself): the earliest received, and of two received at the very
    same time, the one stored first (its row order), so a later e-mail never shares the first one's place by its time alone. None
    when the query has no inbound message."""
    row = conn.execute(
        "SELECT id FROM query_messages WHERE query_id = ? AND is_inbound = 1 ORDER BY received_at IS NULL, received_at, rowid LIMIT 1",
        (query_id,),
    ).fetchone()
    return None if row is None else str(row[0])


def held_out_message_ids(conn, query_id: str) -> frozenset[str]:
    """The inbound messages whose BODY a benchmark holds out of the drafting model's material (fix of 16 Dec 2026): every inbound
    message of the query but its first one (`_first_message_id`), as a later e-mail in the thread can quote or carry the reply under
    test, the same way `_held_out` treats their attachments. Normal use: none."""
    from . import correspondence_store as cs

    if cs.policy() == "normal":
        return frozenset()
    first = _first_message_id(conn, query_id)
    return frozenset(
        str(r[0])
        for r in conn.execute(
            "SELECT id FROM query_messages WHERE query_id = ? AND is_inbound = 1 AND id IS NOT ?",
            (query_id, first),
        )
    )


def _cut(text: str, limit: int, what: str) -> str:
    if len(text) <= limit:
        return text
    return (
        text[:limit]
        + f"\n[cut here: {len(text) - limit} more characters of {what} were not given]"
    )


def _day(received_at) -> str:
    return str(received_at or "")[:10] or "date not known"


def _messages(conn, query_id: str, held: frozenset[str] = frozenset()) -> tuple[list[tuple[str, str]], int]:
    """([(id, the e-mail with its number, day and subject)] of the inbound e-mails given, oldest first; how many a benchmark held out:
    `held_out_message_ids`; neither subject nor body of one goes)."""
    rows = conn.execute(
        "SELECT id, subject, body, received_at FROM query_messages WHERE query_id = ? AND is_inbound = 1 ORDER BY received_at, rowid",
        (query_id,),
    ).fetchall()
    from .technical_query_company_words import mail

    kept = [r for r in rows if str(r[0]) not in held]
    return [
        (str(r[0]), f"E-mail {i} ({_day(r[3])}): {str(r[1] or '').strip()}\n{mail(r[2]).strip()}")
        for i, r in enumerate(kept, start=1)
    ], len(rows) - len(kept)


#: Kept for each older e-mail while the newer ones are given: its heading and its first words.
_OLDER = 400


#: Said when there are several e-mails: "Correction: the lid is 80 mm, not 50 mm" asks nothing, so it stands in no question (28 Dec 2026).
NEWEST_COUNTS = "(The query has several e-mails: where two of them differ, the newest counts, also when it only corrects or withdraws something.)"


def _newest_whole(texts: list[str], limit: int) -> list[str]:
    """The e-mails, oldest first, in `limit` characters: the newest are whole as far as there is room, since a later one corrects an
    earlier one (28 Dec 2026: the cut took the end, so the newest fell out). Each cut is said where it was made."""
    if sum(map(len, texts)) + 2 * max(0, len(texts) - 1) <= limit:
        return texts
    out: list[str] = []
    left = limit
    for n in range(len(texts) - 1, -1, -1):
        room = max(0, left - min(_OLDER, limit // (2 * len(texts))) * n)
        out.append(_cut(texts[n], room, f"e-mail {n + 1}"))
        left -= min(len(texts[n]), room) + 2
    return out[::-1]


def mail_left_out(conn, query_id: str, limit: int) -> int:
    """How many characters of the query's e-mails do not fit into `limit`."""
    texts = [t for _id, t in _messages(conn, query_id)[0]]
    return max(0, sum(map(len, texts)) + 2 * max(0, len(texts) - 1) - limit)


def _blocked(conn, doc: str) -> bool:
    """The block list as the connected Claude app's own gate applies it (any file the owner marked, by name or checksum; the
    register's built-in name block is lifted for the app: owner, #1584, 1 Dec 2026 21:45 PKT): such an attachment is never given.
    A block list that cannot be read blocks."""
    from . import claude_app_lane, claude_approved

    row = conn.execute(
        "SELECT filename, sha256 FROM documents WHERE id = ?", (doc,)
    ).fetchone()
    if row is None:
        return True
    with (
        claude_app_lane.app_request()
    ):  # this material goes only to the connected Claude app: its own block rules
        if claude_approved.blocked_by_name(row[0]):
            return True
    try:
        return str(row[1] or "") in claude_approved.blocked_hashes()
    except claude_approved.BlockListUnreadable:  # an unreadable block list blocks
        return True


def _as_seen(conn, doc: str, numbers: list[int], texts: list[str]) -> list[str]:
    """Each page's text, for a scanned page (it may hold a stamp of its own text) the app's own reading of it: a form on paper holds COMPANY's words too."""
    read = {int(r[0]): (str(r[1] or ""), r[2]) for r in conn.execute(
        "SELECT o.page_no, o.text, p.needs_ocr FROM page_ocr o LEFT JOIN pages p ON p.document_id = o.document_id AND p.page_no = o.page_no WHERE o.document_id = ?", (doc,))}  # fmt: skip
    return [said if (said := read.get(n, ("", 0))[0]).strip() and (read[n][1] or not t.strip()) else t for n, t in zip(numbers, texts, strict=True)]


def _attachment(conn, doc: str, n: int, media_type: str, name: str | None = None, own: str | None = None, came: str = "") -> str:
    """One attachment as text, headed by its file name and the e-mail it `came` with. With its file `name` (and `own`, the query's number) COMPANY's own words in its boxes are left out (`technical_query_company_words`):
    the one who writes is never given them."""
    # WP008: a bundle already split into its documents is read through its parts
    pages = conn.execute(
        "SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY page_no",
        (doc,),
    ).fetchall() or merged_view.pages_through_parts(
        conn, doc, lambda part: not _blocked(conn, part)
    )
    texts = [str(p[1] or "") for p in pages]
    from . import technical_query_company_words as company

    seen = _as_seen(conn, doc, [int(p[0]) for p in pages], texts) if name else texts
    rest = company.separate(name, seen, own) if name else seen
    unsure = rest is None
    if unsure:
        rest = company.before_the_boxes(seen)
    begun = rest != seen
    said = [t if was == now else now for t, was, now in zip(texts, seen, rest, strict=True)]
    body = "\n".join(f"[page {p[0]}] {text.strip()}" for p, text in zip(pages, said, strict=True) if text.strip())
    found = part_search.readings_of(conn, doc, {doc}, full=True)
    if name and str(name).lower().endswith(".docx"):  # a picture in COMPANY's box is COMPANY's too; a text box may hold the whole box
        closed = company.closed_parts(doc, seen) if begun or any(company.names_box(line) for page in seen for line in page.splitlines()) else set()
        found = [h for h in found if closed is not None and (h.get("kind"), h.get("part_no")) not in closed]
    elif begun:  # a whole page was read from its picture: only a page without COMPANY's words
        open_pages = {p[0] for p, was, now in zip(pages, seen, rest, strict=True) if was == now}
        found = [h for h in found if h.get("page_no") in open_pages]
    if name:
        found = [{**h, "text": text} for h in found if (text := company.reading(str(h["text"]), own)).strip()]
    readings = "" if unsure else part_search.as_context(found)
    kind = _KIND.get(str(media_type or ""), "file")
    status = conn.execute(
        "SELECT status FROM documents WHERE id = ?", (doc,)
    ).fetchone()
    # A person stopped its reading (states.STOPPED): what was read is given, and said to be part of it only.
    stopped = (
        "; this attachment was stopped before it was fully read"
        if status is not None and status[0] == "stopped"
        else ""
    )
    from . import technical_query_unread

    label = "".join(f", {x}" for x in (f'"{name}"' if name else "", came) if x)
    missing = technical_query_unread.of_paper(conn, doc)
    return (
        f"Attachment {n} ({kind}{label}, document {doc}{stopped}):\n{body or '(no text was read from this attachment)'}"
        + (f"\n[NOT READ in this attachment: {missing}. If the answer hangs on it, say so.]" if missing else "")
        + ("\n[Some ticked boxes of this form are not shown as ticked here; a box that is shown as ticked is. If the answer hangs on another box, say so.]" if name and company.ticks_held_back(name, texts) else "")
        + (
            f"\nRead from its pictures, equations and notes:\n{readings}"
            if readings
            else ""
        )
    )


def _own(conn, query_id: str) -> str | None:
    row = conn.execute("SELECT ref_key FROM technical_queries WHERE id = ?", (query_id,)).fetchone()
    return row[0] if row else None


def _form_first(conn, query_id: str, rows: list) -> list:
    """The rows, the query's own form before its enclosures, each in the order it came: a long enclosure stored first took all the room, and the form with the
    contractor's question was not given at all (23 Dec 2026)."""
    from .technical_query_files import own_forms

    first = [conn.execute("SELECT text FROM pages WHERE document_id = ? ORDER BY page_no LIMIT 1", (r[0],)).fetchone() for r in rows]
    forms = own_forms(_own(conn, query_id), [(str(r[2] or ""), [str(p[0] or "")] if p else []) for r, p in zip(rows, first, strict=True)])
    return [rows[n] for n in forms] + [r for n, r in enumerate(rows) if n not in forms]


def form_begun(document_id: str) -> bool:
    """COMPANY has written in a box of this attachment: its page pictures are not shown to the one who writes."""
    from .technical_query_company_words import written

    with connect() as conn:
        queries = conn.execute(
            "SELECT DISTINCT m.query_id, a.filename FROM query_attachments a JOIN query_messages m ON m.id = a.message_id WHERE a.document_id = ? AND m.is_inbound = 1", (document_id,)).fetchall()  # fmt: skip
        pages = conn.execute("SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY page_no", (document_id,)).fetchall()
        seen = _as_seen(conn, document_id, [int(p[0]) for p in pages], [str(p[1] or "") for p in pages])
        return any(written(str(name or ""), seen, _own(conn, query_id)) for query_id, name in queries)


def material(conn, query_id: str, allowed_document_ids, *, answered: bool = False, room: tuple[int, int] = (MAX_CHARS, MAX_EMAIL_CHARS)) -> tuple[str, frozenset[str]]:
    """(the material as one labelled text block, the attachment documents it actually carries). ("", {}) when the query has none.
    An attachment the caller may not send, a blocked one and one not read yet are left out and counted, never named; one cut out
    entirely by the size limit is not declared as carried. `answered`: COMPANY's reply to the query is on record, so
    any attachment may be or hold that reply (a letter, a badly read scan, a mixed file): all are left out and counted; the question stays.
    `room`: the most characters in all, and of them for the e-mails."""
    most, for_mail = room
    may = own_attachment_ids(conn, query_id, allowed_document_ids)
    out = _held_out(
        conn, query_id
    )[
        0
    ]  # a benchmark's explicitly marked items: counted apart, never as "you may not read them"
    given_mail, held_mail = _messages(
        conn, query_id, held_out_message_ids(conn, query_id)
    )
    emails = "\n\n".join(_newest_whole([text for _id, text in given_mail], for_mail))
    number = {message: n for n, (message, _text) in enumerate(given_mail, start=1)}
    rows = conn.execute(
        "SELECT a.document_id, a.media_type, a.filename, a.message_id, m.received_at FROM query_attachments a JOIN query_messages m ON m.id = a.message_id "
        "WHERE m.query_id = ? AND m.is_inbound = 1 AND a.split_at IS NULL AND a.scan_status <> 'zip_opened' ORDER BY a.created_at, a.id",
        (query_id,),
    ).fetchall()
    rows = _form_first(conn, query_id, rows)
    own = _own(conn, query_id)
    left = most - len(emails)
    given: list[str] = []
    carried: set[str] = set()
    seen: set[str] = set()
    mails_given: set[str] = set()
    not_read = not_allowed = held = blocked = cut_out = maybe_reply = 0
    for row in rows:
        if row[0] is None:
            not_read += (
                1  # not filed as a document yet (still being read, or it could not be)
            )
            continue
        doc = str(row[0])
        if doc in seen:
            continue
        seen.add(doc)
        if doc in out:
            held += 1
            continue
        if doc not in may:
            not_allowed += 1
            continue
        if _blocked(conn, doc):
            blocked += 1
            continue
        if answered:
            maybe_reply += 1
            continue
        if left <= 200:
            cut_out += 1
            continue
        text = _cut(
            _attachment(conn, doc, len(carried) + 1, row[1], str(row[2] or ""), own, f"with e-mail {number.get(str(row[3]), '?')} of {_day(row[4])}"), left, "this attachment"
        )
        mails_given.add(str(row[3]))
        left -= len(text) + 2
        given.append(text)
        carried.add(doc)
    notes = [
        f"({k} attachment(s) of this query {why}.)"
        for k, why in (
            (not_allowed, "are not given: you may not read them"),
            (
                held,
                "are not given: the benchmark holds them out (the tested query's own answer or a held-out number)",
            ),
            (blocked, "are not given: they are blocked"),
            (not_read, "have not been read yet and are not given"),
            (cut_out, "are not given: the size limit was reached"),
            (maybe_reply, "are not given: COMPANY has answered this query before, and they may hold that answer"),
        )
        if k
    ]
    from . import technical_query_unread

    if len(mails_given) > 1:
        notes.insert(0, "(These attachments came with different e-mails: where two of them differ, the one of the later e-mail is the newer.)")
    if len(given_mail) > 1:
        notes.insert(0, NEWEST_COUNTS)
    if not held_mail and (n := len(technical_query_unread.sketches(conn, query_id))):
        notes.append(f"({n} picture(s) in the text of the e-mails were not read; they may be sketches.)")
    if held_mail:  # counted apart, never as "you may not read them"
        notes.insert(
            0,
            f"({held_mail} later e-mail(s) of this query are not given: the benchmark holds out every e-mail received after "
            "the query's first one.)",
        )
    parts = [p for p in [emails, *given, *notes] if p]
    if not parts:
        return "", frozenset()
    return f"{HEAD}\n\n" + "\n\n".join(parts), frozenset(carried)
