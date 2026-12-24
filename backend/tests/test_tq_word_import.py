"""A corrected Word reply loaded into its query's record, and its e-mail for internal engineering review (owner, 23 Dec 2026). Invented
numbers, names and text; no model, no network."""

from __future__ import annotations

import io
import json
import zipfile
from email import policy
from email.parser import BytesParser

import pytest
from fastapi import HTTPException, UploadFile

from app import access, db
from app import technical_queries as tq
from app import technical_query_auto as A
from app import technical_query_eml as E
from app import technical_query_return as R
from app import technical_query_word_import as W
from app.api import technical_queries as api
from tests.test_tq_bundle_split import PRE, store  # noqa: F401 - `store` is the fixture
from tests.test_tq_files_split import EVAL, _mail

RESO = "COMPANY RESOLUTION/INSTRUCTION TO PROCEED ACCORDING TO EVALUATION"
ME = ("u1", True, True)
FIRST, SECOND = "The painted lining is not required for the tank.", "CONTRACTOR shall update the tank sheet."


def _p(text: str, bold=False) -> str:
    return f"<w:p><w:r>{'<w:rPr><w:b/></w:rPr>' if bold else ''}<w:t xml:space=\"preserve\">{text}</w:t></w:r></w:p>" if text else "<w:p/>"


def _at(name: str) -> zipfile.ZipInfo:
    return zipfile.ZipInfo(name)  # one fixed time: the same form is the same bytes


def _form(number: str, evaluation=(), resolution=(), body="Please confirm the lining.", top="", signed="Name: A. Person") -> bytes:
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'

    def cell(inner: str) -> str:
        return f"<w:tr><w:tc>{inner}</w:tc></w:tr>"

    rows = [cell(_p(body)), cell(_p(EVAL)), cell("".join(map(_p, evaluation)) or "<w:p/>"), cell(_p(RESO)),
            cell("".join(map(_p, resolution)) or "<w:p/>"), cell(_p(signed))]  # fmt: skip
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(_at("[Content_Types].xml"), '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr(_at("word/header1.xml"), f"<w:hdr {ns}>{_p('Code:')}{_p(PRE + number)}</w:hdr>")
        z.writestr(_at("word/document.xml"), f"<w:document {ns}><w:body>{_p(top) if top else ''}<w:tbl>{''.join(rows)}</w:tbl></w:body></w:document>")
    return out.getvalue()


def _good(number="CFC-00901", evaluation=("Tank lining \u2013 not accepted.", FIRST), resolution=("\u2022 " + SECOND,), **more) -> bytes:
    return _form(number, evaluation, resolution, top=R.DRAFT_TOP, **more)


@pytest.fixture
def query(store) -> str:  # noqa: F811
    return _mail(f"{PRE}CFC-00901 Tank lining", {"form.docx": _form("CFC-00901")})


def _scope(user="u1", unrestricted=True, documents=frozenset(), capabilities=frozenset()):
    return access.AccessScope(user_id=user, unrestricted=unrestricted, allowed_document_ids=documents, capabilities=capabilities)


def _load(data: bytes, name="reply.docx", scope=None) -> dict:
    return api.load_word_reply(UploadFile(io.BytesIO(data), filename=name), scope or _scope())


def _item(query_id: str) -> dict:
    return tq.get(query_id, *ME)


def test_the_file_becomes_the_newest_reply_of_the_query_it_answers_and_is_given_back_byte_for_byte(query):
    data = _good()
    out = _load(data)
    assert out["state"] == "loaded" and out["query_id"] == query and "engineer" in out["words"]
    item = _item(query)
    draft = item["drafts"][-1]
    assert item["status"] == "awaiting_review" and FIRST in draft["answer"] and f"- {SECOND}" in draft["answer"]
    assert draft["model"] and draft["letter"]["header"] == W.HEADER and draft["letter"]["flagged"] == 0  # still an AI draft, nothing coloured
    made = R.build(item, lambda _d: True)
    with open(made["path"], "rb") as f:
        assert f.read() == data
    assert made["filename"] == "form-DRAFT.docx" and not made["approved"] and made["label"]


def test_a_newer_file_is_a_newer_version_and_the_same_file_twice_changes_nothing(query):
    _load(_good())
    assert _load(_good())["state"] == "same" and len(_item(query)["drafts"]) == 1
    assert _load(_good(evaluation=("COMPANY keeps the lining as drawn.",)))["state"] == "loaded"
    drafts = _item(query)["drafts"]
    assert [d["version"] for d in drafts] == [1, 2] and FIRST in drafts[0]["answer"] and "as drawn" in drafts[1]["answer"]


@pytest.mark.parametrize("data, says", [
    (_good(evaluation=()), "COMPANY evaluation box"),
    (_good(resolution=()), "COMPANY resolution box"),
    (_good(evaluation=("It is not required (to be checked).",)), "check mark"),
    (_good(evaluation=("Not required (the source says: \u201cno lining\u201d).",)), "check mark"),
    (_good(evaluation=("Not required [S4].",)), "check mark"),
    (_good(evaluation=("Draft by Claude Sonnet: not required.",)), "AI program"),
    (_good("CFC-00977"), "no query with this number"),
    (b"not a word file", "Word file"),
], ids=["no evaluation", "no resolution", "check mark", "source quote", "source mark", "AI name", "unknown number", "no Word file"])  # fmt: skip
def test_a_file_that_is_not_a_finished_reply_of_a_known_query_is_refused_with_the_reason(query, data, says):
    out = _load(data)
    assert out["state"] == "refused" and says.lower() in out["words"].lower(), out["words"]
    assert _item(query)["drafts"] == []


def test_a_reply_an_engineer_typed_or_an_approved_or_closed_one_is_never_replaced(query):
    tq.add_draft(query, "The lining stays.", [], [], "u1", *ME)
    assert "engineer wrote" in _load(_good())["words"]
    for status in ("approved", "send_pending", "sent", "resolved", "duplicate", "cancelled", "failed"):
        with db.connect() as conn:
            conn.execute("UPDATE query_drafts SET model='claude x'")
            conn.execute("UPDATE technical_queries SET status=?", (status,))
        assert _load(_good())["state"] == "refused", status
    assert len(_item(query)["drafts"]) == 1


@pytest.mark.parametrize("new", ["Another text.", "The tank lining is painted only where Appendix 7 of the schedule asks for paint, as Schedule Z clause 4.2.1 says."])
def test_an_approval_or_a_typed_reply_given_in_the_same_moment_wins(query, monkeypatch, new):
    _contract(query)
    _load(_good())
    real = W._own_form

    def meanwhile(*a):
        with db.connect() as conn:
            conn.execute("UPDATE technical_queries SET status='approved' WHERE id=?", (query,))
        return real(*a)

    monkeypatch.setattr(W, "_own_form", meanwhile)
    assert _load(_good(evaluation=(new,)))["state"] == "refused" and _item(query)["evidence"] == []
    assert len(_item(query)["drafts"]) == 1 and _item(query)["status"] == "approved"


def test_lines_outside_the_boxes_that_differ_are_counted_and_said(query):
    assert "outside" not in _load(_good())["words"]
    out = _load(_good(signed="Name:", evaluation=("Other words.",)))
    assert "2 lines outside the COMPANY boxes differ" in out["words"]
    assert "outside the COMPANY boxes" in _item(query)["drafts"][-1]["unresolved_json"]


def test_only_a_person_who_may_change_the_query_loads_a_file(query):
    with pytest.raises(HTTPException) as no:
        _load(_good(), scope=_scope(user="u2", unrestricted=False))
    assert no.value.status_code == 403
    stranger = _scope(user="u2", unrestricted=False, capabilities=frozenset({tq.REVIEWER_CAPABILITY}))
    assert "no query with this number" in _load(_good(), scope=stranger)["words"]
    assert _item(query)["drafts"] == []


def test_the_automatic_runs_leave_a_loaded_reply_alone_and_a_changed_question_does_not_hide_it(query):
    _load(_good())
    assert A.reopen(_item(query)) is False and _item(query)["status"] == "awaiting_review"
    with db.connect() as conn:
        assert conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=? AND status='awaiting_review'" + W.KEPT, (query,)).rowcount == 0
        conn.execute("UPDATE technical_queries SET edited_question='Is another lining allowed for the tank?'")
        from app import technical_query_redraft as RD

        assert query not in RD.candidates(conn)
    assert _item(query)["drafts"][-1]["for_earlier_wording"] is not True
    with pytest.raises(ValueError):
        tq.add_draft(query, "A new AI reply.", [], [], "u1", *ME, model="claude x")
    with db.connect() as conn:  # any other AI reply still goes back, as before
        conn.execute("UPDATE query_drafts SET prompt_version='system-draft-1'")
        assert conn.execute("UPDATE technical_queries SET status='drafting' WHERE id=? AND status='awaiting_review'" + W.KEPT, (query,)).rowcount == 1


CLAUSE = "The tank lining is painted only where Appendix 7 of this schedule asks for it."


def _contract(query_id: str, text=f"4.2.1 Tank lining\n{CLAUSE}", found=False, confirmed=True) -> None:
    """An invented contract paper of two pages: its own page of the clause, and another clause of the same number about something else."""
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) VALUES ('c1','Schedule Z Tanks.pdf',?,1,'c1.pdf','ready','x',1)", ("c" * 64,))
        for page, said in enumerate(("SCHEDULE Z\nTANKS\nThis schedule tells how the tanks are built and tested at the site.", text,
                                     "4.2.1 Office cars\nCars are washed weekly by the driver, who keeps the keys, and every wheel is looked at twice a year by a garage."), start=1):  # fmt: skip
            conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('c1',?,?,?,1)", (page, said, len(said)))
        conn.execute("INSERT INTO document_classification(document_id,document_role,suggested_by,confirmed_at) VALUES ('c1','CONTRACT_DOCUMENT','t',?)", ("x" if confirmed else None,))
        if found:
            conn.execute("INSERT INTO query_evidence(id,query_id,document_id,page_start,page_end,exact_quote,quote_hash,created_at) VALUES ('e1',?,'c1',2,2,?,'h',?)", (query_id, text[:20], tq.now()))


def _approve(query_id: str) -> dict:
    """Through the page's own route, as a reviewer presses Approve: the cited passage confirmed, then the decision."""
    draft = _item(query_id)["drafts"][-1]
    for cited in json.loads(draft["citations_json"]):
        api.classify_query_evidence(query_id, cited["evidence_id"], api.EvidenceClassificationIn(evidence_state="verified", supersession_state="current"), _scope())
    api.decide_query(query_id, api.DecisionIn(decision="approve", draft_id=draft["id"]), _scope())
    return _item(query_id)


NAMED = ("The tank lining is painted only where Appendix 7 of the schedule asks for paint, as Schedule Z clause 4.2.1 says.", "Any cost or schedule impact is not confirmed by this reply.")


def test_a_loaded_reply_is_approved_through_the_page_with_the_source_its_own_words_name(query):
    _contract(query)
    out = _load(_good(evaluation=NAMED))
    assert "1 source passage is linked" in out["words"]
    done = _approve(query)
    assert done["status"] == "approved" and R.build(done, lambda _d: True)["approved"]


def test_the_clause_is_the_one_about_the_same_thing_and_only_proposed_until_the_approval(query):
    _contract(query, confirmed=False)
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET edited_question='Is the tank lining required?'")
    _load(_good(evaluation=NAMED))
    row = _item(query)["evidence"][0]
    assert (row["page_start"], row["evidence_state"], len(_item(query)["evidence"])) == (2, "proposed", 1) and CLAUSE in row["exact_quote"] and row["for_current_question"]
    with pytest.raises(HTTPException) as no:  # the revision of the paper is a person's to confirm
        api.classify_query_evidence(query, row["id"], api.EvidenceClassificationIn(evidence_state="verified"), _scope())
        api.decide_query(query, api.DecisionIn(decision="approve", draft_id=_item(query)["drafts"][-1]["id"]), _scope())
    assert "Confirm source document" in str(no.value.detail)


def test_a_clause_that_is_not_in_the_named_paper_or_is_about_something_else_is_no_source(query):
    _contract(query, text="4.2.2 Tank lining\n" + CLAUSE)
    assert "No source passage" in _load(_good(evaluation=NAMED))["words"] and _item(query)["evidence"] == []


@pytest.mark.parametrize("words", [
    "The lining and the paint of the tank follow API 650 clause 4.2.1 where asked, and the cars follow Schedule Z.",
    "The lining and the paint of the tank follow Schedule Y clause 4.2.1 where asked, and the cars follow Schedule Z clause 9.9.",
    "The lining and the paint of the tank follow Schedule Z, and QQQQ-A-123 clause 4.2.1 where asked.",
    "The tank lining follows Schedule Z; the paint of the tank lining is asked for in clause 4.2.1 and clause 4.3.1 of Schedule Y.",
    "The tank lining and its paint follow Schedule Z, and clause 4.2.1 (a) of Schedule Y as asked.",
    *("The tank lining is painted only where asked: " + said for said in (
        "API 650 clause 4.2.1 and clause 4.3.1 of Schedule Z apply.", "Schedule Y clause 4.2.1 and clause 4.3.1 of Schedule Z apply.",
        "clause 4.2.1 of Schedule Z, Attachment 3.", "clause 4.2.1 of Schedule Z Attachment 3.", "clause 4.2.1 of Schedule Z (Attachment 3).",
        "Schedule Z (Attachment 3) clause 4.2.1.", "Schedule Y clause 4.2.1 (Schedule Z covers the cars).", "API 650 clause 4.2.1 - Schedule Z covers the cars.",
        "Schedule Z (replaced by Schedule Y) clause 4.2.1.", "Schedule Z: 4.2.1 metres of paint.", "Table 4.2.1 of Schedule Z.", "clause 4.2.1 of Schedule Z-1.",
        "clause 4.2.1 of Schedule Z to the pipeline contract.", "clause 4.2.1 of Schedule Z in the pipeline contract.", "Schedule Z (Pipeline Contract), clause 4.2.1.",
        "the vendor manual clause 4.2.1 - Schedule Z does not ask for it.", "the vendor manual clause 4.2.1 (Schedule Z is silent).", "Schedule Z Part 2, clause 4.2.1.",
        "in addition to Schedule Z, clause 4.2.1 asks for it.", "clause 4.2.1 of Schedule Z or Y.", "clause 4.2.1 of the Schedule Z and Y.", "Schedule Z, 4.2.1 to 4.2.3 mm.",
        "clause 4.2.1 of Schedule Z/Y.", "clause 4.2.1 of Schedule Z in the pipeline agreement.", "under the contract for the pipeline, Schedule Z, clause 4.2.1.",
        "by the subcontractor's Schedule Z, clause 4.2.1.", "clause 4.2.1 of Schedule Z in Purchase Order 77.", "Schedule Z, item 4.2.1 on your drawing.",
        "Schedule Z, clause 4.2, and by the vendor manual (4.2.1).", "Schedule Z, clause 4.2, and by clause 4.2 of the vendor manual (4.2.1).", "clause 4.2.1 of Schedule Z of the pipeline contract.")),
    "The tank lining is painted as Schedule Z and clause 4.2.1 of the Scope of Work ask.",
    "The tank lining is painted as Schedule Z and the Scope of Work clause 4.2.1 ask.",
    "The tank lining is painted as Schedule Z and clause 4.2.1 under the vendor procedure ask.",
    "The tank lining is painted as asked: Schedule Y clause 9.9 and clause 4.2.1 / 4.3 of the datasheet for Schedule Z.",
])  # fmt: skip
def test_a_clause_is_never_looked_up_in_another_paper_than_its_own(query, words):
    _contract(query)
    assert "No source passage" in _load(_good(evaluation=(words,)))["words"] and _item(query)["evidence"] == []


@pytest.mark.parametrize("words", [
    "The lining of the tank is painted only where Appendix 7 asks for paint: clause 4.2.1 of Schedule Z.",
    "The lining of the tank is painted only where asked, by Schedule Z clause 4.2.1; see also Attachment 3.",
    "The lining of the tank is painted only where asked, by clauses 9.9 and 4.2.1 of Schedule Z.",
    "The lining of the tank is painted only where asked, by Schedule Z (Rev 07), clause 4.2.1.",
])  # fmt: skip
def test_a_clause_is_found_whichever_way_its_paper_is_named(query, words):
    _contract(query)
    assert "1 source passage is linked" in _load(_good(evaluation=(words,)))["words"]


def test_the_list_of_changes_at_the_front_of_a_standard_is_never_the_clause(query, monkeypatch):
    from app.technical_query_word_sources import _Papers, _telling

    papers, about = _Papers(lambda _d: True, ""), _telling(CLAUSE)
    said = f"4.2.1 Tank lining\n{CLAUSE}"
    for front in (f"4.2.1 Tank lining\nModification\n{CLAUSE}", f"4.2.1 Tank lining\n{CLAUSE}\nThe tank lining is painted only where Appendix 7 of this schedule asks for it."):
        monkeypatch.setattr(papers, "pages", lambda _d, front=front: [(4, front), (30, said)])
        assert papers.clause("a standard", "4.2.1", about, 3)["page"] == 30
    monkeypatch.setattr(papers, "pages", lambda _d: [(4, f"4.2.1 Tank lining\nModification\n{CLAUSE}")])
    assert papers.clause("a standard", "4.2.1", about, 3) is None


def test_a_scope_of_work_is_a_paper_of_its_own_and_a_change_table_is_no_clause(query):
    _contract(query, text=f"4.2.1 Tank lining\nModification: {CLAUSE}")
    with db.connect() as conn:
        conn.execute("UPDATE documents SET filename='100-SOW-7 Scope of Work.pdf' WHERE id='c1'")
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('c1',9,?,9,1)", (f"4.2.1 Tank lining\n{CLAUSE}",))
    said = "The lining of the tank is painted only where asked, by Scope of Work clause 4.2.1."
    assert "1 source passage is linked" in _load(_good(evaluation=(said,)))["words"] and _item(query)["evidence"][0]["page_start"] == 9


def test_an_attachment_belongs_to_its_own_schedule_and_a_number_is_never_a_piece_of_a_longer_one(query):
    from app.technical_query_word_sources import _Papers

    _contract(query)
    with db.connect() as conn:
        conn.execute("UPDATE documents SET filename='QQ-1000-123 ATTACHMENT 3 TO SCHEDULE Z.pdf' WHERE id='c1'")
        conn.execute("UPDATE pages SET text='ATTACHMENT 3 TO SCHEDULE Z\nTANKS' WHERE document_id='c1' AND page_no=1")
    papers = _Papers(lambda _d: True, "")
    for said in ("Schedule Y, Attachment 3, clause 4.2.1.", "Schedule Y Attachment 3 clause 4.2.1.", "clause 4.2.1 of Attachment 3 (Schedule Y).", "clause 4.2.1 of QQ-1000-12."):
        assert papers.clauses_in(said)[0] == [], said
    for said in ("clause 4.2.1 of Attachment 3 to Schedule Z.", "clause 4.2.1 of QQ-1000-123."):
        assert papers.clauses_in(said)[0] == [(("c1",), "4.2.1")], said


def test_the_parts_of_a_named_clause_in_brackets_belong_to_its_paper_until_another_paper_is_named(query):
    from app.technical_query_word_sources import _Papers

    _contract(query)
    papers = _Papers(lambda _d: True, "")
    ranked = "Red books govern over blue: Schedule Z, Sub-Article 7.1 ranks the red books (7.1.3) and the blue books (7.1.4) above the forms (7.1.14)."
    assert [n for d, n in papers.clauses_in(ranked)[0] if d == ("c1",)] == ["7.1", "7.1.3", "7.1.4", "7.1.14"]
    assert [n for _d, n in papers.clauses_in("Schedule Z, Sub-Article 7.1 ranks the red books (7.2.3) above Schedule Y and the forms (7.1.4).")[0]] == ["7.1"]


def test_a_wrapped_line_that_only_speaks_of_the_clause_is_not_the_clause(query):
    _contract(query, text=f"The tank lining is painted only where asked under\n4.2.1 of Schedule C as the basis for it.\n{CLAUSE}")
    assert "No source passage" in _load(_good(evaluation=NAMED))["words"]


@pytest.mark.parametrize("aside", [CLAUSE, CLAUSE[:40], f"4.2.1 Tank lining\n{CLAUSE}"])
def test_a_passage_a_person_set_aside_in_whole_or_part_stays_aside(query, aside):
    _contract(query)
    tq.add_evidence(query, "c1", aside, 2, 2, None, frozenset(), *ME, "u1")
    with db.connect() as conn:
        conn.execute("UPDATE query_evidence SET evidence_state='rejected'")
    assert "No source passage" in _load(_good(evaluation=NAMED))["words"] and len(_item(query)["evidence"]) == 1


@pytest.mark.parametrize("line", ["DRAFT", "DRAFT - internal use only, do not issue", "Internal note: ask the planner.", "Internal: ask the planner.", "This is a draft for review.", "FOR INTERNAL USE ONLY", "Status: DRAFT", "Not to be sent to the contractor", "DRAFT for COMPANY review. Not for sending before an engineer approves it."])
def test_another_draft_line_or_an_internal_note_is_refused(query, line):
    out = _load(_form("CFC-00901", ("Tank lining.", FIRST), (SECOND,), top=line))
    assert out["state"] == "refused" and "internal note" in out["words"] and _item(query)["drafts"] == []


@pytest.mark.parametrize("said", ["with a safety factor of 1.5 as per Schedule Z.", "for a density of 1.5 (Schedule Z).", "for the thickness given in Schedule Z, 1.5 to 3.0 mm.",
                                  "for the thickness of Schedule Z: 1.5 to 3.0 mm.", "with a factor of 1.5 in Schedule Z.", "as Schedule Z 1.5 asks."])  # fmt: skip
def test_a_bare_number_of_two_levels_is_no_clause(query, said):
    _contract(query, text=f"1.5 Tank design\n{CLAUSE}")
    assert "No source passage" in _load(_good(evaluation=("The tank lining is painted only where asked " + said,)))["words"]


def test_a_clause_of_two_levels_is_linked_when_it_is_called_a_clause(query):
    _contract(query, text=f"1.5 Tank design\n{CLAUSE}")
    assert "1 source passage is linked" in _load(_good(evaluation=("The tank lining is painted only where asked in clause 1.5 of Schedule Z.",)))["words"]


def test_a_passage_that_overlaps_one_set_aside_stays_aside(query):
    _contract(query, text=f"4.2.1 Tank lining\n{CLAUSE}\n4.2.2 Doors\nEvery door is green and is closed at night.")
    tq.add_evidence(query, "c1", CLAUSE[20:] + "\n4.2.2 Doors\nEvery door is green", 2, 2, None, frozenset(), *ME, "u1")
    with db.connect() as conn:
        conn.execute("UPDATE query_evidence SET evidence_state='rejected'")
    assert "No source passage" in _load(_good(evaluation=NAMED))["words"]


def test_a_quotation_of_a_named_paper_needs_no_clause_number(query):
    _contract(query)
    assert "1 source passage is linked" in _load(_good(evaluation=(f"Schedule Z says \u201c{CLAUSE}\u201d",)))["words"]


def test_a_source_a_person_kept_is_linked_when_the_file_is_loaded_again(query):
    _contract(query)
    said = _good(evaluation=("The lining stays as it is.",))
    assert "No source passage" in _load(said)["words"]
    tq.add_evidence(query, "c1", CLAUSE, 2, 2, None, frozenset(), *ME, "u1")
    assert "1 source passage is linked" in _load(said)["words"] and _approve(query)["status"] == "approved"


@pytest.mark.parametrize("text", ["Schedule X " + "4.1, " * 5000, "4.1 and " * 6000, "Schedule " * 5000 + "4.1", "4.1 (" * 5000, "A-1 " * 8000], ids=range(5))
def test_long_hostile_text_is_read_quickly(query, text):
    import time

    from app.technical_query_word_sources import _Papers

    papers, start = _Papers(lambda _d: True, text), time.monotonic()
    papers.clauses_in(text)
    papers.clauses_in(text[:1999])
    assert time.monotonic() - start < 3


def test_of_two_copies_of_one_paper_a_clause_is_a_source_only_when_both_say_the_same(query):
    _contract(query)
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) VALUES ('c2','Z copy.pdf',?,1,'c2.pdf','ready','x',3)", ("d" * 64,))
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) SELECT 'c2',page_no,text,char_count,1 FROM pages WHERE document_id='c1'")
        conn.execute("INSERT INTO document_classification(document_id,document_role,suggested_by) VALUES ('c2','CONTRACT_DOCUMENT','t')")
    assert "1 source passage is linked" in _load(_good(evaluation=NAMED))["words"] and _item(query)["evidence"][0]["document_id"] == "c1"  # the confirmed one
    with db.connect() as conn:
        conn.execute("DELETE FROM query_evidence")
        conn.execute("UPDATE query_drafts SET citations_json='[]'")
        conn.execute("UPDATE pages SET text=text||' Now changed.' WHERE document_id='c2' AND page_no=2")
    assert "No source passage" in _load(_good(evaluation=(*NAMED, "A word more.")))["words"]


def _held_twice(query, said=CLAUSE):
    """The contract paper c1 and its copy c2, with the clause kept as a source from c2."""
    _contract(query)
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) VALUES ('c2','Z copy.pdf',?,1,'c2.pdf','ready','x',3)", ("d" * 64,))
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) SELECT 'c2',page_no,text,char_count,1 FROM pages WHERE document_id='c1'")
        conn.execute("INSERT INTO document_classification(document_id,document_role,suggested_by) VALUES ('c2','CONTRACT_DOCUMENT','t')")
    tq.add_evidence(query, "c2", said, 2, 2, None, frozenset(), *ME, "u1")


WHOLE_CLAUSE = f"4.2.1 Tank lining\n{CLAUSE}"
FOUND_IN_C1 = {"document_id": "c1", "page_start": 2, "page_end": 2, "text": CLAUSE, "one_page": True, "locator": "of c1"}


def _rows(columns="id, document_id, evidence_state, locator, found_for"):
    return [dict(r) for r in db.connect().execute(f"SELECT {columns} FROM query_evidence")]


@pytest.mark.parametrize("state", ["verified", "proposed"])
def test_one_passage_is_one_source_whichever_file_of_the_paper_it_was_read_in(query, state):
    from app import document_copies
    from app import technical_query_rulings as RU

    _held_twice(query, WHOLE_CLAUSE)
    with db.connect() as conn:
        conn.execute("UPDATE query_evidence SET evidence_state=?, found_for='an older wording', locator='of c2'", (state,))
    assert document_copies.set_aside(db.connect(), "c2", "c1", difference="", actor=(None, "t"))
    assert "1 source passage is linked" in _load(_good(evaluation=NAMED))["words"]
    with db.connect() as conn:  # the search of the queries and of the earlier rulings: found for today's wording, never a second row
        assert RU.store(conn, query, RU.Found(passages=[{**FOUND_IN_C1, "text": WHOLE_CLAUSE}]), "Is the lining of the tank needed?") == 1
    (row,) = _rows()
    assert (row["document_id"], row["evidence_state"], row["locator"]) == ("c2", state, "of c2")
    assert row["found_for"] == A.key("Is the lining of the tank needed?")


def test_a_source_of_a_copy_that_is_marked_as_replaced_is_kept_from_the_paper_itself(query):
    from app import document_copies

    _held_twice(query)
    with db.connect() as conn:
        assert document_copies.set_aside(conn, "c2", "c1", difference="", actor=(None, "t"))
        said = conn.execute("SELECT quote_hash FROM query_evidence").fetchone()[0]
        assert document_copies.kept_from_a_copy(conn, query, "c1", said)
        conn.execute("UPDATE document_classification SET superseded_by='c1' WHERE document_id='c2'")
        assert document_copies.kept_from_a_copy(conn, query, "c1", said) is None
        conn.execute("UPDATE document_classification SET superseded_by=NULL")
        conn.execute("UPDATE query_evidence SET supersession_state='superseded'")
        # a person's mark on the passage holds: the same words do not come back as a new source of the paper kept
        assert document_copies.kept_from_a_copy(conn, query, "c1", said)
        found = {"document_id": "c1", "page_start": 2, "page_end": 2, "text": CLAUSE, "one_page": True}
        tq._store_row(conn, query, found, CLAUSE, said, {"count": 1, "terms": "", "matches": True}, None, "x", True)
        assert [tuple(r) for r in conn.execute("SELECT document_id, supersession_state FROM query_evidence")] == [("c2", "superseded")]


def test_a_source_the_reader_cannot_open_in_the_copy_is_kept_from_the_paper_itself(query):
    """One role may open the kept paper and not its copy: the copy's row would be no source for that reader."""
    from app import document_copies

    _held_twice(query, WHOLE_CLAUSE)
    with db.connect() as conn:
        conn.execute("INSERT INTO roles(id, name, description, created_at) VALUES ('r-some', 'some', '', 'x')")
        conn.execute("INSERT INTO document_role_access(document_id, role_id, permission, granted_at) VALUES ('c1', 'r-some', 'read', 'x')")
        assert document_copies.set_aside(conn, "c2", "c1", difference="", actor=(None, "t"))
        assert document_copies.kept_from_a_copy(conn, query, "c1", conn.execute("SELECT quote_hash FROM query_evidence").fetchone()[0]) is None
        conn.execute("UPDATE query_evidence SET evidence_state='rejected'")
        assert document_copies.kept_from_a_copy(conn, query, "c1", conn.execute("SELECT quote_hash FROM query_evidence").fetchone()[0])
        conn.execute("UPDATE query_evidence SET evidence_state='proposed'")
    from app.technical_query_word_sources import sources_for

    linked = sources_for(_item(query), NAMED[0], user_id="u1", visible=ME, may_read=lambda d: d != "c2")
    assert [r["document_id"] for r in linked] == ["c1"]


def test_a_passage_far_away_in_the_copy_says_nothing_of_this_page(query):
    from app import document_copies

    _held_twice(query)
    with db.connect() as conn:
        conn.execute("UPDATE query_evidence SET evidence_state='rejected', page_start=40, page_end=40, quote_hash='other'")
    assert document_copies.set_aside(db.connect(), "c2", "c1", difference="", actor=(None, "t"))
    assert "1 source passage is linked" in _load(_good(evaluation=NAMED))["words"]
    assert sorted(r["document_id"] for r in _rows()) == ["c1", "c2"]


def test_a_passage_set_aside_in_the_copy_of_a_paper_does_not_come_back_from_the_paper_kept(query):
    from app import document_copies
    from app import technical_query_rulings as RU

    _held_twice(query)
    with db.connect() as conn:
        conn.execute("UPDATE query_evidence SET evidence_state='rejected'")
        assert document_copies.set_aside(conn, "c2", "c1", difference="", actor=(None, "t"))
        assert RU.store(conn, query, RU.Found(passages=[FOUND_IN_C1]), "Is the lining needed?") == 0  # not counted, no new row
    assert "No source passage" in _load(_good(evaluation=NAMED))["words"]
    found = {"document_id": "c1", "page_start": 2, "page_end": 2, "text": CLAUSE, "one_page": True}
    with db.connect() as conn:
        turned_down = conn.execute("SELECT id, quote_hash FROM query_evidence").fetchone()
        again = tq._store_row(conn, query, found, CLAUSE, turned_down["quote_hash"], {"count": 1, "terms": "", "matches": True}, None, "x", True)
        assert again["turned_down"] and again["evidence_id"] == turned_down["id"] and conn.execute("SELECT COUNT(*) FROM query_evidence").fetchone()[0] == 1
    document_copies.take_back(db.connect(), "c2", actor=(None, "t"))
    assert "1 source passage is linked" in _load(_good(evaluation=(*NAMED, "A word more.")))["words"]


def test_the_copy_the_app_calls_older_is_never_the_source_when_another_is_held(query, monkeypatch):
    from app import technical_query_revisions as REV
    from app.technical_query_word_sources import _Papers

    papers = _Papers(lambda _d: True, "")
    monkeypatch.setattr(papers, "clause", lambda *_a: {"text": "one text"})
    monkeypatch.setattr(REV, "standings", lambda _c, _ids: {"old": REV.OLDER, "new": REV.NEWEST})
    monkeypatch.setattr(tq, "_source_supersession", lambda _c, d: "current" if d == "old" else "unknown")
    assert papers.same_in_all(("old", "new"), "4.2", set(), 3)[0] == "new"


def test_a_clause_found_by_its_number_is_a_suggestion_until_a_person_keeps_it(query):
    _contract(query)
    out = _load(_good(evaluation=NAMED))
    draft = _item(query)["drafts"][-1]
    assert "found by the clause number" in out["words"] and json.loads(draft["citations_json"])[0]["suggested"] is True
    with pytest.raises(HTTPException):
        api.decide_query(query, api.DecisionIn(decision="approve", draft_id=draft["id"]), _scope())
    assert _approve(query)["status"] == "approved"


def test_a_suggestion_stays_one_in_every_later_version_and_holds_the_approval_whatever_the_wording(query):
    _contract(query)
    tq.add_evidence(query, "c1", "TANKS", 1, 1, None, frozenset(), *ME, "u1")  # another source a person kept
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET edited_question='Is the lining of the tank painted?'")
    _load(_good(evaluation=NAMED))
    _load(_good(evaluation=("The lining stays as Schedule Z asks for it.",)))
    _load(_good(evaluation=("The lining follows clause 4.2.1, as Schedule Z asks for the tank lining to be painted only where Appendix 7 of the schedule asks for it.",)))
    _load(_good(evaluation=NAMED))
    for wording in ("Is the lining of the tank painted?", "Is another colour allowed?", None):
        with db.connect() as conn:
            conn.execute("UPDATE technical_queries SET edited_question=?", (wording,))
        draft = _item(query)["drafts"][-1]
        assert any(c.get("suggested") for c in json.loads(draft["citations_json"]))
        with pytest.raises(HTTPException) as held:
            api.decide_query(query, api.DecisionIn(decision="approve", draft_id=draft["id"]), _scope())
        assert "Keep or Do not use" in str(held.value.detail) or "not yet kept" in str(held.value.detail)
    first = json.loads(_item(query)["drafts"][0]["citations_json"])
    for later in _item(query)["drafts"][1:]:
        for c in json.loads(later["citations_json"]):
            assert c.get("suggested") or c["evidence_id"] not in {f["evidence_id"] for f in first if f.get("suggested")}


def test_a_quantity_is_never_a_clause(query):
    _contract(query, text="4.2 mm of paint is put on the tank lining where Appendix 7 asks for it\nin two coats.\n4.3 Next\nMore words.")
    said = "The tank lining has paint of 4.2 mm where Appendix 7 of Schedule Z asks for it."
    assert "No source passage" in _load(_good(evaluation=(said,)))["words"]


def test_a_quotation_found_on_the_contracts_page_becomes_its_source_and_one_that_is_not_there_holds_the_approval(query):
    _contract(query, text="Lining. " + "Other words of this page. " * 4 + CLAUSE, found=True)
    _load(_good(evaluation=(f"The contract says \u201c{CLAUSE}\u201d",)))
    assert json.loads(_item(query)["drafts"][-1]["citations_json"])[0]["exact_quote"] == CLAUSE and _approve(query)["status"] == "approved"


def test_a_false_quotation_still_holds_the_approval(query):
    _contract(query)
    _load(_good(evaluation=(NAMED[0], "It says \u201cevery tank is lined with glass\u201d.")))
    with pytest.raises(HTTPException) as no:
        _approve(query)
    assert "quote" in str(no.value.detail) and _item(query)["status"] == "awaiting_review"


def test_without_a_source_nothing_is_approved_and_the_same_file_is_linked_once_a_source_is_there(query):
    assert "No source passage" in _load(_good(evaluation=NAMED))["words"]
    with pytest.raises(HTTPException) as no:
        _approve(query)
    assert "cites no verified" in str(no.value.detail)
    _contract(query)
    assert _load(_good(evaluation=NAMED))["state"] == "loaded" and _load(_good(evaluation=NAMED))["state"] == "same"
    assert _approve(query)["status"] == "approved"


@pytest.mark.parametrize("words, open_", [
    ("Any cost or schedule impact is not confirmed by this reply.", True),
    ("Any cost or schedule impact is not confirmed by this reply and is handled separately under the CONTRACT.", True),
    ("Any cost or schedule impact is not confirmed by this reply, and no change order is accepted.", False),
    ("No cost or schedule impact is accepted.", False),
    ("Any cost or schedule impact is not accepted.", False),
])  # fmt: skip
def test_only_a_sentence_that_leaves_cost_and_time_open_needs_no_source(words, open_):
    from app.technical_query_reply_checks import split_unsourced_cost

    assert (split_unsourced_cost(words)[1] is None) is open_


def test_the_contractors_form_as_it_came_is_not_a_corrected_reply(store):  # noqa: F811
    filled = _form("CFC-00901", ("COMPANY said so earlier.",), ("CONTRACTOR shall go on.",))
    _mail(f"{PRE}CFC-00901 Tank lining", {"form.docx": filled})
    assert "as the contractor sent it" in _load(filled)["words"]


def _swap(data: bytes, old: str, new: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for n in src.namelist():
            raw = src.read(n).decode()
            dst.writestr(_at(n), raw.replace(old, new) if n == "word/document.xml" else raw)
    return out.getvalue()


@pytest.mark.parametrize("inner, says", [
    ("<w:tbl><w:tr><w:tc><w:p><w:r><w:t>1</w:t></w:r></w:p></w:tc></w:tr></w:tbl>", "a table"),
    ("<w:p><w:r><w:drawing></w:drawing></w:r></w:p>", "a picture"),
    ("<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>Unseen.</w:t></w:r></w:p>", "hidden text"),
    ("<w:p><w:r><w:rPr><w:strike/></w:rPr><w:t>Leave it out.</w:t></w:r></w:p>", "struck-out text"),
    ("<w:p><w:ins><w:r><w:t>Added.</w:t></w:r></w:ins></w:p>", "tracked changes"),
    ("<w:p><w:r><w:commentReference/></w:r></w:p>", "comments"),
    (f"<w:p><w:r><w:t>{"Not for sending until an engineer approves it. Please read."}</w:t></w:r></w:p>", "draft line"),
])  # fmt: skip
def test_what_the_page_could_not_show_or_the_approval_could_not_clean_is_refused_with_the_reason(query, inner, says):
    out = _load(_swap(_good(), _p(FIRST), _p(FIRST) + inner))
    assert out["state"] == "refused" and says in out["words"], out["words"]


def test_every_form_of_the_draft_line_leaves_the_file_wherever_it_stands_on_its_own():
    line = "DRAFT for the engineer. Not for sending until the engineer approves it. Delete this line then."
    data = _swap(_form("CFC-00901", (FIRST,), (SECOND,), top=line), _p(line), "<w:p/>" + _p(line) + _p(R.DRAFT_TOP))
    left = W._document(W.without_draft_line(data))
    assert "Not for sending" not in left and FIRST in left and "<w:p/>" in left


def test_a_draft_line_in_a_page_header_is_refused(query):
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(_good())) as src, zipfile.ZipFile(out, "w") as dst:
        for n in src.namelist():
            raw = src.read(n).decode()
            dst.writestr(_at(n), raw.replace("</w:hdr>", _p(R.DRAFT_TOP) + "</w:hdr>") if "header" in n else raw)
    assert "draft line" in _load(out.getvalue())["words"]


def test_a_raised_number_is_never_read_as_part_of_the_number_before_it():
    up = '</w:t></w:r><w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>6</w:t></w:r><w:r><w:t xml:space="preserve"> cycles.'
    assert "10\u2076 cycles." in W.read_reply(_swap(_good(), FIRST, "10" + up))


def test_a_hyphen_that_does_not_break_is_read(query):
    data = _swap(_good(), FIRST, "Tank T</w:t><w:noBreakHyphen/><w:t>9 stays.")
    assert "Tank T-9 stays." in W.read_reply(data)


def test_a_broken_file_is_refused_in_words(query):
    assert _load(_good()[:-60])["state"] == "refused"


def test_the_contractors_mail_answers_the_e_mail_that_brought_the_form(query):
    _contract(query)
    _load(_good(evaluation=NAMED))
    item = _item(query)
    item["messages"].insert(0, {"is_inbound": 1, "subject": "A package of forms", "from_address": "other@vendor.example", "attachments": []})
    form = R.build(item, lambda _d: True)["attachment_id"]
    assert R.email_people(item, form)["to"] == E.original_sender(item, form) == "sender@vendor.example"
    assert "Tank lining" in E.reply_subject(item, form) and E.caution(item, form) == E.CAUTION_OTHER_SENDER


def test_a_loaded_reply_is_corrected_in_its_file_never_typed_over_and_never_taken_for_the_local_models_work(query):
    _load(_good())
    with pytest.raises(ValueError, match="correct it in Word"):
        tq.add_draft(query, "Typed over.", [], [], "u1", *ME)
    assert len(_item(query)["drafts"]) == 1 and tq.list_queries(*ME)[0]["reply_by"] == "claude"


def test_a_check_recorded_on_a_loaded_reply_keeps_its_file(query):
    from app import technical_query_checked as CH

    _contract(query)
    _load(_good(evaluation=(*NAMED, "A change order is not accepted.")))
    draft = _item(query)["drafts"][-1]
    point = next(p for p in CH.points(draft) if p["can_check"])
    CH.check(query, draft["id"], point["n"], point["sentence"], "u1", ME, reviewer=True)
    with open(R.build(_item(query), lambda _d: True)["path"], "rb") as f:
        assert f.read() == _good(evaluation=(*NAMED, "A change order is not accepted."))
    assert _approve(query)["status"] == "approved"


def test_after_the_approval_only_the_draft_line_leaves_the_file_and_the_contractors_mail_carries_it(query):
    _contract(query)
    data = _good(evaluation=(FIRST, *NAMED))
    _load(data)
    item = _approve(query)
    made = R.build(item, lambda _d: True)
    assert made["approved"] and made["filename"] == "form.docx"
    with open(made["path"], "rb") as f:
        final = f.read()
    before, after = zipfile.ZipFile(io.BytesIO(data)), zipfile.ZipFile(io.BytesIO(final))
    xml = after.read("word/document.xml").decode()
    assert R.DRAFT_TOP not in xml and FIRST in xml and xml == before.read("word/document.xml").decode().replace(_p(R.DRAFT_TOP), "")
    assert before.read("word/header1.xml") == after.read("word/header1.xml")
    raw, info = E.build(item, made)
    mail = BytesParser(policy=policy.default).parsebytes(raw)
    assert info["to"] == "sender@vendor.example" and next(mail.iter_attachments()).get_payload(decode=True) == final


def test_a_stored_file_that_no_longer_matches_its_reply_is_never_given(query):
    _load(_good())
    with db.connect() as conn:
        conn.execute("UPDATE query_reply_files SET data=?", (_good(evaluation=("Tampered.",)),))
    with pytest.raises(ValueError, match="does not match"):
        R.build(_item(query), lambda _d: True)


def _page(query_id: str) -> dict:
    return api.query_returned_document(query_id, _Request(), None, _scope())


class _Request:
    query_params: dict = {}


def test_the_page_shows_both_e_mails_before_the_approval_and_makes_only_the_internal_one(query):
    _load(_good())
    page = _page(query)
    assert page["email_to"] == "sender@vendor.example" and page["email_subject"].startswith("Re: ") and FIRST in page["email_body"]
    assert not page["email_ready"] and page["reply_text"] is None  # the contractor's file waits for the approval
    review = page["review"]
    assert review["to"] is None and review["status"] == "Not prepared" and "internal engineering review" in review["body"]
    assert "not been approved" in review["body"] and review["attachment"] == "form-DRAFT.docx"
    raw = api.query_review_email(query, _Request(), None, _scope()).body
    mail = BytesParser(policy=policy.default).parsebytes(raw)
    assert not any(mail.get_all(h) for h in ("To", "Cc", "Bcc", "From", "Reply-To")) and b"vendor.example" not in raw
    assert next(mail.iter_attachments()).get_payload(decode=True) == _good()
    assert _page(query)["review"]["status"] == "Prepared, not sent" and _item(query)["status"] == "awaiting_review"


def test_the_internal_review_is_recorded_once_per_version_and_is_never_an_approval_or_a_sending_to_the_contractor(query):
    _load(_good())
    first = _item(query)["drafts"][-1]["id"]
    api.query_review_sent(query, api.ReviewSentIn(draft_id=first), _scope())
    with pytest.raises(HTTPException) as again:
        api.query_review_sent(query, api.ReviewSentIn(draft_id=first), _scope())
    assert again.value.status_code == 409
    item = _item(query)
    assert item["status"] == "awaiting_review" and item["sends"] == [] and item["decisions"] == [] and _page(query)["review"]["sent_at"]
    _load(_good(evaluation=("Changed words.",)))  # a new version starts its own review
    assert _page(query)["review"]["status"] == "Not prepared"
    with pytest.raises(HTTPException):
        api.query_review_sent(query, api.ReviewSentIn(draft_id=first), _scope())


def test_the_review_mail_joins_the_thread_of_the_e_mail_that_brought_the_form(query, monkeypatch):
    _load(_good())
    ids = {"m1": "<old@mail.example>"}
    item = _item(query)
    item["messages"].insert(0, {"is_inbound": 1, "subject": "An older mail", "internet_message_id": "<older@mail.example>", "attachments": []})
    item["messages"].append({"is_inbound": 1, "subject": "A later mail", "internet_message_id": "<later@mail.example>", "attachments": []})
    item["messages"][1]["internet_message_id"] = ids["m1"]
    mail = BytesParser(policy=policy.default).parsebytes(W.review_email(item, R.build(item, lambda _d: True)))
    assert mail["In-Reply-To"] == ids["m1"] and mail["References"] == ids["m1"] and "Tank lining" in mail["Subject"]


def test_a_reply_the_app_wrote_has_an_internal_review_mail_too_so_every_query_works_the_same(query):
    tq.add_draft(query, f"**Company evaluation**\n{FIRST}\n\n**Resolution / instruction**\n{SECOND}", [], [], "u1", *ME, model="claude x")
    assert _page(query)["review"]["attachment"] == "form-DRAFT.docx"
    assert BytesParser(policy=policy.default).parsebytes(api.query_review_email(query, _Request(), None, _scope()).body)["X-Unsent"] == "1"


def test_the_words_of_the_boxes_are_read_line_by_line_with_their_bold_and_bullets():
    said = W.read_reply(_good())
    assert said.splitlines()[:3] == ["**Company evaluation**", "Tank lining \u2013 not accepted.", FIRST]
    assert W.without_draft_line(_form("CFC-00901")) == _form("CFC-00901")  # no draft line: not one byte changed


def test_a_quotation_no_named_paper_holds_is_looked_for_in_every_contract_and_only_suggested(query):
    """Live, 24 Dec 2026: a letter quoted the title of a held paper it did not name; the approval said the quote has no source and offered no way to it."""
    _contract(query)
    _load(_good(evaluation=(f"The contract says \u201c{CLAUSE}\u201d",)))
    draft = _item(query)["drafts"][-1]
    cited = json.loads(draft["citations_json"])
    assert [c["document_id"] for c in cited] == ["c1"] and cited[0]["suggested"] and CLAUSE in cited[0]["exact_quote"]
    with pytest.raises(HTTPException):  # a person looks at it first
        api.decide_query(query, api.DecisionIn(decision="approve", draft_id=draft["id"]), _scope())
    assert _approve(query)["status"] == "approved"


def test_our_mail_to_the_reviewing_engineer_is_no_letter_to_the_contractor(query):
    from app import technical_query_eml as E

    _load(_good())
    sender = _item(query)["messages"][0]["from_address"]

    def ours(mid: str, body: str) -> None:
        with db.connect() as conn:
            conn.execute("INSERT INTO query_messages(id,query_id,provider,provider_message_id,from_address,to_addresses,cc_addresses,subject,body,received_at,is_inbound,created_at)"
                         " VALUES (?,?,'synthetic',?,'box@owner.example',?,'[]','Re: x',?,?,0,'x')", (mid, query, mid, json.dumps([sender]), body, tq.now()))  # fmt: skip

    ours("a", "For engineering check by the engineer. This is a test.")
    ours("b", "Dear Sir, please find our reply attached.")
    ours("c", W.REVIEW_BODY.format(name="x", stand="", file="Word file"))
    said = {m["id"]: m.get("internal_review") for m in _item(query)["messages"]}
    assert (said["a"], said["b"], said["c"]) == (False, False, True) and E.caution(_item(query)) == E.CAUTION_REVIEWER
    W.record_review(query, _item(query)["drafts"][-1]["id"], "u1", sent=True)  # recorded by the person: now the first is one too, the letter is not
    said = {m["id"]: m.get("internal_review") for m in _item(query)["messages"]}
    assert (said["a"], said["b"], said["c"]) == (True, False, True) and said.get(_item(query)["messages"][0]["id"]) is None


@pytest.mark.parametrize("under", ["From: box@owner.example\nSent: Monday\nTo: x\n\n{0}", "*From:* the box\n*Sent:* Monday\n{0}", "---------- Forwarded message ---------\n{0}", "On Mon, 3 May, the box <box@owner.example>\nwrote:\n{0}", "> {0}"])
def test_a_letter_sent_on_above_the_review_mail_is_no_review_mail(under):
    """Review of 24 Dec 2026: a letter that went to the contractor in the same conversation read as "not sent to the contractor"."""
    from datetime import UTC, datetime, timedelta

    at = datetime(2026, 1, 2, tzinfo=UTC)
    earlier = under.format(W.REVIEW_BODY.format(name="x", stand="", file="Word file"))
    recorded = [at + timedelta(minutes=5)]
    for own in ("Dear Sir, please find the approved COMPANY response for your action.", "Dear Sir, following our engineering review, please find our reply attached."):
        assert not W.is_review_mail({"body": f"{own}\n\n{earlier}", "sent_at": at.isoformat()}, recorded)
        if ">" not in under[:2]:  # an HTML mail is stored as one line
            assert not W.is_review_mail({"body": " ".join(f"{own} {earlier}".split()), "sent_at": at.isoformat()}, recorded)
    assert W.is_review_mail({"body": f"For engineering check by the engineer.\n\n{earlier}", "sent_at": at.isoformat()}, recorded)
    assert not W.is_review_mail({"body": "For engineering check by the engineer.", "sent_at": (at + timedelta(hours=1)).isoformat()}, recorded)


def test_the_same_file_loaded_again_looks_for_a_source_the_first_search_missed(query, monkeypatch):
    """Live, 24 Dec 2026: the search had learned to find a quote, and the reply that needed it could not reach it: one source was linked, so nothing was looked for."""
    from app import technical_query_word_sources as S

    _contract(query)
    file = _good(evaluation=(*NAMED, "The site keeps \u201cCars are washed weekly by the driver\u201d."))
    real = S._Papers.quoted
    monkeypatch.setattr(S._Papers, "quoted", lambda *a, **k: None)
    _load(file)
    first = json.loads(_item(query)["drafts"][-1]["citations_json"])
    assert len(first) == 1 and _load(file)["state"] == "same"  # nothing more to find: no new version
    monkeypatch.setattr(S._Papers, "quoted", real)
    assert _load(file)["state"] == "loaded" and _load(file)["state"] == "same"
    drafts = _item(query)["drafts"]
    assert len(drafts) == 2 and len(json.loads(drafts[-1]["citations_json"])) == 2 and drafts[0]["answer"] == drafts[1]["answer"]
