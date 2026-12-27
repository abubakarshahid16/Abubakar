"""Large drawings are found and read in parts (`app/sheet_ocr.py`). Invented sheets only; one test runs the real engine."""

import sqlite3
from types import SimpleNamespace

import pymupdf
import pytest

from app import chunker, drawing_sheet, ocr, sheet_ocr
from app.config import settings
from app.quality import normalise_text
from app.sheet_ocr import Line

A0, A4 = (3370, 2384), (595, 842)
STAMP = "Digitally signed by A Person Date: 2024.08.08 14:41:19 +04'00' " * 4


def _sheet(tmp_path, size=A0, text=STAMP, drawn=600, words=(), rotation=0):
    """A page of `size` with `text` as text, `drawn` lines, and `words` drawn as lines (a picture of them, no text layer)."""
    doc = pymupdf.open()
    page = doc.new_page(width=size[0], height=size[1])
    page.insert_textbox(pymupdf.Rect(20, 20, 560, 200), text, fontsize=8)
    shape = page.new_shape()
    for i in range(drawn):
        shape.draw_line((300 + i % 40, 300 + i), (400 + i % 40, 300 + i))
    if drawn:
        shape.finish(color=(0.8, 0.8, 0.8), width=0.1)
        shape.commit()
    for word, (x, y), turned in words:
        small = pymupdf.open()
        small.new_page(width=140, height=20).insert_text((4, 15), word, fontsize=12)
        page.insert_image(pymupdf.Rect(x, y, x + (20 if turned else 140), y + (140 if turned else 20)),
                          stream=small[0].get_pixmap(dpi=200).tobytes("png"), rotate=90 if turned else 0)  # fmt: skip
    page.set_rotation(rotation)
    path = tmp_path / "sheet.pdf"
    doc.save(path)
    return str(path)


def _route(path):
    page = pymupdf.open(path)[0]
    return ocr.route_page(page, normalise_text(page.get_text("text")))


def test_a_sheet_with_only_stamps_in_its_text_layer_is_recognised(tmp_path):
    route = _route(_sheet(tmp_path))
    assert (
        route.needs_ocr and route.code == "thin_sheet" and "signed" not in route.reason
    )


@pytest.mark.parametrize("change", [
    {"size": A4}, {"drawn": 0}, {"text": "The pump shall be tested at the works. " * 60, "size": (1191, 842)},
])  # fmt: skip
def test_a_small_page_an_empty_sheet_and_a_sheet_with_its_words_are_left_alone(
    tmp_path, change
):
    assert _route(_sheet(tmp_path, **change)).code == "text_layer"


def test_the_way_back(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ocr_sheets_in_parts", False)
    path = _sheet(tmp_path)
    assert (
        _route(path).code == "text_layer"
        and sheet_ocr.lines(path, 1, engine=None) is None
    )


def _line(text, x0, x1, y=0, score=0.9, cut=False, turned=False, high=20):
    box = (y, -x1, y + high, -x0) if turned else (x0, y, x1, y + high)
    return Line(text, score, box, turned, cut)


def _texts(*found):
    return sorted(k.text for k in sheet_ocr._once(list(found)))


def test_one_place_is_kept_once_and_the_reading_no_edge_cuts_wins():
    whole, cut, weak = (
        _line("PUMP P-101A", 0, 100, score=0.7),
        _line("PUMP P-10", 0, 60, score=0.99, cut=True),
        _line("PUNP", 2, 99, score=0.6),
    )
    assert _texts(cut, weak, whole, _line("NOTE 3", 0, 100, y=40)) == [
        "NOTE 3",
        "PUMP P-101A",
    ]


@pytest.mark.parametrize("turned", [False, True])
def test_a_line_across_parts_is_joined_and_nothing_of_it_is_lost(turned):
    first = _line(
        "NOTE 7: ALL DRAINS SHALL BE ROU",
        700,
        1000,
        score=0.99,
        cut=True,
        turned=turned,
    )
    second = _line(
        "NS SHALL BE ROUTED TO THE CLOSED DRAIN HEADER AND THE OILY",
        800,
        1800,
        score=0.98,
        cut=True,
        turned=turned,
    )
    third = _line(
        "ND THE OILY WATER SEWER", 1610, 1900, score=0.97, cut=True, turned=turned
    )
    assert _texts(third, first, second) == [
        "NOTE 7: ALL DRAINS SHALL BE ROUTED TO THE CLOSED DRAIN HEADER AND THE OILY WATER SEWER"
    ]


def test_two_halves_that_do_not_agree_both_stay():
    a, b = (
        _line("ALL DRAINS SH", 700, 1000, cut=True),
        _line("XQ7 THE CLOSED DRAIN", 800, 1700, cut=True),
    )
    assert _texts(a, b) == ["ALL DRAINS SH", "XQ7 THE CLOSED DRAIN"]


def test_a_value_repeated_along_a_line_is_not_swallowed():
    a, b = (
        _line("1500 1500 1500 1500", 600, 1000, cut=True),
        _line("1500 1500 1500 1500", 800, 1200, cut=True),
    )
    assert (
        len(_texts(a, b)) == 2
    )  # the strip they share holds two of them, the letters agree on four


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("38 P-1071", "P-1011 SPARE"),
        ("VALVE V-1031", "V-1021 CLOSED"),
        ("ALL TO 151", "TO 251 AND ON"),
    ],
)
def test_halves_that_differ_in_a_digit_both_stay(one, other):
    assert (
        len(_texts(_line(one, 700, 1000, cut=True), _line(other, 800, 1200, cut=True)))
        == 2
    )


@pytest.mark.parametrize(
    ("one", "other", "both"),
    [
        ("ROUTE UP P-1007", "P-1001 TO HEADER", "ROUTE UP P-1001 TO HEADER"),
        ("VALVE V-3001 A", "8001 A TO HEADER", "VALVE V-3001 A TO HEADER"),
    ],
)
def test_a_digit_the_edge_spoiled_does_not_stop_the_join(one, other, both):
    assert _texts(
        _line(one, 700, 1000, cut=True), _line(other, 800, 1180, cut=True)
    ) == [both]


@pytest.mark.parametrize(
    ("one", "other", "whole"),
    [
        ("EL 1000", "000 MM", "EL 100000 MM"),
        ("10000", "0000 KG", "1000000 KG"),
        ("NO 111", "1111 A", "NO 11111 A"),
    ],
)
def test_halves_that_fit_at_more_places_than_one_are_read_again_in_one_piece(
    one, other, whole
):
    """ "EL 100000 MM" was told as "EL 1000 MM", and as sure: the zeros lay on each other one place further on."""
    halves = [_line(one, 700, 1000, cut=True), _line(other, 900, 1200, cut=True)]
    assert len(_texts(*halves)) == 2  # nobody to ask: both stay, none is made up
    asked = []

    def again(box, turned):
        asked.append((box, turned))
        return _line(whole, 700, 1200)

    assert [k.text for k in sheet_ocr._once(halves, again)] == [whole]
    assert asked == [((700, 0, 1200, 20), False)]
    assert len(sheet_ocr._once(halves, lambda *_: None)) == 2


@pytest.mark.parametrize(
    "wrong",
    [
        "100000 MM",
        "EL 100000",
        "ROOO MM MAX 7",
        "EL 1000 AND MUCH MORE THAN BOTH 000 MM",
    ],
)
def test_a_line_read_again_that_lost_a_half_takes_no_half_with_it(wrong):
    halves = [
        _line("EL 1000", 700, 1000, cut=True),
        _line("000 MM", 900, 1200, cut=True),
    ]
    kept = sheet_ocr._once(halves, lambda *_: _line(wrong, 700, 1200))
    assert sorted(k.text for k in kept) == ["000 MM", "EL 1000"]
    kept = sheet_ocr._once(halves, lambda *_: _line("EL 100000 MM", 700, 1200))
    assert [k.text for k in kept] == ["EL 100000 MM"]


def test_a_half_with_one_letter_more_stays_when_nobody_could_join_the_two():
    """ "EL 100.00" and "00.000": the place says the second adds little, but it is the last zero."""
    halves = [
        _line("EL 100.00", 700, 1000, cut=True),
        _line("00.000", 850, 1035, cut=True),
    ]
    assert sorted(k.text for k in sheet_ocr._once(halves)) == ["00.000", "EL 100.00"]


@pytest.mark.parametrize(
    ("one", "other"), [("P-1111", "11-1111"), ("P-100-100", "100-1001")]
)
def test_shared_letters_that_fit_at_another_place_too_are_no_join(one, other):
    halves = [_line(one, 700, 1000, cut=True), _line(other, 880, 1230, cut=True)]
    assert sorted(k.text for k in sheet_ocr._once(halves)) == sorted((one, other))


def test_a_line_read_again_with_another_digit_is_not_taken():
    halves = [
        _line("EL 1000", 700, 1000, cut=True),
        _line("000 MM", 900, 1200, cut=True),
    ]
    kept = sheet_ocr._once(halves, lambda *_: _line("EL 180000 MM", 700, 1200))
    assert sorted(k.text for k in kept) == ["000 MM", "EL 1000"]


def test_one_piece_is_put_together_from_the_parts_and_told_in_the_places_of_the_page():
    import numpy as np

    left, right = np.full((100, 100), 10, np.uint8), np.full((100, 100), 20, np.uint8)
    seen, short, lower = [], [], []

    def engine(picture):
        seen.append(picture)
        dark = np.argwhere(picture[:, :, 0] < 255)
        (y0, x0), (y1, x1) = dark.min(0), dark.max(0) + 1
        if lower:  # the line itself, a little lower than its two halves together
            y1 = y0 + int(0.8 * (y1 - y0))
        if short:
            x1 = x0 + int(0.9 * (x1 - x0))
        box = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        return SimpleNamespace(boxes=[box], txts=["1000000"], scores=[0.99])

    parts = [(left, (0, 0)), (right, (80, 0))]
    got = sheet_ocr._in_one_piece(engine, parts, (20, 40, 160, 60), False)
    assert got.text == "1000000" and got.box == (14, 34, 167, 67) and not got.cut
    assert set(np.unique(seen[0])) == {10, 20, 255} and len(seen) == 1
    assert (
        min(seen[0].shape[:2]) >= sheet_ocr.LEAST_SIDE
    )  # a thin strip takes gigabytes
    lower.append(1)
    assert sheet_ocr._in_one_piece(engine, parts, (20, 40, 160, 60), False)
    short.append(
        1
    )  # a line that stops before the end of the place is not the whole line
    assert sheet_ocr._in_one_piece(engine, parts, (20, 40, 160, 60), False) is None
    assert sheet_ocr._in_one_piece(engine, parts, (0, 0, 4000, 20), False) is None


def test_a_misread_extra_letter_on_the_same_place_goes():
    assert _texts(
        _line("P-101A", 850, 950, score=0.99), _line("P-1011A", 851, 952, score=0.80)
    ) == ["P-101A"]


def test_a_shorter_surer_reading_does_not_take_the_end_of_a_longer_one():
    assert "LINE P-1001 A" in _texts(
        _line("LINE P-1001", 780, 985, score=0.99),
        _line("LINE P-1001 A", 800, 1025, score=0.95, cut=True),
    )


def test_a_thin_slice_beside_its_whole_line_goes():
    assert _texts(
        _line("PUMP P-101A", 0, 200, high=30),
        _line("PUMP", 0, 80, y=1, high=8, cut=True),
    ) == ["PUMP P-101A"]


def test_two_lines_one_under_the_other_are_not_joined():
    a, b = (
        _line("PUMP P-101A", 700, 1000, cut=True),
        _line("P-101A SPARE", 800, 1300, y=30, cut=True),
    )
    assert len(_texts(a, b)) == 2


def test_a_large_false_box_takes_no_small_tag_with_it():
    assert _texts(
        _line("X", 0, 900, high=600, score=0.99),
        _line("P-101A", 100, 200, y=100, score=0.8),
    ) == ["P-101A", "X"]


def test_a_box_of_a_turned_part_is_turned_back():
    # a part 1000 wide and 800 high, turned to the right: dot (x, y) stands at (800 - y, x)
    x0, y0, x1, y1 = 100, 200, 120, 340
    corners = [(800 - y, x) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    assert sheet_ocr._box(corners, True, 800) == (x0, y0, x1, y1)


def test_a_row_stays_a_row_and_a_wide_sheet_is_told_field_by_field():
    tag, value, far = (
        _line("TAG", 100, 200, y=32),
        _line("P-1", 2100, 2200, y=31),
        _line("NOTE", 5000, 5100, y=0),
    )
    assert [k.text for k in sheet_ocr._in_order([value, tag], 2480)] == [
        "TAG",
        "P-1",
    ]  # an A3 sheet: one field
    below = _line("BELOW", 100, 200, y=90)
    assert [k.text for k in sheet_ocr._in_order([far, below, tag], 7000)] == [
        "TAG",
        "BELOW",
        "NOTE",
    ]


def test_place_decides_what_the_text_layer_says_not_likeness():
    words = [(0, 0, 100, 20)]
    assert sheet_ocr._on_text((5, 2, 98, 19), words)
    assert not sheet_ocr._on_text((0, 40, 100, 60), words) and not sheet_ocr._on_text(
        (0, 0, 400, 20), words
    )


def test_a_watermark_across_the_sheet_does_not_swallow_the_tags_under_it():
    straight, upright = [(0, 0, 3000, 300)], [(0, 0, 300, 3000)]
    assert not sheet_ocr._on_text(
        (500, 100, 700, 130), straight
    ) and not sheet_ocr._on_text((100, 500, 130, 700), upright)


def test_the_text_layer_stays_whole_and_first(tmp_path):
    path = _sheet(tmp_path, text="UNIT 9 PUMP")
    own = normalise_text(pymupdf.open(path)[0].get_text("text"))
    read = [
        _line("P-101A", 0, 9),
        _line("UNIT 9 PUMP", 0, 9)._replace(said=True),
        _line("NOTE 3", 0, 9),
    ]
    assert sheet_ocr.beside_text_layer(path, 1, read) == f"{own}\nP-101A\nNOTE 3"
    assert (
        sheet_ocr.beside_text_layer(path, 1, read[1:2]) == ""
    )  # nothing new: the page keeps its text layer


@pytest.mark.parametrize("size", [(1190, 1684), (2480, 3508)])
def test_a_scan_is_no_drawn_sheet_however_large_its_file_says_it_is(tmp_path, size):
    doc = pymupdf.open()
    page = doc.new_page(width=size[0], height=size[1])
    small = pymupdf.open()
    small.new_page().insert_textbox(pymupdf.Rect(40, 40, 500, 700), "letter " * 200)
    page.insert_image(page.rect, stream=small[0].get_pixmap(dpi=100).tobytes("png"))
    page.insert_text((50, 50), STAMP)
    doc.save(tmp_path / "scan.pdf")
    assert (
        not sheet_ocr.is_thin(page, 300)
        and sheet_ocr.lines(str(tmp_path / "scan.pdf"), 1, engine=None) is None
    )


def test_a_scan_with_a_hidden_text_layer_is_no_drawn_sheet(tmp_path):
    page = pymupdf.open().new_page(width=2480, height=3508)
    page.insert_image(
        page.rect,
        stream=pymupdf.open(_sheet(tmp_path, size=A4))[0]
        .get_pixmap(dpi=60)
        .tobytes("png"),
    )
    for i in range(120):
        page.insert_text(
            (50, 50 + 25 * i),
            f"a line of the hidden text layer, number {i}",
            render_mode=3,
        )
    assert drawing_sheet._drawing_bytes(
        page
    ) > sheet_ocr.DRAWN_BYTES and not sheet_ocr.is_drawn_sheet(page)


def test_a_scan_stored_upright_and_turned_is_no_drawn_sheet(tmp_path):
    page = pymupdf.open().new_page(width=842, height=1191)
    small = pymupdf.open(_sheet(tmp_path, size=A4))[0].get_pixmap(dpi=60)
    page.insert_image(
        pymupdf.Rect(20, 20, 822, 1171),
        stream=small.tobytes("png"),
        keep_proportion=False,
    )
    for i in range(120):
        page.insert_text(
            (30, 30 + 9 * i), f"hidden line {i} of the scan", render_mode=3
        )
    page.set_rotation(90)
    assert drawing_sheet._drawing_bytes(page) > sheet_ocr.DRAWN_BYTES
    assert sheet_ocr._picture_share(page) > 0.9 and not sheet_ocr.is_drawn_sheet(page)


def test_pictures_one_on_the_other_count_once(tmp_path):
    page = pymupdf.open(_sheet(tmp_path))[0]
    small = pymupdf.open(_sheet(tmp_path, size=A4))[0].get_pixmap(dpi=40).tobytes("png")
    for _ in range(3):
        page.insert_image(
            pymupdf.Rect(0, 0, 1348, 2384), stream=small, keep_proportion=False
        )
    assert 0.38 < sheet_ocr._picture_share(page) < 0.42
    assert sheet_ocr.is_drawn_sheet(page)


def test_a_damaged_picture_does_not_end_the_reading(tmp_path, monkeypatch):
    path = _sheet(tmp_path, words=[("P-101A", (900, 900), False)])
    doc = pymupdf.open(path)
    picture = doc[0].get_images()[0][0]
    doc.update_stream(picture, b"not a picture", compress=False)
    doc.xref_set_key(picture, "Filter", "/DCTDecode")
    doc.save(tmp_path / "damaged.pdf")
    assert _route(str(tmp_path / "damaged.pdf")).code == "thin_sheet"

    def broken(*_a, **_k):
        raise RuntimeError("cannot unpack")

    page = pymupdf.open(path)[0]
    monkeypatch.setattr(sheet_ocr, "_picture_share", broken)
    assert sheet_ocr.is_drawn_sheet(page)
    monkeypatch.setattr(sheet_ocr, "_picture_share", lambda _page: 1.0)
    monkeypatch.setattr(drawing_sheet, "measure", broken)
    assert sheet_ocr.is_drawn_sheet(page)


def test_a_page_with_too_many_parts_is_read_whole(tmp_path):
    assert (
        sheet_ocr.lines(_sheet(tmp_path, size=(14000, 14000)), 1, engine=None) is None
    )


def test_without_the_english_recogniser_the_sheet_is_read_whole(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ocr_sheet_rec_model", "not_here.onnx")
    assert sheet_ocr.lines(_sheet(tmp_path), 1) is None


def test_a_sheet_drawn_inside_a_form_is_found(tmp_path):
    inner = pymupdf.open(_sheet(tmp_path, drawn=900, text=""))
    doc = pymupdf.open()
    page = doc.new_page(width=A0[0], height=A0[1])
    page.show_pdf_page(page.rect, inner, 0)
    assert len(page.read_contents()) < sheet_ocr.DRAWN_BYTES and sheet_ocr.is_thin(
        page, 230
    )


def test_a_drawn_sheet_has_more_time_for_its_lines(tmp_path):
    assert ocr._lines_timeout(_sheet(tmp_path), 1) == ocr.SHEET_LINES_TIMEOUT_S
    assert ocr._lines_timeout(_sheet(tmp_path, size=A4), 1) == ocr.PAGE_LINES_TIMEOUT_S


def test_an_empty_part_is_not_given_to_the_engine(tmp_path):
    asked = []
    sheet_ocr.lines(
        _sheet(tmp_path),
        1,
        engine=lambda p: asked.append(p.shape) or SimpleNamespace(txts=None),
    )
    assert 0 < len(asked) < 20 and max(max(a) for a in asked) <= sheet_ocr.PART + 1


@pytest.mark.skipif(
    not (settings.ocr_model_dir / settings.ocr_sheet_rec_model).exists(),
    reason="the recogniser's files are not here",
)
@pytest.mark.parametrize("rotation", [0, 90, 270])
def test_the_real_engine_reads_small_tags_of_a_large_sheet_where_they_stand(
    tmp_path, rotation
):
    path = _sheet(
        tmp_path,
        words=[
            ("P-101A", (2900, 2200), False),
            ("V-202B", (1500, 1000), True),
            ("SEE NOTE 14 FOR", (1790, 1600), False),
        ],
        rotation=rotation,
    )
    [row] = ocr.recognise_batch(path, "0" * 64, [1])
    assert row[9] is None, row[9]
    assert (
        "P-101A" in row[1]
        and "V-202B" in row[1]
        and "SEE NOTE 14 FOR" in row[1]
        and "Digitally signed" in row[1]
        and row[9] is None
    )
    places = {text: box for text, box in ocr.recognise_page_lines(path, "0" * 64, 1)}
    x0, y0, x1, y1 = places["P-101A"]
    assert 2890 < x0 < x1 < 3050 and 2190 < y0 < y1 < 2230


@pytest.mark.parametrize(
    ("read", "kept"),
    [("own text\nrow 1\nP-101A", True), ("P-101A\nown text\nrow 1", False)],
)
def test_a_page_keeps_its_tables_when_its_own_text_stays_first(monkeypatch, read, kept):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        "CREATE TABLE pages (document_id, page_no, text, tables_json, needs_ocr DEFAULT 0);"
        "CREATE TABLE page_ocr (document_id, page_no, text, min_conf, alphabet_violations, alphabet_sample);"
    )
    conn.execute(
        "INSERT INTO pages(document_id, page_no, text, tables_json) VALUES ('d', 1, 'own text\nrow 1', '{\"tables\": []}')"
    )
    conn.execute("INSERT INTO page_ocr VALUES ('d', 1, ?, 0.9, 0, '')", (read,))
    monkeypatch.setattr(chunker.document_parts, "folded", lambda _c, _d, pages: pages)
    assert (1 in chunker._load_pages(conn, "d")[1]) is kept


REAL = pytest.mark.skipif(
    not (settings.ocr_model_dir / settings.ocr_sheet_rec_model).exists(),
    reason="the recogniser's files are not here",
)


@REAL
def test_a_column_of_notes_keeps_the_beginning_of_every_line(tmp_path):
    """A plot plan's notes stood across the edge of two parts: the "stands on its head" model turned the first halves (5 of 32 lines lost
    their beginning), and a half that ended 13 dots before the edge was not known as one (4 lines in two pieces)."""
    notes = [
        f"{n}. ALL {what} SHALL BE CHECKED AT SITE BY THE CONTRACTOR BEFORE ANY WORK BEGINS IN AREA {n + 40}."
        for n, what in enumerate(
            ("LEVELS", "DIMENSIONS", "FOUNDATION BOLTS", "PIPE SLEEPERS", "ROAD WIDTHS", "FENCE LINES", "GATES", "CABLE TRENCHES",
             "DRAIN PITS", "ELEVATIONS", "COORDINATES", "TIE-IN POINTS"), start=1)
    ]
    path = _sheet(tmp_path)
    doc = pymupdf.open(path)
    small = pymupdf.open()
    page = small.new_page(width=620, height=16 * len(notes) + 10)
    for i, note in enumerate(notes):
        page.insert_text((4, 14 + 16 * i), note, fontsize=9)
    place = pymupdf.Rect(2000, 1500, 2620, 1500 + page.rect.height)
    doc[0].insert_image(place, stream=page.get_pixmap(dpi=200).tobytes("png"))
    held = str(tmp_path / "notes.pdf")
    doc.save(held)
    read = {"".join(one.text.split()) for one in sheet_ocr.lines(held, 1)}
    assert [n for n in notes if "".join(n.split()) not in read] == []


def test_a_line_that_stands_on_its_head_is_read_the_other_way_round():
    """Only where the first reading is not sure and the other is clearly surer: nonsense a little surer takes no line number."""
    import numpy as np

    def engine(score, other=0.97, turned="P-1178"):
        found = SimpleNamespace(txts=["8LL0 l"], scores=[score], boxes=[[(100, 100), (300, 100), (300, 130), (100, 130)]])

        class Engine:
            asked = 0

            def __call__(self, _picture):
                return found

            def recognize_txt(self, pieces):
                self.asked += 1
                return SimpleNamespace(txts=["nonsense", turned], scores=[0.2, other])

        return Engine()

    page = np.full((1000, 1000), 255, np.uint8)
    for score, other, turned, text, asked in (
        (0.3, 0.97, "P-1178", "P-1178", 1),
        (0.65, 0.97, "P-1178", "P-1178", 1),
        (0.65, 0.8, "P-1178", "8LL0 l", 1),  # not sure enough
        (0.65, 0.97, "86", "8LL0 l", 1),  # two letters prove nothing
        (0.75, 0.97, "P-1178", "8LL0 l", 0),
    ):
        one = engine(score, other, turned)
        [line] = sheet_ocr._read_part(one, page, (0, 0), (1000, 1000), (False,))
        assert (line.text, one.asked) == (text, asked)


@REAL
def test_words_that_read_downwards_are_no_confident_nonsense(tmp_path):
    """Read as they stand, "95817" on its head is "L1896" at 0.86 (review of 25 Dec 2026): the turning model stays in charge of them."""
    words = ["95817", "PSV-9801", "HOLD", "FT-1086", "V-202B"]
    small = pymupdf.open()
    path = _sheet(tmp_path)
    doc = pymupdf.open(path)
    for i, word in enumerate(words):
        page = small.new_page(width=70, height=16)
        page.insert_text((4, 12), word, fontsize=9)
        doc[0].insert_image(pymupdf.Rect(1500 + 60 * i, 1500, 1516 + 60 * i, 1570), stream=page.get_pixmap(dpi=200).tobytes("png"), rotate=270)
    held = str(tmp_path / "down.pdf")
    doc.save(held)
    read = {one.text for one in sheet_ocr.lines(held, 1)}
    assert [w for w in words if w not in read] == []


def test_a_half_that_ends_before_the_edge_is_known_as_cut():
    """The detector's box stops 5 to 13 dots before the part's edge."""
    import numpy as np

    page = np.full((1000, 1000), 255, np.uint8)
    for end, cut, near in ((999, True, True), (987, False, True), (970, False, False)):
        found = SimpleNamespace(txts=["ALL LEVELS SHALL"], scores=[0.99], boxes=[[(600, 100), (end, 100), (end, 130), (600, 130)]])
        [line] = sheet_ocr._read_part(lambda _p, found=found: found, page, (0, 0), (5000, 1000), (False,))
        assert (line.cut, line.near) == (cut, near)


def test_a_half_near_the_edge_is_joined_but_a_whole_tag_there_keeps_its_rank():
    """Review of 25 Dec 2026: ranked behind every line that no edge cuts, a right number at 0.96 lost to a wrong one at 0.93."""
    first = Line("ALL LEVELS SHALL BE CHEC", 0.99, (600, 100, 987, 130), near=True)
    last = Line("BE CHECKED AT SITE", 0.99, (900, 100, 1200, 130), near=True)
    assert [f.text for f in sheet_ocr._once([first, last])] == ["ALL LEVELS SHALL BE CHECKED AT SITE"]
    right = Line("88599", 0.96, (100, 910, 125, 994), turned=True, near=True)
    wrong = Line("66988", 0.93, (100, 910, 125, 995), turned=True)
    assert [f.text for f in sheet_ocr._once([wrong, right])] == ["88599"]


@pytest.mark.parametrize(("sure", "weak"), [("P-1234", "P-1238"), ("1234-PX", "7234-PX"), ("P-1234A", "P-1234")])
def test_two_readings_of_one_tag_in_the_shared_strip_are_no_halves(sure, weak):
    """Third review of 25 Dec 2026: joined, the weak reading's last digit took the place of the sure one's."""
    for a, b in ((806, 807), (807, 806)):
        found = [
            Line(sure, 0.99, (a, 100, a + 184, 130), near=True),
            Line(weak, 0.65, (b, 100, b + 184, 130), near=True),
        ]
        assert [f.text for f in sheet_ocr._once(found)] == [sure]
        assert [f.text for f in sheet_ocr._once(found[::-1])] == [sure]


def test_a_half_that_ends_before_the_edge_has_no_spoiled_digit():
    first = Line("LINE P-1234", 0.99, (600, 100, 985, 130), near=True)
    last = Line("P-1238 TO TANK", 0.70, (810, 100, 1300, 130), near=True)
    assert sheet_ocr._joined(first, last) is None
    assert sheet_ocr._joined(first._replace(cut=True), last).text == "LINE P-1238 TO TANK"  # there the edge may have spoiled the 4


def test_the_tighter_box_is_the_one_the_detector_would_have_given():
    """Widened by hand from the detector's own rule: distance = ratio x area / edge length."""
    for wide, high in ((300.0, 20.0), (40.0, 40.0), (25.0, 200.0)):
        far, near = (r * wide * high / (2 * (wide + high)) for r in (2.0, 1.4))
        got = sheet_ocr._tighter((100 - far, 100 - far, 100 + wide + far, 100 + high + far))
        assert got == pytest.approx((100 - near, 100 - near, 100 + wide + near, 100 + high + near))


@pytest.mark.parametrize(
    ("text", "score", "taken"),
    [
        ("FLOW 1500 M3/H", 0.95, True),  # the lost zero comes back
        ("FLOW 1500 M3/H", 0.80, False),  # less sure than the first
        ("FLOW 15 M3/H", 0.99, False),  # a digit less
        ("FLOW 15O M3/N", 0.99, False),  # the same number: the letters stay as they were
        ("FLOW 150| M3/H", 0.99, False),  # the border of a table is no digit
        ("H/8M 0091 MOTE", 0.99, False),  # on its head: sure nonsense
    ],
)
def test_a_number_is_looked_at_twice(text, score, taken):
    import numpy as np

    asked = []

    class Engine:
        def recognize_txt(self, pieces):
            asked.extend(p.shape for p in pieces)
            return SimpleNamespace(txts=[text] * len(pieces), scores=[score] * len(pieces))

    page = [(np.zeros((400, 1000), np.uint8), (0, 0))]
    first = [Line("FLOW 150 M3/H", 0.9, (100, 100, 400, 140)), Line("NOTES", 0.9, (100, 200, 400, 240)), Line("FLOW 150 M3/H", 0.9, (600, 20, 640, 320), turned=True)]
    got = sheet_ocr._second_look(Engine(), page, first)
    assert got[1] == first[1] and len(asked) == 2, "only lines with a number are asked"
    assert [g.text == text for g in (got[0], got[2])] == [taken, taken]
    assert all(high < 40 and wide > 250 and deep == 3 for high, wide, deep in asked), "tighter, and the turned one laid flat"
    assert [g.box for g in got] == [f.box for f in first]


def test_without_a_second_look_the_first_reading_stands():
    import numpy as np

    class Broken:
        def recognize_txt(self, pieces):
            raise RuntimeError("nothing came back")

    first = [Line("P-1178", 0.9, (100, 100, 200, 140))]
    page = [(np.zeros((400, 400), np.uint8), (0, 0))]
    assert sheet_ocr._second_look(Broken(), page, first) == first == sheet_ocr._second_look(object(), page, first)
