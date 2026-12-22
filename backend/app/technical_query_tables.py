"""A TABLE ROW IS KEPT AS A SOURCE WITH ALL ITS CELLS (measured on the owner's library, 22 Dec 2026: of the table passages of a contract's
clarification record none was kept whole; the longest cell alone stood for the row, so COMPANY's short answer beside a bidder's long
question was lost and the reply said it was not held).

The library stores a table row as "| cell | cell |", with the lines of one cell joined by " - ". The page's own text has neither mark, and
often gives the cells in another order, so a row is never one run of words on its page. Here each cell is checked ALONE on the page: a cell
that stands there word for word is kept, a cell that does not is shown as "…" (never guessed), and the borders stay, so the reader sees
where the question ends and the answer begins. A joined line keeps a line break in place of the hyphen the page does not print. A short
cell ("N/A", "10") stands on almost any page: it rides along only with a longer cell of its row that is found.

That the cells belong to one row rests on the library's own reading of the table; code proves only that each cell stands on the page.

Code only; text handling on this computer; nothing is stored, sent or logged here.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from functools import lru_cache

#: Shown in place of a cell, a line of a cell or a row that is not on the page word for word.
LEFT_OUT = "…"
#: A piece this long says something of its own; a shorter one proves nothing alone.
LONG = 12
_ROW = re.compile(r"^[ \t]*\|.*\|[ \t]*$")
_RULE = re.compile(r"^[ \t|:-]*$")
_JOIN = " - "


def _squash(text: str) -> str:
    return " ".join((text or "").split())


def is_row(line: str) -> bool:
    return bool(_ROW.match(line)) and line.count("|") >= 2


def _cut_ends(lines: list[str]) -> tuple[int | None, int | None]:
    """(the first line when it is the END of a row, the last line when it is the BEGINNING of one): the library cuts a row that is too long
    for one passage in two, and neither half has both borders."""
    full = [i for i, line in enumerate(lines) if line.strip()]
    if not full:
        return None, None
    first, last = lines[full[0]].strip(), lines[full[-1]].strip()
    above = lines[full[-2]].strip() if len(full) > 1 else ""  # cut just behind a border: fewer cells than the row above it
    short = is_row(above) and is_row(last) and last.count("|") < above.count("|")
    return (full[0] if "|" in first and first[-1] == "|" and first[0] != "|" else None,
            full[-1] if short or (last[0] == "|" and last[-1] != "|" and last.count("|") >= 2) else None)  # fmt: skip


def has_rows(text: str) -> bool:
    lines = (text or "").splitlines()
    return any(is_row(line) for line in lines) or _cut_ends(lines) != (None, None)


#: The longest passage with a joined row (what one source hands to the reply's writer: `most_shown`; a longer one stays as it was found, so
#: nothing the search found is cut off behind it), and the fewest characters two passages must share to be joined.
MOST_TEXT = 6000
SHARED = 20


def _join(left: str, right: str) -> tuple[str, int] | None:
    """(`left` and the passage after it as one text, where `right` begins in it), joined at the words both hold; None when they share too
    little. The cut may fall inside a word: the last word of `left`, or the first of `right`, may then differ from the other's."""
    a, b = re.findall(r"\S+\s*", left), re.findall(r"\S+\s*", right)
    ours, theirs = [w.strip() for w in a], [w.strip() for w in b]
    for off_a, off_b in ((0, 0), (1, 0), (0, 1), (1, 1)):
        mine, other = ours[: len(ours) - off_a], theirs[off_b:]
        for size in range(min(len(mine), len(other), 400), 0, -1):
            if mine[-size:] == other[:size] and len(" ".join(other[:size])) >= SHARED:
                kept = a[: len(mine)]
                return "".join(kept) + ("" if kept[-1][-1:].isspace() else " ") + "".join(b[off_b + size :]), len("".join(kept[:-size]))
    return None


def joined(conn, passage: dict) -> dict:
    """`passage` with a table row that the library cut in two made whole from the passages next to it (count of 23 Dec 2026: in every lost
    answer of a contract's clarification record the row was cut inside COMPANY's answer, and the bidder's question was kept alone). Only
    the cut row is added, with its pages; the passage is unchanged when nothing is cut or the neighbour does not carry the row on."""
    text = str(passage.get("text") or "").strip()
    doc, start, end = passage.get("document_id"), passage.get("page_start"), passage.get("page_end")
    lines = text.splitlines()
    head, tail = _cut_ends(lines)
    if (head is None and tail is None) or not doc or start is None or passage.get("evidence_kind"):
        return passage
    own = [o for o, t in conn.execute("SELECT ordinal,text FROM chunks WHERE document_id=? AND page_start=?", (doc, start)) if str(t).strip() == text]
    if len(own) != 1:
        return passage  # not a passage of the library, or one that stands twice
    end = start if end is None else end

    def near(step: int):
        for n in (1, 2, 3):
            row = conn.execute("SELECT text,page_start,page_end FROM chunks WHERE document_id=? AND ordinal=?", (doc, own[0] + step * n)).fetchone()
            if row is None:
                return
            yield str(row[0]).strip(), row[1], row[2] if row[2] is not None else row[1]

    width = lines[tail - 1].count("|") if tail and is_row(lines[tail - 1]) else 0  # the cells of the row above, when it is known

    def line_at(words: str, at: int) -> tuple[int, str]:
        n = words.count("\n", 0, at)
        return n, words.split("\n")[n].strip()

    def made_whole(step: int, i: int) -> tuple[str, int] | None:
        """The cut line `i` made whole from the passages before or after it, with the furthest page it reaches."""
        so_far, page = "\n".join(lines), start if step < 0 else end
        for words, first, last in near(step):
            if (page - first if step < 0 else last - page) > 1:
                return None
            both = _join(words, so_far) if step < 0 else _join(so_far, words)
            if both is None:
                return None
            so_far, page = both[0], min(page, first) if step < 0 else max(page, last)
            n, row = (i, so_far.split("\n")[i].strip()) if step > 0 else line_at(so_far, both[1])
            if len(row) > MOST_TEXT:
                return None
            if is_row(row) and (step < 0 or row.count("|") >= width):
                return row, page
            if n != (0 if step < 0 else so_far.count("\n")):
                return None  # the line ends without a border
        return None

    for step, i in ((1, tail), (-1, head)):
        if i is not None and (row := made_whole(step, i)):
            lines[i] = row[0]
            start, end = (row[1], end) if step < 0 else (start, row[1])
    whole = "\n".join(lines)
    return passage if whole == text or len(whole) > MOST_TEXT else {**passage, "text": whole, "page_start": start, "page_end": end}


def stands(piece: str, on: str) -> bool:
    """`piece` is on the page text `on` (both squashed) as whole words: "5" is not in "15", nor "10 bar" in "110 bar"."""
    at = on.find(piece) if piece else -1
    while at >= 0:
        end = at + len(piece)
        left = at == 0 or not (piece[0].isalnum() and on[at - 1].isalnum())
        right = end == len(on) or not (piece[-1].isalnum() and on[end].isalnum())
        if left and right:
            return True
        at = on.find(piece, at + 1)
    return False


#: Marks the library's reading of a page and the page's own text print differently: curly and straight quotes, joined letters.
_SAME = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl"}


def _even(text: str) -> tuple[str, list[int]]:
    """(`text` without spaces, underscores and hidden marks and with one form of quote, the place in `text` of each of its characters)."""
    out: list[str] = []
    places: list[int] = []
    for i, c in enumerate(text):
        if c.isspace() or c in "_\u00ad\u200b\ufeff":
            continue
        for x in _SAME.get(c, c):
            out.append(x)
            places.append(i)
    return "".join(out), places


_even_page = lru_cache(maxsize=4)(_even)


def own_words(piece: str, on: str) -> str | None:
    """`piece` as the page itself prints it: as it is, or, for a LONG piece, the page's own words that differ from it only in spaces,
    underscores and the form of a quote mark ("001 00" beside "001_00"). None when the page has neither. Never a word of the library's."""
    if stands(piece, on):
        return piece
    if "|" in piece or len(plain := _even(piece)[0]) < LONG:
        return None
    page, places = _even_page(on)
    at = page.find(plain)
    while at >= 0:
        words = on[places[at] : places[at + len(plain) - 1] + 1]
        left = places[at] == 0 or not (words[0].isalnum() and on[places[at] - 1].isalnum())
        end = places[at] + len(words)
        if left and (end == len(on) or not (words[-1].isalnum() and on[end].isalnum())):
            return words
        at = page.find(plain, at + 1)
    return None


#: A lost piece that holds one of these may turn what stands beside it into its opposite: the whole cell is then left out.
_TURNS = re.compile(
    r"\b(?:not|never|nor|no|none|cannot|without|unless|except|exclu\w*|omit\w*|cancel\w*|incorrect|contrary|only|if|until|subject|provided|instead|other than|"
    r"refus\w*|reject\w*|declin\w*|disagree\w*|delet\w*|void\w*|withdr\w*|supersed\w*|exempt\w*|waive\w*)\b|n['’]t\b|\bnon-|-$",
    re.IGNORECASE,
)
#: The most joined lines tried as one run (a longer run is kept in parts, each on the page).
_MOST_JOINED = 12


def _marks_before(piece: str, on: str) -> set[bool]:
    """Whether "- " stands before `piece`, for every place it has on the page as whole words; a dash of another form counts as both
    (whether it is a minus is not known)."""
    out: set[bool] = set()
    at = on.find(piece)
    while at >= 0 and len(out) < 2:
        if stands(piece, on[max(0, at - 1) : at + len(piece) + 1]):
            before = on[max(0, at - 2) : at]
            out |= {before == "- "} if before == "- " or not re.search(r"[-\u2010-\u2015\u2212] ?$", before) else {True, False}
        at = on.find(piece, at + 1)
    return out


def _cell(cell: str, on: str) -> tuple[str, list[str], int]:
    """(the cell as kept, its found pieces, the characters not found). A " - " the page prints itself ("- 29 °C", "10 - 20 bar") stays."""
    cell = _squash(cell)
    if not cell or (whole := own_words(cell, on)):
        return (whole, [whole], 0) if cell else ("", [], 0)
    parts = [p.strip() for p in cell.split(_JOIN) if p.strip()]
    kept: list[str] = []
    found: list[str] = []
    lost: list[str] = []
    broken = False
    at = 0
    while at < len(parts):
        best, piece = 0, ""
        for size in range(1, min(_MOST_JOINED, len(parts) - at) + 1):
            if words := own_words(_JOIN.join(parts[at : at + size]), on):
                best, piece = size, words
        if not best:
            lost.append(parts[at])
            if not kept or kept[-1] != LEFT_OUT:
                kept.append(LEFT_OUT)
            at += 1
            continue
        broken = broken or (kept[-1:] == [LEFT_OUT] and not re.search(r"[.;:?!]$", parts[at - 1]))
        if at:
            before = _marks_before(piece, on)
            if before == {True}:  # wherever the page prints it, a mark stands before it: a minus sign is never lost
                piece = f"- {piece}"
            elif True in before and piece[0].isdigit():  # with and without: whether it is a minus here is not known
                return LEFT_OUT, [], len(cell)
        kept.append(piece)
        found.append(piece)
        at += best
    # a sentence that begins in a lost line may say anything about what follows it
    if broken or any(_TURNS.search(p) for p in lost):
        return LEFT_OUT, [], len(cell)
    return "\n".join(kept), found, sum(map(len, lost))


def _part_of_cell(cell: str, on: str, *, head: bool) -> tuple[str, list[str], int]:
    """A cell cut by the end of its passage (`head`: by its beginning), kept as `_cell` keeps one and marked where it was cut; the word the
    cut fell in is left out."""
    cell = _squash(cell)
    short = cell.partition(" ")[2] if head else cell.rpartition(" ")[0]
    words = own_words(cell, on) or (own_words(short, on) if short else None)
    kept, found, lost = (words, [words], 0) if words else _cell(cell, on)
    if kept in ("", LEFT_OUT):
        return LEFT_OUT, found, lost
    return (f"{LEFT_OUT} {kept}" if head else f"{kept} {LEFT_OUT}"), found, lost


def _row(line: str, on: str, *, head: bool = False, tail: bool = False) -> tuple[str | None, bool]:
    """(the row with each cell as it stands on the page, whether more of it is lost than kept). A cell that says something of its own keeps
    the row whatever its other cells lose (COMPANY's short answer beside a long question that could not be read: the gap shows as "…");
    None when no such cell stands there. `head`, `tail`: its first or last cell is cut by the passage's own beginning or end."""
    line = line.strip()
    parts = line[0 if head else 1 : None if tail else -1].split("|")
    cells = [_part_of_cell(c, on, head=head and i == 0) if (head and i == 0) or (tail and i == len(parts) - 1) else _cell(c, on) for i, c in enumerate(parts)]
    found = [p for _k, pieces, _l in cells for p in pieces]
    lost = sum(n for _k, _p, n in cells)
    if not found or (lost and max(map(len, found)) < LONG):
        return None, bool(lost)
    return "| " + " | ".join(k for k, _p, _l in cells) + " |", lost > sum(map(len, found))


def whole_words(run: str | None, on: str) -> str | None:
    """`run` without the half word it may end in ("150" of the page's "150mm")."""
    run = _squash(run or "")
    while run and not stands(run, on):
        run = run.rpartition(" ")[0]
    return run or None


def most_shown(text: str, limit: int) -> int:
    """The characters of a source that the reply's writer is given: a passage with table rows up to MOST_TEXT, its answer often comes last."""
    return max(limit, MOST_TEXT) if has_kept_rows(text) else limit


def on_page(text: str, on: str, run: Callable[[str], str | None]) -> str | None:
    """The passage `text` with its table rows kept cell by cell and its other lines verbatim (`run`: the longest verbatim run of other
    text, or None); None when no table row of it stands on the page. A row of which more is lost than kept is followed by its longest run,
    marked as cut on both sides: a bidder's question is never shown as if it were the whole row. `on`: the squashed text of the pages."""
    out: list[str] = []
    rows = 0
    prose: list[str] = []

    def flush() -> None:
        words = _squash(" ".join(prose))
        prose.clear()
        if not words:
            return
        whole = stands(words, on)
        kept = words if whole else run(words)
        out.append(kept if whole else f"{kept} {LEFT_OUT}" if kept else LEFT_OUT)  # what is shortened or missing says so

    lines = text.splitlines()
    head, tail = _cut_ends(lines)
    for i, line in enumerate(lines):
        if not is_row(line) and i not in (head, tail):
            prose.append(line)
            continue
        flush()
        if _RULE.match(line):
            continue
        row, poor = _row(line, on, head=i == head, tail=i == tail)
        most = run(_squash(line)) if poor else None
        most = whole_words(most, on)
        most = None if most and row and stands(most, _squash(row)) else most
        rows += bool(row or most)
        row = row or f"| {LEFT_OUT} |"
        if not (out and out[-1] == row == f"| {LEFT_OUT} |"):
            out.append(row)
        if most:
            out.append(f"{LEFT_OUT} {most} {LEFT_OUT}")
    flush()
    kept = "\n".join(out)
    return kept if rows and max(map(len, pieces(kept)), default=0) >= LONG else None


def pieces(quote: str) -> list[str]:
    """Every piece of a kept passage that must stand on its pages: each cell whole or line by line, and the text between the rows."""
    return [_squash(p) for p in re.split(r"\||" + LEFT_OUT, quote) if _squash(p)]


def still_on_page(quote: str, on: str) -> bool:
    """A kept passage with table rows is still on its pages: every cell of it, whole or line by line."""
    if not has_kept_rows(quote):
        return False
    parts = pieces(quote)
    return bool(parts) and all(stands(p, on) or all(stands(_squash(x), on) for x in quote_lines(quote, p)) for p in parts)


def quote_lines(quote: str, part: str) -> list[str]:
    """The lines of the piece `part` (squashed) as the kept passage breaks them."""
    for raw in re.split(r"\||" + LEFT_OUT, quote):
        if _squash(raw) == part:
            return [line for line in raw.splitlines() if line.strip()]
    return [part]


def _stands_for(e: dict, whole: dict) -> bool:
    """`whole` (with its cells) says all that `e` says: the same place, kind and standing, and every word of `e` stands in it in one run."""
    if (e.get("document_id") != whole.get("document_id") or any(e.get(k) != whole.get(k) for k in ("evidence_kind", "revision_standing"))
            or (whole.get("page_start") or 0) > (e.get("page_start") or 0) or (whole.get("page_end") or 0) < (e.get("page_end") or 0)):  # fmt: skip
        return False
    mine, theirs = (_squash((x.get("exact_quote") or "").replace("|", " ")) for x in (e, whole))
    return bool(mine) and len(theirs) > len(mine) and stands(mine, theirs)


def whole_only(rows: list[dict]) -> list[dict]:
    """The sources without one that another says whole (`_stands_for`: a row kept before as its longest cell alone): the whole one takes
    its place, as a copy naming what it covers. A source an engineer has verified always stays."""
    whole = [o for o in rows if has_kept_rows(o.get("exact_quote") or "")]
    out: dict[int, dict] = {}
    for e in rows:
        pick = e if e.get("evidence_state") == "verified" else next((o for o in whole if o is not e and _stands_for(e, o)), e)
        entry = out.setdefault(id(pick), dict(pick))
        if pick is not e:
            entry["covers"] = [*(entry.get("covers") or []), e.get("id")]
    return list(out.values())


def has_kept_rows(quote: str) -> bool:
    return bool(re.search(r"^[ \t]*\|", quote or "", re.MULTILINE))


def shown(quote: str) -> str:
    """A kept passage as a person reads it in the Word file: cells parted by " / ", no borders, an empty one named. Any other quote is unchanged."""
    if not has_kept_rows(quote):
        return quote
    out: list[str] = []
    for row in re.split(r"(?m)(^[ \t]*\|.*?\|[ \t]*$)", quote, flags=re.DOTALL):
        if row.strip():
            s = row.strip()  # only a closed row has cells; of any other text a border read at the start of a line goes, never a character
            cells = s[1:-1].split("|") if len(s) > 1 and s[0] == s[-1] == "|" else [re.sub(r"(?m)^[ \t]*\|[ \t]*", "", row)]
            out.append(" / ".join(c.strip() or "(blank)" for c in cells))
    return "\n".join(out)


_SAYS_WHO = re.compile(
    r"\b(?:response|reply|answer|query|question|request|clarification|comment)s?\b", re.IGNORECASE
)


#: The title of another part or table, never the rest of an answer.
_PART = re.compile(r"(?:part|section|table|schedule|appendix|annex|attachment)\b", re.IGNORECASE)
_ROW_NO = re.compile(r"^(\d{1,6})\.?$")


def _rows_back(conn, document_id: str, page: int):
    """The document's table rows from `page` back, the nearest first: (first page, last page, cells, a heading by its place)."""
    for start, end, text in conn.execute(
        "SELECT page_start,page_end,text FROM chunks WHERE document_id=? AND page_start<=? AND text LIKE '%|%' "
        "ORDER BY page_start DESC, ordinal DESC LIMIT 400",
        (document_id, page),
    ):
        ruled = False
        for line in reversed(str(text).splitlines()):
            if not is_row(line):
                continue
            if _RULE.match(line) and "-" in line:
                ruled = True
                continue
            yield start, end or start, [_squash(c) for c in line.strip()[1:-1].split("|")], ruled
            ruled = False


def columns(conn, document_id: str, page: int | None, quote: str) -> str:
    """The column headings of a NUMBERED clarification table for a row kept without them (they stand on an earlier page): "| No. |
    Bidder's query | COMPANY response |". The row is found in the library by all its long lines, then its table is followed back while
    the row numbers go down and no page lies between, to the first row whose first cell is a word: its headings. "" whenever anything
    does not fit (the row stands twice, the numbers start again, the headings are blank, long, or do not say who asks and who answers):
    no headings are better than another table's."""
    first = re.search(r"(?ms)^[ \t]*\|(.*?)\|[ \t]*$", quote or "")
    if first is None or page is None:
        return ""
    width = len(first.group(1).split("|"))
    marks = [_even(m)[0] for c in first.group(1).split("|") for m in map(_squash, c.replace(LEFT_OUT, "\n").splitlines()) if len(m) >= LONG]
    if not marks:
        return ""
    rows = list(_rows_back(conn, document_id, page))
    own = [i for i, (_s, end, cells, _r) in enumerate(rows)
           if end >= page and len(cells) == width and all(any(m in _even(c)[0] for c in cells) for m in marks)]  # fmt: skip
    if not own or any(rows[i][2] != rows[own[0]][2] for i in own):
        return ""
    at, number = rows[own[0]][0], _ROW_NO.match(rows[own[0]][2][0])
    if number is None:
        return ""
    last = int(number.group(1))
    for start, end, cells, ruled in rows[own[0] + 1 :]:
        if end < at - 1:
            return ""  # a page without this table lies between
        at = min(at, start)
        number = _ROW_NO.match(cells[0])
        if number:
            if int(number.group(1)) > last:
                return ""  # the numbers start again: another table
            last = int(number.group(1))
            continue
        alone = next((c for c in cells if c), "") if sum(map(bool, cells)) == 1 else ""
        if not ruled and any(cells) and (not cells[0] or alone[:1].islower() or (len(alone.split()) > 12 and alone.endswith("."))) and not _PART.match(alone):
            continue  # a row that goes on from the page before, or the rest of an answer read as a row of its own
        named = [c for c in cells if c]
        fits = len(cells) == width and not re.search(r"\d", cells[0]) and len(named) >= 2 and all(len(c.split()) <= 8 for c in named)
        return "| " + " | ".join(cells) + " |" if fits and sum(bool(_SAYS_WHO.search(c)) for c in named) >= 2 else ""
    return ""


#: Said beside every source that is a table row.
ROW_NOTE = f"table row: | parts its cells, quote inside one cell only; {LEFT_OUT} stands for words that could not be read there, so what is beside it may be incomplete; a question or a proposal whose answer is not shown decides nothing"


def note(conn, document_id: str, page: int | None, quote: str) -> str:
    """What the reply's writer is told beside a source that is a table row; "" for any other."""
    if not has_kept_rows(quote):
        return ""
    heads = columns(conn, document_id, page, quote)
    lost = _lost_columns(quote, heads) if heads else []
    return ROW_NOTE + (f"; its columns: {heads}" if heads else "") + (f"; NOT SHOWN here: {', '.join(lost)}" if lost else "")


def _lost_columns(quote: str, heads: str) -> list[str]:
    """The headings of the cells of the first row that could not be read at all."""
    first = re.search(r"(?ms)^[ \t]*\|(.*?)\|[ \t]*$", quote)
    cells = first.group(1).split("|") if first else []
    return [h.strip() for h, c in zip(heads.strip()[1:-1].split("|"), cells, strict=False) if c.strip() == LEFT_OUT and h.strip()]
