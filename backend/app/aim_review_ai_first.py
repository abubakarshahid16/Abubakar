"""AI-FIRST OUTPUT (owner decision of 7 Dec 2026, "AI-first engineering review"): the AI does the interpretation, the verdicts, the
wording and the grouping; code never rewrites, suppresses, splits, merges, reclassifies or overrides an AI conclusion after the AI
wrote it. Code's checks stay, as FLAGS: words in the team note and the team file, never an edit, a hold or a removal. Card rule
`aim_review_card.RULE_AI_FIRST`, in force only while its way-back switch is on (CRS_AI_FIRST_ENABLED); under it the card rules that
rewrite, regroup or hold (`aim_review_card.AI_FIRST_BYPASSES`) are not in force. A review signed before it keeps its files byte for
byte (its sign-off recorded the rules it was signed under). Applied at read time to the stored lines: nothing is written.

  * THE LINE AS THE AI WROTE IT (`points`): a code check that kept a line off the sheet or held it for the engineer (`FLAGGED`: asks
    nothing by code's word list, the quote support reader's doubt, a stated value whose quote code did not find, an answer that may be
    in a part not read, two items code set apart, an answer on the line's own page) is a flag: the line is sent as the AI wrote it.
    The second reader's disagreement never relabels: the FIRST reader's label stands and the line carries the UNRESOLVED DISCREPANCY
    flag (read from the stored note, the same for every viewer). A comment the whole-paper check cut keeps its full text, flagged. A
    page reading in doubt, or a held clause about something else (`aim_review_held_quality.decide`), is a flag, never a hold or a new
    source. Kept as they were: what the AI itself concluded (its editor's "repeats" or "paper states otherwise", the whole-paper
    check's answer, its own Met or Does not apply, which wait for the engineer as before), code's own number comparisons (another
    lane), a line never judged, and the placeholder of a cited book not held (a code line, listed on the first sheet).
  * WHAT AN ENGINEER DECIDED STAYS AS DECIDED (`_decided`): every group an engineer already decided is rebuilt first, in the part it
    was decided in; one decided on the earlier sheet keeps that sheet's row, words and all; a decision is never taken off its row.
  * GROUPING ONLY WHERE THE AI GROUPED (`groups`), for the other lines: one row per sent line, except the lines the review's editor
    (S5) marked as one point, the lines the issue record joined as one issue (`aim_review_issue_join`: the same verified quote the
    model cited for one requirement, on every lane; architecture step 3) and the rows the CRS editor pass joined (never its moves
    into a code-composed list). A joined row keeps every line's own words.
  * THE AI'S OWN WORDS AND CLASS (`add`): "We ask" is the line's own comment (a joined row: every line's own words, each once); no
    template, no "shall" made "should", no sentence put before it (a paper COMPANY issued is still headed and worded for COMPANY,
    who answers it; an AI Met or Does not apply waiting for the engineer is worded as before, `aim_review_to_confirm.ask`). The class
    is the AI's own label as it stands, one for one (`severity_of`): never raised or lowered by code's reading of the content. Under
    card rule `K.RULE_STORED_SEVERITY` the AI's own stored severity ("must fix", "should fix") is the class; a row shown lower (a
    value left open, a point to confirm, code's own Pass) says so in a visible flag (`lower_than_stored`).
"""

from __future__ import annotations

from collections import Counter

from . import aim_review
from . import aim_review_card as K
from . import aim_review_wording as wording
from .aim_review import comment_bar as CB
from .aim_review.clause_flag import TABLE_ONLY, table_only
from .aim_review.verify import CLAUSE_NOT_FOUND

RULE = K.RULE_AI_FIRST
#: The part a code check's mark becomes: "flag: <the mark as stored>" (no longer a hold or a not-sent note).
FLAG = "flag"
#: The marks of code's checks that held a line or kept it off the sheet, with the flag's plain words.
FLAGGED = {
    aim_review.NO_ASK: "asks nothing by code's word list",
    aim_review.QUOTE_NOT_SHOWN: "the quote may not show the claim (support reader)",
    aim_review.STATED_NOT_VERIFIED: "the stated value's quote was not found by code",
    aim_review.MAY_BE_UNREAD: "the answer may be in a part of the paper not read",
    aim_review.DIFFERENT_ITEMS_HELD: "two different equipment items (code)",
    aim_review.DIFFERENT_ITEMS: "two different equipment items (code)",
    aim_review.OWN_PLACE_ANSWER: "the paper may state it on its own page (whole-paper check)",
    aim_review.QUOTE_NOT_FOUND: "code did not find the quote on the page, for the engineer to check",
    CLAUSE_NOT_FOUND: CLAUSE_NOT_FOUND,
}
DISCREPANCY = "UNRESOLVED DISCREPANCY: the two readers differ (first reader's label kept; for human review)"
CUT_KEPT = "the whole-paper check found part of it answered; the AI's full text is kept"
READING = "the page reading may be garbled"
JUDGMENT = "the cited clause may be about something else"
VALUE_NOT_SHOWN = "no code-verified quote shows the stated value"
NO_WORDS = "the AI wrote no request for this row"
#: AN ISSUED ROW IS NEVER EMPTY (real-paper baseline of 22 Dec 2026: 33 issued rows had no words). A sent point whose AI comment has
#: no words (`asks.has_no_words`, or only code's absence filler with no field, page or quote: `asks.only_code_filler`) was held by
#: the `no_ask` mark; the AI-first flagging made that mark a flag and the point went out as an empty row. Now such a point is issued
#: with its CHECKLIST ITEM's own words (what to check, else the item's topic) after `ITEM_ASK`, with its page and quote, flagged
#: `ITEM_WORDS`; with no item words either, it is not issued and is counted under `NOT_ISSUED_NO_WORDS` (M + K = N). In force under the
#: card rule `aim_review_card.RULE_NO_EMPTY_ROWS` only: a review signed before it keeps its files byte for byte.
ITEM_ASK = "Please confirm this check:"
#: Said in place of the item's words to a viewer who may not open every rule book of the run (`_may_open_every_book`): same row.
WITHHELD = "withheld"
WITHHELD_ASK = "Please confirm this check (details withheld: it rests on a rule book you may not open)."
ITEM_WORDS = "AI, to be checked: the AI wrote no words for this point; the row shows its checklist item's own words"
#: The point's key holding its item's words (set by `_no_words`, read by `card`).
ITEM_KEY = "item_words"
#: The point's key and reason of a point with no words from the AI or its checklist item: kept on All points, never issued.
NOT_ISSUED = "not_issued"
NOT_ISSUED_NO_WORDS = "no words from the review or its checklist item"


def on(rules) -> bool:
    return RULE in tuple(rules or ())


def _flag(p: dict, words: str) -> None:
    if words not in p.setdefault("flags", []):
        p["flags"].append(words)


# ------------------------------------------------------------------ the line as the AI wrote it


def _reflag(p: dict) -> None:
    """Each part of the point's note that is a code check's hold or not-sent mark (`FLAGGED`) becomes "flag: <part>" and a flag."""
    parts = [x.strip() for x in str(p.get("code_note") or "").split(";") if x.strip()]
    out = []
    for x in parts:
        head = x.split(":", 1)[0].strip()
        if head in FLAGGED or x in FLAGGED:
            _flag(p, FLAGGED.get(head) or FLAGGED[x])
            x = f"{FLAG}: {x}"
        out.append(x)
    p["code_note"] = "; ".join(out)


def _partly_flag(p: dict) -> None:
    """The quote support reader judged the quote to show only part of the claim: a flag on the card and the team file (a label,
    never a hold; the stored note stays as it is)."""
    from .aim_review.support import PARTLY_FLAG, PARTLY_NOTE

    parts = {x.strip() for x in str(p.get("code_note") or "").split(";")}
    if PARTLY_NOTE in parts:
        _flag(p, PARTLY_FLAG)


#: The flag on an issued row whose clause, subject and page are another issued row's (code finds identical values; the AI's own
#: grouping stays, nothing is joined by code).
SAME_CLAUSE = "same clause as row {rows}"


def _same_clause(comments: list[dict]) -> None:
    """Flag (in place) each issued row that has the same rule book, clause, field and page as another issued row: "same clause as
    row N" (the others' numbers). Values compared after folding spaces and case; a row with no clause or no page is never matched."""
    def key(c: dict):
        fold = lambda v: " ".join(str(v or "").split()).lower()  # noqa: E731
        k = (fold(c.get("standard")), fold(c.get("clause")), fold(c.get("field")), c.get("page"))
        return k if k[0] and k[1] and k[2] and k[3] is not None else None

    groups: dict = {}
    for c in comments:
        if (k := key(c)) is not None:
            groups.setdefault(k, []).append(c)
    for members in groups.values():
        if len(members) < 2:
            continue
        for c in members:
            others = [str(m["n"]) for m in members if m is not c]
            _flag(c, SAME_CLAUSE.format(rows=", ".join(others)))


def _first_reader(p: dict, row: dict) -> None:
    """The second reader never relabels: the first reader's label (from the STORED note) stands, flagged as a discrepancy."""
    from .aim_review_store import shown_label

    found = K._NOTE.search(str(row.get("code_note") or ""))
    if not found:
        return
    first = found.group("first").strip()
    if first in aim_review.LABELS and first != p.get("label"):
        p["label"] = first
        p["shown_label"] = shown_label(
            first,
            row.get("code_compare_json"),
            bool(row.get("deferred")),
            row.get("code_note") or "",
        )
    _flag(p, DISCREPANCY)


def _uncut(p: dict, row: dict) -> None:
    """A comment the whole-paper check cut keeps the AI's full text (never for a book the viewer may not open: its words are masked)."""
    from .aim_review.answered import cuts_of

    cuts = cuts_of(row.get("code_note"))
    if cuts and p.get("standard") != _hidden_words():
        p["comment"] = cuts[0]["before"]
        _flag(p, CUT_KEPT)


def _hidden_words() -> str:
    from .aim_review_view import HIDDEN_BOOK_WORDS

    return HIDDEN_BOOK_WORDS


def _table_clauses(conn, rows: list[dict], points: list[dict]) -> None:
    """A STORED line whose clause number the book prints only as a figure in a table is flagged (`clause_flag.table_only`), never
    changed; a line whose note is its whole content (never judged) is left as it is."""
    from .aim_review.verify import _whole_notes

    seen: dict[tuple[str, str], bool] = {}
    for p in points:
        row = rows[p["n"] - 1] if 0 < p["n"] <= len(rows) else {}
        key = (
            str(row.get("book_document_id") or ""),
            " ".join(str(row.get("clause") or "").split()),
        )
        if not all(key) or row.get("code_note") in _whole_notes():
            continue
        if key not in seen:
            seen[key] = table_only(conn, *key)
        if seen[key]:
            _flag(p, TABLE_ONLY)


def wordless(p: dict) -> bool:
    """The line's own AI comment holds no words (`asks.has_no_words`), or only code's absence filler with no field, page or quote
    (`asks.only_code_filler`): the same two tests that set its `no_ask` mark when the review ended. `_no_words` reads it on the
    STORED line, so it is the same for every viewer."""
    from .aim_review.asks import has_no_words, only_code_filler

    return has_no_words(p) or only_code_filler(p)


def _item_words(item: dict | None, line: dict) -> str:
    """The checklist item's own words for a point the AI gave none: its "what to check", else its topic (never the generic topic of
    an always-on item)."""
    words = " ".join(str((item or {}).get("what_to_check") or "").split())
    if not words:
        topic = " ".join(str(line.get("topic") or "").split())
        words = "" if topic.strip().lower() == K.ALWAYS_TOPIC else topic
    return words


def _may_open_every_book(conn, run: dict, rows: list[dict], items: dict, scope) -> bool:
    """The viewer may open EVERY rule book of the run, by id (REVIEW.md #2277 / #2216: AI text written from a book is withheld whole
    from a viewer who may not open it, never by swapping names): the run's list, each line's own and named books, and each checklist
    item's book. A book no longer held counts as one not opened. No viewer (`scope` None: the app's own counting): every book."""
    if scope is None:
        return True
    from .aim_review_view import _json, _named_books

    ids = {
        str(b.get("id") or "") if isinstance(b, dict) else str(b or "")
        for b in _json(run.get("books_json"), [])
    }
    for r in rows:
        ids.add(str(r.get("book_document_id") or ""))
        ids |= {str(b.get("id") or "") for b in _named_books(r)}
    ids |= {str(it.get("book_id") or "") for it in items.values()}
    for doc_id in sorted(ids - {""}):
        held = conn.execute(
            "SELECT 1 FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        if held is None or not scope.may_read(doc_id):
            return False
    return True


def _no_words(
    conn, run: dict, rows: list[dict], points: list[dict], scope=None
) -> None:
    """Each sent point whose STORED AI comment has no words (`wordless`; not a to-confirm point, which has its own ask) gets its
    checklist item's words (`ITEM_KEY`; `card` uses them and flags `ITEM_WORDS`), or `WITHHELD` for a viewer who may not open every
    book of the run (`_may_open_every_book`): the same row and the same counts. With no item words, its `no_ask` mark is put back (not
    sent, kept on All points) and it is counted as not issued (`NOT_ISSUED`), unless an engineer already decided it: a decision is
    never taken off its row. Decided on the stored item and line, the same for every viewer."""
    from . import aim_review_held_quality as HQ
    from .aim_review_signed_groups import _signed_groups
    from .aim_review_to_confirm import kind as to_confirm_kind

    def stored(p: dict) -> dict:
        return rows[p["n"] - 1] if 0 < p["n"] <= len(rows) else p

    empty = [
        p
        for p in points
        if aim_review.sendable(p) and wordless(stored(p)) and to_confirm_kind(p) is None
    ]
    if not empty:
        return
    decided = {
        n
        for groups in _signed_groups(conn, run["run_id"]).values()
        for lines in groups
        for n in lines
    }
    items = HQ.items_of(conn, run)
    open_all = _may_open_every_book(conn, run, rows, items, scope)
    for p in empty:
        words = _item_words(items.get(str(p.get("item_id") or "")), stored(p))
        if words:
            p[ITEM_KEY] = words if open_all else WITHHELD
        elif p["n"] not in decided:  # a decided row keeps its row, as it was decided
            mark = f"{aim_review.NO_ASK}: {NOT_ISSUED_NO_WORDS}"
            p["code_note"] = "; ".join(x for x in (p.get("code_note"), mark) if x)
            p[NOT_ISSUED] = NOT_ISSUED_NO_WORDS


def points(conn, run: dict, rows: list[dict], points: list[dict], rules, scope=None):
    """(the points as the AI wrote them, the cited-not-held list, the reading-quality decisions): see the module. `scope`: the viewer
    (`_no_words`)."""
    from . import aim_review_held_quality as HQ
    from . import aim_review_to_confirm as TC

    for p in points:
        row = rows[p["n"] - 1] if 0 < p["n"] <= len(rows) else {}
        _first_reader(p, row)
        _uncut(p, row)
        _reflag(p)
        _partly_flag(p)
        for words in (
            CB.checker_flags(p.get("code_note")) + CB.route_flags(p.get("code_note"))
        ):  # the checker challenged the writer's bar, or an observation was routed: a flag
            _flag(p, words)
    _table_clauses(conn, rows, points)
    if K.RULE_NO_EMPTY_ROWS in tuple(
        rules or ()
    ):  # a review signed before the rule keeps its files byte for byte
        _no_words(conn, run, rows, points, scope)
    decided = HQ.decide(conn, run, rows)
    for p in points:
        if p["n"] in decided["reading"] or p["n"] in decided.get("noted", ()):
            _flag(p, READING)
        if p["n"] in decided["judgment"]:
            _flag(p, JUDGMENT)
    points, cited = TC.split(points, rules)
    return (
        points,
        (HQ.rename_cited(cited, rows, decided) if cited is not None else None),
        decided,
    )


# ------------------------------------------------------------------ grouping only where the AI grouped


def _ai_groups(members: list[dict]) -> list[dict]:
    """One row per line, but the lines the review's editor (S5) marked as one point make one row, each line's own words kept."""
    from .aim_review_view import _same_point

    groups: dict[object, list[dict]] = {}
    for p in sorted(members, key=lambda m: m["n"]):
        mark = p.get("same_point_as")
        groups.setdefault(
            ("s5", mark) if isinstance(mark, int) else ("line", p["n"]), []
        ).append(p)
    out = []
    for ms in groups.values():
        if len(ms) == 1:
            out.append(
                {
                    **ms[0],
                    "lines": [ms[0]["n"]],
                    "pages": [ms[0]["page"]] if ms[0]["page"] is not None else [],
                }
            )
        else:
            out.append(_same_point(ms))
    return sorted(out, key=lambda g: g["n"])


#: The mark on a row rebuilt as the earlier code showed it when an engineer decided it (its card fields are already set: `add` keeps them).
AS_DECIDED = "decided_as_before"


def _ai_first_decided(conn, run_id: str) -> set[tuple[str, tuple[int, ...]]]:
    """{(part, lines)} of the groups whose latest decision was made on a row shown with the AI's own words (`SHOWN_AI_FIRST`)."""
    import sqlite3

    from .aim_review_decisions import SHOWN_AI_FIRST, marked
    from .aim_review_store import DECISIONS

    try:
        rows = conn.execute(
            f"SELECT d.part, d.comment_key, d.original FROM {DECISIONS} d WHERE d.run_id = ? AND d.decided_at = (SELECT MAX("
            f"e.decided_at) FROM {DECISIONS} e WHERE e.run_id = d.run_id AND e.part = d.part AND e.comment_key = d.comment_key)",
            (run_id,),
        ).fetchall()
    except sqlite3.Error:  # no decisions table: nothing decided
        return set()
    return {
        (
            r["part"],
            tuple(
                sorted(
                    int(n)
                    for n in str(r["comment_key"]).split(",")
                    if n.strip().isdigit()
                )
            ),
        )
        for r in rows
        if marked(r["original"], SHOWN_AI_FIRST)
    }


def _as_before(
    conn, run: dict, points: list[dict]
) -> dict[tuple[str, tuple[int, ...]], dict]:
    """{(part, lines): row} of the review as the earlier code shows it (the rules with the AI-first switch off), card fields set, for
    the SAME viewer (a line whose book this viewer may not open is built hidden again, `aim_review_view.line_view`)."""
    from . import aim_review_store
    from . import aim_review_view as V
    from .aim_review_signed_groups import groups as before_groups
    from .aim_review_signoff import _company_rule
    from .aim_review_to_confirm import split_lines

    # the rules exactly as the switch-off path has them (`aim_review_signoff.card_rules`): a paper COMPANY issued keeps its wording
    rules = K.rules_in_force(ai_first=False) + _company_rule(conn, run["run_id"])
    hidden = {p["n"] for p in points if p.get("standard") == V.HIDDEN_BOOK_WORDS}
    rows = aim_review_store.lines(conn, run["run_id"])
    pts = [V.line_view(r, i, i in hidden) for i, r in enumerate(rows, 1)]
    pts = split_lines(conn, run, rows, pts, rules)[0]
    comments, confirmations = before_groups(conn, run, pts, rules)
    K.add(comments, confirmations, pts, rules)
    return {
        (part, tuple(sorted(c.get("lines") or [c["n"]]))): {**c, AS_DECIDED: True}
        for part, group in (("comment", comments), ("confirmation", confirmations))
        for c in group
    }


def _decided(
    conn, run: dict, points: list[dict]
) -> tuple[dict[str, list[dict]], set[int]]:
    """({part: the groups an engineer already decided, rebuilt as they were decided}, their lines). Every decided group (up to the
    latest sign-off, `aim_review_signed_groups._signed_groups`) whose lines are all still sent and in no newer decided group is kept
    in the part it was decided in: one decided on a row with the AI's own words (`SHOWN_AI_FIRST`) rebuilt from its lines
    (`aim_review_signed_groups._rebuilt`); one decided on a row the earlier code showed is that row, words and all (`_as_before`), or,
    where that code no longer makes it, rebuilt from its lines. A recorded decision or an engineer's edit never falls off its row, and
    keeps the words it was decided on (F, 27 Nov 2026; reviewer of #2184): the AI's grouping applies only to the other lines.

    WAY BACK: a decision made with the switch on, on a row whose line the earlier rules hold (for example an "asks nothing" mark), is
    hidden when the switch is turned off (the earlier rules do not send that line) and returns when it is turned on again; nothing is
    lost from the database."""
    from .aim_review_merge import clause_merge_for
    from .aim_review_signed_groups import _rebuilt, _signed_groups

    decided = _signed_groups(conn, run["run_id"])
    kept: dict[str, list[dict]] = {"comment": [], "confirmation": []}
    if not decided:
        return kept, set()
    mine = _ai_first_decided(conn, run["run_id"])
    before = None
    by_n = {p["n"]: p for p in points}
    sendable = {p["n"] for p in points if aim_review.sendable(p)}
    used: set[int] = set()
    for part in ("comment", "confirmation"):
        for lines in decided.get(part, []):
            key = (part, tuple(lines))
            if used & set(lines):
                continue
            row = None
            if key not in mine:
                before = _as_before(conn, run, points) if before is None else before
                row = before.get(key)
            if row is None and all(n in sendable for n in lines):
                row = _rebuilt([by_n[n] for n in lines], clause_merge_for(run))
            if row is not None:
                kept[part].append(row)
                used |= set(lines)
    return kept, used


def groups(conn, run: dict, points: list[dict], rules) -> tuple[list[dict], list[dict]]:
    """(comments, confirmations): first every group an engineer already decided, as it was decided (`_decided`); then the other sent
    lines, a line that only asks to confirm a stated value (or that the AI alone read as met or not applying) a confirmation as before,
    grouped only where the AI grouped (`_ai_groups`, then the CRS editor pass's JOINS, which never touch a decided group)."""
    from . import (
        aim_review_editor_pass,
        aim_review_issues,
        aim_review_to_confirm,
        evidence_authority,
    )
    from . import aim_review_issue_join as issue_join
    from .aim_review import book_owner
    from .aim_review_view import _confirm_only, _same_point

    evidence_authority.label_points(conn, points, run.get("paper_document_id"))
    book_owner.mark_points(
        conn, points, run.get("run_id")
    )  # a book that is another owner's company standard (the run's record)
    kept, used = _decided(conn, run, points)
    sent = [p for p in points if aim_review.sendable(p) and p["n"] not in used]
    # the lines the issue record joined as one issue (`aim_review_issue_join`; a run made before the record: none), each part apart
    joins = aim_review_issues.joins(conn, run.get("run_id"))
    comments = sorted(
        [
            *kept["comment"],
            *issue_join.apply(
                _ai_groups([p for p in sent if not _confirm_only(p)]), points, joins
            ),
        ],
        key=lambda g: g["n"],
    )
    confirmations = sorted(
        [
            *kept["confirmation"],
            *issue_join.apply(
                _ai_groups([p for p in sent if _confirm_only(p)]), points, joins
            ),
        ],
        key=lambda g: g["n"],
    )
    confirmations = aim_review_to_confirm.add(points, confirmations, rules)
    comments, confirmations = aim_review_editor_pass.regroup(
        conn, run, rules, comments, confirmations, points, _same_point
    )
    evidence_authority.label_groups(points, [*comments, *confirmations])
    return comments, confirmations


# ------------------------------------------------------------------ the AI's own words and class


def severity_of(p: dict, stored: bool = False) -> str:
    """The class of ONE point from the AI's own label, one for one: a value the AI marked left open, "Missing information"; the AI's
    "Not met", "Must fix"; its opinion, "Recommendation"; any other (a Question), "Clarification question". Never from the content's
    words, never from code's reading of it, and never from code's own calculation (a calculation is a flag for the checking engineer,
    the numbers lane's team note, not a class). `stored` (card rule `K.RULE_STORED_SEVERITY`): the AI's OWN stored severity comes
    first: "must fix" is "Must fix", "should fix" "Should fix" (never against code's own Pass; a lower class is flagged by `card`)."""
    if p.get("deferred") or p.get("ask") == "open":
        return K.MISSING
    passed = p.get("shown_label") == K.PASS_BY_CODE
    if stored and (word := K.stored_of(p)) and not passed:
        return wording.STORED_CLASS[word]
    if stored and passed and p.get("label") == "Not met":
        return K.CLARIFY  # never "Must fix / Verified by code" against code's own Pass: the readers differ, a question
    return {"Not met": K.MUST_FIX, "AI opinion": K.RECOMMEND}.get(
        str(p.get("label") or ""), K.CLARIFY
    )


def classes(rules) -> tuple[str, ...]:
    """The tiles of a review shown with the earlier rules (`aim_review_card.add`): the six classes, "Should fix" under
    `K.RULE_STORED_SEVERITY`, or a signed review's four."""
    shown = K.SEVERITIES if K.RULE_CLASSES_V2 in rules else K.SEVERITIES_V1
    return tuple(c for c in shown if c != K.SHOULD_FIX or K.RULE_STORED_SEVERITY in rules)


def lower_than_stored(members: list[dict], shown: str) -> list[str]:
    """The visible flag of each point the AI rated more severe (its stored severity) than the row's shown class (card rule
    `K.RULE_STORED_SEVERITY`): never a silent drop."""
    out = []
    for m in members:
        word = K.stored_of(m)
        rank = K.SEVERITIES.index
        if word and shown in K.SEVERITIES and rank(shown) > rank(wording.STORED_CLASS[word]):
            out.append(
                wording.LOWER_THAN_STORED.format(
                    stored=word, shown=shown, reason=_lower_reason(m, shown)
                )
            )
    return list(dict.fromkeys(out))


def _lower_reason(m: dict, shown: str) -> str:
    if shown == K.CONFIRM:
        return "it is a point for the engineer to confirm"
    if shown == K.MISSING:
        left_open = m.get("deferred") or m.get("ask") == "open"
        return "the value is left open" if left_open else "the value was found on no page"
    if m.get("shown_label") == K.PASS_BY_CODE:
        return "code's own comparison passed"
    return "of its recorded state"


def card(c: dict, members: list[dict], confirmation: bool, rules) -> dict:
    """The card fields of one row with the AI's own words (see the module); the flags of its lines, each once."""
    lead = c.get("joined_lead")
    first = next((m for m in members if m["n"] == lead), members[0])
    stored = K.RULE_STORED_SEVERITY in rules
    severity = (
        K.CONFIRM
        if confirmation
        else min((severity_of(m, stored) for m in members), key=K.SEVERITIES.index)
    )
    own = c.get(K.OWN_WORDS) or {}
    ask = own.get("we_ask") or (
        K._ask_of(first)
        if len(members) == 1
        else K.joined_ask(first, members, once=True)
    )
    basis = K.basis_of(first)
    given = list(dict.fromkeys(m[ITEM_KEY] for m in members if m.get(ITEM_KEY)))
    # the AI wrote no words for ANY line of this row (`_no_words` set each one's item words): its checklist item's own words,
    # flagged; code's absence filler, if it was all a line said, is kept after them; withheld whole from a viewer who may not open
    # every book of the run
    item_row = (
        not own.get("we_ask") and bool(given) and all(m.get(ITEM_KEY) for m in members)
    )
    if item_row:
        from .aim_review.steps import NOT_ON_ANY_PAGE_WORDS

        filler = any(
            str(m.get("comment") or "").strip() == NOT_ON_ANY_PAGE_WORDS
            for m in members
        )
        ask = (
            WITHHELD_ASK
            if WITHHELD in given
            else f"{ITEM_ASK} {'; '.join(given)}"
            + (f" ({NOT_ON_ANY_PAGE_WORDS})" if filler else "")
        )
        basis = K.BASIS_AI
    if confirmation and c.get("to_confirm"):
        # the AI's own Met or Does not apply, for the engineer to confirm: worded as before (`aim_review_to_confirm.ask`, an item
        # from engineering knowledge as advice), the AI's reason whole
        from .aim_review_to_confirm import ask as to_confirm_ask
        from .aim_review_to_confirm import knowledge

        ask = to_confirm_ask(c["to_confirm"], ask, advice=knowledge(first))
        basis = (
            K.BASIS_ADVICE if first.get("source") in K.ADVICE_SOURCES else K.BASIS_AI
        )
    # under the rule, read BEFORE a COMPANY heading: a heading alone is no request (the 22 Dec baseline); a review signed before
    # the rule reads it after, as it was signed (its file keeps its bytes)
    early = K.RULE_NO_EMPTY_ROWS in rules
    asks_nothing = early and not str(ask or "").strip()
    if stored and K.point_basis(first) == K.BASIS_READING:
        basis = K.BASIS_READING  # a picture reading keeps its basis, whatever the class (#2129)
    company = K.RULE_COMPANY_WORDS in rules
    if company:
        # a paper COMPANY issued is answered by COMPANY, never the contractor (`paper_issuer.headed`, kept: who answers is the
        # paper's issuer, a fact of the run, not a reading of the content; it has no contractor copy)
        from . import paper_issuer

        ask = paper_issuer.headed(ask)
        basis = paper_issuer.basis_question() if basis == K.BASIS_QUESTION else basis
    flags = list(dict.fromkeys(f for m in members for f in m.get("flags") or []))
    # the issue record's own team flags on the row (`aim_review_issue_join`: joined, or possibly a repeat of another row)
    flags += [f for f in c.get("issue_flags") or [] if f not in flags]
    if not confirmation and K.value_not_shown(members):
        flags.append(VALUE_NOT_SHOWN)
    if item_row:  # the row asks the item's check: its lines' "asks nothing" flag gives way to the flag that says why
        flags = [f for f in flags if f != FLAGGED[aim_review.NO_ASK]] + [ITEM_WORDS]
    if asks_nothing if early else not str(ask or "").strip():
        flags.append(NO_WORDS)
    if stored:  # a class lower than the AI's own stored severity is said, never a silent drop
        flags += [f for f in lower_than_stored(members, severity) if f not in flags]
    return {
        "severity": severity,
        "basis": basis,
        "title": own.get("title") or K.title(first),
        "paper_says": K.paper_says(members),
        "rule_says": K._rules_said(first, members, lead),
        "we_ask": ask,
        **({"audience": "company"} if company else {}),
        "applies_to": K._places(members),
        "proven": K.proven(members),
        "readers": K.readers_of(members),
        "paired": any(K.PAIRED_MARK in str(m.get("code_note") or "") for m in members),
        "cut": [
            x for m in members for x in K._formulas.replaced_of(m.get("code_note"))
        ],
        "flags": flags,
        RULE: True,
    }


def add(
    comments: list[dict], confirmations: list[dict], points: list[dict], rules
) -> dict[str, int]:
    """Every comment and confirmation gets its card fields (in place); the count per class."""
    by_n = {p["n"]: p for p in points}
    stored = K.RULE_STORED_SEVERITY in rules
    counts = dict.fromkeys((s for s in K.SEVERITIES if s != K.SHOULD_FIX or stored), 0)
    for group, confirm in ((comments, False), (confirmations, True)):
        for c in group:
            if not c.get(
                AS_DECIDED
            ):  # a row decided as the earlier code showed it keeps its card (`_decided`)
                members = [
                    by_n[n] for n in sorted(c.get("lines") or [c["n"]]) if n in by_n
                ]
                c.update(card(c, members or [c], confirm, rules))
            counts[c["severity"]] = counts.get(c["severity"], 0) + 1
    _same_clause(comments)
    return counts


def flag_counts(view: dict) -> dict[str, int]:
    """{flag: rows} over the comments and confirmations of a view (the measure and the team file's first sheet)."""
    return dict(
        Counter(
            f
            for c in [*view.get("comments", []), *view.get("confirmations", [])]
            for f in c.get("flags") or []
        )
    )


def discrepancies(view: dict) -> list[dict]:
    """[{"part", "n"}] of each row carrying the readers' UNRESOLVED DISCREPANCY (`DISCREPANCY`), shown at sign-off; [] otherwise."""
    return [
        {"part": part, "n": c["n"]}
        for part, key in (("comment", "comments"), ("confirmation", "confirmations"))
        for c in view.get(key) or []
        if DISCREPANCY in (c.get("flags") or [])
    ]
