"""DOES THE CLAUSE THE CONTRACTOR CITES EXIST? (owner, 16 Dec 2026: an independent score of the seven-query benchmark found replies
that missed that a contract clause the contractor cited does not exist.)

Code reads every clause or sub-clause the contractor's own words cite ("clause 14.3.2 of Schedule B", "sub-clause 8.4", "section 7.2")
from the query's texts (`technical_query_named.query_texts`: subject, the wording worked from, the e-mail's question, the attached
form's pages), each with the contract part named on the same line (`technical_query_cited._line_parts`). It then looks each up in the
HELD contract documents the person may read (`technical_query_contracts.contract_ids`: read access only narrows), with the same clause
finder the form's own citations use (`technical_query_cited.find_clause`: the clause's heading line with text under it; a contents
line is not the clause):
  * a named part that is held: the clause is looked up in THAT part only (each part numbers its own clauses);
  * a named part that is not held: said, never guessed ("not checked: that part is not held");
  * no part named: looked up in every readable contract document (at most `MAX_DOCUMENTS`), and said only when it is found.
The result is a plain line per clause (`MARK_START`), stored with the draft beside it (its evidence panel, team only) and given to the
AI as a CODE CHECK (context, never a source), so the AI can say in the reply that a cited clause is not in the contract. Code never
writes that into the reply itself. "Not found" is said with its boundary (which part, how many documents searched), never as proven
absence beyond it. Text handling and local reads only; nothing leaves the machine; no document text is logged.
"""

from __future__ import annotations

import logging
import re
from typing import Any

log = logging.getLogger(__name__)

#: The start of every line this module writes (the evidence panel finds them by it: `technical_query_letter.checks`).
MARK_START = "Clause check:"
#: At most this many cited clauses are checked for one query, and this many contract documents searched for a clause with no part.
MAX_CLAUSES = 6
MAX_DOCUMENTS = 30


#: A sentence break: a full stop, semicolon, ! or ? followed by spaces and a capital (a clause number's own dots are never followed
#: by a space). Possessive: read once on any run of spaces.
_SENTENCE = re.compile(r"(?<=[.;!?])[ \t]++(?=[A-Z])")


def _part_words(part) -> str:
    (kind, label), parent = part
    own = f"{kind.title()} {label}"
    return f"{own} of {parent[0].title()} {parent[1]}" if parent else own


def cited_clauses(texts: list[str]) -> list[tuple[Any, str]]:
    """(part or None, clause number) for each clause the texts cite, in order, each once, at most MAX_CLAUSES. A line that names a
    standard cites the standard's clause, never the contract's: skipped; so is a clause with no part when the line before or after it names
    one (a page breaks "SAES-X-000" and "section 5.8.3" into two lines)."""
    from .standard_ids import cited_standards
    from .technical_query_cited import CLAUSE, _line_parts

    out: list[tuple[Any, str]] = []
    for text in texts:
        # one sentence at a time: a part named in one sentence is not the part of a clause in the next
        lines = str(text or "").splitlines()
        for n, line in ((n, s) for n, raw in enumerate(lines) for s in _SENTENCE.split(raw)):
            if len(line) > 2000 or not CLAUSE.search(line) or cited_standards(line):
                continue
            parts = _line_parts(line)
            if not parts and any(cited_standards(near) for near in lines[max(0, n - 1) : n + 2] if len(near) <= 2000):
                continue
            for clause in CLAUSE.findall(line):
                for part in parts or [None]:
                    if (part, clause) not in out:
                        out.append((part, clause))
                if len(out) >= MAX_CLAUSES:
                    return out
    return out


def sentence_citations(texts: list[str]) -> list[set[tuple[str | None, str]]]:
    """The (part in words or None, clause) pairs of each citing sentence by itself, split as `cited_clauses` splits them."""
    rows = ([(_part_words(p) if p else None, c) for p, c in cited_clauses([s])] for t in texts for line in str(t or "").splitlines() for s in _SENTENCE.split(line))
    return [set(r) for r in rows if r]


def check(conn, item: dict[str, Any], allowed) -> list[dict[str, Any]]:
    """One result per cited clause: {"clause", "part", "state": "found" | "not_found" | "part_not_held" | "no_contract",
    "document_id", "page", "heading", "searched", "line"}."""
    from . import technical_query_cited as TC
    from .technical_query_contracts import contracts_in_use
    from .technical_query_named import query_texts
    from .technical_query_revisions import printed_revision

    cited = cited_clauses(query_texts(item))
    if not cited:
        return []
    contracts = contracts_in_use(frozenset(str(d) for d in allowed or ()))
    pages: dict[str, list] = {}

    def pages_of(doc: str):
        if doc not in pages:
            pages[doc] = TC._part_pages(conn, doc)
        return pages[doc]

    out: list[dict[str, Any]] = []
    for part, clause in cited:
        where = _part_words(part) if part else None
        name = f"clause {clause}" + (f" of {where}" if where else "")
        if not contracts:
            out.append({"clause": clause, "part": where, "state": "no_contract", "searched": 0,
                        "line": f"{MARK_START} the contractor cites {name}; no contract document you may read is held, so it was not checked."})  # fmt: skip
            continue
        docs = TC.which(contracts, part) if part else contracts[:MAX_DOCUMENTS]
        if part and not docs:
            out.append({"clause": clause, "part": where, "state": "part_not_held", "searched": 0,
                        "line": f"{MARK_START} the contractor cites {name}; {where} is not among the contract documents you may read, so the clause was not checked."})  # fmt: skip
            continue
        if part and not any(str(row[1] if isinstance(row, (tuple, list)) else row).strip() for doc in docs for row in pages_of(doc)):
            out.append({"clause": clause, "part": where, "state": "part_not_held", "searched": 0,
                        "line": f"{MARK_START} the contractor cites {name}; no text of {where} could be read, so the clause was not checked."})  # fmt: skip
            continue
        hit = None
        for doc in docs:
            found = TC.find_clause(pages_of(doc), clause)
            if found:
                hit = (doc, found)
                break
        if hit:
            doc, found = hit
            out.append({"clause": clause, "part": where, "state": "found", "document_id": doc, "page": found["page"],
                        "heading": found["heading"][:120], "searched": len(docs),
                        "line": f"{MARK_START} the contractor cites {name}; " + ("it is" if where else "a clause of that number is") + f" in the contract (page {found['page']})."})  # fmt: skip
        elif not where:
            continue  # no part named: it can be a clause of another paper, so that it is not in the contract is never said (23 Dec 2026)
        else:
            boundary = f"in {where}"
            printed = printed_revision(conn, docs[0]) if conn is not None and len(docs) == 1 else None
            out.append({"clause": clause, "part": where, "state": "not_found", "searched": len(docs),
                        "revision": str(printed) if isinstance(printed, int) else None,
                        "line": f"{MARK_START} the contractor cites {name}; no clause {clause} was found {boundary}."})  # fmt: skip
    return out


def prompt_text(results: list[dict[str, Any]]) -> str:
    """The CODE CHECK block for the connected Claude app ("" when nothing was cited): facts found by code, never an S source."""
    if not results:
        return ""
    lines = [r["line"][len(MARK_START):].strip() for r in results]
    return ("CODE CHECK OF THE CLAUSES THE CONTRACTOR CITES (facts found by code in the held contract documents; context, not an S "
            "source). Where a cited clause was not found, say so plainly in the reply, naming the clause and the contract part and "
            "keeping the boundary in your words (\"not found in the contract documents held\", never \"does not exist\" alone), and "
            "answer the point on the clauses that do govern it:\n" + "\n".join(f"- {line}" for line in lines))  # fmt: skip


def safe_check(item: dict[str, Any], allowed) -> list[dict[str, Any]]:
    """`check` in its own connection; [] when it cannot be read (logged by its class: the reply is still written, without the check)."""
    from .db import connect

    try:
        with connect() as conn:
            return check(conn, item, allowed)
    except Exception as exc:  # noqa: BLE001 - a help for the reply, never a reason to lose it
        log.info("technical query: the cited clauses were not checked (%s)", type(exc).__name__)
        return []



# ------------------------------------------------------------------ the boundary kept in the reply's own words (#2301 review A)

#: The label on a reply sentence that says a cited clause is not in the contract without saying where it was looked for.
BOUNDARY_LABEL = "(say where it was not found: in the contract documents held - to be checked)"
#: A sentence that states a clause is absent from the contract. Bounded alternatives; "is not in accordance with" is never one.
_ABSENT = re.compile(
    r"\b(?:does|do)[ \t]++not[ \t]++exist\b|\bdoesn['\u2019]t[ \t]++exist\b|\bnon-?existent\b"
    r"|\bno[ \t]++such[ \t]++(?:sub-?clause|clause|section|article)\b|\bthere[ \t]++is[ \t]++no[ \t]++(?:sub-?)?clause\b"
    r"|\b(?:is|are)[ \t]++not[ \t]++(?:in|contained[ \t]++in|part[ \t]++of|included[ \t]++in)[ \t]++(?:the[ \t]++|this[ \t]++)?"
    r"(?:contract|schedule|appendix|annex|attachment|exhibit|conditions|agreement)\b",
    re.IGNORECASE,
)
#: Words that state the boundary ("not found in the contract documents held", "in the documents searched").
_BOUNDARY = re.compile(r"\b(?:held|searched|not[ \t]++found)\b", re.IGNORECASE)


def label_unbounded(answer: str) -> tuple[str, int]:
    """The reply with each sentence that says a cited clause is not in the contract, without saying where it was looked for,
    labelled in place (`BOUNDARY_LABEL`; it holds approval as every "to be checked" does); and how many. The AI's words stay."""
    from .answer import _with_query_label, split_outside_marks
    from .technical_query_cited import CLAUSE

    count = 0
    out_lines = []
    for line in (answer or "").split("\n"):
        if not _ABSENT.search(line):
            out_lines.append(line)
            continue
        pieces = split_outside_marks(_SENTENCE, line)
        for n, piece in enumerate(pieces):
            if CLAUSE.search(piece) and _ABSENT.search(piece) and not _BOUNDARY.search(piece) and BOUNDARY_LABEL not in piece:
                labelled = _with_query_label(piece, BOUNDARY_LABEL)
                if labelled == piece.rstrip():  # it already carries a query label: add this one beside it, never lose the hold
                    labelled = f"{piece.rstrip()} {BOUNDARY_LABEL}"
                pieces[n] = labelled
                count += 1
        out_lines.append(" ".join(pieces))
    return "\n".join(out_lines), count


# ------------------------------------------------------------------ what code found itself needs no source (audit of 23 Dec 2026)

#: Source marks, bold and quotation marks: no words of a sentence.
_NOT_WORDS = re.compile(r"\[S\d{1,3}[^\[\]\n]{0,900}\]|[*\"\u201c\u201d]")
_GONE = r"(?:(?:is|was|has|could)[ ]not[ ](?:been[ ]|be[ ])?(?:found|in|included|part[ ]of|contained|located)|does[ ]not[ ]exist)"
_HELD_IN = r"(?:[ ,]*(?:in|among|of)?[ ]?(?:the[ ])?(?:contract[ ])?documents?[ ](?:held|searched)(?:[ ]by[ ]company)?)?"
#: "cited in the CFC", "as referenced by CONTRACTOR": where the clause was named, no claim of its own.
_CITED_IN = r"(?:,?[ ](?:as[ ])?(?:cited|named|referenced|quoted|mentioned)[ ](?:in|by)[ ](?:the[ ]|this[ ])?(?:cfc|tq|query|form|contractor|clarification|request)(?:[ ]form)?,?)?"


def _only_absent(sentence: str, clause: str, part: str, revision: str | None = None) -> bool:
    """The whole sentence says that this clause is not in this part, and nothing else. A revision named with the part must be the one searched."""
    number, bare = re.escape(clause), re.escape(part)
    name = rf"(?:the[ ])?{bare}" + (rf"(?:,?[ ]rev(?:ision)?\.?[ ]?0*{int(revision)})?" if str(revision or "").isdigit() else "")
    again = rf"(?:[ ]\({name}\))?"  # "... in the contract documents held (Schedule K)"
    said = " ".join(_NOT_WORDS.sub(" ", re.sub(r"^\W*(?:\d{1,2}[.)]\s+)?", "", sentence)).split()).casefold().rstrip(" .")
    if re.fullmatch(rf"(?:the[ ])?(?:sub-?)?clause[ ]{number}{_CITED_IN}[ ]{_GONE}{_HELD_IN}[ ]\({name}\)", said):
        return True
    return bool(re.fullmatch(rf"(?:the[ ])?(?:cited[ ]|referenced[ ]|named[ ])?(?:sub-?)?clause[ ]{number}(?:[ ](?:of|in)[ ]{name}{_CITED_IN}[ ]{_GONE}|{_CITED_IN}[ ]{_GONE}[ ](?:in[ ]|of[ ])?{name}){_HELD_IN}{again}", said)
                or re.fullmatch(rf"{name},?[ ](?:sub-?)?clause[ ]{number}{_CITED_IN}[ ]{_GONE}(?:[ ](?:in[ ]|of[ ])?{name})?{_HELD_IN}{again}", said)
                or re.fullmatch(rf"no[ ](?:such[ ])?(?:sub-?)?clause[ ]{number}[ ](?:is[ ]found|was[ ]found|exists)[ ]in[ ]{name}{_HELD_IN}{again}", said))


#: A sentence break, and the one after a label that closes the sentence before it ("Accepted. (... to be checked) Clause 9.7 is not found").
_SENTENCE_OR_LABEL = re.compile(_SENTENCE.pattern + r"|(?<=[ ]to[ ]be[ ]checked\))[ \t]++(?=[A-Z])")
#: "[S5] [S5]": one source named twice in a row.
_TWICE = re.compile(r"(\[S\d{1,3}\])(?:[ \t]{0,3}\1)+")


def proven_absent(answer: str, results: list[dict[str, Any]]) -> str:
    """The reply without the labels "clause not checked", "no source given", "position with no source" and "say where it was not found" on a sentence that says ONLY what this
    query's own clause check found: that this clause is not in this contract part, which the sentence names. A sentence with another number, or on another clause or part, keeps its label. The same source mark
    twice in a row stands once. No other word changes."""
    from .answer import QUERY_NO_SOURCE_LABEL, QUERY_POSITION_LABEL, split_outside_marks
    from .answer_sections import CLAUSE_NOT_CHECKED
    from .technical_query_second_look import BEFORE
    from .technical_query_unsupported import POSITION_LABEL

    absent = [(r["clause"], str(r["part"]).casefold(), r.get("revision")) for r in results or [] if r.get("state") == "not_found" and r.get("part")]
    lines = []
    for line in (answer or "").split("\n"):
        pieces, changed = split_outside_marks(_SENTENCE_OR_LABEL, line), False
        for n, piece in enumerate(pieces):
            labels = (QUERY_NO_SOURCE_LABEL, CLAUSE_NOT_CHECKED, BOUNDARY_LABEL, QUERY_POSITION_LABEL, POSITION_LABEL)
            if not any(label in piece for label in labels):
                continue
            bare = piece
            for label in labels:
                bare = bare.replace(f" {label}", "").replace(label, "")
            if BOUNDARY_LABEL in piece and re.search(r"\bexists?\b", bare, re.IGNORECASE):  # "does not exist" says more than a search can
                continue
            if any(_only_absent(bare.replace(BEFORE, "", 1), clause, part, revision) for clause, part, revision in absent):
                pieces[n], changed = bare, True
        lines.append(_TWICE.sub(r"\1", " ".join(pieces) if changed else line))
    return "\n".join(lines)
