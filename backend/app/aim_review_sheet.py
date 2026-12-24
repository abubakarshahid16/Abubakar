"""The general review's Excel file (order 14, piece C). Built from the view's dict (`aim_review_view.build`), never from the database
a second time, so the page and the file say the same thing. Five sheets: Summary, Comments, To confirm (a review signed before the
one definition of issued: "Confirmations (not sent)"), All points, How it was reviewed.

Honesty:
  * EVERY sheet carries the mark `aim_review_gate.AI_MARK` in its first cell, and every row of Comments and All points carries it in
    its last column.
  * The first sheet states "N points reviewed, N in this file" (`crs_completeness.team_statement`, the one statement) and
    the contractor's rows and points in the one sentence every file and the page say (`issued_line`; a review signed before
    it: "N points reviewed, M comments for the contractor, K confirmations not included", `sent_statement`).
  * A cell of the Comments sheet longer than `COMMENT_CELL_LIMIT` is cut ONLY with `crs_completeness.CUT_MARK`, says where the full
    text is, and the full text stands on All points. All points is cut only beyond Excel's own limit, with the mark, and the
    completeness check refuses a file in which that happens.
  * Every string is stored as TEXT (never a formula); control characters become a space. No null is written as 0.
There is no contractor copy: this module has no such function.
"""

from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from . import (
    aim_review_editor_pass,
    aim_review_gate,
    aim_review_to_confirm,
    aim_round2_sheet,
    evidence_authority,
)
from . import aim_review_wording as wording
from .aim_review import book_names
from .crs_completeness import CUT_MARK, team_statement
from .crs_export import safe_cell_text

SUMMARY = "Summary"
COMMENTS = "Comments"
ALL_POINTS = "All points"
CONFIRMATIONS = "Confirmations (not sent)"
HOW = "How it was reviewed"
#: Team only, and only when the learner moved a comment (`aim_review_learner`, switch off by default): a comment an engineer
#: rejected before on the same rule and kind of paper, with its note.
REJECTED_BEFORE = "Rejected before"
SHEETS = (SUMMARY, COMMENTS, CONFIRMATIONS, ALL_POINTS, HOW)
#: The confirmations' sheet under the one definition of issued (`aim_review_card.RULE_ISSUED_ONE_COUNT`, CRS output audit A9): its
#: please-confirm questions ARE issued to the contractor, so it is no longer called "not sent"; the page's tab says the same words.
TO_CONFIRM = "To confirm"


def issued_on(model: dict) -> bool:
    """The review takes the one definition of issued (`aim_review_contractor.issued_on`); a review signed before it keeps its file."""
    from .aim_review_contractor import issued_on as on

    return on(model)


def confirm_sheet(model: dict) -> str:
    """The name of the confirmations' sheet: `TO_CONFIRM`, or `CONFIRMATIONS` for a review signed before the one definition of issued."""
    return TO_CONFIRM if issued_on(model) else CONFIRMATIONS


def _confirm_words(model: dict) -> tuple[str, str]:
    """The confirmations' sheet title and first line. Under the one definition of issued (CRS output audit A9) a please-confirm
    question goes to the contractor; a review signed before it keeps the older words."""
    n = model["counts"].get("confirmations") or 0
    asked = wording.of_model(model)["asked"]
    if issued_on(model):
        from .aim_review_contractor import team_where

        return f"{TO_CONFIRM}: {n}", (
            f"Questions asking {asked} to confirm a value the paper states (nothing is suspected): each is a please-confirm row "
            f"of {team_where(model)} unless an engineer rejects it; every point is on the sheet {ALL_POINTS}."
        )
    return f"Confirmations (not sent): {n}", (
        f"Points the AI only asks {asked} to confirm (the value is stated and nothing is suspected): kept here, not sent; "
        f"every point is on the sheet {ALL_POINTS}."
    )


def sheets(model: dict) -> tuple[str, ...]:
    """The sheets every team file has, by name (`SHEETS`, the confirmations' sheet named by `confirm_sheet`)."""
    return tuple(confirm_sheet(model) if s == CONFIRMATIONS else s for s in SHEETS)


def issued_line(model: dict) -> str:
    """The first sheet's count of what goes to the contractor: the one sentence (`aim_review_contractor.issued_statement`, the page's
    and every file's own words) under the one definition of issued; else the older `sent_statement`."""
    if issued_on(model):
        from . import aim_review_contractor as C

        return C.issued_statement(C.counts_of(model), C.team_where(model))
    c = model["counts"]
    n = (c["points"], c["comments"], c.get("confirmations") or 0)
    return sent_statement(*n, wording.of_model(model)["for"]) + "."


def sent_statement(points, comments, confirmations, whom="the contractor") -> str:
    """The first sheet's count of what is sent: "N points reviewed, M comments for the contractor, K confirmations not included". Nothing goes to the
    contractor before an engineer signs, so the words never claim anything was sent."""
    return f"{points} points reviewed, {comments} comments for {whom}, {confirmations} confirmations not included"


#: A comment-sheet cell is cut beyond this many characters (the mark is the last one); the full text is on "All points".
COMMENT_CELL_LIMIT = 1200
#: Excel's own limit for one cell; beyond it even "All points" must cut (and then the file is refused).
EXCEL_CELL_LIMIT = 32000

#: The header row of the two tables. "No." is the first header: the check finds the table by it.
FIRST_HEADER = "No."
COMMENT_HEADERS = (
    "No.",
    "Severity",
    # how the finding is known (`aim_review_card.BASES`): team file only, never the contractor copy (its words may say "AI")
    "Basis",
    "Title",
    "Paper says",
    "Rule says",
    "We ask",
    "Applies to",
    "Page",
    "Status",
    "Engineer decision",
    "Team note (AI process)",
    # the technical columns: kept for the file's checks and for an engineer who wants them, hidden by default (HIDDEN_COLUMNS)
    "Lines",
    "Field",
    "Shown label",
    "Comment",
    "Quote",
    "Standard",
    "Clause",
    "Source",
    "Item",
    "Note",
)
#: Columns hidden when the file opens: the card columns above them are what a person reads; these stay for the checks that read them back.
HIDDEN_COLUMNS = (
    "Lines",
    "Field",
    "Shown label",
    "Comment",
    "Quote",
    "Standard",
    "Clause",
    "Source",
    "Item",
    "Note",
)
POINT_HEADERS = (
    "No.", "Item", "Field", "Page", "Shown label", "Topic", "Comment", "Quote", "Quote not verified by code",
    "Code note", "Standard", "Clause", "Source", "Asks", "Value left open", "Numbers", "Status",
)  # fmt: skip
HEADER_ROW = 4
#: Column widths BY HEADER NAME (never by position: a header added or moved once shifted every width by one, so Field was 7 wide and
#: Shown label 70). Short bookkeeping columns are narrow; the text columns are wide. A header not listed gets DEFAULT_WIDTH.
COLUMN_WIDTHS = {
    "No.": 6, "Lines": 9, "Item": 7, "Note": 14, "Status": 12, "Page": 7, "Field": 28, "Shown label": 20, "Comment": 70,
    "Quote": 45, "Standard": 18, "Clause": 10, "Source": 34, "Topic": 26, "Quote not verified by code": 30, "Code note": 20,
    "Asks": 10, "Value left open": 10, "Numbers": 22,
    "Severity": 16, "Basis": 22, "Title": 36, "Paper says": 42, "Rule says": 34, "We ask": 48, "Applies to": 30, "Engineer decision": 34, "Team note (AI process)": 40,
}  # fmt: skip
DEFAULT_WIDTH = 14


def cut(text: str, limit: int = COMMENT_CELL_LIMIT) -> tuple[str, bool]:
    """(the text, or its first `limit - 1` characters plus the cut mark; whether it was cut)."""
    text = text or ""
    return (text, False) if len(text) <= limit else (text[: limit - 1] + CUT_MARK, True)


def _put(ws: Worksheet, row: int, col: int, value):
    """One cell as TEXT or number: control characters cleaned, a string never a formula, a None left empty."""
    cell = ws.cell(row=row, column=col)
    clean = safe_cell_text(value)
    cell.value = clean if clean != "" else None
    if isinstance(clean, str):
        cell.data_type = "s"
    return cell


def _head(ws: Worksheet, title: str) -> None:
    """Row 1: the mark, on every sheet; row 2: the sheet's title."""
    _put(ws, 1, 1, aim_review_gate.AI_MARK).font = Font(bold=True, color="9C0006")
    _put(ws, 2, 1, title).font = Font(bold=True, size=13)


def _table(ws: Worksheet, headers: tuple[str, ...], rows: list[list]) -> None:
    for c, h in enumerate(headers, 1):
        _put(ws, HEADER_ROW, c, h).font = Font(bold=True)
    for r, values in enumerate(rows, HEADER_ROW + 1):
        for c, v in enumerate(values, 1):
            cell = _put(ws, r, c, v)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    if "Severity" in headers:
        col = headers.index("Severity") + 1
        for r in range(HEADER_ROW + 1, HEADER_ROW + 1 + len(rows)):
            cell = ws.cell(row=r, column=col)
            if cell.value in SEVERITY_FILLS:
                cell.fill = PatternFill("solid", fgColor=SEVERITY_FILLS[cell.value])
                cell.font = Font(bold=True)
    for c, h in enumerate(headers, 1):
        dim = ws.column_dimensions[get_column_letter(c)]
        dim.width = COLUMN_WIDTHS.get(h, DEFAULT_WIDTH)
        if "Lines" in headers and h in HIDDEN_COLUMNS:  # a comment table
            dim.hidden = True
    # a filter on the header row, so an engineer can sort and filter the table
    ws.auto_filter.ref = f"A{HEADER_ROW}:{get_column_letter(len(headers))}{HEADER_ROW + max(len(rows), 1)}"
    ws.freeze_panes = ws.cell(row=HEADER_ROW + 1, column=1)


def lines_cell(lines: list[int]) -> str:
    """The "Lines" cell of a comment: the All points numbers it covers ("3, 7, 12"). The completeness check reads it back."""
    return ", ".join(str(n) for n in lines)


def applies_text(places) -> str | None:
    """The card's "Applies to" chips as lines of text: "p4 · Backpressure", one per place, no place twice; None when none. A field that
    stands on several pages names every one of them ("p1, 2, 3, 4 · Required relieving capacity"): no page is dropped without a mark."""
    seen: list[str] = []
    for pl in places or []:
        pages = [p for p in (pl.get("pages") or []) if p is not None] or (
            [pl["page"]] if pl.get("page") is not None else []
        )
        text = " · ".join(
            x
            for x in (
                "p" + ", ".join(str(p) for p in pages) if pages else "",
                str(pl.get("field") or "").strip(),
            )
            if x
        )
        if text and text not in seen:
            seen.append(text)
    return "\n".join(seen) or None


#: One colour per class, in the classes' order (most severe first; `aim_review_card.SEVERITIES`).
SEVERITY_FILLS = {
    "Must fix": "F8D7D3",
    "Should fix": "F9DFC4",
    "Check a value": "FCE8B2",
    "Missing information": "D6E4F8",
    "Clarification question": "E4DDF4",
    "Recommendation": "DDEFE3",
    "Please confirm": "E6E6E6",
}


def team_note(p: dict) -> str | None:
    """The team file's ONE note on the AI's own process for a card (owner, 19 Nov 2026: such words are never comment text and
    never in the contractor copy): the two readers' difference, a pairing of two paper values the AI chose, and (AI-first) the
    calculations by code with any unresolved discrepancy."""
    from app.aim_review.fail_words import PAIRED_TEAM_WORDS

    parts = [
        readers_words(p.get("readers")),
        PAIRED_TEAM_WORDS if p.get("paired") else None,
        calculation_words(p.get("code_note")),
        *(cut_words(c) for c in p.get("cut") or []),
        aim_review_editor_pass.team_words(p),
        flags_words(p.get("flags")),  # AI-first output: code's checks
        *wording.removed_words(
            p
        ),  # the checker's reason (`aim_review_to_confirm.CHECKER`)
    ]
    return " ".join(x for x in parts if x) or None


def calculation_words(code_note) -> str | None:
    """AI-first numbers: the calculations by code on a card's lines, any unresolved discrepancy with the AI (`fail_words.by_ai`) and
    the flags on the AI's lines (`fail_words.LINE_FLAGS`: quote or scope not verified, the contract's precedence), each said once, in the code note's own words (a reader who may not open the book sees no figure: `aim_review_view.line_view`)."""
    from app.aim_review.fail_words import CALCULATION, DISCREPANCY, LINE_FLAGS

    parts = [x.strip() for x in str(code_note or "").split(";")]
    heads = (CALCULATION, DISCREPANCY, *LINE_FLAGS)
    found = [x for x in parts if x.split(":", 1)[0].strip() in heads]
    return " ".join(f"{x[0].upper()}{x[1:]}." for x in dict.fromkeys(found)) or None


def flags_words(flags) -> str | None:
    """The team note's words for code's checks on an AI-first row (`aim_review_ai_first`); None when it has none."""
    return ("Flags: " + "; ".join(flags) + ".") if flags else None


def local_team_note(model: dict, note: str | None) -> str | None:
    """A row's team note, led by `aim_review_gate.LOCAL_TEAM_NOTE` when the run was made on the local model (planner 26 Nov
    2026): team file only. A Claude run's note is returned unchanged."""
    if not (model.get("engine") or {}).get("local"):
        return note
    from app import aim_review_gate

    return " ".join(x for x in (aim_review_gate.LOCAL_TEAM_NOTE, note) if x)


def cut_words(cut: dict) -> str:
    """The mark of a side-claim cut (owner's completeness rule: no text cut without a visible mark and the full text beside it):
    the page the paper answers the part on and the comment's full text before the cut. Team file only."""
    # a firm formula line took this AI comment's place (`aim_review.formulas.join_into`)
    if cut.get("kind") == "replaced":
        return f'This comment was replaced by a reading proven by code. Full text before: "{cut.get("before")}"'
    pages = ", ".join(str(x) for x in cut.get("pages") or [cut.get("page")])
    return f'A part the paper answers (page {pages}) was taken out of this comment. Full text before: "{cut.get("before")}"'


def readers_words(readers) -> str | None:
    """The team file's words for a card whose two readers differ (never in the comment's text, never in the contractor copy)."""
    if not isinstance(readers, dict):
        return None
    out = "Two readers differ."
    if readers.get("first") or readers.get("second"):
        out += f" First reader: {readers.get('first') or 'no label'}. Second reader: {readers.get('second') or 'no label'}."
    if readers.get("reason"):
        out += f" {readers['reason']}"
    return out


def comment_rows(model: dict, part: str = "comments") -> list[list]:
    """One row per COMMENT (one point, every place it applies to; `aim_review_view.comments_and_confirmations`); `part`
    "confirmations": one row per confirmation not sent, in the same columns."""
    out = []
    for p in model.get(part) or []:
        comment, c1 = cut(p["comment"])
        quote, c2 = cut(p["quote"])
        lines = p.get("lines") or [p["n"]]
        note = (
            f"Cut: the full text of each place is on the sheet {ALL_POINTS}, No. {lines_cell(lines)}."
            if c1 or c2
            else None
        )
        pages = p.get("pages") or ([p["page"]] if p["page"] is not None else [])
        page = wording.pages_cell(pages)
        said, c3 = cut(p.get("paper_says") or "")
        ask, c4 = cut(p.get("we_ask") or "")
        if c3 or (c4 and note is None):
            note = f"Cut: the full text of each place is on the sheet {ALL_POINTS}, No. {lines_cell(lines)}."
        if p.get("rejected_before"):  # the learner's note leads (team file only)
            note = " ".join(x for x in (p["rejected_before"]["note"], note) if x)
        cells = {
            "No.": p["n"], "Severity": p.get("severity"), "Basis": p.get("basis"), "Title": p.get("title"), "Paper says": said or None,
            "Rule says": p.get("rule_says") or None, "We ask": ask or None, "Applies to": applies_text(p.get("applies_to")),
            "Page": page, "Status": model["mark"], "Engineer decision": (p.get("decision") or {}).get("sentence"), "Team note (AI process)": local_team_note(model, team_note(p)), "Lines": lines_cell(lines), "Field": p["field"],
            "Shown label": p["shown_label"], "Comment": comment, "Quote": quote, "Standard": p.get("rule_book") or p["standard"] or wording.NO_BOOK, "Clause": p["clause"],
            "Source": evidence_authority.source_cell(wording.source_words(p["source"]), p.get("authority_words"), p.get("authority_note"), p.get("rule_approval")), "Item": p["item_id"], "Note": note,
        }  # fmt: skip
        out.append([cells[h] for h in comment_headers(model)])
    return out


def numbers_text(nums) -> str | None:
    """The judge's numbers in one line: "paper 25 bar <= rule 20 bar" (a part not given is left out); None when none."""
    if not isinstance(nums, dict):
        return None
    paper = " ".join(
        str(nums.get(k) or "") for k in ("paper_value", "paper_unit")
    ).strip()
    rule = " ".join(str(nums.get(k) or "") for k in ("rule_value", "rule_unit")).strip()
    words = " ".join(
        x
        for x in (
            paper and f"paper {paper}",
            str(nums.get("operator") or ""),
            rule and f"rule {rule}",
        )
        if x
    )
    return words or None


def _readable(code_note):
    """The code note as a person reads it: the raw key of the quote check in plain words (`comment_bar.plain_note`); "" and None as they were."""
    if not code_note:
        return code_note
    from app.aim_review import comment_bar

    return comment_bar.plain_note(code_note)


def point_rows(model: dict) -> list[list]:
    out = []
    for p in model["points"]:
        comment, _ = cut(p["comment"], EXCEL_CELL_LIMIT)
        quote, _ = cut(p["quote"], EXCEL_CELL_LIMIT)
        # no bare method word ("Met", "Not met") where a person reads: the file shows the shown label only (review R1, N2)
        out.append([p["n"], p["item_id"], p["field"], wording.page_words(p["page"]), p["shown_label"], p["topic"], comment, quote,
                    "yes" if p["quote_unverified"] else None, _readable(p["code_note"]), p.get("rule_book") or p["standard"] or wording.NO_BOOK, p["clause"],
                    evidence_authority.source_cell(wording.source_words(p["source"]), p.get("authority_words"), p.get("authority_note"), p.get("rule_approval")),
                    p.get("ask") or None, "yes" if p.get("deferred") else None, numbers_text(p.get("numbers")),
                    model["mark"]])  # fmt: skip
    return out


def severity_words(
    by_severity, boundary: str | None = None, sent_word: bool = True
) -> str | None:
    """ "Must fix 4 · Check a value 9 · Missing information 12 · Please confirm 16 (own sheet)", then what was counted ("the comments
    of this paper, this review"); None when the run has no card counts."""
    if not isinstance(by_severity, dict) or not by_severity:
        return None
    parts = [f"{k} {by_severity[k]}" for k in SEVERITY_FILLS if k in by_severity]
    # under the one definition of issued (`sent_word` False) a please-confirm question is issued: its sheet is named, never "not sent"
    words = " · ".join(parts).replace(
        "Please confirm",
        "Please confirm (own sheet, not sent)"
        if sent_word
        else f"Please confirm (sheet {TO_CONFIRM})",
    )
    if words and boundary:
        words += f" (counted over the comments of {boundary})"
    return words or None


def classes_v2(model: dict) -> bool:
    """Does the review show the six classes (`aim_review_card.RULE_CLASSES_V2`)? Its tiles then hold "Clarification question". A review
    signed before them has the four tiles: its team file keeps the columns and words it was signed with (no Basis, no count suffix)."""
    from .aim_review_card import CLARIFY

    by = (model.get("counts") or {}).get("by_severity")
    return not isinstance(by, dict) or not by or CLARIFY in by


def comment_headers(model: dict) -> tuple[str, ...]:
    """The columns of the comment tables: `COMMENT_HEADERS`, without "Basis" for a review signed before the six classes."""
    return (
        COMMENT_HEADERS
        if classes_v2(model)
        else tuple(h for h in COMMENT_HEADERS if h != "Basis")
    )


def tile_line(model: dict) -> str | None:
    """The first sheet's tile line: the count per class with what was counted (`severity_words`; a review signed before the six
    classes keeps its words, without the count's suffix)."""
    counts = model.get("counts") or {}
    boundary = counts.get("boundary") if classes_v2(model) else None
    return severity_words(counts.get("by_severity"), boundary, not issued_on(model))


def signoff_words(signoff) -> str | None:
    """ "Signed by Name, 2026-11-18, Approved with Comments" / "Not signed" / "Changed since the sign-off"; None for a model with none."""
    if not isinstance(signoff, dict):
        return None
    signed = signoff.get("signed") or {}
    if signoff.get("state") == "signed":
        # a sign-off of a local run says so
        made = f"; {signed['rough_draft']}" if signed.get("rough_draft") else ""
        return f"Signed by {signed.get('by')}, {str(signed.get('at') or '')[:10]}, {signed.get('code')}{made}"
    if signoff.get("state") == "changed":
        return (
            "Changed since the sign-off by "
            + f"{signed.get('by')}: a decision was made after it; sign again"
        )
    return "Not signed"


def _page_rows(model: dict) -> list[tuple[str, str]]:
    """The Summary's page lines: the pages not read, then the pages read with no point on them (`aim_review_pages_no_point`): said,
    never silent; no row at all when that line is absent, so a review signed before the rule keeps its file byte for byte."""
    not_read = " ".join(x["sentence"] for x in model.get("pages_not_read") or []) or (
        "none: every page had text or a picture reading"
        if model.get("pages_not_read_record") == "all_read"
        else "not recorded for this review"
    )
    line = model.get("pages_without_points")
    return [("Pages not read", not_read)] + (
        [("Pages read with no point", line["sentence"])] if line else []
    )


def _summary(ws: Worksheet, model: dict) -> None:
    _head(ws, "General review: summary")
    counts = model["counts"]
    lines: list[tuple[str, object]] = [
        (
            "",
            team_statement(counts["points"], counts["comments"])
            + f" ({counts['boundary']}).",
        ),
        ("", issued_line(model)),
        (
            "Status",
            (model.get("status_line") or model["status"])
            + (
                f": {model.get('stop_words') or model['stop_reason']}"
                if model.get("stop_reason")
                else ""
            ),
        ),
        ("Kind of paper", model["identity"].get("kind")),
        ("Equipment type", wording.equipment_cell(model["identity"])),
        ("Subject", model["identity"].get("subject")),
        ("Method", model["method"]),
        # a run on the local model names the model its engine reported, with its rough-draft label (a Claude run: no row)
        *(
            [("Model", model["engine"]["sentence"])]
            if (model.get("engine") or {}).get("local")
            else []
        ),
        # which model ran each step, from the run's own calls (planner 25 Nov 2026 22:40); a null prints as an empty cell
        (
            "Model by step",
            ((model.get("engine") or {}).get("by_step") or {}).get("sentence"),
        ),
        # WHICH AI wrote each step, from the run's own calls (owner, 16 Dec 2026; team file only, never the contractor copy)
        (
            "Written by",
            ((model.get("engine") or {}).get("written_by") or {}).get("sentence"),
        ),
        # piece G: the measured score of this paper's kind; a null prints as an empty cell ("below target" / "not measured yet")
        ("Measured score of this kind", (model.get("measured") or {}).get("sentence")),
        ("Comments by severity", tile_line(model)),
        # the planner's measure (19 Nov 2026): count and denominator, never a bare share
        ("Decided by code", (counts.get("decided_by_code") or {}).get("sentence")),
        ("Sign-off", signoff_words(model.get("signoff"))),
        *_page_rows(model),
        (
            "Steps that did not run",
            " ".join(x["sentence"] for x in model.get("steps_not_applied") or [])
            or "none",
        ),
    ]
    row = 4
    for label, value in lines:
        _put(ws, row, 1, label).font = Font(bold=True)
        _put(ws, row, 2, value)
        row += 1
    row += 1
    _put(ws, row, 1, "Points by label").font = Font(bold=True)
    row += 1
    for label, n in counts["by_shown_label"].items():
        _put(ws, row, 1, label or "(no label stored)")
        _put(ws, row, 2, n)
        row += 1
    row = _books_part(ws, model, row)
    row = _listed_papers_part(ws, model, row)
    row += 1
    _put(ws, row, 1, "Cost of this review (USD)").font = Font(bold=True)
    _put(ws, row, 2, wording.cost_cell(model.get("calls"), model["cost"]["usd"]))
    ws.column_dimensions["A"].width = 44
    ws.column_dimensions["B"].width = 80


def _listed_papers_part(ws: Worksheet, model: dict, row: int) -> int:
    """The other papers on the list shown before the start (not rule books): the page's own words (`listed_papers.view_of`, the one
    source): "Other papers listed: N of M used", the requests and characters sent, and each paper used or "listed, not used:
    <reason>" in plain words, the technical code only in the team note column. A paper the reader may not open is counted, never
    named. A run without the record (older, or the switch off) says nothing. Returns the next row."""
    got = model.get("listed_papers")
    if not got:
        return row
    row += 1
    _put(
        ws, row, 1, f"Other papers listed: {got['used']} of {got['listed']} used"
    ).font = Font(bold=True)
    row += 1
    _put(ws, row, 1, got["sentence"])
    row += 1
    if got.get("papers"):
        for c, h in enumerate(("Paper", "What became of it", "Team note"), 1):
            _put(ws, row, c, h).font = Font(bold=True)
        row += 1
    for p in got.get("papers") or []:
        _put(ws, row, 1, p.get("name"))
        if p.get("status") == "used":
            words = (
                f"used: pages given {p.get('pages_given') or 0} of {p.get('pages_held') or 0}; "
                f"{p.get('comments') or 0} comment{'' if p.get('comments') == 1 else 's'} cite{'s' if p.get('comments') == 1 else ''} it"
            )
            if p.get("quotes_not_found"):
                words += f"; {p['quotes_not_found']} quote{'' if p['quotes_not_found'] == 1 else 's'} not found by code"
            if p.get("pages_how"):
                words += f"; why these pages: {p['pages_how']}"
            if p.get("not_read"):
                words += f". {p['not_read']}"
        else:
            words = f"{p.get('status')}: {p.get('reason')}"
        _put(ws, row, 2, words)
        _put(
            ws, row, 3, p.get("code") or None
        )  # team note: the technical code behind the reason
        row += 1
    return row


def _books_part(ws: Worksheet, model: dict, row: int) -> int:
    """The summary's rule-book part (used, with each reason; not readable, counted; not held; not listed); returns the next row."""
    row += 1
    _put(ws, row, 1, "Rule books used").font = Font(bold=True)
    row += 1
    listed = model.get("documents_listed")
    if (
        listed
    ):  # an older run has no stored list: nothing is said (null renders as nothing)
        _put(ws, row, 1, listed["sentence"])
        row += 1
    for b in model["books"]:
        _put(ws, row, 1, b["title"])
        _put(ws, row, 2, b["why"])
        row += 1
    if model.get("books_not_readable"):
        _put(
            ws,
            row,
            1,
            f"{model['books_not_readable']} more rule book(s) the reader of this file may not open (counted, not named)",
        )
        row += 1
    if not model["books"] and not model.get("books_not_readable"):
        _put(ws, row, 1, "none")
        row += 1
    row += 1
    _put(ws, row, 1, "Rule books not held").font = Font(bold=True)
    row += 1
    for nh in model["not_held"]:
        _put(ws, row, 1, nh["name"])
        _put(ws, row, 2, nh["why"])
        row += 1
    if not model["not_held"]:
        _put(ws, row, 1, "none")
        row += 1
    kept = model.get("books_kept_out") or []
    if kept:  # held by the library, not used: the file says no reason (it is read by people who may not open the book)
        row += 1
        _put(ws, row, 1, "Rule books not available to this review").font = Font(bold=True)  # fmt: skip
        row += 1
        for b in kept:
            _put(ws, row, 1, b["name"])
            _put(ws, row, 2, b["why"])
            row += 1
    apart = model.get("project_documents_cited") or []
    if apart:
        row += 1
        _put(
            ws,
            row,
            1,
            f"Project documents cited, not held in the library: ask for them: {len(apart)}",
        ).font = Font(bold=True)
        row += 1
        for d in apart:
            _put(ws, row, 1, d["name"])
            _put(ws, row, 2, book_names.KIND_WORDS.get(d.get("kind"), ""))
            row += 1
    if model["unlisted_books"]["sentence"]:
        row += 1
        _put(ws, row, 1, model["unlisted_books"]["sentence"])
        row += 1
    return row


def reference_words(r: dict) -> str:
    """What was done with one part of the contract package, in words: its status, the pages that were READ (only pages of windows that
    came back count), and the reason (which pages were not read)."""
    out = str(r.get("status") or "")
    if r.get("pages_held"):
        out += f"; pages read {r.get('pages_read') or 0} of {r['pages_held']}"
    if r.get("reason"):
        out += f"; {r['reason']}"
    return out


def _how(ws: Worksheet, model: dict) -> None:
    _head(ws, "How this review was made")
    ck = model["checklist"]
    reused = ck["reused"]
    facts = [
        ("Checklist key", ck["key"]),
        ("Checklist items", ck["items"]),
        (
            "Items every review checks besides the checklist",
            f"{ck['always_items']} of {ck['always_of']} reported by the checking engineer"
            if ck.get("always_of")
            else ck.get("always_items"),
        ),
        ("Checklist built from", ck["built_from"]),
        (
            "Checklist",
            None
            if reused is None
            else (
                "reused from an earlier review" if reused else "built for this review"
            ),
        ),
        *[
            (f"Part of the contract: {r['part']}", reference_words(r))
            for r in model.get("references") or []
        ],
        ("Run", model["run_id"]),
        ("Started", model["created_at"]),
        ("Finished", model["finished_at"]),
        (
            "Seconds",
            None if model.get("seconds") is None else round(float(model["seconds"]), 1),
        ),
    ]
    row = 4
    for label, value in facts:
        _put(ws, row, 1, label).font = Font(bold=True)
        _put(ws, row, 2, value)
        row += 1
    row += 1
    for c, h in enumerate(
        (
            "Step",
            "Model",
            "USD",
            "Seconds",
            "Input tokens",
            "Output tokens",
            "Finished ok",
            "Code",
        ),
        1,
    ):
        _put(ws, row, c, h).font = Font(bold=True)
    for call in model["calls"]:
        row += 1
        ok = call.get("ok")
        app = wording.is_app_call(call)  # the Claude app lane: no cost, no tokens
        for c, v in enumerate(
            (call.get("step"), call.get("model"), wording.APP_COST if app else call.get("usd"), call.get("seconds"),
             None if app else call.get("input_tokens"), None if app else call.get("output_tokens"), None if ok is None else ("yes" if ok else "no"), call.get("code")), 1,
        ):  # fmt: skip
            _put(ws, row, c, v)
    _listed_papers_part(ws, model, row + 1)
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 50


def _all_points_statement(ws: Worksheet, model: dict) -> None:
    """The sheet All points' counts line ("N points reviewed, N in this file") and, beside it, how many of its lines the issue
    record joined (`aim_review_issue_join.shown_joins`: "N lines joined into M issues"; nothing when none, as before)."""
    _put(ws, 3, 1, team_statement(model["counts"]["points"]))
    joined = model.get("issue_joins")
    if isinstance(joined, dict) and joined.get("words"):
        _put(ws, 3, 2, joined["words"])


def build(model: dict) -> bytes:
    """The workbook of ONE general run, from the view's dict. Team copy only."""
    wb = Workbook()
    summary = wb.active
    summary.title = SUMMARY
    _summary(summary, model)
    # each cited book not held, the points to confirm, the points from engineering knowledge (a signed older review: none)
    for r, (label, value) in enumerate(
        aim_review_to_confirm.first_sheet(model, team=True), summary.max_row + 2
    ):
        _put(summary, r, 1, label).font = Font(bold=True)
        _put(summary, r, 2, value)
    ws = wb.create_sheet(COMMENTS)
    _head(
        ws,
        f"Comments: {model['counts']['comments']} of {model['counts']['points']} points",
    )
    _put(
        ws,
        3,
        1,
        f"{model['counts']['comments']} comments from {model['counts']['points']} points reviewed; every point is on the sheet {ALL_POINTS}.",
    )
    _table(
        ws,
        comment_headers(model),
        comment_rows(model),
    )
    ws = wb.create_sheet(confirm_sheet(model))
    title, intro = _confirm_words(model)
    _head(ws, title)
    _put(
        ws,
        3,
        1,
        intro
        + (
            " Also here, for the engineer: each point the AI alone read as not applying, or as met with no value compared by"
            " code, with the AI's reason; it goes to the contractor only once an engineer accepts it."
            if model["counts"].get("to_confirm")
            else ""
        ),
    )
    _table(ws, comment_headers(model), comment_rows(model, "confirmations"))
    if model.get("rejected_before"):
        ws = wb.create_sheet(REJECTED_BEFORE)
        n = len(model["rejected_before"])
        _head(ws, f"Rejected before (not raised again): {n}")
        _put(
            ws,
            3,
            1,
            f"{n} comments an engineer rejected before on the same rule and kind: kept here, never sent.",
        )
        _table(ws, comment_headers(model), comment_rows(model, "rejected_before"))
    ws = wb.create_sheet(ALL_POINTS)
    _head(ws, f"All points: {model['counts']['points']}")
    _all_points_statement(ws, model)
    _table(
        ws,
        POINT_HEADERS,
        point_rows(model),
    )
    ws = wb.create_sheet(HOW)
    _how(ws, model)
    aim_round2_sheet.add(wb, model)  # CRS Round 2 only; nothing for any other run
    out = BytesIO()
    wb.save(out)
    return out.getvalue()
