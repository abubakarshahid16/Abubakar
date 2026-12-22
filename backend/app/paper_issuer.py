"""WHO ISSUED THE PAPER UNDER REVIEW, and is it a PART OF A CONTRACT: ONE decision (second reviewer's four faults, 2 Dec 2026).

CONTRACT PART (`contract_parts`, `contract_part`): the reason a paper is a part of a contract, else None. In this order:
  1. an engineer CONFIRMED its kind: "contract" is a contract part, any other confirmed kind is not (a person's choice decides);
  2. its recorded ROLE is a contract document; any other recorded role (a contractor submittal, a company standard, a specification,
     a supporting document, a CRS template) is not a contract part, whatever its name says;
  3. with no role: it was SPLIT from a contract file (`merged_pdf_parts.child_id`, the parent's role or stored kind is a contract);
  4. with no role: its stored kind is "contract" (the router keeps such a kind, `doc_router._keeps_contract`);
  5. with no role: its file name, its shown name or the top of its first page carries a contract-part LABEL (a schedule, an annexure
     or an exhibit; an attachment, appendix or annex joined to a schedule or to the words of a contract), read by the part names'
     own reader (`contract_part_names.contract_label`), never a second parser.
The review page header (`doc_router.of_documents`), the kind the review reads (`agent_review_kind.read_kind`, its plan and its
"named the paper" step) all read this one decision, so they say the same kind.

COMPANY-ISSUED (`company_issued`): a contract part, or a paper whose recorded role says the COMPANY issued it (a company standard or a
specification). Such a paper is not answered by a contractor: its comments are an internal "Contract gap for COMPANY" (`address`,
`contract_gap`: COMPANY is the name the CRS prints, from settings), never "Contractor to confirm", and no contractor copy is offered (`no_contractor_copy`). The general review's card,
its file and its screen read this one decision (`aim_review_view.build`), and so does the older general writer (`agent_general_crs`).

Words and ids only: the reason is a fixed sentence, never the label or any other document text. No
model, no socket, no write. Classification is not access control (rule 5): this says what a paper is, never who may read it.
"""

from __future__ import annotations

import contextlib
import re
import sqlite3

from .crs_ai_words import DEFAULT_COMPANY

CONTRACT_ROLE = "CONTRACT_DOCUMENT"
#: The recorded roles that say the COMPANY issued the paper.
COMPANY_ROLES = frozenset({CONTRACT_ROLE, "COMPANY_STANDARD", "SPECIFICATION"})
CONTRACT_KIND = "contract"

WHY_CONFIRMED = "an engineer confirmed it is a contract document"
WHY_ROLE = "its recorded role is a contract document"
WHY_SPLIT = "it was split from a contract file"
WHY_STORED = "its stored kind is a contract document"
WHY_LABEL = "its name or its first page carries the label of a contract part (a schedule, an annexure or an exhibit)"
WHY_COMPANY_ROLE = "its recorded role says the company issued it"


def company() -> str:
    """The company's name as the CRS prints it (`crs_export.default_company`: read from the operator's settings at call time, so the
    client's name lives in `.env` and never in code), else the app's own party word, "COMPANY"."""
    from .crs_export import default_company

    return (default_company() or "").strip() or DEFAULT_COMPANY


def contract_gap() -> str:
    """The head of every comment on a company-issued paper (the card's ask and the file's cell): internal, for the company."""
    return f"Contract gap for {company()}"


def basis_question() -> str:
    """How a Question is known on such a paper (`aim_review_card.basis_of` says "Question for the contractor" elsewhere)."""
    return f"Question for {company()}"


def no_contractor_copy() -> str:
    """The plain sentence that refuses a contractor copy of a company-issued paper (the button, the file, the sign-off); kept short, so
    the error helper's 200 characters never cut it."""
    return f"No contractor copy: {company()} issued this paper, so its comments are internal (a contract gap); there is no contractor."


def contractor_copy_refusal(conn, document_id: str) -> str | None:
    """THE gate of every contractor copy (built, issued, kept or served): `no_contractor_copy` when the COMPANY issued the paper, else
    None. It reads the paper's CURRENT role and kind (owner's rule: a company paper stays internal), so a copy issued before the paper
    counted as company-issued is refused from then on too."""
    return no_contractor_copy() if company_issued(conn, document_id) else None


def run_refusal(conn, review_run_id: str) -> str | None:
    """`contractor_copy_refusal` for the paper of a rule-review run (`review_runs.submittal_document_id`); None for an unknown run."""
    row = None
    with contextlib.suppress(sqlite3.OperationalError):
        row = conn.execute(
            "SELECT submittal_document_id FROM review_runs WHERE id = ?",
            (review_run_id,),
        ).fetchone()
    return (
        contractor_copy_refusal(conn, row["submittal_document_id"])
        if row is not None
        else None
    )


#: The ways an ask addresses the CONTRACTOR as the one who answers, each becoming "COMPANY to": at the start of a sentence, after ";"
#: or ":", inside an opening bracket, after a clause number ("5.3 Contractor to ..."), after "also" ("; also contractor to ..."):
#: "Contractor(s) to", "(we / please) ask the contractor(s) to", "the contractor(s) is / are requested / asked to". Only the forms of an
#: ASK: a sentence that DESCRIBES the contractor's obligation ("The Contractor shall provide the plan but no date is set", "is
#: required to") is the paper's subject and keeps its words, as does a contractor named inside a sentence.
_AUDIENCE = re.compile(
    r"(?P<at>(?:^|[.;:!?]\s+|\n\s*|\(\s*)(?:\d+(?:\.\d+)*\.?\s+)?(?:also\s+)?)"
    r"(?P<who>(?:please\s+)?(?:we\s+)?ask\s+the\s+contractors?\s+to"
    r"|the\s+contractors?\s+(?:is|are)\s+(?:requested|asked)\s+to|(?:the\s+)?contractors?\s+to)\b",
    re.IGNORECASE,
)


# ------------------------------------------------------------------ the contract-part decision


def _rows(conn, sql: str, ids: list[str]) -> list:
    out: list = []
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        with contextlib.suppress(
            sqlite3.OperationalError
        ):  # a copy made before the table existed holds nothing of it
            out += conn.execute(
                sql.format(marks=",".join("?" * len(chunk))), chunk
            ).fetchall()
    return out


def _first_pages(conn, ids: list[str]) -> dict[str, list[tuple[int, str]]]:
    """The text of pages 1 and 2 of each paper, the recognised text where the page has none (`page_ocr`)."""
    out: dict[str, list[tuple[int, str]]] = {}
    for r in _rows(conn, "SELECT document_id, page_no, text FROM pages WHERE page_no <= 2 AND document_id IN ({marks})"
                   " ORDER BY document_id, page_no", ids):  # fmt: skip
        out.setdefault(r["document_id"], []).append(
            (int(r["page_no"]), r["text"] or "")
        )
    blank = [(d, n) for d, pages in out.items() for n, t in pages if not t.strip()]
    if blank:
        ocr = {(r["document_id"], int(r["page_no"])): r["text"] or "" for r in _rows(
            conn, "SELECT document_id, page_no, text FROM page_ocr WHERE page_no <= 2 AND document_id IN ({marks})",
            sorted({d for d, _n in blank}))}  # fmt: skip
        for d, pages in out.items():
            out[d] = [(n, t if t.strip() else ocr.get((d, n), "")) for n, t in pages]
    return out


#: Every fact the decision reads of a paper, in one query (a paper split twice has a row per parent).
_FACTS_SQL = (
    "SELECT d.id, d.filename, d.display_name, c.document_role AS role, k.kind, k.state,"
    " pc.document_role AS parent_role, pk.kind AS parent_kind FROM documents d"
    " LEFT JOIN document_classification c ON c.document_id = d.id"
    " LEFT JOIN document_kinds k ON k.document_id = d.id"
    " LEFT JOIN merged_pdf_parts p ON p.child_id = d.id"
    " LEFT JOIN document_classification pc ON pc.document_id = p.parent_id"
    " LEFT JOIN document_kinds pk ON pk.document_id = p.parent_id WHERE d.id IN ({marks})"
)


def contract_parts(conn, document_ids) -> dict[str, str]:
    """{document id: why it is a part of a contract} for each given paper that is one (the module says the order). Reads only."""
    from . import contract_part_names

    ids = [str(i) for i in dict.fromkeys(document_ids or ()) if i]
    if not ids:
        return {}
    # ONE batched read per 500 papers (a list of documents costs a fixed number of queries): the paper's role, kind and names, and the
    # role and kind of any contract file it was split from
    role: dict[str, str | None] = {}
    kinds: dict[str, tuple[str, str | None]] = {}
    names: dict[str, tuple] = {}
    split: set[str] = set()
    for r in _rows(conn, _FACTS_SQL, ids):
        role[r["id"]], names[r["id"]] = r["role"], (r["filename"], r["display_name"])
        kinds[r["id"]] = (str(r["kind"] or "").strip().lower(), r["state"])
        if (
            r["parent_role"] == CONTRACT_ROLE
            or str(r["parent_kind"] or "").strip().lower() == CONTRACT_KIND
        ):
            split.add(r["id"])
    out: dict[str, str] = {}
    open_ids = []
    for i in ids:
        kind, state = kinds.get(i, ("", None))
        if state == "confirmed":
            if kind == CONTRACT_KIND:
                out[i] = WHY_CONFIRMED
            continue  # a person's choice decides, either way
        if role.get(i) == CONTRACT_ROLE:
            out[i] = WHY_ROLE
        elif not role.get(i):
            open_ids.append(i)
    rest = []
    for i in open_ids:
        if i in split:
            out[i] = WHY_SPLIT
        elif kinds.get(i, ("", None))[0] == CONTRACT_KIND:
            out[i] = WHY_STORED
        else:
            label = contract_part_names.contract_label(names.get(i, ()), ())
            if label:
                out[i] = WHY_LABEL
            else:
                rest.append(i)
    pages = _first_pages(conn, rest) if rest else {}
    for i in rest:
        label = contract_part_names.contract_label((), pages.get(i, []))
        if label:
            out[i] = WHY_LABEL
    return out


def contract_part(conn, document_id: str) -> str | None:
    """Why this paper is a part of a contract, or None (`contract_parts` for one paper)."""
    return contract_parts(conn, [document_id]).get(str(document_id))


def named_kind(conn, paper_id, ident: dict) -> dict:
    """The general review's "named the paper" answer (`aim_review.steps.s1_identify`) with a PART OF A CONTRACT named "contract",
    whatever kind the AI named: the page header and the plan read the same decision, so the three say the same kind. Any other paper
    keeps the AI's kind, unchanged."""
    if (
        conn is None
        or ident.get("kind") == CONTRACT_KIND
        or not contract_part(conn, str(paper_id))
    ):  # no database: unchanged
        return ident
    return {**ident, "kind": CONTRACT_KIND}


def company_issued(conn, document_id: str) -> str | None:
    """Why the COMPANY issued this paper (a contract part, or a company role), or None: a contractor's paper or one nobody can tell."""
    why = contract_part(conn, document_id)
    if why:
        return why
    row = None
    with contextlib.suppress(sqlite3.OperationalError):
        row = conn.execute(
            "SELECT document_role FROM document_classification WHERE document_id = ?",
            (str(document_id),),
        ).fetchone()
    return (
        WHY_COMPANY_ROLE
        if row is not None and row["document_role"] in COMPANY_ROLES
        else None
    )


# ------------------------------------------------------------------ the company's wording


def _reworded(text: str) -> str:
    who = company()
    return _AUDIENCE.sub(lambda m: f"{m.group('at')}{who} to", text)


def address(text: str) -> str:
    """The words of one comment on a company-issued paper: every ask that addresses the contractor at the start of a sentence becomes
    "COMPANY to ...". A quotation keeps its own words (only the text OUTSIDE quotation marks is reworded; when the marks do not pair,
    nothing is reworded: `aim_review_quotes._quoted_spans`)."""
    from .aim_review_quotes import _quoted_spans

    text = str(text or "")
    spans = _quoted_spans(text)
    if spans is None:
        return text
    out, at = [], 0
    for start, end in [*spans, (len(text), len(text))]:
        out += [_reworded(text[at:start]), text[start:end]]
        at = end
    return "".join(out)


def headed(ask: str) -> str:
    """The ask of a comment on a company-issued paper: "Contract gap for COMPANY: <the ask, reworded>" (said once)."""
    body = address(ask).strip()
    head = contract_gap()
    if body.startswith(head):
        return body
    return f"{head}: {body}" if body else head


__all__ = [
    "address",
    "basis_question",
    "company",
    "company_issued",
    "contract_gap",
    "contract_part",
    "contract_parts",
    "headed",
    "no_contractor_copy",
]
