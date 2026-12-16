"""TQ / CFC clean letters, polished (independent score of seven real clean letters, 16 Dec 2026: 0 sendable as written). Five general
defects, each fixed generally and pinned here with invented text only (no model, no network):

  1. no source mark of ANY form is left in the letter ("[S1, S3]", "(S1)", a mark with a quote mark inside its quote, an open mark);
  2. no process line or note is left in it ("Numbers compared" in any form or inside a paragraph, a parenthesis naming the passages
     searched or the library): they go to the team's evidence panel;
  3. taking labels out never leaves a lower-case start or a broken sentence (an invariant over many shapes);
  4. a correct, sourced sentence is not held: a false-quote label stands after the sentence whose quote failed (not the line's last
     one), a contractor's words quoted in a sentence that cites nothing are checked against the query, a label after a full stop
     labels the sentence before it, and a part's evidence note never marks a cited sentence; an unsourced claim is still held;
  5. an earlier COMPANY reply reaches a related item: another query's returned reply form is an earlier reply for every caller, and a
     request of several items is matched item by item.
"""

from __future__ import annotations

import json
import re
import time

import pytest

from app import technical_query_auto as auto
from app import technical_query_letter as L

QUOTE = "clear height of not less than 3650 mm above finished floor"
CITES = [{"label": "S1", "evidence_id": "e1", "document_id": "d1", "page": 4, "exact_quote": QUOTE},
         {"label": "S2", "evidence_id": "e2", "document_id": "d2", "page": 9, "exact_quote": "invented verify all data"},
         {"label": "S3", "evidence_id": "e3", "document_id": "d3", "page": 2, "exact_quote": "invented pump rating"}]  # fmt: skip
EVIDENCE = [{"id": "e1", "document_id": "d1", "authority": "contract_requirement", "source_name": "Invented Schedule Q.pdf"},
            {"id": "e2", "document_id": "d2", "authority": "engineering_standard", "source_name": "INV-STD-1"},
            {"id": "e3", "document_id": "d3", "authority": "engineering_standard", "source_name": "INV-STD-3"}]  # fmt: skip


def _draft(answer: str) -> dict:
    return {"answer": answer, "model": "claude (through MCP) invented-app-model", "system": True, "citations_json": json.dumps(CITES),
            "unresolved_json": "[]", "assumptions_json": "[]", "id": "d1", "version": 1}  # fmt: skip


def _sentences(out: dict) -> list[str]:
    return [p["t"] for line in out["lines"] for p in line if p["n"] is not None]


# ------------------------------------------------------------------ 1. no source mark of any form


@pytest.mark.parametrize("mark", ["[S1, S3]", "[S1-S3]", "[S1; S3]", "[S1 and S3]", "[S1, p. 4]", "[S1 p4]", "(S1)", "(S1, S3)",
                                  "(see S1)", "(S1, p. 4)", "[ S1 ]"])  # fmt: skip
def test_every_form_of_source_mark_leaves_the_letter_and_stays_in_the_evidence(mark):
    out = L.split(_draft(f"The invented pump is rated 16 barg {mark}. The seal is double."), EVIDENCE)
    assert not re.search(r"[\[(][ \t]*(?:see[ \t]+)?S\d", out["text"]), out["text"]
    assert "The invented pump is rated 16 barg." in out["text"]
    entry = next(e for e in out["evidence"] if "16 barg" in e["sentence"])
    assert entry["sources"] and entry["sources"][0]["label"] == "S1"


def test_a_mark_whose_quote_holds_a_quote_mark_or_is_left_open_leaves_no_raw_text():
    nested = 'Clause 7.2 requires [S1 "a clear height of "not less than" 3650 mm"]. The door is wide.'
    out = L.split(_draft(nested), EVIDENCE)
    assert "[S1" not in out["text"] and "Clause 7.2 requires" in out["text"]  # its words kept in quotation marks (part of the sentence)
    assert "“a clear height of not less than 3650 mm”" in out["text"]
    opened = 'The door is wide. Clause 7.2 requires the height [S1 "clear height of not less than'
    out = L.split(_draft(opened), EVIDENCE)
    assert "[S1" not in out["text"] and "The door is wide." in out["text"]


def test_a_mark_standing_as_the_subject_reads_as_its_documents_name():
    out = L.split(_draft("[S1] requires a clear height of 3,650 mm."), EVIDENCE)
    assert out["text"] == "Invented Schedule Q requires a clear height of 3,650 mm."
    # no name held for the source: the mark goes and the sentence still starts with a capital
    out = L.split(_draft("[S9] requires a clear height of 3,650 mm."), EVIDENCE)
    assert out["text"] == "Requires a clear height of 3,650 mm."


# ------------------------------------------------------------------ 2. no process line or note


@pytest.mark.parametrize("line", [
    "Numbers compared: 3200 mm (drawing) against 3650 mm (required); difference 450 mm. (difference worked out by code)",
    "1. Numbers compared: 3200 mm (drawing) against 3650 mm (required); difference 450 mm.",
    "**Numbers compared**: 3200 mm (drawing) against 3650 mm (required); difference 450 mm.",
    "- Numbers compared - 3200 mm (drawing) against 3650 mm (required); difference 450 mm.",
])  # fmt: skip
def test_a_numbers_line_in_any_form_goes_to_the_panel(line):
    out = L.split(_draft(f"The invented room is low.\n{line}"), EVIDENCE)
    assert "Numbers compared" not in out["text"] and "3200 mm" not in out["text"]
    assert any(not e["in_letter"] and "Numbers compared" in e["sentence"] for e in out["evidence"])


def test_a_numbers_comparison_inside_a_paragraph_goes_to_the_panel_with_its_label():
    answer = ("The drawing shows 3,200 mm. Numbers compared: 3200 mm (drawing) against 3650 mm (required); difference 400 mm. "
              "(difference does not match: code gets 450 mm - to be checked)")  # fmt: skip
    out = L.split(_draft(answer), EVIDENCE)
    assert out["text"] == "The drawing shows 3,200 mm."
    code = next(e for e in out["evidence"] if not e["in_letter"])
    assert code["flag"] and any("does not match" in c for c in code["checks"])


def test_a_parenthesis_naming_the_passages_searched_leaves_the_letter_and_is_kept_beside_it_without_holding():
    answer = "The invented vendor data is not held (searched: the 24 passages given and the project library). The door is wide."
    out = L.split(_draft(answer), EVIDENCE)
    assert out["text"] == "The invented vendor data is not held. The door is wide."
    entry = next(e for e in out["evidence"] if "vendor data" in e["sentence"])
    assert any("24 passages given" in c for c in entry["checks"]) and not entry["flag"]
    # an engineering parenthesis is the AI's own words: kept
    kept = L.split(_draft("The flow passage (minimum 50 mm) stays clear."), EVIDENCE)
    assert kept["text"] == "The flow passage (minimum 50 mm) stays clear."


# ------------------------------------------------------------------ 3. whole sentences, capitalised: an invariant over many shapes

LABEL = "(no source given for this - to be checked)"
SHAPES = [
    f"{LABEL} the drawing shows 3,200 mm.",  # label at the start
    f"The drawing shows 3,200 mm {LABEL}, which is below the required height.",  # in the middle
    f"The drawing shows 3,200 mm {LABEL}.",  # before the full stop
    f"The drawing shows 3,200 mm. {LABEL}",  # after the full stop
    f"The drawing (3,200 mm {LABEL}) is below the height.",  # inside a parenthesis
    f"The drawing shows 3,200 mm [S1] {LABEL}.",  # next to a mark
    f"The drawing shows 3,200 mm {LABEL} [S1].",  # before a mark
    "AI recommendation, to be checked: the contractor shall revise the layout.",
    "1. AI recommendation, to be checked: the contractor shall revise the layout.",
    "**AI recommendation, to be checked:** the contractor shall revise the layout.",
    "**AI recommendation**: the contractor shall revise the layout.",
    "AI recommendation (to be checked) - the contractor shall revise the layout.",
    "The contractor shall revise the layout - to be checked.",
    "The invented value is 16 barg, needs confirmation.",
    "Per [S1], the clear height is 3,650 mm.",
    "According to [S1], the clear height is 3,650 mm.",
    "[S1] the clear height is 3,650 mm.",
    "As stated in [S1], the clear height is 3,650 mm.",
    f"The height is 3,650 mm [S1]. {LABEL} The door is wide.",
    "- (quote not in the source - to be checked) the seal is a double seal.",
]
_BROKEN = re.compile(r",[ \t]*[,.;]|[ \t][.,;:]|\([ \t]*\)|\[[ \t]*\]|\*\*[ \t]*\*\*|^[ \t]*[,;:]|[ \t]{2,}|\b(?:and|or)[.!?]$")


@pytest.mark.parametrize("answer", SHAPES)
def test_taking_labels_out_leaves_whole_sentences_that_start_with_a_capital(answer):
    out = L.split(_draft(answer), EVIDENCE)
    for word in ("to be checked", "needs confirmation", "AI recommendation", "[S1", "(S1"):
        assert word not in out["text"], (word, out["text"])
    for sentence in _sentences(out):
        body = re.sub(r"^[ \t]*(?:[-*•][ \t]+|\d{1,3}[.)][ \t]+)?[*_\"“(]*", "", sentence)
        assert body[:1].isupper() or body[:1].isdigit(), (sentence, answer)
        assert not _BROKEN.search(sentence.strip()), (sentence, answer)
    # the AI's own words are all still there
    words = re.sub(r"\(no source[^)]*\)|\(quote not[^)]*\)|AI recommendation|to be checked|needs confirmation|\[S1\]|[*:,.()\-]", " ",
                   answer)  # fmt: skip
    for word in words.split():
        if word.lower() not in {"per", "according", "to", "as", "stated", "in", "1"}:
            assert word.lower() in out["text"].lower(), (word, out["text"])


def test_a_label_after_a_full_stop_labels_the_sentence_before_it_never_the_next_and_is_never_lost():
    out = L.split(_draft(f"The height is 3,650 mm [S1]. The drawing shows 3,200 mm. {LABEL} The door is wide."), EVIDENCE)
    by = {e["sentence"]: e for e in out["evidence"]}
    assert by["The drawing shows 3,200 mm."]["flag"] and LABEL in by["The drawing shows 3,200 mm."]["checks"]
    assert not by["The door is wide."]["flag"] and not by["The height is 3,650 mm."]["flag"]


def test_an_ai_word_in_lower_case_first_is_left_as_written():
    out = L.split(_draft("e.g. the invented pump runs at 1,450 rpm."), EVIDENCE)
    assert out["text"].startswith("e.g. the invented pump")


# ------------------------------------------------------------------ 4. a sourced sentence is not held; an unsourced one still is


def test_a_false_quote_label_stands_after_its_own_sentence_not_the_lines_last():
    sources = {1: QUOTE, 2: "invented verify all data before design"}
    line = ('The contract requires a “clear height of not less than 3650 mm” [S1]. The contractor shall “verify all invented '
            'drawings twice” [S2]. The contractor shall verify all data [S2].')  # fmt: skip
    labelled, counts = auto.label_false_quotes(line, sources)
    assert counts["found"] == 1 and counts["not_found"] == 1
    assert labelled == line.replace("twice” [S2].", f"twice” [S2]. {auto.QUOTE_LABEL}")
    out = L.split(_draft(labelled), EVIDENCE)
    flagged = [e["sentence"] for e in out["evidence"] if e["flag"]]
    assert flagged == ["The contractor shall “verify all invented drawings twice”."]


def test_the_contractors_own_words_quoted_in_a_sentence_that_cites_nothing_are_checked_against_the_query():
    asked = "Please confirm the invented reduced free height of 3200 mm is acceptable"
    sources = {1: QUOTE}
    line = 'The contractor asks whether “the invented reduced free height of 3200 mm is acceptable”. The height is 3,650 mm [S1].'
    assert auto.unsupported_quotes(line, sources, asked) == 0
    # credited to a source that does not hold them: still a false quote (unchanged)
    assert auto.unsupported_quotes('The contract states “the invented reduced free height of 3200 mm is acceptable” [S1].',
                                   sources, asked) == 1  # fmt: skip
    # a quote in a sentence that cites nothing, found nowhere: still false
    assert auto.unsupported_quotes("The vendor says “an invented phrase nobody wrote”. The height is 3,650 mm [S1].", sources, asked) == 1


def test_a_part_note_marks_the_statements_it_counts_and_never_a_cited_one():
    answer = (f'1. The invented pump is rated 16 barg [S1 "{QUOTE}"]. The seal is a double seal. The flow is 40 m3/h.\n'
              "(Evidence for this part: unverified, needs confirmation. Its quotes were found in their sources; 1 statements in it have "
              "no source of their own - to be checked)")  # fmt: skip
    out = L.split(_draft(answer), EVIDENCE)
    by = {e["sentence"]: e for e in out["evidence"]}
    assert by["The flow is 40 m3/h."]["flag"]  # the unsourced figure: still held
    assert not by["The seal is a double seal."]["flag"]  # states nothing a source must back: the note did not count it
    assert not next(e for e in out["evidence"] if "16 barg" in e["sentence"])["flag"]


# ------------------------------------------------------------------ the app's answer, end to end


def test_an_app_style_answer_with_these_forms_becomes_a_clean_letter():
    from app import technical_query_numbers as numbers
    from app import technical_query_reply_format as fmt

    app = ("I have drafted the reply.\n\n```json\n" + json.dumps({
        "evaluation": ["AI recommendation, to be checked: the invented room height is not accepted [S1, S3]. Numbers compared: 3200 mm "
                       "(drawing) against 3650 mm (required); difference 450 mm.",
                       "The vendor data is not held (searched: the passages given and the library)."],
        "resolution": ["Per [S2], the contractor shall verify the data and resubmit."], "next_step": None,
        "basis": ["Clause 7.2 of Schedule Q (S1)."], "position": None}) + "\n```\nTell me if you want changes.")  # fmt: skip
    stored, _ = numbers.check(fmt.assemble(app))
    out = L.split(_draft(stored), EVIDENCE)
    text = out["text"]
    for word in ("[S", "(S1", "Numbers compared", "AI recommendation", "searched", "library", "I have drafted", "Tell me"):
        assert word not in text, (word, text)
    assert "The invented room height is not accepted." in text and "The contractor shall verify the data and resubmit." in text


# ------------------------------------------------------------------ REVIEW.md: new patterns read once on any run of spaces


def test_the_new_patterns_read_once_on_50000_spaces():
    spaces = " " * 50_000
    started = time.perf_counter()
    for pattern in (L._RECOMMENDATION, L._NUMBERS_LINE, L._BARE_LABEL, L._PROCESS, L._OTHER_MARK, L._PAREN_MARK, L._MARK_QUOTE,
                    L._SUBJECT_MARK, L._LEAD_COMMA, L._FIRST_WORD, L._LEADING_LABEL):  # fmt: skip
        for text in (spaces + "x", "(" + spaces + "x", "[S1" + spaces + "x", "- " + spaces + "x", '"' + spaces + "x"):
            pattern.search(text)
    L.split(_draft(spaces + "x" + spaces + "[S1, S2" + spaces), EVIDENCE)
    auto.label_false_quotes('"' + spaces + 'x" [S1]' + spaces + ". y", {1: "x"})
    assert time.perf_counter() - started < 3.0
