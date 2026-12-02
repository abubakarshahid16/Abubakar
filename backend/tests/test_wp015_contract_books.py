"""A contract paper's rule books by its SUBJECT, and its own package as context (owner, 2 Dec 2026: "For contract and commercial papers,
rule-book choice must come from the paper's subject: the contract's own general terms, related schedules and agreed clarifications;
equipment standards only when the paper is technical. Fix this generally."). Invented documents, names and numbers only.

Measured before the fix (on live, by the lead): every part of a split contract was listed the same "rules of this kind" books (equipment
standards whose agreement clauses are labelled for contracts), and no part of its own package was proposed."""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pytest

from app import aim_review, review_leaving
from app.aim_review import contract_package as CP
from app.aim_review import library as L
from app.aim_review import references as R
from app.config import settings
from tests.test_aim_method_helpers import PAPER, MemoryStore, _doc, open_aim_db

# ---- the invented world -----------------------------------------------------------------------------------------------------------

POOL_1, POOL_2, SAFETY = "doc_w15_pool1", "doc_w15_pool2", "doc_w15_safety"
HSE, JOBSPEC = "doc_w15_hse", "doc_w15_jobspec"
MERGED = "doc_w15_merged"
GT, SCH_B, APP_4, CLAR, OTHER, HIDDEN, BLOCKED = (
    "doc_w15_gt", "doc_w15_schb", "doc_w15_app4", "doc_w15_clar", "doc_w15_other", "doc_w15_hidden", "doc_w15_blocked",
)  # fmt: skip

HSE_PAGES = {
    1: "SCHEDULE H\nHEALTH, SAFETY AND ENVIRONMENT\nThe contractor shall follow ISO 99505 for site safety in every work area.\n"
    "Costs of the safety measures are paid as set out in Schedule B and in Appendix 4.\n",
}
JOBSPEC_PAGES = {
    1: "SCHEDULE J\nJOB SPECIFICATION\nThe supplied items shall be designed to ISO 99404 and tested at the works before dispatch.\n",
}
GT_PAGES = {
    1: "GENERAL CONDITIONS\nRetention of five percent of each invoice is held until the end of the defects period.\n"
}
SCH_B_PAGES = {
    1: "SCHEDULE B\nPAYMENT\nPayment is made monthly in arrears against approved invoices of the contractor.\n"
}
APP_4_PAGES = {
    1: "RATES TABLE\nThe day rate of a site supervisor is fixed for the whole contract period.\n"
}
CLAR_PAGES = {
    1: "CLARIFICATIONS\nThe bidders asked about the defects period; the answer is twelve months from handover.\n"
}
OTHER_PAGES = {
    1: "SCHEDULE Q\nQUALITY\nThe contractor shall keep a quality plan for the whole of the works on site.\n"
}

#: Rules labelled for CONTRACTS inside books (agreement clauses of equipment standards: the pool the fix keeps off commercial papers).
CONTRACT_RULES = {
    POOL_1: (
        "ISO 99601.pdf",
        "5.1",
        "The purchaser and the vendor shall agree the inspection plan before the order is placed.",
    ),
    POOL_2: (
        "ISO 99702.pdf",
        "6.2",
        "The vendor shall state in the agreement every deviation from this standard.",
    ),
    SAFETY: (
        "ISO 99505.pdf",
        "3.1",
        "The contractor shall hold a written site safety plan before any work starts.",
    ),
    "doc_w15_equip": (
        "ISO 99404.pdf",
        "8.4",
        "The purchaser shall agree the works test procedure in the order.",
    ),
}
EQUIP = "doc_w15_equip"


def _hex(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _rule(conn, book: str, clause: str, text: str, kind: str) -> None:
    rid = f"req_{book}_{clause}"
    conn.execute(
        "INSERT INTO standard_requirements (id, standard_document_id, clause, page, requirement_text, source_text, created_at,"
        " updated_at) VALUES (?, ?, ?, 1, ?, ?, 'x', 'x')",
        (rid, book, clause, text, text),
    )
    conn.execute(
        "INSERT INTO rule_label (source, rule_ref, paper_kind, state, a_model, a_prompt, a_answer_sha256, b_model, b_prompt,"
        " b_answer_sha256, reading_json, quote_page, quote_sha256, labelled_at) VALUES ('requirement', ?, ?, 'ai_approved',"
        " 'model-a', 'p', ?, 'model-b', 'p', ?, ?, 1, ?, 'x')",
        (
            rid,
            kind,
            _hex("a" + rid),
            _hex("b" + rid),
            json.dumps({"subject": "agreement"}),
            _hex(rid),
        ),
    )


@pytest.fixture
def world(tmp_path, monkeypatch):
    from app import agent_review_kind

    gen = open_aim_db(tmp_path, monkeypatch)
    conn = next(gen)
    with conn:
        for book, (name, clause, text) in CONTRACT_RULES.items():
            _doc(
                conn,
                book,
                name,
                "COMPANY_STANDARD",
                {1: f"Heading of the book\n{clause} {text}\n"},
            )
            _rule(conn, book, clause, text, "contract")
        for doc, name, pages in (
            (HSE, "part-01.pdf", HSE_PAGES), (GT, "Invented General Conditions of Contract.pdf", GT_PAGES),
            (SCH_B, "part-03.pdf", SCH_B_PAGES), (APP_4, "part-04.pdf", APP_4_PAGES),
            (CLAR, "Pre-Bid Clarifications.pdf", CLAR_PAGES), (OTHER, "part-06.pdf", OTHER_PAGES),
            (HIDDEN, "Addendum 2.pdf", {1: "ADDENDUM\nA change the person may not read.\n"}),
            (BLOCKED, "General Terms copy.pdf", {1: "GENERAL TERMS\nA blocked copy.\n"}),
            (JOBSPEC, "part-09.pdf", JOBSPEC_PAGES),
        ):  # fmt: skip
            _doc(conn, doc, name, "CONTRACT_DOCUMENT", pages)
        _doc(
            conn,
            MERGED,
            "invented-contract-merged.pdf",
            "CONTRACT_DOCUMENT",
            {1: "merged"},
        )
        titles = {
            APP_4: "Appendix 4 - Rates"
        }  # the split's own title: the part's label stands there, not on its first page
        for no, doc in enumerate(
            (HSE, GT, SCH_B, APP_4, CLAR, OTHER, HIDDEN, BLOCKED, JOBSPEC), 1
        ):
            conn.execute(
                "INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, state, child_id)"
                " VALUES (?, ?, ?, ?, 'bookmarks', ?, 'written', ?)",
                (MERGED, no, no, no, titles.get(doc, f"part {no}"), doc),
            )
    kinds = {PAPER: "datasheet"}
    monkeypatch.setattr(
        agent_review_kind,
        "read_kind",
        lambda c, doc: {
            "kind": kinds.get(doc, "contract"),
            "known": True,
            "method": "title_cue",
            "guess": False,
        },
    )
    monkeypatch.setattr(
        agent_review_kind, "read_equipment", lambda doc, allowed: (None, None)
    )
    yield conn
    next(gen, None)


ALL = frozenset(
    {
        PAPER,
        HSE,
        JOBSPEC,
        GT,
        SCH_B,
        APP_4,
        CLAR,
        OTHER,
        BLOCKED,
        POOL_1,
        POOL_2,
        SAFETY,
        EQUIP,
    }
    | {"doc_aimbookA1", "doc_aimbookB1", "doc_aimbookC1"}
)  # HIDDEN is the one package paper the person may not read


def _books(conn, paper):
    c = aim_review.candidates(conn, paper, ALL, MemoryStore())
    return [(b["id"], b["why"]) for b in c.books], c


def _off(monkeypatch):
    monkeypatch.setattr(settings, "contract_package_context_enabled", False)


# ---- books by subject ---------------------------------------------------------------------------------------------------------------


def test_a_commercial_part_keeps_only_the_book_it_cites_and_no_pool_book(
    world, monkeypatch
):
    after, c = _books(world, HSE)
    assert after == [(SAFETY, aim_review.WHY_CITED)]
    assert c.left_out == [{"count": 3, "why": CP.WHY_NOT_SUBJECT[CP.COMMERCIAL]}]
    _off(monkeypatch)
    before, _ = _books(
        world, HSE
    )  # the way back: as main, the cited book and the whole pool of the contract kind
    assert (SAFETY, aim_review.WHY_CITED) in before
    assert {
        (POOL_1, aim_review.WHY_RULES),
        (POOL_2, aim_review.WHY_RULES),
        (EQUIP, aim_review.WHY_RULES),
    } <= set(before)


def test_a_technical_part_keeps_its_cited_equipment_book_and_loses_the_pool(
    world, monkeypatch
):
    monkeypatch.setattr(
        L, "committee_role", lambda e: "equipment design" if e["id"] == EQUIP else None
    )
    assert (
        CP.subject(
            world, JOBSPEC, "contract", L.library(world, exclude=frozenset({JOBSPEC}))
        )
        == CP.TECHNICAL
    )
    after, c = _books(world, JOBSPEC)
    assert after == [(EQUIP, aim_review.WHY_CITED)]
    assert c.left_out == [{"count": 3, "why": CP.WHY_NOT_SUBJECT[CP.TECHNICAL]}]
    _off(monkeypatch)
    before, _ = _books(world, JOBSPEC)
    assert {
        (EQUIP, aim_review.WHY_CITED),
        (POOL_1, aim_review.WHY_RULES),
        (POOL_2, aim_review.WHY_RULES),
    } <= set(before)


def test_a_part_whose_stored_reading_names_equipment_is_technical(world, monkeypatch):
    from app import agent_review_kind

    type_id = sorted(L.type_ids())[0]
    monkeypatch.setattr(
        agent_review_kind,
        "read_equipment",
        lambda doc, allowed: (type_id, "classification"),
    )
    lib = L.library(world, exclude=frozenset({HSE}))
    assert CP.subject(world, HSE, "contract", lib) == CP.TECHNICAL
    assert (
        CP.subject(world, HSE, "datasheet", lib) is None
    )  # only the contract kind is touched


def test_a_datasheet_book_list_is_identical_before_and_after(world, monkeypatch):
    after, c = _books(world, PAPER)
    _off(monkeypatch)
    before, _ = _books(world, PAPER)
    assert after == before and after  # the same books, the same reasons, the same order
    assert c.left_out == []


# ---- the package as context -------------------------------------------------------------------------------------------------------


@pytest.fixture
def blocked(monkeypatch):
    from app import claude_approved

    sha = _hex(BLOCKED)  # `_doc` stores the id's checksum as the file's
    monkeypatch.setattr(claude_approved, "blocked_hashes", lambda: frozenset({sha}))
    return sha


def test_the_package_proposes_general_terms_named_parts_and_clarifications_with_reasons(
    world, blocked
):
    found, hidden = CP.propose(world, HSE, HSE_PAGES, ALL)
    assert [(p.doc_id, p.why, p.name) for p in found] == [
        (GT, CP.WHY_GENERAL_TERMS, CP.NAME_GENERAL_TERMS),
        (SCH_B, CP.WHY_NAMED_PART, "Schedule B"),
        (APP_4, CP.WHY_NAMED_PART, "Appendix 4"),
        (CLAR, CP.WHY_CLARIFICATIONS, CP.NAME_CLARIFICATIONS),
    ]
    assert hidden == 1  # the addendum the person may not read: counted, never named
    ids = {p.doc_id for p in found}
    assert (
        OTHER not in ids and BLOCKED not in ids and HSE not in ids and MERGED not in ids
    )
    assert not ({POOL_1, POOL_2, SAFETY, EQUIP} & ids)  # never a rule book


def test_a_blocked_list_that_cannot_be_read_proposes_nothing(world, monkeypatch):
    from app import claude_approved

    def unreadable():
        raise claude_approved.BlockListUnreadable("x")

    monkeypatch.setattr(claude_approved, "blocked_hashes", unreadable)
    assert CP.propose(world, HSE, HSE_PAGES, ALL) == ([], 0)


def test_a_paper_outside_any_package_and_the_switch_off_propose_nothing(
    world, blocked, monkeypatch
):
    assert CP.propose(world, PAPER, {1: "Schedule B and Appendix 4"}, ALL) == ([], 0)
    _off(monkeypatch)
    assert CP.propose(world, HSE, HSE_PAGES, ALL) == ([], 0)


def test_the_plan_lists_the_package_as_reference_papers_before_the_start(
    world, blocked
):
    facts = SimpleNamespace(paper_approved=True, is_contract=True)
    out = review_leaving.general_leaving(
        world, HSE, ALL, facts, leaves=True, explicit=True
    )
    listed = {d["id"]: d for d in out["leaving"]}
    assert listed[SAFETY]["why"] == aim_review.WHY_CITED
    for doc, why in (
        (GT, CP.WHY_GENERAL_TERMS),
        (SCH_B, CP.WHY_NAMED_PART),
        (APP_4, CP.WHY_NAMED_PART),
        (CLAR, CP.WHY_CLARIFICATIONS),
    ):
        assert listed[doc]["kind"] == R.KIND_WORDS and listed[doc]["why"] == why
    assert not ({POOL_1, POOL_2, EQUIP} & set(listed))
    assert out["not_readable"] >= 1
    text = json.dumps(out)
    assert HIDDEN not in text and "Addendum 2" not in text  # counted, never named
    assert BLOCKED not in text  # never proposed
    assert {"count": 3, "why": CP.WHY_NOT_SUBJECT[CP.COMMERCIAL]} in out["not_listed"]


def test_automatic_lists_the_package_but_never_sends_a_contract_by_itself(
    world, blocked
):
    facts = SimpleNamespace(paper_approved=True, is_contract=True)
    out = review_leaving.general_leaving(
        world, HSE, ALL, facts, leaves=True, explicit=False
    )
    assert GT not in {d["id"] for d in out["leaving"]}
    held = {d["id"]: d for d in out["not_sent"] if "id" in d}
    assert held[GT]["reason"] == review_leaving.CONTRACT_WORDS


# ---- the run reads them as context, never as rule books ---------------------------------------------------------------------------


class Model:
    def __init__(self, answer) -> None:
        self.answer, self.calls = answer, []

    def ask(self, **kw):
        self.calls.append(kw)
        return self.answer(kw)


def _line(
    n,
    comment,
    quote="Costs of the safety measures are paid as set out in Schedule B and in Appendix 4.",
):
    return {"item_id": f"C{n:03d}", "finding_no": 1, "label": "Question", "field": "Costs", "page": 1, "quote": quote,
            "comment": comment, "ask": "confirm", "deferred": False, "code": "", "standard": "", "clause": ""}  # fmt: skip


def test_the_run_reads_the_general_terms_as_context_for_an_open_question(
    world, blocked
):
    from app.aim_review.paper import load_paper

    paper = load_paper(world, HSE)
    lines = [
        _line(1, "Please confirm the retention held on each invoice."),
        _line(2, "Please confirm the rate in Appendix 4."),
    ]

    def answer(kw):
        if CP.CONTEXT_TASK.split("%")[0] in kw["prompt"] and GT in kw["carries"]:
            return {"checks": [{"n": 1, "result": "agrees", "page": 1, "quote": "Retention of five percent of each invoice is held",
                                "comment": "five percent retention until the end of the defects period"}]}  # fmt: skip
        return {"checks": [], "compare": []}

    model = Model(answer)
    shown = frozenset(
        {GT, APP_4, CLAR}
    )  # the list shown before the start (Schedule B was not on it)
    record, carried = R.check(world, model, paper, lines, shown, "m")
    assert carried == {GT, APP_4, CLAR}
    assert lines[0]["label"] == "Met" and lines[0]["comment"].startswith(
        f"{CP.NAME_GENERAL_TERMS}, page 1:"
    )
    assert lines[1]["label"] == "Question"  # nothing verified for it: as it was
    asked = [c for c in model.calls for d in c["carries"] if d != HSE]
    assert {d for c in model.calls for d in c["carries"]} <= {
        HSE,
        GT,
        APP_4,
        CLAR,
    }  # never Schedule B: not on the list
    assert any(
        c["prompt"].startswith("TASK S6 - CHECK THE QUESTIONS AGAINST A PART")
        for c in asked
    )  # Appendix 4, named
    assert {r.get("id") for r in record} >= {GT, APP_4, CLAR}


def test_with_the_switch_off_the_run_reads_no_package_paper(
    world, blocked, monkeypatch
):
    from app.aim_review.paper import load_paper

    _off(monkeypatch)
    model = Model(lambda kw: {"checks": [], "compare": []})
    record, carried = R.check(
        world,
        model,
        load_paper(world, HSE),
        [_line(1, "Confirm the retention.")],
        frozenset({GT, CLAR}),
        "m",
    )
    assert carried == set() and model.calls == []
    assert not (
        {GT, CLAR} & {r.get("id") for r in record}
    )  # only main's own record of the Schedules it names
