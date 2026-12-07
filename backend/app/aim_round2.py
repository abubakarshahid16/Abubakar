"""CRS ROUND 2 (EPC practice): the contractor resubmits a paper as a new revision after COMPANY's first comment sheet. The general
review of the NEW revision then also takes every comment of the EARLIER revision's latest comment sheet and gives each a status
(closed, still open, not checked), and marks a finding of its own that repeats an earlier comment as a repeat.

This module LINKS the two papers and says so before the start:
  * the earlier paper's `document_classification.superseded_by` points to the new one, or
  * both carry the same document number and the new one's revision is later (`later`: a shape code cannot order is never a link), or
  * an engineer picked the earlier revision for this start (`previous_document_id`; `picking`): the person must be able to read it;
    only a pick may name a paper with another number.
The earlier comments are local data: the earlier review's own comments (its signed review first, else its latest finished one),
as the person who starts sees them (rule 5). When text leaves, the earlier paper is LISTED before the start like any other document
that goes (`leaving_entry`), so the run's step may carry it only when it was on the list shown. An earlier revision the person may
not read is counted, never named. Ids, revisions and counts only in the stored plan; no title, no text.

Way back: CRS_ROUND2_ENABLED=false (`on`): no link, no plan block, no list entry, no step, no sheet; a review is as before.
"""

from __future__ import annotations

import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

log = logging.getLogger(__name__)

HOW_SUPERSEDED = "the earlier revision is recorded as superseded by this paper"
HOW_NUMBER = "same document number, earlier revision"
HOW_PICKED = "picked by the engineer"
KIND_EARLIER = "earlier revision"
WHY_EARLIER = (
    "earlier revision of this paper: its comments are checked against this one"
)
NOT_READABLE_CODE = "EARLIER_NOT_READABLE"
NOT_READABLE_WORDS = "The earlier revision you picked is not a document you may open, so no Round 2 can be started with it."
SAME_PAPER_CODE = "EARLIER_IS_THE_PAPER"
SAME_PAPER_WORDS = "The earlier revision you picked is this paper itself; pick the earlier revision instead."
NO_REVIEW_WORDS = "Round 2 of {earlier}: the earlier revision has no finished general review, so there are no earlier comments to check."
PLAN_WORDS = "Round 2 of {earlier}: {n} earlier comment(s) will be checked against this revision ({how})."
NOT_LISTED_WORDS = " The earlier revision is not on the list of documents sent, so its comments will be marked not checked on Claude."
HIDDEN_WORDS = (
    "{n} earlier revision(s) you may not open were not used (counted, not named)."
)
#: At most this many earlier comments are checked in one review; the rest are "not checked" with this limit (said before the start).
MAX_CHECKED = 200
OVER_LIMIT_WORDS = " Only the first {limit} are checked; the other {rest} will be marked not checked (over the limit of {limit})."
#: Issue-purpose codes (issued for review, approval, construction, design, information, purchase, bid; approved for construction,
#: design): they say why a paper was issued, not its order, so code never orders them.
ISSUE_CODES = frozenset({"IFR", "IFA", "IFC", "IFD", "IFI", "IFP", "IFB", "AFC", "AFD"})

_PICKED: ContextVar[str | None] = ContextVar("aim_round2_picked", default=None)


def on() -> bool:
    """CRS_ROUND2_ENABLED: the way back of the whole Round 2 (default on)."""
    from .config import settings

    return bool(getattr(settings, "crs_round2_enabled", True))


@contextmanager
def picking(document_id: str | None):
    """The earlier revision the engineer picked for this plan or start (None: none picked)."""
    token = _PICKED.set(str(document_id) if document_id else None)
    try:
        yield
    finally:
        _PICKED.reset(token)


# ------------------------------------------------------------------ revisions


def _rev_key(rev) -> tuple | None:
    """An order for a revision mark: lettered revisions (A, B, ..., Z, AA; with a number after, C01) come before numbered ones
    (0, 1, 2). None for a mark of any other shape (three letters or more, an issue code such as IFR or AFC), or none: code never
    guesses an order. A pick by the engineer needs no order."""
    s = re.sub(r"^REV(ISION)?\b", "", str(rev or "").strip().upper()).strip()
    s = re.sub(r"[^A-Z0-9]", "", s)
    if not s:
        return None
    if any(s.startswith(code) for code in ISSUE_CODES):
        return None
    if s.isdigit():
        return (1, 0, "", int(s))
    m = re.fullmatch(r"([A-Z]{1,2})(\d{0,3})", s)
    if m is None:
        return None
    letters, digits = m.groups()
    return (0, len(letters), letters, int(digits) if digits else -1)


def later(new, old) -> bool | None:
    """True when revision `new` is later than `old`, False when not, None when code cannot order the two marks."""
    a, b = _rev_key(new), _rev_key(old)
    if a is None or b is None:
        return None
    return a > b


# ------------------------------------------------------------------ the link


@dataclass(frozen=True)
class Link:
    earlier_id: str | None  # None: no earlier revision found (or refused)
    how: str = ""
    revision: str | None = None
    hidden: int = 0  # earlier revisions the person may not read: counted, never named
    refused_code: str | None = None
    refused: str | None = None


def _classified(conn, doc_id: str) -> dict:
    row = conn.execute(
        "SELECT document_number, revision FROM document_classification WHERE document_id = ?",
        (doc_id,),
    ).fetchone()
    return dict(row) if row else {}


def _held(conn, doc_id: str) -> bool:
    return (
        conn.execute("SELECT 1 FROM documents WHERE id = ?", (doc_id,)).fetchone()
        is not None
    )


def _latest(rows: list[dict]) -> dict:
    """The row with the latest revision code can order, else the first by id."""
    rows = sorted(rows, key=lambda r: r["id"])
    ordered = [r for r in rows if _rev_key(r["revision"]) is not None]
    return max(ordered, key=lambda r: _rev_key(r["revision"])) if ordered else rows[0]


def find_earlier(
    conn, paper_id: str, allowed: frozenset[str], picked: str | None = None
) -> Link:
    """The earlier revision of `paper_id` inside `allowed` (the person's read set; rule 5: only narrows)."""
    if picked:
        if picked == paper_id:
            return Link(None, refused_code=SAME_PAPER_CODE, refused=SAME_PAPER_WORDS)
        if picked not in allowed or not _held(conn, picked):
            return Link(
                None, refused_code=NOT_READABLE_CODE, refused=NOT_READABLE_WORDS
            )
        return Link(picked, HOW_PICKED, _classified(conn, picked).get("revision"))
    rows = [
        {"id": r["document_id"], "revision": r["revision"]}
        for r in conn.execute(
            "SELECT document_id, revision FROM document_classification WHERE superseded_by = ? AND document_id != ?",
            (paper_id, paper_id),
        )
    ]
    readable = [r for r in rows if r["id"] in allowed]
    if readable:
        best = _latest(readable)
        return Link(
            best["id"], HOW_SUPERSEDED, best["revision"], len(rows) - len(readable)
        )
    return _by_number(conn, paper_id, allowed, hidden=len(rows))


def _by_number(conn, paper_id: str, allowed: frozenset[str], hidden: int = 0) -> Link:
    from .transmittal_check import norm

    own = _classified(conn, paper_id)
    number, revision = norm(own.get("document_number")), own.get("revision")
    if not number or _rev_key(revision) is None:
        return Link(None, hidden=hidden)
    earlier = [
        {"id": r["document_id"], "revision": r["revision"]}
        for r in conn.execute(
            "SELECT document_id, document_number, revision FROM document_classification"
            " WHERE document_id != ? AND document_number IS NOT NULL AND TRIM(document_number) <> ''",
            (paper_id,),
        )
        if norm(r["document_number"]) == number
        and later(revision, r["revision"]) is True
    ]
    readable = [r for r in earlier if r["id"] in allowed]
    hidden += len(earlier) - len(readable)
    if not readable:
        return Link(None, hidden=hidden)
    best = _latest(readable)
    return Link(best["id"], HOW_NUMBER, best["revision"], hidden)


def link_for(conn, paper_id: str, allowed: frozenset[str]) -> Link:
    """The link of this plan or start: the engineer's pick in force (`picking`), else the recorded one. Switched off: none."""
    if not on():
        return Link(None)
    return find_earlier(conn, str(paper_id), frozenset(allowed), _PICKED.get())


# ------------------------------------------------------------------ the earlier review and its comments


def earlier_review(conn, earlier_id: str) -> tuple[dict | None, bool]:
    """(the earlier paper's run whose comments are taken, signed?): its newest SIGNED general review that finished, else its latest
    finished one; (None, False) when it has none."""
    from . import aim_review_store as S

    if not S.has_tables(conn):
        return None, False
    for row in conn.execute(
        f"SELECT run_id FROM {S.SIGNOFFS} WHERE paper_document_id = ? ORDER BY signed_at DESC, rowid DESC",
        (earlier_id,),
    ):
        run = S.run(conn, row["run_id"])
        if run is not None and run.get("status") == "done":
            return run, True
    return S.latest_run(conn, earlier_id), False


def earlier_comments(conn, run: dict, scope) -> tuple[list[dict], int]:
    """(the earlier review's comments as the starter sees them, how many an engineer removed): every comment of its sheet except
    the ones an engineer rejected (they never went on it). An edited comment carries the engineer's words."""
    from . import aim_review_view

    view = aim_review_view.build(conn, run, scope)
    by_n = {p["n"]: p for p in view["points"]}
    stored = _stored_lines(conn, run)
    out, removed = [], 0
    for c in view["comments"]:
        decision = c.get("decision") or {}
        if decision.get("state") == "reject":
            removed += 1
            continue
        books = sorted({str(by_n[n].get("book_document_id")) for n in c.get("lines") or [c["n"]]
                        if n in by_n and by_n[n].get("book_document_id")})  # fmt: skip
        out.append(
            {
                "earlier_n": c["n"],
                "field": c.get("field") or "",
                "title": c.get("title") or "",
                "comment": (
                    decision.get("text") if decision.get("state") == "edit" else None
                )
                or c.get("comment")
                or "",
                "we_ask": c.get("we_ask") or "",
                "paper_says": c.get("paper_says") or c.get("quote") or "",
                "page": c.get("page"),
                "standard": c.get("standard") or "",
                "clause": c.get("clause") or "",
                "books": books,
                "numbers": _numbers(c),
                "code_limit": _code_limit(c, by_n, stored),
                "status": "; ".join(
                    x
                    for x in (
                        c.get("severity"),
                        decision.get("sentence") or "not decided",
                    )
                    if x
                ),
            }
        )
    return out, removed


def _stored_lines(conn, run: dict) -> list[dict] | None:
    """The earlier run's stored lines in line order (point n is line n), read for the limit code read itself; None with numeric
    checks off (`aim_review.updates.numeric_checks`): the comment's numbers as before."""
    from . import aim_review_store
    from .aim_review.updates import numeric_checks

    return aim_review_store.lines(conn, run["run_id"]) if numeric_checks() else None


def _numbers(c: dict) -> dict | None:
    """The judge's numbers of the comment, as stored with its Round 2 row (never compared by code), without any key only code
    writes (`steps.CODE_RESERVED`): a judge's dict can never pass for code's limit."""
    from .aim_review.steps import CODE_RESERVED

    nums = c.get("numbers")
    if not isinstance(nums, dict):
        return None
    return {k: v for k, v in nums.items() if k not in CODE_RESERVED} or None


def _code_limit(c: dict, by_n: dict, stored: list[dict] | None) -> dict | None:
    """The limit Round 2 may compare by code for the comment (`code_limit`, stored in its own column): only when every line of the
    comment carries code's own comparison with a limit read from a rule's verified words. A line whose rule book the starter may
    not open gives no limit (its comparison is not shown to them: `compared` empty). Numeric checks off: None."""
    from .aim_review import calc_flags
    from .aim_review.round2 import code_limit

    if stored is None:
        return None
    members = c.get("lines") or [c["n"]]
    shown = all(
        n in by_n
        and (by_n[n].get("compared") or calc_flags.readable(by_n[n]))
        and 1 <= n <= len(stored)
        for n in members
    )
    return code_limit([stored[n - 1] for n in members]) if shown else None


def _scope(allowed: frozenset[str], user_id: str | None = None):
    from . import access

    return access.AccessScope(user_id=user_id, allowed_document_ids=frozenset(allowed))


# ------------------------------------------------------------------ the plan


def _earlier_words(link: Link) -> str:
    return f"revision {link.revision}" if link.revision else "the earlier revision"


def plan_block(
    conn, paper_id: str, allowed: frozenset[str], out: dict, leaves: bool
) -> dict:
    """The plan's `round2` (ids, revision and counts only: it is stored with the run) and its sentence among the plan's notes;
    {} when this paper is no Round 2. Never raises: a fault says so in a note and links nothing."""
    try:
        return _plan_block(conn, paper_id, allowed, out, leaves)
    except Exception as exc:  # noqa: BLE001 - the plan stands without Round 2, and says so
        log.warning("round 2 plan could not be worked out (%s)", type(exc).__name__)
        return {
            "notes": [
                *out.get("notes", []),
                "Round 2 could not be worked out for this paper; the review runs as a first round.",
            ]
        }


def _plan_block(
    conn, paper_id: str, allowed: frozenset[str], out: dict, leaves: bool
) -> dict:
    link = link_for(conn, paper_id, allowed)
    notes = list(out.get("notes") or [])
    if link.hidden:
        notes.append(HIDDEN_WORDS.format(n=link.hidden))
    if link.refused:
        return {"round2": {"active": False, "refused_code": link.refused_code, "sentence": link.refused},
                "notes": [*notes, link.refused]}  # fmt: skip
    if link.earlier_id is None:
        return {"notes": notes} if link.hidden else {}
    run, signed = earlier_review(conn, link.earlier_id)
    block = {
        "active": False,
        "earlier_document_id": link.earlier_id,
        "earlier_revision": link.revision,
        "how": link.how,
    }
    if run is None:
        block["sentence"] = NO_REVIEW_WORDS.format(earlier=_earlier_words(link))
        return {"round2": block, "notes": [*notes, block["sentence"]]}
    comments, removed = earlier_comments(conn, run, _scope(allowed))
    sentence = PLAN_WORDS.format(
        earlier=_earlier_words(link), n=len(comments), how=link.how
    )
    if len(comments) > MAX_CHECKED:
        sentence += OVER_LIMIT_WORDS.format(
            limit=MAX_CHECKED, rest=len(comments) - MAX_CHECKED
        )
    leaving = (out.get("documents") or {}).get("leaving")
    if (
        leaves
        and leaving is not None
        and link.earlier_id not in {d.get("id") for d in leaving}
    ):
        sentence += NOT_LISTED_WORDS
    block |= {"active": bool(comments), "earlier_run_id": run["run_id"], "signed": signed, "comments": len(comments),
              "removed": removed, "sentence": sentence}  # fmt: skip
    return {"round2": block, "notes": [*notes, sentence]}


def leaving_entry(
    conn, paper_id: str, allowed: frozenset[str], gate, seen: set, out: dict
) -> None:
    """The earlier revision on the list of documents that leave (its comments go with the step), through the same send gate as
    any other document; nothing when this paper is no Round 2 or the earlier review has no comment."""
    link = link_for(conn, paper_id, allowed)
    if link.earlier_id is None or link.earlier_id in seen:
        return
    run, _signed = earlier_review(conn, link.earlier_id)
    if run is None:
        return
    from .review_leaving import _doc_rows, _is_contract, _title

    row = _doc_rows(conn, [link.earlier_id]).get(link.earlier_id)
    if row is None:
        return
    seen.add(link.earlier_id)
    entry = {
        "id": row["id"],
        "title": _title(row),
        "kind": KIND_EARLIER,
        "why": WHY_EARLIER,
    }
    reason = gate.why_not(row, KIND_EARLIER)
    if reason:
        out["not_sent"].append({**entry, "reason": reason})
    else:
        out["leaving"].append({**entry, "contract": _is_contract(row["id"])})


# ------------------------------------------------------------------ the start


def at_start(writer, plan: dict, allowed: frozenset[str], requested_by: str | None):
    """The start's writer, plus the Round 2 record and its earlier comments in the SAME transaction (`aim_round2_store`), when the
    plan links an earlier review with comments. Otherwise the writer as given."""
    block = plan.get("round2") or {}
    if not on() or not block.get("active") or not block.get("earlier_run_id"):
        return writer
    from . import aim_review_store
    from . import aim_round2_store as store
    from .db import connect

    conn = connect()
    run = aim_review_store.run(conn, block["earlier_run_id"])
    if run is None:
        return writer
    comments, removed = earlier_comments(conn, run, _scope(allowed, requested_by))

    def write(conn, run_id: str) -> None:
        if writer is not None:
            writer(conn, run_id)
        store.record(conn, run_id, block, comments, removed)

    return write


def refusal(plan: dict) -> tuple[str, str] | None:
    """(code, sentence) when the engineer's pick cannot be used: the start is refused, nothing is queued."""
    block = plan.get("round2") or {}
    if block.get("refused_code"):
        return str(block["refused_code"]), str(
            block.get("sentence") or NOT_READABLE_WORDS
        )
    return None
