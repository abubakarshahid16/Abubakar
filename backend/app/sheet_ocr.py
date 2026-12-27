"""A LARGE DRAWING IS READ IN PARTS (24 Dec 2026, Volume 4 of the contract).

A drawing sheet (A3 to A0) often has its words drawn as lines: the text layer holds the signature stamps and nothing else. Two things
kept such a page unread, and neither was said:
  * the page went to recognition only under 100 letters, and the stamps give it 230;
  * recognition makes the whole page at most `ocr_max_side_len` dots long. For an A0 sheet that is 43 dots an inch: no tag can be read.

`is_thin` finds the page: sheet size, drawn, and a text layer too thin for its size. `lines` reads a DRAWN page of sheet size in
overlapping parts, upright and turned (drawings carry text along both sides), with the English recogniser that lies beside the other
models. A scan or a photo is no drawn page, however large its file says it is: it is read whole, as before.

NOTHING READ IS LOST AT A SEAM. A line that a part's edge cuts is joined with its other half by the letters both halves read; when they
do not agree, both stay. A reading is dropped only when it lies in a better reading of the same line, or on words the text layer has.

Measured on a plot plan that has both, its text layer as the answer (700 different words, 77 equipment tags): whole page 204 words; in
parts 576 words and 70 tags, 20 words that stand nowhere on it. It is recognised text: the page's text layer stays first and whole
(`beside_text_layer`), and the page is marked as recognised like every other.

Runs in the recognition worker. Nothing leaves the machine. The way back: OCR_SHEETS_IN_PARTS=false.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from functools import lru_cache
from math import ceil, sqrt
from pathlib import Path
from typing import NamedTuple

from . import errors, pdf_guard, stored_paths
from .config import settings

#: Stored with every page read here (`ocr.model_signature`). 2: weak lines are read both ways round, and a cut half may end 20 dots early.
#: 3: a line with a number gets a second look in a tighter box (`_second_look`).
WAY = 3
#: A sheet: a side of A3 or longer, in PDF points (`drawing_sheet.SHEET_SIDE`).
SHEET_SIDE = 1150.0
#: Letters a square inch of page. Under this a sheet's text layer misses words (15 sheets of Volume 4 looked at one by one: under 2 it
#: held almost none of them, from 2 to 4 it lacked the title block). A sheet with its words as text holds far more.
THIN = 4.0
#: The page's drawing instructions with the forms it draws, in bytes: under this it is a scan, or a sheet with nothing on it.
DRAWN_BYTES = 3000
#: A page that pictures cover this far is a scan, unless it is drawn as well (a drawing may lie on a picture).
SCAN_SHARE = 0.80
#: One part, in dots, and how much two neighbours share: longer than a tag.
PART, SHARED = 1000, 200
#: More parts than an A0 sheet needs (54) by far: such a page is read whole, as before.
MOST_PARTS = 150
#: A line the recogniser is less sure of than this is left out: on a drawing it is a piece of the drawing.
SURE = 0.60
#: A weak line's second reading (`_both_ways`) counts only when it is this sure, and surer than the first by this much: on a P&ID a line
#: number read at 0.7 lost to nonsense at 0.8 when the surer of the two simply won.
SURER, CLEARLY = 0.90, 0.20
#: A reading this much inside a better one says nothing new.
INSIDE = 0.80
#: How far the detector widens a line's box, and how far for the second look. Lines a call, and how like the first reading the second one
#: must be: a line that stands on its head gives sure nonsense.
WIDENED, TIGHTER, A_CALL, LIKE = 2.0, 1.4, 32, 0.5
#: Letters two halves of a cut line must both have read, and how many beside them the edge may have spoiled.
BOTH_READ, SPOILED = 3, 4
#: The longest place (dots) that is read again in one piece.
LONGEST = 3000
#: A thin strip is laid on white of at least this height and width: the detector enlarges a picture with a short side under it, and a strip
#: of 1500 by 25 dots took 5.8 GB. How many places of one page are read again: a sheet of large texts asks for about 25.
LEAST_SIDE, MOST_AGAIN = 740, 60
#: The line read again must reach this far over the place of the two halves.
WHOLE_PLACE = 0.95
#: And this much of the place's area: two halves together are higher than the one line (a right line of 96 dots stood in a place of 117).
OF_PLACE = 0.60
#: Two halves of one line stand side by side this far.
BESIDE = 0.70
#: A text-layer word this many times as high as the line is a watermark across the sheet, not the line.
WATERMARK = 2.5
#: A wide sheet is told field by field, this many dots wide.
FIELD = 2000
#: A line that ends this near (dots) to a part's edge is cut there. Within `_NEAR` it may be (the detector's box stops 5 to 13 dots before
#: the edge): such a half is joined with its other half, but keeps its rank beside other readings, since it may as well be whole.
_EDGE, _NEAR = 4, 20


class Line(NamedTuple):
    text: str
    score: float
    box: tuple[float, float, float, float]
    turned: bool = False
    cut: bool = False
    near: bool = False  # may be cut: it ends near the edge
    said: bool = False  # the text layer has words at this place


def _sheet_size(page) -> bool:
    return (
        bool(settings.ocr_sheets_in_parts)
        and max(page.rect.width, page.rect.height) >= SHEET_SIDE
    )


def is_drawn_sheet(page) -> bool:
    """Drawn: enough drawing instructions, and not a scan with a hidden text layer (its text counts as instructions too)."""
    from . import drawing_sheet

    if not _sheet_size(page) or drawing_sheet._drawing_bytes(page) < DRAWN_BYTES:
        return False
    try:
        if _picture_share(page) < SCAN_SHARE:
            return True
        seen = drawing_sheet.measure(page)
    except Exception as exc:  # noqa: BLE001 - one unreadable picture never ends the reading of a paper
        return errors.fell_back(
            "sheet_ocr: no picture sizes, logged; read as drawn", exc, True
        )
    return bool(seen.note) or seen.items >= drawing_sheet.DRAWN_ITEMS


def _picture_share(page) -> float:
    """How much of the page its pictures cover, each place once (up to 400 pictures), in the page as it is stored (a turned page too); no picture is unpacked."""
    from . import ocr

    base = (page.rect * page.derotation_matrix).normalize()
    seen = [
        ocr._clip(tuple(i["bbox"]), tuple(base))
        for i in page.get_image_info(hashes=False, xrefs=False)
    ]
    return ocr._union_area(seen) / max(1.0, base.width * base.height)


def is_thin(page, chars: int) -> bool:
    """A drawn sheet whose text layer cannot be all that stands on it."""
    if not _sheet_size(page):
        return False
    inches = page.rect.width * page.rect.height / (72.0 * 72.0)
    return chars / inches < THIN and is_drawn_sheet(page)


@lru_cache(maxsize=1)
def _recogniser():
    """Built once in a worker."""
    from . import ocr

    return ocr._build_engine(
        {
            "Rec.model_path": str(
                settings.ocr_model_dir / settings.ocr_sheet_rec_model
            ),
            "Det.unclip_ratio": WIDENED,
            "Global.text_score": 0.0,  # the weak lines come back too: `_read_part` reads them again, both ways round
        }
    )


def _starts(length: float) -> range:
    return range(0, max(1, int(length) - SHARED), PART - SHARED)


def _box(points, turned: bool, height: int) -> tuple[float, float, float, float]:
    """The box in the part's own dots; a part turned to the right is turned back."""
    xs, ys = [float(p[0]) for p in points], [float(p[1]) for p in points]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    return (y0, height - x1, y1, height - x0) if turned else (x0, y0, x1, y1)


def _along(one: Line) -> tuple[float, float, float, float]:
    """The box as the line is read: start, end, then its two sides. A turned line is read upwards."""
    x0, y0, x1, y1 = one.box
    return (-y1, -y0, x0, x1) if one.turned else (x0, x1, y0, y1)


def _inside(a: tuple, b: tuple) -> float:
    """The share of box `a` that lies in box `b`."""
    wide, high = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return max(0.0, wide) * max(0.0, high) / max(1.0, (a[2] - a[0]) * (a[3] - a[1]))


def _letters(text: str) -> int:
    return sum(c.isalnum() for c in text)


def _says_no_more(one: Line, kept: Line) -> bool:
    """`one` lies in `kept` and `kept` is a line of about its height: a large false box takes no small tag with it (a slice that an edge
    cut may be as thin as it likes). More letters are more only when the line also goes on past `kept`, by most of a letter: "P-1011A"
    on the very place of a surer "P-101A" is a misreading."""
    a, b = _along(one), _along(kept)
    if not one.cut and one.turned == kept.turned and b[3] - b[2] > 2 * (a[3] - a[2]):
        return False
    past = max(b[0] - a[0], a[1] - b[1]) >= 0.6 * (a[1] - a[0]) / len(one.text)
    if past and _letters(one.text) > _letters(kept.text):
        return False
    return _inside(one.box, kept.box) >= INSIDE


def _other_digit(a: str, b: str) -> bool:
    """The two readings of one place differ in a digit: neither may win unseen."""
    return any(
        x != y and x.isdigit() and y.isdigit() for x, y in zip(a, b, strict=False)
    )


def _halves(one: Line, other: Line) -> bool:
    """The two stand where two halves of one line would: side by side, the second beginning in the first and going on past it."""
    if one.turned != other.turned:
        return False
    if not (one.cut or other.cut) and min(_inside(one.box, other.box), _inside(other.box, one.box)) >= INSIDE:
        return False  # two whole readings of one place, not two halves: the surer one wins (`_once`)
    a, b = sorted((_along(one), _along(other)))
    side = min(a[3], b[3]) - max(a[2], b[2])
    return b[0] < a[1] < b[1] and side >= BESIDE * min(a[3] - a[2], b[3] - b[2])


def _fits_twice(shared: str) -> bool:
    """The shared letters could also lie one or more places further on: "0000" of a long number. Joined there, zeros would be lost."""
    return any(shared[n:] == shared[:-n] for n in range(1, len(shared)))


def _fits_elsewhere(a: str, b: str, same) -> bool:
    """`b` could be laid on `a` at another place too, with as few letters left over: "P-1111" and "1-1111", "P-100-100" and "00-1001"."""
    for shift in range(1 - len(b), len(a)):
        if shift == same.a - same.b:
            continue
        run = 0
        for i in range(max(0, shift), min(len(a), shift + len(b))):
            run = run + 1 if a[i] == b[i - shift] else 0
            if (
                run >= BOTH_READ
                and i - shift + 1 - run <= SPOILED
                and len(a) - i - 1 <= SPOILED
            ):
                return True
    return False


def _union(one: Line, other: Line) -> tuple[float, float, float, float]:
    (x0, y0, x1, y1), (u0, v0, u1, v1) = one.box, other.box
    return (min(x0, u0), min(y0, v0), max(x1, u1), max(y1, v1))


def _joined(one: Line, other: Line) -> Line | None:
    """Two halves of a line that a part's edge cut, as one line; None when they are not that, or do not agree on the shared letters, or
    agree at more places than one."""
    if not _halves(one, other):
        return None
    first, last = sorted((one, other), key=_along)
    a, b = _along(first), _along(last)
    same = SequenceMatcher(
        None, first.text, last.text, autojunk=False
    ).find_longest_match()
    head, tail = last.text[: same.b], first.text[same.a + same.size :]
    if same.size < BOTH_READ or len(head) > SPOILED or len(tail) > SPOILED:
        return None
    if _fits_twice(last.text[same.b : same.b + same.size]) or _fits_elsewhere(
        first.text, last.text, same
    ):
        return None
    letter = (a[1] - a[0]) / len(first.text)
    if same.size * letter > (a[1] - b[0]) + 3 * letter:
        return None  # more alike than the strip they share is long: a value that is repeated along the line
    # the one letter that stands on the edge may be spoiled by it: there the half that is whole at that place is right. A half that ends
    # before the edge has no such letter
    if _other_digit(tail[:-1] if first.cut else tail, last.text[same.b + same.size :]) or _other_digit(
        (head[1:] if last.cut else head)[::-1], first.text[: same.a][::-1]
    ):
        return None
    return Line(
        first.text[: same.a] + last.text[same.b :],
        min(first.score, last.score),
        _union(first, last),
        first.turned,
    )


def _carries(whole: Line, one: Line, other: Line) -> bool:
    """The line read again begins as the first half and ends as the last one, but for the letters the edge may have spoiled. Else one of
    the readings is wrong, and nobody knows which: both halves stay."""
    first, last = ("".join(f.text.split()) for f in sorted((one, other), key=_along))
    text = "".join(whole.text.split())
    head = first[: max(BOTH_READ, len(first) - SPOILED)]
    tail = last[-max(BOTH_READ, len(last) - SPOILED) :]
    # the letter at the edge may be spoiled; any other digit that reads differently is a question, not an answer
    if _other_digit(first[:-1], text) or _other_digit(last[1:][::-1], text[::-1]):
        return False
    return text.startswith(head) and text.endswith(tail) and max(len(first), len(last)) <= len(text) <= len(first) + len(last)  # fmt: skip


def _join_cut(found: list[Line], again=None, apart: set | None = None) -> list[Line]:
    """The halves of each cut line as one line. `again(box, turned)` reads a place in one piece: asked where two halves stand and their
    letters do not say how they belong together. Without an answer both halves stay, and `apart` says so."""
    whole, cut = (
        [f for f in found if not (f.cut or f.near)],
        sorted((f for f in found if f.cut or f.near), key=_along),
    )
    done: list[Line] = []
    for (
        one
    ) in cut:  # in reading direction, so a line over three parts grows from its start
        for i, before in enumerate(done):
            both = _joined(before, one)
            if both is None and again is not None and _halves(before, one):
                both = again(_union(before, one), one.turned)
                if both is not None and not _carries(both, before, one):
                    both = None
            if both:
                done[i] = both
                break
            if apart is not None and _halves(before, one):
                apart |= {(before, one), (one, before)}
        else:
            done.append(one)
    return whole + done


def _once(found: list[Line], again=None) -> list[Line]:
    """Each line once: cut halves joined, then the reading no edge cuts before the cut one, and the surer one first."""
    kept: list[Line] = []
    apart: set = (
        set()
    )  # two halves nobody could join: one never takes the other's last letter with it
    for one in sorted(_join_cut(found, again, apart), key=lambda f: (f.cut, -f.score)):
        if not any(_says_no_more(one, k) for k in kept if (one, k) not in apart):
            kept.append(one)
    return kept


def _both_ways(engine, picture, points) -> tuple[str, float]:
    """The line at `points` read as it stands and on its head, the surer one. The small model that turns lines the right way up turned
    upright notes lines that a part's edge cut, and they were read as nonsense (25 Dec 2026: 5 of 32 lines of a plot plan)."""
    import numpy as np

    read = getattr(engine, "recognize_txt", None)
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    piece = picture[max(0, int(min(ys))) : int(max(ys)) + 1, max(0, int(min(xs))) : int(max(xs)) + 1]
    if read is None or min(piece.shape[:2]) < 5:
        return "", 0.0
    seen = read([np.ascontiguousarray(piece), np.ascontiguousarray(np.rot90(piece, 2))])
    return max(zip(map(str, seen.txts), map(float, seen.scores), strict=True), key=lambda one: one[1])


def _read_part(
    engine,
    picture,
    at: tuple[int, int],
    whole: tuple[float, float],
    turns: tuple[bool, ...] = (False, True),
) -> list[Line]:
    import numpy as np

    high, wide = picture.shape[:2]
    left, top = at
    picture = np.repeat(picture[:, :, None], 3, axis=2)
    out = []
    for turned in turns:
        stands = np.ascontiguousarray(np.rot90(picture, -1)) if turned else picture
        seen = engine(stands)
        if seen is None or not seen.txts:
            continue
        for points, text, score in zip(seen.boxes, seen.txts, seen.scores, strict=True):
            across = max(p[1] for p in points) - min(p[1] for p in points) > 1.5 * (
                max(p[0] for p in points) - min(p[0] for p in points)
            )
            if across and len(text) > 2:
                continue  # a line that stands across is read in the other turn
            if score < SURER - CLEARLY:
                other = _both_ways(engine, stands, points)
                if other[1] >= max(SURER, score + CLEARLY) and _letters(other[0]) >= BOTH_READ:
                    text, score = other
            if score < SURE or not str(text).strip():
                continue
            x0, y0, x1, y1 = _box(points, turned, high)
            cut, near = (
                (x0 < edge and left > 0)
                or (y0 < edge and top > 0)
                or (x1 > wide - edge and left + wide < whole[0] - 1)
                or (y1 > high - edge and top + high < whole[1] - 1)
                for edge in (_EDGE, _NEAR)
            )
            out.append(
                Line(
                    str(text),
                    float(score),
                    (x0 + left, y0 + top, x1 + left, y1 + top),
                    turned,
                    cut,
                    near,
                )
            )
    return out


def _from_parts(parts: list[tuple], box: tuple[int, int, int, int], least: int = 0):
    """The picture at `box`, put together from the parts, on white."""
    import numpy as np

    x0, y0, x1, y1 = box
    picture = np.full((max(y1 - y0, least), max(x1 - x0, least)), 255, np.uint8)
    for part, (left, top) in parts:
        high, wide = part.shape[:2]
        a0, b0, a1, b1 = max(x0, left), max(y0, top), min(x1, left + wide), min(y1, top + high)  # fmt: skip
        if a0 < a1 and b0 < b1:
            picture[b0 - y0 : b1 - y0, a0 - x0 : a1 - x0] = part[b0 - top : b1 - top, a0 - left : a1 - left]  # fmt: skip
    return picture


def _digits(text: str) -> str:
    """The digits of the words that hold one, I and O in them read as the digits they look like: many drawings write both alike."""
    alike = str.maketrans("I|LO\u00d8\u2205", "111000")
    words = re.findall(r"[A-Z0-9\u00d8\u2205|]+", text.upper())
    return "".join(c for w in words if any(x.isdigit() for x in w) for c in w.translate(alike) if c.isdigit())


def _tighter(box: tuple) -> tuple[float, float, float, float]:
    """The box the detector would have given with TIGHTER: it widens a line by ratio x area / edge length on every side."""
    long, short = sorted((box[2] - box[0], box[3] - box[1]), reverse=True)
    more = long - short  # the same before and after, as every side moves alike; then the short side before is the root of a square
    b = (1 + WIDENED) * more - 2 * short
    before = (-b + sqrt(b * b + 4 * (2 + WIDENED) * short * more)) / (2 * (2 + WIDENED)) if more else 2 * short / (2 + WIDENED)
    step = (WIDENED - TIGHTER) * before * (before + more) / (2 * (2 * before + more))
    return (box[0] + step, box[1] + step, box[2] - step, box[3] - step)


def _second_look(engine, parts: list[tuple], found: list[Line]) -> list[Line]:
    """A NUMBER IS LOOKED AT TWICE (27 Dec 2026). A revision cloud that touches a line, or a wide box, made the recogniser lose or change
    digits. The line is read again in a tighter box; that reading is taken when it says another number, has no digit less and is as sure.
    Measured on 25 sheets whose text layer has the answer: of 5,855 lines with a number 111 were mended and 22 spoiled."""
    import numpy as np

    read = getattr(engine, "recognize_txt", None)
    asked = [(i, _tighter(one.box)) for i, one in enumerate(found) if _digits(one.text)]
    asked = [(i, b) for i, b in asked if min(b[2] - b[0], b[3] - b[1]) >= 5]
    out = list(found)
    for start in range(0, len(asked) if read else 0, A_CALL):
        some = asked[start : start + A_CALL]
        pieces = []
        for i, b in some:
            piece = _from_parts(parts, (max(0, int(b[0])), max(0, int(b[1])), ceil(b[2]), ceil(b[3])))
            piece = np.rot90(piece, -1) if found[i].turned else piece
            pieces.append(np.repeat(piece[:, :, None], 3, axis=2))
        try:
            seen = read(pieces)
        except Exception as exc:  # noqa: BLE001 - the first reading stands
            return errors.fell_back("sheet_ocr: no second look at the numbers, logged; the first reading stands", exc, out)
        for (i, _), text, score in zip(some, seen.txts, seen.scores, strict=True):
            one, text = found[i], str(text)
            if (
                float(score) >= one.score
                and len(_digits(text)) >= len(_digits(one.text))
                and _digits(text) != _digits(one.text)
                and SequenceMatcher(None, one.text, text, autojunk=False).ratio() >= LIKE
            ):
                out[i] = one._replace(text=text, score=float(score))
    return out


def _in_one_piece(engine, parts: list[tuple], box: tuple, turned: bool) -> Line | None:
    """The line at `box`, read from a picture put together from the parts, so that no edge cuts it. None when it is too long for that, or
    the recogniser does not find one line over the whole place."""
    border = 0.3 * min(box[2] - box[0], box[3] - box[1])
    x0, y0 = (max(0, int(v - border)) for v in box[:2])
    x1, y1 = (int(v + border) + 1 for v in box[2:])
    if max(x1 - x0, y1 - y0) > LONGEST:
        return None
    picture = _from_parts(parts, (x0, y0, x1, y1), LEAST_SIDE)
    # nothing is cut here: `whole` is the picture's own size
    read = _read_part(engine, picture, (0, 0), picture.shape[::-1], (turned,))
    read = [r._replace(box=(r.box[0] + x0, r.box[1] + y0, r.box[2] + x0, r.box[3] + y0)) for r in read]  # fmt: skip
    # along the line nearly all of the place; across it a box may be a little lower than the two halves together
    place = _along(Line("", 0.0, box, turned))
    over = [r for r in read if _inside(box, r.box) >= OF_PLACE
            and min(_along(r)[1], place[1]) - max(_along(r)[0], place[0]) >= WHOLE_PLACE * (place[1] - place[0])]  # fmt: skip
    return max(over, key=lambda r: r.score, default=None)


def _parts(page, scale: float) -> list[tuple]:
    """The parts that carry anything, as grey pictures, with the place of each."""
    import numpy as np
    import pymupdf

    area, out = page.rect, []
    drawn = page.get_displaylist()  # the sheet is worked out once, not for every part
    for top in _starts(area.height * scale):
        for left in _starts(area.width * scale):
            part = pymupdf.IRect(left, top, left + PART, top + PART) & pymupdf.IRect(
                area * scale
            )
            pix = drawn.get_pixmap(
                matrix=pymupdf.Matrix(scale, scale),
                clip=pymupdf.Rect(part) / scale,
                alpha=0,
                colorspace=pymupdf.csGRAY,
            )
            picture = (
                np.frombuffer(pix.samples, np.uint8)
                .reshape(pix.height, pix.stride)[:, : pix.width]
                .copy()
            )
            if int(picture.max()) - int(picture.min()) > 40:
                out.append((picture, (left, top)))
    return out


def lines(stored_path: str, page_no: int, engine=None) -> list[Line] | None:
    """The page's lines, their boxes in dots of the page at `ocr_dpi`, in reading order. None: the page is read whole, as before (it is
    no drawn sheet, or the English recogniser is not here, which is logged)."""
    scale = settings.ocr_dpi / 72.0
    if not Path(stored_paths.local(stored_path)).is_file():
        return None  # the whole-page reading says what is wrong with the file
    model = settings.ocr_model_dir / settings.ocr_sheet_rec_model
    if engine is None and not model.is_file():
        return errors.fell_back(
            "sheet_ocr: no English recogniser; the sheet is read whole",
            FileNotFoundError(model.name),
            None,
        )
    with pdf_guard.open_pdf(stored_paths.local(stored_path)) as doc:
        page = doc.load_page(page_no - 1)
        if not is_drawn_sheet(page):
            return None
        whole = (page.rect.width * scale, page.rect.height * scale)
        if len(_starts(whole[0])) * len(_starts(whole[1])) > MOST_PARTS:
            return errors.fell_back("sheet_ocr: more parts than any sheet needs; the page is read whole", ValueError(f"page {page_no}"), None)  # fmt: skip
        turn = page.rotation_matrix
        text_layer = [tuple(_rect(w, turn, scale)) for w in page.get_text("words")]
        parts = _parts(page, scale)
    engine = engine or _recogniser()
    found = [
        line for picture, at in parts for line in _read_part(engine, picture, at, whole)
    ]
    left = iter(range(MOST_AGAIN))

    def again(box: tuple, turned: bool) -> Line | None:
        return (
            _in_one_piece(engine, parts, box, turned)
            if next(left, None) is not None
            else None
        )

    joined = _second_look(engine, parts, _once(found, again))
    read = [one._replace(said=_on_text(one.box, text_layer)) for one in joined]
    return _in_order(read, whole[0])


def _rect(word, turn, scale: float):
    import pymupdf

    return (pymupdf.Rect(word[:4]) * turn).normalize() * scale


def _on_text(box: tuple, words: list[tuple]) -> bool:
    """The text layer has this line: its words cover most of the place. Place decides, not likeness: P-101A and P-101B are two pumps."""
    x0, y0, x1, y1 = box
    long_side = (x1 - x0) >= (y1 - y0)
    covered = 0.0
    for a0, b0, a1, b1 in words:
        if ((b1 - b0) if long_side else (a1 - a0)) > WATERMARK * (
            (y1 - y0) if long_side else (x1 - x0)
        ):
            continue
        wide, high = min(x1, a1) - max(x0, a0), min(y1, b1) - max(y0, b0)
        if (
            wide > 0
            and high > 0
            and (high if long_side else wide)
            > 0.3 * ((y1 - y0) if long_side else (x1 - x0))
        ):
            covered += wide if long_side else high
    return covered > 0.6 * ((x1 - x0) if long_side else (y1 - y0))


def _in_order(read: list[Line], width: float) -> list[Line]:
    """Row by row (`ocr._rows`). A sheet wider than two fields is told field by field: read across an A0 sheet, a row would mix a tag at
    the left with a note at the right."""
    from . import ocr

    fields: dict[int, list] = {}
    for i, one in enumerate(read):
        fields.setdefault(
            int(one.box[0] // FIELD) if width > 2 * FIELD else 0, []
        ).append((one.box[1], one.box[0], i))
    return [
        read[i]
        for _, field in sorted(fields.items())
        for row in ocr._rows(field)
        for _, _, i in row
    ]


def beside_text_layer(stored_path: str, page_no: int, read: list[Line]) -> str:
    """The page's text as extraction stores it, whole and first (so its tables still name the right lines), then what it does not say.
    Empty when recognition adds nothing."""
    from .quality import normalise_text

    added = [one.text for one in read if not one.said]
    with pdf_guard.open_pdf(stored_paths.local(stored_path)) as doc:
        text = normalise_text(doc.load_page(page_no - 1).get_text("text") or "")
    return "\n".join([text, *added] if text.strip() else added) if added else ""
