"""THE DOCUMENT REGISTER'S LIST AND ITS TYPE BUTTONS, FROM ONE SET OF ROWS (owner, 2 Dec 2026, items 8 to 10).

WHY THE OLD BUTTONS DID NOT MATCH THEIR LISTS. The Documents page counted its type buttons over EVERY document the person may open
(`classification.coverage`), but the list under them held only the rows the page had loaded (the first 100, newest first) and was
narrowed again by the page's filters on the server; the buttons ignored both. So "Awaiting a type 197" opened the 29 of the first 100,
and "Document 1" opened none when that one document was not among them. The team filter offered the teams that hold a document but
filtered on the classified discipline, a different value. And the types were the register import's own words ("LicensorFinalBEP").

HERE, ONE SET: every document the person may open (their read grants, rule 5) is read once into rows; the column filters and the team
filter narrow those rows; the BUTTON COUNTS are counted over exactly those rows and the LIST is the same rows with the button applied,
then sorted and paged. So a button's number is always the number of rows its list holds. A team filter that hides some documents is
said on the button: "12, 3 more hidden by your team filter". Sorting, filtering and paging are done here, on the server.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections import Counter
from functools import lru_cache

from . import (
    access,
    contract_papers,
    document_copies,
    document_issuer_list,
    document_names,
    letters,
    merged_state,
    states,
)
from . import document_register as R
from . import document_register_search as search
from . import document_register_shown as shown_only
from .db import connect, dicts_at_once, rows_at_once

log = logging.getLogger(__name__)

SORTS = ("number", "title", "revision", "type", "discipline", "originator", "status", "date", "state", "name", "uploaded_at", "best")
BEST = "best"  # best match first: only with words in the find box; without them, by number
FILTERS = ("number", "title", "revision", "type", "discipline", "originator", "status", "date", "state", "name")
# the words a kind is found by: letters are also found by the word the page used before 25 Dec 2026
SEARCH_WORDS = {**dict(R.BUTTONS), "correspondence": f"{dict(R.BUTTONS)['correspondence']}, correspondence"}
MAX_LIMIT = 200
NOT_YET = "not recorded"  # of the value, not the paper: the reader has not come to it, or it stores nothing for a contract or a standard


def _evidence(raw) -> dict:
    try:
        v = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return v if isinstance(v, dict) else {}


def _teams(conn, ids: set[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for r in dicts_at_once(conn,
        "SELECT DISTINCT dra.document_id, r.name FROM document_role_access dra JOIN roles r ON r.id = dra.role_id"
        " WHERE dra.permission = 'read' AND r.kind = 'discipline' ORDER BY r.name"
    ):
        if r["document_id"] in ids:
            out.setdefault(r["document_id"], []).append(r["name"])
    return out


def _duplicates(conn, ids: set[str]) -> dict[str, list[str]]:
    """The duplicate links of the duplicate-links work (`document_links`, another builder's), when that table is there: a copy
    names the kept document only when the person may open it. No table: nothing (this builds no second one)."""
    try:
        has = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'document_links'").fetchone()
        if not has:
            return {}
        rows = conn.execute(
            "SELECT document_id, other_id FROM document_links"
            " WHERE relation IN ('same_content', 'near_same_content') AND state IN ('linked', 'confirmed')"
        ).fetchall()
    except sqlite3.Error:
        return {}
    out: dict[str, list[str]] = {}
    for r in rows:
        if r["document_id"] in ids and r["other_id"] in ids:
            out.setdefault(r["document_id"], []).append(r["other_id"])
    return out


def _flag(evidence: dict, column: str, value) -> dict | None:
    if value not in (None, ""):
        return None
    e = evidence.get(column)
    if isinstance(e, dict) and e.get("read") is False:
        return {"state": "not_read", "words": R.NOT_READ, "why": e.get("why") or R.NOT_READ, "seen": e.get("seen")}
    return {"state": "not_yet", "words": NOT_YET, "why": "no value has been recorded for this document"}


#: Live walk finding W32 (6 Dec 2026): what a correspondence paper (a TQ, a CFC, an IQ, a letter) does not carry - an issue status
#: (IFR, IFA ...) and a discipline belong to a deliverable's title block. Empty, these say "not on this kind of paper", never
#: "could not be read"; the query record may still give them (below). A date and a sender ARE on such a paper: "could not be read"
#: stays when the reader tried and failed and no query record gives them.
NOT_ON_CORRESPONDENCE = frozenset({"status", "discipline"})
NOT_APPLICABLE = "not on this kind of paper"
NOT_APPLICABLE_FLAG = {
    "state": "not_applicable",
    "words": NOT_APPLICABLE,
    "why": "a letter, a technical query or a CFC has no issue status or discipline: those belong to a deliverable",
}
QUERY_RECORD = "technical query record"
#: A standard with an issue date and no revision: the date IS its edition (owner), so nothing is missing.
BY_DATE_FLAG = {"state": "by_date", "words": "known by its issue date", "why": "no revision was read on this standard; the issue date it prints is its edition"}
NOT_FOUND_FLAG = {"state": "not_found", "words": "not found on the paper",
                  "why": "the app searched the file name, the first pages and the contract's document list and did not find it"}
#: Loose sheets of the contract, cut from one merged file: they are known by their pages in it.
PIECE_FLAG = {"state": "piece", "words": "part of a merged file",
              "why": "this paper is pages {} to {} of one merged contract file, and no revision was read on it"}
PAPER_WAITS_FLAG = {"state": "waiting", "words": "not read yet", "why": "the paper itself is still waiting to be read"}


def sender_name(sender: str | None) -> str | None:
    """The NAME of an e-mail sender for the Originator column (a company or a person), never its address and never the placeholder
    of a query made from a library paper (`correspondence_queue.LIBRARY_SENDER`): "Jo Example <jo@example.invalid>" -> "Jo Example";
    a plain name stays; a bare address or the placeholder -> None (the page then says its plain reason, as for a paper with no query)."""
    from email.utils import parseaddr

    from .correspondence_queue import LIBRARY_SENDER

    raw = (sender or "").strip()
    if not raw or raw.casefold() == LIBRARY_SENDER.casefold():
        return None
    if "@" not in raw:
        return raw  # written as a plain name, with no address at all
    name = parseaddr(raw)[0].strip().strip("\"'").strip()
    return name if name and "@" not in name else None


def _query_record_fields(
    conn, ids: set[str], scope: access.AccessScope
) -> dict[str, dict[str, tuple[str, str]]]:
    """{document id: {field: (value, where)}} for the correspondence papers linked to a technical query THIS PERSON MAY SEE (an
    administrator: every query; anyone else: their own or assigned to them - `technical_queries._visible_where`; rule 5, intersection
    only): the date received, the query's status marked "Query: ..." (never mixed with an issue status such as IFR when sorted or
    filtered), the contractor's name (else the sender of its first e-mail; the sender is in `where`), its department. Linked by the
    recogniser's `correspondence_items.query_id`, else as one of the query's attachments. Technical queries switched off
    (`technical_queries.enabled`, the switch its routes use) or no technical-query tables: nothing. Reads only. The caller never lets
    it refill a field an engineer set or cleared by hand."""
    from . import technical_queries

    if (
        not ids or not technical_queries.enabled()
    ):  # the feature off: nothing, exactly as before W32 (its routes' own switch)
        return {}
    try:
        links: dict[str, str] = {}
        for r in conn.execute(
            "SELECT m.query_id, a.document_id FROM query_attachments a JOIN query_messages m ON m.id = a.message_id"
            " WHERE a.document_id IS NOT NULL"
        ):
            if r[1] in ids:
                links.setdefault(r[1], r[0])
        try:
            for r in conn.execute(
                "SELECT document_id, query_id FROM correspondence_items WHERE query_id IS NOT NULL"
            ):
                if r[0] in ids:
                    links[r[0]] = r[1]  # the recogniser's own link wins
        except sqlite3.OperationalError as exc:  # no recogniser table yet: the attachment links stand alone
            log.info("register: correspondence links not read (%s)", type(exc).__name__)
        if not links:
            return {}
        if scope.is_admin:
            visible_sql, args = "", []
        elif scope.user_id:
            visible_sql, args = (
                " WHERE (owner_user_id = ? OR assignee_user_id = ?)",
                [scope.user_id, scope.user_id],
            )
        else:
            return {}
        queries = {
            r["id"]: dict(r)
            for r in conn.execute(
                f"SELECT id, status, received_at, department, contractor_name FROM technical_queries{visible_sql}",
                args,
            )
        }
        senders: dict[str, str] = {}
        seen_first: set[str] = set()
        for r in conn.execute(
            "SELECT query_id, from_address FROM query_messages WHERE is_inbound = 1 ORDER BY received_at, id"
        ):
            if r[0] in queries and r[0] not in seen_first:
                seen_first.add(r[0])  # the FIRST e-mail's sender only: when that is a placeholder there is none
                if name := sender_name(r[1]):
                    senders[r[0]] = name
    except sqlite3.OperationalError:
        return {}  # the technical-query feature never switched on: no tables
    out: dict[str, dict[str, tuple[str, str]]] = {}
    for doc_id, qid in links.items():
        q = queries.get(qid)
        if q is None:
            continue  # a query this person may not see gives nothing
        got: dict[str, tuple[str, str]] = {}
        if q.get("received_at"):
            got["date"] = (
                str(q["received_at"])[:10],
                f"{QUERY_RECORD} (date received)",
            )
        if q.get("status"):
            # "Query: ..." - the query's own progress, never mixed with an issue status (IFR, IFA) in a sort or a filter
            got["status"] = (
                f"Query: {str(q['status']).replace('_', ' ').capitalize()}",
                f"{QUERY_RECORD} (its status)",
            )
        sender = senders.get(qid)
        contractor = (q.get("contractor_name") or "").strip()
        if contractor:
            got["originator"] = (
                contractor,
                f"{QUERY_RECORD} (contractor"
                + (f"; sender: {sender})" if sender else ")"),
            )
        elif sender:
            got["originator"] = (sender, f"{QUERY_RECORD} (sender of its first e-mail)")
        if (q.get("department") or "").strip():
            got["discipline"] = (
                q["department"].strip(),
                f"{QUERY_RECORD} (department)",
            )
        out[doc_id] = got
    return out



def all_rows(scope: access.AccessScope, *, with_kept_apart: bool = False) -> list[dict]:
    """One row per document the person may open, every register field with where it was read or why not. Over `library_ids`, the
    one boundary of every count by kind (a merged file kept as the original only with `with_kept_apart`: one record opened by id)."""
    allowed = set(scope.allowed_document_ids) if with_kept_apart else library_ids(scope.allowed_document_ids)
    if not allowed:
        return []
    conn = connect()
    docs = {
        r["id"]: r
        for r in dicts_at_once(conn, f"SELECT id, filename, display_name, uploaded_at, status, {document_names.shown_sql('')} AS shown FROM documents")
        if r["id"] in allowed
    }
    cls = {r["document_id"]: r for r in dicts_at_once(conn, "SELECT * FROM document_classification") if r["document_id"] in docs}
    pointed: dict[str, str] = {}
    for c in cls.values():
        if c.get("superseded_by"):
            pointed.setdefault(c["superseded_by"], c["document_id"])
    teams = _teams(conn, set(docs))
    dups = _duplicates(conn, set(docs))
    kind = _kinds(conn, set(docs), scope.allowed_document_ids)  # THE one answer to "what kind is this document" (below)
    from_query = _query_record_fields(conn, {d for d in docs if kind[d] == "correspondence"}, scope)
    for d, said in letters.for_register(conn, set(docs)).items():  # what the letter itself says comes before the day its e-mail came
        from_query[d] = from_query.get(d, {}) | said
    # a contract's or a standard's own fields are never written by the reader: what its name and title block say is SHOWN instead
    open_ids = set(scope.allowed_document_ids)  # a contract list the person may open may name a paper (rule 5)
    blank = shown_only.for_documents(conn, {
        i: d["filename"] for i, d in docs.items()
        if cls.get(i, {}).get("document_role") in _TYPE_ECHOES_ROLE and kind[i] != "correspondence"
        and any(cls[i].get(R.FIELDS[f]) in (None, "") for f in shown_only.FIELDS)
    }, open_ids)
    pieces = _contract_pieces(conn, set(docs))
    label_of = lru_cache(maxsize=None)(R.label_of)  # as in `_kinds`
    out = []
    for doc_id, d in docs.items():
        c = cls.get(doc_id, {})
        ev = _evidence(c.get("register_evidence"))
        later = c.get("superseded_by") or None
        if later:
            nxt = cls.get(later) if later in docs else None
            state, state_words = "superseded", (f"Superseded by Rev {nxt['revision']}" if nxt and nxt.get("revision") else "Superseded")
        elif doc_id in pointed:
            state, state_words = "current", "Current"
        else:
            state, state_words = None, None
        row = {
            "document_id": doc_id,
            "name": d["shown"],
            "uploaded_at": d["uploaded_at"],
            "read": None if d["status"] == states.STORED_NOT_INDEXED else d["status"] in _READ_STATES,
            "role": c.get("document_role"),
            "state": state,
            "state_words": state_words,
            "superseded_by": later if later in docs else None,
            "duplicate_of": dups.get(doc_id, []),
            "teams": teams.get(doc_id, []),
            "flags": {},
            "where": {},
            "piece": pieces.get(doc_id),
        }
        correspondence = kind[doc_id] == "correspondence"
        known = from_query.get(doc_id, {})
        for name, column in R.FIELDS.items():
            value = c.get(column)
            row[name] = value if value not in ("",) else None
            e = ev.get(column)
            # an engineer's hand - a value set, or a field CLEARED on purpose - is a choice: nothing refills it (the store's rule)
            by_hand = isinstance(e, dict) and e.get("where") == R.WHERE_BY_HAND
            # W32: what the query record knows, never over a value
            if row[name] is None and name in known and not by_hand:
                row[name], row["where"][name] = known[name]
                continue
            if row[name] is None and not by_hand and name in blank.get(doc_id, {}):
                row[name], row["where"][name] = blank[doc_id][name]
                continue
            if (
                correspondence
                and name in NOT_ON_CORRESPONDENCE
                and row[name] is None
                and not by_hand
            ):
                flag = NOT_APPLICABLE_FLAG
            else:
                flag = _flag(ev, column, row[name])
            if flag:
                row["flags"][name] = flag
            if row[name] is not None and isinstance(e, dict) and e.get("where"):
                row["where"][name] = e["where"]
        row["button"] = R.SHOWN_AS.get(kind[doc_id], kind[doc_id])
        for name in shown_only.FIELDS:
            # the paper was read and its first pages were searched: say so, never "not read yet"
            if name in row["flags"] and row["flags"][name]["state"] == "not_yet" and doc_id in blank:
                row["flags"][name] = NOT_FOUND_FLAG if row["read"] else PAPER_WAITS_FLAG
        if row["piece"] and row["flags"].get("revision", {}).get("state") == "not_found":
            row["flags"]["revision"] = {**PIECE_FLAG, "why": PIECE_FLAG["why"].format(*row["piece"])}
        own_date = row["date"] and not document_issuer_list.from_list(row["where"].get("date"))
        if (c.get("document_role") == "COMPANY_STANDARD" and own_date and not document_issuer_list.is_drawing(d["filename"])
                and row["flags"].get("revision", {}).get("state") == "not_found"):  # a drawing has a revision, read or not
            row["flags"]["revision"] = BY_DATE_FLAG
        # the Type column says what the button says: with no recorded type, the kind the one decision gave (never "Unknown" beside a tab)
        # a type that only repeats the role ("Contract" on every paper of the contract package) says nothing the button does not
        echo = row["type"] is not None and row["type"] == _TYPE_ECHOES_ROLE.get(row["role"] or "") and row["button"] != row["type"]
        named = label_of(row["type"])
        # a stored id that no list names any more is a code, not a word for a reader ("g73", walk of 24 Dec 2026)
        row["type_words"] = (None if echo or named == row["type"] else named) or (dict(R.BUTTONS).get(row["button"]) if row["button"] != "other" else None) or "Unknown"
        if row["type"] in (None, "standard") and "issuer_type" in blank.get(doc_id, {}):  # the publisher's own word: "Library drawing"
            row["type_words"], row["where"]["type"] = blank[doc_id]["issuer_type"]
        row["role_suggestion"] = shown_only.role_suggestion(d["filename"], kind[doc_id]) if in_need(row, "role") else None
        out.append(row)
    library = allowed if not with_kept_apart else library_ids(scope.allowed_document_ids)
    # loose sheets are the contract's, but no named part of it: a comment sheet that names a schedule is not that schedule
    loose = {i for i in pieces if blank.get(i, {}).get("contract_kind", ("",))[0] == "design"}
    _contract_parts(conn, out, open_ids, {i: d["filename"] for i, d in docs.items()},
                    frozenset(i for i in docs if isinstance(e := _evidence(cls.get(i, {}).get("register_evidence")).get(R.FIELDS["title"]), dict) and e.get("where") == R.WHERE_BY_HAND), library - loose)
    _same_number(out, library, conn)
    readable = frozenset(scope.allowed_document_ids)
    now = document_copies.aside(conn)
    kept_papers = set(now.values())
    for row in out:
        row["copies"] = document_copies.copies_of(conn, row["document_id"], readable, now) if row["document_id"] in kept_papers else []
    for row in out:
        row["needs"] = [need for need in NEEDS if in_need(row, need)]  # what the page marks on the row: the lists' own answer
    return out


def _contract_parts(conn, rows: list[dict], open_ids: set[str], files: dict[str, str], by_hand: frozenset[str], library) -> None:
    """The contract's papers by the part they are (`contract_papers`): their order, their names in the contract's own index, and which file
    is an older revision of a part held newer. `library`: a paper set aside as a copy is said by its own line (`copies`), not here too; nor loose sheets."""
    for row in rows:
        row["part"], row["older_than"], row["also_held"] = None, None, []
    mine = [r for r in rows if r["button"] == "contract" and r["document_id"] in library]
    if not mine:
        return
    ids = [r["document_id"] for r in mine]
    pages: dict[str, list[str]] = {}
    for i in range(0, len(ids), 500):
        part = ids[i : i + 500]
        for r in conn.execute(
            "SELECT p.document_id, p.text, o.text FROM pages p"  # a scanned page has its words in `page_ocr`
            " LEFT JOIN page_ocr o ON o.document_id = p.document_id AND o.page_no = p.page_no AND o.error IS NULL"
            f" WHERE p.document_id IN ({','.join('?' * len(part))}) AND p.page_no <= ? ORDER BY p.document_id, p.page_no",
            (*part, contract_papers.INDEX_PAGES)):
            pages.setdefault(r[0], []).append((r[1] or "").strip() or r[2] or "")
    # the contract's own index, one the person may open (the fullest, when two are held)
    index, names = max(((i, contract_papers.index_names(pages.get(i, []))) for i in sorted(ids) if i in open_ids), key=lambda x: len(x[1]), default=(None, {}))
    first = {i: (pages.get(i) or [""])[0] for i in ids}
    contract_papers.mark(
        mine, {r["document_id"]: contract_papers.part_of([r["name"], files[r["document_id"]]], r["title"], first[r["document_id"]], pages.get(r["document_id"])) for r in mine}, names,
        {i: shown_only.name_revision(files[i]) for i in ids}, {i: n for i in ids if (n := contract_papers.number_of(first[i], files[i]))},
        contract_papers.number_of(first.get(index)), by_hand)


def _same_number(rows: list[dict], library, conn) -> None:
    """Each row's `same_number`: the OTHER papers among these rows (only what the person may open) that carry the same document number
    (case, dashes and spaces aside), by revision then name. It never says which one governs: that is a person's decision. A "number"
    with no digit ("N/A") is none, and a file kept apart as the original of its parts is not a second paper. `same_number_open`: at
    least one paper of the number has no revision link, or two are current, AND the papers are not plainly copies of one paper or editions told
    apart by a printed date or revision (`document_same_number.relation`), so somebody still has to look. `same_number_why`: which."""
    from . import document_same_number as N

    held = rows_at_once(conn, "SELECT id, indexed_at, filename FROM documents")
    stamps, files = {i: at for i, at, _name in held}, {i: name for i, _at, name in held}
    groups: dict[str, list[dict]] = {}
    for row in rows:
        row["same_number"], row["same_number_open"], row["same_number_why"] = [], False, None
        key = R.number_key(row["number"])
        if key and re.search(r"\d", key) and row["document_id"] in library:
            groups.setdefault(key, []).append(row)
    for group in groups.values():
        if len(group) > 1:
            group.sort(key=lambda r: (str(r["revision"] or ""), r["name"].casefold(), r["document_id"]))
            still_open = any(r["state"] is None for r in group) or sum(r["state"] == "current" for r in group) > 1
            papers = []
            for r in group:
                papers.append({**N.words(conn, r["document_id"], stamps.get(r["document_id"])), "name": r["name"],
                               "ext": (files.get(r["document_id"]) or "").rsplit(".", 1)[-1].lower(),
                               "revision": r["revision"],
                               # the list's date says nothing of which edition the held file is
                               "date": None if document_issuer_list.from_list(r["where"].get("date")) else r["date"]})
            how, why = N.relation(papers)
            linked = N.LINKED if any(r["state"] == "current" for r in group) else N.REPLACED
            for row in group:
                row["same_number_open"] = still_open and how in N.OPEN
                row["same_number_why"] = why if still_open or how not in N.OPEN else linked
                row["same_number"] = [
                    {k: o[k] for k in ("document_id", "name", "revision", "date", "uploaded_at")} for o in group if o is not row]


def _shown(row: dict, column: str) -> str:
    if column == "type":
        return row["type_words"]
    if column == "state":
        return row["state_words"] or ""
    return str(row.get(column) or "")


def _sort_key(column: str):
    from .aim_round2 import _rev_key

    def key(row):
        if column == "revision":
            k = _rev_key(row["revision"])
            return (0, k) if k is not None else (1, (str(row["revision"]).casefold(),))
        if column == "title" and row.get("contract_order"):
            return row["contract_order"]  # the contract's own order, the newest revision of a part first
        return _shown(row, column).casefold()

    return key


#: What a paper may still need, in the page's order: a recorded role, a look at papers sharing a number that no revision link orders yet, a revision, a number, a
#: title, or its reading. "Not read yet" is the PAPER (waiting, being read or failed), not the register's "not_yet" mark, which a fully
#: read contract keeps for every field nobody recorded.
#: "For review" is no gap: papers that carry the mark "issued for review" but were not sent as a submittal, so nobody mistakes the mark for
#: work that waits.
NEEDS = ("role", "same_number", "kind", "number", "title", "revision", "not_read_yet", "for_review")
#: The buttons of a paper whose kind the app has not worked out: a design paper of no known kind, and one nothing is known of.
KIND_UNCLEAR = ("design", "other")
_READ_STATES = states.ANSWERABLE_STATES | {states.NO_SEARCHABLE_CONTENT, states.SPLIT_INTO_PARTS}


def _applies(row: dict, need: str) -> bool:
    """Can this need stand on this paper at all? A letter, a technical query or a CFC has no revision, and is known
    by its kind, so it needs no role either - when its own file name or a person says it is one: a data sheet that only CITES a query on
    its first page is typed as one too, and must stay on the list. Only a numbered paper can share."""
    if need == "revision" and row.get("piece"):
        return False  # sheets cut from one merged file: the revision is that file's, not theirs
    if need in ("role", "revision"):
        own = str(row["where"].get("type") or "").startswith((R.WHERE_FILE_NAME, R.WHERE_BY_HAND))
        return not (row["button"] == "correspondence" and own)
    if need == "not_read_yet":
        return row["read"] is not None  # a file stored on purpose without reading waits for nothing
    return bool(row["number"]) if need == "same_number" else True


def in_need(row: dict, need: str) -> bool:
    """THE one answer to "does this paper need this", for the list's filter and for every count (the Dashboard's too)."""
    if not _applies(row, need):
        return False
    if need == "same_number":
        return row["same_number_open"]
    if need == "not_read_yet":
        return not row["read"]
    if need == "kind":
        return row["button"] in KIND_UNCLEAR
    if need == "revision":
        return not (row["revision"] or row["date"])  # many papers carry an issue date and no revision number: that is no gap
    if need == "for_review":
        return row["status"] == "IFR" and row["role"] != "CONTRACTOR_SUBMITTAL"
    return not row[need]


def needs_counts(rows: list[dict]) -> list[dict]:
    """Every need over exactly these rows, in the page's order: `count` papers in need (the length of the list it opens) `of` the papers
    it can apply to; `numbers` only for the papers sharing a number: how many different numbers they carry."""
    return [{
        "id": need,
        "count": sum(1 for r in rows if in_need(r, need)),
        "of": sum(1 for r in rows if _applies(r, need)),
        "numbers": len({R.number_key(r["number"]) for r in rows if in_need(r, need)}) if need == "same_number" else None,
        # role only: how many of them the app has a suggestion for
        "suggested": sum(1 for r in rows if in_need(r, need) and r.get("role_suggestion")) if need == "role" else None,
    } for need in NEEDS]


def listing(
    scope: access.AccessScope,
    *,
    filters: dict[str, str] | None = None,
    teams: list[str] | None = None,
    button: str | None = None,
    needs: str | None = None,
    q: str | None = None,
    sort: str = "number",
    direction: str = "asc",
    limit: int = 100,
    offset: int = 0,
) -> dict:
    """The register page: the buttons with their counts and the page of rows, from ONE set of rows (see the module docstring)."""
    rows = all_rows(scope)
    wanted = {k: str(v).strip().casefold() for k, v in (filters or {}).items() if k in FILTERS and str(v or "").strip()}
    if "type" in wanted:
        # an address kept from before 25 Dec 2026 says "Correspondence: letter"
        old = {"correspondence": str(dict(R.BUTTONS)["correspondence"]).casefold()}
        wanted["type"] = old.get(wanted["type"], wanted["type"].removeprefix("correspondence: "))
    # a type named in full is that type alone: "Letter" is not "Letters and messages", which a paper with no recorded type shows
    whole = wanted.get("type") in {str(t["label"]).casefold() for t in R.types()} | {_shown(row, "type").casefold() for row in rows}

    def passes(row: dict) -> bool:
        return all(_shown(row, k).casefold() == v if k == "type" and whole else v in _shown(row, k).casefold() for k, v in wanted.items())

    on_teams = [t for t in (teams or []) if t]
    found = [r for r in rows if passes(r)]
    matches, partial, read_as, missing = None, False, (), {}
    if str(q or "").strip():
        matches, partial, read_as, missing = search.rank(connect(), found, str(q), SEARCH_WORDS, known=rows)
        found = [r for r in found if r["document_id"] in matches]
    base = [r for r in found if not needs or in_need(r, needs)]
    with_team = [r for r in base if not on_teams or set(r["teams"]) & set(on_teams)]
    button = R.SHOWN_AS.get(button or "", button)
    buttons = []
    for bid, label in (("all", "All"), *R.BUTTONS):
        if bid in R.SHOWN_AS:
            continue
        count = sum(1 for r in with_team if bid == "all" or r["button"] == bid)
        every = sum(1 for r in base if bid == "all" or r["button"] == bid)
        hidden = every - count if on_teams else 0
        buttons.append({"id": bid, "label": label, "count": count, "hidden_by_team": hidden})
    listed = [r for r in with_team if not button or button == "all" or r["button"] == button]
    column = sort if sort in SORTS and sort != BEST else "number"
    key = _sort_key(column)
    filled = [r for r in listed if _shown(r, column) != ""]
    blank = [r for r in listed if _shown(r, column) == ""]
    filled.sort(key=lambda r: (key(r), r["document_id"]), reverse=direction == "desc")
    blank.sort(key=lambda r: r["name"].casefold())
    if button == "contract" and column == "title" and direction != "desc":  # the contract's own parts first, then what stands beside it
        filled.sort(key=lambda r: not r.get("contract_order"))
    ordered = filled + blank  # an empty value sorts last either way: it is not "smallest"
    if sort == BEST and matches is not None:
        by_title = _sort_key("title")
        fits = dict(matches)
        for r in listed:  # an older revision never stands before the newer one of the same paper
            newer = (r.get("older_than") or {}).get("document_id")
            if newer in matches:
                fits[r["document_id"]] = min(matches[r["document_id"]], matches[newer] - 0.01)
        ordered = sorted(listed, key=lambda r: (-fits[r["document_id"]], by_title(r) or r["name"].casefold(), r["document_id"]))
    limit = max(1, min(int(limit), MAX_LIMIT))
    offset = max(0, int(offset))
    return {
        "enabled": True,
        "buttons": buttons,
        "button": button or "all",
        "partial_match": partial and bool(listed),  # no paper has every word that was typed: these miss one of them
        "missing_words": [{"word": w, "papers": n} for w, n in Counter(missing[r["document_id"]] for r in listed if r["document_id"] in missing).most_common()] if partial else [],
        "read_as": [{"typed": a, "read": b} for a, b in read_as],  # a mistyped word and the printed word it was read as
        "total": len(listed),
        "offset": offset,
        "limit": limit,
        "rows": ordered[offset : offset + limit],
        "teams": sorted({t for r in rows for t in r["teams"]}),
        "teams_on": on_teams,
        "types": R.types(),
        # exactly what the counts cover (review A of #2094): the readable set leaves out documents held out of search and query
        # attachments not filed in the library, for an administrator too
        "boundary": " ".join(filter(None, (
            "Counts cover the library documents you can open."
            + _kept_words(*counted_apart(scope.allowed_document_ids)),
            left_out_words(scope),
        ))),
        # over the same rows as the buttons, before the button and the need themselves narrow them
        "needs": needs_counts([r for r in found if not on_teams or set(r["teams"]) & set(on_teams)]),
        "not_read": {name: sum(1 for r in base if r["flags"].get(name, {}).get("state") == "not_read") for name in R.FIELDS},
        "not_read_yet": sum(1 for r in base if any(f["state"] == "not_yet" for f in r["flags"].values())),
    }


# ------------------------------------------------------------------ THE ONE ANSWER TO "WHAT KIND IS THIS DOCUMENT" (owner C.6, 6 Dec 2026)
#
# "Establish one consistent source of truth for document classifications, register counts, dashboard counts and drawing/P&ID
# counts." Before this, seven fields answered the question in different places (the register type with the role, the client
# register's doc_type, the role alone, the kind reader's `document_kinds`, the file-name chip `doc_class`, a file-name rule and a
# page test), each over its own boundary, and the Documents page, the Dashboard and Chat gave different numbers for the same kind.
# Now: `kinds` is the one answer, `kind_counts` the one count, both over `library_ids`, the one boundary. The register buttons,
# the Dashboard's type figures, Chat's counts and the drawing / P&ID document counts all read them.


def library_ids(allowed_document_ids) -> set[str]:
    """THE ONE BOUNDARY of every count by kind: the documents the person may open (their read grants, rule 5; the scope already leaves
    out documents held out of search and query attachments not filed in the library: `access.scope_for_user`), less the merged
    files kept as the original (`merged_state.kept_apart_sql`): their parts are the documents, as on the Dashboard; and less the copy
    of a paper held twice (`document_copies`)."""
    return set(allowed_document_ids or ()) - _merged_files(allowed_document_ids) - _copies(allowed_document_ids)


def _merged_files(allowed_document_ids) -> set[str]:
    allowed = set(allowed_document_ids or ())
    if not allowed:
        return set()
    return allowed & {r[0] for r in connect().execute(f"SELECT id FROM documents WHERE id IN {merged_state.kept_apart_sql()}")}


def _copies(allowed_document_ids) -> set[str]:
    allowed = frozenset(allowed_document_ids or ())
    return set(allowed - document_copies.without_copies(connect(), allowed)) if allowed else set()


def counted_apart(allowed_document_ids) -> tuple[int, int]:
    """(merged files kept as the original, copies of a paper held twice) that `library_ids` leaves out, each file once."""
    merged = _merged_files(allowed_document_ids)
    return len(merged), len(_copies(allowed_document_ids) - merged)


#: The register reader's type for these roles is the role itself ("the document's role", `document_register.read_type`), not a
#: reading of the paper. Only an engineer's confirmed kind outranks it (`type_of`); a guess of the kind reader does not.
_TYPE_ECHOES_ROLE = {"CONTRACT_DOCUMENT": "contract", "COMPANY_STANDARD": "standard"}


def type_of(register_kind: str | None, recorded: dict | None, role: str | None = None) -> str | None:
    """The type a document's kind is decided from: a kind an engineer CONFIRMED (`document_kinds`), else the type the register reader
    recorded (a type that only repeats the role an administrator set is kept over the kind reader's UNCONFIRMED guess), else the kind
    the kind reader suggested.
    One rule, so a confirmed kind can never show one way here and another there."""
    recorded = recorded or {}
    if recorded.get("kind") and recorded.get("confirmed_by"):
        return recorded["kind"]
    if register_kind and recorded.get("kind") and _TYPE_ECHOES_ROLE.get(role or "") == register_kind:
        # the type only repeats the role an administrator set: an UNCONFIRMED reading of the paper never outranks that role, so the
        # Documents page's Type column, its buttons and the review page's groups all say the same thing (17 Dec 2026)
        return register_kind
    return register_kind or recorded.get("kind") or None


def _contract_pieces(conn, ids) -> dict[str, tuple[int, int]]:
    """{paper: (first page, last page)} of the CONTRACT papers among `ids` that were cut out of one merged file (`merged_split`). Such a
    piece may be a few loose sheets with no title page: it belongs to the contract, and it has no kind or revision of its own to ask for."""
    try:
        return {r["child_id"]: (r["first_page"], r["last_page"]) for r in dicts_at_once(conn,
            "SELECT p.child_id, p.first_page, p.last_page FROM merged_pdf_parts p"
            " JOIN document_classification c ON c.document_id = p.child_id AND c.document_role = 'CONTRACT_DOCUMENT'"
            " WHERE p.child_id IS NOT NULL ORDER BY p.done_at, p.parent_id, p.part_no") if r["child_id"] in ids}
    except sqlite3.OperationalError:
        return {}  # no merged file was ever split here: no table


def _kinds(conn, ids: set[str], allowed=None, *, sheets: bool = True) -> dict[str, str]:
    """`sheets=False`: loose sheets of a merged contract stay of unknown kind, for the two places that decide who may open a paper.
    `allowed`: every id the person may open (a contract's document list among them may name a paper); default: only `ids`."""
    if not ids:
        return {}
    cls = {r["document_id"]: r for r in dicts_at_once(conn, "SELECT document_id, register_kind, document_role, register_evidence, title FROM document_classification")
           if r["document_id"] in ids}
    rec = {r["document_id"]: r for r in dicts_at_once(conn, "SELECT document_id, kind, confirmed_by FROM document_kinds")
           if r["document_id"] in ids}
    names = dict(rows_at_once(conn, "SELECT id, filename FROM documents"))
    # the role says where a paper came from (the contract package, the standards folder), not what it is: its own name and title do
    own = shown_only.for_documents(conn, {i: names[i] for i in ids if i in names and i in cls and cls[i]["document_role"] in _TYPE_ECHOES_ROLE},
                                   allowed)
    pieces = _contract_pieces(conn, ids) if sheets else {}
    button_of = lru_cache(maxsize=None)(R.button_of)  # its words are read from the disk: once for each type, not for each paper
    out = {}
    for doc_id in ids:
        c = cls.get(doc_id)
        role = c["document_role"] if c else None
        kind = type_of(c["register_kind"] if c else None, rec.get(doc_id), role)
        out[doc_id] = button_of(kind, role)
        by_hand = _evidence(c["register_evidence"] if c else None).get(R.FIELDS["type"])
        if kind and ((rec.get(doc_id) or {}).get("confirmed_by") or (isinstance(by_hand, dict) and by_hand.get("where") == R.WHERE_BY_HAND)):
            out[doc_id] = button_of(kind, None if role in _TYPE_ECHOES_ROLE else role)  # a person's word outranks every reading
            continue
        got = own.get(doc_id, {})
        if role == "CONTRACT_DOCUMENT" and "contract_kind" in got:
            read = got["contract_kind"][0]
            if read == "contract" and out[doc_id] != "contract":
                pass  # the reader recorded a drawing, a P&ID or a letter: a word in its name does not make it the contract
            elif read != "design":
                out[doc_id] = read
            elif out[doc_id] == "contract":  # not the contract itself: the kind the reader recorded, else a design paper with no known kind
                recorded = button_of(kind, None) if kind else "other"
                out[doc_id] = recorded if recorded not in ("other", "contract", "standard") else "design"
        elif role == "COMPANY_STANDARD" and "issuer_type" not in got:  # a paper on the publisher's list is a standard, whatever its title
            out[doc_id] = shown_only.standard_kind(names[doc_id], got.get("title", (None,))[0]) or out[doc_id]
        elif role == "SUPPORTING_DOCUMENT" and out[doc_id] == "other":
            out[doc_id] = shown_only.supporting_kind(names[doc_id]) or "other"
        elif role is None and out[doc_id] == "other" and doc_id in names and shown_only.is_schedule(names[doc_id]):
            out[doc_id] = "contract"
        # "submittal" says who sent a paper, not what it is
        if out[doc_id] in ("other", "design", "submittal") and doc_id in names:
            title = got.get("title", (None,))[0] or (c["title"] if c else None)
            out[doc_id] = shown_only.named_kind(names[doc_id], title) or out[doc_id]
        if out[doc_id] in KIND_UNCLEAR and doc_id in pieces:
            out[doc_id] = "contract"  # loose sheets of the contract's own file
    return out


def kinds(allowed_document_ids) -> dict[str, str]:
    """{document id: kind} for every document of `library_ids`, the kind being one of `document_register.BUTTON_IDS` ("contract",
    "standard", "datasheet", "procedure", "drawing", "pid", ...; "other" when nothing decides it). THE function to call for "what kind
    is this document": the register's buttons, the Dashboard, Chat's counts and the drawing / P&ID counts all do, and so may a page
    that groups documents by kind (the review page's selector). An id the person may not open is never in the answer (rule 5)."""
    return _kinds(connect(), library_ids(allowed_document_ids), allowed_document_ids)


def kinds_among(document_ids, allowed_document_ids) -> dict[str, str]:
    """`kinds` of these documents alone, for a page that lists a few of them. An id the person may not open is not in the answer."""
    allowed = frozenset(allowed_document_ids or ())
    return _kinds(connect(), library_ids(frozenset(document_ids) & allowed), allowed)


def kinds_for_search(document_ids, readable) -> dict[str, str]:
    """The kinds of papers to be SEARCHED, not counted: a file still being split and a copy whose kept paper failed answer searches, so they
    are not left out here (the search leaves out what it does not read). `readable`: every id the person may open, for a contract's list."""
    allowed = frozenset(readable or ())
    return _kinds(connect(), set(document_ids) & allowed, allowed)


def read_ahead() -> None:
    """The title pages of the contracts and standards, read once after a start, so that the first opening of Documents or of the
    Standards Library does not wait (8 seconds in the live app, 24 Dec 2026). Reads only."""
    conn = connect()
    every = {i for (i,) in rows_at_once(conn, "SELECT id FROM documents")}
    _kinds(conn, every, every)


def kind_of(document_id: str, allowed_document_ids) -> str | None:
    """One document's kind, or None when the person may not open it (or it is a merged file kept as the original)."""
    allowed = frozenset(allowed_document_ids or ())
    return _kinds(connect(), library_ids(frozenset({document_id}) & allowed), allowed).get(document_id)


#: The review page's paper picker shows six groups (`paper_picker.GROUPS`); this places a document of the one answer above in them,
#: so the picker can read `kinds` instead of its own fields (owner C.6 for C.10). A contractor submittal is a role, not a kind: by role.
_GROUP_OF_KIND = {
    "contract": "Contracts and Specifications", "specification": "Contracts and Specifications",
    "drawing": "Drawings", "pid": "Drawings", "correspondence": "Letters and messages", "standard": "Standards",
}


def picker_group_of(kind: str | None, role: str | None) -> str:
    """The review page picker's group of a document whose kind `kinds` gave: Submittals by role, else by that kind, else by
    the package it came in (a datasheet of the contract package stays with the contract papers there), else Other."""
    if role == "CONTRACTOR_SUBMITTAL" and kind != "standard":
        return "Submittals"
    if role == "COMPANY_STANDARD":
        return "Standards"  # used as a standard, whatever its type: the Standards Library lists it too, so both say one number
    return _GROUP_OF_KIND.get(kind or "") or _GROUP_OF_KIND.get(_TYPE_ECHOES_ROLE.get(role or "", ""), "Other")


def left_out_words(scope: access.AccessScope) -> str:
    """The files this computer holds that a count of the library's papers leaves out, in plain words: the owner saw 2,017 papers on one
    screen and 2,144 on another (25 Dec 2026). Counted, never named; what is held out of search is said to administrators only."""
    held_ids = access.held_out_ids() if scope.is_admin else frozenset()
    count = lambda ids: connect().execute("SELECT COUNT(*) FROM documents WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(sorted(ids)),)).fetchone()[0]
    came, held = count(scope.query_attachment_ids - held_ids), count(held_ids)
    parts = [
        f"{came:,} {'file that came with a question and is' if came == 1 else 'files that came with questions and are'} not filed in the library" if came else "",
        f"{held:,} {'paper' if held == 1 else 'papers'} kept out of search on purpose" if held else "",
    ]
    parts = [p for p in parts if p]
    return f"Not in this number: {', and '.join(parts)}." if parts else ""


def copy_words(copies: int) -> str:
    """What a count says of the copies it leaves out."""
    return f"{copies} {'copy of a paper' if copies == 1 else 'copies of papers'} held twice {'is' if copies == 1 else 'are'} not counted"


def boundary_words(kept: int, copies: int = 0) -> str:
    """What every count by kind covers, in one sentence (rule 4: a count states its boundary)."""
    words = "Counted over the library documents you can open"
    if kept:
        words += f"; {kept} merged file{'' if kept == 1 else 's'} kept as the original {'is' if kept == 1 else 'are'} counted apart ({'its' if kept == 1 else 'their'} parts are counted)"
    if copies:
        words += f"; {copy_words(copies)}"
    return words + "."


def kind_counts(allowed_document_ids) -> dict:
    """THE ONE COUNT BY KIND: {"documents", "by_kind": [{"kind", "label", "count"}] in the buttons' order, zeros included,
    "awaiting_type" (no type recorded and no role: nothing has decided the kind yet), "merged_files_kept", "boundary"}."""
    conn = connect()
    one = total(allowed_document_ids)  # THE one total's documents (the Documents page's own count)
    ids = set(one["ids"])
    found = _kinds(conn, ids, allowed_document_ids)
    per_kind = dict.fromkeys(R.BUTTON_IDS, 0)
    for kind in found.values():
        per_kind[R.SHOWN_AS.get(kind, kind)] += 1  # one "Type unclear", as on every page
    typed = {d for (d,) in rows_at_once(conn,
        "SELECT document_id FROM document_classification WHERE register_kind IS NOT NULL OR document_role IS NOT NULL")}
    typed |= {d for (d,) in rows_at_once(conn, "SELECT document_id FROM document_kinds WHERE kind IS NOT NULL AND kind != ''")}
    return {
        "documents": len(found),
        "by_kind": [{"kind": bid, "label": words, "count": per_kind[bid]} for bid, words in R.BUTTONS if bid not in R.SHOWN_AS],
        "awaiting_type": sum(1 for d in ids if d not in typed and found.get(d) in (None, "other")),
        "merged_files_kept": one["merged_files_kept"],
        "copies_set_aside": one["copies_set_aside"],
        "boundary": one["boundary"],
    }


def _kept_words(kept: int, copies: int = 0) -> str:
    return ((f" {kept} merged file{'' if kept == 1 else 's'} kept as the original {'is' if kept == 1 else 'are'} counted apart (its "
            "parts are counted).") if kept else "") + (f" {copy_words(copies)}." if copies else "")


# ------------------------------------------------------------------ THE ONE TOTAL AND THE REGISTER'S OWN FIELDS, FOR EVERY COUNT (goal 8)
#
# Live check of goal 8 (16 Dec 2026): Chat's "how many documents" counted the merged files kept as the original too, and called them
# "still being read", while the Documents page, the coverage and every count by kind left them out. Every total now reads `total`
# (over `library_ids`, the Documents page's own definition) and says how many merged files it leaves out.

#: The two register fields a count may also be split or narrowed by (the Documents page's Discipline and Status columns).
COUNT_FIELDS = ("discipline", "status")
NO_VALUE = {"discipline": "no discipline recorded", "status": "no status recorded"}
NOT_APPLICABLE = "not applicable (correspondence)"


def total(allowed_document_ids) -> dict:
    """THE ONE TOTAL: {"documents", "merged_files_kept", "copies_set_aside", "boundary", "ids"} over `library_ids` (the Documents page's own count: the
    documents the person may open, less the merged files kept as the original, whose parts are counted)."""
    allowed = set(allowed_document_ids or ())
    ids = library_ids(allowed)
    kept, copies = counted_apart(allowed)
    return {"documents": len(ids), "merged_files_kept": kept, "copies_set_aside": copies, "boundary": boundary_words(kept, copies),
            "ids": frozenset(ids)}


def kept_words(kept: int, copies: int = 0) -> str:
    """'not counting N merged copies ...' in plain words ('' when none): every total that leaves them out says so (rule 4)."""
    if copies:
        return ", ".join(w for w in (kept_words(kept), copy_words(copies)) if w)
    if not kept:
        return ""
    return (f"not counting {kept} merged {'copy' if kept == 1 else 'copies'} kept as the original, "
            f"{'a file' if kept == 1 else 'files'} split into documents that are counted themselves")


def recorded_fields(allowed_document_ids) -> dict[str, dict[str, str | None]]:
    """{document id: {"discipline", "status"}} for every document of `library_ids`: the value the register RECORDED for it (the
    Documents page's Discipline and Status columns, `document_classification.discipline` / `issue_status`), None when none is
    recorded, `NOT_APPLICABLE` for a correspondence paper with none (a letter, a TQ, a CFC has no issue status or discipline: W32).
    A technical query's own progress is not an issue status and is not counted here. Only documents the person may open (rule 5)."""
    ids = library_ids(allowed_document_ids)
    if not ids:
        return {}
    conn = connect()
    kind = _kinds(conn, ids, allowed_document_ids)
    marks = ",".join("?" for _ in ids)
    stored = {r[0]: (r[1], r[2]) for r in rows_at_once(conn,
        f"SELECT document_id, discipline, issue_status FROM document_classification WHERE document_id IN ({marks})", sorted(ids))}
    out: dict[str, dict[str, str | None]] = {}
    for doc in ids:
        discipline, status = (str(v).strip() or None if v is not None else None for v in stored.get(doc, (None, None)))
        if kind.get(doc) == "correspondence":
            discipline = discipline or NOT_APPLICABLE
            status = status or NOT_APPLICABLE
        out[doc] = {"discipline": discipline, "status": status}
    return out


def tally(fields: dict[str, dict[str, str | None]], field: str) -> list[dict]:
    """[{"value", "label", "count"}] of one field over `recorded_fields`: values the same but for letter case are one value (the most
    common spelling is shown); the largest first, "no ... recorded" and "not applicable" last. The counts add up to len(fields)."""
    groups: dict[str, dict[str, int]] = {}
    for values in fields.values():
        v = values.get(field)
        spell = groups.setdefault(v.casefold() if v else "", {})
        spell[v or ""] = spell.get(v or "", 0) + 1
    rows = []
    for key, spellings in groups.items():
        label = max(spellings.items(), key=lambda kv: (kv[1], kv[0]))[0] if key else NO_VALUE[field]
        rows.append({"value": label if key else None, "label": label, "count": sum(spellings.values())})
    last = {NO_VALUE[field], NOT_APPLICABLE}
    return sorted(rows, key=lambda r: (r["label"] in last, -r["count"], r["label"].casefold()))


def names(document_ids) -> dict[str, str]:
    """{id: the name the Documents page shows} for these ids (the caller passes only ids the person may open)."""
    ids = sorted(set(document_ids or ()))
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    return {i: name for i, name in rows_at_once(connect(),
        f"SELECT id, {document_names.shown_sql('')} AS shown FROM documents WHERE id IN ({marks})", ids)}
