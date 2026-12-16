"""DOES A HELD COMPANY STANDARD GOVERN THIS PAPER? THE AI JUDGES, CODE VERIFIES (8 Dec 2026, regression run 3 on live: on datasheets of one
owner, held company standards of another owner's family were still placed as governing, and 12 issued rows rested only on them).

Why the AI: `book_owner`'s code rule marks a book only when the paper cites a HELD company book of another family. On real papers the
owner's own books are cited but not held, so there is no evidence and nothing is marked; six review rounds showed that rules on the
shape or prefix of names give false demotions (REVIEW.md: who owns a paper is proven only by a citation, never by a name's shape).

THE JUDGEMENT (in the request that already names the paper, S1 `aim_identify`: no extra call): the held company-role books on this run's
list (`candidates`: the client's own by recorded role, not a public code, not cited by the paper) are listed by number and title; for
each the AI says whether it GOVERNS this paper or is REFERENCE PRACTICE ONLY, with a one-line reason and a quote of the paper that shows
it (the standards the paper calls up, its owner, its project).

CODE VERIFIES ONLY (`read`): the book is one of the listed (held) books, and the quote stands on the paper (`verify.find_page`, the
quote check every S1 quote goes through). Then, per book:
  * reference practice, a quote of at least `MIN_WORDS` words found on the paper -> REFERENCE (marked: reference practice only,
    the AI judges it not governing, AI judgement, to be checked)
  * reference practice, quote not found, shorter or missing -> TO_CONFIRM (marked: applicability to be confirmed, a question)
  * governs, quote found                     -> GOVERNS     (nothing changes)
  * governs, quote not found or missing      -> not judged  (nothing changes; the record says the evidence was not found: only a
    "reference practice" answer may demote a book, review of #2206)
  * no answer, a malformed one, a fault      -> not judged  (the run record counts asked / answered / judged; fewer answers than
    books asked is a failed step in the run's calls, `faults.record`)
A mark is never removed, never a deletion: the book stays on the list, not required, with words the writer, the checking engineer, the
plan, the run record and the sheet's basis line read (`book_owner.words`). Each run judges again; nothing is saved with the type's
checklist (`book_owner.mark_checklist` applies the marks on a copy). `book_owner`'s code mark stays a second, stricter source: the AI
judgement adds marks, never removes one.

Way back: AIM_AI_GOVERNING_JUDGEMENT_ENABLED=false (S1's request, the record and every mark exactly as before). No network of its own
(the request goes through the run's model and its gates), no write, no document text logged.
"""

from __future__ import annotations

import json
import logging

log = logging.getLogger(__name__)

GOVERNS, REFERENCE, TO_CONFIRM = "governs", "reference practice", "to be confirmed"
#: At most this many books are listed in the request (the run's list is capped well below it).
MAX_BOOKS = 40
#: S1's answer gets this many more tokens per listed book (one judgement each), so the paper's own naming is never cut short.
TOKENS_PER_BOOK = 120
#: The reason kept in the run record, at most this many characters.
REASON_CHARS = 200
#: A quote proves a demotion only with at least this many words (the request asks 5 to 25; `verify.quote_in` alone accepts 8 characters).
MIN_WORDS = 5
#: The failed step's name in the run's calls when the AI did not answer for every listed book.
STEP = "aim_book_judgement"

#: Said beside a book the AI judged reference practice only (with a quote code found on the paper).
REFERENCE_WORDS = "reference practice only: the AI judges it not governing for this paper, applicability to be confirmed (AI judgement, to be checked)"
#: Said beside a book whose judgement code could not verify on the paper.
CONFIRM_WORDS = (
    "applicability to be confirmed: the evidence the AI gave on whether this company standard governs this paper was not found"
    " on the paper; reference practice only until an engineer confirms (AI judgement, to be checked)"
)
#: The reason on the run's list in place of "governs ..." (the writer, the checking engineer and the run record read it).
REFERENCE_WHY = "see also: " + REFERENCE_WORDS
CONFIRM_WHY = CONFIRM_WORDS
#: How the AI's own reason starts after the fixed words (`said`), and what stands in its place for a viewer who may not open every
#: book the AI was asked about (review of #2206, round 4: by SETS of readable books, never by matching names in the AI's text).
SAID_PREFIX = "; AI reason: "
REASON_HIDDEN = "; AI reason not shown: it was written with books you may not open"


def on() -> bool:
    from app.config import settings

    return bool(getattr(settings, "aim_ai_governing_judgement_enabled", True))


def words(by) -> str | None:
    """The words of an AI mark (`REFERENCE` / `TO_CONFIRM`), or of a scope mark (`book_scope`); None for anything else (the code
    mark's own words then apply)."""
    from . import book_scope

    return {REFERENCE: REFERENCE_WORDS, TO_CONFIRM: CONFIRM_WORDS}.get(
        str(by or "")
    ) or book_scope.words(by)


def why(by, row=None) -> str | None:
    """The reason on the run's list for an AI mark, with the AI's own reason and page for the engineer (`said`); a scope mark's
    reason (`book_scope.why`, no AI reason)."""
    from . import book_scope

    if book_scope.is_scope(by):
        return book_scope.why(by)
    base = {REFERENCE: REFERENCE_WHY, TO_CONFIRM: CONFIRM_WHY}.get(str(by or ""))
    return base and base + said(row)


def said(row) -> str:
    """'; AI reason: <reason> (paper page N, quote found / not found on the paper)' for a recorded judgement; "" without one."""
    if not isinstance(row, dict):
        return ""
    reason = " ".join(str(row.get("reason") or "").split())[:REASON_CHARS]
    page = row.get("page") if isinstance(row.get("page"), int) else None
    found = (
        "quote found on the paper"
        if row.get("verified")
        else "quote not found on the paper"
    )
    where = f"paper page {page}, {found}" if page is not None else found
    return f"{SAID_PREFIX}{reason or 'none given'} ({where})"


def reason_readable(identity, may_read, also=()) -> bool:
    """May this viewer see the AI's free-text reasons of this run: it may read EVERY book the AI was asked about (`books_asked`) and
    every book in `also` (the plan's, the run's). No record of the books asked: no."""
    asked = (identity or {}).get("books_asked") if isinstance(identity, dict) else None
    if not isinstance(asked, list):
        return False
    return all(may_read(str(b)) for b in [*asked, *(also or ())])


def without_reason(text) -> str | None:
    """A stored book reason written by `why` with the AI's reason, given back with `REASON_HIDDEN` in place of that reason (the
    verdict's fixed words stay); None for any other text. By the code's own fixed words only."""
    text = str(text or "")
    for base in (REFERENCE_WHY, CONFIRM_WHY):
        if text.startswith(base + SAID_PREFIX):
            return base + REASON_HIDDEN
    return None


class _Readable:
    """A viewer's scope from the set of documents it may read (`aim_review_book_why.served` asks `may_read`)."""

    def __init__(self, allowed) -> None:
        self.allowed = frozenset(str(a) for a in allowed or ())

    def may_read(self, doc_id) -> bool:
        return str(doc_id) in self.allowed


def said_for(conn, run, identity, allowed, books, marked) -> dict[str, str]:
    """{book id: `said` text} for the `marked` plan books, as the CALLER may see it (`allowed`: the documents the caller may read;
    rule 5; the run may be another user's). The AI's reason is shown only when the caller may read EVERY book the AI was asked
    about and every book of this plan (`reason_readable`); otherwise `REASON_HIDDEN`. Second lock: `aim_review_book_why.served`."""
    from app import aim_review_book_why as W

    got = rows(identity)
    text = {b: said(got.get(b)) for b in marked}
    text = {b: t for b, t in text.items() if t}
    if not text:
        return {}
    ids = sorted(
        {str(x) for x in (identity or {}).get("books_asked") or []}
        | {str(b["id"]) for b in books or []}
    )
    if not reason_readable(identity, _Readable(allowed).may_read, ids):
        return dict.fromkeys(text, REASON_HIDDEN)
    shown = W.served(conn, dict(run or {}), _Readable(allowed), ids, text)
    return {
        b: (f"; AI reason: {W.WHY_HIDDEN}" if shown.get(b) == W.WHY_HIDDEN else t)
        for b, t in text.items()
    }


def rows(identity) -> dict[str, dict]:
    """{book id: its recorded judgement} (`identity["book_judgements"]`)."""
    got = (
        (identity or {}).get("book_judgements") if isinstance(identity, dict) else None
    )
    return {
        str(r["book"]): r for r in got or [] if isinstance(r, dict) and r.get("book")
    }


class _Asked(list):
    """The books asked about; `.total` is how many applied before the cap (MAX_BOOKS), so the rest can be counted, never silent."""

    total = 0

    def _with_total(self, total: int) -> _Asked:
        self.total = total
        return self


def candidates(conn, paper_id, allowed_books, cited=None, gate_ok=None) -> list[dict]:
    """The held company-role books on this run's list that the AI judges: recorded role company standard (`library.is_own`), a rule
    book, not a public code by its number, not cited by the paper (`book_owner.cited_ids`: a cited book governs), and one the send
    gate allows (`gate_ok(id)` None: a refused book is never named, so S1 is never refused for it). Each
    `{"alias": "C01", "book": id, "number": identifier, "title": title}`, by number. [] when the switch is off, the list holds none,
    or on any fault (S1 is then asked exactly as before)."""
    if not on() or not allowed_books:
        return []
    from . import book_owner as BO
    from . import library as L

    try:
        lib = L.library(
            conn, exclude=frozenset({str(paper_id)}), within=frozenset(allowed_books)
        )
        by_id = {e["id"]: e for e in lib}
        if cited is None:
            cited = L.cited_company(conn, str(paper_id))
        cited_ids = BO.cited_ids(conn, paper_id, by_id, cited)
        own = sorted(
            (
                e
                for e in lib
                if L.is_own(e)
                and L.is_rule_book(e)
                and not L.is_public(e)
                and e["id"] not in cited_ids
                and (gate_ok is None or gate_ok(e["id"]) is None)
            ),
            key=lambda e: (L.identifier_of(e), e["id"]),
        )
        total = len(
            own
        )  # every book that applies; only the first MAX_BOOKS are asked (disclosed as "N more not asked")
        own = own[:MAX_BOOKS]
    except Exception as exc:  # noqa: BLE001 - nothing is judged; S1 as before
        log.info("governing judgement: books not listed (%s)", type(exc).__name__)
        return []
    return _Asked(
        {
            "alias": f"C{i:02d}",
            "book": e["id"],
            "number": L.identifier_of(e),
            "title": str(e.get("title") or ""),
        }
        for i, e in enumerate(own, start=1)
    )._with_total(total)


def prompt_block(cands: list[dict]) -> str:
    """The lines S1's request adds for the listed books ("" when there are none: the request is then as before)."""
    from . import prompts as P

    if not cands:
        return ""
    lines = "\n".join(
        json.dumps(
            {"alias": c["alias"], "number": c["number"], "title": c["title"]},
            ensure_ascii=False,
        )
        for c in cands
    )
    return P.S1_BOOKS % {"books": lines}


def read(answer, cands: list[dict], pages: dict[int, str]) -> list[dict]:
    """The AI's judgements as code verified them, one per listed book it answered (first answer wins): `{"book", "said", "verdict",
    "reason", "page", "verified"}` (no quote is kept). Unknown aliases and malformed rows are left out (not judged). Only a
    "reference practice" answer may demote a book; a "governs" answer never does (its unverified evidence is recorded only)."""
    from .verify import find_page

    by_alias = {c["alias"]: c for c in cands}
    out, seen = [], set()
    for row in answer if isinstance(answer, list) else []:
        if not isinstance(row, dict) or not isinstance(row.get("governs"), bool):
            continue
        c = by_alias.get(str(row.get("alias") or "").strip())
        if c is None or c["book"] in seen:
            continue
        seen.add(c["book"])
        quote = str(row.get("quote") or "").strip()
        hint = row.get("page") if isinstance(row.get("page"), int) else None
        found = find_page(quote, pages, hint) if quote else None
        answer_is = GOVERNS if row["governs"] else REFERENCE
        if answer_is == GOVERNS:
            verified = found is not None
            verdict = (
                GOVERNS if verified else ""
            )  # never demoted by its own unverified evidence: not judged, as before
        else:
            verified = found is not None and len(quote.split()) >= MIN_WORDS
            verdict = (
                REFERENCE if verified else TO_CONFIRM
            )  # a demotion without proof is a question for the engineer
        out.append({
            "book": c["book"], "said": answer_is, "verdict": verdict,
            "reason": " ".join(str(row.get("reason") or "").split())[:REASON_CHARS],
            "page": found if found is not None else hint, "verified": verified,
        })  # fmt: skip
    return out


def marks(identity) -> dict[str, str]:
    """{book id: REFERENCE or TO_CONFIRM} from a run's recorded judgements (`identity["book_judgements"]`); {} when the switch is off
    or nothing was judged so."""
    if not on():
        return {}
    rows = (
        (identity or {}).get("book_judgements") if isinstance(identity, dict) else None
    )
    return {
        str(r["book"]): r["verdict"]
        for r in rows or []
        if isinstance(r, dict)
        and r.get("book")
        and r.get("verdict") in (REFERENCE, TO_CONFIRM)
    }


def applicable(
    ai: dict[str, str], by_id: dict, cited_ids, code_marked
) -> dict[str, str]:
    """The AI marks that apply: the book is held (`by_id`), the client's own by role and not a public code, not cited by the paper,
    and not already marked by code (the code's mark and words stay)."""
    from . import library as L

    return {
        b: v
        for b, v in ai.items()
        if b in by_id
        and L.is_own(by_id[b])
        and not L.is_public(by_id[b])
        and b not in cited_ids
        and b not in code_marked
    }


class _Judging:
    """The run's model as S1 sees it when books are judged: S1's own request (`steps.s1_identify`, unchanged) gets the books' lines,
    their ids declared as carried and room for one judgement each; the answer is kept for `read`. Every other attribute is the
    model's own."""

    def __init__(self, model, cands: list[dict]) -> None:
        self.model, self.cands, self.answer = model, cands, None

    def __getattr__(self, name):
        return getattr(self.model, name)

    def ask(self, **kw):
        kw["prompt"] = str(kw.get("prompt") or "") + prompt_block(self.cands)
        kw["carries"] = set(kw.get("carries") or ()) | {c["book"] for c in self.cands}
        kw["max_tokens"] = int(kw.get("max_tokens") or 0) + TOKENS_PER_BOOK * len(
            self.cands
        )
        self.answer = self.model.ask(**kw)
        return self.answer


def named(conn, state, mdl, paper, known, lead, allowed_books, gate_checker, s1, route):
    """S1 for the run: `route(s1(...))` as before; with the switch on and held company books on the list (`candidates`), the same
    single request also judges them and the verified judgements are recorded in `state.identity["book_judgements"]`. S1 only NAMES
    the books (none of their text), so they are on the run's books only if a later step carries them."""
    cands = candidates(conn, state.paper_id, allowed_books, state.cited, gate_checker()) if on() else []  # fmt: skip
    if not cands:
        return route(s1(mdl, paper, known, lead))
    judging, before = _Judging(mdl, cands), set(state.books)
    try:
        out = s1(judging, paper, known, lead)
    finally:
        state.books -= {c["book"] for c in cands} - before
    answer = judging.answer if isinstance(judging.answer, dict) else {}
    ident = route(out)
    got = read(answer.get("books"), cands, paper.pages)
    counts = {
        "asked": len(cands),
        "answered": len(got),
        "judged": sum(1 for g in got if g["verdict"]),
    }
    total = max(int(getattr(cands, "total", 0) or 0), len(cands))
    not_asked = total - len(cands)  # books over the cap: not asked, and said so
    # the books asked about (ids only), the judgements and the counts: an unanswered judgement is disclosed, never more confident
    state.identity |= {
        "book_judgement_total": total,
        "book_judgement_not_asked": not_asked,
        "books_asked": [c["book"] for c in cands],
        "book_judgements": got,
        "book_judgement_counts": counts,
    }
    if not_asked:
        from . import faults

        faults.record(STEP, "the governing judgement of the held company standards", f"{total} books apply; {counts['asked']} asked, {not_asked} more not asked")  # fmt: skip
    if counts["answered"] < counts["asked"]:
        from . import faults

        faults.record(STEP, "the governing judgement of the held company standards", f"answered {counts['answered']} of {counts['asked']}")  # fmt: skip
    return ident
