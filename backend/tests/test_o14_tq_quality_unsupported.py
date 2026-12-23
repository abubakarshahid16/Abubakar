# ruff: noqa: F811 - pytest fixtures imported from the ready-query tests are used as parameters
"""A SENTENCE THE APP'S OWN CHECK FOUND UNSUPPORTED NEVER STANDS IN THE REPLY AS FACT (independent live read of 22 Dec 2026: 11 of 12
replies kept such sentences; "COMPANY confirms" with no support; an abbreviation given an invented meaning credited to its source).
Labelled in place, never rewritten; approval held until an engineer edits or removes it. Invented values; no model."""

from __future__ import annotations

import json
import re
import time

import pytest

from app import technical_queries as tq
from app import technical_query_auto as auto
from app import technical_query_jobs as J
from app import technical_query_letter as letter
from app import technical_query_unsupported as US
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - the autouse database fixture
)
from tests.test_u16_tq_ready import _run, query  # noqa: F401 - the ready-query fixture

REPLY = ("COMPANY has reviewed the invented request. Clause 7.1 requires invented flange class 300 [S1]. "
         "The invented licensor has approved the invented alternative design for all invented services [S2].")  # fmt: skip


def _without_labels(text: str) -> str:
    for pattern in (US.UNSUPPORTED_LOOSE, US.POSITION_LOOSE, US.ABBREVIATION_LOOSE):
        text = pattern.sub("", text)
    return re.sub(r" +", " ", text).replace(" .", ".").strip()


def test_an_unsupported_sentence_is_labelled_in_place_and_no_word_of_the_ai_changes():
    bad = "The invented licensor has approved the invented alternative design for all invented services [S2]."
    text, marks = US.label(REPLY, [bad], [])
    assert bad + " " + US.UNSUPPORTED_LABEL in text
    assert text.count(US.UNSUPPORTED_LABEL) == 1 and "Clause 7.1 requires invented flange class 300 [S1]. The" in text
    assert _without_labels(text) == REPLY  # labelled, never moved, cut or rewritten
    assert marks and marks[0].startswith(US.MARK_START) and "1 sentence whose source does not say it" in marks[0]
    assert US.label(text, [bad], [])[0].count(US.UNSUPPORTED_LABEL) == 1  # labelled once


def test_a_company_position_with_no_source_is_labelled_one_with_a_source_is_not():
    text, marks = US.label("COMPANY confirms the invented coating is acceptable. COMPANY accepts the invented flange class [S1].", [], [])
    assert "COMPANY confirms the invented coating is acceptable. " + US.POSITION_LABEL in text
    assert "COMPANY accepts the invented flange class [S1]." in text and text.count(US.POSITION_LABEL) == 1
    assert "1 COMPANY position with no source" in marks[0]


def test_an_abbreviation_given_a_meaning_no_source_holds_is_flagged():
    reply = "The invented line needs a PIB (Positive Isolation Barrier) before entry [S1]."
    text, marks = US.label(reply, [], ["Invented clause: provide a PIB before vessel entry."])
    # the AI's own expansion, to be checked (never called unsupported), labelled at the END of its sentence
    assert text == reply + " (meaning of PIB: the AI's expansion, not in the sources - to be checked)"
    assert "abbreviation meaning" in marks[0] and "unsupported" not in text
    # the meaning stands in a source (or the query's own words): nothing said
    assert US.label(reply, [], ["PIB means Positive Isolation Barrier."])[0] == reply
    # the meaning written first, the abbreviation after
    text, _ = US.label("Fit an invented Positive Isolation Barrier (PIB) [S1].", [], [])
    assert text.endswith("(PIB) [S1]. (meaning of PIB: the AI's expansion, not in the sources - to be checked)")


def test_each_label_holds_approval_naming_its_sentence():
    for label, reason in ((US.UNSUPPORTED_LABEL, auto.UNSUPPORTED_REASON), (US.POSITION_LABEL, auto.POSITION_REASON),
                          (US.ABBREVIATION_LABEL.format(abbr="PIB"), auto.ABBREVIATION_REASON)):  # fmt: skip
        draft = {"answer": f"Invented first sentence [S1]. Invented sentence [S1]. {label}", "model": "invented-model",
                 "citations_json": "[]"}  # fmt: skip
        reasons = auto.approval_reasons(draft)
        # its own reason naming WHICH sentence, never doubled as "still marked to be checked"
        assert reasons == [f"{reason}. Point 1: “Invented sentence.”."], reasons
        assert auto.approval_refusal(draft)
    # an engineer who pastes the labelled text back is held the same way
    assert auto.approval_reasons({"answer": f"Typed [S1]. {US.UNSUPPORTED_LABEL}", "model": None}) == [
        f"{auto.UNSUPPORTED_REASON}. Point 1: “Typed.”."]


# ------------------------------------------------------------------ review A of #2329: found on the unlabelled reply, inserted in one pass


@pytest.mark.parametrize("positions", [1, 2, 3])
def test_every_company_position_after_an_unsupported_sentence_is_labelled(positions):
    bad = "The invented spacing is 4 inch [S2]."
    reply = bad + "".join(f" COMPANY confirms the invented spacing number {n}." for n in range(positions))
    text, marks = US.label(reply, [bad], [])
    assert text.count(US.POSITION_LABEL) == positions and text.count(US.UNSUPPORTED_LABEL) == 1
    assert f"{positions} COMPANY position" in marks[0]
    assert bad + " " + US.UNSUPPORTED_LABEL + " COMPANY confirms" in text
    split = letter.split({"answer": text, "model": "invented-model", "citations_json": "[]"}, [])
    flagged = [e["sentence"] for e in split["evidence"] if e.get("flag")]
    assert sum("COMPANY confirms" in s for s in flagged) == positions  # never plain letter text


def test_mixed_kinds_on_one_line_each_get_their_own_label_once():
    bad = "The invented licensor approved the invented design [S1]."
    reply = f"{bad} Company does not accept the invented ESD (Emergency Shut Down) layout. COMPANY accepts the invented ring [S2]."
    text, marks = US.label(reply, [bad], [])
    assert text.count(US.UNSUPPORTED_LABEL) == 1 and text.count(US.POSITION_LABEL) == 1  # lower-case "Company" too
    assert "layout. " + US.POSITION_LABEL + " (meaning of ESD" in text
    assert "ring [S2]." in text and text.endswith("ring [S2].")
    assert US.label(text, [bad], [])[0] == text  # labelled once: a second pass adds nothing


def test_only_an_asking_request_is_spared_and_a_pointed_source_counts_only_when_it_says_so():
    # an ASKING verb: a request to the other party, not a position
    for asked in ("COMPANY requires the CONTRACTOR to state the invented flange rating.",
                  "COMPANY requires the Vendor to provide the invented calculation for the invented nozzle.",
                  "COMPANY requires the CONTRACTOR to provide updated invented datasheets."):
        assert US.label(asked, [], [])[0] == asked
    # a request that sets a value (a number with a unit, a percentage, a material or grade): COMPANY's requirement (review A, round 4)
    for demand in ("COMPANY requires the CONTRACTOR to provide the data sheet value of 5 mm.",
                   "COMPANY requires the CONTRACTOR to provide records of 100% radiography.",
                   "COMPANY requires the CONTRACTOR to provide documents showing a minimum thickness of 12 mm.",
                   "COMPANY requires the CONTRACTOR to submit a 3 mm corrosion allowance.",
                   "COMPANY requires the Vendor to confirm the invented trim is 316L.",
                   "COMPANY requires the CONTRACTOR to provide confirmation that COMPANY accepts the invented deviation."):
        assert US.POSITION_LABEL in US.label(demand, [], [])[0], demand
    # "provide" with a value: COMPANY's requirement (review B of #2329, round 3)
    assert US.POSITION_LABEL in US.label("COMPANY requires the CONTRACTOR to provide a 3 mm corrosion allowance.", [], [])[0]
    assert US.POSITION_LABEL in US.label("COMPANY requires the CONTRACTOR to provide invented 316L trim.", [], [])[0]
    # "requires the CONTRACTOR to use ...": COMPANY's position (review A of #2329, round 2)
    assert US.POSITION_LABEL in US.label("COMPANY requires the CONTRACTOR to use invented 316L for the invented trim.", [], [])[0]
    assert US.POSITION_LABEL in US.label("COMPANY requires an invented hydrotest at site.", [], [])[0]
    assert US.POSITION_LABEL in US.label("company confirms the invented spacing.", [], [])[0]  # lower case too
    # "See [S1]." after a position: labelled unless the source check found [S1] saying it
    pointed = "COMPANY accepts the invented deviation. See [S1]."
    assert US.POSITION_LABEL in US.label(pointed, [], [])[0]
    assert US.label(pointed, [], [], backed=["COMPANY accepts the invented deviation."])[0] == pointed


def test_the_source_check_judges_the_sentence_a_bare_reference_points_from(monkeypatch):
    from app import technical_query_source_fit as fit

    says = {1: "Invented clause 4: COMPANY accepts the invented deviation for the invented flange class."}
    backed: list[str] = []
    marks, unsupported = fit.judge("COMPANY accepts the invented deviation for the invented flange class. See [S1].", says, backed=backed)
    assert backed == ["COMPANY accepts the invented deviation for the invented flange class."] and unsupported == []
    # the source does not say it: the pointed-from sentence is the unsupported one, labelled once (no second position label)
    monkeypatch.setattr(fit, "_shown", lambda claim, source: False)
    other = {1: "Invented clause 9: the invented paint colour is grey."}
    backed = []
    reply = "COMPANY accepts the invented deviation for the invented flange class. See [S1]."
    _m, unsupported = fit.judge(reply, other, backed=backed)
    assert unsupported == ["COMPANY accepts the invented deviation for the invented flange class."] and backed == []
    text, _ = US.label(reply, unsupported, [], backed)
    assert text == ("COMPANY accepts the invented deviation for the invented flange class. " + US.UNSUPPORTED_LABEL + " See [S1].")
    # not judged at all (no AI answered): the position label stays
    monkeypatch.setattr(fit, "_shown", lambda claim, source: None)
    backed = []
    _m, unsupported = fit.judge(reply, other, backed=backed)
    assert US.label(reply, unsupported, [], backed)[0].count(US.POSITION_LABEL) == 1


def test_one_hold_per_sentence_names_every_reason():
    bad = "1. The invented line needs a PIB (Positive Isolation Barrier) before entry [S1]."
    text, _ = US.label(bad + " COMPANY confirms the invented spacing.", [bad], [])
    holds = US.holds(text)
    assert [(h["n"], h["kinds"]) for h in holds] == [(1, [US.UNSUPPORTED, US.ABBREVIATION]), (2, [US.POSITION])]
    assert holds[0]["sentence"] == bad and holds[1]["sentence"] == "COMPANY confirms the invented spacing."
    reasons = auto.approval_reasons({"answer": text, "model": "invented-model", "citations_json": "[]"})
    held = [r for r in reasons if "Point " in r]
    assert held == [
        f"{auto.UNSUPPORTED_REASON} and {auto.ABBREVIATION_REASON[0].lower()}{auto.ABBREVIATION_REASON[1:]}. Point 1: \u201c"
        "1. The invented line needs a PIB (Positive Isolation Barrier) before entry.\u201d.",
        f"{auto.POSITION_REASON}. Point 2: \u201cCOMPANY confirms the invented spacing.\u201d."]
    assert all("\u201c\u201d" not in r for r in reasons)  # never a point named ""


def test_the_letter_shows_the_labelled_sentence_flagged_never_as_plain_fact_and_carries_no_source_marks():
    bad = "The invented licensor has approved the invented alternative design for all invented services [S2]."
    text, _marks = US.label(REPLY, [bad], [])
    split = letter.split({"answer": text, "model": "invented-model", "citations_json": json.dumps([])}, [])
    assert split is not None
    assert "[S" not in split["text"] and "to be checked" not in split["text"]
    flagged = [e for e in split["evidence"] if e.get("flag")]
    assert any("licensor has approved" in e["sentence"] for e in flagged)


def test_the_system_draft_labels_the_sentence_its_source_does_not_say(query, monkeypatch):
    item, scope, _asked = query
    monkeypatch.setattr("app.answer.answer", lambda q, **k: {
        "answer_type": "generated", "model": "synthetic-local", "cited": [1],
        "answer": "1. COMPANY confirms the invented licensor approved the invented alternative compressor design [S1].",
        "passages": [{"document_id": "d1", "page_start": 3, "page_end": 3, "text": "Invented clause 7.1: the flange rating shall be class 300."}]})  # fmt: skip
    monkeypatch.setattr("app.technical_query_source_fit._shown", lambda claim, source: False)  # the judge: the source does not say it
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    draft = tq.get(item["id"], "u1", False, False)["drafts"][-1]
    assert US.UNSUPPORTED_LABEL in draft["answer"]
    marks = json.loads(draft["unresolved_json"])
    assert any(m.startswith(US.MARK_START) for m in marks)
    assert any(r.startswith(auto.UNSUPPORTED_REASON) for r in auto.approval_reasons(draft))
    assert any(m.startswith(US.MARK_START) for m in auto.stored_reply_marks(draft))
    # the one check a letter release calls: False while the hold stands
    assert auto.letter_may_be_released(tq.get(item["id"], "u1", False, False)) is False

    # the held points, read only, one per sentence (the engineer edits the reply to clear them)
    from app.api import technical_queries as api

    listed = api._safe_item(tq.get(item["id"], "u1", False, False), scope)["reply_holds"]
    assert listed["draft_id"] == draft["id"] and [p["kinds"] for p in listed["points"]] == [[US.UNSUPPORTED]]
    assert "[S" not in listed["points"][0]["sentence"] and "actions" not in listed["points"][0]


def test_letter_may_be_released_is_false_while_any_hold_stands():
    clean = {"answer": "COMPANY accepts the invented ring [S1].", "model": None, "citations_json": "[]"}
    assert auto.letter_may_be_released({"drafts": [clean]}) is True
    assert auto.letter_may_be_released({"drafts": []}) is False
    for label in (US.UNSUPPORTED_LABEL, US.POSITION_LABEL, US.ABBREVIATION_LABEL.format(abbr="ESD"), "(invented - to be checked)"):
        assert auto.letter_may_be_released({"drafts": [{**clean, "answer": clean["answer"] + " " + label}]}) is False


def test_label_patterns_read_long_runs_once():
    hostile = " " * 50_000 + "x"
    started = time.perf_counter()
    US.label(hostile, [hostile], [hostile])
    US.label("A" + " " * 50_000 + "(x", [], [])
    US.label("Abc" + " a" * 25_000 + " (AB)", [], [])
    US._VALUE.search("1" * 50_000 + " " * 50_000 + "x")
    for pattern in (US.UNSUPPORTED_LOOSE, US.POSITION_LOOSE, US.ABBREVIATION_LOOSE, US._REQUEST):
        pattern.search("(" + hostile)
    assert time.perf_counter() - started < 2.0


def test_a_request_for_a_paper_and_a_paper_not_found_are_not_held_for_their_source(monkeypatch):
    """Scored on 23 Dec 2026: 8 of 19 held sentences could have no source (invented values)."""
    from app import technical_query_source_fit as SF

    monkeypatch.setattr(SF, "_shown", lambda claim, source: False)
    sources = {1: "nothing of the kind stands here"}
    for free in ("Submit the extract of the round lid drawing sheet [S1].", "Next step: Provide the revised drawing for round lid hinges [S1].",
                 "Clause 9.7 of round lids was not found in the hinge book [S1].", "The round lid layout drawing was not among the documents seen [S1]."):  # fmt: skip
        assert SF.judge(free, sources)[1] == [], free
    for held in ("Submit the round lid drawing within 7 days of hinge delivery [S1].", "Provide the round hinge drawing in duplex steel lettering [S1].",
                 "Vents were not located beside the round hinge plate [S1].", "The round lid drawing was not found, so painted hinges are accepted [S1].",
                 "The hinge specification permits the shorter round lid, and the lid drawing was not seen [S1].",
                 "The shorter round lid is allowed and the lid drawing was not among the documents seen [S1].",
                 "The contractor pays for the round lid, and the lid drawing was not seen [S1].",
                 "The layout drawing shows that the cooling pump is not located in the hazardous area [S1].",
                 "The datasheet shows the round gasket is not held by hinge bolts [S1].",
                 "Submit the round lid in brass, no paint needed on hinges [S1].", "The hinge drawing is not held in force beside round lids [S1].",
                 "**Basis**\n- Hinge book: minimum round lid thickness 12 mm [S1]",
                 "Provide stainless hinges in line with the specification [S1].", "Provide coated bolts following the painting specification [S1].",
                 "Provide the third-party inspection described in section 5 of the contract [S1].", "Submit the lid drawing with stainless hinges [S1].",
                 "Submit the revised calculation at Contractor's own expense [S1].",
                 "Submit the revised lid drawing at least two weeks ahead of fabrication [S1].",
                 "The hinge standard is not among the mandatory standards of the contract [S1].",
                 "Provide a section of removable stainless handrail [S1].", "Submit the revised calculation for review free of charge [S1].",
                 "Submit the report of third-party inspection for round welds [S1].", "The standard hinge is not found in the approved vendor list [S1].",
                 "**Basis**\n- Clause 4.2: stainless lids are mandatory [S1]", "**Basis**\n- The hinge change is at Contractor's risk [S1]",
                 "Provide round brass hinges along every lid [S1].", "**Basis**\n- Hinge book: round lids shall carry brass hinges [S1]"):  # fmt: skip
        assert SF.judge(held, sources)[1], held
