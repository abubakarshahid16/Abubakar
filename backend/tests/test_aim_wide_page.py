"""A page read in visual order as millions of blank characters (7 Dec 2026: one such page hung the review for hours while
the prompt was built, `layout.split_at` scoring every position against every line). The layout search is bounded, the
paired-field reading is bounded, and the page text itself has overlong blank runs shortened; a normal page reads exactly as
before. Invented text only; no paid call."""

from __future__ import annotations

import time

from app.aim_review import layout as LY
from app.aim_review import paper as PP
from app.aim_review.paper import Paper
from app.aim_review.steps import paper_block


def _old_split_at(text):
    """`layout.split_at` before the bound, kept here to pin that a normal page splits exactly as it did."""
    lines = [ln for ln in str(text or "").split("\n") if ln.strip()]
    if len(lines) < LY.MIN_LINES:
        return None
    width = max(len(ln) for ln in lines)
    best = None
    for c in range(max(int(width * LY.FROM), LY.MIN_LEFT), int(width * LY.TO) + 1):
        both, cross = LY._score(lines, c)
        enough = both >= max(LY.MIN_LINES, LY.MIN_SHARE * len(lines))
        if (
            enough
            and cross <= LY.MAX_CROSS * len(lines)
            and (best is None or both - cross > best[1])
        ):
            best = (c, both - cross)
    return best[0] if best else None


def _layouts():
    left = [f"INVENTED LABEL {i}  ____{i * 3}____ unit" for i in range(12)]
    right = [f"Other label {i}  ___{chr(65 + i)}{i}___" for i in range(12)]
    out = []
    for pad in (44, 60, 90, 150):
        out.append(
            "\n".join(
                f"{n:>2}   {a:<{pad}}{b}"
                for n, (a, b) in enumerate(zip(left, right), 1)
            )
        )
    out.append(
        "\n".join(
            f"Line {i} of an invented procedure: each node is reviewed in turn."
            for i in range(20)
        )
    )
    out.append("\n".join(f"{n:>2}   {a}" for n, a in enumerate(left * 2, 1)))
    mixed = [f"{n:>2}   {a:<50}{b}" for n, (a, b) in enumerate(zip(left, right), 1)]
    mixed[3] = (
        "    A line of invented prose that runs right across the two halves of the form here."
    )
    mixed[7] = " " * 60 + "Right only label  ___Z___"
    out.append("\n".join(mixed))
    return out


def test_a_normal_page_splits_and_reads_exactly_as_before():
    for page in _layouts():
        assert LY.split_at(page) == _old_split_at(page)
        assert PP._tidy(page) == "\n".join(
            ln.rstrip() for ln in page.splitlines()
        ).strip("\n")
    assert (
        sum(LY.split_at(p) is not None for p in _layouts()) >= 4
    )  # the two-half layouts do split


def test_a_line_a_million_blanks_wide_is_not_searched_and_returns_fast():
    page = "\n".join(
        f"Invented field {i}" + " " * 1_000_000 + f"Other value {i}" for i in range(20)
    )
    t = time.perf_counter()
    assert LY.halves(page) is None
    assert time.perf_counter() - t < 1.0


def test_paired_fields_read_the_same_through_a_long_blank_run():
    line = "Invented Size/Rating" + " " * 3 + "12 / 34"
    assert LY.pairs(line) == "(read in pairs: Size = 12; Rating = 34)"
    wide = "Invented Size/Rating" + " " * 500_000 + "12 / 34"
    t = time.perf_counter()
    assert LY.pairs(wide) == LY.pairs(line)
    assert (
        LY.pairs("Invented A/B" + " " * 500_000 + "x") == ""
    )  # unbounded, this search is quadratic in the blank run
    assert time.perf_counter() - t < 1.0


def test_a_60_mb_mostly_blank_page_loads_and_builds_its_block_fast():
    big = "\n".join(
        "Invented label " + " " * 6_000_000 + f"Invented value {i}" for i in range(10)
    )
    assert len(big) > 60_000_000
    t = time.perf_counter()
    text = PP._tidy(big)
    block = paper_block(Paper(paper_id="d", pages={1: text}))
    assert time.perf_counter() - t < 2.0
    assert len(text) < 10_000 and "Invented value 9" in block
    assert (
        max(len(r) for r in text.replace("Invented", "\0").split("\0"))
        <= PP.MAX_BLANK_RUN + 20
    )
