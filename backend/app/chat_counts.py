"""COUNTS IN CHAT, BY CODE, ON BOTH ENGINES (owner's item 8, 2 Dec 2026: "how many documents / standards / contracts / queries /
reviews must be answered from the app's own records for any kind and the total, on both engines").

A count question ("how many standards", "total documents", "number of CFCs", "how many signed reviews") is answered here, from
the app's own tables, BEFORE any model is asked (`chat.ask`). Nothing is sent anywhere on either engine: the answer is numbers and
the words around them, written by code. It holds no document text; it names documents only when the question asks for the list
("how many contractor submittals, list them"), and then only the documents counted, which the person may open (below).

WHY CLAUDE SAID IT COULD NOT COUNT: the older library count (`corpus.inventory_question`) knows only "how many / number of / count
<documents>", so "total documents", "how many queries" or "how many reviews" fell through to Claude-first. In Claude mode with
nothing picked, Claude-first has no document and no counting tool, so it answered that it could not count. This module is asked
first, on both engines, and covers every kind below and the total.

THE RULES (CLAUDE.md rules 4 and 5):
  * only what the person may read: documents in `allowed` (their grants, already without the technical-query attachments nobody filed
    and the held-out documents: `access.scope_for_user`); technical queries they may see (`technical_queries._visible_where`); general
    reviews of papers they may read (`aim_review_runs._rows`). A document outside it is never counted, never named;
  * every count states its boundary ("documents you may open"; how many query attachments are kept apart; how many documents have no
    recorded kind yet);
  * ONE BOUNDARY for every document count (goal 8, live check of 16 Dec 2026: Chat said 573 documents, counting 2 merged files
    "still being read", while the Documents page, the coverage and every other count said 571): `document_register_list.total`,
    the Documents page's own count (the documents the person may open, less the merged files kept as the original, whose parts are
    counted). The answer says how many merged copies it leaves out. Query attachments are kept apart and said apart ("628 + 55");
  * a LIST ("list them") names exactly the set that was counted, up to LIST_CAP, then "and N more" with where all N are on the
    Documents page: the listed number plus the rest always equals the stated count;
  * a REGISTER FIELD (discipline, issue status: `document_register_list.recorded_fields`, the Documents page's columns) narrows a
    count when the words beside it are exactly one value the person's documents hold ("how many mechanical datasheets", "how many
    documents with status IFR"): an intersection, never a union (rule 5). A breakdown by them is `chat_library_counts`';
  * standards: company standards by role plus held public standards with no role (`technical_query_contracts.standard_entries`, the
    general review's rule-book definition); contracts and specifications: the Documents page's button (what the paper
    is, not the package it came in); submittals: role CONTRACTOR_SUBMITTAL; procedures, datasheets, drawings, calculations, studies: the recorded kind.

NOT BEHIND CHAT_DATABASE_TOOLS_ENABLED: that switch guards the records answers (`chat_records`, `chat_db_tools`), whose three gaps
(update 14) were no document ids, a selection bypassed, and the block list. A count, and a count's list, is written by code and
quotes nothing; it is answered only when nothing is picked (`chat.ask`); the ids it names go with the answer
(`derived_document_ids`), so a grant revoked later withholds it whole; and like every count answer (input_kind corpus_question) it
goes to no model as history except the connected Claude app (`chat_model.previous_text`), whose request declares those ids to the
send gate (block list, access) like any other history.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from .db import connect

REASON = "counted from the app's own records, not from document text"
YOU = "you may open"

#: The noun a reader types -> what is counted. Plural and singular; longest phrases first when matched.
SUBJECTS: dict[str, str] = {
    "documents": "documents", "document": "documents", "files": "documents", "file": "documents", "papers": "documents",
    "paper": "documents", "pdfs": "documents",
    "standards": "standards", "standard": "standards", "rule books": "standards",
    "company standards": "standards:company", "company standard": "standards:company",
    "public standards": "standards:public", "public standard": "standards:public",
    "contracts": "contracts", "contract": "contracts", "contract documents": "contracts",
    "specifications": "specifications", "specification": "specifications", "specs": "specifications",
    "submittals": "submittals", "submittal": "submittals", "contractor submittals": "submittals",
    "procedures": "kind:procedure", "procedure": "kind:procedure",
    "datasheets": "kind:datasheet", "datasheet": "kind:datasheet", "data sheets": "kind:datasheet",
    "drawings": "kind:drawing", "drawing": "kind:drawing", "pids": "kind:pid", "pid": "kind:pid", "p ids": "kind:pid",
    "calculations": "kind:calculation", "calculation": "kind:calculation",
    "studies": "kind:study", "study": "kind:study",
    "technical queries": "queries", "technical query": "queries", "queries": "queries", "query": "queries",
    "tqs": "queries:TQ", "tq": "queries:TQ", "cfcs": "queries:CFC", "cfc": "queries:CFC",
    "iqs": "queries:IQ", "iq": "queries:IQ",
    "signed reviews": "reviews:signed", "reviews": "reviews", "review": "reviews",
}  # fmt: skip
_SUBJECT = re.compile(
    r"\b("
    + "|".join(
        re.escape(s).replace(r"\ ", r"\s+")
        for s in sorted(SUBJECTS, key=len, reverse=True)
    )
    + r")\b"
)
#: The words that ask for a count.
_COUNT = re.compile(
    r"\b(?:how\s+many|number\s+of|count(?:\s+of)?|total|in\s+total|altogether)\b"
)
#: Words that ask about the collection without narrowing it; anything else left is CONTENT or a NARROWING the count does not apply
#: ("open queries", "uploaded today", "contractor documents", "in this contract", "standards 610", "so far"), and the question is not
#: answered here: a count that silently drops a narrowing word would be the wrong number (review of bdc422da).
#: Content too ("how many standards cover hydrotesting") is for the documents, not for a count.
_NEUTRAL = frozenset(
    re.findall(
        r"\w+",
        """a an the all any every each of in on to for is are was were be been has have had do does did you your we our i my me us it
    its there here how many much what which whats number count total altogether overall tell give see can could would will please
    available held hold holds library system app database repository machine exist exists existing got distinct different unique separate
    individual readable accessible and plus also both with by sum""",
    )
)
#: The paper kinds and how they are said.
KIND_WORDS = {"procedure": "procedures", "datasheet": "datasheets", "drawing": "drawings", "calculation": "calculations",
              "study": "studies", "pid": "P&IDs"}  # fmt: skip


#: Words that ask for the counted documents BY NAME ("how many contractor submittals, list them"; with a count word only).
_LIST = re.compile(r"\b(?:list|enumerate)\b")
_LIST_WORDS = frozenset(["list", "lists", "enumerate", "name", "names", "them", "they", "each", "one", "ones"])
#: The register fields a count may be narrowed by (`document_register_list.COUNT_FIELDS`), as a reader says them.
_FIELD_WORDS = {"discipline": "discipline", "disciplines": "discipline", "status": "status", "statuses": "status",
                "issue": "status"}  # fmt: skip
#: Words that only join a field and its value ("whose status is recorded as IFR", "marked IFR").
_JOIN_WORDS = frozenset(["whose", "recorded", "marked", "as", "with", "under"])
#: The most documents an answer names; the rest are counted, said and pointed to on the Documents page (never silently dropped).
LIST_CAP = 50


@dataclass(frozen=True)
class Asked:
    subjects: tuple[str, ...]
    #: the counted documents are also listed by name (the SAME set that is counted)
    listing: bool = False
    #: a register field and the value it must hold ("discipline", "Mechanical"): narrows every document count (an intersection)
    where: tuple[tuple[str, str], ...] = ()


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s'-]", " ", (text or "").lower()).split())


def _field_value(rest: list[str], values) -> tuple[str, str] | None:
    """(field, value as recorded) when the words left beside the count are exactly one recorded value of one register field
    ("mechanical", "status ifr", "discipline is piping"); None otherwise (content: the count is not answered here)."""
    named = {_FIELD_WORDS[w] for w in rest if w in _FIELD_WORDS}
    phrase = " ".join(w for w in rest if w not in _FIELD_WORDS and w not in _JOIN_WORDS)
    if not phrase or len(named) > 1:
        return None
    held = values()
    hits = {(field, held[field][phrase]) for field in (named or held) if phrase in held.get(field, {})}
    return next(iter(hits)) if len(hits) == 1 else None


def asked(question: str, values=None) -> Asked | None:
    """The things a PURE count (or count-and-list) question counts, or None (not one, or content beyond the count: the documents
    answer it). `values`: a callable giving {field: {normalised value: value as recorded}} of the register fields the person's
    documents hold; with it, words left beside the count that are exactly one such value narrow the count by it."""
    text = _norm(question)
    counting, listing = bool(_COUNT.search(text)), bool(_LIST.search(text))
    if not counting:  # "list the datasheets" alone is the records' and the library's own list answer (`chat_records`, `corpus`)
        return None
    from . import corpus

    if corpus.narrowed(question):  # the ONE list of narrowing words both library counts read (corpus.NARROWING), never two lists
        return None
    found = list(dict.fromkeys(SUBJECTS[" ".join(m.group(1).split())] for m in _SUBJECT.finditer(text)))
    if not found:
        return None
    rest = _LIST.sub(" ", _COUNT.sub(" ", _SUBJECT.sub(" ", text))).split()
    if "signed" in rest and "reviews" in found:  # "how many reviews are signed"
        found[found.index("reviews")] = "reviews:signed"
        rest = [w for w in rest if w != "signed"]
    if found and all(f.startswith("reviews") for f in found):  # "how many reviews have we done": the answer says how many are finished
        rest = [w for w in rest if w not in ("done", "made", "run")]
    # a digit too: "how many standards 610" is not a plain count
    rest = [w for w in rest if w.strip("'-") not in _NEUTRAL and (not listing or w not in _LIST_WORDS)]
    where: tuple[tuple[str, str], ...] = ()
    if rest:
        got = _field_value(rest, values) if values is not None else None
        if got is None:
            return None
        where = (got,)
    if "reviews:signed" in found and "reviews" in found:
        found.remove("reviews")
    return Asked(tuple(found), listing=listing, where=where)


# ------------------------------------------------------------------ the counts: ONE boundary, `document_register_list.total`


def _in(ids) -> tuple[str, list[str]]:
    ids = sorted(str(d) for d in ids)
    return ",".join("?" for _ in ids) or "NULL", ids


def documents_total(allowed: frozenset[str]) -> int:
    """The Documents page's own count (`document_register_list.total`): the documents the person may open, less the merged files
    kept as the original (their parts are counted). THE one total every count reads."""
    from . import document_register_list

    return document_register_list.total(allowed)["documents"]


def _not_ready(conn, ids: frozenset[str]) -> int:
    marks, ids = _in(ids)
    if not ids:
        return 0
    return int(conn.execute(f"SELECT COUNT(*) FROM documents WHERE id IN ({marks}) AND status NOT IN ('ready', 'partially_searchable')",
                            ids).fetchone()[0])  # fmt: skip


def _role(conn, ids: frozenset[str], role: str) -> frozenset[str]:
    marks, ids = _in(ids)
    if not ids:
        return frozenset()
    rows = conn.execute(f"SELECT document_id FROM document_classification WHERE document_role = ? AND document_id IN ({marks})",
                        [role, *ids])  # fmt: skip
    return frozenset(r[0] for r in rows)


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _where_words(where) -> str:
    """' whose discipline is recorded as "Mechanical"' (the narrowing said in every line it narrows; '' when none)."""
    return "".join(f' whose {field} is recorded as "{value}"' for field, value in where)


def _register_filter(where) -> str:
    return " and ".join(f'"{field.capitalize()} contains {value}"' for field, value in where)


@dataclass
class _Counted:
    """One subject's line and the EXACT set of documents it counts (what a list names): a list is built from this set, never
    another, so the listed count equals the stated count."""

    line: str
    ids: frozenset[str] = frozenset()
    #: where the full list is, for a list cut at LIST_CAP
    where_listed: str = "the Documents page"
    documents: bool = True


def _documents(conn, lib, kept: tuple[int, int], attachments: int, where) -> _Counted:
    from . import document_register_list

    line = f"{_plural(len(lib), 'document', 'documents')} {YOU}{_where_words(where)}"
    if any(kept) and not where:
        line += f", {document_register_list.kept_words(*kept)}"
    waiting = _not_ready(conn, lib)
    if waiting:
        line += f"; {waiting} of them {'is' if waiting == 1 else 'are'} still being read or could not be read"
    line += "."
    if attachments and not where:
        line += (f" {_plural(attachments, 'technical-query attachment', 'technical-query attachments')} you may see "
                 f"{'is' if attachments == 1 else 'are'} kept apart and not counted (not filed into the library).")  # fmt: skip
    listed = f"the Documents page's register, filtered by {_register_filter(where)}" if where else "the Documents page"
    return _Counted(line, lib, listed)


def _standards(conn, lib, only: str | None, where) -> _Counted:
    from . import technical_query_contracts as C

    held = C.standard_ids(lib)
    company = _role(conn, held, "COMPANY_STANDARD")
    public = held - company
    you = YOU + _where_words(where)
    if only == "company":
        return _Counted(f"{_plural(len(company), 'company standard', 'company standards')} {you} (by the role recorded for each).",
                        company, "the Standards Library page")  # fmt: skip
    if only == "public":
        return _Counted(f"{_plural(len(public), 'public standard', 'public standards')} {you} (held with no role recorded).",
                        public, "the Standards Library page")  # fmt: skip
    return _Counted(f"{_plural(len(held), 'standard', 'standards')} {you}: {_plural(len(company), 'company standard', 'company standards')} "
                    f"and {_plural(len(public), 'public standard', 'public standards')} held with no role recorded.", held,
                    "the Standards Library page")  # fmt: skip


def _button_listed(label: str, where) -> str:
    more = f", then filter the register by {_register_filter(where)}" if where else ""
    return f'the Documents page: press the "{label}" button{more}'


def _by_button(kinds: dict[str, str], lib, button: str, one: str, many: str, where) -> _Counted:
    from . import document_register as R

    ids, label = frozenset(d for d in lib if kinds.get(d) == button), dict(R.BUTTONS)[button]
    return _Counted(f"{_plural(len(ids), one, many)} {YOU}{_where_words(where)} (the Documents page's "
                    f"{label} button counts the same).", ids, _button_listed(label, where))  # fmt: skip


def _by_role(conn, lib, role: str, one: str, many: str, where) -> _Counted:
    ids = _role(conn, lib, role)
    more = f" and filter the register by {_register_filter(where)}" if where else ""
    return _Counted(f"{_plural(len(ids), one, many)} {YOU}{_where_words(where)} (by the role recorded for each).", ids,
                    f'the Documents page: open Filters and choose the role "{one}"{more}')  # fmt: skip


def _by_kind(kinds: dict[str, str], lib, kind: str, awaiting: int, where) -> _Counted:
    """THE one count by kind (owner C.6, `document_register_list.kinds`): the Documents page's button says the same number."""
    from . import document_register as R

    ids = frozenset(d for d in lib if kinds.get(d) == kind)
    n = len(ids)
    line = (f"{n} document{'' if n == 1 else 's'} {YOU}{_where_words(where)} {'is' if n == 1 else 'are'} recorded as "
            f"{KIND_WORDS.get(kind, kind + 's')}.")  # fmt: skip
    if awaiting:
        line += (f" The kind is counted as the app recorded it: {awaiting} document{'' if awaiting == 1 else 's'} {YOU} "
                 f"{'has' if awaiting == 1 else 'have'} no recorded kind yet and {'is' if awaiting == 1 else 'are'} not in this count.")  # fmt: skip
    return _Counted(line, ids, _button_listed(dict(R.BUTTONS).get(kind, kind), where))


def _queries(conn, user_id: str | None, is_admin: bool, only: str | None) -> str:
    from . import technical_queries, technical_query_records, technical_query_subject

    if not technical_queries.enabled():
        return "Technical queries are switched off in this app, so none are recorded to count."
    where, args = technical_queries._visible_where(user_id, is_admin, False)
    try:
        rows = conn.execute(
            f"SELECT ref_type, ref_number, discipline_code, title_short, subject FROM technical_queries{where}", args
        ).fetchall()
    except (
        sqlite3.OperationalError
    ):  # the feature never ran here: no table, nothing recorded
        rows = []
    kinds = [str(r["ref_type"] or "").upper() for r in rows if not technical_query_records.is_test(dict(r))]  # as every other answer counts them
    left_out = len(rows) - len(kinds)
    tests = f" Not counted: {_plural(left_out, 'test record', 'test records')}." if left_out else ""
    counts = {kind: kinds.count(kind) for kind in technical_query_subject.TYPES}  # TQ, CFC, IQ
    other = len(kinds) - sum(counts.values())
    boundary = "you may see (your own or assigned to you; an administrator sees all)"
    if only in counts:
        return f"{_plural(counts[only], only, only + 's')} {boundary}, of {_plural(len(kinds), 'technical query', 'technical queries')}.{tests}"
    shown = ", ".join(f"{n} {kind}{'' if n == 1 else 's'}" for kind, n in counts.items())
    line = f"{_plural(len(kinds), 'technical query', 'technical queries')} {boundary}: {shown}"
    names = list(counts)
    return line + (f" and {other} not marked {', '.join(names[:-1])} or {names[-1]}." if other else ".") + tests


def _reviews(conn, allowed, signed_only: bool) -> str:
    from . import aim_review_runs

    rows = aim_review_runs._rows(conn, allowed)
    meta = aim_review_runs._meta(conn, rows).values()
    done = [m for m in meta if m["status"] == "done"]
    signed = sum(1 for m in done if m["general_signoff"] == "signed")
    of = "of the papers you may open"
    if signed_only:
        return f"{_plural(signed, 'signed review', 'signed reviews')} {of}, of {_plural(len(done), 'finished review', 'finished reviews')}."
    return (f"{_plural(len(rows), 'review', 'reviews')} {of}: {len(done)} finished, {signed} of them signed; "
            f"{len(rows) - len(done)} not finished (running, stopped or failed).")  # fmt: skip


def _listed(counted: _Counted) -> tuple[str, list[str]]:
    """The documents of ONE count by name, up to LIST_CAP, and the ids named. Every counted document is named, or counted as not
    named with the reason: named + withheld by the block list + past the cap = the stated count, always. A paper the client's
    register rule or the block list holds back is counted, never named (the same rule as Chat's records answers,
    `chat_records._nameable`, which a block file that cannot be read withholds whole)."""
    from . import chat_records, document_register_list

    n = len(counted.ids)
    if not n:
        return "", []
    nameable, _ = chat_records._nameable(frozenset(counted.ids))
    withheld = n - len(nameable)
    shown = document_register_list.names(nameable)
    ordered = sorted(nameable, key=lambda d: ((shown.get(d) or "").casefold(), d))
    named = ordered[:LIST_CAP]
    rest = len(ordered) - len(named)
    if not withheld and not rest:
        head = f"All {n}, by name:"
    else:
        head = f"{len(named)} of the {n}, by name:"
    lines = [head, *(f"{i}. {shown.get(d) or '(no name recorded)'}" for i, d in enumerate(named, 1))] if named else [head]
    if withheld:
        lines.append(f"{withheld} more {'is' if withheld == 1 else 'are'} counted but not named here: withheld by the block list.")
    if rest:
        lines.append(f"... and {rest} more, not listed here: all {n} are on {counted.where_listed}.")
    return "\n".join(lines), named


def answer(question: str, *, allowed_document_ids: frozenset[str], query_attachment_ids: frozenset[str] = frozenset(),
           user_id: str | None = None, is_admin: bool = False) -> dict | None:  # fmt: skip
    """The chat answer to a pure count (or count-and-list) question, by code from the records (None: not one). Nothing is sent
    anywhere. A list names the counted documents (only ones the person may open); their ids go with the answer, so a revoked grant
    withholds it (`chat.get_messages`), and like every count it reaches no model but the connected Claude app as history."""
    from . import document_register_list as L

    allowed = frozenset(str(d) for d in allowed_document_ids)

    def values() -> dict[str, dict[str, str]]:
        fields = L.recorded_fields(allowed)
        out: dict[str, dict[str, str]] = {}
        for field in L.COUNT_FIELDS:
            for row in L.tally(fields, field):
                if row["value"] and row["value"] != L.NOT_APPLICABLE:
                    out.setdefault(field, {})[_norm(row["value"])] = row["value"]
        return out

    got = asked(question)
    if got is None:  # words beside the count: one recorded discipline or status value narrows it (read only when needed)
        got = asked(question, values)
    if got is None:
        return None
    one = L.total(allowed)
    lib = one["ids"]
    if got.where:
        fields = L.recorded_fields(allowed)
        for field, value in got.where:
            lib = frozenset(d for d in lib if (fields.get(d, {}).get(field) or "").casefold() == value.casefold())
    conn = connect()
    kinds = L.kinds(allowed)
    awaiting = L.kind_counts(allowed)["awaiting_type"]
    lines: list[str] = []
    named: list[str] = []
    for subject in got.subjects:
        counted: _Counted | None = None
        if subject == "documents":
            counted = _documents(conn, lib, (one["merged_files_kept"], one["copies_set_aside"]), len(query_attachment_ids), got.where)
        elif subject.startswith("standards"):
            counted = _standards(conn, lib, subject.partition(":")[2] or None, got.where)
        elif subject == "contracts":
            counted = _by_button(kinds, lib, "contract", "contract document", "contract documents", got.where)
        elif subject == "specifications":
            counted = _by_button(kinds, lib, "specification", "specification", "specifications", got.where)
        elif subject == "submittals":
            counted = _by_role(conn, lib, "CONTRACTOR_SUBMITTAL", "contractor submittal", "contractor submittals", got.where)
        elif subject.startswith("kind:"):
            counted = _by_kind(kinds, lib, subject[5:], awaiting, got.where)
        elif got.where:
            lines.append("Technical queries and reviews are not counted by a document's discipline or status here.")
        elif subject.startswith("queries"):
            lines.append(_queries(conn, user_id, is_admin, subject.partition(":")[2] or None))
            if got.listing:
                lines.append("Their list is on the Technical queries page.")
        elif subject.startswith("reviews"):
            lines.append(_reviews(conn, allowed, subject == "reviews:signed"))
            if got.listing:
                lines.append("Their list is on the Reviews page.")
        if counted is not None:
            lines.append(counted.line)
            if got.listing:
                text, ids = _listed(counted)
                if text:
                    lines.append(text)
                named += ids
    if got.where:
        field, value = got.where[0]
        lines.append(f"The {field} is counted as the register records it (the Documents page's {field.capitalize()} column); "
                     f"documents with none recorded are not in this count.")  # fmt: skip
    out = {
        "question": question, "retrieval_mode": "metadata", "reranked": False, "timings": {}, "candidates_considered": 0,
        "answer_type": "metadata", "answer": "\n".join(lines), "reason": REASON, "input_kind": "corpus_question", "examples": [],
        "passages": [], "seconds": 0.0,
    }  # fmt: skip
    if named:  # the documents the answer names: a grant revoked later withholds the stored answer whole (`chat.get_messages`)
        out["derived_document_ids"] = sorted(set(named))
    return out
