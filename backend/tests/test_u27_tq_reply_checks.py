# ruff: noqa: F811 - pytest fixtures imported from the ready-query tests are used as parameters
"""A technical query's draft reply is COMPANY's words to a contractor (owner, 27 Nov 2026 12:32 PKT, on the live Queries page: "hard to
read, too much text, some answers look wrong"; lead-4's order). Four checks, `technical_query_reply_checks`: no first-person advice in
the reply, every [Sn] a source the reply was given, a COMPANY position with no source marked, one cost / schedule message. Invented
values; no model."""

from __future__ import annotations

import json

import pytest

from app import db
from app import technical_queries as tq
from app import technical_query_auto as auto
from app import technical_query_jobs as J
from app import technical_query_reply_checks as RC
from app.api import technical_queries as api
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - the autouse database fixture
)
from tests.test_u16_tq_ready import (  # noqa: F401 - the ready-query fixture
    QUOTE,
    _run,
    query,
)

ADVICE = "What I'd do: ask the contractor for the invented coating test record before replying."


# ------------------------------------------------------------------ the checks themselves


def test_first_person_advice_is_cut_out_of_the_reply_and_kept_for_the_engineer():
    reply, advice = RC.split_advice(f"1. Class 300 applies [S1].\n\n**{ADVICE}**\n- Then check the invented rating table.")
    assert reply == "1. Class 300 applies [S1]."
    assert advice.startswith("What I'd do: ask the contractor") and advice.endswith("check the invented rating table.")
    # a numbered answer after the advice stays in the reply; numbered steps inside the advice paragraph go with it
    reply, advice = RC.split_advice(f"1. Class 300 applies [S1].\n{ADVICE}\n1. Ask for the record.\n\n2. Not found in the documents searched.")
    assert reply == "1. Class 300 applies [S1].\n2. Not found in the documents searched." and "Ask for the record." in advice
    # "- **Request 3 ...**" after the advice is the reply again, even as a bullet
    reply, _ = RC.split_advice(f"{ADVICE}\n\n- **Request 3 (invented valve):** Not found in the documents searched.")
    assert reply == "- **Request 3 (invented valve):** Not found in the documents searched."
    assert RC.split_advice("1. Class 300 applies [S1].") == ("1. Class 300 applies [S1].", None)
    for head in ("**What I would do**: ask.", "My recommendation: ask.", "- My advice is to ask."):
        assert RC.split_advice(f"1. Class 300 applies [S1].\n\n{head}")[1], head


def test_the_first_person_is_found_outside_quotes_and_a_numeral_i_is_not_a_person():
    assert RC.first_person("COMPANY has reviewed the request. I recommend a hold point [S1].")
    assert RC.first_person("In my view the rating is too low.")
    assert RC.first_person("We note the request; I'd ask for the record.")
    assert not RC.first_person("COMPANY confirms that Schedule I would apply [S1].")  # a part numeral
    assert not RC.first_person('The standard says "I will not be used" [S1].')  # quoted words are the source's
    assert not RC.first_person("COMPANY has reviewed the invented datasheet [S1].")


def test_every_source_tag_must_be_one_the_reply_was_given():
    given = [{"text": "a"}, {"text": "b"}]
    assert RC.unknown_sources({"answer": "1. Applies [S1].", "cited": [1], "passages": given}) == []
    assert RC.unknown_sources({"answer": "1. Applies [S1] [S3].", "cited": [1], "passages": given}) == [3]  # past the sources given
    assert RC.unknown_sources({"answer": "1. Applies [S2].", "cited": [1], "passages": given}) == [2]  # given but not among its cited
    # the answer lane dropped a tag it did not supply, leaving the sentence with no source: a fault here, never silent
    assert RC.unknown_sources({"answer": "1. Applies.", "cited": [1], "passages": given, "rejected_citations": [7]}) == [7]


def test_a_company_position_with_no_source_is_counted_and_one_with_a_source_is_not():
    assert RC.unsourced_positions("COMPANY accepts the invented deviation.") == 1
    assert RC.unsourced_positions("COMPANY accepts the invented deviation [S1]. COMPANY does not accept the rest.") == 1
    assert RC.unsourced_positions("COMPANY to confirm the invented position.") == 0  # leaves it open
    assert RC.unsourced_positions('The contractor writes "COMPANY accepts" in its letter.') == 0  # quoted


def test_the_old_cost_and_schedule_stand_in_goes_since_the_page_offers_companys_sentence():
    assert RC.drop_cost_standin("1. Class 300 applies [S1].\n\nCOMPANY to confirm the cost and schedule position.") == "1. Class 300 applies [S1]."
    assert RC.drop_cost_standin("1. Applies [S1]. **COMPANY to confirm the cost and schedule position.**") == "1. Applies [S1]."
    from app import answer as A

    with A.query_reply():
        prompt = " ".join(A._fit(A.SYSTEM_PROMPT).split())
    # the AI states COMPANY's position in the reply itself, resting it on its clause (owner, 16 Dec 2026), never the stand-in
    assert "COMPANY to confirm the cost and schedule position" not in prompt and "state COMPANY's position on it IN the reply" in prompt
    assert "Never write \"I\" and never \"What I'd do\"" in prompt


# ------------------------------------------------------------------ the two ways a draft is written


def _answers(monkeypatch, *answers):
    left = list(answers)
    calls = []
    base = {"answer_type": "generated", "cited": [1], "model": "synthetic-local",
            "passages": [{"document_id": "d1", "page_start": 3, "page_end": 3, "text": QUOTE}]}  # fmt: skip

    def fake(_q, **_k):
        calls.append(1)
        return {**base, **left.pop(0)} if len(left) > 1 else {**base, **left[0]}

    monkeypatch.setattr("app.answer.answer", fake)
    return calls


def test_a_system_draft_keeps_its_reply_and_puts_the_advice_beside_it(query, monkeypatch):
    item, scope, _asked = query
    _answers(monkeypatch, {"answer": f"1. Class 300 applies [S1].\n\nCOMPANY to confirm the cost and schedule position.\n\n{ADVICE}"})
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    got = tq.get(item["id"], "u1", False, False)
    assert [d["answer"] for d in got["drafts"]] == ["1. Class 300 applies [S1]."]  # no advice, no stand-in
    assert any(m.startswith(RC.ADVICE_MARK) and "coating test record" in m for m in json.loads(got["drafts"][-1]["unresolved_json"]))


def test_a_draft_that_speaks_as_i_is_written_again_once_then_kept_labelled_and_never_approved(query, monkeypatch):
    item, scope, _asked = query
    calls = _answers(monkeypatch, {"answer": "1. I recommend class 300 [S1]."}, {"answer": "1. Class 300 applies [S1]."})
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    assert len(calls) == 2 and [d["answer"] for d in tq.get(item["id"], "u1", False, False)["drafts"]] == ["1. Class 300 applies [S1]."]
    calls = _answers(monkeypatch, {"answer": "1. I recommend class 300 [S1]."})
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=?", (item["id"],))
    # owner, 6 Dec 2026, goals first: kept and labelled, never hidden; the approval still refuses it while it speaks as "I"
    assert auto.write_draft(item["id"], frozenset({"d1"}), "u1", False, False) is None and len(calls) == 2
    got = tq.get(item["id"], "u1", False, False)
    draft = got["drafts"][-1]
    assert draft["answer"] == "1. I recommend class 300 [S1]." and RC.FIRST_PERSON_MARK in json.loads(draft["unresolved_json"])
    evidence = got["evidence"][0]  # kept and confirmed: only the first person stands in the way
    tq.update_evidence(item["id"], evidence["id"], "verified", "current", None, "u1", "u1", False, False, reviewer=True)
    with db.connect() as conn:
        conn.execute("UPDATE document_classification SET confirmed_by='u1' WHERE document_id='d1'")
    with pytest.raises(ValueError, match="speaks as"):
        tq.decide(item["id"], "approve", "u1", None, draft["id"], "u1", False, False, reviewer=True)


def test_a_draft_whose_only_words_are_advice_is_not_a_reply(query, monkeypatch):
    item, scope, _asked = query
    _answers(monkeypatch, {"answer": ADVICE})
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    got = tq.get(item["id"], "u1", False, False)
    assert got["drafts"] == [] and got["ready"]["draft_note"] == RC.FIRST_PERSON_NOTE


def _approve(item):
    """Approve the latest draft once its evidence is kept and confirmed: only the reply's own labels stand in the way."""
    got = tq.get(item["id"], "u1", False, False)
    tq.update_evidence(item["id"], got["evidence"][0]["id"], "verified", "current", None, "u1", "u1", False, False, reviewer=True)
    with db.connect() as conn:
        conn.execute("UPDATE document_classification SET confirmed_by='u1' WHERE document_id='d1'")
    got = tq.get(item["id"], "u1", False, False)
    return got, lambda: tq.decide(item["id"], "approve", "u1", None, got["drafts"][-1]["id"], "u1", False, False, reviewer=True)


def test_a_draft_that_named_a_source_it_was_not_given_is_kept_labelled_shown_and_never_approved(query, monkeypatch):
    item, scope, _asked = query
    calls = _answers(monkeypatch, {"answer": "1. Class 300 applies [S1]. The test is waived [S4].", "rejected_citations": [4]})
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    got = tq.get(item["id"], "u1", False, False)
    assert len(calls) == 2  # written again once first
    draft = got["drafts"][-1]
    # the claim stays findable: its invented mark is replaced by a visible label, as a false quote is
    assert draft["answer"] == f"1. Class 300 applies [S1]. The test is waived {auto.SOURCE_LABEL}."
    marks = got["ready"]["marks"]  # what the screen shows, not only what was stored
    assert any(m.startswith("The AI named unknown sources (source 4)") for m in marks)
    got, approve = _approve(item)
    with pytest.raises(ValueError) as held:
        approve()
    assert str(held.value) == auto.SOURCE_HOLD
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=?", (item["id"],))
    out = api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))  # the route keeps it the same way
    assert "[S4]" not in out["drafts"][-1]["answer"] and auto.SOURCE_LABEL in out["drafts"][-1]["answer"]
    assert any("(source 4)" in m for m in json.loads(out["drafts"][-1]["unresolved_json"]))


def test_a_bare_yes_is_kept_shown_and_never_approved(query, monkeypatch):
    item, scope, _asked = query
    _answers(monkeypatch, {"answer": "1. Yes.\n2. Class 300 applies [S1]."})
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    got = tq.get(item["id"], "u1", False, False)
    draft = got["drafts"][-1]
    assert draft["answer"].startswith("1. Yes.") and auto.BARE_MARK in got["ready"]["marks"]
    got, approve = _approve(item)
    with pytest.raises(ValueError) as held:
        approve()
    assert str(held.value) == auto.BARE_HOLD


def test_an_engineers_own_bare_reply_is_approved_and_still_marked(query, monkeypatch):
    """A bare "Yes" the engineer writes (or keeps by editing) is a human decision: marked, never held (label, never block)."""
    item, scope, _asked = query
    _answers(monkeypatch, {"answer": "1. Yes.\n2. Class 300 applies [S1]."})
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    tq.add_draft(item["id"], "1. Yes.\n2. Class 300 applies [S1].", [], [], "u1", "u1", False, False)  # the engineer's own
    got, approve = _approve(item)
    assert not got["drafts"][-1]["model"] and auto.BARE_MARK in got["ready"]["marks"]
    approve()
    assert tq.get(item["id"], "u1", False, False)["status"] == "approved"


def test_the_stored_marks_of_the_labelled_faults_are_read_back():
    stored = [auto.UNKNOWN_SOURCE_MARK.format(tags="S9"), auto.BARE_MARK, RC.FIRST_PERSON_MARK]
    got = auto.stored_reply_marks({"model": "local", "unresolved_json": json.dumps(stored)})
    assert got == stored[:2]  # the first person is worked out fresh by `ready` (`stored_first_person`)


def test_the_approval_hold_reads_the_label_whoever_wrote_it_and_clears_when_it_is_gone():
    assert auto.approval_hold({"model": None, "answer": "Rating is class 300 (Source not given to the AI \u2013 to be checked)."}) == auto.SOURCE_HOLD
    assert auto.approval_hold({"model": "local", "answer": "1. No.\n2. Rating is class 300 [S1]."}) == auto.BARE_HOLD
    assert auto.approval_hold({"model": None, "answer": "1. No.\n2. Rating is class 300 [S1]."}) is None  # the engineer's own
    assert auto.approval_hold({"model": None, "answer": "1. No: the clause asks for class 300 [S1]."}) is None
    marked = json.dumps([auto.UNKNOWN_SOURCE_MARK.format(tags="S9")])
    assert auto.approval_hold({"model": "local", "answer": "Rating is class 300.", "unresolved_json": marked}) == auto.SOURCE_HOLD


def test_kept_attempt_keeps_the_one_with_fewer_whole_reply_labels():
    one, two = ({"fault_marks": ["a"]}, [], None, None), ({"fault_marks": ["a", "b"]}, [], None, None)
    plain = ({}, [], None, None)
    assert auto.kept_attempt(two, one) is one and auto.kept_attempt(one, two) is one
    assert auto.kept_attempt(one, plain) is plain and auto.kept_attempt(plain, one) is plain
    assert auto.kept_attempt(None, one) is one


def test_the_source_marks_replaced_are_only_the_ones_named_and_the_regex_is_bounded():
    import time

    lab = auto.SOURCE_LABEL
    assert auto.label_tags("A [S1]. B [S4, p. 2]. C [S12].", [4, 12]) == f"A [S1]. B {lab}. C {lab}."
    t = time.perf_counter()
    auto.label_tags(" " * 50000 + "x" + "[S" * 5000, [1])
    auto.approval_hold({"model": None, "answer": " " * 50000 + "x(source not given" + " " * 50000})
    assert time.perf_counter() - t < 0.1


def test_the_generate_route_cuts_the_advice_and_marks_an_unsourced_company_position(query, monkeypatch):
    item, scope, _asked = query
    _answers(monkeypatch, {"answer": "1. Class 300 applies [S1]."})
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    _answers(monkeypatch, {"answer": f"1. Class 300 applies [S1]. COMPANY accepts the invented deviation.\n\n{ADVICE}"})
    api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
    draft = tq.get(item["id"], "u1", False, False)["drafts"][-1]
    # o14 22 Dec 2026 (live read): the unsourced COMPANY position is also LABELLED in the reply (never kept in the letter as fact)
    from app.technical_query_unsupported import POSITION_LABEL

    assert draft["answer"] == f"1. Class 300 applies [S1]. COMPANY accepts the invented deviation. {POSITION_LABEL}"
    unresolved = json.loads(draft["unresolved_json"])
    assert RC.UNSOURCED_MARK in unresolved and any(m.startswith(RC.ADVICE_MARK) for m in unresolved)


def test_an_older_ai_draft_that_speaks_as_i_is_marked_and_never_approved(query):
    item, scope, _asked = query
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    with db.connect() as conn:  # a draft kept before these checks
        conn.execute("UPDATE query_drafts SET answer=? WHERE query_id=?", (f"1. Class 300 applies [S1].\n\n{ADVICE}", item["id"]))
    evidence = tq.get(item["id"], "u1", False, False)["evidence"][0]  # kept and confirmed: only the first person stands in the way
    tq.update_evidence(item["id"], evidence["id"], "verified", "current", None, "u1", "u1", False, False, reviewer=True)
    with db.connect() as conn:
        conn.execute("UPDATE document_classification SET confirmed_by='u1' WHERE document_id='d1'")
    got = tq.get(item["id"], "u1", False, False)
    assert RC.FIRST_PERSON_MARK in got["ready"]["marks"]
    with pytest.raises(ValueError, match="speaks as"):
        tq.decide(item["id"], "approve", "u1", None, got["drafts"][-1]["id"], "u1", False, False, reviewer=True)
    assert not RC.stored_first_person({"model": None, "answer": ADVICE})  # an engineer's own reply is the engineer's


# ------------------------------------------------------------------ builder H's table of the 34 queries (27 Nov 2026)


def test_a_bold_numbered_heading_or_a_request_label_keeps_its_number_through_the_figure_check():
    """Fault 4: "**3. Title**" lost "**3. " (its 3 was checked as a figure and removed), and a "Request 3:" line whose source prints no
    3 lost its whole answer. The number of a list marker or request label is a label, never a figure; an invented figure still goes."""
    from app import answer as A

    passages = [{"text": "Invented clause: the flange rating shall be class 300.", "page_start": 1, "page_end": 1}]
    for kept in ("**3. Flange rating**\nCOMPANY confirms class 300 [S1].", "**1. Flange rating:** COMPANY confirms class 300 [S1].",
                 "- **Request 3 (invented valve):** COMPANY confirms class 300 [S1].", "Items 1 and 2: COMPANY confirms class 300 [S1]."):
        assert A.ground_numbers(kept, passages)[0] == kept, kept
    for gone in ("1. The limit is 400 [S1].", "**2. Rating:** the limit is 400 [S1].", "Request 3: the limit is 400 [S1]."):
        assert "400" not in A.ground_numbers(gone, passages)[0], gone


def test_a_reply_cut_off_mid_sentence_or_with_a_bare_no_is_not_shown():
    assert RC.cut_off({"answer": "1. Class 300 applies [S1].", "truncated": True})
    assert RC.cut_off({"answer": "1. Class 300 applies [S1].\n2. The invented test is required by the"})
    assert not RC.cut_off({"answer": "1. Class 300 applies [S1].\n2. See Schedule B, clause 7.2"})
    assert RC.bare_answer("1. **No.**\n2. Class 300 applies [S1].") and RC.bare_answer("No.")
    assert not RC.bare_answer("No. The invented datasheet does not state a rating [S1].")


def test_a_cost_or_schedule_position_leaves_the_reply_whether_it_has_a_source_or_not():
    """The owner, 23 Dec 2026: a source beside it does not show who pays here, so a person confirms every such position."""
    reply, moved = RC.split_unsourced_cost("1. Class 300 applies [S1]. COMPANY will issue a change order for the extra cost.")
    assert reply == "1. Class 300 applies [S1]." and moved == "COMPANY will issue a change order for the extra cost."
    sourced = "1. Under the invented clause a change order covers the extra cost [S2]."
    assert RC.split_unsourced_cost(sourced) == ("", sourced[3:])
    assert RC.split_unsourced_cost("1. The pipe is schedule 80 [S1].")[1] is None  # a pipe schedule is not a schedule position
    from app.technical_query_position import POSITION_LINE, offer

    assert offer("Who pays the extra cost?", sourced) == {"line": POSITION_LINE, "hint": None, "reply_speaks": True}  # one message
    assert offer("Who pays the extra cost?", "1. Class 300 applies [S1].")["hint"] and not offer("x", "y")["reply_speaks"]


def test_a_long_question_is_cut_after_a_whole_word_with_a_plain_sentence():
    from app.technical_query_items import ITEM_CUT, cut_whole_words

    assert cut_whole_words("invented words here", 11, ITEM_CUT) == "invented" + ITEM_CUT  # never "invented wo"
    assert cut_whole_words("short", 11, ITEM_CUT) == "short"
    assert "cut here" not in ITEM_CUT and ITEM_CUT.endswith("is in the email files.")


def test_a_cost_sentence_with_no_source_stays_in_a_system_draft_and_is_said_beside_it(query, monkeypatch):
    item, scope, _asked = query
    _answers(monkeypatch, {"answer": "1. Class 300 applies [S1].\n\nCOMPANY accepts the extra cost and an extension of time."})
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    draft = tq.get(item["id"], "u1", False, False)["drafts"][-1]
    # owner, 16 Dec 2026: the AI's cost / schedule position stays in its reply (highlighted in the letter), never moved beside it
    assert "COMPANY accepts the extra cost and an extension of time." in draft["answer"]
    assert any(m.startswith(RC.COST_KEPT_MARK) for m in json.loads(draft["unresolved_json"]))


# ------------------------------------------------------------------ builder H's replay of #1992 over the 34 stored live replies


def test_a_coating_schedule_is_not_a_cost_or_schedule_position():
    """Row 16 of H's table: a reply that confirms which coating SCHEDULE applies states no cost or time position."""
    plain = "1. COMPANY confirms that the invented coating schedule applies [S1]."
    assert not RC.states_cost(plain) and RC.split_unsourced_cost("1. COMPANY confirms the invented coating schedule.")[1] is None
    assert RC.states_cost("1. There is no impact on the schedule [S2].")
    assert RC.split_unsourced_cost("1. The contractor may claim additional time.") == ("", "The contractor may claim additional time.")
    assert RC.split_unsourced_cost("1. Class 300 applies [S1]. The contractor may claim additional time.")[0] == "1. Class 300 applies [S1]."


def test_a_no_that_means_not_found_is_a_bare_answer_too():
    assert RC.bare_answer("No. The provided documents do not contain the invented rating.")
    assert RC.bare_answer("1. **No.** The documents searched do not state it.")
    assert not RC.bare_answer("No. The invented datasheet gives class 300 [S1].")  # a real answer after "No."
    assert not RC.bare_answer("No. The invented datasheet does not state a rating [S1].")  # sourced: an answer, not "not found"


def test_a_question_found_on_the_form_is_cut_after_a_whole_word():
    from app import technical_query_questions as Q

    assert "cut here" not in Q.CUT and Q.CUT.endswith("The rest of the question is in the email files.")


# ------------------------------------------------------------------ fault 2: a cited source that may not say its sentence (a mark only)


def _local_ai(monkeypatch, answer):
    calls = []

    def fake(system, prompt, **kw):
        calls.append(kw.get("preference"))
        if isinstance(answer, Exception):
            raise answer
        return {"response": answer}

    monkeypatch.setattr("app.chat_model.generate", fake)
    return calls


def test_a_source_that_shares_the_sentences_words_is_not_judged(monkeypatch):
    from app import technical_query_source_fit as F

    calls = _local_ai(monkeypatch, "NONE")
    assert F.marks("1. The flange rating shall be class 300 for the invented header [S1].",
                   {1: "Invented clause 4.1: the flange rating shall be class 300 for the invented header."}) == []
    assert calls == []  # enough key words in the source: no AI call at all


def test_a_source_about_something_else_is_marked_when_the_ai_cannot_show_the_words(monkeypatch):
    from app import technical_query_source_fit as F

    sentence = "1. The pump casing hydrotest pressure is one and a half times the design pressure [S2]."
    invoices = {2: "Invented clause 9.2: invoices are paid within thirty days of receipt by the paying office."}
    calls = _local_ai(monkeypatch, "NONE")
    assert F.marks(sentence, invoices) == [F.MARK.format(tags="source 2")]
    assert calls == ["local"]  # the AI on this computer only, never Claude
    _local_ai(monkeypatch, "invoices are paid within thirty days")  # words that are in the source, but say nothing of the claim
    assert F.marks(sentence, invoices) == []  # shown words in the source: no mark (the measured rule)
    _local_ai(monkeypatch, "the hydrotest pressure is 1.5 times")  # words NOT in the source: not shown
    assert F.marks(sentence, invoices) == [F.MARK.format(tags="source 2")]


def test_a_judge_that_did_not_answer_is_said_never_taken_as_a_pass(monkeypatch):
    from app import technical_query_source_fit as F

    _local_ai(monkeypatch, RuntimeError("down"))
    assert F.marks("1. The pump casing hydrotest pressure is one and a half times the design pressure [S2].",
                   {2: "Invented clause 9.2: invoices are paid within thirty days."}) == [F.NOT_CHECKED]
    assert F.marks("1. Not found in the documents searched [S1].", {1: "anything"}) == []  # a not-found sentence is not judged


def test_the_mark_reaches_a_system_draft(query, monkeypatch):
    from app import technical_query_source_fit as F

    item, scope, _asked = query
    _answers(monkeypatch, {"answer": "1. The pump casing hydrotest pressure is one and a half times the design pressure [S1]."})
    _local_ai(monkeypatch, "NONE")
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    draft = tq.get(item["id"], "u1", False, False)["drafts"][-1]
    assert draft["answer"].startswith("1. The pump casing")  # never changed or stopped
    assert F.MARK.format(tags="source 1") in json.loads(draft["unresolved_json"])


def test_a_coating_schedule_in_the_question_is_not_money_or_time():
    """H's replay of #1992, row 16: the hint said "money or time" because the question named a Coating Schedule."""
    from app.technical_query_position import raises_cost

    assert not raises_cost("Confirm the Coating Schedule for the invented tank.")
    assert not raises_cost("Please confirm the invented valve schedule.")
    assert not raises_cost("Confirm the coating-schedule.") and not raises_cost("Confirm the coating  schedule.")  # hyphen, two spaces
    assert raises_cost("Extra man-hours are needed.") and raises_cost("A 14-day delay.")  # a hyphen read as a space keeps these
    assert raises_cost("Will this affect the schedule?") and raises_cost("The schedule slips by two weeks.")


# ------------------------------------------------------------------ a stopped rewrite never leaves an old reply looking current (A's scope of fault 2)


def test_an_older_ai_reply_whose_rewrite_was_stopped_is_said_to_be_old(query, monkeypatch):
    item, scope, _asked = query
    _answers(monkeypatch, {"answer": "1. Class 300 applies [S1]."})
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    assert tq.get(item["id"], "u1", False, False)["ready"]["draft_old"] is False  # today's draft: current
    with db.connect() as conn:  # the reply was written before today's checks
        conn.execute("UPDATE query_drafts SET prompt_version='system-draft-2' WHERE query_id=?", (item["id"],))
        conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=?", (item["id"],))
    _answers(monkeypatch, {"answer": ADVICE})  # today's rewrite is stopped (its only words are advice: no reply to keep)
    assert auto.write_draft(item["id"], frozenset({"d1"}), "u1", False, False) == RC.FIRST_PERSON_NOTE
    ready = tq.get(item["id"], "u1", False, False)["ready"]
    assert ready["draft"] == "ready" and ready["draft_old"] is True and ready["draft_note"] == RC.FIRST_PERSON_NOTE
    _answers(monkeypatch, {"answer": "1. Class 300 applies [S1]."})  # a rewrite that succeeds: current again
    assert auto.write_draft(item["id"], frozenset({"d1"}), "u1", False, False) is None
    assert tq.get(item["id"], "u1", False, False)["ready"]["draft_old"] is False


# ---- 2 Dec 2026 (independent score of TQ round 3): headings lost with a cost sentence; a lone "**" left behind (invented text)


def test_a_heading_stays_when_the_unsourced_cost_sentence_after_it_is_taken_out():
    from app import technical_query_reply_checks as R

    reply, moved = R.split_unsourced_cost("**2. Turning radius** The CONTRACTOR shall bear any additional cost and schedule impact. COMPANY notes it.")
    assert reply == "**2. Turning radius** COMPANY notes it." and moved.startswith("The CONTRACTOR shall bear")


def test_a_sentence_ending_inside_bold_is_its_own_sentence():
    from app import technical_query_reply_checks as R

    reply, moved = R.split_unsourced_cost("**1. No cost or schedule impact.** COMPANY accepts the change [S2].\n- Detail line.")
    assert reply == "1. COMPANY accepts the change [S2].\n- Detail line."  # the non-cost sentence stays; no lone "**"
    assert moved == "No cost or schedule impact."


def test_no_lone_bold_marker_is_left_and_a_bold_span_over_a_line_break_stays():
    from app import technical_query_reply_checks as R

    reply, _ = R.split_unsourced_cost("**1.\nCost impact:** The CONTRACTOR shall bear any additional cost.\n- Detail line.")
    assert reply == "1.\n- Detail line."
    reply, _ = R.split_unsourced_cost("**3.\nPipe spacing:** The spacing follows [S1]. There is no cost impact.\n- Detail.")
    assert reply == "**3.\nPipe spacing:** The spacing follows [S1].\n- Detail."


def test_bold_inside_a_sourced_sentence_never_splits_it_and_a_cost_heading_goes_with_its_sentence():
    """Review B of bc9dd102: only a heading that OPENS a line splits off, and only when it holds no cost or position words."""
    from app import technical_query_reply_checks as R

    for sourced in ("No additional cost shall apply per **ISO 9001** Clause 4 [S1].", "No additional cost applies **per CFC** [S1]."):
        assert R.split_unsourced_cost(sourced) == ("", sourced.replace("*", ""))  # moved out whole, never in two halves
    for sourced in ("COMPANY confirms **ISO 9001** Clause 4 applies [S1].", "COMPANY accepts the **Rev B** Drawing as shown [S2]."):
        assert R.unsourced_positions(sourced) == 0
    for headed in ("**No additional cost** COMPANY confirms the contractor bears it.",
                   "**Cost and schedule** No additional cost or delay is accepted."):
        reply, moved = R.split_unsourced_cost(headed)
        assert reply == "" and moved  # the whole line goes, as before: no unsourced position left behind, no bare heading


def test_a_held_draft_logs_only_the_shape_of_its_last_line():
    """2 Dec 2026: a draft held as cut off is logged by the SHAPE of its last line only (no text), so a misfiring check can be
    found again (invented text)."""
    from app import technical_query_reply_checks as R

    shape = R.line_shape("Reply.\nSee the Pump Seal plan 4b in [S2], item c")
    assert shape == "Xxx xxx Xxxx Xxxx xxxx 9x xx [X9], xxxx x"
    assert not any(w in shape for w in ("Pump", "Seal", "plan", "item"))
    assert R.line_shape("Vanne à bille ٣ قطعة") == "Xxxxx x xxxxx 9 xxxx"  # any script, any digit
