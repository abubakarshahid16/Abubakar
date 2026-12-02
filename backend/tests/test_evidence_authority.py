"""What each source IS (owner, 2 Dec 2026, mandatory corrective action 2, "engineering and contractual authority"): every evidence
passage gets an authority class from recorded facts; a reply that states a requirement or a COMPANY position while resting only on the
contractor's own proposal, unapproved correspondence or an AI reading is marked; two cited contract parts that conflict are decided by
the contract's own order of precedence, or said plainly to be unresolved; chat, TQ and the CRS sheet carry the class words.

Invented documents only; no model, no network."""

from __future__ import annotations

import pytest

from app import chat_presentation, db
from app import evidence_authority as EA
from app import technical_queries as tq
from app import technical_query_auto as auto
from tests.test_tq_g_feature_off import (  # noqa: F401 - helper, fixture
    draft_ready,
    storage,
)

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
    ],
)  # fmt: skip
def test_each_class_comes_from_its_recorded_facts(facts, cls):
    assert EA.classify(facts) == cls


def test_every_class_has_plain_words_and_the_weak_ones_have_their_mark_sentence():
    assert set(EA.WORDS) == set(EA.CLASSES)
    assert all(EA.words(c) for c in EA.CLASSES)
    assert set(EA.RESTS_ON) == set(EA.WEAK) == {EA.CONTRACTOR, EA.CORRESPONDENCE, EA.AI}
    assert EA.RESTS_ON[EA.CONTRACTOR] == (
        "This rests only on the contractor's own proposal; it is not a COMPANY requirement until approved."
    )


# ------------------------------------------------------------------------------------------------ the facts from the database


def _doc(
    doc: str,
    filename: str = "invented.pdf",
    role: str | None = None,
    pages: tuple[str, ...] = (),
) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,?,'ready','x')",
            (doc, filename, doc.encode().hex().ljust(64, "0")[:64], filename),
        )
        if role is not None:
            conn.execute(
                "INSERT INTO document_classification(document_id, document_role, suggested_by) VALUES (?,?,'test')",
                (doc, role),
            )
        for n, text in enumerate(pages, 1):
            conn.execute(
                "INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)",
                (doc, n, text, len(text)),
            )


def _correspondence(doc: str, kind: str, state: str, reference: str | None) -> None:
    from app import correspondence_store

    with db.connect() as conn:
        correspondence_store.ensure(conn)
        conn.execute(
            "INSERT INTO correspondence_items(document_id, kind, reference, number, state, read_from, recogniser_version, recognised_at)"
            " VALUES (?,?,?,NULL,?,'text','test','x')",
            (doc, kind, reference, state),
        )


def test_the_classes_are_read_from_the_recorded_role_and_the_correspondence_record():
    _doc("c1", role="CONTRACT_DOCUMENT")
    _doc("s1", role="COMPANY_STANDARD")
    _doc(
        "p1", filename="API 9999 invented pump rules.pdf"
    )  # no role, a public standard by its identifier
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
            conn, ["c1", "s1", "p1", "sub1", "r1", "r2", "l1", "x1", "never-held"]
        )
    assert got == {
        "c1": EA.CONTRACT, "s1": EA.STANDARD, "p1": EA.STANDARD, "sub1": EA.CONTRACTOR, "r1": EA.COMPANY_APPROVED,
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


def test_a_reply_citing_only_the_contractors_letter_for_a_company_requirement_is_marked():
    passages = _letter_and_contract()
    marks = EA.check_answer(
        "COMPANY requires the invented flange rating of 300 [S1].", passages
    )
    assert marks == [
        "Not a COMPANY requirement yet ([S1]): This rests only on the contractor's own proposal; it is not a COMPANY requirement "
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
    # one sentence resting on the contract AND the letter rests on the contract
    assert (
        EA.check_answer(
            "The invented coating shall be applied in two coats [S1][S2].", passages
        )
        == []
    )


@pytest.mark.parametrize(
    "sentence",
    [
        "The contractor proposes that the invented coating shall be applied in one coat [S1].",  # says whose words they are
        "The invented letter is dated in the first week [S1].",  # states no requirement
        "Not found in the documents searched.",  # cites nothing
    ],
)
def test_a_sentence_that_says_whose_words_or_states_no_requirement_is_not_marked(
    sentence,
):
    assert EA.check_answer(sentence, _letter_and_contract()) == []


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


def test_the_tq_reply_marks_carry_the_authority_mark_and_it_is_read_back_with_the_stored_draft():
    passages = _letter_and_contract()
    result = {
        "answer": "COMPANY accepts the invented rating [S1].",
        "passages": passages,
    }
    marks = auto.reply_marks(result, None, frozenset({"letter", "contract"}))
    assert marks == [
        f"Not a COMPANY requirement yet ([S1]): {EA.RESTS_ON[EA.CONTRACTOR]}"
    ]
    import json

    stored = auto.stored_reply_marks(
        {
            "model": "local",
            "unresolved_json": json.dumps(marks + ["a question's own mark"]),
        }
    )
    assert (
        stored == marks
    )  # the reply's own mark is read back with its draft; the question's own marks are worked out fresh


# ------------------------------------------------------------------------------------------------ the order of precedence

_AGREEMENT = (
    "Form of Agreement\nArticle 2 Order of Precedence\n1. Schedule A\n2. Schedule B\n3. Schedule C\n\n4.1 Invented next clause",
)
_CONFLICT = "Schedule C states 30 days [S2] whereas Schedule A states 45 days [S1]."


def _parts(agreement: bool) -> list[dict]:
    _doc(
        "sa",
        role="CONTRACT_DOCUMENT",
        pages=(
            "SCHEDULE A\nInvented payment terms for the invented works of this contract.",
        ),
    )
    _doc(
        "sc",
        role="CONTRACT_DOCUMENT",
        pages=(
            "SCHEDULE C\nInvented delivery terms for the invented works of this contract.",
        ),
    )
    if agreement:
        _doc("ag", role="CONTRACT_DOCUMENT", pages=_AGREEMENT)
    return [{"document_id": "sa", "text": "a"}, {"document_id": "sc", "text": "c"}]


def test_precedence_decides_a_conflict_between_two_cited_contract_parts_when_the_contract_has_a_list():
    passages = _parts(agreement=True)
    marks = EA.check_answer(_CONFLICT, passages, allowed=frozenset({"sa", "sc", "ag"}))
    assert marks == [
        "Contract conflict ([S2] and [S1]): the contract's order of precedence (page 1) ranks Schedule A above Schedule C, so "
        "Schedule A governs where they differ."
    ]


def test_an_unresolved_conflict_is_disclosed_when_the_contract_has_no_list():
    passages = _parts(agreement=False)
    marks = EA.check_answer(_CONFLICT, passages, allowed=frozenset({"sa", "sc"}))
    assert marks == [
        "Contract conflict ([S2] and [S1]): no order of precedence was found in the contract documents you may read, so this "
        "conflict is not resolved by the contract. An engineer decides."
    ]


def test_the_order_of_precedence_of_a_document_the_caller_may_not_read_is_never_used():
    passages = _parts(agreement=True)
    marks = EA.check_answer(
        _CONFLICT, passages, allowed=frozenset({"sa", "sc"})
    )  # the agreement is not readable: not looked at
    assert "no order of precedence was found" in marks[0]


def test_a_list_that_does_not_rank_a_cited_part_leaves_the_conflict_unresolved_and_says_so():
    passages = _parts(agreement=True)
    _doc(
        "sz",
        role="CONTRACT_DOCUMENT",
        pages=(
            "SCHEDULE Z\nInvented other terms for the invented works of this contract.",
        ),
    )
    passages[1] = {"document_id": "sz", "text": "z"}
    marks = EA.check_answer("Schedule Z states 30 days [S2] whereas Schedule A states 45 days [S1].", passages,
                            allowed=frozenset({"sa", "sz", "ag"}))  # fmt: skip
    assert marks == [
        "Contract conflict ([S2] and [S1]): the contract's order of precedence does not rank these parts, so this conflict is not "
        "resolved by the contract. An engineer decides."
    ]


def test_a_sentence_that_already_says_which_part_governs_or_names_no_conflict_is_left_alone():
    passages = _parts(agreement=True)
    for text in (
        "Schedule A governs over Schedule C here [S1][S2].",
        "Schedule A and Schedule C both give the invented rate [S1][S2].",
    ):
        assert (
            EA.check_answer(text, passages, allowed=frozenset({"sa", "sc", "ag"})) == []
        )


# ------------------------------------------------------------------------------------------------ chat and TQ evidence carry the words


def test_chat_sources_carry_the_class_and_its_words():
    _doc("letter", role="CONTRACTOR_SUBMITTAL")
    _doc("contract", role="CONTRACT_DOCUMENT")
    result = {
        "answer_type": "generated",
        "cited": [1, 2],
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
        ],
    }
    got = [
        (s["authority"], s["authority_words"])
        for s in chat_presentation.sources(result)
    ]
    assert got == [
        (EA.CONTRACT, "contract requirement"),
        (EA.CONTRACTOR, "contractor's proposal or request, not approved"),
    ]


def test_the_prompt_tells_the_model_what_each_source_is_and_an_unknown_prompt_reads_as_before():
    from app.answer import _build_prompt

    _letter_and_contract()
    labelled = _build_prompt("What applies?", [
        {"document_id": "letter", "filename": "letter.pdf", "page_start": 1, "page_end": 1, "text": "x"},
        {"document_id": "contract", "filename": "contract.pdf", "page_start": 3, "page_end": 3, "text": "y"},
    ])  # fmt: skip
    assert labelled.startswith(EA.PROMPT_RULE)
    assert (
        "[S1] (letter.pdf, page 1; contractor's proposal or request, not approved)\nx"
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


# ------------------------------------------------------------------------------------------------ the CRS sheet


def test_a_crs_point_says_its_class_and_one_resting_only_on_the_contractors_words_is_not_worded_as_a_requirement():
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
    ]
    with db.connect() as conn:
        EA.label_points(conn, points)
    assert [p["authority"] for p in points] == [EA.STANDARD, EA.CONTRACTOR, EA.AI]
    assert points[0]["comment"] == "The invented rating shall be 300."
    assert (
        points[1]["comment"]
        == f"The invented rating shall be 600. {EA.RESTS_ON[EA.CONTRACTOR]}"
    )
    assert (
        points[2]["comment"] == "The invented gasket must be spiral."
    )  # an AI knowledge line is labelled as such, not reworded
    with (
        db.connect() as conn
    ):  # labelled twice (a second build of the view): the qualifier is never added twice
        EA.label_points(conn, points)
    assert points[1]["comment"].count(EA.RESTS_ON[EA.CONTRACTOR]) == 1


def test_the_crs_source_cell_says_the_class():
    from app import aim_review_sheet as S

    point = {
        "n": 1, "item_id": "I1", "field": "Rating", "page": 2, "shown_label": "Question", "topic": "t", "comment": "c", "quote": "q",
        "quote_unverified": False, "code_note": "", "standard": "INVENTED-STD-1", "clause": "4.1", "source": "held standard",
        "authority": EA.STANDARD, "authority_words": EA.words(EA.STANDARD),
    }  # fmt: skip
    row = S.point_rows({"points": [point], "mark": "AI, to be checked"})[0]
    assert (
        row[S.POINT_HEADERS.index("Source")] == "held standard · engineering standard"
    )
    crow = S.comment_rows({"comments": [point], "mark": "AI, to be checked"})[0]
    assert (
        crow[S.COMMENT_HEADERS.index("Source")]
        == "held standard · engineering standard"
    )


def test_a_comment_of_several_points_names_each_class():
    assert EA.group_words([{"authority": EA.CONTRACT}, {"authority": EA.CONTRACT}]) == (
        EA.CONTRACT,
        "contract requirement",
    )
    assert EA.group_words([{"authority": EA.CONTRACT}, {"authority": EA.AI}]) == (
        EA.UNKNOWN,
        "contract requirement; AI reading, to be checked",
    )


def test_the_page_groups_carry_the_class_of_their_own_lines():
    points = [{"n": 1, "authority": EA.STANDARD}, {"n": 2, "authority": EA.CONTRACTOR}]
    groups = [{"n": 1, "lines": [1]}, {"n": 2, "lines": [1, 2]}, {"n": 3}]
    EA.label_groups(points, groups)
    assert [g.get("authority_words") for g in groups] == [
        "engineering standard",
        "engineering standard; contractor's proposal or request, not approved",
        None,  # a group with no line of the page says nothing
    ]
