"""Is one stored PDF really several documents combined into one file? (WP008, owner 2 Dec 2026.)

PURE: no database, no PDF library. The caller hands over the file's outline (`get_toc`) and, for every page,
the "Page N of M" marks found in its text; this module returns a PLAN: the parts, each with its page range in
the merged file and the METHOD that found it. `merged_split` reads the pages and acts on the plan.

ONE AUTOMATIC SIGNAL, THE COMBINE-FILES SIGNATURE (principal builder's decision after review A of #2051: footer
restarts split ordinary single documents in invented probes, a standard with appendices, a contract with exhibits,
a calculation with a cover). A "combine files" tool writes each file's NAME as a level-1 bookmark. The file is
split AUTOMATICALLY only when EVERY level-1 bookmark is a file name (.pdf, .docx, .msg ...), there are at least
two, the first starts on page 1 and they run in strictly increasing page order: so they cover every page, and a
part is never a gap. Bookmarks only on round page numbers (every 50th page) mark merge parts, not documents.

EVERYTHING ELSE IS AN OFFER, never split by itself: the file is read in WHOLE exactly as before, and the plan is
kept so a person can choose to split it (`merged_split.accept_offer`):
  - file-name bookmarks that do not meet the signature (a spec with two attachment bookmarks after its body);
  - FOOTER RESTARTS: a "Page N of M" footer (or "Page N/M", "Pg N of M") restarting at 1 at least twice (three
    or more runs from page 1), with at least two runs reaching "M of M". A restart nested inside a declared run
    stays in it when the outer numbering carries on; pages with no such footer between runs are their own
    "pages a-b" parts (never dropped, never glued to a neighbour); a run declaring more pages than are present
    is kept and marked incomplete ("1,586 of 3,486 pages present").
"SHEET N OF M" IS NEVER A SIGNAL: drawings and datasheets number their sheets per tag or per drawing.

A file that fits none of these is not merged and is read in exactly as before.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import pairwise

OUTLINE, FOOTER, GAP = "outline", "footer", "gap"

#: A bookmark title that is a file name: ends in a file type a combine tool takes in.
FILE_NAME = re.compile(
    r"\.(pdf|docx?|xlsx?|xlsm|msg|eml|pptx?|txt|csv|rtf|tiff?|jpe?g|png|dwg|dxf|zip)\s*$",
    re.IGNORECASE,
)
#: "Page 3 of 12", "PAGE: 3 OF 12", "Page 3/12", "Pg. 3 of 12"; line breaks allowed inside. Never "Sheet".
FOOTER_MARK = re.compile(
    r"\b(?:page|pg\.?)\s*:?\s*(\d{1,5})\s*(?:of|/)\s*(\d{1,5})\b", re.IGNORECASE
)
#: No real document declares more pages than this; a larger "of" is a date or a code, not a page count.
MAX_DECLARED_PAGES = 20_000
#: Bookmarks on every 50th page (or a multiple of 50) mark merge parts, not documents.
ROUND_STEP = 50
#: Runs that start at page 1 before the footer signal counts: "restarts at 1 at least twice".
MIN_RUNS_FROM_ONE = 3
#: Runs that reach "M of M": the restarts are real documents, not a cover page numbered on its own.
MIN_COMPLETE_RUNS = 2


@dataclass(frozen=True)
class Part:
    """One document inside the merged file. Pages are 1-based and inclusive, in the merged file."""

    first_page: int
    last_page: int
    method: str
    title: str | None = None
    declared_pages: int | None = None
    incomplete: str | None = None

    @property
    def pages(self) -> int:
        return self.last_page - self.first_page + 1


@dataclass(frozen=True)
class Plan:
    """`merged` False: read the file in as one document, exactly as before. `merged` True and `automatic` False:
    read it in whole as before, and keep the parts as an OFFER a person may accept."""

    merged: bool
    method: str | None
    parts: tuple[Part, ...] = ()
    facts: dict = field(default_factory=dict)
    automatic: bool = False


def footer_marks(text: str) -> list[tuple[int, int]]:
    """Every (N, M) "Page N of M" mark on one page's text, in reading order, without repeats."""
    seen: list[tuple[int, int]] = []
    for n_text, m_text in FOOTER_MARK.findall(text or ""):
        n, m = int(n_text), int(m_text)
        if 1 <= n <= m <= MAX_DECLARED_PAGES and (n, m) not in seen:
            seen.append((n, m))
    return seen


# ------------------------------------------------------------------------------------------------ outline


def _round_markers(starts: list[int]) -> bool:
    """True when every bookmark after the first sits on a round page (a multiple of 50 pages in)."""
    later = starts[1:]
    return len(later) >= 2 and all((page - 1) % ROUND_STEP == 0 for page in later)


def outline_plan(toc: list, page_count: int) -> tuple[list[Part] | None, dict]:
    """Parts from file-name bookmarks, or None with the reason in the facts."""
    level1 = [
        (str(title).strip(), int(page)) for level, title, page, *_ in toc if level == 1
    ]
    named = [
        (title, page)
        for title, page in level1
        if FILE_NAME.search(title) and 1 <= page <= page_count
    ]
    facts = {"bookmarks_level1": len(level1), "bookmarks_file_names": len(named)}
    starts = [page for _, page in named]
    if len(named) < 2:
        return None, {**facts, "outline": "fewer than two file-name bookmarks"}
    if any(b <= a for a, b in pairwise(starts)):
        return None, {**facts, "outline": "file-name bookmarks are not in page order"}
    if _round_markers(starts):
        return None, {
            **facts,
            "outline": "bookmarks only mark merge parts at round page numbers",
        }
    parts: list[Part] = []
    facts["outline_automatic"] = len(named) == len(level1) and starts[0] == 1
    if starts[0] > 1:
        parts.append(Part(1, starts[0] - 1, GAP))
    for index, (title, page) in enumerate(named):
        end = starts[index + 1] - 1 if index + 1 < len(starts) else page_count
        parts.append(Part(page, end, OUTLINE, title=title))
    return parts, {**facts, "outline": "file-name bookmarks"}


# ------------------------------------------------------------------------------------------------ footer


@dataclass
class _Series:
    """Consecutive pages whose numbering carries on: same M, N up by one each page."""

    start: int
    end: int
    total: int
    first_n: int
    last_n: int


def _choose(marks: list[list[tuple[int, int]]]) -> list[tuple[int, int] | None]:
    """One mark per page: the one that carries the previous page's numbering on, else a page 1, else the first."""
    chosen: list[tuple[int, int] | None] = []
    previous: tuple[int, int] | None = None
    for page_marks in marks:
        pick = None
        if previous is not None:
            pick = next(
                (
                    mk
                    for mk in page_marks
                    if mk[1] == previous[1] and mk[0] == previous[0] + 1
                ),
                None,
            )
        if pick is None:
            pick = next((mk for mk in page_marks if mk[0] == 1), None)
        if pick is None and page_marks:
            pick = page_marks[0]
        chosen.append(pick)
        previous = pick
    return chosen


def _series(chosen: list[tuple[int, int] | None]) -> list[_Series]:
    out: list[_Series] = []
    for page, mark in enumerate(chosen, start=1):
        if mark is None:
            continue
        n, total = mark
        last = out[-1] if out else None
        if (
            last is not None
            and last.end == page - 1
            and last.total == total
            and n == last.last_n + 1
        ):
            last.end, last.last_n = page, n
        else:
            out.append(_Series(page, page, total, n, n))
    return out


def _continuation(series: list[_Series], start: int, run: _Series) -> int | None:
    """The later series that carries `run`'s own numbering on after a nested restart, if any.

    The search stops at a fresh "1 of M" with the same M: a new document of that length means `run` ended."""
    for index in range(start, len(series)):
        candidate = series[index]
        if candidate.total != run.total:
            continue
        if candidate.first_n == run.last_n + 1:
            return index
        if candidate.first_n == 1:
            return None
    return None


def _runs(series: list[_Series]) -> list[_Series]:
    runs: list[_Series] = []
    index = 0
    while index < len(series):
        head = series[index]
        run = _Series(head.start, head.end, head.total, head.first_n, head.last_n)
        index += 1
        while run.last_n < run.total:
            found = _continuation(series, index, run)
            if found is None:
                break
            run.end, run.last_n = series[found].end, series[found].last_n
            index = found + 1
        runs.append(run)
    return runs


def _incomplete(run: _Series) -> str | None:
    if run.first_n == 1 and run.last_n == run.total:
        return None
    present = run.last_n - run.first_n + 1
    return f"{present:,} of {run.total:,} pages present"


def _with_gaps(parts: list[Part], page_count: int) -> list[Part]:
    """Every page in exactly one part: pages between runs become their own "pages a-b" parts."""
    out: list[Part] = []
    page = 1
    for part in parts:
        if part.first_page > page:
            out.append(Part(page, part.first_page - 1, GAP))
        out.append(part)
        page = part.last_page + 1
    if page <= page_count:
        out.append(Part(page, page_count, GAP))
    return out


def footer_plan(marks: list[list[tuple[int, int]]]) -> tuple[list[Part] | None, dict]:
    """Parts from "Page N of M" restarts, or None with the reason in the facts."""
    runs = _runs(_series(_choose(marks)))
    from_one = [run for run in runs if run.first_n == 1]
    complete = [run for run in from_one if run.last_n == run.total]
    facts = {
        "pages_with_page_marks": sum(1 for page_marks in marks if page_marks),
        "runs": len(runs),
        "runs_from_page_one": len(from_one),
        "runs_complete": len(complete),
    }
    if len(from_one) < MIN_RUNS_FROM_ONE or len(complete) < MIN_COMPLETE_RUNS:
        return None, {**facts, "footer": "page numbering does not restart often enough"}
    parts = [
        Part(
            run.start,
            run.end,
            FOOTER,
            declared_pages=run.total,
            incomplete=_incomplete(run),
        )
        for run in runs
    ]
    return _with_gaps(parts, len(marks)), {**facts, "footer": "page numbering restarts"}


# ------------------------------------------------------------------------------------------------ the plan


def plan(toc: list, marks: list[list[tuple[int, int]]]) -> Plan:
    """The outline first (a combine tool's own record of what it joined), then the footers."""
    page_count = len(marks)
    parts, outline_facts = outline_plan(toc, page_count)
    method = OUTLINE
    footer_facts: dict = {}
    if parts is None:
        parts, footer_facts = footer_plan(marks)
        method = FOOTER
    facts = {"pages": page_count, **outline_facts, **footer_facts}
    if parts is None or len(parts) < 2:
        return Plan(False, None, (), facts)
    facts.update(
        parts=len(parts),
        gap_parts=sum(1 for part in parts if part.method == GAP),
        incomplete_parts=sum(1 for part in parts if part.incomplete),
    )
    automatic = method == OUTLINE and bool(facts.get("outline_automatic"))
    return Plan(True, method, tuple(parts), facts, automatic)
