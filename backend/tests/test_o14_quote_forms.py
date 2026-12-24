"""Every quote form a chat answer may write is read by the server's quote check exactly as the screen reads it (found by the
independent goal-2 check on live, 16 Dec 2026: a quoted sentence followed by a bracketed source number lost its words on the
screen and its section was labelled unverified although the words were on the page). Invented passages only.

  Q1 the shared fixture (also read by Markdown.quoteForms.test.tsx) gives the same source number and quote on the server;
  Q2 `"words" [S1]` is checked as the quote it is: found on the page -> kept, words shown, no label; not on the page -> still
     unverified (the check is not weakened);
  Q3 the lifting is linear on 50,000 spaces and 50,000 quote marks.
"""

from __future__ import annotations

import json
import pathlib
import time

from app import answer
from tests.test_w19_p9_3_evidence_labels import check

FIXTURE = json.loads((pathlib.Path(__file__).parent / "fixtures" / "quote_citation_forms.json").read_text(encoding="utf-8"))
P = [
    {"text": "General notes. The set pressure of 10 bar applies to every relief valve of the skid.",
     "document_id": "doc-zq-9", "page_start": 1, "page_end": 1},
    {"text": "The skid is set pressure of 10 bar for the relief valve.", "document_id": "doc-zq-9", "page_start": 2, "page_end": 2},
]  # fmt: skip


def test_q1_server_reads_every_fixture_form_like_the_screen():
    for f in FIXTURE["forms"]:
        text = answer.lift_quote_before_marker(f["text"])
        cites = list(answer._QUOTED_CITATION.finditer(text))
        assert [int(m.group(1)) for m in cites] == f["n"], f["text"]
        assert (cites[0].group(2) or None) == f["quote"], f["text"]


def test_q2_a_quote_before_the_marker_is_checked_and_kept_when_found():
    clean = check('The relief valve is "set pressure of 10 bar" [S2].', P)[0]
    assert "set pressure of 10 bar" in clean and "[S2]" in clean
    clean_curly = check("The relief valve has “set pressure of 10 bar.” [S2]", P)[0]
    assert "set pressure of 10 bar" in clean_curly and "[S2]" in clean_curly


def test_q2_a_quote_not_on_the_page_is_still_not_verified():
    clean, _v, claims, *_rest = check('The relief valve is "set pressure of 99 bar" [S2].', P)
    assert claims == [] and "[S2]" not in clean


def test_q3_linear_on_long_runs():
    for blob in (" " * 50000 + "x", '"' * 50000 + " [S1]", "“ " * 25000 + "[S1]"):
        t = time.perf_counter()
        answer.lift_quote_before_marker(blob)
        assert time.perf_counter() - t < 2


def test_q4_citation_patterns_are_fast_on_long_runs():
    blobs = ("[S1" + " " * 50000 + "x", "[S1" + " " * 50000 + '"' + "a" * 50000, " " * 50000 + "x", '[S1 "' + "a" * 50000)
    for blob in blobs:
        for run in (lambda b: answer._QUOTED_CITATION.search(b), answer.lift_quote_before_marker,
                    lambda b: answer._ONLY_CITATIONS.match(b), lambda b: answer._ONLY_CITATIONS_PUNCT.match(b)):
            t = time.process_time()
            run(blob)
            assert time.process_time() - t < 0.05


def test_q5_a_quote_across_a_sentence_break_is_lifted_whole_or_not_at_all():
    text = 'It says "Apply two coats. Then cure for a day" [S1].'
    assert answer.lift_quote_before_marker(text) == text  # never a quote cut at the full stop
    assert answer.lift_quote_before_marker('It says "Apply two coats then cure" [S1].').count('[S1 "Apply two coats then cure"]') == 1
