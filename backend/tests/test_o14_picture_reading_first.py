"""A scanned page's garbled text never stands alone as the paper (independent scorer, 8 Dec 2026): the AI reader gets the page's
picture reading first and the machine-read text marked as such; a quote check says whether a quote stood in the picture reading;
a comment resting only on text that looks misread is flagged for the engineer. Invented values only."""

from __future__ import annotations

import pytest

from app import document_parts as DP
from app.aim_review import items as I
from app.aim_review import misread as M
from app.aim_review import parts as PARTS
from app.aim_review.fail_words import MISREAD_FLAG
from app.aim_review.paper import MACHINE_HEAD, Paper, _marked, load_paper
from app.config import settings

GARBLED = "Item 4 VaIve 5O0 psl rating class 300"
CLEAN = "Item 4 Valve 500 psi rating class 300"
OTHER = "General notes: the invented pump runs at 1450 rpm."


def _row(
    page: int, text: str, kind: str = "page_picture", method: str = DP.CLAUDE_MCP
) -> dict:
    return {
        "kind": kind,
        "part_no": page,
        "page_no": page,
        "method": method,
        "state": DP.READ,
        "text": text,
    }


def _paper(
    text: str = GARBLED, scanned: bool = True, reading: str | None = CLEAN
) -> Paper:
    paper = Paper(
        paper_id="doc_pf", pages={1: OTHER, 2: text}, scanned={2} if scanned else set()
    )
    PARTS._merge(paper, [_row(2, reading)] if reading is not None else [])
    return paper


def _old_markers(paper: Paper) -> str:
    """The paper as the AI reader was given it before this change (main's `text_with_markers`)."""
    extra = paper.readings
    return "\n".join(
        _marked(n, paper.pages.get(n, "")) + (f"\n{extra[n]}" if n in extra else "")
        for n in sorted(set(paper.pages) | set(extra))
    )


# ------------------------------------------------------------------ the heuristic


def test_code_tells_a_misread_word_from_a_clean_one():
    assert M.odd_tokens(GARBLED) == ["VaIve", "5O0"]
    assert M.odd_tokens(CLEAN) == [] and M.odd_tokens(OTHER) == []
    assert (
        M.odd_tokens("tag PSV-101A, CO2 line, O2 at 10 ppm, 3/4 in NPT, ISO 15156")
        == []
    )
    assert M.disagrees(GARBLED, CLEAN) == ["VaIve", "5O0", "psl"]
    assert M.disagrees(CLEAN, CLEAN) == [] and M.disagrees(GARBLED, "") == []


# ------------------------------------------------------------------ 1. the AI input


def test_a_scanned_page_gives_the_ai_its_picture_reading_first_and_its_text_marked_machine_read():
    shown = _paper().text_with_markers()
    page2 = shown[shown.index("=== PAGE 2 ===") :]
    assert CLEAN in page2 and GARBLED in page2
    assert page2.index(CLEAN) < page2.index(MACHINE_HEAD % 2) < page2.index(GARBLED)
    assert (
        "may be garbled" in page2
        and "contractor's error unless the picture reading" in page2
    )
    # the other page is given exactly as before
    assert shown.startswith(_marked(1, OTHER) + "\n")


def test_a_text_layer_that_disagrees_with_the_picture_reading_is_also_shown_after_it():
    """Not marked a scan by the upload, but its words read as misread against the reading: machine-read all the same."""
    paper = _paper(scanned=False)
    shown = paper.text_with_markers()
    assert paper.machine_read_pages() == {2} and shown.index(CLEAN) < shown.index(
        GARBLED
    )


def test_a_clean_page_with_a_drawing_reading_and_a_paper_with_no_reading_are_given_exactly_as_before():
    drawing = _paper(
        text=CLEAN,
        scanned=False,
        reading="what it is: diagram\nan invented loop of two pumps",
    )
    assert (
        drawing.machine_read_pages() == set()
        and drawing.text_with_markers() == _old_markers(drawing)
    )
    plain = Paper(paper_id="doc_pf", pages={1: OTHER, 2: GARBLED})
    assert plain.text_with_markers() == _old_markers(plain)
    assert plain.text_with_markers([2]) == _marked(2, GARBLED)


def test_the_way_back_switch_gives_the_old_input(monkeypatch):
    monkeypatch.setattr(settings, "aim_picture_reading_first_enabled", False)
    paper = _paper()
    assert paper.text_with_markers() == _old_markers(paper)


# ------------------------------------------------------------------ 2. the quote check


def _line(quote: str, page: int | None = 2, label: str = "Not met") -> dict:
    found = page is not None
    return {"label": label, "page": page, "quote": quote if found else "", "quote_unverified": "" if found else quote,
            "code": "" if found else "paper quote not found by code", "comment": "invented"}  # fmt: skip


def test_a_quote_from_the_picture_reading_passes_and_says_so():
    out = I.check(_line("Valve 500 psi", page=None), None, _paper())
    assert out["page"] == 2 and out["quote_unverified"] == ""
    assert (
        out["quote"].startswith(PARTS.READING_LABEL[PARTS.AI_READ])
        and "Valve 500 psi" in out["quote"]
    )
    assert (
        f"{PARTS.AI_READ} (page 2)" in out["code"] and MISREAD_FLAG not in out["code"]
    )


def test_a_quote_in_both_the_text_and_the_reading_says_both_and_is_not_flagged():
    paper = _paper(text=CLEAN + " " + GARBLED)
    out = I.check(_line("Valve 500 psi"), None, paper)
    assert (
        PARTS.IN_BOTH in out["code"]
        and MISREAD_FLAG not in out["code"]
        and out["label"] == "Not met"
    )


# ------------------------------------------------------------------ 3. the flag


def test_a_comment_built_only_on_the_garbled_text_is_flagged_and_keeps_its_label():
    out = I.check(_line("VaIve 5O0 psl"), None, _paper())
    assert MISREAD_FLAG in out["code"] and PARTS.IN_TEXT_ONLY in out["code"]
    assert (
        out["label"] == "Not met" and out["quote"] == "VaIve 5O0 psl"
    )  # a label, never a block
    from app.aim_review_sheet import calculation_words

    assert MISREAD_FLAG[1:] in (
        calculation_words(out["code"]) or ""
    )  # the team note says it (sentence-cased)
    assert (
        I.check(out, None, _paper())["code"] == out["code"]
    )  # run again: nothing added


def test_a_scanned_page_with_no_picture_reading_still_flags_a_misread_quote():
    out = I.check(_line("VaIve 5O0 psl"), None, _paper(reading=None))
    assert out["code"] == MISREAD_FLAG


def test_the_contractors_own_typing_on_a_born_digital_page_is_left_as_it_is():
    paper = Paper(paper_id="doc_pf", pages={1: OTHER, 2: GARBLED})
    line = _line("VaIve 5O0 psl")
    assert I.check(line, None, paper) == line


def test_a_clean_quote_on_a_scanned_page_with_no_reading_is_left_as_it_is():
    paper = _paper(text=CLEAN, reading=None)
    line = _line("Valve 500 psi")
    assert I.check(line, None, paper) == line


def test_the_way_back_switch_adds_no_note(monkeypatch):
    monkeypatch.setattr(settings, "aim_picture_reading_first_enabled", False)
    line = _line("VaIve 5O0 psl")
    assert I.check(line, None, _paper()) == line


# ------------------------------------------------------------------ the stored paper


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    from tests.test_aim_method_helpers import open_aim_db

    yield from open_aim_db(tmp_path, monkeypatch)


def test_a_page_the_upload_judged_a_scan_is_a_scanned_page_of_the_paper(aim_db):
    from tests.test_aim_method_helpers import _doc

    _doc(
        aim_db, "doc_pf", "invented.pdf", "CONTRACTOR_SUBMITTAL", {1: OTHER, 2: GARBLED}
    )
    aim_db.execute(
        "UPDATE pages SET needs_ocr = 1 WHERE document_id = 'doc_pf' AND page_no = 2"
    )
    aim_db.commit()
    assert load_paper(aim_db, "doc_pf").scanned == {2}


def test_a_scanned_page_read_as_a_picture_is_asked_for_all_its_text(monkeypatch):
    from app.aim_review import figure_pages as FP

    class _Meter:
        def __init__(self):
            self.calls = []

    class _Model:
        def __init__(self):
            self.meter = _Meter()
            self.systems = []

        def ask(self, **kw):
            self.systems.append(kw["system"])
            return '{"kind": "other", "reading": "Valve 500 psi"}'

    kept = []
    monkeypatch.setattr(
        FP, "candidates", lambda *a, **k: [(1, FP.IMAGE), (2, FP.IMAGE)]
    )
    monkeypatch.setattr(FP, "_png", lambda *a: b"png")
    monkeypatch.setattr(FP.DP, "of", lambda *a, **k: [])
    monkeypatch.setattr(FP, "_keep", lambda *a, **k: kept.append(a[2]))
    model = _Model()
    paper = Paper(paper_id="doc_pf", pages={1: OTHER, 2: GARBLED}, scanned={2})
    FP.read(None, "doc_pf", "/nowhere.pdf", paper, model, "sha", by_host=True)
    assert kept == [1, 2]
    assert FP.HAS_TEXT in model.systems[0] and FP.NO_TEXT_NOTE in model.systems[1]


def test_a_quote_the_picture_reading_holds_too_is_not_flagged_even_when_it_reads_oddly():
    """The picture reading agrees with the text: whatever it looks like, the page says it."""
    paper = _paper(reading="Item 4 VaIve 5O0 psl as printed")
    out = I.check(_line("VaIve 5O0 psl"), None, paper)
    assert PARTS.IN_BOTH in out["code"] and MISREAD_FLAG not in out["code"]


def test_one_odd_word_on_a_born_digital_page_with_a_drawing_reading_is_the_contractors_own():
    paper = _paper(
        text=CLEAN + " see note 1O0",
        scanned=False,
        reading="what it is: diagram\nan invented loop",
    )
    out = I.check(_line("see note 1O0"), None, paper)
    assert paper.machine_read_pages() == set()
    assert out["code"] == PARTS.IN_TEXT_ONLY and MISREAD_FLAG not in out["code"]
