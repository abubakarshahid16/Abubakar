"""TQ / CFC clean letters, polished (independent score of seven real clean letters, 16 Dec 2026: 0 sendable as written). Five general
defects, each fixed generally and pinned here with invented text only (no model, no network):

  1. no source mark of ANY form is left in the letter ("[S1, S3]", "(S1)", a mark with a quote mark inside its quote, an open mark);
     a mark the quote check never read as one HOLDS its sentence and its quote is never shown or counted as checked (review A of
     #2303, B1); "(S355)", "zone (S2)" are the AI's words, never a mark (B3);
  2. no process line is left in it ("Numbers compared" in any form or inside a paragraph): it goes to the team's evidence panel; a
     parenthesis of the AI's own is never cut by word match (B2: the reply prompt forbids naming the passages or the library);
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
    # never read by the quote check as a mark: the sentence is HELD, never classed verified (review A of #2303, B1)
    assert entry["flag"] and entry["class"] == "unverified" and L.MARK_LABEL in entry["checks"] and not entry["quotes"]


@pytest.mark.parametrize("answer", [
    'Clause 7.2 requires [S1 "a clear height of "NOT MORE THAN" 3650 mm"]. The door is wide.',  # nested, invented inner words
    'Clause 7.2 requires [S1 "a clear height of "not less than" 3650 mm"]. The door is wide.',  # nested, true words: still unchecked
    'Clause 7.2 requires [S1, S3 "a clear height of 9999 mm"]. The door is wide.',
    'Clause 7.2 requires [S1, p. 4 "a clear height of 9999 mm"]. The door is wide.',
    'Clause 7.2 requires [S1 "a clear height of 9999 mm]. The door is wide.',  # quote never closed
    'Clause 7.2 requires [S1 "not less than" 9999 "mm above finished floor"]. The door is wide.',
    'The door is wide. Clause 7.2 requires [S1 "a clear height of 9999 mm',  # mark left open
    'The door is wide. Clause 7.2 requires [S1 “a clear height of 9999 mm',
])  # fmt: skip
def test_a_malformed_mark_holds_its_sentence_and_never_shows_or_counts_its_quote_as_checked(answer):
    out = L.split(_draft(answer), EVIDENCE)
    assert "[S1" not in out["text"] and "“" not in out["text"] and '"' not in out["text"]
    entry = next(e for e in out["evidence"] if e["sentence"].startswith("Clause 7.2"))
    assert entry["flag"] and entry["class"] == "unverified" and not entry["quotes"] and L.MARK_LABEL in entry["checks"]
    assert "a clear height of" in entry["sentence"] or "not less than" in entry["sentence"]  # the AI's words kept, plain
    assert not next(e for e in out["evidence"] if e["sentence"] == "The door is wide.")["flag"]


@pytest.mark.parametrize("text", ["The plate grade shall be EN 10025 (S355).", "Plates shall be (S275 or S355) only.",
                                  "The site is in seismic zone (S2), not zone (S1).", "The design is case (S3)."])  # fmt: skip
def test_round_brackets_that_name_a_grade_or_a_zone_are_the_ais_words_never_a_mark(text):
    out = L.split(_draft(text), EVIDENCE)
    assert out["text"] == text and not out["evidence"][0]["flag"]


def test_a_mark_standing_as_the_subject_reads_as_its_documents_name_and_a_quoted_one_keeps_its_words():
    out = L.split(_draft("[S1] requires a clear height of 3,650 mm."), EVIDENCE)
    assert out["text"] == "Invented Schedule Q requires a clear height of 3,650 mm."
    # no name held for the source: the mark goes and the sentence still starts with a capital
    out = L.split(_draft("[S9] requires a clear height of 3,650 mm."), EVIDENCE)
    assert out["text"] == "Requires a clear height of 3,650 mm."
    # a subject mark carrying a quote is never replaced: its words and figures stay (review A of #2303, B5), the quote untouched
    out = L.split(_draft('[S1 "clear height of not less than 3650 mm"] requires the room to comply.'), EVIDENCE)
    assert out["text"] == "“clear height of not less than 3650 mm” requires the room to comply."


def test_a_quote_under_three_words_never_makes_a_sentence_verified():
    out = L.split(_draft('The height shall [S1 "not"] be less than 3650 mm.'), EVIDENCE)
    assert out["text"] == "The height shall not be less than 3650 mm."
    assert out["evidence"][0]["class"] != "contract" and not out["evidence"][0]["quotes"]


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


@pytest.mark.parametrize("text", ["Fire rating of 60 min applies to all rooms (except the library, which needs 120 min).",
                                  "The internals are inspected (searched by the inspector at each shutdown).",
                                  "The flow passage (minimum 50 mm) stays clear."])  # fmt: skip
def test_a_parenthesis_of_the_ais_own_words_is_never_cut_by_word_match(text):
    # review A of #2303 (B2): only code's own text leaves the letter; a note on what was searched is forbidden at the source instead
    from app.answer import _QUERY_REPLY_LEAD

    assert L.split(_draft(text), EVIDENCE)["text"] == text
    assert "what was searched or the library" in _QUERY_REPLY_LEAD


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
    assert flagged == ["The contractor shall verify all invented drawings twice."]  # a quote not found never keeps its quotation marks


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
                       "The vendor data is not held."],
        "resolution": ["Per [S2], the contractor shall verify the data and resubmit."], "next_step": None,
        "basis": ["Clause 7.2 of Schedule Q (S1)."], "position": None}) + "\n```\nTell me if you want changes.")  # fmt: skip
    stored, _ = numbers.check(fmt.assemble(app))
    out = L.split(_draft(stored), EVIDENCE)
    text = out["text"]
    for word in ("[S", "(S1", "Numbers compared", "AI recommendation", "I have drafted", "Tell me"):
        assert word not in text, (word, text)
    assert "The invented room height is not accepted." in text and "The contractor shall verify the data and resubmit." in text


# ------------------------------------------------------------------ REVIEW.md: new patterns read once on any run of spaces


def test_the_new_patterns_read_once_on_50000_spaces():
    spaces = " " * 50_000
    started = time.perf_counter()
    for pattern in (L._RECOMMENDATION, L._NUMBERS_LINE, L._BARE_LABEL, L._OTHER_MARK, L._PAREN_MARK, L._MARK_QUOTE,
                    L._SUBJECT_MARK, L._NOUN_MARK, L._LEAD_COMMA, L._FIRST_WORD, L._LEADING_LABEL, L._NAME_BEFORE, L._ANY_MARK,
                    L._QUOTE_MARKS):  # fmt: skip
        for text in (spaces + "x", "(" + spaces + "x", "[S1" + spaces + "x", "- " + spaces + "x", '"' + spaces + "x"):
            pattern.search(text)
    L.split(_draft(spaces + "x" + spaces + "[S1, S2" + spaces), EVIDENCE)
    auto.label_false_quotes('"' + spaces + 'x" [S1]' + spaces + ". y", {1: "x"})
    assert time.perf_counter() - started < 3.0


# ------------------------------------------------------------------ review A of #2303 (B4): the AI's own check words hold the sentence


@pytest.mark.parametrize("answer", ["The supplier shall not provide spares (unverified, needs confirmation). Done.",
                                    "The supplier shall not provide spares - unverified, needs confirmation. Done.",
                                    "The supplier shall not provide spares, needs confirmation. Done.",
                                    "The supplier shall not provide spares, to be checked. Done."])  # fmt: skip
def test_the_ais_own_check_words_leave_the_letter_only_together_with_holding_the_sentence(answer):
    out = L.split(_draft(answer), EVIDENCE)
    assert out["text"] == "The supplier shall not provide spares. Done."
    entry = next(e for e in out["evidence"] if "spares" in e["sentence"])
    assert entry["flag"] and entry["class"] == "unverified" and entry["checks"]


def test_the_part_note_counts_what_the_quote_check_labels_no_source():
    # a part note counts the sentences `answer.verify_claims` labels "no source given" (a figure, a code or a position with no
    # citation); the letter reads the same rule (`_needs_source`), so its mapping cannot drift from the check that wrote the note
    from app import answer

    for sentence, labelled in (("The flow is 40 m3/h.", True), ("COMPANY accepts the invented change.", True),
                               ("The seal is a double seal.", False)):  # fmt: skip
        text = answer.verify_claims(sentence, [], label_failed=True)[0]
        assert (answer.QUERY_NO_SOURCE_LABEL in text) is labelled, (sentence, text)
        assert L._needs_source(sentence) is labelled, sentence


def test_a_mark_used_as_a_word_reads_as_the_name_of_its_paper():
    """Taken out, it left a hole: "noting that requires a clear height" (23 Dec 2026)."""
    lead = L.split(_draft("[S1] requires a clear height of 3,650 mm."), EVIDENCE)["lines"][0][0]["t"]
    name = lead.split(" requires")[0].strip()
    said = L.split(_draft("The height is settled by noting that [S1] requires 3,650 mm. Keep the limits set in [S1] before you order. The lid is 3 m [S1]."), EVIDENCE)
    text = " ".join(x["t"].strip() for line in said["lines"] for x in line)
    assert f"noting that {name} requires" in text and f"set in {name} before you order" in text and "The lid is 3 m." in text
