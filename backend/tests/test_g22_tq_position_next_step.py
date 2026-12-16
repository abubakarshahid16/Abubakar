"""Goal 22 (16 Dec 2026): a technical query's draft (1) proposes COMPANY's position where the contractor asks for a concession, a
deviation, extra cost or time or a change -- taken out of the reply, offered beside it labelled "engineer to confirm", added only by the
engineer's one press (code never asserts a COMPANY position); (2) gives the next step for a missing value instead of stopping at "it is
missing", and never bounces the contractor's own question back; (3) carries ONE evidence line per part whose quotes were all found,
instead of a "no source" label on each of its sentences, while a failed sentence keeps its own label. Invented values; no model, no
network."""

from __future__ import annotations

import json

from app import answer as A
from app import claude_host
from app import technical_query_auto as auto
from app import technical_query_position as P
from app import technical_query_reply_checks as RC
from app.aim_review.prompts import parse_json

QUOTE = "the invented flange rating shall be class 300"
NOSRC = A.QUERY_NO_SOURCE_LABEL


def _prompt() -> str:
    with A.query_reply():
        return " ".join(A._fit(A.SYSTEM_PROMPT).split())


# ------------------------------------------------------------------ the prompt


def test_the_reply_prompt_asks_for_a_proposed_position_its_basis_and_the_next_step():
    prompt = _prompt()
    assert "Proposed COMPANY position:" in prompt and "Basis:" in prompt and "engineering judgement" in prompt
    assert "never sent as part of it" in prompt
    assert "Next step:" in prompt and "Conditional answer:" in prompt
    assert "Never ask the contractor for the information the contractor's own query asks COMPANY for" in prompt
    assert "A source about another subject" in prompt
    assert "the engineer adds COMPANY's position" in prompt  # the old rule's words stay (test_u27)
    with A.query_reply():
        pass
    assert "Proposed COMPANY position" not in " ".join(A._fit(A.SYSTEM_PROMPT).split())  # chat's prompt is unchanged


# ------------------------------------------------------------------ (1) the proposed position


REPLY = (
    "1. The invented valve is accepted as class 300 [S1 \"the invented flange rating shall be class 300\"].\n\n"
    "**Proposed COMPANY position:** COMPANY accepts the change at no cost or schedule impact to COMPANY.\n"
    "Basis: engineering judgement."
)


def test_split_proposed_takes_the_section_out_of_the_reply():
    rest, proposed = P.split_proposed(REPLY)
    assert "Proposed" not in rest and rest.startswith("1. The invented valve")
    assert proposed == "COMPANY accepts the change at no cost or schedule impact to COMPANY.\nBasis: engineering judgement."
    assert P.split_proposed("1. Class 300 applies [S1].") == ("1. Class 300 applies [S1].", None)


def test_the_section_ends_at_the_next_numbered_request_and_a_failed_quote_label_stays_in_it():
    text = ("### Proposed COMPANY position\nAt the contractor's cost " + NOSRC + ".\nBasis: invented clause 9 "
            "(quote not confirmed in its source - to be checked).\n2. The invented coating applies [S1].")
    rest, proposed = P.split_proposed(text)
    assert rest == "2. The invented coating applies [S1]."
    assert NOSRC not in proposed and "quote not confirmed in its source" in proposed


def test_checked_reply_offers_the_position_beside_the_reply_never_in_it():
    result = {"answer_type": "generated", "answer": REPLY.replace("no cost", "no cost [S2 \"invented clause eight text\"]"),
              "cited": [1, 2], "model": "synthetic",
              "passages": [{"document_id": "d1", "page_start": 3, "page_end": 3, "text": QUOTE},
                           {"document_id": "d2", "page_start": 4, "page_end": 4, "text": "the invented clause eight text applies"}]}
    evidence = [{"id": "e1", "document_id": "d1", "page_start": 3, "page_end": 3, "exact_quote": QUOTE},
                {"id": "e2", "document_id": "d2", "page_start": 4, "page_end": 4, "exact_quote": "the invented clause eight text applies"}]
    out, citations, _advice, fault = auto.checked_reply(result, evidence, "1. Accept the invented change at no extra cost?")
    assert fault is None
    assert "Proposed" not in out["answer"] and "no cost" not in out["answer"]
    assert out["proposed_position"].startswith("COMPANY accepts the change")
    assert [c["evidence_id"] for c in citations] == ["e1", "e2"]  # the proposal's source still resolves once the engineer adds it
    marks = auto.reply_marks(out, None, None)
    stored = [m for m in marks if m.startswith(P.PROPOSED_MARK)]
    assert len(stored) == 1 and "engineer to confirm" in stored[0]
    # read back for the page: offered labelled, never among the marks, gone once the engineer's reply holds it
    draft = {"model": "synthetic", "answer": out["answer"], "unresolved_json": json.dumps(marks)}
    assert auto._proposed_of(draft) == out["proposed_position"]
    assert all(not m.startswith(P.PROPOSED_MARK) for m in auto.stored_reply_marks(draft))
    offer = P.offer("Accept the invented change?", out["answer"], out["proposed_position"])
    assert offer["proposed"] == out["proposed_position"] and offer["proposed_label"] == "Proposed position, engineer to confirm"
    assert P.offer("q", out["answer"] + "\n\n" + out["proposed_position"], out["proposed_position"])["proposed"] is None
    assert auto._proposed_of({**draft, "model": None}) is None  # an engineer's own reply carries no AI proposal


def test_a_reply_that_is_only_the_proposal_is_kept_whole():
    only = {"answer_type": "generated", "answer": "Proposed COMPANY position: not accepted [S1].", "cited": [1], "model": "m",
            "passages": [{"document_id": "d1", "page_start": 3, "page_end": 3, "text": QUOTE}]}
    out, _c, _a, _f = auto.checked_reply(only, [{"id": "e1", "document_id": "d1", "page_start": 3, "page_end": 3, "exact_quote": QUOTE}], "q")
    assert out["answer"].startswith("Proposed COMPANY position") and not out.get("proposed_position")


# ------------------------------------------------------------------ (3) one evidence line per fully-quoted part


def test_a_fully_quoted_part_gets_one_line_and_a_failed_part_keeps_each_label():
    text = (
        "1. The invented rating is class 300 [S1 \"the invented flange rating shall be class 300\"].\n"
        f"The invented pressure is 40 bar {NOSRC}.\nThe invented size is DN 50 {NOSRC}.\nThe invented test is at 60 bar {NOSRC}.\n\n"
        f"2. The invented coating is system B (quote not confirmed in its source - to be checked).\nThe invented thickness is 250 um {NOSRC}.\n"
        f"The invented primer is P1 {NOSRC}.\n"
        f"3. The invented gasket is G2 {NOSRC}.\nThe invented bolt is B7 {NOSRC}."
    )
    out, grouped = RC.group_part_labels(text)
    assert grouped == 3
    part1, part2, part3 = out.split("\n2. ")[0], out.split("\n2. ")[1].split("\n3. ")[0], out.split("\n3. ")[1]
    assert NOSRC not in part1 and part1.count(RC.PART_LABEL_HEAD) == 1 and "3 statements" in part1
    assert part2.count(NOSRC) == 2 and RC.PART_LABEL_HEAD not in part2  # something failed there: each keeps its label
    assert part3.count(NOSRC) == 2 and RC.PART_LABEL_HEAD not in part3  # nothing cited there: each keeps its label
    assert out.count("to be checked") == text.count("to be checked") - 2
    assert RC.group_part_labels(out) == (out, 0)  # run twice: no change


def test_the_part_line_holds_approval_with_its_own_reason():
    out, _n = RC.group_part_labels(f"1. Class 300 [S1 \"x y z\"].\nA is 4 {NOSRC}.\nB is 5 {NOSRC}.")
    reasons = auto.approval_reasons({"model": None, "answer": out, "unresolved_json": "[]"})
    assert auto.PART_REASON in reasons and auto.NO_SOURCE_REASON not in reasons


# ------------------------------------------------------------------ the app lane reads the step's answer (REVIEW.md, 16 Dec 2026)


APP_STYLE = (
    "Here is COMPANY's draft reply.\n```json\n"
    + json.dumps({"text": "1. Class 300 applies [S1].\n\nProposed COMPANY position: not accepted.\nBasis: engineering judgement."})
    + "\n```\nI have answered from the material only."
)


def test_the_draft_step_answer_in_app_style_text_is_read_by_the_lane_reader():
    found = parse_json(APP_STYLE, frozenset({claude_host.TEXT_KEY}))
    assert found and found["text"].startswith("1. Class 300")
    text = claude_host._answer_text(APP_STYLE, False, "technical_query_draft")
    assert text.startswith("1. Class 300") and "```" not in text and "Here is" not in text
    rest, proposed = P.split_proposed(text)
    assert rest == "1. Class 300 applies [S1]." and proposed == "not accepted.\nBasis: engineering judgement."
    # an ordinary JSON answer and a plain string are read as before; chat's step is unchanged
    assert claude_host._answer_text(json.dumps({"text": "plain"}), False, "technical_query_draft") == "plain"
    assert claude_host._answer_text("just words", False, "technical_query_draft") == "just words"
    assert claude_host._answer_text(APP_STYLE, False, "chat") == APP_STYLE.strip()
