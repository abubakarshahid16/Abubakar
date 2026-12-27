"""THE TWO COMPANY BOXES OF A CONFLICT FINDING CLARIFICATION, AND A BOX THAT GROWS (owner, 22 Dec 2026: "answer in the document in the
box COMPANY EVALUATION ... and COMPANY RESOLUTION/INSTRUCTION TO PROCEED ...").

WHICH BOX (`label_kind`): a form's own printed title, read by code. "reply" is the one answer box (`is_reply_label`); "evaluation" and
"resolution" are the two titled COMPANY boxes. The two together are ONE known pair: the reply's evaluation (with its basis) goes in the
first, its resolution (with what the contractor must provide) in the second (`split_parts`). Any other number of answer places is
never guessed (`targets`).

THE PDF BOX (`pdf_boxes`): the empty ruled box directly under a title, closed on all four sides by printed lines; its width is the
title band's. Text at its foot ("Query Closed: Yes / No") stays where it is. A title printed again at the top of the next page (a table
heading repeated by a page break) is the same box; a title that is the last thing on its page owns the empty box that opens the next.

A BOX THAT GROWS (`write`): a flat PDF form gives an answer 25 to 60 points, a real answer needs more. The page is laid out again with
room opened INSIDE the box, as Word does: everything above stays exactly where it was, everything below moves down, onto a following
page when needed, with the form's own running header repeated there. Every mark the contractor printed is kept, drawn from the original
page, each word once. Only a prompt such as "Write here" is taken away, because the answer takes its place.

Runs only in the PDF worker (`tq_pdf_worker`), under `pdf_guard`. Pure code: no AI, no network, no log of any text."""

from __future__ import annotations

import io
import re
from collections import Counter
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

from . import pdf_guard

EVALUATION, RESOLUTION, REPLY = "evaluation", "resolution", "reply"
_PART_WORDS = {"evaluation": EVALUATION, "resolution": RESOLUTION, "instruction": RESOLUTION, "instructions": RESOLUTION}
#: The only other words a titled COMPANY box may hold.
_PART_ALLOWED = frozenset({"of", "the", "and", "or", "for", "to", "on", "in", "with", "as", "per", "s", "conflict", "conflicts", "finding",
                           "findings", "clarification", "technical", "query", "cfc", "tq", "proceed", "according", "accordance", "final"})
_MAX_PART_WORDS = 14
#: The form's own invitation to write: it asks to be replaced, unlike a placeholder ("Pending"), which is somebody's answer.
_PROMPT = re.compile(r"[\[(<]?\s?(?:(?:please\s)?(?:write|type)(?:\s(?:your|the)\s(?:reply|response|answer|text))?\shere"
                     r"|(?:enter|insert)\s(?:text|reply|response|answer)(?:\shere)?|(?:click|tap|click or tap)(?:\shere)?\sto\senter\stext)"
                     r"\s?[.:]{0,3}\s?[\])>]?", re.IGNORECASE)


def is_prompt(text: str) -> bool:
    one = " ".join(str(text or "")[:120].split())
    return bool(one) and len(one) <= 60 and bool(_PROMPT.fullmatch(one))


_FOOT = frozenset({"query", "tq", "cfc", "closed", "yes", "no"})


def is_foot(text: str) -> bool:
    """The form's own tick line at the foot of an answer box ("Query Closed: Yes / No"), or nothing at all. Any other word there is
    somebody's answer, or somebody else's row: the box is then never used."""
    low = [t.lower() for t in re.findall(r"[^\W_]{1,40}", str(text or "")[:200])]
    named = {"query", "tq", "cfc"} & set(low) or {"yes", "no"} <= set(low)  # "Closed" alone may be COMPANY's own answer
    return not str(text or "").strip() or ("closed" in low and bool(named) and len(low) <= 6 and set(low) <= _FOOT and len(text) <= 200)


def label_kind(text: str) -> str | None:
    """"reply", "evaluation" or "resolution" when the line is the title of a COMPANY answer box, else None. A titled box names the
    owner's side and evaluation / resolution / instruction, and holds nothing but `_PART_ALLOWED` around them: a sentence, a name or
    date box, or anything naming the contractor never matches."""
    from . import technical_query_return as R

    if R.is_reply_label(text):
        return REPLY
    raw = str(text or "")[:200]
    if not raw.strip() or len(raw) > 160:
        return None
    raw = R._TRAIL_BRACKET.sub("", R._TRAILER.sub("", raw.replace("\u2019", "'")))
    raw = R._TRAILER.sub("", R._LEAD_NUMBER.sub("", raw)).replace("'s", " s")
    low = [t.lower() for t in R._TOKEN.findall(raw)]
    if not 2 <= len(low) <= _MAX_PART_WORDS or not any(t in R._OWNER_SIDE for t in low):
        return None
    if any(t not in _PART_ALLOWED and t not in R._OWNER_SIDE and t not in _PART_WORDS for t in low):
        return None
    return next((_PART_WORDS[t] for t in low if t in _PART_WORDS), None)


def targets(labels: Counter, places: list[Any]) -> list[Any] | None:
    """The places to write in (each has `.kind`), or None when none is certain: the ONE answer box; or the known pair, one evaluation
    box and one resolution box; or one evaluation box on a form that prints no resolution title. `labels` counts the titles printed,
    usable or not: a pair with one unusable box is not certain."""
    kinds = Counter(p.kind for p in places)
    if labels[EVALUATION] == 0 and labels[RESOLUTION] == 0:
        return places if kinds[REPLY] == 1 else None
    if labels[REPLY] or kinds[EVALUATION] != 1 or labels[EVALUATION] != 1:
        return None
    if labels[RESOLUTION] == 0:
        places[0].kind = REPLY  # the form's only box takes the whole reply, with its own headings
        return places
    return sorted(places, key=lambda p: p.kind != EVALUATION) if labels[RESOLUTION] == 1 and kinds[RESOLUTION] == 1 else None


def split_parts(paras: list[Any]) -> dict[str, list[Any]]:
    """The reply's paragraphs per titled box. Evaluation: everything before the resolution heading, then the basis. Resolution: what
    follows its heading, with the information the contractor must provide. The two headings themselves are not repeated (the form prints
    its own). A reply with no resolution heading goes whole into the evaluation box; its resolution box is left empty and said so."""
    from .technical_query_reply_format import HEADINGS, info_heading

    def plain(text: str) -> str:
        return " ".join(text.replace("*", "").split()).rstrip(":").lower()

    first = {plain(h[0]) for h in HEADINGS.values()}
    second = {plain(h[1]) for h in HEADINGS.values()}
    basis = {plain(h[2]) for h in HEADINGS.values()}
    info = plain(info_heading(""))
    out: dict[str, list[Any]] = {EVALUATION: [], RESOLUTION: []}
    now = EVALUATION
    for para in paras:
        words = plain(para.text()) if len(para.text()) <= 120 else ""
        titled = bool(words) and not para.prefix and all(r[1] for r in para.runs if r[0].strip())
        if titled and words in first:
            now = EVALUATION
            continue
        if titled and words in second:
            now = RESOLUTION
            continue
        if titled and words in basis:
            now = EVALUATION
        elif titled and words.startswith(info) and out[RESOLUTION]:
            now = RESOLUTION
        out[now].append(para)
    return out


def paras_for(kind: str, paras: list[Any]) -> list[Any]:
    return paras if kind == REPLY else split_parts(paras)[kind]


# ------------------------------------------------------------------------------------------------------------------ the PDF box

#: Least empty height of a usable box; the space kept between the answer and the box's lines.
_MIN_FREE = 8
_PAD = 5
#: Text sizes tried in the box as printed; an answer that needs less opens the box instead.
_SIZES = (10, 9)
_GROWN_SIZE = 9.5
#: The most pages one page may become.
_MAX_GROWN_PAGES = 30
_DIGITS = re.compile(r"\d+")


@dataclass
class Box:
    """One empty answer box: the free band from `top` to `stop` between the side lines."""

    page: int
    kind: str
    title: str
    x0: float
    x1: float
    top: float
    stop: float
    prompts: list[Any] = field(default_factory=list)
    form_field: str | None = None  # the name of the one empty fillable field that IS the box


@dataclass
class Line:
    rect: Any
    text: str


def _lines(page) -> list[Line]:
    """The page's printed lines, the pieces of one line joined (a title band may be drawn as several runs)."""
    import pymupdf

    out: list[Line] = []
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            text = "".join(s.get("text", "") for s in line.get("spans", []))
            if text.strip():
                out.append(Line(pymupdf.Rect(line["bbox"]), text.strip()))
    return sorted(out, key=lambda ln: (ln.rect.y0, ln.rect.x0))


def _titles(lines: list[Line]) -> list[tuple[str, Line]]:
    """Each line that is a box's title; also a title printed over two lines (neither of which is one by itself)."""
    import pymupdf

    out = []
    used = set()
    for i, one in enumerate(lines):
        if i in used:
            continue
        kind = label_kind(one.text)
        whole = one
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        close = nxt is not None and 0 <= nxt.rect.y0 - one.rect.y0 <= 2.2 * one.rect.height and nxt.rect.y0 >= one.rect.y1 - 4 \
            and nxt.rect.x0 < one.rect.x1 and nxt.rect.x1 > one.rect.x0
        if close and label_kind(nxt.text) is None and (both := label_kind(f"{one.text} {nxt.text}")) and both != REPLY:
            kind, whole = both, Line(pymupdf.Rect(one.rect) | nxt.rect, f"{one.text} {nxt.text}")
            used.add(i + 1)
        if kind:
            out.append((kind, whole))
    return out


def _rules(page) -> tuple[list[tuple[float, float, float, float]], list[tuple[float, float, float]]]:
    """The printed straight lines: across as (its lower edge, x0, x1, its upper edge), the pieces of one line joined; down as
    (x, y0, y1)."""
    across: list[tuple[float, float, float, float]] = []
    down: list[tuple[float, float, float]] = []

    def add(x0, y0, x1, y1, half=0.0) -> None:
        if abs(y1 - y0) <= 3 and abs(x1 - x0) > 3:
            across.append((max(y0, y1) + half, min(x0, x1), max(x0, x1), min(y0, y1) - half))
        elif abs(x1 - x0) <= 3 and abs(y1 - y0) > 3:
            down.append(((x0 + x1) / 2, min(y0, y1), max(y0, y1)))

    for d in page.get_drawings():
        half = min(float(d.get("width") or 0), 6) / 2 if "s" in str(d.get("type")) else 0.0
        for item in d.get("items", []):
            if item[0] == "l":
                add(item[1].x, item[1].y, item[2].x, item[2].y, half)
            elif item[0] == "re":
                r = item[1]
                if r.width <= 3 or r.height <= 3:
                    add(r.x0, r.y0, r.x1, r.y1, half)
                elif d.get("type") != "f" or d.get("color"):
                    for a in ((r.x0, r.y0, r.x1, r.y0), (r.x0, r.y1, r.x1, r.y1), (r.x0, r.y0, r.x0, r.y1), (r.x1, r.y0, r.x1, r.y1)):
                        add(*a, half)
                else:  # a filled band: its edges close a box as a line does
                    add(r.x0, r.y0, r.x1, r.y0)
                    add(r.x0, r.y1, r.x1, r.y1)
    joined: list[tuple[float, float, float, float]] = []
    rows: list[list[tuple[float, float, float, float]]] = []
    for rule in sorted(across):
        if rows and rule[0] - rows[-1][0][0] <= 1.5:
            rows[-1].append(rule)
        else:
            rows.append([rule])
    for row in rows:
        row.sort(key=lambda r: r[1])
        y, x0, x1, up = row[0]
        for ry, rx0, rx1, rup in row[1:]:
            if rx0 <= x1 + 4:
                y, x1, up = max(y, ry), max(x1, rx1), min(up, rup)
            else:
                joined.append((y, x0, x1, up))
                y, x0, x1, up = ry, rx0, rx1, rup
        joined.append((y, x0, x1, up))
    return joined, down


def _box_from(page, lines: list[Line], rules, top: float, x0: float, x1: float) -> tuple[float, float, float, float, list[Any]] | None:
    """The empty band under the line at `top`: (left, right, top, stop, prompts), when printed lines close the box left, right and below, and it is
    empty but for a prompt and a short foot."""
    import pymupdf

    across, down = rules
    walls = [next((v for v, a, b in down if abs(v - x) <= 4 and a <= top + 6 and b >= top + _MIN_FREE), None) for x in (x0, x1)]
    if None in walls:
        return None
    foot = [up for y, a, b, up in across if y > top + _MIN_FREE and a <= x0 + 5 and b >= x1 - 5]
    if not foot:
        return None
    bottom = min(foot)
    inside = pymupdf.Rect(x0 + 2, top + 0.5, x1 - 2, bottom - 1)
    if any(inside.x0 < v < inside.x1 and a < bottom - 3 and b > top + 3 and b - a > 6 for v, a, b in down
           if min(abs(v - x0), abs(v - x1)) > 5 and not _by_text(a, b, lines)):
        return None  # a box split into columns
    held = [ln for ln in lines if inside.y0 <= (ln.rect.y0 + ln.rect.y1) / 2 <= inside.y1 and ln.rect.x1 > x0 and ln.rect.x0 < x1]
    prompts = [ln.rect for ln in held if is_prompt(ln.text)]
    held = [ln for ln in held if not is_prompt(ln.text)]
    if not is_foot(" ".join(ln.text for ln in held)):
        return None  # the box already holds somebody's words
    # the prompt with its shading, and the rows of the form's own foot with their tick boxes, are known; anything else is a mark
    known = [pymupdf.Rect(p.x0 - 3, p.y0 - 3, p.x1 + 3, p.y1 + 3) for p in prompts]
    known += [pymupdf.Rect(x0, ln.rect.y0 - 5, x1, ln.rect.y1 + 5) for ln in held]
    if not _blank(page, inside, known):
        return None  # crossed out, or somebody wrote, stamped or drew on it
    fields = [w for w in page.widgets() or [] if pymupdf.Rect(w.rect).intersects(inside)]
    if any(w.field_type == pymupdf.PDF_WIDGET_TYPE_TEXT for w in fields):
        return None  # a fillable box is filled as a field, never written over
    others = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()] + [pymupdf.Rect(w.rect) for w in fields]
    others += [pymupdf.Rect(d["rect"]) for d in page.get_drawings() if d["rect"].width < x1 - x0 - 10 and d["rect"].width > 3
               and d["rect"].height > 3 and not any(p.intersects(d["rect"]) for p in prompts)]
    others = [r for r in others if r.intersects(inside) and not r.contains(inside)]
    if any(r.y0 < top - 3 for r in others):
        return None
    if any(p.y0 > ln.rect.y0 for p in prompts for ln in held):
        return None  # the form asks for the answer below other words of its own
    stop = min([bottom - 1, *(ln.rect.y0 - 1 for ln in held), *(r.y0 - 1 for r in others)])
    return (*walls, top, stop, prompts) if stop - top >= _MIN_FREE else None


def _looks(page, clip) -> tuple[int, int, bytes]:
    """A part of the page as it looks: (width, height, three bytes a pixel)."""
    import pymupdf

    pix = page.get_pixmap(clip=clip, colorspace=pymupdf.csRGB, alpha=False, annots=True)
    samples = pix.samples
    return pix.width, pix.height, b"".join(samples[r * pix.stride : r * pix.stride + 3 * pix.width] for r in range(pix.height))


#: Pixels of another shade a box may show and still count as blank (the edge of a printed line).
_SPECKS = 3


def _blank(page, inside, known: list[Any]) -> bool:
    """The box looks empty: one even shade but for what is `known` to be there (the prompt, the form's own foot). A strike, a
    scribble, a stamp, a picture or handwriting, however it is drawn, shows here."""
    import pymupdf

    clip = pymupdf.Rect(inside.x0 + 1.5, inside.y0 + 1.5, inside.x1 - 1.5, inside.y1 - 2)
    if clip.is_empty:
        return False
    width, height, seen = _looks(page, clip)
    if not width or not height:
        return False
    x_of, y_of = width / clip.width, height / clip.height
    near, planes = [], []
    for part in (seen[0::3], seen[1::3], seen[2::3]):  # red, green, blue: a yellow mark shows in blue only
        shade = max(set(part), key=part.count)
        near.append((shade, bytes(v for v in range(256) if abs(v - shade) <= 24)))
        planes.append([bytearray(part[r * width : (r + 1) * width]) for r in range(height)])
    for k in known:
        x0, x1 = max(0, int((k.x0 - clip.x0) * x_of) - 1), min(width, int((k.x1 - clip.x0) * x_of) + 2)
        for r in range(max(0, int((k.y0 - clip.y0) * y_of) - 1), min(height, int((k.y1 - clip.y0) * y_of) + 2)):
            if x1 > x0:
                for (shade, _same), rows in zip(near, planes, strict=True):
                    rows[r][x0:x1] = bytes([shade]) * (x1 - x0)
    return all(sum(len(row.translate(None, same)) for row in rows) <= _SPECKS for (_shade, same), rows in zip(near, planes, strict=True))


def _by_text(a: float, b: float, lines: list[Line]) -> bool:
    """A short upright line beside words on the same row: the side of a small tick box, not a column line."""
    return b - a <= 14 and any(ln.rect.y0 < b and ln.rect.y1 > a for ln in lines)


def _same(a: Line, b: Line, numbers: bool) -> bool:
    """The same words at the same place on two pages; in a footer the page number may differ, in a header nothing may."""
    one, two = (a.text, b.text) if numbers else (_DIGITS.sub("#", a.text), _DIGITS.sub("#", b.text))
    return abs(a.rect.y0 - b.rect.y0) <= 3 and abs(a.rect.x0 - b.rect.x0) <= 3 and one == two


def _running(page, lines: list[Line], other: list[Line] | None) -> tuple[float, float]:
    """(where the running header ends, where the footer starts): the lines printed at the same place on another page. With one page,
    no header, and as footer what stands apart in the last twelfth of the page."""
    height = page.rect.height
    head, foot = 0.0, height
    if other:
        for ln in lines:
            if ln.rect.y1 > 0.4 * height or not any(_same(ln, o, True) for o in other):
                break
            head = max(head, ln.rect.y1)
        for ln in sorted(lines, key=lambda ln: -ln.rect.y1):
            if ln.rect.y0 < 0.85 * height or not any(_same(ln, o, False) for o in other):
                break
            foot = min(foot, ln.rect.y0)
    else:
        for ln in sorted(lines, key=lambda ln: -ln.rect.y1):
            if ln.rect.y0 < height * 11 / 12 or (foot < height and ln.rect.y1 < foot - 6):
                break
            foot = min(foot, ln.rect.y0)
    body = max((ln.rect.y1 for ln in lines if ln.rect.y0 < foot - 1), default=0.0)
    return head, (foot - 2 if foot < height and foot - body >= 6 else height)


def pdf_boxes(doc) -> tuple[Counter, list[Box]]:
    """The titles printed (counted by kind, a repeated heading once) and the empty boxes under them."""
    from .technical_query_return import _field_at_label

    labels: Counter = Counter()
    out: list[Box] = []
    pages = [(page, _lines(page)) for page in doc]
    before: tuple[int, str, str] | None = None  # the last title of the page before
    for n, (page, lines) in enumerate(pages):
        titles = _titles(lines)
        if not titles:
            before = None
            continue
        rules = _rules(page)
        head, foot = _running(page, lines, pages[n - 1][1] if n else (pages[1][1] if len(pages) > 1 else None))
        last = before
        before = None
        for i, (kind, title) in enumerate(titles):
            first = not any(ln.rect.y1 > head + 1 and ln.rect.y1 <= title.rect.y0 + 1 for ln in lines)
            if i == 0 and first and last == (n - 1, kind, title.text):
                continue  # a table heading printed again by the page break: the same box
            labels[kind] += 1
            under = [r for r in rules[0] if title.rect.y1 - 3 <= r[0] <= title.rect.y1 + 9 and r[1] <= title.rect.x0 + 3
                     and r[2] >= title.rect.x1 - 3]
            alone = not any(ln.rect.y0 > title.rect.y1 and ln.rect.y1 < foot for ln in lines)
            if i == len(titles) - 1:
                before = (n, kind, title.text)
            if kind != REPLY and len(near := _field_at_label(page, title.rect)) == 1 and not str(near[0].field_value or "").strip():
                spot = near[0].rect
                out.append(Box(n, kind, title.text, spot.x0, spot.x1, spot.y0, spot.y1, form_field=near[0].field_name))
                continue
            if not under or page.rotation:
                continue
            x0, x1 = min(r[1] for r in under), max(r[2] for r in under)
            found = None
            for line in sorted(under, reverse=True):
                if found := _box_from(page, lines, rules, line[0], x0, x1):
                    break
            where = n
            if found is None and alone and n + 1 < len(pages):
                where = n + 1
                found = _opens_next(*pages[n + 1], lines, x0, x1)
            if found is not None:
                out.append(Box(where, kind, title.text, *found))
    return labels, out


def _opens_next(page, lines: list[Line], previous: list[Line], x0: float, x1: float):
    """The empty box that opens the next page, when the page break fell between a title and its box: the same width, closed, with
    nothing but the running header above it."""
    if page.rotation:
        return None
    head, _foot = _running(page, lines, previous)
    rules = _rules(page)
    body = min((ln.rect.y0 for ln in lines if ln.rect.y0 > head), default=page.rect.height)
    for y, a, b, _up in sorted(rules[0]):
        if head - 1 <= y < body and abs(a - x0) <= 4 and abs(b - x1) <= 4 and (found := _box_from(page, lines, rules, y, x0, x1)):
            return found
    return None


# ------------------------------------------------------------------------------------------------------------------ writing


def _all_words(pages) -> Counter:
    """Every printed word, joined letters ("fi") read as two."""
    import pymupdf

    return Counter(w for page in pages for w in page.get_text(flags=pymupdf.TEXT_PRESERVE_WHITESPACE).split())


def _owed(doc, numbers, boxes: list[Box]) -> Counter:
    """The printed words of these pages that must stay: all but the prompts."""
    owed = _all_words(doc[n] for n in numbers)
    for box in boxes:
        for rect in box.prompts if box.page in numbers else ():
            owed.subtract(doc[box.page].get_textbox(rect).split())
    return owed


def _all_kept(owed: Counter, held: Counter) -> None:
    """Before the answer is laid over the print, so a word of the answer never stands in for a lost word of the form."""
    if any(n > held[w] for w, n in owed.items() if n > 0):
        raise ValueError("a printed word would be lost")


def _run_on(doc) -> str:
    """The file's words one after the other, in reading order, with nothing between them."""
    import pymupdf

    return "".join(w for page in doc for w in page.get_text(flags=pymupdf.TEXT_PRESERVE_WHITESPACE).split())


def nothing_lost(before, after, boxes: list[Box], paras: list[Any]) -> bool:
    """The last check on a filled form: every printed word of the form is still there as often as before (the prompts excepted), and
    so is every word of the reply. A word cut in two, or left between two strips, fails it."""
    owed = _owed(before, range(before.page_count), boxes)
    held = _all_words(after)
    if any(n > held[w] for w, n in owed.items() if n > 0):
        return False
    fields = " ".join(str(w.field_value or "") for page in after for w in page.widgets() or [])
    joined = _run_on(after) + fields  # a word broken at its hyphen over two lines reads whole again
    return all(w in held or w in joined for para in paras for run in para.runs for w in run[0].split())


def _html(paras: list[Any], size: float) -> str:
    from .technical_query_return import _html_paras

    return _html_paras(paras, False, None, size)


@pdf_guard.guarded
def _fits(page, box: Box, html: str) -> bool:
    import pymupdf

    probe = pymupdf.open()
    try:
        trial = probe.new_page(width=page.rect.width, height=page.rect.height)
        return trial.insert_htmlbox(_inner(box), html, scale_low=1)[0] >= 0
    finally:
        probe.close()


def _inner(box: Box):
    import pymupdf

    return pymupdf.Rect(box.x0 + _PAD, box.top + 2, box.x1 - _PAD, box.stop - 1)


def _clear_prompts(page, boxes: list[Box]) -> None:
    """Take the form's "Write here" away, with the shading right behind it."""
    import pymupdf

    rects = [pymupdf.Rect(p) for b in boxes for p in b.prompts]
    if not rects:
        return
    for r in rects:
        page.add_redact_annot(pymupdf.Rect(r.x0 - 1, r.y0 - 0.5, r.x1 + 1, r.y1 + 0.5), fill=False, cross_out=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                          text=pymupdf.PDF_REDACT_TEXT_REMOVE)


@pdf_guard.guarded
class FieldTooSmall(ValueError):
    """A fillable field of the form cannot show the whole part that belongs in it."""


def write(doc, boxes: list[Box], parts: dict[str, list[Any]]) -> dict[str, int]:
    """Write each box's paragraphs into it: as printed when they fit at a readable size, else with the box opened. Returns the page
    (from 1) each part starts on. Raises ValueError when a page cannot be laid out (the caller then adds the answer at the end)."""
    boxes = [b for b in boxes if parts[b.kind]]
    for box in [b for b in boxes if b.form_field is not None]:
        from .technical_query_return import _field_size, _fill_widget

        page = doc[box.page]
        field = next(w for w in page.widgets() if w.field_name == box.form_field)
        fits = _field_size(doc, box.page, field.xref, parts[box.kind])
        if fits is None:  # a field cannot grow as a printed box can
            raise FieldTooSmall
        _fill_widget(field, parts[box.kind], fits)
    starts: dict[str, int] = {b.kind: b.page + 1 for b in boxes if b.form_field is not None}
    boxes = [b for b in boxes if b.form_field is None]
    if any(a.page == b.page and a.stop > b.top for a, b in pairwise(sorted(boxes, key=lambda b: (b.page, b.top)))):
        raise ValueError("boxes side by side")
    from .technical_query_return import _dark_page

    if any(_dark_page(doc[b.page], _inner(b)) for b in boxes):
        raise ValueError("a dark box")
    size = next((s for s in _SIZES if all(_fits(doc[b.page], b, _html(parts[b.kind], s)) for b in boxes)), None)
    if size is not None:
        for number in {b.page for b in boxes}:
            page = doc[number]
            owed = _owed(doc, [number], boxes)
            _clear_prompts(page, [b for b in boxes if b.page == number])
            _all_kept(owed, _all_words([page]))
            for box in (b for b in boxes if b.page == number):
                page.insert_htmlbox(_inner(box), _html(parts[box.kind], size), scale_low=1)
                starts[box.kind] = number + 1
        return starts
    # pages that follow each other are laid out as one run (a title and its box may stand on two pages); the last run first, so the
    # page numbers before it still hold
    runs: list[list[int]] = []
    for number in sorted({b.page for b in boxes}):
        if runs and runs[-1][-1] == number - 1:
            runs[-1].append(number)
        else:
            runs.append([number])
    marks = doc.get_toc()  # the bookmarks, set again on the pages' new numbers
    for run in reversed(runs):
        grown, first = _grow(doc, run, boxes, parts)
        try:
            more = grown.page_count - len(run)
            doc.insert_pdf(grown, start_at=run[0])
            doc.delete_pages(run[0] + grown.page_count, run[0] + grown.page_count + len(run) - 1)
        finally:
            grown.close()
        starts = {kind: at + more if at > run[-1] + 1 else at for kind, at in starts.items()}
        starts.update({kind: run[0] + 1 + p for kind, p in first.items()})
        marks = [[level, title, at + more if at > run[-1] + 1 else at] for level, title, at in marks]
    if marks:
        doc.set_toc(marks)
    return starts


@pdf_guard.guarded
def _strip(source: bytes, y0: float, y1: float):
    """The original page as its own file with only the words between y0 and y1 (so no word is in the file twice)."""
    import pymupdf

    doc = pymupdf.open(stream=source, filetype="pdf")
    page = doc[0]
    full = page.rect
    for r in (pymupdf.Rect(full.x0, full.y0, full.x1, y0), pymupdf.Rect(full.x0, y1, full.x1, full.y1)):
        if r.height > 0.5:
            page.add_redact_annot(r, fill=False, cross_out=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                          text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    return doc


class _Page:
    """One original page to lay out again: its words and lines, where its running header ends, its footer starts, its content ends."""

    @pdf_guard.guarded
    def __init__(self, doc, number: int, boxes: list[Box]):
        import pymupdf

        page = doc[number]
        lines = _lines(page)
        self.number, self.size, self.boxes = number, page.rect, boxes
        near = number - 1 if number else (1 if doc.page_count > 1 else None)
        head, foot = _running(page, lines, _lines(doc[near]) if near is not None else None)
        rules = _rules(page)[0]
        if head:  # the line that closes the header belongs to it
            first_body = min((ln.rect.y0 for ln in lines if ln.rect.y0 > head), default=foot)
            closing = [y for y, a, b, _up in rules if head - 1 <= y <= min(head + 6, first_body - 1) and b - a > self.size.width / 2]
            head = min(max([head, *closing]) + 0.6, boxes[0].top - 1)
        self.head, self.foot = head, foot
        self.strip = _looks(page, pymupdf.Rect(page.rect.x0, page.rect.y0, page.rect.x1, head)) if head else None
        self.top = page.get_text(clip=(0, 0, page.rect.width, head), flags=pymupdf.TEXT_PRESERVE_WHITESPACE).split() if head else []
        ends = [ln.rect.y1 + 2 for ln in lines if ln.rect.y0 < foot - 1] + [r[0] + 1 for r in rules if r[0] < foot - 1]
        ends += [i["bbox"][3] + 1 for i in page.get_image_info() if i["bbox"][3] < foot]
        ends += [d["rect"].y1 + 1 for d in page.get_drawings() if d["rect"].y1 < foot]
        self.end = min(max([boxes[-1].stop + 2, *ends]), foot)
        self.links = [(pymupdf.Rect(k["from"]), k["uri"]) for k in page.get_links() if k.get("uri")]
        one = pymupdf.open()
        one.insert_pdf(doc, from_page=number, to_page=number)
        _clear_prompts(one[0], boxes)
        one.bake()  # a signature or note drawn as an annotation becomes part of the page, so it is kept
        self.source = one.tobytes()
        one.close()

    def same_header(self, other: _Page) -> bool:
        """The two pages open with the same words AND look the same there: a stamp or initials on one of them is never dropped."""
        return bool(self.top) and self.top == other.top and self.strip == other.strip

    @property
    def start(self) -> float:
        return self.head + 6 if self.head else 40.0

    @property
    def limit(self) -> float:
        return self.foot - 6 if self.foot < self.size.height else self.size.height - 40


class _Layout:
    """The new pages: strips of the original drawn as they are, and the answer's words flowed between them (`words`, one text layer per
    new page, laid over it at the end)."""

    @pdf_guard.guarded
    def __init__(self, page: _Page):
        import pymupdf

        self.out = pymupdf.open()
        self.buf = io.BytesIO()
        self.writer = pymupdf.DocumentWriter(self.buf)
        self.device = None
        self.footed: dict[int, int | None] = {}  # new page -> the original page whose footer it carries, or None
        self.of = page
        self.again: Counter = Counter()  # the words of running headers printed again
        self.sheet()

    def sheet(self) -> None:
        import pymupdf

        if self.out.page_count >= _MAX_GROWN_PAGES:
            raise ValueError("the answer needs too many pages")
        self.out.new_page(width=self.of.size.width, height=self.of.size.height)
        if self.device is not None:
            self.writer.end_page()
        self.device = self.writer.begin_page(pymupdf.Rect(0, 0, self.of.size.width, self.of.size.height))
        self.footed[self.out.page_count - 1] = None

    def fresh(self) -> float:
        """A following page, with the form's running header printed again; where its content starts."""
        self.sheet()
        if self.of.head:
            self.draw(0, self.of.head, 0)
            self.again.update(_all_words([self.out[-1]]))
        return self.of.start

    def foot(self) -> None:
        """The original page's own footer, once."""
        if self.of.foot < self.of.size.height:
            self.draw(self.of.foot, self.of.size.height, self.of.foot)
        self.footed[self.out.page_count - 1] = self.of.number

    def draw(self, y0: float, y1: float, at: float) -> None:
        import pymupdf

        size = self.of.size
        piece = _strip(self.of.source, y0, y1)
        try:
            self.out[-1].show_pdf_page(pymupdf.Rect(size.x0, at, size.x1, at + y1 - y0), piece, 0,
                                       clip=pymupdf.Rect(size.x0, y0, size.x1, y1))
        finally:
            piece.close()
        for rect, uri in self.of.links:
            if y0 <= rect.y0 and rect.y1 <= y1:
                self.out[-1].insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(rect.x0, rect.y0 + at - y0, rect.x1, rect.y1 + at - y0), "uri": uri})

    def line(self, x0: float, y0: float, x1: float, y1: float) -> None:
        if abs(x1 - x0) + abs(y1 - y0) > 0.1:
            self.out[-1].draw_line((x0, y0), (x1, y1), color=(0, 0, 0), width=0.6)

    @pdf_guard.guarded
    def close(self, owed: Counter):
        """The finished pages. `owed`: the printed words the original pages held; ValueError when one is missing."""
        import pymupdf

        owed.update(self.again)
        _all_kept(owed, _all_words(self.out))
        self.writer.end_page()
        self.writer.close()
        with pymupdf.open(stream=self.buf.getvalue(), filetype="pdf") as text:
            for n in range(self.out.page_count):
                page = self.out[n]
                page.show_pdf_page(page.rect, text, n)
                if self.footed[n] is None:
                    last = max(v for k, v in self.footed.items() if k < n and v is not None)
                    page.insert_textbox(pymupdf.Rect(0, page.rect.height - 22, page.rect.width, page.rect.height - 8),
                                        f"Page {last + 1} of this form, continued", fontsize=7, color=(0.35, 0.35, 0.35), align=1)
        return self.out


#: A paragraph no taller than this is never split between two pages; a heading stays with the paragraph under it.
_KEEP_TOGETHER = 130
#: The room two lines of the answer need.
_TWO_LINES = 2 * 1.25 * _GROWN_SIZE + 2


def _chunks(paras: list[Any]) -> list[list[Any]]:
    """The paragraphs, each heading (a short bold line) joined to what follows it."""
    out: list[list[Any]] = []
    waiting: list[Any] = []
    for para in paras:
        waiting.append(para)
        if len(para.text()) <= 120 and not para.prefix and all(r[1] for r in para.runs if r[0].strip()):
            continue
        out.append(waiting)
        waiting = []
    return [*out, waiting] if waiting else out


@pdf_guard.guarded
def _flow(lay: _Layout, box: Box, paras: list[Any], y: float) -> tuple[float, int]:
    """The answer flowed into the opened box from the foot of its printed band (`y`), over following pages when needed: (where the box
    now ends, the new page the answer starts on)."""
    import pymupdf

    limit = lay.of.limit
    top = y - (box.stop - box.top) + 5
    side = y
    began = None

    def turn() -> tuple[float, float]:
        ends = max(top, side) if top + 2 < limit else limit
        for x in (box.x0, box.x1):
            lay.line(x, side, x, ends)
        lay.line(box.x0, ends, box.x1, ends)
        at = lay.fresh()
        lay.line(box.x0, at, box.x1, at)
        return at + 5, at

    for chunk in _chunks(paras):
        html = _html(chunk, _GROWN_SIZE)
        story = pymupdf.Story(html=html, user_css="body{margin:0}")
        width = box.x1 - box.x0 - 2 * _PAD
        _more, need = story.place(pymupdf.Rect(0, 0, width, 100_000))
        tall = pymupdf.Rect(need).height
        room = limit - 3 - top
        # the answer always begins in its box: two lines of it are enough (23 Dec 2026: a title with an empty box stood on one page and
        # the answer on the next); later paragraphs stay whole
        if tall > room and (room < _TWO_LINES or (began is not None and (tall <= _KEEP_TOGETHER or room < 40))):
            top, side = turn()
        story = pymupdf.Story(html=html, user_css="body{margin:0}")
        for _ in range(_MAX_GROWN_PAGES + 1):
            more, filled = story.place(pymupdf.Rect(box.x0 + _PAD, top, box.x1 - _PAD, limit - 3))
            filled = pymupdf.Rect(filled)
            story.draw(lay.device)
            if filled.height >= 1:
                began = lay.out.page_count - 1 if began is None else began
                top = filled.y1
            elif more and top <= lay.of.start + 5.5:
                raise ValueError("the answer could not be laid out")
            if not more:
                break
            top, side = turn()
        top += _PARA_GAP
    y = max(y, top + 2) if side == y else max(side, top + 2)
    for x in (box.x0, box.x1):
        lay.line(x, side, x, y)
    return y, began or 0


#: The space between two paragraphs of the answer in an opened box.
_PARA_GAP = 3


def _grow(doc, run: list[int], boxes: list[Box], parts: dict[str, list[Any]]):
    """The pages of the run laid out again with room opened at the foot of each box's empty band: (the new pages, {part: the new page it
    starts on, from 0})."""
    import pymupdf

    for number in run:
        page = doc[number]
        if any(w.field_type != pymupdf.PDF_WIDGET_TYPE_SIGNATURE for w in page.widgets() or []) or any(
                a.type[0] not in (pymupdf.PDF_ANNOT_LINK, pymupdf.PDF_ANNOT_WIDGET) and (a.info.get("content") or "").strip() for a in page.annots() or []):
            raise ValueError("the page holds fields or notes that would stop working")
    owed = _owed(doc, run, boxes)
    lay = None
    begins: dict[str, int] = {}
    y = 0.0  # where the next strip of the original goes
    for number in run:
        page = _Page(doc, number, sorted((b for b in boxes if b.page == number), key=lambda b: b.top))
        cut = 0.0  # how far the original page is drawn
        if lay is None:
            lay = _Layout(page)
            lay.foot()
        elif lay.footed[lay.out.page_count - 1] is None and page.size == lay.of.size and page.same_header(lay.of):
            lay.of = page  # goes on under the page before, on the added page, which takes this page's footer
            lay.foot()
            cut = page.head  # the added page already carries the same running header
            lay.again.subtract(page.top)
        else:
            lay.of = page
            lay.sheet()
            lay.foot()
            y = 0.0
        for box in page.boxes:
            if cut and y + box.stop - cut > page.limit:
                y = lay.fresh()
            lay.draw(cut, box.stop, y)
            y, begins[box.kind] = _flow(lay, box, parts[box.kind], y + box.stop - cut)
            cut = box.stop
        if y + page.end - cut > page.limit + 4 and y > page.start:
            last = page.boxes[-1]  # the box is closed here and the rest of the form follows on the next page
            lay.line(last.x0, y, last.x1, y)
            y = lay.fresh()
        lay.draw(cut, page.end, y)
        y += page.end - cut
    return lay.close(owed), begins
