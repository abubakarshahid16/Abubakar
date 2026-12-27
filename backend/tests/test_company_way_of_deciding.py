"""COMPANY's approved answers teach the writer (25 Dec 2026), and never answer their own question. All words invented."""

from __future__ import annotations

import json

import pytest

from app import access, technical_query_records
from app import company_way_of_deciding as W
from app import technical_query_direct as D
from app.config import settings
from tests.test_tq_direct import (  # noqa: F401 - the fixtures
    PLAN,
    TESTED,
    draft,
    letter,
    library,
    played,
    storage,
)

ONE = {"number": "CFC-501", "asks": "The purple seal of the invented pump is thinner on the sketch than in the seal standard.", "evaluation": "The seal standard governs.", "resolution": "Fit the thicker purple seal. No added cost."}
TWO = {"number": "CFC-502", "asks": "The paint colour of the invented pump house differs between two papers.", "evaluation": "Blue governs.", "resolution": "Paint it blue."}
SAME = {**ONE, "number": "CFC-503", "evaluation": "The answer to the question itself."}


@pytest.fixture
def held(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)

    def write(*decisions, **more):
        (tmp_path / W.FILE_NAME).write_text(json.dumps({"decisions": list(decisions), **more}))

    return write


def test_the_nearest_matter_comes_first_and_a_stranger_stays_away(held):
    held(TWO, ONE)
    assert [n for n, _d in W.nearest("Which purple seal is right for the invented pump?", "CFC-900")] == ["CFC-501", "CFC-502"]
    assert W.nearest("Which valve spindle?", "CFC-900") == []
    assert len(W.nearest("invented pump", None, most=1)) == 1


@pytest.mark.parametrize("own", ["CFC-503", "cfc 00503", "CFC-90503", "CFC-503 Rev 1", "CFC No. 503", "CFC_503", "CFC No503", "CFC Ref. 503", "CFC-1225-503", "CFC-1225 - 503", "CFC-1225_503", "CFC-1225\u2013503", "CFC\u2013503"])
def test_no_query_ever_gets_the_answer_to_itself(held, own):
    held(ONE, SAME, not_for={"CFC-90503": ["CFC-00503"], "CFC-090503": ["CFC-777"]})
    text, given = W.examples(SAME["asks"], own, admin=True)
    assert given == {"CFC-501"} and "The answer to the question itself" not in text
    assert W.examples(SAME["asks"], "None-None", admin=True) == ("", frozenset())  # its number cannot be read
    assert W.nearest(SAME["asks"], None, leave_out=frozenset({"CFC-503"}))[0][0] == "CFC-501"


@pytest.mark.parametrize("broken", ["{", "[]", json.dumps({"decisions": [ONE], "not_for": {"CFC-900": ["a word"]}}), json.dumps({"decisions": [ONE], "not_for": {"x": ["CFC-501"]}}),
                                    json.dumps({"decisions": [ONE], "not_for": {"CFC-900": "CFC-501"}}), json.dumps({"decisions": [ONE], "not_for": [1]}), "[" * 100_000,
                                    json.dumps({"decisions": [ONE]})[:-1] + ', "not_for": {"CFC-900": ["CFC-501"], "CFC-900": ["CFC-1"]}}'])  # fmt: skip
def test_a_file_that_cannot_be_trusted_gives_nothing(held, broken):
    held(ONE)
    assert W.nearest(ONE["asks"], None)
    (settings.data_dir / W.FILE_NAME).write_text(broken + " ")
    assert W.nearest(ONE["asks"], None) == [] and W.examples(ONE["asks"], None, admin=True) == ("", frozenset())


def test_no_file_no_examples_and_only_for_an_administrator(held):
    assert W.examples(ONE["asks"], None, admin=True) == ("", frozenset())
    held(ONE)
    assert W.examples(ONE["asks"], None, admin=False) == ("", frozenset())
    assert "501" not in W.examples(ONE["asks"], None, admin=True)[0]  # the writer is not told the number


def test_a_long_part_is_cut_with_a_visible_mark(held):
    held({**ONE, "resolution": "word " * 2000})
    assert W.nearest(ONE["asks"], None)[0][1]["resolution"].endswith("[cut here]")


@pytest.mark.parametrize("admin", [True, False])
def test_the_writer_gets_the_way_and_the_examples_and_they_prove_nothing(library, held, monkeypatch, admin):  # noqa: F811
    item, readable = {**library[0], "ref_type": "CFC", "ref_number": "42"}, library[1]
    monkeypatch.setattr(access, "is_admin", lambda user: admin)
    held({**ONE, "asks": f"{item['subject']} seal plan", "resolution": "Use an invented seal of 7391 mm."})
    seen: list = []
    made = draft(item, readable, _heard(played(letter([PLAN, TESTED], evaluation="The seal is 7391 mm [S1].")), seen))
    assert W.WAY in seen[0] and ("7391 mm" in seen[0]) is admin
    assert any("7391" in line for line in made["unresolved"])  # a number that stands only in an example is on no page


def test_an_example_named_in_the_reply_holds_approval(library, held, monkeypatch):  # noqa: F811
    from app import technical_query_auto

    item, readable = {**library[0], "ref_type": "CFC", "ref_number": "42"}, library[1]
    monkeypatch.setattr(access, "is_admin", lambda user: True)
    held({**ONE, "asks": f"{item['subject']} seal plan"})
    made = draft(item, readable, played(letter([PLAN, TESTED], notes="- As in CFC-00501.")))
    assert W.NAMED.format(names="CFC-501") in made["result"]["answer"]
    assert technical_query_auto.approval_reasons({"answer": made["result"]["answer"]})
    assert W.named_in("See CFC-501.", frozenset({"CFC-501"}), "the contractor names CFC-501") is None
    for said in ("CFC No. 501", "CFC\u2013501", "CFCs 500 and 501"):
        assert W.named_in(said, frozenset({"CFC-501"}), "")
    assert W.USED.format(n=1) in made["unresolved"]


def test_a_number_on_the_list_of_tests_is_counted_nowhere(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    row = {"ref_type": "CFC", "ref_number": "90501", "subject": "An invented title"}
    assert not technical_query_records.is_test(row)
    (tmp_path / technical_query_records.FILE_NAME).write_text(json.dumps({"records": [], "tests": ["CFC-90501"]}))
    assert technical_query_records.is_test(row) and not technical_query_records.is_test({**row, "ref_number": "501"})
    (tmp_path / technical_query_records.FILE_NAME).unlink()
    assert not technical_query_records.is_test(row)


def _heard(run, seen):
    def heard(brief, task, reader, **k):
        seen.append(task)
        return run(brief, task, reader, **k)

    return heard


def test_the_brief_and_the_way_say_the_same():
    """The exam of 25 Dec 2026: four of five replies differed because a line of the brief led them there."""
    brief, way = " ".join(D.BRIEF.split()), " ".join(W.WAY.split())
    assert "never name or quote an example" in W.EXAMPLES and "a clear clause of the contract comes first" in way
    # cost and time: a doubt is the engineer's note, and nothing is refused without a ground on a page
    assert "is met or may be met" not in brief and "is no reason to leave it open and goes to the notes" in brief and "Only where no such ground is found" in brief
    assert "Refusing without a ground on a page is not COMPANY's way" in way
    # of two readings the one that keeps the requirement; a point of another query is not settled; the contractor's design stays the contractor's
    assert "the plain reading of the paper" not in brief and "the reading that keeps the paper's requirement" in brief
    assert "a hazard or a safety condition is still stated" in brief and "it does not fix the value itself" in brief and "is a starting point, never final" in way
    assert D.PROMPT_VERSION == "tq-direct-v11"
