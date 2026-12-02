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
            (CLAR, "Clarifications Issued No 1.pdf", CLAR_PAGES), (OTHER, "part-06.pdf", OTHER_PAGES),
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


def test_a_commercial_heading_wins_over_a_stored_equipment_type_and_its_saved_checklist_is_dropped(
    world, monkeypatch
):
    """B residual: a contract paper with a stored equipment type has a saved checklist under contract__<type> (an EQUIPMENT key, never
    the paper's commercial subject). Its heading is HSE, so it is commercial: the saved books are dropped and counted."""
    from app import agent_review_kind

    type_id = sorted(L.type_ids())[0]
    monkeypatch.setattr(
        agent_review_kind,
        "read_equipment",
        lambda doc, allowed: (type_id, "classification"),
    )
    lib = L.library(world, exclude=frozenset({HSE}))
    assert CP.subject(world, HSE, "contract", lib) == CP.COMMERCIAL
    assert (
        CP.subject(world, HSE, "datasheet", lib) is None
    )  # only the contract kind is touched
    store = MemoryStore()
    store.put(
        f"contract__{type_id}",
        {"items": [], "books": [{"alias": "B01", "book": POOL_1}]},
        run_id="r0",
        usd=0.0,
    )
    c = aim_review.candidates(world, HSE, ALL, store)
    assert c.checklist_saved and [(b["id"], b["why"]) for b in c.books] == [
        (SAFETY, aim_review.WHY_CITED)
    ]
    assert c.left_out and c.left_out[0]["count"] >= 1
    _off(monkeypatch)
    before = aim_review.candidates(world, HSE, ALL, store)
    assert (POOL_1, aim_review.WHY_SAVED) in [(b["id"], b["why"]) for b in before.books]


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
    pack = CP.propose(world, HSE, HSE_PAGES, ALL)
    found = pack.found
    assert [(p.doc_id, p.why, p.name) for p in found] == [
        (GT, CP.WHY_GENERAL_TERMS, CP.NAME_GENERAL_TERMS),
        (SCH_B, CP.WHY_NAMED_PART, "Schedule B"),
        (APP_4, CP.WHY_NAMED_PART, "Appendix 4"),
        (CLAR, CP.WHY_CLARIFICATIONS, CP.NAME_CLARIFICATION),
    ]
    assert (
        pack.hidden == 1
    )  # the addendum the person may not read: counted, never named
    assert (
        pack.blocked == 1 and pack.cut == 0
    )  # the blocked general-terms copy: counted, never proposed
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
    pack = CP.propose(world, HSE, HSE_PAGES, ALL)
    assert pack.found == [] and pack.block_unreadable
    out = review_leaving.general_leaving(
        world,
        HSE,
        ALL,
        SimpleNamespace(paper_approved=True, is_contract=True),
        leaves=True,
        explicit=True,
    )
    assert any(d.get("reason") == CP.BLOCK_UNREADABLE for d in out["not_sent"])


def test_a_paper_outside_any_package_and_the_switch_off_propose_nothing(
    world, blocked, monkeypatch
):
    assert CP.propose(
        world, PAPER, {1: "Schedule B and Appendix 4"}, ALL
    ) == CP.Package([])
    _off(monkeypatch)
    assert CP.propose(world, HSE, HSE_PAGES, ALL) == CP.Package([])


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
    assert (
        BLOCKED not in text and "General Terms copy" not in text
    )  # counted, never named
    blocked_row = [
        d for d in out["not_sent"] if d.get("reason") == review_leaving.BLOCKED_WORDS
    ]
    assert blocked_row == [
        {
            "name": "1 package paper(s)",
            "kind": R.KIND_WORDS,
            "why": CP.BOUNDARY,
            "reason": review_leaving.BLOCKED_WORDS,
        }
    ]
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


# ---- review B of #2065: clarifications only when issued, counts with their boundary, subject by title first ------------------------


def _add_parts(conn, docs: list[tuple[str, str, dict]], start: int = 20) -> None:
    """More parts of the same invented merged file."""
    with conn:
        for no, (doc, name, pages) in enumerate(docs, start):
            _doc(conn, doc, name, "CONTRACT_DOCUMENT", pages)
            conn.execute(
                "INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, state, child_id)"
                " VALUES (?, ?, ?, ?, 'bookmarks', ?, 'written', ?)",
                (MERGED, no, no, no, f"part {no}", doc),
            )


NOT_ISSUED_TITLES = (
    "Clarification Request Form.pdf",
    "Technical clarification request from contractor.pdf",
    "Addendum to Datasheet.pdf",
    "Design basis addendum.pdf",
    "Q&A log.pdf",
    "Pre bid meeting minutes.pdf",
)
ISSUED_TITLES = (
    "Clarifications issued to bidders.pdf",
    "Q&A Responses.pdf",
    "Notice to Bidders 3.pdf",
    "Addendum No. 2 to the Tender.pdf",
    "Responses to bidders questions.pdf",
)


def test_an_unanswered_request_is_never_proposed_as_a_clarification(world, blocked):
    docs = [
        (f"doc_w15_n{i}", t, {1: "Text of an invented paper.\n"})
        for i, t in enumerate(NOT_ISSUED_TITLES)
    ]
    _add_parts(world, docs)
    found = CP.propose(world, HSE, HSE_PAGES, ALL | {d for d, _t, _p in docs}).found
    assert not ({d for d, _t, _p in docs} & {p.doc_id for p in found})


def test_issued_clarifications_are_proposed_and_past_six_the_rest_are_counted(
    world, blocked
):
    docs = [
        (f"doc_w15_y{i}", t, {1: "Text of an invented paper.\n"})
        for i, t in enumerate(ISSUED_TITLES)
    ]
    _add_parts(world, docs)
    pack = CP.propose(world, HSE, HSE_PAGES, ALL | {d for d, _t, _p in docs})
    clar = [p for p in pack.found if p.why == CP.WHY_CLARIFICATIONS]
    assert all(
        p.name == CP.NAME_CLARIFICATION for p in clar
    )  # never "agreed" without a record
    # general terms, Schedule B, Appendix 4, then 6 clarifications held: 9 readable, 6 proposed, 3 counted
    assert (
        len(pack.found) == CP.MAX_PACKAGE
        and pack.cut == 3
        and pack.blocked == 1
        and pack.hidden == 1
    )
    facts = SimpleNamespace(paper_approved=True, is_contract=True)
    out = review_leaving.general_leaving(
        world, HSE, ALL | {d for d, _t, _p in docs}, facts, leaves=True, explicit=True
    )
    cut = [d for d in out["not_sent"] if d.get("reason") == CP.CUT_REASON]
    assert cut == [
        {
            "name": "3 more package paper(s)",
            "kind": R.KIND_WORDS,
            "why": CP.BOUNDARY,
            "reason": CP.CUT_REASON,
        }
    ]
    assert {"count": 3, "why": f"{CP.BOUNDARY}: {CP.CUT_REASON}"} in out["not_listed"]


def test_the_correspondence_record_decides_over_the_title(world, blocked):
    from app import correspondence_store

    answered, open_one = "doc_w15_rec_ok", "doc_w15_rec_open"
    _add_parts(
        world,
        [
            (answered, "Invented form 90012.pdf", {1: "A form.\n"}),
            (open_one, "Q&A Responses 2.pdf", {1: "A form.\n"}),
        ],
    )
    with world:
        correspondence_store.ensure(world)
        for doc, state in ((answered, "approved"), (open_one, "unanswered")):
            world.execute(
                "INSERT INTO correspondence_items (document_id, kind, state, read_from, recogniser_version, recognised_at)"
                " VALUES (?, 'TQ', ?, 'text', 'test', 'x')",
                (doc, state),
            )
    found = {
        p.doc_id: p
        for p in CP.propose(world, HSE, HSE_PAGES, ALL | {answered, open_one}).found
    }
    assert (
        found[answered].name == CP.NAME_AGREED
        and found[answered].why == CP.WHY_CLARIFICATIONS
    )
    assert (
        open_one not in found
    )  # its title reads as answered, but its record is not approved


SUBJECTS = (
    # (title, page 1, page 2, subject): a passing equipment word does not make a commercial paper technical, and back
    ("Payment Schedule.pdf", "PAYMENT SCHEDULE\nMilestone payments for the centrifugal pump package.\n", "", "commercial"),
    ("Liquidated Damages.pdf", "LIQUIDATED DAMAGES\nDelay in delivery of the compressor is charged per week.\n", "", "commercial"),
    ("General Conditions.pdf", "GENERAL CONDITIONS\nThe heat exchanger is delivered to site.\n", "", "commercial"),
    ("part-30.pdf", "SCHEDULE D\nPAYMENT TERMS\nThe pressure vessel is paid on delivery.\n", "", "commercial"),
    ("Technical specification for tube bundle fabrication.pdf", "SCOPE\nRetention is held as agreed.\n", "", "technical"),
    ("Nozzle loads and welding requirements.pdf", "SCOPE\nInvoices follow the contract.\n", "", "technical"),
    ("Hydrotest and NDE requirements for the unit.pdf", "SCOPE\nThe price is fixed.\n", "", "technical"),
    ("part-31.pdf", "SCHEDULE E\nSCOPE OF WORK\nThis part sets out the scope.\nIt applies to the whole works.\n",
     "Welding of the shell to the approved procedure.\nHydrotest at one and a half times design pressure.\n"
     "Radiography of every butt weld.\nNozzle loads to the attached table.\nThe price is fixed.\n", "technical"),
    ("part-32.pdf", "SCHEDULE F\nSCOPE OF WORK\nThis part sets out the scope.\nIt applies to the whole works.\n",
     "Payment is due in thirty days.\nRetention is released at handover.\nThe pump spares are listed.\nInvoices in two copies.\n",
     "commercial"),
    # both reviewers of 5536938a: a line with a commercial AND a technical word decides nothing (the next step reads); "commercial" and
    # "guarantee" are no commercial subject (a confidentiality banner, a datasheet's guarantee point)
    ("Fire and Gas Detection HSE Specification.pdf", "SCOPE OF WORK\nThis part sets out the scope.\nIt applies to the whole works.\n",
     "Detector spacing to the layout drawing.\nWiring to the design basis.\nInspection and test at the works.\n", "technical"),
    ("Technical and Commercial Specification.pdf", "SCOPE\nRetention is held as agreed.\n", "", "technical"),
    ("Performance Guarantee Test Procedure for Pumps.pdf", "SCOPE\nInvoices follow the contract.\n", "", "technical"),
    ("part-33.pdf", "COMMERCIAL IN CONFIDENCE\nNOZZLE LOADS AND WELDING REQUIREMENTS\nLoads are given per nozzle.\n", "",
     "technical"),
    ("Schedule 7 - Payment Terms.pdf", "SCHEDULE 7\nThe compressor is paid in three stages.\n", "", "commercial"),
    ("Insurance requirements for turbine package.pdf", "INSURANCE\nCover for the turbine during transport.\n", "", "commercial"),
)  # fmt: skip


@pytest.mark.parametrize(("title", "one", "two", "want"), SUBJECTS)
def test_the_subject_is_read_from_the_title_then_the_headings_then_the_body(
    world, title, one, two, want
):
    doc = "doc_w15_subject"
    with world:
        _doc(
            world,
            doc,
            title,
            "CONTRACT_DOCUMENT",
            {1: one, **({2: two} if two else {})},
        )
    assert (
        CP.subject(world, doc, "contract", L.library(world, exclude=frozenset({doc})))
        == want
    )


def test_a_package_paper_outside_access_is_counted_and_nothing_of_it_is_read(
    world, blocked, monkeypatch
):
    """Review A of #2065: access first. Every package paper the person may not read is counted (whatever its title or record), and
    none of its titles, records or pages is read."""
    allowed = ALL - {
        OTHER
    }  # OTHER (a Schedule nobody names) and HIDDEN are outside access
    read: list[str] = []
    for name in ("_titles", "_parts_of"):
        real = getattr(CP, name)
        monkeypatch.setattr(
            CP, name, lambda conn, d, *a, _r=real: (read.append(d), _r(conn, d, *a))[1]
        )
    pack = CP.propose(world, HSE, HSE_PAGES, allowed)
    assert pack.hidden == 2
    assert (
        not ({OTHER, HIDDEN} & set(read)) and read
    )  # the readable ones were read, the others never


# ---- live check of #2065: a part titled only by its letter, and the left-out count -----------------------------------------------


def test_a_part_titled_only_by_its_letter_is_read_by_its_first_page_headings(
    world, blocked, monkeypatch
):
    sentence = "The contractor shall comply with the general terms and conditions of this contract at all times.\n"
    docs = [
        (
            "doc_w15_sa",
            "SCHEDULE A.pdf",
            {1: "SCHEDULE A\nGENERAL TERMS AND CONDITIONS\n1. Definitions apply.\n"},
        ),
        (
            "doc_w15_sj",
            "SCHEDULE J.pdf",
            {
                1: "SCHEDULE J\nPRE-BID CLARIFICATION AND NOTICES\nAnswers given to bidders.\n"
            },
        ),
        (
            "doc_w15_sk",
            "SCHEDULE K.pdf",
            {1: "SCHEDULE K\nPRE-BID CLARIFICATIONS CORRESPONDENCE\nLetters issued.\n"},
        ),
        (
            "doc_w15_sl",
            "SCHEDULE L.pdf",
            {1: "SCHEDULE L\nPRE-BID CLARIFICATION REQUEST FORM\nTo be filled in.\n"},
        ),
        ("doc_w15_sm", "SCHEDULE M.pdf", {1: "SCHEDULE M\nSITE RULES\n" + sentence}),
    ]
    _add_parts(world, docs)
    monkeypatch.setattr(CP, "MAX_PACKAGE", 20)
    found = {
        p.doc_id: p
        for p in CP.propose(
            world, HSE, HSE_PAGES, ALL | {d for d, _t, _p in docs}
        ).found
    }
    assert found["doc_w15_sa"].why == CP.WHY_GENERAL_TERMS
    assert found["doc_w15_sj"].why == found["doc_w15_sk"].why == CP.WHY_CLARIFICATIONS
    assert (
        found["doc_w15_sj"].name == CP.NAME_CLARIFICATION
    )  # never "agreed" without an approved record
    assert "doc_w15_sl" not in found  # a request form is never the contract's answer
    assert "doc_w15_sm" not in found  # a sentence that mentions the terms is no heading


def test_the_left_out_count_is_what_the_list_by_kind_would_have_shown(world):
    """Live, 2 Dec 2026: the count said the whole library. It counts only the books the list by kind would have shown this person,
    after the cap: here the cited book and 19 of 28 pool books were shown before, so 19 are left out, not 28."""
    with world:
        for i in range(25):
            book = f"doc_w15_more{i:02d}"
            _doc(
                world,
                book,
                f"ISO 98{i:03d}.pdf",
                "COMPANY_STANDARD",
                {1: f"Heading\n2.{i} The vendor shall agree item {i}.\n"},
            )
            _rule(
                world, book, f"2.{i}", f"The vendor shall agree item {i}.", "contract"
            )
    allowed = ALL | {f"doc_w15_more{i:02d}" for i in range(25)}
    c = aim_review.candidates(world, HSE, allowed, MemoryStore())
    assert [(b["id"], b["why"]) for b in c.books] == [(SAFETY, aim_review.WHY_CITED)]
    assert c.left_out == [
        {"count": aim_review.MAX_BOOKS - 1, "why": CP.WHY_NOT_SUBJECT[CP.COMMERCIAL]}
    ]


# ---- reviews of #2066: the heading is the first one or two lines, covered by the phrase -------------------------------------------

HEADINGS = (
    # (first page, read as: "general", "clar" or None) - titles say nothing ("SCHEDULE X.pdf")
    (
        "TABLE OF CONTENTS\nNotices to Bidders\n2. Scope\n",
        None,
    ),  # a contents page whose entry has no number
    (
        "CONTENTS\n1. General\n2. Notices to Bidders\n3. Scope\n",
        None,
    ),  # a contents page
    (
        "RE: Pre-bid clarifications\nDear Sir,\nPlease find the answers below.\n",
        None,
    ),  # a letter
    (
        "SCHEDULE J\nGeneral terms of payment for variations\nVariations are paid monthly.\n",
        None,
    ),  # the phrase covers 2 of 6 words
    (
        "AMENDMENTS TO THE GENERAL CONDITIONS OF CONTRACT\nClause 4 is replaced.\n",
        None,
    ),  # 3 of 7 words
    # 3 of 11 words: does not fit the half-span rule; the paper is proposed only when its title says so
    (
        "GENERAL CONDITIONS OF CONTRACT FOR THE SUPPLY OF ROTATING EQUIPMENT PACKAGES\n1. Definitions.\n",
        None,
    ),
    (
        "CONDITIONS OF\nCONTRACT\n1. Definitions apply to this contract.\n",
        "general",
    ),  # a two-line heading
    (
        "CLARIFICATIONS\nISSUED\nThe answers given to the bidders are binding.\n",
        "clar",
    ),  # a two-line heading
    (
        "GENERAL CONDITIONS OF CONTRACT\n1. Definitions.\nFORM OF TENDER\nThe tender form is in Schedule T.\n",
        "general",
    ),
    (
        "SCHEDULE J\nPRE-BID CLARIFICATION AND NOTICES\nThe answers form part of the contract.\n",
        "clar",
    ),
    (
        "SCHEDULE J\nWORKS\nPRE-BID CLARIFICATIONS\nOnly lines one and two are the heading.\n",
        None,
    ),  # line 3 is never read
)


@pytest.mark.parametrize(("page", "want"), HEADINGS)
def test_a_heading_is_the_first_one_or_two_lines_covered_by_the_phrase(
    world, blocked, monkeypatch, page, want
):
    doc = "doc_w15_head"
    _add_parts(world, [(doc, "SCHEDULE X.pdf", {1: page})])
    monkeypatch.setattr(CP, "MAX_PACKAGE", 20)
    found = {
        p.doc_id: p.why for p in CP.propose(world, HSE, HSE_PAGES, ALL | {doc}).found
    }
    expect = {
        "general": CP.WHY_GENERAL_TERMS,
        "clar": CP.WHY_CLARIFICATIONS,
        None: None,
    }[want]
    assert found.get(doc) == expect


def test_a_running_header_on_most_parts_is_no_heading(world, blocked, monkeypatch):
    """Most parts (8 of the 15 readable) open with the same invented banner: it is skipped, and the next line is the heading."""
    banner = "GENERAL CONDITIONS APPLY"  # alone it would read as the general terms
    docs = [
        (
            f"doc_w15_rh{i}",
            f"SCHEDULE R{i}.pdf",
            {1: f"{banner}\nPART {i}\nText of part {i}.\n"},
        )
        for i in range(7)
    ]
    docs.append(
        (
            "doc_w15_rhc",
            "SCHEDULE RC.pdf",
            {1: f"{banner}\nCLARIFICATIONS ISSUED\nAnswers.\n"},
        )
    )
    _add_parts(world, docs)
    monkeypatch.setattr(CP, "MAX_PACKAGE", 20)
    found = {
        p.doc_id: p.why
        for p in CP.propose(
            world, HSE, HSE_PAGES, ALL | {d for d, _t, _p in docs}
        ).found
    }
    assert not any(
        found.get(f"doc_w15_rh{i}") == CP.WHY_GENERAL_TERMS for i in range(7)
    )
    assert found["doc_w15_rhc"] == CP.WHY_CLARIFICATIONS


def test_a_heading_word_one_letter_off_a_key_word_still_reads():
    """Live, 2 Dec 2026: a clarifications schedule's own heading spelled its key word with a letter missing, so it was never
    proposed. A heading word one letter away from a long key word reads as that word; short words and exclusions do not."""
    from app.aim_review import contract_package as CP

    assert (
        CP._spelled("“pre bid clarifcation and notices”")
        == "“pre bid clarification and notices”"
    )
    assert (
        CP._spelled("general condtions of contract") == "general conditions of contract"
    )
    assert (
        CP._spelled("request for quotation") == "request for quotation"
    )  # nothing near a key word
    assert CP._spelled("bid") == "bid" and CP._spelled("addenda") == "addenda"
    assert (
        CP._spelled("conditions of contract") == "conditions of contract"
    )  # a key word itself is never changed
    assert CP._covers(
        CP._CLAR_ISSUED, CP._spelled("“pre bid clarifcation and notices”")
    )
