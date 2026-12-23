# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""The question is settled from the form's own pages before Claude answers it (read of the live queries, 23 Dec 2026). Invented forms only."""

from __future__ import annotations

import json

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


def test_a_request_in_prose_beside_the_list_is_added_and_nothing_twice():
    form = ("Invented form\nInvented\nInvented\n\nQuestion\n1. Confirm the invented wall height of 3 m.\n2. Confirm the invented door is red.\n\n"
            "The shed stands at the gate. CONTRACTOR would like to send the rain water of the shed to the existing invented pond.\n"
            "Please confirm the invented wall height of 3 m.\nPrepared Revised\nPlease sign here with the full invented name of the person")  # fmt: skip
    found = [_p("Confirm the invented wall height of 3 m."), _p("Confirm the invented door is red.")]
    kept = [k["question"] for k in W.settled(found, [_c(form), _c(form, "inv.docx")])]
    assert kept == [f["question"] for f in found] + ["CONTRACTOR would like to send the rain water of the shed to the existing invented pond."]
    listed = form.split("The shed stands")[0]
    for foot in ("Prepared by: Invented One Checked by: Invented Two Approved by: Invented Three Date: 1/2/26",
                 "Company Evaluation and Resolution\nCOMPANY confirms that the invented pond governs and the pump shall be moved.",
                 "COMPANY Response / Resolution: COMPANY agrees with the invented new place of the pump.",
                 "3.0 Company Evaluation and Resolution\nCOMPANY confirms the invented new place of the pump and the pond.",
                 "Please return this form signed to the invented document centre within seven days."):  # fmt: skip
        assert len(W.settled(found, [_c(listed + foot)])) == 2
    assert W.settled([], [_c(form)]) == []  # nothing found at all: the form's own question field is the fallback, as before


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
