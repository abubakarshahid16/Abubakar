"""Every pattern of contract_checks and contract_code answers fast on layout spaces, and the label pattern matches as before
(invented text only)."""

from __future__ import annotations

import re
import time

import pytest

from app import contract_checks as CC
from app.aim_review import contract_code as K

SPACES = " " * 50_000 + "x"
MIXED = " \t" * 25_000 + "x"
INPUTS = {
    "spaces": SPACES,
    "mixed": MIXED,
    "word then spaces": "Schedule" + SPACES,
    "word then mixed": "Schedule" + MIXED,
    "word quote spaces": 'Schedule "' + SPACES,
}


def _patterns():
    for mod in (CC, K):
        for name, val in vars(mod).items():
            if isinstance(val, re.Pattern):
                yield f"{mod.__name__}.{name}", val


#: patterns that begin with a whitespace run and are only ever applied at ONE position (`.match(line, pos)` / `.fullmatch(slice)`):
#: a search over them would rescan the run from every start, so they are tested as used
POSITIONAL = ("._PERCENT_AFTER", "._BELONGS", "._GIVES")

OLD_LABEL = re.compile(
    r"(?i:\b(?P<word>"
    + "|".join(CC.LABEL_WORDS)
    + r")\b)\s*[\"'\u201c\u201d\u2018\u2019]?\s*"
    r"(?P<label>[IVXL]{1,6}|[A-Z]|\d{1,3})(?![A-Za-z0-9])"
)


@pytest.mark.parametrize(
    ("name", "rx"), list(_patterns()), ids=lambda v: v if isinstance(v, str) else ""
)
@pytest.mark.parametrize("which", list(INPUTS))
def test_every_pattern_answers_fast_on_layout_spaces(name, rx, which):
    text = INPUTS[which]
    t0 = time.perf_counter()
    rx.match(text)
    rx.fullmatch(text)
    if not name.endswith(POSITIONAL):
        rx.search(text)
    assert time.perf_counter() - t0 < 0.1, name


@pytest.mark.parametrize("which", list(INPUTS))
def test_labels_and_the_schedule_list_are_fast_on_layout_spaces(which):
    t0 = time.perf_counter()
    CC.labels(INPUTS[which])
    K._schedule_list({1: INPUTS[which]})
    assert time.perf_counter() - t0 < 0.1


HEADINGS = [
    "Schedule A", 'SCHEDULE "K"', "Schedule  B - Scope", "Appendix F", "Attachment VII", "Attachment III, to SCHEDULE W",
    "Exhibit I of this Annex 2", "Schedule\t\u201cC\u201d title", "schedule 12", "Schedule Z. Next", "Schedule", "Schedule  ",
    "Schedule 1234", "Annex IVX", "Schedule 'D' and Appendix 3 of Schedule D", "Enclosure x", "Schedules A and B",
    "ScheduleA", "Schedule \u2018Q\u2019", "no label here", "Schedule Aa", "Schedule\u00a0B",
]  # fmt: skip


@pytest.mark.parametrize("text", HEADINGS)
def test_the_label_pattern_matches_exactly_as_before(text):
    old = [
        (m.group("word"), m.group("label"), m.start(), m.end())
        for m in OLD_LABEL.finditer(text)
    ]
    new = [
        (m.group("word"), m.group("label"), m.start(), m.end())
        for m in CC._LABEL.finditer(text)
    ]
    assert old == new
