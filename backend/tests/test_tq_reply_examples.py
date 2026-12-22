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


def test_the_basis_leaves_out_only_a_line_that_adds_nothing():
    kept = ['Contract, clause 4 [S1 "a b"]', 'Contract, clause 4 [S1 "a c"]', "Invented note"]
    assert F._each_once([*kept, 'Clause 4 [S1  "a b"]', "Invented note"]) == kept
    for more in ('Contract, clause 9.1: "the roof" [S1]', "Clause 9 [S1]", 'Contract, clause 5 [S1 "a b"]', 'Contract [S1 "a b"]; [S2 "x [mm] y"]',
                 'Contract [S1 "A B"]', "Contract, clause 4 [S1]", 'Clause 4 sets 45 days [S1 "a b"]'):  # fmt: skip
        assert F._each_once([*kept, more]) == [*kept, more]
