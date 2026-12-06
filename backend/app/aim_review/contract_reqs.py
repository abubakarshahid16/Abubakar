"""CONTRACT REQUIREMENTS OF A CONTRACTOR PAPER (owner's goal 1, 6 Dec 2026: every engineering document is reviewed against BOTH the
held standards AND the project contract and specifications; restrictions inventory row 1).

Until now the general review's rule books were standards only (`library.is_rule_book`: a company standard by role, or an unroled public
standard), and a held contract part was read only for a CONTRACT paper, as context (`references`, `contract_package`): a contractor's
datasheet, procedure, drawing or calculation was never checked against the contract or the job specification it is supplied under.

WHICH PARTS APPLY (`applicable` at plan time, `with_items` at run time; library records and code only: no model, no shared words). Only
for a CONTRACTOR paper (`contractor_paper`: not a contract by role or by the code's own kind decision, not a company standard or a
specification by role; those keep their own route). A source is a held document whose RECORDED role is a contract document or a
specification (`ROLES`), never the paper, never a merged file that was split (its parts are the sources):
  1. CITED (`WHY_CITED`): the paper cites it: its recorded number or identifier stands in the paper's text as a whole token, a citation
     of the paper resolves to it (`library.resolve`), or it is a Schedule the paper names that one held part of the paper's recorded
     project is (`references.resolve`);
  2. TAG (`WHY_TAG`): its text names one of the paper's RECORDED equipment tags (an identifier with a letter and a digit, at least
     TAG_MIN letters and digits) as a whole token, and it is not recorded under another project than the paper's (a tag repeats
     across projects);
  3. TYPE (`WHY_TYPE`): it is in the CONTRACT PACKAGE of a part found by 1 or 2, or of the paper's recorded project
     (`contract_package._package_ids`: the same merged file, the same recorded project); it is TECHNICAL by its own title and headings
     (`contract_subject`), and its first page names the paper's equipment type by the app's own vocabulary
     (`book_names.first_page_types`);
  4. SUBJECT (`WHY_SUBJECT`, owner's correction C.4 of 6 Dec 2026, `contract_by_subject`): of the parts the person may read and not
     recorded under another project, those that STATE REQUIREMENTS about the paper's equipment type (every page looked through by
     code; no citation, tag or recorded package needed; never shared words). Its type is the REVIEW'S OWN reading only: none, and
     nothing is looked for by subject, said in the plan and the run (`Found.subject_note`).
Route 3's type is the review's own, else the one its first page names (`first_type`, as before C.4).
ACCESS FIRST (CLAUDE.md rule 5), at plan time and at run time: routes 2 and 3 read text, so they look only at the parts the person may
read (the run: only the parts on its stored list, inside the starter's access); a cited part or a package part outside that is counted,
never named, and nothing of it is read. A blocked part is counted.
HOW MANY (`kept`, every cut said: "N of the M contract parts that apply are read"): on the Claude API and the local model at most
MAX_PARTS, a stated cap; on the connected Claude app (MCP, USD 0) every part that applies, in order, while their text stays within
the lane's own sizes (`mcp_sizes`: "material", each part at most "text_book"; "contract_parts" is only a guard). The plan knows its
lane from its own AI review part (`review_engine_general.on_mcp`), the run from `mcp_sizes.on`.

THE RUN (`with_items`). The applicable parts that are on the run's stored list (`allowed_books`: the list shown before the start) become a
requirement source of THIS run: each part's pages (those naming the paper's tag or equipment type first, within the budget of a book read
by its pages, `material`) are read by the checklist step's own task ("aim_checklist", type facts only, never the paper:
`checklist.NoPaper`); every item's rule quote is verified on the part's page by code (`checklist.check_rule_quote`, the check a standard's
item passes) and an item whose quote is not found is left out and counted; the items are then judged with the checklist's (the judge,
the second reader, code's number comparison: Pass or Fail only when code compared a value; the checklist's attack step is not run on
them, the quote check and the second reader are their challenge). They are never saved in the type's
checklist: a contract belongs to one project. A part the paper cites that is not on the list is never sent or read and is
counted (a package part outside the list is not read, so it is not counted) (`NOT_ON_LIST`); a part the send gate refuses is not sent and is said; any failure of this step is recorded and never stops the
review (only a stop of the whole run, the run cap or a closed gate, stops it). Each
call declares the parts it carries (`claude_approved.carrying`), so the gate that stops a contract without consent stops it here too.

THE LABEL. A line from such an item carries the source "contract requirement" (`SOURCE`, `source_of`), the standard "Contract
requirement: <part>, page N" (the page its quote was found on) and the clause; the run's record ("Parts of the contract read") says
what was read of each part. Nothing here writes, logs document text or opens a socket.
The way back: CONTRACT_REQUIREMENTS_ENABLED=false (nothing listed, nothing read: every review exactly as before).
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

from app.config import settings

from . import CONTRACT_REQUIREMENT as SOURCE
from . import contract_by_subject as BS
from . import faults

log = logging.getLogger(__name__)

#: The recorded roles of a requirement source.
ROLES = ("CONTRACT_DOCUMENT", "SPECIFICATION")
#: The recorded roles of a paper the COMPANY issued: never reviewed against its own contract here.
COMPANY_ROLES = frozenset({"CONTRACT_DOCUMENT", "COMPANY_STANDARD", "SPECIFICATION"})
KIND_WORDS = "contract requirement"
WHY_CITED = "contract requirement: cited by the paper"
WHY_TAG = "contract requirement: names this paper's equipment tag"
WHY_TYPE = (
    "contract requirement: same contract package, about this paper's equipment type"
)
WHY_SUBJECT = BS.WHY_SUBJECT
WHYS = (WHY_CITED, WHY_TAG, WHY_TYPE, WHY_SUBJECT)
#: The stated cap of the Claude API and the local model (the connected Claude app: `kept`).
MAX_PARTS = 6
#: A recorded tag is matched only when it has a letter, a digit and at least this many letters and digits.
TAG_MIN = 5
#: The ids of this run's contract items ("CR001"): a line is labelled by its item, never by its words.
_ITEM_ID = re.compile(r"^CR\d{3}$")
STEP = "aim_checklist"  # the checklist step's own task, answer shape and caps
FAULT = "aim_contract_requirements"
#: The counts' boundary (every count states whose documents it counts).
BOUNDARY = "of the contract parts that apply to this paper"
HIDDEN_WORDS = "contract part(s) cited by this paper that you may not read"
CUT_REASON = f"not listed: at most {MAX_PARTS} contract parts are read for one paper on the Claude API or the local model"
LANE_CUT_REASON = "not listed: past what the connected Claude app reads in one review"
#: Parts the paper cites that were not on the run's list (not listed, or not readable by the person who started it): counted only.
NOT_ON_LIST = (
    "{n} more contract part(s) cited by this paper were not on the list shown before the start "
    "(or you may not read them): nothing of them was sent or checked."
)
STEP_FAILED = "the step that checks them failed: this paper was reviewed against the standards only"
#: Statuses of the run's record (the words of `references`).
READ, READ_IN_PART, NOT_SENT, FAILED = "read", "read in part", "not sent", "failed"
NOT_LOOKED = "not looked for"
#: Said in the run's record when the type the run reads is not the one the plan read: the plan's list was made for the other type.
TYPE_CHANGED = (
    "the equipment type read now differs from the plan's; contract parts for it were not on the list you saw. "
    "Review again to include them."
)


def on() -> bool:
    """The way-back switch (CONTRACT_REQUIREMENTS_ENABLED, default on)."""
    return bool(getattr(settings, "contract_requirements_enabled", True))


def contractor_paper(conn, paper_id: str) -> bool:
    """A paper a contractor answers for: not company-issued by its recorded role, and not a contract by the code's own decision
    (`claude_auto_approve.is_contract_paper`; an unreadable decision counts as a contract: the safe side, nothing is added)."""
    from app import claude_auto_approve

    row = conn.execute(
        "SELECT document_role FROM document_classification WHERE document_id = ?",
        (str(paper_id),),
    ).fetchone()
    if row is not None and (row[0] or "") in COMPANY_ROLES:
        return False
    return not claude_auto_approve.is_contract_paper(str(paper_id))


def source_of(line: dict) -> str:
    """The line's source as stored and shown: "contract requirement" for a line of this run's contract items, else its own."""
    from .steps import HELD

    said = str(line.get("source") or "")
    item = str(line.get("item_id") or "")
    return SOURCE if said == HELD and _ITEM_ID.match(item) else said


# ------------------------------------------------------------------ which parts apply


@dataclass(frozen=True)
class Found:
    parts: list[tuple[str, str]] = field(default_factory=list)  # (doc id, why)
    hidden: int = 0  # parts the paper cites that the person may not read
    blocked: int = 0  # readable applicable parts that are blocked
    cut: int = 0  # readable applicable parts past the lane's size (`kept`)
    block_unreadable: bool = False  # the block list could not be read: nothing used
    lane: bool = False  # sized for the connected Claude app (MCP)
    #: why nothing was looked for by subject, or that the look-through failed (`contract_by_subject`: NO_TYPE, NO_SPELLING,
    #: SCAN_FAILED); the other routes stand
    subject_note: str = ""

    def cut_reason(self) -> str:
        return cut_reason(self.lane, len(self.parts), len(self.parts) + self.cut)


def cut_reason(lane: bool, kept_n: int, of: int) -> str:
    """Every cut said with its numbers: "N of the M contract parts that apply are read", and why."""
    return f"{LANE_CUT_REASON if lane else CUT_REASON} ({kept_n} of the {of} contract parts that apply are read)"


def _chars(conn, doc_id: str) -> int:
    """A part's text as the run reads it (`_pick`, through `agent_review_standards.read_book`: the page text, else the recognised
    text of a scanned page), so a scanned part is sized by what will be read, never kept and then cut to nothing."""
    from app import agent_review_standards

    return sum(
        len(t or "")
        for t in agent_review_standards.read_book(conn, str(doc_id)).pages.values()
    )


def kept(conn, order: list, lane: bool) -> tuple[list, int]:
    """(the parts read, how many are cut): MAX_PARTS off the MCP lane; on it every part in order while their text (each at most the
    lane's "text_book" size, what `_pick` reads of it) stays within the lane's "material" size, the "contract_parts" guard at most."""
    from . import mcp_sizes
    from .material import TEXT_BOOK_BUDGET

    most = mcp_sizes.size(MAX_PARTS, "contract_parts", lane)
    if not lane:
        return list(order[:most]), max(0, len(order) - most)
    budget = mcp_sizes.size(0, "material", lane)
    per = mcp_sizes.size(TEXT_BOOK_BUDGET, "text_book", lane)
    out, used = [], 0
    for d, w in order:
        need = min(_chars(conn, d), per)
        if len(out) >= most or used + need > budget:
            break
        out.append((d, w))
        used += need
    return out, len(order) - len(out)


def _sources(conn, paper_id: str) -> list[dict]:
    from . import library as L

    lib = L.library(conn, exclude=frozenset({str(paper_id)}))
    return [e for e in lib if (e.get("document_role") or "") in ROLES]


def _pages_of(conn, doc_id: str) -> dict[int, str]:
    from app import agent_review_standards

    return dict(agent_review_standards.read_book(conn, str(doc_id)).pages)


def _token_in(token: str, text: str) -> bool:
    """`token` stands in `text` as a whole token, case ignored, its parts apart by spaces, hyphens, dots, slashes, underscores or
    nothing."""
    parts = re.findall(r"[A-Za-z0-9]+", token or "")
    if not parts:
        return False
    pat = r"(?<![A-Za-z0-9])" + r"[\s\-_./]*".join(map(re.escape, parts))
    return re.search(pat + r"(?![A-Za-z0-9])", text or "", re.IGNORECASE) is not None


def tags_of(conn, paper_id: str) -> list[str]:
    """The paper's RECORDED equipment tags (`document_classification.equipment_tags`, a JSON list) that can identify an item."""
    row = conn.execute(
        "SELECT equipment_tags FROM document_classification WHERE document_id = ?",
        (str(paper_id),),
    ).fetchone()
    raw = str((row[0] if row else "") or "")
    try:
        got = json.loads(raw) if raw.strip() else []
    except ValueError:
        got = re.split(r"[,;]", raw)
    out = []
    for t in got if isinstance(got, list) else []:
        bare = re.sub(r"[^A-Za-z0-9]", "", str(t))
        ok = (
            len(bare) >= TAG_MIN
            and re.search(r"\d", bare)
            and re.search(r"[A-Za-z]", bare)
        )
        if ok and str(t).strip() not in out:
            out.append(str(t).strip())
    return out


def _cited(conn, paper_id: str, pages: dict[int, str], lib: list[dict]) -> list[str]:
    """The sources the paper cites (records and the paper's own text, by code)."""
    from app import standard_ids

    from . import library as L
    from . import references as R
    from .citations import _number_in

    text = "\n".join(t for _n, t in sorted(pages.items()))
    out = [e["id"] for e in lib if _number_in(str(L.identifier_of(e) or ""), text)]
    for name in standard_ids.cited_standards(text):
        hit = L.resolve(lib, name)
        out += [hit["id"]] if hit else []
    ids = {e["id"] for e in lib}
    out += [
        r.doc_id for r in R.resolve(conn, str(paper_id), pages).refs if r.doc_id in ids
    ]
    return list(dict.fromkeys(out))


def _same_project(conn, paper_id: str, ids: list[str]) -> list[str]:
    """Of `ids`, those not recorded under ANOTHER project than the paper's (a tag repeats across projects: a part of another
    recorded project is never this paper's contract). With no project recorded on either side, the tag alone links."""
    from . import references as R

    mine = R.project_of(conn, str(paper_id))
    if mine is None:
        return list(ids)
    return [d for d in ids if R.project_of(conn, d) in (None, mine)]


def _naming_tag(conn, ids: list[str], tags: list[str]) -> list[str]:
    return [
        d
        for d in ids
        if any(_token_in(t, "\n".join(_pages_of(conn, d).values())) for t in tags)
    ]


def _package(conn, paper_id: str, seeds: list[str], ids: set[str]) -> list[str]:
    """The contract package(s) of the seeds and of the paper's recorded project, within the sources."""
    from . import contract_package as CP
    from . import references as R

    out: list[str] = []
    for s in seeds:
        out += CP._package_ids(conn, s)
    mine = R.project_of(conn, str(paper_id))
    if mine is not None:
        out += [d for d in sorted(ids) if R.project_of(conn, d) == mine]
    return [d for d in dict.fromkeys(out) if d in ids]


def first_type(conn, paper_id: str) -> str | None:
    from . import book_names as BN

    return next(iter(BN.first_page_types(conn, str(paper_id))), None)


def _about_type(conn, ids: list[str], type_id: str | None) -> list[str]:
    """Of `ids`, the TECHNICAL parts whose first page names the equipment type (or a type it applies as)."""
    from . import book_names as BN
    from . import library as L

    types, _family = L.type_set(type_id)
    if not types:
        return []

    return [
        d
        for d in ids
        if set(BN.first_page_types(conn, d)) & types and BS.technical(conn, d)
    ]


def ordered(conn, paper_id: str, readable, type_id: str | None, pages=None, said=None):
    """([(doc id, why)] every applicable source the person may read, in order: cited, tag, type, subject; uncapped), and the count
    of the sources the paper CITES that are outside `readable` (never read, never named). A search by subject that fails is said in
    `said` (a list: no type, no spelling, or a failed look-through), and the other routes stand."""
    lib = _sources(conn, paper_id)
    if not lib:
        return [], 0
    ids = {e["id"] for e in lib}
    readable = {str(r) for r in readable or ()}
    pages = _pages_of(conn, paper_id) if pages is None else pages
    cited = _cited(conn, paper_id, pages, lib)
    tags = tags_of(conn, paper_id)
    mine = [e["id"] for e in lib if e["id"] in readable]
    tagged = (
        _naming_tag(conn, _same_project(conn, paper_id, mine), tags) if tags else []
    )
    package = _package(conn, paper_id, [*cited, *tagged], ids)
    typed = _about_type(
        conn,
        [d for d in package if d in readable],
        type_id or first_type(conn, paper_id),
    )
    # 4. SUBJECT: the readable parts not yet found and not recorded under another project, looked through for requirements about
    # the REVIEW'S OWN type (never a guessed one)
    before = {*cited, *tagged, *typed}
    rest = [d for d in _same_project(conn, paper_id, mine) if d not in before]
    try:
        by = BS.found(conn, rest, type_id)
    except Exception as exc:  # noqa: BLE001 - said; the parts of the other routes still apply
        log.info(
            "contract parts by subject not looked through (%s)", type(exc).__name__
        )
        by = BS.Subject(note=BS.SCAN_FAILED)
    subject = by.parts
    if by.note and said is not None:
        said.append(by.note)
    order = (
        [(d, WHY_CITED) for d in cited]
        + [(d, WHY_TAG) for d in tagged]
        + [(d, WHY_TYPE) for d in typed]
        + [(d, WHY_SUBJECT) for d in subject]
    )
    seen: set[str] = set()
    order = [
        (d, w) for d, w in order if d in readable and not (d in seen or seen.add(d))
    ]
    # only CITED parts are counted: a package part outside `readable` is never read, so whether it applies is not known
    return order, len({d for d in cited if d not in readable})


def applicable(
    conn,
    paper_id: str,
    allowed,
    type_id: str | None = None,
    pages=None,
    lane: bool = False,
) -> Found:
    """PLAN TIME: the contract parts that apply to this paper and that the person may read (`allowed`), as many as the run's lane
    reads (`kept`; `lane`: the connected Claude app answers), with the counts of the rest. Nothing with the switch off or for a
    paper that is not a contractor's."""
    from . import contract_package as CP

    if not on() or not contractor_paper(conn, paper_id):
        return Found(lane=lane)
    said: list[str] = []
    order, hidden = ordered(conn, paper_id, allowed, type_id, pages, said)
    note = said[0] if said else ""
    blocked = CP._blocked(conn, [d for d, _w in order])
    if blocked is None:
        return Found(hidden=hidden, block_unreadable=bool(order), lane=lane, subject_note=note)  # fmt: skip
    usable = [(d, w) for d, w in order if d not in blocked]
    parts, cut = kept(conn, usable, lane)
    return Found(parts, hidden, len(order) - len(usable), cut, lane=lane, subject_note=note)  # fmt: skip


def local_ids(conn, paper_id: str, scope, type_id: str | None) -> frozenset[str]:
    """The parts a LOCAL run may read (nothing leaves this computer): the ones the plan would list, inside `scope`."""
    try:
        return frozenset(
            d for d, _w in applicable(conn, paper_id, scope, type_id).parts
        )
    except Exception as exc:  # noqa: BLE001 - a local run then reads no contract part, and starts
        log.info(
            "contract requirements not resolved for a local run (%s)",
            type(exc).__name__,
        )
        return frozenset()


# ------------------------------------------------------------------ the run: the parts as a requirement source


def _name(conn, doc_id: str) -> str:
    """The part's own identifier (its recorded number, else the identifier its file name records, else its file name)."""
    from . import library as L

    row = conn.execute(
        "SELECT d.id AS id, d.filename AS filename, c.document_number AS document_number FROM documents d"
        " LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id = ?",
        (str(doc_id),),
    ).fetchone()
    return str(L.identifier_of(dict(row)) if row else doc_id)


class _Picked:
    """The run's book text with each part's pages chosen (`_pick`): what the checklist step reads of a part."""

    def __init__(self, text, chosen: dict[str, dict[int, str]]) -> None:
        self.text, self.chosen = text, chosen

    def pages(self, doc: str) -> dict[int, str]:
        return self.chosen[doc] if doc in self.chosen else self.text.pages(doc)


def _pick(text, doc_id: str, tags: list[str], types: set[str]) -> dict[int, str]:
    """A part's pages within the budget of a book read by its pages: all of them when they fit; else the pages that name the paper's
    tag or equipment type (and the page after each, where a clause runs on) first, then the rest in order."""
    from app import subject_scope

    from . import library as L
    from .material import TEXT_BOOK_BUDGET
    from .mcp_sizes import size

    # the same size `material` reads a book by its pages with (the MCP lane's own on that lane)
    budget = size(TEXT_BOOK_BUDGET, "text_book")
    pages = text.pages(doc_id)
    if sum(len(t) for t in pages.values()) <= budget:
        return pages
    named = subject_scope.vocabulary().equipment_in

    def names(t: str) -> bool:
        return any(_token_in(g, t) for g in tags) or any(
            L.type_id_of(n) in types for n in named(t)
        )

    near = sorted(
        {q for p, t in pages.items() if names(t) for q in (p, p + 1) if q in pages}
    )
    chosen, used = {}, 0
    for p in [*near, *sorted(pages)]:
        if p not in chosen and used + len(pages[p]) <= budget:
            chosen[p], used = pages[p], used + len(pages[p])
    return chosen


def _row(
    conn,
    doc_id: str,
    status: str,
    reason: str,
    items: int = 0,
    read=None,
    held=None,
    why: str = "",
) -> dict:
    """One part's row of the run's record, with the route it was found by (`why`), whatever became of it."""
    return {"id": doc_id, "part": _name(conn, doc_id), "why": why, "status": status, "reason": reason,
            "questions": items, "settled": None, "pages_read": read, "pages_held": held, "kind": KIND_WORDS}  # fmt: skip


def _keep(state, record: list[dict], ids) -> None:
    """The run's record of the parts (its `references`, shown as the parts of the contract read) and their ids (not rule books)."""
    state.references = [*state.references, *record]
    state.reference_ids = set(state.reference_ids) | set(ids)


def with_items(
    conn, state, mdl, ident: dict, checklist: dict, allowed_books, text, lead: str
) -> dict:
    """The run's checklist with the contract items of the applicable parts on the run's list (never saved; the type's checklist is
    unchanged). Raises only a StepFailed that stops the run (the run cap, a closed gate): any other failure is recorded in the run
    (`faults`, and one row of its record) and the review goes on against the standards with its checklist unchanged."""
    from .engine import StepFailed

    # the parts a call may have carried: on a failure they are still the run's contract parts, never "rules of this kind"
    tried: set[str] = set()
    try:
        return _with_items(
            conn,
            state,
            mdl,
            ident,
            checklist,
            frozenset(allowed_books),
            text,
            lead,
            tried,
        )
    except StepFailed as exc:
        if exc.stops_run:
            raise
        faults.record(FAULT, "the contract requirements", str(exc).split(":", 1)[-1].strip())  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - a fault of this step never stops the review: said, standards only
        faults.record(FAULT, "the contract requirements", exc)
    _keep(
        state,
        [
            {
                "part": "This paper's contract parts",
                "status": FAILED,
                "reason": STEP_FAILED,
            }
        ],
        tried,
    )
    return checklist


def _with_items(
    conn,
    state,
    mdl,
    ident: dict,
    checklist: dict,
    allowed_books,
    text,
    lead: str,
    tried,
) -> dict:
    from .engine import gate_checker

    if not on() or not contractor_paper(conn, state.paper_id):
        return checklist
    # ACCESS FIRST at run time too: only the parts on the run's list (shown before the start, inside the starter's access) are read;
    # a part the paper cites that is not on it is only counted
    from . import mcp_sizes

    said: list[str] = []
    order, hidden = ordered(
        conn, state.paper_id, allowed_books, ident.get("equipment_type"), None, said
    )
    lane = mcp_sizes.on()
    (listed, cut), record = kept(conn, order, lane), []
    if hidden:
        record.append({"part": f"{hidden} more contract part(s)", "status": NOT_SENT, "reason": NOT_ON_LIST.format(n=hidden)})  # fmt: skip
    if cut:
        record.append({"part": f"{cut} more contract part(s)", "status": NOT_SENT,
                       "reason": cut_reason(lane, len(listed), len(order))})  # fmt: skip
    if said:
        record.append({"part": "Contract parts by subject", "why": WHY_SUBJECT, "reason": said[0],
                       "status": FAILED if said[0] == BS.SCAN_FAILED else NOT_LOOKED})  # fmt: skip
    if _type_changed(conn, state.paper_id, allowed_books, ident.get("equipment_type")):
        record.append({"part": "Contract parts by subject", "why": WHY_SUBJECT, "reason": TYPE_CHANGED, "status": NOT_SENT})  # fmt: skip
    gate_ok, parts = gate_checker(), []
    for d, w in listed:
        code = gate_ok(d)
        if code:
            record.append(
                _row(conn, d, NOT_SENT, f"the send gate refused it ({code})", why=w)
            )
        else:
            parts.append((d, w))
    if not parts:
        _keep(state, record, ())
        return checklist
    tried.update(d for d, _w in parts)
    made = _items(conn, state, mdl, ident, parts, text, lead)
    return _joined(conn, state, checklist, parts, made, record, text)


def _type_changed(conn, paper_id: str, allowed_books, run_type: str | None) -> bool:
    """Does the run read another equipment type than the plan did (the stored reading `library.candidates` lists by)? An unreadable
    stored reading is no change (nothing is said that is not known)."""
    from . import library as L

    if not run_type:
        return False
    try:
        plan_type = L.stored_reading(conn, paper_id, frozenset(allowed_books))[1]
    except Exception as exc:  # noqa: BLE001 - not known: nothing said
        log.info(
            "contract parts: the plan's stored type could not be read (%s)",
            type(exc).__name__,
        )
        return False
    return bool(plan_type) and plan_type != run_type


def _items(conn, state, mdl, ident: dict, parts, text, lead: str):
    """(the verified items of the parts, {part: pages offered}, {part: items left out}) by the checklist step's own task, on type
    facts only."""
    from . import checklist as CL
    from . import library as L
    from .material import _batches, material

    books = [{"alias": f"P{n:02d}", "book": d, "identifier": f"contract requirement: {_name(conn, d)}", "committee": "", "why": w,
              "chosen_subjects": "all", "required": True} for n, (d, w) in enumerate(parts, 1)]  # fmt: skip
    sel = {"books": books, "_pool": [], "not_held": []}
    types, _family = L.type_set(ident.get("equipment_type"))
    tags = tags_of(conn, state.paper_id)
    rows, stats = material(
        sel, _Picked(text, {d: _pick(text, d, tags, types) for d, _w in parts})
    )
    offered = {
        b["book"]: s.get("pages_offered", 0) for b, s in zip(books, stats, strict=True)
    }
    alias_to_book = {b["alias"]: b["book"] for b in books}
    guarded, typed, got, dropped = (
        CL.NoPaper(mdl, conn, state.paper_id),
        CL.type_identity(ident),
        [],
        {},
    )
    for batch in _batches(rows) if rows else []:
        for out, _rows in CL._answers(
            guarded, typed, sel, batch, False, set(alias_to_book.values()), lead
        ):
            for it in CL._items_of(out):
                if it["source"] != CL.HELD:
                    continue  # a contract part's item rests on its clause; knowledge stays the standards' checklist's
                if CL.check_rule_quote(text, it, alias_to_book):
                    got.append(it)
                else:
                    book = alias_to_book.get(str(it.get("book") or ""), "")
                    dropped[book] = dropped.get(book, 0) + 1
    return got, offered, dropped


def _joined(
    conn, state, checklist: dict, parts, made, record: list[dict], text
) -> dict:
    """The run's checklist: its own books and items, then the contract parts (one alias per part and page, so a line names the page
    its rule was found on) and their items "CR001".. . A part's book entry has no "book" key: it is no rule book of the checklist."""
    items, offered, dropped = made
    why = dict(parts)
    names = {d: _name(conn, d) for d in why}
    books: dict[str, dict] = {}
    mine = []
    for n, it in enumerate(items, 1):
        d, page = str(it["book_id"]), it.get("page")
        alias = f"{it['book']}p{page}"
        books.setdefault(alias, {"alias": alias, "identifier": f"Contract requirement: {names[d]}, page {page}", "why": why[d],
                                 "contract": True})  # fmt: skip
        # the part's own name too: a viewer who may not open the part sees neither it in the standard nor in the AI's words
        named = [
            {"id": d, "name": names[d]},
            {"id": d, "name": books[alias]["identifier"]},
        ]
        mine.append({**it, "id": f"CR{n:03d}", "book": alias, "named_books": named})
    for d in why:
        held = len(text.pages(d))
        made = sum(1 for it in mine if it["book_id"] == d)
        said = f"{made} requirement(s) of it were checked on this paper"
        said += (
            f"; {dropped[d]} left out: the quote was not found on the part's page"
            if dropped.get(d)
            else ""
        )
        status = READ if offered.get(d, 0) >= held else READ_IN_PART
        if status == READ_IN_PART:
            said += f"; {offered.get(d, 0)} of its {held} pages were read (those naming this paper's equipment first)"
        record.append(
            _row(conn, d, status, said, made, offered.get(d, 0), held, why[d])
        )
    _keep(state, record, why)
    if not mine:
        return checklist
    return {
        **checklist,
        "books": [*(checklist.get("books") or []), *books.values()],
        "items": [*(checklist.get("items") or []), *mine],
    }
