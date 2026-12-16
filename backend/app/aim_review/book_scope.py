"""A RULE BOOK WHOSE OWN SCOPE IS THE OTHER SIDE OF THE PAPER'S (16 Dec 2026, independent score of a live review of an onshore job
specification: three issued rows and two observations rested on a held welding book whose verified scope record covers offshore
structures only, and the book was used as their basis with nothing said; the reference asks that the mismatch be raised).

THE RULE (code, labelling only): a held rule book on the run's list is marked "scope differs" when
  * the BOOK's own verified scope record (`applicability.scope_record`: the covered equipment terms, each kept only when its quote was
    found in the book) names exactly one side of a pair of mutually exclusive scope words (`PAIRS`: onshore / offshore), and
  * the PAPER's scope as the AI named it when it identified the paper (S1's "service" and "subject"; the AI's reading, so the mark
    says "to be confirmed") names only the OTHER side of that pair.
Whole words only, case folded; a book or a paper naming both sides, or neither, is never marked (no evidence, no mark). Nothing is
removed and nothing is blocked: the mark rides the existing "see also" mark of `book_owner` (`other_owner` with `BY` = the words below):
the writer and the checking engineer see it beside the book and its rules, a comment whose only basis is the book is flagged in its team
note (`focused_basis`), the run record keeps it, the plan says it and the sheet's basis line says it (`words`). A book the paper itself
cites is marked too: the paper citing a book of the other scope is the point to be raised, not a reason to trust the basis.
A RUN WITH S1's "location" (16 Dec 2026, independent score of release af20da95: an onshore paper whose S1 "service" was empty and
whose subject named no side got nothing although 11 lines rested on an offshore-only book; two review rounds then showed that code
cannot judge a quote's meaning by word lists): S1 answers the paper's location (onshore / offshore / both / not stated) with a page and
a quote; code only proves the quote is on the paper (`read_location`). Such a run gets NO book mark from this module: each line resting on
a book whose verified scope names only the other side gets one line in its team note (`team_notes`, head `AI_READING`) with the AI's
side, page and quote shown for the engineer to judge. Never the comment's text, label or verdict; never a contractor or client file. A
run recorded before the field (no "location_side") is marked as before.
No model, no network, no write. Way back: AIM_BOOK_SCOPE_MARK_ENABLED=false (no mark and no note; every run, plan and sheet as before).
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


#: The sides S1's "location" may give (the AI's own word); anything else is "not stated".
SIDES = ("onshore", "offshore", "both")
NOT_STATED = "not stated"


def asks_location() -> bool:
    """S1 asks the paper's location only on the connected Claude app's lane (where live reviews run) with the switch on: the Claude
    API and the local model send S1 exactly as main and keep the older rule (service and subject; no "location_side")."""
    from .host_model import in_host_run

    return on() and in_host_run()


def read_location(answer, pages: dict) -> dict:
    """The run identity's fields from S1's "location" answer: `location_side` (the AI's own onshore / offshore / both, or "not
    stated"), and the page and quote code found it on. Code judges nothing of the quote's meaning (REVIEW.md: code cannot prove what a
    sentence means); it only proves the quote is on the paper (the hinted page first, then any page). Not found: "not stated" with no
    page and no quote."""
    if not asks_location():
        return {}  # not asked (switch off, or the API or local lane): nothing is recorded, the run as before
    none = {"location_side": NOT_STATED, "location_page": None, "location_quote": ""}
    if not isinstance(answer, dict):
        return none
    side = str(answer.get("side") or "").strip().lower()
    quote = str(answer.get("quote") or "").strip()
    if side not in SIDES or not quote:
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
        "location_quote": quote,  # whole: shortened only with a mark (`team_note`)
    }


#: The longest quote the team note shows whole; a longer one is shortened WITH a mark naming its page.
QUOTE_AT_MOST = 300
#: The head of the team note (`team_notes`): an AI reading, never a code finding.
AI_READING = "AI reading, to be checked"


def team_note(identity, book_side: str, book_name: str) -> str | None:
    """The team-note line for a point resting on a rule book whose verified scope record names only `book_side`, when the AI read
    this paper's location as only the other side with a quote code found on the paper; None otherwise. The quote is shown so the
    engineer judges it (the note's parts are joined by "; ", so a semicolon in the quote is shown as a comma)."""
    ident = identity if isinstance(identity, dict) else {}
    side, page = str(ident.get("location_side") or ""), ident.get("location_page")
    quote = str(ident.get("location_quote") or "").replace(";", ",").strip()
    if side not in ("onshore", "offshore") or not isinstance(page, int) or not quote:
        return None
    if (
        len(quote) > QUOTE_AT_MOST
    ):  # never cut without a visible mark (owner's completeness rule); "; " would split the note
        quote = (
            quote[:QUOTE_AT_MOST].rstrip()
            + f" [quote shortened, full quote on page {page}]"
        )
    if not any({side, book_side} == set(pair) for pair in PAIRS):
        return None
    return (
        f'{AI_READING}: this paper\'s scope reads {side} (page {page}: "{quote}"), rule book {book_name or "(unnamed)"} applies '
        f"to {book_side}. Use as basis, to be confirmed."
    )


def team_notes(lines: list[dict], identity, record_of=None) -> list[dict]:
    """The run's lines, each resting on a book whose verified scope record names only one side (`book_sides`) given `team_note` in its
    code note (the team file's note; never the comment, the label, the verdict or a contractor or client file). Only for a run
    whose identity holds the verified location (`read_location`); the lines unchanged when the switch is off or on any fault."""
    ident = identity if isinstance(identity, dict) else {}
    if not on() or "location_side" not in ident or not lines:
        return lines
    if record_of is None:
        from app import applicability

        def record_of(bid):
            got = applicability.scope_record(bid)
            return got[0] if got else None

    from .verify import _whole_notes

    whole, sides = _whole_notes(), {}
    try:
        for ln in lines:
            bid = str(ln.get("book_document_id") or "")
            if not bid or ln.get("code_note") in whole:
                continue  # a note that is the line's whole content (not judged, ...) is never extended
            if bid not in sides:
                sides[bid] = book_sides(record_of(bid))
            only = sides[bid]
            note = (
                team_note(ident, next(iter(only)), str(ln.get("standard") or ""))
                if len(only) == 1
                else None
            )
            if note:
                ln["code_note"] = "; ".join(
                    x for x in (ln.get("code_note") or "", note) if x
                )
    except Exception as exc:  # noqa: BLE001 - the notes made so far stay; nothing else changes
        log.info("book scope team note not made (%s)", type(exc).__name__)
    return lines


def paper_sides(identity) -> set[str]:
    """The scope words the paper's identity (S1's "service" and "subject") names."""
    ident = identity if isinstance(identity, dict) else {}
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
    if not on() or (isinstance(identity, dict) and "location_side" in identity):
        return {}  # a run with S1's location: its scope reading is a team note only (`team_notes`), never a book mark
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
