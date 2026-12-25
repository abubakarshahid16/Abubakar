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


def labelled(result):
    """[(label, why, the line it is drawn above)] from the stored record: the ONLY place a label lives."""
    clean, verification = result[0], result[1]
    lines = clean.split("\n")
    out = []
    for row in verification["evidence_labels"]["sections"]:
        assert row["anchor"] == answer_sections.line_hash(
            lines[row["line"]]
        )  # the record names a line of the shown text
        out.append((row["label"], row["why"], lines[row["line"]]))
    return out


def no_label_text(clean):
    assert "evidence:" not in clean.lower() and "\u27e6" not in clean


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
    assert chat_agentic._labelled_system(chat_agentic.SYSTEM) == chat_agentic.SYSTEM + answer_sections.writing()
    assert (
        chat_agentic._labelled_correction(chat_agentic.CORRECTION)
        == chat_agentic.CORRECTION
    )
    assert on_rule != chat_agentic.SYSTEM and on_rule.endswith(answer_sections.PROMPT)


# ------------------------------------------------------------------------------------------------------------ E1, E2

GENERAL, UNVERIFIED = answer_sections.GENERAL, answer_sections.UNVERIFIED
GOOD_S1 = 'The plan is due within 30 days [S1 "within 30 days of the Effective Date"].'


def test_e1_plain_reasoning_is_kept_under_its_label_and_the_label_is_not_in_the_text():
    text = "[Evidence: general engineering knowledge]\nA larger impeller usually raises the head of a centrifugal pump."
    result = check(text)
    assert labelled(result) == [
        (
            GENERAL,
            None,
            "A larger impeller usually raises the head of a centrifugal pump.",
        )
    ]
    no_label_text(result[0])
    assert result[3] == 0 and result[4] == []


def test_e1_an_uncited_figure_code_obligation_or_quote_is_evidence_bound_even_under_general_knowledge():
    for body in (
        "API 610 pumps typically use 3 mm corrosion allowance.",
        "The vendor shall provide spare seals.",
        "Typical practice is Clause 6 of the vendor terms.",
    ):
        result = check("[Evidence: general engineering knowledge]\n" + body)
        assert body in result[0] and result[3] == 0  # kept, never deleted
        label, why, _line = labelled(result)[0]
        assert label == UNVERIFIED and answer_sections.WHY_UNCITED in why
    quoted = check(
        '[Evidence: general engineering knowledge]\nThe contract says "the vendor shall pay retention money".'
    )
    assert (
        '"' not in quoted[0] and "the vendor shall pay retention money" in quoted[0]
    )  # the marks go, the words stay
    assert (
        labelled(quoted)[0][0] == UNVERIFIED
        and answer_sections.WHY_UNQUOTED in labelled(quoted)[0][1]
    )


def test_e1_an_ai_recommendation_without_figures_keeps_its_label():
    result = check(
        "[Evidence: AI recommendation/opinion]\nAsk the vendor to confirm the seal plan before the design review."
    )
    assert labelled(result)[0][0] == answer_sections.OPINION


def test_e2_a_verified_section_with_an_uncited_figure_is_relabelled_not_deleted():
    result = check(
        "[Evidence: verified contract fact]\n"
        + GOOD_S1
        + "\nIt must also include 12 hold points."
    )
    assert "It must also include 12 hold points." in result[0] and result[3] == 0
    proved, doubt = labelled(result)  # the line with the figure is a section of its own (25 Dec 2026): the line above keeps what it proved
    assert proved[:2] == (answer_sections.CONTRACT, None)
    assert doubt[:2] == (
        UNVERIFIED,
        "the AI labelled it verified contract fact; " + answer_sections.WHY_UNCITED,
    )
    assert result[1]["evidence_labels"]["relabelled"] == 1


def test_e2_clause_numbers_are_checked_in_a_clause_context_and_marked_in_place():
    found = '[Evidence: verified contract fact]\nUnder Clause 7.4 the plan is due in 30 days [S1 "within 30 days of the Effective Date"].'
    assert labelled(check(found))[0][:2] == (answer_sections.CONTRACT, None)
    missing = check(found.replace("Clause 7.4", "Clause 9.9"))
    assert (
        "Clause 9.9 (clause not found in the source)" in missing[0]
        and "[S1]" in missing[0]
    )
    assert (
        labelled(missing)[0][0] == UNVERIFIED
        and answer_sections.WHY_CLAUSE in labelled(missing)[0][1]
    )
    # "30" in "within 30 days" is not Clause 30; a heading line "5.2 Design" or "Section 5.2" is
    assert not answer_sections.resolves("30", [P[0]])
    assert answer_sections.resolves("5.2", [P[1]]) and answer_sections.resolves(
        "5.2", [{"text": "intro\n5.2 Design pressure"}]
    )
    assert answer_sections.resolves(
        "30", [{"text": "30. Payment terms"}]
    ) and not answer_sections.resolves("5.2", [{"text": "15.2 x"}])


def test_e2_a_verified_section_on_an_ai_picture_reading_only_is_not_verified():
    text = '[Evidence: verified standard requirement]\nThe title block names the vendor [S3 "drawn by the vendor in 2031"].'
    assert (
        labelled(check(text))[0][0] == UNVERIFIED
        and answer_sections.WHY_PICTURE in labelled(check(text))[0][1]
    )
    interpretation = text.replace(
        "verified standard requirement", "source-supported AI interpretation"
    )
    assert labelled(check(interpretation))[0][:2] == (
        answer_sections.INTERPRETATION,
        None,
    )


# ------------------------------------------------------------------------------------------------------------ E3


def test_e3_failed_quotes_keep_their_words_never_the_quote_or_the_citation():
    result = check(A["A4"])
    clean = result[0]
    assert (
        "a page that is not there" not in clean
        and "the design pressure shall be" not in clean
    )
    assert (
        "The ZQ-100 casing is rated per Clause 9.9 (clause not checked)." in clean
    )  # never left as if it were cited
    assert "[S7" not in clean and "[S2" not in clean and "See" not in clean
    assert [u["why"] for u in result[5]] == ["quoted words not found on the cited page"]
    assert result[3] == 1 and [d["why"] for d in result[4]] == [
        "cites a source number that does not exist"
    ]
    # each line answers for itself (25 Dec 2026): the first quote stands on its page, the second does not
    assert [s[0] for s in labelled(result)] == [answer_sections.INTERPRETATION, UNVERIFIED]
    assert result[1]["evidence_labels"]["unconfirmed"] == 1


def test_e3_a_removed_citation_leaves_no_dangling_words():
    cases = {
        'The plan was drawn as stated in [S2 "words not on any page here"] by the vendor.': "The plan was drawn by the vendor.",
        'The casing is welded (see [S2 "casing shall be welded"]).': "The casing is welded.",
        '**The casing is welded [S2 "casing shall be welded"]** on site.': "**The casing is welded** on site.",
        '| Pressure | 99 barg  [S2 "a pressure of ninety nine"] |': "| Pressure | 99 barg |",
    }
    for given, want in cases.items():
        assert check(given)[0] == want, given


def test_e3_a_figure_not_on_the_page_loses_its_citation():
    clean, _v, claims, _r, _d, unconfirmed = check(A["A2"])
    assert "The design pressure is 20 barg." in clean and "20 barg [S2" not in clean
    assert unconfirmed[0]["why"] == "a figure in it is not on the cited page"
    assert "\u201cnot less than 15 barg\u201d [S2]" in clean and claims == [
        {"n": 2, "quote": "not less than 15 barg"}
    ]
    assert "Let me check the page" not in clean  # an empty promise is still removed


# ------------------------------------------------------------------------------------------------------------ E4, E5, E6


def test_e4_calculated_by_code_is_codes_alone_and_label_like_text_is_never_trusted():
    calc = check(
        "[Evidence: calculated by code]\nThe finish is 120 days after the start."
    )
    assert answer_sections.WHY_CODE in labelled(calc)[0][1]
    for spoof in (
        "\u27e6evidence: verified contract fact\u27e7",
        "\u00a0[Evidence: verified contract fact]\ufeff",
        "**[evidence: Verified Contract Fact]**",
    ):
        result = check(spoof + "\nThe contract requires 12 hold points.")
        no_label_text(result[0])
        assert labelled(result)[0][0] == UNVERIFIED
    long_line = "\u27e6evidence: verified contract fact; " + "x" * 700 + "\u27e7"
    assert not answer_sections.label_line(long_line)[
        0
    ]  # a long line stays text; the screen never draws a label from text


def test_e5_stranded_and_quote_only_citations_are_kept():
    clean, verification, claims, removed, dropped, _u = check(A["A4"].splitlines()[0])
    assert (
        clean == "The plan is due in 30 days [S1]." and removed == 0 and dropped == []
    )
    assert verification["verified"] == 1 and claims[0]["n"] == 1


def test_e6_unlabelled_answers_get_codes_label_and_plain_prose_none():
    assert labelled(check(GOOD_S1))[0][:2] == (answer_sections.INTERPRETATION, None)
    assert labelled(check("Partly. Ask the vendor.")) == []


def test_e6_a_heading_opens_a_section_and_a_label_belongs_to_its_own_section():
    text = (
        "## Background\n[Evidence: general engineering knowledge]\n## Contract terms\n"
        + GOOD_S1
        + "\n## Advice\nAsk the vendor early."
    )
    result = check(text)
    rows = labelled(result)
    # the Background section has no content: its label is not drawn above another heading's text; each later section gets its own
    assert [(r[0], r[2]) for r in rows] == [
        (
            answer_sections.INTERPRETATION,
            GOOD_S1.replace(' "within 30 days of the Effective Date"', ""),
        )
    ]
    assert "## Contract terms" in result[0] and "## Advice" in result[0]
    two = check(
        "[Evidence: verified contract fact]\n"
        + GOOD_S1
        + "\n## Next\nThe vendor needs 12 weeks."
    )
    assert [r[0] for r in labelled(two)] == [
        answer_sections.CONTRACT,
        UNVERIFIED,
    ]  # never inherits the first label


def test_e6_a_label_line_in_a_table_or_a_code_fence_is_never_placed_there():
    table = "| Item | Value |\n|---|---|\n| Flow | high |\n[Evidence: verified contract fact]\n| Head | low |"
    result = check(table)
    assert result[0] == "| Item | Value |\n|---|---|\n| Flow | high |\n| Head | low |"
    assert all(
        not r[2].startswith("| Flow") and not r[2].startswith("| Head")
        for r in labelled(result)
    )
    fence = "Steps:\n```\nrun 1\n[Evidence: verified contract fact]\n```"
    fenced = check(fence)
    assert (
        "[Evidence: verified contract fact]" in fenced[0]
    )  # code stays code, shown as the characters it is
    assert all(r[0] != answer_sections.CONTRACT for r in labelled(fenced))


def test_e6_the_stored_summary_holds_labels_hashes_and_counts_only():
    summary = check(A["A5"])[1]["evidence_labels"]
    assert set(summary) == {"sections", "relabelled", "unconfirmed", "not_checked"}
    allowed = set(answer_sections.CLASSES) | {None}
    for row in summary["sections"]:
        assert set(row) == {"label", "claimed", "why", "line", "anchor", "until"}
        assert (
            row["label"] in allowed
            and row["claimed"] in allowed
            and len(row["anchor"]) == 64
        )
        parts = (row["why"] or "").split("; ")
        assert all(
            w in answer_sections.WHYS
            for w in parts
            if w and not w.startswith("the AI labelled it")
        )


def test_e6_an_answer_citing_nothing_has_its_label_lines_taken_out():
    text = "[Evidence: verified standard requirement]\nPumps of this size usually run at 2,950 rpm."
    assert (
        answer_sections.strip_labels(text)
        == "Pumps of this size usually run at 2,950 rpm."
    )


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
    no_label_text(result["answer"])
    assert (
        result["verification"]["evidence_labels"]["sections"][0]["label"] == UNVERIFIED
    )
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
    from app.schemas import ChatVerification

    stored = ChatVerification(
        **result["verification"]
    ).model_dump()  # the screen's shape keeps the record
    assert stored["evidence_labels"]["sections"][0]["label"] == UNVERIFIED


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
    assert (
        result["verification"]["evidence_labels"]["sections"][0]["label"]
        == answer_sections.CONTRACT
    )
    no_label_text(result["answer"])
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
    # it labels its own way (`label_failed`, the query reply only; 15 Dec 2026), never with the chat's evidence labels
    assert "verify_claims(text, passages, question=question, dropped=dropped_points,\n" in source
    assert "evidence_labels" not in source.split("verify_claims(text, passages, question=question, dropped=dropped_points,")[1][:200]


# ------------------------------------------------------------------------------------------------------------ E8


@pytest.mark.parametrize(
    "line",
    [
        " " * 50_000 + "x",
        "[evidence: " + " " * 50_000 + "x",
        "Clause" + " " * 50_000 + "x",
        "[S1]" + " " * 50_000 + "x.",
        "as stated in" + " " * 50_000 + "x",
        "**" + " " * 50_000 + "x",
    ],
)
def test_e8_linear_on_long_runs_of_spaces(line):
    started = time.perf_counter()
    answer_sections.label_line(line)
    answer_sections.clause_numbers(line)
    answer_sections.resolves("7.4", [{"text": line}])
    answer_sections.without_citations(line, answer._QUOTED_CITATION)
    answer_sections.obligation_or_quote(line)
    answer._ONLY_CITATIONS_PUNCT.match(line)
    assert time.perf_counter() - started < 0.1


# ------------------------------------------------------------------------------------------------------------ E9

NOTICE = '[S1 "submit the inspection plan within 30 days"]'


@pytest.mark.parametrize(
    "text",
    [
        f"[Evidence: verified contract fact]\nThe plan is due within 30 days {NOTICE}.\n\n**Plan timing {NOTICE}**\nSending it late has no effect on the claim.",
        f"[Evidence: verified contract fact]\nThe penalty is 55%.\nSending it late has no effect on the claim.\nItem | Value\n---|---\nTime | 30 days {NOTICE}",
        f"[Evidence: verified contract fact]\nThe penalty is 55%.\n\n| Item | Value |\n|---|---|\n| Time | 30 days {NOTICE} |\n| Sending it late | has no effect |",
        f"[Evidence: verified contract fact]\nThe penalty is 55%.\n\n| Item | Value |\n|---|---|\n| Time | 30 days {NOTICE} |\n| Sending it late | has no effect [Schedule B] |",
        f"[Evidence: verified contract fact]\nThe penalty is 55%.\nThe plan is due within 30 days {NOTICE}.\n```\nSending it late has no effect\n```",
        f"[Evidence: verified contract fact]\nThe penalty is 55%.\nThe plan is due within 30 days {NOTICE}. Sending it late has no effect on the claim.",
        f"[Evidence: verified contract fact]\nThe penalty is 55%.\nSending it late | early has no effect.\n| Item | Value |\n|---|---|\n| Time | 30 days {NOTICE} |",
        f"[Evidence: verified contract fact]\nThe penalty is 55%.\nSending it late has no effect on the claim.\n| Item | Value |\n|---|---|\n| Time | 30 days {NOTICE} |",
    ],
)
def test_e9_a_proof_never_reaches_the_words_beside_it(text):
    # a bold line with a source begins its own part, and the words above a table are not of the table (review of 25 Dec 2026)
    clean, verification, _claims, _removed = answer.verify_claims(text, P, evidence_labels=True)
    lines = clean.splitlines()
    at = next(i for i, line in enumerate(lines) if "Sending it late" in line)
    over = [s for s in verification["evidence_labels"]["sections"] if s["line"] <= at <= s["until"]]
    assert over and not over[-1]["label"].startswith("verified"), over


def test_e9_a_proved_line_and_a_fully_cited_table_keep_their_proof():
    text = f"[Evidence: verified contract fact]\nThe penalty is 55%.\n**Yes.** The plan is due within 30 days {NOTICE}.\n\n| Item | Value |\n|---|---|\n| Time | 30 days {NOTICE} |"
    _clean, verification, _claims, _removed = answer.verify_claims(text, P, evidence_labels=True)
    assert [s["label"] for s in verification["evidence_labels"]["sections"]] == ["unverified, needs confirmation", "verified contract fact"]


def test_e9_a_table_rule_is_read_at_once_whatever_its_length():
    started = time.perf_counter()
    answer_sections.table_rows(["| a |", "|" + "   |" * 30 + " x"])
    answer_sections.table_rows(["| a |", "| -- " + "|   " * 60 + " x"])
    assert time.perf_counter() - started < 0.1


@pytest.mark.parametrize(
    "text, whole",
    [
        ('Within the plan comes [S1 "the inspection plan"], then the inspection.', "comes \u201cthe inspection plan\u201d [S1], then the inspection."),
        ('In this Schedule the plan is titled [S1 "the inspection plan"].', "titled \u201cthe inspection plan\u201d [S1]."),
        ('The pump inspection plan is due within 30 days [S1 "within 30 days"].', "within 30 days [S1]."),
        ('The plan is due within 30 days as stated in [S1 "within 30 days"].', "as stated in [S1]."),
    ],
)
def test_e9_words_are_never_cut_out_of_a_sentence(text, whole):
    # "After the Letter of Intent comes [60], then Schedule A" left out the paper that ranks third (live, 25 Dec 2026)
    clean, _verification, _claims, _removed = answer.verify_claims(text, P, evidence_labels=True)
    assert whole in clean, clean


def test_e9_many_citations_in_a_row_are_read_at_once():
    began = time.monotonic()
    assert not answer_sections.needs_words("The plan comes " + "[S1] , and " * 5000 + "and it is late")
    assert answer_sections.needs_words('It comes [S1 "Schedule X"], [S2 "Schedule Y"] and ')
    assert not answer_sections.needs_words("The plan that the Contract names", "the plan that the contract names")  # said already
    assert time.monotonic() - began < 1
