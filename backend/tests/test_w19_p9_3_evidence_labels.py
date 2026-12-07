"""W19 P9-3: chat answers are labelled per section with evidence classes instead of having unchecked text removed
(CHAT_EVIDENCE_LABELS_ENABLED, its way back; owner decision of 8 Dec 2026, #1584 comment 7495368291). Invented passages and answers
only; the connected Claude app is played by the scripted provider of `test_agentic_rag_chat` (no model, no network, no queue).

Acceptance points, written before the code:
  E0 the switch off: `verify_claims` gives main's output byte for byte (pinned from origin/main a3b10d4a on five invented answers),
     and every chat prompt and correction is main's;
  E1 uncited reasoning (a general-knowledge sentence with a figure, an AI recommendation) is KEPT under its label;
  E2 a "verified" section passes only with every checkable sentence quoted, its quotes on the page, its figures on the cited page,
     its clause numbers in the cited source; else it is relabelled "unverified, needs confirmation", never deleted;
  E3 a failed quote, a source number that does not exist, a figure not on the page or the opposite meaning: the words stay, the
     citation and quote go (never an invented quote or reference on the screen), the point is listed for the one correction;
  E4 "calculated by code" is code's alone; an AI's claim of it is relabelled; a copy of code's own label form is re-checked;
  E5 a citation after the full stop and a bullet that is only a quote are kept with their sentence / as the quote;
  E6 the label shown is a code-written line, with fixed words only; the stored summary holds labels and counts, no text;
  E7 the investigation shows the labelled answer instead of falling back when every quote failed; its correction asks for an
     honest label, never to leave reasoning out; the technical-query path never labels;
  E8 the regexes are linear on 50,000 spaces.
"""

from __future__ import annotations

import time

import pytest

from app import answer, answer_sections, chat_agentic, chat_claude_first
from app.config import settings
from tests.test_agentic_rag_chat import (  # noqa: F401 - autouse
    GOOD,
    INVENTED,
    App,
    ask,
    library,
    two_document_rounds,
)

P = [
    {
        "text": "The Contractor shall submit the inspection plan within 30 days of the Effective Date as stated in Clause 7.4 of "
        "this Schedule.",
        "document_id": "doc-zq-1",
        "page_start": 3,
        "page_end": 3,
    },
    {
        "text": "Section 5.2 Design pressure. The design pressure shall be not less than 15 barg for the ZQ-100 pump casing.",
        "document_id": "doc-zq-2",
        "page_start": 12,
        "page_end": 12,
    },
    {
        "text": "Title block shows pump ZQ-100 rev B drawn by the vendor in 2031",
        "document_id": "doc-zq-3",
        "page_start": 1,
        "page_end": 1,
        "ai_reading": True,
    },
]
A = {
    "A1": 'The Contractor must submit the plan within 30 days [S1 "submit the inspection plan within 30 days"].\n'
    "Typical NPSH margin is 1 m.\nPartly.",
    "A2": '**Design**\nThe design pressure is 20 barg [S2 "design pressure shall be not less than"].\n'
    '- [S2 "not less than 15 barg"]\nLet me check the page.',
    "A3": "[Evidence: general engineering knowledge]\nAPI 610 pumps typically use 3 mm corrosion allowance.\n"
    '[Evidence: verified contract fact]\nThe plan is due within 30 days [S1 "within 30 days of the Effective Date"].',
    "A4": 'The plan is due in 30 days. [S1 "inspection plan within 30 days"].\n'
    'The ZQ-100 casing is rated per Clause 9.9 [S2 "the design pressure shall be"].\nSee [S7 "a page that is not there"].',
    "A5": '## Summary\nThe casing is fine [S2 "casing shall be welded"].\nUse a margin of 10 % above the rated flow.\n\n'
    '| Item | Value |\n|---|---|\n| Pressure | 15 barg [S2 "not less than 15 barg"] |\n| Flow | 40 m3/h |',
}
QUESTION = "when is the plan due"

#: origin/main a3b10d4a, `verify_claims(A[k], P, dropped=..., question=QUESTION, narration_from_line=0, visual_blocks=True)`:
#: (clean text, verification, removed count, the reasons of the removed points)
MAIN = {
    "A1": (
        "The Contractor must submit the plan within 30 days [S1].\nPartly.",
        {"method": "quote found on the page", "total": 2, "verified": 1},
        1,
        ["states a figure, code or abbreviation with no quoted source"],
    ),
    "A2": (
        "",
        {"method": "quote found on the page", "total": 1, "verified": 0},
        1,
        [
            "a figure in it is not on the cited page",
            "citation numbers with no words",
            "promises an action instead of answering",
            "heading whose content was removed",
        ],
    ),
    "A3": (
        "[Evidence: general engineering knowledge]\n[Evidence: verified contract fact]\nThe plan is due within 30 days [S1].",
        {"method": "quote found on the page", "total": 2, "verified": 1},
        1,
        ["states a figure, code or abbreviation with no quoted source"],
    ),
    "A4": (
        "",
        {"method": "quote found on the page", "total": 3, "verified": 0},
        3,
        [
            "states a figure, code or abbreviation with no quoted source",
            "citation numbers with no words",
            "quoted words not found on the cited page",
            "cites a source number that does not exist",
        ],
    ),
    "A5": (
        "## Summary\n\n| Item | Value |\n|---|---|\n| Pressure | 15 barg [S2] |",
        {"method": "quote found on the page", "total": 4, "verified": 1},
        3,
        [
            "quoted words not found on the cited page",
            "states a figure, code or abbreviation with no quoted source",
            "states a figure, code or abbreviation with no quoted source",
        ],
    ),
}


def check(text, passages=P, **kw):
    dropped, unconfirmed = [], []
    clean, verification, claims, removed = answer.verify_claims(
        text,
        passages,
        dropped=dropped,
        question=QUESTION,
        narration_from_line=0,
        visual_blocks=True,
        evidence_labels=True,
        unconfirmed=unconfirmed,
        **kw,
    )
    return clean, verification, claims, removed, dropped, unconfirmed


def chips(clean):
    return [line for line in clean.splitlines() if line.startswith("⟦evidence:")]


@pytest.fixture
def labels(monkeypatch):
    def turn(on: bool) -> None:
        monkeypatch.setattr(settings, "chat_evidence_labels_enabled", on)

    turn(True)
    return turn


# ------------------------------------------------------------------------------------------------------------ E0 the switch off


@pytest.mark.parametrize("key", sorted(MAIN))
@pytest.mark.parametrize("visual_blocks", [False, True])
def test_e0_switch_off_the_check_is_mains_byte_for_byte(key, visual_blocks):
    dropped: list[dict] = []
    clean, verification, _claims, removed = answer.verify_claims(
        A[key],
        P,
        dropped=dropped,
        question=QUESTION,
        narration_from_line=0,
        visual_blocks=visual_blocks,
    )
    want = MAIN[key]
    assert (clean, verification, removed, [d["why"] for d in dropped]) == want


def test_e0_switch_off_prompts_and_correction_are_mains(labels):
    labels(True)
    on_first, on_rule = (
        chat_claude_first.system_prompt(),
        chat_agentic._labelled_system(chat_agentic.SYSTEM),
    )
    labels(False)
    assert answer_sections.prompt() == ""
    assert chat_claude_first.system_prompt() + answer_sections.PROMPT == on_first
    assert chat_agentic._labelled_system(chat_agentic.SYSTEM) == chat_agentic.SYSTEM
    assert (
        chat_agentic._labelled_correction(chat_agentic.CORRECTION)
        == chat_agentic.CORRECTION
    )
    assert on_rule != chat_agentic.SYSTEM and on_rule.endswith(answer_sections.PROMPT)


# ------------------------------------------------------------------------------------------------------------ E1, E2


def test_e1_general_knowledge_with_a_figure_is_kept_under_its_label():
    clean, verification, _c, removed, dropped, _u = check(A["A3"])
    assert "API 610 pumps typically use 3 mm corrosion allowance." in clean
    assert chips(clean) == [
        "⟦evidence: general engineering knowledge⟧",
        "⟦evidence: verified contract fact⟧",
    ]
    assert removed == 0 and dropped == []
    assert (
        verification["verified"] == 1 and verification["total"] == 1
    )  # the count is of quoted points only
    assert verification["evidence_labels"]["not_checked"] == 1


def test_e1_an_ai_recommendation_is_kept():
    text = "[Evidence: AI recommendation/opinion]\nAsk the vendor for a 10 % flow margin before the HAZOP."
    clean, _v, _c, removed, dropped, _u = check(text)
    assert (
        chips(clean) == ["⟦evidence: AI recommendation/opinion⟧"]
        and "10 % flow margin" in clean
    )
    assert removed == 0 and dropped == []


def test_e2_a_verified_section_with_an_uncited_figure_is_relabelled_not_deleted():
    text = (
        '[Evidence: verified contract fact]\nThe plan is due within 30 days [S1 "within 30 days of the Effective Date"].\n'
        "It must also include 12 hold points."
    )
    clean, verification, _c, removed, _d, _u = check(text)
    assert "It must also include 12 hold points." in clean and removed == 0
    assert chips(clean) == [
        "⟦evidence: unverified, needs confirmation; the AI labelled it verified contract fact; "
        + answer_sections.WHY_UNCITED
        + "⟧"
    ]
    assert verification["evidence_labels"]["relabelled"] == 1


def test_e2_clause_numbers_are_checked_against_the_cited_source():
    found = '[Evidence: verified contract fact]\nUnder Clause 7.4 the plan is due in 30 days [S1 "within 30 days of the Effective Date"].'
    missing = found.replace("Clause 7.4", "Clause 7.9")
    assert chips(check(found)[0]) == ["⟦evidence: verified contract fact⟧"]
    clean = check(missing)[0]
    assert (
        "Clause 7.9" in clean
        and answer_sections.WHY_CLAUSE in chips(clean)[0]
        and "unverified" in chips(clean)[0]
    )
    general = "[Evidence: general engineering knowledge]\nASME practice puts this in paragraph 304.1.2."
    assert (
        answer_sections.WHY_CLAUSE in chips(check(general)[0])[0]
    )  # a clause number from memory is not a reference


def test_e2_a_verified_section_on_an_ai_picture_reading_only_is_not_verified():
    text = '[Evidence: verified standard requirement]\nThe title block names the vendor [S3 "drawn by the vendor in 2031"].'
    assert (
        "unverified" in chips(check(text)[0])[0]
        and answer_sections.WHY_PICTURE in chips(check(text)[0])[0]
    )
    interpretation = text.replace(
        "verified standard requirement", "source-supported AI interpretation"
    )
    assert chips(check(interpretation)[0]) == [
        "⟦evidence: source-supported AI interpretation⟧"
    ]


# ------------------------------------------------------------------------------------------------------------ E3


def test_e3_failed_quotes_keep_their_words_never_the_quote_or_the_citation():
    clean, verification, _claims, removed, dropped, unconfirmed = check(A["A4"])
    assert (
        "a page that is not there" not in clean
        and "the design pressure shall be" not in clean
    )
    assert (
        "The ZQ-100 casing is rated per Clause 9.9." in clean
    )  # its words, without its citation
    assert "[S7" not in clean and "[S2" not in clean
    assert "See" not in clean  # one word left is nothing to show: removed as before
    assert [u["why"] for u in unconfirmed] == [
        "quoted words not found on the cited page"
    ]
    assert removed == 1 and [d["why"] for d in dropped] == [
        "cites a source number that does not exist"
    ]
    assert (
        verification["evidence_labels"]["unconfirmed"] == 1
        and "unverified" in chips(clean)[0]
    )


def test_e3_a_figure_not_on_the_page_loses_its_citation():
    clean, _v, claims, _r, _d, unconfirmed = check(A["A2"])
    assert "The design pressure is 20 barg." in clean and "20 barg [S2" not in clean
    assert unconfirmed[0]["why"] == "a figure in it is not on the cited page"
    assert "“not less than 15 barg” [S2]" in clean and claims == [
        {"n": 2, "quote": "not less than 15 barg"}
    ]
    assert "Let me check the page" not in clean  # an empty promise is still removed


def test_e3_a_verified_label_with_a_failed_quote_is_relabelled():
    text = '[Evidence: verified standard requirement]\nThe casing is welded [S2 "casing shall be welded"].'
    clean = check(text)[0]
    assert "The casing is welded." in clean and "casing shall be welded" not in clean
    assert chips(clean) == [
        "⟦evidence: unverified, needs confirmation; the AI labelled it verified standard requirement; "
        + answer_sections.WHY_QUOTE
        + "⟧"
    ]


# ------------------------------------------------------------------------------------------------------------ E4, E5, E6


def test_e4_calculated_by_code_is_codes_alone_and_a_copied_code_label_is_rechecked():
    calc = "[Evidence: calculated by code]\nThe finish is 2031-03-01, 120 days after the start."
    assert answer_sections.WHY_CODE in chips(check(calc)[0])[0]
    spoof = "⟦evidence: verified contract fact⟧\nThe contract requires 12 hold points."
    clean = check(spoof)[0]
    assert (
        chips(clean)[0].startswith("⟦evidence: unverified, needs confirmation;")
        and len(chips(clean)) == 1
    )


def test_e5_stranded_and_quote_only_citations_are_kept():
    clean, verification, claims, removed, dropped, _u = check(A["A4"].splitlines()[0])
    assert (
        clean.endswith("The plan is due in 30 days [S1].")
        and removed == 0
        and dropped == []
    )
    assert verification["verified"] == 1 and claims[0]["n"] == 1


def test_e6_unlabelled_answers_get_codes_label_and_plain_prose_none():
    clean = check(
        'The plan is due within 30 days [S1 "within 30 days of the Effective Date"].'
    )[0]
    assert chips(clean) == ["⟦evidence: source-supported AI interpretation⟧"]
    assert chips(check("Partly. Ask the vendor.")[0]) == []


def test_e6_the_stored_summary_holds_labels_and_counts_only():
    summary = check(A["A5"])[1]["evidence_labels"]
    assert set(summary) == {"sections", "relabelled", "unconfirmed", "not_checked"}
    allowed = set(answer_sections.CLASSES) | {None}
    for row in summary["sections"]:
        assert row["label"] in allowed and row["claimed"] in allowed
        assert row["why"] is None or all(
            w in answer_sections.__dict__.values()
            for w in row["why"].split("; ")
            if not w.startswith("the AI labelled it")
        )


def test_e6_label_lines_in_tables_and_headings_keep_the_answer_whole():
    clean = check(A["A5"])[0]
    for kept in (
        "## Summary",
        "The casing is fine.",
        "Use a margin of 10 % above the rated flow.",
        "| Flow | 40 m3/h |",
        "| Pressure | 15 barg [S2] |",
    ):
        assert kept in clean


# ------------------------------------------------------------------------------------------------------------ E7 the chat routes


def test_e7_every_quote_failed_the_investigation_shows_the_labelled_answer(labels):
    app = App(two_document_rounds(INVENTED), corrected=INVENTED)
    result = ask(app)
    assert result is not None and result["answer_type"] == "generated"
    assert "The contract also asks for welded seals." in result["answer"]
    assert (
        "the seals shall be welded to the casing" not in result["answer"]
        and "[S1" not in result["answer"]
    )
    assert "unverified, needs confirmation" in result["answer"]
    assert any("could not be confirmed" in n for n in result["notices"])
    assert [s["final"] for s in app.seen].count(
        True
    ) == 1  # the one correction, as before
    told = app.seen[-1]["transcript"]
    assert (
        "could not confirm 1 point(s)" in told
        and "never left out" in told
        and "or leave the point out" not in told
    )


def test_e7_switch_off_the_investigation_falls_back_as_before(labels):
    labels(False)
    told = []
    assert (
        ask(
            App(two_document_rounds(INVENTED), corrected=INVENTED),
            on_unverified=told.append,
        )
        is None
    )
    assert told and "welded" in told[0][0]["text"]


def test_e7_a_good_answer_is_labelled_and_its_quotes_counted(labels):
    result = ask(
        App(two_document_rounds("[Evidence: verified contract fact]\n" + GOOD))
    )
    assert result["verification"]["verified"] == 2 and result["claims_removed"] == 0
    assert "⟦evidence: verified contract fact⟧" in result["answer"]
    assert not any("could not be confirmed" in n for n in result["notices"])


class Told(App):
    """The scripted app, keeping each request's system prompt."""

    def reason(self, packet, cancel=None):
        self.systems = [*getattr(self, "systems", []), packet.system]
        return super().reason(packet, cancel)


@pytest.mark.parametrize("on", [True, False])
def test_e7_the_investigation_is_told_the_labels_only_when_on(labels, on):
    labels(on)
    app = Told(two_document_rounds())
    ask(app)
    assert app.systems and all(("EVIDENCE LABELS" in s) is on for s in app.systems)


def test_e7_the_technical_query_check_never_labels():
    # the query reply's check (`answer._answer_from_documents`, `answer_correction`) calls verify_claims without evidence_labels
    import inspect

    from app import answer_correction

    assert "evidence_labels" not in inspect.getsource(answer_correction)
    source = inspect.getsource(answer._answer_from_documents)
    assert (
        "verify_claims(text, passages, question=question, dropped=dropped_points)"
        in source
    )


# ------------------------------------------------------------------------------------------------------------ E8


@pytest.mark.parametrize(
    "line",
    [
        " " * 50_000 + "x",
        "[evidence: " + " " * 50_000 + "x",
        "Clause" + " " * 50_000 + "x",
        "[S1]" + " " * 50_000 + "x.",
    ],
)
def test_e8_linear_on_long_runs_of_spaces(line):
    started = time.perf_counter()
    answer_sections.label_line(line)
    answer_sections.clause_numbers(line)
    answer_sections.resolves("7.4", [{"text": line}])
    answer._ONLY_CITATIONS_PUNCT.match(line)
    assert time.perf_counter() - started < 0.1


def test_e6_an_answer_citing_nothing_gets_codes_labels_and_no_verified_one():
    text = (
        "[Evidence: general engineering knowledge]\nPumps of this size usually run at 2,950 rpm.\n"
        "[Evidence: verified standard requirement]\nAPI 610 requires a 10 % margin."
    )
    out = answer_sections.plain(text)
    assert out.splitlines()[0] == "⟦evidence: general engineering knowledge⟧"
    assert out.splitlines()[2].startswith(
        "⟦evidence: unverified, needs confirmation; the AI labelled it verified standard"
    )
    assert "[Evidence:" not in out and "2,950 rpm" in out and "10 % margin" in out
