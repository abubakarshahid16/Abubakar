"""A labelled sentence of a query reply loses its label only when a source, or the query, is shown to say it; a Basis line is held against the paper it
cites (23 Dec 2026). Invented papers, numbers and words only."""

from __future__ import annotations

import json

import pytest

from app import answer, answer_sourcing as S, db
from app import technical_query_basis as B
from tests.test_tq_g_feature_off import storage  # noqa: F401 - storage: the autouse database fixture

QUESTION = "CONTRACTOR proposes a lid of 60 mm in list ZQ-LIST-2002X, sheet 4. Is it accepted?"
ROWS = [
    {"text": "7.2 The CONTRACTOR shall submit the invented plan within 14 days and keep the lid at 95 mm.", "document_id": "d1", "page_start": 3, "page_end": 3},
    {"text": "The invented cover shall not exceed 77 mm.", "document_id": "d1", "page_start": 4, "page_end": 4},
]


def check(text: str):
    return answer.verify_claims(text, ROWS, question=QUESTION, label_failed=True)


def run(reply: str, *found: dict):
    kept: list[dict] = []
    text = answer.verify_claims(reply, ROWS, question=QUESTION, label_failed=True, dropped=kept)[0]
    asked: list[str] = []

    def ask(_rules, request, _schema):
        asked.append(request)
        return json.dumps({"sentences": list(found)})

    out = S.sourced(text, [k for k in kept if k.get("kept")], ROWS, QUESTION, ask, check)
    return text, out, asked


def source(n: int, *words: tuple[int, str]) -> dict:
    return {"n": n, "from": "source", "words": [{"source": s, "copied": c} for s, c in words]}


def query(n: int, words: str) -> dict:
    return {"n": n, "from": "query", "words": [{"source": None, "copied": words}]}


def test_a_found_source_lifts_the_label_and_marks_the_sentence():
    before, (after, done, claims, found), _ = run("The lid is kept at 95 mm.", source(1, (1, "keep the lid at 95 mm")))
    assert "to be checked" in before
    assert after == "The lid is kept at 95 mm [S1]." and len(done) == found == 1 and claims[0]["n"] == 1


@pytest.mark.parametrize("words", [
    (1, "keep the lid at 96 mm"),  # not in the source
    (1, "submit the invented plan within 14 days"),  # in it, and the value is not proven by it: the check of figures reads the whole passage
    (9, "keep the lid at 95 mm"),  # no such source
])  # fmt: skip
def test_words_that_prove_nothing_leave_the_label(words):
    before, (after, done, _claims, found), _ = run("The lid is kept at 96 mm.", source(1, words))
    assert after == before and not done and not found


def test_a_second_source_is_added_to_a_sentence_whose_own_page_lacks_the_figure():
    before, (after, _done, _claims, found), _ = run('The lid is at 95 mm and the cover at most 77 mm [S1 "keep the lid at 95 mm"].', source(1, (2, "shall not exceed 77 mm")))
    assert "to be checked" in before and found == 1
    assert "to be checked" not in after and "[S1]" in after and "[S2]" in after


@pytest.mark.parametrize("line", [
    "Clause 9.9 requires to keep the lid at 95 mm.",
    "SAES-X-778 requires to keep the lid at 95 mm.",
    "Schedule Q requires to keep the lid at 95 mm.",
    "SCHEDULE Q requires to keep the lid at 95 mm.",
    "Clauses 7.2 and 9.9 require to keep the lid at 95 mm.",
    "Schedules B and Q require to keep the lid at 95 mm.",
])  # fmt: skip
def test_a_right_value_never_proves_a_wrong_paper_or_clause(line):
    before, (after, done, *_), _ = run(line, source(1, (1, "keep the lid at 95 mm")))
    assert after == before and not done


def test_the_right_clause_beside_its_value_is_proven():
    _before, (after, _done, _claims, found), _ = run("Clause 7.2 requires to keep the lid at 95 mm.", source(1, (1, "keep the lid at 95 mm")))
    assert found == 1 and "[S1]" in after and "to be checked" not in after


@pytest.mark.parametrize("line", ["COMPANY accepts the lid of 60 mm.", "The lid of 60 mm is accepted.", "Not accepted at 60 mm.", "Lid of 60 mm is granted.", 'The lid is at 95 mm [S1 "words that are nowhere here"].'])
def test_a_position_and_a_false_quote_are_never_asked_about(line):
    before, (after, *_), asked = run(line, source(1, (1, "keep the lid at 95 mm")))
    assert not asked and after == before


def test_what_only_repeats_the_query_carries_no_label():
    line = "CONTRACTOR proposes a lid of 60 mm."
    _before, (after, done, claims, found), _ = run(line, query(1, "CONTRACTOR proposes a lid of 60 mm in list ZQ-LIST-2002X"))
    assert after == line and len(done) == 1 and not claims and not found


@pytest.mark.parametrize("line,words", [
    ("The lid is 60 mm.", "proposes a lid of 60 mm"),  # the contractor's value as a fact
    ("CONTRACTOR proposes a lid of 61 mm.", "proposes a lid of 60 mm"),
    ("CONTRACTOR proposes a lid of 60 mm, which meets the contract.", "proposes a lid of 60 mm"),
    ("CONTRACTOR proposes a lid of 60 mm, which is less than the contract requires.", "proposes a lid of 60 mm"),
    ("CONTRACTOR proposes a lid of 60 mm; CONTRACTOR shall bear it.", "proposes a lid of 60 mm"),
    ("CONTRACTOR proposes a lid of 60 mm and the request is granted.", "proposes a lid of 60 mm"),
    ("CONTRACTOR proposes a lid of sheet 4.", "proposes a lid of 60 mm in list ZQ-LIST-2002X, sheet 4. Is it"),
    ("CONTRACTOR proposes no lid of 60 mm.", "proposes a lid of 60 mm"),
    ("CONTRACTOR proposes sheet 4 in list ZQ-LIST-2002X.", "in list ZQ-LIST-2002X, sheet 4"),  # the words change places
    ("Update list ZQ-LIST-2002X to follow ZQ-SPEC-3003X.", "in list ZQ-LIST-2002X, sheet 4"),
    ("CONTRACTOR proposes a lid of 60 mm.", "words that are not there at all"),
])  # fmt: skip
def test_the_query_proves_nothing_that_is_added_to_it(line, words):
    before, (after, done, *_), _ = run(line, query(1, words))
    assert "to be checked" in before and after == before and not done


@pytest.mark.parametrize("line", ["The lid shall not be 95 mm.", "Lid of 95 mm is granted.", "CONTRACTOR may fit the 95 mm lid.", "The 95 mm lid comes at no cost to COMPANY."])
def test_a_denial_and_a_decision_are_not_lifted_by_the_words_of_a_source(line):
    before, (after, done, *_), _ = run(line, source(1, (1, "keep the lid at 95 mm")))
    assert after == before and not done


ITEMS = "1. Front access of 60 mm in Package 2B, note DN-0133. 2. Class 7X lid. Is it accepted?"


@pytest.mark.parametrize("line,labelled", [
    ('Item 1, front access \u2013 accepted [S1 "keep the lid at 95 mm"].', False),
    ('Items 1 and 2: the lid stays at 95 mm [S1 "keep the lid at 95 mm"].', False),
    ('The lid of Package 2B stays at 95 mm [S1 "keep the lid at 95 mm"].', False),
    ('Item 1, access of 60 mm \u2013 not accepted [S1 "keep the lid at 95 mm"].', False),
    ('Item 1, access of 60 mm \u2013 accepted [S1 "keep the lid at 95 mm"].', True),
    ('Item 1, access of 61 mm \u2013 not accepted [S1 "keep the lid at 95 mm"].', True),
    ('Item 1, the contract limit of 60 mm \u2013 not yet confirmed [S1 "keep the lid at 95 mm"].', True),
    ('The lid of Package 3B stays at 95 mm [S1 "keep the lid at 95 mm"].', True),
    ('Item 1: the lid stays at 96 mm [S1 "keep the lid at 95 mm"].', True),
    ('The 12 items stay at 95 mm [S1 "keep the lid at 95 mm"].', True),
])  # fmt: skip
def test_an_item_number_and_a_named_part_are_no_figures(line, labelled):
    text = answer.verify_claims(line, ROWS, question=ITEMS, label_failed=True)[0]
    assert ("to be checked" in text) is labelled, text


@pytest.mark.parametrize("reply", ["", "not json", '{"sentences": 3}', '{"sentences": [{"n": 7, "from": "source", "words": []}, 4]}'])
def test_an_unusable_answer_leaves_every_label(reply):
    kept: list[dict] = []
    text = answer.verify_claims("The lid is kept at 95 mm.", ROWS, question=QUESTION, label_failed=True, dropped=kept)[0]
    assert S.sourced(text, kept, ROWS, QUESTION, lambda *_: reply, check) == (text, [], [], 0)


@pytest.fixture
def standards(storage):  # noqa: F811
    with db.connect() as conn:
        for doc, name in (("s1", "SAES-X-777.pdf"), ("c1", "invented works.pdf"), ("a1", "API-610 11th.pdf")):
            conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,'p','ready','x')", (doc, name, doc.ljust(64, "a")))
            for page, text in ((2, "4.3 Lids\n" + "The lid is made of invented steel. " * 9), (3, "It is painted twice. " * 14)):
                conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)", (doc, page, text, len(text)))


@pytest.mark.parametrize("line,cited,says", [
    ("SAES-X-777, clause 4.3 [S1].", "s1", None),
    ("SAES-X-778, clause 4.3 [S1].", "s1", "standard it names"),
    ("SAES-X-777, clause 4.8 [S1].", "s1", "clause 4.8"),
    ("Invented works, clause 4.3 [S1].", "c1", None),
    ("Invented works, clause 5.1 [S1].", "c1", "clause 5.1"),
    ("ASTM A106 lids per clause 4.3 [S1].", "s1", None),  # what the source speaks of, not the source
    ("API STD 610, clause 4.3 [S1].", "a1", None),
    ("API Standard 610 [S1].", "a1", None),
    ("API 650, clause 4.3 [S1].", "a1", "standard it names"),
    ("ISO 13709, clause 4.3 [S1].", "a1", None),  # another family: not compared
    ("SAES-X-778 as named in the works [S1].", "c1", None),  # the cited paper is no standard: it may name one
])  # fmt: skip
def test_a_basis_line_names_the_paper_and_the_clause_of_its_words(standards, line, cited, says):
    rows = [{"text": "It is painted twice.", "document_id": cited, "page_start": 3, "page_end": 3}]
    marks = B.marks(f"**Company evaluation**\nSAES-X-778 [S1].\n\n**Basis**\n- {line}", rows)
    assert (not marks) if says is None else (len(marks) == 1 and says in marks[0])


def test_a_clause_named_by_its_paper_alone_is_a_name_when_the_cited_source_is_that_clause():
    from app import answer as A

    source = [{"text": "The stricter invented rule wins.", "locator": "4.3 Invented rule", "title": "SCHEDULE Z", "filename": "z.pdf"}]
    assert "4.3" not in A._without_paper_clauses("Schedule Z 4.3 makes the stricter rule win.", source)
    for kept in ("Schedule Y 4.3 makes the stricter rule win.", "Schedule Z 4.4 makes it win.", "Schedule Z 4.3 mm is the width.", "The width is 4.3 here."):
        assert A._without_paper_clauses(kept, source) == kept


def test_a_paper_that_was_not_seen_needs_no_source_and_all_else_does():
    from app.answer_structure import paper_not_seen

    for line in ("Drawing AB-1234 is not held.", "The lid sheet AB-12 was not compared.", "Not held: lid sheet AB-12 and ISO 99999", "Sheets AB-1 and AB-2 are not held, so they were not compared.",
                 "The text of ISO 99999 was not among the sources, so no comparison is given.", "SAES-X-001 was not compared either.", "SAES-X-001 itself was not among the sources."):
        assert paper_not_seen(line), line
    for line in ("Drawing AB-1234 is not held and the lid is accepted.", "The lid limit of 40 mm is not held.", "ISO 99999 is not compared because AB-12 governs.", "COMPANY approval is not available.",
                 "Drawing AB-12 is not held. The width is 40 mm.", "Drawing AB-12 is not required.", "A deviation from SAES-X-001 is not available.", "The 30 day extension is not available.", "Relief from ISO 99999 is not held.",
                 "The 40 mm lid is not held.", "Use of UNS 31603 is not seen.", "SAES-X-001 was not among the sources; its 40 mm limit is met."):  # fmt: skip
        assert not paper_not_seen(line), line


def test_a_source_named_without_words_is_unproven_but_no_false_quote():
    from app import answer as A

    passages = [{"text": "The invented lid shall be 40 mm wide.", "filename": "z.pdf"}]
    dropped: list[dict] = []
    A.verify_claims("The lid is 40 mm wide [S1].\nThe lid is 40 mm wide [S1 \"forty invented wide lids\"].", passages, question="x", dropped=dropped, label_failed=True)
    assert [d["why"] for d in dropped] == [A.NO_WORDS_WHY, "quoted words not found on the cited page"]
