"""A page read in visual order as millions of blank characters (7 Dec 2026: one such page hung the review for hours while
the prompt was built, `layout.split_at` scoring every position against every line). Only an ABNORMAL page (longer than
`paper.ABNORMAL_CHARS`, or a line wider than `layout.MAX_WIDTH`) is changed: its long blank runs are shortened, its layout is
not searched and its paired fields are not read on overlong lines. A normal page reads byte for byte as before. The slow cases
run in a child process with a hard time limit, so a regression fails instead of hanging. Invented text only; no paid call."""

from __future__ import annotations

import re
import subprocess
import sys
import textwrap
from pathlib import Path

from app.aim_review import layout as LY
from app.aim_review import paper as PP

BACKEND = Path(__file__).resolve().parents[1]

#: `layout._PAIR` as on main, kept to pin that every line up to `MAX_WIDTH` reads the same. Its leading group is never read but
#: is kept: tried first, it makes "X.Name/ Y" read as "Name" (without it, "X.Name").
_OLD_PAIR = re.compile(
    r"(?P<head>[A-Za-z][A-Za-z .()]*?)?\b(?P<a>[A-Za-z][A-Za-z.]*)\s*/\s*(?P<b>[A-Za-z][A-Za-z.]*)\s*:?\s{2,}"
    r"(?P<x>[^/\s](?:[^/\s]| (?! ))*?|-) ?/ {0,4}(?P<y>[^/\s]+)"
)


def _old_pairs(line):
    m = _OLD_PAIR.search(line or "")
    if not m:
        return ""
    x, y = (v.strip(" _") for v in (m["x"], m["y"]))
    x, y = (v if v not in ("", "-") else "blank" for v in (x, y))
    return f"(read in pairs: {m['a']} = {x}; {m['b']} = {y})"


def _old_split_at(text):
    """`layout.split_at` before the width bound, kept to pin that a normal page splits exactly as it did."""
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
        rows = [
            f"{n:>2}   {a:<{pad}}{b}" for n, (a, b) in enumerate(zip(left, right), 1)
        ]
        out.append("\n".join(rows))
        # a footer with a long blank run (wide, but a normal page): read exactly as before
        out.append("\n".join([*rows, "Invented footer" + " " * 600 + "Page 1 of 3"]))
    out.append(
        "\n".join(
            f"Line {i} of an invented procedure: each node is read." for i in range(20)
        )
    )
    out.append("\n".join(f"{n:>2}   {a}" for n, a in enumerate(left * 2, 1)))
    mixed = [f"{n:>2}   {a:<50}{b}" for n, (a, b) in enumerate(zip(left, right), 1)]
    mixed[3] = (
        "    A line of invented prose that runs right across both halves of the form."
    )
    mixed[7] = " " * 60 + "Right only label  ___Z___"
    out.append("\n".join(mixed))
    return out


_LINES = [
    "Invented Size/Rating   12 / 34",
    "Main Inlet/Outlet  :  DN 50 / DN 80",
    "Body (cast) Material/Trim   steel / -",
    "Flow/Head   ___ / 40",
    "Invented A/B" + " " * 300 + "x / y",
    "no pair here at all",
    "Size/Rating 12 / 34",
    "Invented heading Mass/Volume     7 kg / 9 l  and more text",
    "   Q.Inventedname/ R        12/34/5678        ABC",
]


def test_a_normal_page_reads_byte_for_byte_as_before():
    for page in _layouts():
        assert not PP.abnormal(page)
        assert LY.split_at(page) == _old_split_at(page)
        assert PP._tidy(page) == "\n".join(
            ln.rstrip() for ln in page.splitlines()
        ).strip("\n")
        assert PP.bounded(page) is page
    assert (
        sum(LY.split_at(p) is not None for p in _layouts()) >= 4
    )  # the two-half layouts do split


def test_paired_fields_read_as_before_on_every_normal_line():
    for line in _LINES + [ln for p in _layouts() for ln in p.split("\n")]:
        assert LY.pairs(line) == _old_pairs(line)
    assert LY.pairs(_LINES[0]) == "(read in pairs: Size = 12; Rating = 34)"


def test_an_abnormal_page_is_bounded_hard():
    page = "Invented label" + " " * 300_000 + "Invented value"
    assert PP.abnormal(page)
    assert PP.bounded(page) == "Invented label" + " " * PP.HARD_RUN + "Invented value"
    wide = "\n".join(
        "w" + " " * 50 + "v" * 2000 for _ in range(3)
    )  # wider than MAX_WIDTH
    assert PP.abnormal(wide) and " " * (PP.HARD_RUN + 1) not in PP.bounded(wide)


def _within(seconds: float, code: str) -> None:
    """Run `code` in a child process; fail (never hang) when it takes longer than `seconds`."""
    try:
        done = subprocess.run(
            [sys.executable, "-c", textwrap.dedent(code)],
            cwd=BACKEND,
            capture_output=True,
            text=True,
            timeout=seconds,
        )
    except subprocess.TimeoutExpired:
        raise AssertionError(f"took longer than {seconds} s") from None
    assert done.returncode == 0, done.stderr[-2000:]


def test_a_line_a_million_blanks_wide_is_not_searched():
    _within(
        10,
        """
        from app.aim_review import layout as LY
        page = "\\n".join(f"Invented field {i}" + " " * 1_000_000 + f"Other value {i}" for i in range(20))
        assert LY.halves(page) is None
        """,
    )


def test_paired_fields_on_an_overlong_line_are_not_searched():
    _within(
        10,
        """
        from app.aim_review import layout as LY
        assert LY.pairs("Invented A/B" + " " * 500_000 + "x") == ""
        assert LY.pairs(" ".join(f"word{i}" for i in range(12_000))) == ""
        """,
    )


def test_a_60_mb_mostly_blank_page_loads_and_builds_its_block_fast():
    _within(
        20,
        """
        import time
        from app.aim_review import paper as PP
        from app.aim_review.paper import Paper
        from app.aim_review.steps import paper_block
        big = "\\n".join("Invented label " + " " * 6_000_000 + f"Invented value {i}" for i in range(10))
        t = time.perf_counter()
        text = PP._tidy(big)
        block = paper_block(Paper(paper_id="d", pages={1: text}))
        assert time.perf_counter() - t < 3.0, time.perf_counter() - t
        assert len(text) < 1_000 and "Invented value 9" in block
        """,
    )
