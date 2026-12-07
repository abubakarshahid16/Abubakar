"""The project contract and its specifications as a requirement source of a CONTRACTOR paper's general review (owner's goal 1,
6 Dec 2026; `aim_review.contract_reqs`). Invented documents, numbers and words only: no client identifier, no real text.

The invented library (`test_aim_method_helpers`): a contractor datasheet (PAPER) and three standards. Added here: an invented job
specification JS (a contract document) whose clause 5.2 limits the design pressure the datasheet states, an invented payment schedule
of the same project, and an invented contract part that names the datasheet's recorded equipment tag."""

from __future__ import annotations

import json

import pytest

from app import aim_review, aim_review_store, review_shown
from app.aim_review import contract_reqs as CR
from app.aim_review import engine as E
from tests.test_aim_method_helpers import (
    BOOK_A,
    BOOK_B,
    PAPER,
    MemoryStore,
    _doc,
    _hex,
    open_aim_db,
)

JS = "doc_cr_jobspec"  # the invented job specification the paper cites
PAY = "doc_cr_payment"  # a commercial part of the same project
TAGGED = "doc_cr_tagged"  # a part that names the paper's recorded equipment tag
HX_SPEC = (
    "doc_cr_hxspec"  # a technical part of the same project about another equipment type
)
JS_NUMBER = "QZ-SPEC-77001"
RULE = "The design pressure of the test item shall not exceed 10 bar."
JS_PAGES = {
    1: "JOB SPECIFICATION FOR TEST ITEMS\n1 Scope\nThis specification covers the invented test items of the project.\n",
    4: "5 Design\n5.2 "
    + RULE
    + "\n5.3 The body material shall be stated with its grade.\n",
}
PAPER_CITES = "This data sheet is supplied under job specification QZ-SPEC-77001 of the contract.\n"
QUOTE = "Design pressure of the test item: 12 bar gauge at the inlet"
LISTED = frozenset({BOOK_A, BOOK_B})


@pytest.fixture
def conn(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


@pytest.fixture
def world(conn):
    with conn:
        conn.execute(
            "INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, 3, ?, ?, 0)",
            (PAPER, PAPER_CITES, len(PAPER_CITES)),
        )
        _doc(conn, JS, "js-one.pdf", "CONTRACT_DOCUMENT", JS_PAGES)
        _doc(conn, PAY, "pay-one.pdf", "CONTRACT_DOCUMENT",
             {1: "PAYMENT SCHEDULE\nPayment of the invented test items is made monthly.\n"})  # fmt: skip
        conn.execute(
            "UPDATE document_classification SET document_number = ? WHERE document_id = ?",
            (JS_NUMBER, JS),
        )
    return conn


def _shown(conn, run_id: str, ids, consent=()) -> None:
    """The list the screen showed for this run, and (an explicit choice of Claude) the consent record of `consent`."""
    review_shown.ensure_schema(conn)
    with conn:
        review_shown.record_in(
            conn, run_id, [PAPER, *sorted(ids)], "2026-12-06T00:00:00Z"
        )
        if consent:
            review_shown.record_consent_in(
                conn, run_id, "adm",
                [{"id": d, "kind": "x", "role": "CONTRACT_DOCUMENT", "sha256": _hex(d)} for d in consent],
                "2026-12-06T00:00:00Z",
            )  # fmt: skip


def _checklist_answer(model):
    """The checklist step: the contract parts' items (P aliases) from their own page; the standards' as the fake writes them."""

    def answer(step, cached, prompt):
        if "contract requirement:" in prompt:
            return {"items": [
                {"topic": "design pressure limit", "what_to_check": "design pressure within the job specification", "book": "P01",
                 "clause": "5.2", "page": 4, "rule_quote": RULE, "applies_when": "always", "paper_fields": ["design pressure"],
                 "paper_pages": [1], "kind": "limit", "source": "held standard"},
                {"topic": "an invented quote", "what_to_check": "x", "book": "P01", "clause": "9.9", "page": 4,
                 "rule_quote": "words the job specification never prints anywhere at all", "applies_when": "always",
                 "paper_fields": ["x"], "paper_pages": [1], "kind": "presence", "source": "held standard"},
            ]}  # fmt: skip
        return model.fake_answer(step, cached, prompt)

    return answer


def _judge(_step, _cached, prompt):
    import re

    out = []
    for cid in re.findall(r'"id": "([A-Z]+\d+)"', prompt):
        if cid.startswith("CR"):
            out.append({"id": cid, "label": "Not met", "page": 1, "quote": QUOTE, "field": "Design pressure",
                        "numbers": {"paper_value": "12", "paper_unit": "bar", "operator": "<=", "rule_value": "10",
                                    "rule_unit": "bar"}, "comment": "The design pressure is above the job specification's limit."})  # fmt: skip
        else:
            out.append(
                {
                    "id": cid,
                    "label": "Question",
                    "page": 1,
                    "quote": QUOTE,
                    "field": "x",
                    "comment": "fake",
                }
            )
    return {"judgments": out}


def _model():
    model = E.FakeModel(kind="datasheet", subject_key="test_item")
    model.answers = {"aim_checklist": _checklist_answer(model), "aim_judge": _judge}
    return model


def _run(conn, run_id: str, allowed, model=None):
    model = model or _model()
    r = aim_review.run(conn, run_id=run_id, paper_id=PAPER, allowed_books=frozenset(allowed), store=MemoryStore(),
                       max_usd=5.0, model=model)  # fmt: skip
    return r, model


# ---- the run: a job specification clause becomes a labelled, code-compared contract requirement ------------------------------


@pytest.mark.usefixtures("comparison_only")
def test_a_datasheet_value_against_a_job_spec_clause_is_a_contract_requirement_comment(
    world,
):
    _shown(world, "run_cr_1", LISTED | {JS}, consent=[JS])
    r, model = _run(world, "run_cr_1", LISTED | {JS})
    assert r.status == "done", r.stop_reason
    mine = [ln for ln in r.lines if ln["item_id"].startswith("CR")]
    assert (
        len(mine) == 1
    )  # the item whose rule quote code could not find on the part is left out
    ln = mine[0]
    assert ln["source"] == "contract requirement" == aim_review.CONTRACT_REQUIREMENT
    assert (
        ln["standard"] == f"Contract requirement: {JS_NUMBER}, page 4"
        and ln["clause"] == "5.2"
    )
    assert ln["book_document_id"] == JS and ln["page"] == 1 and ln["quote"] == QUOTE
    compared = json.loads(ln["code_compare_json"])
    assert ln["label"] == "Not met" and compared["result"] == "fail"
    assert (
        aim_review_store.shown_label(ln["label"], ln["code_compare_json"])
        == aim_review_store.FAIL_BY_CODE
    )
    # never a rule book of the run, never in the type's saved checklist; the record says what was read of it
    assert JS not in r.books
    rec = [x for x in r.references if x.get("id") == JS]
    assert rec and rec[0]["status"] == CR.READ and rec[0]["kind"] == CR.KIND_WORDS
    assert "1 left out: the quote was not found" in rec[0]["reason"]
    # the checklist step that read the part saw no paper and declared the part
    reads = [
        c for c in model.asked if c["step"] == "aim_checklist" and JS in c["carries"]
    ]
    assert reads and all(not c["cached"] and PAPER not in c["carries"] for c in reads)


def test_an_ai_not_met_on_a_contract_clause_with_no_compared_value_is_never_a_fail_by_code(
    world,
):
    _shown(world, "run_cr_1b", LISTED | {JS}, consent=[JS])
    model = _model()

    def judge(
        step, cached, prompt
    ):  # the AI's own Not met on a sentence with no figure: nothing for code to compare
        got = _judge(step, cached, prompt)
        for j in got["judgments"]:
            j.pop("numbers", None)
            j.update(
                page=2,
                quote="Body material of the test item: carbon steel to the buyer list",
            )
        return got

    model.answers["aim_judge"] = judge
    r, _ = _run(world, "run_cr_1b", LISTED | {JS}, model)
    ln = next(ln for ln in r.lines if ln["item_id"].startswith("CR"))
    assert ln["source"] == CR.SOURCE and not ln["code_compare_json"]
    assert (
        aim_review_store.shown_label(ln["label"], ln["code_compare_json"])
        != aim_review_store.FAIL_BY_CODE
    )


def test_the_standards_checklist_saved_for_the_type_never_holds_a_contract_item(world):
    _shown(world, "run_cr_2", LISTED | {JS}, consent=[JS])
    store = MemoryStore()
    aim_review.run(world, run_id="run_cr_2", paper_id=PAPER, allowed_books=LISTED | {JS}, store=store, max_usd=5.0,
                   model=_model())  # fmt: skip
    saved = [body for rows in store.saved.values() for _sha, body in rows]
    assert saved and not any(
        it["id"].startswith("CR") or it.get("book_id") == JS
        for body in saved
        for it in body["items"]
    )


def test_a_part_not_on_the_shown_list_is_never_sent_and_is_counted(world):
    _shown(world, "run_cr_3", LISTED)
    r, model = _run(world, "run_cr_3", LISTED)
    assert r.status == "done"
    assert not any(JS in c["carries"] for c in model.asked)
    assert not any(ln["item_id"].startswith("CR") for ln in r.lines)
    said = [x for x in r.references if x.get("status") == CR.NOT_SENT]
    assert (
        said
        and "not on the list shown before the start" in said[0]["reason"]
        and "id" not in said[0]
    )
    assert JS not in json.dumps(said)


def test_a_listed_contract_without_consent_is_refused_by_the_gate_before_any_call(
    world,
):
    _shown(
        world, "run_cr_4", LISTED | {JS}
    )  # listed, but Automatic: no consent record, no recorded yes
    r, model = _run(world, "run_cr_4", LISTED | {JS})
    assert r.status == "done", r.stop_reason  # the review goes on against the standards
    assert not any(JS in c["carries"] for c in model.asked)
    rec = [x for x in r.references if x.get("id") == JS]
    assert (
        rec
        and rec[0]["status"] == CR.NOT_SENT
        and "send gate refused" in rec[0]["reason"]
    )


def test_a_failed_contract_step_is_said_and_never_stops_the_review(world):
    _shown(world, "run_cr_5", LISTED | {JS}, consent=[JS])
    model = _model()

    def fails(step, cached, prompt):
        if "contract requirement:" in prompt:
            raise E.StepFailed("aim_checklist: no_json")
        return model.fake_answer(step, cached, prompt)

    model.answers["aim_checklist"] = fails
    r, _ = _run(world, "run_cr_5", LISTED | {JS}, model)
    assert r.status == "done"
    said = [x for x in r.references if x.get("status") == CR.FAILED]
    assert said and said[0]["reason"] == CR.STEP_FAILED and "id" not in said[0]
    assert any(c.get("step") == CR.FAULT and not c.get("ok") for c in r.calls)


def test_a_part_whose_call_was_sent_before_the_step_failed_is_never_a_rule_book_of_the_run(
    world,
):
    _shown(world, "run_cr_5c", LISTED | {JS}, consent=[JS])
    model = _model()

    def fails(step, cached, prompt):
        if "contract requirement:" in prompt:
            raise E.StepFailed("aim_checklist: no_json")
        return model.fake_answer(step, cached, prompt)

    model.answers["aim_checklist"] = fails
    r, _ = _run(world, "run_cr_5c", LISTED | {JS}, model)
    assert r.status == "done"
    assert any(JS in c["carries"] for c in model.asked)  # the call carried the part
    # so it stays the run's contract part, never a rule book listed as "rules of this kind"
    assert JS not in r.books


def test_a_package_part_the_person_may_not_read_is_not_counted(world):
    with world:
        world.execute("UPDATE document_classification SET project = 'Invented Project One' WHERE document_id IN (?, ?, ?)",
                      (PAPER, PAY, JS))  # fmt: skip
    found = CR.applicable(world, PAPER, {JS})
    assert dict(found.parts).get(JS) == CR.WHY_CITED
    # the payment schedule was never read: whether it applies is not known, so it is not counted
    assert found.hidden == 0


def test_a_stop_during_the_contract_step_stops_the_run(world):
    _shown(world, "run_cr_5d", LISTED | {JS}, consent=[JS])
    model = _model()

    def stopped(step, cached, prompt):
        if "contract requirement:" in prompt:
            raise E.StepFailed("aim_checklist: stop cancelled")
        return model.fake_answer(step, cached, prompt)

    model.answers["aim_checklist"] = stopped
    r, _ = _run(world, "run_cr_5d", LISTED | {JS}, model)
    assert (
        r.status != "done"
    )  # the run's Stop is never swallowed as a failed contract step
    assert not [x for x in r.references if x.get("status") == CR.FAILED]


def test_a_part_read_by_its_pages_takes_the_lanes_own_size(world, monkeypatch):
    from app.aim_review import mcp_sizes
    from app.aim_review.material import TEXT_BOOK_BUDGET

    big = {
        p: f"Page {p} of an invented specification. " + "x " * 4000 for p in range(1, 9)
    }
    with world:
        _doc(world, HX_SPEC, "big.pdf", "CONTRACT_DOCUMENT", big)
    from app.aim_review import library as L

    text = L.BookText(world)
    off = CR._pick(text, HX_SPEC, [], set())
    assert (
        sum(len(t) for t in off.values())
        <= TEXT_BOOK_BUDGET
        < sum(len(t) for t in big.values())
    )
    monkeypatch.setattr(mcp_sizes, "on", lambda: True)
    assert len(CR._pick(text, HX_SPEC, [], set())) == len(
        big
    )  # the lane reads the whole part


@pytest.mark.parametrize("where", ["_pick", "_cited", "_joined"])
def test_any_fault_of_the_contract_step_is_said_and_never_stops_the_review_or_the_plan(
    world, monkeypatch, where
):
    _shown(world, "run_cr_5b", LISTED | {JS}, consent=[JS])

    def boom(*_a, **_k):
        raise KeyError("invented fault")

    monkeypatch.setattr(CR, where, boom)
    r, _ = _run(world, "run_cr_5b", LISTED | {JS})
    assert r.status == "done", r.stop_reason
    assert any(
        ln["item_id"].startswith("C0") for ln in r.lines
    )  # the standards' review is whole
    assert [x["reason"] for x in r.references if x.get("status") == CR.FAILED] == [
        CR.STEP_FAILED
    ]
    from app import review_leaving

    class Gate:
        def why_not(self, _row, _kind):
            return None

    out = {"leaving": [], "not_sent": [], "not_readable": 0}
    review_leaving._contract_parts(
        world, PAPER, frozenset({PAPER, JS}), Gate(), {PAPER}, out, None
    )
    if where == "_cited":  # the plan says it and goes on
        assert (
            out["not_sent"][-1]["reason"] == "not listed: they could not be worked out"
        )


def test_a_viewer_who_may_not_open_the_part_never_sees_its_name_in_the_comment(world):
    from app import aim_review_view

    _shown(world, "run_cr_8", LISTED | {JS}, consent=[JS])
    r, _ = _run(world, "run_cr_8", LISTED | {JS})
    ln = next(ln for ln in r.lines if ln["item_id"].startswith("CR"))
    row = dict(
        ln,
        comment=f"The design pressure is above the limit of {JS_NUMBER} clause 5.2.",
        shown_label="AI opinion",
    )
    shown = json.dumps(aim_review_view.line_view(row, 1, hidden=True))
    assert JS_NUMBER not in shown and JS not in shown
    assert JS_NUMBER in json.dumps(aim_review_view.line_view(row, 1, hidden=False))


def test_a_contractor_paper_with_no_applicable_part_is_unchanged(world):
    with world:  # the paper no longer cites the job specification
        world.execute(
            "DELETE FROM pages WHERE document_id = ? AND page_no = 3", (PAPER,)
        )
    on, model_on = _run(world, "run_cr_6", LISTED)
    from app.config import settings

    settings.contract_requirements_enabled = False
    try:
        off, model_off = _run(world, "run_cr_7", LISTED)
    finally:
        settings.contract_requirements_enabled = True
    keep = ("item_id", "label", "source", "standard", "clause", "comment", "code_note")
    assert [{k: ln[k] for k in keep} for ln in on.lines] == [
        {k: ln[k] for k in keep} for ln in off.lines
    ]
    assert [(c["step"], c["carries"]) for c in model_on.asked] == [
        (c["step"], c["carries"]) for c in model_off.asked
    ]
    assert off.references == []
    assert on.references == [  # only the one sentence of what is looked for
        {
            "part": "Contract parts by subject",
            "status": CR.NOT_LOOKED,
            "reason": CR.NOT_BY_SUBJECT,
        }
    ]


def test_a_company_issued_paper_takes_no_contract_requirement(world):
    with world:
        world.execute(
            "UPDATE document_classification SET document_role = 'SPECIFICATION' WHERE document_id = ?",
            (PAPER,),
        )
    assert CR.applicable(world, PAPER, {JS, PAY, BOOK_A}).parts == []
    assert not CR.contractor_paper(world, PAPER)


# ---- the plan: which parts apply, by records and code only --------------------------------------------------------------------


def test_the_cited_part_applies_and_a_commercial_part_does_not(world):
    found = CR.applicable(world, PAPER, {JS, PAY})
    assert found.parts == [(JS, CR.WHY_CITED)] and found.hidden == 0


def test_a_part_the_person_may_not_read_is_counted_never_named(world):
    found = CR.applicable(world, PAPER, {PAY})
    assert found.parts == [] and found.hidden == 1
    from app import review_leaving

    class Gate:
        def why_not(self, _row, _kind):
            return None

    out = {"leaving": [], "not_sent": [], "not_readable": 0}
    review_leaving._contract_parts(
        world, PAPER, frozenset({PAPER, PAY}), Gate(), {PAPER}, out, None
    )
    assert out["not_readable"] == 1 and out["leaving"] == []
    assert JS not in json.dumps(out) and "js-one" not in json.dumps(out)


def test_the_plan_lists_the_part_with_why_and_automatic_never_sends_a_contract(world):
    from app import review_leaving

    class Facts:
        paper_approved, is_contract = True, False

    out = {"leaving": [], "not_sent": [], "not_readable": 0}
    gate = review_leaving._Gate(Facts(), explicit=True)
    review_leaving._contract_parts(
        world, PAPER, frozenset({PAPER, JS, PAY}), gate, {PAPER}, out, None
    )
    assert [(d["id"], d["kind"], d["why"]) for d in out["leaving"]] == [
        (JS, CR.KIND_WORDS, CR.WHY_CITED)
    ]
    out = {"leaving": [], "not_sent": [], "not_readable": 0}
    review_leaving._contract_parts(
        world,
        PAPER,
        frozenset({PAPER, JS}),
        review_leaving._Gate(Facts()),
        {PAPER},
        out,
        None,
    )
    assert (
        out["leaving"] == []
        and out["not_sent"][0]["reason"] == review_leaving.CONTRACT_WORDS
    )


def test_a_part_of_another_recorded_project_naming_the_tag_does_not_apply(world):
    with world:
        _doc(
            world,
            TAGGED,
            "tagged.pdf",
            "CONTRACT_DOCUMENT",
            {1: "EQUIPMENT LIST\nItem QX-77123 invented test item.\n"},
        )
        world.execute("UPDATE document_classification SET equipment_tags = ?, project = 'Invented One' WHERE document_id = ?",
                      (json.dumps(["QX-77123"]), PAPER))  # fmt: skip
        world.execute(
            "UPDATE document_classification SET project = 'Invented Two' WHERE document_id = ?",
            (TAGGED,),
        )
    assert TAGGED not in dict(CR.applicable(world, PAPER, {JS, TAGGED}).parts)
    with world:
        world.execute(
            "UPDATE document_classification SET project = 'Invented One' WHERE document_id = ?",
            (TAGGED,),
        )
    assert (
        dict(CR.applicable(world, PAPER, {JS, TAGGED}).parts).get(TAGGED) == CR.WHY_TAG
    )


def test_the_plan_never_says_a_count_of_zero(world, monkeypatch):
    from app import review_leaving
    from app.aim_review import contract_package as CP

    monkeypatch.setattr(
        CP, "_blocked", lambda _c, _ids: None
    )  # the block list cannot be read

    class Gate:
        def why_not(self, _row, _kind):
            return None

    out = {"leaving": [], "not_sent": [], "not_readable": 0}
    review_leaving._contract_parts(
        world, PAPER, frozenset({PAPER, JS}), Gate(), {PAPER}, out, None
    )
    assert [n["reason"] for n in out["not_sent"]] == [
        "not listed: the block list could not be read",
        CR.NOT_BY_SUBJECT,
    ]
    assert not any(str(n.get("name", "")).startswith("0 ") for n in out["not_sent"])
    assert out.get("not_listed", []) == [] and out["leaving"] == []


def test_a_part_naming_the_papers_recorded_tag_applies(world):
    with world:
        _doc(world, TAGGED, "tagged.pdf", "CONTRACT_DOCUMENT",
             {1: "EQUIPMENT LIST\nItem QX-77123 invented test item, see clause 3.\n"})  # fmt: skip
        world.execute("UPDATE document_classification SET equipment_tags = ? WHERE document_id = ?",
                      (json.dumps(["QX-77123", "A1"]), PAPER))  # fmt: skip
    assert CR.tags_of(world, PAPER) == ["QX-77123"]  # a short tag identifies nothing
    assert (TAGGED, CR.WHY_TAG) in CR.applicable(world, PAPER, {JS, TAGGED}).parts
    assert TAGGED not in dict(
        CR.applicable(world, PAPER, {JS}).parts
    )  # not readable: never read


def test_a_technical_part_of_the_papers_project_about_its_type_applies(world):
    from app.aim_review import library as L

    hx = next((t["id"] for t in L.taxonomy() if t["id"] == "heat_exchanger"), None)
    if hx is None:
        pytest.skip("the taxonomy has no heat exchanger type")
    with world:
        _doc(world, HX_SPEC, "hx.pdf", "CONTRACT_DOCUMENT",
             {1: "TECHNICAL SPECIFICATION FOR SHELL AND TUBE HEAT EXCHANGERS\nDesign and fabrication requirements.\n"})  # fmt: skip
        world.execute("UPDATE document_classification SET project = 'Invented Project One' WHERE document_id IN (?, ?, ?, ?)",
                      (PAPER, HX_SPEC, PAY, JS))  # fmt: skip
    got = dict(CR.applicable(world, PAPER, {JS, PAY, HX_SPEC}, "heat_exchanger").parts)
    assert (
        got.get(HX_SPEC) == CR.WHY_TYPE and PAY not in got
    )  # the payment schedule is commercial
    assert HX_SPEC not in dict(
        CR.applicable(world, PAPER, {JS, PAY, HX_SPEC}, None).parts
    )


def test_the_way_back_lists_nothing(world, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "contract_requirements_enabled", False)
    assert CR.applicable(world, PAPER, {JS, PAY}) == CR.Found()


def test_only_a_contract_items_line_says_contract_requirement():
    held = {"item_id": "CR001", "source": "held standard"}
    assert CR.source_of(held) == CR.SOURCE
    assert (
        CR.source_of({"item_id": "C001", "source": "held standard"}) == "held standard"
    )
    assert (
        CR.source_of({"item_id": "CR001", "source": "not from a held standard"})
        == "not from a held standard"
    )
