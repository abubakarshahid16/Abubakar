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

from . import part_search

#: The most characters of material one draft carries (a long attachment is cut with a visible mark, never silently).
MAX_CHARS = 16_000
HEAD = (
    "THE QUERY'S OWN MATERIAL (the contractor's e-mail and its attachments). It is given ONLY so you understand what is asked. "
    "It is NOT a source: never cite it, never quote it, never present what the contractor states as verified or as the "
    "COMPANY's position. Write the reply only from the numbered sources [S#]."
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
    from .technical_queries import unfiled_attachment_ids

    ids = frozenset(
        str(r[0])
        for r in conn.execute(
            "SELECT DISTINCT a.document_id FROM query_attachments a JOIN query_messages m ON m.id = a.message_id "
            "WHERE m.query_id = ? AND a.document_id IS NOT NULL",
            (query_id,),
        )
    )
    if allowed_document_ids is None:
        return ids
    return ids & (
        frozenset(str(d) for d in allowed_document_ids) | unfiled_attachment_ids(conn)
    )


def _messages(conn, query_id: str) -> list[str]:
    rows = conn.execute(
        "SELECT subject, body FROM query_messages WHERE query_id = ? AND is_inbound = 1 ORDER BY received_at, id",
        (query_id,),
    ).fetchall()
    return [
        f"E-mail {i}: {str(r[0] or '').strip()}\n{str(r[1] or '').strip()}"
        for i, r in enumerate(rows, start=1)
    ]


def _attachments(conn, query_id: str, may: frozenset[str]) -> list[str]:
    out = []
    rows = conn.execute(
        "SELECT a.document_id, a.media_type FROM query_attachments a JOIN query_messages m ON m.id = a.message_id "
        "WHERE m.query_id = ? AND a.document_id IS NOT NULL ORDER BY a.created_at, a.id",
        (query_id,),
    ).fetchall()
    seen: set[str] = set()
    for row in rows:
        doc = str(row[0])
        if doc in seen or doc not in may:
            continue
        seen.add(doc)
        n = len(seen)
        pages = conn.execute(
            "SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY page_no",
            (doc,),
        ).fetchall()
        body = "\n".join(
            f"[page {p[0]}] {str(p[1] or '').strip()}"
            for p in pages
            if str(p[1] or "").strip()
        )
        readings = part_search.as_context(part_search.readings_of(conn, doc, {doc}))
        kind = _KIND.get(str(row[1] or ""), "file")
        out.append(
            f"Attachment {n} ({kind}, document {doc}):\n{body or '(no text was read from this attachment)'}"
            + (
                f"\nRead from its pictures, equations and notes:\n{readings}"
                if readings
                else ""
            )
        )
    return out


def material(conn, query_id: str, allowed_document_ids) -> tuple[str, frozenset[str]]:
    """(the material as one labelled text block, the attachment documents it carries). ("", {}) when the query has none. An
    attachment the caller may not send (`own_attachment_ids`) is left out and counted, never named."""
    may = own_attachment_ids(conn, query_id, allowed_document_ids)
    parts = _messages(conn, query_id) + _attachments(conn, query_id, may)
    left = len(own_attachment_ids(conn, query_id)) - len(may)
    if left:
        parts.append(
            f"({left} attachment(s) of this query are not given: you may not read them.)"
        )
    if not parts:
        return "", frozenset()
    text = "\n\n".join(parts)
    if len(text) > MAX_CHARS:
        text = (
            text[:MAX_CHARS]
            + f"\n[cut here: {len(text) - MAX_CHARS} more characters of the query's material were not given]"
        )
    return f"{HEAD}\n\n{text}", may
