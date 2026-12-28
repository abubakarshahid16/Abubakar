"""THE WARNINGS OF A NOTE STAY IN SIGHT (review of 28 Dec 2026). The page folds the readings of a point to decide and keeps the app's own warnings
beside the question. It knows them by their words, so the words here and on the page must be the same."""

import re
from pathlib import Path

from app import technical_query_chooser as C
from app import technical_query_second_reader as R

PAGE = (Path(__file__).resolve().parents[2] / "frontend/src/views/TechnicalQueryLetter.tsx").read_text("utf-8")
POINT = {"proven": False, "about": "decision", "effect": "unsafe", "asks": "more", "scoped": False, "removed": False, "question": "Q", "letter": "L", "better": "B", "why": "W"}


def _after_the_fields(note: str) -> list[str]:
    tail = note.split("Why: W.", 1)[1]
    return [x.strip() for x in re.split(r"(?<=\.)\s+(?=[A-Z])", tail) if x.strip()]


def test_every_warning_the_server_adds_is_known_to_the_page():
    told = [R.SAFETY, R.LESS, R.NEARER, R.OTHER, R.COST, R.WRITTEN_AGAIN, C.LESS, C.STRICTER, R.IN_DOUBT.split(" Look for")[0]]
    for change in ({}, {"proven": True}, {"proven": True, "removed": True, "asks": "less", "effect": "wrong"}):
        found = _after_the_fields(R.said({**POINT, **change}))
        assert found, change
        told += found
    missing = [t.strip() for t in told if f'"{t.strip()}"' not in PAGE]
    assert not missing
    assert R.NOT_THERE.strip() in PAGE


def test_every_label_of_a_note_is_known_to_the_page():
    labels = set(re.findall(r"(?<=[.?] )([A-Z][a-z]+(?: [a-z]+){0,3}): ", " ".join([R.CHANGED, R.NEW, R.said(POINT), C.CHOSEN, C.OPEN, C.AGREED, "x." + R.NOW]))) - {"Question"}
    known = re.search(r"PARTS = /.*?\(\?:(.*?)\): ", PAGE).group(1).split("|")
    assert labels and labels <= set(known), labels - set(known)
