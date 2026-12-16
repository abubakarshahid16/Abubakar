"""The reply checks and the reference-numeral strip answer fast on long runs, and match exactly as before (invented text only).

Found 16 Dec 2026 (TQ draft speed work): `split_advice`, `_points`, `unsourced_conclusions` and `drop_cost_standin` took 2 to 4 s
on 50,000 spaces (two whitespace runs side by side, and a search that rescanned a run from each of its characters), and
`synthesis._REFERENCE_NUMERAL` took time growing with the cube of a long "1.1.1..." run (its file-name branch ran two free runs over
the same characters). REVIEW.md: every pattern is timed on 50,000 spaces + "x"; here also on 5,000 "1.".
"""

from __future__ import annotations

import random
import re
import time

import pytest

from app import citations as C
from app import synthesis as S
from app import technical_query_reply_checks as RC

SPACES = " " * 50_000 + "x"
INPUTS = {
    "spaces": SPACES,
    "mixed": " \t" * 25_000 + "x",
    "newlines": "\n" * 50_000 + "x",
    "stars": "*" * 50_000,
    "dashes": "- " * 25_000 + "x",
    "digit dots": "1." * 5_000,
    "digit dots and a file": "1." * 5_000 + " a.pdf",
    "word then spaces": "Section" + SPACES,
    "document then spaces": "document" + SPACES,
    "yes then spaces": "yes." + SPACES,
    "see then spaces": "see" + SPACES,
}

#: The patterns as they were before 16 Dec 2026: the new ones must find exactly what these found.
OLD = {
    "_ADVICE_HEAD": re.compile(
        r"^\s*(?:[-*•]\s*)?(?:\*\*)?\s*(?:what\s+i(?:['’]d|\s+would)\s+do|my\s+(?:advice|recommendation|suggestion))\b",  # noqa: RUF001
        re.IGNORECASE),
    "_ITEM_START": re.compile(r"^\s*(?:[-*•]\s*)?(?:\*\*)?\s*(?:\d{1,2}[.)]|(?:items?|requests?)\s+\d)", re.IGNORECASE),
    "_BULLET": re.compile(r"^\s*[-*•]\s+"),
    "_COST_STANDIN": re.compile(r"\s*\**COMPANY to confirm the cost and schedule position\.?\**", re.IGNORECASE),
    "_LINE_MARKER": re.compile(r"^\s*(?:[-*•]\s+)?(?:\*\*)?\s*(?:\d{1,2}[.)]\s+)?"),
    "_BARE": re.compile(
        r"^\s*(?:[-*•]\s*)?(?:\*\*)?\s*(?:\d{1,2}[.)]\s*)?(?:\*\*)?\s*(?:yes|no|partly)\s*[.!]?\s*(?:\*\*)?\s*$", re.IGNORECASE),
    "_SOURCE_LEAD": re.compile(r"^\s*(?:\(?\s*(?:see|source|sources|ref(?:erence)?)\s*:?\s*)?\[S\d+", re.IGNORECASE),
    "_BARE_THEN_NOT_FOUND": re.compile(
        r"^\s*(?:[-*•]\s*)?(?:\*\*)?\s*(?:\d{1,2}[.)]\s*)?(?:\*\*)?\s*(?:yes|no)\s*[.!]\s*(?:\*\*)?\s*.{0,40}?"
        r"\b(?:do(?:es)?\s+not\s+(?:contain|state|mention|include|specify)|not\s+found|no\s+information|not\s+(?:stated|mentioned))\b",
        re.IGNORECASE),
}
OLD_HALF_CITATION = re.compile(r"\s*\[S?\d*$")
OLD_FILE_BRANCH = r"\b[\w.-]*\d[\w.-]*\.(?:pdf|docx?|xlsx?|pptx?|txt|csv|md|dwg)\b"
#: the old reference pattern: the new one with its free whitespace runs and its old file-name branch back
OLD_REFERENCE = re.compile(
    S._REFERENCE_NUMERAL.pattern.replace(S._FILE_NAME_BRANCH, OLD_FILE_BRANCH).replace(r"\s*+", r"\s*").replace(r"\s++", r"\s+"),
    S._REFERENCE_NUMERAL.flags,
)

PIECES = [" ", "  ", "\t", "\n", "\n\n", "-", "*", "**", "***", "•", "1.", "2)", "12", "3.5", "6.1.2", "#", "_", ".", ":", "(", "[S1]",
          "[S12", "[S", "see", "Source", "sources", "ref", "reference", "item", "Requests", "yes", "No", "partly", "!", "What I'd do",
          "what i would do", "My advice", "my recommendation", "COMPANY to confirm the cost and schedule position",
          "company to CONFIRM the cost and schedule position.", "COMPANY", "confirms", "not found", "does not state", "doc17.pdf", "doc",
          "Document", "docs.", "file-2a.PDF", "x1.pdf.txt", "report.pdf-2", "Section", "clauses", "cl.", "Part", "annex", "appendices",
          "§", "Table", "figs.", "rev.", "Version", "page", "pp.", "source", "S3", "to", "and", "&", "–", "—", "mm", "bar", "kPa", "%",  # noqa: RUF001
          "°", "ppm", "layers", "x", "A", "abc", "ab_c", "٣", "²", " "]  # noqa: RUF001 - real dashes and a no-break space are part of the grammar


def invented_texts(n: int, seed: int) -> list[str]:
    rng = random.Random(seed)
    return ["".join(rng.choice(PIECES) + rng.choice(("", " ", "")) for _ in range(rng.randint(1, 30))) for _ in range(n)]


TEXTS = [
    *invented_texts(3000, 2026),
    "1. Yes. The document does not state it.", "  - **2) No.**  ", "See [S2] for the table.", "(source: [S1] page 4)",
    "**What I'd do:** ask for a test.", "Reply.\n\n  **COMPANY to confirm the cost and schedule position.**\n", "x * **COMPANY to "
    "confirm the cost and schedule position", "Section 4 requires 50 mm; clause 6.1 mm; Part 6 bar; pages 183-185 and 190",
    "see doc17.pdf and x1.pdf.txt, report.pdf-2, file_v2.DOCX", "an answer cut at [S", "an answer cut at  [S1",
]


def _same(old: re.Pattern, new: re.Pattern, text: str) -> bool:
    def span(m):
        return m and m.span()
    return (span(old.match(text)) == span(new.match(text)) and span(old.search(text)) == span(new.search(text))
            and old.sub("|", text) == new.sub("|", text))


@pytest.mark.parametrize("name", list(OLD))
def test_reply_check_patterns_match_as_before(name):
    new = getattr(RC, name)
    assert [t for t in TEXTS if not _same(OLD[name], new, t)] == []


def test_half_citation_and_reference_numerals_match_as_before():
    assert [t for t in TEXTS if not _same(OLD_HALF_CITATION, C._HALF_CITATION, t)] == []
    assert [t for t in TEXTS if not _same(OLD_REFERENCE, S._REFERENCE_NUMERAL, t)] == []
    # the pattern without the file-name branch, used on a text with no file extension, finds the same as the whole one there
    plain = [t for t in TEXTS if not S._FILE_EXTENSION.search(t)]
    assert plain and [t for t in plain if not _same(S._REFERENCE_NUMERAL, S._REFERENCE_NUMERAL_NO_FILE, t)] == []
    # "doc17" is read by the document branch first (as before), "x1.pdf" by the file-name branch, the clause by its own
    assert S.strip_reference_numerals("see doc17.pdf, x1.pdf, Section 4 and 50 mm") == "see  .pdf,  ,   and 50 mm"


#: The bound for one use on one long run. The old patterns took 2 to 13 s and more; the new ones about 0.06 s at worst on this Mac
#: (about 0.11 s on a GitHub runner), so the bound leaves room for a slow machine and still fails every old pattern.
BOUND = 0.5


def _fastest(use, text) -> float:
    """The fastest of up to 3 runs (one is enough when it is within BOUND): a busy machine's one slow run is not a slow pattern."""
    best = float("inf")
    for _ in range(3):
        t0 = time.perf_counter()
        use(text)
        best = min(best, time.perf_counter() - t0)
        if best < BOUND:
            break
    return best


def _patterns():
    for mod in (RC, C):
        for name, val in vars(mod).items():
            if isinstance(val, re.Pattern):
                yield f"{mod.__name__}.{name}", val
    for name in ("_REFERENCE_NUMERAL", "_REFERENCE_NUMERAL_NO_FILE", "_FILE_EXTENSION", "_STANDARD_IDENTIFIER"):
        yield f"synthesis.{name}", getattr(S, name)


@pytest.mark.parametrize(("name", "rx"), list(_patterns()), ids=lambda v: v if isinstance(v, str) else "")
@pytest.mark.parametrize("which", list(INPUTS))
def test_every_pattern_answers_fast_on_long_runs(name, rx, which):
    text = INPUTS[which]
    for use in (rx.match, rx.search, lambda t: rx.sub(" ", t)):  # each use on its own
        assert _fastest(use, text) < BOUND, name


CHECKS = {
    "split_advice": RC.split_advice, "_points": RC._points, "unsourced_conclusions": RC.unsourced_conclusions,
    "drop_cost_standin": RC.drop_cost_standin, "bare_answer": RC.bare_answer, "unsourced_positions": RC.unsourced_positions,
    "strip_reference_numerals": S.strip_reference_numerals, "span_numbers": S.span_numbers, "claimed_numbers": S.claimed_numbers,
    "strip_half_citation": C.strip_half_citation,
}


@pytest.mark.parametrize("check", list(CHECKS))
@pytest.mark.parametrize("which", list(INPUTS))
def test_each_check_answers_fast_on_long_runs(check, which):
    assert _fastest(CHECKS[check], INPUTS[which]) < BOUND, check


#: #2310 review A: the letter's quote-cut check, on one 50,000-letter word, a run of 50,000 full stops and 50,000 spaces (33 s and
#: 7.8 s before the patterns were anchored and the quote capped).
QUOTE_INPUTS = {
    "one long word": "a" * 50_000 + ". x",
    "full stops": "one two three four five six seven eight nine ten" + "." * 50_000 + "x",
    "spaces": SPACES,
}


@pytest.mark.parametrize("which", list(QUOTE_INPUTS))
def test_the_quote_cut_check_answers_fast_on_long_runs(which):
    from app import technical_query_letter as L

    text = QUOTE_INPUTS[which]
    assert _fastest(lambda t: L.quote_cut_short(t, None), text) < BOUND
    assert _fastest(lambda t: L.quote_cut_short(t, t), text) < BOUND
    assert _fastest(lambda t: L.quote_cut_short("the invented words of", t), text) < BOUND
    assert _fastest(L.item_heading, text) < BOUND
    assert _fastest(L.heading_accepts, text) < BOUND
