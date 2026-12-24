"""CLAUSE NUMBERS PRINTED AS PICTURES (24 Dec 2026).

Some editions of a standard print each clause number as a small picture in the left margin. The page shows "6.1  Transformers shall ..." but
its text layer holds only the sentence, so no clause of that paper had a number: a review could quote it and could not say which clause it was.

`text_with_numbers` reads those pictures with the app's own local recogniser (`ocr`) and puts each number in front of the line it stands
beside. It adds no line, so everything that points at a line of the page still points at the same one. A picture that does not read as a
number, reads unsurely, or stands beside no text is left out: no number is better than a wrong one (rule 4).

Called by `extract.extract_batch` only, in its worker process: the recogniser is never loaded into the server. `merged_split` therefore
compares the parts of a merged PDF by their text layer alone; such a part of a paper with pictured numbers may be read in a second time.
"""

from __future__ import annotations

import re

from . import errors

#: A clause number ("6", "6.1", "10.4.2", "A.1") or the mark of a list item ("a.", "b)", "4)").
_PICTURED = re.compile(
    r"\d{1,2}(?:\.\d{1,3}){0,5}[.)]?|[A-Z](?:\.\d{1,3}){1,4}|[A-Za-z][.)]"
)
#: A line that has its number already. "12 years of experience" has none.
_STARTS_WITH_ONE = re.compile(
    r"\s*(?:\d{1,2}(?:\.\d{1,3})+\.?|\d{1,2}[.)]|[A-Z](?:\.\d{1,3}){1,4}|[A-Za-z][.)](?![A-Za-z]\.))(?![\d.])"
)
#: Stands between a placed number and its line: a space of its own kind, which no stored page has otherwise (`quality.normalise_text` turns
#: every other one into a plain space). It reads as a space everywhere and says which numbers were placed here (`without`).
MARK = "\u2002"
_PLACED = re.compile(rf"(?m)^[^\n{MARK}]{{1,30}}{MARK}")
#: Points. A line of text is about 12 high; a number starts in the first fifth of the page's width.
_MARGIN = 0.2
_HIGH, _WIDE = (4, 22), (3, 60)
#: The widest gap between a number and its text; the widest seen in 10,000 real ones is 63.
_FAR = 100
#: More small pictures than this on one page are the parts of a drawing or a form, never clause numbers.
_MOST = 60
_SURE = 0.95
#: Under this even the number that is due next is not taken.
_READABLE = 0.75
_DPI = 300

_engine = None


def _pictures(page) -> list[tuple[float, float, float, float]]:
    """The boxes of the small pictures in the left margin, from top to bottom."""
    edge = page.rect.width * _MARGIN
    found = [tuple(i["bbox"]) for i in page.get_image_info() if i["bbox"] in page.rect]
    found = [
        b
        for b in found
        if b[0] < edge
        and _HIGH[0] < b[3] - b[1] < _HIGH[1]
        and _WIDE[0] < b[2] - b[0] < _WIDE[1]
    ]
    return sorted(found, key=lambda b: (b[1], b[0])) if len(found) <= _MOST else []


def _ready() -> bool:
    """Is the recogniser there? Without its model files a page keeps the text it has."""
    global _engine
    if _engine is None:
        try:
            from . import (
                ocr,
            )  # only the extraction worker needs the recogniser; `without` is used everywhere

            _engine = ocr._build_engine()
        except Exception as exc:  # noqa: BLE001
            return errors.fell_back(
                "number_pictures: no recogniser (logged); pages keep the text they have",
                exc,
                False,
            )
    return True


def _read(page, box) -> tuple[str, float]:
    """(what one picture says, how sure the recogniser is)."""
    import numpy as np
    import pymupdf

    pix = page.get_pixmap(
        clip=pymupdf.Rect(box), dpi=_DPI, colorspace=pymupdf.csRGB, alpha=False
    )
    image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, 3)[
        :, :, ::-1
    ]
    # white around it, never what the page prints beside it: "5.8.15" next to a capital C was read as "5.8.150"
    image = np.pad(image, ((17, 17), (25, 25), (0, 0)), constant_values=255)
    said = _engine(image, use_det=False, use_cls=False, use_rec=True)
    if not said.txts or said.scores is None or not len(said.scores):
        return "", 0.0
    return said.txts[0].strip(), float(said.scores[0])


def _due(before: str | None, number: str) -> bool:
    """Is `number` one that may follow `before`: 6.3 then 6.4, 6.3.1 or 7; b. then c."""
    if not before:
        return False
    a, b = before.rstrip(".)"), number.rstrip(".)")
    if a.isalpha() and b.isalpha():
        return ord(b.lower()[0]) == ord(a.lower()[0]) + 1
    x, y = a.split("."), b.split(".")
    if y == [*x, "1"]:
        return True
    same = len(y) - 1
    return (
        len(y) <= len(x)
        and x[:same] == y[:same]
        and x[same].isdigit()
        and y[same].isdigit()
        and int(y[same]) == int(x[same]) + 1
    )


def _bare(mark: str | None) -> str:
    return (mark or "").rstrip(".)")


def _is_letter(mark: str) -> bool:
    return mark[0].isalpha() and "." not in mark[:-1]


def _meant(number: str, letter_before: str | None, after: str | None) -> str | None:
    """What a mark is, by its neighbours. "l.", "i." and "1." look alike, and so do "o." and "0.": it is the letter after "k." ("h.", "n.")
    unless "2." comes next, and before "m." ("j."). "C." after "b." is a small c. None: a lone 0, and a bare "1" that no "2" or "1.1"
    follows, which may as well be a line drawn in the margin."""
    head, tail = _bare(number), number[len(_bare(number)) :]
    small = _bare(letter_before) if letter_before and letter_before[0].islower() else ""
    if head in ("1", "l", "I", "i", "0", "O", "o") and tail:
        alike = ("o",) if head in ("0", "O", "o") else ("i", "l")
        due = [chr(ord(small) + 1)] if small else []
        follows = (
            [chr(ord(_bare(after)) - 1)]
            if len(_bare(after)) == 1 and _bare(after).islower() and _bare(after) != "a"
            else []
        )
        for letter in due + follows:
            if letter in alike and _bare(after) != "2":
                return letter + tail
        if head in ("l", "I") and _bare(after) == "2":
            return "1" + tail
    if not head.strip("0"):
        return None
    if number == "1" and _bare(after) not in ("2", "1.1"):
        return None
    # a small letter only when it is the one due: after a list "a., b." an appendix "A." keeps its capital
    return number.lower() if len(head) == 1 and head.isalpha() and small and _due(letter_before, number) else number


def _beside(box, texts: list[str], boxes: list) -> int | None:
    """The line the picture stands in front of: at its height, to its right, not far. Boxes of lines may overlap: the one whose middle is
    nearest counts, and of several at that height the first from the left."""
    middle = (box[1] + box[3]) / 2
    on = [
        (abs((b[1] + b[3]) / 2 - middle), b[0], n)
        for n, b in enumerate(boxes)
        if texts[n].strip()
        and b[1] - 1 <= middle <= b[3] + 1
        and box[2] - 2 <= b[0] <= box[2] + _FAR
    ]
    return (
        min((left, n) for off, left, n in on if off <= min(on)[0] + 2)[1]
        if on
        else None
    )


def numbers_of(page, raw: str, lines) -> dict[int, str]:
    """{line of `raw` (the page's text): the number printed as a picture in front of it}. `lines(page)` gives the page's lines and their
    boxes; when they are not the lines of `raw`, there is none."""
    if page.rotation or not raw.strip():
        return {}
    pictures = _pictures(page)
    if not pictures or not _ready():
        return {}
    texts, boxes = lines(page)
    rows = raw.split("\n")
    if [t.rstrip() for t in texts] != [r.rstrip() for r in rows[: len(texts)]]:
        return {}
    read = []
    for box in pictures:
        at = _beside(box, texts, boxes)
        if at is None:
            continue
        if own := _STARTS_WITH_ONE.match(rows[at]):
            read.append(
                (None, 0.0, own.group().strip(), 1.0)
            )  # it has its number already: that says which one is due next
            continue
        try:
            number, sure = _read(page, box)
        except Exception as exc:  # noqa: BLE001 - it costs one number, never the page
            errors.fell_back(
                "number_pictures: one picture not read (logged); its line keeps its text",
                exc,
                None,
            )
            continue
        if _PICTURED.fullmatch(number):
            read.append((at, box[0], number, sure))
    before: dict[bool, str] = {}
    found: dict[int, list[tuple[float, str]]] = {}
    for n, (at, left, number, sure) in enumerate(read):
        if at is not None:
            number = _meant(
                number, before.get(True), read[n + 1][2] if n + 1 < len(read) else None
            )
            if number is None:
                continue
        letter = _is_letter(number)
        if sure < _SURE and not (
            sure >= _READABLE and _due(before.get(letter), number)
        ):
            continue
        before[letter] = number
        if not letter and "." in _bare(number):
            before.pop(True, None)  # a new clause: its own list begins anew
        if at is not None and rows[at].split(None, 1)[0] != number:
            found.setdefault(at, []).append((left, number))
    out = {}
    for at, marks in found.items():
        marks = [number for _, number in sorted(marks)]
        # "6.1 a." when both stand there; two numbers before one line are the pieces of something else
        if [_is_letter(m) for m in marks] in ([False], [True], [False, True]):
            out[at] = " ".join(marks)
    return out


def readings(text: str | None) -> tuple[str, ...]:
    """The texts a stored quote may stand in: the page's text, and that text without the numbers placed here when it has any."""
    text = text or ""
    return (text, without(text)) if MARK in text else (text,)


def text_with_numbers(page, raw: str, text: str, lines) -> str:
    """`text` (the stored form of `raw`) with the page's pictured numbers in front of their lines, each followed by `MARK`."""
    found = numbers_of(page, raw, lines)
    rows = text.split("\n")
    if not found or len(rows) != raw.count("\n") + 1:
        return text
    for at, number in found.items():
        rows[at] = f"{number}{MARK}{rows[at].lstrip()}"
    return "\n".join(rows)


def without(text: str | None) -> str:
    """`text` as the PDF itself holds it, without the numbers placed here. A quote kept before a paper was read with its numbers may run
    across a line that has one now; it still stands on its page."""
    return _PLACED.sub("", text or "")
