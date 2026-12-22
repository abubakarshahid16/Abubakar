"""The example replies told to the Claude app keep the rules they stand beside: a reply that copies their form is held by no check."""

import json

import pytest

from app import answer as A
from app import technical_query_reply_format as F

_TEXTS = {
    1: "Colours. wall and door colours shall follow table 3 of this section. the roof colour is given in Sheet PX-7 of the roofer.",
    2: "4.1 every stair shall be at least 900 mm wide.",
    3: "Nothing on this matter.",
    4: "12.3 the layout of stairs is by CONTRACTOR in all buildings.",
    5: "20.1 corrections of drawings are at CONTRACTOR cost and time.",
}
PASSAGES = [
    {"text": t, "filename": f"invented-{n}.pdf", "document_id": f"d{n}", "page_start": 1, "page_end": 1, "section": None} for n, t in _TEXTS.items()
]


@pytest.mark.parametrize("example", F.EXAMPLE_REPLIES)
def test_a_reply_in_the_form_of_the_example_gets_no_label(example):
    assert set(F.SCHEMA["required"]) <= set(example) and len(example["stances"]) == len(example["evaluation"])
    text = F.assemble(json.dumps(example))
    clean, verification, _claims, _removed = A.verify_claims(text, PASSAGES, question="TQ-90012", dropped=[], label_failed=True)
    assert "to be checked" not in clean, clean
    assert verification["verified"] == verification["total"] > 0
    assert sum(len(p.split()) for p in example["evaluation"] + example["resolution"]) < 110


def test_the_examples_are_told_for_a_contractors_query_only():
    from app import technical_query_direction as D

    assert F.EXAMPLES in F.instruction(None)
    assert F.EXAMPLES not in F.instruction({"direction": D.INTERFACE}) and F.INSTRUCTION in F.instruction({"direction": D.INTERFACE})


def test_the_basis_leaves_out_only_a_line_given_twice():
    lines = ['Clause 4 [S1 "a b"]', "Clause 4 [S1]", "Limit > 5 bar [S1]", 'Clause 4  [S1 "a b"]', "Limit < 5 bar [S1]", "Clause 9 [S1]"]
    assert [" ".join(x.split()) for x in F._each_once(lines)] == [*lines[:3], *lines[4:]]


def _confirmed(sentence, source):
    from app import answer

    text, counts, _claims, _removed = answer.verify_claims(sentence, [{"text": source, "document_id": "d1"}], label_failed=True)
    return counts["verified"] == 1, text


def test_a_short_quote_that_leaves_out_the_clauses_not_never_confirms_the_opposite():
    source = "Drain vessels shall not be located above grade. Pumps shall be located above grade in open areas."
    assert not _confirmed('Drain vessels shall be located above grade [S1 "located above grade."].', source)[0]
    assert _confirmed('Drain vessels shall not be located above grade [S1 "shall not be located above grade"].', source)[0]
    assert _confirmed('Pumps shall be located above grade [S1 "located above grade in open areas"].', source)[0]
    # one place that agrees is enough: the quote may come from there
    assert _confirmed('Pumps shall be located above grade [S1 "located above grade"].', source)[0]
    kept = _confirmed('Drain vessels shall be located above grade [S1 "located above grade"].', "Drain vessels shall not be located above grade.")
    assert not kept[0] and "Drain vessels shall be located above grade" in kept[1]  # kept and labelled, never deleted


@pytest.mark.parametrize(
    "source,sentence,quote",
    [
        ("Threaded joints shall not be used unless approved by COMPANY.", "Threaded joints may be used only when COMPANY approves them", "unless approved by COMPANY"),
        ("Threaded joints shall not be used unless approved by COMPANY.", "Threaded joints may be used only if approved by COMPANY", "used unless approved by COMPANY"),
        ("Flanges shall not be used except at equipment nozzles.", "Flanges may be used only at equipment nozzles", "except at equipment nozzles"),
        ("Work shall not be started until the permit is issued.", "Work may be started after the permit is issued", "until the permit is issued"),
        ("Valves shall not be installed in pits but in open areas above grade.", "Valves shall be installed in open areas", "in open areas above grade"),
        ("Carbon steel shall not be used above 400 C, where low alloy steel is required.", "Low alloy steel shall be used above 400 C", "low alloy steel is required"),
        ("Cast iron shall not be used Bronze trim shall be used in all water lines", "Bronze trim shall be used", "Bronze trim shall be used"),
    ],
)  # fmt: skip
def test_a_condition_said_the_other_way_round_stays_confirmed(source, sentence, quote):
    assert _confirmed(f'{sentence} [S1 "{quote}"].', source)[0]


@pytest.mark.parametrize("sentence", [
    "Vessels shall not be located above grade", "No vessel may be located above grade",
    "Vessels shall be located below grade because they shall not be above grade"])  # fmt: skip
def test_a_sentence_that_keeps_the_denial_is_left_alone(sentence):
    assert _confirmed(f'{sentence} [S1 "located above grade"].', "Vessels shall not be located above grade.")[0]


@pytest.mark.parametrize(
    "source,sentence",
    [
        ("Splices shall not be used except in junction boxes", "Splices may be used except in junction boxes"),
        ("Pumps shall not be started until the pressure test is completed", "Pumps may be started until the pressure test is completed"),
        ("Threaded joints shall not be used unless approved by COMPANY", "Threaded joints shall be used unless approved by COMPANY"),
        ("Threaded joints shall not be used unless approved by COMPANY", "Threaded joints may be used only when approved by the CONTRACTOR"),
        ("Threaded joints shall not be used unless approved by COMPANY", "Threaded joints may be used provided COMPANY is informed"),
    ],
)
def test_a_dropped_not_is_caught_whatever_condition_follows(source, sentence):
    assert not _confirmed(f'{sentence} [S1 "{source}"].', source + ".")[0]


def test_a_condition_the_clause_does_not_have_is_no_excuse():
    source = "Threaded joints shall not be used unless approved by COMPANY."
    assert not _confirmed('Threaded joints may be used only on small lines [S1 "shall not be used unless approved by COMPANY"].', source)[0]
