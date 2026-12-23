# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""The question is settled from the form's own pages before Claude answers it (read of the live queries, 23 Dec 2026). Invented forms only."""

from __future__ import annotations

import json

import pytest

from app import db
from app import technical_query_jobs as J
from app import technical_query_questions as Q
from app import technical_query_wording as W
from app.technical_queries import propose_question
from app.technical_query_auto import key

from .test_g_gmail_skipped_count import (  # noqa: F401 - fixtures used by name (temp_storage is autouse there)
    temp_storage,
    tq,
)
from .test_u16_tq_rules4_reprepare import _query

LONG = " ".join(f"word{n}" for n in range(150))
ASK = "Please confirm that the invented shed roof may stay blue."


def _p(question, filename="inv.pdf", page=1, **more):
    return {"question": question, "filename": filename, "page": page, **more}


def _c(text, filename="inv.pdf", page=1):
    return {"filename": filename, "page": page, "text": text}


def test_a_cut_request_is_read_whole_again_from_its_page():
    page = f"Invented form\n\n{LONG}\n{ASK}\n\nAnother paragraph."
    cut = " ".join(LONG.split()[:120]) + Q.ITEM_CUT
    [one] = W.settled([_p(cut)], [_c(page)])
    assert one["question"] == f"{LONG} {ASK}"
    # not found on its page: left as it was, still saying that it was cut
    [same] = W.settled([_p("other words" + Q.ITEM_CUT)], [_c(page)])
    assert same["question"].endswith(Q.ITEM_CUT)


def test_reading_a_request_whole_stops_at_the_foot_and_at_the_next_request():
    second = "Confirm that the invented door of the shed opens to the outside."
    body = f"{LONG}\n{ASK}"
    cut = " ".join(LONG.split()[:120]) + Q.ITEM_CUT
    page = f"Invented form\n\n{body}\n2. {second}\nPrepared Revised\nInvented Name Other Name"
    kept = W.settled([_p(cut), _p(second)], [_c(page)])
    assert [k["question"] for k in kept] == [f"{LONG} {ASK}", second]
    # the next number of the form is not a request found before: it stays in the text, nothing is lost; the foot does not come in
    [one] = W.settled([_p(cut)], [_c(page)])
    assert one["question"] == f"{LONG} {ASK} 2. {second}"
    assert "Prepared" not in Q.form_question([_c(f"Invented form\nInvented\nInvented\n\nQuestion\n{body}\nPrepared Revised\nInvented Name")])
    for sentence in ("approved by COMPANY before the start", "Response time 5 s", "The door is approved", "Approved vendor list", "checked against the drawing",
                     "COMPANY evaluation of the earlier query still holds"):  # fmt: skip
        assert not Q.foot(sentence)
    for line in ("Prepared  Revised", "Approved by:", "| Prepared | Checked | Approved |", "COMPANY RESPONSE", "Company evaluation:", "COMPANY EVALUATION OF THE INVENTED POINT"):
        assert Q.foot(line)
    wrapped = "Please confirm whether the invented roof shall be\nreviewed and approved.\nPlease also confirm the invented door is red."
    assert Q.form_question([_c(f"Invented form\nInvented\nInvented\n\nQuestion\n{wrapped}")]) == " ".join(wrapped.split())
    # with no full stop before it, COMPANY's own box still ends the question: its answer is never read as the contractor's words
    asked = Q.form_question([_c("Invented form\nInvented\nInvented\n\nQuestion\nPlease confirm the invented roof is blue\nCOMPANY RESPONSE\nInvented answer.")])
    assert asked == "Please confirm the invented roof is blue"


def test_a_request_over_two_pages_is_read_without_the_page_head():
    cut = " ".join(LONG.split()[:120]) + Q.ITEM_CUT
    head = "INV-CODE\nInvented envelope\nPage {0} of 2\n"
    first, rest = " ".join(LONG.split()[:130]), " ".join(LONG.split()[130:])
    context = [_c(f"{head.format(1)}Invented form\n\n{first}"), _c(f"{head.format(2)}{rest} {ASK}", page=2)]
    assert W.settled([_p(cut)], context)[0]["question"] == f"{LONG} {ASK}"


def test_reading_a_request_whole_never_ends_in_the_middle_of_a_sentence():
    cut = " ".join(LONG.split()[:120]) + Q.ITEM_CUT
    other = "The invented vessel is painted blue before the test."
    for rest in ("Confirm also whether the\nCOMPANY evaluation of the earlier query still holds\nor only for the north shed.",
                 "Confirm the values of these:\nResponse time 5 s\nNoise limit 80 dB\nNot for the north shed.",
                 "Confirm that\nthe invented vessel is painted blue before the test\nonly when it is empty."):  # fmt: skip
        got = W.settled([_p(cut), _p(other)], [_c(f"{LONG}\n{rest}")])[0]["question"]
        assert got.endswith(Q.ITEM_CUT) or got.endswith(" ".join(rest.split()))


def test_the_values_of_a_list_over_two_pages_are_no_page_heads():
    cut = " ".join(LONG.split()[:120]) + Q.ITEM_CUT
    context = [_c(f"Page 1 of 2\n{LONG}\nSize 50 mm: 100 N\nSize 80 mm: 200 N"), _c("Page 2 of 2\nSize 100 mm: 300 N\nand only when empty.", page=2)]
    got = W.settled([_p(cut)], context)[0]["question"]
    assert got.endswith("Size 50 mm: 100 N Size 80 mm: 200 N Size 100 mm: 300 N and only when empty.")


PROSE = ("Invented form\nInvented\nInvented\n\nQuestion\nThe invented yard has two sheds and the invented pond stands beside them.\n\n"
         "1. Please confirm whether the invented shed is painted green.\n2. Please confirm whether the invented gate is open at night.\n\n"
         "The invented standard says \u201cthe pump data shall be given and please confirm it in writing\u201d. The vendor will confirm the invented dose later. "
         "Note 1 of the invented drawing means that all details come later.\n\n"
         "In addition, CONTRACTOR kindly requests the invented drainage calculation of the lower pond before work starts.\n\n")
LISTED = [{"question": "1. Please confirm whether the invented shed is painted green.", "filename": "f.pdf", "page": 1},
          {"question": "2. Please confirm whether the invented gate is open at night.", "filename": "f.pdf", "page": 1}]


def test_a_request_in_prose_beside_the_list_is_added_and_no_other_text_of_the_form():
    got = [p["question"] for p in W.settled(LISTED, [_c(PROSE)])]
    assert got[:2] == [p["question"] for p in LISTED] and got[2:] == ["In addition, CONTRACTOR kindly requests the invented drainage calculation of the lower pond before work starts."]
    assert len(W.settled(LISTED, [_c(PROSE.split("In addition")[0] + "In addition, CONTRACTOR kindly requests COMPANY to clarify the invented matters of the lower pond as following: 1.")])) == 2
    assert W.settled([], [_c(PROSE)]) == [] == W.unread({}, [])


@pytest.mark.parametrize("box", [
    "Prepared by: Invented One Checked by: Invented Two", "Date: 1/2/26 Prepared by: Invented One. Please confirm with Invented One the invented place of the visit.",
    "Company Evaluation and Resolution\n{a}", "COMPANY Response: {a}", "3.0 Company Evaluation and Resolution\n{a}", "Response by Company:\n{a}", "ANSWER BY COMPANY\n{a}",
    "Company Technical Response\n{a}", "Engineering Response:\n{a}", "Company Remarks\n{a}", "Final Resolution\n{a}", "Clarification by Company\n{a}", "Response to Query\n{a}", "Company Clarifications:\n{a}", "Reply to Contractor Query\n{a}", "Status: Approved\n{a}", "For Company use only\n{a}", "Resolution:\n{a}", "Decision\n{a}", "Section 3: Company Response\n{a}",
    "Company Evaluation | {a}", "Please return this form signed and please confirm receipt to the invented document centre."])  # fmt: skip
def test_company_s_part_of_the_form_and_its_sign_off_never_enter_the_question(box):
    answer = "Agreed. Please provide the invented hinge record of the second barn to COMPANY before it is closed."
    got = W.settled(LISTED, [_c(PROSE.split("In addition")[0] + "\n" + box.format(a=answer))])
    assert len(got) == 2, got[2:]


def test_a_list_of_one_tag_or_size_a_line_goes_on_over_the_page():
    cut = " ".join(LONG.split()[:120]) + Q.ITEM_CUT
    for a, b, c, d in (("P-101", "P-102", "P-103", "P-104"), ("50mm", "80mm", "100mm", "150mm"), ("1/2", "3/4", "1/4", "3/8")):
        context = [_c(f"INV-CODE\nPage 1 of 2\n{LONG}\n{a}\n{b}"), _c(f"INV-CODE\nPage 2 of 2\n{c}\n{d}\nonly when empty.", page=2)]
        assert W.settled([_p(cut)], context)[0]["question"].endswith(f"{a} {b} {c} {d} only when empty.")


def test_a_form_attached_twice_lists_each_request_once_and_loses_none():
    first = "Confirm that the invented wall height of 3 m is right for the shed at the north gate."
    second = "Confirm that the invented door of the shed at the north gate opens to the outside only."
    row = f"| Date: | 1/1/26 | Attachments: | N/A | QUESTION | {first} {second} |"
    kept = W.settled([_p(first), _p(second), _p(row, "inv.docx")], [])
    assert [k["question"] for k in kept] == [first, second]
    # a copy that says something of its own stays: another number, a limiting word, a further request
    for changed in (first.replace("3 m", "4 m"), first.replace("is right", "is not right"), first.replace("wall height", "height")):
        assert len(W.settled([_p(first), _p(second), _p(changed, "inv.docx")], [])) == 3
    # the longer of two keeps its place, the part of it that stood alone goes
    longer = f"{first} Say also which paint is to be used there."
    assert [k["question"] for k in W.settled([_p(first), _p(second), _p(longer, "inv.docx")], [])] == [second, longer]


def test_a_request_the_other_one_limits_or_turns_round_is_never_left_out():
    plate = "se a 5 mm plate for the invented shed roof in the whole north gate area."
    valves = "Contractor to provide flanged valves for all lines of the invented cooling water system"
    for a, b in ((f"U{plate}", f"Do not u{plate}"), (f"{valves}.", f"{valves} only where the size exceeds 10 inch.")):
        for pair in ([a, b], [b, a]):
            assert [k["question"] for k in W.settled([_p(pair[0]), _p(pair[1], "inv.docx")], [])] == pair


def test_a_table_row_that_would_lose_a_sentence_stays_whole():
    for row in (
        "| Background | We propose the invented blue paint for the shed roof plates | Question | Please confirm this is acceptable to COMPANY |",
        f"| Question | {ASK} | Response | | Contractor proposal | Keep the invented roof blue as it is today |",
        "| Background | Blue paint | Question | Please confirm the above is acceptable |",
        f"| Question | {ASK} | Response | | Contractor's proposed solution | Use paint 316 instead |",
        f"| Proposed solution | Use paint 316 | Question | {ASK} | Answer |",
        f"| Equipment tag | INV-101A | Question | {ASK} | Answer |",
    ):
        assert W.settled([_p(row)], [])[0]["question"] == row
    two = f"| Question | {ASK} | Answer | | 2 | Question | Confirm the invented door is red. | Answer | |"
    assert W.settled([_p(two)], [])[0]["question"] == f"{ASK} Confirm the invented door is red."


def test_making_the_wording_again_drops_no_stored_request(temp_storage, tq):
    qid = _query(73)
    over_two = "Please confirm that the invented foundation shall be designed for the dynamic load of the shed."
    head, tail = over_two[:60].rsplit(" ", 1)[0], over_two[len(over_two[:60].rsplit(" ", 1)[0]) + 1 :]
    lost = "Invented words that stand on no page of the form" + Q.ITEM_CUT
    with db.connect() as conn:
        _stored(conn, qid, [_p(over_two), _p(lost), _p(ASK)], [_c(f"Invented form\n{head}"), _c(f"{tail}\n{ASK}", page=2)], "old")
        asked = J.composed_question(conn, qid)
    assert over_two in asked and lost in asked and ASK in asked


def test_a_table_row_gives_its_question_cell_only():
    row = f"| Date: 1/1/26 | | Department: | 100 | | Attachments Including Code and Revision: | N/A | QUESTION | {ASK} | ANSWER | | Approved by | Invented Name |"
    [one] = W.settled([_p(row)], [])
    assert one["question"] == ASK
    plain = "Item | Size | Colour | Invented roof blue"
    assert W.settled([_p(plain)], [])[0]["question"] == plain


def test_the_lines_of_one_list_stay_with_their_request():
    found = [_p("Please send the data for the invented point:", lead=True), _p("- Drawing of the shed"), _p("- List of the doors"), _p(ASK)]
    asked = propose_question("", W.settled(found, []), "Invented shed")
    assert "1. Please send the data for the invented point:\n   - Drawing of the shed\n   - List of the doors\n2. " + ASK in asked
    from app.technical_query_items import items_of

    assert "List of the doors" in " ".join(items_of(asked))


def _stored(conn, qid, proposals, context, shown, **more):
    conn.execute("UPDATE technical_queries SET extracted_question=NULL, attachment_context=?, proposed_questions=?, proposed_question=?, "
                 "evidence_question=?, title_short='Invented', subject='Invented', confirmed_question=? WHERE id=?",
                 (json.dumps(context), json.dumps(proposals), shown, shown, more.get("confirmed"), qid))  # fmt: skip


def test_renew_stores_the_whole_wording_and_never_a_persons(temp_storage, tq):
    mine, theirs = _query(71), _query(72)
    cut = " ".join(LONG.split()[:120]) + Q.ITEM_CUT
    context, shown = [_c(f"{LONG}\n{ASK}")], "1. " + cut
    with db.connect() as conn:
        _stored(conn, mine, [_p(cut)], context, shown)
        _stored(conn, theirs, [_p(cut)], context, shown, confirmed="Invented words of the engineer?")
        # before: a cut request stood on no page and was lost when the wording was made again
        assert ASK in J.composed_question(conn, mine)
    with db.connect() as conn:
        conn.execute("PRAGMA foreign_keys=OFF")  # the source's document is not needed here
        conn.execute("INSERT INTO query_evidence(id,query_id,document_id,exact_quote,quote_hash,evidence_state,supersession_state,created_at,found_for) "
                     "VALUES ('e1',?,'d1','invented','h','proposed','current','x',?)", (mine, key(shown)))  # fmt: skip
    assert W.renew(mine) and not W.renew(mine) and not W.renew(theirs)
    with db.connect() as conn:
        now = conn.execute("SELECT proposed_question, evidence_question FROM technical_queries WHERE id=?", (mine,)).fetchone()
        assert ASK in now[0] and "email files" not in now[0] and now[1] == now[0]
        assert conn.execute("SELECT found_for FROM query_evidence WHERE id='e1'").fetchone()[0] == key(now[0])
        assert conn.execute("SELECT proposed_question FROM technical_queries WHERE id=?", (theirs,)).fetchone()[0] == shown


def test_the_press_settles_the_wording_before_the_reply_is_written():
    import inspect

    from app.api import technical_queries as api

    text = inspect.getsource(api.generate_query_draft)
    assert 0 < text.index("technical_query_wording.renew(query_id)") < text.index("investigate_for_draft(")


def test_what_the_clause_check_found_itself_needs_no_source_and_all_else_keeps_its_label():
    from app import technical_query_clause_exists as E

    found = [{"clause": "9.7.2", "part": "Schedule K", "state": "not_found"}, {"clause": "4.1", "part": "Schedule K", "state": "found"}]
    label = "(clause not checked) (no source given for this - to be checked)"
    assert E.proven_absent(f"Sub-clause 9.7.2 of Schedule K is not found {label}. The lid is red [S5] [S5].", found) == "Sub-clause 9.7.2 of Schedule K is not found. The lid is red [S5]."
    for kept in (f"Sub-clause 9.7.2 of Schedule M is not found {label}.", f"Sub-clause 4.1 of Schedule K is not found {label}.",
                 f"Sub-clause 9.7.2 of Schedule K is not found and the lid is 40 mm wide {label}.", f"Sub-clause 9.7.2 of Schedule K governs {label}.",
                 f"As sub-clause 9.7.2 is not found in Schedule K, COMPANY accepts the black lid {label}.", f"Sub-clause 9.7.2 of Schedule K is not found and CONTRACTOR shall pay all costs {label}.",
                 f"Sub-clause 9.7.2 of Schedule K requires zinc and the lid is not included {label}.", f"Clause 9.7.2 is not found in Schedule KA {label}.",
                 f"Clause 9.7.2 is not found in Schedule K Attachment B {label}."):  # fmt: skip
        assert E.proven_absent(kept, found) == kept
    assert E.proven_absent(f"1. Clause 9.7.2 is not found in Schedule K in the contract documents held {label}.", found) == "1. Clause 9.7.2 is not found in Schedule K in the contract documents held."
    from app.answer import QUERY_POSITION_LABEL as P
    from app.technical_query_unsupported import POSITION_LABEL as C

    gone = "Clause 9.7.2 of Schedule K cited by the contractor was not found in the contract documents held"
    assert E.proven_absent(f"{gone} (Schedule K) {label}.", found) == f"{gone} (Schedule K)."
    assert E.proven_absent(f"The lid is accepted. {C} {gone} {P}.", found) == f"The lid is accepted. {C} {gone}."
    assert E.proven_absent(f"- Wording before the letter was shortened: {gone} {label}.", found) == f"- Wording before the letter was shortened: {gone}."
    assert E.proven_absent(f"Clause 9.7.2 is not found in the contract documents held (Schedule K) {label}.", found) == "Clause 9.7.2 is not found in the contract documents held (Schedule K)."
    for kept in (f"{gone} (Schedule M) {label}.", f"The lid is accepted {P}.", f"{gone}, so the lid is accepted {P}."):
        assert E.proven_absent(kept, found) == kept
    text = "**Head**\n- One.  Two spaces stay\n\n1. Sr. No. 89 of the invented record [S1]."
    assert E.proven_absent(text, []) == text


def test_a_list_numbered_inside_its_clause_is_an_order_of_precedence():
    from app import contract_checks as C

    page = [(4, "11.1 Order of Precedence\n11.1.1 Form of Agreement\n11.1.2 Schedule K, with its attachments\n11.1.3 Schedule M\n11.2 Notices\nInvented.")]
    assert C.precedence_list(page) == [(2, ("schedule", "K"), 4), (3, ("schedule", "M"), 4)]
    clause = [(4, "11.1 The order of precedence is kept.\n11.1.1 The contractor shall read the whole invented text of the contract together with every part named in Schedule K.\n11.1.2 Invented.")]
    assert C.precedence_list(clause) == []
    for other in ("10.5 The Agreement takes precedence over any purchase order.\n11.1 Schedule B sets out the prices.\n11.2 Schedule C sets out the time.\n11.3 Schedule A describes the work.",
                  "3.4 Precedence\n4.1 Schedule B\n4.2 Schedule A", "4.2 The stricter requirement takes precedence.\n4.3.1 Schedule B form\n4.3.2 Schedule A form"):
        assert C.precedence_list([(4, other)]) == []


@pytest.mark.parametrize("line", [
    "CONTRACTOR would like to look into the invented red route with COMPANY.",
    "CONTRACTOR seeks COMPANY's concurrence with the invented new class of the lid.",
    "The concurrence of COMPANY with the invented new class is sought.",
])
def test_a_wish_to_settle_it_with_company_is_a_request(line):
    text = "Invented works\nInvented form\nInvented lid\nRef ZQ\nA\nB\nC\nD\nQuestion\n1. Please confirm the invented blue width of the tank.\n\n" + line
    got = [p["question"] for p in W.settled([_p("1. Please confirm the invented blue width of the tank.")], [_c(text)])]
    assert len(got) == 2 and line in got[1]


@pytest.mark.parametrize("line", [
    "CONTRACTOR would like to inform that the red lid was already agreed with COMPANY in May.",
    "CONTRACTOR wishes to fit the red lid that complies with COMPANY standard ZQ-7 for tanks.",
    "Written approval from COMPANY was received on 1 May and no further invented red lids are requested.",
    "The approval of COMPANY for every invented red lid is required under clause 9.9 of the invented scope.",
    "If the CONTRACTOR wishes to change the green lid, it shall agree the change with COMPANY in advance.",
    "Where CONTRACTOR seeks COMPANY approval for a green lid, it shall submit form ZQ in advance.",
    "CONTRACTOR wishes to state that the green lid is in line with COMPANY rules for tanks.",
    "As per clause 9.9, CONTRACTOR requires COMPANY approval before any invented red lid is opened.",
])
def test_a_fact_about_company_is_no_request(line):
    text = "Invented works\nInvented form\nInvented lid\nRef ZQ\nA\nB\nC\nD\nQuestion\n1. Please confirm the invented blue width of the tank.\n\n" + line
    assert len(W.settled([_p("1. Please confirm the invented blue width of the tank.")], [_c(text)])) == 1


@pytest.mark.parametrize("line", [
    "The invented red lid was already approved in May, please confirm that the green lid may follow it.",
    "COMPANY is requested to confirm whether the already approved red lid may also be used for the green vessel.",
    "The red lid drawing was received on 3 May and COMPANY is requested to confirm the green rating.",
    "CONTRACTOR hereby requests acceptance of the green lid, as the same lid was already approved for the red vessel.",
])
def test_a_request_that_also_tells_something_stays_a_request(line):
    text = "Invented works\nInvented form\nInvented lid\nRef ZQ\nA\nB\nC\nD\nQuestion\n1. Please confirm the invented blue width of the tank.\n\n" + line
    assert len(W.settled([_p("1. Please confirm the invented blue width of the tank.")], [_c(text)])) == 2


def test_the_forms_title_line_is_no_request():
    ask, title = "Please confirm the invented blue width of the tank.", "Subject: Invented tank lid Contract No. ZQ-1 Invented works lid_REV01"
    page = _c("\n".join([title, ask]))
    assert [p["question"] for p in W.settled([_p(title), _p(ask)], [page])] == [ask]
    assert W.settled([_p(title)], [_c(title)])[0]["question"] == title


@pytest.mark.parametrize("line", [
    "Subject: Missing design data for the invented lid, Contract No. ZQ-1",
    "Subject: Invented tank lid Contract No. ZQ-1\n   - red height of the lid",
    "Subject: Invented lid. COMPANY to decide which height of Contract No. ZQ-1 applies.",
    "Subject: May the lid of Contract No. ZQ-1 be red?",
    "Subject: Invented lid of the red tank",
])
def test_a_subject_line_that_asks_or_holds_a_list_stays(line):
    ask = "Please confirm the invented blue width of the tank."
    assert len(W.settled([_p(line), _p(ask)], [_c("\n".join([line, ask]))])) == 2


@pytest.mark.parametrize("line", [
    "CONTRACTOR would like to confirm that the red lid was agreed with COMPANY in the May meeting.",
    "CONTRACTOR would like to thank COMPANY for the invented red lid meeting held with COMPANY in May.",
])
def test_a_thing_told_is_no_request(line):
    ask = "1. Please confirm the invented blue width of the tank."
    text = "Invented works\nInvented form\nInvented lid\nRef ZQ\nA\nB\nC\nD\nQuestion\n" + ask + "\n\n" + line
    assert len(W.settled([_p(ask)], [_c(text)])) == 1


def test_a_plain_fact_stands_with_the_request_and_no_word_is_lost():
    ask, fact = "CONTRACTOR kindly requests COMPANY clarification on the red lid rule of the tank.", "However, for the blue lid this is not indicated on its sheet."
    got = W.settled([_p(ask), _p(fact)], [_c("\n".join([fact, ask]))])
    assert len(got) == 1 and ask in got[0]["question"] and fact in got[0]["question"]
    for own in ("However, COMPANY to state the width of the blue lid.", "However, which sheet holds the blue lid?", "However, the blue lid should be left out."):
        assert len(W.settled([_p(ask), _p(own)], [_c("\n".join([own, ask]))])) == 2
    assert [p["question"] for p in W.settled([_p(fact)], [_c(fact)])] == [fact]


def test_a_fact_joins_the_request_before_it_and_a_point_of_its_own_stays():
    lid, paint = "1. Please confirm the height of the red lid.", "2. Please confirm the paint colour of the outer fence."
    fact = "However, the blue lid sheet does not show this height."
    got = [p["question"] for p in W.settled([_p(lid), _p(fact), _p(paint)], [_c("\n".join([lid, fact, paint]))])]
    assert len(got) == 2 and fact in got[0]
    for own in ("However, clarification is required on the blue lid width.", "However, approval is sought for a wooden lid.", "However, it is unclear what width applies to the blue lid.",
                "However, CONTRACTOR intends to use a wooden lid instead.", "However, CONTRACTOR recommends a wooden lid for the inner tank.",
                "However, may we use a wooden lid for the inner tank.", "However, guidance on the wooden lid of the inner tank is awaited.",
                "However, the lid sheet conflicts with the tank list.", "However, a wooden lid suits the inner tank."):  # fmt: skip
        assert len(W.settled([_p(lid), _p(own), _p(paint)], [_c("\n".join([lid, own, paint]))])) == 3


@pytest.mark.parametrize("line", [
    "CONTRACTOR would like to proceed with welded red lids for the outer basin and we seek COMPANY approval.",
    "CONTRACTOR would like to refer to the red lid sheet and agree its height with COMPANY.",
])
def test_a_wish_that_goes_on_to_ask_stays_a_request(line):
    ask = "1. Please confirm the invented blue width of the tank."
    text = "Invented works\nInvented form\nInvented lid\nRef ZQ\nA\nB\nC\nD\nQuestion\n" + ask + "\n\n" + line
    assert len(W.settled([_p(ask)], [_c(text)])) == 2


def test_a_clause_proven_absent_from_the_named_part_needs_no_boundary_label():
    from app import technical_query_clause_exists as E

    found = [{"clause": "9.7.2", "part": "Schedule K", "state": "not_found", "revision": "8"}]
    for said in ("Schedule K sub-clause 9.7.2, cited in the CFC, is not in Schedule K Rev 08", "Sub-clause 9.7.2, cited in the TQ, is not found in Schedule K",
                 "Schedule K clause 9.7.2 is not in the contract documents held", "Schedule K sub-clause 9.7.2, as cited by CONTRACTOR, is not found in Schedule K Rev. 8"):  # fmt: skip
        assert E.proven_absent(f"{said} [S4] {E.BOUNDARY_LABEL}.", found) == f"{said} [S4]."
    for kept in ("Schedule K sub-clause 9.7.2, cited in the CFC, is not in Schedule K Rev 07", "Schedule M sub-clause 9.7.2 is not in Schedule M", "Sub-clause 9.7.2 does not exist in Schedule K",
                 "Schedule K sub-clause 9.7.2, cited in the CFC, is not in Schedule K and the lid is accepted", "Schedule K sub-clause 9.7.3 is not in Schedule K"):  # fmt: skip
        assert E.proven_absent(f"{kept} {E.BOUNDARY_LABEL}.", found) == f"{kept} {E.BOUNDARY_LABEL}."


def test_a_heading_left_open_may_name_the_querys_own_figures():
    from app.answer_structure import left_open

    head, asked = "Lid and tube of 316/316L \u2013 not yet confirmed.", "The lid and the tube of 316/316L in 12 mm."
    assert left_open(head, asked) and not left_open(head) and not left_open(head, "The lid of 304.")
    for says in ("Lid limit of 12 mm \u2013 not yet confirmed.", "Lid is accepted and tube \u2013 not yet confirmed.", "Lid of 14 mm \u2013 not yet confirmed."):
        assert not left_open(says, asked)


def test_the_contractors_names_are_read_from_the_attached_form_too():
    from app import answer as A

    said = "Package 2B is not in the invented record."
    assert "2B" in A._without_item_names(said, "Short mail.")
    with A.query_material("The form of Package2B and Package 2C.", ()):
        assert "2B" not in A._without_item_names(said, "Short mail.")
        assert "2D" in A._without_item_names(said.replace("2B", "2D"), "Short mail.")


def test_which_standard_governs_is_put_back_in_the_short_letter():
    from app import technical_query_second_look as S

    first = {"evaluation": ["The lid rule of SAES-X-001 prevails.", "For the inner tank SAES-X-002 governs."], "resolution": ["Fit the lid."]}
    assert S.must_stay("", first, {"evaluation": ["The lid rule of SAES-X-001 prevails."], "resolution": ["Fit the lid."]}) == ["For the inner tank SAES-X-002 governs."]
    assert S.must_stay("", first, first) == []


def test_a_form_that_timed_out_once_is_drawn_again(monkeypatch, tmp_path):
    from app import technical_query_return as R

    path, calls = tmp_path / "x.pdf", []
    path.write_bytes(b"invented")

    def pages(_data):
        calls.append(1)
        if len(calls) == 1:
            raise R.FormError(R.PDF_NOT_SAFE)
        return ["data:image/png;base64,AA"], 1

    monkeypatch.setattr(R, "_pdf_pages", pages)
    assert R._view({"path": str(path)})["pages"] and len(calls) == 2


def test_a_heading_of_the_form_is_no_request_and_every_real_one_stays():
    from app import technical_query_wording as W

    rows = [{"question": q, "filename": "a.pdf", "page": 1} for q in ("Confirm the lid width of 40 mm.", "Contractor's Proposed Solution:", "3. Description of Conflict", "Lid material", "Attachments")]
    assert [p["question"] for p in W.settled(rows, [])] == ["Confirm the lid width of 40 mm.", "Lid material"]
    assert W.settled([{"question": "Technical Query"}], [])  # never the last one
    for said in ("Clarification on Drawing 4521.", "Clarification requested on drawings 4521 and 4522", "Request for information on drawing 4521-07", "Contractor requests clarification on document 4521", "Request to issue drawing 4521",
                 "Request for supporting documents", "Company to issue the drawings", "Contractor requests the reference documents", "Reference drawing 12"):  # fmt: skip
        assert not W._form_heading(said), said


def test_every_request_is_kept_over_a_page_break_and_right_under_a_numbered_one():
    """23 Dec 2026: of five requests one was joined with the page's foot, one with the unnumbered question under it, and the clean copies went."""
    from app import technical_query_questions as Q

    top, foot = "Shed Lid Works\nForm LID-Q\nNorth yard", "Shed Lid Works Ltd\nPage {} of 2"
    one = "CLARIFICATION REQUEST\n1. Can the invented lid of the north shed be made of\n"
    two = "\n".join(["painted steel instead of plain steel?", "2. Shall the lid height be increased by the invented 40 mm?", "Which of the two invented lid lists is to be followed?",
                     "3. Shall the lid height be decreased by the invented 40 mm?", "4. Is the lid standard 12-LIDS-", "005 to be followed for the south shed?"])  # fmt: skip
    pages = [{"filename": "f.pdf", "page": n, "text": f"{top}\n{t}\n{foot.format(n)}"} for n, t in ((1, one), (2, two))]
    asked = ["Can the invented lid of the north shed be made of painted steel instead of plain steel?", "Shall the lid height be increased by the invented 40 mm?",
             "Which of the two invented lid lists is to be followed?", "Shall the lid height be decreased by the invented 40 mm?", "Is the lid standard 12-LIDS-005 to be followed for the south shed?"]
    found = Q.section_requests(pages)
    assert [r["question"] for r in found] == asked
    listed = [{"question": q, "filename": "f.pdf", "page": 2} for q in asked]
    assert [r["question"] for r in W.settled(Q.fold([*listed, *(r for r in found if not any(Q._unit_key(r["question"]) == Q._unit_key(q) for q in asked))]), pages)] == asked
    assert not Q._near(Q._tokens(asked[1]), Q._tokens(asked[3]))
    assert Q._unit_key("Is the lid standard 12-LIDS-\n005 held?") == Q._unit_key("Is the lid standard 12-LIDS-005 held?")
    goes_on = Q.section_requests([{"filename": "f.pdf", "page": 1, "text": "Head\nForm\nYard\nCLARIFICATION REQUEST\n1. Is the red lid allowed?\nIf not, which lid is to be used?\n2. Is the bolt list of the shed held?"}])
    assert len(goes_on) == 2
    same = "Which of the two sheets shall be followed?"
    red, blue = "The red lid is 5 mm on one sheet and 6 mm on the other.", "The blue lid is 7 mm on one sheet and 8 mm on the other."
    for a, b in (("1. ", "2. "), ("", "")):
        got = Q.section_requests([{"filename": "f.pdf", "page": 1, "text": f"Head\nForm\nYard\nCLARIFICATION REQUEST\n{a}{red}\n{same}"}, {"filename": "f.pdf", "page": 2, "text": f"\n{b}{blue}\n{same}"}])
        assert " ".join(r["question"] for r in got).count(same) == 2
    listed = "Head\nForm\nYard\nCLARIFICATION REQUEST\nKindly answer the items as follows-\n1. Is the red lid allowed here?\n2. Is the bolt right, by sheet LID-\n3. Is the blue lid allowed here?"
    assert len(Q.section_requests([{"filename": "f.pdf", "page": 1, "text": listed}])) == 3


def test_every_asking_paragraph_is_a_request_whole_with_what_it_points_at():
    """24 Dec 2026, 132 stored forms: requests with other asking words were not seen, a list under a colon was lost, and a page's end cut a sentence. Invented words."""
    from app import technical_query_questions as Q

    said = lambda *blocks: [r["question"] for r in Q.section_requests([{"filename": "f.pdf", "page": 1, "text": "Form 1\nShed Works\nOne\n\nQuestion\n" + "\n\n".join(blocks)}])]  # noqa: E731
    assert said("The shed has two lids today.", "Contractor requests approval to use the red lid.") == ["Contractor requests approval to use the red lid."]
    assert said("The red lid is the only one that fits the shed.", "Owner to confirm.") == ["The red lid is the only one that fits the shed. Owner to confirm."]
    assert said("Please send the following papers:", "Lid list", "Shed drawing", "Prepared Revised", "Owner to extend the date of the lid list by two weeks.") == [
        "Please send the following papers: Lid list Shed drawing", "Owner to extend the date of the lid list by two weeks."]  # fmt: skip
    assert said("For this reason the contractor kindly asks", "to use the red lid on both sheds.") == ["For this reason the contractor kindly asks to use the red lid on both sheds."]
    assert said("The lid weight is to be confirmed by the vendor of the lid.") == []
    assert said("1. The lid is red.\n2. The shed is blue.", "Contractor asks to keep both colours of the lid.")[-1] == "Contractor asks to keep both colours of the lid."


def test_a_section_title_printed_on_both_sides_of_a_page_break_still_opens_its_section():
    from app import technical_query_questions as Q

    pages = ["TECHNICAL QUERY\nQuery No: 1\nSubject: lids\nProject: blue\nReference: none\nQuestion", "Question\nThe box has a steel lid.\nCan the lid be blue?\nQuery Closed: Yes / No"]
    head = "Blue shed\nTechnical Query\n9\nBackground of the matter:\nThe lid is old.\nThe pump is new.\nThe seal is worn.\nThe cap is blue.\nClarification Required:"
    for one, two in (pages, *((f"{head}{foot}\nPage 1 of 2", "Blue shed\nTechnical Query\n9\nClarification Required:\nThe box has a steel lid.\nCan the lid be blue?\nCOMPANY Response:\nPage 2 of 2") for foot in ("", "\nForm 12 rev 0"))):
        got = Q.section_requests([{"filename": "f.pdf", "page": n, "text": t} for n, t in enumerate((one, two), 1)])
        assert [r["question"] for r in got] and "Can the lid be blue?" in got[-1]["question"]
    for title in ("Response:", "Reply:", "Proposed Solution:"):  # the title that ends the section too: the answer under it is no part of the request
        pages = [f"Blue Shed Works\nTechnical Query\nQuery No: 9\nSubject: lid\nQuestion:\nThe lid drawing gives no colour.\nCan the lid be blue here?\n{title}\nPage 1 of 2",
                 f"Blue Shed Works\nTechnical Query\n{title}\nThe lid shall be red as shown on the shed drawing.\nName Position Signature\nPage 2 of 2"]
        got = Q.section_requests([{"filename": "f.pdf", "page": n, "text": t} for n, t in enumerate(pages, 1)])
        assert [r["question"] for r in got] == ["The lid drawing gives no colour. Can the lid be blue here?"], title


@pytest.mark.parametrize("title", ["Response:", "Proposed Solution:", "Answer"])
def test_a_form_that_prints_its_titles_on_every_page_keeps_the_requests_of_every_page(title):
    from app import technical_query_questions as Q

    def said(one, two):
        head = "Blue Shed Works\nTechnical Query\n"
        pages = (f"{head}Query No: 9\nSubject: lid\nQuestion:\n{one}\nPage 1 of 2", f"{head}{two}\nPage 2 of 2")
        return [r["question"] for r in Q.section_requests([{"filename": "f.pdf", "page": n, "text": t} for n, t in enumerate(pages, 1)])]

    lid, hinge = "Can the lid be blue here instead of red?", "Please confirm the hinge is made of steel."
    for a, b in (("\nThe lid stays red.", "\nSteel it is."), ("\nRed", "\nSteel"), ("", "")):
        assert said(f"{lid}\n{title}{a}", f"Query No: 9\nSubject: lid\nQuestion:\n{hinge}\n{title}{b}") == [lid, hinge]
    assert len(said(f"1. {lid}\n2. Please confirm the hinge size here.\n{title}", f"3. {hinge}\n4. Please confirm the lock is made of brass.\n{title}")) == 4
    for gap in ("", "\n", "\n- 1 -"):
        got = said(f"{lid}{gap}", f"Query No: 9\n1. {hinge}\n2. Please confirm the lock size for the shed.\n{title}")
        assert len(got) == 3 and any(lid in r for r in got), got
    for company in ("COMPANY Response:", "Response by COMPANY:", "Company Comments:", "COMPANY Response: Steel."):
        assert said(f"{lid}\n{company}\nThe lid stays red.", "The lid list is attached here for the shed.") == [lid]
    quoted = "Another query was closed with this answer.\nCOMPANY Response: Use a 12 mm lid.\nThe vendor can only supply a 10 mm lid.\nPlease confirm that a 10 mm lid is acceptable."
    assert "10 mm lid is acceptable" in " ".join(said(f"{quoted}\nCOMPANY Response:\nName:", "The lid list is attached here for the shed."))
    assert len(said(f"1. {lid}\nCOMPANY comments: lid drawing to be followed.\n2. {hinge}\nCOMPANY Response:", "The lid list is attached here for the shed.")) == 2
    assert said("CONTRACTOR intends to use a blue lid on the shed.", f"{title}\nThe lid stays red.") == ["CONTRACTOR intends to use a blue lid on the shed."]
    assert said(f"{lid}\n{title}", "Note: If this query changes the price of the lid, a separate order is needed.") == [lid]
    for number in ("- 1 -", "- 2 -"):
        assert said(f"{lid}\n{number}", f"The shed sketch is attached for information.\n{title}")[0].startswith(lid)
    got = " ".join(said(f"The lid drawing gives no colour.\nCan the lid be blue here and\n{title}", f"must the hinge be steel as well?\nPlease confirm the handle size.\n{title}"))
    assert "blue here and must the hinge be steel as well?" in got and "handle size" in got
