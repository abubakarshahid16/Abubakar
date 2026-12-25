"""The CONTRACTOR COPY of a signed-off general review (order 14, the engineer's sign-off; lead's design points 5 to 7).

Built from the SAME view the page and the team file read, after the engineer decided every comment: the accepted and edited comments (the
engineer's text replaces the AI's "We ask"; the original stays in the team file) and the accepted confirmations, in the card columns
(Severity, Title, Paper says, Rule says, We ask, Applies to, Page). Left out: rejected comments, All points, every technical column, the
notes, the model's words, cost, the measured score and the "why" of the rule books. The AI mark gives way to the signer's
name and date.

HARD RULES, in code: (1) no internal text reaches the file: every cell is scanned for ids, the AI mark, model names and recorded code
notes, and the copy is refused (the comment is named) rather than issued with one; (2) a card that carries the fixed words of a book the
signer may not read is refused the same way (the engineer edits or rejects it: a contractor never reads a book's name through us);
(3) the first sheet states "N points reviewed, M in this file, K not issued: <reasons with counts>" in POINTS, and the file's rows are
read back: M must equal the points the rows say they cover.

No model, no network, no database: a pure function of the view and the sign-off's name, date and code.
"""

from __future__ import annotations

import re
from collections import Counter
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font

from . import ai_words
from . import aim_review_decisions as D
from . import aim_review_to_confirm as TC
from . import aim_review_view
from .aim_review_ai_first import NOT_ISSUED, NOT_ISSUED_NO_WORDS
from .aim_review_card import VALUE_NOT_SHOWN
from .aim_review_gate import AI_MARK
from .aim_review_sheet import (
    COLUMN_WIDTHS,
    HEADER_ROW,
    SEVERITY_FILLS,
    _put,
    applies_text,
)
from .crs_export import safe_cell_text

SUMMARY, COMMENTS, CONFIRM = "Summary", "Comments", "Please confirm"
HEADERS = (
    "No.",
    "Severity",
    "Title",
    "Paper says",
    "Rule says",
    "We ask",
    "Applies to",
    "Page",
    "Places",
    "Contractor response",
)
REASON_REJECTED = "rejected by the engineer"
REASON_NOT_COMMENT = "points that need no comment (met, not applicable, not judged)"
#: THE POINTS IN NO COMMENT, UNDER REASONS THAT ARE TRUE (owner, 30 Nov 2026: every count says what it counts). The older lump
#: "met, not applicable, not judged" also held questions the review kept back. Only what CODE compared is called met here: a point
#: the review alone read as met, or set aside, is "no comment raised", never a statement to the contractor that the paper complies.
REASON_MET_BY_CODE = "checked by calculation and within the limit"
REASON_NO_COMMENT_RAISED = "with no comment raised by the review"
#: A point the review did not judge (`aim_review.NOT_JUDGED`: no step judged it, the run stopped, an AI step failed or could not
#: judge it): never counted as "no comment raised", which reads as reviewed with nothing to say (review B of #2241).
REASON_NOT_JUDGED = "not judged, left for the engineer"
#: The comment bar (`aim_review.comment_bar`): points kept on All points as observations (no defect found, an editorial point, a
#: value the paper's owner sets, a pattern not raised, no verified quote), never a comment. Said only in the team file: outward
#: they are "no comment raised" (`outward`).
REASON_OBSERVATION = "observations, no defect to raise (kept for the engineer)"
REASON_REJECTED_BEFORE = "rejected before by an engineer on the same rule"
#: AI-first numbers: a calculation code made from values it read itself is a line of its own for the checking engineer, never issued
#: (`aim_review.calc_flags`): counted under this reason, so M + K = N.
REASON_CALC_FLAG = "calculation flag for the checking engineer"
#: A sent point with no words from the AI and none from its checklist item (`aim_review_ai_first.NOT_ISSUED`): never an empty row,
#: kept on All points and counted here, so M + K = N (real-paper baseline of 22 Dec 2026). Outward: "internal checks".
REASON_NO_WORDS = NOT_ISSUED_NO_WORDS
#: The same points as a file for the contractor or the client counts them (`outward`): the team's wording stays in the team file.
REASON_INTERNAL_CHECKS = "internal checks"
#: What a contractor file must never carry: ids, the AI mark, model names, recorded code notes. A hit names the comment.
INTERNAL = (
    (r"\bdoc_[0-9a-f]{6,}\b", "a document id"),
    (r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", "a run id"),
    (r"\bu_[A-Za-z0-9_]{3,}\b", "a user id"),
    (re.escape(AI_MARK) + r"|\bAI opinion\b|\bAI\b", "the AI mark"),
    (r"(?i)\b(claude|sonnet|opus|haiku|anthropic|ollama|qwen)\b", "a model name"),
    (
        r"(?i)reference_checked|provisional_|compare_kind|code_note|not_judged|paper_compare_passed",
        "a recorded code note",
    ),
    (r"aim-1", "the method version"),
    (
        r"(?i)\bfirst reader\b|\bsecond reader\b|\btwo readers\b|readers differ|the AI paired|code compared them|AI chose which",
        "the AI's own process words",
    ),
)
#: The review's OWN words about its library inside an AI ask, as a contractor reads them: "the/this/our (review's) library" or
#: "review's library" with nothing between the two words and not followed by "of" ("the library of the vendor" and "software library
#: version 3.2" are the paper's own subject and stay as written; owner order of 6 Dec 2026: label, never block).
_LIB = r"(?:(?:the|this|our) (?:review(?:'s|\u2019s)? )?|review(?:'s|\u2019s)? )librar(?:y|ies)\b(?! of\b)"
#: Longest phrase first, so a later rule never sees a half-changed one.
_LIBRARY_RULES = (
    (
        re.compile(rf"(?i)\bnot (?:held )?in (?:{_LIB}|library\b(?! of\b))"),
        "not available to the reviewer",
    ),
    (
        re.compile(rf"(?i)\b(?:held|found|present|available|listed|stored) in {_LIB}"),
        "available to the reviewer",
    ),
    (
        re.compile(rf"(?i)\b{_LIB} (?:does|do) not (?:hold|contain|have|include)\b"),
        "the reviewer does not have",
    ),
    (re.compile(rf"(?i)\b{_LIB}(?:'s|\u2019s)"), "the reviewer's"),
    (re.compile(rf"(?i)\b{_LIB}"), "the reviewer's documents"),
)
#: The same phrasings, as the guard of the "We ask" cell reads them (never another cell: the paper's own words sit there).
LIBRARY_WORDS = (
    r"(?i)\bnot (?:held )?in (?:"
    + _LIB
    + r"|library\b(?! of\b))|\b(?:held|found|present|available|listed|stored) in "
    + _LIB
    + r"|\b"
    + _LIB
)
#: Under the one count (`issued_on`; CRS output audit, review of #2171): the review's own process words are caught before issue too
#: (a review signed before it keeps its guard, so its copy keeps its bytes).
INTERNAL_V2 = (
    *INTERNAL,
    (LIBRARY_WORDS, "the review's library words", "We ask"),
    (r"(?i)could not find this value on the page", "the review's own search words"),
)
#: AI-first numbers (#2183; `calc_flags.on`): a calculation by code and the team note are said in the team file only, a second
#: lock under the one count. With the switch off main's guard stands (main's relation rows say "a calculation by code" and are sent).
CALC_WORDS = (
    (
        r"(?i)\bcalculation by code\b|\bteam note\b",
        "the review's own calculation words",
    ),
)
#: The app's OWN template sentences as a contractor reads them (under the one count): the review's search words never go out.
FOR_CONTRACTOR = {
    VALUE_NOT_SHOWN: "This value is not shown on the paper; please state it or point to where it is given."
}


def internal(view: dict) -> tuple:
    """The internal-word guard of this review's files: `INTERNAL_V2` under the one count (`issued_on`; AI-first: and `CALC_WORDS`),
    else `INTERNAL`."""
    if not issued_on(view):
        return INTERNAL
    from .aim_review_card import RULE_AI_FIRST_NUMBERS

    # as the review is viewed: its card rules (a signed review's as its sign-off recorded them, `aim_review_signoff.card_rules`)
    on = RULE_AI_FIRST_NUMBERS in tuple(view.get("card_rules") or ())
    return (*INTERNAL_V2, *CALC_WORDS) if on else INTERNAL_V2


AVAILABLE = "not available to the reviewer"


def _library_words(text: str) -> str:
    for pattern, theirs in _LIBRARY_RULES:
        text = pattern.sub(
            lambda m, t=theirs: (
                t[:1].upper() + t[1:] if m.group(0)[:1].isupper() else t
            ),
            text,
        )
    return text


def for_contractor(text: str) -> str:
    """`text` with the app's own template sentences (`FOR_CONTRACTOR`) and every phrasing of the review's library words
    (`_library_words`) in the words a contractor reads; nothing else changed."""
    for ours, theirs in FOR_CONTRACTOR.items():
        text = text.replace(ours, theirs)
    return _library_words(text)


def contractor_ask(c: dict) -> str:
    """The ask a contractor reads (the one count): the AI's ask reworded (`for_contractor`); an engineer's edit exactly as written
    (the guard, `INTERNAL_V2`, still stops it at issue when it carries the review's words)."""
    d = c.get("decision") or {}
    return _ask(c) if d.get("state") == D.EDIT else for_contractor(_ask(c))


#: The fixed words a page shows instead of a book or a package part the viewer may not read (the second is the reference-paper step's; it
#: is repeated here so this module does not depend on that branch).
HIDDEN = (
    aim_review_view.HIDDEN_BOOK_WORDS,
    "Checked against a part of the contract package that you may not open.",
)


class NotIssuable(ValueError):
    """The copy cannot be issued; `blockers` names each comment and why (plain words, comment numbers, no text of the paper)."""

    def __init__(self, blockers: list[dict]) -> None:
        super().__init__(
            "; ".join(f"{b['part']} {b['n']}: {b['why']}" for b in blockers)
        )
        self.blockers = blockers


def _issued(view: dict) -> tuple[list[tuple[str, dict]], list[tuple[str, dict]]]:
    """([(part, comment) issued], [(part, comment) rejected]) in page order; undecided cannot occur in a signed copy (the caller
    checked). A point the AI alone read as not applying or as met that no engineer accepted yet is in neither: it waits
    (`aim_review_to_confirm.waiting`) and is counted apart, never in a file for the contractor or the client. So does a COMMENT
    held for a page reading that may be garbled (`aim_review_held_quality.hold`, `to_confirm` = "reading"): `waiting` returns the
    undecided comments as well as the undecided confirmations."""
    mine, rejected = [], []
    for part, group in (
        ("comment", view["comments"]),
        ("confirmation", view.get("confirmations") or []),
    ):
        for c in group:
            if c.get("to_confirm") and not c.get("decision"):
                continue
            (
                rejected if (c.get("decision") or {}).get("state") == D.REJECT else mine
            ).append((part, c))
    return mine, rejected


def _ask(c: dict) -> str:
    d = c.get("decision") or {}
    return (d.get("text") if d.get("state") == D.EDIT else c.get("we_ask")) or ""


def _problems(
    part: str, c: dict, cells: dict, patterns: tuple = INTERNAL
) -> list[dict]:
    out = []
    for name, text in cells.items():
        text = str(text or "")
        for pattern, what, *only in patterns:
            if only and name not in only:
                continue
            if re.search(pattern, text):
                out.append(
                    {
                        "part": part,
                        "n": c["n"],
                        "why": f"its text carries {what}: edit it or reject it",
                    }
                )
        if any(h and h in text for h in HIDDEN):
            out.append(
                {
                    "part": part,
                    "n": c["n"],
                    "why": "it rests on a book or paper this copy cannot name: edit it or reject it",
                }
            )
    seen, unique = set(), []
    for b in out:
        key = (b["part"], b["n"], b["why"])
        if key not in seen:
            seen.add(key)
            unique.append(b)
    return unique


#: Excel holds at most 32,767 characters in a cell: a longer one is cut with the visible mark (the full text is on the team copy).
CONTRACTOR_CELL_LIMIT = 32_000


def _fit(text: str | None) -> str | None:
    from .aim_review_sheet import cut

    return cut(text, CONTRACTOR_CELL_LIMIT)[0] if text else None


def _row(c: dict, number: int, reword: bool = False) -> dict:
    """One row of the copy; `reword` (the one count): the ask in the words a contractor reads (`for_contractor`)."""
    pages = c.get("pages") or ([c["page"]] if c.get("page") is not None else [])
    return {
        "No.": number, "Severity": c.get("severity"), "Title": c.get("title"), "Paper says": c.get("paper_says") or None,
        "Rule says": _fit(c.get("rule_says")), "We ask": _fit(contractor_ask(c) if reword else _ask(c)), "Applies to": applies_text(c.get("applies_to")),
        "Page": pages[0] if len(pages) == 1 else (", ".join(map(str, pages)) or None), "Places": len(c.get("lines") or [c["n"]]),
        "Contractor response": None,
    }  # fmt: skip


def counts_of(view: dict) -> dict:
    """THE ONE SOURCE of what goes to the contractor (CRS output audit A9, 7 Dec 2026): the points, N reviewed, M in the file, K not
    issued with their reasons (points, so M + K = N always), and the ROWS for the contractor: the comments and the please-confirm
    questions (`rows` = `comments` + `confirmations`). A please-confirm question asking the vendor to confirm a stated value IS issued;
    only a point the AI alone read as met or not applying waits for the engineer (`waiting`, points, one of the reasons). The team
    file, the client sheet, the contractor copy and the page all read these numbers (`issued_statement`)."""
    mine, rejected = _issued(view)
    n = view["counts"]["points"]
    covered = sum(len(c.get("lines") or [c["n"]]) for _p, c in (*mine, *rejected))
    m = sum(len(c.get("lines") or [c["n"]]) for _p, c in mine)
    # the learner's moved comments (team only, switch off by default): their points are not issued, for their own reason
    before = sum(
        len(c.get("lines") or [c["n"]]) for c in view.get("rejected_before") or []
    )
    # the points the AI alone read as not applying or as met, no engineer's decision yet: not issued, for their own reason
    held = TC.waiting(view)
    wait = sum(len(c.get("lines") or [c["n"]]) for c in held)
    # a point the checker removed waits under its own reason (`aim_review_to_confirm.CHECKER`); the rest under the waiting reason
    removed = sum(
        len(c.get("lines") or [c["n"]])
        for c in held
        if c.get("to_confirm") == TC.CHECKER
    )
    reasons = Counter(
        {
            REASON_REJECTED: covered - m,
            REASON_REJECTED_BEFORE: before,
            TC.reason_waiting(view): wait - removed,
            TC.REASON_CHECKER: removed,
        }
    )
    reasons.update(_no_comment_reasons(view, n - covered - before - wait))
    comments = sum(1 for p, _ in mine if p == "comment")
    confirmations = sum(1 for p, _ in mine if p == "confirmation")
    return {"points": n, "in_file": m, "not_issued": n - m, "reasons": {k: v for k, v in reasons.items() if v},
            "comments": comments, "confirmations": confirmations, "rows": comments + confirmations, "waiting": wait}  # fmt: skip


def _no_comment_reasons(view: dict, total: int) -> dict:
    """The `total` points in no comment, under reasons that are true: the points code itself compared and passed, and the rest
    (no comment raised). The parts always add up to `total` (M + K = N stays true): when the page's points cannot be told apart
    point by point, the one older sentence is kept."""
    from .aim_review import calc_flags, comment_bar
    from .aim_review_store import PASS_BY_CODE

    inside = {
        int(x)
        for group in (
            view.get("comments") or [],
            view.get("confirmations") or [],
            view.get("rejected_before") or [],
        )
        for c in group
        for x in (c.get("lines") or [c["n"]])
    }
    out = Counter()
    for p in view.get("points") or []:
        if int(p.get("n") or 0) not in inside:
            out[
                REASON_CALC_FLAG
                if calc_flags.is_flag(p)
                else REASON_OBSERVATION
                if comment_bar.is_observation(p.get("code_note"))
                else REASON_MET_BY_CODE
                if p.get("shown_label") == PASS_BY_CODE
                else REASON_NOT_JUDGED
                if _not_judged(p)
                else REASON_NO_WORDS
                if p.get(NOT_ISSUED)
                else REASON_NO_COMMENT_RAISED
            ] += 1
    return dict(out) if sum(out.values()) == total else {REASON_NOT_COMMENT: total}


def _not_judged(point: dict) -> bool:
    """The point's code note holds the not-judged code as one of its parts ("; "-joined; a part may carry ": <why>")."""
    from .aim_review import NOT_JUDGED

    parts = {
        p.strip().split(":", 1)[0].strip()
        for p in str(point.get("code_note") or "").split(";")
    }
    return NOT_JUDGED in parts


def outward(reasons: dict) -> dict:
    """The reasons as a file for the contractor or the client says them: the calculation flags (`REASON_CALC_FLAG`) are "internal
    checks"; the counts are the same, so M + K = N still holds."""
    out = Counter()
    for k, v in reasons.items():
        out[
            REASON_INTERNAL_CHECKS
            if k in (REASON_CALC_FLAG, REASON_NO_WORDS)
            else REASON_NO_COMMENT_RAISED
            if k == REASON_OBSERVATION
            else k
        ] += v
    return dict(out)


def statement(counts: dict) -> str:
    why = (
        "; ".join(f"{v} {k}" for k, v in sorted(outward(counts["reasons"]).items()))
        or "none"
    )
    return f"{counts['points']} points reviewed, {counts['in_file']} in this file, {counts['not_issued']} not issued: {why}"


#: Where the points are said to be (`issued_statement`): a file for the contractor or the client says "this file"; the team file and
#: the page say "the contractor's file". The numbers and every other word are the same.
THIS_FILE = "this file"
CONTRACTOR_FILE = "the contractor's file"
#: A paper the COMPANY issued has no contractor (`paper_issuer.company_issued`): its team file and page say "the internal file" and
#: "rows for the company" (review of #2171).
INTERNAL_FILE = "the internal file"
_WHERE = (THIS_FILE, CONTRACTOR_FILE, INTERNAL_FILE)


def _many(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def rows_words(counts: dict, where: str = CONTRACTOR_FILE) -> str:
    """ "48 rows for the contractor: 27 comments and 21 please-confirm questions" (`counts_of`); "for the company" in `INTERNAL_FILE`."""
    whom = "the company" if where == INTERNAL_FILE else "the contractor"
    return (
        f"{_many(counts['rows'], 'row')} for {whom}: {_many(counts['comments'], 'comment')} and "
        f"{_many(counts['confirmations'], 'please-confirm question')}"
    )


def issued_statement(counts: dict, where: str = THIS_FILE) -> str:
    """THE ONE SENTENCE of what goes to the contractor, from `counts_of` (CRS output audit A9): "N points reviewed, M in this file, K
    not issued: <reasons with counts>. R rows for the contractor: C comments and Q please-confirm questions." ("N points reviewed, N
    in this file. ..." when every point is in). `where`: `THIS_FILE` in a file for the contractor or the client, `CONTRACTOR_FILE` in
    the team file and on the page. Read back by `parse_issued`."""
    if where not in _WHERE:
        raise ValueError(where)
    head = f"{counts['points']} points reviewed, {counts['in_file']} in {where}"
    if counts["not_issued"]:
        reasons = (
            outward(counts["reasons"]) if where == THIS_FILE else counts["reasons"]
        )
        why = "; ".join(f"{v} {k}" for k, v in sorted(reasons.items()))
        head += f", {counts['not_issued']} not issued: {why}"
    return f"{head}. {rows_words(counts, where)}."


_ISSUED = re.compile(
    r"^(\d+) points reviewed, (\d+) in (this file|the contractor's file|the internal file)(?:, (\d+) not issued: (.*?))?\. "
    r"(\d+) rows? for the (?:contractor|company): (\d+) comments? and (\d+) please-confirm questions?\.$"
)


def parse_issued(text) -> dict | None:
    """The numbers of an `issued_statement` read back from a cell: {points, in_file, not_issued, reasons_sum, rows, comments,
    confirmations, where}; None when the text is not one."""
    m = _ISSUED.match(str(text or ""))
    if m is None:
        return None
    why = [
        int(x.split(" ", 1)[0])
        for x in (m.group(5) or "").split("; ")
        if x[:1].isdigit()
    ]
    return {
        "points": int(m.group(1)), "in_file": int(m.group(2)), "where": m.group(3), "not_issued": int(m.group(4) or 0),
        "reasons_sum": sum(why), "rows": int(m.group(6)), "comments": int(m.group(7)), "confirmations": int(m.group(8)),
    }  # fmt: skip


def issued_on(view: dict) -> bool:
    """Does this review take the one definition of issued (`aim_review_card.RULE_ISSUED_ONE_COUNT`, a card rule its sign-off records)?
    A view with no recorded rules (a review signed before rules were recorded) does not."""
    from .aim_review_card import RULE_ISSUED_ONE_COUNT

    return RULE_ISSUED_ONE_COUNT in tuple(view.get("card_rules") or ())


def attach_issued(view: dict, rules, conn=None) -> dict:
    """Put the review's card `rules` on the view (`card_rules`: the files keep a signed review's bytes by them) and, under the
    one definition of issued (`aim_review_card.RULE_ISSUED_ONE_COUNT`), `counts["issued"]`; None for a review signed before it
    (its page says what it was signed with). `company_issued`: the COMPANY issued the paper (no contractor). Returns the view."""
    from . import paper_issuer

    view["card_rules"] = list(rules or ())
    view["company_issued"] = bool(
        conn is not None
        and issued_on(view)
        and paper_issuer.company_issued(conn, view["paper_document_id"])
    )
    view["counts"]["issued"] = issued(view) if issued_on(view) else None
    return view


def team_where(view: dict) -> str:
    """Where the team file and the page say the rows go: `CONTRACTOR_FILE`, or `INTERNAL_FILE` for a paper the COMPANY issued."""
    return INTERNAL_FILE if view.get("company_issued") else CONTRACTOR_FILE


def issued(view: dict) -> dict:
    """`counts_of` with its sentence as the page and the team file say it (`team_where`) and its rows words."""
    counts, where = counts_of(view), team_where(view)
    return {
        **counts,
        "sentence": issued_statement(counts, where),
        "rows_words": rows_words(counts, where),
    }


def build(
    view: dict, *, signed_by: str, signed_at: str, code: str
) -> tuple[bytes, dict]:
    """(the contractor workbook, its counts). Raises `NotIssuable` naming each comment that carries internal text."""
    mine, _rejected = _issued(view)
    counts = counts_of(view)
    rows: dict[str, list[dict]] = {"comment": [], "confirmation": []}
    blockers: list[dict] = []
    for part, c in mine:
        row = _row(c, len(rows[part]) + 1, issued_on(view))
        blockers += _problems(part, c, row, internal(view))
        rows[part].append(row)
    if blockers:
        raise NotIssuable(blockers)
    wb = Workbook()
    ws = wb.active
    ws.title = SUMMARY
    _put(
        ws, 1, 1, f"Comment sheet: signed off by {signed_by}, {signed_at[:10]}"
    ).font = Font(bold=True, size=13)
    if issued_on(
        view
    ):  # the one sentence of the team file, the client sheet and the page (CRS output audit A9)
        lines = [("Review code", code), ("Points", issued_statement(counts, THIS_FILE)),
                 ("Rows", "The column Places says how many points a row covers.")]  # fmt: skip
    else:
        lines = [("Review code", code), ("Points", statement(counts)),
                 ("Comments", f"{counts['comments']} comments" + (f" and {counts['confirmations']} to confirm" if counts["confirmations"] else "")),
                 # a row can hold several points: the rows and the points are two counts, said together (owner, 30 Nov 2026)
                 ("Rows", f"{counts['comments'] + counts['confirmations']} rows in this file cover the {counts['in_file']} points:"
                          " the column Places says how many points a row covers")]  # fmt: skip
    # cited books not held; the counts to confirm (a signed older review: none)
    lines += TC.first_sheet(view, team=False)
    for r, (label, value) in enumerate(lines, 3):
        _put(ws, r, 1, label).font = Font(bold=True)
        _put(ws, r, 2, value)
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 16, 110
    for name, part in ((COMMENTS, "comment"), (CONFIRM, "confirmation")):
        if part == "confirmation" and not rows[part]:
            continue
        sheet = wb.create_sheet(name)
        _put(
            sheet, 1, 1, f"{name}: signed off by {signed_by}, {signed_at[:10]}"
        ).font = Font(bold=True)
        for c, h in enumerate(HEADERS, 1):
            _put(sheet, HEADER_ROW, c, h).font = Font(bold=True)
            sheet.column_dimensions[chr(64 + c)].width = (
                COLUMN_WIDTHS.get(h, 12) if h != "Places" else 8
            )
        for r, row in enumerate(rows[part], HEADER_ROW + 1):
            for c, h in enumerate(HEADERS, 1):
                cell = _put(sheet, r, c, row[h])
                cell.alignment = Alignment(wrap_text=True, vertical="top")
            sev = sheet.cell(row=r, column=2)
            if sev.value in SEVERITY_FILLS:
                from openpyxl.styles import PatternFill

                sev.fill = PatternFill("solid", fgColor=SEVERITY_FILLS[sev.value])
        sheet.auto_filter.ref = f"A{HEADER_ROW}:{chr(64 + len(HEADERS))}{HEADER_ROW + max(len(rows[part]), 1)}"
        sheet.freeze_panes = sheet.cell(row=HEADER_ROW + 1, column=1)
    out = BytesIO()
    ai_words.workbook(wb)
    wb.save(out)
    data = out.getvalue()
    read_back(data, counts, len(view["points"]), internal(view))
    return data, counts


_STATEMENT = re.compile(
    r"(\d+) points reviewed, (\d+) in this file, (\d+) not issued: (.*)"
)


def _wrong(why: str) -> NotIssuable:
    return NotIssuable([{"part": "file", "n": 0, "why": why}])


def read_back(
    data: bytes, counts: dict, total: int, patterns: tuple = INTERNAL
) -> None:
    """The file READ BACK against the stored total: the points the rows really cover (M), the rows really there, and the first sheet's own
    statement (N, M, K and its reasons) must agree with each other and with `total`, the points the page holds. Raises `NotIssuable`
    otherwise (a bug or a hand-edited file: never issued), and no cell may carry internal text."""
    wb = load_workbook(BytesIO(data))
    covered = rows = 0
    for name in (COMMENTS, CONFIRM):
        if name not in wb.sheetnames:
            continue
        ws = wb[name]
        places = HEADERS.index("Places") + 1
        for r in range(HEADER_ROW + 1, ws.max_row + 1):
            if ws.cell(row=r, column=1).value is not None:
                rows += 1
                covered += int(ws.cell(row=r, column=places).value or 0)
    cells = [
        v
        for row in wb[SUMMARY].iter_rows(values_only=True)
        for v in row
        if isinstance(v, str)
    ]
    one = next((got for v in cells if (got := parse_issued(v)) is not None), None)
    if (
        one is not None
    ):  # the one sentence (CRS output audit A9): its rows are read back too
        n, m, k, why = (
            one["points"],
            one["in_file"],
            one["not_issued"],
            [one["reasons_sum"]],
        )
        if not (one["where"] == THIS_FILE and one["rows"] == rows == one["comments"] + one["confirmations"]
                and one["comments"] == counts["comments"] and one["confirmations"] == counts["confirmations"]):  # fmt: skip
            raise _wrong(
                "the rows in this file are not the rows stated on the first sheet"
            )
    else:
        stated = next((m for v in cells if (m := _STATEMENT.search(v))), None)
        if stated is None:
            raise _wrong("the first sheet does not state the points")
        n, m, k = (int(stated.group(i)) for i in (1, 2, 3))
        why = [
            int(x.split(" ", 1)[0])
            for x in stated.group(4).split("; ")
            if x[:1].isdigit()
        ]
    if not (n == total and m == covered and m + k == n and sum(why) == k):
        raise _wrong("the rows do not add up to the points stated on the first sheet")
    if rows != counts["comments"] + counts["confirmations"]:
        raise _wrong("the rows are not the comments that were to be issued")
    bad = []
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            for v in row:
                if isinstance(v, str) and any(
                    re.search(p, safe_cell_text(v))
                    for p, _w, *only in patterns
                    if not only
                ):
                    bad.append(
                        {
                            "part": "file",
                            "n": 0,
                            "why": f"a cell of the sheet {ws.title} carries internal text",
                        }
                    )
    if bad:
        raise NotIssuable(bad[:1])
