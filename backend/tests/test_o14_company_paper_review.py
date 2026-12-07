# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""The second reviewer's four faults of 2 Dec 2026 on a company-issued paper (a part of a split contract), fixed by general rules:
  1. TYPE: a contract part (role, split from a contract file, a schedule / annexure label in its name or on its first page) is named a
     contract document by ONE decision (`paper_issuer.contract_part`) that the page header and the review's kind both read;
  2. AUDIENCE: a paper the COMPANY issued is answered by the company ("Contract gap for COMPANY"), never "contractor to ...", and no
     contractor copy is offered; a contractor's paper keeps its words; a review made before keeps its stored words;
  3. RULE BOOKS NAMED IN THE PAPER: a held one is listed for use, one of a held family not held is listed "not held" and on the
     missing list;
  4. "ALSO:" BUNDLES: one accept/reject line per issue, the parts kept together, page = database = file rows.
Invented papers, names and values only."""

from __future__ import annotations

import io
import re

import pytest
from openpyxl import load_workbook

from app import (
    agent_general_crs,
    agent_review_kind,
    aim_review_store,
    db,
    doc_router,
    paper_issuer,
    standard_ids,
    standards_inventory,
)
from app import (
    aim_review_card as K,
)
from app import (
    aim_review_merge as M,
)
from app import (
    aim_review_view as V,
)
from app.aim_review import library as L
from app.config import settings
from tests.test_aim_sheet_rule import BOOK, PAPER, _doc, _line, make_run
from tests.test_crs_endpoint import NOW, temp_db  # noqa: F401 - fixture
from tests.test_g_asks import point
from tests.test_g_signoff import CODE, client

#: The words that address the contractor as the one who answers (the rule's own list, plus the older writer's fixed openers).
AUDIENCE = re.compile(
    r"(?i)\bcontractor to\b|\bask the contractor\b|\bquestion for the contractor\b"
)
BASE = f"/api/reviews/papers/{PAPER}/general"


def _role(doc_id: str, role: str | None) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO document_classification (document_id, suggested_by, document_role) VALUES (?,?,?)",
            (doc_id, "test", role),
        )


def _page(doc_id: str, no: int, text: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?,?,?,?,1)",
            (doc_id, no, text, len(text)),
        )


def _routed(doc_id: str, kind: str | None, state: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO document_kinds (document_id, kind, state, evidence, router_version, routed_at) VALUES (?,?,?,?,?,?)",
            (doc_id, kind, state, "{}", "2", NOW),
        )


def _both(doc_id: str) -> tuple[str | None, str | None]:
    """(the kind the page header shows, the kind the review reads)."""
    with db.connect() as conn:
        header = doc_router.of_documents([doc_id]).get(doc_id, {}).get("document_kind")
        return header, agent_review_kind.read_kind(conn, doc_id)["kind"]


# ------------------------------------------------------------------------------------------------ 1. TYPE


def test_a_schedule_attachment_by_its_name_is_a_contract_document_in_the_header_and_the_review(
    temp_db,
):
    _doc("doc_sched", "SCHEDULE Q - Attachment IV.pdf")
    _page("doc_sched", 1, "Invented heading of a page\nsome body text")
    _routed(
        "doc_sched", None, "needs_engineer"
    )  # the router had no contract cue: "Type unclear"
    assert _both("doc_sched") == ("contract", "contract")
    shown = doc_router.of_documents(["doc_sched"])["doc_sched"]
    assert (
        shown["document_kind_state"] == "suggested"
        and "contract" in shown["document_kind_evidence"]["reason"]
    )


def test_an_annexure_printed_on_the_first_page_is_a_contract_document(temp_db):
    _doc("doc_annex", "part-7.pdf")
    _page(
        "doc_annex",
        1,
        "ANNEXURE 3 TO THE AGREEMENT\nInvented Site Access Rules\nbody text follows",
    )
    assert _both("doc_annex") == ("contract", "contract")


def test_a_part_split_from_a_contract_file_is_a_contract_document(temp_db):
    _doc("doc_parent", "invented-merged-contract.pdf")
    _doc("doc_child", "part-2-merged-pages-5-9.pdf")
    _role("doc_parent", "CONTRACT_DOCUMENT")
    _page("doc_child", 1, "Invented terms of payment\nbody")
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, child_id) VALUES (?,?,?,?,?,?,?)",
            ("doc_parent", 2, 5, 9, "bookmarks", "Part 2", "doc_child"),
        )
    assert _both("doc_child") == ("contract", "contract")


def test_the_contract_document_role_is_a_contract_document_even_when_the_router_could_not_tell(
    temp_db,
):
    _doc("doc_role", "invented-terms.pdf")
    _role("doc_role", "CONTRACT_DOCUMENT")
    _page("doc_role", 1, "Invented general terms\nbody")
    _routed("doc_role", None, "needs_engineer")
    assert _both("doc_role") == ("contract", "contract")


@pytest.mark.parametrize(
    "name, role, confirmed",
    [
        (
            "Appendix A - Invented pump data sheet.pdf",
            None,
            None,
        ),  # an appendix alone is not a contract part
        (
            "SCHEDULE Q - Attachment IV.pdf",
            "CONTRACTOR_SUBMITTAL",
            None,
        ),  # the recorded role decides
        (
            "SCHEDULE Q - Attachment IV.pdf",
            None,
            "datasheet",
        ),  # an engineer's confirmed kind decides
        (
            "INVENTED SCH 001 list.pdf",
            None,
            None,
        ),  # a type code ("SCH") is no label word
    ],
)
def test_other_papers_are_not_contract_parts(temp_db, name, role, confirmed):
    _doc("doc_x", name)
    _page("doc_x", 1, "Invented data sheet\nDesign pressure : 10 bar")
    if role:
        _role("doc_x", role)
    if confirmed:
        _routed("doc_x", confirmed, "confirmed")
    with db.connect() as conn:
        assert paper_issuer.contract_part(conn, "doc_x") is None
    assert _both("doc_x")[0] != "contract"


@pytest.mark.parametrize(
    "name, first_line",
    [
        (
            "Pump datasheet - see Schedule Q.pdf",
            "Invented pump data sheet",
        ),  # a label inside a name
        ("Line_Schedule_A.pdf", "Invented line list"),  # a word before the label
        (
            "Annexure 2 - Invented pump datasheet.pdf",
            "Invented pump data sheet",
        ),  # an annexure alone is no contract part
        (
            "invented-sheet.pdf",
            "Annexure 2 applies to this data sheet in full",
        ),  # a sentence, not a heading
        (
            "invented-sheet-2.pdf",
            "Schedule Q applies to this data sheet in full",
        ),  # a sentence, even with a schedule
    ],
)
def test_a_label_inside_a_name_or_a_sentence_is_no_contract_part(
    temp_db, name, first_line
):
    _doc("doc_y", name)
    _page("doc_y", 1, f"{first_line}\nDesign pressure : 10 bar")
    with db.connect() as conn:
        assert paper_issuer.contract_part(conn, "doc_y") is None


@pytest.mark.parametrize(
    "name, first_line",
    [
        ("SCHEDULE Q - Attachment IV.pdf", "Invented heading"),
        (
            "03 - Schedule Q - Invented Terms.pdf",
            "Invented heading",
        ),  # a leading sequence number is not part of the name
        ("Annexure 3 to the Contract.pdf", "Invented heading"),
        ("part-1.pdf", "SCHEDULE Q"),
        ("part-2.pdf", "ATTACHMENT 2 TO SCHEDULE Q"),
        ("part-3.pdf", "Schedule 3 - Invented Payment Terms"),
    ],
)
def test_a_contract_part_label_as_a_heading_is_a_contract_part(
    temp_db, name, first_line
):
    _doc("doc_z", name)
    _page("doc_z", 1, f"{first_line}\nInvented body text")
    assert _both("doc_z") == ("contract", "contract")


def test_a_confirmed_contract_keeps_its_confirmed_state_in_the_header(temp_db):
    _doc("doc_c", "SCHEDULE Q - Attachment IV.pdf")
    _role("doc_c", "CONTRACT_DOCUMENT")
    _routed("doc_c", "contract", "confirmed")
    shown = doc_router.of_documents(["doc_c"])["doc_c"]
    assert (
        shown["document_kind"] == "contract"
        and shown["document_kind_state"] == "confirmed"
    )


def test_the_review_names_a_contract_part_a_contract_whatever_kind_the_ai_named(
    temp_db,
):
    _doc("doc_role", "invented-terms.pdf")
    _role("doc_role", "CONTRACT_DOCUMENT")
    _doc("doc_sub", "invented-datasheet.pdf")
    _role("doc_sub", "CONTRACTOR_SUBMITTAL")
    with db.connect() as conn:
        assert (
            paper_issuer.named_kind(
                conn, "doc_role", {"kind": "other", "subject": "x"}
            )["kind"]
            == "contract"
        )
        assert paper_issuer.named_kind(conn, "doc_sub", {"kind": "datasheet"}) == {
            "kind": "datasheet"
        }
        # the engine's hook after the paper is named (`document_groups.route`) records the same kind
        from types import SimpleNamespace

        from app import document_groups

        state = SimpleNamespace(paper_id="doc_role", run_id="run-x", identity={})
        document_groups.route(conn, state, {"kind": "other", "subject": "x"}, dict)
        assert state.identity["kind"] == "contract"


# ------------------------------------------------------------------------------------------------ 2. AUDIENCE

ASKS = (
    "Contractor to confirm the invented warranty period.",
    "We ask the contractor to state the invented spares list.",
)


def _audience_lines():
    return [
        _line(1, "Question", "Question", comment=ASKS[0], ask="open", item_id="C01"),
        _line(2, "AI opinion", "AI opinion", comment=ASKS[1], item_id="C02"),
    ]


def _marked(run_id: str, marker: str | None) -> None:
    with db.connect() as conn:
        conn.execute(
            f"UPDATE {aim_review_store.RUNS} SET grouping_version = ? WHERE run_id = ?",
            (marker, run_id),
        )


@pytest.fixture
def company_paper(temp_db):
    _doc(PAPER, "invented-terms.pdf")
    _doc(BOOK, "invented-book.pdf")
    _role(PAPER, "CONTRACT_DOCUMENT")
    make_run("run-new", _audience_lines())
    _marked("run-new", M.PER_ISSUE)
    make_run("run-old", _audience_lines(), created="2026-11-30T10:00:00Z")
    _marked("run-old", M.SAME_ISSUE)
    return client(PAPER, BOOK)


def _json(c, run):
    r = c.get(f"{BASE}?run_id={run}")
    assert r.status_code == 200, r.text
    return r.json()


def _cells(data: bytes) -> list[str]:
    return [
        str(v)
        for ws in load_workbook(io.BytesIO(data))
        for row in ws.iter_rows(values_only=True)
        for v in row
        if v
    ]


def test_a_company_paper_is_answered_by_the_company_and_has_no_contractor_copy(
    company_paper,
):
    c = company_paper
    page = _json(c, "run-new")
    for cm in page["comments"]:
        assert (
            cm["we_ask"].startswith(paper_issuer.contract_gap())
            and cm["audience"] == "company"
        )
        for text in (cm["we_ask"], cm["comment"], cm.get("basis") or ""):
            assert not AUDIENCE.search(text), text
    assert all(not AUDIENCE.search(p["comment"]) for p in page["points"])
    assert page["completeness"]["ok"] is True
    team = c.get(f"{BASE}/sheet", params={"run_id": "run-new"})
    assert team.status_code == 200 and not any(
        AUDIENCE.search(x) for x in _cells(team.content)
    )
    # no contractor copy: the screen's sentence, the sign-off makes none, and the file is refused with the sentence
    assert page["signoff"]["no_contractor_copy"] == paper_issuer.no_contractor_copy()
    assert c.post(f"{BASE}/accept-rest", json={"run_id": "run-new"}).status_code == 200
    r = c.post(f"{BASE}/signoff", json={"run_id": "run-new", "review_code": CODE})
    assert r.status_code == 200, r.text
    with db.connect() as conn:
        assert (
            conn.execute(f"SELECT COUNT(*) FROM {aim_review_store.ISSUED}").fetchone()[
                0
            ]
            == 0
        )
    refused = c.get(f"{BASE}/sheet", params={"run_id": "run-new", "copy": "contractor"})
    assert refused.status_code == 409 and "No contractor copy" in refused.text


def test_a_company_review_made_before_keeps_its_stored_words_but_gets_no_contractor_copy(
    company_paper,
):
    page = _json(company_paper, "run-old")
    assert sorted(cm["we_ask"] for cm in page["comments"]) == sorted(ASKS)
    assert page["signoff"]["no_contractor_copy"] == paper_issuer.no_contractor_copy()


def test_a_contractor_datasheet_keeps_its_words_and_its_contractor_copy(temp_db):
    _doc(PAPER, "invented-datasheet.pdf")
    _doc(BOOK, "invented-book.pdf")
    _role(PAPER, "CONTRACTOR_SUBMITTAL")
    make_run("run-new", _audience_lines())
    _marked("run-new", M.PER_ISSUE)
    c = client(PAPER, BOOK)
    page = _json(c, "run-new")
    assert page["signoff"]["no_contractor_copy"] is None
    assert sorted(cm["we_ask"] for cm in page["comments"]) == sorted(ASKS)
    assert all("audience" not in cm for cm in page["comments"])
    assert c.post(f"{BASE}/accept-rest", json={"run_id": "run-new"}).status_code == 200
    assert (
        c.post(
            f"{BASE}/signoff", json={"run_id": "run-new", "review_code": CODE}
        ).status_code
        == 200
    )
    assert (
        c.get(
            f"{BASE}/sheet", params={"run_id": "run-new", "copy": "contractor"}
        ).status_code
        == 200
    )


def test_a_contractor_copy_kept_before_the_paper_counted_as_company_issued_is_refused(
    temp_db,
):
    """The guard of the kept copy (`aim_review_signoff.issued_copy`): signed and kept while the paper was a contractor's, then the
    paper is known as a contract document. Its CURRENT role decides (owner's rule: a company paper stays internal): 409."""
    _doc(PAPER, "invented-datasheet.pdf")
    _doc(BOOK, "invented-book.pdf")
    _role(PAPER, "CONTRACTOR_SUBMITTAL")
    make_run("run-old", _audience_lines())
    c = client(PAPER, BOOK)
    assert c.post(f"{BASE}/accept-rest", json={"run_id": "run-old"}).status_code == 200
    assert (
        c.post(
            f"{BASE}/signoff", json={"run_id": "run-old", "review_code": CODE}
        ).status_code
        == 200
    )
    kept = c.get(f"{BASE}/sheet", params={"run_id": "run-old", "copy": "contractor"})
    assert kept.status_code == 200
    with db.connect() as conn:
        assert (
            conn.execute(f"SELECT COUNT(*) FROM {aim_review_store.ISSUED}").fetchone()[
                0
            ]
            == 1
        )  # a copy is kept
    _role(PAPER, "CONTRACT_DOCUMENT")
    refused = c.get(f"{BASE}/sheet", params={"run_id": "run-old", "copy": "contractor"})
    assert refused.status_code == 409 and "No contractor copy" in refused.text


@pytest.mark.parametrize(
    "said, meant",
    [
        ("State the value; also contractor to confirm the invented spares.", "State the value; also COMPANY to confirm the invented spares."),
        ("Also contractor to confirm the invented list.", "Also COMPANY to confirm the invented list."),
        ("See the note (Contractor to state the invented value).", "See the note (COMPANY to state the invented value)."),
        ("Contractors to confirm the invented list.", "COMPANY to confirm the invented list."),
        ("5.3 Contractor to provide the invented plan.", "5.3 COMPANY to provide the invented plan."),
        ("The contractors are requested to state the invented date.", "COMPANY to state the invented date."),
        ('The paper says "5.3 Contractor to provide X. The Contractor shall supply Y."; keep it.',
         'The paper says "5.3 Contractor to provide X. The Contractor shall supply Y."; keep it.'),  # a quote keeps its own words
    ],
)  # fmt: skip
def test_every_way_an_ask_addresses_the_contractor_is_worded_for_the_company(
    monkeypatch, said, meant
):
    monkeypatch.setattr(settings, "crs_company_name", "")
    assert paper_issuer.address(said) == meant
    assert not AUDIENCE.search(paper_issuer.address(said).split('"')[0])


@pytest.mark.parametrize(
    "said",
    [
        "The Contractor shall provide the plan but the schedule sets no date for it.",
        "The Contractor shall not exceed the stated limit, yet no limit is given.",
        "Clause 4.2 says the Contractor shall submit drawings. The Contractor shall also remain liable, but no cap is stated.",
        "The contractors must comply with API 610 but the edition is not stated.",
        "The Contractor is required to submit the invented plan, but no date is set.",
    ],
)  # fmt: skip
def test_a_sentence_describing_the_contractors_obligation_keeps_its_words(
    monkeypatch, said
):
    """Behaviour reviewer of #2115: "The Contractor shall ..." in a contract-gap comment DESCRIBES the obligation; rewording it to
    "COMPANY to ..." would reverse its meaning. Only the forms of an ask are reworded."""
    monkeypatch.setattr(settings, "crs_company_name", "")
    assert paper_issuer.address(said) == said


def test_the_company_wording_keeps_a_quotation_and_rewords_only_the_ask(monkeypatch):
    monkeypatch.setattr(
        settings, "crs_company_name", ""
    )  # no name configured: the app's own party word
    said = paper_issuer.headed('The paper states "Spares are listed. Contractor to supply the invented spares."; contractor to '
                               "confirm the quantity.")  # fmt: skip
    assert said == ('Contract gap for COMPANY: The paper states "Spares are listed. Contractor to supply the invented spares."; '
                    "COMPANY to confirm the quantity.")  # fmt: skip
    # a contractor named inside a sentence is the paper's subject, not the one who answers
    assert paper_issuer.address(
        "The invented warranty of the contractor is not stated."
    ) == ("The invented warranty of the contractor is not stated.")


def test_the_company_name_the_crs_prints_is_the_one_who_answers(monkeypatch):
    """The name comes from the operator's settings at call time (never from code): an invented name here."""
    monkeypatch.setattr(settings, "crs_company_name", "ZQCO")
    assert paper_issuer.headed("Contractor to confirm the invented value.") == (
        "Contract gap for ZQCO: ZQCO to confirm the invented value."
    )
    assert (
        "ZQCO issued this paper" in paper_issuer.no_contractor_copy()
        and len(paper_issuer.no_contractor_copy()) < 200
    )


def test_the_older_general_writer_asks_the_company_on_a_company_paper():
    ln = {
        "part": 1,
        "verdict_class": "query",
        "topic": "the invented warranty period",
        "subkind": None,
    }
    contractor = agent_general_crs.comment_of(ln, agent_general_crs.words.STATUS_QUERY)
    company = agent_general_crs.comment_of(
        ln, agent_general_crs.words.STATUS_QUERY, company=True
    )
    assert AUDIENCE.search(contractor)  # unchanged for a contractor's paper
    assert not AUDIENCE.search(company) and company.startswith(
        paper_issuer.contract_gap()
    )


# ------------------------------------------------------------------------------------------------ 3. RULE BOOKS NAMED IN THE PAPER


@pytest.fixture
def named_books(temp_db):
    _doc(PAPER, "invented-terms.pdf")
    _role(PAPER, "CONTRACT_DOCUMENT")
    text = "The works shall follow ZQEP-1142 and ZQEP-316 of the invented owner."
    _page(PAPER, 1, text)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash) VALUES (?,?,?,?,?,?,?,?,?)",
            ("ch-1", PAPER, "invented-terms.pdf", 0, 1, 1, text, 14, "h-1"),
        )
    _doc("doc_zq", "ZQEP-1142.pdf")
    _role("doc_zq", "COMPANY_STANDARD")
    with db.connect() as conn:
        conn.execute(
            "UPDATE document_classification SET document_number = ? WHERE document_id = ?",
            ("ZQEP-1142", "doc_zq"),
        )


def test_a_held_rule_book_the_paper_names_is_used_and_a_missing_one_is_listed_not_held(
    named_books,
):
    with db.connect() as conn, standard_ids.readable_books({PAPER, "doc_zq"}):
        cited = {
            name: (e or {}).get("id") for e, name in L.cited_rule_books(conn, PAPER)
        }
        assert (
            cited.get("ZQEP-1142") == "doc_zq"
            and "ZQEP-316" in cited
            and cited["ZQEP-316"] is None
        )
        plan = L.candidates(conn, PAPER, frozenset({PAPER, "doc_zq"}), None)
        assert "doc_zq" in {b["id"] for b in plan.books}
        assert any(
            nh["name"] == "ZQEP-316" and "not held" in nh["why"] for nh in plan.not_held
        )
        # a book outside the caller's access is counted, never listed (rule 5)
        hidden = L.candidates(conn, PAPER, frozenset({PAPER}), None)
        assert (
            "doc_zq" not in {b["id"] for b in hidden.books} and hidden.unreadable >= 1
        )
        # and a family held only in a book the caller may not open is never read: nothing of it is listed "not held"
        assert not any(nh["name"] == "ZQEP-316" for nh in hidden.not_held)
    missing = standards_inventory.cited_but_not_held(
        allowed_document_ids=frozenset({PAPER, "doc_zq"})
    )
    by_name = {m["identifier"]: m for m in missing}
    assert "ZQEP-316" in by_name and "ZQEP-1142" not in by_name
    assert by_name["ZQEP-316"]["cited_by"][0]["source_type"] == "company paper"
    # the missing list of a caller who may not read the ZQEP book reads no ZQEP family
    hidden = standards_inventory.cited_but_not_held(
        allowed_document_ids=frozenset({PAPER})
    )
    assert "ZQEP-316" not in {m["identifier"] for m in hidden}


def test_an_equipment_tag_is_never_read_as_a_held_family(temp_db):
    """A held company book numbered like a tag ("PUMP-610") must not make "PUMP-101" a "not held" citation; nor a three-letter prefix."""
    _doc(PAPER, "invented-terms.pdf")
    _role(PAPER, "CONTRACT_DOCUMENT")
    _page(PAPER, 1, "The invented PUMP-101 and FCVX-12 and QXV-22 follow ZQEP-1142.")
    for doc_id, number in (
        ("doc_pump", "PUMP-610"),
        ("doc_psv", "QXV-90"),
        ("doc_zq", "ZQEP-1142"),
    ):
        _doc(doc_id, f"{number}.pdf")
        _role(doc_id, "COMPANY_STANDARD")
        with db.connect() as conn:
            conn.execute(
                "UPDATE document_classification SET document_number = ? WHERE document_id = ?",
                (number, doc_id),
            )
    assert (
        standard_ids.held_family("QXV-90") is None
    )  # three letters and a number: a tag's shape
    with (
        db.connect() as conn,
        standard_ids.readable_books({PAPER, "doc_pump", "doc_psv", "doc_zq"}),
    ):
        names = {name for _e, name in L.cited_rule_books(conn, PAPER)}
    assert "PUMP-101" not in names and "QXV-22" not in names and "ZQEP-1142" in names


# ------------------------------------------------------------------------------------------------ 4. "ALSO:" BUNDLES

QUOTE = "Invented design pressure : 19 bar per the invented table"
OPINION = "The invented design pressure of 19 bar is above the invented limit; please confirm the basis."
QUESTION = "Please confirm the invented design pressure of 19 bar."


def _pair():
    return [
        point(1, label="AI opinion", item="C7", standard="ZQ-STD-1", clause="4.2", quote=QUOTE, comment=OPINION),
        point(2, label="Question", item="C7", standard="ZQ-STD-1", clause="4.2", quote=QUOTE, comment=QUESTION),
    ]  # fmt: skip


def test_an_also_comment_becomes_one_line_per_issue_kept_together():
    pts = _pair()
    grouped, _ = V.comments_and_confirmations(pts, by_clause=True)
    assert [g["lines"] for g in grouped] == [[1, 2]]  # the bundle the reviewer saw
    by_n = {p["n"]: p for p in pts}
    parts = M.per_issue(grouped, by_n, grouped)
    K.add(parts, [], pts)
    assert [p["lines"] for p in parts] == [[1], [2]]
    assert [p["issue_group"] for p in parts] == [
        {"n": 1, "index": 1, "of": 2},
        {"n": 1, "index": 2, "of": 2},
    ]
    assert [p["we_ask"] for p in parts] == [OPINION, QUESTION] and not any(
        K.ALSO_ASKED in p["we_ask"] for p in parts
    )


def test_one_ask_said_twice_stays_one_comment():
    pts = _pair()
    pts[1]["comment"] = OPINION
    grouped, _ = V.comments_and_confirmations(pts, by_clause=True)
    assert M.per_issue(grouped, {p["n"]: p for p in pts}, grouped) == grouped


def _stored_pair():
    over = {"item_id": "C07", "page": 4, "quote": QUOTE, "quote_unverified": None, "standard": "ZQ-STD-1", "clause": "4.2",
            "field": "Invented design pressure"}  # fmt: skip
    return [
        _line(1, "Question", "Question", comment=QUESTION, ask="concern", **over),
        _line(2, "AI opinion", "AI opinion", comment=OPINION, **over),
        _line(
            3,
            "Question",
            "Question",
            comment="Please state the invented corrosion allowance.",
            ask="open",
        ),
    ]


@pytest.fixture
def stored_runs(temp_db):
    _doc(PAPER, "invented-paper.pdf")
    _doc(BOOK, "invented-book.pdf")
    make_run("run-per-issue", _stored_pair())
    _marked("run-per-issue", M.PER_ISSUE)
    make_run("run-bundled", _stored_pair(), created="2026-11-30T10:00:00Z")
    _marked("run-bundled", M.SAME_ISSUE)
    return client(PAPER, BOOK)


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_a_new_run_has_one_decision_per_issue_and_the_counts_agree(stored_runs):
    c = stored_runs
    page = _json(c, "run-per-issue")
    assert [cm["lines"] for cm in page["comments"]] == [[1], [2], [3]]
    assert [cm.get("issue_group", {}).get("n") for cm in page["comments"]] == [
        1,
        1,
        None,
    ]
    assert (
        page["completeness"]["ok"] is True
    )  # page = database = file rows; every line in exactly one comment
    rows = load_workbook(
        io.BytesIO(c.get(f"{BASE}/sheet", params={"run_id": "run-per-issue"}).content)
    )["Comments"]
    numbered = [r for r in rows.iter_rows(values_only=True) if isinstance(r[0], int)]
    assert len(numbered) == 3  # three accept/reject lines on the file
    assert (
        c.post(f"{BASE}/accept-rest", json={"run_id": "run-per-issue"}).json()[
            "accepted"
        ]
        == 3
    )
    # a run made before keeps its one bundled comment
    assert [cm["lines"] for cm in _json(c, "run-bundled")["comments"]] == [[1, 2], [3]]


# ------------------------------------------------------------------------------------------------ a signed review is unchanged


def test_a_signed_review_is_unchanged(stored_runs, monkeypatch):
    c = stored_runs
    for run in ("run-per-issue", "run-bundled"):
        before = [
            (cm["lines"], cm["we_ask"], cm["title"]) for cm in _json(c, run)["comments"]
        ]
        assert c.post(f"{BASE}/accept-rest", json={"run_id": run}).status_code == 200
        assert (
            c.post(
                f"{BASE}/signoff", json={"run_id": run, "review_code": CODE}
            ).status_code
            == 200
        )
        issued = c.get(
            f"{BASE}/sheet", params={"run_id": run, "copy": "contractor"}
        ).content
        # a later update that groups nothing (every sent line its own comment): the signed groups are rebuilt as signed
        real = V.comments_and_confirmations

        def split(points, real=real, **kw):
            comments, confirmations = real(points, **kw)
            by_n = {p["n"]: p for p in points}
            return [
                {**by_n[n], "lines": [n], "pages": [by_n[n]["page"]]}
                for cm in comments
                for n in cm["lines"]
            ], confirmations

        with monkeypatch.context() as mp:
            mp.setattr(V, "comments_and_confirmations", split)
            assert [
                (cm["lines"], cm["we_ask"], cm["title"])
                for cm in _json(c, run)["comments"]
            ] == before
            assert (
                c.get(
                    f"{BASE}/sheet", params={"run_id": run, "copy": "contractor"}
                ).content
                == issued
            )
