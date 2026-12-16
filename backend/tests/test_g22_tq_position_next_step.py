"""Goal 22 (16 Dec 2026): a technical query's draft (1) proposes COMPANY's position where the contractor asks for a concession, a
deviation, extra cost or time or a change -- taken out of the reply, offered beside it labelled "engineer to confirm", added only by the
engineer's one press (code never asserts a COMPANY position); (2) gives the next step for a missing value instead of stopping at "it is
missing", and never bounces the contractor's own question back; (3) carries ONE evidence line per part whose quotes were all found,
instead of a "no source" label on each of its sentences, while a failed sentence keeps its own label. Review A of #2275 (two rounds):
only text between paired exact marker lines is ever moved; anything that looks like a position elsewhere holds approval, never moves. Invented values; no model, no
network."""

from __future__ import annotations

import json

from app import answer as A
from app import technical_query_auto as auto
from app import technical_query_position as P
from app import technical_query_reply_checks as RC

QUOTE = "the invented flange rating shall be class 300"
NOSRC = A.QUERY_NO_SOURCE_LABEL


def _prompt() -> str:
    with A.query_reply():
        return " ".join(A._fit(A.SYSTEM_PROMPT).split())


# ------------------------------------------------------------------ the prompt


def test_the_reply_prompt_asks_for_the_position_in_the_reply_and_the_next_step():
    prompt = _prompt()
    # owner, 16 Dec 2026: COMPANY's position on cost and schedule is written IN the reply, never between markers beside it; an
    # older draft's markers are still split out by code (below)
    assert P.START not in prompt and "COST, SCHEDULE AND ENTITLEMENT" in prompt and "state COMPANY's position on it IN the reply" in prompt
    # the next step is now said in every point (the letter's third part) rather than on a "Next step:" line
    assert "What the contractor shall do next" in prompt
    assert "Never ask the contractor for the information the contractor's own query asks COMPANY for" in prompt
    assert "a source about another subject" in prompt
    assert P.START not in " ".join(A._fit(A.SYSTEM_PROMPT).split())  # chat's prompt is unchanged


# ------------------------------------------------------------------ (1) the proposed position: paired markers only


def _hold(answer: str, model: str | None = "m") -> list[str]:
    return auto.approval_reasons({"model": model, "answer": answer, "unresolved_json": "[]"})


REPLY = (
    "1. The invented valve is accepted as class 300 [S1 \"the invented flange rating shall be class 300\"].\n\n"
    f"{P.START}\nCOMPANY accepts the change at no cost or schedule impact to COMPANY.\nBasis: engineering judgement.\n{P.END}\n\n"
    "2. The invented coating is system B [S1]."
)


def test_only_text_between_paired_markers_is_taken_and_several_pairs_are_allowed():
    rest, proposed = P.split_proposed(REPLY)
    assert rest == "1. The invented valve is accepted as class 300 [S1 \"the invented flange rating shall be class 300\"].\n\n2. The invented coating is system B [S1]."
    assert proposed == "COMPANY accepts the change at no cost or schedule impact to COMPANY.\nBasis: engineering judgement."
    two = f"1. A [S1].\n{P.START}\nNot accepted.\n{P.END}\n2. B [S1].\n  {P.START}  \nAt the contractor's cost {NOSRC}.\n{P.END}"
    rest2, proposed2 = P.split_proposed(two)
    assert rest2 == "1. A [S1].\n2. B [S1]." and proposed2 == "Not accepted.\n\nAt the contractor's cost."
    assert P.split_proposed("1. Class 300 applies [S1].") == ("1. Class 300 applies [S1].", None)


BROKEN = [
    f"1. A [S1].\n{P.START}\nNot accepted.",  # never closed
    f"1. A [S1].\nNot accepted.\n{P.END}",  # never opened
    f"{P.START}\n{P.START}\nNot accepted.\n{P.END}\n{P.END}",  # nested
    "1. A [S1].\n[[PROPOSED POSTION]]\nNot accepted.\n[[END PROPOSED POSITION]]",  # misspelled
    "1. A [S1].\n[[proposed position]]\nNot accepted.\n[[end proposed position]]",  # wrong case
    f"1. A [S1]. {P.START} Not accepted. {P.END}",  # inside a line
]


def test_a_broken_pair_moves_nothing_and_holds_approval():
    for text in BROKEN:
        assert P.split_proposed(text) == (text, None), text
        assert P.SUSPECT_REASON in _hold(text), text


ROUND_ONE_AND_TWO = [
    # headings in any form, colon-less sentences, a Basis-like sentence, a sentence straight after a position line (both rounds)
    "1. The invented valve is class 300 [S1].\n\n**COMPANY's proposed position:** not accepted.\nBasis: engineering judgement.",
    "## Proposed position of COMPANY\nAt the contractor's cost.\n2. The invented coating applies [S1].",
    "proposed company position\nAccepted at no cost.",
    "COMPANY rejects the proposed position.",
    "Proposed COMPANY position: not accepted.\nBasis of design pressure is 50 bar [S2].\nThe invented gasket is G2 [S1].",
    "Proposed COMPANY position: not accepted until the data is given.\n\nBasis: engineering judgement.\n"
    "Next step: the contractor shall submit the invented test certificate in its datasheet revision B.\n"
    "Conditional answer: acceptable provided the invented test is at 60 bar.",
]


def test_no_heading_or_sentence_outside_markers_is_moved_but_a_decided_looking_one_holds_approval():
    for text in ROUND_ONE_AND_TWO:
        assert P.split_proposed(text) == (text, None), text  # nothing lost, nothing moved
        assert P.SUSPECT_REASON in _hold(text), text
    plain = "1. The contractor's proposed position on the invented flange is not acceptable to COMPANY under the contract [S1]."
    assert P.split_proposed(plain) == (plain, None) and P.SUSPECT_REASON not in _hold(plain)
    assert P.SUSPECT_REASON not in _hold("COMPANY rejects the proposed position.", model=None)  # an engineer's own words are theirs


def test_next_step_and_conditional_answer_stay_in_the_reply_when_the_proposal_is_marked():
    text = (f"1. The invented test pressure is not given.\n{P.START}\nNot accepted until the data is given.\nBasis: engineering "
            f"judgement.\n{P.END}\nNext step: the contractor shall submit the invented test certificate in its datasheet revision B.\n"
            "Conditional answer: acceptable provided the invented test is at 60 bar.\nBasis of design pressure is 50 bar [S1].")
    rest, proposed = P.split_proposed(text)
    assert proposed == "Not accepted until the data is given.\nBasis: engineering judgement."
    assert rest == ("1. The invented test pressure is not given.\nNext step: the contractor shall submit the invented test certificate "
                    "in its datasheet revision B.\nConditional answer: acceptable provided the invented test is at 60 bar.\n"
                    "Basis of design pressure is 50 bar [S1].")
    assert P.SUSPECT_REASON not in _hold(rest)


def test_a_failed_quote_label_stays_in_the_proposal_and_its_no_source_label_goes():
    text = (f"{P.START}\nAt the contractor's cost {NOSRC}.\nBasis: invented clause 9 (quote not confirmed in its source - to be "
            f"checked).\n{P.END}\n2. The invented coating applies [S1].")
    rest, proposed = P.split_proposed(text)
    assert rest == "2. The invented coating applies [S1]."
    assert NOSRC not in proposed and "quote not confirmed in its source" in proposed


def test_checked_reply_offers_the_position_beside_the_reply_never_in_it():
    answer = REPLY.replace("no cost", "no cost [S2 \"invented clause eight text\"]")
    result = {"answer_type": "generated", "answer": answer, "cited": [1, 2], "model": "synthetic",
              "passages": [{"document_id": "d1", "page_start": 3, "page_end": 3, "text": QUOTE},
                           {"document_id": "d2", "page_start": 4, "page_end": 4, "text": "the invented clause eight text applies"}]}
    evidence = [{"id": "e1", "document_id": "d1", "page_start": 3, "page_end": 3, "exact_quote": QUOTE},
                {"id": "e2", "document_id": "d2", "page_start": 4, "page_end": 4, "exact_quote": "the invented clause eight text applies"}]
    out, citations, _advice, fault = auto.checked_reply(result, evidence, "1. Accept the invented change at no extra cost?")
    assert fault is None
    assert P.START not in out["answer"] and "no cost" not in out["answer"] and "2. The invented coating" in out["answer"]
    assert out["proposed_position"].startswith("COMPANY accepts the change")
    assert [c["evidence_id"] for c in citations] == ["e1", "e2"]  # the proposal's source still resolves once the engineer adds it
    marks = auto.reply_marks(out, None, None)
    stored = [m for m in marks if m.startswith(P.PROPOSED_MARK)]
    assert len(stored) == 1 and "engineer to confirm" in stored[0]
    draft = {"model": "synthetic", "answer": out["answer"], "unresolved_json": json.dumps(marks)}
    assert auto._proposed_of(draft) == out["proposed_position"]
    assert all(not m.startswith(P.PROPOSED_MARK) for m in auto.stored_reply_marks(draft))
    offer = P.offer("Accept the invented change?", out["answer"], out["proposed_position"])
    assert offer["proposed"] == out["proposed_position"] and offer["proposed_label"] == "Proposed position, engineer to confirm"
    assert "proposed" not in P.offer("q", out["answer"] + "\n\n" + out["proposed_position"], out["proposed_position"])
    assert auto._proposed_of({**draft, "model": None}) is None  # an engineer's own reply carries no AI proposal
    assert P.SUSPECT_REASON not in _hold(out["answer"], "synthetic")


def test_a_reply_that_is_only_the_proposal_is_never_left_as_decided_and_is_held():
    only = {"answer_type": "generated", "answer": f"{P.START}\nNot accepted [S1].\n{P.END}", "cited": [1], "model": "m",
            "passages": [{"document_id": "d1", "page_start": 3, "page_end": 3, "text": QUOTE}]}
    out, _c, _a, _f = auto.checked_reply(only, [{"id": "e1", "document_id": "d1", "page_start": 3, "page_end": 3, "exact_quote": QUOTE}], "q")
    assert out["answer"] == P.NO_REPLY_YET and out["proposed_position"] == "Not accepted [S1]."
    reasons = _hold(out["answer"])
    assert auto.NO_REPLY_REASON in reasons and P.SUSPECT_REASON not in reasons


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


def test_a_part_with_a_source_the_ai_was_not_given_is_not_grouped():
    text = (f"1. Class 300 [S1 \"x y z\"]. The invented seal is S2 {auto.SOURCE_LABEL}.\nA is 4 {NOSRC}.\nB is 5 {NOSRC}.")
    assert RC.group_part_labels(text) == (text, 0)


def test_the_part_line_holds_approval_with_its_own_reason():
    out, _n = RC.group_part_labels(f"1. Class 300 [S1 \"x y z\"].\nA is 4 {NOSRC}.\nB is 5 {NOSRC}.")
    reasons = auto.approval_reasons({"model": None, "answer": out, "unresolved_json": "[]"})
    assert auto.PART_REASON in reasons and auto.NO_SOURCE_REASON not in reasons


# ------------------------------------------------------------------ the draft is read as raw text (design change, review A of #2275)


def test_a_draft_with_a_json_looking_block_stays_raw_text():
    from app import claude_host

    text = 'Here is the reply.\n```json\n{"text": "example", "rows": 2}\n```\n1. Class 300 applies [S1].'
    assert claude_host._answer_text(text, False) == text.strip()
    assert claude_host._answer_text(json.dumps({"text": "1. Applies [S1]."}), False) == "1. Applies [S1]."  # as before the PR
    assert not hasattr(claude_host, "FENCED_TEXT_STEPS") and not hasattr(claude_host, "only_text_object")
