"""A RULE BOOK WHOSE OWN SCOPE IS THE OTHER SIDE OF THE PAPER'S (16 Dec 2026, independent score of a live review of an onshore job
specification: three issued rows and two observations rested on a held welding book whose verified scope record covers offshore
structures only, and the book was used as their basis with nothing said; the reference asks that the mismatch be raised).

THE RULE (code, labelling only): a held rule book on the run's list is marked "scope differs" when
  * the BOOK's own verified scope record (`applicability.scope_record`: the covered equipment terms, each kept only when its quote was
    found in the book) names exactly one side of a pair of mutually exclusive scope words (`PAIRS`: onshore / offshore), and
  * the PAPER's side, as the AI read it when it identified the paper, is only the OTHER side of that pair. Its source (16 Dec 2026,
    independent score of release af20da95: an onshore paper whose S1 "service" was empty and whose subject named no side got no mark
    although 11 lines rested on an offshore-only book): S1's own "location" answer (`read_location`): onshore / offshore / both /
    not stated, with a quote and page; code finds the quote on the paper (`verify.find_page`) and only a FOUND quote with no negation or
    exclusion that names exactly that side's words sets it ("location_side" in the run's identity; a quote naming both is "both").
    Not stated, unverified, negated, naming no side or the other side: no side, no mark (a wrong label is WRONG, a missed one WEAK). A run recorded before this field (no "location_side" key) is read as before from S1's "service" and "subject".
Whole words only, case folded; a book or a paper naming both sides, or neither, is never marked (no evidence, no mark). Nothing is
removed and nothing is blocked: the mark rides the existing "see also" mark of `book_owner` (`other_owner` with `BY` = the words below):
the writer and the checking engineer see it beside the book and its rules, a comment whose only basis is the book is flagged in its team
note (`focused_basis`), the run record keeps it, the plan says it and the sheet's basis line says it (`words`). A book the paper itself
cites is marked too: the paper citing a book of the other scope is the point to be raised, not a reason to trust the basis.
No model, no network, no write, no document text: the words are built from the closed table only. Way back:
AIM_BOOK_SCOPE_MARK_ENABLED=false (no mark; every run, plan and sheet as before).
"""

from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

#: Mutually exclusive scope words: a book of one side is not the basis of a paper of the other without an engineer's say.
PAIRS: tuple[tuple[str, str], ...] = (("onshore", "offshore"),)
#: Every mark this module makes starts with this (the value kept as `book_owner.BY`).
SCOPE = "scope differs"
_WORD = {w: re.compile(rf"(?<![a-z]){w}(?![a-z])") for pair in PAIRS for w in pair}
#: A scope word negated ("non-offshore", "not offshore", "other than offshore") names nothing: blanked before the words are read.
_NEGATED = re.compile(
    r"(?:\bnon[-\s]?|\bnot\s+|\bno\s+|\bexcept\s+|\bexcluding\s+|\bother\s+than\s+)(?:"
    + "|".join(_WORD)
    + r")(?![a-z])"
)


def on() -> bool:
    from app.config import settings

    return bool(getattr(settings, "aim_book_scope_mark_enabled", True))


def _sides(texts) -> set[str]:
    """The scope words of `PAIRS` standing as whole words in these texts (case folded)."""
    text = _NEGATED.sub(" ", " ".join(str(t or "") for t in texts).lower())
    return {w for w, rx in _WORD.items() if rx.search(text)}


def book_sides(record) -> set[str]:
    """The scope words a book's verified scope record names in its covered equipment terms (and their quotes)."""
    if not isinstance(record, dict):
        return set()
    rows = [r for r in record.get("covered_equipment") or [] if isinstance(r, dict)]
    return _sides([r.get("term") for r in rows] + [r.get("quote") for r in rows])


#: The sides S1's "location" may give; anything else (and "not stated") sets no side.
SIDES = {
    "onshore": frozenset({"onshore"}),
    "offshore": frozenset({"offshore"}),
    "both": frozenset({"onshore", "offshore"}),
}
NOT_STATED = "not stated"


#: Any negation or exclusion in a location quote: the quote may say where the paper is NOT, so it sets no side (a wrong scope label is
#: WRONG, a missed one only WEAK: err to no mark).
_LOC_NEGATION = re.compile(
    r"\b(?:not|no|nor|neither|except|excepting|excluding|excludes?|excluded|without|other\s+than|exclusive\s+of)\b"
    r"|n[\'\u2019]t\b|\bnon\s*-?\s*[a-z]"
)


def read_location(answer, pages: dict) -> dict:
    """The run identity's fields from S1's "location" answer: `location_side` (onshore / offshore / both, or "not stated"), and the
    page and quote code found it on. A side is kept only when its quote is found on the paper (the hinted page first, then any page),
    holds no negation or exclusion (`_LOC_NEGATION`) and names the scope words of exactly that side (`SIDES`); a quote naming both
    sides is "both", never one side. Anything else: "not stated" with no page and no quote."""
    none = {"location_side": NOT_STATED, "location_page": None, "location_quote": ""}
    if not isinstance(answer, dict):
        return none
    side = str(answer.get("side") or "").strip().lower()
    quote = str(answer.get("quote") or "").strip()
    if side not in SIDES or not quote or _LOC_NEGATION.search(quote.lower()):
        return none
    named = {w for w, rx in _WORD.items() if rx.search(quote.lower())}
    if named == SIDES["both"]:
        side = "both"
    if named != SIDES[side]:
        return none
    from .verify import find_page

    page = answer.get("page")
    hint = page if isinstance(page, int) and not isinstance(page, bool) else None
    try:
        found = find_page(quote, pages or {}, hint)
    except Exception as exc:  # noqa: BLE001 - not verified: no side
        log.info("location quote not checked (%s)", type(exc).__name__)
        return none
    if found is None:
        return none
    return {
        "location_side": side,
        "location_page": found,
        "location_quote": quote[:300],
    }


def paper_sides(identity) -> set[str]:
    """The paper's side: S1's verified "location" (`read_location`) when the run recorded it; a run recorded before that field, as
    before, from the scope words of S1's "service" and "subject"."""
    ident = identity if isinstance(identity, dict) else {}
    if "location_side" in ident:
        return set(SIDES.get(str(ident.get("location_side") or ""), ()))
    return _sides([ident.get("service"), ident.get("subject")])


def differs(book: set[str], paper: set[str]) -> str | None:
    """The mark for a book of one side and a paper of only the other side of a pair, or None."""
    for a, b in PAIRS:
        for mine, theirs in ((a, b), (b, a)):
            if book & {a, b} == {mine} and paper & {a, b} == {theirs}:
                return f"{SCOPE}: {mine} book, {theirs} paper"
    return None


def is_scope(by) -> bool:
    return str(by or "").startswith(SCOPE + ":")


def words(by) -> str | None:
    """The words beside a book (or a point resting on it) marked by this module; None for any other mark."""
    if not is_scope(by):
        return None
    pair = str(by)[len(SCOPE) + 1 :].strip()
    return (
        f"the rule book's own scope differs from this paper's ({pair}, code compared the book's verified scope record with the "
        "paper's scope as the AI read it): its use as basis is to be confirmed"
    )


def why(by) -> str | None:
    """The reason on the run's list in place of "governs ..." for a book marked by this module."""
    said = words(by)
    return (
        said
        and "see also: "
        + said
        + "; not governing for this paper until an engineer confirms"
    )


def marks(identity, book_ids, record_of=None) -> dict[str, str]:
    """{book id: mark} for the books among `book_ids` whose verified scope is the other side of the paper's (`differs`). {} when the
    switch is off, the paper names no scope word, or on any fault. `record_of`: id -> the book's scope record (default
    `applicability.scope_record`)."""
    if not on():
        return {}
    paper = paper_sides(identity)
    if not paper:
        return {}
    if record_of is None:
        from app import applicability

        def record_of(bid):
            got = applicability.scope_record(bid)
            return got[0] if got else None

    out: dict[str, str] = {}
    try:
        for bid in book_ids or ():
            mark = differs(book_sides(record_of(str(bid))), paper)
            if mark:
                out[str(bid)] = mark
    except Exception as exc:  # noqa: BLE001 - no book is marked
        log.info("book scope not read (%s)", type(exc).__name__)
        return {}
    return out
