"""A "BLANK" ONLY WITH PROOF, AN ANSWER CODE FOUND IS NEVER ISSUED AS MISSING, A CLAUSE ONLY WHEN THE BOOK PRINTS ONE (independent
reader's marks of a live datasheet CRS, 7 Dec 2026: on the rows whose rule book is held, 3 WRONG; card rule
`aim_review_card.RULE_PROVEN_BLANK`). Applied to a review's points before they are grouped (`aim_review_to_confirm.split_lines`).

  * PROVEN BLANK. The code-written card "Please state the value the paper leaves blank or marks to be confirmed: <field>" said a
    FILLED field was blank (the field held a material), listed SECTION HEADINGS as blank values, and spoke over the AI's own
    specific request. A point now joins that card (`aim_review_one_finding.blank`) only when code proves, for EVERY name of its
    field (the names a ";" separates), that the paper leaves the value open: the name stands in the point's verified quote, and
    (a) the quote's words after it mark the value open (`blank_markers.value_left_open`: TBA, "By Vendor" with no figure, a fill-in
    line or star) and point to no note, or (b) nothing follows it in the quote and, on the page's stored text, EVERY line that holds
    the name holds after it only such a mark, or nothing, with an empty value cell after it: the next line is fill-in ink, or it is
    empty and the line after it is the next row's bare number. A heading has no value cell (its next line is the next row, or a
    paragraph); a field whose name is not in the quote (a heading, a section, another field) and a field with any value after its
    name are not proven. Without proof the point keeps its own words: it is still asked, as the AI wrote it, and still cut one row
    per field (`aim_review_one_finding.left_open`). A missed card is weak; a false "blank" is wrong.
  * THE SAME POINT, ANSWERED. The whole-paper check (`aim_review.answered`) proved some lines of a point answered: the paper gives
    the value elsewhere (a note), with a quote code found on that page. A line of the SAME point (same checklist item, same field,
    word for word the same comment) that the check never saw (it does not offer a value left open) was still issued as missing.
    It now carries the same answer ("answered: as line N ..., on page P"): never sent, shown on All points with the place. Only
    when the answer stands on a page none of the point's lines stands on (an answer elsewhere on the paper, not one sheet's cell).
  * A CLAUSE THE BOOK PRINTS. The run's clause check (`aim_review.verify.clause_in_book`) no longer counts a number standing alone
    in a table of figures (`aim_review.table_figures`). A review stored before that change loses a clause its book prints ONLY as
    such a table cell: the clause is blank and the note says "clause number not confirmed in the book" (never a claim that the book
    lacks it). Every other stored clause stays as the run's own check left it.

A review SIGNED before this rule keeps every comment and file byte for byte (its sign-off records the rules it was signed under).
Pure code on the stored points and the stored page text: no model, no network, no write.
"""

from __future__ import annotations

import re
import sqlite3

from . import aim_review, blank_markers
from .aim_review.table_figures import BARE_FIGURE
from .aim_review_card import RULE_PROVEN_BLANK as RULE

#: The point's key for code's decision on a blank-shaped point (`aim_review_one_finding.blank` reads it): True proven, False not.
PROVEN = "blank_proven"
#: A value cell left empty but for fill-in ink: underscores, stars or a run of dots, nothing else (a sentence's full stop is no ink).
_INK = re.compile(r"^(?=.*(?:[_*]|\.\.))[\s_*.]+$")
#: Words that point to another place for the value ("Note 4", "see", "refer to"): the value may stand there, so no proof of a blank.
_POINTER = re.compile(
    r"\b(?:notes?|see|refer|ref|para(?:graph)?|clause|section|table|annex|appendix|sheet|page)\b",
    re.IGNORECASE,
)
#: The page of a whole-paper answer in its note ('answered: the paper covers ... on page 5: "..."').
_ANSWER_PAGE = re.compile(r'\bon page (\d+): "')


def on(rules) -> bool:
    return RULE in tuple(rules or ())


def apply(conn, run: dict, rows: list[dict], points: list[dict], rules) -> None:
    """Under `RULE`: the clause check of every point (`clauses`), the answer of a point's lines on its other lines
    (`answered_same_point`), and code's proof on every blank-shaped point (`prove_blanks`). Changes the points in place."""
    if not on(rules):
        return
    clauses(conn, rows, points)
    answered_same_point(points)
    prove_blanks(conn, run, points)


# ------------------------------------------------------------------ proven blank


def names(field) -> list[str]:
    """The names a field holds: the parts a ";" separates, spacing made single ("Bellows; Max. back pressure" -> two names). A
    "/" is part of a name ("MAKE / MFR. MODEL NO." is one field)."""
    return [" ".join(n.split()) for n in str(field or "").split(";") if n.strip()]


def _name_re(name: str, gap: str) -> re.Pattern:
    """The name as a whole name (no letter or digit joined to either end), case ignored, its words `gap`-separated."""
    return re.compile(
        r"(?<![^\W_])" + gap.join(map(re.escape, name.split())) + r"(?![^\W_])",
        re.IGNORECASE,
    )


def _marked_open(rest: str) -> bool:
    """The words after the name mark the value open (a pending marker, a who-supplies note with no figure, fill-in ink), and point
    to no other place (a note) where the value may stand."""
    rest = rest.strip()
    if not rest or _POINTER.search(rest):
        return False
    return bool(_INK.match(rest)) or blank_markers.value_left_open(rest)


def _lines_after(text: str, end: int, n: int) -> list[str]:
    """The next `n` lines after the line ending at `end` (fewer at the end of the page)."""
    return text[end + 1 :].split("\n")[:n] if end < len(text) else []


def _cell_empty(text: str, end: int) -> bool:
    """The value cell after a label line that ends at `end` is empty: the next line is fill-in ink, or it is empty and the line
    after it is the next row's bare number (a form's empty cell, never a heading followed by its paragraph)."""
    after = _lines_after(text, end, 2)
    if not after:
        return False
    if after[0].strip():
        return bool(_INK.match(after[0]))
    return len(after) > 1 and bool(BARE_FIGURE.match(after[1]))


def _page_empty(name: str, text: str) -> bool:
    """Every line of the page that holds the name holds nothing after it but an open mark, or nothing at all with an empty value
    cell after it (`_cell_empty`). No such line, or any line with a value after the name: not proven."""
    found = list(_name_re(name, r"[ \t]+").finditer(text or ""))
    if not found:
        return False
    for m in found:
        end = text.find("\n", m.end())
        end = len(text) if end < 0 else end
        rest = text[m.end() : end]
        if not (_marked_open(rest) if rest.strip() else _cell_empty(text, end)):
            return False
    return True


def _name_open(name: str, quote: str, page_text: str) -> bool:
    found = list(_name_re(name, r"\s+").finditer(quote))
    if not found:
        return False  # the quote does not show this field's own place (a heading, a section, another field)
    rest = quote[found[-1].end() :]
    return _marked_open(rest) if rest.strip() else _page_empty(name, page_text)


def proven_blank(p: dict, page_text: str) -> bool:
    """Code's proof that the paper leaves the value of EVERY name of the point's field open (see the module)."""
    quote = " ".join(str(p.get("quote") or "").split())
    if not quote or p.get("quote_unverified") or p.get("page") is None:
        return False
    got = names(p.get("field"))
    return bool(got) and all(_name_open(n, quote, page_text) for n in got)


def _page_texts(conn, paper_id) -> dict[int, str]:
    from . import agent_review_standards

    return dict(agent_review_standards.read_book(conn, str(paper_id)).pages)


def prove_blanks(conn, run: dict, points: list[dict]) -> None:
    """Every point on a value left open (`aim_review_one_finding.left_open`) gets code's proof under `PROVEN`."""
    from .aim_review_one_finding import left_open

    shaped = [p for p in points if left_open(p)]
    if not shaped:
        return
    pages = _page_texts(conn, run["paper_document_id"])
    for p in shaped:
        p[PROVEN] = proven_blank(p, pages.get(p["page"]) or "")


# ------------------------------------------------------------------ the same point, answered


def _words(text) -> str:
    return " ".join(str(text or "").split())


def _answer_page(note) -> int | None:
    for part in str(note or "").split(";"):
        if part.strip().startswith(f"{aim_review.ANSWERED}:"):
            got = _ANSWER_PAGE.search(part)
            return int(got.group(1)) if got else None
    return None


def answered_same_point(points: list[dict]) -> None:
    """A line of the same point (checklist item, field as written, comment word for word) as a line the whole-paper check answered
    on a page none of the point's lines stands on carries that answer too: never sent, on All points with the place. Only a line the
    check itself could take off (a Question, an AI opinion or a Not met that code compared nothing on, `_carries`)."""
    from .aim_review_one_finding import field_of

    groups: dict[tuple, list[dict]] = {}
    for p in points:
        if p.get("item_id") and _words(p.get("comment")):
            key = (p["item_id"], field_of(p), _words(p.get("comment")))
            groups.setdefault(key, []).append(p)
    for group in groups.values():
        own_pages = {p.get("page") for p in group}
        source = next(
            (
                p
                for p in group
                if (pg := _answer_page(p.get("code_note"))) is not None
                and pg not in own_pages
            ),
            None,
        )
        if source is None:
            continue
        page = _answer_page(source.get("code_note"))
        for p in group:
            if _carries(p) and aim_review.ANSWERED not in _note_words(p):
                said = f"{aim_review.ANSWERED}: as line {source['n']} (the same point in the same words), the paper covers it on page {page}"  # fmt: skip
                p["code_note"] = "; ".join(x for x in (p.get("code_note"), said) if x)


def _carries(p: dict) -> bool:
    """May this line carry another line's answer: a label the whole-paper check offers (`answered.OFFERED_LABELS`), nothing code
    compared (a code verdict is never taken off), not answered already."""
    from .aim_review.answered import OFFERED_LABELS

    return (
        p.get("label") in OFFERED_LABELS
        and not p.get("compare_result")
        and not p.get("compare_kind")
        and _answer_page(p.get("code_note")) is None
    )


def _note_words(p: dict) -> set[str]:
    return {
        x.split(":", 1)[0].strip() for x in str(p.get("code_note") or "").split(";")
    }


# ------------------------------------------------------------------ a clause the book prints


def _candidate_pages(conn, book: str, number: str) -> dict[int, str]:
    """The book's pages whose text holds `number` (the stored text; a page with none: its recognised text), as `read_book` reads
    them. `clause_in_book` finds a number only on a page that holds it, so no other page can change its answer."""
    like = f"%{number}%"
    out = {int(n): t or "" for n, t in conn.execute(
        "SELECT page_no, text FROM pages WHERE document_id = ? AND text LIKE ?", (book, like))}  # fmt: skip
    try:
        for n, t in conn.execute(
            "SELECT o.page_no, o.text FROM page_ocr o WHERE o.document_id = ? AND o.error IS NULL AND o.text LIKE ? AND NOT "
            "EXISTS (SELECT 1 FROM pages p WHERE p.document_id = o.document_id AND p.page_no = o.page_no AND "
            "TRIM(COALESCE(p.text, '')) <> '')",
            (book, like),
        ):
            out.setdefault(int(n), t or "")
    except (
        sqlite3.Error
    ):  # an old database without the table: the pages table stands alone
        pass
    return out


def _table_only(conn, book: str, clause: str, number: str) -> bool:
    """The book prints `clause` only as a cell of a table of figures: the check before `table_figures` finds it, the check now does
    not. A book with no page holding the number (not held, not read) proves nothing: False."""
    from .aim_review.verify import clause_in_book

    pages = _candidate_pages(conn, book, number)
    return clause_in_book(clause, pages, table_cells=True) and not clause_in_book(
        clause, pages
    )


def clauses(conn, rows: list[dict], points: list[dict]) -> None:
    """Each point whose STORED line cites a numbered clause that its book prints only as a cell of a table of figures (`_table_only`)
    loses that clause (for every viewer: `has_clause` too); where the viewer sees the book the note says CLAUSE_NOT_FOUND. Any other
    clause is left as stored (the run's own check, `verify.keep_clause_if_found`, already decided it)."""
    from .aim_review.verify import _LEAD_WORD, _NUMBER, CLAUSE_NOT_FOUND

    seen: dict[tuple[str, str], bool] = {}
    for p in points:
        row = rows[p["n"] - 1] if 0 < p["n"] <= len(rows) else {}
        book, clause = (
            str(row.get("book_document_id") or ""),
            " ".join(str(row.get("clause") or "").split()),
        )
        number = _NUMBER.match(_LEAD_WORD.sub("", clause))
        if not book or not number:
            continue
        if (book, clause) not in seen:
            seen[(book, clause)] = _table_only(conn, book, clause, number.group(0))
        if not seen[(book, clause)]:
            continue
        p["clause"], p["has_clause"] = "", False
        if p.get("book_document_id") and CLAUSE_NOT_FOUND not in str(
            p.get("code_note") or ""
        ):
            p["code_note"] = "; ".join(
                x for x in (p.get("code_note"), CLAUSE_NOT_FOUND) if x
            )
