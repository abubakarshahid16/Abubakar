# ruff: noqa: F811 - pytest fixtures imported from the ready-query tests are used as parameters
"""What each source IS (owner, 2 Dec 2026, mandatory corrective action 2, "engineering and contractual authority"): every evidence
passage gets an authority class from recorded facts; a reply that states a requirement or a COMPANY position while resting only on the
contractor's own document, correspondence that is not a signed reply, or an AI reading is marked; two cited contract parts that
conflict are decided by the order of precedence of THEIR OWN contract package, or said plainly to be unresolved; chat, TQ and the CRS
sheet carry the class words. (The signed review and the contractor copy: `test_evidence_authority_signed.py`.)

Invented documents only; no model, no network."""

from __future__ import annotations

import pytest

from app import chat, chat_presentation, db
from app import evidence_authority as EA
from app import technical_queries as tq
from app import technical_query_auto as auto
from app.aim_review import contract_precedence as CP
from tests.test_tq_g_feature_off import (  # noqa: F401 - helper, fixture
    draft_ready,
    storage,
)
from tests.test_u16_tq_ready import _run, query  # noqa: F401 - the ready-query fixture

# ------------------------------------------------------------------------------------------------ the class from its facts


@pytest.mark.parametrize(
    ("facts", "cls"),
    [
        ({"role": "CONTRACT_DOCUMENT"}, EA.CONTRACT),
        ({"role": "COMPANY_STANDARD"}, EA.STANDARD),
        ({"role": "CONTRACTOR_SUBMITTAL"}, EA.CONTRACTOR),
        ({"role": "", "public_standard": True}, EA.STANDARD),
        ({"role": "", "correspondence_kind": "TQ", "correspondence_state": "approved", "correspondence_reference": "TQ-90012"},
         EA.COMPANY_APPROVED),
        # an approved reply with no number could be any query's answer: never an approved COMPANY position
        ({"role": "", "correspondence_kind": "TQ", "correspondence_state": "approved"}, EA.CORRESPONDENCE),
        ({"role": "", "correspondence_kind": "CFC", "correspondence_state": "reply_unsigned", "correspondence_reference": "CFC-90001"},
         EA.CORRESPONDENCE),
        ({"role": "", "correspondence_kind": "TQ", "correspondence_state": "unanswered"}, EA.CONTRACTOR),
        ({"role": "", "correspondence_kind": "LETTER", "correspondence_state": "no_form"}, EA.CORRESPONDENCE),
        ({"role": "SUPPORTING_DOCUMENT", "query_attachment": True}, EA.CONTRACTOR),
        ({"role": "SPECIFICATION"}, EA.UNKNOWN),  # whether COMPANY approved it is not recorded: never guessed
        ({}, EA.UNKNOWN),
        ({"role": "CONTRACT_DOCUMENT", "ai_reading": True}, EA.AI),  # an AI's reading of a contract's picture is still an AI reading
        # a recorded role wins over a correspondence record (the same rule as `technical_query_contracts.source_of`)
        ({"role": "CONTRACT_DOCUMENT", "correspondence_kind": "LETTER", "correspondence_state": "no_form"}, EA.CONTRACT),
        # F1: a role this module does not know is unknown, even with a public standard's name
        ({"role": "CRS_TEMPLATE", "public_standard": True}, EA.UNKNOWN),
        # F9: a recorded role wins over a query attachment; with no role the attachment wins over a public standard's name
        ({"role": "CONTRACT_DOCUMENT", "query_attachment": True}, EA.CONTRACT),
        ({"role": "COMPANY_STANDARD", "query_attachment": True}, EA.STANDARD),
        ({"role": "", "query_attachment": True, "public_standard": True}, EA.CONTRACTOR),
        # a record with no known kind is no correspondence record: it decides nothing
        ({"role": "", "correspondence_kind": None, "correspondence_state": "no_form", "public_standard": True}, EA.STANDARD),
        ({"role": "", "correspondence_kind": "UNKNOWN", "correspondence_state": "no_form"}, EA.UNKNOWN),
    ],
)  # fmt: skip
def test_each_class_comes_from_its_recorded_facts(facts, cls):
    assert EA.classify(facts) == cls


def test_every_class_has_plain_words_and_unknown_is_shown_only_where_asked():
    assert set(EA.WORDS) == set(EA.CLASSES)
    assert EA.words(EA.CONTRACTOR) == "contractor's document, not a COMPANY requirement"
    assert EA.words(EA.CORRESPONDENCE) == "a letter or message, not a signed reply"
    assert (
        EA.words(EA.UNKNOWN) == "source type not recorded"
    )  # the technical query's evidence rows only
    assert (
        EA.shown_words(EA.UNKNOWN) == "" and EA.prompt_label(EA.UNKNOWN) == ""
    )  # chips, sheet cells and prompts: nothing
    assert set(EA.RESTS_ON) == set(EA.WEAK) == {EA.CONTRACTOR, EA.CORRESPONDENCE, EA.AI, EA.GUIDANCE}


# ------------------------------------------------------------------------------------------------ the facts from the database


def _doc(
    doc: str,
    filename: str = "invented.pdf",
    role: str | None = None,
    pages: tuple[str, ...] = (),
    project: str | None = None,
):
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,?,'ready','x')",
            (doc, filename, doc.encode().hex().ljust(64, "0")[:64], filename),
        )
        if role is not None:
            conn.execute(
                "INSERT INTO document_classification(document_id, document_role, project, suggested_by) VALUES (?,?,?,'test')",
                (doc, role, project),
            )
        for n, text in enumerate(pages, 1):
            conn.execute(
                "INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)",
                (doc, n, text, len(text)),
            )


def _correspondence(
    doc: str, kind: str | None, state: str, reference: str | None
) -> None:
    from app import correspondence_store

    with db.connect() as conn:
        correspondence_store.ensure(conn)
        conn.execute(
            "INSERT INTO correspondence_items(document_id, kind, reference, number, state, read_from, recogniser_version, recognised_at)"
            " VALUES (?,?,?,NULL,?,'text','test','x')",
            (doc, kind or "", reference, state),
        )


def test_the_classes_are_read_from_the_recorded_role_and_the_correspondence_record():
    _doc("c1", role="CONTRACT_DOCUMENT")
    _doc("s1", role="COMPANY_STANDARD")
    _doc(
        "p1", filename="API 9999 invented pump rules.pdf"
    )  # no role, a public standard by its identifier
    _doc("p2", filename="API 9999 invented seal rules.pdf")
    _correspondence(
        "p2", None, "no_form", None
    )  # a record with no kind: no correspondence record, the standard stays a standard
    _doc("sub1", role="CONTRACTOR_SUBMITTAL")
    _doc("r1")
    _correspondence("r1", "TQ", "approved", "TQ-90012")
    _doc("r2")
    _correspondence("r2", "TQ", "reply_unsigned", "TQ-90013")
    _doc("l1")
    _correspondence("l1", "LETTER", "no_form", None)
    _doc("x1")
    with db.connect() as conn:
        got = EA.classes_of(
            conn, ["c1", "s1", "p1", "p2", "sub1", "r1", "r2", "l1", "x1", "never-held"]
        )
    assert got == {
        "c1": EA.CONTRACT, "s1": EA.STANDARD, "p1": EA.STANDARD, "p2": EA.STANDARD, "sub1": EA.CONTRACTOR, "r1": EA.COMPANY_APPROVED,
        "r2": EA.CORRESPONDENCE, "l1": EA.CORRESPONDENCE, "x1": EA.UNKNOWN, "never-held": EA.UNKNOWN,
    }  # fmt: skip


def test_an_ai_reading_of_a_picture_is_an_ai_interpretation_whatever_its_document():
    _doc("c1", role="CONTRACT_DOCUMENT")
    passages = [
        {"document_id": "c1"},
        {"document_id": "c1", "origin": "ai_interpretation"},
    ]
    assert EA.of_passages(passages) == [EA.CONTRACT, EA.AI]


# ------------------------------------------------------------------------------------------------ the reply's sentences


def _letter_and_contract():
    _doc("letter", role="CONTRACTOR_SUBMITTAL")
    _doc("contract", role="CONTRACT_DOCUMENT")
    return [
        {"document_id": "letter", "text": "x"},
        {"document_id": "contract", "text": "y"},
    ]


MARK_S1 = f"Not a COMPANY requirement yet ([S1]): {EA.RESTS_ON[EA.CONTRACTOR]}"


def test_a_reply_citing_only_the_contractors_letter_for_a_company_requirement_is_marked():
    marks = EA.check_answer(
        "COMPANY requires the invented flange rating of 300 [S1].",
        _letter_and_contract(),
    )
    assert marks == [
        "Not a COMPANY requirement yet ([S1]): This rests only on the contractor's own document; it is not a COMPANY requirement "
        "until approved."
    ]


def test_a_reply_citing_a_contract_clause_is_not_marked():
    passages = _letter_and_contract()
    assert (
        EA.check_answer(
            "COMPANY requires the invented flange rating of 300 [S2].", passages
        )
        == []
    )
    # one sentence resting on the contract AND the letter rests on the contract, also as one bracket "[S1, S2]"
    assert (
        EA.check_answer(
            "The invented coating shall be applied in two coats [S1][S2].", passages
        )
        == []
    )
    assert (
        EA.check_answer(
            "The invented coating shall be applied in two coats [S1, S2].", passages
        )
        == []
    )


@pytest.mark.parametrize(
    "sentence",
    [
        "The contractor proposes that the invented coating shall be applied in one coat [S1].",  # the contractor is the subject
        "The invented letter is dated in the first week [S1].",  # states no requirement
        "Not found in the documents searched.",  # cites nothing
        "The TQ form requires a reply within 14 days [S1].",  # describes the source itself
        "The invented datasheet does not state whether the body must be WCB [S1].",  # says what the source does not state
        'Item 4 reads "COMPANY requires one coat" [S1].',  # F4: the requirement words are only inside quotation marks
    ],
)
def test_a_sentence_that_says_whose_words_describes_a_source_or_states_no_requirement_is_not_marked(
    sentence,
):
    assert EA.check_answer(sentence, _letter_and_contract()) == []


@pytest.mark.parametrize(
    "sentence",
    [
        "COMPANY requires WCB, as the contractor proposed [S1].",
        "The invented body shall be WCB, as the contractor proposed [S1].",  # the contractor is named, but not as the subject
        # a document or the contractor named in an OPENING phrase is not the subject (review of #2090, S1)
        "In response to the query, the valve shall be WCB [S1].",
        "Regarding the TQ, the flange shall be class 300 [S1].",
        "In line with the attachment, the flange shall be class 300 [S1].",
        "As shown on the drawing, the nozzle must be 4 inch [S1].",
        "The note requires the valve to be WCB [S1].",
        "In response to the contractor's letter, the valve shall be WCB [S1].",
        "The nozzle shown on the drawing must be 4 inch [S1].",  # the head is "nozzle", not "drawing"
        "The valve in the attachment shall be WCB [S1].",
        "The valve, as submitted, shall be WCB [S1].",  # an aside between commas: the subject is still "The valve"
    ],
)
def test_an_attribution_after_the_requirement_does_not_turn_the_mark_off(sentence):
    assert EA.check_answer(sentence, _letter_and_contract()) == [MARK_S1]


@pytest.mark.parametrize(
    "sentence",
    [
        "The proposal, as submitted, requires the valve to be WCB [S1].",  # the subject is "The proposal", past its aside
        "The TQ form, which the contractor sent, requires a reply within 14 days [S1].",
    ],
)
def test_an_aside_between_commas_never_hides_the_subject_document(sentence):
    assert EA.check_answer(sentence, _letter_and_contract()) == []


def test_a_sentence_that_only_says_what_is_not_stated_is_not_marked():
    assert (
        EA.check_answer(
            "It is not stated whether the invented body must be WCB [S1].",
            _letter_and_contract(),
        )
        == []
    )


def test_a_quote_inside_a_citation_never_splits_or_hides_a_sentence():
    # F4: the full stops inside the quoted citation are not sentence ends, and the quote's words are never read as the reply's
    answer = 'COMPANY requires two coats [S1 "two coats. One primer. One finish."]. The invented date is the first week [S2].'
    assert EA.check_answer(answer, _letter_and_contract()) == [MARK_S1]


def test_unapproved_correspondence_and_an_ai_reading_get_their_own_words():
    _doc("r2")
    _correspondence("r2", "CFC", "reply_unsigned", "CFC-90001")
    _doc("c1", role="CONTRACT_DOCUMENT")
    passages = [
        {"document_id": "r2"},
        {"document_id": "c1", "origin": "ai_interpretation"},
    ]
    marks = EA.check_answer(
        "The invented valve must be tested twice [S1]. The invented sketch is required [S2].",
        passages,
    )
    assert marks == [
        f"Not a COMPANY requirement yet ([S1]): {EA.RESTS_ON[EA.CORRESPONDENCE]}",
        f"Not a COMPANY requirement yet ([S2]): {EA.RESTS_ON[EA.AI]}",
    ]


def test_one_check_that_fails_never_drops_the_other(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("invented failure")

    monkeypatch.setattr(EA, "conflict_marks", boom)
    assert EA.check_answer(
        "COMPANY requires the invented rating [S1].", _letter_and_contract()
    ) == [MARK_S1]


def test_the_tq_reply_marks_carry_the_authority_mark_and_it_is_read_back_with_the_stored_draft():
    result = {
        "answer": "COMPANY accepts the invented rating [S1].",
        "passages": _letter_and_contract(),
    }
    marks = auto.reply_marks(result, None, frozenset({"letter", "contract"}))
    assert marks == [
        f"Not a COMPANY requirement yet ([S1]): {EA.RESTS_ON[EA.CONTRACTOR]}"
    ]
    import json

    stored = auto.stored_reply_marks(
        {
            "model": "local",
            "unresolved_json": json.dumps([*marks, "a question's own mark"]),
        }
    )
    assert (
        stored == marks
    )  # the reply's own mark is read back with its draft; the question's own marks are worked out fresh


def test_the_tq_reply_marks_hand_the_readable_set_on_to_the_authority_check(
    monkeypatch,
):
    seen = []
    monkeypatch.setattr(
        EA,
        "check_answer",
        lambda answer, passages, allowed=None, **k: seen.append(allowed) or [],
    )
    allowed = frozenset({"letter", "contract"})
    auto.reply_marks(
        {
            "answer": "COMPANY accepts the invented rating [S1].",
            "passages": _letter_and_contract(),
        },
        None,
        allowed,
    )
    assert seen == [allowed]


# ------------------------------------------------------------------------------------------------ the order of precedence

_PROJECT, _OTHER_PROJECT = "invented project one", "invented project two"
_LIST_A_FIRST = (
    "Form of Agreement\nArticle 2 Order of Precedence\n1. Schedule A\n2. Schedule B\n3. Schedule C\n\n4.1 Invented next clause",
)
_LIST_C_FIRST = (
    "Form of Agreement\nArticle 2 Order of Precedence\n1. Schedule C\n2. Schedule B\n3. Schedule A\n\n4.1 Invented next clause",
)
_CONFLICT = "Schedule C's 30 days [S2] conflict with Schedule A's 45 days [S1]."


def _schedule(doc: str, label: str, project: str | None = _PROJECT) -> None:
    _doc(doc, role="CONTRACT_DOCUMENT", project=project,
         pages=(f"SCHEDULE {label}\nInvented terms for the invented works of this contract.",))  # fmt: skip


def _parts(agreement: bool = True) -> list[dict]:
    _schedule("sa", "A")
    _schedule("sc", "C")
    if agreement:
        _doc(
            "ag",
            "Invented Form of Agreement.pdf",
            role="CONTRACT_DOCUMENT",
            pages=_LIST_A_FIRST,
            project=_PROJECT,
        )
    # an UNRELATED contract (another project) with the opposite order, first by id: never used
    _doc(
        "aa_other",
        "Invented Other Agreement.pdf",
        role="CONTRACT_DOCUMENT",
        pages=_LIST_C_FIRST,
        project=_OTHER_PROJECT,
    )
    return [{"document_id": "sa", "text": "a"}, {"document_id": "sc", "text": "c"}]


ALL = frozenset({"sa", "sc", "sz", "ap", "gc", "ag", "ag2", "aa_other"})


def test_precedence_decides_by_the_list_of_the_cited_parts_own_package_and_names_its_document():
    marks = EA.check_answer(_CONFLICT, _parts(), allowed=ALL)
    assert marks == [
        "Contract conflict ([S2] and [S1]): the order of precedence in Invented Form of Agreement.pdf (page 1) ranks Schedule A above "
        "Schedule C, so Schedule A governs where they differ."
    ]


def test_a_loose_agreement_beside_the_contract_book_is_named_as_one():
    passages = _parts()
    _doc("book", role="CONTRACT_DOCUMENT", project=_PROJECT, pages=("Invented contract index",))
    with db.connect() as conn:
        for n, (title, child) in enumerate((("Contract Index", None), ("Schedule A", "sa"), ("Schedule C", "sc"), ("D", None), ("E", None)), start=1):
            conn.execute("INSERT INTO merged_pdf_parts (parent_id, part_no, first_page, last_page, method, title, child_id) VALUES ('book',?,?,?,'outline',?,?)",
                         (n, n, n, title, child))  # fmt: skip
    assert EA.check_answer(_CONFLICT, passages, allowed=ALL)[0].endswith("so Schedule A governs where they differ. " + EA.LOOSE_AGREEMENT)
    with db.connect() as conn:
        conn.execute("UPDATE merged_pdf_parts SET child_id='ag' WHERE part_no=4")
    assert EA.check_answer(_CONFLICT, passages, allowed=ALL)[0].endswith("so Schedule A governs where they differ.")


def test_two_readable_lists_of_the_package_that_disagree_leave_the_conflict_unresolved():
    passages = _parts()
    _doc(
        "ag2",
        "Invented Second Agreement.pdf",
        role="CONTRACT_DOCUMENT",
        pages=_LIST_C_FIRST,
        project=_PROJECT,
    )
    marks = EA.check_answer(_CONFLICT, passages, allowed=ALL)
    assert marks == [
        "Contract conflict ([S2] and [S1]): Invented Form of Agreement.pdf and Invented Second Agreement.pdf state different orders "
        "of precedence, so this conflict is not resolved by the contract. An engineer decides."
    ]


def test_an_unresolved_conflict_is_disclosed_when_the_package_has_no_list():
    marks = EA.check_answer(
        _CONFLICT, _parts(agreement=False), allowed=ALL
    )  # only the unrelated project's list exists
    assert marks == [
        "Contract conflict ([S2] and [S1]): code could not read an order of precedence in the contract documents you may read; "
        "that is no proof that there is none. An engineer decides."
    ]


def test_an_agreement_held_with_no_project_recorded_is_looked_in_when_the_package_states_no_order():
    passages = _parts(agreement=False)
    _doc("ag", "Invented Form of Agreement.pdf", role="CONTRACT_DOCUMENT", pages=_LIST_A_FIRST, project=None)
    marks = EA.check_answer(_CONFLICT, passages, allowed=ALL)
    assert "Invented Form of Agreement.pdf (page 1) ranks Schedule A above Schedule C" in marks[0]
    assert "could not read" in EA.check_answer(_CONFLICT, passages, allowed=ALL - {"ag"})[0]


def test_the_order_of_precedence_of_a_document_the_caller_may_not_read_is_never_used():
    marks = EA.check_answer(_CONFLICT, _parts(), allowed=frozenset({"sa", "sc"}))
    assert "could not read an order of precedence" in marks[0]


def test_a_list_that_does_not_rank_a_cited_part_says_so():
    passages = _parts()
    _schedule("sz", "Z")
    passages[1] = {"document_id": "sz", "text": "z"}
    marks = EA.check_answer(
        "Schedule Z's 30 days [S2] conflict with Schedule A's 45 days [S1].",
        passages,
        allowed=ALL,
    )
    assert marks == [
        "Contract conflict ([S2] and [S1]): the order of precedence in Invented Form of Agreement.pdf (page 1) does not rank Schedule "
        "Z, so this conflict is not resolved by the contract. An engineer decides."
    ]


@pytest.mark.parametrize("case", ["unknown part", "sub-part", "three documents"])
def test_parts_code_cannot_tell_are_said_so_never_called_unranked(case):
    passages = _parts()
    if case == "unknown part":
        _doc(
            "gc",
            role="CONTRACT_DOCUMENT",
            project=_PROJECT,
            pages=("Invented general conditions with no part heading at all.",),
        )
        passages[1] = {"document_id": "gc", "text": "g"}
        answer = (
            "The invented terms [S1] contradict the invented general conditions [S2]."
        )
    elif case == "sub-part":  # an Appendix may sit inside a ranked Schedule
        _doc(
            "ap",
            role="CONTRACT_DOCUMENT",
            project=_PROJECT,
            pages=("APPENDIX 3\nInvented milestones of the invented works.",),
        )
        passages[1] = {"document_id": "ap", "text": "p"}
        answer = "Appendix 3 [S2] is inconsistent with Schedule A [S1]."
    else:
        _schedule("sz", "Z")
        passages.append({"document_id": "sz", "text": "z"})
        answer = (
            "Schedule A [S1], Schedule C [S2] and Schedule Z [S3] are inconsistent."
        )
    marks = EA.check_answer(answer, passages, allowed=ALL)
    assert len(marks) == 1 and marks[0].endswith(EA.COULD_NOT_TELL), marks
    assert "does not rank" not in marks[0]


@pytest.mark.parametrize(
    "text",
    [
        "Schedule A governs over Schedule C here; they conflict [S1][S2].",  # already decided
        "Schedule A and Schedule C both give the invented rate [S1][S2].",  # no conflict
        "Schedule A [S1] and Schedule C [S2] cover different scopes of work.",  # "different" is no conflict
        "Schedule A describes the payment milestones [S1], whereas Schedule C sets different milestones [S2].",
        "Schedule A and Schedule C use different units for the same rate [S1][S2].",
    ],
)
def test_a_sentence_that_already_says_which_part_governs_or_states_no_conflict_is_left_alone(
    text,
):
    assert EA.check_answer(text, _parts(), allowed=ALL) == []


@pytest.mark.parametrize(
    "comment",
    [
        "Schedule A [S1] and Schedule C [S2] cover different scopes of work.",
        "Appendix 3 describes the payment milestones, and Schedule C sets different milestones for the invented works.",
        "Schedule B and Appendix 2 use different units for the same rate.",
        "Schedule A differs from Schedule C on the invented rate, whereas Schedule B is silent.",
        "Schedule A is inconsistent with the invented rate. Schedule C gives 30 days.",  # the two parts are not in one sentence
    ],
)
def test_the_review_step_takes_no_word_of_difference_for_a_conflict(comment):
    pages = {
        1: "Order of Precedence\n1. Schedule A\n2. Schedule B\n3. Schedule C\n\n4.1 Invented next clause"
    }
    lines = [{"comment": comment}]
    assert CP.decide(lines, pages) == 0 and lines[0]["comment"] == comment
    assert CP.decide(lines, {1: "Invented contract text with no ranked list."}) == 0


# ------------------------------------------------------------------------------------------------ chat and TQ evidence carry the words


def test_chat_sources_carry_the_class_and_its_words_and_unknown_shows_nothing():
    _letter_and_contract()
    result = {
        "answer_type": "generated",
        "cited": [1, 2, 3],
        "passages": [
            {
                "document_id": "contract",
                "filename": "contract.pdf",
                "page_start": 1,
                "page_end": 1,
                "text": "x",
            },
            {
                "document_id": "letter",
                "filename": "letter.pdf",
                "page_start": 2,
                "page_end": 2,
                "text": "y",
            },
            {
                "document_id": "nobody",
                "filename": "n.pdf",
                "page_start": 3,
                "page_end": 3,
                "text": "z",
            },
        ],
    }
    got = [
        (s["authority"], s["authority_words"])
        for s in chat_presentation.sources(result)
    ]
    assert got == [
        (EA.CONTRACT, "contract requirement"),
        (EA.CONTRACTOR, "contractor's document, not a COMPANY requirement"),
        (EA.UNKNOWN, None),
    ]


def test_chat_ask_adds_the_authority_notice_and_looks_only_in_the_readable_documents(
    monkeypatch,
):
    # F11 and B's two: the notice block of chat.ask runs, and it hands check_answer the caller's own readable set
    passages = _letter_and_contract()
    allowed = frozenset({"letter", "contract"})
    generated = {"answer_type": "generated", "answer": "COMPANY requires the invented rating of 300 [S1].", "cited": [1],
                 "passages": [{**p, "filename": f"{p['document_id']}.pdf", "page_start": 1, "page_end": 1} for p in passages]}  # fmt: skip
    monkeypatch.setattr(chat.answer_mod, "answer", lambda *a, **k: dict(generated))
    seen = []
    real = EA.check_answer
    monkeypatch.setattr(
        EA,
        "check_answer",
        lambda answer, used, allowed_ids, **k: (
            seen.append(allowed_ids) or real(answer, used, allowed_ids)
        ),
    )
    convo = chat.create_conversation()
    result = chat.ask(
        convo["id"],
        "What flange rating does the invented contract require?",
        tier="generated",
        allowed_document_ids=allowed,
    )
    assert seen == [allowed]
    assert MARK_S1 in result["notices"]
    assert [s["authority"] for s in result["sources"]] == [EA.CONTRACTOR, EA.CONTRACT]


def test_the_prompt_tells_the_model_what_each_source_is_and_an_unknown_prompt_reads_as_before():
    from app.answer import _build_prompt

    _letter_and_contract()
    labelled = _build_prompt("What applies?", [
        {"document_id": "letter", "filename": "letter.pdf", "page_start": 1, "page_end": 1, "text": "x"},
        {"document_id": "contract", "filename": "contract.pdf", "page_start": 3, "page_end": 3, "text": "y"},
    ])  # fmt: skip
    assert labelled.startswith(EA.PROMPT_RULE)
    assert (
        "[S1] (letter.pdf, page 1; contractor's document, not a COMPANY requirement)\nx"
        in labelled
    )
    assert "[S2] (contract.pdf, page 3; contract requirement)\ny" in labelled
    plain = _build_prompt(
        "What applies?",
        [
            {
                "document_id": "nobody",
                "filename": "a.pdf",
                "page_start": 1,
                "page_end": 1,
                "text": "x",
            }
        ],
    )
    assert plain == "[S1] (a.pdf, page 1)\nx\n\nQuestion: What applies?"


def test_tq_evidence_rows_carry_the_class_words(monkeypatch):
    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    rows = tq.get(item["id"], "u1", True, False)["evidence"]
    assert [(r["authority"], r["authority_words"]) for r in rows] == [
        (EA.CONTRACT, "contract requirement")
    ]


def test_the_generate_draft_route_passes_the_callers_readable_set_to_the_authority_check(
    query, monkeypatch
):
    # F12: the route hands reply_marks the scope's own readable ids (where an order of precedence may be looked for)
    from app import technical_query_jobs as J
    from app.api import technical_queries as api

    item, scope, _ = query
    monkeypatch.setattr(
        "app.answer.answer",
        lambda q, **k: {"answer_type": "insufficient_evidence", "answer": None},
    )
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    monkeypatch.setattr("app.answer.answer", lambda q, **k: {
        "answer_type": "generated", "answer": "1. The contract requires class 300 [S1].", "cited": [1], "model": "synthetic-local",
        "passages": [{"document_id": "d1", "page_start": 3, "page_end": 3, "text": "Invented clause 7.1: the flange rating shall be class 300."}]})  # fmt: skip
    seen = []
    real = auto.reply_marks
    monkeypatch.setattr(
        auto,
        "reply_marks",
        lambda result, advice, allowed=None: (
            seen.append(allowed) or real(result, advice, allowed)
        ),
    )
    api.generate_query_draft(item["id"], scope, api.GenerateDraftIn(engine="local"))
    assert seen == [scope.allowed_document_ids]


def test_the_background_draft_passes_its_readable_set_to_the_authority_check(
    query, monkeypatch
):
    # S2: the evidence job's own draft (`technical_query_auto.write_draft`) hands reply_marks the readable set it was queued with
    from app import technical_query_jobs as J

    item, scope, _ = query
    monkeypatch.setattr("app.answer.answer", lambda q, **k: {
        "answer_type": "generated", "answer": "1. The contract requires class 300 [S1].", "cited": [1], "model": "synthetic-local",
        "passages": [{"document_id": "d1", "page_start": 3, "page_end": 3, "text": "Invented clause 7.1: the flange rating shall be class 300."}]})  # fmt: skip
    seen = []
    real = auto.reply_marks
    monkeypatch.setattr(
        auto,
        "reply_marks",
        lambda result, advice, allowed=None: (
            seen.append(allowed) or real(result, advice, allowed)
        ),
    )
    J.enqueue(item["id"], scope.readable_with_attachments, "u1", False, False)
    _run(item["id"])
    assert len(seen) == 1 and seen[0] is not None
    assert frozenset(seen[0]) == frozenset(scope.readable_with_attachments)


# ------------------------------------------------------------------------------------------------ the CRS sheet


def test_a_crs_point_says_its_class_and_one_resting_only_on_the_contractors_words_gets_a_team_note_never_a_new_comment():
    _doc("book", role="COMPANY_STANDARD")
    _doc("other", role="CONTRACTOR_SUBMITTAL")
    points = [
        {
            "n": 1,
            "book_document_id": "book",
            "source": "held standard",
            "comment": "The invented rating shall be 300.",
        },
        {
            "n": 2,
            "book_document_id": "other",
            "source": "held standard",
            "comment": "The invented rating shall be 600.",
        },
        {
            "n": 3,
            "book_document_id": None,
            "source": "not from a held standard",
            "comment": "The invented gasket must be spiral.",
        },
        {
            "n": 4,
            "book_document_id": None,
            "source": "held standard",
            "comment": "Invented.",
        },
    ]
    before = [p["comment"] for p in points]
    with db.connect() as conn:
        EA.label_points(conn, points)
    assert [p["authority"] for p in points] == [
        EA.STANDARD,
        EA.CONTRACTOR,
        EA.AI,
        EA.UNKNOWN,
    ]
    assert (
        [p["comment"] for p in points] == before
    )  # the comment (and so "We ask" and the contractor copy) is never changed
    assert [p["authority_note"] for p in points] == [
        "",
        EA.RESTS_ON[EA.CONTRACTOR],
        "",
        "",
    ]
    assert points[3]["authority_words"] == ""  # unknown shows nothing in the sheet


def test_the_crs_source_cell_says_the_class_and_the_team_note():
    from app import aim_review_sheet as S

    point = {
        "n": 1, "item_id": "I1", "field": "Rating", "page": 2, "shown_label": "Question", "topic": "t", "comment": "c", "quote": "q",
        "quote_unverified": False, "code_note": "", "standard": "INVENTED-STD-1", "clause": "4.1", "source": "held standard",
        "authority": EA.CONTRACTOR, "authority_words": EA.shown_words(EA.CONTRACTOR), "authority_note": EA.RESTS_ON[EA.CONTRACTOR],
    }  # fmt: skip
    want = f"held standard · contractor's document, not a COMPANY requirement · {EA.RESTS_ON[EA.CONTRACTOR]}"
    assert (
        S.point_rows({"points": [point], "mark": "AI, to be checked"})[0][
            S.POINT_HEADERS.index("Source")
        ]
        == want
    )
    assert (
        S.comment_rows({"comments": [point], "mark": "AI, to be checked"})[0][
            S.COMMENT_HEADERS.index("Source")
        ]
        == want
    )
    assert S.COLUMN_WIDTHS["Source"] == 34
    plain = {
        **point,
        "authority": EA.UNKNOWN,
        "authority_words": "",
        "authority_note": "",
    }
    assert (
        S.point_rows({"points": [plain], "mark": "AI, to be checked"})[0][
            S.POINT_HEADERS.index("Source")
        ]
        == "held standard"
    )


def test_a_comment_of_several_points_names_each_known_class():
    assert EA.group_words([{"authority": EA.CONTRACT}, {"authority": EA.CONTRACT}]) == (
        EA.CONTRACT,
        "contract requirement",
    )
    assert EA.group_words(
        [{"authority": EA.CONTRACT}, {"authority": EA.AI}, {"authority": EA.UNKNOWN}]
    ) == (EA.UNKNOWN, "contract requirement; AI reading, to be checked")


@pytest.mark.usefixtures("old_crs_path")  # the way back: the earlier sheet (AI-first: test_o14_ai_first.py)
def test_the_review_pages_groups_are_labelled_where_they_are_made(monkeypatch):
    # B: `aim_review_signed_groups.groups` (the one place the page's comments are made) labels the points AND each group
    from app import aim_review_signed_groups as G

    _doc("other", role="CONTRACTOR_SUBMITTAL")
    _doc("book", role="COMPANY_STANDARD")
    points = [
        {
            "n": 1,
            "book_document_id": "book",
            "source": "held standard",
            "comment": "The invented rating shall be 300.",
        },
        {
            "n": 2,
            "book_document_id": "other",
            "source": "held standard",
            "comment": "The invented rating shall be 600.",
        },
    ]
    monkeypatch.setattr(
        G,
        "_groups",
        lambda conn, run, pts: ([{"n": 1, "lines": [1, 2], "comment": "joined"}], []),
    )
    with db.connect() as conn:
        comments, _ = G.groups(conn, {"run_id": "r", "paper_document_id": None}, points)
    assert (
        comments[0]["authority_words"]
        == "engineering standard; contractor's document, not a COMPANY requirement"
    )
    assert (
        comments[0]["authority_note"] == EA.RESTS_ON[EA.CONTRACTOR]
        and comments[0]["comment"] == "joined"
    )


def test_the_page_groups_carry_the_class_and_notes_of_their_own_lines():
    points = [
        {"n": 1, "authority": EA.STANDARD, "authority_note": ""},
        {
            "n": 2,
            "authority": EA.CONTRACTOR,
            "authority_note": EA.RESTS_ON[EA.CONTRACTOR],
        },
    ]
    groups = [{"n": 1, "lines": [1]}, {"n": 2, "lines": [1, 2]}, {"n": 3}]
    EA.label_groups(points, groups)
    assert [(g.get("authority_words"), g.get("authority_note")) for g in groups] == [
        ("engineering standard", ""),
        (
            "engineering standard; contractor's document, not a COMPANY requirement",
            EA.RESTS_ON[EA.CONTRACTOR],
        ),
        (None, None),  # a group with no line of the page says nothing
    ]


def test_a_best_practice_is_guidance_whatever_its_role_and_never_a_requirement_by_itself():
    _doc("g1", filename="SABP-X-901 invented pump advice.pdf", role="COMPANY_STANDARD")
    _doc("g2", filename="sabp_x_902.pdf", role="COMPANY_STANDARD")
    _doc("s9", filename="SAES-X-901 invented, compared with SABP-X-901.pdf", role="COMPANY_STANDARD")
    _doc("c9", filename="SABP-X-903 in the contract.pdf", role="CONTRACT_DOCUMENT")
    with db.connect() as conn:
        kinds = EA.classes_of(conn, ["g1", "g2", "s9", "c9"])
    assert kinds == {"g1": EA.GUIDANCE, "g2": EA.GUIDANCE, "s9": EA.STANDARD, "c9": EA.CONTRACT}
    assert EA.prompt_label(EA.GUIDANCE) == "; best practice: guidance, not a requirement"
    said = "The pump shall have two seals [S1]."
    assert EA.weak_marks(said, [EA.GUIDANCE]) and not EA.weak_marks("The pump shall have two seals [S1][S2].", [EA.GUIDANCE, EA.STANDARD])
    assert not EA.weak_marks("The best practice recommends two seals [S1].", [EA.GUIDANCE])
    points = [{"n": 1, "book_document_id": "g1", "comment": "Two seals are required.", "source": "held standard"}]
    with db.connect() as conn:
        EA.label_points(conn, points)
    assert points[0]["authority"] == EA.GUIDANCE and points[0]["authority_note"] == EA.RESTS_ON[EA.GUIDANCE]
