"""Second reviewer's live test, 2 Dec 2026 21:40 and 21:45 PKT, two datasheets: on the Claude engine quoted values showed as citation
numbers ("the sheet for 20 shows 20", "listed as 10"). The model had written the value ONLY inside the quote ("listed as [S10 "Flange
rating: Class 300"]"); the claim check (`answer.verify_claims`, the one check of every chat path: Claude-first, the agentic loop, the
streamed sentence gate, the local lane's generated answer) dropped the quote and left "listed as [S10]". Invented values only.

  V1 a value written only inside a checked quote is kept in the sentence, the citation beside it;
  V2 a sentence that already says the value is not given it twice;
  V3 a table-style answer keeps every cell's value next to its citation;
  V4 a quote that is not on its page is still removed (the check itself is unchanged);
  V5 the agentic chat answer keeps the value too.
"""

from __future__ import annotations

import json

import pytest

from app import answer
from tests.test_agentic_rag_chat import App, ask, finish, library  # noqa: F401 - library: the agentic tests' invented library

PAGE = (
    "Valve tag: relief valve A. Set pressure: 15.5 barg. Flange rating: Class 300 RF. Inlet nozzle size: 2 in.\n"
    "Valve tag: relief valve B. Set pressure: 18.0 barg. Flange rating: Class 600 RF. Inlet nozzle size: 3 in."
)
PASSAGES = [
    {
        "text": PAGE,
        "page_start": 1,
        "page_end": 1,
        "document_id": "ds1",
        "filename": "INV-DS-1.pdf",
        "chunk_id": "c1",
    }
]


def check(text: str) -> str:
    clean, _verification, _claims, _removed = answer.verify_claims(text, PASSAGES)
    return clean


def test_v1_a_value_only_inside_the_quote_is_kept_with_its_citation_beside_it():
    shown = check(
        'The flange of relief valve A is listed as [S1 "Flange rating: Class 300 RF"].'
    )
    assert (
        shown
        == "The flange of relief valve A is listed as “Flange rating: Class 300 RF” [S1]."
    )
    assert "300" in shown and "listed as [S1]" not in shown


def test_v2_a_sentence_that_already_says_the_value_is_not_given_it_twice():
    shown = check(
        'The set pressure of relief valve A is 15.5 barg [S1 "Set pressure: 15.5 barg"].'
    )
    assert shown == "The set pressure of relief valve A is 15.5 barg [S1]."


def test_v3_a_table_answer_keeps_every_value_next_to_its_citation():
    table = (
        "| Tag | Set pressure | Flange | Nozzle |\n"
        "|---|---|---|---|\n"
        '| relief valve A | [S1 "Set pressure: 15.5 barg"] | [S1 "Flange rating: Class 300 RF"] | [S1 "Inlet nozzle size: 2 in"] |\n'
        '| relief valve B | [S1 "Set pressure: 18.0 barg"] | [S1 "Flange rating: Class 600 RF"] | [S1 "Inlet nozzle size: 3 in"] |'
    )
    shown = check(table)
    for value in (
        "15.5 barg",
        "Class 300 RF",
        "2 in",
        "18.0 barg",
        "Class 600 RF",
        "3 in",
    ):
        assert f"{value}” [S1]" in shown, value
    assert "| [S1] |" not in shown  # never a bare citation number where a value belongs


def test_v4_a_quote_that_is_not_on_its_page_is_still_removed():
    assert (
        check(
            'The flange of relief valve A is listed as [S1 "Flange rating: Class 900 RTJ"].'
        )
        == ""
    )


def test_v5_the_agentic_chat_answer_keeps_the_value():
    said = 'The contract sets the flush plan as [S1 "flush plan shall be Plan 53B"].'
    app = App([
        [("search_library", {"query": "hazardous service", "document_ids": ["ctr"]})],
        [finish(said)], [finish(said)],
    ])  # fmt: skip
    result = ask(app)
    assert (
        result["answer"]
        == "The contract sets the flush plan as \u201cflush plan shall be Plan 53B\u201d [S1]."
    )


# ------------------------------------------------------------------ the query drafts of the Claude app (independent scorer, 2 Dec 2026)


def test_v6_a_bold_heading_keeps_its_title_when_the_sentence_after_it_is_removed():
    reply = (
        '**1. Flange rating.** The flange is [S1 "Flange rating: Class 900 RTJ"]. COMPANY accepts the rating.\n'
        '**2. Design pressure:** The design pressure is [S1 "Set pressure: 15.5 barg"].'
    )
    shown = check(reply)
    assert shown.splitlines()[0] == "**1. Flange rating.** COMPANY accepts the rating."
    assert (
        shown.splitlines()[1]
        == "**2. Design pressure:** The design pressure is \u201cSet pressure: 15.5 barg\u201d [S1]."
    )


def test_v7_a_removed_quote_takes_its_whole_sentence_and_the_query_draft_says_so():
    from app import technical_query_auto
    from app import technical_query_reply_checks as RC

    clean, _verification, _claims, removed = answer.verify_claims(
        'COMPANY confirms the valve rating [S1 "Flange rating: Class 300 RF"]. The design pressure is [S3 "15.5 barg"].',
        PASSAGES,
    )
    assert (
        clean
        == "COMPANY confirms the valve rating \u201cFlange rating: Class 300 RF\u201d [S1]."
    )
    assert (
        removed == 1 and "[S3" not in clean
    )  # the two-word quote proves too little: its sentence goes whole, no bare mark
    marks = technical_query_auto.reply_marks(
        {"answer": clean, "claims_removed": removed, "passages": []}, None
    )
    assert any(
        m.startswith(RC.REMOVED_MARK)  # mark reworded to 15 words or fewer (#2250)
        for m in marks
    )
    stored = technical_query_auto.stored_reply_marks(
        {"model": "m", "unresolved_json": json.dumps(marks)}
    )
    assert any(
        m.startswith(RC.REMOVED_MARK) and m.endswith("1.") for m in stored
    )  # kept with the draft and shown again on the query page


# ------------------------------------------------------------------ review of #2101: the checks run on the sentence, never on its quote

LIMIT = [{"text": "Relief valve shall not exceed 20 bar.", "page_start": 1, "page_end": 1, "document_id": "ds2", "filename": "INV-DS-2.pdf",
          "chunk_id": "c2"}]  # fmt: skip


@pytest.mark.parametrize("sentence", [
    'The valve shall exceed the limit [S1 "Relief valve shall not exceed 20 bar"].',
    'Relief valve shall exceed [S1 "Relief valve shall not exceed 20 bar"]',
    'The valve may exceed the stated limit [S1 "Relief valve shall not exceed 20 bar"].',
])  # fmt: skip
def test_r_a_sentence_saying_the_opposite_of_its_quote_is_still_removed(sentence):
    """The quote kept inline for display must never lend the sentence its own "not" (nor its figures) in the checks."""
    clean, verification, _claims, removed = answer.verify_claims(sentence, LIMIT)
    assert clean == "" and removed == 1 and verification["verified"] == 0


def test_r_a_heading_whose_whole_block_was_removed_goes_too():
    reply = (
        "**Limits**\n"
        'The valve shall exceed the limit [S1 "Relief valve shall not exceed 20 bar"].\n'
        '**1. Limit.** The valve may exceed the stated limit [S1 "Relief valve shall not exceed 20 bar"].\n'
        "**Settings**\n"
        'The valve is limited as [S1 "Relief valve shall not exceed 20 bar"].'
    )
    clean, _verification, _claims, _removed = answer.verify_claims(reply, LIMIT)
    assert (
        clean
        == "**Settings**\nThe valve is limited as \u201cRelief valve shall not exceed 20 bar\u201d [S1]."
    )


# ------------------------------------------------------------------ second review of #2101: a quote is shown only once checked

IMAGE_PAGE = {"text": "", "page_start": 4, "page_end": 4, "document_id": "ds3", "filename": "INV-DS-3.pdf", "chunk_id": "c3",
              "read_from_image": True, "has_text_layer": False}  # fmt: skip
WITH_IMAGE = [PASSAGES[0], LIMIT[0], IMAGE_PAGE]


@pytest.mark.parametrize("sentence,shown", [
    # P4: a cite of an image-only page alone: its quote was never checked, so its words are never shown as the document's
    ('The rating is listed [S3 "Flange rating: Class 900 RF made up"].', "The rating is listed [S3]."),
    # P9: a checked text cite beside an unchecked image cite: only the checked one may show its words
    ('Rating Class 300 RF [S1 "Flange rating: Class 300 RF"] and [S3 "Class 999 bogus words"].', "Rating Class 300 RF [S1] and [S3]."),
])  # fmt: skip
def test_r2_an_unchecked_quote_of_an_image_only_page_is_never_shown_as_the_documents_words(
    sentence, shown
):
    clean, verification, _claims, _removed = answer.verify_claims(sentence, WITH_IMAGE)
    assert clean == shown and verification.get("image_only") == 1
    assert "made up" not in clean and "bogus" not in clean


def test_r2_the_image_only_label_never_carries_an_unchecked_quote():
    from app import chat_claude_first

    clean, _v, _c, _r = answer.verify_claims(
        'The rating is listed [S3 "Flange rating: Class 900 RF made up"].', WITH_IMAGE
    )
    relabelled, _n = chat_claude_first._relabel_image_only_citations(clean, WITH_IMAGE)
    assert "made up" not in relabelled and "read from image" in relabelled


def test_r2_the_figure_and_opposite_meaning_checks_never_read_the_inlined_quote(
    monkeypatch,
):
    """The checks decide on the sentence with its citations reduced to [Sn]; the quote kept for display is never in what they read."""
    seen = []
    real_ground, real_polarity = answer.ground_numbers, answer.polarity_conflict

    def ground(text, passages):
        seen.append(text)
        return real_ground(text, passages)

    def polarity(text, quoted):
        seen.append(text)
        return real_polarity(text, quoted)

    monkeypatch.setattr(answer, "ground_numbers", ground)
    monkeypatch.setattr(answer, "polarity_conflict", polarity)
    clean = check(
        'The flange of relief valve A is listed as [S1 "Flange rating: Class 300 RF"].'
    )
    assert (
        "\u201cFlange rating: Class 300 RF\u201d [S1]" in clean
    )  # shown with the quote
    assert seen and all(
        "\u201c" not in t and "Class 300" not in t for t in seen
    )  # checked without it


@pytest.mark.parametrize("sentence", [
    'Rating [S1 "Flange rating: Class 900 RTJ"] and [S3 "Class 999 bogus words"].',  # the text quote is not on its page
    'The valve [S2 "Relief valve shall exceed 30 bar"] as drawn [S3 "the sketch shows it"].',
])  # fmt: skip
def test_r2_a_failed_text_quote_beside_an_image_cite_still_removes_the_sentence(
    sentence,
):
    clean, verification, _claims, removed = answer.verify_claims(sentence, WITH_IMAGE)
    assert clean == "" and removed == 1 and not verification.get("image_only")
