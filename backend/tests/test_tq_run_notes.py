"""What the app found about its own run reaches the engineer (audit of 28 Dec 2026): the number that stands on no page is named beside its
sentence and first among the points; how the reply was made stays in the fold. Nothing holds an approval. Invented texts only."""

from __future__ import annotations

import json

import pytest

from app import technical_queries as tq
from app import technical_query_approval, technical_query_checked
from app import technical_query_auto as auto
from app import technical_query_check_mail as mail
from app import technical_query_direct as D
from app import technical_query_run_notes as N
from tests.test_technical_queries import envelope
from tests.test_tq_g_feature_off import (  # noqa: F401 - storage is the autouse database fixture
    on,
    storage,
)

LETTER = ("**Company evaluation**\nThe invented clearance is 777 mm. The invented vessel is 12.5 m high.\n\n**Resolution / instruction**\n"
          "- CONTRACTOR shall keep 1,777 mm free.\n\n**Basis**\n- Invented book, page 777")  # fmt: skip
NUMBERS = D.NUMBERS_NOTE.format(numbers="777")
PICTURE = D.PICTURE_NOTE.format(names="Invented book, page 4")
WORK = D.WORK_NOTE.format(pages=3, papers=2, seconds=9)


def _draft(answer=LETTER, notes=(WORK, PICTURE, NUMBERS), model="invented-model"):
    return {"id": "d", "version": 1, "answer": answer, "model": model, "unresolved_json": json.dumps(list(notes)), "citations_json": "[]"}


def test_the_number_is_named_with_its_sentence_in_plain_words():
    said = N.points(_draft())
    assert len(said) == 1 and said[0].startswith("Number found on no page: 777. ")
    assert "\u201cThe invented clearance is 777 mm.\u201d" in said[0] and "Claude" not in said[0]


@pytest.mark.parametrize("letter", ["The clearance is 1777 mm.", "The clearance is 777.5 mm.", "See clause 12.777.", "It is 777,5 mm.", "Fine.\n\n**Basis**\n- Book, page 777"])
def test_a_number_that_left_the_letter_or_is_only_part_of_another_is_not_said(letter):
    assert N.points(_draft(letter)) == []


@pytest.mark.parametrize("letter", ["Use drawing No.777 here.", "Fit it (777), then test.", "Sizes 12,777 and 777.", "It is 777."])
def test_a_number_beside_a_sign_is_found(letter):
    assert len(N.points(_draft(letter))) == 1


def test_a_number_in_the_notes_for_the_engineer_alone_is_not_said():
    assert N.points(_draft("The clearance is accepted.\n\n**Notes for the engineer (not sent)**\n- It is 777 mm.")) == []


def test_how_it_was_made_is_apart_and_never_says_the_ai_product():
    draft = _draft(LETTER + ", page 4\n- Letter 1\n- Book, clause 5, page 2", notes=(WORK, PICTURE, D.CONTEXT_NOTE.format(names="Letter 1"), D.CLAUSE_NOTE.format(names="Book, clause 5")))
    assert N.points(draft) == []
    assert N.made(draft) == ["Read from a picture: 1 paper that the reply does not name.", "Named, but no authority: Letter 1.", "Clause number not seen on its page: Book, clause 5."]


def test_a_paper_the_reply_does_not_name_is_counted_never_named():
    draft = _draft("**Company evaluation**\nFine.\n\n**Basis**\n- Open; book, page 4", notes=(D.PICTURE_NOTE.format(names="Open; book, page 4; Closed paper, page 7; Other, page 2"),))
    assert N.made(draft) == ["Read from a picture: Open; book, page 4; 2 papers that the reply does not name."]


def test_a_list_that_was_cut_at_twenty_says_so():
    many = [str(n) for n in range(100, 120)]
    assert "first 20 only" in N.points(_draft("Sizes " + ", ".join(many) + " mm.", notes=(D.NUMBERS_NOTE.format(numbers=", ".join(many)),)))[-1]


def test_a_page_kept_back_and_other_exact_finds_are_points():
    from app.technical_query_sheet import HALF

    said = N.points(_draft(notes=(D.KEPT_BACK_NOTE.format(n=2), D.LOOSE_NOTES, HALF)))
    assert len(said) == 3 and said[0].startswith("Page not read whole: 2 answer(s)") and not any("Claude" in x for x in said)


@pytest.mark.parametrize("draft", [None, _draft(model=None), {"model": "m", "unresolved_json": "no json"}, {"model": "m", "unresolved_json": "{}"}])
def test_nothing_is_said_where_there_is_no_ai_run(draft):
    assert N.points(draft) == [] and N.made(draft) == []


def test_an_engineers_edit_keeps_the_point_while_the_number_stands():
    kept = technical_query_checked.kept_through_edit(_draft(), LETTER.replace("high.", "tall."))
    assert len(N.points({**_draft(LETTER, kept, None)})) == 1
    assert N.points({**_draft(LETTER.replace("777 mm.", "700 mm."), kept, None)}) == []


def _stored(monkeypatch, notes):
    on(monkeypatch)
    item, _ = tq.import_message(envelope("run-notes"), "u1", False, False)
    tq.add_draft(item["id"], LETTER, [], list(notes), None, "u1", False, False, model="invented-model", prompt_version=auto.SYSTEM_DRAFT, question="What clearance applies?")
    return tq.get(item["id"], "u1", False, False)


def test_the_page_says_it_first_beside_its_sentence_and_the_approval_is_the_same(monkeypatch):
    item = _stored(monkeypatch, (WORK, PICTURE, NUMBERS))
    marks = auto.ready(item)["marks"]
    assert marks[0].startswith(N.NUMBER) and marks[-1].startswith(N.PICTURE)
    pieces = [p for line in item["drafts"][-1]["letter"]["lines"] for p in line]
    assert [p["t"].strip() for p in pieces if p.get("numbers")] == ["The invented clearance is 777 mm."]
    bare = {**item, "drafts": [{**item["drafts"][-1], "unresolved_json": json.dumps([WORK])}]}
    assert auto.approval_reasons(item["drafts"][-1], item) == auto.approval_reasons(bare["drafts"][-1], bare)
    assert auto.ready(item)["approval_hold"] == auto.ready(bare)["approval_hold"]
    # one point more, not two: how the reply was made is no point
    count = lambda it: next((w for w in technical_query_approval.warnings(it) if w.startswith("The reply carries")), "The reply carries 0")  # noqa: E731
    assert int(count(item).split()[3]) == int(count(bare).split()[3]) + 1


def test_the_check_mail_names_the_number_and_not_how_it_was_made(monkeypatch):
    decide, check = mail.open_points(_stored(monkeypatch, (WORK, PICTURE, NUMBERS)))
    assert sum(x.startswith(N.NUMBER) for x in check) == 1 and not any(x.startswith(N.NUMBER) for x in decide)
    assert not any(x.startswith(N.MADE) for x in [*decide, *check])


def test_words_of_a_table_stand_in_the_fold():
    draft = _draft("**Company evaluation**\nFine.\n\n**Basis**\n- Book, page 4", notes=(D.TABLE_NOTE.format(names="Book, page 4"),))
    assert N.made(draft) == ["Read from a table: Book, page 4."] and N.points(draft) == []


def test_a_sentence_read_from_a_picture_says_so_beside_it_and_is_no_point(monkeypatch):
    seen = D.PICTURE_SENTENCE.format(sentence="The invented vessel is 12.5 m high.")
    item = _stored(monkeypatch, (WORK, PICTURE, seen))
    pieces = [p for line in item["drafts"][-1]["letter"]["lines"] for p in line]
    assert [p["t"].strip() for p in pieces if p.get("picture")] == ["The invented vessel is 12.5 m high."]
    assert not any("rests on the picture" in m for m in auto.ready(item)["marks"])
