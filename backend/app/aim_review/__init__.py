"""THE GENERAL REVIEW: one method behind the ONE Review button, for every kind of paper (owner order, 18 Nov 2026).

S1 identify the paper -> the checklist of its TYPE (saved, else S2 choose books among the listed ones + S3 write the checklist
from those books' clauses only, no paper + the attack by a stronger model, then saved) -> S4 judge the paper against it in
batches of 8, by page windows for a long paper. Code verifies every quote and makes every number and unit comparison; a value the
vendor left open is a Question; an item not from a held standard is never Met or Not met.

Consent (CLAUDE.md rule 1): the books are fixed BEFORE the start. `candidates` (plan time: no model, no socket, no write) says
which books the review may use; the run takes `allowed_books` (the list shown, minus the paper) and its catalog holds only those;
a book the paper's type wants that is not on the list is never sent and is counted (`Result.unlisted_books`). Every Claude call
goes `claude_approved.carrying(ids)` -> `claude_spend.metered(step=..)` -> `reader_transport.transport()`, inside
`claude_spend.for_run(run_id)` and `claude_approved.reviewing(run_id)` (`engine.ClaudeModel`).

General only (CLAUDE.md rule 13): nothing here names an equipment type, a standard, a paper or a layout.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

METHOD_VERSION = "aim-1"
LABELS = ("Met", "Not met", "Question", "Does not apply", "AI opinion")
SENDABLE = ("Not met", "Question", "AI opinion")

#: The reasons a rule book is on the plan's list (`Candidates.books[*]["why"]`). One home: `library` reads them from here.
WHY_CITED = "cited by the paper"
WHY_GOVERNS = "governs the equipment type"
WHY_METHOD = "method book of this kind"
WHY_RULES = "rules of this kind"
WHY_LAST = "applied in the last review of this paper"
WHY_SAVED = "in the saved checklist"
WHY_SERVICE = "required by the paper's service"  # update 13 (`service_books`)
#: A FIRST review has no stored equipment type yet (1 Dec 2026: a planted valve copy was listed 17 unrelated "rules of this kind"
#: books and none of its governing books). The books governing an equipment type that the paper's first page names, by the app's
#: own vocabulary (no model), are listed so that the run can use them once it has named the type.
WHY_MAY_GOVERN = "may govern: the paper's first page names this equipment"
WHYS = (
    WHY_CITED,
    WHY_GOVERNS,
    WHY_MAY_GOVERN,
    WHY_METHOD,
    WHY_RULES,
    WHY_LAST,
    WHY_SAVED,
    WHY_SERVICE,
)
#: At most this many rule books on a plan's list.
MAX_BOOKS = 20
#: The source of a line whose rule is a clause of the project CONTRACT or a specification (`contract_reqs`, owner's goal 1).
CONTRACT_REQUIREMENT = "contract requirement"


@dataclass(frozen=True)
class Candidates:
    kind: str | None
    equipment_type: str | None
    kind_source: str  # how the app's stored reading decided it
    books: list[dict]  # {"id", "why"}
    not_held: list[dict]  # {"name": public standard name, "why"}
    unreadable: int  # books outside `allowed`: counted, never named
    checklist_key: str | None
    checklist_saved: bool
    #: [{"count", "why"}] of the books a paper's subject (a contract: `contract_package.by_subject`) or recorded scope (`scope_books.narrow_plan`) leaves out: counts, never names.
    left_out: list = field(default_factory=list)


class ChecklistStore(Protocol):
    def get(self, key: str) -> dict | None: ...  # the current checklist body, or None

    def put(
        self, key: str, checklist: dict, *, run_id: str, usd: float
    ) -> str: ...  # returns sha256


@dataclass
class Result:
    status: str  # "done" | "stopped"
    stop_reason: str  # "" or a code + plain words (never document text)
    identity: dict  # {kind, equipment_type, subject, subject_key, service}
    checklist_key: str
    checklist_sha256: str
    checklist_reused: bool
    books: list[str]  # rule-book document ids actually carried
    not_held: list[dict]
    unlisted_books: list[str]
    unlisted_count: int
    lines: list[
        dict
    ]  # per checklist item in order: one line, or one per place where it fails (by page, <= 6): D's `aim_lines` columns + finding_no
    calls: list[dict] = field(
        default_factory=list
    )  # {step, model, usd, input_tokens, output_tokens, seconds, ok, code}
    usd: float = 0.0
    seconds: float = 0.0
    #: The reference papers of a contract review and what was done with each (`references.check`): not rule books, not in `books`.
    references: list = field(default_factory=list)
    #: The whole-paper check's verdicts as answered and what code did with each (`answered._recorded`): the local run record only.
    answered: list = field(default_factory=list)
    #: {book document id: the reason the scope step chose it} for the books in `books` (empty text: no reason was recorded).
    book_why: dict = field(default_factory=dict)
    #: The ids in `books` that are another owner's company standards for this paper (`book_owner`): reference practice, not governing.
    other_owner_books: list = field(default_factory=list)
    #: {id: `book_judgement.REFERENCE` / `TO_CONFIRM`} for the ids in `other_owner_books` marked by the AI's judgement (not by code).
    other_owner_by: dict = field(default_factory=dict)
    #: CRS Round 2 (`round2.after_run`): {"rows": [each earlier comment's status]} or {"why": ...}; {} for a run that is no Round 2.
    round2: dict = field(default_factory=dict)
    #: THE FIGURES THE PAPER DERIVES (`derived`): the run's record of each one the AI listed and what code's calculation found
    #: ("checked by code", "disagrees", "not checked: <reason>"); server metadata, never AI text. None: the step is off.
    derived: dict | None = None
    #: The other papers on the list shown before the start and what became of each (`listed_papers`): used, or "listed, not used"
    #: with the reason. Ids, names, counts and fixed words only. [] when the switch is off (or a run made before it).
    listed_papers: list = field(default_factory=list)


#: `code_note` of a line whose item was never answered (the run stopped, a batch failed, its book was not on the list).
NOT_JUDGED = "not_judged"
#: `code_note` of a PROVISIONAL figure (a stated figure beside a who-supplies note, "345 psig (By Contractor)"): always a Question.
#: Code compared it and it PASSED: kept in "All points", never sent (fewer false alarms).
PROVISIONAL = "provisional"
#: ... code compared it and it FAILED: a sent Question whose comment states the check in numbers.
PROVISIONAL_FAILS = "provisional_fails"
#: ... code could not compare it: a sent Question with the AI's comment as written.
PROVISIONAL_UNCHECKED = "provisional_unchecked"
#: The code notes of a line that stays in "All points" and is never a comment.
#: Two values of the PAPER compared by code and they PASSED, with the rule's operator (or the AI's, when the AI itself did not say
#: Not met): an AI opinion that is no finding, kept in "All points", never sent. Appended to the line's other notes.
PAPER_COMPARE_PASSED = "paper_compare_passed"
#: `code_note` part of a line the editor step (S5) took off the comment sheet: "edited: repeats line 3", "edited: paper states
#: otherwise (page 2: ...)". Its label is unchanged; it stays in "All points" with its reason.
EDITED = "edited"
#: `code_note` part of a line on NO held rule that the whole-paper check (S4b, `answered.py`) found answered by the paper:
#: "answered: the paper answers it on page 7: "..."" (a quote code found on that page). It stays in "All points", never sent.
ANSWERED = "answered"
#: `code_note` part of a line whose quoted figure the contractor FILLED IN beside a who-supplies note ("345 psig (By Contractor)"):
#: judged as a stated value (owner, 18 Nov 2026 after live); the note says where the figure came from.
CONTRACTOR_FILLED = "filled in by the contractor (By Contractor)"
#: `code_note` parts of the second reader (S4c, `second_read.py`): both readers find a fault, or they differ ("readers differ:
#: first Not met, second Met"): a line the readers differ on is sent as a Question to be checked, with both readers' words.
TWO_READERS_AGREE = "two readers agree"
READERS_DIFFER = "readers differ"
#: `code_note` part of a line that sets a value of one equipment item against another item's (`items.py`), as EARLIER reviews
#: wrote it: "different_items: page 2 "X" / page 3 "Y"". No finding there: it stays in "All points", never sent (old reviews
#: unchanged).
DIFFERENT_ITEMS = "different_items"
#: The same mark as NEW reviews write it (package 007, 1 Dec 2026: the item names are the AI's, and dropping the line lost
#: correctly written planted mistakes in 3 of 12 scored runs): HELD FOR THE ENGINEER, never sent by itself, never lost; the
#: engineer confirms or rejects it among the items to confirm.
DIFFERENT_ITEMS_HELD = "different_items_held"
#: `code_note` part of a Question that states a pass or repeats the paper and asks nothing (`asks.mark`, after every AI step): kept on
#: "All points" with its reason, never sent.
NO_ASK = "no_ask"
#: A point that a standard the paper cites is not held, so its requirements were not checked: on All points, never sent.
CITED_NOT_HELD = "cited_not_held"
#: `code_note` part of a line the judge itself said was Met, with numbers code could not prove on the paper (planner's live check
#: of 26 Nov 2026: valve cards were sent as Questions whose ask only stated a pass). An AI verdict of a pass is internal only:
#: kept on All points, never sent. Decided by the judge's own label and code's result, never by the comment's words.
AI_MET_UNPROVEN = "ai_met_unproven"
#: A Question for the ENGINEER only (the cross-document meaning check, `cross_doc_meaning`): on All points, never sent.
ENGINEER_QUESTION = "engineer_question"
#: `code_note` part of a CALCULATION FLAG (AI-first numbers, owner 7 Dec 2026; `calc_flags`): a calculation code made from values it
#: read itself, a line of its own for the checking engineer, never a comment, a verdict or a question to the contractor.
CALC_FLAG = "calculation by code, values read by code, to be checked"
#: `code_note` part of a Question about a value the AI says the paper STATES, whose quote code could not find on any page (1 Dec
#: 2026: on a local-model review a third of the quotes were not found, and each such line went to the contractor as "We could
#: not find this value on the page; please state it", also when the paper states the value). Such a line is HELD FOR THE
#: ENGINEER (an item to confirm, issued only if the engineer accepts it), never sent as a comment by itself. A value the vendor
#: left open is not this: it stays a comment. Written by new reviews only: an older review's lines stay where they were.
STATED_NOT_VERIFIED = "stated_value_not_verified"
#: `code_note` part of a Question on a paper with parts that were NOT READ (a picture, an equation, a text box, a note, a page:
#: `unread`), when its answer may sit in such a part: held for the engineer like the line above, never sent as an omission.
MAY_BE_UNREAD = "the answer may be in a part of the paper that was not read"
#: `code_note` part of a sent line whose quote, by the quote support reader and its one retry (`support.py`, 2 Dec 2026), does not
#: show what its comment claims: HELD FOR THE ENGINEER, never sent by itself, never lost; its label is unchanged.
QUOTE_NOT_SHOWN = "quote_not_showing_claim"
#: `code_note` part ("own_place_answer: ...") of a line that only asked the contractor to state something, which the whole-paper
#: check answered on the line's own page (`answered.request_only`, 2 Dec 2026): HELD FOR THE ENGINEER, never taken off.
OWN_PLACE_ANSWER = "own_place_answer"
#: `code_note` part of a Question whose stated figure code's calculation of the paper's own figures does not match (`derived`: the
#: AI pairs, code calculates). Never sent by itself: it waits on the engineer's "Please confirm" list (`aim_review_to_confirm`).
#: No ";" or ":" in it (the note's separators).
DERIVED_DISAGREES = (
    "calculation by code disagrees with the stated figure, pairing by AI, to be checked"
)
#: `code_note` part ("removed by the checker: <reason>") of a point the checking engineer asked to remove and the writer accepted
#: (`focused.apply`, 16 Dec 2026: such points were taken off every sheet, one of them a true point). Goals first, label never
#: block: HELD FOR THE ENGINEER with the checker's reason, never sent by itself, never lost. Older runs keep "edited: removed ...".
CHECKER_REMOVED = "removed by the checker"
#: The marks of a line held for the engineer (`held_for_engineer`): shown the same to every viewer.
HELD_MARKS = (
    CHECKER_REMOVED,
    STATED_NOT_VERIFIED,
    MAY_BE_UNREAD,
    DIFFERENT_ITEMS_HELD,
    QUOTE_NOT_SHOWN,
    OWN_PLACE_ANSWER,
)
#: `code_note` part ("observation: <reason>") of a point the WRITING AI itself classed as no defect under the comment bar
#: (`comment_bar`, way back AIM_COMMENT_BAR_ENABLED): a checklist item the paper is silent on with nothing wrong, a value the paper's
#: own owner sets by policy, an editorial or revision-block point, or a pattern a senior reviewer does not raise. The AI's own
#: conclusion: kept on All points with its reason, never a Comments row, never deleted.
OBSERVATION = "observation"
#: `code_note` part of a sent line whose quote code could not find on its page (or that has none): code's check (`comment_bar`), a
#: LABEL only, never a hold: the line stays sendable in every mode (a value the paper does not state has no quote by nature; an
#: unread or misread page is never the author's fault). Under AI-first output it is shown as a flag.
QUOTE_NOT_FOUND = "no_verified_quote"
NOT_SENT_NOTES = (
    NOT_JUDGED,
    PROVISIONAL,
    PAPER_COMPARE_PASSED,
    EDITED,
    DIFFERENT_ITEMS,
    ANSWERED,
    NO_ASK,
    CITED_NOT_HELD,
    AI_MET_UNPROVEN,
    ENGINEER_QUESTION,
    CALC_FLAG,
    OBSERVATION,
    DERIVED_DISAGREES,
)


def two_items_held(line: dict) -> bool:
    """The line carries the held two-items mark (`DIFFERENT_ITEMS_HELD`; its note read from "code_note", else "code")."""
    note = line.get("code_note") if "code_note" in line else line.get("code")
    return any(
        p.split(":", 1)[0].strip() == DIFFERENT_ITEMS_HELD
        for p in str(note or "").split(";")
    )


def held_for_engineer(line: dict) -> bool:
    """A sendable line a new review marked `DIFFERENT_ITEMS_HELD` (a value left open included), a Question it marked
    `STATED_NOT_VERIFIED`, or a Question or AI opinion it marked `MAY_BE_UNREAD` (and whose value the vendor did not leave
    open): an item for the engineer to confirm, never sent to the contractor by itself."""
    parts = {p.strip() for p in str(line.get("code_note") or "").split(";")}
    if two_items_held(line) and line.get("label") in SENDABLE:
        return True  # two items named by the AI: the engineer decides (`items.py`); never dropped, never sent by itself
    if (
        QUOTE_NOT_SHOWN in parts
        or {OWN_PLACE_ANSWER, CHECKER_REMOVED} & {p.split(":", 1)[0] for p in parts}
    ) and line.get("label") in SENDABLE:
        return True  # the quote does not show the claim (`support.py`), or the paper may state it on its own page (`answered`)
    if line.get("deferred"):
        return False
    if MAY_BE_UNREAD in parts and line.get("label") == "AI opinion":
        return True
    held = STATED_NOT_VERIFIED in parts or MAY_BE_UNREAD in parts
    return held and line.get("label") == "Question"


def sendable(line: dict) -> bool:
    """Does this line go on the comment sheet? Its label is one of SENDABLE, and no part of its code note ("; "-joined) is one of
    NOT_SENT_NOTES: a Question whose only content is "not judged" (RISKS 2), a provisional figure that code compared and that
    passed, or a passed compare of two paper values. Such a line stays in "All points" and is counted there, never sent."""
    parts = {p.strip() for p in str(line.get("code_note") or "").split(";")}
    parts |= {
        p.split(":", 1)[0].strip() for p in parts
    }  # "edited: repeats line 3" -> "edited"
    return line.get("label") in SENDABLE and not parts & set(NOT_SENT_NOTES)


def candidates(
    conn,
    paper_id: str,
    allowed: frozenset[str],
    store: ChecklistStore | None,
    earlier_unlisted: frozenset[str] = frozenset(),
) -> Candidates:
    from .library import candidates as _candidates

    return _candidates(
        conn, paper_id, frozenset(allowed), store, frozenset(earlier_unlisted)
    )


def run(
    conn,
    *,
    run_id: str,
    paper_id: str,
    allowed_books: frozenset[str],
    store: ChecklistStore,
    max_usd: float,
    progress: Callable[[int, str], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    model=None,
    cited_books: frozenset[str] | None = None,
    name_books: frozenset[str] = frozenset(),
) -> Result:
    from .engine import run as _run

    return _run(
        conn,
        run_id=run_id,
        paper_id=paper_id,
        allowed_books=frozenset(allowed_books),
        store=store,
        max_usd=max_usd,
        progress=progress,
        cancelled=cancelled,
        model=model,
        cited_books=cited_books,
        name_books=name_books,
    )


__all__ = [
    "AI_MET_UNPROVEN",
    "ANSWERED",
    "CALC_FLAG",
    "CHECKER_REMOVED",
    "CITED_NOT_HELD",
    "CONTRACTOR_FILLED",
    "CONTRACT_REQUIREMENT",
    "DERIVED_DISAGREES",
    "DIFFERENT_ITEMS",
    "DIFFERENT_ITEMS_HELD",
    "EDITED",
    "ENGINEER_QUESTION",
    "HELD_MARKS",
    "LABELS",
    "MAX_BOOKS",
    "MAY_BE_UNREAD",
    "METHOD_VERSION",
    "NOT_JUDGED",
    "NOT_SENT_NOTES",
    "NO_ASK",
    "OBSERVATION",
    "OWN_PLACE_ANSWER",
    "PAPER_COMPARE_PASSED",
    "PROVISIONAL",
    "PROVISIONAL_FAILS",
    "PROVISIONAL_UNCHECKED",
    "QUOTE_NOT_FOUND",
    "QUOTE_NOT_SHOWN",
    "READERS_DIFFER",
    "SENDABLE",
    "STATED_NOT_VERIFIED",
    "TWO_READERS_AGREE",
    "WHYS",
    "WHY_CITED",
    "WHY_GOVERNS",
    "WHY_LAST",
    "WHY_MAY_GOVERN",
    "WHY_METHOD",
    "WHY_RULES",
    "WHY_SAVED",
    "WHY_SERVICE",
    "Candidates",
    "ChecklistStore",
    "Result",
    "candidates",
    "held_for_engineer",
    "run",
    "sendable",
    "two_items_held",
]
