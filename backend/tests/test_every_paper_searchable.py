"""Papers of the live library that could not be found by what they say (25 Dec 2026): one piece a token too long could refuse a whole paper, and
one-sheet drawings were set aside as a book's front matter. All text here is invented."""

from __future__ import annotations

import random

import pytest

from app import chunker
from app.chunker import Block, classify_document_pages, count_tokens, split_oversized

LIMIT = chunker.settings.chunk_max_tokens
RIGHTS = "THIS DRAWING IS NOT TO BE USED FOR CONSTRUCTION UNTIL CERTIFIED\nCOPYRIGHT © INVENTED COMPANY. ALL RIGHTS RESERVED.\n"
DRAWING = (
    "\n".join(f"{n} STEEL PLATE {n} MM THICK, HOT DIP GALVANIZED, WELDED ALL AROUND TO THE POST" for n in range(1, 13)) + "\n" + RIGHTS
)


@pytest.mark.parametrize("seed", range(12))
def test_no_piece_is_over_the_limit_and_nothing_falls_between_two(seed):
    """Odd characters: read back from its tokens, a window of 480 is often 481 or more."""
    rnd = random.Random(seed)
    words = ["±0.5", "≤", "°C", "½", "x²", "(a)", "2.1.3", "steel", "—", "μm", "ZZ-0001", "N/A", "…"]
    text = " ".join(f"{rnd.choice(words)} w{n}" for n in range(500))
    pieces = split_oversized(text, 1, 1, None, "prose")
    assert len(pieces) > 1 and all(p.tokens == count_tokens(p.text) <= LIMIT for p in pieces)
    said = " ".join(p.text for p in pieces).split()
    assert {f"w{n}" for n in range(500)} <= set(said)


def test_a_run_without_a_space_is_cut_too():
    text = "ab" * 3000
    pieces = chunker._enforce_ceiling([Block("prose", text, 1, 1, None, count_tokens(text))])
    assert len(pieces) > 1 and all(p.tokens <= LIMIT for p in pieces)


@pytest.mark.parametrize("sheets", [1, 2])
def test_a_drawing_with_a_rights_line_is_read(sheets):
    pages = [(n, f"SHEET {n}\n{DRAWING}") for n in range(1, sheets + 1)]
    assert set(classify_document_pages(pages, sheets).values()) == {"prose"}


def test_a_book_keeps_its_credits_page_apart():
    body = "4.1 General\nThe fabricator shall clean every plate before it is welded and shall record the result of the check.\n" * 6
    kinds = classify_document_pages([(1, DRAWING), (2, body)], 2)
    assert kinds == {1: "frontmatter", 2: "prose"}


def test_a_paper_of_contents_only_stays_a_contents_page():
    toc = "\n".join(f"{n}.1 Invented clause about welding {'.' * 20} {n + 3}" for n in range(1, 20))
    pages = [(1, toc), (2, toc)]
    assert "prose" not in classify_document_pages(pages, 40).values()
