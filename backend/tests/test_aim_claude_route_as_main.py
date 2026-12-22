"""The local route's method fixes never change a CLAUDE review (lead-4, 26 Nov 2026): a fake-model review on the Claude route
sends exactly the prompts and reaches exactly the lines of main 475adb91. The record in tests/data/aim_review_main_475adb91.json
was made by main's own code: one review per kind on the method tests' invented paper, the whole-paper check on, every call's
step with the sha256 of its prompt and paper text, and every line. No network, no model."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app import aim_review
from app.aim_review import engine as E
from app.config import settings
from tests.test_aim_method_helpers import (
    BOOK_A,
    BOOK_B,
    PAPER,
    MemoryStore,
    open_aim_db,
)

MAIN = json.loads(
    (Path(__file__).parent / "data" / "aim_review_main_475adb91.json").read_text(
        encoding="utf-8"
    )
)
LINE_KEYS = (
    "item_id",
    "label",
    "shown_label",
    "comment",
    "code_note",
    "field",
    "page",
    "quote",
    "ask",
    "deferred",
    "source",
)


def _sha(s) -> str:
    return hashlib.sha256(str(s or "").encode()).hexdigest()[:16]


@pytest.mark.parametrize("kind", sorted(MAIN))
def test_a_claude_route_review_sends_and_decides_exactly_as_main(
    tmp_path, monkeypatch, kind
):
    monkeypatch.setattr(settings, "aim_answered_check_enabled", True)
    monkeypatch.setattr(settings, "aim_discipline_reviewers_enabled", False)
    # A10/A4/A5 (7 Dec 2026) only ADD notes and engineer questions; test_a10_numeric_checks proves every main line keeps its label
    monkeypatch.setattr(settings, "aim_numeric_checks_enabled", False)
    # the location ask of S1 (#2280) rides the scope mark's own way back: off, S1's request is main's byte for byte
    monkeypatch.setattr(settings, "aim_book_scope_mark_enabled", False)
    # the contract-drafting checks (16 Dec 2026) change the CONTRACT checklist only, by design; off, it is main's byte for byte
    monkeypatch.setattr(settings, "aim_contract_drafting_enabled", False)
    conn = next(open_aim_db(tmp_path, monkeypatch))
    # an entry may name its own kind and subject: `other_with_a_group_word` is a paper the AI calls "other" whose subject names a
    # document group (update 12, review B1: the family routing must not change a Claude review while its switch is off)
    entry = MAIN[kind]
    model = E.FakeModel(
        kind=entry.get("kind", kind),
        subject_key=entry.get("subject_key", f"test_{kind}"),
    )
    r = aim_review.run(conn, run_id=f"run_{kind}", paper_id=PAPER, allowed_books=frozenset({BOOK_A, BOOK_B}),
                       store=MemoryStore(), max_usd=5.0, model=model)  # fmt: skip
    calls = [{"step": a["step"], "prompt": _sha(a["prompt"]), "paper": _sha(a["cached_text"]), "carries": sorted(a["carries"])}
             for a in model.asked]  # fmt: skip
    lines = json.loads(
        json.dumps([{k: ln.get(k) for k in LINE_KEYS} for ln in r.lines], default=str)
    )
    assert (
        calls == MAIN[kind]["calls"]
        and lines == MAIN[kind]["lines"]
        and r.status == MAIN[kind]["status"]
    )
    if (
        "checklist_key" in entry
    ):  # the saved checklist a review reuses is the same one main used
        assert r.checklist_key == entry["checklist_key"]
