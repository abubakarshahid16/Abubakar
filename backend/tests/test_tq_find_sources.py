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


@pytest.mark.parametrize("line", ["COMPANY accepts the lid of 60 mm.", "The lid of 60 mm is accepted.", "Not accepted at 60 mm.", 'The lid is at 95 mm [S1 "words that are nowhere here"].'])
def test_a_position_and_a_false_quote_are_never_asked_about(line):
    before, (after, *_), asked = run(line, source(1, (1, "keep the lid at 95 mm")))
    assert not asked and after == before


@pytest.mark.parametrize("line,words", [
    ("CONTRACTOR proposes a lid of 60 mm.", "CONTRACTOR proposes a lid of 60 mm"),
    ("Update list ZQ-LIST-2002X for this point and submit it.", "in list ZQ-LIST-2002X, sheet 4"),
])  # fmt: skip
def test_what_only_repeats_the_query_carries_no_label(line, words):
    _before, (after, done, claims, found), _ = run(line, query(1, words))
    assert after == line and len(done) == 1 and not claims and not found


@pytest.mark.parametrize("line,words", [
    ("The lid is 60 mm.", "proposes a lid of 60 mm"),  # the contractor's value as a fact
    ("CONTRACTOR proposes a lid of 61 mm.", "proposes a lid of 60 mm"),
    ("Update list ZQ-LIST-2002X to 60 mm.", "in list ZQ-LIST-2002X, sheet 4"),
    ("Update list ZQ-LIST-2002X to follow ZQ-SPEC-3003X.", "in list ZQ-LIST-2002X, sheet 4"),
    ("Update list ZQ-LIST-2009X.", "in list ZQ-LIST-2002X, sheet 4"),
    ("CONTRACTOR proposes a lid of 60 mm.", "words that are not there at all"),
])  # fmt: skip
def test_the_query_proves_no_value_and_no_other_paper(line, words):
    before, (after, done, *_), _ = run(line, query(1, words))
    assert "to be checked" in before and after == before and not done


@pytest.mark.parametrize("reply", ["", "not json", '{"sentences": 3}', '{"sentences": [{"n": 7, "from": "source", "words": []}, 4]}'])
def test_an_unusable_answer_leaves_every_label(reply):
    kept: list[dict] = []
    text = answer.verify_claims("The lid is kept at 95 mm.", ROWS, question=QUESTION, label_failed=True, dropped=kept)[0]
    assert S.sourced(text, kept, ROWS, QUESTION, lambda *_: reply, check) == (text, [], [], 0)


@pytest.fixture
def standards(storage):  # noqa: F811
    with db.connect() as conn:
        for doc, name in (("s1", "SAES-X-777.pdf"), ("c1", "invented works.pdf")):
            conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,'p','ready','x')", (doc, name, doc.ljust(64, "a")))
            for page, text in ((2, "4.3 Lids\n" + "The lid is made of invented steel. " * 9), (3, "It is painted twice. " * 14)):
                conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)", (doc, page, text, len(text)))


@pytest.mark.parametrize("line,cited,says", [
    ("SAES-X-777, clause 4.3 [S1].", "s1", None),
    ("SAES-X-778, clause 4.3 [S1].", "s1", "standard it names"),
    ("SAES-X-777, clause 4.8 [S1].", "s1", "clause 4.8"),
    ("Invented works, clause 4.3 [S1].", "c1", None),
    ("Invented works, clause 5.1 [S1].", "c1", "clause 5.1"),
    ("SAES-X-778 as named in the works [S1].", "c1", None),  # the cited paper is no standard: it may name one
])  # fmt: skip
def test_a_basis_line_names_the_paper_and_the_clause_of_its_words(standards, line, cited, says):
    rows = [{"text": "It is painted twice.", "document_id": cited, "page_start": 3, "page_end": 3}]
    marks = B.marks(f"**Company evaluation**\nSAES-X-778 [S1].\n\n**Basis**\n- {line}", rows)
    assert (not marks) if says is None else (len(marks) == 1 and says in marks[0])
