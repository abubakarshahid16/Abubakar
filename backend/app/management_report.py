"""THE MANAGEMENT REPORT, a PDF to hand to a manager or a stakeholder (owner, 24 Dec 2026: the report "can be far better", "so easy to use
that even stakeholders can use it").

ONE SHEET FIRST: what is late, what waits, what it means and what to decide. The lists behind it follow. The sentences are
`management_words` (the Dashboard's own, held to one set of cases) and the figures `management_figures.collect`; nothing is counted here.

HONEST BY RULE: a part that could not be read is named and never drawn as 0; a list that is not whole says how many it leaves out; no
text is cut (it wraps, over as many pages as it needs); no cost is guessed; the paper says whose documents it counts and that it is the
team copy.
"""

from __future__ import annotations

import html
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pymupdf

from . import management_words as W
from . import pdf_guard
from .config import settings
from .technical_query_inbox import SAUDI, when

WIDE, HIGH, LEFT, RIGHT = 595.0, 842.0, 44.0, 551.0
TOP, BOTTOM = 58.0, 780.0
Colour = tuple[float, float, float]


def _rgb(code: str) -> Colour:
    return tuple(int(code[i : i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


INK, SOFT, LINE, WHITE = _rgb("101a2b"), _rgb("4b5768"), _rgb("d5dbe3"), _rgb("ffffff")
NAVY, NAVY_SOFT, NAVY_TEXT = _rgb("0f1b2d"), _rgb("1d2c44"), _rgb("c3cedd")
TEAL, TEAL_SOFT = _rgb("0b7a6f"), _rgb("e8f2f1")
RED, GREY_BAR, PALE = _rgb("a3201a"), _rgb("aab4c1"), _rgb("e9edf2")

TEAM_COPY = "Team copy: AI, to be checked. Not for the contractor."
#: The Dashboard says the same at its top (`DashboardBrief.OWN_FIGURES`).
OWN_FIGURES = "These figures cover only the questions and papers you may open. The project can have more."
#: Rows of a long list printed in full; the rest are counted in a sentence and stay in the app.
LONG_LIST = 30

#: Signs that print nothing; one of them would end the line where it stands.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class _Sheet:
    """Pages written from top to bottom. `y` is where the next thing goes; `room` starts a new page when it would not fit."""

    @pdf_guard.guarded  # re-entrant: `render`, which draws on it, holds the same lock
    def __init__(self) -> None:
        self.pdf = pymupdf.open()
        self.plain, self.bold = pymupdf.Font("helv"), pymupdf.Font("hebo")
        self.new_page()

    def new_page(self) -> None:
        self.page = self.pdf.new_page(width=WIDE, height=HIGH)
        self.page.insert_font(fontname="RPlain", fontbuffer=self.plain.buffer)
        self.page.insert_font(fontname="RBold", fontbuffer=self.bold.buffer)
        self.y = TOP

    def room(self, need: float) -> None:
        if self.y + need > BOTTOM:
            self.new_page()

    def wrap(self, text: str, width: float, size: float, bold: bool = False) -> list[str]:
        """`text` in lines no wider than `width`; a word longer than a line is carried over, never cut off."""
        font = self.bold if bold else self.plain
        lines, line = [], ""
        for word in _CONTROL.sub(" ", str(text)).split():
            trial = f"{line} {word}" if line else word
            if font.text_length(trial, size) <= width:
                line = trial
                continue
            if line:
                lines.append(line)
            while font.text_length(word, size) > width and len(word) > 1:
                cut = len(word) - 1
                while cut > 1 and font.text_length(word[:cut], size) > width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        return [*lines, line] if line or not lines else lines

    def write(self, x: float, y: float, text: str, size: float, *, bold: bool = False, colour: Colour = INK, right: bool = False) -> None:
        """One line with its baseline at `y`; `right`: it ends at `x`."""
        font = self.bold if bold else self.plain
        long = font.text_length(text, size)
        if right:
            x -= long
        if all(font.has_glyph(ord(c)) for c in text):
            self.page.insert_text((x, y), text, fontsize=size, fontname="RBold" if bold else "RPlain", color=colour)
            return
        # another script (Arabic in a title): the PDF library's own text setter has the letters and their direction
        box = pymupdf.Rect(x, y - size * 1.1, min(x + max(long, 40) * 1.6, WIDE - 8), y + size * 0.6)
        css = f"font-size:{size}px;font-family:sans-serif;color:#{''.join(f'{round(c * 255):02x}' for c in colour)};{'font-weight:bold;' if bold else ''}"
        self.page.insert_htmlbox(box, f'<span style="{css}">{html.escape(text)}</span>', scale_low=0)

    def lines(self, x: float, width: float, text: str, size: float, *, bold: bool = False, colour: Colour = INK, lead: float = 1.38) -> None:
        """A paragraph from `y` down, over a page end when it must."""
        for part in self.wrap(text, width, size, bold):
            self.room(size * lead)
            self.y += size * lead
            self.write(x, self.y - size * 0.3, part, size, bold=bold, colour=colour)

    def tall(self, text: str, width: float, size: float, bold: bool = False, lead: float = 1.38) -> float:
        return len(self.wrap(text, width, size, bold)) * size * lead

    def box(self, x0: float, y0: float, x1: float, y1: float, fill: Colour, round_by: float = 0) -> None:
        if x1 - x0 < 0.4 or y1 - y0 < 0.4:
            return
        radius = min(round_by / min(x1 - x0, y1 - y0), 0.5) if round_by else None
        self.page.draw_rect(pymupdf.Rect(x0, y0, x1, y1), color=None, fill=fill, radius=radius)

    def rule(self, y: float) -> None:
        self.page.draw_line((LEFT, y), (RIGHT, y), color=LINE, width=0.7)

    # ------------------------------------------------------------------------------------------------------------- the parts

    def section(self, title: str, note: str = "", keep: float = 60) -> None:
        """A finding in one sentence with its boundary under it. `keep`: how much of what follows must stand on the same page."""
        self.room(30 + self.tall(title, RIGHT - LEFT, 14, True) + keep)
        self.y += 20 if self.y > TOP else 0
        self.lines(LEFT, RIGHT - LEFT, title, 14, bold=True, lead=1.3)
        if note:
            self.y += 1
            self.lines(LEFT, RIGHT - LEFT, note, 9.5, colour=SOFT)
        self.y += 8

    def table(self, columns: list[tuple[str, float]], rows: list[list[str]], *, red: int | None = None) -> None:
        """Every cell wraps; the head is repeated on a new page. `red`: the column whose words are late."""

        def head() -> None:
            x = LEFT
            for name, width in columns:
                self.write(x, self.y + 9, name, 8.5, bold=True, colour=SOFT)
                x += width
            self.y += 15
            self.rule(self.y)

        self.room(40)
        head()
        for row in rows:
            cells = [self.wrap(text, width - 8, 9.5, i == 0) for i, (text, (_, width)) in enumerate(zip(row, columns, strict=True))]
            tall = max(len(c) for c in cells) * 12.6 + 7
            if self.y + min(tall, BOTTOM - TOP - 20) > BOTTOM:
                self.new_page()
                head()
            for k in range(max(len(c) for c in cells)):  # line by line, so even one very long row goes over the page end whole
                if self.y + 14 > BOTTOM:
                    self.new_page()
                    head()
                self.y += 12.6
                x = LEFT
                for i, (cell, (_, width)) in enumerate(zip(cells, columns, strict=True)):
                    if k < len(cell):
                        self.write(x, self.y, cell[k], 9.5, bold=i == 0 or i == red, colour=RED if i == red else INK)
                    x += width
            self.y += 6
            self.rule(self.y)

    def bars(self, rows: list[tuple[str, str, float, float]]) -> None:
        """One bar per row, all to one scale: (name, words, the share that is done, the whole)."""
        most = max((whole for *_, whole in rows), default=0) or 1
        for name, words, done, whole in rows:
            self.room(27)
            self.write(LEFT, self.y + 9, name, 9.5, bold=True)
            self.write(RIGHT, self.y + 9, words, 9.5, colour=SOFT, right=True)
            wide = RIGHT - LEFT
            self.box(LEFT, self.y + 14, LEFT + wide * whole / most, self.y + 20, GREY_BAR)
            self.box(LEFT, self.y + 14, LEFT + wide * done / most, self.y + 20, TEAL)
            self.y += 27


# --------------------------------------------------------------------------------------------------------------- page one


def _cover(s: _Sheet, figures: dict[str, Any], found: list[dict], made: datetime) -> None:
    title = W.headline(figures, found)
    size = 23.0
    parts = s.wrap(title, RIGHT - LEFT - 20, size, True)
    high = 82 + len(parts) * size * 1.22 + 14
    s.box(0, 0, WIDE, high, NAVY)
    s.write(LEFT, 38, "Management report", 11, bold=True, colour=WHITE)
    s.write(RIGHT, 38, "RAG Intelligence System", 9.5, colour=NAVY_TEXT, right=True)
    s.write(LEFT, 54, f"{W.day_words(made.date())} {made.year}, {made:%H:%M} Saudi time", 9.5, colour=NAVY_TEXT)
    y = 82 + size * 0.75
    for part in parts:
        s.write(LEFT, y, part, size, bold=True, colour=WHITE)
        y += size * 1.22
    s.y = high + 14
    if figures.get("own_only"):
        s.lines(LEFT, RIGHT - LEFT, OWN_FIGURES, 10, bold=True)
        s.y += 6
    _key_figures(s, figures)
    gone = W.missing_figures(figures)
    if gone:
        s.y += 8
        s.lines(LEFT, RIGHT - LEFT, f"Not known right now: {', '.join(gone)}. This is not a count of zero.", 10, bold=True, colour=RED)


def _key_figures(s: _Sheet, figures: dict[str, Any]) -> None:
    brief = figures.get("brief")
    q = brief["queries"] if brief else None
    cells: list[tuple[str, str, bool]] = []
    if q:
        soon = sum(len(d["queries"]) for d in q["due"][:7])
        late, waiting = q["late"]["count"], q["waiting"]["count"]
        cells = [
            (W.n(late), W.plural(late, "contractor question past its deadline", "contractor questions past their deadline"), late > 0),
            (W.n(waiting), W.plural(waiting, "reply waits for an engineer to approve it", "replies wait for an engineer to approve them"), False),
            (W.n(soon), W.plural(soon, "more is due in the next 7 days, today included", "more are due in the next 7 days, today included"), False),
        ]
    if brief:
        d = brief["documents"]
        cells.append((f"{W.n(d['ready'])}", f"of {W.n(d['total'])} papers can be searched now", False))
    if not cells:
        return
    gap = 10.0
    wide = (RIGHT - LEFT - gap * (len(cells) - 1)) / len(cells)
    texts = [s.wrap(words, wide - 20, 8.8) for _, words, _ in cells]
    high = 40 + max(len(t) for t in texts) * 11.5 + 8
    for i, ((figure, _, late), text) in enumerate(zip(cells, texts, strict=True)):
        x = LEFT + i * (wide + gap)
        s.box(x, s.y, x + wide, s.y + high, PALE, 6)
        s.write(x + 10, s.y + 28, figure, 21, bold=True, colour=RED if late else INK)
        for k, part in enumerate(text):
            s.write(x + 10, s.y + 42 + k * 11.5, part, 8.8, colour=SOFT)
    s.y += high + 6


def _decisions(s: _Sheet, found: list[dict]) -> None:
    """The ranked list: how many, what, why it matters, and the question to settle."""
    asks = [x for x in found if x["decide"]]
    if not asks:
        return
    s.section("What needs a decision, most urgent first", keep=70)
    s.y -= 6
    x, wide = LEFT + 66, RIGHT - LEFT - 66
    for need in asks:
        # every other sentence of the Dashboard's panel; its rows are the lists on the next pages
        tall = 12 + s.tall(need["what"], wide, 11, True) + s.tall(need["title"], wide, 9.5) + s.tall(f"To decide: {need['decide']}", wide - 16, 9.8, True) + 10
        s.room(tall)
        s.rule(s.y)
        s.y += 6
        top = s.y
        s.write(LEFT, top + 17, W.n(need["count"]), 17 if need["count"] < 10_000 else 13, bold=True, colour=RED if need.get("late") else TEAL)
        what = need["what"]
        s.lines(x, wide, what[0].upper() + what[1:], 11, bold=True)
        s.lines(x, wide, f"{need['title']}.", 9.5, colour=SOFT)
        s.y += 3
        ask = s.wrap(f"To decide: {need['decide']}", wide - 16, 9.8, True)
        s.box(x, s.y, RIGHT, s.y + len(ask) * 13.5 + 6, TEAL_SOFT, 4)
        s.y += 2
        s.lines(x + 8, wide - 16, f"To decide: {need['decide']}", 9.8, bold=True, colour=TEAL)
        s.y += 10


# ---------------------------------------------------------------------------------------------------------- the lists behind


def _questions(s: _Sheet, q: dict | None) -> None:
    if not q:
        return
    late = q["late"]["rows"]
    if late:
        count = q["late"]["count"]
        s.section(
            f"{W.n(count)} contractor {W.plural(count, 'question is', 'questions are')} past {W.plural(count, 'its', 'their')} deadline",
            "A late reply can hold up the contractor\u2019s work. The app holds no cost figures, so it does not guess what a delay costs.",
        )
        shown = late[:LONG_LIST]
        s.table([("Number", 82), ("About", 220), ("Where it stands", 115), ("Deadline", 90)], [_question_row(r) for r in shown], red=3)
        _left_out(s, len(shown), count, "the Technical Queries and CFCs page")
    waiting = q["waiting"]["rows"]
    if waiting:
        count = q["waiting"]["count"]
        s.section(
            f"{W.n(count)} {W.plural(count, 'reply waits', 'replies wait')} for an engineer to approve {W.plural(count, 'it', 'them')}",
            "The app has written these replies. Nothing goes to a contractor until an engineer has read a reply and approved it.",
        )
        s.table([("Number", 82), ("About", 335), ("Deadline", 90)], [[r[0], r[1], r[3]] for r in map(_question_row, waiting)])
        _left_out(s, len(waiting), count, "the Technical Queries and CFCs page")
    if q["due"]:
        s.section(W.due_title(q["due"]), W.due_note(q), keep=120)
        _due_days(s, q["due"])


def _question_row(q: dict) -> list[str]:
    return [W.tag_of(q) or "No number", W.subject_of(q), q["status"], W.days_words(q["days_left"])]


def _left_out(s: _Sheet, shown: int, count: int, where: str) -> None:
    if count > shown:
        s.y += 4
        s.lines(LEFT, RIGHT - LEFT, f"{W.n(shown)} of {W.n(count)} are printed here. The whole list is on {where} in the app.", 9, colour=SOFT)


def _due_days(s: _Sheet, due: list[dict]) -> None:
    """How many replies are due on each day, Saudi days; the weekend is Friday and Saturday."""
    s.room(112)
    most = max((len(d["queries"]) for d in due), default=0) or 1
    wide = (RIGHT - LEFT) / len(due)
    base = s.y + 74
    for i, d in enumerate(due):
        count = len(d["queries"])
        x = LEFT + i * wide
        day = datetime.fromisoformat(d["day"])
        s.box(x + 2, s.y, x + wide - 2, base, PALE if day.weekday() not in (4, 5) else WHITE, 3)
        tall = 56 * count / most
        s.box(x + 7, base - tall, x + wide - 7, base, TEAL, 2)
        if count:
            s.write(x + wide / 2 + s.bold.text_length(str(count), 10) / 2, base - tall - 4, str(count), 10, bold=True, right=True)
        for k, words in enumerate(("Today" if i == 0 else W.DAY[day.weekday()][:3], f"{day.day} {W.MONTH[day.month - 1][:3]}")):
            s.write(x + wide / 2 + s.plain.text_length(words, 8) / 2, base + 12 + k * 10, words, 8, colour=SOFT, right=True)
    s.page.draw_line((LEFT, base), (RIGHT, base), color=GREY_BAR, width=0.8)
    s.y = base + 28


def _deliverables(s: _Sheet, delivery: dict | None) -> None:
    rows = W.late_deliverables(delivery)
    if not delivery or not rows:
        return
    count = len(rows)
    s.section(
        f"{W.n(count)} of {W.n(delivery['deliverables_total'])} deliverables in the register {W.plural(count, 'is', 'are')} late",
        "Their due date has passed and they are not approved.",
    )
    shown = rows[:LONG_LIST]
    s.table(
        [("Code", 82), ("Deliverable", 335), ("Deadline", 90)],
        [[a.get("wbs_code") or "No code", a["title"], W.days_words(-a["days_overdue"])] for a in shown],
        red=2,
    )
    _left_out(s, len(shown), count, "the Deliverables page")


def _documents(s: _Sheet, brief: dict) -> None:
    d = brief["documents"]
    note = []
    if d["reading"]:
        note.append(f"{W.n(d['reading'])} {W.plural(d['reading'], 'is', 'are')} still being read.")
    if d["not_searchable"]:
        note.append(
            f"{W.n(d['not_searchable'])} {W.plural(d['not_searchable'], 'is', 'are')} kept but cannot be searched: a scan without words, a workbook, or a reading that stopped."
        )
    s.section(W.reading_title(d), " ".join(note))
    kinds = sorted(d["kinds"], key=lambda k: -k["total"])
    s.bars(
        [
            (
                k["label"],
                f"{W.n(k['total'])}, all ready" if k["ready"] == k["total"] else f"{W.n(k['ready'])} of {W.n(k['total'])} ready",
                k["ready"],
                k["total"],
            )
            for k in kinds
        ]
    )
    open_lists = [(TIDY[x["id"]], x) for x in d["needs"] if x["id"] in TIDY and x["count"]]
    if open_lists:
        s.section("What still has to be put in order in the library", "Each of these lists can be opened and cleared on the Documents page.")
        s.table(
            [("Papers", 82), ("What is missing", 205), ("Why it matters", 220)],
            [[W.n(x["count"]), what, why] for (what, why), x in open_lists],
        )


#: The Documents page's lists, with what each one costs the reader.
TIDY = {
    "role": ("Nobody has said what the paper is for", "The app cannot be sure whether to check it, or to check others against it."),
    "same_number": ("Several files carry the same document number", "People may work from the wrong one until somebody chooses."),
    "kind": ("The type of paper is unclear", "It cannot be found under datasheets, drawings or any other type."),
    "revision": ("No revision and no issue date is recorded", "Nobody can tell from the list whether it is the newest."),
    "number": ("No document number is recorded", "It cannot be found by its number."),
    "title": ("No title is recorded", "The file name is shown instead."),
    "not_read_yet": ("The paper is not read yet", "Its words cannot be searched or used in an answer."),
}


def _standards(s: _Sheet, missing: list[dict] | None) -> None:
    if missing is None:
        return
    gaps = W.not_asked_for(missing)
    note = "Until a licensed copy is added, a review says the standard is not held and leaves that point to an engineer." if gaps else ""
    if len(gaps) > 8:
        note = f"The 8 cited most of {W.n(len(gaps))} are printed here. {note}"
    s.section(W.missing_title(gaps, len(missing)), note)
    if gaps:
        s.bars(
            [
                (g["identifier"], f"{W.n(len(g['cited_by']))} {W.plural(len(g['cited_by']), 'citation', 'citations')}", len(g["cited_by"]), len(g["cited_by"]))
                for g in gaps[:8]
            ]
        )


def _reviews(s: _Sheet, reviews: dict | None) -> None:
    if not reviews or not reviews.get("papers_with_a_review"):
        return
    r = reviews
    others = r["papers_with_a_review"] - r["reviews_signed"] - r["reviews_awaiting_decision"] - r["reviews_running"]
    rest = f" {W.n(others)} {W.plural(others, 'other has', 'others have')} not started, stopped, failed or ended with an engineer\u2019s code under the earlier method." if others > 0 else ""
    s.section(
        f"{W.n(r['reviews_signed'])} of {W.n(r['papers_with_a_review'])} reviewed papers {W.plural(r['reviews_signed'], 'is', 'are')} signed by an engineer",
        f"Counted by the newest review of each paper. {W.n(r['reviews_awaiting_decision'])} {W.plural(r['reviews_awaiting_decision'], 'waits', 'wait')} for a signature and {W.n(r['reviews_running'])} {W.plural(r['reviews_running'], 'is', 'are')} running now.{rest}",
        keep=0,
    )


def _changes(s: _Sheet, brief: dict) -> None:
    changes = [(c, W.change_words(c)) for c in brief["changes"]]
    changes = [(c, words) for c, words in changes if words]
    s.section("What changed since yesterday", "" if changes else "No new paper, correction, question or reply since yesterday.", keep=30 if changes else 0)
    if not changes:
        return
    rows = []
    for c, words in changes[:LONG_LIST]:
        at = when(c["at"]).astimezone(SAUDI)
        rows.append([f"{'Today' if at.date().isoformat() == brief['today'] else 'Yesterday'}, {at:%H:%M}", words])
    s.table([("When", 110), ("What", 397)], rows)
    _left_out(s, len(rows), len(changes), "the pages")


def _how_to_read(s: _Sheet, figures: dict[str, Any], found: list[dict]) -> None:
    brief = figures.get("brief")
    s.section("How to read this report", keep=40)
    lines = [
        TEAM_COPY,
        "It counts only the papers and questions that the person who made it may open. For an administrator, the system checks cover the whole app.",
        "The figures are the Dashboard\u2019s own, at the time printed on the first page. Days and times are Saudi time.",
        "The app holds no cost figures, so no cost is given or guessed.",
    ]
    if brief and brief["documents"].get("boundary"):
        lines.append(brief["documents"]["boundary"])
    if any(x["id"] == "system" for x in found):
        lines.append("The app also has checks about itself that need a look. They are listed on the Dashboard for the person who keeps it.")
    for line in lines:
        s.lines(LEFT, RIGHT - LEFT, line, 9.5, colour=SOFT)
        s.y += 3


# ------------------------------------------------------------------------------------------------------------------ the file


@pdf_guard.guarded
def render(figures: dict[str, Any]) -> Path:
    """The report as a PDF file in the data folder. `figures` come from `management_figures.collect`."""
    made = datetime.now(UTC).astimezone(SAUDI)
    found = W.needs(figures)
    brief = figures.get("brief")
    s = _Sheet()
    try:
        _cover(s, figures, found, made)
        _decisions(s, found)
        if brief:
            _questions(s, brief["queries"])
        _deliverables(s, figures.get("delivery"))
        if brief:
            _documents(s, brief)
        _standards(s, figures.get("missing"))
        _reviews(s, figures.get("reviews"))
        if brief:
            _changes(s, brief)
        _how_to_read(s, figures, found)
        total = len(s.pdf)
        for number, page in enumerate(s.pdf, start=1):
            s.page = page
            s.write(LEFT, 818, TEAM_COPY, 8, colour=SOFT)
            s.write(RIGHT, 818, f"Page {number} of {total}", 8, colour=SOFT, right=True)
        s.pdf.set_metadata({"title": "Management report", "author": "RAG Intelligence System"})
        folder = settings.data_dir / "management_reports"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"management-report-{uuid.uuid4()}.pdf"
        s.pdf.save(str(path), garbage=3, deflate=True)
        return path
    finally:
        s.pdf.close()
